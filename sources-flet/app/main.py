"""编辑部工具箱 · Flet 单壳（B-246c P2 / P3）。

一个窗口 = 一个应用：左侧分组导航 + 页面区 + 状态栏。
页面只做「取值 → 拼参数 → 显示日志」，判定全部在 Engine（见 app/services/engine_bridge.py）。

P2 自动化钩子（证据脚本用，生产环境不设即无副作用）：
  P2_MARKER / P2_SETTINGS / P2_THEME(light|dark) / P2_PAGE / P2_DPI(96|120|144|192)
  P2_ZOOM / P2_WINSIZE(WxH) / P2_AUTO_CLOSE_MS / P2_AUTORUN / P2_CANCEL_MS / P2_OPEN_PICKER(dir|file)
  P2_BIB_VIEW(view) / P2_SINGLE_FLOW(convert|proofcheck; navigation only) / P2_AUTORUN_LEGACY=1
  P2_DEMO_SINGLE_SOURCE / P2_DEMO_SINGLE_OUT / P2_DEMO_BIB / P2_DEMO_PROOF_TEX
  P2_DEMO_ISSUE / P2_DEMO_TOC / P2_SELFTEST(theme|zoom)
  注：批 115 P0-1 起 P2_DPI 只作诊断/截图元数据，不参与缩放（DPI 交给 Flutter/OS）。
P3 扩展（同样只在设置时生效；P3_* 会自动归一为 P2_* 复用既有钩子）：
  P3_MARKER / P3_SETTINGS / P3_THEME / P3_PAGE / P3_DPI / P3_ZOOM / P3_WINSIZE / P3_AUTORUN …
  P3_TRAY=1           启动托盘（显示/隐藏/退出）
  P3_TRAY_TEST=show,hide,show   自动触发托盘动作并记录 marker
  P3_TITLEBAR_PROBE=1 实测 DwmSetWindowAttribute 深色标题栏并记录结果
  P3_DRAG_PROBE=1     尝试 DragAcceptFiles 并记录窗口拖放能力
  P3_GEOMETRY_TEST=1  移动窗口 → 记录几何 → 保存 → 校验恢复钳制
退出语义：窗口关闭 = 立即终止进程；因此启用 prevent_close + WindowEvent.CLOSE，
先落盘设置再 destroy（Flet 1.0 的 atexit/缓冲写不保证执行）。
"""
from __future__ import annotations

import asyncio
import ctypes
import functools
import json
import os
import subprocess
import sys
import time
from importlib.metadata import version as _pkg_version
from pathlib import Path

import flet as ft

from services import engine_bridge as EB
from services import startup_log as SLOG
from services import version_info as VERSION
from services import winplat
from services.settings_store import (SettingsStore, SettingsVersionError,
                                      normalize_button_palette)
from ui import brand
from ui import components as C
from ui import pages as P
from ui import search_index as SI
from ui import settings_shell as SHELL
from ui import ia_map as IA
from ui.tokens import (BASE_DPI, BASE_H, BASE_W, BREAK, CONTENT_GUTTER, DARK,
                       FONT_FAMILY, LIGHT, SIDEBAR_SCROLL_H, SIDEBAR_W, TONE_TAG,
                       TOOLBAR_H, ZOOM_MAX, ZOOM_MIN, Tokens, palette_remap)

APP_TITLE = "编辑部工具箱"
# 兜底值；正常显示走 services.version_info（引擎 __version__ 单一来源）。
APP_VERSION = VERSION.FALLBACK_VERSION
try:
    FLET_VERSION = _pkg_version("flet")
except Exception:  # noqa: BLE001
    FLET_VERSION = "1.0.5"

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
START = time.monotonic()


def _bridge_p3_env() -> list[str]:
    """P3_* 钩子归一为 P2_*（复用既有启动钩子）；返回本次归一的键。"""
    bridged: list[str] = []
    for key, value in list(os.environ.items()):
        if not key.startswith("P3_"):
            continue
        target = "P2_" + key[3:]
        if target not in os.environ:
            os.environ[target] = value
            bridged.append(key)
    return bridged


P3_BRIDGED = _bridge_p3_env()


# ── DPI awareness（Python 默认 unaware：GetDpiForSystem 会假报 96）─────────
def _make_dpi_aware() -> bool:
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return True
    except (AttributeError, OSError):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
            return True
        except (AttributeError, OSError):
            try:
                ctypes.windll.user32.SetProcessDPIAware()
                return True
            except (AttributeError, OSError):
                return False


DPI_AWARE = _make_dpi_aware()


def _system_dpi() -> int:
    try:
        dpi = int(ctypes.windll.user32.GetDpiForSystem())
        if dpi > 0:
            return dpi
    except (AttributeError, OSError):
        pass
    return 96


def _screen_work() -> tuple[int, int, int]:
    """返回 (工作区宽, 工作区高, 系统 DPI) 的物理像素；拿不到就退回整屏。"""
    dpi = _system_dpi()
    try:

        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        rect = RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
            width = int(rect.right - rect.left)
            height = int(rect.bottom - rect.top)
            if width > 0 and height > 0:
                return width, height, dpi
    except (AttributeError, OSError):
        pass
    try:
        return int(ctypes.windll.user32.GetSystemMetrics(0)), int(ctypes.windll.user32.GetSystemMetrics(1)), dpi
    except (AttributeError, OSError):
        return 1920, 1080, dpi


