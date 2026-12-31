r"""目录摘要推送：**确定性 docx 渲染**（空白母版 + 块原型）。

设计（B-225 契约 §3）
---------------------
  · **母版** `assets/master.docx`：由参考模板机器化去正文（只留 styles/settings/theme/sectPr），
    文档级样式全部继承母版；docProps 固定值（无真实姓名、无当前时间）。
  · **块原型** `assets/prototypes.json`：从参考实例抽取的「格式 only + 占位文本」片段
    （期头/目录标题/表格行/论文摘要块）。公开仓里**没有任何真实标题、姓名、摘要**。
  · 渲染 = 按块克隆原型、填文本；`@@TEXT@@` 是唯一占位符。
  · **确定性**：zip 条目固定时间戳(1980-01-01)与固定顺序、docProps 固定、
    不写随机 id/当前时间 → 同输入两遍**逐字节相同**。
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from typing import TYPE_CHECKING
import zipfile

from lxml import etree

from ..pushcopy import collect as _collect

if TYPE_CHECKING:
    from ..orderdraft import OrderRow

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
q = lambda tag: "{%s}%s" % (W, tag)

_ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
_MASTER = os.path.join(_ASSETS, "master.docx")
_PROTOS = os.path.join(_ASSETS, "prototypes.json")
_TOKEN = "@@TEXT@@"

#: 固定 zip 时间戳（与参考模板一致；确定性口径）
_ZIP_DATE = (1980, 1, 1, 0, 0, 0)


# ── 基础工具 ───────────────────────────────────────────────────────────


def _protos() -> dict:
    with open(_PROTOS, encoding="utf-8") as fh:
        return json.load(fh)


def _fragments(xml: str) -> list:
    """把一段（可能多个顶层元素的）w: 片段解析成元素列表。"""
    root = etree.fromstring(('<w:snippet xmlns:w="%s">' % W + xml + "</w:snippet>").encode("utf-8"))
    return list(root)


def _clone_par(xml: str, text: str) -> etree._Element:
    """克隆一个段落原型，把 `@@TEXT@@` 换成 text（lxml 负责 XML 转义）。"""
    root = etree.fromstring(('<w:snippet xmlns:w="%s">' % W + xml + "</w:snippet>").encode("utf-8"))
    par = root[0]
    replaced = False
    for t in par.iter(q("t")):
        if t.text is not None and _TOKEN in t.text:
            t.text = t.text.replace(_TOKEN, text)
            replaced = True
    assert replaced, "原型段落缺少 %s 占位符：%s" % (_TOKEN, xml[:80])
    return par


#: 专栏区域边框（用户 2026-10-25 三轮要求，参考实例 2026 年第 5 期 docx）：
#: 专栏/主持人行 + 专栏文章条目的单元格**内部边框取消**（tcBorders=nil）——
#: 参考实例正是这样区分专栏文章的（标题行 bottom=nil、right=single；专栏条目行
#: 标题 cell top/bottom/right=nil、作者 cell top/bottom/left=nil/right=single；
#: 最后一条专栏条目 bottom 留空 → 继承表格底边框，形成与普通文章之间的分隔线）。
#: `bottom: None` = **删除**原型里已有的 bottom 元素（不是 bottom=nil）：
#: 双语原型 en_entry/zh_entry 自带 bottom=nil，末条栏目行若只“不设置”仍会留下 nil，
#: 无法继承表样式底边框；中文原型没有 bottom，删除是空操作。
_BORDER_SPECS = {
    "host": {0: {"bottom": "nil", "right": "single"}},
    "book_heading_0": {"top": "single", "left": "single", "bottom": "nil", "right": "single"},
    "col_0": {"top": "nil", "bottom": "nil", "right": "nil"},
    "col_1": {"top": "nil", "bottom": "nil", "left": "nil", "right": "single"},
    "col_last_0": {"top": "nil", "right": "nil", "bottom": None},
    "col_last_1": {"top": "nil", "left": "nil", "right": "single", "bottom": None},
}


def _apply_cell_border(tc: etree._Element, ci: int, tag: str) -> None:
    """按 `tag` 给目录单元格加/合并 `w:tcBorders`（只用于专栏区域）。"""
    if not tag:
        return
    book = tag in ("book_heading", "book", "book_last")
    tag = {"book": "col", "book_last": "col_last"}.get(tag, tag)
    if tag == "host":
        spec = _BORDER_SPECS["host"].get(ci) or _BORDER_SPECS["host"].get(0, {})
    else:
        spec = _BORDER_SPECS.get(f"{tag}_{ci}", {})
    if not spec:
        return
    tcpr = tc.find(q("tcPr"))
    if tcpr is None:
        tcpr = etree.Element(q("tcPr"))
        tc.insert(0, tcpr)
    borders = tcpr.find(q("tcBorders"))
    if borders is None:
        borders = etree.Element(q("tcBorders"))
        # `w:tcPr` 子元素顺序是 schema 序列：tcBorders 必须在 vAlign 之前。
        order = ("cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "tcBorders",
                 "shd", "noWrap", "tcMar", "textDirection", "tcFitText", "vAlign",
                 "hideMark", "headers", "cellIns", "cellDel", "cellMerge", "tcPrChange")
        idx = len(tcpr)
        for i, ch in enumerate(tcpr):
            name = ch.tag.split("}")[-1]
            if name in order and order.index(name) > order.index("tcBorders"):
                idx = i
                break
        tcpr.insert(idx, borders)
    # `w:tcBorders` 子元素顺序也是 schema 序列：top, left, bottom, right, insideH, …
    _side_order = ("top", "left", "bottom", "right", "insideH", "insideV",
                   "tl2br", "tr2bl")
    for side in _side_order:
        if side not in spec:
            continue
        val = spec[side]
        el = borders.find(q(side))
        if val is None:
            if el is not None:
                borders.remove(el)
            continue
        if el is None:
            el = etree.SubElement(borders, q(side))
        el.set(q("val"), val)
        if val == "single":
            el.set(q("sz"), "4")
            el.set(q("space"), "0")
            el.set(q("color"), "auto")
    if book:
        # 原型可能已有底边和右边；合并新边框后仍须按 OOXML 顺序排列。
        for side in _side_order:
            edge = borders.find(q(side))
            if edge is not None:
                borders.append(edge)


def _display_width(s: str) -> int:
    """粗略显示宽度（CJK/全角=2，其它=1），用于 zh 体例专栏行对齐主持人。"""
    w = 0
    for ch in s:
        w += 2 if ord(ch) > 0x2E7F or ch in "（）【】《》“”、，。：；！？—…" else 1
    return w


def _blank(xml: str) -> etree._Element:
    root = etree.fromstring(('<w:snippet xmlns:w="%s">' % W + xml + "</w:snippet>").encode("utf-8"))
    return root[0]


# ── 表格构建 ───────────────────────────────────────────────────────────


def _build_table(mode_table: dict, rows: list,
                 *, used: list[str]) -> etree._Element:
    """按行原型拼 `<w:tbl>`。

    `rows` = [(行原型名, 每个 cell 的文本列表[, 是否专栏缩进])]；第 3 项缺省 = 不缩进
    （见 `_COLUMN_INDENT`）。
    """
    tbl = etree.Element(q("tbl"))
    for ch in _fragments(mode_table["open"]):
        tbl.append(ch)
    for row in rows:
        name, cell_values = row[0], row[1]
        tag = row[2] if len(row) > 2 else ""
        proto = mode_table["rows"].get(name)
        if proto is None:
            used.append(f"missing-row-prototype:{name}")
            continue
        tr = etree.Element(q("tr"))
        if proto.get("trPr"):
            for ch in _fragments(proto["trPr"]):
                tr.append(ch)
        for ci, cell in enumerate(proto["cells"]):
            tc = etree.Element(q("tc"))
            if cell.get("tcPr"):
                for ch in _fragments(cell["tcPr"]):
                    tc.append(ch)
            _apply_cell_border(tc, ci, tag)
            values = cell_values[ci] if ci < len(cell_values) else []
            if cell["slot"] == "none":
                for px in cell["paras"]:
                    tc.append(_blank(px))
            else:
                if not cell["paras"]:
                    tc.append(etree.Element(q("p")))
                    continue
                tmpl = cell["paras"][0]
                for v in (values or [""]):
                    tc.append(_clone_par(tmpl, v))
            tr.append(tc)
        if tag == "book_heading":
            # Reuse the current mode's heading prototype, merging across both
            # title/author columns. No host cell or host label is carried over.
            cells = tr.findall(q("tc"))
            tc = cells[0]
            tcpr = tc.find(q("tcPr"))
            grid = tbl.findall(q("tblGrid") + "/" + q("gridCol"))
            span = tcpr.find(q("gridSpan"))
            if span is None:
                span = etree.Element(q("gridSpan"))
                width = tcpr.find(q("tcW"))
                tcpr.insert(list(tcpr).index(width) + 1 if width is not None else 0, span)
            span.set(q("val"), str(len(grid) or len(cells)))
            width = tcpr.find(q("tcW"))
            if grid and width is not None:
                width.set(q("w"), str(sum(int(col.get(q("w"))) for col in grid)))
            for cell in cells[1:]:
                tr.remove(cell)
            for par in tc.findall(q("p")):
                props = par.find(q("pPr"))
                if props is None:
                    props = etree.Element(q("pPr"))
                    par.insert(0, props)
                for name in ("keepNext", "keepLines"):
                    el = props.find(q(name))
                    if el is None:
                        el = etree.Element(q(name))
                        previous = props.find(q("keepNext")) if name == "keepLines" else props.find(q("pStyle"))
                        props.insert(list(props).index(previous) + 1 if previous is not None else 0, el)
                    el.set(q("val"), "1")
        if tag in {"book_heading", "book", "book_last"}:
            # A heading must stay with a complete first member row, while
            # subsequent members remain free to paginate independently.
            props = tr.find(q("trPr"))
            if props is None:
                props = etree.Element(q("trPr"))
                tr.insert(0, props)
            if props.find(q("cantSplit")) is None:
                props.insert(0, etree.Element(q("cantSplit")))
        tbl.append(tr)
    return tbl


def _zh_host_text(issue: "_collect.IssueData") -> str:
    """zh 体例：专栏/主持人**整行合并**，用空格把主持人顶到同实例的位置。"""
    col = issue.column
    assert col is not None
    label = f"{col.label}：{col.name}"
    pad = max(2, 62 - _display_width(label))
    host = f"主持人：{col.host}" if col.host else ""
    return label + (" " * pad if host else "") + host


def _column_tags(entries: list, *, enabled: bool) -> list[str]:
    """按 `TocEntry.is_column` 给条目排 col/col_last tag（末条栏目行去掉内部底边框）。"""
    if not enabled:
        return [""] * len(entries)
    col_positions = [i for i, e in enumerate(entries) if e.is_column]
    last_col = col_positions[-1] if col_positions else None
    return [("col_last" if i == last_col else "col") if i in col_positions else ""
            for i in range(len(entries))]


def _toc_entry_rows(issue: "_collect.IssueData", mode_name: str, *, english: bool,
                    annual: bool) -> list:
    """Keep source order; insert one independent book heading per language/issue."""
    entries = issue.en_entries if english else issue.zh_entries
    tags = _column_tags(entries, enabled=not annual)
    books = [entry.is_book_symposium for entry in entries]
    rows = []
    headed = False
    for i, (entry, tag) in enumerate(zip(entries, tags)):
        if books[i]:
            if not headed:
                if mode_name == "annual_bi":
                    prototype = "en_section" if english else "zh_section"
                elif english:
                    prototype = "en_column"
                else:
                    prototype = "host_merged" if mode_name == "zh" else "host2"
                rows.append((prototype, [["Book Symposium" if english else "书评专栏"]], "book_heading"))
                headed = True
            tag = "book" if i + 1 < len(books) and books[i + 1] else "book_last"
        elif tag == "col" and i + 1 < len(books) and books[i + 1]:
            tag = "col_last"
        if english:
            title = [" ".join(entry.title_lines)]
        elif mode_name == "bi":
            title = list(entry.title_lines)
        else:
            title = ["".join(entry.title_lines)] if entry.title_lines else [""]
        rows.append(("en_entry" if english else "zh_entry",
                     [title, [(", " if english else "，").join(entry.authors)]], tag))
    return rows


def _issue_table_rows(issue: "_collect.IssueData", mode_name: str, *, annual: bool
                      ) -> list[tuple[str, list[list[str]]]]:
    bi = mode_name in ("bi", "annual_bi")
    rows: list[tuple[str, list[list[str]]]] = []
    if bi:
        # 年度双语原型没有普通栏目行。有书评专栏时，两种分区必须同时可辨；
        # 此时借用本语种的跨列标题行，不改变没有书评专栏的既有年度版式。
        mixed_annual = annual and any(e.is_book_symposium for e in issue.zh_entries + issue.en_entries)
        rows.append(("en_section", [["英文目录"]]))
        en_col = issue.en_column
        if en_col is not None and en_col.name:
            label = en_col.label or "Column"
            rows.append(("en_section" if mixed_annual else "en_column", [[f"{label}: {en_col.name}"]]))
        rows.extend(_toc_entry_rows(issue, mode_name, english=True, annual=annual))
        rows.append(("zh_section", [["中文目录"]]))
        if issue.column is not None:
            if _has_row(issue, mode_name, "host2"):
                rows.append(("host2", [[f"{issue.column.label}：{issue.column.name}"],
                                       [f"主持人：{issue.column.host}" if issue.column.host else ""]]))
            elif _has_row(issue, mode_name, "host_merged"):
                rows.append(("host_merged", [[_zh_host_text(issue)]]))
            elif mixed_annual:
                host = f"　主持人：{issue.column.host}" if issue.column.host else ""
                rows.append(("zh_section", [[f"{issue.column.label}：{issue.column.name}{host}"]]))
        rows.extend(_toc_entry_rows(issue, mode_name, english=False, annual=annual))
    else:
        if issue.column is not None:
            host_tag = "" if annual else "host"
            if _has_row(issue, mode_name, "host_merged"):
                rows.append(("host_merged", [[_zh_host_text(issue)]], host_tag))
            else:
                rows.append(("host2", [[f"{issue.column.label}：{issue.column.name}"],
                                       [f"主持人：{issue.column.host}" if issue.column.host else ""]]))
        rows.extend(_toc_entry_rows(issue, mode_name, english=False, annual=annual))
    return rows


def _has_row(issue: "_collect.IssueData", mode_name: str, row: str) -> bool:
    """该模式原型里有没有这一行（年度实例某些块没有专栏行 → 同实例省略）。"""
    return row in _TRACK["rows"].get(mode_name, set())


#: 渲染期间记录实际用到的原型（诊断用；同时让 `_has_row` 不看全局）
_TRACK: dict = {"rows": {}, "used": []}


# ── 文档骨架 ───────────────────────────────────────────────────────────


def _master_parts() -> tuple[dict, list]:
    z = zipfile.ZipFile(_MASTER)
    order = z.namelist()
    parts = {name: z.read(name) for name in order}
    return parts, order


def _document_root() -> etree._Element:
    parts, _order = _master_parts()
    return etree.fromstring(parts["word/document.xml"])


def _write_docx(root: etree._Element, out_path: str) -> None:
    """固定 zip 时间戳/顺序写出；先临时文件再 rename（覆盖不留 .bak）。

    ⚠️ 根标签必须**逐字节沿用母版原始 `<w:document …>`**（含全部 xmlns 声明）：
    lxml 重序列化只保留「实际用到」的命名空间声明，而母版根上的
    `mc:Ignorable="w14 w15 … wp14"` 仍引用这些前缀 —— 缺声明 = MCE 无效，
    Word 打开时报「发现无法读取的内容」并要求修复（B-225 交付后用户实测，2026-10-25 修复）。
    正文仍用 lxml 序列化（清理无用命名空间、保持确定性），只拼接母版根前缀。
    """
    etree.cleanup_namespaces(root)
    parts, order = _master_parts()
    master_doc = parts["word/document.xml"]
    m = re.search(rb"<w:document[^>]*>", master_doc)
    if m is None:
        raise ValueError("母版 word/document.xml 缺 <w:document> 根标签")
    body = root.find(q("body"))
    if body is None:
        raise ValueError("渲染树缺 <w:body>")
    body_xml = etree.tostring(body, encoding="UTF-8")
    doc_xml = master_doc[:m.start()] + m.group(0) + body_xml + b"</w:document>"
    parts = dict(parts)
    parts["word/document.xml"] = doc_xml
    out_dir = os.path.dirname(out_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".pushcopy-", dir=out_dir or ".")
    try:
        with os.fdopen(fd, "wb") as fh, zipfile.ZipFile(fh, "w", zipfile.ZIP_DEFLATED) as z:
            for name in order:
                zi = zipfile.ZipInfo(name, date_time=_ZIP_DATE)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = 0o644 << 16
                z.writestr(zi, parts[name])
        os.replace(tmp, out_path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _body(root: etree._Element) -> etree._Element:
    body = root.find(q("body"))
    for ch in list(body):
        if ch.tag != q("sectPr"):
            body.remove(ch)
    return body


def _insert(body: etree._Element, children: list) -> None:
    sect = body.find(q("sectPr"))
    at = list(body).index(sect) if sect is not None else len(body)
    for i, ch in enumerate(children):
        body.insert(at + i, ch)


def render_order_draft_docx(rows: list[OrderRow], out_path: str) -> None:
    """Write a plain two-column table for the readable articles."""
    root = _document_root()
    body = _body(root)
    table = etree.Element(q("tbl"))
    grid = etree.SubElement(table, q("tblGrid"))
    for width in ("6000", "3000"):
        etree.SubElement(grid, q("gridCol"), {q("w"): width})
    values = [("题名", "作者")]
    values.extend((row.title, "，".join(row.authors)) for row in rows
                  if row.state in {"ok", "missing_field"})
    for title, authors in values:
        table_row = etree.SubElement(table, q("tr"))
        for value in (title, authors):
            cell = etree.SubElement(table_row, q("tc"))
            paragraph = etree.SubElement(cell, q("p"))
            run = etree.SubElement(paragraph, q("r"))
            etree.SubElement(run, q("t")).text = value
    _insert(body, [table])
    _write_docx(root, out_path)


# ── 当期渲染 ───────────────────────────────────────────────────────────


def _abstract_block(mode: dict, art: "_collect.Article", *, join_title: bool) -> list:
    children: list = []
    title_lines = art.title_lines
    if join_title:
        title_lines = ["".join(title_lines)] if title_lines else []
    for line in title_lines:
        children.append(_clone_par(mode["abs_title"], line))
    affs = list(art.affiliations) + [""] * len(art.authors)
    for i, author in enumerate(art.authors):
        aff = affs[i] if i < len(affs) else ""
        text = f"{author}（{aff}）" if aff else author
        children.append(_clone_par(mode["abs_author"], text))
    children.append(_clone_par(mode["abs_body"], "摘要：" + art.abstract))
    return children


def render_issue_docx(issue: "_collect.IssueData", out_path: str) -> None:
    """当期：期头 3 行 + 目录（可含英文段）+ 专栏/主持人 + 论文摘要块。"""
    protos = _protos()
    mode_name = "bi" if issue.with_en_toc else "zh"
    mode = protos["modes"][mode_name]
    _TRACK["rows"] = {name: set(m["table"]["rows"]) for name, m in protos["modes"].items()}
    _TRACK["used"] = []
    root = _document_root()
    body = _body(root)
    children: list = []
    for xml, line in zip(mode["header"], issue.header_lines):
        children.append(_clone_par(xml, line))
    children.append(_blank(mode["blank"]))
    children.append(_clone_par(mode["toc_title"],
                               "中英文对照目录" if issue.with_en_toc else "目录"))
    rows = _issue_table_rows(issue, mode_name, annual=False)
    children.append(_build_table(mode["table"], rows, used=_TRACK["used"]))
    for xml in mode["after_table"]:
        children.append(_blank(xml))
    blocks = [a for a in issue.articles if a.abstract.strip()]
    if blocks:
        # 实例顺序：目录表 → N 个空段 →「论文摘要」节标题（14pt 加粗居中）→ 论文块
        children.append(_clone_par(mode["abs_section"], "论文摘要"))
    for idx, art in enumerate(blocks):
        children.extend(_abstract_block(mode, art, join_title=not issue.with_en_toc))
        if idx < len(blocks) - 1:
            for xml in mode["abs_gap"]:
                children.append(_blank(xml))
    for xml in mode["tail"]:
        children.append(_blank(xml))
    _insert(body, children)
    _write_docx(root, out_path)


# ── 年度渲染 ───────────────────────────────────────────────────────────


def render_annual_docx(issues: list, year: int, out_path: str) -> None:
    """年度：逐期拼接「期头 + 目录」，块间空段按年度实例；不含摘要。"""
    protos = _protos()
    _TRACK["rows"] = {name: set(m["table"]["rows"]) for name, m in protos["modes"].items()}
    _TRACK["used"] = []
    root = _document_root()
    body = _body(root)
    children: list = []
    for bi, issue in enumerate(issues):
        mode_name = "annual_bi" if issue.with_en_toc else "annual_zh"
        mode = protos["modes"][mode_name]
        for xml, line in zip(mode["header"], issue.header_lines):
            children.append(_clone_par(xml, line))
        # 年度实例：期头 3 行后**直接**接目录标题（没有当期那种空段）
        children.append(_clone_par(mode["toc_title"],
                                   "中英文对照目录" if issue.with_en_toc else "目录"))
        rows = _issue_table_rows(issue, mode_name, annual=True)
        children.append(_build_table(mode["table"], rows, used=_TRACK["used"]))
        if bi < len(issues) - 1:
            gap = (mode.get("block_gap") or [])[:4]
            for xml in gap:
                children.append(_blank(xml))
        else:
            for xml in mode["tail"]:
                children.append(_blank(xml))
    _insert(body, children)
    _write_docx(root, out_path)
