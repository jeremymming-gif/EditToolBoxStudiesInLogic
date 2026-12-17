"""AIW 任务身份须纳入样式及初排命名输入（2026-11-27 缺陷 b 与 B402 返修）。

背景：初排 AI 辅助（AIW）用 store 里的 ``bib_ai.active_initial`` 恢复上次任务，
旧身份只比 ``(source, out)``。同一稿件改了语种后重新进入，旧冻结 stage 仍被
恢复；有效命名人工值变化也会让旧任务按旧目录交付。

本文件覆盖：语种或命名值变化时旧任务不得恢复；身份未变仍恢复；命名指纹不含
作者明文；旧任务缺指纹在新宿主下不恢复；旧宿主和 library 分支维持兼容。
全部离线，只用桩，不联网、不写稿件仓；临时路径只用 /tmp/slcn-aiw-lang-*。
"""
from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pytest

from ui import bib_ai_assist as A
from ui.tokens import Tokens


class _FakeStore:
    def __init__(self) -> None:
        self.data: dict = {}

    def set(self, key, value) -> None:
        self.data[key] = value

    def get(self, key, default=None):
        return self.data.get(key, default)


class _Host:
    """最小初排宿主：暴露 ai_initial_paths / ai_initial_style_identity /
    build_ai_initial_call / run_task_ui，正好覆盖 BibAiAssistView 的宿主协议。"""

    def __init__(self, source: str, out: str, *, lang: str = "en",
                 sty: str = "", skeleton: str = "", initial: bool = True,
                 author: str = "作者甲", manual_name: str = "") -> None:
        self.t = Tokens("light")
        self.tasks: list = []
        self.marks: list = []
        self.notes: list = []
        self.app = SimpleNamespace(store=_FakeStore(), notes_repo="",
                                   window_w=1160, copy_text=lambda text: None)
        self.store = self.app.store
        self.page = SimpleNamespace(run_task=lambda fn: None)
        self.source, self.out = source, out
        self.lang, self.sty, self.skeleton = lang, sty, skeleton
        self.author, self.manual_name = author, manual_name
        if initial:
            self.build_ai_initial_call = lambda view, work_dir: None
            self.ai_initial_naming_identity = lambda: (self.author, self.manual_name)
        self.target_bib = ""
        self.tex_path = ""

    def mark(self, event, **kwargs) -> None:
        self.marks.append((event, kwargs))

    def notify(self, text) -> None:
        self.notes.append(str(text))

    def _render(self) -> None:
        return None

    def set_view(self, view) -> None:
        return None

    def ai_initial_paths(self) -> tuple[str, str]:
        return self.source, self.out

    def ai_initial_style_identity(self) -> tuple[str, str, str]:
        return self.lang, self.sty, self.skeleton

    def finish_ai_initial_call(self) -> None:
        return None

    def run_task_ui(self, fn) -> None:
        self.tasks.append(fn)


def _seed(host: _Host, *, lang: str = "en", task_id: str = "AIW-TEST0001") -> None:
    """模拟上次 prepare 成功写下的 store 记录。"""
    record = {
        "inputs": [host.source, host.out],
        "work_dir": "/tmp/slcn-aiw-lang-work",
        "task_id": task_id,
        "style_identity": [lang, "", ""],
    }
    if callable(getattr(host, "ai_initial_naming_identity", None)):
        payload = json.dumps([host.author, host.manual_name], ensure_ascii=False,
                             separators=(",", ":"))
        record["naming_identity_sha256"] = hashlib.sha256(payload.encode()).hexdigest()
    host.store.set("bib_ai.active_initial", record)


def test_language_change_does_not_resume_stale_frozen_stage():
    """核心 RED：同稿同目录只把语种从 en 改成 zh，旧任务不得被恢复。"""
    host = _Host("/tmp/slcn-aiw-lang-src/main.tex", "/tmp/slcn-aiw-lang-out",
                 lang="zh")
    _seed(host, lang="en")
    view = A.BibAiAssistView(host, purpose="initial")

    view.activate()

    assert view.task_id == "", "改语种后仍恢复了旧冻结 stage（AIW 会再次交付 SLCN-MIX）"
    assert not host.tasks, "不该调度旧任务的 refresh_status"
    assert not view.work_dir


def test_same_language_still_resumes_task():
    """反例：语种等身份不变时，旧任务必须照常恢复（不能因修复而失去可用性）。"""
    host = _Host("/tmp/slcn-aiw-lang-src/main.tex", "/tmp/slcn-aiw-lang-out",
                 lang="en")
    _seed(host, lang="en")
    view = A.BibAiAssistView(host, purpose="initial")

    view.activate()

    assert view.task_id == "AIW-TEST0001"
    assert len(host.tasks) == 1


