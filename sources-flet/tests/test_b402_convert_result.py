"""本轮产物、预演和编译失败引导必须有可核实的依据。"""
import json

import pytest

from services.convert_result import Conversion
from services.engine_bridge import EngineCall


@pytest.fixture
def output(tmp_path):
    directory = tmp_path / '本期' / 'Demo'
    directory.mkdir(parents=True)
    tex = directory / 'Demo.tex'
    pdf = tex.with_suffix('.pdf')
    tex.write_text('example')
    pdf.write_bytes(b'%PDF-')
    return dict(stage='generated', directory=str(directory), tex=str(tex),
                compiled=True, pdf=str(pdf), warnings=1, fixes=2, applied=3)


def start(tmp_path, *options):
    call = EngineCall('convert.py', ['--source', 'source.docx', '--out',
                                    str(tmp_path / '本期'), *options])
    return Conversion(call)


def emit(run, payload):
    assert run.consume(run.prefix + json.dumps(payload))


@pytest.mark.parametrize('repaired', [False, True])
def test_verified_pdf_and_provenance(tmp_path, output, repaired):
    run = start(tmp_path, '--compile')
    emit(run, dict(output, repaired=repaired))
    result = run.result(0)
    assert result.pdf == output['pdf'] and result.tex == output['tex']
    assert result.directory == output['directory'] and not result.failed_compile
    assert ('本机已自动修复' in result.title) is repaired
    assert '引用库回填 3 项' in result.detail


def test_missing_metadata_keeps_access_to_product(tmp_path, output):
    run = start(tmp_path, '--compile')
    emit(run, dict(output, unrecognized=['第一作者单位', '中文摘要']))
    result = run.result(0)
    assert result.level == 'warn' and '2 项' in result.title and result.needs_metadata
    assert '中文摘要' in result.detail and result.pdf == output['pdf']


@pytest.mark.parametrize('failed', [True, False])
def test_old_pdf_never_exposed_on_failure_or_no_compile(tmp_path, output, failed):
    run = start(tmp_path, *(['--compile'] if failed else ['--source-pdf']))
    emit(run, dict(output, stage='compile_failed' if failed else 'generated', compiled=failed))
    result = run.result(2 if failed else 0)
    assert result.tex == output['tex'] and not result.pdf
    assert result.failed_compile is failed


@pytest.mark.parametrize('variant', ['stale', 'duplicate', 'malformed', 'no_receipt',
                                      'mismatched_code', 'not_requested', 'deleted_tex', 'outside'])
def test_exit_two_alone_cannot_offer_compile_repair(tmp_path, output, variant):
    run = start(tmp_path, *([] if variant == 'not_requested' else ['--compile']))
    payload = dict(output, stage='compile_failed')
    if variant == 'stale':
        assert run.consume(start(tmp_path).prefix + json.dumps(payload))
    elif variant == 'malformed':
        run.consume(run.prefix + '{')
    elif variant == 'no_receipt':
        run.consume('完成。产物目录：' + output['directory'])
    else:
        if variant == 'deleted_tex':
            (tmp_path / '本期/Demo/Demo.tex').unlink()
        if variant == 'outside':
            (tmp_path / 'other.tex').touch()
            payload['tex'] = str(tmp_path / 'other.tex')
        if variant == 'duplicate':
            emit(run, payload)
        emit(run, payload)
    result = run.result(0 if variant == 'mismatched_code' else 2)
    assert not result.failed_compile and not result.directory and not result.pdf


def test_source_pdf_cannot_substitute_for_compiled_pdf(tmp_path, output):
    run = start(tmp_path, '--compile', '--source-pdf')
    original = tmp_path / '本期/Demo/original.pdf'
    original.touch()
    emit(run, dict(output, pdf=str(original)))
    assert not run.result(0).pdf


def test_name_prompt_is_not_a_repair(tmp_path):
    run = start(tmp_path, '--compile')
    emit(run, {'stage': 'name'})
    result = run.result(2)
    assert result.needs_name and not result.failed_compile and not result.directory


@pytest.mark.parametrize('option', ['--dry-run', '--metadata-preview-out', '--verify-refs',
                                    '--verify-plan', '--ai-workflow', '--coop-taskbook-only',
                                    '--ai-taskbook-version', '--coop-replies'])
def test_special_calls_do_not_reuse_plain_result(tmp_path, option):
    run = start(tmp_path, option)
    assert not run.ordinary
    if option == '--dry-run':
        assert not run.consume('输出到    /tmp/example name.tex')
        assert '/tmp/example name.tex' in run.plan
        assert not run.result(0).directory
