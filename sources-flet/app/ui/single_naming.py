"""初排表单的稿件归属与引擎命名预估。"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

import flet as ft

from services.convert_result import preview_naming
from ui import components as C

NAMING_KEYS = ('convert_author', 'convert_name')
_DRAFT_KEYS = (*NAMING_KEYS, 'convert_pages', 'convert_received', 'convert_grants',
               'convert_bib', 'convert_refs')


def _identity(value):
    path = str(value or '').strip()
    return os.path.normcase(os.path.abspath(path)) if path else ''


def _complete_source(value):
    """只判断路径是否已写到支持的文件后缀，不要求文件存在。"""
    path = str(value or '').strip()
    return not path.endswith(('/', '\\')) and Path(path).suffix.lower() in ('.tex', '.docx')


class SingleNaming:
    def _init_naming(self):
        self._naming_seq = 0
        self._source_seq = 0
        self._previous_draft = None
        self._unbound_article_draft = None  # 仅本次无源稿时主动选择的类型/书目，不代表旧设置
        self._estimate_lock = asyncio.Lock()
        store = self.app.store
        source = store.get('form.convert_source', store.get('recent.single_source', ''))
        self._draft_source = _identity(source) if _complete_source(source) else ''
        self._source_input = self._draft_source
        self._unbound_legacy = not self._draft_source and any(
            store.get('form.' + k) for k in (*_DRAFT_KEYS, 'convert_lang', 'convert_editor',
                                            'metadata_draft', 'convert_review_book_title'))
        self._unbound_legacy |= not self._draft_source and self._article_type() != 'original'

    def _build_naming(self):
        t = self.t
        self._name_status = C.text('', t, 'small', selectable=True)
        self._directory_text = C.text('', t, 'caption', t.palette.text_muted, selectable=True)
        self._ai_name_status = C.text('', t, 'small', selectable=True)
        self._name_edit = C.text_button('修改命名', self._toggle_naming, t)
        self._name_reset = C.text_button('恢复自动命名', self._restore_auto, t)
        self._name_editor = ft.Column(visible=False, spacing=t.sp('1'), controls=[
            ft.Row(controls=[
                ft.Container(expand=True, content=self._adv_input('convert_author', '命名用作者', '留空使用第一作者')),
                ft.Container(expand=True, content=self._adv_input('convert_name', '输出名称', '如 Lei_Li')),
            ]),
            C.text('输出名称优先，须以英文字母开头，只含字母、数字和下划线。两项都不改正文署名。',
                   t, 'caption', t.palette.text_muted),
        ])
        self._name_box = ft.Column(spacing=t.sp('1'), controls=[
            ft.Row(wrap=True, spacing=t.sp('1'), controls=[self._name_status, self._name_edit, self._name_reset]),
            self._directory_text, self._name_editor,
        ])
        return self._name_box

    def _toggle_naming(self, e=None):
        self._name_editor.visible = not self._name_editor.visible
        self._name_edit.content = '收起命名' if self._name_editor.visible else '修改命名'
        self._safe_update(self._name_box)

    def _restore_auto(self, e=None):
        for key in NAMING_KEYS:
            self._reset_adv_value(key)
        if self._name_editor.visible:
            self._toggle_naming()
        self._refresh_naming()

    def on_show(self):
        self._refresh_naming()

    def set_field(self, recent_key, value):
        super().set_field(recent_key, value)
        if recent_key in ('single_source', 'single_out', *NAMING_KEYS):
            self._refresh_naming()

    def _picked_path(self, value):
        if value:
            self._refresh_naming()
            self.app.persist()

    def _switch_draft(self, source):
        key = _identity(source)
        if key == self._source_input:
            return
        self._source_input = key
        self._source_seq += 1
        old = self._draft_source
        store = self.app.store
        panel = self._meta_panel
        panel.invalidate_preview()
        self._review_book_source = ''
        self._review_book_field.value = self._review_book_override()
        C.sync_clearable(self._review_book_field)
        self._sync_article_fields()
        self._result.reset()
        self._sync_artifact_actions('')
        self._plain_compile_failed = False
        self._sync_plain_compile_fix()
        if key == old or (not old and key and not _complete_source(source)):
            # 首次绑定前的 /、/t 等只是正在编辑的路径；使旧预览失效，
            # 但不消耗主动选择、不切换草稿，也不把输入片段写成稿件归属。
            return
        self._draft_source = key
        store.set('form.convert_source', key)
        previous = self._previous_draft
        restoring = previous and key == previous[0]
        article_choice = self._unbound_article_draft if not old and key else None
        self._unbound_article_draft = None
        if not old and not restoring and not self._unbound_legacy:
            return  # 在首次选择源稿之前也可以填写本稿信息
        # 无来源的旧设置只在清空路径时恢复，不能随下一次选稿自动带入。
        self._unbound_legacy = bool(restoring and not key)
        values = {k: self.field(k) for k in _DRAFT_KEYS}
        lang = store.get('form.convert_lang', '')
        editor = store.get('form.convert_editor', '')
        article = dict(article_type=self._article_type(), review_book_title=self._review_book_override())
        has_data = (any(values.values()) or lang or editor or panel.form.has_any_value()
                    or article['article_type'] != 'original' or article['review_book_title'])
        if has_data:
            # 仅保留上一份非空草稿，改路径时删错一个字符再改回仍可恢复。
            self._previous_draft = (old, values, lang, editor, panel.form.state(), article)
        elif restoring:
            self._previous_draft = None
        if has_data or restoring:
            for k in _DRAFT_KEYS:
                self._reset_adv_value(k)
                if restoring and previous[1][k]:
                    super().set_field(k, previous[1][k])
                    store.set('form.' + k, previous[1][k])
            self._reset_lang_value(previous[2] if restoring else '')
            self._reset_editor_value(previous[3] if restoring else '')
            panel.replace_draft(previous[4] if restoring else {})
            self._replace_article_draft(previous[5] if restoring else article_choice)
            if restoring:
                self.app.toast('已恢复这篇稿件的填写内容' if key else '已恢复未绑定源稿的旧草稿')
            elif old:
                self.app.toast('已切换源稿，上一稿的填写内容已收起')
            else:
                self.app.toast('旧草稿没有源稿路径，已暂存。清空源稿路径可查看。')
        else:
            panel.invalidate_preview()
        if store.get('options.convert_force', False):
            store.set('options.convert_force', False)
            self._force_check.value = False
            self._safe_update(self._force_check)

    def _naming_inputs(self):
        return (*tuple(self.field(k) for k in ('single_source', 'single_out', *NAMING_KEYS)),
                self._article_type())

    def _display_naming(self, title, detail='', warn=False):
        self._name_status.value = self._ai_name_status.value = title
        self._name_status.color = self._ai_name_status.color = self.t.palette.warn if warn else self.t.palette.text
        self._directory_text.value = detail
        self._directory_text.visible = bool(detail)
        self._ai_name_status.tooltip = detail
        self._safe_update(self._name_status, self._directory_text, self._name_reset, self._ai_name_status)

    def _refresh_naming(self, e=None, *, schedule=True):
        if not hasattr(self, '_name_box'):
            return
        self._naming_seq += 1
        self._switch_draft(self.field('single_source'))
        snapshot = self._naming_inputs()
        source, out, author, name, article_type = snapshot
        self._name_reset.visible = bool(name or author)
        mode = f'手动指定 · {name}' if name else f'命名用作者 · {author}' if author else '按第一作者自动命名'
        if not (source and out and schedule):
            self._display_naming(mode)
            return
        self._display_naming(mode, '正在预估输出文件夹…')
        self.page.run_task(self._estimate_name, self._naming_seq, snapshot)

    async def _estimate_name(self, seq, snapshot):
        await asyncio.sleep(0.35)
        if seq != self._naming_seq:
            return
        path = Path(snapshot[0])
        if path.suffix.lower() not in ('.tex', '.docx') or not await asyncio.to_thread(path.is_file):
            if seq == self._naming_seq:
                self._display_naming(self._name_status.value, '请选择可读取的 .tex 或 .docx 源稿。', True)
            return
        async with self._estimate_lock:
            if seq != self._naming_seq:
                return
            result = await preview_naming(*snapshot)
        if seq == self._naming_seq and snapshot == self._naming_inputs():
            title = result.title
            if result.level == 'warn' and self._name_reset.visible and not title.startswith('预计'):
                title += ' · ' + (snapshot[3] or snapshot[2])
            self._display_naming(title, result.detail, result.level == 'warn')
