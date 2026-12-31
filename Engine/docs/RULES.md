# 规范与判据汇编（RULES）

> **这份文件回答什么**：编辑部/本工具的**判据**分别是什么、**哪份代码说了算**、对应哪条案例。
> 案例条目（`docs/cases/`）记的是「为什么这么定」的**证据与实测数字**；本文件记的是**当前有效的口径**，
> 并用「权威实现」一列指向真正说了算的代码——**规范以代码为准，本文只做索引与摘编**。
> 两边冲突时：先跑 `tests/*.py` 与 `out/docx_audit.csv` 复核，再改代码，最后回来改这里。
>
> **纪律**：① 本文件里凡是标「照抄」的段落都是从案例条目**逐字**摘来的（含数字），改了就是改了历史，
> 要改请在原条目下追加新条目；② 不复制整份规则——`slcn/bibnorm.py` / `slcn/refmark.py` 才是权威，
> 这里只写「看哪一行、依据是哪条案例」；③ 所有**会变的数字**（测试项数、普查计数、相似度、占位符处数）
> 都不许手抄，由 `tools/gen_docs.py` 注入到 `README.md` 的 AUTO 块，见 README「当前状态」。

## 初排稿件类型

显式选择文章、访谈时，`\myarticletype` 取 `original`。显式选择书评时取 `bookreview`。书评标题写入 `\mytitle`，所评书的著录写入 `\reviewbooktitle`，无译版时 `\reviewbooktitleEN` 为 `null`。书目中的著者不能作为书评人或自动命名依据。书评采用模板的书评标题页，文后署名，省去责任编辑和另一语种摘要页。见 `convert.py`、`slcn/build.py`。

## 一、权威实现清单（先看这张表）

| 规范领域 | 权威实现（代码说了算） | 人读的规范文本 | 案例条目 |
|---|---|---|---|
| 字段三态 `ok`/`fail`/`absent`、体例签名 | `docx_audit.py`（`evidence()` / `entry_style()` / `classify_bib()` / `head_kinds()`） | 本文 §二、§三；`out/docx_audit.txt` 文末「判据」节 | 第 44/48/53/56/60 条 |
| 解析失败不再静默：占位符 + 覆盖键 | `slcn/build.py`（`is_parsed()` / `PLACEHOLDER_TMPL` / `REQUIRED_FIELDS` / `OVERRIDE_KEYS`） | 本文 §六 | 第 46 条（GUI 入口见第 47 条） |
| 编辑部 bib 规范（写进任务书、也是给 AI 的 system prompt） | `slcn/refmark.py`（`SPEC_MD` / `SOURCES_MD` / `FORMAT_MD`；⑪ 逐条请求 = `entry_prompt()`） | 本文 §五 | 第 41/61/68 条 |
| **条目 → 源稿原文**的映射（任务书「源稿原文」行与 AI 预跑都用它） | `slcn/docxsource.py`（`DocxDoc.ref_raw_by_key` / `_numbered_refs`）、`slcn/footref.py`（`split_numbered_raw`）、`slcn/build.py`（`BuildResult.ref_raw_lines` / `ref_raw_by_key`）、`slcn/refmark.py`（`_norm_raw_line` / `_entry_block`） | 本文 §五 | 第 68 条 |
| bib 归一化 / `userf` / `\bibitem` 转换 | `slcn/bibnorm.py`（`detect_userf()` / `normalize_bib()` / `_clean_field_value()` / `DROP_FIELDS`） | 本文 §四.1 | 第 20/32 条 |
| **正式发表条目的 DOI/网址渲染规范**（B-189，2026-10-22 用户拍板） | `slcn/bibnorm.py`（`is_online_resource()` / `strip_published_urls_fields()` / `strip_published_urls()`；`normalize_bib(strip_urls=True)`）+ `slcn/build.py`（两通道产物写出）+ `编辑笔记/模板文件/SLCN-MIX.sty` / `SLEN.sty`（`\AtEveryBibitem` 兜底） | 本文 §四.10 | —（B-189） |
| **bib 整行注释不算条目**（第 133 条） | `slcn/bibnorm.py`（`strip_bib_comments()` / `split_entries()`） | 本文 §四.8 | 第 133 条 |
| **参考文献附件的选择/校验/合并**（第 134 条） | `convert.py`（`real_bib_path()` / `bib_attachment_entries()` / `merge_bib_attachment()` / `bib_entry_structurally_safe()`）、`slcn/multisource.py`（`select_refs_attachment()` / `text_attachment_issue()` / `bib_attachment_issue()` / `looks_like_bibtex()`） | 本文 §四.9 | 第 134 条 |
| **AI 结果并入 `reference.bib`**（2026-10-15） | `slcn/aibib.py`（`merge()` / 注释归位 / 字段顺序重排 / `render_merge_section()`；手动通道 = `merge_returned_bib()` / `apply_merge_to_file()` / `write_merge_record()`）+ `convert.py`（`apply_ai_merge()`，回滚副本 `reference.bib.ai前`）+ `checkbib.py --merge-into` | 本文 §五 | 第 64/65 条 |
| **英文作者一律倒装**（2026-10-15） | `slcn/bibnorm.py`（`normalize_author_field()` / `author_is_inverted()`）+ `slcn/bibcheck.py`（`author_form_issues()` / `translation_marking_issues()` / `author_has_role_mark()`）+ `tests/test_authornorm.py` | 本文 §四.7 | 第 63/64 条 |
| 字段完整性 + 类型统一 + 引用双向核对 | `slcn/bibcheck.py`（`REQUIRED` / `TYPE_ALIASES` / `check()` / `check_citations()`） | 本文 §四.2–4 | 第 21/22/25/26 条 |
| **正文「（作者 年份）」→ `\parencite{key}`**（人年制通道的引用点匹配） | `slcn/docxsource.py`（`link_citations()` / `_year_fallback_evidence()`；索引 = `RefEntry.surname` × 年） | 本文 §六「引用点未匹配」 | 第 73 条 |
| **英文稿脚注/参考文献/小标题判据**（第 121 条） | `slcn/docxsource.py`（`_entry_is_note_only()` / `_looks_short_bibliographic_note()` / `_parse_reference_line_en_fullname()` / `classify_en_heading()` / `_looks_plain_en_title()`；只对全英文稿生效，中文稿逐字节不变） | 本文 §一；`docs/GUIDE.md` §3.11 | 第 121 条 |
| **LaTeX 正文图片复制 / 无花括号新命令 / `\bibliographystyle` 截断**（第 121 条） | `slcn/latex.py`（`copy_referenced_graphics()` / `find_all_macros()`）、`slcn/sources.py`、`slcn/build.py` | `docs/GUIDE.md` §3.1 | 第 121 条 |
| **英文省略号后紧跟字母要隔离**（第 121 条） | `slcn/rules.py::en-ellipsis-letter`（只在后接字母时写 `\ldots{}`，其余逐字节不变） | `docs/GUIDE.md` §3.1 | 第 121 条 |
| **LaTeX 自定义定义的位置**（第 130 条，本地 sty/cls/def/cfg、`\newcounter`、本地包行、正文区、缺失预检） | `slcn/preamble.py`（`local_support_files()` / `scan_support_definitions()` / `missing_environments()` / `plan_migration(source_dir=)`）、`slcn/build.py`（②′ 与 ⑤） | 本文 §八；`docs/GUIDE.md` §3.1 | 第 130 条 |
| **参考文献键的生成与稳定性**（钉死「不可复现」） | `slcn/docxsource.py`（`make_key()` / `_make_key_core()` / `_dedupe_keys()` / `_strip_zero_width()`；兜底键用 `zlib.crc32`，**不许**用内置 `hash()`） | 本文 §四.2 末「键的稳定性」 | 第 74 条 |
| **第一作者单位**（脚注「作者简介」句里也抓） | `slcn/docxsource.py`（`_clean_affil_line()` = 旧口径 `_clean_affil_line_strict()` 优先，空了才走 `_clean_affil_by_sentence()`） | `docs/GUIDE.md`「GUI 各页速查」 | 第 75 条 |
| **Word 通道的英文元数据第二源** | `slcn/sources.py`（`en_metadata_sheet()`）+ `slcn/build.py`（`build_docx(metadata_path=…)` / `_merge_en_metadata_source()`）+ `convert.py`（`find_en_metadata()` / `mark_en_abstract_roles()`） | `docs/GUIDE.md` §3.8 | 第 76 条 |
| 编辑交回的 `.bib` 回读校验（离线） | `checkbib.py`（薄壳：退出码 0/1/2；`--merge-into` 时 0/1 = 未改动/已并入）+ `slcn/bibparse.py`（唯一一份健壮解析器）+ `slcn/bibreport.py`（报告）+ `tests/test_checkbib.py`、`tests/test_merge_into.py` | 本文 §四.6 | 第 55/57/64 条 |
| 引用/脚注排版规范（《排校手册》） | `编辑笔记/排版手册/排校手册.pdf`、`编辑笔记/排版手册/排版手册源码/edit_handbook.tex`；宏在 `编辑笔记/模板文件/SLCN-MIX.sty` | 本文 §四.5 | 第 33/34 条 |
| 模板选择与 `\usepackage` 同步 | `slcn/templates.py`（`resolve()` / `sync_package_line()` / `_find_repo_dir()`） | `docs/GUIDE.md`「二、模板选择」 | — |
| 输出目录命名 / 覆盖判定 / 清理 | `slcn/naming.py`、`convert.py: is_own_product()`、`slcn/clean.py` | `docs/GUIDE.md`「3.1 / 3.2」 | — |
| **日常清理（daily）：可再生性判据 / 保护面 / 可恢复批次**（B-3xx） | `slcn/clean_daily.py`（`scan_daily()` / `run_daily()` / `restore_daily()`；唯一候选器）、`cleantemp.py --mode daily` | 本文 §十三；`docs/GUIDE.md` §3.12；`docs/ENGINE_API.md` §五 | `tests/test_clean_daily.py`（T1/T2 10 组） |
| **生成目录（栏目启用/专辑全收/英文栏目标签/两行缩进）** | `slcn/toc.py`（`TocSettings.column_validation_error()` / `is_column_enabled` / `in_toc` / `english_column_title` / `chinese_entry()` / `_log_layout_guard()`）、`slcn/toctemplate.py`（`make_column_block()`）、`toc.py`（CLI 退出码） | 本文 §十二；`docs/ENGINE_API.md` §五 `toc.py` | B-363 / B-364（本节按 2026-11-06 用户拍板） |
---

## 二、体例签名表（普查怎么给一篇稿子「定体例」）

**判据一律是启发式**，且刻意保守 —— 「宁可少扣作者帽子，也不把责任推给作者」。
权威实现在 `docx_audit.py`，完整判据文本由它写进 `out/docx_audit.txt` 的「判据」一节。
（照抄 `docx_audit.py` docstring ③）

> 体例判定一律是**启发式**：先按条目/段落签名分类，再按篇取 ≥60% 多数票，
> 拿不到多数票的归 `其他*`，不硬猜。

| 大类 | 签名（决定性的形态） | 篇数（132 份源稿口径） | 权威函数 |
|---|---|---|---|
| 节标题 · `N 空格` | `1 引言`、`2 否定` | 41 篇（按篇取最高层级） | `docx_audit.py: head_kinds()` + `primary_heading_style()` |
| 节标题 · `N紧跟汉字` | `1示例悖论` | 2 篇 | 同上 |
| 节标题 · `一、` | `一、引言` | 28 篇 | 同上 |
| 节标题 · `N. 空格` | `1. Introduction` | 12 篇（英文稿主力） | 同上 |
| 节标题 · `N.M` | `2.1 ...` | 2 篇 | 同上 |
| 节标题 · `无标题` | 一篇都没有编号标题 | 47 篇 | 同上 |
| 文献 · `脚注体例` | 文末**没有**条目清单，条目不来自清单而来自脚注 | 14 篇 | `docx_audit.py: classify_bib()` |
| 文献 · `编号+引号题名` | `[N] 作者, 年, "题名", …`（期刊条目加引号） | 32 篇 | 同上（单条签名 `entry_style()`） |
| 文献 · `编号+西文人年(无引号)` | 同一份 `[N] …` 清单，题名不加引号 | 7 篇 | 同上 |
| 文献 · `GB/T7714标记` | `作者. 题名[M]. 出版地: 出版社, 年.` | 6 篇 | 同上 |
| 文献 · `人年制无编号` | `A. Capone, 2019, 题名, 出版地: 出版社` | 37 篇 | 同上 |
| 文献 · `其他:N.式编号` | `N.` 式编号清单（全库 1 篇） | 1 篇 | 同上 |
| 文献 · `其他:混排` | 篇内条目体例拿不到 60% 多数票 | —（见长尾清单⑥） | 同上 |
| 文献 · `无参考文献` | 文末无清单、也无脚注式文献 | 35 篇 | 同上 |

**粗族**（决定「要不要写兼容」看这张）：编号式人年清单 39 篇 / 人年制无编号 37 篇 /
无参考文献 35 篇 / 脚注体例 14 篇 / GB/T 7714 6 篇 / 其他 1 篇。
b 与 d **不是两种排版体例**，而是同一份清单的两种题名写法，同一篇里并存是常态（照抄第 44 条注）。

**普查的两条口径**（看数字前先看它，权威在 `docx_audit.py` docstring ①②）：

1. **范围**：只扫 `<期号>/<稿件>/*.docx` 与 `<期号>/<稿件>/original/**/*.docx`，
   跳过 `._*` / `~$*` / `.*` / `__MACOSX`；两处之外的 65 份 docx **不计入分母**，
   只在报告附录⑧给聚合结果（免得把「没扫到」误读成「不存在」）。
2. **分母按文件计**（132 份，不按稿件去重）；级别 ≥60% 多数票，否则 `其他*`。

---

## 三、字段三态口径：`ok` / `fail` / `absent`

（照抄第 44 条；权威实现：`docx_audit.py: evidence()` → `audit_one()`，列写进 `out/docx_audit.csv`）

| 状态 | 含义 | 该怎么办 |
|---|---|---|
| `ok` | 解析拿到了 | — |
| `fail` | 原文有证据、解析没拿到 | **解析失败，值得写兼容** |
| `absent` | 原文也没有证据 | **本来就没有，不必写兼容** |

三种状态**互斥、相加 = 篇数**。证据判据保守：`email` / 摘要 / 关键词的判据很硬（裸邮箱、标签），
`author` / 单位 / `title_en` 是形态判据，`fail` 里可能混少量误报 → 报告逐条给出文件名便于抽查。

**CSV 的 9 个三态列**（照抄第 48 条；权威实现：`docx_audit.py` 的 `CSV_COLUMNS` + `write_csv()`）：

```text
# 明细：每篇一行，26 列 = 前 17 列（原有，位置不动）+ 末尾 9 个三态列
# 三态列 ∈ {ok, fail, absent}：`fail` = 原稿有、解析器没拿到；`absent` = 原稿本来就没有。
```

- 列名 `<field>_state`（`title_state` … `abstract_en_state`），值 ∈ `{ok, fail, absent}`，**与 `<field>_ok` 同源**（`ok` ⇔ `1`）；
- **追加在末尾**，前 17 列位置不动 → 按列号取值的老消费者不会错位；
- 9 个字段：题名 / 副标题 / 作者 / 单位 / 邮箱 / 中文摘要 / 中文关键词 / 英文题名 / 英文摘要；
- 计数：字面写「只有 `_ok` 列时 `fail` 与 `absent` 都是 0」这种指引落不了地，才补的三态列。

> ⚠️ **判据会骗人，交叉验证**：第 53 条发现 `w:footnoteReference w:id="0"` 被误丢，
> 导致 3 行本该 `fail` 的被记成 `absent` —— 所以**三态一旦修了，必须重生成普查并做逐行 diff**，
> 确认「变坏迁移 = 0」（`ok→fail` / `fail→absent` / `ok→absent` 合计为 0）。

---

## 四、bib 规范

### 1. 所引版本、`userf` 与正文题名对照

