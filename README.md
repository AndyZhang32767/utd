# Universal Tag Database (UTD)

UTD 为多站点漫画客户端提供离线标签翻译与查询。输入英文原始键、简体中文、繁體中文、已收录的日语作者名或别名，UTD 会找出对应概念，再给出目标站点的标签候选。它可以独立运行，也能由 EH Web 的 Provider 调用。词库仅包含标签元数据，可能含成人向词汇。

**v0.2.0** 合并了 EhTagTranslation 和 EhPanda 的 45,284 个概念。NH、HT 各生成 45,273 条规则映射。NH 有 489 组同名冲突。1,240 个简中名称与原始键相同，可能是保留原名的专名。此版本未核对 NH、HT、JM 全站目录。

| 来源 | 识别与输出 |
| --- | --- |
| EH / EX | 共用带命名空间的原始键 |
| NH | 通用属性合并为 tag，反查可能有多个候选 |
| HT | 保留 female 和 male，兼容 series 输入 |
| JM | 识别作者、作品、角色和普通标签，返回已绑定的多语言标签和实际采集记录 |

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
- targets 使用 dev-v2 插件的逻辑命名空间和原始名称。source 表示 EH 原始键，EX 复用 EH。projected 是依据插件规则或词库译名生成的 NH/HT/JM 映射，尚未核实目标站实际收录或 ID。reviewed 为人工维护的原生映射。candidate 为 JM 检索建议。lossy 为真时反向可能无法恢复原命名空间。
- NH 合并属性至 tag，HT 保留 female、male，其余属性映射到 tag，series 输入兼容 parody。reclass 仅在 EH 使用。不能从无类型标签推断唯一属性。标签存在性、站点搜索语法由插件确认。
- JM 输入支持 author、works、actors、tags。原文精确匹配优先，再尝试简繁字符归一和片段交集。仅将片段用于提示，用户确认后再搜索。缺译时可使用原始键。OpenCC 单字折叠不处理所有地域用词和日文异体。同名角色需要作品上下文或人工审核。当前无独立 JM 全站词表。
- SQLite 表 concept(id,ns,en,cn,tw)、alias(term,folded,id,source,original)、native(site,ns,name,id,kind)。通过 id 连接。JSONL 每行包含 id、labels、terms 和 native，terms 每项为来源和名称，native 每项为站点、命名空间、名称及映射种类。不要按标签文本单列去重。

## 更新和审校

    python utd.py build
    python utd.py build --folder /path/to/snapshots

以上分别用于在线更新或离线重建。离线目录包含 manifest 所列四个原文件（含 ja.json）。按 namespace 和原始键取并集，简中优先 EhTagTranslation，繁中用 EhPanda。异名保留为反查记录。overrides.json 用于人工修订，键为 UTD id，支持 zh-CN、zh-TW、aliases 字符串数组和 native 三元组数组，如 [["jm","parody","已核实的作品名"]]。同站人工记录覆盖推导值。首次补齐两条繁中仅为字形转换。上游变化后请检查修订项及数量。手动运行 UTD build Actions 会联网重建并上传构建产物，不自动提交。v0.2.0 发布由专用工作流从已提交的离线快照构建，避免发布数据随上游变化。

## 数据署名

感谢 EhTagTranslation 全体编辑者 https://github.com/EhTagTranslation/Database 和 EhPanda-Team https://github.com/EhPanda-Team/ehpanda-tag-database 。本版抽取名称、清理格式、合并简繁、增加反向索引及规则映射。派生词库按 CC BY-NC-SA 3.0 CN 发布，见 LICENSE-data.md。发布时保留署名和许可证。
日语作者快照来源及许可见 [NOTICE-ja.md](NOTICE-ja.md)。
TSCharacters.txt 来自 https://github.com/BYVoid/OpenCC/blob/master/data/dictionary/TSCharacters.txt ，Apache-2.0 见 LICENSE-opencc。代码的开源许可待仓库所有者指定。

## JM 多对多词库

v0.2.0 的 jm.json 是独立增量表。首次安装或从 0.1 升级均执行 `python restore.py`。SQLite 会合并 JM 数据；utd.jsonl 保持基础快照，直接用 JSON 的客户端要同时读取 jm.json 和 dist/jm-projected.jsonl。

```sh
python utd.py convert jm eh "tags:眼鏡"
python utd.py convert eh jm "other:full color"
python utd.py convert jm jm "剧情向"
```

使用 jmCount 和 jmEntries 读取完整的原词清单。每个 (namespace, name) 单独返回，保留 translations、sources、kinds 和所有关联 ids。同一原词的多条译名可以指向不同概念，同一译名也可匹配多个 JM 原词。查询以命名空间隔离，简繁折叠只用于比较。精确关联不设数量上限。results 和 count 仍按 UTD 概念统计。jm_only 表示已有 JM 原词但尚无对应 UTD 概念。translation 表示由译名推导的关联，candidate 仅为缺失映射时的搜索建议。片段提示不写入 jmEntries。

