#!/usr/bin/env python3
r"""生成中英文目录（对应 mac 版的「生成目录」，第 94 条搬进引擎）。

    python3 toc.py --report "<信息检查.txt>" (--candidate | --adopt-candidate <候选编号>)
                   [--settings <本期设置>] [--result-json <本期 .toolbox-tmp 下的回执.json>]
    python3 toc.py --report "<信息检查.txt>" [--template <期目录>] [--settings <目录设置.json>]
                   [--place] [--compile] [--result-json <结果.json>] [--version]

从 `infocheck.py` 的检查报告生成两份目录 .tex（**先英文后中文**，与原版 `run_tab5` 一致）：

  · `Chinese Content_<时间戳>.tex`
  · `contents_<时间戳>.tex`

模板来源优先级：本期 `000 Table of Contents` 里已有的成品 →（`--template` 显式指定）→
上一期 → 内置模板（继承上一期是为了延续同事手工调过的版式，不再依赖旧版写死模板；内置模板已是 2026 年第 3 期(88) 版式）。

本期设置（栏目、主持人、标题断行上限）读报告同目录的 `目录设置.json`；不存在则按默认值。选了专栏/专辑时必须四项齐全（种类/中文名/英文名/主持人），专辑自动收录当前报告全部稿件；不完整的栏目设置一律拒绝生成（退出 2，不写任何文件）。

**B-226 起「一键最终交付」**（`--place` / `--compile`）：

  · `--place`：缺 `000*` 则自动创建 `000 Table of Contents`，生成后落位固定名
    `000*/Chinese Content.tex`、`000*/contents.tex`（覆盖旧成品；根下带时间戳的 tex 保留给下一期继承）；
  · `--compile`：落位后先做 Windows 字体前置检查（SimSun/SimHei/KaiTi，缺字体明确报错、绝不静默换字体），
    再 `xelatex ×2`；页数 > 1 的目录自动单页适配（逐份有界搜索最小压缩量，中文每处下限
    -3pt、英文 -3.6mm（约 -10.24pt）；压到下限仍多页 ⇒ 退出 2 并按快照回滚，绝不交付多页；已是 1 页的
    份不重编、不改宏）；
  · 两者可分别使用；`--compile` 隐含需要落位。
  · 原模板交付走 `slcn/tocdelivery.py` 的 `deliver()`；自动排版候选不继承旧版式，显式采用才备份并替换。
  · `--result-json`：给外壳读的结构化结果（schema 见 `docs/ENGINE_API.md` §五）；默认仍是只生成 tex。

退出码：`0` 两份都生成（且已请求的落位/编译都成功）；
`1` 交互候选待补（仅返回清单），或已生成但**有需人工核对项**（只生成了一份 / 报告不在期目录里导致「总第 ? 期」无法确定）；
`2` 用法/文件错误，或落位/编译/单页适配失败（原因在 stderr）；栏目设置不完整（选了专栏/专辑但四项未填全）同样退出 2 且不生成任何文件。
"""

from __future__ import annotations

import argparse
import json
import math
import re
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from slcn import platform as _plat        # noqa: E402
from slcn import issuewrite              # noqa: E402
from slcn import toc as _toc              # noqa: E402
from slcn import tocdelivery as _td       # noqa: E402
from slcn import toctemplate as _tt       # noqa: E402
from slcn import tocmetadata as _meta     # noqa: E402


