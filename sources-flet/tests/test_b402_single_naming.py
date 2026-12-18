"""从真实初排表单验证不同来稿的命名、预览及附件隔离。"""
import asyncio
from types import SimpleNamespace

import pytest

from test_b116_single_function import _App
from ui import pages, single_naming
from ui.metadata_form import preview_view
from services.convert_result import Result


def build(source='one/source.tex', **draft):
    app = _App()
    app.store.set_recent('single_source', source)
    app.store.set_recent('single_out', 'issue')
    app.store.set('form', draft)
    page = pages.SinglePage(app)
    page.ensure_built()
    return page


def change(page, key, value):
    field = page.fields[key][0]
    field.value = value
    field.on_change(SimpleNamespace(control=field))


def edit_book(page, value):
    field = page._review_book_field
    field.value = value
    field.on_change(SimpleNamespace(control=field))


def show_book(page, tmp_path, value):
    import json
    path = tmp_path / 'preview.json'
    path.write_text(json.dumps({'rows': [], 'review_book_title': value}), encoding='utf-8')
    assert page._show_metadata_preview(str(path))


@pytest.mark.parametrize('kind,label', [('original', '文章'), ('interview', '访谈'), ('bookreview', '书评')])
def test_article_type_is_visible_in_main_inputs_and_shared_by_all_calls(kind, label):
    from test_b114_polish import _walk

    page = build()
    assert page._article_type() == 'original'
    page._article_box._choose(kind, label)
    assert page._article_box in list(_walk(page._convert_inputs))
    assert page._article_box._value_text.value == label
    assert page._review_book_box.visible == (kind == 'bookreview')
    assert page._review_book_field.multiline and page._review_book_field.min_lines >= 2
    for call in (page._build_call(), page._build_call('/tmp/slcn-b404/preview.json'),
                 page._build_ai_initial_call(work_dir='/tmp/slcn-b404/work')):
        assert call.argv[call.argv.index('--article-type') + 1] == kind
        assert '--review-book-title' not in call.argv


def test_book_preview_does_not_roundtrip_source_tex_and_never_overwrites_manual(tmp_path):
    page = build(convert_article_type='bookreview')
    source = r'Example, \emph{A \& B}, Press, 2026.'
    show_book(page, tmp_path, source)
    assert page._review_book_field.value == source
    assert page._review_book_hint.value == '来自源稿'
    assert not page._review_book_override()
    assert not page.app.store.get('form.convert_review_book_title')
    assert '--review-book-title' not in page._build_call().argv
    assert not page._meta_panel.form.has_any_value()
    manual = 'Example, A & B.\nExample City: Press, 2026. 200 pp.'
    edit_book(page, manual)
    assert not page._review_book_hint.visible
    assert page._meta_panel._payload is None
    show_book(page, tmp_path, 'Old source value')
    assert page._review_book_field.value == manual
    for call in (page._build_call(), page._build_call('/tmp/slcn-b404/preview.json'),
                 page._build_ai_initial_call(work_dir='/tmp/slcn-b404/work')):
        assert call.argv[call.argv.index('--review-book-title') + 1] == manual
        assert '--metadata-json' not in call.argv
    edit_book(page, '')
    show_book(page, tmp_path, '')
    assert not page._review_book_hint.value
    assert not page._review_book_hint.visible
    assert '--review-book-title' not in page._build_call().argv


@pytest.mark.parametrize('kind,label', [('bookreview', '书评'), ('interview', '访谈')])
@pytest.mark.parametrize('legacy', [False, True, 'same_type'])
@pytest.mark.parametrize('select', ['typed', 'picked'])
def test_explicit_type_before_first_source_survives_without_inheriting_legacy(kind, label, legacy, select):
    import json

    draft = dict(convert_name='Legacy', convert_lang='en',
                 metadata_draft=json.dumps({'authors': [{'name_en': 'Old author'}]}),
                 convert_article_type=kind if legacy == 'same_type' else 'original',
                 convert_review_book_title='Old bibliography') if legacy else {}
    page = build(source='', **draft)
    page._on_article_type(kind, label)
    if kind == 'bookreview':
        assert not page._review_book_field.value  # 主动选择也不继承无主旧书目
        edit_book(page, 'Fresh bibliography')
    if select == 'typed':
        change(page, 'single_source', 'first/source.tex')
    else:
        page.fields['single_source'][0].value = 'first/source.tex'
        page.app.store.set_recent('single_source', 'first/source.tex')
        page._picked_path('first/source.tex')
    assert page._article_type() == kind
    assert page._article_box._value_text.value == label
    assert page._review_book_override() == ('Fresh bibliography' if kind == 'bookreview' else '')
    assert not page.field('convert_name') and not page._meta_panel.form.has_any_value()
    assert not page.app.store.get('form.convert_lang')
    assert page._naming_inputs()[-1] == kind
    change(page, 'single_source', 'second/source.tex')
    assert page._article_type() == 'original'
    assert not page._review_book_field.value and page._meta_panel._payload is None
    change(page, 'single_source', 'first/source.tex')
    assert page._article_type() == kind
    assert page._review_book_override() == ('Fresh bibliography' if kind == 'bookreview' else '')


