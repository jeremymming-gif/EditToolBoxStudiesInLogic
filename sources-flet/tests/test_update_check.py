"""版本更新提示（A 方案）契约：纯函数 + 启动后台检查 + 首页 banner + 版本区状态行。

锁：
1. `services/update_check.py` 是纯网络/比较层：`parse_version` / `is_newer` /
   `fetch_latest` / `download_url`。所有失败路径 → None，绝不抛。`urlopen` 可注入，
   测试不联网。
2. `main.App._update_check_task`：读 `options.update_check` 开关与当前版本；关 / 未知
   → 不查不提示。有新版 → 调 `HomePage.show_update_banner(info)` 并落 `update_check`
   mark（只记版本与结果）。失败静默。
3. `P2_UPDATE_CHECK_JSON=<文件>` 钩子：从本地文件读 JSON 代替网络 GET，仍走同一比较 /
   提示路径，mark 里 `source="fixture"`。未设置走真实网络。
4. `HomePage.show_update_banner` 只改控件 + `update()`；未挂载时保留值（导航返回可见）。
   打开浏览器走 `UrlLauncher().launch_url(url)`（Flet 1.0.5 无 `page.launch_url`）。
5. 设置页 / 帮助页版本区各加一行「检查更新：已开启/已关闭」；设置页开关写
   `store.set("options.update_check", bool)`，帮助页只读。
"""
from __future__ import annotations

import asyncio
import inspect
import json
import os
import sys
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import flet as ft
import pytest

from services import update_check as UC
from ui import pages as P
from ui import settings_detail as SD
from ui import help_page as HP
from ui.tokens import Tokens

APP = Path(__file__).resolve().parents[1] / "app"


# ── 假件 ────────────────────────────────────────────────────────────────────
class FakeStore:
    def __init__(self, data: dict | None = None) -> None:
        self.data = dict(data or {})

    def get(self, key: str, default=None):
        current = self.data
        for part in str(key).split("."):
            if not isinstance(current, dict) or part not in current:
                return default
            current = current[part]
        return current

    def set(self, key: str, value) -> None:
        parts = str(key).split(".")
        current = self.data
        for part in parts[:-1]:
            nxt = current.get(part)
            if not isinstance(nxt, dict):
                nxt = {}
                current[part] = nxt
            current = nxt
        current[parts[-1]] = value


class FakePage:
    def __init__(self) -> None:
        self.updated = 0
        self.tasks: list = []

    def update(self) -> None:
        self.updated += 1

    def run_task(self, handler, *args, **kwargs) -> None:
        self.tasks.append(handler)


class FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc_info) -> bool:
        return False


def _json_response(data) -> FakeResponse:
    return FakeResponse(json.dumps(data).encode("utf-8"))


def _failing_urlopen(exc: Exception):
    def opener(*args, **kwargs):
        raise exc

    return opener


def _t() -> Tokens:
    return Tokens("light", 1.0, 96)


def _click():
    """事件替身：只要求回调能收到「有个事件」，不关心 flet 的 Event 构造细节。"""
    return SimpleNamespace(control=None)


# ── 1. parse_version ────────────────────────────────────────────────────────
def test_parse_version_strips_v_prefix_and_splits_dots():
    assert UC.parse_version("v1.7.3") == (1, 7, 3)
    assert UC.parse_version("1.7") == (1, 7)
    assert UC.parse_version("1.7.3.9") == (1, 7, 3, 9)


def test_parse_version_accepts_numeric_input():
    assert UC.parse_version(173) is None
    assert UC.parse_version(1.5) == (1, 5)


@pytest.mark.parametrize("value", ["", None, "v", "abc", "1.7.3-beta", "1.x.3", "  "])
def test_parse_version_rejects_non_numeric(value):
    assert UC.parse_version(value) is None


