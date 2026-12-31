#!/usr/bin/env python3
"""B-375 D5：`toc.py --preview` 的 JSON 带 templateSource（与正式生成同一解析口径）。

背景：GUI「生成目录」预览信息卡要显示模板来源（内置模板/显式指定/上一期/本期成品）。
此前 --preview 只有 templateNote 文案，外壳只能兜底；本套件锁定 additive 字段
templateSource 在四种来源下分别取对，并确认预览仍 rc0、零写入。

本文件是独立脚本（同 Engine/tests 其余套件风格），失败退出码非 0。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
PY = sys.executable
TOC_DIR = "000 Table of Contents"

_passed = 0
_fails: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    global _passed
    if ok:
        _passed += 1
        print(f"PASS  {name}")
    else:
        _fails.append(name)
        print(f"FAIL  {name}  {detail}")


REPORT = r"""WeiNong_Li
卷号：19 期号：2 年份：2030
起始页码：1  终止页码：10  页数：10
字号 10.5t
第一作者中文: \kaishu 邱德钧
中文标题: 测试中文题名一
英文标题: Test English Title One
全文行距: 13
Hao_Wu
卷号：19 期号：2 年份：2030
起始页码：11  终止页码：20  页数：10
字号 11pt
第一作者中文: \kaishu 吴昊
中文标题: 测试中文题名二
英文标题: Test English Title Two
全文行距: 13
"""

TEMPLATE_ZH = r"""\documentclass{ctexart}
\newcommand{\vdistance}{\\[4.8ex]}
\begin{document}
\begin{tabularx}{\textwidth}{l@{\hspace{1em}}r}
%中间主体
\vdistance
\end{tabularx}
\end{document}
"""


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_report(folder: Path) -> Path:
    return write(folder / "信息检查2030_01_01_00_00_00.txt", REPORT)


def snapshot(root: Path) -> list[tuple[str, int, int]]:
    rows: list[tuple[str, int, int]] = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            p = Path(dirpath) / name
            stat = p.stat()
            rows.append((str(p.relative_to(root)), stat.st_size, stat.st_mtime_ns))
    return sorted(rows)


def preview(report: Path, *extra: str) -> tuple[int, str, str]:
    proc = subprocess.run(
        [PY, str(ENGINE / "toc.py"), "--report", str(report), "--preview", *extra],
        capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(ENGINE))
    return proc.returncode, proc.stdout, proc.stderr


def payload_of(stdout: str) -> dict:
    try:
        data = json.loads(stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {}
    return data if isinstance(data, dict) else {}


def case_builtin(root: Path) -> None:
    print("\n── (a) 内置模板：无 000、无上一期 ──")
    folder = root / "builtin_case"
    report = make_report(folder)
    before = snapshot(root)
    rc, out, err = preview(report)
    after = snapshot(root)
    payload = payload_of(out)
    check("(a1) rc=0 且 stdout 是 JSON", rc == 0 and bool(payload),
          f"rc={rc} err={err.strip()[-160:]!r}")
    check("(a2) templateSource=内置模板", payload.get("templateSource") == "内置模板",
          str(payload.get("templateSource")))
    check("(a3) templateNote 非空、articles 两篇",
          bool(payload.get("templateNote")) and len(payload.get("articles") or []) == 2,
          str({k: payload.get(k) for k in ("templateNote", "articles")})[:200])
    check("(a4) 预览零写入", before == after, f"before={before} after={after}")


def case_explicit(root: Path) -> None:
    print("\n── (b) 显式指定 templateFolder ──")
    tpl = root / "explicit_tpl" / TOC_DIR
    write(tpl / "Chinese Content.tex", TEMPLATE_ZH)
    folder = root / "explicit_case"
    report = make_report(folder)
    before = snapshot(root)
    rc, out, err = preview(report, "--template", str(root / "explicit_tpl"))
    after = snapshot(root)
    payload = payload_of(out)
    check("(b1) rc=0 且 stdout 是 JSON", rc == 0 and bool(payload),
          f"rc={rc} err={err.strip()[-160:]!r}")
    check("(b2) templateSource=显式指定", payload.get("templateSource") == "显式指定",
          str(payload.get("templateSource")))
    check("(b3) templateNote 非空、articles 两篇",
          bool(payload.get("templateNote")) and len(payload.get("articles") or []) == 2,
          str({k: payload.get(k) for k in ("templateNote", "articles")})[:200])
    check("(b4) 预览零写入", before == after, f"before={before} after={after}")


def case_previous(root: Path) -> None:
    print("\n── (c) 上一期成品 ──")
    prev = root / "prev_case" / "2026年第1期(86)" / TOC_DIR
    write(prev / "Chinese Content.tex", TEMPLATE_ZH)
    folder = root / "prev_case" / "2026年第2期(87)"
    report = make_report(folder)
    before = snapshot(root)
    rc, out, err = preview(report)
    after = snapshot(root)
    payload = payload_of(out)
    check("(c1) rc=0 且 stdout 是 JSON", rc == 0 and bool(payload),
          f"rc={rc} err={err.strip()[-160:]!r}")
    check("(c2) templateSource=上一期", payload.get("templateSource") == "上一期",
          str(payload.get("templateSource")))
    check("(c3) templateNote 非空、articles 两篇",
          bool(payload.get("templateNote")) and len(payload.get("articles") or []) == 2,
          str({k: payload.get(k) for k in ("templateNote", "articles")})[:200])
    check("(c4) 预览零写入", before == after, f"before={before} after={after}")


def case_current(root: Path) -> None:
    print("\n── (d) 本期成品（000 里已有 Chinese Content.tex）──")
    folder = root / "cur_case"
    write(folder / TOC_DIR / "Chinese Content.tex", TEMPLATE_ZH)
    report = make_report(folder)
    before = snapshot(root)
    rc, out, err = preview(report)
    after = snapshot(root)
    payload = payload_of(out)
    check("(d1) rc=0 且 stdout 是 JSON", rc == 0 and bool(payload),
          f"rc={rc} err={err.strip()[-160:]!r}")
    check("(d2) templateSource=本期成品", payload.get("templateSource") == "本期成品",
          str(payload.get("templateSource")))
    check("(d3) templateNote 非空、articles 两篇",
          bool(payload.get("templateNote")) and len(payload.get("articles") or []) == 2,
          str({k: payload.get(k) for k in ("templateNote", "articles")})[:200])
    check("(d4) 预览零写入", before == after, f"before={before} after={after}")


def case_candidate(root: Path) -> None:
    """The same report must be safe in preview, blocked generation and adoption."""
    issue = root / '2030年第2期(99)'
    report = write(issue / '信息检查.txt', r'''Alpha
卷号：19 期号：2 年份：2030
起始页码：1  终止页码：10  页数：10
第一作者中文: 甲
第一作者英文: A
第二作者英文: \Letter}$
中文标题: 空
英文标题: Review of \emph{Logic}
Beta
卷号：19 期号：2 年份：2030
起始页码：11  终止页码：20  页数：10
第一作者中文: 乙
第一作者英文: B
中文标题: 测试二
英文标题: Examples
''')
    for name in ('01 Alpha', '02 Beta'):
        write(issue / name / 'sample.tex', '% synthetic')
    folder = issue / TOC_DIR
    zh = write(folder / 'Chinese Content.tex', r'''\begin{document}
\cnitem{测试一}{甲}{1}
\cnentry{测试二}{乙}{11}
\end{document}''')
    en = write(folder / 'contents.tex', r'''\begin{document}
\entry{Review of \emph{Logic}}{A, C}{1}
\entry{Examples}{B}{11}
\end{document}''')
    before = snapshot(root)
    rc, out, _ = preview(report)
    data = payload_of(out)
    rows = data.get('metadataRows', [])
    check('手排保护和双语预览不写入', rc == 0 and data.get('protectedToc') is True
          and all(x in data['templateNote'] for x in ('中文', '英文', '保护')) and before == snapshot(root))
    check('占位与旧报告孤立通讯标记进入缺项', len(rows) == 2 and set(rows[0]['missing']) == {'zhTitle', 'enAuthors'})
    edits = {'zhTitle': '测试一', 'enAuthors': 'A, C'}
    check('双语同序且题名和首位署名匹配才建议', bool(rows) and rows[0]['suggestions'] == edits)
    old = en.read_text(encoding='utf-8')
    for label, modified in [('错页', old.replace('{11}', '{12}')), ('首位署名', old.replace('A, C', 'D, C')),
                            ('题名', old.replace('Examples', 'Different')), ('命令', old.replace('A, C', r'\input{file}'))]:
        write(en, modified)
        check(f'手排{label}不可信，不提供建议', not any(row['suggestions'] for row in
              payload_of(preview(report)[1])['metadataRows']))
    write(en, old)
    def rejected(*flags):
        result = subprocess.run([PY, str(ENGINE / 'toc.py'), '--report', str(report), *flags],
                                capture_output=True, encoding='utf-8', cwd=ENGINE)
        return result.returncode == 2 and 'Traceback' not in result.stderr
    check('缺项拒绝候选', rejected('--candidate') and not (issue / '.toolbox-tmp').exists())
    settings = issue / '目录设置.json'
    for bad in ({'Alpha': {'zhTitle': r'\input{x}'}}, {'Unknown': edits}, {'Alpha': {'page': '2'}}):
        write(settings, json.dumps({'entryOverrides': bad}))
        check('错误目录修正拒绝生成', rejected('--candidate'))
    write(settings, json.dumps({'entryOverrides': {'Alpha': edits}}))
    row = payload_of(preview(report)[1])['metadataRows'][0]
    check('目录修正优先，报告不改', not row['suggestions'] and not row['missing']
          and row['enAuthors'] == edits['enAuthors'] and '中文标题: 空' in report.read_text(encoding='utf-8'))
    check('候选不能覆盖正式回执', rejected('--candidate', '--result-json', str(issue / '.toolbox-tmp' / '目录结果.json')))
    check('拒绝跨期写回执', rejected('--candidate', '--result-json', str(root / 'other.json')) and not (root / 'other.json').exists())
    check('非预览令牌拒绝采用', rejected('--adopt-candidate', 'unknown'))
    check('候选不能与旧交付叠用', rejected('--candidate', '--compile'))
    write(issue / '03 Gamma' / 'sample.tex', '% synthetic')
    check('拒绝缺篇旧报告', rejected('--candidate') and not (issue / '.toolbox-tmp').exists())
    check('原双语手排未改变', en.read_text(encoding='utf-8') == old and r'\cnitem' in zh.read_text(encoding='utf-8'))


def case_source_fields(root: Path) -> None:
    """B-409：实时源稿合同；只 mock XeLaTeX，保留解析、布局和采用事务。"""
    import hashlib
    import importlib.util
    import io
    import re
    from contextlib import redirect_stderr, redirect_stdout
    from unittest import mock

    if str(ENGINE) not in sys.path:
        sys.path.insert(0, str(ENGINE))
    from pypdf import PdfWriter
    from slcn import infocheck, issuesource, toccandidate, tocflow

    spec = importlib.util.spec_from_file_location('b409_source_fields_cli', ENGINE / 'toc.py')
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    base = (root / 'b409-source-contract').resolve()
    compile_calls = []
    hook = None

    def compile_mock(folder, stem):
        """Run the real measurement/emission flow against deterministic one-page PDFs."""
        compile_calls.append((Path(folder), stem))
        source = (Path(folder) / (stem + '.tex')).read_text(encoding='utf-8')
        pdf = PdfWriter()
        pdf.add_blank_page(width=515, height=729)
        with (Path(folder) / (stem + '.pdf')).open('wb') as stream:
            pdf.write(stream)
        if hook is not None:
            hook()
        count = 1 + len(re.findall(r'(?m)^\\TOCEntry\{', source))
        return '\n'.join(f'SLCN-HEIGHT:{index}:20pt' for index in range(1, count + 1))

    def invoke(report, *flags):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = cli.main(['--report', str(report), *map(str, flags)])
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def receipt(report, name):
        return report.parent / '.toolbox-tmp' / (name + '.json')

    def refresh(report):
        result = infocheck.process_folders(str(report.parent), write=False)
        report.write_text(result.snapshot, encoding='utf-8')
        return result

    def fixture(name, manual=True):
        issue = base / name / '2030年第2期(99)'
        sources = []
        for index, name in enumerate(('Alpha', 'Beta')):
            values = [('myvolnumber', '19', '输入卷号'), ('myissnumber', '2', '输入当年期号'),
                      ('mypubyear', '2030', '输入出版年份'),
                      ('myfirstpage', str(1 + index * 10), '输入起始页码'),
                      ('mylastpage', str(10 + index * 10), '输入终止页码'),
                      ('mypages', '10', '输入页数'), ('mytitle', '源稿题名' + name, ''),
                      ('mytitleEN', 'Source Title ' + name, ''),
                      ('myfirstauthor', '测试甲' if index == 0 else '测试乙', ''),
                      ('myfirstauthorEN', 'Example A' if index == 0 else 'Example B', '')]
            text = '\\documentclass{article}\n' + '\n'.join(
                rf'\newcommand{{\{key}}}{{{value}}} % {comment}' for key, value, comment in values)
            text += '\n\\begin{document}\nSynthetic body.\n\\end{document}\n'
            sources.append(write(issue / f'{index + 1:02} {name}' / (name + '.tex'), text))
        if manual:
            write(issue / TOC_DIR / 'Chinese Content.tex', r'''\begin{document}
\cnitem{旧手排题名Alpha}{手排甲}{1}
\cnentry{旧手排题名Beta}{手排乙}{11}
\end{document}''')
            write(issue / TOC_DIR / 'contents.tex', r'''\begin{document}
\entry{Old Manual Alpha}{Manual A}{1}
\entry{Old Manual Beta}{Manual B}{11}
\end{document}''')
            for stem in ('Chinese Content', 'contents'):
                pdf = PdfWriter()
                pdf.add_blank_page(width=515, height=729)
                with (issue / TOC_DIR / (stem + '.pdf')).open('wb') as stream:
                    pdf.write(stream)
        report = write(issue / '信息检查.txt', '')
        refresh(report)
        return report, sources

    def fixed(report):
        folder = report.parent / TOC_DIR
        return {name: (folder / name).read_bytes() if (folder / name).exists() else None
                for name in ('Chinese Content.tex', 'contents.tex', 'Chinese Content.pdf', 'contents.pdf')}

    def reject(label, report, *flags, reason=''):
        before, calls = fixed(report), len(compile_calls)
        code, out, err = invoke(report, *flags)
        check(label, code == 2 and 'Traceback' not in err and bool(err.strip())
              and (not reason or reason in err) and fixed(report) == before
              and len(compile_calls) == calls, f'rc={code} stderr={err[-260:]!r}')

    def prepare(report, name='candidate', source=True):
        result = receipt(report, name)
        code, out, err = invoke(report, '--candidate', *(['--source-fields'] if source else []),
                                '--result-json', result)
        payload = json.loads(result.read_text(encoding='utf-8')) if result.exists() else {}
        check('B409 合成双语候选成功 ' + name, code == 0 and bool(payload.get('candidateId'))
              and payload.get('pages') == {'zh': 1, 'en': 1}, f'rc={code} stderr={err[-300:]!r}')
        return payload

    def manifest(candidate):
        return json.loads((Path(candidate['candidateDir']) / '.candidate.json').read_text(encoding='utf-8'))

    def replace_macro(path, key, value):
        text = path.read_text(encoding='utf-8')
        text, count = re.subn(r'(\\newcommand\{\\' + re.escape(key) + r'\}\{)[^{}]*(\})',
                             lambda m: m[1] + value + m[2], text)
        assert count == 1, key
        path.write_text(text, encoding='utf-8')

    print('\n── B-409 --source-fields 实时源稿合同 ──')
    with mock.patch.dict(os.environ, {'SLCN_ISSUE_STATE_DIR': str(base / 'isolated-locks')}), \
            mock.patch.object(tocflow, '_run', compile_mock):
        sample, docs = fixture('formatted', manual=False)
        docs[0].write_text(docs[0].read_text(encoding='utf-8').replace(
            '源稿题名Alpha', r'论\textsf{逻辑}\\方法'), encoding='utf-8')
        refresh(sample)
        code, out, err = invoke(sample, '--preview', '--source-fields')
        check('B409 分区选篇不丢格式命令内文字，不显示源稿强制换行',
              code == 0 and payload_of(out)['articles'][0]['title'] == '论逻辑方法', err)
        report, sources = fixture('preview')
        settings = write(report.parent / '目录设置.json', json.dumps({'entryOverrides': {
            'Alpha': dict(zhTitle='旧修正题名', enTitle='Old Override', zhAuthors='旧署名', enAuthors='Override A')
        }}, ensure_ascii=False))
        settings_bytes = settings.read_bytes()
        protected = fixed(report)
        before = snapshot(base)
        code, out, err = invoke(report, '--preview', '--source-fields')
        data = payload_of(out)
        check('B409 源稿预览只展示源稿篇目，不返回目录侧编辑清单', code == 0
              and data.get('sourceFields') is True and 'metadataRows' not in data
              and data.get('articles') == [{'name': 'Alpha', 'title': '源稿题名Alpha'},
                                            {'name': 'Beta', 'title': '源稿题名Beta'}], err)
        check('B409 源稿预览保留手排保护且零写入零编译', data.get('protectedToc') is True
              and snapshot(base) == before and not compile_calls)
        initial_sources = {p: p.read_bytes() for p in sources}
        candidate = prepare(report, 'source-valid')
        if candidate.get('candidateDir'):
            stored = manifest(candidate)
            expected = hashlib.sha256(''.join(hashlib.sha256(p.read_bytes()).hexdigest()
                                             for p in sources).encode('ascii')).hexdigest()
            check('B409 候选 sourceStamp 绑定所有完整源稿内容', stored.get('sourceStamp') == expected)
            rendered = {lang: (Path(candidate['candidateDir']) / name).read_text(encoding='utf-8')
                        for lang, name in (('zh', 'Chinese Content.tex'), ('en', 'contents.tex'))}
            check('B409 旧 entryOverrides 和手排题名署名不能覆盖源稿',
                  '源稿题名Alpha' in rendered['zh'] and '测试甲' in rendered['zh']
                  and 'Source Title Alpha' in rendered['en'] and 'Example A' in rendered['en']
                  and all('旧修正题名' not in text and 'Old Override' not in text
                          and '手排甲' not in text and 'Manual A' not in text for text in rendered.values()))
            check('B409 编译 mock 覆盖中英文测量及双轮生成',
                  [stem for folder, stem in compile_calls if folder == Path(candidate['candidateDir'])].count('Chinese Content') == 3
                  and [stem for folder, stem in compile_calls if folder == Path(candidate['candidateDir'])].count('contents') == 3)
            check('B409 预览候选不改源稿、旧设置或正式目录', fixed(report) == protected
                  and settings.read_bytes() == settings_bytes
                  and all(p.read_bytes() == b for p, b in initial_sources.items()))
            reject('B409 采用时丢失 source-fields 不能降级', report, '--adopt-candidate', candidate['candidateId'],
                   reason='取值方式')
            # Body-only change leaves the human-readable report unchanged; the stamp must still change.
            old_report = report.read_bytes()
            sources[1].write_text(sources[1].read_text().replace('Synthetic body.', 'Changed body.'), encoding='utf-8')
            live = infocheck.process_folders(str(report.parent), write=False)
            check('B409 正文变动不会伪造报告变动作为拒绝依据', live.snapshot == old_report.decode('utf-8'))
            reject('B409 源稿正文变化后即使报告相同仍拒绝采用', report, '--source-fields',
                   '--adopt-candidate', candidate['candidateId'], reason='稿件')
            # Regenerate after the change: old token stays unusable, the fresh token adopts normally.
            fresh = prepare(report, 'source-fresh')
            if fresh.get('candidateId'):
                check('B409 正文变动导致新候选 sourceStamp 改变',
                      manifest(fresh).get('sourceStamp') != stored.get('sourceStamp'))
                reject('B409 重新生成后旧 token 不能复用', report, '--source-fields',
                       '--adopt-candidate', candidate['candidateId'])
                result = receipt(report, 'adopted')
                code, out, err = invoke(report, '--source-fields', '--adopt-candidate', fresh['candidateId'], '--result-json', result)
                adopted = json.loads(result.read_text()) if result.exists() else {}
                check('B409 同模式新候选可采用且先备份四件原件', code == 0 and adopted.get('adopted') is True
                      and bool(adopted.get('backupDir')) and all(
                          (Path(adopted['backupDir']) / name).read_bytes() == value for name, value in protected.items()), err)
                check('B409 采用交付的是已预览双语四件套', all(
                    (report.parent / TOC_DIR / name).read_bytes() == (Path(fresh['candidateDir']) / name).read_bytes()
                    for name in protected) and settings.read_bytes() == settings_bytes)
                reject('B409 成功采用的 token 一次性', report, '--source-fields', '--adopt-candidate', fresh['candidateId'])

        # Real required-field extraction and CLI refusal for each numeric field.
        numeric = [('myvolnumber', '卷号'), ('myissnumber', '期号'), ('mypubyear', '年份'),
                   ('myfirstpage', '起始页码'), ('mylastpage', '终止页码')]
        for key, label in numeric:
            for value in (None, '', 'x', '0', '-1', '１'):
                tag = 'absent' if value is None else value or 'blank'
                report, paths = fixture('required-' + key + '-' + tag, manual=False)
                if value is None:
                    text, count = re.subn(r'(?m)^\\newcommand\{\\' + re.escape(key) + r'\}[^\n]*\n', '', paths[0].read_text())
                    assert count == 1
                    paths[0].write_text(text, encoding='utf-8')
                else:
                    replace_macro(paths[0], key, value)
                result = refresh(report)
                check('B409 检查识别必填无效值 ' + label + repr(value), any(label in item for item in issuesource.required(result)[0]))
                target = receipt(report, 'blocked')
                reject('B409 必填无效拒绝候选 ' + label + repr(value), report, '--source-fields',
                       '--candidate', '--result-json', target, reason=label)
                check('B409 缺必填不写待补回执或候选 ' + label + repr(value),
                      not target.exists() and not target.parent.exists())
        for key, label, value in [('myvolnumber', '卷号', '20'), ('myissnumber', '期号', '3'),
                                  ('mypubyear', '年份', '2031'), ('mypubyear', '年份', '203'),
                                  ('myfirstpage', '起止页码倒置', '30')]:
            report, paths = fixture('conflict-' + key + value, manual=False)
            replace_macro(paths[0], key, value)
            result = refresh(report)
            check('B409 检查识别不一致、年份长度或倒置 ' + key + value,
                  any(label in missing for missing in issuesource.required(result)[0]))
            reject('B409 不一致、年份长度或倒置拒绝 ' + key + value,
                   report, '--source-fields', '--candidate', reason=label)

        for key, label in numeric[:2]:
            report, paths = fixture('all-negative-' + key, manual=False)
            for source in paths:
                replace_macro(source, key, '-2' if key == 'myissnumber' else '-1')
            refresh(report)
            reject('B409 各篇同为负数也不得靠一致性放行 ' + label,
                   report, '--source-fields', '--candidate', reason=label)

        report, paths = fixture('edited-report')
        source_text = paths[0].read_text(encoding='utf-8')
        original_report = report.read_text(encoding='utf-8')
        for label, before_text, forged in [('题名', '源稿题名Alpha', '伪造报告题名'),
                                           ('卷号', '卷号：19', '卷号：99'),
                                           ('终止页', '终止页码：10', '终止页码：99')]:
            assert before_text in original_report
            report.write_text(original_report.replace(before_text, forged), encoding='utf-8')
            reject('B409 手改报告' + label + '不能生成', report, '--source-fields', '--candidate', reason='检查报告')
            check('B409 手改报告拒绝后源稿不改 ' + label, paths[0].read_text(encoding='utf-8') == source_text)
        report.write_text(original_report, encoding='utf-8')

        for key, label, value in [('mytitle', '中文题名', '标题'), ('mytitleEN', '英文题名', 'Title'),
                                  ('myfirstauthor', '中文署名', '第一作者'),
                                  ('myfirstauthorEN', '英文署名', 'First Author')]:
            report, paths = fixture('missing-' + key)
            replace_macro(paths[0], key, value)
            refresh(report)
            settings = write(report.parent / '目录设置.json', json.dumps({'entryOverrides': {'Alpha': {
                'zhTitle': '旧修正补齐题名', 'enTitle': 'Old Fixed Title', 'zhAuthors': '补齐甲', 'enAuthors': 'Fixed A'
            }}}, ensure_ascii=False))
            before = settings.read_bytes()
            target = receipt(report, 'blocked')
            reject('B409 ' + label + '占位不能靠旧修正及手排兜底', report, '--source-fields', '--candidate',
                   '--result-json', target, reason=label)
            check('B409 缺题名署名拒绝后旧设置保留且无待补回执 ' + key,
                  settings.read_bytes() == before and not target.exists() and not target.parent.exists())

        report, paths = fixture('legacy-token', manual=False)
        old = prepare(report, 'legacy', source=False)
        if old.get('candidateId'):
            check('B409 旧 CLI 候选保持无 sourceStamp 兼容', 'sourceStamp' not in manifest(old))
            reject('B409 旧模式候选不能补 source-fields 直接采用', report, '--source-fields',
                   '--adopt-candidate', old['candidateId'], reason='取值方式')

        report, paths = fixture('new-issue', manual=False)
        candidate = prepare(report, 'new-issue')
        check('B409 没有旧手排也可预览候选但不创建正式目录', candidate.get('adopted') is False
              and not (report.parent / TOC_DIR).exists())
        if candidate.get('candidateId'):
            code, out, err = invoke(report, '--source-fields', '--adopt-candidate', candidate['candidateId'])
            check('B409 无旧目录时显式采用才创建双语四件套', code == 0
                  and all(value is not None for value in fixed(report).values()), err)

        report, paths = fixture('during-adoption')
        candidate = prepare(report, 'before-adoption-race')
        if candidate.get('candidateId'):
            original = fixed(report)
            fired = []
            stage = toccandidate._stage
            def stage_and_mutate(path, data, mode=0o600):
                staged = stage(path, data, mode)
                if path.parent == report.parent / TOC_DIR and not fired:
                    fired.append(True)
                    paths[0].write_text(paths[0].read_text().replace('Synthetic body.', 'Adoption race.'), encoding='utf-8')
                return staged
            target = receipt(report, 'adoption-raced')
            with mock.patch.object(toccandidate, '_stage', stage_and_mutate):
                code, out, err = invoke(report, '--source-fields', '--adopt-candidate', candidate['candidateId'],
                                        '--result-json', target)
            check('B409 采用期间正文变化必须回滚四件原件且不发布回执', code == 2
                  and bool(fired) and '稿件' in err and fixed(report) == original and not target.exists(), err)

        report, paths = fixture('during-build')
        fired = []
        def mutate_during_build():
            if not fired:
                fired.append(True)
                paths[0].write_text(paths[0].read_text().replace('Synthetic body.', 'Concurrent body.'), encoding='utf-8')
        hook = mutate_during_build
        original = fixed(report)
        target = receipt(report, 'raced')
        code, out, err = invoke(report, '--source-fields', '--candidate', '--result-json', target)
        hook = None
        check('B409 生成期间正文变化拒绝发布回执且保护正式目录', code == 2
              and '稿件' in err and not target.exists() and fixed(report) == original, err)


def case_issuefields(root: Path) -> None:
    """B-409 A：只使用隔离合成源稿，既存目录测试保留。"""
    from contextlib import contextmanager
    from unittest import mock
    if str(ENGINE) not in sys.path:
        sys.path.insert(0, str(ENGINE))
    from slcn import issuefields as fields

    print('\n── B-409 源稿元数据安全编辑 ──')
    issue = (root / 'b409-fields').resolve()
    source = issue / '01 Example' / 'Example.tex'
    original = (b'\xef\xbb\xbf' + r'''\documentclass{article}
\usepackage{SLEN}
% \newcommand{\mytitleCN}{ignored}
\newcommand{\myarticletype}{bookreview}
\newcommand{\mytitleCN} % 标题占位；假括号 }
{标题}
\newcommand{\mytitle}{Review of Logic}
\newcommand{\myfirstauthorCN}{第一作者}
\newcommand{\myfirstauthor}{Example A}
\newcommand{\mysecondauthor}{null}
\renewcommand{\mysecondauthor}{Example B}
\newcommand{\mysecondauthorCN}{null}
\newcommand{\mythirdauthor}{null}
\newcommand{\mythirdauthorCN}{null}
\newcommand{\myfourthauthor}{null}
\newcommand{\myfourthauthorCN}{null}
\newcommand{\myfifthauthor}{null}
\newcommand{\myfifthauthorCN}{null}
\newcommand{\myfirstaffiliation}{{Dept} % }
}
\begin{document}
Unrelated body: \mytitleCN % preserve every byte
\end{document}
'''.replace('\n', '\r\n').encode('utf-8'))
    source.parent.mkdir(parents=True)
    source.write_bytes(original)
    guard_calls = []

    @contextmanager
    def guard(_issue):
        guard_calls.append(_issue)
        yield

    def call(action='inspect', **kwargs):
        return fields.handle(issue, dict(action=action, folder='01 Example', **kwargs))

    def rejected(label, action='preview', **kwargs):
        before = source.read_bytes() if source.is_file() else None
        try:
            call(action, **kwargs)
        except ValueError as exc:
            check(label, bool(str(exc)) and any('\u4e00' <= c <= '\u9fff' for c in str(exc))
                  and (not source.is_file() or source.read_bytes() == before), str(exc))
        else:
            check(label, False, '未拒绝')

    with mock.patch.object(fields.issuewrite, 'issue_write_guard', guard):
        before = snapshot(issue)
        info = call()
        rows = {r['key']: r for r in info['fields']}
        digest = info['sha256']
        check('B409 英文书评双语标签及占位行可编辑', len(rows) == 7 and rows['myfirstaffiliation']['editable']
              and rows['mytitleCN']['label'] == '中文题名'
              and rows['mytitleCN']['editable'] and rows['mytitleCN']['missing']
              and rows['myfirstauthorCN']['editable'] and rows['myfirstauthorCN']['missing'])
        check('B409 有作者时按位保留 null，尾部空槽不展示', rows['mysecondauthor']['value'] == 'Example B'
              and rows['mysecondauthorCN']['value'] == 'null'
              and 'myfifthauthorCN' not in rows and 'mythirdauthor' not in rows)
        changes = dict(mytitleCN='测试 & 100% #下_划', myfirstauthorCN='测试甲')
        request = dict(sha256=digest, changes=changes)
        plan = call('preview', **request)
        check('B409 预览包含中文标签和前后值', len(plan['diff']) == 2
              and plan['diff'][0] == dict(label='中文题名', before='标题', after=changes['mytitleCN']))
        check('B409 inspect/preview 零写入且不取写锁', snapshot(issue) == before and not guard_calls)
        rejected('B409 保存必须预览确认', 'apply', **request)
        rejected('B409 确认绑定具体修改', 'apply', sha256=digest, changes={'mytitleCN': '别的题名'},
                 confirmation=plan['confirmation'])
        rejected('B409 非 inspect 必须源哈希', changes=changes)
        rejected('B409 错误哈希拒绝', sha256='0' * 64, changes=changes)
        for value in (r'\input{evil}', '{unsafe}', '$math', 'a\nb', 'a\rb', 'a\x00b', '^', '~', '', 'a\u2028b'):
            rejected('B409 不安全输入拒绝 ' + repr(value), sha256=digest, changes={'mytitleCN': value})
        check('B409 未定义的单位在编辑窗口说明处理路径', '第一作者中文机构' in info.get('notice', '') and '打开 TeX' in info['notice'])
        rejected('B409 未定义的单位不能补建', sha256=digest, changes={'myfirstaffiliationCN': 'Other'})
        rejected('B409 空修改拒绝', sha256=digest, changes={})
        saved = call('apply', **request, confirmation=plan['confirmation'])
        changed = source.read_bytes()
        expected = original.replace('{标题}'.encode(), r'{测试 \& 100\% \#下\_划}'.encode()).replace(
            '{第一作者}'.encode(), '{测试甲}'.encode())
        check('B409 保存仅动选定值，BOM/CRLF/注释/正文不变', changed == expected)
        check('B409 保存原子备份与新哈希', Path(saved['backup']).is_absolute()
              and Path(saved['backup']).read_bytes() == original and saved['sha256'] == fields._hash(changed))
        check('B409 保存后可恢复且转义纯文本回显', call()['canRestore']
              and call()['fields'][0]['value'] == changes['mytitleCN'] and len(guard_calls) == 1)
        rejected('B409 旧预览不得再次保存', 'apply', **request, confirmation=plan['confirmation'])
        before_restore = snapshot(issue)
        undo = call('restorePreview', sha256=saved['sha256'])
        check('B409 恢复先预览且不写锁', len(undo['diff']) == 2 and snapshot(issue) == before_restore
              and len(guard_calls) == 1)
        rejected('B409 恢复必须确认', 'restore', sha256=saved['sha256'])
        restored = call('restore', sha256=saved['sha256'], confirmation=undo['confirmation'])
        check('B409 恢复逐字节原件且备份恢复前版本', source.read_bytes() == original
              and Path(restored['backup']).read_bytes() == changed and not call()['canRestore'])
        rejected('B409 不支持递归恢复旧历史', 'restorePreview', sha256=digest)

        # Successive saves restore the immediately preceding successful version only.
        def save_title(title):
            req = dict(sha256=call()['sha256'], changes={'mytitleCN': title})
            return call('apply', **req, confirmation=call('preview', **req)['confirmation'])
        save_title('第一次')
        first = source.read_bytes()
        second = save_title('第二次')
        undo = call('restorePreview', sha256=second['sha256'])
        call('restore', sha256=second['sha256'], confirmation=undo['confirmation'])
        check('B409 只恢复上次成功保存', source.read_bytes() == first and not call()['canRestore'])
        last = save_title('第三次')
        external = source.read_bytes() + b'% external\r\n'
        source.write_bytes(external)
        check('B409 外改后不可恢复', not call()['canRestore'])
        rejected('B409 外改后的新哈希也不能恢复', 'restorePreview', sha256=call()['sha256'])
        source.write_bytes(original)
        req = dict(sha256=digest, changes={'mytitleCN': '并发测试'})
        plan = call('preview', **req)
        source.write_bytes(original)  # Same content, changed identity timestamps.
        rejected('B409 同字节外写使预览失效', 'apply', **req, confirmation=plan['confirmation'])
        plan = call('preview', **req)
        @contextmanager
        def concurrent_guard(_issue):
            source.write_bytes(original + b'% raced\r\n')
            yield
        with mock.patch.object(fields.issuewrite, 'issue_write_guard', concurrent_guard):
            try:
                call('apply', **req, confirmation=plan['confirmation'])
            except ValueError:
                check('B409 写锁内重新检查并发变动', source.read_bytes().endswith(b'% raced\r\n'))
            else:
                check('B409 写锁内重新检查并发变动', False)
        source.write_bytes(original)
        req = dict(sha256=digest, changes={'mytitleCN': '失败测试'})
        plan = call('preview', **req)
        atomic = fields._atomic
        def fail_record(path, data, *args, **kwargs):
            if path == fields._state_path(source):
                raise OSError('synthetic record failure')
            return atomic(path, data, *args, **kwargs)
        with mock.patch.object(fields, '_atomic', fail_record):
            rejected('B409 状态写入失败回滚源稿', 'apply', **req, confirmation=plan['confirmation'])

        # Editing one field must never reserialize the rest of a real template.
        rich = r'''\newcommand{\branch}{\iffieldequalstr{langid}{english}{A}{B}}
\newcommand{\myarticletype}{bookreview}
\newcommand{\mytitleCN}{\textit{题名}}
\newcommand{\mytitle}{\Large Logic\\---On \emph{A Book} and $x$}
\newcommand{\myfirstauthorCN}{测试甲}
\newcommand{\myfirstauthor}{Example A}
\newcommand{\myfirstaffiliationCN}{单位一
\\另一单位}
\newcommand{\myfirstaffiliation}{% keep this comment
{Unit A} \\
\small {Unit B}
}
\newcommand{\myfirstemail}{xxxx@xxxx.xxx}
\newcommand{\mysecondauthor}{null}
\newcommand{\mysecondaffiliation}{Unused}
\newcommand{\reviewbooktitle}{\emph{Book}, 2000}
\newcommand{\myabstract}{Ignored}
\begin{document}
\mytitle
\end{document}'''.replace('\n', '\r\n').encode()
        source.write_bytes(rich)
        info = call()
        keys = {r['key']: r for r in info['fields']}
        check('B409 四参数分支不误锁，常用格式与行内数学可编辑',
              len(keys) == 8 and all(r['editable'] for r in keys.values())
              and keys['mytitle']['value'] == r'Logic\\---On \emph{A Book} and $x$'
              and keys['mytitleCN']['value'] == r'\textit{题名}')
        check('B409 书评只展示适用字段，提醒定位作者与单位行',
              {r['key'] for r in keys.values() if r['missing']} == {'myfirstaffiliationCN', 'myfirstemail'}
              and keys['myfirstaffiliationCN']['group'] == '第一作者'
              and keys['myfirstaffiliation']['value'] == 'Unit A\nUnit B'
              and keys['reviewbooktitle']['kind'] == 'book' and 'myabstract' not in keys
              and 'mysecondaffiliation' not in keys)
        for bad in (r'\emph{\input{a}}', r'\emph{open', r'\newcommand{\x}{bad}', r'\foo',
                    r'$x^$', r'$x', r'$\write18{a}$', r'\\[3cm]', r'\iffieldequalstr{a}{b}{c}{d}',
                    r'\Large More', r'\zihao{-3}Test', r'\zihao{\unknown}', r'\emph{^^41}', r'${a$}', r'\emph{a}\end{document}'):
            rejected('B409 不安全题名拒绝 ' + repr(bad), sha256=info['sha256'], changes={'mytitle': bad})
        for key, bad in [('myfirstemail', r'\input{a}'), ('myfirstemail', 'a\nb'),
                         ('myfirstaffiliation', 'A\n\nB'), ('myfirstaffiliationCN', r'\def\x{A}'),
                         ('mysecondaffiliation', 'Hidden'), ('myabstract', 'Hidden'),
                         ('reviewbooktitle', r'\input{book}')]:
            rejected('B409 非题名字段保护 ' + key, sha256=info['sha256'], changes={key: bad})
        changes = dict(mytitle=r'Logic\\---On \emph{Book B} and $p \to q_1$',
                       myfirstaffiliationCN='合成甲', myfirstaffiliation='Unit A\nUnit C\nUnit D',
                       myfirstemail='first_editor@example.invalid', reviewbooktitle=r'\emph{Book}, 2001')
        req = dict(sha256=info['sha256'], changes=changes)
        preview = call('preview', **req)
        check('B409 只对比实际提交五项，预览不写源稿', len(preview['diff']) == 5 and source.read_bytes() == rich)
        saved = call('apply', **req, confirmation=preview['confirmation'])
        expected = rich.replace(keys['mytitle']['value'].encode(), changes['mytitle'].encode()).replace(
            '单位一\r\n\\\\另一单位'.encode(), '合成甲'.encode()).replace(
            b'{Unit B}', rb'{Unit C}\\{Unit D}').replace(b'xxxx@xxxx.xxx', rb'first\_editor@example.invalid').replace(
            b'2000', b'2001')
        check('B409 五项编辑逐字节核对原有字号、单位格式、注释、行尾', source.read_bytes() == expected)
        keys = {r['key']: r for r in call()['fields']}
        check('B409 单位邮箱重读不再提醒，新增单位逐行显示',
              not any(r['missing'] for r in keys.values()) and all(keys[k]['value'] == v for k, v in changes.items()))
        undo = call('restorePreview', sha256=saved['sha256'])
        call('restore', sha256=saved['sha256'], confirmation=undo['confirmation'])
        check('B409 多项恢复对比与逐字节还原', len(undo['diff']) == 5 and source.read_bytes() == rich)

        source.write_text(r'''\newcommand{\mytitle}{合成}
\newcommand{\mytitleEN}{Test}
\newcommand{\myfirstauthor}{甲}
\newcommand{\myfirstauthorEN}{A}
\newcommand{\myfirstaffiliation}{单位1（到系所）}
\newcommand{\myfirstaffiliationEN}{English}
\newcommand{\myabstract}{摘要}
\newcommand{\myabstractEN}{Abstract}
\newcommand{\mykeywords}{关键词}
\newcommand{\reviewbooktitle}{Ignored}
\begin{document}\end{document}''', encoding='utf-8')
        info = call()
        keys = {r['key']: r for r in info['fields']}
        check('B409 中文稿单位方向、摘要与关键词按模板', keys['myfirstaffiliation']['missing']
              and keys['myfirstaffiliationEN']['label'] == '第一作者英文单位'
              and 'reviewbooktitle' not in keys and all(keys[k]['editable'] and keys[k]['missing']
                  for k in ('myabstract', 'myabstractEN', 'mykeywords')))
        changes = {'myabstract': '内容', 'myabstractEN': 'Summary', 'mykeywords': '词一；词二',
                   'myfirstaffiliation': '纯文本 & 单位\n第二单位'}
        req = dict(sha256=info['sha256'], changes=changes)
        call('apply', **req, confirmation=call('preview', **req)['confirmation'])
        check('B409 中文稿普通字段可重读', all(r['value'] == changes[r['key']] for r in call()['fields']
              if r['key'] in changes))

        # Conservative parsing counterexamples: no command execution or blind rewrite.
        variants = [
            ('复杂命令', r'\newcommand{\mytitleCN}{\textit{\custom{标题}}}'),
            ('复杂数学', r'\newcommand{\mytitleCN}{$\custom{x}$}'),
            ('重复定义', r'\newcommand{\mytitleCN}{标题}\renewcommand{\mytitleCN}{别名}'),
            ('参数宏', r'\newcommand{\mytitleCN}[1]{标题}'),
            ('条件宏', r'\iftrue\newcommand{\mytitleCN}{标题}\fi'),
            ('嵌套宏', r'\newcommand{\wrapper}{\newcommand{\mytitleCN}{标题}}'),
            ('其他定义', r'\newcommand{\mytitleCN}{标题}\def\mytitleCN{别名}'),
            ('混合语种', r'\newcommand{\mytitleCN}{标题}\newcommand{\mytitleEN}{Title}'),
            ('修改类别码', r'\catcode`\%=12 \newcommand{\mytitleCN}{标题}'),
        ]
        for label, definition in variants:
            source.write_text(definition + '\n\\begin{document}\n\\end{document}', encoding='utf-8')
            info = call()
            row = next(r for r in info['fields'] if r['key'] == 'mytitleCN')
            check('B409 ' + label + '只读', not row['editable'])
            rejected('B409 ' + label + '拒写', sha256=info['sha256'], changes={'mytitleCN': 'New'})
        source.write_text(r'''\newcommand{\mytitle}{{中文题名}}
\newcommand{\mytitleEN}{English Title}
\newcommand{\myfirstauthor}{{\kaishu 测试甲}}
\newcommand{\myfirstauthorEN}{Example A}
\begin{document}
\end{document}''', encoding='utf-8')
        info = call()
        check('B409 中文模板语义和安全嵌套分组', info['fields'][0]['key'] == 'mytitle'
              and info['fields'][0]['value'] == '中文题名' and info['fields'][2]['editable'])
        req = dict(sha256=info['sha256'], changes={'myfirstauthor': '测试乙'})
        call('apply', **req, confirmation=call('preview', **req)['confirmation'])
        check('B409 保留 kaishu 与嵌套括号', r'{\kaishu 测试乙}' in source.read_text(encoding='utf-8'))
        # Optional author pairs are hidden only beyond the final actual author.
        minimal = r'''\newcommand{\mytitle}{Review}
\newcommand{\mytitleCN}{标题}
\newcommand{\myfirstauthor}{Example A}
\newcommand{\myfirstauthorCN}{第一作者}
'''
        ending = '\n\\begin{document}\n\\end{document}'
        for optional in ('', r'\newcommand{\mysecondauthor}{null}\newcommand{\mysecondauthorCN}{null}',
                         r'\newcommand{\myfifthauthor}{null}'):
            source.write_text(minimal + optional + ending, encoding='utf-8')
            info = call()
            check('B409 双方 null 或无定义的可选作者不展示不待补', len(info['fields']) == 4)
        gap = (minimal + r'\newcommand{\mysecondauthor}{null}'
               + r'\newcommand{\mysecondauthorCN}{null}'
               + r'\newcommand{\myfourthauthor}{Example D}'
               + r'\newcommand{\myfourthauthorCN}{null}')
        source.write_text(gap + ending, encoding='utf-8')
        info = call()
        keys = {r['key']: r for r in info['fields']}
        check('B409 后序作者存在时保留中间空位并提示', len(keys) == 10
              and keys['mysecondauthor']['missing'] and keys['mythirdauthor']['missing']
              and keys['myfourthauthorCN']['missing'] and '中间作者空位' in info.get('notice', ''))
        req = dict(sha256=info['sha256'], changes={'myfourthauthor': 'null'})
        saved = call('apply', **req, confirmation=call('preview', **req)['confirmation'])
        undo = call('restorePreview', sha256=saved['sha256'])
        check('B409 最后一位清空后隐藏且恢复对照不丢字段', len(call()['fields']) == 4
              and any(r['before'] == 'null' and r['after'] == 'Example D' for r in undo['diff']))

        for prefix in ('\n', '\n\\kaishu\n', '\n\\zihao{-4}\\kaishu\n',
                       '\n\\fontsize{12pt}{14pt}\\selectfont\n'):
            title = '{' + prefix + '标题\n}'
            author = '{' + prefix + '{第一作者}\n}'
            text = minimal.replace('{标题}', title).replace('{第一作者}', author) + ending
            source.write_text(text, encoding='utf-8')
            info = call()
            keys = {r['key']: r for r in info['fields']}
            check('B409 书评换行及明确字号楷书前缀可编辑 ' + repr(prefix),
                  keys['mytitleCN']['editable'] and keys['myfirstauthorCN']['editable']
                  and keys['mytitleCN']['value'] == '标题' and keys['myfirstauthorCN']['value'] == '第一作者')
            req = dict(sha256=info['sha256'], changes={'mytitleCN': '新标题', 'myfirstauthorCN': '测试乙'})
            call('apply', **req, confirmation=call('preview', **req)['confirmation'])
            check('B409 书评保存只动文字保留换行与字体命令 ' + repr(prefix),
                  source.read_text(encoding='utf-8') == text.replace('标题', '新标题').replace('第一作者', '测试乙'))
        source.write_text(minimal.replace('{标题}', r'{\zihao{\unsafe}标题}') + ending, encoding='utf-8')
        check('B409 动态字号参数仍只读', not next(r for r in call()['fields'] if r['key'] == 'mytitleCN')['editable'])
        source.write_text(r'\newcommand{\oldtitle}{Legacy only}', encoding='utf-8')
        legacy = call()
        check('B409 无法安全解析的旧模板仍可打开源稿', legacy['path'] == str(source)
              and legacy['fields'] == [] and bool(legacy.get('notice')))
        rejected('B409 旧模板不安全字段不可写', sha256=legacy['sha256'], changes={'mytitle': 'New'})

        source.write_bytes(b'\xff\\begin{document}')
        fallback = call()
        check('B409 非 UTF8 仍返回打开路径和提示', fallback['path'] == str(source)
              and not fallback['fields'] and bool(fallback.get('notice')))
        rejected('B409 非 UTF8 写入中文报错', sha256=fallback['sha256'], changes={'mytitle': 'New'})
        source.write_bytes(original)
        for bad in ('../01 Example', '/01 Example', '01 Example/child', '01 Example\\child', 'Example', '01 ..'):
            try:
                fields.handle(issue, {'action': 'inspect', 'folder': bad})
            except ValueError:
                check('B409 目录越界拒绝 ' + bad, True)
            else:
                check('B409 目录越界拒绝 ' + bad, False)
        extra = write(source.parent / 'Other.tex', '% synthetic ambiguity')
        rejected('B409 多源稿歧义拒绝', 'inspect')
        extra.unlink()
        target = root / 'external-synthetic.tex'
        target.write_bytes(original)
        source.unlink()
        source.symlink_to(target)
        rejected('B409 文件链接拒绝', 'inspect')
        source.unlink()
        os.link(target, source)
        rejected('B409 硬链接拒绝', 'inspect')
        source.unlink()
        source.write_bytes(original)
        linked_issue = root / 'linked-issue'
        linked_issue.symlink_to(issue, target_is_directory=True)
        try:
            fields.handle(linked_issue, {'action': 'inspect', 'folder': '01 Example'})
        except ValueError:
            check('B409 期目录链接拒绝', True)
        else:
            check('B409 期目录链接拒绝', False)
        check('B409 链接目标合成文件不变', target.read_bytes() == original)

    # Exercise the real coordinator with an explicitly isolated state directory.
    state = (root / 'b409-locks').resolve()
    with mock.patch.dict(os.environ, {'SLCN_ISSUE_STATE_DIR': str(state)}):
        info = call()
        req = dict(sha256=info['sha256'], changes={'mytitleCN': '真实锁隔离测试'})
        plan = call('preview', **req)
        check('B409 真协调器预览不创建状态', not state.exists())
        call('apply', **req, confirmation=plan['confirmation'])
        check('B409 真协调器仅写隔离锁目录', state.is_dir() and call()['canRestore'])
        saved_backup, record = fields._recovery(source, source.read_bytes())
        backup = fields._state_path(source).parent / record['backup']
        backup.write_bytes(saved_backup + b'% damaged backup')
        check('B409 备份损坏不可恢复', not call()['canRestore'])
        rejected('B409 备份损坏拒绝恢复预览', 'restorePreview', sha256=call()['sha256'])
        backup.write_bytes(saved_backup)
        state_file = fields._state_path(source)
        state_file.write_text('{broken', encoding='utf-8')
        rejected('B409 恢复记录损坏中文拒绝', 'restorePreview', sha256=call()['sha256'])


def case_issuefields_atomic(root: Path) -> None:
    """Synthetic failures on both sides of replacement; never adopt external inodes."""
    import stat
    from unittest import mock
    from slcn import issuefields as fields

    original = rb'''\newcommand{\mytitle}{Original}
\newcommand{\mytitleEN}{English}
\newcommand{\myfirstauthor}{Example}
\newcommand{\myfirstauthorEN}{Example}
\begin{document}
Unchanged body.
\end{document}
'''
    print('\n── B409 原子替换后失败与安全回滚 ──')

    def setup(label, prior=False, restore=False):
        issue = root / ('atomic-' + label)
        source = issue / '01 Synthetic' / 'Synthetic.tex'
        source.parent.mkdir(parents=True)
        source.write_bytes(original)

        def call(action='inspect', **kw):
            return fields.handle(issue, dict(action=action, folder='01 Synthetic', **kw))

        def prepare(title):
            req = dict(sha256=call()['sha256'], changes={'mytitle': title})
            return dict(req, confirmation=call('preview', **req)['confirmation'])

        if prior:
            call('apply', **prepare('First'))
        before = source.read_bytes()
        if restore:
            request = dict(sha256=call()['sha256'])
            request['confirmation'] = call('restorePreview', **request)['confirmation']
            after, _ = fields._recovery(source, before)
        else:
            request = prepare('Second')
            after = fields._changes(before, request['changes'])[0]
        return source, call, request, before, after

    def failure(call, request, *, restore=False):
        try:
            call('restore' if restore else 'apply', **request)
        except ValueError as exc:
            check('B409 故障不能伪报成功且错误为中文', any('\u4e00' <= c <= '\u9fff' for c in str(exc)))
            return str(exc)
        check('B409 注入故障必须报告失败', False)
        return ''

    real_fsync = fields.os.fsync
    real_atomic = fields._atomic
    real_replace = fields.os.replace

    # A source-directory fsync error must undo saves and restores, preserving
    # any previous usable recovery record against the new rollback inode.
    if os.name != 'nt':
        for label, prior, restoring in [('first-save', False, False),
                                         ('next-save', True, False), ('restore', True, True)]:
            source, call, req, before, after = setup(label, prior, restoring)
            fired = []

            def fail_directory(fd):
                if not fired and stat.S_ISDIR(os.fstat(fd).st_mode) and source.read_bytes() == after:
                    fired.append(True)
                    raise OSError('synthetic source directory fsync failure')
                return real_fsync(fd)

            with mock.patch.object(fields.os, 'fsync', fail_directory):
                failure(call, req, restore=restoring)
            check('B409 ' + label + ' 目录 fsync 故障已注入且源稿逐字节回滚',
                  bool(fired) and source.read_bytes() == before)
            check('B409 ' + label + ' 回滚后恢复可用性与失败前一致', call()['canRestore'] == prior)
            check('B409 ' + label + ' 持久备份含失败前字节',
                  any(p.read_bytes() == before for p in fields._state_path(source).parent.glob('*.bak')))
            if prior:
                undo = dict(sha256=call()['sha256'])
                undo['confirmation'] = call('restorePreview', **undo)['confirmation']
                call('restore', **undo)
                check('B409 ' + label + ' 原有恢复记录仍可实际恢复',
                      source.read_bytes() == original and not call()['canRestore'])

        # A record replacement can also succeed before its directory sync fails.
        source, call, req, before, after = setup('record-fsync', True)
        state = fields._state_path(source)
        old_state = state.read_bytes()
        fired = []

        def fail_record_directory(fd):
            if (not fired and stat.S_ISDIR(os.fstat(fd).st_mode)
                    and state.read_bytes() != old_state):
                fired.append(True)
                raise OSError('synthetic record directory fsync failure')
            return real_fsync(fd)

        with mock.patch.object(fields.os, 'fsync', fail_record_directory):
            failure(call, req)
        _, rebound = fields._recovery(source, source.read_bytes())
        check('B409 记录替换后 fsync 失败回滚并保留旧备份指向', bool(fired)
              and source.read_bytes() == before and call()['canRestore']
              and rebound['backup'] == json.loads(old_state)['backup'])

        # Persistent rollback I/O failure must expose the backup and uncertainty.
        source, call, req, before, after = setup('persistent-fsync')
        fired = []

        def fail_source_directory(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode) and (fired or source.read_bytes() == after):
                fired.append(True)
                raise OSError('synthetic persistent directory failure')
            return real_fsync(fd)

        with mock.patch.object(fields.os, 'fsync', fail_source_directory):
            message = failure(call, req)
        check('B409 回滚也失败明确提示检查与备份，不吞原始错误', len(fired) == 2
              and '自动回滚未能安全完成' in message and '检查源稿和恢复记录' in message
              and str(fields._state_path(source).parent) in message)

        for same_bytes, restoring in ((False, False), (True, False), (False, True), (True, True)):
            source, call, req, before, after = setup('external-' + str((same_bytes, restoring)),
                                                     restoring, restoring)
            external = after if same_bytes else after + b'% external replacement\n'
            identity = []

            def external_directory(fd):
                if not identity and stat.S_ISDIR(os.fstat(fd).st_mode) and source.read_bytes() == after:
                    other = source.parent / 'external.tmp'
                    other.write_bytes(external)
                    real_replace(other, source)
                    identity.append(fields._read(source)[1])
                    raise OSError('synthetic failure with external replacement')
                return real_fsync(fd)

            with mock.patch.object(fields.os, 'fsync', external_directory):
                message = failure(call, req, restore=restoring)
            check('B409 目录 fsync 失败不回滚外部替换（同字节/恢复=' + str((same_bytes, restoring)) + '）',
                  bool(identity) and fields._read(source) == (external, identity[0])
                  and '自动回滚未能安全完成' in message and not call()['canRestore'])

    source, call, req, before, after = setup('post-read', True)
    real_read = fields._read
    fired = []

    def fail_post_read(path):
        if path == source and not fired and source.read_bytes() == after:
            fired.append(True)
            raise OSError('synthetic first post-replace read failure')
        return real_read(path)

    with mock.patch.object(fields, '_read', fail_post_read):
        failure(call, req)
    check('B409 替换后的首次读取失败仍能用写入身份回滚', bool(fired)
          and source.read_bytes() == before and call()['canRestore'])

    source, call, req, before, after = setup('record-external', True)
    state = fields._state_path(source)
    state_bytes = state.read_bytes()
    identity = []

    def external_record(path, data, *args, **kw):
        if path == state and not identity:
            other = state.parent / 'external.tmp'
            other.write_bytes(state_bytes)
            real_replace(other, state)
            identity.append(fields._read(state)[1])
            raise OSError('synthetic same-byte external recovery record replacement')
        return real_atomic(path, data, *args, **kw)

    with mock.patch.object(fields, '_atomic', external_record):
        message = failure(call, req)
    check('B409 不重绑同字节但外部替换的恢复记录，明确报告检查备份', bool(identity)
          and source.read_bytes() == before and fields._read(state) == (state_bytes, identity[0])
          and not call()['canRestore'] and '检查源稿和恢复记录' in message and '备份：' in message)

    # Even after our initial equality check, rollback itself must recheck expected.
    source, call, req, before, after = setup('rollback-race')
    identity = []

    def rollback_race(path, data, *args, **kw):
        if path == source and data == before and kw.get('expected') is not None:
            other = source.parent / 'external.tmp'
            other.write_bytes(after)
            real_replace(other, source)
            identity.append(fields._read(source)[1])
        if path == fields._state_path(source):
            raise OSError('synthetic record failure')
        return real_atomic(path, data, *args, **kw)

    with mock.patch.object(fields, '_atomic', rollback_race):
        message = failure(call, req)
    check('B409 回滚 expected 拒绝检查后的同字节外部替换', bool(identity)
          and fields._read(source) == (after, identity[0]) and '自动回滚未能安全完成' in message)

    # os.replace itself may have changed the destination before raising.
    source, call, req, before, after = setup('replace-raises', True)
    fired = []

    def replaced_then_failed(src, dst, **kw):
        result = real_replace(src, dst, **kw)
        if not fired and str(dst) in (source.name, str(source)):
            fired.append(True)
            raise OSError('synthetic exception after successful replace')
        return result

    with mock.patch.object(fields.os, 'replace', replaced_then_failed):
        failure(call, req)
    check('B409 replace 已完成但抛错也回滚并保留恢复', bool(fired)
          and source.read_bytes() == before and call()['canRestore'])

    # Failure before replacement must leave the old source and record untouched.
    source, call, req, before, after = setup('pre-replace', True)
    previous = fields._read(source)
    state_before = fields._read(fields._state_path(source))
    fired = []

    def fail_before_replace(src, dst, **kw):
        if not fired and str(dst) in (source.name, str(source)):
            fired.append(True)
            raise OSError('synthetic exception before replace')
        return real_replace(src, dst, **kw)

    with mock.patch.object(fields.os, 'replace', fail_before_replace):
        failure(call, req)
    check('B409 替换前失败不回写源稿或恢复记录', bool(fired) and fields._read(source) == previous
          and fields._read(fields._state_path(source)) == state_before and call()['canRestore'])

    # Restoring the prior version may fail while deleting its consumed record.
    for removed in (False, True):
        source, call, req, before, after = setup('unlink-' + str(removed), True, True)
        state = fields._state_path(source)
        real_unlink = Path.unlink
        fired = []

        def fail_unlink(path, *args, **kw):
            if path == state and not fired:
                fired.append(True)
                if removed:
                    real_unlink(path, *args, **kw)
                raise OSError('synthetic restore record deletion failure')
            return real_unlink(path, *args, **kw)

        with mock.patch.object(Path, 'unlink', fail_unlink):
            failure(call, req, restore=True)
        check('B409 恢复删除记录失败回滚并保留可用恢复（已删=' + str(removed) + '）',
              bool(fired) and source.read_bytes() == before and call()['canRestore'])


def main() -> int:
    from unittest import mock

    print("B-375 toc --preview templateSource（D5）")
    # macOS 的临时路径可能经过 /var 链接；仅解析测试新建的根，不解析稿件子路径。
    root = Path(tempfile.mkdtemp(prefix="slcn_b375_preview_src_")).resolve(strict=True)
    try:
        with mock.patch.dict(os.environ, {"SLCN_ISSUE_STATE_DIR": str(root / "test-locks")}):
            case_builtin(root)
            case_explicit(root)
            case_previous(root)
            case_current(root)
            case_candidate(root)
            case_source_fields(root)
            case_issuefields(root)
            case_issuefields_atomic(root)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    print("\n" + "=" * 64)
    if _fails:
        print(f"失败 {len(_fails)} 项（共 {_passed + len(_fails)} 项）："
              + "；".join(_fails[:8]))
        return 1
    print(f"全部 {_passed} 项断言通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
