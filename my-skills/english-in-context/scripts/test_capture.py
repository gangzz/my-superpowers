import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import capture as c


PAYLOAD = dict(content="review", meaning="复习", type="word",
               example="We review the lesson.", target="review")


class Capture(unittest.TestCase):
    def test_validate_payload(self):
        self.assertEqual(c.prepare_item(PAYLOAD)["contexts"][0]["target_text"], "review")
        self.assertEqual(c.prepare_item(dict(content="review", meaning="复习", type="word"))["contexts"], [])
        for bad in [dict(PAYLOAD, raw="transcript"), dict(PAYLOAD, target="unknown"),
                    dict(PAYLOAD, example="See https://example.invalid"), dict(PAYLOAD, meaning="密码：demo")]:
            with self.assertRaises(ValueError):
                c.prepare_item(bad)

    def test_main_with_fixture_bridge(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = home/".config/english-in-context/bridge.path"
            config.parent.mkdir(parents=True)
            bridge = home/"test_bridge.py"
            output = home/"trace.jsonl"
            bridge.write_text("""
import json, os, pathlib, sys
assert sys.argv[1] == "--json"
with (pathlib.Path.home()/"trace.jsonl").open("a") as out:
    print(json.dumps([sys.argv[2],json.load(sys.stdin)]),file=out)
if os.getenv("REJECT") and sys.argv[2]=="--send":
    sys.exit(2)
print("已通过校验，未写入" if sys.argv[2]=="--check" else "拾词已收录")
""")
            config.write_text(str(bridge)+"\n")
            config.chmod(0o600)

            def run(*options, reject=False):
                return subprocess.run([sys.executable, "-B", str(Path(c.__file__).resolve()), *options],
                                      input=json.dumps(PAYLOAD), text=True, capture_output=True, timeout=8,
                                      env={**os.environ, "HOME": str(home), "REJECT": "1" if reject else ""})

            self.assertEqual(run().stdout.strip(), "已通过校验，未写入")
            self.assertEqual(run("--send").stdout.strip(), "拾词已收录")
            self.assertNotEqual(run("--send", reject=True).returncode, 0)
            calls = [json.loads(line) for line in output.read_text().splitlines()]
            self.assertEqual([mode for mode, _ in calls], ["--check", "--check", "--send", "--check", "--send"])
            self.assertTrue(all(obj == c.prepare_item(PAYLOAD) for _, obj in calls))
            config.chmod(0o644)
            self.assertNotEqual(run("--send").returncode, 0)
            self.assertFalse((home/".local").exists())


if __name__ == "__main__":
    unittest.main()