### 数据范围及来源

首批独立记录包含 83 个标签拼写和 4 个作者名，原有记录继续保留。本版新增 41,931 条带语言、来源的规则投影；合并后共 37,062 个不同 JM 命名空间/原词组合，其中 37,018 个已关联至少一个概念，形成 37,734 条去重关联。分类表包含客户端本地化和搜索词，不保证每个拼写均在 JM 站内存在。直接访问 JM 首页返回 HTTP 403，本次发布不依赖在线抓取。

### 绑定规则（v0.2.0）

| UTD 命名空间 | JM 命名空间 | 绑定语言 | 覆盖概念数 |
| --- | --- | --- | ---: |
| female | tag | 简体中文 | 613 / 613 |
| male | tag | 简体中文 | 575 / 575 |
| other（others） | tag | 简体中文 | 62 / 62 |
| artist | artist（author） | 日语 | 13,879 / 15,920 |
| character | character（actors） | 简体、繁體中文 | 10,366 / 10,366 |
| parody | parody（works） | 简体、繁體中文 | 3,035 / 3,035 |

角色及作品分别使用词库已有的 zh-CN、zh-TW 名称，而非现场机器翻译。如果两者完全一致，只有一个 JM 目标，仍保留两种语言的来源记录。若同一译名有多个已收录 JM 原词，则分别返回，不合并原词。已收录的 JM 独立记录和人工映射仍可查。

作者按原始键优先使用 EhPanda 的 ja.json（10,984 个）；缺少日语条目时，使用 EhTagTranslation 中包含日语假名且无括号或分隔符的原始名称（2,895 个，规则候选，不表示人工确认）。剩余 2,041 个作者暂无可靠日语名，不将中文译名或罗马字伪装成日语译名；可返回原始键作为 candidate。实际 JM 站点是否使用该拼写仍需核验。

- snapshot/ja-artists.json：EhPanda 日语作者名称快照，只保留非空原名。
- SQLite 的 jm_projection(id,ns,name,language,source) 与 dist/jm-projected.jsonl：每条规则投影及其原始概念、语言、证据来源。
- native 中 kind=projected 表示规则绑定；translation 表示从独立 JM 词条的译名对齐。同一站点、命名空间、原词、概念只返回一次，已有独立记录优先。

### 发布文件

v0.2.0 专用发布工作流通过全部测试后在 GitHub Releases 上传 utd.sqlite、utd.jsonl.gz、jm-projected.jsonl.gz、jm.json、manifest.json、日语作者快照、许可证和含以上文件的 ZIP。离线恢复与 Release 的投影摘要一致；SQLite 的二进制摘要随 SQLite 版本变化，发布时按实际文件重新计算。客户端建议直接使用 utd.sqlite，无需在本机联网或重构词库。

- [Venera](https://github.com/venera-app/venera-configs/blob/main/jm.js) 和 [venera-jm](https://github.com/BB-CHICKEN/venera-jm) 的 JM 分类名称。
- [Hentai-Park](https://github.com/twobirdsfly/Hentai-Park) 的 JM 分类名称及 [详情样本词包](https://github.com/twobirdsfly/Hentai-Park/blob/main/assets/tag_translations/jm/zh-Hans.json)，后者标注 AGPL-3.0-only。jm.json 按条目记录源路径与 Git blob SHA。utd:alias 表示项目补充的译名候选。各来源保留原许可，基础词库的许可不覆盖其他来源。

### 增量采集

scrape_jm.py 支持本地 HTML 目录或每行一个公开详情 URL 的文本文件（18comic.vip 的 /album/数字 路径）。只解析标签区，不下载图片。在线模式每次请求间隔至少 3 秒，遇到访问错误停止。只导入有权使用的公开数据。请先检查生成的 JSONL，避免把错误页或私人数据提交到仓库。

```sh
python scrape_jm.py ./album-html > /tmp/jm-albums.jsonl
python collect_jm.py /tmp/jm-albums.jsonl sample-2026-12
python restore.py
python -m unittest -v
```

也可以直接导入以下格式的 JSONL，每行一个对象。示例为合成数据。

```json
{"author":["示例作者"],"works":[{"name":"作品甲","translations":["译名一","译名二"]}],"actors":["角色甲"],"tags":["示例标签"]}
```

第二个参数为可公开的批次来源标识。导入会合并同一原词、译名的多个出处。更新数据后运行 python utd.py build 刷新发布清单，或仅更新 JM 时按 AGENTS.md 刷新校验值。v0.2.0 不启用定时访问 JM。
