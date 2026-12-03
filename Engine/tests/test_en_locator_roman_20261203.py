#!/usr/bin/env python3.14
r"""英文「引导词 + 裸编号」路径的罗马数字页码定位：``see [16], p. x.``。

上一轮修的是**编号与页码在同一方括号内**的写法 ``([16, p. x])``（``_NUM_GROUP_LOC``，
提交 bb797ca）。本轮遗留的是**引导词 + 裸编号、页码在方括号外**的写法：

    see [16], p. x.        → see \parencite{K16}, p. x.      ← 缺陷现状
    see [16], p. 33.       → see \parencite[p.~33]{K16}.     ← 数字正常

根因：``slcn/wordcite.py`` 的 ``_EN_LOCATOR_RE`` 英文定位分支只收 ``\d{1,5}``，
罗马页码 ``p. x`` 整段不匹配 → 命令退化成 ``\parencite{K16}``，``p. x`` 留在命令外
当纯文本（与「页码并进命令可选参数」的体例不符，印出来就是 ``\\parencite{K16}, p. x``）。
承接 ``_en_locator_cmd`` 不改：它已能把罗马 loc 规范化成 ``p.~x`` / ``pp.~xii--xv``
（上一轮已实测），本轮只放开正则的页码原子。

本文件只测真实引擎函数（无 mock）：

  A 用户样本与罗马变体（x / xv / IX 大写）；
  B 罗马区间 ``pp. xii-xv`` / en-dash（与数字区间同体例 ``pp.~xii--xv``）；
  C 保护项不误转：非罗马 ``p. abc``、``[16]xxx``、无引导语裸 ``[16]``；
  D 数字与 ``Sec.`` / ``chap.`` 回归不得坏；
  E 越界编号 ``[99], p. x`` → 原样 + 一条含「超出」的 issue（不猜键）；
  F 括号组路径 ``([16, p. x])`` 不受本轮影响、不二次转换；
  G ``_EN_LOCATOR_RE`` 自身的定位捕获（不只看端到端输出）。

不联网、不写仓库、不碰 corpus、不编译。用法（cp314 ABI）：

    cd Engine && PYTHONPATH="$PWD/vendor:$PWD" /opt/homebrew/bin/python3.14 \
        tests/test_en_locator_roman_20261203.py
"""

from __future__ import annotations

import os
import re
import sys

sys.dont_write_bytecode = True

