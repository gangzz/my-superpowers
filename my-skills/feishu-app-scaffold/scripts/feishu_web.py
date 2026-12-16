"""Operator called by new_app.py after project, action and host validation."""
import base64
import hashlib
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ACTIONS = {
    "web-status": "检查飞书权限与线上版本",
    "web-authorize": "补齐已批准的飞书管理权限",
    "web-configure": "配置飞书移动网页并核对重定向",
    "web-publish": "配置移动网页并提交飞书发布",
}

# Read only the registration receipt of the exact build, returning a digest, never the secret.
RECOVER = r'''
import hashlib,json,os,re,stat,sys
from pathlib import Path
root=Path("/opt")/sys.argv[1]
def checked(name,directory=False):
    p=root/name
    if p.resolve()!=p or not (p.is_dir() if directory else p.is_file()): raise ValueError
    return p
try:
    checked("backup/isolated")
    checked("private/registration.lock",True)
    if os.path.lexists(root/"private/registration.pending"): raise ValueError
    if hashlib.sha256(checked("backup/payload.tar").read_bytes()).hexdigest()!=sys.argv[2]: raise ValueError
    f=checked("private/runtime.json")
    s=f.stat()
    if (stat.S_IMODE(s.st_mode),s.st_uid,s.st_gid)!=(0o400,10001,994) or s.st_size>16384: raise ValueError
    d=json.loads(f.read_text())
    app=d["app"]["app_id"]
    if not (re.fullmatch("cli_[a-zA-Z0-9_-]{1,96}",app) and d["app"]["app_secret"].strip()
            and d["bind_registration_owner"] is True and len(d["pilot_open_ids"])==1
            and re.fullmatch("ou_[a-zA-Z0-9_-]{1,97}",d["pilot_open_ids"][0])): raise ValueError
    print(hashlib.sha256(app.encode()).hexdigest())
except Exception: sys.exit("无法核实原注册回执，请保留现场，禁止重新创建")
'''

def recover(ssh, slug, bundle_hash):
    command = shlex.join(["python3", "-I", "-c", RECOVER, slug, bundle_hash])
    value = subprocess.check_output([*ssh, command], input=b"")
    if not re.fullmatch(rb"[0-9a-f]{64}\n", value):
        raise SystemExit("回执指纹不明确，保留原应用并暂停")
    return value.decode().strip()


# The helper runs once, separately from the web container, in the isolated application's
# private directory. The compiled tool and QR are temporary. No credentials are downloaded.
RUN = r'''
set -euo pipefail
umask 077
cd "/opt/$1/private"
test "$(pwd -P)" = "/opt/$1/private"
test -f ../backup/isolated
test -d registration.lock && test ! -L registration.lock || exit 1
test ! -e registration.pending && test ! -L registration.pending || exit 1
test "$(stat -c '%a %u %g' runtime.json)" = '400 10001 994'
test -S ../run/app.sock
exec 9>/run/lock/feishu-"$1"-web.lock
flock -n 9
tmp=$(mktemp ./web-operator.XXXXXXXX)
trap 'unlink "$tmp"' EXIT
cat > "$tmp"
printf '%s  %s\n' "$2" "$tmp" | sha256sum -c --status -
chmod 0700 "$tmp"
"$tmp" "$3" "$1" "$4" "$5" "$6" "$7"
'''


def progress(lines, folder, action):
    image = folder / "approve.png"
    ready = False
    for line in lines:
        if line.rstrip("\n") == "WEB_READY":
            if ready or action == "web-authorize":
                raise SystemExit("移动入口回执异常")
            ready = True
        elif line.startswith("QR "):
            parts = line.split()
            if action != "web-authorize" or len(parts) != 3 or image.exists() or not parts[1].isdigit():
                raise SystemExit("授权二维码响应异常，不再出码")
            data = base64.b64decode(parts[2], validate=True)
            if len(data)>200000 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
                raise SystemExit("授权二维码格式异常")
            with image.open("xb") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(data)
            print(f"待你操作 · 用飞书扫码授权本应用的管理权限，有效期 {parts[1]} 秒", flush=True)
            print(f"QR ready {image}", flush=True)
        elif line.startswith(("进行中 ·", "已完成 ·", "已暂停 ·", "缺少管理权限 ·", "线上核对 ·", "检查完成 ·", "已核实 ·")):
            print(line, end="", flush=True)
        else:
            raise SystemExit("飞书操作返回未知内容，先查状态，勿重发写入")
    return ready


def run(ssh, env, plan, action, target, fingerprint):
    slug = plan["slug"]
    if (action not in ACTIONS or target != slug+"/"+action or
            not re.fullmatch(r"[0-9a-f]{64}", fingerprint)):
        raise SystemExit("缺少授权标记或回执指纹")
    url = plan.get("url", "")
    prefix = "https://"+slug+"."
    if not url.startswith(prefix) or not url.endswith("/"):
        raise SystemExit("网页地址与本次应用不符")
    domain = url[len(prefix):-1]
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", domain) or len(domain)>197:
        raise SystemExit("网页域名无效")
    with tempfile.TemporaryDirectory(prefix="feishu-web-") as directory:
        directory = Path(directory)
        binary = directory/"operator"
        subprocess.run(["go","build","-trimpath","-buildvcs=false","-o",str(binary),"./cmd/webapp"],
                       cwd=HERE, env=dict(env,GOOS="linux",GOARCH="amd64",CGO_ENABLED="0"),check=True)
        digest = hashlib.sha256(binary.read_bytes()).hexdigest()
        command = shlex.join(["bash","-c",RUN,"feishu-web",slug,digest,action,plan["app"],fingerprint,target,domain])
        with binary.open("rb") as data, subprocess.Popen([*ssh,command], stdin=data, stdout=subprocess.PIPE,
                                                       text=True,encoding="utf-8") as proc:
            ready = progress(proc.stdout,directory,action)
            if proc.wait():
                raise SystemExit("飞书操作暂停，保留已完成进度，先用 web-status 核对结果")
            if action == "web-publish" and not ready:
                raise SystemExit("手机工作台网页入口尚未核实，暂不进入手机验收")
            return ready
