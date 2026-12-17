"""Fallback engine on book pages: palette images, shadings, text rows and paragraphs."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "scripts" / "luka"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

HAS_COMPAT_LIBS = all(
    importlib.util.find_spec(m) is not None for m in ("pypdf", "pdfplumber", "PIL")
)
HAS_PYMUPDF = importlib.util.find_spec("pymupdf") is not None


@unittest.skipUnless(HAS_COMPAT_LIBS, "fallback libraries are needed")
class TestRawImage(unittest.TestCase):
    def test_indexed_palette(self) -> None:
        import _pymupdf_compat as compat
        from pypdf.generic import (
            ArrayObject,
            ByteStringObject,
            NameObject,
            NumberObject,
        )

        cs = ArrayObject(
            [
                NameObject("/Indexed"),
                NameObject("/DeviceRGB"),
                NumberObject(1),
                ByteStringObject(b"\xff\x00\x00\x00\x00\xff"),
            ]
        )
        obj = {"/BitsPerComponent": 8, "/ColorSpace": cs}
        img = compat._raw_pdf_image(obj, bytes([0, 1, 1, 0]), 2, 2).convert("RGB")
        self.assertEqual(img.getpixel((0, 0)), (255, 0, 0))
        self.assertEqual(img.getpixel((1, 0)), (0, 0, 255))
        self.assertEqual(img.getpixel((0, 1)), (0, 0, 255))

    def test_one_bit_gray_and_size_mismatch(self) -> None:
        import _pymupdf_compat as compat

        obj = {"/BitsPerComponent": 1, "/ColorSpace": "/DeviceGray"}
        img = compat._raw_pdf_image(obj, bytes([0b10000000, 0b01000000]), 2, 2).convert(
            "L"
        )
        self.assertEqual(
            [img.getpixel((x, y)) for y in range(2) for x in range(2)], [255, 0, 0, 255]
        )
        with self.assertRaises(ValueError):
            compat._raw_pdf_image(
                {"/BitsPerComponent": 8, "/ColorSpace": "/DeviceRGB"}, b"\x00" * 5, 2, 2
            )

    def test_indexed_palette_rejects_huge_hival(self) -> None:
        import _pymupdf_compat as compat
        from pypdf.generic import ArrayObject, ByteStringObject, NameObject, NumberObject

        cs = ArrayObject(
            [NameObject("/Indexed"), NameObject("/DeviceRGB"), NumberObject(999999), ByteStringObject(b"\x00\x00\x00")]
        )
        with self.assertRaisesRegex(ValueError, "hival"):
            compat._raw_pdf_image({"/BitsPerComponent": 8, "/ColorSpace": cs}, bytes([0, 0, 0, 0]), 2, 2)

    def test_pixmap_file_rejects_oversized_strip_bomb_before_decode(self) -> None:
        import _pymupdf_compat as compat

        # Tiny PPM header (format not peeked by image_ops._peek_image_dimensions) claiming 500000x100 (50 MP, >16000px edge).
        with tempfile.TemporaryDirectory() as tmp:
            ppm = Path(tmp) / "strip_bomb.ppm"
            ppm.write_bytes(b"P6\n500000 100\n255\n")
            with self.assertRaisesRegex(ValueError, "decompression-bomb / oversized image"):
                compat.Pixmap(str(ppm))


@unittest.skipUnless(HAS_COMPAT_LIBS, "fallback libraries are needed")
class TestRows(unittest.TestCase):
    def test_rows_do_not_chain(self) -> None:
        import _pymupdf_compat as compat

        def w(x0: float, top: float, h: float = 10.0) -> dict:
            return {"x0": x0, "x1": x0 + 20, "top": top, "bottom": top + h, "text": "w"}

        # Each word overlaps the one before by half its height: a row that grew with its words would chain all three.
        rows = compat._rows_of([w(50, 10), w(30, 5), w(100, 0)])
        self.assertEqual([[x["x0"] for x in ws] for _, ws in rows], [[30, 100], [50]])
        self.assertEqual(rows[0][0], (30, 0, 120, 15))


@unittest.skipUnless(
    HAS_COMPAT_LIBS and HAS_PYMUPDF,
    "fallback libraries and PyMuPDF (to build the PDF) are needed",
)
class TestPages(unittest.TestCase):
    def _open(self, build) -> tuple:
        import _pymupdf_compat as compat
        import pymupdf

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        pdf = Path(tmp.name) / "page.pdf"
        doc = pymupdf.open()
        try:
            build(doc, doc.new_page(width=612, height=792))
            doc.save(str(pdf))
        finally:
            doc.close()
        cdoc = compat.open(str(pdf))
        self.addCleanup(cdoc.close)
        return cdoc[0], pdf

    def test_indented_paragraph_starts_a_block(self) -> None:
        def build(doc, page) -> None:
            # Justified text in Courier (6 pt a character): every line ends at x 366, the indented one starts 30 pt in.
            lines = (
                "First paragraph, line one of the body text here..",
                "and its second line, also running the full width.",
                "The paragraph ends on this full line of text too.",
                "Second paragraph starts indented by three...",
                "with its second line flush left, under the first.",
            )
            for i, text in enumerate(lines):
                x = 72 + 6 * (49 - len(text)) if i == 3 else 72
                page.insert_text((x, 100 + 12 * i), text, fontsize=10, fontname="cour")

        page, _ = self._open(build)
        blocks = [b for b in page.get_text("dict")["blocks"] if b["type"] == 0]
        firsts = ["".join(s["text"] for s in b["lines"][0]["spans"]) for b in blocks]
        self.assertEqual(len(blocks), 2, firsts)
        self.assertTrue(firsts[1].startswith("Second"), firsts)

    def test_shading_is_reported_as_an_image(self) -> None:
        def build(doc, page) -> None:
            fn = doc.get_new_xref()
            doc.update_object(
                fn, "<< /FunctionType 2 /Domain [0 1] /C0 [1 1 1] /C1 [0 0 1] /N 1 >>"
            )
            sh = doc.get_new_xref()
            doc.update_object(
                sh,
                f"<< /ShadingType 2 /ColorSpace /DeviceRGB /Coords [0 0 1 0] /Function {fn} 0 R >>",
            )
            doc.xref_set_key(
                page.xref, "Resources", f"<< /Shading << /Sh0 {sh} 0 R >> >>"
            )
            # Paint the shading inside a clip of x 100..300, y 400..500 in PDF space (top-down y 292..392).
            content = doc.get_new_xref()
            doc.update_object(content, "<< >>")
            doc.update_stream(content, b"q 100 400 200 100 re W n /Sh0 sh Q")
            page.set_contents(content)

        page, _ = self._open(build)
        shadings = [i for i in page.get_image_info() if i.get("xref") == 0]
        self.assertEqual(len(shadings), 1)
        x0, y0, x1, y1 = shadings[0]["bbox"]
        for got, want in zip((x0, y0, x1, y1), (100, 292, 300, 392)):
            self.assertAlmostEqual(got, want, delta=1)

    def test_owner_password_only_pdf_is_accepted_like_pymupdf(self) -> None:
        import _pymupdf_compat as compat
        import pymupdf

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        for label, algo in (("aes256", pymupdf.PDF_ENCRYPT_AES_256), ("rc4", pymupdf.PDF_ENCRYPT_RC4_128)):
            with self.subTest(encryption=label):
                pdf = Path(tmp.name) / f"owner_{label}.pdf"
                src = pymupdf.open()
                try:
                    src.new_page(width=612, height=792).insert_text((72, 72), f"Owner paper {label}")
                    src.save(
                        str(pdf),
                        encryption=algo,
                        user_pw="",
                        owner_pw="publisher-secret",
                        permissions=0,
                    )
                finally:
                    src.close()

                with pymupdf.open(str(pdf)) as ref:
                    self.assertFalse(ref.needs_pass)

                cdoc = compat.open(str(pdf))
                self.addCleanup(cdoc.close)
                self.assertFalse(cdoc.needs_pass)
                self.assertEqual(len(cdoc), 1)
                self.assertIn(f"Owner paper {label}", cdoc[0].get_text())

                out_pdf = Path(tmp.name) / f"split_{label}.pdf"
                sub = compat.open()
                try:
                    sub.insert_pdf(cdoc, from_page=0, to_page=0)
                    sub.save(out_pdf)
                finally:
                    sub.close()
                with pymupdf.open(str(out_pdf)) as check:
                    self.assertEqual(len(check), 1)
                    self.assertIn(f"Owner paper {label}", check[0].get_text())

    def test_user_password_pdf_still_reports_needs_pass(self) -> None:
        import _pymupdf_compat as compat
        import pymupdf

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        pdf = Path(tmp.name) / "locked.pdf"
        src = pymupdf.open()
        try:
            src.new_page(width=612, height=792).insert_text((72, 72), "Secret")
            src.save(
                str(pdf),
                encryption=pymupdf.PDF_ENCRYPT_AES_256,
                user_pw="open-secret",
                owner_pw="owner-secret",
            )
        finally:
            src.close()

        with pymupdf.open(str(pdf)) as ref:
            self.assertTrue(ref.needs_pass)

        cdoc = compat.open(str(pdf))
        self.addCleanup(cdoc.close)
        self.assertTrue(cdoc.needs_pass)

    def test_decrypt_error_falls_back_to_needs_pass(self) -> None:
        import _pymupdf_compat as compat
        import pypdf

        fake_reader = mock.MagicMock(is_encrypted=True)
        fake_reader.decrypt.side_effect = RuntimeError("unsupported cipher")
        with mock.patch.object(pypdf, "PdfReader", return_value=fake_reader):
            cdoc = compat.open("dummy.pdf")
        self.assertTrue(cdoc.needs_pass)

    def test_close_releases_reader_writer_and_all_caches_idempotently(self) -> None:
        import _pymupdf_compat as compat
        from PIL import Image

        page, _pdf = self._open(lambda _doc, p: p.insert_text((72, 72), "Cleanup check"))
        cdoc = page.parent
        reader = cdoc._reader
        self.assertIsNotNone(reader)
        stream = reader.stream
        self.assertFalse(stream.closed)

        # Populate caches that close() must clear.
        _ = page.get_text()
        cdoc._pdfimages_cache[0] = {5: Image.new("RGB", (2, 2))}
        cdoc._xref_page[5] = 0
        cdoc._page_labels_cache = ["1"]
        cdoc._toc_to_write.append([1, "Ch1", 1])

        cdoc.close()
        self.assertTrue(stream.closed)
        self.assertIsNone(cdoc._reader)
        self.assertIsNone(cdoc._plumber)
        self.assertEqual(cdoc._render_cache, {})
        self.assertEqual(cdoc._pages_cache, {})
        self.assertEqual(cdoc._pdfimages_cache, {})
        self.assertEqual(cdoc._xref_page, {})
        self.assertIsNone(cdoc._page_labels_cache)
        self.assertEqual(cdoc._toc_to_write, [])
        # Calling close() a second time is safe.
        cdoc.close()

        wdoc = compat.open()
        self.assertIsNotNone(wdoc._writer)
        wdoc.close()
        self.assertIsNone(wdoc._writer)
        wdoc.close()


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(
    HAS_COMPAT_LIBS and HAS_PYMUPDF,
    "fallback libraries and PyMuPDF (to build the PDF) are needed",
)
class TestInsertPdfCopiesOnlyThePart(unittest.TestCase):
    """Copying pages must not drag in pages that a link points to (a book split once grew 7x this way)."""

    def _book(self, path: Path) -> None:
        import pymupdf

        doc = pymupdf.open()
        for n in range(1, 11):
            doc.new_page().insert_text((72, 72), f"Page {n}")
        doc[9].insert_image(pymupdf.Rect(72, 100, 300, 328), pixmap=pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 64, 64), 0))
        doc[0].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(72, 60, 200, 80), "page": 9})
        doc[1].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(72, 60, 200, 80), "page": 2})
        doc.save(str(path))
        doc.close()

    def _copy(self, src: Path, out: Path, *, links: bool) -> None:
        import _pymupdf_compat as compat

        with compat.open(src) as doc:
            part = compat.open()
            part.insert_pdf(doc, from_page=0, to_page=3, links=links, annots=links)
            part.save(str(out))
            part.close()

    def _summary(self, path: Path) -> tuple[int, list[str], list[list[int]]]:
        import pymupdf

        with pymupdf.open(path) as doc:
            subtypes = [doc.xref_get_key(x, "Subtype")[1] for x in range(1, doc.xref_length())]
            links = [[link["page"] for link in page.get_links()] for page in doc]
            return len(doc), subtypes, links

    def test_links_inside_the_part_are_kept_and_the_rest_is_left_behind(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src, out = Path(td) / "book.pdf", Path(td) / "part.pdf"
            self._book(src)
            self._copy(src, out, links=True)
            pages, subtypes, links = self._summary(out)
            self.assertEqual(pages, 4)
            self.assertNotIn("/Image", subtypes)
            self.assertEqual(links, [[], [2], [], []])

    def test_without_links_only_the_page_content_is_copied(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src, out = Path(td) / "book.pdf", Path(td) / "part.pdf"
            self._book(src)
            self._copy(src, out, links=False)
            pages, subtypes, links = self._summary(out)
            self.assertEqual(pages, 4)
            self.assertNotIn("/Image", subtypes)
            self.assertEqual(links, [[], [], [], []])
