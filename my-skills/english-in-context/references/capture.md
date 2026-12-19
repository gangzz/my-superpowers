# 收到拾词

明确要求收录时，只交当前选中的一个表达。普通问词不调用上传。正文只含英文词、短语或句子、简明中文义，可选美式音标及新写的脱敏例句。不要上传原始会话、人名、项目、公司、文件、链接或凭据。

从 Skill 根目录执行，将如下 JSON 格式通过标准输入交给 `python3 -B scripts/capture.py --send`。省略 `--send` 只试写并回滚。不要用未转义的会话内容拼接 shell 命令。

```json
{"content":"review","type":"word","meaning":"复习","phonetic":"/rɪˈvjuː/","example":"We review our notes before class.","target":"review","translation":"上课前我们复习笔记。"}
```

`type` 用 `word`、`phrase` 或 `sentence`；没有安全合适的例句时，直接省略例句、词形及翻译。给了例句，`target` 用实际句中词形。上传前试写回滚，成功后才正式提交；收到「拾词已收录」才向用户确认。超时或未确认就报实情，允许用相同内容重试，不换目标、不落到本地词本。

## 本机配置

用已绑定的拾词上传脚本（支持 `--json --check` 和 `--json --send`）。本机确认正确路径后，把其绝对路径写入仅本人可读的 `~/.config/english-in-context/bridge.path`，一行路径，不放凭据；既有定时也可继续传已配置的 `--bridge`。当前电脑或 Agent 没有可用桥接、绑定或运行权限时，不切换身份、不复制密钥、不增加权限。安装 Skill 不等于绑定服务器。
