r"""目录模板：**以上一期的成品 .tex 为模板**（第 94 条，从 mac 的 `TocTemplate.swift` 搬进引擎）。

为什么是「继承上一期」而不是内置写死：原版把头部（卷期号、日期、版式参数）写死在代码里，
值停在 2022 年；而同事每期都是在**上一期成品**的基础上手工调整版式。
所以最省事的做法是继承上一期的头部与尾部，只替换本期的卷期信息与中间条目 ——
这样版式调整会自动延续，不用每期重调。

三块结构（`split` 切出来）：

    head        —— 文件开头到 tabularx 的**列定义行**为止（含）
    columnBlock —— 列定义行与 `\end{tabularx}` 之间的栏目行（专栏/专辑/主持人/间距）
    tail        —— 从 `\end{tabularx}` 到文件末尾

来源优先级（由 `slcn/toc.py` 决定）：本期 `000 Table of Contents` 里已有的成品 → 上一期 → 内置模板
（内置模板由 `tools/gen_content_templates.py` 从 Swift 源生成，见 `slcn/content_templates.py`）。
"""

from __future__ import annotations

import os
import re

from . import content_templates as _tpl
from .latex import strip_comments

BEGIN_TABULARX = "\\begin{tabularx}"
END_TABULARX = "\\end{tabularx}"

#: `000 Table of Contents` 子目录名（与原版/mac 一致）
TOC_DIR = "000 Table of Contents"

_PREV_ISSUE_RE = re.compile(r"^(20\d\d)年第(\d+)期")
_TOTAL_ISSUE_RE = re.compile(r"[（(](\d+)[）)]")
#: 形如 `\\[3.2 ex]` / `\\[4mm]` 的间距行（注意是**两个**反斜杠 + 方括号）
_SPACING_RE = re.compile(r"^\s*\\\\\[\s*[\d.]+\s*(ex|mm|pt)\s*\]")
def is_comment_line(line: str) -> bool:
    """这一行是否被注释掉（行首 `%`；前导空白不算）。

    ⚠️ 必须只认行首：`\begin{tabularx}{...}%调整版式` 这种**行尾**注释是正常内容。
    """
    return line.lstrip().startswith("%")


def previous_issue_folder(issue_folder: str) -> str | None:
    """由期目录名推上一期目录，例如 `2026年第5期(90)` → `2026年第4期(89)`。

    跨年时退回上一年第 6 期（本刊是双月刊，每年 6 期）。
    """
    folder = os.path.normpath(issue_folder)
    parent = os.path.dirname(folder)
    name = os.path.basename(folder)

    m = _PREV_ISSUE_RE.match(name)
    if not m:
        return None
    year, number = int(m.group(1)), int(m.group(2))
    target_year, target_number = year, number - 1
    if target_number < 1:
        target_year, target_number = year - 1, 6

    prefix = f"{target_year}年第{target_number}期"
    try:
        entries = sorted(os.listdir(parent))
    except OSError:
        return None
    match = next((e for e in entries if e.startswith(prefix)), None)
    return os.path.join(parent, match) if match else None


def total_issue_number(issue_folder: str) -> str | None:
    """从期目录名里取「总第 N 期」的 N，例如 `2026年第5期(90)` → `90`。"""
    name = os.path.basename(os.path.normpath(issue_folder))
    m = _TOTAL_ISSUE_RE.search(name)
    if not m:
        return None
    return m.group(1) or None


def load(folder: str, file_name: str):
    """从某期目录的 `000 Table of Contents/<file_name>` 读模板，返回 Parts 或 None。"""
    path = os.path.join(folder, TOC_DIR, file_name)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as fh:
        content = fh.read()
    text = content.replace("\r\n", "\n").replace("\r", "\n")
    parts = split(text, source=os.path.basename(os.path.normpath(folder)))
    return parts if parts.head else None


def builtin(file_name: str):
    """找不到可继承的成品时的兜底：程序内置的原始模板。"""
    is_chinese = file_name.startswith("Chinese Content")
    head_raw = _tpl.chContentHead if is_chinese else _tpl.enContentHead
    tail_raw = _tpl.chContentEnd if is_chinese else _tpl.enContentEnd
    tail = tail_raw[1:] if tail_raw.startswith("\n") else tail_raw

    parts = split(head_raw + "\n\n%中间主体\n\n" + tail, source="内置模板")
    parts.tail = tail
    return parts


