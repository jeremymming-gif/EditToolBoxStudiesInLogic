"""整期入藏的界面契约：只用合成回执和临时库，不访问真实稿件。"""
from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace

import pytest

from services import engine_bridge as EB
from ui import bib_import as BI
from test_b116_bib_import import _Host, _db, _install, _labels, args_of


def issue_preview():
    return {
        "db_sha256_before": "a" * 64, "source_fingerprint": "e" * 64,
        "scope": "issue", "used_only": True, "dry_run": True,
        "result": {
            "total": {"entries": 3, "new": 1, "merged": 0, "conflicts": 0,
                      "skipped": {"uncited": 1, "unresolved": 1}},
            "issues": [{"issue": "2026年第1期(86)", "files": [{
                "slug": "01 Synthetic", "file": "reference.bib", "how": "TeX 声明",
                "selection": {"status": "ok", "selected": 1, "uncited": 1, "unresolved": 0,
                              "tex": "Synthetic.tex", "entries": [
                                  {"key": "UsedA", "status": "used"},
                                  {"key": "UnusedA", "status": "uncited"}]},
            }, {
                "slug": "02 Unconfirmed", "file": "reference.bib", "how": "tex-used-only",
                "selection": {"status": "unresolved", "selected": 0, "uncited": 0, "unresolved": 1,
                              "reason": "终稿引用键在 Bib 中缺失：Absent",
                              "missing_keys": ["Absent"], "tex": "Unconfirmed.tex", "entries": [
                                  {"key": "MissingDependency", "status": "unresolved"}]},
            }], "skipped": [{"slug": "NoMainTex", "reason": "无法确认终稿 TeX"}]}],
        },
        "changes": [{"status": "new", "key": "UsedA", "title": "Synthetic A"},
                    {"status": "skipped", "key": "UnusedA", "skip_code": "uncited"},
                    {"status": "skipped", "key": "MissingDependency", "skip_code": "unresolved"}],
    }


def issue_view(tmp_path):
    host = _Host(_db(tmp_path))
    view = BI.BibImportView(host)
    view.mode = "dir"
    view.dir_path = str(tmp_path / "2026年第1期(86)")
    return host, view


def test_issue_bridge_preserves_legacy_default_and_explicit_used_only():
    assert "--used-only" not in EB.bibdb_import_dir_call(root="/tmp/example").argv
    call = EB.bibdb_import_dir_call(
        root="/tmp/example", used_only=True, dry_run=False,
        expect_db_sha256="a" * 64, expect_source_fingerprint="e" * 64)
    argv = call.argv
    assert "--used-only" in argv and "--dry-run" not in argv
    assert argv[argv.index("--expect-source-fingerprint") + 1] == "e" * 64
    assert argv[argv.index("--expect-db-sha256") + 1] == "a" * 64


def test_issue_preview_explicitly_selects_used_only_and_target_db(tmp_path, monkeypatch):
    host, view = issue_view(tmp_path)
    view.path = str(tmp_path / "single.bib")
    view.force = True  # 单文件的选项不能静默扩大整期写入权限。
    calls = _install(monkeypatch, preview=issue_preview())
    asyncio.run(view._preview())
    argv = args_of(calls[0])
    assert argv[:2] == ["import-dir", "--json"]
    assert argv[argv.index("--root") + 1] == view.dir_path
    assert argv[argv.index("--db") + 1] == host.stats_data["db"]
    assert "--used-only" in argv and "--dry-run" in argv
    assert "--bib" not in argv and "--force" not in argv
    assert "--expect-source-fingerprint" not in argv
    assert view.state == "ready" and view._can_confirm()
    assert view._counts() == {"entries": 3, "new": 1, "updated": 0,
                              "conflicts": 0, "skipped": 2}


