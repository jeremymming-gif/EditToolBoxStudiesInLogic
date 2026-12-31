# 引擎接口契约（ENGINE_API）

**这份文件是什么**：`Engine/`（Python，唯一一份逻辑）与**外壳**（`sources-flet/`，Flet 前端）之间的**契约**。
旧 mac SwiftUI / Windows Tkinter 外壳已于批108 删除（历史，源码见 v1.5.0 tag）。外壳只做三件事：找路径、拼参数、显示日志——
**逻辑一行都不许复制进外壳**。

> ⚠️ **改引擎的 CLI / 退出码 / 产物路径 / 关键输出行 → 必须同时改这份文件与 `sources-flet/` 外壳。**
> 反之：新增参数**一律要带默认值**，老外壳不传也能跑（这条是硬要求，见 `build_docx(metadata_path=None)`
> 与 `--llm-search-tool` 的先例）。

---

## 一、引擎在哪、怎么被调用

```text
<仓库>/Engine/                 ← 唯一一份逻辑（convert.py + checkbib.py + mergepdf.py
                                                 + cleantemp.py + compileall.py + proofcheck.py + slcn/）
<仓库>/Engine/engine_main.py   ← 打包用：把多个 CLI 冻成一个程序的分发入口
<仓库>/Engine/vendor/          ← 随包依赖（pypdf / pypinyin / lxml）
<仓库>/sources-flet/          ← 唯一外壳（Flet；旧 sources-mac/、sources-win/ 已删，历史）
```

**调用方式**：外壳起一个**子进程**，用**绝对路径**调 `convert.py` / `checkbib.py` / `mergepdf.py`。
 发布包通过同一个 `SLCNEngine` 程序调用各入口。外壳传入 `<入口> …`（见 §九·打包）。
⚠️ `engine_main.py: ENTRIES` 与外壳的 `sources-flet/app/services/engine_bridge.py: ENTRIES` **必须逐项一致**：
漏一个，那个外壳页在用户机器上就是「❌ 不认识的入口」退出 2（2026-10-17 实测坏了 5 页，历史）；
配对守卫在 `Engine/tests/test_platform.py` (g) 与 `Engine/tests/test_b309_gate_speedup.py` (c)。
引擎**不做源文件自动发现**（`--source` 必填），也**不假设 CWD**（内部一律用绝对路径）。

```bash
# 外壳必须做的最小环境准备（顺序无所谓）：
PYTHONPATH=<…>/Engine/vendor      # vendor 依赖
PYTHONUNBUFFERED=1                # ⚠️ 不设的话日志会按 8KB 块缓冲，界面看着像卡死
SLCN_LLM_KEY=…                    # 密钥**只走环境变量**，绝不进 argv（argv 在 ps 里谁都能看）
PYTHONIOENCODING=utf-8            # Windows 尤其要设；引擎内部也会自己 reconfigure（见 §七）
```

- **解释器**：Python ≥ 3.11（开发机用 3.14）。Windows 打包时用 PyInstaller 把解释器一起打进去。
- **标准输出**：外壳**逐行读、实时显示**（第 82 条：块缓冲会让「联网核实」看起来像卡死）。
  stdout 与 stderr 都要收（引擎的致命错误走 stderr）。

## 二、入口 1：`convert.py`（初排转换）

```bash
python3 convert.py --source <稿件.docx|.tex> --out <输出根目录> [--compile] [--clean] …
```

| 参数 | 说明 |
|---|---|
| `--source` | **必填**。`.docx` / `.doc` / `.tex` |
| `--out` | **必填**。产物写到 `<out>/<作者名>/` |
| `--article-type` | `original`（文章）、`interview`（访谈）或 `bookreview`（书评）。前两者将 `\myarticletype` 设为 `original`，书评设为 `bookreview`。省略参数沿用原有转换逻辑。 |
| `--review-book-title` | 书评专用，所评书籍的完整著录，按纯文本传入。人工输入优先。`--metadata-preview-out` 的书评预览提供顶层 `review_book_title`，仅供展示。未手改时不回传预览文本，以保留源宏格式。 |
| `--metadata` | 元数据文件（上一轮模板稿等）。**第 63b 批起元数据推荐路线 = GUI「填写元数据…」表单 → `--metadata-json`**；**`.doc/.docx` 自动元数据识别已取消**（B2 方案回退、GUI 入口撤下）。**Word 源**指到 `.docx` 仍当「英文元数据第二源」（第 76 条，行为不变）。**第 63 批 E2 的 `.docx` 能力保留、但降级为高级兜底**：**仅 LaTeX 通道**支持 `.tex` / `.docx`（`.docx` → Word 解析器提取题名/作者/单位/邮箱/摘要/关键词 → 临时 `.tex`；多作者只填第一作者槽位；不承诺 Word→LaTeX 全文转换、不搬前言依赖；0 字段/坏 docx/未知二进制 → exit 2）；**`.docx` = CLI 高级、GUI 不提供、不推荐**；老式 `.doc` 任何通道都不再转换（直接给 → exit 2 提示另存 `.docx`/`.tex`；第 63b 批起 GUI 的 `textutil` 转换已撤）；**两段式 + Word 元数据文件 → exit 2**。`.tex`/无元数据逐字节不变。详见下「元数据文件契约」 |
| `--metadata-json` | **第 63b 批（GUI 人工元数据）**：结构化 JSON 文件（多作者 1–5 / 每位多单位 / 中英题名摘要关键词 / 邮箱），供 GUI「填写元数据…」表单下传，也是 CLI 高级入口。**优先级最高**（> 旧 7 个覆盖参数 > `--metadata` 元数据文件）；空值不覆盖、缺字段仍写「【未识别…】」占位；坏 JSON/文件不存在/类型错/作者 >5/作者跳号 → **exit 2 且不产生产物**；**B-287 起两段式第一段可用**（值写进暂存 `.tex`、状态记 sha256），第二段不带 JSON、从暂存状态继承；第二段显式带 JSON 须 sha256 相同，不同/旧状态无记录 → **exit 2**（请重跑第一段）。不传时产物/argv/stdout 与批 63 逐字节相同。结构/映射/错误清单见下「`--metadata-json` 契约」 |
| `--refs` / `--bib` / `--name` / `--author` / `--lang` / `--sty` / `--skeleton` | 见 `convert.py --help`。⚠️ 第 134 条起 `--refs` 的自动发现改保守：**有真 `.bib`**（`--bib` / 源内 `\addbibresource` / `\bibliography` 指向且文件存在 / 同目录 `.bib`）时**不自动合并**附件（要合并请显式 `--refs`）；无真 bib 时自动挑候选（真 BibTeX 优先，文本清单须过结构校验：拒 `\href{...}` / 相邻 `}{` / 疑似一行两条），日志逐条写「采用 / 跳过 + 原因」 |
| `--vol --issue --year --pages --received --editor --grants` | 编辑侧出版信息，不填就留模板默认值 |
| `--compile` `--clean` `--source-pdf` | 编译出 PDF / 清中间文件 / 导出原稿 PDF（供矢量形状截图） |
| `--verify-refs` `--no-ai-merge` | 出《文献核实任务书》/ 只出任务书不并 bib（第 64 条）。当前 Flet 普通初排默认不传 `--verify-refs`。AI 辅助初排用 `--ai-taskbook-version 3` 和 `--ai-execute`。旧版两段式第一段使用 `--verify-refs --no-ai-merge --coop-taskbook-only`。⚠️ 第 128 条起任务书、检索与 AI **默认只覆盖正文引用到的条目**（不是全量，见下一行） |
| `--verify-all-refs` `--verify-max N` `--verify-plan` | **核实范围与成本闸门（第 128 条）**。默认只核**正文引用到的键**（产物 `.tex` 的 cite 命令；`\nocite{*}` = 全量；解析不出引用键时退回全量并警告）。`--verify-all-refs` = 显式全量（越过闸门）；`--verify-max` = 本次条数上限（**默认 120**，`0` = 不限），超过且未显式全量 → **退出 2**（stderr 给三条可操作的路，任务书/检索/AI 一律没开始）；`--verify-plan` = 只打印范围与预计检索/AI 次数后**退出 0**（不生成任务书、不检索、不调 AI；转换产物照常写出，**不是** `--dry-run`）。外壳不传时行为与默认值相同（老外壳兼容） |
| `--search-refs` | 用 DeepSeek 独立 Search API 给**本次核实范围内**的参考文献检索证据：写进任务书 +（P2，第 72 条起）注入 AI 逐条提示词 + 合并前校验 `% 来源：` URL 白名单（默认关；开启时才计费 ¥5/1000 次；地址/密钥复用 `--llm-*`，也可 `SLCN_SEARCH_BASE` / `SLCN_SEARCH_KEY`；环境变量 `SLCN_SEARCH_REFS=1`）。外壳：mac 在 AI 运行时传 `--search-refs`；Windows 把 `SLCN_SEARCH_REFS=1` 放进子进程环境 |
| `--bibdb` `--bibdb-path PATH` `--no-bibdb` | 指定默认库、自选库或关闭查库。默认库为笔记仓 `bib_db/bibliography.jsonl`，不存在时默认跳过。旧版 `--verify-refs` 核实阶段对安全命中跳过检索与 AI，只在任务书列出差异。仅 key 相同仍是候选。`--verify-plan` 估算时扣除安全命中，单独使用时仍会生成普通转换产物。 |
| `--no-bibdb-verify` `--no-bibdb-apply` | 普通初排默认将安全命中的库值补入或替换生成稿的 `reference.bib` 字段。`--no-bibdb-apply` 保留只读比对，`--no-bibdb-verify` 或 `--no-bibdb` 关闭普通比对与回填。GUI 仅在旧核实或核实计划路径将关闭的查库偏好传为 `--no-bibdb`。当前 AI 初排准备任务时不查库，合格回件的文献预览按需比对库值。 |
| `--llm-base --llm-model --llm-protocol --llm-web-search --llm-search-tool --llm-responses-path` | AI 通道（密钥走环境变量） |
| `--llm-fulltext` | **直连 API 全文核查通道②（第 60 批，可选、默认关；第 63 批起自动应用）**：只配合 `--verify-refs` 的 ⑪ 直连路径；把正文分片发到配置端点（每片一次请求、**会产生 API 费用**），生成 `<名>_AI全文复核.md`（报告不落正文全文）。**第 63 批起默认把通过批57安全闸的 BIB/META/FN 建议自动应用到产物**（`.ai前` 备份、`.ai前` 已存在不覆盖、0 条不写、冲突/漂移拒绝、逐条记录；报告照常生成）；`--no-llm-fulltext-apply` 关闭（= 第 60 批 report-only）。未配置端点 / 预算超限 / 与 `--verify-plan` 或两段式同用 → 退出 2 且零请求；单片失败 fail-soft（退出码 0）。不勾时正文一个字节都不外发；不加此参数时 argv/产物与批62 逐字节相同 |
| `--llm-fulltext-apply` / `--no-llm-fulltext-apply` | **第 63 批**：全文核查结果是否自动应用。默认**开**（仅 BIB/META/FN、全走批57安全闸）；`--no-llm-fulltext-apply` = 只看报告、不改产物（第 60 批 report-only 行为；报告与批60 逐字节相同）；**`--no-ai-merge` 会强制 report-only**（即使默认开）；单独给本开关而无 `--llm-fulltext` → 忽略 + stderr 提示；`.ai前` 已存在时**不覆盖**（回滚点为更早那份，报告注明）；自动应用记录写进报告「四、自动应用记录」（标题「…自动应用」） |
| `--llm-fulltext-max-chars N` | **第 63 批**：直连 API 全文核查**单篇发送字符上限**，**默认 40000**；超限**显式截断 + 醒目警告**（不退出，照常出报告/自动应用；分片大小取 min(30000, N)）；**`0` = 不限**（整篇发送，费用只受 token 预算闸约束，**风险自担**）；负值 → 退出 2。GUI「设置」页「API 核查字符上限」对应本参数 |
| `--coop-fulltext {context,full}` | 第 59 批，可选、**默认关**；第 63 批起**取消 4 万/8 万字符截断**。只配合 `--coop-taskbook-only`：第一段任务书在「附二」后追加「附三、正文全文/引用上下文」；`context` = 引用/脚注锚点前后各 300 字窗口合并、`full` = 正文全文，**整篇写入、不再截断**（保留体积估算/超长提示）。只写本机任务书（软件零上传），不新增改正文类建议。**第 74 批（B-133）起附三之后再追加「附四、初排分析（只报告、不改写正文）」**：`slcn.fulltext.v1` schema + 七项指令 + 硬约束；第二段解析后只落 `<名>_AI全文分析.md/.jsonl`（四节）+ 协同记录「六、全文分析」计数，**严格 report-only（不写 `reference.bib`/`.tex`、不接 `--coop-apply`）**。**第 75 批（B-139/B-140①）**：附三之后/附四之前再补「脚注清单（fid+文本摘要）」「占位符清单（类型+位置）」两块输入（只在有数据时出现；任务书增量按字符数记日志）；附四 `evidence` 基准收紧为**任务书里附四之前的内容**（附三正文 + 附一原文 + 附二/附三说明，抄附四 schema 示例/指令 → 整条拒绝）。其他组合退出 2。见下方「两段式协同 argv 契约」 |
| `--coop-split` / `--coop-slice N` | **B-288 / B-311；第 2.3-E 批（P03 R01/R03）补接口口径**。`--coop-split`（默认关，只第一段有意义）= 任务书**另存**为 `<名>_文献核实_卷A/B/C.md` 并把 3 个绝对路径写进 state 的 `taskbook_volumes`；`--coop-slice N`（缺省/`0`=不分片，正整数；只第一段有意义）= 把**卷 A** 的逐条清单按每片 N 条切成 `<名>_文献核实_分片{k}-{n}.md` 并写 state 的 `taskbook_slices`；两参数可同用。**负数/非法文本由 argparse 在转换开始前退出 2 且不创建输出目录（零写）**；`normalize_slice_size` 仍对库调用方拒绝负数。不传/`0` 时任务书、`_AI协同状态.json`、argv 与 P02 逐字节兼容，且不产生卷/分片文件。state 字段与第二段回填检查输出见下「第 2.3-E 批（P03 R01/R03）…」 |
| `--version` | 打印 `SLCN 引擎 <版本> ｜ <系统>，Python <版本>`（外壳的「关于」直接用） |

**元数据文件（`--metadata`）契约（第 63 批 E2；第 63b 批降级为高级兜底）**：

> **第 63b 批口径修订（用户 2026-10-20 拍板）**：**元数据推荐路线 = GUI 人工填写**（初排页「填写元数据…」→
> `--metadata-json`，契约见下）。**`.doc/.docx` 自动元数据识别已取消**（B2 方案回退：用户真测两例 Word 稿均
> 未识别出元数据）；Mac GUI 的 `.doc/.docx` 元数据入口与 `.doc→.docx` 的 `textutil` 转换已撤下。
> 引擎侧 `.docx` 通道**保留**（不改代码、不删既有能力），但用途降级为 **CLI 高级兜底、GUI 不提供、不推荐**；
> `.tex` 元数据文件保留为高级兜底。下文 `.docx` 细节仍然成立（面向 CLI/脚本）。

**仅 LaTeX 通道**（`.tex` 源）。
`.docx` → 用 Word 通道解析器提取题名/作者/单位/邮箱/摘要/关键词（中英都取）→ 按目标模板语种合成
**临时 `.tex`**（只写 `\my*` 元数据宏，`atexit` 清理）；stdout 打
`元数据源（Word）  <abs>` / `  提取字段 N 个：…` / `  临时 .tex：<path>（运行结束自动清理）`。
**多作者只填第一作者槽位**（`myfirstauthor`）；**只取元数据，不做 Word→LaTeX 全文转换、不搬前言依赖**。
错误一律 exit 2（`die()`，stderr）：提取 0 字段 / `.docx` 损坏或不是有效 Word / 未知二进制文件 / 老式 `.doc`
（提示另存 `.docx`/`.tex`；第 63b 批起 GUI 不再自动转 `.doc`）/ **两段式（`--coop-taskbook-only`/`--coop-replies`）+ Word 元数据文件**
（临时文件无法跨进程复用；改用 `.tex` 元数据或先跑普通转换）。**人工填写元数据（`--metadata-json`）B-287 起可用于两段式第一段**（值进暂存 `.tex`、状态记 sha256，第二段从状态继承）。`.tex` 元数据 / 不给 `--metadata` → 与批62
逐字节相同；Word 源 + `.docx` 英文第二源（第 76 条）不变。GUI↔CLI 见下。


**`--metadata-json` 契约（第 63b 批，GUI 人工元数据；给外壳与脚本用）**：

`--metadata-json <file>` 读一个 **UTF-8（可带 BOM）JSON 文件**，把人工填写的元数据写进产物（`.tex` 的 `\my*` 宏；
Word 通道同样生效）。这是 GUI「填写元数据…」表单的下传方式，也是 CLI 高级入口。JSON 文件引擎**只读**，
不改不删（临时文件由 GUI 自己清理）。

结构（**全部可选；空串/空数组/缺键 = 未提供 = 不覆盖**）：

```json
{"schema_version": 1,
 "title_cn": "", "title_en": "",
 "running_title_cn": "", "running_title_en": "",
 "abstract_cn": "", "abstract_en": "",
 "keywords_cn": "", "keywords_en": "",
 "authors": [{"name_cn": "", "name_en": "",
              "affiliations_cn": ["", ""], "affiliations_en": ["", ""],
              "email": ""}]}
```

**归一化与校验**：

- 顶层必须是对象；`title_*` / `running_title_*` / `abstract_*` / `keywords_*` 必须是字符串；缺省 / `null` = 未提供；
  空白串折叠后为空 = 未提供（**不会用空值覆盖**自动解析结果）。
- `authors` 必须是数组（可省略）；每项是对象，`name_cn` / `name_en` / `email` 为字符串；
  `affiliations_*` 为**字符串或字符串数组**（数组逐项去空白、丢空项；多单位由引擎用 `\\` 拼接，见映射表）。
- **作者 1–5 位**（模板 `myfirstauthor…myfifthauthor` 上限）：数组**尾部空作者**由引擎丢弃；
  **中间空作者 → exit 2**（槽位不能跳号，否则模板按连续作者数选排版分支、后面作者不落版）；
  **>5 位 → exit 2**（不静默截断）。
- `schema_version` 不是 1 → warning 后**仍按 1 解析**；未知键 → warning（列出键名、本次忽略），不报错。
- 全部字段为空 / 没有可写作者 → warning「没有可写入的字段 / 作者（按未提供处理）」，产物与不传该参数一致。
- 文件不存在 / 不可读 / JSON 语法错（报 `文件:行:列`）/ 顶层不是对象 / 字段类型错（报路径，如
  `authors[1].affiliations_cn 必须是字符串数组`）→ **exit 2，不产生产物目录**。
- **两段式协同（B-287 起）**：`--coop-taskbook-only`（第一段）+ `--metadata-json` 照常接受——值写进暂存 `.tex`，
  状态顶层记 `structured_metadata`（见下「两段式暂存状态」）；`--coop-replies`（第二段）不带 JSON 时从暂存状态继承
  （交付 `.tex` 已含值，不重排版）；第二段显式带 JSON 必须与记录的 sha256 相同，不同 / 旧状态无该键 → exit 2
  （提示重跑第一段）。第一段不带 JSON 时状态不写该键、`params` 指纹逐字节不变（默认零变化）。

**两段式暂存状态（B-287 起）**：`_AI协同状态.json` 顶层可选
`structured_metadata = {"schema":"metadata.v1","origin":"cli-json"|"gui-form","values":{…},"sha256":"…"}`；
`sha256` = 归一化 `values` 的 canonical JSON 哈希（`sort_keys` + 紧凑分隔符）；`schema` 仍为 1，不带人工元数据时
不写该键。`params` 仅在带人工元数据时多一项 `structured_metadata_sha256`（与上面同值、随 fingerprint 一起算）。
第二段显式带 JSON 时与 `sha256` 比对；旧状态无该键 → exit 2「请重跑第一段」。

**映射（`is_en = "mytitleCN" in tpl_fields`，与 `build.py` 现有分流同源）**：

| JSON | CN 模板（中文稿）落点 | EN 模板（英文稿）落点 |
|---|---|---|
| `title_cn` / `title_en` | `mytitle` / `mytitleEN` | `mytitleCN` / `mytitle` |
| `abstract_cn` / `abstract_en` | `myabstract` / `myabstractEN` | `myabstractCN` / `myabstract` |
| `keywords_cn` | `mykeywords` | 无槽位 → warning「英文模板无关键词字段，关键词需人工放置」 |
| `keywords_en` | 无槽位 → warning（中文模板无英文关键词槽） | 无槽位 → warning（英文模板全篇无关键词槽位） |
| `running_title_cn` / `_en` | `myrunningtitle`（缺省 = 主语言标题首行） | 同左（缺省 = `title_en` 首行） |
| `authors[i].name_cn` | i=0 `myfirstauthor`（带 `\kaishu ` 前缀）；i≥1 `my{second…fifth}author` | i=0 `myfirstauthorCN`；i≥1 `my{…}authorCN` |
| `authors[i].name_en` | i=0 `myfirstauthorEN`；i≥1 `my{…}authorEN` | i=0 `myfirstauthor`；i≥1 `my{…}author` |
| `authors[i].affiliations_cn[]` | i=0 `myfirstaffiliation`；i≥1 `my{…}affiliation`（`\\` 连接） | i=0 `myfirstaffiliationCN`；i≥1 `my{…}affiliationCN` |
| `authors[i].affiliations_en[]` | i=0 `myfirstaffiliationEN`；i≥1 `my{…}affiliationEN` | i=0 `myfirstaffiliation`；i≥1 `my{…}affiliation` |
| `authors[i].email` | `my{first…fifth}email`（中英页共用） | 同左 |

补充口径：

