# 发布与拆仓手册（RELEASING）

面向**仓库所有者**与**维护者会话**。每一步都标了「谁做」与「怎么验」。

> **提交与推送的口径（2026-10-17 用户拍板，取代此前的"AI 不执行任何 git 写操作"）**
>
> - **工具箱仓（本仓）与笔记仓**：会话**可以**自行 `commit` / `push`，但要**攒批次**
>   （一轮工作一条提交）、不要频繁推；**发版（推 `v*` tag）前先把 CI 跑绿**。
> - **稿件仓 `Studies_in_Logic_Database`**：**任何改动都要先征得用户同意**才提交 / 推送；平时只读。
>
> 下面 §0–§4 是 2026-10-15 拆仓的**一次性流程**，已完成、留档备查（其中的 🔒 = 当时必须人做）；
> **平时发版只看 §5**。

---

## 0. 先解决一个**阻断项**：引擎代码还没进版本库

2026-10-15 拆仓预演时发现：`git ls-files Engine` **一个文件都没有**——
整个 Python 引擎（`convert.py` / `checkbib.py` / `mergepdf.py` / `slcn/` / `tests/` / `docs/`，
约 80 个文件）是**未跟踪**状态，只存在这台机器上。

后果有两个，都很严重：

1. **拆不出东西**：`git subtree split` 只取已提交的内容 —— 拆出来的新仓里**没有引擎**
   （历史实测：当时新仓顶层只有 `sources-mac/ tools/ build.sh …`）。`tools/split_repo.sh` 现在会检测到这一点并**拒绝执行**。
2. **没有历史备份**：这些代码目前没有 git 历史，机器坏了就没了。

🔒 所有者先做：

```bash
cd <稿件仓>
git add Engine sources-flet THIRD_PARTY.md \
        .github RELEASING.md tools/*.sh
git status --short | head          # 确认要提交的东西对
git commit -m "把初排引擎、Flet 外壳与第三方声明纳入版本库"
```

验证：`git ls-files Engine | wc -l` 应远大于 0（当前 80 个未跟踪文件都会进来）。

> 顺带确认 `Engine/.gitignore` 只忽略 `out/`、`vendor/`、`__pycache__/`——
> `vendor/` 是本地依赖（mac 轮子），**不该**进库；`out/` 是产物与冻结基线，也不进库。

---

## 1. 拆仓（🔒 所有者执行；脚本只准备、不代跑）

```bash
cd <稿件仓>/EditToolBox
bash tools/split_repo.sh              # 预演：打印要执行的命令
bash tools/split_repo.sh --apply      # 真跑：在**临时克隆**里拆，稿件仓只被读
```

脚本做的事（跑完会打印临时目录路径）：

1. `git clone` 稿件仓到临时目录（**稿件仓一个字节都不动**）；
2. `git subtree split -P EditToolBox -b edittoolbox-split` —— 保留工具那部分的提交历史；
3. 补上**引擎运行必需**的 `编辑笔记/模板文件/`（9 个文件，352K——`slcn/templates.py`
   靠它生成初排稿的 `.sty` 与骨架）与规范文档 `编辑笔记/排版手册/`、`编辑笔记/流程化经验书.md`；
4. **验证**新仓里真有 `Engine/convert.py`、`Engine/slcn/pdfmerge.py`、`Engine/engine_main.py`、`sources-flet/app/main.py`——
   缺任何一个就报错停下（宁可不拆，也不要拆出一个空壳）。

为什么模板必须一起走：引擎按「从 `slcn/` 逐级向上找 `编辑笔记/模板文件`」定位模板
（`Engine/slcn/templates.py`）。没有它，`convert.py` 连初排稿都生成不了。

---

## 2. 在新仓里改布局（🔒 所有者执行）

```bash
cd <临时目录>/EditToolBox
bash tools/rename_to_edittoolbox.sh            # 预演
bash tools/rename_to_edittoolbox.sh --apply    # 真改 + 自检
```

改什么（历史脚本说明）：旧布局里的 `sources-mac/`、`sources-win/` 目录已随批 108 删除，
脚本遗留的路径改名逻辑只作历史对照；现在全仓路径引用与
（文档看门狗的仓库根推导与路径前缀表）才是需要同步的地方。

脚本带**防误跑护栏**：在稿件仓里（或稿件仓的 `` 里）跑会被拒绝——
判据是「附近出现期号目录」或「存在 ``」。

**有意不改**：`Engine/docs/cases/**`（案例法是只增不改的历史记录，路径按当时的布局写才对；
看门狗已把这一目录排除在路径存在性检查外）。

---

## 3. 新仓自检（🔒 或 AI 都能跑，只读）

