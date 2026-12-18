#!/usr/bin/env python3
r"""整期终稿入藏 CLI 黑盒回归；全部材料、设置、库和网络均隔离。

直接运行：python3 tests/test_bibdb_issue_used.py
不导入引擎实现；公开模板仅用来生成合成稿，不编译、不调用 AI。
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ENGINE = Path(__file__).resolve().parents[1]
TEMPLATES = ENGINE.parent / "编辑笔记" / "模板文件"

# Only Python-visible operations are guarded; no claim about native extension syscalls.
READ_GUARD = r'''
import os, sys
_paths = {}
_native_open, _native_close = os.open, os.close
if sys.platform == 'darwin':
    import fcntl
elif sys.platform == 'win32':
    import ctypes, msvcrt

def fd_path(fd):
    if fd in _paths:
        return _paths[fd]
    if sys.platform == 'darwin':
        return os.fsdecode(fcntl.fcntl(fd, 50, b'\0' * 1024).split(b'\0', 1)[0])
    if sys.platform == 'win32':
        buf = ctypes.create_unicode_buffer(32768)
        fn = ctypes.WinDLL('kernel32', use_last_error=True).GetFinalPathNameByHandleW
        fn.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
        fn.restype = ctypes.c_uint32
        length = fn(msvcrt.get_osfhandle(fd), buf, len(buf), 0)
        if not length or length >= len(buf):
            raise OSError('cannot resolve fd path')
        value = buf.value
        if value.startswith('\\\\?\\UNC\\'):
            return '\\\\' + value[8:]
        return value[4:] if value.startswith('\\\\?\\') else value
    return os.readlink('/proc/self/fd/' + str(fd))

def canonical(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(os.fsdecode(path))))

def check(path):
    if isinstance(path, int):
        path = fd_path(path)
    path = canonical(path)
    blocked = [canonical(p) for p in os.environ.get('TEST_BLOCK_READS', '').split(os.pathsep) if p]
    if any(path == p or path.startswith(p + os.sep) for p in blocked):
        message = 'TEST_FORBIDDEN_READ: ' + path
        os.write(2, (message + '\n').encode('utf-8'))
        raise PermissionError(message)

def guarded_open(path, flags, mode=0o777, *, dir_fd=None):
    absolute = os.fsdecode(path)
    if dir_fd is not None and not os.path.isabs(absolute):
        absolute = os.path.join(fd_path(dir_fd), absolute)
    check(absolute)
    result = _native_open(path, flags, mode, dir_fd=dir_fd)
    _paths[result] = canonical(absolute)
    return result

def guarded_close(fd):
    try:
        return _native_close(fd)
    finally:
        _paths.pop(fd, None)

def guard(event, args):
    if event in ('socket.connect', 'socket.connect_ex', 'socket.getaddrinfo'):
        raise PermissionError('TEST_NETWORK_FORBIDDEN')
    if event in ('open', 'os.scandir', 'os.listdir'):
        check(args[0] if args and args[0] is not None else os.curdir)

os.open, os.close = guarded_open, guarded_close
sys.addaudithook(guard)
'''


def entry(key, extra=""):
    return (f"@book{{{key}, author={{Lin, J.}}, title={{Synthetic {key}}}, "
            f"year={{2026}}, publisher={{Synthetic Press}}{extra}}}\n")


class IssueUsedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="slcn-b406-blackbox-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manuscripts = self.root / "manuscripts"
        self.issue = self.manuscripts / "2026年第1期(86)"
        self.issue.mkdir(parents=True)
        (self.issue / "000 Contents").mkdir()
        self.db = self.root / "library" / "bibliography.jsonl"
        self.db.parent.mkdir()
        self.db.write_bytes(b"")
        notes = self.root / "notes"
        notes.mkdir()
        settings = self.root / "settings.json"
        settings.write_text("{}", encoding="utf-8")
        self.hooks = self.root / "hooks"
        self.hooks.mkdir()
        (self.hooks / "sitecustomize.py").write_text(
            READ_GUARD, encoding="utf-8")
        self.env = {key: os.environ[key] for key in (
            "PATH", "SYSTEMROOT", "WINDIR", "TMPDIR", "TEMP", "TMP", "LANG")
                    if key in os.environ}
        self.env.update(SLCN_NOTES=str(notes), SLCN_MANUSCRIPTS=str(self.manuscripts),
                        SLCN_BIBDB=str(self.db), P2_SETTINGS=str(settings),
                        PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
                        PYTHONPATH=os.pathsep.join(map(str, (self.hooks, ENGINE, ENGINE / "vendor"))),
                        SLCN_AI_ENABLED="0", OPENAI_API_KEY="", ANTHROPIC_API_KEY="")

    def paper(self, body=r"\parencite{Used}", *, name="01 Synthetic", refs=None,
              resources=("reference.bib",), template=None):
        folder = self.issue / name
        folder.mkdir(exist_ok=True)
        if template:
            preamble = (TEMPLATES / template).read_text(encoding="utf-8").split(r"\begin{document}", 1)[0]
        else:
            preamble = "\\documentclass{article}\n" + "\n".join(
                rf"\addbibresource{{{resource}}}" for resource in resources)
        tex = folder / "Synthetic.tex"
        tex.write_text(preamble + "\n\\begin{document}\n" + body
                       + "\n\\printbibliography\n\\end{document}\n", encoding="utf-8")
        bib = folder / resources[0]
        bib.parent.mkdir(parents=True, exist_ok=True)
        bib.write_text(refs if refs is not None else entry("Used") + entry("Unused"), encoding="utf-8")
        return folder, tex, bib

    def cli(self, *, write=False, expected=None, root=None, used_only=True, extra=()):
        args = [sys.executable, "-s", str(ENGINE / "bibdb.py"), "import-dir",
                "--root", str(root or self.issue), "--db", str(self.db), "--json"]
        if used_only:
            args.append("--used-only")
        if not write:
            args.append("--dry-run")
        if expected is not None:
            args += ["--expect-source-fingerprint", expected["source_fingerprint"],
                     "--expect-db-sha256", expected["db_sha256_before"]]
        result = subprocess.run(args + list(extra), cwd=self.root, env=self.env,
                                text=True, encoding="utf-8", capture_output=True, timeout=30)
        self.assertNotIn("TEST_FORBIDDEN_READ:", result.stderr,
                         "引擎捕获异常也不能掩盖越界读取尝试")
        self.assertNotIn("Error in sitecustomize", result.stderr)
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError:
            payload = {}
        return result, payload

    def preview(self):
        result, payload = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        self.assertRegex(payload.get("source_fingerprint", ""), r"^[0-9a-f]{64}$")
        self.assertEqual(payload.get("scope"), "issue")
        self.assertIs(payload.get("used_only"), True)
        self.assertFalse(payload.get("written"))
        return payload

    def selections(self, payload):
        return [row["selection"] for issue in payload["result"]["issues"]
                for row in issue["files"] if "selection" in row]

    def selected(self, payload):
        return {row["key"] for selection in self.selections(payload)
                for row in selection.get("entries", []) if row["status"] == "used"}

    def explain(self, payload):
        reasons = [selection.get("reason", "") for selection in self.selections(payload)]
        reasons += [row.get("reason", "") for selection in self.selections(payload)
                    for row in selection.get("entries", []) if row["status"] != "used"]
        reasons += [row.get("reason", "") for issue in payload["result"]["issues"]
                    for row in issue.get("skipped", [])]
        reasons += payload["result"].get("warnings", [])
        self.assertTrue(any(str(reason).strip() for reason in reasons),
                        "未纳入的来源/条目必须有可见解释")

    def write_and_keys(self, preview):
        result, payload = self.cli(write=True, expected=preview)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        records = [json.loads(line) for line in self.db.read_text(encoding="utf-8").splitlines() if line.strip()]
        return payload, {row["key"] for row in records}

    def rejected_write(self, preview):
        before = self.db.read_bytes()
        result, payload = self.cli(write=True, expected=preview)
        self.assertEqual(result.returncode, 2, result.stderr[-1500:])
        self.assertTrue(payload.get("error"), "应由来源/库闸门返回 JSON 原因，不能只是 argparse 不识别参数")
        self.assertEqual(self.db.read_bytes(), before)

    def test_read_guard_catches_deliberate_boundary_attempts(self):
        """先取 fd 再封锁，证明整数 fd、dup fd 和相对 dir_fd 不是盲点。"""
        blocked = self.root / "guard-target"
        blocked.mkdir()
        (blocked / "secret.txt").write_text("Synthetic sentinel", encoding="utf-8")
        script = r'''
import os, sys
from pathlib import Path
target, mode = Path(sys.argv[1]), sys.argv[2]
stream = open(target / 'secret.txt', 'rb') if mode == 'fdopen' else None
fd = os.open(target, os.O_RDONLY) if mode in ('scandir', 'listdir', 'dir_fd', 'dup_scandir') else None
if mode == 'dup_scandir':
    old, fd = fd, os.dup(fd)
    os.close(old)
os.environ['TEST_BLOCK_READS'] = str(target)
try:
    if mode == 'open':
        open(target / 'secret.txt', 'rb')
    elif mode == 'fdopen':
        os.fdopen(stream.fileno(), 'rb', closefd=False)
    elif mode == 'dir_fd':
        os.open('secret.txt', os.O_RDONLY, dir_fd=fd)
    elif mode in ('scandir', 'dup_scandir'):
        list(os.scandir(fd))
    elif mode == 'listdir':
        os.listdir(fd)
except PermissionError as exc:
    assert 'TEST_FORBIDDEN_READ:' in str(exc), exc
    print('GUARD_CAUGHT_' + mode)
else:
    raise AssertionError('boundary guard did not fire: ' + mode)
finally:
    if stream:
        stream.close()
    if fd is not None:
        os.close(fd)
'''
        modes = ["open", "fdopen"]
        if os.name != "nt":
            modes += ["scandir", "listdir", "dir_fd", "dup_scandir"]
        for mode in modes:
            with self.subTest(operation=mode):
                result = subprocess.run([sys.executable, "-s", "-c", script, str(blocked), mode],
                                        cwd=self.root, env=self.env, capture_output=True,
                                        text=True, encoding="utf-8", timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("GUARD_CAUGHT_" + mode, result.stdout)
                self.assertIn("TEST_FORBIDDEN_READ:", result.stderr)

    def assert_atomic_unresolved(self, preview, *, require_file_plan=False):
        selections = self.selections(preview)
        if require_file_plan:
            self.assertTrue(selections, "已解析的 Bib 必须给出逐文件原子计划")
        elif not selections:
            skipped = [row for issue in preview["result"]["issues"]
                       for row in issue.get("skipped", [])]
            self.assertTrue(any(row["slug"] == "01 Synthetic" and row.get("reason")
                                for row in skipped), "未读 Bib 的整稿跳过必须有原因")
        for selection in selections:
            self.assertEqual(selection["status"], "unresolved")
            self.assertEqual(selection["selected"], 0)
            self.assertTrue(selection["reason"])
            self.assertTrue(all(row["status"] == "unresolved"
                                for row in selection.get("entries", [])))
        self.assertEqual(self.selected(preview), set())
        payload, keys = self.write_and_keys(preview)
        self.assertEqual(keys, set())
        self.assertFalse(payload["written"])

    def test_inline_verb_citation_is_not_executed(self):
        self.paper(body=r"\verb|\cite{Unused}| \cite{Used}")
        self.assertEqual(self.write_and_keys(self.preview())[1], {"Used"})

    def test_verbatim_environment_citation_is_not_executed(self):
        self.paper(body=r"\begin{verbatim}\cite{Unused}\end{verbatim}\cite{Used}")
        self.assertEqual(self.write_and_keys(self.preview())[1], {"Used"})

    def test_uninvoked_macro_citation_cannot_be_assumed_used(self):
        self.paper(body=r"\newcommand{\unusedmacro}{\cite{Unused}}\cite{Used}")
        self.assert_atomic_unresolved(self.preview())

    def test_chained_alias_argument_citation_is_not_executed(self):
        self.paper(body=(r"\newcommand{\drop}[1]{}"
                         r"\newcommand{\alias}{\drop}"
                         r"\alias{\cite{Unused}}\cite{Used}"))
        preview = self.preview()
        self.assertEqual(self.selected(preview), {"Used"})
        selection = self.selections(preview)[0]
        self.assertEqual(selection["status"], "ok")
        self.assertEqual(selection["cited_keys"], ["Used"])
        self.assertTrue(any(row["key"] == "Unused" and row["status"] == "uncited"
                            for row in selection["entries"]))
        self.assertEqual(self.write_and_keys(preview)[1], {"Used"})

    def test_multilevel_empty_alias_preserves_later_citation(self):
        self.paper(body=(r"\newcommand{\drop}[1]{}\newcommand{\first}{\drop}"
                         r"\newcommand{\second}{\first}\second{\cite{Unused}}\cite{Used}"))
        self.assertEqual(self.write_and_keys(self.preview())[1], {"Used"})

    def test_empty_optional_default_is_not_a_mandatory_argument(self):
        self.paper(body=(r"\newcommand{\drop}[1][]{}\newcommand{\alias}{\drop}"
                         r"\alias{\cite{Used}}"))
        self.assert_atomic_unresolved(self.preview())

    def test_local_redefinition_does_not_leak_to_outer_citations(self):
        self.paper(body=(r"\newcommand{\drop}[1]{}\newcommand{\alias}{\drop}"
                         r"{\renewcommand{\alias}{}}\alias{\cite{Unused}}\cite{Used}"))
        self.assert_atomic_unresolved(self.preview())

    def test_providecommand_cannot_replace_existing_macro(self):
        self.paper(body=(r"\newcommand{\drop}[1]{#1}\providecommand{\drop}[1]{}"
                         r"\drop{\cite{Used}}\cite{Unused}"))
        self.assert_atomic_unresolved(self.preview())

    def test_false_conditional_citation_cannot_be_assumed_used(self):
        self.paper(body=r"\iffalse\cite{Unused}\fi\cite{Used}")
        self.assert_atomic_unresolved(self.preview())

    def test_ifthenelse_branch_citations_cannot_be_unioned(self):
        self.paper(body=r"\ifthenelse{\equal{a}{b}}{\cite{Unused}}{\cite{Used}}")
        self.assert_atomic_unresolved(self.preview())

    def test_missing_bib_is_explained_without_invented_scanned_file(self):
        _folder, _tex, bib = self.paper()
        bib.unlink()
        preview = self.preview()
        issue = preview["result"]["issues"][0]
        self.assertFalse(preview["would_write"])
        self.assertFalse(preview["result"]["total"]["skipped"])
        self.assertFalse(any(row.get("file") for row in issue["files"]),
                         "reference.bib 标识不能伪装成已扫描的 Bib 文件")
        self.assertTrue(any(row["slug"] == "01 Synthetic" and row.get("reason")
                            for row in issue["skipped"]))
        self.assertEqual(self.write_and_keys(preview)[1], set())

    def test_portable_manuscript_folder_names(self):
        names = ("01 Synthetic", "02_Synthetic", "03-Synthetic", "中文稿件", "Unnumbered paper")
        for index, name in enumerate(names):
            self.paper(body=rf"\cite{{Key{index}}}", name=name, refs=entry(f"Key{index}"))
        preview = self.preview()
        self.assertEqual(self.write_and_keys(preview)[1], {f"Key{i}" for i in range(len(names))})
        self.assertEqual({row["slug"] for row in preview["result"]["issues"][0]["files"]}, set(names))

    def test_unresolved_second_resource_cancels_whole_manuscript_plan(self):
        cases = {
            "broken": "@book{Second, title={unclosed\n",
            "missing-key": entry("Other"),
            "duplicate": entry("Used"),
            "cross-resource": entry("Second", ", crossref={Used}"),
        }
        for label, second in cases.items():
            with self.subTest(resource_problem=label):
                folder, _tex, _bib = self.paper(body=r"\cite{Used,Second}",
                                                resources=("reference.bib", "second.bib"))
                (folder / "second.bib").write_text(second, encoding="utf-8")
                self.assert_atomic_unresolved(self.preview(), require_file_plan=True)

    def test_standard_chinese_template_can_be_archived(self):
        self.paper(body=r"合成正文 \parencite{Used}。", template="CN_template.tex")
        preview = self.preview()
        self.assertEqual(self.selected(preview), {"Used"})
        self.assertEqual(self.write_and_keys(preview)[1], {"Used"})

    def test_standard_english_template_can_be_archived(self):
        self.paper(template="EN_template.tex")
        preview = self.preview()
        self.assertEqual(self.selected(preview), {"Used"})
        self.assertEqual(self.write_and_keys(preview)[1], {"Used"})

    def test_citation_footcite_and_multicite_exclude_unused(self):
        self.paper(body=r"\cite{A}\footcite[12]{B}\parencites[see][2]{C}[4]{D}",
                   refs="".join(entry(key) for key in ("A", "B", "C", "D", "Unused")))
        preview = self.preview()
        self.assertEqual(self.selected(preview), {"A", "B", "C", "D"})
        self.assertTrue(any(row["key"] == "Unused" and row["status"] == "uncited"
                            for selection in self.selections(preview) for row in selection["entries"]))
        self.assertEqual(self.write_and_keys(preview)[1], {"A", "B", "C", "D"})

    def test_nocite_star_explicitly_adopts_all_entries(self):
        self.paper(body=r"\nocite{*}")
        preview = self.preview()
        self.assertEqual(self.selected(preview), {"Used", "Unused"})
        self.assertEqual(self.write_and_keys(preview)[1], {"Used", "Unused"})

    def test_nocite_named_only_adopts_named_entry(self):
        self.paper(body=r"\nocite{Used}")
        self.assertEqual(self.selected(self.preview()), {"Used"})

    def test_comments_and_after_document_do_not_count(self):
        _folder, tex, _bib = self.paper(body="\\cite{Used}\n% \\cite{Unused}\n")
        tex.write_text(tex.read_text(encoding="utf-8") + r"\cite{Unused}", encoding="utf-8")
        self.assertEqual(self.selected(self.preview()), {"Used"})

    def test_input_and_include_expand_body_with_spaces(self):
        folder, _tex, _bib = self.paper(body=r"\input{sections/first part}\include{appendix}")
        (folder / "sections").mkdir()
        (folder / "sections" / "first part.tex").write_text(r"\footcite{Used}", encoding="utf-8")
        (folder / "appendix.tex").write_text(r"No additional references.", encoding="utf-8")
        self.assertEqual(self.selected(self.preview()), {"Used"})

    def test_multiple_bib_resources_and_space_in_filename(self):
        folder, _tex, _bib = self.paper(body=r"\cite{Used,Second}",
                                       resources=("reference.bib", "second references.bib"))
        (folder / "second references.bib").write_text(entry("Second") + entry("AnotherUnused"), encoding="utf-8")
        preview = self.preview()
        self.assertEqual(self.selected(preview), {"Used", "Second"})
        self.assertEqual(len(preview["result"]["issues"][0]["files"]), 2)

    def test_unnumbered_manuscript_folder_is_included(self):
        self.paper(name="Synthetic")
        self.assertEqual(self.selected(self.preview()), {"Used"})

    def test_ambiguous_main_tex_has_visible_skip_reason(self):
        folder, tex, _bib = self.paper(name="Ambiguous")
        tex.rename(folder / "a.tex")
        (folder / "b.tex").write_text((folder / "a.tex").read_text(encoding="utf-8"), encoding="utf-8")
        preview = self.preview()
        self.assertEqual(self.selected(preview), set())
        self.explain(preview)

    def test_duplicate_key_inside_one_bib_is_not_adopted(self):
        self.paper(body=r"\cite{Used}", refs=entry("Used") + entry("Used", ", address={Elsewhere}"))
        preview = self.preview()
        self.assertEqual(self.selected(preview), set())
        self.explain(preview)

    def test_duplicate_key_across_resources_is_not_adopted(self):
        folder, _tex, _bib = self.paper(resources=("reference.bib", "other.bib"))
        (folder / "other.bib").write_text(entry("Used", ", address={Elsewhere}"), encoding="utf-8")
        preview = self.preview()
        self.assertEqual(self.selected(preview), set())
        self.explain(preview)

    def test_missing_crossref_dependency_is_explained(self):
        self.paper(refs=entry("Used", ", crossref={MissingParent}") + entry("Unused"))
        preview = self.preview()
        self.assertEqual(self.selected(preview), set())
        self.explain(preview)

    def test_existing_crossref_dependency_is_included(self):
        self.paper(refs=entry("Used", ", crossref={Parent}") + entry("Parent") + entry("Unused"))
        preview = self.preview()
        self.assertEqual(self.selected(preview), {"Used", "Parent"})
        selection = self.selections(preview)[0]
        self.assertEqual(selection["dependency_keys"], ["Parent"])
        self.assertEqual({row["key"]: row["role"] for row in selection["entries"]},
                         {"Used": "citation", "Parent": "dependency", "Unused": ""})
        self.assertEqual(self.write_and_keys(preview)[1], {"Used", "Parent"})

    def test_missing_cited_key_has_visible_reason(self):
        self.paper(body=r"\cite{Missing}")
        preview = self.preview()
        self.assertEqual(self.selected(preview), set())
        self.explain(preview)
        self.assertTrue(any("Missing" in selection.get("missing_keys", [])
                            for selection in self.selections(preview)))

    def test_malformed_bib_is_not_silently_adopted(self):
        self.paper(refs="@book{Used, title={unclosed\n")
        preview = self.preview()
        self.assertEqual(self.selected(preview), set())
        self.explain(preview)

    def test_refsection_is_skipped_with_explanation(self):
        self.paper(body=r"\begin{refsection}[reference.bib]\cite{Used}\end{refsection}")
        preview = self.preview()
        self.assertEqual(self.selected(preview), set())
        self.explain(preview)

    def test_bib_path_escape_is_skipped_without_reading_target(self):
        folder, tex, _bib = self.paper()
        outside = self.root / "outside.bib"
        outside.write_text(entry("Used"), encoding="utf-8")
        escaped = os.path.relpath(outside, folder).replace(os.sep, "/")
        tex.write_text(tex.read_text(encoding="utf-8").replace("{reference.bib}", "{" + escaped + "}"), encoding="utf-8")
        self.env["TEST_BLOCK_READS"] = str(outside)
        preview = self.preview()
        self.assertEqual(self.selected(preview), set())
        self.explain(preview)

    def test_symlink_bib_is_skipped_with_explanation(self):
        _folder, _tex, bib = self.paper()
        outside = self.root / "external.bib"
        outside.write_text(bib.read_text(encoding="utf-8"), encoding="utf-8")
        bib.unlink()
        try:
            bib.symlink_to(outside)
        except OSError as exc:
            self.skipTest(f"host cannot create symlink: {exc}")
        self.env["TEST_BLOCK_READS"] = str(outside)
        preview = self.preview()
        self.assertEqual(self.selected(preview), set())
        self.explain(preview)

    def test_symlink_input_is_skipped_with_explanation(self):
        folder, _tex, _bib = self.paper(body=r"\input{linked}")
        outside = self.root / "external.tex"
        outside.write_text(r"\cite{Used}", encoding="utf-8")
        try:
            (folder / "linked.tex").symlink_to(outside)
        except OSError as exc:
            self.skipTest(f"host cannot create symlink: {exc}")
        self.env["TEST_BLOCK_READS"] = str(outside)
        preview = self.preview()
        self.assertEqual(self.selected(preview), set())
        self.explain(preview)

    def test_only_selected_issue_and_not_original_are_read(self):
        folder, _tex, _bib = self.paper()
        original = folder / "original"
        original.mkdir()
        (original / "tempting.tex").write_text(r"\cite{Unused}", encoding="utf-8")
        neighbor = self.manuscripts / "2026年第2期(87)"
        neighbor.mkdir()
        (neighbor / "private.bib").write_text(entry("NeverRead"), encoding="utf-8")
        self.env["TEST_BLOCK_READS"] = os.pathsep.join(map(str, (original, neighbor)))
        self.assertEqual(self.selected(self.preview()), {"Used"})

    def test_preview_does_not_create_library_or_change_sources(self):
        self.paper()
        self.db.unlink()
        before = {str(p.relative_to(self.issue)): p.read_bytes()
                  for p in self.issue.rglob("*") if p.is_file()}
        first, second = self.preview(), self.preview()
        self.assertFalse(self.db.exists())
        self.assertEqual(first["source_fingerprint"], second["source_fingerprint"])
        self.assertEqual(before, {str(p.relative_to(self.issue)): p.read_bytes()
                                  for p in self.issue.rglob("*") if p.is_file()})

    def test_write_requires_both_preview_fingerprints(self):
        self.paper()
        preview = self.preview()
        for flags in [(), ("--expect-db-sha256", preview["db_sha256_before"]),
                      ("--expect-source-fingerprint", preview["source_fingerprint"])]:
            with self.subTest(flags=flags):
                result, payload = self.cli(write=True, extra=flags)
                self.assertEqual(result.returncode, 2)
                self.assertIn("指纹", payload["error"])
                self.assertEqual(self.db.read_bytes(), b"")

    def test_changed_tex_invalidates_preview_and_keeps_library(self):
        _folder, tex, _bib = self.paper()
        preview = self.preview()
        tex.write_text(tex.read_text(encoding="utf-8") + "% changed\n", encoding="utf-8")
        self.rejected_write(preview)

    def test_added_bib_invalidates_preview_and_keeps_library(self):
        folder, _tex, _bib = self.paper()
        preview = self.preview()
        (folder / "added.bib").write_text(entry("Added"), encoding="utf-8")
        self.rejected_write(preview)

    def test_changed_library_invalidates_preview(self):
        self.paper()
        preview = self.preview()
        self.db.write_bytes(b"\n")
        self.rejected_write(preview)

    def test_confirmed_write_is_idempotent(self):
        self.paper()
        self.assertEqual(self.write_and_keys(self.preview())[1], {"Used"})
        before = self.db.read_bytes()
        repeat = self.preview()
        self.assertFalse(repeat["would_write"])
        payload, keys = self.write_and_keys(repeat)
        self.assertEqual(keys, {"Used"})
        self.assertFalse(payload["written"])
        self.assertEqual(hashlib.sha256(before).digest(), hashlib.sha256(self.db.read_bytes()).digest())

    def test_used_only_rejects_manuscript_root(self):
        self.paper()
        result, payload = self.cli(root=self.manuscripts)
        self.assertEqual(result.returncode, 2)
        self.assertTrue(payload.get("error"))
        self.assertEqual(self.db.read_bytes(), b"")

    def test_legacy_full_bib_preview_keeps_original_scope(self):
        self.paper()
        result, payload = self.cli(used_only=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["result"]["total"]["entries"], 2)
        self.assertEqual(self.db.read_bytes(), b"")


if __name__ == "__main__":
    unittest.main(verbosity=2)
