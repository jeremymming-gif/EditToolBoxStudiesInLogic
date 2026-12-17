#!/usr/bin/env python3
"""元数据预览语种显示 bug（bug c）的 TDD 套件。

`metadata_source.preview()` 在未指定语种时曾写死 `lang or "zh"`，导致 GUI
元数据预览面板显示「语种 zh」，而实际转换（convert.py 的 `detect_lang`）会把
英文稿判为 en。本套件钉住：预览的 "lang" 字段在未指定语种时必须与
`detect_lang(source)` 一致，显式 lang 仍优先；且 preview 保持只读。

夹具全部写在 tempfile 临时目录下（可用 TMPDIR 隔离），不读稿件库。
用法（cwd=Engine）：
    PYTHONDONTWRITEBYTECODE=1 SLCN_MANUSCRIPTS=/dev/null PYTHONPATH="$PWD/vendor" \
        /opt/homebrew/bin/python3.14 -B -m unittest tests.test_metadata_source_preview_lang -v
"""

from __future__ import annotations

import os
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import warnings
from pathlib import Path

_ENGINE = Path(__file__).resolve().parents[1]
for _p in (str(_ENGINE), os.path.join(str(_ENGINE), "vendor")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from slcn import metadata_source  # noqa: E402

_EN_TEX = (
    "\\documentclass{article}\n"
    "\\begin{document}\n"
    "The logic of conditional proof and its applications in philosophy.\n"
    "We study entailment, consequence relations, and consequence operators.\n"
    "This manuscript contains no Chinese characters in its body text.\n"
    "A formal treatment of the deduction theorem is given in section two.\n"
    "The results are compared with several well known semantic frameworks.\n"
    "All assertions are supported by rigorous mathematical argumentation.\n"
    "\\end{document}\n"
)

_ZH_TEX = (
    "\\documentclass{article}\n"
    "\\begin{document}\n"
    "本文研究条件证明的逻辑结构及其在哲学推理中的应用与价值。\n"
    "我们考察蕴涵关系、推论关系以及相应的形式化语义刻画与性质。\n"
    "全文用大量篇幅讨论演绎定理的形式证明与相关技术问题。\n"
    "这些结论与若干已有的语义学框架进行了细致的比较分析。\n"
    "所有论断都给出了严格的数学论证与形式化说明。\n"
    "\\end{document}\n"
)


class PreviewLangTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # detect_lang()（已提交的 convert_metadata.py，不在本代理写域内）用裸 open()
        # 读 .tex，Python 3.14 的 unittest 默认会报 ResourceWarning；那是既有实现细节，
        # 与本套件要钉的预览语种行为无关，仅在本套件内静音以保持证据输出干净。
        warnings.filterwarnings("ignore", category=ResourceWarning,
                                message="unclosed file")
        cls.tmp = tempfile.mkdtemp(prefix="slcn-preview-lang-")
        cls.en = os.path.join(cls.tmp, "english.tex")
        cls.zh = os.path.join(cls.tmp, "chinese.tex")
        for path, text in ((cls.en, _EN_TEX), (cls.zh, _ZH_TEX)):
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _tex(self, name: str, text: str) -> str:
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return path

    @staticmethod
    def _row(out: dict, field: str) -> dict:
        return next(row for row in out["rows"] if row["field"] == field)

    def test_lang_none_english_source_previews_en(self):
        """未指定语种 + 英文稿 → 预览 lang 应为 en（当前写死 zh，RED）。"""
        out = metadata_source.preview(self.en, [])
        self.assertEqual(out["lang"], "en")

    def test_lang_none_chinese_source_previews_zh(self):
        """未指定语种 + 中文稿 → 预览 lang 应为 zh。"""
        out = metadata_source.preview(self.zh, [])
        self.assertEqual(out["lang"], "zh")

    def test_explicit_lang_wins_over_detection(self):
        """显式 lang='en' 优先，不被 detect_lang 覆盖（即便稿件明显是中文）。"""
        out = metadata_source.preview(self.zh, [], lang="en")
        self.assertEqual(out["lang"], "en")

    def test_preview_is_read_only(self):
        """preview() 不产生任何产物文件/目录（只对传入的临时目录断言）。"""
        before = sorted(os.listdir(self.tmp))
        metadata_source.preview(self.zh, [])
        self.assertEqual(sorted(os.listdir(self.tmp)), before)

    def test_article_frontmatter_fields_follow_chinese_template_slots(self):
        source = self._tex("article-zh.tex", r"""\documentclass{article}
\title{中文测试题名}
\author{李雷}
\affil{示例大学哲学学院}
\email{li@example.test}
\begin{document}
\begin{abstract}中文测试摘要。\textbf{关键词：}逻辑；演绎\end{abstract}
\end{document}
""")
        out = metadata_source.preview(source, [])
        self.assertEqual(out["lang"], "zh")
        expected = {
            "title_cn": "中文测试题名", "author_cn": "李雷",
            "affiliation_cn": "示例大学哲学学院", "email": "li@example.test",
            "abstract_cn": "中文测试摘要。", "keywords_cn": "逻辑；演绎",
        }
        for field, value in expected.items():
            with self.subTest(field=field):
                self.assertEqual(self._row(out, field)["value"], value)

    def test_article_frontmatter_fields_follow_english_template_slots(self):
        source = self._tex("article-en.tex", r"""\documentclass{article}
\title{A Synthetic Article}
\author{Alex Example}
\affiliation{Example University, Logic Department}
\email{alex@example.test}
\begin{document}
\begin{abstract}A synthetic abstract about formal logic.\end{abstract}
\keywords{logic, inference}
\end{document}
""")
        out = metadata_source.preview(source, [])
        self.assertEqual(out["lang"], "en")
        expected = {
            "title_en": "A Synthetic Article", "author_en": "Alex Example",
            "affiliation_en": "Example University, Logic Department",
            "email": "alex@example.test",
            "abstract_en": "A synthetic abstract about formal logic.",
            "keywords_en": "logic, inference",
        }
        for field, value in expected.items():
            with self.subTest(field=field):
                self.assertEqual(self._row(out, field)["value"], value)

    def test_existing_template_macros_suppress_article_fallback_as_in_conversion(self):
        source = self._tex("mixed-template.tex", r"""\documentclass{article}
\newcommand{\mytitle}{Template Title}
\title{Conflicting Article Title}
\author{Alex Example}
\begin{document}
\begin{abstract}Article abstract should not be used.\end{abstract}
\end{document}
""")
        out = metadata_source.preview(source, [], lang="en")
        self.assertEqual(self._row(out, "title_en")["value"], "Template Title")
        self.assertEqual(self._row(out, "author_en")["value"], "")
        self.assertEqual(self._row(out, "abstract_en")["value"], "")

    def test_null_template_macro_allows_article_fallback(self):
        source = self._tex("empty-template.tex", r"""\documentclass{article}
\newcommand{\mytitle}{null}
\title{Fallback Title}
\author{Alex Example}
\begin{document}\end{document}
""")
        out = metadata_source.preview(source, [], lang="en")
        self.assertEqual(self._row(out, "title_en")["value"], "Fallback Title")
        self.assertEqual(self._row(out, "author_en")["value"], "Alex Example")

    def test_form_override_conflict_keeps_existing_preview_conflict_behavior(self):
        source = self._tex("article-conflict.tex", r"""\documentclass{article}
\title{Article Title}
\begin{document}\end{document}
""")
        out = metadata_source.preview(source, [], lang="en",
                                      form={"title_en": "Form Title"})
        row = self._row(out, "title_en")
        self.assertEqual(row["value"], "Form Title")
        self.assertEqual(row["status"], metadata_source.STATUS_FORM)
        self.assertTrue(any("Article Title" in conflict for conflict in out["conflicts"]))

    def test_blank_or_comment_only_article_metadata_is_not_invented(self):
        source = self._tex("article-empty.tex", r"""\documentclass{article}
% \title{Commented Title}
\title{   }
\author{   }
\begin{document}
Ordinary prose mentioning Sample University without metadata commands.
\end{document}
""")
        out = metadata_source.preview(source, [], lang="en")
        for field in ("title_en", "author_en", "affiliation_en", "email", "abstract_en"):
            with self.subTest(field=field):
                self.assertEqual(self._row(out, field)["value"], "")


class PreviewSourceSelectionTests(unittest.TestCase):
    """合成 CLI 正反例：预览选源与真正生成 TeX 使用同一来源。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="slcn-preview-source-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        self.source = self._write("source.tex", r"""\documentclass{article}
\title{Body Title}
\author{Alex Example}
\begin{document}
\begin{abstract}Body abstract must not leak into external metadata.\end{abstract}
Synthetic prose about logic.
\end{document}
""")

    def _write(self, name, text):
        path = self.tmp / name
        path.write_text(text, encoding="utf-8")
        return str(path)

    def _run(self, *extra):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", SLCN_MANUSCRIPTS="/dev/null",
                   SLCN_NOTES="/dev/null", PYTHONIOENCODING="utf-8")
        cmd = [sys.executable, "-B", str(_ENGINE / "convert.py"), "--source", self.source,
               "--out", str(self.tmp / "out"), "--name", "Synthetic",
               "--no-original", "--no-bibdb-verify", "--no-bibdb-apply", *extra]
        result = subprocess.run(cmd, cwd=self.tmp, env=env, capture_output=True,
                                text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def _check_cli(self, paths, expected, *, lang="en", form=None):
        options = [flag for p in paths for flag in ("--metadata", p)]
        if lang:
            options += ["--lang", lang]
        if form:
            options += ["--metadata-json", self._write("form.json", json.dumps(form))]
        # 预览只允许新增指定 JSON，源目录其余内容（含源文件字节）必须不变。
        preview_path = self.tmp / "preview.json"
        preview_path.unlink(missing_ok=True)
        before = {p.relative_to(self.tmp): p.read_bytes()
                  for p in self.tmp.rglob("*") if p.is_file()}
        self._run(*options, "--metadata-preview-out", str(preview_path))
        self.assertFalse((self.tmp / "out").exists())
        self.assertEqual({p.relative_to(self.tmp): p.read_bytes()
                          for p in self.tmp.rglob("*") if p.is_file() and p != preview_path}, before)
        out = json.loads(preview_path.read_text(encoding="utf-8"))
        self._run(*options)
        tex = (self.tmp / "out/Synthetic/Synthetic.tex").read_text(encoding="utf-8")
        macros = metadata_source.latex.parse_macros(tex)
        for field, value in expected.items():
            with self.subTest(field=field):
                row = PreviewLangTests._row(out, field)
                self.assertEqual(row["value"], value)
                slot = metadata_source._CANON_MACRO[out["lang"]][field]
                self.assertEqual(macros[slot].value, value)
        for p, content in before.items():
            self.assertEqual((self.tmp / p).read_bytes(), content)
        return out, macros

    def test_single_explicit_template_replaces_source_metadata(self):
        meta = self._write("external.tex", r"""\newcommand{\mytitle}{External Title}
\newcommand{\myfirstauthor}{Blair Sample}
""")
        out, macros = self._check_cli([meta], {"title_en": "External Title",
                                               "author_en": "Blair Sample"})
        self.assertEqual(PreviewLangTests._row(out, "abstract_en")["value"], "")
        self.assertNotIn("Body abstract", macros["myabstract"].value)
        self.assertIn("external.tex", PreviewLangTests._row(out, "title_en")["source"])

    def test_single_explicit_standard_frontmatter_is_used(self):
        meta = self._write("external.tex", r"""\documentclass{article}
\title{External Article Title}
\author{Blair Sample}
\begin{document}\end{document}
""")
        self._check_cli([meta], {"title_en": "External Article Title", "author_en": "Blair Sample"})

    def test_without_external_source_article_fallback_still_matches_conversion(self):
        self._check_cli([], {"title_en": "Body Title", "author_en": "Alex Example"})

    def test_discovered_separate_frontmatter_matches_conversion(self):
        Path(self.source).write_text("\\title{Ignored Body Title}\nSynthetic body fragment.\n",
                                     encoding="utf-8")
        meta = self._write("front.tex", r"""\documentclass{article}
\newcommand{\synthetic}{x}
\title{Discovered Title}
\author{Blair Sample}
\begin{document}\end{document}
""")
        plan = metadata_source.sources.discover_latex_sources(self.source)
        self.assertEqual(os.path.abspath(plan.metadata.path), meta)
        out, _ = self._check_cli([], {"title_en": "Discovered Title", "author_en": "Blair Sample"})
        self.assertIn("自动前言源", PreviewLangTests._row(out, "title_en")["source"])

    def test_external_template_also_controls_auto_detected_language(self):
        meta = self._write("external.tex", r"""\newcommand{\mytitleEN}{English Translation}
\newcommand{\mytitle}{合成题名}
\newcommand{\myfirstauthor}{李雷}
""")
        out, _ = self._check_cli([meta], {"title_cn": "合成题名", "author_cn": "李雷"}, lang=None)
        self.assertEqual(out["lang"], "zh")

    def test_multiple_supplements_keep_first_value_then_form_override(self):
        first = self._write("first.tex", r"""\newcommand{\mytitle}{First Title}
\newcommand{\myfirstauthor}{Blair Sample}
""")
        second = self._write("second.tex", r"""\newcommand{\mytitle}{Second Title}
\newcommand{\myfirstaffiliation}{Synthetic University}
""")
        self._check_cli([first, second], {"title_en": "First Title", "author_en": "Blair Sample",
                                           "affiliation_en": "Synthetic University"})
        # 第二次用独立产物目录，保留本次合成输入，核证人工值最终覆盖。
        shutil.rmtree(self.tmp / "out")
        out, _ = self._check_cli([first, second], {"title_en": "Form Title"},
                                 form={"title_en": "Form Title"})
        self.assertEqual(PreviewLangTests._row(out, "title_en")["status"], metadata_source.STATUS_FORM)
        self.assertTrue(any("First Title" in conflict for conflict in out["conflicts"]))

    def test_existing_merge_priority_is_unchanged(self):
        first = metadata_source.Extracted("first.tex", fields={"title_en": "First", "email": "first@example.test"})
        second = metadata_source.Extracted("second.tex", fields={"email": "second@example.test"})
        merged = metadata_source.merge({"title_en": "Body"}, [first, second])
        self.assertEqual(merged.fields, {"title_en": "Body", "email": "first@example.test"})
        merged = metadata_source.merge({"title_en": "Body"}, [first, second], {"title_en": "Form"})
        self.assertEqual(merged.fields["title_en"], "Form")

    def test_existing_template_preview_does_not_adopt_neighboring_template(self):
        Path(self.source).write_text(r"\newcommand{\mytitle}{Selected Template}", encoding="utf-8")
        self._write("neighbor.tex", r"""\newcommand{\mytitle}{Neighbor Title}
\newcommand{\myfirstauthor}{Blair Sample}
\newcommand{\myabstract}{Neighbor abstract}
\newcommand{\myfirstaffiliation}{Synthetic University}
\newcommand{\myfirstemail}{blair@example.test}
""")
        out = metadata_source.preview(self.source, [], lang="en")
        self.assertEqual(PreviewLangTests._row(out, "title_en")["value"], "Selected Template")
        self.assertEqual(PreviewLangTests._row(out, "author_en")["value"], "")

    def test_standard_multiple_authors_do_not_merge_into_first_author(self):
        Path(self.source).write_text(r"""\documentclass{article}
\title{Synthetic Multiple Authors}
\author{Alex Example \and Blair Sample}
\affil{Synthetic University}
\begin{document}Synthetic prose.\end{document}
""", encoding="utf-8")
        out, macros = self._check_cli([], {"author_en": "Alex Example",
                                           "affiliation_en": "Synthetic University"})
        self.assertEqual(macros["mysecondauthor"].value, "Blair Sample")
        self.assertNotIn("Blair Sample", PreviewLangTests._row(out, "author_en")["value"])


if __name__ == "__main__":
    unittest.main()
