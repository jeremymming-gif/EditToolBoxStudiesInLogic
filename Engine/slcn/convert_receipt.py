"""初排完成信息。命令行沿用原提示，桌面可选接收一条本次运行的结构化回执。"""
from __future__ import annotations

import json
import os
import re
import sys


def print_pdf_summary(path, pages, page_count):
    size = os.path.getsize(path) // 1024
    print(f"   ✅ {os.path.basename(path)}（{size} KB）")
    n_pages = page_count(path)
    if n_pages:
        if pages:
            print(f"   PDF 共 {n_pages} 页（--pages 给的是 {pages}）")
        else:
            print(f"   PDF 共 {n_pages} 页 → 补 --pages <首页>-<末页> 可自动填好页眉与页数")


def report_plan(args, author, name, directory):
    """只读预演中已确定的命名。此时尚未检查目标目录，不能承诺可写。"""
    origin = 'name' if args.name else 'author' if args.author else 'source'
    report('plan', plan=dict(author=author, name=name, origin=origin, directory=directory))


def report(stage, *, result=None, directory='', pdf='', compiled=False, repaired=False, bibdb=None, plan=None):
    """仅 stderr。回执缺失时外壳仍可展示日志，不改变 CLI 完成状态。"""
    token = os.environ.get('SLCN_CONVERT_RECEIPT', '')
    if not re.fullmatch('[0-9a-f]{32}', token):
        return
    payload = {'stage': stage}
    if plan is not None:
        payload.update(plan)
    try:
        if result is not None:
            payload.update(
                directory=os.path.abspath(directory), tex=os.path.abspath(result.tex_path),
                pdf=os.path.abspath(pdf) if pdf else '', compiled=bool(compiled), repaired=repaired,
                unrecognized=[label for label, _ in result.undetected_fields],
                warnings=len(result.warnings), fixes=sum(result.rule_hits.values()),
                applied=len(bibdb.get('applied') or ()) if bibdb and bibdb.get('done') else None,
            )
        print(f'SLCN-CONVERT/{token} ' + json.dumps(payload), file=sys.stderr, flush=True)
    except (AttributeError, ValueError, TypeError, OSError):
        pass
