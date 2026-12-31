#!/usr/bin/env python3
"""P05 目录摘要推送：CLI 只读边界 / 年度诚实提示 / 中文摘要计数 / 只读预检。

独立断言（不 import 实现内部判据，只走 CLI 契约 + 合成夹具）：
  A  P05-BUG-01 输出根落在期目录内（当期 / 年度；含 dry-run）→ rc=2、零写、中文原因
  B  P05-BUG-03 年度扫描遇到无法识别期号的期目录（`2022年第6A期(67A)`）→ warnings 诚实提示；
     当期模式读该期仍是既有 rc=2（期头解析失败），不扩大业务
  C  P05-BUG-04 `counts.abstracts_ok` 与 docx 摘要只收中文来源；缺中文仍保留目录
  D  `dirpush.py --check-out-root <path> [--json]`：只读预检，rc=0、零写、
     stdout `{"schema":1,"ok":true,"warnings":[...]}`，判据与 dirpush 仓库保护同源

全部夹具为合成内容（假标题/假作者/假摘要），不读真实稿件；临时目录在系统 temp 下。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECKOUT = os.path.dirname(ENGINE)
# 官方 runner（Engine/tools/run_engine_tests.sh）的 PYTHONPATH 只有 Engine/vendor；
# 脚本目录 tests/ 在 sys.path 但 Engine 根不在，故显式引导（同 tests/test_infocheck_toc.py:26）。
sys.path.insert(0, ENGINE)
PY = sys.executable
ENV = dict(os.environ, PYTHONPATH=ENGINE + os.pathsep + os.path.join(ENGINE, "vendor"))

pass_n = 0
fails: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    global pass_n
    if ok:
        pass_n += 1
        print(f"PASS  {name}")
    else:
        fails.append(name)
        print(f"FAIL  {name}  {detail}")


def w(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([PY, os.path.join(ENGINE, "dirpush.py"), *args],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=ENV, cwd=CHECKOUT)


def jrun(*args: str) -> tuple[int, dict | None, str]:
    r = run(*args)
    try:
        obj = json.loads(r.stdout)
    except ValueError:
        obj = None
    return r.returncode, obj, r.stderr


def tree_sha(root: str) -> str:
    h = hashlib.sha256()
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(base, f)
            h.update(os.path.relpath(p, root).encode("utf-8"))
            h.update(open(p, "rb").read())
    return h.hexdigest()


def issue_dir(root: str, year: int, number: int, total: int, *,
              label: str | None = None, cn: bool = True, en: bool = True,
              header_number: str | None = None,
              header_total: str | None = None) -> str:
    """合成一期（假数据）：000 目录两份 tex + 两篇假文章。"""
    d = os.path.join(root, label or f"{year}年第{number}期({total})")
    num_s = header_number or str(number)
    tot_s = header_total or str(total)
    toc = os.path.join(d, "000 Table of Contents")
    hdr = ("\\begin{flushright}\n\\heiti{逻辑学研究（双月刊）\\\\\n"
           f"第\\ 19 卷，第\\ {num_s} 期，总第\\ {tot_s} 期}}\\\\\n"
           f"\\heiti{{{year} 年第\\ {num_s} 期，6月\\ 18 日出版}}\n\\end{{flushright}}\n")
    body = ("{\\large ~~~~ 假标题一}\n&\\textit{\\large ~~~~ 张三，李四}\n& 1\\\\\n\\vdistance\n"
            "{\\large 假标题二}\n&\\textit{\\large 王五}\n& 2\\\\\n\\vdistance\n")
    host = "{\\large \\bf{专栏：假专栏}}&&\\textit{\\large 主持人：假主持}\n\\\\[3.0 ex]\n"
    zh = ("\\documentclass{ctexart}\n\\begin{document}\n" + hdr
          + "\\vspace{4ex}\n\\begin{tabularx}{\\textwidth}\n{l@{\\hspace{-0.3em}}r}\n"
          + host + "%中间主体\n" + body + "\\end{tabularx}\n\\end{document}\n")
    w(os.path.join(toc, "Chinese Content.tex"), zh)
    if en:
        en_tex = ("\\documentclass{ctexart}\n\\begin{document}\n"
                  "\\begin{tabularx}{\\textwidth}{l@{\\hspace{4em}}r}\n"
                  "\\large  \\bf{Column: Fake Column}\n\\\\[6.2mm]\n%中间主体\n"
                  "\\large ~~~~ Fake Title One\\\\\n\\textit{{~~~~  San Zhang}}\n& 1\\\\\n\\vdistance\n"
                  "\\large Fake Title Two\\\\\n\\textit{{Wu Wang}}\n& 2\\\\\n\\vdistance\n"
                  "\\end{tabularx}\n\\end{document}\n")
        w(os.path.join(toc, "contents.tex"), en_tex)
    for i, (t, a, ab) in enumerate((("假标题一", "张三", "假摘要甲。"),
                                    ("假标题二", "王五", "假摘要乙。")), 1):
        if cn:
            tex = ("\\documentclass{article}\n\\begin{document}\n"
                   f"\\newcommand{{\\mytitleCN}}{{{t}}}\n"
                   f"\\newcommand{{\\myfirstauthorCN}}{{{a}}}\n"
                   f"\\newcommand{{\\myfirstaffiliationCN}}{{假单位}}\n"
                   f"\\newcommand{{\\myabstractCN}}{{{ab}}}\n"
                   "\\end{document}\n")
        else:  # 无中文字段：英文回落模板
            tex = ("\\documentclass{article}\n\\begin{document}\n"
                   f"\\newcommand{{\\mytitle}}{{Fake Title {i}}}\n"
                   f"\\newcommand{{\\myfirstauthor}}{{Author {i}}}\n"
                   f"\\newcommand{{\\myfirstaffiliation}}{{Fake Aff}}\n"
                   f"\\newcommand{{\\myabstract}}{{Fake abstract {i}.}}\n"
                   "\\end{document}\n")
        w(os.path.join(d, f"{i:02d} Fake_{i}", f"Fake_{i}.tex"), tex)
    return d


work = tempfile.mkdtemp(prefix="p05_pushcopy_")
try:
    # ── A. P05-BUG-01：输出根落在输入期目录内（当期）────────────────────
    a_root = os.path.join(work, "a")
    d = issue_dir(a_root, 2026, 3, 88)
    before = tree_sha(d)
    rc, obj, err = jrun("--issue", d, "--out", d, "--json")
    after = tree_sha(d)
    check("(A1) --out=<期目录> → rc=2、零写、stderr 含「期目录内/作者来稿只读」",
          rc == 2 and before == after
          and "期目录内" in err and "作者来稿只读" in err
          and not any(x.startswith(("逻辑学研究", "目录摘要")) for x in os.listdir(d)),
          f"rc={rc} changed={before != after} err={err.strip()[:80]!r}")
    sub = os.path.join(d, "outsub")
    before = tree_sha(d)
    rc, obj, err = jrun("--issue", d, "--out", sub, "--json")
    after = tree_sha(d)
    check("(A2) --out=<期目录>/outsub → rc=2、子目录未创建、零写",
          rc == 2 and before == after and not os.path.isdir(sub) and "期目录内" in err,
          f"rc={rc} changed={before != after} sub={os.path.isdir(sub)}")
    rc, obj, err = jrun("--issue", d, "--out", sub, "--json", "--dry-run")
    check("(A3) BUG-01 dry-run 同样拒绝（预览=生成），不创建子目录",
          rc == 2 and not os.path.isdir(sub) and "期目录内" in err,
          f"rc={rc} sub={os.path.isdir(sub)}")
    check("(A4) 拒绝时 JSON 仍是同 schema 的 ok:false（issue=null）",
          obj is not None and obj.get("ok") is False and obj.get("issue") is None
          and isinstance(obj.get("warnings"), list) and obj["warnings"],
          f"obj={obj}")

    # ── A5. P05-BUG-01：年度模式（--issue 目录 / 任何被扫描的期目录）
    a2_root = os.path.join(work, "a2")
    d3 = issue_dir(a2_root, 2026, 3, 88)
    d4 = issue_dir(a2_root, 2026, 4, 89)
    before_root = tree_sha(a2_root)
    rc, obj, err = jrun("--issue", d3, "--annual", "--year", "2026",
                        "--out", d3, "--json")
    check("(A5) 年度 --out=<--issue 目录> → rc=2、零写",
          rc == 2 and tree_sha(a2_root) == before_root and "期目录内" in err,
          f"rc={rc} err={err.strip()[:80]!r}")
    rc, obj, err = jrun("--issue", d3, "--annual", "--year", "2026",
                        "--out", d4, "--json")
    check("(A6) 年度 --out=<被扫描的兄弟期目录> → rc=2、零写",
          rc == 2 and tree_sha(a2_root) == before_root and "期目录内" in err,
          f"rc={rc} err={err.strip()[:80]!r}")
    rc, obj, err = jrun("--issue", d3, "--annual", "--year", "2026",
                        "--out", os.path.join(d4, "annual_out"), "--json", "--dry-run")
    check("(A7) 年度 dry-run 落在兄弟期目录子路径 → 同样拒绝",
          rc == 2 and not os.path.isdir(os.path.join(d4, "annual_out")),
          f"rc={rc}")

    # ── B. P05-BUG-03：无法识别期号的期目录 → 年度 warnings 诚实提示 ──
    b_root = os.path.join(work, "b", "annual_src")
    issue_dir(b_root, 2022, 4, 65)
    issue_dir(b_root, 2022, 5, 66)
    issue_dir(b_root, 2022, 6, 67)
    d6a = os.path.join(b_root, "2022年第6A期(67A)")
    issue_dir(b_root, 2022, 6, 67, label="2022年第6A期(67A)",
              header_number="6A", header_total="67A")
    out_b = os.path.join(work, "b", "out")
    rc, obj, err = jrun("--issue", os.path.join(b_root, "2022年第4期(65)"),
                        "--annual", "--year", "2022", "--out", out_b, "--json")
    ann = (obj or {}).get("annual") or {}
    warn = "\n".join((obj or {}).get("warnings") or [])
    check("(B1) 年度 2022：6A 期未纳入（included=[4,5,6]，不造业务）",
          rc == 0 and ann.get("included") == [4, 5, 6],
          f"rc={rc} included={ann.get('included')}")
    check("(B2) 年度 JSON warnings[] 诚实提示「发现期目录 2022年第6A期(67A) 无法识别期号，未纳入年度」",
          rc == 0 and "发现期目录" in warn and "2022年第6A期(67A)" in warn
          and "无法识别期号" in warn and "未纳入年度" in warn,
          f"warn={warn[:200]!r}")
    r = run("--issue", os.path.join(b_root, "2022年第4期(65)"),
            "--annual", "--year", "2022", "--out", out_b)
    check("(B3) 年度非 JSON 模式：stderr 也出现同一条提示",
          r.returncode == 0 and "2022年第6A期(67A)" in r.stderr
          and "无法识别期号" in r.stderr,
          f"rc={r.returncode} stderr={r.stderr.strip()[:160]!r}")
    rc, obj, err = jrun("--issue", d6a, "--out", os.path.join(work, "b", "out6a"),
                        "--json", "--dry-run")
    check("(B4) 当期模式读 6A 期 = 既有 rc=2 期头解析失败（不扩大业务）",
          rc == 2 and "期头解析失败" in err,
          f"rc={rc} err={err.strip()[:100]!r}")

    # ── C. P05-BUG-04：abstracts_ok 只计中文来源 ─────────────────────
    c_root = os.path.join(work, "c")
    d_cn = issue_dir(c_root, 2026, 3, 88)
    rc, obj, err = jrun("--issue", d_cn, "--out", os.path.join(work, "c", "out_cn"),
                        "--json", "--dry-run")
    cnt = (obj or {}).get("counts") or {}
    check("(C1) 中文模板计数不变：abstracts_ok=2、abstracts_missing=0",
          rc == 0 and cnt.get("abstracts_ok") == 2 and cnt.get("abstracts_missing") == 0,
          f"counts={cnt}")
    # R3 缺陷 4：默认体例改由稿件语言决定（全英文 → 中英对照，需要 contents.tex）。
    # 英文模板仍保留目录；摘要不再回落英文。为新默认补齐 contents.tex。
    d_fb = issue_dir(c_root, 2026, 7, 92, cn=False)
    out_fb = os.path.join(work, "c", "out_fb")
    rc, obj, err = jrun("--issue", d_fb, "--out", out_fb, "--json", "--dry-run")
    cnt = (obj or {}).get("counts") or {}
    warn = "\n".join((obj or {}).get("warnings") or [])
    check("(C2) 英文模板：abstracts_ok=0（只计中文来源）",
          rc == 0 and cnt.get("abstracts_ok") == 0,
          f"counts={cnt}")
    check("(C2b) 缺中文摘要：abstracts_missing == articles == 2",
          cnt.get("articles") == 2 and cnt.get("abstracts_missing") == 2,
          f"counts={cnt}")
    missing = (obj or {}).get("missing") or []
    check("(C2c) 保留元数据回落提示，missing 明确逐篇缺中文摘要",
          "回落" in warn and "模板无中文字段" in warn
          and all(any(item.startswith(f"{i:02d} Fake_{i}: myabstract")
                      for item in missing) for i in (1, 2)),
          f"warn={warn[:200]!r}")
    # 元数据回落 warning 仍保留；摘要资格与之独立。
    from slcn.pushcopy import collect as PC  # noqa: E402
    fb = PC.collect_issue(d_fb, with_en_toc=False, out_root=out_fb)
    fb_warns = "\n".join(w for a in fb.articles for w in a.warnings)
    check("(C3) 元数据仍给「模板无中文字段」warning，摘要无中文资格",
          "模板无中文字段" in fb_warns and not any(a.has_cn_abstract for a in fb.articles),
          f"warnings={fb_warns[:160]!r}")
    rr = run("--issue", d_fb, "--out", out_fb, "--json")
    docx = os.path.join(out_fb, "2026 年第 7 期",
                        "逻辑学研究2026年第7期目录摘要.docx")
    xml = ""
    if os.path.isfile(docx):
        import zipfile
        with zipfile.ZipFile(docx) as z:
            xml = z.read("word/document.xml").decode("utf-8")
    check("(C4) Word 不含英文摘要或空摘要节，仍保留双语目录",
          rr.returncode == 0 and os.path.isfile(docx)
          and all(f"Fake abstract {i}." not in xml for i in (1, 2))
          and "论文摘要" not in xml and "摘要：" not in xml
          and all(title in xml for title in ("假标题一", "假标题二",
                                              "Fake Title One", "Fake Title Two")),
          f"rc={rr.returncode} exists={os.path.isfile(docx)}")

    # 原始调用方可绕过 collect：即使 abstract 非空，也必须检查中文资格。
    from dataclasses import replace
    from slcn.pushcopy.render_docx import render_issue_docx
    import zipfile

    for bilingual in (False, True):
        raw_en = PC.Article(folder="raw-en", title_lines=["英文摘要专用标题"],
                            abstract="Raw English abstract must stay out.", abstract_is_cn=False)
        raw_review_en = replace(raw_en, folder="raw-review-en", is_book_review=True)
        raw_blank = replace(raw_en, folder="raw-blank", abstract=" \t ", abstract_is_cn=True)
        raw_cn = PC.Article(folder="raw-cn", title_lines=["中文摘要专用标题"],
                            abstract="普通中文摘要保留。", abstract_is_cn=True)
        raw_review_cn = replace(raw_cn, folder="raw-review-cn", is_book_review=True,
                                abstract="书评中文摘要保留。")
        for mixed in (False, True):
            raw_issue = replace(fb, with_en_toc=bilingual,
                                articles=[raw_en, raw_review_en, raw_blank]
                                + ([raw_cn, raw_review_cn] if mixed else []))
            raw_path = os.path.join(work, "c", f"raw-{bilingual}-{mixed}.docx")
            render_issue_docx(raw_issue, raw_path)
            with zipfile.ZipFile(raw_path) as archive:
                raw_xml = archive.read("word/document.xml").decode("utf-8")
            check(f"(C5) 原始 Article 防御 bi={bilingual} mixed={mixed}：只收有效中文",
                  "Raw English abstract must stay out." not in raw_xml
                  and "英文摘要专用标题" not in raw_xml
                  and ("论文摘要" in raw_xml) == mixed
                  and raw_xml.count("摘要：") == (2 if mixed else 0)
                  and ("普通中文摘要保留。" in raw_xml) == mixed
                  and ("书评中文摘要保留。" in raw_xml) == mixed
                  and "假标题一" in raw_xml and "假标题二" in raw_xml)

    review_issue = issue_dir(os.path.join(work, "c", "review"), 2026, 3, 88)
    review_source = os.path.join(review_issue, "02 Fake_2", "Fake_2.tex")
    w(review_source, "\\newcommand{\\myarticletype}{bookreview}\n"
      + open(review_source, encoding="utf-8").read())
    for bilingual in (False, True):
        rc, obj, err = jrun("--issue", review_issue, "--out",
                            os.path.join(work, "c", f"review-out-{bilingual}"),
                            *(["--with-en-toc"] if bilingual else []), "--json")
        review_xml = ""
        if rc == 0:
            with zipfile.ZipFile(obj["outputs"][0]) as archive:
                review_xml = archive.read("word/document.xml").decode("utf-8")
        counts = (obj or {}).get("counts") or {}
        check(f"(C6) 中文书评合成端到端 bi={bilingual}：中文摘要确实收录",
              rc == 0 and counts.get("book_reviews") == 1
              and counts.get("review_abstracts") == 1
              and counts.get("abstracts_missing") == 0
              and "假摘要甲。" in review_xml and "假摘要乙。" in review_xml
              and review_xml.count("摘要：") == 2,
              f"rc={rc} counts={counts} err={err[:160]}")

    # ── D. 只读预检 --check-out-root ─────────────────────────────────
    inside_repo = os.path.join(CHECKOUT, "Engine", "out", "p05_check_out_probe")
    rc, obj, err = jrun("--check-out-root", inside_repo, "--json")
    warn = (obj or {}).get("warnings") or []
    check("(D1) --check-out-root <公开仓内> --json → rc=0、schema=1、ok=true、warnings 非空",
          rc == 0 and obj is not None and obj.get("schema") == 1
          and obj.get("ok") is True and isinstance(warn, list) and warn
          and any("公开仓" in x for x in warn),
          f"rc={rc} obj={obj}")
    check("(D2) --check-out-root 零写：不创建被检查的路径",
          not os.path.exists(inside_repo))
    outside = os.path.join(work, "outside_out")
    rc, obj, err = jrun("--check-out-root", outside, "--json")
    check("(D3) 仓库外路径 → warnings 为空、rc=0",
          rc == 0 and obj is not None and obj.get("ok") is True
          and (obj.get("warnings") or []) == [] and not os.path.exists(outside),
          f"rc={rc} obj={obj}")
    r = run("--check-out-root", inside_repo)
    check("(D4) 非 JSON 模式打印 warning 行（stderr 含 WARNING + 公开仓），rc=0",
          r.returncode == 0 and "WARNING" in r.stderr and "公开仓" in r.stderr
          and not os.path.exists(inside_repo),
          f"rc={r.returncode} err={r.stderr.strip()[:120]!r}")
    check("(D5) --check-out-root 不要求 --issue（顶层只读模式）",
          rc == 0 and "--issue" not in r.stderr,
          f"rc={r.returncode}")
    # argparse 不再强制 --issue，普通模式缺参数仍须 rc=2 而非吞掉
    rc6, obj6, err6 = jrun("--json")
    check("(D6) 普通模式缺 --issue → rc=2、JSON ok:false、stderr 中文原因",
          rc6 == 2 and (obj6 or {}).get("ok") is False and "缺少 --issue" in err6,
          f"rc={rc6} obj={(obj6 or {}).get('ok')} err={err6.strip()[:120]!r}")

    # ── E. B-408：只读已采用的新目录（全部为 _source 生成的合成 TeX）──
    from pathlib import Path
    from unittest.mock import patch
    from slcn.toc import TocEntry as SourceEntry, TocSettings
    from slcn.tocflow import _source

    d_flow = issue_dir(os.path.join(work, "flow"), 2026, 3, 88)
    flow_out = os.path.join(work, "flow_out")
    source_entries = [
        SourceEntry(folderName="01 Fake_1", chineseTitle=r"假标题\textbf{一}",
                    englishTitle=r"Fake \emph{Title} One", chineseAuthors=["张三", "李四"],
                    englishAuthors=["San Zhang", "Si Li"], page=17),
        SourceEntry(folderName="02 Fake_2", chineseTitle="假标题二",
                    englishTitle="Fake Title Two", chineseAuthors=["王五"],
                    englishAuthors=["Wu Wang"], page=123),
    ]
    flow_settings = TocSettings(columnKind="专栏", columnName="假专栏",
                                columnNameEN="Fake Column", columnHost=r"假\textbf{主持}",
                                columnArticles=["01 Fake_1"],
                                bookSymposiumArticles=["02 Fake_2"])
    zh_flow = _source(source_entries, flow_settings, "zh", "19", "3", "2026", "88")
    en_flow = _source(source_entries, flow_settings, "en", "19", "3", "2026", "88")
    flow_zh, flow_en = PC.toc_files(d_flow)
    w(flow_zh, zh_flow)
    w(flow_en, en_flow)
    # 候选故意与正式 000 冲突；采集不得打开它，也不得采用它的数据。
    candidate = os.path.join(d_flow, ".toc-candidates", "unadopted")
    w(os.path.join(candidate, "Chinese Content.tex"), zh_flow.replace("2026", "2099"))
    w(os.path.join(candidate, "contents.tex"), "INVALID UNADOPTED CANDIDATE")
    before_flow = tree_sha(d_flow)
    real_open = open
    real_path_open = Path.open
    candidate_reads: list[str] = []
    def formal_only(path, *args, **kwargs):
        if isinstance(path, (str, bytes, os.PathLike)):
            if ".toc-candidates" in os.fsdecode(path):
                candidate_reads.append(os.fsdecode(path))
                raise AssertionError("读取了候选临时区")
        return real_open(path, *args, **kwargs)
    def formal_path_only(path, *args, **kwargs):
        if ".toc-candidates" in str(path):
            candidate_reads.append(str(path))
            raise AssertionError("读取了候选临时区")
        return real_path_open(path, *args, **kwargs)
    with patch("builtins.open", side_effect=formal_only), patch.object(
            Path, "open", new=formal_path_only):
        flow = PC.collect_issue(d_flow, with_en_toc=True, out_root=flow_out)
    check("(E1) 新目录期头卷/期/总期/日期完整解析",
          (flow.vol, flow.number, flow.total, flow.year, flow.month, flow.day)
          == (19, 3, 88, 2026, 6, 18))
    check("(E2) 专栏和带嵌套格式的主持人、英文栏目均保留",
          flow.column == PC.Column("专栏", "假专栏", "假主持")
          and flow.en_column == PC.Column("Column", "Fake Column"))
    check("(E3) 双语标题署名保留，页码/宏定义/书评标题不混入条目",
          [(e.title_lines, e.authors) for e in flow.zh_entries]
          == [(["假标题一"], ["张三，李四"]), (["假标题二"], ["王五"])]
          and [(e.title_lines, e.authors) for e in flow.en_entries]
          == [(["Fake Title One"], ["San Zhang, Si Li"]), (["Fake Title Two"], ["Wu Wang"])])
    check("(E4) 书评缩进不冒充普通专栏成员，中英一致",
          [e.is_column for e in flow.zh_entries] == [True, False]
          and [e.is_column for e in flow.en_entries] == [True, False])
    check("(E5) 采集全程只读正式 000、未读取候选、输入指纹不变",
          not candidate_reads and tree_sha(d_flow) == before_flow
          and not os.path.exists(flow_out))
    rc, obj, err = jrun("--issue", d_flow, "--out", flow_out, "--with-en-toc",
                        "--json")
    flow_docx = os.path.join(flow_out, "2026 年第 3 期", "逻辑学研究2026年第3期目录摘要.docx")
    flow_xml = ""
    if os.path.isfile(flow_docx):
        import zipfile
        with zipfile.ZipFile(flow_docx) as z:
            flow_xml = z.read("word/document.xml").decode("utf-8")
    check("(E6) 新目录 CLI 生成双语推送文案、标题署名和主持人入 DOCX",
          rc == 0 and (obj or {}).get("ok") is True
          and all(t in flow_xml for t in ("假标题一", "假标题二", "Fake Title One",
                                          "San Zhang, Si Li", "假主持"))
          and r"\TOCEntry" not in flow_xml, f"rc={rc} err={err[:200]}")

    def flow_rejected(zh: str, en: str = en_flow) -> bool:
        w(flow_zh, zh)
        w(flow_en, en)
        try:
            PC.collect_issue(d_flow, with_en_toc=True, out_root=flow_out)
        except PC.CollectError:
            return True
        return False

    check("(E7) 新期头缺总期仍拒绝（不得从目录名/候选补齐）",
          flow_rejected(zh_flow.replace("总第 88 期", "")))
    check("(E8) 新主体无条目仍拒绝（宏定义不算条目）",
          flow_rejected("\n".join(line for line in zh_flow.splitlines()
                                  if not line.startswith(r"\TOCEntry{"))))
    first_row = next(line for line in zh_flow.splitlines() if line.startswith(r"\TOCEntry{"))
    for label, bad_row in (
            ("页码非数字", first_row.replace("}{17}{", "}{BAD}{")),
            ("参数缺失", first_row[:first_row.rfind("{")]),
            ("不配平", first_row[:-1]),
            ("尾随额外参数", first_row + "{EXTRA}"),
            ("空标题", first_row.replace(r"{假标题\textbf{一}}", "{}")),
            ("标识非法", first_row.replace(source_entries[0].folderName.encode().hex(), "not-hex"))):
        check(f"(E9) 损坏新条目：{label}仍拒绝",
              flow_rejected(zh_flow.replace(first_row, bad_row)))
    check("(E10) 损坏英文新主体仍拒绝双语输出",
          flow_rejected(zh_flow, en_flow.replace(r"\end{document}", "")))
    w(flow_zh, zh_flow)
    os.remove(flow_en)
    try:
        PC.collect_issue(d_flow, with_en_toc=True, out_root=flow_out)
        missing_en_rejected = False
    except PC.CollectError:
        missing_en_rejected = True
    check("(E11) 缺正式英文目录不得从候选补齐", missing_en_rejected)
    os.remove(flow_zh)
    try:
        PC.collect_issue(d_flow, with_en_toc=True, out_root=flow_out)
        missing_zh_rejected = False
    except PC.CollectError:
        missing_zh_rejected = True
    check("(E12) 缺正式中文目录不得从候选补齐", missing_zh_rejected)

    # 无普通专栏时，书评标题不能被采成栏目或额外条目。
    book_only = TocSettings(bookSymposiumArticles=["01 Fake_1", "02 Fake_2"])
    for lang, path in (("zh", flow_zh), ("en", flow_en)):
        w(path, _source(source_entries, book_only, lang, "19", "3", "2026", "88"))
    book_flow = PC.collect_issue(d_flow, with_en_toc=True, out_root=flow_out)
    check("(E13) 纯书评双语目录：无虚构栏目、无额外条目",
          book_flow.column is None and book_flow.en_column is None
          and len(book_flow.zh_entries) == len(book_flow.en_entries) == 2
          and not any(e.is_column for e in book_flow.zh_entries + book_flow.en_entries))

    # ── F. B-411：正式新旧目录分区 → 当期/年度中文/双语 DOCX ─────────
    import zipfile
    from lxml import etree
    from slcn import toctemplate
    from slcn.toc import chinese_entry, english_entry

    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    q = lambda name: "{" + ns["w"] + "}" + name

    rc, obj, err = jrun("--issue", d_flow, "--out", flow_out, "--with-en-toc", "--json")
    check("(F) 纯书评分区 CLI 正常生成", rc == 0 and (obj or {}).get("ok") is True,
          f"rc={rc} err={err[:200]}")
    if rc == 0:
        with zipfile.ZipFile(obj["outputs"][0]) as archive:
            book_doc = etree.fromstring(archive.read("word/document.xml"))
        book_rows = ["".join(row.xpath(".//w:t/text()", namespaces=ns))
                     for row in book_doc.findall("w:body/w:tbl/w:tr", ns)]
        check("(F) 纯书评每段首条前有一次标题，不生成主持人或普通栏目",
              book_rows.count("书评专栏") == book_rows.count("Book Symposium") == 1
              and "Fake Title One" in book_rows[book_rows.index("Book Symposium") + 1]
              and "假标题一" in book_rows[book_rows.index("书评专栏") + 1]
              and not any("主持人" in text or "Fake Column" in text for text in book_rows))

    unmarked = issue_dir(os.path.join(work, "unmarked-review"), 2026, 3, 88)
    unmarked_source = os.path.join(unmarked, "02 Fake_2", "Fake_2.tex")
    w(unmarked_source, "\\newcommand{\\myarticletype}{bookreview}\n"
      + open(unmarked_source, encoding="utf-8").read())
    rc, obj, err = jrun("--issue", unmarked, "--out", os.path.join(work, "unmarked-review-out"),
                        "--with-en-toc", "--json")
    check("(F) 无分区标记的书评稿件 CLI 正常生成", rc == 0 and (obj or {}).get("ok") is True,
          f"rc={rc} err={err[:200]}")
    if rc == 0:
        with zipfile.ZipFile(obj["outputs"][0]) as archive:
            unmarked_doc = etree.fromstring(archive.read("word/document.xml"))
        unmarked_text = "".join(unmarked_doc.xpath("//w:t/text()", namespaces=ns))
        check("(F) 书评稿件类型不反推目录分区，不覆盖普通栏目",
              "书评专栏" not in unmarked_text and "Book Symposium" not in unmarked_text
              and "专栏：假专栏" in unmarked_text and "Column: Fake Column" in unmarked_text)

    book_entries = [
        SourceEntry(folderName=f"0{i} Fake_{i}", chineseTitle=f"假标题{zh}",
                    englishTitle=f"Fake Title {en}", chineseAuthors=[author],
                    englishAuthors=[f"Author {i}"], page=str(i))
        for i, zh, en, author in ((1, "一", "One", "甲"), (2, "二", "Two", "乙"),
                                   (3, "三", "Three", "丙"))]

    def marked_issue(parent, number, kind, shape, *, with_books=True):
        directory = issue_dir(parent, 2026, number, 85 + number)
        w(os.path.join(directory, "03 Fake_3", "Fake_3.tex"),
          "\\newcommand{\\mytitleCN}{假标题三}\n"
          "\\newcommand{\\myfirstauthorCN}{丙}\n"
          "\\newcommand{\\myabstractCN}{合成摘要丙。}\n"
          "\\begin{document}Synthetic body.\\end{document}\n")
        # Both marked members are ordinary articles: the TOC section must not
        # be inferred from article type, nor counted as an extra entry.
        settings = TocSettings(columnKind=kind,
                               columnName="假栏目" if kind else "",
                               columnNameEN="Fake Column" if kind else "",
                               columnHost="假主持" if kind else "",
                               columnArticles=["01 Fake_1"] if kind else [],
                               bookSymposiumArticles=["02 Fake_2", "03 Fake_3"] if with_books else [])
        for lang, path in zip(("zh", "en"), PC.toc_files(directory)):
            if shape == "flow":
                text = _source(book_entries, settings, lang, "19", str(number), "2026", str(85 + number))
            else:
                chinese = lang == "zh"
                if chinese:
                    old = open(path, encoding="utf-8").read()
                    head = old[:old.index(r"\begin{tabularx}")]
                else:
                    head = "\\documentclass{ctexart}\n\\begin{document}\n"
                spec = toctemplate.canonical_column_spec(os.path.basename(path), is_column=bool(kind))
                begin = r"\begin{tabularx}{\textwidth}" + spec + "\n"
                heading = ""
                if kind:
                    if chinese:
                        heading = (r"{\large \bf{" + kind + r"：假栏目}}&&\textit{\large 主持人：假主持}"
                                   + "\n\\\\[3.0 ex]\n")
                    else:
                        label = "Special Issue" if kind == "专辑" else "Column"
                        heading = r"\large \bf{" + label + ": Fake Column}\n\\\\[6.2mm]\n"
                entry = chinese_entry if chinese else english_entry
                first = entry(book_entries[0], bool(kind), 1000)
                rest = "\n\\vdistance\n".join(entry(e, False, 1000) for e in book_entries[1:])
                if shape == "legacy-split":
                    # toc.py's two-table boundary: deliberately NO trailing
                    # vdistance on table 1. Book heading starts table 2.
                    boundary = "\n\\end{tabularx}\n\\par\\noindent\n" + begin
                else:
                    boundary = "\n\\vdistance\n"
                text = (head + begin + heading + "%中间主体\n" + first + boundary
                        + (toctemplate.book_symposium_heading(chinese) + "\n" if with_books else "") + rest
                        + "\n\\end{tabularx}\n\\end{document}\n")
                if shape == "legacy-split":
                    first_body = text.split(r"\end{tabularx}", 1)[0]
                    check(f"(F) {kind or '无栏目'}/{lang} 双表反例首表无尾 vdistance",
                          not first_body.rstrip().endswith(r"\vdistance"))
            w(path, text)
        return directory

    def verify_book_docx(path, *, bilingual, tables, label):
        with zipfile.ZipFile(path) as archive:
            doc = etree.fromstring(archive.read("word/document.xml"))
        found = doc.findall("w:body/w:tbl", ns)
        check(f"(F) {label} 按期保留表格数", len(found) == tables)
        for ti, table in enumerate(found):
            rows = table.findall("w:tr", ns)
            text = ["".join(row.xpath(".//w:t/text()", namespaces=ns)) for row in rows]
            expected = [("书评专栏", "假标题一", "假标题二", "假标题三")]
            if bilingual:
                expected.insert(0, ("Book Symposium", "Fake Title One", "Fake Title Two", "Fake Title Three"))
            for heading, previous, first, last in expected:
                positions = [i for i, value in enumerate(text) if value == heading]
                check(f"(F) {label}/{ti}/{heading} 独立标题只一次且在首成员前",
                      len(positions) == 1 and positions[0] > 0
                      and positions[0] + 2 < len(text)
                      and previous in text[positions[0] - 1]
                      and first in text[positions[0] + 1] and last in text[positions[0] + 2])
                if len(positions) != 1:
                    continue
                index = positions[0]
                row = rows[index]
                cells = row.findall("w:tc", ns)
                keep = row.findall(".//w:pPr/w:keepNext", ns)
                check(f"(F) {label}/{ti}/{heading} 全宽无主持人并防孤标题",
                      len(cells) == 1 and cells[0].find("w:tcPr/w:gridSpan", ns).get(q("val")) == "2"
                      and "主持人" not in text[index] and bool(keep)
                      and all(el.get(q("val")) == "1" for el in keep)
                      and row.find("w:trPr/w:cantSplit", ns) is not None
                      and rows[index + 1].find("w:trPr/w:cantSplit", ns) is not None)
                borders = cells[0].find("w:tcPr/w:tcBorders", ns)
                middle = rows[index + 1].findall("w:tc", ns)
                final = rows[index + 2].findall("w:tc", ns)
                check(f"(F) {label}/{ti}/{heading} 分组首中末边框正确",
                      borders.find("w:top", ns).get(q("val")) == "single"
                      and borders.find("w:bottom", ns).get(q("val")) == "nil"
                      and all(cell.find("w:tcPr/w:tcBorders/w:bottom", ns).get(q("val")) == "nil"
                              for cell in middle)
                      and all(cell.find("w:tcPr/w:tcBorders/w:bottom", ns) is None for cell in final))
                sides = ["top", "left", "bottom", "right", "insideH", "insideV", "tl2br", "tr2bl"]
                edges = [cell.find("w:tcPr/w:tcBorders", ns) for cell in cells + middle + final]
                check(f"(F) {label}/{ti}/{heading} 边框元素顺序符合 OOXML",
                      all([sides.index(edge.tag.split("}")[-1]) for edge in border]
                          == sorted(sides.index(edge.tag.split("}")[-1]) for edge in border)
                          for border in edges if border is not None))
            if not bilingual:
                check(f"(F) {label}/{ti} 仅中文不加英文分区", "Book Symposium" not in text)
            # Only book headings add rows; no phantom host or duplicate entries.
            entry_count = sum("假标题" in value or "Fake Title" in value for value in text)
            check(f"(F) {label}/{ti} 分区不计篇目，标题与作者行序不变",
                  entry_count == (6 if bilingual else 3))
        return doc

    for shape in ("flow", "legacy", "legacy-split"):
        for kind in ("", "专栏", "专辑"):
            for bilingual in (False, True):
                label = f"{shape}/{kind or '无栏目'}/{'bi' if bilingual else 'zh'}"
                parent = os.path.join(work, "b411", shape, kind or "none", str(bilingual), "input")
                output = os.path.join(work, "b411", shape, kind or "none", str(bilingual), "output")
                inputs = [marked_issue(parent, n, kind, shape) for n in (3, 4)]
                fingerprint = tree_sha(parent)
                for directory in inputs:
                    collected = PC.collect_issue(directory, with_en_toc=bilingual, out_root=output)
                    check(f"(F) {label} 标记来自正式目录且与文章类型独立",
                          [e.is_book_symposium for e in collected.zh_entries] == [False, True, True]
                          and not any(a.is_book_review for a in collected.articles)
                          and [e.is_column for e in collected.zh_entries] == [bool(kind), False, False])
                    extra = ["--with-en-toc"] if bilingual else []
                    rc, obj, err = jrun("--issue", directory, "--out", output, "--json", *extra)
                    check(f"(F) {label} 当期 CLI 端到端成功", rc == 0 and (obj or {}).get("ok") is True,
                          f"rc={rc} err={err[:200]}")
                    if rc != 0:
                        continue
                    path = obj["outputs"][0]
                    doc = verify_book_docx(path, bilingual=bilingual, tables=1, label=label + "/当期")
                    text = "".join(doc.xpath("//w:t/text()", namespaces=ns))
                    check(f"(F) {label} 书评标题与普通栏目共存、无虚构主持人",
                          ((kind + "：假栏目") in text and text.count("主持人：假主持") == 1) if kind
                          else "主持人" not in text and "Fake Column" not in text)
                    before_docx = open(path, "rb").read()
                    rc2, _, _ = jrun("--issue", directory, "--out", output, "--json", *extra)
                    check(f"(F) {label} 同输入重复生成逐字节一致", rc2 == 0 and open(path, "rb").read() == before_docx)
                rc, obj, err = jrun("--issue", inputs[0], "--out", output, "--annual", "--year", "2026", "--json")
                check(f"(F) {label} 年度 CLI 按期体例还原成功", rc == 0 and (obj or {}).get("annual", {}).get("included") == [3, 4],
                      f"rc={rc} err={err[:200]}")
                if rc == 0:
                    annual_doc = verify_book_docx(obj["outputs"][0], bilingual=bilingual, tables=2, label=label + "/年度")
                    if kind:
                        annual_text = "".join(annual_doc.xpath("//w:t/text()", namespaces=ns))
                        check(f"(F) {label} 年度同一期的原栏目与书评专栏并存",
                              annual_text.count(kind + "：假栏目") == annual_text.count("主持人：假主持") == 2
                              and annual_text.count("Fake Column") == (2 if bilingual else 0))
                check(f"(F) {label} 新旧正式目录与源稿均零写入", tree_sha(parent) == fingerprint)

    # 年度双语只有普通专栏/专辑时，也必须按正式目录保留分区标题。
    for shape in ("flow", "legacy", "legacy-split"):
        for kind, en_label in (("专栏", "Column"), ("专辑", "Special Issue")):
            label = f"{shape}/{kind}/无书评/年度双语"
            parent = os.path.join(work, "ordinary-annual", shape, kind, "input")
            output = os.path.join(work, "ordinary-annual", shape, kind, "output")
            inputs = [marked_issue(parent, n, kind, shape, with_books=False) for n in (3, 4)]
            fingerprint = tree_sha(parent)
            # 年度沿用各期已选择的双语体例。
            for directory in inputs:
                rc, obj, err = jrun("--issue", directory, "--out", output, "--with-en-toc", "--json")
                check(f"(F) {label} 当期双语选择成功", rc == 0 and (obj or {}).get("ok") is True,
                      f"rc={rc} err={err[:200]}")
            rc, obj, err = jrun("--issue", inputs[0], "--out", output,
                                "--annual", "--year", "2026", "--json")
            check(f"(F) {label} CLI 成功且保留两期",
                  rc == 0 and (obj or {}).get("annual", {}).get("included") == [3, 4],
                  f"rc={rc} err={err[:200]}")
            if rc == 0:
                with zipfile.ZipFile(obj["outputs"][0]) as archive:
                    doc = etree.fromstring(archive.read("word/document.xml"))
                tables = doc.findall("w:body/w:tbl", ns)
                check(f"(F) {label} 每期独立一表", len(tables) == 2)
                for ti, table in enumerate(tables):
                    texts = ["".join(row.xpath(".//w:t/text()", namespaces=ns))
                             for row in table.findall("w:tr", ns)]
                    check(f"(F) {label}/{ti} 精确标题与位置，不吞普通分区",
                          texts[:2] == ["英文目录", f"{en_label}: Fake Column"]
                          and texts.count(f"{en_label}: Fake Column") == 1
                          and texts[5:7] == ["中文目录", f"{kind}：假栏目　主持人：假主持"]
                          and texts.count(f"{kind}：假栏目　主持人：假主持") == 1
                          and len(texts) == 10
                          and "书评专栏" not in texts and "Book Symposium" not in texts,
                          repr(texts))
            check(f"(F) {label} 输入零写入", tree_sha(parent) == fingerprint)

finally:
    shutil.rmtree(work, ignore_errors=True)

print("\n" + "=" * 66)
if fails:
    print(f"失败 {len(fails)} 项：{fails}")
    sys.exit(1)
print(f"全部 {pass_n} 项断言通过")
print("失败 0 项（全部通过）")
sys.exit(0)
