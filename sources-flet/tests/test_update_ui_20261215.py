"""B-399 / v1.7.6 UI 契约：手动检查 / 自动安装开关 / 自动更新流程 / AI 探测 TLS。

只做控件与回调层的假壳测试，不联网、不建窗口、不碰真实安装包。
覆盖：
a) 高级区「检查更新」按钮 → `start_update_check(manual=True)`，状态 `检查中…`。
b) manual 忽略 `enabled` 开关；四种固定状态文案映射；失败可见且不崩。
c) 自动安装开关默认值（macOS 开 / Windows 关）与 on_change 写
   `options.update_auto_install`。
d) 首页横幅按钮：自动可用且开启 →「立即更新」；否则「查看更新」。
e) 自动路径：点击 → 确认框 → to_thread 下载/安装 → `update_install` mark → 关窗；
   失败 → 错误框 + 原因 +「打开下载页」。
f) `probe_ai_api` 的 `urlopen` 收到 `context=...`，401/403 提示检查方向并保留状态码。
g) 自动路径进度框：确认后立即弹模态进度框（ProgressBar + 状态文本）；工作线程里的
   on_progress / on_stage 经 `page.run_task` 调度回事件循环改文案
   （「下载中 N%」→「校验中…」→「安装中…」）；成功/失败都先收起进度框；
   在途标志 `_auto_update_running` 挡重入，结束后复位；进度调度失败不打断更新。
h) 启动检查统一走 `start_update_check(manual=False)`（启动在途时手动检查被忽略）；
   after_boot 受保护地调用 `cleanup_stale_staging(24)`，清理异常不影响启动。
"""
from __future__ import annotations

import asyncio
import ssl
import threading
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import flet as ft
import pytest

import main as M
from services import update_check as UC
from services import update_install as UINST
from ui import components as C
from ui import pages as P
from ui import settings_shell as SHELL
from ui import settings_detail as SD  # noqa: F401  （高级区由它构建）

from test_update_check import (
    FakeHome,
    FakeStore,
    _click,
    _home_app,
    _settings_app,
    _t,
    _texts,
    _walk,
)

SHA = "a" * 64


@pytest.fixture(autouse=True)
def _clean_dialog_stack():
    C._open_dialogs.clear()
    yield
    C._open_dialogs.clear()


@pytest.fixture(autouse=True)
def _ui_tests_package_import_path(monkeypatch):
    # Reuse the existing settings fixtures, which import `app.ui` while conftest
    # exposes `ui`; make both package forms importable when run in isolation.
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))


def _buttons(control) -> list:
    nodes: list = []
    _walk(control, nodes)
    return [n for n in nodes if isinstance(
        n, (ft.OutlinedButton, ft.FilledButton, ft.TextButton, ft.ElevatedButton))]


def _banner(version="v1.8.0", *, sha=True) -> dict:
    info = {"version": version, "macos": "https://x/m.zip",
            "windows": "https://x/w.zip"}
    if sha:
        info["macos_sha256"] = SHA
        info["windows_sha256"] = SHA
    return info


# ── a) 设置「高级」区：手动检查按钮 / 状态文本 ──────────────────────────────
def _advanced_page(tmp_path):
    app = _settings_app(tmp_path)
    app.start_calls = []
    app.start_update_check = lambda manual=True: app.start_calls.append(manual)
    page = P.SettingsPage(app)
    page.ensure_built()
    page.activate("advanced")
    return app, page


def test_advanced_has_manual_check_button_and_initial_status(tmp_path):
    app, page = _advanced_page(tmp_path)
    button = page._update_check_button
    assert isinstance(button, ft.OutlinedButton)
    assert button.content == "检查更新"
    assert page._update_check_status.value == "—"
    assert "—" in _texts(page.root)


def test_manual_check_button_calls_start_with_manual_true_and_shows_running(tmp_path):
    app, page = _advanced_page(tmp_path)
    page._update_check_button.on_click(_click())
    assert app.start_calls == [True]
    assert page._update_check_status.value == "检查中…"
    assert "检查中…" in _texts(page.root)


def test_manual_check_without_start_method_reports_failure(tmp_path):
    """stub app 没有 start_update_check 时也不崩，状态可见「检查失败」。"""
    app = _settings_app(tmp_path)  # _SettingsApp 没有 start_update_check
    page = P.SettingsPage(app)
    page.ensure_built()
    page.activate("advanced")
    page._update_check_button.on_click(_click())
    assert page._update_check_status.value == "检查失败"
    assert any(event == "update_check_start_error" for event, _ in app.marked)


