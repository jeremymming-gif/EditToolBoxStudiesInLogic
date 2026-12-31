"""P05（2.5-G）目录摘要推送缺陷回归：BUG-05 / BUG-06 / BUG-07 / BUG-08。

独立断言（不镜像实现）：只调用公开/纯函数与无头页面构建，`EB.run_call` 一律用假
运行器替换，不启动真实引擎、不建窗口、不碰真实稿件/设置。

- BUG-05：期号分隔符唯一判据 `[,\\s，、]+`；非法片段整体拒绝；预览与 argv 一致；
  空列表不传 `--include-issues`。
- BUG-06：期头预检同时扫 `000 Table of Contents`（真实）与 `000`（旧夹具），
  匹配前剥 tex 注释。
- BUG-07：rc≠0 / JSON ok=false 都是失败；产物只认本次 JSON outputs；取消/异常
  不落产物；重跑成功只展示新产物。
- BUG-08 / B-411：旧载荷保留摘要取到率；书评摘要选填并单计，年度不报摘要。
"""
from __future__ import annotations

import asyncio
import json

import flet as ft
import pytest

from services import engine_bridge as EB
from ui import assembly as ASM
from ui import dirpush as D
from ui import pages as P
from ui.tokens import Tokens

# ── 引擎目录桩（只为 build_call 的 base_cmd，不执行任何文件）──────────────
@pytest.fixture()
def engine(tmp_path, monkeypatch):
    root = tmp_path / "Engine"
    root.mkdir()
    for entry in EB.ENTRIES:
        (root / entry).write_text("# stub\n", encoding="utf-8")
    monkeypatch.setenv("P2_ENGINE", str(root))
    for name in ("P2_ENGINE_EXE", "SLCN_ENGINE_EXE", "P2_ENGINE_PYTHON", "SLCN_PYTHON"):
        monkeypatch.delenv(name, raising=False)
    return root


def args_of(call: EB.EngineCall) -> list[str]:
    head = EB.base_cmd(call.entry)
    assert head is not None
    return call.argv[len(head):]


def _arg_value(args: list[str], name: str) -> str:
    assert name in args, args
    return args[args.index(name) + 1]


# ── 假壳：够 build()/运行链用 ─────────────────────────────────────────────
class _Store:
    def __init__(self) -> None:
        self.data: dict = {}
        self.recent: dict = {}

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
            current = current.setdefault(part, {})
        current[parts[-1]] = value

    def update_options(self, **kwargs) -> None:
        self.data.setdefault("options", {}).update(kwargs)

    def set_recent(self, key: str, value) -> None:
        self.recent[key] = value


class _FletPage:
    def run_task(self, *args, **kwargs) -> None:
        pass

    def update(self) -> None:
        pass

    def show_dialog(self, *args, **kwargs) -> None:
        pass

    def pop_dialog(self) -> None:
        pass


class _FakeApp:
    def __init__(self) -> None:
        self.store = _Store()
        self.page = _FletPage()
        self.running = False
        self.cancel_requested = False
        self.notes_repo = ""
        self.auto_confirm = True
        self.last_line = ""
        self.line_count = 0
        self.finished: list = []
        self.t = Tokens("light", 1.0, 96)
        self.engine_status = type("_S", (), {
            "ok": True, "version": "1.6.0", "engine_dir": "/tmp/engine",
            "describe": lambda self: "源码引擎 · /tmp/engine"})()
        self.toasts: list[str] = []
        self.marked: list = []

    def toast(self, message: str) -> None:
        self.toasts.append(message)

    def mark(self, event: str, **fields) -> None:
        self.marked.append((event, fields))

    def record_line(self, line: str) -> None:
        self.line_count += 1
        self.last_line = str(line)

    def begin_run(self, call) -> None:
        self.running = True
        self.cancel_requested = False
        self.last_line = ""

    def finish_run(self, call, code) -> None:
        self.running = False
        self.finished.append((call, code))

    def track_proc(self, proc) -> None:
        pass

    def open_path(self, value) -> None:
        pass

    def copy_text(self, value) -> None:
        pass

    def browse_field(self, *args, **kwargs) -> None:
        pass

    def stop_run(self) -> None:
        self.running = False

    def goto(self, key: str) -> None:
        pass

    def persist(self) -> None:
        pass

    def set_option(self, key: str, value) -> None:
        pass


def _build_issue():
    app = _FakeApp()
    page = P.IssuePage(app)
    page.build()
    return app, page


def _children(control):
    for attr in ("controls", "content"):
        value = getattr(control, attr, None)
        if isinstance(value, (list, tuple)):
            for item in value:
                if isinstance(item, ft.Control):
                    yield item
        elif isinstance(value, ft.Control):
            yield value


def _walk(control):
    yield control
    for child in _children(control):
        yield from _walk(child)


def _blob(control) -> str:
    parts: list[str] = []
    for ctl in _walk(control):
        if isinstance(ctl, ft.Text) and isinstance(ctl.value, str):
            parts.append(ctl.value)
        elif isinstance(ctl, ft.TextButton):
            parts.append(str(ctl.content or ""))
    return "\n".join(parts)


