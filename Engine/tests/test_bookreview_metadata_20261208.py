#!/usr/bin/env python3.14
"""B-383：书评的所评书信息应写入成稿中的模板槽位。"""

import sys
import tempfile
import unittest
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


if __name__ == "__main__":
    unittest.main()
