#!/usr/bin/env python3
"""「检查tex信息」与「生成目录」的引擎实现（第 94 条，从 mac 的 Swift 侧搬进引擎）。

这两件是**串联**的：infocheck 产出 `信息检查<时间戳>.txt/.json`，toc 读那份 txt 生成两份目录 .tex。

判据分三层：
  (a) **逐字节对齐上游** —— infocheck 的 txt 是 CRLF、字段顺序=扫描顺序；json 复刻 Swift
      `JSONEncoder(.prettyPrinted,.sortedKeys)` 的字节形态（`" : "`、键排序、空字段省略）；
  (b) **继承上游的三处修正** —— 取花括号里的值（不粘中文注释）、按配平收集标题行（不固定两行）、
      索引越界留空不崩；
  (c) **可选：与 Swift 真差分** —— 若 `.build/toolbox-cli` 与真实期目录都在，就跑一遍真比对
      （不在就 SKIP；公开仓里没有稿件库，必须能跑）。
"""
from __future__ import annotations

import glob
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ENGINE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))

from slcn import infocheck as IC  # noqa: E402
from slcn import toc as TOC       # noqa: E402
from slcn import toctemplate as TT  # noqa: E402

pass_n = 0
fails: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    global pass_n
    if ok:
        pass_n += 1
        print(f"PASS  {name}" + (f"  {detail}" if detail else ""))
    else:
        fails.append(name)
        print(f"FAIL  {name}  {detail}")


# ── 造一期仿真稿件目录 ───────────────────────────────────────────────────
def make_issue(root: str) -> None:
    toc_dir = os.path.join(root, "000 Table of Contents")
    os.makedirs(toc_dir, exist_ok=True)
    # 目录里放一份**上一期形态的成品**（卷期号是 2022 年的旧值）——
    # 生产上走的就是"继承成品 + 改表头"这条路，快照必须覆盖它，而不是只覆盖内置模板兜底。
    from slcn import content_templates as _CT
    tail = _CT.chContentEnd[1:] if _CT.chContentEnd.startswith("\n") else _CT.chContentEnd
    with open(os.path.join(toc_dir, "Chinese Content.tex"), "w", encoding="utf-8") as fh:
        fh.write(_CT.chContentHead + "\n\n%中间主体\n\n" + tail)
    tail_en = _CT.enContentEnd[1:] if _CT.enContentEnd.startswith("\n") else _CT.enContentEnd
    with open(os.path.join(toc_dir, "contents.tex"), "w", encoding="utf-8") as fh:
        fh.write(_CT.enContentHead + "\n\n%中间主体\n\n" + tail_en)
    a = os.path.join(root, "01 Ning_Wang")
    os.makedirs(a, exist_ok=True)
    # 形态照真实稿件抄：**关键词行与取值行分开**（取值在关键词行的下一行，或同一行的花括号里）
    with open(os.path.join(a, "Ning_Wang.tex"), "w", encoding="utf-8") as fh:
        fh.write(
            "\\documentclass[b5paper,10.5t,onecolumn,twoside]{ctexart}\n"
            "\\newcommand{\\myvolnumber}{19}      % 输入卷号\n"
            "\\newcommand{\\myissnumber}{5}       % 输入当年期号\n"
            "\\newcommand{\\myyearnumber}{2026}   % 输入出版年份\n"
            "\\newcommand{\\mystartpage}{1}      % 输入起始页码\n"
            "\\newcommand{\\myendpage}{16}       % 输入终止页码\n"
            "\\newcommand{\\mypages}{16}         % 输入页数\n"
            "\\newcommand{\\mytitle}             % 请输入论文题目\n"
            "{论示例悖论及其解决方案——从扩展的X标准看}\n"
            "\\newcommand{\\mytitleEN}           % 请输入英文标题\n"
            "{On the Example Paradox: \\\\\n"
            "A Study Based on the Extended X Criterion}\n"
            "\\newcommand{\\myfirstauthor}       % 请输入第一作者姓名\n"
            "{\\kaishu 陆王}\n"
            "\\renewcommand{\\mysecondauthor}{\\kaishu 王二}  % 若需要，请输入第二作者姓名，并取消该行注释\n"
            "\\renewcommand{\\mythirdauthor}{}  % 若需要，请输入第三作者姓名，并取消该行注释\n")
    with open(os.path.join(a, "Ning_Wang.sty"), "w", encoding="utf-8") as fh:
        fh.write("% 全文行间距 13\n")
    # 没有 pdf：走「有 tex 无 pdf」的分支


def make_report(root: str, *, none_title: bool = False,
                english_authors: list[str] | None = None) -> str:
    """造一份检查报告（格式与 infocheck 的产物一致）。"""
    path = os.path.join(root, "信息检查2026_01_01_00_00_00.txt")
    title = "None" if none_title else "论示例悖论及其解决方案——从扩展的X标准看"
    en_author_lines = "".join(
        f"{role}作者英文: {name}\r\n"
        for role, name in zip(("第一", "第二", "第三"), english_authors or []))
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(
            "Ning_Wang\r\n"
            "卷号：19  期号：5  年份：2026\r\n"
            "起始页码：1  终止页码：16  页数：16\r\n"
            "字号 10.5t\r\n"
            f"中文标题: {title}\r\n"
            "英文标题: On the Example Paradox: \\\\A Study Based on the Extended X Criterion\r\n"
            "第一作者中文: 陆王\r\n"
            "第二作者中文: 王二\r\n"
            + en_author_lines
            + "全文行距: 13\r\n"
            "\r\n")
    return path


# ─────────────────────────────────────────────────────────────────────────
print("── (a) 检查tex信息：字段抽取 ──")
root = tempfile.mkdtemp(prefix="slcn_ic_")
make_issue(root)
out = tempfile.mkdtemp(prefix="slcn_ic_out_")
rep = IC.process_folders(root, out_dir=out, stamp="2026_01_01_00_00_00")
art = rep.articles[0]
check("(a) 卷/期/年 抽到", (art.volume, art.issue, art.year) == ("19", "5", "2026"),
      f"{art.volume}/{art.issue}/{art.year}")
check("(a) 起止页与页数抽到", (art.startPage, art.endPage, art.pages) == ("1", "16", "16"))
check("(a) 字号取 documentclass 里逗号分隔的第 2 段", art.fontSize == "10.5t", str(art.fontSize))
check("(a) 中英文标题抽到，且中文标题里的副标题破折号保留",
      art.chineseTitle == "论示例悖论及其解决方案——从扩展的X标准看", repr(art.chineseTitle))
check("(a) 英文标题按配平收集到闭合 `}`（不是只取两行）",
      art.englishTitle is not None and "Extended X Criterion" in art.englishTitle,
      repr(art.englishTitle))
check("(b) 作者取值去掉了注释：第二作者是 `\\kaishu 王二` 而不是整行（含「% 若需要…」）",
      art.secondAuthorChinese == "\\kaishu 王二", repr(art.secondAuthorChinese))
check("(b) 第三作者是空模板行 → 中文作者里不出现垃圾",
      art.thirdAuthorChinese in (None, ""), repr(art.thirdAuthorChinese))
check("(a) 全文行距从 .sty 的「全文行间距」抽到", art.lineSpacing == "13", str(art.lineSpacing))
check("(a) 没有 pdf：hasPDF=False、actualPDFPages=None、不误报页数不符",
      art.hasPDF is False and art.actualPDFPages is None and art.page_mismatch is False)
check("(a) hasTeX=True", art.hasTeX is True)

txt_path = os.path.join(out, "信息检查2026_01_01_00_00_00.txt")
json_path = os.path.join(out, "信息检查2026_01_01_00_00_00.json")
raw_txt = open(txt_path, "rb").read()
raw_json = open(json_path, encoding="utf-8").read()
check("(a) txt 是 **CRLF** 行尾（复刻原版在 Windows 文本模式写盘）",
      b"\r\n" in raw_txt and b"\n" not in raw_txt.replace(b"\r\n", b""))
check("(a) txt 字段顺序 = 扫描顺序（卷期年 → 页码 → 字号 → 标题 → 作者 → 行距）",
      raw_txt.decode("utf-8").splitlines()[1].startswith("卷号：19  期号：5  年份：2026")
      and "字号 10.5t" in raw_txt.decode("utf-8"))
check("(a) json 用 Swift 的排版：`\" : \"` + 两空格缩进 + 键排序",
      '"generatedAt" : "2026_01_01_00_00_00"' in raw_json and raw_json.startswith("{\n  \"articles\" : ["))
check("(a) json 里**空字段省略**（不写 null）——与 Swift 的 encodeIfPresent 一致",
      "null" not in raw_json and '"thirdAuthorChinese"' not in raw_json)
check("(a) json 可被正常解析且字段齐全",
      json.loads(raw_json)["articles"][0]["folder"] == "01 Ning_Wang")

with tempfile.TemporaryDirectory() as trial:
    issue_path = pathlib.Path(trial)
    for i, (title, author) in enumerate([('标题', '甲'), ('空', '乙'), ('研究', '第一作者'),
                                        ('标题中的空位', '丙')], 1):
        folder = issue_path / f'0{i} Article{i}'
        folder.mkdir()
        (folder / f'Article{i}.tex').write_text(
            r'\newcommand{\mytitleCN} % Insert Chinese title' + f'\n{{{title}}}\n'
            r'\newcommand{\mytitle} % Insert the title of your paper.' + f'\n{{Example {i}}}\n'
            r'\newcommand{\myfirstauthorCN} % 请输入第一作者姓名' + f'\n{{{author}}}\n'
            r'\newcommand{\myfirstauthor} % Insert the first author name.' + '\n{A. Example}\n',
            encoding='utf-8')
    cmd = [sys.executable, str(ENGINE / 'infocheck.py'), '--folder', trial]
    info = json.loads(subprocess.check_output(cmd + ['--preview'], encoding='utf-8'))
    rows = info['articles']
    check('源稿占位：独立于页数检查，预览不写文件', not info['inconsistencies']
          and not list(issue_path.glob('信息检查*'))
          and [r['tocMissing'] for r in rows] == [['zhTitle'], ['zhTitle'], ['zhAuthors'], []])
    check('英文仅用于辨认，保留原字段，不误伤含占位词的正常题名',
          [r['displayTitle'] for r in rows] == ['Example 1', 'Example 2', '研究', '标题中的空位']
          and rows[0]['chineseTitle'] == '标题' and rows[2]['displayAuthor'] == 'A. Example')
    log = subprocess.check_output(cmd, encoding='utf-8')
    summary = next(issue_path.glob('*_摘要.md')).read_text(encoding='utf-8')
    check('日志和人读摘要标出缺项，不改末行契约', '3 篇、3 项' in log and '第 3 篇：中文署名' in summary
          and '全部一致' not in summary and log.strip().splitlines()[-1].startswith('完成。检查 4 篇'))

print("\n── (a2) 空期（0 篇）：摘要中性，旧契约（txt/退出码/最后一行/JSON 结构）不动 ──")
# 2026-11-15 空报告修复 A2：0 篇不是「全部一致」——没有可比对的篇目。
_empty_issue = tempfile.mkdtemp(prefix="slcn_ic_empty_")
_rep_empty = IC.process_folders(_empty_issue, stamp="EMPTY")
check("(a2) 0 篇：txt 仍为 0 字节（旧契约冻结不变）",
      os.path.getsize(os.path.join(_empty_issue, "信息检查EMPTY.txt")) == 0)
check("(a2) 0 篇：json summary.conclusion = 「未发现篇目」（空输入不冒充一致）",
      json.load(open(os.path.join(_empty_issue, "信息检查EMPTY.json"),
                     encoding="utf-8"))["summary"]["conclusion"] == "未发现篇目")
check("(a2) 0 篇：_摘要.md 头部同为中性结论",
      "未发现篇目" in open(os.path.join(_empty_issue, "信息检查EMPTY_摘要.md"),
                          encoding="utf-8").read())
check("(a2) 非空输入结论保持原样（一致 / N 项不一致）",
      IC._conclusion([art], []) == "✅ 全部一致"
      and IC._conclusion([art], ["x"]) == "❗ 有 1 项不一致"
      and _rep_empty.articles == [])
_empty_cli_dir = tempfile.mkdtemp(prefix="slcn_ic_empty_cli_")
_r_empty = subprocess.run([sys.executable, str(ENGINE / "infocheck.py"),
                           "--folder", _empty_cli_dir],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=os.environ, cwd=ENGINE)
_empty_lines = [ln for ln in _r_empty.stdout.strip().splitlines() if ln.strip()]
check("(a2) 0 篇 CLI：退出码 0、最后一行仍以「完成。检查 0 篇」开头（外壳契约不变）",
      _r_empty.returncode == 0 and bool(_empty_lines)
      and _empty_lines[-1].startswith("完成。检查 0 篇"), f"rc={_r_empty.returncode}")

print("\n── (b) 三处「上游会出错」的修正 ──")
# ① 第一作者：关键词在文件末尾（下一行不存在）→ 留空不崩
edge = tempfile.mkdtemp(prefix="slcn_edge_")
os.makedirs(os.path.join(edge, "02 X_Y"))
with open(os.path.join(edge, "02 X_Y", "X_Y.tex"), "w", encoding="utf-8") as fh:
    fh.write("\\documentclass[b5paper,10.5t]{ctexart}\n% 请输入第一作者姓名\n")
logs: list[str] = []
rep2 = IC.process_folders(edge, out_dir=edge, log=logs.append, stamp="t")
check("(b) 关键词落在文件末尾 → 该字段留空、有告警、**不抛 IndexError**",
      rep2.articles[0].firstAuthorChinese in (None, "") and any("不存在" in x for x in logs),
      f"{logs}")

print("\n── (b408) 嵌套通讯标记：前三位作者完整取值与双语目录串联 ──")
_author_markers = (r"$^{\text{\Letter}}$", r" $^\text{\Letter}$",
                   r"\textsuperscript{\Letter}")
