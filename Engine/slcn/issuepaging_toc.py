"""Stage a verified bilingual table of contents for issue page refresh."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
from typing import Protocol
import unicodedata

from pypdf import PdfReader

from . import latex, toc, tocdelivery, toctemplate
from .clean_workspaces import checked_stat, is_link


class IssueTocError(RuntimeError):
    """The pair of issue contents files cannot be staged safely."""


class PageRangeLike(Protocol):
    folder: str
    first: int
    last: int
    count: int


@dataclass(frozen=True)
class TocEntryPages:
    folder: str
    zh: int
    en: int


@dataclass(frozen=True)
class StagedToc:
    toc_dir: Path
    mode: str
    tex: dict[str, Path]
    pdf: dict[str, Path]
    pages: dict[str, int]
    entries: tuple[TocEntryPages, ...]
    work_dir: Path
    _owned_work_dir: bool = False
    max_pages: int = 1
    compression_skipped: bool = False

    def cleanup(self) -> None:
        if self._owned_work_dir:
            shutil.rmtree(self.work_dir)


@dataclass(frozen=True)
class _Article:
    folder: str
    volume: str
    issue: str
    year: str
    titles: dict[str, str]
    authors: dict[str, list[str]]


# Require the complete numeric page cell, with optional braces paired.
_PAGE_CELL = re.compile(r"\s*(?:([0-9]+)|\{\s*([0-9]+)\s*\})\s*\Z")
_NUMBERED = re.compile(r"(?:0[1-9]|[1-9][0-9]) (.+)")
_TEX_NAMES = {key: stem + ".tex" for key, stem in tocdelivery.TEX_STEMS}


def _checked_file(root: Path, relative: str) -> Path:
    info = checked_stat(str(root), relative)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise IssueTocError(f"目录刷新输入必须是普通文件：{root / relative}")
    return root / relative


def _issue_root(issue: Path) -> Path:
    path = Path(os.path.abspath(issue))
    info = path.lstat()
    if is_link(info) or not stat.S_ISDIR(info.st_mode):
        raise IssueTocError(f"期目录不安全：{path}")
    return path


def _target_dir(issue: Path) -> Path:
    candidates = []
    for candidate in issue.iterdir():
        if not candidate.name.startswith("000"):
            continue
        info = candidate.lstat()
        if is_link(info):
            raise IssueTocError(f"目录成品路径包含链接：{candidate}")
        if stat.S_ISDIR(info.st_mode):
            checked_stat(str(issue), candidate.name)
            candidates.append(candidate)
    if len(candidates) > 1:
        raise IssueTocError("存在多个 000 目录，无法唯一确定目录成品位置")
    return candidates[0] if candidates else issue / toctemplate.TOC_DIR


def _articles(issue: Path, ranges: Sequence[PageRangeLike],
              metadata_tex: Mapping[str, os.PathLike] | None) -> list[_Article]:
    if not ranges or len({item.folder for item in ranges}) != len(ranges):
        raise IssueTocError("页码计划没有篇目或含有重复篇目")
    result = []
    for item in ranges:
        match = _NUMBERED.fullmatch(item.folder)
        if not match or any(char in item.folder for char in "/\\:\r\n"):
            raise IssueTocError(f"稿件目录名不合法：{item.folder!r}")
        if metadata_tex is None:
            relative = f"{item.folder}/{match[1]}.tex"
            source = _checked_file(issue, relative)
            if source.name not in os.listdir(source.parent):
                raise IssueTocError(f"未找到与稿件目录精确同名的 TeX：{relative}")
        else:
            source = Path(metadata_tex[item.folder])
            _checked_file(source.parent, source.name)

        macros = latex.parse_macros(source.read_text(encoding="utf-8-sig"))

        def value(name: str) -> str:
            macro = macros.get(name)
            if macro is None:
                return ""
            text = " ".join(latex.strip_comments(macro.value).split())
            return "" if text == "null" else text

        primary_is_english = bool(value("mytitleCN") and not value("mytitleEN"))
        titles = {"zh": value("mytitleCN") or value("mytitle"),
                  "en": value("mytitleEN") or (value("mytitle") if primary_is_english else "")}
        authors = {"zh": [], "en": []}
        for role in ("first", "second", "third"):
            name = f"my{role}author"
            zh = value(name + "CN") or (value(name) if not primary_is_english else "")
            en = value(name + "EN") or (value(name) if primary_is_english else "")
            if zh:
                authors["zh"].append(zh)
            if en:
                authors["en"].append(en)
        if not all(titles.values()) or not any(authors.values()):
            raise IssueTocError(f"{item.folder} 缺少可识别的中英文题名或作者")
        result.append(_Article(item.folder, value("myvolnumber"), value("myissnumber"),
                               value("myyearnumber"), titles, authors))
    return result


def _mask_comments(text: str) -> str:
    """Remove comment contents without shifting spans in the original TeX."""
    result = []
    for line in text.splitlines(keepends=True):
        live = latex.strip_comment(line.rstrip("\r\n"))
        result.append(live.ljust(len(line.rstrip("\r\n"))) + line[len(line.rstrip("\r\n")):])
    return "".join(result)


def _table_bodies(text: str, name: str) -> list[tuple[int, str]]:
    """Accept one table or two sequential tables, never nested/interleaved ones."""
    begins = list(re.finditer(r"\\begin\{tabularx\}", text))
    ends = list(re.finditer(r"\\end\{tabularx\}", text))
    if len(begins) not in (1, 2) or len(ends) != len(begins):
        raise IssueTocError(f"{name} 无法识别安全的单表或双表目录，请手工核对")
    bodies = []
    for index, (begin, end) in enumerate(zip(begins, ends, strict=True)):
        if begin.end() >= end.start() or (index and begins[index].start() < ends[index - 1].end()):
            raise IssueTocError(f"{name} 的目录表格嵌套或顺序不明，请手工核对")
        if index:
            between = text[ends[index - 1].end():begin.start()]
            if not _layout_only(between, page_break=True):
                raise IssueTocError(f"{name} 的两表之间含未知内容，请手工核对")
        start = latex.skip_ws_comments(text, begin.end())
        for _ in range(2):
            if text[start:start + 1] != "{":
                raise IssueTocError(f"{name} 无法识别目录列定义，请手工核对")
            stop = latex.match_brace(text, start)
            start = latex.skip_ws_comments(text, stop + 1)
        if start >= end.start():
            raise IssueTocError(f"{name} 的目录表格为空")
        bodies.append((start, text[start:end.start()]))
    # No unaccounted article rows after the last table.
    tail = re.sub(r"\\end\{document\}", "", text[ends[-1].end():])
    if not _layout_only(tail, page_break=True):
        raise IssueTocError(f"{name} 的目录表格之后含未知内容，请手工核对")
    return bodies


def _layout_only(value: str, *, page_break: bool = False) -> bool:
    commands = r"vdistance"
    if page_break:
        commands += r"|newpage|clearpage|pagebreak|par|noindent"
    value = re.sub(r"\\(?:" + commands + r")(?![A-Za-z])", "", value)
    value = re.sub(r"\\[vh]space\*?\s*\{\s*-?[0-9.]+\s*(?:mm|cm|pt|ex|em)\s*\}", "", value)
    return not value.strip()


def _rows(body: str) -> list[tuple[int, str]]:
    """Split only outer table rows; keep offsets for digit-only edits."""
    rows = []
    start = index = depth = 0
    while index < len(body):
        if body[index] == "\\":
            gap = re.match(r"\\vdistance(?![A-Za-z])", body[index:]) if depth == 0 else None
            if gap:
                if body[start:index].strip():
                    rows.append((start, body[start:index]))
                index += gap.end()
                start = index
                continue
            if body[index:index + 2] == "\\\\" and depth == 0:
                rows.append((start, body[start:index]))
                index += 2
                spacing = re.match(r"\s*\[\s*-?[0-9.]+\s*(?:mm|cm|pt|ex|em)\s*\]", body[index:])
                if spacing:
                    index += spacing.end()
                start = index
                continue
            index += 2
            continue
        if body[index] == "{":
            depth += 1
        elif body[index] == "}":
            depth -= 1
            if depth < 0:
                raise IssueTocError("目录表格花括号未配平，请手工核对")
        index += 1
    if depth or not _layout_only(body[start:]):
        raise IssueTocError("目录表格有未完成或未知条目，请手工核对")
    return rows


def _cells(row: str) -> list[tuple[int, str]]:
    cells = []
    start = index = depth = 0
    while index < len(row):
        char = row[index]
        if char == "\\":
            index += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        elif char == "&" and depth == 0:
            cells.append((start, row[start:index]))
            start = index + 1
        index += 1
    cells.append((start, row[start:]))
    return cells


def _known_text(value: str) -> bool:
    # clean_title deliberately drops unknown commands; that is too permissive
    # for proving the identity of an existing hand-set row.
    allowed = {"large", "Large", "textit", "textbf", "textrm", "textsf", "texttt",
               "text", "emph", "hbox", "mbox", "bf", "bfseries", "rmfamily",
               "songti", "kaishu", "phantom", "hspace", "vspace", "zihao",
               "newline", "cndash", "edash"}
    return all(command in allowed for command in re.findall(r"\\([A-Za-z]+)", value))


def _title_key(value: str) -> str:
    value = re.sub(r"\\(?:phantom|hspace|vspace|zihao)\*?\s*\{[^{}]*\}", "", value)
    value = re.sub(r"\\newline(?![A-Za-z])", "", value)
    value = value.replace(r"\cndash", "-").replace(r"\edash", "-")
    # Generated English authors use \textit{{Name}}, and titles can contain
    # nested text formatting. Remove only these wrappers, retaining all text.
    value = re.sub(r"\\(?:textit|textbf|textrm|textsf|texttt|text|emph|hbox|mbox)(?![A-Za-z])", "", value)
    value = re.sub(r"\\(?:bfseries|bf|rmfamily|songti|kaishu)(?![A-Za-z])", "", value)
    value = toc.clean_title(value, keep_braces=False)
    value = re.sub(r"[\s{}~]", "", unicodedata.normalize("NFC", value))
    return re.sub(r"[-—–]+", "-", value)


def _heading(cells: list[tuple[int, str]], language: str) -> str:
    value = cells[0][1]
    label = "书评专栏" if language == "zh" else "Book Symposium"
    count = 3 if language == "zh" else 2
    book = (r"\s*\\multicolumn\{" + str(count)
            + r"\}\{@\{\}l@\{\}\}\{\s*\\large\s*\\bfseries\s+"
            + label + r"\s*\}\s*")
    if len(cells) == 1 and (re.fullmatch(book, value)
                           or (_known_text(value) and _title_key(value) == _title_key(label))):
        return "book"
    prefix = r"(?:专栏|专辑)[:：].+" if language == "zh" else r"(?:Column|SpecialIssue):.+"
    if not _known_text(value) or not re.fullmatch(prefix, _title_key(value)):
        return ""
    if language == "en":
        return "column" if len(cells) == 1 else ""
    # The heading's only other cell is a host, possibly spanning two columns.
    if len(cells) == 3 and not cells[1][1].strip():
        # Historical headings use title && host, before the host spanned two
        # columns. The middle cell must be empty and the last a complete host.
        host = cells[2][1].strip()
    elif len(cells) == 2:
        host = cells[1][1].strip()
    else:
        return ""
    if host.startswith(r"\multicolumn"):
        index = len(r"\multicolumn")
        arguments = []
        for _ in range(3):
            index = latex.skip_ws_comments(host, index)
            if host[index:index + 1] != "{":
                return ""
            end = latex.match_brace(host, index)
            arguments.append(host[index + 1:end])
            index = end + 1
        if host[index:].strip() or arguments[0] != "2":
            return ""
        host = arguments[2]
    # The generator wraps a long host in this exact two-line inner table. Prove
    # the entire wrapper and its one name row; arbitrary nested tables stay unsafe.
    nested = re.fullmatch(
        r"\s*\\textit\{\s*\\large\s+\\begin\{tabular\}\[t\]\{@\{\}l@\{\}\}"
        r"主持人[:：]\\\\(.+?)\\end\{tabular\}\s*\}\s*", host, re.S)
    if nested:
        name = nested[1]
        rows = _rows(name + r"\\")
        return "column" if (_known_text(name) and len(rows) == 1
                            and len(_cells(name)) == 1 and _title_key(name)) else ""
    return "column" if _known_text(host) and re.fullmatch(r"主持人[:：].+", _title_key(host)) else ""


def _author_key(value: str) -> str:
    return re.sub(r"[,，]", "", _title_key(value))


def _body_edits(text: str, name: str, language: str,
                articles: Sequence[_Article] | None = None,
                ranges: Sequence[PageRangeLike] = (), *, update_pages: bool = False
                ) -> list[tuple[int, int, str]]:
    """Parse every row; identity is required only for refreshing current entries.

    Ordinary delivery replaces an older issue/order, so it proves structure without
    comparing titles or authors to the new report. Both paths share this parser.
    """
    bodies = _table_bodies(_mask_comments(text), name)
    expected = ([_title_key(article.titles[language]) for article in articles]
                if articles is not None else None)
    if expected is not None and ("" in expected or len(set(expected)) != len(expected)):
        raise IssueTocError(f"{name} 篇目无法唯一对应，请手工核对")

    edits = []
    article_index = 0
    book_at = None
    column_seen = False
    for start, body in bodies:
        titles, authors = [], []
        table_entries = 0
        previous_end = 0
        for offset, row in _rows(body):
            if (titles or authors) and re.search(r"\\vdistance(?![A-Za-z])", body[previous_end:offset]):
                raise IssueTocError(f"{name} 条目间距之前有未完成的标题或作者行，请手工核对")
            previous_end = offset + len(row)
            if _layout_only(row):
                continue
            cells = _cells(row)
            heading = _heading(cells, language)
            if heading:
                if titles or authors or (heading == "column" and (article_index or column_seen or book_at is not None)):
                    raise IssueTocError(f"{name} 栏目分隔行位置不明，请手工核对")
                if heading == "book":
                    if book_at is not None:
                        raise IssueTocError(f"{name} 书评专栏分隔行重复，请手工核对")
                    book_at = article_index
                else:
                    column_seen = True
                continue
            if ((articles is not None and article_index >= len(articles))
                    or any(not _known_text(cell) for _, cell in cells)):
                raise IssueTocError(f"{name} 含未知目录条目，请手工核对")
            if language == "en" and len(cells) == 1:
                if titles and re.match(r"\s*\\textit\s*\{", row):
                    authors.append(row)
                elif authors:
                    raise IssueTocError(f"{name} 作者行之后含未知标题行，请手工核对")
                else:
                    if articles is None and not re.match(r"\s*\{?\s*\\large(?![A-Za-z])", row):
                        raise IssueTocError(f"{name} 含未知标题行，请手工核对")
                    titles.append(row)
                continue
            if language == "zh" and len(cells) == 1:
                # Old Chinese titles hard-wrap as {\large ...}\\ before the
                # final title/author/page row. Bare additions are not titles.
                if not re.fullmatch(r"\s*\{\s*\\large\s+.+\}\s*", row, re.S) or not _title_key(row):
                    raise IssueTocError(f"{name} 含未知中文续题行，请手工核对")
                titles.append(row)
                continue
            if language == "zh" and len(cells) == 3:
                titles.append(cells[0][1])
                authors = [cells[1][1]]
            elif language == "en" and len(cells) == 2 and titles and re.match(r"\s*\\textit\s*\{", cells[0][1]):
                authors.append(cells[0][1])
            else:
                raise IssueTocError(f"{name} 目录行结构不明，请手工核对")
            match = _PAGE_CELL.fullmatch(cells[-1][1])
            # Regeneration historically accepts the old dash-prefixed page cell;
            # preserving pages still requires an unambiguous numeric span.
            rebuild_page = re.fullmatch(r"\s*(?:[—–-]?[0-9]+|\{\s*[—–-]?[0-9]+\s*\})\s*",
                                        cells[-1][1])
            if (update_pages and match is None) or (articles is None and rebuild_page is None):
                raise IssueTocError(f"{name} 条目顺序、题名、作者或页码与篇目不一致，请手工核对")
            title = _title_key(" ".join(titles))
            if not title:
                raise IssueTocError(f"{name} 目录题名为空，请手工核对")
            if articles is not None:
                article = articles[article_index]
                if (title != expected[article_index]
                        or _author_key(" ".join(authors)) != _author_key(
                            ",".join(article.authors[language]))):
                    raise IssueTocError(f"{name} 条目顺序、题名、作者或页码与篇目不一致，请手工核对")
            if update_pages:
                left, right = match.span(match.lastindex)
                base = start + offset + cells[-1][0]
                edits.append((base + left, base + right, str(ranges[article_index].first)))
            article_index += 1
            table_entries += 1
            titles, authors = [], []
        if titles or authors or not table_entries:
            raise IssueTocError(f"{name} 目录表格含不完整或未知条目，请手工核对")
    if (articles is not None and article_index != len(articles)) or book_at == article_index:
        raise IssueTocError(f"{name} 篇目数或书评专栏位置不明，请手工核对")
    return edits


def _update_body(source: Path, language: str, articles: Sequence[_Article],
                 ranges: Sequence[PageRangeLike], *, update_pages: bool = True) -> bytes:
    text = source.read_bytes().decode("utf-8")  # BOM and original line endings remain in text.
    edits = _body_edits(text, source.name, language, articles, ranges, update_pages=update_pages)
    for left, right, replacement in reversed(edits):
        text = text[:left] + replacement + text[right:]
    return text.encode("utf-8")


def _existing_tex(issue: Path, target: Path) -> dict[str, Path]:
    sources = {}
    for key, name in _TEX_NAMES.items():
        try:
            sources[key] = _checked_file(issue, f"{target.name}/{name}")
        except FileNotFoundError:
            continue
    return sources


def _existing_files(target: Path) -> bool:
    if not target.exists():
        return False
    return any((target / f"{stem}.{suffix}").exists() or
               (target / f"{stem}.{suffix}").is_symlink()
               for _, stem in tocdelivery.TEX_STEMS for suffix in ("tex", "pdf"))


def check_issue_toc(issue: Path, page_ranges: Sequence[PageRangeLike], *,
                    metadata_tex: Mapping[str, os.PathLike] | None = None) -> str:
    """Read-only preflight: return a reason when preserve mode cannot proceed."""
    try:
        issue = _issue_root(issue)
        target = _target_dir(issue)
        articles = _articles(issue, page_ranges, metadata_tex)
        current = _existing_tex(issue, target)
        if not _existing_files(target):
            return ""
        if len(current) != len(_TEX_NAMES):
            return "现有中英文目录不完整，请选择重生成目录"
        for key, source in current.items():
            _update_body(source, key, articles, page_ranges)
    except (OSError, UnicodeError, IssueTocError, KeyError, ValueError) as exc:
        return str(exc)
    return ""


def _template(issue: Path, target: Path, settings: toc.TocSettings,
              current: dict[str, Path], key: str) -> tuple[toc.TemplateChoice, Path | None]:
    filename = _TEX_NAMES[key]
    if key in current:
        source = current[key]
        path = source
        kind, note, folder = toc.TEMPLATE_CURRENT, f"继承本期 {target.name} 的 {filename}", str(issue)
    else:
        # Keep to the existing configured-template / previous-issue priority.
        configured = Path(settings.templateFolder) if settings.templateFolder else None
        previous = toctemplate.previous_issue_folder(str(issue))
        for candidate, candidate_kind in ((configured, toc.TEMPLATE_EXPLICIT),
                                          (Path(previous) if previous else None, toc.TEMPLATE_PREVIOUS)):
            if candidate is None:
                continue
            try:
                root = _issue_root(candidate)
                source = _checked_file(root, f"{toctemplate.TOC_DIR}/{filename}")
            except FileNotFoundError:
                continue
            path = source
            kind, note, folder = candidate_kind, f"继承{candidate_kind}的 {filename}", str(root)
            break
        else:
            return toc.TemplateChoice(toctemplate.builtin(filename), toc.TEMPLATE_BUILTIN,
                                      "使用内置目录模板"), None
    parts = toctemplate.split(path.read_text(encoding="utf-8-sig"), source=folder)
    return toc.TemplateChoice(parts, kind, note, folder), source


def _settings(issue: Path) -> toc.TocSettings:
    try:
        _checked_file(issue, toc.TocSettings.fileName)
    except FileNotFoundError:
        return toc.TocSettings()
    return toc.TocSettings.load(str(issue))


def toc_source_paths(issue: Path, *, regenerate: bool = False) -> tuple[Path, ...]:
    """Existing inputs that the refresh transaction must include in its source fingerprint."""
    issue = _issue_root(issue)
    target = _target_dir(issue)
    current = _existing_tex(issue, target)
    sources = list(current.values())
    try:
        sources.append(_checked_file(issue, toc.TocSettings.fileName))
    except FileNotFoundError:
        pass
    if regenerate or not _existing_files(target):
        settings = _settings(issue)
        for key in _TEX_NAMES:
            _, template_source = _template(issue, target, settings, current, key)
            if template_source is not None and template_source not in sources:
                sources.append(template_source)
    return tuple(sources)


def _generate_pair(issue: Path, target: Path, work: Path, articles: Sequence[_Article],
                   ranges: Sequence[PageRangeLike], current: dict[str, Path]) -> dict[str, Path]:
    settings = _settings(issue)
    folders = [article.folder for article in articles]
    # infocheck 报告用 folderName（不带序号），刷新事务用完整文件夹名。
    # 只接受标准编号后的完整唯一名称，不按多词文件夹的最后一词猜测。
    members = settings.bookSymposiumArticles
    if isinstance(members, list) and members and all(isinstance(item, str) for item in members):
        names = [folder.partition(" ")[2] for folder in folders]
        if all(name in names and names.count(name) == 1 and name not in folders
               and not any(ch.isspace() for ch in name) for name in members):
            settings = replace(settings, bookSymposiumArticles=[folders[names.index(name)] for name in members])
    error = settings.section_validation_error(folders)
    if error:
        raise IssueTocError(error)
    report = work / "issue-metadata.txt"
    lines = []
    for article, span in zip(articles, ranges, strict=True):
        lines.extend((article.folder,
                      f"卷号：{article.volume}  期号：{article.issue}  年份：{article.year}",
                      f"起始页码：{span.first}  终止页码：{span.last}  页数：{span.count}",
                      f"中文标题: {article.titles['zh']}", f"英文标题: {article.titles['en']}"))
        for key, label in (("zh", "中文"), ("en", "英文")):
            for role, name in zip("一二三", article.authors[key]):
                lines.append(f"第{role}作者{label}: {name}")
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    generated = {}
    for key, flag in (("zh", "ch"), ("en", "en")):
        choice, _ = _template(issue, target, settings, current, key)
        log = []
        output = toc.generate_tex(str(report), flag, settings, log=log.append, stamp="page-refresh",
                                  output_dir=str(work), template=choice, issue_dir=str(issue))
        if output is None:
            raise IssueTocError(f"生成 {_TEX_NAMES[key]} 失败：{'；'.join(log)}")
        generated[key] = output
    return {key: Path(path) for key, path in tocdelivery.place_tex(
        str(issue), str(work), sources=generated).items()}


def _compile_pair(work: Path, *, preserve: bool, max_pages: int = 1) -> tuple[dict[str, Path], dict[str, int]]:
    def check_pdf(folder: str, key: str, stem: str, result: tuple[bool, str]) -> tuple[Path, int]:
        good, detail = result
        path = Path(folder) / f"{stem}.pdf"
        if not good:
            raise IssueTocError(f"目录 PDF 编译失败（{stem}.tex）：{detail}")
        try:
            _checked_file(Path(folder), path.name)
            with path.open("rb") as stream:
                pages = len(PdfReader(stream).pages)
        except Exception as exc:
            raise IssueTocError(f"缺少可读取的本轮目录 PDF（{stem}.pdf）：{exc}") from exc
        log_count = tocdelivery.page_count_from_log(folder, stem)
        if pages < 1 or pages != log_count:
            raise IssueTocError(f"{stem}.pdf 的实测页数与本轮编译日志不一致")
        return path, pages

    results = tocdelivery.compile_pdfs(str(work), tocdelivery.TEX_STEMS)
    pdfs, counts = {}, {}
    for key, stem in tocdelivery.TEX_STEMS:
        pdfs[key], counts[key] = check_pdf(str(work), key, stem, results[key])
    if any(count > max_pages for count in counts.values()):
        if preserve:
            limit = "一" if max_pages == 1 else str(max_pages)
            raise IssueTocError(f"更新页码后目录超过{limit}页，请手工调整版式或选择重生成目录")

        def compile_one(folder: str, stem: str) -> tuple[bool, str]:
            key = next(key for key, candidate in tocdelivery.TEX_STEMS if candidate == stem)
            for suffix in ("log", "pdf"):
                (Path(folder) / f"{stem}.{suffix}").unlink(missing_ok=True)
            result = tocdelivery.compile_pdfs(folder, ((key, stem),))[key]
            check_pdf(folder, key, stem, result)
            return result

        counts, error, _ = tocdelivery.fit_single_page(str(work), tocdelivery.TEX_STEMS, compile_one,
                                                       max_pages=max_pages)
        if error:
            raise IssueTocError(error)
    return pdfs, counts


def stage_issue_toc(stage_issue: Path, page_ranges: Sequence[PageRangeLike], *,
                    regenerate: bool = False, work_dir: Path | None = None,
                    metadata_tex: Mapping[str, os.PathLike] | None = None) -> StagedToc:
    """Produce both verified files in a fresh staging directory without writing to the issue."""
    work = None
    try:
        issue = _issue_root(stage_issue)
        target = _target_dir(issue)
        articles = _articles(issue, page_ranges, metadata_tex)
        current = _existing_tex(issue, target)
        existing = _existing_files(target)
        preserve = existing and not regenerate
        if regenerate:
            for key, source in current.items():
                risk = tocdelivery.overwrite_risk(source.read_bytes().decode("utf-8-sig"))
                if risk:
                    raise IssueTocError(f"{source.name}：{risk}")
                # 目录重生成会舍弃原表格主体；先用本期报告逐条校验现有条目，
                # 防止语法上像 tabularx、但含手排增补行的成品被静默覆盖。
                _update_body(source, key, articles, page_ranges, update_pages=False)
        if preserve and len(current) != len(_TEX_NAMES):
            raise IssueTocError("现有中英文目录不完整，请选择重生成目录")
        updates = {key: _update_body(source, key, articles, page_ranges)
                   for key, source in current.items()} if preserve else {}
        if work_dir is None:
            work = Path(tempfile.mkdtemp(prefix="slcn-issue-toc-"))
        else:
            candidate = Path(work_dir)
            if candidate.resolve().is_relative_to(issue.resolve()):
                raise IssueTocError("目录暂存位置必须在期目录外")
            candidate.mkdir()
            work = candidate
        if preserve:
            tex = {key: work / _TEX_NAMES[key] for key in updates}
            for key, content in updates.items():
                tex[key].write_bytes(content)
        else:
            tex = _generate_pair(issue, target, work, articles, page_ranges, current)

        max_pages = 1 if _settings(issue).singlePageToc else 2
        pdf, pages = _compile_pair(work, preserve=preserve, max_pages=max_pages)
        entries = tuple(TocEntryPages(item.folder, item.first, item.first) for item in page_ranges)
        mode = "updated" if preserve else "regenerated" if existing else "generated"
        return StagedToc(target, mode, tex, pdf, pages, entries, work, work_dir is None,
                         max_pages, max_pages >= 2)
    except (OSError, UnicodeError, IssueTocError, KeyError, ValueError, tocdelivery.DeliveryError,
            toc.TocWriteError) as exc:
        # The refresh transaction owns its diagnostic directory even on failure.
        if work_dir is None and work is not None:
            shutil.rmtree(work, ignore_errors=True)
        if isinstance(exc, IssueTocError):
            raise
        raise IssueTocError(f"目录暂存失败：{exc}") from exc
