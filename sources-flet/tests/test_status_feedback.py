"""哑更新修复 · 可感知状态反馈契约（不启 GUI、不跑打包、不联网）。

背景：选目录识别篇数、刷新完成/失败等关键状态变化原先只更新小号灰字
（`C.text(..., "small", text_muted)` 静默 `.value=`），用户察觉不到。
统一原语 `C.StatusView`（色点 + 语气色文本）按 tone 渲染：ok 绿+加粗、
run accent、warn 黄、error 红、idle/info 才灰。本文件断言原语与首批接入面
（issue_paging 选目录摘要 / 刷新消息）的状态转换可感知。
"""
from __future__ import annotations

from types import SimpleNamespace

import flet as ft

from ui import components as C
from ui.tokens import Tokens

from test_issue_paging_flow import PagingPage, _result


def _weight_name(t: Tokens, ctl: ft.Text) -> str:
    for name in ("regular", "medium", "semibold", "bold"):
        if ctl.weight == getattr(ft.FontWeight, t.weight(name)):
            return name
    return str(ctl.weight)


def test_status_view_ok_is_green_semibold_and_visible():
    t = Tokens("light")
    view = C.StatusView(t)
    view.set("本期按当前 3 个编号目录刷新", "ok")
    assert view.label.value == "本期按当前 3 个编号目录刷新"
    assert view.label.color == t.palette.success
    assert _weight_name(t, view.label) == "semibold"
    assert view.dot.bgcolor == t.palette.success
    assert view.root.visible is True


def test_status_view_tones_map_to_distinct_cues():
    t = Tokens("light")
    view = C.StatusView(t)
    expect = {"run": t.palette.accent, "warn": t.palette.warn,
              "error": t.palette.error, "info": t.palette.text_muted,
              "idle": t.palette.text_faint}
    for tone, color in expect.items():
        view.set("状态", tone)
        assert view.label.color == color, tone
        assert view.dot.bgcolor == color, tone
    # 成功/警告/失败加粗，运行中/提示/空闲常规——颜色+字重双重可感知。
    view.set("x", "error")
    assert _weight_name(t, view.label) == "semibold"
    view.set("x", "run")
    assert _weight_name(t, view.label) == "regular"


def test_status_view_empty_hides_unless_asked():
    t = Tokens("light")
    hidden = C.StatusView(t)
    hidden.set("", "idle")
    assert hidden.root.visible is False
    shown = C.StatusView(t, visible_when_empty=True)
    shown.set("", "idle")
    assert shown.root.visible is True


def test_status_view_unknown_tone_falls_back_to_idle_not_success():
    t = Tokens("light")
    view = C.StatusView(t)
    view.set("状态", "bogus")
    assert view.label.color == t.palette.text_faint
    assert view.label.color != t.palette.success


def _panel(tmp_path):
    from ui import issue_paging

    issue = tmp_path / "合成一期"
    issue.mkdir()
    page = PagingPage(issue)
    page._issue_order_panel = SimpleNamespace(
        refresh_order_result={"status": "completed", "excluded": []},
        refresh_order_needs_confirmation=False,
    )
    panel = issue_paging.PagingPanel(page)
    panel.controls()
    return page, panel, issue


def test_paging_selection_and_message_views_are_status_views(tmp_path):
    _, panel, _ = _panel(tmp_path)
    assert isinstance(panel.selection_view, C.StatusView)
    assert isinstance(panel.message_view, C.StatusView)


def test_paging_ready_summary_is_perceptible_green(tmp_path):
    page, panel, _ = _panel(tmp_path)
    panel._set_summary("本期按当前 3 个编号目录刷新", "ok")
    panel._render()
    assert panel.selection_view.label.color == page.t.palette.success
    assert panel.selection_view.root.visible is True
    assert _weight_name(page.t, panel.selection_view.label) == "semibold"


def test_paging_refresh_completed_message_is_green(tmp_path):
    page, panel, issue = _panel(tmp_path)
    panel._consume("apply", 0, _result(issue, "completed"), panel.options(), False)
    panel._render()
    assert panel.message_tone == "ok"
    assert panel.message_view.label.color == page.t.palette.success


def test_paging_refresh_failure_message_is_red(tmp_path):
    page, panel, issue = _panel(tmp_path)
    panel._consume("apply", 1, {"status": "error", "error": "boom"}, panel.options(), False)
    panel._render()
    assert panel.message_tone == "error"
    assert panel.message_view.label.color == page.t.palette.error


def test_paging_reading_selection_is_accent_running(tmp_path):
    page, panel, _ = _panel(tmp_path)
    panel._set_summary("正在读取编号目录", "run")
    panel._render()
    assert panel.selection_view.label.color == page.t.palette.accent


def _order_panel(tmp_path):
    from ui import issue_order

    issue = tmp_path / "合成一期"
    issue.mkdir()
    page = PagingPage(issue)
    panel = issue_order.IssueOrderPanel(page)
    panel.controls()
    return page, panel, issue


def test_order_status_view_is_status_view(tmp_path):
    _, panel, _ = _order_panel(tmp_path)
    assert isinstance(panel._status_view, C.StatusView)


def test_order_cancelled_status_is_warn(tmp_path):
    page, panel, _ = _order_panel(tmp_path)
    panel._consume("apply", 1, {"status": "error"}, None, True)
    panel._render()
    assert panel.status_tone == "warn"
    assert panel._status_view.label.color == page.t.palette.warn


def test_order_docx_generated_status_is_green(tmp_path):
    page, panel, _ = _order_panel(tmp_path)
    panel._consume("docx", 0, {"status": "completed", "docx": "/x/排序决策稿.docx"}, None, False)
    panel._render()
    assert panel.status_tone == "ok"
    assert panel._status_view.label.color == page.t.palette.success


def test_order_draft_error_status_is_red(tmp_path):
    page, panel, _ = _order_panel(tmp_path)
    panel._consume("draft", 1, {"status": "error", "error": "boom"}, None, False)
    panel._render()
    assert panel.status_tone == "error"
    assert panel._status_view.label.color == page.t.palette.error