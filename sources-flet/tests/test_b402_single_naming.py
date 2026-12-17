"""从真实初排表单验证不同来稿的命名、预览及附件隔离。"""
import asyncio
from types import SimpleNamespace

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
import pytest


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
