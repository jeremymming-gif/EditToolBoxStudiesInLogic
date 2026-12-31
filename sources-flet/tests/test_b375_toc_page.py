"""批 375：整期装配「生成目录」整页规则（2026-11-06 用户决定 a-e / Lead m00363）。

锁这些页级契约（离线，不建窗口、不跑引擎）：

1. 共享门：启用专栏/专辑四项必填——header 主按钮、重新生成、仅 TeX、整期串行
   都用同一判断；禁用时**不派发**、不弹「重新生成目录？」、不调用引擎、不写产物。
2. 无栏目：四项字段不阻断生成；旧勾选清单隐藏（旧选择不生效）。
3. OBS-2：toc 步结束（含整期串行、当前看的是别的步骤）后步骤结果区立即刷新：
   成功显示本轮产物/按钮，失败/cancel 只显示本轮结论，旧结果只能标「上次结果（非本轮）」；
   换报告不跨用上一份结果。
4. OBS-UI-2：跑完单步「生成目录」自动收起日志 dock（日志内容保留），
   TOC 参数区控件不被移除；整期串行中间步保持展开。
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace

import flet as ft
import pytest

import main as M  # noqa: F401  （保证 app/ 在 sys.path，与其它壳测试一致）
from services import engine_bridge as EB
from services import toc_settings as TS
from ui import assembly as ASM
from ui import checks as CK
from ui import toc as TOC

from test_b112_post_b import _build_issue, _walk
from test_b121_toc_settings import _texts, _write_settings

ISSUE_NAME = "2030年第2期(98) 合成一期"
COLUMN = {
    "columnKind": "专栏",
    "columnName": "逻辑与认知",
    "columnNameEN": "Logic and Cognition",
    "columnHost": "编辑部",
}
COLUMN_FIELDS = (("columnName", "栏目名称"), ("columnNameEN", "栏目英文名"),
                 ("columnHost", "主持人"))


# ── 页面桩：真实 IssuePage + 真实结果 JSON（离线）───────────────────────────
def _issue_dir(tmp_path: Path, name: str = ISSUE_NAME) -> tuple[Path, Path]:
    issue = tmp_path / name
    issue.mkdir()
    report = issue / f"信息检查{name}.txt"
    report.write_text("report", encoding="utf-8")
    # 与报告同 stem 的 JSON：让篇目同步载入，避免测试里起异步任务。
    (report.with_suffix(".json")).write_text(
        json.dumps({"articles": [
            {"folderName": "Jingru_Kou", "folder": "01 Jingru_Kou",
             "chineseTitle": "可知性悖论", "englishTitle": "Knowability"},
            {"folderName": "Yanjun_Li", "folder": "02 Yanjun_Li",
             "chineseTitle": "专栏二篇", "englishTitle": "Column Two"},
        ]}, ensure_ascii=False),
        encoding="utf-8")
    return issue, report


def _build_page(tmp_path: Path, *, settings: dict | None = None):
    issue, report = _issue_dir(tmp_path)
    if settings is not None:
        _write_settings(issue / TS.FILE_NAME, **settings)
    page, _root = _build_issue()
    page.set_field("issue_dir", str(issue))
    # 报告 picker 重建时取 store 的 recent 值（base_page.add_picker）。测试用的
    # _Store.get 只走 data 字典，所以这里直接塞 recent.*，让 activate 后的
    # picker、面板与页级 gate 看到同一份报告。
    page.app.store.data.setdefault("recent", {}).update(
        {"issue_dir": str(issue), "toc_report": str(report)})
    page.activate("toc")
    return page, issue, report


def _result_payload(issue: Path, *, compiled: bool = True, text_only: bool = False,
                    in_toc: int = 3) -> dict:
    tmp = Path(issue) / TOC.TMP_DIR
    tmp.mkdir(exist_ok=True)
    pdf = tmp / "Chinese Content.pdf"
    zh_tex = tmp / "Chinese Content.tex"
    en_tex = tmp / "English Content.tex"
    for path in (pdf, zh_tex, en_tex):
        path.write_bytes(b"x")
    payload = {
        "articles": {"total": 6, "inToc": in_toc},
        "templateSource": "内置", "templateNote": "",
        "tocDir": str(tmp),
        "placed": {"zhTex": str(zh_tex), "zhPdf": str(pdf),
                   "enTex": str(en_tex), "enPdf": ""},
        "outputs": {},
        "compiled": compiled,
        "pages": {"zh": 10, "en": 8},
        "column": {"enabled": 1, "title": "逻辑与认知"},
        "manualEdits": 0,
        "warnings": [],
    }
    if text_only:
        payload.update({"placed": {}, "outputs": {"zhTex": str(zh_tex)},
                        "compiled": False})
    return payload


def _write_result(report: Path, payload: dict) -> Path:
    path = Path(TOC.ensure_result_dir(str(report)))
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _button_labels(control) -> list[str]:
    labels: list[str] = []
    for node in _walk(control):
        if isinstance(node, (ft.TextButton, ft.FilledButton, ft.OutlinedButton)):
            content = getattr(node, "content", None)
            if isinstance(content, str):
                labels.append(content)
    return labels


def _all_texts(control) -> list[str]:
    """递归收集文本（含按钮/标签的字符串 content，_texts 不覆盖的那种）。"""
    out: list[str] = []
    stack = [control]
    while stack:
        node = stack.pop()
        if node is None:
            continue
        if isinstance(node, str):
            out.append(node)
            continue
        for attr in ("text", "value"):
            value = getattr(node, attr, None)
            if isinstance(value, str):
                out.append(value)
        content = getattr(node, "content", None)
        if content is not None:
            stack.append(content)
        stack.extend(getattr(node, "controls", None) or [])
    return out


def _labels(control) -> set[str]:
    """控件树里的表单标签（form_field / select_box 的 _form_label 或 label）。"""
    out: set[str] = set()
    for node in _walk(control):
        label = getattr(node, "_form_label", None) or getattr(node, "label", None)
        if isinstance(label, str) and label:
            out.add(label)
    return out


def _marked(app, event: str) -> list[dict]:
    return [fields for name, fields in app.marked if name == event]


def _toc_primary(page):
    button = page._primary_btns.get("toc")
    return button if button is not None else page._detail_primary


# ── 1. 共享门：四项必填、纯空格无效、补齐后恢复 ────────────────────────────
def test_shared_gate_blocks_each_missing_column_field_then_recovers(tmp_path):
    page, _issue, _report = _build_page(tmp_path, settings=COLUMN)
    panel = ASM.toc_panel(page)
    assert page._primary_disabled("toc") is False, "四项齐全应可生成"
    assert ASM.toc_column_gate(page) == (False, "")

    for field, label in COLUMN_FIELDS:
        panel.values[field] = "   "  # 纯空格按空处理（用户决定 b/c）
        page.on_toc_state_changed()
        assert page._primary_disabled("toc") is True
        assert label in page._primary_reason("toc")
        assert _toc_primary(page).disabled is True
        blocked, hint = ASM.toc_column_gate(page)
        assert blocked is True and hint == panel.column_issue()[1], "单一判断源"
        panel.values[field] = COLUMN[field]
        page.on_toc_state_changed()
        assert page._primary_disabled("toc") is False

    panel.values["columnKind"] = "栏目甲"  # 非法类型也阻断
    assert page._primary_disabled("toc") is True
    assert "无法识别" in page._primary_reason("toc")
    panel.values["columnKind"] = ""  # 无栏目：字段不阻断（用户决定 a）
    assert page._primary_disabled("toc") is False


def test_shared_gate_blocks_settings_read_error(tmp_path):
    issue, report = _issue_dir(tmp_path)
    (issue / TS.FILE_NAME).write_text("{ not json", encoding="utf-8")
    page, _root = _build_issue()
    page.set_field("issue_dir", str(issue))
    page.set_field("toc_report", str(report))
    page.activate("toc")

    assert page._primary_disabled("toc") is True
    assert "读取失败" in page._primary_reason("toc")
    with pytest.raises(ValueError, match="读取失败"):
        ASM.build_step_call(page, "toc")


# ── 2. 禁用必须真正阻止派发（不是视觉）────────────────────────────────────
def test_blocked_primary_action_does_not_dispatch(tmp_path, monkeypatch):
    page, _issue, _report = _build_page(tmp_path, settings={**COLUMN, "columnHost": " "})
    from ui import pages as P
    dispatched: list = []
    confirms: list = []
    monkeypatch.setattr(ASM, "run_step", lambda *a, **k: dispatched.append(a))
    monkeypatch.setattr(P.C, "confirm", lambda *a, **k: confirms.append(a))

    page._primary_action("toc")

    assert dispatched == [], "禁用时不得派发运行"
    assert confirms == [], "禁用时不得弹「重新生成目录？」确认框"
    assert page.app.toasts and "主持人" in page.app.toasts[-1]
    assert _marked(page.app, "toc_column_invalid"), "要留明确标记"


def test_run_step_and_sequence_block_without_engine_call(tmp_path, monkeypatch):
    page, issue, _report = _build_page(tmp_path, settings={**COLUMN, "columnNameEN": "  "})
    engine_calls: list = []
    tasks: list = []
    monkeypatch.setattr(EB, "toc_call", lambda **kwargs: engine_calls.append(kwargs))
    monkeypatch.setattr(page.page, "run_task", lambda *a, **k: tasks.append(a))

    ASM.run_step(page, "toc")
    assert engine_calls == [] and tasks == [], "单步入口必须被共享门挡住"
    assert any("栏目英文名" in message for message in page.app.toasts)
    assert _marked(page.app, "validation_error")

    # D3：整期一键 run_all 已下线；串行执行器每步懒构建调用，toc 仍在构建阶段
    # 被同一共享门挡住（`_run_sequence` 会把它落成 error + run_start_error）。
    assert not hasattr(ASM, "run_all")
    with pytest.raises(ValueError) as caught:
        ASM.build_step_call(page, "toc")
    assert "栏目英文名" in str(caught.value)
    assert tasks == [], "构建阶段就阻断，不派发任务"
    assert not (issue / TOC.TMP_DIR).exists(), "阻断时不得创建结果目录/写产物"


def test_text_only_path_uses_same_shared_gate(tmp_path, monkeypatch):
    """决定(e)：仅 TeX 入口与主按钮/重新生成共用同一判断，禁用时同样不派发。"""
    page, _issue, _report = _build_page(tmp_path, settings={**COLUMN, "columnName": " "})
    page.app.store.data["options"] = {"toc_text_only": True}
    engine_calls: list = []
    tasks: list = []
    monkeypatch.setattr(EB, "toc_call", lambda **kwargs: engine_calls.append(kwargs))
    monkeypatch.setattr(page.page, "run_task", lambda *a, **k: tasks.append(a))

    ASM.run_step(page, "toc")

    assert tasks == [] and engine_calls == [], "仅 TeX 也不得绕过共享门"
    assert any("栏目名称" in message for message in page.app.toasts)


def test_no_column_generation_allowed_and_run_step_dispatches(tmp_path, monkeypatch):
    page, _issue, report = _build_page(tmp_path)  # 默认设置 = 无栏目
    assert page._primary_disabled("toc") is False
    call = ASM.build_step_call(page, "toc")
    assert call is not None, "无栏目时允许构建生成调用"
    assert not (Path(report).parent / TOC.TMP_DIR / TOC.RESULT_JSON_NAME).exists(), \
        "构建调用不写产物"

    tasks: list = []
    monkeypatch.setattr(page.page, "run_task", lambda *a, **k: tasks.append(a))
    ASM.run_step(page, "toc")
    assert len(tasks) == 1, "无栏目时单步入口应正常派发"


# ── 3. OBS-2：结果区在 toc 步结束后立即刷新（含 selected != toc）──────────
def test_toc_success_refreshes_result_zone_from_other_step(tmp_path):
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    _write_result(report, _result_payload(issue, in_toc=3))
    page.selected = "compileall"  # 模拟整期串行：当前看的是别的步骤

    page.on_step_finished("toc", 0)

    box = page._toc_box
    assert box is not None
    texts = _texts(box)
    assert any("输出：" in text for text in texts), texts
    assert any("篇目：3 篇" in text for text in texts), texts
    assert any("已编译 / 已写入" in text for text in texts), texts
    labels = _button_labels(box)
    assert "打开 PDF" in labels and "打开结果 JSON" in labels, labels
    assert page._toc_payload_report == str(report)
    assert page._toc_run_failed is False and page._toc_run_code == 0
    # 同一容器原地重建（OBS-2 根因：页面构建期的控件从不更新）
    assert page._toc_result_box() is box


def test_toc_failure_does_not_show_old_artifact_as_this_run(tmp_path):
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    _write_result(report, _result_payload(issue))
    page.on_step_finished("toc", 0)  # 先有一份旧成功结果
    page.on_step_finished("toc", 2)  # 本轮失败

    box = page._toc_box
    texts = _texts(box)
    assert any("本次生成未成功（退出码 2）" in text for text in texts), texts
    assert any("上次结果（非本轮" in text for text in texts), texts
    assert _button_labels(box) == [], "失败时不得把旧产物当本轮结果提供打开按钮"
    assert page._toc_run_failed is True and page._toc_run_code == 2

    # 下一轮成功后失败标记消失，显示本轮新结果
    _write_result(report, _result_payload(issue, in_toc=5))
    page.on_step_finished("toc", 0)
    texts = _texts(page._toc_box)
    assert not any("本次生成未成功" in text for text in texts), texts
    assert any("篇目：5 篇" in text for text in texts), texts
    assert "打开 PDF" in _button_labels(page._toc_box)


def test_toc_cancel_marks_result_zone_and_keeps_params(tmp_path):
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    _write_result(report, _result_payload(issue))
    page.on_step_finished("toc", 0)
    page.on_step_cancelled("toc")

    box = page._toc_box
    texts = _texts(box)
    # Lead task-22：取消无回滚，000 目录可能已部分更新（原生观察），旧文案「未产生
    # 新结果」不准确；反例语义不变——仍不得把旧产物当本轮结果、不得提供打开按钮。
    assert any("本次已停止，未生成结果摘要" in text for text in texts), texts
    assert _button_labels(box) == [], "取消不得把旧产物当本轮结果"
    assert page._toc_run_cancelled is True and page._toc_run_failed is False


def test_report_change_clears_stale_result_and_run_flags(tmp_path):
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    _write_result(report, _result_payload(issue))
    page.on_step_finished("toc", 2)
    assert page._toc_run_failed is True

    other_issue = tmp_path / "另一期"
    other_issue.mkdir()
    other_report = other_issue / "信息检查另一期.txt"
    other_report.write_text("report", encoding="utf-8")
    page.set_field("toc_report", str(other_report))
    page._sync_toc_payload()

    texts = _texts(page._toc_box)
    assert any("还没有生成目录" in text for text in texts), texts
    assert not any("上次结果" in text for text in texts), "换报告不跨用上一份结果"
    assert page._toc_payload == {}
    assert page._toc_run_failed is False and page._toc_run_cancelled is False
    assert page._toc_run_code is None


def test_text_only_result_never_offers_old_pdf(tmp_path):
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    _write_result(report, _result_payload(issue, compiled=False, text_only=True))

    page.on_step_finished("toc", 0)

    texts = _texts(page._toc_box)
    labels = _button_labels(page._toc_box)
    assert any("仅 tex · 未写入、未编译" in text for text in texts), texts
    assert "打开中文 tex" in labels
    assert "打开 PDF" not in labels, "仅 tex 不得把旧 PDF 当本轮产物"
    assert "打开英文 PDF" not in labels, "仅 tex 也不得提供英文 PDF 入口"
    assert page.app.store.get("options.toc_text_only", False) is False


def test_toc_result_offers_open_english_pdf_when_present(tmp_path):
    """独立验收 task-6(2)：enPdf 存在时结果区提供「打开英文 PDF」；没有就不显示。

    仅 tex/失败/取消状态不会走到成功分支（placed 为空或前面提前 return），
    故英文 PDF 按钮只会对成功的本轮结果出现。
    """
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    payload = _result_payload(issue)  # 先建 .toolbox-tmp/，再放英文 PDF
    en_pdf = Path(issue) / TOC.TMP_DIR / "English Content.pdf"
    en_pdf.write_bytes(b"x")
    payload["placed"]["enPdf"] = str(en_pdf)
    _write_result(report, payload)

    page.on_step_finished("toc", 0)

    labels = _button_labels(page._toc_box)
    assert "打开 PDF" in labels, labels
    assert "打开英文 PDF" in labels, labels

    # 没有 enPdf 时（旧结果/只落了中文）：不显示英文 PDF 入口。
    payload_without_en = _result_payload(issue)
    _write_result(report, payload_without_en)
    page.on_step_finished("toc", 0)
    labels = _button_labels(page._toc_box)
    assert "打开 PDF" in labels, labels
    assert "打开英文 PDF" not in labels, labels


def test_toc_result_lines_fix_frozen_smoke_cosmetics(tmp_path):
    """frozen #1 冒烟：(a) 仅 tex 结论只印一行；(b) 无栏目读作「栏目：无」。"""
    page, _issue, _report = _build_page(tmp_path, settings=COLUMN)
    no_column = {"articles": {"inToc": 3}, "column": {"enabled": False, "title": ""},
                 "placed": {}, "outputs": {"zhTex": "/tmp/x.tex"}, "compiled": False}

    lines = page._toc_summary_lines(no_column)

    assert lines.count("栏目：无") == 1, lines
    assert sum("仅 tex · 未写入、未编译" in line for line in lines) == 1, lines
    assert not any("False" in line or "（）" in line for line in lines), lines

    enabled = {"articles": {"inToc": 3},
               "column": {"enabled": True, "title": "逻辑与认知"},
               "placed": {"zhPdf": "/tmp/x.pdf", "zhTex": "/tmp/x.tex"},
               "outputs": {}, "compiled": True}
    lines = page._toc_summary_lines(enabled)
    assert "栏目：逻辑与认知" in lines, lines
    assert "已编译 / 已写入" in lines, lines