class Parts:
    """模板的三块 + 来源说明。字段名对应 Swift 的 `TocTemplateParts`。"""

    __slots__ = ("head", "columnBlock", "tail", "source")

    def __init__(self, head: str, columnBlock: list[str], tail: str, source: str):
        self.head = head
        self.columnBlock = columnBlock
        self.tail = tail
        self.source = source

    def __repr__(self) -> str:  # 便于测试里看
        return (f"Parts(source={self.source!r}, head={len(self.head)} 字符, "
                f"columnBlock={len(self.columnBlock)} 行, tail={len(self.tail)} 字符)")


def split(text: str, source: str) -> Parts:
    """把一份 .tex 切成 head / 栏目块 / tail。

    列定义行有两种写法（历史文件里两种都有）：
      · 英文模板写在同一行：`\\begin{tabularx}{\\textwidth}{l@{\\hspace{1em}}r}`
      · 中文模板写在下一行，且**常见一行被注释掉的旧列定义要先跳过**
    判据用 `}{` 出现的次数：`\\begin{tabularx}{\\textwidth}` 只有 1 处，
    `\\begin{tabularx}{\\textwidth}{l@...}` 有 2 处。
    """
    # 多表的第一处 end 不是文档尾。直接调用 split 的刷新入口也不能继承后表旧条目。
    # 空 head 让生成入口按现有 canonicalize_head 错误路径告警并回退内置模板。
    tokens = re.findall(r"\\(begin|end)\s*\{tabularx\}", strip_comments(text))
    if tokens.count("begin") > 1 or tokens.count("end") > 1:
        return Parts(head="", columnBlock=[], tail="", source=source)
    lines = text.split("\n")

    # ⚠️ 只认**没被注释掉**的 `\begin/\end{tabularx}`：89 期人工 contents.tex 的
    #    第 20 行留着一行注释掉的旧列定义 `%\begin{tabularx}{...}`，从前会被当成真模板起点，
    #    于是「本期/上一期模板」把注释版列定义搬进新 tex → 英文目录 xelatex 直接失败（B-226 E4）。
    begin_idx = next((i for i, ln in enumerate(lines)
                      if BEGIN_TABULARX in ln and not is_comment_line(ln)), None)
    if begin_idx is None:
        return Parts(head=text, columnBlock=[], tail="", source=source)

    spec_idx = begin_idx
    brace_joints = lines[begin_idx].count("}{")
    if brace_joints < 2:
        i = begin_idx + 1
        while i < len(lines):
            stripped = lines[i].strip()
            if not stripped or stripped.startswith("%"):
                i += 1
                continue
            spec_idx = i
            break

    end_idx = next((i for i, ln in enumerate(lines)
                    if END_TABULARX in ln and not is_comment_line(ln)), None)
    if end_idx is None:
        return Parts(head="\n".join(lines[:spec_idx + 1]), columnBlock=[], tail="", source=source)

    column_block: list[str] = []
    spacing_line: str | None = None
    for line in lines[spec_idx + 1:end_idx]:
        if is_comment_line(line):
            continue          # 注释行不是本期版式的一部分（87 的注释栏目行不复活，S5）
        # 只继承带栏目标签的行；独立书评标题不含这些标签，由本期设置重建。
        if re.search(r"(?:专栏|专辑)[：:]|(?:Column|Special Issue):", line):
            column_block.append(line)
        elif "主持人" in line:
            column_block.append(line)
        elif spacing_line is None and "vdistance" not in line and _SPACING_RE.match(line):
            spacing_line = line
    if column_block and spacing_line is not None:
        column_block.append(spacing_line)

    return Parts(head="\n".join(lines[:spec_idx + 1]),
                 columnBlock=column_block,
                 tail="\n".join(lines[end_idx:]),
                 source=source)


def book_symposium_heading(is_chinese: bool) -> str:
    r"""刷新入口的稳定形态：标记独占一行，其后是跨全表的独立标题行，无主持人。"""
    columns, title = (3, "书评专栏") if is_chinese else (2, "Book Symposium")
    return ("% SLCN-BOOK-SYMPOSIUM\n"
            f"\\multicolumn{{{columns}}}{{@{{}}l@{{}}}}{{\\large\\bfseries {title}}}"
            "\\\\[3mm]")


