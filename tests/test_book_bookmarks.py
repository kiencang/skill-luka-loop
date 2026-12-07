"""Tier 0 embedded bookmark validation, hierarchy flattening, and off-by-one snapping tests."""

from __future__ import annotations

import contextlib
import io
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


class TestBookBookmarks(BookSplitterTestBase):
    def test_bare_roman_part_detection_positive_and_negative_guards(self) -> None:
        # Positive: LaTeX-style bare Roman Parts I & II wrapping >=8p-avg chapters + lvl1 Solutions/Index
        latex_entries = [
            {"level": 1, "title": "Preface", "pdf_page": 5},
            {"level": 1, "title": "Introduction", "pdf_page": 8},
            {"level": 1, "title": "I Fundamentals", "pdf_page": 13},
            {"level": 2, "title": "Sets", "pdf_page": 15},
            {"level": 2, "title": "Logic", "pdf_page": 35},
            {"level": 2, "title": "Counting", "pdf_page": 55},
            {"level": 1, "title": "II Methods of Proof", "pdf_page": 79},
            {"level": 2, "title": "Direct Proof", "pdf_page": 81},
            {"level": 2, "title": "Contrapositive", "pdf_page": 101},
            {"level": 2, "title": "Induction", "pdf_page": 121},
            {"level": 1, "title": "Solutions", "pdf_page": 145},
            {"level": 1, "title": "Index", "pdf_page": 175},
        ]
        self.assertEqual(bs._choose_primary_level(latex_entries, total_pages=185), 2)
        primaries, _ = bs._extract_primary_and_subs(latex_entries, 2)
        plan = bs._build_split_plan(
            185,
            primaries,
            [],
            page_label_hints={
                "has_page_labels": True,
                "has_non_arabic_prefix": True,
                "arabic_start_pdf_page": 13,
                "arabic_start_printed": 1,
            },
        )
        # Front matter p.1-12; Part I (p.13-14) absorbed into Sets (p.13-34); Part II (p.79-80) into Direct Proof
        self.assertEqual((plan[0]["start_page"], plan[0]["end_page"]), (1, 12))
        self.assertEqual((plan[1]["start_page"], plan[1]["end_page"]), (13, 34))
        self.assertIn("sets", plan[1]["name"])
        direct = [p for p in plan if "direct_proof" in p["name"]][0]
        self.assertEqual((direct["start_page"], direct["end_page"]), (79, 100))
        # Solutions and Index at lvl1 must be preserved as back_matter
        self.assertEqual(plan[-2]["role"], "back_matter")
        self.assertIn("solutions", plan[-2]["name"])
        self.assertEqual(plan[-1]["role"], "back_matter")
        self.assertIn("index", plan[-1]["name"])
        self.assertEqual(sum(p["pages"] for p in plan), 185)

        # Negative guard 1: single "I Remember" chapter (no II) must NOT promote to level 2
        memoir_entries = [
            {"level": 1, "title": "I Remember Youth", "pdf_page": 5},
            {"level": 2, "title": "Early Days", "pdf_page": 6},
            {"level": 2, "title": "School Years", "pdf_page": 18},
            {"level": 1, "title": "Moving Abroad", "pdf_page": 35},
            {"level": 2, "title": "Arrival", "pdf_page": 36},
            {"level": 2, "title": "New Work", "pdf_page": 50},
            {"level": 1, "title": "Looking Back", "pdf_page": 70},
            {"level": 2, "title": "Reflections", "pdf_page": 71},
        ]
        self.assertEqual(bs._choose_primary_level(memoir_entries, total_pages=90), 1)

        # Negative guard 2: bare Roman I & II with short 3-page subsections (< 8p avg) must NOT promote
        short_sub_entries = [
            {"level": 1, "title": "I First Essay", "pdf_page": 5},
            {"level": 2, "title": "Section A", "pdf_page": 6},
            {"level": 2, "title": "Section B", "pdf_page": 9},
            {"level": 2, "title": "Section C", "pdf_page": 12},
            {"level": 1, "title": "II Second Essay", "pdf_page": 16},
            {"level": 2, "title": "Section D", "pdf_page": 17},
            {"level": 2, "title": "Section E", "pdf_page": 20},
            {"level": 2, "title": "Section F", "pdf_page": 23},
        ]
        self.assertEqual(bs._choose_primary_level(short_sub_entries, total_pages=30), 1)

    def test_mixed_level_tree_preserves_lvl1_chapter1_and_supports_8_plus_parts(self) -> None:
        # Case A: Mixed-level tree (MIT Press style: L1 "1 Introduction" with L2 subsections BEFORE bare Roman Part I)
        mixed = [
            {"level": 1, "title": "Preface", "pdf_page": 10},
            {"level": 1, "title": "1 Introduction", "pdf_page": 15},
            {"level": 2, "title": "1.1 Overview", "pdf_page": 15},
            {"level": 2, "title": "1.2 Supervised Learning", "pdf_page": 18},
            {"level": 2, "title": "1.3 Unsupervised Learning", "pdf_page": 25},
            {"level": 1, "title": "I Foundations", "pdf_page": 35},
            {"level": 2, "title": "2 Probability", "pdf_page": 37},
            {"level": 2, "title": "3 Statistics", "pdf_page": 60},
            {"level": 2, "title": "4 Linear Algebra", "pdf_page": 85},
            {"level": 1, "title": "II Linear Models", "pdf_page": 115},
            {"level": 2, "title": "5 Regression", "pdf_page": 117},
            {"level": 2, "title": "6 Classification", "pdf_page": 145},
            {"level": 2, "title": "7 Generalized Models", "pdf_page": 175},
            {"level": 1, "title": "Index", "pdf_page": 205},
        ]
        self.assertEqual(bs._choose_primary_level(mixed, total_pages=220), 2)
        primaries, subs = bs._extract_primary_and_subs(mixed, 2)
        p_titles = [p["title"] for p in primaries]
        # Chapter 1 must remain intact as a single chapter; its 1.1..1.3 children belong in subs!
        self.assertIn("1 Introduction", p_titles)
        self.assertNotIn("1.1 Overview", p_titles)
        self.assertNotIn("1.2 Supervised Learning", p_titles)
        self.assertIn("1.1 Overview", [s["title"] for s in subs])
        self.assertIn("2 Probability", p_titles)
        self.assertIn("Index", p_titles)

        # Case B: Massive 8-Part manual (13 L1 entries total: Doc Title, Contents, Preface, Part I..VIII, Bib, Index)
        pg_entries = [
            {"level": 1, "title": "Manual Documentation", "pdf_page": 1},
            {"level": 1, "title": "Table of Contents", "pdf_page": 3},
            {"level": 1, "title": "Preface", "pdf_page": 20},
        ]
        cur_p = 30
        for part_i, rom in enumerate(["I", "II", "III", "IV", "V", "VI", "VII", "VIII"], 1):
            pg_entries.append({"level": 1, "title": f"Part {rom}. Section Group {part_i}", "pdf_page": cur_p})
            cur_p += 2
            for ch_j in range(1, 4):
                pg_entries.append({"level": 2, "title": f"Chapter {(part_i - 1) * 3 + ch_j}. Topic", "pdf_page": cur_p})
                cur_p += 25
        pg_entries.append({"level": 1, "title": "Bibliography", "pdf_page": cur_p})
        pg_entries.append({"level": 1, "title": "Index", "pdf_page": cur_p + 5})
        self.assertEqual(bs._choose_primary_level(pg_entries, total_pages=cur_p + 20), 2)

    def test_spelled_out_part_words_promote_level2_and_preserve_front_back(self) -> None:
        entries = [
            {"level": 1, "title": "Preface", "pdf_page": 10},
            {"level": 1, "title": "Part One", "pdf_page": 15},
            {"level": 2, "title": "Category Basics", "pdf_page": 17},
            {"level": 2, "title": "Types and Functions", "pdf_page": 30},
            {"level": 2, "title": "Functors", "pdf_page": 45},
            {"level": 1, "title": "Part Two", "pdf_page": 65},
            {"level": 2, "title": "Limits", "pdf_page": 67},
            {"level": 2, "title": "Yoneda Lemma", "pdf_page": 85},
            {"level": 1, "title": "Part Three", "pdf_page": 105},
            {"level": 2, "title": "Adjunctions", "pdf_page": 107},
            {"level": 2, "title": "Monads", "pdf_page": 125},
            {"level": 1, "title": "Appendices", "pdf_page": 145},
            {"level": 2, "title": "Index", "pdf_page": 146},
        ]
        self.assertEqual(bs._choose_primary_level(entries, total_pages=155), 2)
        primaries, _ = bs._extract_primary_and_subs(entries, 2)
        plan = bs._build_split_plan(155, primaries, [])
        self.assertEqual(plan[0]["name"], "00_front_matter")
        self.assertEqual((plan[0]["start_page"], plan[0]["end_page"]), (1, 14))
        # Part One divider (p.15-16) absorbed cleanly into first chapter "Category Basics" (p.15-29)
        self.assertEqual((plan[1]["start_page"], plan[1]["end_page"]), (15, 29))
        self.assertIn("category_basics", plan[1]["name"])
        self.assertEqual(plan[-1]["role"], "back_matter")
        self.assertEqual((plan[-1]["start_page"], plan[-1]["end_page"]), (145, 155))

    def test_snap_off_by_one_and_duplicate_back_matter_bookmarks_with_guard(self) -> None:
        pdf = self.root / "input" / "latex_offby1.pdf"
        doc = pymupdf.open()
        for p in range(1, 22):
            pg = doc.new_page(width=595, height=842)
            if p <= 9:
                pg.insert_text(
                    (50, 100),
                    f"Chapter 1 Body prose content on page {p}. " + ("More text about algebra. " * 6),
                    fontsize=10.5,
                    fontname="helv",
                )
            elif p in (10, 11, 12, 13):
                pg.insert_text((50, 95), "Glossary" if p == 10 else f"Glossary terms page {p}", fontsize=14.0 if p == 10 else 10.5, fontname="hebo" if p == 10 else "helv")
            elif p in (14, 15, 16, 17):
                pg.insert_text((50, 95), "Index" if p == 14 else f"Index entries page {p}", fontsize=15.0 if p == 14 else 10.5, fontname="hebo" if p == 14 else "helv")
            elif p in (18, 19):
                pg.insert_text((50, 95), "Bibliography" if p == 18 else "References continued", fontsize=15.0 if p == 18 else 10.5, fontname="hebo" if p == 18 else "helv")
            elif p == 20:
                pg.insert_text((50, 95), "Colophon", fontsize=14.0, fontname="hebo")
            else:
                pg.insert_text((50, 95), "Final blank/notes page", fontsize=10.0, fontname="helv")
        # Classic LaTeX hyperref bugs: Appendices anchored on last Ch.1 page (p.9),
        # Index & Bibliography BOTH anchored on p.12 (Glossary!), while Colophon is already right (p.20).
        doc.set_toc(
            [
                [1, "Chapter 1 Foundations", 1],
                [1, "Appendices", 9],
                [2, "Glossary", 10],
                [1, "Index", 12],
                [1, "Bibliography", 12],
                [1, "Colophon", 20],
            ]
        )
        doc.save(str(pdf))
        doc.close()

        with contextlib.redirect_stdout(io.StringIO()):
            info = bs.inspect_book(pdf, repo_root=self.root)
        by_title = {p["title"]: p["start_page"] for p in info["suggested_plan"]}
        self.assertEqual(by_title["Chapter 1 Foundations"], 1)
        self.assertEqual(by_title["Appendices"], 10)
        self.assertEqual(by_title["Index"], 14)
        self.assertEqual(by_title["Bibliography"], 18)
        self.assertEqual(by_title["Colophon"], 20)

    def test_demote_repeated_chapter_end_exercises_and_keep_single_back_sections(self) -> None:
        entries = [
            {"level": 1, "title": "Part I Core", "pdf_page": 10},
            {"level": 2, "title": "1 Linear Algebra", "pdf_page": 12},
            {"level": 2, "title": "Exercises", "pdf_page": 45},
            {"level": 2, "title": "2 Analytic Geometry", "pdf_page": 50},
            {"level": 2, "title": "Exercises", "pdf_page": 82},
            {"level": 2, "title": "3 Vector Calculus", "pdf_page": 85},
            {"level": 2, "title": "Exercises", "pdf_page": 118},
            {"level": 1, "title": "Part II Applied", "pdf_page": 122},
            {"level": 2, "title": "4 Regression", "pdf_page": 124},
            {"level": 2, "title": "Chapter 5: Exercises", "pdf_page": 150},  # numbered -> MUST keep!
            {"level": 1, "title": "Conclusion", "pdf_page": 175},  # single occurrence -> MUST keep!
            {"level": 1, "title": "Further Reading", "pdf_page": 176},  # single occurrence -> MUST keep!
            {"level": 1, "title": "Index", "pdf_page": 182},
        ]
        self.assertEqual(bs._choose_primary_level(entries, total_pages=190), 2)
        primaries, subs = bs._extract_primary_and_subs(entries, 2)
        p_titles = [p["title"] for p in primaries]
        self.assertNotIn("Exercises", p_titles)
        self.assertIn("Chapter 5: Exercises", p_titles)
        self.assertIn("Conclusion", p_titles)
        self.assertIn("Further Reading", p_titles)
        self.assertEqual(sum(1 for s in subs if s["title"] == "Exercises"), 3)

    def test_phantom_bookdown_appendix_dropped_while_real_appendix_kept(self) -> None:
        pdf = self.root / "input" / "bookdown_phantom_app.pdf"
        doc = pymupdf.open()
        for p in range(1, 26):
            pg = doc.new_page(width=595, height=842)
            if p == 15:
                pg.insert_text((50, 95), "6.5 Publishers", fontsize=13.0, fontname="hebo")
                pg.insert_text((50, 125), "Final section of Chapter 6 Publishing prose.", fontsize=10.5, fontname="helv")
            elif p == 19:
                pg.insert_text((50, 95), "A Software Tools", fontsize=15.0, fontname="hebo")
            elif p == 22:
                pg.insert_text((50, 95), "Appendix B Reference", fontsize=15.0, fontname="hebo")
            else:
                pg.insert_text(
                    (50, 100),
                    f"Body page {p} narrative paragraph content for standard book splitting verification.",
                    fontsize=10.5,
                    fontname="helv",
                )
        # Phantom R Bookdown `# (APPENDIX) Appendix {-}` anchored on p.15 (same page as L2 6.5 Publishers!)
        doc.set_toc(
            [
                [1, "Chapter 1 Intro", 1],
                [1, "Chapter 6 Publishing", 10],
                [2, "6.5 Publishers", 15],
                [1, "Appendix", 15],
                [1, "Software Tools", 19],
                [1, "Appendix B Reference", 22],
            ]
        )
        doc.save(str(pdf))
        doc.close()

        with contextlib.redirect_stdout(io.StringIO()):
            info = bs.inspect_book(pdf, repo_root=self.root)
        by_t = {p["title"]: (p["start_page"], p["end_page"]) for p in info["suggested_plan"]}
        self.assertNotIn("Appendix", by_t)
        self.assertEqual(by_t["Chapter 6 Publishing"], (10, 18))
        self.assertEqual(by_t["Software Tools"], (19, 21))
        self.assertEqual(by_t["Appendix B Reference"], (22, 25))

    def test_real_pretext_appendices_wrapper_preserved_and_back_matter_role(self) -> None:
        pdf = self.root / "input" / "pretext_real_appendices.pdf"
        doc = pymupdf.open()
        for p in range(1, 51):
            pg = doc.new_page(width=595, height=842)
            if p == 25:
                pg.insert_text((50, 90), "Appendix A", fontsize=15.0, fontname="hebo")
                pg.insert_text((50, 115), "Selected Hints", fontsize=13.0, fontname="hebo")
                pg.insert_text(
                    (50, 145),
                    "Solutions and hints for exercises in the preceding chapters of this textbook.",
                    fontsize=10.5,
                    fontname="helv",
                )
            elif p == 45:
                pg.insert_text((50, 90), "Index", fontsize=15.0, fontname="hebo")
                pg.insert_text(
                    (50, 120),
                    "additive principle, 12; graph theory, 18; recurrence relations, 22.",
                    fontsize=10.5,
                    fontname="helv",
                )
            else:
                pg.insert_text(
                    (50, 100),
                    f"Body page {p} narrative paragraph content for PreTeXt book splitting verification.",
                    fontsize=10.5,
                    fontname="helv",
                )
        # PreTeXt pattern: L1 "Appendices" at p.25 owns its own L2 "Selected Hints" at p.25 (20p span)
        # followed by L1 "Back Matter" at p.45 wrapping L2 "Index".
        doc.set_toc(
            [
                [1, "Chapter 1 Logic", 1],
                [1, "Chapter 2 Additional Topics", 15],
                [2, "2.1 Generating Functions", 15],
                [1, "Appendices", 25],
                [2, "Selected Hints", 25],
                [2, "Selected Solutions", 35],
                [1, "Back Matter", 45],
                [2, "Index", 45],
            ]
        )
        doc.save(str(pdf))
        doc.close()

        with contextlib.redirect_stdout(io.StringIO()):
            info = bs.inspect_book(pdf, repo_root=self.root)
        by_t = {p["title"]: (p["start_page"], p["end_page"], p["role"]) for p in info["suggested_plan"]}
        self.assertEqual(by_t["Chapter 2 Additional Topics"], (15, 24, "chapter"))
        self.assertEqual(by_t["Appendices"], (25, 44, "back_matter"))
        self.assertEqual(by_t["Back Matter"], (45, 50, "back_matter"))

    def test_case2_snap_preserves_multiline_and_top_margin_appendices_while_snapping_bare_wrapper(self) -> None:
        pdf = self.root / "input" / "appendix_case2_guards.pdf"
        doc = pymupdf.open()
        for p in range(1, 41):
            pg = doc.new_page(width=595, height=842)
            if p == 18:
                # OpenStax-style 2-line Appendix D right on p.18 with an L2 subsection on p.19
                pg.insert_text((50, 75), "APPENDIX D", fontsize=15.0, fontname="hebo")
                pg.insert_text((50, 100), "The Expenditure-Output Model", fontsize=13.0, fontname="hebo")
                pg.insert_text((50, 135), "Appendix D introduction paragraph explaining Keynesian cross.", fontsize=10.5)
            elif p == 24:
                # AsciiDoc-style narrow top-margin heading at y0=0.043 (y=36pt on 842pt page) with L2 on p.26
                pg.insert_text((50, 36), "Appendix C: Git Commands", fontsize=16.0, fontname="hebo")
                pg.insert_text((50, 85), "Overview of Git commands organized by workflow topic.", fontsize=10.5)
            elif p == 33:
                # Bare "Appendices" wrapper sitting on last prose page of previous chapter before child "Index" on p.34
                pg.insert_text(
                    (50, 100),
                    "Final concluding paragraph of the last chapter discussing monads and categories in detail.",
                    fontsize=10.5,
                )
            elif p == 34:
                pg.insert_text((50, 95), "Index", fontsize=15.0, fontname="hebo")
                pg.insert_text((50, 130), "category, 12; functor, 18; monad, 25; natural transformation, 30.", fontsize=10.5)
            else:
                pg.insert_text(
                    (50, 100),
                    f"Body page {p} narrative text for multi-line appendix and wrapper snapping verification.",
                    fontsize=10.5,
                )
        doc.set_toc(
            [
                [1, "Chapter 1 Intro", 1],
                [1, "Appendix D The Expenditure-Output Model", 18],
                [2, "Building the Schedule", 19],
                [1, "Appendix C: Git Commands", 24],
                [2, "Getting Projects", 26],
                [1, "Appendices", 33],
                [2, "Index", 34],
            ]
        )
        doc.save(str(pdf))
        doc.close()

        with contextlib.redirect_stdout(io.StringIO()):
            info = bs.inspect_book(pdf, repo_root=self.root)
        by_t = {p["title"]: (p["start_page"], p["end_page"]) for p in info["suggested_plan"]}
        # MUST NOT push Appendix D (p.18) or Appendix C (p.24) forward onto their L2 children!
        self.assertEqual(by_t["Appendix D The Expenditure-Output Model"], (18, 23))
        self.assertEqual(by_t["Appendix C: Git Commands"], (24, 33))
        # Bare wrapper "Appendices" sitting on prose p.33 with first child on p.34 MUST still snap 33 -> 34!
        self.assertEqual(by_t["Appendices"], (34, 40))

    def test_word_internal_and_acrobat_filename_bookmarks_rejected_to_tier1(self) -> None:
        # 1. Heavy MS Word _Hlk/_Ref pollution + missing tail (UNDP HDR pattern) -> rejected
        word_toc = [
            [1, "_Hlk158371968", 95],
            [1, "_Hlk191554727", 151],
            [1, "_Ref190158901", 191],
            [1, "_Hlk193964962", 232],
            [1, "Section A", 26],
            [1, "Section B", 80],
            [1, "Section C", 140],
            [1, "Section D", 190],
        ]
        ok_w, _, _ = bs.toc._validate_embedded_toc(word_toc, 324)
        self.assertFalse(ok_w)

        # 2. Acrobat Combine-Files production filenames (Open Humanities pattern) -> rejected
        acro_toc = [
            [1, "Book_Cover-Front.pdf", 1],
            [1, "6x9_blank-page_pdfx1-complient", 2],
            [1, "Book_Interior-Screen", 3],
            [1, "Book_Cover-Back", 181],
        ]
        ok_a, _, _ = bs.toc._validate_embedded_toc(acro_toc, 181)
        self.assertFalse(ok_a)

    def test_auxiliary_boxes_figures_tables_subtrees_stripped_cleanly(self) -> None:
        # World Bank pattern: real chapters + trailing out-of-order BOXES/FIGURES/TABLES subtrees
        wb_toc = [
            [1, "Cover", 1],
            [1, "Contents", 6],
            [1, "Overview", 20],
            [1, "1. State of Equality", 55],
            [1, "2. Endowments", 83],
            [1, "3. Opportunity", 125],
            [1, "Bibliography", 196],
            [1, "FIGURES", 23],
            [2, "Figure 1.1", 23],
            [1, "BOXES", 59],
            [2, "Box 1.1", 59],
            [1, "TABLES", 91],
            [2, "Table 2.1", 91],
        ]
        ok, cleaned, pri = bs.toc._validate_embedded_toc(wb_toc, 224)
        self.assertTrue(ok)
        self.assertEqual(pri, 1)
        titles = [e["title"] for e in cleaned]
        self.assertNotIn("FIGURES", titles)
        self.assertNotIn("BOXES", titles)
        self.assertNotIn("TABLES", titles)
        self.assertNotIn("Box 1.1", titles)
        self.assertIn("1. State of Equality", titles)
        self.assertIn("Bibliography", titles)

    def test_single_root_wrapper_section_roman_promotion_and_split_bookmarks(self) -> None:
        # 1. Single root book wrapper (Moby-Dick pattern: avg_lvl2 < 8p) MUST descend & drop root wrapper
        root_entries = [{"level": 1, "title": "Moby Dick", "pdf_page": 1}] + [
            {"level": 2, "title": f"Chapter {i}", "pdf_page": 3 + (i - 1) * 6} for i in range(1, 25)
        ]
        self.assertEqual(bs._choose_primary_level(root_entries, total_pages=160), 2)
        prims, _ = bs._extract_primary_and_subs(root_entries, 2)
        self.assertEqual(prims[0]["title"], "Chapter 1")
        plan = bs._build_split_plan(160, prims, [])
        self.assertEqual((plan[0]["name"], plan[0]["start_page"], plan[0]["end_page"]), ("00_front_matter", 1, 2))
        self.assertEqual(plan[1]["start_page"], 3)

        # 2. Section 1..5 wrapping short 1.01..5.04 checklists (FJC Benchbook pattern) stays level 1
        fjc_entries = []
        p_cur = 7
        for s in range(1, 6):
            fjc_entries.append({"level": 1, "title": f"Section {s}—Procedures", "pdf_page": p_cur})
            for sub in range(1, 6):
                fjc_entries.append({"level": 2, "title": f"{s}.{sub:02d} Checklist item", "pdf_page": p_cur})
                p_cur += 4
        self.assertEqual(bs._choose_primary_level(fjc_entries, total_pages=120), 1)

        # 3. Bare Roman Parts I/II/III with >12 total lvl1 (due to front/back matter) still promotes to lvl2
        cup_entries = [
            {"level": 1, "title": t, "pdf_page": idx + 1}
            for idx, t in enumerate(["Cover", "Half-title", "Title page", "Copyright", "Dedication", "Epigraph", "Contents", "Preface"])
        ] + [
            {"level": 1, "title": "1 Intro Essay", "pdf_page": 15},
            {"level": 1, "title": "I First Part", "pdf_page": 23},
            {"level": 2, "title": "2 Alpha", "pdf_page": 25},
            {"level": 2, "title": "3 Beta", "pdf_page": 38},
            {"level": 1, "title": "II Second Part", "pdf_page": 55},
            {"level": 2, "title": "4 Gamma", "pdf_page": 57},
            {"level": 2, "title": "5 Delta", "pdf_page": 72},
            {"level": 1, "title": "III Third Part", "pdf_page": 90},
            {"level": 2, "title": "6 Epsilon", "pdf_page": 92},
            {"level": 2, "title": "7 Zeta", "pdf_page": 108},
            {"level": 1, "title": "Acknowledgments", "pdf_page": 122},
            {"level": 1, "title": "Further Reading", "pdf_page": 124},
            {"level": 1, "title": "Index", "pdf_page": 126},
        ]
        self.assertEqual(bs._choose_primary_level(cup_entries, total_pages=130), 2)

        # 4. Split-line same-page bookmarks ("Chapter 1" + "What Is Marketing?") merge titles cleanly
        saylor_entries = [
            {"level": 1, "title": "Chapter 1", "pdf_page": 3},
            {"level": 1, "title": "What Is Marketing?", "pdf_page": 3},
            {"level": 1, "title": "Chapter 2", "pdf_page": 29},
            {"level": 1, "title": "Strategic Planning", "pdf_page": 29},
        ]
        sp_prims, _ = bs._extract_primary_and_subs(saylor_entries, 1)
        self.assertEqual([e["title"] for e in sp_prims], ["Chapter 1: What Is Marketing?", "Chapter 2: Strategic Planning"])

    def test_split_label_part_promotion_and_unlabeled_gap2_part_dividers_with_guards(self) -> None:
        # 1. Split label+title ("Part I" in label, topic in title) promotes L1 -> L2 via _entry_full_title
        split_part_entries = [
            {"level": 1, "label": "", "title": "Preface", "printed_page": "v"},
            {"level": 1, "label": "Part I", "title": "Foundations", "printed_page": "1"},
            {"level": 2, "label": "Chapter 1", "title": "Core Definitions", "printed_page": "3"},
            {"level": 2, "label": "Chapter 2", "title": "Formal Models", "printed_page": "25"},
            {"level": 1, "label": "Part II", "title": "Applications", "printed_page": "55"},
            {"level": 2, "label": "Chapter 3", "title": "Systems Design", "printed_page": "57"},
            {"level": 2, "label": "Chapter 4", "title": "Case Studies", "printed_page": "85"},
            {"level": 1, "label": "", "title": "Bibliography", "printed_page": "120"},
        ]
        self.assertEqual(bs.toc._choose_primary_level(split_part_entries, total_pages=140), 2)
        prims, _ = bs.toc._extract_primary_and_subs(split_part_entries, 2)
        div_titles = [e["title"] for e in prims if e.get("is_part_divider")]
        self.assertEqual(div_titles, ["Foundations", "Applications"])

        # 2. 1-2 body containers with colon/dot-spaced numbered L2 chapters ("Section 1: ...", "Chapter 1. ...")
        colon_container = [
            {"level": 1, "label": "", "title": "Foreword", "printed_page": "iii"},
            {"level": 1, "label": "", "title": "Synthesis Overview", "printed_page": "1"},
            {"level": 1, "label": "", "title": "Main Sections", "printed_page": "35"},
            {"level": 2, "label": "", "title": "Section 1: Introduction", "printed_page": "37"},
            {"level": 2, "label": "", "title": "Section 2: Current Trends", "printed_page": "55"},
            {"level": 2, "label": "", "title": "Section 3: Future Projections", "printed_page": "81"},
            {"level": 2, "label": "", "title": "Section 4: Policy Options", "printed_page": "107"},
            {"level": 1, "label": "", "title": "Collaborators", "printed_page": "140"},
            {"level": 1, "label": "", "title": "Annexes", "printed_page": "142"},
        ]
        self.assertEqual(bs.toc._choose_primary_level(colon_container, total_pages=160), 2)

        # 3. Unlabeled 2-page Part dividers (recto Part page + blank verso, gap==2) promote L1 -> L2
        unlabeled_parts = [
            {"level": 1, "title": "Contents", "pdf_page": 3},
            {"level": 1, "title": "Theoretical Foundations", "pdf_page": 11},
            {"level": 2, "title": "Logic and Sets", "pdf_page": 13},
            {"level": 2, "title": "Proof Methods", "pdf_page": 35},
            {"level": 1, "title": "Experimental Design", "pdf_page": 61},
            {"level": 2, "title": "Data Collection", "pdf_page": 63},
            {"level": 2, "title": "Error Analysis", "pdf_page": 89},
            {"level": 1, "title": "Applied Modeling", "pdf_page": 115},
            {"level": 2, "title": "Linear Systems", "pdf_page": 117},
            {"level": 2, "title": "Nonlinear Dynamics", "pdf_page": 141},
            {"level": 1, "title": "Index", "pdf_page": 175},
        ]
        self.assertEqual(bs.toc._choose_primary_level(unlabeled_parts, total_pages=185), 2)

        # 4. Negative guard: chapters with 1-page intro before first section (gap==1) MUST stay at level 1
        chapters_gap1 = [
            {"level": 1, "title": "Preface", "pdf_page": 5},
            {"level": 1, "title": "Vector Spaces", "pdf_page": 15},
            {"level": 2, "title": "Coordinates", "pdf_page": 16},
            {"level": 2, "title": "Subspaces", "pdf_page": 30},
            {"level": 1, "title": "Linear Maps", "pdf_page": 45},
            {"level": 2, "title": "Null Spaces", "pdf_page": 46},
            {"level": 2, "title": "Matrices", "pdf_page": 62},
            {"level": 1, "title": "Eigenvalues", "pdf_page": 81},
            {"level": 2, "title": "Invariant Subspaces", "pdf_page": 82},
            {"level": 2, "title": "Spectral Theory", "pdf_page": 98},
            {"level": 1, "title": "Index", "pdf_page": 120},
        ]
        self.assertEqual(bs.toc._choose_primary_level(chapters_gap1, total_pages=128), 1)

        # 5. Negative guard: explicit "Chapter N" L1 nodes with gap==2 MUST stay at level 1
        explicit_chapters_gap2 = [
            {"level": 1, "title": "Chapter 1: Foundations", "pdf_page": 11},
            {"level": 2, "title": "Basic Concepts", "pdf_page": 13},
            {"level": 2, "title": "Core Theorems", "pdf_page": 29},
            {"level": 1, "title": "Chapter 2: Methods", "pdf_page": 47},
            {"level": 2, "title": "Algorithms", "pdf_page": 49},
            {"level": 2, "title": "Benchmarks", "pdf_page": 65},
            {"level": 1, "title": "Chapter 3: Synthesis", "pdf_page": 83},
            {"level": 2, "title": "Evaluation", "pdf_page": 85},
            {"level": 2, "title": "Outlook", "pdf_page": 101},
            {"level": 1, "title": "Chapter 4: Future Work", "pdf_page": 119},
            {"level": 2, "title": "Open Problems", "pdf_page": 121},
            {"level": 2, "title": "Summary", "pdf_page": 137},
        ]
        self.assertEqual(bs.toc._choose_primary_level(explicit_chapters_gap2, total_pages=155), 1)

    def test_back_wrapper_unwrapping_and_role_inheritance_with_guards(self) -> None:
        # 1. Part->Chapter book (primary_lvl=2): bare L1 "Appendices" / "Dissenting Statements" unwraps & tags role
        entries_p2 = [
            {"level": 1, "title": "Part I Foundations", "pdf_page": 10},
            {"level": 2, "title": "Chapter 1 Basics", "pdf_page": 12},
            {"level": 2, "title": "Chapter 2 Logic", "pdf_page": 35},
            {"level": 1, "title": "Part II Applications", "pdf_page": 60},
            {"level": 2, "title": "Chapter 3 Proofs", "pdf_page": 62},
            {"level": 2, "title": "Chapter 4 Models", "pdf_page": 90},
            {"level": 1, "title": "Appendices", "pdf_page": 120},
            {"level": 2, "title": "A Symbolic notation", "pdf_page": 122},
            {"level": 2, "title": "B Proof systems", "pdf_page": 132},
            {"level": 2, "title": "Glossary", "pdf_page": 145},
            {"level": 1, "title": "Dissenting Statements", "pdf_page": 155},
            {"level": 2, "title": "By Member Alpha", "pdf_page": 156},
            {"level": 2, "title": "By Member Beta", "pdf_page": 170},
        ]
        plvl = bs.toc._choose_primary_level(entries_p2, total_pages=185)
        self.assertEqual(plvl, 2)
        prims, _ = bs.toc._extract_primary_and_subs(entries_p2, plvl)
        by_t = {e["title"]: e for e in prims}
        for child_t in ("A Symbolic notation", "B Proof systems", "Glossary", "By Member Alpha", "By Member Beta"):
            self.assertIn(child_t, by_t)
            self.assertEqual(by_t[child_t].get("role"), "back_matter")

        # 2. Single-root wrapper (L1 Book -> L2 Annexes -> L3 Annex A..C): unwraps L2 Annexes cleanly
        entries_root = [
            {"level": 1, "title": "Annual Outlook", "pdf_page": 1},
            {"level": 2, "title": "Chapter 1 Summary", "pdf_page": 10},
            {"level": 2, "title": "Chapter 2 Trends", "pdf_page": 40},
            {"level": 2, "title": "Annexes", "pdf_page": 80},
            {"level": 3, "title": "Annex A: Tables", "pdf_page": 82},
            {"level": 3, "title": "Annex B: Methodology", "pdf_page": 95},
            {"level": 3, "title": "Annex C: Definitions", "pdf_page": 110},
        ]
        prims_r, _ = bs.toc._extract_primary_and_subs(entries_root, 2)
        by_tr = {e["title"]: e for e in prims_r}
        self.assertIn("Annex A: Tables", by_tr)
        self.assertIn("Annex C: Definitions", by_tr)
        self.assertEqual(by_tr["Annex A: Tables"].get("role"), "back_matter")

        # 3. primary_lvl=1 with explicit lettered Appendix/Annex children unwraps; non-lettered stays wrapped
        entries_p1_lettered = [
            {"level": 1, "title": "Chapter 1 Intro", "pdf_page": 10},
            {"level": 1, "title": "Chapter 2 Body", "pdf_page": 40},
            {"level": 1, "title": "Appendices", "pdf_page": 80},
            {"level": 2, "title": "Appendix A. Country Groups", "pdf_page": 81},
            {"level": 2, "title": "B. Modelled Estimates", "pdf_page": 90},
            {"level": 2, "title": "C. Indicator Tables", "pdf_page": 100},
        ]
        prims_p1, _ = bs.toc._extract_primary_and_subs(entries_p1_lettered, 1)
        self.assertIn("B. Modelled Estimates", {e["title"] for e in prims_p1})

        entries_p1_non_lettered = [
            {"level": 1, "title": "Chapter 1 Intro", "pdf_page": 10},
            {"level": 1, "title": "Chapter 2 Body", "pdf_page": 40},
            {"level": 1, "title": "Appendices", "pdf_page": 80},
            {"level": 2, "title": "Selected Hints", "pdf_page": 80},
            {"level": 2, "title": "Selected Solutions", "pdf_page": 95},
        ]
        prims_p1_nl, _ = bs.toc._extract_primary_and_subs(entries_p1_non_lettered, 1)
        self.assertNotIn("Selected Solutions", {e["title"] for e in prims_p1_nl})

        # 4. Unwrapped bare "Appendices" divider anchored on last prose page p before L2 children at p+1 snaps p->p+1,
        #    while a real standalone "Appendices" divider page stays at p.
        pdf_snap = self.root / "input" / "unwrapped_back_div_snap.pdf"
        doc_s = pymupdf.open()
        for p in range(1, 31):
            if p == 24:
                _add_text_page(
                    doc_s,
                    body=(
                        "Concluding dense prose paragraph of the final chapter discussing morphisms, limits, "
                        "colimits, and adjunctions in full detail across categorical structures and diagrams."
                    ),
                )
            elif p == 25:
                _add_text_page(doc_s, heading="Index", body="adjunction, 12; functor, 18; monad, 24.")
            elif p == 28:
                _add_text_page(doc_s, heading="Colophon", body="Typeset in clean serif font.")
            else:
                _add_text_page(doc_s, heading=f"Chapter page {p}", body="Body narrative text for chapter page.")
        doc_s.set_toc(
            [
                [1, "Part I Foundations", 1],
                [2, "Chapter 1 Categories", 2],
                [2, "Chapter 2 Monads", 13],
                [1, "Appendices", 24],
                [2, "Index", 25],
                [2, "Colophon", 28],
            ]
        )
        doc_s.save(str(pdf_snap))
        doc_s.close()
        with contextlib.redirect_stdout(io.StringIO()):
            info_s = bs.inspect_book(pdf_snap, repo_root=self.root)
        back_s = [p for p in info_s["suggested_plan"] if p["role"] == "back_matter"]
        self.assertTrue(back_s)
        self.assertEqual(back_s[0]["start_page"], 25)

        # 5. Tier 1 DP must NOT double-count native Arabic PageLabels (`lbl_score=2.5` when `expected_p` exists):
        #    a crisp heading on p.24 overrides an off-by-1 TOC typo pointing to dense prose p.23 (even with PageLabel).
        pdf_lbl = self.root / "input" / "arabic_label_typo_override.pdf"
        doc_sh = pymupdf.open()
        for p in range(1, 31):
            pr = p - 4
            if p == 5:
                _add_text_page(doc_sh, heading="1 Foundations", body="Opening chapter body.", footer=str(pr))
            elif p == 15:
                _add_text_page(doc_sh, heading="2 Instrumentation", body="Second chapter body.", footer=str(pr))
            elif p == 23:
                pg_sh = doc_sh.new_page(width=595, height=842)
                for k in range(12):
                    pg_sh.insert_text(
                        (50, 90 + k * 24),
                        f"Dense concluding prose line {k} summarizing detector performance and recommendations.",
                        fontsize=10.0,
                    )
                pg_sh.insert_text((290, 810), str(pr), fontsize=9.5)
            elif p == 24:
                pg_sh = doc_sh.new_page(width=595, height=842)
                pg_sh.insert_text((50, 90), "Appendices", fontsize=12.0, fontname="hebo")
                pg_sh.insert_text((50, 130), "A Glossary", fontsize=12.0, fontname="hebo")
                pg_sh.insert_text((50, 170), "ALP: Axion-like particle.", fontsize=10.0)
                pg_sh.insert_text((290, 810), str(pr), fontsize=9.5)
            elif p == 27:
                _add_text_page(doc_sh, heading="References", body="Citation list.", footer=str(pr))
            else:
                _add_text_page(doc_sh, body=f"Standard narrative page {p}.", footer=(str(pr) if pr >= 1 else ""))
        doc_sh.set_page_labels([{"startpage": 0, "prefix": "", "style": "r", "firstpagenum": 1}, {"startpage": 4, "prefix": "", "style": "D", "firstpagenum": 1}])
        doc_sh.save(str(pdf_lbl))
        t1_raw = [
            {"level": 1, "label": "1", "title": "Foundations", "printed_page": "1"},
            {"level": 1, "label": "2", "title": "Instrumentation", "printed_page": "11"},
            {"level": 1, "label": "", "title": "Appendices", "printed_page": "19"},
            {"level": 1, "label": "", "title": "References", "printed_page": "23"},
        ]
        res_sh = bs.actions._resolve_entries_on_doc(doc_sh, t1_raw, toc_pages_hint=[], max_chapter_pages=100)
        doc_sh.close()
        by_res = {e["title"]: e["pdf_page"] for e in res_sh["resolved_primaries"]}
        self.assertEqual(by_res["Appendices"], 24)
        back_sh = [p for p in res_sh["suggested_plan"] if p["role"] == "back_matter"]
        self.assertEqual(back_sh[0]["start_page"], 24)


if __name__ == "__main__":
    unittest.main()
