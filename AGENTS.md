# AGENTS.md —— 工具箱开发者上手（公开仓/开发主场）

## 当前状态快照（CURRENT STATE · 2026-12-17）

> **新会话先读这里**：本块是冷启动入口，告诉你"现在在哪、下一步做什么、按序读哪几份"。下方是长期规则；状态细节只在下面列出的活文档里，本块**只做导航、不重复状态**。笔记仓 §1「维护模式：只接用户点名，无点名不开工」依然有效——本块给上下文，不替代用户派活。

- **仓库状态**：公开仓 `main == origin/main`（v1.8.0 发版提交 `01b9a15`，其后仅治理文档快照提交；工作树仅一个未跟踪的本地运行脚手架脚本，既存冻结、非仓库文件）；**功能/代码 HEAD = `3d08ba3`**（HEAD 口径：纯治理文档/发版提交不计入）。**v1.8.0 已发版收口（2026-12-17，用户 m01842/m01852 授权；选 A：先重建 L15 夹具、跑通严格计数再发）**——版本锚 `1.8.0`：`a21f77a`（`Engine/slcn/__init__.py:10`、`docs/reference/changelog.md` 新节 `## 1.8.0（2026-12-17）`、`.github/workflows/release.yml` Release 正文 5 条）→ `9393e0a`（恢复 Release 正文「已知限制 / 打包与 CI」守卫原文）→ `01b9a15`（README AUTO 刷新：**238 套件 / 9641 断言 / FAIL 0 行 ✅**）。L15 两夹具由 Lead 按本机 dsh 会话日志逐字节重建（`/tmp/slcn-l15-retry-independent` template sha `3ed4399b…`、`/tmp/slcn-2b-manual/fixture/main.tex` sha `fe5d2a28…`），`test_compilefix_l15_environment_migration.py` **15 passed / 1 subtest**；`gen_docs.py --check --strict-tests` 在 `01b9a15` 树 **PASS（实跑 239 套件，AUTO 238 异常 0，逐字一致，EXIT=0）**。build-flet run `50154891113` 双平台 success（`flet-macos-1.8.0` 161,731,979 B / `flet-windows-1.8.0` 92,476,870 B）；tag `v1.8.0` → `01b9a15`（lightweight）；Release run `50165274174` **attempt 1 全绿**（5 job）；Release `v1.8.0` 已发布 5 资产、版本不变量 tag==`__version__`==zip 名==latest.json 全核对；CI `50163371596` 三 job 全绿。判据 `drafts/v180-release-closeout-20261217.md`。**上一批 B-403 已收口（done，功能 HEAD `3d08ba3`）**；B-402 专项 done `875a182`。2026-12-17 后续（发版后收口，用户 m02905 点名 1+3+4、Windows 全不做）：v1.8.0 发版包 macOS 真机自动更新 1.7.6→1.8.0 端到端 PASS（隔离 P2_SETTINGS、真网络：下载 246,951,553 B → 校验 → 解包 → 自动退出重启 → 引擎/窗口 1.8.0、再查 same 无横幅；替换后 bundle 与全新解压逐文件 diff 无差异）；B-378/B-379/B-380 复验已修（3 套件 46 passed）关闭；notes_check FAIL 4→0、WARN 3→0。判据 `drafts/v180-postrelease-macos-smoke-20261217.md`。
- **一句话现状**：**v1.8.0 已发版（2026-12-17；tag `v1.8.0` → `01b9a15`，Release run `50165274174` attempt 1 全绿）**——含 B-402 GUI/UX 专项、B-403 文案精简（含返修）、B-401/B-400 设置页修复；发版前严格计数 PASS（L15 夹具重建后 238 套件 / 9641 断言 / FAIL 0 行 / 异常 0）；5 资产：macOS zip 246,951,553 B sha256 `badc6dff…030329` / Windows zip 100,336,726 B sha256 `31a9dbaa…22f7b57` / 2 FIRST-OPEN.txt / latest.json（version 1.8.0，sha/size 一致）。**口径**：不写成跨平台/打包版全量，不写成真实 AI 请求、真实稿件发送或真实引用库修改；未验证边界保留（原生键鼠焦点/VoiceOver PARTIAL、Windows 真机/安装包/打包/自动更新 NOT_RUN（用户明确暂不做 Windows 测试）、多模板选源分歧；macOS 真机自动更新 1.7.6→1.8.0 已验 PASS）。上一批 B-403 收口：Flet 2857 passed / 5 skipped / 64 subtests、macOS 源码 GUI 有限验收；判据 `drafts/b403-report.md` §11、案例第 265 条。2026-12-17 后续收口：B-378/B-379/B-380 复验已修（46 passed）关闭；notes_check FAIL 0 / WARN 0；判据 `drafts/v180-postrelease-macos-smoke-20261217.md`。
- **下一步**：**无进行中批次——v1.8.0 已发版收口，按笔记仓 §1「维护模式：只接用户点名」等用户派活。** 未验证边界保留（等点名）：①macOS 实机补验原生键鼠焦点回归与 VoiceOver；②Windows 真机关互桌面验收、安装包/打包冒烟；③同目录多模板且源稿有 my 宏时预览与正式自动选源可能分歧的 UI 提示；④自动更新：macOS 1.7.6→1.8.0 真机 e2e 已验 PASS；Windows 未验（用户明确暂不做）。**不得自动续跑队列。** 最近完成：发版后 macOS 冒烟 + 自动更新 e2e、B-378–B-380 关闭、notes_check 清零（2026-12-17，判据 `drafts/v180-postrelease-macos-smoke-20261217.md`）；v1.8.0 发版（tag `v1.8.0` → `01b9a15`，Release `50165274174`，build-flet `50154891113`）；B-403 返修 `3d08ba3`（首轮 `2a751b0`）；B-402 收口（`875a182`）；B-401（`22b21dc`）；v1.7.6（`e7275e9`）；B-400（`87e7748`）；B-399（`bce876c`/`e65fa7c`）。判据 `drafts/v180-release-closeout-20261217.md`、`drafts/b403-report.md`、`drafts/b402-report.md`、`drafts/b401-report.md`。
- **独立验收 A01–A11 判定 ALL PASS（11 PASS / 0 FAIL / 0 BLOCKED）**：A01–A07、A10 早在离线/PTC 复验 PASS；A08 首轮 PTC 真机 FAIL（推送页误挂排序卡）经 `863aaef` 修复后于修复后树 `443d9c5` 复验转 **PASS**；**A09/A11 由用户 Windows 真机实测转 PASS**（新验证包源 `4365b3a`，含 `70abce9` 启动读 argv 深链、`4365b3a` 打包入品牌资产两修复）；唯一未覆盖边界「打开诊断目录 WinError 5」属 A11 之外额外边界，不影响 A01–A11 判定。详见笔记仓 `drafts/windows-release-return-20261129.md` 与收口报告 §7/§7之二；`v1.7.3` 已打点推送（= 当时 main `706e709`）。

