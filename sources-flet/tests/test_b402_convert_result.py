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


def test_same_name_root_requires_matching_tex_stem(tmp_path, output):
    call = EngineCall('convert.py', ['--source', 'example.tex', '--out', output['directory'], '--compile'])
    run = Conversion(call)
    emit(run, output)
    assert run.result(0).pdf == output['pdf']
    run = Conversion(call)
    other = tmp_path / '本期/Demo/Other.tex'
    other.touch()
    other.with_suffix('.pdf').touch()
    emit(run, dict(output, tex=str(other), pdf=str(other.with_suffix('.pdf'))))
    assert not run.result(0).directory


@pytest.mark.parametrize('variant', ['ok', 'blocked', 'missing', 'duplicate', 'malformed', 'timeout', 'stale'])
@pytest.mark.parametrize('article_type', ['original', 'interview', 'bookreview'])
def test_naming_estimate_is_not_a_product(monkeypatch, variant, article_type):
    import asyncio
    from services import convert_result as cr

    async def run(call, *, on_stderr):
        assert call.explicit_api_only and not call.explicit_ai_key
        assert '--dry-run' in call.argv and '--compile' not in call.argv and '--metadata-json' not in call.argv
        assert call.argv[call.argv.index('--article-type') + 1] == article_type
        if variant == 'timeout':
            raise asyncio.TimeoutError()
        payload = dict(stage='plan', author='Example', name='Example', origin='source', directory='root/Example')
        prefix = 'SLCN-CONVERT/' + call.receipt_token + ' '
        if variant == 'missing':
            on_stderr(prefix + json.dumps(dict(stage='name')))
            return 2
        if variant == 'stale':
            prefix = 'SLCN-CONVERT/wrong '
        line = prefix + json.dumps(payload)
        on_stderr(line if variant != 'malformed' else prefix + '[')
        if variant == 'duplicate':
            on_stderr(line)
        return 2 if variant == 'blocked' else 0

    monkeypatch.setattr(cr.EB, 'run_call', run)
    monkeypatch.setattr(cr.EB, 'base_cmd', lambda *args: ['engine'])
    result = asyncio.run(cr.preview_naming('source.tex', 'root', '', '', article_type))
    assert not (result.tex or result.pdf or result.directory)
    assert result.needs_name == (variant == 'missing')
    assert ('root/Example' in result.detail) == (variant in ('ok', 'blocked'))
    assert (result.level == 'info') == (variant == 'ok')


@pytest.mark.parametrize('scenario', [
    'no_token', 'manual_name', 'manual_author', 'source_author',
    'missing_author', 'foreign_file',
])
def test_real_engine_dry_run_naming_receipt_is_read_only(tmp_path, scenario):
    """真实 CLI 进程验证命名回执，不读真实设置、稿件或引用库。"""
    import os
    from pathlib import Path
    import subprocess
    import sys

    engine = Path(__file__).resolve().parents[2] / 'Engine'
    source = tmp_path / 'synthetic.tex'
    source.write_text(
        '\\documentclass{article}\n\\title{Synthetic naming test}\n'
        + ('' if scenario == 'missing_author' else '\\author{Alice Example}\n')
        + '\\begin{document}\nSynthetic body.\n\\end{document}\n',
        encoding='utf-8',
    )
    out = tmp_path / '临时 output'
    directory = out / 'Alice_Example'
    if scenario == 'foreign_file':
        directory.mkdir(parents=True)
        (directory / 'editor-notes.txt').write_bytes(b'foreign file: keep unchanged\n')

    # 不继承宿主的密钥、回执 token、Python 路径或项目配置。
    env = {key: os.environ[key] for key in ('PATH', 'SYSTEMROOT', 'WINDIR')
           if key in os.environ}
    env.update(
        PYTHONPATH=str(engine / 'vendor'), PYTHONIOENCODING='utf-8', PYTHONUTF8='1',
        PYTHONDONTWRITEBYTECODE='1',
        XDG_CONFIG_HOME=str(tmp_path / 'config'),
        XDG_CACHE_HOME=str(tmp_path / 'cache'),
        XDG_DATA_HOME=str(tmp_path / 'data'),
        APPDATA=str(tmp_path / 'appdata'), LOCALAPPDATA=str(tmp_path / 'localappdata'),
        SLCN_MANUSCRIPTS=str(tmp_path / 'manuscripts'), SLCN_NOTES=str(tmp_path / 'notes'),
    )
    token = 'b402' * 8
    if scenario != 'no_token':
        env['SLCN_CONVERT_RECEIPT'] = token
    options = {
        'manual_name': ['--name', 'Manual_Demo'],
        'manual_author': ['--author', 'Bob Sample'],
    }.get(scenario, [])

    def snapshot():
        return {str(path.relative_to(tmp_path)):
                ('directory', path.stat().st_mtime_ns) if path.is_dir()
                else (path.read_bytes(), path.stat().st_mtime_ns)
                for path in tmp_path.rglob('*')}

    before = snapshot()
    process = subprocess.run(
        [sys.executable, '-B', str(engine / 'convert.py'), '--source', str(source),
         '--out', str(out), '--dry-run', *options],
        cwd=tmp_path, env=env, capture_output=True, text=True, encoding='utf-8', timeout=30,
    )
    diagnostic = process.stdout + '\n' + process.stderr
    assert snapshot() == before, diagnostic
    assert out.exists() == (scenario == 'foreign_file'), diagnostic
    expected_code = 2 if scenario in ('missing_author', 'foreign_file') else 0
    assert process.returncode == expected_code, diagnostic
    assert 'SLCN-CONVERT/' not in process.stdout, diagnostic
    receipt_lines = [line for line in process.stderr.splitlines()
                     if line.startswith('SLCN-CONVERT/')]
    if scenario == 'no_token':
        assert not receipt_lines, diagnostic
    else:
        assert len(receipt_lines) == 1, diagnostic
        prefix = f'SLCN-CONVERT/{token} '
        assert receipt_lines[0].startswith(prefix), diagnostic
        receipt = json.loads(receipt_lines[0][len(prefix):])
        if scenario == 'missing_author':
            assert receipt == {'stage': 'name'}, diagnostic
            assert '读不到第一作者姓名' in process.stderr, diagnostic
        else:
            name, origin = {
                'manual_name': ('Manual_Demo', 'name'),
                'manual_author': ('Bob_Sample', 'author'),
            }.get(scenario, ('Alice_Example', 'source'))
            assert receipt == dict(stage='plan', author='Alice Example', name=name,
                                   origin=origin, directory=str(out / name)), diagnostic
        if scenario == 'foreign_file':
            assert '拒绝覆盖' in process.stderr, diagnostic
            assert 'editor-notes.txt' in process.stderr, diagnostic
            assert process.stderr.index(receipt_lines[0]) < process.stderr.index('拒绝覆盖')
    if expected_code == 0:
        assert '未写入任何文件' in process.stdout, diagnostic