```bash
cd Engine && PYTHONPATH="$PWD/vendor" python3 tools/gen_docs.py          # 重算 README 的 AUTO 块
PYTHONPATH="$PWD/vendor" python3 tests/test_docs_consistency.py          # 应「失败 0 项」
cd .. && python3 -m pytest sources-flet/tests -q                         # Flet 壳测试
```

2026-10-15 的实测结果（照着这套配方走一遍就有）：**35 套件全绿、看门狗失败 0 项**。
新仓里没有稿件库，因此：
- `gen_docs` 的「普查 / corpus / 占位符」三行会显示「本仓不含稿件库」，**不再是 ❌**；
- 依赖真实稿件的断言自动 **SKIP**（不是 FAIL）——这是拆仓时为它们专门加的分支；
- `test_pdfmerge.py` 与 `test_sep_style.py` 的「真实成品交叉验证」也会 SKIP（稿件不在本仓）。

---

## 4. 建远端并推（🔒 所有者执行）

```bash
cd <临时目录>/EditToolBox
git remote add origin git@github.com:<账号>/EditToolBox.git
git push -u origin edittoolbox-split:main
```

公开仓已建好（2026-10-15）：
**<https://github.com/jeremymming-gif/EditToolBoxStudiesInLogic>**
本地克隆在 `~/Documents/GitHub/EditToolBoxStudiesInLogic`（GitHub Desktop 可直接「添加本地仓库」）。

⚠️ 以后**日常同步不用再走 step 1–4**：改完稿件仓里的 ``，直接跑

```bash
cd <稿件仓>/EditToolBox
bash tools/sync_to_public.sh --apply --push        # 预演去掉 --apply；默认目标就是上面那个克隆
```

它做的：rsync 工具目录（排除产物/依赖/缓存/内部资料）→ 补 `编辑笔记/模板文件/` →
跑改名脚本 → 重算 AUTO 块 + 跑看门狗 → 自检「没有内部资料」→ commit + push。

想**把内部资料从历史里也清掉**，用 `--rebuild`：

```bash
bash tools/sync_to_public.sh --rebuild --push
```

它会 `rm -rf` 目标目录、重新铺内容、`git init` 成**单一快照提交**再 force push ——
公开仓的历史里不会有任何内部资料的痕迹（2026-10-15 就是这么做的）。
代价：公开仓没有开发历史（历史留在稿件仓）。有协作者之后就别再用 `--rebuild`。

---

## 5. 发版（打 tag 即自动出双平台资产）

> **产品线（B-246c P5 起）**：桌面端为 **Flet 单壳**（`sources-flet/`）。历史：旧 SwiftUI（`sources-mac/`）
> 与 Tkinter（`sources-win/`）外壳已于 2026-11-01（批 108）删除，v1.0.0–v1.5.0 历史版本仍按 MIT 发布（不可撤回）。

**发版前（建议每次）**：手动跑一次 `.github/workflows/build-flet.yml`（`workflow_dispatch`），
确认双平台打包链路是绿的——它只产 artifact、不建 Release；本地等价的 Flet 壳自检：

```bash
cd sources-flet && python3.14 -m pytest tests -q          # 单元测试（不启动 GUI）
cd .. && python3.14 sources-flet/packaging/sidecar_check.py <本机引擎 sidecar> --run-help
```

```bash
V=v1.5.0                       # ← 换成要发的版本；已发过哪些：gh release list
git tag "$V" && git push origin "$V"
```

> **不变量**：tag 名、`Engine/slcn/__init__.py` 的 `__version__`、资产里 zip 的版本号必须**同一个数**
> （zip 名与 `latest.json` 都从它们现取）。发 `v1.0.1` 时的完整验收：五个 job 全绿、
> 资产齐（2 个 zip ＋ `FIRST-OPEN-*.txt` ＋ `latest.json`）、三个下载链接 curl 200。
>
> **发版前必须有一次严格测试计数校验**：`cd Engine && python3 tools/gen_docs.py --check --strict-tests`
> 或 `cd Engine && python3 tools/selfcheck.py --full`。普通 `gen_docs.py --check` 不保证严格校验；默认
> `tests/test_docs_consistency.py` 只检查文档新鲜度等，不校验 AUTO 测试计数行。严格校验缺少必要前提
> （稿件库、TeX 或 LibreOffice）时会报告 `BLOCKED`，不算通过。`selfcheck --full` 会先预检前提，再运行
> 完整 Engine 套件并做严格校验；它只复用本次调用产生、与本轮输入身份匹配且覆盖完整的 full-run manifest，
> 否则严格校验会运行套件。

`.github/workflows/release.yml` 会（v1.5.0 起改走 Flet 发布线）：

