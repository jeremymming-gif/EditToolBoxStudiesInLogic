r"""「生成目录」：从中英文检查报告生成中英文目录 .tex（第 94 条，从 mac 的 `ContentFeature.swift` 搬进引擎）。

上游是原版 `charti_build_content.py`，mac 那份做了三处**结构性修正**（这里一并继承）：

  1. **模板继承上一期成品**（不再用旧版写死模板；内置模板已升级为 2026 年第 3 期(88) 版式），卷号/期号/年份/总期号/出版日期自动填
     —— 模板处理在 `slcn/toctemplate.py`；
  2. **修掉副标题排版 bug**：原版把副标题排在页码行之后（多一行且错位），
     现在按成品写法放在同一单元格内用 `\\` 换行；
  3. 两字姓名不再插 `\hspace{1em}`；最后一篇之后不再多一个 `\vdistance`。

**输入**：`信息检查<时间戳>.txt`（`infocheck.py` 的产物）。
**输出**：报告同目录下的 `Chinese Content_<时间戳>.tex` 与 `contents_<时间戳>.tex`。
**顺序**：先把英文写完再写中文 —— 与原版 `main.py` 的 `run_tab5` 一致。

本期设置（栏目、模板来源、标题断行上限）读期目录下的 `目录设置.json`，见 `TocSettings`。
"""

from __future__ import annotations

import datetime as _dt
import errno
import json
import os
import re
from dataclasses import dataclass, field

from . import fsutil as _fsutil
from . import infocheck as _ic          # 复用 extract_title / get_line_num（与 Swift 侧是同一份逻辑）
from . import paths as _paths
from . import toctemplate as _tt
from . import tocmetadata

#: 目录条目的换行写法（LaTeX 里是 `\\` 两字符）——**表格行结束**。
_LINEBREAK = "\\\\"

#: 同一单元格内的软换行：两行标题的**第二行**必须用 `\newline`（B-355 D1）。
#: 从前用的是 `\\`，那是「结束表格行」：第二行根本不在第一行单元格里，tabularx
#: 把它当成新的一行参与列宽计算；继承模板的负胶（`\hspace{-7.5em}`）没有 `~~~~ `
#: 前缀抵消，第二行前半截被裁掉（证据：`evidence/b120-toc-analysis/report.md` §3）。
_CELL_LINEBREAK = "\\newline"

# ── 版心尺寸估算（B-355 D4：宽度守卫与断行上限反推）─────────────────────
# 数值来源：`evidence/b120-toc-analysis/measurements.txt` 与 xelatex 探针实测
# （中文 `\large` 下）：130mm 正文宽 = \textwidth 369.88582pt；汉字 12pt/字；
# `~~~~ ` 前缀 19.56001pt；页码数字 5.88pt/位；中文列距 2em+1.5em ≈ 38.325pt
# （em=10.95pt）；英文列距 2em ≈ 21.9pt。这些常量只用于**估算告警**，不参与排版。
_TEXTWIDTH_PT = 130.0 * 72.27 / 25.4
_CHAR_PT = 12.0
_PAGE_DIGIT_PT = 5.88
_SPACING_PT = 2 * 10.95 + 1.5 * 10.95
_SPACING_PT_EN = 2 * 10.95
#: 英文栏目期列距 1em（人工成品同宽；见 CANONICAL_EN_COLUMN）。
_SPACING_PT_EN_COLUMN = 10.95
_PREFIX_PT = 19.56001
_COLUMN_AUTHOR_PT = 0.26 * _TEXTWIDTH_PT

#: 栏目种类（目录设置.json 的 columnKind 只认这两个值；空串 = 本期无栏目）。
COLUMN_KIND_COLUMN = "专栏"
COLUMN_KIND_ALBUM = "专辑"
COLUMN_KINDS = (COLUMN_KIND_COLUMN, COLUMN_KIND_ALBUM)

#: 两行中文标题第二行的行首缩进（B-363）。\newline 之后行首的胶（~~~~ 是一串空盒子）
#: 会被 TeX 丢掉，续行就顶格了。续行缩进必须**在 TeX 渲染时量出真实前缀宽**：
#: 从前写死 \hspace*{19.56001pt}，但 xelatex 实际排出来的 "~~~~ " 只有 14.944pt，
#: 续行会多缩约 4.5pt。\phantom 是行首不被丢弃的 hbox，内容与首行前缀逐字相同，
#: 宽度由 TeX 现场排版决定，因此与首行正文左缘对齐。
_CELL_INDENT = "\\phantom{~~~~ }"

#: 英文栏目作者行：标题首行的 `~~~~ ` 在 `\large` 下排版约 14.944pt，作者 10pt
#: 直接排同一串只有约 12.45pt。作者缩进用 `\phantom{\large ~~~~ }` 复制标题的
#: 物理宽度，作者字号/斜体/内容不变；首行与续行共用同一基准。
_EN_COLUMN_INDENT = "\\phantom{\\large ~~~~ }"

#: 生成目录的中间件目录（B-121 B1）：时间戳中间 tex 一律落在期目录下这个隐藏目录，
#: 不再散落到期目录根（用户实测「清理临时文件」清不掉根下时间戳文件）。
TOC_WORK_DIR = ".toolbox-tmp"


def toc_work_dir(report_dir: str) -> str:
    """返回期目录下的生成中间件目录（绝对路径；**不创建**）。"""
    return os.path.join(os.path.abspath(report_dir), TOC_WORK_DIR)


class TocWriteError(RuntimeError):
    r"""目录产物写不进去（期目录/000 不可写、只读盘、无空间等）。

    契约（B-375R D-P13-04）：CLI 捕获后以 rc=2 + 中文原因退出，不得甩 traceback；
    抛错前不写任何文件（`_fsutil.atomic_write` 保证失败不落半成品）。
    """


def _write_error_text(path: str, exc: OSError) -> str:
    """把写入失败的 OSError 翻成可操作的中文原因（不含 traceback）。"""
    reason = getattr(exc, "strerror", "") or str(exc)
    permission = (isinstance(exc, PermissionError)
                  or getattr(exc, "errno", None) in (errno.EPERM, errno.EACCES, errno.EROFS))
    hint = ("权限不足，请修改期目录或 000 目录的写权限后重试"
            if permission else "请检查路径是否存在、磁盘空间是否充足后重试")
    return f"无法写入目录输出目录 {path}：{reason}（{hint}）"


@dataclass
class TocEntry:
    """从检查报告里解析出的一篇文章。字段名对应 Swift `TocEntry`。"""

    folderName: str
    page: str = ""
    chineseTitle: str = ""
    englishTitle: str = ""
    chineseAuthors: list[str] = field(default_factory=list)
    englishAuthors: list[str] = field(default_factory=list)
    titleParseFailed: bool = False
    # 内部同序角色槽，不能靠去空后的显示列表检查配对。
    authorSlots: dict[str, list[str | None]] = field(default_factory=dict, repr=False)


def clean_name(name: str) -> str:
    """只保留 CJK 统一表意文字（U+4E00–U+9FFF）与中文间隔号 `·`。

    ⚠️ 注意与 `infocheck.no_chinese` 的范围**不同**：那边是 9FA5（复刻上游），
    这里是 9FFF（mac 的 `cleanName` 就是这么写的）。刻意各自保留，别"顺手统一"。

    `·` 必须保留：外文译名的间隔号（如 `甲·乙`）从前被当噪声滤掉，
    成品目录里就成了「甲乙」。
    """
    return "".join(c for c in name if 0x4E00 <= ord(c) <= 0x9FFF or c == "·")


def python_readlines(content: str) -> list[str]:
    """等价于 Python 的 `open(...).readlines()`：通用换行归一后按 `\\n` 切，**保留行尾换行符**。"""
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    lines: list[str] = []
    current = ""
    for ch in normalized:
        current += ch
        if ch == "\n":
            lines.append(current)
            current = ""
    if current:
        lines.append(current)
    return lines


def parse_issue_info(lines: list[str]) -> tuple[str, str, str]:
    """从报告里取本期的卷号/期号/年份。

    报告里这三项写在同一行：`卷号：19  期号：5  年份：2026`，
    所以不能直接用 `get_line_num`（它会把整行数字连成一串），必须按字段拆。
    """
    for line in lines:
        if "卷号：" in line:
            volume = issue = year = ""
            for fld in line.split():
                if fld.startswith("卷号："):
                    volume = "".join(c for c in fld[3:] if c.isdigit())
                elif fld.startswith("期号："):
                    issue = "".join(c for c in fld[3:] if c.isdigit())
                elif fld.startswith("年份："):
                    year = "".join(c for c in fld[3:] if c.isdigit())
            return volume, issue, year
    return "", "", ""


