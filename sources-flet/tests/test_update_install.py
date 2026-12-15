"""B-399 update services: entirely offline; helpers never launch real apps."""
from __future__ import annotations

import hashlib
import io
import os
import ssl
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from services import tls_context as TLS
from services import update_install as UI


@pytest.mark.parametrize("certifi_mode,fallback,expected", [
    ("present", True, "certifi"), ("missing", True, "system"),
    ("unavailable", True, "system"), ("unavailable", False, None),
    ("broken", True, "system"),
])
def test_tls_context_sources(monkeypatch, tmp_path, certifi_mode, fallback, expected):
    ca = tmp_path / "cacert.pem"
    ca.write_text("mock certificate")
    if certifi_mode == "unavailable":
        monkeypatch.setitem(sys.modules, "certifi", None)
    elif certifi_mode == "broken":
        def where():
            raise OSError("missing bundle")
        monkeypatch.setitem(sys.modules, "certifi", SimpleNamespace(where=where))
    else:
        monkeypatch.setitem(sys.modules, "certifi", SimpleNamespace(
            where=lambda: str(ca if certifi_mode == "present" else tmp_path / "absent")))
    isfile = TLS.os.path.isfile
    monkeypatch.setattr(TLS.os.path, "isfile", lambda p:
                        fallback if str(p) == "/etc/ssl/cert.pem" else isfile(p))
    seen = []
    context = object()
    monkeypatch.setattr(TLS.ssl, "create_default_context", lambda **kw:
                        seen.append(kw) or context)
    assert TLS.default_context() is context
    assert seen == ([{"cafile": str(ca)}] if expected == "certifi" else
                    [{"cafile": "/etc/ssl/cert.pem"}] if expected == "system" else [{}])


def test_tls_context_factory_failures_still_return_verifying_context(monkeypatch):
    def broken(**kw):
        raise OSError("bad CA file")
    monkeypatch.setattr(TLS.ssl, "create_default_context", broken)
    context = TLS.default_context()
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True


@pytest.mark.parametrize("sha,size,result", [
    ("good", 3, (True, "")), ("GOOD", None, (True, "")),
    ("good", 4, (False, "size_mismatch")),
    ("0" * 64, None, (False, "sha256_mismatch")),
    ("", None, (False, "no_sha256")),
    ("g" * 64, None, (False, "no_sha256")),
    ("a" * 63, None, (False, "no_sha256")),
])
def test_verify_file(tmp_path, sha, size, result):
    path = tmp_path / "file"
    path.write_bytes(b"abc")
    digest = hashlib.sha256(b"abc").hexdigest()
    assert UI.sha256_file(path) == digest
    if sha in ("good", "GOOD"):
        sha = digest if sha == "good" else digest.upper()
    assert UI.verify_file(path, sha, size) == result


class Response(io.BytesIO):
    def __init__(self, data, length=None):
        super().__init__(data)
        self.headers = {} if length is None else {"Content-Length": str(length)}


def test_download_atomic_publish_progress_and_injected_contract(tmp_path):
    dest = tmp_path / "release.zip"
    dest.write_bytes(b"old")
    data = b"new" * 100000
    progress = []

    def opener(url, *, timeout):
        assert (url, timeout) == ("https://example.invalid/update.zip", 7)
        return Response(data, len(data))

    def on_progress(done, total):
        assert dest.read_bytes() == b"old"
        assert dest.with_name(dest.name + ".part").is_file()
        progress.append((done, total))

    assert UI.download("https://example.invalid/update.zip", dest, on_progress,
                       opener, 7) == dest
    assert dest.read_bytes() == data
    assert not Path(str(dest) + ".part").exists()
    assert len(progress) > 1
    assert progress[-1] == (len(data), len(data))
    assert sorted(done for done, _ in progress) == [done for done, _ in progress]


def test_download_default_opener_uses_tls(monkeypatch, tmp_path):
    context = object()
    monkeypatch.setattr(TLS, "default_context", lambda: context)
    seen = []

    def opener(url, *, timeout, context):
        seen.append(context)
        return Response(b"abc")

    monkeypatch.setattr(UI.urllib.request, "urlopen", opener)
    progress = []
    UI.download("https://example.invalid/u", tmp_path / "a", lambda *v: progress.append(v))
    assert seen == [context]
    assert progress[-1] == (3, None)


