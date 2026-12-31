"""批 115 六步详情运行期契约（D1-115-26 / D1-115-29）。

覆盖：infocheck 五列表格/筛选、D3 下线编译预扫描后 refresh 页签的
PagingPanel 契约、cleantemp 默认只预演与预览失效、merge 覆盖确认（两出口）、
dirpush 输入校验、toc 仅生成 tex 默认 false；不启动真 GUI。
"""
from __future__ import annotations

import inspect
import asyncio
import os
import time
from pathlib import Path
from types import SimpleNamespace

import flet as ft
import pytest

from services import engine_bridge as EB
from ui import assembly as ASM
from ui import checks as CK
from ui import dirpush as DP
from ui import issue_fields as IF
from ui import pages as P
from ui import toc as TOC

from test_b112_post_b import _FakeApp, _build_issue, _walk


def _labels(dialog) -> list[str]:
    out = []
    for ctl in list(dialog.actions or []) + [dialog.content]:
        for c in _walk(ctl):
            if isinstance(c, ft.Text):
                out.append(str(c.value))
            elif isinstance(c, (ft.Button, ft.FilledButton, ft.OutlinedButton,
                                ft.TextButton)):
                out.append(str(getattr(c, "content", "")))
    return out


def _article(**kw):
    data = {
        "folderName": "01 王路", "volume": "5", "issue": "2026", "year": "2026",
        "startPage": "19", "endPage": "40", "pages": "18",
        "actualPDFPages": 20, "fontSize": "10.5", "lineSpacing": "1.35",
        "firstAuthorChinese": "王路", "chineseTitle": "意义理论导论", "hasPDF": True,
    }
    data.update(kw)
    return CK.normalize_article(data)


# ── infocheck：5 列 + 筛选 + 行内展开 ────────────────────────────────
def test_info_table5_five_columns_and_expand_row():
    t = _FakeApp().t
    arts = [_article(),
            _article(folderName="02 张三", firstAuthorChinese="张三",
                     chineseTitle="指称与模态", hasPDF=False, actualPDFPages=None)]
    table = CK.build_info_table5(t, arts, active_filter="all",
                                 expanded="01 王路", on_toggle=lambda k: None,
                                 on_copy=lambda a: None)
    texts = [str(c.value) for c in _walk(table) if isinstance(c, ft.Text)]
    for head in CK.INFO5_COLUMNS:
        assert head in texts, head
    assert any("18 / 20" in x for x in texts)
    assert any("18 / —" in x for x in texts)
    # 展开详情区分双语题名、署名，并保留文件夹与复制入口。
    assert any("第一作者" in x and "王路" in x for x in texts)
    assert any("中文标题" in x for x in texts)
    assert any("文件夹" in x for x in texts)
    buttons = [str(getattr(c, "content", "")) for c in _walk(table)
               if isinstance(c, (ft.Button, ft.FilledButton, ft.OutlinedButton,
                                 ft.TextButton))]
    assert any("复制该行" in x for x in buttons), buttons


def test_info_pages_cell_and_filters():
    text, tone = CK.info_pages_cell(_article())
    assert text == "18 / 20" and tone == "error"
    text, tone = CK.info_pages_cell(_article(actualPDFPages=None, hasPDF=False))
    assert tone == "warn" and "—" in text
    arts = [_article(), _article(folderName="02 张三", actualPDFPages=None,
                                 hasPDF=False)]
    assert len(CK.info_filter(arts, "all")) == 2
    assert len(CK.info_filter(arts, "issues")) == 1
    assert len(CK.info_filter(arts, "missing")) == 1
    counts = CK.info_counts(arts)
    assert "2" in counts


def test_infocheck_default_filter_is_all():
    page, _root = _build_issue()
    page.activate("infocheck", source="test")
    assert page._info_filter == "all"


def _toc_article(**kw):
    data = dict(folderName="01 示例", pages="20", actualPDFPages=20,
                chineseTitle="示例题名", englishTitle="Example title",
                firstAuthorChinese="示例作者", firstAuthorEnglish="Example Author",
                displayTitle="示例题名", displayAuthor="示例作者", tocMissing=[])
    data.update(kw)
    return _article(**data)


@pytest.mark.parametrize("display_title,display_author", [
    ("English title", "English Author"), ("", ""), (None, None),
])
def test_b408_engine_display_fields_override_raw_placeholders(display_title, display_author):
    row = _toc_article(chineseTitle="标题", englishTitle="空",
                       firstAuthorChinese="作者", firstAuthorEnglish="Author",
                       displayTitle=display_title, displayAuthor=display_author,
                       tocMissing=list(CK.TOC_FIELDS))
    assert row["title"] == (display_title or "（无标题）")
    assert row["author"] == (display_author or "—")
    assert all(row[k] == "" for k in ("title_zh", "title_en", "author_zh", "author_en"))
    assert "标题" not in row.values() and "空" not in row.values()


@pytest.mark.parametrize("field,label", list(CK.TOC_FIELDS.items()))
def test_b408_each_engine_missing_field_warns_without_page_inconsistency(field, label):
    row = _toc_article(tocMissing=[field])
    payload = {"articles": [], "inconsistencies": []}
    assert CK.info_level(payload, [row], []) == "warn"
    assert CK.inconsistencies(payload, [row]) == []
    summary = CK.info_summary(payload, articles=[row], notes=[])
    assert "源稿目录待补 1 篇 / 1 项" in summary and label in summary
    assert "卷号/期号/年份一致，页数与 PDF 相符" in summary
    assert "「编辑稿件信息」补齐" in summary
    assert "「生成目录」补齐" not in summary
    assert CK.info_filter([row], "issues") == [row]
    assert CK.info_filter([row], "missing") == []