def split_articles(lines: list[str]) -> list[tuple[str, list[str]]]:
    """按「起始页码」行把报告切成一篇篇，返回 [(文件夹名, 该篇的行), …]。

    每篇的块结构是：文件夹名 / 卷期年 / 起始页码…，所以文件夹名在「起始页码」行**往前数第 2 行**。
    （原版用 end_idx 收尾会重复带上下一篇的一行，这里按块边界精确切分。）
    """
    starts = [i for i, ln in enumerate(lines) if "起始页码" in ln]
    result: list[tuple[str, list[str]]] = []
    for idx, start in enumerate(starts):
        block_start = max(0, start - 2)
        block_end = max(block_start, starts[idx + 1] - 2) if idx + 1 < len(starts) else len(lines)
        if block_start >= block_end:
            continue
        folder = lines[start - 2].strip() if start - 2 >= 0 else ""
        result.append((folder, lines[block_start:block_end]))
    return result


# ── 《信息检查》报告合法性校验（B-375 D3）──────────────────────────────
#: 报告里每篇的字段行（行首标签 + 冒号）。用来识别「真报告」：喂错文件（例如把某篇
#: .tex 当报告）时 split_articles 靠「起始页码」也能切出假条目 —— 假条目的篇名是
#: TeX 命令、块里只有 \newcommand 注释，必须明确拒绝而不是生成一份残目录。
_REPORT_TITLE_RE = re.compile(r"^\s*(?:中文标题|英文标题)\s*[:：]")
_REPORT_AUTHOR_RE = re.compile(r"^\s*第一作者(?:中文|英文)?\s*[:：]")
#: 稿件文件夹名里不应出现的 TeX 特殊字符（真报告的篇名就是磁盘上的目录名）。
_REPORT_FOLDER_BAD = "\\{}%"
_REPORT_INDEX_RE = re.compile(r"^\s*\d+\s+(.+?)\s*$")


def _valid_report_folder(folder: str) -> bool:
    name = (folder or "").strip()
    if not name or len(name) > 200:
        return False
    if any(ch in name for ch in _REPORT_FOLDER_BAD):
        return False
    return not any(ch in name for ch in "\r\n\t")


def _valid_report_block(block: list[str]) -> bool:
    has_title = any(_REPORT_TITLE_RE.match(ln) for ln in block)
    has_author = any(_REPORT_AUTHOR_RE.match(ln) for ln in block)
    return has_title and has_author


def _article_dir_key(name: str) -> str:
    """稿件目录名归一：去掉磁盘/界面上的序号前缀（01 Jingru_Kou → Jingru_Kou）。"""
    match = _REPORT_INDEX_RE.match((name or "").strip())
    return (match.group(1) if match else (name or "")).strip()


def _article_subdirs(report_dir: str) -> list[str]:
    """报告所在期目录下看起来像稿件文件夹的直接子目录（含 .tex 文件）。"""
    try:
        names = sorted(os.listdir(report_dir))
    except OSError:
        return []
    found: list[str] = []
    for name in names:
        # 生成中间件目录里也有 .tex；它不是稿件文件夹，不能参与「报告↔期目录」比对。
        if name.startswith("000") or name.startswith(".") or name == TOC_WORK_DIR:
            continue
        path = os.path.join(report_dir, name)
        if not os.path.isdir(path):
            continue
        try:
            entries = os.listdir(path)
        except OSError:
            continue
        if any(entry.endswith(".tex") for entry in entries):
            found.append(name)
    return found


def _report_entries_validation_error(report_dir: str,
                                     articles: list[tuple[str, list[str]]]) -> str:
    """非空报告条目的合法性；返回空串表示通过（0 篇由调用方单独报错）。"""
    for folder, block in articles:
        # split_articles 按「起始页码」前 2 行取目录名；报告里目录名与「起始页码」
        # 之间隔了空行时会取到 ""（老测试夹具就是这种写法）。只要字段齐全，
        # 空目录名按「报告没写目录名」放行，不据此拒绝整份报告。
        if (not folder.strip() or _valid_report_folder(folder)) and _valid_report_block(block):
            continue
        return (f"这不是一份能用的《信息检查》报告：解析出的篇目「{folder}」不像报告条目"
                "（篇名带 TeX 命令，或缺标题/第一作者字段）。"
                '请用 infocheck.py --folder "<期目录>" 生成的那种 .txt；'
                "本次没有生成任何文件。")
    subdirs = _article_subdirs(report_dir)
    if subdirs:
        keys = {_article_dir_key(name) for name in subdirs}
        if not any(_article_dir_key(folder) in keys for folder, _block in articles):
            sample = articles[0][0]
            return (f"这不是一份能用的《信息检查》报告：报告里的稿件「{sample}」在期目录里"
                    f"找不到对应的稿件文件夹（{report_dir}）。请确认报告与期目录配套，"
                    '或重新用 infocheck.py --folder "<期目录>" 生成；本次没有生成任何文件。')
    return ""


def report_validation_error(report_path: str) -> str:
    """CLI 用：读报告并做结构校验；返回人话错误（空串 = 通过）。

    解析出 0 篇时返回空串 —— 调用方已有专门的「这不是报告」提示，避免两套文案。
    """
    try:
        with open(report_path, encoding="utf-8", errors="replace") as fh:
            lines = python_readlines(fh.read())
    except OSError as e:
        return f"读不了检查报告：{e}"
    articles = split_articles(lines)
    if not articles:
        return ""
    return _report_entries_validation_error(
        os.path.dirname(os.path.abspath(report_path)), articles)


#: 「文本类」命令：清洗标题时**保留花括号里的内容**（不是整段删掉）。
#: 从前一律按 `\cmd{...}` 整段删除，于是 `甲\hbox{乙丙}` 只剩 `甲`、
#: `…\textbf{ABC}` 会丢 `ABC`（B-226 E1）。
_TEXT_COMMANDS = ("hbox", "textbf", "textit", "emph", "text")
_TEXT_COMMANDS_RE = re.compile(r"\\(?:" + "|".join(_TEXT_COMMANDS) + r")\s*\{\s*([^{}]*?)\s*\}")


def _unwrap_text_commands(t: str) -> str:
    r"""把 `\hbox{X}` / `\textbf{X}` / `\textit{X}` / `\emph{X}` / `\text{X}` 换成 `X`（可嵌套）。"""
    for _ in range(3):
        changed = _TEXT_COMMANDS_RE.sub(r"\1", t)
        if changed == t:
            break
        t = changed
    return t


def clean_title(raw: str | None, keep_braces: bool) -> str:
    r"""标题清洗：去掉残留的 LaTeX 命令，但**保留文本类命令的内容**。

    原版只去掉 `\\`、`\Large`、`\large`，`\zihao{4}` 这类会留在标题里 ——
    成品里真的出现过 `\large \zihao{4}Reasoning Disposition...`。

    两种特例（B-226 P0 冻结）：
      · 文本类命令保留内容：`甲\hbox{乙丙}` → `甲乙丙`、`...\textbf{ABC}` → `...ABC`；
      · 整条标题是数学模式（`$\text{术语}^*$`）：取 `\text` 内容、去掉上标星号
        → `术语`（从前会留下 `$^*$`，英文模板/数学字体在目录里是非法残留）。
    """
    if raw is None:
        return ""
    t = raw
    for token in ("\\\\", "\\Large", "\\large"):
        t = t.replace(token, "")
    math = re.match(r"^\s*\$(.*)\$\s*$", t, re.S)
    if math:
        inner = _unwrap_text_commands(math.group(1))
        inner = re.sub(r"\^\s*\{?\s*\*?\s*\}?", "", inner)   # 去掉 ^* / ^{*} 上标
        t = inner.replace("*", "").replace("$", "")
        t = re.sub(r"\\[a-zA-Z]+\s*\{[^}]*\}", "", t)
    else:
        t = _unwrap_text_commands(t)
        t = re.sub(r"\\[a-zA-Z]+\s*\{[^}]*\}", "", t)
    if not keep_braces:
        t = t.replace("{", "").replace("}", "")
    return t.strip()


def clean_author_en(raw: str | None) -> str:
    r"""英文作者清洗：去掉通讯作者/脚注标记（`$^\text{\Letter}$`、`\Letter`）等 LaTeX 残留。

    英文目录从前**编译失败**的根因就是它：报告里的第二作者英文取出来可能只剩
    `\Letter}$`，原样写进 tabularx 后 xelatex 报 `Argument of \@sect has an extra }`。
    这里只去标记，正文（英文名）原样保留；清洗后为空即由调用方丢弃（不是"换成别人"）。
    """
    if raw is None:
        return ""
    t = _unwrap_text_commands(raw)                  # \textit{Name} → Name
    t = re.sub(r"\\[a-zA-Z]+\s*", "", t)            # \Letter 之类无参命令
    t = t.replace("$", "").replace("^", "").replace("{", "").replace("}", "")
    t = t.replace("~", " ")                         # LaTeX 不换行空格 → 普通空格
    return re.sub(r"\s+", " ", t).strip()