@pytest.mark.parametrize("length", [2, 4])
def test_download_rejects_incorrect_content_length_and_preserves_dest(tmp_path, length):
    dest = tmp_path / "release.zip"
    dest.write_bytes(b"old")
    with pytest.raises(UI.UpdateInstallError, match="size_mismatch"):
        UI.download("https://example.invalid/u", dest,
                    urlopen=lambda *a, **k: Response(b"abc", length))
    assert dest.read_bytes() == b"old"
    assert not Path(str(dest) + ".part").exists()


def test_download_wraps_network_failure_and_cleans_partial_file(tmp_path):
    class Broken(Response):
        def read(self, size=-1):
            raise OSError("offline")
    dest = tmp_path / "a"
    with pytest.raises(UI.UpdateInstallError, match="offline"):
        UI.download("https://example.invalid/u", dest,
                    urlopen=lambda *a, **k: Broken(b""))
    assert not dest.exists()
    assert not Path(str(dest) + ".part").exists()


def _zip(path, files):
    with zipfile.ZipFile(path, "w") as archive:
        for name, value in files.items():
            archive.writestr(name, value)


def test_extract_windows_local_zip_and_find(monkeypatch, tmp_path):
    monkeypatch.setattr(UI.sys, "platform", "win32")
    archive = tmp_path / "a.zip"
    _zip(archive, {"pkg/编辑部工具箱.exe": b"exe", "pkg/SLCNEngine/engine": b"engine"})
    UI.extract(archive, tmp_path / "out")
    assert UI.find_staged_app(tmp_path / "out") == tmp_path / "out/pkg"
    assert (tmp_path / "out/pkg/编辑部工具箱.exe").read_bytes() == b"exe"


def test_extract_macos_uses_ditto_and_finds_bundle(monkeypatch, tmp_path):
    monkeypatch.setattr(UI.sys, "platform", "darwin")
    archive = tmp_path / "a.zip"
    _zip(archive, {"pkg/编辑部工具箱.app/Contents/MacOS/main": b"app"})
    seen = []

    def run(command, **kwargs):
        seen.append((command, kwargs))
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp_path / "out")

    monkeypatch.setattr(UI.subprocess, "run", run)
    UI.extract(archive, tmp_path / "out")
    assert seen[0][0] == ["ditto", "-x", "-k", str(archive), str(tmp_path / "out")]
    assert seen[0][1]["check"] is True
    assert UI.find_staged_app(tmp_path / "out") == tmp_path / "out/pkg/编辑部工具箱.app"


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_find_staged_missing_raises(monkeypatch, tmp_path, platform):
    monkeypatch.setattr(UI.sys, "platform", platform)
    with pytest.raises(UI.UpdateInstallError):
        UI.find_staged_app(tmp_path)


def test_extract_rejects_traversal(monkeypatch, tmp_path):
    monkeypatch.setattr(UI.sys, "platform", "win32")
    archive = tmp_path / "a.zip"
    _zip(archive, {"../escape": "bad"})
    with pytest.raises(UI.UpdateInstallError):
        UI.extract(archive, tmp_path / "out")
    assert not (tmp_path / "escape").exists()


def test_download_and_stage_verified_zip(monkeypatch, tmp_path):
    monkeypatch.setattr(UI.sys, "platform", "win32")
    archive = tmp_path / "source.zip"
    _zip(archive, {"pkg/编辑部工具箱.exe": b"app", "pkg/SLCNEngine/engine": b"engine"})
    data = archive.read_bytes()
    info = {"windows": "https://example.invalid/u", "windows_sha256":
            hashlib.sha256(data).hexdigest(), "windows_size": len(data)}
    monkeypatch.setattr(UI.update_check, "download_url", lambda info: info["windows"])
    staged = UI.download_and_stage(info, tmp_root=tmp_path,
                                  urlopen=lambda *a, **k: Response(data, len(data)))
    assert (staged / "编辑部工具箱.exe").read_bytes() == b"app"