**按序必读（接管顺序）**：
1. 笔记仓 `BRIEF.md`（规则正文）、`HOT-STATE.md`、`BACKLOG.md`、`drafts/NEXT-SESSION.md`（活状态源，按任务裁剪读）。
2. **最近收口：v1.8.0 发版后 macOS 冒烟 + 自动更新 e2e（2026-12-17 done）**：笔记仓 `drafts/v180-postrelease-macos-smoke-20261217.md`（macOS 1.7.6→1.8.0 自动更新 e2e PASS / B-378–B-380 关闭 / notes_check 清零）；再上一批 v1.8.0 发版（2026-12-17 done，tag `v1.8.0` → `01b9a15`）：笔记仓 `drafts/v180-release-closeout-20261217.md`（授权/夹具重建/版本锚/严格计数/build-flet/tag/Release/资产不变量）；上一批 B-403 用户可见文案精简（含 2026-12-17 返修，done，功能 HEAD `3d08ba3`）**：笔记仓 `drafts/b403-report.md`（收口判据）→ `drafts/b403-card.md`（执行卡：写域/分包/门禁表/红线）。再上一批 **B-402《编辑部工具箱 GUI 与用户体验系统性重做》专项（2026-12-16 done，功能 HEAD `875a182`）**：笔记仓 `drafts/b402-report.md`（收口判据：授权、提交、spec 逐条、独立验收、门禁单表、红项归因、CI、未覆盖边界、教训）→ `drafts/specs/b402-naming-repair.md`（返修增量最新口径）→ `drafts/b402-delivery-report.md`（实施交付）→ `drafts/specs/b402-gui-ux-redesign-charter-20261216.md`（立项记录：授权/职责/三项决定/五阶段/写域/验收）→ `drafts/specs/b402-implementation.md`（行为对照）、`drafts/b402-card.md`（执行卡）、`drafts/b402-audit-20261216/`（立项前审计底稿，BASELINE.md 是设计参考非冻结规格）。
3. 上一批（2026-12-16 B-401 设置页三处跟随修复，HEAD `22b21dc`）：笔记仓 `drafts/b401-report.md` → `drafts/specs/b401-settings-three-followups.md` → 再上一批 B-400：`drafts/b400-report.md` → `drafts/specs/b400-settings-save-button.md` → 再上一批 B-399：`drafts/v176-release-closeout-20261215.md` → `drafts/b399-report.md` → `drafts/v175-release-closeout-20261214.md` → `drafts/b383-report-20261208.md`（B-383 原批报告；与 2026-11-23 B-383「启动性能基线」同号不同事）。
4. 整期装配 UI 重设计：笔记仓 `drafts/issue-assembly-ui-redesign-20261128-report.md` → `drafts/specs/issue-assembly-ui-design-20261128.md` 及其链接的执行卡、独立验收卡；Windows 发版真机验收见 `drafts/windows-release-return-20261129.md`。