# ── 4. OBS-UI-2：跑完收起日志 dock，参数区保留 ─────────────────────────────
def test_toc_finish_collapses_log_dock_except_intermediate_serial_step(tmp_path):
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    _write_result(report, _result_payload(issue))

    page._expand_log()
    assert page._log_expanded is True
    page._toc_run_last = False  # 整期串行中间步：后面还有步骤要看日志
    page.on_step_finished("toc", 0)
    assert page._log_expanded is True, "串行中间步不得收起日志"

    page._toc_run_last = True
    page._expand_log()
    page.on_step_finished("toc", 0)
    assert page._log_expanded is False, "单步跑完收起日志，参数区回到视野"

    page._expand_log()
    page.on_step_finished("toc", 2)
    assert page._log_expanded is False
    page._expand_log()
    page.on_step_cancelled("toc")
    assert page._log_expanded is False


def test_toc_params_stay_complete_after_run(tmp_path):
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    _write_result(report, _result_payload(issue))

    def snapshot():
        return (set(_all_texts(page._content_box)),
                set(_button_labels(page._content_box)) | _labels(page._content_box))

    texts_before, labels_before = snapshot()
    page.on_step_finished("toc", 2)
    texts_after, labels_after = snapshot()

    expected_texts = {"仅生成 tex（不写入、不编译）"}
    expected_labels = {"读取栏目表", "保存栏目表", "打开目录设置", "打开结果 JSON",
                       "栏目类型", "栏目名称（中文）", "栏目英文名", "主持人"}
    assert expected_texts <= texts_before and expected_texts <= texts_after, \
        f"运行后参数控件丢失：{expected_texts - texts_after}"
    assert expected_labels <= labels_before and expected_labels <= labels_after, \
        f"运行后参数控件丢失：{expected_labels - labels_after}"


# ── 5. after_step 接线：串行最后一步收起日志、取消走专用钩子 ────────────────
def test_after_step_passes_last_flag_and_cancel_hook():
    class _StepPage:
        def __init__(self) -> None:
            self.events: list = []
            self._toc_run_last = None

        def field(self, _key):
            return ""

        def on_step_finished(self, key, code=0):
            self.events.append(("finished", key, code))

        def on_step_cancelled(self, key):
            self.events.append(("cancelled", key))

        def mark(self, *args, **kwargs):
            pass

    page = _StepPage()
    ASM.after_step(page, "toc", object(), 0, False, "", False)
    assert ("finished", "toc", 0) in page.events
    assert page._toc_run_last is False, "中间步 last 标记要传给页面"

    ASM.after_step(page, "toc", object(), 0, False, "", True)
    assert page._toc_run_last is True

    page.events.clear()
    ASM.after_step(page, "toc", object(), -1, True, "")
    assert ("cancelled", "toc") in page.events
    assert not any(event[0] == "finished" for event in page.events), "取消不得走完成钩子"