def _result_json(report: str, report_dir: str, settings: "_toc.TocSettings",
                 delivery, extra_warnings: list[str], outputs: list[str] | None = None,
                 source: str = "", note: str = "") -> dict:
    """拼 `--result-json` 的固定 schema（GUI 依赖字段名，别随手改名）。

    ⚠️ `templateSource`/`templateNote` 必须用**生成时**的解析结果（调用方在生成前快照），
    不能等交付完再算：`--place` 会把成品写进 000，事后再解析就永远是「本期成品」了。
    """
    if not source:
        source, _note = _toc.template_source(report, settings)
    if not note:
        note = _toc.template_source_note(report, settings)
    placed = {"zhTex": "", "zhPdf": "", "enTex": "", "enPdf": ""}
    pages = {"zh": 0, "en": 0}
    if delivery is not None:
        placed["zhTex"] = delivery.placed.get("zh", "")
        placed["zhPdf"] = delivery.pdfs.get("zh", "")
        placed["enTex"] = delivery.placed.get("en", "")
        placed["enPdf"] = delivery.pdfs.get("en", "")
        pages = {"zh": int(delivery.pages.get("zh") or 0),
                 "en": int(delivery.pages.get("en") or 0)}
    # 批 117：产物绝对路径。place → 000 下固定名；text-only → 根下实际时间戳文件
    # （从 `_toc.run` 的返回值取，不 glob 猜，避免把上一期的旧文件当成这次的产物）。
    out_paths = {"zhTex": "", "enTex": "", "zhPdf": "", "enPdf": ""}
    if delivery is not None:
        for key, field in (("zh", "zhTex"), ("en", "enTex")):
            value = str(delivery.placed.get(key) or "")
            if value:
                out_paths[field] = os.path.abspath(value)
        for key, field in (("zh", "zhPdf"), ("en", "enPdf")):
            value = str(delivery.pdfs.get(key) or "")
            if value:
                out_paths[field] = os.path.abspath(value)
    else:
        for path in outputs or []:
            name = os.path.basename(path)
            if name.startswith("Chinese Content_"):
                out_paths["zhTex"] = os.path.abspath(path)
            elif name.startswith("contents_"):
                out_paths["enTex"] = os.path.abspath(path)
    # 批 115 / D1-115-29：给工作台详情页的篇目计数（additive；旧字段一个不动）。
    articles = _toc.list_articles(report)
    # B-375：目录永远列出全部篇目（专栏勾选只改栏目标记、不删条目），inToc = total
    payload = {
        "articles": {"total": len(articles), "inToc": len(articles)},
        "templateSource": source,
        "templateNote": note,
        "tocDir": delivery.toc_dir if delivery is not None else _td.find_toc_dir(report_dir),
        "placed": placed,
        "outputs": out_paths,
        "compiled": bool(delivery is not None and delivery.compiled),
        "pages": pages,
        "column": {
            "enabled": settings.is_column_enabled,
            "title": settings.chinese_column_title if settings.is_column_enabled else "",
        },
        "manualEdits": _toc.manual_edits(report, settings),
        "warnings": list(extra_warnings),
    }
    # 无书评分区时沿用旧版结果结构，避免破坏严格校验字段集合的调用方。
    if settings.bookSymposiumArticles:
        payload["bookSymposiumArticles"] = settings.bookSymposiumArticles
    # B-375 round2：单页适配明细只在真的编译过（--compile/交付链）时 additive 返回；
    # --place/--preview 不编译，不出现该字段（旧 schema 不变）。
    if delivery is not None and delivery.compiled:
        payload["singlePageFit"] = dict(delivery.single_page_fit or {})
        # B-395：additive 报告本轮页数上限与是否跳过行距压缩；--place/--preview
        # 不编译，仍不出现这些字段（旧 schema 不变）。
        # 兼容 B-375 冻结夹具里的旧 SimpleNamespace delivery（无新字段）。
        payload["maxPages"] = getattr(delivery, "max_pages", 1)
        payload["compressionSkipped"] = getattr(delivery, "compression_skipped", False)
    return payload


def _issue_info_warning(report: str) -> str:
    """卷号/期号解析不到时返回 warning 文本；都解析到则返回 ""（批 117）。

    判断依据与生成目录时一致：读报告里的 `卷号：19  期号：5  年份：2026` 行。
    报告里没有这一行时，模板只能写「第 ? 卷，第 ? 期」——不许静默成功。
    """
    try:
        with open(report, encoding="utf-8", errors="replace") as fh:
            volume, issue, _year = _toc.parse_issue_info(fh.readlines())
    except OSError:
        volume = issue = ""
    if volume and issue:
        return ""
    missing = []
    if not volume:
        missing.append("卷号")
    if not issue:
        missing.append("期号")
    return ("卷/期无法确定：期目录/报告中未解析到卷期信息"
            f"（缺{'、'.join(missing)}）")



def _blocks(report: Path):
    return _toc.split_articles(_toc.python_readlines(report.read_text(encoding="utf-8-sig")))


def _preview_rows(report: Path, settings: _toc.TocSettings, blocks, *, source_only=False) -> list[dict]:
    entries = [_toc.parse_entry(n, b) for n, b in blocks]
    if source_only:
        return [_meta.display_row(entry, block) for entry, (_, block) in zip(entries, blocks)]
    proposals = _meta.suggestions(report.parent, entries)
    valid = not _meta.validate(settings.entryOverrides, [e.folderName for e in entries])
    rows = []
    for i, entry in enumerate(entries):
        if valid:
            _meta.apply(entry, settings.entryOverrides)
        edits = settings.entryOverrides.get(entry.folderName, {}) if valid else {}
        row = _meta.row(entry, blocks[i][1], edits)
        if proposals and valid:
            row["suggestions"] = {k: v for k, v in proposals[i].items() if k not in edits}
        rows.append(row)
    return rows


