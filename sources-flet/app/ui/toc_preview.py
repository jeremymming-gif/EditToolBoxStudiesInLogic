"""生成目录面板的报告预览、目录审阅；排版与替换由引擎负责。"""
from __future__ import annotations

import asyncio
import hashlib
import os
import uuid
from pathlib import Path

import flet as ft

from services import engine_bridge as EB
from services import toc_settings as TS
from ui import components as C

#: 批 121（B-355/E 车道接口）：生成中间件统一放期目录的 `.toolbox-tmp/`。
TMP_DIR = ".toolbox-tmp"
RESULT_JSON_NAME = "目录结果.json"


def candidate_result_path(report: str) -> str:
    return os.path.join(os.path.dirname(report), TMP_DIR, f"目录候选-{uuid.uuid4().hex}.json")


def receipt_stamp(path: str) -> tuple | None:
    try:
        item = Path(path)
        return item.stat().st_mtime_ns, hashlib.sha256(item.read_bytes()).hexdigest()
    except OSError:
        return None


def candidate_issue_error(page, report: str, settings: str = "") -> str:
    """候选和采用的交易边界；兼容旧入口允许手选外部报告/设置。"""
    if not report or not page.field("issue_dir"):
        return "请先选择期目录和信息检查报告。"
    root = Path(report).resolve().parent
    issue = Path(page.field("issue_dir")).resolve()
    if root != issue:
        return "候选报告不属于当前期目录，请重新选择。"
    if settings and Path(settings).resolve().parent != root:
        return "候选目录设置必须位于当前期目录下。"
    return ""


def candidate_binding(page, report: str, settings: str = "") -> tuple:
    """UI identity only; the engine validates candidate and original artifacts."""
    selected = page.field("toc_settings") or TS.path_for(os.path.dirname(report))
    binding = [str(page.field("issue_dir")), str(report), str(selected), str(settings),
               str(page.field("toc_template"))]
    for path in (report, settings or selected):
        try:
            binding.append(hashlib.sha256(Path(path).read_bytes()).hexdigest())
        except OSError:
            binding.append(None)
    return tuple(binding)


def result_json_path(report: str) -> str:
    """结果 JSON 的目标路径：`<报告目录>/.toolbox-tmp/目录结果.json`。

    报告目录为空（测试桩只给相对文件名）时回退旧路径 `目录结果.json`，
    保持批 120 之前的调用口径。
    """
    if not report:
        return ""
    report_dir = os.path.dirname(report)
    if not report_dir:
        return RESULT_JSON_NAME
    return os.path.join(report_dir, TMP_DIR, RESULT_JSON_NAME)


def legacy_result_json_path(report: str) -> str:
    """旧版结果 JSON 路径（兼容用户已有文件与旧测试）。"""
    if not report:
        return ""
    return os.path.join(os.path.dirname(report), RESULT_JSON_NAME)


def existing_result_json_path(report: str) -> str:
    """「打开结果 JSON」用：新路径优先，旧路径兜底，都没有则返回新目标路径。"""
    for path in (result_json_path(report), legacy_result_json_path(report)):
        if path and os.path.exists(path):
            return path
    return result_json_path(report)


def ensure_result_dir(report: str) -> str:
    """生成前创建结果目录（`.toolbox-tmp/`），返回结果 JSON 路径；失败抛 OSError。"""
    path = result_json_path(report)
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    return path


def existing_settings_path(path: str) -> str:
    """B-375 Lead m00904：只返回真实存在的设置文件路径，否则返回空串。

    引擎对显式 `--settings` 指向不存在的文件会直接拒绝（「找不到设置文件」）。
    首次进入还没有 `目录设置.json` 时，sync_settings() 会保留「路径已确定但文件
    不存在」的状态（保护：不为显示控件提前建文件），此时必须省略该参数让引擎用
    内置默认——预览和生成共用这套「只传已存在的设置文件」解析。
    """
    path = str(path or "")
    return path if path and os.path.isfile(path) else ""


