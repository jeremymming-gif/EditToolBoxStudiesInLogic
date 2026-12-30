"""R3 目录隔离更新、篇目核对和当前编译产物。"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pypdf import PdfWriter
from slcn import toc, tocdelivery

PageRange = namedtuple("PageRange", "folder first last count")
RANGES = (PageRange("01 sample one", 1, 5, 5), PageRange("02 sample two", 6, 8, 3))

ZH = r"""\documentclass[fontset=fandol]{ctexart}
\usepackage{tabularx}
\pagestyle{empty}
\newcommand{\vdistance}{\\[3mm]}
\begin{document}
\begin{tabularx}{\textwidth}{Xrr}
{\large\bfseries 专栏：合成专题}
&\multicolumn{2}{r}{主持人：甲乙}\\[3mm]
% { & 43\\ 本注释必须逐字保留
{\large ~~~~ 第一篇}
\newline{\large\phantom{~~~~ }——样本}
&\emph{甲乙} &  81\\ % 列尾保留
\vdistance
{\large 第二篇} &\textit{丙丁}
& {91}\\
\end{tabularx}
\end{document}
"""

EN = r"""\documentclass{article}
\usepackage{tabularx}
\pagestyle{empty}
\newcommand{\vdistance}{\\[3mm]}
\begin{document}
\begin{tabularx}{\textwidth}
{@{}X@{\hspace{3em}}r@{}}
\large\textbf{Column: Synthetic Area}\\[3mm]
\large First Sample:\\
\large A Test\\
\textit{\phantom{~~~~ }Author One} & 81\\[1mm]
\vdistance
\large Second Sample\\
\textit{Author Two} & 91\\
\end{tabularx}
\end{document}
"""


def make_article(root, folder, zh, en, zh_author, en_author):
    parent = root / folder
    parent.mkdir()
    body = (
        r"\newcommand{\myvolnumber}{19} % 输入卷号" "\n"
        r"\newcommand{\myissnumber}{5} % 输入当年期号" "\n"
        r"\newcommand{\myyearnumber}{2026} % 输入出版年份" "\n"
        r"\newcommand{\mystartpage}{81} % 输入起始页码" "\n"
        r"\newcommand{\mytitle} % 请输入论文题目" "\n"
        f"{{{zh}}}\n"
        r"\newcommand{\mytitleEN} % 请输入英文标题" "\n"
        f"{{{en}}}\n"
        r"\newcommand{\myfirstauthor} % 请输入第一作者姓名" "\n"
        f"{{{zh_author}}}\n"
        r"\newcommand{\myfirstauthorEN} % Insert the first author name." "\n"
        f"{{{en_author}}}\n"
    )
    (parent / f"{folder.partition(' ')[2]}.tex").write_text(body, encoding="utf-8")
    # 旧信息检查按最后一个词找 TeX。这个干扰项必须被忽略。
    (parent / f"{folder.split()[-1]}.tex").write_text("% wrong file", encoding="utf-8")


def fake_compile(folder, stems):
    result = {}
    for key, stem in stems:
        pdf = Path(folder) / f"{stem}.pdf"
        with PdfWriter() as writer:
            writer.add_blank_page(width=595, height=842)
            writer.write(pdf)
        pdf.with_suffix(".log").write_text(f"Output written on {pdf.name} (1 page).")
        result[key] = (True, str(pdf))
    return result


def repository_template(filename, constant):
    """Read only the literal: never import or execute the legacy test scripts."""
    tree = ast.parse(Path(__file__).with_name(filename).read_text(encoding="utf-8"))
    node = next(node for node in tree.body if isinstance(node, ast.Assign)
                and any(isinstance(target, ast.Name) and target.id == constant
                        for target in node.targets))
    return ast.literal_eval(node.value)


def synthetic_legacy_zh():
    return ZH.replace(r"&\multicolumn{2}{r}{主持人：甲乙}",
                      r"&&\textit{\large 主持人：甲乙}").replace("\n\\newline", "\\\\\n")


class StagedTocTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec("slcn.issuepaging_toc"),
                             "缺少暂存目录刷新入口")
        from slcn import issuepaging_toc
        self.api = issuepaging_toc
        tmp = tempfile.TemporaryDirectory(prefix="slcn_toc_r3_")
        self.addCleanup(tmp.cleanup)
        self.issue = Path(tmp.name) / "2026年第5期(90)"
        self.issue.mkdir()
        make_article(self.issue, RANGES[0].folder, "第一篇——样本",
                     "First Sample: A Test", "甲乙", "Author One")
        make_article(self.issue, RANGES[1].folder, "第二篇", "Second Sample", "丙丁", "Author Two")
        self.target = self.issue / "000 目录"
        compiler = patch.object(tocdelivery, "compile_pdfs", side_effect=fake_compile)
        self.compilers = compiler.start()
        self.addCleanup(compiler.stop)

    def write_old_toc(self, *, en=EN, zh=ZH):
        self.target.mkdir()
        old_files = {
            "Chinese Content.tex": b"\xef\xbb\xbf" + zh.replace("\n", "\r\n").encode(),
            "contents.tex": en.encode(),
            "Chinese Content.pdf": b"old zh pdf",
            "contents.pdf": b"old en pdf",
        }
        for name, data in old_files.items():
            (self.target / name).write_bytes(data)
        return old_files

    def test_preserves_column_layout_and_all_bytes_except_page_digits(self):
        old = self.write_old_toc()
        staged = self.api.stage_issue_toc(self.issue, RANGES)
        self.assertEqual(staged.toc_dir, self.target)
        self.assertEqual(staged.mode, "updated")
        self.assertEqual(staged.tex["zh"].read_bytes(),
                         old["Chinese Content.tex"].replace(b"  81", b"  1").replace(b"{91}", b"{6}"))
        self.assertEqual(staged.tex["en"].read_bytes(),
                         old["contents.tex"].replace(b"& 81", b"& 1").replace(b"& 91", b"& 6"))
        self.assertEqual([(item.folder, item.zh, item.en) for item in staged.entries],
                         [("01 sample one", 1, 1), ("02 sample two", 6, 6)])
        self.assertEqual({p.name: p.read_bytes() for p in self.target.iterdir()}, old)

    def test_ambiguous_page_column_requires_explicit_regeneration(self):
        old = self.write_old_toc(en=EN.replace("& 81", "& \u201481"))
        self.assertTrue(self.api.check_issue_toc(self.issue, RANGES))
        with self.assertRaises(self.api.IssueTocError):
            self.api.stage_issue_toc(self.issue, RANGES)
        self.assertEqual({p.name: p.read_bytes() for p in self.target.iterdir()}, old)
        self.compilers.assert_not_called()
        staged = self.api.stage_issue_toc(self.issue, RANGES, regenerate=True)
        self.assertEqual(staged.mode, "regenerated")
        self.assertIn("& 6", staged.tex["en"].read_text(encoding="utf-8"))

    def test_reordered_existing_rows_require_explicit_regeneration(self):
        first = "\\large First Sample:"
        split = EN.index("\\vdistance", EN.index(first))
        end = EN.index("\\end{tabularx}")
        en = EN[:EN.index(first)] + EN[split + len("\\vdistance\n"):end] + EN[EN.index(first):split] + EN[end:]
        self.write_old_toc(en=en)
        with self.assertRaises(self.api.IssueTocError):
            self.api.stage_issue_toc(self.issue, RANGES)
        self.compilers.assert_not_called()

    def test_inline_italic_english_title_is_distinct_from_author_row(self):
        en = EN.replace("First Sample:", r"\textit{First} Sample:")
        (self.issue / "01 sample one" / "sample one.tex").write_text(
            (self.issue / "01 sample one" / "sample one.tex").read_text(encoding="utf-8")
            .replace("First Sample:", r"\textit{First} Sample:"), encoding="utf-8")
        self.write_old_toc(en=en)
        staged = self.api.stage_issue_toc(self.issue, RANGES)
        self.addCleanup(staged.cleanup)
        self.assertIn(r"\textit{First} Sample:", staged.tex["en"].read_text(encoding="utf-8"))

    def test_missing_directory_uses_only_current_range_inputs(self):
        old_dir = self.issue / ".toolbox-tmp"
        old_dir.mkdir()
        stale = old_dir / "contents_9999-12-31.tex"
        stale.write_text("stale", encoding="utf-8")
        os.utime(stale, (2_100_000_000, 2_100_000_000))
        unused = self.issue / "03 excluded"
        unused.mkdir()
        (unused / "excluded.tex").write_text("% not part of this issue")
        staged = self.api.stage_issue_toc(self.issue, RANGES)
        self.assertEqual(staged.mode, "generated")
        self.assertEqual(staged.toc_dir.name, "000 Table of Contents")
        self.assertEqual(staged.pages, {"zh": 1, "en": 1})
        self.assertIn("Volume 19, Number 5, October 2026", staged.tex["en"].read_text(encoding="utf-8"))
        self.assertIn("& 6", staged.tex["zh"].read_text(encoding="utf-8"))
        self.assertNotIn("stale", staged.tex["en"].read_text(encoding="utf-8"))
        self.assertEqual(stale.read_text(), "stale")
        self.assertFalse(staged.toc_dir.exists())

    def test_english_compile_failure_rejects_whole_pair(self):
        old = self.write_old_toc()

        def fail_english(folder, stems):
            return {key: (False, "synthetic XeLaTeX error") if key == "en"
                    else fake_compile(folder, ((key, stem),))[key] for key, stem in stems}

        self.compilers.side_effect = fail_english
        with self.assertRaisesRegex(self.api.IssueTocError, "contents.tex"):
            self.api.stage_issue_toc(self.issue, RANGES)
        self.assertEqual({p.name: p.read_bytes() for p in self.target.iterdir()}, old)

    def test_old_pdf_cannot_satisfy_a_success_without_a_new_output(self):
        self.write_old_toc()
        self.compilers.side_effect = lambda folder, stems: {
            key: (True, str(Path(folder) / f"{stem}.pdf")) for key, stem in stems
        }
        with self.assertRaisesRegex(self.api.IssueTocError, "PDF"):
            self.api.stage_issue_toc(self.issue, RANGES)


    def compile_pages(self, pages):
        def compile_pair(folder, stems):
            result = {}
            for key, stem in stems:
                pdf = Path(folder) / f"{stem}.pdf"
                with PdfWriter() as writer:
                    for _ in range(pages):
                        writer.add_blank_page(width=595, height=842)
                    writer.write(pdf)
                pdf.with_suffix(".log").write_text(
                    f"Output written on {pdf.name} ({pages} pages).")
                result[key] = (True, str(pdf))
            return result
        self.compilers.side_effect = compile_pair

    def test_two_page_setting_accepts_both_modes_without_compression(self):
        import json
        old = self.write_old_toc()
        (self.issue / toc.TocSettings.fileName).write_text(json.dumps({"singlePageToc": False}))
        self.compile_pages(2)
        for regenerate in (False, True):
            with self.subTest(regenerate=regenerate), patch.object(
                    tocdelivery, "fit_single_page", side_effect=AssertionError("no compression")):
                staged = self.api.stage_issue_toc(self.issue, RANGES, regenerate=regenerate)
                self.addCleanup(staged.cleanup)
                self.assertEqual(staged.pages, {"zh": 2, "en": 2})
                self.assertEqual((staged.max_pages, staged.compression_skipped), (2, True))
        self.assertEqual({p.name: p.read_bytes() for p in self.target.iterdir()}, old)

    def test_three_pages_rejected_in_both_modes_without_touching_000(self):
        import json
        old = self.write_old_toc()
        (self.issue / toc.TocSettings.fileName).write_text(json.dumps({"singlePageToc": False}))
        self.compile_pages(3)
        for regenerate in (False, True):
            with self.subTest(regenerate=regenerate), self.assertRaisesRegex(
                    self.api.IssueTocError, "超过.*2.*页"):
                self.api.stage_issue_toc(self.issue, RANGES, regenerate=regenerate)
            self.assertEqual({p.name: p.read_bytes() for p in self.target.iterdir()}, old)

    def test_missing_and_true_settings_reject_same_two_page_input_identically(self):
        import json
        old = self.write_old_toc()
        self.compile_pages(2)
        diagnostics = []
        for settings in (None, {}, {"singlePageToc": True}):
            if settings is not None:
                (self.issue / toc.TocSettings.fileName).write_text(json.dumps(settings))
            with self.assertRaises(self.api.IssueTocError) as caught:
                self.api.stage_issue_toc(self.issue, RANGES)
            diagnostics.append(str(caught.exception))
            self.assertEqual({p.name: p.read_bytes() for p in self.target.iterdir()}, old)
        self.assertEqual(diagnostics, ["更新页码后目录超过一页，请手工调整版式或选择重生成目录"] * 3)

    def test_default_and_true_keep_single_page_tex_bytes_identical(self):
        import json
        self.write_old_toc()
        for regenerate in (False, True):
            snapshots = []
            for settings in ({}, {"singlePageToc": True}):
                (self.issue / toc.TocSettings.fileName).write_text(json.dumps(settings))
                staged = self.api.stage_issue_toc(self.issue, RANGES, regenerate=regenerate)
                self.addCleanup(staged.cleanup)
                snapshots.append({key: path.read_bytes() for key, path in staged.tex.items()})
                self.assertEqual((staged.max_pages, staged.compression_skipped), (1, False))
            self.assertEqual(*snapshots)

    def test_regeneration_passes_selected_limit_to_shared_fitter(self):
        import json
        self.write_old_toc()
        for setting, limit in ((True, 1), (False, 2)):
            (self.issue / toc.TocSettings.fileName).write_text(json.dumps({"singlePageToc": setting}))
            self.compile_pages(limit + 1)
            with patch.object(tocdelivery, "fit_single_page", return_value=(
                    {"zh": limit + 1, "en": limit + 1}, "synthetic limit failure", {})) as fit:
                with self.assertRaisesRegex(self.api.IssueTocError, "synthetic limit failure"):
                    self.api.stage_issue_toc(self.issue, RANGES, regenerate=True)
                self.assertEqual(fit.call_args.kwargs["max_pages"], limit)

    def test_generated_section_combinations_round_trip_without_byte_drift(self):
        """Exercise real generate_tex output, not a reimplementation in a fixture."""
        newer = tuple(item._replace(first=item.first + 10, last=item.last + 10) for item in RANGES)
        for kind in ("", "专栏", "专辑"):
            for book in ([], [RANGES[-1].folder]):
                for single_page in (True, False):
                    with self.subTest(kind=kind, book=book, singlePage=single_page):
                        settings = toc.TocSettings(
                            columnKind=kind, columnName="合成专题", columnNameEN="Synthetic Area",
                            columnHost="甲乙", columnArticles=[RANGES[0].folder],
                            bookSymposiumArticles=book, singlePageToc=single_page)
                        settings.save(str(self.issue))
                        with patch.object(toc, "generate_tex", wraps=toc.generate_tex) as generate:
                            generated = self.api.stage_issue_toc(self.issue, RANGES)
                        self.addCleanup(generated.cleanup)
                        self.assertEqual(generate.call_count, 2)
                        self.target.mkdir()
                        originals = {}
                        for key, path in generated.tex.items():
                            data = b"\xef\xbb\xbf" + path.read_bytes().replace(b"\n", b"\r\n")
                            (self.target / path.name).write_bytes(data)
                            originals[key] = data
                            self.assertEqual(tocdelivery.overwrite_risk(data.decode("utf-8-sig")), "")
                            self.assertEqual(data.count(b"\\begin{tabularx}"),
                                             2 if book and not single_page else 1)
                            self.assertEqual(data.count(b"% SLCN-BOOK-SYMPOSIUM"), bool(book))
                        self.assertEqual(self.api.check_issue_toc(self.issue, newer), "")
                        staged = self.api.stage_issue_toc(self.issue, newer)
                        self.addCleanup(staged.cleanup)
                        for key, data in originals.items():
                            expected = data.replace(b"& 1\\\\", b"& 11\\\\").replace(
                                b"& 6\\\\", b"& 16\\\\")
                            self.assertNotEqual(expected, data)
                            self.assertEqual(staged.tex[key].read_bytes(), expected)
                            self.assertEqual((self.target / staged.tex[key].name).read_bytes(), data)
                        # Marked generated double tables remain legal regeneration inputs.
                        regenerated = self.api.stage_issue_toc(self.issue, newer, regenerate=True)
                        self.addCleanup(regenerated.cleanup)
                        self.assertEqual(regenerated.mode, "regenerated")
                        shutil.rmtree(self.target)

    def test_generated_all_book_group_round_trips_in_one_table(self):
        for single_page in (True, False):
            with self.subTest(singlePage=single_page):
                toc.TocSettings(bookSymposiumArticles=[item.folder for item in RANGES],
                                singlePageToc=single_page).save(str(self.issue))
                staged = self.api.stage_issue_toc(self.issue, RANGES)
                self.addCleanup(staged.cleanup)
                self.target.mkdir()
                for path in staged.tex.values():
                    shutil.copyfile(path, self.target / path.name)
                    self.assertEqual(path.read_text(encoding="utf-8").count(r"\begin{tabularx}"), 1)
                self.assertEqual(self.api.check_issue_toc(self.issue, RANGES), "")
                shutil.rmtree(self.target)

    def test_generated_long_host_is_a_complete_known_heading(self):
        toc.TocSettings(columnKind="专栏", columnName="合成专题", columnNameEN="Synthetic Area",
                        columnHost="合成主持人甲乙丙丁戊己庚辛壬癸",
                        columnArticles=[RANGES[0].folder]).save(str(self.issue))
        generated = self.api.stage_issue_toc(self.issue, RANGES)
        self.addCleanup(generated.cleanup)
        self.target.mkdir()
        originals = {}
        for key, path in generated.tex.items():
            data = path.read_bytes()
            originals[key] = data
            (self.target / path.name).write_bytes(data)
            self.assertEqual(tocdelivery.overwrite_risk(data.decode()), "")
        self.assertIn(rb"\begin{tabular}[t]", originals["zh"])
        self.assertEqual(self.api.check_issue_toc(self.issue, RANGES), "")
        staged = self.api.stage_issue_toc(self.issue, RANGES)
        self.addCleanup(staged.cleanup)
        self.assertEqual(staged.tex["zh"].read_bytes(), originals["zh"])
        self.compilers.reset_mock()
        bad = originals["zh"].replace(rb"\end{tabular}", b"\\\\UNKNOWN ROW" + rb"\end{tabular}")
        (self.target / "Chinese Content.tex").write_bytes(bad)
        before = {path.name: path.read_bytes() for path in self.target.iterdir()}
        self.assertTrue(tocdelivery.overwrite_risk(bad.decode()))
        self.assertTrue(self.api.check_issue_toc(self.issue, RANGES))
        for regenerate in (False, True):
            with self.assertRaises(self.api.IssueTocError):
                self.api.stage_issue_toc(self.issue, RANGES, regenerate=regenerate)
        self.assertEqual({path.name: path.read_bytes() for path in self.target.iterdir()}, before)
        self.compilers.assert_not_called()

    def test_structural_overwrite_check_keeps_refresh_identity_checks(self):
        # Ordinary replacement permits older metadata; page-only refresh must
        # still prove the exact current titles, authors and order.
        for en in (EN.replace("First Sample:", "Old Sample:"),
                   EN.replace("Author One", "Old Author"),
                   EN.replace("First Sample:", "Second Sample").replace("A Test", "")):
            with self.subTest(en=en):
                self.write_old_toc(en=en)
                self.assertEqual(tocdelivery.overwrite_risk(en), "")
                self.assertTrue(self.api.check_issue_toc(self.issue, RANGES))
                with self.assertRaises(self.api.IssueTocError):
                    self.api.stage_issue_toc(self.issue, RANGES)
                self.compilers.assert_not_called()
                shutil.rmtree(self.target)

    def test_vdistance_can_terminate_the_preceding_article_row(self):
        old = self.write_old_toc(
            zh=ZH.replace("81\\\\ % 列尾保留", "81 % 列尾保留"),
            en=EN.replace("81\\\\[1mm]", "81"))
        staged = self.api.stage_issue_toc(self.issue, RANGES)
        self.addCleanup(staged.cleanup)
        for key, name in (("zh", "Chinese Content.tex"), ("en", "contents.tex")):
            expected = old[name].replace(b"81", b"1").replace(b"91", b"6")
            self.assertEqual(staged.tex[key].read_bytes(), expected)

    def test_preserve_rejects_unknown_mixed_rows_without_writing_or_compiling(self):
        cases = [
            ("en", EN.replace(r"\end{tabularx}", "Unknown extra entry\\\\\n" + r"\end{tabularx}")),
            ("en", EN.replace(r"\end{tabularx}", "\\textit{Unknown Author} & 9\\\\\n" + r"\end{tabularx}")),
            ("zh", ZH.replace(r"\end{tabularx}", "未知条目 & 未知作者 & 7\\\\\n" + r"\end{tabularx}")),
            ("zh", ZH.replace(r"\end{tabularx}", "未知条目\n" + r"\end{tabularx}")),
            ("en", EN.replace("Column: Synthetic Area", "Unknown: Synthetic Area")),
            ("en", EN.replace("First Sample:", r"\unknown{Hidden}First Sample:")),
            ("en", EN.replace("Author Two", "Unknown Author")),
            ("en", EN.replace("First Sample:", "Second Sample").replace("A Test", "")),
            ("en", EN.replace(r"\end{document}", "Unknown outside table\n" + r"\end{document}")),
            ("en", EN.replace(r"\end{tabularx}", r"\end{tabularx}" + "\n\\begin{tabularx}{\\textwidth}{Xr}\nUnknown & 1\\\\\n\\end{tabularx}")),
        ]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                old = self.write_old_toc(**{key: value})
                self.assertTrue(self.api.check_issue_toc(self.issue, RANGES))
                with self.assertRaises(self.api.IssueTocError):
                    self.api.stage_issue_toc(self.issue, RANGES)
                self.assertEqual({p.name: p.read_bytes() for p in self.target.iterdir()}, old)
                self.compilers.assert_not_called()
                shutil.rmtree(self.target)

    def test_preserve_checks_both_tables_and_their_boundary(self):
        split = EN.index(r"\large Second Sample")
        boundary = "\\end{tabularx}\n\\par\\noindent\n\\begin{tabularx}{\\textwidth}{Xr}\n"
        en = EN[:split] + boundary + EN[split:]
        old = self.write_old_toc(en=en)
        self.assertEqual(self.api.check_issue_toc(self.issue, RANGES), "")
        staged = self.api.stage_issue_toc(self.issue, RANGES)
        self.addCleanup(staged.cleanup)
        self.assertEqual(staged.tex["en"].read_bytes(), old["contents.tex"].replace(
            b"& 81", b"& 1").replace(b"& 91", b"& 6"))
        for bad in (en.replace("\\par\\noindent", "Unknown interlude"),
                    en.replace("Second Sample", "Unknown Sample"),
                    en.replace("& 91", "& 81 & 91"),
                    en.replace("\\end{tabularx}\n\\par", "\\par", 1),
                    en.replace("\\begin{tabularx}{\\textwidth}{Xr}",
                               "\\begin{tabularx}{\\textwidth}{Xr}\n" * 2)):
            with self.subTest(bad=bad):
                (self.target / "contents.tex").write_text(bad, encoding="utf-8")
                self.assertTrue(self.api.check_issue_toc(self.issue, RANGES))
                with self.assertRaises(self.api.IssueTocError):
                    self.api.stage_issue_toc(self.issue, RANGES)

    def test_book_heading_must_be_unique_complete_and_not_hide_unknown_rows(self):
        heading = "% SLCN-BOOK-SYMPOSIUM\n" + (
            "\\multicolumn{2}{@{}l@{}}{\\large\\bfseries Book Symposium}\\\\[3mm]\n")
        en = EN.replace(r"\large Second Sample", heading + r"\large Second Sample")
        self.write_old_toc(en=en)
        self.assertEqual(self.api.check_issue_toc(self.issue, RANGES), "")
        for bad in (en.replace(heading, heading * 2),
                    EN.replace(r"\end{tabularx}", heading + r"\end{tabularx}"),
                    en.replace("Book Symposium", "Book Symposium Unknown"),
                    en.replace("\\multicolumn{2}", "\\multicolumn{3}"),
                    en.replace(heading, heading + "Unknown heading\\\\\n")):
            with self.subTest(bad=bad):
                (self.target / "contents.tex").write_text(bad, encoding="utf-8")
                self.assertTrue(self.api.check_issue_toc(self.issue, RANGES))
                with self.assertRaises(self.api.IssueTocError):
                    self.api.stage_issue_toc(self.issue, RANGES)
        self.compilers.assert_not_called()

    def test_settings_from_infocheck_without_numbers_can_regenerate(self):
        ranges = []
        for i, span in enumerate(RANGES, 1):
            slug = f"Sample_{i}"
            folder = f"{i:02d} {slug}"
            (self.issue / span.folder).rename(self.issue / folder)
            (self.issue / folder / (span.folder.partition(" ")[2] + ".tex")).rename(
                self.issue / folder / (slug + ".tex"))
            ranges.append(span._replace(folder=folder))
        toc.TocSettings(bookSymposiumArticles=["Sample_2"]).save(str(self.issue))
        staged = self.api.stage_issue_toc(self.issue, ranges, regenerate=True)
        self.addCleanup(staged.cleanup)
        self.assertIn("Book Symposium", staged.tex["en"].read_text(encoding="utf-8"))
        self.assertEqual(toc.TocSettings.load(str(self.issue)).bookSymposiumArticles, ["Sample_2"])

    def test_regeneration_checks_settings_before_generating_any_language(self):
        invalid = ([RANGES[0].folder], ["99 stale"], ["sample two"],
                   [RANGES[1].folder, RANGES[1].folder], "02 sample two",
                   [RANGES[1].folder, RANGES[0].folder])
        for members in invalid:
            with self.subTest(members=members):
                (self.issue / toc.TocSettings.fileName).write_text(json.dumps({
                    "bookSymposiumArticles": members}), encoding="utf-8")
                with patch.object(toc, "generate_tex") as generate:
                    with self.assertRaises(self.api.IssueTocError):
                        self.api.stage_issue_toc(self.issue, RANGES, regenerate=True)
                    generate.assert_not_called()
        # Explicit old-column / book overlap is also rejected as a whole pair.
        toc.TocSettings(columnKind="专栏", columnName="合成专题", columnNameEN="Synthetic Area",
                        columnHost="甲乙", columnArticles=[RANGES[1].folder],
                        bookSymposiumArticles=[RANGES[1].folder]).save(str(self.issue))
        with patch.object(toc, "generate_tex") as generate:
            with self.assertRaises(self.api.IssueTocError):
                self.api.stage_issue_toc(self.issue, RANGES, regenerate=True)
            generate.assert_not_called()
        self.compilers.assert_not_called()

    def test_regeneration_uses_shared_manual_overwrite_guard(self):
        old = self.write_old_toc()
        with patch.object(tocdelivery, "overwrite_risk", return_value="合成危险手排结构") as guard:
            with self.assertRaisesRegex(self.api.IssueTocError, "合成危险手排结构"):
                self.api.stage_issue_toc(self.issue, RANGES, regenerate=True)
            guard.assert_called_once()
        self.assertEqual({p.name: p.read_bytes() for p in self.target.iterdir()}, old)
        self.compilers.assert_not_called()

    def test_regeneration_rejects_real_document_with_missing_or_unmarked_tables(self):
        bad_sources = (EN[:EN.index(r"\begin{tabularx}")] + "手排目录\\end{document}",
                       EN.replace(r"\end{tabularx}", "\\end{tabularx}\n"
                                  "\\begin{tabularx}{\\textwidth}{Xr}Unknown & 7\\\\\n"
                                  "\\end{tabularx}"),
                       EN.replace(r"\end{tabularx}",
                                  r"\multicolumn{2}{c}{MANUAL IMPORTANT SECTION}\\" + "\n"
                                  + r"\end{tabularx}"))
        for en in bad_sources:
            with self.subTest(en=en):
                old = self.write_old_toc(en=en)
                with self.assertRaises(self.api.IssueTocError):
                    self.api.stage_issue_toc(self.issue, RANGES, regenerate=True)
                self.assertEqual({p.name: p.read_bytes() for p in self.target.iterdir()}, old)
                self.compilers.assert_not_called()
                shutil.rmtree(self.target)

    def test_repository_legacy_literals_static_guard_and_delivery(self):
        pair = {
            "zh": repository_template("test_pkg_b375r_toc_robustness.py", "LEGACY_TEMPLATE"),
            "en": repository_template("test_r3_toc_host.py", "EN_TEMPLATE"),
        }
        sources = {}
        for key, text in (("zh", ZH), ("en", EN)):
            path = self.issue / f"synthetic-{key}.tex"
            path.write_text(text, encoding="utf-8")
            sources[key] = str(path)
        for key, text in pair.items():
            with self.subTest(language=key):
                self.assertEqual(tocdelivery.overwrite_risk(text), "")
                self.assertEqual(tocdelivery.overwrite_risk(
                    "\ufeff" + text.replace("\n", "\r\n")), "")
        for compiled in (False, True):
            with self.subTest(compiled=compiled):
                self.write_old_toc(zh=pair["zh"], en=pair["en"])
                with patch.object(tocdelivery, "check_windows_fonts", return_value=(True, "")):
                    result = tocdelivery.deliver(str(self.issue), do_compile=compiled, sources=sources)
                self.assertEqual(result.error, "")
                self.assertEqual(result.compiled, compiled)
                self.assertEqual(set(result.placed), {"zh", "en"})
                for key, path in result.placed.items():
                    self.assertEqual(Path(path).read_bytes(), Path(sources[key]).read_bytes())
                shutil.rmtree(self.target)

    def test_synthetic_legacy_chinese_refresh_keeps_hard_wraps_and_identity(self):
        zh = synthetic_legacy_zh()
        old = self.write_old_toc(zh=zh)
        self.assertEqual(tocdelivery.overwrite_risk(zh), "")
        self.assertEqual(self.api.check_issue_toc(self.issue, RANGES), "")
        staged = self.api.stage_issue_toc(self.issue, RANGES)
        self.addCleanup(staged.cleanup)
        self.assertEqual(staged.tex["zh"].read_bytes(), old["Chinese Content.tex"].replace(
            b"  81", b"  1").replace(b"{91}", b"{6}"))
        self.assertEqual({path.name: path.read_bytes() for path in self.target.iterdir()}, old)
        self.compilers.reset_mock()
        # The leading hard-wrapped title fragment is part of the identity too.
        (self.target / "Chinese Content.tex").write_text(zh.replace("第一篇", "旧题名"), encoding="utf-8")
        self.assertEqual(tocdelivery.overwrite_risk(zh.replace("第一篇", "旧题名")), "")
        self.assertTrue(self.api.check_issue_toc(self.issue, RANGES))
        with self.assertRaises(self.api.IssueTocError):
            self.api.stage_issue_toc(self.issue, RANGES)
        self.compilers.assert_not_called()

    def test_synthetic_legacy_unknown_rows_and_fake_empty_templates_stay_protected(self):
        zh = synthetic_legacy_zh()
        en = repository_template("test_r3_toc_host.py", "EN_TEMPLATE")  # Anonymous synthetic fixture.
        cases = [("zh", value) for value in (
            zh.replace("&&", "&UNKNOWN&", 1),
            zh.replace("专栏：", "未知：", 1),
            zh.replace(r"\end{tabularx}", "UNKNOWN ROW\\\\\n" + r"\end{tabularx}"),
            zh.replace(r"\end{tabularx}", "{\\large Unfinished}\\\\\n" + r"\end{tabularx}"),
            zh.replace("{\\large ~~~~ 第一篇}", "{\\large ~~~~ 第一篇}\\\\\n\\vdistance"),
            zh.replace(r"\end{tabularx}", "\\textit{Unknown Author} & 7\\\\\n" + r"\end{tabularx}"),
            zh.replace("& {91}", "& 7 & {91}"),
        )]
        cases += [("en", value) for value in (
            en.replace(r"\end{tabularx}", "UNKNOWN ROW\\\\\n" + r"\end{tabularx}"),
            en.replace(r"\end{tabularx}", "\\large Unfinished\\\\\n" + r"\end{tabularx}"),
            en.replace(r"\end{document}", "UNKNOWN TRAILER\n" + r"\end{document}"),
            en.replace("TABLE OF CONTENTS", "UNKNOWN MANUAL HEADING"),
            en.replace("-3.05mm", r"\unknown{3mm}"),
            en.replace(r"\end{tabularx}", r"\end{tabularx}" + "\n"
                       + r"\begin{tabularx}{\textwidth}{Xr}%中间主体" + "\n" + r"\end{tabularx}"),
            "\\documentclass{article}\n\\begin{document}\n"
            "\\begin{tabularx}{\\textwidth}{Xr}\n%中间主体\n\\end{tabularx}\n\\end{document}",
        )]
        for index, (key, bad) in enumerate(cases):
            with self.subTest(case=index, language=key):
                self.assertTrue(tocdelivery.overwrite_risk(bad))
                old = self.write_old_toc(**{key: bad})
                for compiled in (False, True):
                    with patch.object(tocdelivery, "_backup_toc_dir") as backup, \
                            patch.object(tocdelivery, "place_tex") as place, \
                            patch.object(tocdelivery, "check_windows_fonts") as fonts:
                        result = tocdelivery.deliver(str(self.issue), do_compile=compiled,
                                                     sources={"zh": "unused", "en": "unused"})
                    self.assertIn("保留原件", result.error)
                    self.assertFalse(result.placed)
                    self.assertFalse(result.compiled)
                    self.assertEqual({path.name: path.read_bytes() for path in self.target.iterdir()}, old)
                    backup.assert_not_called()
                    place.assert_not_called()
                    fonts.assert_not_called()
                    self.compilers.assert_not_called()
                shutil.rmtree(self.target)


if __name__ == "__main__":
    unittest.main()