def test_download_and_stage_reports_verify_then_extract(monkeypatch, tmp_path):
    monkeypatch.setattr(UI.sys, "platform", "win32")
    archive = tmp_path / "source.zip"
    _zip(archive, {"pkg/编辑部工具箱.exe": b"app", "pkg/SLCNEngine/engine": b"engine"})
    data = archive.read_bytes()
    info = {"windows": "https://example.invalid/u", "windows_sha256":
            hashlib.sha256(data).hexdigest(), "windows_size": len(data)}
    monkeypatch.setattr(UI.update_check, "download_url", lambda info: info["windows"])
    stages = []
    staged = UI.download_and_stage(
        info, tmp_root=tmp_path, on_stage=stages.append,
        urlopen=lambda *a, **k: Response(data, len(data)))
    assert stages == ["verify", "extract"]
    assert (staged / "编辑部工具箱.exe").read_bytes() == b"app"


def test_download_and_stage_stops_before_extract_when_verify_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(UI.sys, "platform", "win32")
    monkeypatch.setattr(UI.update_check, "download_url", lambda info: "https://example.invalid/u")
    monkeypatch.setattr(UI, "extract", lambda *a: pytest.fail("must not extract"))
    stages = []
    with pytest.raises(UI.UpdateInstallError, match="sha256_mismatch"):
        UI.download_and_stage({"windows_sha256": "a" * 64}, tmp_root=tmp_path,
                              on_stage=stages.append,
                              urlopen=lambda *a, **k: Response(b"abc"))
    assert stages == ["verify"]
    assert not list(tmp_path.iterdir())


def test_download_and_stage_propagates_on_stage_failure_and_cleans(monkeypatch, tmp_path):
    monkeypatch.setattr(UI.sys, "platform", "win32")
    monkeypatch.setattr(UI.update_check, "download_url", lambda info: "https://example.invalid/u")
    archive = tmp_path / "source.zip"
    _zip(archive, {"pkg/a": b"a"})
    data = archive.read_bytes()
    info = {"windows_sha256": hashlib.sha256(data).hexdigest()}

    def on_stage(stage):
        raise RuntimeError("ui callback failed")

    with pytest.raises(UI.UpdateInstallError, match="stage_failed: ui callback failed"):
        UI.download_and_stage(info, tmp_root=tmp_path, on_stage=on_stage,
                              urlopen=lambda *a, **k: Response(data, len(data)))
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("slcn-update-")]


@pytest.mark.parametrize("metadata,reason", [
    ({}, "no_sha256"), ({"windows_sha256": "a" * 64}, "sha256_mismatch"),
    ({"windows_sha256": hashlib.sha256(b"abc").hexdigest(), "windows_size": 4},
     "size_mismatch"),
])
def test_stage_does_not_extract_unverified_download(monkeypatch, tmp_path, metadata, reason):
    monkeypatch.setattr(UI.sys, "platform", "win32")
    monkeypatch.setattr(UI.update_check, "download_url", lambda info: "https://example.invalid/u")
    monkeypatch.setattr(UI, "extract", lambda *a: pytest.fail("must not extract"))
    with pytest.raises(UI.UpdateInstallError, match=reason):
        UI.download_and_stage(metadata, tmp_root=tmp_path,
                              urlopen=lambda *a, **k: Response(b"abc"))
    assert not list(tmp_path.iterdir())


def test_can_self_install_requires_frozen_and_real_install(monkeypatch, tmp_path):
    monkeypatch.setattr(UI.sys, "frozen", False, raising=False)
    assert UI.can_self_install() is False
    monkeypatch.setattr(UI.sys, "frozen", True)
    monkeypatch.setattr(UI.sys, "platform", "darwin")
    exe = tmp_path / "编辑部工具箱.app/Contents/MacOS/main"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"app")
    monkeypatch.setattr(UI.sys, "executable", str(exe))
    assert UI.can_self_install() is True
    monkeypatch.setattr(UI.sys, "platform", "win32")
    winexe = tmp_path / "win/编辑部工具箱.exe"
    winexe.parent.mkdir()
    winexe.write_bytes(b"app")
    (winexe.parent / "SLCNEngine").mkdir()
    monkeypatch.setattr(UI.sys, "executable", str(winexe))
    assert UI.can_self_install() is True
    monkeypatch.setattr(UI.sys, "executable", str(tmp_path / "missing.exe"))
    assert UI.can_self_install() is False


def _mac_pair(root):
    old, new = root / "installed.app", root / "staged.app"
    old.mkdir()
    new.mkdir()
    (old / "version").write_text("old")
    (new / "version").write_text("new")
    return old, new


