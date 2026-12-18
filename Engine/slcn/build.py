"""装配器：把「旧模板稿的元数据 + 新稿的正文 + 新版模板骨架」合成一份初排稿。"""

from __future__ import annotations

from .naming import normalize_english_author
import hashlib
import inspect
import io
import os
import re
import shutil
from dataclasses import dataclass, field

from . import paths as P
from . import preamble as PRE
from . import rules as R
from . import templates as T
from . import bibitem_convert
from .latex import (
    copy_referenced_graphics,
    count_active_inputs,
    editorial_slots,
    escape_metadata_value,
    expand_inputs,
    find_all_macros,
    insert_body,
    join_slot_text,
    live_field_value,
    parse_macros,
    replace_macro_value,
    set_field,
)
from .sources import extract_bibkeys_from_body, extract_body_text

HYPERREF_ANCHOR = r"\usepackage[pdfborder=0,CJKbookmarks=true]{hyperref}"

# ── P02R｜R01/R02（2026-11-11，D-P13-02/D-P13-03）：产物自洽的两道写前闸门 ──
# ① 模板里硬编码着 `\addbibresource{reference.bib}`；源稿一条参考文献都没有时
#    产物目录里不会生成 reference.bib，这条声明就悬空 → `cleantemp --mode daily`
#    预检直接 rc2「引用缺失」，整条清理链被一篇文章卡死（D-P13-02）。
#    所以：生成时没有 bib 就把这一行声明去掉（只删指向 reference.bib 的那一行）。
# ② 同一 stem 重跑、tex 已换但没带 --compile：上一轮编译的旧 PDF 会冒充新稿
#    交付（rc0 且最后一行仍是「完成。产物目录：…」，D-P13-03）。
#    所以：写盘前发现「新 tex 与旧 tex 不同 + 旧 PDF 还在 + 未请求编译」就报错，
#    让用户补 --compile；报错发生在任何写入之前，产物目录零改动。
class StalePdfError(RuntimeError):
    """tex 已更新但旧 PDF 还在、且本次没有请求 --compile（D-P13-03）。"""


_REFERENCE_BIB_DECL_RE = re.compile(
    r"(?m)^[ \t]*\\addbibresource(?:\[[^\]]*\])?\{reference\.bib\}[ \t]*(?:\r?\n)?")


def drop_dangling_reference_bib_decl(tex_text: str) -> tuple[str, int]:
    """删掉指向 `reference.bib` 的 `\\addbibresource` 声明行（只删这一行，别的声明不动）。"""
    return _REFERENCE_BIB_DECL_RE.subn("", tex_text)


def guard_stale_pdf(tex_text: str, out_dir: str, basename: str,
                    compile_requested: bool) -> None:
    """写 tex 前拦住「新 tex + 旧 PDF + 未请求编译」的假成功组合（D-P13-03）。"""
    if compile_requested:
        return
    tex_path = os.path.join(out_dir, f"{basename}.tex")
    pdf_path = os.path.join(out_dir, f"{basename}.pdf")
    if not (os.path.exists(tex_path) and os.path.exists(pdf_path)):
        return
    try:
        with open(tex_path, encoding="utf-8", errors="replace") as fh:
            old_tex = fh.read()
    except OSError:
        return
    if old_tex == tex_text:
        return
    raise StalePdfError(
        f"tex 已更新但 PDF 未更新，请用 --compile 重新编译：{out_dir}\n"
        f"  产物目录里已有上一轮编译的 {basename}.pdf，本次生成的 {basename}.tex "
        "与它不同源（上一版 .tex 内容已改变），但本次没有请求 --compile。\n"
        "  为免把旧 PDF 当成新稿交付，本次转换在写盘前停止（产物目录未改动）。\n"
        "  请加 --compile 重新转换并编译；如确实只要 .tex，可先手动移走旧 PDF。"
    )


# 字段值的清理规则（来自对人工成品的实测）
# (适用字段或 None 表示全部, 正则, 替换, 说明)
FIELD_CLEANUPS: list[tuple[tuple[str, ...] | None, str, str, str]] = [
    (None, r"-{3,}", "——", "中文题名里的一串短横应为破折号"),
    (None, r"^\s*\\small\s*", "", "去掉字段开头的 \\small"),
    (("mygrants", "mythanks"), r"（项目编号[：:]\s*", "（", "基金号去掉『项目编号：』"),
    (("mygrants", "mythanks"), r"）\s*$", "）。", "基金号末尾补句号"),
]


def clean_field_value(name: str, value: str) -> tuple[str, list[str]]:
    notes: list[str] = []
    v = value.strip()
    for scopes, pat, repl, why in FIELD_CLEANUPS:
        if scopes is not None and name not in scopes:
            continue
        new = re.sub(pat, repl, v)
        if new != v:
            notes.append(f"{name}: {why}")
            v = new
    return v, notes


# ── 解析失败必须显式：占位符 + 警告 ──────────────────────────────────────
# 模板里这些字段的默认值是**示例文字**（`第一作者` / `单位1（到系所）` /
# `xxxx@xxxx.xxx` / `Abstract` / `Title` / `在这里填上你的标题`…）。解析不出来时
# 若跳过不写，产物里就留着这些示例字——**看起来像正常出稿，实则是静默失败**：
# 实测 2026_05 Meimei_Han（作者没给单位与邮箱）产物印着「单位1（到系所）」
# 「xxxx@xxxx.xxx」，编辑不逐字核对根本发现不了。
# 所以约定：这些字段**没能从源稿解析出来** → 写显眼的「【未识别：…，请手工填写】」
# 占位符，并记一条 warning（convert.py 会汇总打印）。编辑可用 --title-cn/--author-cn/…
# 或 `overrides=` 直接覆盖；**被覆盖的字段不再算未识别**。
#
# 「没解析出来」的判定有三条（见 is_parsed）：
#   ① 值为空；② 值为 null；③ **值与模板自带的示例文字逐字相同**——
#   作者常常直接拿模板改，字段没填就还是「第一作者」「单位1（到系所）」
#   「xxxx@xxxx.xxx」「Abstract」，这类值搬进产物跟没填一样。
#
# ⚠️ 出版信息（myvolnumber/myissnumber/mypubyear/myfirstpage/mylastpage/mypages/
# receiveddate/myeditor/mygrants）**不在此列**：那些是编辑侧字段，来源是
# --vol/--issue/--pages/--received/--editor/--grants，见 editorial_fields()。
# 把它们混进来只会天天误报。
REQUIRED_FIELDS: dict[str, tuple[tuple[str, str], ...]] = {
    # 中文稿：CN 模板以中文为主，另有英文题名/摘要
    "zh": (
        ("mytitle", "中文题名"),
        ("myrunningtitle", "页眉标题"),
        ("myfirstauthor", "第一作者"),
        ("myfirstaffiliation", "第一作者单位"),
        ("myfirstemail", "第一作者邮箱"),
        # 第一作者的**英文**槽位（2026-10-15，案例 72）：CN 模板 1.5 节把它们预置成
        # 示例文字 `First Author` / `Affiliation 1`，从前不在这张表里 → 解析不出来时
        # 既不写占位符也不报「未识别」，模板示例文字被**静默**搬进产物印到 PDF 上
        # （实测 2026_05 Lei_Li 第 20 页英文摘要页）；比写占位符更危险。
        # 对照：第二作者的英文槽位在 `coauthor_fields()` 里，所以第二作者是对的。
        ("myfirstauthorEN", "第一作者英文姓名"),
        ("myfirstaffiliationEN", "第一作者英文单位"),
        ("myabstract", "中文摘要"),
        ("mykeywords", "中文关键词"),
        ("mytitleEN", "英文题名"),
        ("myabstractEN", "英文摘要"),
    ),
    # 英文稿：EN 模板以英文为主，另有中文题名/摘要（且没有关键词字段）
    "en": (
        ("mytitle", "英文题名"),
        ("myrunningtitle", "页眉标题"),
        ("myfirstauthor", "第一作者"),
        ("myfirstaffiliation", "第一作者单位"),
        ("myfirstemail", "第一作者邮箱"),
        ("myabstract", "英文摘要"),
        ("mytitleCN", "中文题名"),
        ("myabstractCN", "中文摘要"),
    ),
}

PLACEHOLDER_TMPL = "【未识别：%s，请手工填写】"

OVERRIDE_KEYS = (
    "title_cn", "author_cn", "affiliation_cn", "email",
    "abstract_cn", "title_en", "abstract_en",
)


def missing_placeholder(name: str, label: str) -> str:
    """未识别字段写进产物里的占位符（中文 + 全角方括号，xelatex 可正常编译）。

    作者名按模板惯例包一层 `{\\kaishu …}`——`\\myfirstauthor` 在标题页正是由 sty
    用 `\\kaishu` 排版的，包上可保证字体可用、占位符一定看得见。
    """
    text = PLACEHOLDER_TMPL % label
    return "{\\kaishu %s}" % text if name == "myfirstauthor" else text


def is_parsed(value: str | None, name: str = "", defaults: dict | None = None) -> bool:
    """字段值是否算「真解析出来了」。

    空串与模板惯用的 null 都算没解析出来；**与模板自带的示例文字逐字相同**也算
    没解析出来——作者常常直接拿模板改，字段没填就还是「第一作者」「单位1（到系所）」
    「xxxx@xxxx.xxx」「Abstract」「标题」。这类值搬进产物，跟没填一样，甚至更坏
    （实测 LaTeX 通道 04 Ming_Wu 是 `First Author`/`Department 1, University 1`，
    05 Ming_Tu 是 `第一作者`/`单位1（到系所）`/`xxxx@xxxx.xxx`）。

    比较用模板**自己**的原值（见 template_defaults），不写死字符串——换模板代次
    （CN/SLCN-MIX4/SLEN）也不必改代码。`\\kaishu` 前缀不参与比较。
    """
    if not value or value.strip() in ("", "null"):
        return False
    if name and defaults:
        d = defaults.get(name)
        if d is not None and _norm_for_compare(value) == _norm_for_compare(d):
            return False
    return True


def _norm_for_compare(value: str) -> str:
    """比较字段值用：折叠空白、去掉作者字段的 `\\kaishu` 前缀。"""
    return " ".join(value.replace("\\kaishu", " ").split())


def template_defaults(template_text: str) -> dict[str, str]:
    """模板自带的字段原值（示例文字），用于判断「这字段到底有没有人填过」。"""
    return {name: m.value for name, m in parse_macros(template_text).items()}


# 姓名分隔符：空白（含全角空格）、顿号/逗号（中英）、以及期刊里常见的 `/`。
# ⚠️ 逗号只在**中文**姓名串里当分隔符（本函数一开始就把含英文字母的整条挡掉），
#    所以不会误伤 `Han, Meimei` 这种倒装英文名——那是 `en_coauthor_values()` 的事。
_NAME_SEP = re.compile(r"[\s、,，/／]+")
_CJK_CHAR = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def _is_single_han(s: str) -> bool:
    """是否「恰好一个汉字」。单个汉字**不可能是**一个完整的中文姓名。"""
    return len(s) == 1 and bool(_CJK_CHAR.match(s))


def cn_author_names(author: str) -> list[str]:
    """纯中文姓名串 → 姓名列表；含英文字母时返回空列表。

    为什么含英文字母就整条不拆：`Jiawei Zhong` 按空白拆成 `Jiawei` / `Zhong` 就错了
    （实测的教训，见 `author_fields()`）。`author_fields()` 与英文合著者槽位
    （`en_coauthor_values()` 要拿中文作者数对表）共用这一份判据。

    拆完之后还要**合并「单字片段」**（2026-10-15，案例 71）：
    期刊排两字姓名时姓名内部会带空白（`陈  松`、`屈 明`），按空白硬拆就成了
    `['陈','波']`——`author_fields()` 把「波」写成第二作者，`coauthor_fields()`
    再凭空产出 4 个占位符（第二作者中文/英文单位、邮箱、英文姓名）印进 PDF 页眉。
    判据：**单个汉字长度的片段不可能是完整中文姓名**，所以「单字片段 + 下一个片段」
    两两合并（`李`+`雷`=`李雷`；`顺`+`真`=`顺海`）。这个判据**只可能**在片段本身
    连一个字都不够时触发，因此不会把 `王强 李强` 两个真姓名并成一个
    （两个片段都 ≥2 字，不满足触发条件）——这正是 `convert.py:306-313` 那条
    「折叠空白后不足 5 字算一个名字」的判据所缺的性质（它会把 `王强 李强` 当成一个人）。

    故意**不**做「单字片段并入前一个片段」：那样 `王强 李` 会把已拆对的首个姓名
    吃掉；末尾落单的单字片段原样保留（与改动前一致，不会更坏）。
    """
    author = (author or "").strip()
    if not author or re.search(r"[A-Za-z]", author):
        return []
    parts = [n for n in _NAME_SEP.split(author) if n]
    names: list[str] = []
    i = 0
    while i < len(parts):
        cur = parts[i]
        nxt = parts[i + 1] if i + 1 < len(parts) else None
        # 单字片段（且下一个片段里有汉字）→ 合并成一个名字，跳过两个片段。
        if _is_single_han(cur) and nxt is not None and _CJK_CHAR.search(nxt):
            names.append(cur + nxt)
            i += 2
            continue
        names.append(cur)
        i += 1
    return names


#: 英文作者串里**可以**当分隔符的显式记号（B-217 ④）：**不含逗号**——逗号可能是
#: 倒装姓名的内部标点（`Han, Meimei`），切开就凭空多出一个作者。
_EN_NAME_SEP_EXPLICIT = re.compile(r"\s*(?:;|；|、|&|\band\b)\s*")
_EN_NAME_TOKEN_RE = re.compile(
    r"(?:[A-Z][A-Za-z'’\-]*\.?\s+){1,2}[A-Z][A-Za-z'’\-]*")


def _en_author_names(author: str, en_names=()) -> list[str]:
    """英文作者串 → 姓名列表（B-217 ④；**保守**，拿不准返回 []）。

    英文稿模板（`drafts/template-engine-contract.md` §2 L1-2）标题页作者行是
    `San Zhang, Si Li, Wu Wang`。逗号不能直接当分隔符，所以只有两条判据：
      ① 优先「与作者信息脚注解析出的英文姓名（`en_names`）逐一比对」——去掉分隔符
         后整串相等才拆（标题页与脚注是同一批人的两种写法，这是最强判据）；
      ② 否则只认显式分隔符 `;` `；` `、` `&` ` and `，且每段必须是完整拉丁姓名形态。
    逗号 / 纯空格连写一律不猜（连写英文串的等分判据归 `en_coauthor_values()`）。
    """
    a = (author or "").strip()
    if not a or not re.search(r"[A-Za-z]", a):
        return []
    known = [str(n).strip() for n in (en_names or ()) if str(n).strip()]
    if len(known) >= 2 and all(_EN_NAME_TOKEN_RE.fullmatch(n) for n in known):
        def _squash(text: str) -> str:
            text = re.sub(r"\band\b", "", text, flags=re.I)
            return re.sub(r"[\s,，、;；&]+", "", text).lower()
        if _squash(a) == _squash(" ".join(known)):
            return known[:5]
    parts = [p.strip() for p in _EN_NAME_SEP_EXPLICIT.split(a) if p.strip()]
    if len(parts) < 2 or not all(_EN_NAME_TOKEN_RE.fullmatch(p) for p in parts):
        return []
    return parts[:5]


def author_fields(author: str, *, en_names=()) -> dict[str, str]:
    r"""作者姓名 → `\myfirstauthor` / `\mysecondauthor`…（与人工成品一致的写法）。

    多作者：第一作者进 `\myfirstauthor`，其余进 `\mysecondauthor…`。实测
    2026_05 Meimei_Han 是 `{\kaishu 韩梅梅}` + `\renewcommand{\mysecondauthor}{\kaishu 王小明}`。
    中文姓名串按中文判据拆；**英文多作者**只走 `_en_author_names()` 的两条保守判据
    （B-217 ④：英文模板三位作者 → 三个宏都填；逗号倒装名不拆）。

    单作者也不能直接把原串写进宏（案例 71）：源稿里排成 `陈  松` 时，
    `cn_author_names()` 已经把它并回一个 `李雷`，可原串还带着内部空白——
    照抄原串会让页眉印成 `陈  松`。所以单作者走 `cn_names[0]`；
    只有**拆不出中文姓名**（英文名 / 空）时才用原串。
    """
    author = (author or "").strip()
    en = _en_author_names(author, en_names)
    if len(en) > 1:
        out = {"myfirstauthor": en[0]}
        for nm, ordw in zip(en[1:5], _ORDINALS[1:]):
            out[f"my{ordw}author"] = nm
        return out
    cn_names = cn_author_names(author)
    if len(cn_names) > 1:
        out = {"myfirstauthor": f"\\kaishu {cn_names[0]}"}
        for nm, ordw in zip(cn_names[1:5], _ORDINALS[1:]):
            out[f"my{ordw}author"] = f"\\kaishu {nm}"
        return out
    if not author:
        return {"myfirstauthor": "null"}
    return {"myfirstauthor": f"\\kaishu {cn_names[0] if cn_names else author}"}


# 作者槽位：\myfirstauthor … \myfifthauthor（模板最多印 5 个）。
# 槽位序号与英文宏名（`mysecondauthorEN`…）共用——两处必须同源，错位就会把第二个
# 作者的名字写进第三个作者的槽位。
_ORDINALS: tuple[str, ...] = ("", "second", "third", "fourth", "fifth")
_AUTHOR_SLOTS: tuple[tuple[str, str], ...] = (
    ("", "第一作者"),
    ("second", "第二作者"),
    ("third", "第三作者"),
    ("fourth", "第四作者"),
    ("fifth", "第五作者"),
)


def _AUTHOR_MACRO(word: str) -> str:
    """槽位词 → 作者宏名。第一作者是 `myfirstauthor`（不是 `myauthor`）——
    这里只写一次，别让调用方各自拼字符串（2026-10-15 实测踩到过）。"""
    return "myfirstauthor" if not word else f"my{word}author"

# 英文合著者槽位的分隔符判据（`en_coauthor_values()`）：**刻意保守**。
#   · 作者行只在 `and` / `&` / `;` / `、` 处切——**不用逗号**：英文元数据里的
#     `Han, Meimei`（倒装式）逗号是姓名的一部分，切了就凭空多出一个作者；
#   · 单位行只在分号、或 `docxsource` 自己的多单位连接符（`\\　\hspace{…}`）处切。
_EN_AUTHOR_SEP = re.compile(r"\s*(?:;|、|，|&|\band\b)\s*")
_EN_AFFIL_SEP = re.compile(r"\s*;\s*|\\\\")


def _split_en_list(text: str, sep: re.Pattern) -> list[str]:
    """按 `sep` 切英文列表；切不出（没有分隔符）时就是**一段**，绝不按空格硬猜。"""
    text = (text or "").strip()
    if not text:
        return []
    return [p.strip() for p in sep.split(text) if p.strip()]


def coauthor_slot_count(field_values: dict[str, str]) -> int:
    """这份字段里**确实存在**的作者槽位数（第一作者也算）。

    判据与 `coauthor_fields()` 完全同源（`is_parsed(my<N>author)`），所以
    「槽位有几个」与「要不要写占位符」不会各判一套。
    ⚠️ 第一作者的宏名是 `myfirstauthor`（带 `first`），空槽位词拼出来会是 `myauthor`——
    这里必须走 `_AUTHOR_MACRO`，不能自己拼字符串（2026-10-15 实测踩到）。
    """
    return sum(1 for word, _label in _AUTHOR_SLOTS
               if is_parsed(field_values.get(_AUTHOR_MACRO(word))))


#: 英文姓名里不该出现在「连写作者串」中的小写功能词/中缀（Lead 裁决，案例 163）。
_EN_NAME_STOP_WORDS = frozenset({
    "and", "or", "et", "al", "van", "von", "de", "der", "den", "del", "della",
    "di", "da", "du", "la", "le", "bin", "ibn", "of", "the", "with", "for",
})


def _split_en_names_by_count(author_en: str, n: int) -> list[str]:
    r"""把**连写成一个字段**的英文作者串按声明作者数等分（2 词/人）。

    第四十五批 A（90-01 Meimei_Han 实测）：源稿英文作者行是 `Meimei Han Xiaoming Wang`
    （没有 and/&/; 分隔符），旧逻辑 `_split_en_list` 只按显式分隔符切 → 整串进不了
    第二作者槽位，模板印占位符；人工成品是 `\mysecondauthorEN{Xiaoming Wang}`。

    **严格判据（案例 163 / 第四十五批 Lead 裁决）**，任一不满足就**不猜**（返回 []）：
      ① 词数恰好 = 2 × 声明作者数（2–5 位作者）；
      ② 每个词都是 Title-case 姓名形态（首字母大写、其余为字母/`'`/`-`，可带缩写句点）；
      ③ 不含小写功能词/连写中缀（and/van/von/de/der/la/le/et al…）；
      ④ 每段第二个词是「姓」形态（去标点后 ≥2 字母）。
    """
    words = (author_en or "").split()
    if not (2 <= n <= 5) or len(words) != 2 * n:
        return []
    for w in words:
        if not re.fullmatch(r"[A-Z][^\W\d_]*\.?", w):
            return []
        if w.rstrip(".").lower() in _EN_NAME_STOP_WORDS:
            return []
    pairs: list[str] = []
    for i in range(n):
        given, family = words[2 * i], words[2 * i + 1]
        if len(family.rstrip(".")) < 2:
            return []
        pairs.append(f"{given} {family}")
    return pairs


def en_coauthor_values(
    author_en: str, affiliation_en: str, n_authors: int
) -> dict[str, str]:
    """源稿英文元数据 → 合著者的**英译名 / 英译单位**（取不到就不给，交给占位符）。

    为什么必须有这一步（GAP 2，2026-10-15 用户实测）：模板 1.5 节把
    `mysecondauthorEN` 预置成 `null`、`mysecondaffiliationEN` 预置成示例文字
    `affiliation 2`。中文槽位有第二作者、英文槽位却是示例文字时，英文摘要页要么
    整块少一个人、要么把 `affiliation 2` 印出来。

    判据**刻意保守**（用户要求「不许猜」，给作者改错名字/单位是学术事故）：
      · 作者行只在显式分隔符（`and` / `&` / `;` / `、`）处切，**不用逗号**；
      · 单位行只在分号或 docxsource 的多单位连接符处切；
      · **段数必须与中文作者槽位数完全一致**，才按位置取第 2…5 段；
      · **绝不**把第一作者的单位复制给第二作者——人工成品里两份恰好相同是巧合，
        不是规则（`Meimei_Han` 正是这种巧合：第一/第二作者同属南开大学哲学院）。
    单作者稿（`n_authors <= 1`）一律返回空 dict：产物与从前逐字节相同。
    """
    out: dict[str, str] = {}
    n = int(n_authors or 0)
    if n <= 1:
        return out
    names = _split_en_list(author_en, _EN_AUTHOR_SEP)
    if len(names) == 1 and n > 1:
        # 连写的英文作者串（无显式分隔符）→ 按作者数等分；不满足保守判据就不猜。
        names = _split_en_names_by_count(author_en, n) or names
    if len(names) == n:
        for word, nm in zip(_ORDINALS[1:], names[1:]):
            if nm:
                out[f"my{word}authorEN"] = nm
    affs = _split_en_list(affiliation_en, _EN_AFFIL_SEP)
    if len(affs) == n:
        for word, af in zip(_ORDINALS[1:], affs[1:]):
            if af:
                out[f"my{word}affiliationEN"] = af
    return out


