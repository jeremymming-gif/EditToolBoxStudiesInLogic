"""单篇稿件页的 AI 卡 + 设置页 AI 段（Flet 控件层，只做取值/拼参数/显示）。

红线（任务书批 107 P6-2）：
· 两个入口**默认关**；不勾就完全走普通初排，不拼任何 AI 参数；
· 协同初排零上传：第一段只出任务书，第二段只读本地回填文件；
· 直连核实会产生费用：Key 只从设置页/环境变量取，**argv 与日志里永远没有 Key**；
· 预算闸由引擎在发请求前执行（exit 2、零请求），界面把结果改写成「预算不足，未发起请求」；
· 不做 `--llm-fulltext`（整篇正文直连核查不在 Flet 范围）。
"""
from __future__ import annotations

import os

import flet as ft

from services import ai_prefs as AI
from services import engine_bridge as EB
from ui import ai_workflow_summary as W
from ui import components as C


class AiPanel:
    """「AI 协同初排（两段式）」+「AI 核实（直连 API）」两个入口。"""

    def __init__(self, page) -> None:  # page: SinglePage
        self.page = page
        self.app = page.app
        self.t = page.t
        self._coop = False
        self._direct = False
        self._fulltext = False
        self._scope = AI.FULLTEXT_CONTEXT
        self._apply = False
        self._no_ai_merge = True          # 直连区：「不自动并回产物」，默认开
        # 协同区：文献核实结果**默认并回** reference.bib（引擎默认）；勾了才
        # 追加 --no-ai-merge。与直连的 _no_ai_merge 是两个入口各自的开关。
        self._coop_no_ai_merge = False
        # P03：任务书形态（**只影响第一段**）。默认关/空 = 不拼任何新参数，
        # 第一段 argv 与旧版逐字节相同（CONTRACT-P03 §1/§3）。
        self._split = False
        self._slice_text = ""
        self._split_chk: ft.Checkbox | None = None
        self._slice_field: ft.TextField | None = None
        self._slice_hint: ft.Text | None = None
        self._stage_field: ft.TextField | None = None
        self._stage_user = False
        self._reply_fields: list[ft.TextField] = []
        self._reply_box: ft.Column | None = None
        self._coop_box: ft.Column | None = None
        self._direct_box: ft.Column | None = None
        self._scope_row: ft.Row | None = None
        self._fulltext_chk: ft.Checkbox | None = None
        self._mode_ctl: ft.Text | None = None
        self._status_ctl: ft.Text | None = None
        self._summary_ctl: ft.Text | None = None
        # 批 115 P1-9：状态/摘要无内容时整段不渲染。空 Text 若带 max_lines，
        # flet 1.0.5 仍按最大行数占高（实测 12/8 行 = 192/136 px），是 AI 卡
        # 半屏空白的直接来源。
        self._feedback: ft.Column | None = None
        self._buttons: list[ft.Control] = []
        self._lines: list[str] = []
        self._last_mode = AI.MODE_PLAIN

    # ── 构建 ───────────────────────────────────────────────────────────
    def build(self) -> ft.Control:
        t, p = self.t, self.t.palette
        ai = AI.from_store(self.app.store)
        if not ai["enabled"]:
            # 批 115 P1-9：总开关关着时只留一行说明，不再用 C.card 撑出大块空白。
            return C.inline_note(
                "AI 助手已关闭（设置 → AI）；本页不调用 API。",
                t, "info")

        self._coop_box = ft.Column(spacing=t.sp("1"), visible=False, controls=self._coop_controls())
        self._direct_box = ft.Column(spacing=t.sp("1"), visible=False, controls=self._direct_controls())
        self._mode_ctl = C.text("本次运行：普通初排（不碰 AI）", t, "small", p.accent, "medium")
        # P03：状态区要放「身份/任务书/回填检查/下一步/采用范围」，行数比旧版多
        # （旧的 12 行会把引擎告警截断）；仍由 visible 控制空态不占高。
        self._status_ctl = C.text("", t, "caption", p.text_muted, max_lines=60,
                                  selectable=True, visible=False)
        self._summary_ctl = C.text("", t, "small", p.text_muted, max_lines=8,
                                   selectable=True, visible=False)
        # 状态/摘要/分片数非法提示合在一段里：都空时整段 visible=False，不占高。
        self._feedback = ft.Column(spacing=t.sp("1"), visible=False,
                                   controls=[self._status_ctl, self._summary_ctl,
                                             self._slice_hint])
        open_settings = C.text_button("打开 AI 设置", lambda e: self.app.goto("settings"), t)
        self._buttons.append(open_settings)
        card = C.card(ft.Column(spacing=t.sp("2"), controls=[
            C.section_title("AI 助手", t, note="默认关；勾了才拼 AI 参数"),
            C.option_row("AI 协同初排（两段式）",
                         "第一段出任务书 → 交给任意 chat 模型 → 回填后第二段导入；零上传",
                         t, icon="SYNC_ALT", checked=self._coop, on_change=self._on_coop),
            self._coop_box,
            C.option_row("AI 核实（直连 API）",
                         "把文献元数据发给模型补全；会产生费用，禁止未刊稿",
                         t, icon="CLOUD_UPLOAD", checked=self._direct, on_change=self._on_direct),
            self._direct_box,
            C.notice_bar("直连核实会产生 API 费用；禁止把未刊稿发给任何外部模型（含 AI）。", t, tone="warn"),
            self._mode_ctl,
            self._feedback,
            ft.Row(spacing=t.sp("1"), controls=[open_settings]),
        ]), t)
        self._refresh_mode()
        return card

    def _coop_controls(self) -> list[ft.Control]:
        t = self.t
        self._fulltext_chk = ft.Checkbox(value=self._fulltext, on_change=self._on_fulltext)
        self._fulltext_row = ft.Row(spacing=t.sp("1"), vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        self._fulltext_chk,
                                        C.text("把正文放进任务书", t, "small"),
                                        C.badge("谨慎", t, tone="warn"),
                                    ])
        self._scope_row = ft.Row(spacing=t.sp("1"), visible=self._fulltext,
                                 controls=self._scope_controls())
        # P03：任务书形态（**只影响第一段**）。不勾/留空 → 不拼 --coop-split /
        # --coop-slice，第一段 argv 与旧版逐字节相同。
        self._split_chk = ft.Checkbox(value=self._split, on_change=self._on_split)
        split_row = ft.Row(spacing=t.sp("1"),
                           vertical_alignment=ft.CrossAxisAlignment.CENTER,
                           controls=[self._split_chk,
                                     C.text("分三卷（卷A/B/C 单文件）", t, "small")])
        self._slice_field = C.floating_field(
            t, "分片条数（卷A每片文献条数，留空=不分片）",
            value=self._slice_text, expand=True,
            hint="留空 = 不分片；N = 卷A 每 N 条文献一片（只作用于第一段）",
            on_change=self._on_slice_input,
        )
        self._slice_hint = C.text("", t, "caption", t.palette.error, visible=False)
        open_row = ft.Row(spacing=t.sp("1"), controls=[
            C.text_button("打开任务书", lambda e: self._open_stage_path("taskbook"), t,
                          icon="DESCRIPTION_OUTLINED"),
            C.text_button("打开暂存目录", lambda e: self._open_stage_path("stage"), t,
                          icon="FOLDER_OPEN"),
            C.text_button("打开最终目录", lambda e: self._open_stage_path("final"), t,
                          icon="OUTPUT"),
            C.text_button("打开回填文件", lambda e: self._open_stage_path("reply"), t,
                          icon="ATTACH_FILE"),
        ])
        self._buttons.extend(open_row.controls)
        # 暂存目录：描边浮动标签 + 浏览目录 + 自动发现（m02696 去灰底；flet 1.0.5
        # 无系统级文件拖放 API，输入方式统一为「粘贴路径或点浏览」）。
        self._stage_field = C.floating_field(
            t, "暂存目录（可空）", value="", expand=True,
            hint="留空 = 按输出根目录与源稿自动发现",
            on_change=self._on_stage_input,
        )
        stage_ref = [self._stage_field]

        def _pick_stage(e) -> None:
            self.app.browse_field(stage_ref, "选择暂存目录", "dir", "ai_stage")
            self._stage_user = True

        browse_stage = C.secondary_button("浏览…", _pick_stage, t, icon="FOLDER_OPEN")
        self._reply_fields = []
        self._reply_box = ft.Column(spacing=t.sp("1"), controls=[self._reply_row()])
        add = C.secondary_button("添加回填文件", lambda e: self._add_reply(None), t, icon="ADD")
        discover = C.secondary_button("自动发现暂存目录", lambda e: self._auto_discover(), t,
                                      icon="SEARCH")
        self._buttons.extend([add, discover, browse_stage])
        apply_row = ft.Row(spacing=t.sp("1"), vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Checkbox(value=self._apply, on_change=self._on_apply),
            C.text("应用低置信建议（--coop-apply）", t, "small"),
        ])
        merge_row = ft.Row(spacing=t.sp("1"), vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Checkbox(value=self._coop_no_ai_merge, on_change=self._on_coop_merge),
            C.text("不并回文献（--no-ai-merge）", t, "small"),
        ])
        return [
            C.text("第一段不交付、不联网；第二段只读本地回填文件。", t, "caption", t.palette.text_faint),
            # DESIGN §4：**执行范围**（发给 AI 什么）与**采纳范围**（回填后用什么）
            # 必须分成两组、各自独立勾选；这里把第一段的输入范围归到「执行」，
            # 把第二段的并回/应用归到「采纳」，中间用标题隔开，默认值一个也不改
            # （argv 契约仍由 _apply / _coop_no_ai_merge 决定，见 build_call）。
            C.text("执行范围（第一段：任务书里带什么；零上传，只写本地任务书）",
                   t, "small", t.palette.text_muted, weight="medium"),
            self._fulltext_row,
            self._scope_row,
            C.text("任务书形态（只影响第一段；第二段只导入回填，不再分卷/分片）",
                   t, "small", t.palette.text_muted),
            split_row,
            C.text("勾选 = 第一段额外写卷A/卷B/卷C 三份任务书单文件（默认单文件、三卷合订）。",
                   t, "caption", t.palette.text_faint),
            self._slice_field,
            C.text("留空/0 = 不分片；N>0 = 卷A 每 N 条文献一个分片文件（片号/TASK-ID 由引擎写）。"
                   "缺片/串稿由引擎在第二段日志原文告警。",
                   t, "caption", t.palette.text_faint),
            open_row,
            C.text(W.COPY_PATH_NOTICE, t, "caption", t.palette.text_faint),
            # 浮动字段 48 → 两个按钮跟随 48（用户 m02816：同一行不许高矮不齐）。
            C.field_row(self._stage_field, [browse_stage, discover], t),
            C.text("可直接粘贴路径（⌘V），或点「浏览…」；「自动发现」按输出根与源稿回推。",
                   t, "caption", t.palette.text_faint),
            C.text("回填文件（一份回复一个文件；路径可粘贴）", t, "small", t.palette.text_muted),
            self._reply_box,
            add,
            C.text("采纳范围（第二段：回填结果怎么用；与上面的执行范围是两组，互不影响）",
                   t, "small", t.palette.text_muted, weight="medium"),
            merge_row,
            C.text("勾选 = 文献核实结果只记录，不改 reference.bib（默认安全并回，改前备份 "
                   "reference.bib.ai前）", t, "caption", t.palette.text_faint),
            apply_row,
            C.text("勾选 = 低置信 BIB/META/FN 建议写进产物（改前自动备份）；不勾 = 低置信只写建议清单。"
                   "文献核实结果的并回见上一行。", t, "caption", t.palette.text_faint),
            # 文字纠错（§7）**默认不在执行范围、采纳永远默认关**；它只在「按类别
            # 执行 + 逐条采纳」的工作流页里出现，本页不重复摆一个勾不了实事的框。
            C.text("文字纠错（§7）不在本页执行：它在「引用库 → AI 辅助处理 Bib」里"
                   "按类别单独执行、逐条采纳，且采纳默认关闭。",
                   t, "caption", t.palette.text_faint),
        ]

    def _direct_controls(self) -> list[ft.Control]:
        t, p = self.t, self.t.palette
        ai = AI.from_store(self.app.store)
        channel = AI.channel_state(ai)
        info = (f"{ai['base']} · {ai['model']} · {ai['protocol']} · "
                f"思考{'开' if ai['thinking'] else '关'} · 预算 {ai['article_budget_tokens']}"
                f"/{ai['batch_budget_tokens']}")
        key_hint = ("已配置 Key：" + channel["key_label"]) if ai["key"] else "未配置 Key：直连入口不可用，先去设置页填"
        preview = ft.Column(spacing=0, controls=[
            C.text("上传预览（只发文献元数据，正文永不发送）", t, "small", p.text, "medium"),
            *[C.text(f"· {label}：{text}", t, "caption", p.text_muted)
              for label, text in AI.upload_preview(self._upload_values(ai))],
            C.text("· " + AI.UPLOAD_ALWAYS, t, "caption", p.success),
        ])
        merge_row = ft.Row(spacing=t.sp("1"), vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            ft.Checkbox(value=self._no_ai_merge, on_change=self._on_merge),
            C.text("不自动并回产物", t, "small"),
        ])
        return [
            C.text(info, t, "caption", p.text_muted),
            C.text(key_hint, t, "caption", p.text_muted if ai["key"] else p.warn),
            preview,
            merge_row,
            C.text("条数上限见「设置 → AI」；0 = 不限。", t, "caption", p.text_faint),
        ]

    def _upload_values(self, ai: dict) -> dict:
        source = ""
        try:
            source = os.path.basename(self.page.field("single_source") or "")
        except Exception:  # noqa: BLE001 - 未挂载/未选择时按空处理
            source = ""
        return {
            "source_name": source,
            "taskbook_brief": "核实规范、回答格式与逐条缺项提示（引擎任务书正文）",
            "budget_tokens": f"{ai['article_budget_tokens']}（批量 {ai['batch_budget_tokens']}）",
        }

    def _scope_controls(self) -> list[ft.Control]:
        t = self.t
        return [
            C.text("范围", t, "small", t.palette.text_muted),
            C.chip("context（引用句窗口）", t, active=self._scope == AI.FULLTEXT_CONTEXT,
                   on_click=lambda e: self._set_scope(AI.FULLTEXT_CONTEXT)),
            C.chip("full（整篇正文）", t, active=self._scope == AI.FULLTEXT_FULL,
                   on_click=lambda e: self._set_scope(AI.FULLTEXT_FULL)),
            C.text("任务书会带正文；发给外部模型前请确认未刊稿许可。无引用/脚注锚点的稿件 "
                   "context 会退回整篇正文。", t, "caption", t.palette.text_faint),
        ]

    # ── 事件 ───────────────────────────────────────────────────────────
    def _on_coop(self, e) -> None:
        self._coop = bool(e.control.value)
        if self._coop_box is not None:
            self._coop_box.visible = self._coop
        self._refresh_mode()
        self._safe_update(self._coop_box)

    def _on_direct(self, e) -> None:
        self._direct = bool(e.control.value)
        if self._direct_box is not None:
            self._direct_box.visible = self._direct
        self._refresh_mode()
        self._safe_update(self._direct_box)

    def _on_fulltext(self, e) -> None:
        self._fulltext = bool(e.control.value)
        if self._fulltext_chk is not None:
            self._fulltext_chk.value = self._fulltext
        if self._scope_row is not None:
            self._scope_row.visible = self._fulltext
        self._refresh_mode()
        self._safe_update(self._scope_row)

    def _set_scope(self, scope: str) -> None:
        self._scope = scope if scope in AI.FULLTEXT_MODES else AI.FULLTEXT_CONTEXT
        if self._scope_row is not None:
            self._scope_row.controls = self._scope_controls()
        self._refresh_mode()
        self._safe_update(self._scope_row)

    def _on_apply(self, e) -> None:
        self._apply = bool(e.control.value)
        self._refresh_mode()

    def _on_merge(self, e) -> None:
        self._no_ai_merge = bool(e.control.value)

    def _on_coop_merge(self, e) -> None:
        self._coop_no_ai_merge = bool(e.control.value)

    def _on_stage_input(self, e) -> None:
        self._stage_user = True
        self._refresh_mode()

    # ── P03：任务书形态（三卷 / 条目数分片，只影响第一段） ───────────────
    def _on_split(self, e) -> None:
        self._split = bool(getattr(e.control, "value", False))
        self._refresh_mode()

    def _on_slice_input(self, e) -> None:
        control = getattr(e, "control", None)
        if control is not None:
            self._slice_text = str(getattr(control, "value", "") or "")
        self._validate_slice()
        self._refresh_mode()

    def _slice_value(self) -> str:
        if self._slice_field is not None:
            return str(getattr(self._slice_field, "value", "") or "")
        return str(self._slice_text or "")

    def _validate_slice(self, *, raise_error: bool = False) -> int:
        """分片条数：非法就在面板内提示（不启动引擎、不清日志）；返回 0 = 不分片。"""
        try:
            size = AI.parse_slice_size(self._slice_value())
        except ValueError as exc:
            self._show_slice_error(str(exc))
            if raise_error:
                raise
            return 0
        self._show_slice_error("")
        return size

    def _show_slice_error(self, message: str) -> None:
        if self._slice_field is not None:
            self._slice_field.error = message or None
            self._safe_update(self._slice_field)
        if self._slice_hint is not None:
            self._slice_hint.value = message
            self._slice_hint.visible = bool(message)
        self._sync_feedback()
        self._safe_update(self._slice_hint)

    def _coop_stage(self):
        """当前可解析到的暂存目录（手填优先，其次按输出根/源稿自动发现）。"""
        stage_dir = self._stage_text()
        try:
            out = self.page.field("single_out")
            source = self.page.field("single_source")
        except (AttributeError, IndexError):
            return AI.resolve_stage(stage_dir) if stage_dir else None
        return AI.resolve_stage(stage_dir, out_root=out, source=source)

    def _open_stage_path(self, kind: str) -> None:
        """用既有 open_path 打开任务书/暂存/最终目录/第一个回填文件（只给路径）。"""
        path = ""
        stage = self._coop_stage()
        if kind == "reply":
            replies = self._reply_values()
            path = replies[0] if replies else ""
        elif stage is None:
            self.app.toast("路径还没确定：先运行第一段，或填写暂存目录")
            return
        elif kind == "taskbook":
            path = stage.taskbook
        elif kind == "stage":
            path = stage.stage_dir
        elif kind == "final":
            path = stage.final_dir
        if not path:
            self.app.toast("路径还没确定：先运行第一段，或填写暂存目录")
            return
        self.app.open_path(path)

    def _reply_row(self, value: str = "") -> ft.Row:
        t = self.t
        # 回填文件：描边浮动标签（不要灰底块）+ 扁平「选择…/删除」。
        field = C.floating_field(
            t, "回填文件（可空）", value=value, expand=True,
            hint="路径可粘贴，或点「选择…」",
            on_change=lambda e: self._refresh_mode())
        ref = [field]

        def _pick(e) -> None:
            self.app.browse_field(ref, "选择回填文件", "file", "ai_reply")

        # 浮动字段 48 → 同行按钮也跟随 48（m02816 等高）；用户 m02990：
        # 「选择…」是明确动作 → 描边按钮；「删除」是破坏性动作 → danger 按钮。
        row = C.field_row(field, [
            C.secondary_button("选择…", _pick, t, icon="ATTACH_FILE"),
            C.danger_button("删除", lambda e, f=field: self._remove_reply(f), t,
                            icon="DELETE_OUTLINE"),
        ], t)
        self._reply_fields.append(field)
        return row

    def _add_reply(self, e=None) -> None:
        if self._reply_box is None:
            return
        self._reply_box.controls.append(self._reply_row())
        self._refresh_mode()
        self._safe_update(self._reply_box)

    def _remove_reply(self, field) -> None:
        if self._reply_box is None or len(self._reply_fields) <= 1:
            self.app.toast("至少留一个回填文件输入框")
            return
        self._reply_fields = [item for item in self._reply_fields if item is not field]
        self._reply_box.controls = [row for row in self._reply_box.controls
                                    if field not in getattr(row, "controls", [])]
        self._refresh_mode()
        self._safe_update(self._reply_box)

    def _auto_discover(self) -> None:
        out = self.page.field("single_out")
        source = self.page.field("single_source")
        stage = AI.discover_stage(out, source=source)
        if stage is None:
            self.app.toast("没找到暂存目录：先运行第一段")
            self._set_status("没找到暂存目录：先跑第一段，或手动填写。")
        else:
            self._fill_stage(stage, user=False)
            self._show_stage(stage)
            self.app.toast(f"已找到暂存目录：{stage.stem}")
        self._refresh_mode()

    # ── 运行编排 ───────────────────────────────────────────────────────
    def _stage_text(self) -> str:
        return (self._stage_field.value or "").strip() if self._stage_field is not None else ""

    def _fill_stage(self, stage, *, user: bool) -> None:
        if self._stage_field is None:
            return
        self._stage_field.value = stage.stage_dir
        C.sync_clearable(self._stage_field)     # m03131：程序化回填后显示框内 ✕
        self._safe_update(self._stage_field)
        if user:
            self._stage_user = True

    def _ensure_stage(self) -> None:
        if self._stage_text():
            return
        try:
            out = self.page.field("single_out")
            source = self.page.field("single_source")
        except (AttributeError, IndexError):
            return
        stage = AI.discover_stage(out, source=source)
        if stage is not None:
            self._fill_stage(stage, user=False)
            self._show_stage(stage)

    def _refresh_mode(self) -> None:
        cannot = ""
        mode = AI.MODE_PLAIN
        if self._mode_ctl is None:
            return
        if self._coop:
            self._ensure_stage()
        try:
            mode = AI.plan_mode(direct=self._direct, coop=self._coop,
                                replies=self._reply_values(), stage=self._stage_text())
            text = {
                AI.MODE_PLAIN: "本次运行：普通初排（不碰 AI）",
                AI.MODE_PH1: "本次运行：协同第一段（出任务书 · 尚未交付 · 零上传）",
                AI.MODE_PH2: "本次运行：协同第二段（导入回填 · "
                             + ("应用低置信建议" if self._apply else "低置信建议只记录")
                             + (" · 文献不并回" if self._coop_no_ai_merge else " · 文献默认并回")
                             + "）",
                AI.MODE_DIRECT: "本次运行：AI 核实（直连 API · 会产生费用）",
            }[mode]
            if mode == AI.MODE_PH2 and (self._split or self._slice_value().strip()):
                text += "（三卷/分片只作用于第一段：第二段不生效）"
        except ValueError as exc:
            mode = AI.MODE_PLAIN
            text = "失败 · " + str(exc)
            cannot = "error"
        self._last_mode = mode
        self._mode_ctl.value = text
        self._mode_ctl.color = self.t.palette.error if cannot else self.t.palette.accent
        self._safe_update(self._mode_ctl)

    def _reply_values(self) -> list[str]:
        return AI.reply_paths([field.value for field in self._reply_fields])

    def build_call(self, **convert_kwargs) -> EB.EngineCall:
        """页面「运行」按钮的最终命令：普通 / 第一段 / 第二段 / 直连。"""
        ai = AI.from_store(self.app.store)
        self._ensure_stage()
        replies = self._reply_values()
        stage = self._stage_text()
        mode = AI.plan_mode(direct=self._direct, coop=self._coop, replies=replies, stage=stage)
        # P03：分片条数只作用于第一段；非法值就地中文提示并抛错——pages 的
        # _on_run 捕获 ValueError → toast，引擎不启动；此处早于 _lines=[]，
        # 因此上一轮日志不会被清（CONTRACT-P03 §4/§6）。
        slice_size = 0
        if mode == AI.MODE_PH1:
            slice_size = self._validate_slice(raise_error=True)
        self._last_mode = mode
        self._lines = []
        if mode == AI.MODE_PLAIN:
            return EB.convert_call(**convert_kwargs)
        channel = AI.channel_state(ai)
        if not channel["enabled"]:
            raise ValueError("AI 总开关关着：先到「设置 → AI」打开。")
        source = str(convert_kwargs.pop("source") or "")
        out = str(convert_kwargs.pop("out") or "")
        if mode == AI.MODE_PH1:
            fulltext = AI.fulltext_mode(self._fulltext, self._scope)
            stage_arg = stage if self._stage_user else ""
            return EB.coop_ph1_call(source=source, out=out, fulltext=fulltext,
                                    stage=stage_arg, split=self._split,
                                    slice_size=slice_size, **convert_kwargs)
        if mode == AI.MODE_PH2:
            return EB.coop_ph2_call(source=source, out=out, replies=replies,
                                    stage=stage, apply=self._apply,
                                    no_ai_merge=self._coop_no_ai_merge,
                                    **convert_kwargs)
        if not channel["direct"]:
            raise ValueError("直连核实未配置 API Key：请先到「设置 → AI」填好")
        return EB.ai_verify_call(source=source, out=out, ai=ai,
                                 no_ai_merge=self._no_ai_merge, **convert_kwargs)

    def api_env(self) -> dict:
        """直连才把 Key 经环境变量交给引擎；协同两段一律不传。"""
        if self._last_mode != AI.MODE_DIRECT:
            return {}
        return EB.ai_settings_env(AI.from_store(self.app.store))

    def on_line(self, line: str) -> None:
        self._lines.append(str(line or ""))
        if len(self._lines) > 600:
            del self._lines[:200]

    def reset_run(self) -> None:
        """每次点「运行」前清空上一轮的日志缓冲。"""
        self._lines = []

    def budget_notice(self) -> str:
        return AI.budget_notice(self._lines)

    def after_run(self, call, code: int) -> None:
        mode = self._last_mode
        out = self.page.field("single_out")
        source = self.page.field("single_source")
        if mode == AI.MODE_PH1:
            stage = AI.resolve_stage("", out_root=out, source=source)
            if code == 0:
                if stage is not None:
                    self._fill_stage(stage, user=False)
                    self._show_stage(stage)
                    text = ("第一段完成（未交付）：把任务书交给 chat 模型核实，回填后跑第二段。")
                    if stage.fulltext_text:
                        text += " " + stage.fulltext_text
                    self._set_summary(text, "warn")
                else:
                    self._set_summary("第一段结束，但没找到暂存目录：看日志「暂存目录」。", "warn")
            else:
                reason = "已取消" if code < 0 else f"退出码 {code}"
                self._set_summary(
                    f"第一段未完成（{reason}）：暂存目录里的中间产物不会进最终目录；"
                    "看日志，修正后重跑第一段。", "error")
        elif mode == AI.MODE_PH2:
            stage = AI.resolve_stage(self._stage_text(), out_root=out, source=source)
            if stage is not None:
                self._show_stage(stage)
            if code == 0:
                if stage is None:
                    # 第二段成功交付后引擎会清理暂存目录，state 随之消失；
                    # 身份不可得时只原文展示本次日志的交付收尾行（不解析自然语言）。
                    self._show_no_stage()
                text = "第二段结束："
                if stage is not None:
                    text += stage.summary["text"] + " · "
                text += "技术交付完成；业务成品（题名/版式/页数/公式）请打开 PDF 人工核对。"
                self._set_summary(text, "ok")
            else:
                reason = "已取消" if code < 0 else f"退出码 {code}"
                where = f"（{stage.stage_dir}）" if stage is not None else ""
                self._set_summary(
                    f"第二段未完成（{reason}）：最终交付目录未写；暂存目录与备份已保留{where}，"
                    "修好回填后可重跑第二段。", "error")
        elif mode == AI.MODE_DIRECT:
            notice = self.budget_notice()
            if notice:
                self._set_summary(notice, "error")
            elif code == 0:
                self._set_summary("AI 核实完成：核实报告已写进产物目录。", "ok")
            else:
                self._set_summary("AI 核实未完成：看日志（预算、网络或 Key）。", "error")
        self._refresh_mode()
        self._safe_update(self._summary_ctl)

    # ── 显示小工具 ─────────────────────────────────────────────────────
    def _sync_feedback(self, *controls) -> None:
        """状态/摘要都空时收起整段：空 Text 带 max_lines 在 1.0.5 仍按行数占高。"""
        if self._feedback is None:
            return
        status = self._status_ctl.value if self._status_ctl is not None else ""
        summary = self._summary_ctl.value if self._summary_ctl is not None else ""
        hint = self._slice_hint.value if self._slice_hint is not None else ""
        self._feedback.visible = bool(str(status or "").strip()
                                      or str(summary or "").strip()
                                      or str(hint or "").strip())
        self._safe_update(self._feedback, *controls)

    def _set_status(self, text: str) -> None:
        if self._status_ctl is not None:
            value = str(text or "")
            self._status_ctl.value = value
            self._status_ctl.visible = bool(value)
            self._sync_feedback(self._status_ctl)

    def _set_summary(self, text: str, tone: str = "info") -> None:
        if self._summary_ctl is None:
            return
        colors = {
            "ok": self.t.palette.success,
            "warn": self.t.palette.warn,
            "error": self.t.palette.error,
            "info": self.t.palette.text_muted,
        }
        value = str(text or "")
        self._summary_ctl.value = value
        self._summary_ctl.visible = bool(value)
        self._summary_ctl.color = colors.get(tone, self.t.palette.text_muted)
        self._sync_feedback(self._summary_ctl)

    def _show_stage(self, stage) -> None:
        """协同状态区：身份 / 任务书 / 回填检查 / 下一步 / 采用范围（只做展示）。

        全部内容来自引擎状态与本次运行日志；面板不判断回填有效性、不猜身份。
        """
        mode = self._last_mode
        replies = self._reply_values()
        lines = [
            "【当前阶段与身份】", *W.identity_lines(stage),
            "", "【任务书】", *W.taskbook_lines(stage),
            "", "【回填检查】", *W.reply_check_lines(stage, replies, self._lines),
            "", "【下一步】", *W.next_step_lines(stage, mode, replies),
            "", "【采用范围（三分开）】", *W.adoption_lines(stage),
            "", W.COPY_PATH_NOTICE, W.CHARS_NOTICE, W.LIMITS_NOTICE,
        ]
        self._set_status("\n".join(lines))

    def _show_no_stage(self) -> None:
        """暂存状态缺失（多为第二段成功交付后引擎清理）：原文保留交付收尾日志。"""
        self._set_status("\n".join(W.missing_stage_lines(self._lines)))

    def _safe_update(self, *controls) -> None:
        for control in controls:
            if control is None:
                continue
            try:
                control.update()
            except Exception:  # noqa: BLE001 - 未挂载/已销毁都无害
                pass

    def refresh_running(self) -> None:
        running = self.app.running
        for button in self._buttons:
            try:
                button.disabled = running
            except Exception:  # noqa: BLE001
                pass