> 早前批次（2A/2B、A+C CLI 接线、L1.5 自愈环、R1/R2/R3、目录排序页码）的交接/状态/设计/验收文档已于 2026-11-30 清理；其判据已沉淀进笔记仓 `cases/62+.md`、`HOT-STATE.md` 与本仓 `Engine/docs/`、`docs/reference/changelog.md`、代码测试，不再单列必读。

**刷新协议（硬）**：每个会话收口时，lead 必须更新本块（快照日期 / HEAD / 一句话现状 / 下一步 / 必读清单）；**未更新视为本轮未收口**。状态只写判据与数字，不写真作者名 / 题名 / 稿件内容。
**HEAD 口径（避免自指）**：本块的 HEAD 指**最近一次功能/代码提交**；纯治理文档提交（如 AGENTS.md 自身）不计入——否则每次刷新快照都会让快照里的 HEAD 立即过期、陷入无限自指。这类文档提交后快照 HEAD 保持不变，属正常。

---

> 2026-10-16 起，**软件开发主场在这个仓**（`EditToolBoxStudiesInLogic`）。
> 作者来稿与人工成品在私有仓 `Studies_in_Logic_Database`（下称**稿件仓**），
> 案例法/交接说明/冻结基线在私有仓 `EditToolBox-notes`（下称**笔记仓**）。
> 三个仓的账目各自干净：这里只放**代码与可公开的文档**。

## 这是什么

《逻辑学研究》编辑部的稿件处理工具箱：把作者来稿（LaTeX / Word）转成符合本刊规范的
**可编译初排稿**，并处理编译、目录、合刊、清理、一校核查等环节。

**一个引擎，一个外壳**：所有文档逻辑都在 `Engine/`（Python，**唯一一份**）；
`sources-flet/`（Flet）只做「取值 → 拼参数 → 显示日志」。
外壳里**不许**再写文档逻辑 —— 这是"界面与 CLI 结果一致"的唯一保证。
历史：旧 Tk（`sources-win/`）与 SwiftUI（`sources-mac/`）壳已于 2026-11-01（批 108）删除，
v1.0.0–v1.5.0 历史版本仍可按 MIT 取回（`git archive v1.5.0 sources-win sources-mac`）。

