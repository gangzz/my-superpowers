"""Project layout regressions. All paths and Git operations stay in temporary folders."""
from pathlib import Path
import hashlib
import io
import json
import os
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from fixture_app import app
import project_tree
import release


class ProjectLayout(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        self.base = Path(temp.name).resolve()
        self.root = self.base / "客户回访"
        self.p = app.profile("回访记录", "customer-follow-up")
        self.files = app.render(self.p)
        self.plan = app.describe(self.p, self.root, host=app.VM_HOST)
        app.project(self.root,self.files,True)
        app.init_repo(self.root)
        self.data = app.init_record(self.root,self.plan)

    def test_four_peers_and_module_boundaries(self):
        self.assertEqual({p.name for p in self.root.iterdir() if p.is_dir()},
                         {".git","backend","web","feishu-setup","deploy"})
        self.assertEqual({p.name for p in self.root.iterdir() if p.is_file()},
                         {".gitignore","README.md","go.work","go.work.sum","app.yaml"})
        for path in ("backend/auth/schema.sql","backend/main.go","web/src/feishu.ts",
                     "web/src/App.vue","web/test/test-ui.mjs","deploy/check.sh","feishu-setup/register.go"):
            self.assertTrue((self.root/path).is_file())
        self.assertNotIn(b"larksuite",self.files["backend/go.mod"])
        self.assertNotIn(b"pgx",self.files["feishu-setup/go.mod"])
        self.assertIn(b"larksuite",self.files["feishu-setup/go.mod"])
        self.assertEqual(json.loads(self.files["web/package-lock.json"])["name"], self.p["SLUG"])
        self.assertNotIn(b"order-log",b"".join(self.files.values()))
        self.assertNotIn(b"/Users/",b"".join(self.files.values()))
        self.assertEqual(release.load(self.root),(self.data,self.files))

    def test_clean_build_copies_business_edits_only(self):
        for name in ["backend/extra.go","web/src/extra.ts","reports/other.go","web/dist/bundle.js",
                     "web/node_modules/fake/module.js","deploy/build/fake","web/.env.local"]:
            path=self.root/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text("local")
        work=self.base/"work"
        project_tree.copy_inputs(self.root,work,self.files,updating=True)
        self.assertEqual((work/"backend/extra.go").read_text(),"local")
        self.assertEqual((work/"web/src/extra.ts").read_text(),"local")
        for name in ("reports","web/dist","web/node_modules","deploy/build","web/.env.local","app.yaml",".git"):
            self.assertFalse((work/name).exists(),name)
        self.assertEqual(app.schema_hash(work), self.data["schema_hash"])
        (self.root/"reports/external.sql").write_text("select 1")
        with patch.object(app,"run") as commands, self.assertRaisesRegex(SystemExit,"SQL"):
            release.build(self.root,self.files,self.data)
        commands.assert_not_called()

    def test_changed_controls_and_symlinks_cannot_enter_build(self):
        script=self.root/"deploy/check.sh"
        script.write_text("exit 0")
        with patch.object(app,"run") as commands, self.assertRaisesRegex(SystemExit,"deploy/check.sh"):
            release.build(self.root,self.files,self.data)
        commands.assert_not_called()
        script.write_bytes(self.files["deploy/check.sh"])
        (self.root/"backend/other.go").symlink_to(self.root/"backend/main.go")
        with self.assertRaisesRegex(SystemExit,"符号链接"):
            release.build(self.root,self.files,self.data)

    def test_mixed_layout_is_not_reinterpreted(self):
        (self.root/"main.go").write_text("keep")
        with self.assertRaisesRegex(SystemExit,"混用"):
            release.load(self.root)
        self.assertEqual((self.root/"main.go").read_text(),"keep")
        self.assertEqual(app.read_record(self.root),self.data)

    def test_flat_project_keeps_its_paths_and_binding(self):
        old=self.base/"old"
        old.mkdir()
        (old/"main.go").touch()
        files=app.render(self.p,old)
        for name,content in files.items():
            path=old/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(content)
        self.assertNotIn("go.work",files)
        self.assertIn("web/App.vue",files)
        self.assertIn("cmd/plan/register.go",files)
        plan=app.describe(self.p,old,host=app.VM_HOST)
        record=dict(app.new_record(plan,old),app_fingerprint="a"*64,verified=True)
        app.write_record(old,record)
        app.project(old,files,False)
        self.assertEqual(release.load(old),(record,files))
        self.assertNotEqual(self.data["schema_hash"],record["schema_hash"])
        self.assertEqual(files["auth/schema.sql"],self.files["backend/auth/schema.sql"])
        os.chdir(old)
        with patch.object(app,"run",return_value="b"*64) as call:
            app.register(self.p,files)
            self.assertEqual(call.call_args.args[0][:3],["go","run","./cmd/plan"])
        binary=b"\x7fELFlegacy"
        (old/"build").mkdir()
        (old/"build"/self.p["SLUG"]).write_bytes(binary)
        (old/"build/SHA256SUMS").write_text(hashlib.sha256(binary).hexdigest()+"  "+self.p["SLUG"])
        with tarfile.open(fileobj=io.BytesIO(app.bundle(self.p))) as archive:
            self.assertEqual(archive.extractfile("release/schema.sql").read(),files["auth/schema.sql"])
        self.assertEqual(app.read_record(old),record)


if __name__ == "__main__":
    unittest.main()
