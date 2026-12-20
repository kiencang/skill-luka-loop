"""Page-sized printing of layout HTML (scripts/luka/print_fit.py): the script pack_html.py adds so Ctrl+P prints each
`<section class="pdf-page">` on a sheet of its own on-screen size."""

from __future__ import annotations

import base64
import hashlib
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts" / "luka"))

import html_qa as qa  # noqa: E402
import image_ops as iops  # noqa: E402
import packager as pkg  # noqa: E402
import print_fit as pf  # noqa: E402
from layout_typography import find_typography_issues  # noqa: E402
from reader_shell import normalize_script_body  # noqa: E402

STYLE = "<style>:root{--font-sans:'Inter',sans-serif}html{font-size:18px}body{font-family:var(--font-sans)}%s</style>"
PAGE = '<section id="pdf-page-1" class="pdf-page"><p>Nội dung</p></section>'


def _doc(css: str = "", body: str = PAGE) -> str:
    return f"<!DOCTYPE html><html><head><title>T</title>{STYLE % css}</head><body>{body}</body></html>"


def _styles(html: str) -> str:
    """The <style> text of a page, without the print script (which writes its own `@media print` block)."""
    return "".join(re.findall(r"(?is)<style\b[^>]*>(.*?)</style>", html))


def _base_css() -> str:
    text = (REPO_ROOT / "si_layout.md").read_text(encoding="utf-8")
    blocks = [b for b in re.findall(r"```css\n(.*?)```", text, re.DOTALL) if "html { font-size: 18px; }" in b]
    if len(blocks) != 1:
        raise AssertionError(f"expected one Base CSS block in si_layout.md, found {len(blocks)}")
    return blocks[0]


class TestInjectPrintFit(unittest.TestCase):
    def test_adds_the_script_once_before_body_close(self) -> None:
        out, added = pf.inject_print_fit(_doc())
        self.assertTrue(added)
        self.assertEqual(out.count(pf.PRINT_FIT_TAG), 1)
        self.assertTrue(out.endswith(pf.PRINT_FIT_TAG + "</body></html>"))
        again, added_again = pf.inject_print_fit(out)
        self.assertTrue(added_again)
        self.assertEqual(again, out)

    def test_html_without_page_frames_is_left_alone(self) -> None:
        plain = _doc(body="<main><p>Một cột</p></main>")
        self.assertEqual(pf.inject_print_fit(plain), (plain, False))
        commented = _doc(body='<!-- <section class="pdf-page"> --><p>x</p>')
        self.assertEqual(pf.inject_print_fit(commented), (commented, False))
        stale = plain.replace("</body>", pf.PRINT_FIT_TAG + "</body>")
        self.assertEqual(pf.inject_print_fit(stale), (plain, False))

    def test_body_close_inside_a_comment_or_script_is_not_used(self) -> None:
        html = _doc(body=PAGE + "<!-- </body> --><script>var s = '</body>';</script>")
        out, _ = pf.inject_print_fit(html)
        self.assertTrue(out.endswith(pf.PRINT_FIT_TAG + "</body></html>"))

    def test_only_print_only_media_blocks_are_switched_off(self) -> None:
        css = (
            "@media print { .a { color: red; } }"
            "@media only print and (orientation: portrait) { .b { color: red; } }"
            "@media screen and (max-width: 760px) { .c { color: red; } }"
            "@media (max-width: 720px) { .d { color: red; } }"
            "@media screen, print { .e { color: red; } }"
            "@media all { .f { color: red; } }"
        )
        out, _ = pf.inject_print_fit(_doc(css))
        css_out = _styles(out)
        self.assertNotIn("@media print", css_out)
        self.assertNotIn("@media only print", css_out)
        self.assertEqual(css_out.count("@media not all {"), 2)
        for kept in ("@media screen and (max-width: 760px)", "@media (max-width: 720px)", "@media screen, print",
                     "@media all"):
            self.assertIn(kept, out)

    def test_si_layout_base_css_has_no_print_block_and_still_passes_the_typography_check(self) -> None:
        self.assertNotIn("@media print", _base_css())
        self.assertNotIn("@page", _base_css())
        out, _ = pf.inject_print_fit(_doc(_base_css() + "\n@media print { html { font-size: 10.5pt; } }"))
        self.assertIn("@media not all {", _styles(out))
        self.assertNotIn("@media print", _styles(out))
        self.assertEqual(find_typography_issues(out), [])