#: 报告里的作者角色行：`第一作者英文: …` / `第二作者中文: …`（全角冒号也兼容）
_AUTHOR_LINE_RE = re.compile(r"(第[一二三四五])作者(英文|中文)\s*[:：]\s*(.*)")
_AUTHOR_ROLE_INDEX = {role: i for i, role in enumerate(tocmetadata.ORDINALS)}
#: 源稿占位符（88 期末篇里真的写着「标题」「第一作者」）——只标注、不改行为
_PLACEHOLDER_TITLES = {"标题", "题目", "无", "空", "None"}
_PLACEHOLDER_AUTHOR_RE = re.compile(r"^第[一二三四五]作者$")


def _template_title(raw: str, keep_braces: bool) -> str:
    """旧模板生成复用共用题名规则，有限行内格式通过白名单后才保留。"""
    from .tocflow import _safe

    title = tocmetadata.title_tex(raw)
    try:
        _safe(title)
    except ValueError:
        # 历史报告仍可能含 {\bf IEL} 等旧声明；沿用既有兼容处理，
        # 不能因本轮支持行内格式就将未知命令原样带入旧模板。
        return _tex_escape_literals(clean_title(raw, keep_braces))
    return _tex_escape_literals(title, inline_math=True)


def parse_entry(folder_name: str, block: list[str], *, inline_titles: bool = False) -> TocEntry:
    r"""从一篇报告块里解析出目录条目。

    作者按**角色**（第一至第五）占位：同一角色出现两条时**后者优先**。
    报告里同一角色可能出现两行「第一作者中文」——先一行误填，后一行才对；
    后一条才是真名；从前两条都进列表，目录里就成了「甲，甲乙」（B-226 E9）。
    生成入口设 inline_titles，题名复用检查/候选的正文排版清理与行内格式规则；
    默认保留历史解析接口，供旧报告调用者继续使用。
    """
    entry = TocEntry(folderName=folder_name)
    zh: list[str | None] = [None] * 5
    en: list[str | None] = [None] * 5
    for line in block:
        if "起始页码：" in line:
            first = (line.split() or [""])[0]
            try:
                entry.page = str(int(first[5:].strip()))
            except ValueError:
                pass
        elif match := _REPORT_TITLE_RE.match(line):
            raw = line[match.end():].strip()
            if raw == "None":
                entry.titleParseFailed = True
            elif "中文标题" in match[0]:
                entry.chineseTitle = raw
            else:
                entry.englishTitle = raw
        else:
            m = _AUTHOR_LINE_RE.search(line)
            if m:
                slot = en if m.group(2) == "英文" else zh
                raw_author = m.group(3).strip()
                slot[_AUTHOR_ROLE_INDEX[m.group(1)]] = raw_author

    # B-375R D-P13-01：题名进入目录链前先把会破坏 TeX 结构的字面量转义
    # （`%` 会把整行注释掉、`&` 会把目录行拆成两列、`#`/`_` 在正文里是非法字符）。
    # 控制序列（`\edash`、`\textit{…}`）原样保留。
    if inline_titles:
        entry.chineseTitle = _template_title(entry.chineseTitle, keep_braces=False)
        entry.englishTitle = _template_title(entry.englishTitle, keep_braces=True)
    else:
        entry.chineseTitle = _tex_escape_literals(
            clean_title(entry.chineseTitle, keep_braces=False))
        entry.englishTitle = _tex_escape_literals(
            clean_title(entry.englishTitle, keep_braces=True))
    entry.authorSlots = {'zhAuthors': zh, 'enAuthors': en}
    entry.chineseAuthors = [a for a in (clean_name(x) or clean_author_en(x) for x in zh if x)
                           if a and a.lower() != 'null']
    entry.englishAuthors = [a for a in (clean_author_en(x) for x in en if x)
                           if a and a.lower() != 'null']
    return entry


# ── 标题断行 ─────────────────────────────────────────────────────────────

def display_width(s: str) -> float:
    """估算显示宽度：汉字与全角标点算 1，ASCII 字母数字算 0.5，空格算 0.25。"""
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


# ── TeX 原子切分（B-375R D-P13-01：折行不得劈开控制序列/参数组）──────────
#
# 3.13 退回结论：convert 按 ZH-08 契约把题名里的 ASCII 连接号规范成 `\edash`，
# 目录链却按**字符**加权宽度折行，正好在 `\edash` 中间插 `\newline`，产物变成
# `{\large …\}` + `\newline{\large edash 16模型…}`，xelatex 报
# `! File ended while scanning use of \TX@get@body.`。修复不是「禁止折行」，
# 而是把标题切成 TeX 上不可分的原子，只在原子边界断。

#: 标题里未转义时会把整行注释/串列的 TeX 字面量字符 → 转义写法。
_TEX_LITERAL_ESCAPES = {"%": r"\%", "&": r"\&", "#": r"\#", "_": r"\_"}


def _tex_escape_literals(text: str, *, inline_math: bool = False) -> str:
    r"""把标题里未转义的 `% & # _` 转成 TeX 字面量（`\%` 等）。

    控制序列（`\edash`、`\textit` 等）原样保留：只转义普通文本位置的字符，
    避免整行被 `%` 注释掉、`&` 把目录行拆成两列。
    inline_math 仅供已校验的题名，保留行内数学下标，默认转义行为不变。
    """
    out: list[str] = []
    i = 0
    n = len(text)
    math = False
    while i < n:
        ch = text[i]
        if ch == "\\":
            out.append(ch)
            i += 1
            if i < n and (text[i].isascii() and (text[i].isalpha() or text[i] == "@")):
                while i < n and text[i].isascii() and (text[i].isalpha() or text[i] == "@"):
                    out.append(text[i])
                    i += 1
                # TeX 的控制词只由 ASCII 字母组成；若后面紧跟汉字（ctex 下 catcode=11），
                # `\edash以` 会被读成一个未定义控制序列。插 `{}` 终止控制词。
                if i < n and not text[i].isascii() and text[i].isalpha():
                    out.append("{}")
            elif i < n:
                out.append(text[i])
                i += 1
            continue
        if inline_math and ch == '$':
            math = not math
        out.append(ch if inline_math and math and ch == '_' else _TEX_LITERAL_ESCAPES.get(ch, ch))
        i += 1
    return "".join(out)


def _skip_tex_group(text: str, start: int) -> int | None:
    """返回从 `text[start] == '{'` 开始的花括号组下标（闭括号之后）；不配对返回 None。"""
    if start >= len(text) or text[start] != "{":
        return None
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
    return None


def _skip_bracket_group(text: str, start: int) -> int | None:
    """返回从 `text[start] == '['` 开始的可选参数组下标（`]` 之后）；不配对返回 None。"""
    if start >= len(text) or text[start] != "[":
        return None
    i = start + 1
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "]":
            return i + 1
        i += 1
    return None


def _tex_atom_spans(title: str) -> list[tuple[int, int]]:
    r"""把标题切成 TeX 上不可再分的原子，返回 `[(start, end), ...]`（覆盖全文）。

    原子：控制词（`\edash`）、控制词 + 紧跟的参数组（`\textit{文字}`，组内绝不断）、
    控制符（`\%`、`\\`、`\ `）、平衡花括号组、连接号（`--`/`——` 整串）、
    ASCII 词串、单个汉字/标点。折行只能在原子边界发生。
    """
    spans: list[tuple[int, int]] = []
    i = 0
    n = len(title)
    while i < n:
        start = i
        ch = title[i]
        if ch == "\\":
            i += 1
            if i < n and title[i].isascii() and (title[i].isalpha() or title[i] == "@"):
                while i < n and title[i].isascii() and (title[i].isalpha() or title[i] == "@"):
                    i += 1
                if i < n and title[i] == "*":
                    i += 1
                # 控制词后跟的可选/必选参数组（允许中间空格）并进同一原子
                while True:
                    j = i
                    while j < n and title[j] in " \t":
                        j += 1
                    if j >= n or title[j] not in "[{":
                        break
                    end = (_skip_tex_group(title, j) if title[j] == "{"
                           else _skip_bracket_group(title, j))
                    if end is None:
                        i = n
                        break
                    i = end
            elif i < n:
                i += 1          # 控制符：`\\`、`\%`、`\ `（含被吃掉的那个空格）
        elif ch == "{":
            end = _skip_tex_group(title, i)
            i = n if end is None else end
        elif ch in "—-" and i + 1 < n and title[i + 1] == ch:
            while i < n and title[i] == ch:
                i += 1          # `--` / `——` 连接号整体不可分
        elif ch in " \t":
            while i < n and title[i] in " \t":
                i += 1
        elif ch.isascii() and (ch.isalnum() or ch in ".,;:!?'\"()[]+-"):
            while i < n and title[i].isascii() and (
                    title[i].isalnum() or title[i] in ".,;:!?'\"()[]+-"):
                i += 1
        else:
            i += 1
        spans.append((start, i))
    return spans


def _tex_atom_starts(title: str) -> set[int]:
    """原子起始下标集合 = 允许折行的位置（0 与 len 天然在其中）。"""
    return {start for start, _end in _tex_atom_spans(title)}


