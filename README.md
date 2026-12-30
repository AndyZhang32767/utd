# Universal Tag Database (UTD)

UTD 为多站点漫画客户端提供离线标签翻译与查询。输入英文原始键、简体中文、繁體中文、已收录的日语作者名或别名，UTD 会找出对应概念，再给出目标站点的标签候选。它可以独立运行，也能由 EH Web 的 Provider 调用。词库仅包含标签元数据，可能含成人向词汇。

**v0.3.0** 合并了 EhTagTranslation 和 EhPanda 的 45,284 个概念。NH、HT 各生成 45,273 条规则映射。NH 有 489 组同名冲突。1,240 个简中名称与原始键相同，可能是保留原名的专名。JM 使用 EH/JM Heat Harvester 的实际元数据快照，不声称全站覆盖。NH、HT 仍为规则映射。

| 来源 | 识别与输出 |
| --- | --- |
| EH / EX | 共用带命名空间的原始键 |
| NH | 通用属性合并为 tag，反查可能有多个候选 |
| HT | 保留 female 和 male，兼容 series 输入 |
| JM | 识别作者、作品、角色和普通标签，仅返回上游数据中实际出现的原生拼写及其关联概念 |

## 快速开始

需要 Python 3.10 或更高版本，仅使用标准库。首次克隆后先运行 restore.py。它从仓库内的压缩分片离线恢复数据库，并校验 JSONL 摘要。Windows 可将 python 换成 py -3。

```sh
git clone https://github.com/AndyZhang32767/utd.git
cd utd
python restore.py
python utd.py convert auto eh 日文
```

对应输出如下。

```json
{
  "input": "日文",
  "jmEntries": [],
  "jmCount": 0,
  "status": "exact",
  "match": "exact",
  "count": 1,
  "results": [{
    "id": "language:japanese",
    "labels": {"en":"japanese","zh-CN":"日语","zh-TW":"日語"},
    "targets": [{"namespace":"language","name":"japanese","kind":"source","lossy":false}]
  }]
}
```

## Python 调用

在仓库根目录运行，或把仓库根目录加入 Python 模块搜索路径。

```python
import sqlite3
import utd

db = sqlite3.connect(utd.DB.as_uri() + "?mode=ro", uri=True)
try:
    hit = utd.convert(db, "jm", "ht", "works:海賊王")
    for item in hit["results"]:
        print(hit["status"], item["id"], item["targets"])
finally:
    db.close()
```

## Rust / SQLite 接入

可直接读取 dist/utd.sqlite。下面是使用参数绑定的精确匹配示例。将 ?1 绑定到规范化后的输入，?2 绑定到 nh 或 ht。EX 使用 eh。完整的简繁回退、歧义和 JM 候选逻辑见 utd.convert。

```sql
SELECT DISTINCT c.id, c.cn, c.tw, n.ns, n.name, n.kind
FROM alias AS a
JOIN concept AS c ON c.id = a.id
LEFT JOIN native AS n ON n.id = c.id AND n.site = ?2
WHERE a.term = ?1;
```

客户端应保存原始标签和概念 ID。只在用户确认后使用近似或有歧义的结果。插件负责将目标名称转换为站点查询语法。UTD 无需 API Key，不提供 HTTP 服务。

## 命令行参数

`python utd.py convert <source> <target> "<tag>"` 每次处理一个标签。source 支持 auto、eh、ex、nh、ht、jm，target 支持上述具体站点。带空格的名称请加引号。


    python utd.py convert eh nh 'language:japanese$'
    python utd.py convert nh ht 'parody:one piece'
    python utd.py convert ht eh 'series:one piece'
    python utd.py convert jm nh 'actors:愛丽絲'
    python utd.py convert jm ht 'works:one 海賊'
    python utd.py convert jm eh 'author:2L可乐'
    python -m unittest -v

Python 可复用 sqlite3.connect 后调用 utd.convert(db, source, target, text, limit=12)。
JSON 输出 input 保留原文，count 为全部命中数，results 默认最多 12 项，指定 JM 为来源或目标时完整匹配不截断。结果中的 id 为 EH namespace:name，随上游重命名可能变化。
en 为上游原始键，可能是罗马字或原名。cn、tw 为简繁显示名，可能与原文相同。切换 UI 语言不影响匹配。

## 解释返回值

