# SLCN 稿件转换器

把作者提交的 **LaTeX 源文件**或 **Word 文稿**，转换为符合《逻辑学研究》标准的**可编译初排稿**
（`.tex` + `.bib` + `.pdf`）。引擎是 Python（`convert.py` + `slcn/`），界面是 Flet
（`sources-flet/`，唯一壳，15 个页面）：Windows 打包时引擎由 `Engine/tools/build_win_sidecar.ps1`
编成 sidecar 一并装进 exe（`py -3.14 -m flet.cli pack …`），macOS 由 CI 打包。
它**只服务「初排」这一个环节**：一校~四校、目录序号前缀（三校/蓝样后才由人工加）、蓝样都不归它管。

**本文件只是入口**：这是什么 → 红线 → 怎么跑 → 该读哪份文档 → 当前状态 → 验收链条 → 维护规则。
细节在 `docs/` 下**按读者分档**（案例法是只增不改的证据，不跟使用指南混放）。
**不要再往本文件里追加内容** —— 规则见文末「文档维护规则」。

**它在做什么（两条通道）**

| 通道 | 输入 | 做法 |
|---|---|---|
| A · LaTeX | 作者交的 `.tex`（常是「新正文 + 上一轮模板稿」两个文件） | **多源合并**：元数据取自旧模板稿、正文取自新稿、骨架用新版模板 |
| B · Word | 作者的 `.docx` | 直接读 Word XML 解析（OMML 公式 / 斜体 / 脚注 / 图片 / 表格），再按《排校手册》套规则 |

产物长这样（`--out` 下按作者姓名建目录，**初排阶段刻意不加数字前缀** —— 序号是三校/蓝样后才由人工加的）：

```text
Lei_Li/
├── Lei_Li.tex      ← 目标 tex
├── Lei_Li.pdf      ← --compile 才有
├── reference.bib
├── SLCN-MIX.sty     ← 与 --sty 一致
└── original/        ← 源稿归档（只读副本）
    └── 李雷 当代逻辑论题鸟瞰.docx
```

**仓库地图（目录级）**：`Engine/` 引擎（Python，唯一一份逻辑）｜`sources-flet/` 界面
（Flet，唯一壳，15 个页面；旧 Tk/SwiftUI 壳已于 2026-11-01 批 108 删除）｜`Engine/docs/` 文档｜
`<期号>目录/` 真实稿件（**只读**）｜`编辑笔记/` 模板与《排校手册》（规范的权威文本）。

---

## ⛔ 红线（两条，先记牢）

1. **原稿只读** —— 全程不修改任何作者来稿；`original/` 只是归档副本。产出写在 `out/`（已 gitignore）
   与 `--out` 指定的输出根目录。
2. **稿件仓不做任何 git 写操作** —— 作者来稿所在的 `Studies_in_Logic_Database` 里禁止
   `git add` / `git commit` / `git push`，以及任何改写历史或远端引用的操作；要动先征得用户同意。
   只读的 `git status` / `git log` / `git diff` / `git rev-parse` 允许用于自查。
   **本仓（工具箱）与笔记仓的口径不同**：会话可以自行提交推送，但要**攒批次**（一轮工作一条提交）、
   不要频繁推 —— 单点清单见仓库根 `AGENTS.md`「红线（硬约束）」3。

> 原文与完整措辞在 [`docs/GUIDE.md`](docs/GUIDE.md)「三、用法」末节（版本控制红线）；
> 提交节奏与稿件仓的例外见仓库根 `AGENTS.md` 红线 3。

---

## 怎么跑（最短路径）

```bash
cd Engine
PY=/opt/homebrew/bin/python3.14        # 跑普查/测试用的解释器（依赖在项目自己的 vendor/）

# Word 文稿 → 初排稿（李雷）
$PY convert.py \
    --source "/…/10 Lei_Li/original/李雷 当代逻辑论题鸟瞰.docx" \
    --out    "/…/2026年第5期(90)" \
    --compile

# LaTeX 多源合并（正文取自新稿 + 元数据取自上一轮模板稿）
$PY convert.py --source "/…/main.tex" --metadata "/…/example puzzle.tex" \
               --out "/…/2026年第5期(90)" --compile

# 先看会发生什么，不落盘
$PY convert.py --source X.docx --out Y --dry-run

# 一键自查（第二十二批；--full 为发版前全套）
$PY tools/selfcheck.py
$PY tools/selfcheck.py --full
```