def test_b408_counts_separate_articles_fields_and_page_notes():
    rows = [_toc_article(tocMissing=["zhTitle"]),
            _toc_article(folderName="02 示例", tocMissing=["enTitle"]),
            _toc_article(folderName="03 示例", tocMissing=["zhAuthors", "enAuthors"]),
            _toc_article(folderName="04 示例"),
            _toc_article(folderName="05 示例", actualPDFPages=19)]
    notes = ["05 示例：声明页数 20，实际 19 页"]
    counts = CK.info_counts(rows, notes)
    assert "5 篇" in counts and "4 篇需核对" in counts
    assert "源稿目录待补 3 篇 / 4 项" in counts
    assert "卷期年/页数 1 处需核对" in counts
    assert all(label in counts for label in CK.TOC_FIELDS.values())
    assert CK.info_filter(rows, "issues") == rows[:3] + rows[4:]
    summary = CK.info_summary({}, articles=rows, notes=notes)
    assert summary.startswith("源稿目录待补 3 篇 / 4 项")
    assert "发现 1 处需要核对" in summary
    assert "页数与 PDF 相符" not in summary


def test_b408_normal_article_does_not_warn_or_infer_from_display_text():
    row = _toc_article(displayTitle="标题研究", displayAuthor="Author", tocMissing=[])
    assert row["title"] == "标题研究" and row["author"] == "Author"
    assert CK.info_level({}, [row], []) == "done"
    assert CK.info_filter([row], "issues") == []
    assert CK.info_counts([row], []) == "1 篇"
    assert "待补" not in CK.info_summary({}, articles=[row], notes=[])


def test_b408_legacy_json_keeps_english_fallback_without_inventing_missing_fields():
    row = _article(chineseTitle="", englishTitle="Legacy title", firstAuthorChinese="",
                   firstAuthorEnglish="Legacy Author", actualPDFPages=18)
    assert row["title"] == "Legacy title" and row["author"] == "Legacy Author"
    assert row["title_zh"] == row["author_zh"] == ""
    assert row["toc_missing"] is None
    assert CK.info_level({}, [row], []) == "done"
    table = CK.build_info_table5(_FakeApp().t, [row], expanded=row["folder"])
    texts = [str(c.value) for c in _walk(table) if isinstance(c, ft.Text)]
    assert "英文标题 Legacy title" in texts and "中文标题 —" in texts
    assert "英文第一作者 Legacy Author" in texts
    assert not any("待补" in text for text in texts)


def test_b408_missing_contract_without_display_fields_uses_only_unflagged_legacy_values():
    row = _article(chineseTitle="标题", englishTitle="Available title",
                   firstAuthorChinese="空", firstAuthorEnglish="Available Author",
                   tocMissing=["zhTitle", "zhAuthors"])
    assert row["title"] == "Available title" and row["author"] == "Available Author"
    assert row["title_zh"] == row["author_zh"] == ""


def test_b408_table_marks_pending_and_detail_wraps_full_bilingual_text():
    title = ("A long example title " * 30).strip()
    row = _toc_article(chineseTitle="标题", displayTitle=title, englishTitle=title,
                       firstAuthorChinese="作者", displayAuthor="Example Author",
                       tocMissing=["zhTitle", "zhAuthors"])
    copied, toggled = [], []
    t = _FakeApp().t
    table = CK.build_info_table5(t, [row], expanded=row["folder"],
                                 on_toggle=toggled.append, on_copy=copied.append)
    controls = list(_walk(table))
    texts = [c for c in controls if isinstance(c, ft.Text)]
    assert any(c.value == "待补：中文题名、中文署名" and c.color == t.palette.warn for c in texts)
    title_cell = next(c for c in texts if c.value == title)
    assert title_cell.max_lines == 1 and title_cell.tooltip == title
    detail = next(c for c in texts if str(c.value).startswith("英文标题 "))
    assert detail.value == f"英文标题 {title.strip()}"
    assert detail.max_lines is None and detail.selectable is True
    assert any(c.value == "中文标题 —" for c in texts)
    assert not any("中文标题 A long" in str(c.value) or c.value == "中文第一作者 作者" for c in texts)
    assert table.controls[1].height is None and table.controls[-1].height is None
    table.controls[1].on_click(None)
    assert toggled == [row["folder"]]
    copy = next(c for c in controls if isinstance(c, ft.TextButton)
                and str(c.content) == "复制该行")
    copy.on_click(None)
    assert copied == [row]


def test_b408_issue_result_warns_and_keeps_summary_above_wrapping_filters():
    page, _root = _build_issue()
    row = _toc_article(tocMissing=["zhTitle"], chineseTitle="标题",
                       displayTitle="Example title")
    page._info_payload = {"articles": [{}], "inconsistencies": []}
    page._info_articles, page._info_notes = [row], []
    # 目录侧已经有修正，也不能覆盖当前源稿检查中的缺项。
    page._toc_payload = {"overrides": {"01 示例": {"zhTitle": "目录侧修正"}}}
    result = page._info_result()
    texts = [c for c in _walk(result) if isinstance(c, ft.Text)]
    summary = next(c for c in texts if str(c.value).startswith("源稿目录待补"))
    assert summary.color == page.t.palette.warn and summary.max_lines is None
    head = result.controls[2]
    assert isinstance(head, ft.Column) and head.controls[0] is summary
    assert head.controls[1].wrap is True


def test_b408_card_state_uses_engine_missing_fields():
    card = CK.InfoCheckCard(_FakeApp().t)
    payload = {"articles": [{"folderName": "01 示例", "volume": "1", "issue": "1",
                              "year": "2026", "pages": "2", "actualPDFPages": 2,
                              "chineseTitle": "标题", "englishTitle": "Example title",
                              "displayTitle": "Example title", "displayAuthor": "",
                              "tocMissing": ["zhTitle", "zhAuthors", "enAuthors"]}],
               "inconsistencies": []}
    card.show(payload)
    assert card.notes == [] and card.state == "warn"
    assert card.chip.content.value == "需要核对"
    assert card.summary.color == card.t.palette.warn
    assert "源稿目录待补 1 篇 / 3 项" in card.summary.value
    # 再次展示干净结果应清掉告警，目录修正也不参与源稿检查。
    payload["articles"][0].update(tocMissing=[], displayTitle="示例题名")
    card.show(payload)
    assert card.state == "done" and "待补" not in card.summary.value


