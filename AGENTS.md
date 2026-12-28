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

普通改动先用快照做回归。仅在更新数据时运行 python utd.py build，或使用 python utd.py build --folder DIR 读取四份上游文件（包括 ja.json）。检查新增、删除、缺译、歧义数、许可和人工覆盖是否仍然有效。修改版本号时同步代码和文档。日语快照及 JM 投影的字段、来源、摘要由构建流程维护，修改后同步 manifest。先通过单元测试，再从根目录执行以下 Python 脚本更新分片。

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

## JM 增量数据维护

- jm.json 与基础 JSONL 分开维护。规则投影由 jm.projections 自动计算，不把规则投影冒充采集数据。女性、男性及 other 使用简中；作者优先 EhPanda 日语，缺译仅允许未加注释的原始假名名作为候选；角色及作品用两种中文字典名称。不得将未知作者名人工猜译为日语。采集只允许公开元数据，不保存页面、私人记录和凭据。分类检索词、真实详情、人工别名应写明各自来源。
- 对齐键是命名空间和折叠后的译名；输出按原始拼写区分。不要强制一一映射。独立 JM 词条无 UTD ID 时仍须可查。精确命中不得截断，片段匹配不得入库。
- 改动 jm.json 后运行 python restore.py 和 python -m unittest -v。只更新 JM 时在根目录运行以下代码刷新 dist/manifest.json，无须重打基础分片。

```python
import json, sqlite3, jm, utd
p = utd.OUT / "manifest.json"
m = json.loads(p.read_text("utf8"))
m["jm"] = jm.stats(sqlite3.connect(utd.DB))
m["files"]["utd.sqlite"] = utd.digest(utd.DB.read_bytes())
m["files"]["jm-projected.jsonl"] = utd.digest((utd.OUT / "jm-projected.jsonl").read_bytes())
p.write_text(json.dumps(m, indent=2), "utf8")
```

## v0.2.0 发布

专用发布工作流使用离线 restore.py、完整测试及固定的仓库快照。不自动访问 JM，也不覆盖已有的 v0.2.0 Release。更新后若需再次发布，请使用新版本号。日语来源见 NOTICE-ja.md，派生词库许可证见 LICENSE-data.md。
