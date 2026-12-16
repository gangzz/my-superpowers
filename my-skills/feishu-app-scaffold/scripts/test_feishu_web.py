"""Exercise receipt recovery and the SSH wrapper locally. No live clients."""
import base64
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import feishu_web as web


class WebOperator(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_recover_only_bound_build_and_complete_receipt(self):
        receipt = dict(app=dict(app_id="cli_synthetic",app_secret="sensitive"),
                       bind_registration_owner=True,pilot_open_ids=["ou_creator"])
        app = self.root/"dispatch"
        private = app/"private"
        (private/"registration.lock").mkdir(parents=True)
        (app/"backup").mkdir()
        (app/"backup/isolated").touch()
        (app/"backup/payload.tar").write_bytes(b"bundle")
        path=private/"runtime.json"
        path.write_text(json.dumps(receipt))
        path.chmod(0o400)
        script=web.RECOVER.replace('Path("/opt")',f'Path({str(self.root)!r})')
        script=script.replace('10001,994',f'{os.getuid()},{path.stat().st_gid}')
        digest=hashlib.sha256(b"bundle").hexdigest()
        for mode in ("valid","wrong","permissions","pending"):
            if mode=="permissions":
                path.chmod(0o600)
            if mode=="pending":
                path.chmod(0o400)
                (private/"registration.pending").touch()
            res=subprocess.run([sys.executable,"-I","-c",script,"dispatch","wrong" if mode=="wrong" else digest],
                               capture_output=True)
            self.assertEqual(res.returncode==0, mode=="valid",res.stderr)
            self.assertNotRegex((res.stdout+res.stderr).decode(),"cli_|ou_|sensitive")
            if mode=="valid":
                self.assertEqual(res.stdout.strip().decode(),hashlib.sha256(b"cli_synthetic").hexdigest())
        with patch.object(web.subprocess,"check_output",return_value=b"invalid"):
            with self.assertRaises(SystemExit):
                web.recover(["mock"],"dispatch",digest)

    def test_private_qr_only_for_authorization(self):
        png=b"\x89PNG\r\n\x1a\nsynthetic"
        data=base64.b64encode(png).decode()
        line=f"QR 180 {data}\n"
        with contextlib.redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(SystemExit):
                web.progress([line],self.root,"web-status")
            web.progress([line],self.root,"web-authorize")
            with self.assertRaises(SystemExit):
                web.progress([line],self.root,"web-authorize")
        self.assertNotIn(data,out.getvalue())
        self.assertIn("180 秒",out.getvalue())
        self.assertEqual((self.root/"approve.png").read_bytes(),png)
        self.assertEqual((self.root/"approve.png").stat().st_mode&0o777,0o600)

    def test_wrapper_scoped_target_and_upload(self):
        subprocess.run(["bash","-n","-c",web.RUN],check=True)
        def build(cmd,**kwargs):
            self.assertEqual(kwargs["env"]["GOOS"],"linux")
            Path(cmd[cmd.index("-o")+1]).write_bytes(b"operator")
        def invoke(target):
            web.run(["mock"],{},{"app":"应用 A","slug":"dispatch","url":"https://dispatch.apps.example.org/"},"web-publish",target,"e"*64)
        with patch.object(web.subprocess,"run",side_effect=build) as compile_go,patch.object(web.subprocess,"Popen") as ssh:
            with self.assertRaises(SystemExit):
                invoke("other/web-publish")
            compile_go.assert_not_called()
            ssh.assert_not_called()
            proc=ssh.return_value.__enter__.return_value
            proc.stdout=io.StringIO("已完成 · 模拟\nWEB_READY\n")
            proc.wait.return_value=0
            invoke("dispatch/web-publish")
            command=shlex.split(ssh.call_args.args[0][-1])
            self.assertEqual(command[-7:],["dispatch",hashlib.sha256(b"operator").hexdigest(),
                             "web-publish","应用 A","e"*64,"dispatch/web-publish","apps.example.org"])
            self.assertFalse(Path(ssh.call_args.kwargs["stdin"].name).exists())

    def test_acceptance_needs_verified_web_entry(self):
        with contextlib.redirect_stdout(io.StringIO()):
            for line in ("已完成 · 已受理发布\n","检查完成 · 入口仍为机器人\n","缺少管理权限 · 模拟\n"):
                self.assertFalse(web.progress([line],self.root,"web-status"))
            self.assertTrue(web.progress(["WEB_READY\n"],self.root,"web-status"))
            with self.assertRaises(SystemExit):
                web.progress(["WEB_READY\n"],self.root,"web-authorize")