**第一次跑先装依赖**（三个包，装进项目自带的 `vendor/`）：

```bash
cd Engine
python3 -m pip install --target vendor -r requirements.txt
```

**外部依赖（条件必需）：LibreOffice（`soffice`）** —— Word 稿里的 MathType/OLE 公式预览图是 WMF/EMF，
XeLaTeX 不能直接嵌入，引擎用 `soffice --headless --convert-to pdf` 批量转 PDF 后再 `\includegraphics`。
**条件必需**（仅含 MathType/OLE 公式的 Word 稿、以及「导出原稿 PDF」需要；LaTeX 稿/OMML 公式稿可不装）；
**fail-soft**：未安装/找不到 `soffice`（`SLCN_SOFFICE` → PATH → 三平台常见安装位置）时**不报错、不阻断出稿**，
Word 通道把公式图渲染为 `\IfFileExists{figN.pdf}{…}{\fbox{\scriptsize 公式图缺失}}` 占位，
并在初排日志的「注意事项」里 warning（`N 个公式/图片未能导出（WMF/EMF 需要 LibreOffice soffice 转换…）`）。
LibreOffice 免费开源但**不随工具箱打包/分发**（含 MathType 公式的 Word 稿须自行安装）；检查/安装命令见 `../使用说明.md` §一
「Word 公式图（MathType）与 LibreOffice（条件必需）」，平台/定位细节见 `docs/ENGINE_API.md` §七。
同理，「导出原稿 PDF」（矢量形状人工截图用）也依赖它，缺它时该步骤跳过并说明。

**源文件必须显式给（`--source` 必填）**，工具不做自动发现；`run_poc.py` / `corpus.py` 的自动发现
**只给回归用**。完整参数表、依赖、GUI 各页在干什么、报错对照，见
[`docs/GUIDE.md`](docs/GUIDE.md) 与 **[`使用说明.md`](../使用说明.md)**（后者是面向编辑的操作手册）。
GUI 一句话：Flet 单壳（`sources-flet/`）15 个页面按编辑流程分组排（单篇稿件 → 整期装配 → 引用库 → 设置）；Windows exe 由 `flet pack` 产出、引擎 sidecar 由 `tools/build_win_sidecar.ps1` 生成（旧 mac `.app` 与 `build.sh` 已于批 108 删除）。

---

## 文档地图（想干什么 → 读哪个文件）

