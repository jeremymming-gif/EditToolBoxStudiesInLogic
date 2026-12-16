"""B-400 · 设置页「立即保存」按「未保存的用户设置改动」启用/禁用。

锁：
1. 干净态（含 navigate 写 last_route/last_page/nav_open、窗口/最近/表单等运行态）
   按钮 `disabled is True` + 「所有设置已保存」。
2. 用户改动（paths.*、form.log_filter、form.log_follow、ai.key）→ enabled + 「有未保存改动」。
3. 保存成功 → disabled；保存失败 → 保持 enabled（可重试）。
4. 改回上次保存的值 → disabled（快照比较，不是一次性置位）。
5. 运行态键不脏；form.log_filter / form.log_follow 白名单放行。
6. 刷新接线：on_show/activate、_save_settings、_path_field._typed、
   settings_shell 的 log_filter/log_follow、ai_panel 的 ai.key 输入、main.persist 成败。
7. 仍只有一个「立即保存」按钮；`store.dirty` sticky 语义不变。
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import flet as ft
import pytest

import main as M
from services import settings_store as SS
from ui import ai_panel as AI_PANEL
from ui import pages as P
from ui import settings_shell as SHELL
from ui.tokens import Tokens


# ── 夹具 ────────────────────────────────────────────────────────────────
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


def _save_buttons(root) -> list:
    return [control for control in _walk(root)
            if isinstance(control, ft.FilledButton)
            and control.content == "立即保存"]


def _store(tmp_path: Path) -> SS.SettingsStore:
    store = SS.SettingsStore(path=tmp_path / "settings.json")
    store.load()
    return store


class _App:
    """够 SettingsPage.build()/activate() 用的假壳 + 真实 SettingsStore 语义。

    `save_settings` 只做 main.App 的写运行态 + store.save()，**不**刷新按钮：
    这样 `_save_settings()` 自身必须负责成功/失败后的刷新。
    """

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
        self.pages: dict = {}
        self.current_page_key = "settings"
        self.current_route = "settings"
        self.nav_open = {"page": "settings", "group": ""}
        self.mark = lambda event, **fields: self.marked.append((event, fields))
        self.toast = lambda message: self.toasts.append(message)
        self.copy_text = lambda *args, **kwargs: None
        self.open_path = lambda *args, **kwargs: None
        self.browse_field = lambda *args, **kwargs: None
        self.on_theme_switch = lambda *args, **kwargs: None
        self.set_zoom = lambda value: None
        self.set_button_palette = lambda value: None
        self.set_check_done = lambda value: None
        self.set_tray_enabled = lambda value: None
        self.redetect_engine = lambda: None
        self.persist = lambda: True

    def save_settings(self, *, toast: bool = False) -> bool:
        self.store.set("last_page", self.current_page_key)
        self.store.set("last_route", self.current_route or "home")
        self.store.set("nav_open", dict(self.nav_open))
        try:
            self.store.save()
        except OSError:
            return False
        if toast:
            self.toast("设置已保存")
        return True


@pytest.fixture
def page_env(tmp_path, monkeypatch):
    monkeypatch.setattr(SHELL, "log_buffer", lambda app: app.log_buffer)
    store = _store(tmp_path)
    app = _App(store)
    page = P.SettingsPage(app)
    root = page.build()
    app.pages["settings"] = page
    return app, page, root, store


def _button(page, root) -> ft.FilledButton:
    buttons = _save_buttons(root)
    assert len(buttons) == 1
    return buttons[0]


# ── 1. 干净态 / 脏态 / 保存成败 / 改回原值 ─────────────────────────────
def test_clean_after_load_button_disabled_and_says_saved(page_env):
    _app, page, root, _store_obj = page_env
    button = _button(page, root)
    page.on_show()
    assert button.disabled is True
    assert "所有设置已保存" in _texts(page._dirty_slot)
    assert "有未保存改动" not in _texts(page._dirty_slot)


def test_typing_path_enables_button_and_refreshes_immediately(page_env):
    app, page, root, store = page_env
    button = _button(page, root)
    original = store.get("paths.notes_repo", "")
    assert original == ""

    page._path_field("notes_repo", "私有笔记仓")
    field = page.fields["notes_repo"][0]
    field.value = "  /tmp/typed-notes  "
    field.on_change(SimpleNamespace(control=field))

    assert store.get("paths.notes_repo") == "/tmp/typed-notes"
    assert button.disabled is False
    assert "有未保存改动" in _texts(page._dirty_slot)


def test_save_success_disables_button(page_env):
    app, page, root, store = page_env
    button = _button(page, root)
    store.set("paths.notes_repo", "/tmp/notes")
    page._refresh_dirty_status()
    assert button.disabled is False

    page._save_settings()
    assert button.disabled is True
    assert "所有设置已保存" in _texts(page._dirty_slot)
    assert store.get("paths.notes_repo") == "/tmp/notes"


def test_save_failure_keeps_button_enabled(page_env, monkeypatch):
    app, page, root, store = page_env
    button = _button(page, root)
    store.set("paths.notes_repo", "/tmp/notes")
    page._refresh_dirty_status()
    assert button.disabled is False

    def _boom(self):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(SS.SettingsStore, "save", _boom)
    page._save_settings()
    assert button.disabled is False
    assert "有未保存改动" in _texts(page._dirty_slot)

    # 恢复写盘后可直接重试成功并回禁用。
    monkeypatch.undo()
    page._save_settings()
    assert button.disabled is True
    assert "所有设置已保存" in _texts(page._dirty_slot)


def test_reverting_change_to_saved_value_disables_button(page_env):
    app, page, root, store = page_env
    button = _button(page, root)
    saved = store.get("paths.notes_repo", "")
    store.set("paths.notes_repo", "/tmp/notes")
    page._refresh_dirty_status()
    assert button.disabled is False

    store.set("paths.notes_repo", saved)
    page._refresh_dirty_status()
    assert button.disabled is True
    assert "所有设置已保存" in _texts(page._dirty_slot)
    # 快照比较：再次改动仍会重新启用。
    store.set("paths.notes_repo", "/tmp/notes-2")
    page._refresh_dirty_status()
    assert button.disabled is False


def test_store_dirty_stays_sticky_while_unsaved_judgement_is_value_based(page_env):
    app, page, root, store = page_env
    assert store.has_unsaved_changes() is False
    store.set("paths.notes_repo", "/tmp/notes")
    assert store.dirty is True
    assert store.has_unsaved_changes() is True
    assert store.save() is True
    assert store.dirty is False
    assert store.has_unsaved_changes() is False


# ── 2. 运行态键不脏；白名单放行 ─────────────────────────────────────────
@pytest.mark.parametrize("key,value", [
    ("last_page", "bib"),
    ("last_route", "bib:query"),
    ("nav_open", {"page": "bib", "group": "read"}),
    ("window.left", 100),
    ("window.top", 50),
    ("recent.single_source", "/tmp/a.tex"),
    ("form.bib_mode", "query"),
    ("form.metadata_draft", '{"a": 1}'),
    ("bib_view", "query"),
    ("bib_group_memory", {"read": "query"}),
    ("bib_focus_key", "abc"),
    ("bib_nav_origin", "overview"),
    ("bib_query_mode", "all"),
    ("bib_query_text", "hello"),
    ("bib_dupes_sel", "a|b"),
    ("bib_dupes_sort", "title"),
    ("bib_fieldfix_registry", {"x": 1}),
    ("bib_fieldfix_q", "typo"),
    ("bib_ai.active_library", {"task": "x"}),
    ("bib_ai.style", "apa"),
    ("single_flow", "proofcheck"),
    ("issue_state", {"step": "overview"}),
    ("ui_scale_version", 2),
    ("updated_at", "2026-12-15T00:00:00"),
    ("version", 2),
    ("options.cleantemp_dry_run", True),
    ("options.cleantemp_dry_run_migrated", True),
])
def test_runtime_keys_do_not_enable_button(page_env, key, value):
    _app, page, root, store = page_env
    button = _button(page, root)
    store.set(key, value)
    page._refresh_dirty_status()
    assert store.has_unsaved_changes() is False, key
    assert button.disabled is True, key
    assert "所有设置已保存" in _texts(page._dirty_slot)
    assert "有未保存改动" not in _texts(page._dirty_slot)


@pytest.mark.parametrize("key,value,original", [
    ("form.log_filter", "error", "all"),
    ("form.log_follow", False, True),
])
def test_persisted_form_preferences_are_user_changes(page_env, key, value, original):
    _app, page, root, store = page_env
    button = _button(page, root)
    store.set(key, value)
    page._refresh_dirty_status()
    assert store.has_unsaved_changes() is True
    assert button.disabled is False
    assert "有未保存改动" in _texts(page._dirty_slot)

    store.set(key, original)
    page._refresh_dirty_status()
    assert button.disabled is True
    assert "所有设置已保存" in _texts(page._dirty_slot)


def test_ai_key_typing_counts_as_user_change(page_env):
    app, page, root, store = page_env
    button = _button(page, root)
    store.set("ai.key", "sk-new-key")
    page._refresh_dirty_status()
    assert store.has_unsaved_changes() is True
    assert button.disabled is False


# ── 3. 刷新接线 ─────────────────────────────────────────────────────────
def test_refresh_after_success_and_failure_via_main_persist(page_env, monkeypatch):
    app, page, root, store = page_env
    button = _button(page, root)

    main_app = M.App.__new__(M.App)
    main_app.store = store
    main_app.pages = {"settings": page}
    main_app.marked = []
    main_app.mark = lambda event, **fields: main_app.marked.append((event, fields))
    main_app.toasts = []
    main_app.toast = lambda message: main_app.toasts.append(message)

    store.set("paths.notes_repo", "/tmp/notes")
    page._refresh_dirty_status()
    assert button.disabled is False

    def _boom(self):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(SS.SettingsStore, "save", _boom)
    assert main_app.persist() is False
    assert button.disabled is False
    assert "有未保存改动" in _texts(page._dirty_slot)

    monkeypatch.undo()
    assert main_app.persist() is True
    assert button.disabled is True
    assert "所有设置已保存" in _texts(page._dirty_slot)


def test_shell_log_filter_and_follow_typing_refresh_button(page_env):
    app, page, root, store = page_env
    button = _button(page, root)
    page.activate("diagnostics")

    SHELL._set_filter(page, "error")
    assert store.get("form.log_filter") == "error"
    assert button.disabled is False
    assert "有未保存改动" in _texts(page._dirty_slot)

    SHELL._set_filter(page, "all")
    assert button.disabled is True

    # 自动跟随开关：控件 on_change 直接刷新按钮态。
    page.log_follow.value = False
    page.log_follow.on_change(SimpleNamespace(control=page.log_follow))
    assert store.get("form.log_follow") is False
    assert button.disabled is False
    page.log_follow.value = True
    page.log_follow.on_change(SimpleNamespace(control=page.log_follow))
    assert button.disabled is True


def test_ai_panel_key_typing_refreshes_button(page_env):
    app, page, root, store = page_env
    button = _button(page, root)

    class _FakeAiSettings:
        def __init__(self, app):
            self.app = app
            self._key_label = None
            self.updated: list = []

        def _safe_update(self, *controls):
            self.updated.append(controls)

        _event_text = staticmethod(AI_PANEL.AiSettings._event_text)

    fake = _FakeAiSettings(app)
    AI_PANEL.AiSettings._on_key_typing(
        fake, SimpleNamespace(control=SimpleNamespace(value="  sk-typed  ")))
    assert store.get("ai.key") == "sk-typed"
    assert button.disabled is False
    assert "有未保存改动" in _texts(page._dirty_slot)


def test_navigate_like_writes_keep_button_clean_and_one_save_button(page_env):
    app, page, root, store = page_env
    page.activate("")
    page.activate("paths")
    page.on_show()
    # 模拟 main.navigate() 的每次运行态写入
    store.set("last_route", "settings:paths")
    store.set("last_page", "settings")
    store.set("nav_open", {"page": "settings", "group": ""})
    page.on_show()

    assert len(_save_buttons(root)) == 1
    assert _button(page, root).disabled is True
    assert "所有设置已保存" in _texts(page._dirty_slot)


def test_build_and_activate_keep_single_save_button_enabled_state(page_env):
    app, page, root, store = page_env
    assert len(_save_buttons(root)) == 1
    store.set("paths.notes_repo", "/tmp/notes")
    for view in ("", "appearance", "paths", "diagnostics", "ai", "engine"):
        page.activate(view)
        assert len(_save_buttons(root)) == 1
        assert _button(page, root).disabled is False
        assert "有未保存改动" in _texts(page._dirty_slot)


# ── 8. CONCERN-1：状态行「未保存改动」与按钮同一判定 ─────────────────────
def test_status_row_unsaved_uses_same_judgement_as_button(tmp_path, monkeypatch):
    """navigate() 写 last_route/last_page/nav_open 后 store.dirty 为 True（sticky），
    但用户设置没变：状态行「未保存改动」必须与头部文案/按钮同源显示「无」+ disabled；
    改了 paths 后两边一起变「有」+ enabled。"""
    monkeypatch.setattr(SHELL, "log_buffer", lambda app: app.log_buffer)
    store = _store(tmp_path)
    app = _App(store)
    # 模拟 main.navigate()：每次导航都写运行态键（store.dirty sticky → True）
    store.set("last_route", "settings:engine")
    store.set("last_page", "settings")
    store.set("nav_open", {"page": "settings", "group": "engine"})
    assert store.dirty is True
    assert store.has_unsaved_changes() is False

    page = P.SettingsPage(app)
    root = page.build()
    app.pages["settings"] = page
    page.activate("engine")

    button = _button(page, root)
    ctl = page._status_value_ctls["未保存改动"]
    assert ctl.value == "无"
    assert button.disabled is True
    assert "所有设置已保存" in _texts(page._dirty_slot)
    # 状态行与 _status_rows() 的现取值也一致
    assert dict((label, value) for label, value, _m in page._status_rows())["未保存改动"] == "无"

    # 用户改了 paths.* → 状态行「有」+ 按钮 enabled
    store.set("paths.notes_repo", "/tmp/notes")
    page.on_show()
    assert ctl.value == "有（保存后写入设置文件）"
    assert button.disabled is False
    assert "有未保存改动" in _texts(page._dirty_slot)

    # 改回原值（notes_repo 默认空串）→ 两边一起回到干净
    store.set("paths.notes_repo", "")
    page.on_show()
    assert store.has_unsaved_changes() is False
    assert ctl.value == "无"
    assert button.disabled is True