def _display_articles(rows):
    return [{'name': row['name'], 'title': _meta.display_title(row)} for row in rows]


def _candidate(report: Path, settings_path: Path, settings: _toc.TocSettings,
               args: argparse.Namespace, expected: dict) -> int:
    """单独生成可审阅的 PDF，对已有目录的替换只能由显式采用触发。"""
    from slcn import issuesource, toccandidate, tocflow
    from slcn.fsutil import atomic_write

    root = report.parent
    receipt = Path(os.path.abspath(args.result_json)) if args.result_json else None
    if receipt:
        work = root / _toc.TOC_WORK_DIR
        if (receipt.parent != work or work.is_symlink() or receipt.is_symlink()
                or receipt.suffix != '.json' or receipt.name.startswith('.')
                or (args.candidate and receipt.name == '目录结果.json')
                or (receipt.exists() and not receipt.is_file())):
            raise ValueError('请将候选或采用回执写到本期 .toolbox-tmp 下的独立 JSON 文件。')
    source_stamp = issuesource.verify(report) if args.source_fields else ''
    data = _blocks(report)
    entries = [_toc.parse_entry(n, b) for n, b in data]
    pages = []
    problems = []
    for i, entry in enumerate(entries, 1):
        edits = settings.entryOverrides.get(entry.folderName, {})
        _meta.apply(entry, settings.entryOverrides)
        block = data[i-1][1]
        _meta.prepare_titles(entry, block, edits)
        missing = _meta.row(entry, block, edits)['missing']
        if missing:
            problems.append(f"第 {i} 篇：" + '、'.join(_meta.LABELS[k] for k in missing))
        if not entry.page.isdecimal() or int(entry.page) <= 0:
            raise ValueError(f'第 {i} 篇起始页码无效，请重新检查。')
        pages.append(int(entry.page))
    if problems:
        raise ValueError('请核对源稿并重新检查，目录信息待补：' + '；'.join(problems))
    names = [e.folderName for e in entries]
    if (not names or not all(names) or len(set(names)) != len(names)
            or pages != sorted(set(pages))):
        raise ValueError('篇目重复、缺失或起始页码未递增，请核对稿序并重新检查。')
    numbered = [n for n in _toc._article_subdirs(str(root)) if _toc._REPORT_INDEX_RE.match(n)]
    if numbered and ([_toc._article_dir_key(n) for n in numbered] !=
                     [_toc._article_dir_key(n) for n in names]):
        raise ValueError('报告与本期编号稿件或稿序不一致，请重新检查。')
    numbers = {_toc.parse_issue_info(block) for _, block in data}
    total = _tt.total_issue_number(str(root))
    if len(numbers) != 1 or not total or not all(next(iter(numbers))):
        raise ValueError('卷期、年份或总期号不完整或不一致，请重新检查本期稿件。')
    volume, issue, year = numbers.pop()
    stamp = re.match(r'(\d{4})年第(\d+)期', root.name)
    if stamp and (stamp[1] != year or int(stamp[2]) != int(issue)):
        raise ValueError('报告卷期与所在期目录不一致，请重新检查。')
    # 预计算回执内容；采用后不再从磁盘加载模板或报告。
    paths = {lang + ext.title(): stem + '.' + ext for lang, stem in _td.TEX_STEMS
             for ext in ('tex', 'pdf')}
    payload = dict(articles={'total': len(names), 'inToc': len(names)},
                   hasExistingToc=any(item['state'] == 'file' for item in expected['original']),
                   templateSource='内置模板', templateNote='双语自动排版，不继承旧模板',
                   compiled=True, column={'enabled': settings.is_column_enabled,
                   'title': settings.chinese_column_title if settings.is_column_enabled else ''},
                   warnings=[], manualEdits=[], maxPages=1 if settings.singlePageToc else 2)
    if settings.bookSymposiumArticles:
        payload['bookSymposiumArticles'] = settings.bookSymposiumArticles

    def publish(result: dict) -> None:
        # 生成期间或正式替换过程中有外部修改，停止交付（采用回调内会回滚）。
        if source_stamp and issuesource.verify(report) != source_stamp:
            raise ValueError('生成期间稿件已变化，请重新检查。')
        payload.update(result)
        files = {k: str(Path(result['tocDir']) / v) for k, v in paths.items()}
        payload['outputs'] = files
        payload['placed'] = files if result['adopted'] else dict.fromkeys(files, '')
        if receipt:
            atomic_write(str(receipt), json.dumps(payload, ensure_ascii=False, indent=1))

    def build(folder: Path) -> dict:
        return tocflow.render(folder, entries, settings, volume=volume, issue=issue,
                              year=year, total=total, log=print)

    if args.candidate:
        publish(toccandidate.prepare(report, settings_path, build, expected=expected, source_stamp=source_stamp))
        print(f"候选目录：{payload['candidateDir']}（未采用，原件未更换）")
    else:
        toccandidate.adopt(report, settings_path, args.adopt_candidate,
                           expected=expected, on_commit=publish, source_stamp=source_stamp)
        print(f"已采用：{payload['tocDir']}；原件备份：{payload['backupDir']}")
    print(f"中文 {payload['pages']['zh']} 页，英文 {payload['pages']['en']} 页；"
          f"共 {len(entries)} 篇，书评专栏 {len(settings.bookSymposiumArticles)} 篇。")
    if not receipt:
        print(json.dumps(payload, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    _plat.utf8_stdio()
    ap = argparse.ArgumentParser(
        prog="toc.py",
        description="从「信息检查」报告生成中英文目录 .tex（模板继承上一期成品；可一键落位+编译）",
    )
    ap.add_argument("--version", action="version",
                    version=f"SLCN 引擎 {_plat.engine_version()} ｜ {_plat.describe()}")
    ap.add_argument("--report", required=True, metavar="信息检查.txt",
                    help="【必填】infocheck.py 生成的检查报告（.txt）")
    ap.add_argument("--template", default="", metavar="期目录",
                    help="指定模板来源期目录（默认：本期成品 → 上一期 → 内置模板）")
    ap.add_argument("--settings", default="", metavar="目录设置.json",
                    help="指定本期设置文件（默认：报告同目录的 目录设置.json）")
    ap.add_argument("--preview", action="store_true",
                    help="只输出预览（篇目清单 + 模板来源）为 JSON，不生成任何文件")
    ap.add_argument("--place", action="store_true",
                    help="生成后落位固定名到 000 目录（缺 000* 时自动创建 `000 Table of Contents`）")
    ap.add_argument("--compile", action="store_true",
                    help="落位后编译目录 PDF（字体前置检查 + xelatex ×2 + 单页适配）；隐含 --place")
    ap.add_argument("--result-json", default="", metavar="结果.json",
                    help="把结构化结果写成 JSON（GUI 用；字段 schema 见 docs/ENGINE_API.md）")
    mode = ap.add_mutually_exclusive_group()
    ap.add_argument('--source-fields', action='store_true', help='以本期稿件为准，忽略旧目录修正并在生成和采用时重新核对')
    mode.add_argument('--candidate', action='store_true', help='独立生成自动排版的双语 PDF，保留原件')
    mode.add_argument('--adopt-candidate', metavar='候选编号', help='复核并采用已预览的候选，先备份原件')
    args = ap.parse_args(argv)
    args.review = args.candidate or args.adopt_candidate is not None
    if args.review and (args.preview or args.place or args.compile or args.template):
        ap.error('候选和采用不能与原模板生成、预览、落位或编译参数混用。')

    report = os.path.abspath(os.path.expanduser(args.report))
    if not os.path.isfile(report):
        print(f"\n❌ 找不到检查报告：{report}\n", file=sys.stderr)
        return 2

    try:
        if args.preview:
            return _run_report(report, args)
        with issuewrite.issue_write_guard(Path(report).parent):
            return _run_report(report, args)
    except (issuewrite.IssueBusyError, issuewrite.IssuePendingError, OSError, ValueError) as exc:
        print(f"\n❌ 目录生成失败：{exc}\n", file=sys.stderr)
        return 2


def _run_report(report: str, args: argparse.Namespace) -> int:
    report_dir = os.path.dirname(report)
    settings_path = (os.path.abspath(os.path.expanduser(args.settings)) if args.settings
                     else os.path.join(report_dir, _toc.TocSettings.fileName))
    if args.review:
        from slcn import toccandidate
        expected = toccandidate.inputs(Path(report), Path(settings_path))

    # ⚠️ 先确认"这确实是一份《信息检查》报告"：从前喂错文件（例如把某篇 .tex 当报告）
    #    会**静默产出两份「第 ? 卷，第 ? 期」的空目录、还退出 0** —— 界面照报 ✅，
    #    而且产物落在**报告所在目录**（真跑时就是作者目录）。2026-10-17 逐页体检实测
    #    （体检时我自己就这么误写进稿件库一次，当场恢复）。
    articles = _toc.list_articles(report)
    if not articles:
        print(f"\n❌ 这不是一份能用的《信息检查》报告（解析出 0 篇）：{report}\n"
              f"   要 `infocheck.py --folder \"<期目录>\"` 生成的那种 .txt；"
              f"本次**没有生成任何文件**。\n", file=sys.stderr)
        return 2

    # B-375 D3：非报告也可能切出 1 条假条目（篇名是 TeX 命令 / 缺字段 / 与期目录
    # 稿件文件夹对不上）。同样明确拒绝：rc2、不生成、不写结果 JSON。
    report_error = _toc.report_validation_error(report)
    if report_error:
        print(f"❌ {report_error}", file=sys.stderr)
        return 2

    if args.settings and not os.path.isfile(settings_path):
        print(f"\n❌ 找不到设置文件：{settings_path}\n", file=sys.stderr)
        return 2
    settings = _toc.TocSettings()
    if os.path.isfile(settings_path):
        # `--settings` 指向别处的 json：直接读它，而不是同目录的默认文件
        try:
            with open(settings_path, encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                raise ValueError('栏目表必须为 JSON 对象')
            for k in settings.__dataclass_fields__:
                if k not in data:
                    continue
                v, default = data[k], getattr(settings, k)
                if k.startswith('titleWrapLimit'):
                    v = float(v)
                    if not math.isfinite(v) or v <= 0:
                        raise ValueError('断行上限必须是正数')
                elif k == 'columnArticles' and (not isinstance(v, list) or
                                                 not all(isinstance(n, str) for n in v)):
                    raise ValueError('专栏选篇格式不正确')
                elif not isinstance(v, type(default)):
                    raise ValueError(f'栏目表字段 {k} 格式不正确')
                setattr(settings, k, v)
        except (OSError, ValueError, TypeError) as e:
            print(f"\n❌ 读不了设置文件：{e}\n", file=sys.stderr)
            return 2
    if args.source_fields:
        # 保留旧文件供 CLI 用户使用，但不能据此填补或覆盖本期稿件。
        settings.entryOverrides = {}
        if not args.preview and not args.review:
            from slcn import issuesource
            issuesource.verify(Path(report))
    if args.template:
        settings.templateFolder = args.template

    # B-375 D4：columnKind 只有空白（strip 后为空）按「本期无栏目」处理 —— 行为
    # 与空串一致，但不能静默归一：预览把提示带给外壳，正式生成打印一行。
    kind_note = settings.column_kind_note()

    # 批 115：`--preview` 与正式生成共用「模板来源」口径；此值必须在预览分支前算好
    # （从前只在下面正式生成前赋值，预览读到未绑定变量直接 UnboundLocalError，GUI 必挂）。

    # B-375：栏目设置不完整（选了专栏/专辑但四项没填全）时，所有生成入口都必须
    # 明确报错并拒绝生成；preview 也把错误带给外壳，让主按钮/重新生成/仅TeX
    # 共用同一套判据（engine 是唯一判据来源，外壳不自己拼）。
    settings_error = settings.section_validation_error([name for name, _title in articles])
    if args.review:
        if settings_error:
            raise ValueError(settings_error)
        return _candidate(Path(report), Path(settings_path), settings, args, expected)

    template_source, template_note = _toc.template_source(report, settings)
    note = template_note

    if args.preview:
        protected = _td.protected_toc(report_dir)
        if protected:
            note += '。原版式受保护，请生成自动排版候选。'
        # 给界面用的预览：篇目清单 + 模板来源 + 生效的设置。
        # 为什么由引擎出而不是界面自己解析报告：解析口径必须与真正生成时**完全一致**，
        # 否则会出现「清单里勾了 3 篇、生成时只认 2 篇」这种对不上的情况。
        rows = _preview_rows(Path(report), settings, _blocks(Path(report)), source_only=args.source_fields)
        payload = {
            "articles": _display_articles(rows),
            "protectedToc": protected,
            **({'sourceFields': True} if args.source_fields else {'metadataRows': rows}),
            "hasExistingToc": any(f.is_file() for folder in Path(report_dir).glob('000*')
                                  for _, stem in _td.TEX_STEMS for f in
                                  (folder / (stem + '.tex'), folder / (stem + '.pdf'))),
            "templateNote": note,
            "templateSource": template_source,
            "columnArticles": settings.columnArticles,
            "columnEnabled": settings.is_column_enabled,
            "columnValidationError": settings_error,
            "bookSymposiumArticles": settings.bookSymposiumArticles,
        }
        if kind_note:
            payload["columnKindNote"] = kind_note
        print(json.dumps(payload, ensure_ascii=False))
        return 0

    if kind_note:
        print(kind_note)

    if settings_error:
        print(f"\n❌ {settings_error}\n", file=sys.stderr)
        return 2

    print("运行生成目录的函数\n")
    print(f"报告：{report}")
    print(f"模板：{note}\n")

    # 「总第 N 期」是从**报告所在目录名**（`2026年第5期(90)`）里取的：报告被挪到期目录外时
    # 会写成「总第 ? 期」。从前这种情况照旧退出 0（只有一行日志），产物看上去"成功"却是残的；
    # 2026-10-17 第十四批改为退出码 1（INVARIANTS 三.2 的「有结果、需人工核对」），
    # 界面会显示橙色警告而不是绿色完成。
    total_issue_known = _tt.total_issue_number(report_dir) is not None

    # 模板来源快照已在预览分支前取好（同上）；`--place` 后再解析会变成「本期成品」。

    try:
        outputs = _toc.run(report, settings, log=lambda s: print(s))
    except _toc.TocWriteError as exc:
        # B-375R D-P13-04：期目录/000 不可写等写入失败 → rc2 + 中文原因（不甩 traceback）
        print(f"\n❌ 目录生成失败：{exc}\n", file=sys.stderr)
        return 2

    sources = {}
    for path in outputs:
        name = os.path.basename(path)
        if name.startswith("Chinese Content_"):
            sources["zh"] = path
        elif name.startswith("contents_"):
            sources["en"] = path
    if set(sources) != {"zh", "en"} or any(not os.path.isfile(p) for p in sources.values()):
        print("❌ 本轮中英文目录生成不齐，未交付任何目录。", file=sys.stderr)
        return 2

    print()
    for p in outputs:
        print(f"  {os.path.basename(p)}")
    warnings: list[str] = []
    if not total_issue_known:
        warnings.append("无法确定「总第 N 期」：检查报告不在形如 `2026年第5期(90)` 的期目录里，"
                        "目录头部会写成「总第 ? 期」，请人工补。")
        print("⚠️ " + warnings[-1])

    # 批 117：卷/期解析不到时也要出 warning（从前模板写成「第 ? 卷，第 ? 期」仍报成功）。
    # 只警告、不改退出码：产物仍可用，属于「有结果、需人工核对」而非失败。
    issue_warning = _issue_info_warning(report)
    if issue_warning:
        warnings.append(issue_warning)
        print("⚠️ " + issue_warning)

    # ---- B-226：落位 / 编译（唯一实现在 slcn/tocdelivery.py）----
    delivery = None
    if args.place or args.compile:
        print()
        print("开始落位到 000 目录" + ("并编译目录 PDF" if args.compile else "") + "……")
        delivery = _td.deliver(report_dir, do_compile=args.compile,
                               sources=sources, log=lambda s: print(s))
        if delivery.error:
            print(f"\n❌ 目录交付失败：{delivery.error}\n", file=sys.stderr)
            return 2
        warnings.extend(delivery.warnings)
        for w in delivery.warnings:
            print(f"⚠️ {w}")
        if args.compile:
            print(f"\n✅ 已落位并编译：{delivery.toc_dir}")
            for key, stem in _td.TEX_STEMS:
                print(f"   {stem}.pdf：{delivery.pages.get(key, 0)} 页")

    if args.result_json:
        path = os.path.abspath(os.path.expanduser(args.result_json))
        payload = _result_json(report, report_dir, settings, delivery, warnings,
                               outputs=outputs,
                               source=template_source, note=template_note)
        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=1)
        except OSError as e:
            print(f"\n❌ 写不了结果 JSON：{e}\n", file=sys.stderr)
            return 2
        print(f"结果 JSON：{path}")

    # 契约行（`docs/ENGINE_API.md`）：外壳靠它拿产物
    print(f"完成。生成目录 {len(outputs)} 份（{report_dir}）")
    if len(outputs) != 2 or not total_issue_known:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
