"""B-401 · 设置页三处跟随修复（2026-12-16）回归测试。

1. `Select` 选值后把 chrome 推到 UI（日志级别标签即时刷新）；未挂页安全跳过。
2. 「引用库偏好」成为设置壳子视图 `settings:bib`（唯一「先查引用库」开关，接 B-400 脏态）。
3. `_run_focus_safely` 对离树控件静默跳过；真正意外异常仍记 `nav_focus_error`。
"""
from __future__ import annotations

import asyncio
import weakref
from pathlib import Path
from types import SimpleNamespace

import flet as ft
import pytest

import main as M
from services import settings_store as SS
from ui import bib_prefs as BP
from ui import components as C
from ui import ia_map as IA
from ui import pages as P
from ui import settings_detail as SD
from ui import settings_shell as SHELL
from ui.tokens import Tokens


def _walk(control):
    yield control
    for attr in ("controls", "content"):
        child = getattr(control, attr, None)
        if isinstance(child, (list, tuple)):
            for item in child:
                if isinstance(item, ft.Control):
                    yield from _walk(item)
        elif isinstance(child, ft.Control):
            yield from _walk(child)


def _texts(control) -> list[str]:
    return [str(item.value) for item in _walk(control)
            if isinstance(getattr(item, "value", None), str)]


# ── 1. Select chrome 即时刷新 ────────────────────────────────────────────
class _RecordingPage(ft.Page):
    """只记录 update 调用的 ft.Page 子类（isinstance 检查与真实 page 链均成立）。"""

    def __init__(self) -> None:
        self.calls: list = []
        self.probe = lambda: None

    def update(self, *controls) -> None:
        self.calls.append((tuple(controls), self.probe()))


def _mounted(select):
    page = object.__new__(_RecordingPage)
    page.calls = []
    page.probe = lambda: select._value_text.value
    select._parent = weakref.ref(page)
    assert select.page is page
    return page


def test_select_pick_refreshes_label_and_pushes_update_after_chrome_sync():
    t = Tokens("light", 1.0, 96)
    picked = []
    sel = C.select(
        t, value="all",
        options=[("all", "全部"), ("error", "错误"), ("warn", "警告")],
        on_select=lambda e: picked.append((e.control, e.data)),
    )
    page = _mounted(sel)

    sel.items[1].on_click(SimpleNamespace())

    assert sel.value == "error"
    assert sel._value_text.value == "错误"
    assert picked == [(sel, "error")]
    assert len(page.calls) == 1
    controls, label_at_update = page.calls[0]
    assert controls == (sel,)
    assert label_at_update == "错误", "update 发出时 chrome 必须已是新文案"


def test_select_value_change_unmounted_is_silent_and_keeps_label_in_sync():
    t = Tokens("light", 1.0, 96)
    sel = C.select(t, value="all", options=[("all", "全部"), ("error", "错误")])
    sel.value = "error"
    assert sel.value == "error" and sel._value_text.value == "错误"
    sel.options = [("warn", "警告")]
    assert sel.value == "error" and sel._value_text.value == "error"
    sel._pick("warn")()
    assert sel.value == "warn" and sel._value_text.value == "警告"


class _DictStore:
    def __init__(self, data: dict) -> None:
        self.data = data

    def get(self, key: str, default=None):
        node = self.data
        for part in str(key).split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, key: str, value) -> None:
        node = self.data
        parts = str(key).split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value