| 想干什么 | 读哪个文件 |
|---|---|
| 第一次接触这个项目（人或 AI） | `AGENTS.md`（仓库根：必读顺序 + 禁止事项 + 验收清单）→ 本文件 |
| **跑起来**：依赖、CLI 参数、GUI 各页、常见报错对照 | [`Engine/docs/GUIDE.md`](docs/GUIDE.md) |
| **查判据/口径**：三态、体例签名、bib 规范、任务书、占位符与覆盖键 | [`Engine/docs/RULES.md`](docs/RULES.md) |
| **写给外壳的契约**：CLI / 退出码 / 环境变量 / 产物路径 / 平台要求（Flet 外壳按它调；旧 mac/Windows 双壳已删） | [`Engine/docs/ENGINE_API.md`](docs/ENGINE_API.md) |
| **一校核查规则表**：《排校手册》《流程化经验书》的规范 → 可执行规则（含**未实现清单与原因**） | [`Engine/docs/PROOF_RULES.md`](docs/PROOF_RULES.md) |
| **模板合规规则表**：初排稿/产品目录的 8 条 report-only 规则（T1–T8）与降级清单 | [`Engine/docs/TEMPLATE_RULES.md`](docs/TEMPLATE_RULES.md) |
| 查某个 bug/规则的**根因 + 实测 + 验收**（第 1–30 条） | [`Engine/docs/cases/01-30.md`](docs/cases/01-30.md) |
| 同上（第 31–61 条；含 task-7 清账与并入记录） | [`Engine/docs/cases/31-61.md`](docs/cases/31-61.md) |
| 同上（**第 62 条及以后**：新发现一律追加在这里，一条一节、编号连续） | [`Engine/docs/cases/62+.md`](docs/cases/62+.md) |
| 接手干活：已完成到哪、下一步做什么、还有什么没做 | [`Engine/HANDOFF.md`](HANDOFF.md) |
| 最近几轮到底发生了什么（**只追加**的历史日志，§一–§十七+） | [`Engine/out/SESSION_HANDOFF.md`](out/SESSION_HANDOFF.md) |
| 编辑视角的操作手册（可以直接发给同事的那份） | [`使用说明.md`](../使用说明.md) |
| 当前状态的数字**怎么算出来的 / 怎么更新** | [`Engine/tools/gen_docs.py`](tools/gen_docs.py) |
| 文档自检：AUTO 块是否过期、引用路径是否存在、条目号是否可查、零丢失 | [`Engine/tests/test_docs_consistency.py`](tests/test_docs_consistency.py) |

---

## 当前状态（自动生成）

> 两个指标口径：**裸相似度** = 端到端字符级相似度（不做归一化）；**内容准确率** = 只惩罚实词增删改（L3）。
> 完整定义与 2026-10-13 的历史基线见 [`docs/RULES.md`](docs/RULES.md) §七。

> 下面这一块由 [`tools/gen_docs.py`](tools/gen_docs.py) **现算**并就地更新，
> **不要手改**（校验：`python3.14 tools/gen_docs.py --check`；改了代码忘了更新它，
> `tests/test_docs_consistency.py` 会红）。块内不含时间戳——否则 `--check` 永远失败；
> 新鲜度看块内各数据源的 sha256。

<!-- AUTO:STATE:BEGIN -->
**测试**（`python3` + `PYTHONPATH=Engine/vendor`）：**238 套件 / 9641 项断言 / FAIL 0 行** ❌ test_compilefix_l15_environment_migration(startup failed rc=1)（异常套件 1/238，明细见下）（不含 `test_docs_consistency.py` 自身：它调用本脚本，属自指）

