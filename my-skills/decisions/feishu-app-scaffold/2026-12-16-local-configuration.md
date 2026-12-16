# 本机配置与公开源码分离

个人称呼和部署目标留在仓库外。公开版本只含[示例](../../feishu-app-scaffold/assets/local.example.json)。[读取配置](../../feishu-app-scaffold/scripts/local_config.py)时仅向运行逻辑返回部署字段。姓名不参与扫码、身份判断或模板替换，配置中不存凭据和对话记录。

[确认表](../../feishu-app-scaffold/references/new-app/confirmation.md#local)展示本次候选。没有配置可离线讨论，示例值不能联机。模板、注册、SDK 网页入口和日常更新沿用同一目标。保留原项目严格校验，变更目标不自动迁移。公开 Skill 与生成的私有应用工程分别处理。

用[隔离测试](../../feishu-app-scaffold/scripts/test_local_config.py)验证缺省、错误配置、域名切换与个人字段隔离。发布前核对待推送提交及作者信息，不保留含个人信息的过渡版本。