def test_issue_scan_displays_coverage_and_excluded_keys(tmp_path):
    _host, view = issue_view(tmp_path)
    view.payload = issue_preview()
    view.scan_open = True
    labels = _labels(view._payload_block(narrow=True))
    for fragment in ("期内稿件 3 · Bib 文件 2", "纳入 1 · 未引用跳过 1 · 无法确认 1 · 缺少条目 1",
                     "01 Synthetic / reference.bib", "UnusedA", "MissingDependency",
                     "缺少 Bib 条目：Absent",
                     "跳过 NoMainTex：无法确认终稿 TeX"):
        assert any(fragment in label for label in labels), fragment


def test_issue_counts_use_actual_view_method_and_separate_missing_keys(tmp_path):
    _host, view = issue_view(tmp_path)
    view.payload = issue_preview()
    assert view._directory_counts() == {
        "manuscripts": 3, "bib_files": 2, "included": 1, "unreferenced": 1,
        "unconfirmed": 1, "missing": 1, "skipped_manuscripts": 2, "unconfirmed_files": 1}
    view.payload["result"]["issues"][0]["files"].append({
        "slug": "02 Unconfirmed", "file": "second.bib",
        "selection": {"status": "ok", "selected": 0, "uncited": 0,
                      "unresolved": 0, "missing_keys": ["Absent", "Absent"]}})
    counts = view._directory_counts()
    assert counts["manuscripts"] == 3 and counts["bib_files"] == 3
    assert counts["missing"] == 1 and counts["unconfirmed"] == 1
    second = view.payload["result"]["issues"][0]["files"][-1]["selection"]
    second.update(status="unresolved", unresolved=2)
    counts = view._directory_counts()
    assert counts["skipped_manuscripts"] == 2 and counts["unconfirmed_files"] == 2
    second.update(status="ok", selected=1, unresolved=0)
    assert view._directory_counts()["skipped_manuscripts"] == 1


def test_missing_bib_uses_skipped_manuscript_without_counting_fake_file(tmp_path):
    _host, view = issue_view(tmp_path)
    view.payload = issue_preview()
    issue = view.payload["result"]["issues"][0]
    issue["files"] = []
    issue["skipped"] = [{"slug": "01 Synthetic", "reason": "终稿声明的 Bib 不存在"}]
    view.scan_open = True
    counts = view._directory_counts()
    assert counts["manuscripts"] == 1 and counts["bib_files"] == 0
    assert counts["included"] == counts["missing"] == counts["unconfirmed"] == 0
    labels = _labels(view._directory_scan(view.payload))
    assert "期内稿件 1 · Bib 文件 0" in labels
    assert any("终稿声明的 Bib 不存在" in label for label in labels)


def test_issue_write_passes_both_fingerprints_and_commits_once(tmp_path, monkeypatch):
    host, view = issue_view(tmp_path)
    commits = []
    calls = _install(monkeypatch, preview=issue_preview(), commits=commits,
                     write={"written": True, "result": {"total": {
                         "entries": 3, "new": 1, "merged": 0, "conflicts": 0,
                         "skipped": {"uncited": 1, "unresolved": 1}}}})
    asyncio.run(view._preview())
    asyncio.run(view._write())
    argv = args_of(calls[-1])
    assert "--used-only" in argv and "--dry-run" not in argv
    assert argv[argv.index("--expect-source-fingerprint") + 1] == "e" * 64
    assert argv[argv.index("--expect-db-sha256") + 1] == "a" * 64
    assert len(commits) == 1 and commits[0][0] == host.stats_data["db"]
    assert view.state == "success"


@pytest.mark.parametrize("fingerprint", [None, "", "invalid"])
def test_issue_preview_without_source_fingerprint_cannot_write(tmp_path, monkeypatch, fingerprint):
    _host, view = issue_view(tmp_path)
    payload = issue_preview()
    payload["source_fingerprint"] = fingerprint
    calls = _install(monkeypatch, preview=payload)
    asyncio.run(view._preview())
    assert not view._can_confirm()
    assert "来源指纹" in view.dirty_reason
    asyncio.run(view._write())
    assert len(calls) == 1