_HERE = os.path.dirname(os.path.abspath(__file__))
_ENGINE = os.path.dirname(_HERE)
_REPO = os.path.dirname(_ENGINE)
for _p in (_ENGINE, os.path.join(_ENGINE, "vendor"), os.path.join(_REPO, "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from slcn.wordcite import (                        # noqa: E402
    _EN_LOCATOR_RE,
    link_body_cue_citations,
)
from slcn.wordcitebody import (                    # noqa: E402
    _en_locator_cmd,
    link_numbered_citations,
)

FAILS: list[str] = []


def check(name: str, cond, detail="") -> None:
    ok = bool(cond)
    line = ("PASS  " if ok else "FAIL  ") + name
    if not ok:
        msg = " ⏎ ".join(str(detail).splitlines()) if detail != "" else ""
        line += ("  " + msg) if msg else ""
        FAILS.append(name)
    print(line)


def cites(tex: str) -> list[str]:
    """取出所有 \\parencite 的完整命令（含可选参数）。"""
    return re.findall(r"\\parencite(?:\[[^\]]*\])?\{[^{}]*\}", tex)


def cue(src: str, n2k=None):
    """走真实正文路径：引导词 + 裸编号 + 英文定位器。"""
    return link_body_cue_citations(src, N2K if n2k is None else n2k, "en", _en_locator_cmd)


# 编号→键映射：键名与编号排序无关（证明不是按字母序猜）。
N2K = {16: "K16", 18: "MiddleKey", 19: "LastKey", 2: "ZedKey"}

# ── A 用户样本 + 罗马数字变体 ─────────────────────────────────────────────
print("── A 引导词 + 裸编号 + 罗马页码 ──")
for name, src, expected in (
    ("A1 用户样本 `see [16], p. x.`", r"see [16], p. x.",
     r"see \parencite[p.~x]{K16}."),
    ("A2 `see [16], p. xv.`", r"see [16], p. xv.",
     r"see \parencite[p.~xv]{K16}."),
    ("A3 `see [16], p. xii.`", r"see [16], p. xii.",
     r"see \parencite[p.~xii]{K16}."),
    # 大写罗马：接受、输出原样保留大小写（`_en_locator_cmd` 既有口径）。
    ("A4 `see [16], p. IX.`", r"see [16], p. IX.",
     r"see \parencite[p.~IX]{K16}."),
    # 不带句号的形态（英文稿里也常见）。
    ("A5 `see [16], p. x`", r"see [16], p. x",
     r"see \parencite[p.~x]{K16}"),
):
    out, n, issues = cue(src)
    check(name + " 转成 1 处引用", n == 1, (out, n, issues))
    check(name + " 恰好一个 \\parencite 命令", len(cites(out)) == 1, cites(out))
    check(name + " 等于 " + expected, out == expected, (out, expected))
    check(name + " 页码进可选参数（无 `p. ` 空格形态残留在命令外）",
          "p. " not in out.replace("pp. ", ""), out)
    check(name + " 无 issue", issues == [], issues)

# ── B 罗马区间（与数字区间同体例：~ 与双短横）────────────────────────────
print("── B 罗马页码区间 ──")
for name, src, expected in (
    ("B1 `see [16], pp. xii-xv.`", r"see [16], pp. xii-xv.",
     r"see \parencite[pp.~xii--xv]{K16}."),
    ("B2 en-dash `see [16], pp. xii–xv.`", r"see [16], pp. xii–xv.",
     r"see \parencite[pp.~xii--xv]{K16}."),
    ("B3 大写区间 `see [16], pp. XII-XV.`", r"see [16], pp. XII-XV.",
     r"see \parencite[pp.~XII--XV]{K16}."),
):
    out, n, issues = cue(src)
    check(name + " → " + expected, out == expected and n == 1 and issues == [],
          (out, n, issues))

# ── C 保护项（不误转）────────────────────────────────────────────────────
print("── C 保护项不误转 ──")
# C1 非罗马字母：不是页码，命令照转、定位原样留在命令外（与 `p. abc` 数字口径一致）。
src = r"see [16], p. abc."
out, n, issues = cue(src)
check("C1 `see [16], p. abc.` 定位不并进命令",
      out == r"see \parencite{K16}, p. abc." and n == 1 and issues == [],
      (out, n, issues))
check("C1 正则自身不命中 `, p. abc.`", _EN_LOCATOR_RE.match(", p. abc.") is None,
      _EN_LOCATOR_RE.match(", p. abc."))

# C2 编号后直接跟字母/数字：不认页码（无 `p.` 标记）。
src = r"see [16]xxx"
out, n, issues = cue(src)
check("C2 `see [16]xxx` 只换编号", out == r"see \parencite{K16}xxx" and n == 1,
      (out, n, issues))

# C3 无引导词、无定位：原样。
src = r"[16]"
out, n, issues = cue(src)
check("C3 裸 `[16]` 无引导语 → 原样 n==0", out == src and n == 0, (out, n, issues))

# C4 `[18,19]` 纯编号组不能被拆成「编号 + 页码」。
src = r"see [18,19]"
out, n, issues = cue(src)
check("C4 `see [18,19]` 仍是多编号引用",
      out == r"see \parencite{MiddleKey,LastKey}" and n == 1 and issues == [],
      (out, n, issues))

# ── D 数字 / Sec / chap 回归不坏 ─────────────────────────────────────────
print("── D 既有行为回归 ──")
for name, src, expected in (
    ("D1 `see [16], p. 33.`", r"see [16], p. 33.",
     r"see \parencite[p.~33]{K16}."),
    ("D2 `see [16], pp. 33-40.`", r"see [16], pp. 33-40.",
     r"see \parencite[pp.~33--40]{K16}."),
    ("D3 `see [16], Sec. 7.1.`", r"see [16], Sec. 7.1.",
     r"see \parencite[Sec. 7.1]{K16}."),
    ("D4 `see [16], chap. 3.`", r"see [16], chap. 3.",
     r"see \parencite[chap. 3]{K16}."),
):
    out, n, issues = cue(src)
    check(name + " 行为保持", out == expected and n == 1 and issues == [],
          (out, n, issues))

# ── E 越界编号：原样 + 一条含「超出」的 issue（不猜键）──────────────────
print("── E 越界编号不猜键 ──")
src = r"see [99], p. x"
out, n, issues = cue(src)
check("E 越界 `see [99], p. x` 原样保留、n==0", out == src and n == 0,
      (out, n, issues))
check("E 记一条含「超出」的 issue",
      len(issues) == 1 and "超出" in issues[0], issues)

# ── F 括号组路径不受本轮影响（上一轮 bb797ca 的成果）────────────────────
print("── F 括号组路径（`([16, p. x])`）不被破坏 ──")
src = r"([16, p. x])"
out, n, issues = cue(src)
check("F cue 通道对括号组不动（交给 link_numbered_citations）",
      out == src and n == 0, (out, n, issues))
out, n, issues = link_numbered_citations(src, N2K, "en")
check("F 括号组仍按上一轮转成 p.~x",
      out == r"\parencite[p.~x]{K16}" and n == 1 and issues == [],
      (out, n, issues))
src = r"([16, p. x]) and see [16], p. xv."
out, n, issues = link_numbered_citations(src, N2K, "en")
check("F 混合样本：括号组 + 引导词路径各转一次、不二次包装",
      out == r"\parencite[p.~x]{K16} and see \parencite[p.~xv]{K16}."
      and n == 2 and issues == [], (out, n, issues))
check("F 混合样本里没有残留的裸 `[16]`", "[16]" not in out, out)

# ── G 正则自身：定位捕获（不只看端到端输出）──────────────────────────────
print("── G `_EN_LOCATOR_RE` 定位捕获 ──")
for name, text, expected_loc in (
    ("G1 `, p. x.`", ", p. x.", "p. x"),
    ("G2 `, p. xv`", ", p. xv", "p. xv"),
    ("G3 `, p. IX`", ", p. IX", "p. IX"),
    ("G4 `, pp. xii-xv.`", ", pp. xii-xv.", "pp. xii-xv"),
    ("G5 `, p. 33.`（数字回归）", ", p. 33.", "p. 33"),
    ("G6 `, pp. 33-40.`（数字回归）", ", pp. 33-40.", "pp. 33-40"),
):
    m = _EN_LOCATOR_RE.match(text)
    check(name + " 命中且 loc==" + expected_loc,
          m is not None and m.group("loc") == expected_loc,
          None if m is None else m.group("loc"))
check("G7 `Sec. 7.1` 分支不变",
      (_EN_LOCATOR_RE.match(", Sec. 7.1.") or _EN_LOCATOR_RE.match("Sec. 7.1."))
      is not None, "")
check("G8 `chap. 3` 分支不变",
      _EN_LOCATOR_RE.match(", chap. 3.") is not None, "")
check("G9 非罗马 `, p. abc.` 不命中", _EN_LOCATOR_RE.match(", p. abc.") is None, "")

print()
print(f"失败 {len(FAILS)} 项" + (f"：{FAILS}" if FAILS else "（全部通过）"))
sys.exit(1 if FAILS else 0)
