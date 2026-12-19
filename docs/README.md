# my-superpowers 开发指南

[返回项目首页](../README.md) · [技能索引](#技能索引) · [开发流程](#开发流程) · [维护规则](../AGENTS.md)

这是全仓库共用的开发入口。查某个功能时，先找到所属 Skill。查多个 Skill 共用的安装、验证或换机流程时，直接读[开发流程](#开发流程)。

## 技能索引

名称链接到开发版的运行说明。最后一列优先指向架构或接口文档。只靠指令运行的 Skill 可直接读设计决策，了解为什么要保留这些步骤。历史决策用于追溯，当前行为以代码、`SKILL.md` 和平台配置为准。

[媒体与文档](#媒体与文档) · [查找与表达](#查找与表达) · [飞书应用与消息](#飞书应用与消息) · [软件开发与协作](#软件开发与协作)

### 媒体与文档

| Skill | 适合的任务 | 开发参考 |
| --- | --- | --- |
| [media-download](../my-skills/media-download/SKILL.md) | 按 URL 下载和验证媒体，按需保存字幕或评论 | [架构与职责（HTML）](../my-skills/media-download/docs/architecture.html) · [行为测试](../my-skills/media-download/test/) |
| [asr-trans](../my-skills/asr-trans/SKILL.md) | 把本地中文音视频转为带时间码的 JSON | [输出与纠错契约](../my-skills/asr-trans/references/output-schema.md) · [初始设计](../my-skills/decisions/asr-trans/2026-09-09-initial-design.md) |
| [scan-book-to-document](../my-skills/scan-book-to-document/SKILL.md) | 把扫描书转为 EPUB、Markdown 或 Word | [运行环境](../my-skills/scan-book-to-document/references/runtime.md) · [流程测试](../my-skills/scan-book-to-document/tests/test_workflow.py) |
| [ima-merge](../my-skills/ima-merge/SKILL.md) | 管理 ima 知识库文件和个人笔记 | [运行时设计](../my-skills/decisions/ima-merge/2026-11-18-standalone-runtime.md) · [OpenAPI](../my-skills/ima-merge/references/openapi.md) |

### 查找与表达

| Skill | 适合的任务 | 开发参考 |
| --- | --- | --- |
| [using-superpowers](../my-skills/using-superpowers/SKILL.md) | 判断何时建议或调用 Skill | [调用策略](../my-skills/decisions/using-superpowers/2026-08-16-conservative-global-router.md) · [平台适配](../my-skills/using-superpowers/references/) |
| [skill-discovery](../my-skills/skill-discovery/SKILL.md) | 跨平台查找、比较和评估候选 Skill | [评估方法](../my-skills/skill-discovery/references/evaluate.md) · [测试](../my-skills/skill-discovery/test/) |
| [structured-design](../my-skills/structured-design/SKILL.md) | 用图和短文解释复杂关系与流程 | [表达规范](../my-skills/structured-design/references/presentation-standard.md) · [系统架构示例](../my-skills/structured-design/references/engineering-system-example.md) |
| [infographic-creator](../my-skills/infographic-creator/SKILL.md) | 将内容绘制为信息图、脑图或流程图 | [与结构化表达的分工](../my-skills/decisions/infographic-creator/2026-11-17-antv-weak-dependency.md) |
| [english-in-context](../my-skills/english-in-context/SKILL.md) | 在交流中学习英语，按需提供发音和复习 | [日常使用设计](../my-skills/decisions/english-in-context/2026-12-15-inline-english.md) · [收录入口](../my-skills/english-in-context/references/capture.md) · [昨日收词](../my-skills/english-in-context/references/daily.md) |

### 飞书应用与消息

| Skill | 适合的任务 | 开发参考 |
| --- | --- | --- |
| [feishu-app-scaffold](../my-skills/feishu-app-scaffold/SKILL.md) | 创建、部署或更新飞书应用 | [项目布局](../my-skills/decisions/feishu-app-scaffold/2026-12-16-project-layout.md) · [发布检查](../my-skills/feishu-app-scaffold/references/checks.md) |
| [feishu-chat-id](../my-skills/feishu-chat-id/SKILL.md) | 通过机器人长连接获取目标群 chat_id | [功能范围](../my-skills/decisions/feishu-chat-id/2026-08-24-initial-scope.md) · [实现](../my-skills/feishu-chat-id/scripts/get-chat-id.mjs) |
| [lark-card-builder](../my-skills/lark-card-builder/SKILL.md) | 构建、校验和拆分飞书卡片 | [编译器边界](../my-skills/decisions/lark-card-builder/2026-09-20-v0.2-compiler-boundary.md) · [接口](../my-skills/lark-card-builder/references/api.md) |

### 软件开发与协作

| Skill | 适合的任务 | 开发参考 |
| --- | --- | --- |
| [brainstorming](../my-skills/brainstorming/SKILL.md) | 把想法整理成可确认的设计 | [个人工作流](../my-skills/decisions/brainstorming/2026-08-12-personal-workflow.md) |
| [dispatching-parallel-agents](../my-skills/dispatching-parallel-agents/SKILL.md) | 拆分独立任务并核对并行结果 | [适用边界](../my-skills/decisions/dispatching-parallel-agents/2026-08-18-conservative-translation.md) |
| [test-driven-development](../my-skills/test-driven-development/SKILL.md) | 通过先写失败测试推动代码修改 | [测试写法](../my-skills/test-driven-development/writing-good-tests.md) · [与测试地图的衔接](../my-skills/decisions/test-driven-development/2026-08-19-test-map-link.md) |
| [test-map](../my-skills/test-map/SKILL.md) | 梳理测试覆盖范围并跟踪变化 | [初始设计](../my-skills/decisions/test-map/2026-08-19-initial-design.md) · [增量更新](../my-skills/decisions/test-map/2026-08-19-auto-incremental.md) |
| [receiving-code-review](../my-skills/receiving-code-review/SKILL.md) | 核实评审意见后决定如何处理 | [使用决策](../my-skills/decisions/receiving-code-review/2026-08-19-conservative-translation.md) |
| [finishing-a-development-branch](../my-skills/finishing-a-development-branch/SKILL.md) | 验证结果并选择开发分支的收尾方式 | [使用决策](../my-skills/decisions/finishing-a-development-branch/2026-08-19-conservative-translation.md) |

## 开发流程

### 1. 定位修改位置

在仓库根目录执行 `npm run skills:list`，对照开发目录、本机快照和平台入口。若某项显示 `source-missing`，先核对源码是否已删除或改名。若安装入口显示 `conflict` 或 `broken`，先核实链接实际指向，避免覆盖用户已有文件。

| 要解决的问题 | 从哪里开始 |
| --- | --- |
| 调用条件、输入、交付方式 | `my-skills/<name>/SKILL.md` 和该目录下的 `agents/openai.yaml`（如有） |
| 算法、脚本、依赖、测试 | 对应 Skill 目录内的源码、锁文件和测试 |
| 为什么这样做 | [决策记录](../my-skills/decisions/) 下对应 Skill 的目录 |
| 验证、快照、安装入口 | [命令定义](../package.json) 和 [安装脚本](../scripts/skills.mjs) |
| 本机运行版本 | `published-skills/<name>/.release` 和安装入口实际指向的目录 |

对于上游改造的 Skill，先看 `.source` 的来源和提交记录。有独立的 `upstream/superpowers/` 检出时，可用 `npm run upstream:update` 快进更新，再比较目标 Skill。个人改动始终写在 `my-skills/`。原创 Skill 直接从本仓库源码开始。

### 2. 沿一次真实请求定位职责

以 [media-download 的架构](../my-skills/media-download/docs/architecture.html) 为例。如果一个视频画质选错，先核对[站点提取器](../my-skills/media-download/src/extractors/)报告的候选，再检查[选择策略](../my-skills/media-download/src/core/selector.mjs)。若选中了正确资源但文件不完整，检查[资源获取](../my-skills/media-download/src/fetchers/)和[交付校验](../my-skills/media-download/src/runtime/media-delivery.mjs)。评论来自页面，需检查[评论采集逻辑](../my-skills/media-download/src/extractors/douyin-comments.mjs)。

改动涉及运行方式时，同步修订对应的 `SKILL.md`。设计理由写入 `my-skills/decisions/<name>/YYYY-MM-DD-<topic>.md`。依照[仓库规则](../AGENTS.md)核对 `.source` 的来源、摘要和安装目标。新增、移除或改名时，更新本页索引，保留一份对应的详细说明。

### 3. 验证开发版

仓库脚本需要 Node.js 18 或以上版本及 npm。结构检查通过 `uv` 运行带 PyYAML 的 `~/.codex/skills/.system/skill-creator/scripts/quick_validate.py`。各 Skill 另有自己的运行依赖。

以媒体下载为例，先按[运行说明](../my-skills/media-download/SKILL.md)准备 Node.js 22 或以上版本、npm 依赖、FFmpeg 和 ffprobe。从仓库根目录运行以下检查。

```sh
npm --prefix my-skills/media-download test
npm run skill:install -- media-download --target=codex --dry-run
```

第一条运行行为测试。第二条验证 Skill 结构并显示相对本机快照的差异。预览不会安装依赖、生成快照或切换入口。涉及登录身份、真实站点或外部服务的改动，单独说明哪些经过实机验证，哪些只用测试数据验证。

### 4. 安装并核对实际入口

用户确认安装后执行[首页的安装命令](../README.md#确认本机用的是哪一版)。省略 `--target` 时沿用 Skill 配置的目标，也可显式指定 `codex` 或 `claude-code`。一次可以传入多个已确认的 Skill 名称。

安装脚本把源码复制到本机快照，写入 `.release`，按 npm 或 pnpm 锁文件准备生产依赖，再核对或创建用户级链接。Codex 使用 `~/.agents/skills/<name>`，Claude Code 使用 `~/.claude/skills/<name>`。安装后从实际入口检查。以下命令适用于 Codex。

```sh
npm run skills:list
cd ~/.agents/skills/media-download
node scripts/setup.mjs --check
node --test test/*.test.mjs
```

`media-download` 各站点共用上面的环境检查。[X 视频](../my-skills/media-download/docs/extractors/x.md)和 [YouTube 字幕](../my-skills/media-download/docs/extractors/youtube.md)都通过 Skill 专用浏览器发现资源。检查通过后，还需用目标站点样本验证文件和来源记录。

交付时说明安装目标、版本、已验证的行为和仍未验证的范围。

### 5. 换机或比较两台机器

通过 Git 同步源码与锁文件，在新机器上按所需目标重新安装。快照和 `node_modules/` 留在本机。两台机器可比较 `.release` 的 `content_sha256` 确认运行文件是否一致。这个值不包含本机依赖、浏览器配置或登录状态，相关能力仍需在目标机器验证。
