"""整期终稿入藏的安全发现、输入指纹和静态引用计划。

scan_issue_used 只发现稿件目录，不预读旧选源器；BibFile 的 reference.bib 路径是标识。
plan_manuscript 的 job 保留 path/text/entries/keep/selection，并提供 selected_text。
不能完整确认的一篇稿件整篇 unresolved，所有 job 的可入藏文本均为空，不退回全量。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path

from slcn import bibdb, bibparse, latex, paths
from slcn.ai_bib_candidate import closure, dep_keys

_IGNORED = {"original", "backup", "backups", "temp", "tmp", ".git", "__pycache__"}
_COMMAND = re.compile(r"\\([A-Za-z@]+|.)", re.S)
_SINGLE_CITES = {
    "cite", "nocite", "parencite", "textcite", "autocite", "footcite",
    "footcitetext", "smartcite", "supercite", "fullcite", "footfullcite",
    "citeauthor", "citetitle", "citeyear", "citeyearpar", "citeurl",
    "citedate", "citefield", "citet", "citep", "citealt", "citealp",
}
_MULTI_CITES = {name + "s" for name in (
    "cite", "parencite", "textcite", "autocite", "footcite", "smartcite", "supercite",
)}
_CITES = _SINGLE_CITES | _MULTI_CITES
_DEFINITIONS = {"newcommand", "renewcommand", "providecommand", "DeclareRobustCommand"}
_UNSUPPORTED = {
    "def", "gdef", "edef", "xdef", "csname", "endcsname", "catcode",
    "DeclareCiteCommand", "DeclareMultiCiteCommand", "newenvironment",
    "renewenvironment", "NewDocumentCommand", "RenewDocumentCommand",
    "ProvideDocumentCommand", "DeclareDocumentCommand",
    "includeonly", "import", "subimport", "subfile", "InputIfFileExists",
    "IfFileExists", "inputifexists", "openin", "openout", "read", "write",
    "scantokens", "directlua", "AtBeginDocument", "AtEndDocument",
    "AtEveryBibitem", "AtEveryCitekey", "AtNextCite", "AtNextCitekey",
    "DeclareBibliographyFilter", "defbibfilter", "defbibcheck",
    "addtocategory", "DeclareBibliographyCategory", "setbibentryset",
    "newrefsection", "newrefsegment", "refsection", "refsegment",
    "newrefcontext", "refcontext", "DeclareSourcemap", "DeclareStyleSourcemap",
    "DeclareDriverSourcemap", "DeclareBiblistFilter",
    "ExecuteBibliographyOptions", "PassOptionsToPackage",
    "detokenize", "string", "endinput", "unexpanded", "noexpand", "expandafter", "expanded",
}
_SCOPES = {"refsection", "refsegment", "refcontext", "bibunit", "filecontents", "filecontents*"}
_RAW_ENVS = {"verbatim", "verbatim*", "Verbatim", "Verbatim*", "lstlisting", "minted", "comment"}
_MONTHS = {"jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"}
_MAX_BYTES = 32 * 1024 * 1024


class _MissingResource(ValueError):
    """可静态定位但缺失的 Bib，与动态/越界/无法读取的来源区分。"""


def _ignored(name: str) -> bool:
    return name.lower() in _IGNORED or name.startswith(".")


def _is_link(info) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _root_path(value: str | Path) -> Path:
    """逐段检查父链；只允许系统 /tmp、/var 父目录别名，保留调用方路径拼写。"""
    if ".." in Path(value).parts:
        raise ValueError("来源根路径含父目录跳转，请选实际期目录")
    root = Path(os.path.abspath(value))
    inside_issue = False
    for part in reversed((root, *root.parents)):
        # tmp/Temp 可能是系统或用户的工作目录；只过滤选定期内部的原稿/备份目录。
        if inside_issue and _ignored(part.name):
            raise ValueError("来源位于原稿、备份、隐藏或临时子目录，未读取")
        inside_issue = inside_issue or bool(paths.ISSUE_RE.match(part.name))
        info = part.lstat()
        if _is_link(info):
            # 仅豁免操作系统固定的父目录别名，保留传入路径拼写以兼容调用方 relpath。
            # 选定根本身、任意用户目录链接和稿件内链接仍拒绝。
            aliases = {Path("/tmp"): Path("/private/tmp"),
                       Path("/var"): Path("/private/var")}
            if part != root and part in aliases and part.resolve() == aliases[part]:
                continue
            raise ValueError("来源根路径或父链含符号链接，未读取；请选实际目录")
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError("来源路径不是目录")
    return root


@contextmanager
def _windows_handle(path: Path, *, directory: bool):
    """Windows 不依赖 dir_fd；不跟随重解析点，并锁住所开路径的名称和写入。"""
    import ctypes
    from ctypes import wintypes

    class AttributeTagInfo(ctypes.Structure):
        _fields_ = [("attributes", wintypes.DWORD), ("tag", wintypes.DWORD)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                  wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.GetFileInformationByHandleEx.argtypes = (
        wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    kernel.GetFileInformationByHandleEx.restype = wintypes.BOOL
    kernel.GetFileType.argtypes = (wintypes.HANDLE,)
    kernel.GetFileType.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    filename = str(path)
    if filename.startswith(("\\\\?\\", "\\\\.\\")) or any(
            ":" in part or part.endswith((".", " ")) for part in path.parts[1:]):
        raise ValueError("Windows 来源含设备路径、数据流或不明确的文件名")
    filename = ("\\\\?\\UNC\\" + filename[2:] if filename.startswith("\\\\")
                else "\\\\?\\" + filename)
    # 只共享读：持有父目录期间拒绝写/删除/替换；冲突时明确失败，不退回普通 open。
    handle = kernel.CreateFileW(filename, 0x80 if directory else 0x80000000,
                                0x1, None, 3, 0x02000000 | 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        info = AttributeTagInfo()
        if not kernel.GetFileInformationByHandleEx(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if info.attributes & 0x400:
            raise ValueError("Windows 来源含重解析点（链接或 junction），未读取目标")
        if bool(info.attributes & 0x10) != directory or kernel.GetFileType(handle) != 1:
            raise ValueError("来源不是普通文件或目录")
        yield kernel, handle
    finally:
        kernel.CloseHandle(handle)


@contextmanager
def _windows_directories(root: Path):
    """逐段打开并持有父目录，避免路径校验后被换成 junction/链接。"""
    with ExitStack() as stack:
        for part in reversed((root, *root.parents)):
            stack.enter_context(_windows_handle(part, directory=True))
        yield stack


def _windows_read_bytes(path: Path, root: Path) -> bytes:
    import ctypes
    from ctypes import wintypes

    relative = path.relative_to(root)
    with _windows_directories(root) as stack:
        parent = root
        for name in relative.parts[:-1]:
            parent = parent / name
            stack.enter_context(_windows_handle(parent, directory=True))
        with _windows_handle(path, directory=False) as (kernel, handle):
            kernel.ReadFile.argtypes = (wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                                       ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID)
            kernel.ReadFile.restype = wintypes.BOOL
            chunks, size = [], 0
            buffer = ctypes.create_string_buffer(65536)
            while True:
                amount = wintypes.DWORD()
                if not kernel.ReadFile(handle, buffer, min(65536, _MAX_BYTES + 1 - size),
                                       ctypes.byref(amount), None):
                    raise ctypes.WinError(ctypes.get_last_error())
                if not amount.value:
                    return b"".join(chunks)
                size += amount.value
                if size > _MAX_BYTES:
                    raise ValueError("来源超过安全读取大小")
                chunks.append(buffer.raw[:amount.value])


def _children(root: Path) -> list[tuple[str, int]]:
    _root_path(root)
    if os.name == "nt":
        with _windows_directories(root):
            with os.scandir(root) as directory:
                rows = []
                for entry in directory:
                    info = entry.stat(follow_symlinks=False)
                    rows.append((entry.name, stat.S_IFLNK if _is_link(info) else info.st_mode))
                return sorted(rows)
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(root, flags)
    try:
        with os.scandir(fd) as directory:
            return sorted((entry.name, entry.stat(follow_symlinks=False).st_mode)
                          for entry in directory)
    finally:
        os.close(fd)


def _manuscript_dirs(root: Path) -> tuple[list[Path], list[dict], str]:
    manuscripts, skipped, evidence = [], [], ""
    for name, mode in _children(root):
        if stat.S_ISLNK(mode):
            skipped.append({"slug": name, "reason": "符号链接，未读取目标"})
            continue
        if not stat.S_ISDIR(mode) or _ignored(name):
            continue
        if name.startswith("000"):
            evidence = evidence or name
            continue
        folder = root / name
        if re.match(r"^\d{2}[\s_-]", name):
            manuscripts.append(folder)
            continue
        # 未编号稿件也要覆盖；这里只列文件名，不读 TeX/Bib 或选源。
        names = _children(folder)
        if any(Path(n).suffix.lower() in {".tex", ".bib"} for n, _ in names):
            manuscripts.append(folder)
    return manuscripts, skipped, evidence


def scan_issue_used(issue_path: str) -> bibdb.IssueScan:
    """仅枚举选中期当前稿件，返回与旧扫描器同形的 IssueScan。

    files 每篇一个 synthetic BibFile；其 path/reference.bib 不表示文件存在或已被选中。
    调用方须交给 plan_manuscript，不能读这个标识路径，也不能再调用旧 _select_bib。
    """
    try:
        root = _root_path(issue_path)
        if not paths.ISSUE_RE.match(root.name):
            raise ValueError("目录名不是可识别的期目录")
        folders, skipped, evidence = _manuscript_dirs(root)
        files = [bibdb.BibFile(root.name, folder.name, "reference.bib",
                              str(folder / "reference.bib"), "used-discovery")
                 for folder in folders]
        return bibdb.IssueScan(root.name, str(root), bool(evidence),
                               evidence or "缺 000 目录（未定稿/非成品期）", files, skipped)
    except (OSError, ValueError) as exc:
        raise bibdb.BibDBError(f"无法安全扫描选中期，未读取稿件：{exc}") from exc


def _local_file(root: Path, name: str, suffix: str) -> Path:
    _root_path(root)
    name = name.strip()
    if len(name) >= 2 and name[0] == name[-1] == '"':
        name = name[1:-1]
    if not name or re.search(r'[\\:#{}%\r\n\x00"]', name):
        raise ValueError("文件名含宏、转义或不能静态确定的内容")
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts or any(_ignored(p) for p in relative.parts):
        raise ValueError("引用了稿件外、原稿/备份或隐藏目录，未读取")
    if not relative.suffix:
        relative = relative.with_suffix(suffix)
    if relative.suffix.lower() != suffix:
        raise ValueError(f"终稿依赖必须是 {suffix} 文件")
    current = root
    for index, part in enumerate(relative.parts):
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError as exc:
            error_type = _MissingResource if suffix == ".bib" else ValueError
            raise error_type(f"找不到终稿引用的文件：{relative}") from exc
        mode = info.st_mode
        if _is_link(info):
            raise ValueError("依赖路径含符号链接，未读取目标")
        if index < len(relative.parts) - 1 and not stat.S_ISDIR(mode):
            raise ValueError("依赖路径的父级不是目录")
        if index == len(relative.parts) - 1 and not stat.S_ISREG(mode):
            raise ValueError("依赖不是普通文件")
    return current


def _read_bytes(path: Path, root: Path) -> bytes:
    """用目录 fd + NOFOLLOW 打开子路径，避免检查后替换链接绕过边界。"""
    _root_path(root)
    relative = path.relative_to(root)
    if not relative.parts or ".." in relative.parts or any(_ignored(p) for p in relative.parts):
        raise ValueError("来源文件不在当前稿件的可读范围")
    if os.name == "nt":
        return _windows_read_bytes(path, root)
    dflags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(root, dflags)
    try:
        for name in relative.parts[:-1]:
            child = os.open(name, dflags, dir_fd=fd)
            os.close(fd)
            fd = child
        handle = os.open(relative.name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                         | getattr(os, "O_NONBLOCK", 0), dir_fd=fd)
        try:
            info = os.fstat(handle)
            if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_BYTES:
                raise ValueError("来源不是普通文件或超过安全读取大小")
            with os.fdopen(handle, "rb", closefd=False) as stream:
                data = stream.read(_MAX_BYTES + 1)
            if len(data) > _MAX_BYTES:
                raise ValueError("来源超过安全读取大小")
            return data
        finally:
            os.close(handle)
    finally:
        os.close(fd)


def source_snapshot(issue: str, options: dict) -> tuple[list[dict], str]:
    """只冻结选中期的当前稿件目录；链接只记元数据，绝不跟随。"""
    try:
        root = _root_path(issue)
        if not paths.ISSUE_RE.match(root.name):
            raise ValueError("请指定一期目录")
        folders, _, _ = _manuscript_dirs(root)
        rows = [{"path": name, "kind": "symlink" if stat.S_ISLNK(mode) else
                 "directory" if stat.S_ISDIR(mode) else "file"}
                for name, mode in _children(root)]
        for folder in folders:
            pending = [folder]
            while pending:
                directory = pending.pop()
                for name, mode in _children(directory):
                    path = directory / name
                    row = {"path": path.relative_to(root).as_posix()}
                    if stat.S_ISLNK(mode):
                        row.update(kind="symlink", target="Windows reparse point" if os.name == "nt"
                                   else os.readlink(path))
                        rows.append(row)
                    elif stat.S_ISDIR(mode):
                        rows.append(dict(row, kind="directory"))
                        if not _ignored(name):
                            pending.append(path)
                    elif not _ignored(name) and path.suffix.lower() in {".tex", ".bib"}:
                        data = _read_bytes(path, folder)
                        rows.append(dict(row, kind="file", bytes=len(data),
                                         sha256=hashlib.sha256(data).hexdigest()))
        rows.sort(key=lambda row: row["path"])
        frozen = {"schema": 2, "root": str(root), "options": options, "files": rows}
        digest = hashlib.sha256(json.dumps(frozen, ensure_ascii=False, sort_keys=True,
                                          separators=(",", ":")).encode("utf-8")).hexdigest()
        return rows, digest
    except (OSError, ValueError) as exc:
        raise bibdb.BibDBError(f"无法冻结期目录来源，未写库：{exc}") from exc


def _group(text: str, pos: int, opener: str = "{", closer: str = "}") -> tuple[str, int]:
    pos = latex.skip_ws_comments(text, pos)
    if pos >= len(text) or text[pos] != opener:
        raise ValueError("命令缺少静态参数")
    if opener == "{":
        end = latex.match_brace(text, pos)
        return text[pos + 1:end], end + 1
    depth, index = 1, pos + 1
    while index < len(text):
        if text[index] == "\\":
            index += 2
            continue
        if text[index] == "{":
            index = latex.match_brace(text, index) + 1
            continue
        if text[index] == opener:
            depth += 1
        elif text[index] == closer:
            depth -= 1
            if not depth:
                return text[pos + 1:index], index + 1
        index += 1
    raise ValueError("命令可选参数未配平")


def _mask_tex(text: str) -> str:
    """注释、任意分隔符的 verb 及原样环境不参与静态命令识别。"""
    buf = list(text)
    index = 0
    while index < len(text):
        end = index + 1
        if text[index] == "%":
            end = text.find("\n", index)
            end = len(text) if end < 0 else end
        elif text[index] == "\\":
            match = _COMMAND.match(text, index)
            if not match:
                raise ValueError("终稿含不完整的转义命令")
            name, end = match.group(1), match.end()
            if name == "verb":
                if end < len(text) and text[end] == "*":
                    end += 1
                if end >= len(text) or text[end].isspace():
                    raise ValueError("verb 原样片段分隔符缺失")
                delimiter = text[end]
                close = text.find(delimiter, end + 1)
                if close < 0 or "\n" in text[end:close]:
                    raise ValueError("verb 原样片段未闭合")
                end = close + 1
            elif name == "begin":
                env, after = _group(text, end)
                if env not in _RAW_ENVS:
                    index = end
                    continue
                closing = "\\end{" + env + "}"
                close = text.find(closing, after)
                if close < 0:
                    raise ValueError("原样环境未闭合")
                end = close + len(closing)
            elif name == "end":
                env, after = _group(text, end)
                if env == "document":
                    # 终稿结束后的旧稿既不执行，也不应参与错误诊断或输入读取。
                    for i in range(after, len(text)):
                        if buf[i] != "\n":
                            buf[i] = " "
                    break
                index = end
                continue
            else:
                index = end
                continue
        else:
            index = end
            continue
        for i in range(index, end):
            if buf[i] != "\n":
                buf[i] = " "
        index = end
    return "".join(buf)


def _effect(text: str) -> bool:
    for match in _COMMAND.finditer(text):
        name = match.group(1)
        if ("cite" in name.lower() or name in _UNSUPPORTED or name in _DEFINITIONS
                or name in {"input", "include", "bibliography", "addbibresource", "printbibliography",
                            "let", "begin", "end", "global", "long", "outer"}
                or name.lower().startswith("if") or name in {"else", "fi", "unless"}):
            return True
    return False


_VALUE_COMMANDS = {
    # 仅在用户自定义宏的替换体内使用；不限制正文的普通 footnote 等命令。
    "relax", "small", "footnotesize", "scriptsize", "tiny", "normalsize",
    "large", "Large", "LARGE", "huge", "Huge", "bf", "it", "rm", "sf", "tt",
    "bfseries", "mdseries", "itshape", "upshape", "slshape", "scshape",
    "rmfamily", "sffamily", "ttfamily", "kaishu", "songti", "heiti", "fangsong",
    "TeX", "LaTeX", "ldots", "dots", "quad", "qquad", "par", "newline", "noindent",
    "Letter", "infty", "emptyset", "varnothing", "forall", "exists", "neg",
    "land", "lor", "wedge", "vee", "to", "rightarrow", "leftarrow",
    "leftrightarrow", "Rightarrow", "Leftarrow", "Leftrightarrow",
    "in", "notin", "subset", "subseteq", "supset", "supseteq", "cup", "cap",
    "times", "cdot", "leq", "geq", "neq", "equiv", "models", "vdash",
    "alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta",
    "theta", "vartheta", "iota", "kappa", "lambda", "mu", "nu", "xi",
    "pi", "varpi", "rho", "varrho", "sigma", "varsigma", "tau", "upsilon",
    "phi", "varphi", "chi", "psi", "omega", "Gamma", "Delta", "Theta",
    "Lambda", "Xi", "Pi", "Sigma", "Upsilon", "Phi", "Psi", "Omega",
}
_VALUE_WRAPPERS = {
    "textbf", "textit", "textrm", "textsf", "texttt", "textsc", "textnormal",
    "textup", "textsl", "emph", "mbox", "ensuremath", "textsuperscript", "textsubscript",
    "mathbb", "mathcal", "mathfrak", "mathrm", "mathsf", "mathbf", "mathit",
    "operatorname", "overline", "underline", "hat", "bar", "vec", "tilde",
}


def _replacement_effect(text: str, macros: dict, seen: tuple[str, ...] = ()) -> bool:
    """不模拟 TeX 展开：只证明简单替换体不会继续消费调用处的参数。

    宏表按调用时状态查询，覆盖前向定义、重定义、多层别名和跨 input 定义。
    遇到参数宏、循环或未知命令即不能证明；未调用的别名不因此阻止整稿。
    """
    if _effect(text) or len(seen) >= 40:
        return True
    pos = 0
    while match := _COMMAND.search(text, pos):
        name, pos = match.group(1), match.end()
        if name in macros:
            definition = macros[name]
            if (name in seen or definition["count"] or
                    _replacement_effect(definition["body"], macros, seen + (name,))):
                return True
        elif name in _VALUE_WRAPPERS:
            try:
                value, pos = _group(text, pos)
            except ValueError:
                return True
            if _replacement_effect(value, macros, seen):
                return True
        elif name in {"frac", "binom"}:
            try:
                for _ in range(2):
                    value, pos = _group(text, pos)
                    if _replacement_effect(value, macros, seen):
                        return True
            except ValueError:
                return True
        elif name in {"vspace", "hspace"}:
            if pos < len(text) and text[pos] == "*":
                pos += 1
            try:
                value, pos = _group(text, pos)
            except ValueError:
                return True
            if not re.fullmatch(r"\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)\s*(?:pt|ex|em|cm|mm|in)\s*", value):
                return True
        elif name not in _VALUE_COMMANDS and name not in {
                "\\", "%", "#", "_", "{", "}", "&", "$", " ", ",", ";", "!", ":"}:
            return True
    return False


def _macro_effect(text: str, macros: dict) -> bool:
    """参数/分支中不把别名当普通文字；未知的正文标准命令仍走既有判据。"""
    return _effect(text) or any(
        match.group(1) in macros and (
            macros[match.group(1)]["count"] or
            _replacement_effect(macros[match.group(1)]["body"], macros, (match.group(1),)))
        for match in _COMMAND.finditer(text))


def _branch_effect(text: str, macros: dict) -> bool:
    """仅豁免配平的标准 flushright；其他环境、环境别名及重定义仍拒绝。"""
    result, pos, depth, has_environment = [], 0, 0, False
    for match in _COMMAND.finditer(text):
        if match.start() < pos or match.group(1) not in {"begin", "end"}:
            continue
        result.append(text[pos:match.start()])
        has_environment = True
        env, pos = _group(text, match.end())
        if env != "flushright" or env in macros or "end" + env in macros:
            return True
        depth += 1 if match.group(1) == "begin" else -1
        if depth < 0:
            return True
        result.append(" ")
    result.append(text[pos:])
    stripped = "".join(result)
    # 新放行的环境分支必须完整通过值证明，未知命令不借环境豁免混入。
    return bool(depth) or (_replacement_effect(stripped, macros) if has_environment
                           else _macro_effect(stripped, macros))


def _discarded_args(name: str, macros: dict) -> int:
    """只跟随纯别名到空替换体，带可选参数（含空默认值）的宏不能据此跳过。"""
    for _ in range(40):
        definition = macros.get(name)
        if not definition:
            break
        body = definition["body"].strip()
        if definition["count"]:
            return definition["count"] if not body and not definition["optional"] else 0
        alias = _COMMAND.fullmatch(body)
        if not alias:
            break
        name = alias.group(1)
    return 0


def _definition(text: str, pos: int, argument_macros: dict, macros: dict | None = None) -> int:
    pos = latex.skip_ws_comments(text, pos)
    if pos < len(text) and text[pos] == "*":
        pos += 1
    pos = latex.skip_ws_comments(text, pos)
    if pos < len(text) and text[pos] == "{":
        target, pos = _group(text, pos)
    else:
        match = _COMMAND.match(text, pos)
        if not match:
            raise ValueError("自定义命令名称无法确定")
        target, pos = match.group(0), match.end()
    if not re.fullmatch(r"\\[A-Za-z@]+", target.strip()):
        raise ValueError("自定义命令名称无法确定")
    if _effect(target):
        raise ValueError("终稿重定义了引用、加载或范围命令")
    pos = latex.skip_ws_comments(text, pos)
    options = []
    while pos < len(text) and text[pos] == "[":
        value, pos = _group(text, pos, "[", "]")
        options.append(value)
        if _effect(value):
            raise ValueError("自定义命令默认值影响引用范围")
        pos = latex.skip_ws_comments(text, pos)
    value, pos = _group(text, pos)
    if _effect(value):
        raise ValueError("终稿含自定义引用/加载/条件宏，无法静态确定")
    count = 0
    if options:
        if len(options) > 2 or not re.fullmatch(r"[0-9]", options[0].strip()):
            raise ValueError("自定义命令参数数量无法静态确定")
        count = int(options[0].strip())
        if len(options) == 2 and not count:
            raise ValueError("自定义命令可选参数定义不完整")
    name = target.strip()[1:]
    if macros is not None and name in macros:
        previous = macros[name]
        if (previous["count"] or count or _replacement_effect(previous["body"], macros)
                or _replacement_effect(value, macros)):
            raise ValueError("自定义命令的重定义可能改变引用范围")
    if count:
        argument_macros[name] = (count, len(options) == 2)
    else:
        argument_macros.pop(name, None)
    if macros is not None:
        macros[name] = {"count": count, "body": value, "optional": len(options) == 2,
                        "default": options[1] if len(options) == 2 else ""}
    return pos


def _check_options(value: str, allowed: set[str]) -> None:
    # 选项中花括号内的逗号不是分隔符。
    parts, start, pos = [], 0, 0
    while pos < len(value):
        if value[pos] == "{":
            pos = latex.match_brace(value, pos) + 1
        elif value[pos] == ",":
            parts.append(value[start:pos])
            start, pos = pos + 1, pos + 1
        else:
            pos += 1
    parts.append(value[start:])
    for part in parts:
        if not part.strip():
            continue
        name, separator, val = part.partition("=")
        if not separator or name.strip().lower() not in allowed or _effect(val):
            raise ValueError("终稿含文献筛选、作用域或动态资源选项，需人工确认")
        if name.strip().lower() == "encoding" and val.strip().lower() not in {"utf8", "utf-8"}:
            raise ValueError("只支持 UTF-8 Bib 资源")
        if name.strip().lower() == "location" and val.strip().lower() != "local":
            raise ValueError("只支持稿件内本地 Bib 资源")


def _read_tex(path: Path, root: Path, seen: tuple[Path, ...] = (),
              state: dict | None = None) -> str:
    if path in seen or len(seen) >= 40:
        raise ValueError("TeX input/include 循环或嵌套过深")
    if state is None:
        state = {"begun": False, "ended": False, "size": 0, "argument_macros": {}, "macros": {}}
    data = _read_bytes(path, root)
    state["size"] += len(data)
    if state["size"] > _MAX_BYTES:
        raise ValueError("展开后的 TeX 超过安全大小")
    text = _mask_tex(data.decode("utf-8-sig"))
    if "\ufffd" in text:
        raise ValueError("TeX 含替换字符，引用信息可能损坏")
    result, pos = [], 0
    while match := _COMMAND.search(text, pos):
        result.append(text[pos:match.start()])
        name, end = match.group(1), match.end()
        if name in _DEFINITIONS:
            # 不模拟分组作用域和包提供的既有定义。只接受导言区常量的简单重填，
            # 例如本刊模板中的修订日期、作者及书目宏。
            # 正文中仅放行局部纯文字表名；不登记为全局别名，也不覆盖已有自定义宏。
            if name == "renewcommand" and state["begun"] and "tablename" not in state["macros"]:
                label = re.match(r"\s*\{\s*\\tablename\s*\}\s*\{[A-Za-z\u4e00-\u9fff ]+\}", text[end:])
                if label:
                    pos = end + label.end()
                    result.append(" ")
                    continue
            if name == "providecommand" or (name == "renewcommand" and state["begun"]):
                raise ValueError("终稿含条件定义或正文局部重定义，无法确认引用范围")
            pos = _definition(text, end, state["argument_macros"], state["macros"])
            result.append(" ")
            continue
        if name in state["macros"]:
            definition = state["macros"][name]
            consumed = _discarded_args(name, state["macros"])
            if consumed:
                pos = latex.skip_ws_comments(text, end)
                for _ in range(consumed):
                    _value, pos = _group(text, pos)
                result.append(" ")
                continue
            if (_replacement_effect(definition["body"], state["macros"], (name,)) or
                    _macro_effect(definition["default"], state["macros"])):
                raise ValueError(f"自定义命令 \\{name} 的展开/别名可能继续消费参数，无法确认引用范围")
        if name in state["argument_macros"]:
            count, optional = state["argument_macros"][name]
            pos = latex.skip_ws_comments(text, end)
            values = []
            if optional:
                count -= 1
                if pos < len(text) and text[pos] == "[":
                    value, pos = _group(text, pos, "[", "]")
                    values.append(value)
            for _ in range(count):
                value, pos = _group(text, pos)
                values.append(value)
            if any(_macro_effect(value, state["macros"]) for value in values):
                raise ValueError("自定义命令参数含引用或加载；可能被丢弃/改写，需人工确认")
            result.append(" ")
            continue
        if name == "let":
            # CN/EN 模板唯一的正常 let：收稿日期无标记脚注，不改变引用语义。
            harmless = re.match(r"\s*\\@makefnmark\s*=?\s*\\relax(?![A-Za-z@])", text[end:])
            if not harmless:
                raise ValueError("终稿含自定义命令别名，引用范围需人工确认")
            pos = end + harmless.end()
            continue
        if name == "ifthenelse":
            values = []
            pos = end
            for _ in range(3):
                value, pos = _group(text, pos)
                values.append(value)
            if any(_branch_effect(value, state["macros"]) for value in values):
                raise ValueError("条件分支影响引用、资源或加载，无法可靠判断")
            # 普通日期、作者/摘要显示条件不影响采用集合，无需执行或猜测分支。
            result.append(" ")
            continue
        if name in _UNSUPPORTED or name.lower().startswith("if") or name in {"else", "fi", "unless"}:
            raise ValueError(f"终稿含不能静态确定的条件、范围或动态命令：\\{name}")
        if name in {"usepackage", "RequirePackage"}:
            after = latex.skip_ws_comments(text, end)
            if after < len(text) and text[after] == "[":
                options, after = _group(text, after, "[", "]")
                packages, _ = _group(text, after)
                if "biblatex" in {value.strip() for value in packages.split(",")} and (
                        re.search(r"(?:^|,)\s*(?:refsection|refsegment|refcontext)\s*(?:=|,|$)",
                                  options, re.I) or "\\" in options):
                    raise ValueError("biblatex 包选项含独立文献作用域或动态设置，需人工确认")
        if name in {"begin", "end"}:
            env, after = _group(text, end)
            if env in _SCOPES:
                raise ValueError("终稿含 refsection/refsegment 或其他独立文献/文件作用域")
            if env == "document":
                if seen:
                    raise ValueError("input/include 子文件不应包含 document 环境")
                if name == "begin":
                    if state["begun"]:
                        raise ValueError("终稿含多个 document 环境")
                    state["begun"] = True
                else:
                    state["ended"] = True
                    result.append(text[match.start():after])
                    pos = len(text)
                    break
        if name == "printbibliography":
            after = latex.skip_ws_comments(text, end)
            if after < len(text) and text[after] == "[":
                value, _ = _group(text, after, "[", "]")
                _check_options(value, {"heading", "title", "env"})
        if name in {"input", "include"}:
            after = latex.skip_ws_comments(text, end)
            if after < len(text) and text[after] == "{":
                filename, pos = _group(text, after)
            elif name == "input":
                unbraced = re.match(r'[^\s{}%]+', text[after:])
                if not unbraced:
                    raise ValueError("input 文件名不能静态确定")
                filename, pos = unbraced.group(0), after + unbraced.end()
            else:
                raise ValueError("include 参数必须用花括号")
            child = _local_file(root, filename, ".tex")
            result.append(_read_tex(child, root, seen + (path,), state))
            continue
        result.append(match.group(0))
        pos = end
    result.append(text[pos:])
    if not seen and not (state["begun"] and state["ended"]):
        raise ValueError("无法确认完整终稿 document 环境")
    expanded = "".join(result)
    if not seen:
        # 整体花括号失衡意味着命令执行结构不可靠；不把残缺输入当正常零引用。
        depth, index = 0, 0
        while index < len(expanded):
            if expanded[index] == "\\":
                token = _COMMAND.match(expanded, index)
                index = token.end()
                continue
            if expanded[index] == "{":
                depth += 1
            elif expanded[index] == "}":
                depth -= 1
                if depth < 0:
                    raise ValueError("终稿花括号未配平")
            index += 1
        if depth:
            raise ValueError("终稿花括号未配平")
    return expanded


def _bib_refs(text: str) -> list[str]:
    """资源名称按组解析；addbibresource 的空格是路径一部分，绝不按空白拆。"""
    refs = []
    for match in _COMMAND.finditer(_mask_tex(text)):
        name = match.group(1)
        if name not in {"addbibresource", "bibliography", "addglobalbib", "addsectionbib"}:
            continue
        if name in {"addglobalbib", "addsectionbib"}:
            raise ValueError("不支持独立文献作用域资源")
        pos = latex.skip_ws_comments(text, match.end())
        if pos < len(text) and text[pos] == "[":
            value, pos = _group(text, pos, "[", "]")
            _check_options(value, {"encoding", "location"})
        value, _ = _group(text, pos)
        values = value.split(",") if name == "bibliography" else [value]
        if any(not one.strip() for one in values):
            raise ValueError("Bib 资源声明含空路径")
        refs.extend(one.strip() for one in values)
    return list(dict.fromkeys(refs))


def _citation_keys(text: str) -> tuple[set[str], bool]:
    keys, nocite_all = set(), False
    for match in _COMMAND.finditer(text):
        name = match.group(1).lower()
        if "cite" not in name:
            continue
        if name not in _CITES:
            raise ValueError(f"不支持静态判断的引用命令：{match.group(0)}")
        pos = match.end()
        if pos < len(text) and text[pos] == "*":
            pos += 1
        multiple = name in _MULTI_CITES
        while True:
            pos = latex.skip_ws_comments(text, pos)
            while pos < len(text) and text[pos] in "[(":
                opening = text[pos]
                _, pos = _group(text, pos, opening, "]" if opening == "[" else ")")
                pos = latex.skip_ws_comments(text, pos)
            value, pos = _group(text, pos)
            cited = {key.strip() for key in value.split(",")}
            if not all(cited) or any(re.search(r"[\s\\#{}=]", key) for key in cited):
                raise ValueError("引用键含宏、空值或不能静态确定的内容")
            if "*" in cited:
                if name != "nocite":
                    raise ValueError("仅 nocite 支持星号全量引用")
                nocite_all = True
                cited.discard("*")
            keys.update(cited)
            if name == "citefield":
                _, pos = _group(text, pos)
            pos = latex.skip_ws_comments(text, pos)
            if not multiple or pos >= len(text) or text[pos] not in "[({":
                break
    return keys, nocite_all


def _bib_problems(text: str, entries: list, findings: list) -> list[str]:
    problems = [f"Bib 解析问题：{item.detail}" for item in findings
                if item.level == bibparse.LEVEL_PROBLEM]
    if any(entry.broken or not entry.key for entry in entries):
        problems.append("Bib 有损坏或无键条目")
    for entry in entries:
        if any(field in entry.fields for field in ("xref", "entryset", "related", "execute")):
            problems.append(f"条目 {entry.key} 含不支持静态入藏的依赖/执行字段")
        if re.search(r"(?:^|,)\s*(?:skipbib|skipbiblist|dataonly)\s*(?:=|,|$)",
                     entry.fields.get("options", ""), re.I):
            problems.append(f"条目 {entry.key} 含文献隐藏选项，需人工确认实际采用范围")
        for field, start, end in bibparse.top_field_spans(entry.body):
            # 入库器不展开 @string；不能把宏名当作核实过的出版信息保存。
            literal = start > 0 and entry.body[start - 1] in '{"'
            value = entry.body[start:end].strip()
            if not literal and not re.fullmatch(r"\d+", value) and not (
                    field == "month" and value.lower() in _MONTHS):
                problems.append(f"条目 {entry.key} 的 {field} 使用未展开字符串/拼接表达式")
    gaps, pos = [], 0
    for entry in entries:
        gaps.append(text[pos:entry.start])
        pos = entry.end + 1
    gaps.append(text[pos:])
    if re.search(r"@\s*preamble\s*[{(]", "\n".join(gaps), re.I):
        problems.append("Bib 含 preamble，无法确认入藏条目所需的宏定义")
    return problems


def plan_manuscript(bib_file) -> list[dict]:
    """每篇原子计划：完整确认后才返回非空 keep/selected_text。

    同资源依赖递归保留并标 dependency；跨资源依赖、重复键、任一资源解析问题、
    缺键或未知范围均整篇 unresolved。selected_text 是推荐的唯一入库输入。
    unresolved job 的 text 也为空，以保护尚未接入 selected_text 的旧调用方。
    依赖键是原稿局部键，不保证与中央库一致；导入器须原子处理键冲突和依赖重映射。
    """
    root = Path(os.path.abspath(bib_file.path))
    relative = Path(bib_file.file)
    for _ in relative.parts:
        root = root.parent
    tex, keys, nocite_all, error, jobs = "", set(), False, "", []
    reason_code, missing = "unresolved", set()
    try:
        root = _root_path(root)
        expected = Path(bib_file.issue) / bib_file.slug
        if root.name != expected.name or root.parent.name != bib_file.issue:
            raise ValueError("稿件标识与期目录不一致")
        texs = [name for name, mode in _children(root)
                if Path(name).suffix.lower() == ".tex" and not _ignored(name)]
        tag = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "",
                     re.sub(r"^\d{2}[\s_-]+", "", bib_file.slug).lower())
        matched = [name for name in texs
                   if re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", Path(name).stem.lower()) == tag]
        candidates = matched or texs
        if len(candidates) != 1:
            raise ValueError("无法唯一确定终稿 TeX；请保留明确的同名主稿")
        tex = candidates[0]
        text = _read_tex(_local_file(root, tex, ".tex"), root)
        refs = _bib_refs(text)
        keys, nocite_all = _citation_keys(text)
        if not keys and not nocite_all:
            reason_code = "no_citations"
            raise ValueError("未确认引用键；纯文本脚注/编号不能按 Bib 顺序推断")
        if not refs:
            raise _MissingResource("终稿未明确声明 Bib 资源")
        resource_paths = list(dict.fromkeys(_local_file(root, ref, ".bib") for ref in refs))
        problems, table, owner = [], {}, {}
        for path in resource_paths:
            try:
                raw = _read_bytes(path, root).decode("utf-8-sig")
            except FileNotFoundError as exc:
                raise _MissingResource("找不到终稿声明的 Bib 资源") from exc
            if "\ufffd" in raw:
                raise ValueError("Bib 含替换字符，文献信息可能损坏")
            entries, findings = bibparse.parse_entries(raw)
            jobs.append({"path": str(path), "text": raw, "entries": entries, "warning": ""})
            problems.extend(_bib_problems(raw, entries, findings))
            for entry in entries:
                if entry.key in table:
                    problems.append(f"资源内或跨资源重复键：{entry.key}")
                table[entry.key], owner[entry.key] = entry, path
        # 只有全部声明资源已读完且完整解析，才有资格确证缺键。
        # 损坏块、重复键或不支持的 Bib 语义下，未读到不等于不存在。
        resources_complete = not problems
        if resources_complete:
            missing = keys - table.keys()
        if missing:
            problems.append("终稿引用键在 Bib 中缺失：" + "、".join(sorted(missing)))
        for key, entry in table.items():
            if any(dep in owner and owner[dep] != owner[key] for dep in dep_keys(entry.fields)):
                problems.append(f"条目 {key} 含跨资源依赖；当前不安全合并此类稿件")
        direct = set(table) if nocite_all else keys
        keep, dependency_problems = closure(direct, table)
        if resources_complete:
            missing.update(keep - table.keys())
        problems.extend(dependency_problems)
        if any(not table[key].fields for key in keep if key in table):
            problems.append("采用条目或依赖条目缺少字段")
        if problems:
            if missing:
                reason_code = "missing_keys"
            raise ValueError("；".join(dict.fromkeys(problems)))
        reason_code = "ok"
    except (OSError, UnicodeError, ValueError) as exc:
        if isinstance(exc, _MissingResource):
            reason_code = "missing_resource"
        error, keep, direct = str(exc), set(), set()
    if not jobs:
        error = error or "没有可确认的 Bib 来源，未纳入入藏"
        keep, direct = set(), set()
        jobs = [{"path": "", "text": "", "entries": [], "warning": ""}]
    for job in jobs:
        local_keep = {entry.key for entry in job["entries"] if entry.key in keep}
        rows = [{"key": entry.key, "line": entry.line,
                 "status": "unresolved" if error else "used" if entry.key in local_keep else "uncited",
                 "role": "citation" if entry.key in direct else
                         "dependency" if entry.key in local_keep else "",
                 "reason": error if error else "" if entry.key in local_keep else "终稿未引用"}
                for entry in job["entries"]]
        selected = job["text"]
        for entry in reversed(job["entries"]):
            if entry.key not in local_keep:
                selected = selected[:entry.start] + selected[entry.end + 1:]
        job["keep"] = local_keep
        job["selected_text"] = "" if error else selected
        if error:
            job["text"] = ""
        job["selection"] = {
            "status": "unresolved" if error else "ok", "reason": error, "tex": tex,
            "reason_code": reason_code,
            "nocite_all": nocite_all, "cited_keys": sorted(keys),
            "missing_keys": sorted(missing),
            "unresolved_keys": {key: error for key in sorted(keys)} if error else {},
            "entries": rows, "selected": len(local_keep),
            "direct_selected": sum(row["role"] == "citation" and row["status"] == "used" for row in rows),
            "dependency_keys": sorted(local_keep - direct),
            "uncited": sum(row["status"] == "uncited" for row in rows),
            "unresolved": sum(row["status"] == "unresolved" for row in rows),
        }
    return jobs