- **文末著录**：以实际引用版本为准，不取决于稿件语种或正文是否提及中文姓名、题名。中文文献的作者、题名、刊名、出版地和出版社用中文原始信息，不附拼音、自译、双语对照或 `(in Chinese)`。正式译本按译本语种著录，保留译者、版次与出版信息。纯中文标 `userf = {cn}`，日文沿用 `jp`，纯英文不填，有原始依据的混排不加 `cn`。版本或语种不明时保留原值待核，不凭姓名、机构或个别汉字推断。原题中的外语词、字母和缩写照录，不据此认定有对照译名。仅在核实为额外附加的对照文字时建议修正，交编辑审阅。不据此拦截入藏或批量迁移。
- **正文译名**：按每篇、每部作品核准版本，首次写出译名时核对原题。英文书名用斜体、篇名用引号，译名后空一格接正体中文原题，不加书名号或括号；中文译名后用全角圆括号附英文原题。只提作者、理论、编号、原题或已有对照、再次出现时不补。`slcn/mix_rules.py` 提供新旧文献任务书共用的著录规则；正文规则仅随有正文单元的初排检查提供，只报告问题，片段不推断首次，不追加材料。
- **本地格式化**（`slcn/bibnorm.py: detect_userf()`）：仅按外观补缺，不核定所引版本。含假名 → `jp`；`is_mix_entry()` 识别既有双语格式（逐人“拼音姓 中文全名, 名缩写”且题名为“英文题名 中文原题”）→ 不补 `userf`；若仅题名中有汉字且兼有拉丁字母，姓名没有汉字线索，不自动补 `cn`，回读也不强制要求；其余含汉字 → `cn`；纯英文 → 不填。以 `author` 为准，缺作者时编者仅作普通语种线索。显式标记保留。非标准混排可能误判，须人工核对标记和姓名分隔。
  ⚠️ **只按「作者 + 题名」判断，不要把 `note`/出版信息算进来** —— 英文条目里常夹着中文译者信息，
  会让纯英文条目被误判成 `cn`（实测 `Haack1978` / `Kripke2024` / `Maddy2002` 就这么错判过）。
- 为什么：`编辑笔记/模板文件/SLCN-MIX.sty` 的 `\cegen` 按 `userf` 决定输出中文标点（、。）还是英文（, .）；
  不填就按英文排。
- 历史验证（引入 mix 前）：以人工已标注的 1642 条为基准，判定一致 1640 条 = **99.9%**；
  `normalize_bib()` 会自动给漏填的中文条目补上（全库 82 条）。
- 键生成：中文作者用 `pypinyin` → `LiLei2005` 这种形态；**键只需内部自洽**（第 3 条）。

### 2. 字段完整性 + 类型统一

**核实范围 = 所有字段（2026-10-15，第 69 条）**

（权威实现 `slcn/refmark.py: SPEC_MD` 第一节第 2 条第一项 + `SOURCES_MD` + `FORMAT_MD` 第 11 条；
**规范正文不在这里复制**，这里只记口径与理由）

- **要核的字段**：author / title / **类型** / journal 或 booktitle / volume / number /
  pages / publisher / address / edition / year —— **一个都不许跳过**。
  为什么写死范围：编辑与 AI 都习惯只看显眼的卷/期，而 `address`（全库 `@book` 出现率仅 61%）、
  `edition`、**类型**恰恰最容易错；类型判错还会把整条的必备字段表整表换掉（本文件上表）。
- **铁律不变**：**只写来源确认过的值**；来源里查不到的字段**照旧省略**，并在条目上方写
  `% ⚠ 待核实：<字段>（原因）`——「编错的卷号比空缺更糟」。核实 ≠ 补全。
- **来源标注（新的可审计线索）**：每条**核实过的**条目上方写一行
  `% 来源：<官方页面 URL 或来源说明>`（与「待核实」同一落点：bibtex 代码块**内部**、
  紧挨条目的上一行）。**拿不到 URL 就写来源说明，绝不许编一个像 URL 的字符串**；
  只有真核过的条目才写——给没核过的条目写 `% 来源：` 等于给编辑一个假的信任信号。
  合并时这一行**随条目一起保留**（`slcn/aibib.py: _entry_block()` 收「紧邻条目的整行 `%` 注释」
  并归位到条目上方；回归见 `tests/test_llm_responses.py` 的 (f) 组）。
- **检索状态的可追溯性（第 69 条）**：一次运行到底「联网核实过」还是「模型凭记忆写的」，
  由三处**同一句话**写明（`convert.py: channel_provenance()` 是唯一出处）：
  ① 控制台 `本次核实通道：…`；② 任务书头部的同一行；③ 任务书「**六、合并记录**」里那条
  `- **本次核实通道：…**`。**只写通道不够**：开了检索但收到 **0 个 `web_search_call`** 时，
  那句话必须写成「**检索证据 0 个 → 本次结果按凭记忆对待**」——开关状态**不许**冒充已联网
  （如 DeepSeek 的 `deepseek-flash` 仍把 `web_search` 列为「忽略」的内置工具，不报错也不检索；
  `deepseek-v4-pro` 则会真检索）。
- **请求形状可配，判据不可配（第 70 条）**：responses 通道的工具类型名与路径改成配置
  （`SLCN_LLM_SEARCH_TOOL` / `SLCN_LLM_RESPONSES_PATH`，或 `--llm-search-tool` /
  `--llm-responses-path`；默认 `web_search` / `/responses`，**默认时 URL 与请求体逐字节不变**）。
  口径：这两个旋钮只改「发什么请求」，**不改**「怎么判断端点会不会联网」——
  判据**永远**是回复里有没有 `web_search_call`，与工具叫什么都不相干；日志/任务书里那行
  `本次核实通道：responses + <实际配置的工具名>（已启用联网检索）` 写的也是配置值
  （权威实现 `slcn/llm.py: resolve_search_tool()` / `resolve_responses_path()`；
  用法见 `docs/GUIDE.md` §3.7，回归见 `tests/test_llm_knobs.py`）。
- **自动检索证据是「附加线索」，不是产物（第 71 条起，`--search-refs`）**：默认关闭；
  不开启时任务书 / `reference.bib` / `.tex` 与从前**逐字节相同**（回归见
  `tests/test_search_refs.py` (h) 组：默认一次检索请求都不发）。证据来自 DeepSeek 独立
  Search API（`slcn/search.py`），只写进任务书，**不改模型提示词**。判分口径
  （标题相似度 0.55 + 作者 0.15 + 年份 0.10 + 刊名 0.10 + 域名层级 0.10；阈值
  0.75=「检索到」/ 0.55=「需判断」）属于**判据**，改动须有真实稿件对照；
  「未查到」必须回显用过的 query，**不许**写成「文献不存在」；query 含题名/作者/刊名
  （隐私口径见 `docs/GUIDE.md` §3.10）。
- **证据注入与来源 URL 白名单（第 72 条起，P2）**：开了 `--search-refs` 时，P1 的证据要以
  **数据**形式注入逐条提示词（规则：只依据证据、不得编造来源、证据「未查到」时按查不到处理），
  且合并前必须校验 `% 来源：` 行的 http(s) URL **全部属于本次实际检索到的来源**
  （本次**全部**检索结果 URL ∪ 内置检索 `url_citation`；比较口径：忽略片段/查询参数/端口/
  末尾斜杠，按「域名 + 路径前缀」判同一来源——逐字比较会误伤真实来源的 URL 变体，
  2026-10-17 真 API 验收实测 7/22 误伤、修正后 22/22 通过）；换域名/换路径视为无法核实，
  该条**不并入**
  （原文逐字节未动），原因写进任务书「六、合并记录」。白名单是第 72 条起的**第五条**硬保障，
  与「key 不可改 / 恰好一条 / 不增删条目 / 未返回条目不动」并存；「来源说明」（无 URL）照旧放行。
  默认关闭时提示词与产物与从前逐字节相同（回归见 `tests/test_evidence_injection.py`）。
- **核实条目范围 = 正文引用到的键（第 128 条，2026-10-18）**：任务书逐条清单、`--search-refs`
  检索与 AI 预跑**默认只覆盖正文引用到的条目**（LaTeX / Word 都以**产物 `.tex`** 的引用命令
  为准；`\nocite{*}` = 全量，BibTeX 语义如此）。正文解析不出引用键时**退回全量 + 警告**
  （不许静默「一条都不核」）；全量必须 `--verify-all-refs` 显式承认，本次条数默认上限
  `--verify-max`（120，`0` = 不限），超了退出 2、先看账再花钱。⚠️ 这是**条目范围**的口径，
  与上面的「核实范围 = 所有字段」（第 69 条，字段粒度）**不是一回事**，两者并存。
  权威实现 `slcn/refmark.py: resolve_verify_scope()`（范围判定只有这一份）；
  用法见 `docs/GUIDE.md` §3.10，回归见 `tests/test_verify_scope.py`。
- **先查编辑部引用库，命中已核实 → 跳过检索与 AI（第 129 条，2026-10-18）**：核实链路
  （`convert.py` ⑪，`--verify-refs` / `--verify-plan`）默认先查**编辑部自己的引用库**
  （私有笔记仓 `EditToolBox-notes/bib_db/bibliography.jsonl`；来源 = 往期已出版期的成品 bib）。
  判定**保守**（误判比漏查更糟）：只有 ① DOI 精确命中 `verified=true` 记录、或
  ② 题名高置信（bibdb 的 0.90 阈值）+ 第一作者姓/年份相容 + `verified=true` 才算
  **安全命中**，该键**不调 Search API、不调 AI**；**key 命中只算候选**（key 多为 per-paper）
  仍走检索/AI；库内未核实/低置信同样只算候选。安全命中**不改 `reference.bib`**：库版本与
  稿件条目的字段差异只写进任务书「五、库内已核实（无需再查）」，由编辑裁决；
  「六、合并记录」把「库内命中（未调 AI）」与「正文未引用（范围外）」分开统计。
  默认口径 = 执行核实且默认库存在时**自动启用**（库/笔记仓不存在时静默跳过；显式
  `--bibdb` / `--bibdb-path` 才告警），`--no-bibdb` 显式关；**不核实路径逐字节不变**。
  权威实现 `slcn/bibdb.py: Store.match_reference()`（判定只有这一份）＋
  `slcn/bibdb.py: default_db_path()`（库位置锚点）；
  用法见 `docs/GUIDE.md` §3.10，回归见 `tests/test_bibdb_verify.py`。


（照抄第 21 条；权威实现 `slcn/bibcheck.py: REQUIRED` / `check()` / `unify_types()`）

| 类型 | 必备字段 | 实测出现率（全库 193 个 bib ≈9000 条） |
|---|---|---|
| `article` | author title year journal **volume number pages** | 100/100/100/98/**87/75/94**% |
| `book` | author title year publisher **address** | 99/100/99/99/**61**% |
| `incollection` | title author booktitle year publisher **pages** | 100/100/100/99/95/**68**% |
| `inproceedings` | author title booktitle year **pages** | 100/100/88/90/**78**% |
| `thesis`（中文学位论文） | author title **type** **institution** | 100/100/**97/92**% |
| `phdthesis` | author title **school** year | 100/100/**93**/100% |

类型统一（往期写法，`TYPE_ALIASES`）：`@conference` → `@inproceedings`；
中文学位论文用 `@thesis` + `type`（硕士/博士学位论文）+ `institution` + `date`；
英文学位论文用 `@phdthesis`/`@mastersthesis` + `school` + `year`。
产出 `<Name>_参考文献核对.txt`，**只报告不擅自改内容**——缺什么报什么，由编辑补。

**《斯坦福哲学百科》（SEP）词条：固定形状（第 84 条，2026-10-15 编辑部定）**

权威文本在 `slcn/refmark.py`（第一节第 2 条，那份同时是给 AI 的规范），这里只记要点：

```bibtex
@incollection{Steinberger2022,
  author    = {Steinberger, F.},
  title     = {The Normative Status of Logic},
  booktitle = {The Stanford Encyclopedia of Philosophy},
  editor    = {Zalta, E. N. and Nodelman, U.},
  edition   = {Winter 2022},
  publisher = {Metaphysics Research Lab, Stanford University},
  year      = {2022},
  url       = {https://plato.stanford.edu/archives/win2022/entries/logic-normative/}
}
```

- **类型固定 `@incollection`**；`booktitle` / `publisher` 逐字如上；`editor` 照**该版存档页**写
  （历年编者不同：近年是 Zalta + Nodelman，更早只有 Zalta）。
- **`edition` = 存档季节 + 年份**（`Winter 2022`）；**官网写了才写，没写不补**，不许从 URL 推。
- **`url` 必须是带 `archives/` 的永久链接**，季节/年份与 `edition` 一致。
- **不写 `pages`**（词条没有页码）、**不写 `address`**。
- **判据例外（实现）**：`slcn/bibcheck.py: is_sep_entry()` 命中时把 `pages` 从 must 里去掉，
  否则每条 SEP 都会永远报「必补 pages」，编辑照着报错只会去编一个页码出来。
  判据只看 `booktitle`（不看 key），且**容忍保护花括号**（官网写 `The {Stanford} Encyclopedia…`）。
- **取数**：用词条页**自带的官方 BibTeX**，再按 `refmark` 那张对照表改形状
  （`howpublished` → `url`、去掉保护花括号、删 `urldate`、**key 换成我们的**）。
  规范化实现见 `slcn/bibnorm.py: _sep_fixup()`（**只对 SEP 生效**，非 SEP 条目逐字节不变）。
- ⚠️ **作者/编者的倒装**：仍按 §四.7 一律倒装。往期成品里有不倒装的写法（`10 Lei_Li` 那份 bib），
  **两种写法印出来完全一样**——SLCN 样式统一按「名首字母. 姓」排印（2026-10-15 用成品 PDF 核对：
  Lei_Li 印 `F. Steinberger`、Meimei_Han 印 `T. Burge`，两边源文件的写法相反）。所以不必为此改规范。

**字段里的保护与固定写法（第 85 条，2026-10-15 编辑部定；权威文本 `slcn/refmark.py` 第一节第 2 条）**

**为什么必须保护——机制在 `编辑笔记/模板文件/SLCN-MIX.sty:733`，不是风格偏好：**

```latex
\DeclareFieldFormat[article,inproceedings,incollection,misc]{title}
    {\cegen{“#1”}{``\MakeSentenceCase{#1}''}}
```

`\cegen{中文}{英文}` 按 `userf` 选分支 ⇒ **只有不带 `userf = {cn}` 的条目**才会被 `\MakeSentenceCase`
处理，**没被 `{}` 保护的大写字母会被压成小写**（成品 PDF 实证：`{Two Dogmas of {E}mpiricism}`
漏掉 `{E}` 后印成 `…of empiricism`）。四类要保护（**只裹住那一个字母**）：

| # | 保护什么 | 例子 |
|---|---|---|
| 1 | 专名 / 术语首字母 | `title = {Two Dogmas of {E}mpiricism}` |
| 2 | 副标题（冒号后）首字母 | `title = {A Cognitive Approach to Human Communication: {A}n Action Assembly Theory}` |
| 3 | 罗马数字 / 编号 / 单字母变量 | `Part {I}`、`Generalizing {L}` |
| 4 | 标题里不想被当正文的括号说明 | `\textup{(}14th Edition \textup{)}` |

`@book` 的标题**不做**句首大写（只加斜体），中文条目（`userf = {cn}`）也不做 ⇒ 这两类不需要保护。

**另两条固定写法：**

- **英文书籍的版次写进 `title`**：`title = {The Uses of Argument, (Updated Edition)}`
  （**不单列 `edition`**；模板 `reference.bib` 里一个 `edition` 字段都没有）。
  ⚠️ **SEP 词条例外**：它的 `edition` 是存档季节 + 年份，照旧单列（第 84 条）。
- **只有编者、没有作者的书**：编者写进 `author`，**外层多套一层花括号**并加 `(eds.)`：
  `author = {{F. H. van Eemeren and P. Wu~(eds.)}}`（编者 > 3 人缩为 2–3 人）。
  单列 `editor` 只用于「有作者、另有编者」的情形。
- **作者 > 4 人 / 编者 > 3 人**（《排校手册》§校对规范·参考文献第 2 条）写 `{D. Lewis and others}`。
  分工：**编文集**（只有编者）用 `(eds.)` 形态；**普通多作者**的长名单用 `and others`。

**判据**：`slcn/bibcheck.py: style_form_issues()`（nice 级提示，由 `slcn/bibreport.py` 汇入回读校验报告）。
⚠️ 它**刻意不并进 `check()`** —— `check()` 喂的是冻结基线 `out/docx_audit.csv`（见本文件里
`author_form_issues` 那段注释的同一个理由）。回归见 `tests/test_bib_protection_forms.py`。

**键的稳定性（硬要求，第 74 条；权威实现 `slcn/docxsource.py: make_key()`）**

- **同一份源稿、同一版代码，两次运行的 bib 键必须逐个相同**。键进正文的 `\parencite{…}`，
  键一变，「两次运行的产物」与「`reference.bib.ai前` = 合并前那份」这两条比对就全部失效。
- 因此生成键**不许**用 Python 内置 `hash()`（受 `PYTHONHASHSEED` 随机化，**逐进程不同**）：
  兜底键用 `zlib.crc32(...)` 这类确定性函数。
- 分类前要**容忍不可见字符**：作者串可能以 U+FEFF / 零宽字符开头（Word 复制粘贴带来的），
  那会让「以 ASCII 字母开头」的判断失配。口径是**先按原串分类、判不出再剥零宽重判**
  （顺序不能反：反了会改掉「名字中间夹零宽」的既有键），仍判不出才走兜底。
- 反例（必须守住）：**既有的非兜底键逐字不变**（`LiLei2005` / `BeallRestall2006` / `Russell1918`…）；
  回归见 `tests/test_bib_key_determinism.py`（含跨进程对照）。