def test_show_update_check_status_updates_control_and_survives_rebuild(tmp_path):
    app, page = _advanced_page(tmp_path)
    page.show_update_check_status("发现新版本 v1.8.0")
    assert page._update_check_status.value == "发现新版本 v1.8.0"
    page.show_update_check_status("检查失败")
    assert page._update_check_status.value == "检查失败"
    # 切走再切回来（_advanced 重建）时保留最后一次状态文本。
    page.activate("")
    page.activate("advanced")
    assert page._update_check_status.value == "检查失败"


# ── b) manual 绕过 enabled / 结果映射 ───────────────────────────────────────
def _task_app(*, version="v1.7.3", enabled=False, home=None):
    statuses: list[str] = []
    app = SimpleNamespace(
        store=FakeStore({"options": {"update_check": enabled}}),
        page=SimpleNamespace(run_task=lambda *a, **k: None, update=lambda: None),
        app_version=version,
        pages={"settings": SimpleNamespace(show_update_check_status=statuses.append)},
        marks=[],
    )
    if home is not None:
        app.pages["home"] = home
    app.mark = lambda event, **fields: app.marks.append((event, fields))
    return app, statuses


def test_manual_check_bypasses_disabled_switch_and_maps_newer(monkeypatch):
    monkeypatch.delenv("P2_UPDATE_CHECK_JSON", raising=False)
    home = FakeHome()
    app, statuses = _task_app(enabled=False, home=home)
    fetched = []
    info = _banner("v1.8.0")

    def _fetch(*a, **k):
        fetched.append(1)
        return info

    monkeypatch.setattr(UC, "fetch_latest", _fetch)
    asyncio.run(M.App._update_check_task(app, manual=True))
    assert fetched == [1], "manual 必须绕过 enabled=False"
    fields = dict(app.marks)["update_check"]
    assert fields["manual"] is True
    assert fields["result"] == "newer"
    assert fields["latest"] == "v1.8.0"
    assert statuses == ["发现新版本 v1.8.0"]
    assert home.banners == [info]
    assert app._update_check_running is False


def test_startup_check_still_respects_disabled_switch(monkeypatch):
    monkeypatch.delenv("P2_UPDATE_CHECK_JSON", raising=False)
    app, statuses = _task_app(enabled=False)

    def _boom(*a, **k):
        raise AssertionError("关闭时不得联网")

    monkeypatch.setattr(UC, "fetch_latest", _boom)
    asyncio.run(M.App._update_check_task(app))
    assert app.marks == []
    assert statuses == []


@pytest.mark.parametrize(("version", "fetched", "expected_result", "expected_status"), [
    ("v1.7.3", {"version": "v1.8.0"}, "newer", "发现新版本 v1.8.0"),
    ("v1.8.0", {"version": "v1.8.0"}, "same", "已是最新版本"),
    ("v1.7.3", None, "unavailable", "检查失败"),
])
def test_manual_check_result_status_mapping(monkeypatch, version, fetched,
                                            expected_result, expected_status):
    monkeypatch.delenv("P2_UPDATE_CHECK_JSON", raising=False)
    app, statuses = _task_app(version=version, enabled=False)
    monkeypatch.setattr(UC, "fetch_latest", lambda *a, **k: fetched)
    asyncio.run(M.App._update_check_task(app, manual=True))
    fields = dict(app.marks)["update_check"]
    assert fields["result"] == expected_result
    assert fields["manual"] is True
    assert statuses[-1] == expected_status


def test_manual_check_fetch_exception_marks_error_and_shows_failure(monkeypatch):
    monkeypatch.delenv("P2_UPDATE_CHECK_JSON", raising=False)
    app, statuses = _task_app(enabled=False)

    def _boom(*a, **k):
        raise RuntimeError("network down")

    monkeypatch.setattr(UC, "fetch_latest", _boom)
    asyncio.run(M.App._update_check_task(app, manual=True))
    events = dict(app.marks)
    assert "update_check_error" in events
    assert "network down" in events["update_check_error"]["error"]
    assert events["update_check_error"]["manual"] is True
    assert statuses[-1] == "检查失败"


