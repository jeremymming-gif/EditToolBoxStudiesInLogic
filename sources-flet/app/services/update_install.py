"""Download, verify and stage updates; detached native helpers replace the app.

Only installation files are replaced. Backups are removed after a successful
relaunch and restored on failure; helpers can run after the bundled Python
runtime exits. No dependency on source Python.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
import zipfile

from services import tls_context, update_check

__all__ = [
    "UpdateInstallError", "sha256_file", "verify_file", "download", "extract",
    "find_staged_app", "download_and_stage", "can_self_install",
    "install_macos", "install_windows", "build_macos_helper_script",
    "build_windows_helper_script", "replace_macos_bundle", "rollback_macos_bundle",
    "replace_windows_files", "rollback_windows_files", "cleanup_stale_staging",
]

APP_NAME = "编辑部工具箱"
CHUNK_SIZE = 128 * 1024


class UpdateInstallError(Exception):
    """An update could not be prepared or installed; the UI can offer a download."""


def sha256_file(path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_file(path, sha256_hex: str, size: int | None = None) -> tuple[bool, str]:
    if not isinstance(sha256_hex, str) or not re.fullmatch(
            r"[0-9a-fA-F]{64}", sha256_hex.strip()):
        return False, "no_sha256"
    try:
        if size is not None and Path(path).stat().st_size != size:
            return False, "size_mismatch"
        if sha256_file(path) != sha256_hex.strip().lower():
            return False, "sha256_mismatch"
    except OSError:
        return False, "file_error"
    return True, ""


def download(url, dest, on_progress=None, urlopen=None, timeout=30) -> Path:
    """Publish a complete download by atomic rename; discard interrupted .part files."""
    destination = Path(dest)
    partial = destination.with_name(destination.name + ".part")
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if urlopen is None:
            response_context = urllib.request.urlopen(
                url, timeout=timeout, context=tls_context.default_context())
        else:
            response_context = urlopen(url, timeout=timeout)
        with response_context as response, partial.open("wb") as handle:
            length = getattr(response, "headers", {}).get("Content-Length")
            try:
                total = int(length) if length is not None else None
            except (ValueError, TypeError):
                total = None
            if total is not None and total < 0:
                total = None
            done = 0
            if on_progress is not None:
                on_progress(done, total)
            while block := response.read(CHUNK_SIZE):
                handle.write(block)
                done += len(block)
                if on_progress is not None:
                    on_progress(done, total)
            if total is not None and done != total:
                raise UpdateInstallError("size_mismatch")
        partial.replace(destination)
        return destination
    except Exception as exc:
        try:
            partial.unlink(missing_ok=True)
        except OSError:
            pass
        if isinstance(exc, UpdateInstallError):
            raise
        raise UpdateInstallError(f"download_failed: {exc}") from exc


def _archive_key(parts) -> tuple[str, ...]:
    return tuple(part.casefold() for part in parts)


def _resolve_archive_parts(parts, links) -> list[str]:
    pending = list(parts)
    resolved = []
    expansions = 0
    while pending:
        part = pending.pop(0)
        if part == "..":
            if not resolved:
                raise UpdateInstallError("unsafe_archive_link")
            resolved.pop()
        elif part != ".":
            resolved.append(part)
            target = links.get(_archive_key(resolved))
            if target is not None:
                expansions += 1
                if expansions > 40:
                    raise UpdateInstallError("unsafe_archive_link")
                resolved.pop()
                pending = list(target) + pending
    return resolved


def _check_archive(archive: zipfile.ZipFile) -> None:
    # Resolve archive symlinks as a graph before invoking ditto. Checking only
    # lexical '..' depth misses escapes through another symlinked directory.
    members = []
    raw_links = []
    for entry in archive.infolist():
        name = entry.filename.replace("\\", "/")
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or ":" in name:
            raise UpdateInstallError("unsafe_archive_path")
        members.append(path.parts)
        if stat.S_ISLNK(entry.external_attr >> 16):
            target = archive.read(entry).decode("utf-8").replace("\\", "/")
            if (not target or PurePosixPath(target).is_absolute() or ":" in target
                    or not path.parts):
                raise UpdateInstallError("unsafe_archive_link")
            raw_links.append((path.parts, PurePosixPath(target).parts))
    # A link can live under a directory that is itself a link (or an alias of
    # one). Register every link under its canonical parent path, iterating to a
    # fixed point because a link may appear before the directory it aliases.
    links = {_archive_key(parts): target for parts, target in raw_links}
    for _ in range(41):
        moved = {}
        for parts, target in raw_links:
            parent, name = parts[:-1], parts[-1]
            try:
                canonical_parent = _resolve_archive_parts(parent, links)
            except UpdateInstallError:
                canonical_parent = list(parent)
            moved[_archive_key([*canonical_parent, name])] = target
        if moved == links:
            break
        links = moved
    else:
        raise UpdateInstallError("unsafe_archive_link")
    for member in members:
        _resolve_archive_parts(member, links)


def extract(zip_path, dest_dir) -> None:
    destination = Path(dest_dir)
    try:
        with zipfile.ZipFile(zip_path) as archive:
            _check_archive(archive)
            destination.mkdir(parents=True, exist_ok=True)
            if sys.platform == "darwin":
                subprocess.run(["ditto", "-x", "-k", str(zip_path), str(destination)],
                               check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            elif sys.platform == "win32":
                archive.extractall(destination)
            else:
                raise UpdateInstallError("unsupported_platform")
    except Exception as exc:
        if isinstance(exc, UpdateInstallError):
            raise
        raise UpdateInstallError(f"extract_failed: {exc}") from exc


def find_staged_app(extract_dir) -> Path:
    root = Path(extract_dir)
    if sys.platform == "darwin":
        name = f"{APP_NAME}.app"
        candidates = ([root] if root.name == name else []) + list(root.rglob(name))
        matches = [path for path in candidates if path.is_dir() and not path.is_symlink()
                   and "__MACOSX" not in path.parts]
    elif sys.platform == "win32":
        matches = [path.parent for path in root.rglob(f"{APP_NAME}.exe")
                   if path.is_file() and not path.is_symlink() and "__MACOSX" not in path.parts]
    else:
        raise UpdateInstallError("unsupported_platform")
    if len(matches) != 1:
        raise UpdateInstallError("staged_app_not_found" if not matches else "ambiguous_staged_app")
    return matches[0]


def download_and_stage(info: dict, *, on_progress=None, on_stage=None, urlopen=None,
                       timeout: int = 30, tmp_root=None) -> Path:
    sha = update_check.expected_sha256(info)
    if not sha:
        raise UpdateInstallError("no_sha256")
    root = None
    try:
        root = Path(tempfile.mkdtemp(prefix="slcn-update-", dir=tmp_root))
        archive = download(update_check.download_url(info), root / "update.zip",
                           on_progress=on_progress, urlopen=urlopen, timeout=timeout)
        if on_stage is not None:
            on_stage("verify")
        ok, reason = verify_file(archive, sha, update_check.expected_size(info))
        if not ok:
            raise UpdateInstallError(reason)
        if on_stage is not None:
            on_stage("extract")
        extract(archive, root / "extracted")
        return find_staged_app(root / "extracted")
    except Exception as exc:
        if root is not None:
            shutil.rmtree(root, ignore_errors=True)
        if isinstance(exc, UpdateInstallError):
            raise
        raise UpdateInstallError(f"stage_failed: {exc}") from exc


def can_self_install() -> bool:
    if not getattr(sys, "frozen", False):
        return False
    try:
        executable = Path(sys.executable).resolve()
        if not executable.is_file():
            return False
        if sys.platform == "darwin":
            return (executable.parent.name == "MacOS"
                    and executable.parent.parent.name == "Contents"
                    and executable.parent.parent.parent.suffix == ".app"
                    and executable.parent.parent.parent.is_dir())
        if sys.platform == "win32":
            return (executable.name == f"{APP_NAME}.exe"
                    and (executable.parent / "SLCNEngine").is_dir())
    except (OSError, ValueError, TypeError):
        pass
    return False


def _remove(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def _distinct_paths(installed: Path, staged: Path) -> None:
    a, b = installed.resolve(), staged.resolve()
    if a == b or a in b.parents or b in a.parents:
        raise UpdateInstallError("overlapping_install_paths")


def _unique_sibling(path: Path, suffix: str) -> Path:
    return path.with_name(f"{path.name}.{uuid.uuid4().hex}.{suffix}")


def rollback_macos_bundle(bundle, backup) -> None:
    installed, saved = Path(bundle), Path(backup)
    _distinct_paths(installed, saved)
    if not saved.is_dir():
        raise UpdateInstallError("backup_not_found")
    try:
        _remove(installed)
        shutil.move(str(saved), str(installed))
    except OSError as exc:
        raise UpdateInstallError(f"rollback_failed: {exc}; backup={saved}") from exc


def replace_macos_bundle(bundle, staged_app) -> Path:
    """Filesystem transaction without process launch; return the retained backup."""
    installed, staged = Path(bundle), Path(staged_app)
    _distinct_paths(installed, staged)
    if not installed.is_dir() or not staged.is_dir():
        raise UpdateInstallError("app_not_found")
    backup = _unique_sibling(installed, "backup")
    candidate = _unique_sibling(installed, "update-new")
    try:
        shutil.copytree(staged, candidate, symlinks=True)
        shutil.move(str(installed), str(backup))
        shutil.move(str(candidate), str(installed))
        return backup
    except Exception as exc:
        if backup.exists():
            rollback_macos_bundle(installed, backup)
        raise UpdateInstallError(f"replace_failed: {exc}") from exc
    finally:
        _remove(candidate)


def rollback_windows_files(exe, backup) -> None:
    executable, saved = Path(exe), Path(backup)
    if saved.resolve() == executable.parent.resolve():
        raise UpdateInstallError("overlapping_install_paths")
    if not saved.is_dir() or not any((saved / name).exists()
                                   for name in (executable.name, "SLCNEngine")):
        raise UpdateInstallError("backup_not_found")
    try:
        # Only restore items actually backed up. This also handles a failure in
        # the middle of the backup phase, before the engine has been moved.
        for name in (executable.name, "SLCNEngine"):
            source = saved / name
            if source.exists():
                target = executable.parent / name
                _remove(target)
                shutil.move(str(source), str(target))
    except OSError as exc:
        raise UpdateInstallError(f"rollback_failed: {exc}; backup={saved}") from exc


def replace_windows_files(exe, staged_dir) -> Path:
    """Replace the executable/engine pair, preserving unrelated settings/files."""
    executable, staged = Path(exe), Path(staged_dir)
    _distinct_paths(executable.parent, staged)
    if (not executable.is_file() or not (executable.parent / "SLCNEngine").is_dir()
            or not (staged / executable.name).is_file()
            or not (staged / "SLCNEngine").is_dir()):
        raise UpdateInstallError("app_not_found")
    backup = _unique_sibling(executable.parent / "slcn-update", "backup")
    backup.mkdir()
    try:
        for name in (executable.name, "SLCNEngine"):
            shutil.move(str(executable.parent / name), str(backup / name))
        shutil.copy2(staged / executable.name, executable)
        shutil.copytree(staged / "SLCNEngine", executable.parent / "SLCNEngine")
        return backup
    except Exception as exc:
        if any((backup / name).exists() for name in (executable.name, "SLCNEngine")):
            rollback_windows_files(executable, backup)
        raise UpdateInstallError(f"replace_failed: {exc}") from exc


def _pid(pid: int | None) -> int:
    value = os.getpid() if pid is None else pid
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise UpdateInstallError("invalid_pid")
    return value


def build_macos_helper_script(bundle: str, staged_app: str, pid: int | None = None) -> str:
    """Standalone /bin/sh transaction. All paths are shell quoted literals."""
    return f'''#!/bin/sh
bundle={shlex.quote(str(bundle))}
staged={shlex.quote(str(staged_app))}
backup="${{bundle}}.update-backup-$$"
candidate="${{bundle}}.update-new-$$"
backed_up=0
rollback() {{
    trap - HUP INT TERM
    if [ "$backed_up" = 1 ]; then
        if [ -e "$bundle" ]; then /bin/rm -rf "$bundle" || return 1; fi
        /bin/mv "$backup" "$bundle" || return 1
    fi
    /bin/rm -rf "$candidate"
    /usr/bin/open -n "$bundle"
}}
trap 'rollback; exit 1' HUP INT TERM
while kill -0 {_pid(pid)} 2>/dev/null; do /bin/sleep 1; done
if [ -e "$backup" ] || [ -e "$candidate" ]; then
    /usr/bin/open -n "$bundle"
    exit 1
fi
if ! /usr/bin/ditto "$staged" "$candidate"; then rollback; exit 1; fi
if ! /bin/mv "$bundle" "$backup"; then rollback; exit 1; fi
backed_up=1
if ! /bin/mv "$candidate" "$bundle"; then rollback; exit 1; fi
if ! /usr/bin/open -n "$bundle"; then rollback; exit 1; fi
/bin/rm -rf "$backup"
/bin/rm -rf "$(dirname "$0")"
exit 0
'''


def _ps_quote(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def build_windows_helper_script(exe: str, staged_dir: str, pid: int | None = None) -> str:
    """Standalone PowerShell transaction; -LiteralPath protects metacharacters."""
    return f'''$ErrorActionPreference = 'Stop'
$exe = {_ps_quote(exe)}
$staged = {_ps_quote(staged_dir)}
$installDir = Split-Path -Parent $exe
$exeName = Split-Path -Leaf $exe
$backup = Join-Path $installDir ('slcn-update-backup-' + [guid]::NewGuid().ToString('N'))
$names = @($exeName, 'SLCNEngine')
$backedUp = @()
try {{
    $oldProcess = Get-Process -Id {_pid(pid)} -ErrorAction SilentlyContinue
    if ($null -ne $oldProcess) {{ $oldProcess | Wait-Process -ErrorAction Stop }}
    if (!(Test-Path -LiteralPath (Join-Path $staged $exeName) -PathType Leaf) -or
        !(Test-Path -LiteralPath (Join-Path $staged 'SLCNEngine') -PathType Container)) {{
        throw 'staged_app_not_found'
    }}
    New-Item -ItemType Directory -Path $backup | Out-Null
    foreach ($name in $names) {{
        Move-Item -LiteralPath (Join-Path $installDir $name) -Destination (Join-Path $backup $name)
        $backedUp += $name
    }}
    foreach ($name in $names) {{
        Copy-Item -LiteralPath (Join-Path $staged $name) -Destination (Join-Path $installDir $name) -Recurse
    }}
    Start-Process -FilePath $exe -WorkingDirectory $installDir -ErrorAction Stop
    Remove-Item -LiteralPath $backup -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $PSScriptRoot -Recurse -Force -ErrorAction SilentlyContinue
}} catch {{
    $installError = $_
    # Restore only items whose backup move completed; keep unrelated files.
    foreach ($name in $backedUp) {{
        $target = Join-Path $installDir $name
        if (Test-Path -LiteralPath $target) {{ Remove-Item -LiteralPath $target -Recurse -Force }}
        Move-Item -LiteralPath (Join-Path $backup $name) -Destination $target
    }}
    Start-Process -FilePath $exe -WorkingDirectory $installDir -ErrorAction SilentlyContinue
    throw $installError
}}
'''


def cleanup_stale_staging(max_age_hours=24, now=None, temp_root=None) -> int:
    """Delete abandoned staging/helper directories older than max_age_hours.

    Best effort: a missing or unreadable root, and failures for individual
    entries, never propagate. Only directories (not files or symlinks) are
    considered. Returns the number of directories removed.
    """
    removed = 0
    try:
        root = Path(temp_root) if temp_root is not None else Path(tempfile.gettempdir())
        cutoff = (time.time() if now is None else now) - max_age_hours * 3600
        entries = list(root.iterdir())
    except Exception:
        return 0
    for entry in entries:
        try:
            if not entry.name.startswith(("slcn-update-", "slcn-update-helper-")):
                continue
            if entry.is_symlink() or not entry.is_dir():
                continue
            if entry.stat().st_mtime >= cutoff:
                continue
            shutil.rmtree(entry)
            removed += 1
        except Exception:
            continue
    return removed


def _write_and_start_helper(script: str, *, windows: bool) -> Path:
    try:
        helper_dir = Path(tempfile.mkdtemp(prefix="slcn-update-helper-"))
        path = helper_dir / ("install.ps1" if windows else "install.sh")
        # Windows PowerShell 5.1 needs a BOM for non-ASCII installation names.
        path.write_text(script, encoding="utf-8-sig" if windows else "utf-8")
        path.chmod(0o700)
        command = (["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                    "Bypass", "-File", str(path)] if windows else ["/bin/sh", str(path)])
        kwargs = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                  "stderr": subprocess.DEVNULL, "close_fds": True}
        if windows:
            # Constants are numeric to keep script generation testable on macOS.
            kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        subprocess.Popen(command, **kwargs)
        return path
    except Exception as exc:
        raise UpdateInstallError(f"helper_start_failed: {exc}") from exc


def install_macos(bundle: str, staged_app: str, pid: int | None = None) -> Path:
    if not getattr(sys, "frozen", False):
        raise UpdateInstallError("not_frozen")
    installed, staged = Path(bundle).resolve(), Path(staged_app).resolve()
    _distinct_paths(installed, staged)
    if not installed.is_dir() or not staged.is_dir():
        raise UpdateInstallError("app_not_found")
    return _write_and_start_helper(
        build_macos_helper_script(str(installed), str(staged), pid), windows=False)


def install_windows(exe: str, staged_dir: str, pid: int | None = None) -> Path:
    if not getattr(sys, "frozen", False):
        raise UpdateInstallError("not_frozen")
    executable, staged = Path(exe).resolve(), Path(staged_dir).resolve()
    _distinct_paths(executable.parent, staged)
    if (not executable.is_file() or not (executable.parent / "SLCNEngine").is_dir()
            or not (staged / executable.name).is_file()
            or not (staged / "SLCNEngine").is_dir()):
        raise UpdateInstallError("app_not_found")
    return _write_and_start_helper(
        build_windows_helper_script(str(executable), str(staged), pid), windows=True)