def coauthor_fields(field_values: dict[str, str]) -> tuple[tuple[str, str], ...]:
    """合著者槽位 → 还需显式化的 (字段, 人话名)。

    模板里 `mysecondaffiliation`=「单位2（到系所）」、`mysecondemail`=「xxxx@xxxx.xxx」，
    多作者稿的标题页会按作者数选排版分支（sty 里的 oneauthors/twoauthors… 那一套），
    把这些示例文字原样印出来——实测 2026_05 Meimei_Han 编译后 PDF 里第二作者
    就印着「单位2（到系所）」和「xxxx@xxxx.xxx」。

    只在**该槽位作者确实存在**（`mysecondauthor` 有非空、非 null 的值）时才算：
    单作者稿里 `mysecondauthor` 是 null，这些字段根本不会打印，不该打扰编辑。

    2026-10-15 扩到**英文宏**（GAP 2）：同一份模板 1.5 节里
    `mysecondauthorEN` 预置 `null`、`mysecondaffiliationEN` 预置示例文字
    `affiliation 2`，英文摘要页（`printtitlepageEN`）按 `mysecondauthorEN` 是否
    为 `null` 选单人/双人分支——中文槽位有第二作者、英文槽位却留着示例文字时，
    英文页要么少一个人、要么把 `affiliation 2` 印出来。所以中文槽位一旦存在，
    **英文槽位也必须显式化**：源稿给了可靠英译名就填（`en_coauthor_values()`），
    否则写「未识别」占位符。`my<N>email` 中英文共用同一个宏（sty 的英文分支也读
    `mysecondemail`），已经含在下面两条里，不另开槽位。
    """
    out: list[tuple[str, str]] = []
    for word, label in _AUTHOR_SLOTS[1:]:
        if not is_parsed(field_values.get(f"my{word}author")):
            continue
        out.append((f"my{word}affiliation", f"{label}单位"))
        out.append((f"my{word}email", f"{label}邮箱"))
        out.append((f"my{word}authorEN", f"{label}英文姓名"))
        out.append((f"my{word}affiliationEN", f"{label}英文单位"))
    return tuple(out)


# ── 作者信息脚注 → 作者槽位（批71 B-118）──────────────────────────────────
def _source_author_meta_fields(
    author_meta: list[dict] | None,
    field_values: dict[str, str],
    tpl_fields: set[str],
    tpl_defaults: dict[str, str] | None = None,
    *,
    skip: set[str] | frozenset[str] = frozenset(),
    prefer_en: bool = False,
    warnings: list[str] | None = None,
) -> dict[str, str]:
    """`DocxDoc.author_meta` → 模板作者槽位（第二作者起的 CN 单位/邮箱等）。

    旧实现里第二作者只有英文槽位有来源（`en_coauthor_values()`），CN 单位与邮箱
    永远占位符；作者信息脚注解析出**作者级**元数据后在这里补。

    **只填空不覆盖**（用户 2026-10-21 拍板）：
      · 模板槽位当前已解析（源稿其它位置识别到的 / 模板已有真值）→ 不写；
      · `overrides`（--author-cn 等）与 `--metadata-json` 人工值 → 一律不碰；
      · 第 N 位作者的姓名槽位必须存在且**姓名一致**才写它的单位/邮箱
        （位置对不上就不猜——绝不把甲的单位写给乙）。

    **B-217 ⑤ 第一作者例外（覆盖）**：`author_meta[0]` 与正文第一作者姓名一致时，
    第一作者的单位/邮箱以 `author_meta[0]` **覆盖** legacy 值（`docxsource` 的
    `collect_affiliations` 会把整条作者信息脚注里的所有单位塞给第一作者，实测模板
    三作者稿 `myfirstaffiliation` 印出三行）。姓名不一致时不覆盖、报 warning；
    第二作者起仍「只填空不覆盖」。`--affiliation-cn/--email/--metadata-json` 人工值
    经 `skip` 一律优先，不在覆盖范围。
    `prefer_en=True`（英文模板）时 `my<N>affiliation` 这个**唯一**单位宏取英文单位
    （EN 模板没有 `my<N>affiliationEN` 槽位）。
    """
    out: dict[str, str] = {}
    if not author_meta:
        return out
    defaults = tpl_defaults or {}
    cn_join = "\\\\ "      # 运行时 = 两个反斜杠 + 空格（与 docxsource 的 CN 多单位一致）

    def _set(name: str, value: str) -> None:
        if not value or name in out or name in skip or name not in tpl_fields:
            return
        if is_parsed(field_values.get(name), name, defaults):
            return
        out[name] = value

    def _force(name: str, value: str) -> None:
        """覆盖 legacy 值（B-217 ⑤）：人工覆盖/不存在的槽位仍然不动，空值不覆盖。"""
        if not value or name in skip or name not in tpl_fields:
            return
        out[name] = value

    def _units_cn(rec: dict) -> str:
        return cn_join.join([u for u in (rec.get("affiliation_cn") or []) if u])

    def _units_en(rec: dict) -> str:
        return cn_join.join([u for u in (rec.get("affiliation_en") or []) if u])

    def _clean_name(value) -> str:
        return re.sub(r"[\s\u3000]", "", _norm_for_compare(str(value or "")))

    _mismatch_warned = False
    for i, word in enumerate(_ORDINALS[:5]):
        if i >= len(author_meta):
            break
        rec = author_meta[i] or {}
        macro = _AUTHOR_MACRO(word)
        if not is_parsed(field_values.get(macro)):
            continue                      # 该位作者不存在/姓名没解析出来 → 不填
        rec_name = _clean_name(rec.get("name"))
        rec_name_en = _clean_name(rec.get("name_en"))
        slot_name = _clean_name(field_values.get(macro))
        name_ok = bool(slot_name) and (
            slot_name == rec_name or (bool(rec_name_en) and slot_name == rec_name_en))
        if (rec_name or rec_name_en) and slot_name and not name_ok:
            if i == 0 and warnings is not None and not _mismatch_warned:
                warnings.append(
                    "作者信息脚注与正文作者姓名不一致（第一作者单位/邮箱保持原样，"
                    "不覆盖，请人工核对）：正文「"
                    + _norm_for_compare(field_values.get(macro) or "")
                    + "」/ 脚注「" + (rec.get("name") or rec.get("name_en") or "")
                    + "」")
                _mismatch_warned = True
            continue                      # 姓名对不上 → 不猜
        main_units = ((_units_en(rec) or _units_cn(rec)) if prefer_en
                      else _units_cn(rec))
        if i == 0:
            if name_ok:
                # B-217 ⑤：姓名一致 → 第一作者单位/邮箱覆盖 legacy 合并值
                _force("myfirstaffiliation", main_units)
                _force("myfirstaffiliationEN", _units_en(rec))
                _force("myfirstemail", str(rec.get("email") or ""))
            else:
                _set("myfirstaffiliation", main_units)
                _set("myfirstaffiliationEN", _units_en(rec))
                _set("myfirstemail", str(rec.get("email") or ""))
            _set("myfirstauthorEN", str(rec.get("name_en") or ""))
        else:
            _set(f"my{word}affiliation", main_units)
            _set(f"my{word}affiliationEN", _units_en(rec))
            _set(f"my{word}email", str(rec.get("email") or ""))
            _set(f"my{word}authorEN", str(rec.get("name_en") or ""))
    return out


# ── 结构化人工元数据（--metadata-json，批63b）──────────────────────────────
# GUI「填写元数据」表单 → 临时 JSON → convert.py 校验/归一化 → 本文件的 dict：
#   {"title_cn": "…", …, "authors": [{"name_cn": "…", "name_en": "…",
#     "affiliations_cn": ["…"], "affiliations_en": ["…"], "email": "…"}]}
# 只处理**非空**值：空串/空列表 = 未提供 = 不覆盖（与 --title-cn 等同一口径）。
# 多单位：模板 sty 把单位排在 minipage/footnote 里，字段内 `\\` 即换行
# （模板注释口径 CN_template.tex:147 / EN_template.tex:63）。逐项转义后用 `\\`
# 连接，**首尾不留 `\\`**（尾部 `\\` 会多印一个空行，2026-10-20 xelatex 实测）。
_JSON_TEX_BREAK = "\\\\"

_META_JSON_SCALARS = (
    "title_cn", "title_en", "running_title_cn", "running_title_en",
    "abstract_cn", "abstract_en", "keywords_cn", "keywords_en",
)


def _meta_clean(value) -> str:
    """结构化字段的纯文本清理：折叠空白（含换行，避免 `\\newcommand` 参数断行）。"""
    return " ".join(str(value or "").split())


def _meta_esc(value) -> str:
    """纯文本 → LaTeX：清理 + 转义特殊字符（`& % $ # _ { } ~ ^ \\`）。"""
    from .docxsource import escape_latex

    return escape_latex(_meta_clean(value))


def _meta_affils(value) -> list[str]:
    """单位字段归一化：字符串/数组/None → 非空字符串列表。"""
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        value = [value]
    return [t for t in (_meta_clean(v) for v in value) if t]


def _join_affiliations(units, *, escape: bool = True) -> str:
    """单位数组 → 模板字段值：逐项转义后按 `\\` 连接（首尾不留 `\\`）。

    ``escape=False`` 时只清洗、留给 set_field 前的 ``escape_metadata_value``
    统一出口（P02H-R06：--metadata-json 也必须保留作者内联命令）。
    """
    if not escape:
        return _JSON_TEX_BREAK.join(_meta_affils(units))
    return _JSON_TEX_BREAK.join(_meta_esc(u) for u in _meta_affils(units))


def _slot(kind: str, word: str, suffix: str = "") -> str:
    """作者槽位宏名：`myfirstauthor`… / `myfirstaffiliation`… / `myfirstemail`…（+EN/CN）。

    第一作者是 `myfirstauthor`（不是 `myauthor`）；`_AUTHOR_MACRO` 只覆盖 author 一类，
    这里把 affiliation/email 也统一成一个拼法，避免调用方各拼字符串。
    """
    return (f"my{word}{kind}" if word else f"myfirst{kind}") + suffix


def structured_meta_authors(structured: dict | None) -> list[dict]:
    """JSON `authors` → 归一化作者列表（尾部空作者不占槽位）。"""
    raw = (structured or {}).get("authors") or []
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        out.append({
            "name_cn": _meta_clean(item.get("name_cn")),
            "name_en": _meta_clean(item.get("name_en")),
            "affiliations_cn": _meta_affils(item.get("affiliations_cn")),
            "affiliations_en": _meta_affils(item.get("affiliations_en")),
            "email": _meta_clean(item.get("email")),
        })
    while out and not any(out[-1].values()):
        out.pop()
    if len(out) > 5:
        # 直调 API 也不静默截断：模板只有 myfirstauthor…myfifthauthor 五个槽位。
        # CLI `--metadata-json` 在 convert 侧先校验并 exit 2，故正常输入到不了这里。
        raise ValueError(
            f"结构化人工元数据给了 {len(out)} 位作者："
            "模板最多 5 位作者（myfirstauthor…myfifthauthor），请删减")
    return out


def structured_fields(
    structured: dict | None, is_en: bool, tpl_fields,
    *, escape: bool = True,
) -> tuple[dict[str, str], tuple[tuple[str, str], ...], list[str], int]:
    """结构化人工元数据 → (模板字段, 补充占位符, 警告, 作者数)。

    **优先级最高**（高于 `--metadata` 元数据文件与旧 7 个覆盖参数）；空值不覆盖。
    缺字段的占位符由 build 的占位符循环写，这里只给出**补充清单**（主要覆盖
    EN 模板的 `my<N>authorCN/affiliationCN` —— 它们不在 REQUIRED_FIELDS 里）。
    映射口径（批63b 审计 §3.3）：
      · 中英题名/摘要按模板分流，与 `override_fields()` 同源；
      · 关键词只有 CN 模板有 `mykeywords`；EN 模板无任何关键词槽位 → 警告；
      · 每位作者：主语言姓名/单位 → 无后缀槽位；另一语言 → EN/CN 后缀槽位；
        邮箱中英页共用（`my<N>email`）；多单位用 `\\` 连接（模板支持）。

    返回值第 4 项 = **JSON 里的有效作者条目数**（尾部空作者已丢弃；模板上限 5，
    >5 直接 `ValueError("…最多 5 位作者…")`，**不静默截断**——直调 API 也一样；
    CLI `--metadata-json` 在 convert 侧先 exit 2，故正常路径 ≤5）。

    Raises:
        ValueError: 作者数 > 5（模板只有 myfirstauthor…myfifthauthor 五个槽位）。
    """
    fields: dict[str, str] = {}
    pairs: list[tuple[str, str]] = []
    warnings: list[str] = []
    if not structured:
        return fields, (), warnings, 0

    # R06：escape=True 保持既有「本函数自己转义」的直调契约（单测 ①-6）；
    # build 的两条真实路径传 escape=False，清洗后交给 set_field 前的
    # escape_metadata_value 统一出口，从而保留 `\textit{…}`/`{\kaishu …}` 等内联命令。
    _esc = _meta_esc if escape else _meta_clean

    def put(name: str, value: str) -> None:
        if value and name in tpl_fields:
            fields[name] = value

    def miss(name: str, label: str) -> None:
        if name in tpl_fields and name not in fields:
            pairs.append((name, label))

    # ── 文章级：标题/摘要/页眉标题/关键词 ──
    title_cn = _esc(structured.get("title_cn"))
    title_en = _esc(structured.get("title_en"))
    abs_cn = _esc(structured.get("abstract_cn"))
    abs_en = _esc(structured.get("abstract_en"))
    if is_en:
        put("mytitle", title_en)
        put("mytitleCN", title_cn)
        put("myabstract", abs_en)
        put("myabstractCN", abs_cn)
    else:
        put("mytitle", title_cn)
        put("mytitleEN", title_en)
        put("myabstract", abs_cn)
        put("myabstractEN", abs_en)
    # 页眉标题：显式给优先，否则取主语言标题（GUI v1 不暴露该字段）。
    run_cn = _esc(structured.get("running_title_cn"))
    run_en = _esc(structured.get("running_title_en"))
    running = (run_en if is_en else run_cn) or (title_en if is_en else title_cn)
    if running:
        put("myrunningtitle", running)
    kw_cn = _esc(structured.get("keywords_cn"))
    kw_en = _esc(structured.get("keywords_en"))
    if is_en:
        if kw_cn or kw_en:
            warnings.append(
                "英文模板无关键词字段，关键词需人工放置："
                + _meta_clean(structured.get("keywords_cn")
                              or structured.get("keywords_en"))[:40] + "…"
            )
    else:
        put("mykeywords", kw_cn)
        if kw_en:
            warnings.append(
                "中文模板无英文关键词字段，英文关键词需人工放置："
                + _meta_clean(structured.get("keywords_en"))[:40] + "…"
            )

    # ── 作者 1–5：主语言槽位 / 另一语言槽位 / 邮箱（中英页共用）──
    authors = structured_meta_authors(structured)
    for i, a in enumerate(authors[:5]):
        word = _ORDINALS[i]
        label = _AUTHOR_SLOTS[i][1]
        main_name = a["name_en"] if is_en else a["name_cn"]
        other_name = a["name_cn"] if is_en else a["name_en"]
        main_affs = a["affiliations_en"] if is_en else a["affiliations_cn"]
        other_affs = a["affiliations_cn"] if is_en else a["affiliations_en"]
        main_slot = _slot("author", word)
        other_slot = _slot("author", word, "CN" if is_en else "EN")
        main_aff_slot = _slot("affiliation", word)
        other_aff_slot = _slot("affiliation", word, "CN" if is_en else "EN")
        email_slot = _slot("email", word)
        if main_name:
            # CN 模板主语言名与人工成品一致带 `\kaishu`（页眉/标题页同款）。
            put(main_slot, _esc(main_name) if is_en
                else f"\\kaishu {_esc(main_name)}")
        else:
            miss(main_slot, label)
        if other_name:
            put(other_slot, _esc(other_name))
        else:
            # zh 模板第一作者的英文槽位由 REQUIRED_FIELDS 兜；EN 模板的 CN 槽位
            # 不在 REQUIRED_FIELDS 里（既有口径，默认路径不动）→ 这里补占位。
            miss(other_slot, label + ("中文姓名" if is_en else "英文姓名"))
        if main_affs:
            put(main_aff_slot, _join_affiliations(main_affs, escape=escape))
        else:
            miss(main_aff_slot, label + "单位")
        if other_affs:
            put(other_aff_slot, _join_affiliations(other_affs, escape=escape))
        else:
            miss(other_aff_slot, label + ("中文单位" if is_en else "英文单位"))
        if a["email"]:
            put(email_slot, _esc(a["email"]))
        else:
            miss(email_slot, label + "邮箱")
    return fields, tuple(pairs), warnings, len(authors)


def override_fields(
    overrides: dict | None, is_en: bool
) -> tuple[dict[str, str], list[str]]:
    """手工覆盖（`--title-cn` 等 / 界面输入）→ 模板字段。

    接口约定（与 convert.py、界面三方一致）::

        overrides = {title_cn, author_cn, affiliation_cn, email,
                     abstract_cn, title_en, abstract_en}

    **非空的值优先于解析结果**；被覆盖的字段不再算「未识别」，不写占位符。
    空值 / None / 空 dict 一律不生效——此时行为与加这个参数之前逐字一致。

    返回 `({模板字段: 值}, 没认出来的键)`。
    """
    ov = {k: (v or "").strip() for k, v in dict(overrides or {}).items()}
    unknown = sorted(k for k in ov if k not in OVERRIDE_KEYS)
    ov = {k: v for k, v in ov.items() if k in OVERRIDE_KEYS and v}
    out: dict[str, str] = {}
    # 中英题名/摘要在两种模板里落在**不同字段**：CN 模板 mytitle=中文、mytitleEN=英文；
    # EN 模板 mytitle=英文、mytitleCN=中文。填错会让摘要跑到正文里（实测把
    # 02 Ning_Jiang 的内容准确率压到 8.7%），所以这里必须按模板类型分流。
    if "title_cn" in ov:
        out["mytitleCN" if is_en else "mytitle"] = ov["title_cn"]
    if "title_en" in ov:
        out["mytitle" if is_en else "mytitleEN"] = ov["title_en"]
    if "abstract_cn" in ov:
        out["myabstractCN" if is_en else "myabstract"] = ov["abstract_cn"]
    if "abstract_en" in ov:
        out["myabstract" if is_en else "myabstractEN"] = ov["abstract_en"]
    if "author_cn" in ov:
        out.update(author_fields(ov["author_cn"]))
    if "affiliation_cn" in ov:
        out["myfirstaffiliation"] = ov["affiliation_cn"]
    if "email" in ov:
        out["myfirstemail"] = ov["email"]
    return out, unknown


def missing_note(labels: list[str]) -> str:
    """未识别字段的汇总警告（不写进产物的字段清单，只报给人看）。"""
    return (
        "以下字段未能从源稿解析，产物中已写「【未识别：…，请手工填写】」占位符，"
        "请手工填写或用 --title-cn/--author-cn/--affiliation-cn/--email/"
        "--abstract-cn/--title-en/--abstract-en 覆盖：" + "、".join(labels)
    )


def insert_custom_macros(template_text: str, macros: list[tuple[str, str, str]]) -> tuple[str, list[str]]:
    """把旧稿的自定义命令插进模板的 2.5 节。

    正文依赖这些命令（如 \\val、\\e、\\A），漏搬会直接编译失败。只搬模板里
    还没有的，避免重复定义。**例外（第 130 条）**：`\\renewcommand` 同名时允许插入——
    它就是来覆盖的（作者前言覆盖本地旧 sty 的定义，与旧稿编译顺序一致）。本地迁移
    定义插在 hyperref 之前，这里插在它之后 → 后定义生效。
    """
    # 第 143 条：只按**顶层**定义判重——环境体里的局部 new/renewcommand 不算"已有"。
    # 否则同名顶层定义会被判重复而丢弃，正文里的使用就变成 undefined（历史 qedsymbol
    # 缺陷的第二步签名）；`mask_definition_containers` 把容器原文挖空、保留行号。
    existing = set(parse_macros(PRE.mask_definition_containers(template_text)))
    add = [
        (k, n, src) for k, n, src in macros
        if n not in existing or k == "renewcommand"
    ]
    if not add:
        return template_text, []

    snippets = []
    for _, _, src in add:
        # B-391：收集器保留原始切片，改名/renew→new 完成后才在插入层补 catcode。
        # 普通宏原样保留；已有完整外层包裹的定义不再套一层。
        clean = PRE.strip_comments(src).strip()
        wrapped = re.fullmatch(
            r"\\makeatletter(?![A-Za-z@])[\s\S]*\\makeatother(?![A-Za-z@])", clean)
        if PRE.at_control_words(src) and not wrapped:
            src = "\\makeatletter\n" + src + "\n\\makeatother"
        snippets.append(src)
    block = "\n".join(snippets)
    lines = template_text.split("\n")
    for idx, ln in enumerate(lines):
        if HYPERREF_ANCHOR in ln or PRE.is_hyperref_line(ln):
            lines.insert(idx + 1, block)
            return "\n".join(lines), [n for _, n, _ in add]
    # 退路：插到 \begin{document} 之前
    for idx, ln in enumerate(lines):
        if ln.strip().startswith("\\begin{document}"):
            lines.insert(idx, block)
            return "\n".join(lines), [n for _, n, _ in add]
    raise ValueError("找不到自定义命令的插入点")