@pytest.mark.parametrize("field", ["volume", "issue", "year"])
def test_b408_metadata_disagreement_is_in_review_filter(field):
    rows = [_toc_article(), _toc_article(**{field: "9"})]
    assert CK.info_filter(rows, "issues") == rows
    assert CK.info_level({}, rows) == "warn"


def test_b408_missing_pdf_has_separate_filter_without_toc_missing_count():
    row = _toc_article(actualPDFPages=None, hasPDF=False)
    assert CK.info_filter([row], "issues") == []
    assert CK.info_filter([row], "missing") == [row]
    assert "1 篇缺 PDF" in CK.info_counts([row], [])
    assert "待补" not in CK.info_counts([row], [])


def test_b409_source_contract_required_and_advisory_are_shown_and_filterable():
    row = _toc_article(folder="01 Example", folderName="Example",
                       sourceSha256="a" * 64, sourceMissing=["卷号", "年份"],
                       metadataWarnings=["收稿日期待核对"])
    assert row["source_folder"] == row["folder"] == "01 Example"
    assert row["source_sha256"] == "a" * 64
    assert row["source_missing"] == ("卷号", "年份")
    assert CK.info_filter([row], "issues") == [row]
    assert CK.info_filter([row], "missing") == []
    assert CK.info_level({}, [row], []) == "warn"
    summary = CK.info_summary({}, articles=[row], notes=[])
    assert "源稿必填待补 1 篇 / 2 项（卷号、年份）" in summary
    assert "元数据提醒 1 项" in summary and "不阻止" in summary
    assert "打开 TeX" in summary and "编辑稿件信息" not in summary and "生成目录" not in summary
    assert "卷号/期号/年份一致" not in summary
    counts = CK.info_counts([row], [])
    assert "1 篇需核对" in counts and "元数据提醒 1 项" in counts
    calls = []
    table = CK.build_info_table5(_FakeApp().t, [row], expanded=row["folder"],
                                 on_edit=lambda a: calls.append(("edit", a)),
                                 on_open_tex=lambda a: calls.append(("open", a)))
    controls = list(_walk(table))
    texts = [str(c.value) for c in controls if isinstance(c, ft.Text)]
    assert "待补：卷号、年份" in texts and "提醒：收稿日期待核对" in texts
    assert not any("生成目录" in text for text in texts)
    for label in ("编辑稿件信息", "打开 TeX"):
        next(c for c in controls if isinstance(c, ft.TextButton)
             and str(c.content) == label).on_click(None)
    assert calls == [("edit", row), ("open", row)]
    advisory = _toc_article(sourceMissing=[], metadataWarnings=["基金信息待核对"])
    assert CK.info_filter([advisory], "issues") == [advisory]
    assert "必填待补" not in CK.info_summary({}, articles=[advisory], notes=[])
    assert CK.info_level({}, [advisory], []) == "warn"


def test_b409_issue_view_passes_page_and_original_article_to_editor(monkeypatch):
    page, _root = _build_issue()
    row = _toc_article(folder="01 Example", sourceSha256="a" * 64)
    page._info_payload = {"articles": [{}]}
    page._info_articles, page._info_notes = [row], []
    page._info_expanded = row["folder"]
    calls = []
    monkeypatch.setattr(IF, "edit", lambda p, a: calls.append(("edit", p, a)))
    monkeypatch.setattr(IF, "open_tex", lambda p, a: calls.append(("open", p, a)))
    result = page._info_result()
    for label in ("编辑稿件信息", "打开 TeX"):
        next(c for c in _walk(result) if isinstance(c, ft.TextButton)
             and str(c.content) == label).on_click(None)
    assert calls == [("edit", page, row), ("open", page, row)]


