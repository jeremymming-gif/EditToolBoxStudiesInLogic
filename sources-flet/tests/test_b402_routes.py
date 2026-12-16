"""B-402 导航兼容：旧一校入口只导航到初排，不生成或运行转换。"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import main as M
from services.settings_store import SettingsStore
from ui import ia_map as IA
from ui import pages as P
from ui import search_index as SI


def test_legacy_proofcheck_route_is_single_conversion_alias() -> None:
    assert [view["key"] for view in IA.nav_views("single")] == ["convert"]
    assert "single:convert" in IA.all_routes()
    assert "single:proofcheck" in IA.all_routes()  # 仅为旧深链兼容
    assert IA.normalize_route("single:proofcheck") == ("single", "convert")
    labels = IA.route_labels("single:proofcheck")
    assert labels["title"] == "初排转换"
    assert "一校" not in labels["crumb"]


def test_old_single_preferences_migrate_to_conversion(tmp_path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"flet": {"last_page": "single",
                                         "single_flow": "proofcheck"}}),
                    encoding="utf-8")
    data, _ = SettingsStore(path).load()
    assert data["last_route"] == "single:convert"
    assert data["single_flow"] == "proofcheck"  # 原偏好保留为兼容数据


def test_legacy_proof_prefill_is_ignored() -> None:
    page = object.__new__(P.SinglePage)
    page.flow_key = "convert"
    page.fields = {}
    page.set_field = lambda key, value: page.fields.__setitem__(key, value)
    page.mark = lambda *_args, **_kwargs: None
    P.SinglePage.prefill(page, flow="proofcheck", proof_tex="/tmp/old-proof.tex")
    assert page.flow_key == "convert"
    assert page.fields == {}


def test_legacy_search_entry_is_not_indexed_and_single_query_is_deduplicated() -> None:
    entries = SI.build_index(nav_tree=IA.NAV_TREE,
                             recent={"proof_tex": "/tmp/old-proof.tex",
                                     "initial_dir": "/tmp/initial-dir",
                                     "initial_pdf": "/tmp/initial.pdf"})
    assert not any(entry.action == "goto:single:proofcheck" for entry in entries)
    assert not any("old-proof.tex" in entry.search_text for entry in entries)
    assert any(entry.label.startswith("最近初排目录：") for entry in entries)
    assert any(entry.label.startswith("最近初排 PDF：") for entry in entries)
    matches = SI.match_entries(entries, "单篇")
    assert sum(entry.action in ("goto:single", "goto:single:convert", "new.single")
               for entry in matches) == 1


def test_new_single_command_only_navigates_to_conversion() -> None:
    app = object.__new__(M.App)
    navigations = []
    toasts = []
    app._clear_search = lambda: None
    app.navigate = lambda route, source="nav": navigations.append((route, source))
    app.toast = toasts.append
    app.mark = lambda *_args, **_kwargs: None
    M.App._run_search_entry(app, SimpleNamespace(action="new.single", label="打开初排转换"))
    assert navigations == [("single:convert", "search")]
    assert toasts == ["已打开「初排转换」"]


def test_legacy_proofcheck_autorun_only_navigates(monkeypatch) -> None:
    monkeypatch.setattr(M.asyncio, "sleep", lambda _delay: _immediate())
    actions = []
    app = SimpleNamespace(
        navigate=lambda route, source="nav": actions.append(("navigate", route, source)),
        mark=lambda event, **fields: actions.append((event, fields)),
        line_count=0,
        pages={"single": SimpleNamespace(
            ensure_built=lambda: actions.append(("built",)),
            prefill=lambda **_kw: actions.append(("prefilled",)),
            run_demo=lambda: actions.append(("ran",)),
        )},
    )
    asyncio.run(M.App._autorun(app, "proofcheck"))
    assert ("navigate", "single:convert", "autorun_legacy") in actions
    assert not any(action[0] in ("built", "prefilled", "ran", "wait") for action in actions)


async def _immediate():
    return None
