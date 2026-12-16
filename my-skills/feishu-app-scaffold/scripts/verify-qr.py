"""Test ONLY synthetic PNGs created by TestQR (requires Pillow and zxing-cpp)."""
import base64
import gzip
import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from PIL import Image
import zxingcpp

for kind in ["tenant", "user"]:
    result = zxingcpp.read_barcode(Image.open(Path(sys.argv[1]) / (kind + ".png")))
    url = urlsplit(result.text)
    fields = parse_qs(url.query, keep_blank_values=True)
    assert url.netloc == "accounts.feishu.cn" and url.path == "/page/launcher"
    assert fields["mock"] == ["1"]
    assert fields["clientID"] == ["cli_testonly123"] and "createOnly" not in fields
    assert set(fields) <= {"mock", "clientID", "addons", "source", "tp", "from"}
    raw = base64.urlsafe_b64decode(fields["addons"][0] + "===")
    assert json.loads(gzip.decompress(raw)) == {
        "preset": False, "scopes": {kind: ["wiki:node:retrieve"]}
    }
    print(kind, "PNG decoded; existing app, exact single scope, no preset or callbacks")