# ── 6. 结果归属（Lead m01131 round2 C1）：只有本会话真的跑成功才叫「本次」──
def _panel_texts(page) -> list[str]:
    panel = getattr(page, "_toc_panel", None)
    return _texts(panel.feedback) if panel is not None else []


def test_toc_result_says_last_result_until_this_session_run(tmp_path):
    """磁盘结果 JSON 无报告身份：初次加载/重启读到它只能算「上次」，不是「本次」。

    变更依据（Lead m01131，round2 C1）：.toolbox-tmp/目录结果.json 是本期最近一次
    生成的产物，切报告/重启后读到它不得声称「本次生成完成」；只有本会话内当前报告
    真的跑完且成功（rc 0/1）才显示「本次」。
    """
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    _write_result(report, _result_payload(issue, in_toc=3))

    # 模拟页面初次加载：磁盘已有本期最近结果，本会话没有任何运行记录。
    page._sync_toc_payload()

    texts = _texts(page._toc_box)
    panel_texts = _panel_texts(page)
    assert any("上次生成结果（非本轮" in text for text in texts), texts
    assert not any("本次生成完成" in text for text in texts), texts
    assert any("上次生成结果（非本轮" in text for text in panel_texts), panel_texts
    assert not any("本次生成完成" in text for text in panel_texts), panel_texts

    # 本会话真跑完一次成功后，才升格为「本次」。
    page.on_step_finished("toc", 0)

    texts = _texts(page._toc_box)
    panel_texts = _panel_texts(page)
    assert any("本次生成完成" in text for text in texts), texts
    assert not any("上次生成结果（非本轮" in text for text in texts), texts
    assert any("本次生成完成" in text for text in panel_texts), panel_texts
    assert "打开 PDF" in _button_labels(page._toc_box)


def test_toc_report_switch_a_b_a_shows_last_result_not_this_run(tmp_path):
    """A 成功后切 B、再切回 A：磁盘最近结果只标「上次」，不得冒充 A 本轮结果。

    变更依据（Lead m01131 round2 C1，acceptor 原生 C1）：B 的仅 tex 运行写的是
    本期级结果 JSON（无报告字段），切回 A 不能显示成 A 的「本次生成完成」。
    """
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    _write_result(report, _result_payload(issue))
    page.on_step_finished("toc", 0)
    assert any("本次生成完成" in text for text in _texts(page._toc_box))

    report_b = Path(report).parent / "信息检查乙.txt"
    report_b.write_text("report b", encoding="utf-8")

    page.set_field("toc_report", str(report_b))
    page._sync_toc_payload()

    texts = _texts(page._toc_box)
    assert any("上次生成结果（非本轮" in text for text in texts), texts
    assert not any("本次生成完成" in text for text in texts), texts
    assert any("上次生成结果（非本轮" in text for text in _panel_texts(page)), \
        _panel_texts(page)

    # A → B → A：A 本会话跑过一次，但上一轮刚从 B 切回，仍只能是「上次」。
    page.set_field("toc_report", str(report))
    page._sync_toc_payload()

    texts = _texts(page._toc_box)
    assert any("上次生成结果（非本轮" in text for text in texts), texts
    assert not any("本次生成完成" in text for text in texts), texts

    # 再对 A 真跑一次才恢复「本次」。
    page.on_step_finished("toc", 0)
    texts = _texts(page._toc_box)
    assert any("本次生成完成" in text for text in texts), texts
    assert not any("上次生成结果（非本轮" in text for text in texts), texts


def test_toc_result_after_restart_is_last_result_not_this_run(tmp_path):
    """重启等价路径：新页面加载磁盘结果，_toc_run_report 为空 → 「上次」。"""
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    _write_result(report, _result_payload(issue))
    page.on_step_finished("toc", 0)
    assert any("本次生成完成" in text for text in _texts(page._toc_box))

    # 等价于新 IssuePage 从磁盘加载：运行归属与计数器全部复位。
    page._toc_payload = {}
    page._toc_payload_report = ""
    page._toc_run_report = ""
    page._toc_run_code = None
    page._toc_run_failed = False
    page._toc_run_cancelled = False
    page._toc_payload_this_run = False
    page._sync_toc_payload()

    texts = _texts(page._toc_box)
    assert any("上次生成结果（非本轮" in text for text in texts), texts
    assert not any("本次生成完成" in text for text in texts), texts
    assert page._toc_payload_this_run is False


def test_toc_panel_feedback_marks_failed_and_cancelled_runs(tmp_path):
    """失败/取消优先显示本轮结论，旧结果仍标「上次」且不提供按钮。"""
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    _write_result(report, _result_payload(issue))

    page.on_step_finished("toc", 2)
    panel_texts = _panel_texts(page)
    assert any("本次生成未成功（退出码 2）" in text for text in panel_texts), panel_texts
    assert any("上次结果（非本轮" in text for text in panel_texts), panel_texts
    assert any("本次生成未成功（退出码 2）" in text for text in _texts(page._toc_box))

    page.on_step_finished("toc", 0)
    panel_texts = _panel_texts(page)
    assert any("本次生成完成" in text for text in panel_texts), panel_texts
    assert not any("本次生成未成功" in text for text in panel_texts), panel_texts

    page.on_step_cancelled("toc")
    panel_texts = _panel_texts(page)
    # Lead task-22：取消文案改口径（000 目录可能已部分更新，原生观察）。
    assert any("本次已停止，未生成结果摘要" in text for text in panel_texts), panel_texts
    assert any("上次结果（非本轮" in text for text in panel_texts), panel_texts

# ── 7. task-17：归属跟随报告字段；渲染结果区不得写字段（Lead m01217）─────
def test_toc_result_render_never_rewrites_report_field(tmp_path):
    """Lead task-17(a)(b)：渲染结果区/解析结果 JSON 不得回写 toc_report 字段。

    旧 _latest_report() 在渲染期 set_field(最新报告)：字段选的是 A、磁盘最新是 B，
    渲染一次结果区就把字段改回 B —— B 的产物被当成 A 的「本次」串显（acceptor f8_c1）。
    """
    page, issue, report_a = _build_page(tmp_path, settings=COLUMN)
    page.set_field("toc_report", str(report_a))
    report_b = Path(report_a).parent / "信息检查乙.txt"
    report_b.write_text("report b", encoding="utf-8")
    os.utime(report_a, (1_000_000, 1_000_000))  # 让 B 成为磁盘最新报告
    _write_result(report_a, _result_payload(issue))

    page._sync_toc_payload()
    page._toc_result()
    page._sync_toc_payload()

    assert page.field("toc_report") == str(report_a), "渲染不得把字段改成最新报告 B"
    assert page._toc_report_path() == str(report_a)
    assert page._toc_payload_report == str(report_a)


def test_report_field_edit_recomputes_attribution_immediately(tmp_path):
    """Lead task-17(c)：手动改报告字段（键入/粘贴/清空）立即重算「本次/上次」。

    acceptor 复现链：A 真跑成功 → 切 B → 切回 A。旧代码只在运行完成时记归属，
    手动改字段不重算，结果区一直写「本次生成完成」+ B 的产物。
    """
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    _write_result(report, _result_payload(issue))
    page.on_step_finished("toc", 0)
    assert any("本次生成完成" in text for text in _texts(page._toc_box))
    assert page._toc_run_report == str(report)

    report_b = Path(report).parent / "信息检查乙.txt"
    report_b.write_text("report b", encoding="utf-8")
    field = page.fields["toc_report"][0]
    field.value = str(report_b)
    field.on_change(SimpleNamespace(control=field))  # 真实 on_change（含 clearable 包装）

    assert page.field("toc_report") == str(report_b)
    assert _marked(page.app, "toc_report_changed"), "报告字段变化必须触发归属重算"
    assert page._toc_run_report == ""
    texts = _texts(page._toc_box)
    assert not any("本次生成完成" in text for text in texts), texts
    assert any("上次生成结果（非本轮" in text for text in texts), texts

    # 手动切回 A：A 本会话跑过，但切换动作已清掉本轮归属 → 仍是「上次」。
    field.value = str(report)
    field.on_change(SimpleNamespace(control=field))
    texts = _texts(page._toc_box)
    assert not any("本次生成完成" in text for text in texts), texts
    assert any("上次生成结果（非本轮" in text for text in texts), texts


def test_report_browse_watcher_recomputes_attribution(tmp_path, monkeypatch):
    """Lead task-17(c)：浏览…回填不走 on_change，watcher 必须补一次归属重算。

    main.browse_field 只写控件值 + store（不触发 on_change），所以「浏览…」选报告后
    结果区若不重算，就会继续显示上一份报告的「本次」。watcher 轮询控件值变化后
    调用页面 on_toc_report_changed。
    """
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    _write_result(report, _result_payload(issue))
    page.on_step_finished("toc", 0)
    assert any("本次生成完成" in text for text in _texts(page._toc_box))

    report_b = Path(report).parent / "信息检查乙.txt"
    report_b.write_text("report b", encoding="utf-8")
    panel = ASM.toc_panel(page)
    captured = []
    panel._schedule_coro = captured.append  # 测试里直接 await，不真起后台任务

    def _fake_browse(ref, *_args, **_kwargs):
        # 等价 main.browse_field：只写控件值，不触发 on_change。
        ref[0].value = str(report_b)

    page.app.browse_field = _fake_browse
    row = panel._report_picker_row()
    browse_btn = next(node for node in _walk(row)
                      if isinstance(node, ft.OutlinedButton)
                      and getattr(node, "content", "") == "浏览…")
    browse_btn.on_click(None)
    assert captured, "浏览后应调度报告字段 watcher"

    async def _no_sleep(_seconds):
        return None

    monkeypatch.setattr(TOC.asyncio, "sleep", _no_sleep)
    asyncio.run(captured[0])

    assert page.field("toc_report") == str(report_b)
    assert page.app.store.recent.get("toc_report") == str(report_b)
    assert _marked(page.app, "toc_report_changed"), "watcher 必须触发归属重算"
    texts = _texts(page._toc_box)
    assert not any("本次生成完成" in text for text in texts), texts
    assert any("上次生成结果（非本轮" in text for text in texts), texts


