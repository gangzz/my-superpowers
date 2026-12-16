"""Run over SSH for a single initialized app. No source tree or credentials in the request."""
from contextlib import nullcontext
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def command(*args, **options):
    """Only return stdout for explicit, non-secret status queries."""
    result = subprocess.run(args, check=True, stdout=subprocess.PIPE, **options)
    return result.stdout.decode().strip()


def backup_database(db, directory):
    directory = Path(directory)
    name = uuid.uuid4().hex + ".dump"
    target = directory / name
    with target.open("xb") as out:
        os.fchmod(out.fileno(), 0o600)
        subprocess.run(["docker", "exec", "-u", "postgres", "pgdb", "pg_dump", "-U", "postgres",
                        "-Fc", "--lock-wait-timeout=10s", "-d", db], stdout=out, check=True)
        out.flush()
        os.fsync(out.fileno())
    require(target.stat().st_size > 0, "数据库备份为空")
    with target.open("rb") as src:
        subprocess.run(["docker","exec","-i","-u","postgres","pgdb","pg_restore","--file=/dev/null"],
                       stdin=src, stdout=subprocess.DEVNULL, check=True)
    with (directory / (name+".sha256")).open("x") as receipt:
        receipt.write(digest(target)+"\n")
    return name


def verify_backup(directory, name):
    require(re.fullmatch(r"[a-f0-9]{32}\.dump", name), "备份名错误")
    data = directory / name
    marker = directory / (name+".sha256")
    require(data.is_file() and marker.is_file() and not data.is_symlink() and not marker.is_symlink()
            and digest(data) == marker.read_text().strip(), "未找到与本次变更匹配的有效备份")


