"""引擎桥：Flet 外壳 ↔ Engine 的唯一通道。

本模块**不 import** tkinter / flet，可在纯控制台与 pytest 下导入测试。
argv 语义与旧 Tk 壳 `sources-win/engine.py`（历史文件，2026-11-01 已删除）对齐
（同一个引擎入口，不为 Flet 另造口径）。

口径：
- dev 模式：解释器 = `P2_ENGINE_PYTHON` / 当前解释器（python3.14 绝对路径）/ `py -3.14`，
  命令 = `[python, Engine/<entry>, ...]`。
- 打包模式（flet pack onefile）：命令 = `[SLCNEngine.exe, <entry>, ...]`（同目录 sidecar，
  可用 `P2_ENGINE_EXE` / `SLCN_ENGINE_EXE` 覆盖）。
- Windows 子进程使用 CREATE_NO_WINDOW；流式输出逐行解码为 UTF-8，结构化调用单独解析 stdout。
- 取消 = 终止整棵进程树（taskkill /T /F；POSIX killpg）。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# 引擎 --json 结果可能是一行超大 JSON（大期实测 ~255KB）。asyncio 的
# StreamReader 默认单行上限 64KiB，超过会抛 ValueError 并让 GUI 误判 failed。
# 统一放大到 16MiB；实际读取再用 read(64KiB) 分块兜底，见 run_call。
STREAM_LIMIT = 16 * 1024 * 1024
R3_VERIFY_MAX = 120

_MAC_TOOL_DIRS = (
    "/Library/TeX/texbin",
    "/opt/homebrew/bin",
    "/usr/local/bin",
)


def _augment_path(path: str, extra: tuple[str, ...] | None = None,
                  *, platform: str | None = None) -> str:
    """macOS：Finder/LaunchServices 启动的 app 只有系统默认 PATH。

    系统默认 PATH 不含 MacTeX（/Library/TeX/texbin）与 Homebrew，导致
    `envcheck.py` 的 `shutil.which("xelatex")`/`("biber")` 误报缺失，
    继而 GUI「环境检查失败」；同一 PATH 也会让 convert 找不到 TeX 工具。
    仅 darwin 生效：把存在且尚未入 PATH 的工具目录前置（不改 Windows/Linux）。
    """
    if extra is None:
        extra = _MAC_TOOL_DIRS
    if (sys.platform if platform is None else platform) != "darwin":
        return path
    parts = [item for item in path.split(os.pathsep) if item]
    missing = [d for d in extra if os.path.isdir(d) and d not in parts]
    if not missing:
        return path
    return os.pathsep.join(missing + parts)


def _child_env() -> dict[str, str]:
    """P4：给引擎子进程固定的 UTF-8 stdio 环境。

    PyInstaller 冻结的 SLCNEngine 在 Windows 上没有控制台时，`print` 默认按
    locale（cp936）编码；父进程按 UTF-8 解码就会得到乱码，`--version` 的
    "SLCN 引擎 X.Y.Z" 也因此匹配不到（打包版显示「未知」）。
    统一注入 PYTHONIOENCODING/PYTHONUTF8，dev 与打包模式行为一致。
    """
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["PATH"] = _augment_path(env.get("PATH", ""))
    return env

ENTRIES = (
    "convert.py",
    "checkbib.py",
    "mergepdf.py",
    "cleantemp.py",
    "compileall.py",
    "proofcheck.py",
    "infocheck.py",
    "toc.py",
    "bibdb.py",
    "envcheck.py",
    "diagnose.py",
    "dirpush.py",
    "renamefolders.py",
    "refreshpages.py",
)

SUMMARY_MARKERS = (
    "✅", "⚠", "❌", "❗", "ℹ", "⏹", "✓", "✗", "⛔",
    "完成。", "程序错误", "未找到", "启动失败", "失败", "警告", "需核对",
    "不一致", "命中", "跳过", "取消", "产物", "结论", "报告", "备份",
    "提示", "合计", "已配置", "通道", "预演", "剪贴板",
)
_SUMMARY_PREFIX = re.compile(r"^(?:\[(\d+)/(\d+)\]|（\d+/\d+）|▶|[①-⑳])")

_RESULT_1 = {
    "checkbib.py": "体检发现问题（退出码 1，不是程序出错，请看报告）",
    # 批 116 SINGLE-FN：proofcheck 的 1 不是崩溃，是「有命中项待人工核对」；
    # 文案明确指向报告，避免用户把黄条当失败。
    "proofcheck.py": "有需要核对的条目（命中规则见报告；退出码 1，不是程序出错）",
    "compileall.py": "有文章编译失败（退出码 1）",
    "toc.py": "已完成，但有需人工核对的内容（退出码 1）",
    # P04 R04：合并的 1 是「结果不完整/需人工核对」，不是成功；GUI 结果卡同口径。
    "mergepdf.py": "需人工核对：合并结果不完整（退出码 1，不是程序出错）",
    "dirpush.py": "引擎内部出错（退出码 1）",
}
_ARTIFACT_START = re.compile(r"(?:[A-Za-z]:[\\/]|/)")
_ARTIFACT_TRAIL = "。.…，,；;：: \t\n\r\"'）)」』】]}>"
# MC-03（返工第 3 轮）：产物标签分两类——文件/报告类优先于目录类，同类取第一个。
# 左边界防止「日志目录：」这类非声明性标签被误匹配成「目录：」；一行有两个
# 标签（报告+目录）时报告是声明产物，目录标签不得顶替它。
_ARTIFACT_LABEL_FILE = re.compile(
    r"(?:^|[。；，：）\s（(])(合并后回读校验报告|校验报告|报告|合并文件|产物文件|生成文件)：")
_ARTIFACT_LABEL_DIR = re.compile(
    r"(?:^|[。；，：）\s（(])(产物目录|目录)：")
# MC-03（返工第 3 轮）：结构性收尾只认全角括号与空白/控制字符。中文标点（。…，；：）
# 与 ASCII 点号/空格/半角括号都可以是路径本身的一部分（中文文件名、`.hidden`、
# 含空格目录、期号目录 `20xx年第N期(总第N期)`、含全角括号的目录名），不能当收尾
# 边界——否则声明文件缺失时会回退到标点前已存在的祖先/前缀。候选在结构性收尾处
# 最长优先取（含全角括号的真实路径因此能完整命中）。尾部可剥标点仍用 _ARTIFACT_TRAIL。
_ARTIFACT_STOP = "（）\t\n\r"
# MC-03（返工第 3 轮，wb02 B1）：引擎页数尾注词表（mergepdf `（共 N 页）`），
# 容忍无全角括号的形态（`…/a.pdf 共 3 页`）。仅在完整候选不存在时剥掉尾部
# 「共 N 页」，不做其他猜测；真实引擎末行的页数尾注一律带全角括号。
_ARTIFACT_PAGE_TAIL = re.compile(r"\s+共\s*[0-9]+\s*页\s*$")


# ── 纯函数（可单测） ────────────────────────────────────────────────────
def is_summary_line(text: str) -> bool:
    line = (text or "").strip()
    if not line:
        return False
    if line.startswith("▶") or _SUMMARY_PREFIX.match(line):
        return True
    return any(marker in line for marker in SUMMARY_MARKERS)


def result_text(entry: str, code: int) -> str:
    if code == 0:
        return "完成"
    if code == 1:
        return _RESULT_1.get(entry, "完成，但有需处理的结果（退出码 1）")
    if code < 0:
        return "启动失败或被中止"
    return f"失败（退出码 {code}）"


def result_level(entry: str, code: int) -> str:
    if code == 0:
        return "ok"
    if code == 1:
        return "warn"
    return "error"


def _artifact_probe_ok(probe: str) -> bool:
    """候选路径是否为真实存在的文件/目录；根目录/盘符根永不是产物。"""
    if not probe:
        return False
    bare = probe.strip()
    if bare in ("/", "\\") or (
        len(bare) == 3 and bare[1] == ":" and bare[2] in "\\/"
    ):
        return False
    try:
        return Path(probe).is_file() or Path(probe).is_dir()
    except OSError:
        return False


def _artifact_probes(candidate: str) -> list[str]:
    """候选的探测序列（最长优先、去重）：原样 / 剥尾部标点 / 剥页数尾注。"""
    probes: list[str] = []
    for p in (candidate, candidate.rstrip(_ARTIFACT_TRAIL)):
        if p and p not in probes:
            probes.append(p)
        m = _ARTIFACT_PAGE_TAIL.search(p)
        if m:
            q = p[:m.start()]
            if q and q not in probes:
                probes.append(q)
    return probes


def _artifact_cut_probe(text: str, start: int) -> str:
    """从 start 起只在结构性收尾处取候选、最长优先探测；都不存在返回空串。"""
    size = len(text)
    cuts = [end for end in range(start + 1, size + 1)
            if end == size or text[end] in _ARTIFACT_STOP]
    for end in reversed(cuts):
        for probe in _artifact_probes(text[start:end]):
            if _artifact_probe_ok(probe):
                return probe
    return ""


def artifact_path(last_line: str) -> str:
    """从契约行里抠出真实存在的产物路径；抠不到返回空串（不猜）。

    P08 D1：产物必须是**契约行里完整收尾的路径**——候选路径在行内的下一个字符
    得是标点/空白/行尾，否则它只是「逐字符截短」得到的半截路径。这样当引擎报告
    一个不存在的文件时（如 `/tmp/p08 不存在 的产物.pdf`），不会把它的已存在父目录
    `/tmp/` 当成产物，GUI 也就不会给一个打不开的「打开」按钮。

    产物可以是单个文件（合并/报告 PDF 等，`is_file()`），也可以是目录
    （`convert.py` 末行 `完成。产物目录：{out_dir}`，`is_dir()`；GUI 的「打开产物
    目录」再取 dirname）。按「文件/目录」口径之外还要判完整收尾，是因为目录类型
    无法区分「真产物目录」与「不存在路径的已存在父目录」。

    MC-03（返工第 3 轮）：
    1) 标签类优先：契约行用「产物目录：/合并文件：/产物文件：/生成文件：/报告：/
       目录：/合并后回读校验报告：」声明产物。**文件/报告类标签优先于目录类**，
       同类取第一个；左边界排除「日志目录：」这类非声明性标签。只试该标签声明
       的路径：不存在即返回空串，不回退到其他标签或行内其他路径起点——日志中
       其他现存目录不得当成/遮蔽声明产物。
    2) 收尾只认结构性边界（全角括号/空白/控制字符/行尾，见 _ARTIFACT_STOP）：
       中文标点与 ASCII 点号/空格/半角括号都可以是路径的一部分，不作截短边界，
       缺失文件不会回退到任何已存在的祖先/前缀。候选在结构性收尾处**最长优先**
       取（路径名含全角括号的真实文件因此能完整命中）；尾部标点用
       _ARTIFACT_TRAIL 剥掉再试；完整候选不存在时再剥引擎页数尾注「共 N 页」
       （见 _ARTIFACT_PAGE_TAIL，容忍无全角括号的形态）。
    3) 无标签的行（如 toc `完成。生成目录 N 份（{dir}）`）按路径起点分组
       （前导字符是结构性边界/冒号/引号/空白的起点才是新路径，路径内部的分隔符
       不算），取**最后一组**（契约目录在行尾括号内），同样只在结构性收尾处
       最长优先探测；不回退到行内靠前的其他现存路径。
    """
    text = last_line or ""
    label = _ARTIFACT_LABEL_FILE.search(text) or _ARTIFACT_LABEL_DIR.search(text)
    if label:
        rest = text[label.end():]
        stripped = rest.lstrip(" \t\"'")
        if stripped and _ARTIFACT_START.match(stripped):
            start = label.end() + (len(rest) - len(stripped))
            return _artifact_cut_probe(text, start)
        return ""
    groups = []
    for match in _ARTIFACT_START.finditer(text):
        s = match.start()
        if s == 0 or text[s - 1] in _ARTIFACT_STOP or text[s - 1] in "：: \"'":
            groups.append(s)
    if groups:
        return _artifact_cut_probe(text, groups[-1])
    return ""


def first_existing_path(*candidates: str) -> str:
    for item in candidates:
        if item and Path(item).exists():
            return str(Path(item))
    return ""


# ── 引擎/解释器发现 ─────────────────────────────────────────────────────
@dataclass
class EngineStatus:
    engine_dir: str = ""
    python: str = ""
    frozen_exe: str = ""
    version: str = "未知"
    mode: str = "dev"
    executable: bool = True
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        # P4：打包模式（flet pack + 随包 SLCNEngine sidecar）下没有 Engine 源码目录，
        # 此时要求 sidecar 可执行且 --version 能读出版本；源码模式（dev）仍要求
        # Engine 目录 + 解释器。
        # P09 R04（PRE-012）：缺 sidecar / 不可执行 / 版本读不出都必须是 ok=False，
        # 不允许把「引擎缺失」误报成「就绪」。
        if self.frozen_exe:
            return bool(self.executable and self.version not in ("", "未知"))
        return bool(self.engine_dir and self.python)

    def describe(self) -> str:
        if self.frozen_exe:
            return f"冻结引擎 · {self.frozen_exe}"
        if self.python and self.engine_dir:
            return f"源码引擎 · {self.python}"
        return "未找到引擎"

    def to_dict(self) -> dict:
        return {
            "engine_dir": self.engine_dir,
            "python": self.python,
            "frozen_exe": self.frozen_exe,
            "version": self.version,
            "mode": self.mode,
            "executable": self.executable,
            "ok": self.ok,
            "describe": self.describe(),
            "problems": list(self.problems),
        }


def app_root() -> Path:
    """sources-flet/app 目录（本文件在 app/services 下）。"""
    return Path(__file__).resolve().parent.parent


def repo_root() -> Path:
    return app_root().parent.parent


def find_engine_dir() -> str:
    override = os.environ.get("P2_ENGINE") or os.environ.get("SLCN_ENGINE") or ""
    candidates = [
        override,
        str(repo_root() / "Engine"),
    ]
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates += [str(exe_dir / "Engine"), str(exe_dir / "_internal" / "Engine")]
    return first_existing_path(*candidates)


def find_engine_python() -> str:
    override = os.environ.get("P2_ENGINE_PYTHON") or os.environ.get("SLCN_PYTHON") or ""
    if override:
        return override
    if not getattr(sys, "frozen", False):
        return sys.executable or ""
    return shutil.which("python3.14") or shutil.which("python") or ""


def first_existing_file(*candidates: str) -> str:
    """第一个**存在且是文件**的候选。

    与 `first_existing_path` 的区别：目录不算命中。sidecar 目录化后
    `<根>/SLCNEngine` 可能是一整个目录，不能当成可执行的壳。
    """
    for item in candidates:
        if item and Path(item).is_file():
            return str(Path(item))
    return ""


def _frozen_sidecar_roots() -> list[Path]:
    """打包形态下 sidecar 的落点（文件形态与 `--onedir` 目录形态都在这些根下）。

    · Windows/Linux：flet pack 产物与 sidecar 同目录（exe 所在目录）；
    · macOS：sidecar 目录在 `.app/Contents/Resources/SLCNEngine/`，
      `Contents/MacOS/` 只留同名 launcher（两处都要能解析）。
    """
    if not getattr(sys, "frozen", False):
        return []
    exe_dir = Path(sys.executable).resolve().parent
    roots = [exe_dir]
    if sys.platform == "darwin" and exe_dir.name == "MacOS":
        roots.append(exe_dir.parent / "Resources")
    roots.append(exe_dir / "_internal")
    return roots


def find_engine_exe() -> str:
    override = os.environ.get("P2_ENGINE_EXE") or os.environ.get("SLCN_ENGINE_EXE") or ""
    if override:
        return override if Path(override).exists() else ""
    names = ("SLCNEngine.exe", "SLCNEngine")
    candidates: list[str] = []
    for root in _frozen_sidecar_roots():
        for name in names:
            # PyInstaller --onefile：sidecar 就是根下的单个可执行文件（旧包，兼容保留）
            candidates.append(str(root / name))
            # PyInstaller --onedir：<根>/SLCNEngine/SLCNEngine[.exe] + <根>/SLCNEngine/_internal/
            candidates.append(str(root / "SLCNEngine" / name))
    for name in names:
        candidates.append(str(repo_root() / name))
    return first_existing_file(*candidates)


_ENGINE_VERSION_CACHE: dict[tuple, str] = {}


def engine_version() -> str:
    """引擎版本；同进程内按 (engine_dir, exe) 缓存。

    打包形态下每次读版本都要启动一次 SLCNEngine（PyInstaller onefile，
    每次解包约 23MB），启动期有多处调用会叠加成明显卡顿；源码形态读文件即可。
    用 (engine_dir, exe) 作 key，设置里改引擎目录后自动失效。
    """
    engine_dir = find_engine_dir()
    exe = find_engine_exe()
    cache_key = (engine_dir, exe)
    cached = _ENGINE_VERSION_CACHE.get(cache_key)
    if cached is not None:
        return cached
    version = _read_engine_version(engine_dir, exe)
    _ENGINE_VERSION_CACHE[cache_key] = version
    return version


def clear_engine_version_cache() -> None:
    """测试/刷新用：清掉版本与失败原因缓存。"""
    _ENGINE_VERSION_CACHE.clear()
    _PROBE_FAILURE_CACHE.clear()


_PROBE_FAILURE_CACHE: dict[str, str] = {}


def _read_engine_version(engine_dir: str | None, exe: str | None) -> str:
    if engine_dir:
        init_py = Path(engine_dir) / "slcn" / "__init__.py"
        try:
            match = re.search(r'^__version__\s*=\s*"([^"]+)"', init_py.read_text(encoding="utf-8"), re.M)
            if match:
                return match.group(1)
        except OSError:
            pass
    if exe:
        try:
            proc = subprocess.run(
                [exe, "--version"], capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=30,
                creationflags=CREATE_NO_WINDOW,
                env=_child_env(),
            )
            match = re.search(r"SLCN 引擎 ([0-9][0-9A-Za-z.\-+]*)", proc.stdout + proc.stderr)
            if match:
                return match.group(1)
        except (OSError, subprocess.SubprocessError):
            pass
    return "未知"


def _probe_failure_detail(exe: str) -> str:
    """`sidecar --version` 的执行失败原因（rc / 超时 / OSError），按 exe 进程内缓存。

    仅在版本读不出时调用：把「引擎不可用」的具体原因写进 problems / 界面，
    让缺 sidecar、不可执行、解释器库损坏等故障可诊断（P09 R04 / PRE-012）。
    """
    cached = _PROBE_FAILURE_CACHE.get(exe)
    if cached is not None:
        return cached
    detail: str
    try:
        proc = subprocess.run(
            [exe, "--version"], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=30,
            creationflags=CREATE_NO_WINDOW,
            env=_child_env(),
        )
        if proc.returncode != 0:
            tail = ((proc.stderr or "") or (proc.stdout or "")).strip()
            last = tail.splitlines()[-1] if tail else ""
            detail = f"（rc={proc.returncode}" + (f"：{last}" if last else "") + "）"
        else:
            detail = "（--version 输出无法解析）"
    except subprocess.TimeoutExpired:
        detail = "（--version 超时）"
    except OSError as exc:
        detail = f"（{type(exc).__name__}: {exc}）"
    except subprocess.SubprocessError as exc:
        detail = f"（{type(exc).__name__}: {exc}）"
    _PROBE_FAILURE_CACHE[exe] = detail
    return detail


def engine_status() -> EngineStatus:
    status = EngineStatus()
    status.engine_dir = find_engine_dir()
    status.python = find_engine_python()
    status.frozen_exe = find_engine_exe()
    status.mode = "frozen" if status.frozen_exe else "dev"
    status.version = engine_version() if status.engine_dir or status.frozen_exe else "未知"
    if status.engine_dir:
        missing = [entry for entry in ("convert.py", "checkbib.py") if not (Path(status.engine_dir) / entry).exists()]
        if missing:
            status.problems.append(f"引擎目录缺少入口：{', '.join(missing)}")
    elif not status.frozen_exe:
        # P4：sidecar（同目录 SLCNEngine）存在时不需要 Engine 源码目录，不算问题。
        status.problems.append("找不到引擎目录：在设置中指定「引擎目录」，或设 SLCN_ENGINE。")
    if not status.frozen_exe and not status.python:
        status.problems.append("找不到可用的 Python 解释器")
    # P09 R04（PRE-012）：frozen 形态下 sidecar 必需可执行且 --version 能读出版本；
    # 否则 ok=False 并把可诊断原因写进 problems（UI 显示「引擎不可用」而非「就绪」）。
    if status.frozen_exe:
        if not os.access(status.frozen_exe, os.X_OK):
            status.executable = False
            status.problems.append(f"引擎不可执行：{status.frozen_exe}")
        elif status.version in ("", "未知"):
            status.problems.append(
                "引擎不可用：sidecar --version 执行失败" + _probe_failure_detail(status.frozen_exe)
            )
    return status


# ── 命令构造（与旧 Tk 壳 engine.py 同口径；旧壳属历史） ──────────────────
@dataclass
class EngineCall:
    entry: str
    argv: list[str]
    label: str = ""
    stdin_text: str | None = field(default=None, repr=False)
    explicit_api_only: bool = False
    explicit_ai_key: str = field(default="", repr=False)
    receipt_token: str = field(default="", repr=False)

    @property
    def display(self) -> str:
        return " ".join(self.log_argv)

    @property
    def log_argv(self) -> list[str]:
        args = list(self.argv)
        for i, _, inline in self._review_book_arguments():
            args[i] = "--review-book-title=[已隐藏]" if inline else "[已隐藏]"
        return args

    def _review_book_arguments(self) -> list[tuple[int, str, bool]]:
        values = []
        i = 0
        while i < len(self.argv):
            if self.argv[i] == "--review-book-title" and i + 1 < len(self.argv):
                values.append((i + 1, self.argv[i + 1], False))
                i += 2
            elif self.argv[i].startswith("--review-book-title="):
                values.append((i, self.argv[i].split("=", 1)[1], True))
                i += 1
            else:
                i += 1
        return values

    @property
    def option_argv(self) -> list[str]:
        # 书目可以恰好为 --compile 等文本；消费方不能把它当作选项。
        hidden = {index for i, _, inline in self._review_book_arguments()
                  for index in ((i,) if inline else (i - 1, i))}
        return [arg for i, arg in enumerate(self.argv) if i not in hidden]

    def redact_line(self, text: str) -> str:
        for _, raw, _ in self._review_book_arguments():
            # 子进程可能分行回显（如参数解析错误）；每行书目也不能进运行日志。
            for value in sorted(set(raw.splitlines()), key=len, reverse=True):
                if value:
                    text = text.replace(value, "[已隐藏]")
        return text

    def to_dict(self) -> dict:
        return {"entry": self.entry, "label": self.label, "argv": self.log_argv}


def base_cmd(entry: str) -> list[str] | None:
    exe = find_engine_exe()
    if exe:
        return [exe, entry]
    engine_dir = find_engine_dir()
    python = find_engine_python()
    if engine_dir and python:
        return [python, "-X", "utf8", str(Path(engine_dir) / entry)]
    return None


def _call(entry: str, args: list[str], label: str = "") -> EngineCall:
    head = base_cmd(entry)
    if head is None:
        raise RuntimeError("找不到引擎：检查「引擎目录」，或确认安装包带 SLCNEngine.exe。")
    return EngineCall(entry=entry, argv=head + args, label=label or entry.removesuffix(".py"))


def _append_flag(args: list[str], flag: str, enabled: bool) -> None:
    if enabled:
        args.append(flag)


def _append_opt(args: list[str], flag: str, value: str | int | None) -> None:
    if value is None or value == "":
        return
    args.extend([flag, str(value)])


def convert_call(
    *,
    source: str,
    out: str,
    compile_pdf: bool = False,
    clean: bool = False,
    source_pdf: bool = False,
    verify_refs: bool = False,
    verify_plan: bool = False,
    verify_max: int | None = None,
    verify_all_refs: bool = False,
    no_bibdb: bool = False,
    bib: str = "",
    metadata: str = "",
    author: str = "",
    name: str = "",
    vol: str = "",
    issue: str = "",
    year: str = "",
    pages: str = "",
    received: str = "",
    editor: str = "",
    grants: str = "",
    lang: str = "",
    article_type: str = "",
    review_book_title: str = "",
    metadata_json: str = "",
    metadata_preview_out: str = "",
    refs: str = "",
    sty: str = "",
    skeleton: str = "",
    force: bool = False,
    dry_run: bool = False,
    extra: str = "",
    ai_taskbook_version: int | None = None,
    ai_execute: str = "",
    ai_work_dir: str = "",
) -> EngineCall:
    args = ["--source", source, "--out", out]
    _append_flag(args, "--compile", compile_pdf)
    _append_flag(args, "--clean", clean)
    if ai_taskbook_version == 3:
        # R3 owns its citation scope. Ignore legacy global verify_* values and pass
        # only the fixed per-operation cap consumed by R3 request_options.
        _append_opt(args, "--verify-max", R3_VERIFY_MAX)
    else:
        if verify_plan:
            args.append("--verify-plan")
        elif verify_refs:
            args.append("--verify-refs")
        if verify_refs or verify_plan:
            _append_opt(args, "--verify-max", verify_max)
            _append_flag(args, "--verify-all-refs", verify_all_refs)
            _append_flag(args, "--no-bibdb", no_bibdb)
    _append_flag(args, "--source-pdf", source_pdf)
    for flag, value in (
        ("--bib", bib), ("--metadata", metadata), ("--author", author), ("--name", name),
        ("--vol", vol), ("--issue", issue), ("--year", year), ("--pages", pages),
        ("--received", received), ("--editor", editor), ("--grants", grants), ("--lang", lang),
        ("--article-type", article_type),
    ):
        _append_opt(args, flag, value)
    if review_book_title.startswith("-"):
        args.append("--review-book-title=" + review_book_title)
    else:
        _append_opt(args, "--review-book-title", review_book_title)
    # 批 109 W2a CV-001..003：元数据三入口（人工 JSON / 只读预览）与
    # 初排 P1 的 --force/--refs/--sty/--skeleton；全部按「非空才传」。
    _append_opt(args, "--metadata-json", metadata_json)
    _append_opt(args, "--metadata-preview-out", metadata_preview_out)
    _append_opt(args, "--refs", refs)
    _append_opt(args, "--sty", sty)
    _append_opt(args, "--skeleton", skeleton)
    _append_flag(args, "--force", force)
    # 批 116 SINGLE-FN（F1 P0-1）：引擎 `convert_stage.py:1291` 的 `--dry-run`
    # 在生成前返回（不建产物目录、不写任何文件）；壳只在初排页显式勾选时传。
    _append_flag(args, "--dry-run", dry_run)
    # R3 三选项（执行卡 §5）：仅非空才传，位置在 --dry-run 之后、extra 之前。
    # 它们让初排页走**普通 convert** 而非 `--ai-workflow prepare` 假装已做首次转换；
    # 空 ai_execute 与未提供都是「不传 --ai-execute」，绝不用 or defaults 重开范围。
    _append_opt(args, "--ai-taskbook-version",
                ai_taskbook_version if ai_taskbook_version is not None else None)
    _append_opt(args, "--ai-execute", ai_execute)
    _append_opt(args, "--ai-work-dir", ai_work_dir)
    if extra:
        args.extend(extra.split())
    return _call("convert.py", args, "初排转换")


# ── AI：协同两段式 / 直连核实（批 107 P2） ──────────────────────────────
# 三个入口都只是「把界面取值拼成引擎参数」；文档逻辑与预算闸都在 Engine/。
def ai_settings_env(ai: dict) -> dict:
    """AI 设置 → `run_call(api=…)` 的环境映射。

    Key **只**经环境变量 `SLCN_LLM_KEY` 交给子进程：`EngineCall.to_dict()` 会进
    运行证据（P2MARK / marker 文件），argv 里出现密钥就等于写进证据。
    """
    if not isinstance(ai, dict):
        return {}
    api: dict = {}
    for src, dst in (("base", "base"), ("key", "key"), ("model", "model")):
        value = str(ai.get(src) or "").strip()
        if value:
            api[dst] = value
    protocol = str(ai.get("protocol") or "").strip()
    if protocol in ("chat", "responses"):
        api["protocol"] = protocol
    api["thinking"] = "1" if ai.get("thinking") else "0"
    return api


def _budget_arg(value):
    text = "" if value is None else str(value).strip()
    if not text:
        return None
    try:
        return max(0, int(text, 10))
    except ValueError:
        return None


def r3_ai_budget_args(ai: dict | None) -> list[str]:
    """Return the existing AI token budgets as CLI args for the R3 prepare call."""
    from . import ai_prefs

    article_budget, batch_budget = ai_prefs.r3_budget_limits(ai)
    args: list[str] = []
    args.extend(("--ai-budget-tokens", str(article_budget)))
    args.extend(("--ai-batch-budget-tokens", str(batch_budget)))
    return args


def coop_ph1_call(*, source: str, out: str, fulltext: str = "", stage: str = "",
                  split: bool = False, slice_size: int = 0,
                  **convert_kwargs) -> EngineCall:
    """第一段：出核实任务书（尚未交付、零上传）。

    两段式第一段**恒走引用核实**（`--verify-refs`）：引用库设置的「只算账
    （verify_plan）」只属于直连核实入口，不得穿透到这里——否则引擎会在
    `run_verify_refs` 打印核实计划后提前 return，任务书与 `_AI协同状态.json`
    都不生成，第二段将无状态可续。

    P03 新增两个**显式**可选项（默认零新增参数，argv 与旧版逐字节相同）：
    `split=True` → `--coop-split`（任务书转卷A/B/C 三份单文件）；
    `slice_size=N>0` → `--coop-slice N`（卷A 每片 N 条文献，再切分片文件）。
    引擎侧语义与校验仍在 `Engine/slcn/convert_stage.py`，外壳只透传。
    """
    convert_kwargs.pop("verify_plan", None)
    call = convert_call(source=source, out=out, verify_refs=True, **convert_kwargs)
    extra = ["--coop-taskbook-only", "--no-ai-merge"]
    if fulltext in ("context", "full"):
        extra.extend(["--coop-fulltext", fulltext])
    _append_opt(extra, "--coop-stage", stage)
    if split:
        extra.append("--coop-split")
    size = int(slice_size or 0)
    if size > 0:
        extra.extend(["--coop-slice", str(size)])
    return EngineCall(entry=call.entry, argv=list(call.argv) + extra,
                      label="AI 辅助初排 · 第一段（生成任务书）")


def coop_ph2_call(*, source: str, out: str, replies, stage: str = "",
                  apply: bool = False, no_ai_merge: bool = False,
                  **convert_kwargs) -> EngineCall:
    """第二段：导入回填。

    引擎契约（Engine/slcn/convert_stage.py）：文献核实结果**默认并入**
    `reference.bib`（改前备份 `reference.bib.ai前`），只有传 `--no-ai-merge`
    才关闭；`--coop-apply` 只控制低置信 BIB/META/FN 建议是否写进产物。
    引用库设置的「只算账（verify_plan）」不作用于两段式（第二段本就不重新核实）。
    """
    convert_kwargs.pop("verify_plan", None)
    paths = [str(path).strip() for path in (replies or []) if str(path or "").strip()]
    if not paths:
        raise ValueError("先选至少一个回填文件")
    call = convert_call(source=source, out=out, **convert_kwargs)
    extra: list[str] = []
    for path in paths:
        extra.extend(["--coop-replies", path])
    _append_opt(extra, "--coop-stage", stage)
    if apply:
        extra.append("--coop-apply")
    if no_ai_merge:
        extra.append("--no-ai-merge")
    return EngineCall(entry=call.entry, argv=list(call.argv) + extra,
                      label="AI 辅助初排 · 第二段（导入回填 · 文献默认并回）")


def ai_verify_call(*, source: str, out: str, ai: dict, no_ai_merge: bool = True,
                   **convert_kwargs) -> EngineCall:
    """直连核实：Key 不进 argv（见 `ai_settings_env`），预算参数总是显式传。"""
    settings = ai if isinstance(ai, dict) else {}
    if not str(settings.get("key") or "").strip():
        raise ValueError("直连核实要 API Key：先到「设置 → AI」填（只经环境变量传给引擎）")
    convert_kwargs.pop("verify_refs", None)
    convert_kwargs.pop("verify_max", None)
    verify_max = settings.get("verify_max") or 0
    try:
        verify_max = int(verify_max) or None
    except (TypeError, ValueError):
        verify_max = None
    call = convert_call(source=source, out=out, verify_refs=True,
                        verify_max=verify_max, **convert_kwargs)
    args = list(call.argv)
    _append_opt(args, "--llm-base", str(settings.get("base") or "").strip())
    _append_opt(args, "--llm-model", str(settings.get("model") or "").strip())
    protocol = str(settings.get("protocol") or "").strip()
    if protocol in ("chat", "responses"):
        _append_opt(args, "--llm-protocol", protocol)
    _append_opt(args, "--ai-budget-tokens", _budget_arg(settings.get("article_budget_tokens")))
    _append_opt(args, "--ai-batch-budget-tokens", _budget_arg(settings.get("batch_budget_tokens")))
    if no_ai_merge:
        args.append("--no-ai-merge")
    return EngineCall(entry=call.entry, argv=args, label="AI 核实（直连）")


def checkbib_call(
    *,
    returned: str = "",
    original: str = "",
    tex: str = "",
    out: str = "",
    returned_stdin: bool = False,
    list_keys: bool = False,
) -> EngineCall:
    # 批 109 Wave 0 / S1：**不传 --merge-into**。该参数在 Engine/checkbib.py 里是
    # 「就地覆盖写回的目标文件」（aibib.apply_merge_to_file），外壳曾把用户正文 .tex
    # 当目标传入，会损坏来稿；Flet 无法保证目标准确，故按任务书方案 B 关闭并回入口。
    # 证据：C:\slcn-work\p6-2026-11-01\evidence\b109-parity\report.md（S1 行）与
    #       C:\slcn-work\p6-2026-11-01\prompts\b109-wave0-safety-taskbook.md §S1。
    # --tex 只作只读统计输入（报告用），列表模式永不写文件。
    # 批 109 W2a NR-002/003/011：交回来源两态（文件 / 粘贴走标准输入），
    # 以及只打印键名的 --list-keys（粘贴模式的「识别」预览用；永不写文件）。
    args: list[str] = ["--list-keys"] if list_keys else []
    if returned_stdin:
        args.append("--returned-stdin")
    else:
        args.extend(["--returned", returned])
    _append_opt(args, "--original", original)
    _append_opt(args, "--tex", tex)
    _append_opt(args, "--out", out)
    label = "识别文献键" if list_keys else "参考文献规范化"
    return _call("checkbib.py", args, label)


# ── AI 工作流（DESIGN §8 的 7 个操作）────────────────────────────────────
# 全部走 `convert.py --ai-workflow <op>`：不新增第 14 个引擎入口（入口表在
# engine_main.ENTRIES / build_win_sidecar.ps1 / 本文件 ENTRIES 三处互相钉死）。
# 路径一律进 argv；API Key 只走 env（`env_for_run(api=...)`），绝不进命令行。
_AI_WF_FLAG = "--ai-workflow"
COMPILE_FIX_TIMEOUT_SECONDS = 60
COMPILE_FIX_RESPONSE_LIMIT = 65536


def _aiw_args(work_dir: str, op: str, *parts: str) -> list[str]:
    """`--ai-workflow --work-dir DIR <op> ...`（顺序固定，便于测试与日志）。"""
    args: list[str] = [_AI_WF_FLAG]
    _append_opt(args, "--work-dir", str(work_dir or "").strip())
    args.append(op)
    args.extend([str(p) for p in parts if str(p)])
    return args


def _aiw_scope(values) -> str:
    """勾选序列 → `a,b`（保持传入顺序；空 = 不传，引擎用 §4 缺省）。"""
    if not values:
        return ""
    if isinstance(values, str):
        values = values.split(",")
    seen: list[str] = []
    for item in values:
        text = str(item or "").strip()
        if text and text not in seen:
            seen.append(text)
    return ",".join(seen)


def ai_prepare_call(
    *,
    work_dir: str,
    target_bib: str,
    tex: str = "",
    source: str = "",
    stem: str = "",
    execute=(),
    adopt=(),
    text: bool = False,
    entry: str = "bib",
    tex_out: str = "",
    bib_out: str = "",
    taskbook_version: int | None = None,
    json_output: bool = False,
) -> EngineCall:
    """出任务书（`prepare`）：冻结执行范围，**不写目标 bib**。

    `tex_out` = 文字纠错候选的写回目标（初排的交付件）；空 = 正文只报告不写回。
    """
    args = _aiw_args(work_dir, "prepare")
    _append_opt(args, "--target-bib", str(target_bib or "").strip())
    _append_opt(args, "--tex", str(tex or "").strip())
    _append_opt(args, "--source", str(source or "").strip())
    _append_opt(args, "--stem", str(stem or "").strip())
    _append_opt(args, "--entry", str(entry or "").strip())
    _append_opt(args, "--tex-out", str(tex_out or "").strip())
    _append_opt(args, "--bib-out", str(bib_out or "").strip())
    _append_opt(args, "--execute", _aiw_scope(execute))
    _append_opt(args, "--adopt", _aiw_scope(adopt))
    _append_flag(args, "--text", text)
    if taskbook_version is not None:
        args.extend(["--taskbook-version", str(taskbook_version)])
        # R3 distinguishes an empty selection from omission.
        if not _aiw_scope(execute):
            args.extend(["--execute", ""])
        if not _aiw_scope(adopt):
            args.extend(["--adopt", ""])
    if json_output:
        args.insert(1, "--json")
    return _call("convert.py", args, "AI 出任务书")


def ai_request_call(*, work_dir: str, taskbook: str = "", reply_out: str = "",
                    timeout: int = 0, json_output: bool = False,
                    taskbook_sha256: str = "") -> EngineCall:
    """直连 API 取结果（`request`）：与 Chat 通道走同一套后续解析，不自动采纳。"""
    args = _aiw_args(work_dir, "request")
    _append_opt(args, "--taskbook", str(taskbook or "").strip())
    digest = str(taskbook_sha256 or "").strip().lower()
    if digest and not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("任务书 SHA256 必须是 64 位十六进制值")
    _append_opt(args, "--taskbook-sha256", digest)
    _append_opt(args, "--reply-out", str(reply_out or "").strip())
    if timeout and int(timeout) > 0:
        _append_opt(args, "--timeout", str(int(timeout)))
    if json_output:
        args.insert(1, "--json")
    return _call("convert.py", args, "AI 请求（直连）")


def ai_import_call(*, work_dir: str, reply: str = "", stdin: bool = False,
                   task_id: str = "", body_text: str = "", source_kind: str = "",
                   replace_active: bool = False, json_output: bool = False) -> EngineCall:
    """导入结果（`import`）：文件走 `--reply`，粘贴正文走 `--stdin` + stdin_text。

    `body_text` 是**正文**（用户粘贴的 AI 回复），不是路径：给了正文就自动走
    `--stdin`，由调用方把同一份正文通过 `run_call(stdin_text=…)` 喂给子进程。
    路径与正文是两个不同的入口（DESIGN §10），这里也不把正文当路径用。
    """
    body = str(body_text or "")
    use_stdin = bool(stdin or (body.strip() and not str(reply or "").strip()))
    args = _aiw_args(work_dir, "import")
    _append_opt(args, "--reply", str(reply or "").strip())
    _append_flag(args, "--stdin", use_stdin)
    _append_opt(args, "--task-id", str(task_id or "").strip())
    _append_opt(args, "--source-kind", source_kind)
    _append_flag(args, "--replace-active", replace_active)
    if json_output:
        args.insert(1, "--json")
    label = "AI 导入结果（粘贴）" if use_stdin else "AI 导入结果"
    call = _call("convert.py", args, label)
    # 正文随 call 带出去，界面用 `getattr(call, "stdin_text", "")` 取；不进 argv。
    call.stdin_text = body if use_stdin else ""
    return call


#: 字段级冲突裁决只允许这三个值（与引擎 `ai_workflow_state_v3.CHOICES` 同口径）。
AI_DECIDE_CHOICES = ("library", "reply", "original")


def ai_decide_pairs(decisions) -> list[tuple[str, str]]:
    """`{conflict_id: 值}` → 稳定排序的 `[(conflict_id, 值)]`，供 `--decide` 逐条拼。

    只做**投影**（不改值、不猜默认）：非映射一律当空；空 id / 空值跳过；值统一小写。
    未知 conflict_id 与非法值由引擎拒绝（退出码 2、错误里带该 ID），桥不预先判死。
    """
    if not isinstance(decisions, dict):
        return []
    pairs = []
    for raw_id, raw_value in decisions.items():
        conflict_id = str(raw_id or "").strip()
        value = str(raw_value or "").strip().lower()
        if conflict_id and value:
            pairs.append((conflict_id, value))
    pairs.sort()
    return pairs


def ai_preview_call(*, work_dir: str, reply: str = "", adopt=(),
                    explicit_adopt: bool = False, json_output: bool = False,
                    skip_items=(), decisions=None, requery: bool = False) -> EngineCall:
    """生成拟应用结果（`preview`）：写工作区候选文件，**不写目标 bib**。

    `decisions` = `{conflict_id: "library"|"reply"|"original"}`，逐条转成
    `--decide cf-xxxxxxxx=值`；`requery=True` 追加 `--requery` 强制重新查库
    （默认复用本次预览的查库快照）。两个参数缺省时命令行**逐字**与以前相同。
    """
    args = _aiw_args(work_dir, "preview")
    _append_opt(args, "--reply", str(reply or "").strip())
    if explicit_adopt:
        args.extend(["--adopt", _aiw_scope(adopt)])
    else:
        _append_opt(args, "--adopt", _aiw_scope(adopt))
    for item_id in skip_items:
        _append_opt(args, "--skip-item", item_id)
    for conflict_id, value in ai_decide_pairs(decisions):
        args.extend(["--decide", f"{conflict_id}={value}"])
    _append_flag(args, "--requery", requery)
    if json_output:
        args.insert(1, "--json")
    return _call("convert.py", args, "AI 生成拟应用结果")


def ai_apply_call(*, work_dir: str, preview_id: str, confirm_from: str = "",
                  confirm_tex: str = "", json_output: bool = False) -> EngineCall:
    """应用（`apply`）：preview_id 过期/目标指纹变了都会被引擎拒绝。

    `confirm_from` / `confirm_tex` 留空 = 用本次预览记下的候选文件（界面走这条，
    不猜路径）。正文只写到 prepare 时用 `--tex-out` 指定的交付件，源正文永不回写。
    """
    args = _aiw_args(work_dir, "apply")
    _append_opt(args, "--preview-id", str(preview_id or "").strip())
    _append_opt(args, "--confirm-from", str(confirm_from or "").strip())
    _append_opt(args, "--confirm-tex", str(confirm_tex or "").strip())
    if json_output:
        args.insert(1, "--json")
    return _call("convert.py", args, "AI 应用到目标 Bib")


def ai_undo_call(*, work_dir: str, json_output: bool = False) -> EngineCall:
    """撤销本次写入（`undo`）：目标在应用后又被改过会被拒绝。"""
    args = _aiw_args(work_dir, "undo")
    if json_output:
        args.insert(1, "--json")
    return _call("convert.py", args, "AI 撤销写入")


def ai_status_call(*, work_dir: str, json_output: bool = False) -> EngineCall:
    """状态/续跑（`status`）：不抛异常，没有任务也如实说。"""
    args = _aiw_args(work_dir, "status")
    if json_output:
        args.insert(1, "--json")
    return _call("convert.py", args, "AI 工作流状态")


def ai_library_view(payload) -> dict:
    """从 `status --json` / `preview --json` 的返回体投影「查库 + 冲突 + 裁决」三键。

    返回 `{"library": dict, "conflicts": list, "decisions": dict}`，形状与合同 §1 一致；
    缺键或类型不符时给安全默认（`library.checked=False` + `state="unconfigured"`、
    `conflicts=[]`、`decisions={}`），**绝不把「没有查库」显示成「查过、零冲突」**。
    """
    source = payload if isinstance(payload, dict) else {}
    library = source.get("library")
    if not isinstance(library, dict):
        library = {"checked": False, "state": "unconfigured", "path": "", "sha256": "",
                   "matched": 0, "conflicts": 0, "skipped_reason": ""}
    conflicts = source.get("conflicts")
    if not isinstance(conflicts, list):
        conflicts = []
    decisions = source.get("decisions")
    if not isinstance(decisions, dict):
        decisions = {}
    return {"library": dict(library), "conflicts": list(conflicts),
            "decisions": dict(decisions)}


def ai_conflict_choices() -> tuple[str, str, str]:
    """冲突行的三个可选值（界面做单选按钮时用它，避免各处手抄）。"""
    return AI_DECIDE_CHOICES


# ── R3 只读内容桥 / 交付桥（Task5）─────────────────────────────────────────
# 只读 taskbook / deliver 全部走 `convert.py --ai-workflow <op>` 的第 14 入口复用；
# 机器 JSON 只从 stdout 解析（read_json_command），绝不读日志正文、不导入 Engine 判据模块。
def ai_taskbook_call(*, work_dir: str, task_id: str = "") -> EngineCall:
    """只读任务书全文：`ai-workflow --work-dir DIR taskbook --json [--task-id ID]`。

    返回体由 `read_json_command` 解析；GUI 侧用 `taskbook_result_fields` 取全文，
    并核对 work_dir/task_id/request_seq 后才允许复制。空 task_id = 引擎默认最新任务。
    """
    args = _aiw_args(work_dir, "taskbook", "--json")
    _append_opt(args, "--task-id", task_id)
    return _call("convert.py", args, "读取任务书全文")


def ai_deliver_call(*, work_dir: str, preview_id: str = "",
                    use_original: bool = False, compile_fix_enabled: bool = False,
                    ai_enabled: bool = False, evidence_id: str = "", request_id: str = "",
                    review_sha256: str = "") -> EngineCall:
    """交付新 Bib：`ai-workflow --work-dir DIR deliver --json [--preview-id P] [--use-original]`。

    `use_original` 表示保留原 Bib 而不采纳 AI 候选（对应界面「不采纳，继续原初排」）。
    """
    args = _aiw_args(work_dir, "deliver", "--json")
    _append_opt(args, "--preview-id", preview_id)
    _append_flag(args, "--use-original", use_original)
    if compile_fix_enabled and ai_enabled and preview_id and not use_original:
        args.extend(("--compile-fix-enabled", "--ai-enabled"))
        _append_opt(args, "--evidence-id", evidence_id)
        _append_opt(args, "--request-id", request_id)
        _append_opt(args, "--review-sha256", review_sha256)
    return _call("convert.py", args, "交付 AI 新 Bib")


def compile_fix_settings(ai: dict) -> dict:
    """Project the explicit settings; never fall back to inherited API settings."""
    from . import ai_prefs

    values = ai_prefs.r3_request_settings(ai)
    values["ai_enabled"] = ai.get("enabled") is True
    values["compile_fix_enabled"] = ai.get("compile_fix_enabled") is True
    values.pop("enabled")
    for source, target in (("webSearch", "web_search"), ("searchTool", "search_tool"),
                           ("responsesPath", "responses_path"), ("maxTokens", "max_tokens")):
        if source in ai:
            values[target] = ai[source]
    return values


def ai_compile_fix_call(*, action: str, work_dir: str, settings: dict, preview_id: str = "",
                        evidence_id: str = "", request_id: str = "", request_sha256: str = "",
                        authorization_id: str = "", terms_ack: bool = False,
                        review_sha256: str = "", reply_text: str = "", evidence_ids=None,
                        timeout=None, response_limit=None, record_key: str = "") -> EngineCall:
    if action not in {"prepare", "send", "import", "review", "apply", "status", "cancel", "delete", "retained"}:
        raise ValueError("不支持的编译修复操作")
    if action == "retained":
        if (not work_dir or preview_id or record_key or evidence_id or request_id or request_sha256
                or authorization_id or review_sha256 or reply_text or evidence_ids):
            raise ValueError("留存清单只接受当前任务工作区")
        call = _call("convert.py", _aiw_args(work_dir, "compile-fix", "retained", "--json"), "读取编译修复留存记录")
        call.explicit_api_only = True
        return call
    if action == "delete":
        if (not work_dir or preview_id or evidence_id or request_id or request_sha256
                or authorization_id or review_sha256 or reply_text or evidence_ids
                or not re.fullmatch(r"[0-9a-f]{64}", str(record_key or ""))):
            raise ValueError("删除留存记录只接受有效 record_key")
        call = _call("convert.py", _aiw_args(work_dir, "compile-fix", "delete",
                                              "--record-key", record_key, "--json"),
                     "删除编译修复本机留存记录")
        call.explicit_api_only = True
        return call
    if record_key:
        raise ValueError("本轮编译修复操作不接受留存 record_key")
    if not work_dir or not preview_id:
        raise ValueError("缺少当前任务工作区或活动预览")
    enabled = settings.get("ai_enabled") is True and settings.get("compile_fix_enabled") is True
    if action in {"prepare", "send"} and not enabled:
        raise ValueError("AI 总开关或 AI 辅助编译修复未开启")
    key = str(settings.get("key") or "").strip()
    if action in {"prepare", "send"} and not (key and evidence_id and evidence_ids):
        raise ValueError("缺少本机显式 API Key 或本轮诊断范围，未发送")
    if action == "send" and not (key and terms_ack is True and evidence_id and request_id and
                                 re.fullmatch(r"[0-9a-f]{64}", request_sha256) and authorization_id):
        raise ValueError("缺少本机显式 API Key 或当前轮次的完整授权，未发送")
    if action not in {"prepare", "send", "status"} and not evidence_id:
        raise ValueError("缺少本轮诊断证据")
    if action in {"import", "review", "apply"} and not request_id:
        raise ValueError("缺少本轮请求编号")
    if action == "apply" and not re.fullmatch(r"[0-9a-f]{64}", review_sha256):
        raise ValueError("缺少本轮已审阅差异的指纹")
    if action == "send":
        timeout = COMPILE_FIX_TIMEOUT_SECONDS if timeout is None else timeout
        response_limit = COMPILE_FIX_RESPONSE_LIMIT if response_limit is None else response_limit
        if timeout != COMPILE_FIX_TIMEOUT_SECONDS or response_limit != COMPILE_FIX_RESPONSE_LIMIT:
            raise ValueError("编译修复传输限制必须使用本轮已批准值")
    args = _aiw_args(work_dir, "compile-fix", action, "--json")
    if action in {"prepare", "send"}:
        args.extend(("--ai-enabled", "--compile-fix-enabled"))
    for flag, value in (("--preview-id", preview_id), ("--evidence-id", evidence_id),
                        ("--request-id", request_id),
                        ("--request-sha256", request_sha256), ("--authorization-id", authorization_id),
                        ("--review-sha256", review_sha256), ("--timeout", timeout),
                        ("--response-limit", response_limit)):
        _append_opt(args, flag, value)
    _append_flag(args, "--compile-fix-terms-ack", action == "send" and terms_ack is True)
    call = _call("convert.py", args, "本稿编译修复")
    call.explicit_api_only = True
    if action in {"prepare", "send"}:
        public = ("base", "model", "protocol", "ai_enabled", "compile_fix_enabled",
                  "article_budget_tokens", "batch_budget_tokens", "web_search", "search_tool",
                  "responses_path", "max_tokens", "thinking")
        data = {"settings": {k: settings[k] for k in public if k in settings},
                "scope": {"evidence_ids": list(evidence_ids)}}
        call.stdin_text = json.dumps(data, ensure_ascii=False)
        call.explicit_ai_key = key
    elif action == "import":
        call.stdin_text = json.dumps({"evidence_id": evidence_id, "request_id": request_id,
                                     "reply_text": reply_text}, ensure_ascii=False)
    return call


def compile_fix_result(code: int | None, payload, *, op: str, task_id: str, preview_id: str):
    if not task_id or not preview_id or not isinstance(payload, dict) or payload.get("op") != op:
        return None
    result = payload.get("compile_fix")
    if not isinstance(result, dict) or result.get("task_id") != task_id or result.get("preview_id") != preview_id:
        return None
    if not _compile_fix_field(result, "evidence_id") or not _compile_fix_sha(result, "candidate_sha256"):
        return None
    if op == "deliver":
        if (code != 2 or payload.get("ok") is not False or payload.get("delivered") is not False
                or result.get("eligible") is not True or not isinstance(result.get("diagnostics"), list)
                or not result["diagnostics"]):
            return None
    elif not ((code == 0 and payload.get("ok") is True)
              or (code == 2 and payload.get("ok") is False)):
        return None
    return result


def _compile_fix_field(result, key):
    value = result.get(key)
    return isinstance(value, str) and bool(value.strip())


def _compile_fix_sha(result, key):
    return _compile_fix_field(result, key) and bool(re.fullmatch(r"[0-9a-f]{64}", result[key]))


def compile_fix_retained_result(code, payload, *, task_id, record=None):
    if (code != 0 or not isinstance(payload, dict) or payload.get("op") != "compile-fix"
            or payload.get("ok") is not True or not task_id):
        return None
    fields = ("record_key", "task_id", "preview_id", "status", "expires_at", "has_reply")
    if record is not None:
        result = payload.get("compile_fix")
        if (_valid_compile_fix_retained_row(result, task_id, fields)
                and result["record_key"] == record.get("record_key")
                and result["preview_id"] == record.get("preview_id")
                and result.get("status") in {"deleted", "expired"}):
            return result["status"]
        return None
    rows = payload.get("retained")
    if not isinstance(rows, list):
        return None
    seen = set()
    for row in rows:
        if not _valid_compile_fix_retained_row(row, task_id, fields):
            return None
        if row["record_key"] in seen:
            return None
        seen.add(row["record_key"])
    return [{key: row[key] for key in fields} for row in rows]


def _valid_compile_fix_retained_row(row, task_id, fields):
    return (isinstance(row, dict) and set(row) == set(fields)
            and row.get("task_id") == task_id
            and isinstance(row.get("record_key"), str)
            and bool(re.fullmatch(r"[0-9a-f]{64}", row["record_key"]))
            and _compile_fix_field(row, "preview_id") and _compile_fix_field(row, "status")
            and type(row.get("has_reply")) is bool
            and "expires_at" in row
            and (row["expires_at"] is None or isinstance(row["expires_at"], (str, int, float))))


def compile_fix_action_result(code, payload, *, action, task_id, preview_id, previous, arguments):
    result = compile_fix_result(code, payload, op="compile-fix", task_id=task_id, preview_id=preview_id)
    if result is None:
        return None
    status = result.get("status")
    success = {
        "prepare": ("prepared",), "send": ("imported",), "import": ("imported",),
        "review": ("reviewed",), "apply": ("compiled",), "cancel": ("cancelled",), "delete": ("deleted",),
        "status": ("eligible", "prepared", "imported", "reviewed", "compiled", "unknown",
                   "compile_failed", "cancelled", "deleted", "expired", "delivered"),
    }
    failed = {"send": ("unknown",), "apply": ("reviewed", "compile_failed")}
    if status not in (success if code == 0 else failed).get(action, ()):
        return None
    if action != "status":
        if any(result.get(key) != previous.get(key) for key in ("evidence_id", "candidate_sha256")):
            return None
        if action not in {"prepare", "cancel", "delete"} and result.get("request_id") != arguments.get("request_id"):
            return None
        if action in {"import", "review", "apply"} and any(
                previous.get(key) and result.get(key) != previous[key]
                for key in ("request_sha256", "authorization_id")):
            return None
        if action == "prepare" and result.get("request_id") == previous.get("request_id"):
            return None
        if action == "send" and any(result.get(key) != arguments.get(key)
                                    for key in ("request_sha256", "authorization_id")):
            return None
        if action == "apply" and result.get("review_sha256") != arguments.get("review_sha256"):
            return None
    if status in {"prepared", "imported", "reviewed", "compiled", "unknown", "compile_failed"}:
        if (not _compile_fix_field(result, "request_id") or not _compile_fix_sha(result, "request_sha256")
                or not _compile_fix_field(result, "authorization_id")):
            return None
    if status in {"reviewed", "compiled", "compile_failed"}:
        if (not _compile_fix_sha(result, "review_sha256") or not isinstance(result.get("diff"), str)
                or not isinstance(result.get("actions"), list) or type(result.get("can_adopt")) is not bool):
            return None
    if status == "compiled" and not all(_compile_fix_field(result, key) for key in ("pdf_path", "compile_run_id")):
        return None
    if status == "unknown" and (not _compile_fix_field(result, "log_path")
                                or result.get("actions") != ["view_log", "retry", "cancel"]):
        return None
    return result


def compile_fix_delivery_matches(code, payload, *, task_id, preview_id, compiled):
    if (code != 0 or not isinstance(payload, dict) or payload.get("op") != "deliver"
            or payload.get("ok") is not True or payload.get("delivered") is not True
            or payload.get("task_id") != task_id or payload.get("preview_id") != preview_id):
        return False
    event = payload.get("compile_fix")
    return (isinstance(event, dict) and event.get("status") == "delivered"
            and event.get("task_id") == task_id and event.get("preview_id") == preview_id
            and all(_compile_fix_field(compiled, key) and event.get(output) == compiled[key]
                    for key, output in (("evidence_id", "evidence_id"), ("request_id", "request_id"),
                                        ("compile_run_id", "run_id"))))


def compile_fix_disclosure_valid(result, evidence_ids):
    if not isinstance(result, dict):
        return False
    summary, scope, body = result.get("summary"), result.get("scope"), result.get("body")
    evidence = result.get("evidence")
    signed = [item["evidence_id"] for item in evidence
              if isinstance(item, dict) and isinstance(item.get("evidence_id"), str)
              and item["evidence_id"]] if isinstance(evidence, list) else []
    if (not isinstance(summary, dict) or not isinstance(scope, dict) or not isinstance(evidence_ids, list)
            or not evidence_ids
            or any(not isinstance(key, str) or key not in signed for key in evidence_ids)
            or len(set(evidence_ids)) != len(evidence_ids)
            or scope.get("evidence_ids") != evidence_ids or not isinstance(body, str) or not body
            or summary.get("key_configured") is not True
            or not all(_compile_fix_field(result, key) for key in ("evidence_id", "request_id", "authorization_id"))
            or not {"base", "target", "model", "protocol", "tools", "max_tokens", "thinking",
                    "article_budget_tokens", "batch_budget_tokens"} <= summary.keys()):
        return False
    try:
        raw = body.encode("utf-8")
    except UnicodeError:
        return False
    digest = hashlib.sha256(raw).hexdigest()
    return len(raw) == summary.get("body_bytes") and digest == result.get("request_sha256") == summary.get("body_sha256")


def compile_fix_authorization_matches(*, prepared, current, expected_context, current_context,
                                     expected_settings, current_settings, expected_scope, current_scope):
    return (prepared is current and expected_context == current_context
            and expected_settings == current_settings and expected_scope == current_scope)


def initial_ai_inputs() -> dict:
    """初排 R3 入口的桥侧默认参数占位。

    真正的初排父页同组参数由 `SinglePage.initial_ai_inputs()` 提供（见 ui/pages.py）；
    这里返回空签名，避免接口缺失时调用点抛错，不携带任何 R3 选项默认值。
    """
    return {}


def proofcheck_call(*, tex: str, fix: bool = False, lang: str = "") -> EngineCall:
    args = ["--tex", tex]
    _append_opt(args, "--lang", lang)
    _append_flag(args, "--fix", fix)
    return _call("proofcheck.py", args, "一校核查")


def infocheck_call(*, folder: str, preview: bool = False) -> EngineCall:
    args = ["--folder", folder]
    _append_flag(args, "--preview", preview)
    return _call("infocheck.py", args, "检查 tex 信息")


def issue_fields(folder: str, request: dict, *, notes: str = '') -> dict:
    """本地单稿事务。作者信息和确认内容只走 stdin，不进命令行或运行日志。"""
    call = _call('infocheck.py', ['--folder', folder, '--source-request'], '稿件信息')
    try:
        result = subprocess.run(call.argv, input=json.dumps(request, ensure_ascii=False),
                                env=env_for_run(notes=notes), capture_output=True, text=True,
                                encoding='utf-8', timeout=60, creationflags=CREATE_NO_WINDOW)
        if result.returncode:
            return {'ok': False, 'error': result.stderr.strip()[-500:] or '操作未完成。'}
        data = json.loads(result.stdout)
        if not isinstance(data, dict):
            raise ValueError
        return {'ok': True, 'json': data, 'error': ''}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {'ok': False, 'error': '未能确认操作结果，请重新检查稿件。'}


def toc_call(*, report: str, template: str = "", text_only: bool = False,
             result_json: str = "", preview: bool = False, settings: str = "",
             candidate: bool = False, adopt_candidate: str = "") -> EngineCall:
    # B-117：调用方传什么值都按布尔语义走，避免字符串 "false" 被当成真值。
    text_only = bool(text_only)
    args = ["--report", report, "--source-fields"]
    if not candidate and not adopt_candidate:
        _append_opt(args, "--template", template)
    _append_opt(args, "--settings", settings)
    if preview:
        args.append("--preview")
    elif candidate:
        args.append("--candidate")
    elif adopt_candidate:
        args.extend(["--adopt-candidate", str(adopt_candidate)])
    elif not text_only:
        args.extend(["--place", "--compile"])
    # 批 115 / D1-115-29：`--result-json` 无条件带（仅生成 tex 时也要写结构化结果，
    # 详情页靠它显示篇目/栏目计数）；旧口径只在落位编译分支加，text_only 永远没有结果。
    _append_opt(args, "--result-json", result_json)
    return _call("toc.py", args, "生成目录")


def compileall_call(*, folder: str, only: str = "", dry_run: bool = False) -> EngineCall:
    args = ["--folder", folder]
    _append_opt(args, "--only", only)
    _append_flag(args, "--dry-run", dry_run)
    return _call("compileall.py", args, "编译全部")


def merge_call(
    *, folder: str, out: str = "", nest_outlines: bool = False,
    editors_page: bool = False, back_cover: bool = False, detect: bool = False,
) -> EngineCall:
    args = ["--folder", folder]
    _append_opt(args, "--out", out)
    _append_flag(args, "--nest-outlines", nest_outlines)
    _append_flag(args, "--editors-page", editors_page)
    _append_flag(args, "--back-cover", back_cover)
    _append_flag(args, "--detect", detect)
    return _call("mergepdf.py", args, "合并文件")


def dirpush_legacy_default_out_root() -> str:
    """年度模式的旧默认输出根（单期已改为当期 000，年度保持不变）。"""
    return os.path.expanduser("~/Documents/sysu/编辑部/目录摘要推送")


def dirpush_default_out_root(issue: str = "") -> str:
    """单期留空时的可见默认值：当期目录下的 000 Table of Contents。"""
    text = str(issue or "").strip()
    if not text:
        return ""
    return os.path.join(os.path.abspath(os.path.expanduser(text)),
                        "000 Table of Contents")


def trash_info(trash_dir: str) -> dict:
    """只读解析回收目录的 `manifest.json`（schema=2，批 115）。

    返回 `{ok, error, count, entries, mode, createdAt}`；文件缺失/坏 JSON/schema 不认
    都返回 `ok=False` 与可读的 error，**不抛异常、不写文件**（详情页降级显示）。
    """
    import json

    path = Path(str(trash_dir or "")) / "manifest.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return {"ok": False, "error": "读不回 manifest.json", "count": 0,
                "entries": [], "mode": "", "createdAt": ""}
    except ValueError as exc:
        return {"ok": False, "error": f"manifest.json 不是合法 JSON：{exc}", "count": 0,
                "entries": [], "mode": "", "createdAt": ""}
    if not isinstance(data, dict) or int(data.get("schema") or 0) != 2:
        return {"ok": False, "error": "manifest.json 版本不认识（需 schema=2）",
                "count": 0, "entries": [], "mode": "", "createdAt": ""}
    entries = data.get("entries") or []
    if not isinstance(entries, list):
        entries = []
    return {
        "ok": True,
        "error": "",
        "count": len(entries),
        "entries": entries,
        "mode": str(data.get("mode") or ""),
        "createdAt": str(data.get("createdAt") or ""),
    }


def cleantemp_call(*, folder: str, mode: str = "aux", dry_run: bool = False,
                   all_reports: bool = False, restore: str = "") -> EngineCall:
    # S2/D-49：aux 档固定 --trash（移入 <期目录>/.toolbox-trash，可 --restore 恢复）；
    # delivery/workspace 引擎自身即移入回收站。外壳不暴露 --delete / --empty-trash。
    # B-117：一律带 `--json`——预览/撤销要 read_json_command 解析结果；真实清理同样带，
    # 引擎把人类日志改走 stderr（run_call 仍合并进日志），stdout 只留一个 JSON。
    # B-121 B-357：`--mode tocwork` 清理生成中间件与旧检查报告；`--all-reports` 连最新一组
    # 《信息检查》报告一起清（默认保留最新一组，仅 tocwork 模式可用）。
    if restore:
        return _call("cleantemp.py",
                     ["--folder", folder, "--restore", restore, "--json"], "撤销清理")
    args = ["--folder", folder]
    if mode and mode != "aux":
        args.extend(["--mode", mode])
    _append_flag(args, "--dry-run", dry_run)
    if mode == "tocwork" and all_reports:
        args.append("--all-reports")
    if not mode or mode == "aux":
        args.append("--trash")
    args.append("--json")
    label = "清理生成中间件" if mode == "tocwork" else "删除临时文件"
    return _call("cleantemp.py", args, label)


def cleantemp_daily_call(*, folder: str, dry_run: bool = False,
                         expect_preview: str = "",
                         selected_paths: list[str] | None = None) -> EngineCall:
    """清理页唯一日常入口（INTERFACE-DAILY §1/§8）：`--mode daily --json`。

    daily 只回收（移入 `<期目录>/.toolbox-trash/<批次>/`，可撤销），
    不接受永久删除/清空回收站/全部报告等参数；不再受旧 mode / dry_run /
    tocwork / all_reports 设置影响。`dry_run=True` 只扫描（零写入）；手动界面
    让编辑确认选择后，再绑定预览身份与所选路径执行。
    旧 `cleantemp_call` 保留给旧批次撤销（`--restore`）与兼容测试。
    """
    args = ["--folder", folder, "--mode", "daily"]
    _append_flag(args, "--dry-run", dry_run)
    args.append("--json")
    call = _call("cleantemp.py", args, "扫描临时文件" if dry_run else "清理临时文件")
    if selected_paths is not None:
        if dry_run or not expect_preview:
            raise ValueError("逐项回收必须提交非空预览身份，且不能用于扫描")
        call.argv.extend(("--expect-preview", expect_preview, "--selection-stdin"))
        call.stdin_text = json.dumps({"selected": selected_paths}, ensure_ascii=False)
    return call


def dirpush_call(
    *, issue: str, out_root: str = "", with_en_toc: bool = False,
    annual: bool = False, year: str = "", include_issues: str = "", dry_run: bool = False,
) -> EngineCall:
    args = ["--issue", issue]
    _append_opt(args, "--out", out_root)
    if annual:
        args.append("--annual")
        _append_opt(args, "--year", year)
        csv = dirpush_issues_csv(include_issues)
        if csv:
            args.extend(["--include-issues", csv])
    elif with_en_toc:
        args.append("--with-en-toc")
    args.append("--json")
    _append_flag(args, "--dry-run", dry_run)
    return _call("dirpush.py", args, "目录摘要推送")


def orderdraft_call(*, issue: str, out_root: str, dry_run: bool = False) -> EngineCall:
    args = ["--order-draft", "--issue", issue, "--out", out_root]
    _append_flag(args, "--dry-run", dry_run)
    return _call("dirpush.py", [*args, "--json"], "读取排序候选" if dry_run else "生成排序决策稿")


def renamefolders_call(*, issue: str, order: dict | None = None,
                       plan_id: str = "", recovery_id: str = "") -> EngineCall:
    args = ["--issue", issue]
    if recovery_id:
        return _call("renamefolders.py", [*args, "--recover", recovery_id, "--json"], "恢复本期改名")
    if order is None:
        raise ValueError("请先确认本期稿件清单")
    args.extend(["--order", "-"])
    if plan_id:
        args.extend(["--apply", "--plan-id", plan_id])
    call = _call("renamefolders.py", [*args, "--json"], "应用改名" if plan_id else "预览改名")
    call.stdin_text = json.dumps(order, ensure_ascii=False)
    return call


def refreshpages_call(*, issue: str, plan_id: str = "", recovery_id: str = "",
                      regenerate_toc: bool = False, order_result: str = "",
                      order_json: str = "", on_change: bool = False,
                      only: str = "", selection_summary: bool = False) -> EngineCall:
    args = ["--issue", issue, "--json"]
    if recovery_id:
        return _call("refreshpages.py", [*args, "--recover", recovery_id], "恢复本期页码")
    if selection_summary:
        _append_flag(args, "--selection-summary", True)
        if order_result or order_json:
            args.extend(["--order-result", order_result or "-"])
        call = _call("refreshpages.py", args, "读取编号目录")
        if not order_result and order_json:
            call.stdin_text = order_json
        return call
    if plan_id:
        args.extend(["--apply", "--plan-id", plan_id])
    _append_flag(args, "--on-change", on_change)
    _append_opt(args, "--only", ",".join(part.strip() for part in only.strip().split(",")))
    _append_flag(args, "--regenerate-toc", regenerate_toc)
    if order_result or order_json:
        args.extend(["--order-result", order_result or "-"])
    label = "编译并刷新页码" if plan_id else "预览刷新页码"
    call = _call("refreshpages.py", args, label)
    if not order_result and order_json:
        call.stdin_text = order_json
    return call


# 年度「只含这些期号」的唯一分隔符判据：英文/中文逗号、顿号、任意空白（含全角）。
# GUI 预览（ui/dirpush.issues_caption）与 argv 都从这里取，禁止各自再写一套。
_ISSUE_SEPARATORS = re.compile(r"[,，、\s]+")
_ISSUE_INVALID_HINT = "只填期号，用逗号分隔，如 1,2,3"


def dirpush_split_issues(value: str) -> tuple[list[int], list[str]]:
    """拆期号：返回 (升序去重后的合法期号, 非法片段原文)。

    非法片段**不静默丢弃**（调用方必须整体拒绝，否则「1 2 x」会被悄悄写成 1,2）。
    """
    raw = str(value or "").strip()
    if not raw:
        return [], []
    good: list[int] = []
    bad: list[str] = []
    for part in _ISSUE_SEPARATORS.split(raw):
        if not part:
            continue
        if part.isdigit() and int(part) > 0:
            number = int(part)
            if number not in good:
                good.append(number)
        else:
            bad.append(part)
    return sorted(good), bad


def dirpush_issues_csv(value: str) -> str:
    """年度 --include-issues 的 argv 值；空列表返回空串（调用方不传该参数）。

    与 GUI 同判据；任何非法片段整体拒绝（ValueError），不部分生成。
    """
    good, bad = dirpush_split_issues(value)
    if bad:
        raise ValueError(_ISSUE_INVALID_HINT)
    return ",".join(str(n) for n in good)


_DIRPUSH_OUT_ROOT_CACHE: dict[str, list[str]] = {}


def clear_dirpush_out_root_cache() -> None:
    """清空输出根校验缓存（测试/引擎目录切换后调用）。"""
    _DIRPUSH_OUT_ROOT_CACHE.clear()


def dirpush_out_root_warnings(out_root: str, *, notes: str = "") -> list[str]:
    """只读校验输出根是否落在代码仓内：调用引擎 `dirpush.py --check-out-root --json`。

    成功（rc=0 且 JSON ok=true）时缓存同一 out_root 的结果（含空列表），避免每次
    重建页面/校验都起进程。调用失败抛 RuntimeError（GUI 显示明确错误，不静默放行）。
    """
    text = str(out_root or "").strip()
    if not text:
        return []
    if text in _DIRPUSH_OUT_ROOT_CACHE:
        return list(_DIRPUSH_OUT_ROOT_CACHE[text])
    call = _call("dirpush.py", ["--check-out-root", text, "--json"], "输出根仓库校验")
    result = read_json_command(call, timeout=30.0, notes=notes)
    payload = result.get("json") if isinstance(result.get("json"), dict) else {}
    if not result.get("ok") or not payload.get("ok", False):
        detail = str(result.get("error") or result.get("stderr") or "").strip()
        raise RuntimeError("无法校验输出根是否在代码仓内（引擎检查失败）："
                           + (detail or f"退出码 {result.get('code')}"))
    warnings = [str(item).strip() for item in (payload.get("warnings") or [])
                if str(item or "").strip()]
    _DIRPUSH_OUT_ROOT_CACHE[text] = list(warnings)
    return warnings


# ── 只读读库 / 环境检查（P3：引用库视图与设置页，不写库）────────────────
def bibdb_stats_call() -> EngineCall:
    """引用库概况（只读）：stats --json。"""
    return _call("bibdb.py", ["stats", "--json"], "引用库概况")


def bibdb_query_call(
    *,
    key: str = "",
    title: str = "",
    author: str = "",
    year: str = "",
    limit: int = 20,
) -> EngineCall:
    """引用库检索（只读）：query --json。只允许检索参数，绝不带写子命令。"""
    args = ["query", "--json"]
    if key.strip():
        args += ["--key", key.strip()]
    if title.strip():
        args += ["--title", title.strip()]
    if author.strip():
        args += ["--author", author.strip()]
    if year.strip():
        args += ["--year", year.strip()]
    args += ["--limit", str(max(1, min(int(limit or 20), 100)))]
    return _call("bibdb.py", args, "引用库检索")


# 旧壳查库页的两组常量（bibdb_ui.py QUERY_MODES / ADVANCED_*；顺序即界面顺序）
QUERY_MODES = ("key", "doi", "title")
QUERY_MODE_LABELS = {"key": "key", "doi": "DOI", "title": "题名"}
QUERY_FIELDS = ("author", "editor", "title", "booktitle", "journal",
                "publisher", "year", "doi", "key", "alias", "any")
QUERY_FIELD_LABELS = {
    "author": "作者", "editor": "编者", "title": "题名", "booktitle": "书名",
    "journal": "期刊", "publisher": "出版社", "year": "年份", "doi": "DOI",
    "key": "key", "alias": "别名", "any": "任意",
}
QUERY_MATCH_MODES = ("contains", "prefix", "exact", "fuzzy")
QUERY_MATCH_LABELS = {"contains": "包含", "prefix": "前缀", "exact": "精确", "fuzzy": "模糊"}
QUERY_SORTS = ("relevance", "year", "author", "title")
QUERY_SORT_LABELS = {"relevance": "相关度", "year": "年份", "author": "作者",
                     "title": "题名"}
QUERY_NO_FUZZY = ("year", "doi", "key", "alias")


def _limit_value(raw, *, default: int = 20) -> int:
    """limit 1–200；报错句子与旧壳逐字一致（`raw!r` 保留原始输入，便于人核对）。

    `None` = 调用方没给（用默认值）；显式空串 = 非数字，按旧壳报错（Spinbox 被清空时
    旧壳同样是「limit 必须是 1–200 的整数：''」）。
    """
    if raw is None:
        return default
    if str(raw).strip() == "":
        raise ValueError(f"limit 必须是 1–200 的整数：{raw!r}")
    try:
        number: int | None = int(str(raw).strip())
    except (TypeError, ValueError):
        number = None
    if number is None or not 1 <= number <= 200:
        raise ValueError(f"limit 必须是 1–200 的整数：{raw!r}")
    return number


def _append_offset(args: list[str], offset: int | None) -> None:
    """分页偏移（P06）：`--offset` 紧跟 `--limit`；None = 旧调用，argv 逐字不变。"""
    if offset is None:
        return
    try:
        number = int(offset)
    except (TypeError, ValueError):
        raise ValueError(f"offset 必须是非负整数：{offset!r}") from None
    if number < 0:
        raise ValueError(f"offset 必须是非负整数：{offset!r}")
    args += ["--offset", str(number)]


def bibdb_query_basic_call(
    mode: str,
    value: str,
    *,
    limit: int | str = 10,
    offset: int | None = None,
    bibtex: bool = True,
    db: str = "",
) -> EngineCall:
    """基本检索（只读）：query --key|--doi|--title --json [--offset N] [--bibtex]。

    与旧壳 `engine.py` 的 bibdb_query 同口径：方式三选一、`--bibtex` 让每条命中带
    可直接粘贴的 BibTeX；`--limit` 只在题名（模糊匹配）时对旧壳有意义，这里统一给
    引擎（默认 10，与引擎一致）。`offset` 是 P06 分页偏移（0 基、跳过命中记录数）；
    省略或 None 时 argv 与旧版逐字一致，不给引擎加兼容面。
    """
    mode = (mode or "key").strip()
    if mode not in QUERY_MODES:
        raise ValueError(f"未知的检索方式：{mode}（只认 key/doi/title）")
    text = (value or "").strip()
    args = ["query", "--json"]
    args += [f"--{mode}", text]
    args += ["--limit", str(_limit_value(limit, default=10))]
    _append_offset(args, offset)
    _append_flag(args, "--bibtex", bibtex)
    _append_opt(args, "--db", db)
    return _call("bibdb.py", args, f"引用库 · 查库（{QUERY_MODE_LABELS[mode]}）")


def bibdb_query_advanced_call(
    *,
    terms: list[tuple[str, str, str]] | list[dict],
    sort: str = "relevance",
    sort_desc: bool | None = None,
    limit: int | str = 20,
    offset: int | None = None,
    strict: bool = False,
    bibtex: bool = True,
    db: str = "",
) -> EngineCall:
    """高级检索（只读）：query-advanced，多行条件 AND。

    `terms` 每项 `(field, value, mode)`（也接受同名字典）。口径对齐旧壳：空值行跳过；
    字段 10 项、模式 4 项、排序 3 项；每行都显式带 `--mode field=mode`；`--strict`
    （模糊门槛 0.90）与 `--min-score=0.75`（引擎默认）二选一，不叠加。`offset` 是
    P06 分页偏移（0 基、跳过命中记录数）；省略或 None 时 argv 与旧版逐字一致。
    """
    rows: list[tuple[str, str, str]] = []
    for term in terms or []:
        if isinstance(term, dict):
            field, value, mode = term.get("field"), term.get("value"), term.get("mode")
        else:
            field, value, mode = (list(term) + ["", "", ""])[:3]
        value = str(value or "").strip()
        if not value:
            continue  # 旧壳：空值行跳过（不算条件）
        rows.append((str(field or "").strip(), value, str(mode or "").strip()))
    if not rows:
        raise ValueError("高级检索至少要填一行检索条件。")
    if sort not in QUERY_SORTS:
        raise ValueError(f"未知的排序方式：{sort}（只认 relevance/year/author/title）")
    args = ["query-advanced"]
    for field, value, mode in rows:
        if field not in QUERY_FIELDS:
            raise ValueError(f"未知的检索字段：{field}（只认 11 个字段）")
        if mode not in QUERY_MATCH_MODES:
            raise ValueError(f"未知的匹配方式：{mode}（只认 contains/prefix/exact/fuzzy）")
        args += [f"--{field}", value, "--mode", f"{field}={mode}"]
    args += ["--sort", sort, "--limit", str(_limit_value(limit, default=20))]
    if sort_desc is not None and sort != "relevance":
        args.append("--sort-desc" if sort_desc else "--sort-asc")
    _append_offset(args, offset)
    args.append("--strict" if strict else "--min-score=0.75")
    _append_flag(args, "--bibtex", bibtex)
    args.append("--json")
    _append_opt(args, "--db", db)
    return _call("bibdb.py", args, "引用库 · 高级检索")


# ── 写库调用（B-246c P6：入藏 / 待裁决；默认 dry-run，写前带 sha 闸）──────
# 旧壳入藏预览只渲染前 20 行变化（`app/ui/bib_write.py:548`）；引擎返回全量
# `changes`，没有 CLI 截断参数。页面按这个常量截断并展示说明，避免「明明还有变化
# 却看不到」的错觉。
BIB_IMPORT_PREVIEW_LIMIT = 20


def import_preview_note(total: int, *, limit: int = BIB_IMPORT_PREVIEW_LIMIT) -> str:
    """返回入藏预览截断说明；``total <= limit`` 时返回空串（无需提示）。

    引擎的 import 预览 JSON 不分页，``changes`` 是全量；旧壳 UI 只画前 20 条。
    页面可以用本函数生成一致的「其余 N 条未展开」文案，而不是各自硬编码。
    """
    count = max(0, int(total or 0))
    cap = max(0, int(limit or 0))
    if count <= cap:
        return ""
    return f"… 其余 {count - cap} 条未展开（预览前 {cap} 条，共 {count} 条）"


def bibdb_import_call(
    *,
    bib: str = "",
    issue: str = "",
    slug: str = "",
    dry_run: bool = True,
    force: bool = False,
    verified: bool = False,
    unverified: bool = False,
    expect_db_sha256: str = "",
) -> EngineCall:
    """入藏单份 bib：import-bib --json（dry_run=True 只算不写）。"""
    args = ["import-bib", "--json"]
    _append_opt(args, "--bib", bib)
    _append_opt(args, "--issue", issue)
    _append_opt(args, "--slug", slug)
    _append_flag(args, "--force", force)
    _append_flag(args, "--verified", verified)
    _append_flag(args, "--unverified", unverified)
    _append_flag(args, "--dry-run", dry_run)
    _append_opt(args, "--expect-db-sha256", expect_db_sha256)
    return _call("bibdb.py", args, "入藏预览" if dry_run else "写入引用库")


def bibdb_import_dir_call(
    *,
    root: str = "",
    through_year: int | str = "",
    finished_only: bool = False,
    dry_run: bool = True,
    force: bool = False,
    expect_db_sha256: str = "",
    used_only: bool = False,
    expect_source_fingerprint: str = "",
) -> EngineCall:
    """入藏目录；used_only 显式筛选一期终稿引用，来源指纹与库指纹共同保护写入。"""
    args = ["import-dir", "--json"]
    _append_opt(args, "--root", root)
    _append_opt(args, "--through-year", through_year)
    _append_flag(args, "--finished-only", finished_only)
    _append_flag(args, "--force", force)
    _append_flag(args, "--dry-run", dry_run)
    _append_opt(args, "--expect-db-sha256", expect_db_sha256)
    _append_flag(args, "--used-only", used_only)
    _append_opt(args, "--expect-source-fingerprint", expect_source_fingerprint)
    return _call("bibdb.py", args, "整期入藏预览" if dry_run else "整期写入引用库")


def bibdb_conflicts_call(*, pending_only: bool = True, db: str = "") -> EngineCall:
    """待裁决清单（只读）：conflicts --json [--pending-only]。"""
    args = ["conflicts", "--json"]
    _append_flag(args, "--pending-only", pending_only)
    _append_opt(args, "--db", db)
    return _call("bibdb.py", args, "待裁决清单")


def bibdb_resolve_call(
    *,
    key: str = "",
    action: str = "keep",
    fields: str = "",
    all_fields: bool = False,
    incoming_sha256: str = "",
    allow_overlap: bool = False,
    bib: str = "",
    adopt_all_pending: bool = False,
    note: str = "",
    expect_db_sha256: str = "",
    backup: str = "",
    dry_run: bool = False,
    db: str = "",
) -> EngineCall:
    """记录冲突裁决：resolve --json（默认写库；dry_run=True 只预览）。

    review 页逐条裁决请用 :func:`bibdb_conflicts_resolve_call`：它会强制 keep/defer/
    adopt 带 ``incoming_sha256``，避免 ``--fields`` 一次命中同记录的多条待裁决冲突。
    """
    args = ["resolve", "--json"]
    if adopt_all_pending:
        args.append("--adopt-all-pending")
    else:
        _append_opt(args, "--key", key)
        _append_opt(args, "--action", action)
    _append_opt(args, "--fields", fields)
    _append_flag(args, "--all-fields", all_fields)
    _append_opt(args, "--incoming-sha256", incoming_sha256)
    _append_flag(args, "--allow-overlap", allow_overlap)
    _append_opt(args, "--bib", bib)
    _append_opt(args, "--note", note)
    _append_flag(args, "--dry-run", dry_run)
    _append_opt(args, "--backup", backup)
    _append_opt(args, "--expect-db-sha256", expect_db_sha256)
    _append_opt(args, "--db", db)
    return _call("bibdb.py", args, "裁决预览" if dry_run else "记录裁决")


def bibdb_conflicts_resolve_call(
    *,
    key: str,
    action: str,
    incoming_sha256: str,
    note: str = "",
    dry_run: bool = False,
    expect_db_sha256: str = "",
    backup: str = "",
    db: str = "",
) -> EngineCall:
    """待处理页逐条裁决：resolve --json，keep/defer/adopt 必须带冲突指纹。

    为什么强制指纹：引擎的 keep/defer/adopt 都接受 ``--incoming-sha256``；不传时只能
    用 ``--fields`` 选，同一条记录里字段不重叠的多条待裁决冲突会被一次全部标掉（P0）。
    本函数把「一次只裁决一条冲突」固化在桥层：``incoming_sha256`` 为空直接 ValueError，
    不生成可能误写的命令。

    ``action`` 只认 keep/defer/adopt（replace 需人工 BibTeX，走 :func:`bibdb_resolve_call`）。
    ``backup`` 是引擎 ``--backup DIR``：真的写库时先在目录里生成整库备份；``dry_run=True``
    时只算不写。``expect_db_sha256`` 是写前库字节 sha256 闸（完整 64 位）。
    """
    action = str(action or "").strip().lower()
    if action not in ("keep", "defer", "adopt"):
        raise ValueError(f"review 裁决只认 keep/defer/adopt，收到：{action!r}")
    key = str(key or "").strip()
    if not key:
        raise ValueError(f"review 裁决 action={action} 必须给 key")
    sha = str(incoming_sha256 or "").strip()
    if not sha:
        raise ValueError(
            f"review 裁决 action={action} 必须给 incoming_sha256（冲突指纹），"
            "否则同记录的其它待裁决冲突会被一起标掉"
        )
    args = ["resolve", "--json", "--key", key, "--action", action]
    _append_opt(args, "--incoming-sha256", sha)
    _append_opt(args, "--note", note)
    _append_flag(args, "--dry-run", dry_run)
    _append_opt(args, "--backup", backup)
    _append_opt(args, "--expect-db-sha256", expect_db_sha256)
    _append_opt(args, "--db", db)
    return _call("bibdb.py", args, "裁决预览" if dry_run else "记录裁决")


# ── 写库高级能力（批 109 W1b）：编辑 / 合并 / 字段归位 / 健康 / 确认重复 ──
def bibdb_lint_call(*, with_records: bool = False, db: str = "") -> EngineCall:
    """库健康检查（只读）：lint --json（退出码 1 = 有警告，仍带完整 JSON）。"""
    args = ["lint", "--json"]
    _append_flag(args, "--with-records", with_records)
    _append_opt(args, "--db", db)
    return _call("bibdb.py", args, "库健康检查")


def bibdb_edit_call(
    *,
    key: str,
    fields: dict | None = None,
    new_key: str = "",
    entry_type: str = "",
    note: str = "",
    dry_run: bool = True,
    expect_db_sha256: str = "",
    backup: str = "",
    db: str = "",
) -> EngineCall:
    """编辑条目：edit --json（默认 dry-run）。

    `fields` 是**整份字段字典**（引擎整份替换，不是 patch）；`--new-key` 保留旧 key 为别名。
    注意：`--bib` 是「改从 .bib 文件读取整份字段」，与库路径无关；库路径只能走 `--db`。
    """
    import json

    args = ["edit", "--json"]
    _append_opt(args, "--key", key)
    if fields is not None:
        args += ["--json-fields", json.dumps(fields, ensure_ascii=False, sort_keys=True)]
    _append_opt(args, "--new-key", new_key)
    _append_opt(args, "--entry-type", entry_type)
    _append_opt(args, "--note", note)
    _append_flag(args, "--dry-run", dry_run)
    if not dry_run:
        args.append("--apply")
    _append_opt(args, "--backup", backup)
    _append_opt(args, "--expect-db-sha256", expect_db_sha256)
    _append_opt(args, "--db", db)
    return _call("bibdb.py", args, "编辑预览" if dry_run else "编辑条目")


def bibdb_merge_call(
    *,
    keys: list | tuple,
    new_key: str = "",
    entry_type: str = "",
    field_sources: dict | None = None,
    note: str = "",
    dry_run: bool = True,
    expect_db_sha256: str = "",
    backup: str = "",
    db: str = "",
) -> EngineCall:
    """合并重复条目：merge-records --json（默认 dry-run）。"""
    args = ["merge-records", "--json"]
    picked = [str(item).strip() for item in (keys or []) if str(item).strip()]
    if picked:
        args += ["--keys", ",".join(picked)]
    _append_opt(args, "--new-key", new_key)
    _append_opt(args, "--entry-type", entry_type)
    for field, source in (field_sources or {}).items():
        field, source = str(field or "").strip(), str(source or "").strip()
        if field and source:
            args += ["--field-source", f"{field}={source}"]
    _append_opt(args, "--note", note)
    _append_flag(args, "--dry-run", dry_run)
    if not dry_run:
        args.append("--apply")
    _append_opt(args, "--backup", backup)
    _append_opt(args, "--expect-db-sha256", expect_db_sha256)
    _append_opt(args, "--db", db)
    return _call("bibdb.py", args, "合并预览" if dry_run else "合并条目")


def bibdb_suggest_fixes_call(*, registry: str = "missing_field", limit: int = 0,
                             db: str = "") -> EngineCall:
    """字段归位候选（只读）：suggest-field-fixes --json。"""
    args = ["suggest-field-fixes", "--json"]
    if str(registry or "").strip():
        args += ["--registry", str(registry).strip()]
    if int(limit or 0) > 0:
        args += ["--limit", str(int(limit))]
    _append_opt(args, "--db", db)
    return _call("bibdb.py", args, "字段归位候选")


def bibdb_report_duplicates_call(*, out: str = "", db: str = "") -> EngineCall:
    """查重报告（读库 + 写报告文件）：report-duplicates --json --out 临时目录。"""
    args = ["report-duplicates", "--json"]
    _append_opt(args, "--out", out)
    _append_opt(args, "--db", db)
    return _call("bibdb.py", args, "查重报告")


def bibdb_report_call(*, db: str = "", out: str = "") -> EngineCall:
    """通用引用库报告（读库 + 写报告文件）：report --json [--out DIR] [--db PATH]。

    与 :func:`bibdb_report_duplicates_call`（只出查重报告）不同：``report`` 一次生成
    CONFLICTS.md / DUPLICATES.md / duplicates.csv；只写报告文件，不改库本体。``out``
    缺省是库目录，健康/查重页应显式给临时目录，避免把报告写进笔记仓。
    """
    args = ["report", "--json"]
    _append_opt(args, "--out", out)
    _append_opt(args, "--db", db)
    return _call("bibdb.py", args, "引用库报告")


def open_path(path: str) -> tuple[bool, str]:
    """用系统默认程序打开文件/目录；失败不抛，返回 ``(ok, error)``。

    health/dupes 页需要「打开报告文件/所在目录」能力，但不该为了一个失败弹窗把
    页面搞崩：路径为空或不存在返回 ``(False, 原因)``，系统调用失败也只回原因。
    子进程不等待（Popen），不阻塞 Flet UI；错误文本可直接展示，路径仍可让用户复制。
    """
    target = str(path or "").strip()
    if not target:
        return False, "没有可打开的路径"
    if not Path(target).exists():
        return False, f"路径不存在：{target}"
    try:
        # 用 sys.platform 而非 os.name 分支：测试可在任意平台 monkeypatch sys.platform
        # 覆盖三平台路径（os.name 在 Windows CI 上会让 darwin 分支不可测）。
        if sys.platform == "win32":
            os.startfile(target)  # type: ignore[attr-defined]  # Windows-only
        elif sys.platform == "darwin":
            subprocess.Popen(["open", target], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen(["xdg-open", target], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:  # noqa: BLE001
        return False, f"打开失败：{exc}"
    return True, ""


def bibdb_ack_duplicates_call(
    *,
    code: str = "near_duplicates",
    keys: list | tuple = (),
    reason: str = "",
    dry_run: bool = True,
    db: str = "",
) -> EngineCall:
    """确认「不是重复」（写 health-ignore.json sidecar，不动库）：ack-duplicates。"""
    args = ["ack-duplicates", "--json"]
    if str(code or "").strip():
        args += ["--code", str(code).strip()]
    picked = [str(item).strip() for item in (keys or []) if str(item).strip()]
    if picked:
        args += ["--keys", ",".join(picked)]
    _append_opt(args, "--reason", reason)
    _append_flag(args, "--dry-run", dry_run)
    if not dry_run:
        args.append("--apply")
    _append_opt(args, "--db", db)
    return _call("bibdb.py", args, "确认非重复")


def envcheck_call(out_dir: str = "") -> EngineCall:
    """环境检查（只读）：envcheck --json。"""
    args = ["--json"]
    if out_dir:
        args += ["--out-dir", out_dir]
    return _call("envcheck.py", args, "环境检查")


def parse_json_document(text: str):
    """从多行 stdout 里解析最后一段完整 JSON 对象（引擎 JSON 带缩进，逐行 json.loads 不够）。"""
    import json

    decoder = json.JSONDecoder()
    best = None
    index = 0
    while True:
        start = text.find("{", index)
        if start < 0:
            return best
        try:
            value, end = decoder.raw_decode(text, start)
        except ValueError:
            index = start + 1
            continue
        if isinstance(value, dict):
            best = value
        index = max(end, start + 1)


def read_json_command(
    call: EngineCall,
    *,
    timeout: float = 120.0,
    notes: str = "",
    env_extra: dict | None = None,
) -> dict:
    """同步执行只读子命令并解析 JSON（调用方放 asyncio.to_thread，避免阻塞 UI）。"""
    import json

    env = env_for_run(notes=notes)
    if env_extra:
        env.update({k: str(v) for k, v in env_extra.items() if v is not None})
    result: dict = {"ok": False, "entry": call.entry, "label": call.label, "argv": call.argv}
    try:
        proc = subprocess.run(
            call.argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        # 引擎的机器可读 JSON 只在 stdout；stderr 是警告/进度/错误。先单独解析 stdout，
        # 避免警告文本里恰好出现的 `{...}` 抢走真正的 payload；个别入口把 JSON 打到
        # stderr，解析不到时再回退合并流（旧行为）。`stderr` 独立成键供页面分节展示，
        # `lines` 仍是合并流（日志面板保持原样）。
        payload = parse_json_document(stdout)
        if payload is None and stderr:
            payload = parse_json_document(stderr)
        out = stdout + ("\n" + stderr if stderr else "")
        result.update(
            {
                "ok": proc.returncode == 0 and payload is not None,
                "code": proc.returncode,
                "json": payload,
                "stderr": stderr.strip(),
                "lines": [ln for ln in out.splitlines() if ln.strip()][-80:],
            }
        )
        if payload is None and proc.returncode != 0:
            result["error"] = (stderr or stdout).strip()[-500:] or f"退出码 {proc.returncode}"
    except (OSError, subprocess.SubprocessError) as exc:  # noqa: BLE001
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


def taskbook_result_fields(result: dict) -> dict:
    """把 `read_json_command` 的返回体投影成只读任务书字段（规格 §10）。

    只从 stdout 解出的 `result["json"]` 映射，**绝不读** `result["lines"]` 或
    `result["stderr"]` 正文——那些是给人看的日志/警告，里面若出现 JSON 是诱饵。
    返回恰好 7 个键；缺字段时给空串/0，`ok` 还要求 code 成功与 payload 是 dict。
    """
    payload = result.get("json") if isinstance(result, dict) else None
    ok = bool(result.get("ok")) and isinstance(payload, dict) and payload.get("ok", True) is True
    text = str(payload.get("text") or "") if isinstance(payload, dict) else ""
    chars = payload.get("chars", "") if isinstance(payload, dict) else ""
    try:
        chars_int = int(chars)
        if chars_int < 0:
            chars_int = len(text)
    except (TypeError, ValueError):
        chars_int = len(text)
    return {
        "ok": ok,
        "task_id": str(payload.get("task_id", "") or "") if isinstance(payload, dict) else "",
        "template_version": str(payload.get("template_version", "") or "") if isinstance(payload, dict) else "",
        "path": str(payload.get("path", "") or "") if isinstance(payload, dict) else "",
        "sha256": str(payload.get("sha256", "") or "") if isinstance(payload, dict) else "",
        "text": text,
        "chars": chars_int,
    }


# ── 运行环境 ────────────────────────────────────────────────────────────
def env_for_run(api: dict | None = None, notes: str = "") -> dict:
    env = dict(os.environ)
    engine_dir = find_engine_dir()
    if engine_dir:
        vendor = str(Path(engine_dir) / "vendor")
        old = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = vendor + (os.pathsep + old if old else "")
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    # v1.6.1：Finder/程序坞启动的 app 只有系统默认 PATH；所有引擎子进程
    # （envcheck/convert/…）统一补齐 MacTeX 与 Homebrew 工具目录。
    env["PATH"] = _augment_path(env.get("PATH", ""))
    api = api or {}
    mapping = {
        "SLCN_LLM_BASE": api.get("base"),
        "SLCN_LLM_KEY": api.get("key"),
        "SLCN_LLM_MODEL": api.get("model"),
        "SLCN_LLM_PROTOCOL": api.get("protocol"),
        "SLCN_LLM_SEARCH_TOOL": api.get("searchTool"),
        "SLCN_LLM_RESPONSES_PATH": api.get("responsesPath"),
        "SLCN_LLM_THINKING": api.get("thinking"),
        "SLCN_LLM_MAX_TOKENS": api.get("maxTokens"),
        "SLCN_LLM_WEB_SEARCH": api.get("webSearch"),
    }
    for key, value in mapping.items():
        if value:
            env[key] = str(value)
    if api.get("searchRefs"):
        env["SLCN_SEARCH_REFS"] = "1"
    if notes:
        # R1（task-13）：只把**校验过**的笔记仓写进环境，别拿用户输入无条件覆盖。
        # 引擎侧 `slcn/paths.py: notes_root()` 对 SLCN_NOTES 是"显式优先且严格"：
        # 设了但里面没有 `cases/` → 直接返回 None，**且不再回退自动探测**。
        # 而本函数从 `dict(os.environ)` 起手，外部（终端启动、或上层已设好的）
        # 正确 SLCN_NOTES 本来就在 env 里；这里再覆盖成设置页里填的非法路径
        # （实测典型值：`.../EditToolBox-notes/bib_db`，没有 `cases/`），
        # 就会把"本来能用"的笔记仓打成"找不到"。
        # 判据与引擎逐字一致（`isdir(<notes>/cases)`），通过才覆盖，不通过就保留外部值。
        cand = os.path.abspath(os.path.expanduser(str(notes)))
        if os.path.isdir(os.path.join(cand, "cases")):
            env["SLCN_NOTES"] = notes
    return env


# ── 进程控制 ────────────────────────────────────────────────────────────
def kill_tree(proc) -> None:
    """终止整棵进程树（防 xelatex / biber 孙进程残留）。"""
    if proc is None or proc.returncode is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=10,
            )
        else:
            os.killpg(os.getpgid(proc.pid), 15)
    except (OSError, subprocess.SubprocessError):
        try:
            proc.terminate()
        except ProcessLookupError:
            pass


async def _stream_lines(stream, callback) -> None:
    # 分块读避免超长 JSON 行触及 readline 上限。
    buffer = b""
    while chunk := await stream.read(64 * 1024):
        buffer += chunk
        while b"\n" in buffer:
            raw, buffer = buffer.split(b"\n", 1)
            if callback is not None:
                callback(raw.decode("utf-8", errors="replace").rstrip("\r\n"))
    if buffer and callback is not None:
        callback(buffer.decode("utf-8", errors="replace").rstrip("\r\n"))


async def run_call(
    call: EngineCall,
    *,
    on_line=None,
    on_stderr=None,
    on_proc=None,
    cwd: str | None = None,
    api: dict | None = None,
    notes: str = "",
    stdin_text: str | None = None,
) -> int:
    """流式执行一次引擎调用；返回退出码。取消请调用方 kill_tree(proc)。

    `stdin_text` 非 None 时把文本喂给子进程标准输入并关闭（批 109 W2a：
    参考文献规范化的「粘贴交回 .bib」模式 —— ``--returned-stdin``，不落中间文件）。
    """
    if stdin_text is None:
        stdin_text = call.stdin_text
    explicit_api_only = getattr(call, "explicit_api_only", False)
    env = env_for_run(None if explicit_api_only else api, notes)
    env.pop("SLCN_CONVERT_RECEIPT", None)
    if call.entry == "convert.py" and getattr(call, "receipt_token", ""):
        env["SLCN_CONVERT_RECEIPT"] = call.receipt_token
    if explicit_api_only:
        for name in tuple(env):
            if name.startswith("SLCN_LLM_") or name in {"SLCN_SEARCH_REFS", "SLCN_COMPILE_FIX_API_KEY"}:
                env.pop(name)
        if call.explicit_ai_key:
            env["SLCN_COMPILE_FIX_API_KEY"] = call.explicit_ai_key
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    proc = await asyncio.create_subprocess_exec(
        *call.argv,
        cwd=cwd or None,
        env=env,
        stdin=(asyncio.subprocess.PIPE if stdin_text is not None
               else asyncio.subprocess.DEVNULL),
        stdout=asyncio.subprocess.PIPE,
        stderr=(asyncio.subprocess.PIPE if on_stderr is not None
                else asyncio.subprocess.STDOUT),
        limit=STREAM_LIMIT,
        **kwargs,
    )
    if on_proc is not None:
        on_proc(proc)
    if stdin_text is not None and proc.stdin is not None:
        try:
            proc.stdin.write(stdin_text.encode("utf-8"))
            await proc.stdin.drain()
            proc.stdin.close()
        except (BrokenPipeError, ConnectionResetError):
            pass
    try:
        assert proc.stdout is not None
        if getattr(proc, "stderr", None) is None:
            await _stream_lines(proc.stdout, on_line)
        else:
            await asyncio.gather(_stream_lines(proc.stdout, on_line),
                                 _stream_lines(proc.stderr, on_stderr))
        return await proc.wait()
    finally:
        if proc.returncode is None:
            kill_tree(proc)
            try:
                await asyncio.wait_for(proc.wait(), timeout=10)
            except asyncio.TimeoutError:
                pass


async def run_json_call(call: EngineCall, *, on_line=None, on_proc=None,
                        notes: str = "") -> tuple[int, dict | None]:
    """可取消的结构化命令。单个 stdout JSON；进度及诊断来自 stderr。"""
    output: list[str] = []
    code = await run_call(call, on_line=output.append, on_stderr=on_line or (lambda line: None),
                          on_proc=on_proc, notes=notes)
    try:
        result = json.loads("\n".join(output))
    except ValueError:
        result = None
    return code, result if isinstance(result, dict) else None


def toc_result(path: str) -> dict:
    try:
        import json

        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def toc_result_lines(payload: dict) -> list[str]:
    if not payload:
        return []
    lines = []
    placed = payload.get("placed") or {}
    if placed.get("zhPdf"):
        lines.append(f"中文 PDF：{placed['zhPdf']}")
    if placed.get("enPdf"):
        lines.append(f"英文 PDF：{placed['enPdf']}")
    pages = payload.get("pages") or {}
    if pages:
        lines.append(f"页数：中文 {pages.get('zh', '?')} / 英文 {pages.get('en', '?')}")
    for warning in payload.get("warnings") or []:
        lines.append(f"⚠ {warning}")
    return lines