def test_manual_check_with_unknown_current_version_reports_failure(monkeypatch):
    monkeypatch.delenv("P2_UPDATE_CHECK_JSON", raising=False)
    app, statuses = _task_app(version="未知", enabled=True)
    monkeypatch.setattr(UC, "fetch_latest", lambda *a, **k: _banner("v1.8.0"))
    asyncio.run(M.App._update_check_task(app, manual=True))
    fields = dict(app.marks)["update_check"]
    assert fields["result"] == "unavailable"
    assert statuses[-1] == "检查失败"


def test_update_status_text_mapping_is_fixed():
    assert M.App._update_status_text("newer", "v1.8.0") == "发现新版本 v1.8.0"
    assert M.App._update_status_text("newer", "1.8.0") == "发现新版本 v1.8.0"
    assert M.App._update_status_text("same", "") == "已是最新版本"
    assert M.App._update_status_text("unavailable", "") == "检查失败"


def test_update_task_pushes_status_to_real_settings_page(monkeypatch, tmp_path):
    monkeypatch.delenv("P2_UPDATE_CHECK_JSON", raising=False)
    app = _settings_app(tmp_path)
    app.pages = {}
    page = P.SettingsPage(app)
    page.ensure_built()
    page.activate("advanced")
    app.pages["settings"] = page
    app.app_version = "v1.7.3"
    monkeypatch.setattr(UC, "fetch_latest", lambda *a, **k: _banner("v1.8.0"))
    asyncio.run(M.App._update_check_task(app, manual=True))
    assert page._update_check_status.value == "发现新版本 v1.8.0"
    assert page._update_check_status_text == "发现新版本 v1.8.0"


def test_start_update_check_schedules_and_guards_reentry(monkeypatch):
    monkeypatch.delenv("P2_UPDATE_CHECK_JSON", raising=False)
    tasks = []
    app = SimpleNamespace(
        store=FakeStore({"options": {"update_check": True}}),
        page=SimpleNamespace(
            run_task=lambda handler, *args, **kwargs: tasks.append((handler, args, kwargs))),
        app_version="v1.7.3",
        pages={},
        marks=[],
    )
    app.mark = lambda event, **fields: app.marks.append((event, fields))
    app._update_check_task = M.App._update_check_task
    M.App.start_update_check(app)
    assert len(tasks) == 1
    assert tasks[0][0] is M.App._update_check_task
    assert tasks[0][1] == (True,)
    assert app._update_check_running is True
    M.App.start_update_check(app)
    assert len(tasks) == 1, "检查未结束时不得重入"

    monkeypatch.setattr(UC, "fetch_latest", lambda *a, **k: None)
    asyncio.run(M.App._update_check_task(app, manual=True))
    assert app._update_check_running is False
    M.App.start_update_check(app)
    assert len(tasks) == 2


def test_start_update_check_without_run_task_marks_error_without_crash():
    statuses: list[str] = []
    app = SimpleNamespace(
        store=FakeStore(),
        page=SimpleNamespace(),  # 没有 run_task
        pages={"settings": SimpleNamespace(show_update_check_status=statuses.append)},
        marks=[],
    )
    app.mark = lambda event, **fields: app.marks.append((event, fields))
    M.App.start_update_check(app)
    assert app._update_check_running is False
    assert any(event == "update_check_error" for event, _ in app.marks)
    assert statuses == ["检查失败"]


# ── c) 自动安装开关 ────────────────────────────────────────────────────────
@pytest.mark.parametrize(("os_name", "expected"), [("posix", True), ("nt", False)])
def test_auto_install_default_follows_platform(monkeypatch, os_name, expected):
    monkeypatch.setattr(UC, "os", SimpleNamespace(name=os_name))
    assert UC.auto_install_default() is expected
    default_store = SimpleNamespace(get=lambda key, default=None: default)
    assert UC.auto_install_enabled(default_store) is expected


@pytest.mark.parametrize(("os_name", "expected"), [("posix", True), ("nt", False)])
def test_auto_install_switch_default_and_on_change_writes_option(
        monkeypatch, tmp_path, os_name, expected):
    monkeypatch.setattr(UC, "os", SimpleNamespace(name=os_name))
    app = _settings_app(tmp_path)
    writes = []

    def _set_option(key, value):
        writes.append((key, value))
        app.store.set("options." + key, value)

    app.set_option = _set_option
    page = P.SettingsPage(app)
    page.ensure_built()
    page.activate("advanced")
    switch = page._update_auto_switch
    assert isinstance(switch, ft.Switch)
    assert switch.value is expected
    assert UC.AUTO_INSTALL_OPTION_KEY == "update_auto_install"
    texts = _texts(page.root)
    assert any("自动下载并安装更新" in value for value in texts)
    assert any("macOS 默认开启" in value and "Windows 默认关闭" in value
               for value in texts)

    switch.on_change(SimpleNamespace(control=SimpleNamespace(value=not expected)))
    assert writes == [("update_auto_install", not expected)]
    assert app.store.get("options.update_auto_install") is (not expected)


