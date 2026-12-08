"""Fallback engine: pdfimages never decodes a page holding an image larger than the PyMuPDF path would decode."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "scripts" / "luka"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

HAS_COMPAT_LIBS = all(importlib.util.find_spec(m) is not None for m in ("pypdf", "pdfplumber", "PIL"))

_LIST_HEADER = (
    "page   num  type   width height color comp bpc  enc interp  object ID x-ppi y-ppi size ratio\n"
    "--------------------------------------------------------------------------------------------\n"
)
_SMALL_JBIG2 = "   1     0 image     100    80  gray    1   1  jbig2  no        12  0   300   300  1.2K 1.2%\n"


@unittest.skipUnless(HAS_COMPAT_LIBS, "fallback libraries are needed")
class TestPdfimagesSizeCeiling(unittest.TestCase):
    def _run_page(self, listing: str) -> tuple[dict, list[list[str]]]:
        """Run `_pdfimages_page` with pdfimages faked: `-list` prints `listing`, the export writes 100x80 PNGs."""
        import _pymupdf_compat as compat
        from PIL import Image

        calls: list[list[str]] = []

        def fake_run(args, **kwargs):
            calls.append(list(args))
            if "-list" in args:
                return subprocess.CompletedProcess(args, 0, stdout=listing, stderr="")
            prefix = args[-1]
            Image.new("L", (100, 80), 255).save(f"{prefix}-000.png")
            return subprocess.CompletedProcess(args, 0, stdout=b"", stderr=b"")

        doc = compat.Document()
        doc._path = Path("book.pdf")
        with mock.patch.object(compat.subprocess, "run", side_effect=fake_run):
            out = doc._pdfimages_page("pdfimages", 1)
        return out, calls

    def test_small_images_are_exported(self) -> None:
        out, calls = self._run_page(_LIST_HEADER + _SMALL_JBIG2)
        self.assertEqual(len(calls), 2)
        self.assertIn("-png", calls[1])
        self.assertEqual(sorted(out), [12])
        self.assertEqual(out[12].size, (100, 80))

    def test_oversized_image_on_page_blocks_export(self) -> None:
        # The oversized image is not the one asked for, but the export would decode it as well.
        huge = "   1     1 image  100000 100000  gray    1   1  jbig2  no        13  0   300   300  4.1K 0.0%\n"
        huge_mask = "   1     1 smask   9000  9000  gray    1   8  image  no        14  0   300   300  2.0K 0.0%\n"
        unreadable = "   1     1 image       ?    80  gray    1   1  jbig2  no        13  0   300   300  1.0K 1.0%\n"
        for label, extra in (("huge image", huge), ("huge soft mask", huge_mask), ("unreadable size", unreadable)):
            with self.subTest(case=label):
                out, calls = self._run_page(_LIST_HEADER + _SMALL_JBIG2 + extra)
                self.assertEqual(out, {})
                self.assertEqual(len(calls), 1, "only `pdfimages -list` may run")

    def test_ceiling_matches_the_pymupdf_path(self) -> None:
        import _pymupdf_compat as compat
        from figure_detector.model import DetectorConfig

        self.assertEqual(compat.PDFIMAGES_MAX_PIXELS, DetectorConfig().raster_trim_max_pixels)
        at_limit = f"   1     1 image    7500  {compat.PDFIMAGES_MAX_PIXELS // 7500}  gray    1   1  jbig2  no        13  0\n"
        out, calls = self._run_page(_LIST_HEADER + _SMALL_JBIG2 + at_limit)
        self.assertEqual(len(calls), 2, "an image exactly at the ceiling is still decoded")


if __name__ == "__main__":
    unittest.main()