### 3. 引用双向核对：三类问题

（照抄第 22 条；权威实现 `slcn/bibcheck.py: check_citations()`）

| 类型 | 说明 |
|---|---|
| ① **悬空引用** | 正文引了 `\parencite{key}` 但 bib 里没有 |
| ② **冗余条目** | bib 里有但正文从未引用 |
| ③ **疑似漏引** | 正文把主张归给某作者（`X提出…`）却无引用 |

⚠️ **③ 的判据必须收得很紧**：只在「作者名 + 归因动词」（提出/认为/指出/主张/论证…）时才报，并按键+位置去重 ——
早期版本只要出现作者名就报，误报极多。③ 的样板案例见第 22 条（`Lei_Li` 的「李雷提出社会历史因果描述论」）。

**未匹配的引用点**（另一条线：正文「（作者 年份）」→ `\parencite{key}`，权威实现
`slcn/docxsource.py: link_citations()`，只在**人年制**通道跑）。口径三条：

1. **匹配依据只能是「姓 + 年」**（含中文译名表、`TRANSLATED_NAMES`）。**「该年份在表里唯一」
   本身不是依据**——它只是候选范围。
2. 姓+年落空后，只有拿到**姓名证据**才允许按「年份唯一」兜底（`_year_fallback_evidence()`：
   条目的姓作为词元出现在引用名里 / 条目作者整串出现在引用名里 / 引用名出现在条目作者串里，
   西文按**词边界**，防 `Li` 命中 `Little`）。命中要留警示日志。
3. 没有证据就**原样保留并进 `unmatched`**（绝不静默换成同年的另一篇文献）。
   这条是第 73 条的教训：`（Williamson 2017）` 曾被硬配成 `\parencite{Hjortland2017}`，
   而真正的 `Williamson2007` 反倒从未被引用、印出来的文献表少一条。

**括号式拉丁双作者引用**：普通正文中以 `&`、`\&` 或 `and` 连接的明确双作者，引用条目须恰有两位作者，
规范化后的两姓及顺序一致、完整四位年份（可带 `a`/`b` 后缀）完全相等且只对应唯一 key，才替换。
零候选或多 key 候选原样保留并进现有 `unmatched`，在现有 `logs` 记 INFO；不按首作者或年份猜测，refs 换序不影响选择。
保留既有 `\parencite`、外层括号与页码等定位符输出格式；其余括号识别、单作者、中文与翻译名等旧口径不变。

**叙述式双作者引用**（Word 人年制，`slcn/wordcitebody.py: link_citations()`）：只识别普通正文的两位拉丁作者，
以 `&`、`\&` 或 `and` 连接，后接成对半角或全角括号包住的完整四位年份（可带 `a`/`b` 后缀）。
作者间单次行断可续接，空行为段落边界。
复用现有姓名规范化；引用条目须恰有两位作者，两姓及顺序一致、完整年份（含后缀）完全相等且只对应唯一 key，
才将整处替换为 `\textcite{key}`，保留行文主语语义。

- 零候选或多 key 候选原样保留并进现有 `unmatched`，在现有 `logs` 记 INFO；不按年份或首作者猜测。
- 复用 `_unwritable_mask` 保护整个匹配区间；与数学、verbatim/verb、TeX 注释、已有 cite 参数等保护区任一点相交即不改写。
- 姓名按词边界匹配，不从三作者表达截取双作者，不扩展 `et al.`；重复处理幂等，括号式输出格式不变，明确双作者候选选择按上段。

**回归**：`tests/test_narrative_author_year_citations.py`（匿名合成夹具）。

### 4. 核对口径：区分「未结构化」与「真缺字段」

（照抄第 25 条；权威实现 `slcn/bibcheck.py: check()` + `slcn/footref.py`）

脚注体例的参考文献解析不出来时，**按设计整条塞进 `note`**；核对器若看到没有 `author`/`title` 就报「必补」，
会把数字**虚高一倍**（第一版报 2071 项，其中一篇 44 条的稿子报出 84 项）。修正为分开统计后：

| | 修正前 | **修正后** |
|---|---|---|
| 总必补字段 | 2071 | **1339** |
| `year` | 319 | **75** |
| `author` | 318 | **74** |
| `title` | 312 | **68** |
| `number` | 454 | **454**（不变） |
| `address` / `pages` / `volume` | 228/176/169 | **不变** |
| 未结构化（新增单列） | — | **244 条（10%）** |

`author`/`title`/`year` 的虚高被剔除，而 `number`/`address`/`pages`/`volume` **纹丝不动**
—— 说明后者是**真缺字段**。那 244 条「整条在 note 里」的条目按三类拆（`slcn/footref.py`，第 26 条）。

### 5. 《排校手册》：引用 / 脚注 / 排版规范

来源（权威文本）：`编辑笔记/排版手册/排版手册源码/edit_handbook.tex` 第 276–330 行；
成稿版 `编辑笔记/排版手册/排校手册.pdf`（11 页，**比源码多出好几节**）。
模板专用宏在 `编辑笔记/模板文件/SLCN-MIX.sty`（第 40–43 行）：

```latex
\newcommand{\ct}[1]{\textup{\raise0.1em\hbox{[}\cite{#1}\raise0.1em\hbox{]}}}  % → [1]
\newcommand{\pct}[1]{\textup{（\ct{#1}）}}                                   % → （[1]）
\newcommand{\pcp}[2]{\textup{（\ct{#1}，第#2页）}}                           % → （[1]，第N页）
```

**脚注规范**（照抄第 33 条）：

| # | 规则 |
|---|---|
| 1 | 脚注在**逗号处则放于逗号前**，在**句号处则放于句号后** |
| 2 | 一句话有两处脚注且各对应一部分时，**都放在标点前面** |
| 3 | 句号后的脚注**又紧跟汉字**时，需加 `\,` 调整间隔 |
| 4 | **表格中的脚注会被吞掉**，须改用 `\footnotemark` + 表格后 `\footnotetext` |
| 5 | 脚注内容要**以句号结尾**（「没有句号的脚注是不完整的」） |

**文献引用规范**（照抄第 33 条）：

| # | 规则 |
|---|---|
| 1 | 参考文献位置与脚注同理：**通常放在逗号前 / 句号后** |
| 2 | 一般情况下文献**直接加括号写在正文中**：`（\ct{a6}，第8\cndash 12页；\ct{a5}）`；如需详细说明则写成脚注 |
| 3 | **书籍需标具体页码**，除非只是宽泛提到那本书而没谈内容 |
| 4 | **期刊文章且篇幅不长时不标页码**；即使作者写了，一般也要删掉 |
| 5 | **多个参考文献只用一个引用命令**：`\ct{a11,1,a10,a1}`，而不是 `\ct{a11}\ct{a10}\ct{a1}\ct{1}`。同一 `[cite]` 内的引用会自动排序并缩写连续序号（中英文皆然） |

**连字符（3 种，不能混用）**（照抄第 34 条）：短横 `-` 用于编号/日期/字母序号/人名；
双短横 `–` 用于**页码范围**（`第8–12 页`）；一字线 `—` 是半个破折号（`北京—上海专列`）。
工具输出 `第632\cndash 635页`，方向一致；初排会把符合口径的 ASCII `-` 自动改为 `\edash `
（数学模式、命令参数、URL/DOI、英文页码等保持 ASCII），`—` 不动。

**英文文章的特殊规范**（照抄第 34 条）：英文引文直接用 `quotation` 环境**不加引号**；
Word 复制来的英文后引号会变成中文引号（`he's` 这种是明显错误）；
大章节标题每词首字母大写、小章节及以下仅句首大写；`et al.` / `p. 8–12` 要**缩小间隔**；
英文破折号用 `---`；行内溢出用手动连字符或 `\-`，**参考文献的溢出也用这个方法**。

**参考文献排序**（照抄第 34 条）：`B.C. van Fraassen` / `H. van Ditmarsch` 这类名字**中间的名字统一用小写**，
按 `F`/`D`/`H` 参与排序而不是按 `V`；要按 `V` 排就给名字加波浪号 `van~Fraassen`；
**同一篇文章要保持标准统一，非必要不修改**。

> ⚠️ **手册对「作者姓名要不要倒装」是沉默的**：它给出的例子反而是**名前姓后**
> （`{D. Lewis and others}`、`B. C. van Fraassen`）。所以「一律倒装」的依据**不是手册**，
> 而是**编辑的实际成品 + 用户 2026-10-15 的决定** —— 见下面 §7 与 `docs/cases/62+.md` 第 63 条。

> **实现状态**（照抄第 33 条）：引用外层括号 ✅、页码中文惯用式 ✅、多引用合并为一个命令 ✅
> （`\parencite{a,b}`，`slcn/wordcitebody.py: link_numbered_citations`）、标点位置 ✅
> （中文 ZH-10/11/21 搬位 + 英文内置 pass，见「英文稿特殊规则」）、
> 脚注位置规则 1–3 ✅（ZH-10/ZH-21/ZH-12）；书籍标页码/期刊删页码 ⏳、
> 脚注内容以句号结尾 ⏳（规范 5，需人判：命令/问号结尾的脚注不能一律补句号）、表格脚注 ⏳。

> **英文稿的同一条位序 + 外层括号**（B-312，规则 id 未增）：`check()` 按 `langs` 隔离，
> ZH-10/11/21 对英文稿不跑；而两通道的 ⑥′/⑤′ 原先还额外写着 `lang == "zh"`，**连**已在
> 安全子集里的 EN-01/02/03 都进不了初排（实测英文稿 368 处弯引号原样进产物）。现在：
> 1. 门撤掉（`slcn/build.py` ⑥′/⑤′），英文稿与中文稿一样跑 `apply_proof_autofix`；
> 2. 英文位序 + 外层括号由内置 pass `slcn/proofcheck.py: fix_en_marks` 负责，判据是
>    **半角** `, .`（手册 §常规 4.1 / 5.1–5.2）：
>    · `\parencite[postnote]{keys}` → `(\parencite[postnote]{keys})`（记 `EN-10`）；
>    · 逗号后的脚注/引用搬到逗号前、句号前的搬到句号后（记 `EN-11`）；
> 3. **不进** `check()` 报告、**不改** `RULESET_ID`（`proof29+fmt11+v1` 是锁定契约，
>    `docs/PROOF_RULES.md` 表恰好 29 行、taskbook golden 带摘要）；`EN-10`/`EN-11` 是
>    pass 计数键，不是规则 id；
> 4. 不动：`\textcite`（「作者（年）」行文引用，加括号会改意思）、脚注体内部的标记、
>    `;` / `:`、省略号 `...` / 小数 `.5`、数学区与注释。
> 回归：`Engine/tests/test_b312_post_en_rules.py`（①–⑩，合成英文句子，无稿件原文）。

### 6. 编辑交回的 `.bib`：回读校验（`checkbib.py`）

（照抄第 55 条；权威实现 `Engine/checkbib.py`，回归 `tests/test_checkbib.py`）

```bash
python3 checkbib.py --returned 退回.bib [--original 原件.bib] [--tex 正文.tex] [--out 报告.md]
# 手动「并回」（2026-10-15）：把交回的整份 .bib 并进产物（与自动通道同一份合并核心）
python3 checkbib.py --returned 交回.bib --merge-into "…/01 Meimei_Han/reference.bib" [--tex 正文.tex] [--out 报告.md]
# 粘贴模式（2026-10-15 phase 2c）：文本走标准输入，**不落中间文件**；预览只打一行、永不写文件
pbpaste | python3 checkbib.py --returned-stdin --merge-into "…/reference.bib"
pbpaste | python3 checkbib.py --returned-stdin --list-keys      # 例：20 条：1, 2, 3, 4, 5, 6, 7, 8…
```

**退出码（体检模式）**：`0` = 无问题 / `1` = 有问题 / `2` = 用法或 IO 错误；编码 UTF-8 → GB18030 降级。
**退出码（并回模式，加了 `--merge-into`）**：`0` = **未改动**（一条都没并进去，且不写任何文件）/
`1` = **已并入 ≥1 条** / `2` = 用法或 IO 错误 —— ⚠️ 同一个 `0/1` 在两种模式下含义不同。
**退出码（列表模式，`--list-keys`）**：`0` = 打印了那一行 / `2` = 用法或 IO 错误（它不判断 bib 好不好，**不会**返回 1）。
`--returned` 与 `--returned-stdin` **二选一**（同给 → 2）；`--returned-stdin` 空输入也是**用法错误**（2）。
并回的判据、合并记录落点与回滚副本见 §五。

| # | 检查 | 内容 |
|---|---|---|
| ① | **可解析 / 语法** | 坏条目**不崩**，报出**键与原因** |
| ② | **编辑部规范** | 必填字段；`doi` / `isbn` **不该回流**（第 41 条）；纯中文条目必须 `userf = {cn}`，纯英文和有依据的混排不加 `cn`；页码 `--`；期号无前导零；月份三字母；**英文 `author`/`editor` 未倒装 = 问题**（§7）；中文译著缺「（著）/（译）」标记 = **提示** |
| ③ | **引用键闭合** | 给了 `--tex`：**正文引用的键必须都在**；反方向（bib 里有、正文没引）**只作提示** |
| ④ | **与 `--original` 的字段级 diff** | **key 改名 / 删除、字段被删、条目类型被改**一律算「**问题**」——它们会让正文引用悬空或排版错位 |

**复用关系（关键：没有另写一套规范）**：逐条规则都来自 `slcn.bibcheck`（`check` / `cited_keys` / `TYPE_ALIASES`）
与 `slcn.bibnorm`（`_clean_field_value` / `_MONTHS` / `detect_userf` / `DROP_FIELDS` /
`author_is_inverted` / `normalize_author_field`）；
**解析器是唯一一份**（`slcn/bibparse.py`，2026-10-15 从本文件抽出——`bibcheck.split_entries` 对
**坏文件**会静默误解析：假 key、吞掉后续条目、`x = y` 当字段，所以并入通道不能复用它）；
**报告也是唯一一份**（`slcn/bibreport.py: build_report_and_conclusion()`，
`checkbib.py` 与 `convert.py` 的并入通道共用，见 §五）。
**纯离线**：从不 import `slcn.llm` —— 核实文献**真伪是编辑的事**
（`tests/test_checkbib.py` 的 ⑤ 组用 AST 扫 `checkbib.py` 与它复用的三个模块
——`slcn/bibparse.py` / `slcn/bibreport.py` / `slcn/aibib.py`——的 import）。

**两条「降档/顺序」口径**（第 65 条；权威实现 `slcn/bibreport.py: check_spec()`）：

- **必填字段缺失 → 有「待核实」注释且点名了该字段才算提示**：条目上方有
  `% ⚠ 待核实：<字段>…` 且注释文本里出现该字段名 → **提示**（查不到允许省略，编辑仍需补）；
  有「待核实」注释但**没点名**这个字段、或压根没有注释 → 仍是**问题**。
- **字段顺序**按 §四 的固定顺序查（`SPEC_FIELD_ORDER`，只查「出现顺序」的相对关系）：
  不一致只在「二、编辑部规范」里汇总成**一条提示**（几百条会淹掉真问题）。
  并入通道会**自动重排**（§五），所以并过的条目不再命中这条。

### 7. 英文作者 / 编者一律倒装（2026-10-15 用户决定）

**权威实现**：`slcn/bibnorm.py` 的 `normalize_author_field()` / `author_is_inverted()`；
离线判据 `slcn/bibcheck.py` 的 `author_form_issues()`（**问题**）与
`translation_marking_issues()`（**提示**）；回归 `tests/test_authornorm.py`。

| 规则 | 例子 |
|---|---|
| 英文作者 / 编者**一律**倒装成「姓, 名缩写」 | `T. Burge` → `Burge, T.`；`D. J. Chalmers` → `Chalmers, D. J.` |
| 全名缩成首字母、**中名首字母全部保留** | `Jonathan L. Kvanvig` → `Kvanvig, J. L.`；`Jerry L Morgan` → `Morgan, J. L.` |
| 多作者用 ` and `、**每一个**都倒装 | `J. P. Dillard and C. Segrin` → `Dillard, J. P. and Segrin, C.` |
| 虚词小写、随姓氏排序（手册第 34 条） | `B. C. van Fraassen` → `van Fraassen, B. C.`；波浪号 `van~Fraassen` 保留 |
| 编者标记连姓带括号 | `J. Salerno (ed.)` → `{Salerno (ed.)}, J.` |
| **中文、日文姓名不倒装** | `党学哲`、`太田方` 原样 |
| 中文译著写「原作者（著），译者（译）」 | `阿斯海姆（著），郑建国、万林（译）`（保留中文逗号/顿号，**不要**改 `and`） |

**为什么（不是凭印象）**：`2026年第5期(90)/01 Meimei_Han` 的**编辑成品** 20 条英文条目
**20/20 是倒装式**；而工具当时按旧规范（「本名倒装仍用逗号……**两种写法都对**」+「非必要不修改」）
照抄了源稿的「名 姓」，**15 处里差 14 处**。规范改成硬规则后，同一份稿子
`reference.bib` 的 **15/15** 条英文 author 与成品逐字节相同。