- **转义**：题名/摘要/关键词折叠空白后转义 `& % $ # _ { } ~ ^ \`；单位逐项转义后按 `\\` 连接（首尾不留 `\\`）。
- **缺字段仍占位**：声明了某作者但缺该语言姓名/单位/邮箱时，对该作者**模板里存在的槽位**写
  `【未识别：…，请手工填写】`（与自动解析的占位文案同源）；EN 模板的 `my<N>authorCN/affiliationCN` 补充占位
  **只在给了本参数时**生效（默认路径不动）。
- **优先级（低→高）**：源稿解析（**B-276 起**：本刊模板 `\my*` 优先；源稿**一个 `\my*` 都搬不到**时，
  回退识别**标准 LaTeX 前言**——`\title`、第一作者 `\author`（剥 `\thanks`；单位/基金从 `\thanks` 分类）、
  `\begin{abstract}`、关键词行；**不填 EN 槽**、不推导英文翻译；实现 `slcn/texfront.py`，识别不了返回 None 不猜）
  < `--metadata` 元数据文件（含 Word 元数据/英文第二源）< 旧 7 个覆盖参数
  < **`--metadata-json`**。同时给旧覆盖参数与本参数时，重复字段以本参数为准（warning 列出字段）；
  本参数作者数少于源稿解析出的作者槽位时**不清空**未声明槽位，只 warning「源稿/元数据里还有第 N 位作者槽位」。
- **输出名/作者名推导不变**（仍看 `--source` / `--name` / `--author`）；源文件一路的来源优先级是
  `--name` > `--author` > `\myfirstauthor` > 普通 `\author{}` 的第一作者（无模板宏时回退，剥 `\thanks`；
  拿不准仍报错、要求显式指定）；JSON 只影响产物字段。
- **stdout**：convert 层多一行 `人工元数据（--metadata-json）：N 位作者、M 项输入字段[（优先于 --metadata 元数据文件[；重复字段以本参数为准]）]`；
  build 层多一行 `人工元数据：写入 N 位作者 / X 个模板字段`；未知键/关键词无处落版等走 `⚠`。
- **默认零变化**：不传 `--metadata-json` 时产物/argv/stdout 与批 63 **逐字节相同**（JSON 全空同样按未提供处理）。
- **新旧引擎错配**：新 GUI + 旧引擎会因 argparse 不认识 `--metadata-json` 直接 **exit 2**（`unrecognized arguments`）——
  官方 App 包内引擎与仓库一致时不会遇到（GUI 侧不做 `--help` 探测）。

**GUI 契约（第 62 批入口收敛 B）**：初排页移除独立「生成/出文献核实任务书」勾选，普通初排默认 argv 不含
`--verify-refs`（**不再默认生成 `<Name>_文献核实.md`**）；需要任务书 → 两段式第一段，或 CLI `--verify-refs`（高级）。
Windows 新增显式「用 AI 处理参考文献（直连 API，会产生费用）」勾选（默认不勾、会话态），勾上后内部带
`--verify-refs`（行为/产物与批61 一致）；此前「配好端点即隐式跑 AI」的行为取消。`--no-ai-merge` / `checkbib.py`
CLI 全兼容；「文献回读校验」页（第 62 批页顶标题「回读/比对报告查看器（高级：手动并回，离线）」，侧栏短名不变）
仍调用独立的 `checkbib.py`，能力全保留。

**GUI↔CLI 契约（第 63 批，第 63b 批修订）**：Mac「设置」页「API 核查字符上限」→ `--llm-fulltext-max-chars N`（默认 40000，
0 = 不限；与默认相同则两壳都不拼）；「全文核查结果自动应用」→ 开 = 不拼（引擎默认开）/ 关 = `--no-llm-fulltext-apply`。
初排页「高级选项」整行/文字可点（B1，纯 UI、不改 argv）。

**元数据 GUI↔CLI（第 63b 批）**：

- **推荐路线 =「填写元数据…」表单**：初排页「高级选项」内按钮 → sheet（中英文题名 / 多行中英文摘要 / 中英文关键词；
  作者 1–5，每位中英文姓名 + 邮箱 + 单位 CN/EN 动态行）。表单非空 → GUI 写临时 JSON
  `/tmp/slcn_metadata_<源稿名>_<时间戳>_<pid>.json` → `--metadata-json`；**运行结束（含失败/取消）即删**；
  表单全空 → 不建文件、不传参（默认 argv 逐字节不变）。GUI 日志先打 `元数据：将写入 N 位作者 / M 项字段（…）`
  （与引擎的 `人工元数据  …` 行不同层）。
- **表单优先**：表单激活时内联 7 个覆盖字段置灰，且 GUI 对表单**已填的同名字段**逐字段清零、不再拼旧参数
  （同一字段只有一个来源）；`.tex` 元数据文件优先级低于表单（引擎按 `--metadata-json` 最高处理并 warning 说明）。
- **`.doc/.docx` 自动识别已撤下**：LaTeX 源的「元数据文件」**只接受 `.tex`**（picker 显示 `.tex`/`.docx`；选中/拖入
  `.docx` 等其它类型时界面立即拦下、写日志并清空该路径）；**Word 源 `.docx` 的「英文元数据第二源」
  （第 76 条）行为不变**，可显式指定；`.doc` 不再转临时 `.docx`（提示另存 `.docx`）。CLI 高级兜底见上「元数据文件契约」。
- **两段式协同（B-287 起）**：表单随时可用；第一段表单值随 `--metadata-json` 写进初排，第二段 argv 保持最小集
  （不带 JSON、沿用初排元数据；表单后来改动不生效，GUI 运行前会记一行日志提示）；不再禁用按钮/不再报「暂不支持」。
- **本次运行有效**：表单值不持久化（只在当前 App 会话内存里）；不改变默认路径。
默认路径零变化：不加 `--llm-fulltext`、两栏保持默认、表单全空且元数据文件留空时，argv/产物/stdout 与批 63 逐字节相同。

**退出码**：`0` = 成功；`2` = 用法/IO/致命错误（`die()`，消息在 **stderr**）。
**没有 1**：中途某一步失败也算失败，一律 2 —— 外壳判「成功」只看 `0`。
⚠️ 具体到 `--compile`：**⑨ 编译未通过 = 失败 = 退出码 2**（`.tex` 产物照样留着，
消息走 stderr；stdout 的**最后一行仍是契约行** `完成。产物目录：…`）。
这条路 2026-10-17 之前是 `return 0`：界面上显示 ✅ 完成，而 PDF 其实没编出来
（案例第 107 条）。**B-290 起 biber 步（第 2 步）不再无条件容忍**：有 `.bcf` 时要求 `.bbl`
非空且 `.blg` 无 ERROR，否则按「编译未通过」exit 2（stderr 带 `.blg` 的 ERROR 行）；
无 cite（无 `.bcf`）稿仍容忍非零退出码，照旧出稿（不误伤无参考文献稿）。

**桌面普通初排回执（可选）**：外壳为每次普通转换单独设置 `SLCN_CONVERT_RECEIPT`（32 位随机十六进制串），引擎向 stderr 写一行 `SLCN-CONVERT/<串> <JSON>`。`stage` 为 `name`（命名失败）、`generated`（退出 0）或 `compile_failed`（已转换、编译失败、退出 2）。后两者含 `directory`、`tex`、`pdf`（只含本轮成功编译的正文，否则空串）、`compiled`（请求编译）、`repaired`、`unrecognized`、`warnings`、`fixes`（规则命中数）、`applied`（引用库回填数或 null）。取消、没有有效回执或路径不符时不得凭目录中旧 PDF 或退出码推断本轮编译结果。默认 CLI 输出及退出码不变。

桌面命名预估沿用上述随机标记，单独运行普通 `--dry-run`，只传源稿、输出根和非空的命名参数。引擎确定目录后返回 `stage=plan`、`author`（从源稿识别的第一作者）、`name`、`origin`（`name`、`author` 或 `source`）和 `directory`。该回执在目标目录检查之前发出：`stage=plan` 配退出码 0 表示本次预演通过；配退出码 2 则表示命名路径已确定、但后续检查未通过（例如目标目录含非本工具文件）。后者仍可显示计划路径，但外壳须以警告提示用「预演转换」核查，不得据此认定可以安全写入。命名信息缺失或无效时返回 `stage=name` 并退出 2，外壳提示补填或更正命名。预估不得作为产物凭据，也不改变正常转换的命名优先级。

桌面 AI 辅助初排任务身份包含命名输入：宿主提供 `(命名用作者, 输出名称)`，外壳将其 JSON 数组的 SHA-256 存为 `naming_identity_sha256`。任一值变化均使当前任务失效，需重新准备；支持该钩子的新宿主不直接恢复缺少指纹的旧任务记录。原值不写入该身份记录；旧宿主未提供钩子时保留原兼容路径。

**biber 排序 locale 守卫（B-377 R02，判据在 `slcn/sortlocale.py`）**：`--compile` 的第 2 步仍是
`biber -l=zh_pinyin`（`compileall.py` 共用同一个 `compile_pdf`）。判定逻辑外提为独立模块
`slcn/sortlocale.py`（`blg_locale_verdict()` 五态判定 + `guard_after_biber()` 删 PDF/返回错误文案；
外提口径同 B-222/B-229 先例，判据模块不占 `convert.py` 族行数），`slcn/convert_compile.py` 只在
biber 步后留一行集成：`if i == 2 and (err := _sort.guard_after_biber(out_dir, stem)): return False, err`。
biber 2.21 实测：`-l=zh_pinyin`
在 `.blg` 里打印**单下划线** `locale 'zh_pinyin'`，而模板 `.bcf` 里的 `sortlocale=zh__pinyin` 是
**双下划线**——判定正则接受 `zh_{1,2}pinyin`，两种写法都算生效证据。**biber 退出码 0、`.bbl` 非空
都不代表排序对**：本机 CLDR 数据缺中文拼音 tailoring 时，biber 会打
`No sort tailoring available for locale '…'` 并**静默退回西文默认顺序**。因此有 `.bcf` 时按
`<stem>.blg` 做五态判定（「条目含中文」= 产物目录顶层 `*.bib` 里有汉字或日文假名，
`bib_has_cjk()`；读不出按无中文处理；「有没有可排序条目」= `<stem>.bbl` 里有没有 biblatex
的 `\entry{` 标记，`bbl_has_entries()`，读不出按无条目处理）：

| `.blg` 状态 | 判定依据 | 条目含中文 | 条目不含中文 |
|---|---|---|---|
| `effective` | 有 `with template '…' and locale 'zh__pinyin'`（或 `zh_pinyin`）排序生效行 | 放行 | 放行 |
| `degraded` | 有 `No sort tailoring available for locale '…'`；**退化优先于生效**——同一份 `.blg` 里两种行都有也判退化 | **硬失败** | **硬失败** |
| `no_evidence` | `.blg` 存在但两种行都没有（没有排序生效证据） | **硬失败** | 放行（中文空/合成稿） |
| `no_blg` | `<stem>.blg` 不存在或为空 | **硬失败** | 放行 |
| `no_entries` | `<stem>.bbl` 里没有 `\entry{`（0 个 `\cite` 的合法稿，如稿件仓 `EN_template.tex`：有 `reference.bib` 但没有引用）→ **优先级最高**，有中文也无所谓——没有可排序条目，locale 与成品无关 | 放行 | 放行 |

**硬失败 = `--compile` exit 2**：stderr 给判定 detail（如
`排序 locale 未生效（No sort tailoring available for locale 'xx__yy'）（见 <stem>.blg）`），
并**删除本次（或上一轮残留）的 `<stem>.pdf`**——排序 locale 未生效的 PDF 是「静默排错序」的
假成品，不能留给用户（D4：宁可无 PDF）。`no_entries` 优先级最高：`.bbl` 没有条目（0 citekeys）时
不管 `.blg`/`.bib` 是什么都放行，避免把「有 bib、无引用」的稿子从可编译打成失败（B-377 停止条件
「有 bib 的稿子编译失败面扩大」的回归守卫）。无 `.bcf`（无参考文献）的稿子不跑这项判定，biber 非零
退出码仍照旧放行。`compileall.py` 走同一份 `compile_pdf`，所以「编译全部」里某一篇也会按此规则
失败（只停那一篇，`.log` 回显口径不变）。

⚠️ 具体到 `--verify-refs`（第 128 条）：本次核实条数超过 `--verify-max` 且未加
`--verify-all-refs` → **退出码 2**（闸门在生成任务书 / 检索 / 调 AI **之前**；stderr 给出
「调上限 / 显式全量 / 先看账」三条路，stdout 已有跑前量化行）。**这不是 `--compile` 那种
「做完了但失败」**：转换产物照常写出，只是核实这一步没开始。

**产物写入（2026-10-17 起）**：生成/覆盖 `.tex`/`.bib`/报告这类产物时走 `slcn/fsutil.py` 的 `atomic_write()`
—— 先写同目录 `.tmp-<pid>`、`fsync` 后 `os.replace`（POSIX `rename(2)` 保证读者只看到完整旧版
或完整新版），替换前把旧产物备份成 `<文件>.<时间戳>.bak`（每个文件留最近 **3** 份）。
所以跑完后同目录里**可能出现 `.bak`**，那不是垃圾，是上一版（诊断「以为存上了其实没有」用）。

**stdout 的最后一行**：`完成。产物目录：<out>/<作者名>`（其余日志都在它之前）。

**stdout 的约定**（外壳可以只认这几类，**其余原样显示**）：

| 形态 | 含义 |
|---|---|
| 行首 `①②…⑫` | 粗粒度阶段（解析 / 引用 / 模板 / 正文 / 预校正 / 写文件 / 归档 / 任务书 / 编译 / 原稿 PDF / 清理） |
| 行首三个空格 | 该阶段内的细节（外壳可缩进显示） |
| 行首 `   [i/N] <key>：正在核实…` | 第 82 条的**逐条进度**（最慢的一步在等端点时唯一的活动迹象） |
| 行首 `❌` | 致命错误（同时走 stderr） |
| 行首 `⚠` | 警告；收尾还会汇总在「⚠ 注意事项：」一节 |
| 行首 `   ⚠⚠` | **模型能力前置提示**（第 128 条）：开了联网检索、且模型**已知会静默忽略** `web_search`（如 `deepseek-flash` / `deepseek-chat`）时，在 **AI 批量开始前** 打一行；跑完后「0 个 `web_search_call` → 按凭记忆对待」的事后提示**照旧保留** |
| 行首 `   引用库：` | **引用库查库统计**（第 129 条）：`引用库：命中 X 条已核实（跳过检索+AI）、候选 Y、未命中 Z（库 n 条，<path>）`。只在执行核实且启用查库时出现；`--no-bibdb` / 库缺失时不出现（老外壳不受影响） |
| 行首 `   全文复核（` / `   🤖 AI 全文复核` | **直连 API 全文核查（第 60 批，`--llm-fulltext`，默认关；第 63 批起默认自动应用）**：跑前打「正文 N 字 → M 片；预计 X 次调用 / Y tokens」，跑完打「N 条建议 / M 次请求、K 片不可用」+ 自动应用逐条记录；产物 `<名>_AI全文复核.md`；第 63 批起通过批57安全闸的 BIB/META/FN **默认写入产物**（`--no-llm-fulltext-apply` 关）；单片失败 fail-soft（退出码 0）；预算超限 / 未配置端点 → 退出 2、零请求 |
| 行首 `   引用库比对：` | 普通初排有可比对条目时报告命中、候选和未命中数，实际回填时显示回填条目与字段数。`--no-bibdb-apply` 使用只读比对，`--no-bibdb-verify` 或 `--no-bibdb` 关闭。 |
| 行首 `人工元数据（--metadata-json）：` / `   人工元数据：` | **人工元数据（第 63b 批）**：给了 `--metadata-json` 才出现。convert 层：`人工元数据（--metadata-json）：N 位作者、M 项输入字段[（优先于 --metadata 元数据文件[；重复字段以本参数为准]）]`；build 层：`人工元数据：写入 N 位作者 / X 个模板字段`。未知键/关键词无处落版/作者槽位少于源稿等提示走 `⚠`。不给该参数时 stdout 与批 63 逐字节相同 |
| 行首 `   本地支撑文件：` | **定义位置加固**（第 130 条，仅 LaTeX 通道）：本次读了哪些本地 `.cls` / `.sty` / `.def` / `.cfg`（作者稿同目录）。Word 通道不出现 |
| 行首 `   本地旧模板 .sty（源目录有同名文件` | **本地非标准命名旧模板**（第 130 条补丁）：该 `\usepackage` 的包行**不迁**（模板负责顶部加载），文件按支撑文件差集搬定义 |
| 行首 `   计数器迁移 N 个：` | **`\newcounter` 迁移**（第 130 条补丁）：只在「正文或已迁移定义体用到」时搬；先于用它的环境定义 |
| 行首 `   本地旧模板定义迁入 N 个：` | 第 130 条：从本地旧模板文件按「正文用到 + 模板没有」迁入的定义名 + 来源文件 |
| 行首 `   ⚠ 本地旧文件重定义了模板命令` | 第 130 条：本地旧文件里覆盖现行模板命令的 `\renewcommand`（正文用到）**未搬**（模板优先），同时进「⚠ 注意事项」 |
| 行首 `   正文里出现 N 处自定义定义` | 第 130 条：正文区（`\begin{document}` 之后）的定义**保留原样**（不迁移），只是提示建议移到导言区；Word 通道不出现 |
| 行首 `   ⚠ 定义缺失预检：` | 第 130 条：编译前核对正文用到的环境是否被「模板 + 迁移结果 + 正文自身定义」覆盖；缺失只警告（同时进「⚠ 注意事项」）、**不阻断出稿**，退出码不变 |
| 行首 `  · 参考文献：` / `  → 自动采用参考文献附件：` / `  · 跳过参考文献附件：` | **参考文献附件选择**（第 134 条）：有真 `.bib` 时说明直接使用、逐个列出被跳过的附件；无真 bib 时说明采用的候选；被结构校验拒绝的候选写明原因（`\href{...}` / 相邻 `}{` / 疑似一行两条） |
| 行首 `   从附件合并 N 条` / `   ⚠ 跳过参考文献附件` | 第 134 条：合并结果（BibTeX 直入 / 文本清单）与「不硬并坏附件」的警告；坏条目（嵌套花括号等）不会写进产物 |
| `完成。产物目录：<绝对路径>` | **最后一行**（外壳用它做「打开产物目录」按钮） |

**LaTeX 定义位置加固（第 130 条，2026-10-18）**：LaTeX 通道的 stdout 可能多出上表几行
（Word 通道**没有**）。它们全是**新增行**：不改任何既有契约行、退出码、产物路径与文件名；
普通稿子（没有本地支撑文件、正文无自定义定义、环境全可解析）日志与产物逐字节不变。
口径见 `docs/RULES.md` §八、`docs/GUIDE.md` §3.1；回归见 `tests/test_latex_preamble.py` ⑦ 组。

**参考文献附件选择（第 134 条，2026-10-18）**：`convert.py` ⑦ 的**自动**附件发现改为
「有真 `.bib` 就不并」（`--refs` 显式给时才并）；没有真 bib 时优先真 BibTeX、文本清单须过
结构校验，坏候选跳过并写明原因；合并结果逐条再做「渲染后结构校验」（坏条目不写，防 biber
整份报废）。全是**日志行**：不改退出码、产物路径与既有契约行；默认没有附件候选的稿子输出
逐字节不变。口径见 `docs/RULES.md` §四.9；回归见 `tests/test_refs_attach.py`；
真实稿 2023(71)04 用默认路径编过（biber 0 错、20 页 = 人工）。

**Word 编号体例稿脚注裸编号（B-130，批73，2026-10-21；**无契约变化**）**：编号体例稿
（文末 `[N]` 清单 + 正文 `（[n]）`）的**脚注文本**里，裸 `[N]`（`参见[12]。`）在满足
「`ref_key_by_num` 是**可靠 1..N 映射**（Word 自动编号安全闸物化成功，或文末显式 `[N]`
清单解析一致且编号 1..N 连续）」+「逐处有引用引导语证据」时保守转成 `\parencite{键}`
（只换编号本身，前后中文与页码定位保留）；越界/无引导语 → 原样保留 + warning（不猜）。
**不改任何 CLI 参数、stdout 契约行、退出码、产物路径与文件名**；命中稿 `.tex` 只是脚注行
里多出 `\parencite`（`.bib` 不变），未命中稿产物逐字节不变；正文裸编号不在本卡。
**批75 B-137 残余扩展（同句引导语继承/枚举续引）仍无契约变化**：一句内（分号/逗号不结束
句子）已有引用按引导语转换后，同句内只隔位置/连接语的后续裸 `[N]` 继承引导语继续转换
（每个 N 仍独立校验映射与越界；拿不准不转）；仅命中稿脚注行多出 `\parencite`，
未命中稿产物逐字节不变。
口径见 `docs/GUIDE.md`「Word 编号体例稿：脚注文本里的裸 `[N]` → `\parencite`」；
回归见 `tests/test_b73_footnote_bare_cite.py`、`tests/test_b75_b137_cite_residual.py`。

**批76 B-120（编号清单尾部解析修复；**无契约变化**）**：文末英文元数据块（题名/Abstract/
Keywords）紧跟在**英文参考文献清单**之后时，旧实现从英文 Abstract 向上回溯「英文短行」会
穿过清单、把清单尾部当元数据块切走 → `ref_key_by_num`（`num2key`）只剩前几条、脚注裸编号
报「不在清单范围」。现在候选块含编号行 `[N]` 时块首回推到英文题名
（`docxsource.locate_tail_block` + `_skip_en_refs_to_title`；无编号行行为不变）。
**不改任何 CLI 参数、stdout 契约行、退出码、产物路径与文件名**；命中稿 `.tex` 仅多出预期
`\parencite`、`.bib` 仅**新增**此前丢失的条目（既有条目值不变、键不改名，`make_key` 规则未动）；
未命中稿产物逐字节不变。全库只读 dry-run：`num2key` 1561→1605、N∉可靠映射 14→0、
解析变化稿 4/213（41 篇回归案例集 0 变化）。口径见 `docs/GUIDE.md`「Word 编号体例稿…」
B-120 段；回归见 `tests/test_tail_block.py`。

**B-290（编号清单标号括号扩展；无契约变化）**：文末编号清单标号亦认 `〔N〕`/`【N】`/`［N］`
（与 `[N]` 同权，`ref_key_by_num`/`num2key` 一致；ASCII 通道产物逐字节不变，回归见
`tests/test_b290_bib_parse_fixes.py`）。

**两段式协同（`--coop-*`）的 argv 契约（第 54–59 批，外壳拼参数用）**：第一段 =
`--verify-refs --no-ai-merge --coop-taskbook-only [--coop-stage DIR] [--coop-fulltext context|full]`；
第二段 = `--coop-replies <回填>… [--coop-apply] [--compile] [--clean]`（`--source` / `--out` 两段都必填）。
`--coop-fulltext` **只能随第一段**（否则 exit 2）、**默认不传**；两壳只在两段式面板勾选「全文 AI 核查」且
第一段时追加 `--coop-fulltext context|full`，第二段与普通转换绝不带（旧壳测试台已删，历史；现由 `Engine/tests/test_infocheck_toc.py` 与 `test_platform.py` 守参数表）。任务书 = `refmark` 任务书 + 附一 + 附二 +（可选）附三 +（可选）附三·补充（附四输入清单：脚注 fid+摘要 /
占位符 类型+位置，第 75 批 B-139；只在有数据时出现）+（可选）附四；
**附三只用于回答附一**；**附四（第 74 批 B-133，report-only）只要求 AI 结合全文给出初排分析建议、只报告不写产物**
（ph2 落 `<名>_AI全文分析.md/.jsonl` + 协同记录「六、全文分析」计数），默认关时任务书/stdout 与批 58 逐字节相同。
**第 75 批（B-132）**：附一 `unresolved` 允许 **note-only**（无 `span` 带 `note` → 收下、进建议清单「三、待人工」；
`corrected` 仍强制 span/field/value 与白名单，不放宽）；`_AI协同记录.md` 在存在 C 类未匹配脚注项
（`FN-*` 的 `mixed_manual`/`citation_unmatched`）时新增可见「清单缺条」节（只报告、不补条目；无该类项时
记录与旧版逐字节相同）。**第 75 批（B-140①）**：附四 evidence 校验基准 = 任务书**附四之前**的内容
（`coop.analysis_evidence_base()`；附四 schema 示例/指令不再能当逐字证据）。
**B-303（Part A）**：ph2 交付成功后旧交付目录（promote 留在交付根同级的 `<交付名>.coop-bak-<时间>`）自动
移入 `<交付根>/.toolbox-trash/<根名>-<stamp>/`（manifest schema=3、`type="dir"`（目录无内容摘要）、`--restore` 可整棵搬回），
同一交付只留最近 1 份；回收失败只 warning、不影响交付；`_AI协同记录.md`「五、旧交付目录（回收站）」写回收站内相对路径。
通道②（直连 API 全文核查）由第 60 批的 `--llm-fulltext` 提供：默认关、会外发正文并产生费用。**第 63 批起默认自动应用**（仅 BIB/META/FN、全走批57安全闸；`--no-llm-fulltext-apply` 关；`--llm-fulltext-max-chars N` 默认 40000、0 = 不限）；两壳「设置」页新增「API 核查字符上限」「全文核查结果自动应用」两栏，GUI↔CLI 映射见下。

**第 288 批（B-288，任务书 v2）**：任务书文首新增「任务卡」（`slcn/taskcard.py`）——含与
`params["fingerprint"]` **无关**的独立 `TASK-ID`（`<KIND>-<Author>-<8 hex>`；sha256 覆盖源稿
sha256 / 引擎版本 / 规则集 / 附一 schema / kind / 语种 / 核实范围；文献任务另计范围内的 Bib 条目与任务书规范，`--verify-max`、范围内条目或规范变化时 ID 改变）、
5 条角色铁律、格式硬要求摘要、由 `proofcheck.RULES` **现生成**的 29 条免报清单（`slcn/ruleset.py`，
`RULESET_ID=proof29+fmt11+v1`）与合成脱敏正反例（卡 ≤60 行，zh/en 双语）。正文按
「`## 卷 A 文献核实` / `## 卷 B 全文核查` / `## 卷 C 元数据与脚注`」三卷组织，每卷卷末给
「回填模板 / 自检清单 / 失败报告格式」；默认**单文件**，`--coop-split` 才另存
`<名>_文献核实_卷A/B/C.md` 并在 `_AI协同状态.json` 增 `taskbook_version` / `taskbook_task_id` /
`taskbook_volumes`（**只增键、schema 仍 1**，旧状态照常读）。`refmark.build()` 不传 `task_id` 时
输出与 v1 **逐字节相同**；`SPEC_MD` / `SOURCES_MD` / `FORMAT_MD` / `_ITEM10_COOP` 未改（直连 API
prompt 复用它们，仍不含任务卡）。附一 JSON schema、`--coop-replies` 契约与其余产物名不变。

**第 311 批（B-311/B-006，默认关）**：`--coop-slice N`（缺省/`0`=不分片；仅配合 `--coop-taskbook-only`）把卷 A 逐条清单按每片 N 条切成 `<名>_文献核实_分片{k}-{n}.md`（片头 `<!-- B311-SLICE k/n · TASK-ID … -->`、结尾 `B311-SLICE-END`），只在分片时给 `_AI协同状态.json` 增 `taskbook_slices`（`[{index,total,volume,path,first,last,keys}]`，唯一新增键、schema 仍 1；旧状态照常读）。**负数/非法文本由 argparse 在转换开始前退出 2，不创建输出目录（零写，第 2.3-E 批 P03-ISS-E1 修复后钉住；库调用方 `coop.normalize_slice_size` 仍对负数抛 ValueError）**。
第二段仍用 `--coop-replies`：缺片只提示（回填/并入口径不变）；片标记 TASK-ID/片号与本次不符的文件按串稿拒收，`parse_replies` 既有拒绝文案与语义不变。
默认路径零变化：不分片时任务书/状态/CLI 默认/argv 逐字节不变（两壳开关默认关）。

**第 2.2-E 批（P02E-2/E-1/E-2）：回填身份、备份与重跑边界**：任务书 v2 的 `TASK-ID` 与
`--coop-slice` 片标记（`B311-SLICE k/n`）是**串稿拒收依据**：回复自带 TASK-ID（片标记或任务卡同款
`**TASK-ID**：…`）且与本次任务书不符 → **整份回复拒收**（文献并入/低置信应用/附四全部不采用），
全部被拒时退出且产物不动；片标记 TASK-ID/片号与本次不符也按串稿拒收。
**旧回复 / 旧任务书没有 TASK-ID / 片标记**时，回复只按 `state.keys.bib` 白名单匹配，**同键 ≠ 同稿**
（另一篇稿子的同名键也能通过），需人工确认来源——工具无法证明「这条回复是给这篇稿子的」。
`reference.bib.ai前` / `<名>.tex.ai前` 各自只代表「**本次之前**」：`--coop-apply` 的文献/`.tex` 应用器在
既有 `.ai前` 时**不覆盖**回滚点（与通道②/`apply_fulltext_suggestions` 同口径），可用
`coop.restore_bib_backup()` / `restore_tex_backup()` 复原到并回/应用**之前**的原件。
指纹不符、人工元数据 sha256 不符、已交付后重跑 → **exit 2**；第二段失败保留任务书/回填/状态/暂存产物，
绝不覆盖暂存目录或交付产物。

**第 2.3-E 批（P03 R01/R03）给外壳的接口：三卷/分片 CLI 与第二段回填检查输出（接口口径，不写实现）**：

- **CLI（只第一段有意义；默认零新 flag）**：`--coop-split`（默认关）把任务书另存为
  `<名>_文献核实_卷A/B/C.md`；`--coop-slice N`（缺省/`0`=不分片；正整数）把**卷 A** 的逐条清单按每片 N 条切成
  `<名>_文献核实_分片{k}-{n}.md`；两者可同用。**负数/非法文本由 argparse 在转换开始前退出 2，不创建输出目录
  （零写）**：`--coop-slice -1` → stderr `convert.py: error: argument --coop-slice: --coop-slice 不能为负（0=不分片）：-1`
  （退出码 2；`out` 目录不存在或为空）。不传/`0` 时任务书、`_AI协同状态.json`、argv 与 P02 逐字节兼容，且
  产出目录里**不出现**`_文献核实_卷*.md` / `_文献核实_分片*.md`；第一段 stdout 也不出现「任务书分片」。
- **state 字段（schema 仍 1；只在真值时出现，旧状态缺键照旧读）**：`taskbook_version`（int）、
  `taskbook_task_id`（str）、`taskbook_volumes`（卷 A/B/C 的 **3 个绝对路径**）、
  `taskbook_slices`（`[{index,total,volume,path,first,last,keys}]`；`volume` 恒为 `"A"`，`path` 绝对，
  `first`/`last`/`keys` 为该片在卷 A 逐条清单里的区间与键）。外壳对缺失键显示
  「旧状态未记录（按旧行为处理）」，不报错、不猜、不写回。
- **第一段 stdout 契约行（外壳原样展示，不得改写）**：`⑬ AI 协同初排·第一段（已暂停，等待回填）`、
  `   暂存目录：<abs>`、`   核实任务书：<文件名>（含「初排低置信项」N 项）`、`   状态文件：_AI协同状态.json`、
  `   最终交付目录本次**未写**；把任务书交给任意 chat 模型，回填后运行 --coop-replies <文件或目录> 继续。`；
  分片时 **⑪ 段末**（`核实任务书` 行之后、`⑬` 之前）额外一行 `   任务书分片：每片 ≤ N 条，共 n 片（<首片文件名> 起）`；
  `--coop-split` 本身**不新增 stdout 行**（卷文件在暂存目录，路径只进 `state.taskbook_volumes`）。分片自检异常时打
  `   ⚠ 分片自检：<原因>`（缺文件/编号不连续/片标记与文件名不符等，**只提示不阻断**）。最后一行恒为
  `暂存目录：<abs>`。
- **第二段 stdout 契约行（回填检查；外壳原样交给用户）**：`   回填来源：n 个文本 / m 个路径（多路径按命令行顺序；
  目录内按文件名排序；同一路径去重）`；`   文献字段：解析到 N 条，拒绝 M 条，未回填 K 条`；`   低置信项：…`；
  分片缺片 `   ⚠ 分片：第 k/n 片未收到任何回填（本片 c 条）`（多片缺用「；」连接，**只提示，照常交付**）；
  串错片 `   ⚠ 分片：<文件> 标为第 k 片，但含第 j 片的键：…`（**只提示不拒收**）；
  `   ⚠ 回填拒收：<文件>（<原因>）`（整份回复 TASK-ID 与本次不符）；
  `   ⚠ 分片拒收：<文件>（<原因>）`（片标记 TASK-ID/片号与本次分片清单不符）。全部回复被拒 → **退出 2**
  （stderr `❌ 回填文本都因分片标记被拒收（可能拿错了任务书）；未改任何产物。`，state/暂存/交付零变化）。
- **成功交付与清理**：交付成功 stdout 打 `  暂存目录已清理：<abs>`，随后 `完成。产物目录：<最终目录>`；
  **此时暂存目录与 `_AI协同状态.json` 已消失**（外壳应显示「已交付」，不得再读 state 推断阶段）。
  清理失败只打 `  ⚠ 暂存目录未清理（保留）：<abs>`，**交付仍成功**。
- **兼容**：旧 state（无 `taskbook_task_id` / `taskbook_slices`）第二段行为与接入前一致（只按
  `state.keys.bib` 白名单匹配、无分片告警）；`--coop-split` / `--coop-slice` 不改变默认单文件任务书路径、
  既有交付产物名与 P02 默认输出。回归钉在 `tests/test_pkg_p03_taskbook_modes.py`（新）与
  `tests/test_b311_slices.py` / `tests/test_b288_taskcard.py`。

**核实范围（第 128 条，2026-10-18）**：`--verify-refs` 的默认口径是「**只核正文引用到的
条目**」——⑪ 跑前会在 stdout 打一行
`源 bib N 条；正文引用 M 条 → 本次核实 M 条（跳过 N-M 条未引用）`；
任务书逐条清单、`--search-refs` 检索与 AI 预跑都只覆盖这 M 条；转换产物（`.tex` /
`reference.bib`）不受影响（不加新参数时逐字节不变）。全量核实用 `--verify-all-refs`
（越上限用 `--verify-max` 调，`0` = 不限）；`--verify-plan` 只算账退出 0。
口径细节见 `docs/GUIDE.md` §3.10，回归见 `tests/test_verify_scope.py`。

**先查编辑部引用库（第 129 条，2026-10-18）**：执行核实时，⑪ 先查编辑部自己的引用库
（私有笔记仓 `bib_db/bibliography.jsonl`；来源 = 往期已出版期的成品 bib）。**安全命中**
（DOI 精确命中已核实记录；或题名高置信 + 第一作者姓/年份相容 + `verified=true`）的键
**不调检索 API、不调 AI**，且**不改 `reference.bib`**；库版本与稿件条目的字段差异只写进
任务书「五、库内已核实（无需再查）」，由编辑裁决。**key 命中只算候选**（BibTeX key 多为
per-paper），仍走检索/AI；库内未核实/低置信同样只算候选。跑前 stdout 多一行
`引用库：命中 X 条已核实（跳过检索+AI）、候选 Y、未命中 Z（库 n 条，<path>）`；
`--verify-plan` 的预计检索/AI 次数按**扣减后**的条数算；任务书「六、合并记录」把
「库内命中（未调 AI）」与「正文未引用（范围外）」分开统计。默认口径 = 执行核实且默认库
存在时**自动启用**（笔记仓/库不存在时静默跳过）；`--bibdb` 显式启用（库缺失只告警，
不中断出稿）、`--bibdb-path` 指定库文件、`--no-bibdb` 显式关（输出与接入前逐字节相同）。
普通初排默认对安全命中应用库值，可替换生成稿中已有字段。库的 schema/来源口径/种子导入见笔记仓
`bib_db/README.md`；用法见 `docs/GUIDE.md` §3.10；回归见 `tests/test_bibdb_verify.py`。

**产物**（`<out>/<Author_Name>/`）：

```text
<Author_Name>.tex            初排稿
<Author_Name>.pdf            --compile 才有
reference.bib                参考文献（勾了 AI 并回时**已被机器改过**）
reference.bib.ai前           本次合并**之前**的那一份（回滚用；重跑会覆盖）
SLCN-MIX.sty / SLEN.sty      与 --sty 一致
original/                    源稿归档副本（只读副本，不是原件）
<Name>_文献核实.md           任务书（含「六、合并记录」；两段式第一段 / CLI --verify-refs 才生成，第 62 批起普通初排默认不生成）
<Name>_AI全文复核.md        全文复核报告（--llm-fulltext 才有；不落正文全文；第63批起默认自动应用 BIB/META/FN，报告照常生成）
<Name>_回读校验报告.md       并入后自检（结论一行同时打在 stdout）
<Name>_参考文献核对.txt      离线核对（缺哪些字段 / 引用对不对得上）
<Name>.log                   xelatex 日志（**故意不删**）
```

## 三、入口 2：`checkbib.py`（文献回读校验 / 并回）

> GUI（第 62 批）：页顶标题「**回读/比对报告查看器（高级：手动并回，离线）**」，侧栏短名仍「文献回读校验」；
> 本页不生成任务书，体检/粘贴预览/并回/入藏引用库/重新编译该篇等能力全部保留；CLI 与本页调用方式未变。

```bash
python3 checkbib.py --returned <交回.bib> [--original <原件.bib>] [--tex <正文.tex>] [--out <报告.md | 目录>]
# --out 填**已存在的目录**时，报告按默认文件名（<交回文件基名>_回读校验报告.md）放进该目录
python3 checkbib.py --returned <交回.bib> --merge-into <产物 reference.bib>
pbpaste | python3 checkbib.py --returned-stdin --merge-into <产物 reference.bib>   # 粘贴模式
```

**退出码**（三种模式含义不同，口径与判据见 `docs/RULES.md` §四.6）：
体检 `0` 无问题 / `1` 有问题 / `2` 用法或 IO 错误；
并回 `0` **未改动** / `1` 已并入 ≥1 条 / `2` 用法或 IO 错误；
列表（`--list-keys`）`0` 打印了 / `2` 出错。`--version` 同 `convert.py`。

## 三·五、AI 工作流子命令：`convert.py --ai-workflow`（两段式之外的按类别工作流）

第 20261117 批（C）。**不是新的入口文件**：入口表在 `Engine/engine_main.py`、Windows 侧
`tools/build_win_sidecar.ps1`、外壳 `engine_bridge.ENTRIES` 三处互相钉死，所以这 7 个操作挂在
`convert.py` 上；`--ai-workflow` 必须在 argparse **之前**被识别（`--source` 是 `required=True`），
命中即整段转交给 `slcn/ai_workflow_cli.py`，**普通初排路径一行都不变**。

```bash
python3 convert.py --ai-workflow --work-dir <工作区> prepare  --target-bib <目标.bib> [--tex <正文.tex>]         [--source <源稿>] [--stem <名>] [--execute cat,...] [--adopt cat,...] [--text] [--json]
python3 convert.py --ai-workflow --work-dir <工作区> request  [--taskbook <任务书.md>] [--taskbook-sha256 <SHA256>] [--reply-out <存哪>] [--timeout S]
python3 convert.py --ai-workflow --work-dir <工作区> import    (--reply <结果文件> | --stdin) [--task-id ID]
python3 convert.py --ai-workflow --work-dir <工作区> preview  [--reply <结果文件>] [--adopt cat,...]
python3 convert.py --ai-workflow --work-dir <工作区> apply     --preview-id <pv-…> [--confirm-from <候选文件>]
python3 convert.py --ai-workflow --work-dir <工作区> undo
python3 convert.py --ai-workflow --work-dir <工作区> status
```

`request` 可用 `--taskbook-sha256` 绑定本次确认的任务书。摘要按解码后文本的 UTF-8 字节计算，格式无效或不匹配时在调用 API 前拒绝。

| 操作 | 写什么 | 绝不做什么 |
|---|---|---|
| `prepare` | 工作区 + 任务书 + `.aiw/state.json`（`schema_version` + 冻结输入指纹） | 不写目标 bib、不联网、零上传 |
| `request` | 本机保存模型原文 → 进入与 Chat **同一条**解析 | 不自动采纳、失败不无限重试 |
| `import` | 解析结果（bib 块 / 结构化建议）+ 覆盖状态 | 不写目标；TASK-ID 不符则**整份拒收** |
| `preview` | `<stem>_AI候选.bib/.tex` + `preview_id` + 阻断原因 | 阻断时**不产候选文件**；不写目标 |
| `apply` | 先 `<目标>.ai前` 备份，再**原子替换**目标；记 `undo_id` | 指纹不符 / 预览过期 / 有阻断 → 拒绝写 |
| `status` | 只读：阶段、TASK-ID、计数、阻断项、`next` | 只读查询，没有任务也返回 0 |
| `undo` | 目标回到 `.ai前`（仅当应用后目标没被再改过） | 不覆盖用户后续编辑 |

- **类别**：`bib_verify`（文献核实）/ `typeset`（初排检查）/ `text`（文字纠错）。执行范围与采纳范围
  是**两组独立参数**（`--execute` / `--adopt`）；缺省 `bib_verify`、`typeset` 执行且采纳，
  **`text` 两端都默认关**（DESIGN §4）。`--text` = 把 `text` 加进执行范围。
- **文字纠错的基线**：`prepare --tex` 会把正文路径与指纹冻结进状态；`preview` 按同一份正文
  （指纹不符则**只报告不采纳**）算候选，写 `<stem>_AI候选.tex`。**源稿与正文永不回写**——
  候选只在工作区，是否落到交付件由调用方决定。
- **退出码**：`0` 成功 / `2` 失败（用法、IO、指纹不符、预览过期、有阻断项、TASK-ID 不符）。
  `status` 例外：**没有任务也是 0**（那是有效答复，不是失败）。
- **API Key**：只从环境（`SLCN_LLM_*`，由外壳 `env_for_run(api=…)` 注入），**永不进 argv / 任务书 / 状态 / 日志**。
- **状态文件**：`.aiw/state.json`（旧工作区的根目录 `_AI工作流状态.json` 仍可只读兼容），`schema_version = "slcn.ai_workflow/1"`；版本不认 → 当作没有状态
  （不猜旧格式）。写入一律 `<path>.tmp-aiwf` + `os.replace` 原子替换。
- **候选身份**：`status` 的 `candidate_bib_sha256` 来自引擎登记的当前预览摘要，不现场读取候选文件重算。外壳须用该摘要核验候选或对比副本，不能把现场文件的自算摘要当作已登记身份。
- **冲突表达式显示**：冲突保留原有逻辑键与裁决值；引擎可选下发 `expressions: {original, reply}` 字符串以区分 Bib 宏/拼接与字面量，外壳仅原样显示该元数据、不解析或推断语义；缺失或无效时回退显示逻辑值，引擎始终是语义权威。
- **任务书身份**：`TASK-ID`（`AIW-` + 12 位）+ 源 bib 指纹 + 引用键 + 规则版本 + 稳定 `item_id`；
  外来 TASK-ID 的回复整份拒收，不按 key 相似度猜。
- **报告口径**：「引用闭合」「AI 核实完成」「能编译」**三行分开**；前两行都不代表能编译。
- 外壳：`sources-flet` 的引擎桥同名函数带 `ai_` 前缀（`ai_prepare_call` … ），因为 `ui/normalize.py`
  已占用裸名 `preview_call`。页面（`ui/bib_ai_assist.py`）只调桥、只显示结构化结果。

## 四、入口 3：`mergepdf.py`（合并一期的 PDF，第 88 条）

```bash
python3 mergepdf.py --folder "<期目录>" [--out <合并.pdf>] [--nest-outlines] [--editors-page] [--back-cover]
```

- **`--folder` 指的是「期目录」**（里面有 `扉页.pdf`、`000 …/`、`01 作者/` …），
  **不是**单篇稿件的目录。默认写成 `<期目录>/合并<时间戳>.pdf`（时间戳格式与 mac 外壳一致）。
- **合并顺序**：扉页 → 编委页（可选）→ `000…/Chinese Content.pdf` → `000…/contents.pdf` →
  各篇文章（按 `NN` 序号）→ 封底（可选）。**缺文件不会中断**，只在 stdout 打 `⚠ …没找到`。
- `--nest-outlines`：各篇 PDF 自带的**小节书签**挂到该篇文章的书签之下；
  **默认平铺在顶层**（与原版 PyPDF2 的行为一致，mac 外壳默认也是这个）。
- **编委页 / 封底只并页面、不导入它们自带的大纲**：实测编委页文件里留着一个陈旧书签叫
  「Chinese Content」，导进来会出现两个同名书签指向不同页。识别**只看文件名**
  （这些页是印刷厂曲线化过的，没有文字层）：编委页 `编委页.pdf` → `cneditor*` → `扉页2.pdf` →
  名字含「编委」；封底 `cover+bottom*` → 名字同时含 `cover` 与 `bottom`。
  工具箱自己生成的 `合并*.pdf` **一律排除**，不会被当成候选。
- **退出码**：`0` 合并成功（可能带 `⚠` 警告）；`2` 期目录不存在 / 写不出去 /
  输出路径与本次要读入的输入 PDF 是同一个文件。
- **最后一行**：`完成。合并文件：<绝对路径>（共 N 页）` —— 外壳靠它拿产物路径与页数。
- 逻辑在 `slcn/pdfmerge.py`。**两个外壳都已改调它**（第 99 条）：
  mac 侧原来的 `PDFMerger.swift` / `ExtraPages.swift` / `EditorsPage.swift` **已删除**，
  （旧壳已删，历史）`sources-mac/Features/MergeFeature.swift` 当年只剩「拼参数 + 转发 + 解析 `--detect` 的预览」。
  切换前两条路（Swift + PDFKit 那条与引擎这条）的输出已用真实成品期目录**逐条比对过**
  （176 页、102 条大纲、层级/名字/页码全同，见 `tests/test_pdfmerge.py` 的 (f) 组）。
- **`--detect`**：只探测不合并，输出「会插哪一份编委页/封底页、扉页页数」的 JSON ——
  界面运行前的预览用它，**别在界面里自己扫文件**（否则会出现"预览说找到 A、合并时插了 B"）。

### 写出安全与「输出=输入」拒绝（P04）

- **产物是原子写出的**：`Merger.write()` 先在同目录写固定名临时文件
  `<产物>.tmp-merge`（完整写 + `flush` + `fsync` + `close`），再 `os.replace()` 原子替换目标。
  **绝不直接截断目标**：写盘中途失败（磁盘满/权限/进程被杀）时旧成品逐字节不变，
  目标原本不存在就仍然不存在；失败会删临时文件，正常结束后目标旁没有残留。
  崩溃留下的 `<产物>.tmp-merge` 下次写出时会先清掉，因此最多一份，也不会被
  「合并*.pdf」扫描当成成品（临时名不以 `.pdf` 结尾、前缀也不是「合并」）。
- **输出路径不能是本次要读入的任一输入 PDF**（含 `--editors-page` / `--back-cover`
  检测挑选过的候选页）：命中时**一个字节都不写**，抛中文可读原因（含文件名与绝对路径），
  CLI 上是 `❌ 合并失败：…` + 退出码 `2`。比较用 `samefile` / `realpath` 归一化，
  中文/空格路径、相对路径、符号链接都绕不过；损坏/打不开的输入也在保护范围内
  （登记发生在打开文件之前）。重名文章的识别规则不变（`resolve_article_pdf` 先精确后宽松），
  不新增去重；不同目录里的同名文章仍是两篇。
- **反馈不静默**：缺件进 `missing`（`扉页.pdf`、`contents.pdf`、`NN 作者/作者.pdf`），
  损坏/处理失败进 `warnings` 并带**实际文件名与异常原因**；合并继续，不会 fail-closed。
  历史 `合并*.pdf` 只读、不扫描、不参与候选识别。
- 回归在 `Engine/tests/test_pkg_p04_atomic_merge.py`：正常替换、写一半失败、
  `os.replace` 失败、残留清理、身份拒绝（中文/空格、相对、符号链接、损坏输入、
  检测候选）、顺序/页数/书签与 nest 语义、缺件与损坏反馈、旧版读取语义。

## 五、入口 4–9：期目录级的动作、一校核查、检查tex信息、生成目录与引用库（第 91、92、94、132 条）

```bash
python3 cleantemp.py   --folder "<期目录>" [--dry-run] [--trash]
python3 cleantemp.py   --folder "<期目录>" --restore "<.toolbox-trash/<目录名>-<时间戳> 目录>"
python3 cleantemp.py   --folder "<目录>" --mode delivery|workspace [--dry-run] [--delete]
python3 cleantemp.py   --folder "<期目录>" --mode daily [--dry-run] [--json]
python3 cleantemp.py   --folder "<期目录>" --restore "<.toolbox-trash/<目录名>-<operationId> 目录>" [--json]
python3 cleantemp.py   --folder "<期目录>" --empty-trash
python3 compileall.py  --folder "<期目录>" [--only 01,03] [--dry-run]
python3 proofcheck.py  --tex "<初排稿.tex>" [--lang zh|en] [--out <报告.md>] [--fix]
python3 templatecheck.py --input "<产品目录|初排稿.tex>" [--out <报告.md>] [--template <名称|.sty 路径>]
python3 infocheck.py   --folder "<期目录>" [--out-dir <目录>]
python3 infocheck.py   --folder "<期目录>" --preview   # 界面用：检查结果 JSON（不写任何文件）
python3 infocheck.py   --folder "<期目录>" --source-request   # 从 stdin 读取单篇源稿操作 JSON
python3 toc.py         --report "<信息检查.txt>" [--template <期目录>] [--settings <目录设置.json>]
python3 toc.py         --report "<信息检查.txt>" --preview     # 界面用：篇目清单 + 模板来源（JSON）
python3 toc.py         --report "<信息检查.txt>" [--place] [--compile] [--result-json <结果.json>]
                       # 一键最终交付：落位固定名 → 字体检查 → xelatex ×2 → 自动单页适配（逐份）
python3 toc.py         --report "<信息检查.txt>" --candidate [--settings <目录设置.json>]
python3 toc.py         --report "<信息检查.txt>" --adopt-candidate "<candidateId>" [--settings <目录设置.json>]
                       # GUI 的目录调用均附加 --source-fields，以本期源稿为准
python3 bibdb.py       <子命令> [参数…]   # 编辑部引用库（子命令见下）
```

| 入口 | 干什么 | 退出码 | 最后一行（外壳靠它拿结果） |
|---|---|---|---|
| `cleantemp.py` | 递归处理 LaTeX 编译中间文件（`.aux .bbl .bcf .blg .out .run.xml .synctex.gz` + `.DS_Store`）；**不删** `.tex/.pdf/.sty/.bib/.log`；**且永不进入 `original/`**（作者来稿目录，红线只读）。aux 模式：**默认直接删**（老行为，mac 外壳走这条）；`--trash` 移入 `<目录>/.toolbox-trash/<目录名>-<时间戳>/`；`--restore <回收目录>` 搬回（**原位置已有同名文件则跳过、不覆盖**；**旧 v1/v2 manifest 兼容；所有 `--restore` 入口（含旧清单）统一安全预检，坏清单/越界/链接 → rc2 零写入**）。**B-211 起**另有 `--mode delivery`（交付收尾：先预检 `\includegraphics/\input/\include/\addbibresource/\bibliography` 引用闭包，缺失 → **整体拒绝、零写入**；白名单 `*.tex/*.pdf/*.bib/*.sty/*.cls`、闭包文件与目录、`original/` 系、`*交付清单*.md`；清 aux 全套/`.ai前/.log/*.bak/*_AI*/_文献核实/_回读校验报告/_参考文献核对/_一校核查/_原稿.pdf/_待核/`；未识别保留 + warning）与 `--mode workspace`（每期顶层 `合并*.pdf` 只留最新、固定名 `合并.pdf` 不删、解析不出时间保守保留；递归清 `信息检查*/ *.bak/*.coop-bak-*/ *_待核/ .DS_Store`；`000*/contents.*/Chinese Content.*/扉页*/编委*/封底*` 永不删）；两模式默认移入回收站（manifest schema=3：文件条目带搬入前内容 sha256、目录条目无摘要），`--delete` 永久删；**CLEANUP-R07 起**所有新写批次 schema=3，`--restore` 先做**版本闸 + 内容摘要闸**（未知 `schema` 值整批拒绝、schema=3 文件摘要不符/缺 sha 整批拒绝、旧 v1/v2 允许恢复但告警 `RESTORE_UNVERIFIED`），失败一律 rc2 零搬运；`--empty-trash` 清空回收站（B-281 起：清空后若 `.toolbox-trash/` 已空，该目录本身也一并删除；目录非空/权限失败时静默保留；**CLEANUP-R07 起**含未知清单版本（`schema` 非 1/2/3）的回收目录保守保留并告警、不计入清空数，dry-run 同样识别。契约行**逐字不变**，删目录的提示行 `已删除空的回收站目录：.toolbox-trash` 只会出现在契约行之前的 stdout） | `0` 成功；`2` 目录/预检错误（错误在 stderr，预检失败零写入） | aux：`完成。已删除 N 个临时文件（目录：…）`／`完成。已移入回收目录 N 个临时文件（回收目录：…）`／`完成。已恢复 N 个文件（目录：…）`；delivery/workspace：`完成。已移入回收目录 N 项（回收目录：…）`（dry-run「将移入」）／`--delete`：`完成。已删除 N 项（目录：…）`；empty-trash：`完成。已清空回收站 N 个回收目录（目录：…）` |
| `cleantemp.py --mode daily` | **清理页/日常清理的唯一入口**（B-3xx）：`scan_daily()` 统一候选（编译辅助 / 编译 log / 有来源 bbl / 有同名 tex 的 out / 工作区与 Bib 时间戳备份 / 根时间戳 tex / `目录结果.json` / 旧信息检查报告组），**引用闭包优先保护、无法证明可再生一律保留**；扫描只读；默认移入 `.toolbox-trash/<目录名>-<operationId>/`（manifest schema=3、`kind="daily"`、逐项 `planned/moving/moved`；`file` 条目在搬移前带上内容 `sha256`），`--restore` 撤销；拒绝 `--trash/--delete/--empty-trash/--all-reports`；`SIGTERM` 中断可恢复；所有 `--restore`（daily 与旧 v1/v2 批次）统一预检与恢复账本（版本闸 + 内容摘要闸），坏清单/越界/链接/摘要不符 → `preflight_failed` rc2 零写入，重试计 `alreadyRestored`。判据见 `docs/RULES.md` §十三，用法见 `docs/GUIDE.md` §3.12 | `0` = `status=success` 或 `empty`；`2` = `preflight_failed` / `partial` / `cancelled`（均 `ok=false`；预检失败零写入） | `--json` 时 stdout 最后一行 JSON（旧字段 + `operationId/status/kept`，见下节契约）；人读契约行：`完成。已回收 N 项（回收目录：…）` / `完成。没有可清理的临时文件（目录：…）` / 恢复 `完成。已恢复 N 个文件（目录：…）`（dry-run 用「将回收 / 将恢复」） |
| `compileall.py` | 对每个 `NN 作者/` 子目录跑 `xelatex → biber -l=zh_pinyin → xelatex → xelatex`；跳过 `000 目录`；某篇失败**只停那一篇**并回显 `.log` 里的 `!` 摘要；**B-377 起排序 locale 未生效也按该篇失败**（共用 `convert_compile.compile_pdf` 的 `.blg` 四态守卫，判据在 `slcn/sortlocale.py`，见 §二「biber 排序 locale 守卫」） | `0` 全成功；`1` 有失败；`2` 用法/目录错误 | `完成。编译 N 篇（成功 X / 失败 Y）（目录：…）` |
| `proofcheck.py` | **一校核查**：按《排校手册》《流程化经验书》逐条核查初排稿（29 条规则，见 `docs/PROOF_RULES.md`）；**默认只报不改**：报告只列需人工判断的命中，可自动改项由初排通道默认处理（`--fix` 可补写新文件） | `0` 无命中；`1` 有命中（正常）；`2` 用法/文件错误 | `完成。一校核查：命中 N 处（可自动改 M 处）（报告：…）` |
| `templatecheck.py` | **模板合规校验（report-only MVP，B-002）**：核查产品目录或初排稿的 8 条模板/初排规范（T1–T8，见 `docs/TEMPLATE_RULES.md`）；**只报不改，无 `--fix`**；不注册 App/GUI/打包入口（`--self-test` 走内建夹具） | `0` 无 FAIL；`1` ≥1 FAIL；`2` 用法/输入/写报告错误 | `完成。模板合规：PASS p / FAIL f / SKIP s（报告：…）` |
| `infocheck.py` | **检查tex信息**：汇总各篇 tex 里的卷期年/页码/题目/作者/字号/行距 + PDF 实际页数；`--preview` 只输出检查结果 JSON（篇目 + `inconsistencies`），**不落任何文件** | `0` 成功（或 preview 成功）；`2` 用法/目录错误 | `完成。检查 N 篇（有 tex X / 有 pdf Y；不一致 Z 项）（报告：…）` |
| `toc.py`（旧模板生成路线） | **生成目录**：读 `infocheck` 的报告产出中英文目录 .tex（模板继承上一期成品）；`--preview` 只输出篇目清单与模板来源的 JSON（给界面用，不写文件）。**B-226 起支持一键最终交付**（默认仍只生成 tex，向后兼容）：`--place` 生成后**落位固定名**（缺 `000*` 时**自动创建** `000 Table of Contents`）→ `000*/Chinese Content.tex`／`contents.tex`（覆盖旧成品；根下带时间戳的 tex 保留供下一期继承）；`--compile` 落位后先做 **Windows 字体前置检查**（SimSun/SimHei/KaiTi，缺字体 **rc=2**、**绝不静默换字体**）→ `xelatex ×2` → **自动单页适配**（B-375 round2：逐份目录只在页数 > 1 时适配，1 页不重编、不改宏；解析当前 `\vdistance` 基准值，先试下限允许的最大压缩量，仍 > 1 页立即失败，否则二分最小通过量（收敛 3pt、≤6 次二分、总编译 ≤8 次）；下限中文 −3pt / 英文 −6pt；成功写最小通过值并复核 1 页，失败恢复原文、rc=2 并回滚 `000*`；`--compile` 隐含 `--place`）；`--result-json <路径>` 写 GUI 用的结构化结果：`templateSource`（`本期成品`/`上一期`/`内置模板`/`显式指定`）、`templateNote`、`tocDir`、`placed{zhTex,zhPdf,enTex,enPdf}`、`compiled`、`pages{zh,en}`、`column{enabled,title}`、`manualEdits[{kind,article,note}]`、`warnings`；**批 115 起 additive 增 `articles{total,inToc}`**（篇目计数，旧字段一个不动）；**B-375 起 `inToc` = 目录实际列出的篇数（恒等于 `total`：专栏勾选只改 ~~~~ 栏目标记、不删条目）**，`--compile` 成功时 additive 增 `singlePageFit`（每份真实编译落位的目录：`pagesBefore`/`pagesAfter`/`gaps`/`oldMacro`/`newMacro`/`applied`/`attempts`/`totalShrinkPt`/`perGapShrinkPt`；纯 tex 与 `--preview` 不出现）；`--preview` 另增 `columnValidationError`（人话缺项，空串 = 可生成）与 `templateSource`（模板来源口径，与正式生成一致；均 B-375）。落位/编译/单页适配/字体检查的唯一实现在 `slcn/tocdelivery.py` 的 `deliver()`（旧模板路线由 `toc.py --compile` 调用；独立候选走 `slcn/tocflow.py`）。**失败回滚（B-375）**：落位前把 `000*` 整棵快照到 `<期目录>/.toolbox-tmp/toc-backup-*`；本次落位/编译/EN 阶段任何失败（含未预期异常）都按快照恢复 —— rc2 后 `000*` 的文件集合与每个文件内容 SHA 与本轮开始前完全一致（不会出现「新 tex + 旧 pdf」的半成品），成功路径删除备份、不留残留。模板优先级：本期成品 → 显式 `--template` → 上一期 → 内置。内置模板来源与升级：源头是 `Engine/tests/fixtures/content_templates.json`（旧 Swift 源已删，历史），由 `Engine/tools/gen_content_templates.py` 生成 `Engine/slcn/content_templates.py`（生成物禁手改）；**2026-10-27 起内置中文模板 = 2026 年第 3 期(88) 版式**（B-231 ③-A，用户批准）；**B-243 起内置英文模板 = 同期(88) 英文版式**（用户 2026-10-27 定序），仍是最后兜底、每期按需人工微调，**不是版式标准**；`Engine/tests/test_infocheck_toc.py` 的 `(n1)(n2)` 常驻校验 JSON 夹具↔py 逐字节一致（要改模板只改夹具再重生成）。**显式不做**（B-231 ③-B，用户 2026-10-27 **不批**）：回退到内置模板时不改 `rc`（仍 0）、不 fail-hard、不报错，唯一后续待定项是用 `--check` 在报告期做显式告警。决策见 notes 仓 `drafts/b231-card.md` 与 `drafts/specs/b231-template-hardening.md` §2③。⚠️ **先校验"这确实是一份检查报告"**：解析出 0 篇、或解析出的篇目对不上期目录里的真实稿件子目录（如把某篇 \`.tex\` 复制成 \`.txt\` 当报告）就退出 2、**一个文件都不写** —— 从前喂错文件（如某篇 `.tex`）会静默产出两份「第 ? 卷，第 ? 期」的空目录并退出 0，而产物落在**报告所在目录**（真跑时就是作者目录） | `0` 两份都生成（或 preview 成功）；`1` 两份已生成但有需人工核对项（只生成了一份 / 报告不在期目录里导致「总第 ? 期」无法确定）；`2` 用法/文件错误、报告不可用、或**栏目设置不完整**（选了专栏/专辑但四项未填全；不写任何文件、不写结果 JSON；B-375） | `完成。生成目录 N 份（<目录>）` |
| `bibdb.py` | **编辑部引用库**（第 132 条；两个平台的「引用库」5 页全调它）：`init` 建库；`import-bib` / `import-dir` 导入 `.bib` 或整期成品；`query` 查库（`--json` 给界面）；**B-259 增补** `query-advanced` 高级检索（11 字段 × contains/prefix/exact/fuzzy、年份表达式、排序/分页/why-hit；**只读**，旧三模式零改动）；`stats` 概况；`lint` 体检；`rehash` 规范化规则升级后重算 `content_sha256`（B-126；默认 dry-run、`--apply` 才写）；`conflicts` 列冲突条目（B-127；只读，GUI 待裁决页数据源）；`resolve` 记录冲突裁决（keep / defer / adopt / **replace**；写前可选 `--expect-db-sha256` + `--backup DIR`；`--adopt-all-pending` 一键全部采用）；`restore --backup` 从备份整库恢复（不 reopen；**CLI 保留向后兼容，B-190 起 GUI 不再调用/不再有备份入口**）；`normalize` / `normalize-authors` / `normalize-editors` 是 B1/B2/B3 规范化（**默认 dry-run，`--apply` 才写库**，写库前须 `--backup`）；**B-188 增补**：`edit`（通用条目编辑，可 `--new-key`，旧 key 自动进 aliases）、`merge-records`（合并 2+ 条重复记录）、`suggest-field-fixes`（只读：缺字段归位候选）；**B-190 起 `edit`/`merge-records` 的 `--backup` 改可选**（不传 = 不写备份文件；GUI 改用 git 版本层，最后写库仍是同一套 sha 闸 + 原子写 + 写后复核）；`lint --with-records` 给全量受影响 key。库默认在私有笔记仓 `bib_db/bibliography.jsonl`，找不到笔记仓直接退出 2、绝不悄悄写到别处；`--db` 可显式指定。**新子命令/新参数全部是加法：不传时老行为与老 `--json` 键不变** | `0` 成功；`1` 有需人工处理项（如 `lint` 有问题、`resolve` 留下 defer）；`2` 用法/库错误、或找不到笔记仓 | 人读子命令打印小结；`--json` 时 **stdout 是 JSON**（外壳读 JSON、不解析文本） |

### `toc.py` 独立候选、采用与预览增量

GUI 的目录调用均附加 `--source-fields`，普通生成先创建双语 PDF 候选，显式确认采用后才替换正式目录。高级旧模板与仅 TeX 入口仍保留。前表中的模板继承、`singlePageFit` 和快照回滚均属于旧模板生成路线；CLI 不传 `--source-fields` 时保留旧接口行为。

**检查结果**：`infocheck.py --preview` 顶层含 `sourceFields: true`，每个 `articles[]` 在原始字段上增加以下字段。检查仍返回 0；缺项不等于检查执行失败，也不代表允许生成目录。

| 字段 | 含义 |
|---|---|
| `tocMissing` | 双语题名和署名的缺项键：`zhTitle`、`enTitle`、`zhAuthors`、`enAuthors`；作者按第一至第五角色检查配对 |
| `sourceMissing` | 卷、期、出版年份、起止页的缺失、无效或冲突提示；与 `tocMissing` 分开返回 |
| `displayTitle` / `displayAuthor` | 辨认篇目用的题名和首位作者，可为空；另一语种仅作显示回退 |
| `tocTitleZh` / `tocTitleEn` | 检查详情的目录题名文字，清理稿件断行及常用排版标记；缺项为空，不覆盖原始题名 |
| `metadataWarnings` | 次要元数据的简短中文提醒，无则 `[]`；不参与目录硬缺项判定 |
| `sourceSha256` | 同次读取的 TeX 原始 bytes 的 SHA-256 hex；缺文件为 `""` |

`inconsistencies` 仍只计卷期年及页数不一致。检查报告 txt、持久化 JSON 的既有字段与人读末行契约保留；上述预览增量不写入持久化 JSON。`ArticleInfo` 支持第四、第五作者的中英文字段，未取得的可选值仍按原规则省略。Python 返回的 `InfoReport.snapshot` 为本次 `''.join(output)`，`write=False` 时也有，且不写入原 JSON；`InfoReport.directory` 包含逐篇目录缺项、显示字段、提醒和源文件摘要。

**单篇源稿编辑**：`infocheck.py --folder <期目录> --source-request` 从 stdin 接收对象，stdout 返回单个 JSON。`folder` 是本期直接子目录的完整编号名称；只接受其中唯一的安全 TeX 文件。不能与 `--preview` 或 `--out-dir` 混用，成功退出 0，拒绝请求或写入失败退出 2，错误说明写 stderr。

| `action` | 请求字段（除 `action`、`folder` 外） | 返回字段与行为 |
|---|---|---|
| `inspect` | 无 | 只读返回 `path`、`sha256`、`fields[]`、`canRestore`，必要时含 `notice`；字段含 `key`、`label`、`value`、`group`、`kind`、`editable`、`reason`（只读原因）、`missing`（必填缺项或次要提醒） |
| `preview` | `sha256`、`changes`（宏名到编辑值的对象） | 只读返回 `diff[{label,before,after}]` 和 `confirmation` |
| `apply` | 同次预览的 `sha256`、`changes`、`confirmation` | 重新核对文件与确认内容，备份后写入；返回 `backup`、新 `sha256` |
| `restorePreview` | 当前 `sha256` | 只读返回上次修改的恢复对比与 `confirmation` |
| `restore` | 同次恢复预览的 `sha256`、`confirmation` | 核对源稿与备份后恢复上次修改，保留恢复前备份；返回 `backup`、新 `sha256` |

`group` 给出题名、作者顺位或其他稿件信息。`kind` 为 `title`（双语题名）、`name`、`affiliation`、`email`（第一至第五位已用作者）、`text`（摘要或关键词）或 `book`（所评书出版信息）。`affiliation` 每行一个单位，以 LF 分隔；其余为单行。`title` 和 `book` 接受受限的 TeX 标记（如 `\\`、`\emph{…}`、简单行内数学），其余只接受纯文本。保留模板外层字号，不自动翻译、补建宏或从手排目录回填。复杂或有歧义的字段只读；拒绝不安全路径、链接、文件变动、未知字段及不安全输入。写入或恢复成功后，调用方须废弃旧目录预览和候选，重新检查，并提醒用户重新编译稿件；写回本身不编译 PDF。

**严格源稿流程**：`toc.py --source-fields` 在内存中忽略 `entryOverrides`，不采用手排著录建议，不删除旧设置字段。预览返回 `sourceFields: true`，不返回兼容路线的 `metadataRows`；预览本身不表示源稿必填完整。生成前重新检查本期源稿，报告文本须与实时 `InfoReport.snapshot` 一致，双语题名、按位署名、卷期年和起止页须完整有效。候选生成与采用同时核对源稿指纹；源稿变化、报告过期或候选失效均拒绝交付，需重新检查并生成候选。次要元数据提醒不阻断。

**独立候选与显式采用**：`--candidate` 与 `--adopt-candidate <候选编号>` 互斥，且不能与 `--preview`、`--place`、`--compile` 或 `--template` 同用。候选以引擎内置自动排版生成双语 TeX/PDF，回执含 `candidateId`、`candidateDir`、`pages`、`adopted`、`backupDir`、`tocDir`；候选目录为 `<期目录>/.toolbox-tmp/toc-candidate-*`，阶段内不创建或替换正式 `000*`。成功退出 0；前置校验、编译或采用失败退出 2，候选编译失败可保留诊断文件。采用时重新核对候选、报告、设置和原件，先备份原有四个固定名文件，再替换；失败会尝试整体恢复，备份保留。`candidateId` 为不透明、一次性编号：生成新候选使旧编号失效，进入正式替换后即消费，失败回滚后也须重新生成。备份位于本期 `.toolbox-backups/toc-*`，包含原文件不存在的状态；四文件异常恢复不等于断电原子提交。采用回执与候选回执可通过 `--result-json` 写入本期 `.toolbox-tmp` 下非隐藏、独立的 `.json` 文件（生成候选不可使用 `目录结果.json`）；不指定时末行输出结果 JSON。`outputs{zhTex,enTex,zhPdf,enPdf}` 指向候选或采用后的正式四件套；采用前 `placed` 四值为空、`adopted=false`，采用后 `adopted=true`。`compiled=true`、`pages{zh,en}` 为实排页数，`maxPages` 由 `singlePageToc` 决定。该候选来源不使用旧模板继承。

**CLI 兼容预览与目录修正**：仅不带 `--source-fields` 的 `--preview` 返回 `metadataRows`，每行含 `name`、`page`、`zhTitle`、`enTitle`、`zhAuthors`、`enAuthors`、`missing` 与 `suggestions`。该路线保留 `目录设置.json` 中的 `entryOverrides`：以当前报告中唯一匹配的完整篇目文件夹名为键，支持四种纯文本覆盖，只改本次目录著录，不回写报告或源稿。仅在这条兼容路线中，预览、候选和旧模板生成使用这些修正；不接受空白值、未知字段、TeX 命令、换行或特殊定界符。`missing` 为缺项字段名列表，`suggestions` 为手排目录文本建议，不自动采用。GUI 不提供目录专用编辑或沿用建议入口。

两种预览均以 `hasExistingToc` 表示是否发现固定名 TeX/PDF，以 `protectedToc` 表示旧模板落位是否须保护原件；保护状态不授权覆盖。`templateSource`/`templateNote` 仅说明旧模板来源（本期成品 → 显式模板 → 上一期 → 内置），不代表自动排版候选使用旧版式。候选固定返回 `templateSource="内置模板"`、`templateNote="双语自动排版，不继承旧模板"`。

> **批 117（additive）**：`toc.py --result-json` 增 `outputs{zhTex,enTex,zhPdf,enPdf}`——`--place` 时指 `000 Table of Contents` 下固定名，text-only 时指期目录根下实际生成的时间戳文件（PDF 未编译为空串）；卷/期解析不到时 `warnings` 增一条「卷/期无法确定…」（退出码不变）。

### `compileall.py` 的编译报告契约（仅 CLI）

`compileall.py --folder "<期目录>" [--only 01,03]` 逐篇编译（`xelatex → biber -l=zh_pinyin → xelatex → xelatex`，跳过 `000` 目录），**只有命令行入口会生成 `<期目录>/编译报告.md`**：内容为一句结论 + 成功/失败计数 + 每篇失败的首条 `!` 行与对应 `.log` 路径；退出码 `0` 全成功、`1` 有失败、`2` 用法/目录错误；人读末行为 `完成。编译 N 篇（成功 X / 失败 Y）（目录：…）`。

本期 GUI 不使用编译报告：整期装配页的「刷新页码」走 `refreshpages.py` 的预览/确认契约，不创建 `编译报告.md`，也不删除历史上已生成的报告文件。旧版「编译后自动刷新页码」的勾选与报告展示/重试入口已移除；老用户配置里残留的开关值按原样忽略，不影响现有行为。

### `cleantemp.py --mode daily` 的 JSON / 批次契约（B-3xx，2026-11-07）

`--json` 时 stdout 只有最后一行 JSON（人类日志走 stderr），外壳读 JSON、不解析文本。

- **旧字段一个不动、顺序不变**：`ok / command / mode / dryRun / root / count / entryCount / entries / trashDir / restoreDir / failures / warnings / error`。
- **新增（daily 清理与恢复才输出，旧 mode 不出现）**：`operationId`（批次 id，`YYYY_MM_DD_HHMMSS-<8hex>`；dry-run / 空候选为空串）、
  `status`（`success|empty|partial|preflight_failed|cancelled`）、`kept`（`[{path,kind,reason}]`：按判据保留、未回收的文件及理由）。
- **恢复追加字段（`mode="restore"`，daily 与旧 v1/v2 批次都输出）**：`alreadyRestored`（本次按清单账本确认「早已恢复」的条数）、
  `skipped`（`[{path,reason}]`：目标冲突 / 回收区缺失等未恢复条目，相对 root 的 POSIX 路径）、
  `summary`（`{restored,alreadyRestored,skipped,failed}`）；`entries` 每项带 `status="restored"`。
  旧批次（v1/`files` 或 `mode≠daily` 的 v2）冲突/缺失仍按旧语义只进 `warnings`、rc0；daily 批次冲突/缺失 → `partial`、`ok=false`、rc2（可重试）。
- `count`：清理 `success/partial/cancelled` = 实际搬移成功数；恢复 = 本次实际恢复数（`alreadyRestored` 不计入）；`empty/preflight_failed` = 0；dry-run = 预测数。
- `entries`：`[{path,action}]`，`action ∈ move|restore`。日常清理的工作区条目附带 `type="dir"`、`kind`、`reason`、`fileCount`、`directoryCount`（不含工作区根）；Bib 时间戳备份附带 `kind="bib-timestamp-backup"` 和 `reason`。每个目录计一项。
- `previewId`：有候选的日常清理 dry-run 返回快照 ID。逐项执行必须同时提供 `--expect-preview ID --selection-stdin`；标准输入为 UTF-8 JSON 对象 `{"selected":["相对 POSIX 路径", ...]}`。所选单元必须唯一且属于完整预览；未知、重复、受保护、目录内子项或预览身份变化均在建批次前拒绝，`preflight_failed`、rc2、零搬移。显式空数组为 no-op，不建批次。省略选择参数的 CLI 与整期串行调用保留旧整批行为；交互清理页必须显式提交本次选择，不得回退整批。
- dry-run 的 `entries` 提供候选类别、相对路径与必要的目录统计；`kept` 提供受保护路径及原因。选择清单只影响本次搬移，仍经过执行前复核、manifest 记录与原有 `--restore` 撤销流程。
- `trashDir`：批次绝对路径（dry-run / empty 为空串）。
- `failures`：`[{path,error}]`；`warnings`：字符串数组（跳过、已停止等非致命信息）。
- **rc**：`success` / `empty` → `0`；`preflight_failed` / `partial` / `cancelled` → `2`，且一律 `ok=false`。
  空候选**不建批次**；预检失败**零写入**；`partial` 至少有一次成功搬移且批次保留，可 `--restore`。
- **manifest**：`<root>/.toolbox-trash/<目录名>-<operationId>/manifest.json`，`schema=3`、`kind="daily"`、`operationId`、`status`、
  `entries`（正常结束只留 `moved`；`intent` 保留全量 `planned/moving/moved/failed`）、`root`、`createdAt`。
  **先落清单再搬移**；恢复时跳过 `planned/failed` 条目不报假失败；兼容旧 v1（`files`，元素可为字符串或 `{path}`）与 v2（`entries`）manifest。
  `entries` 中 `type="file"` 条目必带 `sha256`（64 位小写十六进制，**搬移前**流式计算，随 `moving` 状态先落盘再搬移，`moved` 后不变）；
  `type="dir"` 条目无摘要。日常清理的目录条目只允许工具工作区，用同卷独占重命名搬移和恢复，恢复前检查路径、目录类型和内部链接。
- **版本闸（CLEANUP-R07）**：`restore` 先判清单版本——无 `schema` 键 → 旧 v1；`schema ∈ {1,2}` → 旧 v2；`schema=3` → 逐文件核对内容 sha256；
  `schema` 键存在但不是 1/2/3（如 `99`、`"3"`、`null`、`3.0`）→ **整批拒绝** `preflight_failed`、rc2、`count=0`、**零搬运**（error 带实际值）。
- **内容摘要闸（CLEANUP-R07，仅 `schema=3`）**：pass1 只读全量预检对「可能恢复」的 file 条目流式重算 sha256 并比对；
  不符/缺字段 → 整批拒绝 `preflight_failed`、rc2、`count=0`、**零搬运**、不写 manifest；`--dry-run` 同样完整预检（失败时不输出「将恢复」）。
  旧 v1/v2 允许恢复，但 `warnings`（`--json` 时同时打 stderr）加 `RESTORE_UNVERIFIED: 清单为旧版本（schema=<v1/1/2>），N 个文件无内容摘要，无法校验是否被篡改；批次保留`。
- **已知限制**：摘要只覆盖 `type=file`（`dir` 条目不校验）；清单无签名——清单与文件被同时改写无法检测。
- **恢复安全（R01/R06/R07）**：**所有** `--restore` 入口（daily 批次与旧 v1/v2 manifest）先做同一套预检再写盘——
  manifest 的 `root` 必须等于 `--folder`（按 realpath 容错比较）；批次目录必须在 `<root>/.toolbox-trash/` 下，
  回收目录/批次/父目录是符号链接、真实路径越界、批次不在回收区 → `preflight_failed`；条目不得绝对路径 / `..` 穿越 /
  经符号链接指向根外（来源越界）；manifest 缺失、坏 JSON、条目非法 → `preflight_failed`、rc2、`ok=false`、**零写入**，
  批次原样保留（修好清单/解除冲突后可直接重试，不消耗批次）。目标已存在**不覆盖**（跳过、批次保留、可重试）；dry-run 只报「将恢复」。
  **CLEANUP-R07 起**：上述预检还包括**版本闸**（`schema` 值不认识 → 整批拒绝）与**内容摘要闸**（`schema=3` 逐文件比对 sha256，不符 → 整批拒绝）；
  旧 v1/v2 允许恢复但 `warnings` 加 `RESTORE_UNVERIFIED` 告警（`--json` 时同时打 stderr）。
- **恢复账本（R08）**：每条成功搬回后把 manifest 该条 `status` 原子置为 `"restored"`；重试时已恢复条目计入
  `alreadyRestored`（目标仍在），**不再报 "Missing in trash"**；全部原条目恢复完 → `success`；本次无新恢复 → `empty`。
- **停止（C09）**：`SIGTERM` / `SIGINT` 只置停止标志 —— 扫描期零写入；搬移中断 `status=cancelled`、`count` = 已搬数、
  批次保留可恢复，并尽力输出最后一行 JSON（来不及则外壳依 rc 与取消态显示，绝不假报成功）。
- **GUI 对接**：撤销必须绑 `root + operationId`；`empty` / dry-run 无批次可撤销；`partial` 不得显示为全部成功；
  预检失败只显示 `failures`、不显示「已回收」；业务集合只读 JSON 的 `entries/kept`，不解析 stderr。

**产物**：
- `cleantemp` / `compileall`：原地操作（前者删文件、后者生成 `.pdf` 与 `.log`）。
- `proofcheck`：同目录写 `<stem>_一校核查.md`（报告，只列需人工判断的命中）；
  加 `--fix` 时**另写** `<stem>_一校核查后.tex`——**输入文件一个字节都不动**。
  `--fix` 只改 `fixable` 命中（`slcn/proofcheck.py` 的 `RULES` 里标 `fixable=True` 的那些）；
  `slcn/proofcheck.py` 导出 `apply_fixes(tex, rep, rule_ids=…)` —— `rule_ids` 传显式 id 子集时
  只改这些规则（传 `()` = 一处不改）。另导出三个常量：
  `_PROOF_AUTOFIX_IDS`（16 条窄集，初排 Word/LaTeX **两条通道**默认在写盘前套用、只改产物不碰源稿；ZH-23 自 B-280 起降为只报、已移出）、
  `INITIAL_LAYOUT_FIXABLE`（初排转换接线的完整建议集，14 条）、`OPT_IN_FIXABLE`（当前空元组）。
- `templatecheck`：默认写 `<产品目录>/<stem>_模板合规.md`（`--out` 可挪走）；
  **report-only，没有 `--fix`**，输入/产品文件字节零变化；canonical 模板取自 public 仓
  `编辑笔记/模板文件/`（`slcn/templates.py` 的 `TPL_DIR` / `AVAILABLE_STY`；`--template <path>` 可覆盖），
  稿件仓副本不作 canonical（两仓分叉见 B-189）。
- `infocheck`：期目录根下写 `信息检查<时间戳>.txt`（**CRLF**，与原版/mac 版逐字节一致）
  与 `.json`（结构化，供 toc 与界面用）；可用 `--out-dir` 挪走。
- `toc`：报告同目录写 `Chinese Content_<时间戳>.tex` 与 `contents_<时间戳>.tex`
  （**先英文后中文**，与原版 `run_tab5` 一致）。报告里解析不到任何稿件条目（喂错文件）⇒
  引擎返回失败、CLI rc2、**一个文件都不写**（不静默产出空目录；`--preview` 同样 rc2、不输出假 JSON）。
  B-375 起还校验解析出的条目对得上报告所在期目录里的真实稿件子目录（假报告同样 rc2 零写入；合法报告
  被复制到期目录外时不做这条比对，仍按「总第 ? 期」rc1 警告）。
  本期设置读同目录的 `目录设置.json`（字段：`columnKind`/`columnName`/`columnNameEN`/`columnHost`/`columnArticles`/`bookSymposiumArticles`/`templateFolder`/`titleWrapLimit`/`titleWrapLimitEN`/`singlePageToc`/`entryOverrides`；缺失字段逐项回落默认值 —— 中文断行 20 / 英文断行 30，英文值 2026-10-17 按期 90 成品校准，见案例第 110 条）。
  **B-375 栏目判据（唯一实现在引擎）**：`columnKind` 只能是「专栏」或「专辑」，选了栏目就要求
  `columnName`/`columnNameEN`/`columnHost` strip 后都非空（纯空格算缺），否则**拒绝生成**（rc2、零写入）；
  `columnKind` 为空 = 本期无栏目，四个栏目字段一律忽略；`columnKind` 只有空白也按无栏目处理，
  但 CLI 打印一行「栏目类型为空或只有空格，按「本期无栏目」处理」、`--preview` 在 `columnKindNote` 带出
  （不静默归一）。目录**永远列出当前报告全部篇目**；
  专栏的 `columnArticles` 只给勾选篇目加 ~~~~ 栏目标记（可 0 篇，未勾选仍按普通条目列出）；
  专辑 = 书评专栏以外全部篇目都带栏目标记，忽略 `columnArticles`（空/半截/旧子集）。结果 JSON 的
  `articles.inToc` 恒等于 `articles.total`（都 = 目录列出的篇数；日志里的「（N 篇）」才是带标记篇数）。
  英文栏目标签只用 `columnNameEN`：专栏 `Column: <EN>`、专辑 `Special Issue: <EN>`，绝不回退中文名。
  `bookSymposiumArticles` 缺失或空列表表示无书评专栏，非空时必须是当前报告完整文件夹名的有序连续末组；不按稿件类型推断，不支持散选。重复、过期、不唯一、顺序不符、与专栏重叠或使专辑为空均拒绝生成。预览 JSON 始终返回该字段；正式结果 JSON 仅在启用书评专栏时返回，缺省表示未启用；标题为「书评专栏」/`Book Symposium`，无主持人。保持报告稿序，原栏目和普通篇目不自动重排。 缺失字段沿用既有无书评专栏设置；非法字段类型或成员不自动清洗，作为校验错误拒绝生成。
  双语交付仅使用本轮明确生成的两份 TeX；两侧成品在复制前一并检查。无法重建的手排结构拒绝覆盖并保留原件，可另生成候选、核对双语 PDF 后显式采用；支持只更新页码不代表支持重生成同一版式。
- `toc` **自动单页适配（B-375 round2）**：只对编译后页数 > 1 的目录做；解析当前 `\vdistance` 基准（旧式 `\dimexpr 基准 - Npt \relax` 只取基准、不嵌套累计），先试允许下限内的最大压缩量，仍 > 1 页 ⇒ 明确失败（rc2 + 原因 + 回滚 `000*`），否则二分最小通过量（收敛 3pt、≤6 次二分、总编译 ≤8 次），按该值写每间距宏并复核 1 页；1 页的目录不重编、宏不变。结果 JSON 的 `singlePageFit` 只在真实编译成功时出现；纯 tex / `--preview` 不编译。
- `toc --compile`（旧模板路线）：落位/编译目录 PDF 的交付入口，产物顺序为：①《信息检查<时间戳>.txt/.json》由 `infocheck` 生成；② 两份带时间戳的目录 `.tex` 由 `toc` 生成；③ `deliver()` 落位并**覆盖写入** `000*/Chinese Content.tex/.pdf`、`000*/contents.tex/.pdf`（目录 `.tex` 由第②步产物复制而来，供下一期继承；**这是合并的输入**）；④ `<期目录>/合并.pdf` 由 GUI「合并文件」页单独完成。整期编译各篇论文走 `compileall.py`（跳过 `000` 目录）。

**给外壳的注意**：`compileall` 是长任务（每篇几十秒），必须用第 82 条的实时日志；
`toc --compile` 目录交付也含编译，外壳只拼 `--report` / `--template` / `--settings` /
`--result-json`，**不要在界面里补开关默认值**；合并文件走 GUI「合并文件」页。
`proofcheck` 的 `1` 表示「有命中」而不是失败，外壳不要把它显示成错误；
`toc` 的篇目预览必须调 `--preview`（**别在界面里自己解析报告**），否则会出现
「清单里勾了 3 篇、生成时只认 2 篇」这种对不上的情况。
`--preview` 的 `columnValidationError` 非空表示栏目或书评分区设置无效；`columnEnabled` 只表示原专栏/专辑是否启用，不代表分区校验通过。
外壳据此**禁用所有生成入口**（主按钮 / 重新生成 / 仅 TeX / 整期串行的 toc 步骤）并显示校验原因，
**不要在界面里自己拼这份判据**。正式生成（`toc.py --compile` 的 toc 步骤）遇到无效设置一律 rc2。
`columnKindNote` 非空表示 `columnKind` 只有空白、已按无栏目处理：外壳原样显示即可，**不是禁用条件**。
`--preview` 的 `templateSource` 取 `本期成品`/`显式指定`/`上一期`/`内置模板` 之一，与正式生成同一解析口径，供预览信息卡直接显示。

### `bibdb.py` 子命令与 `--json` 契约（第 132 条；B-126 / B-127 批73 增补标 ★）

| 子命令 | 干什么 | 关键参数 | `--json` 输出 / 退出码 |
|---|---|---|---|
| `init` / `import-bib` / `import-dir` | 建库；导入一份 `.bib` 或多条 bib 的整期成品 | `--dry-run` 预览；`--force` 整条替换（旧值留档）；`--expect-db-sha256` 写前 sha 闸（不符 rc2、零写入） | 老契约不变（`report`/`changes`/`db_existed`…）；sha 闸与 `resolve` 同义，不传行为逐字节不变 |
| `import-dir --used-only` | 仅入藏指定一期标准终稿中可静态确认采用的条目 | 显式 `--root PATH`（仅单期）；`--dry-run --json` 预览；确认带 `--expect-source-fingerprint SHA` 与 `--expect-db-sha256 SHA` | 复用目录导入回执，增加来源指纹和逐文件 `selection`；范围错误或指纹变化 rc2、零写库，见下方契约 |
| `query` / `stats` / `lint` | 查库（key/DOI/题名）/ 库概况 / 体检 | `--bibtex` 附可复制条目；**P06 增补** `--offset N`（仅题名列表分页，0 基；省略时输出逐字不变，见下「查询分页」） | 老契约不变；`lint` rc1 = 有 error；**B-143 起 `lint` 增补 `warning_items` 与 `counts.conflicts_pending/resolved`（只加不改）**，见下 |
| `query-advanced` ★（B-259） | **高级检索**（只读；旧 `query` 三模式零改动）：11 字段 `author/editor/title/booktitle/journal/publisher/year/doi/key/alias/any` × 4 模式 `contains/prefix/exact/fuzzy`（文本默认 contains；doi/key/alias 默认 exact），term 之间 **AND**、`any` 对题名/作者/书名/期刊/出版社任一命中（内部 OR）；`--year` 收 `2003`/`=2003`/`1990-2000`/`>=2010`/`<=1999`/`>2010`/`<2010`；`fuzzy` 相似度 ≥ `min_score`（默认 0.75；`--strict` 抬到 0.90；doi/key/alias/year 禁 fuzzy；needle 归一后 <2 字符拒绝）；排序支持 `relevance/year/author/title`，`title` 按题名字母顺序；`--sort-desc`/`--sort-asc` 切换字段排序方向（默认 relevance 按分数、year 降序、author/title 升序）；默认 `--limit 20`（1–200），返回 `count/total_matched/truncated`；命中带 why-hit `matched` | `--author/--editor/--title/--booktitle/--journal/--publisher/--year/--doi/--key/--alias/--any`（可重复 = 多个 AND term）、`--mode FIELD=MODE`（必须同时给该字段条件）、`--sort relevance\|year\|author\|title`、`--sort-desc`/`--sort-asc`、`--limit N`、`--min-score X`/`--strict`（互斥）、`--bibtex`、`--json`、`--db PATH`、**P06 增补** `--offset N`（0 基分页；见下「查询分页」） | `{db, kind:"advanced", query:{terms:[{field,value,mode}],sort,limit,min_score}, hits:[{key,score,matched:[{field,mode,score,snippet}],verified,title,author,year,record[,bibtex]}], count, total_matched, truncated}`；0 命中仍 rc0（人读给放宽提示）；非法字段/模式/年份表达式/互斥参数 rc2 |
| `rehash` ★ | 规范化规则升级后重算 `content_sha256`（B-126） | 默认 dry-run；`--apply` 才写（只改 `content_sha256`+`updated_at`） | `{db, dry_run, applied, records, stale, changes, sha256_before, sha256_after, updated_at, notes}` |
| `conflicts` ★（B-127） | **列出冲突条目**（只读；GUI 待裁决页数据源）。C 编号与 `CONFLICTS.md` 同源 | `--pending-only` 只列待裁决 | `{db, db_sha256, totals:{total,pending,resolved}, items:[{stable_no,record_key,bib_key,entry_type,title,author,year,issue,slug,file,at,incoming_sha256,pending,resolution,resolved_at,diff:{字段:{old,new}},advice,verified,method}]}`；库缺失/损坏 rc2 |
| `resolve`（keep/defer/adopt） | 逐条裁决：keep=保留旧值 / defer=待人工 / adopt=按指纹**逐字段**采用新稿留档值 | `--key --action (--all-fields\|--fields\|--incoming-sha256)`；**写前安全闸**见下 | 老键不变 + ★新增 `db_sha256_before/db_sha256_after/backup_path` |
| `resolve --action replace` ★（B-127） | **人工裁决 bib**：解析**恰好 1 条** bib（0/多条 rc2），bib key 必须等于库内 record key（**不改 key**）；以该条目 entry_type+fields 写库、重算 `content_sha256`；`verified/sources/method` 不动；目标冲突标 `resolution="adopted"` + `resolved_by="custom-bib"` + `resolved_bib_sha256` + `note` | `--incoming-sha256`（冲突指纹）+ `--bib PATH`；重叠冲突默认拒绝、`--allow-overlap` 标 superseded；`--dry-run` 预览 | `action=replace`、`replaced_fields:{字段:{old,new,remove}}`（dry-run 也有，GUI「预览差异」用）、`incoming_sha256`、`content_sha256_before/after`、`overlapping`/`superseded`、`resolved_by`、`resolved_bib_sha256` + 通用 3 键 |
| `resolve --adopt-all-pending` ★（B-127） | **一键全部采用**：全部待裁决冲突逐条按 adopt 语义应用 incoming 值；真写**单次原子写 + 单次备份**，每项 `adopted`+`resolved_at`；**同记录待裁决冲突字段重叠 → 整体拒绝 rc2 并列出冲突 #**（请逐条处理）；`--dry-run` 逐条预览不写库；与 `--key/--action` 互斥 | `--dry-run`、`--note`、写前安全闸 | `adopted:[{record_key,bib_key,incoming_sha256,conflict_index,fields:{字段:{old,new,remove}}}]`、`skipped`、`totals_before/after`、`db_sha256_before/after`、`backup_path`、`written` |
| `restore --backup PATH` ★（B-127） | 从备份**整库恢复**：备份须能被 `Store.load()`（行级 schema）校验通过；`--expect-db-sha256` 与当前库一致才写；原子写回；**不做 reopen**（已裁决冲突回到备份时状态）。**CLI 保留（向后兼容）；B-190 起 GUI 删除「从备份恢复…」入口、不再调用本命令**，回退改走 git 版本层 | `--dry-run` 只校验；`--expect-db-sha256` | `{db, backup_path, written, dry_run, records, backup_sha256, db_sha256_before, db_sha256_after}` |
| `report` / `report-conflicts` / `report-duplicates` | 生成中文待裁决清单（`CONFLICTS.md` / `DUPLICATES.md` / `duplicates.csv`），只写清单文件、不改库 | `--out DIR` | 老契约不变（`{db, reports, conflicts, totals[, pairs]}`） |
| `edit` ★（B-188） | **编辑一条库记录**（表单/单条 bib 输入）：`--bib PATH` 或 `--json-fields JSON`；默认 dry-run（逐字段 old→new、库 sha 前后、必填缺字段影响）；`--apply` 才写（sha 闸 +（可选）`--backup DIR` 自动备份 → 原子写 → 重新读库复核）。**B-190 起 `--backup` 可选**：不传 = 不写备份文件（`backup_path=""`、`edits[].backup_sha256=""`；GUI 改用 git 版本层），传了行为逐字节不变。`--new-key` 改 key（默认不勾）；旧 key 自动写进记录 `aliases`（key+alias 全局查重；撞车退 2）；该记录还有待裁决冲突 → 拒绝编辑并列出 C 编号。写库痕迹追加记录 `edits[]`（action/at/note/backup_sha256/字段级 old→new） | `--key K`（定位用；bib 里 key 必须等于它）`(--bib PATH | --json-fields JSON)` `[--new-key NEW] [--entry-type T]` `[--dry-run|--apply] [--expect-db-sha256 SHA] [--backup DIR] [--note TEXT] [--json]` | `{command, dry_run, db, key, new_key, entry_type_before/after, field_changes:{字段:{old,new}}, aliases_added, missing_before/after, db_sha256_before, db_sha256_after_estimate, db_sha256_after, backup_path, written, verification:{ok,problems,records,lint_errors,lint_warnings}}`；apply 后 `db_sha256_after` 为实测值；rc2 零写入 |
| `merge-records` ★（B-188） | **合并 2+ 条重复记录为 1 条**：默认 dry-run（逐字段对照 + 合并后 aliases）；`--apply` 才写（同 edit 的安全闸；**B-190 起 `--backup` 同样可选**，不传 = 不写备份、`backup_path=""`）。新规范 key 必须给（**B-201 起可等于 `--keys` 之一**，即沿用其中一条被合并键；其余旧 key 全进 `aliases`，正文引用不悬空）；两条旧 key 全部进 `aliases`；来源合并去重；**被并记录的 `conflicts`（含已裁决的历史冲突证据）也并入幸存者**（按内容指纹去重，不静默丢）；记录数 -N+1；被合并记录 entry_type 不一致时必须 `--entry-type`；`--field-source 字段=KEY` 逐字段选源（近重复用；不给的字段按 `--keys` 顺序取第一条非空值）；待裁决冲突记录/新 key 撞车 → 退 2 零写入。写库痕迹 `edits[]`（action=merge、merged_keys、merged_entry_sha256、field_sources） | `--keys A,B[,...] --new-key K [--entry-type T] [--field-source FIELD=KEY ...] [--dry-run|--apply] [--expect-db-sha256 SHA] [--backup DIR] [--note TEXT] [--json]` | `{command, dry_run, db, keys, new_key, entry_type, records_before, records_after, field_comparison:{字段:{KEY:值, chosen, value}}, fields, aliases, db_sha256_before/after(_estimate), backup_path, written, verification}` |
| `ack-duplicates` ★（B-205） | **确认「两条不同条目」（不再提示）**：把一对/一组重复候选写进库同目录 `health-ignore.json`（B-204 sidecar）；**不改库**（命令前后 bibliography sha 不变）。默认 dry-run，`--apply` 才写；key 先 canonical 后唯一 alias；已确认过 → rc0 `added=false` 零写入（幂等）；当前不是 lint 正在提示的 pair/组 / sidecar 坏·version≠1·条目非法 → 退 2 零写入（绝不覆盖坏文件）。写盘保留原有条目、`version:1`、canonical key 排序、`reason`/`decided_at`。GUI「待处理 → 库健康 → 重复/近重复」行内「确认不同…」消费本命令并自动本地 commit（只 sidecar、不推送）。 | `--code near_duplicates\|duplicate_content --keys A,B[,...] [--reason TEXT] [--apply] [--json]` | `{command, dry_run, db, sidecar_path, code, keys, canonical_keys, added, written, entries_before, entries_after, db_sha256}` |
| `suggest-field-fixes` ★（B-188） | **只读**：缺 title/year 的字段归位候选（A 类 265 条口径：`\textit`/`\emph`/《》/「」题名标记、年份正则、`：`/出版社/書房 出版者形态；每条带 source/evidence/risk）与 **C 类「键/类型异常」**建议（`unknown_entry_type` registry = entry_type 不在已知表 **或** key 是 DOI/网址/占位符形态；entry_type 用 difflib 近似，key 给 `key_candidate`=作者姓+年份、`key_reason`）。**不写库、不调 AI**，GUI「字段归位预览」与它同源 | `--registry missing_field\|unknown_entry_type` `[--limit N] [--json]` | `{db, registry, count, rows:[{key, entry_type, missing, candidates:[{field,value,source,evidence,risk}], issues, sources, fields, key_suggestion?}]}` |
| `normalize` / `normalize-authors` / `normalize-editors` | B1/B2/B3 规范化（默认 dry-run） | `--apply --backup FILE`（写前须备份且 sha 与当前库一致） | 老契约不变 |

**整期终稿入藏（`import-dir --used-only`）**：

- 必须显式提供一期目录，不接受稿件库根或自动探测。标准主稿可声明多个 Bib，支持静态 `input` / `include`、常见引用命令（含 `footcite`、多重引用）与 `nocite`；`\nocite{*}` 纳入声明资源的全部条目。未引用和无法判定的内容跳过，不回退全量。只放行可静态证明不改变引用参数、资源或分支的格式构造，不执行 TeX。吞参别名、改变语义的局部重定义、动态加载、未解条件、变换映射、`refsection` 等无法判定时整稿跳过；不保证与任意最终 PDF 的文献表逐条一致。
- 顶层 `used_only: true`，`scope: "issue"`；`source_fingerprint` 是来源清单、内容与选项的指纹，`source_files` 给出参与快照的相对路径及文件/目录/链接信息，可读取的文件含 `sha256`、`bytes`。外壳原样保存指纹，不自行重算筛选或文件摘要。
- `result.issues[*].files[*].selection` 给出主稿 `tex`、整体 `status` / `reason`、逐条 `entries[]`（`key`、`line`、`status: used|uncited|unresolved`、`reason`）；可判定文件另有 `selected` / `uncited` / `unresolved` 计数、`cited_keys`、`nocite_all`、`missing_keys` 与 `unresolved_keys`。文件无法读取时可能只有失败状态及原因，外壳不得将缺失明细解释为全部采用。
- 文件 `selection.reason_code` 及期级 `skipped[*].reason_code` 使用 `ok`、`no_citations`、`missing_resource`、`missing_keys`、`unresolved`，分别对应已纳入、未检出引用、缺资源、缺键、无法确认。缺键只在全部声明资源完整读取和解析后确证。外壳按稿件合并多个资源，失败证据优先；`selected=0` 的成功资源不单独算一篇已纳入稿件，无分类或不一致回执按无法确认展示。预览及确认均显示各类篇数和实际纳入比例，不把部分入藏显示为全期成功。
- 顶层 `changes` 保留逐条入库变化与跳过原因；文件和期级 `report`、`result.total` 用于汇总。部分条目跳过仍可 rc0，须同时显示警告和跳过明细，不能把进程成功解释为全部入藏。
- `would_write` 表示本次筛选和合并是否造成实际库变更；为 `false` 时不启用确认，重复入藏不重写库。`written` 表示实际写入，预览时始终为 `false`。
- 确认重用同一期目录、目标库及筛选选项，去掉 `--dry-run`，同时传回预览的 `source_fingerprint`（`--expect-source-fingerprint`）与 `db_sha256_before`（`--expect-db-sha256`），均为完整 SHA256。来源或库变化返回 rc2 且不写库；提示重新预览，不自动重试写入。
- `verified` 沿用期内 `000…` 成品标记和现有入库规则，不因选中引用而视作文献事实已核实。源稿只读；单文件、粘贴文本及不带 `--used-only` 的目录导入行为不变。

**`normalize-bib`（B-209，只读外部 `.bib`；不碰引用库）**：
- 命令：`python3 bibdb.py normalize-bib (--bib PATH | --stdin) [--json]`；**没有 `--db`**，与 `bib_db`/笔记仓无关，不写任何文件。
- 唯一实现：逐条调用 `slcn.bibnorm.normalize_bib()`（默认 `strip_urls=False`，与 `normalize` 同源）；不改 key、不新增规范化判据。
- 默认模式：stdout **只**输出规范文本，逐字节 = `normalize_bib(text)[0]`（UTF-8）；计数/诊断只走 stderr（不打印 bib 正文/字段值）。
- `--json`：stdout 只一个对象 `{entries_in, entries_out, changed_entries, unchanged_entries, kept_entries, normalized_text, entries:[{key, entry_type, status, changed_fields:[{name,old,new}], notes, risks, missing_required}], notes}`；`changed_fields` 只列变化（新增 `old=null`、删除 `new=null`、字段改名 = 旧名删除 + 新名新增，不猜映射；同名重复以首个为准），`missing_required` 复用 `slcn.bibcheck.check()` 的 must 级 `missing`/`empty`。
- 拒绝（rc2，**stdout 为空**，stderr 一行原因）：输入含 `@string{` / `@preamble{` / `@comment{`（大小写不敏感；先剥整行 `%` 注释）、0 条目（空/纯注释）、文件不存在/不可读、stdin 非 UTF-8。
- 引号未闭合（`parse_fields` 抛 `ValueError`）：**逐条**降级——坏条目 `status="kept"` 原样保留（`risks` 提示人工核对），好条目照常规范化；rc0，条目数/key 集合不变。
- 只读/隐私：运行期不创建/修改文件、不需要 notes 仓；stderr 只允许计数/key/字段名，不出现 bib 正文或字段值。退出码：`0` 成功（含 kept）、`2` 拒绝/用法错误。

**`lint` 的 B-143（批76）增补（只加不改；面向 GUI 库概况橙字下钻）**：
- `warnings` 字符串列表**原样保留**（人读唯一权威）。其中「字段冲突」一句改为 **pending 口径**
  （判据 `conflict_is_pending` = `resolved_at` 为空，与 `conflicts --json` 的 totals 同源）：
  有待裁决时写「字段冲突待裁决：N 条记录 / M 处差异（历史已裁决 X 条记录 / Y 处差异）」；
  pending=0 时写「字段冲突：待裁决 0 条 / 历史已裁决 X 条记录（Y 处差异，审计留痕，无需处理）」。
- 新增 `warning_items:[{code,registry,detail,action,count,keys_sample}]`：`warnings` 的结构化镜像
  （`detail` 与 warnings 字符串同文；`keys_sample` ≤5 个例子，**不塞全量**）。`registry` 是固定分类：
  `duplicates` / `near_duplicates` / `conflicts` / `missing_field` / `unknown_entry_type` / `alias` /
  `unverified` / `other`；字段冲突项另带 `pending_records/pending_total/resolved_records/resolved_total`。
- `counts` 新增 `conflicts_pending` / `conflicts_resolved`（各为 `{records,total}`；`records` 允许同一记录
  两侧都出现——它既有待裁决也有已裁决）。**老键 `counts.conflicts` 语义不变 = 全量冲突**（向后兼容），
  GUI 要显示待裁决数请用新拆分键。
- `conflicts` 子命令与其 `--json` **零变化**（B-143 不碰裁决逻辑）。

- **B-188 增补（只加不改）**：`lint --with-records` 时每个 `warning_items[]` 另带 `records`（受影响的**全量** key 列表；条目类 = 记录 key，`duplicate_content` = 重复组内 key，`near_duplicates` = `A≈B` 串，alias 类 = alias 本身）。**不带 flag 时输出与旧版逐字节相同**（`records` 键根本不出现）。GUI「待处理 → 库健康」展开按记录列出时用它。

- **B-204 增补（只加不改；人工裁决「两条不同条目」→ 不再提示）**：`lint` 读**库同目录** `health-ignore.json`
  （sidecar；缺文件 = 零变化、不新增 warning）。结构 `{"version":1,"acknowledged":[{"code":"near_duplicates|duplicate_content","keys":[...],"reason","decided_at"}]}`；
  key 先按 canonical、再按 library 内唯一 alias 解析（改名后仍命中）。`near_duplicates` 命中 ack 的 pair 从
  `warnings`/`warning_items` 剔除，`counts.near_duplicates` **只计未 ack**，新增 `counts.near_duplicates_acknowledged`
  （被抑制 pair 数，仅审计）；`duplicate_content` 组被 ack（keys 列全该组、升序集合相等）即整组不提示。
  sidecar 坏 / version 不对 / key 解析不了 → **lint errors 仍 0**、不抛异常，只多一条
  `warning_items[].code="health_ignore"`（registry=`other`，count=问题数）；坏条目忽略、好条目照常生效。
  `report-duplicates` 仍**全量审计**（不读 sidecar）；lint 只读，库字节 sha 不变。

- **B-291 增补（只加不改）**：`counts` 新增 `needs_inversion:{author,editor,institution}`（author/editor 未倒装条数，`institution` = 其中机构名条数；口径 = `bibnorm.author_is_inverted`，CJK/花括号/单名视为已倒装），`warnings`/`warning_items` 新增 `code="needs_inversion"`（registry=`other`，仅 N>0 时出现；**只报告、不自动倒装**，exit code 与 0/1 口径不变）。
  库→稿件默认回填（`bibdbapply.plan_library_fills`）遇机构名不再倒装（判据 `slcn.bibdb_reports.is_institution_author`，如 `Kokumin Bunko Kankōkai`、`Oliver Board` 仍按人名倒装），人名行为不变。

**写前安全闸（B-127，`resolve` 全部写动作通用；`restore` 用同名单个参数）**：
- `--expect-db-sha256 SHA`：**完整** 64 位十六进制，与库当前字节 sha256 一致才写；不符/格式错 → 退出 2 且**零写入**（GUI 列表/指纹过期防线）。
- `--backup DIR`：PATH 是**目录**（不存在则写前创建；已存在同名文件 → 退出 2）→ 真的会产生写入时，写前复制一份 `bibliography-<UTCts>-<库sha前12位>.jsonl`（UTC 时间戳、定长）；dry-run / 幂等无变化**不产生备份**；同名备份已存在 → 退出 2（绝不覆盖旧备份）。
- **B-190：`edit` / `merge-records --apply` 的 `--backup` 也走本口径，但改为「可选」** —— 不传 = 完全不写备份文件（payload `backup_path=""`、`edits[].backup_sha256=""`），sha 闸 / 原子写 / 写后 reload 复核 / `edits[]` **一律保留**；传了则与 B-188 行为逐字节相同。GUI B-190 起用 git 仓库层做版本与回退，不再传 `--backup`；`normalize*` / `merge-duplicates` 的 `--backup` 仍必填（文件语义，本次未改）。
- **`--json` 键只加不改**：写动作统一带 `db_sha256_before` / `db_sha256_after` / `backup_path`（无备份时空串；`restore` 的 `backup_path` = 输入的备份文件）；退出 2 且给了 `--json` 时 stdout 尽量另出 `{"error":"中文原因"}`（GUI 有 stderr 回退）。
- 老调用（不传新参数）的**人读输出与老 JSON 键不变**；全部新能力都走新子命令/新可选参数。

**B-188 写库痕迹（`edits[]`；不写 sidecar）**：`edit` / `merge-records --apply` 在幸存的记录里追加一条
`{"at", "action":"edit|merge", "note", "old_key", "new_key", "entry_type_before/after", "changed_fields", "merged_keys", "merged_entry_sha256", "field_sources", "aliases", "backup_path", "backup_sha256"}`；
**B-190 起不带 `--backup` 时 `backup_path` / `backup_sha256` 均为空串**（其余键不变）；
只作审计/「已处理」展示，**不进 `content_sha256`**（摘要仍只由 entry_type+fields 决定）。
（B-204 的 `bib_db/health-ignore.json` 是**库外的重复告警裁决清单**，与本条 `edits[]` 无关、不改库字节。）
同时 `refresh_aliases()` 改为**保留记录里已有 aliases（并集）**：改名/合并写进去的旧 key 不会在下次 `save()` 被清掉（真实库实测旧口径会丢 79 条记录的 254 个别名）；全局唯一性仍强制（同一 alias 只允许一条记录持有、alias 不得与别的 canonical key 同名）。

**记录级 `version` 与旧/未来格式（P07-R07，`slcn/bibdb.py` 的 `SCHEMA_VERSION`）**：
- 每条记录带 `version`（本引擎支持值 = `SCHEMA_VERSION`，当前 1）。`version` **高于**支持值 = 未来格式（本引擎不认识其字段语义）；缺 `content_sha256`/`sources` 等 = 旧格式。
- 上述结构问题在**非 lenient** 读库（`query`/`edit`/`merge-records`/`resolve`/`restore`/`import-*` 等所有会读库的命令）一律**退出 2 且零写入**，stderr 除「`bibdb.py lint` 看全部」外给出可执行指路：缺 `content_sha256` → 无其它结构问题时先跑 `bibdb.py rehash --apply`（只改 `content_sha256`+`updated_at`）；`version` 过高 → 升级引擎后再迁移；其它旧库 → 按模块 docstring 的迁移约定人工处理（本版本拒绝破坏性写入）。
- `rehash --apply` 对**非** `content_sha256` 的结构问题照旧拒绝执行（`lenient` 读 + blocking 判定），因此不会替未知格式「顺手」改写。
- `lint` 只读、不自动迁移：`version` 过高逐行报「记录 version 为 N，高于本引擎支持的 1（未来格式，需升级/迁移；本版本拒绝按旧规则改写）」。
- 新库 schema / 备份制度迁移需**用户选择**（D5=A，本包不实施）。

**查询分页（P06，只加不改；`bibdb_query_page.py` 是 `page` 字段的唯一构造点）**：
- **参数**：`query --title … --offset N`（题名列表分页）与 `query-advanced … --offset N`；`N` 是 **0 基**（跳过多少条命中记录），配合 `--limit N`（1–200，语义不变）。`query --key/--doi` 是单条定位，**不接受非零 offset**（`--offset 0` 等同省略）。
- **兼容**：**省略 `--offset` 时**，`--json` 键集/人读文案与旧版逐字一致（`query`: `db/kind/query/hits/count/high/ambiguous`；`query-advanced`: `db/kind/query/hits/count/total_matched/truncated`），不出现 `page`；显式给 `--offset`（含 0）时 payload 顶多加一个 `page`，`hits` 只含本页。
- **`page` 恰好 6 键**：`offset`（本次请求的 0 基偏移）、`limit`（页大小）、`total_matched`（**全量**命中数，切片前）、`next_offset`（`= offset + 本页条数`，仅 `has_more` 时给，否则 `null`）、`has_more`（`offset + 本页条数 < total_matched`）、`db_sha256`（查询时库文件字节 SHA-256，小写 hex；R04 混合库防线）。
- **引擎侧 API**：`Store.query_title_page(title, *, author="", year="", offset=0, limit=10, threshold=0.90, min_score=0.60)` 返回旧 5 键（`query/hits/count/high/ambiguous`）+ `offset`/`total_matched`；`hits = 全量排序后 [offset, offset+limit)`，`high` 仍按**全量**、`ambiguous` 仍按**本页**。`SearchSpec` 新增 `offset: int = 0` 与可选 `sort_desc`；`Store.query_advanced(spec)` 在 `spec.offset > 0` 时结果另带 `"offset"`，`truncated = total_matched > spec.offset + count`（`offset == 0` 时与旧式 `total_matched > count` 等价）。**旧 `query_title` 签名/输出零变化**（7 参数，请用 `query_title_page` 分页）；高级检索字段排序支持题名、作者、年份的稳定双向排序。
- **错误码（rc2、stdout 为空、零写入；校验发生在打开库之前）**：`--offset -1` → `✗ offset 不能为负：-1`；`query --key/--doi` + 非零 offset → `✗ --offset 仅用于列表检索（题名/高级）；key/DOI 定位为单条查询`；`--offset abc` → argparse `invalid int value`；`limit` 越界/非整数在 `query_title_page` → `limit 超出范围：{v}（1–200）`；`SearchSpec.offset` 非法 → `BibDBError`（`offset 不能为负：{v}` / `offset 必须是整数`）。
- **示例**：`bibdb.py query --title "xxx" --limit 200 --offset 200 --json` →
  `{"db":"…/bibliography.jsonl","kind":"title","query":{…},"hits":[…200 条…],"count":200,"high":401,"ambiguous":true,"page":{"offset":200,"limit":200,"total_matched":401,"next_offset":400,"has_more":true,"db_sha256":"…"}}`；末页 `has_more=false` 时 `next_offset=null`；`query --title …`（省略 offset）不出现 `page`/`offset`/`total_matched`。**显式 `--offset` 时 payload 顶层只含旧键 + `page`**：引擎 `query_title_page` 返回的 `offset`/`total_matched` 只用于拼 `page`，不进 CLI payload 顶层（`query-advanced` 的 `offset` 同理）。

**mac 界面的切换进度（第 95 条起，按用户定的顺序，第 99 条完成；引用库 5 页按第 132 条补）**：
**十五页全部改调引擎** ——
初排转换 / 文献回读校验 / 一校核查 / 生成目录（95）/ 检查tex信息（96）/
删除临时文件 + 编译全部（98）/ **合并文件（99）** /
**引用库 5 页**（库概况 / 查库 / 入藏 / 待裁决 / 引用库设置，第 132 条）/
**目录摘要推送**（B-289，Windows 同页同入口）。
`sources-flet/` 里**没有任何文档逻辑**：界面只做「取值 → 拼参数 → 显示日志/表格」（旧 `sources-mac/` 已删，历史）。
切一个删一份 Swift 逻辑（`ContentFeature.swift` + `TocTemplate.swift` 已在第 95 条删除；
`InfoCheckFeature.swift` 在第 96 条瘦身成"只拼参数 + 解产物"）。

界面侧的通用约定（切过两页后总结出来的）：
· **表格/清单数据一律问引擎**（`--preview`），界面不自己解析 —— 否则表格与报告会对不上；
· 只有**展示用的聚合**（如不一致项提示串）可以留在界面，判据必须还在引擎里；
· 界面把设置写进引擎要读的那个文件（如 `目录设置.json`），**不要用命令行传设置**，避免两个真相。

## 六、开发用入口（**不随 App 分发**）

`docx_audit.py`（全库体例普查，**冻结基线**：改解析器必须 `--out-dir /tmp/…` 或 `SLCN_AUDIT_OUT`）、
`corpus.py`（全库回归，约 10 分钟）、`ablation.py` / `ablation_corpus.py`（规则消融：单篇版会过拟合、
**规则取舍以 `ablation_corpus.py` 全库抽样为准**）、`eval_quotation.py`（引文环境转换专项评测：
查全率 / 查准率）、`run_poc.py`（端到端 PoC 驱动 + 打分报告）、`refaudit.py`（全库参考文献质量普查，纯离线）。
这些只在开发机跑，**不要**打进 Release 资产。

### `tools/migrate_sortname_identity.py`（B-377 一次性迁移）

`sortname` 从内容身份（`content_sha256`）里退出后，历史上**显式含 `sortname`** 的库记录摘要不再
匹配现行算法；本脚本按现行规则重算一次（**不改规则**，只做一次性对齐；真实库当前 0 条显式
`sortname`，所以 `changed` 预期 = 0）：

```bash
cd Engine
export PYTHONPATH="$PWD:$PWD/vendor"
/opt/homebrew/bin/python3.14 tools/migrate_sortname_identity.py \
    --db /path/to/bibliography.jsonl --dry-run --out /tmp/b377-migrate
/opt/homebrew/bin/python3.14 tools/migrate_sortname_identity.py \
    --db /path/to/bibliography.jsonl --apply
```

- `--db` **必填、不设默认值**（防呆：绝不猜真实库路径）；`--dry-run` / `--apply` **必须显式二选一**
  （互斥；缺任一 → 退出码 2）——**只有 `--apply` 写库**，dry-run 绝不写。`--out` 缺省当前目录。
- dry-run 产出 `sortname_identity_dryrun.csv`（`key,entry_type,old_sha256,new_sha256,changed`）与
  `summary.json`；apply 产出 `sortname_identity_apply.csv` + `summary.json`。
- 只重算 `content_sha256`；**仅当摘要真变化**才把 `updated_at` 置当前时刻；`fields` 及其它字段
  逐字节不动、行序保持原序，写回走 `fsutil.atomic_write()`。写回前自检：除
  `content_sha256`/`updated_at` 外任何键值有差异 → 拒绝写（rc2）。幂等：第二次 `--apply`
  `changed==0` 且不重写文件。
- 退出码：`0` = 成功（dry-run 发现变化也是 0，变化是给人看的报告）；`2` = 用法/IO/结构错误
  （含库里有与 `content_sha256` 无关的结构问题 → 先跑 `bibdb.py lint` 修，否则拒绝写回防丢行）。
- **真实笔记库的 `--apply` 只属 3.B377 执行**（在关闭 App 后再跑）；本包（B-377）只做 dry-run 验证。

## 七、平台矩阵（第 86 条：引擎平台中立化的口径）

| 需要什么 | macOS | Windows | Linux |
|---|---|---|---|
| Python | ≥ 3.11（开发机 3.14） | 同（PyInstaller 打进去） | 同 |
| TeX | TeX Live / MacTeX（`xelatex` + `biber` 在 PATH） | TeX Live / MiKTeX（同上） | TeX Live |
| LibreOffice | **条件必需**（仅「导出原稿 PDF」＋ Word 的 MathType/OLE 公式图 WMF/EMF → PDF 时需要；LaTeX 稿/OMML 稿可不装） | 条件必需（同） | 条件必需（同） |
| `vendor/` | mac 轮子（`lxml` 是编译件） | **必须是 Windows 轮子**（打包时按平台装） | Linux 轮子 |

**引擎已经做掉的平台事**（`slcn/platform.py`）：

1. **UTF-8 标准输出**：`convert.py` / `checkbib.py` 进 `main()` 第一件事就 `utf8_stdio()`。
   Windows 的 stdout 默认是控制台代码页（cp936），中文日志经管道会乱码、甚至
   `UnicodeEncodeError` **崩在转换中途**；macOS/Linux 上是空操作。
2. **LibreOffice 定位**：`find_soffice()` = `SLCN_SOFFICE` 环境变量 → `PATH` → **三平台**常见安装位置
   （Windows 的安装器**不**把 `soffice` 写进 PATH；macOS 的 `.app` 同理）。
   **条件必需 + fail-soft（第四十七批起）**：Word 稿含 MathType/OLE 公式（或要做「导出原稿 PDF」）时
   LibreOffice 是**必需依赖**；缺 `soffice` 时**不报错、不阻断出稿** —— Word 通道把 MathType/OLE
   公式的 WMF/EMF 预览图渲染成 `\IfFileExists{figN.pdf}{\includegraphics…}{\fbox{\scriptsize 公式图缺失}}`
   占位（`slcn/docxsource.py`），并在初排「注意事项」里 warning
   `N 个公式/图片未能导出（WMF/EMF 需要 LibreOffice soffice 转换…）`（`slcn/build.py`）。
   LibreOffice **不随包分发**，用户自查自装（`soffice --version`；见 `使用说明.md` §一）。
   同理，「导出原稿 PDF」（矢量形状人工截图用）也依赖它，缺它时该步骤跳过并返回说明字符串。
3. **`file://` URI**：LibreOffice 的 `-env:UserInstallation=` 只认 URI，
   Windows 盘符与**带空格的路径**都必须转义 —— 统一走 `platform.file_uri()`（`Path.as_uri()`）。
4. **文本 IO 一律显式 `encoding=`**：交付模块里**没有**一处「文本模式 `open()` 不写编码」
   （由 `tests/test_platform.py` 的静态守卫盯着）。这条是 Windows 上读中文源稿乱码的根因。

**已知的平台注意点**（还没做，写在这里免得踩）：

- **长路径**：Windows 默认 260 字符上限。稿件目录名很长（`2026年第5期(90)/07 Jiayi_He/original/…`）
  套上产物目录可能超限；真要踩到，用 `\\?\` 前缀或让用户在浅目录里出稿。
- **`tools/gen_docs.py` 写死了 mac 的 Python 路径**（`/opt/homebrew/bin/python3.14`）——
  它是**开发工具**，Windows 上要么改常量、要么用 `python`（不影响 App）。
- **字体**：模板 `fontset=windows` 指定 Times New Roman / KaiTi，Windows 上本来就是这套；
  macOS 用户需自备同名字体（既有行为，未变）。

## 八、外壳的义务（写下来，省得两个外壳各做一半）

1. **只调 CLI，不复制逻辑**：引擎只有一份；规则改动只在 `Engine/` 里改。
2. **UTF-8 管道**：设 `PYTHONIOENCODING=utf-8`，按 UTF-8 解码子进程输出（否则中文乱码）。
3. **实时读**：`PYTHONUNBUFFERED=1` + 逐块读 + 自动滚到底（第 82 条）。
4. **密钥只走环境变量**，绝不拼进 argv，也不写进日志（界面只显示前 4 位）。
5. **不要解析未写进本文件的输出**：白名单是 §二 的那几类；其余原样显示。
6. **退出码只看 0 / 非 0**；错误消息在 stderr，要一起显示。
7. **绝对路径**：源文件、输出目录、`--returned` 等一律传绝对路径；不依赖 CWD。
8. **别改产物**：产物目录里的文件由引擎负责，外壳只读、只打开（唯一例外是用户显式点的「删除临时文件」）。
9. **「设置 → 环境检查」只调 `envcheck.py --json`**（只读、不联网、不装东西）：B-377 起是**九项**，
   `CHECK_IDS` 固定顺序 `engine_bundle → xelatex → biber → libreoffice → git → disk_space →
   output_writable → template_bundle → windows_fonts`；退出码语义不变（`0` = 必需项齐 / `1` = 必需齐、
   可选项缺 / `2` = 必需项缺）。与排序有关的三处：`biber` 要验证 CLDR 排序 locale `zh__pinyin`
   能生效（degraded/探针无证据 = 必需失败，detail 写作「biber 的 CLDR 排序 locale zh__pinyin
   未生效」，见 §二「biber 排序 locale 守卫」）；`template_bundle` 对旧版模板只 `warn`（退出码停在
   `1`，不阻断）；`windows_fonts`（SimSun/SimHei/KaiTi/FangSong）恒为**可选**，缺字体只 `warn`。
   逐项说明与 `--json` 字段见 `docs/reference/environment-check.md`。

## 九、版本、打包与升级

- **版本号只有一处**：`Engine/slcn/__init__.py` 的 `__version__`。
  `convert.py --version` / `checkbib.py --version` 打印它；`Engine/tools/build_win_sidecar.ps1` **现取**它写进
  exe 版本资源（从前写死 `1.0`；旧 mac `build.sh` 已删，历史）。
- **Windows 冻结分发的约定**（第 89 条）：引擎用 `engine_main.py` 冻成**一个**
  `SLCNEngine.exe`，外壳调 `SLCNEngine.exe convert.py --source …`（**第一个参数就是入口名**）：

  ```bat
  pyinstaller --onefile --console --name SLCNEngine engine_main.py
  ```

   支持 `ENTRIES` 所列入口及 `--version`、`--help`。不认识的入口打印用法并退出 2。
  `--hidden-import` 与打包自检都按 `ENTRIES` 逐项走（`Engine/tools/build_win_sidecar.ps1`），
  自检会**逐入口**跑 `--help` 并做一次最小转换 —— 只查 `--version` 查不出漏冻的入口。
  这样用户机器上**不需要装 Python**；Flet 壳由 `sources-flet/packaging/` 另冻 exe（旧壳已删，历史：当年 `sources-win/engine.py: frozen_engine_exe()` 会先找它）。
- **Release 资产命名建议**（同一 tag 下）：
  `SLCN-<版本>-macOS-arm64.dmg`、`SLCN-<版本>-Windows-x64-setup.exe`、
  `SLCN-<版本>-source.zip`、`latest.json`。
- **更新检查与安装**：`latest.json` 提供 `version`、`macos` / `windows` 下载地址、`notes`，以及
  `macos_sha256` / `windows_sha256`（64 位小写十六进制）和 `macos_size` / `windows_size`（字节数）。
  外壳将版本与 `__version__` 比对；用户可在设置「高级」区点「检查更新」，状态显示「检查中…」「已是最新版本」、
  「发现新版本 vX.Y.Z」或「检查失败」。发现新版时，内置流程按下载 → SHA-256/大小校验 → 解压 → helper 替换 →
  重启执行。自动下载安装 macOS 默认开启，Windows 默认关闭但可在设置开启；校验或安装失败时可打开下载页。
- **签名**：macOS 侧**不买开发者账号**（2026-10-15 决定）⇒ 下载的 `.app` 会被 Gatekeeper 拦，
  所以 mac 资产只发源码/压缩包，正文里写一条 `xattr -dr com.apple.quarantine`；
  Windows 侧未签名 exe 会让 SmartScreen 提示「更多信息 → 仍要运行」。

## 十、兼容性纪律（改引擎时自查）

1. **只增不改**：新增参数必须带默认值；不改既有参数的默认行为。
   例：**`--metadata-json`（第 63b 批）**不传时产物/argv/stdout 与批 63 逐字节相同；
   老外壳不传它也能跑（只是用不上人工填写的元数据）。
   ⚠️ **唯一的故意例外**（第 128 条，2026-10-18，用户拍板的成本闸门）：`--verify-refs` 的
   **核实范围**从「全量」改成「正文引用到的条目」（`--verify-all-refs` 显式恢复全量，
   `--verify-max` 控上限）。这不属于接口漂移：转换产物（`.tex` / `reference.bib`）**逐字节
   不变**，任务书/检索/AI 的「覆盖哪些条目」才是新口径；老外壳不传新参数也能跑。
   ⚠️ **第二个故意例外**（第 129 条，2026-10-18）：`--verify-refs` / `--verify-plan` 在
   **默认引用库存在**时**自动查库**，命中已核实条目会少调检索/AI，任务书多一节
   「五、库内已核实」、合并记录多行分类统计。转换产物（`.tex` / `reference.bib`）仍然
   **逐字节不变**；`--no-bibdb` 可恢复接入前行为（含 stdout/任务书逐字节相同）。
   老外壳不传新参数也能跑（只是会利用引用库省钱）。
2. **stdout 只增不改**：外壳认的那几类行（§二）不许改语义；新信息一律**新增**行。
3. **产物路径不许改**：`<out>/<作者名>/…` 的布局与文件名是契约的一部分。
   （历史上 `reference.bib.ai前`、`_文献核实.md`、`_回读校验报告.md` 都是这么定下来的。）
4. **退出码语义不许改**（§二/§三/§五）。
5. 改完跑：`tests/test_platform.py`（平台）、`tests/test_docs_consistency.py`（文档），
   以及 `README.md` 固定验收链条里的那六项。

## 十一、失败诊断：`diagnose.py`（`diagnose.v1`，B-285a）

失败之后先跑它：把「入口名 + 退出码 + 日志文件」翻成**一句结论 + 证据 + 2–4 条下一步**。
只读（只读日志尾部 ≤16KB），不写产物、不联网；诊断本身不改变任何既有退出码。

```bash
python3 Engine/diagnose.py --entry convert.py --exit-code 2 --log "/tmp/convert-失败.log"
python3 Engine/diagnose.py --entry compileall.py --exit-code 1 --log "…" --json
```

- `--entry` 必填：**入口文件名**（如 `convert.py`）；带路径/以 `.` 开头的会被拒。
- `--exit-code` 必填：那次运行的退出码；`0` 表示没有失败，也给报告但不硬猜（`unknown` 低置信）。
- `--log` 必填：失败那次运行的日志；只读尾部 ≤16KB（更早的旧行不参与分类）。
- `--json`：stdout **恰好一个 JSON 对象**；默认是人类可读摘要。
- 逐字节确定：同一日志 + 同一 `--generated-at` → 同一字节（复现/测试用）。

| 退出码 | 含义 |
| --- | --- |
| `0` | 诊断成功（**不代表**被诊断那次运行成功） |
| `2` | 参数错误（日志不存在、入口名不是文件名等用法错误） |

既有入口的退出码语义（§二/§三/§五）一律不变。

`diagnose.v1` 顶层 13 个契约键（顺序即 JSON 键序）：

```json
{
  "schema": "diagnose.v1",
  "entry": "compileall.py",
  "exit_code": 1,
  "category": "compile_tex_error",
  "severity": "error",
  "title": "编译时报错（TeX 源码问题）",
  "reason": "为什么判成这一类（一句中文，不含 traceback）",
  "evidence": {
    "log_tail": ["日志尾部，最多 10 行"],
    "matched_lines": ["参与判类的行，最多 10 行"],
    "artifacts": ["日志里提到的产物路径，最多 10 个"]
  },
  "next_steps": ["编辑照着做的下一步，2–4 条"],
  "doc_anchor": "ENGINE_API.md §十一 失败诊断（diagnose.v1）",
  "confidence": 0.79,
  "generated_at": "2026-10-30T12:00:00+0800",
  "engine_version": "1.4.1"
}
```

`category` 只有下面 17 个值；**无法归类一律 `unknown` 且 `confidence < 0.5`**，不硬猜：

| category | 一句话 | 典型证据（真实日志写法） |
| --- | --- | --- |
| `usage` | 用法/参数不对 | `usage:`、`error: the following arguments are required` |
| `source_missing` | 找不到源文件 | `找不到源文件`、`No such file or directory` |
| `source_type` | 源文件类型不支持 | `不支持的文件类型`、只支持 `.tex` / `.docx` |
| `source_empty` | 源文件是空的 | `源文件是空的`、`0 字节` |
| `metadata_invalid` | 稿件基本信息读不出来 | `JSONDecodeError`、`稿件基本信息读取失败` |
| `template_unavailable` | 模板缺失/不可用 | `SLCN-MIX.sty`、`找不到模板` |
| `output_conflict` | 输出位置冲突，拒绝覆盖 | `输出目录已存在`、`拒绝覆盖` |
| `compile_tool_missing` | 没装编译工具 | `找不到命令 xelatex`、`请确认已安装 TeX Live` |
| `compile_tex_error` | 编译时报 TeX 错误 | `! Undefined control sequence.`、`xelatex 第 N 步失败` |
| `compile_bib_error` | 参考文献处理失败 | `biber`、`I couldn't open database file` |
| `compile_no_pdf` | 编译结束但没有 PDF | `未生成 PDF` |
| `report_read_error` | 报告/JSON 读不出来 | `报告文件解析失败`、`JSONDecodeError` |
| `permission_denied` | 权限不够 | `Permission denied`、`Errno 13` |
| `file_locked` | 文件被别的程序占用 | `WinError 32`、`另一个程序正在使用此文件` |
| `disk_full` | 磁盘满了 | `No space left on device`、`Errno 28` |
| `cancelled` | 被用户/信号中断 | 退出码 130/143 或负数、`进程被用户终止` |
| `unknown` | 还不知道为什么失败 | 没有任何已知关键字命中 |

### 报告怎么读（四类报告的统一摘要头）

一校核查 / 回读校验 / 信息检查 / 编译四类报告，最前面都是**同一个摘要块**：
`**摘要**：一句结论` → `**计数**：…` → `**最需处理（top 5）**` → 折叠的
`<details><summary>全部明细（N 条）</summary>`。结论先行、计数定规模、top5 决定先看哪几条；
要逐条核对再展开 `<details>`。旧正文一字未删，在摘要块之后按原顺序排列。

| 报告 | 摘要头落在 |
| --- | --- |
| `<stem>_一校核查.md` | 就地插在最前，旧正文不动 |
| `<stem>_回读校验报告.md` / `合并后回读校验报告.md` | 就地插在最前，旧正文不动 |
| `信息检查<时间戳>.txt` | **逐字节不变**（旧产物契约） |
| `信息检查<时间戳>_摘要.md` | 新增文件：摘要头 + 逐篇明细 |

> `<期目录>/编译报告.md` **不在此通用摘要头表内**：它由 `compileall.py` 命令行入口单独生成，契约见下文「`compileall.py` 的编译报告契约（仅 CLI）」。本期 GUI 不创建该报告，也不删除历史报告文件。

`engine_main.py` 的 ENTRIES（11→12）已于 B-285b 完成：`diagnose.py` 追加在 `envcheck.py` 之后，
前 11 项顺序不动；Flet 桥 `sources-flet/app/services/engine_bridge.py`、`Engine/tools/build_win_sidecar.ps1` 与 `Engine/tests/test_platform.py` (g) 逐项同表（旧壳已删，历史）。

### GUI 契约（B-285b；macOS / Windows 同一套）

两个外壳都**只取值、拼参数、显示结果**，诊断逻辑全部在本节与 `slcn/diagnose.py`：

- **何时出卡**：每次运行结束后、仅当 `diagnosis_level(entry, exit_code)` 非空；退出码 0 不出卡。
  红卡（`error`）：`convert.py`=2、`infocheck.py`=2、`compileall.py`=1、启动失败（<0）；
  中性卡（`neutral`）：`proofcheck.py`=1、`checkbib.py`=1（有命中不是失败）。
- **调用**：`diagnose.py --entry <入口> --exit-code <码> --log <本次运行日志> --json`；GUI 把 JSON 解码为
  13 键对象，字段一字不改（`evidence.log_tail`/`matched_lines` 已脱敏）。
- **日志**：应用缓存目录（macOS `~/Library/Application Support/编辑部工具箱/logs`，
  Windows `%LOCALAPPDATA%\编辑部工具箱\logs`），文件名 `<时间戳>-<入口>.log`，保留最近 20 份；
  日志只落**脱敏后**的原始行，不落稿件正文。
- **诊断包**：本地纯文本（版本、入口/退出码、类别/原因/下一步、脱敏日志尾部、环境自检），≤16KB，
  **零上传**，不含正文/bib 密钥；复制到剪贴板即可随反馈贴出。
- **按钮**：打开日志 / 复制诊断包 / 查看文档（本节）。
- **旧引擎回退**：找不到 `diagnose.py`、诊断退出码非 0 或 JSON 不合 schema 时，卡片回退为
  「退出码 + 最后 10 行日志 + 默认三步」，**不阻断**任何既有流程，也不改变退出码。

## 十五、入口：`dirpush.py`（目录摘要推送，B-225）

外壳只拼参数、只读 stdout/stderr；**所有判据在引擎**（`slcn/pushcopy/`）。

```bash
python3 Engine/dirpush.py --issue <期目录> [--out <输出根>] [--with-en-toc] [--json] [--dry-run]
python3 Engine/dirpush.py --issue <任一期目录> --annual [--year <yyyy>] [--include-issues 1,2,3] \
    [--out <根>] [--json] [--dry-run]
python3 Engine/dirpush.py --check-out-root <输出根路径> [--json]
```

- `--issue` 必填：当期=具体期目录；年度=该年任一期目录（扫其父目录 `YYYY年第N期*`）。
  （`--check-out-root` 只读预检模式除外：它不要求 `--issue`。）
- `--out` 缺省（**单期 B 方案**）= 当期目录下的 `000 Table of Contents/`；docx 与
  `目录摘要设置.json` **直接**落该目录，不再套 `<YYYY> 年第 <N> 期/`。
  年度模式缺省仍为 `~/Documents/sysu/编辑部/目录摘要推送/`（年度路径未改）。
  `000 Table of Contents` 不存在时：`issue_dir` 存在且可写 → 创建；`issue_dir` 不存在/不可读
  → **rc=2、零写**，stderr 中文原因。
- **显式 `--out`**：仍按 `--out=<用户路径>` 走，输出保持
  `<out>/<YYYY> 年第 <N> 期/...`（显式路径契约不变）。
- **输出根保护**：`--out` 落在输入期目录内（当期=该期目录；年度=`--issue` 目录或任何被扫描/读取的期目录）
  → **rc=2、零写**，stderr 中文原因「输出根不能放在期目录内（作者来稿只读）」，与 GUI 校验同语义；
  `--dry-run` 同样拒绝（预览=生成）。
  **单期唯一例外**：输出根**恰好**是当期 `000 Table of Contents`（缺省值或用户显式填写）→ 允许；
  该目录的子目录、当期其他子目录、其他期目录仍拒绝。
- **`--check-out-root <path>`（只读预检/供 GUI 复用）**：不要求 `--issue`、不扫描/读取稿件、**零写**、rc=0；
  `--json` 时 stdout 给 `{"schema":1,"ok":true,"warnings":[...]}`（`warnings` 与生成时三仓判据同源），
  非 JSON 模式把 warning 行打印到 stderr。供 GUI 用同一判据提示「输出根落在代码仓内」。
  单期留空的 `000 Table of Contents` 默认位于稿件仓内，属 B 方案写域，**不**触发该 warning；
  显式 `--out` 落在三仓内仍照常提示（与 GUI 空白/显式输入同语义）。
- 输出（契约冻结）：单期留空 →
  `<期目录>/000 Table of Contents/逻辑学研究<YYYY>年第<N>期目录摘要.docx`；
  单期显式 `--out` → `<out>/<YYYY> 年第 <N> 期/逻辑学研究<YYYY>年第<N>期目录摘要.docx`；
  年度 `<out>/<YYYY> 年/逻辑学研究<YYYY>年总目录.docx`；同名**直接覆盖、不留 .bak**；不产 PDF。
- 每期生成成功后写 `<该期输出目录>/目录摘要设置.json`：`{"schema":1,"year":<y>,"issue":<n>,"with_en_toc":<bool>}`
  （无时间戳；单期留空时该文件就在期目录的 `000 Table of Contents/` 根下；年度模式**只读**它还原各期体例，从不写）。
  年度只读查找顺序：旧输出目录嵌套位 → `<期目录>/000 Table of Contents/` → `<期目录>/`，
  因此单期留空生成的设置不会被年度静默降级为仅中文。
- `--dry-run`：只采集+校验、**不写任何文件**；`outputs` 给计划路径（GUI 预览用）。
- `--json`：stdout **恰好一个 JSON 对象**（日志全走 stderr），字段：
  `schema/ok/mode/dry_run/outputs[]/issue{year,number,vol,total,header_lines[],with_en_toc,column}/
  counts{zh_entries,en_entries,column_entries,book_symposium_entries,articles,book_reviews,abstracts_required,abstracts_ok,review_abstracts,abstracts_missing}/warnings[]/missing[]/missing_abstract_indices[]/
  annual{year,included[],excluded[],missing_issues[],issues[{number,with_en_toc,status}]}|null`。
  `with_en_toc` 缺省推断 = 输出目录已有设置则沿用，否则 false；`--with-en-toc` 仅当期模式。
  输入/用法错误时 stdout 仍给同 schema 对象（`ok:false`、issue/annual=null），stderr 中文原因。
- 退出码：0 成功（含 warning）/ 2 输入或用法错误（无 `000 Table of Contents`、参数冲突、年度 0 期）/
  1 内部异常（traceback 走 stderr）。
- `column_entries` 与 `book_symposium_entries` 按中文目录分区分别计篇，不含分区标题。`book_reviews` 只按源稿类型计篇，未必等于书评专栏篇数。
- 当期 `abstracts_required` = `articles - book_reviews`；`abstracts_ok` 为有可用中文摘要的总篇数，含 `review_abstracts`（选填的书评中文摘要）。`abstracts_missing` 只算应填未填，等于 `abstracts_required - (abstracts_ok - review_abstracts)`。`missing_abstract_indices` 列出应补中文摘要的篇号（按期内稿件顺序，从 1 起），对应字段仍记在 `missing`。缺摘要不影响生成，既不留空块也不用英文替代。年度即使只选一期，四个摘要计数也均为 0，篇号列表为空。
- 只读保证：显式 `--out` 时跑前跑后输入期目录 sha256 清单一致；单期留空时唯一写入范围
  是当期 `000 Table of Contents/`（docx/设置），期目录其他内容不变；同输入两遍 docx
  逐字节相同（固定 zip 时间戳/docProps）。
- 年度扫描诚实提示：父目录下**形似期目录但期号无法识别**（如 `2022年第6A期(67A)`）的目录不收录，
  在 `warnings[]` 与 stderr 提示「发现期目录 <名> 无法识别期号，未纳入年度（需人工处理）」；
  当期模式直接读该期仍按期头解析失败处理（rc=2），属既有行为。

### GUI 契约（B-289；macOS / Windows 同一套）

两个外壳都**只取值、拼参数、显示结果**，判据全部在 `slcn/pushcopy/` 与 `dirpush.py`：

- **调用 argv**（Flet 桥 `sources-flet/app/services/engine_bridge.py` 的 dirpush 调用；旧壳已删，历史）：
  当期 `dirpush.py --issue <期目录> [--out <根>] [--with-en-toc] --json`；预览再加 `--dry-run`（放在最后）；
  年度 `dirpush.py --issue <期目录> --annual [--year <yyyy>] [--include-issues 1,2,3] [--out <根>] --json`。
  **年度模式绝不传 `--with-en-toc`**（体例按期由设置 JSON 还原）；`--include-issues` 先升序去重、空列表不传。
- **解析**：`--json` 的 stdout 就是结果对象（stderr 日志被外壳并进同一行流）→ 从后往前找行首 `{` 再 `json.loads`，
  解析不了返回 `None` 而不是猜。GUI 只读本节的冻结字段。
- **展示**：结果区给期头（年/期/卷/总期）、体例、目录条目数（中文/英文/文章）、摘要取到率
  `(abstracts_ok - review_abstracts) / abstracts_required`、书评及选填摘要数、`warnings[]`、`missing[]`、输出路径；全书评不显示比例，年度不显示摘要统计。当期有待补摘要篇号时以警告显示，篇号不折叠，生成的文件仍可打开。旧结果无书评计数时仍显示 `abstracts_ok/articles`；`ok:false` 红字。
  退出码 2/1 都展示 stderr/stdout 摘要（不清屏）；退出 1 的 traceback 也照原样留在日志里。
- **结果路径只认 `outputs[]`**（界面不自己拼）；预览不出「打开文件」。
- **输出根**：单期留空显示并写入所选期的 `.../000 Table of Contents`，随期目录变化刷新；
  年度留空仍显示旧默认 `~/Documents/sysu/编辑部/目录摘要推送`（Windows 上 `~` = `%USERPROFILE%`）。
  显式填写路径时仍按显式路径预览/校验；`validate_out_root` 放行当期 `000 Table of Contents`
  本身，仍拒绝当期其他子目录与 000 的子目录。
  记忆键 mac `UserDefaults dirpush.outRoot` / Windows `settings.options.dirpushOutRoot`，
  **只在生成成功后**记忆；显式输出根落在代码仓内 → 生成前二次确认（Windows 只认本项目三个仓名）；
  单期留空沿用 000 默认不触发该确认。
- **形态差异**：mac 可勾「同时生成年度汇总」→ 顺序跑两趟（当期 → 年度，`--with-en-toc` 只作用于当期）；
  Windows 一次只跑一个模式（模式单选），不照搬两趟。


## 十六、整期排序、改名和页码刷新

外壳把整期根目录传入引擎，通过 `--json` 读取预览、应用或恢复结果。运行进度走 stderr，业务结果走 stdout，后者为单个 JSON 对象。结果含 `schema`、`operation`、`status`、`issue` 和 `warnings`。只读预览成功、完成或无变化返回 0，输入或前置条件拒绝返回 2，执行失败或恢复异常返回 1。恢复信息由引擎提供，外壳展示操作结果和恢复入口。

### 排序决策稿

```bash
python3 Engine/dirpush.py --order-draft --issue "$ISSUE" --out "$OUT" --dry-run --json
python3 Engine/dirpush.py --order-draft --issue "$ISSUE" --out "$OUT" --json
```

`ISSUE` 指整期根目录；`OUT` 是排序稿 DOCX 的输出根，可为**任意可写目录**：期根目录、期内子目录、父目录或期目录外的其他目录均可（不再限制必须在期目录外）。预览列出 `docx` 和 `rows`，并检查真实输出位置。每条 `rows` 含 `folder`、`title`、`authors`、`state`。引擎读取直属稿件目录下精确同名的常规 TeX：「精确同名」指去掉文件夹名开头的「数字+空白」排序前缀后的名字（如 `01 San_Zhang` 对应 `San_Zhang.tex`），兼容旧式带前缀的 `01 San_Zhang.tex`；非数字前缀（如 `W1_`）不剥离，按实际拼写匹配。能读取的稿件在 Word 表格里各占一行，显示题名和作者。`state` 区分可用、字段缺失、主 TeX 缺失、无法读取和不安全的目录项。写稿只生成排序稿 DOCX。

### 篇序和目录改名

```bash
python3 Engine/renamefolders.py --issue "$ISSUE" --order "$ORDER" --json
python3 Engine/renamefolders.py --issue "$ISSUE" --order "$ORDER" --apply --plan-id "$PLAN_ID" --json
python3 Engine/renamefolders.py --issue "$ISSUE" --recover "$RECOVERY_ID" --json
```

`ORDER` 是顺序清单路径，也可写 `-` 从标准输入读取 UTF-8 JSON。对象包含 `schema: 1`、`ordered`（按新篇序排列的现有直属目录名）和 `excluded`（显式排除的直属目录名）。预览列出改名和冲突，`PLAN_ID` 取对应预览的 `plan_id`。应用时在同一期写锁内复核位置、身份和目标占用，把目录改为 `NN 原主体`，序号为 01–99。只改同一父目录内的目录名。结果 `renames` 提供 `old`、`new` 和 `main_tex`。需恢复时，`RECOVERY_ID` 取该期执行结果的 `recovery_id`。

### 编译并刷新页码

刷新页可在只读摘要模式下取得当前选择范围，不读 TeX/PDF 内容、不编译、不建写事务：

```bash
python3 Engine/refreshpages.py --issue "$ISSUE" --selection-summary --json
# 可选：带上改名操作的成功结果（文件，或 - 从 stdin 读取）
python3 Engine/refreshpages.py --issue "$ISSUE" --selection-summary --order-result "$ORDER_RESULT" --json
```

`--selection-summary` 与 `--apply`、`--plan-id`、`--recover`、`--on-change`、`--only`、`--regenerate-toc` 互斥。成功的标准输出为**单个 JSON 对象**，至少含 `schema: 1`、`operation: "refreshpages"`、`status: "selection_summary"`、`issue`、`order_source`、`numbered_count`、`excluded_numbered_count`、`article_count`，且满足 `article_count = numbered_count - excluded_numbered_count`。`numbered_count` 统计编号目录（排除 `000` 与非编号目录），`excluded_numbered_count` 为其中被有效编号排除项排除的数量，`order_source` 标明顺序来自哪一来源。模式沿用引擎 `_root` 与状态目录检查、`pending_issue_write` 检查；存在未完成写入或前置条件拒绝时，沿用本节的 JSON 错误/恢复形态返回。程序启动进入刷新页时只取此摘要，不启动编译。

```bash
python3 Engine/refreshpages.py --issue "$ISSUE" --json
python3 Engine/refreshpages.py --issue "$ISSUE" --apply --plan-id "$PLAN_ID" --json
python3 Engine/refreshpages.py --issue "$ISSUE" --on-change --only 1,3 --json
# 预览后将相同的 --on-change 与 --only 选项带入应用
python3 Engine/refreshpages.py --issue "$ISSUE" --on-change --only 1,3 --apply --plan-id "$PLAN_ID" --json
# 可选：把 renamefolders 的成功结果 JSON 经 stdin 传入
python3 Engine/refreshpages.py --issue "$ISSUE" --order-result - --json < rename-result.json
python3 Engine/refreshpages.py --issue "$ISSUE" --recover "$RECOVERY_ID" --json
```

预览列出已有页码、拟更新的主 TeX 与正文 PDF、编译范围和目录策略。`PLAN_ID` 取对应预览的 `plan_id`。`--regenerate-toc` 显式选择重生成目录；`--order-result` 接受改名操作的成功 JSON 文件，写 `-` 时从 stdin 读取。该结果须属于同一期并覆盖全部现有篇目；排除项会沿用到页码刷新。预览和应用须使用完全相同的选项与改名结果字节，否则计划 ID 不匹配。正文从第 1 页开始，按编译得到的物理页数累计。应用在隔离工作区编译，稳定后才更新原位页码 TeX、正文 PDF 和本期目录产物，结果提供旧页段、新页段、目录产物和复编状态。写锁和恢复记录默认放在用户目录 `.editorial-toolbox/issue-write`；可用 `SLCN_ISSUE_STATE_DIR` 指定期目录之外的状态根。存在未完成写入时须先按结果提供的 `recovery_id` 恢复，恢复模式不能与刷新参数并用。

目录刷新与目录生成共用期目录的 `目录设置.json`：`singlePageToc` 缺失或为 `true` 时要求每份 1 页；为 `false` 时允许每份 1–2 页并跳过单页压缩。保留手调目录时先验证中英文单表或双表结构，逐条核对题名、作者、顺序和页码，只替换可确认的页码数字并校验页数；未知表格、分隔行、额外条目或无法唯一对应的内容均拒绝修改。未知版式与新的自动排版候选版式不能直接交给刷新页码处理；候选中的 `TOCEntry` 锚点本身不表示刷新入口已支持。需重新检查、生成候选并核对后显式采用。旧模板重生成仍调用原页数适配入口，无法重建的手排结构拒绝覆盖。超限在发布前拒绝，保留原有 000、正文 TeX 和 PDF。成功且本轮刷新目录的 JSON 附带 `maxPages`、`compressionSkipped`。

页码声明只额外允许两个精确动态形式：`\mylastpage` 的 `\pageref*{LastPage}`、`\mypages` 的 `\getpagerefnumber{LastPage}`。引擎仅在暂存副本中将其整数化并强制整期刷新，其他非整数宏仍拒绝。

CLI 受控编译通过 `--on-change` 启用；`--only <序号列表>` 仅能与它合用，不指定时检查全期。预览和应用须保持 `--on-change`、`--only`、改名结果及目录选项一致，计划 ID 会绑定这些输入。引擎比较所选篇新编 PDF 的物理页数与现有页码声明：两者均可信且未变时只发布所选 PDF，目录不变；页数变化、旧 PDF 不可信或页码声明不一致时转为整期刷新并更新目录。发布中断时按结果提供的 `recovery_id` 恢复。

---

## R3 任务书引擎接口（2026-11-18）

- **`ai_workflow_taskbook.build_context(*, state, bib_text, tex_text, source_evidence,
  rule_sections) -> dict`**：按冻结原文逐字切片，产出 v3 context（集合 `O/C/R/F/T/U/M/A`、
  定义、条目、覆盖、正文单元）。`render_taskbook(*, context) -> str` 出八节固定顺序任务书。
  `DEFAULT_RULE_SECTIONS` 提供通用规则和按文献类型选用的规则；
  同一冻结输入重复渲染 SHA 一致。初排 `bib_verify` 的 `source_evidence.manuscript_lang` 仅说明稿件语种，文末著录以实际所引版本为准（`BIB_LANGUAGE_RULE`）。仅 `typeset` 有非空 `body_units` 时附正文译名核对规则（`BODY_TITLE_RULE`），发现仅用 `report_only`。不追加正文或扩大委派范围；独立 Bib 不执行正文检查。适用规则见 `docs/RULES.md` §四.1。字段采纳与回件协议不变。
- **`ai_workflow.read_taskbook(*, work_dir, task_id='') -> dict`**：只读接口，
  返回恰好 `{ok,task_id,template_version,path,sha256,text,chars}`。只认状态登记的
  `taskbook{path,sha256}`，核 `task_id` 与文件实 SHA，不符/缺件整份降级 `ok=False, text=""`。
- **`ai_workflow.request(..., retry: bool=False) -> dict`**：单请求显式重试；
  只在 `failed/cancelled/unknown` 且显式 `retry=True` 时才新发，成功/进行中拒发。
  返回保留 `ok/phase/reply_text/reply_path/chars/error/imported`，新增
  `request_id/request_status`；Key 不入 argv/任务书/状态/日志。
- **`ai_workflow_convert` 五接口**：`add_convert_args(parser)` 幂等注册三新选项；
  `normalize_convert_args(args)` 新/旧分流（混用抛 `ValueError`，不改
  `compile/source_pdf/clean`）；`dispatch_taskbook(args, res, **kwargs)->int|None`
  第一段早退并生成登记任务书（非新模式返回 `None`）；
  `deliver(*,work_dir,preview_id,use_original=False)` 真写入两类采纳；
  `undo_delivery(*,work_dir)` 整目录撤销。`convert.py` 只做薄接点，re-export 符号身份不变。