def _open_buttons(control) -> list:
    return [ctl for ctl in _walk(control)
            if isinstance(ctl, ft.TextButton)
            and str(ctl.content or "").startswith(("打开", "复制路径"))]


def _payload(**over) -> dict:
    base = {
        "schema": 1, "ok": True, "mode": "issue", "dry_run": False,
        "outputs": [], "warnings": [],
        "counts": {"zh_entries": 2, "en_entries": 0, "articles": 2,
                   "abstracts_ok": 2},
    }
    base.update(over)
    return base


def _json_lines(payload: dict) -> list[str]:
    return json.dumps(payload, ensure_ascii=False, indent=2).splitlines()


def _fake_runner(monkeypatch, runs: list[tuple[int, list[str], bool]],
                 app: _FakeApp) -> None:
    """按顺序消费 (rc, 输出行, 结束后是否标记取消)；不启动任何子进程。"""
    async def fake_run_call(call, *, on_line=None, on_proc=None, cwd=None,
                            api=None, notes="", stdin_text=None):
        code, lines, cancel_after = runs.pop(0)
        for line in lines:
            if on_line is not None:
                on_line(line)
        if cancel_after:
            app.cancel_requested = True
        return code

    monkeypatch.setattr(EB, "run_call", fake_run_call)


# ── BUG-05：期号分隔符 / 非法整体拒绝 / 预览 == argv / 空不传 ──────────────
def test_bug05_single_separator_judgement(engine):
    assert EB.dirpush_split_issues("1 2") == ([1, 2], [])
    assert EB.dirpush_issues_csv("1 2") == "1,2"
    assert EB.dirpush_issues_csv("4,4,3，2 1") == "1,2,3,4"
    assert EB.dirpush_issues_csv("1、2， 3\t4") == "1,2,3,4"
    assert EB.dirpush_issues_csv("   ") == ""

    good, bad = D.normalize_issues("1,2,0,x")
    assert good == [1, 2] and bad == ["0", "x"]
    # 非法片段不得被静默丢弃：argv 侧整体拒绝（GUI 侧由 validation_error 报错）。
    with pytest.raises(ValueError, match="只填期号"):
        EB.dirpush_issues_csv("1,2,0,x")


def test_bug05_preview_matches_argv_and_empty_omitted(engine, tmp_path):
    text = "4,4,3，2 1"
    caption = D.issues_caption(text)
    call = D.build_call(issue=str(tmp_path), annual=True, year="2026",
                        include_issues=text)
    args = args_of(call)
    csv = _arg_value(args, "--include-issues")
    assert csv == "1,2,3,4"
    # 预览「将纳入第 … 期」的期号序列与 argv 完全一致（同判据，不分叉）。
    assert "、".join(csv.split(",")) in caption
    assert all(str(n) in caption for n in csv.split(","))

    empty = D.build_call(issue=str(tmp_path), annual=True, year="2026",
                         include_issues="   ")
    assert "--include-issues" not in args_of(empty)


# ── BUG-06：真实 000 目录 / 旧夹具 / 注释剥离 ─────────────────────────────
def test_bug06_header_parse_error_scans_real_toc_dir(tmp_path):
    issue = tmp_path / "2022年第6期"
    toc = issue / "000 Table of Contents"
    toc.mkdir(parents=True)
    header = toc / "Chinese Content.tex"
    header.write_text("第 ? 卷，第 ? 期，总第 88 期\n", encoding="utf-8")
    assert "期头" in D.header_parse_error(str(issue))

    header.write_text("第 19 卷，第 5 期，总第 88 期\n", encoding="utf-8")
    assert D.header_parse_error(str(issue)) == ""

    # 注释里残留的 `?` 不得误报（真实期头已合法）。
    header.write_text("第 19 卷，第 5 期 % 旧模板：第 ? 卷，第 ? 期\n",
                      encoding="utf-8")
    assert D.header_parse_error(str(issue)) == ""

    # 真实目录下还有子目录时同样要扫到。
    sub = toc / "sub"
    sub.mkdir()
    header.write_text("第 19 卷，第 5 期，总第 88 期\n", encoding="utf-8")
    (sub / "期头.tex").write_text("第 ？ 卷，第 ？ 期\n", encoding="utf-8")
    assert "期头" in D.header_parse_error(str(issue))


def test_bug06_header_parse_error_keeps_legacy_fixture(tmp_path):
    # tests/test_b117_issue_steps.py 的旧夹具形状：<issue>/000/*.tex。
    issue = tmp_path / "旧期"
    legacy = issue / "000"
    legacy.mkdir(parents=True)
    (legacy / "目录.tex").write_text("第 ? 卷，第 ? 期，总第 90 期\n",
                                     encoding="utf-8")
    assert "期头" in D.header_parse_error(str(issue))
    (legacy / "目录.tex").write_text("第 19 卷，第 5 期，总第 90 期\n",
                                     encoding="utf-8")
    assert D.header_parse_error(str(issue)) == ""