def _nearest_atom_start(starts: set[int], target: int) -> int | None:
    """离 `target` 最近的原子起始下标（居中兜底用；找不到返回 None）。"""
    best: int | None = None
    for start in starts:
        if best is None or abs(start - target) < abs(best - target):
            best = start
    return best


# 中文断行的「次优断点」：在常见**虚词/连词**之后断（第一行以它们结尾），
# 比在词中间硬劈更像人工排版。**故意保守**：只收高频功能词，不收可作实词的单字
# （在/中/上/下/对/由/把/被/将/于/从/前/后/里/外 等都不收 —— 它们常出现在「存在」
# 这类词的词尾，断在它们后面反而会切词）。
_WEAK_BREAK_AFTER = set("的与和及或等者地得之其而并且")


def wrap_title(title: str, limit: float, is_english: bool) -> tuple[str, str] | None:
    r"""把过长的标题断成两行（返回 None 表示不用断）。

    为什么需要：目录第一列是内容自适应的 `l` 列，只要有一篇标题太长，整张表就会被撑宽，
    页码列被推出版心（看起来就是右侧溢出）。同事在成品里也是手工断行的。

    断点选择（2026-10-17 第十四批按期 90 成品校准）：
      英文：在**最后一个空格**处断（上限内尽量靠右）；
      中文：① 标点后（：，、；。！？……），且第一行至少占 40%（避免头重脚轻）；
            ② 没有合适标点时，在**虚词/连词后**断（`_WEAK_BREAK_AFTER`），同样要求第一行 ≥40%；
            ③ 都没有才用"上限内最靠右"，并在两侧 <35% / >65% 时退回**居中**兜底。
    为什么加第 ② 步：期 90 有一篇标题被 0.35/0.65 的居中兜底劈成「真理 / 论」这一类
    （切词）；成品在同一位置断在「的」后。引入 ② 之后，这类标题的断点与成品一致。
    两侧各至少留 3 个字，避免孤字行。

    B-375R：断点还必须落在 TeX 原子边界上（见 `_tex_atom_spans`）——`\edash`、
    `\textit{…}` 这类控制序列与参数组内部绝不下刀；宁可整条不断，也不劈宏。
    """
    if limit <= 0 or display_width(title) <= limit:
        return None
    chars = list(title)
    if len(chars) < 8:
        return None

    starts = _tex_atom_starts(title)
    min_side = 3
    min_first = len(chars) * 0.4      # 第一行至少占 40%（标点/虚词断点用）
    best: int | None = None

    def fits(i: int) -> bool:
        return (i in starts
                and min_side <= i <= len(chars) - min_side
                and display_width("".join(chars[:i])) <= limit)

    if is_english:
        for i in range(len(chars) - min_side, min_side - 1, -1):
            if i in starts and chars[i] == " " and display_width("".join(chars[:i])) <= limit:
                best = i
                break
    else:
        # ① 标点后（上限内取最靠右；太靠前会造成「第一行很短、第二行很长」的难看版式）
        for i in range(len(chars) - min_side, min_side - 1, -1):
            if i in starts and chars[i - 1] in "：，、；。！？…—" and i >= min_first and fits(i):
                best = i
                break
        # ② 虚词/连词后（同类里取最靠右；同样不许第一行太短）
        if best is None:
            for i in range(len(chars) - min_side, min_side - 1, -1):
                if i in starts and chars[i - 1] in _WEAK_BREAK_AFTER and i >= min_first and fits(i):
                    best = i
                    break
        # ③ 兜底：上限内最靠右；两侧失衡时退回居中（保留原行为，避免孤字行）
        if best is None:
            for i in range(len(chars) - min_side, min_side - 1, -1):
                if fits(i):
                    best = i
                    break
            if best is not None:
                first_ratio = best / len(chars)
                if first_ratio < 0.35 or first_ratio > 0.65:
                    middle = len(chars) // 2
                    candidate = _nearest_atom_start(starts, middle)
                    if (candidate is not None and candidate >= min_side
                            and len(chars) - candidate >= min_side):
                        best = candidate

    if best is None or best < min_side or len(chars) - best < min_side:
        return None
    head = "".join(chars[:best]).strip()
    tail = "".join(chars[best:]).strip()
    if not head or not tail:
        return None
    return head, tail


# ── 生成条目 ─────────────────────────────────────────────────────────────

def _zh_title_lines(e: TocEntry, wrap_limit: float, in_column: bool) -> list[str]:
    r"""中文条目的标题行（`——` 副标题固定拆行；否则按断行上限折行）。

    同时被 `chinese_entry`（生成）与 `_log_layout_guard`（宽度守卫）调用，
    保证「量出来的行」就是「渲染出来的行」。
    """
    prefix = "~~~~ " if in_column else ""
    if "——" in e.chineseTitle:
        parts = e.chineseTitle.split("——")
        return [parts[0].strip(), "——" + "——".join(parts[1:]).strip()]
    wrapped = wrap_title(
        e.chineseTitle,
        # 上限里要扣掉 `~~~~ ` 缩进前缀的宽度，否则量的是标题、
        # 渲染出来却多了前缀，实际会超
        limit=wrap_limit - display_width(prefix),
        is_english=False)
    return [wrapped[0], wrapped[1]] if wrapped else [e.chineseTitle]


def chinese_entry(e: TocEntry, in_column: bool, wrap_limit: float) -> str:
    r"""中文目录的一条。

    B-363：两行标题的第二行在 \newline 之后，行首的 ~~~~ 前缀（一串空盒子）会被
    TeX 当作行首胶丢掉，续行顶格；第二行改用 \phantom{~~~~ }：它是行首不被丢弃的
    hbox，内容与首行前缀逐字相同，宽度由 TeX 现场排版决定（从前写死的
    \hspace*{19.56001pt} 比真实前缀 14.944pt 宽，续行会右偏约 4.5pt）。
    非栏目条目第二行没有前缀，保持原样。
    """
    prefix = "~~~~ " if in_column else ""
    # 续行缩进：栏目内用与首行 ~~~~ 同内容的 phantom（行首保留、宽度渲染期量出）
    cont_prefix = _CELL_INDENT if in_column else ""
    title_lines = _zh_title_lines(e, wrap_limit, in_column)

    authors = "&\\textit{\\large " + prefix + "，".join(e.chineseAuthors) + "}"

    if len(title_lines) == 2:
        # 第二行是同一单元格内的软换行（`\newline`，B-355 D1），不是表格新行
        return ("{\\large " + prefix + title_lines[0] + "}\n"
                + _CELL_LINEBREAK + "{\\large " + cont_prefix + title_lines[1] + "}\n"
                + authors + "\n& " + e.page + _LINEBREAK)
    return ("{\\large " + prefix + title_lines[0] + "}\n"
            + authors + "\n& " + e.page + _LINEBREAK)


def _en_wrap_lines(title: str, limit: float) -> list[str]:
    r"""英文栏目标题按词边界折成多行；每行（除无法再断的单词）不超过 `limit`。

    复用 `wrap_title` 的两行断点算法（最后一个空格、TeX 原子边界），再对尾行
    递归，避免栏目前缀压缩后长标题在 X 列里被 TeX 二次折断成无缩进的第 3 行。
    """
    if limit <= 0 or display_width(title) <= limit:
        return [title]
    lines: list[str] = []
    remaining = title.strip()
    while display_width(remaining) > limit:
        wrapped = wrap_title(remaining, limit, is_english=True)
        if not wrapped:
            break
        lines.append(wrapped[0])
        remaining = wrapped[1]
    if remaining:
        lines.append(remaining)
    return lines or [title]


def _en_title_lines(e: TocEntry, wrap_limit: float, in_column: bool) -> list[str]:
    r"""英文条目的标题行；栏目内先扣掉 `~~~~ ` 前缀宽度再断行。

    普通英文条目保持既有两行上限（不改变普通期版式）；栏目条目允许按词边界
    折成多行，续行由 `english_entry` 用 `\phantom{~~~~ }` 对齐。
    """
    if not in_column:
        wrapped = wrap_title(e.englishTitle, limit=wrap_limit, is_english=True)
        return [wrapped[0], wrapped[1]] if wrapped else [e.englishTitle]
    return _en_wrap_lines(e.englishTitle, wrap_limit - _PREFIX_PT / _CHAR_PT)


def _en_author_lines(e: TocEntry, wrap_limit: float, in_column: bool) -> list[str]:
    r"""英文作者行（按作者边界换行，不切姓名）；栏目内首行/续行由 entry 加缩进。"""
    names = list(e.englishAuthors)
    if not names:
        return []
    groups: list[list[str]] = []
    if not in_column:
        groups = [names]
    else:
        limit = wrap_limit - _PREFIX_PT / _CHAR_PT
        current: list[str] = []
        for name in names:
            candidate = current + [name]
            if current and display_width(", ".join(candidate)) > limit:
                groups.append(current)
                current = [name]
            else:
                current = candidate
        if current:
            groups.append(current)
    return [", ".join(group) for group in groups]


