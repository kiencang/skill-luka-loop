"""Shared synthetic PDF builders and temporary workspace base class for `book_splitter` tests."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "scripts" / "luka"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import pymupdf  # noqa: E402

import book_splitter as bs  # noqa: E402

__all__ = [
    "BookSplitterTestBase",
    "REPO_ROOT",
    "SRC_DIR",
    "_add_text_page",
    "_make_chapter_numbered_book",
    "_make_long_chapter_book",
    "_make_scanned_pdf",
    "_make_tier0_book",
    "_make_tier1_book",
    "bs",
    "pymupdf",
]


def _add_text_page(
    doc: pymupdf.Document,
    *,
    header: str = "",
    footer: str = "",
    heading: str = "",
    subheading: str = "",
    body: str = "",
    heading_size: float = 18.0,
    body_size: float = 10.5,
) -> None:
    page = doc.new_page(width=595, height=842)
    if header:
        page.insert_text((50, 42), header, fontsize=9.0, fontname="helv")
    y = 110.0
    if heading:
        for line in heading.splitlines():
            page.insert_text((60, y), line, fontsize=heading_size, fontname="hebo")
            y += heading_size * 1.35
        y += 10.0
    if subheading:
        page.insert_text((60, y), subheading, fontsize=13.5, fontname="hebo")
        y += 22.0
    body_text = body or (
        "This textbook paragraph explains core physical and mathematical principles in sufficient detail "
        "to represent realistic born-digital body copy across standard academic publications."
    )
    rect = pymupdf.Rect(60, y, 535, 760)
    page.insert_textbox(rect, body_text, fontsize=body_size, fontname="helv")
    if footer:
        page.insert_text((285, 810), footer, fontsize=9.5, fontname="helv")


def _make_tier0_book(pdf_path: Path) -> None:
    """34-page book with Front Matter (1-6), 3 Chapters (7-30), References (31-34) + native bookmarks."""
    doc = pymupdf.open()
    for p in range(1, 7):
        _add_text_page(
            doc,
            heading=("Title Page" if p == 1 else "Preface" if p == 3 else ""),
            footer=f"i{p}" if p > 1 else "",
        )
    chapters = [
        (7, "Chapter 1: Foundations"),
        (19, "Chapter 2: Sensing Methods"),
        (25, "Chapter 3: Control Loops"),
        (31, "References"),
    ]
    chap_map = dict(chapters)
    for p in range(7, 35):
        _add_text_page(
            doc,
            heading=chap_map.get(p, ""),
            footer="" if p in chap_map else str(p - 6),
        )
    toc = [
        [1, "Preface", 3],
        [1, "Chapter 1: Foundations", 7],
        [2, "1.1 Basic Principles", 10],
        [1, "Chapter 2: Sensing Methods", 19],
        [1, "Chapter 3: Control Loops", 25],
        [1, "References", 31],
    ]
    doc.set_toc(toc)
    doc.save(str(pdf_path))
    doc.close()


def _make_tier1_book(pdf_path: Path, *, shift_at_ch3: int = 0) -> None:
    """Book with NO embedded bookmarks, printed TOC on p.3-4, hidden chapter-opener page numbers, optional mid-book offset shift."""
    doc = pymupdf.open()
    # Front matter p.1-6 (offset = +6 initially)
    _add_text_page(doc, heading="Applied Microfluidics Textbook")
    _add_text_page(doc, heading="Copyright and Acknowledgements")
    toc_p3 = (
        "Chapter 1  Introduction to Fluidics .................. 1\n"
        "Chapter 2  Thermal Acoustic Calibration ............. 11\n"
        "Chapter 3  State Space Estimation ................... 21\n"
        "Appendix A  Calibration Tables ...................... 31\n"
    )
    _add_text_page(doc, heading="Table of Contents", body=toc_p3, body_size=11.0)
    toc_p4 = (
        "References .......................................... 37\n"
        "Index ............................................... 41\n"
    )
    _add_text_page(doc, heading="Contents (continued)", body=toc_p4, body_size=11.0)
    _add_text_page(doc, heading="Preface", footer="v")
    _add_text_page(doc, heading="Notation", footer="vi")

    # Body: printed 1..44
    # Chapter starts at printed 1, 11, 21, 31, 37, 41
    openers = {
        1: "Chapter 1\nIntroduction to Fluidics",
        11: "Chapter 2\nThermal Acoustic Calibration",
        21: "Chapter 3\nState Space Estimation",
        31: "Appendix A\nCalibration Tables",
        37: "References",
        41: "Index",
    }
    for printed in range(1, 45):
        if shift_at_ch3 and printed == 21:
            # Insert unnumbered color plate pages right before Chapter 3!
            for pl in range(shift_at_ch3):
                _add_text_page(doc, heading="", body=f"Unnumbered Color Plate {pl + 1} illustration notes.")
        is_opener = printed in openers
        _add_text_page(
            doc,
            header="" if is_opener else "Applied Microfluidics",
            heading=openers.get(printed, ""),
            # Deliberately hide page number on EVERY chapter opener!
            footer="" if is_opener else str(printed),
        )
    doc.save(str(pdf_path))
    doc.close()


def _make_long_chapter_book(pdf_path: Path) -> None:
    """Book with Chapter 2 = 130 pages (has level-2 subsections) and Chapter 3 = 215 pages (headings only)."""
    doc = pymupdf.open()
    # Front matter: 1..5
    for _ in range(5):
        _add_text_page(doc, heading="Front Matter")
    # Ch 1: 6..20 (15 pages)
    for i in range(15):
        _add_text_page(doc, heading="Chapter 1: Overview" if i == 0 else "", footer=str(i + 1))
    # Ch 2: 21..150 (130 pages), subsections at 21, 55, 86, 120
    sub_pages = {21: "2.1 Models", 55: "2.2 Discretization", 86: "2.3 Stability Analysis", 120: "2.4 Benchmarks"}
    for p in range(21, 151):
        _add_text_page(
            doc,
            heading="Chapter 2: Numerical Methods" if p == 21 else "",
            subheading=sub_pages.get(p, ""),
            footer=str(p - 5),
        )
    # Ch 3: 151..365 (215 pages), NO TOC subsections, only prominent headings near p.220 and p.295
    heading_pages = {222: "3.2 Large-Scale Solvers", 294: "3.3 Hardware Acceleration"}
    for p in range(151, 366):
        _add_text_page(
            doc,
            heading="Chapter 3: Industrial Applications" if p == 151 else heading_pages.get(p, ""),
            heading_size=18.0 if p == 151 else 15.0,
            footer=str(p - 5),
        )
    # Back matter: 366..375 (10 pages)
    for p in range(366, 376):
        _add_text_page(doc, heading="Index" if p == 366 else "", footer=str(p - 5))

    toc = [
        [1, "Chapter 1: Overview", 6],
        [1, "Chapter 2: Numerical Methods", 21],
        [2, "2.1 Models", 21],
        [2, "2.2 Discretization", 55],
        [2, "2.3 Stability Analysis", 86],
        [2, "2.4 Benchmarks", 120],
        [1, "Chapter 3: Industrial Applications", 151],
        [1, "Index", 366],
    ]
    doc.set_toc(toc)
    doc.save(str(pdf_path))
    doc.close()


def _make_chapter_numbered_book(pdf_path: Path) -> None:
    """Book with chapter-based page numbers ('1-1', '2-1', '3-1') instead of continuous integers."""
    doc = pymupdf.open()
    _add_text_page(doc, heading="Technical Manual")
    _add_text_page(
        doc,
        heading="Table of Contents",
        body=(
            "Chapter 1  Installation Guide ................ 1-1\n"
            "Chapter 2  Calibration Procedure ............. 2-1\n"
            "Chapter 3  Troubleshooting ................... 3-1\n"
        ),
    )
    specs = [
        (1, "Chapter 1: Installation Guide", 6),
        (2, "Chapter 2: Calibration Procedure", 6),
        (3, "Chapter 3: Troubleshooting", 6),
    ]
    for ch_no, title, count in specs:
        for i in range(1, count + 1):
            _add_text_page(doc, heading=title if i == 1 else "", footer=f"{ch_no}-{i}")
    doc.save(str(pdf_path))
    doc.close()


def _make_scanned_pdf(pdf_path: Path, pages: int = 12) -> None:
    """Image-only PDF with zero text layer."""
    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page(width=595, height=842)
        page.draw_rect(pymupdf.Rect(50, 50, 545, 792), color=(0.2, 0.2, 0.2), fill=(0.95, 0.95, 0.95))
    doc.save(str(pdf_path))
    doc.close()



class BookSplitterTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "input").mkdir()
        (self.root / "work").mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()