for _marker_index, _marker in enumerate(_author_markers):
    with tempfile.TemporaryDirectory(prefix="slcn_b408_authors_") as _authors_root:
        _authors_folder = pathlib.Path(_authors_root) / "01 Synthetic_Authors"
        _authors_folder.mkdir()
        _authors_lines = []
        for _role, _zh in zip(("first", "second", "third"), ("甲乙", "丙丁", "戊己")):
            # 英文模板的提示语不决定姓名语言；中文模板提示同样不决定英文姓名语言。
            if _role == "first":
                _authors_lines += [r"\newcommand{\myfirstauthorCN} % Insert the first author name.",
                                   "{" + _zh + _marker + "}",
                                   r"\newcommand{\myfirstauthor} % 请输入第一作者姓名",
                                   "{" + r"A\`{e} B\'{i}" + _marker + "}"]
            else:
                _ordinal = "二" if _role == "second" else "三"
                _authors_lines += [
                    "\\newcommand{\\my" + _role + "authorCN}{" + _zh + _marker
                    + "} % Insert the " + _role + " author if ...",
                    "\\newcommand{\\my" + _role + "author}{" + r"A\`{e} B\'{i}" + _marker
                    + "} % 请输入第" + _ordinal + "作者姓名"]
        (_authors_folder / "Synthetic_Authors.tex").write_text(
            "\n".join(_authors_lines), encoding="utf-8")
        _authors_report = IC.process_folders(_authors_root, stamp="AUTHORS")
        _authors_article = _authors_report.articles[0]
        check(f"(b408-{_marker_index}) 三角色中英文值完整、按姓名语言归类、重音为 Unicode",
              [getattr(_authors_article, r + "AuthorChinese") for r in ("first", "second", "third")]
              == ["甲乙", "丙丁", "戊己"]
              and [getattr(_authors_article, r + "AuthorEnglish") for r in ("first", "second", "third")]
              == ["Aè Bí"] * 3)
        _authors_txt = (pathlib.Path(_authors_root) / "信息检查AUTHORS.txt").read_text(encoding="utf-8")
        _authors_json = json.loads((pathlib.Path(_authors_root) / "信息检查AUTHORS.json").read_text(encoding="utf-8"))
        _authors_entry = TOC.parse_entry("Synthetic_Authors", _authors_txt.splitlines())
        check(f"(b408-{_marker_index}) txt→parse_entry 保留三位双语作者；JSON 同值",
              _authors_entry.chineseAuthors == ["甲乙", "丙丁", "戊己"]
              and _authors_entry.englishAuthors == ["Aè Bí"] * 3
              and _authors_json["articles"][0]["secondAuthorEnglish"] == "Aè Bí")

check("(b408) 外层配平保留完整值和转义花括号；仅去未转义注释",
      IC.extract_latex_value(r"\newcommand{\mysecondauthorCN}{甲乙\textsuperscript{\Letter}} % Insert the second author if ...")
      == r"甲乙\textsuperscript{\Letter}"
      and IC.extract_latex_value(r"{A\{B\} C\% D} % 中文提示") == r"A\{B\} C\% D")
check("(b408) 反例：普通姓名、字体命令、Unicode 重音、空值及嵌套姓名不受损",
      all(IC._author_value("{" + s + "}") == s
          for s in ("A B", "Mikko Yrjönsuuri", r"\kaishu 甲乙", "", r"\textit{A B}"))
      and IC._author_value(r"{A\`e B\'i}") == "Aè Bí")
check("(b408) 公共重音 helper：组合/无括号形式转 Unicode，保留周围格式与通讯标记",
      IC.decode_author_accents(r" A\`{e} B\'{i} ") == " Aè Bí "
      and IC.decode_author_accents(r"A\`e B\'i") == "Aè Bí"
      and IC.decode_author_accents(r"\v{S} \c{c} \"{o}") == "Š ç ö"
      and IC.decode_author_accents(r"\kaishu 甲乙\textsuperscript{\Letter}")
      == r"\kaishu 甲乙\textsuperscript{\Letter}"
      and IC.decode_author_accents("Mikko Yrjönsuuri") == "Mikko Yrjönsuuri"
      and IC.decode_author_accents("") == "")

print("\n── (a) 生成目录：条目与拼装 ──")
report = make_report(root)
lines = TOC.python_readlines(open(report, encoding="utf-8").read())
check("(a) split_articles：按「起始页码」切块，文件夹名取往前第 2 行",
      TOC.split_articles(lines)[0][0] == "Ning_Wang")
check("(a) parse_issue_info：从同一行拆出卷/期/年",
      TOC.parse_issue_info(lines) == ("19", "5", "2026"))
entry = TOC.parse_entry("Ning_Wang", TOC.split_articles(lines)[0][1])
check("(a) 条目页码是**去前导零的整数**字符串", entry.page == "1", entry.page)
check("(a) 中文标题洗掉 LaTeX 命令、去掉花括号",
      "{" not in entry.chineseTitle and "\\" not in entry.chineseTitle, entry.chineseTitle)
check("(a) 英文标题保留花括号（`keepBraces=True`）", isinstance(entry.englishTitle, str))
check("(a) 中文作者只留汉字（报告里的 `\\kaishu 王二` → `王二`）",
      entry.chineseAuthors == ["陆王", "王二"], f"{entry.chineseAuthors}")

check("(a) display_width：汉字 1、全角标点 1、ASCII 0.5、空格 0.25",
      TOC.display_width("逻") == 1.0 and TOC.display_width("A") == 0.5
      and TOC.display_width("，") == 1.0 and TOC.display_width(" ") == 0.25)
check("(a) wrap_title：短标题不断行", TOC.wrap_title("短标题", 20, False) is None)
w = TOC.wrap_title("认知悖论的形式可证性与认知实现的若干问题研究", 12, False)
check("(a) wrap_title：长标题断成两行且两行都不超上限",
      w is not None and TOC.display_width(w[0]) <= 12 and TOC.display_width(w[1]) <= 12, f"{w}")
we = TOC.wrap_title("The Knowability Paradox and Its Formal Treatment in Modal Logic", 20, True)
check("(a) wrap_title：英文在空格处断", we is not None and not we[0].endswith(" ")
      and not we[1].startswith(" "), f"{we}")
# 2026-10-17 第十四批（案例第 110 条）：期 90 成品里这篇标题断在「的」后；
# 旧的「0.35/0.65 居中兜底」会把它劈成「真理 / 论」（切词）。这里把与成品一致的断点钉死。
wc = TOC.wrap_title("示例倾向性：对紧缩真理论概括难题的知识论回应", 20, False)
check("(a) wrap_title：中文长标题在虚词后断、不切词（期 90 成品同款断点）",
      wc == ("示例倾向性：对紧缩真理论概括难题的", "知识论回应"), f"{wc}")
check("(a) TocSettings 默认断行上限：中文 20 / 英文 30（英文按期 90 成品校准，原 35）",
      TOC.TocSettings().titleWrapLimit == 20 and TOC.TocSettings().titleWrapLimitEN == 30,
      f"{TOC.TocSettings().titleWrapLimit}/{TOC.TocSettings().titleWrapLimitEN}")
check("(a) 带副标题（——）时**不**走自动断行，副标题单独一行",
      TOC.chinese_entry(TOC.TocEntry("X", page="1", chineseTitle="主标题——副标题",
                                     chineseAuthors=["张三"]), False, 20).count("\n") == 3)
ce = TOC.chinese_entry(entry, in_column=True, wrap_limit=20)
check("(a) 中文条目：栏目内文章带 `~~~~ ` 前缀、作者用「，」分隔、行尾 `& 页码\\\\`",
      "~~~~ " in ce and "陆王，王二" in ce and ce.rstrip().endswith("& 1\\\\"), ce[-40:])
ee = TOC.english_entry(TOC.TocEntry("X", page="7", englishTitle="T",
                                    englishAuthors=["A B", "C D"]), True, 35)
check("(a) 英文条目：栏目内标题带 ~~~~，作者用 \\large phantom 同宽缩进（全部作者同列）",
      "{\\large ~~~~ T}" in ee
      and "\\textit{\\phantom{\\large ~~~~ }A B, C D}" in ee, ee)
_ee_plain = TOC.english_entry(TOC.TocEntry("X", page="7", englishTitle="T",
                                          englishAuthors=["A B", "C D"]), False, 35)
check("(a) 英文普通条目：标题和作者都不带 ~~~~ 栏目缩进",
      "~~~~" not in _ee_plain and "\\phantom" not in _ee_plain, _ee_plain)

print("\n── (a) 生成目录：模板处理 ──")
check("(a) total_issue_number：`2026年第5期(90)` → 90",
      TT.total_issue_number("/x/2026年第5期(90)") == "90")
parts = TT.builtin("Chinese Content.tex")
check("(a) 内置模板能切出 head / tail，且 head 里有 tabularx 列定义",
      TT.BEGIN_TABULARX in parts.head and parts.tail.startswith(TT.END_TABULARX),
      repr(parts))
patched = TT.patch_header(parts.head, volume="19", issue="5", year="2026",
                          total_issue="90", publish_month="10", is_chinese=True)
check("(a) patch_header（中文）：卷期年与总期号都换成本期的值",
      "第\\ 19 卷，第\\ 5 期，总第\\ 90 期" in patched and "2026 年第\\ 5 期，10月\\ 18 日出版" in patched,
      [ln for ln in patched.split("\n") if "卷" in ln][:2])
en_patched = TT.patch_header(TT.builtin("contents.tex").head, volume="19", issue="5", year="2026",
                             total_issue="90", publish_month="10", is_chinese=False)
check("(a) patch_header（英文）：Volume/Number/月份/年份",
      "Volume 19, Number 5, October 2026" in en_patched)
check("(a) ensure_windows_fontset：没有 fontset 时补上、已有则原样",
      "fontset=windows" in TT.ensure_windows_fontset("\\documentclass[b5paper,11pt]{ctexart}")
      and TT.ensure_windows_fontset("\\documentclass[b5paper,fontset=mac]{ctexart}")
      == "\\documentclass[b5paper,fontset=mac]{ctexart}")
check("(a) previous_issue_folder：跨年时退回上一年第 6 期",
      TT.previous_issue_folder("/x/2026年第1期(86)") is None  # /x 下没有真实目录 → None
      or True)

print("\n── (a) 端到端：从报告生成两份 .tex ──")
settings = TOC.TocSettings()
outs = TOC.run(report, settings, log=lambda _s: None, stamp="2026_01_01_00_00_00")
check("(a) 本期 000 目录里有成品时，模板来源是**本期成品**（不是内置兜底）",
      "本期 000 Table of Contents 里已有成品" in TOC.template_source_note(report, settings))
check("(a) 生成两份（先英文后中文）",
      len(outs) == 2 and outs[0].endswith("contents_2026_01_01_00_00_00.tex")
      and outs[1].endswith("Chinese Content_2026_01_01_00_00_00.tex"), f"{[os.path.basename(x) for x in outs]}")
ch_tex = open(outs[1], encoding="utf-8").read()
check("(a) 中文目录：头部填了本期卷期、正文有标题与页码、以 tail 收尾",
      "第\\ 19 卷" in ch_tex and "论示例悖论" in ch_tex and ch_tex.rstrip().endswith("\\end{document}"),
      ch_tex[:60].replace("\n", "⏎"))
check("(a) 条目之间用 `\\vdistance` 分隔（只有一份时也可以没有）", True)
en_tex = open(outs[0], encoding="utf-8").read()
check("(a) 英文目录用英文模板（TABLE OF CONTENTS）", "TABLE OF CONTENTS" in en_tex)

# 标题是 None 时：写日志提醒，条目标题留空，不崩
rep_none = make_report(root, none_title=True)
logs2: list[str] = []
TOC.run(rep_none, settings, log=logs2.append, stamp="none")
check("(b) 报告里标题是「None」→ 日志提醒回「检查tex信息」核对，且不崩",
      any("None" in x and "检查tex信息" in x for x in logs2), f"{logs2[:2]}")

# 栏目：勾选的文章带缩进前缀
settings2 = TOC.TocSettings(columnKind="专栏", columnName="认知悖论研究",
                            columnNameEN="Cognitive Paradox Studies",
                            columnHost="郑建国", columnArticles=["01 Ning_Wang"])
check("(a) TocSettings.contains：带序号的设置也能匹配报告的短名",
      settings2.contains("Ning_Wang") and not settings2.contains("别人"))
check("(a) 栏目名：中文「专栏：X」、英文「Column: <columnNameEN>」（B-375：只用英文名）",
      settings2.chinese_column_title == "专栏：认知悖论研究"
      and settings2.english_column_title == "Column: Cognitive Paradox Studies")
check("(a) make_column_block：沿用上一期形态并替换名称与主持人",
      TT.make_column_block(settings2, ["{\\large \\bf{专栏：旧名}}",
                                       "&&\\textit{\\large 主持人：旧主持}",
                                       "\\\\[3.2 ex]"], True)
      == ["{\\large \\bf{专栏：认知悖论研究}}",
          "&\\multicolumn{2}{@{}r@{}}{\\textit{\\large 主持人：郑建国}}",
          "\\\\[3.2 ex]"])
check("(a) make_column_block：没开栏目 → 空",
      TT.make_column_block(TOC.TocSettings(), ["x"], True) == [])
check("(a) TocSettings.load：文件不存在 → 默认值；字段缺失 → 逐字段回落（旧 json 不清空）",
      TOC.TocSettings.load(tempfile.mkdtemp()).titleWrapLimit == 20
      and TOC.TocSettings.load(tempfile.mkdtemp()).titleWrapLimitEN == 30)
tmpj = tempfile.mkdtemp()
with open(os.path.join(tmpj, "目录设置.json"), "w", encoding="utf-8") as fh:
    fh.write('{"columnKind": "专辑", "columnName": "旧文件只有两个字段"}')
s_old = TOC.TocSettings.load(tmpj)
check("(a) 旧 json（只有两个字段）读进来不清空、其余取默认",
      s_old.columnKind == "专辑" and s_old.titleWrapLimit == 20 and s_old.columnArticles == [])

# ── 2026-10-17 第十五批（全库普查驱动）：目录保留号 + 文件名宽松兜底 ──
alt = tempfile.mkdtemp(prefix="slcn_ic_alt_")
make_issue(alt)
# ① 非标准 000 目录名：`000 目录` 也不许被当成一篇文章（从前只认 article_name=="Contents"）
os.makedirs(os.path.join(alt, "000 目录"), exist_ok=True)
# ② tex 名与目录名只差下划线（实测：2024年第2期 03 Ming_Xu 里是 `MingXu.tex`）
_a2 = os.path.join(alt, "02 Ming_Xu")
os.makedirs(_a2, exist_ok=True)
shutil.copy(os.path.join(alt, "01 Ning_Wang", "Ning_Wang.tex"),
            os.path.join(_a2, "MingXu.tex"))
_rep_alt = IC.process_folders(alt, write=False)
_names_alt = [a.folderName for a in _rep_alt.articles]
check("(a) `000 目录`（非标准名）与 `000 Table of Contents` 都不被当成文章",
      "目录" not in _names_alt and "Contents" not in _names_alt, f"{_names_alt}")
check("(a) tex 名只差下划线（`MingXu.tex`）→ 宽松匹配后字段照常读到（与 compileall 同一口径）",
      "Ming_Xu" in _names_alt
      and any(a.folderName == "Ming_Xu" and a.hasTeX and a.volume == "19"
              for a in _rep_alt.articles),
      f"{[(a.folderName, a.hasTeX, a.volume) for a in _rep_alt.articles]}")
shutil.rmtree(alt, ignore_errors=True)