@pytest.mark.parametrize("changed", ["author", "manual_name"])
def test_naming_change_does_not_resume_stale_task(changed):
    host = _Host("/tmp/slcn-aiw-lang-src/main.tex", "/tmp/slcn-aiw-lang-out",
                 author="作者甲", manual_name="原手动名")
    _seed(host)
    setattr(host, changed, "作者乙" if changed == "author" else "新手动名")
    view = A.BibAiAssistView(host, purpose="initial")

    view.activate()

    assert view.task_id == ""
    assert not host.tasks
    assert not view.work_dir


def test_naming_change_invalidates_live_parent_task_before_followup_action():
    host = _Host("/tmp/slcn-aiw-lang-src/main.tex", "/tmp/slcn-aiw-lang-out",
                 author="作者甲", manual_name="原手动名")
    view = A.BibAiAssistView(host, purpose="initial")
    view._parent_paths = tuple(host.ai_initial_paths())
    view._parent_style_identity = view._task_style_identity()
    view._parent_naming_identity = view._task_naming_identity()
    view.work_dir = "/tmp/slcn-aiw-lang-work"
    view.task_id = "AIW-TEST0001"
    host.manual_name = "新手动名"

    view._check_parent_task()

    assert view.task_id == ""
    assert not view.work_dir
    assert "命名值已更换" in view.notice


def test_legacy_task_without_naming_identity_is_not_resumed_by_new_host():
    host = _Host("/tmp/slcn-aiw-lang-src/main.tex", "/tmp/slcn-aiw-lang-out")
    _seed(host)
    record = host.store.get("bib_ai.active_initial")
    record.pop("naming_identity_sha256")
    host.store.set("bib_ai.active_initial", record)
    view = A.BibAiAssistView(host, purpose="initial")

    view.activate()

    assert view.task_id == ""
    assert not host.tasks


def test_legacy_host_without_naming_hook_keeps_resume_compatibility():
    host = _Host("/tmp/slcn-aiw-lang-src/main.tex", "/tmp/slcn-aiw-lang-out")
    del host.ai_initial_naming_identity
    _seed(host)
    view = A.BibAiAssistView(host, purpose="initial")

    view.activate()

    assert view.task_id == "AIW-TEST0001"
    assert len(host.tasks) == 1


def test_remembered_naming_identity_contains_no_author_or_manual_name():
    host = _Host("/tmp/slcn-aiw-lang-src/main.tex", "/tmp/slcn-aiw-lang-out",
                 author="私有作者值", manual_name="私有手动目录名")
    view = A.BibAiAssistView(host, purpose="initial")
    view.work_dir = "/tmp/slcn-aiw-lang-work"
    view.task_id = "AIW-TEST0001"

    view._remember_task()

    record = host.store.get("bib_ai.active_initial")
    serialized = json.dumps(record, ensure_ascii=False)
    assert "naming_identity_sha256" in record
    assert "私有作者值" not in serialized
    assert "私有手动目录名" not in serialized


def test_style_identity_is_stable_json_serializable_tuple():
    """身份三元组必须可稳定 JSON 序列化且可比较（store 可能落 JSON）。"""
    host = _Host("/tmp/slcn-aiw-lang-src/main.tex", "/tmp/slcn-aiw-lang-out",
                 lang="en", sty="SLEN.sty", skeleton="/tmp/slcn-aiw-lang-skel")
    view = A.BibAiAssistView(host, purpose="initial")

    ident = view._task_style_identity()

    assert ident == ("en", "SLEN.sty", "/tmp/slcn-aiw-lang-skel")
    assert json.loads(json.dumps(list(ident))) == list(ident)
    assert tuple(json.loads(json.dumps(ident))) == ident


def test_library_task_identity_and_store_shape_unchanged():
    """library 分支行为不变：_task_inputs 仍两项，store 记录不增新字段。"""
    host = _Host("/tmp/slcn-aiw-lang-src/main.tex", "/tmp/slcn-aiw-lang-out",
                 initial=False)
    view = A.BibAiAssistView(host, purpose="library", taskbook_version=3)
    view.target_bib = "/tmp/slcn-aiw-lang-refs.bib"

    assert view._task_inputs() == [view.target_bib, ""]
    assert view._task_style_identity() == ("", "", "")

    view.work_dir = "/tmp/slcn-aiw-lang-work-lib"
    view.task_id = "AIW-LIB00001"
    view._remember_task()
    assert host.store.get("bib_ai.active_library") == {
        "inputs": [view.target_bib, ""],
        "work_dir": "/tmp/slcn-aiw-lang-work-lib",
        "task_id": "AIW-LIB00001",
    }


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