## 目录地图

```text
Engine/                 引擎（Python，唯一一份逻辑）
  ├── convert.py          初排转换          ├── proofcheck.py   一校核查（26 条规则）
  ├── checkbib.py         文献回读校验/并回  ├── infocheck.py    检查tex信息
  ├── mergepdf.py         合并一期 PDF      ├── toc.py          生成目录
  ├── compileall.py       编译全部          ├── cleantemp.py    删除临时文件
  ├── slcn/               模块（解析/判据/AI 任务书/PDF/路径锚点…）
  ├── docs/               GUIDE（用法）/ RULES（判据）/ ENGINE_API（对外壳的契约）
  │                       / PROOF_RULES（手册规范→规则，含未实现清单）
  ├── tests/              套件（每个文件独立可跑）
  └── out/                产物（gitignore）
sources-flet/           Flet 图形外壳（唯一壳；app/ + tests/ + packaging/）
tools/                  开发工具：门禁证据夹具、案例索引生成器、模板生成器…
编辑笔记/模板文件/        本刊排版模板（引擎运行时必需，随包发布）
```

## 怎么跑

```bash
# 引擎（依赖装到本地 vendor/；.app 与 Windows exe 已自带，跑 CLI 才需要）
cd Engine && python3 -m pip install --target vendor -r requirements.txt
export PYTHONPATH="$PWD/vendor"

python3 tools/gen_docs.py            # 刷新 README 的 AUTO 块；测试计数可复用有效缓存
python3 tests/test_docs_consistency.py   # 默认低成本：检查文档新鲜度等，不校验 AUTO 测试计数行
bash tools/run_engine_tests.sh full  # 全部 Engine 套件；由 runner 汇总真实退出码

# 一键自查：quick（默认）跑 quick 引擎套件和低成本文档检查；full 跑全套件及严格文档检查
python3 tools/selfcheck.py           # quick；发版前用 --full
python3 tools/selfcheck.py --full    # 全套引擎测试 + 严格文档/测试计数校验
# 只查案例库（编号/索引/状态/相似度/历史路径；在公开仓根跑）
python3 ../tools/case_audit.py --check

# Flet 壳测试（pytest；跨平台）
python3 -m pytest sources-flet/tests -q --durations=20  # 需 0 failed；报告实际 pass/skip 数，最慢 20 项仅供观察
# 默认串行、保持全量覆盖；Windows 的 gui_auto 需交互桌面，另跑并复核

# Windows 打包（flet pack；引擎 sidecar 由 Engine/tools/build_win_sidecar.ps1 生成）
py -3.14 -m flet.cli pack sources-flet/app/main.py --name 编辑部工具箱 --yes
```

**GUI 自动检查的三个环境钩子**（仅交互桌面复核用，日常不用）：

- `P2_BIB_VIEW=<view>`：启动即进「引用库」的指定视图（10 视图：`overview/query/normalize/import/review/edit/dupes/fieldfix/health/settings`）；
- `P2_SINGLE_FLOW=<convert|proofcheck>`：启动即进「单篇稿件」的指定步骤；
- `P2_AUTORUN_LEGACY=1`：保留为旧证据脚本的兼容输入；`P2_AUTORUN=checkbib` 无论是否设置该键，都进入「引用库 → AI 辅助处理 Bib」（内部路由仍为 `normalize`）。

**重活验收需要稿件库**（全库普查 / 全库回归 / 代表稿）。引擎用 `Engine/slcn/paths.py`
统一解析：环境变量 `SLCN_MANUSCRIPTS` → 向上找 → **同级目录**
（默认布局：两个仓并排，无需任何配置）。找不到时那些工具会打印一行说明并**正常跳过** ——
CI 上就是这样，所以 CI 不该因为它们红。

## 红线（硬约束）

> 这些约束的**单点清单**（含产物契约、判据权威位置、三仓与环境变量）见 `Engine/docs/INVARIANTS.md` —— 本节只列最容易踩的几条，冲突时以那份清单与代码/测试为准。