# ── 2. is_newer ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("latest,current,expected", [
    ("v1.8.0", "v1.7.3", True),
    ("1.7.4", "1.7.3", True),
    ("1.7.3", "1.7.3", False),
    ("1.7.2", "1.7.3", False),
    ("1.10.0", "1.9.9", True),      # 数字比较，不是字符串比较
    ("2.0", "1.9.9", True),
    ("1.7", "1.7.0", False),        # 补齐缺位视为 0
])
def test_is_newer_semantic_compare(latest, current, expected):
    assert UC.is_newer(latest, current) is expected


@pytest.mark.parametrize("latest,current", [
    ("1.7.3-beta", "1.7.2"),        # 预发布号：保守不提示
    ("1.7.3", "未知"),
    ("未知", "1.7.2"),
    ("", "1.7.2"),
    ("1.7.3", ""),
])
def test_is_newer_conservative_on_prerelease_or_unknown(latest, current):
    assert UC.is_newer(latest, current) is False


# ── 3. fetch_latest ─────────────────────────────────────────────────────────
def test_fetch_latest_returns_dict_for_good_json():
    payload = {"version": "1.8.0", "macos": "https://x/m.zip",
               "windows": "https://x/w.zip", "notes": "n"}
    info = UC.fetch_latest(urlopen=lambda *a, **k: _json_response(payload))
    assert info == payload


def test_fetch_latest_uses_github_latest_json_url():
    seen: list[str] = []

    def opener(url, *args, **kwargs):
        seen.append(url)
        return _json_response({"version": "1.8.0"})

    UC.fetch_latest(urlopen=opener)
    assert seen == [
        "https://github.com/jeremymming-gif/EditToolBoxStudiesInLogic"
        "/releases/latest/download/latest.json"
    ]
    assert UC.LATEST_URL == seen[0]


def test_fetch_latest_passes_short_timeout():
    seen: list[float] = []

    def opener(url, *args, **kwargs):
        seen.append(kwargs.get("timeout"))
        return _json_response({"version": "1.8.0"})

    UC.fetch_latest(urlopen=opener)
    assert seen == [5.0]


@pytest.mark.parametrize("exc", [
    urllib.error.HTTPError("u", 404, "nf", None, None),
    urllib.error.URLError("offline"),
    TimeoutError("timeout"),
    OSError("io"),
])
def test_fetch_latest_returns_none_on_network_errors(exc):
    assert UC.fetch_latest(urlopen=_failing_urlopen(exc)) is None


@pytest.mark.parametrize("payload", [
    b"not json",
    b"",
    b"[]",
    b'{"macos": "https://x/m.zip"}',          # 缺 version
    b'{"version": "abc"}',                    # 非法 version
    b'{"version": ""}',
])
def test_fetch_latest_returns_none_on_bad_payload(payload):
    assert UC.fetch_latest(urlopen=lambda *a, **k: FakeResponse(payload)) is None


def test_fetch_latest_never_raises_on_broken_response_object():
    class Broken:
        def read(self):
            raise OSError("read failed")

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

    assert UC.fetch_latest(urlopen=lambda *a, **k: Broken()) is None


# ── 4. download_url ─────────────────────────────────────────────────────────
def test_download_url_picks_field_by_os(monkeypatch):
    info = {"macos": "https://x/m.zip", "windows": "https://x/w.zip"}
    monkeypatch.setattr(UC.os, "name", "nt", raising=False)
    assert UC.download_url(info) == "https://x/w.zip"
    monkeypatch.setattr(UC.os, "name", "posix", raising=False)
    assert UC.download_url(info) == "https://x/m.zip"


@pytest.mark.parametrize("info", [{}, {"macos": ""}, {"macos": None}, None])
def test_download_url_falls_back_to_releases_page(info, monkeypatch):
    monkeypatch.setattr(UC.os, "name", "posix", raising=False)
    assert UC.download_url(info) == UC.RELEASES_URL
    assert UC.RELEASES_URL == (
        "https://github.com/jeremymming-gif/EditToolBoxStudiesInLogic/releases/latest")


# ── 5. decide（纯决策：开关 / 版本未知 / 比较）───────────────────────────────
def test_decide_returns_info_when_newer_and_enabled():
    info = {"version": "1.8.0", "macos": "https://x/m.zip"}
    assert UC.decide(info, current="v1.7.3", enabled=True) == info


