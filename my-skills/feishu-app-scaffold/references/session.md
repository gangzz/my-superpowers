# 登录与会话接入

## 接入方式

1. 先核对原应用的网页能力、入口完整 HTTPS URL、重定向 URL、可用成员与审批状态。开发环境优先用合成身份。不要重新创建应用或借用别的 CLI 登录态。
2. 在独立试验库一次性应用 [schema.sql](../scripts/auth/schema.sql)。运行账号仅需对应 schema 的使用权和这两张表的必要读写权。使用已验证的 TLS 连接或隔离测试库。禁止自动向生产库建表。安排清理过期 attempt、失效 session，清理任务不续期。
3. 把 [Go 包](../scripts/auth/) 引入目标工程，按目标模块调整 import。数据库驱动可用 pgx 的 database/sql 适配。用实际 HTTPS origin（不含路径）、服务器配置的应用和租户、成员资格检查函数初始化 Server。Idle 和 Max 由项目设置，Max 不能小于 Idle。示例仅用于接线。

```go
s := &auth.Server{
    DB: db, Client: auth.Client{App: app}, Origin: origin, Tenant: tenant,
    Idle: idleTTL, Max: absoluteTTL, Allowed: isActiveEmployee,
}
mux.Handle("/auth/", s)
```

4. 示例约定同源路径 /auth/。受保护的业务路由同样需在 Cookie 的路径内，逐次调用 s.Actor 并校验资源归属。已有独立应用前缀时，统一调整客户端路径、路由和 Cookie Path。会话 Cookie 限本机域，Secure、HttpOnly、SameSite=Lax。不要向不受信来源开放凭据跨域。业务写接口也要验证请求来源并防 CSRF。不要在静态 HTML 内嵌内部内容。
5. 在 Vue 3 中加载飞书官方 H5 SDK 后再调用 [enterFeishu](../scripts/feishu.ts)。端内冷启动、切换账号或身份不明时先清空旧画面，再验证当前飞书用户。普通页面内切换用 me，退出用 logout。客户端收到 401 后允许重新登录一次，用户拒绝时停止。接口没有就绪时给重试入口。
6. 服务端一次性消费浏览器绑定的 state，调用 v3 token 和 user_info，验证租户与成员后才写入随机会话摘要。只在真实活动时滑动续期，不用定时器模拟在线。应用、租户、人员三字段完整参与授权。单个部署按一个已知租户配置，多个企业要分别核实应用分发方式、准入、配置与数据隔离，禁止自动接纳陌生租户。

## 边界

本版只实现飞书客户端网页分支。普通浏览器 OAuth 属于另一个入口。不要把浏览器 PKCE verifier 传给端内未发起 PKCE 的授权码。当前不保存用户令牌、不申请 offline_access、不定时刷新。若业务必须长期代用户访问，先另行确认授权范围、密钥托管、轮换与撤销。用户会话本身不授予应用访问任意文档的能力。

[端内登录](https://open.feishu.cn/document/web-app/gadget-api/open-ability/login/requestaccess) · [增量授权](https://open.feishu.cn/document/sso/web-application-end-user-consent/webapp-incremental-authorization-access-guide) · [v3 换码](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/authentication-management/access-token/get-user-access-token-v3) · [身份查询](https://open.feishu.cn/document/server-docs/authentication-management/login-state-management/get)
