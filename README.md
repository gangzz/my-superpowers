# my-superpowers

一套按需使用的简体中文 Agent Skills。这里既有从 [Superpowers](https://github.com/obra/superpowers) 选用并调整的方法，也有为实际工作开发的工具。可以只安装一项能力，无需启用整套插件。

**[按任务查找 Skill](docs/README.md#技能索引)** · [开发与验证](docs/README.md#开发流程) · [Agent 维护规则](AGENTS.md)

## 为什么按需使用

有些任务值得先梳理需求、设计测试，再动手实现。有些任务只要拿到一个文件就能完成。这里把有用的方法拆成独立 Skill，让人和 Agent 能按任务选择步骤。上游项目独立维护，个人调整和原创代码都放在 [my-skills/](my-skills/)。

## 从一个任务开始

要把一条中文视频转成带时间码的稿子，可以一次说清两个步骤。

> 用 media-download 下载我给的 B 站链接，选 1080p。拿到文件后，用 asr-trans 转写中文，保留句子时间码。

[media-download](my-skills/media-download/SKILL.md) 交付经过校验的媒体文件。[asr-trans](my-skills/asr-trans/SKILL.md) 接收本地文件，输出带时间信息的 JSON。只需要视频时，调用第一项即可。

默认由用户决定调用哪些 Skill。Agent 可以说明具体收益和成本，等用户同意后再调用。已授权的自动调用范围见各自的 `SKILL.md` 和平台配置。

## 确认本机用的是哪一版

在仓库根目录运行以下命令。

```sh
npm run skills:list
```

先看 `INSTALLED` 确认安装平台，再看 `PUBLISHED` 确认本机快照版本。`DRAFT` 显示 `new` 表示只有开发版，`changed` 表示开发内容或快照校验有差异。修改源码后，已安装的版本保持不变，直到再次安装。

例如，要把开发版的 `media-download` 安装到本机 Codex，先预览差异。确认后再执行第二条命令。

```sh
npm run skill:install -- media-download --target=codex --dry-run
npm run skill:install -- media-download --target=codex
```

环境要求、其他平台和换机步骤见[项目开发指南](docs/README.md#开发流程)。安装只更新本机，不会提交或推送 Git。

## 人和 Agent 从哪里读起

- **使用现有功能**　从[技能索引](docs/README.md#技能索引)找到对应的 `SKILL.md`。索引链接指向开发版，执行已安装的 Skill 时以本机安装入口为准。
- **修改或排查功能**　先读 [AGENTS.md](AGENTS.md) 和[项目开发指南](docs/README.md)，再进入对应的架构、测试或决策记录。