def test_bug06_header_parse_error_tolerates_tex_escaped_space(tmp_path):
    # 引擎 patch_header 真实输出把转义空格留在期头里：`第\ ? 卷` / `第\ 19 卷`。
    issue = tmp_path / "2022年第6期"
    toc = issue / "000 Table of Contents"
    toc.mkdir(parents=True)
    header = toc / "Chinese Content.tex"

    header.write_text(r"\heiti{第\ ? 卷，第\ ? 期，总第\ ? 期}" + "\n",
                      encoding="utf-8")
    assert "期头" in D.header_parse_error(str(issue))

    header.write_text(r"\heiti{第\ 19 卷，第\ 19 期，总第\ 18 期}" + "\n",
                      encoding="utf-8")
    assert D.header_parse_error(str(issue)) == ""

    # 注释里的反斜杠形状 `?` 期头同样不得误报。
    header.write_text("% 旧模板：" + r"第\ ? 卷，第\ ? 期" + "\n",
                      encoding="utf-8")
    assert D.header_parse_error(str(issue)) == ""


# ── BUG-08：摘要取到率 ───────────────────────────────────────────────────
def test_bug08_summary_shows_abstract_rate_and_fallback():
    normal = [line for line in D.summary_lines(
        {"counts": {"zh_entries": 3, "en_entries": 2, "articles": 3,
                    "abstracts_ok": 2}})]
    assert any("摘要取到 2/3 篇" in line for line in normal)

    # 英文 fallback 不算摘要：ok=0 / missing=N 的载荷照实显示 0/N。
    fallback = [line for line in D.summary_lines(
        {"counts": {"zh_entries": 2, "en_entries": 1, "articles": 2,
                    "abstracts_ok": 0}})]
    assert any("摘要取到 0/2 篇" in line for line in fallback)

    annual = [line for line in D.summary_lines(
        {"mode": "annual", "counts": {"zh_entries": 1, "en_entries": 0,
                                      "articles": 0}})]
    assert not any("摘要" in line for line in annual)


@pytest.mark.parametrize("required,missing,reviews,review_abstracts", [
    (10, 0, 6, 0), (10, 0, 6, 3), (10, 1, 6, 3),
    (0, 0, 6, 0), (0, 0, 6, 2),
])
def test_b411_reviews_have_optional_abstracts_outside_required_rate(
        required, missing, reviews, review_abstracts):
    payload = _payload(counts={
        "zh_entries": required + reviews, "en_entries": 0,
        "articles": required + reviews,
        "abstracts_ok": required - missing + review_abstracts,
        "book_reviews": reviews, "review_abstracts": review_abstracts,
        "abstracts_required": required, "abstracts_missing": missing,
        # 正式目录分区与源稿类型不同，不能由专栏成员数推断书评数。
        "book_symposium_entries": 2,
    })
    app, page = _build_issue()
    page._dirpush_payload = payload
    blob = _blob(page._dirpush_result())
    assert f"书评 {reviews} 篇，摘要选填" in blob
    if required:
        assert f"中文摘要 {required - missing}/{required} 篇" in blob
        assert f"/{required + reviews} 篇" not in blob
    else:
        assert "0/0" not in blob and "中文摘要" not in blob
    if review_abstracts:
        assert f"书评摘要已收录 {review_abstracts} 篇" in blob
    else:
        assert "书评摘要已收录" not in blob


def test_b411_nonreview_symposium_member_still_requires_abstract_and_missing_is_visible():
    missing = "02 Synthetic Article: cnabstract（占位符）"
    payload = _payload(counts={
        "zh_entries": 2, "en_entries": 2, "articles": 2,
        "abstracts_ok": 1, "abstracts_required": 2, "abstracts_missing": 1,
        "book_reviews": 0, "review_abstracts": 0, "book_symposium_entries": 2,
    }, missing=[missing], warnings=[])
    app, page = _build_issue()
    page._dirpush_payload = payload
    blob = _blob(page._dirpush_result())
    assert "摘要取到 1/2 篇" in blob
    assert "书评" not in blob and "选填" not in blob
    assert f"待补 · {missing}" in blob
    texts = [c for c in _walk(page._dirpush_result())
             if isinstance(c, ft.Text) and c.value == f"待补 · {missing}"]
    assert len(texts) == 1 and texts[0].max_lines is None


@pytest.mark.parametrize("annual_marker", [
    {"mode": "annual"},
    {"mode": "annual", "annual": {"year": 2026, "included": [1]}},
    {"annual": {"year": 2026, "included": [1, 2]}},
])
def test_b411_annual_omits_abstracts_even_with_old_or_nonzero_counts(annual_marker):
    payload = _payload(counts={
        "zh_entries": 16, "en_entries": 16, "articles": 16,
        "abstracts_ok": 13, "abstracts_required": 10, "abstracts_missing": 0,
        "book_reviews": 6, "review_abstracts": 3,
    }, **annual_marker)
    blob = "\n".join(D.summary_lines(payload))
    assert "摘要" not in blob and "选填" not in blob
    assert "中文 16 / 英文 16" in blob