def patch_header(head: str, *, volume: str, issue: str, year: str,
                 total_issue: str, publish_month: str, is_chinese: bool) -> str:
    """把头部里的卷期号与出版日期换成本期的值。

    匹配的是**形状**而不是具体数字，所以上一期填的是什么都能替换。
    """
    if is_chinese:
        # 第\ 19 卷，第\ 5 期，总第\ 90 期  —— 反斜杠后面那个空格是模板的写法，要保留
        head = re.sub(r"第\\\s*\d+\s*卷，第\\\s*\d+\s*期，总第\\\s*\d+\s*期",
                      lambda _m: f"第\\ {volume} 卷，第\\ {issue} 期，总第\\ {total_issue} 期",
                      head)
        # 2026 年第\ 5 期，10月\ 18 日出版
        head = re.sub(r"\d+\s*年第\\\s*\d+\s*期，\d+\s*月\\\s*\d+\s*日出版",
                      lambda _m: f"{year} 年第\\ {issue} 期，{publish_month}月\\ 18 日出版",
                      head)
    else:
        month_name = english_month_name(int(publish_month) if publish_month.isdigit() else 0)
        head = re.sub(r"Volume\s+\d+,\s*Number\s+\d+,\s*[A-Za-z]+\s+\d{4}",
                      lambda _m: f"Volume {volume}, Number {issue}, {month_name} {year}",
                      head)
    return head


def ensure_windows_fontset(head: str) -> str:
    r"""保证 `\documentclass[...]{ctexart}` 里带 `fontset=windows`（与期刊正文同一套字体）。

    已经指定了 fontset 的模板原样保留。
    """
    m = re.search(r"\\documentclass\[[^\]]*\]\{ctexart\}", head)
    if not m:
        return head
    line = m.group(0)
    if "fontset=" in line:
        return head
    new_line = line.replace("]{ctexart}", ",fontset=windows]{ctexart}")
    return head[:m.start()] + new_line + head[m.end():]


# ── 目录链兜底宏（B-375R D-P13-01 形态②）────────────────────────────────
#
# convert 按 ZH-08 契约把题名里的 ASCII 连接号规范成 `\edash`（既定契约，不动）；
# 但真实旧 000 模板（如 90 期 `Chinese Content.tex`）全文只有 `\cndash`、没有
# `\edash` 定义，xelatex 直接 `! Undefined control sequence.`。这里在生成前注入
# `\providecommand` 兜底：模板自己定义过就不覆盖，也不需要改模板文件。

#: `(宏名, 兜底定义)`；写法与仓库 sty 里的定义一致（`SLCN-MIX.sty:38`/`SLEN.sty:34`）。
_TOC_FALLBACK_MACROS: tuple[tuple[str, str], ...] = (
    ("edash", r"\providecommand{\edash}{\mbox{\raise0.1em\hbox{-}}}"),
    ("cndash", r"\providecommand{\cndash}{\mbox{\raise0.1em\hbox{--}}}"),
)

#: 模板里若已有 `\newcommand{\edash}` / `\providecommand{\edash}` / `\def\edash`，视为已定义。
_MACRO_DEFINED_RE_TMPL = r"\\(?:newcommand|providecommand|def)\s*\{?\\{name}(?![A-Za-z])"


def ensure_toc_macros(head: str, names: set[str] | None = None) -> str:
    r"""在 `\begin{document}` 前补齐目录链需要的兜底宏（不改模板文件）。

    插入点必须在所有 `\usepackage` 之后（即紧邻 `\begin{document}` 之前），
    否则宏可能被后载入的宏包/模板定义覆盖或在使用时尚未定义。
    找不到 `\begin{document}`（模板被截断）时原样返回，交给上层的模板校验。

    `names` 为空/None 表示补齐全部兜底宏；传入集合时只补其中实际被标题用到、
    且模板没定义的宏——不用的宏不进产物，既有成品快照才不会因为空注入而变红。
    """
    wanted = set(names) if names is not None else {n for n, _d in _TOC_FALLBACK_MACROS}
    if not wanted:
        return head
    lines = head.split("\n")
    insert_at: int | None = None
    for idx, line in enumerate(lines):
        if is_comment_line(line):
            continue
        if "\\begin{document}" in line:
            insert_at = idx
            break
    if insert_at is None:
        return head

    missing: list[str] = []
    for name, definition in _TOC_FALLBACK_MACROS:
        if name not in wanted:
            continue
        pattern = re.compile(_MACRO_DEFINED_RE_TMPL.replace("{name}", re.escape(name)))
        if not pattern.search(head):
            missing.append(definition)
    if not missing:
        return head

    insert = ["% B-375R：目录链兜底宏（真实旧 000 模板可能没有定义）", *missing]
    new_lines = lines[:insert_at] + insert + [""] + lines[insert_at:]
    return "\n".join(new_lines)



def english_month_name(month: int) -> str:
    names = ["", "January", "February", "March", "April", "May", "June",
             "July", "August", "September", "October", "November", "December"]
    return names[month] if 1 <= month <= 12 else ""