def test_toc_result_uses_latest_report_for_display_without_writing_field(tmp_path):
    """Lead task-17(b)：字段为空时 latest 只用于展示/打开结果 JSON，不写字段。"""
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    _write_result(report, _result_payload(issue))
    page.set_field("toc_report", "")
    assert page.field("toc_report") == ""

    page._sync_toc_payload()
    texts = _texts(page._toc_box)
    labels = _button_labels(page._toc_box)
    assert any("上次生成结果（非本轮" in text for text in texts), texts
    assert "打开结果 JSON" in labels, labels
    assert page.field("toc_report") == "", "展示 latest 不得回写字段"
    assert page._toc_payload_this_run is False

# ── 8. task-19：无结果 JSON 时的结束态归属（Lead round3）──────────────────
def test_cancelled_state_survives_ordinary_refresh_without_result_json(tmp_path):
    """Lead task-19：报告有效但该期没有旧结果 JSON 时，普通刷新不得清掉「已停止」。

    旧 _sync_toc_payload 用 _toc_payload_report 判断是否换报告；没有结果 JSON 时
    owner 恒为空，每一次 _refresh_steps 都被误判成换报告，cancelled/failed/code 被清，
    结果区退回「还没有生成目录」。结束态应独立归属（_toc_state_report）。
    """
    page, _issue, _report = _build_page(tmp_path, settings=COLUMN)
    page.on_step_cancelled("toc")
    assert page._toc_run_cancelled is True
    # Lead task-22：取消无回滚，000 目录可能已部分更新（原生观察），文案改为「未生成
    # 结果摘要」；本测试语义不变——结束态不得被同报告普通刷新清掉。
    assert any("本次已停止，未生成结果摘要" in text for text in _texts(page._toc_box))

    page._refresh_steps()
    texts = _texts(page._toc_box)
    assert any("本次已停止，未生成结果摘要" in text for text in texts), texts
    assert page._toc_run_cancelled is True
    assert page._toc_run_failed is False and page._toc_run_code is None

    page._refresh_steps()  # 再次普通刷新仍保持（同一报告、未重新运行）
    assert any("本次已停止，未生成结果摘要" in text for text in _texts(page._toc_box))
    assert page._toc_run_cancelled is True


def test_failed_state_survives_ordinary_refresh_without_result_json(tmp_path):
    """Lead task-19：无旧结果 JSON 时，失败结束态（code/failed）经刷新仍保持。"""
    page, _issue, _report = _build_page(tmp_path, settings=COLUMN)
    page.on_step_finished("toc", 2)
    assert page._toc_run_failed is True and page._toc_run_code == 2

    page._refresh_steps()
    texts = _texts(page._toc_box)
    assert any("本次生成未成功（退出码 2）" in text for text in texts), texts
    assert page._toc_run_failed is True and page._toc_run_code == 2
    # 参数区反馈同步保持同一轮结论，不能只在结果区留着。
    panel_texts = _panel_texts(page)
    assert any("本次生成未成功（退出码 2）" in text for text in panel_texts), panel_texts

    page._refresh_steps()
    assert page._toc_run_failed is True and page._toc_run_code == 2
    assert page._toc_run_cancelled is False


def test_end_state_is_not_leaked_to_another_report(tmp_path):
    """反例（C1 语义保持）：A 的失败/取消不得在切到 B 后继续显示，切回 A 也不复活。"""
    page, _issue, report = _build_page(tmp_path, settings=COLUMN)
    page.on_step_finished("toc", 2)  # A 无结果 JSON 的失败
    assert page._toc_run_failed is True

    report_b = Path(report).parent / "信息检查乙.txt"
    report_b.write_text("report b", encoding="utf-8")
    field = page.fields["toc_report"][0]
    field.value = str(report_b)
    field.on_change(SimpleNamespace(control=field))  # 真实 picker on_change

    # Lead task-22：取消文案改为「未生成结果摘要…」（000 目录可能已部分更新，原生
    # 观察）；反例语义不变——切到 B 不得显示 A 的取消文字。
    texts = _texts(page._toc_box)
    assert not any("本次生成未成功" in text for text in texts), texts
    assert not any("本次已停止，未生成结果摘要" in text for text in texts), texts
    assert page._toc_run_failed is False and page._toc_run_code is None
    assert page._toc_run_cancelled is False

    # 再切回 A：A 没有结果 JSON，只能回到空态，不得把 A 的失败重新冒充为「本次」。
    field.value = str(report)
    field.on_change(SimpleNamespace(control=field))
    texts = _texts(page._toc_box)
    assert not any("本次生成未成功" in text for text in texts), texts
    assert not any("本次生成完成" in text for text in texts), texts
    assert page._toc_run_failed is False and page._toc_run_report == ""


def test_new_success_with_json_clears_old_failed_state(tmp_path):
    """新运行成功（有结果 JSON）后旧失败结束态消失，并恢复「本次」归属。"""
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    page.on_step_finished("toc", 2)  # 先制造无 JSON 的失败结束态
    assert page._toc_run_failed is True

    _write_result(report, _result_payload(issue))
    page.on_step_finished("toc", 0)
    texts = _texts(page._toc_box)
    assert any("本次生成完成" in text for text in texts), texts
    assert not any("本次生成未成功" in text for text in texts), texts
    assert page._toc_run_failed is False
    assert page._toc_payload_this_run is True

    page._refresh_steps()  # 普通刷新不得丢掉刚完成的「本次」
    assert page._toc_payload_this_run is True
    assert any("本次生成完成" in text for text in _texts(page._toc_box))


def test_fresh_page_has_no_previous_end_state(tmp_path):
    """重启等价：新页面实例/初始未运行仍是合理空态，不继承上一页的结束态。"""
    page, _issue, _report = _build_page(tmp_path, settings=COLUMN)
    texts = _texts(page._toc_box)
    assert any("还没有生成目录" in text for text in texts), texts
    assert page._toc_run_failed is False and page._toc_run_cancelled is False
    assert page._toc_run_code is None

    page.on_step_finished("toc", 2)
    assert page._toc_run_failed is True

    sub = tmp_path / "second"
    sub.mkdir()
    page2, _issue2, _report2 = _build_page(sub, settings=COLUMN)
    assert page2._toc_run_failed is False and page2._toc_run_cancelled is False
    assert any("还没有生成目录" in text for text in _texts(page2._toc_box))


# B-407：六组合与真实页面共享生成门（合成报告，不启动引擎）。
@pytest.mark.parametrize("kind", ["", "专栏", "专辑"])
@pytest.mark.parametrize("enabled", [False, True])
def test_b407_six_combinations_save_explicit_members(tmp_path, kind, enabled):
    from test_b121_toc_settings import _args_of
    selected = ["Yanjun_Li"] if enabled else []
    page, issue, _ = _build_page(tmp_path, settings={
        **COLUMN, "columnKind": kind, "columnArticles": ["Jingru_Kou"],
        "bookSymposiumArticles": selected})
    panel = ASM.toc_panel(page)
    assert ASM.toc_column_gate(page) == (False, "")
    assert page._primary_disabled("toc") is False
    for text_only in (False, True):
        page.app.store.data.setdefault("options", {})["toc_text_only"] = text_only
        call = ASM.build_step_call(page, "toc")
        args = _args_of(call)
        saved, error = TS.read(args[args.index("--settings") + 1])
        assert not error
        assert saved["bookSymposiumArticles"] == selected
        assert saved["columnArticles"] == ["Jingru_Kou"]
    assert panel.selected == ["Jingru_Kou"]
    texts = _texts(panel.editor_box)
    assert any("书评专栏 / Book Symposium" in x for x in texts)


@pytest.mark.parametrize("kind, members, column_members, expected", [
    ("", ["gone"], [], "过期"),
    ("", ["Jingru_Kou"], [], "稿序不符"),
    ("专栏", ["Yanjun_Li"], ["Yanjun_Li"], "重复选篇"),
    ("专辑", ["Jingru_Kou", "Yanjun_Li"], [], "专辑不能为空"),
])
def test_b407_invalid_selection_blocks_all_generation_paths(
        tmp_path, monkeypatch, kind, members, column_members, expected):
    page, issue, _ = _build_page(tmp_path, settings={
        **COLUMN, "columnKind": kind, "columnArticles": column_members,
        "bookSymposiumArticles": members})
    before = (issue / TS.FILE_NAME).read_bytes()
    calls, tasks = [], []
    monkeypatch.setattr(EB, "toc_call", lambda **kwargs: calls.append(kwargs))
    monkeypatch.setattr(page.page, "run_task", lambda *args, **kwargs: tasks.append(args))
    assert page._primary_disabled("toc") is True
    assert expected in page._primary_reason("toc")
    for text_only in (False, True):
        page.app.store.data.setdefault("options", {})["toc_text_only"] = text_only
        ASM.run_step(page, "toc")
        with pytest.raises(ValueError, match=expected):
            ASM.build_step_call(page, "toc")
    page._primary_action("toc")
    assert not calls and not tasks
    assert (issue / TS.FILE_NAME).read_bytes() == before
    assert not (issue / TOC.TMP_DIR).exists()
    assert ASM.toc_panel(page).values["bookSymposiumArticles"] == members


def test_b407_preview_and_result_show_fixed_bilingual_range():
    payload = {"bookSymposiumArticles": ["B", "C"], "articles": [1, 2, 3, 4]}
    lines = TOC.preview_lines(payload, column_kind="专辑")
    assert "栏目：书评专栏以外全部 2 篇自动收入（无需勾选）" in lines
    for lines in (lines, TOC.result_lines(payload)):
        assert "书评专栏 / Book Symposium：B → C · 2 篇" in lines


def test_b407_saved_selection_works_without_opening_toc_panel(tmp_path):
    from test_b121_toc_settings import _args_of
    page, issue, _ = _build_page(tmp_path, settings={
        "bookSymposiumArticles": ["Yanjun_Li"]})
    del page._toc_panel  # 等价于尚未打开目录步骤；引擎仍会校验报告成员。
    assert ASM.toc_column_gate(page) == (False, "")
    call = ASM.build_step_call(page, "toc")
    args = _args_of(call)
    data, error = TS.read(args[args.index("--settings") + 1])
    assert not error and data["bookSymposiumArticles"] == ["Yanjun_Li"]


def _edit_b407_toc(panel, change):
    if change == "symposium":
        panel._on_symposium_select("Yanjun_Li", "第 2 篇")
    elif change == "clear_symposium":
        panel._on_symposium_select("", "无书评专栏")
    elif change == "kind":
        panel._on_kind_select("专辑", "专辑")
    elif change == "article":
        panel._toggle_article("Yanjun_Li", True)
    elif change == "clear_articles":
        panel._clear_articles()
    elif change == "all_articles":
        panel._select_all_articles()
    elif change == "single_page":
        panel._on_single_page_toc_change(SimpleNamespace(control=SimpleNamespace(value=False)))
    else:
        panel._set_value(change, "修改后的栏目值")