def test_b411_legacy_payload_keeps_rate_and_exposes_missing_without_reclassifying():
    payload = _payload(counts={"zh_entries": 2, "en_entries": 0,
                               "articles": 2, "abstracts_ok": 1},
                       missing=["Synthetic source: cnabstract"], warnings=["Synthetic warning"])
    lines = D.summary_lines(payload)
    assert "摘要取到 1/2 篇" in lines
    assert "待补 · Synthetic source: cnabstract" in lines
    assert "注意 · Synthetic warning" in lines
    assert not any("书评" in line for line in lines)


# ── BUG-07：纯函数判据 ───────────────────────────────────────────────────
def test_bug07_result_payload_state_and_artifact(tmp_path):
    docx = tmp_path / "目录摘要.docx"
    docx.write_bytes(b"docx")
    payload = _payload(outputs=[str(docx)])
    lines = ["日志行", *_json_lines(payload)]
    assert D.result_payload(lines) == payload
    assert D.result_payload(["不是 JSON"]) is None

    assert D.run_state(0, False, payload) == "done"
    assert D.run_state(0, False, {"ok": True}) == "done"
    assert D.run_state(0, False, {"ok": False}) == "error"
    assert D.run_state(2, False, {"ok": False}) == "error"
    assert D.run_state(0, True, payload) == "cancelled"

    assert D.result_artifact(payload) == str(docx)
    assert D.result_artifact({"ok": False, "outputs": [str(docx)]}) == ""
    assert D.result_artifact({"ok": True, "dry_run": True,
                              "outputs": [str(docx)]}) == ""
    assert D.result_artifact({"ok": True, "outputs": [str(tmp_path / "缺.docx")]}) == ""


# ── BUG-07：页面运行链（_run_calls） ─────────────────────────────────────
def test_bug07_run_calls_ok_false_is_error_without_artifact(tmp_path, engine,
                                                            monkeypatch):
    app, page = _build_issue()
    page.set_field("issue_dir", str(tmp_path / "期"))
    stale = tmp_path / "旧产物.docx"
    stale.write_bytes(b"old")
    payload = _payload(ok=False, outputs=[str(stale)],
                       warnings=["目标文件被占用，写入失败"])
    runs = [(0, _json_lines(payload), False)]
    _fake_runner(monkeypatch, runs, app)

    asyncio.run(page._run_calls([("dirpush", D.build_call(issue=str(tmp_path / "期")))]))
    status = page._status["dirpush"]
    assert status.state == "error"
    assert status.exit_code == 0
    assert status.artifact == ""
    assert page._dirpush_payload == payload

    card_text = _blob(page._dirpush_result())
    assert "推送失败" in card_text
    assert "旧产物" not in card_text
    assert _open_buttons(page._dirpush_result()) == []


def test_bug07_run_calls_nonzero_exit_and_cancel_leave_no_artifact(tmp_path, engine,
                                                                  monkeypatch):
    app, page = _build_issue()
    page.set_field("issue_dir", str(tmp_path / "期"))
    made = tmp_path / "半成品.docx"
    made.write_bytes(b"half")
    ok_payload = _payload(outputs=[str(made)])

    runs = [(1, ["Traceback (most recent call last):", "OSError: disk"],
             False)]
    _fake_runner(monkeypatch, runs, app)
    asyncio.run(page._run_calls([("dirpush", D.build_call(issue=str(tmp_path / "期")))]))
    assert page._status["dirpush"].state == "error"
    assert page._status["dirpush"].artifact == ""
    assert _open_buttons(page._dirpush_result()) == []

    # 取消：即使引擎先打了成功 JSON，也不得把产物归到本次。
    runs = [(0, _json_lines(ok_payload), True)]
    _fake_runner(monkeypatch, runs, app)
    asyncio.run(page._run_calls([("dirpush", D.build_call(issue=str(tmp_path / "期")))]))
    assert page._status["dirpush"].state == "cancelled"
    assert page._status["dirpush"].artifact == ""
    card_text = _blob(page._dirpush_result())
    assert "已取消" in card_text
    assert _open_buttons(page._dirpush_result()) == []


def test_bug07_rerun_success_shows_only_new_artifact(tmp_path, engine, monkeypatch):
    app, page = _build_issue()
    page.set_field("issue_dir", str(tmp_path / "期"))
    first = tmp_path / "第一版.docx"
    first.write_bytes(b"v1")
    second = tmp_path / "第二版.docx"
    second.write_bytes(b"v2")

    runs = [(0, _json_lines(_payload(outputs=[str(first)])), False)]
    _fake_runner(monkeypatch, runs, app)
    call = D.build_call(issue=str(tmp_path / "期"))
    asyncio.run(page._run_calls([("dirpush", call)]))
    assert page._status["dirpush"].artifact == str(first)

    runs = [(1, ["boom"], False)]
    _fake_runner(monkeypatch, runs, app)
    asyncio.run(page._run_calls([("dirpush", call)]))
    assert page._status["dirpush"].state == "error"
    assert page._status["dirpush"].artifact == ""

    runs = [(0, _json_lines(_payload(outputs=[str(second)])), False)]
    _fake_runner(monkeypatch, runs, app)
    asyncio.run(page._run_calls([("dirpush", call)]))
    assert page._status["dirpush"].state == "done"
    assert page._status["dirpush"].artifact == str(second)
    card_text = _blob(page._dirpush_result())
    assert second.name in card_text
    assert first.name not in card_text
    assert _open_buttons(page._dirpush_result())


