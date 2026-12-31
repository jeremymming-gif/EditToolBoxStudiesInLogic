#!/usr/bin/env python3
r"""目录摘要推送（B-225）：期目录 → 公众号推送文案 docx。

用法（对外契约见 `Engine/docs/ENGINE_API.md`）
---------------------------------------------
    python3 Engine/dirpush.py --issue <期目录> [--out <输出根>] [--with-en-toc] [--json] [--dry-run]
    python3 Engine/dirpush.py --issue <任一期目录> --annual [--year <yyyy>] \
        [--include-issues 1,2,3] [--out <根>] [--json] [--dry-run]
    python3 Engine/dirpush.py --order-draft --issue <期目录> --out <输出根> [--json] [--dry-run]
    python3 Engine/dirpush.py --check-out-root <输出根路径> [--json]

  · `--issue` 必填：当期模式 = 具体期目录；年度模式 = 该年**任一期**目录（扫其父目录）
  · `--order-draft` 只读精确同名初排 TeX，输出只有题名和作者的普通 DOCX；必须显式给 `--out`；
    输出根可为任意可写目录（期目录本身、期内子目录、父目录或外部目录）
  · `--check-out-root` 只读预检（供 GUI 复用三仓判据）：不要求 `--issue`、不扫稿件、零写、rc=0；
    `--json` 时 stdout 给 `{"schema":1,"ok":true,"warnings":[...]}`，否则 warning 走 stderr
  · `--out` 省略（单期）= `<期目录>/000 Table of Contents`，docx/设置直接落该目录；
    年度省略仍 = `~/Documents/sysu/编辑部/目录摘要推送`；
    输出根落在输入期目录内（作者来稿只读）→ rc=2、零写（`--dry-run` 也拒绝）；
    单期唯一例外：输出根恰为当期 000（其子目录仍拒绝）
  · `--dry-run` 只采集+校验，**不写任何文件**，stdout 给 JSON 预览（GUI 用）
  · `--json`  stdout **只有一个 JSON 对象**，人类日志全走 stderr
  · 退出码：0 成功（含 warning）/ 2 输入或用法错误 / 1 内部异常

设计约束（与 spec B-225 一致）
------------------------------
  · 输入期目录**只读**（唯一例外：单期留空输出根 = 当期 000，只写 docx/设置）；
    不写 `Engine/out/`；不产 PDF；
  · 同名 docx **直接覆盖**、不留 `.bak`（临时文件写完 `os.replace`）；
  · 同输入两遍产物**逐字节相同**（固定 zip 时间戳、固定 docProps、无当前时间）；
  · 外壳只拼参数：所有判断都在这里与 `slcn/pushcopy/`（渲染逻辑不落外壳）。
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import os
import re
from pathlib import Path
import sys
import traceback

from slcn import platform as _plat
from slcn import paths as _paths
from slcn.pushcopy import collect as _collect

#: `--json` 契约版本（Lead 冻结；改字段名 = 破坏 Phase B 外壳）
JSON_SCHEMA = 1


def _out_root(args) -> str:
    root = args.out or _collect.default_out_root()
    return os.path.abspath(os.path.expanduser(root))


def _protected_roots() -> list[tuple[str, str]]:
    """输出根落在这些目录内要 stderr WARNING（不阻断，spec §2.5）。"""
    roots: list[tuple[str, str]] = []
    here = os.path.dirname(os.path.abspath(__file__))
    roots.append((os.path.dirname(here), "公开仓"))
    try:
        notes = _paths.notes_root()
        if notes:
            roots.append((notes, "笔记仓"))
    except Exception:  # noqa: BLE001  路径锚点找不到就跳过
        pass
    try:
        manus = _paths.manuscripts_root()
        if manus:
            roots.append((manus, "稿件仓"))
    except Exception:  # noqa: BLE001
        pass
    return roots


def _inside(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([os.path.abspath(path), os.path.abspath(root)]) == os.path.abspath(root)
    except ValueError:      # 跨盘符
        return False


def _check_out_root(out_root: str) -> list[str]:
    warnings: list[str] = []
    for root, label in _protected_roots():
        if _inside(out_root, root):
            warnings.append(
                f"输出根位于{label}内（{out_root}），生成物会成为未跟踪文件；建议改到仓库外")
    return warnings


def _guard_out_root_not_issue(out_root: str, issue_dirs: list[str], *,
                              allow_toc: bool = False) -> None:
    """输出根不得落在输入期目录内（作者来稿只读；与 GUI 同语义，前置拒绝）。

    单期/年度模式都在采集与写盘**之前**调用；dry-run 同样拒绝（预览=生成）。
    单期允许输出根**恰好**是当期 `000 Table of Contents`（B 方案默认值）。
    """
    for issue_dir in issue_dirs:
        if allow_toc and os.path.abspath(out_root) == os.path.join(
                os.path.abspath(issue_dir), _collect.TOC_DIR_NAME):
            continue
        if _inside(out_root, issue_dir):
            raise _collect.CollectError(
                f"输出根不能放在期目录内（作者来稿只读）：{out_root}")


def _annual_input_issue_dirs(issue_dir: str, year: int | None) -> list[str]:
    """年度模式会扫描/读取的期目录：`--issue` 目录 + 父目录下同年可识别期目录。"""
    dirs = [issue_dir]
    parent = os.path.dirname(issue_dir)
    if year is None:
        parts = _collect.issue_name_parts(issue_dir)
        if parts is None:
            return dirs
        year = parts[0]
    try:
        names = sorted(os.listdir(parent))
    except OSError:
        return dirs
    for name in names:
        full = os.path.join(parent, name)
        if full in dirs or not os.path.isdir(full):
            continue
        m = _collect.ISSUE_DIR_RE.match(name)
        if m and int(m.group(1)) == year:
            dirs.append(full)
    return dirs


def _run_check_out_root(path: str, as_json: bool) -> int:
    """只读预检：输出根是否会落进受保护仓库（零写、不扫稿件、rc=0）。"""
    out_root = os.path.abspath(os.path.expanduser(path))
    warnings = _check_out_root(out_root)
    if as_json:
        sys.stdout.write(json.dumps(
            {"schema": JSON_SCHEMA, "ok": True, "warnings": warnings},
            ensure_ascii=False, indent=2) + "\n")
        sys.stdout.flush()
    else:
        for line in warnings:
            print(f"WARNING: {line}", file=sys.stderr)
    return 0


def _issue_json(issue: _collect.IssueData) -> dict:
    return {
        "year": issue.year,
        "number": issue.number,
        "vol": issue.vol,
        "total": issue.total,
        "header_lines": list(issue.header_lines),
        "with_en_toc": bool(issue.with_en_toc),
        "language": issue.language,
        "column": None if issue.column is None else {
            "label": issue.column.label,
            "name": issue.column.name,
            "host": issue.column.host,
        },
    }


def _counts(issues: list[_collect.IssueData], *, annual: bool = False) -> dict:
    zh = sum(len(i.zh_entries) for i in issues)
    en = sum(len(i.en_entries) for i in issues if i.with_en_toc)
    col = sum(sum(1 for e in i.zh_entries if e.is_column) for i in issues)
    symposium = sum(sum(1 for e in i.zh_entries if e.is_book_symposium) for i in issues)
    articles = sum(len(i.articles) for i in issues)
    if not annual and len(issues) == 1:
        return {
            "zh_entries": zh,
            "en_entries": en,
            "column_entries": col,
            "book_symposium_entries": symposium,
            "articles": articles,
            "abstracts_ok": issues[0].abstracts_ok,
            "book_reviews": issues[0].book_reviews,
            "review_abstracts": issues[0].review_abstracts,
            "abstracts_required": issues[0].abstracts_required,
            "abstracts_missing": issues[0].abstracts_missing,
        }
    # 年度模式不生成摘要段（spec：年度只含目录）
    return {
        "zh_entries": zh,
        "en_entries": en,
        "column_entries": col,
        "book_symposium_entries": symposium,
        "articles": articles,
        "book_reviews": sum(i.book_reviews for i in issues),
        "review_abstracts": 0,
        "abstracts_required": 0,
        "abstracts_ok": 0,
        "abstracts_missing": 0,
    }


def _empty_result(mode: str, dry_run: bool, message: str) -> dict:
    return {
        "schema": JSON_SCHEMA,
        "ok": False,
        "mode": mode,
        "dry_run": bool(dry_run),
        "outputs": [],
        "issue": None,
        "counts": {"zh_entries": 0, "en_entries": 0, "column_entries": 0,
                   "book_symposium_entries": 0, "articles": 0, "book_reviews": 0,
                   "review_abstracts": 0, "abstracts_required": 0,
                   "abstracts_ok": 0, "abstracts_missing": 0},
        "warnings": [message],
        "missing": [],
        "missing_abstract_indices": [],
        "annual": None,
    }


def _display_notices(obj: dict) -> tuple[list[str], list[str]]:
    """原始缺项留在 JSON；人工输出用目录篇号提示，避免重复字段名。"""
    indices = obj.get("missing_abstract_indices") or []
    annual = obj.get("mode") == "annual" or bool(obj.get("annual"))
    notices = ([] if annual else [
        f"第 {n} 篇：缺少中文摘要，请补充源稿后重新生成" for n in indices])
    warnings = list(obj.get("warnings") or [])
    missing = list(obj.get("missing") or [])
    if notices:
        missing = [line for line in missing
                   if not re.search(r":\s*myabstract(?:CN)?(?:（[^）]*）)?$", line)]
    return warnings + [line for line in notices if line not in warnings], missing


def _emit(obj: dict, as_json: bool) -> None:
    warnings, missing = _display_notices(obj)
    if as_json:
        # 契约：stdout 恰好一个 JSON 对象（日志全走 stderr）；warnings 同时落 stderr，
        # 保证不解析 JSON 的日志/人工排查也能看到诚实提示。
        for line in warnings:
            print(f"WARNING: {line}", file=sys.stderr)
        sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
        sys.stdout.flush()
        return
    if not obj["ok"]:
        return
    issue = obj.get("issue") or {}
    print(f"期次：{issue.get('year')} 年第 {issue.get('number')} 期"
          f"（第 {issue.get('vol')} 卷，总第 {issue.get('total')} 期）"
          if issue.get("number") else "期次：-")
    for line in issue.get("header_lines") or []:
        print(f"  {line}")
    if obj.get("annual"):
        a = obj["annual"]
        print(f"年度：{a['year']} 年，纳入 {len(a['included'])} 期"
              f"（{','.join(str(n) for n in a['included'])}）")
        for rec in a.get("issues") or []:
            print(f"  {rec['number']} 期：{rec['status']}"
                  f"，体例={'中英文对照' if rec['with_en_toc'] else '仅中文'}")
        if a.get("missing_issues"):
            print(f"  缺期：{','.join(str(n) for n in a['missing_issues'])}")
    c = obj["counts"]
    heading = (f"目录条目：中文 {c['zh_entries']} / 英文 {c['en_entries']}；"
               f"文章 {c['articles']}")
    annual = obj.get("mode") == "annual" or bool(obj.get("annual"))
    reviews = c.get("book_reviews", 0)
    if annual:
        print(heading)
    elif reviews:
        print(heading)
        required = c.get("abstracts_required", c["articles"] - reviews)
        parts = []
        if required:
            parts.append(f"中文摘要 {c['abstracts_ok'] - c.get('review_abstracts', 0)}/{required} 篇")
        parts.append(f"书评 {reviews} 篇，摘要选填")
        if c.get("review_abstracts"):
            parts.append(f"书评摘要已收录 {c['review_abstracts']} 篇")
        print("；".join(parts))
    else:
        print(heading + f"（摘要取到 {c['abstracts_ok']}）")
    for line in warnings:
        print(f"WARNING: {line}", file=sys.stderr)
    for line in missing:
        print(f"待补：{line}", file=sys.stderr)
    for path in obj.get("outputs") or []:
        print(f"{'计划输出' if obj['dry_run'] else '输出'}：{path}")
    if obj["dry_run"]:
        print("（dry-run：未写任何文件）")


def _settings_write(path: str, year: int, number: int, with_en_toc: bool) -> None:
    """体例设置：确定性字段、无时间戳；先写临时文件再 rename（不产生 .bak）。"""
    data = {"schema": _collect.SETTINGS_SCHEMA, "year": year,
            "issue": number, "with_en_toc": bool(with_en_toc)}
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _run_issue(args, out_root: str, as_json: bool, *, direct: bool = False) -> int:
    issue_dir = os.path.abspath(os.path.expanduser(args.issue))
    if direct and not args.dry_run:
        _collect.ensure_issue_out_root(issue_dir)
    _guard_out_root_not_issue(out_root, [issue_dir], allow_toc=True)   # 采集/写盘前拒绝
    with_en = True if args.with_en_toc else None
    issue = _collect.collect_issue(issue_dir, with_en_toc=with_en, out_root=out_root,
                                   direct_out=direct)
    out_dir, docx_path, settings_path = _collect.issue_output_paths(
        out_root, issue.year, issue.number, direct=direct)
    result = {
        "schema": JSON_SCHEMA,
        "ok": True,
        "mode": "issue",
        "dry_run": bool(args.dry_run),
        "outputs": [docx_path],
        "issue": _issue_json(issue),
        "counts": _counts([issue]),
        # 篇级 warning（如「模板无中文字段，中文信息回落英文/通用字段」）也要进
        # 顶层 warnings[]：GUI/人只消费这一层，否则英文回落会被静默降级。
        # 留空输出根的 000 本就位于稿件仓内（B 方案默认），不算污染，与 GUI
        # 空白输入框的仓内提示同语义；显式 --out 仍照常警告。
        "warnings": (([] if direct else _check_out_root(out_root))
                     + list(issue.warnings)
                     + [w for art in issue.articles for w in art.warnings]),
        "missing": list(issue.missing),
        "missing_abstract_indices": list(issue.missing_abstract_indices),
        "annual": None,
    }
    if not args.dry_run:
        from slcn.pushcopy import render_docx as _render   # 延迟导入：--dry-run 不加载渲染层
        os.makedirs(out_dir, exist_ok=True)
        _render.render_issue_docx(issue, docx_path)
        _settings_write(settings_path, issue.year, issue.number, issue.with_en_toc)
    _emit(result, as_json)
    return 0


def _annual_issue_json(args, out_root: str, year: int, data: list | None = None) -> dict:
    """年度模式的 `issue` 字段：`--issue` 那一期（缺 TOC 时给能拿到的部分）。"""
    issue_dir = os.path.abspath(os.path.expanduser(args.issue))
    zh_tex = _collect.toc_files(issue_dir)[0]
    parts = _collect.issue_name_parts(issue_dir)
    number = parts[1] if parts else 0
    language = next((d.language for d in data or []
                     if os.path.abspath(d.dir) == issue_dir), "unknown")
    try:
        with open(zh_tex, encoding="utf-8", errors="replace") as fh:
            info = _collect.parse_issue_header(fh.read())
        return {
            "year": info["year"], "number": info["number"], "vol": info["vol"],
            "total": info["total"], "header_lines": _collect._header_lines(info),
            "with_en_toc": _collect.infer_with_en_toc(out_root, info["year"], info["number"], issue_dir),
            "language": language,
            "column": None,
        }
    except (OSError, _collect.CollectError):
        return {
            "year": year, "number": number, "vol": 0, "total": 0,
            "header_lines": [], "with_en_toc": False, "language": language, "column": None,
        }


def _run_annual(args, out_root: str, as_json: bool) -> int:
    issue_dir = os.path.abspath(os.path.expanduser(args.issue))
    year = args.year
    include: list[int] | None = None
    if args.include_issues:
        try:
            include = [int(x) for x in args.include_issues.split(",") if x.strip()]
        except ValueError:
            raise _collect.CollectError(
                f"--include-issues 只接受逗号分隔的期号：{args.include_issues}") from None
    _guard_out_root_not_issue(   # 采集/写盘前拒绝：--issue 及任何被扫描/读取的期目录
        out_root, _annual_input_issue_dirs(issue_dir, args.year))
    plan = _collect.collect_annual(issue_dir, year=year, include_issues=include,
                                   out_root=out_root)
    year = plan.year
    docx_path = _collect.annual_output_path(out_root, year)
    warnings: list[str] = _check_out_root(out_root) + list(plan.warnings)
    for data in plan.data:
        warnings.extend(f"{data.number} 期：{w}" for w in data.warnings)
    if include is not None:
        found = {n for n, _ in plan.included} | set(plan.excluded)
        for n in include:
            if n not in found:
                warnings.append(f"--include-issues 指定了不存在的期号：{n}")
    with_en_flags = {rec["number"]: rec["with_en_toc"] for rec in plan.issues}
    for n, _d in plan.included:
        if not with_en_flags.get(n):
            warnings.append(f"{n} 期：未找到《目录摘要设置.json》，年度还原为仅中文体例")
    if plan.missing_issues:
        warnings.append("缺期：" + ",".join(str(n) for n in plan.missing_issues))
    result = {
        "schema": JSON_SCHEMA,
        "ok": True,
        "mode": "annual",
        "dry_run": bool(args.dry_run),
        "outputs": [docx_path],
        "issue": _annual_issue_json(args, out_root, year, plan.data),
        "counts": _counts(plan.data, annual=True),
        "warnings": warnings,
        "missing": [],
        "missing_abstract_indices": [],
        "annual": {
            "year": year,
            "included": [n for n, _d in plan.included],
            "excluded": list(plan.excluded),
            "missing_issues": list(plan.missing_issues),
            "issues": [
                {"number": rec["number"], "with_en_toc": bool(rec["with_en_toc"]),
                 "status": rec["status"]}
                for rec in plan.issues
            ],
        },
    }
    if not args.dry_run:
        from slcn.pushcopy import render_docx as _render   # 延迟导入
        os.makedirs(os.path.dirname(docx_path), exist_ok=True)
        _render.render_annual_docx(plan.data, year, docx_path)
    _emit(result, as_json)
    return 0


def _order_result() -> dict:
    return {
        "schema": JSON_SCHEMA,
        "operation": "order_draft",
        "status": "blocked",
        "issue": "",
        "warnings": [],
        "rows": [],
        "docx": None,
    }


def _emit_order_result(result: dict, as_json: bool) -> None:
    for warning in result["warnings"]:
        print(f"WARNING: {warning}", file=sys.stderr)
    if "error" in result:
        print(f"错误：{result['error']}", file=sys.stderr)
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    elif result["docx"]:
        label = "计划输出（预演）" if result["status"] == "preview" else "输出"
        print(f"{label}：{result['docx']}")


def _run_order_draft(args) -> int:
    from slcn.orderdraft import collect_order_rows, order_docx_path

    result = _order_result()
    result["issue"] = args.issue or ""
    try:
        if not args.issue or not args.out:
            raise _collect.CollectError("--order-draft 需要 --issue 和 --out")
        if (args.annual or args.with_en_toc or args.year is not None
                or args.include_issues is not None or args.check_out_root is not None):
            raise _collect.CollectError("--order-draft 不能与当期或年度推送设置、输出预检同用")
        issue = Path(args.issue).expanduser().resolve(strict=True)
        result["issue"] = str(issue)
        docx = order_docx_path(issue, Path(args.out).expanduser())
        rows = collect_order_rows(issue)
        result["rows"] = [asdict(row) for row in rows]
        readable = [row for row in rows if row.state in {"ok", "missing_field"}]
        reasons = {"missing_tex": "缺少精确同名初排 TeX",
                   "unreadable": "同名初排 TeX 或稿件目录无法读取",
                   "unsafe_entry": "稿件目录或同名 TeX 包含链接或其他不安全的文件项"}
        for row in rows:
            if row.state == "missing_field":
                missing = [label for label, value in (("题名", row.title), ("作者", row.authors))
                           if not value]
                result["warnings"].append(f"{row.folder}：缺少{'、'.join(missing)}")
            elif row.state in reasons:
                result["warnings"].append(f"{row.folder}：{reasons[row.state]}")
        if not readable:
            raise _collect.CollectError("本期找不到可读取的精确同名初排 TeX")
    except (_collect.CollectError, OSError, ValueError) as exc:
        result["error"] = str(exc)
        _emit_order_result(result, args.json)
        return 2

    if not args.dry_run:
        try:
            from slcn.pushcopy.render_docx import render_order_draft_docx

            # Recheck the output after reading the issue and before any writes.
            docx = order_docx_path(issue, docx.parent)
            render_order_draft_docx(readable, str(docx))
        except _collect.CollectError as exc:
            result["error"] = str(exc)
            _emit_order_result(result, args.json)
            return 2
        except Exception as exc:
            result["error"] = f"无法写出排序稿：{exc}"
            _emit_order_result(result, args.json)
            return 1
    result.update(status="preview" if args.dry_run else "completed", docx=str(docx))
    _emit_order_result(result, args.json)
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    parser = argparse.ArgumentParser(
        prog="dirpush.py",
        description="目录摘要推送：期目录 → 公众号推送文案 docx（只读输入；不产 PDF）")
    parser.add_argument("--issue", default=None, help="期目录（当期）；年度模式给该年任一期目录")
    parser.add_argument("--check-out-root", default=None, metavar="PATH",
                        help="只读预检：输出根是否落在受保护仓库内（零写、rc=0；供 GUI 复用）")
    parser.add_argument("--out", default=None,
                        help="输出根（单期缺省=<期目录>/000 Table of Contents；年度缺省=旧默认根）")
    parser.add_argument("--with-en-toc", action="store_true",
                        help="当期模式：显式覆盖语言判定，生成中英文对照目录")
    parser.add_argument("--order-draft", action="store_true",
                        help="生成排序决策稿（须给可写目录 --out）")
    parser.add_argument("--annual", action="store_true", help="年度模式：逐期拼接目录")
    parser.add_argument("--year", type=int, default=None, help="年度模式：年份")
    parser.add_argument("--include-issues", default=None, help="年度模式：只纳入这些期号，逗号分隔")
    parser.add_argument("--json", action="store_true", help="stdout 只输出一个 JSON 对象")
    parser.add_argument("--dry-run", action="store_true", help="只采集+校验，不写任何文件")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        if as_json and exc.code != 0:
            if "--order-draft" in argv:
                result = _order_result()
                result["error"] = "参数错误（见 stderr）"
                _emit_order_result(result, True)
            else:
                _emit(_empty_result("issue", "--dry-run" in argv, "参数错误（见 stderr）"), True)
        raise

    if args.order_draft:
        return _run_order_draft(args)

    mode = "annual" if args.annual else "issue"
    try:
        # 只读预检：不要求 --issue、不扫稿件、零写；判据与 _check_out_root() 同源。
        if args.check_out_root is not None:
            return _run_check_out_root(args.check_out_root, args.json)
        if not args.issue:
            raise _collect.CollectError("缺少 --issue（期目录）")
        if args.annual:
            if args.with_en_toc:
                raise _collect.CollectError("参数冲突：--with-en-toc 仅用于当期模式，年度体例按期还原")
            return _run_annual(args, _out_root(args), args.json)
        if args.year is not None or args.include_issues:
            raise _collect.CollectError("参数冲突：--year/--include-issues 仅用于年度模式（--annual）")
        if args.out:
            return _run_issue(args, _out_root(args), args.json)
        issue_dir = os.path.abspath(os.path.expanduser(args.issue))
        return _run_issue(args, _collect.default_issue_out_root(issue_dir), args.json,
                          direct=True)
    except _collect.CollectError as exc:
        if args.json:
            _emit(_empty_result(mode, args.dry_run, str(exc)), True)
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    except Exception:  # noqa: BLE001  内部异常：traceback 走 stderr，退出码 1
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    _plat.utf8_stdio()
    sys.exit(main())
