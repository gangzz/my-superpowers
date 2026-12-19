"""Record one explicitly selected English expression through the existing bridge."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

CONFIG = Path.home()/".config/english-in-context/bridge.path"
PRIVATE = re.compile(r"(?i)https?://|www\.|@|(?:cli|ou|oc|sk)_[\w-]+|bearer\s|[0-9]{6}|[a-z0-9_-]{28,}|(?:secret|token|password|密钥|密码)\s*[:=：]|[/\\](?:Users|home|Volumes|private|tmp)[/\\]")
FIELDS = {"content", "meaning", "type", "example", "target", "translation", "phonetic"}


def prepare_item(fields, require_example=False):
    if not isinstance(fields, dict) or fields.keys() - FIELDS:
        raise ValueError("只接受规定的学习字段")
    if not all(isinstance(v, str) for v in fields.values()):
        raise ValueError("字段必须为文本")
    if any(PRIVATE.search(v) or re.search(r"[`<>{}\\\r\n]", v) for v in fields.values()):
        raise ValueError("请勿提交隐私、凭据、原始对话或链接")
    x = {k: " ".join(v.split()) for k, v in fields.items()}
    content, meaning, kind = x.get("content", ""), x.get("meaning", ""), x.get("type", "")
    example, translation, phonetic = (x.get(k, "") for k in ("example", "translation", "phonetic"))
    if (not re.fullmatch(r"[A-Za-z][A-Za-z .,'?!’–\-]{0,89}", content)
            or not (1 <= len(meaning) <= 80 and re.search(r"[一-龥]", meaning))
            or kind not in ("word", "phrase", "sentence") or len(translation) > 120 or len(phonetic) > 100):
        raise ValueError("请核对英文表达、中文释义、音标和类型")
    contexts = []
    if example:
        target = x.get("target", content)
        if (not re.fullmatch(r"[A-Za-z][A-Za-z .,'’?!;:\-]{2,179}", example)
                or not re.search(r"[A-Za-z]", target) or target not in example):
            raise ValueError("请用脱敏例句，并标记句中准确的目标词形")
        contexts.append(dict(content=example, target_text=target, translation=translation, source="example"))
    elif require_example or x.get("target") or translation:
        raise ValueError("请一起提供脱敏英文例句")
    return dict(content=content, meaning=meaning, type=kind, phonetic=phonetic, contexts=contexts)


def bridge_path(path=None, config=None):
    if path is None:
        config = CONFIG if config is None else config
        try:
            meta = config.lstat()
            if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.getuid()
                    or meta.st_mode & 0o077 or meta.st_size > 4096):
                raise OSError
            raw = config.read_text().strip()
            if not raw or "\n" in raw:
                raise OSError
            path = Path(raw)
        except (OSError, UnicodeError):
            raise ValueError("本机未配置可用的拾词上传脚本，未收录") from None
    if not path.is_absolute() or not path.is_file() or path.suffix != ".py":
        raise ValueError("本机拾词上传脚本不可用，未收录")
    return path


def deliver(obj, bridge, mode):
    try:
        proc = subprocess.run([sys.executable, "-B", str(bridge), "--json", "--"+mode],
                              input=json.dumps(obj, ensure_ascii=False), text=True,
                              capture_output=True, timeout=35)
    except (OSError, subprocess.SubprocessError):
        raise ValueError("拾词服务器未确认，请检查绑定或网络，原样重试") from None
    expected = "已通过校验，未写入" if mode == "check" else "拾词已收录"
    if proc.returncode != 0 or proc.stdout.strip() != expected:
        raise ValueError("拾词服务器未确认，请检查绑定或网络，原样重试")


def submit_item(obj, bridge, send=False, deliver_fn=deliver):
    deliver_fn(obj, bridge, "check")
    if send:
        deliver_fn(obj, bridge, "send")


def main():
    p = argparse.ArgumentParser(description="通过已经绑定的上传脚本收录一条。默认只验证。")
    p.add_argument("--bridge", type=Path, help="本机已绑定的拾词上传脚本绝对路径")
    p.add_argument("--send", action="store_true", help="仅在用户明确要求收录本条时使用")
    args = p.parse_args()
    obj = prepare_item(json.load(sys.stdin))
    submit_item(obj, bridge_path(args.bridge), args.send)
    print("拾词已收录" if args.send else "已通过校验，未写入")


if __name__ == "__main__":
    try:
        main()
    except ValueError as exc:
        sys.exit(str(exc) if not isinstance(exc, json.JSONDecodeError) else "请提供一条 JSON 对象")