# ── d) 首页横幅按钮 ─────────────────────────────────────────────────────────
def _home_with_banner(monkeypatch, info, *, option=None, can_install=True):
    app = _home_app()
    app.mark = lambda event, **fields: app.marks.append((event, fields))
    if option is not None:
        app.store.set("options.update_auto_install", option)
    monkeypatch.setattr(P.UINST, "can_self_install", lambda: can_install)
    home = P.HomePage(app)
    home.build()
    home.show_update_banner(info)
    return app, home


def test_banner_button_is_install_when_auto_ready_and_enabled(monkeypatch):
    app, home = _home_with_banner(monkeypatch, _banner(), option=True)
    assert home._auto_update_ready() is True
    assert home._update_banner_button.content == "立即更新"
    assert "立即更新" in home._update_banner_text.value
    assert home._update_banner_info["version"] == "v1.8.0"
    fields = [f for event, f in app.marks if event == "home_update_banner"][-1]
    assert fields["auto_install"] is True


@pytest.mark.parametrize(("option", "can_install", "sha"), [
    (False, True, True),   # 用户关闭自动安装
    (True, False, True),   # 非 frozen / 不可自装
    (True, True, False),   # 清单缺合法 sha256
])
def test_banner_button_falls_back_to_view_updates(monkeypatch, option, can_install, sha):
    app, home = _home_with_banner(
        monkeypatch, _banner(sha=sha), option=option, can_install=can_install)
    assert home._auto_update_ready() is False
    assert home._update_banner_button.content == "查看更新"
    assert "查看更新" in home._update_banner_text.value


# ── e) 自动更新：确认 → 下载安装 → 关窗；失败 → 可见错误框 ──────────────────
class _AutoPage:
    def __init__(self) -> None:
        self.updated = 0
        self.tasks: list = []
        self.dialogs: list = []
        self.popped = 0
        self.closed = 0
        self.window = SimpleNamespace(close=self._close)

    def update(self) -> None:
        self.updated += 1

    def run_task(self, handler, *args, **kwargs) -> None:
        self.tasks.append((handler, args, kwargs))

    def show_dialog(self, dialog) -> None:
        self.dialogs.append(dialog)

    def pop_dialog(self) -> None:
        self.popped += 1
        if self.dialogs:
            self.dialogs.pop()

    async def _close(self) -> None:
        self.closed += 1


class _AutoApp:
    def __init__(self, *, option=True) -> None:
        self.t = _t()
        self.page = _AutoPage()
        self.store = FakeStore({"options": {"update_check": True,
                                           "update_auto_install": option}})
        self.pages: dict = {}
        self.engine_status = SimpleNamespace(ok=True)
        self.app_version = "1.7.5"
        self.current_page_key = "home"
        self.marks: list = []

    def mark(self, event, **fields) -> None:
        self.marks.append((event, fields))


def _auto_home(monkeypatch, tmp_path, *, option=True):
    app = _AutoApp(option=option)
    exe = tmp_path / "Applications" / "SLCN.app" / "Contents" / "MacOS" / "SLCN"
    exe.parent.mkdir(parents=True)
    exe.write_text("", encoding="utf-8")
    monkeypatch.setattr(P, "sys", SimpleNamespace(platform="darwin", executable=str(exe)))
    monkeypatch.setattr(P.UINST, "can_self_install", lambda: True)
    home = P.HomePage(app)
    home.build()
    home.show_update_banner(_banner())
    assert home._update_banner_button.content == "立即更新"
    return app, home, exe


def _confirm_auto_update(monkeypatch, home, app) -> None:
    asyncio.run(home._open_update_url(_click()))
    assert app.page.tasks == [], "点击只弹确认框，确认前不下载"
    assert len(app.page.dialogs) == 1
    dialog = app.page.dialogs[-1]
    confirm = [b for b in dialog.actions if getattr(b, "content", None) == "立即更新"]
    assert confirm, "确认框必须带「立即更新」"
    confirm[0].on_click(_click())
    assert app.page.dialogs == [], "确认后关闭确认框"
    assert len(app.page.tasks) == 1
    handler, args, kwargs = app.page.tasks[0]
    assert handler == home._start_auto_update
    asyncio.run(handler(*args, **kwargs))