def _windows_pair(root):
    installed, staged = root / "installed", root / "staged"
    for folder, version in ((installed, "old"), (staged, "new")):
        folder.mkdir()
        (folder / "编辑部工具箱.exe").write_text(version)
        (folder / "SLCNEngine").mkdir()
        (folder / "SLCNEngine/version").write_text(version)
    (installed / "settings.json").write_text("keep")
    return installed / "编辑部工具箱.exe", staged


def test_replace_and_rollback_macos_bundle(tmp_path):
    old, new = _mac_pair(tmp_path)
    backup = UI.replace_macos_bundle(old, new)
    assert (old / "version").read_text() == "new"
    assert (backup / "version").read_text() == "old"
    UI.rollback_macos_bundle(old, backup)
    assert (old / "version").read_text() == "old"


def test_macos_replace_failure_restores_old_bundle(monkeypatch, tmp_path):
    old, new = _mac_pair(tmp_path)
    move = UI.shutil.move

    def fail(source, dest):
        if Path(source).name.endswith(".update-new"):
            raise OSError("move failed")
        return move(source, dest)

    monkeypatch.setattr(UI.shutil, "move", fail)
    with pytest.raises(UI.UpdateInstallError):
        UI.replace_macos_bundle(old, new)
    assert (old / "version").read_text() == "old"


def test_replace_and_rollback_windows_pair(tmp_path):
    exe, staged = _windows_pair(tmp_path)
    backup = UI.replace_windows_files(exe, staged)
    assert exe.read_text() == "new"
    assert (exe.parent / "SLCNEngine/version").read_text() == "new"
    assert (backup / exe.name).read_text() == "old"
    UI.rollback_windows_files(exe, backup)
    assert exe.read_text() == "old"
    assert (exe.parent / "SLCNEngine/version").read_text() == "old"
    assert (exe.parent / "settings.json").read_text() == "keep"


def test_windows_partial_replace_failure_restores_both(monkeypatch, tmp_path):
    exe, staged = _windows_pair(tmp_path)
    copytree = UI.shutil.copytree

    def fail(source, dest, *args, **kwargs):
        if Path(source) == staged / "SLCNEngine":
            raise OSError("copy failed")
        return copytree(source, dest, *args, **kwargs)

    monkeypatch.setattr(UI.shutil, "copytree", fail)
    with pytest.raises(UI.UpdateInstallError):
        UI.replace_windows_files(exe, staged)
    assert exe.read_text() == "old"
    assert (exe.parent / "SLCNEngine/version").read_text() == "old"
    assert (exe.parent / "settings.json").read_text() == "keep"


def test_helper_scripts_include_wait_backup_replace_restart_and_rollback():
    mac = UI.build_macos_helper_script("/Applications/A ' B.app", "/tmp/staged.app", 123)
    for token in ("kill -0", "123", "mv", "backup", "rollback", "open -n", "ditto"):
        assert token in mac
    win = UI.build_windows_helper_script(r"C:\My App\编辑部工具箱.exe", r"C:\stage's", 456)
    for token in ("Wait-Process", "456", "Move-Item", "Copy-Item", "Start-Process",
                  "backup", "catch", "SLCNEngine", "stage''s"):
        assert token in win


def test_helper_scripts_cleanup_backup_and_self_after_success():
    mac = UI.build_macos_helper_script("/Applications/A.app", "/tmp/staged.app", 123)
    backup_rm = '/bin/rm -rf "$backup"'
    self_rm = '/bin/rm -rf "$(dirname "$0")"'
    assert backup_rm in mac and self_rm in mac
    assert mac.rfind('/usr/bin/open -n "$bundle"') < mac.index(backup_rm) < mac.index(self_rm) < mac.rindex("exit 0")
    win = UI.build_windows_helper_script(r"C:\My App\编辑部工具箱.exe", r"C:\stage's", 456)
    backup_rm = "Remove-Item -LiteralPath $backup -Recurse -Force -ErrorAction SilentlyContinue"
    self_rm = "Remove-Item -LiteralPath $PSScriptRoot -Recurse -Force -ErrorAction SilentlyContinue"
    assert backup_rm in win and self_rm in win
    assert (win.index("-ErrorAction Stop", win.index("Start-Process -FilePath $exe"))
            < win.index(backup_rm) < win.index(self_rm) < win.index("} catch {"))
    assert ("Start-Process -FilePath $exe -WorkingDirectory $installDir "
            "-ErrorAction SilentlyContinue") in win


