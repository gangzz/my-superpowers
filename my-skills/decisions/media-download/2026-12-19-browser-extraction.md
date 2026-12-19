# 由浏览器发现 X 视频和 YouTube 字幕

移除运行时对外部命令 `yt-dlp` 的依赖及两个专项依赖检查。X 提取器只读取目标推文的浏览器响应，交由共享 HTTP Fetcher 获取公开 MP4。YouTube 提取器复用播放页元数据，报告可用字幕轨道。画质、语言和作者字幕优先级仍由 Selector 决定。

YouTube 字幕地址单独请求可能返回空正文。复用 `browser-playback`，让播放器加载所选字幕，按作品和轨道匹配响应并转换为 VTT。纯字幕任务也需要可见浏览器，页面可能发生音视频缓冲。通用执行器与会话选择器不增加站点判断。实测范围见 [X](../../media-download/docs/extractors/x.md) 和 [YouTube](../../media-download/docs/extractors/youtube.md)。