def test_auto_update_confirm_then_to_thread_install_and_close(monkeypatch, tmp_path):
    app, home, exe = _auto_home(monkeypatch, tmp_path)
    calls = []
    staged = tmp_path / "staged" / "SLCN.app"
    helper = tmp_path / "helper"

    async def fake_to_thread(func, *args, **kwargs):
        calls.append((func, args, kwargs))
        if func is UINST.download_and_stage:
            callback = kwargs.get("on_progress")
            if callback is not None:
                callback(50, 100)
            return staged
        if func is UINST.install_macos:
            return helper
        raise AssertionError(f"unexpected to_thread target: {func!r}")

    monkeypatch.setattr(P.asyncio, "to_thread", fake_to_thread)
    _confirm_auto_update(monkeypatch, home, app)

    funcs = [c[0] for c in calls]
    assert funcs == [UINST.download_and_stage, UINST.install_macos]
    assert calls[0][1] == (_banner(),)
    assert calls[0][2].get("on_progress") is not None
    bundle = exe.parents[2]
    assert bundle.name == "SLCN.app"
    assert calls[1][1] == (bundle, staged)

    events = [event for event, _ in app.marks]
    assert "update_download_progress" in events
    progress = [f for event, f in app.marks
                if event == "update_download_progress"][-1]
    assert progress["done"] == 50 and progress["total"] == 100
    assert progress["percent"] == 50
    install = [f for event, f in app.marks if event == "update_install"][-1]
    assert install["ok"] is True
    assert app.page.closed == 1, "成功后必须关窗退出以触发重启"
    assert len(app.page.dialogs) == 0, "成功路径不弹错误框"


def test_auto_update_failure_shows_error_dialog_with_download_action(
        monkeypatch, tmp_path):
    app, home, _exe = _auto_home(monkeypatch, tmp_path)

    async def failing_to_thread(func, *args, **kwargs):
        raise UINST.UpdateInstallError("download_failed: 网络中断")

    monkeypatch.setattr(P.asyncio, "to_thread", failing_to_thread)
    _confirm_auto_update(monkeypatch, home, app)

    events = dict(app.marks)
    assert "update_install_error" in events
    assert "download_failed" in events["update_install_error"]["error"]
    assert app.page.closed == 0, "失败时不得关窗退出"
    assert len(app.page.dialogs) == 1, "失败必须弹出可见错误框"
    dialog = app.page.dialogs[-1]
    title = getattr(dialog.title, "value", "")
    body = getattr(dialog.content.content, "value", "")
    assert "失败" in title
    assert "download_failed" in body, "错误框必须包含原因"
    labels = [getattr(b, "content", None) for b in dialog.actions]
    assert "关闭" in labels and "打开下载页" in labels

    launched = []

    class FakeLauncher:
        async def launch_url(self, url, **kwargs):
            launched.append(url)

    monkeypatch.setattr(P, "_new_url_launcher", lambda: FakeLauncher())
    open_button = [b for b in dialog.actions
                   if getattr(b, "content", None) == "打开下载页"][0]
    asyncio.run(open_button.on_click(_click()))
    assert launched == [UC.download_url(_banner())]
    assert any(event == "update_open" for event, _ in app.marks)

    close_button = [b for b in dialog.actions
                    if getattr(b, "content", None) == "关闭"][0]
    close_button.on_click(_click())
    assert app.page.dialogs == [], "关闭按钮必须收起错误框"


# ── g) 进度对话框 / 在途防重入 ──────────────────────────────────────────────
class _ThreadSafeAutoPage(_AutoPage):
    """模拟 flet Page.run_task：线程安全地把协程调度回事件循环（同 1.0.5 实现）。"""

    def __init__(self) -> None:
        super().__init__()
        self._loop = None
        self.futures: list = []

    def run_task(self, handler, *args, **kwargs):
        self.tasks.append((handler, args, kwargs))
        if self._loop is None:
            raise RuntimeError("event loop not ready")
        future = asyncio.run_coroutine_threadsafe(handler(*args, **kwargs), self._loop)
        self.futures.append(future)
        return future