1. **作者来稿只读**：`20xx年第N期(…)` 里的任何文件都不许改/删/移。要试新规则就写到 `out/` 或 `/tmp/`。
2. **冻结基线**：全库普查的结果钉在**笔记仓** `baselines/docx_audit.csv`（sha256 记在引擎 README 的 AUTO 块）。
   改解析器时不要覆盖它 —— 用 `python3 docx_audit.py --out-dir /tmp/audit_<标记>` 隔离，再与基线**逐行 diff**，
   **变坏迁移必须为 0**。
3. **提交与推送的口径（2026-10-17 用户拍板）**：
   - **本仓（工具箱，公开）与笔记仓 `EditToolBox-notes`**：会话**可以**自行 `commit` / `push`，
     但必须**攒批次**（一轮工作一条提交）、**不要频繁推送**；发版推 `v*` tag 前先把 CI 跑绿。
   - **稿件仓 `Studies_in_Logic_Database`**：**任何改动都要先征得用户同意**才提交 / 推送；
     平时一律只读（见红线 1）。
   - 这条口径的单点清单在 `Engine/docs/INVARIANTS.md` 一.5；发版细节见 `RELEASING.md` 抬头。
4. **不要在公开仓里放**：作者姓名/稿件片段（案例法在笔记仓）、API 密钥、内部手册。

## 执行与反馈原则（Windows / macOS，所有接手者适用）

同一业务链的引擎、界面与必要文档问题合批修复；批量以能集中核对、明确归因为限，不混入无关新需求。默认顺序：

1. 每项只记录复现、预期、验证结果；修改时立即做相关小测试、语法/import 和数据保护检查。
2. 尽早交付可操作候选供用户与执行者集中试用，按问题清单返修；需要人工判断的反馈放在耗时全量门禁之前。无需界面/人工判断的文档、只读或小任务按影响裁剪，不强制走交互流程。
3. 真实稿件验证业务交付，合成反例验证边界；按改动选择代表样本，不每轮重跑全部。真实材料仅在当前宿主已授权范围只读使用；无权限时记覆盖缺口，不探测、不借副本或其他执行者代读绕过。
4. 每轮标清源码/补丁、程序路径与构建身份，以及已修、待验、未修项；旧包与源码通过不能互相替代。必要的试用构建可提前做，避免每个小修改都打包。
5. 原清单与新发现的严重问题解决后冻结候选，再集中独验、跑适用的必要门禁和最终包冒烟；冻结后新增无关小问题进下一批。全量重活不作为每个小节点反馈的前置条件。
6. 小测试、人工试用与最终门禁分别记证据。同一有效候选的证据复用；新改动、失败、环境/输入变化使证据失效时按影响补验，强制次数/强度及发布前门禁不减。

## 验收清单（改完必须给证据）

1. **隔离普查**：与笔记仓的冻结基线逐行 diff，**变坏迁移 = 0**。
2. **反例测试**：新规则必须配"本来不该命中"的反例；规则取舍先跑 `ablation_corpus.py` 消融
   （本项目最重要的纪律：直觉和单篇数据都会骗人）。
3. **代表稿**：Word 通道与 LaTeX 通道各至少一篇，人眼核版面与页数。
4. **全库回归**：`python3 corpus.py`（默认 `--jobs auto` 并行，约 2 分钟；`--jobs 1` = 旧串行），
   看逐篇明细而不是中位数；R5 的非确定性（`docxxml` 用 `id()` 去重 `<w:drawing>`/`<m:oMath>`）
   **已在第 125 条修掉**：现在同输入连跑两次 `corpus.csv` 应**逐字节一致**，不一致即回归。
   历史基线数字的 ±0.03pp 抖动（`05 Chuan_Hu`）见 `EditToolBox-notes/cases/62+.md` 第 122/125 条。
