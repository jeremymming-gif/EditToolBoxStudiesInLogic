"""逐篇源稿元数据的安全编辑；不运行 TeX，不读取用户设置。"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import unicodedata
import uuid

from . import issuetitle, issuewrite, latex, tocmetadata
from .clean_workspaces import is_link

_AUTHORS = ('first', 'second', 'third', 'fourth', 'fifth')
_STORE = '.toolbox-issuefields'
_TOKEN = re.compile(r'\\(?:[A-Za-z@]+|[^\r\n])')


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _signature(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _checked(path: Path, *, directory=False):
    """Check the lexical path, rather than resolving a forbidden link away."""
    for parent in reversed(path.parents):
        info = parent.lstat()
        if is_link(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError('路径包含链接或非目录')
    info = path.lstat()
    if is_link(info) or (not stat.S_ISDIR(info.st_mode) if directory else
                         not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
        raise ValueError('路径不是安全的实际目录或独立文件')
    return info


def _read(path: Path) -> tuple[bytes, tuple]:
    before = _checked(path)
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    with os.fdopen(fd, 'rb') as stream:
        if _signature(os.fstat(stream.fileno())) != _signature(before):
            raise ValueError('文件已变动，请重新检查')
        data = stream.read()
        after = os.fstat(stream.fileno())
    if (_signature(before) != _signature(after)
            or _signature(_checked(path)) != _signature(before)):
        raise ValueError('文件已变动，请重新检查')
    return data, _signature(before)


def _source(issue: Path, folder: object) -> Path:
    if (not isinstance(folder, str) or not re.fullmatch(r'[0-9]+ [^/\\\x00-\x1f]+', folder)
            or folder.endswith((' ', '.')) or ':' in folder):
        raise ValueError('请选择含编号的本期稿件子目录')
    _checked(issue, directory=True)
    article = issue / folder
    _checked(article, directory=True)
    choices = [p for p in article.iterdir() if p.suffix.lower() == '.tex']
    if len(choices) != 1:
        raise ValueError('源稿 TeX 缺失或有多个候选，请先明确源稿')
    _checked(choices[0])
    return choices[0]


def _mask(text: str) -> str:
    """Comment mask retaining every source offset, including CRLF and BOM."""
    chars = list(text)
    i = 0
    while i < len(chars):
        if chars[i] == '\\':
            i += 2
        elif chars[i] == '%':
            end = text.find('\n', i)
            end = len(text) if end < 0 else end
            chars[i:end] = [' ' if c not in '\r\n' else c for c in chars[i:end]]
            i = end
        else:
            i += 1
    return ''.join(chars)


def _roots(mask: str) -> set[int]:
    roots = set()
    depth = conditional = 0
    i = 0
    while i < len(mask):
        if mask[i] == '\\':
            match = _TOKEN.match(mask, i)
            if match is None:
                i += 1
                continue
            token = match[0][1:]
            if depth == conditional == 0:
                roots.add(i)
            # biblatex 的四参数分支命令没有对应的 \fi；组内定义仍由 depth 排除。
            if token == 'iffieldequalstr':
                arg = match.end()
                for _ in range(4):
                    arg = latex.skip_ws_comments(mask, arg)
                    if mask[arg:arg+1] != '{':
                        raise ValueError('条件命令参数不完整')
                    arg = latex.match_brace(mask, arg) + 1
            elif token.startswith('if') and token != 'ifthenelse':
                conditional += 1
            elif token == 'fi':
                conditional = max(0, conditional - 1)
            i = match.end()
        else:
            depth += (mask[i] == '{') - (mask[i] == '}')
            if depth < 0:
                raise ValueError('源稿前言花括号不配平')
            i += 1
    if depth or conditional:
        raise ValueError('源稿前言结构不明确')
    return roots


def _inner_span(text: str, start: int, end: int, *, mask=None):
    """Allow plain groups and explicit leading font declarations; preserve wrappers."""
    mask = _mask(text) if mask is None else mask
    while True:
        while start < end and mask[start].isspace():
            start += 1
        while start < end and mask[end - 1].isspace():
            end -= 1
        if start < end and mask[start] == '{' and latex.match_brace(text, start) == end - 1:
            start, end = start + 1, end - 1
            continue
        font = re.match(
            r'\\(?:kaishu|songti|heiti|fangsong|small|large|Large|LARGE|huge|Huge|'
            r'footnotesize|scriptsize|tiny|normalsize|normalfont|bfseries|mdseries|'
            r'rmfamily|sffamily|itshape|upshape)(?![A-Za-z@])'
            r'|\\zihao\s*\{\s*-?[0-8]\s*\}'
            r'|\\fontsize\s*\{\s*[0-9]+(?:\.[0-9]+)?(?:pt|bp)?\s*\}'
            r'\s*\{\s*[0-9]+(?:\.[0-9]+)?(?:pt|bp)?\s*\}\s*\\selectfont(?![A-Za-z@])',
            mask[start:end])
        if font:
            start += font.end()
            continue
        break
    return start, end


def _plain(raw: str) -> str:
    if re.search(r'[\\{}$^~%&#_\r\n]', re.sub(r'\\[%&#_]', '', raw)):
        raise ValueError('含复杂格式，请打开 TeX 修改')
    return re.sub(r'\\([%&#_])', r'\1', raw)


def _units(raw: str) -> list[tuple[str, int, int]]:
    """Only plain units separated by template line breaks, optionally grouped/styled."""
    if _mask(raw) != raw:
        raise ValueError('单位间有注释，请打开 TeX 修改')
    units = []
    start = 0
    for end in [m.start() for m in re.finditer(r'\\\\', raw)] + [len(raw)]:
        left, right = _inner_span(raw, start, end)
        value = _plain(raw[left:right])
        if value.startswith(('[', '*')) and start:
            raise ValueError('单位含特殊断行，请打开 TeX 修改')
        units.append((value, left, right))
        start = end + 2
    return units


def _affiliation(raw: str, value: str) -> str:
    lines = value.split('\n')
    if any(not line or line != line.strip() for line in lines):
        raise ValueError('每行填写一个单位，不留空行或首尾空格')
    units = _units(raw)
    # Keep the template's separators, font commands and braces for retained rows.
    # New rows are grouped so that a leading [ or * cannot be a break argument.
    out = []
    cursor = 0
    for line, (_, left, right) in zip(lines, units):
        out.extend((raw[cursor:left], _escape(line)))
        cursor = right
    if len(lines) < len(units):
        out.append(raw[cursor:raw.index(r'\\', cursor)].rstrip())
    else:
        out.append(raw[cursor:])
    out.extend(r'\\{' + _escape(line) + '}' for line in lines[len(units):])
    result = ''.join(out)
    if [u[0] for u in _units(result)] != lines:
        raise ValueError('无法保留单位的原排版，请打开 TeX 修改')
    return result


def _definitions(grouped, english, *, include_optional):
    """Return fields in UI order. Never infer an author from unused unit templates."""
    def pair(base, label):
        return ((base + ('CN' if english else ''), '中文' + label),
                (base + ('' if english else 'EN'), '英文' + label))

    for key, label in pair('mytitle', '题名'):
        yield key, label, 'title', '题名'
    last = 0
    for i, role in enumerate(_AUTHORS):
        if any(key in grouped and grouped[key][-1].value.strip().lower() not in ('', 'null')
               for key, _ in pair(f'my{role}author', '姓名')):
            last = i
    for i, role in enumerate(_AUTHORS):
        if not include_optional and i > last:
            break
        group = tocmetadata.ORDINALS[i] + '作者'
        for key, label in pair(f'my{role}author', '姓名'):
            yield key, group + label, 'name', group
        for key, label in pair(f'my{role}affiliation', '单位'):
            if key in grouped:
                yield key, group + label, 'affiliation', group
        key = f'my{role}email'
        if key in grouped:
            yield key, group + '邮箱', 'email', group
    article = grouped.get('myarticletype')
    kind = latex.strip_comments(article[-1].value).strip().lower() if article else ''
    if kind == 'bookreview':
        extras = [('reviewbooktitle', '所评书出版信息')]
    elif kind in ('', 'original'):
        extras = [*pair('myabstract', '摘要'), *pair('mykeywords', '关键词')]
    else:
        extras = []
    for key, label in extras:
        if key in grouped:
            yield key, label, 'book' if key == 'reviewbooktitle' else 'text', '其他稿件信息'


def _definition_error(key, definitions, roots, masked):
    if not definitions:
        return '未定义，请打开 TeX 补充'
    macro = definitions[-1]
    normal = len(definitions) == 1 and macro.kind == 'newcommand'
    override = (len(definitions) == 2 and definitions[0].kind == 'newcommand'
                and definitions[0].value.strip() == 'null' and macro.kind == 'renewcommand')
    if not (normal or override) or re.search(
            r'\\(?:def|gdef|edef|xdef|let)\s*\\' + key + r'(?![A-Za-z@])', masked):
        return '定义不唯一或不标准，请打开 TeX 核对'
    if any(m.span[0] not in roots or '[' in masked[m.span[0]:m.value_span[0]] for m in definitions):
        return '条件、嵌套或带参数的定义，请打开 TeX 修改'
    return ''


def is_book_review(text: str) -> bool:
    """只在导言区可确认稿型时豁免摘要。不执行宏，也不从正文、目录分组推断。"""
    if 'myarticletype' not in text:
        return False
    masked = re.split(r'\\begin\s*\{document\}', _mask(text), maxsplit=1)[0]
    try:
        definitions = [m for m in latex.find_all_macros(masked) if m.name == 'myarticletype']
        return bool(definitions and definitions[-1].value.strip().lower() == 'bookreview'
                    and not _definition_error('myarticletype', definitions, _roots(masked), masked))
    except ValueError:
        return False  # 非标准或不完整的导言区：仍按普通稿检查，不能静默免检。


def _fields(data: bytes, *, include_optional=False, notices=None):
    text = data.decode('utf-8')
    mask = _mask(text)
    begins = list(re.finditer(r'\\begin\s*\{document\}', mask))
    if len(begins) != 1:
        raise ValueError('源稿缺少唯一正文边界')
    end = begins[0].start()
    preamble, masked = text[:end], mask[:end]
    roots = _roots(masked)
    grouped = {}
    for macro in latex.find_all_macros(preamble):
        grouped.setdefault(macro.name, []).append(macro)
    roles = tocmetadata.source_macros(preamble)
    # Parameterized macros are excluded from report values, but still identify the
    # language and must appear as read-only instead of mapping to the wrong field.
    english = tocmetadata.source_language({k: (v[-1].value, 0) for k, v in grouped.items()}) == 'en'
    suffixes = {k[-2:] for k in grouped if re.fullmatch(
        r'my(?:title|(?:first|second|third|fourth|fifth)author)(?:CN|EN)', k)}
    alerts = tocmetadata.metadata_alerts(roles)
    rows, spans = [], {}
    dangerous = re.search(r'\\(?:catcode|csname|endlinechar|obeylines|obeyspaces|endinput|ExplSyntaxOn)\b|\^\^', masked)
    for key, label, kind, group in _definitions(grouped, english, include_optional=include_optional):
        definitions = grouped.get(key, [])
        reason = _definition_error(key, definitions, roots, masked)
        if dangerous or len(suffixes) != 1:
            reason = '前言含特殊命令或语种不明确，请打开 TeX 核对'
        value = ''
        if definitions:
            start, stop = _inner_span(preamble, *definitions[-1].value_span, mask=masked)
            raw = value = preamble[start:stop]
            try:
                if kind == 'affiliation':
                    value = '\n'.join(unit for unit, _, _ in _units(raw)).strip('\n')
                elif kind in ('title', 'book'):
                    # A source line wrap is not a forced TeX break. Preserve all
                    # explicit formatting, but show simple escaped text as text.
                    line = issuetitle.decode(tocmetadata._join_title_lines(raw))
                    try:
                        value = _plain(line)
                    except ValueError:
                        value = line
                else:
                    value = _plain(raw)
            except ValueError as exc:
                reason = reason or str(exc)
            if not reason:
                spans[key] = (start, stop)
        if kind == 'title':
            missing = tocmetadata.is_placeholder(tocmetadata.title_text(value))
        elif kind == 'name':
            missing = tocmetadata.is_placeholder(value)
        else:
            missing = key in alerts
        rows.append(dict(key=key, label=label, value=value, editable=not reason,
                         group=group, kind=kind, reason=reason, missing=missing))
    if notices is not None:
        absent = [warning.removesuffix('缺失或仍为占位') for key, warning in alerts.items()
                  if key not in grouped]
        if absent:
            notices.append('未定义' + '、'.join(absent) + '，请打开 TeX 补充。')
    return text, rows, spans


def _escape(value: str) -> str:
    if re.search(r'[\\{}$^~]', value):
        raise ValueError('请填写纯文本，不要输入 TeX 命令或定界符')
    return re.sub(r'([%&#_])', r'\\\1', value)


def _changes(data: bytes, changes: object):
    if not isinstance(changes, dict) or not changes:
        raise ValueError('请填写要修改的字段')
    text, rows, spans = _fields(data)
    by_key = {r['key']: r for r in rows}
    replacements, diff = [], []
    for key, value in changes.items():
        if key not in spans:
            raise ValueError('所选字段缺失、复杂或有歧义，只能手工编辑')
        row = by_key[key]
        kind = row['kind']
        if (not isinstance(value, str) or not value.strip() or len(value) > (10000 if kind == 'text' else 2000)
                or any((unicodedata.category(c).startswith('C') or c in '\u2028\u2029')
                       and not (kind == 'affiliation' and c == '\n') for c in value)
                or value != value.strip()):
            raise ValueError(f"{row['label']}：请检查长度、换行和首尾空格")
        if value == row['value']:
            continue
        start, end = spans[key]
        if kind in ('title', 'book'):
            escaped = issuetitle.encode(value)
            # 保留原有外层字体；新增前缀会在重读时被视为模板包装，无法完整对照和恢复。
            if _inner_span(escaped, 0, len(escaped)) != (0, len(escaped)):
                raise ValueError(f"{row['label']}：请在 TeX 中调整外层字体或字号")
        elif kind == 'affiliation':
            escaped = _affiliation(text[start:end], value)
        else:
            escaped = _escape(value)
        if re.search(r'\\[A-Za-z@]+$', text[:start]) and re.match('[A-Za-z@]', escaped):
            escaped = ' ' + escaped
        if text[start:end] != escaped:
            replacements.append((start, end, escaped))
            diff.append(dict(label=row['label'], before=row['value'], after=value))
    if not diff:
        raise ValueError('没有需要保存的修改')
    for start, end, replacement in sorted(replacements, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text.encode('utf-8'), diff


def _state_path(source: Path) -> Path:
    return source.parent / _STORE / (_hash(source.name.encode('utf-8')) + '.json')


def _recovery(source: Path, current: bytes):
    state = _state_path(source)
    try:
        record = json.loads(_read(state)[0])
    except (ValueError, UnicodeError) as exc:
        raise ValueError('恢复记录损坏，不能安全恢复') from exc
    if (not isinstance(record, dict) or record.get('source') != str(source)
            or record.get('after') != _hash(current)
            or record.get('signature') != list(_read(source)[1])
            or not re.fullmatch(r'[0-9a-f]{32}\.bak', str(record.get('backup', '')))):
        raise ValueError('上次保存记录不匹配或源稿已被外部修改，不能安全恢复')
    backup = state.parent / record['backup']
    original = _read(backup)[0]
    if _hash(original) != record.get('before'):
        raise ValueError('备份已变动，不能安全恢复')
    # 以备份为基准只重放允许编辑的值。恢复对照看不见的正文或注释差异不准写回。
    _, old_rows, _ = _fields(original, include_optional=True)
    _, now_rows, _ = _fields(current, include_optional=True)
    changes = {a['key']: b['value'] for a, b in zip(old_rows, now_rows, strict=True)
               if a['key'] == b['key'] and a['value'] != b['value']}
    if not changes or _changes(original, changes)[0] != current:
        raise ValueError('备份含已确认字段以外的变动，不能安全恢复')
    return original, record


def _confirmation(source: Path, signature: tuple, action: str, before: bytes, after: bytes) -> str:
    payload = [str(source), signature, action, _hash(before), _hash(after)]
    return _hash(json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))


def _atomic(path: Path, data: bytes, mode=0o600, *, expected=None, written=None):
    """Record our open file's identity even if replacement or directory sync raises.

    ``expected=(None, None)`` requires an absent destination. The owning inode
    comes from fstat; a destination path can never supply a different inode.
    """
    parent = _checked(path.parent, directory=True)
    directory_fd = None
    temporary = None
    try:
        if os.name != 'nt':
            directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            opened = os.fstat(directory_fd)
            if (opened.st_dev, opened.st_ino) != (parent.st_dev, parent.st_ino):
                raise ValueError('写入目录已变动')
            temporary = '.issuefields-' + uuid.uuid4().hex
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                         stat.S_IMODE(mode), dir_fd=directory_fd)
        else:
            fd, temporary = tempfile.mkstemp(prefix='.issuefields-', dir=path.parent)
            os.chmod(temporary, stat.S_IMODE(mode))
        with os.fdopen(fd, 'wb') as stream:
            if os.name != 'nt':
                os.fchmod(stream.fileno(), stat.S_IMODE(mode))
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            now = _checked(path.parent, directory=True)
            if (now.st_dev, now.st_ino) != (parent.st_dev, parent.st_ino):
                raise ValueError('写入目录已变动')
            present = path.exists() or path.is_symlink()
            if present:
                _checked(path)
            if expected is not None and (_read(path) if present else (None, None)) != expected:
                raise ValueError('源稿已变动，请重新检查和预览')
            if written is not None:
                written['signature'] = _signature(os.fstat(stream.fileno()))
            if os.name == 'nt':
                # Windows cannot reliably rename an open CRT file. Keep the
                # pre-replace inode and accept a post-stat only for that inode.
                stream.close()
            try:
                if directory_fd is None:
                    os.replace(temporary, path)
                else:
                    os.replace(temporary, path.name, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
            finally:
                if written is not None:
                    if os.name != 'nt':
                        written['signature'] = _signature(os.fstat(stream.fileno()))
                    else:
                        post = _signature(_checked(path))
                        if post[:2] == written['signature'][:2]:
                            written['signature'] = post
            if directory_fd is not None:
                os.fsync(directory_fd)
    finally:
        if temporary is not None:
            try:
                if directory_fd is None:
                    os.unlink(temporary)
                else:
                    os.unlink(temporary, dir_fd=directory_fd)
            except FileNotFoundError:
                pass
        if directory_fd is not None:
            os.close(directory_fd)


def _write(issue, folder, source, before, signature, after, *, restore=False):
    state = _state_path(source)
    state.parent.mkdir(exist_ok=True)
    _checked(state.parent, directory=True)
    previous_state = _read(state) if state.exists() or state.is_symlink() else (None, None)
    previous_record = None
    if previous_state[0] is not None:
        try:
            _, previous_record = _recovery(source, before)
        except (FileNotFoundError, ValueError):
            pass  # A stale record must not become usable because a save failed.
    backup = state.parent / (uuid.uuid4().hex + '.bak')
    _atomic(backup, before)
    # Recheck after preparing the durable backup, immediately before replacement.
    if _source(issue, folder) != source or _read(source) != (before, signature):
        raise ValueError('源稿已变动，请重新检查和预览')
    record = dict(source=str(source), backup=backup.name, before=_hash(before), after=_hash(after))
    written, state_written = {}, {}
    state_data = None
    try:
        _atomic(source, after, signature[2], expected=(before, signature), written=written)
        written_signature = written['signature']
        if _read(source) != (after, written_signature):
            raise ValueError('保存期间源稿被外部修改，请重新检查')
        record['signature'] = list(written_signature)
        if restore:
            if _read(state) != previous_state:
                raise ValueError('恢复记录已被外部修改，请重新检查')
            state.unlink()
        else:
            state_data = json.dumps(record, ensure_ascii=False).encode('utf-8')
            _atomic(state, state_data, expected=previous_state, written=state_written)
    except (OSError, ValueError) as exc:
        try:
            current = _read(source)
            if current != (before, signature):
                own = (after, written.get('signature'))
                if current != own:
                    raise ValueError('源稿内容或文件身份已变动')
                rolled_back = {}
                _atomic(source, before, signature[2], expected=own, written=rolled_back)
                restored = _read(source)
                if restored != (before, rolled_back['signature']):
                    raise ValueError('回滚后的源稿已变动')
                # Replacing the source changes its inode. Rebind a previously
                # usable recovery record, without adopting an external record.
                state_now = _read(state) if state.exists() or state.is_symlink() else (None, None)
                own_state = (state_data, state_written.get('signature'))
                if state_now != previous_state and state_now != own_state:
                    if not (restore and state_now == (None, None)):
                        raise ValueError('恢复记录已被外部替换')
                if previous_record is not None:
                    previous_record['signature'] = list(restored[1])
                    _atomic(state, json.dumps(previous_record, ensure_ascii=False).encode('utf-8'),
                            expected=state_now)
                elif state_now != previous_state:
                    # No prior usable record: retain any old bytes, or leave
                    # an explicitly unusable record rather than claim success.
                    _atomic(state, previous_state[0] or b'{}', expected=state_now)
        except (OSError, ValueError) as rollback_error:
            raise ValueError(f'保存或恢复失败，自动回滚未能安全完成；请检查源稿和恢复记录，'
                             f'勿直接重试覆盖。备份：{backup}；原因：{rollback_error}') from exc
        raise
    return dict(backup=str(backup), sha256=_hash(after))


def handle(issue: Path, request: dict) -> dict:
    """Inspect/preview are read-only. Apply/restore require a matching preview fingerprint."""
    try:
        if not isinstance(request, dict):
            raise ValueError('请求必须是对象')
        action = request.get('action')
        if action not in ('inspect', 'preview', 'apply', 'restorePreview', 'restore'):
            raise ValueError('未知的源稿编辑操作')
        issue = Path(os.path.abspath(issue))
        folder = request.get('folder')
        source = _source(issue, folder)
        current, signature = _read(source)
        digest = _hash(current)
        if action == 'inspect':
            notices = []
            try:
                _, rows, _ = _fields(current, notices=notices)
            except ValueError:
                rows = []
                notices.append('此旧模板无法安全识别可编辑字段，请打开源稿 TeX 手工核对。')
            can_restore = False
            try:
                _recovery(source, current)
                can_restore = True
            except (OSError, ValueError, KeyError, TypeError):
                pass
            result = dict(path=str(source), sha256=digest, fields=rows, canRestore=can_restore)
            names = [r for r in rows if r['kind'] == 'name']
            if any(all(r['missing'] for r in names[i:i + 2]) for i in range(2, len(names) - 2, 2)):
                notices.append('存在中间作者空位且仍有后序作者，请核对署名顺序。')
            if notices:
                result['notice'] = ' '.join(notices)
            return result
        if request.get('sha256') != digest:
            raise ValueError('源稿已变动或缺少文件指纹，请重新检查')
        restoring = action in ('restorePreview', 'restore')
        if restoring:
            updated, _ = _recovery(source, current)
            _, old_rows, _ = _fields(current, include_optional=True)
            _, new_rows, _ = _fields(updated, include_optional=True)
            diff = [dict(label=a['label'], before=a['value'], after=b['value'])
                    for a, b in zip(old_rows, new_rows) if a['value'] != b['value']]
        else:
            updated, diff = _changes(current, request.get('changes'))
        confirmation = _confirmation(source, signature, 'restore' if restoring else 'apply', current, updated)
        if action in ('preview', 'restorePreview'):
            return dict(diff=diff, confirmation=confirmation)
        if request.get('confirmation') != confirmation:
            raise ValueError('预览确认已失效，请重新预览并确认')
        with issuewrite.issue_write_guard(issue):
            if _source(issue, folder) != source or _read(source) != (current, signature):
                raise ValueError('源稿已变动，请重新检查和预览')
            if restoring and _recovery(source, current)[0] != updated:
                raise ValueError('恢复备份已变动，请重新预览')
            return _write(issue, folder, source, current, signature, updated, restore=restoring)
    except UnicodeError as exc:
        raise ValueError('源稿必须使用有效的 UTF-8 编码') from exc
    except ValueError:
        raise
    except (OSError, RuntimeError, KeyError, TypeError) as exc:
        raise ValueError('源稿或备份不可安全访问，请检查路径、权限及写入状态') from exc
