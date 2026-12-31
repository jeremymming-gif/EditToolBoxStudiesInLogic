"""目录侧的著录修正。手排 TeX 仅作为文本建议来源，不能授权覆盖或执行。"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING

from . import infocheck, latex

if TYPE_CHECKING:
    from .toc import TocEntry

LABELS = {'zhTitle': '中文题名', 'enTitle': '英文题名', 'zhAuthors': '中文署名', 'enAuthors': '英文署名'}
_EMPTY = re.compile(r'^(?:空|无|题目|标题|在这里填上你的标题|Insert Your Title Here|作者|第[一二三四五]作者|姓名|标题待补|待[补填].*|【未识别.*|'
                    r'none|null|title|author|(?:first|second|third|fourth|fifth) author|tbd|n/a|[-?？…]+)$', re.I)
ROLES = ('first', 'second', 'third', 'fourth', 'fifth')
ORDINALS = ('第一', '第二', '第三', '第四', '第五')


def _join_title_lines(value: str) -> str:
    """物理换行按文字上下文折叠；中文之间不插空格，拉丁词之间不粘连。"""
    def join(match):
        if match.start() and value[match.start() - 1] == '\\':
            return ''
        # 断点可能紧跟格式组的右括号，或位于下一个格式组之前。
        left = value[:match.start()].rstrip('}')[-1:]
        right = re.match(r'(?:\\[A-Za-z]+\s*\{)*([\u3400-\u9fff])', value[match.end():])
        return '' if right and '\u3400' <= left <= '\u9fff' else ' '

    return re.sub(r'[^\S\r\n]*[\r\n]+\s*', join, value).strip()


def title_tex(value: str) -> str:
    r"""检查详情与独立候选共用的题名；仅去正文排版，仍须经 tocflow 白名单。"""
    value = _join_title_lines(value)
    # 逐个控制序列匹配，不能把 \\large 中的第二个反斜杠当作字号。
    token = re.compile(
        r'\\zihao\s*\{\s*-?[0-8]\s*\}'
        r'|\\fontsize\s*\{\s*\d+(?:\.\d+)?(?:pt|bp)?\s*\}'
        r'\s*\{\s*\d+(?:\.\d+)?(?:pt|bp)?\s*\}'
        r'|\\\\\*?(?:\s*\[\s*-?\d+(?:\.\d+)?(?:pt|bp|mm|cm|em|ex)\s*\])?'
        r'|\\(?:[A-Za-z]+|.)')
    sizes = {'tiny', 'scriptsize', 'footnotesize', 'small', 'normalsize',
             'large', 'Large', 'LARGE', 'huge', 'Huge', 'selectfont'}

    def replace(match):
        cmd = match[0][1:]
        if cmd in sizes or cmd.startswith(('zihao{', 'fontsize{')) or re.match(r'(?:zihao|fontsize)\s+\{', cmd):
            return ''
        if cmd.startswith('\\') or cmd == 'newline':
            return '\n'
        if cmd == 'hbox':
            return r'\textrm'
        return match[0]

    return ' '.join(_join_title_lines(token.sub(replace, value)).split())


def title_text(value: str) -> str:
    """将共用题名转成只读文字；未知命令原样显露，绝不吞掉其参数。"""
    from .tocflow import _FORMAT

    value = infocheck.decode_author_accents(title_tex(value))
    # 常见简单分式/根式先转为文本，保留运算结构而不是拼成相邻变量。
    for _ in range(40):
        previous = value
        value = re.sub(r'\\frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}', r'(\1)/(\2)', value)
        value = re.sub(r'\\sqrt\s*\{([^{}]*)\}', r'√(\1)', value)
        if value == previous:
            break
    # 行内数学保留变量、上下标和运算关系；不为显示而执行 TeX。
    symbols = dict(zip(
        'alpha beta gamma delta epsilon theta lambda mu pi rho sigma phi psi omega Gamma Delta Theta Lambda Pi Sigma Phi Psi Omega'.split(),
        'α β γ δ ε θ λ μ π ρ σ φ ψ ω Γ Δ Θ Λ Π Σ Φ Ψ Ω'.split()))
    symbols.update({'forall': '∀', 'exists': '∃', 'neg': '¬', 'lnot': '¬',
                    'land': '∧', 'wedge': '∧', 'lor': '∨', 'vee': '∨',
                    'to': '→', 'rightarrow': '→', 'leftarrow': '←',
                    'leftrightarrow': '↔', 'Rightarrow': '⇒', 'Leftarrow': '⇐',
                    'Leftrightarrow': '⇔', 'in': '∈', 'notin': '∉', 'leq': '≤',
                    'geq': '≥', 'neq': '≠', 'times': '×', 'cdot': '·',
                    'infty': '∞', 'vdash': '⊢', 'models': '⊨',
                    'edash': '—', 'textemdash': '—', 'cndash': '–', 'textendash': '–',
                    'LaTeX': 'LaTeX', 'TeX': 'TeX'})

    def replace(match):
        cmd = match[0][1:]
        if cmd in _FORMAT - {'sqrt', 'bar', 'hat', 'tilde', 'vec', 'dot', 'ddot', 'overline'}:
            return ''
        if cmd in {'%', '&', '#', '_', '$', '{', '}'}:
            return cmd
        if cmd in {',', ';', ':', '!', ' '}:
            return ' '
        return symbols.get(cmd, match[0])

    # Remove structural braces/dollars before unescaping literal delimiters.
    parts = re.split(r'(\\(?:[A-Za-z]+|.))', value)
    text = ''.join(replace(match) if (match := re.fullmatch(r'\\(?:[A-Za-z]+|.)', part))
                   else part.replace('{', '').replace('}', '').replace('$', '').replace('~', ' ')
                   for part in parts)
    return ' '.join(text.replace('---', '—').replace('--', '–').split())


def prepare_titles(entry: TocEntry, block: list[str], edits=None) -> None:
    """仅用于检查与独立候选，不改变旧模板/CLI 的 parse_entry 语义。"""
    from . import toc

    for line in block:
        match = toc._REPORT_TITLE_RE.match(line)
        if not match:
            continue
        key, attr = ('zhTitle', 'chineseTitle') if '中文标题' in match[0] else ('enTitle', 'englishTitle')
        if key not in (edits or {}):
            raw = line[match.end():].strip()
            setattr(entry, attr, '' if raw == 'None' else title_tex(raw))
    if entry.chineseTitle and entry.englishTitle:
        entry.titleParseFailed = False


def source_macros(text: str) -> dict:
    """仅读模板定义，不执行 TeX；坏定义不妨碍其他字段提取。"""
    macros = {}
    for match in latex._MACRO_RE.finditer(text):
        if latex._comment_pos_on_line(text, match.start()) is not None:
            continue
        name = match['name_braced'] or match['name_bare']
        start = latex.skip_ws_comments(text, match.end())
        if text[start:start + 1] != '{':
            continue
        try:
            end = latex.match_brace(text, start)
        except ValueError:
            continue
        macros[name] = (latex.strip_comments(text[start + 1:end]).strip(),
                        text.count('\n', 0, match.start()))
    return macros


def source_language(macros: dict) -> str:
    """后缀决定副语种；无双语宏的旧稿才回退到主标题文字。"""
    bilingual = [k for k in macros if re.fullmatch(
        r'my(?:title|(?:first|second|third|fourth|fifth)author)(?:CN|EN)', k)]
    if any(k.endswith('CN') for k in bilingual):
        return 'en'
    if any(k.endswith('EN') for k in bilingual):
        return 'zh'
    title = macros.get('mytitle', ('', 0))[0]
    return 'en' if title and infocheck.no_chinese(title) else 'zh'


def source_fields(macros: dict) -> dict[int, list[tuple[str, str, str]]]:
    """报告字段的行位置、ArticleInfo 属性和值，保持源稿顺序。"""
    main = source_language(macros)
    events = {}
    for name, (raw, line) in macros.items():
        match = re.fullmatch(r'my(title|(?:first|second|third|fourth|fifth)author)(EN|CN)?', name)
        if not match:
            continue
        stem, suffix = match.groups()
        lang = {'EN': 'en', 'CN': 'zh'}.get(suffix, main)
        if stem == 'title':
            attr = 'chineseTitle' if lang == 'zh' else 'englishTitle'
            label = '中文标题' if lang == 'zh' else '英文标题'
            value = _join_title_lines(raw)
        else:
            role = stem[:-6]
            # 可选作者的预置 null 不写成一位假作者；另一语种使用时由 row 检出。
            if role != 'first' and raw.strip().lower() == 'null':
                continue
            # 历史 txt/JSON 的空可选行写在英文键下；空值无署名语义，保留字节契约。
            if role != 'first' and not raw and not suffix:
                lang = 'en'
            attr = role + ('AuthorChinese' if lang == 'zh' else 'AuthorEnglish')
            label = ORDINALS[ROLES.index(role)] + ('作者中文' if lang == 'zh' else '作者英文')
            value = infocheck._author_value('{' + raw + '}')
        events.setdefault(line, []).append((label, attr, value))
    return events


def metadata_alerts(macros: dict) -> dict[str, str]:
    """按模板提醒次要元数据，不进入目录硬缺项，不推断姓名。"""
    from . import toc

    warnings = {}
    main = source_language(macros)
    def value(name):
        return toc.clean_author_en(macros.get(name, ('', 0))[0])

    def remind(name, label):
        text = value(name)
        placeholder = re.fullmatch(
            r'(?:摘要|关键词|单位[一二三四五]?|电子邮箱|邮箱|abstract|keywords?|'
            r'affiliation\s*\d*|another affiliation|(?:first|second|third|fourth|fifth) affiliation|'
            r'(?:e-?mail(?: address)?|email@example\.com)|'
            r'Insert your abstract here\.?|本文讨论了一个非常重要的问题|'
            r'关键；很关键；非常关键；关键得不得了|'
            r'The information of the book reviewed by the author)', text, re.I)
        parts = [toc.clean_author_en(part) for part in
                 macros.get(name, ('', 0))[0].split(r'\\')]
        template_part = any(re.fullmatch(
            r'(?:单位[一二三四五1-5]?(?:（到系所）)?|另一单位|'
            r'affiliation\s*\d*|another affiliation|Department\s+\d,\s*University\s+\d|'
            r'xxxx@xxxx\.xxx)', part, re.I) for part in parts)
        if _missing('metadata', text) or placeholder or template_part:
            warnings[name] = label + '缺失或仍为占位'

    kind = value('myarticletype').lower()
    if kind == 'bookreview':
        remind('reviewbooktitle', '所评书出版信息')
    elif kind in ('', 'original'):
        for suffix, label in (('', '中文' if main == 'zh' else '英文'),
                              ('EN' if main == 'zh' else 'CN', '英文' if main == 'zh' else '中文')):
            remind('myabstract' + suffix, label + '摘要')
        # 英文模板未设关键词，不凭空要求；中文模板设有中文关键词。
        if main == 'zh':
            remind('mykeywords', '中文关键词')
        for suffix, label in (('', '中文' if main == 'zh' else '英文'), ('EN', '英文'), ('CN', '中文')):
            if suffix and 'mykeywords' + suffix in macros:
                remind('mykeywords' + suffix, label + '关键词')
    for role, ordinal in zip(ROLES, ORDINALS):
        used = role == 'first' or any(value('my' + role + 'author' + s).lower() not in ('', 'null')
                                     for s in ('', 'EN', 'CN'))
        if not used:
            continue
        for suffix, label in (('', '中文' if main == 'zh' else '英文'),
                              ('EN' if main == 'zh' else 'CN', '英文' if main == 'zh' else '中文')):
            remind('my' + role + 'affiliation' + suffix, ordinal + '作者' + label + '机构')
        remind('my' + role + 'email', ordinal + '作者邮箱')
    return warnings


def metadata_warnings(macros: dict) -> list[str]:
    """保留既有警告文字及次序，编辑器可用 metadata_alerts 定位实际宏。"""
    return list(metadata_alerts(macros).values())


def validate(overrides: object, names: list[str]) -> str:
    if not isinstance(overrides, dict):
        return '目录修正必须按篇目填写。'
    for name, values in overrides.items():
        if not name or names.count(name) != 1:
            return '目录修正与报告篇目不匹配，请核对栏目表。'
        if not isinstance(values, dict) or set(values) - LABELS.keys():
            return '目录修正仅支持中英文题名和署名。'
        for value in values.values():
            if (not isinstance(value, str) or not value.strip()
                    or re.search(r'[\x00-\x1f\\{}$^~]', value)):
                return '目录修正请填写单行纯文本，不要使用 TeX 命令或特殊定界符。'
    return ''


def apply(entry: TocEntry, overrides: dict, *, legacy: bool = False) -> None:
    """就地修改本次解析的条目。外壳只提交用户改动的字段。"""
    for key, value in overrides.get(entry.folderName, {}).items():
        text = value.strip()
        if legacy:
            text = re.sub(r'([%&#_])', r'\\\1', text)
        if key == 'zhTitle':
            entry.chineseTitle = text
        elif key == 'enTitle':
            entry.englishTitle = text
        elif key == 'zhAuthors':
            entry.chineseAuthors = [text]
        elif key == 'enAuthors':
            entry.englishAuthors = [text]
    if entry.chineseTitle and entry.englishTitle:
        entry.titleParseFailed = False


def is_placeholder(value: str) -> bool:
    return not value.strip() or bool(_EMPTY.fullmatch(value.strip()))


def _missing(key: str, value: str) -> bool:
    parts = re.split('[，,、;；]', value) if key.endswith('Authors') else [value]
    return any(is_placeholder(s) for s in parts)


def row(entry: TocEntry, block=(), edits=None) -> dict:
    from . import toc

    data = {'zhTitle': entry.chineseTitle, 'enTitle': entry.englishTitle,
            'zhAuthors': '，'.join(entry.chineseAuthors), 'enAuthors': ', '.join(entry.englishAuthors)}
    missing = {k for k, v in data.items() if _missing(k, title_text(v) if k.endswith('Title') else v)}
    slots = entry.authorSlots
    if slots:
        cleaned_slots = {key: [toc.clean_author_en(infocheck._author_value('{' + (raw or '') + '}'))
                               for raw in values] for key, values in slots.items()}
        # 只剩通讯标记的旧行提醒本侧，不能据此虚构另一侧的额外作者。
        active = [i for values in cleaned_slots.values() for i, value in enumerate(values)
                  if value and value.lower() != 'null']
        for key, values in cleaned_slots.items():
            if key in (edits or {}):
                continue
            if any(raw and raw.strip().lower() != 'null' and not cleaned
                   for raw, cleaned in zip(slots[key], values)):
                missing.add(key)
            for i in range(max(active, default=0) + 1):
                if _missing(key, values[i]):
                    missing.add(key)
    elif len(entry.chineseAuthors) != len(entry.englishAuthors):
        missing.add('zhAuthors' if len(entry.chineseAuthors) < len(entry.englishAuthors) else 'enAuthors')
    # 旧报告的一位署名可能仅剩通讯标记，不能因还有别的作者就算完整。
    for line in block:
        m = toc._AUTHOR_LINE_RE.match(line.strip())
        if m and r'\Letter' in m[3] and not toc.clean_author_en(m[3]):
            key = 'zhAuthors' if m[2] == '中文' else 'enAuthors'
            if key not in (edits or {}):
                missing.add(key)
    return dict(data, name=entry.folderName, page=entry.page, suggestions={},
                missing=sorted(missing))


def display_title(data: dict) -> str:
    """仅供辨认篇目，不用英文回填中文目录。"""
    return next((data[k] for k in ('zhTitle', 'enTitle') if k not in data['missing']), '')


def display_row(entry: TocEntry, block: list[str]) -> dict:
    """源稿检查与分区选篇共用目录题名，不用旧模板解析结果辨认篇目。"""
    prepare_titles(entry, block)
    data = row(entry, block)
    for key in ('zhTitle', 'enTitle'):
        data[key] = title_text(data[key])
    return data


def check_fields(article: infocheck.ArticleInfo, block: list[str]) -> dict:
    """按本次检查即将写出的报告判断，预览与正式生成共用判据。"""
    from . import toc

    data = display_row(toc.parse_entry(article.folderName, block), block)
    first = (toc.clean_name(article.firstAuthorChinese or '') or toc.clean_author_en(article.firstAuthorChinese),
             toc.clean_author_en(article.firstAuthorEnglish))
    return dict(tocMissing=data['missing'], displayTitle=display_title(data),
                displayAuthor=next((v for v in first if not _missing('zhAuthors', v)), ''),
                tocTitleZh='' if 'zhTitle' in data['missing'] else data['zhTitle'],
                tocTitleEn='' if 'enTitle' in data['missing'] else data['enTitle'])


def _plain(value: str) -> str:
    value = infocheck.decode_author_accents(value)
    value = re.sub(r'\\newline(?![a-zA-Z])\s*', '', value)
    value = re.sub(r'\\(?:textit|emph|textbf)(?=\{)', '', value)
    value = re.sub(r'\\([%#&_])', r'\1', value).replace('{', '').replace('}', '')
    value = ' '.join(value.replace('---', '—').split())
    if not value or re.search(r'[\\$^~]', value):
        raise ValueError('不能可靠读取该手排字段')
    return value


def _items(path: Path, pattern: str) -> list[tuple[str, str, str]]:
    if path.is_symlink() or not path.is_file():
        return []
    text = latex.strip_comments(path.read_text(encoding='utf-8-sig'))
    if text.count(r'\begin{document}') != 1 or text.count(r'\end{document}') != 1:
        return []
    body = text.split(r'\begin{document}')[1].partition(r'\end{document}')[0]
    items = []
    for match in re.finditer(r'(?m)^[ \t]*\\(' + pattern + r')(?![a-zA-Z])', body):
        args = []
        start = match.end()
        for _ in range(4 if match[1] in ("columnentrys", "reviewentry") else 3):
            start = latex.skip_ws_comments(body, start)
            if body[start:start + 1] != '{':
                raise ValueError('不支持的手排条目')
            end = latex.match_brace(body, start)
            args.append(body[start + 1:end])
            start = end + 1
        items.append((_plain(''.join(args[:-2])), _plain(args[-2]), args[-1].strip()))
    return items


def _key(text: str) -> str:
    return ''.join(c for c in unicodedata.normalize('NFKC', text).casefold() if c.isalnum())


def suggestions(issue: Path, entries: list[TocEntry]) -> list[dict[str, str]]:
    """仅建议：双语篇数、同序唯一首页、英文题名与首位作者均吻合。"""
    try:
        dirs = [d for d in issue.glob('000*') if d.is_dir()]
        if len(dirs) != 1 or dirs[0].is_symlink():
            return []
        zh = _items(dirs[0] / 'Chinese Content.tex', 'cnentry|cnitem')
        en = _items(dirs[0] / 'contents.tex', 'columnentrys|columnentry|entry|reviewentry')
        if not (len(zh) == len(en) == len(entries) == len({e.page for e in entries})):
            return []
        result = []
        for z, a, entry in zip(zh, en, entries, strict=True):
            if (not entry.page.isdecimal() or z[2] != entry.page or a[2] != entry.page
                    or not _key(a[0]) or _key(a[0]) != _key(entry.englishTitle)
                    or not entry.englishAuthors or not _key(entry.englishAuthors[0])
                    or _key(a[1].split(',')[0]) != _key(entry.englishAuthors[0])):
                return []
            old = dict(zhTitle=z[0], zhAuthors=z[1], enTitle=a[0], enAuthors=a[1])
            current = row(entry)
            result.append({k: v for k, v in old.items() if (_key(v) != _key(current[k]) or _missing(k, current[k]))
                           and not _missing(k, v)})
        return result
    except (ValueError, OSError):
        return []
