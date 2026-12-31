"""检查行的源稿字段编辑器；字段、安全写回、备份及恢复均由引擎负责。"""
from __future__ import annotations

import asyncio

import flet as ft

from services import engine_bridge as EB
from ui import components as C


def edit(owner, article: dict) -> None:
    _launch(owner, article, opening=False)


def open_tex(owner, article: dict) -> None:
    _launch(owner, article, opening=True)


def _launch(owner, article: dict, *, opening: bool) -> None:
    active = getattr(owner, "_issue_fields_editor", None)
    if active is not None and not active.closed:
        owner.app.toast("请先完成或关闭当前稿件信息编辑。")
        return
    editor = SourceEditor(owner, article)
    owner._issue_fields_editor = editor
    owner.page.run_task(editor.load, opening)


class SourceEditor:
    def __init__(self, owner, article: dict) -> None:
        self.owner = owner
        self.article = article
        self.issue = str(owner.field("issue_dir") or "")
        self.folder = str(article.get("source_folder") or "")
        self.expected_sha = str(article.get("source_sha256") or "")
        self.payload = owner._info_payload
        self.report = owner._info_report
        self.selected_report = owner.field("toc_report")
        self.sha = ""
        self.closed = False
        self.busy = False
        self.dialog = None
        self.fields: dict[str, ft.TextField] = {}
        self.sections: dict[str, C.CollapsibleSection] = {}
        self.original: dict[str, str] = {}
        self.data: dict = {}
        self.pending: dict | None = None
        self.message = C.text("", owner.t, "small", owner.t.palette.warn,
                              selectable=True)

    def current(self) -> bool:
        return (not self.closed
                and getattr(self.owner, "_issue_fields_editor", None) is self
                and str(self.owner.field("issue_dir") or "") == self.issue
                and self.owner._info_payload is self.payload
                and self.owner._info_report == self.report
                and self.owner.field("toc_report") == self.selected_report
                and getattr(self.owner, "_info_state", "") != "running"
                and not self.owner.app.running)

    def _valid(self) -> bool:
        if self.current():
            return True
        self.owner.app.toast("期目录或检查报告已变化，请从当前检查结果重新打开。")
        self.close()
        return False

    def _update(self) -> None:
        if self.dialog is not None:
            self.owner._safe_update(self.dialog)

    def _error(self, text: str) -> None:
        if self.dialog is None:
            self.owner.app.toast(text)
        else:
            self.message.value = text
            self._update()

    async def _request(self, request: dict) -> dict:
        result = await asyncio.to_thread(
            EB.issue_fields, self.issue, request,
            notes=getattr(self.owner.app, "notes_repo", ""))
        if not isinstance(result, dict) or not result.get("ok"):
            raise ValueError((result.get("error") if isinstance(result, dict) else "")
                             or "稿件信息处理失败，请重新检查后再试。")
        data = result.get("json")
        if not isinstance(data, dict):
            raise ValueError("稿件信息结果无法读取，请重新检查后再试。")
        return data

    def _busy(self, value: bool) -> None:
        self.busy = value
        if self.dialog is not None:
            for action in self.dialog.actions:
                action.disabled = value
            for control in self.fields.values():
                control.disabled = value
            self._update()

    async def load(self, opening: bool = False) -> None:
        if self.busy or not self._valid():
            return
        if not self.issue or not self.folder or (not opening and not self.expected_sha):
            self._error("缺少源稿位置或检查指纹，请重新运行检查。")
            self.close()
            return
        self._busy(True)
        try:
            data = await self._request({"action": "inspect", "folder": self.folder})
            if not self._valid():
                return
            if self.expected_sha and data.get("sha256") != self.expected_sha:
                raise ValueError("源稿已变化，请重新运行检查后编辑。")
            if opening:
                if not data.get("path"):
                    raise ValueError("未找到可打开的 TeX 文件。")
                self.owner.app.open_path(data["path"])
                self.close()
                return
            if not data.get("sha256") or not isinstance(data.get("fields"), list):
                raise ValueError("缺少源稿指纹或字段，无法编辑。")
            self.sha, self.data = data["sha256"], data
            self._form()
        except Exception as exc:
            if self.current():
                self._error(str(exc))
            if self.dialog is None:
                self.close()
        finally:
            self._busy(False)

    def _form(self) -> None:
        self.pending = None
        self.message.value = ""
        controls = []
        if self.data.get("notice"):
            controls.append(C.text(str(self.data["notice"]), self.owner.t, "small",
                                   self.owner.t.palette.warn))
        items = self.data["fields"]
        focus = next((item["key"] for item in items
                      if item.get("editable") and item.get("missing")), None)
        groups: dict[str, list] = {}
        for item in items:
            key = item["key"]
            if key not in self.fields:
                self.original[key] = str(item.get("value") or "")
                kind = item.get("kind", "text")
                helper = []
                if item.get("missing"):
                    helper.append("待处理" if "kind" in item else "待补")
                if not item.get("editable"):
                    helper.append(str(item.get("reason") or "请打开 TeX 核对"))
                elif kind in ("title", "book") and any(c in self.original[key] for c in ("\\", "$")):
                    helper.append(r"保留 TeX 标记；支持 \\、\emph 和行内公式")
                elif kind == "affiliation":
                    helper.append("每行一个单位")
                elif kind == "email" and item.get("missing"):
                    helper.append("纯文本")
                self.fields[key] = C.text_field(self.owner.t,
                    label=str(item.get("label") or key), value=self.original[key],
                    multiline=True, min_lines=1, max_lines=5,
                    read_only=not bool(item.get("editable")),
                    helper="；".join(helper) or None)
            self.fields[key].autofocus = key == focus
            group = str(item.get("group") or "其他稿件信息")
            groups.setdefault(group, []).append(item)
        previous = self.sections
        self.sections = {}
        # 分组、字段顺序均来自引擎；不在界面推断作者或解析 TeX。
        for group, members in groups.items():
            body = ft.Column(controls=[self.fields[item["key"]] for item in members],
                             tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
            if group == "题名":
                controls.append(body)
                continue
            pending = any(item.get("missing") for item in members)
            section = C.CollapsibleSection(
                self.owner.t, title=group, content=body,
                expanded=(pending or any(item["key"] == focus for item in members)
                          or (previous[group].expanded if group in previous
                              else group == "第一作者")),
                note="待处理" if pending else None)
            self.sections[group] = section
            controls.append(section.root)
        controls.append(self.message)
        actions = [C.text_button("取消", self._cancel_click, self.owner.t)]
        if self.data.get("canRestore"):
            actions.append(C.text_button("恢复上次修改", self._restore_click, self.owner.t))
        actions.append(C.primary_button("对比修改", self._preview_click, self.owner.t))
        self._show("编辑稿件信息", controls, actions)

    def _show(self, title: str, controls: list, actions: list) -> None:
        content = ft.Container(width=self.owner.t.px(560), content=ft.Column(
            controls=controls, tight=True,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH))
        if self.dialog is None:
            self.dialog = ft.AlertDialog(
                modal=True, scrollable=True, title=C.text(title, self.owner.t, "h2"), content=content, actions=actions,
                on_dismiss=self._dismissed)
            C.show_dialog(self.owner.page, self.dialog)
        else:
            self.dialog.title = C.text(title, self.owner.t, "h2")
            self.dialog.content = content
            self.dialog.actions = actions
            self._update()

    def _preview_click(self, e=None) -> None:
        self.owner.page.run_task(self.preview, False)

    def _restore_click(self, e=None) -> None:
        self.owner.page.run_task(self.preview, True)

    def _save_click(self, e=None) -> None:
        self.owner.page.run_task(self.save)

    def _cancel_click(self, e=None) -> None:
        if not self.busy:
            self.close()

    def _back_click(self, e=None) -> None:
        if not self.busy and self._valid():
            self._form()

    async def preview(self, restoring: bool = False) -> None:
        if self.busy or not self._valid():
            return
        request = {"action": "restorePreview" if restoring else "preview",
                   "folder": self.folder, "sha256": self.sha}
        if not restoring:
            request["changes"] = {
                item["key"]: (self.fields[item["key"]].value or "")
                for item in self.data["fields"] if item.get("editable")
                and (self.fields[item["key"]].value or "") != self.original[item["key"]]}
            if not request["changes"]:
                self._error("尚未修改稿件信息。")
                return
        self._busy(True)
        self.pending = None
        try:
            result = await self._request(request)
            if not self._valid():
                return
            if not result.get("confirmation") or not isinstance(result.get("diff"), list):
                raise ValueError("未收到有效的修改对比，请重新预览。")
            if not result["diff"]:
                self._error("没有需要保存的修改。")
                return
            self.pending = dict(request, action="restore" if restoring else "apply",
                                confirmation=result["confirmation"])
            self.message.value = ""
            controls = [C.text(f"{self.folder} · 确认后先备份，再写入 TeX。", self.owner.t, "small")]
            for item in result["diff"]:
                controls.extend([
                    C.text(str(item.get("label") or "字段"), self.owner.t, "small"),
                    C.text(f"修改前：{item.get('before') or '（空）'}", self.owner.t,
                           "small", selectable=True),
                    C.text(f"修改后：{item.get('after') or '（空）'}", self.owner.t,
                           "small", selectable=True), C.hairline(self.owner.t)])
            controls.append(self.message)
            self._show("确认恢复上次修改" if restoring else "确认稿件信息修改", controls, [
                C.text_button("取消", self._cancel_click, self.owner.t),
                C.text_button("返回编辑", self._back_click, self.owner.t),
                C.primary_button("确认恢复" if restoring else "保存到稿件",
                                 self._save_click, self.owner.t)])
        except Exception as exc:
            if self.current():
                self._error(str(exc))
        finally:
            self._busy(False)

    async def save(self) -> None:
        if self.busy or not self._valid() or self.pending is None:
            return
        request, self.pending = self.pending, None  # 一份确认只能消费一次。
        self._busy(True)
        try:
            await self._request(request)
            if not self._valid():
                return
            self.close()
            self.owner.app.toast("稿件已保存，请重新编译；正在重新检查稿件信息。")
            self.owner._on_source_saved()
        except Exception as exc:
            if self.current():
                self._error(str(exc) + " 请返回编辑，重新对比后保存。")
        finally:
            self._busy(False)

    def _dismissed(self, e=None) -> None:
        self.closed = True
        self.pending = None
        if self.dialog is not None and self.dialog in C._open_dialogs:
            C._open_dialogs.remove(self.dialog)

    def close(self, e=None) -> None:
        if self.closed:
            return
        self.closed = True
        self.pending = None
        # 只关闭自己的顶层对话框，过期异步结果不得关掉后来打开的窗口。
        if self.dialog is not None and C._open_dialogs and C._open_dialogs[-1] is self.dialog:
            C.dismiss_top_dialog(self.owner.page)
        elif self.dialog is not None and self.dialog in C._open_dialogs:
            C._open_dialogs.remove(self.dialog)
