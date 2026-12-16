# 新建手机端登录应用

[确认表定稿](new-app/confirmation.md) → 检查与构建 → 按授权逐步执行 → 手机与服务端验收。

## 进度始终发在对话里

用户不用打开终端。给每步固定名称和顺序。定稿时列出全部步骤，每步开始、完成、暂停和恢复时都更新同一份简短进度。可在一次更新中同时标出刚完成及正在做的步骤。长步骤持续报告当前检查项。命令行输出只是依据，不能代替对话进度。以下为示例，不代表已执行。

```text
✅ 已完成　01 确认项目配置　02 连接主机
🔄 进行中　03 检查资源重名 · 正在并行核对 DNS 和 Docker、数据库
⬜ 未开始　04 初始化仓库及档案　05 生成代码和构建
⬜ 未开始　06 DNS 与 HTTPS　07 数据库　08 扫码创建
⬜ 未开始　09 启动容器　10 飞书发布及工作台入口核验　11 手机验收　12 服务端核验与档案更新
```

- 以实际输出和回读结果为准。只完成其中一项时保留父步骤“进行中”。检查失败时显示“⛔ 已暂停”，说明失败项、已发生的变更、保留的结果和恢复条件。后续步骤保持未开始。
- 需要本人操作改为“🙋 待你操作”，写明谁、在哪里、做什么、完成后如何继续。登录、确认条款、扫码和手机打开分别在需要时提示。等待管理员审核写“等待审批”，不反复催促。无需本人操作时自行继续。
- 出码命令保持存活并流式读取。看到 `QR ready` 立刻提示扫码和有效期。创建时回执已保存且指纹已写入档案才标为创建完成，授权时复查权限已生效才标为授权完成。不要展示敏感输出。

## 01 至 05　确认、检查与构建

沿用定稿表的 `target` 参数和 `plan_id`，所有命令均由代理运行。应用、主机、目录等改变会使原标记失效。尚未明确授权的操作停在执行前，禁止沿用旧实例许可。

```bash
confirmed=("${target[@]}" --confirmed-plan "$plan_id")
python3 "$tool" "${confirmed[@]}" --stage check-build
```

这是同一个阶段。连接主机后，并行检查 Docker、数据库名称与权威 DNS。两项都成功才开始生成。其余有依赖的步骤按顺序进行。命令只读访问目标和 DNS，生成及构建在本机完成。此阶段不改云端资源。

