"""T3 清理页：单入口（自动校验+回收）、结果绑定、撤销本批次、整期串行 opt-in。

不起 GUI、不跑真引擎：EngineCall 由本文件桩住，JSON 契约按 INTERFACE-DAILY.md。
"""
from __future__ import annotations

import asyncio
import inspect
import json
from types import SimpleNamespace

import flet as ft
import pytest

from services import engine_bridge as EB
from ui import assembly as ASM
from ui import cleanup as CLEANUP
from ui import components as C
from test_b112_post_b import _walk
from test_b116_issue_run import _Page, make_page

OP = "2026_11_07_110000-abcd1234"


@pytest.fixture()
def engine(tmp_path, monkeypatch):
    root = tmp_path / "Engine"
    root.mkdir()
    for entry in EB.ENTRIES:
        (root / entry).write_text("# stub\n", encoding="utf-8")
    monkeypatch.setenv("P2_ENGINE", str(root))
    for name in ("P2_ENGINE_EXE", "SLCN_ENGINE_EXE", "P2_ENGINE_PYTHON", "SLCN_PYTHON"):
        monkeypatch.delenv(name, raising=False)
    return root


def _panel(page):
    panel = CLEANUP.CleanupPanel(page)
    page._cleanup = panel
    _drive_selection(panel, None)
    return panel


def _checkbox_label(check):
    return check.label.value if isinstance(check.label, ft.Text) else str(check.label or "")


def _drive_selection(panel, paths):
    """Drive the inline chooser in legacy flow tests; None means select all."""
    refresh = panel._refresh_result
    handled_state = None

    def choose_when_ready():
        nonlocal handled_state
        refresh()
        state = panel._selection
        if state is None or state is handled_state:
            return
        handled_state = state
        assert state["selected"] == set()
        checks = [ctl for ctl in _walk(panel._box) if isinstance(ctl, ft.Checkbox)]
        panel._selection_preview_texts = _texts(panel._box) + [_checkbox_label(check)
                                                               for check in checks]
        if paths is None:
            checks[0].value = True
            checks[0].on_change(SimpleNamespace(control=checks[0]))
            selected = {item["path"] for item in state["entries"]}
        else:
            selected = set(paths)
            for check in checks[1:]:
                check_path = next((item["path"] for item in state["entries"]
                                   if item["path"] in _checkbox_label(check)), "")
                if check_path in selected:
                    check.value = True
                    check.on_change(SimpleNamespace(control=check))
        button = next(ctl for ctl in _walk(panel._box)
                      if isinstance(ctl, ft.FilledButton))
        assert button.disabled is (not selected)
        if selected:
            button.on_click(None)
        else:
            cancel = next(ctl for ctl in _walk(panel._box)
                          if isinstance(ctl, ft.TextButton)
                          and str(ctl.content) == "取消")
            cancel.on_click(None)

    panel._refresh_result = choose_when_ready


def _payload(root, **over):
    data = {
        "ok": True, "command": "cleantemp", "mode": "daily", "dryRun": False,
        "root": root, "count": 0, "entryCount": 0, "entries": [],
        "trashDir": "", "restoreDir": "", "failures": [], "warnings": [],
        "error": "", "operationId": "", "status": "success", "kept": [],
        "previewId": "engine-preview",
    }
    data.update(over)
    return data


def _install(monkeypatch, page, script):
    """桩 EB.run_call：script 第 i 项 = (payload|None, code)；逐次记录 EngineCall。"""
    calls: list[EB.EngineCall] = []

    async def fake_run_call(call, *, on_line=None, on_proc=None, notes="", **kwargs):
        calls.append(call)
        index = len(calls) - 1
        payload, code = script[index] if index < len(script) else (None, 0)
        if payload is not None and on_line is not None:
            on_line(json.dumps(payload, ensure_ascii=False))
        if code == "cancel":
            page.app.stop_run()
            return 0
        return int(code)

    monkeypatch.setattr(EB, "run_call", fake_run_call)
    return calls


def _args(call: EB.EngineCall) -> list[str]:
    head = EB.base_cmd(call.entry)
    assert head is not None
    return call.argv[len(head):]


def _texts(control) -> list[str]:
    values: list[str] = []
    for ctl in _walk(control):
        if isinstance(ctl, ft.Text):
            values.append(str(ctl.value or ""))
        elif isinstance(ctl, (ft.Button, ft.FilledButton, ft.OutlinedButton,
                             ft.TextButton)):
            values.append(str(ctl.content or ""))
    return values


def _undo_button(control):
    for ctl in _walk(control):
        if isinstance(ctl, ft.OutlinedButton) and "撤销" in str(ctl.content or ""):
            return ctl
    return None


def test_cleanup_scan_requires_selection_and_ignores_legacy_modes(tmp_path, monkeypatch):
    root = str(tmp_path / "期A")
    (tmp_path / "期A").mkdir()
    page = make_page(tmp_path / "期A")
    # 旧设置全部调成「会改变行为」的组合：三档 workspace / 只预演关 / 中间件关 / 全部报告开。
    page.app.store.set("form.cleantemp_mode", "workspace")
    page.app.store.update_options(cleantemp_dry_run=False, cleantemp_tocwork=False,
                                  cleantemp_all_reports=True)
    batch = root + "/.toolbox-trash/期A-" + OP
    calls = _install(monkeypatch, page, [
        (_payload(root, dryRun=True, count=2, entryCount=2,
                  entries=[{"path": "a.aux"}, {"path": "b.log"}],
                  status="success"), 0),
        (_payload(root, count=2, entryCount=2, operationId=OP, trashDir=batch,
                  entries=[{"path": "a.aux", "action": "move"},
                           {"path": "b.log", "action": "move"}],
                  kept=[{"path": "paper.pdf", "kind": "referenced", "reason": "被 .tex 引用"}],
                  status="success"), 0),
    ])
    panel = _panel(page)

    panel.start()  # 测试选择器驱动全选，再确认回收

    assert len(calls) == 2
    assert _args(calls[0]) == ["--folder", root, "--mode", "daily", "--dry-run", "--json"]
    assert _args(calls[1]) == ["--folder", root, "--mode", "daily", "--json",
                               "--expect-preview", "engine-preview", "--selection-stdin"]
    assert json.loads(calls[1].stdin_text) == {"selected": ["a.aux", "b.log"]}
    for argv in (_args(calls[0]), _args(calls[1])):
        assert "workspace" not in argv and "delivery" not in argv
        assert "--trash" not in argv and "--all-reports" not in argv
    rec = panel.record()
    assert rec["status"] == "success" and rec["count"] == 2 and rec["operationId"] == OP
    assert panel.phase == ""
    texts = _texts(panel.result())
    assert any("已回收 2 个文件" in text for text in texts), texts
    assert "撤销本次清理" in texts and "查看明细" in texts
    assert _undo_button(panel.result()).disabled is False