@pytest.mark.parametrize("info,current,enabled", [
    ({"version": "1.8.0"}, "v1.7.3", False),      # 开关关
    ({"version": "1.7.3"}, "v1.7.3", True),       # 同版本
    ({"version": "1.7.2"}, "v1.7.3", True),       # 旧版本
    ({"version": "1.8.0"}, "未知", True),         # 当前版本未知
    (None, "v1.7.3", True),                       # 取数失败
    ({"version": "1.7.3-beta"}, "v1.7.2", True),  # 预发布
])
def test_decide_returns_none_when_not_applicable(info, current, enabled):
    assert UC.decide(info, current=current, enabled=enabled) is None


# ── 6. 启动钩子：开关 / 版本未知 / 有新版 / P2 fixture ──────────────────────
def _app_stub(*, version="v1.7.3", enabled=True, home=None):
    app = SimpleNamespace(
        store=FakeStore({"options": {"update_check": enabled}}),
        page=FakePage(),
        app_version=version,
        pages={"home": home} if home is not None else {},
        marks=[],
    )
    app.mark = lambda event, **fields: app.marks.append((event, fields))
    return app


class FakeHome:
    key = "home"

    def __init__(self) -> None:
        self.built = False
        self.banners: list = []

    def ensure_built(self):
        self.built = True
        return SimpleNamespace()

    def show_update_banner(self, info) -> None:
        self.banners.append(info)


def _run_update_task(app, monkeypatch, *, fixture: dict | None = None,
                     fetched: dict | None = None) -> None:
    """跑 `App._update_check_task`：fixture 走 P2 钩子文件，否则把网络层换成固定返回。"""
    if fixture is not None:
        Path(os.environ["P2_UPDATE_CHECK_JSON"]).write_text(
            json.dumps(fixture), encoding="utf-8")
    else:
        monkeypatch.delenv("P2_UPDATE_CHECK_JSON", raising=False)
        monkeypatch.setattr(UC, "fetch_latest", lambda *a, **k: fetched)
    from main import App
    asyncio.run(App._update_check_task(app))


def test_update_task_skips_when_switch_off(monkeypatch):
    monkeypatch.delenv("P2_UPDATE_CHECK_JSON", raising=False)
    home = FakeHome()
    app = _app_stub(enabled=False, home=home)
    checked: list = []
    monkeypatch.setattr(UC, "fetch_latest",
                        lambda *a, **k: checked.append(1) or {"version": "9.9.9"})
    from main import App
    asyncio.run(App._update_check_task(app))
    assert checked == [], "开关关闭时不得联网"
    assert home.banners == []
    assert app.marks == []


@pytest.mark.parametrize("version", ["未知", "", None])
def test_update_task_skips_when_current_version_unknown(monkeypatch, version):
    monkeypatch.delenv("P2_UPDATE_CHECK_JSON", raising=False)
    home = FakeHome()
    app = _app_stub(version=version, home=home)
    checked: list = []
    monkeypatch.setattr(UC, "fetch_latest",
                        lambda *a, **k: checked.append(1) or {"version": "9.9.9"})
    from main import App
    asyncio.run(App._update_check_task(app))
    assert checked == []
    assert home.banners == []


def test_update_task_shows_banner_and_marks_when_newer(monkeypatch):
    monkeypatch.delenv("P2_UPDATE_CHECK_JSON", raising=False)
    home = FakeHome()
    app = _app_stub(home=home)
    info = {"version": "v1.8.0", "macos": "https://x/m.zip"}
    _run_update_task(app, monkeypatch, fetched=info)
    assert home.built is True, "首页首次可能未构建，必须先 ensure_built()"
    assert home.banners == [info]
    mark = [fields for event, fields in app.marks if event == "update_check"]
    assert mark and mark[0]["latest"] == "v1.8.0"
    assert mark[0]["current"] == "v1.7.3"
    assert mark[0]["result"] == "newer"


