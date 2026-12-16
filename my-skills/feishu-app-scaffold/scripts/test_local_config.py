"""No real host, profile, credential or network is required."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from fixture_app import app
import local_config


class LocalConfig(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name).resolve()
        self.path = self.home / ".config/my-superpowers/local.json"
        self.path.parent.mkdir(parents=True)
        self.example = json.loads((app.ASSETS.parent/"local.example.json").read_text())
        self.example["display_name"] = "Private User"

    def write(self):
        self.path.write_text(json.dumps(self.example))
        self.path.chmod(0o600)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-B", str(Path(app.__file__).resolve()), "Stock", *args],
                              cwd=self.home, env=dict(os.environ, HOME=str(self.home)),
                              capture_output=True, text=True, timeout=5)

    def test_no_profile_is_offline_only(self):
        plan = self.run_cli()
        self.assertEqual(plan.returncode, 0, plan.stderr)
        self.assertIn("缺少本机配置", plan.stdout)
        self.assertNotIn("https://", plan.stdout)
        self.assertNotIn("plan_id=", plan.stderr)
        result = self.run_cli("--stage", "inspect", "--host", "other.example.org")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("尚未配置", result.stderr)
        self.assertFalse(self.path.exists())

    def test_profile_privacy_and_permissions(self):
        self.write()
        plan = self.run_cli()
        self.assertIn("https://stock.apps.example.org/", plan.stdout)
        self.assertIn(str(self.home/"projects"/"stock"), plan.stdout)
        self.assertNotIn("Private User", plan.stdout+plan.stderr)
        result = self.run_cli("--stage", "inspect", "--host", "vm.example.org")
        self.assertIn("禁止联机", result.stderr)
        self.path.chmod(0o644)
        with self.assertRaises(SystemExit):
            local_config.load(self.path)
        self.path.chmod(0o600)
        link = self.home/"other.json"
        link.symlink_to(self.path)
        with self.assertRaises(SystemExit):
            local_config.load(link)

    def test_bad_values_do_not_reach_templates(self):
        for key, value in (("host","host.invalid;id"), ("domain","other.invalid/path"),
                           ("domain","bad\n.example"), ("ipv4","127.0.0.1"),
                           ("database_gateway","other"), ("bridge_gateway","8.8.8.8"),
                           ("project_parent","not-absolute"), ("access_token","not-stored")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                local_config.validate({"feishu":{**self.example["feishu"],key:value}})
        with self.assertRaises(SystemExit):
            app.profile("样例甲","other")
        with self.assertRaises(SystemExit):
            app.profile("另一个项目","blocked-demo")

    def test_public_example_and_custom_deployment_are_separate(self):
        self.example["feishu"].update(host="box.example.net", domain="company.example.net",
                                       ipv4="203.0.113.36", bridge_gateway="10.40.0.1",
                                       database_gateway="10.50.0.1")
        self.write()
        output = self.run_cli()
        self.assertIn("stock.company.example.net", output.stdout)
        self.assertIn("box.example.net", output.stdout)
        self.assertNotIn("apps.example.org", output.stdout)
        command = "import new_app as a,sys;sys.stdout.buffer.write(b'\\n'.join(a.render(a.profile('Stock')).values()))"
        data = subprocess.check_output([sys.executable,"-B","-c",command],cwd=Path(app.__file__).parent,
                                       env=dict(os.environ, HOME=str(self.home)))
        for value in (b"203.0.113.36", b"10.40.0.1", b"10.50.0.1", b"db.company.example.net",
                      b"stock.company.example.net", b"root@box.example.net"):
            self.assertIn(value, data)
        for value in (b"Private User",b"apps.example.org",b"192.0.2.42",str(self.home).encode()):
            self.assertNotIn(value,data)