@pytest.mark.parametrize('kind', ['bookreview', 'interview'])
def test_unselected_legacy_type_is_not_inherited_by_first_source(kind):
    page = build(source='', convert_article_type=kind, convert_review_book_title='Old bibliography')
    change(page, 'single_source', 'first/source.tex')
    assert page._article_type() == 'original'
    assert not page._review_book_field.value and not page._review_book_override()


@pytest.mark.parametrize('kind,label', [('bookreview', '书评'), ('interview', '访谈')])
def test_explicit_type_with_empty_persisted_metadata_and_no_new_book(kind, label):
    import json

    page = build(source='', metadata_draft=json.dumps({'schema_version': 1, 'authors': [{}]}))
    assert page._unbound_legacy and not page._meta_panel.form.has_any_value()
    page._article_box._choose(kind, label)
    change(page, 'single_source', 'first/source.tex')
    assert page._article_type() == kind and not page._review_book_override()
    assert not page._review_book_field.value
    assert not page._meta_panel.form.has_any_value() and page._meta_panel._payload is None


@pytest.mark.parametrize('kind,label', [('bookreview', '书评'), ('interview', '访谈')])
def test_first_source_character_by_character_keeps_explicit_type(kind, label):
    page = build(source='')
    page._article_box._choose(kind, label)
    source = '/tmp/slcn-b404/src/enword/source.docx'
    for length in range(1, len(source) + 1):
        change(page, 'single_source', source[:length])
        assert page._article_type() == kind, source[:length]
        assert page._article_box._value_text.value == label
        assert not page._review_book_override()
        assert not page.app.toasts
        expected = single_naming._identity(source) if length == len(source) else ''
        assert page._draft_source == expected
        assert page.app.store.get('form.convert_source', '') == expected


@pytest.mark.parametrize('kind,label', [('bookreview', '书评'), ('interview', '访谈')])
@pytest.mark.parametrize('finish', ['typed', 'pasted', 'picked'])
@pytest.mark.parametrize('legacy', [False, True])
def test_first_source_partial_edits_bind_only_complete_path_and_keep_new_draft(kind, label, finish, legacy):
    import json

    old = dict(convert_name='Legacy', convert_lang='en', convert_review_book_title='Old book',
               metadata_draft=json.dumps({'authors': [{'name_en': 'Old author'}]})) if legacy else {}
    page = build(source='', **old)
    page._article_box._choose(kind, label)
    if kind == 'bookreview':
        edit_book(page, 'New book')
    # 首次绑定前可逐字输入、删改、清空或改目录；这些不是不同稿件。
    for partial in ['/', '/t', '/tmp/slcn-b404/src/', '/tmp/slcn-b404/sr', '',
                    '/tmp/slcn-b404/another/', '/tmp/slcn-b404/src/enword/source.']:
        before = page._source_seq
        change(page, 'single_source', partial)
        assert page._source_seq > before  # 编辑仍须使旧预览/选择结果失效
        assert page._draft_source == ''
        assert page._article_type() == kind
        assert page._review_book_override() == ('New book' if kind == 'bookreview' else '')
        assert not page.app.toasts and page._previous_draft is None
        page._refresh_naming()
        assert page._source_seq == before + 1  # 仅刷新显示不算另一次输入
    source = '/tmp/slcn-b404/not-created/first.DOCX'
    if finish == 'typed':
        start = '/tmp/slcn-b404/not-created/'
        change(page, 'single_source', start)
        for length in range(len(start) + 1, len(source) + 1):
            change(page, 'single_source', source[:length])
            assert page._article_type() == kind
    elif finish == 'pasted':
        change(page, 'single_source', source)
    else:
        page.fields['single_source'][0].value = source
        page.app.store.set_recent('single_source', source)
        page._picked_path(source)
    assert page._draft_source == single_naming._identity(source)
    assert page._article_type() == kind
    assert page._review_book_override() == ('New book' if kind == 'bookreview' else '')
    assert not page.field('convert_name') and not page._meta_panel.form.has_any_value()
    assert not page.app.store.get('form.convert_lang')
    assert all('已切换源稿' not in message for message in page.app.toasts)
    # 完整路径即绑定，不以存在性为前提；之后换到另一完整稿件必须隔离。
    change(page, 'single_source', '/tmp/slcn-b404/not-created/second.tex')
    assert page._article_type() == 'original' and not page._review_book_field.value
    change(page, 'single_source', source)
    assert page._article_type() == kind
    assert page._review_book_override() == ('New book' if kind == 'bookreview' else '')


