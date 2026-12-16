"""Offline release tests. The optional database test only touches an isolated local container."""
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
import time
import unittest
from unittest.mock import patch
from fixture_app import app
import release
import release_host as host

OLD = "sha256:"+"a"*64
NEW = "sha256:"+"b"*64


class Release(unittest.TestCase):
    def setUp(self):
        guard = patch.object(app.local_config, "require_target")
        guard.start()
        self.addCleanup(guard.stop)
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()/"测试仓库"
        self.p=app.profile("运费报价","freight-quotes")
        self.plan=app.describe(self.p,self.root,host=app.VM_HOST)
        self.files=app.render(self.p)
        app.project(self.root,self.files,True)
        self.data=app.init_record(self.root,self.plan)
        self.addCleanup(os.chdir,Path.cwd())

    def bind(self):
        self.update(verified=True,app_fingerprint="f"*64)

    def update(self,**values):
        updated={**self.data,**values}
        app.write_record(self.root,updated,previous=self.data)
        self.data=updated

    def invoke(self,action,*args):
        argv=["release.py","--project",str(self.root),"--action",action,*args]
        with patch.object(sys,"argv",argv),contextlib.redirect_stdout(io.StringIO()):
            release.main()

    def test_one_environment(self):
        self.assertEqual(self.data["purpose"],"")
        self.assertNotIn("environment",self.data)
        self.update(purpose="正式使用")
        record,_=release.load(self.root)
        for k in self.plan.keys()-{"purpose"}:
            self.assertEqual(record[k],self.plan[k])
        self.assertEqual(self.data["database"],"freight_quotes")
        for value in ("app_secret","runtime_pw","password","access_token","open_id"):
            self.assertNotIn(value,(self.root/"app.yaml").read_text())

    def test_record_lifecycle(self):
        with patch.object(app,"remote",return_value="f"*64) as remote, contextlib.redirect_stdout(io.StringIO()):
            args=["new_app.py",self.data["app"],"--slug",self.data["slug"],
                  "--parent",str(self.root.parent),"--directory",self.root.name,"--host",app.VM_HOST,
                  "--confirmed-plan",app.plan_id(self.plan)]
            register=args+["--stage","register","--approved-target","freight-quotes/register"]
            launch=args+["--stage","launch","--approved-target","freight-quotes/launch"]
            with patch.object(app,"bundle",return_value=b"fixture"), \
                    patch.object(app.feishu_web,"recover",side_effect=SystemExit("缺少扫码回执")):
                for extra in ([], ["--app-fingerprint","a"*64]):
                    with patch.object(sys,"argv",launch+extra),self.assertRaisesRegex(SystemExit,"缺少扫码回执"):
                        app.main()
            remote.assert_not_called()
            with patch.object(sys,"argv",register):
                app.main()
                with self.assertRaisesRegex(SystemExit,"禁止重复创建"):
                    app.main()
            self.assertEqual(app.read_record(self.root)["app_fingerprint"],"f"*64)
            self.assertFalse(app.read_record(self.root)["verified"])
            with patch.object(sys,"argv",launch+["--app-fingerprint","a"*64]),self.assertRaisesRegex(SystemExit,"不符"):
                app.main()
            self.assertEqual(remote.call_count,1)
            with patch.object(sys,"argv",launch):
                app.main()
            self.assertEqual(remote.call_args.args[-1],"f"*64)
            self.assertFalse(app.read_record(self.root)["verified"])
            self.assertEqual(app.read_record(self.root)["app_fingerprint"],"f"*64)
            with patch.object(sys,"argv",args+["--stage","verify"]), \
                    patch.object(app.feishu_web,"run",return_value=False) as check:
                with self.assertRaisesRegex(SystemExit,"默认网页入口"):
                    app.main()
                self.assertEqual(check.call_args.args[3],"web-status")
                self.assertFalse(app.read_record(self.root)["verified"])
                check.return_value=True
                remote.side_effect=SystemExit("no mobile session")
                with self.assertRaises(SystemExit):
                    app.main()
                self.assertFalse(app.read_record(self.root)["verified"])
                remote.side_effect=None
                app.main()
            self.assertTrue(release.load(self.root)[0]["verified"])

    def test_receipt_recovery_and_web_steps_do_not_ask_for_id(self):
        args=["new_app.py",self.data["app"],"--slug",self.data["slug"],"--parent",str(self.root.parent),
              "--directory",self.root.name,"--host",app.VM_HOST,"--confirmed-plan",app.plan_id(self.plan)]
        with patch.object(app,"bundle",return_value=b"fixture"), patch.object(app,"remote") as remote, \
                patch.object(app.feishu_web,"recover",return_value="c"*64) as recover, \
                patch.object(app.feishu_web,"run") as web, contextlib.redirect_stdout(io.StringIO()) as out:
            for stage in ("launch","web-status","web-authorize","web-configure","web-publish"):
                argv=args+["--stage",stage,"--approved-target","freight-quotes/"+stage]
                with patch.object(sys,"argv",argv):
                    app.main()
            recover.assert_called_once_with(app.SSH,"freight-quotes",hashlib.sha256(b"fixture").hexdigest())
            self.assertEqual(remote.call_args.args[-1],"c"*64)
            self.assertEqual(web.call_count,4)
            self.assertTrue(all(c.args[-1]=="c"*64 for c in web.call_args_list))
            self.assertNotRegex(out.getvalue(),"App ID|cli_|查询组织")
            self.assertFalse(app.read_record(self.root)["verified"])

    def test_legacy_organization_is_preserved_but_not_required(self):
        self.assertNotIn("organization",release.load(self.root)[0])
        for historical in ("旧备注",""):
            self.update(organization=historical)
            self.assertEqual(release.load(self.root)[0]["organization"],historical)
            self.assertEqual(app.validate_record(self.root,self.plan),self.data)
        self.update(organization=[])
        with self.assertRaises(SystemExit):
            release.load(self.root)

    def test_tampering(self):
        self.update(deploy="/opt/other")
        with self.assertRaises(SystemExit):
            release.load(self.root)
        self.update(deploy=self.plan["deploy"],app_secret="forbidden")
        with self.assertRaises(SystemExit):
            release.load(self.root)

    def test_unapproved_or_unverified(self):
        with patch.object(release,"request") as remote,patch.object(release,"build") as build:
            self.invoke("plan")
            with self.assertRaises(SystemExit):
                self.invoke("publish","--approved-target","freight-quotes/publish")
            self.bind()
            for action in ("backup","publish","rollback"):
                with self.assertRaises(SystemExit):
                    self.invoke(action,"--approved-target","other/"+action)
            remote.assert_not_called()
            build.assert_not_called()

    def test_source_edits_without_reinitialization(self):
        self.bind()
        file=self.root/"web/src/App.vue"
        file.write_text("changed")
        with patch.object(release,"request",return_value={"image":NEW}) as remote, \
                patch.object(release,"build",return_value=b"payload"),patch.object(app,"project") as create:
            self.invoke("publish","--approved-target","freight-quotes/publish")
            self.assertEqual(remote.call_args.args[3],b"payload")
            create.assert_not_called()
            self.assertEqual(file.read_text(),"changed")

    def test_failed_check_never_uploads(self):
        self.bind()
        (self.root/"deploy/compose.yaml").write_text("other")
        with patch.object(release,"request") as remote,self.assertRaises(SystemExit):
            self.invoke("publish","--approved-target","freight-quotes/publish")
        remote.assert_not_called()

    def test_backup_gate(self):
        self.bind()
        (self.root/"add.sql").write_text("SELECT 1")
        token="a"*32+".dump"
        with patch.object(release,"request",side_effect=[{"backup_file":token},{"image":NEW}]) as remote, \
                patch.object(release,"build",return_value=b"payload") as build:
            for _ in range(2):
                with self.assertRaises(SystemExit):
                    self.invoke("publish","--approved-target","freight-quotes/publish")
            build.assert_not_called()
            self.assertEqual([x.args[0] for x in remote.call_args_list],["backup"])
            self.invoke("publish","--approved-target","freight-quotes/publish","--schema-applied")
            self.assertEqual(remote.call_args.args[-1],token)
            self.assertEqual(app.read_record(self.root)["schema_hash"],app.schema_hash(self.root))

    def test_backup_failure_blocks_release(self):
        self.bind()
        (self.root/"add.sql").write_text("SELECT 1")
        with patch.object(release,"request",side_effect=subprocess.CalledProcessError(1,"backup")), \
                patch.object(release,"build") as build,self.assertRaises(subprocess.CalledProcessError):
            self.invoke("publish","--approved-target","freight-quotes/publish")
        self.assertFalse(app.read_record(self.root)["backup_file"])
        build.assert_not_called()

    def test_remote_command_and_receipt(self):
        self.bind()
        with patch.object(subprocess,"check_output",return_value=b"{}") as remote:
            with self.assertRaises(SystemExit):
                release.request("publish",self.data,self.files,b"payload")
            args=shlex.split(remote.call_args.args[0][-1])
            self.assertEqual(args[:3],["python3","-I","-c"])
            self.assertEqual(args[4:7],["publish","freight-quotes",app.DOMAIN])
            self.assertEqual(args[-3], self.files["deploy/verify.bash"].decode())
            self.assertEqual(args[-2],hashlib.sha256(b"payload").hexdigest())
            self.assertEqual(remote.call_args.kwargs["input"],b"payload")
            compile(args[3],"release_host.py","exec")

    def test_release_health_requires_runtime_checks(self):
        verifier = self.files["deploy/verify.bash"].decode()
        target = host.Target("freight-quotes",app.DOMAIN,verifier)
        with patch.object(host,"command",side_effect=["204","200","401",subprocess.CalledProcessError(1,"verify")]) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                target.healthy()
            self.assertEqual(run.call_args.args,("bash","-c",verifier,"verify","runtime"))

    def test_no_recreate_on_identical_image(self):
        target=host.Target("freight-quotes",app.DOMAIN)
        with patch.object(target,"switch") as switch,patch.object(target,"healthy"),patch.object(host,"command") as run:
            self.assertEqual(target.replace(OLD,OLD),"unchanged")
            switch.assert_not_called()
            run.assert_not_called()

    def test_rollback_checks_known_version(self):
        target=host.Target("freight-quotes",app.DOMAIN)
        target.backup=self.root
        with patch.object(target,"image",return_value=OLD):
            with self.assertRaises(RuntimeError):
                target.previous_image()
            (self.root/"previous-image").write_text(NEW)
            with self.assertRaises(RuntimeError):
                target.previous_image()
            (self.root/"previous-image").write_text(OLD)
            self.assertEqual(target.previous_image(),OLD)

    def test_image_switch_and_recovery(self):
        for fail in (0,1,2):
            target=host.Target("freight-quotes",app.DOMAIN)
            target.backup=self.root
            attempts=[]
            def switch(image):
                attempts.append(image)
                if len(attempts)<=fail:
                    raise RuntimeError("not healthy")
            with patch.object(host,"command"),patch.object(target,"switch",side_effect=switch):
                if fail:
                    with self.assertRaisesRegex(RuntimeError,"已恢复" if fail==1 else "未恢复"):
                        target.replace(OLD,NEW)
                else:
                    self.assertEqual(target.replace(OLD,NEW),"switched")
            self.assertEqual(attempts,[NEW,OLD] if fail else [NEW])

    @unittest.skipUnless(os.environ.get("TEST_LOCAL_PG")=="1","opt in to isolated temporary PostgreSQL")
    def test_real_dump_restore(self):
        self.assertFalse(os.environ.get("DOCKER_HOST"))
        self.assertTrue(host.command("docker","context","inspect","--format","{{.Endpoints.docker.Host}}").startswith("unix://"))
        cid=host.command("docker","run","--rm","--pull=never","-d","--network","none","--tmpfs","/var/lib/postgresql/data",
                         "-e","POSTGRES_HOST_AUTH_METHOD=trust","postgres:16-alpine")
        self.addCleanup(host.command,"docker","stop","--time","2",cid)
        for _ in range(40):
            if not subprocess.run(["docker","exec",cid,"pg_isready","-h","127.0.0.1","-U","postgres"],stdout=subprocess.PIPE).returncode:
                break
            time.sleep(0.5)
        cmd=["docker","exec","-u","postgres",cid,"psql","-XAt","-v","ON_ERROR_STOP=1","-U","postgres"]
        host.command(*cmd,"-c","create database freight_quotes")
        host.command(*cmd,"-d","freight_quotes","-c","create table probe as select 23 as id")
        real=subprocess.run
        def local(args,**kw):
            self.assertEqual(args[:2],["docker","exec"])
            self.assertIn("pgdb",args)
            return real([cid if arg=="pgdb" else arg for arg in args],**kw)
        with patch.object(subprocess,"run",local):
            name=host.backup_database("freight_quotes",self.root)
        host.verify_backup(self.root,name)
        host.command(*cmd,"-c","create database restore_check")
        with (self.root/name).open("rb") as data:
            host.command("docker","exec","-i","-u","postgres",cid,"pg_restore","--exit-on-error","-U","postgres",
                         "-d","restore_check",stdin=data)
        self.assertEqual(host.command(*cmd,"-d","restore_check","-c","select id from probe"),"23")
        (self.root/name).write_bytes(b"truncated")
        with self.assertRaises(RuntimeError):
            host.verify_backup(self.root,name)


if __name__=="__main__":
    unittest.main()