def test_bug07_assembly_sequence_ok_false_banner_is_failure(tmp_path, engine,
                                                           monkeypatch):
    app, page = _build_issue()
    page.set_field("issue_dir", str(tmp_path / "期"))
    payload = _payload(ok=False, outputs=[],
                       warnings=["同名文件被占用，无法覆盖"])
    runs = [(0, _json_lines(payload), False)]
    _fake_runner(monkeypatch, runs, app)

    asyncio.run(ASM._run_sequence(
        page, ["dirpush"], {"dirpush": D.build_call(issue=str(tmp_path / "期"))}))
    assert page._status["dirpush"].state == "error"
    assert page._result.open_btn.visible is False
    assert "失败" in str(page._result.title.value or "")
    assert "完成" not in str(page._result.title.value or "")


def test_bug07_apply_status_keeps_legacy_error_tail(tmp_path, engine):
    app, page = _build_issue()
    stale = tmp_path / "旧产物.docx"
    stale.write_bytes(b"old")
    page._apply_status("dirpush", 0, False, artifact=str(stale),
                       payload=_payload(ok=False, outputs=[str(stale)]))
    status = page._status["dirpush"]
    assert status.state == "error" and status.artifact == ""
    card_text = _blob(page._dirpush_result())
    assert "推送失败" in card_text
    assert "旧产物" not in card_text


# ── T4 / D1：旧三个 dry-run 设置不得改变推送 argv 与参数区 ──────────────────
def _panel_with_legacy_true(page, tmp_path, *, annual: bool = False):
    """夹具：三个旧开关全 true，当期/年度推送输入齐全。"""
    app = page.app
    app.store.update_options(compileall_dry_run=True, dirpush_dry_run=True,
                             convert_dry_run=True)
    app.store.set("form.dirpush_mode", D.MODE_ANNUAL if annual else D.MODE_ISSUE)
    app.store.set("form.dirpush_year", "2026")
    app.store.set("form.dirpush_issues", "1,2,3")
    page.set_field("issue_dir", str(tmp_path / "期"))
    page.set_field("dirpush_out", str(tmp_path / "out"))
    return D.DirPushPanel(page)


@pytest.mark.parametrize("annual", [False, True])
def test_legacy_dry_run_settings_do_not_change_push_argv(tmp_path, engine,
                                                         monkeypatch, annual):
    app, page = _build_issue()
    panel = _panel_with_legacy_true(page, tmp_path, annual=annual)
    captured: list = []
    original = D.build_call

    def spy(**kwargs):
        call = original(**kwargs)
        captured.append(call)
        return call

    monkeypatch.setattr(D, "build_call", spy)
    panel.start()
    assert len(captured) == 1
    argv = args_of(captured[0])
    assert "--dry-run" not in argv
    assert "--issue" in argv and "--json" in argv
    if annual:
        assert "--annual" in argv and "--year" in argv
        assert _arg_value(argv, "--year") == "2026"
        assert _arg_value(argv, "--include-issues") == "1,2,3"
    else:
        assert "--annual" not in argv


def test_push_params_have_no_dry_run_switch_and_single_overwrite_note(tmp_path, engine):
    app, page = _build_issue()
    panel = _panel_with_legacy_true(page, tmp_path)
    rows = panel.params()
    blob = "\n".join(_blob(row) for row in rows)
    assert "只预演" not in blob
    assert "预演：只校验" not in blob
    assert blob.count("会被覆盖") == 1
    assert "输出根" in blob


def test_build_call_explicit_internal_dry_run_still_supported(tmp_path, engine):
    """T4↔T3 契约：显式内部 dry_run=True 仍可加 --dry-run（校验调用用）。"""
    call = D.build_call(issue=str(tmp_path / "期"), dry_run=True)
    assert "--dry-run" in args_of(call)
    call2 = D.build_call(issue=str(tmp_path / "期"))
    assert "--dry-run" not in args_of(call2)


# B-411：验证已挂载控件，两条运行链均不得依靠切页重建。
def _mounted_push(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "repo_warning", lambda *args, **kwargs: "")
    app, page = _build_issue()
    page.set_field("issue_dir", str(tmp_path / "合成一期"))
    page.activate("dirpush", source="test")
    box = page._dirpush_box
    assert box is not None and any(c is box for c in _walk(page._step_box))
    assert sum(c is box for c in _walk(page._step_box)) == 1
    assert sum(c is page._result.root for c in _walk(page._step_box)) == 1
    assert box.visible is False
    assert "在上方" not in _blob(box)
    # 结果位于参数前；运行中若依赖重建，会直接令测试失败。
    body = page._section_bodies["dirpush"]
    assert any(c is box for c in _walk(body.controls[0]))
    monkeypatch.setattr(page, "_rebuild_detail", lambda *a, **k: pytest.fail("运行不应重建页面"))
    return app, page, box