def test_auto_update_progress_dialog_updates_from_worker_thread(monkeypatch, tmp_path):
    """工作线程里的进度/阶段回调只能经 run_task 回事件循环改控件。"""
    app, home, _exe = _auto_home(monkeypatch, tmp_path)
    app.page = _ThreadSafeAutoPage()
    home.page = app.page
    staged = tmp_path / "staged" / "SLCN.app"
    helper = tmp_path / "helper"
    seen: dict = {}

    def _controls():
        dialog = app.page.dialogs[-1]
        status_text, progress_bar = dialog.content.content.controls
        return dialog, status_text, progress_bar

    def fake_download(info, *, on_progress=None, on_stage=None, **kwargs):
        seen["worker_thread"] = threading.current_thread() is not threading.main_thread()
        dialog, status_text, progress_bar = _controls()
        seen["modal"] = dialog.modal
        seen["title"] = getattr(dialog.title, "value", "")
        seen["types"] = (isinstance(progress_bar, ft.ProgressBar),
                         isinstance(status_text, ft.Text))
        seen["initial"] = (status_text.value, progress_bar.value)

        on_progress(25, 100)
        app.page.futures[-1].result(timeout=5)
        seen["p25"] = (status_text.value, progress_bar.value)

        on_progress(3, None)
        app.page.futures[-1].result(timeout=5)
        seen["pnone"] = (status_text.value, progress_bar.value)

        on_stage("verify")
        app.page.futures[-1].result(timeout=5)
        seen["verify"] = status_text.value

        on_stage("extract")
        app.page.futures[-1].result(timeout=5)
        seen["extract"] = status_text.value
        return staged

    def fake_install(bundle, staged_arg):
        seen["worker_install"] = threading.current_thread() is not threading.main_thread()
        _dialog, status_text, progress_bar = _controls()
        seen["before_install"] = (status_text.value, progress_bar.value)
        return helper

    monkeypatch.setattr(UINST, "download_and_stage", fake_download)
    monkeypatch.setattr(UINST, "install_macos", fake_install)

    async def scenario():
        app.page._loop = asyncio.get_running_loop()
        await home._start_auto_update()

    asyncio.run(scenario())

    assert seen["worker_thread"] is True, "下载必须仍在工作线程"
    assert seen["worker_install"] is True
    assert seen["modal"] is True
    assert seen["title"] == "正在更新"
    assert seen["types"] == (True, True)
    assert seen["initial"] == ("准备下载…", 0)
    assert seen["p25"] == ("下载中 25%", 0.25)
    assert seen["pnone"] == ("下载中…", 0.25), "total 缺失时文案为下载中…，进度值不变"
    assert seen["verify"] == "校验中…"
    assert seen["extract"] == "安装中…"
    assert seen["before_install"] == ("安装中…", 1.0), "进入 install 前先设安装中"

    text_handlers = [h for h, _args, _kw in app.page.tasks
                     if getattr(h, "__name__", "") == "_apply_auto_update_ui"]
    assert text_handlers, "进度更新必须经 page.run_task 调度，而非在工作线程直接改控件"
    marks = dict((i, f) for i, (event, f) in enumerate(app.marks)
                 if event == "update_install_stage")
    assert [f["stage"] for f in marks.values()] == ["verify", "extract"]
    install = [f for event, f in app.marks if event == "update_install"][-1]
    assert install["ok"] is True
    assert app.page.closed == 1
    assert app.page.dialogs == [], "成功后必须先收起进度框再关窗"
    assert home._auto_update_running is False


def test_auto_update_reentry_while_running_is_ignored(monkeypatch, tmp_path):
    app, home, _exe = _auto_home(monkeypatch, tmp_path)
    calls = []
    second_call = []

    async def fake_to_thread(func, *args, **kwargs):
        calls.append(func)
        if func is UINST.download_and_stage:
            await home._start_auto_update()   # 下载在途时重复触发
            second_call.append(home._auto_update_running)
            kwargs["on_progress"](50, 100)
            kwargs["on_stage"]("extract")
            return tmp_path / "staged"
        if func is UINST.install_macos:
            return tmp_path / "helper"
        raise AssertionError(f"unexpected to_thread target: {func!r}")

    monkeypatch.setattr(P.asyncio, "to_thread", fake_to_thread)
    asyncio.run(home._start_auto_update())

    assert [f for f in calls if f is UINST.download_and_stage] == [UINST.download_and_stage]
    assert len(calls) == 2, "重复触发不得开始第二次下载"
    assert second_call == [True], "在途标志覆盖整个更新过程"
    assert home._auto_update_running is False
    assert app.page.closed == 1
    assert app.page.dialogs == []
    assert any(event == "update_install_skip" for event, _ in app.marks)


