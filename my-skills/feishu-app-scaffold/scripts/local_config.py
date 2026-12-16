"""Read local deployment defaults. Never copy the personal profile to a project."""
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import unicodedata


PROFILE = Path.home() / ".config/my-superpowers/local.json"
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"


def validate(data):
    if not isinstance(data, dict) or set(data) - {"display_name", "feishu"}:
        raise ValueError
    if not isinstance(data.get("display_name", ""), str):
        raise ValueError
    if "feishu" not in data:
        return {}
    cfg = data["feishu"]
    required = {"host", "ipv4", "domain", "bridge_gateway", "database_gateway"}
    if not isinstance(cfg, dict) or not required <= cfg.keys() or set(cfg) - required - {
            "provider", "project_parent", "reserved_names", "reserved_slugs"}:
        raise ValueError
    for key in ("host", "domain"):
        value = cfg[key]
        if not isinstance(value, str) or len(value) > (197 if key=="domain" else 253) or not re.fullmatch(
                rf"(?:{LABEL}\.)+[a-z]{{2,63}}", value):
            raise ValueError
    for key in ("ipv4", "bridge_gateway", "database_gateway"):
        if not isinstance(cfg[key], str):
            raise ValueError
        ip = ipaddress.IPv4Address(cfg[key])
        if (str(ip) != cfg[key] or ip.is_loopback or ip.is_unspecified or ip.is_multicast
                or ip.is_link_local or ip.is_reserved or (key != "ipv4" and not ip.is_private)):
            raise ValueError
    for key in ("provider", "project_parent"):
        value = cfg.get(key, "")
        if not isinstance(value, str) or not value.isprintable():
            raise ValueError
    if cfg.get("project_parent") and not cfg["project_parent"].startswith(("/", "~/")):
        raise ValueError
    for key in ("reserved_names", "reserved_slugs"):
        values = cfg.get(key, [])
        if not isinstance(values, list) or not all(isinstance(s, str) and s.strip() for s in values):
            raise ValueError
        cfg[key] = [unicodedata.normalize("NFKC", s.strip()).casefold() for s in values]
    return cfg


def load(path=PROFILE):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {}
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise SystemExit("本机配置必须是本人持有的普通文件，权限设为 600")
    try:
        return validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        raise SystemExit("本机配置无效，请按 assets/local.example.json 核对字段，勿提供密钥") from None


def require_target(cfg):
    if not cfg:
        raise SystemExit("尚未配置主机，先填写 ~/.config/my-superpowers/local.json")
    if (not ipaddress.IPv4Address(cfg["ipv4"]).is_global or
            any(x == base or x.endswith("."+base)
                for x in (cfg["host"], cfg["domain"])
                for base in ("example", "example.org", "example.com", "example.net", "test", "invalid", "localhost"))):
        raise SystemExit("示例或非公网目标只可用于离线预览，禁止联机执行")
