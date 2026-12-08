---
name: media-download
description: 下载用户指定的单个公开媒体作品，通过已注册的站点 Extractor 发现资源、选择可用版本、验证本地文件并保存来源记录。支持抖音、B 站、X（Twitter）与 YouTube 的单个公开视频，以及 YouTube 字幕；不用于账号批量采集、信息流、搜索结果采集、直播或直接转写。可选采集同作品最多 40 条公开一级评论。
---

# 通用媒体下载

用户必须提供一个作品 URL，也可以为本次任务指定输出目录。依次解析 URL、选择匹配的站点 Extractor、生成标准化 `MediaManifest`、应用共享选择策略、传输选中的资源、按需后处理，并在报告成功前验证文件。

## 首次运行与依赖

ZIP 安装只放置 Skill 的指令、代码和锁文件，不携带本机 `node_modules`、浏览器缓存、登录 Profile 或站点会话。开始下载前，从 Skill 根目录运行：

```sh
node scripts/setup.mjs --check
```

检查失败时，先向用户说明首次准备会写入 Skill 目录下的 `node_modules`，并可能把 Patchright Chromium 下载到当前用户的浏览器缓存；获得用户许可后再运行：

```sh
node scripts/setup.mjs --install
```

准备脚本要求 Node.js 22+、npm、FFmpeg 与 ffprobe。它只按 `package-lock.json` 安装 Node 依赖和对应 Chromium，不自动安装系统软件；系统依赖缺失或安装后复检失败时停止。不要把结构安装成功表述为运行环境已经就绪。

## 稳定边界

- Extractor 负责 URL 匹配和站点特有的资源发现。它报告作品的实际媒体类型与候选资源，不写入最终文件。
- `MediaManifest` 记录已发现的事实和访问要求；用户偏好属于 `SelectionPolicy`，执行状态属于 `DownloadJob`。
- Selector 与站点无关。内置策略先选择当前播放器使用的音视频合并资源；没有当前标记时回退到最低合并资源，只有合并资源不可用时才允许视频轨和音频轨无损封装。
- 图文作品的框架契约要求完整且有序的图片集合，实际支持范围以下文为准。
- Transport 共享执行 `DownloadPlan`；Extractor 声明 `direct-http`、`browser-session`、`browser-page` 或 `browser-playback` 访问要求。
- `browser-page` 传输使用页面 `fetch` 取得响应流；`browser-session` 使用当前 Context 的会话材料按 Range 分段请求。两者都按 Node 写流背压写入 `.partial`，不缓存完整媒体正文。
- 所有需要浏览器的任务共享本机默认 Profile，由唯一 `BrowserHost` 持有 Persistent Context 并串行执行；调用进程提交 `DownloadJob`。
- 用户明确要求自己选择清晰度时，调用者先用同一 Profile 打开作品，用户选好后关闭浏览器并取得当前视频尺寸，再提交带可选期望尺寸的新 Job；人工选择不增加 Job 状态。
- 正式下载链路不得启动或依赖 `NetworkProbe`。生产 Extractor 必须从站点页面、响应或明确接口直接生成 Manifest。
- 登录是 Extractor 的按需访问状态。Extractor 可以直接返回 `ready`，也可以在当前访问路径需要身份时返回 `login_required` 或 `captcha`。
- 抖音普通下载默认 Headless，不弹出窗口；B 站仍使用可见模式。混合队列在任务结束后关闭旧 Context，再以同一 Profile 切换模式，不并行打开该 Profile。不要因 Headless 失败自动改成可见模式或重试；按原错误和人工接管流程处理。
- Headless 不等于匿名：沿用本 Skill 的专用 Profile，不读取主 Chrome；本次只验证了匿名公开视频样本，评论仍可能返回 `unavailable`，不能承诺登录态和所有作品都已覆盖。
- 需要浏览器的 Extractor 初始状态为 `visible-required`，通过自身实机等价性验证后升级为 `headless-verified`。登录和 CAPTCHA 使用可见人机接管。
- 字幕是 `Asset.kind=subtitle`，作品仍是 `Content.kind=video`；字幕请求与语言属于 `SelectionPolicy`。只要视频候选可得，Selector 仍选出视频；`omitVideo` 在 DownloadPlan 中移除音视频传输和封装，不先下载再删除。
- Verifier 通过后报告成功。视频使用 ffprobe；字幕校验 UTF-8、WebVTT 文件头、时间码、非空正文和 SHA256。字幕校验只证明文件结构有效，不证明原字幕准确。

## 当前支持与运行

当前生产 Extractor 支持以下入口：

