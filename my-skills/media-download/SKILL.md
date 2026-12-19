---
name: media-download
description: 按 URL 独立下载用户指定的公开媒体作品，默认最低可用分辨率，可指定画质，B 站支持选择浏览器身份和指定页面，验证本地文件并保存来源记录。支持抖音、B 站、X（Twitter）与 YouTube 的单个公开视频，以及 YouTube 字幕；不用于账号批量采集、信息流、搜索结果采集、直播或直接转写。可选采集同作品最多 40 条公开一级评论。
---

# 通用媒体下载

每个下载请求对应一个作品 URL。可在一次提交中列出多个明确的 URL，共用本次参数。依次解析 URL、选择匹配的站点 Extractor、生成标准化 `MediaManifest`、应用共享选择策略、传输选中的资源、按需后处理，并在报告成功前验证文件。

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
- Selector 与站点无关。默认在可交付的候选中选最低分辨率，同分辨率优先自带音频的资源。需分轨时只封装同一段的音视频。
- 图文作品的框架契约要求完整且有序的图片集合，实际支持范围以下文为准。
- 主流程按资源的访问方式调用 Fetcher，将选定的视频、音频或字幕取回临时文件。已提取的统计数据和评论直接写入来源记录或附件。详见[职责与示例（HTML）](docs/architecture.html)。
- `browser-page` 传输使用页面 `fetch` 取得响应流；`browser-session` 使用当前 Context 的会话材料按 Range 分段请求。两者都按 Node 写流背压写入 `.partial`，不缓存完整媒体正文。
- 普通浏览器任务共享 Skill 的独立 Profile，由唯一 `BrowserHost` 持有 Persistent Context 并串行执行；调用进程提交 `DownloadJob`。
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

- X（Twitter）支持 `x.com/<作者>/status/<ID>`、`twitter.com` 等价链接及 `i/web/status/<ID>`。用 Skill 专用可见浏览器读取公开单视频推文，由共享 HTTP Fetcher 下载 MP4。暂不支持受限作品、图文、多视频、直播、仅有 HLS 的视频和评论。详见 [X 运行说明](docs/extractors/x.md)。

- YouTube 支持单个 `watch?v=`、`youtu.be`、`shorts` 或 `embed` 作品。可见浏览器从播放页获取视频或字幕。视频核对音视频时间轴并完整解码后交付 MP4，字幕以 VTT 交付。详见 [YouTube 运行说明](docs/extractors/youtube.md)。

- 抖音：单个公开视频长链接、带 `modal_id` 的作品链接，以及最终能跳转到单作品页的抖音短链。Extractor 按作品 ID 定位目标 `RENDER_DATA` 对象，直接从该对象生成资源候选；正式下载不监听页面网络。
- B 站支持 `www.bilibili.com/video/<BV号>/` 和等价的手机端链接。每个 URL 只取一个视频。按 `view` 列表核实 BV、页面序号和 CID，再请求对应的 `player/playurl`。

抖音和独立 Profile 的 B 站资源使用当前 Context 会话材料的 `browser-session` Range 流传输。B 站 DASH 轨道按主地址、备用 CDN 顺序回退，选中的视频轨和音频轨由共享后处理器无损封装为 MP4。

独立音频、图文及其他站点目前只有框架契约，没有可发布的端到端实现；不要把它们报告为已支持。

## 清晰度、浏览器和多个 URL

- `--quality lowest` 是默认值。用户说“最高画质”时用 `highest`，明确要求当前档位时用 `current`（B 站采用接口返回的档位，未必与另一个标签页的手选档位一致）。用户说“1080p”“4K”时传 `--quality 1080p` 或 `--quality 4k`。指定档位缺失返回 `quality_unavailable`，落盘尺寸不符返回 `quality_not_applied`。不要静默降档、放大或把站点档位当实际尺寸。B 站宽银幕的 4K 档可以是 4096×1716。其他站点依据候选高度匹配。只有一个自适应播放源的站点无法保证指定档位，交付时以实测为准。
- `--profile skill` 默认使用专用配置。B 站用户要求用本人 Chrome 或已授权使用该身份取得目标画质时，传 `--profile chrome`，**先读[日常 Chrome 接入](docs/chrome-profile.md)**。由调用者用已连接的浏览器工具完成一次交接。仅启动命令行不会自动操控日常浏览器，其他站点不使用该入口。
- B 站链接用 `?p=7` 指定第七个视频，省略 `p` 默认第一段。用户要求整部作品时，调用者确认页面列表并列出目标 URL。Skill 按提交顺序逐个执行，每个 URL 有独立 Job 和结果。只重提需要重试的 URL。重复提交成功的 URL 会另存文件。
- 是否拼接、跳号或疑似错序如何判断、成片如何排序，都交给调用者。Skill 不跨分 P 合并，也不自动删除已有交付。用户要求清理中间文件时，调用者还要辨别被最终版本替代的旧文件，保留明确要求留存的版本。

```sh
node scripts/submit.mjs 'https://www.bilibili.com/video/BV号/?p=1' 'https://www.bilibili.com/video/BV号/?p=2' --profile chrome --quality 4k --output '/绝对路径/作品'
node scripts/host.mjs
```

## 提交与执行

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

没有逐任务目录的 Job 使用 Host 默认目录；`node scripts/host.mjs --output '/绝对路径'` 只覆盖这个回退值，也兼容迁移前的旧 Job。单段成功结果包含视频路径和同名的 `*.mp4.source.json`；来源记录保存规范作品身份、Extractor 已确认的作者与发布内容、可取得的统计快照（播放量和下载量仅在目标作品明确提供时保存），以及 SHA256、大小、时长、尺寸和音轨确认。`downloadedAt` 同时表示本次互动快照时间，不另建采集时间。B 站来源记录还包含该 URL 的序号、标签和 CID。失败结果保留错误码和错误信息。

