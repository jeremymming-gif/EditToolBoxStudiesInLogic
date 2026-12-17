"""批 112 S3a2：规范化面板迁入「引用库」后的宿主契约回归。

覆盖 impl-plan §2.7 的 7–10、12：SinglePage 删净 checkbib 面、open_bib_view 顺序、
NormalizeView 宿主转发 / 剪贴板服务、T4 两处 bug（`page.root.update`、剪贴板读取）、
P2 钩子源码契约与兼容输入的实际分派。全部不建窗口、不跑引擎。
"""
import asyncio
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import flet as ft  # noqa: E402

import main as M  # noqa: E402
from services import engine_bridge as EB  # noqa: E402
from ui import normalize as NR  # noqa: E402
from ui import pages as P  # noqa: E402
from ui import search_index as SI  # noqa: E402

APP_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app")


# ── 假壳：只实现被测宿主面，不建控件、不碰事件循环 ───────────────────────
class _FakeStore:
    def __init__(self, values=None):
        self.values = dict(values or {})
        self.recent = {}

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value

    def set_recent(self, key, path):
        self.recent[key] = path


class _FakeApp:
    def __init__(self, values=None):
        self.store = _FakeStore(values)
        self.running = False
        self.toasts = []
        self.marked = []

    def toast(self, message):
        self.toasts.append(message)

    def mark(self, event, **fields):
        self.marked.append((event, fields))

    def open_path(self, value):
        pass

    def copy_text(self, value):
        pass

    def stop_run(self):
        self.running = False


class _FakeFletPage:
    def __init__(self):
        self.tasks = []
        self.services = []
        self.updated = 0

    def update(self):
        self.updated += 1

    def run_task(self, handler, *args):
        self.tasks.append((handler, args))


class _FakeHost:
    """BibPage 替身。"""

    def __init__(self, values=None):
        self.t = None
        self.app = _FakeApp(values)
        self.page = _FakeFletPage()
        self.fields = {"bib_returned": ""}
        self.root = None
        self.marked = []
        self.refreshed = 0

    def field(self, key):
        return self.fields.get(key, "")

    def set_field(self, key, value):
        self.fields[key] = value

    def add_picker(self, *args, **kwargs):
        pass

    def mark(self, event, **fields):
        self.marked.append((event, fields))

    def refresh(self):
        self.refreshed += 1

    def toast(self, message):
        self.app.toast(message)


def _view(values=None):
    host = _FakeHost(values)
    return NR.NormalizeView(host), host


# ── 8. open_bib_view：先 goto 再 set_view，同页也必切 ─────────────────────
def test_open_bib_view_delegates_to_navigate():
    calls = []

    class _App:
        def navigate(self, route, *, source="nav"):
            calls.append((route, source))

    M.App.open_bib_view(_App(), "normalize", source="single")
    assert calls == [("bib:normalize", "single")]


def test_open_bib_view_defaults_to_nav_source():
    calls = []

    class _App:
        def navigate(self, route, *, source="nav"):
            calls.append((route, source))

    M.App.open_bib_view(_App(), "edit")
    assert calls == [("bib:edit", "nav")]


def test_navigate_without_bib_page_is_noop():
    app = object.__new__(M.App)
    app.pages = {}
    app.store = type("_S", (), {"set": lambda self, k, v: None})()
    app.current_page_key = "home"
    app.current_route = "home"
    app.nav_open = {"page": "home", "group": ""}
    app.page = type("_P", (), {"update": lambda self: None})()
    app.marks = []

    def mark(event, **fields):
        app.marks.append(event)

    app.mark = mark
    M.App.navigate(app, "bib:normalize", source="test")
    assert app.current_page_key == "home"  # 页面不存在 → 不动
    assert app.marks == []


# ── 9. NormalizeView 宿主契约 ─────────────────────────────────────────────
def test_normalize_view_forwards_host_contract():
    view, host = _view()
    assert view.t is host.t
    assert view.app is host.app
    assert view.page is host.page
    assert view.fields is host.fields  # 与 BibPage 共享同一 dict（字段不搬家）
    view.set_field("bib_original", "a.bib")
    assert host.fields["bib_original"] == "a.bib"
    view.toast("提示")
    assert host.app.toasts == ["提示"]
    view.mark("probe", ok=True)
    assert host.marked[-1] == ("probe", {"ok": True})


def test_normalize_view_mounts_flet_clipboard_service_once():
    view, host = _view()
    view._mount_clipboard()
    assert isinstance(view._clipboard, ft.Clipboard)
    assert view._clipboard in host.page.services
    view._mount_clipboard()
    assert host.page.services.count(view._clipboard) == 1  # 幂等，不重复挂服务