套件明细：`test_a2b_planning_evidence` 0 ｜ `test_abstract_label` 61 ｜ `test_affil_from_bio` 57 ｜ `test_ai_bib_candidate_c_20261117` 96
`test_ai_reply_field_review_20261120` 0 ｜ `test_ai_text_corrections_c_20261117` 80 ｜ `test_ai_workflow_cli_c_20261117` 62 ｜ `test_ai_workflow_delivery_20261118` 0
`test_ai_workflow_library_20261118b` 0 ｜ `test_ai_workflow_reply_20261118` 0 ｜ `test_ai_workflow_reply_import_20261118b` 0 ｜ `test_ai_workflow_scope_20261118b` 0
`test_ai_workflow_state_r3` 0 ｜ `test_ai_workflow_taskbook_20261118` 0 ｜ `test_aibib` 90 ｜ `test_author_block_fund_split_20261117` 53
`test_author_plausible` 60 ｜ `test_authornorm` 76 ｜ `test_b115_toc_preview` 7 ｜ `test_b115_toc_result` 31
`test_b116_bib_review_sha` 7 ｜ `test_b121_toc_workdir` 49 ｜ `test_b159_gen_docs_state_line` 14 ｜ `test_b188_bibdb_maintenance` 82
`test_b199_footnote_promotion` 48 ｜ `test_b204_health_ignore` 40 ｜ `test_b205_ack_duplicates` 60 ｜ `test_b211_cleanup` 90
`test_b268_conflict` 15 ｜ `test_b268_frontmatter` 17 ｜ `test_b268_noteurl` 18 ｜ `test_b268_report` 19
`test_b270_url_note` 27 ｜ `test_b285_contract` 48 ｜ `test_b285_diagnose` 179 ｜ `test_b285_report_header` 64
`test_b287_coop_metadata` 43 ｜ `test_b288_taskcard` 52 ｜ `test_b290_bib_parse_fixes` 43 ｜ `test_b291_bibdb_institution_guard` 64
`test_b301_placeholder_author` 41 ｜ `test_b303_coop_bak_recycle` 30 ｜ `test_b307_abs_label` 27 ｜ `test_b307_bib_syntax` 21
`test_b307_heading_no_sep` 36 ｜ `test_b309_gate_speedup` 48 ｜ `test_b311_slices` 53 ｜ `test_b312_footnote_container` 13
`test_b312_post_en_rules` 0 ｜ `test_b355_toc_layout` 62 ｜ `test_b375_toc_column` 68 ｜ `test_b375_toc_fit` 55
`test_b375_toc_host` 33 ｜ `test_b375_toc_preview_source` 16 ｜ `test_b375_toc_rollback` 25 ｜ `test_b395_toc_two_pages` 26
`test_b71_word_author_meta` 81 ｜ `test_b73_bibdb_adjudication` 84 ｜ `test_b73_footnote_bare_cite` 45 ｜ `test_b74_fulltext_analysis` 99
`test_b74_gen_docs_write_once` 15 ｜ `test_b75_b137_cite_residual` 39 ｜ `test_b75_coop_report_only` 63 ｜ `test_b76_bibdb_lint` 40
`test_b77_b136_auto_single_source` 37 ｜ `test_b79_b131_delivery_record` 27 ｜ `test_bare_email` 32 ｜ `test_batch45_bib` 10
`test_batch46_bib` 10 ｜ `test_batch47b` 4 ｜ `test_batch48` 5 ｜ `test_batch49_cclass` 32
`test_batch49_cclass_render` 8 ｜ `test_batch49_no_cites` 10 ｜ `test_batch52_default_on` 16 ｜ `test_batch52_u1` 11
`test_batch54_coop` 101 ｜ `test_batch56_coop` 54 ｜ `test_batch57_coop_apply` 71 ｜ `test_batch58_bibdb_auto` 79
`test_batch58_bibdb_hits` 54 ｜ `test_batch59_coop_fulltext` 59 ｜ `test_batch60_llm_fulltext` 69 ｜ `test_batch61_bibdb_rules` 54
`test_batch63_api_char_cap` 14 ｜ `test_batch63_chat_no_limit` 20 ｜ `test_batch63_fulltext_apply` 39 ｜ `test_batch63_metadata_docx` 37
`test_batch63b_metadata_json` 88 ｜ `test_batch68_bibparse` 36 ｜ `test_batch68_p0fix` 16 ｜ `test_batch68_word_numbering` 53
`test_batch70_b001` 46 ｜ `test_batch_case_test` 0 ｜ `test_bib_key_determinism` 29 ｜ `test_bib_protection_forms` 45
`test_bib_report_reliability_c_20261117` 31 ｜ `test_bib_url_render` 60 ｜ `test_bibdb` 392 ｜ `test_bibdb_rehash` 31
`test_bibdb_verify` 88 ｜ `test_bibnorm` 46 ｜ `test_bibparse_inline_pct` 50 ｜ `test_bibreport_note_and_clause` 49
`test_bookreview_metadata_20261208` 0 ｜ `test_checkbib` 105 ｜ `test_citation_year_fallback` 31 ｜ `test_cite_roman_locator_20261203` 46
`test_clean_daily` 238 ｜ `test_cleanup_manifest_contract` 44 ｜ `test_cleveref_tikz_migration_20261127` 0 ｜ `test_cn_author_split` 38
`test_cn_dot_heading` 60 ｜ `test_cn_journal_numbered` 37 ｜ `test_coauthor_en` 28 ｜ `test_compilefix_b2a_display` 0
`test_compilefix_b2a_injection` 0 ｜ `test_compilefix_b2b_artifacts` 0 ｜ `test_compilefix_cli` 0 ｜ `test_compilefix_cli_e2e_20261127` 0
`test_compilefix_cli_stitch_20261127` 0 ｜ `test_compilefix_convert` 0 ｜ `test_compilefix_l15_environment_migration` 0 ｜ `test_compilefix_l1_cli` 0
`test_compilefix_l1_diagnostics` 0 ｜ `test_compilefix_l1_r3` 0 ｜ `test_compilefix_l1_rules` 0 ｜ `test_compilefix_l1_source_area_20261127` 0
`test_compilefix_l1_transaction` 0 ｜ `test_compilefix_limits` 0 ｜ `test_compilefix_migration_family_20261127` 0 ｜ `test_compilefix_model` 0
`test_compilefix_multiround_20261127` 0 ｜ `test_compilefix_namespace_rebuild_20261127` 0 ｜ `test_compilefix_postbib_migration_20261127` 0 ｜ `test_compilefix_recompile` 0
`test_compilefix_retention` 0 ｜ `test_compilefix_safety` 0 ｜ `test_compilefix_source_area_guard` 0 ｜ `test_compilefix_workflow` 0
`test_convert_compile_clean` 11 ｜ `test_convert_metadata_detect_lang` 9 ｜ `test_convert_proof_autofix` 74 ｜ `test_corpus_fixture_paths` 26
`test_docx_labels` 41 ｜ `test_docx_math_spacing` 45 ｜ `test_docx_quote_footnote` 16 ｜ `test_docxxml_deterministic` 14
`test_duplicates_merge_plan` 26 ｜ `test_en_abstract_sibling` 66 ｜ `test_en_docx_funding_cites_20261116` 133 ｜ `test_en_locator_roman_20261203` 52
`test_en_slot_placeholder` 23 ｜ `test_english_manuscripts` 28 ｜ `test_envcheck` 68 ｜ `test_evidence_injection` 27
`test_f01_en_docx_funding` 17 ｜ `test_f02_discontiguous_pages` 48 ｜ `test_f5_fund_dedupe_20261117` 23 ｜ `test_footnote_id0` 16
`test_gen_docs_gate_reliability_20261115` 210 ｜ `test_incollection_fields` 46 ｜ `test_infocheck_toc` 145 ｜ `test_issue_orderdraft` 0
`test_issue_pageplan` 0 ｜ `test_issue_paging_toc` 0 ｜ `test_issue_paging_windows` 0 ｜ `test_issue_refreshpages` 0
`test_issue_renamefolders` 0 ｜ `test_issue_tools` 59 ｜ `test_latex_appendix` 20 ｜ `test_latex_preamble` 199
`test_llm_error` 10 ｜ `test_llm_finish_reason` 65 ｜ `test_llm_knobs` 27 ｜ `test_llm_request_params` 12
`test_llm_responses` 62 ｜ `test_llm_thinking_and_reasoning` 56 ｜ `test_llm_usage_and_jsonmode` 61 ｜ `test_mc02_en_subsection_case_20261113` 12
`test_mc04_pushcopy_tex_macros_20261113` 6 ｜ `test_merge_into` 52 ｜ `test_merge_record_provenance` 36 ｜ `test_metadata_source_en_cn_field_mapping_20261127` 0
`test_metadata_source_preview_lang` 0 ｜ `test_migration_audit` 0 ｜ `test_migration_error_lookup` 0 ｜ `test_mock_keyed_responses` 18
`test_multisource_discovery` 22 ｜ `test_narrative_author_year_citations` 79 ｜ `test_omml_stack` 17 ｜ `test_omml_structures` 28
`test_pair_summary_v20_20261117` 39 ｜ `test_paths` 19 ｜ `test_pdfmerge` 38 ｜ `test_pkg_b375r_toc_robustness` 106
`test_pkg_b377_sortlocale_sortname` 77 ｜ `test_pkg_fix_20261112_q4` 34 ｜ `test_pkg_fix_20261112_q56` 28 ｜ `test_pkg_fix_20261112_q789` 48
`test_pkg_p02_delivery` 76 ｜ `test_pkg_p02_promote_sigterm` 58 ｜ `test_pkg_p02h_guard_hardening` 74 ｜ `test_pkg_p02r_convert_contract` 53
`test_pkg_p03_taskbook_modes` 95 ｜ `test_pkg_p04_atomic_merge` 95 ｜ `test_pkg_p05_pushcopy` 23 ｜ `test_pkg_p06_query_paging` 108
`test_pkg_p07_bib_asset` 55 ｜ `test_platform` 85 ｜ `test_preamble_migration_blocks` 0 ｜ `test_proofcheck` 310
`test_r3_dirpush_default_000` 22 ｜ `test_r3_docx_group_text` 17 ｜ `test_r3_language_mode` 43 ｜ `test_r3_toc_host` 46
`test_ref_raw_lines` 39 ｜ `test_refmark_raw_refs` 29 ｜ `test_refs_apa_struct` 68 ｜ `test_refs_attach` 29
`test_refs_batch45a2` 27 ｜ `test_refs_p0_2026_10_18` 30 ｜ `test_refs_p1_2026_10_18` 89 ｜ `test_ruleset` 20
`test_run_record` 36 ｜ `test_search_refs` 54 ｜ `test_selfcheck` 62 ｜ `test_sep_style` 30
`test_sn_jnl_migration_20261116` 70 ｜ `test_sn_multi_author_20261117` 0 ｜ `test_table_images` 11 ｜ `test_tail_block` 74
`test_tex_frontmatter` 0 ｜ `test_unmatched_in_report` 76 ｜ `test_verify_scope` 75 ｜ `test_vml_footnotes` 4
`test_word_tail_metadata_body` 38 ｜ `test_xref_autoref` 14
异常套件：`test_compilefix_l15_environment_migration` startup failed rc=1

