# 如何验证

从 scripts 目录运行。Go 1.24+，桥接测试使用 Node.js 22.13+。Go 依赖版本见 go.mod。运行前核对测试环境，数据库集成测试只使用本机预置的 postgres:16-alpine 容器，绑定随机回环端口，数据在临时内存盘。

```sh
go vet ./...
go test -count=1 ./...
node test-bridge.mjs
work=$(mktemp -d)
SYNTHETIC_QR_DIR="$work" sh check-postgres.sh
uv run --no-project --with pillow --with zxing-cpp python verify-qr.py "$work"
```

普通 go test 会跳过数据库用例。集成脚本只接临时容器，实际使用 SDK 但扫码服务器由 httptest 模拟。解码脚本只能读取合成的 user.png 和 tenant.png。验收检查如下。

- 匿名、错误租户、非成员、外站请求、过期授权码、错绑 state 和重放均拒绝。两人会话独立，更换处理器与连接池后读取原会话。真实活动可续期，超过空闲上限或绝对期限、退出后不可用。
- 增量授权按开启的能力取范围。无权限、不同人员、回调缺少 scope 或资源验证失败时不可返回已授权。前端拒绝时无二次提交。
- 两种扫码身份分别解码，验证旧应用、最小模板和唯一新增项。核对中断、返回不同应用、权限增减超出预期及凭证文件权限。

真人验收仅在独立试点。先验两人登录、同设备换号、重启后会话。再验一项缺失权限，管理员或授权开发者确认二维码，复查原应用范围。需要员工委托时由本人同意，最后读取指定试验对象。不得从模拟通过推断已完成真人和资源验收。

## 新建网页应用的离线回归

在 scripts 目录运行 `python3 -B -m unittest discover -p 'test_*.py'` 和 `GOPROXY=off go test -count=1 ./cmd/webapp`。前者核对回执恢复、私有二维码、授权标记与发布接续。后者经模拟 HTTP 传输验证真实 Go SDK 的路径、请求体、缺权、草稿冲突、版本回读和重复提交保护。覆盖网页已上线但默认仍是机器人、单独修正、版本延迟、待审、桌面变化与修正后仍失败。确认没有入口核验回执时无法通过手机验收。[部署测试](../scripts/test_deployment.py)在隔离目录模拟站点增减、证书或响应失败、恢复原配置、容器异常、数据库未加密和依赖隔离。发布轮询测试用模拟时钟间隔验证同步、审批、超时、无关版本及修正次数。保留测试输出在本地，不向用户转发模拟二维码。真实权限是否开放、平台审批和手机体验需要按项目另验。

## 参考实现与取舍

仅研究公开代码和测试。未复制或执行外部项目业务脚本。

| 来源 | 可复用经验 | 这里的取舍 |
| --- | --- | --- |
| [Stock Flow](https://github.com/algo-boost/stock-flow/blob/84a9b6ee12cb0391ef680a0a41d40d39968725d3/frontend/src/auth/feishu.ts) | 等 H5 SDK 就绪后取码 | 不预取群和通讯录权限，不用进程内字典保存会话 |
| [OptiMax](https://github.com/wherexml/optimax-starter/blob/7065ae1917c6cbe500e358995ccc49a9db400672/apps/server/src/core/feishu.test.ts) | 错租户拒绝、服务端会话、失败测试 | 不移植管理后台及浏览器 v2 授权流程 |
| [Feishu SSO](https://github.com/duskroot/feishu-sso/blob/0cb39c3263aab996a3e9e67c6bc284af1510e34a/internal/feishu/client.go) | Go 后端换码取人 | 用可撤销的 PostgreSQL 会话替代 JWT 续签 |
| [Nexio](https://github.com/ZYPyDoki/nexio-fsweb/commit/f80272c4ad76c17fe18dd83a9ac791fd093671bb) | 曾遇到 20049，端内码和浏览器 PKCE 参数混用有风险 | 本版只做端内，单独测换码参数 |