def test_cleanup_result_matches_operation_and_partial_failure(tmp_path, monkeypatch):
    root_a = tmp_path / "期A"
    root_b = tmp_path / "期B"
    root_a.mkdir(); root_b.mkdir()
    page = make_page(root_a)
    batch = str(root_a / ".toolbox-trash" / ("期A-" + OP))
    calls = _install(monkeypatch, page, [
        (_payload(str(root_a), dryRun=True, count=3,
                  entries=[{"path": "a.aux"}, {"path": "b.log"}, {"path": "c.synctex.gz"}]), 0),
        (_payload(str(root_a), count=2, entryCount=3, operationId=OP, trashDir=batch,
                  entries=[{"path": "a.aux"}, {"path": "b.log"}],
                  kept=[{"path": "paper.pdf", "kind": "referenced",
                         "reason": "被 .tex 引用"}],
                  failures=[{"path": "c.synctex.gz", "error": "EBUSY"}],
                  ok=False, status="partial"), 2),
    ])
    panel = _panel(page)

    panel.start()

    rec = panel.record()
    assert (rec["status"], rec["count"], rec["operationId"]) == ("partial", 2, OP)
    texts = _texts(panel.result())
    assert any("已回收 2 个文件" in text and "失败 1 项" in text for text in texts), texts
    assert any("受保护 1 项" in text for text in texts)
    assert any("paper.pdf" in text and "被 .tex 引用" in text for text in texts)
    assert any("c.synctex.gz" in text and "EBUSY" in text for text in texts)
    assert "已撤销本次清理" not in texts
    assert _undo_button(panel.result()).disabled is False

    # 结果绑 root：切到另一期不显示本期结果；切回来/刷新重建仍在。
    page.set_field("issue_dir", str(root_b))
    other = _texts(panel.result())
    assert any("待扫描" in text for text in other), other
    assert not any("实际回收" in text for text in other)
    page.set_field("issue_dir", str(root_a))
    fresh = _panel(page)  # 模拟重建/重新进入页面：结果从持久化状态恢复
    refreshed = _texts(fresh.result())
    assert any("已回收 2 个文件" in text for text in refreshed), refreshed
    assert fresh.record()["operationId"] == OP


class _AsyncTaskPage:
    def __init__(self):
        self.task = None

    def run_task(self, handler, *args):
        self.task = asyncio.ensure_future(handler(*args))

    def update(self):
        pass


def test_cleanup_late_callback_does_not_cross_issue(tmp_path, monkeypatch):
    root_a = tmp_path / "期A"
    root_b = tmp_path / "期B"
    root_a.mkdir(); root_b.mkdir()

    async def scenario():
        page = make_page(root_a)
        page.page = _AsyncTaskPage()
        panel = _panel(page)
        started = asyncio.Event()
        release = asyncio.Event()
        calls: list[EB.EngineCall] = []

        async def fake_run_call(call, *, on_line=None, on_proc=None, notes="", **kwargs):
            calls.append(call)
            started.set()
            await release.wait()
            if on_line is not None:
                on_line(json.dumps(_payload(str(root_a), dryRun=True, count=2,
                                            entries=[{"path": "a.aux"}]), ensure_ascii=False))
            return 0

        monkeypatch.setattr(EB, "run_call", fake_run_call)

        panel.start()
        await started.wait()
        assert panel.phase == "scanning" and page._status["cleantemp"] == "running"

        # 扫描未结束时换期/重建：旧回调失效，不能把新一期留在「正在扫描」。
        panel.reset()
        page.set_field("issue_dir", str(root_b))
        assert panel.phase == ""
        release.set()
        await page.page.task

        assert panel.phase == "", "晚到回调不能把清理页留在运行中"
        assert panel.record(str(root_a)) == {}
        assert panel.record(str(root_b)) == {}
        assert page.app.store.get("issue_state", {}) == {}
        assert page._status["cleantemp"] == "running"  # 未被旧回调改成 done/error

    asyncio.run(scenario())


