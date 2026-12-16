"""Fallback engine against PyMuPDF on the same synthetic page: path operators, clips, crop box, clipped text.

Each test builds a small PDF with PyMuPDF, reads it with both engines and compares what the figure detector uses
(drawing type, bbox, colours, path items, clip rectangles, visible words). Where the fallback engine deliberately
differs from PyMuPDF the test says so and checks the fallback's own rule.
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "scripts" / "luka"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

HAS_COMPAT_LIBS = all(importlib.util.find_spec(m) is not None for m in ("pypdf", "pdfplumber", "PIL"))
HAS_PYMUPDF = importlib.util.find_spec("pymupdf") is not None

# Stroke red, fill blue, then one path per painting operator, each in its own spot of a 400 x 400 page.
PATH_OPERATORS = (
    b"1 0 0 RG 0 0 1 rg 2 w "
    b"20 380 m 40 400 60 360 v S "  # v: first control point = current point
    b"100 380 m 140 400 160 360 y S "  # y: second control point = end point
    b"200 380 m 240 380 l 240 340 l s "  # s: close and stroke
    b"20 300 m 60 300 l 60 260 l 20 260 l F "  # F: old fill
    b"100 300 m 140 300 l 140 260 l f* "  # f*: even-odd fill
    b"200 300 m 240 300 l 240 260 l B "  # B: fill and stroke
    b"280 300 m 320 300 l 320 260 l B* "  # B*: even-odd fill and stroke
    b"20 200 m 60 200 l 60 160 l b "  # b: close, fill and stroke
    b"100 200 m 140 200 l 140 160 l b* "  # b*: close, even-odd fill and stroke
)


def _round(seq, nd: int = 0) -> tuple:
    return tuple(round(float(v), nd) for v in seq)


def _summary(drawings: list[dict]) -> list[tuple]:
    """What the detector reads from a drawing, rounded so float noise between engines does not matter."""
    return sorted(
        (
            d["type"],
            _round(d["rect"]),
            _round(d["color"], 2) if d.get("color") else None,
            _round(d["fill"], 2) if d.get("fill") else None,
            tuple(item[0] for item in d["items"]),
        )
        for d in drawings
    )


@unittest.skipUnless(HAS_COMPAT_LIBS and HAS_PYMUPDF, "fallback libraries and PyMuPDF (to build the PDF) are needed")
class TestDrawingsMatchPyMuPDF(unittest.TestCase):
    def _pdf(
        self,
        content: bytes,
        setup: Callable | None = None,
        cropbox: tuple[float, float, float, float] | None = None,
    ) -> Path:
        import pymupdf

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "page.pdf"
        doc = pymupdf.open()
        try:
            page = doc.new_page(width=400, height=400)
            if setup is not None:
                setup(doc, page)
            xref = doc.get_new_xref()
            doc.update_object(xref, "<< >>")
            doc.update_stream(xref, content)
            page.set_contents(xref)
            if cropbox is not None:
                page.set_cropbox(pymupdf.Rect(*cropbox))
            doc.save(str(path))
        finally:
            doc.close()
        return path

    def _both(self, path: Path, *, extended: bool = False) -> tuple[list[dict], list[dict]]:
        import _pymupdf_compat as compat
        import pymupdf

        with pymupdf.open(str(path)) as doc:
            ref = doc[0].get_drawings(extended=extended)
        cdoc = compat.open(str(path))
        self.addCleanup(cdoc.close)
        return ref, cdoc[0].get_drawings(extended=extended)

    def test_every_path_painting_operator_matches(self) -> None:
        ref, got = self._both(self._pdf(PATH_OPERATORS))
        self.assertEqual(len(ref), 9)
        self.assertEqual(_summary(got), _summary(ref))

    def test_v_and_y_curves_get_the_same_control_points(self) -> None:
        ref, got = self._both(self._pdf(PATH_OPERATORS))

        def curves(drawings: list[dict]) -> list[tuple]:
            return sorted(
                tuple(_round((p.x, p.y), 1) for p in item[1:])
                for d in drawings
                for item in d["items"]
                if item[0] == "c"
            )

        self.assertEqual(len(curves(ref)), 2)
        self.assertEqual(curves(got), curves(ref))

    def test_form_xobject_bbox_clips_its_drawings(self) -> None:
        def setup(doc, page) -> None:
            # The form draws a 100 x 100 square and a diagonal, but its /BBox shows only the lower-left 50 x 50.
            form = doc.get_new_xref()
            doc.update_object(
                form,
                "<< /Type /XObject /Subtype /Form /BBox [0 0 50 50] /Matrix [1 0 0 1 100 100] /Resources << >> >>",
            )
            doc.update_stream(form, b"0 1 0 rg 0 0 100 100 re f 0 0 1 RG 10 10 m 90 90 l S")
            doc.xref_set_key(page.xref, "Resources", f"<< /XObject << /Fm0 {form} 0 R >> >>")

        ref, got = self._both(self._pdf(b"q /Fm0 Do Q 1 0 0 rg 300 300 40 40 re f", setup), extended=True)

        def clips(drawings: list[dict]) -> list[tuple]:
            return [_round(d["scissor"]) for d in drawings if d["type"] == "clip"]

        self.assertEqual(clips(ref), [(100.0, 250.0, 150.0, 300.0)])
        self.assertEqual(clips(got), clips(ref))
        self.assertEqual(_summary([d for d in got if d["type"] != "clip"]), _summary([d for d in ref if d["type"] != "clip"]))
        # Nesting is what the detector reads (text._clipped_drawings): the form's paths sit below the clip, the page's
        # own square after it does not. The fallback numbers levels one deeper than PyMuPDF; only the order counts.
        levels = [(d["type"], d["level"]) for d in got]
        clip_level = levels[0][1]
        self.assertEqual(levels[0][0], "clip")
        self.assertTrue(all(lvl > clip_level for _, lvl in levels[1:3]), levels)
        self.assertEqual(levels[3][1], 0, levels)

    def test_crop_box_shifts_drawings_like_pymupdf(self) -> None:
        content = b"1 0 0 rg 20 20 30 30 re f 0 0 1 rg 250 250 40 40 re f 0 1 0 rg 190 100 40 40 re f"
        ref, got = self._both(self._pdf(content, cropbox=(100, 100, 300, 300)))
        # PyMuPDF also lists the red square, which lies wholly outside the crop box (negative x); the fallback
        # leaves out drawings that do not touch the visible page. Everything on the page matches.
        on_page = [d for d in ref if d["rect"].x1 > 0 and d["rect"].y1 > 0]
        self.assertEqual(len(ref), 3)
        self.assertEqual(len(on_page), 2)
        self.assertEqual(_summary(got), _summary(on_page))

    def test_shading_is_limited_by_its_bbox(self) -> None:
        import _pymupdf_compat as compat

        def setup(doc, page) -> None:
            fn = doc.get_new_xref()
            doc.update_object(fn, "<< /FunctionType 2 /Domain [0 1] /C0 [1 1 1] /C1 [0 0 1] /N 1 >>")
            sh = doc.get_new_xref()
            doc.update_object(
                sh,
                f"<< /ShadingType 2 /ColorSpace /DeviceRGB /Coords [0 0 400 0] /Function {fn} 0 R "
                "/BBox [50 60 150 160] >>",
            )
            doc.xref_set_key(page.xref, "Resources", f"<< /Shading << /Sh0 {sh} 0 R >> >>")

        # No clip: the shading would cover the page, but its /BBox (PDF y 60..160 = top-down y 240..340) limits it.
        cdoc = compat.open(str(self._pdf(b"/Sh0 sh", setup)))
        self.addCleanup(cdoc.close)
        shadings = [_round(i["bbox"]) for i in cdoc[0].get_image_info() if i.get("xref") == 0]
        self.assertEqual(shadings, [(50.0, 240.0, 150.0, 340.0)])

    def test_pdfplumber_route_when_the_clip_walk_is_unavailable(self) -> None:
        import _pymupdf_compat as compat
        import pymupdf

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "shapes.pdf"
        doc = pymupdf.open()
        try:
            page = doc.new_page(width=400, height=400)
            page.draw_rect(pymupdf.Rect(20, 20, 80, 60), color=(1, 0, 0), fill=(0, 0, 1), width=2)
            page.draw_rect(pymupdf.Rect(300, 20, 350, 60), color=None, fill=(0.5, 0.5, 0.5))
            page.draw_line((100, 100), (200, 150), color=(0, 1, 0), width=1.5)
            doc.save(str(path))
        finally:
            doc.close()
        with pymupdf.open(str(path)) as ref_doc:
            ref = ref_doc[0].get_drawings()
        cdoc = compat.open(str(path))
        self.addCleanup(cdoc.close)
        with mock.patch.object(compat, "_extract_drawings_with_clips", return_value=None):
            got = cdoc[0].get_drawings()

        def kinds(drawings: list[dict]) -> list[tuple]:
            # pdfplumber reports a drawn rectangle as a closed polyline, so compare everything but the item kinds.
            return [s[:4] for s in _summary(drawings)]

        self.assertEqual(kinds(got), kinds(ref))


@unittest.skipUnless(HAS_COMPAT_LIBS and HAS_PYMUPDF, "fallback libraries and PyMuPDF (to build the PDF) are needed")
class TestTextMatchesPyMuPDF(unittest.TestCase):
    def _page_pair(self, build: Callable) -> tuple:
        import _pymupdf_compat as compat
        import pymupdf

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "text.pdf"
        doc = pymupdf.open()
        try:
            build(doc, doc.new_page(width=400, height=400))
            doc.save(str(path))
        finally:
            doc.close()
        ref_doc = pymupdf.open(str(path))
        self.addCleanup(ref_doc.close)
        cdoc = compat.open(str(path))
        self.addCleanup(cdoc.close)
        return ref_doc[0], cdoc[0]

    @staticmethod
    def _font_name(doc, page) -> str:
        page.insert_text((10, 10), "x", fontsize=1)  # registers a font on the page; the tests below reuse it
        return page.get_fonts()[0][4]

    def test_diagonal_text_forms_one_line_with_its_direction(self) -> None:
        import pymupdf

        def build(doc, page) -> None:
            page.insert_text(
                (100, 300), "Diagonal axis title", fontsize=11,
                morph=(pymupdf.Point(100, 300), pymupdf.Matrix(45)),
            )
            page.insert_text((60, 60), "Body text line here.", fontsize=10)

        ref, got = self._page_pair(build)

        def lines(page) -> list[tuple]:
            return sorted(
                ("".join(s["text"] for s in ln["spans"]), _round(ln["dir"], 2))
                for b in page.get_text("dict")["blocks"]
                if b["type"] == 0
                for ln in b["lines"]
            )

        self.assertEqual(lines(ref), [("Body text line here.", (1.0, 0.0)), ("Diagonal axis title", (0.71, -0.71))])
        self.assertEqual(lines(got), lines(ref))

    def test_text_outside_a_clip_path_is_dropped(self) -> None:
        def build(doc, page) -> None:
            font = self._font_name(doc, page)
            content = doc.get_new_xref()
            doc.update_object(content, "<< >>")
            doc.update_stream(
                content,
                f"q 50 150 100 50 re W n BT /{font} 12 Tf 60 170 Td (Seen) Tj 150 0 Td (Hidden) Tj ET Q".encode(),
            )
            page.set_contents(content)

        ref, got = self._page_pair(build)
        self.assertEqual([w[4] for w in ref.get_text("words")], ["Seen"])
        self.assertEqual([w[4] for w in got.get_text("words")], ["Seen"])

    def test_text_outside_a_form_bbox_is_dropped(self) -> None:
        def build(doc, page) -> None:
            page.insert_text((10, 10), "x", fontsize=1)
            font_xref = page.get_fonts()[0][0]
            form = doc.get_new_xref()
            doc.update_object(
                form,
                f"<< /Type /XObject /Subtype /Form /BBox [0 0 60 40] /Resources << /Font << /F1 {font_xref} 0 R >> >> >>",
            )
            doc.update_stream(form, b"BT /F1 12 Tf 5 15 Td (Inside) Tj 120 0 Td (Outside) Tj ET")
            kind, value = doc.xref_get_key(page.xref, "Resources")
            res_xref = int(value.split()[0]) if kind == "xref" else page.xref
            doc.xref_set_key(res_xref, "XObject", f"<< /Fm0 {form} 0 R >>")
            content = doc.get_new_xref()
            doc.update_object(content, "<< >>")
            doc.update_stream(content, b"q 1 0 0 1 100 200 cm /Fm0 Do Q")
            page.set_contents(content)

        ref, got = self._page_pair(build)
        self.assertEqual([w[4] for w in ref.get_text("words")], ["Inside"])
        self.assertEqual([w[4] for w in got.get_text("words")], ["Inside"])


if __name__ == "__main__":
    unittest.main()