def test_logs_level_pick_refreshes_label_store_filter_and_dirty_state(monkeypatch):
    t = Tokens("light", 1.0, 96)
    buffer = SHELL.LogBuffer()
    buffer.add("INFO line", "info")
    buffer.add("ERROR line", "error")
    store = _DictStore({"form": {"log_filter": "all", "log_follow": True}})
    app = SimpleNamespace(store=store, log_buffer=buffer)
    monkeypatch.setattr(SHELL, "log_buffer", lambda _app: _app.log_buffer)
    refreshed = []
    page = SimpleNamespace(
        t=t, app=app, page=SimpleNamespace(update=lambda *a: None),
        _refresh_dirty_status=lambda: refreshed.append(True),
    )

    card = SHELL.logs_card(page)
    sel = page.log_filter
    rec = _mounted(sel)
    assert sel._value_text.value == "全部"

    sel.items[1].on_click(SimpleNamespace())

    assert sel.value == "error"
    assert sel._value_text.value == "错误"
    assert store.get("form.log_filter") == "error"
    assert refreshed, "选后必须刷新「立即保存」脏态"
    shown = "\n".join(_texts(page.log_list))
    assert "ERROR line" in shown and "INFO line" not in shown
    assert "共 2 行" in page.log_meta.value
    assert rec.calls and rec.calls[0][0] == (sel,)
    assert card is not None


# ── 2. 引用库偏好 = settings:bib ─────────────────────────────────────────
def test_settings_bib_view_is_derived_from_ia_map_and_bib_deeplink_remains():
    assert IA.view_label("settings", "bib") == "引用库偏好"
    labels = IA.route_labels("settings:bib")
    assert labels["title"] == "引用库偏好"
    assert labels["group_label"] == "引用库"
    assert labels["crumb"] == "设置 / 引用库 / 引用库偏好"
    groups = IA.group_views("settings")
    assert [group["key"] for group in groups] == ["general", "ai", "bib"]
    assert groups[-1]["label"] == "引用库"
    assert [view["key"] for view in groups[-1]["views"]] == ["bib"]
    assert [view["label"] for view in groups[-1]["views"]] == ["引用库偏好"]
    assert "settings:bib" in IA.all_routes()
    assert IA.normalize_route("settings:bib") == ("settings", "bib")
    # bib:settings 深链仍解析到引用库独立页。
    assert IA.normalize_route("bib:settings") == ("bib", "settings")


class _App:
    """够 SettingsPage.build()/activate()/_save_settings() 用的最小假壳 + 真 SettingsStore。"""

    def __init__(self, store: SS.SettingsStore) -> None:
        self.store = store
        self.page = SimpleNamespace(
            run_task=lambda *args, **kwargs: None,
            update=lambda: None,
            show_dialog=lambda *args, **kwargs: None,
            pop_dialog=lambda: None,
            set_clipboard=lambda *args, **kwargs: None,
            platform="macos",
        )
        self.t = Tokens("light", 1.0, 96)
        self.engine_status = SimpleNamespace(
            ok=True, version="1.8.0", engine_dir="/tmp/engine", problems=[],
            describe=lambda: "源码引擎 · /tmp/engine",
        )
        self.effective_zoom = 1.0
        self.max_zoom = 1.5
        self.button_palette = "c"
        self.tray_enabled = False
        self.app_version = "test-version"
        self.flet_version = "test-flet"
        self.python_version = "test-python"
        self.window_w, self.window_h, self.dpi = 1160, 780, 96
        self.log_buffer = SHELL.LogBuffer()
        self.marked: list = []
        self.toasts: list[str] = []
        self.mark = lambda event, **fields: self.marked.append((event, fields))
        self.toast = lambda message: self.toasts.append(message)
        self.persist = lambda: self.store.save()

    def save_settings(self, *, toast: bool = False) -> bool:
        return self.store.save()


def _real_store(tmp_path: Path) -> SS.SettingsStore:
    store = SS.SettingsStore(path=tmp_path / "settings.json")
    store.load()
    return store


def _save_button(root) -> ft.FilledButton:
    buttons = [c for c in _walk(root) if isinstance(c, ft.FilledButton)
               and c.content == "立即保存"]
    assert len(buttons) == 1
    return buttons[0]


def _only_switch(control) -> ft.Switch:
    switches = [c for c in _walk(control) if isinstance(c, ft.Switch)]
    assert len(switches) == 1
    return switches[0]


def _fire_switch(switch, value: bool) -> None:
    switch.value = value
    switch.on_change(SimpleNamespace(control=switch))


