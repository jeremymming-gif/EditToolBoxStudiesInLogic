"""B-408 TOC candidate transaction, independent of layout and compilation.

``candidateId`` is an opaque, single-use manifest token for ``adopt``. Preparing
another candidate invalidates the previous token. Only the four fixed TOC files
are delivered. Backups (including missing-file states) persist outside tmp.
The caller owns business validation and must pass its pre-read ``inputs`` as
``expected`` when it reads inputs before calling this module. The CLI must hold
``issuewrite.issue_write_guard`` for cross-process serialization; an in-memory
lock serializes threads without leaving stale filesystem locks. Four atomic
file replacements roll back together on failure.
This is exception recovery, not a power-loss-atomic four-file commit.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Callable
from weakref import WeakValueDictionary

_NAMES = ("Chinese Content.tex", "contents.tex", "Chinese Content.pdf", "contents.pdf")
_TOKEN = re.compile(r"([0-9a-f]{32})\.([0-9a-f]{64})\Z")
_WORK = ".toolbox-tmp"
_CURRENT = ".toc-candidate-current"
_LOCKS_GUARD = threading.Lock()
_LOCKS: WeakValueDictionary[str, threading.RLock] = WeakValueDictionary()


def _path(value: Path) -> Path:
    path = Path(os.path.abspath(os.fspath(value)))
    for part in (path, *path.parents):
        # macOS supplies these two system aliases; user-controlled links fail.
        if part.is_symlink() and str(part) not in ("/tmp", "/var"):
            raise ValueError(f"事务路径不得经过链接：{part}")
    return path.resolve()


def _directory(path: Path, *, missing: bool = False) -> dict:
    _path(path)
    try:
        st = path.lstat()
    except FileNotFoundError:
        if missing:
            return {"path": str(path), "state": "missing"}
        raise
    if not stat.S_ISDIR(st.st_mode):
        raise ValueError(f"事务目录不是实际目录：{path}")
    return {"path": str(path), "state": "directory", "device": st.st_dev,
            "inode": st.st_ino, "mode": stat.S_IMODE(st.st_mode)}


def _read(path: Path) -> tuple[bytes, dict]:
    _path(path)
    # O_NOFOLLOW and fstat reject both final links and hard-linked input files.
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                 | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise ValueError(f"事务文件必须是无链接的普通文件：{path}")
        data = stream.read()
        # Reading may update atime; it is not an input mutation. Keep identity,
        # links, permissions, size and nanosecond modification/change times strict.
        def identity(info):
            return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
                    info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        if (identity(os.fstat(stream.fileno())) != identity(st)
                or identity(path.lstat()) != identity(st)):
            raise ValueError(f"读取期间文件已变化：{path}")
    return data, {"path": str(path), "state": "file", "size": len(data),
                  "mode": stat.S_IMODE(st.st_mode), "device": st.st_dev,
                  "inode": st.st_ino, "mtime": st.st_mtime_ns,
                  "ctime": st.st_ctime_ns, "sha256": hashlib.sha256(data).hexdigest()}


def _file(path: Path) -> dict:
    try:
        return _read(path)[1]
    except FileNotFoundError:
        return {"path": str(path), "state": "missing"}


def _toc(issue: Path) -> Path:
    matches = []
    for p in issue.iterdir():
        if p.name.startswith("000"):
            if p.is_symlink():
                raise ValueError("000 目录不得为链接")
            if p.is_dir():
                matches.append(p)
    if len(matches) > 1:
        raise ValueError("发现多个 000 目录，无法确认正式目录")
    return matches[0] if matches else issue / "000 Table of Contents"


def inputs(report: Path, settings_path: Path) -> dict:
    """Fingerprint explicit issue-local inputs, missing states and old four files.

    No manuscript/settings discovery is performed. No directory is created.
    """
    report, settings_path = _path(report), _path(settings_path)
    if report.parent != settings_path.parent or report == settings_path:
        raise ValueError("报告与设置必须为同一期目录下的不同文件")
    issue = report.parent
    toc = _toc(issue)
    result = {"issue": _directory(issue), "report": _file(report),
              "settings": _file(settings_path), "toc": _directory(toc, missing=True),
              "original": [_file(toc / n) for n in _NAMES]}
    if result["report"]["state"] != "file":
        raise ValueError("信息检查报告不存在")
    return result


def _same(actual: dict, expected: dict | None) -> None:
    if expected is None or actual == expected:
        return
    for key, label in (("report", "检查报告"), ("settings", "目录设置"), ("issue", "期目录")):
        if actual.get(key) != expected.get(key):
            raise ValueError(f"{label}已变化；请重新生成候选")
    raise ValueError("原有目录已变化；请重新生成候选")


def _same_manifest(actual: dict, expected: dict) -> None:
    """Compare snapshots without rewriting the token-bound manifest.

    Opening a candidate PDF on macOS can update last-used xattrs and ctime.
    Ignore only that timestamp between snapshots of the two preview PDFs.
    _read still requires a stable identity throughout every individual read.
    """
    _same(actual["inputs"], expected["inputs"])

    def comparable(snapshot: dict) -> dict:
        files = [dict(item) for item in snapshot["files"]]
        for name, item in zip(_NAMES, files):
            if name.endswith(".pdf") and item["state"] == "file":
                item.pop("ctime", None)
        return {**snapshot, "files": files}

    if comparable(actual) != comparable(expected):
        raise ValueError("候选目录或其中的 TeX、PDF 已变化；请重新生成候选")


def _json(data: dict) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def _stage(path: Path, data: bytes, mode: int = 0o600) -> Path:
    _directory(path.parent)
    temp = path.with_name(".toc-write-" + uuid.uuid4().hex)
    try:
        with temp.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, mode)
        return temp
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def _atomic(path: Path, data: bytes) -> None:
    _path(path)
    temp = _stage(path, data)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _mkdir(path: Path) -> None:
    _path(path)
    path.mkdir(mode=0o700, exist_ok=True)
    _directory(path)


@contextmanager
def _locked(issue: Path, *, create: bool):
    work = issue / _WORK
    if create:
        _mkdir(work)
    _directory(work)
    # The CLI holds issuewrite.issue_write_guard for cross-process exclusion.
    # This reentrant lock serializes threaded calls and releases on unwinding.
    # Ignore legacy mkdir locks: they have no live owner or authority anymore.
    key = str(issue.resolve())
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[key] = lock
    with lock:
        yield work


def _manifest(report: Path, settings: Path, folder: Path, pages: dict, source_stamp: str = '') -> dict:
    return {"version": 1, "inputs": inputs(report, settings),
            **({'sourceStamp': source_stamp} if source_stamp else {}),
            "folder": _directory(folder), "pages": pages,
            "files": [_file(folder / n) for n in _NAMES]}


def _pages(value: dict) -> dict:
    if (not isinstance(value, dict) or set(value) != {"zh", "en"}
            or any(type(value[k]) is not int or not 1 <= value[k] <= 2 for k in ("zh", "en"))):
        raise ValueError("候选必须有双语有效页数（各 1–2 页）")
    return dict(value)


def _result(token: str, folder: Path, pages: dict, *, backup: Path | None = None,
            toc: Path | None = None) -> dict:
    return {"candidateId": token, "candidateDir": str(folder), "pages": dict(pages),
            "adopted": backup is not None, "backupDir": str(backup) if backup else "",
            "tocDir": str(toc if toc is not None else folder)}


def prepare(report: Path, settings_path: Path, build: Callable[[Path], dict], *,
            expected: dict | None = None, source_stamp: str = '') -> dict:
    """Build a private candidate; never create/overwrite the formal TOC directory."""
    report, settings_path = _path(report), _path(settings_path)
    before = inputs(report, settings_path)
    _same(before, expected)
    with _locked(report.parent, create=True) as work:
        _same(inputs(report, settings_path), before)
        nonce = uuid.uuid4().hex
        folder = work / ("toc-candidate-" + nonce)
        folder.mkdir(mode=0o700)
        identity = _directory(folder)
        try:
            pages = _pages(build(folder))
        except (ValueError, OSError):
            raise
        except Exception as exc:
            raise ValueError(f"候选生成失败：{exc}") from exc
        if _directory(folder) != identity:
            raise ValueError("生成期间候选目录被替换")
        manifest = _manifest(report, settings_path, folder, pages, source_stamp)
        _same(manifest["inputs"], before)
        if any(f["state"] != "file" or f["size"] == 0 for f in manifest["files"]):
            raise ValueError("候选缺少固定名双语 TeX/PDF 四件套或有空文件")
        token = nonce + "." + hashlib.sha256(_json(manifest)).hexdigest()
        _atomic(folder / ".candidate.json", _json(manifest))
        _same_manifest(_manifest(report, settings_path, folder, pages, source_stamp), manifest)
        _atomic(work / _CURRENT, token.encode("ascii"))
        return _result(token, folder, pages)


def adopt(report: Path, settings_path: Path, token: str, *, expected: dict | None = None,
          on_commit: Callable[[dict], None] | None = None, source_stamp: str = '') -> dict:
    """Revalidate token and all inputs, back up fixed files, replace or roll back.

    Backups are kept on success and failure. A token is consumed before the first
    formal replacement, including a subsequently rolled-back adoption attempt.
    ``on_commit`` receives the result after all four replacements, inside the
    rollback boundary. It should atomically publish its receipt as its last
    fallible action; arbitrary external callback side effects cannot be undone.
    """
    report, settings_path = _path(report), _path(settings_path)
    before = inputs(report, settings_path)
    _same(before, expected)
    match = _TOKEN.fullmatch(token) if isinstance(token, str) else None
    if match is None:
        raise ValueError("候选 token 格式无效")
    with _locked(report.parent, create=False) as work:
        if _read(work / _CURRENT)[0] != token.encode("ascii"):
            raise ValueError("候选 token 已过期或已采用")
        folder = work / ("toc-candidate-" + match[1])
        manifest = json.loads(_read(folder / ".candidate.json")[0])
        if not isinstance(manifest, dict) or hashlib.sha256(_json(manifest)).hexdigest() != match[2]:
            raise ValueError("候选清单被篡改")
        pages = _pages(manifest.get("pages"))
        if manifest.get('sourceStamp', '') != source_stamp:
            raise ValueError('稿件或取值方式已变，请重新检查并生成目录。')
        _same_manifest(_manifest(report, settings_path, folder, pages, source_stamp), manifest)
        _same(manifest["inputs"], before)
        return _adopt(report, settings_path, token, work, folder, pages, manifest,
                      on_commit=on_commit)


def _adopt(report: Path, settings: Path, token: str, work: Path, folder: Path,
           pages: dict, manifest: dict, *,
           on_commit: Callable[[dict], None] | None = None) -> dict:
    before = manifest["inputs"]
    toc = Path(before["toc"]["path"])
    old = {f["path"]: f for f in before["original"]}
    # Private bytes are captured before staging, and checked again before commit.
    new_bytes = {n: _read(folder / n)[0] for n in _NAMES}
    old_bytes = {n: _read(toc / n)[0] for n in _NAMES if old[str(toc / n)]["state"] == "file"}
    stamp = manifest.get('sourceStamp', '')
    _same_manifest(_manifest(report, settings, folder, pages, stamp), manifest)
    backup_root = report.parent / ".toolbox-backups"
    _mkdir(backup_root)
    backup = backup_root / ("toc-" + uuid.uuid4().hex)
    backup.mkdir(mode=0o700)
    _atomic(backup / "original.json", _json(before))
    for n, data in old_bytes.items():
        _atomic(backup / n, data)
    staged = []
    replaced = []
    created = False
    try:
        if before["toc"]["state"] == "missing":
            toc.mkdir()
            created = True
        for n in _NAMES:
            staged.append((_stage(toc / n, new_bytes[n]), toc / n))
        actual = _manifest(report, settings, folder, pages, stamp)
        if created:
            actual["inputs"]["toc"] = before["toc"]
        _same_manifest(actual, manifest)
        _atomic(work / _CURRENT, b"consumed")
        for temp, target in staged:
            os.replace(temp, target)
            replaced.append(target.name)
        result = _result(token, folder, pages, backup=backup, toc=toc)
        if on_commit is not None:
            on_commit(result)
        return result
    except BaseException as exc:
        errors = []
        for n in reversed(replaced):
            try:
                if n in old_bytes:
                    temp = _stage(toc / n, old_bytes[n], old[str(toc / n)]["mode"])
                    try:
                        os.replace(temp, toc / n)
                    finally:
                        temp.unlink(missing_ok=True)
                else:
                    (toc / n).unlink(missing_ok=True)
            except OSError as err:
                errors.append(f"{n}: {err}")
        if errors:
            raise OSError(f"采用失败且恢复未完成；原件备份 {backup}；{'；'.join(errors)}") from exc
        if not isinstance(exc, Exception):
            raise
        raise OSError(f"采用失败，原件已恢复；备份 {backup}：{exc}") from exc
    finally:
        for temp, _ in staged:
            temp.unlink(missing_ok=True)
        if created and not replaced:
            toc.rmdir()
        elif created and any(not (toc / n).exists() for n in _NAMES):
            # Empty newly-created TOC is removed after a successful rollback.
            try:
                toc.rmdir()
            except OSError:
                pass
