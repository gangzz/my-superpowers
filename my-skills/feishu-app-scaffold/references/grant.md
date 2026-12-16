# 申请最少权限

先把自然语言换成具体动作。用户说“文档权限”时区分读取正文、创建文档、修改正文。用户说“扫知识库”时区分列空间、枚举已知空间的节点、读取节点正文。不要默认全库遍历。

| 操作 | 工具参数 | 单项候选范围 |
| --- | --- | --- |
| 读取新版文档 | doc-read | docx:document:readonly |
| 修改已有新版文档 | doc-write | docx:document:write_only |
| 列出当前身份可见空间 | wiki-spaces | wiki:space:retrieve |
| 列已知空间的子节点 | wiki-nodes | wiki:node:retrieve |
| 搜索多维表格记录 | base-search | base:record:retrieve |

按目标 API 核对 scope、支持的身份和字段要求。读后修改可能需要两项，写权限不包含读取。只列目录不索要正文权限。知识库入口对应的底层文档另验类型和资源访问。工具不接收开放式 scope 文本，不把错误里的可选项全部申请。其他接口先核实官方元数据，再扩展 [Catalog](../scripts/auth/feishu.go) 和测试。

## 第一关 · 应用已开通哪些权限

在 scripts 下执行。tenant 代表应用自己操作，user 代表员工本人操作。既有应用私有文件必须是仅所有者可读的 app_id、app_secret JSON。只传路径，不在参数、日志或消息里显示密钥。

```sh
go run ./cmd/grant -cap wiki-nodes -identity tenant
go run ./cmd/grant -cap wiki-nodes -identity tenant -credentials "$FEISHU_CREDENTIALS_FILE"
```

第一条离线。第二条仅在已允许核对该应用时使用，取应用临时令牌，GET /open-apis/application/v6/scopes，按 scope_type、scope_name 和 grant_status 核对。没有改权请求。若已有上位权限，先试指定资源。权限列表不能证明草稿版本没有在审，重复申请前核对后台。

仅在 missing、目标明确、没有在审重复项且已获本次同意时运行下式。摘要只是防选错应用或范围，不代表用户授权。二维码流程在操作者本机前台运行，保持进程在线。

```sh
go run ./cmd/grant -cap wiki-nodes -identity tenant -credentials "$FEISHU_CREDENTIALS_FILE" -request "$APPROVED_PLAN_DIGEST"
```

用 Go SDK v3.14.0 的 AppID 锁定原应用，CreateOnly=false，Preset=false，仅带所选身份的单一新增 scope。只私下向有权管理该应用的人展示临时 PNG，附原应用名称、动作和预期权限。不要公开托管，不发群，不写入版本库，不提供他人扫码。SDK 确认页受平台灰度影响。若页面要求创建应用、出现其他权限、目标企业不符或未显示预期差异，取消。二维码最迟在平台过期或本地 30 分钟上限时失效，进程提前中断则本次流程不可依赖。正常结束删除临时文件。

工具不自动提交版本、不代审批、不覆盖应用凭证。使用原凭证复查完整权限变化。待审核、凭证异常、范围超出预期或未查到生效时，停下核对。若扫码不适用，使用飞书官方后台对应应用的权限管理入口，按企业流程处理发布与审批。不要自动调用 scopes/apply，它没有按单项指定 scope 的参数。账号是企业管理员也不保证具备应用协作者权限。

## 第二关 · 当前员工是否授权

仅 user 分支。先确认已开通相同的 user scope，给 Server.Enabled 明确配置业务能力，提供一个只访问已允许测试资源的 Probe 回调。员工主动使用功能时调用 checkAccess('wiki-nodes')。后端从白名单生成 scopeList，客户端调用 requestAccess。返回后再核对原会话、人员与实际返回 scope，才调用 Probe。此版 Probe 只做一次核验，不保留 token。未配置回调时拒绝。409 表示应用权限未确认，403 包括拒绝或身份不符，424 表示资源探测失败，继续检查具体原因。禁止用其他人的授权补足本人权限。

## 第三关 · 目标资源能否访问

按原身份在同一指定对象进行最小可读验证。只读时优先返回对象是否可见，避免回传正文。空列表不能证明所有目标都可见。若资源不可见，请文档所有者或空间管理员仅授权该文档或指定空间。验证写入必须另有明确许可和隔离对象。扫码本身不能证明可以读取、写入或跨企业访问。

[官方 SDK 已有应用参数与灰度限制](https://github.com/larksuite/node-sdk/blob/main/scene/registration/types.ts) · [Go SDK 实现](https://github.com/larksuite/oapi-sdk-go/blob/v3.14.0/scene/registration/registration.go) · [权限缺失说明](https://open.feishu.cn/document/faq/trouble-shooting/how-to-fix-the-99991672-error?lang=zh-CN) · [应用授权接口](https://github.com/larksuite/node-sdk/blob/main/code-gen/projects/application.ts) · [知识库操作范围](https://github.com/larksuite/cli/blob/main/internal/registry/catalog/services/wiki.json) · [文档更新操作](https://github.com/larksuite/cli/blob/main/shortcuts/doc/docs_update.go)