def _run_push(page, runner, call):
    if runner == "assembly":
        return asyncio.run(ASM._run_sequence(page, ["dirpush"], {"dirpush": call}))
    return asyncio.run(page._run_calls([("dirpush", call)]))


@pytest.mark.parametrize("runner", ["assembly", "pages"])
def test_b411_mounted_result_refreshes_first_run_rerun_and_issue_change(
        tmp_path, engine, monkeypatch, runner):
    app, page, box = _mounted_push(tmp_path, monkeypatch)
    updates = []
    monkeypatch.setattr(page, "_safe_update", lambda *controls: updates.extend(controls))
    call = D.build_call(issue=page.field("issue_dir"))
    for name in ("第一版.docx", "第二版.docx"):
        output = tmp_path / name
        output.write_bytes(b"synthetic")
        payload = _payload(outputs=[str(output)], counts={
            "zh_entries": 4, "articles": 4, "abstracts_ok": 3,
            "book_reviews": 2, "review_abstracts": 1,
            "abstracts_required": 2, "abstracts_missing": 0})

        async def run(call, *, on_line=None, **kwargs):
            assert page._dirpush_payload is None
            assert "正在生成" in _blob(box)
            assert _open_buttons(box) == []
            assert "第一版" not in _blob(box)
            for line in _json_lines(payload):
                on_line(line)
            return 0

        monkeypatch.setattr(EB, "run_call", run)
        _run_push(page, runner, call)
        assert page._dirpush_box is box and any(c is box for c in updates)
        assert box.visible is True and name in _blob(box)
        assert "中文摘要 2/2 篇；书评 2 篇，摘要选填" in _blob(box)
        assert "书评摘要已收录 1 篇" in _blob(box)
        assert _open_buttons(box)
        assert "推送摘要已生成。" not in _blob(box)
    assert "第一版" not in _blob(box)
    # 身份提交后、延迟重绘前，旧挂载结果立即消失。
    assert page._commit_issue_identity(str(tmp_path / "合成二期"))
    assert page._dirpush_box is box and box.visible is False
    assert "第二版" not in _blob(box) and _open_buttons(box) == []


@pytest.mark.parametrize("runner", ["assembly", "pages"])
@pytest.mark.parametrize("prior_success", [False, True])
@pytest.mark.parametrize("failure", ["exit", "json", "success_json_exit", "exception", "cancel", "declined"])
def test_b411_mounted_result_clears_first_and_rerun_failures(
        tmp_path, engine, monkeypatch, runner, prior_success, failure):
    app, page, box = _mounted_push(tmp_path, monkeypatch)
    call = D.build_call(issue=page.field("issue_dir"))
    old = tmp_path / "旧结果.docx"
    old.write_bytes(b"synthetic")
    if prior_success:
        _fake_runner(monkeypatch, [(0, _json_lines(_payload(outputs=[str(old)])), False)], app)
        _run_push(page, runner, call)
        assert "旧结果" in _blob(box)
    if failure == "exception":
        async def raising(*args, **kwargs):
            raise OSError("合成启动失败")
        monkeypatch.setattr(EB, "run_call", raising)
    elif failure == "declined":
        monkeypatch.setattr(app, "begin_run", lambda call: False)
        async def forbidden(*args, **kwargs):
            pytest.fail("取消启动不得调用引擎")
        monkeypatch.setattr(EB, "run_call", forbidden)
    else:
        payload = _payload(ok=failure != "json", outputs=[str(old)], warnings=["合成原因"])
        lines = ["合成磁盘失败"] if failure == "exit" else _json_lines(payload)
        code = 2 if failure in ("exit", "success_json_exit") else 0
        _fake_runner(monkeypatch, [(code, lines, failure == "cancel")], app)
    _run_push(page, runner, call)
    cancelled = failure in ("cancel", "declined")
    assert page._status["dirpush"].state == ("cancelled" if cancelled else "error")
    assert page._status["dirpush"].artifact == ""
    assert box.visible is True and page._dirpush_box is box
    assert ("已取消" if cancelled else "推送失败") in _blob(box)
    assert "旧结果" not in _blob(box)
    assert _open_buttons(box) == []
    if cancelled:
        assert page._dirpush_payload is None


def test_b411_many_warnings_collapse_but_single_missing_is_visible(monkeypatch, tmp_path):
    _, page, _ = _mounted_push(tmp_path, monkeypatch)
    payload = _payload(missing=["合成摘要缺失"], warnings=[f"合成提醒 {i}" for i in range(12)])
    rows = D.result_rows(page, payload)
    details = rows[-1]
    assert "待补 1 项 · 提醒 12 项" in _blob(details)
    detail_body = details.controls[1]
    assert detail_body.visible is False
    toggle = next(c for c in _walk(details) if getattr(c, "tooltip", "") == "展开待补与提醒")
    toggle.on_click(None)
    assert detail_body.visible is True
    assert "待补 · 合成摘要缺失" in _blob(detail_body)
    assert "注意 · 合成提醒 11" in _blob(detail_body)
    assert all(c.max_lines is None for c in _walk(detail_body) if isinstance(c, ft.Text))
    single = D.result_rows(page, _payload(missing=["合成摘要缺失"]))[-1]
    assert single.controls[1].visible is True


