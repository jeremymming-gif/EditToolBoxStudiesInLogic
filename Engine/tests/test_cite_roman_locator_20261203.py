#!/usr/bin/env python3.14
r"""英文稿正文内罗马数字页码引用 `([16, p. x])` → ``\parencite[p.~x]{键}``。

用户报告（verbatim 要点）：初排转换英文版 docx 源时，正文里的 ``([16, p. x])``
**识别不成引用**、被当纯文本保留；把页码从字母 ``x`` 改成数字 ``1`` 就能识别。
``x`` 是罗马数字页码（英文稿前言/前置页常用 i, ii, v, xi, xv…）。

根因：``slcn/wordcitebody.py`` 的 ``_NUM_GROUP_LOC`` 英文定位分支只接受
``\d{1,5}`` 数字页码（中文分支 ``第…页`` 早已允许罗马字符），于是整组不匹配 →
``_cite_nums`` / ``link_numbered_citations`` 不动 → 纯文本；即使勉强进到
``_en_locator_cmd``，非数字定位也会掉进兜底 ``\parencite[p. x]{键}``（带空格、
不符合 ``p.~x`` 体例）。

本文件只测**纯文本 → 单个 \parencite 命令**这一层（真实引擎函数、无 mock）：

  A 用户原样样本 + 罗马变体（x / xv / xii）+ 大写罗马（IX）；
  B 罗马区间 ``pp. xii-xv`` → ``pp.~xii--xv``（与数字区间同体例）；
  C 不误转（保护项）：无 ``p.`` 标记 ``[16, x]``、多编号 ``[18,19]``、非罗马
    ``pp. abc``、数学 ``$…$``、``\verb``、``\url``、已转换命令不二次包装；
  D 回归不得坏：数字定位、不连续页码、中文 ``（[18，第398页]）``、多编号；
  E 越界编号 ``[99, p. x]`` → 原样 + 一条含「超出」的 issue（不猜键）；
  F 规则层不破坏转换后的可选参数（②.5 在 ⑤ 之前）。

不联网、不写仓库、不碰 corpus、不编译。用法（cp314 ABI）：

    cd Engine && PYTHONPATH="$PWD/vendor:$PWD" /opt/homebrew/bin/python3.14 \
        tests/test_cite_roman_locator_20261203.py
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

from slcn import rules as R                        # noqa: E402
from slcn.wordcitebody import (                    # noqa: E402
    _NUM_GROUP_LOC,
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


# 编号→键映射：刻意让键名与编号排序无关（证明不是按字母序猜）。
# 16→K16（用户样本）、18→Middle、19→Last、2→Zed。
N2K = {16: "K16", 18: "MiddleKey", 19: "LastKey", 2: "ZedKey"}

# ── A 用户原样样本 + 罗马数字变体 ─────────────────────────────────────────
print("── A 罗马数字页码（用户样本与变体）──")
for name, src, expected in (
    ("A1 用户原样 `([16, p. x])`", r"([16, p. x])", r"\parencite[p.~x]{K16}"),
    ("A2 `([16, p. xv])`", r"([16, p. xv])", r"\parencite[p.~xv]{K16}"),
    ("A3 `([16, p. xii])`", r"([16, p. xii])", r"\parencite[p.~xii]{K16}"),
    # 大写罗马：实现取「大小写不敏感接受、输出保留原文大小写」（见报告「取舍」）。
    ("A4 `([16, p. IX])`", r"([16, p. IX])", r"\parencite[p.~IX]{K16}"),
):
    out, n, issues = link_numbered_citations(src, N2K, "en")
    check(name + " 转成 1 处引用", n == 1, (out, n, issues))
    check(name + " 恰好一个 \\parencite 命令", len(cites(out)) == 1, cites(out))
    check(name + " 等于 " + expected, out == expected, (out, expected))
    check(name + " 外层圆括号被吸收", "(" not in out and ")" not in out, out)
    check(name + " 非兜底形态（无 `p. ` 空格残留）",
          "p. " not in out.replace("pp. ", ""), out)
    check(name + " 无 issue", issues == [], issues)

# 英文源稿实测**不带外层圆括号**的写法（见 `_link_bare_paged_citations` docstring）。
print("── A5 不带外层括号的裸形态 ──")
src = r"… see [16, p. x]."
out, n, issues = link_numbered_citations(src, N2K, "en")
check("A5 `… see [16, p. x].` 转成 1 处引用",
      r"\parencite[p.~x]{K16}" in out and n == 1 and issues == [], (out, n, issues))

# ── B 罗马区间（与数字区间同体例：~ 与双短横）────────────────────────────
print("── B 罗马区间 ──")
out, n, issues = link_numbered_citations(r"([16, pp. xii-xv])", N2K, "en")
check("B `([16, pp. xii-xv])` → pp.~xii--xv",
      out == r"\parencite[pp.~xii--xv]{K16}" and n == 1 and issues == [],
      (out, n, issues))
out, n, issues = link_numbered_citations(r"([16, pp. x–xv])", N2K, "en")
check("B en-dash 罗马区间同口径 `pp. x–xv` → pp.~x--xv",
      out == r"\parencite[pp.~x--xv]{K16}" and n == 1 and issues == [],
      (out, n, issues))

# ── C 不误转（保护项，全部原样 + n==0）──────────────────────────────────
print("── C 保护项不误转 ──")
for src in (
    r"[16, x]",                      # 没有 `p.` 标记：不能认成页码
    r"[16, pp. abc]",                # 非罗马字母
    r"$[16, p. x]$",                 # 行内数学
    r"\verb|[16, p. x]|",            # \verb
    r"\url{http://x/[16, p. x]}",    # \url 参数
    r"\parencite[p.~x]{K16}",        # 已转换：不二次包装
):
    out, n, issues = link_numbered_citations(src, N2K, "en")
    check("C 原样保留 " + src, out == src and n == 0, (out, n, issues))
check("C 正则自身不命中裸 `[16, x]`", _NUM_GROUP_LOC.search(r"[16, x]") is None, "")
check("C 正则自身不命中多编号 `[18,19]`",
      _NUM_GROUP_LOC.search(r"[18,19]") is None, "")
check("C 正则自身不命中非罗马 `[16, pp. abc]`",
      _NUM_GROUP_LOC.search(r"[16, pp. abc]") is None, "")

# ── D 回归不得坏 ─────────────────────────────────────────────────────────
print("── D 既有行为回归 ──")
for src, expected in (
    (r"([18, p. 398])", r"\parencite[p.~398]{MiddleKey}"),
    (r"([18, pp. 398-401])", r"\parencite[pp.~398--401]{MiddleKey}"),
    (r"([2, pp. 154, 165])", r"\parencite[pp. 154, 165]{ZedKey}"),
    (r"([18,19])", r"(\parencite{MiddleKey,LastKey})"),
):
    out, n, issues = link_numbered_citations(src, N2K, "en")
    check("D " + src + " 行为保持",
          out == expected and n == 1 and issues == [], (out, n, issues))
out, n, issues = link_numbered_citations("（[18，第398页]）", N2K, "zh")
check("D 中文 `（[18，第398页]）` 行为保持",
      out == "（\\parencite{MiddleKey}，第398页）" and n == 1 and issues == [],
      (out, n, issues))

# ── E 越界编号：原样 + 一条含「超出」的 issue（不猜键）──────────────────
print("── E 越界编号不猜键 ──")
src = r"([99, p. x])"
out, n, issues = link_numbered_citations(src, N2K, "en")
check("E 越界 `([99, p. x])` 原样保留、n==0",
      out == src and n == 0, (out, n, issues))
check("E 记一条含「超出」的 issue",
      len(issues) == 1 and "超出" in issues[0], issues)

# ── F ②.5 在 ⑤ 之前：规则不破坏转换后的可选参数 ─────────────────────────
print("── F 转换后可选参数经 apply_rules 保持 ──")
for src in (r"([16, p. x])", r"([16, pp. xii-xv])", r"([16, p. IX])"):
    converted, _n, _iss = link_numbered_citations(src, N2K, "en")
    after = R.apply_rules(converted, lang="en", safe_only=True).text
    check("F ⑤ 后仍完整保留 " + src, after == converted, (converted, after))

print()
print(f"失败 {len(FAILS)} 项" + (f"：{FAILS}" if FAILS else "（全部通过）"))
sys.exit(1 if FAILS else 0)