@pytest.mark.parametrize("code", [0, 1])
@pytest.mark.parametrize("change", ["symposium", "clear_symposium", "kind", "article",
                                   "clear_articles", "all_articles", "single_page",
                                   "columnName", "columnNameEN", "columnHost"])
def test_b407_edit_downgrades_both_success_results_without_reading_json(
        tmp_path, monkeypatch, code, change):
    settings = dict(COLUMN, columnArticles=["Jingru_Kou"])
    if change == "clear_symposium":
        settings["bookSymposiumArticles"] = ["Yanjun_Li"]
    page, issue, report = _build_page(tmp_path, settings=settings)
    payload = _result_payload(issue)
    _write_result(report, payload)
    page.on_step_finished("toc", code)
    panel = ASM.toc_panel(page)
    assert any("本次生成完成" in text for text in _panel_texts(page))
    reads = []
    monkeypatch.setattr(TOC, "read_result", lambda report: reads.append(report) or {})
    before = (issue / TS.FILE_NAME).read_bytes()
    _edit_b407_toc(panel, change)
    for texts in (_texts(page._toc_box), _panel_texts(page)):
        assert not any("本次生成完成" in text for text in texts)
        assert any("上次生成结果" in text for text in texts)
        assert any("设置已更改" in text and "重新生成" in text for text in texts)
    assert page._toc_payload == payload
    assert "打开 PDF" in _button_labels(page._toc_box)
    assert not reads
    assert (issue / TS.FILE_NAME).read_bytes() == before

    # 后续逐字键入不重复渲染结果，更不重读 JSON；普通刷新也不能恢复「本次」。
    feedback = panel.feedback.content
    box_result = page._toc_box.controls[0]
    panel._set_value("columnName", "继续键入")
    panel._set_value("columnName", "继续键入中")
    assert panel.feedback.content is feedback
    assert page._toc_box.controls[0] is box_result
    assert not reads
    monkeypatch.undo()
    page._sync_toc_payload()
    assert not page._toc_payload_this_run
    assert any("设置已更改" in text for text in _panel_texts(page))
    page.on_step_finished("toc", 0)
    for texts in (_texts(page._toc_box), _panel_texts(page)):
        assert any("本次生成完成" in text for text in texts)
        assert not any("设置已更改" in text for text in texts)


@pytest.mark.parametrize("cancelled", [False, True])
@pytest.mark.parametrize("has_payload", [False, True])
def test_b407_edit_preserves_failure_or_cancel_with_and_without_old_result(
        tmp_path, monkeypatch, cancelled, has_payload):
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    if has_payload:
        _write_result(report, _result_payload(issue))
        page.on_step_finished("toc", 0)
    if cancelled:
        page.on_step_cancelled("toc")
    else:
        page.on_step_finished("toc", 2)
    state = (page._toc_run_failed, page._toc_run_cancelled, page._toc_run_code)
    reads = []
    monkeypatch.setattr(TOC, "read_result", lambda report: reads.append(report) or {})
    panel = ASM.toc_panel(page)
    panel._on_symposium_select("Yanjun_Li", "第 2 篇")
    panel._set_value("columnHost", "新主持人")
    assert (page._toc_run_failed, page._toc_run_cancelled, page._toc_run_code) == state
    for texts in (_texts(page._toc_box), _panel_texts(page)):
        assert any(("本次已停止" if cancelled else "本次生成未成功") in text for text in texts)
        assert not any("本次生成完成" in text or "设置已更改" in text for text in texts)
    assert "打开 PDF" not in _button_labels(page._toc_box)
    assert not reads


def test_b407_unchanged_settings_notification_keeps_current_success(tmp_path):
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    _write_result(report, _result_payload(issue))
    page.on_step_finished("toc", 0)
    panel = ASM.toc_panel(page)
    panel._notify_page()
    panel._set_value("columnName", COLUMN["columnName"])
    for texts in (_texts(page._toc_box), _panel_texts(page)):
        assert any("本次生成完成" in text for text in texts)


@pytest.mark.parametrize("enabled", [False, True])
def test_b407_result_summary_lists_reviews_independently(tmp_path, enabled):
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    payload = _result_payload(issue)
    payload["column"] = {"enabled": enabled, "title": "合成栏目"}
    payload["bookSymposiumArticles"] = ["B", "C"]
    _write_result(report, payload)
    page.on_step_finished("toc", 0)
    for texts in (_texts(page._toc_box), _panel_texts(page)):
        assert "书评专栏 / Book Symposium：B → C · 2 篇" in texts
    assert ("栏目：合成栏目" if enabled else "栏目：无") in page._toc_summary_lines(payload)


def _b407_begin_toc(page, *, lazy=False, call=None):
    """保留装配层两种构建顺序，使用真实 App.begin_run 的同步页面通知。"""
    if not lazy and call is None:
        call = ASM.build_step_call(page, "toc")
    page._status["toc"] = ASM.StepStatus("running")
    page._refresh_steps()
    page.on_step_started("toc")
    if call is None:
        call = ASM.build_step_call(page, "toc")
    page.app.status_bar = SimpleNamespace(set_status=lambda value: None)
    page.app.pages = {"issue": page}
    assert M.App.begin_run(page.app, call)
    return call


def _b407_finish_toc(page, code=0, *, cancelled=False):
    page.app.running = False
    state = "cancelled" if cancelled else "done" if code == 0 else "warn" if code == 1 else "error"
    page._status["toc"] = ASM.StepStatus(state)
    page._refresh_steps()
    if cancelled:
        page.on_step_cancelled("toc")
    else:
        page.on_step_finished("toc", code)


@pytest.mark.parametrize("lazy", [False, True])
@pytest.mark.parametrize("save", [False, True])
@pytest.mark.parametrize("code", [0, 1])
@pytest.mark.parametrize("change", ["symposium", "single_page"])
def test_b407_running_edit_keeps_submitted_snapshot_through_save_and_redraw(
        tmp_path, monkeypatch, lazy, save, code, change):
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    panel = ASM.toc_panel(page)
    # 懒构建时启动钩子早于保存；预构建时保存早于启动钩子，两者均须认真实提交值。
    panel._set_value("columnName", "启动前草稿")
    call = _b407_begin_toc(page, lazy=lazy)
    original = panel._snapshot()
    assert page._toc_run_settings == original
    assert page._toc_run_settings is not panel._saved_snapshot
    before = (issue / TS.FILE_NAME).read_bytes()

    captures = []
    read_submitted = TOC.submitted_settings
    monkeypatch.setattr(TOC, "submitted_settings",
                        lambda value: captures.append(value) or read_submitted(value))
    _edit_b407_toc(panel, change)
    if save:
        panel._save_settings()
        assert panel._saved_snapshot != original
    else:
        assert (issue / TS.FILE_NAME).read_bytes() == before
    page._refresh_steps()
    page.refresh_running()
    page.refresh_running()
    assert not captures, "同一调用的重绘不得重读设置或重取运行快照"
    assert page._toc_run_call is call
    assert page._toc_run_settings == original
    _write_result(report, _result_payload(issue, in_toc=2))
    _b407_finish_toc(page, code)
    assert page._toc_run_settings == original
    assert not page._toc_payload_this_run
    assert page._toc_settings_changed
    for texts in (_texts(page._toc_box), _panel_texts(page)):
        assert not any("本次生成完成" in text for text in texts)
        assert any("上次生成结果" in text and "重新生成" in text for text in texts)

    # 当前草稿作为新一轮真实参数提交；上一轮失效标志不能污染正常连续重试。
    _b407_begin_toc(page, lazy=lazy)
    assert len(captures) == 1
    assert page._toc_run_settings == panel._snapshot()
    _write_result(report, _result_payload(issue))
    _b407_finish_toc(page, code)
    assert page._toc_payload_this_run and not page._toc_settings_changed
    for texts in (_texts(page._toc_box), _panel_texts(page)):
        assert any("本次生成完成" in text for text in texts)
        assert not any("设置已更改" in text for text in texts)


@pytest.mark.parametrize("cancelled", [False, True])
@pytest.mark.parametrize("has_payload", [False, True])
def test_b407_running_edit_and_save_do_not_hide_failed_or_cancelled_run(
        tmp_path, cancelled, has_payload):
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    panel = ASM.toc_panel(page)
    if has_payload:
        _write_result(report, _result_payload(issue))
    _b407_begin_toc(page)
    original = panel._snapshot()
    _edit_b407_toc(panel, "single_page")
    panel._save_settings()
    _b407_finish_toc(page, 2, cancelled=cancelled)
    page._sync_toc_payload()
    assert page._toc_run_settings == original
    assert not page._toc_payload_this_run and not page._toc_settings_changed
    for texts in (_texts(page._toc_box), _panel_texts(page)):
        assert any(("本次已停止" if cancelled else "本次生成未成功") in text for text in texts)
        assert not any("本次生成完成" in text or "设置已更改" in text for text in texts)
    assert "打开 PDF" not in _button_labels(page._toc_box)

    _b407_begin_toc(page, lazy=True)
    assert page._toc_run_settings == panel._snapshot()
    _write_result(report, _result_payload(issue))
    _b407_finish_toc(page)
    assert page._toc_payload_this_run
    assert not page._toc_run_failed and not page._toc_run_cancelled


@pytest.mark.parametrize("code", [0, 1])
def test_b407_saving_unchanged_settings_during_run_keeps_current_success(tmp_path, code):
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    panel = ASM.toc_panel(page)
    _b407_begin_toc(page)
    original = panel._snapshot()
    panel._save_settings()
    page._refresh_steps()
    _write_result(report, _result_payload(issue))
    _b407_finish_toc(page, code)
    assert page._toc_run_settings == original
    assert page._toc_payload_this_run and not page._toc_settings_changed
    for texts in (_texts(page._toc_box), _panel_texts(page)):
        assert any("本次生成完成" in text for text in texts)


def test_b407_start_snapshot_uses_actual_call_settings_not_visible_draft(tmp_path):
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    panel = ASM.toc_panel(page)
    settings_path = issue / "提交设置.json"
    _write_settings(settings_path, **dict(COLUMN, singlePageToc=False,
                                         bookSymposiumArticles=["Yanjun_Li"]))
    submitted, error = TS.read(str(settings_path))
    assert not error and submitted != panel._snapshot()
    call = EB.toc_call(report=str(report), settings=str(settings_path))
    _b407_begin_toc(page, call=call)
    assert page._toc_run_settings == submitted
    panel._save_settings()
    _write_result(report, _result_payload(issue))
    _b407_finish_toc(page)
    assert page._toc_run_settings == submitted
    assert not page._toc_payload_this_run and page._toc_settings_changed