@pytest.mark.parametrize("state", ["skipped", "cancelled"])
def test_b411_pending_step_clears_mounted_old_result(tmp_path, engine, monkeypatch, state):
    app, page, box = _mounted_push(tmp_path, monkeypatch)
    old = tmp_path / "旧结果.docx"
    old.write_bytes(b"synthetic")
    _fake_runner(monkeypatch, [(0, _json_lines(_payload(outputs=[str(old)])), False)], app)
    _run_push(page, "assembly", D.build_call(issue=page.field("issue_dir")))
    assert _open_buttons(box)
    ASM._mark_pending(page, [], ["dirpush"], state)
    assert page._dirpush_payload is None
    assert "旧结果" not in _blob(box) and _open_buttons(box) == []
    assert ("跳过" if state == "skipped" else "已取消") in _blob(box)


def test_b411_build_failure_refreshes_mounted_result(tmp_path, monkeypatch):
    _, page, box = _mounted_push(tmp_path, monkeypatch)

    def invalid(*args, **kwargs):
        raise ValueError("合成参数失败")

    monkeypatch.setattr(ASM, "build_step_call", invalid)
    asyncio.run(ASM._run_sequence(page, ["dirpush"]))
    assert page._status["dirpush"].state == "error"
    assert box.visible is True and "推送失败" in _blob(box)
    assert "合成参数失败" in _blob(box)
    assert _open_buttons(box) == []


def _visible_blob(control):
    if control.visible is False:
        return ""
    own = str(control.value or "") if isinstance(control, ft.Text) else ""
    return "\n".join([own] + [_visible_blob(c) for c in _children(control)])


@pytest.mark.parametrize("runner", ["assembly", "pages"])
def test_b411_missing_abstract_success_is_visible_warning_without_duplicate(
        tmp_path, engine, monkeypatch, runner):
    app, page, box = _mounted_push(tmp_path, monkeypatch)
    output = tmp_path / "允许生成.docx"
    output.write_bytes(b"synthetic")
    first = "第 1 篇：缺少中文摘要，请补充源稿后重新生成"
    fourth = "第 4 篇：缺少中文摘要，请补充源稿后重新生成"
    payload = _payload(outputs=[str(output)], missing_abstract_indices=[1, 4],
        counts={"articles": 4, "zh_entries": 4, "abstracts_ok": 2,
                "book_reviews": 2, "review_abstracts": 2,
                "abstracts_required": 2, "abstracts_missing": 2},
        missing=["合成普通稿: myabstractCN", "合成访谈: myabstract（占位符）", "合成普通稿: mytitleCN"],
        warnings=[first] + [f"其他提醒 {n}" for n in range(20)])
    _fake_runner(monkeypatch, [(0, _json_lines(payload), False)], app)
    call = D.build_call(issue=page.field("issue_dir"))
    _run_push(page, runner, call)
    status = page._status["dirpush"]
    assert status.state == "warn" and status.exit_code == 0
    assert status.artifact == str(output) and _open_buttons(box)
    visible = _visible_blob(box)
    assert visible.count(first) == 1 and visible.count(fourth) == 1
    assert "中文摘要 0/2 篇；书评 2 篇，摘要选填" in visible
    assert "书评摘要已收录 2 篇" in visible
    assert "其他提醒 19" not in visible  # 其他提醒折叠，缺摘要不受影响。
    assert "myabstract" not in _blob(box)
    assert "mytitleCN" in _blob(box)  # 其他原始缺项照常保留。
    assert page._result.title.value == "推送文案已生成，2 篇稿件缺少中文摘要"
    assert page._result.title.color == page.t.palette.warn
    assert page._banner["level"] == "warn" and page._banner["artifact"] == str(output)
    # 下一次补齐后恢复成功状态，不能残留上轮缺摘要提醒。
    _fake_runner(monkeypatch, [(0, _json_lines(_payload(outputs=[str(output)],
                                                  missing_abstract_indices=[])), False)], app)
    _run_push(page, runner, call)
    assert page._status["dirpush"].state == "done"
    assert "缺少中文摘要" not in _blob(box)
    assert not page._banner or page._banner["level"] != "warn"


@pytest.mark.parametrize("payload", [
    _payload(counts={"articles": 2, "book_reviews": 2, "review_abstracts": 1,
                     "abstracts_ok": 1, "abstracts_required": 0, "abstracts_missing": 0},
             missing_abstract_indices=[]),
    _payload(mode="annual", missing_abstract_indices=[1]),
    _payload(annual={"year": 2030, "included": [2]}, missing_abstract_indices=[1]),
    _payload(missing=["旧结果: myabstractCN"]),
])
def test_b411_no_inferred_abstract_warning_for_reviews_annual_or_legacy(payload):
    assert D.abstract_notices(payload) == []
    assert D.run_state(0, False, payload) == "done"
    if payload.get("mode") == "annual" or payload.get("annual"):
        assert not any("摘要" in line for line in D.summary_lines(payload))
    if "missing_abstract_indices" not in payload:
        assert "待补 · 旧结果: myabstractCN" in D.summary_lines(payload)