def test_cleanup_stale_staging_removes_only_old_prefixed_directories(tmp_path):
    now = 1_000_000
    old = now - 48 * 3600
    fresh = now - 3600
    for name, stamp in (("slcn-update-old", old),
                        ("slcn-update-helper-old", old),
                        ("slcn-update-new", fresh),
                        ("slcn-update-helper-new", fresh)):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "payload").write_text("x")
        os.utime(folder, (stamp, stamp))
    unrelated = tmp_path / "unrelated-old"
    unrelated.mkdir()
    os.utime(unrelated, (old, old))
    old_file = tmp_path / "slcn-update-file"
    old_file.write_text("x")
    os.utime(old_file, (old, old))
    link = tmp_path / "slcn-update-link"
    link.symlink_to(unrelated, target_is_directory=True)
    if os.utime in os.supports_follow_symlinks:
        # Windows cannot set a symlink's own timestamps via os.utime; the
        # prefixed symlink must be skipped by cleanup regardless of its age.
        os.utime(link, (old, old), follow_symlinks=False)

    assert UI.cleanup_stale_staging(24, now=now, temp_root=tmp_path) == 2
    assert not (tmp_path / "slcn-update-old").exists()
    assert not (tmp_path / "slcn-update-helper-old").exists()
    assert (tmp_path / "slcn-update-new").is_dir()
    assert (tmp_path / "slcn-update-helper-new").is_dir()
    assert unrelated.is_dir() and old_file.is_file()
    assert link.is_symlink()
    assert UI.cleanup_stale_staging(24, now=now, temp_root=tmp_path) == 0


