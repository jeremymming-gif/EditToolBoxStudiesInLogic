"""Windows 只读句柄的时间戳变化不得误判为文件被替换。"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from slcn import issuepaging, issuepaging_commit
import refreshpages


def _stat(path: Path, **changes) -> SimpleNamespace:
    info = path.stat()
    values = dict(st_dev=info.st_dev, st_ino=info.st_ino, st_mode=info.st_mode,
                  st_size=info.st_size, st_mtime_ns=info.st_mtime_ns,
                  st_ctime_ns=info.st_ctime_ns, st_nlink=info.st_nlink,
                  st_file_attributes=getattr(info, "st_file_attributes", 0))
    values.update(changes)
    return SimpleNamespace(**values)


class ReadOnlyIdentityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.path = self.root / "input.pdf"
        self.path.write_bytes(b"%PDF-1.4\nsynthetic\n")

    @unittest.skipUnless(os.name == "nt", "Windows read-only ctime behavior")
    def test_ctime_only_change_keeps_input_identity(self):
        before = _stat(self.path, st_ctime_ns=1)
        opened = _stat(self.path, st_ctime_ns=2)
        self.assertEqual(issuepaging._input_identity(before), issuepaging._input_identity(opened))
        self.assertEqual(issuepaging_commit._input_identity(before),
                         issuepaging_commit._input_identity(opened))
        for field, value in (("st_ino", 99), ("st_size", 100),
                             ("st_mtime_ns", before.st_mtime_ns + 1), ("st_nlink", 2)):
            with self.subTest(field=field):
                changed = _stat(self.path, st_ctime_ns=2, **{field: value})
                self.assertNotEqual(issuepaging._input_identity(before),
                                    issuepaging._input_identity(changed))

    @unittest.skipUnless(os.name == "nt", "Windows read-only ctime behavior")
    def test_open_input_allows_ctime_only_difference(self):
        original = issuepaging.checked_stat
        calls = 0

        def checked(root, rel):
            nonlocal calls
            calls += 1
            info = original(root, rel)
            return _stat(self.path, st_ctime_ns=1) if calls == 1 else info

        with patch.object(issuepaging, "checked_stat", side_effect=checked):
            with issuepaging._open_input(self.root, self.path) as (stream, _):
                self.assertEqual(stream.read(), self.path.read_bytes())

    @unittest.skipUnless(os.name == "nt", "Windows read-only ctime behavior")
    def test_refresh_info_allows_ctime_only_difference(self):
        original = Path.lstat
        calls = 0

        def lstat(path):
            nonlocal calls
            info = original(path)
            if path == self.path:
                calls += 1
                if calls == 1:
                    return _stat(self.path, st_ctime_ns=1)
            return info

        with patch.object(Path, "lstat", lstat):
            identity, raw = refreshpages._info(self.path, return_bytes=True)
        self.assertEqual(raw, b"%PDF-1.4\nsynthetic\n")
        self.assertEqual(identity, refreshpages._info(self.path))

    @unittest.skipUnless(os.name == "nt", "Windows read-only ctime behavior")
    def test_publication_digest_allows_ctime_only_difference(self):
        original = os.fstat
        calls = 0

        def fstat(fd):
            nonlocal calls
            info = original(fd)
            calls += 1
            if calls == 1:
                return _stat(self.path, st_ctime_ns=1)
            return info

        with patch.object(issuepaging_commit.os, "fstat", side_effect=fstat):
            digest = issuepaging_commit._digest(self.path)
        self.assertEqual(digest, hashlib.sha256(self.path.read_bytes()).hexdigest())

    def test_pdf_validation_error_keeps_underlying_reason(self):
        def compile_stub(*args, **kwargs):
            (self.root / "input.pdf").write_bytes(b"%PDF-1.4\n")
            return True, "compiled"

        with patch.object(issuepaging, "compile_pdf", side_effect=compile_stub), \
             patch.object(issuepaging, "_page_count", side_effect=ValueError("synthetic bad PDF")):
            with self.assertRaisesRegex(issuepaging.PageCompileError, "synthetic bad PDF"):
                issuepaging._fresh_compile(self.root, "input")


if __name__ == "__main__":
    unittest.main()