def english_entry(e: TocEntry, in_column: bool, wrap_limit: float) -> str:
    r"""英文目录的一条（用户 2026-11-14 规范：栏目内标题和作者都缩进）。

    栏目内标题首行用 `~~~~ `，标题续行在 `\large` 组内复制同一前缀；作者首行
    与续行统一用 `\phantom{\large ~~~~ }`，让 10pt 斜体作者与 12pt 标题落在
    同一物理起点，绝不只给首位作者加前缀。普通英文条目标题和作者都不加栏目
    缩进，保持既有版式。页码始终和最后一行作者同表格行。
    """
    title_lines = _en_title_lines(e, wrap_limit, in_column)
    author_lines = _en_author_lines(e, wrap_limit, in_column)

    if not in_column:
        authors = ", ".join("{" + name + "}" for name in e.englishAuthors)
        if len(title_lines) == 2:
            return ("\\large " + title_lines[0] + _LINEBREAK + "\n"
                    + "\\large " + title_lines[1] + _LINEBREAK + "\n"
                    + "\\textit{" + authors + "}\n& " + e.page + _LINEBREAK)
        return ("\\large " + e.englishTitle + _LINEBREAK + "\n"
                + "\\textit{" + authors + "}\n& " + e.page + _LINEBREAK)

    prefix = "~~~~ "
    rows: list[str] = []
    for index, line in enumerate(title_lines):
        lead = prefix if index == 0 else _CELL_INDENT
        rows.append("{\\large " + lead + line + "}")
    if author_lines:
        for line in author_lines:
            rows.append("\\textit{" + _EN_COLUMN_INDENT + line + "}")
    else:
        # 英文作者为空是合法路径：标题仍缩进，但不给空作者造姓名/空前缀。
        rows.append("\\textit{}")
    result = "\n".join(row + _LINEBREAK for row in rows[:-1])
    return result + "\n" + rows[-1] + "\n& " + e.page + _LINEBREAK


# ── 版心宽度守卫（B-355 D4）─────────────────────────────────────────────

def _issue_layout(entries: list[tuple[str, TocEntry]], settings: "TocSettings",
                  is_chinese: bool, column_layout: bool,
                  log=lambda _s: None) -> float:
    r"""按版心/列宽反推本期标题断行上限（B-355 D4 P1）。

    为什么需要：历史设置 `titleWrapLimit=20` 是给「无 X 列的负胶模板」校准的；
    改成 X 弹性列后第一列实际可用宽只有约 197pt（普通期）～218pt（栏目期），
    20 字 = 240pt 会压进作者列。这里按真实列宽反推；P1 口径是「超预算只告警 +
    自动取较小的值」，不阻断生成。
    """
    page_pt = max([len(e.page) for _, e in entries] + [1]) * _PAGE_DIGIT_PT
    if is_chinese:
        if column_layout:
            author_pt = _COLUMN_AUTHOR_PT
            prefix_pt, prefix_w = _PREFIX_PT, display_width("~~~~ ")
        else:
            author_pt = max(
                [display_width("，".join(e.chineseAuthors)) * _CHAR_PT
                 for _, e in entries] + [0.0])
            prefix_pt, prefix_w = 0.0, 0.0
        spacing_pt = _SPACING_PT
        requested = float(settings.titleWrapLimit)
    else:
        author_pt = 0.0
        spacing_pt = _SPACING_PT_EN_COLUMN if column_layout else _SPACING_PT_EN
        requested = float(settings.titleWrapLimitEN)

    x_pt = _TEXTWIDTH_PT - author_pt - page_pt - spacing_pt
    # wrap_limit 的语义是「X 列字符数上限」：中文/英文栏目 entry 内部会再扣
    # `~~~~ ` 前缀宽度；普通英文条目没有前缀，使用完整 X 列宽。
    derived = x_pt / _CHAR_PT
    applied = max(6.0, min(requested, derived))
    if applied + 1e-6 < requested:
        log(f"⚠️ 标题断行上限 {requested:g} 字超过版心可用宽度："
            f"本期按 {applied:.2f} 字断行（避免压到作者/页码列）")
    return applied


def _log_layout_guard(head: str, entries: list[tuple[str, TocEntry]],
                      settings: "TocSettings", is_chinese: bool,
                      column_layout: bool, wrap_limit: float,
                      log=lambda _s: None,
                      all_report_articles: list[str] | tuple[str, ...] | None = None) -> None:
    r"""D4 宽度守卫：负间距指纹 + 逐条估算宽度越界告警（只告警，不改版式）。

    all_report_articles 是当前报告的篇名清单（专辑「全收」的判定依据）。
    """
    if "\\hspace{-" in head:
        log("⚠️ 模板里仍含负间距（\\hspace{-…}），作者/页码可能压到标题列：请人工核对")

    widths: list[float] = []
    for folder_name, e in entries:
        in_column = column_layout and settings.in_toc(folder_name, all_report_articles)
        page_pt = max(1, len(e.page)) * _PAGE_DIGIT_PT
        prefix_pt = _PREFIX_PT if in_column else 0.0
        if is_chinese:
            lines = _zh_title_lines(e, wrap_limit, in_column)
            title_pt = max([display_width(ln) for ln in lines] + [0.0]) * _CHAR_PT + prefix_pt
            author_pt = (_COLUMN_AUTHOR_PT if column_layout else
                         display_width("，".join(e.chineseAuthors)) * _CHAR_PT)
            widths.append(title_pt + author_pt + page_pt + _SPACING_PT)
        else:
            lines = _en_title_lines(e, wrap_limit, in_column)
            title_pt = max([display_width(ln) for ln in lines] + [0.0]) * _CHAR_PT
            if in_column:
                title_pt += _PREFIX_PT
            author_lines = _en_author_lines(e, wrap_limit, in_column)
            author_pt = max([display_width(ln) for ln in author_lines] + [0.0]) * _CHAR_PT
            if in_column and author_lines:
                author_pt += _PREFIX_PT
            widths.append(max(title_pt, author_pt) + page_pt
                          + (_SPACING_PT_EN_COLUMN if column_layout else _SPACING_PT_EN))

    if not widths:
        return
    widest = max(widths)
    if widest > _TEXTWIDTH_PT * 1.02:
        log(f"⚠️ 目录条目估算宽 {widest:.1f}pt 超过版心 1.02×"
            f"（{_TEXTWIDTH_PT * 1.02:.1f}pt）：标题可能压到作者/页码，请人工核对")
    elif widest < _TEXTWIDTH_PT * 0.92:
        log(f"⚠️ 目录条目估算宽 {widest:.1f}pt 不足版心 0.92×"
            f"（{_TEXTWIDTH_PT * 0.92:.1f}pt）：右侧可能留白")


# ── 本期设置（目录设置.json）─────────────────────────────────────────────

def _article_name_matches(report_article_name: str, stored_name: str) -> bool:
    """报告里的 folder_name 与设置里存的名字是否指同一篇。

    报告里是 Meimei_Han；界面（或旧设置文件）里可能存带序号的 01 Meimei_Han，
    所以两种写法都认。
    """
    target = (report_article_name or "").strip()
    stored = (stored_name or "").strip()
    if not target or not stored:
        return False
    if stored == target:
        return True
    parts = stored.split()
    return bool(parts) and parts[-1] == target