@pytest.mark.parametrize("active_filter", ["all", "required"])
def test_b409_middle_article_actions_and_wrap_layout_in_sixteen_article_list(
        monkeypatch, active_filter):
    """多篇筛选/展开后仍操作原稿件，且 Wrap 不接收 Flex 的 expand 子项。"""
    page, _root = _build_issue()
    rows = [_toc_article(
        folder=f"{i:02d} Synthetic source", folderName=f"Synthetic folder {i:02d}",
        chineseTitle=f"合成题名 {i:02d}", displayTitle=f"合成题名 {i:02d}",
        sourceSha256=f"{i:064x}", sourceMissing=[],
    ) for i in range(1, 17)]
    target = rows[7]
    target.update(folder_name="08 " + "合成的长文件夹名称 Synthetic folder " * 20,
                  source_missing=("年份",))
    rows[11].update(source_missing=("卷号",))
    # 缺 PDF 和仅提醒的篇目不应混进「必填待补」。
    rows[3].update(actual=None, has_pdf=False)
    rows[13].update(metadata_warnings=("合成提醒",))
    page._info_payload = {"articles": [{} for _ in rows], "inconsistencies": []}
    page._info_articles, page._info_notes = rows, []
    calls, copied = [], []
    monkeypatch.setattr(IF, "edit", lambda p, a: calls.append(("edit", p, a)))
    monkeypatch.setattr(IF, "open_tex", lambda p, a: calls.append(("open", p, a)))
    monkeypatch.setattr(page.app, "copy_text", copied.append)

    if active_filter == "required":
        label = dict(CK.INFO_FILTERS)[active_filter]
        chip = next(c for c in _walk(page._info_result())
                    if isinstance(c, ft.Container) and callable(c.on_click)
                    and isinstance(c.content, ft.Text) and c.content.value == label)
        chip.on_click(None)
    assert page._info_filter == active_filter
    result = page._info_result()
    titles = {row["title"] for row in rows}
    shown_titles = [c.value for c in _walk(result)
                    if isinstance(c, ft.Text) and c.value in titles]
    expected = rows if active_filter == "all" else [target, rows[11]]
    assert shown_titles == [row["title"] for row in expected]

    # 按题名定位可点击行，不固定表格/详情容器的层级或下标。
    entry = next(c for c in _walk(result)
                 if isinstance(c, ft.Container) and callable(c.on_click)
                 and any(isinstance(text, ft.Text) and text.value == target["title"]
                         for text in _walk(c)))
    entry.on_click(None)
    assert page._info_expanded == target["folder"]
    controls = list(_walk(page._info_result()))
    folder = next(c for c in controls if isinstance(c, ft.Text)
                  and c.value == f"文件夹 {target['folder_name']}")
    assert folder.selectable is True and folder.max_lines is None
    for label in ("复制该行", "编辑稿件信息", "打开 TeX"):
        actions = [c for c in controls if isinstance(c, ft.TextButton)
                   and str(c.content) == label]
        assert len(actions) == 1, label
        assert actions[0].visible is not False and not actions[0].disabled
        assert callable(actions[0].on_click), label
        actions[0].on_click(None)
    assert copied and len(copied) == 1 and copied[0].split("\t")[0] == target["title"]
    assert [(kind, owner) for kind, owner, _ in calls] == [("edit", page), ("open", page)]
    assert all(article is target for _, _, article in calls)

    wraps = [c for c in controls if isinstance(c, ft.Row) and c.wrap]
    assert wraps, "检查结果应包含可换行的筛选或操作区"
    invalid = [type(child).__name__ for row in wraps for child in row.controls
               if getattr(child, "expand", None)]
    assert not invalid, f"wrap 行直接含 expand 子项，会触发 WrapParentData/FlexParentData：{invalid}"


@pytest.fixture
def source_editor(monkeypatch, tmp_path):
    """纯合成 UI/桥接夹具，不读取源稿、设置或引用库。"""
    import threading

    monkeypatch.setattr(IF.C, "_open_dialogs", [])
    app = _FakeApp()
    values = {"issue_dir": str(tmp_path / "issue"), "toc_report": "report.txt"}
    saved, shown, opened, tasks, calls = [], [], [], [], []
    app.page.show_dialog = shown.append
    app.page.run_task = lambda fn, *args: tasks.append((fn, args))
    app.open_path = opened.append
    owner = SimpleNamespace(app=app, page=app.page, t=app.t,
                            field=lambda key: values.get(key, ""),
                            _info_payload={"articles": []}, _info_report="report.txt",
                            _info_state="done", _safe_update=lambda *args: None,
                            _on_source_saved=lambda: saved.append(True))
    article = _toc_article(folder="01 Example", folderName="Example", sourceSha256="a" * 64)
    data = {"path": str(tmp_path / "issue" / "01 Example" / "example.tex"),
            "sha256": "a" * 64, "canRestore": True, "notice": "请核对署名顺序",
            "fields": [{"key": "title", "label": "中文题名", "value": "旧题名",
                        "editable": True, "missing": False},
                       {"key": "year", "label": "年份", "value": "",
                        "editable": True, "missing": True},
                       {"key": "author", "label": "署名", "value": r"\复杂宏{示例}",
                        "editable": False, "missing": False}]}
    main_thread = threading.get_ident()

    def bridge(folder, request, *, notes=""):
        assert threading.get_ident() != main_thread, "同步桥接必须离开 UI 线程"
        calls.append((folder, dict(request), notes))
        action = request["action"]
        if action == "inspect":
            return {"ok": True, "json": data, "error": ""}
        if action in ("preview", "restorePreview"):
            return {"ok": True, "json": {"diff": [
                {"label": "中文题名", "before": "旧题名", "after": "新题名"}],
                "confirmation": "preview-fingerprint"}, "error": ""}
        return {"ok": True, "json": {"backup": str(tmp_path / "backup.tex"),
                                      "sha256": "b" * 64}, "error": ""}

    monkeypatch.setattr(EB, "issue_fields", bridge, raising=False)
    editor = IF.SourceEditor(owner, article)
    owner._issue_fields_editor = editor
    return SimpleNamespace(editor=editor, owner=owner, app=app, values=values, data=data,
                           saved=saved, shown=shown, opened=opened, tasks=tasks, calls=calls)


@pytest.mark.parametrize("restoring", [False, True])
def test_b409_edit_and_restore_require_diff_confirmation_and_save_once(source_editor, restoring):
    s = source_editor

    async def scenario():
        await s.editor.load()
        assert len(s.shown) == 1 and s.editor.dialog.modal, s.app.toasts
        assert set(s.editor.fields) == {"title", "year", "author"}
        assert s.editor.fields["author"].read_only
        assert s.editor.fields["year"].helper == "待补"
        assert "请核对署名顺序" in _labels(s.editor.dialog)
        await s.editor.save()
        assert len(s.calls) == 1 and not s.saved
        s.editor.fields["title"].value = "新题名 & plain text"
        await s.editor.preview(restoring)
        assert len(s.calls) == 2 and not s.saved
        assert "修改前：旧题名" in _labels(s.editor.dialog)
        assert "修改后：新题名" in _labels(s.editor.dialog)
        assert ("确认恢复" if restoring else "保存到稿件") in _labels(s.editor.dialog)
        assert len(s.shown) == 1, "对比沿用同一弹窗"
        await asyncio.gather(s.editor.save(), s.editor.save())
        await s.editor.save()

    asyncio.run(scenario())
    assert [r[1]["action"] for r in s.calls] == [
        "inspect", "restorePreview" if restoring else "preview", "restore" if restoring else "apply"]
    assert all(folder == s.values["issue_dir"] for folder, _, _ in s.calls)
    assert all(r["folder"] == "01 Example" for _, r, _ in s.calls)
    assert all(r["sha256"] == "a" * 64 for _, r, _ in s.calls[1:])
    assert s.calls[-1][1]["confirmation"] == "preview-fingerprint"
    if restoring:
        assert "changes" not in s.calls[-1][1]
    else:
        assert s.calls[-1][1]["changes"] == {"title": "新题名 & plain text"}
    assert s.saved == [True] and s.editor.closed
    assert any("重新编译" in text for text in s.app.toasts)