def test_issue_source_change_at_write_does_not_commit(tmp_path, monkeypatch):
    _host, view = issue_view(tmp_path)
    commits = []
    _install(monkeypatch, preview=issue_preview(), commits=commits,
             write={"ok": False, "code": 2,
                    "stderr": "source fingerprint mismatch; please preview again"})
    asyncio.run(view._preview())
    asyncio.run(view._write())
    assert view.state == "stale" and "来源" in view.dirty_reason
    assert not commits


def test_issue_empty_selection_still_shows_scan_and_blocks_write(tmp_path, monkeypatch):
    _host, view = issue_view(tmp_path)
    payload = issue_preview()
    payload["result"]["total"] = {"entries": 0}
    payload["changes"] = []
    payload["result"]["issues"][0]["files"][0]["selection"]["selected"] = 0
    _install(monkeypatch, preview=payload)
    asyncio.run(view._preview())
    assert view.state == "ready" and view.payload is not None
    assert not view._can_confirm()
    assert any("无法确认 1" in label for label in _labels(view._payload_block(narrow=True)))


def test_issue_idempotent_write_has_no_local_commit(tmp_path, monkeypatch):
    _host, view = issue_view(tmp_path)
    commits = []
    _install(monkeypatch, preview=issue_preview(), commits=commits,
             write={"written": False, "result": {"total": {"entries": 3}}})
    asyncio.run(view._preview())
    asyncio.run(view._write())
    assert view.state == "nothing" and not commits


def test_file_and_issue_sources_are_separate_and_switch_invalidates(tmp_path, monkeypatch):
    host, view = issue_view(tmp_path)
    view.path = str(tmp_path / "single.bib")
    _install(monkeypatch, preview=issue_preview())
    asyncio.run(view._preview())
    issue = view.dir_path
    view._set_mode("bib")
    assert view._source() == view.path and not view._can_confirm()
    view._set_mode("dir")
    assert view._source() == issue and not view._can_confirm()
    view._on_path(SimpleNamespace(control=SimpleNamespace(value=issue + "new")))
    assert view.path.endswith("single.bib")
    assert host.store.data["recent.bib_import_dir"] == issue + "new"


def test_issue_picker_uses_directory_service_and_keeps_single_path(tmp_path, monkeypatch):
    host, view = issue_view(tmp_path)
    view.path = str(tmp_path / "single.bib")
    picked = str(tmp_path / "2026年第2期(87)")
    received = []

    def browse(ref, title, kind, key):
        received.append((title, kind, key))
        host.picker_ref = ref
        host.app._picker_state = "opening"

    host.app.browse_field = browse
    view.build()
    view._browse()

    async def returns(_delay):
        host.picker_ref[0].value = picked
        host.app._picker_state = "idle"

    monkeypatch.setattr(BI.asyncio, "sleep", returns)
    asyncio.run(host.tasks[-1]())
    assert received == [("选择一期目录", "dir", "bib_import_dir")]
    assert view.dir_path == picked and view.path.endswith("single.bib")


def test_issue_options_do_not_reuse_hidden_single_file_overrides(tmp_path):
    _host, view = issue_view(tmp_path)
    view.more_open = True
    labels = _labels(view._params(narrow=False))
    assert "来源期号" not in labels and "稿件目录" not in labels
    assert "覆盖待裁决冲突" not in labels
    assert any("仅入藏终稿实际引用" in label for label in labels)


def test_issue_clear_resets_directory_and_source_guard(tmp_path, monkeypatch):
    _host, view = issue_view(tmp_path)
    _install(monkeypatch, preview=issue_preview())
    asyncio.run(view._preview())
    view._clear()
    assert not view.dir_path and not view.expect_source_sha
    assert view.payload is None and not view._can_confirm()