def test_normalize_view_clipboard_reads_via_service():
    class _Service:
        async def get(self):
            return "粘贴正文"

    view, host = _view()
    host.page.run_task = lambda handler, *args: asyncio.run(handler(*args))
    view._clipboard = _Service()
    seen = []
    view.clipboard(seen.append)
    assert seen == ["粘贴正文"]


def test_normalize_view_clipboard_missing_returns_empty():
    view, _ = _view()
    seen = []
    view.clipboard(seen.append)
    assert seen == [""]  # 无 GUI/不支持时回空串，面板给中文提示


def test_normalize_view_refresh_uses_view_root_not_root_update():
    view, host = _view()

    class _Root:
        updated = 0

        def update(self):
            _Root.updated += 1

    root = _Root()
    view._root = root
    view.refresh()  # 宿主 BibPage 没有 root.update 这条旧路径
    assert _Root.updated == 1


# ── T4 两处 bug：剪贴板读取不再假定同步字符串 ─────────────────────────────
class _PanelPage:
    """NormalizePanel 的宿主替身（真 NormalizeView 太重，这里只测面板回调）。"""

    def __init__(self, text="缺失"):
        self.app = _FakeApp()
        self.refreshed = 0
        if text != "缺失":
            self.clipboard = lambda on_text: on_text(text)

    def toast(self, message):
        self.app.toasts.append(message)

    def refresh(self):
        self.refreshed += 1


def _panel(text="缺失"):
    page = _PanelPage(text)
    panel = NR.NormalizePanel(page)
    panel._render_returned = lambda: None  # 控件未构建：只测数据流
    panel._refresh_mode_ui = lambda: None
    return panel, page


def test_panel_paste_clipboard_missing_shows_manual_hint():
    panel, page = _panel()
    panel._on_paste_clipboard()
    assert any("请手动把交回的 .bib 粘贴到文本框" in message for message in page.app.toasts)


def test_panel_paste_clipboard_empty_text_keeps_previous_value():
    panel, page = _panel("")
    page.app.store.set(NR.NormalizePanel.PASTE_KEY, "旧正文")
    panel._on_paste_clipboard()
    assert page.app.store.get(NR.NormalizePanel.PASTE_KEY) == "旧正文"
    assert any("剪贴板里没有文本" in message for message in page.app.toasts)


def test_panel_paste_clipboard_fills_paste_box_and_toasts():
    panel, page = _panel("  @article{a}  ")
    panel._on_paste_clipboard()
    assert page.app.store.get(NR.NormalizePanel.PASTE_KEY) == "@article{a}"
    assert panel._preview_line == f"{len('@article{a}')} 字符"
    assert any("已粘贴剪贴板文本" in message for message in page.app.toasts)


# ── 12. _artifact_recent_key / SinglePage 残留面 ──────────────────────────
def test_artifact_recent_key_has_no_checkbib():
    assert set(P.SinglePage.FLOWS) == {"convert"}
    assert "_artifact_recent_key" not in P.SinglePage.__dict__
    assert SI.RECENT_LABELS["initial_dir"] == "最近初排目录"
    assert SI.RECENT_LABELS["initial_pdf"] == "最近初排 PDF"
    assert not hasattr(P.SinglePage, "_build_checkbib")
    assert not hasattr(P.SinglePage, "_echo_checkbib_report")
    # 验收硬指标：规范化迁走后 pages.py 不再出现 checkbib 字样。
    assert "checkbib" not in open(P.__file__, encoding="utf-8").read()


# ── 10. P2 钩子源码契约（真窗口冒烟在 evidence/smoke 里跑） ───────────────
def test_p2_hooks_are_wired_in_source():
    source = open(os.path.join(APP_DIR, "main.py"), encoding="utf-8").read()
    assert "P2_BIB_VIEW(view) / P2_SINGLE_FLOW(convert|proofcheck; navigation only) / P2_AUTORUN_LEGACY=1" in source
    assert "def open_bib_view(self, view: str, *, source: str" in source
    assert 'navigate(f"bib:{bib_view}", source="env")' in source
    assert 'self.mark("bib_view_hook", view=bib_view, source="env")' in source
    assert 'source="env_fallback"' in source  # 非法视图回落概况并留证据
    assert 'self.navigate("single:convert", source="env")' in source
    assert 'route="single:convert"' in source
    assert "await self._autorun_normalize()" in source
    assert "normalize_redirect" in source  # 无输入时不再空等 _wait_run_finished