def test_partial_first_source_edit_back_still_rejects_stale_preview(tmp_path, monkeypatch):
    import json
    from services import engine_bridge as EB

    page = build(source='')
    page._article_box._choose('bookreview', '书评')
    change(page, 'single_source', '/tmp/slcn-b404/sr')
    preview = tmp_path / 'partial-preview.json'
    preview.write_text(json.dumps({'rows': [], 'review_book_title': 'Old book'}), encoding='utf-8')
    call = page._build_call(str(preview))
    request = page._preview_identity()

    async def run(*args, **kwargs):
        change(page, 'single_source', '/tmp/slcn-b404/src')
        change(page, 'single_source', '/tmp/slcn-b404/sr')
        return 0

    monkeypatch.setattr(EB, 'run_call', run)
    asyncio.run(page._run(call, None, str(preview), request))
    assert page._article_type() == 'bookreview' and page._draft_source == ''
    assert page._meta_panel._payload is None and not page._review_book_field.value
    assert '输入已更改' in page._result.title.value
    assert not preview.exists()


@pytest.mark.parametrize('kind,label', [('bookreview', '书评'), ('interview', '访谈')])
def test_bound_source_partial_replacement_isolates_and_restores_original(kind, label):
    source = '/tmp/slcn-b404/not-created/first.tex'
    page = build(source=source, convert_name='First')
    page._article_box._choose(kind, label)
    if kind == 'bookreview':
        edit_book(page, 'First book')
    page._meta_panel._on_author(0, 'name_en', 'First author')
    page._meta_panel.show_preview({'rows': [{'field': 'author_en', 'value': 'First author'}]})
    page._sync_artifact_actions('old', 'old.tex', 'old.pdf')
    target = '/tmp/slcn-b404/not-created/second.docx'
    for length in range(1, len(target) + 1):
        change(page, 'single_source', target[:length])
        assert page._article_type() == 'original' and not page._review_book_field.value
        assert not page.field('convert_name') and not page._meta_panel.form.has_any_value()
        assert page._meta_panel._payload is None and not page._artifact
    change(page, 'single_source', source)
    assert page._article_type() == kind and page.field('convert_name') == 'First'
    assert page._review_book_override() == ('First book' if kind == 'bookreview' else '')
    assert page._meta_panel.form.authors[0].name_en == 'First author'
    assert page._meta_panel._payload is None and not page._artifact


def test_book_preview_button_is_next_to_full_width_field_and_reuses_guarded_preview(monkeypatch):
    import flet as ft
    from test_b114_polish import _walk

    page = build(convert_article_type='bookreview')
    button = page._review_book_preview
    assert button in list(_walk(page._convert_inputs))
    form = page._review_book_box.controls[0]
    assert button in list(_walk(form.controls[0]))
    assert form.horizontal_alignment == page._review_book_box.horizontal_alignment == ft.CrossAxisAlignment.STRETCH
    assert page._review_book_field.width is None and not page._review_book_field.expand
    assert not page._review_book_hint.visible
    queued = []
    monkeypatch.setattr(page.page, 'run_task', lambda fn, *args: queued.append((fn, args)))
    page.app.running = True
    page.refresh_running()
    assert page._convert_inputs.disabled
    button.on_click(None)
    assert not queued
    page.app.running = False
    page.refresh_running()
    button.on_click(None)
    run, args = queued[-1]
    assert run == page._run and args[3] == page._preview_identity()
    assert '--metadata-preview-out' in args[0].argv