def test_unreadable_bib_is_visible_even_when_no_entries_were_read(tmp_path):
    _host, view = issue_view(tmp_path)
    view.payload = issue_preview()
    selection = view.payload["result"]["issues"][0]["files"][0]["selection"]
    selection.update(status="unresolved", reason="Bib 无法读取", entries=[],
                     selected=0, uncited=0, unresolved=0)
    view.scan_open = True
    labels = _labels(view._directory_scan(view.payload))
    assert "跳过稿件 3 · 无法确认 Bib 2" in labels
    assert "Bib 无法读取" in labels


@pytest.mark.parametrize("scope,used_only", [("manuscripts", True), ("issue", False),
                                           (None, None)])
def test_issue_rejects_unscreened_engine_reply(tmp_path, monkeypatch, scope, used_only):
    _host, view = issue_view(tmp_path)
    payload = issue_preview()
    payload.update(scope=scope, used_only=used_only)
    calls = _install(monkeypatch, preview=payload)
    asyncio.run(view._preview())
    asyncio.run(view._write())
    assert view.state == "failure" and not view._can_confirm()
    assert "筛选结果" in view.error and len(calls) == 1


@pytest.mark.parametrize("changed", [False, True])
def test_issue_real_bridge_previews_then_writes_or_refuses_changed_source(tmp_path, monkeypatch, changed):
    """真实 CLI 集成，证明筛选、字段回执和双指纹实际匹配，Git 提交层使用替身。"""
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    monkeypatch.setenv("P2_ENGINE", str(root / "Engine"))
    monkeypatch.setenv("P2_ENGINE_PYTHON", sys.executable)
    monkeypatch.delenv("P2_ENGINE_EXE", raising=False)
    monkeypatch.delenv("SLCN_ENGINE_EXE", raising=False)
    monkeypatch.setenv("SLCN_MANUSCRIPTS", "/tmp/slcn-b407/empty")
    notes = tmp_path / "notes"
    notes.mkdir()
    settings = tmp_path / "settings.json"
    settings.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("SLCN_NOTES", str(notes))
    monkeypatch.setenv("P2_SETTINGS", str(settings))
    monkeypatch.setenv("SLCN_AI_ENABLED", "0")
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(key, "")
    host, view = issue_view(tmp_path)
    monkeypatch.setenv("SLCN_BIBDB", host.stats_data["db"])
    folder = Path(view.dir_path) / "01 Synthetic"
    folder.mkdir(parents=True)
    (Path(view.dir_path) / "000 Contents").mkdir()
    tex = folder / "Synthetic.tex"
    tex.write_text(r"\documentclass{article}\addbibresource{reference.bib}"
                   r"\begin{document}Example \parencite{Kept}.\end{document}", encoding="utf-8")
    bib = folder / "reference.bib"
    bib.write_text("@book{Kept, author={Lin, J.},title={Synthetic Kept},year={2026}}\n"
                   "@book{Extra, author={Wu, J.},title={Synthetic Extra},year={2025}}\n",
                   encoding="utf-8")
    unconfirmed = Path(view.dir_path) / "02 Unconfirmed"
    unconfirmed.mkdir()
    (unconfirmed / "Unconfirmed.tex").write_text(
        r"\documentclass{article}\addbibresource{reference.bib}"
        r"\begin{document}\cite{Absent}\end{document}", encoding="utf-8")
    (unconfirmed / "reference.bib").write_text(
        "@book{Unconfirmed, author={Wu, J.},title={Synthetic Unconfirmed},year={2025}}\n",
        encoding="utf-8")
    before = bib.read_bytes()
    commits = []
    monkeypatch.setattr(BI.GIT, "commit_db", lambda *args: (
        commits.append(args) or {"ok": True, "committed": True, "sha": "f" * 40}))
    asyncio.run(view._preview())
    assert view.state == "ready", view.error
    counts = view._directory_counts()
    assert {key: counts[key] for key in ("included", "unreferenced", "unconfirmed", "missing")} == {
        "included": 1, "unreferenced": 1, "unconfirmed": 1, "missing": 1}
    assert counts["manuscripts"] == 2 and counts["bib_files"] == 2
    assert Path(host.stats_data["db"]).read_bytes() == b""
    if changed:
        tex.write_text(tex.read_text(encoding="utf-8") + "% changed\n", encoding="utf-8")
    asyncio.run(view._write())
    assert bib.read_bytes() == before
    if changed:
        assert view.state == "stale" and not commits
        assert Path(host.stats_data["db"]).read_bytes() == b""
    else:
        assert view.state == "success", view.error
        text = Path(host.stats_data["db"]).read_text(encoding="utf-8")
        assert "Synthetic Kept" in text and "Synthetic Extra" not in text
        assert "Synthetic Unconfirmed" not in text
        assert len(commits) == 1
        asyncio.run(view._preview())
        assert view.payload["would_write"] is False
        assert not view._can_confirm()
        assert view._consequence() == "没有需要写入的变化"
        asyncio.run(view._write())
        assert len(commits) == 1
        assert Path(host.stats_data["db"]).read_text(encoding="utf-8") == text


