r"""目录摘要推送：**数据采集**（期目录 tex → 纯 Python 数据模型）。

为什么要有这一层
----------------
公众号推送文案 = 期头 + 中英文目录 + 专栏/主持人 + 各篇摘要。这些信息分散在三处：

  1. `<期目录>/000 Table of Contents/Chinese Content.tex` —— 期次、专栏/主持人、中文目录条目
  2. `<期目录>/000 Table of Contents/contents.tex`        —— 英文目录（双语体例才有）
  3. 各篇成品 `.tex`                                      —— 中文标题/作者/单位/摘要

本模块**只读**（不写期目录、不写 `Engine/out/`），把三处合成一份纯 Python 数据模型，
供 `Engine/dirpush.py`（CLI）与 `slcn/pushcopy/render_docx.py`（渲染）共用。
判据一律单点在这里：渲染层不再解析 tex，CLI 不再猜字段。

硬性约束（本文件必须一直满足）
------------------------------
  · 只读：不写任何文件（settings 读取也只读）；不改期目录；
  · 不联网、不调模型；
  · 解析失败**必须报错**（`CollectError` → CLI 退出码 2），不许静默生成半成品；
  · 模板变体（`mytitleCN` 型 / 中文为主 `mytitle` 型）在 `_cn_meta()` 一处判定。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

from .. import infocheck as _ic
from .. import issuefields
from .. import paths as _paths
from .. import pdfmerge as _pm
from .. import rules as _rules

#: 期目录名：`2026年第3期(88)` / `2022年第6A期(67A)`（年度扫描用，取不到 (总期) 也算）
ISSUE_DIR_RE = re.compile(r"^(\d{4})年第\s*(\d+)\s*期(?:[\(（]|$)")

#: 每期输出子目录名（实例体例：目录名带空格，文件名不带）
def issue_dir_name(year: int, number: int) -> str:
    return f"{year} 年第 {number} 期"


def annual_dir_name(year: int) -> str:
    return f"{year} 年"


#: 每期目录 tex 与（单期留空输出根时）docx/设置的落位目录
TOC_DIR_NAME = "000 Table of Contents"

#: 每期生成成功后写出的体例设置（确定性：不含时间戳）
SETTINGS_NAME = "目录摘要设置.json"
SETTINGS_SCHEMA = 1


class CollectError(RuntimeError):
    """输入/用法错误（CLI 映射为退出码 2，stderr 给中文原因）。"""


@dataclass
class TocEntry:
    """一条目录条目（页码已按实例体例丢弃）。

    `is_column`：是否属于本期专栏/专辑（按目录 tex 的 `~~~~` 缩进标记识别；
    见 `_is_indented`；无标记时可由 `<期目录>/目录设置.json` 的 columnArticles 兜底）。
    """

    title_lines: list[str] = field(default_factory=list)
    authors: list[str] = field(default_factory=list)
    is_column: bool = False
    is_book_symposium: bool = False  # 正式目录中的独立分区，与稿件类型无关


@dataclass
class Column:
    """专栏/专辑：`label` 保留源里用词（专栏/专辑），`name` 栏名，`host` 主持人。"""

    label: str
    name: str
    host: str = ""


@dataclass
class Article:
    folder: str
    title_lines: list[str] = field(default_factory=list)
    authors: list[str] = field(default_factory=list)
    affiliations: list[str] = field(default_factory=list)
    abstract: str = ""
    warnings: list[str] = field(default_factory=list)
    #: 摘要原文是否来自 CN 字段（False = 回落英文/通用字段）
    abstract_is_cn: bool = True
    #: `_cn_meta` 的模板变体：`cn` / `mix` / `fallback`（语言判定不看这个标签）
    source: str = ""
    #: 稿件主标题 `\mytitle`（与 `title_lines` 的展示用中文译名分开；语言判定只看这里）
    main_title_lines: list[str] = field(default_factory=list)
    is_book_review: bool = False

    @property
    def has_cn_abstract(self) -> bool:
        return self.abstract_is_cn and bool(self.abstract.strip())


@dataclass
class IssueData:
    dir: str
    year: int
    number: int
    vol: int
    total: int
    month: int
    day: int
    header_lines: list[str]
    with_en_toc: bool
    #: 按稿件标题语言判定的期次语言：`zh` / `en` / `mixed` / `unknown`
    language: str = "unknown"
    column: Column | None = None
    en_column: Column | None = None
    zh_entries: list[TocEntry] = field(default_factory=list)
    en_entries: list[TocEntry] = field(default_factory=list)
    articles: list[Article] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    @property
    def abstracts_ok(self) -> int:
        # 契约 §十五：只计**中文来源**的可用摘要；英文回落（abstract_is_cn=False）
        # 不计入 abstracts_ok（否则中文推送的“摘要取到率”虚高）。
        return sum(a.has_cn_abstract for a in self.articles)

    @property
    def book_reviews(self) -> int:
        return sum(a.is_book_review for a in self.articles)

    @property
    def review_abstracts(self) -> int:
        return sum(a.is_book_review and a.has_cn_abstract for a in self.articles)

    @property
    def abstracts_required(self) -> int:
        return len(self.articles) - self.book_reviews

    @property
    def abstracts_missing(self) -> int:
        return sum(not a.is_book_review and not a.has_cn_abstract for a in self.articles)


# ── 通用 LaTeX 小工具（判据单点；渲染层不重复实现）────────────────────────


def _strip_comments(text: str) -> str:
    """去掉 LaTeX 注释（行内第一个**未转义** `%` 起）。"""
    out = []
    for line in text.splitlines():
        i = 0
        while i < len(line):
            ch = line[i]
            if ch == "\\":
                i += 2
                continue
            if ch == "%":
                line = line[:i]
                break
            i += 1
        out.append(line)
    return "\n".join(out)


def _match_brace(s: str, start: int) -> tuple[str, int]:
    """`s[start]` 必须是 `{`；返回 (内容, 右花括号下标)。转义花括号不算结构。"""
    depth = 0
    i = start
    while i < len(s):
        ch = s[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return s[start + 1:i], i
        i += 1
    return s[start + 1:], len(s) - 1


_UNESCAPE = {"\\{": "\x00", "\\}": "\x01", "\\%": "\x02", "\\&": "\x03",
             "\\#": "\x04", "\\_": "\x05"}
_ESCAPE_BACK = {"\x00": "{", "\x01": "}", "\x02": "%", "\x03": "&",
                "\x04": "#", "\x05": "_"}


def _protect(s: str) -> str:
    for k, v in _UNESCAPE.items():
        s = s.replace(k, v)
    return s


def _restore(s: str) -> str:
    for k, v in _ESCAPE_BACK.items():
        s = s.replace(k, v)
    return s


#: 只影响版式、清洗时**去掉命令本身**（内容保留）
_FORMAT_CMDS = (
    "emph", "textbf", "textit", "textsl", "textsc", "textup", "textmd", "textnormal",
    "textrm", "textsf", "texttt", "text", "mathrm", "mathbf", "mathit", "mathsf",
    "mathtt", "kaishu", "songti", "heiti", "fangsong", "bfseries", "mdseries",
    "itshape", "upshape", "slshape", "scshape", "rmfamily", "sffamily", "ttfamily",
    "large", "Large", "LARGE", "huge", "Huge", "small", "footnotesize", "scriptsize",
    "tiny", "normalsize", "zihao", "bf", "it", "rm", "sf", "tt", "vspace", "hspace",
    "quad", "qquad", "par",
)

_FORMAT_RE = re.compile(r"\\(" + "|".join(_FORMAT_CMDS) + r")(?![A-Za-z])")

#: 带参数但**整段丢弃**的命令（`\hspace{1em}` 只影响间距，留下参数会污染文本）
_ARG_DROP_RE = re.compile(r"\\(?:hspace|vspace|phantom|hphantom|vphantom|protect)\*?\s*\{[^{}]*\}")

#: 成品里已展开成符号的本地命令（不在 UNICODE_MATH 里）。
#: `\edash` 在 SLEN.sty:34 / SLCN.sty:37 定义为 `\raise0.1em\hbox{-}` —— 短横，不是 en dash。
_LOCAL_ALIASES = {"cndash": "-", "naraba": "→", "to": "→", "edash": "-"}


def _replace_local_aliases(s: str) -> str:
    # 只认完整命令名：避免 `\top` / `\edashword` 被截成“别名 + 残字”
    for cmd, sym in _LOCAL_ALIASES.items():
        s = re.sub(r"\\" + re.escape(cmd) + r"(?![A-Za-z])",
                   lambda _m, _sym=sym: _sym, s)
    return s


def _smart_quotes(s: str) -> str:
    """LaTeX 引号/Word 智能引号 → 实例体例（`` → “、'' → ”、词内 ' → ’）。"""
    s = s.replace("``", "“").replace("''", "”").replace("`", "‘")
    s = re.sub(r"(?<=[A-Za-z])'(?=[A-Za-z])", "’", s)
    return s


