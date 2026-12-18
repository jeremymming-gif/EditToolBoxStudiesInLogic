"""显式文章类型的共用判据；不参与普通文章的自动推断。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import latex, naming
from .wordcore import escape_latex


def display_text(value: str | None) -> str:
    """可选元数据转为预览文本，保留嵌套文字及已转义标点；None 显示为空。"""
    value = latex.strip_comments(value if value is not None else "")
    literals = {}
    def literal(m):
        key = chr(0xe000 + len(literals))
        literals[key] = m[1]
        return key
    value = re.sub(r"\\textbackslash\s*\{\}", lambda _: "\ue100", value)
    value = re.sub(r"\\textasciitilde\s*\{\}", "~", value)
    value = re.sub(r"\\textasciicircum\s*\{\}", "^", value)
    value = re.sub(r"\\([%&#_${}])", literal, value)
    value = re.sub(r"\\(?:[A-Za-z@]+)\*?\s*", "", value)
    value = value.replace("\\\\", " ").replace("~", " ")
    value = re.sub(r"\s+", " ", value.replace("{", "").replace("}", "")).strip()
    for key, char in literals.items():
        value = value.replace(key, char)
    return value.replace("\ue100", "\\")


def usable(value: str) -> bool:
    text = display_text(value).strip()
    return bool(text and text.lower() != "null" and text not in (
        "The information of the book reviewed by the author", "所评书的出版信息",
        "第一作者", "First Author", "在这里填上你的标题", "Title"))


def bibliographic(text: str) -> bool:
    """仅认题下独立著录行：题名标识、出版者、年份同时存在。"""
    if len(text) > 700 or re.search(r"本文|本书认为|我们|讨论了|argue|we discuss", text, re.I):
        return False
    parts = re.split(r"[,，]", display_text(text))
    imprint = re.search(r"[^,，:：]{2,40}[:：]\s*[^,，:：]{2,80}", text)
    publisher = re.search(r"出版社|出版公司|出版局|\b(?:Press|Publishers?|Publishing)\b", text, re.I)
    return bool(re.search(r"(?:19|20)\d{2}", text) and (imprint or publisher)
                and len(parts) >= 3 and len(parts[1].strip()) >= 2
                and not re.match(r"\s*(?:\[\d+\]|\\bibitem|\\parencite)", text))


def person(value: str) -> str:
    text = display_text(value).strip()
    if re.search(r"出版社|出版者|著者|\b(?:Press|Publisher|Publishing)\b", text, re.I):
        return ""
    return text if naming.looks_like_person_name(text) else ""


@dataclass
class Review:
    title: str = ""
    subtitle: str = ""
    book: str = ""
    edition: str = "null"
    author: str = ""
    affiliation: str = ""
    email: str = ""
    remove: set[int] = field(default_factory=set)
    lines: list[str] = field(default_factory=list)
    source_lines: list[str] = field(default_factory=list)
    source_remove: set[int] = field(default_factory=set)
    plain_book: str | None = None

    @property
    def book_text(self) -> str:
        return self.plain_book if self.plain_book is not None else display_text(self.book)


def _signature(text: str) -> str:
    m = re.fullmatch(r"\s*(?:书评人|评论者|评者|Reviewed by|Reviewer)\s*[：:]?\s*(.+?)\s*", text, re.I)
    if m:
        return person(m[1])
    return ""


def _imprint_index(text: str) -> int | None:
    """著录逗号分段中的出版项位置；不用人名猜测书目是否含著者。"""
    for i, part in enumerate(re.split(r"[,，]", display_text(text))):
        if (re.search(r"[^:：]{2,40}[:：]\s*[^:：]{2,80}", part)
                or re.search(r"出版社|出版公司|出版局|\b(?:Press|Publishers?|Publishing)\b", part, re.I)):
            return i
    return None


def _book_author(text: str) -> bool:
    # 分行著者允许中英文混排，但不把显式书评署名或句子并入书目。
    text = display_text(text)
    if len(text) > 100 or _signature(text):
        return False
    text = re.sub(r"\s*(?:著|编著|主编)\s*$", "", text)
    names = re.split(r"\s*(?:[、，,；;&/]|\band\b|和|与)\s*", text)
    return bool(names and all(person(name) for name in names))


def _book_title_line(text: str) -> bool:
    text = display_text(text)
    return bool(text and len(text) < 250 and not _signature(text)
                and not re.search(r"[。！？.!?;；]$|本文|我们|本书认为|\b(?:argue|we discuss|this essay)\b", text, re.I)
                and _imprint_index(text) is None
                and not re.match(r"参考文献|References|\\(?:section|chapter|begin|bibitem)\b|\[\d+\]", text, re.I))


def _split_book(active, start: int):
    """仅检查相邻的二/三段著录，不跨正文或寻找全局同名文字。"""
    _, first = active[start]
    if _signature(display_text(first)):
        return []
    following = active[start + 1:start + 3]
    if not following:
        return []
    _, second = following[0]
    # 著者 / 题名, 出版地: 出版者, 年。若后段已含著者+题名，前段是合法署名。
    if (_book_author(first) and bibliographic(second) and _imprint_index(second) == 1):
        return active[start:start + 2]
    # 题名 / 出版地: 出版者, 年。
    if (_book_title_line(first) and _imprint_index(second) == 0
            and bibliographic(first + ", " + second)):
        return active[start:start + 2]
    # 著者 / 题名 / 出版地: 出版者, 年。
    if (_book_author(first) and _book_title_line(second) and len(following) == 2
            and _imprint_index(following[1][1]) == 0
            and bibliographic(", ".join((first, second, following[1][1])))):
        return active[start:start + 3]
    return []


def _tail_signature(info: Review, active) -> None:
    # 只认文末（含 References 后）的完整三行块。单位+邮箱使短正文/出版者无从冒充。
    if len(active) >= 3:
        (ni, name), (ai, affil), (ei, email) = active[-3:]
        name, affil, email = map(display_text, (name, affil, email))
        name = _signature(name) or person(name)
        if (name and re.search(r"大学|学院|研究所|学系|\b(?:University|School|Department|Institute|College)\b", affil, re.I)
                and re.fullmatch(r"(?:邮箱\s*[：:]\s*)?[^\s@]+@[^\s@]+\.[^\s@]+", email)):
            info.author = name
            info.affiliation, info.email = affil, re.sub(r"^邮箱\s*[：:]\s*", "", email)
            info.remove.update((ni, ai, ei))
    # 有明确“书评人/Reviewed by”标签的末行可单独认，括号内容不算署名。
    for i, line in active[-1:]:
        author = _signature(display_text(line))
        if author:
            info.author = author
            info.remove.add(i)


def _scan_lines(info: Review, *, tex: bool = False) -> None:
    active = [(i, s.strip()) for i, s in enumerate(info.lines)
              if s.strip() and not s.lstrip().startswith("%")]
    _tail_signature(info, active)
    active = [(i, line) for i, line in active if i not in info.remove]
    header_author = False
    # 限定题头；章节、散文及文献区内的著录绝不搬到首页。
    for pos, (i, line) in enumerate(active[:8]):
        if tex and re.fullmatch(r"\\(?:maketitle|noindent)\s*", line):
            info.remove.add(i)
            continue
        if re.match(r"\\(?:section|chapter|begin)\b|参考文献|References", line, re.I):
            break
        if info.title and display_text(line) == display_text(info.title):
            info.remove.add(i)
            continue
        if info.title and re.match(r"^(?:—|–|--+)", line) and len(line) < 250:
            info.subtitle = line
            info.remove.add(i)
            continue
        if not tex and i == active[0][0]:
            info.title = line
            info.remove.add(i)
            continue
        block = _split_book(active[:8], pos)
        if block or bibliographic(line):
            block = block or [(i, line)]
            if not info.book:
                value = ", ".join(text for _, text in block)
                info.book = latex.escape_metadata_value(value) if tex else escape_latex(value)
            info.remove.update(index for index, _ in block)
            # 著录之后属于正文，即使首段恰似人名也不得再认成题头署名。
            break
        # 标准题头署名只在书目前认；先排除相邻分行著录，再允许裸人名。
        author = _signature(display_text(line)) or (person(line) if not tex else "")
        if not header_author and author:
            info.author = info.author or author
            header_author = True
            info.remove.add(i)
            continue
        break


def inspect_review(source: str, paths=(), *, book_title: str | None = None,
                   lang: str = "zh") -> Review:
    """预览、命名和构建共用；手填书目信息始终按纯文本转义。"""
    info = Review()
    if Path(source).suffix.lower() in (".docx", ".doc"):
        from .docxxml import Para, read_blocks
        info.lines = [p.plain for p in read_blocks(source) if isinstance(p, Para)]
        _scan_lines(info)
    else:
        from .sources import extract_body_text
        from .texfront import parse_tex_frontmatter
        raw = Path(source).read_text(encoding="utf-8", errors="replace")
        # 显式/已发现的元数据源与正式转换同口径，不混用正文前言作者。
        texts = [Path(p).read_text(encoding="utf-8", errors="replace")
                 for p in (paths or ()) if Path(p).suffix.lower() == ".tex"] or [raw]
        seen = set()
        for text in texts:
            macros = latex.parse_macros(text)
            for macro, attr in (("reviewbooktitle", "book"), ("reviewbooktitleEN", "edition"),
                                ("mytitle", "title"), ("myfirstauthor", "author"),
                                ("myfirstaffiliation", "affiliation"), ("myfirstemail", "email")):
                value = macros[macro].value if macro in macros else ""
                explicit_null = macro == "reviewbooktitleEN" and value.strip() == "null"
                if (usable(value) or explicit_null) and attr not in seen:
                    setattr(info, attr, value)
                    seen.add(attr)
            front = parse_tex_frontmatter(text)
            if front and not any(k.startswith("my") for k in macros):
                # 前言解析器用 None 表示缺项；Review 对外维持字符串字段合同。
                info.title = info.title or front.title or ""
                info.author = info.author or front.author or ""
                info.affiliation = info.affiliation or front.affiliation or ""
                info.email = info.email or front.email or ""
        info.author = person(info.author)
        info.source_lines = raw.splitlines()
        tail = Review()
        _tail_signature(tail, [(i, line.strip()) for i, line in enumerate(info.source_lines)
                              if line.strip() and not line.lstrip().startswith(("%", r"\end{document}"))])
        info.author = tail.author or info.author
        info.affiliation = tail.affiliation or info.affiliation
        info.email = tail.email or info.email
        info.source_remove = tail.remove
        raw = clean_tex_source(raw, info)
        info.lines = extract_body_text(raw).splitlines()
        _scan_lines(info, tex=True)
    if book_title and book_title.strip():
        info.book = escape_latex(book_title.strip())
        info.plain_book = book_title.strip()
    return info


def manual_author(structured=None, overrides=None, *, lang="zh") -> str:
    first = ((structured or {}).get("authors") or [{}])[0]
    return (first.get("name_en" if lang == "en" else "name_cn")
            or first.get("name_cn") or first.get("name_en")
            or (overrides or {}).get("author_cn") or "").strip()


def require_book(info: Review) -> None:
    if not info.book:
        raise ValueError("缺少所评书籍信息；请补填所评书籍信息（命令行 --review-book-title），再点“预览元数据”核对。")


def require_author(info: Review) -> None:
    if not info.author:
        raise ValueError("未识别书评人；请在作者元数据中补填书评人（命令行 --author-cn），再点“预览元数据”核对。")


def cli_output_identity(args, source, metadata, *, lang, structured, overrides,
                        source_author, fail, report_name_error):
    """CLI 命名与书评写前校验；普通文章仍调用门面提供的既有作者推断。"""
    if args.article_type == "bookreview":
        review = inspect_review(source, [metadata] if metadata else [],
                                book_title=args.review_book_title, lang=lang)
        author = review.author
        author_why = "可靠的源稿书评人署名"
    else:
        author, author_why = source_author(source, metadata)
    try:
        name, name_why = naming.resolve_output_name(
            explicit_name=args.name,
            explicit_author=args.author,
            author_from_source=author,
            source_desc=Path(source).name,
        )
    except naming.AuthorNameError as exc:
        report_name_error("name")
        if args.article_type == "bookreview":
            fail("未识别可靠的源稿书评人，无法自动命名；请填写输出文件夹名（命令行 --name），"
                 "或指定命名用姓名（--author）。署名信息请在“预览元数据”中核对、补填。")
        fail(str(exc))
    print(f"第一作者  {author or '（未从源读到）'}  ← {author_why or '用户指定'}")
    print(f"输出名    {name}  ← {name_why}")

    for h in naming.homographs(author or args.author or ""):
        print(f"  ⚠ 多音字需确认：{h}  如读音不对，请用 --name 显式指定")

    # 先完成命名；预估不要求书目/署名。正式校验必须早于任何 --force 清理。
    if args.article_type == "bookreview" and not args.dry_run:
        try:
            require_book(review)
            review.author = manual_author(structured, overrides, lang=lang) or review.author
            require_author(review)
        except ValueError as exc:
            fail(str(exc))
    # 人工作者元数据只用于署名，不改变上述自动命名或预估回执的源稿作者。
    return author, name


def required(pairs, article_type):
    if article_type != "bookreview":
        return pairs
    return [(k, v) for k, v in pairs if k in (
        "mytitle", "myrunningtitle", "myfirstauthor", "myfirstaffiliation", "myfirstemail")]


def prepare_template(tpl: str, article_type: str | None, info: Review | None = None) -> str:
    if article_type is None:
        return tpl
    tpl = latex.set_field(tpl, "myarticletype", "bookreview" if article_type == "bookreview" else "original")
    if article_type != "bookreview":
        return tpl
    require_book(info)
    for name, value in (("reviewbooktitle", info.book), ("reviewbooktitleEN", info.edition)):
        tpl = latex.replace_macro_value(tpl, name, value)
    # 编辑与另语种摘要仅在生成稿停印；保留模板文后署名的原位置。
    tpl = re.sub(r"\\begin\{flushright\}\s*\\myeditor\s*\\end\{flushright\}", "", tpl)
    for suffix in ("EN", "CN"):
        pattern = (r"\\ifthenelse\s*\{\\equal\s*\{\\mytitle" + suffix
                   + r"\}\s*\{null\}\}\s*\{\}\s*\{%?\s*\\newpage\s*\\printtitlepage" + suffix + r"\s*\}")
        tpl = re.sub(pattern, "", tpl)
    anchor = r"\ifthenelse{\equal{\myarticletype}{original}}{}"
    start = tpl.find(anchor)
    if start < 0:
        raise ValueError("书评模板缺少文后署名块，请使用公开 CN/EN 模板")
    opening = tpl.find("{", start + len(anchor))
    end = latex.match_brace(tpl, opening)
    is_en = "mytitleCN" in latex.parse_macros(tpl)
    signature = (r"\myfirstauthor\\" + "\n" + r"\myfirstaffiliation\\" + "\n" + r"\myfirstemail"
                 if is_en else r"{\kaishu \myfirstauthor}\quad\myfirstaffiliation\quad\myfirstemail")
    tpl = tpl[:start] + "\\begin{flushright}\n" + signature + "\n\\end{flushright}" + tpl[end + 1:]
    return tpl


def clean_tex_body(body: str, info: Review) -> str:
    # 只删已认定的题下书目和明确署名的整行，不按全局字符串替换正文。
    lines = body.splitlines()
    # 调用点在 extract_body_text 后、任何正文改写前；不做按文本全局删除。
    if lines != info.lines:
        return body
    return "\n".join(line for i, line in enumerate(lines) if i not in info.remove)


def clean_tex_source(raw: str, info: Review) -> str:
    if raw.splitlines() != info.source_lines:
        return raw
    return "\n".join(line for i, line in enumerate(info.source_lines) if i not in info.source_remove)
