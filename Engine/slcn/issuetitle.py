r"""有限题名语法的纯函数编解码；不执行 TeX，也不读取设置或文件。

encode 接受单行编辑值，只转义文本中的裸 %&#_，保留已有安全标记。
decode 校验源稿并原样返回，不去空白、不剥外包字号、不展平格式。
源稿的裸 % 是注释而非文字，decode 必须拒绝；两者不可混用。
词表沿用 tocflow 的常用行内语法，区分文本和数学上下文。
只允许格式参数和数学分组使用花括号；不接受任意文本分组。
"""
from __future__ import annotations

import re
import unicodedata

from .tocflow import _SYMBOLS

__all__ = ["encode", "decode"]

_TEXT_FORMAT = frozenset("emph textit textbf textrm textsf textsc textnormal underline".split())
_MATH_FORMAT = frozenset("mathrm mathbf mathit mathsf mathbb mathcal mathfrak "
                         "operatorname overline bar hat tilde vec dot ddot sqrt".split())
_TEXT_SYMBOLS = frozenset("TeX LaTeX edash cndash textendash textemdash ldots dots".split())
_SIZES = frozenset("tiny scriptsize footnotesize small normalsize large Large LARGE huge Huge".split())
_LITERAL = frozenset("%&#_${}")
_SPACING = frozenset({",", ";", ":", "!", " "})
_COMMAND = re.compile(r"[A-Za-z@]+|.")
_SIZE_NUMBER = re.compile(r" *[0-9]{1,3}(?:\.[0-9]{1,3})?(?:pt|bp)? *\Z")


def _convert(value: str, *, source: bool) -> str:
    if not isinstance(value, str) or len(value) > 20000:
        raise ValueError("题名必须是长度不超过 20000 字符的字符串")
    if any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in value):
        raise ValueError("题名必须为单行，不能含控制字符或不可见方向字符")
    if "^^" in value:
        raise ValueError("题名不支持 TeX 字符重编码（^^）")
    if "$$" in value:
        raise ValueError("题名只支持单个美元符号包围的行内数学")
    pos = 0

    def numeric_group(command: str) -> str:
        nonlocal pos
        start = pos
        while pos < len(value) and value[pos] == " ":
            pos += 1
        if pos >= len(value) or value[pos] != "{":
            raise ValueError(f"字号命令 {command} 缺少数值参数")
        end = value.find("}", pos + 1)
        content = value[pos + 1:end] if end >= 0 else ""
        valid = (re.fullmatch(r" *-?[0-8] *", content) if command == "zihao"
                 else _SIZE_NUMBER.fullmatch(content))
        if not valid:
            raise ValueError(f"字号命令 {command} 的参数不安全或未配平")
        pos = end + 1
        return value[start:pos]

    def scan(mode: str, closing: str = "", depth: int = 0) -> str:
        nonlocal pos
        if depth > 40:
            raise ValueError("题名格式嵌套过深")
        out: list[str] = []
        leading = mode == "root"
        while pos < len(value):
            c = value[pos]
            pos += 1
            if c == closing:
                return "".join(out)
            if c == "}":
                raise ValueError("题名花括号未配平")
            if c == "$":
                if mode == "math":
                    raise ValueError("题名数学定界符跨越了花括号")
                out.append("$" + scan("math", "$", depth + 1) + "$")
            elif c == "{":
                if mode != "math":
                    raise ValueError("题名不支持任意花括号，请使用明确的格式命令")
                out.append("{" + scan("math", "}", depth + 1) + "}")
            elif c == "\\":
                match = _COMMAND.match(value, pos)
                if match is None:
                    raise ValueError("题名末尾反斜杠不完整")
                command = match[0]
                pos = match.end()
                token = "\\" + command
                if command in _SIZES or command in {"zihao", "fontsize"}:
                    if not leading:
                        raise ValueError("字号命令只能放在题名前部")
                    if command == "zihao":
                        token += numeric_group(command)
                    elif command == "fontsize":
                        token += numeric_group(command) + numeric_group(command)
                        start = pos
                        while pos < len(value) and value[pos] == " ":
                            pos += 1
                        font = re.match(r"\\selectfont(?![A-Za-z@])", value[pos:])
                        if font is None:
                            raise ValueError("fontsize 字号命令后必须紧接 selectfont")
                        pos += font.end()
                        token += value[start:pos]
                    out.append(token)
                    continue
                if command in _LITERAL or command in _SPACING:
                    out.append(token)
                elif command in {"\\", "newline"}:
                    if mode == "math":
                        raise ValueError("题名行内数学不支持换行")
                    # TeX's optional line-break arguments are outside this grammar.
                    tail = value[pos:].lstrip(" ")
                    if tail.startswith(("[", "*")):
                        raise ValueError("题名换行命令不支持可选参数或星号")
                    out.append(token)
                elif command in _TEXT_SYMBOLS or mode == "math" and command in _SYMBOLS:
                    out.append(token)
                elif (command in _TEXT_FORMAT or command == "text"
                      or mode == "math" and command in _MATH_FORMAT | {"frac"}):
                    out.append(token)
                    argument_mode = "math" if command in _MATH_FORMAT | {"frac"} else "text"
                    for _ in range(2 if command == "frac" else 1):
                        start = pos
                        while pos < len(value) and value[pos] == " ":
                            pos += 1
                        if pos >= len(value) or value[pos] != "{":
                            raise ValueError(f"题名格式命令 {command} 需要花括号参数")
                        out.append(value[start:pos] + "{")
                        pos += 1
                        out.append(scan(argument_mode, "}", depth + 1) + "}")
                else:
                    raise ValueError(f"题名含不支持的 TeX 命令：{command}")
            elif c in "%&#_":
                if mode == "math" and c == "_":
                    if not value[pos:].lstrip(" ") or value[pos:].lstrip(" ")[0] in "$}_^":
                        raise ValueError("题名数学下标缺少安全参数")
                    out.append(c)
                elif source:
                    raise ValueError("源稿题名含注释或未转义的特殊字符，请人工处理")
                else:
                    out.append("\\" + c)
            elif c in "^~" and mode != "math":
                raise ValueError("题名的 ^ 和 ~ 只能在行内公式中使用")
            elif c == "^":
                if not value[pos:].lstrip(" ") or value[pos:].lstrip(" ")[0] in "$}_^":
                    raise ValueError("题名数学上标缺少安全参数")
                out.append(c)
            else:
                out.append(c)
            if c != " ":
                leading = False
        if closing:
            raise ValueError("题名数学定界符未配平" if closing == "$" else "题名花括号未配平")
        return "".join(out)

    return scan("root")


def encode(value: str) -> str:
    """将单行有限格式题名转为可写入宏值的 TeX；不安全时抛中文 ValueError。"""
    return _convert(value, source=False)


def decode(raw: str) -> str:
    """校验源稿中的安全题名并保留原始格式；注释和未知语法均拒绝。"""
    return _convert(raw, source=True)