def test_b407_begin_without_panel_uses_call_defaults_and_retry_replaces_snapshot(tmp_path):
    page, issue, report = _build_page(tmp_path, settings=COLUMN)
    del page._toc_panel
    call = EB.toc_call(report=str(report))
    _b407_begin_toc(page, call=call)
    assert page._toc_run_settings == TS.defaults()
    _write_result(report, _result_payload(issue))
    _b407_finish_toc(page)
    assert page._toc_payload_this_run
    # 同一个 EngineCall 实例也可以再次启动；每次启动都重新固定实际提交值。
    settings_path = issue / "重试设置.json"
    _write_settings(settings_path, **dict(COLUMN, singlePageToc=False))
    call.argv.extend(["--settings", str(settings_path)])
    _b407_begin_toc(page, call=call)
    assert page._toc_run_settings == TS.read(str(settings_path))[0]

# B-409 新检查的合成载荷；旧共享门/旧模板结果测试继续保留原夹具。
def _source_check(page, report, **overrides):
    data = json.loads(report.with_suffix('.json').read_text(encoding='utf-8'))
    data['sourceFields'] = True
    data['inconsistencies'] = []
    for row in data['articles']:
        row.update(sourceSha256='a' * 64, sourceMissing=[], metadataWarnings=[],
                   tocMissing=[], volume='1', issue='2', year='2030',
                   startPage='1', endPage='2', pages='2', actualPDFPages=2)
    data['articles'][0].update(overrides)
    report.with_suffix('.json').write_text(json.dumps(data), encoding='utf-8')
    page._info.show(data, report=str(report))
    page._sync_info_from_card()
    assert page._info_payload['sourceFields'] is True
    return data


# B-408: isolated candidate → inspect both PDFs → explicit adoption.
def _b408_candidate(page, issue, report, *, token='synthetic-candidate', has_existing=None):
    _source_check(page, report)
    panel = ASM.toc_panel(page)
    call = ASM.build_step_call(page, 'toc')
    assert '--candidate' in call.argv and '--prompt-missing' not in call.argv
    assert '--source-fields' in call.argv
    page._toc_candidate_active = True
    panel.begin_candidate(call)
    folder = issue / '.toolbox-tmp' / token
    folder.mkdir(parents=True, exist_ok=True)
    outputs = {}
    for key in ('zhTex', 'enTex', 'zhPdf', 'enPdf'):
        path = folder / (key + ('.pdf' if key.endswith('Pdf') else '.tex'))
        path.write_text('synthetic only', encoding='utf-8')
        outputs[key] = str(path)
    payload = {'candidateId': token, 'candidateDir': str(folder), 'outputs': outputs,
               'placed': {}, 'pages': {'zh': 1, 'en': 2}, 'adopted': False}
    if has_existing is not None:
        payload['hasExistingToc'] = has_existing
    receipt = Path(call.argv[call.argv.index('--result-json') + 1])
    receipt.write_text(json.dumps(payload), encoding='utf-8')
    ASM.after_step(page, 'toc', call, 0, False, '')
    return panel, call, payload


def test_b408_mode_report_parent_000_prefix_and_tex_compat(tmp_path):
    page, issue, report = _build_page(tmp_path)
    assert '--candidate' not in ASM.build_step_call(page, 'toc').argv
    folder = issue / '000 Table of Contents'
    folder.mkdir()
    (folder / 'Chinese Content.tex').write_text('synthetic', encoding='utf-8')
    call = ASM.build_step_call(page, 'toc')
    assert '--candidate' in call.argv
    assert not set(('--template', '--compile', '--place')) & set(call.argv)
    receipt = call.argv[call.argv.index('--result-json') + 1]
    assert Path(receipt).parent == issue / '.toolbox-tmp'
    assert receipt != TOC.result_json_path(str(report))
    assert receipt != ASM.build_step_call(page, 'toc').argv[-1]
    page.app.store.data.setdefault('options', {})['toc_text_only'] = True
    assert '--candidate' not in ASM.build_step_call(page, 'toc').argv
    assert '--compile' not in ASM.build_step_call(page, 'toc').argv
    other = tmp_path / 'other'
    other.mkdir()
    other_report = other / '信息检查.txt'
    other_report.write_text('other synthetic report', encoding='utf-8')
    page.set_field('toc_report', str(other_report))
    assert '--candidate' not in ASM.build_step_call(page, 'toc').argv
    page.app.store.data['options']['toc_text_only'] = False
    panel = ASM.toc_panel(page)
    panel._candidate_requested = True
    with pytest.raises(ValueError, match='不属于当前期目录'):
        ASM.build_step_call(page, 'toc')


def test_b408_engine_existing_flag_selects_candidate(tmp_path):
    page, issue, report = _build_page(tmp_path)
    panel = ASM.toc_panel(page)
    panel.payload = {'hasExistingToc': True, 'protectedToc': True}
    panel._preview_report = str(report)
    panel._preview_binding = TOC.candidate_binding(page, str(report))
    panel._preview_snapshot = panel._snapshot()
    panel._preview_template = page.field('toc_template')
    assert '--candidate' in ASM.build_step_call(page, 'toc').argv


def test_b409_legacy_overrides_survive_column_save_without_directory_editing(tmp_path):
    old = {'Jingru_Kou': {'zhTitle': '旧题名', 'enAuthors': 'Old Author'}}
    page, issue, report = _build_page(tmp_path, settings={'entryOverrides': old})
    _source_check(page, report)
    panel = ASM.toc_panel(page)
    path = issue / TS.FILE_NAME
    original = path.read_bytes()
    panel._show_preview({'templateSource': '内置', 'metadataRows': [
        {'name': 'Jingru_Kou', 'missing': ['zhTitle'],
         'suggestions': {'zhTitle': '禁止导入的目录建议'}}]}, str(report))
    controls = ft.Column(controls=panel.params())
    assert panel._snapshot()['entryOverrides'] == old
    assert path.read_bytes() == original, '只显示预览不得重写旧设置'
    assert not any('沿用' in text or '仅补缺项' in text or '禁止导入' in text
                   for text in _all_texts(controls))
    assert _labels(controls).isdisjoint({'中文题名', '英文题名', '中文署名', '英文署名'})
    panel._on_single_page_toc_change(SimpleNamespace(control=SimpleNamespace(value=False)))
    saved, error = panel.sync_settings()
    assert not error and Path(saved) == path
    data = json.loads(path.read_text(encoding='utf-8'))
    assert data['entryOverrides'] == old and data['singlePageToc'] is False
    backups = list(issue.glob(TS.FILE_NAME + '.bak-*'))
    assert len(backups) == 1 and backups[0].read_bytes() == original
    assert 'entryOverrides' not in TS.normalize(TS.defaults())
    assert 'entryOverrides' not in TS.normalize({'entryOverrides': {}})



@pytest.mark.parametrize('has_existing', [False, True, None], ids=['first-generation', 'existing-toc', 'legacy-receipt'])
def test_b408_candidate_preview_confirm_and_adopt_does_not_resave(tmp_path, monkeypatch, has_existing):
    page, issue, report = _build_page(tmp_path, settings={})
    panel, call, payload = _b408_candidate(page, issue, report, has_existing=has_existing)
    labels = _button_labels(panel.feedback)
    adopt_label = '采用此目录…' if has_existing is False else '采用此目录，替换正式目录…'
    assert labels.count(adopt_label) == 1
    other_label = '采用此目录，替换正式目录…' if has_existing is False else '采用此目录…'
    assert other_label not in labels
    assert '打开中文候选 PDF' in labels and '打开英文候选 PDF' in labels
    assert any('尚未采用' in text for text in _texts(panel.feedback))
    assert not any('本次生成完成' in text for text in _texts(panel.feedback))
    result = page._toc_result()
    assert not {'打开中文候选 PDF', '打开英文候选 PDF', adopt_label, other_label} & set(_button_labels(result))
    assert not any('尚未采用' in text or '本次生成完成' in text for text in _texts(result))
    opened = []
    monkeypatch.setattr(page, 'open_artifact', lambda path, **kw: opened.append(path))
    panel._candidate_open(payload['outputs']['zhPdf'], panel._candidate)(None)
    assert opened == [payload['outputs']['zhPdf']]
    submitted = []
    monkeypatch.setattr(ASM, '_start', lambda p, key, c: submitted.append(c))
    monkeypatch.setattr(panel, 'sync_settings', lambda **kw: pytest.fail('adoption must not save settings'))
    confirmation = {}
    monkeypatch.setattr(TOC.C, 'confirm', lambda *a, **kw: confirmation.update(kw))
    panel._confirm_adopt()
    assert confirmation['confirm_label'] == ('确认采用' if has_existing is False else '确认采用并替换')
    assert not submitted
    confirmation['on_confirm']()
    assert len(submitted) == 1
    adopt = submitted[0]
    assert '--adopt-candidate' in adopt.argv and '--candidate' not in adopt.argv
    assert not set(('--template', '--compile', '--place')) & set(adopt.argv)
    assert adopt.argv[-1] == TOC.result_json_path(str(report))
    panel.begin_candidate(adopt)
    adopted = dict(payload, adopted=True, placed=payload['outputs'], backupDir=str(issue / 'backup'))
    Path(TOC.result_json_path(str(report))).write_text(json.dumps(adopted), encoding='utf-8')
    panel.finish_candidate(adopt, 0, False)
    assert any('已采用并交付' in text for text in _texts(panel.feedback))
    assert {'打开正式中文目录 PDF', '打开正式英文目录 PDF'} <= set(_button_labels(panel.feedback))
    result = page._toc_result()
    assert not {'打开正式中文目录 PDF', '打开正式英文目录 PDF'} & set(_button_labels(result))
    assert not any('已采用并交付' in text for text in _texts(result))