_MATH_REV: dict[str, str] = {}
for _u, _cmd in _rules.UNICODE_MATH.items():
    _MATH_REV.setdefault(_cmd.lstrip("\\"), _u)

#: `\cmd` → 单个 Unicode 符号（仅 UNICODE_MATH 收录的；math 环境内用）
_MATH_REV.update({"rightarrow": "→", "leftarrow": "←", "Rightarrow": "⇒",
                  "Leftarrow": "⇐", "Leftrightarrow": "⇔", "longrightarrow": "⟶"})
_MATH_CMD_RE = re.compile(r"\\([A-Za-z]+)")


def _math_to_text(m: str) -> str:
    """数学模式内部文本化：命令 → Unicode（`slcn/rules.UNICODE_MATH` 反向表）。"""

    def rep(mo: re.Match) -> str:
        name = mo.group(1)
        return _MATH_REV.get(name, mo.group(0))

    m = _MATH_CMD_RE.sub(rep, m)
    m = re.sub(r"\\(?:mathbf|mathsf|mathrm|mathit|mathtt|text|textrm|operatorname)\s*", "", m)
    m = m.replace("\\,", " ").replace("\\;", " ").replace("\\!", "")
    for ch in "{}^_":
        m = m.replace(ch, "")
    return m


def _clean_inline(s: str, warnings: list[str] | None = None) -> str:
    r"""单行 LaTeX → 纯文本（标题/作者/单位/目录条目共用）。

    `\emph{X}` 等版式命令去命令留内容；`$...$` 文本化；`~`→空格；
    无法识别的 `\command` **保留原文**并记一条 warning（同名去重）。
    """
    s = _protect(s)
    for ch in ("\u00ad", "\u200b", "\u200c", "\u200d", "\ufeff"):
        s = s.replace(ch, "")
    # 目录/摘要里常见的本地命令别名（实例成品里已展开成符号）
    s = _replace_local_aliases(s)
    s = _ARG_DROP_RE.sub("", s)
    # `$...$` 数学段文本化
    out: list[str] = []
    i = 0
    while i < len(s):
        if s[i] == "$":
            j = i + 1
            while j < len(s) and s[j] != "$":
                j += 1
            out.append(_math_to_text(s[i + 1:j]))
            i = j + 1
        else:
            out.append(s[i])
            i += 1
    s = "".join(out)
    s = s.replace("---", "—").replace("--", "–").replace("~/~", " ").replace("~", " ")
    s = _FORMAT_RE.sub("", s)
    s = s.replace("{", "").replace("}", "")
    s = _smart_quotes(s)
    s = re.sub(r"\s+", " ", s).strip()
    if warnings is not None:
        for mo in re.finditer(r"\\[A-Za-z]+", s):
            cmd = mo.group(0)
            if cmd in ("\\Letter", "\\\\"):
                continue
            if cmd not in warnings:
                warnings.append(cmd)
    return _restore(s)


def _strip_page_marks(s: str) -> str:
    r"""去掉目录 tex 里作者名后的 `$^\text{\Letter}$` 等标记。"""
    s = re.sub(r"\$\s*\^?\s*\\text\{\\Letter\}\s*\$", "", s)
    s = re.sub(r"\$\s*\^?\s*\\Letter\s*\$", "", s)
    s = s.replace("\\Letter", "")
    return s