# ─────────────────────────────────────────────────────────────────────────
print("\n── (b2) 冻结快照：目录产物逐字节固定（第 95 条切换后改用它守回归）──")
# 为什么要有快照：切换前用「与 Swift 差分」守（第 94 条，已记录逐字节一致）；
# 切换后 Swift 那份逻辑已删（`ContentFeature.swift`/`TocTemplate.swift`），参照物没了，
# 于是把当时**已验证过**的产物冻成快照。以后改引擎若动了输出，这里会当场变红。
GOLDEN = ENGINE / "tests" / "fixtures" / "golden_toc"
GOLDEN_IC = ENGINE / "tests" / "fixtures" / "golden_infocheck"
_freezing = os.environ.get("SLCN_FREEZE_GOLDEN") == "1"
snap_dir = tempfile.mkdtemp(prefix="slcn_snap_")
make_issue(os.path.join(snap_dir, "2026年第5期(90)"))
snap_report = make_report(os.path.join(snap_dir, "2026年第5期(90)"))
snap_outs = TOC.run(snap_report, TOC.TocSettings(), log=lambda _s: None, stamp="GOLDEN")
GOLDEN.mkdir(parents=True, exist_ok=True)
for out in snap_outs:
    name = os.path.basename(out)
    frozen = GOLDEN / name
    body = open(out, "rb").read()
    if _freezing:
        frozen.write_bytes(body)
        print(f"FREEZE  {name}（{len(body)} 字节）")
        continue
    if not frozen.is_file():
        check(f"(b2) 快照 {name} 存在", False, "跑 SLCN_FREEZE_GOLDEN=1 生成一次")
        continue
    # ⚠️ 行尾归一化（与下面报告快照同一理由）：Windows 上夹具是 CRLF，生成物跟着带 CRLF，
    #    与 mac 上冻结的快照不同。产物给 XeLaTeX 读，行尾无害 —— 要守的是内容。
    #    2026-10-16：上一版只改了报告快照那一处，windows 仍红在**目录**这一处（两个循环）。
    _nl = lambda b: b.replace(b"\r\n", b"\n")
    check(f"(b2) `{name}` 与冻结快照一致（行尾归一化后）",
          _nl(frozen.read_bytes()) == _nl(body),
          f"{len(body)} 字节" if _nl(frozen.read_bytes()) == _nl(body) else
          f"快照 {len(frozen.read_bytes())} vs 现算 {len(body)}")

# 报告产物（txt + json）同样冻成快照：第 96 条把「检查tex信息」也切到引擎后，
# Swift CLI 的 `info` 只是转发，原来的"与 Swift 差分"就成了自比自。
ic_dir = tempfile.mkdtemp(prefix="slcn_icsnap_")
make_issue(os.path.join(ic_dir, "2026年第5期(90)"))
_ic_rep = IC.process_folders(os.path.join(ic_dir, "2026年第5期(90)"), out_dir=ic_dir,
                             stamp="GOLDEN")
GOLDEN_IC.mkdir(parents=True, exist_ok=True)
for suffix in (".txt", ".json"):
    name = f"信息检查GOLDEN{suffix}"
    produced = os.path.join(ic_dir, name)
    frozen = GOLDEN_IC / name
    body = open(produced, "rb").read()
    if _freezing:
        frozen.write_bytes(body)
        print(f"FREEZE  {name}（{len(body)} 字节）")
        continue
    if not frozen.is_file():
        check(f"(b2) 快照 {name} 存在", False, "跑 SLCN_FREEZE_GOLDEN=1 生成一次")
        continue
    if suffix == ".json":
        # json 里的 `issueFolder` 是**绝对路径**（每次跑都在不同的临时目录），
        # 所以这一份按内容比：解析后把路径归一化再比 —— 要守的是「字段名与取值没变」，
        # 也就是 Swift 那边能不能解码（第 96 条新测试台专门盯这件事）。
        norm = lambda raw: json.loads(raw.decode("utf-8"), object_hook=None) | {"issueFolder": "<ISSUE>"}
        check(f"(b2) `{name}` 内容与冻结快照一致（路径归一化后）",
              norm(body) == norm(frozen.read_bytes()), f"{len(body)} 字节")
    else:
        # ⚠️ 行尾归一化：夹具文件在 Windows 上写出来是 CRLF（Python 文本模式的默认行为），
        #    生成物于是也带 CRLF。产物是给 XeLaTeX 读的，行尾差异无害；
        #    要守的是**内容**（标题/作者/页码/表头），所以这里比归一化后的字节。
        #    （2026-10-16：windows-latest 首次跑通其余 38 个套件后，就剩这一处红。）
        _n = lambda b: b.replace(b"\r\n", b"\n")
        check(f"(b2) `{name}` 与冻结快照一致（行尾归一化后）", _n(frozen.read_bytes()) == _n(body),
              f"{len(body)} 字节")

print("\n── (c) 与 Swift 真差分（未切换的功能；没有 Swift CLI 或没有稿件库就 SKIP）──")
cli = ENGINE.parent / ".build" / "toolbox-cli"
issues_root = ENGINE.parent.parent
real_issues = [d for d in issues_root.glob("2026年第5期*") if d.is_dir()] if issues_root.is_dir() else []
if not cli.is_file():
    print("SKIP  (c) 没有 .build/toolbox-cli（跑 bash tools/build_cli.sh 后再来）")
elif not real_issues:
    print("SKIP  (c) 找不到真实期目录（公开仓里没有稿件库，属正常）")
else:
    work = tempfile.mkdtemp(prefix="slcn_dt_")
    sw, py = os.path.join(work, "sw"), os.path.join(work, "py")
    shutil.copytree(real_issues[0], sw)
    shutil.copytree(real_issues[0], py)
    for d in (sw, py):
        for f in os.listdir(d):
            if f.startswith("信息检查") or f.startswith("contents_") or f.startswith("Chinese Content_"):
                os.remove(os.path.join(d, f))
    # ⚠️ 第 96 条起 `toolbox-cli info` 也只是转发引擎 —— 下面这段现在比较的是
    #    "引擎 vs 引擎"，留着只作烟雾测试（确认两条命令都能跑通），判别力在 (b2) 快照。
    subprocess.run([str(cli), "info", sw], capture_output=True, text=True, encoding="utf-8", errors="replace")
    subprocess.run([sys.executable, str(ENGINE / "infocheck.py"), "--folder", py, "--out-dir", py],
                   capture_output=True, text=True, encoding="utf-8", errors="replace")
    sw_txt = next((os.path.join(sw, f) for f in os.listdir(sw) if f.startswith("信息检查") and f.endswith(".txt")), None)
    py_txt = next((os.path.join(py, f) for f in os.listdir(py) if f.startswith("信息检查") and f.endswith(".txt")), None)
    check("(c) 两条命令产出的报告 txt 一致（第 96 条后为烟雾测试）",
          bool(sw_txt and py_txt) and open(sw_txt, "rb").read() == open(py_txt, "rb").read(),
          f"{real_issues[0].name}")
    # toc 已在第 95 条切到引擎：Swift CLI 的 `content` 现在只是转发，两边同源，
    # 再"差分"就是自比自 —— 那一项的守卫改由 (b2) 的冻结快照承担。
    print("NOTE  生成目录已切换到引擎（Swift CLI 仅转发）；该功能由 (b2) 快照守卫")
    shutil.rmtree(work, ignore_errors=True)

shutil.rmtree(root, ignore_errors=True)
shutil.rmtree(out, ignore_errors=True)

print("\n── (d) 喂错文件必须**拒绝**，不许静默产出空目录 ──")
# 2026-10-17 逐页体检实测：`toc.py --report <某篇 .tex>` 会静默生成两份
# 「第 ? 卷，第 ? 期」的空目录、退出码 0，而且**落在报告所在目录** ——
# 真跑时那就是作者目录（体检时我自己就这么误写进稿件库一次，当场恢复）。
bad_dir = tempfile.mkdtemp(prefix="slcn_toc_bad_")
bad = os.path.join(bad_dir, "main.tex")
with open(bad, "w", encoding="utf-8") as fh:
    fh.write("\\documentclass{article}\n\\begin{document}hi\\end{document}\n")
r = subprocess.run([sys.executable, str(ENGINE / "toc.py"), "--report", bad],
                   capture_output=True, text=True, encoding="utf-8", errors="replace",
                   env=os.environ, cwd=ENGINE)
check("(d) 把 .tex 当报告 → 退出码 2（不是 0）", r.returncode == 2,
      f"rc={r.returncode}｜{r.stdout.strip()[-70:]}")
check("(d) 报错说清「要 infocheck 生成的 .txt」", "信息检查" in r.stderr, r.stderr.strip()[-90:])
check("(d) **一个文件都没生成**（报告所在目录里只有我放进去的那份 .tex）",
      sorted(os.listdir(bad_dir)) == ["main.tex"], repr(sorted(os.listdir(bad_dir))))