| job | 干什么 |
|---|---|
| `test` | macos-15 与 windows-latest 各跑一遍**不依赖稿件库**的引擎套件 + `sources-flet/tests` pytest |
| `macos` | PyInstaller `--onedir` 出目录形态引擎 sidecar，放进 `.app/Contents/Resources/SLCNEngine/`；`flet pack` 出目录形态 `编辑部工具箱.app` → 打成 `EditToolBox-<版本>-macOS-arm64.zip`，并附说明 `FIRST-OPEN-macOS.txt` |
| `windows` | `sources-flet/packaging/build_win_sidecar_onedir.ps1` 出目录形态 sidecar `SLCNEngine/` → `flet pack` 出 `编辑部工具箱.exe` → `EditToolBox-<版本>-Windows-x64.zip`（exe + `SLCNEngine/` + `FIRST-OPEN-Windows.txt` + `sha256.txt`） |
| `release` | 汇总资产 + 生成 `latest.json`（含安装包 SHA-256 与文件大小，供应用内检查、下载、校验、安装更新；受设置开关控制），写 Flet 口径正文（含两个平台的「首次打开」处理办法与已知限制）并建 Release |

> 正式发布包只由 `release.yml` 构建；`build-flet.yml` 只做手动双平台预构建，不建 Release。两条流水线都使用目录形态的引擎 sidecar；Windows 预构建与正式构建共用同一 `build_win_sidecar_onedir.ps1` 和 flet pack 步骤。修改打包脚本、资源或参数时须同步核对两条工作流（`test` job 只跑测试）。

> ⚠️ **两份说明的文件名必须是纯 ASCII**：GitHub 上传资产时会把文件名里的非 ASCII 字符
> **直接删掉** —— `首次打开（macOS）.txt` 会变成 `macOS.txt`（2026-10-17 发 v1.0.1 时实测）。
> 文件**内容**是中文，只有**文件名**用 ASCII。同理，资产名里别用中文。

也可以 `workflow_dispatch` 手动跑一次：只出构建产物、不建 Release（用来验证打包脚本）。

### 签名与「下载即用」的现实（2026-10-15 初次决定；**2026-10-16 用户最终拍板：不做**）

> **已定案：本项目不做代码签名，也不做公证（notarize）。以后不必再提议，也不要在发布清单里留这一项。**
> 后果**已知并接受**：macOS 首次打开要右键 →「打开」（或 `xattr -dr com.apple.quarantine`）；
> Windows 会弹 SmartScreen →「更多信息 → 仍要运行」。资产里必须**照实说明**这两步，不许说成小问题。

- **macOS 不买 Apple Developer 账号**（$99/年）⇒ 下载的 `.app` 会被 Gatekeeper 拦
  （提示「已损坏，无法打开」）。所以资产里**附说明**，正文写清两种处理办法：
  右键 →「打开」，或 `xattr -dr com.apple.quarantine <app>`。
  **不要**把这条说成「小问题」——编辑看到「已损坏」会以为文件坏了。
- **Windows 未签名 exe** 会触发 SmartScreen：「更多信息 → 仍要运行」。
  要干净就得买代码签名证书；不买就在 README 里写明这一步。
- 想让 mac 侧「下载即用」，唯一的办法是买账号做**签名 + 公证**（notarize），
  并把证书放进 CI secrets（`CSC_LINK` / `CSC_KEY_PASSWORD` 那一套）。这是**你的决定**，不是技术限制。

---

## 6. 公开前必须拍板的两件事

1. **许可证**：本仓 `LICENSE` 为 **MIT**（授权范围见 `LICENSE-SCOPE.md`）；
   v1.0.0–v1.5.0 历史版本当初亦按 **MIT** 发布，该授权不可撤回。旧 Editorialbox 归属见
   [`THIRD_PARTY.md`](THIRD_PARTY.md) §4（历史），第三方依赖的 BSD-3/MIT 许可仍各自保留。
2. **模板可以公开**（2026-10-15 编辑部决定）：`编辑笔记/模板文件/` 随公开仓发布 ——
   它是**运行时必需**的（`Engine/slcn/templates.py` 靠它生成初排稿的 `.sty` 与骨架），
   不带就等于发一个跑不起来的包。它是本刊自有资产，不是第三方内容。

**公开仓有意不带的东西**（同步脚本会自动排除，看门狗对这些缺席逐条 SKIP）：

| 不带什么 | 为什么 |
|---|---|
| `Engine/HANDOFF.md` | 内部进度文档（稿件代号、待办、踩坑记录） |
| `Engine/docs/cases/` | 案例法：含作者姓名与稿件片段 |
| `编辑笔记/排版手册/`、`编辑笔记/流程化经验书.md` | 内部规范文档 |
| `dist/`、`Engine/vendor/`、`__pycache__/` | 构建产物与本地依赖 |

> 稿件仓（`Studies_in_Logic_Database`）**继续私有**：它跟踪了 1900+ 个未发表稿件文件。
> 拆仓的整个理由就是「工具可以公开，稿件不能」。
