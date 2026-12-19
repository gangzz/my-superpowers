# X 单视频推文

接受 x.com、www.x.com、twitter.com、www.twitter.com、mobile.twitter.com 的单推文 status URL 和 i/web/status URL。规范化时移除查询参数和 `/video/1` 后缀。

## 提取和交付

[X Extractor](../../src/extractors/x.mjs) 在 Skill 专用可见浏览器中打开推文。只读取 X 页面发出的 `TweetResultByRestId` 或 `TweetDetail` 响应。目标推文 ID 和最终页面 ID 都要与输入一致，忽略引用推文与回复的媒体。

单视频的 `video_info.variants` 中只接受 `video.twimg.com` 上带有尺寸的 HTTPS MP4。Selector 默认选择最低画质，也可指定画质。共享 HttpFetcher 负责传输，来源记录保留推文 ID、作者、正文和验证结果，不含临时 CDN 地址或请求头。

无法取得目标推文时返回 `x_extraction_failed`。当前仅支持公开单视频。图文、多媒体、直播和仅有 HLS 的资源不在支持范围内。评论请求返回 `unsupported_site`。

## 验证

公开[样本推文](https://x.com/czzzzzzj_/status/2122267555133821359)在独立浏览器中返回 270p、360p、720p 和 1080p。默认请求经队列交付 454×270 的 H.264/AAC 视频，521.6 秒、7,529,285 字节，FFmpeg 全片解码通过。指定 1080p 的选择逻辑有自动化测试，本次未重新下载高画质文件。