**边界（宁可不改也不改错；都写在 `bibnorm.normalize_author_field` 的注释里）**：

- **判不准的整条不动**：`JC Beall`（手册点名「唯一正确写法，需特殊处理」）、
  2 字母缩写（`Jc`/`Al`）、`Sammy Davis Jr.`、逗号与 `and` 混写的列表
  （`J. Almog, J. Perry, and H. Wettstein (eds.)`）→ 一律原样返回，**不产出「半倒装」的混合条**
  （手册要求「同一条里不能混用」）。
- **规范化器与检查器同源**：`author_is_inverted(x)` 就是「`normalize_author_field(x)` 改不动它」，
  所以不会出现「报错但改不动」的假阳性。
- **`bibcheck.check()` 刻意不含这条**：`docx_audit.py` 用它量「解析出来的条目有多少必补字段」，
  而 `out/docx_audit.csv` 是**冻结基线**（README AUTO 块钉着 sha256）。把只关乎「值怎么写」的
  规则塞进 must 档会让 132 行的 `bib_must` 整列跳动，与「解析器能不能拿到字段」混在一起。
  所以另开 `author_form_issues()` 入口，由 `checkbib.py` 与 `refmark.py` 显式调用。
- **引擎自动倒装的范围**：只覆盖**从源稿解析出来的**参考文献（Word 通道：
  `docxsource.refs_to_bib` / `footref` 编号清单 / `bibnorm.expand_note_entries`）。
  **LaTeX 通道**（作者自带的 `.bib`，走 `normalize_bib`）**不动**——那是作者的原始文件，
  由《文献核实任务书》第一节要求 AI / 编辑改成倒装式。
- **实测噪声**（`out/corpus/**/reference.bib` 62 个文件）：英文未倒装 **38 个文件 / 969 条**
  （硬规则，照报）；中文译著缺标记 **4 个文件 / 8 条**（**只作提示**，不挡退出码）。
  ⚠️ 第 64 条把这条判据**放宽到任何角色标记**（`（编）（点校）` 也算）并加了「有标记却用 ` and `」
  一条，所以噪声数字比第 63 条记的那次**只会多、不会少**；判据本身写在
  `translation_marking_issues()` 的注释里（权威），这里不另记数字。
- **中文著/译体例豁免「多作者用 `and` 分隔」提示**（2026-10-15，第 64 条）：
  `bibcheck.author_has_role_mark()` 命中「（著）/（译）/（点校）/（编）…」的值，
  **不**按普通中文多作者口径建议改成 `and`——那个中文逗号与顿号是**姓名的一部分**，
  改了会毁掉著/译标记。合规性由 `translation_marking_issues()` 按
  `原作者（著），译者（译）` 校验。两处调用方：`slcn/bibreport.py: check_spec()`（豁免）、
  `slcn/footnotes.py: normalize_authors()`（不拆）、`slcn/docxsource.py`（完整形态下放行 3 字题名）。
- **中文译著解析**（2026-10-15，第 64 条）：`slcn/footref.py: _translation_author_segments()`
  ——首段（著）+ 次段（译/点校）同时成立时，前两段合起来才是作者，题名取**第三**段。
  实测修正 `2026年第5期(90)/01 Meimei_Han` 的 3 条（`A2014` / `Ke2005` / `Wo2025`：
  原来 `title = {郑建国、万林（译）}`，现在作者保留 `阿斯海姆（著），郑建国、万林（译）`、
  题名是 `指称与意向性`）。

### 8. bib 文件的整行注释（第 133 条，2026-10-18）

**口径**：`.bib` 里**整行注释**（行首可选空白后以 `%` 开头，到行尾）不算条目、不算字段；
行内/字段值内的 `%`（`note = {50\%}`、`title = {A % B}`）**原样保留**，不做「聪明的行内
截断」。权威实现：`slcn/bibnorm.py: strip_bib_comments()`（`split_entries()` 拆条目前先过
一遍它）。

**为什么**：作者交来的旧模板稿 `.bib` 里常见注释掉的旧条目/空键模板
（`% @article{,`、`% @misc{z16,`）。从前 `split_entries()` 全文正则匹配 `@\w+\s*\{`、
不跳过 `%` 注释行，产物 `reference.bib` 会出现空键 `@article{,` + 重复键 → biber 语法
报错、**整份 bib 报废**（2023(71)04 实测：115 处 undefined citation、参考文献区未生成、
19 页 vs 人工 20 页）。

**两套 parser 已统一（2026-10-18 补）**：`slcn/bibcheck.py: split_entries()`（供
checkbib / bibreport / aibib / convert 的核实范围与内容指纹使用）**也**先过
`strip_bib_comments()`，与 `bibnorm` 同一口径——从前的第二套实现会把 `% @misc{z16,`
这类**非空键**注释条目算进去（checkbib 的条目总数/问题清单会凭空多一条）。
不存在的循环 import：`bibnorm` 顶层只 import `re`，对 `bibcheck` 的引用是函数内懒加载。

**边界**：只认整行注释；「字段值里整行以 `%` 开头」的极端写法会被当注释删掉（与 TeX
的整行注释口径一致）。不影响 Word 通道（`reference.bib` 由 `refs_to_bib()` 直接渲染，
`move_book_editions()` 的窄口径行为不变）。回归：`tests/test_bibnorm.py`（①–⑤ 组）。


### 9. 参考文献附件的选择 / 校验 / 合并（第 134 条，2026-10-18）

**口径**（权威实现：`convert.py` 的 `real_bib_path()` / `bib_attachment_entries()` /
`merge_bib_attachment()` / `bib_entry_structurally_safe()`，以及
`slcn/multisource.py` 的 `looks_like_bibtex()` / `text_attachment_issue()` /
`bib_attachment_issue()` / `select_refs_attachment()`）：

1. **有「真 .bib」就不自动并附件**：`--bib` 显式指定 → LaTeX 源里 `\addbibresource` /
   `\bibliography` 指向且**文件存在** → 同目录自动发现的 `.bib`（`find_bib()`）三者任一命中
   时，⑦ **只记日志、不合并**自动挑到的附件（确实要合并请显式 `--refs`）。Word 通道不走
   这条规则（它的 bib 由文档内容生成，旧行为不变）。
2. **没有真 bib 时才挑附件**，优先级：真 BibTeX（`.bib` 扩展名或内容有**非空 key 的
   `@entry`**）> 纯文本文献清单；同类再按文件名含 bib/reference/参考文献、扫描置信度、
   长度排序。每个候选都要过结构校验，**不合格的跳过并写明原因**。
3. **文本附件结构校验**（保守、只按整行判）：拒绝含 `\href{...}`、相邻花括号 `}{`、
   疑似「一行两条文献」（同一行 ≥2 个 `[J]/[M]/…` 类型标记且 ≥2 个年份，或 ≥2 个年份且
   该行 ≥500 字符）。
4. **合并**：BibTeX 附件按条目**原文直入**（键 + 「作者+年份+题名」内容指纹去重，不改写
   作者字段）；文本清单沿用 `footref` 解析，但逐条做「渲染后结构校验」，坏条目（嵌套
   花括号等）**不写**进产物。

**为什么**：71/04 的正文目录里放着 text2bib 的中间产物 `预处理/用于上传text2bib.txt`
（两条文献挤一行、含 `\href{a}{b}`），⑦ 从前「扫到就并」→ 产物 `title = {...}{...}` 嵌套
花括号 → biber 行级语法错、**整份 bib 报废**（115 处 undefined citation、19 页 vs 人工
20 页）；而该稿正文目录本来就有 `reference.bib`（源里也写了 `\addbibresource`），附件合并
纯属帮倒忙。

**边界 / 已知取舍**：① 只做**整行**判据，不做行内聪明截断；② 文本清单「一行两条」是
启发式（极长的正常单条也可能命中 500 字符规则而整份被跳过——保守优先，日志会写明原因，
可用 `--refs` 手工指定并人工整理）；③ Word 通道对 BibTeX 附件**保持旧行为**（不消费），
避免产物变化；④ 没有真 bib 且所有候选都不合格时**不合并**（宁可少条目，不让 biber 报废），
日志给「跳过 + 原因」。

**回归**：`tests/test_refs_attach.py`（①–④ 组：结构校验 / 选择优先级 / 真 bib 判定与合并
辅助 / convert 端到端）；真实稿 2023(71)04 用 convert 默认路径编译通过（biber 0 错、
undefined citation 0、参考文献区生成、20 页 = 人工 20 页）。



### 10. 正式发表条目的 DOI / 网址渲染规范（B-189，2026-10-22 用户拍板）

**口径（写死）**：

- **正式发表**条目（`article` 有 `journal`、`book` 有 `publisher`、
  `incollection`/`inproceedings` 有 `booktitle`、`thesis`/`report` 有 `institution`…
  —— 判据 = 条目类型 ∈ `bibnorm.PUBLISHED_ENTRY_TYPES` **且** 任一出版信息字段
  （`journal/journaltitle/booktitle/publisher/institution/school`）非空）：
  **参考文献列表不印 DOI、不印网址**；产物 `reference.bib` 里连 `url`/`doi` 字段一起删掉。
- **未出版 / 在线资源**（`online`、`unpublished`、arXiv 预印本、SEP 词条等）：
  **保留并打印网址**（这类需要看出处）。SEP 词条按 `booktitle`/`journal` 含
  “Encyclopedia of Philosophy” 判定（“Stanford Encyclopedia of Philosophy” 是其全称；
  实测有作者把 SEP 写成 `@article` + `journal` 的形态，只认 `booktitle` 会误删）。
  初排转换还把这种 `journal` 形态规范成 `incollection`（`journal`→`booktitle`），
  保证模板印出容器名。
- **misc 只印 author 一个字段**（2026-10-28 回退）：解析不出的复杂文献由引擎把源稿
  原文献逐字符放进 `author`（verbatim，花括号保护），misc 驱动原样排印；不再印
  title/url 等其它字段。`online`/`unpublished` 驱动仍印网址。
- 夹带在 `publisher`/`address`/`note`/`howpublished`/`title` 等字段里的网址：
  正式条目删除；在线资源从 `howpublished`/`publisher` 搬进 `url` 字段（`title`/`note`
  不动 —— 那里夹带的网址本就是条目正文的一部分，搬走会留下「Retrieved from」尾巴）。

**双保险（两个入口，同一口径）**：

1. **引擎产物清洗**（权威）：`slcn/bibnorm.py` 的 `strip_published_urls_fields()`
   （字段级）/ `strip_published_urls()`（文本级）。LaTeX 通道在
   `normalize_bib(strip_urls=True)` 里调用（`slcn/build.py` ⑦）；Word 通道的 bib 由
   `docxsource.refs_to_bib()` / `footnotes.entry_to_bib()` 直接渲染，不经过
   `normalize_bib()`，所以 `build_docx()` 在 `move_book_editions()` 之后单独调用文本级
   清洗（实测 Min_Cai 86-08 的 1 处 doi.org 就是从 Word 通道漏的）。
2. **模板兜底**：`SLCN-MIX.sty`（中文）与 `SLEN.sty`（英文）的 `\AtEveryBibitem`
   对正式类型 `\clearfield{url}\clearfield{doi}`（SEP 词条例外）；`online`/
   `unpublished` 驱动印网址，`misc` 驱动只印 `author`。作者拿本刊模板自行编译也成立。
   `SLCN-MIX4.sty` 停止维护，不再同步这些改动。

**为什么是「渲染层政策」而不是库规范化**：同一份库记录要保留 DOI/网址供核实，
而印出来的参考文献按上面口径取舍。所以清洗**不在** `_clean_field_value()` /
`canonical_fields()` 里，`normalize_bib()` 默认 `strip_urls=False`（库预览/回读校验
输出逐字节不变），只有初排产物写出显式开启 → **不需要对真实库 `rehash`**。

**边界 / 已知取舍**：① 只处理 `http(s)://` 形态；`doi = {10.…}` 字段在正式条目直接
删除、在线资源保留字段（模板从不印 `doi` 字段，只印 `url`）；② 判断按条目类型 +
出版信息，**缺字段的残缺条目按在线资源保守保留**（宁可不删，不误删数据；要更严请先
把字段补齐）；③ `misc` 驱动只印作者（网址也不印；复杂文献的原文在 `author` 里原样输出）；
④ 参考文献 `pages` 范围由现行中英文模板交给 `biblatex` 自动渲染；模板保留
  `\cndash` 宏供显式调用，不再强制重定义 `\bibrangedash`。

**回归**：`tests/test_bib_url_render.py`（① 字段级判据/幂等；② 文本级只改命中条目；
③ `normalize_bib` 默认向后兼容；④ 两通道产物接线；⑤ `SLCN-MIX.sty`/`SLEN.sty`
编译夹具：正式条目 doi.org 不印、SEP/online/unpublished 网址仍印、misc 只印 author、
现行两模板的 `pages` 范围走 `biblatex` 默认渲染连线；`SLCN-MIX4.sty` 保留旧模板覆盖
—— 无 TeX 环境自动 SKIP）。
41 篇实测复测见笔记仓 `drafts/b189-report.md`。

---

### 11. 整期入藏的终稿引用筛选

**英文模板引用页码分隔符**：`SLEN.sty` 的 `postnotedelim` 固定为 `\addcomma\space`，不随条目语言切换；适用于中文标记、英文、已有双语条目、多键和脚注引用，无页码时不多印分隔符。此规则只影响引用中页码前的连接，不改变中文正文或文末著录；内置模板与官网下载模板定义一致。

- `import-dir --used-only` 必须显式指定一期目录，只处理该期。单文件、粘贴文本与不带该参数的目录导入沿用原规则。
- 以可唯一确定的标准终稿 TeX 为依据，合并其静态 `input` / `include` 内容，读取多个显式声明的 Bib；按常见引用命令（含 `footcite`、多重引用）及 `nocite` 选择条目。`\nocite{*}` 纳入声明资源中的全部条目；所需 Bib 继承依赖随条目保留。对 `crossref` / `xdata` 依赖先在内存试合并；父条目若会改键、并到异键或与库内内容冲突，整篇跳过，避免引用到另一作品。后稿即使仅直接引用，也不得改写已有依赖指向的父条目内容，包括尚未核实的记录。
- 未引用条目标为 `uncited`，无法可靠判断标为 `unresolved`，均跳过并说明原因。只放行可静态证明不改变引用参数、资源或分支的格式构造，不执行 TeX。吞参别名、改变语义的局部重定义、动态引用/加载、未解条件、变换映射、`refsection`、重复键或损坏依赖等不能可靠判定时整稿跳过，不以全量导入兜底。纯文本或脚注原文不能按 Bib 顺序猜测对应键。
- `reason_code` 按稿区分 `ok`（已纳入）、`no_citations`（未检出引用）、`missing_resource`（缺资源）、`missing_keys`（缺键）、`unresolved`（无法确认）；缺键须在全部声明资源完整读取、解析后才能确证，损坏或重复键不得误报为缺键。多资源同稿归为一类，失败证据优先，不以单个资源成功认定整稿成功；部分稿件跳过仍可成功处理其余稿件，不等于全期均已入藏。
- 该范围是静态源稿中可确认的采用条目，不是对任意最终 PDF 文献表的逐条复现，也不提供文献事实核实。`verified` 仍只沿用期内 `000…` 成品标记与既有入库合并规则，引用命中不增加核实资格。
- 预览绑定来源清单、内容和选项的指纹，以及目标库 SHA256。确认时须回传两项指纹；来源或库变化则拒绝写入，要求重新预览。源文件保持只读，中央库去重、冲突与原子保存规则不变。

## 五、任务书规范（《参考文献核实任务书》）

**为什么是任务书而不是自动核实**：CrossRef 通道**已于 2026-10-14 按编辑部要求移除**
（中文文献覆盖差、会给出错配的「建议」、不该绑定某一家 AI）。改为：工具把材料准备好，
编辑交给自己用的 AI —— 见第 23 条（历史与教训）与第 41 条（现行路线）。
**权威实现 `slcn/refmark.py`**；规范正文就是该文件的 `SPEC_MD` / `SOURCES_MD` / `FORMAT_MD`
（**不要在这里复制**）。⑪ 开了**联网检索**（`--llm-web-search` + 通道 `responses`）时，
system prompt 还会追加该文件的 `SEARCH_MD` 一节（「必须先用检索工具、留下 `% 来源：`」），
逐条请求追加 `SEARCH_PROMPT_LINE` —— 见 §四.2「检索状态的可追溯性」与
[`GUIDE.md`](GUIDE.md) §3.7。**关着时一个字都不追加**（提示词与从前逐字节相同）。

任务书的固定骨架（`refmark.py: build()` 的行顺序，权威）：