@pytest.mark.parametrize("change", ["issue", "report", "payload", "selected_report", "running"])
def test_b409_stale_context_rejects_confirmed_save(source_editor, change):
    s = source_editor

    async def scenario():
        await s.editor.load()
        s.editor.fields["title"].value = "新题名"
        await s.editor.preview()
        if change == "issue":
            s.values["issue_dir"] = "another-issue"
        elif change == "report":
            s.owner._info_report = "another-report.txt"
        elif change == "payload":
            s.owner._info_payload = {"articles": []}
        elif change == "selected_report":
            s.values["toc_report"] = "another-report.txt"
        else:
            s.owner._info_state = "running"
        await s.editor.save()

    asyncio.run(scenario())
    assert [r[1]["action"] for r in s.calls] == ["inspect", "preview"]
    assert not s.saved and s.editor.closed


@pytest.mark.parametrize("stage", ["inspect", "preview", "apply"])
def test_b409_async_late_results_do_not_update_another_report(source_editor, monkeypatch, stage):
    s = source_editor

    async def scenario():
        original = IF.asyncio.to_thread
        started, release = asyncio.Event(), asyncio.Event()

        async def delayed(fn, *args, **kwargs):
            if args[1]["action"] == stage:
                started.set()
                await release.wait()
            return await original(fn, *args, **kwargs)

        monkeypatch.setattr(IF.asyncio, "to_thread", delayed)
        if stage != "inspect":
            await s.editor.load()
            s.editor.fields["title"].value = "新题名"
        if stage == "apply":
            await s.editor.preview()
        operation = {"inspect": s.editor.load, "preview": s.editor.preview,
                     "apply": s.editor.save}[stage]
        task = asyncio.create_task(operation())
        await started.wait()
        assert s.editor.busy
        if s.editor.dialog is not None:
            assert all(a.disabled for a in s.editor.dialog.actions)
        s.owner._info_payload = {"articles": [{"folder": "02 Other"}]}
        release.set()
        await task

    asyncio.run(scenario())
    assert s.editor.closed and not s.saved
    assert not s.opened
    assert (not s.shown) if stage == "inspect" else len(s.shown) == 1


def test_b409_changed_source_hash_is_not_silently_accepted(source_editor):
    s = source_editor
    s.data["sha256"] = "changed"
    asyncio.run(s.editor.load())
    assert not s.shown and not s.saved and s.editor.closed
    assert any("源稿已变化" in text for text in s.app.toasts)


def test_b409_open_tex_uses_engine_path_and_keeps_inspect_read_only(source_editor):
    s = source_editor
    asyncio.run(s.editor.load(opening=True))
    assert s.opened == [s.data["path"]]
    assert [r[1] for r in s.calls] == [{"action": "inspect", "folder": "01 Example"}]
    assert not s.shown and not s.saved


def test_b409_preview_cancel_return_and_engine_rejection_never_write(source_editor, monkeypatch):
    s = source_editor

    async def scenario():
        await s.editor.load()
        await s.editor.preview()
        assert len(s.calls) == 1, "无修改不调用预览，更不能写稿"
        s.editor.fields["title"].value = "新题名"
        await s.editor.preview()
        back = next(a for a in s.editor.dialog.actions if str(a.content) == "返回编辑")
        back.on_click(None)
        await s.editor.save()
        assert len(s.calls) == 2 and s.editor.fields["title"].value == "新题名"
        monkeypatch.setattr(EB, "issue_fields", lambda *a, **kw: {
            "ok": False, "json": {}, "error": "源稿已被其他操作修改"})
        await s.editor.preview()
        assert "源稿已被其他操作修改" in s.editor.message.value
        assert s.editor.pending is None and not s.editor.busy
        s.editor.close()
        await s.editor.save()

    asyncio.run(scenario())
    assert not s.saved


def test_b409_apply_rejection_consumes_confirmation_without_success_notice(source_editor, monkeypatch):
    s = source_editor

    async def scenario():
        await s.editor.load()
        s.editor.fields["title"].value = "新题名"
        await s.editor.preview()
        monkeypatch.setattr(EB, "issue_fields", lambda *a, **kw: {
            "ok": False, "json": {}, "error": "指纹已失效"})
        await s.editor.save()
        assert "指纹已失效" in s.editor.message.value
        assert s.editor.pending is None and not s.editor.closed
        await s.editor.save()
        s.editor.close()

    asyncio.run(scenario())
    assert not s.saved and not any("稿件已保存" in text for text in s.app.toasts)


def test_b409_launch_lock_preserves_original_folder_and_dismissal_allows_reopen(source_editor):
    s = source_editor
    s.owner._issue_fields_editor = None
    row = _toc_article(folder="01  Example", folderName="Example", sourceSha256="a" * 64)
    IF.edit(s.owner, row)
    editor = s.owner._issue_fields_editor
    assert editor.folder == "01  Example", "不规范化写回路径里的空格"
    IF.edit(s.owner, row)
    IF.open_tex(s.owner, row)
    assert len(s.tasks) == 1, "加载期间也锁定同一期的编辑入口"
    asyncio.run(s.tasks[0][0](*s.tasks[0][1]))
    assert editor.dialog in IF.C._open_dialogs
    editor._dismissed()
    assert editor.dialog not in IF.C._open_dialogs
    IF.open_tex(s.owner, row)
    assert len(s.tasks) == 2
    assert s.owner._issue_fields_editor is not editor


