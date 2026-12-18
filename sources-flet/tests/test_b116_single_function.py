"""批 116 SINGLE-FN：单篇稿件页功能补强（F1 P0-1 及结果动作）。

锁五组契约（全部离线：不建窗口、不跑真引擎）：
1. `EB.convert_call(dry_run=...)` 只按需追加 `--dry-run`（引擎 convert_stage.py:1291）。
2. D1：单篇页不再提供「只预演（不写入）」选项，argv 也永不追加 `--dry-run`；
   桥接层/引擎侧预演能力保留，由调用方显式传参（测试 3/4 直接构造这样的 call）。
3. 预演 rc=0：文案「预演完成（只读：未建产物目录、未写产物）」、ok、artifact 清空、
   不写最近记录、目录动作行隐藏。
4. 真实转换成功：结果卡下方「打开产物目录」行出现，点击打开 artifact 的 dirname；
   没有 artifact 时整行隐藏（切步骤也隐藏）。
5. exit1（proofcheck / convert）一律 warn，proofcheck 文案指向报告。
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import flet as ft
import pytest

from services import engine_bridge as EB
from ui import pages as P

from test_b114_polish import _FakeApp, _walk

DRY_TEXT = "预演完成（只读：未建产物目录、未写产物）"


class _App(_FakeApp):
    """在 b114 的构建型假壳上补运行钩子（_run 需要，不启 GUI）。"""

    def __init__(self) -> None:
        super().__init__()
        self.last_line = ""
        self.cancel_requested = False
        self.notes_repo = ""
        self.begun: list = []
        self.finished: list = []
        self.recorded: list[str] = []
        self.proc = None

    # b114 的 set_option 是空实现；这里落到 store，才能验「tile → 选项」。
    def set_option(self, key: str, value) -> None:
        self.store.set(f"options.{key}", value)

    def begin_run(self, call) -> None:
        self.running = True
        self.cancel_requested = False
        self.last_line = ""
        self.begun.append(call)

    def finish_run(self, call, code) -> None:
        self.running = False
        self.finished.append((call, code))

    def track_proc(self, proc) -> None:
        self.proc = proc

    def record_line(self, line) -> None:
        self.recorded.append(line)

    def copy_text(self, value) -> None:  # ResultBanner 的 on_copy 回调需要
        pass

    def open_path(self, value) -> None:
        pass


def _make_page(tmp_path, app=None):
    page = P.SinglePage(app or _App())
    root = page.build()
    source = tmp_path / "src.docx"
    source.write_bytes(b"PK\x03\x04stub")
    page.set_field("single_source", str(source))
    page.set_field("single_out", str(tmp_path / "out"))
    return page, root


def _install_run(monkeypatch, page, code, last_line="", receipt=None):
    """桩掉 EB.run_call；可模拟本轮结构化回执，不依赖旧末行猜路径。"""
    calls: list[EB.EngineCall] = []
    if receipt:
        page.app.set_option("convert_compile", False)

    async def fake_run_call(call, *, on_line=None, on_proc=None, api=None,
                            notes="", stdin_text=None, **kwargs):
        calls.append(call)
        page.app.last_line = last_line
        if receipt and call.receipt_token:
            on_line(f"SLCN-CONVERT/{call.receipt_token} " + json.dumps(receipt))
        return code

    monkeypatch.setattr(EB, "run_call", fake_run_call)
    return calls


def _option_labels(page) -> list[str]:
    """单篇处理选项卡上的全部文案（D1 后应为 4 张卡，无「只预演」）。"""
    labels: list[str] = []
    for ctl in page._option_tiles({}).controls:
        for c in _walk(ctl):
            if isinstance(c, ft.Text) and c.value:
                labels.append(str(c.value))
    return labels


# ── 1. argv 拼装 ─────────────────────────────────────────────────────────
def test_convert_call_dry_run_flag_only_when_requested():
    plain = EB.convert_call(source="/tmp/a.docx", out="/tmp/out")
    assert plain.entry == "convert.py"
    assert "--dry-run" not in plain.argv
    dry = EB.convert_call(source="/tmp/a.docx", out="/tmp/out", dry_run=True)
    assert dry.argv.count("--dry-run") == 1
    # 与 --compile 共存：都由引擎按顺序消费（引擎在生成前返回，不会真编译）。
    both = EB.convert_call(source="/tmp/a.docx", out="/tmp/out",
                           compile_pdf=True, dry_run=True)
    assert "--compile" in both.argv and "--dry-run" in both.argv


# ── 2. D1：单篇页没有「只预演」开关，argv 不会被注入 --dry-run ────────────
def test_dry_run_option_is_gone_from_single_page(tmp_path):
    page, _root = _make_page(tmp_path)
    labels = _option_labels(page)
    assert not any("只预演" in value for value in labels), labels
    assert len([value for value in labels
                if value in ("编译 PDF", "清理临时文件", "导出原稿 PDF", "强制覆盖")]) == 4
    app = page.app
    assert app.store.get("options.convert_dry_run") is None
    assert "--dry-run" not in page._build_call().argv


def test_dry_run_default_off_keeps_argv_unchanged(tmp_path):
    page, _root = _make_page(tmp_path)
    call = page._build_call()
    assert "--dry-run" not in call.argv


# ── 3. 预演结果语义（只读）───────────────────────────────────────────────
def test_dry_run_result_is_readonly_and_clears_artifact(tmp_path, monkeypatch):
    """D1 只删了 GUI 开关；显式带 --dry-run 的 call 仍走只读结果分支。"""
    page, _root = _make_page(tmp_path)
    call = EB.convert_call(**page._convert_kwargs(""), dry_run=True)
    assert "--dry-run" in call.argv

    # 即使磁盘上真有一个看起来像产物的路径，预演也不得把它当产物。
    artifact = tmp_path / "out" / "sample" / "sample.tex"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("stub", encoding="utf-8")
    _install_run(monkeypatch, page, 0, str(artifact))

    asyncio.run(page._run(call))

    assert page._result.title.value == DRY_TEXT
    assert page._result.icon.color == page.t.palette.success  # level=ok
    assert page._result.detail.value == ""
    assert page._result.open_btn.visible is False
    assert page._artifact_row.visible is False
    assert page.app.store.get("recent.single_out") is None


def test_dry_run_metadata_preview_keeps_preview_text(tmp_path, monkeypatch):
    """预演 + 元数据预览同时跑：预览文案优先，不出现两套「只读」文案打架。"""
    page, _root = _make_page(tmp_path)
    preview = tmp_path / "preview.json"
    preview.write_text('{"title": "测试稿"}', encoding="utf-8")
    seen: list = []

    class _Panel:
        def show_preview(self, payload):
            seen.append(payload)

    # 先拼 argv（此时不挂人工元数据面板），再挂预览面板供 _show_metadata_preview。
    call = EB.convert_call(**page._convert_kwargs(str(preview)), dry_run=True)
    assert "--dry-run" in call.argv and "--metadata-preview-out" in call.argv
    page._meta_panel = _Panel()
    _install_run(monkeypatch, page, 0)

    asyncio.run(page._run(call, None, str(preview)))

    assert seen == [{"title": "测试稿"}]
    assert page._result.title.value == "元数据预览完成（只读：未建产物目录、未写产物）"
    assert page._result.icon.color == page.t.palette.text_muted  # level=info
    assert page._result.open_btn.visible is False


# ── 4. 产物动作行 ────────────────────────────────────────────────────────
def test_artifact_row_hidden_without_artifact(tmp_path):
    page, _root = _make_page(tmp_path)
    assert page._artifact_row.visible is False
    button = page._artifact_row.controls[0]
    assert isinstance(button, ft.OutlinedButton)
    assert str(button.content) == "打开产物目录"


def test_successful_convert_shows_dir_action_and_opens_dirname(tmp_path, monkeypatch):
    page, _root = _make_page(tmp_path)
    artifact = tmp_path / "out" / "sample" / "sample.tex"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("stub", encoding="utf-8")
    _install_run(monkeypatch, page, 0, receipt={
        "stage": "generated", "compiled": False, "directory": str(artifact.parent), "tex": str(artifact),
        "pdf": "", "repaired": False, "unrecognized": [], "warnings": 0, "fixes": 1,
    })

    asyncio.run(page._run(page._build_call()))

    assert "规则命中 1 项" in page._result.detail.value
    assert page._result.artifact == str(artifact.parent)
    assert page._result.copy_btn.visible and page._open_tex.visible and not page._open_pdf.visible
    assert page._artifact_row.visible is True
    assert page.app.store.get("recent.initial_dir") == str(artifact.parent)

    opened: list[str] = []

    def fake_open(path):
        opened.append(path)
        return True, ""

    monkeypatch.setattr(EB, "open_path", fake_open)
    page._on_open_artifact_dir()
    assert opened == [str(artifact.parent)]


def test_dir_action_opens_product_directory_itself(tmp_path, monkeypatch):
    """真实引擎的末行是产物目录（out/<作者>），直接打开该目录。"""
    page, _root = _make_page(tmp_path)
    product_dir = tmp_path / "out" / "Jingru_Kou"
    product_dir.mkdir(parents=True)
    tex = product_dir / "Jingru_Kou.tex"
    tex.write_text("stub", encoding="utf-8")
    _install_run(monkeypatch, page, 0, receipt={
        "stage": "generated", "compiled": False, "directory": str(product_dir), "tex": str(tex),
        "pdf": "", "repaired": False, "unrecognized": [], "warnings": 0, "fixes": 0,
    })
    asyncio.run(page._run(page._build_call()))

    assert page._result.artifact == str(product_dir)
    assert page._artifact_row.visible is True
    opened: list[str] = []
    monkeypatch.setattr(EB, "open_path", lambda path: (opened.append(path) or (True, "")))
    page._on_open_artifact_dir()
    assert opened == [str(product_dir)]


def test_artifact_row_survives_legacy_redirect(tmp_path, monkeypatch):
    page, _root = _make_page(tmp_path)
    artifact = tmp_path / "out" / "A" / "A.tex"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("stub", encoding="utf-8")
    _install_run(monkeypatch, page, 0, receipt={
        "stage": "generated", "compiled": False, "directory": str(artifact.parent), "tex": str(artifact),
        "pdf": "", "repaired": False, "unrecognized": [], "warnings": 0, "fixes": 0,
    })
    asyncio.run(page._run(page._build_call()))
    assert page._artifact_row.visible is True

    page.activate("proofcheck")
    assert page._artifact_row.visible is True  # legacy one校 route only redirects; result stays available


def test_open_dir_without_artifact_is_noop(tmp_path, monkeypatch):
    page, _root = _make_page(tmp_path)
    opened: list[str] = []
    monkeypatch.setattr(EB, "open_path", lambda path: (opened.append(path) or (True, "")))
    page._on_open_artifact_dir()
    assert opened == []


# ── 5. exit1 = warn（黄），旧 CLI 结果文案保持兼容 ─────────────────────
def test_exit1_is_warn_for_proofcheck_and_convert():
    assert EB.result_level("proofcheck.py", 1) == "warn"
    assert EB.result_level("convert.py", 1) == "warn"
    text = EB.result_text("proofcheck.py", 1)
    assert "有需要核对的条目" in text
    assert "报告" in text
    assert "命中" in text  # 既有 test_engine_bridge 的锚字，保留


def test_convert_exit1_banner_is_warn(tmp_path, monkeypatch):
    page, _root = _make_page(tmp_path)
    _install_run(monkeypatch, page, 1)
    asyncio.run(page._run(page._build_call()))
    assert page._result.icon.color == page.t.palette.warn
    assert "退出码 1" in page._result.title.value
    assert page._artifact_row.visible is False


def test_book_text_in_receipt_is_parsed_before_log_redaction(tmp_path, monkeypatch):
    from test_b402_single_naming import edit_book

    page, _ = _make_page(tmp_path)
    page._on_article_type('bookreview', '书评')
    edit_book(page, 'stage')

    async def run(call, *, on_line, **kwargs):
        on_line(f'SLCN-CONVERT/{call.receipt_token} ' + json.dumps({'stage': 'name'}))
        on_line('Synthetic diagnostic: stage')
        return 2

    monkeypatch.setattr(EB, 'run_call', run)
    asyncio.run(page._run(page._build_call()))
    assert page._result.title.value == '请补填或更正输出名称'
    assert page.app.recorded == ['Synthetic diagnostic: [已隐藏]']


@pytest.mark.parametrize('book', ['missing', 'source', 'manual'])
def test_synthetic_bookreview_preview_then_formal_conversion(tmp_path, monkeypatch, book):
    """真实 CLI；只用临时合成源，缺书目可预览，正式拒绝交由 Engine。"""
    import sys
    from pathlib import Path
    from test_b402_single_naming import build, edit_book

    engine = Path(__file__).resolve().parents[2] / 'Engine'
    monkeypatch.setattr(EB, 'base_cmd', lambda entry: [sys.executable, '-B', str(engine / entry)])
    empty = tmp_path / 'empty'
    empty.mkdir()
    settings = tmp_path / 'isolated' / 'ui.json'
    settings.parent.mkdir()
    settings.write_text('{}', encoding='utf-8')
    for name in ('SLCN_MANUSCRIPTS', 'SLCN_NOTES'):
        monkeypatch.setenv(name, str(empty))
    monkeypatch.setenv('P2_SETTINGS', str(settings))
    source_dir = tmp_path / 'input'
    source_dir.mkdir()
    source = source_dir / 'review.tex'
    source_book = r'Example, \emph{Synthetic Book}, Press, 2026.'
    source.write_text(
        '\\documentclass{article}\n\\title{Synthetic Review}\n\\author{Alice Example}\n'
        + (r'\newcommand{\reviewbooktitle}{' + source_book + '}\n' if book == 'source' else '')
        + '\\begin{document}\nSynthetic review body.\n\\end{document}\n', encoding='utf-8')
    before = source.read_bytes()
    page = build(source=str(source), convert_article_type='bookreview', convert_lang='en')
    page.set_field('single_out', str(tmp_path / 'out'))
    page.app.set_option('convert_compile', False)
    manual = 'Example, A & B.\nCity: Example Press, 2026. 200 pp.'
    if book == 'manual':
        edit_book(page, manual)
    preview = tmp_path / 'preview.json'
    call = page._build_call(str(preview))
    call.explicit_api_only = True
    asyncio.run(page._run(call, None, str(preview)))
    assert page.app.finished[-1][1] == 0
    assert page._meta_panel._payload['article_type'] == 'bookreview'
    assert not preview.exists() and not (tmp_path / 'out').exists()
    if book == 'missing':
        assert any('所评书籍信息' in hint for hint in page._meta_panel._payload['warnings'])
    elif book == 'manual':
        assert page._review_book_field.value == manual
    else:
        assert 'Synthetic Book' in page._review_book_field.value
    call = page._build_call()
    call.explicit_api_only = True
    if book != 'manual':
        assert '--review-book-title' not in call.argv
    asyncio.run(page._run(call))
    assert source.read_bytes() == before
    assert page.app.finished[-1][1] == (2 if book == 'missing' else 0)
    if book == 'missing':
        assert not page._artifact and not (tmp_path / 'out').exists()
        assert '所评书籍信息' in page._result.detail.value
    else:
        tex = next(Path(page._artifact).glob('*.tex'))
        generated = tex.read_text(encoding='utf-8')
        assert source_book in generated if book == 'source' else r'A \& B' in generated