def test_update_button_click_is_ignored_while_auto_update_running(monkeypatch, tmp_path):
    app, home, _exe = _auto_home(monkeypatch, tmp_path)
    home._auto_update_running = True
    asyncio.run(home._open_update_url(_click()))
    assert app.page.tasks == [], "在途时不得再调度一次下载"
    assert app.page.dialogs == [], "在途时不得再弹确认框"


class _ExplodingProgressPage(_AutoPage):
    """page.run_task 对进度更新抛异常（模拟事件循环已关/页面已销毁）。"""

    def run_task(self, handler, *args, **kwargs):
        if getattr(handler, "__name__", "") == "_apply_auto_update_ui":
            raise RuntimeError("event loop is closed")
        super().run_task(handler, *args, **kwargs)


def test_auto_update_progress_schedule_failure_does_not_break_install(
        monkeypatch, tmp_path):
    app, home, _exe = _auto_home(monkeypatch, tmp_path)
    app.page = _ExplodingProgressPage()
    home.page = app.page
    staged = tmp_path / "staged" / "SLCN.app"
    helper = tmp_path / "helper"

    async def fake_to_thread(func, *args, **kwargs):
        if func is UINST.download_and_stage:
            kwargs["on_progress"](50, 100)
            kwargs["on_stage"]("verify")
            kwargs["on_stage"]("extract")
            return staged
        if func is UINST.install_macos:
            return helper
        raise AssertionError(f"unexpected to_thread target: {func!r}")

    monkeypatch.setattr(P.asyncio, "to_thread", fake_to_thread)
    asyncio.run(home._start_auto_update())

    events = [event for event, _ in app.marks]
    assert "update_install" in events, "进度调度异常不得打断下载/安装"
    assert app.page.closed == 1
    assert app.page.dialogs == []
    assert home._auto_update_running is False


def test_auto_update_error_visible_even_if_progress_dismiss_fails(monkeypatch, tmp_path):
    app, home, _exe = _auto_home(monkeypatch, tmp_path)

    async def failing_to_thread(func, *args, **kwargs):
        raise UINST.UpdateInstallError("download_failed: 网络中断")

    monkeypatch.setattr(P.asyncio, "to_thread", failing_to_thread)

    def _boom_dismiss(page):
        raise RuntimeError("dismiss failed")

    monkeypatch.setattr(C, "dismiss_top_dialog", _boom_dismiss)
    asyncio.run(home._start_auto_update())

    events = dict(app.marks)
    assert "update_install_error" in events, "关框失败不得掩盖更新错误"
    assert "update_install_progress_close_error" in events
    assert app.page.closed == 0
    assert app.page.dialogs, "错误框仍必须弹出"
    assert getattr(app.page.dialogs[-1].title, "value", "") == "自动更新失败"
    assert home._auto_update_running is False


# ── h) 启动检查竞态 / 启动清理暂存目录 ─────────────────────────────────────
class _BootPageStub:
    def __init__(self) -> None:
        self.on_error = None
        self.tasks: list = []

    async def wait_until_visible(self) -> None:
        pass

    def update(self) -> None:
        pass

    def run_task(self, handler, *args, **kwargs) -> None:
        self.tasks.append((handler, args, kwargs))


async def _boot_noop(*args, **kwargs) -> None:
    pass


def _boot_stub():
    app = object.__new__(M.App)
    app.page = _BootPageStub()
    app.store = FakeStore({})
    app.pages = {}
    app.settings_exists = True
    app.engine_status = SimpleNamespace(ok=True, to_dict=lambda: {})
    app.marks = []
    app.mark = lambda event, **fields: app.marks.append((event, fields))
    app.write_state = lambda: None
    app._wake_platform = _boot_noop
    app._platform_hooks = _boot_noop
    app._apply_demo_hooks = _boot_noop
    app.navigate = lambda route, source="nav": None
    return app


_BOOT_ENV = ("P2_PAGE", "P2_BIB_VIEW", "P2_SINGLE_FLOW", "P2_ENVCHECK",
             "P2_BIB_QUERY", "P2_BIB_QUERY_UI", "P2_AUTORUN", "P2_SELFTEST",
             "P2_OPEN_PICKER", "P2_AUTO_CLOSE_MS", "P2_ISSUE_STEP")


