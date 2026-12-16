"""Offline safety tests. No DNS, SSH, Docker engine, database or live QR."""
from contextlib import redirect_stdout, redirect_stderr
import hashlib
import io
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from fixture_app import app


class Starter(unittest.TestCase):
    def setUp(self):
        guard = patch.object(app.local_config, "require_target")
        guard.start()
        self.addCleanup(guard.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir,Path.cwd())
        os.chdir(tmp.name)
        self.p = app.profile("模拟甲", "sales-dashboard")
        self.slug = self.p["SLUG"]
        self.root = Path.cwd() / self.slug
        self.files = app.render(self.p)
        app.project(self.root, self.files, True)
        os.chdir(self.root)
        data=b"\x7fELFdummy"
        Path("deploy/build").mkdir()
        Path("deploy/build",self.slug).write_bytes(data)
        Path("deploy/build/SHA256SUMS").write_text(hashlib.sha256(data).hexdigest()+"  "+self.slug)
        self.terms="https://letsencrypt.org/documents/example.pdf"

    def argv(self, stage, confirmed=True):
        args = ["new_app.py","模拟甲","--slug",self.slug,"--stage",stage,"--parent",str(self.root.parent),
                "--host",app.VM_HOST]
        if confirmed:
            d=app.describe(self.p,self.root,host=app.VM_HOST)
            args.extend(["--confirmed-plan",app.plan_id(d)])
        return args

    def test_plan_first_no_side_effects(self):
        out=io.StringIO()
        with patch.object(app,"run") as run, patch.object(app,"render") as render, \
                patch.object(app.subprocess,"check_output") as query, redirect_stdout(out), redirect_stderr(io.StringIO()), \
                patch.object(sys,"argv",["new_app.py","仓库盘点","--slug","stock-count","--directory","仓库项目"]):
            app.main()
            run.assert_not_called()
            render.assert_not_called()
            query.assert_not_called()
        self.assertFalse(Path("仓库项目").exists())
        for value in ("待确认","尚未联机核查","仓库项目","stock-count.apps.example.org","stock_count_runtime",
                      "stock-count:local","stock-count-app-1","stock-count_outbound","/opt/stock-count/",
                      "zz-stock-count.conf","/etc/cron.d/stock-count","stock-count-renewed"):
            self.assertIn(value,out.getvalue())
        self.assertNotIn("order-log",out.getvalue())
        self.assertNotRegex(out.getvalue(),"组织|企业|成员|浏览器")
        self.assertIn("本人扫码",out.getvalue())
        for directory in ("backend/","web/","feishu-setup/","deploy/"):
            self.assertIn(directory,out.getvalue())

    def test_old_form_needs_no_organization_confirmation(self):
        out=io.StringIO()
        with patch.object(sys,"argv",self.argv("plan")+["--organization","陌生机构"]), \
                redirect_stdout(out), redirect_stderr(io.StringIO()):
            app.main()
        self.assertNotRegex(out.getvalue(),"组织|企业|成员|陌生机构")
        legacy = dict(app.describe(self.p,self.root,host=app.VM_HOST),organization="陌生机构")
        args = self.argv("inspect",False)+["--organization","陌生机构","--confirmed-plan",app.plan_id(legacy)]
        with patch.object(sys,"argv",args), patch.object(app,"inspect_target") as inspect:
            app.main()
            inspect.assert_called_once()

    def test_registration_reports_qr_and_requires_single_receipt(self):
        digest=hashlib.sha256(b"cli_synthetic").hexdigest()
        msg="APP_FINGERPRINT="+digest+"\n"
        for reply in (msg, "", msg*2,"APP_FINGERPRINT=invalid\n"):
            with patch.object(app.subprocess,"Popen") as popen,redirect_stdout(io.StringIO()) as out:
                proc=popen.return_value.__enter__.return_value
                proc.stdout=io.StringIO("QR ready build/register-fake/scan.png expires 12:00\n"+reply)
                proc.wait.return_value=0
                cmd=["go","run",".","--create-"+self.slug]
                if reply==msg:
                    self.assertEqual(app.run(cmd),digest)
                else:
                    with self.assertRaisesRegex(SystemExit,"不要重新扫码"):
                        app.run(cmd)
                self.assertIn("请用手机飞书扫码",out.getvalue())
                self.assertIn("scan.png expires 12:00",out.getvalue())
                self.assertNotRegex(out.getvalue(),"组织|企业|成员|浏览器|APP_FINGERPRINT|"+digest)

    def test_slug_and_directory(self):
        for slug in ("bad;echo","a--b","-abc","pg-secret","abc-","a_b","A","42","fs-abcdef012345","a"*56,""):
            with self.assertRaises(SystemExit):
                app.profile("报价助手",slug)
        for name in ("../go","/tmp","test/sub","..",".git","a\nb",""):
            with self.assertRaises(SystemExit):
                app.project_path(".",name)
        self.assertEqual(app.profile("订单日志","order-log")["DB"],"order_log")
        self.assertEqual(app.profile("订单日志","topic-digest")["HOST"],"topic-digest.apps.example.org")
        self.assertEqual(app.profile("Stock Count")["SLUG"],"stock-count")
        with self.assertRaises(SystemExit):
            app.profile("任意中文名")
        self.assertRegex(app.profile("历史项目",legacy=True)["SLUG"],r"^fs-[a-f0-9]{12}$")

    def test_no_contact_without_matching_confirmation(self):
        with patch.object(app,"run") as run, patch.object(app.subprocess,"check_output") as query, \
                patch.object(app,"render") as render:
            for stage in set(app.STAGES)-{"plan"}:
                with patch.object(sys,"argv",self.argv(stage,False)),self.assertRaisesRegex(SystemExit,"定稿"):
                    app.main()
            for extra in (["--host","other.invalid"],["--slug","another-name"],["--environment","正式"],
                          ["--host",""],["--directory","其他目录"]):
                with patch.object(sys,"argv",self.argv("check-build")+extra),self.assertRaises(SystemExit):
                    app.main()
            query.assert_not_called()
            render.assert_not_called()
            run.assert_not_called()

    def test_merged_check_build_and_stop(self):
        app.init_repo(self.root)
        for fail in ("主机","域名","构建",None):
            out=io.StringIO()
            actions=[]
            def record(label):
                def call(*args,**kw):
                    actions.append(label)
                    if label==fail:
                        raise SystemExit("模拟冲突")
                return call
            with patch.object(sys,"argv",self.argv("check-build")),redirect_stdout(out), \
                    patch.object(app,"inspect_target",record("主机")),patch.object(app,"extra_names"),patch.object(app,"available_domain",record("域名")), \
                    patch.object(app,"check_build",record("构建")),patch.object(app.subprocess,"check_output",side_effect=AssertionError):
                if fail:
                    with self.assertRaises(SystemExit):
                        app.main()
                    self.assertEqual(actions,["主机","域名","构建"][:["主机","域名","构建"].index(fail)+1])
                    self.assertIn("已暂停",out.getvalue())
                    self.assertNotIn("已完成 · 前后端",out.getvalue())
                else:
                    app.main()
                    self.assertEqual(actions[:3],["主机","域名","构建"])
                    self.assertEqual(out.getvalue().count("进行中 ·"),out.getvalue().count("已完成 ·"))
                    self.assertNotIn("organization",app.read_record(self.root))

    def test_existing_remote_directory(self):
        with patch.object(app.subprocess,"check_output",return_value="Existing target. Check the existing release and registration receipt.\n"), \
                patch.object(app,"run") as run,redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(SystemExit,"已有同名"):
                app.inspect_target(self.p,self.files,fresh=True)
            app.inspect_target(self.p,self.files,fresh=False)
            run.assert_not_called()

    def test_authoritative_dns_collision_or_unavailable(self):
        free=";; ->>HEADER<<- opcode: QUERY, status: NXDOMAIN, id: 1\n;; flags: qr aa; QUERY: 1, ANSWER: 0, AUTHORITY: 1\napps.example.org. 60 IN SOA ns1.example. root.example.\n"
        for second in (free,free.replace("NXDOMAIN","NOERROR"),free.replace(" aa",""),free.replace("ANSWER: 0","ANSWER: 1"),""):
            with patch.object(app.subprocess,"check_output",side_effect=["ns1.example.\nns2.example.",free,second]):
                if second==free:
                    app.available_domain(self.p["HOST"])
                else:
                    with self.assertRaises(SystemExit):
                        app.available_domain(self.p["HOST"])

    def test_host_checks_stubbed_docker(self):
        script=Path(app.__file__).with_name("check_names.bash").read_text()
        stub="""docker() {
          if [[ "$FAIL" = error ]]; then return 99; fi
          if [[ -n "$FAIL" && "$*" == *"$FAIL"* ]];then echo occupied;fi
          return 0
        }
        """
        for fail in ("","project=sales-dashboard","/sales-dashboard-app-1","sales-dashboard:local",
                     "sales-dashboard_outbound","sales_dashboard_runtime","datname='sales_dashboard'","error"):
            result=subprocess.run(["bash","-c",stub+script,"stub",self.slug,self.p["DB"]],capture_output=True,
                                  env={"FAIL":fail,"PATH":os.environ["PATH"]})
            self.assertEqual(result.returncode==0,fail=="",fail)

    def test_repository_metadata_and_local_conflict(self):
        Path(".git").mkdir()
        Path(".git/config").write_text("never-include-git")
        app.project(self.root,self.files,False)
        self.assertNotIn(b"never-include-git",app.bundle(self.p))
        Path("unexpected.txt").write_text("preserve")
        with patch.object(sys,"argv",self.argv("check-build")),patch.object(app,"inspect_target") as inspect, \
                redirect_stdout(io.StringIO()),self.assertRaises(SystemExit):
            app.main()
        inspect.assert_not_called()
        self.assertEqual(Path("unexpected.txt").read_text(),"preserve")

    def test_names(self):
        for name in ("", "x/../../y", "a\n--stage", "<x>", "x;exit", "a"*41, "样例甲","样例乙","样例 Codex"):
            with self.assertRaises(SystemExit):
                app.profile(name)
        second=app.profile("模拟乙", "stock-count")
        for key in ("HOST","SLUG","DB"):
            self.assertNotEqual(second[key],self.p[key])
        self.assertEqual(app.profile("ＡBC")["SLUG"],app.profile("abc")["SLUG"])
        self.assertNotIn("模拟甲",str(app.render(second)))

    def test_existing_and_modified(self):
        app.project(self.root, self.files, True)
        Path("backend/main.go").write_text("custom")
        with self.assertRaises(SystemExit):
            app.project(self.root,self.files,True)
        self.assertEqual(Path("backend/main.go").read_text(),"custom")
        link=self.root.parent/"other"
        link.symlink_to(self.root)
        with self.assertRaises(SystemExit):
            app.project(link,self.files,True)

    def test_bundle(self):
        Path("deploy/build/private.secret").write_text("should never ship")
        first=app.bundle(self.p)
        self.assertNotIn(b"should never ship",first)
        self.assertEqual(app.bundle(self.p),first)
        with tarfile.open(fileobj=io.BytesIO(first)) as archive:
            names=archive.getnames()
            self.assertEqual(len(names),15)
            for f in names:
                self.assertTrue(f.startswith(("control/","release/")))
                self.assertTrue(archive.getmember(f).isfile())
                self.assertNotIn("runtime",f)
            for line in archive.extractfile("control/SHA256SUMS").read().decode().splitlines():
                digest,filename=line.split()
                self.assertEqual(hashlib.sha256(archive.extractfile(filename).read()).hexdigest(),digest)
        Path("deploy/build",self.slug).write_bytes(b"changed")
        with self.assertRaises(SystemExit):
            app.bundle(self.p)

    def test_approval_boundary(self):
        with patch.object(app,"run") as execute, patch.object(app,"dns") as dns:
            for stage in set(app.STAGES)-{"plan","check-build","inspect","prepare","verify"}:
                with patch.object(sys,"argv",self.argv(stage)+["--approved-target","other/"+stage]):
                    with self.assertRaises(SystemExit):
                        app.main()
            with self.assertRaises(SystemExit):
                app.remote(self.p,"provision",None)
            with self.assertRaises(SystemExit):
                app.remote(self.p,"launch",None)
            execute.assert_not_called()
            dns.assert_not_called()

    def sequence(self,stop):
        steps=[]
        def simulate(cmd,**kw):
            if cmd[0]=="ssh":
                args=shlex.split(cmd[-1])
                self.assertEqual(args[:2],["bash","-c"])
                step="names" if args[3]=="check-names" else args[4]
                if step=="bootstrap":
                    self.assertEqual(args[5],hashlib.sha256(kw["input"]).hexdigest())
            elif cmd[0]=="sh":
                step=cmd[-1]
            elif cmd[0]=="go":
                self.assertEqual(cmd,["go","run",".","--create-"+self.slug])
                self.assertEqual(kw["cwd"],self.root/"feishu-setup")
                self.assertEqual(kw["env"]["GOWORK"],"off")
                step="register"
            else:
                self.fail("Unexpected command")
            steps.append(step)
            if step==stop:
                raise subprocess.CalledProcessError(1,"fake")
        with patch.object(app,"run",simulate),patch.object(app,"dns"),patch.object(app.subprocess,"check_output",side_effect=AssertionError):
            if stop:
                with self.assertRaises(subprocess.CalledProcessError):
                    app.remote(self.p,"provision",self.terms)
            else:
                app.remote(self.p,"provision",self.terms)
        return steps

    def test_launch_and_verification(self):
        with patch.object(app,"run") as ops, patch.object(app,"dns"), patch.object(app.subprocess,"check_output",return_value="401") as get:
            app.remote(self.p,"launch",None,"f"*64)
            remote=shlex.split(ops.call_args_list[0].args[0][-1])
            self.assertEqual(remote[4],"launch")
            self.assertEqual(remote[-1],"f"*64)
            self.assertEqual(ops.call_args_list[1].args[0][-1],"ready")
            self.assertTrue(get.call_args.args[0][-1].endswith("/auth/me"))
            get.return_value="200"
            with self.assertRaises(SystemExit):
                app.remote(self.p,"verify",None)

    def test_host_compares_receipt_with_local_fingerprint(self):
        script=Path("deploy/vm.bash").read_text()
        check=script.split("<<'PY_CHECK'\n",1)[1].split("\nPY_CHECK",1)[0]
        private=Path("private")
        private.mkdir()
        (private/"runtime.json").write_text('{"app":{"app_id":"cli_synthetic"}}')
        digest=hashlib.sha256(b"cli_synthetic").hexdigest()
        for value in (digest,"a"*64,""):
            result=subprocess.run([sys.executable,"-I","-c",check,value],capture_output=True)
            self.assertEqual(result.returncode==0,value==digest)
            self.assertNotIn(b"cli_synthetic",result.stderr+result.stdout)

    def test_dns_guard(self):
        with patch.object(app.subprocess,"check_output",side_effect=["192.0.2.42", "::1"]):
            with self.assertRaises(SystemExit):
                app.dns(self.p["HOST"])

    def test_proxy_dns(self):
        for results, ok in (([["192.0.2.42"], []], True), ([[], []], False),
                            ([["192.0.2.42"], ["::1"]], False), ([["192.0.2.1"], []], False)):
            with patch.object(app.subprocess, "check_output", side_effect=["198.18.0.56", "2001:2::b7"]), patch.object(app, "public_dns", side_effect=results):
                if ok:
                    app.dns(self.p["HOST"])
                else:
                    with self.assertRaises(SystemExit):
                        app.dns(self.p["HOST"])

    def test_direct_dns(self):
        with patch.object(app.subprocess, "check_output", side_effect=["192.0.2.42", ""]), patch.object(app, "public_dns") as public:
            app.dns(self.p["HOST"])
            public.assert_not_called()

    def test_order_and_interrupts(self):
        expected=["names","bootstrap","challenge","cleanup","https","pending","database","registration_check","register"]
        self.assertEqual(self.sequence(None),expected)
        for step in ("names","bootstrap","challenge","https","database","registration_check","register"):
            index=expected.index(step)+(2 if step=="challenge" else 1)
            self.assertEqual(self.sequence(step),expected[:index])
        for file in Path("deploy").glob("*.bash"):
            subprocess.run(["bash","-n",str(file)],check=True)
        for file in Path("deploy").glob("*.bash"):
            lines=file.read_text().splitlines()
            for i,line in enumerate(lines):
                if line.startswith("python3 ") and "<<" in line:
                    end=lines.index(line.split("<<")[-1].strip("'"),i+1)
                    compile("\n".join(lines[i+1:end]),str(file),"exec")

if __name__=="__main__":
    unittest.main()