## YouTube 字幕文件

只保存字幕时，提交并运行 Host：

```sh
node scripts/submit.mjs 'https://www.youtube.com/watch?v=作品ID' --subtitles-only --output '/绝对路径/字幕'
node scripts/host.mjs
```

默认请求原语言字幕，优先作者提供的字幕，其次原语言自动字幕。通过 `--subtitle-languages en,zh-Hans` 请求指定语言；每种语言都须有可用轨道，否则以 `subtitles_unavailable` 失败，不伪造空文件。`--no-auto-subtitles` 禁用自动字幕。提取器不把 YouTube 机器翻译轨道当作原语言字幕，也不执行翻译。

`--subtitles` 同时请求视频和字幕。`--subtitles-only` 只保存字幕和来源记录。播放器加载字幕时可能缓冲音视频或播放广告，任务不保存音视频分段，也不封装 MP4。其他站点暂未提供字幕候选。

成功结果的 `subtitles` 数组列出完整 VTT 路径、语言、作者提供／自动生成标记、段数、字节数与 SHA256；字幕旁生成 `*.vtt.source.json` 来源记录。字幕保留取得的完整时间码和正文，不截成摘要。这里只校验字幕文件，未核对原音频或画面；字幕不存在或传输失败会如实失败。只下字幕时不采集评论，若同时请求评论，返回 `unsupported_mode`。

下载不改变内容权利状态；此 Skill 负责取得和验证文件，下游翻译或其他使用按原材料来源判断。

## 可选评论快照

用户要求评论时，提交 `node scripts/submit.mjs <作品URL> --output <目录> --comments 40`，上限可设为 1–40；不传参数沿用仅下载媒体的行为。评论由同一个 BrowserHost 在已核实作品身份的任务页采集，不另开 Profile，不使用开发探针或签名接口。

抖音评论采集先通过页面原生控件关闭“登录后免费畅享高清视频”的可关闭提示、“我知道了”新手引导和“继续看评论”提示，再读取可见评论区。按平台当前默认顺序读取公开一级评论，保留原文与表情，不主动展开回复、不切换排序。最多滚动约 35 秒，去重并保持首次出现顺序；保存为视频同名的 `*.mp4.comments.json`，独立于原有来源记录 v2。记录 `source`、`capturedAt`、`sortLabel`、`requestedLimit`、`includesReplies=false`、`status`、`reason`、`items`。条目仅保存可取得的评论 ID、显示昵称、评论文字、显示时间和点赞文字，不保存头像、主页、IP属地或会话材料。

`--comments 40` 表示请求上限为40条。实际数量受当前可见一级评论、页面加载及登录条件限制。列表显示“登录后可看更多”等明确访问提示时，已有样本返回 `partial` / `login_required`，无样本返回 `unavailable` / `login_required`，保留实际条数与请求上限，由调用者决定后续访问方式。

状态必须如实解释：`limit_reached` 达到请求上限；`exhausted_visible` 当前页面显示已到末尾；`partial` 得到部分但加载停止；`empty` 页面明确显示无评论；`unavailable` 无法取得。B 站、X 和 YouTube 暂不支持评论采集，返回 `unsupported_site`。评论不可得不把已通过校验的视频说成失败，结果包含评论路径、状态及实际条数。达到可见末尾不代表取得平台总数；默认排序可能受个性化与平台展示影响，样本不代表全部观众。

## 人工接管与退出

`captcha` / `login_required` 是站点访问状态，和运行命令的权限审批分开。收到这些错误时，先核对可见页面；隐藏挂件或文案中出现“验证码”不足以证明需要人工验证。不要绕过真实验证码。

以下人工接管适用于使用共享浏览器的 Extractor。X 解析失败时先检查推文可用性和网络。YouTube 视频和字幕都使用 Skill 专用浏览器。只有页面明确要求登录时，才按下列步骤打开登录窗口。

确认需要用户操作时：

1. 提交 `node scripts/browser.mjs open <失败Job的ID>`；已有 Host 会处理命令，没有 Host 时运行 `node scripts/host.mjs`。
2. 看到 `manual_open` 后，立即向用户说明专用 Chrome 已打开、实际需要做什么，并提供“已完成／取消”的交互入口；支持结构化提问时使用该入口，否则明确请用户回复。不要把它称为“等待批准”，也不要只轮询 Host 而不给用户交互。
3. 用户确认完成或取消后，运行 `node scripts/browser.mjs close`，等待命令完成并确认 Host 退出。只有用户确认完成且要继续下载时才提交新 Job；保留原失败记录，不自动重试。

人工窗口关闭或等待满10分钟时，Host 会发出 `manual_window_closed` / `manual_timeout`，关闭 Context、释放 Profile 后退出，尚未领取的下载任务保留在队列中。超时不代表用户完成、同意或取消；向用户说明实际状态，不宣称下载成功，也不要自动重新打开接管窗口。

修改框架契约前，先读 [架构与职责（HTML）](docs/architecture.html)。修改或运行站点 Extractor 前，先读 `docs/extractors/` 下的对应文档。

开发或修复 Extractor 时，可以临时使用 `src/dev/network-probe.mjs` 观察网络。Probe 输出必须写入显式指定的临时目录，不能接入 `BrowserHost`、生产 Extractor 或 SQLite，也不能把原始探针数据作为发布制品；结论确认后更新对应 Extractor 文档并删除现场。

本机状态只放在 `~/.codex/state/media-download/`：`profiles/default/` 保存 Chrome Profile，`jobs.sqlite` 保存调度队列，`locks/` 保护 Profile 独占。Skill 目录只保存逻辑、文档和依赖声明；下载结果保存在用户选择的输出目录。
