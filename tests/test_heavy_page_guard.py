"""Unit tests of the fallback engine's heavy-page guard (no PDF rendering, so no pdftoppm needed)."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "scripts" / "luka"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from figure_detector.model import DEFAULT_CONFIG, DetectorConfig, heavy_page_content_bytes, heavy_page_warning  # noqa: E402

FIXTURES = REPO_ROOT / "tests" / "fixtures"
HAS_COMPAT_LIBS = all(importlib.util.find_spec(m) is not None for m in ("pypdf", "pdfplumber", "PIL"))


class _FakePage:
    def __init__(self, size: int) -> None:
        self.size = size

    def content_stream_bytes(self) -> int:
        return self.size


class TestHeavyPageRule(unittest.TestCase):
    def test_threshold(self) -> None:
        limit = DEFAULT_CONFIG.max_compat_content_bytes
        self.assertEqual(limit, 2_000_000)
        self.assertEqual(heavy_page_content_bytes(_FakePage(limit)), 0)
        self.assertEqual(heavy_page_content_bytes(_FakePage(limit + 1)), limit + 1)

    def test_disabled_and_pymupdf_pages_are_never_heavy(self) -> None:
        self.assertEqual(heavy_page_content_bytes(_FakePage(10**9), DetectorConfig(max_compat_content_bytes=0)), 0)
        self.assertEqual(heavy_page_content_bytes(object()), 0)  # PyMuPDF pages have no content_stream_bytes

    def test_warning_names_the_page_and_the_manifest_field(self) -> None:
        msg = heavy_page_warning(7, 11_338_845)
        self.assertIn("Page 7", msg)
        self.assertIn("11.3 MB", msg)
        self.assertIn("manual_crop_pages", msg)


@unittest.skipUnless(HAS_COMPAT_LIBS, "fallback libraries (pypdf + pdfplumber + Pillow) not installed")
class TestCompatContentSize(unittest.TestCase):
    def test_compat_page_measures_decompressed_content(self) -> None:
        import _pymupdf_compat as compat

        doc = compat.open(str(REPO_ROOT / "tests" / "heavy" / "dense_scatter.pdf"))
        try:
            size = doc[0].content_stream_bytes()
            self.assertGreater(heavy_page_content_bytes(doc[0]), 0)
        finally:
            doc.close()
        self.assertGreater(size, DEFAULT_CONFIG.max_compat_content_bytes)

    @unittest.skipUnless(importlib.util.find_spec("pymupdf") is not None, "PyMuPDF needed to build the fixture")
    def test_content_wrapped_in_form_xobject_is_counted(self) -> None:
        import tempfile

        import _pymupdf_compat as compat
        import pymupdf

        with tempfile.TemporaryDirectory() as tmp:
            wrapped = Path(tmp) / "wrapped.pdf"
            src = pymupdf.open(str(REPO_ROOT / "tests" / "heavy" / "dense_scatter.pdf"))
            out = pymupdf.open()
            try:
                page = out.new_page(width=src[0].rect.width, height=src[0].rect.height)
                page.show_pdf_page(page.rect, src, 0)  # the whole page becomes one Form XObject
                out.save(str(wrapped), deflate=True)
            finally:
                out.close()
                src.close()
            doc = compat.open(str(wrapped))
            try:
                self.assertGreater(heavy_page_content_bytes(doc[0]), 0)
            finally:
                doc.close()

    def test_light_page_is_not_heavy(self) -> None:
        import _pymupdf_compat as compat

        doc = compat.open(str(FIXTURES / "synthetic_urban_benchmark.pdf"))
        try:
            self.assertTrue(all(heavy_page_content_bytes(p) == 0 for p in doc))
        finally:
            doc.close()


if __name__ == "__main__":
    unittest.main()