@pytest.mark.parametrize('lang', ['en', 'zh'])
@pytest.mark.parametrize('channel', ['latex', 'word'])
def test_real_engine_book_preview_labels_are_preserved(tmp_path, lang, channel):
    import json
    import os
    from pathlib import Path
    import subprocess
    import sys
    import zipfile
    from xml.sax.saxutils import escape

    title = 'Reasoning with Examples' if lang == 'en' else '规则研究书评'
    author = 'Robin Reed' if lang == 'en' else '示例甲'
    book = 'Alba FOX, A Study of Rules, London: Example Press, 2024'
    affiliation = 'School of Logic, Example University' if lang == 'en' else '示例大学逻辑学系'
    email = 'reviewer@example.org'
    if channel == 'latex':
        source = tmp_path / 'source.tex'
        source.write_text('\n'.join((r'\documentclass{article}',
            r'\newcommand{\mytitle}{' + title + '}',
            r'\newcommand{\myfirstauthor}{' + author + '}',
            r'\newcommand{\myfirstaffiliation}{' + affiliation + '}',
            r'\newcommand{\myfirstemail}{' + email + '}',
            r'\newcommand{\reviewbooktitle}{' + book + '}',
            r'\begin{document}', 'A short synthetic review.', r'\end{document}')), encoding='utf-8')
    else:
        source = tmp_path / 'source.docx'
        xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
               '<w:body>' + ''.join('<w:p><w:r><w:t>' + escape(line) + '</w:t></w:r></w:p>'
                   for line in [title, book, 'A short synthetic review.', author, affiliation, email])
               + '</w:body></w:document>')
        with zipfile.ZipFile(source, 'w') as target:
            target.writestr('word/document.xml', xml)
    original = source.read_bytes()
    preview = tmp_path / 'payload.json'
    delivery = tmp_path / 'delivery'
    empty = tmp_path / 'empty'
    empty.mkdir()
    settings = tmp_path / 'isolated' / 'ui.json'
    settings.parent.mkdir()
    settings.write_text('{}', encoding='utf-8')
    engine = Path(__file__).resolve().parents[2] / 'Engine' / 'convert.py'
    result = subprocess.run([sys.executable, '-B', str(engine), '--source', str(source),
        '--out', str(delivery), '--lang', lang, '--article-type', 'bookreview',
        '--metadata-preview-out', str(preview), '--no-bibdb', '--no-bibdb-apply',
        '--no-ai-merge', '--no-original', '--no-handoff'],
        env=dict(os.environ, SLCN_MANUSCRIPTS=str(empty),
                 SLCN_NOTES=str(empty), P2_SETTINGS=str(settings)),
        capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(preview.read_text(encoding='utf-8'))
    assert len(payload['rows']) == 4 and payload['lang'] == lang
    raw = next(row for row in payload['rows'] if row['field'] == 'author_cn')
    assert raw['label'] == '书评人' and raw['value'] == author
    view = preview_view(payload)
    assert [row['label'] for row in view['rows']] == [row['label'] for row in payload['rows']]
    page = build(source=str(source), convert_article_type='bookreview')
    assert page._show_metadata_preview(str(preview))
    assert page._review_book_field.value == book and not page._review_book_override()
    assert not delivery.exists() and source.read_bytes() == original


def test_book_drafts_are_bound_to_source_and_type_changes_clear_source_preview(tmp_path):
    page = build(convert_article_type='bookreview')
    edit_book(page, 'Manual citation')
    change(page, 'single_source', 'two/source.tex')
    assert page._article_type() == 'original' and not page._review_book_field.value
    assert page._meta_panel._payload is None
    change(page, 'single_source', 'one/source.tex')
    assert page._article_type() == 'bookreview' and page._review_book_override() == 'Manual citation'
    assert page._review_book_field.value == 'Manual citation'
    page._on_article_type('interview', '访谈')
    page._on_article_type('bookreview', '书评')
    assert not page._review_book_field.value and not page._review_book_override()
    show_book(page, tmp_path, 'Source citation')
    change(page, 'single_source', 'three/source.tex')
    change(page, 'single_source', 'one/source.tex')
    assert page._article_type() == 'bookreview' and not page._review_book_field.value
    assert page._meta_panel._payload is None


@pytest.mark.parametrize('changed', ['source', 'type', 'book', 'author', 'type_back', 'book_back'])
def test_late_metadata_preview_cannot_replace_current_inputs(tmp_path, monkeypatch, changed):
    import json
    from services import engine_bridge as EB

    page = build(convert_article_type='bookreview')
    preview = tmp_path / 'preview.json'
    preview.write_text(json.dumps({'rows': [], 'review_book_title': 'Old book'}), encoding='utf-8')
    call = page._build_call(str(preview))

    async def run(*args, **kwargs):
        if changed == 'source':
            change(page, 'single_source', 'new/source.tex')
        elif changed.startswith('type'):
            page._on_article_type('interview', '访谈')
            if changed == 'type_back':
                page._on_article_type('bookreview', '书评')
        elif changed.startswith('book'):
            edit_book(page, 'New manual citation')
            if changed == 'book_back':
                edit_book(page, '')
        else:
            page._meta_panel._on_author(0, 'name_en', 'Manual author')
        return 0

    monkeypatch.setattr(EB, 'run_call', run)
    asyncio.run(page._run(call, None, str(preview)))
    assert page._meta_panel._payload is None
    assert page._review_book_field.value != 'Old book'
    assert '输入已更改' in page._result.title.value
    assert not preview.exists()


def test_type_switch_clears_auto_estimate_and_rejects_inflight_old_author(tmp_path, monkeypatch):
    source = tmp_path / 'synthetic.tex'
    source.touch()
    page = build(source=str(source))
    seen = []

    async def estimate(*args):
        seen.append(args)
        page._on_article_type('interview', '访谈')
        return Result('Old automatic author', 'info', '/old-name')

    monkeypatch.setattr(single_naming, 'preview_naming', estimate)
    asyncio.run(page._estimate_name(page._naming_seq, page._naming_inputs()))
    assert seen[0][-1] == 'original'
    assert page._naming_inputs()[-1] == 'interview'
    assert 'Old automatic author' not in page._name_status.value
    assert '/old-name' not in page._directory_text.value


def test_queued_preview_cannot_overwrite_edits_made_before_task_starts(tmp_path, monkeypatch):
    import json
    from services import engine_bridge as EB

    page = build(convert_article_type='bookreview')
    queued = []
    monkeypatch.setattr(page.page, 'run_task', lambda fn, *args: queued.append((fn, args)))
    page._review_book_preview.on_click(None)
    run, args = queued[-1]
    edit_book(page, 'New citation')

    async def fake_run(call, **kwargs):
        from pathlib import Path
        preview = call.argv[call.argv.index('--metadata-preview-out') + 1]
        Path(preview).write_text(json.dumps({'rows': [], 'review_book_title': 'Old citation'}))
        return 0

    monkeypatch.setattr(EB, 'run_call', fake_run)
    asyncio.run(run(*args))
    assert page._review_book_field.value == 'New citation'
    assert page._meta_panel._payload is None
    assert '输入已更改' in page._result.title.value


def test_restore_automatic_removes_both_overrides_only():
    page = build(convert_name='Sample', convert_author='Example', convert_issue='3')
    assert page._name_reset.visible and 'Sample' in page._name_status.value
    assert page._convert_supplement.expanded
    page._toggle_naming()
    page._restore_auto()
    assert not page._name_editor.visible and not page._name_reset.visible
    assert not page.app.store.get('form.convert_name') and not page.app.store.get('form.convert_author')
    assert '--name' not in page._build_call().argv and '--author' not in page._build_call().argv
    assert page.field('convert_issue') == '3'


def test_change_same_filename_by_pasting_isolates_every_article_field_and_restores_previous():
    article = dict(convert_name='Sample', convert_author='Example', convert_received='2026-10-12',
                   convert_pages='1-2', convert_grants='Example', convert_bib='one.bib', convert_refs='two.bib',
                   convert_lang='en', convert_editor='Editor')
    common = dict(convert_sty='style.sty', convert_skeleton='layout.tex', convert_issue='6',
                  convert_year='2026', convert_vol='19')
    page = build(**article, **common)
    store = page.app.store
    panel = page._meta_panel
    panel._on_author(0, 'name_en', 'Form Example')
    panel.show_preview({'rows': [{'field': 'author_en', 'value': 'Example'}]})
    store.set('options.convert_force', True)
    store.set('options.convert_compile', False)
    page._force_check.value = True
    page._sync_artifact_actions('old', 'old.tex', 'old.pdf')
    change(page, 'single_source', 'two/source.tex')
    assert not page._artifact and not page._open_pdf.visible and panel._payload is None
    assert not panel.form.has_any_value() and 'Form Example' not in store.get('form.metadata_draft')
    assert not page._force_check.value and not store.get('options.convert_force')
    assert not store.get('options.convert_compile') and page.field('single_out') == 'issue'
    for key in article:
        assert not store.get('form.' + key) and not page.field(key)
    for key, value in common.items():
        assert page.field(key) == value
    assert '--name' not in page._build_call().argv
    change(page, 'single_source', '')
    change(page, 'single_source', 'one/source.tex')
    assert panel.form.authors[0].name_en == 'Form Example' and panel._payload is None
    for key, value in article.items():
        assert store.get('form.' + key) == value
    assert not store.get('options.convert_force')


def test_picker_selection_and_cancellation_use_same_bound_draft():
    page = build(convert_name='Sample')
    page._picked_path(None)
    assert page.field('convert_name') == 'Sample'
    page.fields['single_source'][0].value = 'two/source.tex'
    page.app.store.set_recent('single_source', 'two/source.tex')
    page._picked_path('two/source.tex')
    assert not page.field('convert_name') and not page._name_reset.visible
    assert page.app.store.get('form.convert_source') == single_naming._identity('two/source.tex')


def test_orphaned_name_not_inherited_and_unchanged_source_keeps_bound_name():
    page = build(source='', convert_name='Sample')
    page.set_field('single_source', 'new.tex')
    assert not page.field('convert_name')
    page = build(convert_name='Sample')
    change(page, 'single_source', 'one/./source.tex')
    assert page.field('convert_name') == 'Sample'
    assert not page._convert_supplement.expanded
    page = build(convert_source='other.tex', convert_name='Sample')
    assert not page.field('convert_name')


def test_preview_language_labels_and_invalidating_after_input():
    page = build()
    payload = {'rows': [{'field': 'author_cn', 'label': '第一作者'},
                        {'field': 'author_en', 'label': '第一作者英文姓名', 'value': 'Example'}],
               'unidentified': ['extra']}
    view = preview_view(payload)
    assert view['rows'][0]['label'] == '第一作者中文姓名' and view['rows'][1]['value'] == 'Example'
    assert view['unrecognized'] == ['extra']
    page._meta_panel.show_preview(payload)
    page._on_lang_select('zh', '中文')
    assert page._meta_panel._payload is None
    page._meta_panel.show_preview(payload)
    page._meta_panel._on_author(0, 'name_en', 'New')
    assert page._meta_panel._payload is None


def test_old_estimate_cannot_replace_newer_input(tmp_path, monkeypatch):
    source = tmp_path / 'example.tex'
    source.touch()
    page = build(source=str(source))

    async def slow(*args):
        change(page, 'convert_name', 'Next')
        return Result('stale', 'info', '/wrong')

    monkeypatch.setattr(single_naming, 'preview_naming', slow)
    asyncio.run(page._estimate_name(page._naming_seq, page._naming_inputs()))
    assert 'Next' in page._name_status.value and '/wrong' not in page._directory_text.value


# 选择结果必须经过真实 App 回填链路，再验证控件和设置均未被旧结果污染。
def _delayed_single_picker(page, monkeypatch):
    import main as M
    from test_b114_polish import _walk

    app = page.app
    tasks, requests, persisted = [], [], []

    async def choose(kind):
        reply = asyncio.get_running_loop().create_future()
        requests.append((kind, reply))
        value = await reply
        return ([SimpleNamespace(path=value)] if value else []) if kind == 'file' else value

    monkeypatch.setattr(app, 'page', SimpleNamespace(
        run_task=lambda fn, *args: tasks.append(asyncio.create_task(fn(*args)))))
    monkeypatch.setattr(app, '_picker', SimpleNamespace(
        pick_files=lambda **kw: choose('file'),
        get_directory_path=lambda **kw: choose('dir')), raising=False)
    for name in ('browse_field', '_browse_task', '_picker_error'):
        monkeypatch.setattr(app, name, getattr(M.App, name).__get__(app), raising=False)
    monkeypatch.setattr(app, 'persist', lambda: persisted.append(True))
    buttons = {}
    for key in ('single_source', 'single_out'):
        field = page.fields[key][0]
        row = next(row for row in page._convert_inputs.controls
                   if any(control is field for control in _walk(row)))
        buttons[key] = next(control for control in _walk(row)
                            if getattr(control, 'content', None) == '浏览…')
    return buttons, tasks, requests, persisted


@pytest.mark.parametrize('kind,label', [('bookreview', '书评'), ('interview', '访谈')])
def test_single_picker_binds_first_source_after_partial_keyboard_input(tmp_path, monkeypatch, kind, label):
    async def scenario():
        page = build(source='')
        page._article_box._choose(kind, label)
        if kind == 'bookreview':
            edit_book(page, 'New book')
        for partial in ['/', '/t', '/tmp/slcn-b404/src/']:
            change(page, 'single_source', partial)
        buttons, tasks, requests, persisted = _delayed_single_picker(page, monkeypatch)
        buttons['single_source'].on_click(None)
        await asyncio.sleep(0)
        chosen = str(tmp_path / 'not-created.docx')
        requests[0][1].set_result(chosen)
        await tasks[0]
        await asyncio.gather(*tasks)
        assert page.field('single_source') == chosen
        assert page._draft_source == single_naming._identity(chosen)
        assert page._article_type() == kind
        assert page._review_book_override() == ('New book' if kind == 'bookreview' else '')
        assert persisted and not page.app.toasts

    asyncio.run(scenario())


@pytest.mark.parametrize('key', ['single_source', 'single_out'])
@pytest.mark.parametrize('changed', ['typed', 'programmatic', 'context', 'edited_back', 'running'])
def test_single_picker_discards_late_result_without_writing(tmp_path, monkeypatch, key, changed):
    from copy import deepcopy

    async def scenario():
        page = build(source=str(tmp_path / 'source.tex'), convert_name='Sample')
        page.set_field('single_out', str(tmp_path / 'out'))
        buttons, tasks, requests, persisted = _delayed_single_picker(page, monkeypatch)
        buttons[key].on_click(None)
        await asyncio.sleep(0)
        assert len(requests) == 1
        before_path = page.field(key)
        if changed == 'typed':
            change(page, key, str(tmp_path / 'typed.tex'))
        elif changed == 'programmatic':
            page.set_field(key, str(tmp_path / 'prefilled.tex'))
        elif changed == 'context':
            other = 'single_out' if key == 'single_source' else 'single_source'
            page.set_field(other, str(tmp_path / 'other.tex'))
        elif changed == 'edited_back':
            change(page, key, str(tmp_path / 'temporary.tex'))
            change(page, key, before_path)
        else:
            page.app.running = True
        expected_paths = tuple(page.field(k) for k in ('single_source', 'single_out'))
        expected_store = deepcopy(page.app.store.data)
        requests[0][1].set_result(str(tmp_path / 'late.tex'))
        await asyncio.gather(*tasks)
        assert tuple(page.field(k) for k in ('single_source', 'single_out')) == expected_paths
        assert page.app.store.data == expected_store
        assert not persisted
        assert any(event == 'picker_stale' for event, fields in page.app.marked)

    asyncio.run(scenario())


@pytest.mark.parametrize('key', ['single_source', 'single_out'])
def test_single_picker_new_request_supersedes_old_at_unchanged_path(tmp_path, monkeypatch, key):
    async def scenario():
        page = build(source=str(tmp_path / 'source.tex'))
        page.set_field('single_out', str(tmp_path / 'out'))
        buttons, tasks, requests, persisted = _delayed_single_picker(page, monkeypatch)
        for _ in range(2):
            buttons[key].on_click(None)
            await asyncio.sleep(0)
        assert len(requests) == 2
        original = page.field(key)
        requests[0][1].set_result(str(tmp_path / 'old.tex'))
        await tasks[0]
        assert page.field(key) == original and not persisted
        chosen = str(tmp_path / 'chosen.tex')
        requests[1][1].set_result(chosen)
        await tasks[1]
        assert page.field(key) == page.app.store.get('recent.' + key) == chosen
        assert persisted

    asyncio.run(scenario())


@pytest.mark.parametrize('key', ['single_source', 'single_out'])
def test_single_picker_cancel_preserves_current_draft(tmp_path, monkeypatch, key):
    from copy import deepcopy

    async def scenario():
        page = build(source=str(tmp_path / 'source.tex'), convert_name='Sample')
        buttons, tasks, requests, persisted = _delayed_single_picker(page, monkeypatch)
        before = deepcopy(page.app.store.data)
        original = page.field(key)
        buttons[key].on_click(None)
        await asyncio.sleep(0)
        requests[0][1].set_result(None)
        await asyncio.gather(*tasks)
        assert page.field(key) == original and page.field('convert_name') == 'Sample'
        assert page.app.store.data == before and not persisted

    asyncio.run(scenario())


def test_running_disables_naming_region_and_restores_it_after_run():
    from test_b114_polish import _walk

    page = build(convert_name='Sample')
    page._toggle_naming()
    blocks = (page._convert_inputs, page._convert_common_options,
              page._convert_more_output.root, page._convert_supplement.root)
    for key in ('single_source', 'single_out', *single_naming.NAMING_KEYS):
        assert any(control is page.fields[key][0] for control in _walk(page._convert_inputs))
    assert any(control is page._name_reset for control in _walk(page._convert_inputs))
    page.app.running = True
    page.refresh_running()
    assert all(block.disabled for block in blocks)
    page.app.running = False
    page.refresh_running()
    assert all(not block.disabled for block in blocks)
    assert page._name_editor.visible and page.field('convert_name') == 'Sample'


@pytest.mark.parametrize('select', ['typed', 'programmatic', 'picked'])
def test_unbound_legacy_draft_is_stashed_restored_and_not_inherited(select):
    import json

    article = dict(convert_name='Legacy', convert_author='Example', convert_received='2026-10-12',
                   convert_pages='1-2', convert_grants='Grant', convert_bib='one.bib',
                   convert_refs='two.bib', convert_lang='en', convert_editor='Editor')
    metadata = dict(title_en='Legacy title', authors=[dict(
        name_en='Example', email='example@example.org', affiliations_en=['Example Institute'])])
    common = dict(convert_issue='6', convert_year='2026', convert_sty='style.sty')
    page = build(source='', **article, **common, metadata_draft=json.dumps(metadata))
    panel, store = page._meta_panel, page.app.store
    saved_metadata = panel.form.state()
    panel.show_preview({'rows': [{'field': 'author_en', 'value': 'Example'}]})
    store.set('options.convert_force', True)
    page._force_check.value = True
    page._sync_artifact_actions('old', 'old.tex', 'old.pdf')

    def choose(value):
        if select == 'typed':
            change(page, 'single_source', value)
        elif select == 'programmatic':
            page.set_field('single_source', value)
        else:
            page.fields['single_source'][0].value = value
            store.set_recent('single_source', value)
            page._picked_path(value)

    choose('new/source.tex')
    assert any('旧草稿' in message and '暂存' in message and '清空源稿路径' in message
               for message in page.app.toasts)
    assert page._previous_draft[0] == ''
    assert page._previous_draft[1]['convert_name'] == 'Legacy'
    assert not panel.form.has_any_value() and panel._payload is None
    assert not page._artifact and not page._open_pdf.visible
    for key in article:
        assert not page.field(key) and not store.get('form.' + key)

    # 清空本身走真实输入变更入口；内存槽不写回新稿名，预览/强制覆盖也不恢复。
    change(page, 'single_source', '')
    assert '已恢复未绑定源稿的旧草稿' in page.app.toasts
    assert panel.form.state() == saved_metadata and panel._payload is None
    for key, value in article.items():
        assert store.get('form.' + key) == value
    assert page.field('convert_name') == 'Legacy'
    assert not store.get('options.convert_force') and not page._force_check.value

    choose('next/source.tex')
    assert not panel.form.has_any_value()
    for key in article:
        assert not page.field(key) and not store.get('form.' + key)
    assert not page._name_reset.visible and 'Legacy' not in page._name_status.value
    assert '--name' not in page._build_call().argv and '--author' not in page._build_call().argv
    for key, value in common.items():
        assert page.field(key) == value


def test_unbound_legacy_recovery_uses_same_slot_as_bound_source_recovery():
    page = build(source='', convert_name='Legacy')
    change(page, 'single_source', 'new/source.tex')
    change(page, 'convert_name', 'Current')
    change(page, 'single_source', '')
    assert page.field('convert_name') == 'Legacy'
    # 暂存/恢复互换，仍按规范化后的同一路径恢复新稿，不增加第二套缓存。
    change(page, 'single_source', 'new/./source.tex')
    assert page.field('convert_name') == 'Current'
    change(page, 'single_source', 'other/source.tex')
    assert not page.field('convert_name')
    change(page, 'single_source', 'new/source.tex')
    assert page.field('convert_name') == 'Current'


def test_first_source_keeps_fresh_prefill_when_no_legacy_draft_exists():
    page = build(source='')
    change(page, 'convert_name', 'Fresh')
    page._meta_panel._on_author(0, 'name_en', 'Example')
    change(page, 'single_source', 'first/source.tex')
    assert page.field('convert_name') == 'Fresh'
    assert page._meta_panel.form.authors[0].name_en == 'Example'
    assert not page.app.toasts


@pytest.mark.parametrize('key', ['single_source', 'single_out'])
@pytest.mark.parametrize('changed', ['direct', 'programmatic_back'])
def test_single_picker_checks_paths_even_without_change_event(tmp_path, monkeypatch, key, changed):
    async def scenario():
        page = build(source=str(tmp_path / 'source.tex'))
        buttons, tasks, requests, persisted = _delayed_single_picker(page, monkeypatch)
        buttons[key].on_click(None)
        await asyncio.sleep(0)
        original = page.field(key)
        if changed == 'direct':
            # 不发 change、不更新请求代次：必须由路径快照挡住旧结果。
            page.fields[key][0].value = str(tmp_path / 'direct')
        else:
            page.set_field(key, str(tmp_path / 'temporary'))
            page.set_field(key, original)
        expected = page.field(key)
        requests[0][1].set_result(str(tmp_path / 'late'))
        await asyncio.gather(*tasks)
        assert page.field(key) == expected and not persisted

    asyncio.run(scenario())