def classified_preview():
    payload = issue_preview()
    issue = payload["result"]["issues"][0]
    issue["files"][0]["selection"]["reason_code"] = "ok"
    issue["files"][1]["selection"]["reason_code"] = "missing_keys"
    issue["skipped"] = [
        {"slug": "03 None", "reason_code": "no_citations", "reason": "任意文案 A"},
        {"slug": "04 Resource", "reason_code": "missing_resource", "reason": "任意文案 B"},
        {"slug": "05 Dynamic", "reason_code": "unresolved", "reason": "缺键、缺Bib、未检出"},
    ]
    return payload


def test_b407_manuscript_classes_are_exclusive_and_keep_entry_counts(tmp_path):
    _host, view = issue_view(tmp_path)
    view.payload = classified_preview()
    before = view._counts()
    groups = view._directory_groups(view.payload)
    assert {code: len(rows) for code, rows in groups.items()} == {
        "ok": 1, "no_citations": 1, "missing_resource": 1, "missing_keys": 1, "unresolved": 1}
    view.scan_open = True
    labels = _labels(view._payload_block(narrow=True))
    assert any("按稿分类：已纳入 1 篇 · 未检出引用 1 篇 · 缺资源 1 篇 · 缺键 1 篇 · 无法确认 1 篇"
               in label for label in labels)
    for code, rows in groups.items():
        assert f"{BI._ISSUE_CLASSES[code]}：{rows[0]}" in labels
    assert view._counts() == before
    assert any("UnusedA" in label for label in labels)
    assert any("MissingDependency" in label for label in labels)


@pytest.mark.parametrize("surface", ["preview", "confirm"])
def test_b407_partial_warning_on_preview_and_confirmation(tmp_path, surface):
    _host, view = issue_view(tmp_path)
    view.payload = classified_preview()
    labels = _labels(view._payload_block(narrow=True) if surface == "preview" else view._confirm_layer())
    assert any("仅纳入 1/5 篇。请核对跳过的稿件。" in label for label in labels)
    assert any("按稿分类" in label for label in labels)
    if surface == "confirm":
        assert any("新增 1 条 · 更新 0 条 · 冲突 0 条" in label for label in labels)


def test_b407_repeated_bibs_and_skipped_rows_count_manuscript_once(tmp_path):
    from copy import deepcopy
    _host, view = issue_view(tmp_path)
    payload = classified_preview()
    issue = payload["result"]["issues"][0]
    issue["files"] += deepcopy(issue["files"])
    issue["skipped"] += deepcopy(issue["skipped"])
    groups = view._directory_groups(payload)
    assert sum(map(len, groups.values())) == 5
    assert all(len(rows) == 1 for rows in groups.values())
    other = deepcopy(issue)
    other["issue"] = "另一合成期"
    payload["result"]["issues"].append(other)
    assert all(len(rows) == 2 for rows in view._directory_groups(payload).values())


