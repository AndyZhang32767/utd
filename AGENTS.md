# UTD 维护指南

本文件适用于仓库根目录及所有子目录。UTD 将多语言名称解析为一个或多个概念，并按站点返回候选。优先保证原始标签可追溯、歧义可见、离线查询可用。

## 开始工作

需要 Python 3.10+。在根目录执行以下命令。已有未发布构建时先备份 dist，restore.py 会覆盖本地 SQLite 和 JSONL。

```sh
python restore.py
python -m unittest -v
python utd.py convert auto eh 日文
python utd.py convert jm ht "works:one 海賊"
```

Python 入口为 utd.convert(db, source, target, text, limit=12)，db 为只读 sqlite3.Connection。调用示例和 JSON 字段见 README.md。

## 文件与职责

- utd.py 负责来源合并、索引、站点投影和查询。restore.py 使用相同的表结构和规范化函数。改变字段时同时更新两处、测试和 README。
- overrides.json 保存人工修订。只使用已存在的概念键。提交 native 映射时在提交说明中注明核实依据。不得把规则推导的候选标成 reviewed。
- TSCharacters.txt 为 OpenCC 上游字表，保留许可和原始注释。修改上游版本时记录来源。
- snapshot/ 是发布快照，dist/manifest.json 记录版本、输入来源、统计和摘要。不要手改压缩分片。dist/utd.sqlite 和 dist/utd.jsonl 为本地生成物。

## 匹配规则

1. 保留 input 与命名空间。英文键、简繁译名和别名都可检索，界面语言只影响显示。
2. 先匹配原生键，再匹配规范化名称，最后尝试简繁折叠和片段。JM 的 author、works、actors 分别对应 artist、parody、character。不得仅凭名称片段合并人物、作品或作者。
3. NH 扁平化会造成冲突。测试反向查询时要求原概念仍在候选集合内，不要求唯一。HT 的普通 tag 和带性别命名空间的标签需分别处理。
4. status 描述来源识别，kind 描述目标依据。不得把 projected 或 candidate 当成已核实的站点记录。未知标签保留原文。
5. 不将网站请求、凭据、登录或搜索排序代码写入数据库模块。

## 更新词库与发布

普通改动先用快照做回归。仅在更新数据时运行 python utd.py build，或使用 python utd.py build --folder DIR 读取四份上游文件（包括 ja.json）。检查新增、删除、缺译、歧义数、许可和人工覆盖是否仍然有效。修改版本号时同步代码和文档。日语快照及 JM 观测词库的字段、来源、摘要由构建流程维护，修改后同步 manifest。先通过单元测试，再从根目录执行以下 Python 脚本更新分片。

```python
from pathlib import Path
import gzip
data = gzip.compress(Path("dist/utd.jsonl").read_bytes(), compresslevel=9, mtime=0)
folder = Path("snapshot")
folder.mkdir(exist_ok=True)
for old in folder.glob("utd.gz.[0-9][0-9]"):
    old.unlink()
for i, start in enumerate(range(0, len(data), 600000)):
    (folder / f"utd.gz.{i:02d}").write_bytes(data[start:start+600000])
```

重新运行 python restore.py 和 python -m unittest -v，检查 git status。JSONL 摘要必须一致，SQLite 二进制摘要可能随 SQLite 版本变化，另需检查 integrity_check。提交时同时包含快照、清单、修订和相关测试。不得将未经审校的机翻、访问令牌、会话 Cookie 或私人搜索记录写入仓库。

## JM 数据维护（v0.3.0）

- 唯一 JM 原生词来源是 jm-source.json 锁定的 EH/JM Heat Harvester 快照，使用 import_jm.py 校验 SHA-256、行数和字段并重建 snapshot/jm-observed.gz.*。
- 禁止恢复旧 jm.json、jm_projection、规则投影、在线抓站或 candidate fallback。基础翻译和 EhPanda 日语作者名称只作为查找键，不允许生成不存在于来源数据的原生拼写。
- 来源标签无命名空间，作品/人物/属性类型是按 UTD 词库推断的候选；作者只从 authors 提取，保留所有可能映射，不把自动对齐标记为 reviewed。language:chinese 仅绑定 JM 原词 中文，不扩展其他别名。
- 更新后运行 `python restore.py --refresh-manifest`、`python restore.py` 和 `python -m unittest -v`。校验每一条 JM native 均来自 jm_observed，未命中不得生成搜索词。检查版权声明和快照计数。
- 基础数据维持原许可与署名；JM 快照、跨站对齐及合并 SQLite 使用 CC BY-NC-SA 4.0。保留 NOTICE-JM.md、LICENSE-JM.md、jm-source.json、LICENSE-data.md 与 NOTICE-ja.md，禁止把 CC 数据以项目代码许可证重新发布。

## 发布

新发布使用固定快照离线 restore.py，先运行完整测试再打包。历史 v0.2.0 Release 保留为历史记录且不再从主分支重建。发布时必须包含新 JM 数据说明、原始许可与既有上游署名。