```text
一、编辑部 bib 规范（**必须遵守**）      ← SPEC_MD
二、查证来源（按优先级，请优先用**官方**来源） ← SOURCES_MD
三、请交付**完整、可直接编译的 .bib 文本**  ← FORMAT_MD（第 11 条：每条核实过的条目上方写 `% 来源：…`）
四、逐条清单                          ← 每条以 `## \`key\`` 为标题，附该条缺什么 + （有的话）**源稿原文**
五、（可选）文献区的**原文**            ← 只在「一条都没解析出来」时追加（第 61 条）
```

- **逐条清单的「源稿原文」行（第 68 条，权威 `slcn/refmark.py: _entry_block` /
  `_norm_raw_line`；映射见 `DocxDoc.ref_raw_by_key`）**：每条能拿到源稿原文的条目，
  附带一行
  `- **源稿原文**（解析可能有遗漏，请以它为准）：\`[17] …\``。
  口径 = **原文优先、但不许编**：原文与解析出的条目不一致时按原文补全/纠正，
  原文里没有的信息仍然不许编（查不到写 `未查到`/省略）；**拿不到原文的条目一个字都不多写**
  （作者自带的 `.bib`、LaTeX 通道），行为与从前逐字节相同。
  归一化：压成一行、去首尾、**超 300 字截断并标注**（`RAW_LINE_MAX`），原文里的反引号
  不会提前关掉行内代码（`_code_span`）。

- **编号是「五」不是「四」的原因**：任务书本来就有「四、逐条清单」，另起「四」会撞号（`refmark.py: _raw_refs_section()` 注释）。
- **说明注释写在哪儿**（第 65 条）：任务书第三节第 6–9 条**明确要求**把
  `% ⚠ 待核实：<字段>（原因）` / `% 类型已改：…` 写在**那个 bibtex 代码块内部、紧挨条目的上一行**
  （权威文本 = `refmark.py: FORMAT_MD`，此处不复制全文）。为什么必须点名位置：回读校验
  （§四.6）只把「条目**上方**的注释」算作该条的一部分，写到代码块**外面**（例如条目后面）
  工具读不到，同一个缺失字段就会从**提示**被报成**问题**——编辑会以为工具在反复挑错。
  ⚠️ **规范收紧、解析器保持宽容**：`slcn/aibib.py: _entry_block()` 对围栏内/外、
  条目上/下的紧邻注释**都收**，去重后统一放到条目上方（第 65 条）。
- **第 61 条的兜底**：**不写清单解析器**（编辑部口径「编错的卷号比空缺更糟」），改为把文献区原文附进任务书；
  顺带修掉「14 篇『有文献区、`n_bib = 0`』的稿子以前根本不出任务书」的缺口（门槛 `res.bib_path` → `res.bib_path or raw_ref_lines`）。
- **AI 预跑（可选）**：配了 `SLCN_LLM_*` 才会调用（`slcn/llm.py`），结果追加进同一 markdown，
  标题写明「**AI 建议（须人工核实，工具不保证正确）**」；没配就只出任务书。
  逐条请求由 `slcn/refmark.py: entry_prompt()` 拼（**含该条的源稿原文**；没有原文时返回值与
  从前逐字节相同），形状仍是「一条请求 = 一条条目」，所以回复解析与合并规则不受影响（第 68 条）。
  `finish_reason` **非 `stop` 且非空**（截断/内容过滤/中断）→ stdout 告警 + 任务书该条插一行
  `> ⚠️ 本条 AI 返回被截断（finish_reason=length），内容不完整。`（第 54/59 条）。
  ⚠️ responses 通道把 `status` / `incomplete_details.reason` **映射成同一组结束原因**
  （`completed→stop`、`max_output_tokens→length`、`content_filter→content_filter`、
  `failed→failed`、未知原因原样带上），所以「非 stop 即标注」这条判据**两条通道通用**
  （权威 `slcn/llm.py: _responses_finish()`）。
  配了 LLM 时任务书头部还会多一行 **`本次核实通道：…`**（协议 + 是否检索 + 模型名，
  与「六、合并记录」那句同源，见 §四.2）。
- **隐私边界**：默认**不发送**正文、摘要、作者信息、稿件全文；不配置也完全可用（只出任务书）（第 58 条）。

**AI 结果并入 `reference.bib`（2026-10-15 用户决定，第 64 条；取代第 41 条的「AI 结果永不进产物」）**

权威实现：`slcn/aibib.py`（合并与四条保障）+ `convert.py: apply_ai_merge()`（落盘与告知）。
触发条件：`--verify-refs` **且**配了 LLM（界面 = 勾「用 AI 处理参考文献」并配好地址/模型）。
**关掉并入**：`--no-ai-merge`（界面 = 「保留原 reference.bib（不并入 AI 结果）」，只在勾了
AI 时显示）→ 与从前逐字节相同（只出任务书）。

**手动通道（`checkbib.py --merge-into`，2026-10-15，界面 = 「文献回读校验」页的「并回」按钮）**

编辑把任务书交给**自己的联网 AI** 改完交回一整份 `.bib` 时，走这条：
`slcn/aibib.py: merge_returned_bib()` 把整份 bib 拆成与自动通道**同一个** `replies` 形状
（`replies_from_bib()`），再用**同一个** `merge()` 合并——上表四条保障、作者倒装、
字段顺序重排、**先备份后覆盖**（`apply_merge_to_file()`）、合并记录（`write_merge_record()`）
全部共用，**没有第二份合并实现**。口径差异只有两处：

- 回复来源换成「交回文件里那一条的原文」（不是聊天回复），所以「改了 key」表现为
  「返回的键在原件里不存在 → 不新增条目」，原件里对应那条记「未返回」；两条都跳过、都留原因。
- **文本来源可以不是文件**（2026-10-15 phase 2c）：`--returned-stdin` 从**标准输入**读交回文本
  （体检与并回都支持），**不落中间文件**——临时文件名会印进报告头与合并记录，事后对不上账；
  空输入算**用法错误**（退出码 2）。预览用 `--list-keys`（只打一行「`N 条：…`」，**永不写文件**，
  见 §四.6）。界面 = 「文献回读校验」页交回那一栏的「选择文件 / 粘贴文本」分段控件。
- **合并记录落点**：同级有《文献核实任务书》（`<稿件名>_文献核实.md`，或同级唯一一份
  `*_文献核实.md`）就追加到它；没有 / 有多份分不清 → 新建 `<目标 stem>_合并记录.md`。
- **退出码含义与体检模式不同**：`0` = 未改动（一条都没并进去，**一个文件都没写**）；
  `1` = 已并入 ≥1 条；`2` = 用法 / IO 错误。（`--list-keys` 是第三种模式：`0` = 打印成功。）

| 保障 | 判据 | 违反时 |
|---|---|---|
| ① key 一律不改 | 返回条目的 key 与请求的 key 逐字符相同 | 跳过该条、保留原字节（正文 `\parencite` 不许悬空） |
| ② 恰好一条可解析条目 | `slcn/bibparse.py: parse_one()`（结构完好、有 key、无语法问题） | 跳过该条（0 条 / ≥2 条 / 半截都算不可信） |
| ③ 绝不增删条目 | 合并后再比一遍条目数与键的序列（`verify_key_sets()`） | **整份作废**、退回原件 |
| ④ 未返回的条目逐字节不动 | 按偏移**就地拼接**，不做「解析→重排→序列化」 | —（结构性保证） |
| 附：作者/编者倒装 | `bibnorm.normalize_author_field()`（幂等）在写入前跑一遍 | 不算违规，改动记进字段级 diff |
| 附：**说明注释归位**（第 65 条） | 紧邻条目的整行 `%` 注释（围栏内/外、条目上/下都算）收齐、去重后放到条目**上方** | 不算违规；只认「空行 / 代码围栏 / `%` 行」隔开的紧邻注释，散文不吞 |
| 附：**字段顺序重排**（第 65 条） | 按 `bibreport.SPEC_FIELD_ORDER`（本表 §四 的固定顺序）稳定排序，未知字段留末尾；搬原文切片，值不动 | 不算违规，新顺序记进 `FieldDiff.reordered` |
| 附：半截返回不并入 | `finish_reason` 非 `stop` 且非空（截断/内容过滤/中断） | 不并入，原因写进合并记录 |

产物与回滚（三个新文件 / 一节新内容）：

- **`reference.bib.ai前`** = 本次合并**之前**的那份 bib（**回滚副本**；重跑会覆盖它，
  它不是历史存档）；界面/报告里那句「原文件见 reference.bib.ai前」指的就是它。
- **`<stem>_回读校验报告.md`** = 并完立刻做的**离线**回读校验，与 `checkbib.py` **同一份实现**
  （`slcn/bibreport.py: build_report_and_conclusion()`）；控制台会打印它的「结论」一行。
- **任务书 `## 六、合并记录（本次已并入 reference.bib）`** = **本次核实通道**（协议 + 是否
  检索 + **检索证据**个数）+ 逐键：并入 / 跳过 + 中文原因 +
  字段级 diff + 缺必填字段 warning；原有「AI 建议（**须人工核实**…）」全文保留。
  一条都没并进去时，标题写成「（本次未并入 reference.bib）」并明说「逐字节相同」。
- **一条都没并进去 → 不动 bib、不写回滚副本、不写报告**，控制台明说「未改动」。
- ⚠️ 保障只保证**结构不被破坏**，不保证**内容正确**：卷/期/页码/出版地仍由编辑核实，
  并完后**必须人工过一遍**。

---

## 五·五、AI 工作流：Bib 合成与文字纠错的判据（2026-11-17）

**权威实现**：Bib 合成 = `slcn/ai_bib_candidate.py`；文字纠错 = `slcn/ai_text_corrections.py`；
状态机与七个操作 = `slcn/ai_workflow.py` + `slcn/ai_workflow_cli.py`（命令行接口见
[`ENGINE_API.md`](ENGINE_API.md)「三·五」）。本节只写**判据与边界**，不复制实现。

### 1. Bib 合成（DESIGN §6）

术语：`O` = 冻结的旧 bib（prepare 时的目标 bib 字节）；`N` = 回填里解析出的新 bib；
`C` = 正文实际引用到的键（`refmark.cited_keys_from_body`）；`R` = 必保键集合。

- **必保集 `R`**：有正文稿时 = `C`（并向下闭包 `crossref` / `xdata` 依赖）；
  没有正文稿时 = `O` 的全部条目（界面显示「检查全部 N 条」）。
- **`R` 里缺在 `N` 的键 → 取 `O` 的原文回填**，并在摘要里记「保留旧版，未完成本次核查」。
  这只是回填，不是「AI 漏了」，两者在摘要里分开计数。
- **安全命中（库内已核实、未送 AI 的那批）** → 连同它**在旧 bib 里的依赖闭包**一起冻结成旧版，
  忽略 AI 对这些条目的改动；摘要里单独一行说明「安全命中冻结旧版 N 条」。
- **`@string` 定义**：候选真正用到的那几个定义必须保留，且**旧版优先**（受保护的闭包压过 `N`）；
  同名但定义不同 → **阻断**，不猜着合并。定义体比较前先去掉包裹符号、折叠空白
  （`{X}` 与 `"X"` 视为相同；纯空白差异不算冲突）。
- **未知键隔离**：不在「冻结任务清单允许范围」里的新键一律 `isolated`（待人工），
  绝不自动进入候选；同一键**只能有一个终态**（必保优先于隔离），不许既写又报待人工。
- **必须阻断的情形**（一律不写目标文件）：必保键在 `O` 和 `N` 里都没有；键重复；
  条目解析不完整；回填 bib 块没闭合；依赖找不到或成环；`@string` 定义冲突。
- **未引用的旧条目**：正文里没引用、`N` 里也没有 → 允许不进入候选，但**必须列出来**
  （「未保留的未引用旧条目」），不许静默丢弃。
- **三段口径分开写**：「引用闭合」「AI 核实完成」「能否成功编译」是三件独立的事；
  前两项成立**不等于**第三项成立，报告里不许互相代表。

### 2. 文字纠错（DESIGN §7）

**硬边界（用户口径，不许放宽）**：只做**明显的错字、漏字、语法错误**这类局部替换；
不做语言润色、不优化表达、不改整句/整段、不改术语/公式/引用/作者原意。
**源稿永远只读**（前后 SHA 相同），结果只写交付候选。

- **定位**：原文逐字匹配；命中多处时必须由上下文唯一化（比较窗口 `CTX = 24`），
  仍然唯一下来 → 只报告不改。**不接受「取第一处」**。
- **保护区**：verbatim / 代码块 / 数学（含 `$$…$$`、`$…$`、`\[ \]`、`equation` 等环境）/
  引用键 / 标签与引用 / URL 与路径命令 / 注释 / **命令连同其参数**（`\emph{teh}` 的
  `teh` 也保护区）——落在里面的一律判拒。
  同一位置被多个模式覆盖时按优先级归一（例如 `\cite{…}` 报「引用键」而不是「命令」）。
- **判据拒绝**（只报告）：跨度超过 `MAX_SPAN = 40`（像改写）；两端都是首字母大写的词
  （像人名/地名/机构名，属改术语）；落在保护区；替换后会伸进保护区。
- **同一基线**：所有改动在**同一份基线文本**上算出，先出候选再校验，
  绝不「改一处 → 再在结果上接着改」的累积替换；重叠项降级为只报告。
- **机械校验的能力边界**：只能证明位置唯一、结构未被破坏、范围未越界；
  **不能**证明语义没变。因此永远不许声称「自动识别了全部润色」。

### 3. 状态与撤销（DESIGN §9）

- 状态文件 `.aiw/state.json`（旧工作区的根目录 `_AI工作流状态.json` 只读兼容），`schema_version = "slcn.ai_workflow/1"`；版本不认 → 当作没有任务。
- 状态与撤销副本都放在工作区隐藏目录 `.aiw/` 下：交付清理（`cleantemp --mode delivery`）按旧规则会删 `*.ai前` 与名字含 `_AI` 的文件，`.aiw/` 里的名字两者都不命中 → 清理后仍能 `undo`。
- 写入一律「先写 `.tmp-aiwf` 再做 `os.replace`」，中途失败不留半截文件。
- `apply` 前重算预览指纹与目标 SHA：目标被外部改动过 → 判失效，要求重新 preview。
- `undo` 只在「当前文件仍等于本次写入后的 SHA」时可用；否则拒绝（不覆盖用户后续编辑）。
- 备份名沿用 `.ai前`（不改旧备份命名），另在 `.aiw/undo/` 留一份撤销副本（交付清理后靠它）；`.diff/` 下放对比副本，三者互不替代。

---

## 六、placeholder 与覆盖键约定

（照抄第 46 条；权威实现 `slcn/build.py`）

- **「没解析出来」的判定** `is_parsed()` 三条：① 值为空 ② 值为 null ③ **值与模板自带示例文字逐字相同**
  （作者常常直接拿模板改，字段没填就还是示例字 —— 这类值搬进产物等于没填）。
- **产物里写什么**：`【未识别：<字段中文名>，请手工填写】`（`PLACEHOLDER_TMPL`），**全角方括号，xelatex 可正常编译**；
  `myfirstauthor` 额外包一层 `{\kaishu …}`，保证占位符一定看得见。
- **字段清单** `REQUIRED_FIELDS`：中文稿 **11 项**（题名/页眉标题/第一作者/第一作者单位/第一作者邮箱/
  **第一作者英文姓名**/**第一作者英文单位**/中文摘要/中文关键词/英文题名/英文摘要）；
  英文稿 8 项（无关键词字段，多中文题名与中文摘要）。
  第一作者的两个**英文**槽位是 2026-10-15 补进去的（第 72 条）：CN 模板 1.5 节把它们预置成
  示例文字 `First Author` / `Affiliation 1`，不登记就**既不写占位符也不报「未识别」**，
  示例文字会被当成正文静默印进 PDF（第二作者那两槽登记在 `coauthor_fields()` 里，所以一直是对的）。
- **不在此列**：出版信息（`myvolnumber`/`myissnumber`/`mypubyear`/`myfirstpage`/`mylastpage`/`mypages`/`receiveddate`/`myeditor`/`mygrants`）
  —— 来源是 `--vol/--issue/--pages/--received/--editor/--grants`，混进来只会天天误报。
- **编辑兜底**：7 个覆盖键 `OVERRIDE_KEYS`：`title_cn`/`author_cn`/`affiliation_cn`/`email`/`abstract_cn`/`title_en`/`abstract_en`；
  **非空值优先于解析结果，被覆盖的字段不再算未识别、不写占位符**；不认识的键只记 warning 不报错。
  命令行入口是 `--title-cn` 等 7 个参数；GUI 在「初排转换 → 正文信息覆盖」（第 47 条）。