@pytest.mark.parametrize('change', ['settings', 'report', 'disk-settings', 'keep', 'cancel', 'failure', 'old-receipt'])
def test_b408_stale_cancel_failed_or_kept_candidate_cannot_adopt(tmp_path, monkeypatch, change):
    page, issue, report = _build_page(tmp_path, settings={})
    panel, call, payload = _b408_candidate(page, issue, report)
    old = panel._candidate
    stale_open = panel._candidate_open(payload['outputs']['enPdf'], old)
    opened, dispatched = [], []
    monkeypatch.setattr(page, 'open_artifact', lambda *a, **kw: opened.append(a))
    monkeypatch.setattr(ASM, '_start', lambda *a: dispatched.append(a))
    if change == 'settings':
        panel._set_value('columnName', 'changed')
        panel._set_value('columnName', '')
    elif change == 'report':
        panel._on_report_changed(str(report))  # A→B→A must revoke old action identities
    elif change == 'disk-settings':
        Path(panel._candidate_settings).write_text('{}', encoding='utf-8')
    elif change == 'keep':
        panel._keep_original()
    else:
        panel.begin_candidate(call)
        # Existing receipt cannot be accepted when this invocation writes nothing.
        panel.finish_candidate(call, 2 if change == 'failure' else 0, change == 'cancel')
    stale_open(None)
    panel._start_adopt(old)
    assert not dispatched and not opened
    assert not panel._candidate_current(old)
    assert not any('已采用并交付' in text for text in _texts(panel.feedback))


def test_b408_adopt_settings_must_belong_to_issue(tmp_path, monkeypatch):
    page, issue, report = _build_page(tmp_path, settings={})
    panel, call, payload = _b408_candidate(page, issue, report)
    outside = tmp_path / '目录设置.json'
    outside.write_text('{}', encoding='utf-8')
    page.set_field('toc_settings', str(outside))
    monkeypatch.setattr(ASM, '_start', lambda *a: pytest.fail('outside settings must not run'))
    panel._start_adopt(panel._candidate)
    panel._candidate_requested = True
    with pytest.raises(ValueError, match='设置必须位于'):
        ASM.build_step_call(page, 'toc')


def test_b408_compatible_preview_uses_original_template_and_protected_uses_candidate(tmp_path):
    page, issue, report = _build_page(tmp_path)
    folder = issue / '000 Table of Contents'
    folder.mkdir()
    (folder / 'contents.tex').write_text('synthetic compatibility placeholder', encoding='utf-8')
    panel = ASM.toc_panel(page)
    # With no current preview, existing products conservatively select a candidate.
    assert TOC.candidate_mode(page)
    panel.payload = {'hasExistingToc': True, 'protectedToc': False}
    panel._preview_report = str(report)
    panel._preview_binding = TOC.candidate_binding(page, str(report))
    panel._preview_snapshot = panel._snapshot()
    panel._preview_template = page.field('toc_template')
    assert page._primary_label('toc') == '生成目录'
    original = ASM.build_step_call(page, 'toc')
    assert '--candidate' not in original.argv
    assert '--compile' in original.argv and '--place' in original.argv
    panel.payload['protectedToc'] = True
    assert page._primary_label('toc') == '生成候选并预览'
    assert '--candidate' in ASM.build_step_call(page, 'toc').argv
    panel._candidate_requested = True
    panel.payload['protectedToc'] = False
    assert '--candidate' in ASM.build_step_call(page, 'toc').argv
    assert not panel._candidate_requested  # separate button does not change the saved/default mode


def test_b409_frozen_call_and_source_params_keep_feedback_before_partition_editor(tmp_path):
    from dataclasses import dataclass
    page, issue, report = _build_page(tmp_path)
    _source_check(page, report)
    panel = ASM.toc_panel(page)
    @dataclass(frozen=True)
    class FrozenCall:
        argv: list[str]
    call = FrozenCall(['toc.py', '--report', str(report), '--candidate',
                       '--result-json', TOC.candidate_result_path(str(report))])
    panel.begin_candidate(call)
    panel.finish_candidate(call, 2, False)
    assert not panel._candidate
    rows = panel.params()
    assert rows.index(panel.feedback) < rows.index(panel.info) < rows.index(panel.editor_box)
    assert not any('首次生成也' in text for row in rows for text in _all_texts(row))
    assert any('高级选项' in text for row in rows for text in _all_texts(row))
    panel._show_preview({'sourceFields': True, 'metadataRows': [
        {'name': f'entry-{n}', 'zhTitle': '题名', 'enTitle': 'Title',
         'missing': ['zhTitle'], 'suggestions': {'zhTitle': '旧目录建议'}} for n in range(16)]}, str(report))
    root = ft.Column(controls=panel.params())
    fields = [node for node in _walk(panel.editor_box) if isinstance(node, ft.TextField)]
    assert len(fields) == 3, '仅保留栏目名称、英文名、主持人，不显示逐篇目录编辑器'
    assert len([node for node in _walk(root) if isinstance(node, ft.TextField)]) == 6
    assert {'信息检查报告（必填）', '目录模板（仅生成 tex 时使用）（可空）',
            '目录设置 JSON（可空）'} <= _labels(root)
    assert not any('旧目录建议' in text or '仅补缺项' in text or '沿用' in text
                   for text in _all_texts(root))



def test_b408_replaced_panel_and_queued_input_change_reject_adoption(tmp_path, monkeypatch):
    page, issue, report = _build_page(tmp_path)
    panel, call, payload = _b408_candidate(page, issue, report)
    candidate = panel._candidate
    page._toc_panel = None  # issue switch discarded this panel
    monkeypatch.setattr(ASM, '_start', lambda *a: pytest.fail('discarded panel must not submit'))
    panel._start_adopt(candidate)
    assert not panel._candidate_current(candidate)
    page._toc_panel = panel
    panel._candidate_requested = True
    queued = ASM.build_step_call(page, 'toc')
    panel._set_value('columnName', 'changed after submission')
    with pytest.raises(ValueError, match='报告或设置已变化'):
        panel.begin_candidate(queued)


def test_b409_preview_and_redraw_never_create_overrides_from_article_values(tmp_path):
    page, issue, report = _build_page(tmp_path)
    _source_check(page, report)
    panel = ASM.toc_panel(page)
    before = panel._snapshot()
    for title in ('original', 'changed source title', 'original'):
        payload = {'sourceFields': True, 'articles': [{'name': 'Jingru_Kou', 'title': title}],
                   'metadataRows': [{'name': 'Jingru_Kou', 'zhTitle': title,
                                     'suggestions': {'zhTitle': '旧目录建议'}}]}
        panel._show_preview(payload, str(report))
        panel.params()
        assert panel.available[0]['title'] == title
        assert panel._snapshot() == before
        assert 'entryOverrides' not in panel.values
    assert not list(issue.glob(TS.FILE_NAME + '*'))



def test_b408_text_only_toggle_refreshes_primary_label_immediately(tmp_path, monkeypatch):
    page, issue, report = _build_page(tmp_path)
    monkeypatch.setattr(page.app, 'set_option', lambda key, value:
                        page.app.store.data.setdefault('options', {}).__setitem__(key, value))
    assert page._primary_label('toc') != '仅生成 tex'
    panel = ASM.toc_panel(page)
    panel._on_text_only_change(SimpleNamespace(control=SimpleNamespace(value=True)))
    assert page._primary_label('toc') == '仅生成 tex'
    panel._on_text_only_change(SimpleNamespace(control=SimpleNamespace(value=False)))
    assert page._primary_label('toc') != '仅生成 tex'


@pytest.mark.parametrize('field,label', [('zhTitle', '中文题名'), ('enTitle', '英文题名'),
                                             ('zhAuthors', '中文署名'), ('enAuthors', '英文署名'),
                                             (None, '卷号')])
def test_b409_source_missing_returns_to_check_row_without_directory_suggestions(tmp_path, monkeypatch, field, label):
    page, issue, report = _build_page(tmp_path)
    _source_check(page, report, sourceMissing=[label], tocMissing=[field] if field else [])
    assert page._primary_label('toc') == '补齐稿件信息'
    panel = ASM.toc_panel(page)
    panel._show_preview({'metadataRows': [{'name': 'Jingru_Kou', 'missing': [field],
                         'suggestions': {'zhTitle': '目录无法代填'}}]}, str(report))
    before = panel._snapshot()
    monkeypatch.setattr(page, '_run_step', lambda *a: pytest.fail('缺源稿必填时不得派发目录'))
    monkeypatch.setattr(TOC.C, 'confirm', lambda *a, **k: pytest.fail('缺源稿必填时不得确认采用'))
    page._primary_action('toc')
    assert page.expanded_step(page._view_of_step('infocheck')) == 'infocheck'
    assert page._info_filter == 'required' and page._info_expanded == '01 Jingru_Kou'
    check = page._info_result()
    assert label in '\n'.join(_all_texts(check))
    assert '编辑稿件信息' in _button_labels(check) and '打开 TeX' in _button_labels(check)
    assert panel._snapshot() == before and not panel.values.get('entryOverrides')
    assert not any('仅补缺项' in text or '沿用' in text or '目录无法代填' in text
                   for text in _all_texts(panel.info))



@pytest.mark.parametrize('has_existing', [False, True, None], ids=['first-generation', 'existing-toc', 'legacy-receipt'])
def test_b408_adoption_action_only_in_feedback_and_products_remain_openable(tmp_path, has_existing):
    page, issue, report = _build_page(tmp_path)
    panel, call, payload = _b408_candidate(page, issue, report, has_existing=has_existing)
    feedback_labels = _button_labels(panel.feedback)
    hidden = panel.candidate_view(actions=False)
    result_labels = _button_labels(page._toc_result())
    adopt_label = '采用此目录…' if has_existing is False else '采用此目录，替换正式目录…'
    assert feedback_labels.count(adopt_label) == 1
    assert not any(label.startswith('采用此目录') for label in result_labels)
    assert not {'打开中文候选 PDF', '打开英文候选 PDF'} & set(result_labels)
    assert isinstance(hidden, ft.Container) and hidden.content is None
    assert _button_labels(hidden) == [] and _texts(hidden) == []
    assert '打开中文候选 PDF' in feedback_labels
    assert '打开英文候选 PDF' in feedback_labels