@dataclass
class TocSettings:
    """「生成目录」的本期设置，保存在期目录下的 `目录设置.json`。

    为什么栏目设置放在「生成目录」而不是「检查tex信息」：「检查tex信息」是**校对**工具
    （核对 tex 里填的信息与 PDF 页数是否相符），给它加"是不是专栏文章"的勾选会让职责混乱；
    栏目信息是"这一期怎么排目录"的决定，属于「生成目录」的输入。
    """

    columnKind: str = ""
    columnName: str = ""
    columnNameEN: str = ""
    columnHost: str = ""
    columnArticles: list[str] = field(default_factory=list)
    templateFolder: str = ""
    titleWrapLimit: float = 20
    # 英文断行上限：2026-10-17 第十四批按期 90 成品校准，35 → 30。
    # 证据：成品英文目录的断点实际落在 24–30；用默认 35 时整表比成品宽 21.86pt（7.7mm），
    # 且 7 处断行同一处都对不上；调成 30 后 4/7 与成品一致（详见案例第 110 条）。
    titleWrapLimitEN: float = 30
    # B-395：勾选生成单页目录（默认 true，旧行为）；不勾选允许 1–2 页。
    singlePageToc: bool = True
    bookSymposiumArticles: list[str] = field(default_factory=list)
    entryOverrides: dict[str, dict[str, str]] = field(default_factory=dict)

    fileName = "目录设置.json"

    @property
    def column_kind(self) -> str:
        """规范化后的栏目种类（专栏 / 专辑；空串 = 本期无栏目）。"""
        return (self.columnKind or "").strip()

    @property
    def is_album(self) -> bool:
        return self.column_kind == COLUMN_KIND_ALBUM

    @property
    def column_editing(self) -> bool:
        """界面是否展示栏目控件（不能用 is_column_enabled：那要求四项齐全，
        会导致「选了专栏但还没填名称时输入框被隐藏」，从而永远填不上名称）。"""
        return bool(self.column_kind)

    def column_kind_note(self) -> str:
        """B-375 D4：columnKind 只有空白时按「本期无栏目」处理，返回一行明确提示。

        GUI 的 normalize 会 strip；CLI 直接读 json 时也可能遇到 "   "。行为与空串
        完全一致（不启用、忽略其余栏目字段），但不能静默归一，必须让用户看见。
        """
        raw = self.columnKind
        if not raw or str(raw).strip():
            return ""
        return "提示：栏目类型为空或只有空格，按「本期无栏目」处理（全部稿件按普通条目排版）。"

    def missing_column_fields(self) -> list[str]:
        """栏目已选但没填全时，返回缺项的人话名称；填齐/无栏目返回空列表。"""
        if not self.column_editing:
            return []
        fields = (
            ("栏目名称", self.columnName),
            ("英文名称", self.columnNameEN),
            ("主持人", self.columnHost),
        )
        return [label for label, value in fields if not (value or "").strip()]

    def column_validation_error(self) -> str:
        """栏目设置不完整的人类可读错误；返回空串表示可以生成。

        B-375 用户拍板：选了栏目（种类非空）就必须填全 种类/中文名/英文名/主持人
        四项（纯空格算缺）；不完整的「启用」一律拒绝生成，不许静默产出
        没有栏目标签或标签回退中文的目录。无栏目时四个栏目字段一律忽略。
        """
        if not self.column_editing:
            return ""
        if self.column_kind not in COLUMN_KINDS:
            return (f"栏目种类「{self.column_kind}」无法识别：只能是「专栏」或「专辑」。"
                    "请重新选择（本次没有生成任何文件）。")
        missing = self.missing_column_fields()
        if not missing:
            return ""
        return (f"本期栏目「{self.column_kind}」信息不完整：缺{'、'.join(missing)}。"
                "请补齐后重新生成（本次没有生成任何文件）。")

    @property
    def is_column_enabled(self) -> bool:
        """本期是否按栏目排版（专栏/专辑）。四项齐全才算启用（见 column_validation_error）。"""
        return self.column_kind in COLUMN_KINDS and not self.missing_column_fields()

    def section_validation_error(self, report_names: list[str]) -> str:
        """分区共用校验；书评只认当前报告的完整文件夹名，不沿用旧栏目尾词匹配。"""
        error = self.column_validation_error() or tocmetadata.validate(self.entryOverrides, report_names)
        if error:
            return error
        selected = self.bookSymposiumArticles
        if not isinstance(selected, list) or any(
                not isinstance(name, str) or not name.strip() for name in selected):
            return "书评专栏成员必须是完整报告文件夹名的列表（本次没有生成任何文件）。"
        if not selected:
            return ""
        if len(set(selected)) != len(selected):
            return "书评专栏成员重复（本次没有生成任何文件）。"
        if any(report_names.count(name) != 1 for name in selected):
            return "书评专栏含过期、无法唯一确认或非当前报告完整文件夹名的成员（本次没有生成任何文件）。"
        if report_names[-len(selected):] != selected:
            return "书评专栏必须与当前报告的连续末组逐项同序，请先调整选篇或稿序（本次没有生成任何文件）。"
        if self.is_column_enabled:
            if self.is_album:
                if len(selected) == len(report_names):
                    return "专辑没有剩余稿件，不能生成空专辑（本次没有生成任何文件）。"
            elif any(any(_article_name_matches(name, stored)
                         for stored in self.columnArticles) for name in selected):
                return "书评专栏与专栏成员重叠（本次没有生成任何文件）。"
        return ""

    def in_toc(self, report_article_name: str,
               all_report_articles: list[str] | tuple[str, ...] | None = None) -> bool:
        r"""某篇是否属于本期栏目（是否带 ~~~~ 栏目标记）。

        B-375 口径：目录永远列出当前报告全部篇目，本方法**不决定条目去留**，只回答
        「是否属于本期栏目」——调用方还要叠加「本期是否有栏目」再决定要不要标记。
        · 无栏目：恒 True（没有栏目标记，全部按普通目录条目排版）；
        · 专辑：当前报告除书评专栏外的全部稿件都算（columnArticles 空/半截/旧子集忽略，
          重启后读到旧的空列表也不会少收稿件）；
        · 专栏：只有 columnArticles 里勾选到的算（允许一篇都没有，没有「至少一篇」规则）。
        all_report_articles 传当前报告的篇名清单；不传时视为就是当前报告里的名字。
        """
        if not self.is_column_enabled:
            return True
        target = (report_article_name or "").strip()
        if not target:
            return False
        if target in self.bookSymposiumArticles:
            return False
        if self.is_album:
            if all_report_articles is None:
                return True
            return any((name or "").strip() == target for name in all_report_articles)
        return any(_article_name_matches(target, stored) for stored in self.columnArticles)

    def contains(self, report_article_name: str,
                 all_report_articles: list[str] | tuple[str, ...] | None = None) -> bool:
        """in_toc 的旧名别名（B-121 起的调用点与外壳沿用），语义完全一致。"""
        return self.in_toc(report_article_name, all_report_articles)

    @property
    def chinese_column_title(self) -> str:
        return f"{self.column_kind}：{(self.columnName or '').strip()}"

    @property
    def english_column_title(self) -> str:
        r"""英文目录的栏目标签（B-364 用户拍板）：专栏 → Column: <EN>，
        专辑 → Special Issue: <EN>。只用 columnNameEN，绝不回退中文名 ——
        已启用的栏目在生成前已校验英文名非空；空英文名是配置错误，由
        column_validation_error() 报出并阻止生成。"""
        label = "Special Issue" if self.is_album else "Column"
        return f"{label}: {(self.columnNameEN or '').strip()}"

    @classmethod
    def load(cls, folder: str) -> "TocSettings":
        """读期目录下的 `目录设置.json`。**每个字段都允许缺失** ——
        Swift 合成的 Codable 遇到缺键会整份失败、属性默认值不生效，所以那边自己实现了
        逐字段 decodeIfPresent（加 titleWrapLimit 时踩过：旧文件整份读取失败，
        栏目名、主持人、勾选的文章全被清空）。这里同样逐字段取值。"""
        path = os.path.join(folder, cls.fileName)
        if not os.path.isfile(path):
            return cls()
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return cls()
        if not isinstance(data, dict):
            return cls()
        return cls(
            columnKind=str(data.get("columnKind", "")),
            columnName=str(data.get("columnName", "")),
            columnNameEN=str(data.get("columnNameEN", "")),
            columnHost=str(data.get("columnHost", "")),
            columnArticles=[str(x) for x in data.get("columnArticles", []) or []],
            templateFolder=str(data.get("templateFolder", "")),
            titleWrapLimit=float(data.get("titleWrapLimit", 20)),
            titleWrapLimitEN=float(data.get("titleWrapLimitEN", 30)),
            singlePageToc=bool(data.get("singlePageToc", True)),
            bookSymposiumArticles=data.get("bookSymposiumArticles", []),
            entryOverrides=data.get("entryOverrides", {}),
        )

    def save(self, folder: str) -> str:
        path = os.path.join(folder, self.fileName)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({
                "columnKind": self.columnKind,
                "columnName": self.columnName,
                "columnNameEN": self.columnNameEN,
                "columnHost": self.columnHost,
                "columnArticles": self.columnArticles,
                "templateFolder": self.templateFolder,
                "titleWrapLimit": self.titleWrapLimit,
                "titleWrapLimitEN": self.titleWrapLimitEN,
                "singlePageToc": self.singlePageToc,
                **({"bookSymposiumArticles": self.bookSymposiumArticles}
                   if self.bookSymposiumArticles else {}),
                **({"entryOverrides": self.entryOverrides} if self.entryOverrides else {}),
            }, fh, ensure_ascii=False, indent=2)
        return path


# ── 模板解析（单点：generate_tex 与 template_source_note 共用）──────────

#: 模板来源的四种口径 —— 结果 JSON 的 `templateSource` 字段（GUI 依赖，别改字面量）。
TEMPLATE_CURRENT = "本期成品"
TEMPLATE_EXPLICIT = "显式指定"
TEMPLATE_PREVIOUS = "上一期"
TEMPLATE_BUILTIN = "内置模板"


@dataclass
class TemplateChoice:
    """一次模板解析的结果：模板本体 + 来源口径 + 人话说明。"""

    parts: _tt.Parts
    source: str
    note: str
    folder: str = ""


