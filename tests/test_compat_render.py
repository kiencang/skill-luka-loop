"""Page rendering of the fallback engine (pdftoppm): size, geometry against PyMuPDF, caching and failures."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "scripts" / "luka"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

HAS_COMPAT_LIBS = all(importlib.util.find_spec(m) is not None for m in ("pypdf", "pdfplumber", "PIL"))
HAS_PDFTOPPM = shutil.which("pdftoppm") is not None
HAS_PYMUPDF = importlib.util.find_spec("pymupdf") is not None
SAMPLE = REPO_ROOT / "tests" / "fixtures" / "synthetic_urban_benchmark.pdf"

# A black box at a known place on a US-letter page; the variants move the visible window or rotate the page.
PAGE_W, PAGE_H = 612.0, 792.0
BOX = (100.0, 150.0, 300.0, 250.0)
CROPBOX = (50.0, 60.0, 562.0, 742.0)


def _ink_bbox(img) -> tuple[int, int, int, int] | None:
    """Bounding box of dark pixels."""
    return img.convert("L").point(lambda v: 255 if v < 128 else 0).getbbox()


def _make_pdf(path: Path, *, cropbox: tuple[float, float, float, float] | None = None, rotate: int = 0) -> None:
    import pymupdf

    doc = pymupdf.open()
    try:
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        page.draw_rect(pymupdf.Rect(*BOX), color=(0, 0, 0), fill=(0, 0, 0))
        if cropbox is not None:
            page.set_cropbox(pymupdf.Rect(*cropbox))
        if rotate:
            page.set_rotation(rotate)
        doc.save(str(path))
    finally:
        doc.close()


@unittest.skipUnless(HAS_COMPAT_LIBS and HAS_PDFTOPPM, "fallback stack (pypdf + pdfplumber + Pillow + pdftoppm) not installed")
class TestPdftoppmRender(unittest.TestCase):
    def setUp(self) -> None:
        import _pymupdf_compat as compat

        self.compat = compat
        self.doc = compat.open(str(SAMPLE))
        self.addCleanup(self.doc.close)

    def test_size_follows_the_requested_dpi(self) -> None:
        page = self.doc[0]
        for dpi in (72, 144, 200):
            with self.subTest(dpi=dpi):
                pix = page.get_pixmap(dpi=dpi)
                self.assertAlmostEqual(pix.width, page.rect.width * dpi / 72.0, delta=1.0)
                self.assertAlmostEqual(pix.height, page.rect.height * dpi / 72.0, delta=1.0)

    def test_matrix_zoom_matches_dpi(self) -> None:
        page = self.doc[0]
        by_matrix = page.get_pixmap(matrix=self.compat.Matrix(2, 2))
        by_dpi = page.get_pixmap(dpi=144)
        self.assertEqual((by_matrix.width, by_matrix.height), (by_dpi.width, by_dpi.height))

    def test_dpi_has_a_floor(self) -> None:
        pix = self.doc[0].get_pixmap(dpi=5)
        self.assertAlmostEqual(pix.width, self.doc[0].rect.width * 36 / 72.0, delta=1.0)

    def test_clip_returns_the_matching_region(self) -> None:
        page = self.doc[0]
        clip = self.compat.Rect(0, 0, page.rect.width / 2, page.rect.height / 4)
        pix = page.get_pixmap(dpi=144, clip=clip)
        self.assertAlmostEqual(pix.width, clip.width * 2, delta=2.0)
        self.assertAlmostEqual(pix.height, clip.height * 2, delta=2.0)

    def test_renders_are_cached_and_the_cache_is_bounded(self) -> None:
        real_run = subprocess.run
        with mock.patch.object(self.compat.subprocess, "run", side_effect=real_run) as run:
            first = self.doc._render_page_pil(0, 1.0)
            again = self.doc._render_page_pil(0, 1.0)
            self.assertIs(first, again)
            self.assertEqual(run.call_count, 1)
            for zoom in (1.5, 2.0, 2.5, 3.0):
                self.doc._render_page_pil(0, zoom)
            self.assertLessEqual(len(self.doc._render_cache), 4)
            self.assertNotIn((0, 72), self.doc._render_cache)  # the oldest entry was evicted

    def test_missing_pdftoppm_is_reported(self) -> None:
        with mock.patch.object(self.compat.shutil, "which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "pdftoppm not found"):
                self.doc._render_page_pil(0, 1.25)

    def test_pdftoppm_runs_with_a_timeout(self) -> None:
        real_run = subprocess.run
        with mock.patch.object(self.compat.subprocess, "run", side_effect=real_run) as run:
            self.doc._render_page_pil(0, 1.1)
        self.assertEqual(run.call_args.kwargs.get("timeout"), self.compat.PDFTOPPM_TIMEOUT_S)
        self.assertGreater(self.compat.PDFTOPPM_TIMEOUT_S, 0)

    def test_hanging_pdftoppm_is_stopped(self) -> None:
        with mock.patch.object(self.compat, "PDFTOPPM_TIMEOUT_S", 0.001):
            with self.assertRaisesRegex(RuntimeError, "did not finish rendering page 1"):
                self.doc._render_page_pil(0, 1.3)
        self.assertNotIn((0, 94), self.doc._render_cache)

    def test_failing_pdftoppm_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.pdf"
            shutil.copyfile(SAMPLE, bad)
            doc = self.compat.open(str(bad))
            try:
                bad.write_bytes(b"%PDF-1.4\nnot a pdf\n")
                with self.assertRaises(subprocess.CalledProcessError):
                    doc._render_page_pil(0, 1.0)
            finally:
                doc.close()

    def test_unclipped_render_clamps_dpi_to_pixel_ceiling(self) -> None:
        # Even if a caller requests a huge DPI without a clip, pdftoppm stays within PDFTOPPM_MAX_DIM / MAX_PIXELS.
        with (
            mock.patch.object(self.compat, "PDFTOPPM_MAX_DIM", 900),
            mock.patch.object(self.compat, "PDFTOPPM_MAX_PIXELS", 500_000),
        ):
            pix = self.doc[0].get_pixmap(dpi=1200)
        self.assertLessEqual(pix.width, 900)
        self.assertLessEqual(pix.height, 900)
        self.assertLessEqual(pix.width * pix.height, 500_000)

    def test_oversized_full_page_clip_uses_pdftoppm_crop_flags(self) -> None:
        # At 1200 DPI a US-Letter page is ~135 MP (> 25 MP ceiling), so a small clip must crop in pdftoppm directly.
        real_run = subprocess.run
        page = self.doc[0]
        clip = self.compat.Rect(50, 50, 150, 150)
        with mock.patch.object(self.compat.subprocess, "run", side_effect=real_run) as run:
            pix = page.get_pixmap(dpi=1200, clip=clip)
        self.assertEqual(run.call_count, 1)
        cmd = run.call_args.args[0]
        for flag in ("-x", "-y", "-W", "-H"):
            self.assertIn(flag, cmd)
        self.assertNotIn((0, 1200), self.doc._render_cache)
        self.assertAlmostEqual(pix.width, 100 * 1200 / 72.0, delta=2.0)
        self.assertAlmostEqual(pix.height, 100 * 1200 / 72.0, delta=2.0)


@unittest.skipUnless(
    HAS_COMPAT_LIBS and HAS_PDFTOPPM and HAS_PYMUPDF, "fallback stack, pdftoppm and PyMuPDF are all needed to compare renders"
)
class TestPdftoppmMatchesPyMuPDF(unittest.TestCase):
    """Figures are cropped from these renders, so pdftoppm must put ink where PyMuPDF does."""

    def _compare(self, **variant) -> None:
        import _pymupdf_compat as compat
        import pymupdf
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "box.pdf"
            _make_pdf(pdf, **variant)
            ref_doc = pymupdf.open(str(pdf))
            try:
                ref_page = ref_doc[0]
                ref = ref_page.get_pixmap(dpi=144)
                ref_img = Image.frombytes("RGB", (ref.width, ref.height), ref.samples)
                ref_rect = ref_page.rect
            finally:
                ref_doc.close()
            doc = compat.open(str(pdf))
            try:
                page = doc[0]
                self.assertAlmostEqual(page.rect.width, ref_rect.width, delta=0.5)
                self.assertAlmostEqual(page.rect.height, ref_rect.height, delta=0.5)
                pix = page.get_pixmap(dpi=144)
                img = Image.frombytes("RGB", (pix.width, pix.height), bytes(pix.samples_mv))
            finally:
                doc.close()
        self.assertAlmostEqual(img.width, ref_img.width, delta=1)
        self.assertAlmostEqual(img.height, ref_img.height, delta=1)
        got, want = _ink_bbox(img), _ink_bbox(ref_img)
        self.assertIsNotNone(want)
        self.assertIsNotNone(got)
        for g, w in zip(got, want, strict=True):
            self.assertLessEqual(abs(g - w), 2, f"pdftoppm ink {got} vs PyMuPDF {want}")

    def test_plain_page(self) -> None:
        self._compare()

    def test_page_with_offset_cropbox(self) -> None:
        self._compare(cropbox=CROPBOX)

    def test_rotated_page(self) -> None:
        self._compare(rotate=90)

    def _compare_clip(
        self,
        *,
        width: float = PAGE_W,
        height: float = PAGE_H,
        box: tuple[float, float, float, float] = BOX,
        clip_coords: tuple[float, float, float, float],
        dpi: int,
        cropbox: tuple[float, float, float, float] | None = None,
        rotate: int = 0,
    ) -> None:
        import _pymupdf_compat as compat
        import pymupdf
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "clip.pdf"
            src = pymupdf.open()
            try:
                pg = src.new_page(width=width, height=height)
                pg.draw_rect(pymupdf.Rect(*box), color=(0, 0, 0), fill=(0, 0, 0))
                if cropbox is not None:
                    pg.set_cropbox(pymupdf.Rect(*cropbox))
                if rotate:
                    pg.set_rotation(rotate)
                src.save(str(pdf))
            finally:
                src.close()

            with pymupdf.open(str(pdf)) as ref_doc:
                ref_clip = pymupdf.Rect(*clip_coords) & ref_doc[0].rect
                ref = ref_doc[0].get_pixmap(clip=ref_clip, dpi=dpi)
                ref_img = Image.frombytes("RGB", (ref.width, ref.height), ref.samples)
            doc = compat.open(str(pdf))
            try:
                c_clip = compat.Rect(*clip_coords) & doc[0].rect
                pix = doc[0].get_pixmap(clip=c_clip, dpi=dpi)
                img = Image.frombytes("RGB", (pix.width, pix.height), bytes(pix.samples_mv))
            finally:
                doc.close()

        self.assertLessEqual(img.width, compat.PDFTOPPM_MAX_DIM)
        self.assertLessEqual(img.height, compat.PDFTOPPM_MAX_DIM)
        self.assertLessEqual(img.width * img.height, compat.PDFTOPPM_MAX_PIXELS)
        got, want = _ink_bbox(img), _ink_bbox(ref_img)
        self.assertIsNotNone(want)
        self.assertIsNotNone(got)
        for g, w in zip(got, want, strict=True):
            self.assertLessEqual(abs(g - w), 2, f"pdftoppm clip ink {got} vs PyMuPDF {want}")

    def test_large_poster_clip_matches_pymupdf_without_full_render(self) -> None:
        # 14400x14400 pt at 180 DPI would be 1.3 gigapixels unclipped; clipping in pdftoppm renders ~1.25 MP.
        self._compare_clip(
            width=14400.0,
            height=14400.0,
            box=(1000.0, 1000.0, 1400.0, 1300.0),
            clip_coords=(950.0, 950.0, 1450.0, 1350.0),
            dpi=180,
        )

    def test_high_dpi_clip_on_cropbox_and_rotated_pages_matches_pymupdf(self) -> None:
        # 600 DPI on Letter exceeds 25 MP unclipped, forcing the pdftoppm -x/-y/-W/-H path on both variants.
        self._compare_clip(
            box=(100.0, 150.0, 220.0, 230.0),
            clip_coords=(30.0, 70.0, 190.0, 190.0),
            dpi=600,
            cropbox=CROPBOX,
        )
        self._compare_clip(
            box=(100.0, 150.0, 220.0, 230.0),
            clip_coords=(480.0, 80.0, 700.0, 250.0),
            dpi=600,
            rotate=90,
        )


if __name__ == "__main__":
    unittest.main()
