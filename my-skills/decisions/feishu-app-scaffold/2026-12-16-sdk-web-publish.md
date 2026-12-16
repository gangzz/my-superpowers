# 复用注册回执，网页配置和提审交给 SDK

用户反馈新应用已经完成扫码，仍被要求复制后台 App ID、手填移动网页和提交版本。旧版用开发者后台作第二次身份核对，缺管理权限时又把配置交给了用户。

[初始化入口](../../feishu-app-scaffold/scripts/new_app.py)使用扫码回执中的 App ID。原值保留在本应用主机私有配置，本地档案仅存 SHA256 指纹。旧项目缺少指纹时，[执行工具](../../feishu-app-scaffold/scripts/feishu_web.py)在主机上校验原部署包、注册锁、回执及文件权限，只取回指纹。无权自查、回执不明或发现冲突都不要求用户提供 ID、链接或密钥。

[网页发布流程](../../feishu-app-scaffold/references/mobile.md#web)采用已有 Go SDK。用应用身份读取权限与版本，按确认表在原应用上补齐必要管理权限。配置移动入口、重定向及创建者可见范围，提交前保留已有桌面能力。已上线且匹配时不重复提交。待审、陌生草稿、异常权限和回执不明时暂停。避免把版本可见性建议当成最终可见范围，也不推断独立外部共享开关已关闭。

本地用[模拟传输](../../feishu-app-scaffold/scripts/cmd/webapp/main_test.go)核实 SDK 请求和权限边界，用[回执测试](../../feishu-app-scaffold/scripts/test_feishu_web.py)验证旧工程接续。真实租户能否通过扫码授予管理权限、发布是否获批及手机体验仍需在实际应用中验证。