def test_update_task_marks_same_version_without_banner(monkeypatch):
    monkeypatch.delenv("P2_UPDATE_CHECK_JSON", raising=False)
    home = FakeHome()
    app = _app_stub(home=home)
    _run_update_task(app, monkeypatch, fetched={"version": "v1.7.3"})
    assert home.banners == []
    mark = [fields for event, fields in app.marks if event == "update_check"]
    assert mark and mark[0]["result"] == "same"


def test_update_task_marks_failure_silently(monkeypatch):
    monkeypatch.delenv("P2_UPDATE_CHECK_JSON", raising=False)
    home = FakeHome()
    app = _app_stub(home=home)
    _run_update_task(app, monkeypatch, fetched=None)
    assert home.banners == []
    mark = [fields for event, fields in app.marks if event == "update_check"]
    assert mark and mark[0]["result"] == "unavailable"


def test_update_task_uses_fixture_hook_without_network(monkeypatch, tmp_path):
    fixture = tmp_path / "latest.json"
    monkeypatch.setenv("P2_UPDATE_CHECK_JSON", str(fixture))
    home = FakeHome()
    app = _app_stub(home=home)

    def _boom(*a, **k):
        raise AssertionError("P2 fixture 生效时不得联网")

    monkeypatch.setattr(UC, "fetch_latest", _boom)
    _run_update_task(app, monkeypatch, fixture={"version": "v1.8.0",
                                                "macos": "https://x/m.zip"})
    assert home.banners and home.banners[0]["version"] == "v1.8.0"
    mark = [fields for event, fields in app.marks if event == "update_check"]
    assert mark and mark[0]["source"] == "fixture"


def test_update_task_fixture_with_bad_json_is_silent(monkeypatch, tmp_path):
    fixture = tmp_path / "latest.json"
    fixture.write_text("{not json", encoding="utf-8")
    monkeypatch.setenv("P2_UPDATE_CHECK_JSON", str(fixture))
    home = FakeHome()
    app = _app_stub(home=home)
    from main import App
    asyncio.run(App._update_check_task(app))
    assert home.banners == []
    mark = [fields for event, fields in app.marks if event == "update_check"]
    assert mark and mark[0]["result"] == "unavailable"


def test_update_task_never_raises(monkeypatch):
    monkeypatch.delenv("P2_UPDATE_CHECK_JSON", raising=False)
    app = _app_stub(home=FakeHome())

    def _boom(*a, **k):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(UC, "fetch_latest", _boom)
    from main import App
    asyncio.run(App._update_check_task(app))   # 不抛 = 通过


def test_after_boot_schedules_update_check(monkeypatch):
    from main import App
    source = inspect.getsource(App.after_boot)
    # after_boot 统一走 start_update_check 入口（该入口负责防重入并调度后台检查），
    # 不在 after_boot 里直接引用 _update_check_task，也不靠注释短语迎合断言。
    assert "start_update_check(manual=False)" in source
    assert "_update_check_task" not in source


# ── 7. HomePage banner ──────────────────────────────────────────────────────
def _home_app(current_page="home"):
    return SimpleNamespace(
        t=_t(),
        page=SimpleNamespace(run_task=lambda *a, **k: None, update=lambda: None),
        store=FakeStore({"options": {"update_check": True}}),
        pages={},
        engine_status=SimpleNamespace(ok=True),
        app_version="1.7.3",
        current_page_key=current_page,
        marks=[],
    )


def test_home_build_places_banner_slot_after_band():
    app = _home_app()
    app.mark = lambda event, **fields: None
    home = P.HomePage(app)
    root = home.build()
    controls = _page_body_controls(root)
    assert controls[0] is home._band_slot
    assert controls[1] is home._update_banner, "banner 必须紧跟数据带"
    assert home._update_banner.visible is False


def _page_body_controls(root) -> list:
    """`C.page_body` 的控件列：box → body(Column, scroll) → [0](Container) → inner(Column)。"""
    body = root.content
    inner = body.controls[0].content
    return list(inner.controls)