5. **打包冒烟**：`flet pack` 产物（Windows exe）跑一次，逐项核对包内引擎与仓库同名文件（"包内引擎过期"踩过）。
6. **文档一致性**：`python3 tests/test_docs_consistency.py` 默认低成本（内部使用
   `--no-test-runs`），检查文档新鲜度、路径等，但**不校验 AUTO 的测试计数行**。严格校验用
   `python3 tools/gen_docs.py --check --strict-tests`（或 `python3 tests/test_docs_consistency.py --strict-tests`）；
   `selfcheck.py --full` 已包含全套引擎测试和严格文档/计数校验；严格档只接受本次调用生成、与本轮
   输入指纹匹配且覆盖完整的 full-run manifest，不以历史计数缓存替代本轮证据。没有有效 manifest 时，
   严格校验会自行运行套件；严格模式缺少必要前提会报 `BLOCKED`，不算通过。
7. **Flet 壳改动**：`python3 -m pytest sources-flet/tests -q --durations=20`（0 failed；报告实际 pass/skip 数；最慢 20 项仅供观察，不改变覆盖；默认串行、不并行、不减覆盖；`sources-flet/tests/gui_auto` 需 Windows 交互桌面，另跑并复核）。

> 只改文档的轮次：第 1–5 项可以不做，但必须说清"包内 README/版本已与仓库不同，下次 `flet pack` 会同步"。
> **一键自查**：`cd Engine && python3 tools/selfcheck.py`（quick：quick 引擎套件 + 低成本文档检查）/
> `python3 tools/selfcheck.py --full`（全套引擎测试 + 严格文档/测试计数校验）——覆盖本清单的离线部分。

## 文档维护

1. **新发现写进案例法**（在**笔记仓** `cases/62+.md` 追加：根因 + 实测 + 验收），
   条目号**只增不改**（是全局引用锚点）；写完在**本仓**跑 `python3 tools/gen_case_index.py` 刷新索引。
2. **数字一律由 `tools/gen_docs.py` 注入** README 的 AUTO 块，**不要手抄**。
3. **文档里的路径引用必须真实存在**（相对本仓根 / `Engine/` 解析）—— 由看门狗执行；
   同一行含 `已删/已移除/历史/曾` 的属历史叙述，不存在是正确的。
4. **口径/判据**变 → `Engine/docs/RULES.md`；**用法/依赖/界面/限制**变 → `GUIDE.md`；
   **给外壳的接口**变 → `ENGINE_API.md`；**手册规范**变 → `PROOF_RULES.md`。别在文档里抄代码全文。
5. **用户文档只写当前版本**：`使用说明.md` 与官网 `docs/` 用户页只描述**最新版本怎么用**——
   不写批次号、条号、开发史与维护者内容；历史与维护者资料放 `Engine/docs/HISTORY.md`，
   变更历史放 `docs/reference/changelog.md`。
6. **文档定位与写作标准**：笔记仓 `EditToolBox-notes/DOCS-STANDARD.md`（五类定位、去日志化、
   示例命令实测、过期内容归档到 `docs/archive/`）——改用户文档前先对照，别把日志流水写进说明。

## 维护者接入（命令级，公开仓）

公开仓只放**可复制的命令与指针**；案例、成本、人员与内部流程留在**笔记仓**。新维护者从零接入按下列顺序：

1. **本机接入**（Windows / macOS 双平台单命令源）：`docs-internal/maintain/quickstart.md`（私有治理仓）§1；
2. **自检与门禁**：同页 §2 —— `Engine/tools/selfcheck.py`（quick；发版前 `--full`，其中文档新鲜度检查与严格测试计数校验的区别见本清单第 6 条）；
3. **构建/发版**：`RELEASING.md`；Windows 用 `Engine/tools/build_win_sidecar.ps1` + `flet pack`，macOS 由 CI 打包；
4. **文档站维护**：同页 §4 —— Node ≥ 18；改/加页面必须同步 `docs/.vitepress/config.mts` 的 nav/sidebar；
   下载资产放 `docs/public/templates/`；
5. **故障速查**：`docs-internal/maintain/troubleshooting.md`（私有治理仓）。

第一次接入只读 1→2→5 即可；涉及改代码/发版时再走 3→4，并遵守本清单与「红线」。