- **合著者槽位（2~5）必须显式化**（第 65 条；权威实现 `slcn/build.py: coauthor_fields()` /
  `en_coauthor_values()` / `coauthor_slot_count()`）：中文槽位 `my<N>author`（N=2…5）非空时，
  **中文与英文两套槽位都要算进占位符清单**——中文 `my<N>affiliation` / `my<N>email`，
  英文 `my<N>authorEN` / `my<N>affiliationEN`。为什么英文那套也要：模板 1.5 节把
  `mysecondauthorEN` 预置成 `null`、`mysecondaffiliationEN` 预置成示例文字 `affiliation 2`，
  而英文摘要页（`printtitlepageEN`）按 `mysecondauthorEN` 是否为 `null` 选单人/双人分支——
  不显式化要么整块少一个人、要么把 `affiliation 2` 印出来。
  英文值只在源稿给出**可靠**的英文作者/单位列表时按位置填（显式分隔符 `and` / `&` / `;` / `、`，
  且段数与中文作者数**完全一致**）；否则写 `【未识别：第二作者英文姓名，请手工填写】` 这一类占位符。
  **绝不猜**：不把第一作者的单位复制给第二作者（`Meimei_Han` 里两份恰好相同是巧合，不是规则）；
  逗号**不**当分隔符（`Han, Meimei` 是一个倒装姓名）。**单作者稿一个字段都不动**（逐字节相同）。
- **已知限制**：① 7 键只覆盖**第一作者**的单位/邮箱（合著者走上面那条机制，只能给占位符或
  源稿里显式写明的英文列表）；② 源稿自带的自定义示例文字（如 `第二单位`）与模板原值不同，无法识别；
  ③ **未启用**槽位（没有对应 `my<N>author` 的 3~5）的模板示例文字仍留在 `.tex` 里，但**不会打印**（PDF 未见）；
  ④ 判据 ③（「与模板示例文字逐字相同」）**不是对所有字段都生效**：`myfirstaffiliationEN` 的模板原值
  被 `parse_macros()` 解析成**含 `%` 注释的多行块**，不等于裸的 `Affiliation 1`，所以该字段只靠
  ①「值为空」判未识别（第 72 条实测）。若有人把 `affiliation_en` 原样留成字面量 `Affiliation 1`，
  仍会漏判——这是既有 `parse_macros` 的形状，改动它会误伤别的字段，**未修**。

---

## 七、实测基线（原 §一「实测结果」，照抄）

> **注意**：这一节的数字是 **2026-10-13 那次重测的历史基线**，留着做对照与追责用；
> **当前**的测试/普查/corpus/占位符数字一律看 `README.md` 的 AUTO 块（`tools/gen_docs.py` 注入）。
> 两者不一样是正常的：代码改过，基线不动。

基准是**编辑部的人工成品**（不是理想值——人工成品本身就含编辑判断）。

| 通道 | 篇数 | 裸相似度中位 | 均值 | p10 | ≥90% | 内容准确率中位 |
|---|---|---|---|---|---|---|
| A · LaTeX 源文件 | 21 | **98.56%** | 88.34% | 73.84% | 16 | **98.28%** |
| B · Word 文稿 | 48 | **88.48%** | 85.13% | 75.96% | 18 | 58.03% |
| **合计** | **69** | **89.11%** | 86.11% | — | 34 | — |

口径：2026-10-13 用当前代码重测（`cd Engine && python3 corpus.py`，DSH 自带 Python 3.12），
数字从 `out/corpus/corpus.csv` 复算。⚠️ **可复现性**：连跑三次，Word 中位分别 88.46% / 88.48% / 88.53%，
差异**全部**来自 `05 Chuan_Hu` 一篇（引擎自身的非确定性，根因见 `HANDOFF.md` 第九节：`id()` 去重遇 GC）。
所以回归比对请看**逐篇明细**，别只看中位数。

> **2026-10-18 更新（第 125 条）**：这条非确定性已修——`slcn/docxxml.py` 的元素去重从 `id()`
> 改为**元素身份**（集合持有引用），且只登记真正处理过的 `<m:oMath>`；`05 Chuan_Hu` 的公式段
> 现在稳定为 276（旧实现随机丢到 245–254）。现在同输入连跑两次 `corpus.csv` 应**逐字节一致**；
> 若再次不一致，按回归处理（根因另找，不要再把「已知抖动」当免责理由）。

**指标口径**：**裸相似度** = 不做任何归一化的字符级相似度，端到端总指标；
**内容准确率** = 只惩罚实词增删改（L3），不奖励标点修复 —— 衡量「还需要编辑动多少脑子」。
两者差距说明：**结构搬运已经解决，剩下的主要是编辑判断**。

表格 / 图片 / 矢量形状覆盖（全库）：Word 表格 19 篇 **100%**；内嵌图片 11 篇 **91%**；
**矢量形状** 9 篇 **89% 检出**（7/9 篇 100%，需人工截图）。
两篇样板稿（端到端含真编译）：`03 Jie_Zhou` 98.15% / 18 页 = 人工 18 页；
`10 Lei_Li` 97.19% / 20 页 = 人工 20 页。完整报告 `out/REPORT.md`，全库明细 `out/corpus/corpus.csv`。

---

## 八、LaTeX 自定义定义的位置（第 130 条，2026-10-18）

**问题**：作者的自定义定义不一定在 `.tex` 导言区——可能在同目录的旧版 `.sty`（普通宏 /
算子 / 列类型 / 颜色，不只是定理环境）、本地 `.cls`、被它们 `\input` 的 `.def` / `.cfg`，
甚至写在 `\begin{document}` 之后的正文区。这些位置第 120/127 条只覆盖了一部分。

**口径**（权威实现：`slcn/preamble.py`、`slcn/build.py`）：

1. **本地支撑文件**：读作者稿同目录、由前言加载的 `.cls`（`\documentclass{本地类}`）/
   `.sty`（`\usepackage`）/ 前言里直接 `\input` 的 `.sty|.def|.cfg`，并递归读它们内部
   `\input` / `\RequirePackage` 的**同目录**文件；**只读同目录，不查 TeX 发行版**。
2. **迁移判据仍是两条**：`正文真正用到`（宏按 `\名字`、环境按 `\begin{env}`、颜色按颜色
   命令参数、列类型按 tabular 列格式）+ `模板没有`。旧文件常是旧版完整模板，整份搬会破坏
   现行模板；模板已有的名字一律不搬（模板权威）。正文用到但模板已有的本地定义会**显式
   记录**在「模板已提供、未重复搬」里。
3. **`\renewcommand` 的判据**（不许静默）：覆盖模板命令且正文用到 → **不搬**（模板优先），
   但必须进日志 +「⚠ 注意事项」；模板里**没有**对应命令 → 降为 `\newcommand` 迁入，
   并警告「请核对语义」。`\renewenvironment` 属版式重定义，**不搬**、不在日志里逐条报。
4. **本地非标准命名的旧模板 `.sty`**（第 130 条补丁）：`\usepackage{名字}` 若作者源目录
   同目录存在 `名字.sty` → **不迁该包行**（顶部加载交给现行模板），文件按本地支撑文件差集
   搬定义；日志写「包行不迁、按差集搬定义」。否则产物会 `\usepackage` 一个没被复制进产物
   目录的文件（`File … not found`）。注意这与 `\input{command.sty}` 的本地文件支持是两条路
   （后者由 `expand_inputs` 展开），互不回退。
5. **`\newcounter{X}` 依赖迁移**（第 130 条补丁）：只有「正文或已迁移定义体用到」才搬——
   用到形态 = `\theX` / `\value{X}` / `\setcounter{X}` / `\stepcounter{X}` / `\addtocounter{X}` /
   `\refstepcounter{X}` / `\usecounter{X}` / `\arabic{X}` / `\roman{X}` / `\Roman{X}` /
   `\alph{X}` / `\Alph{X}` / `\fnsymbol{X}`（计数器名不是控制序列，不能按 `\名字` 判）。
   计数器统一排在定义块之前；`\newcounter{X}[Y]` 的父计数器 Y 一起搬且排在 X 之前。
   模板已有同名计数器（显式 `\newcounter` 或 `\newtheorem` 隐式创建）不重复搬。
6. **正文区定义**：不迁移（正文整段照搬已保留），build 日志打一行
   「正文里出现 N 处自定义定义（保留原样，建议移到导言区）」；不做猜测性搬动。
7. **定义缺失预检**：编译前把正文 `\begin{env}` 集合与「模板 + 迁移结果 + 正文自身定义」
   核对，缺失 → 日志醒目警告 + 「⚠ 注意事项」，**不阻断出稿**（退出码不变）。宏级缺失
   不做预检（离线看不到宏包内部定义，误报会更多）；环境级用内置
   `BASE_ENVIRONMENTS`（内核/模板类/常用宏包环境）压误报。
8. **Word 通道零变化**：上述逻辑只在 LaTeX 通道；Word 通道的产物、日志、退出码不变。

**边界（如实说清）**：纯离线判据不解析 TeX 发行版/宏包自带的定义，`BASE_ENVIRONMENTS`
之外的宏包自带环境仍可能被预检报成缺失（只是提示）；`\def` / `\let` / `\newif` /
`\renewenvironment` 不搬；`\newcounter` 只在「正文或已迁定义体用到」时搬（没用到不搬；
跨「作者前言 ↔ 本地 sty」两组的计数器依赖不闭合）；本地非标准 `.sty` 的包行不迁后，
该文件里 `\def` 类定义与它自己 `\usepackage` 的宏包不跟着走；本地支撑文件只认**同目录**；
没有 `\begin{document}` 的纯正文稿无法区分前言/正文，沿用第 120 条旧行为（整份按正文
可达收宏）。

**回归**：`tests/test_latex_preamble.py` ⑦ 组（合成夹具：本地 sty 五类 + 普通宏、撞名
跳过与 `\renewcommand` 警告、共享计数器闭包、本地 cls + 嵌套 def、正文区提示、缺失预检、
`\newcounter` 迁移与顺序、本地非标准 `.sty` 包行不迁、Word 通道零变化）。真实稿只读抽查
（2023 年第 4 期 04 稿的 `\definitionnamechange` + `\newcounter{userinput}`、2024 年第 2 期
05 稿的 `\cp` / `\cpp`、2024 年第 4 期 04 稿的 `SLCN2.sty`）已验证迁入；公开仓不记作者
姓名与稿件片段。

---

## 九、初排验收口径（基线无关 L1–L4；B-117，2026-10-21 用户拍板）

**背景**：批70 及以前 `tools/batch_case_test.py` 以「最终人工成品」为基线逐项对照
（`PAGE_DIFF` / `BIB_COUNT_DIFF` / `CITE_DIFF` / `SECTION_DIFF`），把**人工后期修改**
（初排后的一校/二校/三校/四校、作者自校、编辑增补）与软件缺陷混在一起 → 旧口径
41 篇 P1=140 不反映软件质量；用户 2026-10-21 否定「统一人工初排基线」（各篇处理参考文献
的时点不同：初排/一校/三校/四校都可能）。因此验收改为**不需要人工基线**的 L1–L4 口径。

**权威实现**：`tools/batch_case_test.py`（默认新口径；`--legacy-final` 复现旧口径）。
判定规则与说明：

- **L1 源稿一致性（自动、无人工基线）**
  1. 编译 rc0；无 `!` 错误、无 undefined citation/reference、无 Missing character（沿用既有 P0 判据）。
  2. 源正文引用/脚注标记 → 产物覆盖，或**显式报告「未识别/需人工」**（禁静默丢失）：
     Word 通道按引擎 `docxsource.link_citations()` 同一口径把源正文人年制引用换成键；未匹配的
     引用原文（如源稿笔误 `Beal Restall 2006`）→ `SRC_CITE_UNMATCHED`（P2，可枚举）；源正文
     编号引用指向未解析条目（占位键 `refNN`）→ `SRC_CITE_UNRESOLVED`（P2，可枚举）；源引用键
     在产物 bib 里不存在 → `SRC_CITE_MISSING`（P1，软件缺陷）。
  3. 源参考文献清单 → 产物 `reference.bib` 条数 + 题名集合覆盖（Word 人年制清单按题名；编号
     清单题名不可得时按引擎解析出的 bib 键比对）：缺哪条必须报 → `SRC_BIB_MISSING`（P1）；
     源清单解析不出的行 → `SRC_LIST_UNPARSED`（P2，原文保留、显式交人工/AI 核对）。
  4. 正文引用键 ⊆ 产物 bib 键（`DANGLING_CITE` P0 沿用，B-019 口径不变）。
  5. 占位符按类型枚举（作者元数据 / 图表题 / 引文出处 / 摘要关键词 / 题名 / 其他）。
  6. 元数据（作者/单位/邮箱/题名/摘要/关键词）提取率：源稿已提供该字段、产物宏仍是
     `【未识别…】` → `META_UNEXTRACTED`（P1，软件缺陷）。
- **L2 产物自洽性（自动）**：节结构计数、引用/脚注形态计数、占位符清单；现有 P0 判据
  （`CONVERT_RC`/`NO_PDF`/`TEX_ERROR`/`UNDEF_*`/`MISSING_CHAR`/`BIBER_ERROR`/
  `NONDETERMINISTIC`/`ZERO_COST`/`DANGLING_CITE`/`NO_CITES`/`DOC_CONVERT`）保持 B-019 口径不变。
- **L3 与人工成品差异：只做三分类归因**——`软件缺陷` / `源稿本身问题` / `人工后期修改
  （含作者补充）`；**只有「软件缺陷」计 P0/P1**；**页数差/版式差一律 P2/信息项（不再 P1）**。
  差异考古只对出现差异的条目查稿件仓 git 历史（只读），不做 41 篇全量基线映射；报告注明
  抽样集/证据。已知软件缺陷候选（3 样本校准，2026-10-21）：
  - 90-07：脚注转引用不完整——产物 40 parencite / 14 footnote vs 人工初排 49 / 7 →
    `FOOTNOTE_CITE_GAP`（P1）；
  - CJK 译名 bib key 质量——产物 `Ai1979/Hong1982/Tuo2012/Camap1962` vs 人工
    `Einstein1979/Reichenbach1982/Kuhn2012/Carnap1962` → **只报告**，转 backlog **B-120**，不实现。
- **L4 用户工作流 E2E**：整期出刊/目录/合并/引用库/GUI 真点（批末验收链执行，本工具不跑）。

**与旧口径的关系**：`--legacy-final` 恢复「与最终人工成品逐项对照」的旧判据
（`PAGE_DIFF` P1、`BIB_COUNT_DIFF`、`CITE_DIFF`、`SECTION_DIFF`、`PLACEHOLDER`、
`UNUSED_BIB_*`、`BIB_FIELDS`，含 88-06 案例级降级），用于与批70 报告逐项比对；
旧数字 **P0/P1/P2 = 2/140/26（批70，2026-10-21）只作历史、不作目标**。
41 篇新口径复测在批71 Phase C 由 case-lab 执行一次，结果写
`EditToolBox-notes/PRODUCT-QUALITY.md`（注明口径/日期），不手抄进本表。

**校准样本（只校准归因口径，不作基线；稿件仓只读 `git log/show`）**：90-03 周杰
`4ac6a17`（初排 19 页/80 parencite/26 footnote/0 占位 = 软件产物；末版 18 页 → 页数差归
「人工后期修改」）；90-10 李雷 `f54d62d`（源清单 25 = 初排 25 = 软件 25 题名一致；末版 26
新增 `Li2015`《名称究竟如何指称对象？一个新的名称理论》不在 docx 清单 → 归「人工后期修改
（作者补充）」）；90-07 何嘉怡 `594346d`（页 24/refs 11/section 8 一致；括号/脚注/占位符
差异 → 见上两个软件缺陷候选）。

## 十、HEAD 相对态测试的适用条件（B-155）

- 定义：断言里用 `git archive HEAD` / `git show HEAD:<path>` 取「**HEAD 态**引擎」并与**工作树**对照的测试
  （如 `tests/test_b75_coop_report_only.py`、`tests/test_batch59_coop_fulltext.py` 的「默认零变化」项）。
- **适用条件**：工作树 == HEAD（干净树 / CI 态）时，该断言才有意义；**开发态（已改未提交）必红属设计属性**。
- **收口要求**：提交后必须**复跑**该套件并在证据里记「提交后态 N/N 绿」；不得以开发态红判回归。
- **禁止**：为迁就开发态而放宽/删除断言、或把 `git archive HEAD` 改为读工作树（等于测同一份代码）。
- 配套：含此类断言的批次按 `EditToolBox-notes/baselines/gates.json` 的 `gen_docs_write.writes_allowed.head_relative_batch=2`
  四步配方走（提交代码 → `gen_docs` 写#2 → `full` 复跑 0 红 → 再提交 README）。

## 十一、脚注引用提升判据（B-199，2026-10-23；Word 通道 C 类口径补充）

> 依据：B-198 批 A 分诊（`EditToolBox-notes/drafts/b198-longtail-triage.md` §3.1/§3.3）。
> 权威实现：`slcn/footnotes.py: classify_citation()/resolve_citation()/_note_only_probe()`、
> `slcn/docxsource.py: _src_line_key()/_src_line_keys_for_works()`。回归：`tests/test_b199_footnote_promotion.py`。
> `--no-c-class-union`（C 类口径关）时本节的提升**一律不生效**，产物逐字节不变。