def test_show_update_banner_sets_text_url_and_visibility():
    app = _home_app()
    app.mark = lambda event, **fields: None
    updates: list = []
    app.page = SimpleNamespace(run_task=lambda *a, **k: None,
                               update=lambda: updates.append(1))
    home = P.HomePage(app)
    home.build()

    # 两个平台字段都给同一个 URL：`download_url` 按 `os.name` 分支，只给 macos 时
    # Windows CI 上会取不到 windows 而静默回退 Release 页（CI 47313000956）。
    home.show_update_banner({"version": "v1.8.0", "macos": "https://x/m.zip",
                             "windows": "https://x/m.zip"})

    assert home._update_banner.visible is True
    assert "v1.8.0" in home._update_banner_text.value
    assert home._update_target_url == "https://x/m.zip"
    assert updates, "挂载时应立即刷新"


def test_show_update_banner_keeps_state_when_unmounted():
    app = _home_app(current_page="settings")
    app.mark = lambda event, **fields: None
    updates: list = []
    app.page = SimpleNamespace(run_task=lambda *a, **k: None,
                               update=lambda: updates.append(1))
    home = P.HomePage(app)
    home.build()

    home.show_update_banner({"version": "v1.8.0", "macos": "https://x/m.zip"})

    assert home._update_banner.visible is True
    assert updates == [], "未挂载时只保留值，不 update"


def test_banner_click_launches_url_via_url_launcher(monkeypatch):
    """flet 1.0.5 无 page.launch_url：开浏览器走 `UrlLauncher().launch_url(url)`。"""
    launched: list = []

    class FakeLauncher:
        async def launch_url(self, url, **kwargs):
            launched.append(url)

    monkeypatch.setattr(P, "_new_url_launcher", lambda: FakeLauncher())
    app = _home_app()
    app.mark = lambda event, **fields: None
    home = P.HomePage(app)
    home.build()
    home.show_update_banner({"version": "v1.8.0", "macos": "https://x/m.zip",
                             "windows": "https://x/m.zip"})

    asyncio.run(home._open_update_url(_click()))

    assert launched == ["https://x/m.zip"]


def test_show_update_banner_prefers_windows_field_on_windows(monkeypatch):
    """回归（CI 47313000956）：Windows 上必须选中 `windows` 字段，不许回退 Release 页。

    本机是 macOS，只给 macos 字段的 fixture 永远绿，平台假设 bug 只在 Windows CI 暴露。
    这里把 `update_check` 的 `os.name` 伪装成 "nt"，让本机也走 Windows 分支。

    只替换 `update_check` 模块里的 `os` 引用，不动全局 `os.name`：Python 3.13+ 的
    `pathlib` 在 `os.name == "nt"` 时会派发到 `WindowsPath`，在 posix 上直接抛
    `pathlib.UnsupportedOperation`，会把 flet 构建和 pytest 自身一起打挂。
    """
    monkeypatch.setattr(UC, "os", SimpleNamespace(name="nt"))
    assert UC.os.name == "nt", "Windows 分支必须已生效，否则本测试什么也没验证"
    # 十字校验：只给 macos 字段时 Windows 分支必须取不到（回退 Release 页），
    # 证明下面那条注释里说的「走的是 Windows 分支」不是自我安慰。
    assert UC.download_url({"macos": "https://x/m.zip"}) == UC.RELEASES_URL

    app = _home_app()
    app.mark = lambda event, **fields: None
    home = P.HomePage(app)
    home.build()

    # 只给 windows 字段：macOS 分支会取不到 macOS URL，取到它就说明真的走了 Windows 分支。
    home.show_update_banner({"version": "v1.8.0", "windows": "https://x/w.zip"})

    assert home._update_banner.visible is True
    assert home._update_target_url == "https://x/w.zip"