- status 表示来源识别状态。exact 表示唯一原文或别名匹配，variant 为按字简繁折叠，partial 为片段匹配，ambiguous 为多候选，unknown 保留原输入，unsupported 为目标没有映射。match 记录消歧前的匹配方式。禁止将多候选首项当成唯一结果。
- targets 使用 dev-v2 插件的逻辑命名空间和原始名称。source 表示 EH 原始键，EX 复用 EH。projected 是依据插件规则生成的 NH/HT 映射，尚未核实目标站实际收录或 ID。reviewed 为人工维护的原生映射。JM 不再生成 candidate 或 projected 目标。lossy 为真时反向可能无法恢复原命名空间。
- NH 合并属性至 tag，HT 保留 female、male，其余属性映射到 tag，series 输入兼容 parody。reclass 仅在 EH 使用。不能从无类型标签推断唯一属性。标签存在性、站点搜索语法由插件确认。
- JM 输入支持 author、works、actors、tags。原文精确匹配优先，再尝试简繁字符归一和片段交集。仅将片段用于提示，用户确认后再搜索。缺译时可使用原始键。OpenCC 单字折叠不处理所有地域用词和日文异体。同名角色需要作品上下文或人工审核。JM 快照不是全站完整词表。
- SQLite 表 concept(id,ns,en,cn,tw)、alias(term,folded,id,source,original)、native(site,ns,name,id,kind)。通过 id 连接。JSONL 每行包含 id、labels、terms 和 native，terms 每项为来源和名称，native 每项为站点、命名空间、名称及映射种类。不要按标签文本单列去重。

## 更新和审校

    python utd.py build
    python utd.py build --folder /path/to/snapshots

以上分别用于在线更新或离线重建。离线目录包含 manifest 所列四个原文件（含 ja.json）。按 namespace 和原始键取并集，简中优先 EhTagTranslation，繁中用 EhPanda。异名保留为反查记录。overrides.json 用于人工修订，键为 UTD id，支持 zh-CN、zh-TW、aliases 字符串数组和 native 三元组数组，如 [["ht","parody","已核实的作品名"]]。同站人工记录覆盖推导值；JM 只允许由实际数据快照对齐，不使用 overrides 生成原生名称。首次补齐两条繁中仅为字形转换。上游变化后请检查修订项及数量。手动运行 UTD build Actions 会联网重建并上传构建产物，不自动提交。发布从已提交的离线快照构建，避免随上游变化。

## 数据署名

感谢 EhTagTranslation 全体编辑者 https://github.com/EhTagTranslation/Database 和 EhPanda-Team https://github.com/EhPanda-Team/ehpanda-tag-database 。本版抽取名称、清理格式、合并简繁、增加反向索引及规则映射。原 EH/NH/HT 基础快照仍按 CC BY-NC-SA 3.0 CN 发布，见 LICENSE-data.md。JM 快照、跨站对齐数据和合并 SQLite 按 CC BY-NC-SA 4.0 发布，保留全部原始署名与许可证。
日语作者快照来源及许可见 [NOTICE-ja.md](NOTICE-ja.md)。
TSCharacters.txt 来自 https://github.com/BYVoid/OpenCC/blob/master/data/dictionary/TSCharacters.txt ，Apache-2.0 见 LICENSE-opencc。代码的开源许可待仓库所有者指定。

## JM 实际词库（v0.3.0）

已移除旧版 jm.json、规则投影、虚构 fallback 搜索词和本项目的在线采集流程。JM 目标必须存在于固定数据源。首次升级重新执行 `python restore.py`，原 EH/NH/HT 的基础概念 ID 保持不变。

### 来源与许可

**SHUIZHILANLL. (2026). EH/JM Heat Harvester — E-Hentai & JMComic metadata and popularity dataset [Data set]. GitHub.**

