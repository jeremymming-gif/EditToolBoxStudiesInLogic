"""Build the ten settings detail views from existing settings controls."""
from __future__ import annotations

import flet as ft

from services import update_check as UC
from ui import ai_panel as AIP
from ui import components as C
from ui.bib_prefs import LOOKUP_HINT
from ui import settings_shell as SHELL
from ui.ia_map import route_labels, stats as ia_stats, view_label


def _titled_column(control: ft.Control):
    if isinstance(control, ft.Container) and isinstance(control.content, ft.Column):
        column = control.content
    elif isinstance(control, ft.Column):
        column = control
    else:
        return None, None
    if column.controls:
        head = column.controls[0]
        if (isinstance(head, ft.Row) and head.controls
                and isinstance(head.controls[0], ft.Text)):
            return column, head
    return None, None


def _row_note(head: ft.Row, title: str) -> str | None:
    for item in head.controls[1:]:
        if isinstance(item, ft.Text) and item.value and str(item.value) != title:
            return str(item.value)
    return None


def flat(page, control: ft.Control, title: str) -> ft.Control:
    t = page.t
    column, head = _titled_column(control)
    if column is None:
        return control
    if head is None or str(head.controls[0].value) != title:
        return column
    note = _row_note(head, title)
    column.controls = [C.section_label(title, t, note=note), *column.controls[1:]]
    return column


def _block(page, label: str, *controls, note: str | None = None) -> ft.Column:
    t = page.t
    return ft.Column(spacing=t.sp("1"), controls=[
        C.section_label(label, t, note=note),
        C.hairline(t),
        *controls,
    ])


def _appearance(page) -> ft.Control:
    t = page.t
    return _block(page, "外观",
        C.block(
            ft.Row(spacing=t.sp("2"), vertical_alignment=ft.CrossAxisAlignment.CENTER,
                   controls=[
                C.text("深色模式", t, "body"),
                ft.Container(expand=True),
                C.switch(t, value=page.app.t.is_dark,
                         on_change=page.app.on_theme_switch),
            ]),
            ft.Row(spacing=t.sp("2"), vertical_alignment=ft.CrossAxisAlignment.CENTER,
                   controls=[
                C.text("界面缩放", t, "body"),
                ft.Slider(**page._zoom_slider_spec(t), active_color=t.palette.accent,
                          expand=True, on_change=page._zoom_changed),
                C.text(f"{page.app.effective_zoom:.2f}×（上限 {page.app.max_zoom:.2f}×）",
                       t, "small", t.palette.text_muted, "medium"),
            ]),
            SHELL.button_palette_row(page),
            C.text(f"屏幕工作区钳制：本屏最大 {page.app.max_zoom:.2f}×；"
                   "更大缩放会被限制，窗口不会越界。",
                   t, "caption", t.palette.text_faint),
            t=t, gap="2",
        ),
    )


def _engine(page) -> ft.Control:
    t = page.t
    page._engine_status_note = page._engine_note()
    envcheck = flat(page, SHELL.envcheck_card(page), "环境检查")
    return _block(page, "引擎与环境", page._engine_status_note, envcheck,
                  note="状态行和环境检查均为只读信息")


def _paths(page) -> ft.Control:
    t = page.t
    return _block(page, "路径",
        C.text("引擎目录留空 = 自动定位", t, "caption", t.palette.text_faint),
        page._path_field("engine_override", "引擎目录（可空）", kind="dir"),
        page._path_field("notes_repo", "私有笔记仓（可空）", kind="dir",
                         hint="笔记仓根目录（含 cases/）",
                         note="填笔记仓根目录（里面要有 cases/），不要填它下面的 bib_db/。"),
    )


def _diagnostics(page) -> ft.Control:
    return ft.Column(spacing=page.t.sp("2"), controls=[
        flat(page, SHELL.logs_card(page), "日志"),
        flat(page, SHELL.diagnostics_card(page), "诊断包"),
    ])