def _env_str(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_float(name: str, default: float | None) -> float | None:
    raw = _env_str(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int = 0) -> int:
    raw = _env_str(name)
    if not raw:
        return default
    try:
        return int(float(raw))
    except ValueError:
        return default


def _argv_route(argv: list[str]) -> str:
    if not argv:
        return ""
    route = str(argv[0]).strip()
    page, _, _ = route.partition(":")
    return route if page in IA.page_defaults() else ""


def _parse_size(raw: str) -> tuple[int, int] | None:
    if not raw or "x" not in raw.lower():
        return None
    left, _, right = raw.lower().partition("x")
    try:
        return max(200, int(left)), max(150, int(right))
    except ValueError:
        return None


def _migrate_zoom_value(old_zoom: float, system_dpi: int) -> float:
    """旧配置 zoom → 新语义 zoom 的**等效换算**（批 115 P0-1 方案 A）。

    旧壳的 k = zoom × (dpi / 144)：mac 上 `_system_dpi()` 拿不到 Windows API 会返回
    96，于是 zoom=1.6 实际只渲染 1.6×0.667≈1.067。新语义 k = zoom，所以迁移要让
    **观感不变**：new_zoom = old_zoom × system_dpi / 144（Windows 真 144 DPI 时
    new == old，无需变化）。这里只 round(3) 并挡掉超过 ZOOM_MAX 的值；**下限不在
    此夹**——0.9@120 DPI 的等效值是 0.75（低于 ZOOM_MIN=0.8），换算必须如实返回
    0.75，落到设置文件前再由 `migrate_zoom_settings` 夹到支持区间。
    """
    try:
        dpi = float(system_dpi or 96)
    except (TypeError, ValueError):
        dpi = 96.0
    try:
        value = float(old_zoom) * dpi / BASE_DPI
    except (TypeError, ValueError):
        value = 1.0
    return round(min(ZOOM_MAX, value), 3)


def migrate_zoom_settings(store, system_dpi: int, exists: bool) -> dict:
    """把旧 zoom 一次性迁移进 `store`（版本号守卫），返回迁移记录（无迁移 = {}）。

    - 已有 `ui_scale_version >= 2`：不再迁移（幂等，重启不会二次缩小）。
    - 配置文件不存在（首装）：没有旧 zoom，只置版本号，随首次 save 落盘。
    - 存在旧配置：换算后的 zoom 与版本号一起落盘。即使本次用 P2_ZOOM 覆盖了
      会话 zoom，也要迁移**磁盘值**——否则版本号变成 2 而 zoom 还是旧值，
      下次正常启动就会直接按旧值放大（漏迁移）。
    """
    try:
        version = int(store.get("ui_scale_version", 1) or 1)
    except (TypeError, ValueError):
        version = 1
    if version >= 2:
        return {}
    if not exists:
        store.set("ui_scale_version", 2)
        return {"first_install": True}
    try:
        old_zoom = float(store.get("zoom", 1.0) or 1.0)
    except (TypeError, ValueError):
        old_zoom = 1.0
    # 等效观感换算后再夹到支持区间（0.9@120=0.75 → 0.8；2.5@192=3.333 → 2.0）。
    new_zoom = max(ZOOM_MIN, min(ZOOM_MAX, _migrate_zoom_value(old_zoom, system_dpi)))
    store.set("zoom", new_zoom)
    store.set("ui_scale_version", 2)
    record = {"old": round(old_zoom, 3), "new": new_zoom,
              "system_dpi": int(system_dpi or 96)}
    try:
        store.save()
    except OSError as exc:  # 迁移失败不得拦启动；下次启动仍会重试（版本号未落盘）
        record["save_error"] = f"{type(exc).__name__}: {exc}"
    return record


def max_zoom_for_work(work_w: int, work_h: int, system_dpi: int = 96) -> float:
    """按屏幕工作区算用户缩放上限（k = zoom，窗口 = 1240×860×zoom 不越界）。

    工作区先由物理 px 换算成逻辑 px（DPI/96），再与设计基准比；本机
    `_screen_work()` 回退 1920×1080@96 → min(1.48, 1.07) ≈ 1.07×。
    """
    try:
        dpi_scale = max(float(system_dpi or 96), 1.0) / 96.0
    except (TypeError, ValueError):
        dpi_scale = 1.0
    work_logical_w = work_w / dpi_scale
    work_logical_h = work_h / dpi_scale
    by_w = (work_logical_w - 80) / BASE_W
    by_h = (work_logical_h - 160) / BASE_H
    return max(ZOOM_MIN, round(min(ZOOM_MAX, by_w, by_h), 2))


#: 批 112 S2「换肤不重建」：要原地改写的颜色属性（背景 / 前景两张映射表分工）。
_RETINT_BG_ATTRS = ("bgcolor", "fill_color", "border_color", "focused_border_color",
                    "hover_color", "icon_color", "active_color", "thumb_color",
                    "track_color", "inactive_track_color", "cursor_color",
                    "selection_color", "check_color")
_RETINT_FG_ATTRS = ("color",)
_RETINT_CHILD_ATTRS = ("content", "controls", "actions", "title", "subtitle", "leading",
                       "trailing", "children", "label", "rows", "columns", "cells")
_RETINT_BORDER_SIDES = ("top", "right", "bottom", "left")
#: 批 FIX-20261112 Q1：输入类控件的文字样式颜色藏在 `TextStyle` 里（不是控件属性），
#: 换肤只重染 `color` 会让输入文字停在旧皮肤 —— 深色主题下近黑字压在深底上不可读。
#: 这些属性按「前景」语义统一重染（TextField/Select/Switch/TextField 派生控件都带）。
_RETINT_TEXT_STYLE_ATTRS = ("text_style", "hint_style", "label_style", "error_style",
                            "helper_style", "counter_style", "prefix_style",
                            "suffix_style", "label_text_style")
#: 批 FIX-20261112 Q3：整页 `page.update()` 的合并窗口（秒）。E7 实测：快速切页/切主题
#: 时每次同步整页 patch（480+ 控件）会让桌面客户端排队重连（157 次×30–45ms、白屏）。
#: 窗口内只发一次，状态变更本身仍同步完成，用户感知不到额外延迟。
_PAGE_UPDATE_COALESCE_S = 0.18


def _retint_attr(obj, name: str):
    """控件没设过的属性在 flet 1.0.5 下抛 AttributeError；统一降级为 None。"""
    try:
        return getattr(obj, name)
    except AttributeError:
        return None


def _retint_walkable(obj) -> bool:
    return (isinstance(obj, ft.Control) or hasattr(obj, "controls")
            or type(obj).__module__.startswith("flet"))



def _retint_border_side(side, mapping: dict[str, str]):
    """`BorderSide` → 目标主题色；无需改写返回 None（宽度/风格/对齐保持原值）。"""
    if not isinstance(side, ft.BorderSide):
        return None
    if not isinstance(side.color, str) or side.color not in mapping:
        return None
    return ft.BorderSide(width=side.width, color=mapping[side.color],
                         stroke_align=side.stroke_align, style=side.style)


def _retint_input_border(border, mapping: dict[str, str]):
    """`InputBorder`（Outline / Underline）换肤色：只改 `side`，保留圆角与间隙。

    批 113 E 起所有 TextField 都用 `border=ControlStateValue[InputBorder]`
    （弃用 border_color/focused_border_color 后），所以原地换肤也必须能重染它们，
    否则切主题后输入框边框会停在上一个主题的颜色。返回 None 表示无需替换。
    """
    if not isinstance(border, (ft.OutlineInputBorder, ft.UnderlineInputBorder)):
        return None
    side = _retint_border_side(getattr(border, "side", None), mapping)
    if side is None:
        return None
    kwargs: dict = {"side": side}
    for attr in ("border_radius", "gap_padding"):
        value = getattr(border, attr, None)
        if value is not None:
            kwargs[attr] = value
    return type(border)(**kwargs)

def _retint_text_style(style, mapping: dict[str, str]) -> int:
    """`TextStyle.color` → 目标主题色（原地改样式对象，不重建控件）。

    Q1 根因：`_retint_node` 只认控件上的 `color`/`bgcolor` 等属性，而 TextField 的
    正文/提示/标签/错误色都在 `TextStyle` 里；换肤后输入文字仍是旧皮肤色（深色主题
    下近黑，几乎不可读）。返回改写个数（0/1）。
    """
    if not isinstance(style, ft.TextStyle) or not mapping:
        return 0
    color = getattr(style, "color", None)
    if not isinstance(color, str) or color not in mapping:
        return 0
    style.color = mapping[color]
    return 1


def _looks_like_path(text: str) -> bool:
    """剪贴板内容是不是一个文件/目录路径（批 246 P4：决定复制成功文案）。

    判据刻意简单可靠，不做正则猜测：单行、无制表符/换行、长度不超过常见上限，
    且以绝对路径前缀开头（``/`` ``~`` ``./`` ``../``、盘符 ``C:\\``/``C:/``、UNC ``\\\\``）。
    多行 stderr、诊断文本、制表符拼的信息行一律不算路径——那类内容只说「已复制」。
    """
    one = str(text or "").strip()
    if not one or "\n" in one or "\r" in one or "\t" in one:
        return False
    if len(one) > 260:  # Windows MAX_PATH；超长内容不可能是单条路径
        return False
    if one.startswith(("/", "~", "./", "../", ".\\", "..\\", "\\\\")):
        return True
    return len(one) > 2 and one[1] == ":" and one[2] in "\\/"


def _picker_label(dialog_title: str) -> str:
    """从对话框标题抽出「受影响的输入名」：「选择引擎目录」→「引擎目录」（R01）。

    失败提示要说清是哪个输入受影响，所以标签从标题来、不在每个调用点手写。
    """
    title = str(dialog_title or "").strip()
    for prefix in ("选择", "打开"):
        if title.startswith(prefix):
            title = title[len(prefix):].strip()
            break
    return title


_FOCUS_DETACHED_MESSAGE = "Control must be added to the page first"


def _focus_target_detached(target) -> bool:
    """B-401：Flet 1.0.5 `Control.page` 沿父链找 Page，控件已离树时抛 RuntimeError。

    没有 `page` 属性的测试替身无法预判，返回 False 交给 focus 调用本身判定。
    """
    try:
        page = target.page
    except AttributeError:
        return False
    except RuntimeError as exc:
        return _FOCUS_DETACHED_MESSAGE in str(exc)
    except Exception:  # noqa: BLE001 预判失败不阻断 focus
        return False
    return page is None


async def _run_focus_safely(app, target, page_key: str = "") -> None:
    """执行一次 focus；控件已离树时静默跳过（B-401），真正意外异常仍记 marker。"""
    if _focus_target_detached(target):
        return
    try:
        result = target.focus()
        if hasattr(result, "__await__"):
            await result
    except Exception as exc:  # noqa: BLE001
        if (isinstance(exc, RuntimeError)
                and _FOCUS_DETACHED_MESSAGE in str(exc)):
            # 预判与 focus 之间控件被重建离树：可恢复的竞态，不当作错误。
            return
        app.mark("nav_focus_error", page=page_key,
                 error=f"{type(exc).__name__}: {exc}")


def _refresh_settings_page_dirty(app) -> None:
    """B-400：persist() 成败后刷新设置页「立即保存」按钮态（页面存在才刷）。

    模块级函数（不是 App 方法）：`App.persist(fake_self)` 的测试替身没有完整 App 属性，
    这里只用 `getattr(app, "pages", None)`，缺页面/缺方法一律静默跳过。
    """
    pages = getattr(app, "pages", None)
    page = pages.get("settings") if isinstance(pages, dict) else None
    refresh = getattr(page, "_refresh_dirty_status", None)
    if callable(refresh):
        try:
            refresh()
        except Exception:  # noqa: BLE001 页面未挂载/测试替身：不影响保存结果
            pass


class App:

    def __init__(self, page: ft.Page) -> None:
        self.page = page
        self.app_version = APP_VERSION
        self.flet_version = FLET_VERSION
        self.python_version = sys.version.split()[0]
        self.system_dpi = _system_dpi()
        self.dpi = int(_env_float("P2_DPI", None) or self.system_dpi) if _env_str("P2_DPI") else self.system_dpi
        self.dpi_aware = DPI_AWARE
        self.work_w, self.work_h, _ = _screen_work()
        self.store = SettingsStore()
        self.auto_confirm = os.environ.get("P2_AUTO_CONFIRM", "") == "1"
        settings, exists = self.store.load()
        self.settings_exists = exists
        # 批 115 P0-1：旧 k 含 DPI，zoom 语义变了 → 首次升级把旧 zoom 换算成
        # 「等效观感」一次（ui_scale_version=2 守卫）。必须在算 zoom 之前。
        self.zoom_migration = migrate_zoom_settings(self.store, self.system_dpi, exists)
        if self.store.get("engine_override"):
            os.environ.setdefault("P2_ENGINE", str(self.store.get("engine_override")))
        self.notes_repo = str(self.store.get("paths.notes_repo", "") or "")
        self.theme = _env_str("P2_THEME") or str(self.store.get("theme", "light") or "light")
        requested_zoom = _env_float("P2_ZOOM", float(self.store.get("zoom", 1.0) or 1.0)) or 1.0
        self.zoom_requested = max(ZOOM_MIN, min(ZOOM_MAX, float(requested_zoom)))
        self.max_zoom = self._compute_max_zoom()
        self.zoom = min(self.zoom_requested, self.max_zoom)
        # 批 114 P2 v2：主按钮 C（石板蓝，默认）/ D（石墨）；旧配置缺键 → c。
        self.button_palette = normalize_button_palette(self.store.get("button_palette"))
        self.sidebar_open = True
        self._sidebar_compact_cache: bool | None = None
        self.t = Tokens(self.theme, self.zoom, self.dpi, self.button_palette)
        self.running = False
        self.run_seen = False
        self.proc = None
        self.current_call = None
        self.current_page_key = ""
        # 批 114 导航（用户 m03256）：唯一路由状态 + accordion 展开状态。
        self.current_route = _argv_route(sys.argv[1:])
        self.nav_open: dict = {"page": "", "group": ""}
        # 批 115 D1-115-32：侧栏「引用库」徽标 = 待办冲突数；None/0 隐藏。
        # BibPage owner 读引擎后调用 set_bib_badge(n)（本轮只留接口，不接引擎）。
        self.bib_badge: int | None = None
        self.pages: dict[str, P.BasePage] = {}
        self._update_check_running = False
        self.engine_status = EB.engine_status()
        self.last_line = ""
        self.line_count = 0
        self.first_line_ms = None
        self.run_start_mono = None
        self.cancel_requested = False
        self._marker_path = Path(_env_str("P2_MARKER")) if _env_str("P2_MARKER") else None
        self._marker_lock = asyncio.Lock()
        self._version_info = VERSION.resolve(self.engine_status)
        self.app_version = self._version_info["version"]
        if self._version_info["source"] == "fallback":
            self.mark("version_fallback", engine_version=self._version_info["engine_version"],
                      fallback=self.app_version)
        self._close_requested = False
        # 批 114：顶栏搜索（真实索引，见 ui/search_index.py）。焦点用于全局 ↑↓ 选择。
        self._search_query = ""
        self._search_matches: list = []
        self._search_selected = 0
        self._search_focus = False
        self._search_suggestions_open = False
        self._search_slot = None
        # 注意：不要在这里存 browse task 句柄 —— 会遮蔽下方同名 async 方法（GUI-04：
        # flet 1.0.5 的 run_task 只收 coroutine function）。句柄需要的话改名，别复用方法名。
        self.prefill_hooks: dict = {}
        self._own_size = _parse_size(_env_str("P2_WINSIZE"))
        self.window_w, self.window_h = self._own_size or self._window_size()
        # ── P3 平台补齐状态 ─────────────────────────────────────────
        self.client_hwnd = 0
        self.tray = None
        self.tray_enabled = bool(self.store.get("tray_enabled")) and winplat.IS_WIN
        self._quitting = False
        self.titlebar_info: dict = {}
        self.geometry: dict = {}
        self.page_switches: list[float] = []
        # FIX-20261112 Q3：整页 update 合并状态（见 _coalesced_update）。
        self._update_scheduled = False
        self._update_after = None
        self._configure_window()

    # ── 窗口 / 规模 ────────────────────────────────────────────────────
    def _window_size(self) -> tuple[int, int]:
        width, height = self.t.window_size
        work_logical_w = self.work_w / (self.system_dpi / 96.0)
        work_logical_h = self.work_h / (self.system_dpi / 96.0)
        width = min(width, int(work_logical_w) - 80)
        height = min(height, int(work_logical_h) - 160)
        return max(1000, width), max(700, height)

    def _compute_max_zoom(self) -> float:
        """用户缩放上限按屏幕工作区钳制：窗口不越界（本机回退工作区约 1.07×）。

        批 115 P0-1：k = zoom，不再含 DPI，所以上限只取决于工作区逻辑尺寸；
        `self.dpi`（P2_DPI 诊断值）与上限无关。
        """
        return max_zoom_for_work(self.work_w, self.work_h, self.system_dpi)

    @staticmethod
    def _flet_theme(palette, t: Tokens | None = None) -> ft.Theme:
        """Flet 主题是 palette 的投影，不再用 INDIGO 种子色另开第二真源。

        `font_family` 只收单个族名（FONT_FAMILY=None 即交给系统默认）；输入框默认字号
        用 Material 3 的 bodyLarge 统一成正文 14（批 112 GUI-07）。
        """
        tokens = t or Tokens()
        # 批 112 GUI-09：按钮/输入框等「客户端自绘」文本走 Material TextTheme 默认值，
        # 不乘 Tokens.k → 与非按钮文本（全部 t.font()×k）在缩放/DPI 偏离 1.0 时比例漂移。
        # 这里把 TextTheme 全量投影到 tokens 字号（×k），按钮字与正文同源、同缩放。
        def _ts(key: str, weight: ft.FontWeight | None = None,
                color: str | None = None) -> ft.TextStyle:
            # 显式 TextStyle 不继承 Theme.font_family；统一走出口补 FONT_FAMILY/FONT_FALLBACK。
            return C.tstyle(tokens, size=tokens.font(key), weight=weight, color=color)

        text_color = palette.text

        label_weight = ft.FontWeight.W_500
        return ft.Theme(
            color_scheme=ft.ColorScheme(
                primary=palette.accent, on_primary=palette.on_accent,
                secondary=palette.accent_hover, on_secondary=palette.on_accent,
                surface=palette.surface, on_surface=palette.text,
                error=palette.error, on_error=palette.on_accent,
                outline=palette.border,
            ),
            font_family=FONT_FAMILY,
            # 批 112 A-03：复选框走主题投影（默认 1px 黑框与全站胶囊/紫色语言不一致）。
            # 勾选态才填 accent；未选保持透明（只在 hover 时给淡 tint）。
            # 旧写法 fill_color=palette.accent 会让「未勾选」也变实心色块（用户 m02238 复核发现）。
            checkbox_theme=ft.CheckboxTheme(
                fill_color={
                    ft.ControlState.DEFAULT: "transparent",
                    ft.ControlState.HOVERED: palette.accent_soft,
                    ft.ControlState.SELECTED: palette.accent,
                    ft.ControlState.PRESSED: palette.accent_hover,
                    ft.ControlState.DISABLED: "transparent",
                },
                check_color=palette.on_accent,
                border_side=ft.BorderSide(tokens.px(1), palette.border_strong),
                shape=ft.RoundedRectangleBorder(radius=tokens.px(4)),
            ),
            # 批 115 P3-C（审计 §2.4 gap3）：开关 / 滑杆 / 单选默认吃 Material 蓝，
            # 与石板蓝强调色不一致。四类控件主题全部按 Palette 投影（light + dark 各一份，
            # 都放在 _apply_page_theme() 里重放）；不设 Material 种子色，也不用 M3
            # 第二真源（测试 test_b109_w45 会盯这两条）。
            # 开关四态与 C.switch 同值（关闭态轨道 vs 纸面 ≥3:1，见 components.switch）。
            switch_theme=ft.SwitchTheme(
                thumb_color={
                    ft.ControlState.DEFAULT: palette.surface,
                    ft.ControlState.SELECTED: palette.on_accent,
                    ft.ControlState.HOVERED: palette.surface,
                    ft.ControlState.DISABLED: palette.surface_3,
                },
                track_color={
                    ft.ControlState.DEFAULT: palette.text_muted,
                    ft.ControlState.SELECTED: palette.accent,
                    ft.ControlState.HOVERED: palette.text_muted,
                    ft.ControlState.DISABLED: palette.border,
                },
                track_outline_color={
                    ft.ControlState.DEFAULT: palette.text_muted,
                    ft.ControlState.SELECTED: palette.accent,
                    ft.ControlState.DISABLED: palette.border,
                },
                overlay_color={
                    ft.ControlState.DEFAULT: "transparent",
                    ft.ControlState.HOVERED: palette.accent_soft,
                    ft.ControlState.SELECTED: palette.accent_soft,
                    ft.ControlState.PRESSED: palette.accent_soft,
                },
            ),
            # 缩放缓调节：活动轨/滑块 = accent，未活动轨 = border，悬浮晕 = accent_soft。
            slider_theme=ft.SliderTheme(
                active_track_color=palette.accent,
                inactive_track_color=palette.border,
                thumb_color=palette.accent,
                overlay_color=palette.accent_soft,
                value_indicator_color=palette.accent,
                active_tick_mark_color=palette.accent,
                inactive_tick_mark_color=palette.border_strong,
                secondary_active_track_color=palette.accent_hover,
            ),
            # 单选（按钮配色 C/D）：选中环 = accent，未选 = border_strong，悬浮晕 = accent_soft。
            radio_theme=ft.RadioTheme(
                fill_color={
                    ft.ControlState.DEFAULT: palette.border_strong,
                    ft.ControlState.SELECTED: palette.accent,
                    ft.ControlState.HOVERED: palette.accent,
                    ft.ControlState.DISABLED: palette.border,
                },
                overlay_color={
                    ft.ControlState.DEFAULT: "transparent",
                    ft.ControlState.HOVERED: palette.accent_soft,
                    ft.ControlState.SELECTED: palette.accent_soft,
                },
            ),
            # 批 112 GUI-11：非按钮文本槽位必须带显式颜色。TextTheme 只给 size 时 color 为
            # None，TextField 的输入文字会落到客户端默认色（深色主题的浅色）而背景是浅色
            # → 白字白底不可读。label_* 不带色，按钮自己的 color/style 决定前景。
            text_theme=ft.TextTheme(
                display_large=_ts("display", color=text_color),
                display_medium=_ts("display", color=text_color),
                display_small=_ts("h1", color=text_color),
                headline_large=_ts("h1", color=text_color),
                headline_medium=_ts("h2", color=text_color),
                headline_small=_ts("h3", color=text_color),
                title_large=_ts("h2", color=text_color),
                title_medium=_ts("h3", color=text_color),
                title_small=_ts("body", color=text_color),
                body_large=_ts("body", color=text_color),
                body_medium=_ts("small", color=text_color),
                body_small=_ts("caption", color=text_color),
                label_large=_ts("body", label_weight), label_medium=_ts("small"),
                label_small=_ts("caption"),
            ),
        )

    def _apply_page_theme(self) -> None:
        """把当前 Tokens 投影到 page.theme / page.dark_theme。

        必须在 `rebuild_shell()` 里重放（缩放/DPI 变化会换 Tokens）：flet 客户端自绘文本
        （下拉菜单项、对话框、Tooltip 等）读的是 page.theme 的 TextTheme，不重放就会停在
        旧 k 上；而控件自己的 `text_size` 已乘新 k → 同屏两套字号（GUI-10 根因）。
        """
        page = self.page
        page.theme_mode = ft.ThemeMode.DARK if self.theme == "dark" else ft.ThemeMode.LIGHT
        page.theme = self._flet_theme(LIGHT, self.t)
        page.dark_theme = self._flet_theme(DARK, self.t)

    def _configure_window(self) -> None:
        page = self.page
        page.title = APP_TITLE
        self._apply_page_theme()
        page.bgcolor = self.t.palette.bg
        page.padding = 0
        page.spacing = 0
        page.window.width = self.window_w
        page.window.height = self.window_h
        min_w, min_h = self.t.min_window_size
        page.window.min_width = min_w
        page.window.min_height = min_h
        page.window.prevent_close = True
        page.window.on_event = self.on_window_event
        page.on_resize = self.on_resize
        # 窗口图标：品牌 ICO 存在才设，缺失/打包异常静默降级（不弹错误页）
        if brand.apply_window_icon(page):
            self.mark("brand_icon", source="window")
        # 多屏记忆：恢复上次位置（钳制到所在监视器工作区，绝不恢复到屏外）
        left = self.store.get("window.left")
        top = self.store.get("window.top")
        if isinstance(left, (int, float)) and isinstance(top, (int, float)):
            x, y = winplat.clamp_logical_position(int(left), int(top),
                                                 self.window_w, self.window_h, self.system_dpi)
            page.window.left = x
            page.window.top = y
            self.mark("geometry_restored", saved={"left": int(left), "top": int(top)},
                      applied={"left": x, "top": y})

    # ── 托盘（仅 Windows；设置项 tray_enabled，默认关）──────────────────
    @property
    def tray_active(self) -> bool:
        return bool(self.tray is not None and getattr(self.tray, "started", False))

    def _start_tray(self, *, force: bool = False, reason: str = "setting") -> dict:
        """启动托盘；失败自动回退（关闭窗口仍退出），返回 start() 的结果。"""
        if not winplat.IS_WIN:
            return {"started": False, "error": "托盘仅 Windows 可用"}
        if self.tray_active:
            return {"started": True, "error": ""}
        from services.tray import TrayService

        service = TrayService(self)
        result = service.start()
        self.mark("tray", **result, reason=reason, forced=force)
        if result.get("started"):
            self.tray = service
            return result
        self.tray = None
        if not force:
            self.tray_enabled = False
            self.store.set("tray_enabled", False)
            self.persist()
            self.toast("托盘启动失败，已回退：关闭窗口即退出。")
        return result

    def set_tray_enabled(self, value: bool) -> None:
        """设置页开关：立即生效并落盘；非 Windows 不接受开启。"""
        if not winplat.IS_WIN:
            self.tray_enabled = False
            self.store.set("tray_enabled", False)
            self.persist()
            self.toast("托盘是 Windows 功能，当前平台不可用。")
            return
        enabled = bool(value)
        self.tray_enabled = enabled
        self.store.set("tray_enabled", enabled)
        self.persist()
        self.mark("tray_pref", enabled=enabled)
        if enabled:
            if self._start_tray(reason="setting").get("started"):
                self.toast("已启用：关闭窗口时最小化到托盘，从托盘菜单退出。")
            return
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception as exc:  # noqa: BLE001
                self.mark("tray_stop_error", error=f"{type(exc).__name__}: {exc}")
            self.tray = None
        self.toast("已关闭托盘：关闭窗口即退出。")

    def _hide_to_tray(self) -> None:
        self.mark("close_to_tray")
        try:
            self.tray.hide()
        except Exception as exc:  # noqa: BLE001 - 隐藏失败退回正常退出
            self.mark("tray_hide_error", error=f"{type(exc).__name__}: {exc}")
            self.tray = None
            self.save_settings()
            self.page.run_task(self._destroy_window)

    # ── 标记（证据脚本读取）────────────────────────────────────────────
    def mark(self, event: str, **fields) -> None:
        payload = {
            "event": event,
            "ts": time.time(),
            "mono": time.monotonic(),
            "pid": os.getpid(),
            "dpi_aware": self.dpi_aware,
        }
        payload.update(fields)
        line = json.dumps(payload, ensure_ascii=False)
        if self._marker_path is not None:
            try:
                self._marker_path.parent.mkdir(parents=True, exist_ok=True)
                with self._marker_path.open("a", encoding="utf-8") as fh:
                    fh.write(line + "\n")
            except OSError:
                pass
        print("P2MARK " + line, flush=True)
        if event in SLOG.LIFECYCLE_EVENTS:
            SLOG.log(event, **fields)

    # ── 外壳 ────────────────────────────────────────────────────────────
    def boot(self) -> None:
        self.mark("process_start", title=APP_TITLE, argv=sys.argv[1:])
        self.rebuild_shell()
        SHELL.install_hotkeys(self)
        cycle_count = _env_int("P2_THEME_CYCLES", 0)
        if cycle_count > 0:
            self.page.run_task(self._theme_cycles, cycle_count)

    # ── 设计像素 / 断点 ────────────────────────────────────────────────
    def _design_width(self) -> float:
        """当前内容宽换算回设计像素（1240 基准）；<720 收 56 图标条。"""
        width = 0.0
        try:
            width = float(self.page.width or 0)
        except (TypeError, ValueError):
            width = 0.0
        if width <= 0:
            width = float(self.window_w or 0)
        return width / max(self.t.k, 1e-6)

    def _sidebar_compact(self) -> bool:
        return self._design_width() < BREAK["rail"]

    def _sidebar_short(self) -> bool:
        """设计高 < SIDEBAR_SCROLL_H → 导航列常显滚动条（批 115 P1-12）。

        1160×780 / 1000×700（单篇文章展开时更甚）导航内容高于可视区；AUTO 只在
        滚动瞬间显示滚动条，评审看到的是「系统/设置/帮助被裁且无提示」。
        """
        height = float(self.window_h or 0)
        if height <= 0:
            return False
        return height / max(self.t.k, 1e-6) < SIDEBAR_SCROLL_H

    def _content_padding(self) -> ft.Padding:
        """内容面板右缘 gutter（批 115 P2-11）：统一 10 设计像素。

        面板右上 10px 圆角此前贴着窗口右缘被裁；留出与圆角等宽的纸色边，
        1160 / 1000 两种宽度都能看见圆角，且不改变页面内部布局。
        """
        return ft.Padding(left=0, top=0, right=self.t.px(CONTENT_GUTTER), bottom=0)

    def _page_label(self, key: str) -> str:
        for entry in IA.nav_parent_entries():
            if entry["key"] == key:
                return str(entry["label"])
        return APP_TITLE

    # ── 工具栏（52 高，横跨全宽）───────────────────────────────────────
    def _toolbar_spec(self):
        page = self.pages.get(self.current_page_key)
        labels = IA.route_labels(self.current_route or self.current_page_key)
        base = getattr(page, "TOOLBAR_TITLE", "") or labels["page_label"]
        title = base
        default_view = IA.page_defaults().get(labels["page"], "")
        # 二级视图页顶栏同时给出父页与子项，避免「只有子项」找不到归属。
        # 整期装配（D1-115-26）没有总览屏，默认步也必须带步骤名：整期装配 · 检查tex信息。
        # 引用库（D1-115-31/32）同理：工具栏标题 = 引用库 · <叶名>，默认叶概览也要带。
        if labels["view"] and (labels["view"] != default_view
                               or labels["page"] == "issue"
                               or labels["page"] == "bib"):
            title = f"{base} · {labels['view_label']}"
        meta = ""
        reader = getattr(page, "toolbar_meta", None)
        if callable(reader):
            try:
                meta = str(reader() or "")
            except Exception as exc:  # noqa: BLE001 - 页头 meta 失败不得拖垮外壳
                self.mark("toolbar_meta_error", page=self.current_page_key,
                          error=f"{type(exc).__name__}: {exc}")
        if not meta:
            meta = "引擎就绪 · 本地处理" if self.engine_status.ok else "引擎不可用"
        action = None
        reader = getattr(page, "toolbar_action", None)
        if callable(reader):
            try:
                action = reader()
            except Exception as exc:  # noqa: BLE001
                self.mark("toolbar_action_error", page=self.current_page_key,
                          error=f"{type(exc).__name__}: {exc}")
        return title, meta, action

    def _ensure_toolbar_parts(self) -> None:
        """顶部栏控件只建一次：导航只改文案/动作，避免每次重建 TextField（perf 回归）。"""
        if getattr(self, "_toolbar_row", None) is not None:
            return
        t = self.t
        self._toolbar_title = C.text("", t, role="page-title")
        # 批 115 P1-2（toolbar 部分）：顶栏不再显示页面标题文字——否则与页面内
        # h1 / 面包屑叠成三层同名。对象仍保留并继续被复用/改样式（有回归测试盯
        # 复用），只是 visible=False 不参与布局；左侧只留 meta。
        self._toolbar_title.visible = False
        self._toolbar_meta = C.text("", t, role="meta", color=t.palette.text_muted)
        # 批 114：搜索输入不再铺灰（surface_2），改为纸色底 + 发丝描边 + 放大镜。
        self._toolbar_search = C.search_field(
            t, value=str(getattr(self, "_search_query", "") or ""),
            hint_text="搜索页面、命令或最近记录",
            width=t.px(236),
            on_submit=self._on_search_submit,
            on_change=self._on_search_change,
        )
        self._toolbar_search.on_focus = lambda e: self._set_search_focus(True)
        self._toolbar_search.on_blur = lambda e: self._set_search_focus(False)
        # 图标按钮与搜索框同高，工具栏不出现 26 vs 28 的 2px 高差（用户 m02816）。
        self._toolbar_menu = C.icon_button("MENU", "收起 / 展开侧栏", self.toggle_sidebar, t,
                                           color=t.palette.text_muted, height=t.control_h())
        self._toolbar_tune = C.icon_button("TUNE", "外观与缩放",
                                           lambda e: self.goto("settings"), t,
                                           color=t.palette.text_muted, height=t.control_h())
        self._toolbar_action_slot = ft.Container()
        self._toolbar_action_key = None
        self._toolbar_action_btn = None
        # 用户 m02855：搜索框 + 右侧「外观」图标一起放进白色圆角胶囊，
        # 在 sidebar 灰工具栏上也是一块完整的白卡搜索区（搜索框本身不再描边）。
        self._toolbar_search_card = ft.Container(
            height=t.px(32),
            bgcolor=t.palette.surface,
            border=C.box(t),
            border_radius=t.radius("pill"),
            padding=C._pad(t, 12, 0, 4, 0),
            content=ft.Row(
                spacing=t.sp("half"), vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[self._toolbar_search, self._toolbar_tune]),
        )
        self._toolbar_row = ft.Row(
            spacing=t.sp("1"), vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[self._toolbar_menu, self._toolbar_title, self._toolbar_meta,
                      ft.Container(expand=True), self._toolbar_search_card,
                      self._toolbar_action_slot])
        self._toolbar_tokens = t
        self.toolbar_search = self._toolbar_search

    def _apply_toolbar_theme(self) -> None:
        """Tokens 变了（换主题/缩放/DPI）时只改样式，不重建控件。"""
        t = self.t
        title_size, title_weight = t.text_role("page-title")
        meta_size, meta_weight = t.text_role("meta")
        self._toolbar_title.size = t.font(title_size)
        self._toolbar_title.weight = C._w(t, title_weight)
        self._toolbar_title.color = t.palette.text
        self._toolbar_meta.size = t.font(meta_size)
        self._toolbar_meta.weight = C._w(t, meta_weight)
        self._toolbar_meta.color = t.palette.text_muted
        search = self._toolbar_search
        search.width = t.px(236)
        search.height = t.control_h()
        search.text_size = t.font("body")
        search.filled = False
        search.fill_color = None
        search.bgcolor = t.palette.surface
        # 描边交给外层白卡胶囊，输入框本身透明无框（用户 m02855）。
        search.border = None
        search.content_padding = C._pad(t, 8, 4, 8, 4)
        search.hint_style = C.tstyle(t, size=t.font("body"), color=t.palette.text_faint)
        search.text_style = C.tstyle(t, size=t.font("body"), color=t.palette.text)
        card = self._toolbar_search_card
        card.height = t.px(32)
        card.bgcolor = t.palette.surface
        card.border = C.box(t, color=(t.palette.accent if getattr(self, "_search_focus", False)
                                      else t.palette.border))
        card.border_radius = t.radius("pill")
        card.padding = C._pad(t, 12, 0, 4, 0)
        card.content.spacing = t.sp("half")
        self._toolbar_menu.icon_color = t.palette.text_muted
        self._toolbar_tune.icon_color = t.palette.text_muted
        self._toolbar_menu.height = t.control_h()
        self._toolbar_tune.height = t.control_h()
        self._toolbar_row.spacing = t.sp("1")

    def _toolbar_content(self) -> ft.Control:
        t = self.t
        title, meta, action = self._toolbar_spec()
        self._ensure_toolbar_parts()
        self._apply_toolbar_theme()
        self._toolbar_title.value = title
        self._toolbar_meta.value = meta
        if action:
            label, icon, handler = action
            key = (label, icon)
            fresh = self._toolbar_tokens is not t
            if key != self._toolbar_action_key or self._toolbar_action_btn is None or fresh:
                btn = C.primary_button(label, handler, t, icon=icon)
                self._toolbar_action_btn = btn
                self._toolbar_action_key = key
                self._toolbar_action_slot.content = btn
            else:
                self._toolbar_action_btn.on_click = handler
        else:
            self._toolbar_action_slot.content = None
            self._toolbar_action_key = None
            self._toolbar_action_btn = None
        self._toolbar_tokens = t
        self.toolbar_search = self._toolbar_search
        return self._toolbar_row

    def _toolbar(self) -> ft.Container:
        t = self.t
        self.toolbar = ft.Container(
            height=t.px(TOOLBAR_H), bgcolor=t.palette.sidebar,
            padding=C._pad(t, 12, 0, 12, 0), content=self._toolbar_content(),
        )
        return self.toolbar

    def _sync_toolbar(self) -> None:
        toolbar = getattr(self, "toolbar", None)
        if toolbar is not None:
            toolbar.content = self._toolbar_content()

    # ── 顶栏搜索：真实索引（页面 / 命令 / 最近记录）─────────────────────
    # 旧实现只存字符串 + 6 个页面别名 = 用户 m02696 说的「假搜索」。现在：
    # · 数据源见 ui/search_index.py（页面、命令、recent.* 路径、notes_repo）；
    # · 输入即时过滤并展示可点结果，Enter 执行第一条，↑↓ 由全局热键前置处理；
    # · 结果是真动作（goto / open_bib_view / issue step / 主题 / 引擎 / 文件记录），
    #   不存在「点一下只弹提示」的假结果。
    def _set_search_focus(self, value: bool) -> None:
        self._search_focus = bool(value)
        # 搜索胶囊是唯一描边层：聚焦时描边换成 accent，失焦恢复发丝边。
        card = getattr(self, "_toolbar_search_card", None)
        if card is None:
            return
        card.border = C.box(self.t, color=(self.t.palette.accent if value
                                           else self.t.palette.border))
        try:
            card.update()
        except Exception:  # noqa: BLE001
            pass

    def open_search_palette(self) -> None:
        self._search_suggestions_open = True
        self._set_search_focus(True)
        self._refresh_search_panel()
        self.page.run_task(functools.partial(
            _run_focus_safely, self, self._toolbar_search, "search"))

    def _search_entries(self) -> list:
        store = getattr(self, "store", None)
        data = getattr(store, "data", None)
        data = data if isinstance(data, dict) else {}
        # 批 115 D1-115-31/32：搜索用 IA 的 10 条路由标签（概览 / AI 辅助处理 Bib），
        # 不再借 pages.BibPage.VIEWS（它仍写着旧名「规范化」，且页内顺序不同）。
        bib_views = [(str(view["key"]), str(view["label"]))
                     for view in IA.route_views("bib")]
        issue_steps = [(step.get("key"), step.get("title"))
                       for step in (getattr(P.IssuePage, "STEPS", []) or [])]
        return SI.build_index(
            nav_tree=IA.NAV_TREE, bib_views=bib_views, issue_steps=issue_steps,
            recent=data.get("recent"), paths=data.get("paths"),
        )

    def _search_matches_now(self, query: str | None = None) -> list:
        text = (self._search_query if query is None else str(query or "")).strip()
        if not text:
            return []
        try:
            return SI.match_entries(self._search_entries(), text, limit=SI.DEFAULT_LIMIT)
        except Exception as exc:  # noqa: BLE001 索引坏掉不能拖垮顶栏
            self.mark("search_index_error", error=f"{type(exc).__name__}: {exc}")
            return []

    def _update_search_slot(self, slot=None) -> None:
        slot = slot if slot is not None else getattr(self, "_search_slot", None)
        if slot is None:
            return
        try:
            slot.update()
        except Exception:  # noqa: BLE001 构建期/未挂载
            pass

    def _search_panel_content(self, query: str, matches: list) -> ft.Column:
        t, p = self.t, self.t.palette
        icons = {"page": "APPS", "command": "BOLT", "recent": "HISTORY",
                 "path": "FOLDER_OPEN"}
        rows: list = []
        for index, entry in enumerate(matches):
            selected = index == getattr(self, "_search_selected", 0)
            rows.append(ft.Container(
                padding=C._pad(t, 8, 6, 8, 6),
                border_radius=t.radius("sm"),
                bgcolor=p.sel_tint if selected else None,
                on_click=lambda e, item=entry: self._run_search_entry(item),
                content=ft.Row(spacing=t.sp("1"),
                               vertical_alignment=ft.CrossAxisAlignment.CENTER,
                               controls=[
                    ft.Icon(C.ic(icons.get(entry.kind, "SEARCH"), "CIRCLE"),
                            size=t.px(14), color=p.text_muted),
                    ft.Column(spacing=0, expand=True, controls=[
                        C.text(entry.label, t, "small", p.text, max_lines=1,
                               overflow=ft.TextOverflow.ELLIPSIS),
                        *([C.text(entry.detail, t, "caption", p.text_faint, max_lines=1,
                                  overflow=ft.TextOverflow.ELLIPSIS)]
                          if entry.detail else []),
                    ]),
                    C.text(SI.KIND_LABELS.get(entry.kind, ""), t, "caption", p.text_faint),
                ]),
            ))
        title = f"搜索「{query}」" if query else "快捷建议"
        header = ft.Row(spacing=t.sp("1"), controls=[
            C.text(title, t, "caption", p.text_muted),
            ft.Container(expand=True),
            C.text(f"{len(matches)} 条", t, "caption", p.text_faint),
        ])
        body: list = rows or [C.text("没有匹配的页面、命令或最近记录。", t, "small", p.text_muted)]
        return ft.Column(spacing=t.px(2), controls=[
            header, *body, C.text(SI.SOURCE_NOTE, t, "caption", p.text_faint),
        ])

    def _refresh_search_panel(self) -> None:
        slot = getattr(self, "_search_slot", None)
        if slot is None:
            return
        query = str(getattr(self, "_search_query", "") or "").strip()
        if not query and not self._search_suggestions_open:
            self._search_matches = []
            self._search_selected = 0
            slot.visible = False
            slot.content = None
            self._update_search_slot(slot)
            return
        if query:
            matches = self._search_matches_now(query)
        else:
            matches = [entry for entry in self._search_entries()
                       if entry.kind in ("page", "command", "recent")][:SI.DEFAULT_LIMIT]
        self._search_matches = matches
        if matches:
            self._search_selected = max(0, min(int(getattr(self, "_search_selected", 0) or 0),
                                              len(matches) - 1))
        else:
            self._search_selected = 0
        slot.content = self._search_panel_content(query, matches)
        slot.visible = True
        self._update_search_slot(slot)

    def _on_search_change(self, e) -> None:
        # F2：导航/重建后保留搜索词；批 114：即时过滤 + 结果显示（不再只是存字符串）。
        self._search_query = str(getattr(e.control, "value", "") or "")
        self._search_selected = 0
        self._refresh_search_panel()

    def _on_search_submit(self, e) -> None:
        query = str(getattr(e.control, "value", "") or "").strip()
        self._search_query = str(getattr(e.control, "value", "") or "")
        if not query:
            if not self._search_suggestions_open:
                self._refresh_search_panel()
                return
            matches = self._search_matches
        else:
            matches = self._search_matches_now(query)
        if not matches:
            if query:
                self.toast("没有匹配的页面、命令或最近记录")
                try:
                    self.page.update()
                except Exception:  # noqa: BLE001 构建期
                    pass
            self._refresh_search_panel()
            return
        self._run_search_entry(matches[min(int(getattr(self, "_search_selected", 0) or 0),
                                          len(matches) - 1)])

    def _clear_search(self) -> None:
        self._search_query = ""
        self._search_matches = []
        self._search_selected = 0
        self._search_suggestions_open = False
        search = getattr(self, "_toolbar_search", None)
        if search is not None:
            search.value = ""
            C.sync_clearable(search)     # m03131：程序化清空后收起输入框内 ✕
            try:
                search.update()
            except Exception:  # noqa: BLE001
                pass
        slot = getattr(self, "_search_slot", None)
        if slot is not None:
            slot.visible = False
            slot.content = None
            self._update_search_slot(slot)

    def _run_search_entry(self, entry) -> None:
        """执行一条搜索结果：全部落到真实动作，失败有中文兜底。"""
        action = str(getattr(entry, "action", "") or "")
        label = str(getattr(entry, "label", "") or "")
        self._clear_search()
        try:
            if action.startswith("goto:"):
                route = action.split(":", 1)[1]
                self.navigate(route, source="search")
                self.toast(f"已打开「{IA.route_labels(route)['title']}」")
                return
            elif action.startswith("bib:"):
                self.open_bib_view(action.split(":", 1)[1], source="search")
                self.toast(f"已打开「{label}」")
                return
            elif action.startswith("issue:"):
                step = action.split(":", 1)[1]
                self.navigate(f"issue:{step}", source="search")
                self.toast(f"已打开「{label}」")
                return
            elif action.startswith("open:"):
                path = action.split(":", 1)[1]
                if Path(path).exists():
                    self.open_path(path)
                else:
                    self.toast(f"记录不存在：{path}")
                return
            elif action == "theme.toggle":
                self.set_theme("light" if self.theme == "dark" else "dark")
                return
            elif action in ("theme.light", "theme.dark"):
                self.set_theme(action.split(".", 1)[1])
                return
            elif action == "engine.refresh":
                self.redetect_engine()
                return
            elif action == "run.current":
                SHELL._run_current(self)
                return
            elif action == "stop.current":
                self.stop_run()
                return
            elif action == "new.single":
                self.navigate("single:convert", source="search")
                self.toast("已打开「初排转换」")
                return
            elif action in ("zoom.in", "zoom.out", "zoom.reset"):
                if action == "zoom.reset":
                    target = 1.0
                else:
                    target = round(self.zoom + (0.1 if action == "zoom.in" else -0.1), 2)
                self.set_zoom(target)
                return
        except Exception as exc:  # noqa: BLE001 单条结果打不开不能炸壳
            self.mark("search_error", action=action, error=f"{type(exc).__name__}: {exc}")
            self.toast("这个结果暂时打不开，请改用左侧导航")
            return
        self.toast("这个结果暂时打不开，请改用左侧导航")

    def _search_move(self, delta: int) -> None:
        matches = getattr(self, "_search_matches", []) or []
        if not matches:
            return
        self._search_selected = (int(getattr(self, "_search_selected", 0) or 0) + delta) % len(matches)
        self._refresh_search_panel()

    def search_key_handle(self, event) -> bool:
        """全局热键前置：搜索框聚焦时 ↑↓ 选择并消费 Escape。

        Enter 走 TextField 的 on_submit（Flet 里文本框内的 Enter 不会冒泡成普通键），
        所以这里不重复处理 Enter，避免两条路径各执行一次。
        """
        focused = self._search_focus
        query = str(self._search_query or "").strip()
        if not focused and not query and not self._search_suggestions_open:
            return False
        key = str(getattr(event, "key", "") or "")
        if key in ("Arrow Down", "ArrowDown", "Down", "Arrow Up", "ArrowUp", "Up"):
            if not focused:
                return False
            self._search_move(1 if "Down" in key or key == "Down" else -1)
            return True
        if key == "Escape":
            if query:
                self._clear_search()
            else:
                self._clear_search()
                if focused:
                    self._set_search_focus(False)
                self._focus_after_nav(self.pages[self.current_page_key])
            return True
        return False

    def rebuild_shell(self) -> None:
        self.t = Tokens(self.theme, self.zoom, self.dpi, self.button_palette)
        self._apply_page_theme()  # GUI-10：缩放换了 Tokens → 客户端自绘文本的字号必须同步重放
        self.engine_status = EB.engine_status()
        # 批 114：重启恢复上次路由（last_route，旧配置由 settings_store 迁移而来）。
        page_key, view_key = IA.normalize_route(self._restore_route())
        key = page_key
        self.pages = {cls.key: cls(self) for cls in P.PAGE_CLASSES}
        if key not in self.pages:
            key, view_key = "home", ""
        self.current_page_key = key
        self.current_route = IA.route_string(key, view_key)
        self.nav_open = self._nav_open_for(self.current_route)
        # 惰性构建：启动/换主题/改缩放只建当前页；其余页首次导航时再 build（goto 内兜底）。
        self.pages[key].ensure_built()
        activate = getattr(self.pages[key], "activate", None)
        if view_key and callable(activate):
            try:
                activate(view_key, source="restore")
            except Exception as exc:  # noqa: BLE001 恢复失败回落默认视图
                self.mark("activate_error", page=key, view=view_key,
                          error=f"{type(exc).__name__}: {exc}")
                view_key = IA.page_defaults().get(key, "")
                self.current_route = IA.route_string(key, view_key)
        self._sidebar_compact_cache = None
        self.status_bar = C.StatusBar(self.t)
        self.toast_ctl = C.Toast(self.t)
        self.toolbar = self._toolbar()
        compact = self._sidebar_compact() or not self.sidebar_open
        self.sidebar = ft.Container(
            width=self.t.px(self.t.rail_width if compact else SIDEBAR_W),
            bgcolor=self.t.palette.sidebar, content=self._sidebar_content(),
        )
        self.content = ft.Container(
            expand=True, bgcolor=self.t.palette.surface,
            border_radius=ft.BorderRadius(top_left=self.t.px(10), top_right=self.t.px(10),
                                          bottom_left=0, bottom_right=0),
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS, content=self.pages[key].root,
        )
        self.toast_slot = ft.Container(
            padding=C._pad(self.t, 24, 12, 24, 0), alignment=ft.Alignment.TOP_CENTER,
            left=0, right=0, top=0, ignore_interactions=True, content=self.toast_ctl.root,
        )
        # 批 114：搜索结果下拉（Overlay 层，位于页面内容之上、toast 之下）。
        self._search_slot = ft.Container(
            visible=False, width=self.t.px(380), top=self.t.px(6), right=self.t.px(12),
            bgcolor=self.t.palette.surface, border=C.box(self.t),
            border_radius=self.t.radius("md"),
            padding=C._pad(self.t, 8, 8, 8, 8),
        )
        self.stage = ft.Stack(expand=True,
                              controls=[self.content, self._search_slot, self.toast_slot])
        body = ft.Container(expand=True, bgcolor=self.t.palette.bg,
                            padding=self._content_padding(),
                            content=self.stage)
        shell = ft.Column(spacing=0, expand=True, controls=[
            self.toolbar,
            ft.Row(spacing=0, expand=True, controls=[self.sidebar, body]),
            self.status_bar.root,
        ])
        self.page.bgcolor = self.t.palette.bg
        self.page.controls.clear()
        self.page.add(shell)
        self.window_w, self.window_h = self._own_size or self._window_size()
        self.page.window.width = self.window_w
        self.page.window.height = self.window_h
        min_w, min_h = self.t.min_window_size
        self.page.window.min_width = min_w
        self.page.window.min_height = min_h
        self.status_bar.set_meta(self._status_meta())
        # Q3（FIX2R2-2）：set_theme 重建换肤时暂缓这次内联整页 patch，发送统一交给
        # _coalesced_update（一次换肤 = 1 次 patch，连点仍在 180ms 内合并）。
        if not getattr(self, "_shell_update_deferred", False):
            self.page.update()
        self.mark("shell_built", page=key, route=self.current_route,
                  theme=self.theme, zoom=self.zoom, dpi=self.dpi, k=self.t.k,
                  zoom_migration=self.zoom_migration or None,
                  sidebar=self.t.px(SIDEBAR_W), toolbar=self.t.px(TOOLBAR_H),
                  content_gutter=self.t.px(CONTENT_GUTTER),
                  nav_scroll=("always" if self._sidebar_short() else "auto"))
        # 族 B：重建后页面是全新实例，必须补 on_show（幂等）：恢复磁盘视图 + 触发数据加载。
        try:
            self.pages[key].on_show()
        except Exception as exc:  # noqa: BLE001
            self.mark("on_show_error", page=key, error=f"{type(exc).__name__}: {exc}")

    # ── 批 114 导航：唯一路由入口 + accordion 侧栏（用户 m03256）────────────
    def _issue_landing_step(self) -> str:
        """整期装配默认步（D1-115-26）：上次步骤 → 页面判定 → 静态兜底。

        只服务裸 `issue` / `issue:overview` 别名；显式 `issue:<step>` 不经过这里，
        因此深链与 P2_ISSUE_STEP 不会被历史记忆覆盖。
        """
        keys = set(IA.issue_step_keys())
        issue_page = getattr(self, "pages", {}).get("issue") \
            if isinstance(getattr(self, "pages", {}), dict) else None
        step = ""
        state = self.store.get("issue_state", {})
        if isinstance(state, dict):
            # D7：重启恢复的旧步（如 compileall）只映射导航，不迁移旧运行结果。
            step = IA.normalize_issue_step(str(state.get("last_step") or ""))
            if step not in keys:
                step = ""
                path = str(self.store.get("recent.issue_dir", "") or "")
                getter = getattr(issue_page, "_issue_dir", None) if issue_page else None
                if not path and callable(getter):
                    try:
                        path = str(getter() or "")
                    except Exception:  # noqa: BLE001 - 页面未构建时取不到期目录不算错
                        path = ""
                # 工作台 schema v1（D1-115-28）：issue_state 直接以期目录为键；
                # 兼容早期草稿的 by_path/paths 包装。
                per_path = state
                nested = state.get("by_path") or state.get("paths")
                if isinstance(nested, dict):
                    per_path = nested
                record = per_path.get(path) if path and isinstance(per_path, dict) else None
                if isinstance(record, dict):
                    step = IA.normalize_issue_step(str(record.get("last_step") or ""))
        if step not in keys:
            # 页面契约（IM-ISSUE 重写后）：同目录上次步 > 首个未完成 > 第 1 步。
            # 新页面叫 _default_view；保留 landing_step/_landing_step 兼容早期草稿。
            resolver = getattr(issue_page, "_default_view", None) if issue_page else None
            if not callable(resolver):
                resolver = getattr(issue_page, "landing_step", None) if issue_page else None
            if not callable(resolver):
                resolver = getattr(issue_page, "_landing_step", None) if issue_page else None
            if callable(resolver):
                try:
                    step = str(resolver() or "")
                except Exception as exc:  # noqa: BLE001 - 判定失败回落静态默认步
                    self.mark("issue_landing_error",
                              error=f"{type(exc).__name__}: {exc}")
                    step = ""
        return step if step in keys else "infocheck"

    def _restore_route(self) -> str:
        raw = self.current_route or str(self.store.get("last_route", "") or "")
        page, view = IA.normalize_route(raw)
        # 旧配置里的 issue / issue:overview 都落到当前工作台的默认步（D1-115-26）。
        if page == "issue" and IA.is_issue_landing_route(raw):
            view = self._issue_landing_step()
        return IA.route_string(page, view)

    def _nav_open_for(self, route: str) -> dict:
        page, view = IA.normalize_route(route)
        return {"page": page, "group": IA.group_of_view(page, view) if view else "",
                "collapsed": False}

    def _nav_default_route(self, page_key: str) -> str:
        """进入父项时的默认视图；单篇固定初排，引用库/整期保留各自记忆。"""
        defaults = IA.page_defaults()
        view = defaults.get(page_key, "")
        if page_key == "single":
            view = "convert"
        elif page_key == "bib":
            saved = str(self.store.get("bib_view", "") or "")
            if saved in {item["key"] for item in IA.nav_views("bib")}:
                view = saved
        elif page_key == "issue":
            # 批 115 D1-115-26：整期装配是单页工作台，默认入口 = 上次步骤（无记录 → 第 1 步）。
            view = self._issue_landing_step()
        return IA.route_string(page_key, view)

    def _route_view(self) -> str:
        return IA.normalize_route(self.current_route)[1]

    def _toggle_nav_page(self, page_key: str) -> None:
        """父行 chevron：只展开/收起，不导航（规格：箭头点击区不触发导航）。"""
        current = dict(self.nav_open or {})
        same = current.get("page") == page_key
        collapsed = bool(current.get("collapsed")) if same else False
        self.nav_open = {
            "page": page_key if not same or collapsed else page_key,
            "group": (current.get("group") or "") if same else self._nav_open_for(
                IA.route_string(page_key, IA.page_defaults().get(page_key, "")))["group"],
            "collapsed": (not collapsed) if same else False,
        }
        if same and not collapsed:
            self.nav_open["collapsed"] = True
        self.store.set("nav_open", dict(self.nav_open))
        sidebar = getattr(self, "sidebar", None)
        if sidebar is not None:
            sidebar.content = self._sidebar_content()
            self.page.update()
        self.mark("nav_toggle", page=page_key, expanded=not self.nav_open["collapsed"])

    # ── 引用库侧栏（批 116 BIB-NAV2，方案 A）─────────────────────────────
    # 侧栏 section 只留一个叶子「引用库」（图标保留 + 待处理徽标）；3 组 9 个
    # 子视图移到 Bib 页内顶部 chip 导航（BIB_INPAGE_GROUPS）。徽标 0/None 隐藏，
    # 数值沿用 set_bib_badge()；settings 仍只走页头齿轮/深链，不占侧栏。
    def _bib_badge_count(self) -> int:
        try:
            value = int(getattr(self, "bib_badge", None))
        except (TypeError, ValueError):
            return 0
        return max(0, value)

    def set_bib_badge(self, count) -> None:
        """侧栏「引用库」徽标：待办冲突数；0/None 隐藏（D1-115-32）。

        BibPage owner 在读到 pending/冲突计数后调用；本批只留接口与测试，不调引擎。
        """
        try:
            value = None if count is None else max(0, int(count))
        except (TypeError, ValueError):
            value = None
        self.bib_badge = value
        self.mark("bib_badge", count=value, visible=bool(value))
        sidebar = getattr(self, "sidebar", None)
        if sidebar is not None:
            sidebar.content = self._sidebar_content()
            try:
                self.page.update()
            except Exception:  # noqa: BLE001 未挂载/测试替身
                pass

    def _bib_sidebar_leaf(self, t, active: bool) -> ft.Control:
        """唯一引用库叶子：无 chevron、无子行；右侧待处理徽标。"""
        leaf = C.nav_parent(
            "LIBRARY_BOOKS_OUTLINED", "引用库", t, active=active,
            expanded=False, has_children=False,
            on_click=lambda e: self.navigate(
                self._nav_default_route("bib"), source="nav"))
        leaf.height = t.px(28)
        count = self._bib_badge_count()
        if count:
            leaf.content.controls.append(C.badge(f"{count:,}", t, tone="neutral"))
        if not getattr(self, "_bib_nav_marked", False):
            # 一次性证据 marker：GUI 冒烟核对「侧栏单叶 / 9 视图在页内 / settings 仅路由」。
            self._bib_nav_marked = True
            groups = IA.group_views("bib")
            self.mark(
                "bib_nav_section", section="引用库", leaf="bib", label="引用库",
                icon="LIBRARY_BOOKS_OUTLINED", badge=count,
                groups=[str(group["key"]) for group in groups],
                leaves=[str(view["key"]) for group in groups for view in group["views"]],
                route_only=[str(view["key"]) for view in IA.nav_views("bib")
                            if view.get("route_only")])
        return leaf

    def _sidebar_content(self) -> ft.Control:
        t = self.t
        compact = self._sidebar_compact() or not self.sidebar_open
        self._sidebar_compact_cache = compact
        items: list = []
        brand_row = ft.Row(spacing=t.sp("1"), vertical_alignment=ft.CrossAxisAlignment.CENTER,
                           controls=[brand.aleph_mark(t, 22)])
        self._sidebar_engine_slot = None
        if not compact:
            brand_row.controls.append(C.text("编辑部工具箱", t, role="section"))
        items.append(ft.Container(padding=C._pad(t, 16, 8, 16, 4), content=brand_row))

        active_page = self.current_page_key or "home"

        nav_items: list = []
        for section in IA.NAV_TREE:
            bib_section = any(str(entry.get("key")) == "bib"
                              for entry in section["entries"])
            # 批 116 BIB-NAV2：引用库 section 只渲染一个叶子，caption 与之同名会重复，
            # 因此该 section 不再画组标签；工作区/系统 caption 不变。
            if not compact and not bib_section:
                nav_items.append(C.nav_group_label(section["group"], t))
            for entry in section["entries"]:
                key = str(entry["key"])
                active = key == active_page
                if compact:
                    nav_items.append(C.nav_item(
                        str(entry["icon"]), str(entry["label"]), t, active=active,
                        compact=True, on_click=lambda e, k=key: self.goto(k)))
                    continue
                if key == "bib":
                    # 批 116 BIB-NAV2 / 方案 A：3 组 9 视图已移入 Bib 页内顶部
                    # chip 导航；侧栏只留一个叶子，任何 bib:* 路由都选中。
                    nav_items.append(self._bib_sidebar_leaf(t, active))
                    continue
                # 批 116 NAV-B（方案 B）：侧栏只放目的地，工作区/系统一律叶子，
                # 无 chevron、无子行。单篇仅保留初排入口，旧 proofcheck 路由兼容回落，
                # 整期的 6 个页签在页内 chip；点击单篇沿用上次视图。
                leaf = C.nav_parent(
                    str(entry["icon"]), str(entry["label"]), t, active=active,
                    expanded=False, has_children=False,
                    on_click=lambda e, k=key: self.navigate(
                        self._nav_default_route(k), source="nav"))
                if key in ("settings", "help"):
                    leaf.height = t.px(26)  # 系统两行收紧，780 高不再压到主题开关
                else:
                    leaf.height = t.px(28)  # 整期行高固定（批 120 B-353 去进度徽标）
                nav_items.append(leaf)

        # 导航超高时内部滚动；批 118 P1-1：统一用常显细条（Scrollbar 配置对象，
        # 无溢出时 Flet 不画条）。右侧留 6px，细条不压导航行；compact 图标条
        # 宽度宝贵，不留白。
        nav_scroll = C.scrollbar(t)
        items.append(ft.Container(
            expand=True, clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
            padding=C._pad(t, 0, 0, 0 if compact else C.SCROLLBAR_THICKNESS, 0),
            content=ft.Column(spacing=0, expand=True, scroll=nav_scroll,
                              controls=nav_items)))
        if compact:
            self._theme_row = None
            items.append(ft.Container(padding=C._pad(t, 15, 4, 15, 4), content=C.icon_button(
                "DARK_MODE", "切换深浅色", lambda e: self.set_theme(
                    "light" if self.theme == "dark" else "dark"), t,
                color=t.palette.text_muted)))
        else:
            self.theme_switch = C.switch(
                t, value=self.theme == "dark", on_change=self.on_theme_switch)
            # 批 116 NAV-B+：留住主题行，切换时原位重建开关（见 _rebuild_theme_switch）。
            self._theme_row = ft.Row(spacing=t.sp("1"), controls=[
                ft.Icon(C.ic("DARK_MODE"), size=t.px(16), color=t.palette.text_muted),
                C.text("深色模式", t, "small", t.palette.text_muted),
                ft.Container(expand=True),
                self.theme_switch,
            ])
            items.append(ft.Container(
                padding=C._pad(t, 16, 2, 16, 2),
                content=self._theme_row,
            ))
            items.append(C.divider(t))
            self._sidebar_engine_slot = ft.Container(
                padding=C._pad(t, 16, 8, 16, 10),
                content=self._sidebar_engine_summary(),
            )
            items.append(self._sidebar_engine_slot)
        return ft.Column(spacing=0, expand=True, controls=items)

    def _sidebar_engine_summary(self) -> ft.Column:
        t = self.t
        ok = self.engine_status.ok
        version = self._version_info.get("engine_version") or self.app_version
        return ft.Column(spacing=t.sp("xs"), controls=[
            ft.Row(spacing=t.sp("half"), controls=[
                C.status_dot("ok" if ok else "error", t),
                C.text(f"引擎 {version} · " + ("就绪" if ok else "不可用"),
                       t, "caption", t.palette.text_muted),
            ]),
            C.text(f"本地运行 · {self.app_version}", t, "caption", t.palette.text_faint),
        ])

    def toggle_sidebar(self, e=None) -> None:
        self.sidebar_open = not self.sidebar_open
        self._rebuild_sidebar()
        self.mark("sidebar_toggled", open=self.sidebar_open,
                  compact=self._sidebar_compact())

    def _rebuild_sidebar(self) -> None:
        sidebar = getattr(self, "sidebar", None)
        if sidebar is None:
            return
        compact = self._sidebar_compact() or not self.sidebar_open
        sidebar.width = self.t.px(self.t.rail_width if compact else SIDEBAR_W)
        sidebar.content = self._sidebar_content()
        self._sync_toolbar()
        self.page.update()

    # ── 整页更新合并（FIX-20261112 Q3）──────────────────────────────────
    def _coalesced_update(self, *, after=None) -> None:
        """把整页 `page.update()` 合并到 `_PAGE_UPDATE_COALESCE_S` 窗口内发一次。

        E7 复现：快速切页/切主题时每次同步整页 patch（480+ 控件）会让客户端排队
        重连、白屏后不恢复。状态变更（navigate/换肤）仍同步完成；这里只合并「发送」
        这一步。`after` 是必须排在 patch 之后的动作（如导航后聚焦），多次排队时
        以最后一次为准，避免焦点停在已被替换掉的视图控件上。

        没有 `run_task` 的假 page（单测/未挂载）退回同步 update，行为与旧版一致。
        """
        # Q3（FIX-20261112）：发送只由 _flush_page_update() 负责。若不在本事件里
        # 声明「已更新」，框架 after_event 会再从事件控件上溯到 Page 补一次整页
        # patch —— 切页/换肤因此每次实发 2 次（第二次还可能撞上刚聚焦的输入框）。
        if not C.mark_event_updated("coalesced_page_update"):
            self.mark("page_update_suppress_error",
                      error=str(C.AUTO_UPDATE_MARKS.get("last_error", "")))
        if after is not None:
            self._update_after = after
        if getattr(self, "_update_scheduled", False):
            return
        self._update_scheduled = True
        runner = getattr(self.page, "run_task", None)
        if not callable(runner):
            self._flush_page_update()
            return
        try:
            runner(self._flush_page_update_async)
        except Exception as exc:  # noqa: BLE001 未启动/假壳：退回同步发送
            self.mark("page_update_schedule_error",
                      error=f"{type(exc).__name__}: {exc}")
            self._flush_page_update()

    def _send_nav_update(self, *, after=None) -> None:
        """导航发送：空闲时立刻发（缩短「切页后到焦点就位」的空窗），连击时才合并。

        FIX2R2-3 K7：原来所有导航都等 180ms 合并窗口才发 patch，焦点又要等 patch
        之后才设置，切页后马上键入的前 1–2 键会落在空窗里丢掉。这里空闲时立即发送；
        距上次发送不足一个合并窗口（连击/快速切页）则并入 _coalesced_update，
        既保证「单次切页 = 1 次整页 patch」，也保证「连点 3 次 ≤ 2 次」。
        """
        if getattr(self, "_update_scheduled", False):
            self._coalesced_update(after=after)
            return
        last = getattr(self, "_page_update_sent_at", 0.0)
        if last and (time.monotonic() - last) < _PAGE_UPDATE_COALESCE_S:
            self._coalesced_update(after=after)
            return
        if after is not None:
            self._update_after = after
        if not C.mark_event_updated("nav_page_update"):
            self.mark("page_update_suppress_error",
                      error=str(C.AUTO_UPDATE_MARKS.get("last_error", "")))
        self._flush_page_update()

    async def _flush_page_update_async(self) -> None:
        await asyncio.sleep(_PAGE_UPDATE_COALESCE_S)
        self._flush_page_update()

    def _flush_page_update(self) -> None:
        self._update_scheduled = False
        after, self._update_after = getattr(self, "_update_after", None), None
        self._page_update_sent_at = time.monotonic()
        try:
            self.page.update()
        except Exception as exc:  # noqa: BLE001 窗口已销毁/控件未挂载
            self.mark("page_update_error", error=f"{type(exc).__name__}: {exc}")
        if after is not None:
            try:
                after()
            except Exception as exc:  # noqa: BLE001 聚焦等后置动作失败不得炸壳
                self.mark("page_update_after_error",
                          error=f"{type(exc).__name__}: {exc}")

    def navigate(self, route: str, *, source: str = "nav") -> None:
        """唯一路由入口：旧 `single:proofcheck` 兼容归一；整期/引用库详情按原路由激活。

        - 无冒号的 route 走页面默认视图；非法 route 回落工作台（不静默丢用户）。
        - 同一页面内切换二级视图也要 activate + 重建侧栏（展开态/高亮随 route 变）。
        """
        raw_route = str(route or "")
        page_key, view_key = IA.normalize_route(raw_route)
        # 批 115 D1-115-26：issue / issue:overview 只是别名，运行期落到默认步；
        # 静态 normalize 的 infocheck 仅是无 store/无页面时的兜底。
        if page_key == "issue" and IA.is_issue_landing_route(raw_route):
            view_key = self._issue_landing_step()
            self.mark("issue_alias", route=raw_route, step=view_key, source=source)
        route_str = IA.route_string(page_key, view_key)
        if page_key not in getattr(self, "pages", {}):
            return
        same_page = page_key == self.current_page_key
        toast = getattr(self, "toast_ctl", None)
        if isinstance(toast, C.Toast):
            toast.dismiss()
        t0 = time.monotonic()
        self.current_page_key = page_key
        self.current_route = route_str
        self.nav_open = self._nav_open_for(route_str)
        self.store.set("last_route", route_str)
        self.store.set("last_page", page_key)
        self.store.set("nav_open", dict(self.nav_open))
        page = self.pages[page_key]
        root = page.ensure_built()
        activate = getattr(page, "activate", None)
        if callable(activate):
            try:
                activate(view_key, source=source)
            except Exception as exc:  # noqa: BLE001 单页激活失败不得炸壳
                self.mark("activate_error", page=page_key, view=view_key,
                          error=f"{type(exc).__name__}: {exc}")
        content = getattr(self, "content", None)
        if content is not None and content.content is not root:
            content.content = root
        sidebar = getattr(self, "sidebar", None)
        if sidebar is not None:
            sidebar.content = self._sidebar_content()
        self._sync_toolbar()
        # P08 R03：焦点必须排在 content 换完的 patch 之后；Q3 把整页 patch 合并后，
        # 焦点回调跟着同一窗口发送（最后一次导航的目标页生效）。
        # FIX2R2-3 K7：先给落点字段打 autofocus，让客户端在重建这次 patch 时直接聚焦，
        # 不必等 focus 往返；after 里再显式 focus 一次作为兜底。
        focus_target = self._prepare_nav_focus(page)
        self._send_nav_update(
            after=lambda: self._focus_after_nav(page, target=focus_target))
        elapsed_ms = round((time.monotonic() - t0) * 1000, 1)
        if not same_page:
            self.page_switches.append(elapsed_ms)
            try:
                page.on_show()
            except Exception as exc:  # noqa: BLE001
                self.mark("on_show_error", page=page_key,
                          error=f"{type(exc).__name__}: {exc}")
        self.mark("nav_change", route=route_str, page=page_key, view=view_key,
                  source=source, switch_ms=elapsed_ms,
                  switch_avg_ms=round(sum(self.page_switches) / len(self.page_switches), 1)
                  if self.page_switches else None)

    def _prepare_nav_focus(self, page):
        """导航 patch 之前确定聚焦落点并打 autofocus。

        FIX2R2-3 K7：切页后立即键入的前 1–2 键原来会丢——立即发送的整页 patch 让客户端
        重建输入框，而 focus 是一次额外往返，落在重建完成之前会被丢弃。给落点字段设置
        autofocus 后，客户端在重建（挂载）该框时就聚焦，键入窗口从「往返之后」提前到
        「重建完成即聚焦」。冷页面控件此刻还没挂载，`focus_after_nav()` 会返回 None，
        这里退回到 `fields` 插入序取第一个可聚焦控件（与基类策略一致）。
        """
        target = None
        # K7：页面可给出比 `fields` 插入序更合适的导航落点（如源稿件优先于「卷」）；
        # 该方法允许返回尚未挂载的控件，供 autofocus 在本次整页 patch 中预聚焦。
        nav_target = getattr(page, "nav_focus_target", None)
        if callable(nav_target):
            try:
                # 页面显式返回 None 表示当前没有可见的输入目标。
                target = nav_target()
                if target is None:
                    return None
            except Exception as exc:  # noqa: BLE001
                self.mark("nav_focus_target_error", page=getattr(page, "key", ""),
                          error=f"{type(exc).__name__}: {exc}")
        hook = getattr(page, "focus_after_nav", None)
        if target is None and callable(hook):
            try:
                target = hook()
            except Exception as exc:  # noqa: BLE001 页面自己的聚焦策略失败不得炸导航
                self.mark("focus_after_nav_error", page=getattr(page, "key", ""),
                          error=f"{type(exc).__name__}: {exc}")
        if target is None:
            fields = getattr(page, "fields", None) or {}
            try:
                for ref in fields.values():
                    control = ref[0] if ref else None
                    if control is not None and callable(getattr(control, "focus", None)):
                        target = control
                        break
            except Exception:  # noqa: BLE001 字段残缺时退回「不预聚焦」
                target = None
        if target is None:
            return None
        try:
            target.autofocus = True
        except Exception as exc:  # noqa: BLE001 属性不可写时 only 走显式 focus
            self.mark("nav_autofocus_error", page=getattr(page, "key", ""),
                      error=f"{type(exc).__name__}: {exc}")
        return target

    async def _release_nav_autofocus(self, target) -> None:
        """焦点落定后清掉 autofocus，避免后续整页重建再次抢焦点。"""
        await asyncio.sleep(0.6)
        try:
            target.autofocus = False
        except Exception:  # noqa: BLE001 控件已销毁时忽略
            pass

    def _focus_after_nav(self, page, *, target=None) -> None:
        """R03：`BasePage.focus_after_nav()` 返回控件时在导航后聚焦它。

        Flet 1.0.5 的 `Control.focus()` 是 async，必须经 `page.run_task` 调度；
        返回 None（默认实现）表示该页不需要改焦点，直接不动。
        """
        if target is None:
            if callable(getattr(page, "nav_focus_target", None)):
                return  # 尊重页面在 patch 前给出的无焦点决定
            hook = getattr(page, "focus_after_nav", None)
            if not callable(hook):
                return
            try:
                target = hook()
            except Exception as exc:  # noqa: BLE001 页面自己的聚焦策略失败不得炸导航
                self.mark("focus_after_nav_error", page=getattr(page, "key", ""),
                          error=f"{type(exc).__name__}: {exc}")
                return
        if target is None:
            return
        page_key = getattr(page, "key", "")
        try:
            # FIX2R2-4 F2-12：focus 协程里的异常不能只靠 Flet 的 future 回调打印；
            # 统一在 _focus_target_safely 里捕获并落 marker，避免断线后仍留下未处理异常。
            self.page.run_task(functools.partial(_run_focus_safely, self, target, page_key))
            self.mark("nav_focus", page=page_key)
        except Exception as exc:  # noqa: BLE001 未挂载/已销毁控件
            self.mark("focus_error", page=page_key,
                      error=f"{type(exc).__name__}: {exc}")
            return
        try:
            self.page.run_task(self._release_nav_autofocus, target)
        except Exception:  # noqa: BLE001 释放失败不影响焦点已落下
            pass

    async def _focus_target_safely(self, target, page_key: str = "") -> None:
        await _run_focus_safely(self, target, page_key)

    def goto(self, key: str) -> None:
        """兼容旧调用：`goto("bib")` = 去该页默认路由；带冒号时等价 navigate。"""
        if ":" in str(key or ""):
            self.navigate(key, source="goto")
            return
        if key not in self.pages:
            return
        if key == self.current_page_key and self.page is not None:
            return
        self.navigate(self._nav_default_route(key), source="goto")

    def open_bib_view(self, view: str, *, source: str = "nav") -> None:
        """跨页入口：去「引用库」并切到指定视图（source=single 表示从单篇页跳来）。

        批 114 起与导航共用 `navigate`：同页/跨页都会真正激活该视图，不会早退。
        """
        self.navigate(f"bib:{view}", source=source)

    def _status_meta(self) -> str:
        """状态栏右侧只留一句人话：不写 DPI / Flet 版本 / 缩放等实现细节。"""
        version = str(getattr(self, "app_version", "") or "")
        if not version:
            return "本地运行"
        return f"本地运行 · {version if version.startswith('v') else 'v' + version}"

    # ── 主题 / 缩放 / 设置 ──────────────────────────────────────────────
    def on_theme_switch(self, e) -> None:
        target = "dark" if e.control.value else "light"
        if target == self.theme:
            return  # 侧栏重建会重放一次 Switch 的初始值，忽略回声，避免启动即被翻面
        self.set_theme(target)

    def set_theme(self, theme: str) -> None:
        if self.running:
            self.toast("任务运行中不能切换主题")
            return
        if theme not in ("light", "dark") or theme == self.theme:
            return
        t0 = time.perf_counter()
        old = self.t
        built = bool(self.page.controls)
        mode = "retint" if built else "rebuild"
        self.mark("theme_begin", theme=theme, mode=mode)
        self.theme = theme
        self.store.set("theme", theme)
        self.t = Tokens(theme, self.zoom, self.dpi, getattr(self, "button_palette", "c"))
        self.page.theme_mode = ft.ThemeMode.DARK if theme == "dark" else ft.ThemeMode.LIGHT
        retinted = 0
        rebuilt = False
        if built:
            try:
                retinted = self._retint_shell(old)
            except Exception as exc:  # noqa: BLE001 - 换肤失败退回重建，不能停在半套皮肤
                mode = "rebuild"
                rebuilt = True
                self.mark("theme_retint_fallback", theme=theme,
                          error=f"{type(exc).__name__}: {exc}")
                self._rebuild_shell_deferred()
        else:
            rebuilt = True
            self._rebuild_shell_deferred()
        # 审计 §2.4 gap3：热切换走 retint、不重建控件，但 page.theme/dark_theme 还是
        # 上一个 Tokens 的投影。这里按当前色板重放一遍（幂等；rebuild 分支已跑过），
        # Switch/Slider/Radio 的控件主题才会随皮肤一起换。
        self._apply_page_theme()
        self.page.bgcolor = self.t.palette.bg
        self.status_bar.set_meta(self._status_meta())
        if rebuilt:
            # Q3（FIX2R2-2）：rebuild_shell 的内联发送已暂缓（_rebuild_shell_deferred），
            # 下面这次合并发送就是本次换肤唯一的整页 patch（F2-9：换肤 = 1 次）。
            self.mark("theme_rebuild_deferred", mode=mode)
        self._coalesced_update()
        # 批 129：浮层对话框活在 Flet 的 page._dialogs 子树，不在 page.controls，
        # 上面那次整页合并 patch（F2-9 的主树唯一一次）送不到它。retint 已把颜色
        # 属性原地改写，这里必须为打开的每个对话框再发一次显式子树补丁，否则
        # 真机上浅→深后对话框文字仍是深色、压在深底上不可读。无对话框则零补丁。
        for dialog in list(C._open_dialogs):
            try:
                self.page.update(dialog)
            except Exception as exc:  # noqa: BLE001 单个浮层失败不拖垮整次换肤
                self.mark("dialog_update_error", error=f"{type(exc).__name__}: {exc}")
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        self.mark("theme_changed", theme=theme, mode=mode, duration_ms=elapsed_ms,
                  retinted=retinted)
        self.apply_titlebar()
        if self.persist():
            self.toast("已切换到" + ("深色" if theme == "dark" else "浅色") + "模式")

    def _rebuild_shell_deferred(self) -> None:
        """Q3（FIX2R2-2）：重建外壳时暂缓内联整页 patch，统一交给合并发送器。"""
        self._shell_update_deferred = True
        try:
            self.rebuild_shell()
        finally:
            self._shell_update_deferred = False

    # ── 换肤不重建（批 112 S2 · GUI-03）────────────────────────────────
    def _retint_shell(self, old: Tokens) -> int:
        """把已构建的外壳从 old 皮肤原地换到 self.t：只改颜色属性，不重建控件。

        返回改写的颜色属性个数（marker 里记 retinted）。兜底见 set_theme：
        这里抛异常时由调用方退回 rebuild_shell 并记 theme_retint_fallback。
        """
        target = "dark" if self.theme == "dark" else "light"
        bg_map = palette_remap(target)
        fg_map = palette_remap(target, role="fg")
        # 主按钮 C/D 的颜色不在 23 色板里，单独按按钮语义映射（同主题浅/深互换）。
        # 只能用于 ButtonStyle：按钮的 on 色浅色是 #FFFFFF，与 surface 撞值，
        # 若并进 bg_map 会把所有白底卡片染成按钮字色（批 116 实测 #16232D）。
        button_map = self._button_color_map(old.buttons, self.t.buttons)
        style_map = dict(bg_map)
        style_map.update(button_map)
        log_areas = self._retint_log_areas(self.page, old.palette.log_bg)
        # 批 129：挂载树、浮层对话框与离屏缓存树共用同一个 seen 集合。
        # 对话框活在 page._dialogs 栈、不在 page.controls，必须单独覆盖；
        # 若同一控件同时挂在两处，共用 seen 避免二次映射串色（#FFFFFF 既作
        # bg 又作 fg，二次映射会把新 text 色染错）。
        seen: set[int] = set()
        changed = self._retint_node(self.page, bg_map, fg_map, seen, style_map)
        changed += self._retint_dialogs(bg_map, fg_map, seen, style_map)
        # 批 116：自绘页缓存着 build 时的 root，BibHost 还缓存着未挂载的视图树。
        # 只染已挂载树会让它们在切换后停在旧皮肤，navigate() 一挂就是跨页混色。
        changed += self._retint_offscreen(bg_map, fg_map, style_map, seen)
        # 浅色板里 #FFFFFF 一词多义：_retint 按「背景」角色统一换成 surface，
        # 侧栏与日志区在这里按语义名改回自己的目标色（仍然只改属性）。
        sidebar = getattr(self, "sidebar", None)
        if sidebar is not None and sidebar.bgcolor != self.t.palette.sidebar:
            sidebar.bgcolor = self.t.palette.sidebar
            changed += 1
        toolbar = getattr(self, "toolbar", None)
        if toolbar is not None and toolbar.bgcolor != self.t.palette.sidebar:
            toolbar.bgcolor = self.t.palette.sidebar
            changed += 1
        panel = getattr(self, "content", None)
        if panel is not None and panel.bgcolor != self.t.palette.surface:
            panel.bgcolor = self.t.palette.surface
            changed += 1
        for area in log_areas:
            if area.bgcolor != self.t.palette.log_bg:
                area.bgcolor = self.t.palette.log_bg
                changed += 1
        # 批 116 NAV-B+：主题开关的 thumb/track 是 ControlStateValue dict，
        # _retint_node 只改 str 颜色，切换后会停在旧皮肤。这里用新 Tokens 原位
        # 重建开关（尺寸/位置/on_change 不变）；无主题行时退回只同步 value。
        changed += self._rebuild_theme_switch()
        switch = getattr(self, "theme_switch", None)
        if switch is not None and getattr(self, "_theme_row", None) is None:
            switch.value = self.theme == "dark"
        changed += self._refresh_tokens(old)
        return changed

    def _rebuild_theme_switch(self) -> int:
        """原位重建侧栏深色模式开关，让 thumb/track 四态颜色跟随当前 Tokens。

        返回替换数（0/1）。ControlStateValue 是 dict，_retint_node 不处理；
        而浅色 #FFFFFF 同时是 surface/on_accent，按值映射分不清选中态语义，
        所以选择整控件重建。只换 Row 里的那一个 child，行为/尺寸/位置不变。
        """
        row = getattr(self, "_theme_row", None)
        if row is None:
            return 0
        controls = getattr(row, "controls", None)
        if not isinstance(controls, list) or not controls:
            return 0
        old = getattr(self, "theme_switch", None)
        try:
            index = controls.index(old)
        except (ValueError, TypeError):
            index = len(controls) - 1
        switch = C.switch(self.t, value=self.theme == "dark",
                          on_change=self.on_theme_switch)
        controls[index] = switch
        self.theme_switch = switch
        return 1

    def _retint_dialogs(self, bg_map: dict[str, str], fg_map: dict[str, str],
                         seen: set[int], style_map: dict[str, str] | None = None) -> int:
        """重染已打开的浮层对话框（show_dialog/confirm 登记在 C._open_dialogs）。

        对话框活在 Flet 的 page._dialogs 栈，既不在 page.controls 也不在
        self.pages[].theme_roots；其颜色在打开时按当时 Tokens 写死，换肤必须
        原地改属性。`seen` 与挂载树/离屏树共用，保证同一控件只映射一次。
        """
        changed = 0
        for dialog in list(C._open_dialogs):
            changed += self._retint_node(dialog, bg_map, fg_map, seen, style_map)
        return changed

    def _retint_offscreen(self, bg_map: dict[str, str], fg_map: dict[str, str],
                          style_map: dict[str, str] | None = None,
                          known: set[int] | None = None) -> int:
        """重染未挂载的缓存树：其他页面的 root 与 BibHost 未激活的视图 root。

        批 116 根因：`_retint_shell` 只走 `self.page`（当前挂载树）；`self.pages`
        里已 build 的页面 root、`BibHost._views` 里懒加载过的视图 root 会停在
        旧皮肤，`navigate()` 之后直接上屏就是跨页颜色错误。这里在切换时一次
        补齐，而不是在导航路径上按页打补丁。

        已挂载树的节点 id 先收进 `seen`：明暗两板有同值色（如 `#F5F5F7` 既是
        浅色 bg 又是深色 text），已经换过的树若再映射一次会串色，必须跳过。
        """
        mounted: set[int] = set() if known is None else set(known)
        self._collect_ids(self.page, mounted)
        changed = 0
        for page in self.pages.values():
            for root in self._theme_roots(page):
                if root is None or id(root) in mounted:
                    continue
                changed += self._retint_node(root, bg_map, fg_map, mounted, style_map)
        return changed

    @staticmethod
    def _theme_roots(page) -> list:
        """一个页面在换肤时要覆盖的根控件（懒加载宿主可返回多棵缓存树）。"""
        getter = getattr(page, "theme_roots", None)
        if callable(getter):
            try:
                return [root for root in getter() if root is not None]
            except Exception as exc:  # noqa: BLE001 - 单页取根失败不拖垮整次换肤
                SLOG.log("theme_roots_error", error=f"{type(exc).__name__}: {exc}")
        root = getattr(page, "root", None)
        return [root] if root is not None else []

    def _collect_ids(self, node, out: set[int]) -> None:
        """收集控件树节点 id（只遍历，不改颜色），供 `_retint_node` 去重。"""
        if not _retint_walkable(node) or id(node) in out:
            return
        out.add(id(node))
        for attr in _RETINT_CHILD_ATTRS:
            child = _retint_attr(node, attr)
            if isinstance(child, list):
                for item in child:
                    self._collect_ids(item, out)
            elif child is not None:
                self._collect_ids(child, out)

    # ── 按钮配色 C/D（批 114 P2 v2）────────────────────────────────────
    @staticmethod
    def _button_color_map(old, new) -> dict[str, str]:
        """两套按钮配色之间的旧→新颜色映射（同色不映射）。"""
        mapping: dict[str, str] = {}
        for name in getattr(old, "__dataclass_fields__", {}):
            before = getattr(old, name, None)
            after = getattr(new, name, None)
            if isinstance(before, str) and isinstance(after, str) and before != after:
                mapping[before] = after
        return mapping

    def set_button_palette(self, palette: str) -> None:
        """切换主按钮 C（石板蓝）/ D（石墨）：原地 retint，不重建窗口或页面。"""
        key = normalize_button_palette(palette)
        if key == self.button_palette:
            return
        old = self.t
        self.button_palette = key
        self.store.set("button_palette", key)
        self.t = Tokens(self.theme, self.zoom, self.dpi, key)
        built = bool(self.page.controls)
        changed = 0
        if built:
            mapping = self._button_color_map(old.buttons, self.t.buttons)
            changed = self._retint(self.page, mapping, mapping)
            changed += self._retint_offscreen(mapping, mapping)
            changed += self._refresh_tokens(old)
            self.status_bar.set_meta(self._status_meta())
            self.page.update()
        self.mark("button_palette_changed", palette=key, changed=changed,
                  mode="retint" if built else "deferred")
        self.persist()
        self.toast("按钮配色：" + self.t.button_label)

    def _retint(self, root, bg_map: dict[str, str],
                fg_map: dict[str, str] | None = None,
                style_map: dict[str, str] | None = None) -> int:
        """递归改写控件树上的颜色属性（不重建控件）；返回改写个数。

        `style_map` 是 `ButtonStyle` 专用映射（含不在色板里的按钮 C/D 配色）；
        控件属性仍只用 bg/fg 色板映射，避免按钮 on 色与 surface 撞值。
        """
        return self._retint_node(root, bg_map, fg_map or bg_map, set(), style_map)

    def _retint_node(self, node, bg_map: dict[str, str], fg_map: dict[str, str],
                     seen: set[int], style_map: dict[str, str] | None = None) -> int:
        style_map = bg_map if style_map is None else style_map
        if not _retint_walkable(node) or id(node) in seen:
            return 0
        seen.add(id(node))
        changed = 0
        for attr in _RETINT_BG_ATTRS:
            value = _retint_attr(node, attr)
            if isinstance(value, str) and value in bg_map:
                setattr(node, attr, bg_map[value])
                changed += 1
        for attr in _RETINT_FG_ATTRS:
            value = _retint_attr(node, attr)
            if isinstance(value, str) and value in fg_map:
                setattr(node, attr, fg_map[value])
                changed += 1
        # Q1：输入控件文字样式（正文/提示/标签/错误/光标文字等）也要按前景语义换肤。
        for attr in _RETINT_TEXT_STYLE_ATTRS:
            changed += _retint_text_style(_retint_attr(node, attr), fg_map)
        border = _retint_attr(node, "border")
        if isinstance(border, dict):
            # 批 113 E：border=ControlStateValue[InputBorder]（DEFAULT/FOCUSED…）
            new_map: dict = {}
            map_changed = False
            for key, item in border.items():
                new_item = _retint_input_border(item, bg_map)
                new_map[key] = new_item if new_item is not None else item
                map_changed = map_changed or new_item is not None
            if map_changed:
                setattr(node, "border", new_map)
                changed += 1
        elif border is not None and not isinstance(border, ft.Border):
            new_border = _retint_input_border(border, bg_map)
            if new_border is not None:
                setattr(node, "border", new_border)
                changed += 1
        if isinstance(border, ft.Border):
            sides = {}
            border_changed = False
            for name in _RETINT_BORDER_SIDES:
                side = getattr(border, name, None)
                if not isinstance(side, ft.BorderSide):
                    sides[name] = side
                    continue
                new_color = bg_map.get(side.color) if isinstance(side.color, str) else None
                if new_color is None:
                    sides[name] = side
                else:
                    sides[name] = ft.BorderSide(width=side.width, color=new_color,
                                                stroke_align=side.stroke_align,
                                                style=side.style)
                    border_changed = True
            if border_changed:
                setattr(node, "border", ft.Border(**sides))
                changed += 1
        changed += self._retint_style(node, style_map)
        # 语义色标签（hover / 选中行）：浅色板里 surface_2 与 sidebar 同为 #F2F2F7，
        # 只靠颜色换肤会歧义；带 tone: 标签的容器按调色板字段名改回目标色。
        tag = _retint_attr(node, "data")
        if isinstance(tag, str) and tag.startswith(TONE_TAG) and isinstance(node, ft.Container):
            color = getattr(self.t.palette, tag[len(TONE_TAG):], None)
            if isinstance(color, str) and node.bgcolor != color:
                node.bgcolor = color
                changed += 1
        for attr in _RETINT_CHILD_ATTRS:
            child = _retint_attr(node, attr)
            if isinstance(child, list):
                for item in child:
                    changed += self._retint_node(item, bg_map, fg_map, seen, style_map)
            elif child is not None:
                changed += self._retint_node(child, bg_map, fg_map, seen, style_map)
        return changed

    @staticmethod
    def _retint_style(node, mapping: dict[str, str]) -> int:
        """按钮的 bgcolor/color 状态字典不在控件属性上，换肤与 C/D 都要单独重染。"""
        style = getattr(node, "style", None)
        if not isinstance(style, ft.ButtonStyle) or not mapping:
            return 0
        changed = 0
        for attr in ("bgcolor", "color", "icon_color", "overlay_color"):
            value = getattr(style, attr, None)
            if isinstance(value, dict):
                new = {state: (mapping.get(color, color) if isinstance(color, str) else color)
                       for state, color in value.items()}
                if new != value:
                    setattr(style, attr, new)
                    changed += 1
            elif isinstance(value, str) and value in mapping:
                setattr(style, attr, mapping[value])
                changed += 1
        side = getattr(style, "side", None)
        if isinstance(side, dict):
            new_side = {state: (_retint_border_side(item, mapping) or item)
                        for state, item in side.items()}
            if new_side != side:
                style.side = new_side
                changed += 1
        elif isinstance(side, ft.BorderSide):
            new_side = _retint_border_side(side, mapping)
            if new_side is not None:
                style.side = new_side
                changed += 1
        return changed

    def _retint_log_areas(self, node, log_bg: str, out: list | None = None,
                          seen: set[int] | None = None) -> list:
        """收集日志区容器（浅色下也是 #FFFFFF，换肤前先按「ListView + log_bg」认出来）。"""
        out = [] if out is None else out
        seen = set() if seen is None else seen
        if not _retint_walkable(node) or id(node) in seen:
            return out
        seen.add(id(node))
        if (isinstance(node, ft.Container) and node.bgcolor == log_bg
                and isinstance(node.content, ft.ListView)):
            out.append(node)
        for attr in _RETINT_CHILD_ATTRS:
            child = _retint_attr(node, attr)
            if isinstance(child, list):
                for item in child:
                    self._retint_log_areas(item, log_bg, out, seen)
            elif child is not None:
                self._retint_log_areas(child, log_bg, out, seen)
        return out

    def _refresh_tokens(self, old: Tokens) -> int:
        """刷新持 Tokens 快照的 helper（LogConsole / ResultBanner…），后续新增内容不再用旧色。

        批 116：BibHost 的懒加载视图各自在构造时抓了 `page.t` 快照；只刷页面
        顶层变量会漏掉它们，切主题后视图再次 build 仍用旧色板（编辑/入藏/
        查重合并/字段归位）。这里把 `_views` 里的视图也纳入刷新。
        """
        new = self.t
        seen: set[int] = set()
        changed = 0
        owners: list = [self, *self.pages.values()]
        for page in self.pages.values():
            views = getattr(page, "_views", None)
            if isinstance(views, dict):
                owners.extend(view for view in views.values() if view is not None)
        for owner in owners:
            # 视图对象本身就是快照持有者（self.t = page.t），先看 owner 自身；
            # BasePage.t 是无 setter 的 property，写入失败会自然跳过。
            if getattr(owner, "t", None) is old:
                try:
                    owner.t = new
                    changed += 1
                except AttributeError:
                    pass
            try:
                values = list(vars(owner).values())
            except TypeError:
                continue
            for obj in values:
                if obj is None or id(obj) in seen:
                    continue
                seen.add(id(obj))
                if getattr(obj, "t", None) is old:
                    try:
                        obj.t = new
                        changed += 1
                    except AttributeError:
                        pass
        return changed

    async def _theme_cycles(self, count: int) -> None:
        """P2_THEME_CYCLES：连续切主题 count 次（走公开 set_theme，验证热路径不重建）。"""
        try:
            await asyncio.sleep(0.6)
            self.mark("theme_cycles_begin", cycles=count)
            for index in range(1, count + 1):
                self.set_theme("dark" if self.theme == "light" else "light")
                self.mark("theme_cycle", index=index, theme=self.theme)
                await asyncio.sleep(0.4)
            self.mark("theme_cycles_done", cycles=count)
        except Exception as exc:  # noqa: BLE001 - 证据钩子失败不得影响应用
            self.mark("theme_cycles_error", error=f"{type(exc).__name__}: {exc}")

    def apply_titlebar(self) -> None:
        """深色标题栏跟随主题（DwmSetWindowAttribute；失败降级为系统默认，不影响界面）。

        P6a 热修：平台旁路（winplat）在发布包里可能不可用（如无窗口/权限），
        任何异常都必须吞掉并记 mark，绝不能冒到 Flet UI 回调导致错误页。
        """
        try:
            if not self.client_hwnd:
                self.client_hwnd = winplat.find_client_window(APP_TITLE) or 0
            if not self.client_hwnd:
                return
            self.titlebar_info = winplat.set_dark_titlebar(self.client_hwnd, self.theme == "dark")
            self.mark("titlebar", theme=self.theme, **self.titlebar_info)
        except Exception as exc:  # noqa: BLE001 - 平台旁路失败不得影响主题切换
            self.mark("titlebar_error", theme=self.theme,
                      error=f"{type(exc).__name__}: {exc}")

    def set_zoom(self, zoom: float) -> None:
        if self.running:
            self.toast("任务运行中不能调整缩放")
            return
        zoom = max(ZOOM_MIN, min(ZOOM_MAX, round(float(zoom), 2)))
        self.zoom_requested = zoom
        self.zoom = min(zoom, self.max_zoom)
        self.store.set("zoom", zoom)
        self.window_w, self.window_h = Tokens(self.theme, self.zoom, self.dpi).window_size
        self.page.window.width, self.page.window.height = self.window_w, self.window_h
        self.rebuild_shell()
        self.persist()
        self.mark("zoom_changed", requested=zoom, effective=self.zoom, max=self.max_zoom)
        self.toast(f"界面已缩放到 {self.zoom:.2f}×（请求 {zoom:.2f}×，上限 {self.max_zoom:.2f}×）")

    @property
    def effective_zoom(self) -> float:
        return self.zoom

    # ── 提示条（内联 Toast，不依赖 overlay/SnackBar） ────────────────────
    def toast(self, message: str) -> None:
        try:
            self.toast_ctl.show(self.page, message)
        except Exception as exc:  # noqa: BLE001
            self.mark("toast_error", error=f"{type(exc).__name__}: {exc}")

    def toast_message(self, message: str) -> None:
        self.toast(message)

    def set_option(self, key: str, value) -> None:
        self.store.update_options(**{key: value})
        self.persist()

    def set_check_done(self, value: bool) -> None:
        self.store.set("env_check_done", bool(value))
        self.persist()

    def persist(self) -> bool:
        """写盘设置；True = 真的写成功。失败给出可见原因并返回 False（R01）。"""
        try:
            self.store.save()
        except SettingsVersionError as exc:
            # R03：高版本文件拒绝写入，原字节保留；提示说清「没写」与原因。
            reason = exc.strerror or str(exc)
            self.mark("settings_save_error", error=reason, version=exc.version)
            self.toast(f"设置未保存：{reason}")
            _refresh_settings_page_dirty(self)
            return False
        except OSError as exc:
            # 批 109 Wave 0 / S5：保存失败不再静默——给出可读原因（磁盘/权限），
            # 不弹栈、不影响后续操作（见任务书 §S5 与 b109-parity/report.md）。
            self.mark("settings_save_error", error=str(exc))
            reason = exc.strerror or str(exc) or "未知错误"
            self.toast(f"设置保存失败：{reason}（设置未写入，请检查磁盘空间）")
            _refresh_settings_page_dirty(self)
            return False
        # B-400：写盘成功后用户设置基线前移 → 按钮回禁用、文案回「所有设置已保存」。
        _refresh_settings_page_dirty(self)
        return True

    def save_settings(self, toast: bool = False) -> bool:
        """保存设置：只有持久化成功才记 `settings_saved` / 报「设置已保存」（R01）。"""
        self.store.set("last_page", self.current_page_key)
        self.store.set("last_route", self.current_route or self.current_page_key or "home")
        self.store.set("nav_open", dict(self.nav_open or {}))
        if not self.persist():
            return False
        self._apply_engine_override()
        self._apply_notes_repo()
        self.mark("settings_saved", file=str(self.store.path), exists=self.store.path.exists(),
                  dirty=self.store.dirty)
        if toast:
            self.toast("设置已保存")
        return True

    def _apply_notes_repo(self) -> None:
        """保存成功后让手输的笔记仓路径立即生效（批 246 P6：此前必须重启）。

        只刷新 ``self.notes_repo``：各页面 ``_notes()`` 每次调用都取它，并经
        ``engine_bridge.env_for_run(notes=…)`` 传给子进程，所以下一次运行就用新路径。
        这里**不写** ``os.environ["SLCN_NOTES"]``——引擎 ``paths.notes_root()`` 对已设的
        环境变量是严格的（目录下没有 ``cases/`` 就返回 None，不回退），把未校验的输入
        塞进去会让本来能回落到同级笔记仓的用户反而找不到笔记仓。
        """
        raw = str(self.store.get("paths.notes_repo", "") or "").strip()
        if raw == str(getattr(self, "notes_repo", "") or "").strip():
            return
        self.notes_repo = raw
        try:
            has_cases = bool(raw) and os.path.isdir(os.path.join(raw, "cases"))
        except OSError:
            has_cases = False
        self.mark("notes_repo", path=raw, has_cases=has_cases)

    def _apply_engine_override(self) -> None:
        """保存成功后让手输的引擎目录参与引擎解析（R02：路径值要参与校验）。

        与「浏览…」原有的即时生效口径一致；值没变就不重复探测。
        """
        value = str(self.store.get("engine_override", "") or "").strip()
        if not value or os.environ.get("P2_ENGINE") == value:
            return
        os.environ["P2_ENGINE"] = value
        refresh = getattr(self, "refresh_engine_status", None)
        if callable(refresh):
            try:
                refresh()
            except Exception as exc:  # noqa: BLE001 探测失败不拦保存成功
                self.mark("engine_refresh_error", error=f"{type(exc).__name__}: {exc}")

    def refresh_engine_status(self) -> None:
        self.engine_status = EB.engine_status()
        VERSION.cache_clear()
        self._version_info = VERSION.resolve(self.engine_status)
        self.app_version = self._version_info["version"]
        self.mark("engine_status", **self.engine_status.to_dict())
        self.mark("app_version", version=self.app_version, source=self._version_info["source"])

    def redetect_engine(self) -> None:
        """Refresh the engine labels and run gates without remounting any page."""
        self.refresh_engine_status()
        engine_slot = getattr(self, "_sidebar_engine_slot", None)
        if engine_slot is not None:
            engine_slot.content = self._sidebar_engine_summary()
        self.status_bar.set_meta(self._status_meta())
        meta = getattr(self, "_toolbar_meta", None)
        if isinstance(meta, ft.Text):
            _, value, _ = self._toolbar_spec()
            meta.value = value
        self.pages["home"]._refresh_band()
        for key in ("settings", "help"):
            if self.pages[key].root is not None:
                self.pages[key].refresh_engine_display()
        for key in ("single", "issue"):
            if self.pages[key].root is not None:
                self.pages[key].refresh_running()
        self.page.update()
        self.toast("引擎状态已刷新")

    # ── 运行编排 ────────────────────────────────────────────────────────
    def begin_run(self, call: EB.EngineCall) -> bool:
        """开始一轮运行；运行中直接拒绝并返回 False（P08 I-5 / R02）。

        入口层的可见拒绝在各页面（SinglePage._on_run / IssuePage._run_step …）；
        这里是最后一道网：绝不让两轮运行共用 proc / cancel 标记 / 状态栏。
        """
        if self.running:
            self.toast("运行中不能开始新任务：等当前任务结束，或先点「停止」")
            self.mark("run_rejected", entry=str(getattr(call, "entry", "") or ""),
                      reason="running")
            return False
        self.running = True
        self.run_seen = True
        self.cancel_requested = False
        self.proc = None
        self.current_call = call
        self.last_line = ""
        self.line_count = 0
        self.first_line_ms = None
        self.run_start_mono = time.monotonic()
        label = call.label or call.entry
        self.status_bar.set_status(f"运行中：{label}")
        for page in self.pages.values():
            try:
                page.refresh_running()
            except Exception:  # noqa: BLE001
                pass
        self.mark("run_start", entry=call.entry, label=label,
                  argv=getattr(call, "log_argv", call.argv))
        return True

    def track_proc(self, proc) -> None:
        self.proc = proc
        self.mark("child_spawn", pid=getattr(proc, "pid", None), entry=self.current_call.entry if self.current_call else "")

    def record_line(self, line: str) -> None:
        self.line_count += 1
        self.last_line = line
        SHELL.log_buffer(self).add(line)
        if self.current_page_key == "settings" and self.line_count % 5 == 0:
            page = self.pages.get("settings")
            if page is not None and getattr(page, "log_list", None) is not None:
                try:
                    SHELL.render_logs_throttled(page)
                except Exception:  # noqa: BLE001
                    pass
        if self.first_line_ms is None and self.run_start_mono:
            self.first_line_ms = round((time.monotonic() - self.run_start_mono) * 1000, 1)
            self.mark("first_line", ms=self.first_line_ms, text=line[:120])
        if self.line_count % 20 == 0:
            self.mark("run_line", n=self.line_count, text=line[:120])

    def finish_run(self, call: EB.EngineCall, code: int) -> None:
        duration = round(time.monotonic() - (self.run_start_mono or time.monotonic()), 2)
        self.running = False
        self.proc = None
        label = call.label or call.entry
        cancelled = self.cancel_requested
        self.status_bar.set_status("已取消" if cancelled else ("就绪" if code == 0 else f"结束（退出码 {code}）"))
        for page in self.pages.values():
            try:
                page.refresh_running()
            except Exception:  # noqa: BLE001
                pass
        try:
            settings_page = self.pages.get("settings")
            if settings_page is not None:
                SHELL.flush_logs(settings_page)
        except Exception:  # noqa: BLE001
            pass
        self.mark("run_done", entry=call.entry, label=label, code=code, lines=self.line_count,
                  duration_s=duration, first_line_ms=self.first_line_ms, cancelled=cancelled,
                  last_line=self.last_line[-200:])
        try:
            self.page.update()
        except Exception:  # noqa: BLE001
            pass

    def stop_run(self) -> None:
        if not self.running:
            return
        # 采用只有本地四件套提交，没有编译。不能在逐文件替换时杀掉进程。
        if "--adopt-candidate" in getattr(self.current_call, "argv", ()):
            self.toast("正在备份并替换目录，请等本次写入完成。")
            return
        self.cancel_requested = True
        self.mark("cancel_requested", pid=getattr(self.proc, "pid", None),
                  entry=self.current_call.entry if self.current_call else "")
        self.status_bar.set_status("停止请求已发送")
        if self.proc is not None:
            EB.kill_tree(self.proc)
        else:
            self.mark("cancel_no_proc")

    # ── 文件选择 / 剪贴板 / 打开 ────────────────────────────────────────
    def browse_field(self, ref, dialog_title: str, kind: str, key: str,
                     store_prefix: str = "recent", *, on_result=None,
                     result_guard=None) -> None:
        """选择后先用同步 `result_guard()` 确认请求仍有效，再回填和持久化。

        guard 返回假值或抛错时不写控件/设置；结束后仍以 None 通知 on_result，
        让调用方释放选择状态。未传 guard 的普通选择器保留原有行为。
        """
        if ref is None:
            if callable(on_result):
                on_result(None)
            return
        if self.running:
            self.toast("任务运行中不能选择文件：等它结束，或先点「停止」")
            if callable(on_result):
                on_result(None)
            return
        # R01：失败提示要说清是哪个输入受影响（引擎目录 / 期目录 / 源稿件…）。
        self._picker_label_text = _picker_label(dialog_title)
        # 选择中的真实状态（供页面轮询）：取消/失败/选中都会把它放回 idle，
        # 页面不必靠「值有没有变」猜——那条路在取消时会白等满 60 秒。
        self._picker_state = "opening"
        self.mark("picker_open_begin", kind=kind, key=key,
                  label=self._picker_label_text)
        try:
            self.page.run_task(self._browse_task, ref, dialog_title, kind, key,
                               store_prefix, on_result, result_guard)
        except Exception as exc:  # noqa: BLE001  调度失败也落到中文提示（GUI-04 加固）
            self._picker_state = "idle"
            self._picker_error(f"run_task: {type(exc).__name__}: {exc}")
            if callable(on_result):
                on_result(None)

    async def _browse_task(self, ref, dialog_title: str, kind: str, key: str,
                           store_prefix: str, on_result=None,
                           result_guard=None) -> None:
        selected = None
        label = _picker_label(dialog_title)
        if label:
            self._picker_label_text = label  # 供 _picker_error 兜底取用
        try:
            # 无论选中/取消/异常，都算「这次选择结束了」——页面靠这个状态
            # 立刻收工，不用干等轮询超时（验收 §3.2-12）。
            self._picker_state = "opening"
            try:
                if self._picker is None:
                    self._picker_error("文件选择器未初始化", label=label)
                    return
                if kind == "dir":
                    value = await self._picker.get_directory_path(dialog_title=dialog_title)
                else:
                    files = await self._picker.pick_files(dialog_title=dialog_title, allow_multiple=False)
                    value = files[0].path if files else None
                self.mark("picker_result", kind=kind, key=key, value=value or "")
                if not value:
                    self._picker_error("", cancel=True)
                    return
                # 调用方掌握请求身份；过期结果必须在任何回填/设置写入之前丢弃。
                if result_guard is not None and not result_guard():
                    self.mark("picker_stale", kind=kind, key=key)
                    return
                ref[0].value = value
                C.sync_clearable(ref[0])     # m03131：浏览回填后显示框内 ✕
                try:
                    ref[0].update()
                except Exception:  # noqa: BLE001
                    pass
                if store_prefix == "paths":
                    self.store.set(f"paths.{key}", value)
                    if key == "engine_override":
                        self.store.set("engine_override", value)
                        os.environ["P2_ENGINE"] = value
                        self.refresh_engine_status()
                    elif key == "notes_repo":
                        # 批 246 P6：浏览选中的笔记仓也立即生效，不等下一次保存/重启。
                        self._apply_notes_repo()
                elif store_prefix == "form":
                    self.store.set(f"form.{key}", value)
                else:
                    self.store.set_recent(key, value)
                self.persist()
                selected = value
            except Exception as exc:  # noqa: BLE001
                self._picker_error(f"{type(exc).__name__}: {exc}")
        finally:
            self._picker_state = "idle"
            if callable(on_result):
                try:
                    on_result(selected)
                except Exception as exc:  # noqa: BLE001 - 同步失败也要给出下一步
                    self._picker_error(f"结果同步: {type(exc).__name__}: {exc}", label=label)

    def _picker_error(self, error: str, *, cancel: bool = False, label: str = "") -> None:
        """文件选择失败/取消都要有中文提示（B4/R01）；失败不弹系统错误，可改手输。

        - 取消：保留输入框旧值，只报「已取消选择」，不显示错误态；
        - 失败：说清受影响的输入名（引擎目录 / 期目录…）与下一步（粘贴路径或重试）。
        """
        if cancel:
            self._picker_state = "idle"
            self.mark("picker_cancel")
            self.toast("已取消选择")
            return
        name = label or getattr(self, "_picker_label_text", "")
        self._picker_state = "idle"
        self.mark("picker_error", error=error, label=name)
        if name:
            self.toast(f"打不开文件选择器（{name}）：可直接粘贴路径，或重试。")
        else:
            self.toast("打不开文件选择器：可直接粘贴路径，或重试。")

    def open_path(self, value: str) -> None:
        """只打开本轮真实存在过的产物（R02/R04）；打不开时说清原因与下一步。"""
        path = (value or "").strip()
        if not path:
            self.toast("没有可打开的产物：先成功运行一次再打开")
            self.mark("open_artifact_missing", reason="empty")
            return
        try:
            exists = Path(path).exists()
        except OSError:
            exists = False
        if not exists:
            self.toast(f"打不开「{Path(path).name}」：文件不在原位（可能已被移动或删除），请重新运行")
            self.mark("open_artifact_missing", reason="missing", name=Path(path).name)
            return
        try:
            if os.name == "nt":
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["open", path])
            self.mark("open_artifact", path=path)
        except OSError as exc:
            self.toast(f"打开失败：{exc}")

    def copy_text(self, value: str, *, preserve_whitespace: bool = False) -> bool:
        """把文本放进剪贴板；**返回真实成败**（A/V22 验收 §3.1-8）。

        返回值是调用方唯一可信的判据：任何调用点都不许在失败后再 toast「已复制」。
        """
        text = (value or "") if preserve_whitespace else (value or "").strip()
        if not text.strip():
            self.toast("没有可复制的内容")
            return False
        # 批 20261117 A/V22：`check=False` 会把 pbcopy/clip 的失败吞掉——剪贴板里其实
        # 什么都没有，界面却报「已复制」。必须**看真实结果**再决定文案（假成功不许留）。
        try:
            if os.name == "nt":
                done = subprocess.run(["clip"], input=text.encode("utf-16le"),
                                      creationflags=CREATE_NO_WINDOW, timeout=5,
                                      check=False, capture_output=True)
            else:
                done = subprocess.run(["pbcopy"], input=text.encode("utf-8"),
                                      timeout=5, check=False, capture_output=True)
        except (OSError, subprocess.SubprocessError):
            self.toast("复制失败")
            return False
        # 验收 §3.2-13：只有 int 才判失败会把 None/怪返回值当成功；直接比 `!= 0`。
        if getattr(done, "returncode", None) != 0:
            self.toast("复制失败")
            return False
        # 批 20261126（真机复现）：rc==0 **不等于**剪贴板真的变了。打包版 macOS app
        # 从 Finder 双击启动（com.apple.quarantine → AppTranslocation 随机只读挂载）
        # 时 `pbcopy` 子进程退出 0，却根本没写系统 pasteboard——界面报「已复制」，用户
        # 粘贴出来是空的（`pbpaste` 0 字节）。所以 rc 之后必须**回读比对**：
        #   1) `pbpaste` 自身 rc 必须为 0（起不来/超时都算拿不到证据）；
        #   2) 回读到的字节必须与**实际提交**的字节完全相等——不 strip、不容忍多/少
        #      一个换行：preserve_whitespace 语义要求逐字节一致，回读同样逐字节。
        # Windows 的 `clip` 没有对应的无损回读通道（Get-Clipboard 会补 CRLF、截断），
        # 保留 rc 判据；macOS 才是已复现的假成功路径。
        payload = text.encode("utf-8")
        # 只在「写命令真的捕获了输出」时回读：生产路径 `capture_output=True` 的
        # `subprocess.CompletedProcess` 一定带 bytes `stdout`（哪怕为空）。既不是
        # CompletedProcess、也没有 bytes stdout 的完成对象只可能来自旧测试替身/
        # 受限运行时（根本没捕获子进程输出），此时无从比对，保留既有 rc 判据，
        # 不去伪造一份「回读通过」的证据。
        captured = (isinstance(done, subprocess.CompletedProcess)
                    or isinstance(getattr(done, "stdout", None), (bytes, bytearray)))
        if os.name != "nt" and captured:
            try:
                echo = subprocess.run(["pbpaste"], capture_output=True,
                                      timeout=5, check=False)
            except (OSError, subprocess.SubprocessError):
                self.toast("复制失败")
                return False
            if getattr(echo, "returncode", None) != 0:
                self.toast("复制失败")
                return False
            echo_bytes = getattr(echo, "stdout", None)
            if not isinstance(echo_bytes, (bytes, bytearray)) or bytes(echo_bytes) != payload:
                # 拿不到回读字节，或回读到的与提交的不是同一份 → 没有证据，不许报成功。
                self.toast("复制失败")
                return False
        # 批 246：同一入口也复制错误摘要 / 诊断文本 / 制表符信息行，
        # 一律说「已复制路径」会让人以为剪贴板里是路径。
        self.toast("已复制路径" if _looks_like_path(text) else "已复制")
        # A/V22：会话记录只留身份与规模。整段正文（任务书/报告可上万字）写进 marker
        # 既撑大会话文件，又把未刊内容复制到第二个地方；路径类才记真实值。
        if _looks_like_path(text):
            self.mark("copy_path", path=text)
        else:
            self.mark("copy_path", chars=len(text), lines=text.count("\n") + 1)
        return True

    # ── 事件 ────────────────────────────────────────────────────────────
    def on_resize(self, e) -> None:
        try:
            width = int(self.page.width or 0)
            height = int(self.page.height or 0)
        except (TypeError, ValueError):
            width = height = 0
        self.mark("resize", page_width=width, page_height=height)
        # 720 设计像素断点：收成 56 图标条 / 展开 220。只在跨断点时重建侧栏，拖动不抖动。
        if getattr(self, "sidebar", None) is not None:
            compact = self._sidebar_compact() or not self.sidebar_open
            if compact != self._sidebar_compact_cache:
                self._rebuild_sidebar()
        # 页面级断点（表格列集 / 工作入口 3→2→1）：只在跨阈值时重建当前视图。
        page_obj = self.pages.get(self.current_page_key)
        if page_obj is not None and hasattr(page_obj, "on_resize"):
            try:
                page_obj.on_resize()
            except Exception as exc:  # noqa: BLE001
                self.mark("page_resize_error", error=f"{type(exc).__name__}: {exc}")

    def on_window_event(self, e) -> None:
        if getattr(e, "type", None) == ft.WindowEventType.CLOSE:
            single = self.pages.get("single")
            if isinstance(single, P.SinglePage) and single.keep_window_for_initial_ai():
                return
            self._close_requested = True
            self.mark("close_requested")
            if self.client_hwnd:
                try:
                    self.geometry = winplat.window_logical_rect(self.client_hwnd, self.system_dpi)
                    if self.geometry:
                        self.store.set("window.left", self.geometry["left"])
                        self.store.set("window.top", self.geometry["top"])
                        self.mark("geometry_saved", **self.geometry)
                except Exception as exc:  # noqa: BLE001
                    self.mark("geometry_error", error=f"{type(exc).__name__}: {exc}")
            if self.tray_active and not self._quitting:
                # 启用托盘：关闭窗口 = 最小化到托盘；退出只走托盘菜单「退出」（A2）。
                self.save_settings()
                self._hide_to_tray()
                return
            if self.tray is not None:
                try:
                    self.tray.stop()
                except Exception:  # noqa: BLE001
                    pass
            self.save_settings()
            self.page.run_task(self._destroy_window)

    async def _destroy_window(self) -> None:
        await asyncio.sleep(0.05)
        try:
            await self.page.window.destroy()
        except Exception as exc:  # noqa: BLE001
            text = str(exc)
            if "session closed" in text.lower():
                # 关窗后客户端先关 session，此时 destroy 抛错无害（进程随之退出）。
                self.mark("destroy_skipped", reason=text)
            else:
                self.mark("destroy_error", error=text)

    # ── 状态落盘 / 自动化 ───────────────────────────────────────────────
    def write_state(self) -> None:
        try:
            window_w = int(self.page.window.width or 0)
            window_h = int(self.page.window.height or 0)
        except (TypeError, ValueError):
            window_w = window_h = 0
        self.mark(
            "state",
            page_width=round(self.page.width or 0, 2),
            page_height=round(self.page.height or 0, 2),
            window_w=window_w,
            window_h=window_h,
            dpi_design=self.dpi,
            dpi_system=self.system_dpi,
            dpi_aware=self.dpi_aware,
            zoom=self.zoom,
            zoom_requested=self.zoom_requested,
            max_zoom=self.max_zoom,
            k=self.t.k,
            theme=self.theme,
            platform=str(self.page.platform),
            pages=len(self.pages),
            current_page=self.current_page_key,
            current_route=self.current_route,
            nav_open=dict(self.nav_open or {}),
            settings_path=str(self.store.path),
            settings_exists=self.settings_exists,
            engine=self.engine_status.to_dict(),
            hwnd=self.client_hwnd,
            titlebar=self.titlebar_info,
            tray={"started": bool(getattr(self.tray, "started", False)) if self.tray else False,
                  "enabled": self.tray_enabled,
                  "active": self.tray_active,
                  "error": str(getattr(self.tray, "error", "") or "") if self.tray else ""},
            geometry=self.geometry,
            page_switches=self.page_switches[-10:],
            page_switch_avg_ms=(round(sum(self.page_switches) / len(self.page_switches), 1)
                                if self.page_switches else None),
            p3_bridged=P3_BRIDGED,
            flet=FLET_VERSION,
            python=self.python_version,
        )

    def _on_page_error(self, e) -> None:
        """`Page.on_error`：未捕获的界面异常落 startup.log（便于事后定位）。"""
        message = str(getattr(e, "data", "") or e)
        SLOG.log("page_error", message=message[:2000])
        try:
            self.toast("界面出错（已记录到启动日志）")
        except Exception:  # noqa: BLE001 - 出错兜底本身不能再炸
            pass

    async def after_boot(self) -> None:
        # 批 113 C-2：客户端未处理异常兜底——写启动日志 + 轻提示，不再静默。
        self.page.on_error = self._on_page_error
        SLOG.log("after_boot_begin")
        try:
            await self.page.wait_until_visible()
        except Exception:  # noqa: BLE001
            pass
        self.mark("visible")
        self.write_state()
        await self._wake_platform()
        await self._platform_hooks()
        self.write_state()
        self.mark("engine_status", **self.engine_status.to_dict())
        page_key = _env_str("P2_PAGE")
        if page_key and page_key in self.pages:
            self.navigate(self._nav_default_route(page_key), source="env")
        # 批 112 T-C：跨平台自动化钩子——直接落到 bib 的指定子视图（10 视图覆盖用）。
        bib_view = _env_str("P2_BIB_VIEW")
        if bib_view:
            bib_page = self.pages.get("bib")
            if bib_page is not None and bib_view in bib_page.view_keys():
                self.navigate(f"bib:{bib_view}", source="env")
                self.mark("bib_view_hook", view=bib_view, source="env")
            elif bib_page is not None:
                # 非法视图不静默：回落概况并留证据（P2 冒烟据此断言）。
                self.mark("bib_view_invalid", view=bib_view, reason="unknown_view")
                self.navigate("bib:overview", source="env_fallback")
                self.mark("bib_view_hook", view="overview", source="env_fallback")
            else:
                self.mark("bib_view_error", view=bib_view, reason="no_bib_page")
        # 单篇页仅有初排转换；旧流程启动参数只兼容为导航。
        single_flow = _env_str("P2_SINGLE_FLOW")
        if single_flow:
            single_page = self.pages.get("single")
            if single_page is not None and single_flow in ("convert", "proofcheck"):
                self.navigate("single:convert", source="env")
                self.mark("single_flow_hook", flow=single_flow, route="single:convert", source="env")
            elif single_page is not None:
                self.mark("single_flow_invalid", flow=single_flow, reason="unknown_flow")
        await self._apply_demo_hooks()
        # 批 114（用户 m03037）：GUI 自检可直达整期装配的某一步，只选中不运行。
        issue_step = _env_str("P2_ISSUE_STEP")
        if issue_step:
            issue_page = self.pages.get("issue")
            steps = getattr(issue_page, "STEPS", []) if issue_page is not None else []
            if issue_page is not None and any(step["key"] == issue_step for step in steps):
                self.navigate(f"issue:{issue_step}", source="env")
                self.mark("issue_step_hook", step=issue_step, source="env")
            else:
                self.mark("issue_step_invalid", step=issue_step, reason="unknown_step")
        if _env_str("P2_ENVCHECK") in ("1", "true", "yes"):
            settings_page = self.pages.get("settings")
            if settings_page is not None and hasattr(settings_page, "_envcheck_task"):
                settings_page.ensure_built()
                self.page.run_task(settings_page._envcheck_task)
        elif not self.settings_exists and SHELL.first_run_needed(self.store):
            # v1.6.1：首启不再自动跑环境检查（打包形态每次解包 sidecar ≈10s，且失败会误报成
            # 「环境检查失败」黄条）。改为设置页里的显式入口 + 首启提示，失败不阻塞启动。
            settings_page = self.pages.get("settings")
            if settings_page is not None:
                settings_page.ensure_built()
            self.mark("envcheck_first_run_skipped", reason="v1.6.1: first-run auto check disabled")
            try:
                self.toast("首次启动：建议到「设置 → 环境检查」检查一次。")
            except Exception:  # noqa: BLE001 - 提示失败不影响启动
                pass
        bib_query = _env_str("P2_BIB_QUERY")
        if bib_query:
            self.page.run_task(self._bib_query_probe, bib_query)
        bib_query_ui = _env_str("P2_BIB_QUERY_UI")
        if bib_query_ui:
            bib_page = self.pages.get("bib")
            if bib_page is not None:
                self.navigate("bib:query", source="env")
                if bib_page.query_field is not None:
                    bib_page.query_field.value = bib_query_ui
                    C.sync_clearable(bib_page.query_field)   # m03131
                self.page.run_task(bib_page._run_query)
        autorun = _env_str("P2_AUTORUN")
        if autorun:
            await self._autorun(autorun)
        selftest = _env_str("P2_SELFTEST")
        if selftest == "theme":
            await asyncio.sleep(0.3)
            self.set_theme("dark")
            await asyncio.sleep(0.4)
            self.mark("selftest_done", case="theme", theme=self.theme)
        elif selftest == "zoom":
            await asyncio.sleep(0.3)
            self.set_zoom(1.25)
            await asyncio.sleep(0.4)
            self.mark("selftest_done", case="zoom", zoom=self.zoom)
        picker = _env_str("P2_OPEN_PICKER")
        if picker:
            await asyncio.sleep(0.5)
            self.page.run_task(self._open_picker, picker)
        auto_close = _env_float("P2_AUTO_CLOSE_MS", None)
        if auto_close:
            await asyncio.sleep(max(0.0, auto_close / 1000.0))
            self.mark("auto_close_begin")
            try:
                await self.page.window.close()
            except Exception as exc:  # noqa: BLE001
                # 关闭请求送达后客户端随即断开，Flet 用 RuntimeError("Session closed")
                # 结束这次 invoke：窗口确实关掉了，属正常收尾，不该记成失败。
                if "Session closed" in str(exc):
                    self.mark("auto_close_done", ok=True, note="session closed after request")
                else:
                    self.mark("auto_close_error", error=f"{type(exc).__name__}: {exc}")
            else:
                self.mark("auto_close_done", ok=True)
        # 启动时清理上次更新遗留的暂存目录（只删超过 24 小时的 slcn-update-*）；
        # 任何异常静默，绝不阻塞启动。
        try:
            from services import update_install as UINST
            UINST.cleanup_stale_staging(24)
        except Exception:  # noqa: BLE001
            pass
        # 版本更新检查：只读 GitHub 上的 public latest.json，有新版就在首页顶部
        # 提示（可自装时走内置自动更新，否则跳下载页）；任何失败静默，不阻塞启动。
        # 统一入口 start_update_check(manual=False) 设置 _update_check_running
        # 防重入，并调度后台检查。
        self.start_update_check(manual=False)
        SLOG.log("after_boot_done")

    # ── 版本更新提示：检查 / 提示 / 自动更新或打开下载页 ──────────────────
    @staticmethod
    def _update_status_text(result: str, latest: str = "") -> str:
        """把检查结果映射成设置页固定文案（手动检查与后台检查共用）。"""
        if result == "newer":
            version = str(latest or "").strip()
            if version and version[:1] not in ("v", "V"):
                version = "v" + version
            return f"发现新版本 {version}".strip()
        if result == "same":
            return "已是最新版本"
        return "检查失败"

    def _show_update_check_result(self, result: str, latest: str = "") -> None:
        """把状态文本推给设置页（未构建/未挂载时只存值，构建后自然显示）。"""
        try:
            settings = self.pages.get("settings")
            show = getattr(settings, "show_update_check_status", None)
            if callable(show):
                show(App._update_status_text(result, latest))
        except Exception as exc:  # noqa: BLE001 状态刷新失败不该影响检查本身
            try:
                self.mark("update_check_status_error",
                          error=f"{type(exc).__name__}: {exc}")
            except Exception:  # noqa: BLE001
                pass

    def start_update_check(self, manual: bool = True) -> None:
        """启动一次检查（手动按钮/后台共用）；防重入，无 run_task 时只记 mark。"""
        if getattr(self, "_update_check_running", False):
            return
        self._update_check_running = True
        runner = None
        try:
            page = getattr(self, "page", None)
            runner = getattr(page, "run_task", None)
            if runner is None:
                raise RuntimeError("page.run_task unavailable")
            runner(self._update_check_task, manual)
        except Exception as exc:  # noqa: BLE001 无 run_task 的 stub/离线环境不能崩
            self._update_check_running = False
            try:
                self.mark("update_check_error",
                          error=f"{type(exc).__name__}: {exc}",
                          manual=bool(manual))
            except Exception:  # noqa: BLE001
                pass
            App._show_update_check_result(self, "unavailable", "")

    async def _update_check_task(self, manual: bool = False) -> None:
        """后台检查一次；失败静默。

        只 GET `services.update_check.LATEST_URL` 指向的 latest.json（见该模块
        docstring 的隐私承诺），不读稿件、不上传、不自动替换。当前版本从
        `version_info` 来的 `app_version`（形如 `v1.7.3` 或「未知」）；未知就不查，
        免得拿「未知」当 0.0.0 白报一次更新。

        `manual=True` 是用户主动点「检查更新」：忽略 `enabled` 开关（以及未知版本
        的启动短路），结果照常记 mark 并把状态文案推给设置页；启动检查仍保留开关
        与版本守卫。

        `P2_UPDATE_CHECK_JSON=<文件>` 是证据钩子：读本地 JSON 代替网络请求，仍走
        同一比较与提示路径；mark 里记 `source="fixture"` 以便区分。
        """
        try:
            from services import update_check as UC  # 局部导入：只在启动检查时用到
            enabled = UC.enabled_in(self.store, True)
            current = str(getattr(self, "app_version", "") or "")
            valid_current = UC.parse_version(current) is not None
            if not manual and (not enabled or not valid_current):
                return
            fixture = os.environ.get("P2_UPDATE_CHECK_JSON") or ""
            if fixture:
                info = UC.fetch_fixture(fixture)
                source = "fixture"
            else:
                info = await asyncio.to_thread(UC.fetch_latest)
                source = "network"
            result = (UC.result_of(info, current) if valid_current
                      else UC.RESULT_UNAVAILABLE)
            latest = str((info or {}).get("version") or "")
            self.mark("update_check", current=current, result=result, source=source,
                      latest=latest, manual=bool(manual))
            App._show_update_check_result(self, result, latest)
            banner = UC.decide(info, current=current,
                               enabled=(enabled or bool(manual)))
            if banner is None:
                return
            home = self.pages.get("home")
            if home is None:
                return
            home.ensure_built()
            home.show_update_banner(banner)
        except Exception as exc:  # noqa: BLE001 后台检查绝不许把启动搞挂
            self.mark("update_check_error", error=f"{type(exc).__name__}: {exc}",
                      manual=bool(manual))
            App._show_update_check_result(self, "unavailable", "")
        finally:
            self._update_check_running = False

    # ── P3 平台补齐：客户端窗口旁路 / 标题栏 / 拖放探测 / 托盘 / 几何 ────
    async def _bib_query_probe(self, title: str) -> None:
        """证据钩子：直接打一次只读 bibliographic query 并记录结果（不写库）。"""
        try:
            call = EB.bibdb_query_call(title=title, limit=3)
            result = await asyncio.to_thread(EB.read_json_command, call)
            payload = result.get("json") or {}
            hits = payload.get("hits") or []
            self.mark("bib_query", ok=bool(result.get("ok")), title=title,
                      code=result.get("code"), count=payload.get("count"),
                      ambiguous=payload.get("ambiguous"),
                      keys=[str(h.get("key")) for h in hits][:5],
                      error=str(result.get("error") or ""))
        except Exception as exc:  # noqa: BLE001
            self.mark("bib_query", ok=False, title=title, error=f"{type(exc).__name__}: {exc}")

    async def _wake_platform(self) -> None:
        """首帧可见后接管外部窗口能力（跨进程，不侵入 Flutter 内部）。

        P6a 热修：整个平台接管段包 try/except —— winplat 在发布包里可能整体不可用，
        失败只记 mark 并放弃平台增强，绝不向 UI 抛异常。
        """
        try:
            self.client_hwnd = winplat.find_client_window(APP_TITLE) or 0
            if not self.client_hwnd:
                self.mark("client_window", ok=False, error="未找到 Flutter 客户端窗口")
                return
            info = winplat.window_info(self.client_hwnd)
            self.mark("client_window", ok=True, **info)
            self.titlebar_info = winplat.set_dark_titlebar(self.client_hwnd, self.theme == "dark")
            self.mark("titlebar", theme=self.theme, **self.titlebar_info)
            if _env_str("P3_DRAG_PROBE") in ("1", "true", "yes"):
                self.mark("drag_register", **winplat.accept_drag_files(self.client_hwnd, True))
        except Exception as exc:  # noqa: BLE001 - 平台增强失败不影响应用
            self.mark("platform_error", where="wake",
                      error=f"{type(exc).__name__}: {exc}")

    async def _platform_hooks(self) -> None:
        tray_want = _env_str("P3_TRAY") in ("1", "true", "yes")
        tray_test = _env_str("P3_TRAY_TEST")
        if tray_want or tray_test:
            # 环境变量是调试入口；行为与设置项一致（同样走 _start_tray 的失败回退）。
            self._start_tray(force=True, reason="env")
        elif self.tray_enabled:
            self._start_tray(reason="setting")
        if tray_test and self.tray_active:
            for action in [a.strip() for a in tray_test.split(",") if a.strip()]:
                if action.startswith("wait:"):
                    try:
                        await asyncio.sleep(max(0.0, float(action.split(":", 1)[1])))
                    except ValueError:
                        self.mark("tray_invoke", action=action, ok=False,
                                  error="wait 需要秒数，例如 wait:15")
                    continue
                await asyncio.sleep(0.45)
                result = self.tray.invoke(action)
                self.mark("tray_invoke", action=action, ok=result.get("ok"),
                          error=result.get("error", ""))
                await asyncio.sleep(0.25)
                info = winplat.window_info(self.client_hwnd or 0)
                self.mark("tray_window_state", action=action, visible=info.get("visible"),
                          hwnd=info.get("hwnd"))
                if action == "show":
                    winplat.show_window(self.client_hwnd or 0, True, foreground=True)
        if _env_str("P3_GEOMETRY_TEST") in ("1", "true", "yes"):
            await asyncio.sleep(0.3)
            await self._geometry_roundtrip()
        if _env_str("P3_TITLEBAR_PROBE") in ("1", "true", "yes"):
            for theme in ("dark", "light"):
                if theme != self.theme and not self.running:
                    self.set_theme(theme)
                    await asyncio.sleep(0.4)
                self.mark("titlebar_probe", theme=theme,
                          **winplat.set_dark_titlebar(self.client_hwnd or 0, theme == "dark"))

    async def _geometry_roundtrip(self) -> None:
        """移动窗口 → 记录并落盘几何 → 越界钳制验证（多屏记忆的证据）。"""
        before = winplat.window_info(self.client_hwnd or 0)
        self.mark("geometry_before", rect_px=before.get("rect_px"))
        mon = winplat._monitor_work_rect(hwnd=self.client_hwnd or 0) or {}
        work = mon.get("work")
        if not before.get("rect_px") or not work:
            self.mark("geometry_skip", error="no rect/monitor")
            return
        scale = self.system_dpi / 96.0
        self.page.window.left = int(round((work["right"] - 260) / scale))
        self.page.window.top = int(round((work["top"] + 60) / scale))
        self.page.update()
        await asyncio.sleep(0.7)
        after = winplat.window_info(self.client_hwnd or 0)
        self.geometry = winplat.window_logical_rect(self.client_hwnd or 0, self.system_dpi)
        if self.geometry:
            self.store.set("window.left", self.geometry["left"])
            self.store.set("window.top", self.geometry["top"])
            self.persist()
        self.mark("geometry_moved", rect_px=after.get("rect_px"), logical=self.geometry)
        x, y = winplat.clamp_logical_position(99999, 99999, self.window_w, self.window_h,
                                              self.system_dpi)
        self.mark("geometry_clamp", requested={"left": 99999, "top": 99999},
                  clamped={"left": x, "top": y}, monitor_work=work)
        self.page.window.left = x
        self.page.window.top = y
        self.page.update()

    async def _apply_demo_hooks(self) -> None:
        source = _env_str("P2_DEMO_SINGLE_SOURCE")
        out = _env_str("P2_DEMO_SINGLE_OUT")
        bib = _env_str("P2_DEMO_BIB")
        proof = _env_str("P2_DEMO_PROOF_TEX")
        issue = _env_str("P2_DEMO_ISSUE")
        toc = _env_str("P2_DEMO_TOC")
        if source or out or bib or proof:
            page = self.pages.get("single")
            if page:
                page.ensure_built()
                page.prefill(source=source, out=out, bib=bib, proof_tex=proof,
                             flow=_env_str("P2_DEMO_FLOW", "convert"))
        if issue or toc:
            page = self.pages.get("issue")
            if page:
                page.ensure_built()
                page.prefill(issue_dir=issue, toc_report=toc)

    async def _open_picker(self, kind: str) -> None:
        try:
            self.mark("picker_open_begin", kind=kind, key="env")
            if self._picker is None:
                self._picker_error("文件选择器未初始化")
                return
            if kind == "dir":
                value = await self._picker.get_directory_path(dialog_title="选择稿件所在目录")
            else:
                files = await self._picker.pick_files(dialog_title="选择稿件", allow_multiple=False)
                value = files[0].path if files else None
            self.mark("picker_result", kind=kind, value=value or "")
            if not value:
                self._picker_error("", cancel=True)
        except Exception as exc:  # noqa: BLE001
            self._picker_error(f"{type(exc).__name__}: {exc}")

    async def _autorun_normalize(self) -> None:
        """P2_AUTORUN=checkbib 统一进「引用库 → 规范化」，有样例才真跑。

        checkbib 只读（产出报告文件、绝不写库）；没给 P2_DEMO_BIB 时只到面板预填，
        不触发运行，避免旧证据脚本在无输入时把 `_wait_run_finished` 空等到超时。
        """
        bib_page = self.pages.get("bib")
        if bib_page is None:
            self.mark("autorun_error", error="no bib page")
            return
        self.open_bib_view("normalize", source="autorun")
        view = bib_page.normalize_view
        view.ensure_built()
        bib = _env_str("P2_DEMO_BIB")
        if not bib:
            self.mark("autorun_normalize_ready", bib="", ran=False)
            return
        view.set_field("bib_returned", bib)
        bib_page.mark("demo_prefill", flow="normalize", bib=bib)
        self.mark("autorun_normalize_run", bib=bib)
        view._on_run()

    async def _autorun(self, target: str) -> None:
        await asyncio.sleep(0.5)
        self.mark("autorun_begin", target=target)
        normalize_redirect = False
        if target == "checkbib":
            # P2_AUTORUN_LEGACY 仍接受为旧脚本的兼容输入，但不再切换路由。
            # 单篇页已无体检流程，所有 checkbib 请求统一进入规范化，避免误跑初排。
            await self._autorun_normalize()
            await asyncio.sleep(0.2)  # 让 run_task 的 begin_run 先落地
            normalize_redirect = True
        elif target == "proofcheck":
            # 旧自动运行 flag 绝不能把一校请求转成初排运行。
            self.navigate("single:convert", source="autorun_legacy")
            self.mark("autorun_legacy_navigation", target=target, route="single:convert")
            self.mark("autorun_end", target=target, code_seen=self.line_count)
            return
        elif target == "convert":
            page = self.pages.get("single")
            if page is None:
                self.mark("autorun_error", error="no single page")
                return
            page.ensure_built()
            page.prefill(flow=target,
                         source=_env_str("P2_DEMO_SINGLE_SOURCE"),
                         out=_env_str("P2_DEMO_SINGLE_OUT"),
                         bib=_env_str("P2_DEMO_BIB"),
                         proof_tex=_env_str("P2_DEMO_PROOF_TEX"))
            page.run_demo()
        elif target in ("infocheck", "toc", "order", "refresh", "merge", "cleantemp", "dirpush"):
            page = self.pages.get("issue")
            if page is None:
                self.mark("autorun_error", error="no issue page")
                return
            page.ensure_built()
            page.prefill(issue_dir=_env_str("P2_DEMO_ISSUE"), toc_report=_env_str("P2_DEMO_TOC"))
            page.select_step(target)
            page.run_step_demo(target)
        if not normalize_redirect or self.run_seen or self.running:
            await self._wait_run_finished()
        cancel_after = _env_float("P2_CANCEL_MS", None)
        self.mark("autorun_end", target=target, code_seen=self.line_count)

    async def _wait_run_finished(self) -> None:
        cancel_ms = _env_float("P2_CANCEL_MS", None)
        cancelled_once = False
        for _ in range(1200):
            if self.run_seen and not self.running:
                return
            if cancel_ms and self.running and not cancelled_once and self.proc is not None:
                await asyncio.sleep(max(0.0, cancel_ms / 1000.0))
                self.stop_run()
                cancelled_once = True
            await asyncio.sleep(0.1)

    # ── 启动 ────────────────────────────────────────────────────────────
    def run_main(self) -> None:
        self._picker = None
        try:
            self._picker = ft.FilePicker()
        except Exception as exc:  # noqa: BLE001
            self.mark("picker_init_error", error=str(exc))