def _clean_author(s: str) -> str:
    s = _strip_page_marks(s)
    s = _clean_inline(s)
    s = s.replace("~/~", " ")
    s = re.sub(r"\s+文\s*$", "", s)      # 目录作者后的「文」= 撰稿人标记（实例不收）
    s = re.sub(r"\s+译\s*$", "（译）", s)  # 「译」→ 实例体例「（译）」
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _clean_title(s: str) -> str:
    s = _clean_inline(s)
    # 残留的 LaTeX 换行（`\\`）只影响版式，绝不能当正文写进 docx
    s = s.replace("\\\\", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _split_title_breaks(raw: str) -> list[str]:
    r"""标题换行分段：**只有** `\\`/换行后紧跟 `——` 才是副标题分段。

    冒号后的 `\\`（作者排版换行）若也分段，会把「标题：副题」拆成两段；
    其余 `\\` 由 `_clean_title` 变空格，字不丢。
    """
    return re.split(r"(?:\\\\|\n)\s*(?=——)", raw)


# ── 文件 / 期目录定位 ───────────────────────────────────────────────────


def toc_files(issue_dir: str) -> tuple[str, str]:
    base = os.path.join(issue_dir, TOC_DIR_NAME)
    return os.path.join(base, "Chinese Content.tex"), os.path.join(base, "contents.tex")


def issue_name_parts(issue_dir: str) -> tuple[int, int] | None:
    m = ISSUE_DIR_RE.match(os.path.basename(os.path.normpath(issue_dir)))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def parse_issue_header(text: str) -> dict:
    """从 `Chinese Content.tex` 的 flushright 头解析期次信息（失败抛 CollectError）。"""
    m = re.search(r"\\begin\{flushright\}(.*?)\\end\{flushright\}", text, re.S)
    if not m:
        raise CollectError("Chinese Content.tex 缺少 flushright 期头，无法解析期次信息")
    raw = _strip_comments(m.group(1))
    raw = raw.replace("\\\\", " ").replace("\\ ", " ")
    raw = _FORMAT_RE.sub("", raw)
    raw = raw.replace("{", " ").replace("}", " ").replace("~", " ")
    raw = re.sub(r"\s+", " ", raw)
    vol = re.search(r"第\s*(\d+)\s*卷", raw)
    total = re.search(r"总第\s*(\d+)\s*期", raw)
    issue = re.search(r"第\s*(\d+)\s*期", raw)
    year = re.search(r"(\d{4})\s*年", raw)
    date = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日", raw)
    if not (vol and total and issue and year and date):
        raise CollectError(
            "Chinese Content.tex 期头解析失败（需要 卷/期/总期/年月日）：%s" % raw[:80])
    return {
        "vol": int(vol.group(1)),
        "total": int(total.group(1)),
        "number": int(issue.group(1)),
        "year": int(year.group(1)),
        "month": int(date.group(1)),
        "day": int(date.group(2)),
    }


def _header_lines(info: dict) -> list[str]:
    return [
        f"逻辑学研究 {info['year']} 年第 {info['number']} 期",
        (f"第 {info['vol']} 卷（总第 {info['total']} 期）"
         f"{info['year']} 年 {info['month']} 月 {info['day']} 日出版"),
        "双月刊 2008 年创刊",
    ]


# ── 目录 tex 解析 ───────────────────────────────────────────────────────


# 只认独立的跨列标题行，不能把同名文章、注释、主持人或普通栏目识别为分区。
_BOOK_ROW = re.compile(
    r'(?m)^[ \t]*\\multicolumn\{[23]\}\{@\{\}l@\{\}\}'
    r'\{\\large\s*\\bfseries\s+(?:书评专栏|Book Symposium)\}\\\\(?:\[[^\]\n]*\])?[ \t]*$')


def _tabularx_body(text: str) -> str:
    text = _strip_comments(text)
    m = re.search(r"\\begin\{tabularx\}", text)
    if not m:
        return ""
    start = text.find("\n", m.end())
    end = text.find("\\end{tabularx}", m.end())
    if start < 0 or end < 0:
        return ""
    body = text[start + 1:end]
    # 旧版非单页目录把书评放在紧邻的第二张表中，不泛读后面其他表格。
    tail = text[end + len(r"\end{tabularx}"):]
    second = re.match(r'\s*(?:\\par\s*\\noindent\s*)?\\begin\{tabularx\}[^\n]*\n\s*', tail)
    if second and _BOOK_ROW.match(tail[second.end():]):
        rest, sep, _ = tail[second.end():].partition(r"\end{tabularx}")
        if not sep:
            raise CollectError("书评专栏目录表未结束")
        body += "\n" + rest
    return body


_SEP_RE = re.compile(r"\\vdistance|^\s*\\\\\s*\[[^\]\n]*\]\s*$", re.M)


def _blocks(body: str) -> list[str]:
    body = _SEP_RE.sub("\n@@SEP@@\n", body)
    return [b for b in (b.strip() for b in body.split("@@SEP@@")) if b]


def _group_cmd(s: str, cmd: str) -> list[str]:
    r"""找出 `\cmd{...}` 的所有一级组内容（花括号配平）。"""
    res: list[str] = []
    i = 0
    pat = re.compile(re.escape(cmd) + r"\s*\{")
    while True:
        m = pat.search(s, i)
        if not m:
            return res
        content, end = _match_brace(s, m.end() - 1)
        res.append(content)
        i = end + 1


def _split_top_groups(s: str) -> list[str]:
    """把 `{a}, {b}` 这种作者组拆成 ["a", "b"]；没有顶层组就整段当一个。

    注意：`\\large ~~~~匡\\hspace{1em}钊` 里的 `{1em}` 不是作者组 —— 只有
    「第一个组之前除版式命令/空白/逗号外没有正文」时才按组拆（2025 年第 1 期实测）。
    """
    groups: list[str] = []
    first_at = -1
    i = 0
    has_group = False
    while i < len(s):
        if s[i] == "{":
            if first_at < 0:
                first_at = i
            content, end = _match_brace(s, i)
            groups.append(content)
            has_group = True
            i = end + 1
        else:
            i += 1
    if not has_group:
        return [s]
    prefix = s[:first_at] if first_at >= 0 else ""
    prefix = _FORMAT_RE.sub("", prefix).replace("~", " ").strip(" ,，" + "\t")
    if prefix:
        return [s]
    # 顶层组之外还夹着正文（如 `{\bf A}, B`）时，把正文也算进最后一段
    rest = re.sub(r"\{[^{}]*\}", "", s).strip(" ,，")
    if rest and rest not in groups:
        groups.append(rest)
    return groups


def _column_articles_from_settings(issue_dir: str) -> set[str]:
    r"""读 `<期目录>/目录设置.json` 的 `columnArticles`（老期次兜底；只读）。"""
    path = os.path.join(issue_dir, "目录设置.json")
    if not os.path.isfile(path):
        return set()
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return set()
    if not isinstance(data, dict):
        return set()
    out: set[str] = set()
    for item in data.get("columnArticles") or []:
        if not isinstance(item, str):
            continue
        name = item.strip()
        if not name:
            continue
        out.add(name)
        m = re.match(r"^\d+\s+(.+)$", name)      # "01 Meimei_Han" → "Meimei_Han"
        if m:
            out.add(m.group(1).strip())
    return out


def _is_indented(raw: str) -> bool:
    r"""目录 tex 的「栏目文章缩进」标记：标题/作者组以 `~~~~`（LaTeX 4 空格）开头。

    2026 年第 5 期实例：专栏前 4 篇标题行 `{\large ~~~~ 标题}`、作者行
    `\textit{\large ~~~~ 作者}`；非专栏文章无 `~` 前缀。生成 `Chinese Content.tex`
    的 `slcn/toc.py`：`chinese_entry(..., in_column=True)` 会加 `~~~~ ` 前缀 ——
    所以这是「哪些文章属于栏目」的既有机器可读来源，不需要用户勾选。
    """
    text = re.sub(r"^\s*\\(?:large|Large|LARGE)\s*", "", raw).lstrip()
    return text.startswith("~")


def _flow_entries(text: str, want_en: bool) -> tuple[Column | None, list[TocEntry]] | None:
    r"""读取正式 TeX 的 TOCFLOW v1 数据行；不执行宏、不寻找候选或外部文件。"""
    lang = "en" if want_en else "zh"
    if not re.search(r"(?m)^% SLCN-TOCFLOW v1 " + lang + r"$", text):
        return None
    text = _strip_comments(text)
    document = re.search(r"\\begin\{document\}(.*?)\\end\{document\}", text, re.S)
    if not document:
        raise CollectError("TOCFLOW 缺少 document 目录主体")
    column: Column | None = None
    entries: list[TocEntry] = []
    book = False
    for line in document.group(1).splitlines():
        command = re.match(r"\s*\\(TOCSection|TOCEntry)(?![A-Za-z])", line)
        if not command:
            continue
        args: list[str] = []
        i = command.end()
        for _ in range(1 if command.group(1) == "TOCSection" else 5):
            while i < len(line) and line[i].isspace():
                i += 1
            if i == len(line) or line[i] != "{":
                raise CollectError("TOCFLOW 目录参数缺失")
            value, end = _match_brace(line, i)
            if line[i:end + 1] != "{" + value + "}":
                raise CollectError("TOCFLOW 目录参数花括号不配对")
            args.append(value)
            i = end + 1
        if line[i:].strip():
            raise CollectError("TOCFLOW 目录数据行含多余内容")
        if command.group(1) == "TOCSection":
            label, _, host = args[0].partition(r"\hfill")
            label = _clean_title(label)
            if book:
                raise CollectError("书评专栏应为目录最后一个分区，请核对分区标题")
            book = label in {"书评专栏", "Book Symposium"}
            match = re.fullmatch(r"(Column|Special Issue|专栏|专辑)\s*[：:]\s*(.+)", label)
            if match and column is None:
                host = host.partition("主持人：")[2]
                column = Column(match.group(1), match.group(2), _clean_title(host))
            continue
        key, page, indent, title, author = args
        try:
            folder = bytes.fromhex(key).decode("utf-8")
        except (ValueError, UnicodeError) as exc:
            raise CollectError("TOCFLOW 目录标识不合法") from exc
        if (not folder or not re.fullmatch(r"[0-9]+", page)
                or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", indent)):
            raise CollectError("TOCFLOW 目录标识、页码或缩进不合法")
        titles = [_clean_title(part) for part in _split_title_breaks(title)]
        authors = [_clean_author(author)]
        if not all(titles) or not authors[0]:
            raise CollectError("TOCFLOW 目录标题或作者为空")
        entries.append(TocEntry(titles, authors, bool(float(indent)) and not book, book))
    if book and not any(e.is_book_symposium for e in entries):
        raise CollectError("书评专栏没有目录条目")
    if not entries:
        raise CollectError("TOCFLOW 目录条目为空")
    return column, entries


def _parse_column_and_entries(body: str, want_en: bool) -> tuple[Column | None, list[TocEntry]]:
    """解析 tabularx 主体 → (专栏/主持人, 条目列表)。

    zh 与 en 两套 tex 的书写体例不同（中文条目标题在 `{\\large …}` 里、英文条目
    `\\large` 裸行），分别走 `_parse_zh_block` / `_parse_en_block`，但**都很薄**：
    共同的花括号/命令清洗都在上面。
    """
    sections = _BOOK_ROW.split(body)
    if len(sections) > 2:
        raise CollectError("书评专栏标题重复，请核对目录")
    column: Column | None = None
    entries: list[TocEntry] = []
    parse = _parse_en_block if want_en else _parse_zh_block
    for book, section in enumerate(sections):
        for block in _blocks(section):
            col, ents = parse(block)
            if book:
                for entry in ents:
                    entry.is_book_symposium = True
                    entry.is_column = False
            elif column is None:
                column = col
            entries.extend(ents)
    if len(sections) == 2 and not any(e.is_book_symposium for e in entries):
        raise CollectError("书评专栏没有目录条目")
    return column, entries


def _parse_zh_block(block: str) -> tuple[Column | None, list[TocEntry]]:
    column: Column | None = None
    # 专栏/专辑 行（可能在 `{\large \bf{专栏：X}}` 里，也可能裸写）
    m = re.search(r"(专栏|专辑)\s*[：:]\s*([^}＆&\n]*)", block)
    host = re.search(r"主持人\s*[：:]\s*([^}＆&\n]*)", block)
    if m:
        column = Column(label=m.group(1), name=_clean_inline(m.group(2)).strip(),
                        host=_clean_inline(host.group(1)).strip() if host else "")
    # 标题：`{\large …}` 组（跳过专栏/主持人与 \bf 组）
    # 作者行形如 `&\textit{\large …}`；标题行是 `{\large …}`（标题内可能嵌 `\textit{}`）
    author_spans: list[tuple[int, int]] = []
    for m in re.finditer(r"\\textit\s*\{", block):
        _content, end = _match_brace(block, m.end() - 1)
        author_spans.append((m.start(), end + 1))
    title_lines: list[str] = []
    title_indented = False
    for raw in _braced_after_commands(block, ("\\large", "\\Large"),
                                      skip_spans=author_spans):
        if _is_indented(raw):
            title_indented = True
        # 先按「换行后紧跟 ——」分段，再清洗；冒号后的 `\\` 不分段（只变空格）。
        for part in _split_title_breaks(raw):
            text = _clean_title(part)
            if not text or text.startswith("主持人") or re.match(r"^(专栏|专辑)\s*[：:]", text):
                continue
            title_lines.append(text)
    # 作者：`\textit{…}`（zh 模板里有时在 `&\textit{\large …}`）
    authors: list[str] = []
    author_indented = False
    for content in _group_cmd(block, "\\textit"):
        if _is_indented(content):
            author_indented = True
        for frag in _split_top_groups(content):
            name = _clean_author(frag)
            if name:
                authors.append(name)
    if not title_lines and not authors:
        return column, []
    entry = TocEntry(title_lines=title_lines, authors=authors,
                     is_column=(title_indented or author_indented))
    return (column if column is not None else None), ([entry] if entry.title_lines else [])


def _braced_after_commands(block: str, commands: tuple[str, ...],
                           skip_spans: list[tuple[int, int]] | None = None) -> list[str]:
    r"""取 `{\large …}` 这类**外层组**里的内容。

    zh 模板的每个标题行是 `{\large ~~~~ 标题}` 或 `{\large \bf{专栏：X}}`。
    直接对 `{\large` 做花括号配平即可，不用管 `\large` 出现在别处。
    """
    res: list[str] = []
    for cmd in commands:
        i = 0
        pat = re.compile(r"\{" + re.escape(cmd) + r"(?![A-Za-z])")
        while True:
            m = pat.search(block, i)
            if not m:
                break
            content, end = _match_brace(block, m.start())
            if not any(a <= m.start() < b for a, b in (skip_spans or [])):
                res.append(content)
            i = end + 1
    return res


def _outer_large_content(raw: str) -> str | None:
    r"""`{\large ~~~~ 标题}\\` 的外层组内容；不是该形态返回 None。

    2026-11-14 起的栏目英文条目用外层花括号包住 `\large`（续行是
    `{\large \phantom{~~~~ }…}`），只认 `\large` 裸行会把花括号和行尾 `\\`
    一起当正文。
    """
    if not raw.startswith("{"):
        return None
    if re.match(r"\{\s*\\(?:large|Large|LARGE)(?![A-Za-z])", raw) is None:
        return None
    content, end = _match_brace(raw, 0)
    if raw[end + 1:].strip("\\ \t"):
        return None
    return content


def _parse_en_block(block: str) -> tuple[Column | None, list[TocEntry]]:
    column: Column | None = None
    m = re.search(r"(?:Column|Special Issue)\s*[：:]\s*(.+)", block)
    if m:
        name = _clean_inline(m.group(1))
        name = re.sub(r"\s+", " ", name).strip().rstrip("\\").strip()
        if name:
            column = Column(label="Column", name=name, host="")
    title_frags: list[str] = []
    authors: list[str] = []
    indented = False
    for line in block.splitlines():
        raw = line.strip()
        if not raw:
            continue
        # 列名行 / 版式声明行
        if re.search(r"(?:Column|Special Issue|专栏|专辑)\s*[：:]", raw):
            continue
        if re.search(r"\\bf\s*\{", raw) and "\\textit" not in raw:
            continue
        if raw.startswith("&") or raw.startswith("\\["):
            continue
        if "\\textit" in raw:
            for content in _group_cmd(raw, "\\textit"):
                if _is_indented(content):
                    indented = True
                for frag in _split_top_groups(content):
                    name = _clean_author(frag)
                    if name:
                        authors.append(name)
            continue
        content = _outer_large_content(raw)
        if content is not None:
            if _is_indented(content):
                indented = True
            text = _clean_title(content)
            if text:
                title_frags.append(text)
            continue
        if raw.startswith("\\large") or raw.startswith("\\Large"):
            # 同一行可能塞了多个 `\large …` 段（2026 年第 4 期 contents.tex 实测）
            for seg in re.split(r"\\\\", raw):
                if _is_indented(seg):
                    indented = True
                text = _clean_title(seg)
                if text:
                    title_frags.append(text)
            continue
        # 续行（不以 \large 开头的标题续行）
        text = _clean_title(raw)
        if text:
            title_frags.append(text)
    # 英文标题合并为连续整串（物理换行/续行不再各带一个 `\\`）
    titles = [" ".join(title_frags)] if title_frags else []
    entry = TocEntry(title_lines=titles, authors=authors, is_column=indented) if titles else None
    return column, ([entry] if entry else [])


# ── 各篇成品 tex：CN 标题/作者/单位/摘要 ────────────────────────────────


def _macro_value(text: str, name: str) -> tuple[bool, str]:
    """取 `\\newcommand{\\name}` / `\\renewcommand{\\name}` 的最后一个定义值。

    返回 (是否存在, 值)。值可能跨行、可含嵌套花括号；定义行后的 `% 注释` 跳过。
    """
    pat = re.compile(
        r"\\(?:newcommand|renewcommand|providecommand)\s*\{\s*\\" + re.escape(name) + r"\s*\}")
    last = None
    for m in pat.finditer(text):
        last = m
    if last is None:
        return False, ""
    n = len(text)
    i = last.end()
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
            continue
        if ch == "%":                      # 跳到行尾（定义行后的中文注释）
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        break
    if i < n and text[i] == "[":           # 可选参数 [n]
        j = text.find("]", i)
        i = n if j < 0 else j + 1
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i < n and text[i] == "%":
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
            while i < n and text[i] in " \t\r\n":
                i += 1
    if i >= n or text[i] != "{":
        return True, ""
    content, _end = _match_brace(text, i)
    return True, content


def _is_null(value: str) -> bool:
    return value.strip().lower() in ("", "null")


#: 模板未填时的占位文本（2026 年第 3 期 `07 Bo_Liu` 实测；按「缺失」处理）
_PLACEHOLDERS = frozenset((
    "标题", "摘要", "第一作者", "作者姓名", "单位", "单位一", "单位二", "单位三",
    "单位四", "单位五", "第一作者单位", "作者一", "作者二", "作者一，作者二",
    "Title", "Author", "First Author", "Second Author", "Third Author",
    "Fourth Author", "Fifth Author", "Abstract",
))


def _split_multi(value: str) -> list[str]:
    r"""单位/多行值按 `\\` 拆开（`\\\small` 分隔多个单位）。"""
    parts = re.split(r"\\\\", value)
    out = []
    for p in parts:
        p = _clean_inline(p)
        if p:
            out.append(p)
    return out


def _has_cjk(value: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", value))


_AUTHORS = ("first", "second", "third", "fourth", "fifth")


def _cn_meta(text: str, folder: str, warnings: list[str], missing: list[str],
             *, identity_only: bool = False) -> dict:
    """按模板变体取中文元数据（三类模板，判据只在这里）。

    1. `cn`      —— 中文模板：`\\mytitleCN` / `\\myabstractCN` / `\\my*authorCN`（2026 年第 3 期、2025 年第 3/6 期）
    2. `mix`     —— 中文为主模板：`\\mytitle` / `\\myabstract` 即中文，`\\mytitleEN` 才是英文（2026 年第 4/5 期、2025 年第 1/2/4/5 期）
    3. `fallback`—— 非中文模板且无 CN 字段：回落英文 + warning（契约 §2.5）
    """
    clean_text = _strip_comments(text)
    placeholder_hits: list[str] = []

    def val(name: str) -> tuple[bool, str]:
        ok, v = _macro_value(clean_text, name)
        if not ok or _is_null(v):
            return ok, ""
        if v.strip() in _PLACEHOLDERS:
            placeholder_hits.append(v.strip())
            return True, ""
        return True, v

    cn_defined = _macro_value(clean_text, "mytitleCN")[0]
    en_defined = any(_macro_value(clean_text, k)[0] for k in ("mytitleEN", "myabstractEN"))
    base_title = val("mytitle")[1]
    if cn_defined:
        source = "cn"
    elif en_defined or _has_cjk(base_title):
        source = "mix"
    else:
        source = "fallback"

    cn_title_key = "mytitleCN" if source == "cn" else "mytitle"
    review = not identity_only and issuefields.is_book_review(text)

    title_lines: list[str] = []
    title_key = cn_title_key
    ok, tval = val(title_key)
    if not ok or not tval:
        # CN 字段缺失时回落英文（逐字段 warning）；目录条目不依赖这里
        ok2, tval2 = val("mytitle")
        if ok2 and tval2:
            if source == "cn":
                warnings.append(f"{folder}: 缺少中文字段 {title_key}，已回落英文 mytitle")
            title_key, tval = "mytitle", tval2
        else:
            missing.append(f"{folder}: {title_key}")
            tval = ""
    for part in _split_title_breaks(tval):
        part = _clean_title(part)
        if part:
            title_lines.append(part)
    if not title_lines:
        missing.append(f"{folder}: {title_key}（空）")

    authors: list[str] = []
    affiliations: list[str] = []
    for word in _AUTHORS:
        a_key = f"my{word}authorCN" if source == "cn" else f"my{word}author"
        ok, av = val(a_key)
        if not ok:
            # 该序位在模板里可能根本没定义（只定义到第 n 作者）→ null 处理
            continue
        if not av:
            if source == "cn":
                f_ok, f_av = val(f"my{word}author")
                if f_ok and f_av:
                    warnings.append(f"{folder}: 缺少中文字段 {a_key}，已回落英文")
                    av = f_av
                else:
                    continue
            else:
                continue
        cleaned = _clean_author(av)
        if cleaned:
            authors.append(cleaned)
        if identity_only:
            continue
        f_key = f"my{word}affiliationCN" if source == "cn" else f"my{word}affiliation"
        f_ok, fv = val(f_key)
        if not f_ok or not fv:
            if source == "cn":
                f_ok2, fv2 = val(f"my{word}affiliation")
                if f_ok2 and fv2:
                    warnings.append(f"{folder}: 缺少中文字段 {f_key}，已回落英文")
                    f_ok, fv = True, fv2
        if f_ok and fv:
            units = _split_multi(fv)
            affiliations.append("，".join(units))
        else:
            affiliations.append("")

    abstract, abstract_is_cn = "", False
    if not identity_only:
        abstract, abstract_is_cn = _cn_abstract(clean_text, source, folder, review,
                                                 warnings, missing, placeholder_hits)

    if placeholder_hits:
        uniq = sorted(set(placeholder_hits))
        warnings.append(
            f"{folder}: 成品 tex 里仍是模板占位符（{'、'.join(uniq)}），按缺失处理")
    if source == "fallback":
        warnings.append(f"{folder}: 模板无中文字段，中文信息回落英文/通用字段")

    # 主标题 `\mytitle` 与展示用 `title_lines`（source=cn 时是 `\mytitleCN`）分开保存：
    # 真实英文模板常有中文译名 mytitleCN + 英文主标题 mytitle，语言判定必须看后者。
    main_title_lines: list[str] = []
    for part in _split_title_breaks(base_title) if not identity_only else ():
        cleaned = _clean_title(part)
        if cleaned:
            main_title_lines.append(cleaned)

    return {
        "title_lines": title_lines,
        "main_title_lines": main_title_lines,
        "authors": authors,
        "affiliations": affiliations,
        "abstract": abstract,
        "abstract_is_cn": abstract_is_cn,
        "is_book_review": review,
        "source": source,
    }



def _abstract_placeholder(value: str) -> bool:
    # 允许“（无摘要）。”等写法，只匹配整项，不能误删“无穷逻辑…”等正文。
    value = value.rstrip("。.").strip()
    if not value or re.fullmatch(r"【未识别[^】]*】", value):
        return True
    if (value[:1], value[-1:]) in (("（", "）"), ("(", ")"), ("[", "]"), ("【", "】")):
        value = value[1:-1].strip().rstrip("。.").strip()
    return value in _PLACEHOLDERS or bool(re.fullmatch(
        r"无|無|空|略|暂?无摘要|無摘要|待补|待填|null|none|n/a|tbd|no abstract|[-—…]+|"
        r"本文讨论了一个非常重要的问题|Insert your abstract here|Abstract",
        value, re.I))


def _cn_abstract(clean_text: str, source: str, folder: str, review: bool,
                 warnings: list[str], missing: list[str], placeholder_hits: list[str]) -> tuple[str, bool]:
    # 书评只收录实际提供的中文摘要，不因中文字段缺失而插入英文模板。
    has_cn, raw = _macro_value(clean_text, "myabstractCN")
    key = "myabstractCN" if source == "cn" or (source == "fallback" and has_cn) else "myabstract"
    is_cn = key == "myabstractCN" or source == "mix"
    if key == "myabstract":
        _, raw = _macro_value(clean_text, key)
    if review and not is_cn:
        return "", False
    if not review and key == "myabstractCN" and _is_null(raw):
        # 保留普通稿原有英文回落，但不能将其统计为已取得中文摘要。
        _, raw = _macro_value(clean_text, "myabstract")
        is_cn = False
    text = "" if _is_null(raw) else _clean_abstract(
        raw, folder, warnings, missing, _local_macros(clean_text))
    placeholder = _abstract_placeholder(text)
    if not text or placeholder or not is_cn:
        if not review:
            missing.append(f"{folder}: {key}" + ("（占位符）" if placeholder else ""))
            if placeholder:
                placeholder_hits.append(text)
            elif text and key == "myabstractCN":
                warnings.append(f"{folder}: 缺少中文字段 {key}，已回落英文 myabstract")
        if placeholder:
            return "", False
    return text, is_cn


def article_title_authors(text: str, folder: str) -> tuple[str, list[str]]:
    """Read the article's display title and author slots using the push metadata rules."""
    meta = _cn_meta(text, folder, [], [], identity_only=True)
    return " ".join(meta["title_lines"]), meta["authors"]


_CITE_RE = re.compile(
    r"[（(]\s*\\(?:parencite|cite|citep|citet|textcite|autocite)\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}\s*[）)]")
_CITE2_RE = re.compile(r"\\(?:parencite|cite|citep|citet|textcite|autocite)\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}")
_UNKNOWN_CMD_RE = re.compile(r"\\([A-Za-z]+)")


def _local_macros(text: str) -> dict[str, str]:
    """收集文章自己 `\\newcommand{\\x}{...}` 的**无参**简单宏（摘要清洗用）。

    例：2026 年第 3 期 `05 Chen_Su` 的 `\\naraba` = `\\rightarrow`。
    """
    out: dict[str, str] = {}
    pat = re.compile(r"\\(?:newcommand|renewcommand|providecommand)\s*\{\s*\\([A-Za-z]+)\s*\}")
    for m in pat.finditer(text):
        i = m.end()
        n = len(text)
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i < n and text[i] == "%":
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
            while i < n and text[i] in " \t\r\n":
                i += 1
        if i < n and text[i] == "[":
            continue
        if i >= n or text[i] != "{":
            continue
        val, _end = _match_brace(text, i)
        if "#" in val or len(val) > 80:
            continue
        out.setdefault(m.group(1), val)
    return out


def _clean_abstract(raw: str, folder: str, warnings: list[str], missing: list[str],
                    macros: dict[str, str] | None = None) -> str:
    """摘要 LaTeX → 纯文本（契约 §2.6 的口径；`摘要：` 前缀由渲染层加）。"""
    s = _strip_comments(raw)
    # 本地别名（实例成品里已展开成符号）
    s = _replace_local_aliases(s)
    if macros:
        for _ in range(3):
            before = s
            for name, val in macros.items():
                s = re.sub(r"\\" + re.escape(name) + r"(?![A-Za-z])",
                           lambda _m, _v=val: _v, s)
            if s == before:
                break
    s = _protect(s)
    s = _CITE_RE.sub("", s)
    s = _CITE2_RE.sub("", s)
    # 数学段文本化
    out: list[str] = []
    i = 0
    while i < len(s):
        if s[i] == "$":
            j = i + 1
            while j < len(s) and s[j] != "$":
                j += 1
            out.append(_math_to_text(s[i + 1:j]))
            i = j + 1
        else:
            out.append(s[i])
            i += 1
    s = "".join(out)
    s = s.replace("\\\\", " ").replace("\\ ", " ")
    s = s.replace("~", " ")
    s = s.replace("---", "—").replace("--", "–")
    s = _strip_page_marks(s)
    s = _FORMAT_RE.sub("", s)
    s = s.replace("{", "").replace("}", "")
    # 无法映射的 `\command`：保留原文 + 逐命令去重 warning
    for mo in _UNKNOWN_CMD_RE.finditer(s):
        cmd = mo.group(0)
        msg = f"{folder}: 摘要含无法映射的命令 {cmd}（保留原文）"
        if msg not in warnings:
            warnings.append(msg)
    s = re.sub(r"\s+", " ", s).strip()
    return _restore(s)


# ── 期设置（体例）与输出路径 ────────────────────────────────────────────


def default_out_root() -> str:
    """旧默认输出根（年度模式仍用；单期留空改走 default_issue_out_root）。"""
    return os.path.join(os.path.expanduser("~"), "Documents", "sysu", "编辑部", "目录摘要推送")


def default_issue_out_root(issue_dir: str) -> str:
    """单期留空输出根 = 当期目录下的 000 Table of Contents（B 方案）。"""
    return os.path.join(os.path.abspath(os.path.expanduser(issue_dir)), TOC_DIR_NAME)


def ensure_issue_out_root(issue_dir: str) -> str:
    """确保单期默认输出根存在；期目录不可读/不可写时抛 CollectError。"""
    issue = os.path.abspath(os.path.expanduser(issue_dir))
    if not os.path.isdir(issue):
        raise CollectError(f"期目录不存在：{issue}")
    if not os.access(issue, os.R_OK | os.X_OK):
        raise CollectError(f"期目录不可读：{issue}")
    target = os.path.join(issue, TOC_DIR_NAME)
    if os.path.exists(target) and not os.path.isdir(target):
        raise CollectError(f"{TOC_DIR_NAME} 不是目录：{target}")
    try:
        os.makedirs(target, exist_ok=True)
    except OSError as exc:
        raise CollectError(f"无法创建输出目录 {target}：{exc}") from exc
    if not os.access(target, os.W_OK | os.X_OK):
        raise CollectError(f"输出目录不可写：{target}")
    return target


def issue_output_dir(out_root: str, year: int, number: int, *,
                     direct: bool = False) -> str:
    if direct:
        return out_root
    return os.path.join(out_root, issue_dir_name(year, number))


def issue_output_paths(out_root: str, year: int, number: int, *,
                       direct: bool = False) -> tuple[str, str, str]:
    d = issue_output_dir(out_root, year, number, direct=direct)
    return (d,
            os.path.join(d, f"逻辑学研究{year}年第{number}期目录摘要.docx"),
            os.path.join(d, SETTINGS_NAME))


def annual_output_path(out_root: str, year: int) -> str:
    return os.path.join(out_root, annual_dir_name(year),
                        f"逻辑学研究{year}年总目录.docx")


def settings_paths(out_root: str, year: int, number: int, issue_dir: str, *,
                   direct: bool = False) -> list[str]:
    """体例设置候选路径（先输出目录，再当期 000，后期目录根；契约 §3）。

    单期 B 方案把设置写到 `<期目录>/000 Table of Contents/`；年度只读还原
    也要能找到它，否则用户生成过的双语期会被静默降级为仅中文。
    """
    candidates = [
        os.path.join(issue_output_dir(out_root, year, number, direct=direct),
                     SETTINGS_NAME),
        os.path.join(issue_dir, TOC_DIR_NAME, SETTINGS_NAME),
        os.path.join(issue_dir, SETTINGS_NAME),
    ]
    out: list[str] = []
    seen: set[str] = set()
    for path in candidates:
        key = os.path.abspath(path)
        if key not in seen:
            seen.add(key)
            out.append(path)
    return out


def read_issue_settings(out_root: str, year: int, number: int,
                        issue_dir: str, *, direct: bool = False) -> dict | None:
    for p in settings_paths(out_root, year, number, issue_dir, direct=direct):
        try:
            with open(p, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("with_en_toc"), bool):
            return data
    return None


def infer_with_en_toc(out_root: str, year: int, number: int, issue_dir: str, *,
                      direct: bool = False) -> bool:
    data = read_issue_settings(out_root, year, number, issue_dir, direct=direct)
    return bool(data["with_en_toc"]) if data else False


def scan_year_issues(parent: str, year: int) -> list[tuple[int, str]]:
    """扫描父目录下 `<year>年第N期*` 期目录，按 N 排序。"""
    found: dict[int, str] = {}
    try:
        names = sorted(os.listdir(parent))
    except OSError:
        return []
    for name in names:
        m = ISSUE_DIR_RE.match(name)
        if not m or int(m.group(1)) != year:
            continue
        full = os.path.join(parent, name)
        if not os.path.isdir(full):
            continue
        n = int(m.group(2))
        if n not in found:
            found[n] = full
    return sorted(found.items())


#: “看起来是期目录”的宽松判据：只用于**诚实提示**，不用于收录（6A 等未授权业务）。
_ISSUE_LIKE_RE = re.compile(r"^(\d{4})年第\s*[^期/\\]*期")


def unrecognized_issue_dirs(parent: str, year: int) -> list[str]:
    """父目录下同年的“形似期目录但期号无法识别”的目录名（如 `2022年第6A期(67A)`）。

    只做提示用：不改变 `scan_year_issues()` 的收录语义（未授权不收 6A 等）。
    """
    try:
        names = sorted(os.listdir(parent))
    except OSError:
        return []
    out: list[str] = []
    for name in names:
        if ISSUE_DIR_RE.match(name):
            continue
        m = _ISSUE_LIKE_RE.match(name)
        if not m or int(m.group(1)) != year:
            continue
        if os.path.isdir(os.path.join(parent, name)):
            out.append(name)
    return out


# ── 主采集入口 ─────────────────────────────────────────────────────────


def detect_language(articles: list[Article]) -> str:
    """按**稿件主标题 `\\mytitle`** 是否含 CJK 判定期次语言：zh / en / mixed / unknown。

    只看主标题文本（复用 `_has_cjk`）；`title_lines` 在 source=cn 时是中文译名
    `\\mytitleCN`，不能代表主标题语言。`Article.source`、`\\mytitleEN` 与
    `contents.tex` 是否存在都不参与判定。无 `\\mytitle` 的旧夹具回落到
    `title_lines`，仅作兼容；也不依赖期号/篇数。
    """
    has_cjk = False
    has_non_cjk = False
    for art in articles:
        text = "".join(art.main_title_lines).strip()
        if not text:
            text = "".join(art.title_lines).strip()
        if not text:
            continue
        if _has_cjk(text):
            has_cjk = True
        else:
            has_non_cjk = True
    if has_cjk and has_non_cjk:
        return "mixed"
    if has_cjk:
        return "zh"
    if has_non_cjk:
        return "en"
    return "unknown"


def _language_default(language: str, has_en_tex: bool) -> bool | None:
    """语言 → 默认体例；unknown 无语言默认（返回 None）。"""
    if language == "zh":
        return False
    if language == "en":
        return True
    if language == "mixed":
        return bool(has_en_tex)
    return None


def _resolve_with_en_toc(explicit: bool | None, language: str, has_en_tex: bool,
                         inferred: bool, warnings: list[str]) -> bool:
    """决定 effective 体例，并记录不静默的 warning。

    · 显式参数优先；与语言判定冲突 → warning 记录「显式覆盖」。
    · 默认：zh→中文；en→中英；mixed→有 contents.tex 则中英，否则降级中文（均 warning）；
      unknown→沿用旧 settings 推断（warning）。
    · 与旧 settings 推断不同 → 额外 warning（避免静默改变体例）。
    """
    if explicit is not None:
        implied = _language_default(language, has_en_tex)
        if implied is not None and bool(explicit) != implied:
            warnings.append(
                f"显式覆盖：显式指定的体例"
                f"（{'中英文对照' if explicit else '仅中文'}，如 --with-en-toc/设置还原）"
                f"与按稿件语言判定的体例（{'中英文对照' if implied else '仅中文'}）"
                f"不同，已按显式参数生成")
        return bool(explicit)

    if language == "mixed":
        if has_en_tex:
            warnings.append(
                "本期稿件中英文混合（标题中英文均有），按 contents.tex 生成中英文对照目录")
        else:
            warnings.append(
                "本期稿件中英文混合（标题中英文均有），缺少 contents.tex，降级为仅中文目录")
    elif language == "zh":
        warnings.append("按稿件语言判定为中文稿（标题均含中文），默认仅生成中文目录")
    elif language == "en":
        warnings.append("按稿件语言判定为英文稿（标题均不含中文），默认生成中英文对照目录")
    else:
        warnings.append(
            "无法按稿件语言判定（没有可用标题），沿用设置推断为"
            + ("中英文对照" if inferred else "仅中文") + "体例")

    chosen = _language_default(language, has_en_tex)
    if chosen is None:
        return inferred
    if chosen != inferred:
        warnings.append(
            f"按稿件语言判定的体例（{'中英文对照' if chosen else '仅中文'}）"
            f"与旧设置推断（{'中英文对照' if inferred else '仅中文'}）不同，"
            f"已按稿件语言生成")
    return chosen


def collect_issue(issue_dir: str, *, with_en_toc: bool | None = None,
                  out_root: str | None = None, direct_out: bool = False) -> IssueData:
    """采集一期（只读）。`with_en_toc=None` 时按稿件标题语言选 zh/bi；
    显式 True/False 覆盖语言结果，并在 warnings 记录「显式覆盖」。

    `direct_out=True`：单期留空输出根，设置文件直接读 000 根下的旧值。"""
    issue_dir = os.path.abspath(issue_dir)
    if not os.path.isdir(issue_dir):
        raise CollectError(f"期目录不存在：{issue_dir}")
    zh_tex, en_tex = toc_files(issue_dir)
    if not os.path.isfile(zh_tex):
        raise CollectError(
            "本期目录缺少 `000 Table of Contents/Chinese Content.tex`。"
            "请先在本期目录生成中英文目录（000 Table of Contents）。")
    with open(zh_tex, encoding="utf-8", errors="replace") as fh:
        zh_text = fh.read()

    info = parse_issue_header(zh_text)
    name_parts = issue_name_parts(issue_dir)
    if name_parts and (name_parts[0], name_parts[1]) != (info["year"], info["number"]):
        # 期目录名与 tex 期头不一致 → 只 warning（编辑偶尔复制目录后忘改）
        info.setdefault("warnings", [])
    warnings: list[str] = []
    missing: list[str] = []
    if name_parts and (name_parts[0], name_parts[1]) != (info["year"], info["number"]):
        warnings.append(
            f"期目录名与期头不一致：目录={name_parts[0]}年第{name_parts[1]}期，"
            f"tex 期头={info['year']}年第{info['number']}期（以 tex 为准）")

    # 中文目录（专栏 + 条目）
    flow = _flow_entries(zh_text, want_en=False)
    if flow is not None:
        column, zh_entries = flow
    else:
        zh_body = _tabularx_body(zh_text)
        if not zh_body:
            raise CollectError("Chinese Content.tex 缺少 tabularx 目录主体，无法解析目录条目")
        column, zh_entries = _parse_column_and_entries(zh_body, want_en=False)

    # 文章清单（与「信息检查」同一口径；write=False 只算不写盘）
    try:
        report = _ic.process_folders(issue_dir, write=False)
        report_folders = [a.folder for a in report.articles]
    except Exception:  # noqa: BLE001  信息检查失败不该拖垮文案生成
        report_folders = []
        warnings.append("信息检查（infocheck）执行失败，按期目录自然序取文章")
    folders = [f for f in _pm.numbered_entries(issue_dir) if not f.startswith("000")]
    if report_folders and report_folders != folders:
        warnings.append("信息检查文章序与目录自然序不一致，按目录自然序生成")
    articles: list[Article] = []
    for folder in folders:
        folder_path = os.path.join(issue_dir, folder)
        name = _pm.article_name(folder)
        tex_file = _pm.find_tex(folder_path, name)
        art = Article(folder=folder)
        if not tex_file:
            art.warnings.append(f"{folder}: 找不到成品 tex，摘要块留空")
            missing.append(f"{folder}: tex")
            articles.append(art)
            continue
        with open(tex_file, encoding="utf-8", errors="replace") as fh:
            tex = fh.read()
        meta = _cn_meta(tex, folder, art.warnings, missing)
        art.title_lines = meta["title_lines"]
        art.main_title_lines = meta["main_title_lines"]
        art.authors = meta["authors"]
        art.affiliations = meta["affiliations"]
        art.abstract = meta["abstract"]
        art.abstract_is_cn = meta["abstract_is_cn"]
        art.is_book_review = meta["is_book_review"]
        art.source = meta["source"]
        articles.append(art)

    # 语言判定（只看稿件标题）→ effective 体例；显式 with_en_toc 覆盖语言结果。
    language = detect_language(articles)
    settings_root = (out_root or default_issue_out_root(issue_dir)) if direct_out \
        else (out_root or default_out_root())
    inferred = infer_with_en_toc(settings_root, info["year"], info["number"], issue_dir,
                                 direct=direct_out)
    with_en_toc = _resolve_with_en_toc(with_en_toc, language, os.path.isfile(en_tex),
                                       inferred, warnings)

    # 英文目录（contents.tex；双语体例才有）
    en_entries: list[TocEntry] = []
    en_column: Column | None = None
    if os.path.isfile(en_tex):
        with open(en_tex, encoding="utf-8", errors="replace") as fh:
            en_text = fh.read()
        flow = _flow_entries(en_text, want_en=True)
        en_body = _tabularx_body(en_text) if flow is None else ""
        if flow is not None:
            en_column, en_entries = flow
        elif not en_body:
            if with_en_toc:
                raise CollectError("contents.tex 缺少 tabularx 目录主体，无法生成中英文对照目录")
            warnings.append("contents.tex 缺少 tabularx 主体，英文目录为空")
        else:
            en_column, en_entries = _parse_column_and_entries(en_body, want_en=True)
    elif with_en_toc:
        raise CollectError(
            "本期目录缺少 `000 Table of Contents/contents.tex`，无法生成中英文对照目录。"
            "请先在本期目录生成中英文目录（000 Table of Contents）。")
    else:
        warnings.append("缺少 contents.tex，仅生成中文目录")

    # 映射校验（不静默错配；只 warning，仍按顺序生成）
    if len(zh_entries) != len(articles):
        warnings.append(
            f"目录条目数（中文 {len(zh_entries)}）与文章数（{len(articles)}）不一致")
    if with_en_toc and en_entries and len(en_entries) != len(articles):
        warnings.append(
            f"目录条目数（英文 {len(en_entries)}）与文章数（{len(articles)}）不一致")
    for i, (entry, art) in enumerate(zip(zh_entries, articles), start=1):
        if not art.title_lines:
            continue
        a = _norm_compare("".join(entry.title_lines))
        b = _norm_compare("".join(art.title_lines))
        if a != b:
            warnings.append(
                f"第 {i} 条目录标题与 {art.folder} 的 mytitle 不一致（以目录为准）")
        authors_a = _norm_compare("".join(entry.authors))
        authors_b = _norm_compare("".join(art.authors))
        if authors_a and authors_b and authors_a != authors_b:
            warnings.append(
                f"第 {i} 条目录作者与 {art.folder} 的作者不一致（以目录为准）")

    if not zh_entries:
        raise CollectError("中文目录条目为空（tabularx 主体解析不到条目）")

    # 「哪些文章属于专栏」：目录 tex 的 `~~~~` 缩进标记是既有机器可读来源（slcn/toc.py 生成时写入）。
    # 老期次若手工写 tex 没加标记，则用期目录下 `目录设置.json` 的 columnArticles 兜底；
    # 两者都没有 → 明确 warning（不静默把专栏文章当普通文章）。
    if column is not None and not any(e.is_column for e in zh_entries):
        names = _column_articles_from_settings(issue_dir)
        if names:
            matched = 0
            for entry, art in zip(zh_entries, articles):
                base = _pm.article_name(art.folder) if art.folder else ""
                if not entry.is_book_symposium and (base in names or art.folder in names):
                    entry.is_column = True
                    matched += 1
            if matched:
                warnings.append(
                    f"专栏文章缩进取自 目录设置.json（columnArticles 命中 {matched} 篇）")
            else:
                warnings.append(
                    "目录设置.json 的 columnArticles 与本期文章名不匹配，未区分专栏文章")
        else:
            warnings.append(
                "本期目录未标注专栏文章（目录 tex 无 `~~~~` 缩进，且无 目录设置.json）："
                "专栏文章与非专栏文章未加区分")
    if with_en_toc and en_entries and len(en_entries) == len(zh_entries):
        if [e.is_book_symposium for e in zh_entries] != [e.is_book_symposium for e in en_entries]:
            warnings.append("中英文目录的书评专栏范围不一致，请核对正式目录。")
        for en_e, zh_e in zip(en_entries, zh_entries):
            en_e.is_column = zh_e.is_column and not en_e.is_book_symposium

    return IssueData(
        dir=issue_dir,
        year=info["year"], number=info["number"], vol=info["vol"], total=info["total"],
        month=info["month"], day=info["day"],
        header_lines=_header_lines(info),
        with_en_toc=bool(with_en_toc),
        language=language,
        column=column,
        en_column=en_column,
        zh_entries=zh_entries,
        en_entries=en_entries,
        articles=articles,
        warnings=warnings,
        missing=missing,
    )


def _norm_compare(s: str) -> str:
    """内容一致性比较的规范化：去空白与常见标点（不改变文字本身）。"""
    s = re.sub(r"[\s，,。．\.、；;：:！!？\?（）\(\)“”\"'‘’《》〈〉\[\]【】—\-–~～·]+", "", s)
    return s


@dataclass
class AnnualPlan:
    year: int
    included: list[tuple[int, str]] = field(default_factory=list)
    excluded: list[int] = field(default_factory=list)
    missing_issues: list[int] = field(default_factory=list)
    issues: list[dict] = field(default_factory=list)   # {number, with_en_toc, status}
    data: list[IssueData] = field(default_factory=list)
    #: 年度扫描的诚实提示（如无法识别期号的期目录被跳过）；不改变收录语义
    warnings: list[str] = field(default_factory=list)


def collect_annual(issue_dir: str, *, year: int | None = None,
                   include_issues: list[int] | None = None,
                   out_root: str | None = None) -> AnnualPlan:
    """年度采集：扫描 `--issue` 父目录下同年的各期，收集“期头 + 目录”。"""
    issue_dir = os.path.abspath(issue_dir)
    if not os.path.isdir(issue_dir):
        raise CollectError(f"期目录不存在：{issue_dir}")
    parts = issue_name_parts(issue_dir)
    parent = os.path.dirname(issue_dir)
    if year is None:
        year = parts[0] if parts else None
    if year is None:
        raise CollectError(f"无法从目录名识别年份：{os.path.basename(issue_dir)}（请用 --year）")
    found = scan_year_issues(parent, year)
    if not found:
        raise CollectError(f"{parent} 下找不到 {year} 年的任何期目录（<{year}年第N期*>）")

    out_root = out_root or default_out_root()
    found_nums = [n for n, _ in found]
    selected = set(include_issues) if include_issues else set(found_nums)
    unknown = sorted(selected - set(found_nums))
    plan = AnnualPlan(year=year)
    # 诚实提示：形似期目录、但期号无法识别（如 2022年第6A期(67A)）→ 不静默丢弃。
    # 不收录（未授权实现 6A 业务），只在 warnings[]/stderr 说明。
    for name in unrecognized_issue_dirs(parent, year):
        plan.warnings.append(
            f"发现期目录 {name} 无法识别期号，未纳入年度（需人工处理）")
    plan.missing_issues = [n for n in range(1, 7) if n not in found_nums]
    for n, d in found:
        zh_tex, _ = toc_files(d)
        status = "ok" if os.path.isfile(zh_tex) else "no_toc"
        plan.issues.append({"number": n, "with_en_toc": False, "status": status})
    for n, d in found:
        if n not in selected:
            plan.excluded.append(n)
            continue
        if not os.path.isfile(toc_files(d)[0]):
            plan.excluded.append(n)
            continue
        with_en = infer_with_en_toc(out_root, year, n, d)
        for rec in plan.issues:
            if rec["number"] == n:
                rec["with_en_toc"] = with_en
        data = collect_issue(d, with_en_toc=with_en, out_root=out_root)
        plan.included.append((n, d))
        plan.data.append(data)
    if not plan.data:
        raise CollectError(f"{year} 年没有可用的期目录（0 期可生成）")
    if unknown:
        plan.missing_issues.extend([])  # 未知期号不伪造缺期；调用方按 include 说明
    return plan