- X（Twitter）：`x.com/<作者>/status/<ID>`、`twitter.com` 等价链接及 `i/web/status/<ID>`。通过本机 `yt-dlp` 解析公开单视频推文，生成 Manifest，再由共享 HTTP Range 传输和 Verifier 交付 MP4。运行前额外执行 `node scripts/setup.mjs --check-x`；缺少 yt-dlp 时单独准备该工具，setup 不安装它。无需浏览器或登录 Profile，忽略 yt-dlp 用户配置；暂不支持需登录的作品、图文、多视频推文、直播、HLS-only 和评论。详细实现与验证边界见 [docs/extractors/x.md](docs/extractors/x.md)。

- YouTube：接受单个 `watch?v=`、`youtu.be`、`shorts` 或 `embed` 作品。视频由任务的可见 Chrome 播放页取得音视频分段，核对完整时间轴及全片解码后保存 MP4。只下字幕沿用独立 HTTP 路径，额外执行 `node scripts/setup.mjs --check-youtube` 检查 `yt-dlp`。同时请求视频和字幕时使用各自路径。详见 [YouTube 运行说明](docs/extractors/youtube.md)。

- 抖音：单个公开视频长链接、带 `modal_id` 的作品链接，以及最终能跳转到单作品页的抖音短链。Extractor 按作品 ID 定位目标 `RENDER_DATA` 对象，直接从该对象生成资源候选；正式下载不监听页面网络。
- B 站：`www.bilibili.com/video/<BV号>/` 和等价的 `m.bilibili.com` 单个公开视频链接。Extractor 优先使用页面自身发出的目标 `playurl` 响应；共享 Context 后续页面不再发出该响应时，通过页面会话显式调用公开 `view` 与 `player/playurl` 接口，并再次校验 BV 号、分 P CID 和 DASH 轨道。它不导入或接收开发期 NetworkProbe。

抖音和 B 站资源都使用当前 Context 会话材料的 `browser-session` Range 流传输。B 站 DASH 轨道按主地址、备用 CDN 顺序回退，选中的视频轨和音频轨由共享后处理器无损封装为 MP4。

独立音频、图文及其他站点目前只有框架契约，没有可发布的端到端实现；不要把它们报告为已支持。

使用默认保存目录时只需提交 URL：

```sh
node scripts/submit.mjs 'https://www.douyin.com/jingxuan?modal_id=作品ID'
node scripts/submit.mjs 'https://www.bilibili.com/video/BV号/'
node scripts/submit.mjs 'https://x.com/作者/status/推文ID'
```

需要指定本次任务的保存位置时，在提交阶段传入 `--output`；路径会解析为绝对路径并随 `DownloadJob` 持久化，因此同一个 Host 可以连续把不同任务保存到不同目录：

```sh
node scripts/submit.mjs 'https://www.douyin.com/video/作品ID' --output '/绝对路径/作者/作品'
```

`BrowserHost` 顺序处理队列，默认保存到 `~/Downloads`：

```sh
node scripts/host.mjs
```

没有逐任务目录的 Job 使用 Host 默认目录；`node scripts/host.mjs --output '/绝对路径'` 只覆盖这个回退值，也兼容迁移前的旧 Job。成功结果包含视频路径和同名的 `*.mp4.source.json`；来源记录保存规范作品身份、Extractor 已确认的作者与发布内容、可取得的非播放量互动快照，以及 SHA256、大小、时长、尺寸和音轨确认。`downloadedAt` 同时表示本次互动快照时间，不另建采集时间。失败结果保留错误码与错误信息，由调用者决定是否重新提交新 Job。

## YouTube 字幕文件

只保存字幕时，提交并运行 Host：

```sh
node scripts/submit.mjs 'https://www.youtube.com/watch?v=作品ID' --subtitles-only --output '/绝对路径/字幕'
node scripts/host.mjs
```

默认请求原语言字幕，优先作者提供的字幕，其次原语言自动字幕。通过 `--subtitle-languages en,zh-Hans` 请求指定语言；每种语言都须有可用轨道，否则以 `subtitles_unavailable` 失败，不伪造空文件。`--no-auto-subtitles` 禁用自动字幕。提取器不把 YouTube 机器翻译轨道当作原语言字幕，也不执行翻译。

`--subtitles` 表示同时请求媒体和字幕；`--subtitles-only` 表示选择作品资源后，下载计划只传输字幕，不请求音视频正文、不封装 MP4。未带字幕参数时沿用原有媒体下载行为。其他站点尚未报告字幕候选，不能承诺支持其字幕下载。

成功结果的 `subtitles` 数组列出完整 VTT 路径、语言、作者提供／自动生成标记、段数、字节数与 SHA256；字幕旁生成 `*.vtt.source.json` 来源记录。字幕保留取得的完整时间码和正文，不截成摘要。这里只校验字幕文件，未核对原音频或画面；字幕不存在或传输失败会如实失败。只下字幕时不采集评论，若同时请求评论，返回 `unsupported_mode`。