def test_cleanup_stale_staging_never_raises(tmp_path):
    assert UI.cleanup_stale_staging(temp_root=tmp_path / "missing") == 0
    not_a_dir = tmp_path / "file"
    not_a_dir.write_text("x")
    assert UI.cleanup_stale_staging(temp_root=not_a_dir) == 0
    assert UI.cleanup_stale_staging(temp_root=tmp_path, max_age_hours="bad") == 0


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_install_only_writes_helper_and_spawns_detached(monkeypatch, tmp_path, platform):
    monkeypatch.setattr(UI.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(UI.sys, "platform", platform)
    monkeypatch.setattr(UI.sys, "frozen", True, raising=False)
    calls = []
    monkeypatch.setattr(UI.subprocess, "Popen", lambda *a, **k: calls.append((a, k)))
    if platform == "darwin":
        old, new = _mac_pair(tmp_path)
        helper = UI.install_macos(str(old), str(new), 12)
    else:
        exe, new = _windows_pair(tmp_path)
        helper = UI.install_windows(str(exe), str(new), 12)
    assert helper.is_file()
    assert len(calls) == 1
    kwargs = calls[0][1]
    assert kwargs.get("start_new_session") or kwargs.get("creationflags")
    assert kwargs["stdin"] == UI.subprocess.DEVNULL


@pytest.fixture(autouse=True)
def _no_real_network(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("network must be mocked")
    monkeypatch.setattr(UI.urllib.request, "urlopen", blocked)


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_install_rejects_source_runtime_before_launch(monkeypatch, platform):
    monkeypatch.setattr(UI.sys, "frozen", False, raising=False)
    monkeypatch.setattr(UI.subprocess, "Popen", lambda *a, **k: pytest.fail("must not spawn"))
    installer = UI.install_macos if platform == "darwin" else UI.install_windows
    with pytest.raises(UI.UpdateInstallError, match="not_frozen"):
        installer("missing", "missing")


def test_helper_spawn_error_preserves_installation(monkeypatch, tmp_path):
    monkeypatch.setattr(UI.sys, "frozen", True, raising=False)
    monkeypatch.setattr(UI.tempfile, "tempdir", str(tmp_path))
    old, new = _mac_pair(tmp_path)

    def fail(*args, **kwargs):
        raise OSError("spawn failed")

    monkeypatch.setattr(UI.subprocess, "Popen", fail)
    with pytest.raises(UI.UpdateInstallError, match="helper_start_failed"):
        UI.install_macos(str(old), str(new))
    assert (old / "version").read_text() == "old"


def test_windows_backup_failure_preserves_engine_and_restores_exe(monkeypatch, tmp_path):
    exe, staged = _windows_pair(tmp_path)
    move = UI.shutil.move

    def fail(source, target):
        if Path(source) == exe.parent / "SLCNEngine":
            raise OSError("locked engine")
        return move(source, target)

    monkeypatch.setattr(UI.shutil, "move", fail)
    with pytest.raises(UI.UpdateInstallError):
        UI.replace_windows_files(exe, staged)
    assert exe.read_text() == "old"
    assert (exe.parent / "SLCNEngine/version").read_text() == "old"


@pytest.mark.skipif(sys.platform != "darwin",
                    reason="macOS .app 替换保留 POSIX 权限位与符号链接")
def test_macos_replacement_preserves_permissions_and_symlinks(tmp_path):
    old, new = _mac_pair(tmp_path)
    executable = new / "main"
    executable.write_bytes(b"main")
    executable.chmod(0o755)
    (new / "launcher").symlink_to("main")
    UI.replace_macos_bundle(old, new)
    assert (old / "main").stat().st_mode & 0o777 == 0o755
    assert (old / "launcher").is_symlink()
    assert (old / "launcher").read_bytes() == b"main"


def test_macos_rollback_rejects_same_path_without_deleting(tmp_path):
    old, _ = _mac_pair(tmp_path)
    with pytest.raises(UI.UpdateInstallError):
        UI.rollback_macos_bundle(old, old)
    assert (old / "version").read_text() == "old"


def test_windows_rollback_requires_complete_backup_before_touching_install(tmp_path):
    exe, _ = _windows_pair(tmp_path)
    with pytest.raises(UI.UpdateInstallError, match="backup_not_found"):
        UI.rollback_windows_files(exe, tmp_path / "missing")
    assert exe.read_text() == "old"


def test_archive_rejects_symlink_chain_escape(monkeypatch, tmp_path):
    monkeypatch.setattr(UI.sys, "platform", "darwin")
    monkeypatch.setattr(UI.subprocess, "run", lambda *a, **k: pytest.fail("unsafe archive"))
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for name, target in (("inside/nested", ".."), ("escape", "inside/nested/..")):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (0o120777 << 16)
            z.writestr(info, target)
    with pytest.raises(UI.UpdateInstallError, match="unsafe_archive_link"):
        UI.extract(archive, tmp_path / "out")


def test_archive_accepts_framework_symlinks(monkeypatch, tmp_path):
    monkeypatch.setattr(UI.sys, "platform", "darwin")
    archive = tmp_path / "good.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("A.app/Versions/A/main", b"main")
        for name, target in (("A.app/Versions/Current", "A"),
                             ("A.app/main", "Versions/Current/main")):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (0o120777 << 16)
            z.writestr(info, target)
    called = []
    monkeypatch.setattr(UI.subprocess, "run", lambda *a, **k: called.append(a))
    UI.extract(archive, tmp_path / "out")
    assert called


def _zip_with_symlinks(path, entries):
    with zipfile.ZipFile(path, "w") as z:
        for name, value in entries:
            if isinstance(value, tuple):
                info = zipfile.ZipInfo(name)
                info.create_system = 3
                info.external_attr = (0o120777 << 16)
                z.writestr(info, value[0])
            else:
                z.writestr(name, value)


@pytest.mark.parametrize("entries", [
    [("d", ("sub",)), ("d/l", ("../../evil",)), ("sub/l/pwn", b"x")],
    [("d", (".",)), ("d/l", ("../evil",)), ("l/pwn", b"x")],
])
def test_archive_rejects_symlink_under_aliased_directory(monkeypatch, tmp_path, entries):
    monkeypatch.setattr(UI.sys, "platform", "darwin")
    monkeypatch.setattr(UI.subprocess, "run", lambda *a, **k: pytest.fail("unsafe archive"))
    archive = tmp_path / "alias.zip"
    _zip_with_symlinks(archive, entries)
    with pytest.raises(UI.UpdateInstallError, match="unsafe_archive_link"):
        UI.extract(archive, tmp_path / "out")
