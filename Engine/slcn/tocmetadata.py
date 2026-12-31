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
_EMPTY = re.compile(r'^(?:空|无|题目|标题|作者|第[一二三四五]作者|姓名|标题待补|待[补填].*|【未识别.*|'
                    r'none|null|title|author|first author|tbd|n/a|[-?？…]+)$', re.I)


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


def _missing(key: str, value: str) -> bool:
    parts = re.split('[，,、;；]', value) if key.endswith('Authors') else [value]
    return any(not s.strip() or _EMPTY.fullmatch(s.strip()) for s in parts)


def row(entry: TocEntry) -> dict:
    data = {'zhTitle': entry.chineseTitle, 'enTitle': entry.englishTitle,
            'zhAuthors': '，'.join(entry.chineseAuthors), 'enAuthors': ', '.join(entry.englishAuthors)}
    return dict(data, name=entry.folderName, page=entry.page, suggestions={},
                missing=[k for k, v in data.items() if _missing(k, v)])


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