**普查**（来源：笔记仓冻结基线 `baselines/docx_audit.csv`，132 份源稿；成功解析 **132** 份 / 解析失败 **0** 份；三态互斥、相加 = 篇数）：

| 字段 | `ok` | `fail` | `absent` |
|---|---|---|---|
| 题名 `title` | 131 | 0 | 1 |
| 副标题 `subtitle` | 18 | 1 | 113 |
| 作者 `author` | 73 | 3 | 56 |
| 单位 `affiliation` | 61 | 3 | 68 |
| 邮箱 `email` | 45 | 1 | 86 |
| 中文摘要 `abstract_cn` | 81 | 3 | 48 |
| 中文关键词 `keywords_cn` | 67 | 7 | 58 |
| 英文题名 `title_en` | 78 | 0 | 54 |
| 英文摘要 `abstract_en` | 75 | 0 | 57 |

- `n_headings` 合计 **611**；`n_bib` 合计 **2233**
- sha256[:12]：`baselines/docx_audit.csv` = `95d97871fafa`，`baselines/docx_audit.txt` = `ba87c1c57fc5`（来源：笔记仓冻结基线；与 `_ok` 列交叉核对，不一致 **0** 行 ✅）

**corpus 回归**（`out/corpus/corpus.csv`）：成功 **69 / 90** 篇；裸相似度中位 LaTeX **98.49%**、Word **89.42%**（第 125 条起去重确定性：同输入连跑两遍 `corpus.csv` 应逐字节一致，不一致即回归）

