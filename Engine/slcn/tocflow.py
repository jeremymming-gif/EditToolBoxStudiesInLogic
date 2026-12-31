r"""B-408: self-contained, measured bilingual TOC, without template inheritance.

Refresh contract v1: ``\TOCEntry{UTF8-folder-hex}{decimal-page}{indent-mm}
{safe-title}{safe-authors}`` (one physical line). Only argument 2 is a page.
Recompile both files and revalidate page/overflow/glyph checks after refreshing;
these anchors do not by themselves authorize an existing delivery replacement.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import unicodedata
from pathlib import Path

from . import platform as plat
from .toc import TocEntry, TocSettings
from .toctemplate import english_month_name

_STEMS = (("zh", "Chinese Content"), ("en", "contents"))
# Literal data never reaches TeX's control-sequence scanner except through this
# small grammar. In particular input/write/catcode/csname/def are not accepted.
_FORMAT = {"emph", "textit", "textbf", "textrm", "textsf", "textsc", "textnormal",
           "mathrm", "mathbf", "mathit", "mathsf", "mathbb", "mathcal", "mathfrak",
           "operatorname", "text", "underline", "overline", "bar", "hat", "tilde",
           "vec", "dot", "ddot", "sqrt"}
_SYMBOLS = set("alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota "
               "kappa lambda mu nu xi pi varpi rho varrho sigma varsigma tau upsilon "
               "phi varphi chi psi omega Gamma Delta Theta Lambda Xi Pi Sigma Upsilon "
               "Phi Psi Omega forall exists nexists neg land lor wedge vee to rightarrow "
               "leftarrow leftrightarrow Rightarrow Leftarrow Leftrightarrow implies iff "
               "mapsto models vdash dashv Vdash bot top in notin subset subseteq supset "
               "supseteq emptyset varnothing cup cap setminus times cdot circ le leq ge "
               "geq neq equiv approx sim simeq cong infty aleph ell prime partial nabla "
               "ldots cdots dots LaTeX TeX lnot lrightarrow langle rangle lbrace rbrace "
               "lvert rvert lVert rVert mid parallel perp pm mp ast star hbar Re Im".split())
_ESCAPE = {"%": r"\%", "&": r"\&", "#": r"\#", "_": r"\_",
           "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
_PLACEHOLDER = re.compile(r"^(?:none|null|todo|tbd|n/?a|unknown|[-?？…]+|待补.*|待填.*|缺失.*|占位.*)$", re.I)


def _safe(value: str) -> str:
    """Parse balanced inline formatting/math; reject commands outside the grammar."""
    if not isinstance(value, str) or len(value) > 20000:
        raise ValueError("目录文本类型或长度不合法")
    if any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} and c not in "\n\r\t" for c in value):
        raise ValueError("目录文本含控制字符或不可见方向字符")
    if "^^" in value or "$$" in value:
        raise ValueError("目录不支持 TeX 字符重编码或陈列数学，请使用行内格式")
    value = re.sub(r"\s+", " ", value).strip()
    pos = 0
    math = False

    def scan(group: bool = False, depth: int = 0) -> str:
        nonlocal pos, math
        if depth > 40:
            raise ValueError("目录文本分组过深")
        out: list[str] = []
        start_math = math
        while pos < len(value):
            c = value[pos]
            pos += 1
            if c == "}":
                if not group:
                    raise ValueError("目录文本花括号不配对")
                if math != start_math:
                    raise ValueError("目录数学定界符不配对")
                return "".join(out)
            if c == "{":
                out.append("{" + scan(True, depth + 1) + "}")
            elif c == "$":
                math = not math
                out.append("$")
            elif c == "\\":
                m = re.match(r"[A-Za-z]+|.", value[pos:])
                if not m:
                    raise ValueError("目录文本末尾反斜杠不完整")
                cmd = m.group()
                pos += len(cmd)
                if cmd in {"edash", "cndash", "textendash", "textemdash"}:
                    out.append("—" if cmd in {"edash", "textemdash"} else "–")
                elif cmd in {"%", "&", "#", "_", "$", "{", "}"}:
                    out.append("\\" + cmd)
                elif cmd in {"\\", "newline"}:
                    out.append(" ")
                elif cmd in {",", ";", ":", "!", " "}:
                    out.append("\\" + cmd)
                elif cmd in _SYMBOLS:
                    out.append("\\" + cmd + " ")
                    while pos < len(value) and value[pos].isspace():
                        pos += 1
                elif cmd in _FORMAT or cmd == "frac":
                    out.append("\\" + cmd)
                    for _ in range(2 if cmd == "frac" else 1):
                        while pos < len(value) and value[pos] == " ":
                            pos += 1
                        if pos == len(value) or value[pos] != "{":
                            raise ValueError(f"目录格式命令 {cmd} 需要花括号参数")
                        pos += 1
                        out.append("{" + scan(True, depth + 1) + "}")
                elif cmd in {"'", '"', "`", "^", "~", "=", ".", "c", "v", "u", "H", "r"}:
                    if pos < len(value) and value[pos] == "{":
                        pos += 1
                        accent = scan(True, depth + 1)
                    elif pos < len(value) and value[pos].isalpha():
                        accent = value[pos]
                        pos += 1
                    else:
                        raise ValueError("目录重音命令参数不合法")
                    out.append("\\" + cmd + "{" + accent + "}")
                else:
                    raise ValueError(f"目录含不支持的 TeX 命令：{cmd}，请改用纯文本或常用行内格式")
            else:
                out.append(c if math and c in "_^" else _ESCAPE.get(c, c))
        if group:
            raise ValueError("目录文本花括号不配对")
        return "".join(out)

    result = scan()
    if math:
        raise ValueError("目录数学定界符不配对")
    return result


def _required(value: str, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or _PLACEHOLDER.fullmatch(value.strip().strip("[]【】<>")):
        raise ValueError(f"{label}缺失或为占位内容，请补齐")
    result = _safe(value)
    # Groups or formatting without visible content are not valid metadata.
    visible = re.sub(r"\\[A-Za-z]+|[{}$\s]", "", result)
    if not visible and not re.search(r"\\(?:" + "|".join(_SYMBOLS) + r")\b", result):
        raise ValueError(f"{label}没有可见内容")
    return result


_PREAMBLE = r"""\usepackage[paperwidth=176mm,paperheight=250mm,textwidth=130mm,textheight=203mm,inner=27.4mm,top=TOPMMmm]{geometry}
\usepackage{amsmath,amssymb}
\setmainfont{Times New Roman}
\pagestyle{empty}
\setlength{\parindent}{0pt}
\setlength{\parskip}{0pt}
\newbox\FlowPage
\newbox\FlowEntry
\newbox\FlowPending
\newbox\FlowAuthor
\newcount\FlowIndex
\FlowIndex=0
\newcommand{\FlowAdd}[1]{%
  \global\advance\FlowIndex by 1
  \setbox\FlowEntry=\vbox{\hsize=\textwidth #1}%
  \typeout{SLCN-HEIGHT:\the\FlowIndex:\the\dimexpr\ht\FlowEntry+\dp\FlowEntry\relax}%
  __SLCN_FLOW_OUTPUT__
}
\newcommand{\TOCSection}[1]{%
  \global\setbox\FlowPending=\vbox{\hsize=\textwidth\vskip3mm
    {\large\bfseries #1\par}\vskip3mm}%
}
% v1 arguments: UTF8 folder hex / decimal page / indent mm / title / authors.
\newcommand{\TOCEntry}[5]{%
  \FlowAdd{\unvcopy\FlowPending
    \moveright#3mm\vbox{\hsize=\dimexpr\textwidth-#3mm\relax
      \fontsize{FONTSIZE}{BASELINE}\selectfont
      \setlength{\emergencystretch}{1em}%
      ENTRYBODY
    }}%
  \global\setbox\FlowPending=\vbox{}
}
"""

_ZH_ENTRY = r"""\setbox\FlowAuthor=\hbox{\fontsize{11}{14}\selectfont {\kaishu #5}\quad #2}%
      \ifdim\wd\FlowAuthor>.6\hsize
        #4\par{\fontsize{11}{14}\selectfont\raggedleft {\kaishu #5}\quad #2\par}%
      \else
        #4\unskip\nobreak\hfill\penalty50\hbox{}\nobreak\hfill\box\FlowAuthor\par
      \fi"""
_EN_ENTRY = r"""{\raggedright #4\par}\vskip.7mm
      {\fontsize{10}{13}\selectfont\itshape #5\unskip\nobreak\hfill\penalty50\hbox{}\nobreak\hfill\textup{#2}\par}"""

def _source(entries: list[TocEntry], settings: TocSettings, lang: str,
            volume: str, issue: str, year: str, total: str) -> str:
    zh = lang == "zh"
    pre = (_PREAMBLE.replace("TOPMM", "25.3" if zh else "20.3")
           .replace("FONTSIZE", "12")
           .replace("BASELINE", "18" if zh else "14")
           .replace("ENTRYBODY", _ZH_ENTRY if zh else _EN_ENTRY))
    month = int(issue) * 2
    if zh:
        header = (rf"\begin{{flushright}}\fontsize{{10.5}}{{13}}\selectfont\heiti "
                  rf"逻辑学研究（双月刊）\\第 {volume} 卷，第 {issue} 期，总第 {total} 期\\"
                  rf"{year} 年第 {issue} 期，{month} 月 18 日出版\end{{flushright}}"
                  r"\vskip4mm{\fontsize{20.7}{24}\selectfont\songti 目\qquad 录\par}")
    else:
        header = (rf"\begin{{flushright}}\bfseries Studies in Logic\\"
                  rf"Volume {volume}, Number {issue}, {english_month_name(month)} {year}"
                  r"\end{flushright}\vskip1mm{\bfseries TABLE OF CONTENTS\par}")
    rows = [rf"% SLCN-TOCFLOW v1 {lang}",
            r"\documentclass[b5paper," + ("11pt" if zh else "10pt") + r",twoside,fontset=windows]{ctexart}", pre,
            r"\begin{document}", r"\FlowAdd{" + header + r"\vskip2mm\hrule\vskip4mm}"]
    names = [e.folderName for e in entries]
    column = settings.is_column_enabled
    if column:
        label = settings.chinese_column_title if zh else settings.english_column_title
        label = _required(label, "栏目标题")
        if zh:
            label += r"\hfill {\normalfont\kaishu 主持人：" + _required(settings.columnHost, "主持人") + "}"
        rows.append(r"\TOCSection{" + label + "}")
    for index, entry in enumerate(entries):
        book = entry.folderName in settings.bookSymposiumArticles
        if book and (index == 0 or entries[index - 1].folderName not in settings.bookSymposiumArticles):
            rows.append(r"\TOCSection{" + ("书评专栏" if zh else "Book Symposium") + "}")
        title = _required(entry.chineseTitle if zh else entry.englishTitle, "中文题名" if zh else "英文题名")
        authors = entry.chineseAuthors if zh else entry.englishAuthors
        if not isinstance(authors, list) or not authors:
            raise ValueError("中文作者缺失" if zh else "英文作者缺失")
        author = ("，" if zh else ", ").join(_required(a, "作者") for a in authors)
        indent = 6 if book or column and settings.in_toc(entry.folderName, names) else 0
        key = entry.folderName.encode("utf-8").hex()
        rows.append(rf"\TOCEntry{{{key}}}{{{entry.page}}}{{{indent}}}{{{title}}}{{{author}}}")
    rows += [r"__SLCN_FLOW_FINISH__", r"\end{document}"]
    return "\n".join(rows) + "\n"


def _run(folder: Path, stem: str) -> str:
    """Use the existing platform/XeLaTeX toolchain, with explicit safe options."""
    tool = shutil.which("xelatex")
    if not tool:
        raise ValueError("找不到 xelatex，请安装或配置 TeX Live")
    result = plat.run_no_window(
        [tool, "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error", f"{stem}.tex"],
        cwd=str(folder), quiet=True, timeout=60, check=False)
    text = (folder / f"{stem}.log").read_text(encoding="utf-8", errors="replace")
    if result.returncode:
        detail = next((s.strip() for s in text.splitlines() if s.startswith("!")), "请检查字体与编译日志")
        raise ValueError(f"{stem} 候选编译失败：{detail}")
    if re.search(r"Missing character:|Overfull\s+\\[hv]box", text):
        raise ValueError(f"{stem} 候选存在缺字或溢出，请调整条目")
    return text


def _plan(heights: list[float], maximum: int, capacity: float) -> tuple[int, float]:
    options = _plan_options(heights, maximum, capacity)
    if not options:
        raise ValueError(f"目录无法在 {maximum} 页内安全排下，请缩短条目或调整设置")
    return min(options, key=lambda x: (x[0] != 0, x[2]))[:2]


def _plan_options(heights: list[float], maximum: int, capacity: float) -> list[tuple[int, float, float]]:
    """Return safe splits as (split, gap, imbalance), using measured heights."""
    header, *items = heights
    if not items or any(h <= 0 or h > capacity for h in heights):
        raise ValueError("目录刊头或单篇（含栏目标题）高度超过版心")
    # 双页模式下不为凑成一页挤压篇间距。各分界保留可容纳的最大间距，
    # 先以标准间距衡量平衡度，定下分界后再均匀分配留白。
    mm = 72.27 / 25.4
    base = 4 * mm
    total = sum(items)
    if header + total + base * len(items) <= capacity:
        return [(0, base, capacity - header - total - base * len(items))]
    if maximum == 2:
        options = []
        left = header
        for k, height in enumerate(items[:-1], 1):
            left += height
            right = header + total - left
            gap = min((capacity - left) / k, (capacity - right) / (len(items) - k), 11 * mm)
            if gap >= mm:
                balance = abs(left - right + gap * (2 * k - len(items)))
                options.append((k, gap, balance))
        if options:
            # 有常规间距方案时不选紧凑的极限分页。
            return [x for x in options if x[1] >= base] or options
    gap = (capacity - header - total) / len(items)
    return [(0, gap, 0.)] if gap >= mm else []


def _replace_marker(source: str, marker: str, value: str) -> str:
    count = source.count(marker)
    if count != 1:
        raise ValueError(f"目录内部标记 {marker} 数量异常")
    return source.replace(marker, value, 1)


def _measure(folder: Path, stem: str, source: str) -> list[float]:
    path = folder / f"{stem}.tex"
    measure = _replace_marker(source, "__SLCN_FLOW_OUTPUT__", "")
    measure = _replace_marker(measure, "__SLCN_FLOW_FINISH__", r"\null")
    path.write_text(measure, encoding="utf-8")
    text = _run(folder, stem)
    pairs = re.findall(r"SLCN-HEIGHT:(\d+):([0-9.]+)pt", text)
    if [int(i) for i, _ in pairs] != list(range(1, len(pairs) + 1)) or len(pairs) < 2:
        raise ValueError("目录实测高度不完整")
    return [float(h) for _, h in pairs]


def _emit(folder: Path, stem: str, source: str, split: int, gap: float) -> int:
    path = folder / f"{stem}.tex"
    output = (rf"\ifnum\FlowIndex={split + 2} \box\FlowPage\newpage\fi" if split else "")
    output += (r"\setbox\FlowPage=\vbox{\unvbox\FlowPage\nointerlineskip\box\FlowEntry"
               rf"\ifnum\FlowIndex>1 \vskip{gap:.6f}pt\fi}}"
               r"\ifdim\dimexpr\ht\FlowPage+\dp\FlowPage\relax>\textheight"
               r"\errmessage{SLCN page exceeds textheight}\fi")
    final = _replace_marker(source, "__SLCN_FLOW_OUTPUT__", output)
    final = _replace_marker(final, "__SLCN_FLOW_FINISH__", r"\box\FlowPage")
    path.write_text(final, encoding="utf-8")
    _run(folder, stem)
    _run(folder, stem)
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError
    try:
        with (folder / f"{stem}.pdf").open("rb") as stream:
            pages = len(PdfReader(stream).pages)
    except PdfReadError as exc:
        raise ValueError("候选 PDF 无法读取，请检查编译结果") from exc
    return pages


def _joint_plans(heights: dict[str, list[float]], maximum: int,
                 capacity: float) -> dict[str, tuple[int, float]]:
    """Favor a shared feasible boundary when neither language fits one page."""
    options = {lang: _plan_options(h, maximum, capacity) for lang, h in heights.items()}
    if any(not opts for opts in options.values()):
        raise ValueError(f"中英文目录无法在 {maximum} 页内安全排下，请缩短条目或调整设置")
    best = {lang: min(opts, key=lambda x: (x[0] != 0, x[2])) for lang, opts in options.items()}
    if all(plan[0] for plan in best.values()):
        # 同一篇在中英文的同一页，便于对照。先照顾较满、可选断点较少的
        # 一侧；另一侧仍须容纳全部内容且两页占高之差不超过版心三分之一。
        limiting = min(options, key=lambda lang: len(options[lang]))
        choices = [(z, e) for z in options["zh"] for e in options["en"]
                   if z[0] == e[0] and max(z[2], e[2]) <= capacity / 3]
        if choices:
            z, e = min(choices, key=lambda pair: (pair[0 if limiting == "zh" else 1][2],
                                                  pair[0][2] + pair[1][2]))
            best = {"zh": z, "en": e}
    return {lang: (plan[0], plan[1]) for lang, plan in best.items()}


def render(folder: Path, entries: list[TocEntry], settings: TocSettings, *,
           volume: str, issue: str, year: str, total: str, log=print) -> dict[str, int]:
    """Write a trusted built-in bilingual TOC into an existing independent empty directory.

    Partial evidence (TeX/log/PDF) remains on compilation failure for diagnosis;
    a failed render never returns usable page counts. No settings are loaded.
    """
    folder = Path(folder)
    try:
        linked = [p for p in (folder, *folder.parents) if p.is_symlink()]
        if any(p != Path("/tmp") or p.resolve() != Path("/private/tmp") for p in linked):
            raise ValueError("候选目录及父目录不能是链接")
        if not folder.is_dir() or any(folder.iterdir()):
            raise ValueError("候选输出必须是已存在的独立空目录")
        if not isinstance(entries, list) or not entries or any(not isinstance(e, TocEntry) for e in entries):
            raise ValueError("目录必须含有有效条目")
        if not isinstance(settings, TocSettings):
            raise ValueError("目录设置类型不合法")
        for label, value in (("卷号", volume), ("期号", issue), ("年份", year), ("总期", total)):
            if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,6}", value) or int(value) < 1:
                raise ValueError(f"{label}必须是有效正整数")
        if not 1 <= int(issue) <= 6:
            raise ValueError("双月刊期号必须在 1–6 内")
        names = [e.folderName for e in entries]
        if any(not isinstance(n, str) or not n.strip() for n in names) or len(set(names)) != len(names):
            raise ValueError("目录条目标识不能为空或重复")
        for e in entries:
            if not isinstance(e.page, str) or not re.fullmatch(r"[0-9]{1,6}", e.page) or int(e.page) < 1:
                raise ValueError("条目页码必须是正整数")
            if e.titleParseFailed:
                raise ValueError("条目题名解析失败，请先更正题名")
        error = settings.section_validation_error(names)
        if error:
            raise ValueError(error)
        # Validate both languages completely before creating any file.
        sources = {lang: _source(entries, settings, lang, volume, issue, year, total) for lang, _ in _STEMS}
        maximum = 1 if settings.singlePageToc else 2
        heights = {lang: _measure(folder, stem, sources[lang]) for lang, stem in _STEMS}
        plans = _joint_plans(heights, maximum, 203 * 72.27 / 25.4 - .1)
        counts = {}
        for lang, stem in _STEMS:
            split, gap = plans[lang]
            counts[lang] = _emit(folder, stem, sources[lang], split, gap)
            if counts[lang] != (2 if split else 1) or counts[lang] > maximum:
                raise ValueError(f"{stem} 实排页数与测量不符")
            log(f"{stem} 候选实排 {counts[lang]} 页；分界 {split or '无'}；篇间距 {gap * 25.4 / 72.27:g}mm")
        return counts
    except ValueError:
        raise
    except (OSError, subprocess.SubprocessError, RecursionError, TypeError, AttributeError) as exc:
        raise ValueError(f"目录候选生成失败，请检查输入、输出路径及 TeX 环境：{exc}") from exc