# ── P2 自动运行行为：旧 flag 不得把体检送进初排 ─────────────────────────
def _autorun_app(monkeypatch, *, bib="", initial_flow="convert"):
    monkeypatch.setenv("P2_DEMO_BIB", bib)
    monkeypatch.setenv("P2_DEMO_SINGLE_SOURCE", "anonymous.tex")
    monkeypatch.setenv("P2_DEMO_SINGLE_OUT", "anonymous-out")
    monkeypatch.setenv("P2_DEMO_PROOF_TEX", "anonymous-proof.tex")
    monkeypatch.delenv("P2_CANCEL_MS", raising=False)

    async def no_sleep(_delay):
        pass

    monkeypatch.setattr(M.asyncio, "sleep", no_sleep)
    events = []

    class Single:
        FLOWS = P.SinglePage.FLOWS
        prefill = P.SinglePage.prefill

        def __init__(self):
            self.flow_key = initial_flow
            self.fields = {}

        def ensure_built(self):
            events.append(("single_built",))

        def set_field(self, key, value):
            self.fields[key] = value

        def mark(self, event, **fields):
            events.append((event, fields))

        def run_demo(self):
            events.append(("single_run", self.flow_key))

    class Normalize:
        def ensure_built(self):
            events.append(("normalize_built",))

        def set_field(self, key, value):
            events.append(("normalize_field", key, value))

        def _on_run(self):
            events.append(("normalize_run",))

    async def wait_finished():
        events.append(("wait",))

    app = SimpleNamespace(
        pages={"single": Single(), "bib": SimpleNamespace(
            normalize_view=Normalize(),
            mark=lambda event, **fields: events.append((event, fields)),
        )},
        mark=lambda event, **fields: events.append((event, fields)),
        navigate=lambda route, source="nav": events.append(("navigate", route, source)),
        open_bib_view=lambda view, **kw: events.append(("open_bib", view, kw)),
        _wait_run_finished=wait_finished,
        run_seen=False, running=False, line_count=0,
    )
    app._autorun_normalize = lambda: M.App._autorun_normalize(app)
    return app, events


@pytest.mark.parametrize("legacy", [None, "", "0", "1", "true", "yes"])
@pytest.mark.parametrize("bib", ["", "anonymous.bib"])
def test_checkbib_autorun_uses_normalize_even_with_legacy_flag(monkeypatch, legacy, bib):
    if legacy is None:
        monkeypatch.delenv("P2_AUTORUN_LEGACY", raising=False)
    else:
        monkeypatch.setenv("P2_AUTORUN_LEGACY", legacy)
    app, events = _autorun_app(monkeypatch, bib=bib)

    asyncio.run(M.App._autorun(app, "checkbib"))

    assert ("open_bib", "normalize", {"source": "autorun"}) in events
    assert ("normalize_built",) in events
    assert not any(event[0] in ("single_built", "single_run", "wait") for event in events)
    if bib:
        assert ("normalize_field", "bib_returned", bib) in events
        assert ("normalize_run",) in events
    else:
        assert ("autorun_normalize_ready", {"bib": "", "ran": False}) in events
        assert not any(event[0] == "normalize_run" for event in events)


@pytest.mark.parametrize("flow", ["convert", "proofcheck"])
@pytest.mark.parametrize("legacy", ["", "1"])
def test_single_autorun_preserves_flow_with_legacy_flag(monkeypatch, flow, legacy):
    monkeypatch.setenv("P2_AUTORUN_LEGACY", legacy)
    app, events = _autorun_app(monkeypatch, initial_flow=(
        "proofcheck" if flow == "convert" else "convert"))

    asyncio.run(M.App._autorun(app, flow))

    if flow == "convert":
        assert ("single_run", "convert") in events
        assert ("wait",) in events
    else:
        assert not any(event[0] == "single_run" for event in events)
        assert not any(event[0] == "wait" for event in events)
        assert ("autorun_legacy_navigation", {"target": "proofcheck", "route": "single:convert"}) in events
    assert not any(event[0] in ("open_bib", "normalize_run") for event in events)
    if flow == "convert":
        assert app.pages["single"].fields["single_source"] == "anonymous.tex"
        assert app.pages["single"].fields["single_out"] == "anonymous-out"
        assert "proof_tex" not in app.pages["single"].fields
    else:
        assert app.pages["single"].fields == {}


@pytest.mark.parametrize("state", ["run_seen", "running"])
def test_checkbib_autorun_waits_for_started_run(monkeypatch, state):
    monkeypatch.setenv("P2_AUTORUN_LEGACY", "1")
    app, events = _autorun_app(monkeypatch, bib="anonymous.bib")
    setattr(app, state, True)

    asyncio.run(M.App._autorun(app, "checkbib"))

    assert ("normalize_run",) in events
    assert ("wait",) in events


def test_run_call_accepts_stdin_text():
    import inspect
    params = inspect.signature(EB.run_call).parameters
    assert "stdin_text" in params and params["stdin_text"].default is None