def resolve_template(report_dir: str, settings: "TocSettings",
                     file_name: str) -> TemplateChoice:
    r"""解析模板来源，优先级：**本期成品 → （显式 templateFolder）→ 上一期 → 内置模板**。

    单点实现：真正生成（`generate_tex`）与界面说明（`template_source_note`）必须同一口径，
    否则会出现「预览说继承上一期、生成时却用内置」这类对不上（B-226 E8/F2）。
    `--template` 显式指定的口径**保持现状**：排在「本期成品」之后（本期已有成品时本期优先）。
    """
    cur = _tt.load(report_dir, file_name)
    if cur is not None:
        return TemplateChoice(cur, TEMPLATE_CURRENT,
                              f"本期 000 Table of Contents 里已有的 {file_name}", report_dir)
    if settings.templateFolder:
        folder = os.path.normpath(settings.templateFolder)
        parts = _tt.load(folder, file_name)
        if parts is not None:
            return TemplateChoice(parts, TEMPLATE_EXPLICIT,
                                  f"指定模板 {os.path.basename(folder)} 的 {file_name}", folder)
    prev = _tt.previous_issue_folder(report_dir)
    if prev:
        parts = _tt.load(prev, file_name)
        if parts is not None:
            return TemplateChoice(parts, TEMPLATE_PREVIOUS,
                                  f"上一期 {os.path.basename(prev)} 的 {file_name}", prev)
    return TemplateChoice(_tt.builtin(file_name), TEMPLATE_BUILTIN,
                          "未找到可继承的模板，改用内置模板（卷期号等仍需手工核对）", "")


def template_source(report_path: str, settings: "TocSettings") -> tuple[str, str]:
    """旧字段保留中文初选来源；说明按两种语言分别预检实际列布局。"""
    d = os.path.dirname(os.path.abspath(report_path))
    names = [name for name, _ in list_articles(report_path)]
    notes = []
    sources = []
    for lang, filename in (("中文", "Chinese Content.tex"), ("英文", "contents.tex")):
        choice = resolve_template(d, settings, filename)
        sources.append(choice.source)
        try:
            _tt.canonicalize_head(choice.parts.head, filename,
                                  is_column=_column_layout(settings, names))
            detail = choice.note
        except _tt.TemplateLayoutError:
            detail = f"{choice.source}版式不兼容，回退内置模板"
        notes.append(f"{lang}：{detail}")
    prefix = "本期 000 Table of Contents 里已有成品。" if TEMPLATE_CURRENT in sources else ""
    return sources[0], prefix + "；".join(notes)


def _column_layout(settings: TocSettings, names: list[str]) -> bool:
    return settings.is_column_enabled and (
        settings.is_album or any(settings.in_toc(name, names) for name in names))


# ── 生成文件 ─────────────────────────────────────────────────────────────

def generate_tex(report_path: str, flag: str, settings: TocSettings,
                 log=lambda _s: None, stamp: str | None = None, *,
                 output_dir: str | None = None,
                 template: TemplateChoice | None = None,
                 issue_dir: str | None = None) -> str | None:
    """生成一份目录 .tex。`flag` 取 `en` 或 `ch`。返回产物路径（失败返回 None）。"""
    is_chinese = flag == "ch"
    label = "中文" if is_chinese else "英文"
    base_name = "Chinese Content" if is_chinese else "contents"
    date_str = stamp or _dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")

    report_dir = issue_dir or os.path.dirname(os.path.abspath(report_path))
    log(f"开始生成{label}目录")

    # B-375：栏目设置不完整（选了专栏/专辑但四项没填全）必须明确拒绝。
    # 从前不完整也算「启用」，英文名空就回退中文名 —— 静默生成一份口径错误的目录。
    settings_error = settings.column_validation_error()
    if settings_error:
        log(f"❌ {settings_error}")
        log(f"{label}目录TeX文件生成失败")
        return None

    try:
        with open(report_path, encoding="utf-8", errors="replace") as fh:
            lines = python_readlines(fh.read())
    except OSError as e:
        log(f"{e}")
        log(f"{label}目录TeX文件生成失败")
        return None

    articles = split_articles(lines)
    # B-375：报告里一篇稿件条目都解析不到（例如误把某篇 .tex / 别的 txt 当报告）时，
    # 绝不能静默产出空目录、更不能覆盖 000 里的成品 —— 明确报错、不写任何文件。
    if not articles:
        log("❌ 这份报告里没有找到任何稿件条目，未生成目录")
        log(f"{label}目录TeX文件生成失败")
        return None
    # B-375 D3：非报告文件也可能靠「起始页码」切出 1 条假条目（例如把某篇 .tex
    # 当报告）。篇名/字段不像报告，或与期目录里的稿件文件夹对不上，一律明确拒绝。
    report_error = _report_entries_validation_error(report_dir, articles)
    if report_error:
        log(f"❌ {report_error}")
        log(f"{label}目录TeX文件生成失败")
        return None
    # 当前报告的全部篇名（专辑「全收」/结果 JSON 的 inToc 判定都以此为准）
    report_names = [name for name, _block in articles]
    settings_error = settings.section_validation_error(report_names)
    if settings_error:
        log(f"❌ {settings_error}")
        log(f"{label}目录TeX文件生成失败")
        return None
    volume, issue, year = parse_issue_info(lines)
    total_issue = _tt.total_issue_number(report_dir) or ""
    # 双月刊：第 N 期 → 2N 月出版（2、4、6、8、10、12 月）
    publish_month = str(int(issue) * 2) if issue.isdigit() else ""

    # ---- 模板（方案 A：继承成品）----
    # 优先级：本期 000 目录里已有的成品 → （显式 templateFolder）→ 上一期 → 内置模板。
    # 解析逻辑单点在 `resolve_template`：界面预览与真正生成必须是同一口径。
    choice = template or resolve_template(report_dir, settings, f"{base_name}.tex")
    parts = choice.parts
    log(f"模板来源：{choice.note}")

    # ---- 头部：填入本期卷期信息，并统一使用 Windows 字体 + 规范列格式 ----
    # B-355 D2/D3：继承模板的列定义是逐期手调负胶，普通期会把作者/页码拉进标题，
    # 且无 X 列时右侧留白；生成前统一改写为规范形，识别不了就告警回退内置模板。
    # 栏目正文版式（与历史成品一致）：只有「当前报告里真的会有条目带栏目标记」时才按
    # 栏目版式排版（窄栏宽 / 断行上限）。专辑全收 ⇒ 恒有标记；专栏看有效命中 ——
    # columnArticles 里全是别的报告的 stale 篇名（有效标记数 0）时正文按普通版式排版，
    # 栏目行仍照旧打印。report_names 与后面构造的 parsed 一一对应（同源于 articles）。
    column_layout = _column_layout(settings, report_names)
    head = _tt.ensure_windows_fontset(_tt.patch_header(
        parts.head,
        volume=volume or "?", issue=issue or "?", year=year or "?",
        total_issue=total_issue or "?", publish_month=publish_month or "?",
        is_chinese=is_chinese))
    try:
        head = _tt.canonicalize_head(head, f"{base_name}.tex", is_column=column_layout)
    except _tt.TemplateLayoutError as exc:
        log(f"⚠️ 继承模板的列定义无法安全规范化（{exc}）：回退内置模板")
        parts = _tt.builtin(f"{base_name}.tex")
        head = _tt.ensure_windows_fontset(_tt.patch_header(
            parts.head,
            volume=volume or "?", issue=issue or "?", year=year or "?",
            total_issue=total_issue or "?", publish_month=publish_month or "?",
            is_chinese=is_chinese))
        try:
            head = _tt.canonicalize_head(head, f"{base_name}.tex", is_column=column_layout)
        except _tt.TemplateLayoutError as exc2:
            log(f"⚠️ 内置模板列定义异常（{exc2}）：保持原样生成，请人工核对")

    # 英文栏目表 18 行标题比版心高约 15.6pt，既有 fit 上限 14.13pt 差约 1.5pt；
    # 0.99 行高把静态差额收回 fit 预算内，仍由 fit 搜索最小压缩量。
    # 普通英文若继承上一期栏目源，移除本工具插入的这行，保持既有行高。
    if not is_chinese:
        head = _tt.ensure_column_row_stretch(head, enabled=column_layout)

    # ---- 栏目块 ----
    column_block = _tt.make_column_block(settings, parts.columnBlock, is_chinese)
    if settings.is_column_enabled:
        # B-375：日志报「带栏目标记」的篇数：专辑 = 全部当前报告；专栏 = 勾选生效数（可 0）
        if settings.is_album:
            count = len(report_names) - len(settings.bookSymposiumArticles)
        else:
            count = sum(1 for name in report_names
                        if settings.in_toc(name, report_names))
        if is_chinese:
            log(f"本期栏目：{settings.chinese_column_title}（{count} 篇）")
        else:
            log(f"本期栏目：{settings.english_column_title}（{count} 篇）")
            if not parts.columnBlock:
                log("⚠️ 继承模板没有栏目块：已按内置形态生成栏目行（默认间距 3mm）")

    # ---- 正文条目 ----
    parsed: list[tuple[str, TocEntry]] = []
    for folder_name, block in articles:
        entry = parse_entry(folder_name, block, inline_titles=True)
        tocmetadata.apply(entry, settings.entryOverrides, legacy=True)
        if entry.titleParseFailed:
            log(f"⚠️ {folder_name}：标题在检查报告里是「None」，"
                "请回「检查tex信息」核对该篇 tex 的标题填写。")
        parsed.append((folder_name, entry))

    # B-355 D4：断行上限按版心/列宽反推（P1：超预算只告警 + 取较小的值），
    # 再跑一遍宽度守卫（负间距指纹、超版心/右侧留白）。
    # B-375：目录永远列出当前报告全部篇目；勾选只决定「是否带栏目标记」
    # （中文 ~~~~ 缩进 / 英文标题和作者都带 ~~~~ / 栏目版式），不删条目。
    toc_entries = parsed

    # B-375R D-P13-01 形态②：真实旧 000 模板可能没有 `\edash`/`\cndash` 定义，
    # 而 convert 会按契约把 ASCII 连接号规范成 `\edash`。只在标题**实际用到**这类
    # 控制序列时才补 `\providecommand` 兜底：不改模板文件，模板已定义则不覆盖，
    # 也不给不涉及的期目录塞无用宏（既有成品快照逐字节不变）。
    needed_macros = {
        name
        for _folder, entry in toc_entries
        for title in (entry.chineseTitle, entry.englishTitle)
        for name in ("edash", "cndash")
        if f"\\{name}" in title
    }
    if needed_macros:
        head = _tt.ensure_toc_macros(head, needed_macros)
    # 旧模板通常只加载 amssymb；保留下来的 text/operatorname 等需要 amsmath。
    # 仅按实际用到的题名补依赖，普通旧目录的模板与冻结快照保持不变。
    if (any(re.search(r'\\(?:text|operatorname|implies)(?![A-Za-z])', title)
            for _, entry in toc_entries for title in (entry.chineseTitle, entry.englishTitle))
            and not re.search(r'\\(?:usepackage|RequirePackage)(?:\[[^\]]*\])?\s*'
                              r'\{[^}]*\bamsmath\b', head)):
        head = head.replace(r'\begin{document}', '\\usepackage{amsmath}\n' + r'\begin{document}', 1)
    wrap_limit = _issue_layout(toc_entries, settings, is_chinese, column_layout, log=log)
    _log_layout_guard(head, toc_entries, settings, is_chinese, column_layout, wrap_limit,
                      log=log, all_report_articles=report_names)

    entries: list[str] = []
    for folder_name, entry in toc_entries:
        # 逐条判定栏目成员：无栏目/专栏未勾选 → 普通条目；专辑/勾选 → 栏目标记
        in_column = settings.is_column_enabled and settings.in_toc(folder_name, report_names)
        entries.append(chinese_entry(entry, in_column, wrap_limit) if is_chinese
                       else english_entry(entry, in_column, wrap_limit))
    body = "\n\n\\vdistance\n\n".join(entries)
    if settings.bookSymposiumArticles:
        first = len(entries) - len(settings.bookSymposiumArticles)
        prefix = "\n\n\\vdistance\n\n".join(entries[:first])
        suffix = "\n\n\\vdistance\n\n".join(entries[first:])
        title = _tt.book_symposium_heading(is_chinese)
        if first and not settings.singlePageToc:
            # 两个不可拆表格之间允许自然分页；标题与书评条目在同一表中。
            spec = _tt.canonical_column_spec(f"{base_name}.tex", is_column=column_layout)
            boundary = ("\n\n\\end{tabularx}\n\\par\\noindent\n"
                        "\\begin{tabularx}{\\textwidth}" + spec + "\n")
        else:
            boundary = "\n\n\\vdistance\n\n" if first else ""
        body = prefix + boundary + title + "\n\n" + suffix

    # ---- 拼装 ----
    result = head
    if not column_block:
        result += "\n\n%中间主体\n\n"
    else:
        result += "\n" + "\n".join(column_block) + "\n\n\n%中间主体\n\n"
    result += body + "\n\n" + parts.tail

    # B-121 B1：时间戳中间 tex 落在期目录隐藏工作目录，不再散乱到期目录根
    # B-375R D-P13-04：期目录/000 不可写时不再是 traceback + rc1，而是
    # TocWriteError → CLI rc2 + 中文原因（零写：失败前不落半成品）。
    work_dir = output_dir if output_dir is not None else toc_work_dir(report_dir)
    try:
        os.makedirs(work_dir, exist_ok=True)
    except OSError as exc:
        raise TocWriteError(_write_error_text(work_dir, exc)) from exc
    out_path = os.path.join(work_dir, f"{base_name}_{date_str}.tex")
    # 原子写 + 旧版备份（UI 方案第 4 件）：目录 .tex 每期都会覆盖上一版，
    # 同事手工调过的版式万一被盖掉，还能从同目录的 `.bak` 捞回来。
    try:
        _fsutil.atomic_write(out_path, result, newline="", log=log)
    except OSError as exc:
        raise TocWriteError(_write_error_text(work_dir, exc)) from exc

    log(f"{label}目录TeX文件已生成")
    log(f"中间文件：{_paths.rel(out_path, report_dir)}"
        "（期目录隐藏工作目录，不散落期目录根）")
    return out_path


