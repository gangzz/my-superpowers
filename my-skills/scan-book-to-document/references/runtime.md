# 本地运行环境

本 Skill 是个人原创流程与脚本，不分发 MinerU 程序、官方 Skill 全文、模型或书籍内容。底层依赖独立安装，已有兼容环境优先复用，不复制数 GB 模型。

## 配置

`~/.config/scan-book-to-document/runtime.json`（不提交 Git）：

```json
{
  "mineru": "/absolute/path/to/venv/bin/mineru",
  "MINERU_HOME": "/absolute/path/to/local-mineru-data",
  "HF_HOME": "/absolute/path/to/huggingface-cache",
  "MODELSCOPE_CACHE": "/absolute/path/to/modelscope-cache"
}
```

环境变量 `SCAN_BOOK_CONFIG` 可指定另一个配置文件，`SCAN_BOOK_MINERU` 可覆盖程序路径。已有 `MINERU_HOME` 等环境变量优先于配置。没有配置时只查找 PATH 中的 MinerU，不搜索任意项目。复制 Skill 到新机器后先配置再 check。外盘未挂载或路径失效会明确失败，不回退上传。

保持虚拟环境原路径，直接搬 `.venv` 会破坏脚本 shebang。可以复用项目已有环境，但必须保留其依赖和模型，并在清理项目时明确该关系。未来需要迁移时，在新位置重建隔离环境再更新此本机配置，不把个人路径写进发布脚本。

## 依赖与边界

- 验证基线：MinerU 4.2.2 / Python 3.12，脚本面向 MinerU 4.x 标准本地 JSON（`page_idx/blocks/index/bbox`）。其他主版本需要重新验证，不能静默升级。
- 运行解析和导出脚本使用 `mineru-local.sh python`，即 MinerU 所属虚拟环境的 Python。导出需其中的 `pypdfium2`、Pillow，以及 PATH 中的 Pandoc。
- 新装需独立授权，参考官方安装说明，使用隔离环境；不要覆盖系统 Python。模型下载和首次本地服务启动可能占用较大磁盘/内存，先检查。大型模型和缓存不进入 Skill 目录。
- wrapper 禁用诊断遥测并限制默认 OMP 线程。`check` 仅验证 CLI 版本和 Pandoc，不证明模型已下载或 OCR 引擎已运行。真正 OCR 由样本实测验证。
- 不自动停止已有 MinerU 服务，避免影响别的任务；如需清理文档缓存，先核实无活跃任务并使用受支持的文档删除命令，禁止直接删共享数据库。

## 上游与许可

来源：[MinerU 官方仓库](https://github.com/opendatalab/MinerU)、[官方文档](https://opendatalab.github.io/MinerU/)、[许可证](https://github.com/opendatalab/MinerU/blob/master/LICENSE.md)。本机 4.2.2 的安装包记录为 `LicenseRef-MinerU-Open-Source-License`，不是仅有无附加条款的 Apache 2.0；发布在线服务或商业使用前核查对应版本完整许可证。模型和 Pandoc 同样遵守各自许可。本仓库只发布自己的包装流程，不附带这些上游运行资源。