def test_cleanup_restore_uses_exact_batch_and_handles_conflicts(tmp_path, monkeypatch):
    root = str(tmp_path / "期A")
    base = tmp_path / "期A" / ".toolbox-trash"
    old_batch = base / ("期A-" + OP)
    new_batch = base / "期A-2026_11_07_120000-efffffff"
    old_batch.mkdir(parents=True); new_batch.mkdir()
    page = make_page(tmp_path / "期A")
    page.app.store.set("issue_state", {root: {"cleanup": {
        "schema": 1, "root": root, "operationId": OP, "status": "success",
        "count": 2, "entryCount": 2,
        "entries": [{"path": "a.aux", "action": "move"},
                    {"path": "b.aux", "action": "move"}],
        "kept": [], "failures": [], "warnings": [], "error": "",
        "trashDir": str(old_batch),
        "startedAt": "2026-11-07 11:00:00", "finishedAt": "2026-11-07 11:00:02",
    }}})
    calls = _install(monkeypatch, page, [
        ({"ok": False, "command": "cleantemp", "mode": "restore", "dryRun": False,
          "root": root, "count": 1, "entryCount": 2, "entries": [],
          "trashDir": str(old_batch), "restoreDir": root,
          "failures": [{"path": "b.aux", "error": "Skip (已经存在，不覆盖)"}],
          "warnings": [], "error": "", "operationId": OP,
          "status": "partial", "kept": []}, 2),
    ])
    panel = _panel(page)

    panel.restore_last()

    # 撤销必须精确回到该结果记录里的批次，不能按 mtime 猜「最新目录」。
    assert len(calls) == 1
    assert _args(calls[0]) == ["--folder", root, "--restore", str(old_batch), "--json"]
    rec = panel.record()
    assert rec["restore"]["status"] == "partial" and rec["restore"]["count"] == 1
    texts = _texts(panel.result())
    assert "已恢复 1 项；1 项未恢复。同名目标不会覆盖；请查看详情，处理后重试。" in texts
    assert rec["restore"]["error"] == "部分条目未恢复。同名目标不会覆盖；请查看详情，处理后重试。"
    undo = _undo_button(panel.result())
    assert undo is not None and undo.disabled is False  # 冲突可重试
    assert any("撤销未完成" in toast and "1 项未恢复" in toast
               and "可重试" in toast for toast in page.app.toasts), page.app.toasts


def test_cleanup_runs_as_explicit_single_step_daily(tmp_path, engine, monkeypatch):
    (tmp_path / "期A").mkdir()
    page = make_page(tmp_path / "期A", report=True)
    panel = _panel(page)
    calls: list[EB.EngineCall] = []

    async def fake_run_call(call, *, on_line=None, on_proc=None, notes="", **kwargs):
        calls.append(call)
        if call.entry == "cleantemp.py" and on_line is not None:
            on_line(json.dumps(_payload(
                str(page.field("issue_dir")), count=1, entryCount=1,
                operationId=OP, trashDir=str(tmp_path / "期A" / ".toolbox-trash" /
                                             ("期A-" + OP)),
                entries=[{"path": "a.aux", "action": "move"}],
                status="success"), ensure_ascii=False))
        return 0

    monkeypatch.setattr(EB, "run_call", fake_run_call)

    # D3：整期 run_all 已下线（没有默认步集合、没有自动编译）——清理必须是
    # 用户显式点「清理临时文件」的单一动作，绝不随任何串行流程自动发生。
    assert not hasattr(ASM, "run_all")
    assert not hasattr(ASM, "DEFAULT_RUN_ALL_KEYS")

    assert panel.record() == {}

    ASM.run_step(page, "cleantemp")  # 唯一入口：显式单步，走 daily
    assert [call.entry for call in calls] == ["cleantemp.py"]
    assert _args(calls[0]) == ["--folder", str(tmp_path / "期A"), "--mode", "daily", "--json"]
    rec = panel.record()
    assert rec["status"] == "success" and rec["operationId"] == OP and rec["count"] == 1
    assert page._status["cleantemp"] == "done"
    assert page._cleanup.phase == ""

def test_cleanup_empty_keeps_previous_batch_undo(tmp_path, monkeypatch):
    root = str(tmp_path / "期A")
    (tmp_path / "期A").mkdir()
    page = make_page(tmp_path / "期A")
    batch = root + "/.toolbox-trash/期A-" + OP
    calls = _install(monkeypatch, page, [
        (_payload(root, dryRun=True, count=1,
                  entries=[{"path": "a.aux"}]), 0),
        (_payload(root, count=1, entryCount=1, operationId=OP, trashDir=batch,
                  entries=[{"path": "a.aux", "action": "move"}],
                  status="success"), 0),
        (_payload(root, dryRun=True, count=0, status="empty"), 0),
        ({"ok": True, "command": "cleantemp", "mode": "restore", "dryRun": False,
          "root": root, "count": 1, "entryCount": 1, "entries": [],
          "trashDir": batch, "restoreDir": root, "failures": [], "warnings": [],
          "error": "", "operationId": OP, "status": "success", "kept": []}, 0),
    ])
    panel = _panel(page)

    panel.start()
    assert panel.record()["status"] == "success"
    panel.start()  # 空候选：不建批次，但上一批次必须仍可撤销

    rec = panel.record()
    assert (rec["status"], rec["count"], rec["entries"]) == ("empty", 0, [])
    assert rec["lastTrashDir"] == batch and rec["lastOperationId"] == OP
    assert rec["lastCount"] == 1
    texts = _texts(panel.result())
    assert any("本次无候选；上次清理可撤销。" in text
               for text in texts), texts
    undo = _undo_button(panel.result())
    assert undo is not None and str(undo.content) == "撤销上次清理"
    assert undo.disabled is False

    shown: list = []
    page.page.show_dialog = lambda dialog: shown.append(dialog)
    page.page.pop_dialog = lambda: None
    C._open_dialogs.clear()
    panel.details_dialog()
    details = [str(ctl.value) for ctl in _walk(shown[0].content) if isinstance(ctl, ft.Text)]
    assert any("上次可撤销批次" in text for text in details), details
    assert any(OP in text for text in details), details
    assert any(batch in text for text in details), details
    assert any("1 项" in text for text in details), details
    C._open_dialogs.clear()

    panel.restore_last()  # 必须精确用上一批次，而不是本次空结果
    assert len(calls) == 4
    assert _args(calls[3]) == ["--folder", root, "--restore", batch, "--json"]
    rec = panel.record()
    assert rec["restore"]["status"] == "success"
    assert not rec.get("lastTrashDir")
    texts = _texts(panel.result())
    assert _undo_button(panel.result()) is None
    assert "查看明细" in texts
    assert any("已撤销上次清理：恢复 1 个文件。" in text for text in texts), texts
    assert not any("实际回收" in text for text in texts), texts
    assert not any("没有可清理的临时文件" in text for text in texts), texts