@pytest.mark.parametrize("key", ["source_folder", "source_sha256"])
def test_b409_missing_edit_identity_requires_new_check_without_engine_call(source_editor, key):
    s = source_editor
    article = dict(s.editor.article, **{key: ""})
    editor = IF.SourceEditor(s.owner, article)
    s.owner._issue_fields_editor = editor
    asyncio.run(editor.load())
    assert not s.calls and not s.saved and editor.closed
    assert any("重新运行检查" in text for text in s.app.toasts)


# ── D3/D7：编译预扫描与事件解析整体下线，刷新页码交给 PagingPanel ─────
def _issue_tree(tmp_path: Path) -> Path:
    root = tmp_path / "2026年第5期(90)"
    (root / "000 目录").mkdir(parents=True)
    (root / "000 目录" / "目录.tex").write_text("x", encoding="utf-8")
    for name, tex in (("01 王路", "王路.tex"), ("02 张三", "张三.tex"),
                      ("03 李四", "李四.tex")):
        folder = root / name
        folder.mkdir()
        (folder / tex).write_text("x", encoding="utf-8")
    (root / "04 赵六").mkdir()
    (root / "04 赵六" / "说明.txt").write_text("x", encoding="utf-8")
    return root


def test_compile_scan_and_event_parsing_are_gone_after_d3():
    """D3：GUI 不再预扫描 tex、不再解析编译事件，改由引擎自报。"""
    assert not hasattr(ASM, "compile_plan")
    assert not hasattr(ASM, "compile_event")
    assert not hasattr(ASM, "CompileTarget")
    assert not hasattr(ASM, "_find_tex")
    assert not hasattr(ASM, "_tex_key")
    assert not hasattr(P.IssuePage, "_compile_result")
    assert not hasattr(P.IssuePage, "_compile_plan")
    assert not hasattr(P.IssuePage, "_compile_rows")


def test_parse_count_accepts_ge_and_xiang():
    assert ASM.parse_count(["Will move: 18 个文件"]) == 18
    assert ASM.parse_count(["预演：26 项"]) == 26
    assert ASM.parse_count(["没有数字"]) == 0


def test_refresh_view_mounts_paging_panel_instead_of_compile_only(tmp_path):
    """D3/D7：refresh 页签初始只显示「预览刷新计划」，页头旧按钮隐藏。"""
    page, _root = _build_issue()
    page.set_field("issue_dir", str(_issue_tree(tmp_path)))
    page.activate("refresh", source="test")
    section = page._section_refs["refresh"]
    texts = [str(c.value) for c in _walk(section) if isinstance(c, ft.Text)]
    buttons = [str(getattr(c, "content", "")) for c in _walk(section)
               if isinstance(c, (ft.Button, ft.FilledButton, ft.OutlinedButton,
                                 ft.TextButton))]
    assert "预览刷新计划" in buttons
    assert "编译并刷新页码" not in buttons
    assert page._issue_paging_panel.preview_button in list(_walk(section))
    assert page._issue_paging_panel.preview_button.visible is not False
    assert page._issue_paging_panel.preview_button.disabled is False
    assert "刷新页码" in buttons
    labels = [str(c.label) for c in _walk(section) if isinstance(c, ft.Checkbox)]
    # D3 下线了「自动勾选」：candidate 的 PagingPanel 只保留「重生成目录」。
    # 这里只锁仍存在的目录勾选项，不再锁已下线的「编译后自动刷新页码」文案。
    assert "重生成目录" in labels
    assert "compile_only" not in page.fields
    assert page.field("compile_only") == ""
    assert page._primary_btns["refresh"].disabled is True
    assert "预览刷新计划" in str(page._primary_btns["refresh"].tooltip)
    assert "确认编译" in str(page._primary_btns["refresh"].tooltip)
    # 隐藏页头禁用的「刷新页码」按钮：对象与字典键保留，但不渲染（visible=False）。
    assert page._primary_btns["refresh"].visible is False
    assert any("排序结果" in value for value in texts)


# ── cleantemp：默认只预演 / 预览有效性 / 确认框 ─────────────────────
def test_cleantemp_default_dry_run_true_and_migration():
    app = _FakeApp()
    page = P.IssuePage(app)
    page.build()
    assert ASM.cleantemp_dry_run(page) is True
    assert app.store.get("options.cleantemp_dry_run_migrated") is True
    app.store.set("options.cleantemp_dry_run", False)
    assert ASM.cleantemp_dry_run(page) is False


def test_cleantemp_preview_validity_by_issue_and_mode():
    page, _root = _build_issue()
    page.set_field("issue_dir", "/tmp/期")
    page._ct_preview = {"ok": True, "issue": "/tmp/期", "mode": "aux", "count": 18}
    assert ASM.cleantemp_preview_ok(page, "aux") is True
    assert ASM.cleantemp_preview_ok(page, "delivery") is False
    assert ASM.cleantemp_preview_ok(page) is True
    page._ct_preview["issue"] = "/tmp/别的期"
    assert ASM.cleantemp_preview_ok(page) is False


def test_cleantemp_single_entry_has_no_confirm_dialog():
    app = _FakeApp()
    page = P.IssuePage(app)
    page.build()
    page.set_field("issue_dir", "/tmp/期")
    app.store.set("options.cleantemp_dry_run", False)
    page._ct_preview = {"ok": True, "issue": "/tmp/期", "mode": "aux",
                        "count": 18, "ts": "2026-11-04 11:04:00"}
    shown: list = []
    app.page.show_dialog = lambda d: shown.append(d)
    assert page._primary_label("cleantemp") == "扫描本期"
    page._primary_action("cleantemp")
    assert shown == [], "T3 单入口点击即自动校验+清理，不再弹危险确认框"
    assert page._cleanup.phase == "scanning"