1. [入口脚本](../scripts/new_app.py)核对定稿标记、适配主机和代码目录。已有目录只接受与模板一致的工程。允许根目录有独立的 `.git/` 和匹配的 `app.yaml`，允许 `web/node_modules/`、`web/dist/` 和 `deploy/build/` 存放本地产物。仅按白名单打包。源码变动、额外文件或路径冲突先停。保留已生成项目，不重建已有业务应用。
2. 用已配 SSH 调用[主机脚本](../assets/starter/deploy/vm.bash.tmpl)的 inspect 分支和[重名检查](../scripts/check_names.bash)。核对主机身份、目录、Nginx、证书、续期脚本、Docker 项目、同名容器（含已停止）、镜像、网络、数据库和角色。核对 nginx 工作组 994、[本机配置](new-app/confirmation.md#local)中的两个网关及数据库证书主机名 `db.<domain>`。环境不符、其他待加载配置或并发发布都要停。
3. 查询权威 DNS，仅在所有权威服务器明确返回不存在时通过新域名检查。别名、通配解析、已有记录、结果不一致或查询失败均先核实，不能推定空闲。若目标原本属于当前应用，走接续流程。
4. 用[内置模板](../assets/starter/)生成 [Vue 前端](../assets/starter/web/)和 [Go 后端](../assets/starter/backend/main.go.tmpl)、[独立注册工具](../assets/starter/feishu-setup/)、`app.yaml` 并初始化独立 Git 仓库。已有匹配仓库直接沿用，不提交、不关联远端。按下方[构建依赖](#dependencies)准备后，[构建脚本](../assets/starter/deploy/check.sh.tmpl)执行前后端检查、模拟登录、Compose 静态检查、Linux 编译和离线打包。保存末行 JSON 里的完整 URL 和包摘要。
5. 命令完成后由代理补齐以下核查，全部通过再将“检查与构建”标为已完成。若有授权，在目标主机优先只读核对已有云厂商 CLI、目标区域和同名记录，不为此启动浏览器。核对 A、AAAA、CNAME 及其他占用。能查询不代表能新增，不试写验证。核对当前 ACME 订户协议、续期条件及费用。
6. 只据当前项目档案、已知应用和已有回执排查重复创建。没有同名线索时继续，不能声称已查遍平台。若发现同一应用已存在、已有注册锁或平台实际提示冲突，先核实是否接续，不能重复注册。

核查结果与表一致且已获准的部分直接继续。发生变化时仅回到受影响的行。组织名陌生、缺失或与历史不同均不影响新建。实际资源冲突、云端记录不明或授权范围不足时，暂停受影响的步骤。

<a id="dependencies"></a>
### 构建依赖

本机需要 Python 3.9+、Git、Go 1.24+、Node 22.13+、npm 和 Compose CLI。[check_build](../scripts/new_app.py) 在临时副本里分别按[后端](../assets/starter/backend/go.mod.tmpl)和[注册工具](../assets/starter/feishu-setup/go.mod.tmpl)各自的 `go.mod`、`go.sum` 下载并校验模块，按[网页清单](../assets/starter/web/package.json.tmpl)和[锁文件](../assets/starter/web/package-lock.json.tmpl)执行 `npm ci`，禁用安装脚本。优先用缓存，缺包时由代理从包源补齐。不得借用其他工程依赖或清空用户的 `node_modules`。准备失败则停止构建。`--stage prepare` 仅用于维护测试，要求已缓存依赖，全程离线。

[各子项目的测试命令](../assets/starter/README.md.tmpl)写入生成工程的 `README.md`。后端单测不要求安装 Node.js 或预先生成网页。联合检查时才将 `web/dist/` 临时复制到 `backend/dist/`，用 `embedweb` 构建单个服务并验证登录。首次构建产物保留在 `deploy/build/`。上传包仅含程序和白名单内的部署、控制与 SQL 文件，不含注册工具和源码树。

## 06 至 09　按授权逐步执行

只有在对应操作确已批准后，才由代理传入防误操作标记。标记本身不代表用户同意。若只批准其中一部分，限于对应独立阶段，不运行整批。DNS 由代理使用既有获准入口处理，禁止覆盖冲突记录或新建云密钥。等待权威和外部解析一致。Mac 若同时返回 198.18.0.0/15 和 2001:2::/48 的代理占位地址，入口改用 Google Public DNS 的 HTTPS 查询核对新域名。只发送域名与记录类型，不改系统解析。公网有额外地址、别名、查询异常或结果不一致时停下。脚本不修改 DNS 或开放平台页面。

按顺序分步执行。先核对前置条件，再执行，最后回读验证并更新进度。使用同一组 `confirmed` 参数。下列命令用于步骤 06 至 08，每次只运行当前已获准的一行。不要一次粘贴整段执行。不要直接执行模板或上传源码树。

```bash
python3 "$tool" "${confirmed[@]}" --stage bootstrap --approved-target "$slug/bootstrap"
python3 "$tool" "${confirmed[@]}" --stage https --approved-target "$slug/https" --terms "$approved_terms_url"
python3 "$tool" "${confirmed[@]}" --stage database --approved-target "$slug/database"
python3 "$tool" "${confirmed[@]}" --stage register --approved-target "$slug/register"
```

- **06 站点与 HTTPS**。DNS 变更前再次确认未占用，新增后核对权威记录和公网指向。bootstrap 上传白名单文件并验摘要。在 `/opt/<slug>/` 创建 release、backup、control、private 和 run。新增 `/etc/nginx/conf.d/zz-<slug>.conf` 和 `/var/www/<slug>-acme` 验证目录，校验公网 HTTP-01 后清理测试文件。初查和每次切换前后用 `nginx -T` 提取本机 IPv4 443 SSL 站点中明确配置的域名，排除当前应用及拒绝握手的占位站。逐一核验证书和 HTTP 响应，比较站点集合、证书序列号及状态码。切换前失败就停，切换后异常则恢复本站配置并复查。通配符、正则域名、仅 IPv6 或其他端口不在自动探测范围内，涉及这些入口时另行核对。
  https 核对同意的协议 URL，使用已有生产和测试账户。通过 `/etc/nginx/<slug>/endpoint.inc` 先返回 503，演练续期，专属 /etc/cron.d/slug 和 /usr/local/sbin/slug-renewed 只服务该域名。演练通过不能当成实际续期。
- **07 数据库**。[database](../assets/starter/deploy/database.bash.tmpl) 先 NOLOGIN 和新建空库，再初始化权限并限制访问。只有 TLS 成功、维护库及明文连接被拒才继续。随机口令只在 VM 上生成，留在 private/runtime_pw。
- **08 扫码创建**。register 先在 VM 独占预留注册位置。[官方 SDK 封装](../assets/starter/feishu-setup/register.go.tmpl)核对 CreateOnly、preset=false、空业务授权。保持进程存活，立刻把 QR ready 行指向的本地图片和失效时间只给本人，使用生成目录的绝对路径。只提示“请用手机飞书扫码创建「应用名」，二维码在 HH:MM 到期”。归属由本人在飞书端决定，不在对话中另问。勿展示链接、重放、转发或加入版本库。退出清除临时图。App Secret 经 SSH 标准输入写 private/runtime.json，两个私密文件均 0400。不读取其他应用或 Lark CLI。
   创建成功后，注册程序校验飞书返回的应用和创建者标识。无需查询成员列表。仅在回执成功保存到本应用的主机目录后，才把 App ID 的 SHA256 指纹交给本地脚本写入 `app.yaml`。不采集组织名称。缺少有效回执、指纹异常或写入失败时暂停，保留注册锁，不自动重试。

**09 启动容器**。自动读取本地档案指纹，主机从已保存的回执重新计算并比对，一致才启动。无需从浏览器抄取 App ID。手机和服务端验证通过之前，禁止后续版本发布。

```bash
python3 "$tool" "${confirmed[@]}" --stage launch --approved-target "$slug/launch"
```

<a id="web"></a>
## 10　通过 Go SDK 配置并发布网页应用

确认 Unix socket 的 /healthz 为 204、公网首页 200、/healthz 为 404、无登录 POST /auth/me 为 401 后继续。创建应用、授权生效、配置已提交、发布已受理、版本已上线、手机验收分别报告。此处全部由代理执行，不能要求用户进入后台填写表单。

[执行入口](../scripts/feishu_web.py)在本机离线编译 Linux 工具，上传到原应用的 private 目录，验摘要后临时运行，结束清理。完整 App ID 和密钥从主机已有的 `private/runtime.json` 读取，校验本地指纹。只操作该应用，不借用其他身份。下列命令逐步运行，只执行当前批准的动作。

```bash
python3 "$tool" "${confirmed[@]}" --stage web-status --approved-target "$slug/web-status"
python3 "$tool" "${confirmed[@]}" --stage web-authorize --approved-target "$slug/web-authorize"
python3 "$tool" "${confirmed[@]}" --stage web-configure --approved-target "$slug/web-configure"
python3 "$tool" "${confirmed[@]}" --stage web-publish --approved-target "$slug/web-publish"
```

1. **先查状态**。`web-status` 只查询飞书。用[SDK 工具](../scripts/cmd/webapp/main.go)查本应用权限，不依赖开发者后台自查 App ID。权限齐全时读取本应用、版本、移动入口、重定向及版本可见性建议。已满足要求就跳过写入。正在审核则等待，不再申请或提交。
2. **按需授权**。发现管理权限缺口，按[确认表](new-app/confirmation.md)执行。用户已批准两项管理权限时，直接运行 `web-authorize`。旧表未列或批准不完整时只为尚未获准的缺口说明用途和持续影响，取得同意后继续。用[授权流程](../scripts/cmd/webapp/workflow.go)锁定回执中的 App ID，禁止创建新应用，仅将本次缺失的应用身份管理权限放入授权码。收到 `QR ready` 后立即向本人展示临时图和有效期。扫码后用原凭据复查，不覆盖密钥。平台不支持扫码、授权被拒或审批未完成时，只报告具体权限与平台状态，禁止改走浏览器或让用户代配。业务权限仍走[单项增权](grant.md)。
3. **配置和提审**。确认表已批准配置、发布及必要时单独修正一次，运行 `web-publish`。旧表未包含修正授权时仅补齐授权差异。只批准配置时用 `web-configure`，不提交。配置[网页能力](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/application-v7/application-v7/application-ability/patch.md)的移动端主页，在[开发配置](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/application-v7/application-v7/application-config/patch.md)新增缺失的重定向地址。两处均用确认表的完整 HTTPS 根网址，保留末尾斜线。仅对创建者可见，不查成员，不增加机器人、通讯录、事件或可信域名。回读重定向，保存 `private/web-init.json`。发现无关草稿或配置冲突时保留现场，不能连带提交。
4. **发布并核验手机入口**。用[提交发布接口](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/application-v7/application-v7/application-publish/create.md)提交 `mobile_default_ability=web_app`，保留原 `pc_default_ability`，写入说明和理由。配置后如有本次产生的草稿，平台可能直接提交该草稿。没有草稿时按现有最大版本号递增末位。收到发布回执后，必须回读[应用](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/application-v6/application/get.md)、[版本列表](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/application-v6/application-app_version/list.md)和[当前线上版本详情](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/application-v6/application-app_version/get.md)，以工作台实际默认能力判断。

| 线上回读 | 下一步 |
| --- | --- |
| 应用启用、`online_version_id` 和版本号与回执一致、已审核，`redirect_urls` 和 `ability.web_app.mobile_url` 匹配，手机默认 `web_app`，桌面、权限、可见建议符合约定 | [发布工具](../scripts/cmd/webapp/workflow.go)返回 `WEB_READY` 后才标记入口已核实。直接进入步骤 11。 |
| 上述条件仅手机默认仍为 `bot` | 在已批准的一次修正范围内，再查权限、版本和草稿。已核实无待审或待发版本、两项管理权限及网页配置均未变化时，`web-publish` 只补发一个明确递增的版本，指定手机网页、保留原桌面能力。不重复修改网址、可见名单或权限，不重扫。提交前保存修正标记，回读版本和更新说明。 |
| 仍在审核、状态尚未同步 | 首次发布和修正均在保存有效回执后立即查询，再按 2、3、5、8、12、15 秒间隔最多复查 6 次，每次发布的等待上限为 1 分钟。只读查询，显示“进行中”及等待原因。超时保留回执，后续只用 `web-status` 核实。延迟上线后若仅手机仍进机器人，才可按原授权调用 `web-publish` 做一次修正。 |
| 回执不明、存在其他草稿、桌面能力或权限变化、修正后仍不符 | 暂停并说明具体差异。不要删记录、重复提交、重建应用，或让用户先进聊天页试错。 |

版本返回的 `is_all` 可能省略。只把唯一创建者且无部门、群组或其他成员视为仅创建者建议。单独修正版未提交新名单时，沿用首次发布已核实的建议并注明来源。版本建议无法证明管理员最终可见范围，也无法证明外部共享开关已关闭。若用户把独立核实设为上线前提，在提交前暂停。

## 11 至 12　手机验收、服务端核验与档案更新

入口核实后，请创建者从手机飞书工作台点击应用，确认直接进入网页，核对姓名和本应用用户 ID 后四位，试退出再登录。后四位取自本应用的 `open_id`，保留前导零，不读取手机号。不要用独立网址、机器人聊天页或已有会话代替工作台实测。手机仍进聊天页时，回到步骤 10 查状态，不标记验收完成。

用户确认后十分钟内运行下列检查。入口会再次调用 `web-status` 复核线上默认入口，再核对服务端会话。接口只读，临时工具的运行方式同步骤 10。

```bash
python3 "$tool" "${confirmed[@]}" --stage verify
```

[服务端检查](../assets/starter/deploy/verify.bash.tmpl)要求容器属于该应用且运行稳定、重启次数为零、只读根文件系统和内存等配置匹配。至少一条本应用数据库连接，所有连接均须为 TLS 1.2 或 1.3。首次验收还须无未过期的待完成登录请求，且近期有效会话与注册者、应用和固定企业一致。任何一项缺失或失败都保留未验收状态，另核对公网响应。只报结果或数量。首个经过飞书验证的注册者才能建立 run/tenant.pin，不能删掉重新绑定。会话空闲 24 小时、最长 7 天。用户令牌只在换码时使用，不读通讯录、不做 token 续期。退出再入未亲测就单列。

verify 通过后将 `app.yaml` 的 `verified` 更新为 true。后续业务修改请用[版本更新流程](release.md)。分别报告本地构建、站点、飞书发布和可见性、真人手机体验、服务端会话。等待真实登录时保留“待你操作”。

## 异常接续

沿用同一对话最后一份进度。用户说“继续”时，先对照已确认的目标和已有回执，核实中断的那一步，再更新进度。比如第 10 步已提交但未确认上线，先查 `web-status`，入口通过就进入第 11 步，不重复提审。无需另建进度文件。

- 仅在已确认目标范围内用 `--stage inspect` 复核中断现场，保留原项目和构建包。原先按哈希命名、尚未启动的已有工程可用 `--legacy` 替代 `--slug`，只接续原目录，禁止用它生成新应用。已上线但缺少档案的应用按原项目流程核查，不伪造验收状态。已有完成标记要复核实际状态。命令不会自动接管半成品，不能通过重命名、删库或重发二维码绕过检查。遇 registration.lock 且回执不明，先核实本次创建结果。若已建，只恢复该应用。只有确认未建且本人批准重试，才可清除该应用的空锁目录、重新出码。
- 旧表已确认、仅卡在组织核对时，保留已确认的配置和进度。按原应用、主机、用途和目录参数离线重算标记，继续原步骤，无需重新确认表格或补填旧组织备注。旧模板尚未扫码时，脚本编译时临时使用新版注册程序，保留工程文件。旧版已扫码且档案尚无指纹时，启动或配置阶段自动按原部署包摘要、注册锁、私有文件权限与回执恢复指纹。缺失或冲突则保留现场，禁止向用户索取 App ID、后台链接、凭据或要求重扫。
- 已获准回退时使用 `--stage pause --approved-target "$slug/pause"`，恢复本站 503 再停该容器。若已发布，另按授权收回该应用可用范围。彻底撤回需单独确认，先禁止该账号登录，核对备份差异只撤本角色 HBA 段并重读。只处理本应用的 DNS、证书、续期和代理，数据保留到明确同意删除。绝不整份覆盖共享配置。

## 离线维护验证

在开发版目录执行 `python3 -B -m unittest discover -s scripts -p 'test_*.py'`。默认仅用临时目录、合成名称与模拟主机验证，PostgreSQL 集成测试另行启用。需要真实本地编译时在临时目录用两个不同应用名和短名生成离线表，使用对应测试标记运行 `--stage prepare`，同名再跑一次比较上传包摘要。prepare 只做离线构建，不用于正式新建流程。测试通过不能代替云端和真人验收。已有应用增权另见[授权步骤](grant.md)。