@pytest.mark.parametrize("code", list(BI._ISSUE_CLASSES))
def test_b407_reason_code_alone_classifies_files_or_skipped_rows(tmp_path, code):
    _host, view = issue_view(tmp_path)
    for source in ("files", "skipped"):
        detail = {"reason_code": code, "reason": "已纳入、未检出引用、缺资源、缺键、无法确认",
                  "status": "unresolved", "missing_keys": ["NotProof"], "selected": 0}
        row = {"slug": "Synthetic", "selection": detail} if source == "files" else dict(detail, slug="Synthetic")
        payload = {"result": {"issues": [{"issue": "Synthetic issue", source: [row]}]}}
        groups = view._directory_groups(payload)
        # 即便分类码为 ok，矛盾的缺键或跳过证据也不能算作成功。
        expected = "unresolved" if code == "ok" else code
        assert len(groups[expected]) == 1 and sum(map(len, groups.values())) == 1


def test_b407_legacy_and_unknown_codes_do_not_guess_from_reason_or_missing_keys(tmp_path):
    _host, view = issue_view(tmp_path)
    payload = issue_preview()
    groups = view._directory_groups(payload)
    assert len(groups["ok"]) == 1 and len(groups["unresolved"]) == 2
    assert not groups["missing_keys"] and not groups["missing_resource"]
    issue = payload["result"]["issues"][0]
    issue["files"][0]["selection"]["reason_code"] = "future_code"
    issue["skipped"][0]["reason"] = "未检出引用；终稿声明的 Bib 不存在；缺键"
    groups = view._directory_groups(payload)
    assert len(groups["unresolved"]) == 3 and not groups["ok"]


def test_b407_legacy_empty_resource_does_not_override_used_resource(tmp_path):
    from copy import deepcopy
    _host, view = issue_view(tmp_path)
    payload = issue_preview()
    issue = payload["result"]["issues"][0]
    row = deepcopy(issue["files"][0])
    row["file"] = "unused.bib"
    row["selection"].update(selected=0, uncited=2)
    issue["files"].append(row)
    assert len(view._directory_groups(payload)["ok"]) == 1
    issue["files"] = [row]
    issue["skipped"] = []
    assert len(view._directory_groups(payload)["unresolved"]) == 1


@pytest.mark.parametrize("code", ["missing_resource", "missing_keys", "unresolved"])
def test_b407_failure_evidence_prevents_claiming_whole_manuscript_included(tmp_path, code):
    _host, view = issue_view(tmp_path)
    payload = classified_preview()
    issue = payload["result"]["issues"][0]
    issue["files"] = issue["files"][:1]
    issue["skipped"] = [{"slug": "01 Synthetic", "reason_code": code}]
    groups = view._directory_groups(payload)
    assert not groups["ok"] and len(groups[code]) == 1


@pytest.mark.parametrize("kind", ["all", "none", "empty"])
def test_b407_coverage_warning_matches_actual_manuscript_coverage(tmp_path, kind):
    _host, view = issue_view(tmp_path)
    payload = classified_preview()
    issue = payload["result"]["issues"][0]
    if kind == "all":
        issue["files"] = issue["files"][:1]
        issue["skipped"] = []
    elif kind == "none":
        issue["files"] = []
    else:
        payload = {}
    lines = view._directory_coverage(payload)
    if kind == "all":
        assert len(lines) == 1 and "已纳入 1 篇" in lines[0]
    elif kind == "none":
        assert "没有可纳入的稿件" in lines[-1] and "仅纳入" not in lines[-1]
    else:
        assert "未找到稿件，请检查期目录" in lines[-1]