def test_banner_click_uses_releases_page_when_no_target_stored(monkeypatch):
    """没有具体平台包地址时退到 releases/latest 页（不把空串丢给浏览器）。"""
    launched: list = []

    class FakeLauncher:
        async def launch_url(self, url, **kwargs):
            launched.append(url)

    monkeypatch.setattr(P, "_new_url_launcher", lambda: FakeLauncher())
    app = _home_app()
    app.mark = lambda event, **fields: None
    home = P.HomePage(app)
    home.build()

    asyncio.run(home._open_update_url(_click()))

    assert launched == [UC.RELEASES_URL]


def test_banner_click_survives_launcher_error(monkeypatch):
    """打不开浏览器只记 mark，绝不把异常抛到 UI 事件循环。"""
    marks: list = []

    class Boom:
        async def launch_url(self, url, **kwargs):
            raise RuntimeError("no browser")

    monkeypatch.setattr(P, "_new_url_launcher", lambda: Boom())
    app = _home_app()
    app.mark = lambda event, **fields: marks.append((event, fields))
    home = P.HomePage(app)
    home.build()
    home.show_update_banner({"version": "v1.8.0", "macos": "https://x/m.zip"})

    asyncio.run(home._open_update_url(_click()))   # 不抛 = 通过
    assert any(event == "update_open_error" for event, _ in marks)


def test_new_url_launcher_returns_real_flet_launcher():
    """`_new_url_launcher` 就是 flet 的 UrlLauncher（不再依赖 page.register_service）。"""
    import flet as ft

    assert isinstance(P._new_url_launcher(), ft.UrlLauncher)


# ── 8. 设置页 / 帮助页版本区状态行 ──────────────────────────────────────────
def _settings_app(tmp_path: Path):
    from test_b115_issue_settings import _SettingsApp

    return _SettingsApp(tmp_path)


def test_settings_advanced_shows_update_check_row(tmp_path):
    app = _settings_app(tmp_path)
    p = P.SettingsPage(app)
    root = p.ensure_built()
    p.activate("advanced")
    texts = _texts(root)
    assert any("检查更新" in value for value in texts)
    assert any("已开启" in value for value in texts)


def test_settings_advanced_row_reflects_switch_off(tmp_path):
    app = _settings_app(tmp_path)
    app.store.set("options.update_check", False)
    p = P.SettingsPage(app)
    root = p.ensure_built()
    p.activate("advanced")
    assert any("已关闭" in value for value in _texts(root))
    assert not any("已开启" in value for value in _texts(root))


def test_settings_toggle_writes_option(tmp_path):
    app = _settings_app(tmp_path)
    app.set_option_calls = []
    app.set_option = lambda key, value: app.set_option_calls.append((key, value))
    p = P.SettingsPage(app)
    p.ensure_built()
    p.activate("advanced")
    switch = p._update_check_switch
    assert isinstance(switch, ft.Switch)
    assert switch.value is True
    switch.on_change(SimpleNamespace(control=SimpleNamespace(value=False)))
    assert app.set_option_calls == [("update_check", False)]


def test_advanced_keeps_about_version_handle(tmp_path):
    """既有测试 lock：`_advanced` 必须继续给 `page._about_version` 赋值。"""
    app = _settings_app(tmp_path)
    p = P.SettingsPage(app)
    p.ensure_built()
    p.activate("advanced")
    assert p._about_version is not None
    app.app_version = "1.8.1"
    p.refresh_engine_display()
    assert p._about_version.value == "1.8.1"


def test_help_about_shows_readonly_update_state():
    from test_b115_help import _app_stub

    app = _app_stub(ai_enabled=True)
    app.store = SimpleNamespace(get=lambda key, default=None: default)
    page = HP.HelpPage(app)
    texts = _texts(page.build())
    assert any("检查更新" in value for value in texts)
    assert any("已开启" in value for value in texts)


def test_help_about_shows_off_state():
    from test_b115_help import _app_stub

    app = _app_stub()
    app.store = SimpleNamespace(
        get=lambda key, default=None: False if key == "options.update_check" else default)
    page = HP.HelpPage(app)
    texts = _texts(page.build())
    assert any("已关闭" in value for value in texts)


