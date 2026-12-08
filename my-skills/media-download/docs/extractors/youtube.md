# YouTube 单作品视频与字幕

支持公开的 `youtube.com/watch?v=<11位ID>`、`youtu.be/<ID>`、`/shorts/<ID>` 与 `/embed/<ID>`，统一为单作品 watch URL。带播放列表参数时只取当前作品。直播、即将直播及身份不一致的结果失败。遇到明确的登录或播放限制按站点状态处理。

## 视频

普通下载用可见 Chrome，由 BrowserHost 管理任务页面和专用 Profile。Extractor 从 watch 页确认视频 ID、可播放状态和时长，再交给 `YouTubePlaybackTransport`。

传输器从同一个页面接收播放器的音视频分段，跳过广告所用的分段。两个轨道都须覆盖从片头到片尾的时间轴。验证后将视频轨原样写入 MP4，音轨封装为 AAC，随后完整解码核验。成功时交付 MP4 和来源记录，失败时清理本任务临时数据。此路径不依赖 yt-dlp，也不启用开发探针。

## 字幕

`--subtitles-only` 保持无浏览器路径，额外使用 `node scripts/setup.mjs --check-youtube` 检查 yt-dlp。yt-dlp 只解析字幕候选，字幕正文由 Node HTTP 下载，保持完整原文与时间轴。默认优先作者字幕，允许原语言自动字幕，过滤平台机器翻译轨道。完整 VTT 附独立来源文件，缺目标字幕返回 `subtitles_unavailable`。

`--subtitles` 请求视频和字幕时，分别走可见播放和字幕路径。任一必需交付失败都清理本任务新建文件。原音校对、ASR 与翻译不在此流程内。

## 验收范围

2026-12-08 使用独立队列实测两条公开外贸视频并得到完整 MP4（6:43、10:39），另核对一条正常纯字幕任务以及短片下载后 Chrome 关闭和 Profile 锁释放。常规 YouTube 视频使用可见模式。无头试验能够起播但中途卡住，现有证据不足以启用 Headless。视频格式、登录限制和页面实现可能随站点及作品变化。
