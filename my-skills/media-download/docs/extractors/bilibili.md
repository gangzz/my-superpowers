# Extractor 决策记录：`bilibili`

## 范围

- 支持的 URL 家族：`www.bilibili.com/video/<BV号>/`、`m.bilibili.com/video/<BV号>/` 及同域等价标准视频页。
- 排除的 URL 家族：`b23.tv` 短链、番剧、课程、直播、收藏夹、稍后再看、搜索结果、用户空间批量采集和互动数据。
- 返回的内容类型：单个公开视频的 `video`。

## 当前能力

- 浏览器能力：`visible-required`。无头模式已用于开发期多样本验证，但尚未完成与默认可见 Profile 的完整等价性门槛，因此不升级能力声明。
- 独立配置为默认方式。日常 Chrome 通过[单次交接](../chrome-profile.md)提供分 P 和轨道。
- 访问状态检测：识别 `captcha`、明确的 `login_required` 与 `unavailable`；普通页面上的登录推广文案不等于下载必须登录。
- 人工处理入口：原始作品 URL。
- 所有页面先从公开 `x/web-interface/view` 核实 BV 号与目标页码，再用对应 CID 请求 `x/player/playurl`。未指定页码时取第一段。
- 独立配置使用 `browser-session`，日常 Chrome 的短期链接由无 Cookie 的 `direct-http` 传输。DASH 视频轨与音频轨分别传输并无损封装；同一轨道按 `baseUrl`、`backupUrl` 顺序回退。

## 分 P 与画质

[分 P 解析](../../src/extractors/bilibili-parts.mjs) 按页面序号和 CID 核对身份，不按作者标签排序。显式指定 4K 请求 qn=120，1080p 请求 qn=80。最低档是可交付视频中像素数最小的规格。选择档位后按编码尺寸验收。

## 已确认决策

- 仅使用显式接口，不采纳页面并发的播放响应。相同 BV 下其他页面的 CID 可能不同。
- 每个输入 URL 只交付一个视频。多个输入分别入队。调用者决定如何组合。
- `data.quality` 表示本次播放接口返回的清晰度；同一清晰度下的多个编码轨道都标记为当前候选，由共享 Selector 按既有规则选择。
- `data.dash.video` 与 `data.dash.audio` 是分离轨道。Extractor 不伪造合并资源；共享后处理器用 `ffmpeg -c copy` 封装为 MP4，并由 `ffprobe` 验证视频轨、音频轨、尺寸、时长和大小。
- 媒体访问材料只存在于内存 Manifest 和 DownloadPlan；来源记录不保存签名 URL、备用地址、Cookie 或完整请求头。
- B 站返回的边缘主地址可能失败而备用地址可用。`BrowserSessionFetcher` 对每个地址独立从字节 0 开始，失败时清理本次 partial，再尝试下一个地址。
- 标准 BV 分享链接中的 `share_source`、`vd_source`、`spm_id_from` 等参数只用于入口识别，不进入规范 URL 或来源记录；多 P 页面只保留决定目标分集的 `p` 参数。

## 实机证据

- 受控输入：`https://www.bilibili.com/video/BV1nLYh6uEH8/`。
- 页面响应：目标 `playurl` 返回当前清晰度 `32`、时长 `1,119,643 ms`，包含多种视频编码和 AAC 音频轨道。
- 完整交付：选中当前 `640×480` AV1 视频轨与 AAC 音频轨，Range 流式下载后无损封装；最终文件 `45,138,649` 字节、时长 `1119.643016` 秒、含音轨，SHA256 为 `0dc3b17c4c175803785b250b39d7fd1af6034cb046c12496045c03d39128a49a`。
- 补充解析矩阵共 5 条，全部成功：带 `share_source`/`vd_source` 的标准分享链接、60 秒高帧率样本、`480×852` 竖屏样本、多 P 的 `p=2`、`m.bilibili.com` 移动端入口。
- 补充完整交付共 4 条，全部通过轨道、尺寸、时长、大小和 SHA256 验证：
  - `BV1tMtB6bE1J` 分享链接：`16,664,463` 字节、`852×480`、AV1 + AAC、`651.274558` 秒；来源记录仅保留无跟踪参数的规范 URL。
  - `BV1Jo4y1i741`：`367,185` 字节、`852×480`、AV1 + AAC、`60.117333` 秒。
  - `BV1br4y1T7Zi`：`1,725,826` 字节、`480×852`、H.264 + AAC、`24.891338` 秒。
  - `BV1XY411o7Cv?p=2`：`9,993,402` 字节、`394×854`、H.264 + AAC、`90.181791` 秒；规范 URL 保留 `p=2`。
- 共享 Context 队列验证：连续处理分享链接、竖屏视频和多 P 第 2 集共 3 个独立任务页面。第一条使用页面响应，后两条使用显式 API 回退；三条均完成 Range 下载、无损封装、`ffprobe` 和 SHA256 验证，结果与隔离 Profile 测试一致。
- 清理：测试产物、临时 Profile 和探针现场均已删除；仓库与发布快照未保存原始响应、签名 URL 或媒体正文。

## 探针契约

开发或修复时，可以在显式临时目录运行 `src/dev/network-probe.mjs`，观察 `playurl`、DASH Range 请求和主备 CDN 行为。只保留脱敏 URL 形态、状态、Range/Content-Range 和媒体检查结论；不得把探针导入生产 Extractor，不得保存 Cookie、签名参数、原始响应或媒体正文。

## 待验证事项

- 默认持久化 Profile 在可见模式与无头模式下的完整等价性，包括登录状态、当前清晰度、传输、任务清理和进程归属。
- 日常 Chrome 的实际登录状态、不同用户权限和浏览器控制器兼容性需要单独验证。
- B 站短链是否应在浏览器导航前解析并纳入同一 Extractor。