def main(page: ft.Page) -> None:
    page.title = APP_TITLE
    app = App(page)
    app.run_main()
    app.boot()
    page.update()
    app.mark("first_update_sent", theme=app.theme)
    page.run_task(app.after_boot)


def _launch() -> None:
    """进程入口：先落启动日志/首启提示，再交给 Flet。"""
    SLOG.install()
    SLOG.log("launch_begin", argv=sys.argv[1:], platform=sys.platform)
    if getattr(sys, "frozen", False) and sys.platform == "darwin":
        # B113：打包版把 Flet 桌面客户端随包放在 `.app/Contents/Resources/flet-client/`。
        # 用 FLET_VIEW_PATH 指过去，首启就不再从 GitHub 下载并解压到 `~/.flet/client`
        # （约 135MB，10–30s 无窗口）。只设环境变量；源码模式 / 旧包（没有随包客户端）一律 no-op。
        flet_client_dir = Path(sys.executable).resolve().parent.parent / "Resources" / "flet-client"
        if (flet_client_dir / "Flet.app").is_dir():
            os.environ.setdefault("FLET_VIEW_PATH", str(flet_client_dir))
            SLOG.log("flet_view_path", path=str(flet_client_dir))
        try:
            _settings, exists = SettingsStore().load()
        except Exception:  # noqa: BLE001
            exists = True
        if not exists:
            SLOG.log("first_run_detected")
            # 首启要解压 Flet 桌面客户端（~135MB）与 onefile 解包，可能 10–40s 无窗口：
            # 先给系统通知，避免用户以为没启动而反复点击（v1.6.1）。
            try:
                subprocess.Popen(
                    ["osascript", "-e",
                     'display notification "首次启动准备运行环境（约 10–30 秒），请稍候…" '
                     'with title "编辑部工具箱"'],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except Exception:  # noqa: BLE001
                pass
    ft.run(main, view=ft.AppView.FLET_APP)


if __name__ == "__main__":
    _launch()