class TestPrintFitScriptRules(unittest.TestCase):
    def test_script_measures_pages_and_waits_for_fonts_and_mathjax(self) -> None:
        body = pf.PRINT_FIT_BODY
        for needle in ("section.pdf-page", "@page ", "--page-width", "document.fonts", "MathJax.startup.promise",
                       "beforeprint", "matchMedia('print')", "print-color-adjust: exact"):
            self.assertIn(needle, body)
        self.assertNotIn("`", body, "ES5 only: no template literals")
        self.assertNotRegex(body, r"\b(?:let|const)\s", "ES5 only: var, not let/const")
        self.assertNotIn("=>", body, "ES5 only: no arrow functions")

    def test_qa_accepts_the_script_only_when_allowed_and_unchanged(self) -> None:
        out, _ = pf.inject_print_fit(_doc())
        allowed = frozenset({normalize_script_body(pf.PRINT_FIT_BODY)})
        scanner = qa.run_html_qa_check(out, skip_table_wrapper_check=True, allowed_inline_scripts=allowed)
        self.assertEqual(scanner.allowed_inline_script_raw_bodies, [pf.PRINT_FIT_BODY])
        with self.assertRaisesRegex(ValueError, "script"):
            qa.run_html_qa_check(out, skip_table_wrapper_check=True)
        tampered = out.replace("var SLACK = 12;", "var SLACK = 12; fetch('https://evil.example');")
        with self.assertRaisesRegex(ValueError, "script"):
            qa.run_html_qa_check(tampered, skip_table_wrapper_check=True, allowed_inline_scripts=allowed)


class TestPackagerAddsPrintFit(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="luka_print_fit_"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _pack(self, html: str, name: str) -> str:
        draft = self.tmp / f"{name}_draft.html"
        draft.write_text(html, encoding="utf-8")
        out = pkg.embed_images_and_package(
            html_path=draft,
            optimize_image_bytes_fn=iops._optimize_image_bytes,
            out_html_path=str(self.tmp / f"{name}.html"),
        )
        return out.read_text(encoding="utf-8")

    def test_layout_page_gets_script_and_its_hash_in_the_csp(self) -> None:
        text = self._pack(_doc("@media print { @page { size: A4; } .pdf-page { width: 100% !important; } }"), "fit")
        digest = base64.b64encode(hashlib.sha256(pf.PRINT_FIT_BODY.encode("utf-8")).digest()).decode("ascii")
        self.assertIn(f"script-src 'sha256-{digest}';", text)
        self.assertEqual(text.count('data-luka-print-fit="1"'), 1)
        self.assertNotIn("@media print", _styles(text))
        repacked = self._pack(text, "fit_again")
        self.assertEqual(repacked.count('data-luka-print-fit="1"'), 1)
        self.assertEqual(repacked.count('data-luka-csp="1"'), 1)

    def test_quoted_gt_in_style_and_section_attributes_still_injects_and_disables_print(self) -> None:
        html = (
            "<!DOCTYPE html><html><head><title>T</title>"
            '<style data-note="a>b">'
            ":root { --font-sans: 'Inter', sans-serif; } html { font-size: 18px; } "
            "body { font-family: var(--font-sans); font-size: 1rem; } "
            "@media print { .pdf-page { width: 100%; } }</style>"
            '</head><body><section data-note="x>y" id="pdf-page-1" class="pdf-page"><p>ok</p></section></body></html>'
        )
        out, added = pf.inject_print_fit(html)
        self.assertTrue(added)
        self.assertNotIn("@media print", _styles(out))
        self.assertIn('<style data-note="a>b">', out)


if __name__ == "__main__":
    unittest.main()