**占位符**（`out/corpus/**/*.tex` 里 `【未识别：…】`）：**228 处 / 52 篇**

**红线只读快照**（只跑 `git rev-parse` / `git status`，不写）：本机工作区状态不写进提交物；现况见 `out/gen_docs-state.txt`（不提交）
<!-- AUTO:STATE:END -->

---

## 固定验收链条（本轮/以后每次改完都要走完，缺一项不算完）

1. **普查逐行 diff** —— `python3 docx_audit.py` 全库复查，与上一版 `out/docx_audit.csv` **逐行**比对；
   **变坏迁移必须为 0**（哪些算变坏见 [`docs/RULES.md`](docs/RULES.md) §三）。
2. **反例测试** —— 新规则必须**同时**给出「不该命中的反例」，写进 `tests/test_*.py`；
   规则取舍先跑 `ablation_corpus.py` 消融，别凭直觉（这是本项目最重要的纪律）。
3. **代表稿** —— `convert.py` 跑三篇代表稿：`03 Jie_Zhou`（LaTeX 通道）、
   `10 Lei_Li`（Word 通道）、`Ning_Jiang`（脚注体例 + 英文稿），人眼核版面与页数。
4. **`corpus.py` 回归** —— `$PY corpus.py`（默认 `--jobs auto` 并行；`--jobs 1` = 旧串行）；
   判据看**逐篇明细**而不是中位数。R5 的「`docxxml` 用 `id()` 去重、`05 Chuan_Hu` ±0.03pp 抖动」
   已在**第 125 条**修掉（去重改用元素身份）：现在同输入连跑两次 `corpus.csv` 应**逐字节一致**，
   不一致即回归。