def list_articles(report_path: str) -> list[tuple[str, str]]:
    """供界面使用：从检查报告里列出所有文章（名称 + 中文标题），用于栏目勾选。"""
    try:
        with open(report_path, encoding="utf-8", errors="replace") as fh:
            lines = python_readlines(fh.read())
    except OSError:
        return []
    return [(folder, parse_entry(folder, block).chineseTitle)
            for folder, block in split_articles(lines)]


def manual_edits(report_path: str, settings: "TocSettings") -> list[dict[str, str]]:
    r"""结果 JSON 的 `manualEdits`：**只标注、不改行为**的人工手改/源稿占位条目。

    给 P2 允许清单用：GUI 只负责显示，是否放行由人逐条确认（B-226 §11.6）。
    四类 `kind`（schema 冻结）：
      · `title` —— 标题在报告里是「None」/空/源稿占位（如 88 期末篇的「标题」）；
      · `author` —— 作者为空或源稿占位（如「第一作者」）；
      · `wrap` —— 标题由引擎自动断行，断点可能与人工成品不同；
      · `columnHeader` —— 本期开了栏目但继承的模板里没有栏目行（已按兜底形态重建）。
    """
    edits: list[dict[str, str]] = []

    def add(kind: str, article: str, note: str) -> None:
        edits.append({"kind": kind, "article": article, "note": note})

    try:
        with open(report_path, encoding="utf-8", errors="replace") as fh:
            lines = python_readlines(fh.read())
    except OSError:
        return edits
    for folder_name, block in split_articles(lines):
        e = parse_entry(folder_name, block, inline_titles=True)
        tocmetadata.apply(e, settings.entryOverrides, legacy=True)
        if not e.chineseTitle.strip():
            add("title", folder_name,
                "标题在检查报告里为空或「None」—— 请回「检查tex信息」核对该篇 tex 的标题填写")
        elif e.chineseTitle.strip() in _PLACEHOLDER_TITLES:
            add("title", folder_name,
                f"源稿标题是占位「{e.chineseTitle.strip()}」，成品目录需人工写正式标题")
        if not e.chineseAuthors:
            add("author", folder_name,
                "中文作者在检查报告里为空 —— 请回「检查tex信息」核对该篇 tex 的作者填写")
        elif any(_PLACEHOLDER_AUTHOR_RE.match(a) for a in e.chineseAuthors):
            add("author", folder_name, "源稿作者是占位（「第一作者」之类），需人工补正式姓名")
        wrapped = None
        if e.chineseTitle and "——" not in e.chineseTitle:
            wrapped = wrap_title(e.chineseTitle, settings.titleWrapLimit, is_english=False)
        if e.englishTitle:
            wrapped_en = wrap_title(e.englishTitle, settings.titleWrapLimitEN, is_english=True)
            wrapped = wrapped or wrapped_en
        if wrapped:
            add("wrap", folder_name,
                "标题由引擎自动断行，断点可能与人工成品不同（P2 按允许清单逐条确认）")

    if settings.is_column_enabled:
        d = os.path.dirname(os.path.abspath(report_path))
        parts = _tt.load(d, "Chinese Content.tex")
        if parts is None or not parts.columnBlock:
            add("columnHeader", "",
                f"本期栏目「{settings.chinese_column_title}」：继承的模板里没有栏目行，"
                "已按兜底形态重建，请核对栏目名/主持人")
    return edits


def template_source_note(report_path: str, settings: TocSettings) -> str:
    return template_source(report_path, settings)[1]


def run(txt_path: str, settings: TocSettings, log=lambda _s: None,
        stamp: str | None = None) -> list[str]:
    """先英文后中文（与原版 `main.py` 的 `run_tab5` 顺序一致）。返回产物路径列表。"""
    log("运行生成目录的函数")
    outputs: list[str] = []
    for flag in ("en", "ch"):
        out = generate_tex(txt_path, flag, settings, log=log, stamp=stamp)
        if out:
            outputs.append(out)
    return outputs
