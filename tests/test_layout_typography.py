"""Auto-QA page-frame and typography check of layout mode (scripts/luka/layout_typography.py, si_layout.md Mục 2)."""

from __future__ import annotations

import re
import sys
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts" / "luka"))

import html_qa as qa  # noqa: E402
import layout_typography as lt  # noqa: E402
from layout_typography import find_typography_issues  # noqa: E402


def _base_css() -> str:
    """The Base CSS block of si_layout.md: the reference every draft starts from."""
    text = (REPO_ROOT / "si_layout.md").read_text(encoding="utf-8")
    blocks = [b for b in re.findall(r"```css\n(.*?)```", text, re.DOTALL) if "html { font-size: 18px; }" in b]
    if len(blocks) != 1:
        raise AssertionError(f"expected one Base CSS block in si_layout.md, found {len(blocks)}")
    return blocks[0]


def _page(css: str, body: str = "<p>Nội dung</p>", pages: str | None = None) -> str:
    sections = pages if pages is not None else f'<section id="pdf-page-1" class="pdf-page" data-page="1">{body}</section>'
    return f"<!DOCTYPE html><html lang=\"vi\"><head><title>T</title><style>{css}</style></head><body>{sections}</body></html>"


class BaseCssTests(unittest.TestCase):
    def test_base_css_of_si_layout_passes(self) -> None:
        self.assertEqual(find_typography_issues(_page(_base_css())), [])

    def test_allowed_variations_pass(self) -> None:
        extra = (
            "@media screen and (max-width: 640px) { html { font-size: 16px; } body { font-size: 15px; } }"
            "@media print { html { font-size: 10pt; } }"
            ".table-wrapper table { font-size: 0.78rem; } figcaption { font-size: 15px; }"
            "pre, code { font-family: var(--font-mono); } .kbd { font-family: 'Courier New', monospace; }"
            "h1 { font: 800 2rem/1.2 var(--font-sans); } .x { font-family: inherit; }"
        )
        body = (
            '<p class="cjk" style="font-family: \'Yu Gothic\', sans-serif">日本語</p>'
            '<span style="font-family: var(--font-sans); font-size: 13px">nhãn</span>'
        )
        self.assertEqual(find_typography_issues(_page(_base_css() + extra, body)), [])

    def test_root_size_as_percentage_and_body_shorthand_pass(self) -> None:
        css = ":root { --font-sans: 'Inter', Arial, sans-serif; } html { font-size: 112.5%; } body { font: 1rem/1.6 var(--font-sans); }"
        self.assertEqual(find_typography_issues(_page(css)), [])


class ViolationTests(unittest.TestCase):
    OK_HEAD = ":root { --font-sans: 'Inter', Arial, sans-serif; } html { font-size: 18px; } body { font-family: var(--font-sans); }"

    def _issues(self, css: str, body: str = "<p>x</p>", pages: str | None = None) -> str:
        return "\n".join(find_typography_issues(_page(css, body, pages)))

    def test_serif_body_copied_from_the_source(self) -> None:
        css = (
            ":root { --font-sans: 'Inter', sans-serif; --font-serif: 'Source Serif 4', Georgia, serif; }"
            " body { font-family: var(--font-serif); font-size: 14.5px; }"
        )
        issues = self._issues(css)
        self.assertIn("No root font size", issues)
        self.assertIn("body font size must be 1rem", issues)
        self.assertIn("14.5px", issues)
        self.assertIn("Font family other than Inter", issues)
        self.assertIn("var(--font-serif)", issues)

    def test_wrong_root_size(self) -> None:
        issues = self._issues(self.OK_HEAD + " html { font-size: 14px; }")
        self.assertIn("Root font size must be 18px", issues)
        self.assertIn("found: 14px", issues)

    def test_font_sans_not_led_by_inter(self) -> None:
        css = self.OK_HEAD.replace("'Inter', Arial", "Roboto, 'Inter'")
        self.assertIn("--font-sans: Roboto", self._issues(css))

    def test_other_family_in_a_rule_or_shorthand(self) -> None:
        self.assertIn("h2 { font-family: Georgia, serif }", self._issues(self.OK_HEAD + " h2 { font-family: Georgia, serif; }"))
        issues = self._issues(self.OK_HEAD + " p { font: italic 16px/1.5 'Times New Roman', serif; }")
        self.assertIn("p { font: italic 16px/1.5 'Times New Roman', serif }", issues)

    def test_other_family_in_print_rules(self) -> None:
        self.assertIn("Font family other than Inter", self._issues(self.OK_HEAD + " @media print { body { font-family: Georgia, serif; } }"))

    def test_other_family_in_an_inline_style(self) -> None:
        issues = self._issues(self.OK_HEAD, '<p style="font-family: Georgia, serif">x</p>')
        self.assertIn('<p> style="font-family: Georgia, serif"', issues)

    def test_cjk_stack_outside_cjk(self) -> None:
        self.assertIn("Font family other than Inter", self._issues(self.OK_HEAD + " .note { font-family: 'Yu Gothic', sans-serif; }"))

    def test_body_without_font_family(self) -> None:
        css = ":root { --font-sans: 'Inter', sans-serif; } html { font-size: 18px; } p { font-family: var(--font-sans); }"
        self.assertIn("body sets no font family", self._issues(css))

    def test_missing_or_partial_page_frame(self) -> None:
        own = '<section class="page" id="page-1"><p>x</p></section>'
        self.assertIn("No page frame", self._issues(self.OK_HEAD, pages=own))
        partial = '<section id="pdf-page-1" class="pdf-page"></section><section class="pdf-page"></section><section id="pdf-page-3"></section>'
        issues = self._issues(self.OK_HEAD, pages=partial)
        self.assertNotIn("No page frame", issues)
        self.assertIn('need both id="pdf-page-N" and class="pdf-page"', issues)
        self.assertIn('id="pdf-page-3"', issues)


class AutoQaGateTests(unittest.TestCase):
    def test_check_runs_only_when_asked(self) -> None:
        bad = _page("body { font-family: Georgia, serif; font-size: 14px; }", pages="<p>x</p>")
        from contextlib import redirect_stdout
        from io import StringIO

        with redirect_stdout(StringIO()):
            qa.run_html_qa_check(bad, skip_table_wrapper_check=True)
        with self.assertRaisesRegex(ValueError, r"(?s)HTML Auto-QA FAILED.*No page frame.*Font family other than Inter"):
            qa.run_html_qa_check(bad, skip_table_wrapper_check=True, check_typography=True)

    def test_decl_regex_parses_valid_css_and_stays_linear(self) -> None:
        decls = lt._parse_decls("color:red;font-size:18px;--font-sans:'Inter', sans-serif;-webkit-font-smoothing:antialiased")
        self.assertEqual(
            decls,
            [
                ("color", "red"),
                ("font-size", "18px"),
                ("--font-sans", "'Inter', sans-serif"),
                ("-webkit-font-smoothing", "antialiased"),
            ],
        )
        t0 = time.perf_counter()
        self.assertEqual(lt._parse_decls("a" * 20_000 + "!"), [])
        self.assertEqual(lt._parse_decls("--" + "a" * 20_000 + "!"), [])
        self.assertLess(time.perf_counter() - t0, 0.5)


if __name__ == "__main__":
    unittest.main()