def test_help_about_missing_key_defaults_to_on():
    """键缺失（旧设置文件）时按默认开启显示，不许因为读不到就报错或显示关闭。"""
    from test_b115_help import _app_stub

    app = _app_stub()
    app.store = SimpleNamespace(get=lambda key, default=None: default)
    texts = _texts(HP.HelpPage(app).build())
    assert any("已开启" in value for value in texts)


def test_help_page_has_no_switch_control():
    """帮助页只读：不得出现可切换的开关控件。"""
    from test_b115_help import _app_stub

    page = HP.HelpPage(_app_stub())
    nodes: list = []
    _walk(page.build(), nodes)
    assert not [n for n in nodes if isinstance(n, ft.Switch)]


def _walk(control, out: list) -> None:
    out.append(control)
    for attr in ("controls", "content", "leading", "trailing"):
        value = getattr(control, attr, None)
        if isinstance(value, list):
            for item in value:
                if isinstance(item, ft.Control):
                    _walk(item, out)
        elif isinstance(value, ft.Control):
            _walk(value, out)


def _texts(control) -> list[str]:
    nodes: list = []
    _walk(control, nodes)
    return [str(n.value) for n in nodes
            if isinstance(n, ft.Text) and n.value is not None]


# ── 9. 默认值与写域纪律 ─────────────────────────────────────────────────────
def test_defaults_include_update_check_on():
    from services import settings_store as SS

    assert SS._defaults()["options"]["update_check"] is True


def test_update_check_module_does_not_touch_disk_or_print():
    """纪律：只读不写、不打印、不碰稿件仓。

    `fetch_fixture` 是 `P2_UPDATE_CHECK_JSON` 证据钩子，唯一允许的读文件入口；
    除它之外不得出现任何文件操作，且任何地方都不得写盘。
    """
    source = (APP / "services" / "update_check.py").read_text(encoding="utf-8")
    fixture_body = source.split("def fetch_fixture", 1)[-1].split("\ndef ", 1)[0]
    outside_fixture = source.replace(fixture_body, "")
    for token in ("open(", "Path(", "write", "dump", "mkdir", "remove", "unlink"):
        assert token not in outside_fixture, f"fetch_fixture 之外不得有文件操作：{token}"
    assert "open(" in fixture_body, "钩子只该用读模式打开本地假件"
    assert '"r"' in fixture_body or "'r'" in fixture_body, "钩子必须以只读模式打开"
    for token in ('"w"', "'w'", '"a"', "'a'", "write_text", "json.dump"):
        assert token not in source, f"不得写盘：{token}"
    assert "print(" not in source, "不得打印（只由 main 落 mark）"
    assert "SLCN_MANUSCRIPTS" not in source, "不得读稿件仓环境"


# ── 10. 横幅图标必须是控件（PTC 真机回归） ──────────────────────────────────
def test_home_update_banner_uses_real_icon_control():
    """回归锁：`_update_banner_row()` 的首个 control 必须是 `ft.Icon`，不能是裸 `Icons`。

    `C.ic()` 返回 `ft.Icons` 枚举（本质 int），直接塞进 `ft.Row.controls` 会让 Flet
    序列化出 int，Flutter 侧报 `type 'int' is not a subtype of type 'Control'`，
    整个首页正文构造失败（横幅与「查看更新」按钮都不出现）。lead 已 PTC 真机复现。
    """
    app = _home_app()
    app.mark = lambda event, **fields: None
    home = P.HomePage(app)

    # `build()` 内部就走 `_update_banner_row()`；拿到的就是同一个 Container 实例。
    home.build()
    banner = home._update_banner

    assert isinstance(banner, ft.Container)
    assert banner.visible is False, "横幅默认隐藏"
    row = banner.content
    assert isinstance(row, ft.Row)
    icon = row.controls[0]

    # 核心断言：是控件，不是 int / Icons 枚举裸值。
    assert isinstance(icon, ft.Icon), f"首个控件应为 ft.Icon，实为 {type(icon).__name__}"
    assert not isinstance(icon, int), "裸 Icons 枚举是 int，不能进 controls"
    assert type(icon).__name__ != "Icons", "controls 里不能是 Icons 枚举裸值"

    # Flet 客户端只接受 Control：整行每个元素都必须过这个类型门。
    for index, control in enumerate(row.controls):
        assert isinstance(control, ft.Control), (
            f"controls[{index}] 不是 ft.Control：{type(control).__name__}")

    # 触发显示路径：不抛异常、可见、文案带版本号。
    home.show_update_banner({"version": "9.9.9",
                             "macos": "https://x/m.zip",
                             "windows": "https://x/w.zip"})
    assert home._update_banner.visible is True
    assert "发现新版本 9.9.9" in home._update_banner_text.value