def _advanced(page) -> ft.Control:
    t = page.t
    about_version = C.kv_row(t, "应用版本", page.app.app_version, mono=True)
    page._about_version = about_version.value_ctl
    update_state = C.kv_row(
        t, "检查更新", "已开启" if UC.enabled_in(page.app.store, True) else "已关闭")
    page._update_check_state = update_state.value_ctl

    def _set_update_check(e) -> None:
        """开关：写 `options.update_check` 并就地刷新状态行（下次启动才生效检查）。"""
        value = bool(getattr(getattr(e, "control", None), "value", True))
        update_state.value_ctl.value = "已开启" if value else "已关闭"
        try:
            page.app.set_option(UC.OPTION_KEY, value)
        except Exception as exc:  # noqa: BLE001 写设置失败只记 mark，不弹栈
            page.app.mark("update_check_toggle_error", error=f"{type(exc).__name__}: {exc}")

    page._update_check_switch = C.switch(
        t, value=UC.enabled_in(page.app.store, True), on_change=_set_update_check)
    update_line = ft.Row(
        spacing=t.sp("1"),
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[C.text("启动时检查新版本", t, "caption", t.palette.text_muted),
                  page._update_check_switch],
    )

    # 手动检查：状态行与按钮一起放；点击立即显示「检查中…」，结果经 mark 回写。
    page._update_check_status_text = getattr(page, "_update_check_status_text", "—")
    status_text = C.text(page._update_check_status_text, t, "caption",
                         t.palette.text_muted)
    page._update_check_status = status_text

    def _manual_check(e=None) -> None:
        show = getattr(page, "show_update_check_status", None)
        if callable(show):
            show("检查中…")
        else:
            page._update_check_status_text = "检查中…"
            status_text.value = "检查中…"
        try:
            page.app.start_update_check(manual=True)
        except Exception as exc:  # noqa: BLE001 起点失败只显示失败，不弹栈
            if callable(show):
                show("检查失败")
            else:
                page._update_check_status_text = "检查失败"
                status_text.value = "检查失败"
            try:
                page.app.mark("update_check_start_error",
                              error=f"{type(exc).__name__}: {exc}", manual=True)
            except Exception:  # noqa: BLE001
                pass

    page._update_check_button = C.secondary_button(
        "检查更新", _manual_check, t, icon="REFRESH")
    manual_check_line = ft.Row(
        spacing=t.sp("1"),
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[page._update_check_button, status_text],
    )

    # 自动安装：默认值由平台决定（macOS 开 / Windows 关），写 options.update_auto_install。
    auto_enabled = UC.auto_install_enabled(page.app.store)

    def _set_auto_install(e) -> None:
        value = bool(getattr(getattr(e, "control", None), "value", auto_enabled))
        try:
            page.app.set_option(UC.AUTO_INSTALL_OPTION_KEY, value)
        except Exception as exc:  # noqa: BLE001 写设置失败只记 mark，不弹栈
            page.app.mark("update_auto_install_toggle_error",
                          error=f"{type(exc).__name__}: {exc}")

    page._update_auto_switch = C.switch(
        t, value=auto_enabled, on_change=_set_auto_install)
    auto_line = ft.Row(
        spacing=t.sp("1"),
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[C.text("自动下载并安装更新", t, "caption", t.palette.text_muted),
                  page._update_auto_switch],
    )
    auto_caption = C.text(
        "macOS 默认开启；Windows 默认关闭；下载后需经确认才会安装，校验不通过不会替换应用。",
        t, "caption", t.palette.text_faint)

    about_rows = [
        ("Flet / Python", f"{page.app.flet_version} · {page.app.python_version}"),
        ("窗口 / DPI", f"{page.app.window_w}×{page.app.window_h} @ {page.app.dpi} "
                        f"({page.app.dpi / 96:.0%})"),
        ("IA", f"{ia_stats()['legacy_pages']} 个旧页 → "
                f"{ia_stats()['new_pages']} 页 + 子流程"),
        ("许可", "专有软件 · © 2026 Jeremymming（第三方许可见 THIRD_PARTY.md）"),
    ]
    about = _block(page, "关于", about_version, update_state, update_line,
                   manual_check_line, auto_line, auto_caption,
                   *[C.kv_row(t, label, value) for label, value in about_rows])
    return ft.Column(spacing=t.sp("2"), controls=[
        flat(page, SHELL.advanced_card(page), "高级"),
        about,
    ])


def _window(page) -> ft.Control:
    return flat(page, SHELL.tray_card(page), "窗口与托盘")


def _language(page) -> ft.Control:
    t = page.t
    return _block(page, "语言与地区",
        C.kv_row(t, "界面语言", "简体中文"),
        C.kv_row(t, "排序区域", "使用系统区域设置"),
    )


def _ai(page) -> ft.Control:
    return flat(page, AIP.AiSettings(page).build(), "AI")


def _proxy(page) -> ft.Control:
    return flat(page, SHELL.proxy_card(page), "网络代理")


def _bib(page) -> ft.Control:
    """B-401：引用库偏好纳入设置壳子视图（settings:bib），只放「先查引用库」开关。

    写入 `bibdb.lookup_enabled`（缺省 True）；`bibdb` 不在 TRANSIENT_TOP_KEYS，
    所以改动直接驱动 B-400 的 `has_unsaved_changes()` 与「立即保存」按钮态。
    """
    t = page.t
    store = page.app.store
    bibdb = store.get("bibdb", {}) or {}
    enabled = bool(bibdb.get("lookup_enabled", True)) if isinstance(bibdb, dict) else True

    def _set_lookup(e) -> None:
        page.app.store.set("bibdb.lookup_enabled", bool(e.control.value))
        page._refresh_dirty_status()

    page._bib_lookup_switch = C.switch(t, value=enabled, on_change=_set_lookup)
    return _block(page, "引用库偏好",
        ft.Row(spacing=t.sp("2"), vertical_alignment=ft.CrossAxisAlignment.CENTER,
               controls=[
                   ft.Column(spacing=t.px(2), expand=True, controls=[
                       C.text("先查引用库", t, "body"),
                       C.text(LOOKUP_HINT, t, "caption", t.palette.text_muted),
                   ]),
                   page._bib_lookup_switch,
               ]),
        C.text("此偏好控制初排核实阶段是否查库；普通初排现有的 reference.bib 自动回填仍会照常进行。"
               "R3 第一阶段按正文实际引用行准备任务书、不查库，回件后再查库并比对。",
               t, "caption", t.palette.text_muted, max_lines=4),
        C.text("引用库页的 AI 辅助处理 Bib 只处理所选独立 Bib 或工作副本，不写中央库。",
               t, "caption", t.palette.text_muted, max_lines=3),
    )


_BUILDERS = {
    "appearance": _appearance,
    "engine": _engine,
    "paths": _paths,
    "diagnostics": _diagnostics,
    "advanced": _advanced,
    "window": _window,
    "language": _language,
    "ai": _ai,
    "proxy": _proxy,
    "bib": _bib,
}


def build(page, view: str) -> ft.Control:
    t = page.t
    builder = _BUILDERS.get(view)
    if builder is None:
        return ft.Column()
    labels = route_labels(f"settings:{view}")
    back = C.text_button("返回设置", lambda e: page.app.navigate(
        "settings", source="settings_back"), t, icon="ARROW_BACK")
    header = C.page_header(view_label("settings", view), labels["crumb"], t,
                           actions=[back])
    return ft.Column(spacing=t.sp("2"), controls=[header, builder(page)])
