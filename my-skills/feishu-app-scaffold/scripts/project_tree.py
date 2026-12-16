"""Resolve project layout and isolate the inputs and outputs of a joint build."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile


PARTS = ("backend", "web", "feishu-setup", "deploy")


def flat(root):
    """Only existing flat checkouts use the previous layout. Never migrate implicitly."""
    if root is None:
        return False
    def present(*names):
        return any(os.path.lexists(root/name) for name in names)
    previous = present("go.mod", "main.go", "cmd/plan", "package.json", "check.sh")
    if previous and present("backend", "web/package.json", "feishu-setup", "go.work"):
        raise SystemExit("新旧项目结构混用，保留现有文件，先核对代码根目录")
    return previous


def templates(directory, p):
    result = {}
    for path in sorted(directory.rglob("*.tmpl")):
        if not path.is_file() or path.is_symlink():
            raise SystemExit("模板异常")
        name = path.relative_to(directory).as_posix()[:-5]
        if name == "gitignore":
            name = ".gitignore"
        result[name] = re.sub(r"__([A-Z]+)__", lambda m: p[m[1]], path.read_text(encoding="utf-8")).encode()
    return result


def render(assets, p, root=None):
    files = templates(assets, p)
    required = {"backend/main.go", "backend/auth/schema.sql", "backend/go.mod", "backend/go.sum",
                "web/package.json", "web/package-lock.json", "web/src/App.vue", "web/test/test-ui.mjs",
                "feishu-setup/go.mod", "feishu-setup/go.sum", "feishu-setup/register.go",
                "deploy/check.sh", "deploy/package-local.sh", "go.work", "README.md", ".gitignore"}
    if not required.issubset(files):
        raise SystemExit("应用模板不完整")
    if not flat(root):
        return files
    # Only the files which actually differ are stored in the compatibility directory.
    old = templates(assets.parent/"legacy-flat", p)
    for name, data in files.items():
        if name.startswith("deploy/") and name not in ("deploy/check.sh", "deploy/package-local.sh"):
            old.setdefault(name, data)
        elif name.startswith("backend/auth/"):
            old[name.removeprefix("backend/")] = data
        elif name.startswith("feishu-setup/") and name.endswith(".go"):
            if name.endswith("/register.go"):
                data = data.replace(('os.MkdirTemp("", "'+p["SLUG"]+'-register-")').encode(),
                                    b'os.MkdirTemp("build", "register-")')
            old["cmd/plan/"+name.split("/", 1)[1]] = data
    for prior, current in (("feishu.ts", "web/src/feishu.ts"), ("web/main.ts", "web/src/main.ts"),
                           ("vite.config.mjs", "web/vite.config.mjs")):
        old[prior] = files[current]
    if not {"main.go", "go.mod", "check.sh", "build-web.sh", "deploy/check-templates.py"}.issubset(old):
        raise SystemExit("旧工程兼容模板不完整")
    return old


def read_file(path):
    if not path.is_file() or path.resolve() != path:
        raise SystemExit("文件缺失或路径包含符号链接 "+str(path))
    return path.read_bytes()


def copy_inputs(root, work, files, *, updating):
    if updating:
        if not (root/".git").exists():
            raise SystemExit("缺少应用 Git 仓库，不能确定更新文件范围")
        listing = subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *PARTS], cwd=root)
        paths = {Path(os.fsdecode(entry)) for entry in listing.split(b"\0") if entry}
    else:
        paths = {Path(name) for name in files if Path(name).parts[0] in PARTS}
    for rel in sorted(paths):
        if rel.is_absolute() or ".." in rel.parts or rel.parts[0] not in PARTS:
            raise SystemExit("构建源码路径异常")
        if any(part in {".git", "node_modules", "dist", "build", "private", "__pycache__"} for part in rel.parts):
            continue
        if rel.name.startswith(".env") or rel.name in {"runtime.json", "runtime_pw", "tenant.pin"}:
            continue
        path = root/rel
        if updating and not os.path.lexists(path):  # tracked file deleted locally
            continue
        data = read_file(path)
        if not updating and data != files[rel.as_posix()]:
            raise SystemExit("初始化源码已变化，停止构建 "+str(rel))
        out = work/rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)


def binary(directory, slug):
    payload = read_file(directory/slug)
    if not payload.startswith(b"\x7fELF") or read_file(directory/"SHA256SUMS").decode().split() != [
            hashlib.sha256(payload).hexdigest(), slug]:
        raise SystemExit("Linux 构建结果校验失败")
    return payload


def save_outputs(source, destination, slug):
    # Only initialization needs persistent local artifacts for the next stage.
    if destination.resolve() != destination:
        raise SystemExit("构建路径存在符号链接")
    destination.mkdir(exist_ok=True)
    names = [slug, "SHA256SUMS", slug+"-linux-amd64.tar.gz", "release.sha256"]
    for name in names:
        path = destination/name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise SystemExit("构建产物路径冲突")
        with tempfile.NamedTemporaryFile(dir=destination, delete=False) as output:
            output.write(read_file(source/name))
        tmp = Path(output.name)
        try:
            if name == slug:
                tmp.chmod(0o700)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