def test_merge_overwrite_dialog_two_exits(tmp_path):
    app = _FakeApp()
    page = P.IssuePage(app)
    page.build()
    existing = tmp_path / "合并_终稿.pdf"
    existing.write_bytes(b"%PDF-1.4")
    page.set_field("issue_dir", str(tmp_path))
    page.activate("merge", source="test")
    page.set_field("merge_out", str(existing))
    shown: list = []
    app.page.show_dialog = lambda d: shown.append(d)
    page._run_step = lambda key: (_ for _ in ()).throw(AssertionError("未确认就跑"))
    page._primary_action("merge")
    assert shown, "存在同名文件时应弹覆盖确认"
    labels = _labels(shown[0])
    assert any("取消" == x for x in labels), labels
    assert any("覆盖并合并" in x for x in labels), labels
    assert not any("另存为" in x for x in labels), "D1-115-29：本轮不提供另存为出口"


def test_merge_call_detect_flag():
    call = EB.merge_call(folder="/tmp/期", detect=True)
    assert "--detect" in call.argv and "--folder" in call.argv
    call = EB.merge_call(folder="/tmp/期")
    assert "--detect" not in call.argv


# ── dirpush：输入校验 ─────────────────────────────────────────────
def test_dirpush_out_root_validation(tmp_path):
    issue = tmp_path / "2026年第5期(90)"
    issue.mkdir()
    toc = issue / "000 Table of Contents"
    toc.mkdir()
    assert DP.validate_out_root("", str(issue))[0] == "ok"
    level, msg = DP.validate_out_root("相对/路径", str(issue))
    assert level == "error" and "绝对路径" in msg
    level, msg = DP.validate_out_root(str(issue / "输出"), str(issue))
    assert level == "error" and "期目录内" in msg
    # B 方案：当期 000 是唯一允许的期内输出根；其子目录仍拒绝。
    assert DP.validate_out_root(str(toc), str(issue))[0] == "ok"
    level, msg = DP.validate_out_root(str(toc / "输出"), str(issue))
    assert level == "error" and "期目录内" in msg
    level, msg = DP.validate_out_root(str(tmp_path / "推送"), str(issue))
    assert level == "ok", msg


def test_dirpush_normalize_issues_and_year():
    assert DP.normalize_issues("1, 2，3、4 5")[0] == [1, 2, 3, 4, 5]
    numbers, bad = DP.normalize_issues("1,x,0")
    assert numbers == [1] and bad == ["x", "0"]
    assert DP.year_error("2026") == ""
    assert "4 位" in DP.year_error("26")


def test_dirpush_annual_disables_english_switch():
    app = _FakeApp()
    page = P.IssuePage(app)
    page.build()
    page.set_field("issue_dir", "/tmp/期")
    app.store.set("form.dirpush_mode", DP.MODE_ANNUAL)
    page.activate("dirpush", source="test")
    params = ASM.build_params(page, "dirpush")
    texts = [str(c.value) for c in _walk(params) if isinstance(c, ft.Text)]
    assert any("仅对当期有效" in x for x in texts)


# ── toc：仅生成 tex 默认 false + 收起的旧双主按钮 ─────────────────
def test_toc_text_only_default_false_without_store_write():
    app = _FakeApp()
    page = P.IssuePage(app)
    page.build()
    assert ASM._toc_text_only(page) is False
    # 批 117：读取开关不再写 store / 迁移标记（不许静默改用户值）。
    assert app.store.get("options.toc_text_only") is None
    assert app.store.get("options.toc_text_only_migrated") is None
    app.store.set("options.toc_text_only", True)
    assert ASM._toc_text_only(page) is True
    assert app.store.get("options.toc_text_only") is True


def test_toc_params_no_primary_button_and_text_actions():
    app = _FakeApp()
    page = P.IssuePage(app)
    page.build()
    page.set_field("issue_dir", "/tmp/期")
    params = ASM.build_params(page, "toc")
    labels = [str(getattr(c, "content", "")) + str(getattr(c, "text", ""))
              for c in _walk(params) if isinstance(c, (ft.OutlinedButton, ft.TextButton))]
    assert any("读取栏目表" in x for x in labels), labels
    assert any("保存栏目表" in x for x in labels), labels
    assert not [c for c in _walk(params) if isinstance(c, ft.FilledButton)]
    source = inspect.getsource(TOC.TocPanel.params)
    assert "primary_button(" not in source
    assert "生成并编译" not in source


def test_toc_result_has_article_counts():
    page, _root = _build_issue()
    page.activate("toc", source="test")
    page._toc_payload = {"articles": {"total": 26, "inToc": 24},
                         "column": {"enabled": 4, "title": 3},
                         "placed": {"zhPdf": "/tmp/000/目录.pdf"}, "compiled": True}
    texts = [str(c.value) for c in _walk(page._toc_result()) if isinstance(c, ft.Text)]
    assert any("24" in x for x in texts)
    assert any("4" in x for x in texts)


def test_toc_call_always_passes_result_json():
    call = EB.toc_call(report="/tmp/期/信息检查.txt", text_only=True,
                       result_json="/tmp/期/目录结果.json")
    assert "--result-json" in call.argv
    call = EB.toc_call(report="/tmp/期/信息检查.txt", text_only=False,
                       result_json="/tmp/期/目录结果.json")
    assert call.argv.count("--result-json") == 1


def test_b409_issue_fields_bridge_keeps_edits_off_argv(monkeypatch):
    import json
    calls = []
    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return SimpleNamespace(returncode=0, stdout='{"diff": []}', stderr='')
    monkeypatch.setattr(EB, 'base_cmd', lambda entry: ['python', entry])
    monkeypatch.setattr(EB.subprocess, 'run', run)
    monkeypatch.setattr(EB, 'env_for_run', lambda **kw: {})
    request = {'action': 'preview', 'folder': '01 Sample', 'changes': {'mytitle': '合成题名'}}
    assert EB.issue_fields('/issue', request)['ok']
    (argv, opts), = calls
    assert argv == ['python', 'infocheck.py', '--folder', '/issue', '--source-request']
    assert json.loads(opts['input']) == request and opts['env'] == {}
    assert opts['capture_output'] and opts['timeout'] > 0


