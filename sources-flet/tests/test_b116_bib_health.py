"""批 115 BPAGES-A：库健康页契约测试（EB 全 mock）。

数字口径：76 = 警告句数，12 = 规则类数，冲突行 135 条记录 / 157 处差异。
确认非重复只写 sidecar，不写库；先 dry-run 再 apply。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import flet as ft
import pytest

from services import engine_bridge as EB
from ui import bib_health as HV
from ui.tokens import Tokens


EXPECTED_RULES = {
    "conflict_pending": ("冲突待裁决", "警告"),
    "near_duplicates": ("近似重复", "警告"),
    "duplicate_content": ("内容重复", "警告"),
    "missing_title": ("缺题名", "警告"),
    "missing_author": ("缺作者", "警告"),
    "missing_year": ("缺年份", "警告"),
    "bad_doi": ("DOI 格式", "警告"),
    "unknown_entry_type": ("未知条目类型", "警告"),
    "alias_duplicate": ("别名重复", "警告"),
    "alias_self": ("别名指向自身", "警告"),
    "alias_ambiguous": ("别名歧义", "警告"),
    "alias_conflict": ("别名冲突", "警告"),
    "unverified": ("未核实", "提示"),
    "needs_inversion": ("姓名未倒装", "提示"),
    "health_ignore": ("忽略清单损坏", "警告"),
}


class _FakeStore:
    def __init__(self) -> None:
        self.data = {}

    def set(self, key, value) -> None:
        self.data[key] = value


class _FakePage:
    def __init__(self, width: int = 1160) -> None:
        self.on_keyboard_event = None
        self.dialogs = []
        self.tasks = []
        self.width = width

    def show_dialog(self, dialog) -> None:
        self.dialogs.append(dialog)

    def pop_dialog(self) -> None:
        self.dialogs.pop()

    def run_task(self, fn) -> None:
        self.tasks.append(fn)


class _Host:
    def __init__(self, width: int = 1160) -> None:
        self.t = Tokens("light")
        self.page = _FakePage(width)
        self.app = SimpleNamespace(store=_FakeStore(), notes_repo="", window_w=width,
                                   copy_text=lambda text: None)
        self.stats_data = {"db": "/tmp/lib/bibliography.jsonl", "sha256": "9c02" + "b" * 60}
        self.view = ""

    def mark(self, event, **kwargs) -> None:
        pass

    def _render(self) -> None:
        pass

    def set_view(self, view) -> None:
        self.view = view


def _walk(control) -> list:
    out = [control]
    content = getattr(control, "content", None)
    if content is not None:
        out.extend(_walk(content))
    for child in getattr(control, "controls", None) or ():
        out.extend(_walk(child))
    for child in getattr(control, "actions", None) or ():
        out.extend(_walk(child))
    return out


def _texts(control) -> list[str]:
    out = []
    for node in _walk(control):
        for attr in ("value", "content", "label", "hint_text"):
            value = getattr(node, attr, None)
            if isinstance(value, str):
                out.append(value)
    return out


ITEMS = [
    {"code": "conflict_pending", "count": 135, "pending_records": 135,
     "pending_total": 157, "records": ["li2024analysis · title", "chen2023logic · year"]},
    {"code": "near_duplicates", "count": 12, "records": ["wang2020a ≈ wang2020b"] * 12},
    {"code": "duplicate_content", "count": 2, "records": ["g1a|g1b|g1c", "g2a|g2b"]},
    {"code": "missing_title", "count": 5, "records": ["k1", "k2"]},
    {"code": "missing_author", "count": 4, "records": ["k3"]},
    {"code": "missing_year", "count": 3, "records": ["k4"]},
    {"code": "bad_doi", "count": 2, "records": ["k5"]},
    {"code": "unknown_entry_type", "count": 1, "records": ["k6"]},
    {"code": "alias_duplicate", "count": 1, "records": ["k7"]},
    {"code": "unverified", "count": 7, "records": ["k8"]},
    {"code": "needs_inversion", "count": 4, "records": ["k9"]},
    {"code": "health_ignore", "count": 1, "records": ["k10"]},
]

LINT = {
    "db": "/tmp/lib/bibliography.jsonl",
    "ok": True,
    "errors": [],
    "warnings": ["w"] * 76,
    "warning_items": ITEMS,
    "counts": {"records": 3883, "errors": 0, "warnings": 76,
               "near_duplicates": 12, "near_duplicates_acknowledged": 9,
               "conflicts_pending": {"records": 135, "total": 157}},
}


def _loaded(monkeypatch, data=None, width: int = 1160):
    payload = data or LINT
    monkeypatch.setattr(EB, "read_json_command",
                        lambda call, **kw: {"ok": True, "json": payload, "code": 1,
                                            "lines": [], "argv": call.argv})
    host = _Host(width)
    view = HV.HealthView(host)
    asyncio.run(view._load())
    return host, view


def test_health_running_dock_is_accent_status():
    view = HV.HealthView(_Host())
    view.running = True
    dock = view._dock()
    status = next(node for node in _walk(dock)
                  if isinstance(node, ft.Text) and node.value == "体检运行中…")
    assert status.color == view.t.palette.accent


@pytest.mark.parametrize("code, expected", EXPECTED_RULES.items())
def test_health_rule_labels_and_severities(code, expected):
    expected_label, expected_severity = expected
    assert HV.rule_label(code) == expected_label
    assert HV.severity_of(code) == expected_severity


def test_health_rule_mapping_is_complete():
    assert set(HV.RULE_LABELS) == set(EXPECTED_RULES)
    assert set(HV.WARN_CODES) == {
        code for code, (_, severity) in EXPECTED_RULES.items() if severity == "警告"
    }


def test_health_unit_counts_and_keys():
    assert HV.rule_label("conflict_pending") == "冲突待裁决"
    assert HV.count_text(ITEMS[0]) == "135 条"
    assert HV.count_hint(ITEMS[0]) == "157 处差异；去待处理"
    assert HV.count_text(ITEMS[1]) == "12 对"
    assert HV.count_text(ITEMS[2]) == "2 组"
    assert HV.record_keys("a ≈ b") == ["a", "b"]
    assert HV.record_keys("g1a|g1b|g1c") == ["g1a", "g1b", "g1c"]
    assert HV.severity_of("unverified") == "提示"
    assert HV.severity_of("conflict_pending") == "警告"


def test_health_band_and_conflict_units(monkeypatch):
    host, view = _loaded(monkeypatch)
    texts = _texts(view.build())
    joined = " ".join(texts)
    assert texts.count("库健康") == 1
    assert not any(isinstance(n, ft.Card) for n in _walk(view.build()))
    for value in ("76", "0", "12", "9"):
        assert value in texts
    assert "警告句数（非记录数）" in joined
    assert "135 条" in texts and "157 处差异；去待处理" in joined
    assert "135 条冲突" not in joined


def test_health_table_paging_and_header(monkeypatch):
    host, view = _loaded(monkeypatch)
    tree = view.build()
    assert len(view.rows) == 9
    joined = " ".join(_texts(tree))
    assert "显示 9 / 12 类" in joined
    assert "载入更多（3）" in joined
    assert "示例记录" in joined  # 1160 宽显示
    header30 = [n for n in _walk(tree)
                if isinstance(n, ft.Container) and n.height == host.t.px(30)]
    row32 = [n for n in _walk(tree)
             if isinstance(n, ft.Container) and n.height == host.t.px(32)]
    assert header30 and len(row32) >= 9
    assert "重新体检" in joined


def test_health_expand_shows_records(monkeypatch):
    host, view = _loaded(monkeypatch)
    view._toggle_expand("conflict_pending")
    texts = " ".join(_texts(view._table()))
    assert "li2024analysis · title" in texts
    assert "共 135 项" in texts
    assert "查看全部" in texts


@pytest.mark.parametrize("width", [1000, 1160])
def test_health_same_page_updates_keep_scroller_and_filter_focus(monkeypatch, width):
    host, view = _loaded(monkeypatch, width=width)
    tree = view.build()
    host.view_slot = ft.Container(content=tree)
    monkeypatch.setattr(host, "_render", lambda: pytest.fail("same-page host rebuild"))
    form, scrollbar = tree._bib_body.content.controls
    search = form._bib_filter_field
    table = view._table_scroll
    assert table is not None

    def find_row(code):
        return next(n for n in _walk(scrollbar)
                    if isinstance(n, ft.Container) and n.height == host.t.px(32)
                    and n.on_click and HV.rule_label(code) in _texts(n))

    find_row("near_duplicates").on_click(None)
    assert view._table_scroll is table
    assert "near_duplicates" in view.expanded
    assert "共 12 项 · 最多展示 4 条" in _texts(scrollbar)
    checkbox = next(n for n in _walk(find_row("near_duplicates")) if isinstance(n, ft.Checkbox))
    checkbox.value = True
    checkbox.on_change(SimpleNamespace(control=checkbox))
    assert view.selected == {"near_duplicates"}
    stage = next(n for n in _walk(scrollbar) if getattr(n, "content", None) == "确认标记")
    stage.on_click(None)
    assert view.staged and view._check_slot.content.disabled
    confirm = next(n for n in _walk(scrollbar) if getattr(n, "_bib_confirm_bar", False))
    confirm._bib_repreview_btn.on_click(None)
    assert not view.staged and not view._check_slot.content.disabled

    more = next(n for n in _walk(scrollbar) if getattr(n, "content", None) == "载入更多（3）")
    more.on_click(None)
    assert len(view.rows) == 12
    search.value = "near_duplicates"
    search.on_change(SimpleNamespace(control=search))
    assert [row["code"] for row in view.rows] == ["near_duplicates"]
    select = next(n for n in _walk(form) if isinstance(n, ft.PopupMenuButton))
    select._pick("missing_title")()
    assert view.rule_filter == "missing_title" and not view.rows
    assert host.view_slot.content is tree
    assert any(node is scrollbar for node in _walk(tree))
    assert host.page._bib_filter_state["field"] is search
    assert any(node is search for node in _walk(tree))


def test_health_narrow_hides_sample_column(monkeypatch):
    host, view = _loaded(monkeypatch, width=1000)
    texts = " ".join(_texts(view.build()))
    assert "示例记录" not in texts
    assert "规则" in texts and "严重度" in texts and "记录数" in texts
    assert not any(getattr(n, "scroll", None) == ft.ScrollMode.ALWAYS
                   for n in _walk(view.build()))


def test_health_ack_dry_run_then_apply(monkeypatch):
    host, view = _loaded(monkeypatch)
    calls = []

    def fake_read(call, **kw):
        calls.append(call)
        added = 0 if "--dry-run" in call.argv else 2
        return {"ok": True, "json": {"added": added}, "code": 0, "lines": [],
                "argv": call.argv}

    monkeypatch.setattr(EB, "read_json_command", fake_read)
    view.items[1]["records"] = ["wang2020a ≈ wang2020b"]
    view.selected = {"near_duplicates"}
    view.stage_ack()
    assert view.staged is True
    asyncio.run(view._apply_ack())
    assert len(calls) == 2
    assert "--dry-run" in calls[0].argv and "--dry-run" not in calls[1].argv
    assert "已标记 2 项" in view.success and "库未改" in view.success
    assert view.selected == set()
    assert view.staged is False


def test_health_empty_state(monkeypatch):
    empty = {"warning_items": [], "counts": {"errors": 0, "warnings": 0,
                                             "near_duplicates_acknowledged": 0}}
    host, view = _loaded(monkeypatch, data=empty)
    texts = " ".join(_texts(view.build()))
    assert "没有待处理警告" in texts
    assert "重新体检" in texts
    assert "没有待处理警告" in texts  # 空态保留表头之下的一行
    header30 = [n for n in _walk(view.build())
                if isinstance(n, ft.Container) and n.height == host.t.px(30)]
    assert header30
