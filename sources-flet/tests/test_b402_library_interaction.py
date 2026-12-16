"""B-402 引用库交互文案与边界回归；所有路径与材料均为合成数据。"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import flet as ft

from services import bib_git as GIT
from ui import bib_ai_assist as AI_VIEW
from ui import settings_detail as SETTINGS
from ui import tokens
from ui.bib_version_sync import BibVersionSyncView


def _walk(control):
    yield control
    for child in getattr(control, "controls", None) or ():
        yield from _walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from _walk(content)


def _texts(control) -> list[str]:
    return [str(node.value) for node in _walk(control)
            if isinstance(node, ft.Text) and node.value is not None]


def test_lookup_setting_explains_existing_backfill_and_r3_sequence():
    class Store:
        def __init__(self):
            self.data = {"bibdb": {"lookup_enabled": False}}
            self.writes = []

        def get(self, key, default=None):
            return self.data.get(key, default)

        def set(self, key, value):
            self.writes.append((key, value))

    store = Store()
    page = SimpleNamespace(
        t=tokens.Tokens(),
        app=SimpleNamespace(store=store),
        _refresh_dirty_status=lambda: None,
    )

    tree = SETTINGS._bib(page)
    text = " ".join(_texts(tree))

    assert "供兼容旧版核实流程使用" in text
    assert "普通初排与当前 AI 辅助初排均按各自流程查库" in text
    assert "reference.bib 自动回填仍会照常进行" in text
    assert "第一阶段按正文实际引用行" in text
    assert "回件后再查库并比对" in text
    assert "所选独立 Bib" in text and "不写中央库" in text
    assert not store.writes


def test_version_status_copy_does_not_claim_a_library_write():
    page = SimpleNamespace(t=tokens.Tokens())
    view = BibVersionSyncView(page)
    view.probe = {
        "ok": True, "branch": "main", "head": "a" * 40,
        "upstream": "origin/main", "ahead": 2, "behind": 0,
        "dirty_db": False, "dirty_other": 0, "identity": "editor",
        "commits": [{"sha": "b" * 40, "subject": "fixture commit"}],
        "warnings": [],
    }

    text = " ".join(_texts(view._status_card()))

    assert "版本状态只反映 Git 记录" in text
    assert "不表示本次操作已写库" not in text  # status card stays factual and scoped
    assert "本页不会执行 pull" in text
    assert "已写库" not in text


def test_readonly_git_location_error_does_not_imply_write_happened(tmp_path, monkeypatch):
    db = tmp_path / "bib_db" / "bibliography.jsonl"
    db.parent.mkdir(parents=True)
    db.write_text("synthetic-only\n", encoding="utf-8")
    monkeypatch.setattr(GIT, "find_git", lambda: "git")
    monkeypatch.setattr(GIT, "_run", lambda *args, **kwargs:
                        (128, "", "fatal: not a git repository"))

    result = GIT.locate_repo(str(db))

    assert result["ok"] is False
    assert "无法读取版本状态或生成提交" in result["error"]
    assert "已写库" not in result["error"]


def test_r3_caption_discloses_scope_and_second_phase_lookup():
    view = object.__new__(AI_VIEW.BibAiAssistView)
    view._taskbook_cache = {"text": (
        "## 文献核实\n- 可用材料：待核条目 2 条，正文引用缺条 0 条。\n")}

    text = view._r3_scope_caption()

    assert "正文引用任务书" in text
    assert "预计委派 2 条" in text
    assert "未引用条目不纳入范围" in text
    assert "首阶段不查引用库" in text
    assert "回件后第二阶段再查库并比对" in text