- **假 mixed 修正**：引导语（`参阅/参见/See/Cf./See also/转引自/引自`）在**开头**、且其后
  整段是完整文献条目时 → `reference_entry`（不因「像说明」整条判 mixed）；长条目（>260 字）
  只要能整体解析为完整条目，也不判 mixed。引导语只认开头，或句中**独立**出现（英文字界）。
- **note_only 探测**：legacy `classify()` 判 `pure_note`、文本里有题名证据（中文必须含
  **书名号**题名；英文必须含年份）、且无引者注（笔者/本文/前注/转引自…）与古典标记
  （SL/OP/罗马卷次）时，升级为待匹配短引用；匹配用 `strict=True`：题名命中、相似度 ≥0.92、
  最佳档候选**唯一**。任一条不满足 → 保持纯注释（产物与旧行为一致）。
- **真 mixed 拆分**（`mixed_split`）：拆成 `note_before + ref + note_after`。ref 可解析为
  完整条目 → 条目进并集 bib（重复按既有指纹/原文归一合并）、脚注保留并在原位注入
  `\parencite`；ref 是短引用 → 只在**命中既有键**时注入。多作品（≥2 题名）保留整段原文、
  `\parencite` 追加在末尾。古典文献（SL/OP/罗马卷次）与散文式英文论述脚注**不拆**；
  含公式的脚注不拆（走旧 mixed 渲染，避免 `$…$` 二次转义）。
- **container/booktitle 匹配**：题名不匹配时，若候选条目的题名（归一后 ≥8 字符）**逐字**
  出现在引注原文里、且作者姓仍匹配 → 命中（90-06 `Gary2004` 型：析出文献题名不同、
  容器书名在原文）。
- **文末清单原文行兜底**：短引用匹配失败时，用 `doc.ref_raw_lines`（编号清单）或
  `Ref.raw`（人年制清单）的**原文行**做题名（+年份）唯一命中 → 既有键；多行命中或题名
  归一后 <4 字符 → 不猜（90-07 Einstein、90-06 Tolstoy 型：清单字段是碎片，原文行完整）。
- **不编造**：所有字段来自原文；无证据/非唯一命中 → 保留脚注并出 warning
  （`citation_unmatched` / `mixed_manual_check`），不生成条目、不猜键。
- **验收口径**：41 篇允许变化 = `\parencite` 增加 + bib 条目增加；正文文字、页数、其它
  finding 码不变（偏差逐条记报告）。新测试 ≥8 断言，必须含负例（古典/引者注/无题名/
  多候选/无容器证据不提升）。
## 十二、生成目录判据（B-375，2026-11-06 用户拍板）

> 权威实现：`slcn/toc.py`（`TocSettings` / `chinese_entry()` / `_issue_layout()` / `_log_layout_guard()`）、
> `slcn/toctemplate.py: make_column_block()`、`toc.py`（CLI）。回归：`tests/test_b375_toc_column.py`
> + `tests/test_b121_toc_workdir.py` / `tests/test_b355_toc_layout.py` / `tests/test_infocheck_toc.py`。
> `目录设置.json` 的字段与错误语义见 `docs/ENGINE_API.md` §五 `toc.py`；这里只写判据。
> 独立候选由 `slcn/tocflow.py` 排版、`slcn/toccandidate.py` 管理采用事务，著录修正见 `slcn/tocmetadata.py`。下文表格列宽、断行及行距压缩细节只适用于旧模板路线。

- **题名与署名**：按实际模板的 `mytitle`、`mytitleEN/CN` 和第一至第五作者宏识别双语字段，宏后缀与模板语种优先于注释和姓名文字；旧格式保留回退解析。缺项与占位由检查和目录预览共用的 `tocmetadata.row` 判定。作者按同一序位配对，人数相同但角色错位也算缺项；未使用的可选 `null` 不增加作者人数。显示时可用另一语种辨认，不能跨语种替填或猜测姓名。
- **源稿完整性**：GUI 的目录流程使用 `--source-fields`，目录著录取自本期源稿；双语题名、已用作者的双语署名、卷期年和起止页明确缺失、无效或冲突时不得交付。卷期年与页数一致不代表署名完整。生成前重新检查，报告须与实时检查文本一致；候选生成和采用核对源文件指纹。旧 `entryOverrides` 在内存中忽略，手排目录不作回填来源，原设置不删除；不传该参数的 CLI 保留原目录修正与建议兼容行为。
- **次要元数据**：检查按模板提醒常规稿的摘要、适用的关键词、已用作者的机构和邮箱，以及书评的所评书出版信息等明确缺失或占位，放入 `metadataWarnings`，无则为空列表。书评没有摘要或关键词不判错；未使用的作者不要求机构和邮箱。此类提醒不进入目录硬缺项，不据此阻断生成；初排可保留占位，后期检查仍须核对 PDF 未呈现的字段。
- **修改与交付确认**：检查行支持可安全定位的题名、已用作者的姓名、单位、邮箱及适用的摘要、关键词或所评书出版信息。题名与所评书信息支持受限格式和行内数学；目录独立断行，不把目录排版写回稿件。先对比再确认，备份后仅写入所选字段；拒绝歧义、越界、不安全输入及文件变动。恢复只针对仍可验证的上次修改，也须先预览确认。写入或恢复后重新检查并提醒复编，旧目录候选失效。普通生成先预览双语 PDF，再显式确认采用；已有目录仅作保护依据，未采用不替换。高级旧模板和仅 TeX 路线保留。
- **本期无栏目**：`columnKind` strip 后为空 → 四个栏目字段（种类/中文名/英文名/主持人）**一律忽略**，
  不校验、不提示缺项；前置条件满足即可生成，全部稿件进目录。`columnKind` 只含空白（如 `"   "`）
  同样按「本期无栏目」处理，但**不静默**：CLI 打印一行「栏目类型为空或只有空格，按「本期无栏目」处理」，
  `--preview` 在 additive 字段 `columnKindNote` 里带同一条提示，供外壳原样显示。
- **专栏 / 专辑的启用四条**：`columnKind` ∈ {`专栏`, `专辑`}，且 `columnName`、`columnNameEN`、
  `columnHost` **strip 后都非空**（纯空格算缺）。四项缺任何一项、或种类无法识别 ⇒ 不启用；
  所有生成入口拒绝生成（`generate_tex` 返回失败；CLI 退出 2，**不写任何文件**，结果 JSON 也不写），
  错误消息逐项列出缺项（栏目名称 / 英文名称 / 主持人）。`column_editing`（界面是否显示栏目控件）
  只要求种类非空 —— 否则「选了专栏还没填名称」时输入框会被隐藏，永远填不上。
- **收录口径**：目录**永远列出当前报告全部篇目** —— `columnArticles` 只决定「是否带栏目标记」
  （中文 `~~~~ ` 缩进、英文标题和作者都带 `~~~~`、栏目版式），**不删条目**。专栏 = 只有勾选篇目带标记，
  **允许 0 篇勾选**（没有「至少一篇」规则，照常出两份目录，正文全部按普通条目排版）；专辑 =
  当前报告除书评专栏外的全部篇目都带标记，设置里存的 `columnArticles`（空列表 / 半截 / 上一版子集）一律忽略 ——
  重启后读到旧的空列表也不会少收稿件。无栏目 = 无原栏目标记，非书评专栏篇目按普通条目排版。勾选名两种写法都认：
  报告里的 `Meimei_Han` 与带序号的 `01 Meimei_Han`。结果 JSON 的 `articles.inToc` 恒等于
  `articles.total`（都是目录实际列出的篇数）；日志里的「（N 篇）」才表示带栏目标记的篇数
  （专辑 = 书评专栏以外篇目，专栏 = 勾选数，可 0）。**栏目正文版式按当前报告实际带标记的条目数判断**：
  专栏只标记当前报告中匹配的篇目。旧勾选全部失效时，保留栏目标题，正文按普通版式排；书评专栏的失效成员则会阻止生成。
- **书评专栏**：独立字段 `bookSymposiumArticles` 缺失或为空列表表示不设分区；非空时必须是当前报告完整文件夹名的连续末组，逐项同序且唯一。与专栏选篇重叠、成员失效、非连续或使专辑为空均拒绝生成。只按显式选择分区，不按稿件类型推断；中英文分别显示「书评专栏」与 `Book Symposium`，不设主持人。目录保持报告稿序，不自动把原栏目和普通篇目重排；需要原栏目、普通、书评专栏依次排列时先调整稿序。
- **分区交付与保护**：不固定分区篇数或分页，单页及两页上限沿用 `singlePageToc`。保留版式刷新只接受可核对全部篇目题名、作者、稿序、页码和标题行的单表或双表目录；未知结构拒绝修改。能保留版式刷新不代表能重建；旧模板重生成不覆盖无法重建的手排目录，保留原件；可另生成自动排版候选，核对后显式采用。未知版式和新候选版式不能直接用刷新页码处理，存在页码锚点也不等于刷新入口已支持。双语交付只使用本轮明确生成的两份 TeX，落位前检查两侧成品，失败恢复原 `000`。
- **独立候选与采用**：候选不继承本期、显式或上一期模板，不创建或替换正式目录。双语题名、署名、卷期年与总期号须完整，篇目标识唯一、起始页码为递增正整数；按当前报告稿序和分区生成。排版按实际高度测量，在正间距内尝试单页或两页，单篇不拆页；缺字、溢出、实排页数不符或超限即失败，不用删条目或无限压缩换取通过。`singlePageToc=true` 限每份一页，`false` 允许每份一至两页；不套用旧模板的行距压缩过程。
- **采用保护**：只有显式采用有效候选编号才进入四件套替换；采用前复核报告、设置、候选和原有目录的指纹。预览可能更新系统的最近使用记录，只有两份候选 PDF 在两次快照间允许单独的状态变更时间（`ctime`）差异；仍严格核对路径、文件身份、权限、大小、修改时间和内容摘要，读取期间的稳定性检查不变。输入变化、新候选使旧编号失效；正式替换前保留持久备份（含原文件缺失状态），异常时恢复原件，编号消费后不可复用。保护状态不代表无法另做候选，候选生成成功也不表示已经采用。
- **目录著录修正**：`entryOverrides` 只按当前报告完整、唯一的文件夹名覆盖中英文题名和署名，值为非空单行纯文本；不接受其他字段或 TeX 命令。修正仅影响目录，不改源稿或报告。旧手排文本须能与本期双语篇数、同序唯一首页、英文题名及首位作者可靠对应才提供建议；建议不自动采用，也不授权覆盖原件。
- **英文栏目标签（B-364）**：专栏 → `Column: <columnNameEN>`，专辑 → `Special Issue: <columnNameEN>`
  （单点在 `TocSettings.english_column_title`，`make_column_block` 只调它）。**只用英文名，
  绝不回退中文名**；英文名为空属配置错误（生成前已被拒绝）。中文块保持
  `专栏：X` / `专辑：X` 与 `主持人：columnHost`。
- **英文栏目版式（2026-11-14 用户纠正）**：英文栏目期 `tabularx` 列距 1em
  （`toctemplate.CANONICAL_EN_COLUMN`，与人工成品 `l@{\hspace{1em}}r` 同宽；普通期仍 2em）。
  入选篇目的**标题和作者都带 `~~~~ `**：标题首行、作者首行各带一次；多行标题/作者续行用
  `\phantom{~~~~ }` 复制同一栏目尺度，普通英文条目标题和作者都不加栏目缩进。标题断行上限按
  1em 列宽 + 页码列反推，栏目条目内部再扣实际前缀宽（`_PREFIX_PT / _CHAR_PT`）后按词边界折行；
  作者按姓名边界换行，不切姓名。**旧「标题不缩进、只标首位作者」规范已撤回**（用户
  2026-11-14 明确纠正；旧断言只代表历史机器链，不是当前人工标准）。上一篇本工具生成的 X@2em
  栏目目录属可识别历史形，规范化时升级为 X@1em；其它带 X 的自定义列仍拒绝（不猜编辑部手调
  列宽）。反向：上一期栏目源 X@1em 在本期无栏目时降回 X@2em，并移除本工具插入的 0.99 行高。
  英文栏目表另加 `\renewcommand{\arraystretch}{0.99}`（`toctemplate.ensure_column_row_stretch`，
  只在英文栏目正文版式插入；普通英文/中文不加，人工模板已有行高时不覆盖）。依据：匿名 4+6
  同形输入（前 4 篇专栏、后 6 篇普通）英文 18 行标题 + 10 行作者，fit 搜索到 10.62pt
  （1.18pt/处，< 1.57pt/处上限）回 1 页；全 10 篇都带栏目缩进时，前缀使部分标题越过 X 列
  折行阈值，实际占用高度超出 14.13pt 预算，此时按实际高度差/行数报边界，**不得删缩进、
  删条目、缩字号或负间距重叠换一页**。
- **中文两行标题缩进（B-363）**：栏目内中文条目第二行以 `\newline` 换行后，续行缩进
  **在渲染期复制首行前缀**：`\newline{\large \phantom{~~~~ }line2}`（`_CELL_INDENT`）。
  `\phantom` 是行首不被丢弃的盒子，宽度由 TeX 按当前字号现场量出，恒等于首行 `~~~~ ` 前缀；
  **不要写死 pt 数值**（按 10.5t 反推的字面宽度比实际渲染前缀宽，续行会右偏）。首行与非栏目条目不变
  （非栏目续行无 `\phantom` / `\hspace*`）；宽度守卫按同一断行结果测量（前缀已计入），
  负间距 / 超版心 / 右侧留白告警口径不变。
- **CLI 语义**：`toc.py` 的所有生成入口共用 `section_validation_error()`（含栏目、书评分区与目录修正校验）；不完整设置 ⇒ stderr
  报缺项 + 退出 2，不建 `.toolbox-tmp`、不写 `.tex`、不写结果 JSON。`--preview` 仍退出 0，
  但把 `columnEnabled`（false）与 `columnValidationError`（人话缺项）交给外壳 ——
  主按钮 / 重新生成 / 仅 TeX / 整期串行的 toc 步骤都按这一字段禁用派发。
- **喂错文件 / 假报告**：报告里一条稿件条目都没有 ⇒ `generate_tex` 打印
  `❌ 这份报告里没有找到任何稿件条目，未生成目录` 并返回 None；CLI 退出 2（`--preview` 也退出 2、
  不输出假 JSON），**不建工作目录、不写任何 `.tex` / 结果 JSON**。解析出条目但**对不上报告所在
  期目录里的真实稿件子目录**（如把某篇 `.tex` 复制成 `.txt` 当报告）同样按假报告处理：
  `report_validation_error()` 逐条判「篇名不像目录名 / 缺标题或第一作者字段 / 找不到对应稿件文件夹」，
  `generate_tex` 返回 None、CLI rc2、零写入。报告所在目录本身没有稿件子目录时（如把合法报告复制到
  期目录外）不做「对得上文件夹」这一条，仍按「总第 ? 期」rc1 警告处理。绝不静默产出空目录、
  更不能覆盖 000 里的成品。
- **主持人行防孤字（OBS-HOST-2）**：中文栏目块的主持人行在作者列 —— 栏目版式是
  `p{0.26\textwidth}`（130mm 版心约 96.2pt），专栏勾选 0 篇时的普通版式是
  `r` 右对齐列。按显示宽估算「主持人：」+ 主持人，超过列宽 90% 时格内分两行
  （嵌套 `\begin{tabular}[t]{@{}l@{}}主持人：\\<host>\end{tabular}`；
  `\newline` 在 `r` 列无效，嵌套 tabular 的 `\\` 在 `r`/`p` 两列都有效），否则单行；
  **版心与字号不变**。阈值与估算在 `slcn/toctemplate.py`
  （`_host_needs_line_break` / `_host_cell_content`）；替换宿主行必须用函数式
  `re.sub(..., lambda _m: replacement, line)` 且优先整格替换（兼容本期成品里已是
  嵌套 tabular 的旧格）——字符串 replacement 会把 `\\` 折叠、把 `\n` 当真换行
  （真换行 + `ewline` 残字）。
