#!/usr/bin/env python3
"""已有应用的更新入口。默认只读本地 app.yaml，不连接主机。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

sys.dont_write_bytecode = True
import new_app as app


def load(root):
    record = app.read_record(root)
    for key in ("app","slug","host","purpose"):
        app.require(isinstance(record.get(key),str),"档案缺少 "+key)
    slug = record["slug"]
    legacy = bool(re.fullmatch("fs-[a-f0-9]{12}",slug))
    profile = app.profile(record["app"],None if legacy else slug,legacy=legacy)
    plan = app.describe(profile,root,host=record["host"],purpose=record["purpose"])
    app.require(app.VM_HOST and record["host"]==app.VM_HOST,"目标主机未配置或未适配")
    return app.validate_record(root,plan),app.render(profile,root)


def build(root, files, data):
    if "backend/main.go" in files:
        return app.check_build(root, files, updating=True)
    # Application code may change. Deployment templates, target and build entry stay fixed.
    for name, expected in files.items():
        if name.startswith("deploy/") or name in ("check.sh","build-web.sh","package-local.sh"):
            path=root/name
            app.require(app.matches_template(name,path,expected),
                        "构建或部署配置已变更，请单独核对 "+name)
    for path in (root/"build",root/"dist"):
        app.require(not path.is_symlink() and not any(f.is_symlink() for f in path.rglob("*")),
                    "构建路径存在符号链接")
    app.require(('const hostname = "'+data["url"][8:-1]+'"') in (root/"main.go").read_text(),
                "源码与域名不匹配")
    app.check_build(root, files)
    return app.project_tree.binary(root/"build",data["slug"])


def request(action, data, files, payload=b"", backup="-"):
    app.local_config.require_target(app.LOCAL)
    app.require(data["url"] == "https://"+data["slug"]+"."+app.DOMAIN+"/" and data["host"]==app.VM_HOST,
                "更新目标与本机配置不符")
    server=Path(__file__).with_name("release_host.py").read_text(encoding="utf-8")
    args=["python3","-I","-c",server,action,data["slug"],app.DOMAIN,data["app_fingerprint"],
          hashlib.sha256(files["deploy/compose.yaml"]).hexdigest(),
          hashlib.sha256(files["deploy/Dockerfile"]).hexdigest(),files["deploy/verify.bash"].decode(),
          hashlib.sha256(payload).hexdigest(),backup]
    raw=subprocess.check_output([*app.SSH,shlex.join(args)],input=payload)
    try:
        result=json.loads(raw)
    except ValueError:
        raise SystemExit("未收到可靠回执，先核对线上版本，切勿重试写入")
    app.require(isinstance(result,dict) and result.get("action")==action and result.get("slug")==data["slug"]
                and re.fullmatch("sha256:[0-9a-f]{64}",str(result.get("image"))),"主机回执与目标不符")
    if action=="backup":
        app.require(re.fullmatch(r"[0-9a-f]{32}\.dump",str(result.get("backup_file"))),"缺少备份回执")
    if action in ("publish","rollback"):
        app.require(result.get("result") in ("switched","unchanged"),"镜像切换未确认")
    return result


def backup_db(root, data, files, schema):
    with app.step("备份本应用 PostgreSQL，并验证归档可读"):
        result=request("backup",data,files)
        app.write_record(root,{**data,"pending_schema":schema,"backup_file":result["backup_file"]},previous=data)
        print(data["deploy"]+"/backup/"+result["backup_file"],flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project",required=True,type=Path)
    parser.add_argument("--action",choices=("plan","check","status","publish","backup","rollback"),default="plan")
    parser.add_argument("--approved-target",help="仅在当次授权后传入 短名/动作")
    parser.add_argument("--schema-applied",action="store_true",help="已单独核实兼容性、备份和结构变更完成")
    args=parser.parse_args()
    root=args.project.expanduser().resolve()
    os.umask(0o077)
    data,files=load(root)
    action=args.action
    schema=app.schema_hash(root)
    changed=schema!=data["schema_hash"]
    print(f'{data["app"]} · {data["host"]} · {data["url"]} · {data["database"]}',flush=True)
    print("结构文件有变化，先备份并核对迁移" if changed else "未发现 SQL 文件变化",flush=True)
    if action=="plan":
        print("仅本地计划 · 发布将重建本应用容器，短时中断，失败尝试恢复旧镜像。")
        return
    if action=="check":
        with app.step("本地测试、编译、摘要校验"):
            build(root,files,data)
        return
    app.require(data["verified"] and data["app_fingerprint"],"缺少初次应用绑定及验收，禁止接管")
    if action!="status":
        app.require(args.approved_target==data["slug"]+"/"+action,"缺少本应用、本次操作的授权标记")
    if action=="backup":
        backup_db(root,data,files,schema)
        return
    if action=="publish":
        backup="-"
        if changed:
            if data["pending_schema"]!=schema or not data["backup_file"]:
                backup_db(root,data,files,schema)
                raise SystemExit("已暂停 · 本次只完成备份。请单独核对兼容迁移和数据库实测结果，再继续发布")
            app.require(args.schema_applied,"已暂停 · 尚未核实本次数据库迁移结果，不自动执行 SQL")
            backup=data["backup_file"]
        with app.step("本地测试、编译、摘要校验"):
            payload=build(root,files,data)
            app.require(app.schema_hash(root)==schema and app.read_record(root)==data,"构建期间档案或 SQL 已变化")
        with app.step("校验目标、切换镜像并验证服务"):
            result=request(action,data,files,payload,backup)
        if changed:
            app.write_record(root,{**data,"schema_hash":schema,"pending_schema":""},previous=data)
    else:
        with app.step("回退应用镜像并验证" if action=="rollback" else "核查当前容器与服务"):
            result=request(action,data,files)
    print("当前应用镜像",result["image"],flush=True)


if __name__=="__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(f"步骤停止，返回码 {exc.returncode}。先核查主机当前状态，不自动重试。")