def test_cleanup_empty_without_previous_is_not_undoable(tmp_path, monkeypatch):
    root = str(tmp_path / "期A")
    (tmp_path / "期A").mkdir()
    page = make_page(tmp_path / "期A")
    calls = _install(monkeypatch, page, [(_payload(root, status="empty"), 0)])
    panel = _panel(page)

    panel.start()

    rec = panel.record()
    assert rec["status"] == "empty"
    assert not rec.get("lastTrashDir") and not rec.get("lastOperationId")
    texts = _texts(panel.result())
    assert any("本次无候选。" in text
               for text in texts), texts
    undo = _undo_button(panel.result())
    assert undo is not None and str(undo.content) == "撤销本次清理"
    assert undo.disabled is True

    panel.restore_last()  # 无上批：不发 restore 命令
    assert len(calls) == 1
    assert page.app.toasts[-1] == "本次没有可清理的临时文件，无需撤销"
    assert panel.record() == rec


def test_cleanup_new_success_replaces_last_batch(tmp_path, monkeypatch):
    root = str(tmp_path / "期A")
    (tmp_path / "期A").mkdir()
    page = make_page(tmp_path / "期A")
    op1 = OP
    op2 = "2026_11_07_120000-bbbbbbbb"
    batch1 = root + "/.toolbox-trash/期A-" + op1
    batch2 = root + "/.toolbox-trash/期A-" + op2
    calls = _install(monkeypatch, page, [
        (_payload(root, dryRun=True, count=1, entries=[{"path": "a.aux"}]), 0),
        (_payload(root, count=1, operationId=op1, trashDir=batch1,
                  entries=[{"path": "a.aux"}], status="success"), 0),
        (_payload(root, status="empty"), 0),
        (_payload(root, dryRun=True, count=1, entries=[{"path": "b.aux"}]), 0),
        (_payload(root, count=1, operationId=op2, trashDir=batch2,
                  entries=[{"path": "b.aux"}], status="success"), 0),
        ({"ok": True, "command": "cleantemp", "mode": "restore", "dryRun": False,
          "root": root, "count": 1, "entryCount": 1, "entries": [],
          "trashDir": batch2, "restoreDir": root, "failures": [], "warnings": [],
          "error": "", "operationId": op2, "status": "success", "kept": []}, 0),
    ])
    panel = _panel(page)

    panel.start()
    panel.start()  # empty：last 仍指 op1
    assert panel.record()["lastTrashDir"] == batch1
    panel.start()  # 新成功批次：last 改指 op2

    rec = panel.record()
    assert (rec["status"], rec["operationId"], rec["count"]) == ("success", op2, 1)
    assert rec["lastTrashDir"] == batch2 and rec["lastOperationId"] == op2
    assert "restore" not in rec, "新批次的记录不能带上一批的撤销结论"

    panel.restore_last()
    assert len(calls) == 6
    assert _args(calls[5]) == ["--folder", root, "--restore", batch2, "--json"]
    assert panel.record()["restore"]["status"] == "success"
    assert _undo_button(panel.result()) is None


def _restore_payload(root, batch, operation_id=OP, **over):
    data = {"ok": True, "command": "cleantemp", "mode": "restore", "dryRun": False,
            "root": root, "count": 1, "entryCount": 1, "entries": [],
            "trashDir": batch, "restoreDir": root, "failures": [], "warnings": [],
            "error": "", "operationId": operation_id, "status": "success",
            "kept": []}
    data.update(over)
    return data


def test_cleanup_undo_then_empty_does_not_revive_undone_batch(tmp_path, monkeypatch):
    root = str(tmp_path / "期A")
    (tmp_path / "期A").mkdir()
    page = make_page(tmp_path / "期A")
    batch = root + "/.toolbox-trash/期A-" + OP
    calls = _install(monkeypatch, page, [
        (_payload(root, dryRun=True, count=1, entries=[{"path": "a.aux"}]), 0),
        (_payload(root, count=1, entryCount=1, operationId=OP, trashDir=batch,
                  entries=[{"path": "a.aux", "action": "move"}], status="success"), 0),
        (_restore_payload(root, batch), 0),
        (_payload(root, dryRun=True, status="empty"), 0),
    ])
    panel = _panel(page)

    panel.start()
    panel.restore_last()  # 撤销成功：该批次用完
    rec = panel.record()
    assert rec["restore"]["status"] == "success"
    assert not rec.get("lastTrashDir") and not rec.get("lastOperationId")
    assert _undo_button(panel.result()) is None

    panel.start()  # 再清理得 empty：不得把刚撤销的批次当成「上次可撤销」

    rec = panel.record()
    assert (rec["status"], rec["count"]) == ("empty", 0)
    assert not rec.get("lastTrashDir") and not rec.get("lastOperationId")
    assert not rec.get("lastCount") and not rec.get("lastFinishedAt")
    assert "restore" not in rec
    texts = _texts(panel.result())
    assert not any("仍可撤销" in text for text in texts), texts
    assert any("本次无候选。" in text
               for text in texts), texts
    undo = _undo_button(panel.result())
    assert undo is not None and undo.disabled is True

    panel.restore_last()  # 无目标：不得再向已撤销批次发 restore
    assert len(calls) == 4
    assert page.app.toasts[-1] == "本次没有可清理的临时文件，无需撤销"