- **自动单页适配（B-375 round2）**：`--compile` 落位后**逐份**目录只在页数 > 1 时适配
  （1 页不重编、不改宏）；解析当前 `\vdistance` 基准（已是 `\dimexpr 基准 - Npt \relax`
  时只取基准、绝不嵌套累计），先试下限允许的最大压缩量，仍 > 1 页 ⇒ 明确失败
  （说明最终页数 / 下限 / 建议人工，rc2 + 回滚 `000*`），否则二分最小通过量
  （收敛 3pt、≤6 次二分、总编译 ≤8 次），按该值写每间距宏并**复核 1 页**；失败即恢复原文。
  下限：中文 −3pt、英文 −3.6mm（按 TeX 1mm=2.845pt 约 −10.24pt，单点在
  `slcn/tocdelivery.py` 常量；中文不变）。下限只是允许搜索的边界，**不是最终行距**：
  仍二分取「回到 1 页所需的最小压缩量」，而不是固定压到下限；继承值若仍在新下限内
  则继续搜索，若比新下限更紧则立即诚实拒绝（不无限放宽）。结果 JSON `singlePageFit` 记
  每份目录的原宏 / 新宏 / 页数 / 总压缩 / 每间距 / 尝试次数；纯 tex 与 `--preview`
  不编译、不出现该字段。重复运行不累计（从原始 tex 重写）。
   **（冻结项记录）**本节压缩判据与下限数值在 B-375 round2 冻结，B-395 只在默认路径沿用、不改其逐字节行为。
- **单页上限可配置（B-395，2026-11-28 用户选 A）**：`目录设置.json` 的 `singlePageToc`
   （默认 `true`，缺字段按 `true`）决定页数上限：`true` = 强制单页，走上面 B-375 冻结的自动压缩判据，
   91 期仍报单页适配失败；`false` = 允许 1–2 页，**跳过行距压缩**，只校验落位后的页数 ≤ 2
   （9 篇稿件 + 4 篇书评的隔离副本中英各 2 页即成功），任一份 ≥ 3 页按既有错误风格报错并走同一快照回滚 `000*`（不半交付）。
   `fit_single_page(..., max_pages=1)`：默认 1 保持旧行为；`max_pages=2` 才走两页分支。
   旧模板路线编译入口 `toc.py --compile` 调用 `deliver()` 从同一 `TocSettings` 读字段，
   结果 JSON 在编译时 additive 增 `maxPages` / `compressionSkipped`；未编译 / `--preview` 不出现。
   （R3 初排独立分页刷新候选未在基线冻结，不属本判据覆盖范围。）

### 推送文案：书评专栏与书评摘要

- 只读正式目录。按各语种的 `TOCSection` 或旧表格中的独立跨列书评标题确定末组，兼容书评另起一表。标题不算篇目、不带主持人；成员不算原专栏或专辑篇目。不同语种分区不一致时提示，不从稿型、候选文件或栏目缩进补造标题。
- 当期收录由源稿决定：英文模板取 `myabstractCN`，中文模板取 `myabstract`，不用英文摘要替代。空值、模板占位、明确注明无摘要或清洗后不含汉字的内容不生成摘要块。中文摘要可夹外文术语和公式。年度不输出摘要。
- 缺项提醒由稿型决定：文章、访谈缺中文摘要时提示篇号，仍生成文案。仅导言区明确声明 `myarticletype=bookreview` 的书评免查摘要，有中文摘要则收录、单计，不抵消其他稿件的缺项。题名、署名等照常检查。

## 十三、日常清理判据（daily，B-3xx，2026-11-07 清理页）

> 权威实现：`slcn/clean_daily.py`（`scan_daily()` 是候选范围的**唯一**定义；`run_daily()` / `restore_daily()`），
> `cleantemp.py --mode daily` 只是 CLI 分发。回归：`tests/test_clean_daily.py`（T1/T2 10 组）
> + 旧 `tests/test_b211_cleanup.py`、`tests/test_b121_toc_workdir.py`。
> 接口契约（JSON 字段 / status / rc / manifest）见 `docs/ENGINE_API.md` §五；用法见 `docs/GUIDE.md` §3.12。

- **总原则：无法证明可再生，一律保留。** 清理页只有一个日常入口（不再让用户选 aux/delivery/workspace/tocwork 档位）；
  候选是有再生依据的文件，或下列可整体撤销的工具产物。可识别但判不准的项目进入 JSON 的 `kept`。
  扫描（`scan_daily`）**只读**：不建目录、不写 manifest、不改任何文件。
- **回收（可再生 / 可识别）**：编译辅助 `.aux .bcf .blg .run.xml .synctex.gz .fls .fdb_latexmk .toc .lof .lot .nav .snm .vrb .bbl-save-error .ds_store`；
  编译 `.log`（要求有 TeX 引擎 banner，且同目录有同名 `.tex`）；`.bbl`（同目录有 `.bib`，或同目录 `.tex` 声明了 `\addbibresource` / `\bibliography`）；
  `.out`（有同名 `.tex`）；期目录根的时间戳 tex `(Chinese Content|contents)_YYYY-MM-DD_HH-MM-SS.tex`；
  根级 `目录结果.json`；旧信息检查报告组（按 `信息检查YYYY_MM_DD_HHMMSS` 的 stamp 分组，**保留最新一组** `txt`/`json`/`_摘要` 三件组，只回收更旧的组）。
- **工具工作区**：期目录根级 `.toolbox-tmp` 按整目录回收，内部普通备份名随目录搬移。仅回收持久状态与成功交付回执一致、无待应用事务或活动锁的 R3 初排 `.aiw`。进行中、待应用、损坏与未知状态均保留并给出原因，AI 的冻结暂存目录也保留。工作区含链接、挂载点、受保护目录、源指纹或潜在嵌套 AI 任务时保留整棵。
- **工具生成的 Bib 备份**：仅命中完整基名 `reference.bib.YYYYMMDD-HHMMSS-ffffff.bak`，各数字段定长。其他备份与 `.slcn-源指纹.json` 保留。
- **保护（保留）**：最终 `.tex/.pdf`、图、样式、文献、设置；引用闭包（`\input/\include` 递归、`\includegraphics`、`\addbibresource/\bibliography`，
  含 `\graphicspath` 与间接引用；`\input` 支持花括号/引号/无花括号三种写法；按真实编译 cwd（文章目录优先）解析，
  同名多来源**全部保护**；符号链接别名保护其可解析的 realpath 目标，指向根外只保护别名、不读目标不递归；缺失/动态路径/绝对路径/越界一律报错）；
  `original/origin/原稿/源稿/原始稿` 系目录（**不进入、不遍历**）；
  备份/历史/待核目录与备份文件名；未知 `.log`；自定义 `.out`（无同名 tex）；无来源 `.bbl`；非标准命名的信息检查文件；
  `.tex.bak`；符号链接（**不跟随**）；普通目录；最新一组信息检查报告；`.toolbox-trash` 与 SKIP 目录内的一切；期目录之外的路径（不跟随、不越界）。
- **引用闭包优先**：即便后缀属可回收，只要被任意 tex 直接/间接引用（含显式 `\input{foo.bbl}`、`\input{foo.out}`），
  一律转 `kept`（`kind=referenced`）；若引用落在目录候选内，保留整个目录。
- **预检失败 = 零写入**：引用缺失/越界/绝对路径/动态路径、目录不可读、tex 不可读、回收目录/批次是符号链接或真实路径越界
  → `errors` 非空，`status=preflight_failed`、`rc=2`，不建批次、不搬任何文件。
- **可恢复批次与停止**：一个 `operationId` = 一个批次 `<期目录>/.toolbox-trash/<目录名>-<operationId>/`；**先把清单/意图持久化再搬移**，
  manifest `schema=3` + `kind="daily"`，每项 `planned → moving → moved|failed` 逐项落盘（`file` 条目在搬移前流式写入内容 `sha256`，随 `moving` 先落盘再搬移）；`SIGTERM/SIGINT` 只置停止标志：
  目录条目用独占重命名整体搬移和撤销，失败时保留源目录。扫描期零写入，搬移中断 `status=cancelled`（`count` 只算已搬成功数）且已搬文件可由 `--restore` 恢复。
- **恢复（所有入口同一套预检）**：校验 manifest 的 root（realpath 容错）/ 批次必须位于 `<root>/.toolbox-trash/` 下 /
  回收目录、批次、父目录与条目不得经符号链接越界 / 拒绝路径穿越与绝对路径 / 目标已存在不覆盖（保留可重试）；
  manifest 缺失、坏 JSON、条目非法 → `preflight_failed`、`rc=2`、`ok=false`、**零写入**，批次保留可重试（修清单后直接重试）。
  **CLEANUP-R07 起**这套预检还含**版本闸**（`schema` 值不认识 → 整批拒绝 `preflight_failed`、rc2 零搬运）与**内容摘要闸**
  （`schema=3` 逐文件核对内容 sha256，不符/缺字段 → 整批拒绝零搬运）；旧 v1/v2 允许恢复但告警 `RESTORE_UNVERIFIED`（无内容摘要、无法校验篡改）。
- **恢复账本**：每条成功搬回后 manifest 该条 `status` 原子置 `"restored"`；重试时已恢复条目计 `alreadyRestored`
  （目标仍在），**不再报 "Missing in trash"**；冲突/缺失进 `skipped`，全部恢复完 → `success`，本次无新恢复 → `empty`。
  daily 批次冲突/缺失 → `partial`（rc2、`ok=false`）；旧 v1/v2 批次保留旧语义（只 warning、rc0）。

---

## 十四、Springer `sn-jnl` 这类「完整期刊类」来稿（第 142 条补丁，2026-11-16）

**问题**：作者交来的不一定是 `article` 稿或本刊旧模板稿，而是**别家期刊的完整模板稿**——
`\documentclass{sn-jnl}` 加一个同目录的 `sn-jnl.cls`。那套 `.cls` 不是作者的自定义宏集合，
而是一整套版式实现：它成批 `\renewcommand` 了 LaTeX 内核/标准文档类**已经定义**的名字
（字号 `\small`/`\footnotesize`、分节 `\section`/`\subsection`/`\subsubsection`、标题页
`\maketitle`…），还用 `\RequirePackage{natbib}` 装了参考文献宏包（作者 `.tex` 前言里一个
字都没有）。第 130 条把它们当「作者的本地旧模板定义」搬，撞出三个致命错：

- 迁 `\renewcommand{\small}` → 套进本刊类后版面语义全错；降为 `\newcommand` 则
  `Command \small already defined` 致命错，整篇无 PDF；
- 作者的 `\citep`/`\citet` 原样留在正文（natbib 触发条件从前只看**作者前言**有没有
  `\usepackage{natbib}`）→ biblatex 下 `Undefined control sequence`；
- sn-jnl 专有的前置命令 `\affil`/`\keywords`/`\pacs` 留在正文里 → 本刊模板没有这些定义，
  编译即报错（这些信息本来就由 texfront 解析进模板 `my*` 字段，正文里那份是重复的）。

**口径**（权威实现：`slcn/preamble.py`、`slcn/sources.py`、`slcn/build.py`）：

1. **别家文档类的内核/类内已定义命令不迁入产物**。判据是一张**常量白名单**
   `KERNEL_DEFINED_NAMES`（29 个名字：字号 10、分节 7、标题页/文档元数据 7、版式与脚注 4、
   别家分类号 1），命中即**不搬**，只记账：`PreamblePlan.kernel_skipped` 记「名（来源文件）」，
   `skipped` 日志写「…（`来源`：LaTeX 内核/文档类已有，未搬）」。**不搬的理由是双向的**：
   保留 `\renewcommand` 会改坏本刊版式，降为 `\newcommand` 会撞 `already defined`。
   命中判断在「正文真正用到」的筛选**之后**，所以没被正文用到的内核名不会出现在
   `kernel_skipped` 里（不是整表扫）。该表只作用于**本地支撑文件**（`.cls`/`.sty`/`.def`/`.cfg`），
   作者 `.tex` 前言里自己写的 `\renewcommand` 若撞模板命令名，走第 130 条的**自动改名迁入**路径
   （日志写明「宏名冲突，已自动改名」，定义降为 `\newcommand`、正文同步改名；实测与 BASE 一致，非本轮引入，
   见 `d4final` 复证：`\cndash` → `\newcommand{\slcncndash}{---}`）。
2. **`\renewcommand` / `\newcommand` 的正常迁移不受影响**（防过度跳过）。
   （以下两条口径只对**本地支撑文件**（`.cls`/`.sty` 等经 `\usepackage` 采到的文件）里的定义成立；
   作者 `.tex` 前言里的同名情形见①——`converted_renews` 的**唯一写入点**在 `preamble.py` 的
   `_plan_local_definitions`，作者前言的定义不走它：新名原样迁入，撞名的按①自动改名。）
   真·新名照旧迁入 `definitions` + `lines`；本地支撑文件里模板缺对应命令的
   `\renewcommand` 照旧降为 `\newcommand` 迁入并进 `converted_renews` + 警告。
3. **natbib 触发条件收窄到「正文真的出现 natbib 专有引用命令」**。`plan_migration()` 里
   三个条件同时成立才把 `"natbib"` 登记进 `PreamblePlan.replaced_packages`：
   ①`body_text` 非空；②模板（骨架或 `.sty`）加载了 `biblatex`；③正文匹配
   `\\(?:citep|citet|citealt|citealp)(?![A-Za-z])`。负向环视刻意排除 `\citestyle` /
   `\citepunct` / `\citetext` 这类同前缀**排版设置**命令；`\cite` 刻意**不**触发也不改写
   （biblatex 本来就定义它）。登记后 `build.py` 既有分支调 `rewrite_natbib_commands()`
   把正文改写成 biblatex 等价命令（`\citep`→`\parencite`、`\citet`→`\textcite`、
   `\citealt`→`\cite`、`\citealp`→`\parencite`，星号形式保留），日志与「⚠ 注意事项」明写
   改写处数（**不静默**）。作者前言里的 `\usepackage{natbib}` 包行本来就不迁
   （`BIBLATEX_REPLACED_PACKAGES`，第 141 条）。
4. **别家文档类的作者前置区专有命令，守卫条件成立时整段切除**。`extract_body_text()` 先在
   第一个 `\section`/`\chapter` 之前找 `\title` → 其后第一个 `\maketitle`，得到候选段
   `\title…\maketitle`；**只有当这段里出现**别家专有命令（`FOREIGN_FRONTMATTER_CMDS`：
   `affil`/`keywords`/`pacs`/`bmhead`/`fnm`/`sur`/`spfx`/`sfx`/`orcid`/`artnotes`，按**行首**
   匹配）时，才认定整段是别家的前置块并**整段切掉**（含 `\title`/`\author`/`\maketitle`），
   否则一个字都不动。守卫目的：纯 `article` 稿的**单位/邮箱只写在 `\author{}` 里**，
   盲删就丢信息（语料实测 4 篇会中招）；整段切而不是逐行删，是因为作者的 `\maketitle`
   会与模板的 `\printtitlepage` 撞成两个标题页。跨行花括号体按 `\brace_depth` 续删到配平，
   `\{`/`\}` 转义按 TeX 语义跳过。候选段之外的前置命令仍走逐行删（退化路径）。

**边界（如实说清）**：内核白名单是**手写常量**，不是从 TeX 发行版读的——名单外的内核命令
（第三方类重定义的更冷门的名字）仍会被当作者定义搬入；名单**只增不改**时要同步改本节数字
与本条回归断言。专有命令按**行首**匹配：`\author{张三}\affil[1]{单位}` 写在同一行时守卫
不触发、前置块整段保留（已知局限，宁可留多余命令也不误删作者信息）。`extract_body_text`
不看 LaTeX 注释，正文里被注释掉的 `% \citep{x}` 也会触发 natbib 登记（结果只是多重写了几处
注释里的命令，不影响编译）。natbib 触发只看命令名不看语义：真·natbib 与 biblatex 的
`\citep` 都有定义时本刊一律按 biblatex 走，样式差异交编辑核对（日志已提示）。

**回归**：`tests/test_sn_jnl_migration_20261116.py`（8 组 70 条断言：跳过表本身 7 条、
不迁判据 12 条、防过度跳过 6 条、natbib 触发 14 条、守卫切除 11 条、守卫反例 6 条、
`\brace_depth` 3 条、端到端产物 11 条）。夹具全部 `tempfile` 现造（简化版 `sn-jnl.cls` +
`\documentclass{sn-jnl}` 正文），不读外部模板目录、不跑 xelatex；`tests/test_latex_preamble.py`
⑦⑧ 组仍为第 130 条 / bbding 冲突的权威回归。

---

## R3 任务书规则口径（2026-11-18）

任务书的文献核实规则按材料选用（`ai_workflow_taskbook.DEFAULT_RULE_SECTIONS`）：所有条目（核实范围=全部已提供字段）、
article（卷期页码/DOI、网页年≠出版年）、book（编者角色、版次进 title 不单列、不混 address）、
incollection/inproceedings（章节作者≠母书组织者）、其他实际出现类型（不降 misc、不填虚构）、
语言与排版字段（含 §四.1 的所引版本语种规则、userf/language/大小写保护/英文标点/基金写专用宏）、来源质量（落地页优先、
聚合站仅线索）、不确定性（保留原值+注释、不编造）。规则只作为核对口径随任务书附给模型，
软件侧不据此自动改写；采纳动作白名单只有 `metadata_fill`（填空/占位值且源证据明确）与
`footnote_link`（唯一 span、键在最终 Bib），其余发现一律 `report_only` 不写入。
