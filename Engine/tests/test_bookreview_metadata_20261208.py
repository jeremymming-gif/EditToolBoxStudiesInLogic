#!/usr/bin/env python3.14
"""B-383：书评的所评书信息应写入成稿中的模板槽位。"""

import sys
import json
import os
import re
import subprocess
import zipfile
from xml.sax.saxutils import escape
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[1]
for _path in (_ENGINE, _ENGINE / "vendor"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from slcn import build, templates  # noqa: E402
from slcn.latex import parse_macros, set_field  # noqa: E402


_PLACEHOLDER = "The information of the book reviewed by the author"
_BOOK_INFO = r"\textit{A Study of Inference}, Example Press, 2026."
_BOOK_FIELD = rf"\newcommand{{\reviewbooktitle}}{{{_BOOK_INFO}}}"
_EDITION_FIELD = r"\newcommand{\reviewbooktitleEN}{null}"
_REVIEW_TYPE = r"\newcommand{\myarticletype}{bookreview}"


class BookReviewMetadataTests(unittest.TestCase):
    def _convert(self, *preamble, lang="zh", edition_default=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.tex"
            source.write_text(
                "\n".join((
                    r"\documentclass{article}",
                    *preamble,
                    r"\begin{document}",
                    r"\printtitlepage",
                    "A short review of the book.",
                    r"\end{document}",
                    "",
                )),
                encoding="utf-8",
            )
            skeleton = None
            if edition_default is not None:
                template = Path(templates.PRESETS[lang].skeleton).read_text(encoding="utf-8")
                custom = root / "custom.tex"
                custom.write_text(
                    set_field(template, "reviewbooktitleEN", edition_default),
                    encoding="utf-8",
                )
                skeleton = str(custom)
            result = build.build_latex(
                str(source), str(root / "out"), basename="review", lang=lang,
                skeleton=skeleton, verbose=False, compile_requested=False,
            )
            return Path(result.tex_path).read_text(encoding="utf-8")

    def test_review_book_title_replaces_placeholder(self):
        tex = self._convert(_REVIEW_TYPE, _BOOK_FIELD, _EDITION_FIELD)
        fields = parse_macros(tex)
        self.assertEqual(fields["myarticletype"].value, "bookreview")
        self.assertEqual(fields["reviewbooktitle"].value, _BOOK_INFO)
        self.assertNotIn(_PLACEHOLDER, tex)
        self.assertEqual(fields["reviewbooktitleEN"].value, "null")

    def test_translated_edition_overrides_null(self):
        edition = r"\textit{推理研究}，示例出版社，2026。"
        tex = self._convert(
            _REVIEW_TYPE, _BOOK_FIELD, _EDITION_FIELD,
            rf"\renewcommand{{\reviewbooktitleEN}}{{{edition}}}",
            lang="en",
        )
        self.assertEqual(parse_macros(tex)["reviewbooktitleEN"].value, edition)

    def test_single_newcommand_reviewbooktitleEN_migrates_without_renewcommand(self):
        """单一 \newcommand{\reviewbooktitleEN}{值} 应直接迁移，不回退模板默认 null。"""
        edition = r"\textit{推理研究}，示例出版社，2026。"
        tex = self._convert(
            _REVIEW_TYPE, _BOOK_FIELD,
            rf"\newcommand{{\reviewbooktitleEN}}{{{edition}}}",
        )
        fields = parse_macros(tex)
        self.assertEqual(fields["reviewbooktitleEN"].value, edition)
        self.assertNotEqual(fields["reviewbooktitleEN"].value, "null")

    def test_missing_review_book_fields_keep_template_defaults(self):
        for lang in ("zh", "en"):
            with self.subTest(lang=lang):
                fields = parse_macros(self._convert(_REVIEW_TYPE, lang=lang))
                self.assertEqual(fields["reviewbooktitle"].value, _PLACEHOLDER)
                self.assertEqual(fields["reviewbooktitleEN"].value, "null")

    def test_explicit_null_overrides_custom_edition_default(self):
        tex = self._convert(_REVIEW_TYPE, _BOOK_FIELD, _EDITION_FIELD,
                            edition_default="Example edition")
        self.assertEqual(parse_macros(tex)["reviewbooktitleEN"].value, "null")

    def test_book_field_preserves_standard_frontmatter_fallback(self):
        tex = self._convert(r"\title{An Example Review}", _BOOK_FIELD, lang="en")
        fields = parse_macros(tex)
        self.assertEqual(fields["mytitle"].value, "An Example Review")
        self.assertEqual(fields["reviewbooktitle"].value, _BOOK_INFO)


class ExplicitArticleTypeTests(unittest.TestCase):
    """显式类型的合成端到端正反例；不读取稿件库、设置或引用库。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="slcn-b404-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        empty = self.root / "empty"
        empty.mkdir()
        isolated = self.root / "isolated"
        isolated.mkdir()
        self.test_env = dict(SLCN_MANUSCRIPTS=str(empty), SLCN_NOTES=str(empty),
                             P2_SETTINGS=str(isolated / "eng.json"), PYTHONDONTWRITEBYTECODE="1")
        self.enterContext(patch.dict(os.environ, self.test_env))
        self.book = "Alba FOX, A Study of Rules, London: Example Press, 2024"
        self.body = "This essay compares the first chapter with the last. The argument remains open."
        self.ref = "[1] Smith, A., 2023, Logic and Order, New York: E Press."
        self.affil = "School of Logic, Example University"
        self.email = "reviewer@example.org"

    def word(self, lines, name="source.docx"):
        path = self.root / name
        xml = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
               '<w:body>' + ''.join('<w:p><w:r><w:t>' + escape(line) + '</w:t></w:r></w:p>' for line in lines)
               + '</w:body></w:document>')
        with zipfile.ZipFile(path, "w") as target:
            target.writestr("word/document.xml", xml)
        return path

    def tex(self, *, author="Robin Reed", book=None, body=None, extra=""):
        path = self.root / "source.tex"
        path.write_text("\n".join((
            r"\documentclass{article}", r"\newcommand{\mytitle}{Reasoning with Examples}",
            r"\newcommand{\myfirstauthor}{" + author + "}",
            r"\newcommand{\myfirstaffiliation}{" + self.affil + "}",
            r"\newcommand{\myfirstemail}{" + self.email + "}",
            r"\newcommand{\myarticletype}{bookreview}",
            r"\newcommand{\reviewbooktitle}{" + (self.book if book is None else book) + "}",
            extra, r"\begin{document}", r"\printtitlepage", body or self.body, r"\end{document}")), encoding="utf-8")
        return path

    def build(self, path, lang="en", **kwargs):
        out = self.root / ("out-" + str(len(list(self.root.glob("out-*")))))
        fn = build.build_docx if path.suffix == ".docx" else build.build_latex
        if path.suffix == ".docx":
            kwargs["handoff"] = False
        result = fn(str(path), str(out), article_type="bookreview", lang=lang,
                    verbose=False, **kwargs)
        return result, Path(result.tex_path).read_text(encoding="utf-8")

    def preview(self, path, **kwargs):
        from slcn.metadata_source import preview
        return preview(str(path), [], article_type="bookreview", lang="en", **kwargs)

    def cli(self, path, *args):
        env = dict(os.environ, **self.test_env)
        return subprocess.run([sys.executable, "-B", str(_ENGINE / "convert.py"),
            "--source", str(path), "--out", str(self.root / "delivery"), "--lang", "en",
            "--article-type", "bookreview", "--no-bibdb", "--no-bibdb-apply", "--no-ai-merge",
            "--no-original", "--no-handoff", *args], env=env, text=True, capture_output=True, timeout=30)

    def test_word_book_and_tail_reviewer_preserve_body_and_raw_reference(self):
        path = self.word(["Reasoning with Examples", self.book, self.body, "References", self.ref,
                          "Robin Reed", self.affil, self.email])
        result, tex = self.build(path)
        fields = parse_macros(tex)
        self.assertEqual(fields["reviewbooktitle"].value, self.book)
        self.assertIn("Robin Reed", fields["myfirstauthor"].value)
        self.assertEqual(fields["myfirstaffiliation"].value, self.affil)
        self.assertIn(self.body, tex)
        self.assertIn(self.ref, tex)
        self.assertNotIn("Robin Reed", result.ref_raw_lines)
        self.assertEqual(result.ref_raw_lines, [self.ref])
        self.assertEqual(result.body_text.count(self.book), 0)
        self.assertEqual(result.body_text.count("Robin Reed"), 0)
        self.assertFalse(result.undetected_fields)

    def test_word_parsed_references_still_write_bib(self):
        ref = 'Smith, A. 2023. Logic and Order[M]. London: Example Press.'
        path = self.word(["Reasoning with Examples", self.book, self.body, "References", ref,
                          "Robin Reed", self.affil, self.email])
        result, _ = self.build(path)
        self.assertTrue(result.bib_path)
        self.assertIn("Logic and Order", Path(result.bib_path).read_text())
        self.assertNotIn("Robin Reed", Path(result.bib_path).read_text())

    def test_book_preview_has_exactly_four_fields_and_no_false_form_status(self):
        path = self.word(["Reasoning with Examples", self.book, self.body,
                          "Robin Reed", self.affil, self.email])
        out = self.preview(path)
        self.assertEqual(out["review_book_title"], self.book)
        self.assertEqual([r["field"] for r in out["rows"]],
                         ["title_en", "author_cn", "affiliation_en", "email"])
        self.assertTrue(all(r["status"] == "已填（正文解析）" for r in out["rows"]))
        out = self.preview(path, form={"authors": [{"name_en": "Jamie Hart"}]})
        self.assertEqual(len(out["rows"]), 4)
        self.assertEqual(next(r for r in out["rows"] if r["field"] == "author_cn")["status"], "已填（表单）")

    def test_subtitle_does_not_hide_book_and_is_preserved(self):
        subtitle = "—Comment on A Study of Rules"
        path = self.word(["Reasoning with Examples", subtitle, self.book, self.body,
                          "Robin Reed", self.affil, self.email])
        _, tex = self.build(path)
        self.assertIn("Comment on A Study of Rules", parse_macros(tex)["mytitle"].value)
        self.assertIn(subtitle, self.preview(path)["rows"][0]["value"])
        self.assertEqual(parse_macros(tex)["reviewbooktitle"].value, self.book)
        self.assertIn(self.body, tex)

    def test_mixed_author_and_non_press_imprint_are_accepted(self):
        from slcn.article_type import bibliographic
        self.assertTrue(bibliographic("李乙 and Alba FOX, A Study of Rules, London: Example House, 2024"))
        self.assertFalse(bibliographic("We discuss Alba FOX, A Study of Rules, London: Example House, 2024"))
        self.assertFalse(bibliographic("[1] Alba FOX, A Study of Rules, London: Example House, 2024"))

    def test_parenthesized_prose_is_not_a_signature(self):
        path = self.word(["Reasoning with Examples", self.book, self.body, "(Open Questions)"])
        from slcn.article_type import inspect_review
        info = inspect_review(str(path))
        self.assertEqual(info.author, "")
        self.assertNotIn(3, info.remove)
        result = self.cli(path, "--name", "review", "--force")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("预览元数据", result.stderr)
        self.assertFalse((self.root / "delivery").exists())

    def test_tex_nested_book_and_optional_edition_survive(self):
        book = r"Alba FOX, \textit{A Study of \emph{Rules}}, London: Example Press, 2024"
        edition = r"\textit{《规则研究》}，示例出版社，2026"
        path = self.tex(book=book, extra=r"\newcommand{\reviewbooktitleEN}{" + edition + "}")
        _, tex = self.build(path)
        fields = parse_macros(tex)
        self.assertEqual(fields["reviewbooktitle"].value, book)
        self.assertEqual(fields["reviewbooktitleEN"].value, edition)
        self.assertNotIn("\\textit", self.preview(path)["review_book_title"])
        self.assertIn("A Study of Rules", self.preview(path)["review_book_title"])

    def test_manual_book_is_literal_text_and_wins(self):
        path = self.tex()
        literal = r"A & B_1 50% #2 $3 {edition} \input{secret} ~^"
        _, tex = self.build(path, review_book_title=literal)
        from slcn.wordcore import escape_latex
        self.assertEqual(parse_macros(tex)["reviewbooktitle"].value, escape_latex(literal))
        self.assertEqual(self.preview(path, review_book_title=literal)["review_book_title"], literal)

    def test_missing_book_previews_and_dry_runs_but_never_writes(self):
        path = self.tex(book="null")
        out = self.preview(path)
        self.assertEqual(out["review_book_title"], "")
        self.assertNotIn("摘要", " ".join(r["label"] for r in out["rows"]))
        dry = self.cli(path, "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
        result = self.cli(path, "--force")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("所评书籍信息", result.stderr)
        self.assertFalse((self.root / "delivery").exists())
        with self.assertRaisesRegex(ValueError, "所评书籍信息"):
            self.build(path)
        self.assertFalse(list(self.root.glob("out-*")))

    def test_force_failure_preserves_existing_output(self):
        path = self.tex(book="")
        out = self.root / "delivery" / "review"
        out.mkdir(parents=True)
        sentinel = out / "review.tex"
        sentinel.write_text("existing result")
        result = self.cli(path, "--name", "review", "--force")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(sentinel.read_text(), "existing result")
        self.assertEqual(list(out.iterdir()), [sentinel])

    def test_author_is_naming_only_and_form_does_not_change_auto_name(self):
        path = self.tex()
        form = self.root / "form.json"
        form.write_text(json.dumps({"authors": [{"name_en": "Jamie Hart"}]}))
        before = self.cli(path, "--dry-run")
        with_form = self.cli(path, "--dry-run", "--metadata-json", str(form))
        line = lambda r: next(s for s in r.stdout.splitlines() if s.startswith("输出名"))
        self.assertEqual(line(before), line(with_form))
        result = self.cli(path, "--author", "Taylor Green", "--metadata-json", str(form))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        outputs = list((self.root / "delivery").glob("*/*.tex"))
        self.assertEqual(len(outputs), 1)
        fields = parse_macros(outputs[0].read_text())
        self.assertIn("Jamie Hart", fields["myfirstauthor"].value)
        self.assertNotIn("Taylor Green", fields["myfirstauthor"].value)
        self.assertIn("Green", outputs[0].parent.name)

    def test_name_overrides_author_without_replacing_source_signature(self):
        path = self.tex()
        result = self.cli(path, "--name", "Chosen", "--author", "Taylor Green")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        fields = parse_macros((self.root / "delivery" / "Chosen" / "Chosen.tex").read_text())
        self.assertEqual(fields["myfirstauthor"].value, "Robin Reed")

    def test_dry_run_requires_name_before_missing_book_or_author(self):
        path = self.tex(author="", book="")
        result = self.cli(path, "--dry-run")
        self.assertEqual(result.returncode, 2)
        self.assertIn("输出文件夹名", result.stderr)
        self.assertFalse((self.root / "delivery").exists())
        result = self.cli(path, "--dry-run", "--name", "Chosen")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.root / "delivery").exists())

    def test_tex_cleaning_keeps_repeated_body_text(self):
        body = self.book + "\n" + self.body + "\n" + self.book + "\n(Open Questions)"
        path = self.tex(body=body)
        result, tex = self.build(path)
        self.assertEqual(result.body_text.count(self.book), 1)
        self.assertIn("(Open Questions)", result.body_text)
        self.assertIn(self.body, tex)

    def test_tex_tail_signature_after_bibliography_is_not_a_reference(self):
        body = (self.body + '\n' + r'\begin{thebibliography}{9}' + '\n'
                + r'\bibitem{r} Smith, A., Logic and Order, 2023.' + '\n'
                + r'\end{thebibliography}' + '\nRobin Reed\n' + self.affil + '\n' + self.email)
        path = self.tex(author="", body=body)
        result, tex = self.build(path)
        self.assertEqual(parse_macros(tex)["myfirstauthor"].value, "Robin Reed")
        self.assertTrue(result.bib_path)
        self.assertIn("Logic and Order", Path(result.bib_path).read_text())
        self.assertNotIn("reviewer@example.org", Path(result.bib_path).read_text())

    def test_review_signatures_are_right_aligned_and_other_pages_disabled(self):
        path = self.tex()
        for lang in ("en", "zh"):
            with self.subTest(lang=lang):
                _, tex = self.build(path, lang=lang)
                active = re.sub(r"(?m)%.*$", "", tex)
                self.assertNotIn(r"\myeditor", active.split(r"\begin{document}", 1)[1])
                self.assertNotIn(r"\printtitlepageEN", active)
                self.assertNotIn(r"\printtitlepageCN", active)
                tail = active.split(r"\printbibliography", 1)[1]
                self.assertIn(r"\begin{flushright}", tail)
                self.assertEqual(tail.count(r"\myfirstauthor"), 1)
                self.assertEqual(tail.count(r"\\"), 2 if lang == "en" else 0)

    def test_original_and_interview_override_review_type_only_when_explicit(self):
        path = self.tex()
        for article_type in (None, "original", "interview"):
            with self.subTest(article_type=article_type):
                result = build.build_latex(str(path), str(self.root / str(article_type)),
                    verbose=False, lang="en", article_type=article_type)
                fields = parse_macros(Path(result.tex_path).read_text())
                self.assertEqual(fields["myarticletype"].value,
                                 "bookreview" if article_type is None else "original")

    def test_multiple_tex_metadata_sources_preserve_review_macros_and_null_priority(self):
        from slcn import metadata_source
        path = self.tex(extra=r"\newcommand{\reviewbooktitleEN}{null}")
        second = self.root / "second.tex"
        second.write_text(r"\newcommand{\reviewbooktitleEN}{Later edition}")
        composed, _, _ = metadata_source.compose_latex([str(path), str(second)],
                                                      lang="en", article_type="bookreview")
        out = metadata_source.preview(str(path), [str(path), str(second)],
                                      lang="en", article_type="bookreview")
        result, tex = self.build(path, metadata_path=composed)
        fields = parse_macros(tex)
        self.assertEqual(fields["reviewbooktitle"].value, self.book)
        self.assertEqual(fields["reviewbooktitleEN"].value, "null")
        self.assertEqual(out["review_book_title"], self.book)

    def test_word_source_header_author_is_not_book_author_or_publisher(self):
        from slcn.article_type import inspect_review
        for book in (self.book, "Alba FOX, A Study of Rules, London: Example House, 2024"):
            with self.subTest(book=book):
                path = self.word(["Reasoning with Examples", book, self.body])
                self.assertEqual(inspect_review(str(path)).author, "")
                out = self.preview(path)
                self.assertEqual(next(r for r in out["rows"] if r["field"] == "author_cn")["value"], "")

    def test_tex_standard_title_subtitle_and_plain_book_block(self):
        path = self.root / "article.tex"
        subtitle = "—Comment on A Study of Rules"
        path.write_text("\n".join((r"\documentclass{article}", r"\title{Reasoning with Examples}",
            r"\author{Robin Reed}", r"\begin{document}", r"\maketitle", subtitle,
            self.book, self.body, r"\end{document}")))
        result, tex = self.build(path)
        self.assertEqual(parse_macros(tex)["reviewbooktitle"].value, self.book)
        self.assertIn("Comment on A Study of Rules", parse_macros(tex)["mytitle"].value)
        self.assertNotIn(r"\maketitle", result.body_text)
        self.assertNotIn(self.book, result.body_text)
        self.assertIn(self.body, result.body_text)

    def test_word_chinese_preview_and_signature_have_no_english_missing_fields(self):
        from slcn import metadata_source
        path = self.word(["再论推理的方法", "李乙，《推理研究》，北京：示例出版社，2024",
                          "本书讨论推理的不同方法。这里比较两个论点。", "参考文献", self.ref,
                          "林安", "示例大学哲学系", self.email])
        preview = metadata_source.preview(str(path), [], article_type="bookreview", lang="zh")
        self.assertEqual([r["field"] for r in preview["rows"]],
                         ["title_cn", "author_cn", "affiliation_cn", "email"])
        result, tex = self.build(path, lang="zh")
        self.assertFalse(result.undetected_fields)
        self.assertEqual(parse_macros(tex)["myfirstauthor"].value.strip(), r"\kaishu 林安")
        self.assertIn(self.ref, tex)

    def test_manual_reviewer_with_explicit_name_allows_formal_output(self):
        path = self.tex(author="")
        result = self.cli(path, "--name", "Chosen", "--author-cn", "Jamie Hart")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        fields = parse_macros((self.root / "delivery" / "Chosen" / "Chosen.tex").read_text())
        self.assertIn("Jamie Hart", fields["myfirstauthor"].value)

    def test_display_text_accepts_absent_optional_metadata(self):
        from slcn.article_type import display_text
        for value in (None, ""):
            with self.subTest(value=value):
                self.assertEqual(display_text(value), "")
        self.assertEqual(display_text(r"\emph{A \& \textbf{B}}"), "A & B")

    def test_cli_uses_portable_per_test_isolation(self):
        inherited = {key: "inherited-setting" for key in self.test_env}
        with patch.dict(os.environ, inherited), patch("subprocess.run") as run:
            self.cli(self.root / "source.tex", "--dry-run")
        env = run.call_args.kwargs["env"]
        for key in self.test_env:
            self.assertEqual(env[key], self.test_env[key])
        for key in ("SLCN_MANUSCRIPTS", "SLCN_NOTES", "P2_SETTINGS"):
            self.assertTrue(Path(env[key]).is_relative_to(self.root))

    def test_standard_frontmatter_without_contacts_previews_all_book_modes(self):
        from slcn import article_type, metadata_source
        source_book = r"Example, \emph{Synthetic Book}, Press, 2026."
        manual = "Example, A & B.\nCity: Example Press, 2026. 200 pp."
        for mode in ("missing", "source", "manual"):
            directory = self.root / mode
            directory.mkdir()
            path = directory / "review.tex"
            path.write_text("\n".join((r"\documentclass{article}", r"\title{Synthetic Review}",
                r"\author{Alice Example}",
                (r"\newcommand{\reviewbooktitle}{" + source_book + "}" if mode == "source" else ""),
                r"\begin{document}", "Synthetic review body.", r"\end{document}")), encoding="utf-8")
            before = path.read_bytes()
            kwargs = {"review_book_title": manual} if mode == "manual" else {}
            info = article_type.inspect_review(str(path))
            self.assertEqual((info.affiliation, info.email), ("", ""))
            for lang in ("en", "zh"):
                with self.subTest(mode=mode, lang=lang):
                    preview = metadata_source.preview(str(path), [], article_type="bookreview", lang=lang, **kwargs)
                    rows = {r["field"]: r["value"] for r in preview["rows"]}
                    self.assertEqual(rows["author_cn"], "Alice Example")
                    self.assertEqual(rows["affiliation_en" if lang == "en" else "affiliation_cn"], "")
                    self.assertEqual(rows["email"], "")
                    expected = (manual if mode == "manual" else
                                article_type.display_text(source_book) if mode == "source" else "")
                    self.assertEqual(preview["review_book_title"], expected)
                    if mode == "missing":
                        self.assertTrue(any("所评书籍信息" in hint for hint in preview["warnings"]))
                    self.assertFalse(list(self.root.glob("out-*")))
            self.assertEqual(path.read_bytes(), before)

    def test_split_book_author_is_never_used_as_reviewer(self):
        from slcn import article_type, metadata_source
        cases = (
            ("en", "Reasons Revisited", "Morgan Stone",
             "A Theory of Reasons, Boston: Synthetic Press, 2025"),
            ("zh", "再论推理的方法", "李乙", "《推理研究》，北京：示例出版社，2025"),
            ("en", "Reasons Revisited", "李乙", "A Theory of Reasons, Boston: Synthetic House, 2025"),
            ("zh", "再论推理的方法", "Morgan Stone", "《推理研究》，北京：示例书局，2025"),
            ("en", "Reasons Revisited", "李乙 and Morgan Stone",
             "A Theory of Reasons, Boston: Synthetic House, 2025"),
        )
        for lang, title, book_author, imprint in cases:
            with self.subTest(lang=lang, book_author=book_author):
                path = self.word([title, book_author, imprint, "The BODY_SENTINEL remains intact."])
                info = article_type.inspect_review(str(path))
                self.assertEqual(info.author, "")
                self.assertIn(book_author, info.book_text)
                self.assertIn(imprint, info.book_text)
                self.assertNotIn(3, info.remove)
                preview = metadata_source.preview(str(path), [], article_type="bookreview", lang=lang)
                self.assertEqual(next(r for r in preview["rows"] if r["field"] == "author_cn")["value"], "")
                self.assertIn(book_author, preview["review_book_title"])
                self.assertTrue(any("补填书评人" in s for s in preview["warnings"]))
                for args in (("--dry-run",), (), ("--name", "Chosen", "--force")):
                    result = self.cli(path, *args)
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertIn("预览元数据", result.stderr)
                self.assertFalse((self.root / "delivery").exists())
                with self.assertRaisesRegex(ValueError, "书评人"):
                    self.build(path, lang=lang)
                self.assertFalse(list(self.root.glob("out-*")))

    def test_split_book_with_tail_reviewer_keeps_body_and_references(self):
        from slcn import article_type, metadata_source
        for lang, title, name, bookline, reviewer in (
                ("en", "Reasons Revisited", "Morgan Stone",
                 "A Theory of Reasons, Boston: Synthetic Press, 2025", "Alex River"),
                ("zh", "再论推理的方法", "李乙", "《推理研究》，北京：示例出版社，2025", "林安")):
            with self.subTest(lang=lang):
                prose = "The BODY_SENTINEL remains intact."
                path = self.word([title, name, bookline, prose, "References", self.ref,
                                  reviewer, self.affil, self.email])
                info = article_type.inspect_review(str(path))
                self.assertEqual(info.author, reviewer)
                result, tex = self.build(path, lang=lang)
                fields = parse_macros(tex)
                self.assertIn(reviewer, fields["myfirstauthor"].value)
                self.assertNotIn(name, fields["myfirstauthor"].value)
                self.assertIn(name, fields["reviewbooktitle"].value)
                self.assertIn(r"BODY\_SENTINEL", result.body_text)
                self.assertEqual(result.ref_raw_lines, [self.ref])
                self.assertIn(self.ref, tex)
                self.assertNotIn(name, result.body_text)
                self.assertNotIn(reviewer, result.body_text)
                preview = metadata_source.preview(str(path), [], article_type="bookreview", lang=lang)
                self.assertEqual(next(r for r in preview["rows"] if r["field"] == "author_cn")["value"], reviewer)
                if lang == "en":
                    dry = self.cli(path, "--dry-run")
                    formal = self.cli(path)
                    self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
                    self.assertEqual(formal.returncode, 0, formal.stdout + formal.stderr)
                    get_name = lambda r: next(s for s in r.stdout.splitlines() if s.startswith("输出名"))
                    self.assertEqual(get_name(dry), get_name(formal))
                    self.assertIn("Alex_River", get_name(formal))

    def test_tail_reviewer_overrides_header_without_deleting_body_names(self):
        from slcn.article_type import inspect_review
        path = self.word(["Reasoning with Examples", "Jamie Hart", self.book, self.body,
                          "Jamie Hart", "Robin Reed", "(Open Questions)",
                          "References", self.ref, "Reviewed by Robin Reed", self.affil, self.email])
        info = inspect_review(str(path))
        self.assertEqual(info.author, "Robin Reed")
        result, tex = self.build(path)
        self.assertIn("Robin Reed", parse_macros(tex)["myfirstauthor"].value)
        self.assertEqual(result.body_text.count("Jamie Hart"), 1)
        self.assertEqual(result.body_text.count("Robin Reed"), 1)
        self.assertIn("(Open Questions)", result.body_text)
        self.assertEqual(result.ref_raw_lines, [self.ref])

    def test_legitimate_header_reviewer_before_complete_book_is_preserved(self):
        from slcn.article_type import inspect_review
        for reviewer in ("Robin Reed", "林安"):
            with self.subTest(reviewer=reviewer):
                path = self.word(["Reasoning with Examples", reviewer, self.book, self.body])
                info = inspect_review(str(path))
                self.assertEqual(info.author, reviewer)
                self.assertEqual(info.book_text, self.book)
                result, tex = self.build(path)
                self.assertIn(reviewer, parse_macros(tex)["myfirstauthor"].value)
                self.assertIn(self.body, result.body_text)
                self.assertNotIn(reviewer, result.body_text)

    def test_labelled_header_reviewer_is_not_consumed_by_authorless_book(self):
        from slcn.article_type import inspect_review
        for byline, reviewer, book in (
                ("Reviewed by Robin Reed", "Robin Reed", "A Study of Rules, London: Example House, 2024"),
                ("书评人：林安", "林安", "《推理研究》，北京：示例书局，2024")):
            with self.subTest(byline=byline):
                path = self.word(["Reasoning with Examples", byline, book, self.body])
                info = inspect_review(str(path))
                self.assertEqual(info.author, reviewer)
                self.assertEqual(info.book_text, book)
                result, tex = self.build(path)
                self.assertIn(reviewer, parse_macros(tex)["myfirstauthor"].value)
                self.assertIn(self.body, result.body_text)

    def test_three_line_book_and_subtitle_do_not_consume_body(self):
        from slcn.article_type import inspect_review
        for author, title, imprint in (
                ("Morgan Stone", "A Theory of Reasons", "Boston: Synthetic House, 2025"),
                ("李乙", "《推理研究》", "北京：示例书局，2025"),
                ("李乙 and Morgan Stone", "A Theory of Reasons", "Boston: Synthetic House, 2025")):
            with self.subTest(author=author):
                path = self.word(["Reasons Revisited", "—Comment on Reasons", author, title,
                                  imprint, self.body, "Robin Reed", self.affil, self.email])
                info = inspect_review(str(path))
                self.assertEqual(info.author, "Robin Reed")
                for part in (author, title, imprint):
                    self.assertIn(part, info.book_text)
                self.assertNotIn(5, info.remove)
                result, tex = self.build(path)
                self.assertIn(self.body, result.body_text)
                self.assertIn("Comment on Reasons", parse_macros(tex)["mytitle"].value)
                self.assertNotIn(title, result.body_text)
                # 同一分行书目无文末署名时不得把著者当作书评人。
                unsigned = self.word(["Reasons Revisited", "—Comment on Reasons", author,
                                      title, imprint, self.body], name="unsigned.docx")
                self.assertEqual(inspect_review(str(unsigned)).author, "")
                self.assertIn(author, inspect_review(str(unsigned)).book_text)

    def test_missing_reviewer_force_preserves_existing_output_and_source(self):
        path = self.word(["Reasons Revisited", "Morgan Stone",
                          "A Theory of Reasons, Boston: Synthetic House, 2025", self.body])
        source_bytes = path.read_bytes()
        out = self.root / "delivery" / "Chosen"
        out.mkdir(parents=True)
        sentinel = out / "Chosen.tex"
        sentinel.write_text("existing result")
        dry = self.cli(path, "--name", "Chosen", "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
        formal = self.cli(path, "--name", "Chosen", "--force")
        self.assertEqual(formal.returncode, 2, formal.stdout + formal.stderr)
        self.assertIn("预览元数据", formal.stderr)
        self.assertEqual(sentinel.read_text(), "existing result")
        self.assertEqual(list(out.iterdir()), [sentinel])
        self.assertEqual(path.read_bytes(), source_bytes)

    def test_authorless_split_book_preserves_first_body_name_and_parsed_reference(self):
        from slcn.article_type import inspect_review
        ref = 'Smith, A. 2023. Logic and Order[M]. London: Example Press.'
        for title, imprint in (("A Theory of Reasons", "Boston: Synthetic House, 2025"),
                               ("《推理研究》", "北京：示例书局，2025")):
            with self.subTest(title=title):
                path = self.word(["Reasons Revisited", title, imprint, "Morgan Stone",
                                  self.body, "References", ref, "Robin Reed", self.affil, self.email])
                source_bytes = path.read_bytes()
                info = inspect_review(str(path))
                self.assertNotIn(3, info.remove)
                self.assertEqual(info.author, "Robin Reed")
                result, tex = self.build(path)
                self.assertIn("Morgan Stone", result.body_text)
                self.assertIn(self.body, result.body_text)
                self.assertIn(title, parse_macros(tex)["reviewbooktitle"].value)
                self.assertTrue(result.bib_path)
                bib = Path(result.bib_path).read_text()
                self.assertIn("Logic and Order", bib)
                self.assertNotIn("Robin Reed", bib)
                self.assertEqual(path.read_bytes(), source_bytes)

    def test_tex_split_book_uses_tail_reviewer_over_stale_macro(self):
        from slcn.article_type import inspect_review
        for author, title, imprint in (
                ("Morgan Stone", "A Theory of Reasons", "Boston: Synthetic House, 2025"),
                ("李乙", "《推理研究》", "北京：示例书局，2025")):
            with self.subTest(author=author):
                body = "\n".join((author, title + ", " + imprint, self.body,
                                   "Reviewed by Alex River", self.affil, self.email))
                path = self.tex(author="Stale Person", book="", body=body)
                info = inspect_review(str(path))
                self.assertEqual(info.author, "Alex River")
                self.assertIn(author, info.book_text)
                result, tex = self.build(path)
                self.assertEqual(parse_macros(tex)["myfirstauthor"].value, "Alex River")
                self.assertIn(self.body, result.body_text)
                self.assertNotIn(author, result.body_text)

    def test_word_affiliation_preview_falls_back_like_formal_output(self):
        from slcn import metadata_source
        for lang, main, other in (("zh", "affiliation_cn", self.affil),
                                  ("en", "affiliation_en", "示例大学哲学系")):
            with self.subTest(lang=lang):
                path = self.word(["Reasoning with Examples", self.book, self.body,
                                  "Robin Reed", other, self.email])
                preview = metadata_source.preview(str(path), [], article_type="bookreview", lang=lang)
                row = next(r for r in preview["rows"] if r["field"] == main)
                self.assertEqual(row["value"], other)
                self.assertEqual(row["status"], "已填（正文解析）")
                result, tex = self.build(path, lang=lang)
                self.assertEqual(parse_macros(tex)["myfirstaffiliation"].value, row["value"])
                self.assertFalse(result.undetected_fields)


if __name__ == "__main__":
    unittest.main()
