# 新应用归属由本人扫码决定

此前在[确认表](../../feishu-app-scaffold/references/new-app/confirmation.md)中填写组织，还要申请操作浏览器来核对组织和创建者。用户决定由本人在手机飞书扫码时完成选择。确认表保留应用、主机、代码位置和资源，不再收集组织名称或成员名单。已经确认的项目沿用原进度。

[创建流程](../../feishu-app-scaffold/references/mobile.md)到扫码步骤直接给出二维码和有效期。重名检查保留已知应用、项目档案、主机资源、DNS 和注册锁。不查组织后台就无法证明平台内所有同名应用都已排除。遇到实际冲突或不确定的回执，停止重复注册。

[注册程序](../../feishu-app-scaffold/assets/starter/feishu-setup/register.go.tmpl)在保存回执后输出 App ID 指纹。[脚手架](../../feishu-app-scaffold/scripts/new_app.py)自动记入档案，启动时与主机回执比对。只信任本次扫码回执及后续登录验证，保留仅创建者访问、首次登录绑定和已有应用隔离。发布审批与手机验收仍各自核实。

[更新流程](../../feishu-app-scaffold/references/release.md)保留历史组织备注，不以它选择目标。旧工程只接受校验通过的原模板，注册时临时编译新版程序，不改写已有源码。
