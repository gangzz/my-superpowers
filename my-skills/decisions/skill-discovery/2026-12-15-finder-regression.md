# 四个 Finder 的信息采集与回归

旧版使用 `--pick` 挑选少量条目补查。一次实际搜索的 143 条平台记录中，117 条未查详情。新流程在 [discover.py](../../skill-discovery/scripts/discover.py) 对本轮返回并去重的每条记录自动补查，保留各平台原始 ID。完整搜索使用 `--require-all`。漏掉渠道、查询失败、部分结果未补全、详情不完整均返回非零，仍输出 JSON。重查时可按编号只补部分记录。查询完成只代表采集完成，逐项初评和去向由 [SKILL.md](../../skill-discovery/SKILL.md) 要求模型另行记录。

- GitHub 指定公开仓库后遇到空结果或不完整搜索，可按仓库目录找 SKILL.md。仅当路径条件可以由完整目录回答时，目录补查才算完整。无法还原正文检索时保留 partial。仓库 Stars 和平台星标独立。
- skills.sh 搜索和详情读取有备用域名。对临时连接故障和超时，单次只读请求最多尝试三次。再次失败保留原因。两个域名可能重定向到同一服务，不能视为独立保障。
- SkillHub 在命名空间匹配且缺少概览时，单独查正文。分开记录评论为空、采集失败和只读到一部分。
- ClawHub 保留原生条目区分时间范围的安装量。skills.sh 镜像按原始 ID 查详情，使用明确的安装量字段，不把镜像的下载字段作为真实下载量。

## 验证方法

在开发版目录 `my-skills/skill-discovery` 执行。改动后先跑[离线回归](../../skill-discovery/test/test_finders.py)，再跑[联网检查](../../skill-discovery/test/live_finders.py)。联网检查使用已知公开样例和本机已登录的 gh，需安装 skillhub 和 curl，检索和读取不安装候选。分开运行，便于区分程序退化与外部服务变化。

```sh
python3 -B -m unittest discover -s test -v
python3 -B -m unittest discover -s test -p live_finders.py -v
python3 -B scripts/discover.py --require-all --limit 1 'github=repo:Saad-ISAA/saad-claude-skills path:moodboard-research' 'skills.sh=find-references' 'clawhub=find-references' 'skillhub=设计灵感'
```

检查最后一条的 coverage 和各条 detail_status。预期覆盖四渠道，各返回一条有内容的记录，summary.complete 为 true。另有离线用例模拟一个渠道失败，检查其他三个渠道继续采集且整批状态不完整。联网样例若变动，先核实原始页面是否仍公开、查询前十项是否仍含目标和响应结构是否变更，再判断是服务、测试样本或实现故障。不要靠反复重跑掩盖首次失败。