def preview_lines(payload: dict, *, column_kind: str = "",
                  report_articles: int | None = None) -> list[str]:
    payload = payload or {}
    source = str(payload.get("templateSource") or "").strip()
    note = str(payload.get("templateNote") or "").strip()
    if source:
        lines = [f"模板来源：{source}"]
        if note and note != source and note not in lines[0]:
            lines.append(note)
    elif note:
        # 引擎 preview JSON 目前只回 templateNote（templateSource 只在正式结果 JSON 里）；
        # note 已写明「内置模板/上一期/本期成品」等口径，直接给用户看，别显示「（未知）」。
        # Lead m00904：首次进入（无设置文件）预览信息卡应显示内置模板来源。
        lines = [f"模板来源：{note}"]
    else:
        lines = ["模板来源：（未知）"]
    symposium = payload.get("bookSymposiumArticles") or []
    if not isinstance(symposium, list) or any(not isinstance(x, str) for x in symposium):
        symposium = []  # 非法设置的原因由 columnValidationError 展示。
    if symposium:
        lines.append(f"书评专栏 / Book Symposium：{symposium[0]} → {symposium[-1]} · {len(symposium)} 篇")
    if str(column_kind or "").strip() == "专辑":
        # 2026-11-06 用户决定(c) + 独立验收 task-6(1)：专辑的有效集合 = 当前报告全部
        # 篇目，settings.columnArticles（通常是空/旧子集）不是专辑的生效集合，预览卡
        # 不能显示「已选 0 篇」。N 取当前报告篇目数（已载入 available，缺省用引擎
        # preview 回传的 articles），且只用于显示，不写回 columnArticles。
        count = report_articles if report_articles is not None \
            else len(payload.get("articles") or [])
        count = max(0, int(count) - len(symposium))
        scope = "书评专栏以外全部" if symposium else "本期全部"
        lines.append(f"栏目：{scope} {count} 篇自动收入（无需勾选）")
        return lines
    articles = payload.get("columnArticles") or []
    lines.append(f"栏目：{'已启用' if payload.get('columnEnabled') else '本期无栏目'}"
                 f" · 已选 {len(articles)} 篇")
    return lines


def result_lines(payload: dict) -> list[str]:
    payload = payload or {}
    lines: list[str] = []
    pages = payload.get("pages") or {}
    if pages:
        lines.append(f"页数：中文 {pages.get('zh', 0)} 页 / 英文 {pages.get('en', 0)} 页")
    column = payload.get("column") or {}
    if column.get("enabled"):
        lines.append(f"本期栏目：{column.get('title', '')}")
    symposium = payload.get("bookSymposiumArticles") or []
    if not isinstance(symposium, list) or any(not isinstance(x, str) for x in symposium):
        symposium = []
    if symposium:
        lines.append(f"书评专栏 / Book Symposium：{symposium[0]} → {symposium[-1]} · {len(symposium)} 篇")
    if payload.get("manualEdits"):
        lines.append(f"人工改动 {len(payload.get('manualEdits') or [])} 处（见结果 JSON）")
    else:
        lines.append("人工改动：无")
    for warning in payload.get("warnings") or []:
        lines.append(f"注意 · {warning}")
    return lines