# ── 列格式规范化（B-355：中文目录横向几何）──────────────────────────────
#
# 背景（证据：`evidence/b120-toc-analysis/report.md` §3–§5）：继承模板的列定义是逐期手调的
# 负胶（90/89：`{l@{\hspace{-7.5em}}r@{\hspace{-4.5em}}r}`；88：`-0.3em/-4.2em`）。
# 普通期没有 `~~~~ ` 前缀抵消负胶，作者列被左拉 7.5em 压进标题、页码列被左拉 4.5em 压进作者；
# 且 `l` 列自然宽合计（≈209pt）远小于版心 369.9pt，tabularx 没有 X 列时内容 glue 落在右侧
# → 右侧空白约 48mm。B-355 起在生成前统一改写为「X 弹性标题列 + 正胶列距」，
# 只对历史 l/r/r（中 3 列）与 l/r（英 2 列）模板安全；列数不符 / 4 列 / 已含自定义 X 列
# 一律不猜，抛 `TemplateLayoutError` 由调用方告警并回退内置模板（spec D2）。

class TemplateLayoutError(ValueError):
    r"""继承模板的 tabularx 列定义无法安全规范化（B-355 D2）。

    调用方（`toc.generate_tex`）捕获后 log 告警并回退内置模板；不在此处静默吞掉，
    否则「无法识别」会悄悄生成一份更差的版式。
    """


#: 普通期中文目录列格式：标题弹性列 + 作者右对齐 + 页码右对齐（正胶 2em / 1.5em）。
#: 与 `evidence/b120-toc-analysis/fix-sample.diff` 里已实测 1 页、0 重叠的写法一致。
CANONICAL_ZH = ("{@{}>{\\raggedright\\arraybackslash}X@{\\hspace{2em}}r"
                "@{\\hspace{1.5em}}r@{}}")

#: 栏目期中文目录列格式（B-355 D3）：作者列改成固定宽 `p{0.26\textwidth}` 并允许格内换行。
#: 依据 `column-test/author-width/README.md`：89 期「刘奋荣，雷欧·范德托 / 文」这类长作者串
#: 用自然宽 r 列会把标题列挤到 8–10 字/行；0.26\textwidth（约 96pt）实测 1 页 0 警告、
#: 标题约 14 字/行、作者格内自动换行。
CANONICAL_ZH_COLUMN = ("{@{}>{\\raggedright\\arraybackslash}X@{\\hspace{2em}}"
                       ">{\\raggedleft\\arraybackslash}p{0.26\\textwidth}"
                       "@{\\hspace{1.5em}}r@{}}")

#: 英文目录列格式：标题弹性列 + 页码右对齐（作者与标题同一格；正胶 2em）。
CANONICAL_EN = "{@{}>{\\raggedright\\arraybackslash}X@{\\hspace{2em}}r@{}}"

#: 英文栏目期列格式：列距 1em（人工成品同宽，见 2026 年第 5 期人工 contents.tex 的
#: `l@{\hspace{1em}}r`）。栏目条目标题和作者都带 `~~~~ ` 缩进（续行用 phantom 对齐）；
#: 1em 列距保留弹性列的防溢出，缩进由条目内部处理，不改列定义。
CANONICAL_EN_COLUMN = "{@{}>{\\raggedright\\arraybackslash}X@{\\hspace{1em}}r@{}}"


def canonical_column_spec(file_name: str, *, is_column: bool = False) -> str:
    """按语言/是否栏目期返回规范列格式（`toc.generate_tex` 与测试共用同一口径）。"""
    is_chinese = file_name.startswith("Chinese Content")
    if is_chinese:
        return CANONICAL_ZH_COLUMN if is_column else CANONICAL_ZH
    return CANONICAL_EN_COLUMN if is_column else CANONICAL_EN


def _skip_group(text: str, start: int) -> int:
    """返回从 `text[start] == '{'` 开始的花括号组的结束下标（闭括号之后）。"""
    if start >= len(text) or text[start] != "{":
        raise TemplateLayoutError("列定义不是 {...} 形式")
    depth = 0
    i = start
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise TemplateLayoutError("列定义花括号不配对")