def test_cleanup_empty_undo_then_empty_keeps_undone_batch_dead(tmp_path, monkeypatch):
    root = str(tmp_path / "期A")
    (tmp_path / "期A").mkdir()
    page = make_page(tmp_path / "期A")
    batch = root + "/.toolbox-trash/期A-" + OP
    calls = _install(monkeypatch, page, [
        (_payload(root, dryRun=True, count=1, entries=[{"path": "a.aux"}]), 0),
        (_payload(root, count=1, entryCount=1, operationId=OP, trashDir=batch,
                  entries=[{"path": "a.aux", "action": "move"}], status="success"), 0),
        (_payload(root, dryRun=True, status="empty"), 0),
        (_restore_payload(root, batch), 0),
        (_payload(root, dryRun=True, status="empty"), 0),
    ])
    panel = _panel(page)

    panel.start()
    panel.start()  # empty：上一批次仍可撤销
    assert panel.record()["lastTrashDir"] == batch
    panel.restore_last()  # 撤销的是上次批次
    rec = panel.record()
    assert rec["restore"]["status"] == "success"
    assert not rec.get("lastTrashDir") and not rec.get("lastOperationId")

    panel.start()  # 再 empty：已撤销批次不得复活

    rec = panel.record()
    assert (rec["status"], rec["count"]) == ("empty", 0)
    assert not rec.get("lastTrashDir") and not rec.get("lastOperationId")
    assert "restore" not in rec
    texts = _texts(panel.result())
    assert not any("仍可撤销" in text for text in texts), texts
    undo = _undo_button(panel.result())
    assert undo is not None and undo.disabled is True
    panel.restore_last()
    assert len(calls) == 5
    assert page.app.toasts[-1] == "本次没有可清理的临时文件，无需撤销"


def test_cleanup_empty_does_not_inherit_undone_persisted_last(tmp_path, monkeypatch):
    """持久化记录里 restore 成功与 last 并存（旧版/异常状态）时也不得复活。"""
    root = str(tmp_path / "期A")
    (tmp_path / "期A").mkdir()
    page = make_page(tmp_path / "期A")
    batch = root + "/.toolbox-trash/期A-" + OP
    page.app.store.set("issue_state", {root: {"cleanup": {
        "schema": 1, "root": root, "operationId": "", "status": "empty",
        "count": 0, "entryCount": 0, "entries": [], "kept": [],
        "failures": [], "warnings": [], "error": "", "trashDir": "",
        "startedAt": "2026-11-07 12:00:00", "finishedAt": "2026-11-07 12:00:01",
        "lastOperationId": OP, "lastTrashDir": batch, "lastCount": 1,
        "lastFinishedAt": "2026-11-07 11:00:02",
        "restore": {"status": "success", "count": 1, "failures": [],
                    "error": "", "at": "2026-11-07 12:00:02"},
    }}})
    calls = _install(monkeypatch, page, [
        (_payload(root, dryRun=True, status="empty"), 0),
    ])
    panel = _panel(page)

    panel.start()

    rec = panel.record()
    assert (rec["status"], rec["count"]) == ("empty", 0)
    assert not rec.get("lastTrashDir") and not rec.get("lastOperationId")
    assert not rec.get("lastCount") and not rec.get("lastFinishedAt")
    texts = _texts(panel.result())
    assert not any("仍可撤销" in text for text in texts), texts
    assert any("本次无候选。" in text
               for text in texts), texts
    undo = _undo_button(panel.result())
    assert undo is not None and undo.disabled is True

    panel.restore_last()
    assert len(calls) == 1
    assert page.app.toasts[-1] == "本次没有可清理的临时文件，无需撤销"


def _seed_success(page, root, batch, *, count=2, op=OP):
    page.app.store.set("issue_state", {root: {"cleanup": {
        "schema": 1, "root": root, "operationId": op, "status": "success",
        "count": count, "entryCount": count,
        "entries": [{"path": f"a{i}.aux", "action": "move"} for i in range(count)],
        "kept": [], "failures": [], "warnings": [], "error": "",
        "trashDir": batch,
        "startedAt": "2026-11-07 11:00:00", "finishedAt": "2026-11-07 11:00:02",
    }}})


def test_cleanup_restore_bad_result_is_not_marked_undone(tmp_path, monkeypatch):
    """R07：rc!=0 / ok!=true 时不得显示已撤销，也不得消耗批次或禁用按钮。"""
    root = str(tmp_path / "期A")
    (tmp_path / "期A").mkdir()
    batch = root + "/.toolbox-trash/期A-" + OP
    page = make_page(tmp_path / "期A")
    _seed_success(page, root, batch)
    calls = _install(monkeypatch, page, [
        (_restore_payload(root, batch, ok=False, status="success", count=0,
                          entries=[], failures=[{"path": "a.aux", "error": "manifest 坏了"}],
                          warnings=[], error="回收清单损坏"), 2),
        (_restore_payload(root, batch, count=2,
                          entries=[{"path": "a.aux", "action": "restore"}]), 0),
    ])
    panel = _panel(page)

    panel.restore_last()

    rec = panel.record()
    assert rec["restore"]["status"] == "failed"
    assert rec["status"] == "success" and rec["trashDir"] == batch
    texts = _texts(panel.result())
    assert any("撤销未完成" in text and "回收清单损坏" in text for text in texts), texts
    assert not any(text.startswith(("已撤销本次清理：", "已撤销上次清理：")) for text in texts), texts
    undo = _undo_button(panel.result())
    assert undo is not None and undo.disabled is False  # 旧批次仍保留，可重试

    panel.restore_last()  # 修好之后重试必须仍指向原批次并成功
    assert len(calls) == 2
    assert _args(calls[1]) == ["--folder", root, "--restore", batch, "--json"]
    assert panel.record()["restore"]["status"] == "success"
    assert _undo_button(panel.result()) is None


