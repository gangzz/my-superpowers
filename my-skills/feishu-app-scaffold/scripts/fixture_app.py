"""Keep all offline unit tests independent of the user's local defaults."""
import json
from pathlib import Path
from unittest.mock import patch

import local_config


def example():
    data = json.loads((Path(__file__).resolve().parents[1]/"assets/local.example.json").read_text())
    data["feishu"].update(reserved_names=["样例甲", "样例乙", "样例 Codex"], reserved_slugs=["blocked-demo"])
    return local_config.validate(data)


with patch.object(local_config, "load", return_value=example()):
    import new_app as app
