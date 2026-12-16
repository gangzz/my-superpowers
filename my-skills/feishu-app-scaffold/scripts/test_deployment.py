"""Run rendered shell checks locally. PATH contains only inert fixtures and Python."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from fixture_app import app


class Deployment(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.files = app.render(app.profile("仓库盘点", "stock-count"))
        self.vm = self.files["deploy/vm.bash"].decode()
        (self.root/"python3").symlink_to(sys.executable)

    def shell(self, source, **env):
        return subprocess.run(["/bin/bash", "-c", "set -euo pipefail\n"+source],
                              cwd=self.root, env={"PATH":str(self.root), **env},
                              text=True, capture_output=True, timeout=15)

    def baseline(self, config, failure="", end="baseline"):
        functions = self.vm[self.vm.index("site_names(){"):self.vm.index("if [[ $stage = inspect")]
        stubs = r'''
h=stock-count.apps.example.org
nginx(){ printf '%s\n' "$CONFIG"; [[ $FAIL != nginx ]]; }
timeout(){ shift; "$@"; }
openssl(){
 if [[ $1 = s_client ]]; then
   [[ $* != *"$FAIL"* ]] || return 1
   echo cert
 else
   read -r line || return 1
   echo serial=01
 fi
}
curl(){
 [[ $* != *"$FAIL"* ]] || return 60
 printf 200
}
'''
        return self.shell(stubs+functions+end, CONFIG=config, FAIL=failure or "none.invalid")

    def test_dynamic_sites_and_failure_propagation(self):
        conf = '''
# server { listen 443 ssl; server_name removed.invalid; }
http {
 server {listen 80; server_name only-http.invalid;}
 server {listen 443 ssl; server_name stock-count.apps.example.org;}
 server {listen 443 ssl; server_name rejected.invalid; ssl_reject_handshake on;}
 server {listen 443 ssl; server_name _ *.wild.invalid; }
 server {listen 443 ssl http2; location / {return 200;} server_name "a.example"
            b.example A.example;}
 server {server_name c.example; listen 0.0.0.0:443 ssl;}
}
'''
        r = self.baseline(conf, "removed.invalid")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [name+" serial=01 200" for name in
                                                ("a.example", "b.example", "c.example")])
        for fail in ("nginx", "a.example", "b.example:443", "c.example"):
            result = self.baseline(conf, fail, 'before=$(baseline)\necho OK')
            self.assertNotEqual(result.returncode, 0, fail)
            self.assertNotIn("OK", result.stdout)
        self.assertNotEqual(self.baseline("server {").returncode, 0)
        self.assertNotEqual(self.baseline(conf, "a.example", 'if after=$(baseline); then exit 0; else exit 1; fi').returncode, 0)

    def test_switch_reverts_changed_baseline(self):
        switch = self.vm[self.vm.index("switch_nginx(){"):self.vm.index("if [[ $stage = bootstrap")]
        stubs = r'''
stage=launch; d=$PWD; calls=""
absent(){ [[ ! -e $1 ]]; }
cp(){ printf '%s\n' "$(<"$2")" > "$3"; }
install(){ printf '%s\n' "$(<"$3")" > "$4"; }
cmp(){ [[ $(<"$2") == "$(<"$3")" ]]; }
nginx(){ :; }
systemctl(){ echo reload >>reloads; }
sleep(){ :; }
baseline(){ if [[ $(<site) == old ]];then echo original; else echo different; fi; }
before=original
'''
        (self.root/"backup").mkdir()
        (self.root/"site").write_text("old\n")
        (self.root/"new").write_text("new\n")
        result = self.shell(stubs+switch+"switch_nginx new site\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Previous sites restored",result.stderr)
        self.assertEqual((self.root/"site").read_text(), "old\n")
        self.assertEqual((self.root/"reloads").read_text().splitlines(), ["reload","reload"])

    def test_acceptance_rejects_unconfirmed_results(self):
        for folder in ("run", "private"):
            (self.root/folder).mkdir()
        (self.root/"run/tenant.pin").write_text("cli_fake\nou_owner\ntenant\n")
        (self.root/"private/runtime.json").write_text(json.dumps({
            "app":{"app_id":"cli_fake"},"pilot_open_ids":["ou_owner"]}))
        scripts = {
            "curl": 'echo 204',
            "docker": r'''
case "$1" in
  container)
    if [[ $MODE == switched && -f checked ]];then echo "new $STATE";else echo "old $STATE";fi
    echo ok > checked;;
  exec)
    sql=''
    while IFS= read -r line;do sql+="$line";done
    if [[ $MODE == query-error ]];then exit 1;fi
    if [[ $sql == *pg_stat_ssl* ]]; then
      echo "$STATS"
    elif [[ $sql == *feishu_auth.session* ]];then
      echo "cli_fake|$OWNER|tenant"
    else exit 3;fi;;
  *) exit 2;;
esac'''}
        for name, code in scripts.items():
            path=self.root/name
            path.write_text("#!/bin/bash\n"+code+"\n")
            path.chmod(0o700)
        check = self.files["deploy/verify.bash"].decode().replace("cd /opt/stock-count","cd .")
        state = "running true false false false 0 unless-stopped true 100663296 stock-count app"
        for mode, changes in {
            "ok": {}, "plaintext": {"STATS":"1|0|0"}, "partial": {"STATS":"2|1|0"},
            "none":{"STATS":"0|0|0"}, "pending":{"STATS":"1|1|1"}, "missing":{"STATS":""},
            "restarts":{"STATE":state.replace(" 0 "," 9 ")}, "stopped":{"STATE":state.replace("running","exited")},
            "owner":{"OWNER":"ou_other"}, "writable":{"STATE":state.replace("true 100","false 100")},
            "wrong-app":{"STATE":state.replace("stock-count","another")}, "query-error":{}, "switched":{}
        }.items():
            (self.root/"checked").unlink(missing_ok=True)
            result = self.shell(check, **dict({"STATS":"2|2|0","OWNER":"ou_owner","STATE":state,"MODE":mode}, **changes))
            self.assertEqual(result.returncode == 0, mode == "ok", (mode,result.stderr))
            self.assertNotIn("cli_fake", result.stdout+result.stderr)
        (self.root/"run/tenant.pin").unlink()
        for stats in ("1|1|1","1|0|0","0|0|0"):
            r = self.shell("set -- runtime\n"+check, MODE="ok", STATS=stats, STATE=state)
            self.assertEqual(r.returncode==0, stats=="1|1|1", r.stderr)

    def test_independent_build_dependencies(self):
        root = self.root/"app"
        app.project(root, self.files, True)
        (root/"web/node_modules").mkdir()
        (root/"web/node_modules"/"preserve").write_text("untouched")
        app.project(root, self.files, False)
        commands = []
        def capture(cmd, cwd, env):
            commands.append(cmd)
            if cmd[0] == "npm":
                self.assertNotEqual(cwd, root/"web")
                self.assertEqual(cwd.name, "web")
                self.assertFalse((cwd/"node_modules"/"preserve").exists())
                self.assertIn("--offline", cmd)
                self.assertIn("--ignore-scripts", cmd)
                locked = json.loads((cwd/"package-lock.json").read_text())
                self.assertEqual(locked["name"],"stock-count")
                self.assertTrue(all(pkg.get("integrity") for key,pkg in locked["packages"].items() if key))
            elif cmd[0] == "sh":
                self.assertNotIn("NODE_PATH",env)
                self.assertNotIn("SCAFFOLD_MODULES",env)
                self.assertNotIn("LAB_MODULES",env)
                self.assertEqual(cmd, ["sh","deploy/check.sh"])
                out=cwd/"deploy/build"
                out.mkdir()
                payload=b"\x7fELFfake"
                import hashlib
                (out/"stock-count").write_bytes(payload)
                (out/"SHA256SUMS").write_text(hashlib.sha256(payload).hexdigest()+"  stock-count")
                (out/"stock-count-linux-amd64.tar.gz").write_bytes(b"fixture")
                (out/"release.sha256").write_text("fixture")
                self.assertEqual(env["GOPROXY"],"off")
        with patch.dict(os.environ, LAB_MODULES="/foreign", LAB_JSDOM="/foreign", NODE_PATH="/foreign"), \
             patch.object(app, "run", capture):
            app.check_build(root, self.files, offline=True)
            self.assertEqual([cmd[0] for cmd in commands],["go","go","go","go","npm","sh"])
            (root/"web/package-lock.json").unlink()
            with self.assertRaises(SystemExit):
                app.check_build(root,self.files)
        self.assertEqual((root/"web/node_modules"/"preserve").read_text(),"untouched")


if __name__ == "__main__":
    unittest.main()