def test_cleanup_restore_preflight_failure_keeps_batch_retryable(tmp_path, monkeypatch):
    """R07：坏 manifest 的 preflight_failed 只报未执行，不能冒充已撤销。"""
    root = str(tmp_path / "期A")
    (tmp_path / "期A").mkdir()
    batch = root + "/.toolbox-trash/期A-" + OP
    page = make_page(tmp_path / "期A")
    _seed_success(page, root, batch)
    _install(monkeypatch, page, [
        (_restore_payload(root, batch, ok=False, status="preflight_failed", count=0,
                          entries=[], failures=[{"path": batch,
                                                 "error": "回收清单缺失或不是合法 JSON"}],
                          warnings=[], error="回收清单缺失或不是合法 JSON"), 2),
    ])
    panel = _panel(page)

    panel.restore_last()

    rec = panel.record()
    assert rec["restore"]["status"] == "preflight_failed"
    assert rec["restore"]["count"] == 0
    assert rec["restore"]["error"] == "回收清单缺失或不是合法 JSON"
    texts = _texts(panel.result())
    assert any("撤销未执行" in text and "批次未消耗" in text for text in texts), texts
    assert not any("已撤销本次清理" in text for text in texts), texts
    undo = _undo_button(panel.result())
    assert undo is not None and undo.disabled is False


def test_cleanup_restore_reports_skipped_paths_and_persists(tmp_path, monkeypatch):
    """R09：partial 必须显示 X 恢复/Y 未恢复和每条路径/原因，并持久化可重试。"""
    root = str(tmp_path / "期A")
    (tmp_path / "期A").mkdir()
    batch = root + "/.toolbox-trash/期A-" + OP
    page = make_page(tmp_path / "期A")
    _seed_success(page, root, batch)
    calls = _install(monkeypatch, page, [
        (_restore_payload(root, batch, ok=False, status="partial", count=1,
                          entries=[{"path": "a.aux", "action": "restore"}],
                          failures=[],
                          warnings=["Skip (已经存在，不覆盖): b.aux"],
                          skipped=[{"path": "b.aux", "reason": "目标已存在（不覆盖）"}]),
         2),
        (_restore_payload(root, batch, count=1, alreadyRestored=1,
                          entries=[{"path": "a.aux", "action": "restore"}]), 0),
    ])
    panel = _panel(page)

    panel.restore_last()

    rec = panel.record()
    assert rec["restore"]["status"] == "partial"
    assert rec["restore"]["count"] == 1
    assert rec["restore"]["skipped"] == [{"path": "b.aux", "reason": "目标已存在（不覆盖）"}]
    fresh = _panel(page)
    assert fresh.record()["restore"]["skipped"][0]["path"] == "b.aux"
    texts = _texts(panel.result())
    assert "已恢复 1 项；1 项未恢复。同名目标不会覆盖；请查看详情，处理后重试。" in texts
    assert any("b.aux" in text and "目标已存在" in text for text in texts), texts
    assert _undo_button(panel.result()).disabled is False

    panel.restore_last()  # 处理后重试：已恢复项 + 之前冲突项都收口
    assert len(calls) == 2
    assert panel.record()["restore"]["status"] == "success"
    assert any("此前已恢复" in text for text in _texts(panel.result()))


def test_cleanup_restore_counts_skipped_and_failures_together(tmp_path, monkeypatch):
    """R09：skipped 与 failures 同时存在时，未恢复总数不能只算 skipped。"""
    root = str(tmp_path / "期A")
    (tmp_path / "期A").mkdir()
    batch = root + "/.toolbox-trash/期A-" + OP
    page = make_page(tmp_path / "期A")
    _seed_success(page, root, batch)
    _install(monkeypatch, page, [
        (_restore_payload(root, batch, ok=False, status="partial", count=2,
                          entries=[{"path": "a.aux", "action": "restore"},
                                   {"path": "d.aux", "action": "restore"}],
                          skipped=[{"path": "b.aux", "reason": "目标已存在（不覆盖）"}],
                          failures=[{"path": "c.aux", "error": "Permission denied"}]),
         2),
    ])
    panel = _panel(page)

    panel.restore_last()

    rec = panel.record()
    assert len(rec["restore"]["unrestored"]) == 2
    texts = _texts(panel.result())
    assert "已恢复 2 项；2 项未恢复。同名目标不会覆盖；请查看详情，处理后重试。" in texts
    assert rec["restore"]["error"] == "部分条目未恢复。同名目标不会覆盖；请查看详情，处理后重试。"
    assert any("b.aux" in text for text in texts), texts
    assert any("c.aux" in text for text in texts), texts
    assert any("c.aux" in text and "Permission denied" in text for text in texts), texts
    assert any("2 项未恢复" in toast for toast in page.app.toasts), page.app.toasts


def test_cleanup_details_show_all_rows_and_copy_all(tmp_path, monkeypatch):
    """R10：明细不截断末项，复制按钮能拿到全部回收/保留/失败条目。"""
    root = str(tmp_path / "期A")
    (tmp_path / "期A").mkdir()
    batch = root + "/.toolbox-trash/期A-" + OP
    page = make_page(tmp_path / "期A")
    panel = _panel(page)
    rec = {
        "schema": 1, "root": root, "operationId": OP, "status": "success",
        "count": 301, "entryCount": 301,
        "entries": [{"path": f"file-{i:03}.aux", "action": "move"} for i in range(301)],
        "kept": [{"path": f"keep-{i:03}.out", "reason": "custom"} for i in range(101)],
        "failures": [{"path": f"fail-{i:03}.aux", "error": "I/O"} for i in range(101)],
        "warnings": [], "error": "", "trashDir": batch,
        "startedAt": "2026-11-07 11:00:00", "finishedAt": "2026-11-07 11:00:02",
    }
    panel._save(rec, root)
    shown: list = []
    page.page.show_dialog = lambda dialog: shown.append(dialog)
    page.page.pop_dialog = lambda: None
    C._open_dialogs.clear()

    panel.details_dialog()

    dialog = shown[0]
    texts = [str(ctl.value or "") for ctl in _walk(dialog.content)
             if isinstance(ctl, ft.Text)]
    assert any("file-300.aux" in text for text in texts), "301 条回收的最后一条必须可达"
    assert any("keep-100.out" in text for text in texts), "101 条保留的最后一条必须可达"
    assert any("fail-100.aux" in text for text in texts), "101 条失败的最后一条必须可达"
    assert not any("未显示" in text for text in texts)

    copied: list[str] = []
    page.app.copy_text = copied.append
    copy_all = [action for action in dialog.actions
                if isinstance(action, ft.TextButton) and "复制全部明细" in str(action.content)]
    assert copy_all, [str(action.content) for action in dialog.actions]
    copy_all[0].on_click(None)
    assert copied and "file-300.aux" in copied[0]
    assert "keep-100.out" in copied[0] and "fail-100.aux" in copied[0]
    C._open_dialogs.clear()