# B-399: TLS、发布校验字段和自动安装默认策略（旧 payload 继续有效）。
def test_fetch_latest_default_opener_receives_tls_context(monkeypatch):
    from services import tls_context

    context = object()
    seen = []
    monkeypatch.setattr(tls_context, "default_context", lambda: context)

    def opener(url, *, timeout, context):
        seen.append((url, timeout, context))
        return _json_response({"version": "1.8.0"})

    monkeypatch.setattr(UC.urllib.request, "urlopen", opener)
    assert UC.fetch_latest(timeout=3) == {"version": "1.8.0"}
    assert seen == [(UC.LATEST_URL, 3, context)]


def test_fetch_latest_injected_opener_accepts_only_timeout():
    def opener(url, *, timeout):
        assert timeout == 2
        return _json_response({"version": "1.8.0"})

    assert UC.fetch_latest(urlopen=opener, timeout=2) == {"version": "1.8.0"}


@pytest.mark.parametrize("platform,key", [
    ("macos", "macos"), ("darwin", "macos"),
    ("windows", "windows"), ("win32", "windows"),
])
def test_expected_metadata_accepts_platform_names(platform, key):
    info = {f"{key}_sha256": "  " + "AB" * 32 + "\n", f"{key}_size": 123}
    assert UC.expected_sha256(info, platform) == "ab" * 32
    assert UC.expected_size(info, platform) == 123


@pytest.mark.parametrize("value", [None, "", "a" * 63, "g" * 64, 123, True])
def test_expected_sha256_rejects_missing_or_invalid(value):
    assert UC.expected_sha256({"macos_sha256": value}, "macos") == ""
    assert UC.expected_sha256({}, "macos") == ""


@pytest.mark.parametrize("value", [None, 0, -1, True, False, "12", 1.2])
def test_expected_size_rejects_missing_or_invalid(value):
    assert UC.expected_size({"windows_size": value}, "windows") is None
    assert UC.expected_size({}, "windows") is None


@pytest.mark.parametrize("platform,key", [("darwin", "macos"), ("win32", "windows")])
def test_expected_metadata_uses_current_platform(monkeypatch, platform, key):
    monkeypatch.setattr(sys, "platform", platform)
    info = {f"{key}_sha256": "c" * 64, f"{key}_size": 10}
    assert UC.expected_sha256(info) == "c" * 64
    assert UC.expected_size(info) == 10
    assert UC.validated({"version": "1.7.5"}) == {"version": "1.7.5"}


def test_auto_install_defaults_and_store(monkeypatch):
    for name, default in (("nt", False), ("posix", True)):
        with monkeypatch.context() as patch:
            patch.setattr(UC.os, "name", name)
            assert UC.auto_install_default() is default
            assert UC.auto_install_enabled(None) is default
            assert UC.auto_install_enabled(FakeStore()) is default
            assert UC.auto_install_enabled(FakeStore({"options": {
                "update_auto_install": None}})) is default
            assert UC.auto_install_enabled(FakeStore({"options": {
                "update_auto_install": not default}})) is not default
    assert UC.AUTO_INSTALL_OPTION_KEY == "update_auto_install"


@pytest.fixture(autouse=True)
def _update_tests_package_import_path(monkeypatch):
    # Existing settings fixtures import app.ui while conftest exposes ui. Make
    # both package forms importable when these two test files run in isolation.
    monkeypatch.syspath_prepend(str(APP.parent))