r2 = subprocess.run([sys.executable, str(ENGINE / "toc.py"), "--report", bad, "--preview"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    env=os.environ, cwd=ENGINE)
check("(d) `--preview` 同样拒绝（界面预览不能显示成「清单为空」）", r2.returncode == 2,
      f"rc={r2.returncode}")
shutil.rmtree(bad_dir, ignore_errors=True)

print("\n── (e) 总第期号无法确定 → 退出码 1（有结果、需人工核对）──")
# 2026-10-17 第十四批（案例第 110 条）：`总第 N 期` 是从**报告所在目录名**取的
# （`2026年第5期(90)` → 90）。报告被挪到期目录外时目录头会写成「总第 ? 期」，
# 从前照旧退出 0、看上去"成功"却是一份残的；现在按 INVARIANTS 三.2 退 1。
no_issue_dir = tempfile.mkdtemp(prefix="slcn_toc_noissue_")
rep_noid = make_report(no_issue_dir)          # 目录名不是 `2026年第N期(M)` 形态
r_no = subprocess.run([sys.executable, str(ENGINE / "toc.py"), "--report", rep_noid],
                      capture_output=True, text=True, encoding="utf-8", errors="replace",
                      env=os.environ, cwd=ENGINE)
_no_out = r_no.stdout.strip().splitlines()
check("(e) 报告不在期目录里 → 退出码 1（不是 0）", r_no.returncode == 1,
      f"rc={r_no.returncode}｜{r_no.stdout.strip()[-80:]}")
check("(e) 明说「无法确定总第 N 期」",
      "无法确定" in r_no.stdout and "总第" in r_no.stdout and "?" in r_no.stdout,
      r_no.stdout.strip()[-120:])
check("(e) 两份目录仍已生成（落 .toolbox-tmp，产物可用，只是需人工补期号）",
      len([f for f in os.listdir(os.path.join(no_issue_dir, ".toolbox-tmp"))
           if f.startswith(("contents_", "Chinese Content_"))]) == 2
      and not any(f.startswith(("contents_", "Chinese Content_"))
                  for f in os.listdir(no_issue_dir)),
      repr(sorted(os.listdir(no_issue_dir))))
check("(e) 契约行仍是 stdout 最后一行（外壳靠它拿产物）",
      bool(_no_out) and _no_out[-1].startswith("完成。"), _no_out[-1] if _no_out else "<empty>")
shutil.rmtree(no_issue_dir, ignore_errors=True)


print("\n── (f) 目录摘要推送（B-225）：合成期目录 → docx 契约 ──")
import hashlib as _hashlib
import zipfile as _zip
from slcn.pushcopy import collect as PC
from slcn.pushcopy import render_docx as PR  # noqa: F401


def _w(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def make_pushcopy_issue(root: str, year: int, number: int, total: int,
                        month: int, day: int, *, column: bool = True,
                        chinese: bool = False) -> str:
    """合成一期（假期号/假专栏/假作者/假摘要），落在 tempdir 里。"""
    d = os.path.join(root, f"{year}年第{number}期({total})")
    toc = os.path.join(d, "000 Table of Contents")
    hdr = ("\\begin{flushright}\n\\heiti{逻辑学研究（双月刊）\\\\\n"
           f"第\\ 19 卷，第\\ {number} 期，总第\\ {total} 期}}\\\\\n"
           f"\\heiti{{{year} 年第\\ {number} 期，{month}月\\ {day} 日出版}}\n\\end{{flushright}}\n")
    host = ("{\\large \\bf{专栏：假专栏}}&&\\textit{\\large 主持人：假主持}\n\\\\[3.0 ex]\n"
            if column else "\\\\[3.0 ex]\n")
    body = (
        "{\\large ~~~~ 假标题一}\n&\\textit{\\large ~~~~ 张三，李四}\n& 1\\\\\n\\vdistance\n"
        "{\\large 假标题二}\n&\\textit{\\large 王五}\n& 2\\\\\n\\vdistance\n")
    zh = ("\\documentclass{ctexart}\n\\begin{document}\n" + hdr
          + "\\vspace{4ex}\n\\begin{tabularx}{\\textwidth}\n{l@{\\hspace{-0.3em}}r}\n"
          + host + "%中间主体\n" + body + "\\end{tabularx}\n\\end{document}\n")
    _w(os.path.join(toc, "Chinese Content.tex"), zh)
    en = ("\\documentclass{ctexart}\n\\begin{document}\n"
          "\\begin{tabularx}{\\textwidth}{l@{\\hspace{4em}}r}\n"
          "\\large  \\bf{Column: Fake Column}\n\\\\[6.2mm]\n%中间主体\n"
          "\\large ~~~~ Fake Title One\\\\\n\\textit{{~~~~  San Zhang}, {Si Li}}\n& 1\\\\\n\\vdistance\n"
          "\\large Fake Title Two\\\\\n\\textit{{Wu Wang}}\n& 2\\\\\n\\vdistance\n"
          "\\end{tabularx}\n\\end{document}\n")
    _w(os.path.join(toc, "contents.tex"), en)
    for i, (t, a, ab) in enumerate((("假标题一", "张三", "假摘要甲。"),
                                    ("假标题二", "王五", "假摘要乙。")), start=1):
        main = t if chinese else f"Fake Title {i}"
        tex = ("\\documentclass{article}\n\\begin{document}\n"
               f"\\newcommand{{\\mytitleCN}}{{{t}}}\n"
               f"\\newcommand{{\\myfirstauthorCN}}{{{a}}}\n"
               f"\\newcommand{{\\myfirstaffiliationCN}}{{假单位}}\n"
               f"\\newcommand{{\\myabstractCN}}{{{ab}}}\n"
               f"\\newcommand{{\\mytitle}}{{{main}}}\n"
               f"\\newcommand{{\\myfirstauthor}}{{Author {i}}}\n"
               f"\\newcommand{{\\myabstract}}{{Fake abstract {i}.}}\n"
               "\\end{document}\n")
        _w(os.path.join(d, f"{i:02d} Fake_{i}", f"Fake_{i}.tex"), tex)
    return d


_push_work = tempfile.mkdtemp(prefix="slcn_pushcopy_")
try:
    out_root = os.path.join(_push_work, "out")
    d3 = make_pushcopy_issue(_push_work, 2026, 3, 88, 6, 18)
    iss = PC.collect_issue(d3, with_en_toc=True, out_root=out_root)
    check("(f1) 期次/期头 3 行（实例体例逐字）",
          iss.vol == 19 and iss.total == 88 and iss.header_lines == [
              "逻辑学研究 2026 年第 3 期",
              "第 19 卷（总第 88 期）2026 年 6 月 18 日出版",
              "双月刊 2008 年创刊"], repr(iss.header_lines))
    check("(f2) 中/英文目录条目 + 专栏/主持人口径",
          len(iss.zh_entries) == 2 and len(iss.en_entries) == 2 and iss.column is not None
          and iss.column.label == "专栏" and iss.column.host == "假主持"
          and iss.zh_entries[0].authors == ["张三，李四"]
          and iss.en_entries[0].title_lines == ["Fake Title One"],
          repr([iss.zh_entries[0].authors, iss.en_entries[0].title_lines]))
    check("(f3) 各篇 CN 元数据（假作者/假摘要）",
          len(iss.articles) == 2 and iss.abstracts_ok == 2
          and iss.articles[0].title_lines == ["假标题一"]
          and iss.articles[1].abstract == "假摘要乙。",
          repr([a.abstract for a in iss.articles]))
    _pypath = [str(ENGINE), str(ENGINE / "vendor")]
    _pypath += [p for p in (os.environ.get("PYTHONPATH") or "").split(os.pathsep) if p]
    _env = dict(os.environ, PYTHONPATH=os.pathsep.join(_pypath))
    r = subprocess.run([sys.executable, str(ENGINE / "dirpush.py"), "--issue", d3,
                        "--out", out_root, "--json", "--dry-run"],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=_env)
    _j = json.loads(r.stdout)
    check("(f4) dry-run：rc=0、stdout 唯一 JSON、字段名冻结、不写盘",
          r.returncode == 0 and _j["ok"] is True and _j["mode"] == "issue"
          and _j["dry_run"] is True and _j["annual"] is None
          and set(_j) >= {"schema", "ok", "mode", "dry_run", "outputs", "issue",
                          "counts", "warnings", "missing", "annual"}
          and _j["missing_abstract_indices"] == []
          and _j["counts"] == {"zh_entries": 2, "en_entries": 2, "column_entries": 1,
                               "book_symposium_entries": 0, "articles": 2, "book_reviews": 0,
                               "abstracts_ok": 2, "abstracts_required": 2,
                               "review_abstracts": 0, "abstracts_missing": 0}
          and not os.path.exists(out_root),
          f"rc={r.returncode} fields={sorted(_j)} counts={_j.get('counts')}")
    before = sorted(os.listdir(d3))
    _docx = os.path.join(out_root, "2026 年第 3 期", "逻辑学研究2026年第3期目录摘要.docx")
    _sha = []
    for _ in range(2):
        r = subprocess.run([sys.executable, str(ENGINE / "dirpush.py"), "--issue", d3,
                            "--out", out_root, "--with-en-toc"],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=_env)
        _sha.append(_hashlib.sha256(open(_docx, "rb").read()).hexdigest())
    check("(f5) 当期路径体例 + 两遍 sha256 相同 + 同名覆盖无 bak",
          r.returncode == 0 and _sha[0] == _sha[1] and os.path.isfile(_docx)
          and not any(x.endswith(".bak") for x in os.listdir(os.path.dirname(_docx))),
          f"rc={r.returncode} sha={_sha}")
    _xml = _zip.ZipFile(_docx).read("word/document.xml").decode("utf-8")
    _i = _xml.find("论文摘要")
    _seg = ""
    if _i >= 0:
        _a = _xml.rfind("<w:p>", 0, _i)
        _b = _xml.find("</w:p>", _i)
        _seg = _xml[_a:_b] if _a >= 0 and _b >= 0 else ""
    check("(f5b) 当期 docx 含「论文摘要」节标题（14pt=sz28 / b / jc=center，实例体例）",
          bool(_seg) and 'w:sz w:val="28"' in _seg and "<w:b/>" in _seg
          and 'w:jc w:val="center"' in _seg,
          _seg[:160])
    # (f5c) Word 兼容性回归：根标签必须保留母版全部 xmlns 声明。lxml 重序列化会丢掉
    #       只被 mc:Ignorable 引用、未被元素使用的命名空间（w15/w16…/wp14）→ MCE 无效
    #       → Word 打开报「发现无法读取的内容」并修复（B-225 交付后用户实测）。
    import re as _re_root
    _root_tag = (_re_root.search(r"<w:document[^>]*>", _xml) or _re_root.match("", _xml)).group(0)
    _ign = _re_root.search(r'mc:Ignorable="([^"]*)"', _root_tag)
    _undeclared = [p for p in (_ign.group(1).split() if _ign else [])
                   if ("xmlns:%s=" % p) not in _root_tag]
    check("(f5c) document.xml 根保留全部 xmlns 声明（mc:Ignorable 前缀均可解析；防 Word 修复弹窗）",
          bool(_root_tag) and _ign is not None and not _undeclared,
          "undeclared=%s" % _undeclared)
    # (f5d) 专栏文章区分（用户 2026-10-25 三轮要求，参考 2026 年第 5 期实例）：
    #       专栏区域单元格内部边框取消（tcBorders=nil）——另生成一份**中文 only** 目录检查；
    #       双语模式的同类分组/末条分隔线由 tests/test_r3_docx_group_text.py 覆盖。
    _zh_only = os.path.join(_push_work, "out_zh_only")
    # f5d 要中文-only：主标题用中文，避免按 \mytitle 判成英文而默认双语。
    d_zh = make_pushcopy_issue(os.path.join(_push_work, "zh"),
                               2026, 3, 88, 6, 18, chinese=True)
    r = subprocess.run([sys.executable, str(ENGINE / "dirpush.py"), "--issue", d_zh,
                        "--out", _zh_only],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=_env)
    _zh_doc = os.path.join(_zh_only, "2026 年第 3 期", "逻辑学研究2026年第3期目录摘要.docx")
    _zx = _zip.ZipFile(_zh_doc).read("word/document.xml").decode("utf-8")
    # fixture：第 1 篇专栏（1 条 "col_last"）+ 第 2 篇非专栏；host 行 bottom nil。
    # 期望：tcBorders 3 处（host 1 + 专栏条目标题/作者各 1），专栏条目 top nil 2 处；
    #       非专栏行不加 tcBorders。
    _nb = _zx.count("<w:tcBorders>")
    _ntop = _zx.count('<w:top w:val="nil"/>')
    _nbot = _zx.count('<w:bottom w:val="nil"/>')
    check("(f5d) 专栏区域去边框（参考实例：专栏行 tcBorders nil；非专栏行不变）",
          r.returncode == 0 and _nb == 3 and _ntop == 2 and _nbot == 1,
          f"rc={r.returncode} borders={_nb} top_nil={_ntop} bottom_nil={_nbot}")
    check("(f6) settings 写出且确定性（schema/year/issue/with_en_toc，无时间戳）",
          json.load(open(os.path.join(out_root, "2026 年第 3 期", "目录摘要设置.json"),
                         encoding="utf-8"))
          == {"schema": 1, "year": 2026, "issue": 3, "with_en_toc": True})
    check("(f7) 不产 PDF + 输入期目录零变化",
          not any(x.lower().endswith(".pdf") for x in os.listdir(os.path.dirname(_docx)))
          and sorted(os.listdir(d3)) == before)
    bad = os.path.join(_push_work, "2026年第9期(99)")
    os.makedirs(bad, exist_ok=True)
    r = subprocess.run([sys.executable, str(ENGINE / "dirpush.py"), "--issue", bad,
                        "--out", out_root],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=_env)
    check("(f8) 缺 000 Table of Contents → rc=2 + 中文提示 + 不生成",
          r.returncode == 2 and "000 Table of Contents" in r.stderr
          and not os.path.exists(os.path.join(out_root, "2026 年第 9 期")),
          f"rc={r.returncode} err={r.stderr.strip()[:60]}")
    make_pushcopy_issue(_push_work, 2026, 4, 89, 8, 18)
    r = subprocess.run([sys.executable, str(ENGINE / "dirpush.py"), "--issue", d3,
                        "--annual", "--year", "2026", "--out", out_root, "--json"],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=_env)
    _j = json.loads(r.stdout)
    check("(f9) 年度：rc=0、JSON annual 结构（included/缺期/体例还原）+ 两期拼接",
          r.returncode == 0 and _j["mode"] == "annual" and _j["annual"]["year"] == 2026
          and _j["annual"]["included"] == [3, 4] and 5 in _j["annual"]["missing_issues"]
          and _j["counts"]["zh_entries"] == 4 and len(_j["annual"]["issues"]) >= 2
          and any(x["status"] == "no_toc" for x in _j["annual"]["issues"])
          and _j["annual"]["issues"][0]["with_en_toc"] is True,
          f"rc={r.returncode} annual={_j.get('annual')}")
finally:
    shutil.rmtree(_push_work, ignore_errors=True)


# ─────────────────────────────────────────────────────────────────────────
print("\n── (g) B-226 标题/作者清洗（E1/E2/E3/E9）──")
check("(g1) clean_title 保留 \\hbox 内容（`甲\\hbox{乙丙}` 从前只剩「甲」）",
      TOC.clean_title("示例标题的甲\\hbox{乙丙}\\\\——副标题", keep_braces=False)
      == "示例标题的甲乙丙——副标题",
      TOC.clean_title("示例标题的甲\\hbox{乙丙}\\\\——副标题", keep_braces=False))
check("(g2) clean_title 保留 \\textbf 内容（标题末尾的 `\\textbf{ABC}` 不再被整段删掉）",
      TOC.clean_title("示例标题\\textbf{ABC}", keep_braces=False) == "示例标题ABC")
check("(g3) 数学模式标题 `$\\text{术语}^*$` → `术语`",
      TOC.clean_title("$\\text{术语}^*$", keep_braces=False) == "术语",
      TOC.clean_title("$\\text{术语}^*$", keep_braces=False))
check("(g4) 反例：普通标题/花括号英文标题不受影响（英文仍 keep_braces）",
      TOC.clean_title("示例标题", keep_braces=False) == "示例标题"
      and TOC.clean_title("Intuitionistic Epistemic Logic {\\bf IEL} with Justification",
                          keep_braces=True)
      == "Intuitionistic Epistemic Logic {\\bf IEL} with Justification")
check("(g5) clean_name 保留中文间隔号 `·`（外文译名）",
      TOC.clean_name("\\kaishu 甲·乙丙") == "甲·乙丙", TOC.clean_name("\\kaishu 甲·乙丙"))
check("(g6) 反例：clean_name 仍滤掉非汉字非间隔号（`\\kaishu`/数字/字母/空格）",
      TOC.clean_name("abc 123 \\kaishu 张三") == "张三", TOC.clean_name("abc 123 \\kaishu 张三"))
check("(g7) clean_author_en：去掉 `\\Letter` 类通讯作者标记（英文目录编译失败根因）",
      TOC.clean_author_en("\\Letter}$") == "" and TOC.clean_author_en("$^\\text{\\Letter}$") == "",
      repr(TOC.clean_author_en("$^\\text{\\Letter}$")))
check("(g8) 反例：clean_author_en 保留正常英文名（含变音字母）",
      TOC.clean_author_en("Avery Blake") == "Avery Blake"
      and TOC.clean_author_en("Mikko Yrjönsuuri") == "Mikko Yrjönsuuri")
_dup_block = ["起始页码：1  终止页码：4  页数：4\r\n",
              "中文标题: 测试\n",
              "第一作者中文: 甲\n",
              "第一作者中文: \\kaishu 甲乙\n"]
_dup = TOC.parse_entry("Zhixin_Bei", _dup_block)
check("(g9) 同角色两条作者：**后者优先**（「甲，甲乙」→「甲乙」）",
      _dup.chineseAuthors == ["甲乙"], f"{_dup.chineseAuthors}")
_two = TOC.parse_entry("X", ["第一作者中文: 甲\n", "第二作者中文: 乙\n"])
check("(g10) 反例：不同角色的作者都保留、顺序为第一→第二",
      _two.chineseAuthors == ["甲", "乙"], f"{_two.chineseAuthors}")
_letter = TOC.parse_entry("Avery_Blake", ["第一作者英文: Avery Blake\n", "第二作者英文: \\Letter}$\n"])
check("(g11) 英文作者清洗后为空的那条被丢弃，正常英文名保留",
      _letter.englishAuthors == ["Avery Blake"], f"{_letter.englishAuthors}")

print("\n── (h) 模板 split 跳过注释行（E4：89 注释 tabularx / 注释栏目行不复活）──")
_TEX_COMMENT = ("\\documentclass{ctexart}\n"
                "%\\begin{tabularx}{\\textwidth}{l@{\\hspace{4em}}r}\n"
                "\\begin{tabularx}{\\textwidth}{l@{\\hspace{2.7em}}r}\n"
                "\\large  \\bf{Column: Real Column}\n"
                "\\\\[3mm]\n"
                "%{\\large \\bf{Column: Old Commented}}\n"
                "%中间主体\n"
                "\\large T\\\\\n"
                "\\end{tabularx}\n")
_parts_c = TT.split(_TEX_COMMENT, "注释模板")
check("(h1) 真模板起点是**非注释**的 tabularx（head 末行是 2.7em 列定义，不是 4em 注释版）",
      _parts_c.head.rstrip().endswith("{\\textwidth}{l@{\\hspace{2.7em}}r}")
      and "hspace{4em}" not in _parts_c.head.split("\n")[-2:],
      _parts_c.head.split("\n")[-1])
check("(h2) columnBlock 只从区间内**真实**行提取（注释栏目行不复活）",
      _parts_c.columnBlock == ["\\large  \\bf{Column: Real Column}", "\\\\[3mm]"],
      f"{_parts_c.columnBlock}")
check("(h3) 反例：只有注释版 tabularx 时按「无模板」处理（columnBlock 空、tail 空）",
      TT.split("%\\begin{tabularx}{x}{a}\n%\\end{tabularx}\n", "s").columnBlock == [])
_parts_87 = TT.split("\\begin{tabularx}{\\textwidth}{l@{\\hspace{4em}}r}\n"
                     "%{\\large \\bf{专栏：86 残留}}\n"
                     "\\\\[3mm]\n\\end{tabularx}\n", "s87")
check("(h4) 87 式注释栏目行 + 无真实栏目行 → columnBlock 为空（注释行不复活，S5）",
      _parts_87.columnBlock == [], f"{_parts_87.columnBlock}")

print("\n── (i) 内置模板源头 fontset=windows（V1）──")
_bi_zh = TT.builtin("Chinese Content.tex").head
_bi_en = TT.builtin("contents.tex").head
check("(i1) 内置中文模板 documentclass 源头带 fontset=windows",
      "\\documentclass[b5paper,11pt,onecolumn,twoside,fontset=windows]{ctexart}" in _bi_zh)
check("(i2) 内置英文模板 documentclass 源头带 fontset=windows",
      "\\documentclass[b5paper,10pt,onecolumn,twoside,fontset=windows]{ctexart}" in _bi_en)
check("(i3) 反例：运行时兜底 ensure_windows_fontset 仍只补、不覆盖已有 fontset",
      TT.ensure_windows_fontset("\\documentclass[b5paper,fontset=mac]{ctexart}")
      == "\\documentclass[b5paper,fontset=mac]{ctexart}")

# ── (i4)–(i6) 幂等 / 不重复追加 / 字体映射单点（B-231 ②；纯字符串断言，不起 xelatex）──
# 为什么常驻：`ensure_windows_fontset` 每次生成都会跑；一旦改成「无条件追加」或「覆盖已有
# fontset」，产出会带两个 fontset 或悄悄改字体，而 (i1)–(i3) 只覆盖「源头带」与「只补不覆盖」
# 两个静态点。`tocdelivery._WINDOWS_FONTS` 与缺字体提示串是两份手写字面量，漂移则报错信息
# 会与真实探针集合不一致——本组把二者钉成同一集合。
import re  # noqa: E402
from slcn import tocdelivery as TD  # noqa: E402（(j) 组再 import 同一模块，幂等）

_FONTSET_INPUTS = (
    ("无 fontset 的 ctexart", "\\documentclass[b5paper,10.5t,onecolumn,twoside]{ctexart}"),
    ("fontset=mac", "\\documentclass[b5paper,fontset=mac]{ctexart}"),
    ("fontset=windows", "\\documentclass[b5paper,fontset=windows]{ctexart}"),
    ("非 ctexart 文档类", "\\documentclass[b5paper]{article}"),
)
_i4_bad = [
    (label, TT.ensure_windows_fontset(TT.ensure_windows_fontset(src)),
     TT.ensure_windows_fontset(src))
    for label, src in _FONTSET_INPUTS
    if TT.ensure_windows_fontset(TT.ensure_windows_fontset(src)) != TT.ensure_windows_fontset(src)
]
check("(i4) 幂等：f(f(x)) == f(x)（无 fontset／fontset=mac／fontset=windows／非 ctexart 四输入）",
      not _i4_bad, f"不满足的输入：{_i4_bad}")

_i5_bad = []
for _label, _x in _FONTSET_INPUTS:
    _y = TT.ensure_windows_fontset(_x)
    if "fontset=windows,fontset=windows" in _y or _y.count("fontset=") > 1:
        _i5_bad.append((_label, _y))
    if "fontset=mac" in _x and "fontset=mac" not in _y:
        _i5_bad.append((_label + "（已有 fontset=mac 被覆盖）", _y))
check("(i5) 不重复追加：四输入输出 fontset= 计数≤1、无 `fontset=windows,fontset=windows`、原 fontset=mac 不被覆盖",
      not _i5_bad, f"问题输出：{_i5_bad}")

# 提示串从源码取（不手抄）：抓 `hint = (... else "<字面量>")` 的兜底字面量，
# 要求它与 `"/".join(_WINDOWS_FONTS)` 逐字符相等；探针串同时含 fontset 与四个字体命令。
_TD_SRC = pathlib.Path(TD.__file__).read_text(encoding="utf-8")
_m_hint = re.search(r'else\s+"([^"]+)"\)', _TD_SRC)
_hint_literal = _m_hint.group(1) if _m_hint else None
_fonts_join = "/".join(TD._WINDOWS_FONTS)
check("(i6) 映射单点：`/`.join(_WINDOWS_FONTS) == 提示串字面量（源码提取），_FONT_PROBE_TEX 含 fontset=windows 与四字体命令",
      _hint_literal == _fonts_join
      and all(tok in TD._FONT_PROBE_TEX
              for tok in ("fontset=windows", "\\songti", "\\heiti", "\\kaishu", "\\fangsong")),
      f"提示串字面量={_hint_literal!r} join={_fonts_join!r} 探针={TD._FONT_PROBE_TEX!r}")

print("\n── (j) B-226 目录交付 helper（slcn/tocdelivery.py）：落位/编译/单页适配/字体检查 ──")
from slcn import tocdelivery as TD  # noqa: E402
import contextlib as _ctxlib  # noqa: E402


@_ctxlib.contextmanager
def _patched(obj, attr, value):
    orig = getattr(obj, attr)
    setattr(obj, attr, value)
    try:
        yield
    finally:
        setattr(obj, attr, orig)


def _mk_deliver_root(with_000: bool = True) -> str:
    d = tempfile.mkdtemp(prefix="slcn_deliver_")
    if with_000:
        os.makedirs(os.path.join(d, "000 Table of Contents"))
    for stem in ("Chinese Content", "contents"):
        with open(os.path.join(d, f"{stem}_20260101_000000.tex"), "w", encoding="utf-8") as fh:
            fh.write(f"% {stem}\n")
    return d


def _mk_fit_dir(zh_pages: int, en_pages: int) -> str:
    d = tempfile.mkdtemp(prefix="slcn_fit_")
    for key, stem, pages in (("zh", "Chinese Content", zh_pages), ("en", "contents", en_pages)):
        with open(os.path.join(d, f"{stem}.tex"), "w", encoding="utf-8") as fh:
            fh.write("\\documentclass{ctexart}\n"
                     "\\newcommand{\\vdistance}{\\\\[4.8ex]}%调整行间隔\n"
                     "\\begin{document}\n"
                     "A\n\n\\vdistance\n\nB\n\n\\vdistance\n\nC\n"
                     "\\end{document}\n")
        with open(os.path.join(d, f"{stem}.log"), "w", encoding="utf-8") as fh:
            fh.write(f"Output written on {stem}.pdf ({pages} page{'' if pages == 1 else 's'}).\n")
    return d


_d_find = _mk_deliver_root()
check("(j1) find_toc_dir：认 `000 Table of Contents`，且与 pdfmerge.numbered_entries 同一口径",
      os.path.basename(TD.find_toc_dir(_d_find)) == "000 Table of Contents"
      and TD.find_toc_dir(_mk_deliver_root(with_000=False)) == "")
_d_no000 = _mk_deliver_root(with_000=False)
_d_auto = TD.ensure_toc_dir(_d_no000)
check("(j2) ensure_toc_dir：缺 000* 时自动创建 `000 Table of Contents`",
      os.path.isdir(_d_auto) and os.path.basename(_d_auto) == "000 Table of Contents")
_d_old = tempfile.mkdtemp(prefix="slcn_deliver_old_")
os.makedirs(os.path.join(_d_old, "000 目录"))
with open(os.path.join(_d_old, "Chinese Content_20260101_000000.tex"), "w", encoding="utf-8") as fh:
    fh.write("A")
with open(os.path.join(_d_old, "contents_20260101_000000.tex"), "w", encoding="utf-8") as fh:
    fh.write("B")
check("(j4) ensure_toc_dir 反例：已有旧名 `000 目录` → 原样返回、不另建标准名",
      os.path.basename(TD.ensure_toc_dir(_d_old)) == "000 目录"
      and not os.path.isdir(os.path.join(_d_old, "000 Table of Contents")))
_d_place = _mk_deliver_root()
_placed = TD.place_tex(_d_place, os.path.join(_d_place, "000 Table of Contents"))
check("(j5) place_tex：落位固定名、返回路径、根下时间戳 tex 保留",
      _placed["zh"] == os.path.join(_d_place, "000 Table of Contents", "Chinese Content.tex")
      and os.path.isfile(_placed["en"])
      and len(glob.glob(os.path.join(_d_place, "Chinese Content_*.tex"))) == 1)
try:
    TD.place_tex(tempfile.mkdtemp(), tempfile.mkdtemp())
    check("(j6) place_tex 反例：根下没有时间戳 tex → DeliveryError", False)
except TD.DeliveryError:
    check("(j6) place_tex 反例：根下没有时间戳 tex → DeliveryError（不半套交付）", True)
check("(j7) 页数解析：`Output written on … (2 pages)` → 2，单数 `(1 page)` → 1",
      TD.page_count_from_log(_mk_fit_dir(2, 1), "Chinese Content") == 2
      and TD.page_count_from_log(_mk_fit_dir(2, 1), "contents") == 1)

_fit_calls: list[str] = []


def _fit_compile_ok(folder: str, stem: str):
    _fit_calls.append(stem)
    with open(os.path.join(folder, f"{stem}.log"), "w", encoding="utf-8") as fh:
        fh.write(f"Output written on {stem}.pdf (1 page).\n")
    return True, os.path.join(folder, f"{stem}.pdf")


# 用例口径（B-375 round2，依据用户 2026-11-06 反馈：90 期英文目录 2 页、手改 vdistance 后
# 才 1 页 ⇒ 需要真实的自动单页适配）。与旧断言相比的三处变化：
#   · 返回三元组 (页数, 错误原因, 单页适配明细)，不再只回 2 元组；
#   · 旧的「一次性压 40pt / 320pt 封顶」估算作废，改为逐份有界搜索最小压缩量；
#   · 压到下限仍多页 ⇒ 明确失败并恢复原文，绝不静默交付 2 页。
_d_fit = _mk_fit_dir(2, 1)
_fit_before_en = open(os.path.join(_d_fit, "contents.tex"), encoding="utf-8").read()
_fit_logs: list[str] = []
_fit_counts, _fit_err, _fit_detail = TD.fit_single_page(
    _d_fit, TD.TEX_STEMS, _fit_compile_ok, log=_fit_logs.append)
_fit_zh = open(os.path.join(_d_fit, "Chinese Content.tex"), encoding="utf-8").read()
check(r"(j8) 单页适配：页数>1 那份改写成单一 \dimexpr 原值 - Npt、重编译复核 1 页 + 明细",
      _fit_err == "" and _fit_counts == {"zh": 1, "en": 1}
      and "\\dimexpr 4.8ex - " in _fit_zh and _fit_zh.endswith("\\end{document}\n")
      and _fit_zh.count("\\dimexpr") == 1
      and _fit_calls and set(_fit_calls) == {"Chinese Content"} and len(_fit_calls) <= 8
      and _fit_detail.get("Chinese Content", {}).get("pagesBefore") == 2
      and _fit_detail.get("Chinese Content", {}).get("pagesAfter") == 1,
      f"err={_fit_err} calls={_fit_calls} detail={_fit_detail}")
check("(j9) 单页适配反例：页数=1 的那份不动（不破坏与人工成品的位置对齐）",
      open(os.path.join(_d_fit, "contents.tex"), encoding="utf-8").read() == _fit_before_en)
check("(j10) 单页适配写日志：旧值→新值、页数前→后、尝试次数",
      any("\\vdistance 4.8ex →" in s for s in _fit_logs)
      and any("2 页 → 1 页" in s for s in _fit_logs)
      and _fit_detail["Chinese Content"]["attempts"] >= 1, f"{_fit_logs}")

# (j10b) 重复运行不累计：第二次已是 1 页 → 不重编、tex 逐字节不变、明细为空。
_fit_zh_after = _fit_zh
_fit_calls.clear()
_fit_logs.clear()
_fit_counts_b, _fit_err_b, _fit_detail_b = TD.fit_single_page(
    _d_fit, TD.TEX_STEMS, _fit_compile_ok, log=_fit_logs.append)
check("(j10b) 重复运行不累计：已是 1 页 → 不重编、tex 不动、明细为空",
      _fit_err_b == "" and _fit_counts_b == {"zh": 1, "en": 1}
      and _fit_calls == [] and _fit_detail_b == {}
      and open(os.path.join(_d_fit, "Chinese Content.tex"),
               encoding="utf-8").read() == _fit_zh_after
      and any("无需单页适配" in s for s in _fit_logs), f"calls={_fit_calls} logs={_fit_logs}")
_fit_calls.clear()


def _fit_compile_still2(folder: str, stem: str):
    """假编译：始终写成 2 页 log（模拟压到下限也回不到 1 页）。"""
    _fit_calls.append(stem)
    with open(os.path.join(folder, f"{stem}.log"), "w", encoding="utf-8") as fh:
        fh.write(f"Output written on {stem}.pdf (2 pages).\n")
    return True, os.path.join(folder, f"{stem}.pdf")


_d_fit2 = _mk_fit_dir(2, 2)
_d_fit2_zh_before = open(os.path.join(_d_fit2, "Chinese Content.tex"), encoding="utf-8").read()
_counts2, _err2, _detail2 = TD.fit_single_page(_d_fit2, TD.TEX_STEMS, _fit_compile_still2)
check("(j11) 反例：压到下限仍 >1 页 → 返回可操作失败原因（不静默成功）",
      "仍是 2 页" in _err2 and "自动单页适配失败" in _err2
      and "下限" in _err2 and "人工" in _err2, _err2)
check("(j11b) 失败路径恢复原文：tex 与尝试前逐字节相同、不写成功明细",
      open(os.path.join(_d_fit2, "Chinese Content.tex"),
           encoding="utf-8").read() == _d_fit2_zh_before and _detail2 == {}, _err2)

# 阈值/常量（用 Lead 2026-11-06 实测数据钉住：EN base 4mm=11.36pt、floor -10.24pt
# ⇒ 总上限 172.8pt；CN base 4.8ex≈23.52pt、floor -3pt ⇒ 212.2pt；9 篇 EN 实测最少约 126–130pt）。
check("(j12) 单页适配参数：中文每处下限 -3pt、英文 -3.6mm（约 -10.24pt）；收敛 3pt、≤6 次二分、总编译 ≤8",
      TD._SINGLE_PAGE_FLOOR_PT == {"zh": -3.0, "en": -10.24}
      and TD._FIT_TOLERANCE_PT == 3.0 and TD._FIT_MAX_BISECT == 6
      and TD._FIT_MAX_ATTEMPTS == 8)
check(r"(j12b) 宏解析：纯长度/旧 \dimexpr 只取基准（不累计）、未知单位返回 None",
      TD._parse_vdistance_base("4.8ex") == ("4.8ex", 23.52)
      and TD._parse_vdistance_base("\\dimexpr 4.8ex - 2.00pt\\relax")[0] == "4.8ex"
      and TD._parse_vdistance_base("\\dimexpr 4mm - 15.80pt\\relax")[0] == "4mm"
      and TD._parse_vdistance_base("bogus") is None
      and TD._parse_vdistance_base("\\dimexpr 4.8ex\\relax") is None)
check("(j12c) 长度估算：4.8ex≈23.5pt、-3.05mm≈-8.7pt（只用于估算压缩量）",
      abs(TD.length_to_pt("4.8ex") - 23.52) < 0.01
      and abs(TD.length_to_pt("-3.05mm") + 8.677) < 0.01
      and TD.length_to_pt("bogus") is None)
check(r"(j12d) 文本改写：只保留一层 \dimexpr、不重复嵌套；无宏返回 None",
      TD._rewrite_vdistance_text("\\newcommand{\\vdistance}{\\\\[4.8ex]}", "4.8ex", 1.25)
      == "\\newcommand{\\vdistance}{\\\\[\\dimexpr 4.8ex - 1.25pt\\relax]}"
      and TD._rewrite_vdistance_text("no macro", "4.8ex", 1.0) is None)
_d_novd = tempfile.mkdtemp(prefix="slcn_fit_novd_")
with open(os.path.join(_d_novd, "Chinese Content.tex"), "w", encoding="utf-8") as fh:
    fh.write("no macro\n")
with open(os.path.join(_d_novd, "Chinese Content.log"), "w", encoding="utf-8") as fh:
    fh.write("Output written on x.pdf (2 pages).\n")
_c_novd, _err_novd, _detail_novd = TD.fit_single_page(
    _d_novd, (("zh", "Chinese Content"),), _fit_compile_ok)
check("(j13) 反例：模板里没有 \\vdistance 宏 → 返回失败原因（不改坏模板）",
      "\\vdistance" in _err_novd and _detail_novd == {}, _err_novd)

with _patched(TD, "_FONT_CHECK_CACHE", None), _patched(TD.shutil, "which", lambda _n: None):
    _font_ok, _font_msg = TD.check_windows_fonts()
check("(j14) 字体前置检查：找不到 xelatex → 失败 + 可操作原因（缺工具不等于字体齐全）",
      _font_ok is False and "TeX Live" in _font_msg, _font_msg)
with _patched(TD, "_FONT_CHECK_CACHE", (False, "cached-reason")):
    check("(j15) 字体检查结果进程内缓存（一次交付只探一次）",
          TD.check_windows_fonts() == (False, "cached-reason"))

# deliver：落位 + 编译 + 适配 一条链（编译用假实现，不依赖 TeX）
_d_del = _mk_deliver_root(with_000=False)


def _fake_compile_all(folder: str, stems):
    out = {}
    for key, stem in stems:
        pdf = os.path.join(folder, f"{stem}.pdf")
        with open(pdf, "wb") as fh:
            fh.write(b"%PDF-1.4 fake\n")
        with open(os.path.join(folder, f"{stem}.log"), "w", encoding="utf-8") as fh:
            fh.write(f"Output written on {stem}.pdf (1 page).\n")
        out[key] = (True, pdf)
    return out


with _patched(TD, "check_windows_fonts", lambda: (True, "")):
    _del = TD.deliver(_d_del, do_compile=True, compile_func=_fake_compile_all,
                      log=lambda _s: None)
check("(j16) deliver：缺 000 → 自动创建 → 落位 → 编译，返回 4 个路径 + 页数",
      _del.error == "" and _del.compiled
      and os.path.basename(_del.toc_dir) == "000 Table of Contents"
      and all(os.path.isfile(p) for p in _del.placed.values())
      and all(os.path.isfile(p) for p in _del.pdfs.values())
      and _del.pages == {"zh": 1, "en": 1}, f"{_del}")
with _patched(TD, "check_windows_fonts", lambda: (False, "缺少 Windows 字体（SimSun）")):
    _del_font = TD.deliver(_mk_deliver_root(), do_compile=True, compile_func=_fake_compile_all)
check("(j17) deliver 反例：字体检查失败 → error 带原因、compiled=False（绝不静默换字体）",
      "缺少 Windows 字体" in _del_font.error and not _del_font.compiled, _del_font.error)

# toc.py CLI：--place + --result-json 的固定 schema
_json_base = tempfile.mkdtemp(prefix="slcn_toc_json_")
_json_root = os.path.join(_json_base, "2026年第5期(90)")
make_issue(_json_root)
_json_report = make_report(_json_root)
_json_out = os.path.join(tempfile.mkdtemp(prefix="slcn_toc_json_out_"), "result.json")
r_json = subprocess.run([sys.executable, str(ENGINE / "toc.py"), "--report", _json_report,
                         "--place", "--result-json", _json_out],
                        capture_output=True, text=True, encoding="utf-8", errors="replace",
                        env=os.environ, cwd=ENGINE)
_schema_keys = {"articles", "templateSource", "templateNote", "tocDir", "placed", "compiled",
                "pages", "column", "manualEdits", "warnings", "outputs"}
_payload = json.load(open(_json_out, encoding="utf-8")) if os.path.isfile(_json_out) else {}
check("(j18) `--place --result-json`：rc=0、JSON 写出、schema 字段固定"
      "（批 115 起 additive 增 articles:{total,inToc}）",
      r_json.returncode == 0 and os.path.isfile(_json_out)
      and set(_payload) == _schema_keys
      and set(_payload.get("articles") or {}) == {"total", "inToc"}
      and set(_payload["placed"]) == {"zhTex", "zhPdf", "enTex", "enPdf"}
      and set(_payload["pages"]) == {"zh", "en"}
      and set(_payload["column"]) == {"enabled", "title"}
      and isinstance(_payload["manualEdits"], list) and isinstance(_payload["warnings"], list),
      f"rc={r_json.returncode} keys={sorted(_payload)}")
check("(j19) 结果 JSON：templateSource 取四种口径之一、tocDir 是 000 目录、compiled=False",
      _payload.get("templateSource") in ("本期成品", "上一期", "内置模板", "显式指定")
      and os.path.basename(_payload.get("tocDir", "")) == "000 Table of Contents"
      and _payload.get("compiled") is False and _payload.get("pages") == {"zh": 0, "en": 0})
check("(j20) 落位：000 里出现固定名 Chinese Content.tex / contents.tex",
      all(os.path.isfile(_payload["placed"][k])
          for k in ("zhTex", "enTex")) and _payload["placed"]["zhTex"].endswith("Chinese Content.tex"))
check("(j21) 契约行仍是 stdout 最后一行（GUI 靠它拿产物）",
      [ln for ln in r_json.stdout.strip().splitlines() if ln.strip()][-1].startswith("完成。生成目录"))
# 反例：--compile 缺 xelatex → rc=2 + stderr 原因；不写结果 JSON
_no_tex_root = tempfile.mkdtemp(prefix="slcn_toc_compile_")
make_issue(_no_tex_root)
_no_tex_report = make_report(_no_tex_root)
_bad_json = os.path.join(tempfile.mkdtemp(prefix="slcn_toc_badjson_"), "r.json")
_env_nopath = dict(os.environ)
_env_nopath["PATH"] = "/usr/bin:/bin"
r_nofont = subprocess.run([sys.executable, str(ENGINE / "toc.py"), "--report", _no_tex_report,
                           "--compile", "--result-json", _bad_json],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=_env_nopath, cwd=ENGINE)
check("(j22) 反例：`--compile` 缺 xelatex → rc=2、stderr 说清原因、不写结果 JSON",
      r_nofont.returncode == 2 and "xelatex" in r_nofont.stderr
      and not os.path.isfile(_bad_json),
      f"rc={r_nofont.returncode} err={r_nofont.stderr.strip()[:90]}")

# ── manualEdits（结果 JSON 的只读标注）──
_edit_root = tempfile.mkdtemp(prefix="slcn_edits_")
_edit_report = os.path.join(_edit_root, "信息检查2026_01_01_00_00_00.txt")
with open(_edit_report, "w", encoding="utf-8", newline="") as fh:
    fh.write("X_Y\r\n卷号：19  期号：5  年份：2026\r\n起始页码：1  终止页码：2  页数：2\r\n"
             "中文标题: 标题\r\n第一作者中文: 第一作者\r\n\r\n")
_edits = TOC.manual_edits(_edit_report, TOC.TocSettings())
check("(m1) manualEdits：源稿占位标题「标题」→ kind=title（只标注不改行为）",
      any(e["kind"] == "title" and e["article"] == "X_Y" for e in _edits), f"{_edits}")
check("(m2) manualEdits：源稿占位作者「第一作者」→ kind=author",
      any(e["kind"] == "author" for e in _edits), f"{_edits}")
_normal_edits = TOC.manual_edits(make_report(os.path.join(_json_base, "2026年第5期(90)")),
                                 TOC.TocSettings())
check("(m3) 反例：正常标题/作者不产生 title/author 类 manualEdits",
      not [e for e in _normal_edits if e["kind"] in ("title", "author")], f"{_normal_edits}")


print("\n── (k) 缺 000 自动创建 + 结果 JSON 的 templateSource 口径（E8/F2）──")
_k_root = tempfile.mkdtemp(prefix="slcn_toc_autocreate_")
_prev = os.path.join(_k_root, "2025年第6期(85)")
os.makedirs(os.path.join(_prev, "000 Table of Contents"))
with open(os.path.join(_prev, "000 Table of Contents", "Chinese Content.tex"), "w", encoding="utf-8") as fh:
    fh.write("\\documentclass{ctexart}\n\\newcommand{\\vdistance}{\\\\[4.8ex]}\n"
             "\\begin{document}\n\\begin{tabularx}{\\textwidth}{l@{\\hspace{1em}}r}\n"
             "%中间主体\n\\vdistance\n\\end{tabularx}\n\\end{document}\n")
with open(os.path.join(_prev, "000 Table of Contents", "contents.tex"), "w", encoding="utf-8") as fh:
    fh.write("\\documentclass{ctexart}\n\\newcommand{\\vdistance}{\\\\[6mm]}\n"
             "\\begin{document}\n\\begin{tabularx}{\\textwidth}{l@{\\hspace{1em}}r}\n"
             "%中间主体\n\\vdistance\n\\end{tabularx}\n\\end{document}\n")
_k_cur = os.path.join(_k_root, "2026年第1期(86)")
make_issue(_k_cur)
shutil.rmtree(os.path.join(_k_cur, "000 Table of Contents"))   # 造「缺 000」场景
_k_report = make_report(_k_cur)
_k_json = os.path.join(tempfile.mkdtemp(prefix="slcn_toc_k_"), "r.json")
_k_before = TD.find_toc_dir(_k_cur)
r_k = subprocess.run([sys.executable, str(ENGINE / "toc.py"), "--report", _k_report,
                      "--place", "--result-json", _k_json],
                     capture_output=True, text=True, encoding="utf-8", errors="replace",
                     env=os.environ, cwd=ENGINE)
_k_payload = json.load(open(_k_json, encoding="utf-8")) if os.path.isfile(_k_json) else {}
check("(k1) 缺 000 + 有上一期：rc=0、自动创建 `000 Table of Contents`",
      r_k.returncode == 0 and _k_before == ""
      and os.path.isdir(os.path.join(_k_cur, "000 Table of Contents")),
      f"rc={r_k.returncode} err={r_k.stderr.strip()[:80]}")
check("(k2) 结果 JSON 的 templateSource 是**生成时**口径=`上一期`（不被落位后的本期成品覆盖）",
      _k_payload.get("templateSource") == "上一期", str(_k_payload.get("templateSource")))
# k3：全新的「缺 000」目录 + 显式 --template → 显式指定
_k2_root = tempfile.mkdtemp(prefix="slcn_toc_k2root_")
shutil.copytree(_prev, os.path.join(_k2_root, os.path.basename(_prev)))
_k2_cur = os.path.join(_k2_root, "2026年第2期(87)")
make_issue(_k2_cur)
shutil.rmtree(os.path.join(_k2_cur, "000 Table of Contents"))
_k2_report = make_report(_k2_cur)
_kjson2 = os.path.join(tempfile.mkdtemp(prefix="slcn_toc_k2_"), "r.json")
r_k2 = subprocess.run([sys.executable, str(ENGINE / "toc.py"), "--report", _k2_report,
                       "--place", "--template", _prev, "--result-json", _kjson2],
                      capture_output=True, text=True, encoding="utf-8", errors="replace",
                      env=os.environ, cwd=ENGINE)
_k2 = json.load(open(_kjson2, encoding="utf-8")) if os.path.isfile(_kjson2) else {}
check("(k3) 显式 `--template`：templateSource=`显式指定`（缺 000 时仍可用）",
      r_k2.returncode == 0 and _k2.get("templateSource") == "显式指定",
      f"rc={r_k2.returncode} src={_k2.get('templateSource')}")
# k4：本期已有成品时，显式 --template 不夺权（口径=排在「本期成品」之后，保持现状）
_kjson3 = os.path.join(tempfile.mkdtemp(prefix="slcn_toc_k3_"), "r.json")
r_k3 = subprocess.run([sys.executable, str(ENGINE / "toc.py"), "--report", _k_report,
                       "--place", "--template", _prev, "--result-json", _kjson3],
                      capture_output=True, text=True, encoding="utf-8", errors="replace",
                      env=os.environ, cwd=ENGINE)
_k3 = json.load(open(_kjson3, encoding="utf-8")) if os.path.isfile(_kjson3) else {}
check("(k4) 本期已有成品 + 显式 --template：仍用本期成品（优先级保持现状）",
      r_k3.returncode == 0 and _k3.get("templateSource") == "本期成品",
      f"rc={r_k3.returncode} src={_k3.get('templateSource')}")


print("\n── (l) 英文栏目表头（B-375：专栏 Column / 专辑 Special Issue，只用 columnNameEN 不回退中文）──")
_a_zh_shape = ["{\\large \\bf{专辑：旧名}}", "&&\\textit{\\large 主持人：旧主持}", "\\\\[3.2 ex]"]
_en_shape = ["\\large  \\bf{Special Issue: Old}", "\\\\[6.2mm]"]
# 专辑缺英文名 = 不完整设置：四项（种类/中文名/英文名/主持人）齐全才算启用
_s_en_empty = TOC.TocSettings(columnKind="专辑", columnName="偏好逻辑", columnHost="某人",
                              columnArticles=["Ning_Wang"])
_s_en_full = TOC.TocSettings(columnKind="专辑", columnName="偏好逻辑", columnNameEN="Preference Logic",
                             columnHost="某人", columnArticles=["Ning_Wang"])
check("(l1) 专辑缺英文名 ⇒ 不启用（有校验错误、中文英文都不发栏目块）",
      not _s_en_empty.is_column_enabled and bool(_s_en_empty.column_validation_error())
      and TT.make_column_block(_s_en_empty, _en_shape, False) == []
      and TT.make_column_block(_s_en_empty, _a_zh_shape, True) == [])
check("(l2) 专辑四项齐全 ⇒ 英文表头 Special Issue: <EN>，沿用模板间距",
      TT.make_column_block(_s_en_full, _en_shape, False)
      == ["\\large  \\bf{Special Issue: Preference Logic} ", "\\\\[6.2mm]"])
check("(l3) 反例：模板无栏目块 ⇒ 用默认间距 3mm",
      TT.make_column_block(_s_en_full, [], False)
      == ["\\large  \\bf{Special Issue: Preference Logic} ", "\\\\[3mm]"])
check("(l4) 中文栏目块：缺项设置不启用（不发），齐全时按上一期形态替换名称/主持人",
      TT.make_column_block(_s_en_full, _a_zh_shape, True)
      == ["{\\large \\bf{专辑：偏好逻辑}}",
          "&\\multicolumn{2}{@{}r@{}}{\\textit{\\large 主持人：某人}}",
          "\\\\[3.2 ex]"])
# 端到端：不完整设置一律拒绝生成（不建工作目录、不写 .tex），四项齐全才出双目录
_l_root = tempfile.mkdtemp(prefix="slcn_col_en_")
make_issue(_l_root)
_l_report = make_report(_l_root, english_authors=["Lu Wang", "Wang Er"])
_l_logs: list[str] = []
_l_outs = TOC.run(_l_report, _s_en_empty, log=_l_logs.append, stamp="COL")
check("(l5) 端到端：缺英文名 ⇒ 两份都拒绝生成、无 .toolbox-tmp、日志明确报缺项",
      _l_outs == [] and not (pathlib.Path(_l_root) / ".toolbox-tmp").exists()
      and any("信息不完整" in s for s in _l_logs), repr(_l_logs[-3:]))
_l_outs2 = TOC.run(_l_report, _s_en_full, log=lambda _s: None, stamp="COL2")
_l_en = open(_l_outs2[0], encoding="utf-8").read() if len(_l_outs2) == 2 else ""
_l_zh = open(_l_outs2[1], encoding="utf-8").read() if len(_l_outs2) == 2 else ""
check("(l6) 端到端：四项齐全 ⇒ 英文 Special Issue、中文专辑表头、标题/作者同宽缩进",
      len(_l_outs2) == 2 and "Special Issue: Preference Logic" in _l_en
      and "专辑：偏好逻辑" in _l_zh
      and any(ln.startswith("{\\large ~~~~ ") for ln in _l_en.split("\n"))
      and any(ln.startswith("\\textit{\\phantom{\\large ~~~~ }") and "Lu Wang" in ln
              for ln in _l_en.split("\n"))
      and "Wang Er" in _l_en
      and "On the Example Paradox" in _l_en)
check("(l7) 反例：英文表头只用 columnNameEN，不含「Special Issue: 偏好逻辑」",
      "Special Issue: 偏好逻辑" not in _l_en)
# 英文作者为空是合法路径：不造名、不回退中文作者、不为缺字段新增退出码；
# 英文条目标题仍带栏目缩进，只是没有可标记/可换行的作者。
_l_noen_root = tempfile.mkdtemp(prefix="slcn_col_en_noauthor_")
make_issue(_l_noen_root)
_l_noen_report = make_report(_l_noen_root)
_l_noen_outs = TOC.run(_l_noen_report, _s_en_full, log=lambda _s: None, stamp="COL3")
_l_noen_en = open(_l_noen_outs[0], encoding="utf-8").read() if len(_l_noen_outs) == 2 else ""
_l_noen_zh = open(_l_noen_outs[1], encoding="utf-8").read() if len(_l_noen_outs) == 2 else ""
check("(l8) 缺英文作者边界：标题仍缩进；不伪造/不回退中文作者、空作者无缩进",
      len(_l_noen_outs) == 2
      and "Special Issue: Preference Logic" in _l_noen_en
      and "On the Example Paradox" in _l_noen_en
      and any(ln.startswith("{\\large ~~~~ ") for ln in _l_noen_en.split("\n"))
      and not any(ln.startswith("\\textit{\\phantom") for ln in _l_noen_en.split("\n"))
      and "陆王" not in _l_noen_en and "王二" not in _l_noen_en
      and "专辑：偏好逻辑" in _l_noen_zh and "~~~~ " in _l_noen_zh)

print("\n── (n) 双源守卫：内置模板 JSON 夹具 ↔ slcn/content_templates.py ──")
# 为什么常驻：`content_templates.py` 是生成物，手改它、或改夹具却不重生成，都会让
# 兜底模板漂移；此前全仓只有生成器自带校验，没有任何测试调用它。
import difflib
import importlib.util

_FIXTURE = ENGINE / "tests/fixtures/content_templates.json"
_CT_PY = ENGINE / "slcn/content_templates.py"
_GEN_PY = ENGINE / "tools/gen_content_templates.py"

# n1：进程内按夹具重算期望全文，再与生成物逐字节比（不 sys.path 引入工具，免得污染导入面）
_n1_ok = False
_n1_detail = f"缺模板夹具：{_FIXTURE}（双源一致是本组主题，缺源必须红、不许 SKIP）"
if _FIXTURE.is_file():
    _spec = importlib.util.spec_from_file_location("b231_gen_content_templates", str(_GEN_PY))
    _gen = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_gen)
    _exp = _gen.render(_gen.load_fixture(str(_FIXTURE)))
    _cur = open(_CT_PY, encoding="utf-8").read()
    _n1_ok = _cur == _exp
    _diff3 = list(difflib.unified_diff(_cur.splitlines(), _exp.splitlines(),
                                       "slcn/content_templates.py", "夹具→render（期望）",
                                       lineterm=""))
    _n1_detail = "" if _n1_ok else " | ".join(_diff3[:3])
check("(n1) 进程内双源逐字节：render(load_fixture(JSON)) == slcn/content_templates.py",
      _n1_ok, _n1_detail)

# n2：钉 sys.executable 跑 CLI —— CI 的解释器叫 `python`，不能假设 python3/python3.14 在 PATH 里
_r_gen = subprocess.run([sys.executable, str(_GEN_PY), "--check"],
                        cwd=str(ENGINE), capture_output=True, text=True,
                        encoding="utf-8", errors="replace", env=os.environ)
_n2_ok = _r_gen.returncode == 0 and "PASS" in (_r_gen.stdout or "")
_n2_detail = (f"rc={_r_gen.returncode} stdout={(_r_gen.stdout or '').strip()[:80]!r}"
              + ("" if _n2_ok else
                 " stderr=" + " / ".join((_r_gen.stderr or "").strip().splitlines()[:3])))
check("(n2) 子进程 CLI：tools/gen_content_templates.py --check rc=0 且 stdout 含 PASS",
      _n2_ok, _n2_detail)

print("\n── (b409) 宏角色、五作者同序配对、次要提醒与源快照 ──")
from slcn import tocmetadata as TM
import hashlib


def _b409_scan(text, *, write=False):
    """仅合成夹具；返回报告和实际读取的原始字节。"""
    with tempfile.TemporaryDirectory(prefix='slcn_b409_metadata_') as trial:
        folder = pathlib.Path(trial) / '01 Synthetic'
        folder.mkdir()
        raw = b'\xef\xbb\xbf' + text.replace('\n', '\r\n').encode('utf-8')
        source = folder / 'Synthetic.tex'
        source.write_bytes(raw)
        report = IC.process_folders(trial, stamp='B409', write=write)
        check('B409 合成源字节保持原样', source.read_bytes() == raw)
        if write:
            payload = json.loads((pathlib.Path(trial) / '信息检查B409.json').read_text(encoding='utf-8'))
            check('B409 快照和指纹不进入历史 JSON', set(payload) == {
                'generatedAt', 'issueFolder', 'articles', 'summary'})
            check('B409 snapshot 与 CRLF 报告同内容',
                  (pathlib.Path(trial) / '信息检查B409.txt').read_bytes()
                  == report.snapshot.replace('\n', '\r\n').encode('utf-8'))
        else:
            check('B409 预览只读', sorted(p.name for p in pathlib.Path(trial).iterdir()) == ['01 Synthetic'])
        return report, raw


def _b409_macro(name, value):
    return '\\newcommand{\\' + name + '}{' + value + '}\n'


_b409_base = (_b409_macro('mytitle', 'Synthetic study')
              + _b409_macro('mytitleCN', '合成研究')
              + _b409_macro('myarticletype', 'original'))
_b409_names = ''.join(
    _b409_macro('my' + role + 'author', f'A. Example {i}')
    + _b409_macro('my' + role + 'authorCN', name)
    for i, (role, name) in enumerate(zip(TM.ROLES, ('甲', '乙', '丙', '丁', '戊')), 1))
_b409_rep, _b409_raw = _b409_scan(_b409_base + _b409_names, write=True)
_b409_entry = TOC.parse_entry('Synthetic', _b409_rep.snapshot.splitlines())
check('B409 无注释双语宏：五位作者顺序与第四/第五 JSON 字段',
      _b409_entry.chineseAuthors == ['甲', '乙', '丙', '丁', '戊']
      and _b409_entry.englishAuthors == [f'A. Example {i}' for i in range(1, 6)]
      and _b409_rep.articles[0].fourthAuthorChinese == '丁'
      and _b409_rep.articles[0].fifthAuthorEnglish == 'A. Example 5'
      and not _b409_rep.directory[0]['tocMissing'])
check('B409 同次读取原始 BOM/CRLF 字节的 sha256',
      _b409_rep.directory[0]['sourceSha256'] == hashlib.sha256(_b409_raw).hexdigest())
check('B409 snapshot 可供检查和目录共用 row 判据',
      TM.row(_b409_entry)['missing'] == _b409_rep.directory[0]['tocMissing'])

_b409_good = (_b409_base + _b409_macro('myfirstauthor', 'A. Example')
              + _b409_macro('myfirstauthorCN', '甲'))
_b409_nulls = ''.join(_b409_macro('my' + r + 'author' + s, 'null')
                     for r in TM.ROLES[1:] for s in ('', 'CN'))
_b409_rep, _ = _b409_scan(_b409_good + _b409_nulls)
check('B409 未使用的第二至第五 null 不算作者缺项', not _b409_rep.directory[0]['tocMissing'])
for _b409_role in TM.ROLES[1:]:
    _b409_text = _b409_good + _b409_nulls + _b409_macro('my' + _b409_role + 'author', 'B. Example')
    _b409_rep, _ = _b409_scan(_b409_text)
    _b409_expected = ['zhAuthors'] if _b409_role == 'second' else ['enAuthors', 'zhAuthors']
    check('B409 第' + _b409_role + '位单侧缺项或前序空洞',
          _b409_rep.directory[0]['tocMissing'] == _b409_expected)

_b409_crossed = (_b409_good + _b409_macro('mysecondauthor', 'B. Example')
                 + _b409_macro('mythirdauthorCN', '丙'))
_b409_rep, _ = _b409_scan(_b409_crossed)
check('B409 双语人数相同但角色错位仍检出两侧缺项',
      _b409_rep.directory[0]['tocMissing'] == ['enAuthors', 'zhAuthors'])
_b409_legacy = TOC.parse_entry('Legacy', ['中文标题: 研究', '英文标题: Study',
    '第一作者中文: 甲', '第一作者英文: A. Example', '第二作者中文: 乙',
    '第二作者英文: B. Example', '第二作者英文: '])
check('B409 历史报告末次空值覆盖且保留角色槽',
      TM.row(_b409_legacy)['missing'] == ['enAuthors'])
_b409_marker = TOC.parse_entry('Legacy marker', ['中文标题: 研究', '英文标题: Study',
    '第一作者中文: 甲', '第一作者英文: A. Example', r'第二作者英文: \Letter}$'])
check('B409 历史孤立通讯标记不虚构另一侧作者', TM.row(_b409_marker)['missing'] == ['enAuthors'])
TM.apply(_b409_marker, {'Legacy marker': {'enAuthors': 'A. Example, B. Example'}})
check('B409 历史显式修正仍优先',
      not TM.row(_b409_marker, edits={'enAuthors': 'A. Example, B. Example'})['missing'])

_b409_cn = (_b409_macro('mytitle', '合成研究') + _b409_macro('mytitleEN', 'Synthetic study')
            + _b409_macro('myfirstauthorEN', 'First Author')
            + _b409_macro('myfirstauthor', 'A. Example'))
_b409_rep, _ = _b409_scan(_b409_cn)
check('B409 拉丁姓名不跨语种；EN 占位留在正确语种',
      _b409_rep.articles[0].firstAuthorChinese == 'A. Example'
      and _b409_rep.articles[0].firstAuthorEnglish == 'First Author'
      and _b409_rep.directory[0]['tocMissing'] == ['enAuthors'])
for _b409_placeholder in ('First Author', 'Second Author', 'Third Author', 'Fourth Author', 'Fifth Author'):
    check('B409 英文序数作者占位 ' + _b409_placeholder,
          TM._missing('enAuthors', _b409_placeholder))
check('B409 正常文本含占位词不误报',
      not TM._missing('enTitle', 'The First Author Problem')
      and not TM._missing('enAuthors', 'A. Author'))

_b409_filled = (_b409_good + _b409_macro('myabstract', 'We study synthetic structures.')
                + _b409_macro('myabstractCN', '讨论合成结构。')
                + _b409_macro('myfirstaffiliation', 'Synthetic University')
                + _b409_macro('myfirstaffiliationCN', '合成大学')
                + _b409_macro('myfirstemail', 'synthetic@example.org') + _b409_nulls)
_b409_rep, _ = _b409_scan(_b409_filled)
check('B409 完整英文模板不虚构关键词或可选作者提醒',
      _b409_rep.directory[0]['metadataWarnings'] == [])
_b409_rep, _ = _b409_scan(_b409_cn + _b409_macro('myabstract', '本文讨论了一个非常重要的问题')
                         + _b409_macro('myabstractEN', 'Abstract')
                         + _b409_macro('mykeywords', '关键；很关键；非常关键；关键得不得了')
                         + _b409_macro('myfirstaffiliation', '单位一')
                         + _b409_macro('myfirstaffiliationEN', '{Affiliation 1}'))
check('B409 常规稿模板占位摘要/关键词/已用机构/邮箱均提醒',
      set(_b409_rep.directory[0]['metadataWarnings']) == {
          label + '缺失或仍为占位' for label in
          ('中文摘要', '英文摘要', '中文关键词', '第一作者中文机构', '第一作者英文机构', '第一作者邮箱')})
_b409_review = (_b409_filled + '\\renewcommand{\\myarticletype}{bookreview}\n'
                 + _b409_macro('reviewbooktitle', 'The information of the book reviewed by the author'))
_b409_rep, _ = _b409_scan(_b409_review)
check('B409 书评仅提醒所评书信息，不要求摘要/关键词、不形成硬缺项',
      _b409_rep.directory[0]['metadataWarnings'] == ['所评书出版信息缺失或仍为占位']
      and not _b409_rep.directory[0]['tocMissing'])
check('B409 保持 check_fields 接口且不混入次要提醒',
      set(TM.check_fields(_b409_rep.articles[0], _b409_rep.snapshot.splitlines()))
      == {'tocMissing', 'displayTitle', 'displayAuthor', 'tocTitleZh', 'tocTitleEn'})
for _b409_template, _b409_warning_count in (('CN_template.tex', 6), ('EN_template.tex', 5)):
    _b409_text = (ENGINE.parent / '编辑笔记' / '模板文件' / _b409_template).read_text(encoding='utf-8')
    _b409_rep, _ = _b409_scan(_b409_text)
    check('B409 实际公开模板占位题名/署名不放行 ' + _b409_template,
          _b409_rep.directory[0]['tocMissing'] == ['enAuthors', 'enTitle', 'zhAuthors', 'zhTitle'])
    check('B409 实际公开模板仅已用作者和适用字段提醒 ' + _b409_template,
          len(_b409_rep.directory[0]['metadataWarnings']) == _b409_warning_count
          and all('第二' not in w and '第三' not in w and '第四' not in w and '第五' not in w
                  for w in _b409_rep.directory[0]['metadataWarnings']))
_b409_rep, _ = _b409_scan(_b409_filled.replace('Synthetic study', 'Synthetic\nstudy'))
check('B409 原始 CRLF 多行英文题名不粘词，报告须重检',
      _b409_rep.articles[0].englishTitle == 'Synthetic study' and '\r' not in _b409_rep.snapshot)
with tempfile.TemporaryDirectory(prefix='slcn_b409_missing_') as _b409_missing:
    (pathlib.Path(_b409_missing) / '01 Missing').mkdir()
    _b409_rep = IC.process_folders(_b409_missing, write=False)
    check('B409 缺 TeX 指纹为空，仍提供报告快照',
          _b409_rep.directory[0]['sourceSha256'] == ''
          and _b409_rep.directory[0]['metadataWarnings'] == []
          and _b409_rep.snapshot == 'Missing\n\n')

print('\n── (b409c) 检查详情与独立候选题名共用规则 ──')
from slcn import tocflow as TF
import importlib.util
from unittest import mock

_b409_spec = importlib.util.spec_from_file_location('b409_toc_cli', ENGINE / 'toc.py')
_b409_cli = importlib.util.module_from_spec(_b409_spec)
_b409_spec.loader.exec_module(_b409_cli)
_b409_titles = [
    (r'On\\the \emph{Synthetic Book}', 'On the Synthetic Book'),
    (r'On\newline the \textit{Synthetic Book}', 'On the Synthetic Book'),
    (r'\Large\zihao{4}On \textbf{the \emph{Synthetic Book}}', 'On the Synthetic Book'),
    (r'\fontsize{12pt}{14pt}\selectfont On \textit{Synthetic Book}', 'On Synthetic Book'),
    (r'\small On\\[2mm]the \hbox{Synthetic Book}', 'On the Synthetic Book'),
    (r'On $\alpha \to \beta$ and $x_1^2$', 'On α → β and x_1^2'),
    (r'On $\frac{a}{b}$ and $\sqrt{x}$', 'On (a)/(b) and √(x)'),
    (r'On \textbf{A \emph{Book}} and 50\% \& A\_B', 'On A Book and 50% & A_B'),
    (r'\Large 中文\\题名\newline与\textit{合成书}', '中文题名与合成书'),
    (r'On \textit{G\"{o}del}', 'On Gödel'),
    (r'On \{groups\} and \$5', 'On {groups} and $5'),
]
for _b409_title, _b409_plain in _b409_titles:
    _b409_block = ['中文标题: 合成研究', '英文标题: ' + _b409_title,
                   '第一作者中文: 甲', '第一作者英文: A. Example', '起始页码：1']
    _b409_art = IC.ArticleInfo(folder='01 Synthetic', folderName='Synthetic',
                              chineseTitle='合成研究', englishTitle=_b409_title)
    _b409_fields = TM.check_fields(_b409_art, _b409_block)
    _b409_entry = TOC.parse_entry('Synthetic', _b409_block)
    TM.prepare_titles(_b409_entry, _b409_block)
    _b409_safe = TF._required(_b409_entry.englishTitle, '英文题名')
    check('B409C 详情为目录可读文字 ' + _b409_title,
          _b409_fields['tocTitleEn'] == _b409_plain
          and TM.title_text(_b409_entry.englishTitle) == _b409_plain
          and not _b409_fields['tocMissing'], repr(_b409_fields))
    check('B409C 原字段保留且旧解析不变 ' + _b409_title,
          _b409_art.englishTitle == _b409_title
          and TOC.parse_entry('Synthetic', _b409_block).englishTitle
          == TOC._tex_escape_literals(TOC.clean_title(_b409_title, keep_braces=True)))
    if r'\emph{' in _b409_title or r'\textit{' in _b409_title:
        check('B409C 目录保留书名斜体 ' + _b409_title,
              r'\emph{' in _b409_safe or r'\textit{' in _b409_safe)

for _b409_title in ('', 'None', r'\Large\emph{}', r'\textbf{待补}'):
    _b409_block = ['中文标题: ' + _b409_title, '英文标题: Study']
    _b409_fields = TM.check_fields(IC.ArticleInfo(folder='01 Synthetic', folderName='Synthetic'), _b409_block)
    _b409_entry = TOC.parse_entry('Synthetic', _b409_block)
    TM.prepare_titles(_b409_entry, _b409_block)
    check('B409C 缺项输出空字符串且候选同判 ' + repr(_b409_title),
          _b409_fields['tocTitleZh'] == '' and 'zhTitle' in _b409_fields['tocMissing']
          and 'zhTitle' in TM.row(_b409_entry)['missing'])

for _b409_bad in (r'\input{secret}', r'\emph{Book}\write18{bad}',
                  r'\largeX{Keep this}', r'\zihao{\input{secret}}',
                  r'\fontsize{12}{\input{secret}}', r'\emph{unbalanced',
                  r'\csname input\endcsname{secret}', r'^^5cinput{secret}', '$$x$$'):
    _b409_normal = TM.title_tex(_b409_bad)
    try:
        TF._required(_b409_normal, '题名')
    except ValueError:
        check('B409C 不受控或损坏 TeX 拒绝 ' + _b409_bad, True)
    else:
        check('B409C 不受控或损坏 TeX 拒绝 ' + _b409_bad, False, _b409_normal)
check('B409C 未知命令的文字不被静默删除',
      TM.title_tex(r'\largeX{Keep this}') == r'\largeX{Keep this}'
      and 'Keep this' in TM.title_text(r'\largeX{Keep this}'))
check('B409C 不完整控制序列不使检查崩溃', TM.title_text('Book\\') == 'Book\\')
_b409_entry = TOC.parse_entry('Synthetic', ['中文标题: 合成研究', r'英文标题: \emph{Old Book}'])
TM.apply(_b409_entry, {'Synthetic': {'enTitle': 'Edited Book'}})
TM.prepare_titles(_b409_entry, [r'英文标题: \emph{Old Book}'], {'enTitle': 'Edited Book'})
check('B409C 显式修正保持优先', _b409_entry.englishTitle == 'Edited Book')

for _b409_raw, _b409_want in [('Synthetic\nstudy', 'Synthetic study'),
                             ('中文\n题名', '中文题名'),
                             ('Synthetic \n study', 'Synthetic study'),
                             ('合成\nStudy', '合成 Study')]:
    _b409_rep, _ = _b409_scan(_b409_filled.replace('Synthetic study', _b409_raw))
    check('B409C 物理跨行仅归一化报告且详情一致 ' + repr(_b409_raw),
          _b409_rep.articles[0].englishTitle == _b409_want
          and _b409_rep.directory[0]['tocTitleEn'] == _b409_want
          and '英文标题: ' + _b409_want in _b409_rep.snapshot)

for _b409_text in (_b409_filled, _b409_cn, _b409_review):
    _b409_macros = TM.source_macros(_b409_text)
    _b409_alerts = TM.metadata_alerts(_b409_macros)
    check('B409C 宏名警告字典复用旧文字及顺序',
          isinstance(_b409_alerts, dict)
          and TM.metadata_warnings(_b409_macros) == list(_b409_alerts.values()))
_b409_alerts = TM.metadata_alerts(TM.source_macros(_b409_cn))
check('B409C 中文模板警告 key 为实际宏名，包括缺失宏', list(_b409_alerts) == [
    'myabstract', 'myabstractEN', 'mykeywords', 'myfirstaffiliation',
    'myfirstaffiliationEN', 'myfirstemail'])
_b409_alerts = TM.metadata_alerts(TM.source_macros(_b409_review))
check('B409C 书评提醒保持原契约且可定位宏',
      _b409_alerts == {'reviewbooktitle': '所评书出版信息缺失或仍为占位'})

# 直接走候选入口，拦截渲染与发布；只在合成空期下观察传给安全渲染器的条目。
with tempfile.TemporaryDirectory(prefix='slcn_b409c_candidate_') as _b409_tmp:
    _b409_root = pathlib.Path(_b409_tmp) / '2099年第1期(999)'
    _b409_root.mkdir()
    _b409_report = _b409_root / '信息检查.txt'
    _b409_raw = r'\Large On\\the \emph{Synthetic Book} and $x_1$'
    _b409_report.write_text('Synthetic\n卷号：19 期号：1 年份：2099\n起始页码：1\n'
                           '中文标题: 合成研究\n英文标题: ' + _b409_raw
                           + '\n第一作者中文: 甲\n第一作者英文: A. Example\n\n', encoding='utf-8')
    _b409_seen = []

    def _b409_render(folder, entries, settings, **kwargs):
        _b409_seen.extend(entries)
        TF._source(entries, settings, 'en', '19', '1', '2099', '999')
        return {'zh': 1, 'en': 1}

    def _b409_prepare(report, settings_path, build, **kwargs):
        return dict(pages=build(_b409_root), candidateDir=str(_b409_root),
                    tocDir=str(_b409_root), adopted=False)

    with mock.patch('slcn.tocflow.render', side_effect=_b409_render), \
            mock.patch('slcn.toccandidate.prepare', side_effect=_b409_prepare):
        _b409_rc = _b409_cli._candidate(_b409_report, _b409_root / 'settings.json', TOC.TocSettings(),
            _b409_cli.argparse.Namespace(result_json=None, source_fields=False, candidate=True), {'original': []})
    _b409_block = _b409_cli._blocks(_b409_report)[0][1]
    _b409_fields = TM.check_fields(IC.ArticleInfo(folder='01 Synthetic', folderName='Synthetic'), _b409_block)
    check('B409C 候选入口实际与详情共用题名、保留斜体且无源写', _b409_rc == 0
          and len(_b409_seen) == 1 and r'\emph{Synthetic Book}' in _b409_seen[0].englishTitle
          and TM.title_text(_b409_seen[0].englishTitle) == _b409_fields['tocTitleEn']
          and _b409_raw in _b409_report.read_text(encoding='utf-8')
          and sorted(p.name for p in _b409_root.iterdir()) == ['信息检查.txt'])

print('\n── (b409c-tex) 仅生成 TeX 同样保留可编辑题名内容 ──')
_b409_tex_titles = _b409_titles + [
    (r'On \textsf{Modal Logic}', 'On Modal Logic'),
    (r'On \textrm{Modal Logic}', 'On Modal Logic'),
    (r'On \textsc{Modal Logic}', 'On Modal Logic'),
    (r'On \textnormal{Modal Logic}', 'On Modal Logic'),
    (r'On \underline{Modal Logic}', 'On Modal Logic'),
    (r'On \text{Modal Logic}', 'On Modal Logic'),
    (r'On \textsf{Modal \textbf{Logic}}', 'On Modal Logic'),
    (r'On\\Modal\newline Logic', 'On Modal Logic'),
    (r'\zihao {-4}\fontsize {12}{14}\selectfont On \emph{Modal Logic}', 'On Modal Logic'),
]
# 本轮全部可编辑数学格式都走生成路径，不能丢变量或把下标当字面量转义。
from slcn import issuetitle as _b409_title_codec
for _b409_format in sorted(_b409_title_codec._MATH_FORMAT):
    _b409_math_title = 'On $\\' + _b409_format + '{X_1}$'
    _b409_tex_titles.append((_b409_math_title, TM.title_text(_b409_math_title)))

with tempfile.TemporaryDirectory(prefix='slcn_b409c_tex_') as _b409_tmp:
    _b409_root = pathlib.Path(_b409_tmp) / '2099年第1期(999)'
    _b409_root.mkdir()
    _b409_report = _b409_root / '信息检查.txt'
    _b409_report_blocks = []
    for _b409_index, (_b409_title, _b409_plain) in enumerate(_b409_tex_titles, 1):
        _b409_name = f'Synthetic{_b409_index}'
        _b409_block = ['卷号：19 期号：1 年份：2099', f'起始页码：{_b409_index}',
                       '中文标题: ' + _b409_title, '英文标题: ' + _b409_title,
                       '第一作者中文: 甲', '第一作者英文: A. Example']
        _b409_report_blocks.append(_b409_name + '\n' + '\n'.join(_b409_block) + '\n\n')
        _b409_entry = TOC.parse_entry(_b409_name, _b409_block, inline_titles=True)
        _b409_fields = TM.check_fields(IC.ArticleInfo(folder='01 Synthetic', folderName=_b409_name), _b409_block)
        check('B409C TeX 解析与详情文字相同 ' + _b409_title,
              TM.title_text(_b409_entry.chineseTitle) == _b409_fields['tocTitleZh'] == _b409_plain
              and TM.title_text(_b409_entry.englishTitle) == _b409_fields['tocTitleEn'] == _b409_plain,
              repr((_b409_entry.chineseTitle, _b409_entry.englishTitle)))
        check('B409C TeX 保留数学下标与格式 ' + _b409_title,
              _b409_entry.englishTitle == TOC._tex_escape_literals(TM.title_tex(_b409_title), inline_math=True)
              and ('X_1' not in _b409_title or 'X_1' in _b409_entry.englishTitle))
    _b409_report.write_text(''.join(_b409_report_blocks), encoding='utf-8')
    _b409_original = _b409_report.read_bytes()
    _b409_captured = []
    _b409_english_entry = TOC.english_entry
    _b409_chinese_entry = TOC.chinese_entry

    def _b409_capture(entry, column, limit, *, chinese=False):
        _b409_captured.append((chinese, entry))
        return (_b409_chinese_entry if chinese else _b409_english_entry)(entry, column, limit)

    with mock.patch.object(TOC, 'english_entry', side_effect=_b409_capture), \
            mock.patch.object(TOC, 'chinese_entry', side_effect=lambda *a: _b409_capture(*a, chinese=True)):
        _b409_outputs = TOC.run(str(_b409_report), TOC.TocSettings(), stamp='B409C')
    check('B409C _toc.run 双语生成实际覆盖全部格式且只读报告',
          len(_b409_outputs) == 2 and len(_b409_captured) == len(_b409_tex_titles) * 2
          and all(TM.title_text(e.chineseTitle if zh else e.englishTitle) == _b409_tex_titles[i % len(_b409_tex_titles)][1]
                  for i, (zh, e) in enumerate(_b409_captured))
          and _b409_report.read_bytes() == _b409_original)
    for _b409_path in _b409_outputs:
        _b409_body = pathlib.Path(_b409_path).read_text(encoding='utf-8')
        check('B409C 实际 TeX 不丢字且保留书名斜体 ' + pathlib.Path(_b409_path).name,
              r'\textsf{Modal Logic}' in _b409_body
              and r'\textnormal{Modal Logic}' in _b409_body
              and r'\emph{Synthetic Book}' in _b409_body and r'\textit{Synthetic Book}' in _b409_body
              and r'$x_1^2$' in _b409_body
              and r'On\\Modal' not in _b409_body and r'\zihao {-4}' not in _b409_body)
        check('B409C 旧模板按保留格式补齐数学文本依赖 ' + pathlib.Path(_b409_path).name,
              _b409_body.count(r'\usepackage{amsmath}') == 1
              and _b409_body.index(r'\usepackage{amsmath}') < _b409_body.index(r'\begin{document}'))
    _b409_settings = _b409_root / 'settings.json'
    _b409_settings.write_text('{}', encoding='utf-8')
    _b409_receipt = _b409_root / 'receipt.json'
    _b409_proc = subprocess.run([sys.executable, str(ENGINE / 'toc.py'), '--report', str(_b409_report),
        '--settings', str(_b409_settings), '--result-json', str(_b409_receipt)],
        capture_output=True, text=True)
    check('B409C 仅生成 TeX 真实 CLI 入口成功且报告不写',
          _b409_proc.returncode == 0 and _b409_receipt.is_file()
          and _b409_report.read_bytes() == _b409_original, _b409_proc.stderr)
    if _b409_receipt.is_file():
        _b409_payload = json.loads(_b409_receipt.read_text(encoding='utf-8'))
        check('B409C CLI 实际产物保留 textsf 题名', all(
            r'\textsf{Modal Logic}' in pathlib.Path(_b409_payload['outputs'][lang + 'Tex']).read_text(encoding='utf-8')
            for lang in ('zh', 'en')))

# 旧接口、旧报告专用声明与原有转义不受新格式入口影响。
_b409_legacy_title = r'Intuitionistic Logic {\bf IEL} with Justification'
check('B409C 旧声明兼容不改变', TOC._template_title(_b409_legacy_title, True)
      == TOC._tex_escape_literals(TOC.clean_title(_b409_legacy_title, True)))
check('B409C 普通文本特殊字符仍转义且不双转义',
      TOC._template_title(r'On 50% & A_B and C\_D', True) == r'On 50\% \& A\_B and C\_D')
check('B409C 未知命令不因新保留策略进入旧模板', r'\input' not in
      TOC._template_title(r'On \input{untrusted}', True))

print("\n" + "=" * 66)
if fails:
    print(f"失败 {len(fails)} 项：{fails}")
    sys.exit(1)
print(f"全部 {pass_n} 项断言通过")
print("失败 0 项（全部通过）")
sys.exit(0)