@dataclass
class BuildResult:
    tex_path: str
    bib_path: str | None
    sty_path: str | None
    log: list[str] = field(default_factory=list)
    rule_hits: dict[str, int] = field(default_factory=dict)
    audit: list[tuple[str, str, int, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    missing_fields: list[str] = field(default_factory=list)
    # 第五十七批：未识别字段的 (人话标签, 模板 macro) 对。coop 任务书的
    # META-LABEL-* 要把标签映射回输出 tex 的 \my* 宏名，才能应用元数据建议。
    # **纯附加、默认空**：非协同路径的产物/行为逐字节不变。
    undetected_fields: list[tuple[str, str]] = field(default_factory=list)
    bib_keys_used: set[str] = field(default_factory=set)
    template: str = ""  # 本次采用的模板说明（版面样式 + 骨架）
    # 「条目 → 源稿原文行」的两份材料（第 68 条），**纯附加**、默认空：
    #   · ref_raw_lines  = 文献区原文行（`DocxDoc.ref_raw_lines`，第五节的兜底材料）；
    #   · ref_raw_by_key = {最终 bib 键: 该条的源稿原文}（逐条附给任务书与 AI 预跑）。
    # 为什么挂在 BuildResult 上：`convert.py` 的 ⑪ 手里只有 BuildResult（`build_docx`
    # 不返回 DocxDoc），从前它为了拿原文不得不在「0 条」时**再解析一遍**源稿；
    # 现在解析一次就够，且正常出条目的稿子也拿得到逐条原文。LaTeX 通道没有源稿原文，
    # 两份都留空（下游按「没有原文」处理，不写占位符）。
    ref_raw_lines: list[str] = field(default_factory=list)
    ref_raw_by_key: dict[str, str] = field(default_factory=dict)
    # 第 120 条：正文源是多文件稿时展开了几处 \input/\include（0 = 单文件 / Word）。
    expanded_inputs: int = 0
    # 第五十九批：**正文文本**（含 \parencite/\footnote 等命令），供两段式协同初排的
    # 「任务书附三、正文全文/引用上下文」使用（--coop-fulltext；默认关）。
    # **纯附加、默认空**：不参与渲染，也不改任何产物/日志。
    body_text: str = ""
    # B-221 C1（初排交接单）：bibcheck 结论小字典（`_write_bib_report` 返回值）与交接单
    # 落盘路径。**纯附加、默认空**：不参与渲染，也不改 .tex/.bib 一个字节。
    handoff_bib: dict | None = None
    handoff_path: str | None = None
    # B-223（元数据 / 补充信息）：本次用到的补充源汇总与「正文已有未采用」清单。
    # **纯附加、默认空**：只给初排交接单②引用，不参与渲染、不改 .tex/.bib 一个字节。
    meta_sources: list[str] = field(default_factory=list)
    meta_conflicts: list[str] = field(default_factory=list)
    # A2B（第二批）：本轮规划证据（仅展示/冷诊断，不参与渲染、不改产物字节）。
    # **纯附加、默认 None**：Word/docx 通道与旧调用方天然没有本轮规划记录。
    planning_evidence: dict | None = None


def _citation_points(source_body: str, unmatched: list[str]) -> list[tuple[str, int, str]]:
    r"""把「没转成 cite 的引用」定位到源稿段落（第 80 条）。

    `link_citations()` 只回一串引用原文（`（Beal  Restall 2006）`），**不带位置**；
    可编辑要修的是源稿里**那一段**，所以位置线索必须在这里补上。三样都是**原文里查得到**的：

      · 引用原文（逐字，`unmatched` 里那一条）；
      · 段落序号（1 起）——按 `doc.body` 的行计（`docxsource` 用 `"\n".join(out)` 拼正文，
        一行一段）；
      · 该段**开头**若干字（定位「哪一段」用，不是引用点前后文）。

    定位靠 `str.find` 顺序推进（`unmatched` 的顺序 = 正则在正文里扫描的顺序，同一次替换
    产生，所以顺序一致）；**找不到就如实留空**（段落序号 0、片段空串），不许编。
    """
    points: list[tuple[str, int, str]] = []
    cursor = 0
    for raw in unmatched:
        i = source_body.find(raw, cursor)
        if i < 0:                      # 顺序假设不成立时退一步整篇找
            i = source_body.find(raw)
        if i < 0:                      # 真找不到（源稿里没有这个片段）
            points.append((raw, 0, ""))
            continue
        cursor = i + len(raw)
        para_start = source_body.rfind("\n", 0, i) + 1
        para_end = source_body.find("\n", i)
        if para_end < 0:
            para_end = len(source_body)
        para = source_body[para_start:para_end]
        snippet = re.sub(r"\s+", " ", para).strip()[:30]
        points.append((raw, source_body.count("\n", 0, i) + 1, snippet))
    return points


def _write_bib_report(bib_path: str, out_dir: str, stem: str, say, warnings: list,
                      unmatched: list[tuple[str, int, str]] | None = None) -> dict:
    """生成参考文献核对报告。**返回 bibcheck 结论小字典**（B-221 C1 交接单汇总用；
    写文件逻辑与从前逐字节相同）：`{total, must, nice, unstructured, report_path}`；
    未生成报告时 `report_path` 为空串。

    （返回类型从 None 改成 dict 是纯附加：既有调用方都按副作用使用，不看返回值。）

    按用户要求核对：期刊文章要有卷号/期号/页码；书籍章节要有页码/出版地/出版商；
    书籍要有出版地/出版商；学位论文与会议论文按往期样式。**只报告，不擅自改内容。**

    `unmatched`（第 80 条，**可选、纯附加**）= `_citation_points()` 的结果，即
    「正文里没转成 `\\parencite` 的引用点」。给了它（非空）时：
      · 报告里追加一节，逐条列出引用原文 + 段落序号 + 段首若干字；
      · 只要它非空就**出报告**（哪怕字段检查一个问题都没有）——这条留档正是本次要修的缺陷；
      · `bibcheck.check_citations()` 收到这批原文，② 冗余条目后面会追加「更可能是引用没转」
        的可核提示（判据与措辞见 `slcn/bibcheck.py` 的「第 80 条」一节）。
    不给 / 给空表时，报告内容与从前**逐字节相同**（连新小节标题都不会出现）。
    """
    from . import bibcheck

    text = open(bib_path, encoding="utf-8", errors="replace").read()
    rep = bibcheck.check(text)
    points = list(unmatched or [])
    summary = {"total": rep.total, "must": rep.n_must, "nice": rep.n_nice,
               "unstructured": rep.n_unstructured, "report_path": ""}
    # ⚠️ 门槛 = 「字段有问题」**或**「有没转成 cite 的引用」。
    #    从前只看前者，于是「bib 干净 + 正文有引用没转」的稿子连报告都不出（第 80 条）；
    #    反过来，两个条件都不满足时行为与从前一字不差（第 61 条修好的出报告门槛不受影响）。
    if not rep.issues and not points:
        say(f"   参考文献核对：{rep.total} 条，未发现问题 ✅")
        return summary

    path = os.path.join(out_dir, f"{stem}_参考文献核对.txt")
    body = bibcheck.format_report(rep, f"{stem} 参考文献核对")
    # 引用双向核对（悬空引用 / 冗余条目 / 疑似漏引）——需要产物 .tex，所以要报告就得先有它
    tex_p = os.path.join(out_dir, f"{stem}.tex")
    cites = []
    if os.path.exists(tex_p):
        cites = bibcheck.check_citations(
            open(tex_p, encoding="utf-8", errors="replace").read(), text,
            unmatched=[p[0] for p in points],
        )
    if cites:
        body += "\n\n  ── 引用核对（" + str(len(cites)) + " 条）──\n"
        body += "\n".join("  " + c for c in cites)
        warnings.append(f"引用核对发现 {len(cites)} 条待确认项，详见 {os.path.basename(path)}")
    if points:
        body += "\n\n  ── 正文里没转成引用的引用点（" + str(len(points)) + " 处）──\n"
        body += ("  这些位置在正文里仍是纯文本，没有变成 \\parencite{…}；对应的参考文献条目"
                 "可能因此被上面的「② 冗余条目」判为「正文从未引用」——那是这处引用没转，"
                 "不是条目多余，请人工核对。\n")
        body += ("  段落序号按引擎解析出的正文段落计（源稿的标题行与摘要/关键词区不计入），"
                 "请配合「段首」文字定位——两样都与源稿对得上。\n")
        for raw, para_no, snippet in points:
            body += f"  · 「{raw}」\n"
            if para_no and snippet:
                body += f"      源稿正文第 {para_no} 段（段首「{snippet}…」）\n"
            else:
                body += "      （未能在源稿正文里定位到该片段，请全文检索此引用原文）\n"
        warnings.append(
            f"{len(points)} 处未匹配引用的位置已写入 {os.path.basename(path)}"
            "（逐条给了源稿段落序号与段首）"
        )
    # 旧版自动备份 + 原子替换（UI 方案第 4 件；编辑可能手工改过这份报告）
    from .fsutil import atomic_write as _atomic_write
    _atomic_write(path, body + "\n", newline="\n", log=say)
    say(f"   参考文献核对：{rep.total} 条，必补 {rep.n_must} 项、建议 {rep.n_nice} 项"
        f" → {os.path.basename(path)}")
    if rep.n_must:
        warnings.append(
            f"参考文献有 {rep.n_must} 项必补字段（卷号/期号/页码/出版地等），"
            f"详见 {os.path.basename(path)}"
        )
    summary["report_path"] = path
    return summary


def _prepare_template(lang: str, sty: str | None, skeleton: str | None, say) -> tuple[str, T.ResolvedTemplate]:
    """解析用户选定的模板、校验、读入骨架并同步 \\usepackage 行。"""
    t = T.resolve(lang, sty=sty, skeleton=skeleton)
    problems = T.validate(t)
    if problems:
        raise FileNotFoundError("；".join(problems))
    say(f"   采用模板：{T.describe(t)}")
    say(f"     版面样式 {os.path.basename(t.sty)}  ({os.path.getsize(t.sty)} 字节)")
    say(f"     骨架     {os.path.basename(t.skeleton)}  ({os.path.getsize(t.skeleton)} 字节)")
    tpl = open(t.skeleton, encoding="utf-8").read()
    tpl, note = T.sync_package_line(tpl, t.sty_name)
    if note:
        say(f"     ⚠ {note}")
    return tpl, t


def build_latex(
    body_path: str,
    out_dir: str,
    *,
    metadata_path: str | None = None,
    bib_path: str | None = None,
    basename: str = "output",
    lang: str = "zh",
    sty: str | None = None,
    skeleton: str | None = None,
    meta: dict | None = None,
    overrides: dict | None = None,
    verbose: bool = True,
    dash_hints: bool = True,
    bib_zero_cites_hints: bool = True,
    breakable_algorithm: bool = False,
    structured: dict | None = None,
    proof_autofix: bool = True,
    # P02R R02：同 build_docx 的 compile_requested（默认 True = 不做旧 PDF 闸门）。
    compile_requested: bool = True,
    article_type: str | None = None,
    review_book_title: str | None = None,
) -> BuildResult:
    """LaTeX 通道：多源合并成初排稿。

    **所有源文件都必须由调用方显式给出，本函数不做任何自动发现。**
    这是刻意的设计——用户要求「强制提供源文件，不要替用户默认填充」。

    body_path      正文源（必填）。可以是纯正文稿，也可以是完整模板稿。
    metadata_path  元数据源（可选）。多源合并时指上一轮的模板稿；
                   不传则退回用 body_path 自身取元数据。
    bib_path       参考文献库（可选）。不传则用 body_path 同目录的 .bib。
    sty / skeleton 模板文件；不给则按 lang 取默认（中文 SLCN-MIX，英文 SLEN）。
    overrides      手工覆盖 {title_cn, author_cn, affiliation_cn, email,
                   abstract_cn, title_en, abstract_en}；**非空值优先于元数据源**，
                   被覆盖的字段不再算「未识别」。None / 空 dict = 与从前逐字一致。
    structured     结构化人工元数据（`--metadata-json`，批63b / GUI 表单）：
                   authors[1-5]（中英姓名、多单位、邮箱）+ 中英标题/摘要/关键词/
                   页眉标题。**优先级最高**（> overrides > 元数据文件 > 源稿解析）；
                   空值不覆盖，缺字段仍写「【未识别…】」占位。None / 空 dict =
                   与从前逐字一致（默认零变化）。
    dash_hints     **ZH-08 连接号待人工判断**的日志提示（第四十三批，默认开）：
                   True = 命中数 + 前 20 条上下文 + 判断指引写进初排日志；
                   False = 不打印。**纯日志，产物逐字节不变**（引擎不做语义自动分类）。
    bib_zero_cites_hints  **B 类可发现性提示**（第四十四批④，默认开）：
                   bib 条数>0 而正文 `\\parencite/\\cite` 数=0 时（biblatex 只打印被引
                   条目 → PDF 参考文献区会是空的），在初排日志**置顶**提示 + 计数，
                   供编辑人工补引用/核对体例。**纯日志，产物逐字节不变**；False=不打印。
    breakable_algorithm  **algorithm 去浮动（第四十八批 dry-run 可选开关，默认关）**：
                   True = 源稿 `algorithm` 浮动体改为 `breakablealgorithm`（可跨页，
                   88-04 人工成品同款写法）并在导言区注入环境定义；默认 False 时
                   产物与从前逐字节一致。**默认行为改动需 Lead 批准后才接线 CLI。**
    """
    from . import article_type as article
    review = None
    if article_type == "bookreview":
        review = article.inspect_review(body_path, [metadata_path] if metadata_path else [],
                                        book_title=review_book_title, lang=lang)
        article.require_book(review)
        review.author = article.manual_author(structured, overrides, lang=lang) or review.author
        article.require_author(review)

    log: list[str] = []
    warnings: list[str] = []

    # ── A2B：本轮规划证据（只做展示/冷诊断，绝不进产物与旧日志）──────────────
    # 观察对象在**所有读取/展开之前**创建，读取顺序交给下面的 `_add_input` 按
    # `len(observation.inputs)+1` 统一分配；parser 侧只追加 support 角色。
    _obs = PRE.PlanningObservation()

    def _sha256(value: str | bytes) -> str:
        if isinstance(value, str):
            value = value.encode("utf-8")
        return hashlib.sha256(value).hexdigest()

    def _add_input(role: str, relative_id: str, byte_sha: str | None,
                   text_sha: str, *, outcome: str = "read") -> None:
        """登记一条受限相对标识的输入证据，读取顺序按登记先后连续编号。"""
        if os.path.isabs(relative_id):
            relative_id = os.path.basename(relative_id) or "."
        rid = relative_id.replace(os.sep, "/")
        if any(e.role == role and e.relative_id.replace(os.sep, "/") == rid
               for e in _obs.inputs):
            return
        _obs.inputs.append(PRE.InputEvidence(
            role=role,
            relative_id=rid,
            byte_sha256=byte_sha,
            text_sha256=text_sha,
            read_order=len(_obs.inputs) + 1,
            outcome=outcome,
        ))

    def _text_of(path: str) -> tuple[bytes | None, str]:
        """取文本消费值及其原始字节摘要（读失败按空文本 + 无 byte 摘要）。

        用 TextIOWrapper 解码，保证 universal newline 与原来的
        ``open(path, encoding="utf-8", errors="replace").read()`` 一致，
        喂给规划器的文本不因 CRLF 改变 → 产物字节不变。
        """
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
        except OSError:
            return None, ""
        with io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8",
                              errors="replace") as wrapper:
            return raw, wrapper.read()

    def say(s: str) -> None:
        log.append(s)
        if verbose:
            print("   " + s)

    if not os.path.exists(body_path):
        raise FileNotFoundError(f"正文源不存在：{body_path}")
    say("① 源文件（由调用方显式指定）")
    say(f"   正文源     {os.path.basename(body_path)}")
    meta_src = metadata_path or body_path
    if metadata_path and metadata_path != body_path:
        say(f"   元数据源   {os.path.basename(metadata_path)}")
    else:
        say("   元数据源   同正文源")
    if bib_path:
        say(f"   参考文献   {os.path.basename(bib_path)}")

    say("② 载入模板骨架（用户可选）")
    tpl, tpl_sel = _prepare_template(lang, sty, skeleton, say)
    lang = tpl_sel.lang
    tpl_fields = set(parse_macros(tpl))
    # ⚠️ 必须在**搬运元数据之前**取模板原值：搬到一半再取，字段已被覆盖，
    #    「值与模板示例文字相同」就永远成立，会把所有字段都误判成未识别。
    tpl_defaults = template_defaults(tpl)
    say(f"   模板字段 {len(tpl_fields)} 个")

    # ── ②′ 前言依赖迁移（第 120 条）─────────────────────────────────────
    # 作者常交「完整模板稿」：正文依赖前言里的宏包 / tikz 库 / 定义。换成新版模板
    # 骨架后这些不跟着走就编译失败，而且报错离真正原因很远（\llbracket undefined、
    # Unknown arrow tip kind 'Stealth'…）。只搬模板没有的，且一律不碰模板管理项。
    # 原始字节摘要必须从同一次原始读取来；这里先取字节再解码成**规划器实际消费的文本**
    # （与 open(..., encoding="utf-8", errors="replace").read() 的 universal newline 一致）。
    _style_raw, sty_text = _text_of(tpl_sel.sty)
    _meta_raw, meta_text = _text_of(meta_src)
    if _meta_raw is None:
        meta_text = ""
    _skeleton_raw, _skeleton_text = _text_of(tpl_sel.skeleton)
    # 读顺序与权威卡顿一致：骨架（raw → synced）→ 版面样式 → 元数据 → 正文 → 展开输入 → 选项。
    _add_input("skeleton_raw", os.path.basename(tpl_sel.skeleton),
               _sha256(_skeleton_raw) if _skeleton_raw is not None else None,
               _sha256(_skeleton_text))
    # skeleton_synced = sync_package_line 之后的 tpl（规划器拿到的骨架文本）
    _add_input("skeleton_synced", os.path.basename(tpl_sel.skeleton),
               _sha256(_skeleton_raw) if _skeleton_raw is not None else None,
               _sha256(tpl))
    _add_input("style", os.path.basename(tpl_sel.sty),
               _sha256(_style_raw) if _style_raw is not None else None,
               _sha256(sty_text))
    _add_input("metadata", os.path.basename(meta_src),
               _sha256(_meta_raw) if _meta_raw is not None else None,
               _sha256(meta_text))

    # 前言本身也可能用 \input 拆文件（多文件稿常把宏包/命令放 preamble.tex）；
    # 展开后再做依赖/宏/元数据判据（注释掉的不展开，见 latex.expand_inputs）。
    # observer 回调登记真实读取的被展开文件；byte/text 摘要由 latex 侧同一次读取给出。
    def _input_observer(rid: str, byte_sha: str | None, text_sha: str) -> None:
        _add_input("expanded_input", rid, byte_sha, text_sha)

    def _expand(path: str, text: str, stats: dict | None = None) -> str:
        kwargs = {}
        params = inspect.signature(expand_inputs).parameters
        if "observer" in params and "root" in params:
            kwargs.update(observer=_input_observer,
                          root=os.path.dirname(os.path.abspath(path)))
        if stats is not None:
            kwargs["_stats"] = stats
        return expand_inputs(path, text, **kwargs)

    if meta_src.lower().endswith(".tex") and count_active_inputs(meta_text):
        meta_text = _expand(meta_src, meta_text)
    # 正文在这里先取一次（第 120 条）：多文件 `.tex` 稿先展开 \input/\include；
    # 后面前言依赖判据、④ 的宏筛选、⑤ 的正文迁移都复用这一份，避免重复读文件。
    _body_raw, raw_body = _text_of(body_path)
    _add_input("body", os.path.basename(body_path),
               _sha256(_body_raw) if _body_raw is not None else None,
               _sha256(raw_body))
    expanded_inputs = 0
    if body_path.lower().endswith(".tex") and count_active_inputs(raw_body):
        stats: dict = {}
        raw_body = _expand(body_path, raw_body, stats)
        expanded_inputs = stats.get("expanded", 0)  # 只算真正展开成功的（注释/缺失不算）
    # 构建选项与规范化参数：只记摘要（有限字段/值），绝不记原文。
    _add_input("build_option", "build_options", None,
               _sha256(repr({"lang": lang, "sty": sty,
                             "sty_name": tpl_sel.sty_name, "skeleton": skeleton,
                             "meta_src": os.path.basename(meta_src),
                             "meta": sorted((meta or {}).keys()),
                             "dash_hints": dash_hints,
                             "bib_zero_cites_hints": bib_zero_cites_hints,
                             "breakable_algorithm": breakable_algorithm,
                             "proof_autofix": proof_autofix,
                             "compile_requested": compile_requested})))
    _add_input("normalization_param", "normalization_params", None,
               _sha256(repr({"overrides": sorted(overrides or {}),
                             "structured": sorted(structured or {})})))
    if review is not None:
        raw_body = article.clean_tex_source(raw_body, review)
    body = extract_body_text(raw_body)
    if review is not None:
        body = article.clean_tex_body(body, review)
    # 第四十六批②：参考文献**之后**的附录内容（extract_body_text 会截掉，86-05 实测）
    _post_bib_tail = _latex_post_bibliography_tail(raw_body)
    # Used-declaration analysis must include appendix content, but rendering keeps the
    # existing separate body/tail insertion paths below to avoid duplicate insertion.
    migration_body = body + ("\n" + _post_bib_tail if _post_bib_tail else "")
    pre_plan = PRE.plan_migration(
        meta_text, tpl, sty_text, tpl_sel.sty_name, migration_body,
        source_dir=os.path.dirname(os.path.abspath(body_path)),
        observation=_obs,
    )
    if pre_plan.lines:
        tpl = PRE.insert_lines(tpl, pre_plan.lines, HYPERREF_ANCHOR)
        bits = []
        manual_pkgs = [p for p in pre_plan.packages
                       if p not in pre_plan.auto_packages and p not in pre_plan.env_packages]
        if manual_pkgs:
            bits.append(f"宏包 {len(manual_pkgs)} 个（{'、'.join(manual_pkgs)}）")
        if pre_plan.tikz_libs:
            bits.append(f"tikz 库 {len(pre_plan.tikz_libs)} 个（{'、'.join(pre_plan.tikz_libs)}）")
        if pre_plan.definitions:
            bits.append(f"定义 {len(pre_plan.definitions)} 个（{'、'.join(pre_plan.definitions)}）")
        if pre_plan.auto_packages:
            bits.append(
                f"按正文符号依赖自动补宏包：{'、'.join(pre_plan.auto_packages)}"
            )
        # 第四十五批 A：正文环境用到的宏包写在作者本地 .sty 里时补迁移（86-05 实测）
        if pre_plan.env_packages:
            bits.append(
                f"按正文环境依赖补宏包：{'、'.join(pre_plan.env_packages)}"
            )
        say("   前言依赖迁移：" + "；".join(bits))
    else:
        say("   前言依赖：无需迁移")
    if pre_plan.skipped:
        show = "、".join(pre_plan.skipped[:12]) + (" …" if len(pre_plan.skipped) > 12 else "")
        say(f"   · 模板已提供、未重复搬：{show}")
    # ── 第 130 条：本地支撑文件（.cls/.sty/.def/.cfg）的定义迁移明细 ──
    if pre_plan.local_packages:
        show = "、".join(pre_plan.local_packages)
        say(f"   本地旧模板 .sty（源目录有同名文件，包行不迁、按差集搬定义）：{show}")
    if pre_plan.support_files:
        say(f"   本地支撑文件：{'、'.join(pre_plan.support_files)}")
    if pre_plan.counter_definitions:
        say(f"   计数器迁移 {len(pre_plan.counter_definitions)} 个："
            f"{'、'.join(pre_plan.counter_definitions)}")
    if pre_plan.local_definitions:
        items = [f"{name}（{origin}）" for name, origin in pre_plan.local_definitions]
        say(f"   本地旧模板定义迁入 {len(items)} 个：{'、'.join(items)}")
    if pre_plan.converted_renews:
        show = "、".join(pre_plan.converted_renews[:12])
        say(f"   · 模板缺、由 \\renewcommand 降为 \\newcommand 迁入：{show}")
        warnings.append(
            "本地旧文件里的 \\renewcommand 在新模板中没有对应命令，已降为 \\newcommand 迁入"
            f"（请核对语义）：{'、'.join(pre_plan.converted_renews)}"
        )
    if pre_plan.overrides:
        show = "、".join(pre_plan.overrides[:12])
        say(f"   ⚠ 本地旧文件重定义了模板命令、未搬（模板优先）：{show}")
        warnings.append(
            "本地旧文件重定义了模板命令、未搬（保留现行模板，正文用到时按模板定义走）"
            f"：{'、'.join(pre_plan.overrides)}；语义可能与作者原稿不同，请人工核对"
        )
    # ── 第 141 条：模板用 biblatex 时，natbib/gbt7714 包行不迁 + 正文命令改写 ──
    if pre_plan.replaced_packages:
        body, n_natbib = PRE.rewrite_natbib_commands(body)
        show = "、".join(pre_plan.replaced_packages)
        say(f"   biblatex 取代 {show}：包行未迁移；正文 natbib 引用命令改写 {n_natbib} 处")
        warnings.append(
            f"模板已用 biblatex，作者 {show} 的包行未迁移，正文 natbib 引用命令已改写为"
            f" biblatex 等价命令（{n_natbib} 处）——请核对引用样式（圆括号/叙述式）"
        )
    # ── 第 141 条：与模板已加载宏包重合同名命令的作者宏包不迁（bbding / marvosym）──
    if pre_plan.conflicts:
        show = "；".join(pre_plan.conflicts)
        say(f"   ⚠ 与模板宏包冲突、未迁移：{show}")
        warnings.append(
            f"以下作者宏包与模板已加载宏包重合同名命令，未迁移：{show}。"
            "若正文用到该宏包的专有命令，编译会报 Undefined control sequence，请按需人工补"
        )

    say("③ 搬运元数据")
    missing: list[str] = []
    src_macros: dict = {}
    # 真正从元数据源搬进来的字段 → 值（下面判「未识别」用）
    moved_vals: dict[str, str] = {}
    if os.path.exists(meta_src):
        src_macros = parse_macros(meta_text)
        moved = 0
        _slots = editorial_slots(tpl_fields)
        _single = _slots["grants"] and _slots["grants"] == _slots["thanks"]
        # 单槽模板（英文）下 \mygrants/\mythanks 共用一格：先收齐再一次性写，
        # 保证「既有致谢在前、基金在后」的顺序与去重与 meta 通道完全一致，
        # 也不受源稿里两个宏的先后顺序影响。
        _single_vals: dict[str, list[str]] = {"thanks": [], "grants": []}
        for name, m in src_macros.items():
            # 书评首页由样式读取这两个槽位，即使正文没有直接引用也要迁移。
            if not name.startswith("my") and name not in ("reviewbooktitle", "reviewbooktitleEN"):
                continue
            if name not in tpl_fields:
                # 源稿写的是 \mygrants、模板却只有 \mythanks（英文标准模板）：
                # 直接跳过等于丢基金（P1）。并进唯一那个槽，且与模板现值拼接去重。
                if not (_single and name in ("mygrants", "mythanks")):
                    continue
            val, notes = clean_field_value(name, m.value)
            for n in notes:
                say(f"   · {n}")
            explicit_null = name == "reviewbooktitleEN" and val == "null"
            if val.strip() in ("", "null") and not explicit_null:
                continue
            if _single and name in ("mygrants", "mythanks"):
                _single_vals["grants" if name == "mygrants" else "thanks"].append(val)
                continue
            if explicit_null:
                # set_field 会跳过 null，但源稿可用它关闭自定义骨架的中译版默认值。
                tpl = replace_macro_value(tpl, name, val)
            else:
                tpl = set_field(tpl, name, escape_metadata_value(val))
            moved_vals[name] = val
            moved += 1
        if _single and (_single_vals["grants"] or _single_vals["thanks"]):
            _slot = _slots["grants"]
            _group = join_slot_text(live_field_value(tpl, _slot),
                                    *(_single_vals["thanks"] + _single_vals["grants"]))
            if _group and _group.strip() != live_field_value(tpl, _slot).strip():
                tpl = set_field(tpl, _slot, escape_metadata_value(_group))
                moved_vals[_slot] = _group
                moved += 1
        say(f"   搬入 {moved} 个字段")
    else:
        warnings.append(f"元数据源不存在，所有字段留空：{meta_src}")
    # 编辑侧字段（卷期页）作者稿里没有，需人工或从期目录读取
    for f in ("myvolnumber", "myissnumber", "mypubyear", "myfirstpage", "mylastpage", "mypages"):
        if f not in src_macros or src_macros[f].is_null:
            missing.append(f)
    ed = editorial_fields(meta)
    # 基金/致谢按模板实际槽位写入（中文 mygrants+mythanks 分离；英文并进 mythanks），
    # 与模板现值和 meta 致谢拼接去重；其余出版信息仍走 editorial_fields()。
    # 返回值是**真正 set_field 成功**的槽名——日志按它统计，不再按 ed 条数虚报。
    tpl, _ed_wrote = apply_editorial_fields(tpl, meta, tpl_fields=tpl_fields)
    missing = [f for f in missing if f not in ed]
    if _ed_wrote:
        say(f"   填入出版信息 {len(_ed_wrote)} 项：{'、'.join(_ed_wrote)}")
    # P1 返工：编辑侧数据（如 --grants/--thanks）有值但模板无槽时，apply 静默跳过；
    # 同 Word 通道，必须如实告警，避免先删源内容再静默丢基金。
    warnings.extend(editorial_missing_slot_notes(tpl_fields, meta, _ed_wrote))
    if missing:
        warnings.append("以下编辑侧字段需人工填写：" + "、".join(missing))

    # ── B-276：标准 LaTeX 前言回退（源稿一个 \\my* 都搬不到时）──────────────
    # 本刊模板用 \\my* 宏；普通 article 来稿只有 \\title{}/\\author{}/
    # \\begin{abstract}/「关键词：」行。仅当上面**完全没有**搬进任何 my* 字段时，
    # 才用 texfront 保守解析标准前言并填模板已有槽位（识别不了就留空走占位符）。
    # 模板 my* 永远优先：有 my* 的模板稿/来稿在这里一个字段都不会动 → 产物逐字节不变。
    # 放在 override_fields()/structured_fields() 之前：--metadata-json > 旧覆盖参数 >
    # 元数据文件 > 源稿解析 的既有优先级不变（后写的覆盖这里识别的值）。
    if meta_text and not any(name.startswith("my") for name in moved_vals):
        try:
            from .texfront import parse_tex_frontmatter
            _front = parse_tex_frontmatter(meta_text)
        except Exception as _exc:  # 解析器意外不得让整篇转换失败
            _front = None
            warnings.append(f"标准 LaTeX 前言解析异常（已忽略）：{_exc}")
        if _front is not None:
            _tex_fields: list[str] = []
            # 按模板实际槽位落值：中文模板 grants→\mygrants、thanks→\mythanks 各自写入
            # （与改动前逐字节相同）；英文模板只有 \mythanks 一槽，基金并进去。
            _tv = _front.template_values(tpl_fields)
            _slots = editorial_slots(tpl_fields)
            if _slots["grants"] and _slots["grants"] == _slots["thanks"]:
                _slot = _slots["grants"]
                _merged = join_slot_text(live_field_value(tpl, _slot), _tv.get(_slot))
                if _merged:
                    _tv[_slot] = _merged
                else:
                    _tv.pop(_slot, None)
            for _name, _val in _tv.items():
                if _name not in tpl_fields or _val.strip() in ("", "null"):
                    continue
                tpl = set_field(tpl, _name, escape_metadata_value(_val))
                moved_vals[_name] = _val
                _tex_fields.append(_name)
            # ── F6：多作者 / 多单位（SN、authblk 等别家文档类的 \author[2]/\affil[2]）──
            # 槽位名只在这里拼：`_ORDINALS`/`_AUTHOR_MACRO` 是本模块唯一的序数词来源，
            # texfront 只交列表（authors/author_affiliations），不碰槽位命名。
            # 只填「模板真有的槽」且「还没被写过」的位置，第 1 位作者仍由上面的
            # TEMPLATE_FIELDS 落 myfirstauthor（单作者稿这里一条都不写）。
            _multi_authors = getattr(_front, "authors", ())
            _multi_affils = getattr(_front, "author_affiliations", ())
            for _idx, _word in enumerate(_ORDINALS):
                if _idx == 0 or _idx >= len(_multi_authors):
                    continue
                _name = _AUTHOR_MACRO(_word)
                if _name in tpl_fields and not is_parsed(moved_vals.get(_name), _name, tpl_defaults):
                    _val = _multi_authors[_idx]
                    tpl = set_field(tpl, _name, escape_metadata_value(_val))
                    moved_vals[_name] = _val
                    _tex_fields.append(_name)
                _aname = f"my{_word}affiliation"
                _aval = _multi_affils[_idx] if _idx < len(_multi_affils) else ""
                if (_aval and _aname in tpl_fields
                        and not is_parsed(moved_vals.get(_aname), _aname, tpl_defaults)):
                    tpl = set_field(tpl, _aname, escape_metadata_value(_aval))
                    moved_vals[_aname] = _aval
                    _tex_fields.append(_aname)
            # 认出来了却对不上任何作者槽位的单位：如实告警，不猜它属于谁（F6 要求）。
            _unmapped = getattr(_front, "unmapped_affiliations", None)
            _unmapped = _unmapped() if callable(_unmapped) else ()
            if _unmapped:
                warnings.append(
                    "源稿里还有未能对应到作者的作者单位（模板无对应槽位，未写入）："
                    + "；".join(_unmapped) + "。请在模板里手工补到对应作者的"
                    " affiliation 字段")
            if _tex_fields:
                say(f"   标准 LaTeX 前言识别 {len(_tex_fields)} 个字段："
                    f"{'、'.join(_tex_fields)}")

    is_en = "mytitleCN" in tpl_fields
    if review is not None:
        _review_title = review.title + (r"\\" + review.subtitle if review.subtitle else "")
        for key, value in (("mytitle", _review_title), ("myrunningtitle", review.title),
                           ("myfirstauthor", review.author),
                           ("myfirstaffiliation", review.affiliation), ("myfirstemail", review.email)):
            if value:
                tpl = set_field(tpl, key, escape_metadata_value(value))
                moved_vals[key] = value

    # ── 手工覆盖：非空值优先于旧稿里的元数据（--title-cn / 界面输入）──
    ov, unknown_keys = override_fields(overrides, is_en)
    if unknown_keys:
        warnings.append("overrides 里有未识别的键（本次忽略）：" + "、".join(unknown_keys))
    dropped = [k for k in ov if k not in tpl_fields]
    if dropped:
        warnings.append("手工覆盖对应的模板字段不存在，本次忽略：" + "、".join(dropped))
    ov = {k: v for k, v in ov.items() if k in tpl_fields}
    for k, v in ov.items():
        tpl = set_field(tpl, k, escape_metadata_value(v))
        moved_vals[k] = v
    if ov:
        say(f"   手工覆盖 {len(ov)} 个字段：{'、'.join(ov)}")

    # ── 结构化人工元数据（--metadata-json，批63b）：优先级最高 ──
    #    人工 JSON > 旧 7 个覆盖参数 > --metadata 元数据文件 > 源稿解析；
    #    非空值才写、空值不覆盖；显式给的值不再被占位符覆盖。
    structured_keys: set[str] = set()
    structured_pairs: tuple[tuple[str, str], ...] = ()
    if structured:
        _sf, structured_pairs, _sw, _n_sa = structured_fields(
            structured, is_en, tpl_fields, escape=False)
        clash = sorted(set(ov) & set(_sf))
        if clash:
            warnings.append(
                "同时给出 --title-cn 等手工覆盖与 --metadata-json：以下字段以 "
                "--metadata-json 为准：" + "、".join(clash))
        for k, v in _sf.items():
            tpl = set_field(tpl, k, escape_metadata_value(v))
            moved_vals[k] = v
        structured_keys = set(_sf)
        if _sf:
            say(f"   人工元数据：写入 {_n_sa} 位作者 / {len(_sf)} 个模板字段")
        warnings.extend(_sw)
        # R4（Lead 拍板）：JSON 作者数少于源稿时**不清空**后续槽位，只提示。
        _n_slots = coauthor_slot_count(moved_vals)
        if _n_slots > _n_sa:
            warnings.append(
                f"人工元数据只给了 {_n_sa} 位作者，但源稿/元数据里还有第 "
                f"{_n_slots} 位作者的槽位：未声明的后续作者保持原样，请核对")

    # ── 必填字段解析不出来 → 写占位符 + 警告，不许留模板默认值 ──
    #    清单 = 文章级/第一作者字段 + 「确实存在的合著者」的单位与邮箱
    undetected: list[str] = []
    undetected_pairs: list[tuple[str, str]] = []
    _cand = list(REQUIRED_FIELDS["en" if is_en else "zh"])
    _cand += list(coauthor_fields(moved_vals))
    _seen = {n for n, _ in _cand}
    for _p in structured_pairs:
        if _p[0] not in _seen:
            _cand.append(_p)
            _seen.add(_p[0])
    for name, label in article.required(_cand, article_type):
        if name in structured_keys:
            continue
        if name not in tpl_fields:
            continue
        if is_parsed(moved_vals.get(name), name, tpl_defaults):
            continue
        tpl = set_field(tpl, name, missing_placeholder(name, label))
        undetected.append(label)
        undetected_pairs.append((label, name))
    if undetected:
        say(f"   ⚠ 未识别 {len(undetected)} 个字段，已在产物中写占位符：{'、'.join(undetected)}")
        warnings.append(missing_note(undetected))

    say("④ 搬运自定义命令（正文依赖，漏搬会编译失败）")
    # 第 120 条：先取正文（`.tex` 多文件稿先展开 \input/\include），再判「哪些宏正文
    # 真的用得到」——没用到的定义不搬（07 Fang_Wang 的 \ar 就是这样避开 xy 冲突的），
    # 与模板/宏包重名的宏自动改名（\prop → \slcnprop），正文同步改。
    # 第 130 条：**正文区**（\begin{document} 之后）的自定义定义不迁移——正文整段
    # 照搬已经带着它们；再从 meta_text 里搬一遍会在产物里重复定义（\newcommand 直接
    # `already defined`）。纯正文稿（没有 \begin{document}）仍按全文收，保持旧行为。
    macro_scope = (
        PRE.source_preamble(meta_text)
        if "\\begin{document}" in meta_text
        else meta_text
    )
    # 第 143 条：只收**顶层** new/renewcommand（环境体里的定义属于该环境，抽到全局会
    # 变成悬空名——`\newenvironment{claimproof}{…\renewcommand{\qedsymbol}…}{}` 被
    # 改名成 \slcnqedsymbol 就是历史缺陷）；收集器据此把环境体定义排除在外。
    custom = PRE.collect_top_level_custom_macros(macro_scope)
    # 第 143 条：判「模板已有」只看**顶层**定义。`tpl` 里已经插入了迁入的
    # `\newenvironment{claimproof}{…\renewcommand{\qedsymbol}…}`——环境体里的局部
    # 名字若被算成"模板已有"，作者同名顶层定义会被改名，改名后环境体又含新名，
    # `insert_custom_macros` 再把顶层定义判重丢弃 → 产物只剩悬空名。
    existing_names = (
        PRE.defined_names_outside_containers(tpl)
        | PRE.defined_names_outside_containers(sty_text)
    )
    # 第 130 条：本地支撑文件搬进来的同名宏**不算冲突**——作者前言里的 `\renewcommand`
    # 本来就是覆盖旧 sty 的那个定义（旧稿编译时也是这个先后顺序）。把它排除在改名判据外，
    # 前言里的重定义按 TeX 顺序自然覆盖；否则会被改名成一个没人用的新名字（语义丢失）。
    existing_names -= {name for name, _origin in pre_plan.local_definitions}
    # 可达文本 = 正文 + 已搬进模板的元数据字段值 + 已迁移的前言定义体：
    # 只管正文会漏掉「宏只用在摘要/题名里」的稿（会 undefined），2026-10-17 评审指出。
    reach = "\n".join(
        [body]
        + list(moved_vals.values())
        + list(pre_plan.lines)
    )
    selected, renames = PRE.select_custom_macros(custom, reach, existing_names)
    if renames:
        body = PRE.apply_renames(body, renames)
        # 元数据字段值/前言定义体已在 tpl 里 → 整份模板同步改名（词边界，不碰 \proposal 等）
        tpl = PRE.apply_renames(tpl, renames)
        warnings.append(
            "宏名冲突，已自动改名（正文与定义同步）："
            + "、".join(f"\\{o} → \\{n}" for o, n in renames.items())
        )
    renamed_macros = []
    for kind, name, src in selected:
        new_name = renames.get(name, name)
        snippet = PRE.apply_renames(src, renames)
        if new_name != name and kind == "renewcommand":
            # 改成新名字后模板里没有它，\renewcommand 会 undefined → 降为 \newcommand
            snippet = re.sub(r"^\s*\\renewcommand", r"\\newcommand", snippet, count=1)
            kind = "newcommand"
        renamed_macros.append((kind, new_name, snippet))
    tpl, added = insert_custom_macros(tpl, renamed_macros)
    with _obs.migration.guard():
        _obs.migration.macros(macro_scope, custom, selected, renames, added)
    say(f"   新增自定义命令 {len(added)} 个：{'、'.join(added) if added else '（无）'}")
    if len(custom) > len(selected):
        kept = {name for _kind, name, _src in selected}
        skipped = [name for _kind, name, _src in custom if name not in kept]
        say(f"   · 正文未用到、未搬：{len(skipped)} 个（{'、'.join(skipped)}）")

    say("⑤ 迁移正文")
    if expanded_inputs:
        say(f"   多文件正文源：已展开 {expanded_inputs} 处 \\input/\\include")
    # ── 第 130 条：正文区的自定义定义（不迁移，只提示）+ 定义缺失预检 ──
    # 正文是整段照搬的，正文里的定义本来就跟着走；但按本刊惯例定义该放导言区，
    # 所以只打一行提示、不做任何猜测性搬动。
    body_defs = PRE.scan_support_definitions(body)
    if body_defs:
        say(f"   正文里出现 {len(body_defs)} 处自定义定义（保留原样，建议移到导言区）")
    missing_envs = PRE.missing_environments(
        body, tpl + "\n" + sty_text, {d.name for d in body_defs}
    )
    if missing_envs:
        show = "、".join(missing_envs[:12]) + (" …" if len(missing_envs) > 12 else "")
        say(f"   ⚠ 定义缺失预检：正文用到的环境在「模板+迁移结果」里找不到定义：{show}")
        warnings.append(
            "定义缺失预检：正文用到的环境在「模板+迁移结果」里找不到定义："
            f"{show}（宏包自带的环境纯离线无法核对，可能误报；**不阻断出稿**，"
            "若编译报 Environment … undefined 请人工核对）"
        )
        # 第四十五批 A：已知对应宏包的环境给出**具体建议**；源稿没提供包时只提示，
        # 绝不替作者无脑加包（86-05 的 algorithm 已按源稿旧 .sty 迁移；这里兜底其余）。
        _env_hints = [
            e + " → " + " / ".join(
                "\\usepackage{" + _p + "}" for _p in PRE.ENV_PACKAGE_HINTS[e]
            )
            for e in missing_envs if e in PRE.ENV_PACKAGE_HINTS
        ]
        if _env_hints:
            warnings.append(
                "定义缺失预检（可修）：以下环境需要对应宏包，但模板与源稿均未加载："
                + "；".join(_env_hints)
                + "。若作者源稿确实没提供，请人工确认后再加包（不要无脑加）"
            )
    say(f"   正文 {len(body)} 字符")
    if breakable_algorithm:
        body = _to_breakable_algorithms(body)
        say("   algorithm 去浮动：algorithm → breakablealgorithm（可选开关，默认关）")
    tpl = article.prepare_template(tpl, article_type, review)
    tpl = insert_body(tpl, body)
    if breakable_algorithm:
        tpl = _inject_breakable_algorithm_def(tpl)
    if _post_bib_tail:
        tpl = _insert_post_bibliography(tpl, _post_bib_tail)
        say(f"   参考文献后内容迁移：附录/致谢 {len(_post_bib_tail)} 字符"
            "（源稿 \\printbibliography 之后）")

    say("⑥ 套用预校正规则")
    res = R.apply_rules(tpl, lang=lang, safe_only=True)
    tpl = res.text
    hit_total = sum(res.applied.values())
    say(f"   自动修复 {hit_total} 处，涉及 {len(res.applied)} 条规则")
    for rid, n in sorted(res.applied.items(), key=lambda x: -x[1]):
        say(f"   · {rid:24s} ×{n}")

    # ZH-08 连接号：LaTeX 通道未接自动改，只提示人工判断（第四十三批）。
    #    ⚠️ 纯日志，异常绝不阻断出稿（与 ⑤′ 自动改同一纪律）。
    #    提示刻意在 ⑥′ 自动改**之前**运行：报的是「初排尚未动手时」的命中，
    #    自动改之后仍残留的（如白名单外/歧义项）才由编辑按提示判断。
    if dash_hints and lang == "zh":
        try:
            _report_dash_hints(tpl, lang, say)
        except Exception as e:  # noqa: BLE001
            warnings.append(f"ZH-08 连接号提示未执行（不影响出稿）：{type(e).__name__}: {e}")

    # 第四十四批④：B 类可发现性提示（初排阶段可见；纯日志、产物逐字节不变）
    if bib_zero_cites_hints:
        _n_bib_tex = 0
        if bib_path:
            try:
                _n_bib_tex = len(re.findall(
                    r"@\w+\{",
                    open(bib_path, encoding="utf-8", errors="replace").read(),
                ))
            except OSError:
                _n_bib_tex = 0
        _n_end_list = (len(doc.refs) if doc.refs
                       else len(doc.ref_key_by_num)) if "doc" in locals() else 0
        try:
            _report_bib_zero_cites(tpl, _n_bib_tex, say, warnings, log,
                                   n_end_list=_n_end_list)
        except Exception as e:  # noqa: BLE001
            warnings.append(f"B 类提示未执行（不影响出稿）：{type(e).__name__}: {e}")

    # ⑥′（B-278）一校可自动修子集：LaTeX 通道同样默认套用（只改产物、不碰源稿）。
    #    位置在提示之后、写盘之前：ZH-08 dash hints 报的是初排前命中（见上），
    #    这里改完才落盘，audit 也按最终产物重算。
    #    ⚠️ 失败绝不阻断出稿：只写 warning，产物照常生成（编辑宁可多检查，不能没稿）。
    _pf: dict[str, int] = {}
    if proof_autofix:
        try:
            tpl, _pf = apply_proof_autofix(tpl, lang)
        except Exception as e:  # noqa: BLE001
            warnings.append(f"一校可自动改子集未执行（不影响出稿）：{type(e).__name__}: {e}")
        else:
            if _pf:
                say(f"   一校可自动改子集补齐 {sum(_pf.values())} 处")
                for rid, n in sorted(_pf.items(), key=lambda x: -x[1]):
                    say(f"   · {rid:24s} ×{n}")

    audit = R.audit(tpl, lang=lang)

    # P02R R01/R02（LaTeX 通道）：最终不会产出 reference.bib 时才删悬空声明；
    # 新 tex + 旧 PDF + 未请求编译 → 写盘前报错（判据与 Word 通道一致）。
    # ⚠️ 判据必须是「最终是否写 reference.bib」：无 .bib 但源稿有手写 \bibitem 时，
    #    下面 B-233 分支会自动生成 reference.bib，此时声明必须保留（否则 PDF 丢书目）。
    _bi = None
    if not bib_path and bibitem_convert.enabled() and bibitem_convert.looks_like_bibitems(raw_body):
        _bi = bibitem_convert.convert(raw_body)
    _bib_will_exist = bool(bib_path) or (_bi is not None and bool(_bi.entries))
    if not _bib_will_exist:
        tpl, _bib_decl_dropped = drop_dangling_reference_bib_decl(tpl)
        if _bib_decl_dropped:
            say("   未找到参考文献库：已移除 tex 中指向不存在的 reference.bib 的 "
                "\\addbibresource 声明（避免清理预检报「引用缺失」）")
    guard_stale_pdf(tpl, out_dir, basename, compile_requested)

    say("⑦ 写出文件")
    os.makedirs(out_dir, exist_ok=True)
    # 第 121 条：正文 `\includegraphics` 引用的图片从源目录复制进产物目录，
    # 否则 LaTeX 通道产物一定编译失败（04 Yang_Liu 真稿）。
    gfx = copy_referenced_graphics(
        body, meta_text, os.path.dirname(os.path.abspath(body_path)), out_dir, warnings
    )
    if gfx:
        say(f"   复制正文引用图片 {len(gfx)} 个：{'、'.join(gfx[:8])}")
    tex_path = os.path.join(out_dir, f"{basename}.tex")
    # 原子写 + 旧版备份（UI 方案第 4 件）: 产物可能被反复覆盖
    from .fsutil import atomic_write as _atomic_write
    _atomic_write(tex_path, tpl, newline="\n", log=say)
    say(f"   {P.rel(tex_path)}")
    # A2B-6：写出后以 `tpl.encode("utf-8")`（newline="\n" 无平台替换）为预期字节，
    # 读取磁盘字节逐字节比对；一致才认领本轮候选并标记绑定，不一致留空且标证据不完整。
    # 只读磁盘、不写任何额外文件；外部篡改绝不认领。
    _expected_bytes = tpl.encode("utf-8")
    try:
        with open(tex_path, "rb") as _fh:
            _disk_bytes = _fh.read()
    except OSError:
        _disk_bytes = None
    if _disk_bytes == _expected_bytes:
        _obs.candidate_sha256 = _sha256(_expected_bytes)
        _obs.binding_verified = True
        with _obs.migration.guard():
            _obs.migration.compare(tpl, sty_text, tpl_sel.sty_name)
    else:
        _obs.candidate_sha256 = None
        _obs.binding_verified = False
        _obs.incomplete = True
        _obs.migration.incomplete = True

    counts = _obs.migration.counts
    if counts:
        say(f"   前言迁移审计：观察 {counts['observed']} 项，候选未见 {counts['absent']} 项，"
            f"其中计划迁入 {counts['missing_imports']} 项，样式提供 {counts['style_provided']} 项，"
            f"重排 {counts['reordered']} 项，未识别 {counts['unrecognized']} 项"
            + ("（观察不完整）" if _obs.migration.incomplete else ""))
    elif _obs.migration.incomplete:
        say("   前言迁移审计：观察不完整")

    used_keys = extract_bibkeys_from_body(body)
    bib_out = None
    if bib_path:
        from .bibnorm import normalize_bib

        bib_text = open(bib_path, encoding="utf-8", errors="replace").read()
        # B-189：正式发表条目不写/不印 url+doi，未出版/在线资源保留（RULES §四.10）
        bib_text, notes = normalize_bib(bib_text, strip_urls=True)
        bib_out = os.path.join(out_dir, "reference.bib")
        _atomic_write(bib_out, bib_text, newline="\n", log=say)
        say(f"   {P.rel(bib_out)}（{len(notes)} 处规范化）")

        have = set(re.findall(r"@\w+\{([^,]+),", bib_text))
        lack = used_keys - have
        if lack:
            warnings.append(f"正文引用但 bib 里没有的键 {len(lack)} 个：" + "、".join(sorted(lack)[:8]))
    else:
        # B-233：源目录没有可用 .bib，但源稿（剥注释后）有手写 \bibitem →
        # 自动转成 reference.bib（仍走上面唯一写点 `out_dir/reference.bib`）。
        # 触发不限于正文有引用键；有 .bib 的默认路径在上面，一个字节不变。
        # _bi 在写 tex 前已算好（R01 判据需要知道这次会不会产出 reference.bib）。
        if _bi is not None and _bi.entries:
            from .bibnorm import normalize_bib

            bib_text, notes = normalize_bib(_bi.bib_text, strip_urls=True)
            bib_out = os.path.join(out_dir, "reference.bib")
            _atomic_write(bib_out, bib_text, newline="\n", log=say)
            say(f"   {P.rel(bib_out)}（由 \\bibitem 自动转换 {_bi.n_parsed} 条，"
                f"{len(notes)} 处规范化）")
            warnings.append(bibitem_convert.WARNING_AUTO)
            warnings.extend(_bi.warnings)
            have = set(re.findall(r"@\w+\{([^,]+),", bib_text))
            lack = used_keys - have
            if lack:
                warnings.append(
                    f"正文引用但自动转换的 reference.bib 里没有的键 {len(lack)} 个："
                    + "、".join(sorted(lack)[:8]))
        elif used_keys:
            warnings.append(
                f"源目录没有 .bib：正文有 {len(used_keys)} 个引用键，未生成 reference.bib"
                "（LaTeX 稿的参考文献库通常随稿提交；请向作者补要，或用「已有的 .bib」指定）"
            )

    sty_out = os.path.join(out_dir, os.path.basename(tpl_sel.sty))
    shutil.copy2(tpl_sel.sty, sty_out)
    say(f"   {P.rel(sty_out)}")

    return BuildResult(
        tex_path=tex_path,
        bib_path=bib_out,
        sty_path=sty_out,
        template=T.describe(tpl_sel),
        log=log,
        rule_hits={**res.applied, **_pf},
        audit=audit,
        warnings=warnings,
        missing_fields=missing,
        undetected_fields=undetected_pairs,
        bib_keys_used=extract_bibkeys_from_body(body),
        expanded_inputs=expanded_inputs,
        body_text=str(body or ""),
        planning_evidence=_obs.to_display(),
    )


def editorial_fields(meta: dict | None, *, grants_slot: str = "mygrants") -> dict[str, str]:
    """编辑侧**出版信息** → 模板字段。

    这些信息作者稿里没有、工具也推不出来。缺了它们的后果很显眼（09 Jiawei_Zhong 实测）：
    每页页眉都是「逻辑学研究 xxxx 年第 x 期，1–10」，而人工成品是
    「逻辑学研究 2026 年第 5 期，137–152」——两份 PDF「看起来不一样」主要就是这个。

    支持的值：
      vol/issue/year   卷号、期号、出版年
      pages            `137-152`（起止页 → 自动算 mypages = 152-137+1 = 16，与人工成品一致）
                       或只给单页 `137`（此时 mypages 留空，编译后可据 PDF 页数补）
      received         收稿日期
      editor           责任编辑（只给姓名即可，会自动包成 `{\\bf （责任编辑：XXX）}`）
      grants           基金项目（中文模板落 `mygrants`；英文模板没有这个槽，只能并进
                       `mythanks`，由 `grants_slot` 决定。绝不写模板里不存在的宏）
    """
    m = {k: (v or "").strip() for k, v in (meta or {}).items()}
    out: dict[str, str] = {}
    if m.get("vol"):
        out["myvolnumber"] = m["vol"]
    if m.get("issue"):
        out["myissnumber"] = m["issue"]
    if m.get("year"):
        out["mypubyear"] = m["year"]
    pg = m.get("pages", "")
    if pg:
        mm = re.fullmatch(r"\s*(\d+)\s*[-–—~]\s*(\d+)\s*", pg)
        if mm:
            first, last = int(mm.group(1)), int(mm.group(2))
            out["myfirstpage"] = str(first)
            out["mylastpage"] = str(last)
            out["mypages"] = str(last - first + 1)
        elif pg.strip().isdigit():
            out["myfirstpage"] = pg.strip()
    if m.get("received"):
        out["receiveddate"] = m["received"]
    if m.get("editor"):
        e = m["editor"]
        out["myeditor"] = e if "责任编辑" in e else "{\\bf （责任编辑：%s）}" % e
    if m.get("grants"):
        out[grants_slot or "mygrants"] = m["grants"]
    return out


def apply_editorial_fields(tpl: str, meta: dict | None, *,
                           tpl_fields) -> tuple[str, list[str]]:
    """写编辑侧出版信息（含基金项目/致谢），返回 (新模板, 真正写成功的槽名)。

    基金/致谢的落点由模板决定（见 `latex.editorial_slots()`）：
      · 中文模板有 `\\mygrants` + `\\mythanks` 两槽 → 各自逐字写入，绝不合并；
      · 英文模板只有 `\\mythanks` 一槽 → 基金必须并进去，并与模板现值、meta 致谢
        **拼接去重**（`\\mythanks` 在 SLEN.sty 里排成标题的 `\\thanks` 脚注）。
    绝不写模板里不存在的宏：英文模板没有 `\\mygrants`，凭空写等于丢字段。

    日志按这里返回的槽名统计——以前按 `editorial_fields()` 条目数上报，被
    `if k in tpl_fields` 静默跳过的槽也算进去，等于虚报。
    """
    fields = set(tpl_fields or ())
    slots = editorial_slots(fields)
    gslot, tslot = slots["grants"], slots["thanks"]
    m = meta or {}
    grants = str(m.get("grants") or "").strip()
    thanks = str(m.get("thanks") or "").strip()

    # 其余出版信息（卷/期/年/页/收稿日期/责任编辑）与基金无关，沿用既有映射。
    ed = editorial_fields(m, grants_slot=gslot or "mygrants")
    ed.pop("mygrants", None)
    ed.pop("mythanks", None)
    planned: dict[str, str] = {k: v for k, v in ed.items() if k in fields}

    if gslot and gslot != tslot:  # 中文模板：两槽分离，逐字写入（行为不变）
        if grants:
            planned[gslot] = grants
        if thanks and tslot:
            planned[tslot] = thanks
    elif gslot:  # 英文模板：基金与既有致谢共用一个 mythanks，拼接去重
        if grants or thanks:
            merged = join_slot_text(live_field_value(tpl, gslot), thanks, grants)
            if merged:
                planned[gslot] = merged

    wrote: list[str] = []
    for k, v in planned.items():
        if not k or not v:
            continue
        try:
            tpl = set_field(tpl, k, escape_metadata_value(v))
        except KeyError:
            continue
        wrote.append(k)
    return tpl, wrote


def editorial_missing_slot_notes(tpl_fields, meta: dict | None,
                                 wrote=None) -> list[str]:
    """模板没有基金/致谢槽位、值却存在时，给出「内容未写入」的告警（P1 返工）。

    `apply_editorial_fields()` 只写模板里**真实存在**的宏（绝不凭空造
    `\\mygrants`）。自定义骨架可能连 `\\mythanks` 都没有，此时 grants/thanks
    整段留在 meta 里没落盘。从前调用方只看「有没有值」，照样打
    「填入出版信息 N 项」「基金项目：从作者信息脚注/正文填入…」，等于**先把源内容
    丢掉、再谎报成功**。这里把「有值但没槽位/没写成功」如实报成 warnings，
    由调用方决定文案；没有任何内容丢失时返回空列表（无值不误报）。
    """
    slots = editorial_slots(tpl_fields)
    wrote_set = set(wrote or ())
    notes: list[str] = []
    for key, label in (("grants", "基金项目"), ("thanks", "致谢")):
        val = str(((meta or {}).get(key)) or "").strip()
        if not val:
            continue
        slot = slots.get(key) or ""
        if slot and slot in wrote_set:
            continue
        notes.append(f"模板没有{label}槽位，以下内容未写入，请人工处理：{val[:40]}")
    return notes


# ── 第四十六批②：LaTeX 稿「参考文献之后的内容」（附录/致谢）迁移 ────────────
# `sources.extract_body_text()` 会**截到参考文献之前**（第 121 条：\bibliographystyle
# 等要留在正文外）。副作用：作者把附录写在 `\printbibliography` 之后时，整段附录被
# 静默丢掉 —— 86-05 Wei_Qiu 实测丢了 3 个附录小节（人工 26 页 vs 生成 20 页，
# 正文文本只有人工的 66.7%）。这里把「参考文献命令之后到 \end{document}」的内容
# 取出来，插到模板自己的 `\printbibliography` 之后（表格/公式等原样保留）。
# 纪律：只在**确实有非注释内容**时生效；Word 通道与无附录稿逐字节不变。
_LATEX_BIB_MARKERS = (
    "\\printbibliography",
    "\\bibliographystyle",
    "\\bibliography{",
    "\\begin{thebibliography}",
)


def _active_find(text: str, needle: str, start: int = 0) -> int:
    r"""查找 `needle` 的**非注释行**出现位置（行首 `%` 视为注释；找不到返回 -1）。

    第四十六批回归（86-05 实测）：源稿在注释里贴了 biblatex 迁移示例
    （`%\bibliographystyle{…}` / `%\begin{thebibliography}` / `%\bibitem …`），
    旧实现 `body.find()` 命中注释里的 `\bibliographystyle` → 把「参考文献之后」的
    起点定在注释区，再被防御性 `\bibitem` 检查判空 → **附录整段不迁移**（页数回退）。
    这里只认非注释位置的标记。
    """
    pos = text.find(needle, start)
    while pos >= 0:
        line_start = text.rfind("\n", 0, pos) + 1
        if not text[line_start:pos].lstrip().startswith("%"):
            return pos
        pos = text.find(needle, pos + len(needle))
    return -1


def _latex_post_bibliography_tail(raw: str) -> str:
    r"""源稿 `.tex` 里「第一个参考文献命令**之后**」的内容（去注释/空行后非空才返回）。"""
    i = raw.find("\\begin{document}")
    body = raw[i + len("\\begin{document}"):] if i >= 0 else raw
    j = len(body)
    bib_env_end = -1
    for mk in _LATEX_BIB_MARKERS:
        k = _active_find(body, mk)
        if 0 <= k < j:
            j = k
            if mk == "\\begin{thebibliography}":
                bib_env_end = _active_find(body, "\\end{thebibliography}", k)
    if j < 0:
        return ""
    if bib_env_end >= 0:
        # 第四十六批回归（89-05 实测）：源稿用**手写 thebibliography**（15 个 \bibitem）。
        # 旧实现把它当参考文献「命令」→ 只去掉 begin 行、把 \bibitem 体整体迁进模板 →
        # 产物有 \bibitem 无环境 → `! Lonely \item`（47 错、rc 2）。
        # 修法：**整环境跳过**，只把 \end{thebibliography} 之后的内容当附录 tail；
        # 找不到 \end（环境不完整）→ 不迁移（保守，绝不搬 bibitem 体）。
        start = bib_env_end + len("\\end{thebibliography}")
        k_end = body.find("\\end{document}", start)
        tail = body[start:k_end] if k_end >= 0 else body[start:]
    else:
        k_end = body.find("\\end{document}", j)
        tail = body[j:k_end] if k_end >= 0 else body[j:]
        nl = tail.find("\n")                 # 去掉参考文献命令所在的那一行
        if nl < 0:
            return ""
        tail = tail[nl + 1:]
    # 4) 先去注释行，再做 \bibitem 防御（注释里的示例不能触发不迁移，86-05 实测）
    _lines = [ln for ln in tail.split("\n") if not ln.strip().startswith("%")]
    _active_tail = "\n".join(_lines)
    if _active_find(_active_tail, "\\bibitem") >= 0 or \
            _active_find(_active_tail, "\\begin{thebibliography}") >= 0:
        return ""
    # 第四十六批回归（88-04/87-1/88-05/89-02/89-06/89-07 + 89-05 实测）：
    # 作者交的「完整模板稿」在 \printbibliography 之后常跟着**模板自带尾部块**
    # （2.8 作者信息 / 2.9 编辑部信息，`\ifthenelse{\equal{\myarticletype}…}` /
    #  `\myfirstauthor`…），88-04 实测迁进产物后与模板尾部重复 → `\mytitleCN` /
    # `\printtitlepageCN` undefined、rc 0→2；89-05 的英文题名/摘要块同理（模板会
    # 自动印，迁了会重复）。这些都不是「附录」——extract_body_text 本来就该截掉。
    # 判据：**只有含 `\appendix` 的 tail 才是真附录**（86-05 实测为 `\appendix` 开头）。
    _appendix_at = _active_find(_active_tail, "\\appendix")
    if _appendix_at < 0:
        return ""
    # B-105（86-05 实测）：`\appendix` 之后若还跟着作者从模板复制的尾部块
    # （2.9 `\myarticletype` 作者信息 / 2.10 `\myeditor` 责任编辑 / 2.11
    # `\mytitleEN` 英文题名页），整段迁到模板 `\printbibliography` 前会与模板
    # 自带的同名块重复（86-05 实测 `\myeditor`、`\printtitlepageEN` 各两处）。
    # 只截断**位于 `\appendix` 之后**的起点：附录本身及其正文必须保留；
    # 锚点在附录之前时一律不动（宁可不截，也不误删附录）。
    _tail_starts = []
    for _anchor in ("\\ifthenelse{\\equal{\\myarticletype}",
                    "\\ifthenelse{\\equal{\\mytitleEN}"):
        _hit = _active_find(_active_tail, _anchor)
        if _hit > _appendix_at:
            _tail_starts.append(_hit)
    _myeditor_at = _active_find(_active_tail, "\\myeditor")
    if _myeditor_at > _appendix_at:
        # 2.10 的起点取它前面最近一个 `\begin{flushright}`（模板里两者紧邻）。
        _flush = _active_tail.rfind("\\begin{flushright}", 0, _myeditor_at)
        if _flush >= 0 and _myeditor_at - _flush < 160:
            _tail_starts.append(_flush)
    if _tail_starts:
        _active_tail = _active_tail[: min(_tail_starts)].rstrip()
    tail = _active_tail
    keep = [ln for ln in tail.split("\n")
            if ln.strip() and not ln.strip().startswith("%")]
    if sum(len(x) for x in keep) < 20:       # 只剩零星命令/空白 → 不迁移
        return ""
    # 附录段首的 `\clearpage`/`\newpage` 在模板里紧跟参考文献之后，会多印一页空白
    keep = [ln for ln in keep if ln.strip() not in ("\\clearpage", "\\newpage")]
    if sum(len(x) for x in keep) < 20:
        return ""
    return "\n".join(keep).strip("\n")


# ── 第四十八批④（dry-run，可选开关默认关）：algorithm 浮动体 → 可断页环境 ──
# 88-04 人工成品把源稿 3 个 `algorithm` 浮动体改成 `breakablealgorithm`（可跨页、
# 无浮动留白）；人工 tex 里自带该环境定义（不在模板/源稿里）。本开关 = 同一变换：
#   ① `\begin{algorithm}` / `\end{algorithm}` → `breakablealgorithm`；
#   ② 产物导言区注入人工同款环境定义（`\newenvironment{breakablealgorithm}`）。
# **默认关**：不改默认布局行为，等 Lead/用户拍板（dry-run 报告见批48）。
_BREAKABLE_ALGORITHM_DEF = r"""\makeatletter
\newenvironment{breakablealgorithm}
{% \begin{breakablealgorithm}
        \begin{center}
            \refstepcounter{algorithm}% New algorithm
            \hrule height.8pt depth0pt \kern2pt% \@fs@pre for \@fs@ruled
            \parskip 0pt
            \renewcommand{\caption}[2][\relax]{% Make a new \caption
                {\raggedright\textbf{\fname@algorithm~\thealgorithm} ##2\par}%
                \ifx\relax##1\relax % #1 is \relax
                \addcontentsline{loa}{algorithm}{\protect\numberline{\thealgorithm}##2}%
                \else % #1 is not \relax
                \addcontentsline{loa}{algorithm}{\protect\numberline{\thealgorithm}##1}%
                \fi
                \kern2pt\hrule\kern2pt
            }
        }
        {% \end{breakablealgorithm}
        \kern2pt\hrule\relax% \@fs@post for \@fs@ruled
    \end{center}
}
\makeatother
"""


def _to_breakable_algorithms(body: str) -> str:
    r"""把 `algorithm` 浮动体降为 `breakablealgorithm`（保留 caption/label/算法体）。"""
    body = re.sub(r"\\begin\{algorithm\}(\[[^\]]*\])?", r"\\begin{breakablealgorithm}", body)
    return body.replace("\\end{algorithm}", "\\end{breakablealgorithm}")


def _inject_breakable_algorithm_def(template_text: str) -> str:
    r"""导言区（`\begin{document}` 前）插入 breakablealgorithm 环境定义（只插一次）。"""
    if "newenvironment{breakablealgorithm}" in template_text:
        return template_text
    lines = template_text.split("\n")
    for idx, ln in enumerate(lines):
        if ln.strip().startswith("\\begin{document}"):
            lines.insert(idx, _BREAKABLE_ALGORITHM_DEF + "\n")
            return "\n".join(lines)
    return template_text


def _insert_post_bibliography(template_text: str, tail: str) -> str:
    r"""把附录内容插到模板 `\printbibliography` 之后（找不到就插在 `\end{document}` 前）。"""
    lines = template_text.split("\n")
    for idx, ln in enumerate(lines):
        if "\\printbibliography" in ln and not ln.strip().startswith("%"):
            # 与人工成品 tex 顺序一致：附录在参考文献**之前**（86-05 Wei_Qiu.tex 实测）
            lines[idx] = tail.strip("\n") + "\n\n" + ln
            return "\n".join(lines)
    j = template_text.find("\\end{document}")
    if j >= 0:
        return template_text[:j] + "\n" + tail.strip("\n") + "\n" + template_text[j:]
    return template_text.rstrip("\n") + "\n" + tail.strip("\n") + "\n"


# ── 第 76 条：英文元数据第二源用到的字段（顺序 = 日志与合并顺序）──────────────
# 只列**英文字段**：第二源是「英文摘要」docx，中文那套仍旧只认正文 docx，
# 免得把另一份文件的表述混进中文题名/摘要。
EN_SECOND_SOURCE_FIELDS = ("title_en", "subtitle_en", "abstract_en",
                           "author_en", "affiliation_en", "keywords_en")
_EN_FIELD_CN = {
    "title_en": "英文题名", "subtitle_en": "英文副题名", "abstract_en": "英文摘要",
    "author_en": "作者英文名", "affiliation_en": "英文单位", "keywords_en": "英文关键词",
}


def _merge_en_metadata_source(
    doc,
    docx_path: str,
    metadata_path: str | None,
    say,
    warnings: list[str],
) -> list[str]:
    """用第二源（同目录「英文摘要」docx）补正文 docx 里**为空**的英文字段。

    返回实际补入的字段名（空列表 = 没动任何东西）。三条纪律：

    ① **只补空值**：正文 docx 里已有的英文真值（案例 52 的文末英文块）一个字符都不动。
       所有英文字段都已解析出来时**连第二源都不读**。
    ② **判据共用**：文件是不是「英文元数据表」由 `sources.en_metadata_sheet()` 判
       ——它同时排除了纯中文稿（英文字段全空）与同目录的另一篇英文全文稿（有叙述正文）。
       纯中文的第二源 → 英文字段一个都拿不到 → 不补，绝不把中文摘要当英文摘要。
    ③ **不猜**：`metadata_path` 由调用方给出，本函数不搜索任何目录；
       路径不存在/不是 .docx/解析不出英文字段 → 记一条 warning 后原样退出
       （照旧写占位符）。
    """
    from .sources import en_metadata_sheet

    if not metadata_path:
        return []
    if os.path.abspath(metadata_path) == os.path.abspath(docx_path):
        return []

    # ① 先看正文缺什么：一个都不缺 → 第二源连读都不读（第 52 条反例：不许动真值）
    missing = [f for f in EN_SECOND_SOURCE_FIELDS
               if not (getattr(doc, f, "") or "").strip()]
    if not missing:
        return []

    name = os.path.basename(metadata_path)
    if not os.path.exists(metadata_path):
        warnings.append(f"英文元数据第二源不存在，本次忽略：{metadata_path}")
        return []
    if os.path.splitext(metadata_path)[1].lower() != ".docx":
        say(f"   第二源     {name}（不是 .docx，Word 通道不解析，本次忽略）")
        warnings.append(f"英文元数据第二源不是 .docx，本次忽略：{metadata_path}")
        return []

    fields = en_metadata_sheet(metadata_path)
    if not fields:
        say(f"   第二源     {name}（无英文题名/摘要/关键词，本次忽略）")
        warnings.append(
            f"英文元数据第二源里没有可用的英文字段（只有中文？），本次忽略：{name}"
        )
        return []

    filled: list[str] = []
    for f in EN_SECOND_SOURCE_FIELDS:
        v = fields.get(f)
        if not v or not v.strip():
            continue
        if (getattr(doc, f, "") or "").strip():
            continue        # 正文自己已有真值 → 一个字都不动（最重要的反例）
        setattr(doc, f, v)
        filled.append(f)

    have = "、".join(_EN_FIELD_CN.get(f, f) for f in fields)
    say(f"   第二源     {name}（英文元数据表，含：{have}）")
    if filled:
        say(f"   英文元数据补入 {len(filled)} 项："
            + "、".join(_EN_FIELD_CN.get(f, f) for f in filled))
    else:
        say("   正文自带的英文块优先，第二源未改动任何字段")
    return filled


# ── 一校「可自动改」子集接进初排（期 87 P1-6）────────────────────────────
#
# 为什么需要：一校核查（`slcn/proofcheck.py`）把「顿号后紧跟引号」「中文之间的半角
# 逗号/句号/冒号/分号/问叹号」标成 fixable，但**只在一校 --fix 时**才动手；期 87 生成稿
# 实测仍残留 20 处（ZH-06×19 + ZH-01×1），全库初排稿（Word 通道）残留 123 处/29 篇，
# 人工成品这些位置逐处为 0 —— 同一判据在工具内两处实现不一致（笔记仓案例 142 / P1-6）。
#
# 口径（2026-10-28 用户拍板，B-004 / spec b004-zh08-connector）：ZH-08 连接号按新口径
# **默认启用**（小写英文邻/汉字-汉字/数学/命令参数仍静默，不会改错）；其余仍只用窄集
# ZH-01..ZH-06 + ZH-09/14、EN-01..03 中的初排白名单。
# 2026-10-30（B-272 / spec b272-zh12-footnote-space）：ZH-12「句末脚注后补 `\,`」进窄集，
# 初排 Word 通道默认套用（判据在 `proofcheck._zh12_hits()`，支持嵌套花括号）。
# 2026-10-30（B-278 / spec b278-proofcheck-default-autofix-rules-reliability）：窄集扩到
# 一校 `INITIAL_LAYOUT_FIXABLE` 的**安全项**——ZH-09/10/11/14/21 入库；两通道初排
# 默认自动修（`apply_proof_autofix`），LaTeX 通道只改产物、不碰源稿。ZH-10/11 本身
# fixable=False，由 mover 按命中 span 搬位（不再全文乱搬）。
# 2026-10-30（B-280 / spec b280-zh23-guards-a-b）：ZH-23 在守卫 A+B 观察期降为**只报**，
# 移出窄集（17→16）；初排两通道都不再自动改它，一校核查仍把它列入报告。
# Q4（FIX-20261112）v2：ZH-23 守卫复核通过，放回初排自动改（16→17）。
#
# 实现刻意只用 `proofcheck` 的**稳定两参数 API**（`check()` → 过滤 `Report` →
# `apply_fixes(tex, sub)`），不传 rules-docs 新增的 `rule_ids` 参数 → 回滚免疫。
_PROOF_AUTOFIX_IDS: tuple[str, ...] = (
    "ZH-01", "ZH-02", "ZH-03", "ZH-04", "ZH-05", "ZH-06", "ZH-08", "ZH-09",
    "ZH-10", "ZH-11", "ZH-12", "ZH-14", "ZH-21", "ZH-23",
    "EN-01", "EN-02", "EN-03",
)


# ── ZH-08 连接号：默认初排按新口径自动改（2026-10-28 拍板）────────────────
#
# 2026-10-22 的「只提示、不自动分类」口径已被用户 2026-10-28 拍板（m01116/m01132，
# spec `EditToolBox-notes/drafts/specs/b004-zh08-connector.md`，选项 A）取代：
# - 小写 ASCII 字母紧邻的短杠保持（would-反事实 / 3-a / b-数据）；
# - 两侧都是汉字的短杠保持、不报（人名/复合词无法可靠区分，宁可不改）；
# - 其余（大写/缩略语、数字、日期、编号、汉字+数字）→ `\edash `；
# - 数学区/命令参数/URL/DOI/文件名/英文页码保持；`--` 只有中文页码范围走 ZH-09。
# `_autofix_proof` 在初排 ⑤′ 已按 `_PROOF_AUTOFIX_IDS` 改产物；下面的日志提示只报
# **剩余仍需人工确认**的命中（如数学紧邻 `$\phi$-世界`，fixable=False），不再声称「未改字符」。
_DASH_GUIDE = ("人名 / 编号 / 日期 / 字母序号 → 短横 \\edash；"
               "地名 / 路线 / 区间等 → 一字线（——）")


def _dash_hints(tex: str, lang: str) -> list[tuple[int, str]]:
    """收集 ZH-08（中文旁的半角短杠）命中，返回 `[(行号, 上下文)]`；**只读不改文本**。

    屏蔽区（数学/命令/注释/verbatim）由 `proofcheck.check()` 的三层掩码保证，
    这里不复刻判据（同一判据只有一份，见 INVARIANTS 四.1）。
    上下文 = 命中前后各 10 字（换行显示为 ⏎），便于日志里一眼定位。
    """
    from . import proofcheck as _pc   # 惰性 import（无环；与前两个 helper 同风格）

    rep = _pc.check(tex, lang=lang)
    out: list[tuple[int, str]] = []
    for h in rep.hits:
        if h.rule_id != "ZH-08":
            continue
        # 旧 ZH-08 pattern 把左锚汉字算进命中起点；新口径从短杠起算。
        # 提示窗口往前补 1 字，保持 2026-10-22 起的日志上下文逐字节不变。
        back = 11 if h.start > 0 and "\u4e00" <= tex[h.start - 1] <= "\u9fff" else 10
        a, b = max(0, h.start - back), min(len(tex), h.end + 10)
        out.append((h.line, tex[a:b].replace("\n", "⏎")))
    return out


def _report_dash_hints(tex: str, lang: str, say, limit: int = 20,
                       autofixed: bool = False) -> int:
    """把 ZH-08 提示写进初排日志（无命中不打印），返回命中数。

    `autofixed=True` 时（Word 通道 ⑤′ 已按新口径改过产物）说明剩下的是「自动改后剩余」；
    LaTeX 通道未接自动改，保持 2026-10-22 的原文案（与 HEAD 日志逐字节一致）。
    """
    hints = _dash_hints(tex, lang)
    if not hints:
        return 0
    suffix = ("（Word 初排已自动改；以下为剩余需人工确认处）"
              if autofixed else "（只提示，未改任何字符）")
    say(f"   一校提示：ZH-08 连接号待人工判断 {len(hints)} 处" + suffix)
    say(f"   判断指引：{_DASH_GUIDE}")
    for line, ctx in hints[:limit]:
        say(f"   · 第{line}行：{ctx}")
    if len(hints) > limit:
        say(f"   · ……另有 {len(hints) - limit} 处（可用 proofcheck.py 看全部）")
    return len(hints)



# ── 第四十四批④：B 类可发现性提示（初排阶段：bib>0 且正文 0 引用）─────────
# 用户 2026-10-18 已同意；**纯日志，产物逐字节不变**（同 ZH-08 提示的纪律）。
# 判据刻意**不猜**「正文编号 ↔ 文献条目」映射（那需要语义/知识库，必错），只报事实：
# biblatex 只打印**被引用**的条目 → bib 再全、正文 0 引用时 PDF 参考文献区必空。
# 触发样例（O10）：90-04/90-08/87-5/87-7（源稿正文编号引用 ↔ 无编号清单体例）；
# 反例：90-06（脚注体例，正文有 30 处引用 → 不提示）、空 bib、数学区间内的反斜杠。
_BIB_ZERO_CITES_GUIDE = (
    "不自动猜「正文编号 ↔ 文献条目」映射；请人工补 \\parencite{键}，"
    "或核对源稿体例（编号引用 / 人年制）"
)

_COMMENT_RE = re.compile(r"(?<!\\)%[^\n]*")
_VERBATIM_RE = re.compile(
    r"\\begin\{((?:verbatim|lstlisting|minted|Verbatim)\*?)\}.*?\\end\{\1\}", re.S)
_MATH_ENV_RE = re.compile(
    r"\\begin\{((?:equation|align|gather|multline|eqnarray|displaymath|math)\*?)\}"
    r".*?\\end\{\1\}", re.S)
_MATH_DELIM_RE = re.compile(r"\$[^$\n]*\$|\\\[.*?\\\]|\\\(.*?\\\)", re.S)
_CITE_CMD_RE = re.compile(
    r"\\(?:parencite|Parencite|textcite|Textcite|footcite|footfullcite|Footcite|"
    r"autocite|Autocite|smartcite|supercite|cite|citep|citet|Cite|Citep|Citet|nocite)"
    r"\*?\s*(?:\[[^\]]*\]\s*)*\{"
)


def _count_cite_commands(tex: str) -> int:
    r"""数**正文**里的引用命令（`\parencite/\cite/\footcite/\nocite` 等）。

    注释 / verbatim / 数学区间先掩码：判据只认正文里真正的引用命令，
    不把「注释掉的样例」「数学区间里的反斜杠」「preamble 定义」当成引用。
    （`\nocite{*}` 也算「有引用」——它让 biblatex 打印全部条目，参考文献区不空。）
    """
    body = tex.split("\\begin{document}", 1)[-1]
    s = _COMMENT_RE.sub("", body)
    for pat in (_VERBATIM_RE, _MATH_ENV_RE, _MATH_DELIM_RE):
        s = pat.sub("", s)
    return len(_CITE_CMD_RE.findall(s))


# 正文里「裸编号引用」`[1]` / `[2-4]` / `[2,3]`（前面不能是反斜杠，避免误吃
# `\\[2pt]`、`\\[` 数学等 LaTeX 可选参数）。NO_CITES A/B 共用。
_NUMBER_CITE_RE = re.compile(r"(?<!\\)\[(\d{1,3})(?:\s*[-–—~,，]\s*(\d{1,3}))*\]")


def _number_cite_stats(tex: str) -> tuple[int, int, list[str]]:
    """正文裸编号引用统计：返回 (出现次数, 最大编号, 前 5 个示例文本)。"""
    body = tex.split("\\begin{document}", 1)[-1]
    s = _COMMENT_RE.sub("", body)
    for pat in (_VERBATIM_RE, _MATH_ENV_RE, _MATH_DELIM_RE):
        s = pat.sub("", s)
    found = _NUMBER_CITE_RE.findall(s)
    nums: list[int] = []
    for m in _NUMBER_CITE_RE.finditer(s):
        nums.append(int(m.group(1)))
        if m.group(2):
            nums.append(int(m.group(2)))
    examples = [m.group(0) for m in list(_NUMBER_CITE_RE.finditer(s))[:5]]
    return len(found), (max(nums) if nums else 0), examples


def _map_number_citations(
        body: str, ref_key_by_num: dict[int, str]) -> tuple[str, int, list[str]]:
    r"""NO_CITES-B（第四十九批，`--number-cite-map` 默认关）：裸编号引用 `[N]` → `\parencite`。

    只在「**正文只有 [N]、没有真引用命令、文末清单编号 1..N 有序**」时映射；任何一条
    不满足都**原样返回** + warning（越界/混用真引用/清单无序/编号缺条→不猜）。
    返回 (新正文, 映射处数, warnings)。纯文本替换，不改其它内容。
    """
    if not ref_key_by_num:
        return body, 0, ["编号引用映射跳过：源稿没有可映射的编号清单"]
    keys = sorted(ref_key_by_num)
    if keys != list(range(1, len(keys) + 1)):
        return body, 0, ["编号引用映射跳过：文末清单编号不是 1..N 有序（不映射）"]
    if _CITE_CMD_RE.search(body):
        return body, 0, ["编号引用映射跳过：正文已含真引用命令（混用不映射，避免二次包裹）"]
    matches = list(_NUMBER_CITE_RE.finditer(body))
    if not matches:
        return body, 0, []
    bad: list[str] = []
    for m in matches:
        if int(m.group(1)) not in ref_key_by_num:
            bad.append(m.group(0))
        if m.group(2) and int(m.group(2)) not in ref_key_by_num:
            bad.append(m.group(0))
    if bad:
        return body, 0, [
            f"编号引用映射跳过：{len(bad)} 处 [N] 越界/清单缺条"
            f"（示例：{'、'.join(bad[:3])}）"
        ]
    n_mapped = [0]

    def _repl(m: re.Match) -> str:
        n1 = int(m.group(1))
        n2 = int(m.group(2)) if m.group(2) else None
        nums = list(range(n1, n2 + 1)) if n2 is not None and n2 > n1 else [n1]
        if n2 is not None and n2 < n1:
            nums = [n1, n2]
        n_mapped[0] += 1
        ks = ",".join(ref_key_by_num[n] for n in nums)
        return f"\\parencite{{{ks}}}"

    new_body = _NUMBER_CITE_RE.sub(_repl, body)
    return new_body, n_mapped[0], [
        f"编号引用映射（--number-cite-map）：{n_mapped[0]} 处 [N] → \\parencite"
        "（第 N 条对应文末清单；请人工核对编号体例）"
    ]


def _bib_zero_cites_hint(tex: str, n_bib: int,
                         n_end_list: int = 0) -> list[str] | None:
    r"""B 类判据：生成稿 bib 条数>0 且正文引用命令数=0 → 醒目提示行；否则 None。

    第四十九批 NO_CITES-A：提示里加「正文裸编号 [N]」统计（出现次数/最大编号/
    前几个示例）与文末清单条数，让编辑一眼看出「引用其实是 [N] 编号体例」还是
    「真的一条引用都没有」。**纯日志，产物逐字节不变**。
    """
    if n_bib <= 0:
        return None
    if _count_cite_commands(tex) > 0:
        return None
    n_num, max_num, examples = _number_cite_stats(tex)
    lines = [
        f"⚠️ [B 类提示] 生成稿 bib 有 {n_bib} 条，但正文 0 处 \\parencite/\\cite"
        " → PDF 参考文献区会是空的",
    ]
    if n_num:
        lines.append(
            f"   正文裸编号引用 [N]：{n_num} 处，最大编号 [{max_num}]，"
            f"示例：{'、'.join(examples)}"
        )
    else:
        lines.append("   正文未发现裸编号引用 [N]")
    if n_end_list:
        lines.append(f"   文末清单条数：{n_end_list} 条")
    lines.append(
        f"   处理建议：{_BIB_ZERO_CITES_GUIDE}（提示可用 bib_zero_cites_hints=False 关闭）"
    )
    return lines


def _report_bib_zero_cites(tex: str, n_bib: int, say, warnings: list[str],
                           log: list[str], n_end_list: int = 0) -> bool:
    """把 B 类提示写进初排日志**顶部**与 warnings 首位；只读 tex，不改产物。"""
    lines = _bib_zero_cites_hint(tex, n_bib, n_end_list=n_end_list)
    if not lines:
        return False
    for ln in lines:
        say(ln)
    # 置顶：编辑器先看到的应该是这条（同 ZH-08 提示只写日志的纪律）
    for ln in reversed(lines):
        try:
            log.remove(ln)
        except ValueError:
            pass
        log.insert(0, ln)
    warnings.insert(0, lines[0])
    return True


def apply_proof_autofix(tex: str, lang: str) -> tuple[str, dict[str, int]]:
    r"""把一校初排安全子集套到初排稿上，返回 (新文本, {规则 id: 改动数})。

    两通道共用（Word ⑤′ 与 LaTeX 第 ⑥ 步之后），只改产物、不碰源稿。
    ZH-10/11（脚注/引用在逗号后）不是 fixable 替换，而是按**命中 span** 用
    `move_marks_before_punct` 搬位；同对括注内的「作者，引用」由 mover 复用
    `_zh11_accept_at` 豁免。ZH-21 把脚注搬到句号后会新产生 ZH-12 场景，故最多
    迭代 3 轮（每条规则自身幂等，某轮 0 变化即停）。

    ⚠️ 只动 `_PROOF_AUTOFIX_IDS`；`apply_fixes` 内部从后往前替换、与已改区间重叠的跳过，
       输入字符串不被就地修改。异常由调用方兜住（本函数不静默吞错）。

    英文稿（B-312）：`lang == "en"` 时另跑 `proofcheck.fix_en_marks` —— 引用外层括号
    `(\parencite[…]{k})`（记 `EN-10`）+ 逗号前/句号后的位序（记 `EN-11`）。ZH-10/11/21
    的 `langs` 是 `("zh",)`、判据是中文标点，英文稿判据是半角 `, .`，故不复用；也**不新增
    规则 id**（`proof29+fmt11+v1` 是锁定契约，见 `docs/RULES.md` §四.5「英文稿特殊规则」）。
    """
    from . import proofcheck as _pc   # 惰性 import：proofcheck 只依赖 re/dataclass，无环

    new = tex
    hits: dict[str, int] = {}
    if lang == "en":
        # 先跑一遍：外层括号会改变 zh mover 那条「句号紧贴命令」的前视判据（`)` 之后才是句号）
        new, _en0 = _pc.fix_en_marks(new)
        hits.update(_en0)
    for _ in range(3):
        rep = _pc.check(new, lang=lang)
        # ① 位置类：只搬本次**报出来的** ZH-10/ZH-11 命中区间（mover 自己不再全文扫）
        spans = [(h.start, h.end) for h in rep.hits
                 if h.rule_id in ("ZH-10", "ZH-11") and h.rule_id in _PROOF_AUTOFIX_IDS]
        moved_any = False
        if spans:
            moved, logs = _pc.move_marks_before_punct(new, spans=spans)
            for line in logs:
                if line.startswith("第 "):
                    rid = "ZH-10" if " footnote " in line else "ZH-11"
                    hits[rid] = hits.get(rid, 0) + 1
            moved_any = moved != new
            new = moved
        # ② 替换类：fixable 窄集（按 mover 后的文本重新定位）
        rep = _pc.check(new, lang=lang)
        sub = _pc.Report(
            hits=[h for h in rep.hits if h.rule_id in _PROOF_AUTOFIX_IDS], lang=lang
        )
        fixed, applied = _pc.apply_fixes(new, sub)
        for h in applied:
            hits[h.rule_id] = hits.get(h.rule_id, 0) + 1
        if lang == "en":
            fixed, _en = _pc.fix_en_marks(fixed)
            for _ek, _ev in _en.items():
                hits[_ek] = hits.get(_ek, 0) + _ev
        if fixed == new and not moved_any:
            break
        new = fixed
    return new, hits


#: 旧名兼容（B-272 及更早的测试/调用方用 `_autofix_proof`）。
_autofix_proof = apply_proof_autofix


def en_subsection_case_pass(tex: str, lang: str) -> tuple[str, dict]:
    r"""Q8（FIX-20261112 EN-06）：Word 通道英文稿 `\subsection` 句首式大小写。

    只在**英文稿**、Word 通道启用（§6：不改中文稿与 LaTeX 源稿行为）；默认 auto，
    环境变量 `SLCN_EN_SUBSECTION_CASE=report|off|auto` 可关/只报（必须可 off）。
    返回 `(新 tex, info)`，info 同 `proofcheck.apply_en_subsection_case`。
    异常由调用方兜住（出稿优先，与 ⑤′ 自动改同一纪律）。
    """
    import os

    from . import proofcheck as _pc

    if lang != "en":
        return tex, {"fixed": [], "candidates": [], "manual": []}
    mode = os.environ.get("SLCN_EN_SUBSECTION_CASE", "auto").strip().lower()
    if mode not in ("auto", "report", "off"):
        mode = "auto"
    return _pc.apply_en_subsection_case(tex, mode)


# ── 图表交叉引用接进初排（期 87 P2-2）──────────────────────────────────────
#
# Word 稿正文写的是纯文本「表1」「图1」；表格/图片渲染时才产出 `\caption` + `\label`
# （`docxsource.table_env` / `figure_env`）。人工成品会把正文改成 `表~\ref{tb1}` 这种
# 交叉引用（期 87 子案例 2 人工 11 处、生成 0 处 → 一校 ZH-16 自然不触发，见笔记仓
# 期87 报告 §P2-2）。这里在写出前做一次**保守**替换：
#   · 只在**存在对应 `\label{tab:N}`/`\label{fig:N}`** 时才替换 → 绝不产生 undefined reference；
#   · 用 `proofcheck.visible_mask` 屏蔽数学/注释/verbatim/命令名与键参数（等长掩码，坐标可直接落原 tex）；
#   · 行首题注「表N：/图N：」（Word 题注段落残留，如期 87 sub2 两处）**不碰**；
#   · 已写成 `表~\ref{…}`/`表\ref{…}` 的跳过（幂等）；
#   · 「式(N)」不做：Word 通道行内公式无 equation 编号环境（另批）。
_XREF_LABEL_RE = re.compile(r"\\label\{(tab|fig|eq):(\d+)\}")
_XREF_CAPTION_LINE_RE = re.compile(r"(?m)^[ \t]*[表图][ \t]{0,3}\d+[ \t]{0,3}[：:]")
_XREF_NUM_RE = re.compile(r"([表图])[ \t]{0,3}(\d+)")
_XREF_KIND = {"表": "tab", "图": "fig"}
#: B-219②：「式（N）/公式（N）」（全/半角括号；「（式（N））」命中内层）
_XREF_EQ_RE = re.compile(r"(?:式|公式)\s*[（(]\s*(\d{1,3})\s*[）)]")


def _add_xrefs(tex: str) -> tuple[str, int, int]:
    """正文「表N/图N」→「表~\\\\ref{tab:N}」「图~\\\\ref{fig:N}」，返回 (新文本, 表数, 图数)。

    没有 label 的稿（LaTeX 通道、无图表 Word 稿）→ 原样返回，逐字节不变。

    B-219②：存在 `\\label{eq:N}`（parse_docx 判定编号可对齐后才产出）时，把正文
    「式（N）/公式（N）」里的 N 换成 `\\ref{eq:N}`，保留原文括号/引导词；行内无
    独立公式的稿没有 eq label → 这半段不执行（逐字节不变）。
    """
    from .proofcheck import visible_mask   # 只读 import（rules-docs 冻结的公开函数）

    labels: dict[str, set[str]] = {"tab": set(), "fig": set(), "eq": set()}
    for m in _XREF_LABEL_RE.finditer(tex):
        labels[m.group(1)].add(m.group(2))
    if not labels["tab"] and not labels["fig"] and not labels["eq"]:
        return tex, 0, 0

    masked = visible_mask(tex)
    # 行首题注也挖掉（等长替换成空格；坐标仍与 tex 一一对应）
    for m in _XREF_CAPTION_LINE_RE.finditer(masked):
        masked = masked[:m.start()] + " " * (m.end() - m.start()) + masked[m.end():]

    todo: list[tuple[int, int, str]] = []
    n_tab = n_fig = 0
    for m in _XREF_NUM_RE.finditer(masked):
        kind = _XREF_KIND[m.group(1)]
        num = m.group(2)
        if num not in labels[kind]:
            continue
        tail = tex[m.end():m.end() + 8].lstrip(" \t")
        if tail.startswith("~\\ref") or tail.startswith("\\ref"):
            continue                      # 幂等：已经是交叉引用
        todo.append((m.start(), m.end(), f"{m.group(1)}~\\ref{{{kind}:{num}}}"))
        if kind == "tab":
            n_tab += 1
        else:
            n_fig += 1

    # B-219②：式引用只换编号 N（括号、引导词原样）
    if labels["eq"]:
        for m in _XREF_EQ_RE.finditer(masked):
            num = m.group(1)
            if num not in labels["eq"]:
                continue
            todo.append((m.start(1), m.end(1), f"\\ref{{eq:{num}}}"))

    out = tex
    for start, end, repl in sorted(todo, key=lambda t: t[0], reverse=True):
        out = out[:start] + repl + out[end:]
    return out, n_tab, n_fig


def build_docx(
    docx_path: str,
    out_dir: str,
    *,
    basename: str = "output",
    lang: str = "zh",
    sty: str | None = None,
    skeleton: str | None = None,
    quote_threshold: int = 105,
    meta: dict | None = None,
    overrides: dict | None = None,
    metadata_path: str | None = None,
    verbose: bool = True,
    proof_autofix: bool = True,
    dash_hints: bool = True,
    bib_zero_cites_hints: bool = True,
    end_list_priority: bool = False,
    number_cite_map: bool = False,
    c_class_union: bool | None = None,
    structured: dict | None = None,
    bibdb_store: object | None = None,
    handoff: bool = True,
    supplements: list[str] | None = None,
    # P02R R02：是否随本次转换请求了 --compile。默认 True = 不做旧 PDF 闸门
    # （直接调用本函数的旧代码/测试逐字节不变）；convert.py 传真实 args.compile。
    compile_requested: bool = True,
    article_type: str | None = None,
    review_book_title: str | None = None,
) -> BuildResult:
    """Word 通道：.docx → 初排稿。模板选择规则同 build_latex。

    quote_threshold 引文超过多少字才提升为 quotation 环境（默认 105 ≈ 三行）。
    overrides       手工覆盖 {title_cn, author_cn, affiliation_cn, email,
                    abstract_cn, title_en, abstract_en}；**非空值优先于解析结果**
                    （源稿里读不到时代编辑填，如 --title-cn），被覆盖的字段不再算
                    「未识别」。None / 空 dict = 与从前逐字一致。
    structured      **结构化人工元数据**（`--metadata-json`，批63b / GUI 表单，
                    同一份 JSON 两个通道通用）：authors[1-5] + 中英标题/摘要/
                    关键词。优先级最高（> overrides > 英文第二源 > 源稿解析）；
                    空值不覆盖，缺字段仍写「【未识别…】」占位。None = 默认零变化。
    metadata_path   **英文元数据第二源**（可选，第 76 条）：同目录那份「英文摘要」
                    docx。正文 docx 自身读不出英文题名/摘要/作者时，用它的英文字段补；
                    正文**已有**的英文真值一个字符都不动（案例 52 的文末英文块）。
                    ⚠️ **本函数不做任何文件搜索**——路径由调用方给出（`convert.py`
                    按「仅同目录」口径发现，与 `find_bib()` 同一纪律）。
                    默认 None = 不接第二源 = 与从前逐字节相同（`corpus.py` /
                    `run_poc.py` 等既有调用方不带这个参数，行为不变）。
    proof_autofix   **一校可自动改子集接进初排**（期 87 P1-6；B-278 扩到两通道安全集）：
                    True（默认）= 生成后自动套用 `_PROOF_AUTOFIX_IDS`（ZH-01…06、08、09、
                    10、11、12、14、21、EN-01/02/03）：替换类用 `apply_fixes`，
                    脚注/引文位序（ZH-10/11）按命中 span 搬位（mover），ZH-08 按 2026-10-28
                    新口径（小写英文邻/汉字-汉字/数学/命令参数保持，不会改错），ZH-12 在
                    句末标点后的脚注与紧随汉字之间补 `\\,`（B-272）；
                    False = 与接入前逐字节相同（`corpus.py --no-proof-autofix` 消融用）。
                    只影响中文稿；LaTeX 通道同样默认套用（只改产物、不碰源稿）。
    dash_hints       **ZH-08 连接号提示**的日志开关（第四十三批，默认开）：
                    True = 命中数 + 前 20 条上下文（前后各 10 字）+ 判断指引；
                    False = 不打印。Word 通道在 ⑤′ 自动改**之后**报剩余（主要是数学紧邻
                    `$\\phi$-世界` 这类只报不改的），LaTeX 通道未接自动改、只提示。
    bib_zero_cites_hints  **B 类可发现性提示**（第四十四批④，默认开）：
                   bib 条数>0 而正文 `\\parencite/\\cite` 数=0 时（biblatex 只打印被引
                   条目 → PDF 参考文献区会是空的），在初排日志**置顶**提示 + 计数，
                   供编辑人工补引用/核对体例。**纯日志，产物逐字节不变**；False=不打印。
    end_list_priority  **文末清单优先（C 类可选开关，第四十六批；默认 False=关）**：
                   True 且源稿存在文末清单（人年制/编号清单）时，脚注里的文献条目
                   **不再逐条提升**为 bib（只保留编号清单键对应的条目）；默认关时
                   与现行为逐字节一致（`footnotes.footnote_promotion_allowed` 恒 True）。
                   ⚠️ 启用需与 docxsource 的脚注渲染配套（避免悬空 `\\parencite`），
                   该配套在批 47 处理；本参数只接线、不改默认。
    number_cite_map  **NO_CITES-B 编号引用映射（第四十九批；默认 False=关）**：
                   True 且「正文只有裸编号 [N]、无真引用命令、文末清单编号 1..N
                   有序」时，把 [N] 映射成 `\\parencite{第N条键}`；越界/混用/无序
                   一律不映射并 warning。默认关 → 产物逐字节不变。
    c_class_union   **C 类新口径开关（第四十九批；第五十二批起默认 ON）**：
                    None（默认）→ 按 `footnotes.C_CLASS_UNION_DEFAULT`（=True）渲染
                    新口径；True/False 显式开关；False = 回退旧行为（逐字节不变，
                    v8 基线对照用）。新口径：pure_citation/reference_entry → 正文
                    `\\parencite[页码]{键}` 并删脚注；mixed → 保留脚注 + 「请人工核对」
                    warning 列表；note_only 原样；参考文献 = 脚注引注 ∪ 文末清单
                    （bib-refs `union_entries`）；无法匹配不编造。CLI 回退开关
                    `--no-c-class-union`。低层 `parse_docx()` 默认仍 False
                    （docx_audit 冻结基线不变）。
    handoff         **初排交接单**（B-221 C1，默认开）：True = **全部产物写完后**生成
                    `<basename>_初排交接单.txt`，四节固定（① bibcheck 结论 + 引用库
                    回填 + 核对报告指针；② 未识别元数据逐项 + 编辑侧未提供字段；
                    ③ 最终 .tex 里【需补充…】占位逐项；④ warnings 原文逐条；空节写
                    「无」）。**只汇总引用、不重算判据**（`slcn/handoff.py`），
                    .tex/.bib 一个字节都不动；False = 产物目录与接入前逐字节相同
                    （`convert.py --no-handoff` 接线）。
    supplements     元数据 / 补充信息文件（B-223，可多份、按顺序先到先得）：只把
                    `.docx` 里识别到的题名/作者/单位/邮箱/摘要/关键词/基金/致谢
                    **补进正文空值**，不覆盖正文已解析出的值；None/[]（默认）=
                    与接入前逐字节相同。识别判据见 `slcn/metadata_source.py`。
    """
    from .docxsource import (
        link_citations,
        link_numbered_citations,
        parse_docx,
        refs_to_bib,
    )
    from .footnotes import c_class_union_enabled

    # 第五十二批 phaseB（用户拍板，v9b 全量 PASS 后）：默认 ON；None 按总开关解析，
    # False/True 为显式回退/开启（`--no-c-class-union` / `--c-class-union`）。
    c_class_union = c_class_union_enabled(c_class_union)

    from . import article_type as article
    review = None
    if article_type == "bookreview":
        review = article.inspect_review(docx_path, [],
                                        book_title=review_book_title, lang=lang)
        article.require_book(review)
        review.author = article.manual_author(structured, overrides, lang=lang) or review.author
        article.require_author(review)

    log: list[str] = []
    warnings: list[str] = []

    def say(s: str) -> None:
        log.append(s)
        if verbose:
            print("   " + s)

    say("① 解析 Word 文稿")
    if review is not None:
        from .review_word import parse_review
        doc = parse_review(docx_path, review, quote_threshold=quote_threshold,
                           c_class_union=c_class_union, bibdb_store=bibdb_store)
    else:
        doc = parse_docx(docx_path, quote_threshold=quote_threshold,
                         c_class_union=c_class_union, bibdb_store=bibdb_store)
    warnings.extend(doc.warnings)
    # 批68 B-021（bib-refs）：Word 文献区解析结果修复（86-10/90-06/90-07 三条真实
    # 缺陷；保守判据+失败保留原条目，默认零变化、fail-soft 不阻断出稿）。详见 bibnorm。
    from .bibnorm import repair_word_refs

    _bib_repair_notes, _bib_repair_warns = repair_word_refs(doc)
    warnings.extend(_bib_repair_warns)
    if _bib_repair_notes:
        say(f"   文献解析修复：{len(_bib_repair_notes)} 条")
        for _rep in _bib_repair_notes:
            say(f"   · {_rep}")
    # ── 第 76 条：英文元数据第二源（同目录的「英文摘要」docx）──
    # 放在「题名/作者」那几行日志之前，日志读起来就是「这次英文题名是从哪来的」。
    _merge_en_metadata_source(doc, docx_path, metadata_path, say, warnings)
    # B-223：元数据 / 补充信息（多份 .docx）——只补正文空值，不覆盖正文解析结果。
    _meta_sources: list = []
    _meta_conflicts: list = []
    if supplements:
        from . import metadata_source as _metadata_source

        _meta_sources, _meta_conflicts = _metadata_source.apply_word_supplements(
            doc, supplements, say=say, warnings=warnings)
    say(f"   题名《{doc.title}》 作者 {doc.author}")
    say(f"   段落正文 {len(doc.body)} 字符；章节 {len(doc.headings)} 个；公式 {doc.n_math} 处")
    # 参考文献有两条通道：文末**人年制**（doc.refs）与 编号清单/脚注（doc.bib_entries）。
    # 只报 doc.refs 会让「编号清单」型稿件显示成「参考文献 0 条」——实测 09 Jiawei_Zhong
    # 明明解析出 18 条却这样打印，编辑会以为又丢了。
    if doc.bib_entries and not doc.refs:
        say(f"   参考文献 {len(doc.bib_entries)} 条（文末编号清单/脚注体例）")
    else:
        say(f"   参考文献 {len(doc.refs)} 条"
            + (f" + 编号清单/脚注 {len(doc.bib_entries)} 条" if doc.bib_entries else ""))
    # 第四十六批（C 类可选开关，默认关）：文末清单优先——脚注文献不再逐条提升。
    # 判据与过滤在 `slcn/footnotes.py`（bib-refs 实现）；默认 False 时
    # `footnote_promotion_allowed()` 恒 True → 本块不执行，产物逐字节不变。
    if end_list_priority and not c_class_union:
        from .footnotes import filter_footnote_entries, footnote_promotion_allowed

        _has_end_list = bool(doc.refs or doc.ref_raw_lines or doc.ref_key_by_num)
        if not footnote_promotion_allowed(
                has_end_list=_has_end_list, end_list_priority=end_list_priority):
            _keep = set(doc.ref_key_by_num.values())
            _before = len(doc.bib_entries)
            doc.bib_entries = filter_footnote_entries(doc.bib_entries, _keep)
            _dropped = _before - len(doc.bib_entries)
            if _dropped:
                say(f"   文末清单优先：脚注文献 {_before} 条 → 保留 "
                    f"{len(doc.bib_entries)} 条（过滤 {_dropped} 条）")
                warnings.append(
                    f"文末清单优先（--end-list-priority）：脚注文献 {_before} 条中"
                    f"过滤 {_dropped} 条，只保留与文末清单编号对应的条目")

    # 第四十九批（C 类新口径）：混合型脚注（说明文字+引用）→ 「请人工核对」清单。
    # **纯日志/warning，不改产物**。渲染已在 docxsource 保留 \footnote。
    _mixed = getattr(doc, "mixed_footnotes", None) or [] if c_class_union else []
    _cc_warns = (getattr(doc, "c_class_warnings", None) or []) if c_class_union else []
    _cc_unmatched = [w for w in _cc_warns if getattr(w, "code", "") == "citation_unmatched"]
    _cc_conflict = [w for w in _cc_warns if getattr(w, "code", "") == "field_conflict"]
    if _cc_unmatched:
        _u = "；".join(
            f"#{getattr(w, 'fid', '?')}「{str(getattr(w, 'text', ''))[:40]}」"
            for w in _cc_unmatched[:6])
        warnings.append(
            f"纯引用脚注 {len(_cc_unmatched)} 条无法匹配完整条目（不编造，脚注原文已保留）："
            f"{_u}" + ("…" if len(_cc_unmatched) > 6 else ""))
    if _cc_conflict:
        warnings.append(
            f"并集合并时 {len(_cc_conflict)} 条文献字段冲突（已按文末清单优先，请人工核对）："
            + "；".join(str(getattr(w, "text", ""))[:40] for w in _cc_conflict[:4]))
    if _mixed:
        _head = "；".join(f"#{fid}「{snippet}」" for fid, snippet in _mixed[:6])
        warnings.append(
            f"混合型脚注 {len(_mixed)} 条（说明文字+引用，已保留脚注）：请人工核对"
            f"引用与说明文字是否对应——{_head}"
            + ("…" if len(_mixed) > 6 else "")
        )
        say(f"   混合型脚注 {len(_mixed)} 条：已保留脚注，warning 列「请人工核对」清单")

    if doc.n_math:
        # ⚠️ 这条以前写的是「PoC 尚未转换」——**早就过时了**，公式其实已经转好
        # （OMML → LaTeX 数学环境，见 docxxml.omml_to_latex）。留着会让编辑误以为
        # 公式没转，白白人工返工。改成如实告知，并且**不再放进 warnings**
        # （它不是需要注意的问题）。
        say(f"   OMML 公式 {doc.n_math} 处已转为 LaTeX 数学环境")
    if not doc.refs and not doc.bib_entries:
        warnings.append("未解析出参考文献（文末与脚注都没有），引用将无法替换")

    # 第 80 条：「正文里没转成 cite 的引用点」= [(引用原文, 段落序号, 段首片段), ...]。
    # 只有人年制通道会产生它；编号清单/脚注通道按构造是空的（引用在渲染时就地生成）。
    unmatched_points: list[tuple[str, int, str]] = []
    if doc.bib_entries:
        # 参考文献来自**文末编号清单或脚注**：引用已在渲染正文时就地生成（见
        # docxsource.render_para），不能再跑一遍人年制替换，否则会再包一层。
        body = doc.body
        # 但**文末编号清单**那一路例外：正文里还是纯文本 `（[18]，第42页）`，
        # 需要换成 `\parencite`（中文定位写在括号里、英文写进命令的可选参数）。
        if doc.ref_key_by_num:
            body, n_num, num_issues = link_numbered_citations(
                body, doc.ref_key_by_num, lang
            )
            say(f"②.5 正文纯文本引用 → \\parencite：{n_num} 处")
            warnings.extend(num_issues)
        n_cite = body.count("\\parencite")
        say(f"② 引用已完成：文末编号清单/脚注文献生成 {len(doc.bib_entries)} 个 bib 条目，"
            f"正文含 {n_cite} 处 \\parencite")
        if n_cite == 0:
            # biblatex 只打印**被引用**的条目，所以 bib 再全，PDF 的参考文献区也是空的。
            # 实测 09 Jiawei_Zhong 就是这样：编辑器会以为「参考文献又丢了」。
            # 不自动加 `\nocite{*}`：全库 261 篇人工成品都是显式引用，**0 篇**用 \nocite。
            warnings.append(
                f"bib 里有 {len(doc.bib_entries)} 条，但正文没有引用命令 → "
                "PDF 的参考文献区会是空的；请按人工惯例在正文补 \\parencite{键}"
            )
    else:
        say("② 正文人年制引用 → \\parencite")
        body, unmatched, citelogs = link_citations(doc.body, doc.refs)
        for s in citelogs:
            say("   " + s)
        # B-001（批70；Lead 授权、报告层窄修）：一条文末人年制稿在**上游**（docxsource
        # 引文块渲染）已经生成 `（\parencite{X}，第 N 页）` 时，link_citations 会把这段
        # 括号页码当成「没转成引用的引用点」报出来 —— 里面明明已经是 `\parencite`。
        # 只过滤**报告项**（段落定位 → warning → 核对报告），引用替换行为与产物
        # .tex/.bib 逐字节不变；与 B-018「假 DANGLING」同类修法。
        unmatched = [u for u in unmatched if "\\parencite" not in u]
        # 第 80 条：`unmatched` 从前只进 stdout/GUI 日志（还会被界面 400k 上限挤掉），
        # 现在就地定位到源稿段落（`doc.body` 就在手上），随报告一起落盘。
        unmatched_points = _citation_points(doc.body, unmatched)
        if unmatched:
            warnings.append(f"{len(unmatched)} 处引用未能匹配到参考文献：" + "、".join(unmatched[:6]))

    # B-001（批70）⑥：未链文末条目 warning —— **必须在引用生成之后**统计：人年制
    # Word 稿在 parse/repair 时点正文引用还是纯文本，`link_citations` 之后才成
    # `\parencite`；提前统计会把整份清单误报成「未引用」（批70 retest 86-07/88-01/
    # 88-06 分别误报 25/37/39 条）。纯日志、tex/bib 逐字节不变。
    try:
        from .bibnorm import end_list_uncited_warning

        _uncited_warn = end_list_uncited_warning(doc, body)
        if _uncited_warn:
            warnings.append(_uncited_warn)
            say("   " + _uncited_warn)
    except Exception as e:  # noqa: BLE001 —— 纯提示，失败不影响出稿
        warnings.append(f"未链文末条目提示未执行（不影响出稿）：{type(e).__name__}: {e}")

    # 第四十四批④：B 类可发现性提示（初排阶段可见；纯日志、产物逐字节不变）
    if bib_zero_cites_hints:
        # Word 通道没有 bib_path（bib 由 doc.refs + doc.bib_entries 生成）
        _n_bib_tex = len(doc.refs) + len(doc.bib_entries)
        # 第四十九批 NO_CITES-B（默认关）：裸编号引用 [N] → \parencite（不猜编号）
        if number_cite_map:
            try:
                body, _n_mapped, _map_warnings = _map_number_citations(
                    body, doc.ref_key_by_num)
                warnings.extend(_map_warnings)
                if _n_mapped:
                    say(f"②.6 编号引用映射（--number-cite-map）：{_n_mapped} 处 [N] → \\parencite")
            except Exception as e:  # noqa: BLE001 —— 映射失败不阻断出稿
                warnings.append(f"编号引用映射未执行（不影响出稿）：{type(e).__name__}: {e}")
        _n_end_list = (len(doc.refs) if doc.refs
                       else len(doc.ref_key_by_num))
        try:
            _report_bib_zero_cites(body, _n_bib_tex or (len(doc.refs) + len(doc.bib_entries)),
                                   say, warnings, log, n_end_list=_n_end_list)
        except Exception as e:  # noqa: BLE001
            warnings.append(f"B 类提示未执行（不影响出稿）：{type(e).__name__}: {e}")
        except Exception as e:  # noqa: BLE001
            warnings.append(f"B 类提示未执行（不影响出稿）：{type(e).__name__}: {e}")

    say("③ 载入模板并填入元数据（模板用户可选）")
    tpl, tpl_sel = _prepare_template(lang, sty, skeleton, say)
    lang = tpl_sel.lang
    # ⚠️ 不要在这里把空格全删掉：`韩梅梅 王小明` 会被压成 `韩梅梅王小明`（实测 2026_05_Meimei_Han）。
    #    需要「无空格」形态的地方（键、目录名）自己处理，写进模板的必须是原样姓名。
    author = doc.author.strip()

    # 中英文稿的字段布局**完全不同**，必须按模板类型分别填：
    #   CN 模板（含 mytitleEN）：中文为主，另有 myabstractEN / mykeywords
    #   EN 模板（含 mytitleCN）：英文为主，另有 myabstractCN，且**没有关键词字段**
    # 填错字段会让摘要跑到正文里，实测把 02 Ning_Jiang 的内容准确率压到 8.7%。
    tpl_fields = set(parse_macros(tpl))
    is_en = "mytitleCN" in tpl_fields
    # 模板自带的示例文字（`第一作者`/`单位1（到系所）`/`xxxx@xxxx.xxx`/`Abstract`…）：
    # 解析出来的值若与它逐字相同，说明这字段没人填过，按「未识别」处理。
    tpl_defaults = template_defaults(tpl)

    # 题名带副标题时，人工成品是**并进同一个字段并用 `\\` 断行**的：
    #   \mytitle{示例论证如何生成？\\——一个基于示例论证理论的生成模型}
    # 页眉用的 myrunningtitle 则保持一行（不带 `\\`）。
    def _with_sub(title: str, sub: str) -> str:
        return f"{title}\\\\{sub}" if title and sub else title

    if is_en:
        fields = {
            "mytitle": _with_sub(doc.title_en or doc.title, doc.subtitle_en),
            "mytitleCN": _with_sub(doc.title_cn, doc.subtitle),
            "myrunningtitle": doc.title_en or doc.title or doc.title_cn,
            "myabstract": doc.abstract_en or doc.abstract_cn,
            "myabstractCN": doc.abstract_cn,
            # Q6（FIX-20261112 CN-TAIL-01）：英文正文 + 文末中文块的稿子，中文
            # 作者名只来自 `_tail_cn_block`（`\printtitlepageCN` 用 \myfirstauthorCN）；
            # 模板没有该槽位时下面 fill 循环会跳过，安全。
            "myfirstauthorCN": doc.author_cn,
        }
    else:
        fields = {
            "mytitle": _with_sub(doc.title_cn or doc.title, doc.subtitle),
            "mytitleEN": _with_sub(doc.title_en, doc.subtitle_en),
            "myrunningtitle": doc.title_cn or doc.title,
            "myabstract": doc.abstract_cn or doc.abstract_en,
            "myabstractEN": doc.abstract_en,
            "mykeywords": doc.keywords_cn or doc.keywords_en,
        }
    # 多作者：人工成品的写法是「第一作者 → \myfirstauthor，其余 → \mysecondauthor…」
    # （实测 2026_05_Meimei_Han：`{\kaishu 韩梅梅}` + `\renewcommand{\mysecondauthor}{\kaishu 王小明}`）。
    # 只在**纯中文姓名**时拆分——`Jiawei Zhong` 这种英文名拆开就错了。
    # B-217 ④：英文多作者——标题页作者串与作者信息脚注解析出的英文姓名逐一比对，
    # 一致才拆（逗号倒装名不猜，见 `_en_author_names()`）。
    _en_meta_names = [str(_a.get("name_en") or "") for _a in
                      (getattr(doc, "author_meta", None) or []) if _a.get("name_en")]
    fields.update(author_fields(author, en_names=_en_meta_names))
    # 文末中英元数据块里常同时有英文作者、单位、邮箱（09 Jiawei_Zhong 就是）
    fields["myfirstauthorEN"] = normalize_english_author(doc.author_en, doc.author)
    fields["myfirstaffiliation"] = doc.affiliation_cn
    fields["myfirstaffiliationEN"] = doc.affiliation_en
    fields["myfirstemail"] = doc.email
    if review is not None:
        fields["myfirstaffiliation"] = ((doc.affiliation_en or doc.affiliation_cn) if is_en
                                        else (doc.affiliation_cn or doc.affiliation_en))

    # ── 手工覆盖：非空值优先于解析结果（--title-cn / 界面输入，见 override_fields）──
    ov, unknown_keys = override_fields(overrides, is_en)
    if unknown_keys:
        warnings.append("overrides 里有未识别的键（本次忽略）：" + "、".join(unknown_keys))
    dropped = [k for k in ov if k not in tpl_fields]
    if dropped:
        warnings.append("手工覆盖对应的模板字段不存在，本次忽略：" + "、".join(dropped))
    ov = {k: v for k, v in ov.items() if k in tpl_fields}
    fields.update(ov)
    if ov:
        say(f"   手工覆盖 {len(ov)} 个字段：{'、'.join(ov)}")

    # ── 结构化人工元数据（--metadata-json，批63b）：优先级最高 ──
    #    人工 JSON > 旧 7 个覆盖参数 > 英文元数据第二源/源稿解析；空值不覆盖。
    structured_keys: set[str] = set()
    structured_pairs: tuple[tuple[str, str], ...] = ()
    _n_sa = 0
    _has_structured = bool(structured)
    if structured:
        _sf, structured_pairs, _sw, _n_sa = structured_fields(
            structured, is_en, tpl_fields, escape=False)
        clash = sorted(set(ov) & set(_sf))
        if clash:
            warnings.append(
                "同时给出 --title-cn 等手工覆盖与 --metadata-json：以下字段以 "
                "--metadata-json 为准：" + "、".join(clash))
        fields.update(_sf)
        structured_keys = set(_sf)
        if _sf:
            say(f"   人工元数据：写入 {_n_sa} 位作者 / {len(_sf)} 个模板字段")
        warnings.extend(_sw)
        # R4（Lead 拍板）：JSON 作者数少于源稿时**不清空**后续槽位，只提示。
        _n_slots = coauthor_slot_count(fields)
        if _n_slots > _n_sa:
            warnings.append(
                f"人工元数据只给了 {_n_sa} 位作者，但源稿/元数据里还有第 "
                f"{_n_slots} 位作者的槽位：未声明的后续作者保持原样，请核对")

    # ── 英文合著者槽位（GAP 2）：源稿给了**可靠**的英译名/单位就填，否则留给
    #    下面的占位符清单。放在手工覆盖之后：覆盖里的作者名才是最终的中文作者列表。
    #    ⚠️ 绝不把第一作者的单位复制给第二作者（人工成品里两份相同是巧合，不是规则）。
    #    --metadata-json 已显式给的人工值不被源稿推导覆盖（批63b）。
    n_cn_authors = coauthor_slot_count(fields)
    en_slots = en_coauthor_values(doc.author_en, doc.affiliation_en, n_cn_authors)
    en_slots = {k: v for k, v in en_slots.items() if k not in structured_keys}
    if en_slots:
        fields.update(en_slots)
        say(f"   英文合著者槽位按源稿填入 {len(en_slots)} 项：{'、'.join(en_slots)}")

    # ── B-118：作者信息脚注解析出的作者级元数据（CN 单位/邮箱/英译名）→ 只填空不覆盖。
    #    旧实现第二作者起的 CN 单位/邮箱**没有来源**（永远占位符）；作者信息脚注里有。
    _am_fields = _source_author_meta_fields(
        getattr(doc, "author_meta", None), fields, tpl_fields, tpl_defaults,
        skip=set(ov) | structured_keys, prefer_en=is_en, warnings=warnings)
    if _am_fields:
        fields.update(_am_fields)
        say(f"   作者信息脚注补全 {len(_am_fields)} 个作者元数据字段："
            f"{'、'.join(_am_fields)}")

    # ── 必填字段解析不出来 → 写占位符 + 警告，不许留模板默认值 ──
    #    清单 = 文章级/第一作者字段 + 「确实存在的合著者」的单位与邮箱
    undetected: list[str] = []
    undetected_pairs: list[tuple[str, str]] = []
    _cand = list(REQUIRED_FIELDS["en" if is_en else "zh"])
    _cand += list(coauthor_fields(fields))
    _seen = {n for n, _ in _cand}
    for _p in structured_pairs:
        if _p[0] not in _seen:
            _cand.append(_p)
            _seen.add(_p[0])
    for name, label in article.required(_cand, article_type):
        if name in ov or name in structured_keys or name not in tpl_fields:
            continue
        if is_parsed(fields.get(name), name, tpl_defaults):
            continue
        fields[name] = missing_placeholder(name, label)
        undetected.append(label)
        undetected_pairs.append((label, name))
    if undetected:
        say(f"   ⚠ 未识别 {len(undetected)} 个字段，已在产物中写占位符：{'、'.join(undetected)}")
        warnings.append(missing_note(undetected))

    filled = 0
    for k, v in fields.items():
        if not v or v == "null" or k not in tpl_fields:
            continue
        try:
            tpl = set_field(tpl, k, escape_metadata_value(v))
            filled += 1
        except KeyError:
            pass
    say(f"   填入 {filled} 个字段（{'英文' if is_en else '中文'}模板）")
    # 编辑侧出版信息（卷/期/年/起止页/收稿日期/责任编辑/基金）
    # B-118：作者信息脚注里的收稿日期/基金项目 → 只填空不覆盖（CLI/GUI 显式值优先）；
    # 源稿是 Word 纯文本，基金里的 & % # _ 等要转义（否则 xelatex 报错）。
    _meta_src = dict(meta or {})
    if not str(_meta_src.get("grants") or "").strip() and getattr(doc, "grants", ""):
        from .docxsource import escape_latex as _esc
        _grants, _gn = clean_field_value("mygrants", doc.grants)
        _meta_src["grants"] = _esc(_grants)
        # P1 返工：此处仅「解析到」基金，真正落盘要看模板有无对应槽位（下方
        # apply_editorial_fields + editorial_missing_slot_notes）。旧文案直接说
        # 「填入」会在无槽骨架下谎报成功，故改为如实说明。
        say(f"   基金项目：从作者信息脚注/正文解析到「{_grants[:40]}」（将按槽位写入，"
            f"若模板无槽则告警请人工处理）")
        warnings.extend(_gn)
    if not str(_meta_src.get("received") or "").strip() and getattr(doc, "received", ""):
        _meta_src["received"] = doc.received
        say(f"   收稿日期：从作者信息脚注填入「{doc.received}」")
    ed = editorial_fields(_meta_src)
    # 基金/致谢按模板实际槽位写入：中文模板 mygrants/mythanks 分离；英文模板只有
    # mythanks，基金必须并进去（并与既有致谢拼接去重）。日志按真实写入的槽统计。
    tpl, _ed_wrote = apply_editorial_fields(tpl, _meta_src, tpl_fields=tpl_fields)
    if _ed_wrote:
        say(f"   填入出版信息 {len(_ed_wrote)} 项：{'、'.join(_ed_wrote)}")
    else:
        say("   出版信息未提供（--vol/--issue/--year/--pages/--received/--editor/--grants）")
    # P1 返工：自定义骨架连 \mythanks/\mygrants 都没有时，grants/thanks 有值却无处
    # 落盘——按上面的「填入」日志会谎报成功。如实报 warnings，由编辑人工处理。
    warnings.extend(editorial_missing_slot_notes(tpl_fields, _meta_src, _ed_wrote))
    if article_type != "bookreview" and is_en and doc.keywords_en:
        warnings.append(f"英文模板无关键词字段，英文关键词需人工放置：{doc.keywords_en[:40]}…")
    elif article_type != "bookreview" and not is_en and doc.keywords_en and "mykeywordsEN" not in tpl_fields:
        # 实测中文稿也常带英文关键词（09 Jiawei_Zhong），但 CN 模板没有对应字段，
        # 只能提示人工放置——不要静默丢掉。
        warnings.append(f"中文模板无英文关键词字段，英文关键词需人工放置：{doc.keywords_en[:40]}…")

    say("④ 迁移正文")
    tpl = article.prepare_template(tpl, article_type, review)
    tpl = insert_body(tpl, body)

    # B-219①：三线表产物才注入 booktabs（插在导言区 hyperref 行前，即 SLCN-MIX
    # 之后）。没有 `\toprule` 的产物逐字节不变；模板 .sty/.tex 一个字都不改。
    if "\\toprule" in body and "\\usepackage{booktabs}" not in tpl:
        tpl = PRE.insert_lines(tpl, ["\\usepackage{booktabs}"], HYPERREF_ANCHOR)
        say("   三线表：向生成 .tex 导言区注入 \\usepackage{booktabs}")

    say("⑤ 套用预校正规则")
    res = R.apply_rules(tpl, lang=lang, safe_only=True, docx_mode=True)
    tpl = res.text
    say(f"   自动修复 {sum(res.applied.values())} 处，涉及 {len(res.applied)} 条规则")
    for rid, n in sorted(res.applied.items(), key=lambda x: -x[1]):
        say(f"   · {rid:24s} ×{n}")

    # ⑤′ 一校可自动改子集（期 87 P1-6；B-004 加 ZH-08；B-278 扩到全安全集）：
    #    只做确定性子集，脚注/引文位序按命中 span 搬（mover），不全文乱搬。
    #    ⚠️ 失败绝不阻断出稿：只写 warning，产物照常生成（编辑宁可多检查，不能没稿）。
    _pf: dict[str, int] = {}
    if proof_autofix:
        try:
            tpl, _pf = apply_proof_autofix(tpl, lang)
        except Exception as e:  # noqa: BLE001
            warnings.append(f"一校可自动改子集未执行（不影响出稿）：{type(e).__name__}: {e}")
        else:
            if _pf:
                say(f"   一校可自动改子集补齐 {sum(_pf.values())} 处")
                for rid, n in sorted(_pf.items(), key=lambda x: -x[1]):
                    say(f"   · {rid:24s} ×{n}")

    # ⑤‴ EN-06 标题大小写（Q8 / FIX-20261112）：英文稿默认把 `\subsection` 改句首式；
    #     只改纯文本词（命令/数学/引号/冒号后首字母原样），专名/缩写保留并进「待人工」。
    #     计数行进 warnings → 初排交接单（handoff.py ④ 原样打印）与日志；失败不阻断。
    if lang == "en":
        try:
            tpl, _en_case = en_subsection_case_pass(tpl, lang)
        except Exception as e:  # noqa: BLE001
            warnings.append(f"EN-06 标题大小写未执行（不影响出稿）：{type(e).__name__}: {e}")
        else:
            _fx = _en_case.get("fixed") or []
            _man = _en_case.get("manual") or []
            _cand = _en_case.get("candidates") or []
            _pairs = "、".join(f"{it['old']}→{it['new']}" for it in _fx[:5])
            _line = (f"EN-06 标题大小写：自动改 {len(_fx)} 处／待人工 {len(_man)} 词"
                     + (f"（原→改：{_pairs}）" if _pairs else "")
                     + (f"（另有可自动改候选 {len(_cand)} 处未写入）" if _cand else ""))
            say(f"   {_line}")
            warnings.append(_line)

    # ⑤″ 图表交叉引用（期 87 P2-2）：正文「表N/图N」→「表~\ref{tab:N}」。
    #     只在存在对应 \label 时替换（无 label 稿逐字节不变；图 label 由 P2-0 保证全局唯一）。
    tpl, _nx_tab, _nx_fig = _add_xrefs(tpl)
    if _nx_tab or _nx_fig:
        say(f"   图表交叉引用：表 {_nx_tab} 处、图 {_nx_fig} 处")

    # ZH-08 连接号：⑤′ 已自动改；这里只提示剩余需人工确认处（第四十三批）。
    #    ⚠️ 纯日志，异常绝不阻断出稿（与 ⑤′ 自动改同一纪律）。
    if dash_hints and lang == "zh":
        try:
            _report_dash_hints(tpl, lang, say, autofixed=bool(_pf))
        except Exception as e:  # noqa: BLE001
            warnings.append(f"ZH-08 连接号提示未执行（不影响出稿）：{type(e).__name__}: {e}")

    audit = R.audit(tpl, lang=lang)

    # P02R R01：没有参考文献就不声明 reference.bib（否则声明悬空，清理预检 rc2）。
    if not (doc.refs or doc.bib_entries):
        tpl, _bib_decl_dropped = drop_dangling_reference_bib_decl(tpl)
        if _bib_decl_dropped:
            say("   未解析出参考文献：已移除 tex 中指向不存在的 reference.bib 的 "
                "\\addbibresource 声明（避免清理预检报「引用缺失」）")
    # P02R R02：新 tex + 旧 PDF + 没请求编译 → 写盘前明确报错（D-P13-03）。
    guard_stale_pdf(tpl, out_dir, basename, compile_requested)

    say("⑥ 写出文件")
    os.makedirs(out_dir, exist_ok=True)
    tex_path = os.path.join(out_dir, f"{basename}.tex")
    # 原子写 + 旧版备份（UI 方案第 4 件）: 产物可能被反复覆盖
    from .fsutil import atomic_write as _atomic_write
    _atomic_write(tex_path, tpl, newline="\n", log=say)
    say(f"   {P.rel(tex_path)}")

    # 参考文献有两个来源，都写进同一个 .bib：
    #   ① Word 末尾的参考文献区（doc.refs）
    #   ② **脚注里的文献条目**（doc.bib_entries）——Ning_Jiang 的 68 条全在这里，
    #      早先只认 ①，导致「参考文献 0 条」、68 处引用全部悬空。
    bib_out = None
    if doc.refs or doc.bib_entries:
        from .footnotes import entry_to_bib

        bib_out = os.path.join(out_dir, "reference.bib")
        parts = []
        if doc.bib_entries:
            parts.append("% ── 由脚注 / 文末编号清单中的文献条目生成 ──\n")
            parts.append("\n".join(entry_to_bib(k, e, raw) for k, e, raw in doc.bib_entries))
        if doc.refs:
            parts.append("\n% ── 由文末参考文献区生成 ──\n")
            parts.append(refs_to_bib(doc.refs))
        # 第 86 条：**英文书籍的版次并进 title**。
        # 为什么在 Word 通道单独补这一步：`normalize_bib()`（里面也做同一件事）只跑在
        # LaTeX 通道；Word 通道的 bib 是这里直接渲染的，不补就会「同一部书、换个通道就不搬」。
        # ⚠️ 用的是**窄版本** `move_book_editions()`：只改命中的那一条，其余逐字节不动。
        from .bibnorm import move_book_editions, strip_published_urls

        bib_text, ed_notes = move_book_editions("\n".join(parts))
        if ed_notes:
            say(f"   英文书版次并入 title：{len(ed_notes)} 条")
            for n in ed_notes:
                say(f"   · {n}")
        # B-189：Word 通道同样执行「正式发表条目不写 url+doi」渲染规范（RULES §四.10）。
        # 为什么在这里补：Word 通道的 bib 是上面直接渲染的，不走 `normalize_bib()`；
        # 不补就会「同一篇稿换通道 DOI 就印出来」（实测 Min_Cai 86-08 的 1 处）。
        bib_text, url_notes = strip_published_urls(bib_text)
        if url_notes:
            say(f"   正式发表条目网址/DOI 清洗：{len(url_notes)} 处")
            for n in url_notes:
                say(f"   · {n}")
        _atomic_write(bib_out, bib_text, newline="\n", log=say)
        say(f"   {P.rel(bib_out)}（脚注/编号清单 {len(doc.bib_entries)} 条"
            f" + 文末人年制 {len(doc.refs)} 条）")

    # 图片导出：docx 里存着原图，直接取出来放进产物目录
    #   —— 比「截图 Word 区域」质量高：截图会重新采样，还可能带上 Word 的显示缩放。
    if doc.images:
        from .docxxml import extract_media

        exported = extract_media(
            docx_path, out_dir,
            {f"r{i}": src for i, (src, _n) in enumerate(doc.images)},
        )
        _miss = len(doc.images) - len(exported)
        if exported:
            say(f"   {len(exported)} 个图片：" + "、".join(sorted(exported.values())))
        if _miss > 0:
            # 第四十七批：MathType 公式图（WMF/EMF）需要 LibreOffice soffice 转换；
            # 无 soffice / 转换失败 → 图片文件不落盘，产物里是「公式图缺失」占位。
            # **不阻断出稿**（LibreOffice 条件必需外部依赖，见 docxxml._soffice_bin）。
            warnings.append(
                f"{_miss} 个公式/图片未能导出（WMF/EMF 需要 LibreOffice soffice 转换；"
                "含 MathType/OLE 公式的 Word 稿必须安装 LibreOffice，否则产物里为"
                "「公式图缺失」占位、不宜直接送排；装好后重跑即可）"
            )

    sty_out = os.path.join(out_dir, os.path.basename(tpl_sel.sty))
    shutil.copy2(tpl_sel.sty, sty_out)
    say(f"   {P.rel(sty_out)}")

    # 把「整条在 note 里」的脚注体例文献拆成结构化条目
    #   （全库实测 244 条，其中 188 条可拆；原文保留在 note 里可回溯）
    if bib_out:
        try:
            from .bibnorm import expand_note_entries

            before = open(bib_out, encoding="utf-8", errors="replace").read()
            after, exp_notes = expand_note_entries(before)
            if exp_notes:
                with open(bib_out, "w", encoding="utf-8", newline="\n") as f:
                    f.write(after)
                say(f"   参考文献结构化：{len(exp_notes)} 条 note 拆出结构化条目")
        except Exception as e:  # noqa: BLE001  拆不动就保持原样，不能因此中断出稿
            warnings.append(f"参考文献结构化跳过：{type(e).__name__}: {e}")

    # 参考文献核对报告（B-221 C1：返回值是 bibcheck 结论小字典，供交接单汇总；
    # 写文件逻辑不变）
    bib_summary: dict | None = None
    if bib_out:
        bib_summary = _write_bib_report(bib_out, out_dir, basename, say, warnings,
                                        unmatched=unmatched_points)

    missing_fields = [
        f for f in ("myvolnumber", "myissnumber", "mypubyear", "myfirstpage", "mylastpage", "mypages")
        if f not in editorial_fields(meta)
    ]
    res_obj = BuildResult(
        tex_path=tex_path,
        bib_path=bib_out,
        sty_path=sty_out,
        template=T.describe(tpl_sel),
        log=log,
        rule_hits={**res.applied, **_pf},
        audit=audit,
        warnings=warnings,
        missing_fields=missing_fields,
        bib_keys_used={e.key for e in doc.refs},
        # 第 68 条：把「条目 → 源稿原文」两份材料带出去（⑪ 的任务书与 AI 预跑要用），
        # 只做浅拷贝，不改 doc 本身。
        undetected_fields=undetected_pairs,
        # 第五十九批：正文文本供 --coop-fulltext 附三用（纯附加，不改产物）。
        body_text=str(body or ""),
        ref_raw_lines=list(doc.ref_raw_lines),
        ref_raw_by_key=dict(doc.ref_raw_by_key),
        handoff_bib=bib_summary,
        meta_sources=list(_meta_sources),
        meta_conflicts=list(_meta_conflicts),
    )
    # B-221 C1 初排交接单：**最后一步**写（全部产物已落盘），只汇总已有结论；
    # 失败绝不阻断出稿，只补一条 warning。默认开；handoff=False 时目录零新增。
    if handoff:
        try:
            from . import handoff as _handoff

            _handoff.write_from_result(res_obj, log=say)
        except Exception as e:  # noqa: BLE001  附加产物，不许连累出稿
            warnings.append(f"初排交接单生成失败（不影响出稿）：{type(e).__name__}: {e}")
    return res_obj