def test_b409_volume_is_not_an_issue_number():
    assert CK.info_issue_year({'volume': '23', 'issue': '2', 'year': '2030'}) == '23 卷 2 期 · 2030'


@pytest.mark.parametrize("zh,en", [("目录中文题名", "TOC title"), ("", ""), (None, None)])
def test_b409_detail_uses_engine_toc_titles_including_empty_values(zh, en):
    row = _toc_article(tocTitleZh=zh, tocTitleEn=en,
                       chineseTitle=r"原始\emph{中文}", englishTitle=r"Raw \\ title")
    assert row["title_zh"] == (zh or "")
    assert row["title_en"] == (en or "")
    table = CK.build_info_table5(_FakeApp().t, [row], expanded=row["folder"])
    texts = [str(c.value) for c in _walk(table) if isinstance(c, ft.Text)]
    assert f"中文标题 {zh or '—'}" in texts
    assert f"英文标题 {en or '—'}" in texts
    assert not any("原始" in text or r"Raw \\" in text for text in texts)


def test_b409_toc_title_fallback_is_per_missing_key_only():
    row = _toc_article(tocTitleZh="", englishTitle="Legacy English")
    assert row["title_zh"] == "" and row["title_en"] == "Legacy English"
    row = _toc_article(tocTitleEn="", chineseTitle="旧中文")
    assert row["title_zh"] == "旧中文" and row["title_en"] == ""


def _grouped_source_fields():
    return [
        dict(key="title", label="中文题名", group="题名", kind="title",
             value=r"原始\emph{题名}\\续行 $p \to q$", editable=True, missing=False),
        dict(key="author1", label="第一作者中文姓名", group="第一作者", kind="name",
             value="合成甲", editable=True, missing=False),
        dict(key="unit1", label="第一作者中文单位", group="第一作者", kind="affiliation",
             value="合成单位甲\n合成单位乙", editable=True, missing=False),
        dict(key="author2", label="第二作者英文姓名", group="第二作者", kind="name",
             value="Synthetic B", editable=True, missing=False),
        dict(key="email3", label="第三作者邮箱", group="第三作者", kind="email",
             value="", editable=True, missing=True),
        dict(key="locked", label="第三作者中文姓名", group="第三作者", kind="name",
             value=r"\custom{合成丙}", editable=False, missing=True,
             reason="含自定义命令，请打开 TeX 修改"),
        dict(key="date", label="收稿日期", group="其他稿件信息", kind="text",
             value="", editable=True, missing=True),
    ]


def test_b409_editor_groups_pending_focus_and_raw_kind_hints(source_editor):
    s = source_editor
    s.data["fields"] = _grouped_source_fields()
    asyncio.run(s.editor.load())
    editor = s.editor
    assert list(editor.sections) == ["第一作者", "第二作者", "第三作者", "其他稿件信息"]
    assert editor.sections["第一作者"].expanded
    assert not editor.sections["第二作者"].expanded
    assert editor.sections["第三作者"].expanded and editor.sections["其他稿件信息"].expanded
    assert [key for key, field in editor.fields.items() if field.autofocus] == ["email3"]
    assert editor.fields["locked"].read_only
    assert "自定义命令" in editor.fields["locked"].helper
    assert editor.fields["title"].value == s.data["fields"][0]["value"]
    for hint in (r"\\", r"\emph", "行内公式"):
        assert hint in editor.fields["title"].helper
    assert editor.fields["unit1"].multiline
    assert editor.fields["unit1"].helper == "每行一个单位"
    assert "纯文本" in editor.fields["email3"].helper
    assert all(field.width is None for field in editor.fields.values())
    assert editor.dialog.scrollable
    assert editor.dialog.content.height is None
    editor.sections["第二作者"].toggle()
    assert editor.sections["第二作者"].body.visible
    editor._form()
    assert editor.sections["第二作者"].expanded


def test_b409_editor_sends_only_changed_values_preserving_tex_and_multiline(source_editor):
    s = source_editor
    s.data["fields"] = _grouped_source_fields()
    s.data["fields"][1]["value"] = " 合成甲 "

    async def scenario():
        await s.editor.load()
        await s.editor.preview()
        assert len(s.calls) == 1, "未编辑的空白、TeX、换行均不应触发变更"
        s.editor.fields["unit1"].value = "合成单位甲\n合成单位丙\n合成单位丁"
        s.editor.fields["locked"].value = "只读字段不可提交"
        await s.editor.preview()
        assert s.calls[-1][1]["changes"] == {
            "unit1": "合成单位甲\n合成单位丙\n合成单位丁"}
        s.editor._back_click()
        assert s.editor.fields["unit1"].value.endswith("合成单位丁")
        s.editor.fields["title"].value = r"新\emph{题名}\\续行 $x$"
        await s.editor.preview()
        assert s.calls[-1][1]["changes"] == {
            "unit1": "合成单位甲\n合成单位丙\n合成单位丁",
            "title": r"新\emph{题名}\\续行 $x$"}
        assert not s.saved

    asyncio.run(scenario())


def test_b409_editor_skips_readonly_missing_for_focus(source_editor):
    s = source_editor
    s.data["fields"] = _grouped_source_fields()
    for item in s.data["fields"]:
        item["missing"] = item["key"] in ("locked", "date")
    asyncio.run(s.editor.load())
    assert s.editor.fields["date"].autofocus
    assert not s.editor.fields["locked"].autofocus
    assert s.editor.sections["第三作者"].expanded
    assert s.editor.sections["其他稿件信息"].expanded