def test_settings_bib_view_has_shell_header_back_and_single_lookup_switch(
        tmp_path, monkeypatch):
    monkeypatch.setattr(SHELL, "log_buffer", lambda app: app.log_buffer)
    app = _App(_real_store(tmp_path))
    page = P.SettingsPage(app)
    page.build()
    page.activate("bib")
    assert page._active_view == "bib"
    content = page._content_slot.content
    texts = _texts(content)
    assert "引用库偏好" in texts
    assert "设置 / 引用库 / 引用库偏好" in texts
    assert "先查引用库" in texts
    assert BP.LOOKUP_HINT in texts
    back = [c for c in _walk(content) if isinstance(c, ft.TextButton)
            and (c.content == "返回设置" if isinstance(c.content, str)
                 else getattr(c.content, "value", None) == "返回设置")]
    assert len(back) == 1
    switch = _only_switch(content)
    assert switch.value is True, "bibdb.lookup_enabled 缺省为 True"


def test_settings_bib_switch_defaults_true_without_bibdb_key():
    t = Tokens("light", 1.0, 96)
    calls = []
    store = _DictStore({})
    page = SimpleNamespace(t=t, app=SimpleNamespace(store=store),
                           _refresh_dirty_status=lambda: calls.append("refresh"))
    view = SD._bib(page)
    switch = _only_switch(view)
    assert switch.value is True
    assert "先查引用库" in _texts(view)
    assert BP.LOOKUP_HINT in _texts(view)
    _fire_switch(switch, False)
    assert store.get("bibdb.lookup_enabled") is False
    assert calls == ["refresh"]


def test_settings_bib_switch_drives_b400_unsaved_state_and_save(tmp_path, monkeypatch):
    monkeypatch.setattr(SHELL, "log_buffer", lambda app: app.log_buffer)
    store = _real_store(tmp_path)
    app = _App(store)
    page = P.SettingsPage(app)
    root = page.build()
    button = _save_button(root)
    assert button.disabled is True
    assert "所有设置已保存" in _texts(page._dirty_slot)
    assert store.has_unsaved_changes() is False

    page.activate("bib")
    switch = _only_switch(page._content_slot.content)

    _fire_switch(switch, False)
    assert store.get("bibdb.lookup_enabled") is False
    assert store.has_unsaved_changes() is True
    assert button.disabled is False
    assert "有未保存改动" in _texts(page._dirty_slot)

    # 改回原值 → 回干净态（快照比较，不是一次性置位）。
    _fire_switch(switch, True)
    assert store.has_unsaved_changes() is False
    assert button.disabled is True
    assert "所有设置已保存" in _texts(page._dirty_slot)

    # 再改 + 立即保存 → 落盘并回干净态。
    _fire_switch(switch, False)
    assert button.disabled is False
    page._save_settings()
    assert store.get("bibdb.lookup_enabled") is False
    assert store.has_unsaved_changes() is False
    assert button.disabled is True
    assert "所有设置已保存" in _texts(page._dirty_slot)

    reloaded = SS.SettingsStore(path=tmp_path / "settings.json")
    reloaded.load()
    assert reloaded.get("bibdb.lookup_enabled") is False


# ── 2b. B-401 delta：帮助文案与跨入口旧页刷新 ─────────────────────────────
def test_help_copy_lists_ten_settings_pages_including_bib_pref():
    from ui import help_content as HC
    entry = next(row for row in HC.ENTRIES if row[0] == "设置中心")
    text = entry[2]
    assert "九个设置页" not in text
    assert "十个设置页" in text
    assert "引用库偏好" in text
    views = [view for group in IA.group_views("settings") for view in group["views"]]
    assert len(views) == 10
    for view in views:
        assert view["label"] in text, view["key"]


class _BibHost:
    """BibPrefsView 的最小宿主（同 test_b116_bib_prefs._Host）；store 用真实 SettingsStore。"""

    def __init__(self, app, store, db_path: str) -> None:
        self.app = app
        self.store = store
        self.t = app.t
        self.page = None
        self.stats_data = {"db": db_path}
        self.marked: list = []

    def mark(self, event, **fields):
        self.marked.append((event, fields))

    def notify(self, message: str) -> None:
        pass