class AiSettings:
    """设置页「AI」卡：总开关 / Key / 连接参数 / 预算。"""

    def __init__(self, page) -> None:  # page: SettingsPage
        self.page = page
        self.app = page.app
        self.t = page.t
        self._ai = AI.from_store(self.app.store)
        self._protocol_row: ft.Row | None = None
        self._key_label: ft.Text | None = None
        self._enabled_row = None

    def build(self) -> ft.Control:
        t, p = self.t, self.t.palette
        ai = self._ai
        self._key_label = C.text(AI.mask_key(ai["key"]), t, "caption", p.text_faint)
        key_row = ft.Row(spacing=t.sp("1"), vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[
            C.text("API Key", t, "small", p.text_muted),
            C.text_field(t, value=ai["key"], password=True, can_reveal_password=True,
                         expand=True,
                         hint_text="只存本机设置，不进日志",
                         on_change=self._on_key_typing, on_blur=self._on_key_commit),
            C.text_button("清除", lambda e: self._clear_key(), t,
                          height=t.control_h()),
        ])
        self._protocol_row = ft.Row(spacing=t.sp("1"), controls=self._protocol_controls())
        enabled = C.option_row("AI 功能总开关", "关 = 所有 AI 入口隐藏、零调用", t,
                               icon="POWER_SETTINGS_NEW", checked=ai["enabled"],
                               on_change=self._on_enabled)
        self._enabled_row = enabled
        rows = [
            enabled,
            C.option_row("AI 辅助编译修复", "仅限初排本地修复未成功后的逐稿确认", t,
                         icon="BUILD_OUTLINED", checked=ai["compile_fix_enabled"],
                         on_change=lambda e: self._save({"compile_fix_enabled": e.control.value is True})),
            key_row,
            self._key_label,
            self._text_row("base", "接口地址", ai["base"]),
            self._text_row("model", "模型", ai["model"]),
            self._protocol_row,
            C.option_row("思考模式", "关 = 显式 SLCN_LLM_THINKING=0（抽取任务更快更省）", t,
                         icon="PSYCHOLOGY_OUTLINED", checked=ai["thinking"],
                         on_change=lambda e: self._save({"thinking": bool(e.control.value)})),
            self._budget_row("article_budget_tokens", "单篇预算 tokens", ai),
            self._budget_row("batch_budget_tokens", "批量预算 tokens", ai),
            C.text("预算在发请求前检查：超限即退出（退出码 2），不会发起请求。",
                   t, "caption", p.text_faint),
        ]
        return C.card(ft.Column(spacing=t.sp("2"), controls=[
            C.section_title("AI", t, note="默认关；密钥只在本机"),
            *rows,
        ]), t)

    def _text_row(self, key: str, label: str, value: str) -> ft.Row:
        t, p = self.t, self.t.palette
        field = C.text_field(t, value=str(value or ""), expand=True,
                             on_blur=lambda e, k=key: self._save({k: e.control.value}))
        return ft.Row(spacing=t.sp("1"), controls=[
            C.text(label, t, "small", p.text_muted),
            field,
        ])

    def _budget_row(self, key: str, label: str, ai: dict) -> ft.Row:
        t, p = self.t, self.t.palette
        field = C.text_field(t, value=str(ai.get(key, 0)), width=130,
                             on_blur=lambda e, k=key: self._save_budget(k, e))
        return ft.Row(spacing=t.sp("1"), controls=[
            C.text(label, t, "small", p.text_muted),
            ft.Container(expand=True),
            field,
            C.text("tokens", t, "caption", p.text_faint),
        ])

    def _save(self, patch: dict) -> None:
        self._ai = AI.save(self.app.store, patch)
        self.app.persist()

    def _save_budget(self, key: str, e) -> None:
        try:
            value = AI.parse_budget(e.control.value, label="预算")
        except ValueError as exc:
            self.app.toast(str(exc))
            e.control.value = str(self._ai.get(key, 0))
            try:
                e.control.update()
            except Exception:  # noqa: BLE001
                pass
            return
        self._save({key: value})

    @staticmethod
    def _event_text(e) -> str:
        """取事件对应的控件文本：Flet 1.0.5 的 on_change/on_blur 传 Event。

        取值顺序 `e.control.value` → `e.data` → 直接传进来的 str（老测试/脚本）；
        `control` 未挂载（None）时退回事件自带 data，绝不 str(Event) 落库。
        返回值一律 strip：Key 首尾空白永远不落盘。
        """
        if isinstance(e, str):
            return e.strip()
        control = getattr(e, "control", None)
        raw = getattr(control, "value", None)
        if raw is None:
            raw = getattr(e, "data", None)
        return str(raw or "").strip()

    def _on_key_typing(self, e) -> None:
        # Flet 传 Event，必须取 e.control.value；只进内存（不落盘），等 on_blur/「立即保存」再写文件。
        value = self._event_text(e)
        self.app.store.set("ai.key", value)
        # B-400：ai.key 是用户设置，输入即让设置页「立即保存」变可用（无需等失焦）。
        pages = getattr(self.app, "pages", None)
        settings_page = pages.get("settings") if isinstance(pages, dict) else None
        refresh = getattr(settings_page, "_refresh_dirty_status", None)
        if callable(refresh):
            try:
                refresh()
            except Exception:  # noqa: BLE001 页面未挂载时不影响输入
                pass
        if self._key_label is not None:
            self._key_label.value = AI.mask_key(value)
            self._safe_update(self._key_label)

    def _on_key_commit(self, e) -> None:
        value = self._event_text(e)
        self._save({"key": value})
        self.app.mark("ai_key_set", key_set=bool(value))

    def _clear_key(self) -> None:
        self._save({"key": ""})
        if self._key_label is not None:
            self._key_label.value = AI.mask_key("")
            self._safe_update(self._key_label)
        self.app.toast("已清除本机保存的 API Key")
        self.app.mark("ai_key_cleared")

    def _protocol_controls(self) -> list[ft.Control]:
        t = self.t
        return [
            C.text("协议", t, "small", t.palette.text_muted),
            C.chip("chat", t, active=self._ai.get("protocol") == "chat",
                   on_click=lambda e: self._set_protocol("chat")),
            C.chip("responses", t, active=self._ai.get("protocol") == "responses",
                   on_click=lambda e: self._set_protocol("responses")),
        ]

    def _set_protocol(self, protocol: str) -> None:
        self._save({"protocol": protocol})
        if self._protocol_row is not None:
            self._protocol_row.controls = self._protocol_controls()
            self._safe_update(self._protocol_row)

    def _on_enabled(self, e) -> None:
        enabled = bool(e.control.value)
        self._save({"enabled": enabled})
        self.app.mark("ai_master", enabled=enabled)
        connection = getattr(self.page, "connection_slot", None)
        if connection is not None:
            connection.content = None
            self._safe_update(connection)
        refresh_status = getattr(self.page, "refresh_status_rows", None)
        if callable(refresh_status):
            refresh_status()
        self.app.toast("AI 功能已" + ("开启" if enabled else "关闭（所有 AI 入口隐藏，零调用）"))

    def _safe_update(self, *controls) -> None:
        for control in controls:
            if control is None:
                continue
            try:
                control.update()
            except Exception:  # noqa: BLE001
                pass