下载不改变内容权利状态；此 Skill 负责取得和验证文件，下游翻译或其他使用按原材料来源判断。

## 可选评论快照

用户要求评论时，提交 `node scripts/submit.mjs <作品URL> --output <目录> --comments 40`，上限可设为 1–40；不传参数沿用仅下载媒体的行为。评论由同一个 BrowserHost 在已核实作品身份的任务页采集，不另开 Profile，不使用开发探针或签名接口。

抖音评论采集先通过页面原生控件关闭“登录后免费畅享高清视频”的可关闭提示、“我知道了”新手引导和“继续看评论”提示，再读取可见评论区。按平台当前默认顺序读取公开一级评论，保留原文与表情，不主动展开回复、不切换排序。最多滚动约 35 秒，去重并保持首次出现顺序；保存为视频同名的 `*.mp4.comments.json`，独立于原有来源记录 v2。记录 `source`、`capturedAt`、`sortLabel`、`requestedLimit`、`includesReplies=false`、`status`、`reason`、`items`。条目仅保存可取得的评论 ID、显示昵称、评论文字、显示时间和点赞文字，不保存头像、主页、IP属地或会话材料。

`--comments 40` 表示请求上限为40条。实际数量受当前可见一级评论、页面加载及登录条件限制。列表显示“登录后可看更多”等明确访问提示时，已有样本返回 `partial` / `login_required`，无样本返回 `unavailable` / `login_required`，保留实际条数与请求上限，由调用者决定后续访问方式。

状态必须如实解释：`limit_reached` 达到请求上限；`exhausted_visible` 当前页面显示已到末尾；`partial` 得到部分但加载停止；`empty` 页面明确显示无评论；`unavailable` 无法取得。B 站和 X 暂不支持评论采集，返回 `unsupported_site`。评论不可得不把已通过校验的视频说成失败，结果包含评论路径、状态及实际条数。达到可见末尾不代表取得平台总数；默认排序可能受个性化与平台展示影响，样本不代表全部观众。

## 人工接管与退出

`captcha` / `login_required` 是站点访问状态，和运行命令的权限审批分开。收到这些错误时，先核对可见页面；隐藏挂件或文案中出现“验证码”不足以证明需要人工验证。不要绕过真实验证码。

以下人工接管适用于使用共享浏览器的 Extractor。X 的公开解析失败返回 `x_extraction_failed`，先检查作品可用性、网络和 yt-dlp 版本；当前 X 适配器不导入登录态，也不通过共享浏览器恢复。YouTube 视频沿用 Skill 专用浏览器；只有页面明确要求登录时，才按下列步骤打开登录窗口。字幕解析仍以公开访问为限。

确认需要用户操作时：

1. 提交 `node scripts/browser.mjs open <失败Job的ID>`；已有 Host 会处理命令，没有 Host 时运行 `node scripts/host.mjs`。
2. 看到 `manual_open` 后，立即向用户说明专用 Chrome 已打开、实际需要做什么，并提供“已完成／取消”的交互入口；支持结构化提问时使用该入口，否则明确请用户回复。不要把它称为“等待批准”，也不要只轮询 Host 而不给用户交互。
3. 用户确认完成或取消后，运行 `node scripts/browser.mjs close`，等待命令完成并确认 Host 退出。只有用户确认完成且要继续下载时才提交新 Job；保留原失败记录，不自动重试。

人工窗口关闭或等待满10分钟时，Host 会发出 `manual_window_closed` / `manual_timeout`，关闭 Context、释放 Profile 后退出，尚未领取的下载任务保留在队列中。超时不代表用户完成、同意或取消；向用户说明实际状态，不宣称下载成功，也不要自动重新打开接管窗口。

修改框架契约前，先读 [docs/architecture.md](docs/architecture.md)。修改或运行站点 Extractor 前，先读 `docs/extractors/` 下的对应文档。

开发或修复 Extractor 时，可以临时使用 `src/dev/network-probe.mjs` 观察网络。Probe 输出必须写入显式指定的临时目录，不能接入 `BrowserHost`、生产 Extractor 或 SQLite，也不能把原始探针数据作为发布制品；结论确认后更新对应 Extractor 文档并删除现场。

本机状态只放在 `~/.codex/state/media-download/`：`profiles/default/` 保存 Chrome Profile，`jobs.sqlite` 保存调度队列，`locks/` 保护 Profile 独占。Skill 目录只保存逻辑、文档和依赖声明；下载结果保存在用户选择的输出目录。