@pytest.mark.parametrize("code,cancelled,ok,expected", [
    (2, False, True, "error"), (0, True, True, "cancelled"),
    (0, False, False, "error"),
])
def test_b411_missing_abstract_does_not_override_failure(code, cancelled, ok, expected):
    assert D.run_state(code, cancelled, _payload(ok=ok, missing_abstract_indices=[3])) == expected


def test_b411_cli_contract_keeps_raw_missing_and_emits_natural_notice(
        tmp_path, monkeypatch, capsys):
    import importlib.util
    from pathlib import Path
    from types import SimpleNamespace
    from slcn.pushcopy import render_docx

    spec = importlib.util.spec_from_file_location(
        "b411_dirpush_cli", Path(__file__).resolve().parents[2] / "Engine" / "dirpush.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    output = tmp_path / "out" / "推送.docx"
    raw_missing = ["合成普通稿: myabstractCN", "合成访谈: myabstract（占位符）", "合成普通稿: mytitleCN"]
    issue = SimpleNamespace(year=2030, number=2, vol=1, total=2, header_lines=[],
        with_en_toc=False, language="zh", column=None,
        zh_entries=[SimpleNamespace(is_column=False, is_book_symposium=False)] * 4,
        en_entries=[], articles=[SimpleNamespace(warnings=[]) for _ in range(4)],
        abstracts_ok=2, book_reviews=2, review_abstracts=2, abstracts_required=2,
        abstracts_missing=2, missing_abstract_indices=[1, 4], missing=raw_missing,
        warnings=[])
    monkeypatch.setattr(cli._collect, "collect_issue", lambda *a, **k: issue)
    monkeypatch.setattr(cli._collect, "issue_output_paths", lambda *a, **k:
                        (str(output.parent), str(output), str(output.parent / "settings.json")))
    monkeypatch.setattr(cli, "_settings_write", lambda *a, **k: None)
    monkeypatch.setattr(render_docx, "render_issue_docx", lambda data, path: Path(path).write_bytes(b"synthetic"))
    args = SimpleNamespace(issue=str(tmp_path / "input"), dry_run=False, with_en_toc=False)
    assert cli._run_issue(args, str(output.parent), True) == 0
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["ok"] is True and output.is_file()
    assert result["missing_abstract_indices"] == [1, 4]
    assert result["missing"] == raw_missing
    assert result["counts"]["abstracts_missing"] == 2
    assert captured.err.count("第 1 篇：缺少中文摘要，请补充源稿后重新生成") == 1
    cli._emit(result, False)
    human = capsys.readouterr()
    assert human.err.count("第 4 篇：缺少中文摘要，请补充源稿后重新生成") == 1
    assert "myabstract" not in human.err and "mytitleCN" in human.err
    assert "中文摘要 0/2 篇；书评 2 篇，摘要选填；书评摘要已收录 2 篇" in human.out
    assert "第 2 篇" not in human.err and "第 3 篇" not in human.err
    # 年度只含一期也不输出摘要提示，旧载荷仍展示原始缺项。
    annual = dict(result, mode="annual", annual={"year": 2030, "included": [2]}, missing=[])
    cli._emit(annual, False)
    human = capsys.readouterr()
    assert "摘要" not in human.out + human.err
    legacy = dict(result)
    legacy.pop("missing_abstract_indices")
    cli._emit(legacy, False)
    assert "合成普通稿: myabstractCN" in capsys.readouterr().err


@pytest.mark.parametrize("dry_run,expected", [
    (False, "推送文案已生成，1 篇稿件缺少中文摘要"),
    (True, "预览完成，1 篇稿件缺少中文摘要"),
])
def test_b411_completion_warning_counts_and_dry_run(dry_run, expected):
    payload = _payload(dry_run=dry_run, missing_abstract_indices=[4])
    assert D.completion_warning(payload) == expected
    assert "请补充" not in D.completion_warning(payload)


@pytest.mark.parametrize("runner", ["assembly", "pages"])
def test_b411_dry_run_warning_banner_never_claims_generation(
        tmp_path, engine, monkeypatch, runner):
    app, page, box = _mounted_push(tmp_path, monkeypatch)
    output = tmp_path / "尚未生成.docx"
    payload = _payload(dry_run=True, outputs=[str(output)], missing_abstract_indices=[3])
    _fake_runner(monkeypatch, [(0, _json_lines(payload), False)], app)
    _run_push(page, runner, D.build_call(issue=page.field("issue_dir"), dry_run=True))
    assert page._result.title.value == "预览完成，1 篇稿件缺少中文摘要"
    assert page._status["dirpush"].state == "warn"
    assert page._status["dirpush"].artifact == "" and _open_buttons(box) == []
    assert not output.exists()