class Target:
    def __init__(self, slug, domain, verifier=None):
        require(re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*",slug) and len(slug)<=55,"短名错误")
        self.slug = slug
        require(re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}",domain)
                and len(domain)<=197, "域名错误")
        self.host = slug + "." + domain
        self.db = slug.replace("-","_")
        self.root = Path("/opt")/slug
        self.backup = self.root/"backup"
        self.compose = self.root/"release/compose.yaml"
        self.dockerfile = self.root/"release/image/Dockerfile"
        self.local = slug+":local"
        self.previous = slug+":previous"
        self.container = slug+"-app-1"
        self.verifier = verifier

    def verify(self, fingerprint, compose_hash, dockerfile_hash):
        for path in (self.root,self.backup,self.compose,self.dockerfile,self.root/"private/runtime.json",
                     self.root/"run/tenant.pin", self.root/"backup/isolated"):
            require(path.exists() and path.resolve()==path, "主机应用路径或隔离标记异常")
        require(digest(self.compose)==compose_hash and digest(self.dockerfile)==dockerfile_hash,
                "主机部署配置已变化，停止自动更新")
        config = json.loads((self.root/"private/runtime.json").read_text())
        app = config["app"]["app_id"]
        pin = (self.root/"run/tenant.pin").read_text().splitlines()
        require(hashlib.sha256(app.encode()).hexdigest()==fingerprint and len(pin)==3 and pin[2]
                and pin[:2]==[app, config["pilot_open_ids"][0]],"应用指纹、创建者或组织绑定不符")

    def image(self, tag):
        value = command("docker","image","inspect","--format","{{.Id}}",tag)
        require(re.fullmatch("sha256:[a-f0-9]{64}",value),"镜像不存在")
        return value

    def current(self):
        info = command("docker","container","inspect","--format",
                       '{{.Image}} {{index .Config.Labels "com.docker.compose.project"}} '
                       '{{index .Config.Labels "com.docker.compose.service"}}',self.container)
        image = self.image(self.local)
        require(info.split()==[image,self.slug,"app"],"运行容器与本应用镜像或 Compose 标记不符")
        return image

    def build(self, payload, expected):
        require(payload.startswith(b"\x7fELF") and hashlib.sha256(payload).hexdigest()==expected,
                "上传的 Linux 程序校验失败")
        tag = self.slug+":build-"+expected
        with tempfile.TemporaryDirectory(dir=self.backup) as tmp:
            (Path(tmp)/self.slug).write_bytes(payload)
            (Path(tmp)/"Dockerfile").write_bytes(self.dockerfile.read_bytes())
            command("docker","build","--network=none","--pull=false","-t",tag,tmp)
        return self.image(tag)

    def healthy(self):
        origin = "https://"+self.host
        curl = ["curl","--noproxy","*","--max-time","6","-sS","-o","/dev/null","-w","%{http_code}"]
        public = curl+["--resolve",self.host+":443:127.0.0.1"]
        for _ in range(12):
            try:
                if (command(*curl,"--unix-socket",str(self.root/"run/app.sock"),"http://"+self.host+"/healthz")=="204"
                    and command(*public,origin+"/")=="200"
                    and command(*public,"-X","POST","-H","Origin: "+origin,"-H","X-Feishu-App: 1",origin+"/auth/me")=="401"):
                    break
            except subprocess.CalledProcessError:
                pass
            time.sleep(1)
        else:
            raise RuntimeError("数据库健康检查、站点或匿名访问校验失败")
        require(self.verifier, "缺少运行状态检查")
        command("bash", "-c", self.verifier, "verify", "runtime")

    def switch(self, image):
        command("docker","tag",image,self.local)
        command("docker","compose","--env-file","/dev/null","-p",self.slug,"-f",str(self.compose),
                "up","-d","--no-deps","--no-build","--pull","never","--force-recreate","app",
                env=dict(os.environ,NGINX_GID="994"))
        require(self.current()==image,"切换后镜像与预期不符")
        self.healthy()

    def previous_image(self):
        marker = self.backup / "previous-image"
        require(marker.is_file() and not marker.is_symlink(), "尚无可核实的上一版")
        previous = self.image(self.previous)
        require(previous == marker.read_text().strip(), "上一版标签已变更，停止回退")
        return previous

    def replace(self, old, new):
        if new == old:
            self.healthy()
            return "unchanged"
        # Keep the original image addressable even if the SSH session is interrupted.
        command("docker","tag",old,self.slug+":saved-"+old[7:])
        try:
            self.switch(new)
            command("docker","tag",old,self.previous)
            with tempfile.NamedTemporaryFile("w",dir=self.backup,delete=False) as receipt:
                receipt.write(old+"\n")
            os.replace(receipt.name, self.backup/"previous-image")
        except Exception:
            try:
                self.switch(old)
            except Exception:
                raise RuntimeError("切换失败，原镜像也未恢复健康，立即检查本站")
            raise RuntimeError("切换失败，已恢复并重新验证原镜像")
        return "switched"


def main():
    os.umask(0o077)
    action,slug,domain,app_id,compose,dockerfile,verifier,payload_hash,backup = sys.argv[1:]
    require(action in ("status","backup","publish","rollback"),"操作未知")
    target=Target(slug,domain,verifier)
    lockfile=Path("/run/lock/feishu-starter.lock")
    guard=lockfile.open("a") if action!="status" else (lockfile.open("r") if lockfile.exists() else nullcontext())
    with guard as lock:
        if lock is not None:
            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        target.verify(app_id,compose,dockerfile)
        old=target.current()
        result={"action":action,"slug":slug,"image":old}
        if action=="backup":
            result["backup_file"]=backup_database(target.db,target.backup)
        elif action in ("publish","rollback"):
            if action=="publish":
                if backup!="-":
                    verify_backup(target.backup,backup)
                new=target.build(sys.stdin.buffer.read(),payload_hash)
            else:
                new=target.previous_image()
            result.update(result=target.replace(old,new),image=new,prior_image=old)
        else:
            target.healthy()
        print(json.dumps(result),flush=True)


if __name__=="__main__":
    try:
        main()
    except RuntimeError as exc:
        sys.exit(str(exc))
    except (ValueError, KeyError, IndexError, OSError, subprocess.CalledProcessError):
        sys.exit("主机步骤未完成，请核对应用状态和备份，不自动重试")