def test_cleanup_cancel_without_json_never_claims_old_batch(tmp_path, monkeypatch):
    """R11：扫描期取消且无本次 JSON 时，不能按 mtime 认领回收区里的旧批次。"""
    root = str(tmp_path / "期A")
    (tmp_path / "期A").mkdir()
    batch = root + "/.toolbox-trash/期A-" + OP
    (tmp_path / "期A" / ".toolbox-trash" / ("期A-" + OP)).mkdir(parents=True)
    page = make_page(tmp_path / "期A")
    _seed_success(page, root, batch)
    calls = _install(monkeypatch, page, [(None, "cancel")])
    panel = _panel(page)

    panel.start()

    assert len(calls) == 1
    rec = panel.record()
    assert (rec["status"], rec["count"], rec["trashDir"], rec["operationId"]) == (
        "cancelled", 0, "", "")
    assert rec["entries"] == [] and rec["entryCount"] == 0
    assert rec["lastTrashDir"] == batch and rec["lastOperationId"] == OP
    texts = _texts(panel.result())
    assert any("扫描已停止；未移动文件。" in text for text in texts), texts
    assert any("上次清理可撤销。" in text for text in texts), texts
    undo = _undo_button(panel.result())
    assert undo is not None and undo.disabled is False
    assert "上次" in str(undo.content)


def test_cleanup_late_result_writes_original_root_only(tmp_path, monkeypatch):
    """R12：整期串行跑完后切期，A 期结果只能写 A，不能污染 B。"""
    root_a = tmp_path / "期A"
    root_b = tmp_path / "期B"
    root_a.mkdir(); root_b.mkdir()
    page = make_page(root_a, report=False)
    panel = _panel(page)
    batch = str(root_a / ".toolbox-trash" / ("期A-" + OP))

    async def fake_run_call(call, *, on_line=None, on_proc=None, notes="", **kwargs):
        argv = call.argv
        called = argv[argv.index("--folder") + 1]
        # 受控晚回调：子进程返回前页面已经切到 B 并 reset。
        page.set_field("issue_dir", str(root_b))
        panel.reset()
        if on_line is not None:
            on_line(json.dumps(_payload(
                called, status="success", count=1, entryCount=1,
                operationId="actual-A", trashDir=batch,
                entries=[{"path": "a.aux", "action": "move"}]),
                ensure_ascii=False))
        return 0

    monkeypatch.setattr(EB, "run_call", fake_run_call)

    ASM.run_step(page, "cleantemp")

    assert panel.record(str(root_a))["operationId"] == "actual-A"
    assert panel.record(str(root_a))["root"] == str(root_a)
    assert panel.record(str(root_b)) == {}
    assert panel.record() == {}
    assert set(page.app.store.get("issue_state", {})) == {str(root_a)}


def test_cleanup_runall_rejects_mismatched_artifact_root(tmp_path):
    """R12：payload root 与批次路径反推的 root 矛盾时拒绝写入。"""
    root_a = tmp_path / "期A"
    root_b = tmp_path / "期B"
    root_a.mkdir(); root_b.mkdir()
    page = make_page(root_a, report=False)
    panel = _panel(page)
    batch = str(root_a / ".toolbox-trash" / ("期A-" + OP))

    panel.absorb_result([json.dumps(_payload(str(root_b), status="success",
                                              operationId="from-B", count=1,
                                              trashDir=batch))],
                        code=0, cancelled=False, artifact=batch)

    assert panel.record(str(root_a)) == {}
    assert panel.record(str(root_b)) == {}
    assert any(event == "cleanup_rejected" for event, _fields in page.app.marks)



def test_workspace_selection_is_inline_and_binds_execution(tmp_path, monkeypatch):
    root = str(tmp_path)
    page = make_page(tmp_path)
    candidate = {"path": ".toolbox-tmp", "type": "dir", "kind": "tmp-workspace",
                 "reason": "可整体回收", "fileCount": 2, "directoryCount": 1}
    unselected = {"path": "独立 文件.aux", "kind": "aux",
                  "reason": "编译辅助文件（可重新编译生成）"}
    kept = [{"path": "article/.aiw", "kind": "ai-pending", "reason": "待应用"}]
    calls = _install(monkeypatch, page, [
        (_payload(root, dryRun=True, count=2, entryCount=2,
                  entries=[candidate, unselected],
                  kept=kept, previewId="engine-preview"), 0),
        (_payload(root, count=1, entryCount=1, entries=[candidate],
                  unselected=[unselected], kept=kept,
                  operationId=OP, trashDir=root + "/.toolbox-trash/" + OP), 0),
    ])
    panel = CLEANUP.CleanupPanel(page)
    page._cleanup = panel
    _drive_selection(panel, [".toolbox-tmp"])
    panel.start()

    texts = panel._selection_preview_texts
    assert len(calls) == 2
    assert any(".toolbox-tmp" in text and "2 个文件" in text and "1 个子目录" in text
               for text in texts), texts
    assert any("article/.aiw" in text and "待应用" in text for text in texts)
    assert any("独立 文件.aux" in text for text in _texts(panel.result()))
    assert panel.phase == ""
    assert _args(calls[1])[-3:] == ["--expect-preview", "engine-preview",
                                    "--selection-stdin"]
    assert json.loads(calls[1].stdin_text) == {"selected": [".toolbox-tmp"]}
    assert panel.record()["entries"][0]["type"] == "dir"
    assert panel.record()["unselected"][0]["path"] == "独立 文件.aux"