def _run_after_boot(monkeypatch, app) -> None:
    for name in _BOOT_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(M.SLOG, "log", lambda *args, **kwargs: None)
    asyncio.run(M.App.after_boot(app))


def test_after_boot_schedules_check_via_start_update_check_and_blocks_manual(
        monkeypatch):
    app = _boot_stub()
    _run_after_boot(monkeypatch, app)

    assert app._update_check_running is True, "启动检查必须登记在途标志"
    assert len(app.page.tasks) == 1
    handler, args, kwargs = app.page.tasks[0]
    assert handler == app._update_check_task
    assert args == (False,)

    # 启动检查在途时手动点「检查更新」：被防重入挡住，不调度第二次。
    M.App.start_update_check(app, manual=True)
    assert len(app.page.tasks) == 1, "启动检查在途时手动检查必须被忽略"
    assert app._update_check_running is True

    # 跑完启动检查后标志复位，手动检查才能再次调度。
    monkeypatch.delenv("P2_UPDATE_CHECK_JSON", raising=False)
    monkeypatch.setattr(UC, "fetch_latest", lambda *a, **k: None)
    asyncio.run(M.App._update_check_task(app, manual=False))
    assert app._update_check_running is False
    M.App.start_update_check(app, manual=True)
    assert len(app.page.tasks) == 2


def test_after_boot_cleans_stale_staging_once(monkeypatch):
    calls = []
    monkeypatch.setattr(UINST, "cleanup_stale_staging",
                        lambda hours=24: calls.append(hours) or 0)
    app = _boot_stub()
    _run_after_boot(monkeypatch, app)
    assert calls == [24]
    assert len(app.page.tasks) == 1, "after_boot 必须走到启动检查调度"
    assert app.page.tasks[0][0] == app._update_check_task


def test_after_boot_survives_cleanup_failure(monkeypatch):
    def _boom(*args, **kwargs):
        raise RuntimeError("temp root unreadable")

    monkeypatch.setattr(UINST, "cleanup_stale_staging", _boom)
    app = _boot_stub()
    _run_after_boot(monkeypatch, app)   # 不抛 = 通过
    assert len(app.page.tasks) == 1, "清理失败不得挡住启动检查调度"
    assert app.page.tasks[0][0] == app._update_check_task


# ── f) probe_ai_api 的 TLS context ──────────────────────────────────────────
class _ProbeResponse:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc_info) -> bool:
        return False

    def read(self) -> bytes:
        return b"{}"


def test_probe_ai_api_passes_tls_context(monkeypatch):
    seen = []
    sentinel = ssl.create_default_context()

    def fake_urlopen(request, **kwargs):
        seen.append((request, kwargs))
        return _ProbeResponse()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(SHELL.tls_context, "default_context", lambda: sentinel)
    ok, message = SHELL.probe_ai_api("https://api.example.com/v1", "sk-test", "m")
    assert ok is True
    assert "HTTP 200" in message
    assert seen and seen[0][1].get("context") is sentinel
    assert seen[0][1].get("timeout") == 15.0


@pytest.mark.parametrize(("status", "expected"), [
    (401, "认证失败，请检查 API Key 和接口地址（HTTP 401）"),
    (403, "请求被拒绝，请检查接口权限和服务商限制（HTTP 403）"),
    (429, "接口返回 HTTP 429"),
    (500, "接口返回 HTTP 500"),
])
def test_probe_ai_api_http_error_branch_still_returns_auth_message(monkeypatch, status, expected):
    sentinel = ssl.create_default_context()
    calls = []

    def fake_urlopen(request, **kwargs):
        calls.append(request)
        assert kwargs.get("context") is sentinel
        raise urllib.error.HTTPError(request.full_url, status, "HTTP error", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(SHELL.tls_context, "default_context", lambda: sentinel)
    ok, message = SHELL.probe_ai_api("https://api.example.com/v1", "sk-test", "m")
    assert ok is False
    assert message == expected
    assert len(calls) == 1


def test_probe_ai_api_ssl_error_branch_still_returns_message(monkeypatch):
    sentinel = ssl.create_default_context()

    def fake_urlopen(request, **kwargs):
        assert kwargs.get("context") is sentinel
        raise urllib.error.URLError("certificate verify failed")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(SHELL.tls_context, "default_context", lambda: sentinel)
    ok, message = SHELL.probe_ai_api("https://api.example.com/v1", "sk-test", "m")
    assert ok is False
    assert "连不上" in message
