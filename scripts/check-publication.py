#!/usr/bin/env python3
"""Inspect the Git index or every outgoing tree without printing matched values."""
import argparse
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import unicodedata
import zipfile


def git(*args):
    return subprocess.check_output(["git", *args])


def normalized(text):
    return unicodedata.normalize("NFKC", text).casefold()


def personal_values():
    path = Path.home()/".config/my-superpowers/local.json"
    values = []
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        cfg = data.get("feishu", {})
        values = [data.get("display_name"), *(cfg.get(key) for key in
                  ("host","ipv4","domain","project_parent","bridge_gateway","database_gateway")),
                  *cfg.get("reserved_names", []), *cfg.get("reserved_slugs", [])]
    else:
        print("提示：缺少本机个人配置，只检查通用模式。", file=sys.stderr)
    return {normalized(value) for value in values if value and value != "~/projects"}


PATTERNS = {
    "会话或任务标识": r"thread[:][/][/]|[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}",
    "本机绝对路径": r"/(?:users|volumes|home)/[\w.-]+/",
    "手机号": r"(?<![\w.])1[3-9]\d{9}(?![\w.])",
    "邮箱": r"[\w.+-]+@(?!(?:\w+\.)*example\.(?:org|com|net)\b|users\.noreply\.github\.com\b)(?:[a-z0-9-]+\.)+[a-z]{2,}\b",
    "飞书标识": r"\b(?:cli_[0-9a-f]{14,}|(?:ou|oc|on)_[0-9a-f]{32})\b",
    "凭据": r"-----begin (?:[a-z0-9]+ )*private key|\b(?:gh[pousr]_|github_pat_|sk-|ltai)[\w-]{20,}|https?://[^\s/:]+:[^\s/]+@",
}
# WebSocket handshake GUID (RFC 6455), and the nil/max UUIDs in validators.
PUBLIC_CONSTANTS = {"258eafa5-e914-47da-95ca-c5ab0dc85b11",
                    "00000000-0000-0000-0000-000000000000",
                    "ffffffff-ffff-ffff-ffff-ffffffffffff"}
RULES = [(label, re.compile(pattern)) for label,pattern in PATTERNS.items()]
PRIVATE_FILE = re.compile(r"(^|/)(?:local\.json|\.env(?:\..*)?|\.release|runtime\.json|id_(?:rsa|ed25519)|[^/]*\.(?:key|pem|p12|sqlite3?|db))$")


def inspect_text(text, values):
    text = normalized(text)
    if any(value in text for value in values):
        yield "个人配置值"
    for label, regex in RULES:
        if any(match[0] not in PUBLIC_CONSTANTS for match in regex.finditer(text)):
            yield label


def inspect_file(name, data, values):
    if PRIVATE_FILE.search(name) or name.startswith(("upstream/", "published-skills/")):
        yield "本机文件"
    yield from inspect_text(name, values)
    if name.endswith((".zip",".whl")):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for member in archive.infolist():
                yield from inspect_text(member.filename, values)
                yield from inspect_text(archive.read(member).decode(errors="ignore"), values)
    elif name.endswith((".tar.gz",".tgz")):
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            for member in archive:
                yield from inspect_text(member.name, values)
                if member.isfile():
                    yield from inspect_text(archive.extractfile(member).read().decode(errors="ignore"), values)
    else:
        yield from inspect_text(data.decode(errors="ignore"), values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", metavar="BASE", help="Check every commit from BASE to HEAD instead of the index")
    args = parser.parse_args()
    values = personal_values()
    revisions = [None]
    if args.since:
        base = git("rev-parse","--verify","--end-of-options",args.since+"^{commit}").decode().strip()
        subprocess.run(["git","merge-base","--is-ancestor",base,"HEAD"], check=True)
        revisions = git("rev-list","--reverse",base+"..HEAD").decode().splitlines()
    seen = set()
    failed = False
    for rev in revisions:
        tag = rev[:10] if rev else "index"
        if rev:
            meta = git("show","-s","--format=%an%n%ae%n%cn%n%ce%n%B",rev).decode()
            for issue in set(inspect_text(meta,values)):
                print(tag, "提交信息或身份", issue)
                failed = True
            listing = git("ls-tree","-rz",rev)
        else:
            listing = git("ls-files","--stage","-z")
        for entry in listing.split(b"\0"):
            if not entry:
                continue
            attrs, raw = entry.split(b"\t",1)
            mode, kind, last = attrs.decode().split()
            name = raw.decode()
            oid = last if rev else kind
            if mode == "160000" or (not rev and last != "0"):
                raise SystemExit("发现未检查的子仓库或未合并文件")
            if (name,oid) in seen:
                continue
            seen.add((name,oid))
            for issue in set(inspect_file(name,git("cat-file","blob",oid),values)):
                print(tag, name if not any(inspect_text(name,values)) else "[路径已隐藏]", issue)
                failed = True
    if failed:
        raise SystemExit("暂停发布，请在本地核实命中项，并确保历史提交不含敏感值。")
    print(f"已检查 {len(revisions)} 个版本、{len(seen)} 个文件版本，未命中已知个人配置或敏感模式。")


if __name__ == "__main__":
    main()
