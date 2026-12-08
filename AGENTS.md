# AGENTS.md —— 工具箱开发者上手（公开仓/开发主场）

## 当前状态快照（CURRENT STATE · 2026-12-08 15:10）

> **新会话先读这里**：本块是冷启动入口，告诉你"现在在哪、下一步做什么、按序读哪几份"。下方是长期规则；状态细节只在下面列出的活文档里，本块**只做导航、不重复状态**。笔记仓 §1「维护模式：只接用户点名，无点名不开工」依然有效——本块给上下文，不替代用户派活。

- **仓库状态**：公开仓 `main == origin/main`（工作树干净）；HEAD / 最近一次**功能/代码提交** `2fca60b`（2026-12-08 B-383 书评稿所评书籍元数据迁移缺陷修复——`Engine/slcn/build.py` 宏迁移阶段把 `reviewbooktitle`/`reviewbooktitleEN` 纳入白名单、显式 `null` 走 `replace_macro_value`、收紧前言回退条件；新增 `Engine/tests/test_bookreview_metadata_20261208.py` 5 用例正例+反例；独立验收 PASS_WITH_CONCERNS、Lead 审 diff 接受；门禁两处红为已知环境伪影（`test_compilefix_l15_environment_migration` 夹具 `/tmp/slcn-l15-retry-independent` 被清；`test_pkg_p02_promote_sigterm` full runner 偶发、单跑 4 次 58 断言全绿）与本补丁无代码关联；CI run `48159908356` 三 job 全绿。**与 2026-11-23 B-383「启动性能基线」同号不同事，历史 done 不改写**；判据见笔记仓 `drafts/b383-report-20261208.md`）；此前 `8958d82`（PTC 真机 U01 发现版本更新横幅在「有新版本」时首页正文整块渲染崩溃——`sources-flet/app/ui/pages.py:_update_banner_row()` 把 `C.ic()` 返回的 `ft.Icons` 裸值（本质 int）直接塞进 `ft.Row.controls`，Flet 序列化给 Flutter 报 `type 'int' is not a subtype of type 'Control'`；包成 `ft.Icon(...)` 并加回归测试锁控件类型（全库唯一漏包点）；全量 Flet 2593 passed / 5 skipped / 64 subtests = 基线 2592 + 新增 1，CI `47328566975` 三 job 全绿；2026-12-04 PTC 复验 U01/U02 全 PASS——首页完整渲染+横幅出现、`page_error` 由 12 降为 0、点「查看更新」按 `os.name` 跳 `example.com/MAC.zip`（macOS 实测）、同版不弹横幅未被破坏，修复满足发布判据；晚于 v1.7.3 tag 未进发布包）；此前 `26ec8a6`（新增「提示版本更新 + 跳平台下载页」功能 A 方案：启动后台只读 GitHub public `latest.json`、短超时失败静默、语义版本比较、按 `os.name` 自动选 macos/windows 包、缺字段回退 Release 页；首页横幅「发现新版本 · 查看更新」→ `UrlLauncher().launch_url` 现建现用打开系统浏览器；开关 `options.update_check` 默认开、设置/帮助页版本区可查状态；新增纯函数层 `services/update_check.py` + 76 用例 `test_update_check.py`（含一处跨平台回归）；此后 `543e489` 修该功能的测试平台假设 bug（两处 banner fixture 只给 macos 字段、Windows 上 `os.name=="nt"` 取不到 windows 而回退 Release 页致断言失败；补 windows 字段 + 加 monkeypatch 的 Windows 分支回归测试，生产代码零改）——首版 CI `47313000956` 因该测试 bug 红、`543e489` 后 CI `47318030990` 三 job 全绿；全量 Flet 2592 passed / 5 skipped / 64 subtests；晚于 v1.7.3 tag 未进发布包）；此前 `df922e9`（英文**裸编号引用+方括号外页码** `see [16], p. x` / `pp. xii-xv` 的页码原留在 \parencite 命令外——`wordcite.py:_EN_LOCATOR_RE` 的 pp? 分支页码原子只收数字，放宽为数字|罗马与 `wordcitebody.py:_PAGE_ATOM` 同源、区间两侧同形；`_en_locator_cmd`/数字/Sec/chap 零改；新增 `test_en_locator_roman_20261203.py` 46 断言 RED→GREEN，README AUTO 计数同前暂缓、保留干净基线，CI `47073357496`）；此前 `bb797ca`（英文稿正文内参考文献的罗马数字页码引用 `([16, p. x])` / `pp. xii-xv` 原被当纯文本，抽 `_PAGE_ATOM` 让英文定位段与中文第…页分支同源、规范化成 `\parencite[p.~x]`；`_NUM_GROUP` 纯编号零改动，`[18,19]` 仍走多引用；新增 `test_cite_roman_locator_20261203.py` 46 断言 RED→GREEN。README AUTO 计数因 `/private/tmp` 环境伪影暂缓刷新，保留干净基线；CI `47064682929`）；此前 `8d9a298`（Windows 发版四项修复后两笔：哑更新迁移为可感知状态反馈 `C.StatusView`、引擎 Windows 只读句柄 ctime 漂移不再误判输入文件被替换 `997d5cd`、启动读 argv 深链路由 `70abce9`、打包入品牌资产恢复运行期 ℵ 图标 `4365b3a`；此前 `d0db4d6` = 隐藏刷新页禁用的页头「刷新页码」按钮、`863aaef` = A08 修复：推送页排序卡残留归位到「排序与改名」视图 + 该页签置顶为第一页签、`dc2275d` = 整期装配 UI 重设计含 B-398、`f6092ada` = R1 编号目录精确同名 TeX 匹配剥离数字排序前缀、`6768e9d` = B-396/R3 两页接线系列、`6c4e486` = B-397 方案 A 清理 publish.py、`92f5d0d` = B-396/R3 主体接线+模块移植、`71aa691` = Windows 规范化路径首修；纯治理/文档提交按 HEAD 口径不计入功能 HEAD，本行不随其变动）；其间治理/文档/判据同步提交：`72f03a0`（快照）、`59847b6`（README AUTO 块 234 套件 / 9560 断言 / FAIL 0）、`5f8947a`（assembly 页跨根死链修复）、`8aea3c0`、`7b689c4`（快照，独立验收 PARTIAL）、`b3d732a`（NAV_TREE 判据同步至排序与改名置顶顺序，CI 转绿）、`443d9c5`、`5c71824`（快照）、`d197e3f`/`0e0aa4a`（治理快照与活状态口径，笔记仓）、`66b2ab1`（版本号锚定 v1.7.3 + changelog 收口）、`a0c01fa`（补全 1.7.3 changelog 的 ✨/💎/🐞 分类过文档门禁）、`ed28dc8`（三处用户文档口径同步至排序与改名置顶）、`fd003b1`（web 主页换用 GUI 同源 ℵ logo 并对齐浅/深品牌色）。**版本号已在 `Engine/slcn/__init__.py:10` 锚定 `1.7.4`**（tag `v1.7.4` 已由用户授权并于 2026-12-04 打点推送，指向 `79250ec`；此后 main 又推进到 `2fca60b`）。最新 tag `v1.7.4`（指向 `79250ec`，含版本更新提示 `26ec8a6`/`543e489`/`8958d82`、两处英文罗马页码修复 `bb797ca`/`df922e9`、哑更新 StatusView `8d9a298` 与 Windows 四项修复等全部功能）；`v1.7.3`（指向 `706e709`）为上一已发布版。tag 之后的纯治理/文档提交不移动功能 HEAD（`a52153a` 版本锚定、`79250ec` Release 模板均属发版治理）。
- **一句话现状**：**整期装配 UI 重设计（含 B-398）已实施并推送**——整期页由「一页四卡」改为六页签（**排序与改名 / 生成目录** / 刷新页码 / 合并 / 清理临时文件 / 生成推送文案；排序与改名为第一步）+ `⌘/Ctrl+1–6`，「刷新页码」成为唯一的正文编译动作（生成目录页取消「仅生成 tex」时另编译目录 PDF），旧路由 `issue:compileall`/`issue:produce` 归一 `issue:refresh`；另修两处继承缺陷（步骤日志正则 `/06` 硬编码致 7 步后日志过滤失效、`⌘/Ctrl+1–6` 热键被全局 `on_keyboard_event` 覆盖永不生效），以及 A08 缺陷：`assembly.py:build_params` 把误挂在「生成推送文案」页的排序面板归位到「排序与改名」视图（`863aaef`）。更早：2A/2B、L1.5 自愈环、A+C 泛化闭环、deferred 命名空间修复、GUI 一批 bug 修复均已收口并 push；**A+C 多轮暂存自愈环已接进 `convert.py` CLI 并 push（默认开启，`--no-compile-multiround` 关闭；五门槛仍为发布闸门，≤3 轮；已修 H1 潜伏 bug 与 capture 污染回归）**，判据见笔记仓 `cases/62+.md` 与 `HOT-STATE.md`。**B-397 方案 A 已彻底清除 publish.py 出刊向导入口并 push；B-396/R3 两页目录开关已接进刷新页码入口并 push**——R3 模块（issuepaging_toc/issuepaging F2 动态宏等）移植到新 main，`singlePageToc=true` 默认单页、`false` 允许 ≤2 页、3+ 拒绝回滚；91 期 9 篇隔离副本实测默认 rc=1/2 页失败+000 回滚、false 中英各 2 页 rc=0；CI 终跑 `46111779471` 三 job 全绿。**R1 真机 GUI 发现编号目录（如 `01 San_Zhang`）精确同名 TeX 全判缺失的产品 bug 已修并 push**：`f6092ad` 在 `Engine/slcn/orderdraft.py:_scan` 剥「数字+空白」前缀后匹配裸名（旧式带前缀 tex 兜底、非数字前缀不剥离），91 期 9 篇隔离副本 dry-run 全 ok、DOCX 9 行生成成功；CI `46116580833` 三 job 全绿。
- **下一步（待用户确认）**：**B-383（2026-12-08 书评元数据迁移缺陷修复）已提交推送、CI `48159908356` 三 job 全绿收口，未发版未打 tag**（v1.7.4 tag 仍指 `79250ec`；HEAD `2fca60b` 晚于 tag，未进发布包）——判据 `drafts/b383-report-20261208.md`。此前：**v1.7.4 已发版（2026-12-04，用户授权）**——tag `v1.7.4` 指向 `79250ec`（发版时点 main，此后 main 推进至 `2fca60b`），含本批全部功能（版本更新提示 `26ec8a6`/`543e489`/`8958d82`、英文罗马页码两修 `bb797ca`/`df922e9`、哑更新 StatusView `8d9a298` 与 Windows 四项修复等）；版本锚定 `1.7.4`（提交 `a52153a`）+ Release 模板同步（提交 `79250ec`），CI `47336453635`/`47336775448` 全绿，Release run `47337000647` 成功发布 5 资产（2 zip + 2 FIRST-OPEN.txt + `latest.json`，URL https://github.com/jeremymming-gif/EditToolBoxStudiesInLogic/releases/tag/v1.7.4）。README AUTO 计数因 `/tmp/slcn-l15-retry-independent` 夹具被清暂缓刷新、保留 235 套件干净基线（发版前 batch 产物比对型套件曾因未提交版本号改动假红，改回 1.7.3 单跑全绿，非产品问题）。此前：**PTC 真机验收发现版本更新横幅缺陷并已修（`8958d82`，2026-12-04，当前功能 HEAD）**：PTC 对版本更新功能做真机 U01–U06 验收，U01 FAIL——注入高版本时首页正文整块灰白、横幅「发现新版本 · 查看更新」出不来，12 次 `page_error: type 'int' is not a subtype of type 'Control'`；根因 `sources-flet/app/ui/pages.py:_update_banner_row()` 把 `C.ic()` 返回的 `ft.Icons` 裸值（本质 int）直接塞进 `ft.Row.controls`（全库唯一漏包点，其余都包了 `ft.Icon(...)`），A/B 隔离证明是产品缺陷非环境问题（`26ec8a6^` 与同版 fixture 均完整渲染，仅高版横幅可见触发）。同款非 free 子代理包 `ft.Icon(...)` + 加回归测试锁控件类型（`test_home_update_banner_uses_real_icon_control`），RED→GREEN、全量 Flet **2593 passed / 5 skipped / 64 subtests**（=基线 2592+新增 1），CI **`47328566975` 三 job 全绿**；**2026-12-04 PTC 复验 U01/U02 全 PASS**——注入 9.9.9 后首页完整渲染、横幅「发现新版本 9.9.9 · 查看更新」出现、`page_error` 由 12 降为 0、点「查看更新」落 `example.com/MAC.zip`（macOS 实测，`update_open` 事件 url 正确）、同版 1.7.3 不弹横幅未被破坏，修复满足发布判据（截图 `/tmp/up-reverify/rv01-home-banner.png`/`rv02-browser.png`/`rv03-same-home.png`）；晚于 `v1.7.3` tag 未进发布包。此前：**新增「提示版本更新」功能（`26ec8a6`，2026-12-04）**：软件启动后台只读 GitHub 一个 public `latest.json`（5s 超时、失败静默、不上传任何稿件/本机信息），语义版本比较有新版本就在首页横幅提示「发现新版本 · 查看更新」，`UrlLauncher().launch_url` 现建现用打开系统浏览器按 `os.name` 自动选 macos/windows 平台包（缺字段回退 Release 页）；开关 `options.update_check` 默认开、设置/帮助页版本区可查；纯函数层 `services/update_check.py` 与 76 用例 `test_update_check.py`（RED→GREEN、全量 Flet 2592 passed / 5 skipped / 64 subtests / 0 failed）；此后 `543e489` 修该功能的测试平台假设 bug（两处 banner fixture 只给 macos 字段、Windows 上取不到 windows 回退 Release 页致断言失败；补 windows 字段 + 加 monkeypatch 的 Windows 分支回归测试，生产代码零改）——首版 CI `47313000956` 因该测试 bug 红、`543e489` 后 CI `47318030990` 三 job 全绿。**Flet 1.0.5 实证 `Page` 无 `launch_url`/`register_service`，走 flet 自身 OAuth 分支同款现建现用写法**。此前：**又修一处引擎 bug（`df922e9`，2026-12-03）**：英文**裸编号引用后置于方括号外的页码** `see [16], p. x` / `pp. xii-xv` 原只把 `[16]` 转成 `\parencite{K16}`、页码 `p. x` 留在命令外当纯文本——`wordcite.py:_EN_LOCATOR_RE` 的 pp? 分支页码原子只收数字，放宽为数字|罗马（与 `wordcitebody.py:_PAGE_ATOM` 同源）、区间两侧同形；`_en_locator_cmd`/数字/Sec/chap 通道零改；新增 `test_en_locator_roman_20261203.py`（46 断言 RED→GREEN，两处全量红为已知 `/private/tmp` 伪影、干净 BASE A/B 同样红）。晚于 `v1.7.3` tag，未进发布包；CI `47073357496`。此前：**整期装配 UI 重设计（含 B-398）已实施并推送**——六页签（**排序与改名置顶**）+ `⌘/Ctrl+1–6`、旧路由归一 `issue:refresh`、删三只预演开关、排序稿任意可写路径、刷新 N 按编号目录减有效排除、合并只调 `mergepdf.py`；另修两处继承缺陷（步骤日志正则 `/06` 硬编码、`⌘/Ctrl+1–6` 热键被全局覆盖永不生效）。另按用户反馈隐藏刷新页禁用的页头「刷新页码」按钮、消除与内容区真入口「编译并刷新页码」的视觉冗余（`d0db4d6`，仅隐藏按钮对象、行为不变）。**又修一处引擎 bug（`bb797ca`，2026-12-03）**：英文稿正文内参考文献的罗马数字页码引用 `([16, p. x])` / `pp. xii-xv` 原被当纯文本——英文定位段页码原子只收 `\d{1,5}`，抽 `_PAGE_ATOM`（数字|罗马）与中文第…页分支同源，规范化成 `\parencite[p.~x]` / `[pp.~xii--xv]`；`_NUM_GROUP` 纯编号零改、`[18,19]` 仍走多引用；新增 `test_cite_roman_locator_20261203.py`（46 断言 RED→GREEN）。README AUTO 计数因 `/private/tmp` 环境伪影（`test_compilefix_l15_environment_migration` 夹具被清）暂缓刷新、保留 235 套件干净基线；CI **47064682929** 三 job 全绿。门禁：全量 Flet **2516 passed** / 5 skipped / 64 subtests（当前 main 实跑，含后续修复新增测试），引擎 235 套件红 0；发版前严格计数校验（`gen_docs.py --check --strict-tests`，实跑 236 套件、AUTO 235 套件异常 0）PASS，README AUTO 块刷新至 **235 套件 / 9560 断言 / FAIL 0**（`706e709`）；CI **46273019199** 三 job 全绿（706e709 触发；此前 `46240084933` = web 主页换 ℵ logo `fd003b1`、`46239541709` = 三处用户文档口径同步 `ed28dc8`、`46237568842` = d0db4d6、`46222692240` 含 `b3d732a` 同步 NAV_TREE 判据后、`863aaef` 因漏同步该判据曾红已修）。**版本号已锚定 `1.7.3`（`Engine/slcn/__init__.py:10`）；软件内帮助（`help_content.py`）、仓库 `使用说明.md`、web 主页（`docs/index.md`）及整期装配/搜索/quickstart 用户文档已同步到「排序与改名置顶」六页签口径并补功能说明（`ed28dc8`），changelog 1.7.3 已按 ✨/💎/🐞 分类收口（`a0c01fa`）；web 主页 logo/favicon/hero 图已换用与桌面 GUI 逐像素同源的 ℵ slate 双档 PNG，浅/深模式品牌色对齐 GUI `tokens.py`（LIGHT `#3D5A80` / DARK `#98C1D9`），`npm run docs:build` 通过（`fd003b1`）。
- **独立验收 A01–A11 判定 ALL PASS（11 PASS / 0 FAIL / 0 BLOCKED）**：A01–A07、A10 早在离线/PTC 复验 PASS；A08 首轮 PTC 真机 FAIL（推送页误挂排序卡）经 `863aaef` 修复后于修复后树 `443d9c5` 复验转 **PASS**；**A09/A11 由用户 Windows 真机实测转 PASS**（新验证包源 `4365b3a`，含 `70abce9` 启动读 argv 深链、`4365b3a` 打包入品牌资产两修复）——A09 六热键 `Ctrl+1..6` / 非 issue 页 `Ctrl+1..5` / 搜索即时过滤 / 重启隔离 / 三端 logo 一致 / 字面 argv `issue:produce` 只导航不写全 PASS；A11 刷新产 PDF、合并 12 页/6 outlines、`selection-summary.json`（schema=1/numbered_count=3/excluded=0/article_count=3）PASS，sidecar `--version`/`--help` rc=0。唯一未覆盖边界「打开诊断目录 WinError 5」属 A11 之外额外边界，不影响 A01–A11 判定。详见笔记仓 `drafts/windows-release-return-20261129.md` 与收口报告 §7/§7之二；`v1.7.3` 已打点推送（= 当前 main `706e709`）。

**按序必读（接管顺序）**：
1. 笔记仓 `BRIEF.md`（规则正文）、`HOT-STATE.md`、`BACKLOG.md`、`drafts/NEXT-SESSION.md`（活状态源，按任务裁剪读）。
2. 最近一批（2026-12-08 B-383 书评元数据迁移缺陷修复）：笔记仓 `drafts/b383-report-20261208.md`（收口报告：身份、派单、D1 落地、门禁单表、两处红归因、CI）→ `drafts/b383-card.md`（执行卡）。注意与 2026-11-23 B-383「启动性能基线」同号不同事。
3. 整期装配 UI 重设计：笔记仓 `drafts/issue-assembly-ui-redesign-20261128-report.md`（本批收口报告：身份、派单、D1–D7 落地、门禁、口径裁决、遗留边界）→ `drafts/specs/issue-assembly-ui-design-20261128.md`（设计卡）及其链接的执行卡、独立验收卡；Windows 发版真机验收见 `drafts/windows-release-return-20261129.md`。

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
