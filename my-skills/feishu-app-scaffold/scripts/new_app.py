#!/usr/bin/env python3
"""默认只生成离线确认表。用户定稿后才能联机检查和构建。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import argparse
import hashlib
import ipaddress
import urllib.request
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unicodedata

sys.dont_write_bytecode = True
import feishu_web
import project_tree
import local_config

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "starter"
LOCAL = local_config.load()
VM_HOST = LOCAL.get("host", "")
VM_IP = LOCAL.get("ipv4", "")
DOMAIN = LOCAL.get("domain", "")
STAGES = ("plan", "check-build", "prepare", "inspect", "provision", "bootstrap", "https", "database", "register", "launch", "verify", "pause", *feishu_web.ACTIONS)
SSH = ["ssh", "-T", *sum((["-o", opt] for opt in (
    "BatchMode=yes", "ForwardAgent=no", "ConnectTimeout=8", "StrictHostKeyChecking=yes",
    "UpdateHostKeys=no", "ClearAllForwardings=yes", "ControlMaster=no", "ControlPath=none"
)), []), "root@" + VM_HOST]


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


@contextmanager
def step(label):
    print(f"进行中 · {label}", flush=True)
    try:
        yield
    except (Exception, SystemExit, KeyboardInterrupt):
        print(f"已暂停 · {label}", flush=True)
        raise
    print(f"已完成 · {label}", flush=True)


def profile(name, slug=None, *, legacy=False):
    name = unicodedata.normalize("NFC", name.strip())
    require(1 <= len(name) <= 40 and name[0].isalnum() and
            all(c.isalnum() or c in " -_·（）" for c in name) and "  " not in name,
            "请使用 1–40 个中英文或数字，可含空格、短横线、下划线、间隔号和中文括号")
    key = unicodedata.normalize("NFKC", name).casefold()
    require(key not in LOCAL.get("reserved_names", ()), "已知已有应用，禁止重新创建")
    digest = hashlib.sha256(key.encode()).hexdigest()
    if legacy:
        require(slug is None, "旧项目不可同时指定新短名")
        slug = "fs-" + digest[:12]
    else:
        # The agent translates the business meaning. Never guess a Chinese name by hashing it.
        if slug is None and key.isascii():
            slug = re.sub(r"[ _]+", "-", key)
        require(slug and len(slug) <= 55 and re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", slug),
                "请按用途建议英文短名并传入 --slug，使用小写字母开头、数字和单短横线，最长 55 字符")
        require(not re.fullmatch(r"fs-[0-9a-f]{12}", slug) and not slug.startswith("pg-")
                and slug not in {"postgres", "template0", "template1", "pgdb"}
                and slug not in LOCAL.get("reserved_slugs", ()),
                "短名与已有应用、旧命名或系统保留名称冲突，请换用另一个有意义的名称")
    return dict(NAME=name, SLUG=slug, DB=slug.replace("-", "_"), HOST=slug+"."+DOMAIN if DOMAIN else "",
                MINUTE=str(int(digest[12:16], 16) % 60))


def render(p, root=None):
    require(LOCAL, "尚未配置部署目标，先填写本机配置")
    values = dict(p, DOMAIN=DOMAIN, VMHOST=VM_HOST, VMIP=VM_IP,
                  BRIDGE=LOCAL["bridge_gateway"], DBGATEWAY=LOCAL["database_gateway"])
    return project_tree.render(ASSETS, values, root)


def project_path(parent, directory):
    require(directory and directory[0].isalnum() and all(c.isalnum() or c in " -_·（）." for c in directory)
            and not directory.endswith((" ", ".")) and len(directory.encode()) <= 255,
            "目录名应为单层有意义的名称，父目录请用 --parent 指定")
    return Path(parent).expanduser().resolve() / directory


def previous_deploy(name, actual, expected):
    """Only accept exact historical scripts bound to the same slug, host and DB."""
    hashes = {
        "deploy/vm.bash": {
            "e9b9f98477b40d91a7f379d5acd2364ea4e009af2568fdc6cd26fa56d1ecc2de",
            "90ffdaf5f51ceb880bb9ebd9f42a0dbe144efc05b08b80bce4cec22db33e0c28",
        },
        "deploy/verify.bash": {"21e61aae283e99d185cbc187535346f897c8c654448e48ef41c39d45b77b5792"},
    }
    match = re.search(rb"^(?:s=|cd /opt/)([a-z][a-z0-9-]*)$", expected, re.M)
    if not match or re.search(rb"__[A-Z]+__", actual):
        return False
    slug = match[1]
    db, host = slug.replace(b"-", b"_"), slug + b"." + DOMAIN.encode()
    # Reconstruct the original template before comparing its digest. Never run it.
    for prefix, value, token, suffix in (
        (b"\ns=", slug, b"__SLUG__", b"\n"), (b"\nh=", host, b"__HOST__", b"\n"),
        (b"cd /opt/", slug, b"__SLUG__", b"\n"), (b"name=", slug, b"__SLUG__", b" "),
        (b" ", slug, b"__SLUG__", b"-app-1\n"), (b"http://", host, b"__HOST__", b"/healthz"),
        (b"-d ", db, b"__DB__", b" "), (b'"-d","', db, b"__DB__", b'"'),
        (b"='", db, b"__DB__", b"'"), (b"='", db, b"__DB__", b"_runtime'"),
    ):
        actual = actual.replace(prefix + value + suffix, prefix + token + suffix)
    return hashlib.sha256(actual).hexdigest() in hashes[name]


def matches_template(name, path, expected):
    if not path.is_file() or path.resolve() != path:
        return False
    actual = path.read_bytes()
    if actual == expected:
        return True
    # Pending projects generated before QR receipts carried a fingerprint.
    # Accept only the exact previous files. Never edit the user's checkout.
    if name == "cmd/plan/register.go":
        old = expected.replace(b'\t"crypto/sha256"\n', b'')
        old = old.replace("未收到确定的创建回执，请核实本次创建结果，不要重新扫码。".encode(),
                          b"No confirmed receipt. Check console before retrying.")
        old = old.replace("飞书创建回执无效，已暂停。".encode(), b"Unconfirmed creator or enterprise. Stop.")
        old = old.replace(b'fmt.Printf("APP_FINGERPRINT=%x\\n", sha256.Sum256([]byte(result.ClientID)))',
                          b'fmt.Println("Receipt stored. Compare application in console before launch.")')
    elif name in ("deploy/vm.bash", "deploy/verify.bash"):
        return previous_deploy(name, actual, expected)
    elif name == "build-web.sh":
        return hashlib.sha256(actual).hexdigest() == "8af93c70d590bae7b496b7b5ba4765bbcc99328b75e6b53a281dd656372fbc95"
    elif name == "test-entry.mjs":
        old = expected.replace(b"SCAFFOLD_JSDOM", b"LAB_JSDOM")
    elif name == "web/App.vue":
        old = expected.replace("本应用用户 ID 后四位 · {{ user.account_hint }}".encode(),
                               "当前飞书账号 · 尾号 {{ user.account_hint }}".encode())
    elif name == "feishu.ts":
        old = re.sub(r"当前账号无法使用「[^」]+」", "当前账号无法使用试验田", expected.decode()).encode()
    elif name == "test-ui.mjs":
        old = expected.replace(b"SCAFFOLD_JSDOM", b"LAB_JSDOM")
        if actual == old:
            return True
        old = old.decode().replace("本应用用户 ID 后四位 · ", "").replace("0027", "3333")
        old = re.sub(r"当前账号无法使用「[^」]+」", "当前账号无法使用", old).encode()
    else:
        return False
    return actual == old


def legacy_lock(root, files):
    script = root / "build-web.sh"
    lock = root / "package-lock.json"
    return (not lock.exists() and not lock.is_symlink()
            and matches_template("build-web.sh", script, files["build-web.sh"])
            and script.read_bytes() != files["build-web.sh"]
            and matches_template("package.json", root/"package.json", files["package.json"]))


def project(root, files, create):
    if not root.exists() and not root.is_symlink() and create:
        root.mkdir(mode=0o700)
        for name, content in files.items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as f:
                f.write(content)
    require(root.is_dir() and not root.is_symlink(), "目录冲突或尚未生成")
    for name, content in files.items():
        target = root / name
        if name == "package-lock.json" and legacy_lock(root, files):
            continue
        require(matches_template(name, target, content),
                f"已有目录或源码不匹配，保留原状并停止 {name}")
    # Never traverse repository metadata. It is not an input to the upload whitelist.
    flat = "main.go" in files
    ignored = {"node_modules"} if flat else {"web/node_modules"}
    outputs = {"build", "dist"} if flat else {"deploy/build", "web/dist"}
    for base, dirs, names in os.walk(root):
        for name in dirs + names:
            require(not (Path(base) / name).is_symlink(), "项目包含符号链接，停止")
        dirs[:] = [d for d in dirs if (Path(base)/d).relative_to(root).as_posix() not in ignored | {".git"}]
        for name in names:
            rel = (Path(base) / name).relative_to(root)
            if not any(parent.as_posix() in outputs for parent in rel.parents):
                require(str(rel) in files or str(rel) == "app.yaml", "检测到额外文件，停止并核实目录用途")


def run(cmd, **kw):
    if cmd[:3] not in (["go","run","./cmd/plan"], ["go","run","."]):
        subprocess.run(cmd, check=True, **kw)
        return
    fingerprints = []
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, **kw) as proc:
        for line in proc.stdout:
            if line.startswith("APP_FINGERPRINT="):
                fingerprints.append(line.rstrip("\n").split("=", 1)[1])
                continue
            if line.startswith("QR ready "):
                print("待你操作 · 请用手机飞书扫码创建应用", flush=True)
            print(line,end="",flush=True)
        if proc.wait():
            raise subprocess.CalledProcessError(proc.returncode,cmd)
    require(len(fingerprints) == 1 and re.fullmatch("[0-9a-f]{64}", fingerprints[0]),
            "未收到唯一有效的应用指纹，核对本次回执，不要重新扫码")
    return fingerprints[0]


def env():
    e = dict(os.environ, GOTOOLCHAIN="local", GOPROXY="off", GOFLAGS="-mod=readonly", GOWORK="off",
             GOCACHE=str(Path(tempfile.gettempdir()) / "feishu-scaffold-gocache"))
    for key in ("LAB_MODULES", "LAB_JSDOM", "SCAFFOLD_MODULES", "SCAFFOLD_JSDOM", "NODE_PATH"):
        e.pop(key, None)
    return e


def dependencies(work, modules, web, offline):
    options = env()
    if not offline and "GOPROXY" not in os.environ:
        options.pop("GOPROXY")
    elif not offline:
        options["GOPROXY"] = os.environ["GOPROXY"]
    with step("按项目锁文件准备 Go 和前端依赖"):
        for module in modules:
            folder = work/module
            before = [project_tree.read_file(folder/name) for name in ("go.mod","go.sum")]
            run(["go","mod","download"], cwd=folder, env=options)
            require(before == [project_tree.read_file(folder/name) for name in ("go.mod","go.sum")],
                    f"{module} 的 Go 依赖清单不完整，先核对依赖变更")
            run(["go","mod","verify"], cwd=folder, env=options)
        for name in ("package.json","package-lock.json"):
            project_tree.read_file(work/web/name)
        run(["npm","ci","--ignore-scripts","--no-audit","--no-fund","--include=dev",
             "--offline" if offline else "--prefer-offline"], cwd=work/web, env=options)


def check_build(root, files, *, offline=False, updating=False):
    if "main.go" in files:
        return check_flat(root, files, offline=offline)
    slug = json.loads(files["web/package.json"])["name"]
    with tempfile.TemporaryDirectory(prefix="feishu-build-") as tmp:
        work = Path(tmp).resolve()
        project_tree.copy_inputs(root, work, files, updating=updating)
        require(schema_hash(work) == schema_hash(root), "构建副本与工程 SQL 不一致，先核对文件范围")
        for name, expected in files.items():
            if name.startswith("deploy/"):
                require(matches_template(name, work/name, expected), "部署或构建配置已变化 "+name)
        require(f'const hostname = "{slug}.{DOMAIN}"' in (work/"backend/main.go").read_text(),
                "后端域名与应用档案不匹配")
        dependencies(work, ("backend","feishu-setup"), "web", offline)
        run(["sh","deploy/check.sh"], cwd=work, env=env())
        output = work/"deploy/build"
        payload = project_tree.binary(output, slug)
        if not updating:
            project_tree.save_outputs(output, root/"deploy/build", slug)
        return payload


def check_flat(root, files, *, offline):
    # Never run npm ci in the user's checkout: it removes existing node_modules.
    with tempfile.TemporaryDirectory(prefix="feishu-build-") as tmp:
        work = Path(tmp).resolve()
        for name in ("go.mod", "go.sum", "package.json", "package-lock.json"):
            if name == "package-lock.json" and legacy_lock(root, files):
                data = files[name]
            else:
                path = root/name
                require(path.is_file() and path.resolve() == path, "缺少有效的依赖文件 "+name)
                data = path.read_bytes()
            (work/name).write_bytes(data)
        dependencies(work, (".",), ".", offline)
        modules = work/"node_modules"
        options = env()
        for prefix in ("SCAFFOLD", "LAB"):  # Older generated build scripts use LAB_*.
            options[prefix+"_MODULES"] = str(modules)
            options[prefix+"_JSDOM"] = str(modules/"jsdom")
        run(["sh","check.sh"], cwd=root, env=options)


def describe(p, root, *, host="", purpose=""):
    slug, db = p["SLUG"], p["DB"]
    return dict(app=p["NAME"], project=str(root), slug=slug, url="https://"+p["HOST"]+"/" if DOMAIN else "待填写域名",
                host=host, purpose=purpose, repository="monorepo",
                dns=f"A {VM_IP} TTL 600" if VM_IP else "待填写 IP", database_type="PostgreSQL", database=db, role=db+"_runtime",
                compose=slug, image=slug+":local", network=slug+"_outbound", container=slug+"-app-1",
                deploy="/opt/"+slug, nginx=f"/etc/nginx/conf.d/zz-{slug}.conf",
                endpoint=f"/etc/nginx/{slug}/endpoint.inc", acme=f"/var/www/{slug}-acme",
                certificate="/etc/letsencrypt/live/"+p["HOST"]+"/" if DOMAIN else "待填写域名", cron="/etc/cron.d/"+slug,
                hook=f"/usr/local/sbin/{slug}-renewed", access="仅扫码创建者", scopes=[])


def plan_id(plan):
    # A stale table cannot silently select a different app, host or directory.
    return hashlib.sha256(json.dumps(plan, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def show_plan(d):
    def cell(v):
        return " ".join(v.splitlines()).replace("|", "&#124;")
    machine = d["host"] or f"候选 {VM_HOST}（待选定）"
    if not LOCAL:
        machine = (d["host"] or "待填写主机") + "（缺少本机配置，仅预览）"
    elif d["host"] in ("", VM_HOST):
        machine = " · ".join(filter(None, (LOCAL.get("provider"), machine, VM_IP)))
    else:
        machine += "（未适配，下列资源仅供讨论）"
    print("| 项目 | 新建确认表 · 草案，尚未联机核查 |")
    print("| --- | --- |")
    for title, value in (
        ("应用 / 英文短名", d["app"]+" / "+d["slug"]),
        ("当前用途（选填）", d["purpose"] or "未填写"),
        ("主机", machine),
        ("代码仓库 · 父目录", str(Path(d["project"]).parent)),
        ("代码仓库 · 目录名", Path(d["project"]).name),
        ("前后端完整路径", d["project"]+"（独立 Git 仓库，Vue 3 + Go，按锁文件下载缺失依赖，不提交）"),
        ("仓库布局", "backend/ 后端、web/ 前端、feishu-setup/ 飞书注册、deploy/ 部署，四个目录平级"),
        ("域名 / DNS", d["url"]+" · "+d["dns"]),
        ("数据库 / 专用角色", f'{d["database_type"]} · pgdb · {d["database"]} / {d["role"]}'),
        ("Docker 项目 / 镜像", d["compose"]+" / "+d["image"]),
        ("容器 / 网络", d["container"]+" / "+d["network"]),
        ("主机目录", d["deploy"]+"/"),
        ("Nginx", d["nginx"]+" · "+d["endpoint"]),
        ("证书验证 / 证书", d["acme"]+" · "+d["certificate"]),
        ("续期任务 / 脚本", d["cron"]+" · "+d["hook"]),
        ("共享配置", "Nginx 平滑重载，备份后仅为专用角色增加 5 条 pg_hba.conf 规则并重读"),
        ("飞书管理授权", "仅本应用身份，按需申请 application:application:self_manage 和 application:application:patch，可能需另扫码"),
        ("网页应用配置", "SDK 设置移动主页和重定向为 "+d["url"]+"，仅创建者可见，保留桌面设置"),
        ("飞书提交发布", "SDK 发布并核对手机工作台入口。若仍进机器人，允许只修正入口并补发一个版本，保留桌面设置"),
        ("发布与验收", d["access"]+"，仅手机登录，无业务权限。本人扫码并打开应用，服务端核对会话"),
        ("异常回退", "经授权暂停本站，保留数据及证书"),
        ("项目档案", "生成 app.yaml，不记录任何凭据"),
    ):
        print(f"| {title} | {cell(value)} |")
    print("\n待确认 · 请指出要改的行，或确认这版表。")
    if LOCAL:
        print("plan_id="+plan_id(d), file=sys.stderr)


# Keep app.yaml readable without a YAML runtime. Values are quoted scalars and
# JSON flow sequences, a strict YAML 1.2 subset. No runtime config is copied.
def schema_hash(root):
    h = hashlib.sha256()
    for path in sorted(root.rglob("*.sql")):
        rel = path.relative_to(root)
        if any(part in {".git", "node_modules", "dist", "build"} for part in rel.parts):
            continue
        require(path.is_file() and path.resolve() == path, "数据库结构文件路径异常")
        h.update(str(rel).encode() + b"\0" + path.read_bytes() + b"\0")
    return h.hexdigest()


def new_record(plan, root):
    return dict(format_version=1, **plan, app_fingerprint="", verified=False,
                schema_hash=schema_hash(root), pending_schema="", backup_file="")


def read_record(root):
    path = root / "app.yaml"
    require(path.is_file() and not path.is_symlink(), "缺少原应用的 app.yaml，禁止猜测发布目标")
    data = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition(": ")
        require(sep and key not in data, "app.yaml 结构异常或字段重复")
        try:
            data[key] = json.loads(value)
        except ValueError:
            raise SystemExit("app.yaml 值格式异常，请保留字符串的双引号")
    require(data.get("format_version") == 1 and type(data.get("verified")) is bool,
            "app.yaml 格式版本或状态异常")
    return data


def validate_record(root, plan):
    data = read_record(root)
    fields = {"format_version", "app_fingerprint", "verified", "schema_hash", "pending_schema", "backup_file"}
    if "organization" in data:  # Keep the old annotation, never use it for routing.
        require(isinstance(data["organization"], str), "旧档案字段格式异常")
        fields.add("organization")
    require(set(data) == set(plan) | fields and all(data.get(k) == v for k,v in plan.items()),
            "app.yaml 与确认的应用不符，保留原档案并核对")
    for key in ("schema_hash", "pending_schema", "app_fingerprint"):
        require(isinstance(data[key],str) and (re.fullmatch("[0-9a-f]{64}",data[key]) or
                (key != "schema_hash" and not data[key])), "app.yaml 校验值异常")
    require(isinstance(data["backup_file"],str) and (not data["backup_file"] or
            re.fullmatch(r"[a-f0-9]{32}\.dump",data["backup_file"])), "备份名异常")
    return data


def write_record(root, data, *, previous=None):
    path = root / "app.yaml"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8",dir=root,delete=False) as tmp:
        for k, v in data.items():
            tmp.write(f"{k}: {json.dumps(v,ensure_ascii=False)}\n")
    src = Path(tmp.name)
    try:
        if previous is None:
            os.link(src,path)
        else:
            require(read_record(root) == previous, "档案被其他任务更新，停止覆盖")
            os.replace(src,path)
    finally:
        src.unlink(missing_ok=True)


def init_record(root, plan):
    if (root/"app.yaml").exists():
        return validate_record(root,plan)
    data = new_record(plan,root)
    write_record(root, data)
    return data


def init_repo(root):
    repo = root/".git"
    if not repo.exists():
        run(["git","init","--quiet",str(root)])
    require(repo.is_dir() and not repo.is_symlink() and (repo/"HEAD").is_file(), "无法核实独立 Git 仓库")


def bundle(p):
    """Reconstruct a deterministic upload from validated sources and the offline build."""
    import io
    import tarfile
    slug = p["SLUG"]
    files = {}
    root = Path.cwd()
    flat = project_tree.flat(root)
    data = project_tree.binary(root/("build" if flat else "deploy/build"), slug)
    schema = "auth/schema.sql" if flat else "backend/auth/schema.sql"
    files["release/image/"+slug] = data
    for src, dst in (("deploy/Dockerfile","image/Dockerfile"), ("deploy/compose.yaml","compose.yaml"),
                     ("deploy/init.sql","init.sql"), (schema,"schema.sql")):
        files["release/"+dst] = Path(src).read_bytes()
    def checks(prefix):
        return "".join(hashlib.sha256(data).hexdigest()+"  "+name[len(prefix):]+"\n"
                       for name,data in sorted(files.items())).encode()
    files["release/SHA256SUMS"] = checks("release/")
    for name in ("database.bash", "verify.bash", "nginx.bootstrap.example", "nginx.https.example",
                 "nginx.location.example", "nginx.pending.example", "renew-hook.sh.example", "renew.cron.example"):
        files["control/"+name] = (Path("deploy") / name).read_bytes()
    files["control/SHA256SUMS"] = checks("")
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, data in sorted(files.items()):
            item = tarfile.TarInfo(name)
            item.mode, item.size = 0o600, len(data)
            archive.addfile(item, io.BytesIO(data))
    return output.getvalue()


def public_dns(host, family):
    url = f"https://dns.google/resolve?name={host}&type={family}"
    with urllib.request.urlopen(url, timeout=8) as response:
        require(response.geturl() == url, "公网解析查询被重定向")
        result = json.load(response)
    require(result.get("Status") == 0 and result.get("TC") is False and
            len(result.get("Question", [])) == 1, "公网解析未就绪")
    kind = {"A": 1, "AAAA": 28}[family]
    for item in result["Question"] + result.get("Answer", []):
        require(item.get("name", "").rstrip(".").lower() == host and item.get("type") == kind,
                "域名、记录类型或别名不符合预期")
    return [item["data"] for item in result.get("Answer", [])]


def dns(host):
    answers = [subprocess.check_output(
        ["dig", "+short", "+time=4", "+tries=1", host, rr], text=True
    ).split() for rr in ("A", "AAAA")]
    if all(len(records) == 1 for records in answers):
        try:
            proxy = all(ipaddress.ip_address(records[0]) in ipaddress.ip_network(network)
                        for records, network in zip(answers, ("198.18.0.0/15", "2001:2::/48")))
        except ValueError:
            proxy = False
        if proxy:
            answers = [public_dns(host, rr) for rr in ("A", "AAAA")]
    require(answers == [[VM_IP], []], "DNS 还未指向预期的单一地址，停止并检查解析")


def available_domain(host):
    """Only an authoritative negative answer is evidence for a fresh DNS name."""
    def dig(*parts):
        return subprocess.check_output(["dig", "+time=4", "+tries=1", *parts], text=True)
    zone = host.split(".", 1)[1]
    servers = set(dig("+short", zone, "NS").lower().split())
    require(servers and all(re.fullmatch(r"[a-z0-9][a-z0-9.-]*\.", x) for x in servers),
            "无法核实权威 DNS，暂停")
    for server in sorted(servers):
        reply = dig("@"+server, "+norecurse", "+noall", "+comments", "+answer", "+authority", host, "A")
        flags = re.search(r";; flags: ([^;]*);", reply)
        require(flags and "aa" in flags[1].split() and "tc" not in flags[1].split()
                and "status: NXDOMAIN," in reply and "ANSWER: 0," in reply
                and re.search(r"^"+re.escape(zone)+r"\.\s+\d+\s+IN\s+SOA\s", reply, re.M | re.I),
                f"{host} 已有记录、通配解析或权威答复不确定，先核对云端记录")


def extra_names(p):
    checks = Path(__file__).with_name("check_names.bash").read_text(encoding="utf-8")
    run([*SSH, shlex.join(["bash", "-c", checks, "check-names", p["SLUG"], p["DB"]])], input=b"")


def inspect_target(p, files, *, fresh):
    # Use the rendered read-only branch without creating the local project.
    cmd = shlex.join(["bash", "-c", files["deploy/vm.bash"].decode(), "starter", "inspect", "-", "-", "-"])
    result = subprocess.check_output([*SSH, cmd], input="", text=True)
    print(result, end="", flush=True)
    if fresh:
        require(result.rstrip().endswith("New target available. Verify DNS separately."),
                "主机已有同名目录或检查结果不明确，核实是否接续，停止新建")


def check_names(p):
    def check(label, func, arg):
        with step(label):
            func(arg)
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = [
            pool.submit(check, "复核 Docker 及 PostgreSQL 重名", extra_names, p),
            pool.submit(check, "核查权威 DNS 占用", available_domain, p["HOST"]),
        ]
        for task in tasks:
            task.result()


def register(p, files):
    if "feishu-setup/register.go" in files:
        return run(["go","run",".","--create-"+p["SLUG"]], cwd=Path.cwd()/"feishu-setup", env=env())
    cmd = ["go", "run", "./cmd/plan", "--create-"+p["SLUG"]]
    name = "cmd/plan/register.go"
    path = Path(name).resolve()
    if path.read_bytes() == files[name]:
        return run(cmd, env=env())
    # For a checked, older project compile the current helper without rewriting its sources.
    require(matches_template(name, path, files[name]), "注册程序有变更，暂停创建")
    with tempfile.TemporaryDirectory() as temp:
        updated = Path(temp)/"register.go"
        updated.write_bytes(files[name])
        overlay = Path(temp)/"overlay.json"
        overlay.write_text(json.dumps({"Replace": {str(path): str(updated)}}))
        options = env()
        options["GOFLAGS"] += " -overlay=" + str(overlay)
        return run(cmd, env=options)


def remote(p, stage, terms, fingerprint=None):
    slug = p["SLUG"]
    if stage in ("https","provision"):
        require(terms and re.fullmatch(r"https://letsencrypt\.org/documents/[A-Za-z0-9_.-]+\.pdf", terms),
                "须先核对并获准本次订户协议的确切 URL")
    if stage == "launch":
        require(fingerprint and re.fullmatch("[0-9a-f]{64}",fingerprint), "缺少应用核对值")
    if stage in ("provision","bootstrap","https","register","launch"):
        with step("核对已配置的 DNS 指向"):
            dns(p["HOST"])
    files = render(p, Path.cwd())
    vm = files["deploy/vm.bash"].decode()
    if stage == "verify" and Path("deploy/verify.bash").read_bytes() != files["deploy/verify.bash"]:
        # Preserve the digest of an existing upload. Run the current verifier in memory.
        require(matches_template("deploy/verify.bash", Path("deploy/verify.bash").resolve(),
                                 files["deploy/verify.bash"]), "原验收脚本不匹配")
        vm = vm.replace('bash "$d/control/verify.bash"',
                        "bash -c " + shlex.quote(files["deploy/verify.bash"].decode()))
    blob = bundle(p)
    digest = hashlib.sha256(blob).hexdigest()
    def ssh(action):
        command = shlex.join(["bash","-c",vm,"starter",action,digest,terms or "-",fingerprint if stage=="launch" else "-"])
        run([*SSH, command], input=blob if action == "bootstrap" else b"")
    def public(action):
        run(["sh","deploy/verify-public.sh",action])
    labels = {"bootstrap":"建立站点并验证 HTTP-01", "https":"配置 HTTPS 并演练续期",
              "database":"初始化数据库并验证隔离", "register":"扫码创建并保存回执",
              "launch":"启动服务并验证公网入口", "verify":"核对手机会话及服务状态",
              "pause":"恢复本站占位并暂停容器"}
    steps = ["bootstrap","https","database","register"] if stage=="provision" else [stage]
    for action in steps:
        with step(labels[action]):
            if action == "register":
                ssh("registration_check")
                return register(p, files)
            elif action == "bootstrap":
                extra_names(p)
                ssh(action)
                try:
                    public("challenge")
                finally:
                    ssh("cleanup")
            elif action == "https":
                ssh(action)
                public("pending")
            elif action == "database":
                if stage != "provision":
                    public("pending")
                ssh(action)
            elif action in ("launch","verify"):
                ssh(action)
                public("ready")
                origin = "https://"+p["HOST"]
                status = subprocess.check_output(["curl","-sS","--max-time","8","-X","POST",
                   "-H","Origin: "+origin,"-H","X-Feishu-App: 1","-o","/dev/null","-w","%{http_code}",
                   origin+"/auth/me"], text=True)
                require(status=="401", "未登录访问身份接口未返回 401，暂停验收")
            else:
                ssh(action)
                public("pending")


def build(p, root, files, plan, *, offline=False):
    with step("初始化独立仓库、应用档案与前后端源码"):
        project(root, files, True)
        init_record(root, plan)
        init_repo(root)
        os.chdir(root)
    with step("前后端构建、模拟登录及部署包校验"):
        check_build(root, files, offline=offline)
        for script in Path("deploy").glob("*.bash"):
            run(["bash", "-n", str(script)])
        checksum = hashlib.sha256(bundle(p)).hexdigest()
    print(json.dumps({**plan, "upload_sha256": checksum}, ensure_ascii=False), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("name")
    naming = ap.add_mutually_exclusive_group()
    naming.add_argument("--slug", help="按业务含义建议的英文短名")
    naming.add_argument("--legacy", action="store_true", help="仅接续已有旧编号工程")
    ap.add_argument("--parent", default=LOCAL.get("project_parent") or ".", help="本地代码仓库的父目录")
    ap.add_argument("--directory", help="单层目录名，默认沿用英文短名")
    ap.add_argument("--organization", help=argparse.SUPPRESS)  # Previously printed commands only.
    ap.add_argument("--host", default="")
    ap.add_argument("--purpose", "--environment", default="", help="当前用途，仅作说明，选填")
    ap.add_argument("--stage", choices=STAGES, default="plan", help="prepare 仅用于离线维护测试")
    ap.add_argument("--confirmed-plan", help="用户确认后使用最新表对应的 plan_id")
    ap.add_argument("--approved-target", help="Only after explicit user approval for this app and stage")
    ap.add_argument("--terms", help="Exact approved Let's Encrypt subscriber agreement URL")
    ap.add_argument("--app-fingerprint", help=argparse.SUPPRESS)  # Old CLI input may only detect conflicts.
    args = ap.parse_args()
    p = profile(args.name, args.slug, legacy=args.legacy)
    slug, stage = p["SLUG"], args.stage
    root = project_path(args.parent, slug if args.directory is None else args.directory)
    plan = describe(p, root, host=args.host.strip(), purpose=args.purpose.strip())
    if stage == "plan":
        show_plan(plan)
        return
    if stage != "prepare":
        local_config.require_target(LOCAL)
    require(VM_HOST and plan["host"] == VM_HOST, "待确认 · 主机未选定或尚未适配，不自动切换主机")
    accepted = {plan_id(plan)}
    if args.organization is not None:
        accepted.add(plan_id(dict(plan, organization=args.organization.strip())))
    require(args.confirmed_plan in accepted, "待确认 · 缺少定稿标记或表格目标已变化")
    if stage not in ("check-build", "prepare", "inspect", "verify"):
        require(args.approved_target == slug + "/" + stage, "缺少本应用、本阶段的明确授权标记")
    require(root.parent.is_dir(), "代码父目录尚不存在，先核对选定位置")
    require(ASSETS.parents[1] not in root.parents and root != ASSETS.parents[1], "不要向 Skill 目录生成应用")
    os.umask(0o077)
    files = render(p, root)
    if (root / "app.yaml").exists() or (root / "app.yaml").is_symlink():
        require(root.resolve() == root, "应用目录不能是符号链接")
        validate_record(root, plan)
    if args.legacy:
        require(stage not in ("check-build", "prepare") and root.name == slug, "旧编号只能接续原目录")
        project(root, files, False)
    if stage == "inspect":
        with step("只读查询接续状态"):
            inspect_target(p, files, fresh=False)
        return
    if stage == "check-build":
        with step("核对代码路径与已有工程"):
            if root.exists() or root.is_symlink():
                project(root, files, False)
        with step("连接目标主机，核查站点、文件、Docker 和数据库名称"):
            inspect_target(p, files, fresh=True)
        check_names(p)
    if stage in ("check-build", "prepare"):
        build(p, root, files, plan, offline=stage == "prepare")
        return
    project(root, files, False)
    os.chdir(root)
    fingerprint = None
    if stage in ("register", "provision", "launch", "verify") or stage in feishu_web.ACTIONS:
        record = init_record(root, plan)
        if stage in ("register", "provision"):
            require(not record["app_fingerprint"] and not record["verified"], "已有注册回执，禁止重复创建")
        elif stage == "launch" or stage in feishu_web.ACTIONS:
            require(not record["verified"] or stage == "web-status", "已验收项目不能重走首次配置和发布")
            fingerprint = record["app_fingerprint"]
            if not fingerprint:
                with step("从本应用已保存的扫码回执恢复指纹"):
                    fingerprint = feishu_web.recover(SSH, slug, hashlib.sha256(bundle(p)).hexdigest())
                    require(not args.app_fingerprint or fingerprint == args.app_fingerprint,
                            "应用指纹冲突，保留原回执并暂停")
                    updated = dict(record, app_fingerprint=fingerprint)
                    write_record(root, updated, previous=record)
                    record = updated
            require(not args.app_fingerprint or fingerprint == args.app_fingerprint,
                    "应用指纹与原档案不符")
            if stage in feishu_web.ACTIONS:
                with step(feishu_web.ACTIONS[stage]):
                    feishu_web.run(SSH, env(), plan, stage, args.approved_target, fingerprint)
                return
        else:
            require(record["app_fingerprint"], "请先核对已启动应用的指纹")
            with step("复查手机工作台默认网页入口与线上版本"):
                ready = feishu_web.run(SSH, env(), plan, "web-status", slug+"/web-status", record["app_fingerprint"])
                require(ready is True, "手机默认网页入口尚未核实，不能仅凭登录会话通过验收")
    receipt = remote(p, stage, args.terms, fingerprint)
    if stage in ("register", "provision", "verify"):
        with step("更新应用档案"):
            if stage in ("register", "provision"):
                require(receipt and re.fullmatch("[0-9a-f]{64}", receipt), "回执不明，禁止重复创建")
                fingerprint = receipt
            changes = {"verified":True} if stage=="verify" else {"app_fingerprint":fingerprint}
            write_record(root, {**record, **changes}, previous=record)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as e:
        sys.exit(f"步骤中止，退出码 {e.returncode}。核实实际状态后续办，不自动重试。")
