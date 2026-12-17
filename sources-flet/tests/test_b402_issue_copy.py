"""B-402 阶段四：整期范围、报告时效和产物含义的文案守卫。"""
from __future__ import annotations

import os
import time
from types import SimpleNamespace

import flet as ft
import main as M  # noqa: F401
from ui import dirpush as DP
from ui import issue_view as IV
from ui import toc as TOC
from ui.tokens import Tokens


def test_report_status_names_source_and_snapshot_freshness(tmp_path):
    issue = tmp_path / "issue"
    issue.mkdir()
    old = issue / "信息检查-旧.txt"
    latest = issue / "信息检查-新.txt"
    old.write_text("old", encoding="utf-8")
    latest.write_text("new", encoding="utf-8")
    os.utime(old, (time.time() - 120, time.time() - 120))

    old_status = TOC.report_status(str(issue), str(old))
    latest_status = TOC.report_status(str(issue), str(latest))
    assert "手动选择" in old_status
    assert "检查时的结果" in old_status and "稿件之后有变动请重新检查" in old_status
    assert "本期最新报告" in latest_status
    assert "文件修改：" in latest_status


def test_text_only_explains_intermediate_writes_and_settings_save():
    assert ".toolbox-tmp" in TOC.TEXT_ONLY_HINT
    assert "结果 JSON" in TOC.TEXT_ONLY_HINT
    assert "栏目表" in TOC.TEXT_ONLY_HINT and "自动保存" in TOC.TEXT_ONLY_HINT
    assert "不落位到 000" in TOC.TEXT_ONLY_HINT


def test_directory_summary_means_word_file_write_and_overwrite():
    payload = {
        "ok": True,
        "outputs": ["/tmp/b402/issue/目录摘要.docx"],
        "counts": {"articles": 2, "zh_entries": 2, "en_entries": 2,
                   "abstracts_ok": 1},
    }
    lines = DP.summary_lines(payload)
    assert any("输出：/tmp/b402/issue/目录摘要.docx" in line for line in lines)
    assert any("摘要取到 1/2 篇" in line for line in lines)


def test_merge_empty_pdf_state_does_not_claim_issue_is_complete():
    fake = SimpleNamespace(
        t=Tokens("light", 1.0, 96), _merge_info={"pages": 0, "missing": 1},
        _merge_run={}, _merge_shell=lambda rows, **kwargs: rows,
    )
    rows = IV._merge_result(fake)
    texts = [str(node.value) for row in rows for node in _walk(row)
             if isinstance(node, ft.Text)]
    joined = "\n".join(texts)
    assert "不代表整期齐备" in joined
    assert "刷新页码" in joined


def test_merge_product_with_missing_article_is_marked_incomplete():
    fake = SimpleNamespace(
        t=Tokens("light", 1.0, 96), _merge_info={"pages": 1, "missing": 1,
                                                   "names": "02 Synthetic Missing"},
        _merge_run={"state": "done", "code": 0},
        _merge_shell=lambda rows, **kwargs: rows,
        _merge_rows=lambda rows: rows,
        _merge_product_ok=lambda path: bool(path),
        _merge_actions=lambda path: [],
    )
    rows = IV._merge_result(fake)
    assert any("缺 1 篇，整期未齐备" in line for line, _tone in rows)
    assert any("02 Synthetic Missing" in line for line, _tone in rows)


def _walk(control):
    yield control
    for attr in ("controls", "content"):
        value = getattr(control, attr, None)
        if isinstance(value, (list, tuple)):
            for item in value:
                if isinstance(item, ft.Control):
                    yield from _walk(item)
        elif isinstance(value, ft.Control):
            yield from _walk(value)