@pytest.mark.parametrize('case', ['fresh', 'stale', 'changed', 'cancelled', 'failed'])
def test_b409_legacy_missing_receipt_never_reopens_directory_metadata_editor(tmp_path, monkeypatch, case):
    page, issue, report = _build_page(tmp_path)
    _source_check(page, report)
    page._toggle_section('infocheck')
    assert page.expanded_step(page._view_of_step('toc')) == 'infocheck'
    panel = ASM.toc_panel(page)
    call = ASM.build_step_call(page, 'toc')
    assert '--candidate' in call.argv and '--prompt-missing' not in call.argv
    receipt = Path(call.argv[call.argv.index('--result-json') + 1])
    data = {'needsMetadata': True, 'metadataRows': [
        {'name': 'example', 'zhTitle': '标题', 'missing': ['zhTitle'],
         'suggestions': {'zhTitle': '旧版目录建议', 'enTitle': 'Different'}}]}
    if case == 'stale':
        receipt.write_text(json.dumps(data), encoding='utf-8')
    page._toc_candidate_active = True
    panel.begin_candidate(call)
    if case != 'stale':
        receipt.write_text(json.dumps(data), encoding='utf-8')
    if case == 'changed':
        report.write_text('changed', encoding='utf-8')
    ASM.after_step(page, 'toc', call, 2 if case == 'failed' else 1, case == 'cancelled', '')
    assert not panel._candidate and not panel._candidate_adopted
    assert not panel.values.get('entryOverrides')
    root = ft.Column(controls=panel.params())
    assert not any('仅补缺项' in text or '沿用' in text or '旧版目录建议' in text
                   for text in _all_texts(root))
    assert _labels(root).isdisjoint({'中文题名', '英文题名', '中文署名', '英文署名'})
    monkeypatch.setattr(ASM, '_start', lambda *a: pytest.fail('旧缺项回执不能采用'))
    panel._confirm_adopt()
    panel._start_adopt(data)
    # 当前流程统一展示候选运行结果；取消保留原页，失败显示失败结论也不能解锁补写。
    assert page.expanded_step(page._view_of_step('toc')) == ('infocheck' if case == 'cancelled' else 'toc')


@pytest.mark.parametrize('existing', [None, '000 目录', '000 Table of Contents'])
@pytest.mark.parametrize('protected', [None, False, True])
def test_b409_source_check_uses_preview_confirmation_with_or_without_000(tmp_path, monkeypatch, existing, protected):
    page, issue, report = _build_page(tmp_path)
    _source_check(page, report)
    originals = {}
    if existing:
        folder = issue / existing
        folder.mkdir()
        for filename in ('Chinese Content.tex', 'Chinese Content.pdf', 'English Content.pdf'):
            path = folder / filename
            path.write_bytes(b'synthetic original product')
            originals[path] = path.read_bytes()
    panel = ASM.toc_panel(page)
    if protected is not None:
        panel._show_preview({'hasExistingToc': bool(existing), 'protectedToc': protected,
                             'templateSource': 'synthetic template'}, str(report))
    assert TOC.candidate_mode(page), '新检查不得被旧模板的可刷新判断降成直接替换'
    assert page._primary_label('toc') == '生成目录'
    assert page._primary_disabled('toc') is False
    submitted = []
    monkeypatch.setattr(page, '_run_step', lambda key: submitted.append(ASM.build_step_call(page, key)))
    page._primary_action('toc')
    assert len(submitted) == 1
    call = submitted[0]
    assert '--candidate' in call.argv
    assert '--source-fields' in call.argv
    assert not {'--place', '--compile', '--text-only', '--prompt-missing', '--adopt-candidate'} & set(call.argv)
    receipt = Path(call.argv[call.argv.index('--result-json') + 1])
    assert receipt.parent == issue / '.toolbox-tmp'
    assert str(receipt) != TOC.result_json_path(str(report))
    assert not receipt.exists()
    assert all(path.read_bytes() == content for path, content in originals.items())
    panel, _, payload = _b408_candidate(page, issue, report, has_existing=bool(existing))
    assert not panel._candidate_adopted
    assert '打开中文候选 PDF' in _button_labels(panel.feedback)
    assert '打开英文候选 PDF' in _button_labels(panel.feedback)
    assert ('采用此目录，替换正式目录…' if existing else '采用此目录…') in _button_labels(panel.feedback)
    confirmation = {}
    dispatched = []
    monkeypatch.setattr(TOC.C, 'confirm', lambda *a, **kw: confirmation.update(kw))
    monkeypatch.setattr(ASM, '_start', lambda *a: dispatched.append(a))
    panel._confirm_adopt()
    assert confirmation['confirm_label'] == ('确认采用并替换' if existing else '确认采用')
    assert not dispatched, '看到候选和打开确认框都不能直接采用'
    assert all(path.read_bytes() == content for path, content in originals.items())
    assert panel._candidate['candidateId'] == payload['candidateId']


@pytest.mark.parametrize('existing', [False, True])
def test_b409_text_only_is_explicit_advanced_action_and_never_adopts(tmp_path, monkeypatch, existing):
    page, issue, report = _build_page(tmp_path)
    _source_check(page, report)
    if existing:
        folder = issue / '000 目录'
        folder.mkdir()
        original = folder / 'Chinese Content.tex'
        original.write_text('synthetic original', encoding='utf-8')
    monkeypatch.setattr(page.app, 'set_option', lambda key, value:
                        page.app.store.data.setdefault('options', {}).__setitem__(key, value))
    panel = ASM.toc_panel(page)
    controls = panel.params()
    assert controls[-1].controls[1].visible is False, '高级选项默认收起'
    panel._on_text_only_change(SimpleNamespace(control=SimpleNamespace(value=True)))
    controls = panel.params()
    assert controls[-1].controls[1].visible is True, '仅 TeX 启用时明确展开高级选项'
    assert any('不编译' in text and '不落位' in text
               for text in _all_texts(ft.Column(controls=controls)))
    assert page._primary_label('toc') == '仅生成 tex' and not TOC.candidate_mode(page)
    calls = []
    monkeypatch.setattr(page, '_run_step', lambda key: calls.append(ASM.build_step_call(page, key)))
    monkeypatch.setattr(TOC.C, 'confirm', lambda *a, **k: pytest.fail('仅 TeX 不应弹采用确认'))
    page._primary_action('toc')
    assert len(calls) == 1
    # CLI 的仅 TeX 是默认生成模式：显式 text_only=True 对应不带 place/compile。
    assert '--source-fields' in calls[0].argv
    assert calls[0].argv == EB.toc_call(
        report=str(report), text_only=True,
        result_json=TOC.result_json_path(str(report))).argv
    assert not {'--candidate', '--adopt-candidate', '--place', '--compile', '--prompt-missing'} & set(calls[0].argv)
    assert calls[0].argv[calls[0].argv.index('--result-json') + 1] == TOC.result_json_path(str(report))
    assert not Path(TOC.result_json_path(str(report))).exists()
    panel._request_candidate()
    assert len(calls) == 1, '仅 TeX 模式不能被候选入口绕过'
    if existing:
        assert original.read_text(encoding='utf-8') == 'synthetic original'
    panel._on_text_only_change(SimpleNamespace(control=SimpleNamespace(value=False)))
    assert page._primary_label('toc') == '生成目录' and TOC.candidate_mode(page)


@pytest.mark.parametrize('change', ['settings', 'report-content', 'issue', 'template', 'source-saved', 'panel', 'running'])
@pytest.mark.parametrize('has_existing', [False, True, None], ids=['first-generation', 'existing-toc', 'legacy-receipt'])
def test_b409_delayed_adoption_confirmation_rechecks_candidate_context(tmp_path, monkeypatch, change, has_existing):
    page, issue, report = _build_page(tmp_path, settings={})
    panel, call, payload = _b408_candidate(page, issue, report, has_existing=has_existing)
    confirmation = {}
    monkeypatch.setattr(TOC.C, 'confirm', lambda *a, **kw: confirmation.update(kw))
    monkeypatch.setattr(ASM, '_start', lambda *a: pytest.fail('确认期间上下文变化，不能采用旧候选'))
    panel._confirm_adopt()
    assert callable(confirmation['on_confirm'])
    if change == 'settings':
        panel._on_single_page_toc_change(SimpleNamespace(control=SimpleNamespace(value=False)))
    elif change == 'report-content':
        report.write_text('changed synthetic report', encoding='utf-8')
    elif change == 'issue':
        page.set_field('issue_dir', str(tmp_path / 'other-issue'))
    elif change == 'template':
        page.set_field('toc_template', str(tmp_path / 'other-template'))
    elif change == 'source-saved':
        rechecks = []
        monkeypatch.setattr(page, '_run_infocheck_only', lambda: rechecks.append(True))
        page._on_source_saved()
        assert rechecks == [True]
    elif change == 'panel':
        page._toc_panel = None
    else:
        page.app.running = True
    confirmation['on_confirm']()
    assert not panel._candidate_adopted
    assert not Path(TOC.result_json_path(str(report))).exists()


@pytest.mark.parametrize('case', ['missing-zhTex', 'missing-enTex', 'missing-zhPdf', 'missing-enPdf',
                                  'wrong-phase', 'warning', 'cancelled', 'unchanged-receipt'])
def test_b409_incomplete_or_noncurrent_bilingual_receipt_cannot_be_adopted(tmp_path, monkeypatch, case):
    page, issue, report = _build_page(tmp_path)
    panel, call, payload = _b408_candidate(page, issue, report)
    panel.begin_candidate(call)
    receipt = Path(call.argv[call.argv.index('--result-json') + 1])
    if case.startswith('missing-'):
        Path(payload['outputs'][case.removeprefix('missing-')]).unlink()
    elif case == 'wrong-phase':
        payload['adopted'] = True
    if case != 'unchanged-receipt':
        receipt.write_text(json.dumps(dict(payload, testReceipt=case)), encoding='utf-8')
    panel.finish_candidate(call, 1 if case == 'warning' else 0, case == 'cancelled')
    assert not panel._candidate and not panel._candidate_adopted
    assert '采用此目录，替换正式目录…' not in _button_labels(panel.candidate_view())
    monkeypatch.setattr(ASM, '_start', lambda *a: pytest.fail('不完整或旧回执不得采用'))
    panel._start_adopt(payload)
    assert not Path(TOC.result_json_path(str(report))).exists()


def test_b409_metadata_advisories_do_not_block_candidate_generation(tmp_path, monkeypatch):
    page, issue, report = _build_page(tmp_path)
    _source_check(page, report, metadataWarnings=['收稿日期待核对', '基金信息待核对'])
    assert CK.info_filter(page._info_articles, 'required') == []
    assert CK.info_filter(page._info_articles, 'issues')
    assert page._primary_label('toc') == '生成目录'
    calls = []
    monkeypatch.setattr(page, '_run_step', lambda key: calls.append(ASM.build_step_call(page, key)))
    page._primary_action('toc')
    assert len(calls) == 1 and '--candidate' in calls[0].argv
    assert '--prompt-missing' not in calls[0].argv
