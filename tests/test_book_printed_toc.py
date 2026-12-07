"""Tier 1 visual printed-TOC detection (1/2/3-col, 2-up, GOTO links), coverage, and CMap tests."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))

from _book_splitter_helpers import (  # noqa: E402
    BookSplitterTestBase,
    _add_text_page,
    bs,
    pymupdf,
)


class TestBookPrintedToc(BookSplitterTestBase):
    def test_visual_y_aligned_split_column_toc_and_list_of_figures_guard(self) -> None:
        pdf = self.root / "input" / "split_col_toc.pdf"
        doc = pymupdf.open()
        _add_text_page(doc, heading="Title Page")
        _add_text_page(doc, heading="Copyright")

        # Page 3: Real Contents page with right-aligned page numbers in SEPARATE text runs (no dots!)
        # AND an entry "List of figures and tables   iv" right below "Contents"
        p_toc = doc.new_page(width=595, height=842)
        p_toc.insert_text((60, 80), "Contents", fontsize=18.0, fontname="hebo")
        toc_rows = [
            ("List of figures and tables", "iv"),
            ("Acknowledgements", "v"),
            ("Chapter 1 Foundations of Analysis", "1"),
            ("Chapter 2 Measure and Integration", "15"),
            ("Chapter 3 Hilbert Spaces", "29"),
            ("Chapter 4 Spectral Operators", "43"),
            ("Chapter 5 Boundary Value Problems", "57"),
            ("References", "71"),
            ("Index", "79"),
        ]
        y = 125.0
        for left, right in toc_rows:
            p_toc.insert_text((60, y), left, fontsize=11.0, fontname="helv")
            p_toc.insert_text((510, y), right, fontsize=11.0, fontname="helv")
            y += 22.0

        # Page 4: Real List of figures and tables (heading with NO trailing page) -> must NOT be picked!
        p_lof = doc.new_page(width=595, height=842)
        p_lof.insert_text((60, 80), "List of figures and tables", fontsize=16.0, fontname="hebo")
        y = 125.0
        for idx in range(1, 7):
            p_lof.insert_text((60, y), f"Figure {idx}.1 Schematic overview", fontsize=10.5, fontname="helv")
            p_lof.insert_text((510, y), str(idx * 8), fontsize=10.5, fontname="helv")
            y += 22.0

        # Body pages so scan check passes cleanly
        for i in range(1, 20):
            _add_text_page(doc, heading=f"Chapter {i}" if i in (1, 15) else "", footer=str(i))
        doc.save(str(pdf))
        doc.close()

        with contextlib.redirect_stdout(io.StringIO()):
            info = bs.inspect_book(pdf, repo_root=self.root)
        self.assertEqual(info["tier"], "tier1_printed_toc")
        self.assertEqual(info["toc_pages"], [3])
        toc_txt = info["toc_pages_text"][0]["text"]
        self.assertIn("Chapter 1 Foundations of Analysis   1", toc_txt)
        self.assertIn("List of figures and tables   iv", toc_txt)

    def test_two_column_printed_toc_separated_and_dot_leaders_compacted(self) -> None:
        pdf = self.root / "input" / "twocol_toc.pdf"
        doc = pymupdf.open()
        _add_text_page(doc, heading="Title Page")
        p_toc = doc.new_page(width=595, height=842)
        p_toc.insert_text((60, 75), "Table of Contents", fontsize=16.0, fontname="hebo")
        left_rows = [
            "Chapter 1 Airspace ................... 1-1",
            "1.1 Classes .......................... 1-2",
            "1.2 Charts ........................... 1-5",
            "1.3 Airfields ........................ 1-9",
            "1.4 Procedures ...................... 1-14",
            "1.5 Weather ......................... 1-18",
        ]
        right_rows = [
            "Chapter 2 Radio ...................... 2-1",
            "2.1 Comms ............................ 2-2",
            "2.2 Transponders ..................... 2-6",
            "2.3 Navigation ...................... 2-10",
            "2.4 Radar ........................... 2-15",
            "2.5 Emergencies ..................... 2-19",
        ]
        y = 120.0
        for l_txt, r_txt in zip(left_rows, right_rows):
            p_toc.insert_text((40, y), l_txt, fontsize=9.5, fontname="helv")
            p_toc.insert_text((315, y), r_txt, fontsize=9.5, fontname="helv")
            y += 22.0
        for i in range(1, 20):
            _add_text_page(doc, heading=f"Section {i}", footer=f"1-{i}")
        doc.save(str(pdf))
        doc.close()

        with contextlib.redirect_stdout(io.StringIO()):
            info = bs.inspect_book(pdf, repo_root=self.root)
        self.assertEqual(info["tier"], "tier1_printed_toc")
        self.assertEqual(info["toc_pages"], [2])
        txt = info["toc_pages_text"][0]["text"]
        # Columns must NOT be stitched across the gutter onto the same line
        self.assertNotIn("Chapter 1 Airspace   1-1   Chapter 2", txt)
        self.assertIn("Chapter 1 Airspace   1-1", txt)
        self.assertIn("Chapter 2 Radio   2-1", txt)
        # Left column appears completely before Right column, and long dot leaders are collapsed
        self.assertLess(txt.index("1.5 Weather   1-18"), txt.index("Chapter 2 Radio   2-1"))
        self.assertNotIn("........", txt)

    def test_headed_toc_beats_longer_headless_errata_and_stops_at_list_of_figures(self) -> None:
        pdf = self.root / "input" / "nist_style_errata_toc.pdf"
        doc = pymupdf.open()
        _add_text_page(doc, heading="Standard Title Page")
        # Page 2: Prose mentioning "the contents of this manual" — must NOT count as TOC heading
        p_prose = doc.new_page(width=595, height=842)
        p_prose.insert_text((50, 50), "SPEC 100   TECHNICAL STANDARD", fontsize=8.0, fontname="helv")
        p_prose.insert_text(
            (50, 110),
            "The contents of this manual describe security procedures in detail for operators.",
            fontsize=10.5,
            fontname="helv",
        )
        # Page 3: Real 1-page Table of Contents below running header + horizontal rule
        p_toc = doc.new_page(width=595, height=842)
        p_toc.insert_text((50, 35), "SPEC 100   TECHNICAL STANDARD", fontsize=8.0, fontname="helv")
        p_toc.insert_text((50, 52), "_" * 80, fontsize=8.0, fontname="helv")
        p_toc.insert_text((50, 82), "Table of Contents", fontsize=15.0, fontname="hebo")
        toc_entries = [
            ("CHAPTER ONE INTRODUCTION", "1"),
            ("1.1 Purpose", "2"),
            ("CHAPTER TWO CORE CONTROLS", "8"),
            ("2.1 Access Control", "10"),
            ("APPENDIX A GLOSSARY", "22"),
            ("APPENDIX B SUMMARY", "25"),
        ]
        y = 120.0
        for label_t, pg_t in toc_entries:
            p_toc.insert_text((55, y), f"{label_t} ...................... {pg_t}", fontsize=10.0, fontname="helv")
            y += 22.0
        # Page 4: Dense List of Figures right after TOC below running header + rule (must stop TOC run!)
        p_lof = doc.new_page(width=595, height=842)
        p_lof.insert_text((50, 35), "SPEC 100   TECHNICAL STANDARD", fontsize=8.0, fontname="helv")
        p_lof.insert_text((50, 52), "_" * 80, fontsize=8.0, fontname="helv")
        p_lof.insert_text((50, 82), "List of Figures", fontsize=15.0, fontname="hebo")
        for idx in range(1, 16):
            p_lof.insert_text((55, 115 + idx * 20), f"Figure {idx} System diagram ............ {idx * 2}", fontsize=9.5, fontname="helv")
        # Pages 5-9: 5-page Errata table (p.5 headed "Errata" on row 3; p.6-9 headless table rows with trailing page numbers!)
        for err_i in range(5):
            pe = doc.new_page(width=595, height=842)
            pe.insert_text((50, 35), "SPEC 100   TECHNICAL STANDARD", fontsize=8.0, fontname="helv")
            pe.insert_text((50, 52), "_" * 80, fontsize=8.0, fontname="helv")
            if err_i == 0:
                pe.insert_text((50, 82), "Errata", fontsize=15.0, fontname="hebo")
            else:
                pe.insert_text((50, 82), "DATE   TYPE   REVISION   PAGE", fontsize=9.0, fontname="hebo")
            for row_j in range(1, 18):
                pe.insert_text((55, 110 + row_j * 22), f"2024-01-0{err_i + 1} Editorial fix item {row_j}", fontsize=9.0, fontname="helv")
                pe.insert_text((510, 110 + row_j * 22), str(10 + err_i * 20 + row_j), fontsize=9.0, fontname="helv")
        for b_i in range(1, 30):
            _add_text_page(doc, heading=f"Body Page {b_i}", footer=str(b_i))
        doc.save(str(pdf))

        # Check prose guard directly on page 2 (index 1)
        _, _, prose_has_head, _ = bs.toc._score_toc_page_visual(doc[1])
        self.assertFalse(prose_has_head)
        # Check List of Figures page 4 (index 3) scores strictly negative despite 15 dotted lines
        lof_sc, _, _, _ = bs.toc._score_toc_page_visual(doc[3])
        self.assertLess(lof_sc, 0.0)
        doc.close()

        with contextlib.redirect_stdout(io.StringIO()):
            info = bs.inspect_book(pdf, repo_root=self.root)
        self.assertEqual(info["tier"], "tier1_printed_toc")
        # Must select ONLY real Table of Contents (page 3), NOT List of Figures (p.4) and NOT 5-page Errata (p.5-9)
        self.assertEqual(info["toc_pages"], [3])

    def test_dash_leader_toc_detection_compaction_and_annex_back_matter(self) -> None:
        pdf = self.root / "input" / "ipcc_dash_toc.pdf"
        doc = pymupdf.open()
        _add_text_page(doc, heading="Climate Assessment Report")
        # Page 2: Printed TOC using dash leaders ("--------") and Annexes
        p_toc = doc.new_page(width=595, height=842)
        p_toc.insert_text((50, 70), "Contents", fontsize=16.0, fontname="hebo")
        rows = [
            "Summary for Policymakers --------------------------------------- 1",
            "Section 1: Introduction ---------------------------------------- 12",
            "Section 2: Current Status -------------------------------------- 18",
            "Section 3: Future Scenarios ------------------------------------ 34",
            "Annexes -------------------------------------------------------- 52",
            "Annex I: Glossary ---------------------------------------------- 54",
        ]
        for idx, r_txt in enumerate(rows):
            p_toc.insert_text((50, 120 + idx * 24), r_txt, fontsize=9.5, fontname="helv")
        # Page 3: Math prose with single dash ("x - 5") must NOT score as TOC lines
        p_math = doc.new_page(width=595, height=842)
        for idx in range(1, 10):
            p_math.insert_text((50, 100 + idx * 24), f"Formula result y = x - {idx}", fontsize=10.0, fontname="helv")
        for b_i in range(1, 20):
            _add_text_page(doc, heading=f"Section Body {b_i}", footer=str(b_i))
        doc.save(str(pdf))

        math_sc, math_lines, _, _ = bs.toc._score_toc_page_visual(doc[2])
        self.assertEqual(math_lines, 0)
        self.assertLessEqual(math_sc, 0.0)
        doc.close()

        with contextlib.redirect_stdout(io.StringIO()):
            info = bs.inspect_book(pdf, repo_root=self.root)
        self.assertEqual(info["tier"], "tier1_printed_toc")
        self.assertEqual(info["toc_pages"], [2])
        txt = info["toc_pages_text"][0]["text"]
        self.assertIn("Summary for Policymakers   1", txt)
        self.assertNotIn("--------", txt)

        # Annex / Annexes classified as back_matter
        plan = bs._build_split_plan(
            60,
            [
                {"title": "Section 1: Introduction", "pdf_page": 10},
                {"title": "Annexes", "pdf_page": 50},
                {"title": "Annex I: Glossary", "pdf_page": 55},
            ],
            [],
        )
        by_t = {p["title"]: p["role"] for p in plan}
        self.assertEqual(by_t["Annexes"], "back_matter")
        self.assertEqual(by_t["Annex I: Glossary"], "back_matter")

    def test_indesign_ufffd_toc_leaders_trailing_stops_and_garbled_cmap_flag(self) -> None:
        pdf = self.root / "input" / "indesign_ufffd_toc.pdf"
        doc = pymupdf.open()
        _add_text_page(doc, heading="Cover")
        # Page 2: Garbled ToUnicode CMap text right before TOC (Mises p.5 pattern)
        pg_bad = doc.new_page(width=595, height=842)
        pg_bad.insert_text((50, 90), "\x01\x04\x03\x06\x02\x05\x07" * 12, fontsize=10.0)
        # Page 3: Bullet-prefixed Contents + U+FFFD dot leaders (UNESCO/WHO pattern)
        pg_toc = doc.new_page(width=595, height=842)
        pg_toc.insert_text((50, 75), "• Contents", fontsize=16.0, fontname="hebo")
        rows = [
            "Foreword\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd iv",
            "Chapter 1. Global Trends\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd 1",
            "Chapter 2. Health Equity\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd 45",
            "Chapter 3. Education Systems\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd 95",
            "Annex 1. Data Tables\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd\ufffd 140",
        ]
        for idx, r in enumerate(rows):
            pg_toc.insert_text((50, 120 + idx * 24), r, fontsize=10.5)
        # Page 4: Standalone "FIGURES" list resetting to page 12 -> must NOT be pulled into toc_pages!
        pg_fig = doc.new_page(width=595, height=842)
        pg_fig.insert_text((50, 75), "FIGURES", fontsize=15.0, fontname="hebo")
        for idx in range(5):
            pg_fig.insert_text((50, 120 + idx * 22), f"Figure {idx + 1}. Chart summary .......... {12 + idx * 4}", fontsize=10.0)
        for p in range(5, 25):
            _add_text_page(doc, heading=f"Body {p}", footer=str(p))
        doc.save(str(pdf))
        doc.close()

        with contextlib.redirect_stdout(io.StringIO()):
            info = bs.inspect_book(pdf, repo_root=self.root)
        self.assertEqual(info["tier"], "tier1_printed_toc")
        self.assertEqual(info["toc_pages"], [3])
        self.assertEqual(info.get("garbled_toc_adjacent_pages"), [2])
        self.assertNotIn("\ufffd\ufffd\ufffd", info["toc_pages_text"][0]["text"])

    def test_toc_roman_years_prose_guards_ufffd_figures_and_sandwiched_back_matter(self) -> None:
        # 1. Strict Roman page token must NOT match English words like "civil"/"mild"/"dim", while keeping i..c
        for bad_tok in ("civil", "mild", "livid", "vivid", "dim", "lid", "mid", "mix", "ill"):
            self.assertIsNone(bs.constants._TOC_PAGE_TOKEN_RE.match(bad_tok), bad_tok)
        for good_tok in ("i", "iv", "vi", "xiv", "xxviii", "xl", "lxxxix", "c"):
            self.assertIsNotNone(bs.constants._TOC_PAGE_TOKEN_RE.match(good_tok), good_tok)

        # 2. Edition history years ("First Edition, May 1939") & Preface prose must NOT enter toc_pages;
        #    readable FIGURES page with `\ufffd` leaders must NOT false-positive as garbled CMap!
        pdf = self.root / "input" / "toc_polish_guards.pdf"
        doc = pymupdf.open()
        # p.1: Edition history (FedReserve p.4 pattern)
        pg_ed = doc.new_page(width=595, height=842)
        for i, yr in enumerate((1939, 1947, 1954, 1961, 1974, 1984, 1994, 2005, 2016, 2021)):
            pg_ed.insert_text((50, 90 + i * 20), f"Edition {i + 1}, May {yr}", fontsize=10.0)
        # p.2: Real Contents
        pg_toc = doc.new_page(width=595, height=842)
        pg_toc.insert_text((50, 75), "Contents", fontsize=16.0, fontname="hebo")
        for idx, (t, pno) in enumerate([("Preface", 4), ("Chapter 1 Overview", 10), ("Chapter 2 Analysis", 35), ("Notes", 60)]):
            pg_toc.insert_text((50, 120 + idx * 24), f"{t} ............ {pno}", fontsize=10.5)
        # p.3: 2-column Preface prose with trailing numbers & "civil" (WEF p.4 pattern)
        pg_pref = doc.new_page(width=595, height=842)
        pg_pref.insert_text((50, 60), "Preface", fontsize=16.0, fontname="hebo")
        for i in range(14):
            line = (
                "Economic risks have fallen in the rankings since last year across international civil "
                "organizations and global institutions working on complex challenges"
            )
            if i == 4:
                line = "Concerns about armed conflict draw insights from global experts numbering some 100"
            elif i == 8:
                line = "The world has changed profoundly across regions and economies over the last 20"
            pg_pref.insert_text((50, 100 + i * 20), line, fontsize=8.5)
        pg_pref.insert_text((450, 800), "Global Risks Report 2025 4", fontsize=8.5)
        for p in range(4, 25):
            _add_text_page(doc, heading=f"Body {p}", footer=str(p))
        doc.save(str(pdf))
        doc.close()

        with contextlib.redirect_stdout(io.StringIO()):
            info = bs.inspect_book(pdf, repo_root=self.root)
        self.assertEqual(info["toc_pages"], [2])

        # Readable FIGURES page using `\ufffd` dot leaders (UNESCO p.15 pattern) must NOT flag as garbled
        class _MockPage:
            def __init__(self, txt: str) -> None:
                self._txt = txt

            def get_text(self, mode: str = "text") -> str:
                return self._txt

        fig_txt = "FIGURES\n" + "\n".join(
            f"Figure {i}. Internet connectivity across schools and public libraries " + ("\ufffd" * 80) + f" {10 + i}"
            for i in range(1, 15)
        )
        garbled_txt = "\x01\x04\x03\x06\x02\x05\x07\x0c\x15\x19" * 20
        mock_doc = [_MockPage("Cover"), _MockPage(garbled_txt), _MockPage("Contents"), _MockPage(fig_txt)]
        self.assertEqual(bs.toc._detect_garbled_toc_adjacent_pages(mock_doc, [3]), [2])

        # 3. Saylor CC license Preface matches _FRONT_MATTER_RE, and sandwiched back-matter merges cleanly
        saylor_pref = (
            "This text was adapted by The Saylor Foundation under a Creative Commons "
            "Attribution-NonCommercial-ShareAlike 3.0 License.   Preface"
        )
        self.assertIsNotNone(bs.constants._FRONT_MATTER_RE.match(saylor_pref))
        plan = bs._build_split_plan(
            90,
            [
                {"title": saylor_pref, "pdf_page": 1},
                {"title": "Chapter 1: Foundations", "pdf_page": 3},
                {"title": "Chapter 2: Applications", "pdf_page": 40},
                {"title": "References", "pdf_page": 72},
                {"title": "Methodology", "pdf_page": 76},
                {"title": "Links for Print Edition", "pdf_page": 81},
                {"title": "Versioning History", "pdf_page": 84},
            ],
            [],
        )
        self.assertEqual(plan[0]["role"], "front_matter")
        self.assertEqual((plan[0]["start_page"], plan[0]["end_page"]), (1, 2))
        self.assertEqual(plan[1]["start_page"], 3)
        back_parts = [p for p in plan if p["role"] == "back_matter"]
        self.assertTrue(len(back_parts) >= 1)
        self.assertEqual(back_parts[0]["start_page"], 72)
        self.assertEqual(back_parts[-1]["end_page"], 90)
        self.assertTrue(all(p["pages"] >= 5 for p in plan if p["role"] != "front_matter"))

    def test_printed_toc_openstax_chapter_labels_left_nums_narrow_2col_dropped_head_and_listof(self) -> None:
        # 1. OpenStax-style continuation starting with bare "CHAPTER 7" must NOT cut TOC early,
        #    while true Chapter-1 mini-TOC reset still stops; dropped mid-page "Table of Contents" gets has_heading=True,
        #    and LaTeX-kerned "Listof Figures" stops TOC cleanly.
        pdf1 = self.root / "input" / "toc_openstax_and_listof.pdf"
        doc1 = pymupdf.open()
        _add_text_page(doc1, heading="Cover")
        # p.2: Dropped display "Table of Contents" at y0 ~ 0.45 (UIUC/Robotics pattern) + indented sub-entries
        p2 = doc1.new_page(width=595, height=842)
        p2.insert_text((60, 380), "Table of Contents", fontsize=22.0, fontname="hebo")
        p2.insert_text((60, 430), "Chapter 1 Overview", fontsize=11.0, fontname="hebo")
        p2.insert_text((480, 430), "1", fontsize=11.0)
        p2.insert_text((78, 452), "1.1 Background", fontsize=10.0)
        p2.insert_text((480, 452), "12", fontsize=10.0)
        p2.insert_text((60, 476), "Chapter 2 Methods", fontsize=11.0, fontname="hebo")
        p2.insert_text((480, 476), "45", fontsize=11.0)
        p2.insert_text((60, 500), "Chapter 6 Systems", fontsize=11.0, fontname="hebo")
        p2.insert_text((480, 500), "210", fontsize=11.0)
        # p.3: Continuation opening with bare "CHAPTER 7" (must NOT look like page 7!)
        p3 = doc1.new_page(width=595, height=842)
        p3.insert_text((60, 80), "CHAPTER 7", fontsize=11.0, fontname="hebo")
        p3.insert_text((60, 102), "Axial Skeleton", fontsize=11.0)
        p3.insert_text((480, 102), "235", fontsize=11.0)
        p3.insert_text((78, 124), "7.1 Divisions of the Skeletal System", fontsize=10.0)
        p3.insert_text((480, 124), "236", fontsize=10.0)
        p3.insert_text((60, 148), "CHAPTER 8", fontsize=11.0, fontname="hebo")
        p3.insert_text((60, 170), "Appendicular Skeleton", fontsize=11.0)
        p3.insert_text((480, 170), "283", fontsize=11.0)
        p3.insert_text((60, 194), "Index", fontsize=11.0)
        p3.insert_text((480, 194), "410", fontsize=11.0)
        # p.4: Blank page + p.5: LaTeX-kerned "Listof Figures" (Bookdown pattern) -> MUST NOT enter toc_pages!
        doc1.new_page(width=595, height=842)
        p5 = doc1.new_page(width=595, height=842)
        p5.insert_text((60, 220), "Listof Figures", fontsize=16.0, fontname="hebo")
        for i in range(6):
            p5.insert_text((60, 260 + i * 22), f"2.{i + 1} Sample figure caption .......... {15 + i * 12}", fontsize=10.0)
        for pno in range(6, 20):
            _add_text_page(doc1, heading=f"Body {pno}", footer=str(pno))
        doc1.save(str(pdf1))
        sc2, _, h2, _ = bs.toc._score_toc_page_visual(doc1[1])
        self.assertTrue(h2)
        self.assertGreater(sc2, 8.0)
        doc1.close()

        with contextlib.redirect_stdout(io.StringIO()):
            info1 = bs.inspect_book(pdf1, repo_root=self.root)
        self.assertEqual(info1["toc_pages"], [2, 3])
        # Verify visual indentation preserved on sub-entry "1.1 Background"
        self.assertIn("\n  1.1 Background", info1["toc_pages_text"][0]["text"])

        # 2. Left-side page numbers in 2-column TOC (USNPS pattern) split cleanly & score high,
        #    while consecutive 1..25 author affiliations (CERN p.2 pattern) are rejected!
        pdf2 = self.root / "input" / "toc_left_2col_and_affil.pdf"
        doc2 = pymupdf.open()
        # p.1: 2-column consecutive 1..24 & 25..48 author affiliations (CERN p.2 pattern — NOT a left-numbered TOC!)
        pa = doc2.new_page(width=595, height=842)
        for i in range(1, 25):
            pa.insert_text((45, 70 + i * 22), f"{i} University Institute of Physics, Geneva", fontsize=8.5)
            pa.insert_text((310, 70 + i * 22), f"{i + 24} National Laboratory of Research, Zurich", fontsize=8.5)
        # p.2: True 2-column left-page-numbered TOC starting near top margin y0=0.065 (USNPS + UNDP narrow margin)
        pt = doc2.new_page(width=595, height=842)
        pt.insert_text((50, 22), "Contents", fontsize=14.0, fontname="hebo")
        left_items = [
            (60, "INTERIOR SPACES"), (63, "BUILDING SITE"), (66, "SETTING"),
            (69, "CODE-REQUIRED WORK"), (72, "RESILIENCE"), (75, "REHABILITATION"),
        ]
        right_items = [
            (110, "Entrances and Porches"), (113, "Storefronts"), (117, "Curtain Walls"),
            (121, "Structural Systems"), (125, "Mechanical Systems"), (137, "BUILDING SITE"),
        ]
        for idx, (pg_n, title_s) in enumerate(left_items):
            pt.insert_text((40, 56 + idx * 24), f"{pg_n} {title_s}", fontsize=9.5)
        for idx, (pg_n, title_s) in enumerate(right_items):
            pt.insert_text((320, 56 + idx * 24), f"{pg_n} {title_s}", fontsize=9.5)
        for pno in range(3, 20):
            _add_text_page(doc2, heading=f"Body {pno}", footer=str(pno))
        doc2.save(str(pdf2))
        sc_affil, _, _, _ = bs.toc._score_toc_page_visual(doc2[0])
        sc_left, n_left, h_left, ints_left = bs.toc._score_toc_page_visual(doc2[1])
        self.assertLess(sc_affil, 5.0)
        self.assertTrue(h_left)
        self.assertGreaterEqual(n_left, 12)
        self.assertGreater(sc_left, 15.0)
        self.assertEqual(ints_left[0], 60)
        self.assertEqual(ints_left[-1], 137)
        doc2.close()

        with contextlib.redirect_stdout(io.StringIO()):
            info2 = bs.inspect_book(pdf2, repo_root=self.root)
        self.assertEqual(info2["toc_pages"], [2])
        txt2 = info2["toc_pages_text"][0]["text"]
        # Left column entries must appear cleanly BEFORE right column entries (zero cross-column merging at y0=0.066!)
        self.assertLess(txt2.index("60 INTERIOR SPACES"), txt2.index("110 Entrances and Porches"))
        self.assertNotIn("60 INTERIOR SPACES   110", txt2)

        # 3. Rotated 90° 2-up landscape TOC (LaValle pattern) + asymmetric 2-item tail wrap +
        #    narrow center gutter with right-col numbering labels & single-digit page numbers (UNDP p.12-13 pattern).
        pdf3 = self.root / "input" / "toc_rotated_and_narrow_gutter.pdf"
        doc3 = pymupdf.open()
        # p.1: Rotated 90° 2-up TOC (unrotated 595x842 rotated 90° -> display 842x595; text drawn rotated 90° CCW)
        pr = doc3.new_page(width=595, height=842)
        pr.insert_text((60, 800), "Contents", fontsize=16.0, fontname="hebo", rotate=90)
        for i in range(10):
            # Left page (display x ~ 40..380, y ~ 110 + i*30) -> unrotated (x = y, y = 842 - disp_x)
            disp_y = 110 + i * 32
            pr.insert_text((disp_y, 800), f"Chapter {i + 1} Left Topic", fontsize=10.0, rotate=90)
            pr.insert_text((disp_y, 470), str(10 + i * 25), fontsize=10.0, rotate=90)
        for i in range(2):
            # Right page tail (only 2 items at display x ~ 450..790) -> must still split cleanly!
            disp_y = 110 + i * 32
            pr.insert_text((disp_y, 380), f"Chapter {11 + i} Tail Topic", fontsize=10.0, rotate=90)
            pr.insert_text((disp_y, 60), str(300 + i * 20), fontsize=10.0, rotate=90)
        pr.set_rotation(90)
        # p.2: 2-col TOC with single-digit left page numbers near center (x=301) and right-col numbering (x=316)
        pg_gut = doc3.new_page(width=612, height=792)
        for i in range(8):
            yy = 70 + i * 28
            pg_gut.insert_text((50, yy), f"1.{i + 1} Left Entry Alpha", fontsize=9.5)
            pg_gut.insert_text((299, yy), str(i + 2), fontsize=9.5)
            pg_gut.insert_text((316, yy), f"4.{i + 1}", fontsize=9.5)
            pg_gut.insert_text((352, yy), "Right Entry Beta", fontsize=9.5)
            pg_gut.insert_text((560, yy), str(120 + i * 10), fontsize=9.5)
        doc3.save(str(pdf3))
        sc_r, n_r, h_r, ints_r = bs.toc._score_toc_page_visual(doc3[0])
        self.assertTrue(h_r)
        self.assertEqual(n_r, 12)
        self.assertGreater(sc_r, 15.0)
        self.assertEqual(ints_r, [10 + i * 25 for i in range(10)] + [300, 320])
        rows_gut = bs.toc._extract_visual_rows(doc3[1])
        col1_texts = [r["text"] for r in rows_gut if r["col_id"] == 1]
        col2_texts = [r["text"] for r in rows_gut if r["col_id"] == 2]
        self.assertEqual(len(col1_texts), 8)
        self.assertEqual(len(col2_texts), 8)
        self.assertTrue(all(t.startswith("4.") for t in col2_texts))
        self.assertFalse(any("4.1" in t for t in col1_texts))
        doc3.close()

    def test_toc_coverage_warning_and_suspicious_long_chapter_visual_check_guard(self) -> None:
        # Build a 260-page book (6 front pages + 254 body pages) where printed TOC on p.3 only lists pages up to 45
        # (simulating an exotic truncated TOC) so BOTH InspectBook (`toc_coverage_warning`) AND ResolveSplit
        # (`needs_toc_visual_check`, `suspicious_long_chapters`, `needs_confirmation`) fire reliably.
        pdf = self.root / "input" / "truncated_toc_260p.pdf"
        doc = pymupdf.open()
        _add_text_page(doc, heading="Cover")
        _add_text_page(doc, heading="Copyright")
        toc_p = doc.new_page(width=595, height=842)
        toc_p.insert_text((60, 70), "Contents", fontsize=18.0, fontname="hebo")
        toc_rows = [
            ("Chapter 1 Foundations", "1"),
            ("Chapter 2 Signal Analysis", "15"),
            ("Chapter 3 Linear Systems", "30"),
            ("Chapter 4 Feedback Loops", "40"),
            ("Chapter 5 Control Design", "45"),
        ]
        for idx, (label, pg_s) in enumerate(toc_rows):
            toc_p.insert_text((60, 120 + idx * 24), f"{label} ............................ {pg_s}", fontsize=11.0)
        for _ in range(3):
            _add_text_page(doc, heading="Preface")

        # Body pages 7..260 (printed 1..254)
        opener_map = {
            1: "Chapter 1 Foundations",
            15: "Chapter 2 Signal Analysis",
            30: "Chapter 3 Linear Systems",
            40: "Chapter 4 Feedback Loops",
            45: "Chapter 5 Control Design",
            120: "Chapter 6 Hidden Truncated Chapter",
            190: "Chapter 7 Another Missed Chapter",
        }
        for pr_p in range(1, 255):
            if pr_p in opener_map:
                _add_text_page(doc, heading=opener_map[pr_p], heading_size=18.0, footer=str(pr_p))
            else:
                _add_text_page(doc, body=f"Body text content for page {pr_p}.", footer=str(pr_p))
        doc.save(str(pdf))
        doc.close()

        # 1. InspectBook (Tier 1) must emit `toc_coverage_warning` (45 / 260 = 17.3% < 60%)
        with contextlib.redirect_stdout(io.StringIO()):
            info = bs.inspect_book(pdf, repo_root=self.root)
        self.assertEqual(info["tier"], "tier1_printed_toc")
        self.assertIn("toc_coverage_warning", info)
        self.assertEqual(info["toc_coverage_warning"]["max_toc_printed_page"], 45)
        self.assertLess(info["toc_coverage_warning"]["coverage_ratio"], 0.60)
        self.assertEqual(info["toc_coverage_warning"]["next_unscanned_page"], 4)

        # 2. ResolveSplit with truncated entries (stopping at p.45) -> Ch.5 spans 210p (80.8% > 35% & > 200p)
        #    MUST fire `needs_toc_visual_check=True`, `needs_confirmation=True`, `suspicious_long_chapters`
        trunc_entries = [
            {"label": "Chapter 1", "title": "Foundations", "printed_page": 1, "level": 1},
            {"label": "Chapter 2", "title": "Signal Analysis", "printed_page": 15, "level": 1},
            {"label": "Chapter 3", "title": "Linear Systems", "printed_page": 30, "level": 1},
            {"label": "Chapter 4", "title": "Feedback Loops", "printed_page": 40, "level": 1},
            {"label": "Chapter 5", "title": "Control Design", "printed_page": 45, "level": 1},
        ]
        spec_trunc = self.root / "work" / "trunc_toc.json"
        spec_trunc.write_text(json.dumps({"toc_pages": [3], "entries": trunc_entries}), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            res_trunc = bs.resolve_split(pdf, spec_trunc, repo_root=self.root)
        self.assertTrue(res_trunc["needs_toc_visual_check"])
        self.assertTrue(res_trunc["needs_confirmation"])
        self.assertEqual(len(res_trunc["suspicious_long_chapters"]), 1)
        self.assertEqual(res_trunc["suspicious_long_chapters"][0]["reason"], "trailing_last_chapter")
        self.assertGreater(res_trunc["suspicious_long_chapters"][0]["pages"], 200)

        # 3. ResolveSplit missing leading chapters (starting at p.120) -> leading front-matter gap > 35%
        lead_entries = [
            {"label": "Chapter 6", "title": "Hidden Truncated Chapter", "printed_page": 120, "level": 1},
            {"label": "Chapter 7", "title": "Another Missed Chapter", "printed_page": 190, "level": 1},
        ]
        spec_lead = self.root / "work" / "lead_gap_toc.json"
        spec_lead.write_text(json.dumps({"toc_pages": [3], "entries": lead_entries}), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            res_lead = bs.resolve_split(pdf, spec_lead, repo_root=self.root)
        self.assertTrue(res_lead["needs_toc_visual_check"])
        self.assertTrue(res_lead["needs_confirmation"])
        self.assertTrue(any(c["reason"] == "leading_front_matter_gap" for c in res_lead["suspicious_long_chapters"]))

        # 3b. ResolveSplit missing an interior chapter (Ch.6 omitted) -> Ch.5 spans 145p (55.8% > 35%, <= 200p)
        mid_entries = trunc_entries + [
            {"label": "Chapter 7", "title": "Another Missed Chapter", "printed_page": 190, "level": 1},
        ]
        spec_mid = self.root / "work" / "mid_gap_toc.json"
        spec_mid.write_text(json.dumps({"toc_pages": [3], "entries": mid_entries}), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            res_mid = bs.resolve_split(pdf, spec_mid, repo_root=self.root)
        self.assertTrue(res_mid["needs_toc_visual_check"])
        self.assertTrue(res_mid["needs_confirmation"])
        self.assertTrue(any(c["reason"] == "oversized_chapter" for c in res_mid["suspicious_long_chapters"]))

        # 4. ResolveSplit with ALL chapters present (max chapter ~75p = 28.8% <= 35% and <= 200p) -> CLEAN!
        full_entries = trunc_entries + [
            {"label": "Chapter 6", "title": "Hidden Truncated Chapter", "printed_page": 120, "level": 1},
            {"label": "Chapter 7", "title": "Another Missed Chapter", "printed_page": 190, "level": 1},
        ]
        spec_full = self.root / "work" / "full_toc.json"
        spec_full.write_text(json.dumps({"toc_pages": [3], "entries": full_entries}), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            res_full = bs.resolve_split(pdf, spec_full, repo_root=self.root)
        self.assertFalse(res_full["needs_toc_visual_check"])
        self.assertFalse(res_full["needs_confirmation"])
        self.assertEqual(res_full["suspicious_long_chapters"], [])

    def test_printed_toc_3col_cards_spread_index_serial_alpha_pages_and_hyperlinked_toc(self) -> None:
        # 1. Glossy 2-col + 3-col card TOC below y=0.35 (IRENA pattern) + bare "Graphs" stop (BIS pattern)
        pdf1 = self.root / "input" / "toc_3col_cards_and_graphs.pdf"
        doc1 = pymupdf.open()
        _add_text_page(doc1, heading="Cover")
        # p.2: Top front-matter block (y=0.10..0.33) + 2 columns below (y>=0.44)
        p2 = doc1.new_page(width=500, height=710)
        p2.insert_text((150, 50), "TABLE OF CONTENTS", fontsize=16.0, fontname="hebo")
        for idx, (lbl, pg_s) in enumerate([("Scenarios", "03"), ("Foreword", "04"), ("Figures", "08"), ("Abbreviations", "11")]):
            p2.insert_text((150, 170 + idx * 18), f"{lbl} ...................... {pg_s}", fontsize=9.5)
        for idx, (lbl, pg_s) in enumerate([("CHAPTER 1", ""), ("Net Zero ... 22", ""), ("1.1 Plans ... 24", ""), ("1.2 Track ... 28", ""), ("1.3 Grid ... 34", "")]):
            p2.insert_text((150, 320 + idx * 24), lbl, fontsize=9.0)
        for idx, (lbl, pg_s) in enumerate([("CHAPTER 2", ""), ("Milestones ... 40", ""), ("2.1 Power ... 43", ""), ("2.2 Infra ... 55", ""), ("2.3 Finance ... 59", "")]):
            p2.insert_text((300, 320 + idx * 24), lbl, fontsize=9.0)
        # p.3: Single front item "EXECUTIVE SUMMARY ... 12" at top + 3 columns (Ch.3 68..88, Ch.4 92..100, Ch.5 102..122)
        p3 = doc1.new_page(width=500, height=710)
        p3.insert_text((50, 175), "EXECUTIVE SUMMARY .............. 12", fontsize=9.5)
        cols3 = [
            (50, [("CHAPTER 3", ""), ("Flexibility ... 68", ""), ("3.1 Infra ... 70", ""), ("3.2 Barriers ... 83", ""), ("3.3 Policy ... 88", "")]),
            (195, [("CHAPTER 4", ""), ("Finance ... 92", ""), ("4.1 Region ... 94", ""), ("4.2 Gaps ... 97", ""), ("4.3 Skills ... 100", "")]),
            (340, [("CHAPTER 5", ""), ("Social ... 102", ""), ("5.1 Impacts ... 104", ""), ("5.2 Trade ... 108", ""), ("5.3 Access ... 122", "")]),
        ]
        for cx, items in cols3:
            for idx, (lbl, _) in enumerate(items):
                p3.insert_text((cx, 320 + idx * 24), lbl, fontsize=8.5)
        # p.4: Bare "Graphs" heading (BIS p.7 pattern) -> must score negative and stop TOC!
        p4 = doc1.new_page(width=500, height=710)
        p4.insert_text((50, 80), "Graphs", fontsize=14.0, fontname="hebo")
        for i in range(8):
            p4.insert_text((50, 120 + i * 20), f"{i + 1} Sample chart caption .............. {8 + i * 10}", fontsize=9.5)
        for _ in range(15):
            _add_text_page(doc1, body="Body text.")
        doc1.save(str(pdf1))
        det1 = bs.toc._detect_printed_toc_pages(doc1)
        self.assertEqual(det1, [2, 3])
        sc_g, _, _, _ = bs.toc._score_toc_page_visual(doc1[3])
        self.assertLess(sc_g, 0.0)
        blks1, _ = bs.toc._extract_bounded_pages_text(doc1, det1)
        t3 = blks1[1]["text"]
        self.assertLess(t3.index("3.3 Policy"), t3.index("4.1 Region"))
        self.assertLess(t3.index("4.3 Skills"), t3.index("5.1 Impacts"))
        doc1.close()

        # 2. Front "Index" TOC table with serial-prefixed "11. CHAPTER 11" (Pharmacology pattern) +
        #    recto 2-col shifted gutter 0.53 with alpha-hyphenated tail pages A-1, G-1, I-1 (FAA PHAK pattern)
        pdf2 = self.root / "input" / "toc_index_serial_and_faa_alpha.pdf"
        doc2 = pymupdf.open()
        _add_text_page(doc2, heading="Cover")
        pi1 = doc2.new_page(width=450, height=650)
        pi1.insert_text((190, 45), "Index", fontsize=14.0, fontname="hebo")
        pi1.insert_text((35, 70), "Sl. Chapter/s Title & Authors        Page No.", fontsize=9.5)
        for i in range(1, 6):
            yy = 100 + (i - 1) * 70
            pi1.insert_text((35, yy), f"{i}. CHAPTER {i:02d}", fontsize=9.5)
            pi1.insert_text((55, yy + 16), f"Topic Alpha {i}   {i * 25}", fontsize=9.5)
        pi2 = doc2.new_page(width=450, height=650)
        pi2.insert_text((190, 45), "Index", fontsize=14.0, fontname="hebo")
        pi2.insert_text((35, 70), "Sl. Title/Details                    Page No.", fontsize=9.5)
        for i in range(11, 16):
            yy = 100 + (i - 11) * 70
            pi2.insert_text((35, yy), f"{i}. CHAPTER {i:02d}", fontsize=9.5)
            pi2.insert_text((55, yy + 16), f"Topic Beta {i}   {140 + (i - 10) * 25}", fontsize=9.5)
        # p.4: Shifted 0.53 recto 2-col TOC with letter-hyphenated tail A-1, G-1, I-1
        pf = doc2.new_page(width=600, height=800)
        for i in range(12):
            yy = 70 + i * 24
            pf.insert_text((84, yy), f"Section 17.{i + 1} Aerodynamics ........ 17-{i + 1}", fontsize=9.0)
        for i, (lbl, pg_s) in enumerate([("Appendix A Perf ........ A-1", ""), ("Glossary ........ G-1", ""), ("Index ........ I-1", "")]):
            pf.insert_text((328, 70 + i * 24), lbl, fontsize=9.0)
        doc2.save(str(pdf2))
        sc_i1, n_i1, h_i1, ints_i1 = bs.toc._score_toc_page_visual(doc2[1])
        sc_i2, n_i2, h_i2, ints_i2 = bs.toc._score_toc_page_visual(doc2[2])
        self.assertTrue(h_i1)
        self.assertTrue(h_i2)
        self.assertEqual(ints_i1, [25, 50, 75, 100, 125])
        self.assertEqual(ints_i2, [165, 190, 215, 240, 265])
        rows_pf = bs.toc._extract_visual_rows(doc2[3])
        self.assertEqual({r["col_id"] for r in rows_pf}, {1, 2})
        self.assertTrue(any(r["col_id"] == 2 and r["trailing_page"] == "A-1" for r in rows_pf))
        self.assertTrue(any(r["col_id"] == 2 and r["trailing_page"] == "I-1" for r in rows_pf))
        doc2.close()

        # 3. 2-up landscape spread (Left=Copyright prose, Right=Left-numbered TOC with quoted titles)
        #    + Unnumbered hyperlinked "Table of Content" using internal LINK_GOTO (KeysToRome pattern)
        pdf3 = self.root / "input" / "toc_spread_and_hyperlinks.pdf"
        doc3 = pymupdf.open()
        sp = doc3.new_page(width=960, height=700)
        for i in range(10):
            sp.insert_text((40, 100 + i * 24), "This work is provided online as open access under Creative Commons attribution license terms.", fontsize=9.0)
        sp.insert_text((530, 80), "Table of Contents", fontsize=14.0, fontname="hebo")
        spread_items = [
            ("07", "Acknowledgements"), ("17", "Actions"), ("19", '"Crossing Bodies: Postcolonial Visions"'),
            ("37", '"The Memory of the Sea"'), ("67", "Rethinking Museums"), ("115", "Research by Design"),
        ]
        for i, (pg_s, title_s) in enumerate(spread_items):
            sp.insert_text((530, 130 + i * 28), f"{pg_s}   {title_s}", fontsize=9.5)
        doc3.save(str(pdf3))
        sc_sp, n_sp, h_sp, ints_sp = bs.toc._score_toc_page_visual(doc3[0])
        self.assertTrue(h_sp)
        self.assertGreaterEqual(n_sp, 6)
        self.assertEqual(ints_sp, [7, 17, 19, 37, 67, 115])
        doc3.close()

        pdf4 = self.root / "input" / "toc_hyperlinked_unnumbered.pdf"
        doc4 = pymupdf.open()
        _add_text_page(doc4, heading="Cover")
        doc4.new_page(width=595, height=842)
        for _ in range(45):
            _add_text_page(doc4, body="Catalog item description.")
        ph = doc4[1]
        ph.insert_text((200, 60), "Table of Content", fontsize=16.0, fontname="hebo")
        link_targets = [5, 8, 12, 16, 20, 24, 28, 33, 38, 42]
        for idx, t_pg in enumerate(link_targets):
            yy = 110 + idx * 24
            ph.insert_text((80, yy), f"Section {idx + 1}: Exhibition Gallery Overview", fontsize=10.5)
            ph.insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(78, yy - 12, 340, yy + 4), "page": t_pg - 1})
        doc4.save(str(pdf4))
        det4 = bs.toc._detect_printed_toc_pages(doc4)
        self.assertEqual(det4, [2])
        blks4, _ = bs.toc._extract_bounded_pages_text(doc4, det4)
        self.assertIn("[pdf p.5]", blks4[0]["text"])
        self.assertIn("[pdf p.42]", blks4[0]["text"])
        doc4.close()

    def test_toc_blank_verso_1line_tail_brief_full_split_and_midbook_garbled_opener(self) -> None:
        # 1. Brief Contents (p.3) + Full Contents (p.4-5) + 1-line tail (p.6) + blank "Contents" verso (p.7)
        pdf1 = self.root / "input" / "toc_brief_full_1line_blankverso.pdf"
        doc1 = pymupdf.open()
        _add_text_page(doc1, heading="Cover")  # p.1
        _add_text_page(doc1, body="Copyright")  # p.2
        brief_txt = "\n".join(
            [
                "Chapter 1: Getting Started ......................... 1",
                "Chapter 2: Core Workflow ........................... 80",
                "Chapter 3: Advanced Tuning ......................... 180",
                "Appendix A: Reference .............................. 290",
            ]
        )
        _add_text_page(doc1, heading="Brief Contents", body=brief_txt)  # p.3
        full_p4 = "\n".join(
            [
                "Chapter 1: Getting Started ......................... 1",
                "1.1 Installation ................................... 3",
                "1.2 Configuration .................................. 18",
                "Chapter 2: Core Workflow ........................... 80",
                "2.1 Daily Commands ................................. 85",
            ]
        )
        _add_text_page(doc1, heading="Contents", body=full_p4)  # p.4
        full_p5 = "\n".join(
            [
                "Chapter 3: Advanced Tuning ......................... 180",
                "3.1 Profiling Tools ................................ 190",
                "3.2 Memory Optimization ............................ 230",
                "Appendix A: Reference .............................. 290",
            ]
        )
        _add_text_page(doc1, header="Contents", body=full_p5)  # p.5
        # p.6: 1-line TOC continuation tail (must NOT be silently truncated!)
        p6 = doc1.new_page(width=595, height=842)
        p6.insert_text((50, 42), "Contents", fontsize=9.0, fontname="helv")
        p6.insert_text((60, 110), "Appendix B: Additional Tables ...................... 312", fontsize=10.5, fontname="helv")
        # p.7: Blank verso carrying ONLY running header "Contents" (0 TOC lines -> must NOT be included!)
        p7 = doc1.new_page(width=595, height=842)
        p7.insert_text((50, 42), "Contents", fontsize=9.0, fontname="helv")
        for _ in range(25):
            _add_text_page(doc1, body="Standard body paragraph.")
        doc1.save(str(pdf1))
        det1 = bs.toc._detect_printed_toc_pages(doc1)
        self.assertEqual(det1, [4, 5, 6])
        doc1.close()

        # 2. Image-only / near-empty page immediately before mid-book TOC start (min_first_ints >= 50) -> garbled flag
        pdf2 = self.root / "input" / "toc_midbook_garbled_before.pdf"
        doc2 = pymupdf.open()
        _add_text_page(doc2, heading="Cover")  # p.1
        _add_text_page(doc2, body="Copyright")  # p.2
        img_pg = doc2.new_page(width=595, height=842)  # p.3: image-only missing page 1 of TOC
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False)
        pix.set_rect(pix.irect, (200, 200, 200))
        img_pg.insert_image(pymupdf.Rect(50, 50, 545, 790), pixmap=pix)
        toc_p4 = "\n".join(
            [
                "Chapter 9: Market Institutions ..................... 95",
                "Chapter 10: Property Rights ........................ 118",
                "Chapter 11: Contract Enforcement ................... 142",
                "Chapter 12: Arbitration ............................ 168",
                "Index .............................................. 210",
            ]
        )
        _add_text_page(doc2, header="Contents", body=toc_p4)  # p.4
        for _ in range(20):
            _add_text_page(doc2, body="Body text.")
        doc2.save(str(pdf2))
        garbled = bs.toc._detect_garbled_toc_adjacent_pages(doc2, [4])
        self.assertIn(3, garbled)
        doc2.close()


if __name__ == "__main__":
    unittest.main()