- [来源仓库](https://github.com/SHUIZHILANLL/eh-jm-heat-harvester)
- [固定版本 data-2026-12-14](https://github.com/SHUIZHILANLL/eh-jm-heat-harvester/releases/tag/data-2026-12-14)
- [原数据许可](https://github.com/SHUIZHILANLL/eh-jm-heat-harvester/blob/main/DATA_LICENSE.md)：CC BY-NC-SA 4.0（署名、非商业、相同方式共享）
- 本地 [NOTICE-JM.md](NOTICE-JM.md)、[LICENSE-JM.md](LICENSE-JM.md)、[jm-source.json](jm-source.json) 保留署名、许可证、修改说明、原资源 URL 和 SHA-256。

两个已校验的原始 CSV 提供 69,641 个标签统计行和 292,458 个作品记录。过滤 4 个空白标签后，共 69,637 个有效标签；从作者字段按上游文档的逗号分隔规则提取 18,203 个不同作者名称。未导入标题、作品 ID、URL、图片或其他个人数据。此快照不是全站目录，不能保证当前仍有对应作品。

### 对齐与查询

- 保留源名称的原始拼写，简繁、大小写、标点只用于比较。标题末尾感叹号或问号差异仅用于作品概念匹配，不修改真实搜索名称。
- 原始 CSV 标签没有角色/作品/普通标签的分类型字段。命名空间按既有 UTD 概念进行推断，多个概念全部保留。未对齐的标签仍可按 JM 普通标签查询。
- 作者仅使用原始作者字段；EhPanda 的日语快照只辅助比对，不生成新的 JM 作者名称。
- `kind=translation` 代表实际出现过的源词与 UTD 概念的自动对齐，不代表人工核验语义；`observed` 是已存在于快照、尚无 UTD ID 的 JM 原词。未命中时不返回虚构搜索词。
- `jmEntries` / `jmCount` 保留独立拼写、译名、来源、关联 ID、kind 和来源快照中的 albums 计数。精确匹配不截断，多义结果需保留所有候选。EH 的单一概念可对应多个实际出现的 JM 原词。特例：language:chinese（汉语）仅绑定原生标签 中文；其余拼写不绑定到该概念。别名规则只用于对齐，不会产生快照中不存在的名称。

示例：

```sh
python utd.py convert auto jm '龙王的工作！'
```

该概念的 `targets` 包含精确关联「龙王的工作」「龍王的工作」。

### 普通标签、原作与角色的语义关联

全量匹配把 JM 快照中每个原始标签同时与 UTD 的普通标签、原作和角色比对。普通标签包括 `female`、`male`、`mixed`、`other`、`cosplayer`、`location` 和 `language`，在 JM 侧统一为 `tag`。原作为 `parody`，角色为 `character`。现有作者关联照常恢复。

比对使用词库已有的简中、繁中、日文别名及含罗马字的原始键和别名，也比较简繁折叠形式。同一 JM 拼写与同一 UTD 概念比较多个形式时，保留最高余弦分数。普通标签达到 0.954、原作达到 0.948280、角色达到 0.969 的匹配写入 `native`，新增关联标记为 `semantic`。已有精确关联全部保留。不同 UTD 概念 ID 可以共享同一个 JM 拼写。语言特例继续限制 `language:chinese` 只绑定原词「中文」。

- `snapshot/jm-semantic.json` 包含达到阈值的语义关联、达到门槛的现有精确关联、模型和统计。
- `snapshot/jm-semantic-review.jsonl` 包含达到门槛但受拼写特例限制的候选。每行记录 JM 原始拼写、UTD 概念 ID 和命名空间、相似度、比对形式、别名证据及待审原因。
- 同一个概念的多个 JM 原始拼写在 `native` 表中各占一行，共享概念 ID。查询在同一个 `targets` 数组中返回这些拼写。

统计按命名空间分别使用全部 JM 原始标签作分母。待审数按原始拼写去重，另记候选行数。已有精确关联的拼写仍可能对应其他待审候选。未匹配指该命名空间没有精确关联或正式语义关联。独立数据库 `JM_ignore.sqlite` 只收录在普通标签、原作和角色三个命名空间均没有正式关联的 JM 原词。原作和角色覆盖率分别以该命名空间的全部 UTD 概念为分母，以至少具有一条正式 JM 关联的概念为分子。

重新生成 Gemini 结果需 NumPy 和已配置的 `GEMINI_API_KEY`。配置在环境密钥中完成。小样本命令可独立验证 API。全量命令会向 Gemini 发送用于比对的标签文本，并在本地缓存已收到的向量以便续跑。

```sh
python restore.py
python jm_semantic.py --google-smoke
python jm_semantic.py --google
python restore.py --refresh-manifest
python export_native.py
python -m unittest -v
```

恢复和查询已提交的快照只需 Python 标准库。也可用本地模型生成候选。安装 NumPy、ONNX Runtime 和 `tokenizers==0.22.2`，从[固定模型版本](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/tree/e8f8c211226b894fcb81acc59f3b34ba3efd5f42)下载 `tokenizer.json` 和 `onnx/model_quint8_avx2.onnx`，将后者保存为 `model.onnx`，然后运行 `python jm_semantic.py /path/to/model-directory`。

### 数据文件

- `snapshot/jm-observed.gz.*`：独立的 JM 原始标签及作者名称与作品统计快照，以 CC BY-NC-SA 4.0 发布。
- `dist/jm-observed.jsonl`：JM 原词、推断命名空间、来源、所有关联 UTD ID、译名及 albums。替代旧版 jm.json 和 jm-projected.jsonl，供 JSON 客户端与基础 utd.jsonl 一同读取。
- `dist/native.sqlite`：可独立使用的 SQLite 数据库，包含完整的 `native(site,ns,name,id,kind)` 表和正反查索引。
- `dist/JM_ignore.sqlite`：未匹配的 JM 原始标签，记录在 `JM_ignore(ns,name,albums)` 表中，保留原始拼写和作品计数。由 `python export_native.py` 与 `native.sqlite` 一同导出，按 CC BY-NC-SA 4.0 发布。
- `dist/utd.sqlite`：合并数据库，保留旧查询入口及 concept/alias/native/jm_term 表。新增 `jm_observed(ns,name,albums)`，保存来源原始类型与拼写。
- `dist/manifest.json`：版本、来源、完整性摘要及统计。

### 更新

下载 jm-source.json 中固定 URL 对应的两个 gzip CSV 到同一目录，并执行：

```sh
python import_jm.py /path/to/downloads
python restore.py --refresh-manifest
python restore.py
python -m unittest -v
```

导入前验证原始 SHA-256、行数及字段，源更新时先审查许可和数据版本。复用现有基础快照，不要修改旧版 Release，不允许以未经验证的标签补齐覆盖率。