def first_line(text: str) -> str:
    for line in str(text or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


class TocPreviewMixin:
    """Mixin for TocPanel; keep selection, saving and dispatch on the host panel."""

    def _request_candidate(self) -> None:
        if self._text_only():
            self._notice("请先取消「仅生成 tex」，再生成候选 PDF。", "warn")
            return
        self._candidate_requested = True
        from ui import assembly as ASM
        ASM.run_step(self.page, "toc")

    def invalidate_candidate(self) -> None:
        self._candidate = {}
        self._candidate_adopted = {}
        self._candidate_generation = getattr(self, "_candidate_generation", 0) + 1
        self._candidate_status = "候选已失效或已保留，未采用；请重新生成候选。"

    async def _preview_task(self) -> None:
        self._preview_serial = getattr(self, "_preview_serial", 0) + 1
        serial = self._preview_serial
        report = self._report()
        snapshot = self._snapshot()
        if not report:
            self._notice('请先选信息检查报告（可运行「检查 tex 信息」生成）', "error")
            self.page.mark("validation_error", step="toc", reason="missing report")
            return
        blocked, hint = self.column_issue()
        if blocked:
            # B-375 Lead 返工（m00363 A，spec line 28）：辅助预览不锁死——只要选了报告
            # 就继续预览，缺项只做警示；引擎 preview 会回 columnValidationError，
            # 由下面的信息卡展示。生成入口（按钮/重新生成/仅TeX/整期串行）仍然阻断。
            self._notice(hint + '（仍可预览；补齐后才能生成目录）', "warn")
            self.page.mark("toc_column_invalid", reason=hint, blocked=True)
        elif hint:
            self._notice(hint, "warn")
        settings_path, save_error = self.sync_settings()
        if save_error:
            self._notice(f"栏目表保存失败：{save_error}", "error")
            self.page.mark("toc_settings_error", path=settings_path, error=save_error)
            return
        # B-375 Lead m00904：与生成侧 build_step_call 同一套「只传已存在的设置文件」
        # 解析。sync_settings 在「路径已确定但文件还不存在且无改动」时不写文件；
        # 此时把不存在的路径传给引擎会被拒绝（原生 smoke：首次进入预览失败）。
        # 因此这里 isfile 才传，否则回退到报告同目录已存在的设置，再没有就省略
        # --settings 让引擎用内置默认（不创建任何设置文件）。
        settings = existing_settings_path(settings_path)
        if not settings:
            saved = TS.path_for(os.path.dirname(report))
            settings = existing_settings_path(saved)
        binding = candidate_binding(self.page, report)
        generation = getattr(self, "_candidate_generation", 0)
        self.info.content = C.StatusView(self.t).set("预览中…", "run").root
        call = EB.toc_call(report=report, template=self.page.field("toc_template"),
                           settings=settings, preview=True)
        try:
            result = await asyncio.to_thread(EB.read_json_command, call, timeout=180,
                                             notes=self.app.notes_repo)
        except Exception as exc:  # noqa: BLE001
            result = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "json": {}}
        if (serial != self._preview_serial or report != self._report()
                or snapshot != self._snapshot()
                or generation != getattr(self, "_candidate_generation", 0)
                or binding != candidate_binding(self.page, report)
                or getattr(self.page, "_toc_panel", self) is not self):
            return  # 旧报告/旧草稿的异步预览不得覆盖当前状态。
        payload = result.get("json") or {}
        if not result.get("ok") or not payload:
            error_text = first_line(result.get("error")) or "引擎没有返回 JSON"
            self._notice(f"预览失败：{error_text}", "error")
            # Lead m00984(2)：预览失败/异常后信息卡不能一直停留在「预览中…」；
            # 换成失败说明（feedback 里另有错误行），避免看起来像卡住。
            self.info.content = C.notice_bar(f"预览失败：{error_text}", self.t, "error")
            self._safe_update(self.info)
            self.page.mark("toc_preview", ok=False, error=str(result.get("error") or ""))
            return
        self._show_preview(payload, report)

    def _show_preview(self, payload: dict, report: str) -> None:
        if report != self._report() or getattr(self.page, "_toc_panel", self) is not self:
            return
        self._preview_serial = getattr(self, "_preview_serial", 0) + 1
        self.payload = payload
        self._preview_report = report
        self._preview_binding = candidate_binding(self.page, report)
        self._preview_snapshot = self._snapshot()
        self._preview_template = self.page.field("toc_template")
        titles = {row["name"]: str(row.get("title") or "")
                  for row in payload.get("articles", [])
                  if isinstance(row, dict) and isinstance(row.get("name"), str)}
        for article in self.available:
            if article.get("name") in titles:
                article["title"] = titles[article["name"]]
        if not self.available:
            self.available = [{"name": row["name"], "folder": row["name"],
                               "title": str(row.get("title") or "")}
                              for row in payload.get("articles", [])
                              if isinstance(row, dict) and isinstance(row.get("name"), str)]
        self._articles_for = report
        self.info.content = C.card(ft.Column(spacing=self.t.sp("half"),
            controls=self._preview_card_lines(payload, report)), self.t)
        self._safe_update(self.info)
        self._render_editor()
        self._notify_page()
        self.page.mark("toc_preview", ok=True,
                       source=payload.get("templateSource"),
                       column=bool(payload.get("columnEnabled")),
                       articles=len(self.available))

    def _preview_card_lines(self, payload: dict, report: str) -> list:
        lines = [C.text(line, self.t, "small") for line in preview_lines(
            payload, column_kind=str(self.values.get("columnKind") or ""),
            report_articles=len(self.available) or None)]
        if payload.get('sourceFields') and not self._text_only():
            lines.insert(0, C.text('自动排版使用内置模板。以下模板仅供单独生成 TeX。', self.t, 'small'))
        if payload.get("protectedToc") is True:
            lines.append(C.notice_bar("已有手排目录受保护，主按钮会先生成候选。", self.t, "warn"))
        warning = str(payload.get("columnValidationError") or "").strip()
        if warning:
            lines.append(C.notice_bar(f"引擎：{warning}", self.t, "warn"))
        return lines

    def remember_candidate_call(self, call: EB.EngineCall) -> None:
        report = call.argv[call.argv.index("--report") + 1]
        settings = call.argv[call.argv.index("--settings") + 1] if "--settings" in call.argv else ""
        self._candidate_pending = (call, getattr(self, "_candidate_generation", 0),
                                   self._snapshot(), candidate_binding(self.page, report, settings))

    def begin_candidate(self, call: EB.EngineCall) -> None:
        report = call.argv[call.argv.index("--report") + 1]
        settings = call.argv[call.argv.index("--settings") + 1] if "--settings" in call.argv else ""
        error = candidate_issue_error(self.page, report, settings)
        pending = getattr(self, "_candidate_pending", None)
        if (error or report != self._report() or
                pending is not None and pending[0] is call and pending[1:] != (
                    getattr(self, "_candidate_generation", 0), self._snapshot(),
                    candidate_binding(self.page, report, settings))):
            self.invalidate_candidate()
            raise ValueError(error or "报告或设置已变化，请重新生成候选。")
        self._candidate_pending = None
        self._candidate = {}
        self._candidate_adopted = {}
        self._candidate_report = call.argv[call.argv.index("--report") + 1]
        self._candidate_snapshot = self._snapshot()
        self._candidate_settings = (call.argv[call.argv.index("--settings") + 1]
                                    if "--settings" in call.argv else "")
        self._candidate_binding = candidate_binding(self.page, self._candidate_report, self._candidate_settings)
        self._candidate_generation = getattr(self, "_candidate_generation", 0) + 1
        self._candidate_call = call
        self._candidate_call_generation = self._candidate_generation
        receipt = call.argv[call.argv.index("--result-json") + 1]
        self._candidate_receipt_before = receipt_stamp(receipt)
        self._candidate_status = "正在生成或核验目录候选，尚未确认交付。"

    def finish_candidate(self, call: EB.EngineCall, code: int, cancelled: bool) -> None:
        if ((call is not getattr(self, "_candidate_call", None)
                or self._candidate_call_generation != self._candidate_generation)
                or self._candidate_report != self._report()
                or self._candidate_snapshot != self._snapshot()
                or self._candidate_binding != candidate_binding(self.page, self._report(), self._candidate_settings)):
            self.invalidate_candidate()
            return
        receipt = call.argv[call.argv.index("--result-json") + 1]
        payload = EB.toc_result(receipt) if code in (0, 1) and not cancelled else {}
        if not isinstance(payload, dict):
            payload = {}
        stamp = receipt_stamp(receipt)
        if code != 0:
            payload = {}
        adopting = "--adopt-candidate" in call.argv
        expected_id = call.argv[call.argv.index("--adopt-candidate") + 1] if adopting else ""
        valid = (bool(payload.get("candidateId")) and payload.get("adopted") is adopting
                 and stamp is not None and stamp != self._candidate_receipt_before)
        files = payload.get("placed" if adopting else "outputs") or {}
        valid = valid and all(os.path.isfile(str(files.get(k) or ""))
                              for k in ("zhTex", "enTex", "zhPdf", "enPdf"))
        if adopting:
            valid = valid and payload.get("candidateId") == expected_id
        self._candidate = payload if valid and not adopting else {}
        self._candidate_adopted = payload if valid and adopting else {}
        if valid and self.payload:
            self._clear_preview()
        self._candidate_status = ("目录候选已采用并交付。" if valid and adopting else
                                  "目录尚未采用，请先核对中英文 PDF。" if valid and payload.get('hasExistingToc') is False else
                                  "候选已生成，尚未采用；原目录成品未更换。" if valid else
                                  "本次已停止，未交付目录。" if cancelled else
                                  "目录未交付，请查看日志。稿件有改动时请重新检查。")
        self.feedback.content = self.candidate_view()
        self._safe_update(self.feedback)

    def _clear_preview(self) -> None:
        self._preview_serial = getattr(self, '_preview_serial', 0) + 1
        self.payload = {}
        self.info.content = None
        self._safe_update(self.info)

    def candidate_view(self, *, actions: bool = True):
        if ((self._candidate and not self._candidate_current(self._candidate))
                or getattr(self, "_candidate_adopted", {}) and (
                    self._candidate_report != self._report()
                    or self._candidate_binding != candidate_binding(
                        self.page, self._report(), self._candidate_settings))):
            self.invalidate_candidate()
        if not actions and self.feedback.content is not None:
            return ft.Container(visible=False)  # 反馈区已提供预览和采用，结果区不再重复一套。
        rows = [C.notice_bar(self._candidate_status, self.t, "info")]
        payload = self._candidate
        adopted = getattr(self, "_candidate_adopted", {})
        if adopted:
            for key, label in (("zhPdf", "打开正式中文目录 PDF"), ("enPdf", "打开正式英文目录 PDF")):
                path = str((adopted.get("placed") or {}).get(key) or "")
                rows.append(C.text_button(label, self._open_action(path), self.t))
        if payload:
            for line in result_lines(payload):
                rows.append(C.text(line, self.t, "small"))
            for key, label in (("zhPdf", "打开中文候选 PDF"), ("enPdf", "打开英文候选 PDF")):
                path = str((payload.get("outputs") or {}).get(key) or "")
                rows.append(C.text_button(label, self._candidate_open(path, payload), self.t))
            if actions:
                new = payload.get('hasExistingToc') is False
                rows.append(C.primary_button("采用此目录…" if new else "采用此目录，替换正式目录…", lambda e, p=payload: self._confirm_adopt(p), self.t))
                rows.append(C.secondary_button("暂不采用" if new else "保留原目录，不采用", lambda e: self._keep_original(), self.t))
        return C.card(ft.Column(controls=rows, spacing=self.t.sp("1")), self.t)

    def _candidate_current(self, payload: dict) -> bool:
        return bool(getattr(self.page, "_toc_panel", self) is self
                    and not candidate_issue_error(self.page, self._report(), self._candidate_settings)
                    and payload and payload is self._candidate
                    and self._candidate_report == self._report()
                    and self._candidate_snapshot == self._snapshot()
                    and self._candidate_binding == candidate_binding(self.page, self._report(), self._candidate_settings))

    def _candidate_open(self, path: str, payload: dict):
        opener = self._open_action(path)
        def click(e):
            if self._candidate_current(payload) and os.path.isfile(path):
                opener(e)
            else:
                self._notice("候选已过期，请重新生成。", "warn")
        return click

    def _keep_original(self) -> None:
        self.invalidate_candidate()
        self.feedback.content = self.candidate_view()
        self._safe_update(self.feedback)
        box = getattr(self.page, "_toc_box", None)
        if box is not None:
            box.controls = [self.candidate_view(actions=False)]
            self._safe_update(box)

    def _confirm_adopt(self, payload: dict | None = None) -> None:
        payload = self._candidate if payload is None else payload
        if not self._candidate_current(payload):
            self._notice("候选已过期，请重新生成。", "warn")
            return
        new = payload.get('hasExistingToc') is False
        C.confirm(self._dialog_page(), self.t, title="采用这份目录？" if new else "替换本期目录？",
                  message=("将中英文 TeX 和 PDF 写入本期 000 目录。" if new else
                           "先备份本期 000 目录中的同名文件，再替换中英文 TeX 和 PDF。"),
                  confirm_label="确认采用" if new else "确认采用并替换",
                  on_confirm=lambda: self._start_adopt(payload))

    def _start_adopt(self, payload: dict) -> None:
        if self.app.running or not self._candidate_current(payload):
            self._notice("候选已过期或已有任务运行，未采用。", "warn")
            return
        path = self._candidate_settings
        error = candidate_issue_error(self.page, self._report(), path)
        if error:
            self._notice(error, "error")
            return
        call = EB.toc_call(report=self._report(), settings=path,
                           adopt_candidate=str(payload["candidateId"]),
                           result_json=ensure_result_dir(self._report()))
        self.remember_candidate_call(call)
        from ui import assembly as ASM
        ASM._start(self.page, "toc", call)
