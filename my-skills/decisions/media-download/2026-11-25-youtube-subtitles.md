# YouTube 字幕作为媒体资源

## 已确认需求

用户要求 media-download 的资源契约增加字幕。作品和视频选择保留，最终下载计划可以省略视频，只生成完整本地字幕文件。此次不改 youtubeRSS 日报、不安装发布快照、不执行翻译。

## 决策

- 在 Asset 契约加入 subtitle，要求 language、format、automatic、isOriginal；Content 仍是 video。
- 字幕偏好属于 SelectionPolicy，并由 SQLite 随 Job 保存。Selector 选择视频与字幕；omitVideo 由 DownloadPlan 过滤音视频传输和封装。被省略的视频不要求可用音轨。
- YouTube 是独立 no-browser Extractor，以 yt-dlp 解析单作品元数据；它不负责传输。共享 Node HTTP 传输、字幕验证器与交付器生成完整 VTT及来源记录，不先下载视频再删除。
- 默认作者字幕优先，允许原语言自动字幕；过滤机器翻译轨道，缺字幕明确失败。不转写、不翻译。来源文件落盘不改变内容权利状态。
- 保留现有媒体下载默认行为、MP4 来源记录 v2、浏览器归属与状态目录。字幕采用独立来源记录 v3。

## 实现入口

开发源 `my-skills/media-download/`：契约及选择在 `src/core/`；YouTube 在 `src/extractors/youtube.mjs`；字幕交付在 `src/runtime/subtitle-delivery.mjs`；任务编排在 `download-executor.mjs`；CLI 为 `scripts/submit.mjs`。运行步骤与边界只维护于 SKILL.md 和 docs/extractors/youtube.md。

## 验证

- 原67项测试通过，新增12项字幕行为测试，总计79项通过。
- setup --check-youtube 检查本机现有依赖通过，没有安装新依赖。
- 2026-11-25 独立临时队列实测 https://www.youtube.com/watch?v=yqq_U2fxd2U ，只下英文字幕成功：20228字节、154段，作者字幕，输出仅 VTT及来源记录；没有音视频文件。SHA256 c1275e7a5f2ccb90d4316915a04605c2cbf17dc24048dc9d1ae637a6a04ad614 。
- 视频加字幕仅模拟测试通过；YouTube真实音视频、需登录作品、自动字幕真实下载及跨站字幕未完成实机验收，不扩大结论。

## 晋级边界

本次更新开发源。发布快照与平台安装入口保持原版本，按仓库 AGENTS.md 等用户明确确认安装后再晋级；未执行 Git commit、tag 或 push。