def test_cleanup_empty_selection_cancels_without_batch(tmp_path, monkeypatch):
    root = str(tmp_path)
    page = make_page(tmp_path)
    calls = _install(monkeypatch, page, [
        (_payload(root, dryRun=True, count=1, entries=[{"path": "a.aux"}]), 0),
    ])
    panel = CLEANUP.CleanupPanel(page)
    page._cleanup = panel
    _drive_selection(panel, [])

    panel.start()

    assert len(calls) == 1
    assert panel.record() == {}
    assert panel.phase == ""


@pytest.mark.parametrize("selection,event_value,expected", [
    (set(), True, {"a.aux", "b.log"}),
    ({"a.aux"}, None, {"a.aux", "b.log"}),
    ({"a.aux"}, True, {"a.aux", "b.log"}),
    ({"a.aux"}, False, {"a.aux", "b.log"}),
    ({"a.aux", "b.log"}, False, set()),
    ({"a.aux", "b.log"}, None, set()),
])
def test_cleanup_select_all_toggles_from_current_selection(
        tmp_path, selection, event_value, expected):
    page = make_page(tmp_path)
    panel = CLEANUP.CleanupPanel(page)
    entries = [{"path": "a.aux"}, {"path": "b.log"}]
    state = {"root": panel.root, "token": panel._token, "previewId": "preview",
             "entries": entries, "kept": [], "selected": set(selection)}
    panel._selection = state
    panel._phase = "preview"
    panel._phase_root = panel.root
    controls = panel._selection_controls(state)
    checkbox = next(ctl for ctl in _walk(ft.Column(controls=controls))
                    if isinstance(ctl, ft.Checkbox)
                    and ctl.label == "全选本次候选")

    checkbox.value = event_value
    checkbox.on_change(SimpleNamespace(control=checkbox))

    assert state["selected"] == expected


def test_cleanup_checkbox_updates_mounted_candidate_list(tmp_path):
    panel = CLEANUP.CleanupPanel(make_page(tmp_path))
    filename = "末尾 文件名.aux"
    path = "/".join(["很长的中文目录" * 5] * 4 + [filename])
    state = {"root": panel.root, "token": panel._token, "previewId": "preview",
             "entries": ([{"path": f"fixture{i}.aux"} for i in range(39)]
                         + [{"path": path, "kind": "aux"}]),
             "kept": [], "selected": set()}
    panel._selection = state
    panel._phase = "preview"
    panel._phase_root = panel.root
    result = panel.result()
    scroller = result.controls[-1]
    scrollbar = scroller.scroll

    def check_candidate(candidate, *, selected):
        assert isinstance(candidate, ft.Checkbox)
        assert candidate.value is selected
        label = candidate.label
        assert isinstance(label, ft.Text)
        assert label.value == f"[编译辅助文件] {path}"
        assert label.max_lines == 1
        assert label.overflow == ft.TextOverflow.ELLIPSIS
        assert isinstance(label.tooltip, ft.Tooltip)
        assert label.tooltip.message == path
        assert label.tooltip.trigger_mode == ft.TooltipTriggerMode.MANUAL

    checkbox = scroller.controls[-3]
    check_candidate(checkbox, selected=False)
    checkbox.value = True
    checkbox.on_change(SimpleNamespace(control=checkbox))

    assert state["selected"] == {path}
    assert panel.result() is result
    assert result.controls[-1] is scroller
    assert scroller.scroll is scrollbar
    assert scroller.controls[0].value is None
    check_candidate(scroller.controls[-3], selected=True)

    panel._refresh_result()
    refreshed = panel.result().controls[-1]
    check_candidate(refreshed.controls[-3], selected=True)
    checkbox = refreshed.controls[-3]
    checkbox.value = False
    checkbox.on_change(SimpleNamespace(control=checkbox))
    assert state["selected"] == set()
    check_candidate(refreshed.controls[-3], selected=False)


def test_cleanup_protected_rows_default_collapsed_and_preserve_selection(tmp_path):
    panel = CLEANUP.CleanupPanel(make_page(tmp_path))
    state = {"root": panel.root, "token": panel._token, "previewId": "preview",
             "entries": [{"path": "keepable.aux"}], "kept": [
                 {"path": "nested/protected.tex", "reason": "被成品引用"}],
             "selected": {"keepable.aux"}}
    panel._selection = state
    panel._phase = "preview"
    panel._phase_root = panel.root

    controls = panel._selection_controls(state)
    initial_text = _texts(ft.Column(controls=controls))
    assert "受保护" in initial_text
    assert "1" in initial_text
    body = next(control for control in _walk(ft.Column(controls=controls))
                if isinstance(control, ft.Container) and control.visible is False)
    assert body.visible is False
    assert state["selected"] == {"keepable.aux"}

    expand = next(control for control in _walk(ft.Column(controls=controls))
                  if isinstance(control, ft.IconButton) and control.tooltip == "展开受保护")
    expand.on_click(None)
    assert body.visible is True
    expanded_text = _texts(ft.Column(controls=controls))
    assert any("nested/protected.tex" in text and "被成品引用" in text
               for text in expanded_text)
    assert state["selected"] == {"keepable.aux"}

    refreshed = _texts(ft.Column(controls=panel._selection_controls(state)))
    assert any("nested/protected.tex" in text for text in refreshed)