5. **重新打包 + 包内 `cmp`** —— Windows：`Engine/tools/build_win_sidecar.ps1` 生成引擎 sidecar，再
   `py -3.14 -m flet.cli pack sources-flet/app/main.py …`；打包后逐个 `cmp` 包内引擎文件与仓库同名文件
   （「包内引擎过期」是本项目踩过的坑；macOS 由 CI 打包）。旧 `build.sh` / `一键构建.command` 已删，
   历史版本可 `git archive v1.5.0` 取回；⚠️ 打包共用 `dist/` 与 sidecar 中间产物，并行会话必须**串行**。
6. **文档一致性** —— `$PY tests/test_docs_consistency.py`（内含 `tools/gen_docs.py --check`，
   AUTO 块不许过期；引用路径必须存在；每处 `第 N 条` 必须可查；案例条目零丢失）。
7. **一键自查** —— `$PY tools/selfcheck.py`（quick）/`--full`：把 1/2/5/6 的离线部分 +
   代码健康（超长函数/死代码候选/TODO）+ 案例引用/案例库体检（`tools/case_audit.py`，
   需笔记仓）收进一条命令；输出 PASS/FAIL/WARN。

---

## 文档维护规则

1. **新发现写进 [`docs/cases/`](docs/cases/01-30.md)，不要往 README 里追加** ——
   第 1–30 条在 `01-30.md`、第 31–61 条在 `31-61.md`（这两个**初始文件一字不动**），
   **第 62 条及以后一律追加到 [`docs/cases/62+.md`](docs/cases/62+.md)**；
   每条 = 根因 + 实测 + 验收；条目号**只增不改**（`第 N 条` 是全局引用锚点，散落在
   README / AGENTS.md / HANDOFF.md / SESSION_HANDOFF.md 里，重编号会让所有引用失效）。
2. **数字一律由 [`tools/gen_docs.py`](tools/gen_docs.py) 注入**（本文件的 AUTO 块），**不要手抄** ——
   手抄的数字必然过期，而 `--check` 会当场抓住。
3. **新增/移动文件**后，回来更新上面的**文档地图**与 `AGENTS.md` 的必读顺序；
   `tests/test_docs_consistency.py` 会检查文档里出现的路径**真实存在**
   （**历史叙述豁免**：所在行 ±2 行含 `已删`/`删除`/`退役`/`历史`/`曾`/`当时` 等词，或含
   `*`/`…`/`{}` 的 glob 与省略写法；规则同时写在测试注释与 `AGENTS.md` 里）。
4. **口径/判据**变 → 改 [`docs/RULES.md`](docs/RULES.md) 并指向权威实现文件；
   **用法/依赖/GUI/限制**变 → 改 [`docs/GUIDE.md`](docs/GUIDE.md)；两处都不要复制代码里的规则全文。
5. **本文件保持 ≈200 行**：它是入口不是仓库。写长了就该把内容移进 `docs/` 并留一行指针。
