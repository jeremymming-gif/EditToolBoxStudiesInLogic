"""书评 Word 输入适配；保留 XML 格式、脚注、公式、图片和文献解析通道。"""
from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path
import re

from .article_type import Review


def parse_review(source: str, info: Review, **kwargs):
    """只在临时副本移出已识别题头/署名，再复用既有 Word 解析器。"""
    from lxml import etree
    from .docxxml import W_NS, W_P, _para_segments, merge_segs
    from .docxsource import parse_docx

    with zipfile.ZipFile(source) as original:
        root = etree.fromstring(original.read("word/document.xml"))
        body = root.find(f"{{{W_NS}}}body")
        if body is None:
            raise ValueError("Word 书评没有正文")
        index = 0
        for el in list(body):
            if el.tag == W_P and merge_segs(_para_segments(el)):
                if index in info.remove:
                    body.remove(el)
                index += 1
        # 固定两段前言，让既有 start=2 路径保留无摘要书评的首段正文。
        for text in reversed((info.title, info.author or "【书评人待补填】")):
            p = etree.Element(W_P)
            run = etree.SubElement(p, f"{{{W_NS}}}r")
            etree.SubElement(run, f"{{{W_NS}}}t").text = text
            body.insert(0, p)
        with tempfile.TemporaryDirectory(prefix="slcn-review-") as tmp:
            adapted = Path(tmp) / "source.docx"
            with zipfile.ZipFile(adapted, "w") as target:
                for entry in original.infolist():
                    target.writestr(entry, etree.tostring(root) if entry.filename == "word/document.xml"
                                    else original.read(entry.filename))
            doc = parse_docx(str(adapted), **kwargs)
    doc.path = source
    if info.subtitle:
        if any("\u4e00" <= c <= "\u9fff" for c in info.title):
            doc.subtitle = info.subtitle
        else:
            doc.subtitle_en = info.subtitle
    # 书目作者或解析器的首段猜测不能回流为书评人元数据。
    doc.author = info.author
    doc.author_cn = info.author if any("\u4e00" <= c <= "\u9fff" for c in info.author) else ""
    doc.author_en = "" if doc.author_cn else info.author
    doc.author_meta = [a for a in doc.author_meta if a.get("name") == info.author]
    if info.affiliation:
        attr = "affiliation_cn" if any("\u4e00" <= c <= "\u9fff" for c in info.affiliation) else "affiliation_en"
        setattr(doc, attr, info.affiliation)
    doc.email = info.email or doc.email
    # 不能结构化的文献原文仍随成稿保留；不编造 BibTeX 字段。
    normalize = lambda s: re.sub(r"\s+", "", s)
    represented = {normalize(s) for s in doc.ref_raw_by_key.values()}
    unparsed = [s for s in doc.ref_raw_lines if normalize(s) not in represented]
    if unparsed:
        from .wordcore import escape_latex
        heading = "参考文献（待核对）" if any("\u4e00" <= c <= "\u9fff" for c in info.title) else "References (to check)"
        doc.body += "\n\\section*{" + heading + "}\n" + "\n\n".join(map(escape_latex, unparsed))
        doc.warnings.append(f"{len(unparsed)} 行参考文献未能结构化，已在成稿文末保留原文，请核对。")
    return doc