def count_columns(spec: str) -> int:
    r"""数列定义里的列数（只认 tabularx 常用列写法，用于 D2 的「列数不符」判据）。

    支持：单字母列 `X l c r`、定宽/偏窄列 `p{...} m{...} b{...}`、间距 `@{...}`、
    前缀声明 `>{...}`。遇到不认识的说明符抛 `TemplateLayoutError`（不猜）。
    """
    s = spec.strip()
    if len(s) < 2 or not (s.startswith("{") and s.endswith("}")):
        raise TemplateLayoutError("列定义不是 {...} 形式")
    body = s[1:-1]
    count = 0
    i = 0
    while i < len(body):
        ch = body[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "@":
            i += 1
            if i >= len(body) or body[i] != "{":
                raise TemplateLayoutError("列定义里的 @ 后不是 {...}")
            i = _skip_group(body, i)
            continue
        if ch == ">":
            i += 1
            if i >= len(body) or body[i] != "{":
                raise TemplateLayoutError("列定义里的 > 后不是 {...}")
            i = _skip_group(body, i)
            continue
        if ch in "pmb" and i + 1 < len(body) and body[i + 1] == "{":
            i = _skip_group(body, i + 1)
            count += 1
            continue
        if ch in "Xlcr":
            count += 1
            i += 1
            continue
        raise TemplateLayoutError(f"未知的列说明符 {ch!r}")
    return count


def _looks_like_commented_begin(line: str) -> bool:
    """被注释掉的旧 `\\begin{tabularx}...` 行（89 期英文模板在生效行上一行留过一条）。"""
    s = line.lstrip()
    return s.startswith("%") and BEGIN_TABULARX in s


def _looks_like_commented_spec(line: str) -> bool:
    """被注释掉的旧列定义行（如 89 期 `%{l@{\\hspace{-12.7em}}r@{\\hspace{0.45em}}r}`）。"""
    s = line.lstrip()
    if not s.startswith("%"):
        return False
    body = s[1:].strip()
    return body.startswith("{") and "@{" in body


def _check_spec_recognizable(spec: str, target: str, expected: int) -> None:
    """D2 识别判据：已是规范形 → 放行；已含自定义 X 列 → 不猜；列数不符 → 不猜。

    例外：英文栏目期允许把**上一版规范形** CANONICAL_EN（X@2em）升级成
    CANONICAL_EN_COLUMN（X@1em）。这不是自定义 X 模板，而是本工具自己的历史产物；
    其它任何带 X 的继承列定义仍然拒绝，避免把编辑部手调列宽悄悄改掉。
    """
    if spec.strip() == target:
        return
    if target == CANONICAL_EN_COLUMN and spec.strip() == CANONICAL_EN:
        return
    if target == CANONICAL_EN and spec.strip() == CANONICAL_EN_COLUMN:
        # 反向：上一期栏目源（X@1em）在本期无栏目时降回普通期 X@2em。
        # 同样只认本工具自己的两种规范形，不猜其它自定义 X 列。
        return
    if "X" in spec:
        raise TemplateLayoutError(
            "列定义已含自定义 X 列（非历史 l/r 模板），无法安全规范化")
    count = count_columns(spec)
    if count != expected:
        raise TemplateLayoutError(
            f"列数 {count} 与预期 {expected} 不符（可能是 4 列/自定义模板）")


#: 英文栏目表行高：18 行标题的整表比版心高约 15.6pt，既有 fit 预算 14.13pt 差约 1.5pt。
#: 0.99 行高（约 0.14pt/行）把静态差额降到 fit 能覆盖的范围；fit 仍按最小必要量搜索，
#: 不触 -10.24pt/处下限，也不改字号、列宽、显式换行或内容。
EN_COLUMN_ARRAYSTRETCH = "0.99"
_EN_COLUMN_ROW_STRETCH = ("\\renewcommand{\\arraystretch}{"
                          + EN_COLUMN_ARRAYSTRETCH + "}")


def ensure_column_row_stretch(head: str, *, enabled: bool = True) -> str:
    r"""英文栏目表的 0.99 行高：`enabled` 时插入，非栏目时移除本工具插入的行。

    只由 `toc.generate_tex` 在英文目录调用；普通英文 / 中文目录不经过。若 head 已有
    生效的 `\arraystretch` 定义（人工模板），保持原样，不覆盖。关闭时只删与
    `<ROW_STRETCH>` 完全一致的行 —— 人工模板的其它行高值不动。
    """
    lines = head.split("\n")
    if not enabled:
        return "\n".join(ln for ln in lines if ln.strip() != _EN_COLUMN_ROW_STRETCH)
    if any("\\arraystretch" in ln and not is_comment_line(ln) for ln in lines):
        return head
    idx = next((i for i, ln in enumerate(lines)
                if BEGIN_TABULARX in ln and not is_comment_line(ln)), None)
    if idx is None:
        return head
    lines.insert(idx, _EN_COLUMN_ROW_STRETCH)
    return "\n".join(lines)


def canonicalize_head(head: str, file_name: str, *, is_column: bool = False) -> str:
    r"""把继承 head 里的 tabularx 列定义改写成规范形（B-355 D2/D3）。

    两种历史写法都处理（与 `split` 的判据一致）：
      · 列定义与 `\begin{tabularx}` 同行（英文模板常见）→ 替换该行最后的 `{...}`；
      · 列定义在下一行（中文模板常见）→ 替换第一行非注释的 `{...}` 行。
    同时删掉列定义前后被注释掉的旧列定义行（英文 89 期 `%\begin{tabularx}...`、
    中文 89 期 `%{l@{\hspace{-12.7em}}...}`）——不把历史手调版式复活。

    幂等：已经等于规范形的模板原样返回（下一期继承本期落位件时不会反复改写，也不会
    因为「已含 X」被误判成无法识别）。

    无法识别时抛 `TemplateLayoutError`，由调用方回退内置模板。
    """
    is_chinese = file_name.startswith("Chinese Content")
    target = canonical_column_spec(file_name, is_column=is_column)
    expected = 3 if is_chinese else 2
    lines = head.split("\n")
    begin_idx = next((i for i, ln in enumerate(lines)
                      if BEGIN_TABULARX in ln and not is_comment_line(ln)), None)
    if begin_idx is None:
        raise TemplateLayoutError("找不到未注释的 \\begin{tabularx}")

    # ---- 写法一：列定义与 \begin{tabularx} 同一行 ----
    if lines[begin_idx].count("}{") >= 2:
        line = lines[begin_idx]
        start = line.rfind("}{") + 1
        end = _skip_group(line, start)
        _check_spec_recognizable(line[start:end], target, expected)
        if line[start:end].strip() != target:
            lines[begin_idx] = line[:start] + target + line[end:]
        # 删掉紧邻的旧注释 \begin 行（只删注释行，未注释的上方内容原样保留）
        while begin_idx > 0 and _looks_like_commented_begin(lines[begin_idx - 1]):
            del lines[begin_idx - 1]
            begin_idx -= 1
        return "\n".join(lines)

    # ---- 写法二：列定义在下一行（中间可能夹着注释掉的旧列定义）----
    spec_idx: int | None = None
    i = begin_idx + 1
    while i < len(lines):
        stripped = lines[i].strip()
        if not stripped or stripped.startswith("%"):
            i += 1
            continue
        spec_idx = i
        break
    if spec_idx is None:
        raise TemplateLayoutError("\\begin{tabularx} 之后找不到列定义行")

    raw = lines[spec_idx]
    lead = raw[:len(raw) - len(raw.lstrip())]
    body = raw.lstrip()
    if not body.startswith("{"):
        raise TemplateLayoutError("列定义行不是 {...} 形式")
    end = _skip_group(body, 0)
    spec = body[:end]
    _check_spec_recognizable(spec, target, expected)
    trailing = body[end:]
    comment = trailing[trailing.index("%"):] if "%" in trailing else ""
    new_line = lead + target + (" " + comment if comment else "")

    # 删掉 begin 与列定义行之间的旧注释列定义（保留其他注释/空行）
    kept: list[str] = []
    removed = 0
    for j in range(begin_idx + 1, spec_idx):
        if _looks_like_commented_spec(lines[j]):
            removed += 1
            continue
        kept.append(lines[j])
    if removed:
        lines[begin_idx + 1:spec_idx] = kept
        spec_idx -= removed
    lines[spec_idx] = new_line
    return "\n".join(lines)


# ── 主持人行（跨列右对齐 + 防孤字；OBS-HOST-2，B-375 round2 / R3 缺陷 1）──────
#
# 主持人行在规范三列表里跨作者列+页码列、右对齐（`&\multicolumn{2}{@{}r@{}}{…}`），
# 右端与页码列右边界对齐；不再只占作者列 `p{0.26\textwidth}`（约 96.2pt）。
# 长主持人（`\large` 约 12pt 下「主持人：本刊编辑部」≈108pt）在跨列后仍可能
# 超过作者列宽，按用户拍板保持字号不变 —— 超过作者列宽 90% 时格内分两行，
# 短主持人保持单行。

#: 栏目中文作者列宽（0.26\textwidth，130mm 版心）换算成 pt。
_HOST_COLUMN_WIDTH_PT = 0.26 * (130 / 25.4) * 72.27
#: 超过列宽的 90% 就换行（留出标点/边框余量；5 字 host=108pt 触发，3 字 84pt 不触发）。
_HOST_LINE_BREAK_THRESHOLD_PT = _HOST_COLUMN_WIDTH_PT * 0.9
#: 估算用字号：栏目行 `\large` 在 10.5pt 正文下约 12pt。
_HOST_EM_PT = 12.0


def _display_width_units(s: str) -> float:
    """显示宽估算（与 `slcn/toc.display_width` 同一规则：汉字/全角 1、空格 0.25、其他 0.5）。"""
    width = 0.0
    for ch in s:
        cp = ord(ch)
        if 0x4E00 <= cp <= 0x9FFF or 0x3000 <= cp <= 0x303F or 0xFF00 <= cp <= 0xFFEF:
            width += 1.0
        elif cp == 0x20:
            width += 0.25
        else:
            width += 0.5
    return width


def _host_needs_line_break(host: str) -> bool:
    """「主持人：<host>」估算宽超过作者列 90% 时返回 True（格内分两行防孤字/裁切）。"""
    width_pt = _display_width_units("主持人：" + (host or "")) * _HOST_EM_PT
    return width_pt > _HOST_LINE_BREAK_THRESHOLD_PT


def _host_cell_content(host: str) -> str:
    r"""主持人单元格内容（不含外层 `&\multicolumn{2}{@{}r@{}}{\textit{\large …}}`）。

    OBS-HOST-2：过长时用嵌套 `tabular[t]` 在格内换两行 —— `\newline` 只在 p 列
    （段落模式）生效，正常版式的作者列是 `r` 列（LR 模式）时形同无效；嵌套 tabular
    的 `\\` 在 r / p 两种列型都是真正的换行。[t] 让「主持人：」与栏目名同基线、
    主持人在下一行，读起来是「主持人：→ 换行 → 名称」。
    """
    host = host or ""
    label = "主持人："
    if not _host_needs_line_break(host):
        return label + host
    return ("\\begin{tabular}[t]{@{}l@{}}" + label + "\\\\" + host
            + "\\end{tabular}")


#: 整格匹配：作者格里从 \textit{\large 到行尾结束 } 的全部内容。旧格可能是纯文本，
#: 也可能是上一期沿用下来的嵌套 tabular —— 后者自身带花括号，不能再用「到第一个 } 为止」的
#: 正则，否则会在 {@{}} 的 } 处截断、把行写坏。
_HOST_CELL_RE = re.compile(r"(\\textit\{\\large\s+).*(\}\s*)$")


def _to_multicolumn_host_line(line: str) -> str:
    r"""把主持人行规范成跨作者列+页码列、右对齐的 `&\multicolumn{2}{@{}r@{}}{…}`。

    人工正确版里主持人右端与页码列右边界对齐；旧写法 `&\textit{\large …}`（或更早的
    `&&\textit{\large …`）只进作者列，右侧还留 1.5em 列距与页码列。已是 multicolumn
    的（继承本工具产物）原样返回，保证重复生成幂等。
    """
    if "\\multicolumn" in line:
        return line
    stripped = line.lstrip()
    lead = line[:len(line) - len(stripped)]
    if stripped.startswith("&&"):
        body = stripped[2:].lstrip()
    elif stripped.startswith("&"):
        body = stripped[1:].lstrip()
    else:
        return line
    if not body.startswith("\\textit{\\large"):
        return line
    body = body.rstrip()
    if not body.endswith("}"):
        return line
    return lead + "&\\multicolumn{2}{@{}r@{}}{" + body + "}"


def _multicolumn_body_span(line: str) -> tuple[int, int] | None:
    r"""定位 `\multicolumn{n}{spec}{body}` 的 body，返回 `[start, end)`。

    用花括号配对而不是正则取末括号：body 里可能有嵌套 `tabular`，贪婪正则
    会把外层 `}` 一起吃进去。参数不完整或花括号不配对时返回 None，调用方
    保守地原样保留该行。
    """
    marker = "\\multicolumn"
    pos = line.find(marker)
    if pos < 0:
        return None
    i = pos + len(marker)
    try:
        for _ in range(2):
            while i < len(line) and line[i].isspace():
                i += 1
            if i >= len(line) or line[i] != "{":
                return None
            i = _skip_group(line, i)
        while i < len(line) and line[i].isspace():
            i += 1
        if i >= len(line) or line[i] != "{":
            return None
        return i + 1, _skip_group(line, i) - 1
    except TemplateLayoutError:
        return None


def _host_body_is_current(body: str, host: str) -> bool:
    r"""multicolumn body 里的主持人是否已经是本期 host（不比较排版形态）。"""
    m = _HOST_CELL_RE.match(body)
    if not m:
        return False
    inner = body[m.end(1):m.start(2)].strip()
    inner = inner.replace("\\begin{tabular}[t]{@{}l@{}}", "")
    inner = inner.replace("\\end{tabular}", "").strip()
    inner = inner.replace("\\\\", "").strip()
    return inner == "主持人：" + (host or "")


def _replace_host_with_optional_break(line: str, host: str) -> str:
    r"""把栏目行的旧主持人替换成本期主持人；过长时格内分两行（防孤字/裁切）。

    返回值同时规范成跨列右对齐形态（见 `_to_multicolumn_host_line`）。
    已是 multicolumn 的上一代产物只替换其 `\textit{\large ...}` 内部内容：
    同 host 原样返回（幂等），换 host 替换体内容，但保留 multicolumn 外层
    花括号。旧式整格正则只认一个收尾 `}`，对 `…{\textit{\large …}}` 会多吃
    外层 `}`，留下悬空 `{`，二次编译报 `File ended while scanning use of
    \TX@get@body`，所以不能直接套用在整行上。
    """
    replacement = _host_cell_content(host)
    if "\\multicolumn" in line:
        span = _multicolumn_body_span(line)
        if span is None:
            return line
        body_start, body_end = span
        body = line[body_start:body_end]
        if _host_body_is_current(body, host):
            return line
        new_body, matched = _HOST_CELL_RE.subn(
            lambda m: m.group(1) + replacement + m.group(2), body)
        if not matched:
            new_body = re.sub(r"主持人[：:][^}]*", lambda _m: replacement, body)
        if new_body == body:
            return line
        return line[:body_start] + new_body + line[body_end:]
    # 必须函数式替换：字符串 replacement 会被 re.sub 当转义模板 ——
    # "\newline" 变「真换行 + ewline」（Lead 实测 bug），嵌套 tabular 里的 "\\"
    # 也会被折叠成单个反斜杠。lambda 原样返回，不经过转义。
    # 先整格替换（兼容「本期成品」里带嵌套 tabular 的旧格），未命中再退回按主持人文本替换。
    new_line, matched = _HOST_CELL_RE.subn(
        lambda m: m.group(1) + replacement + m.group(2), line)
    if not matched:
        new_line = re.sub(r"主持人[：:][^}]*", lambda _m: replacement, line)
    return _to_multicolumn_host_line(new_line)


def make_column_block(settings, shape: list[str], is_chinese: bool) -> list[str]:
    r"""生成本期栏目块：中文沿用上一期形态（含间距/主持人），只替换名称与主持人。

    OBS-HOST-2：主持人过长（「主持人：<host>」估算宽 > 作者列宽 90%）时格内
    分两行（嵌套 `tabular[t]`，r 列 / p 列都有效），避免孤字或被裁切；版心/字号不变。

    英文表头单点在 TocSettings.english_column_title（B-375 用户拍板）：
      · 专栏 → Column: <columnNameEN>；专辑 → Special Issue: <columnNameEN>；
      · 只用英文名，绝不回退中文栏目名 —— 已启用的栏目在生成前已校验英文名非空，
        空英文名属于不完整设置（column_validation_error 会拒绝生成），这里不产出残行；
      · 间距沿用模板里的间距行（[..]），没有则 3mm。
    """
    if not settings.is_column_enabled:
        return []

    if not is_chinese:
        if not (settings.columnNameEN or "").strip():
            # 不完整设置本应在 generate_tex 入口被拒绝；真走到这里也不许拼出中文回退行
            return []
        spacing = next((ln for ln in shape if _SPACING_RE.match(ln)), None) if shape else None
        return ["\\large  \\bf{" + settings.english_column_title + "} ",
                spacing or "\\\\[3mm]"]

    # 中文：沿用上一期的形态（含间距），只替换名称与主持人
    title = settings.chinese_column_title
    if shape:
        out: list[str] = []
        for line in shape:
            new_line = line
            if "主持人" in new_line:
                # 主持人跨作者列+页码列右对齐（旧模板 `&&` 与 `&` 两种都规范到同一形态）；
                # 页码列不再被主持人挤占，X/作者列宽保持 CANONICAL_ZH_COLUMN 不变。
                new_line = _replace_host_with_optional_break(new_line, settings.columnHost)
            elif not _SPACING_RE.match(new_line):
                new_line = re.sub(r"(专栏|专辑)[：:][^}]*", title, new_line)
            out.append(new_line)
        return out

    # 上一期没有栏目块时的兜底形态（中文）；主持人跨作者列+页码列右对齐，
    # 过长同样格内分两行（OBS-HOST-2）
    host_cell = _host_cell_content(settings.columnHost)
    return [
        "{\\large \\bf{" + title + "}}",
        "&\\multicolumn{2}{@{}r@{}}{\\textit{\\large " + host_cell + "}}",
        "\\\\[3.2 ex]",
    ]