def test_bib_prefs_activate_after_settings_shell_save_refreshes_visible_switch(
        tmp_path, monkeypatch):
    """跨入口回归：bib:settings 已加载过 → settings:bib 存 False → 回 bib:settings 可见开关为 False。

    BibHost._ensure_loaded 对已存在视图只调用 view.activate()；stats 已有时它走
    `_load_form()` 分支，必须把新值重画到树上的 Switch。
    """
    monkeypatch.setattr(SHELL, "log_buffer", lambda app: app.log_buffer)
    stats = {"db": str(tmp_path / "bib_db" / "bibliography.jsonl"), "records": 3,
             "aliases": {"total": 1}, "bytes": 10}
    monkeypatch.setattr(BP.EB, "read_json_command",
                        lambda call, **kw: {"ok": True, "json": stats, "code": 0,
                                            "stderr": ""})
    monkeypatch.setattr(BP.GIT, "status",
                        lambda db="", *, notes_repo="": {"ok": True, "head": "abc1234",
                                                         "branch": "main",
                                                         "dirty_db": False,
                                                         "dirty_other": False})
    store = _real_store(tmp_path)
    store.set("bibdb.lookup_enabled", True)
    store.save()
    app = _App(store)

    # 1) 先访问 bib:settings：真实 BibPrefsView 加载完统计并建树（此时 True）。
    host = _BibHost(app, store, stats["db"])
    view = BP.BibPrefsView(host)
    asyncio.run(view._load())
    root = view.build()
    assert view.stats, "bib:settings 必须已加载过统计（activate 才会走 _load_form 分支）"
    assert _only_switch(root).value is True

    # 2) 再进 settings:bib，把同一 store 的开关改 False 并「立即保存」。
    shell_page = P.SettingsPage(app)
    shell_page.build()
    shell_page.activate("bib")
    shell_switch = _only_switch(shell_page._content_slot.content)
    assert shell_switch.value is True
    _fire_switch(shell_switch, False)
    shell_page._save_settings()
    assert store.get("bibdb.lookup_enabled") is False
    assert store.has_unsaved_changes() is False

    # 3) 回 bib:settings（BibHost._ensure_loaded → view.activate()）：可见 Switch 必须是 False。
    view.activate()
    assert view.lookup_enabled is False
    assert view.saved_lookup_enabled is False
    assert view._dirty() is False, "_load_form 之后的基线必须干净（不制造假脏态）"
    assert _only_switch(view._root).value is False, "重新激活后可见开关必须显示已保存的新值"


# ── 3. nav focus 离树静默 ────────────────────────────────────────────────
def test_focus_target_safely_skips_detached_flet_control_without_marker():
    field = ft.TextField()
    called: list = []
    field.focus = lambda: called.append(True)
    app = M.App.__new__(M.App)
    app.marks = []
    app.mark = lambda event, **fields: app.marks.append((event, fields))

    asyncio.run(M.App._focus_target_safely(app, field, "single"))

    assert called == [], "离树控件不应再调用 focus"
    assert app.marks == []


def test_focus_target_safely_swallows_detached_race_without_marker():
    async def _detached():
        raise RuntimeError("Control must be added to the page first")

    app = M.App.__new__(M.App)
    app.marks = []
    app.mark = lambda event, **fields: app.marks.append((event, fields))

    asyncio.run(M.App._focus_target_safely(
        app, SimpleNamespace(focus=_detached), "single"))

    assert app.marks == []


def test_focus_target_safely_still_marks_unexpected_errors():
    async def _boom():
        raise RuntimeError("session closed")

    app = M.App.__new__(M.App)
    app.marks = []
    app.mark = lambda event, **fields: app.marks.append((event, fields))

    asyncio.run(M.App._focus_target_safely(
        app, SimpleNamespace(focus=_boom), "single"))

    assert app.marks
    assert app.marks[-1][0] == "nav_focus_error"
    assert "session closed" in app.marks[-1][1]["error"]
