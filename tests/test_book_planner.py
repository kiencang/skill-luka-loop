"""Split-plan zone classification, >100p subdivision, tiny-part merging, and page conservation tests."""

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
    _make_long_chapter_book,
    _make_tier0_book,
    bs,
    pymupdf,
)


class TestBookPlanner(BookSplitterTestBase):
    def test_auto_subdivide_chapters_over_100_pages_subsections_and_headings(self) -> None:
        pdf = self.root / "input" / "mega_book.pdf"
        _make_long_chapter_book(pdf)

        with contextlib.redirect_stdout(io.StringIO()):
            info = bs.inspect_book(pdf, max_chapter_pages=100, repo_root=self.root)
        plan = info["suggested_plan"]
        self.assertEqual(sum(p["pages"] for p in plan), 375)
        # Every single part must be <= 100 pages
        for part in plan:
            self.assertLessEqual(part["pages"], 100, f"Part exceeded 100p: {part}")
        # Ch 2 (21..150, 130p) should split cleanly at subsection 2.3 (p.86)!
        ch2_parts = [p for p in plan if "numerical_methods" in p["name"]]
        self.assertEqual(len(ch2_parts), 2)
        self.assertEqual((ch2_parts[0]["start_page"], ch2_parts[0]["end_page"]), (21, 85))
        self.assertEqual((ch2_parts[1]["start_page"], ch2_parts[1]["end_page"]), (86, 150))
        self.assertEqual(ch2_parts[1]["split_basis"], "subsection")
        # Ch 3 (151..365, 215p) must split into 3 parts (ceil(215/100)=3) at headings near 222 and 294!
        ch3_parts = [p for p in plan if "industrial_applications" in p["name"]]
        self.assertEqual(len(ch3_parts), 3)
        self.assertEqual(ch3_parts[1]["start_page"], 222)
        self.assertEqual(ch3_parts[2]["start_page"], 294)

    def test_part_divider_absorbed_into_following_chapter(self) -> None:
        primaries = [
            {"title": "Part I: Theory", "pdf_page": 10},
            {"title": "Chapter 1: Basics", "pdf_page": 11},
            {"title": "Chapter 2: Practice", "pdf_page": 30},
        ]
        plan = bs._build_split_plan(50, primaries, [])
        self.assertEqual(plan[0]["name"], "00_front_matter")
        self.assertEqual((plan[0]["start_page"], plan[0]["end_page"]), (1, 9))
        # Part I (p.10) absorbed at start of Chapter 1 (p.10..29), 0 pages lost!
        self.assertEqual((plan[1]["start_page"], plan[1]["end_page"]), (10, 29))
        self.assertIn("basics", plan[1]["name"])
        self.assertEqual((plan[2]["start_page"], plan[2]["end_page"]), (30, 50))
        self.assertEqual(sum(p["pages"] for p in plan), 50)

    def test_page_conservation_rejects_gaps_overlaps_and_missing_ends(self) -> None:
        pdf = self.root / "input" / "handbook.pdf"
        _make_tier0_book(pdf)
        out_root = self.root / bs.BOOK_SPLIT_DIR

        bad_plans = [
            # Missing front matter (starts at 7 instead of 1)
            (
                [{"name": "ch1", "start_page": 7, "end_page": 34}],
                r"Page conservation failed: first part starts at page 7 instead of 1",
            ),
            # Gap between 10 and 12
            (
                [{"name": "p1", "start_page": 1, "end_page": 10}, {"name": "p2", "start_page": 12, "end_page": 34}],
                r"Page conservation failed: gap between page 10 and page 12",
            ),
            # Overlap at page 10
            (
                [{"name": "p1", "start_page": 1, "end_page": 10}, {"name": "p2", "start_page": 10, "end_page": 34}],
                r"Page conservation failed: overlap between part 1 .* and part 2",
            ),
            # Missing back matter (ends at 30 instead of 34)
            (
                [{"name": "p1", "start_page": 1, "end_page": 30}],
                r"Page conservation failed: last part ends at page 30 instead of 34",
            ),
        ]
        for idx, (bp, expected_rx) in enumerate(bad_plans):
            with self.subTest(case=idx):
                spec = self.root / "work" / f"bad_{idx}.json"
                spec.write_text(json.dumps({"parts": bp}), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, expected_rx):
                    bs.split_book(pdf, spec, out_dir=out_root, repo_root=self.root)

    def test_split_book_default_out_dir_matches_confinement(self) -> None:
        import os

        pdf = self.root / "input" / "handbook.pdf"
        _make_tier0_book(pdf)
        spec = self.root / "work" / "valid_plan.json"
        spec.write_text(
            json.dumps({"parts": [{"name": "00_all", "start_page": 1, "end_page": 34}]}),
            encoding="utf-8",
        )
        old_cwd = os.getcwd()
        os.chdir(self.root)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                res = bs.split_book(pdf, spec, repo_root=self.root)
        finally:
            os.chdir(old_cwd)
        out_dir = Path(res["out_dir"])
        self.assertTrue(out_dir.is_dir())
        self.assertEqual(out_dir.parent.resolve(), (self.root / bs.BOOK_SPLIT_DIR).resolve())

    def test_page_labels_roman_prefix_folding_and_chapter1_guard(self) -> None:
        # Positive: fold Roman-prefixed front-matter entries before Arabic 1 into 00_front_matter
        entries = [
            {"title": "List of boxes", "pdf_page": 3},
            {"title": "Introduction to the fourth edition", "pdf_page": 5},
            {"title": "Chapter 1: Main issues", "pdf_page": 8},
            {"title": "Chapter 2: Theory", "pdf_page": 24},
            {"title": "Answer Key", "pdf_page": 45},
        ]
        hints = {
            "has_page_labels": True,
            "has_non_arabic_prefix": True,
            "arabic_start_pdf_page": 8,
            "arabic_start_printed": 1,
        }
        plan = bs._build_split_plan(60, entries, [], page_label_hints=hints)
        self.assertEqual(plan[0]["name"], "00_front_matter")
        self.assertEqual((plan[0]["start_page"], plan[0]["end_page"]), (1, 7))
        self.assertIn("chapter_1", plan[1]["name"])
        self.assertEqual(plan[-1]["role"], "back_matter")

        # Negative guard: never swallow an explicit Chapter 1 even if placed before Arabic page 1
        early_ch1 = [
            {"title": "Preface", "pdf_page": 2},
            {"title": "Chapter 1: Early Start", "pdf_page": 6},
            {"title": "Chapter 2: Core", "pdf_page": 20},
        ]
        plan2 = bs._build_split_plan(60, early_ch1, [], page_label_hints=hints)
        self.assertEqual((plan2[0]["start_page"], plan2[0]["end_page"]), (1, 5))
        self.assertEqual(plan2[1]["start_page"], 6)
        self.assertIn("chapter_1", plan2[1]["name"])

    def test_front_matter_anchor_lookahead_and_chapter1_negative_guard(self) -> None:
        # Positive: Book Title + License/About Publisher BEFORE Dedication/Contents/Acknowledgments
        entries = [
            {"title": "Introduction to Psychology - 1st Edition", "pdf_page": 1},
            {"title": "Introduction to Psychology - 1st Edition", "pdf_page": 2},
            {"title": "Dedication", "pdf_page": 6},
            {"title": "Contents", "pdf_page": 7},
            {"title": "About Open Education", "pdf_page": 12},
            {"title": "Acknowledgments", "pdf_page": 15},
            {"title": "Chapter 1. Introducing Psychology", "pdf_page": 17},
            {"title": "Chapter 2. Research Methods", "pdf_page": 55},
        ]
        plan = bs._build_split_plan(200, entries, [])
        self.assertEqual(plan[0]["name"], "00_front_matter")
        self.assertEqual((plan[0]["start_page"], plan[0]["end_page"]), (1, 16))
        self.assertEqual(plan[1]["start_page"], 17)
        self.assertIn("chapter_1", plan[1]["name"])

        # Negative guard 1: NEVER swallow Chapter 1 even if a front-matter-like title appears after it
        ch1_first = [
            {"title": "My Book Title", "pdf_page": 1},
            {"title": "Chapter 1: Core Theory", "pdf_page": 6},
            {"title": "About the Author", "pdf_page": 20},
            {"title": "Chapter 2: Practice", "pdf_page": 26},
        ]
        plan_neg1 = bs._build_split_plan(150, ch1_first, [])
        self.assertEqual((plan_neg1[0]["start_page"], plan_neg1[0]["end_page"]), (1, 5))
        self.assertEqual(plan_neg1[1]["start_page"], 6)
        self.assertIn("chapter_1", plan_neg1[1]["name"])

        # Negative guard 2: NEVER swallow a chapter-sized (>=12p) Prologue sitting before a later Preface
        long_prologue = [
            {"title": "Prologue", "pdf_page": 1},
            {"title": "Preface", "pdf_page": 15},
            {"title": "Chapter 1: Main Story", "pdf_page": 18},
        ]
        plan_neg2 = bs._build_split_plan(200, long_prologue, [])
        self.assertEqual(plan_neg2[0]["start_page"], 1)
        self.assertIn("prologue", plan_neg2[0]["name"])

    def test_back_matter_multi_index_and_front_matter_technical_docs_with_guards(self) -> None:
        entries = [
            {"title": "NIST Standard Title", "pdf_page": 1},
            {"title": "Abstract", "pdf_page": 4},
            {"title": "Errata", "pdf_page": 12},
            {"title": "INTRODUCTION", "pdf_page": 18},
            {"title": "Database Index", "pdf_page": 30},  # mid-book (<65%) -> must remain chapter!
            {"title": "Chapter 7: B-Tree Index", "pdf_page": 70},  # numbered -> must remain chapter!
            {"title": "8. Consumer Price Index", "pdf_page": 75},  # numbered -> must remain chapter!
            {"title": "Acronyms", "pdf_page": 80},
            {"title": "Command and Function Index", "pdf_page": 85},
            {"title": "Python Module Index", "pdf_page": 90},
            {"title": "Image Credits", "pdf_page": 95},
        ]
        plan = bs._build_split_plan(100, entries, [])
        self.assertEqual(plan[0]["name"], "00_front_matter")
        self.assertEqual((plan[0]["start_page"], plan[0]["end_page"]), (1, 17))
        by_title = {p["title"]: p["role"] for p in plan}
        self.assertEqual(by_title["INTRODUCTION"], "chapter")
        self.assertEqual(by_title["Database Index"], "chapter")
        self.assertEqual(by_title["Chapter 7: B-Tree Index"], "chapter")
        self.assertEqual(by_title["8. Consumer Price Index"], "chapter")
        self.assertEqual(by_title["Acronyms"], "back_matter")
        self.assertEqual(by_title["Command and Function Index"], "back_matter")
        self.assertEqual(by_title["Python Module Index"], "back_matter")
        self.assertEqual(by_title["Image Credits"], "back_matter")

    def test_subsplit_prefers_top_of_page_subsection_over_bottom_page_midpoint(self) -> None:
        pdf = self.root / "input" / "subsplit_top_pref.pdf"
        doc = pymupdf.open()
        for p in range(1, 131):
            pg = doc.new_page(width=595, height=842)
            pg.insert_text((50, 36), "RUNNING HEADER TEXT", fontsize=8.0, fontname="helv")
            if p == 70:
                # Midpoint page, but subsection heading starts near the very bottom (y ~ 0.87)
                pg.insert_text((50, 120), "Continuation of previous section body text.", fontsize=10.5, fontname="helv")
                pg.insert_text((50, 735), "2.4 Bottom Page Subsection", fontsize=13.0, fontname="hebo")
            elif p == 76:
                # 6 pages away (still well within window & <=100p), starts cleanly at top (y ~ 0.11)
                pg.insert_text((50, 92), "2.5 Clean Top Opener", fontsize=13.0, fontname="hebo")
                pg.insert_text((50, 125), "Fresh section content starts cleanly here.", fontsize=10.5, fontname="helv")
            else:
                pg.insert_text((50, 110), f"Body text on page {p}.", fontsize=10.5, fontname="helv")
        doc.save(str(pdf))

        primaries = [
            {"title": "Chapter 1 Intro", "pdf_page": 1},
            {"title": "Chapter 2 Massive Reference", "pdf_page": 11},
        ]
        subs = [
            {"title": "2.4 Bottom Page Subsection", "pdf_page": 70},
            {"title": "2.5 Clean Top Opener", "pdf_page": 76},
        ]
        plan = bs._build_split_plan(130, primaries, subs, max_chapter_pages=100, doc=doc)
        doc.close()

        part2b = [p for p in plan if "Part 2/2" in p["title"]][0]
        # Must prefer clean top-of-page p.76 over bottom-of-page midpoint p.70!
        self.assertEqual(part2b["start_page"], 76)
        self.assertEqual(part2b["split_basis"], "subsection")

    def test_subsplit_uses_l3_fallback_only_when_no_l2_in_window(self) -> None:
        # Case 1: Both L2 (p.62) and L3 (p.66 = exact target) in window -> L2 MUST win
        p1, basis1, _ = bs.planner._find_best_subsplit_page(
            1,
            130,
            66,
            [
                {"title": "2.2 Major Section", "pdf_page": 62, "sub_depth": 1},
                {"title": "2.2.1 Minor Sub", "pdf_page": 66, "sub_depth": 2},
            ],
            None,
            10.0,
            min_allowed=31,
            max_allowed=101,
        )
        self.assertEqual(p1, 62)
        self.assertEqual(basis1, "subsection")

        # Case 2: No L2 inside feasible [51, 101] (L2s at p.40 & p.115), L3 at p.74 -> L3 wins over midpoint
        p2, basis2, _ = bs.planner._find_best_subsplit_page(
            1,
            150,
            76,
            [
                {"title": "2.1 Early", "pdf_page": 40, "sub_depth": 1},
                {"title": "2.1.3 Clean L3 Section", "pdf_page": 74, "sub_depth": 2},
                {"title": "2.2 Late", "pdf_page": 115, "sub_depth": 1},
            ],
            None,
            10.0,
            min_allowed=51,
            max_allowed=101,
        )
        self.assertEqual(p2, 74)
        self.assertEqual(basis2, "subsection_l3")

    def test_back_matter_honors_explicit_role_trailing_lists_and_lettered_appendices_without_fp(self) -> None:
        # Positive: numbered chapters 1..3 followed by A/B/C lettered appendices + trailing List of Figures + explicit role
        plan = bs._build_split_plan(
            120,
            [
                {"title": "List of Figures", "pdf_page": 4},
                {"title": "1 Introduction", "pdf_page": 10},
                {"title": "2 Methods", "pdf_page": 40},
                {"title": "3 Results", "pdf_page": 70},
                {"title": "A Notation", "pdf_page": 90},
                {"title": "B Proofs", "pdf_page": 98},
                {"title": "List of Exercises", "pdf_page": 106},
                {"title": "Custom Supplemental Notes", "pdf_page": 112, "role": "back_matter"},
            ],
            [],
        )
        by_t = {p["title"]: p["role"] for p in plan}
        self.assertNotIn("List of Figures", by_t)  # Folded into 00_front_matter
        self.assertEqual(by_t["Front Matter"], "front_matter")
        self.assertEqual(by_t["1 Introduction"], "chapter")
        self.assertEqual(by_t["3 Results"], "chapter")
        self.assertEqual(by_t["A Notation"], "back_matter")
        self.assertEqual(by_t["B Proofs"], "back_matter")
        self.assertEqual(by_t["List of Exercises"], "back_matter")
        self.assertEqual(by_t["Custom Supplemental Notes"], "back_matter")

        # Negative guard: unnumbered book whose chapter starts with English article "A ..." must stay chapter
        plan_unnum = bs._build_split_plan(
            100,
            [
                {"title": "Introduction", "pdf_page": 5},
                {"title": "Methods", "pdf_page": 35},
                {"title": "A Brief History of Models", "pdf_page": 70},
                {"title": "Beyond Classical Theory", "pdf_page": 85},
            ],
            [],
        )
        by_u = {p["title"]: p["role"] for p in plan_unnum}
        self.assertEqual(by_u["A Brief History of Models"], "chapter")
        self.assertEqual(by_u["Beyond Classical Theory"], "chapter")

    def test_merge_tiny_parts_same_role_safeguards_and_about_author_back_matter(self) -> None:
        # 1. Realistic 200p book testing:
        #    - 00_front_matter (2p) kept separate (never merged into Ch.1!)
        #    - Tiny first chapter (1p Intro) merges FORWARD into Ch.1 (never backward into Front Matter!)
        #    - Tiny mid chapter (2p) merges BACKWARD into Ch.2
        #    - Tiny chapter with absorbed_part_divider (1p Part II opener) merges FORWARD into Part II Ch.2!
        #    - Tiny chapter after a 99p chapter cannot merge backward (99+2=101>100) -> merges FORWARD
        #    - Tiny leading back_matter (1p Photo Credits) + 1p Symbol Index merge FORWARD into Index (5p),
        #      then trailing 1p Colophon + 2p About the Authors merge BACKWARD into Index -> 10p!
        entries = [
            {"title": "Preface", "pdf_page": 1},
            {"title": "Introduction", "pdf_page": 3},                                       # 1p -> forward into Ch.1
            {"title": "Chapter 1 Basics", "pdf_page": 4},                                   # 15p -> p.3-18 (16p)
            {"title": "Chapter 2 Methods", "pdf_page": 19},                                 # 20p
            {"title": "Short Interlude", "pdf_page": 39},                                   # 2p -> backward into Ch.2 (22p)
            {"title": "Part II Opener", "pdf_page": 41, "absorbed_part_divider": True},     # 1p -> FORWARD into Ch.3!
            {"title": "Chapter 3 Models", "pdf_page": 42},                                  # 10p -> p.41-51 (11p)
            {"title": "Chapter 4 Giant Near Limit", "pdf_page": 52},                        # 99p (p.52-150)
            {"title": "Tiny After 99p", "pdf_page": 151},                                   # 2p -> cannot fit 99+2 -> FORWARD into Ch.5!
            {"title": "Chapter 5 Wrap", "pdf_page": 153},                                   # 38p -> p.151-190 (40p)
            {"title": "Photo Credits", "pdf_page": 191},                                    # 1p back -> forward into Index
            {"title": "Symbol Index", "pdf_page": 192},                                     # 1p back -> forward into Index
            {"title": "Index", "pdf_page": 193},                                            # 5p back (host!)
            {"title": "Colophon", "pdf_page": 198},                                         # 1p back -> backward into Index
            {"title": "About the Authors", "pdf_page": 199},                                # 2p back (#5a!) -> backward into Index
        ]
        plan = bs._build_split_plan(200, entries, [])
        # Conservation & bounds
        self.assertEqual(plan[0]["start_page"], 1)
        self.assertEqual(plan[-1]["end_page"], 200)
        for a, b in zip(plan, plan[1:]):
            self.assertEqual(b["start_page"], a["end_page"] + 1)
        self.assertTrue(all(p["pages"] <= 100 for p in plan))
        # Front matter kept separate (p.1-2)
        self.assertEqual((plan[0]["name"], plan[0]["start_page"], plan[0]["end_page"]), ("00_front_matter", 1, 2))
        # Intro merged FORWARD into Ch.1 (p.3-18)
        self.assertEqual((plan[1]["start_page"], plan[1]["end_page"], plan[1]["role"]), (3, 18, "chapter"))
        self.assertIn("Introduction", plan[1]["merged_titles"])
        # Part II Opener merged FORWARD into Ch.3 (p.41-51), NOT backward into Ch.2 (p.19-40)!
        self.assertEqual((plan[2]["start_page"], plan[2]["end_page"]), (19, 40))
        self.assertEqual((plan[3]["start_page"], plan[3]["end_page"]), (41, 51))
        # 99p chapter stayed 99p (<=100); Tiny After 99p merged FORWARD into Ch.5 (p.151-190)
        self.assertEqual((plan[4]["start_page"], plan[4]["end_page"], plan[4]["pages"]), (52, 150, 99))
        self.assertEqual((plan[5]["start_page"], plan[5]["end_page"]), (151, 190))
        # All 5 back_matter sections (incl. About the Authors!) consolidated cleanly under host "Index" (p.191-200)
        self.assertEqual(len(plan), 7)
        self.assertEqual((plan[6]["start_page"], plan[6]["end_page"], plan[6]["role"]), (191, 200, "back_matter"))
        self.assertIn("index", plan[6]["name"])
        self.assertIn("About the Authors", plan[6]["merged_titles"])

        # 2. Negative guards:
        #    (a) Lone 1p Index at end of book stays separate back_matter (never glued into last chapter!)
        lone_back = bs._build_split_plan(
            60,
            [{"title": "Chapter 1", "pdf_page": 1}, {"title": "Chapter 2", "pdf_page": 30}, {"title": "Index", "pdf_page": 60}],
            [],
        )
        self.assertEqual((lone_back[-1]["start_page"], lone_back[-1]["end_page"], lone_back[-1]["role"]), (60, 60, "back_matter"))
        #    (b) Short booklet (< 30p) does NOT merge 2p chapters
        short_book = bs._build_split_plan(
            20,
            [{"title": "Ch 1", "pdf_page": 1}, {"title": "Ch 2", "pdf_page": 3}, {"title": "Ch 3", "pdf_page": 10}],
            [],
        )
        self.assertEqual(len(short_book), 3)
        self.assertEqual(short_book[0]["pages"], 2)

        #    (c) Default minimum is 5 pages: 4p chapter merges while 5p chapter stays standalone
        plan_5p = bs._build_split_plan(
            60,
            [
                {"title": "Chapter 1 Main", "pdf_page": 1},
                {"title": "Chapter 2 Four Pages", "pdf_page": 21},  # 4p -> merges backward
                {"title": "Chapter 3 Five Pages", "pdf_page": 25},  # 5p -> stays standalone!
                {"title": "Chapter 4 Final", "pdf_page": 30},
            ],
            [],
        )
        self.assertEqual(len(plan_5p), 3)
        self.assertEqual((plan_5p[0]["start_page"], plan_5p[0]["end_page"]), (1, 24))
        self.assertEqual((plan_5p[1]["start_page"], plan_5p[1]["end_page"]), (25, 29))
        self.assertEqual((plan_5p[2]["start_page"], plan_5p[2]["end_page"]), (30, 60))

    def test_bare_ch1_front_guard_back_matter_vocabulary_and_epilogue_stays_chapter(self) -> None:
        # 1. Bare "1 Overview..." at p.8 before Arabic PageLabel "1" at p.9 (FedReserve pattern) MUST NOT fold
        fed_plan = bs._build_split_plan(
            135,
            [
                {"title": "1 Overview of the Federal Reserve System", "pdf_page": 8},
                {"title": "2 Key Entities", "pdf_page": 14},
                {"title": "3 Monetary Policy", "pdf_page": 24},
            ],
            [],
            page_label_hints={
                "has_page_labels": True,
                "has_non_arabic_prefix": True,
                "arabic_start_pdf_page": 9,
                "arabic_start_printed": 1,
            },
        )
        self.assertEqual((fed_plan[0]["name"], fed_plan[0]["end_page"]), ("00_front_matter", 7))
        self.assertEqual(fed_plan[1]["start_page"], 8)
        self.assertIn("overview", fed_plan[1]["name"])

        # 2. Front Photo Credits folds into front_matter; Epilogue/Afterword stay chapter;
        #    Works Cited / Backcover / trailing Acknowledgments become back_matter
        hum_plan = bs._build_split_plan(
            200,
            [
                {"title": "Contents", "pdf_page": 4},
                {"title": "PHOTO CREDITS", "pdf_page": 6},
                {"title": "Preface", "pdf_page": 8},
                {"title": "1 Main Story", "pdf_page": 14},
                {"title": "2 Resolution", "pdf_page": 90},
                {"title": "First Epilogue", "pdf_page": 150},
                {"title": "Afterword", "pdf_page": 160},
                {"title": "Works Cited", "pdf_page": 170},
                {"title": "Acknowledgments", "pdf_page": 182},
                {"title": "Index", "pdf_page": 188},
                {"title": "Backcover", "pdf_page": 200},
            ],
            [],
        )
        by_role = {p["title"]: p["role"] for p in hum_plan}
        self.assertEqual((hum_plan[0]["name"], hum_plan[0]["end_page"]), ("00_front_matter", 13))
        self.assertEqual(by_role["First Epilogue"], "chapter")
        self.assertEqual(by_role["Afterword"], "chapter")
        self.assertEqual(by_role["Works Cited"], "back_matter")
        self.assertEqual(by_role["Acknowledgments"], "back_matter")
        # Backcover (1p) merged cleanly into Index (back_matter) instead of orphaned 1p chapter!
        self.assertEqual(hum_plan[-1]["role"], "back_matter")
        self.assertEqual(hum_plan[-1]["end_page"], 200)
        self.assertIn("Backcover", hum_plan[-1].get("merged_titles", []))

    def test_subsplit_slack_preservation_avoids_midpoint_cascade(self) -> None:
        # 861p giant section with dense subsections every ~6p: minimal k=9 has 95.7p avg -> bumps k=10 -> 0 midpoints!
        subs = [{"title": f"Ch {i}", "pdf_page": 5 + (i - 1) * 6, "sub_depth": 1} for i in range(1, 140)]
        parts = bs.planner._subdivide_long_chapter("01", "Long Novel", 1, 861, 100, subs, None, 10.0)
        self.assertTrue(all(p["pages"] <= 100 for p in parts))
        self.assertEqual(sum(p["pages"] for p in parts), 861)
        self.assertFalse(any(p.get("split_basis") == "midpoint" for p in parts))

    def test_mid_book_glossary_guard_monotonic_trailing_back_matter_and_lettered_appendices(self) -> None:
        # 1. Mid-book Glossary (p.200/500) must stay chapter; multi-part chapter never split across roles;
        #    trailing Symbols & Control Summaries after References (>=65%) become back_matter monotonically.
        entries_500 = [
            {"title": "Preface", "pdf_page": 3},
            {"title": "Chapter 1: Setup", "pdf_page": 15},
            {"title": "Chapter 2: Core Guide", "pdf_page": 90},
            {"title": "Glossary", "pdf_page": 200},
            {"title": "Release Notes", "pdf_page": 215},  # 245p -> auto-subdivided into 3 parts!
            {"title": "Migration Guide", "pdf_page": 460},
            {"title": "References", "pdf_page": 470},
            {"title": "Symbols", "pdf_page": 482},
            {"title": "Control Summaries", "pdf_page": 491},
        ]
        plan_500 = bs.planner._build_split_plan(500, entries_500, [], max_chapter_pages=100)
        roles_by_title = [(p["title"], p["role"]) for p in plan_500]
        self.assertEqual(dict(roles_by_title)["Glossary"], "chapter")
        rn_roles = {p["role"] for p in plan_500 if p["title"].startswith("Release Notes")}
        self.assertEqual(rn_roles, {"chapter"})
        self.assertEqual(dict(roles_by_title)["References"], "back_matter")
        self.assertEqual(dict(roles_by_title)["Symbols"], "back_matter")
        self.assertEqual(dict(roles_by_title)["Control Summaries"], "back_matter")
        # Strictly monotonic zone order: front_matter -> chapter -> back_matter
        order_map = {"front_matter": 0, "chapter": 1, "back_matter": 2}
        seq = [order_map[p["role"]] for p in plan_500]
        self.assertEqual(seq, sorted(seq))

        # 2. Early lettered appendices ("A.: ...", "B.: ...", "C.: ...") strictly after numbered chapters
        #    starting at 37.5% of book (e.g. short policy report with large appendices) -> all back_matter
        entries_early_app = [
            {"label": "CHAPTER 1:", "title": "Overview", "pdf_page": 10},
            {"label": "CHAPTER 2:", "title": "Methodology", "pdf_page": 22},
            {"label": "CHAPTER 3:", "title": "Findings", "pdf_page": 34},
            {"label": "A.", "title": "Detailed Vectors", "pdf_page": 45},
            {"label": "B.", "title": "Benchmarks", "pdf_page": 75},
            {"label": "C.", "title": "Summary Tables", "pdf_page": 98},
            {"label": "", "title": "References", "pdf_page": 112},
        ]
        plan_app = bs.planner._build_split_plan(120, entries_early_app, [])
        for p in plan_app:
            if p["start_page"] >= 45:
                self.assertEqual(p["role"], "back_matter", f"Expected back_matter for {p}")
            elif p["start_page"] >= 10:
                self.assertEqual(p["role"], "chapter", f"Expected chapter for {p}")

        # 3. Unnumbered-chapter book with trailing sequential A/B appendices in last 35% -> back_matter
        entries_unnum = [
            {"title": "Introduction", "pdf_page": 10},
            {"title": "Components", "pdf_page": 40},
            {"title": "Output Formats", "pdf_page": 80},
            {"title": "A Software Tools", "pdf_page": 120},
            {"title": "B Software Usage", "pdf_page": 135},
            {"title": "Bibliography", "pdf_page": 150},
        ]
        plan_unnum = bs.planner._build_split_plan(160, entries_unnum, [])
        role_map_u = {p["start_page"]: p["role"] for p in plan_unnum}
        self.assertEqual(role_map_u[120], "back_matter")
        self.assertEqual(role_map_u[135], "back_matter")

    def test_tiny_parts_coalesce_adjacent_tiny_group_before_absorbing_into_big_neighbor(self) -> None:
        entries = [
            {"title": "Chapter 1 Core", "pdf_page": 1},
            {"title": "Chapter 2 Advanced", "pdf_page": 35},
            {"title": "Index", "pdf_page": 71},             # 14p (p.71-84)
            {"title": "Index of People", "pdf_page": 85},   # 4p < 5p
            {"title": "Index of Symbols", "pdf_page": 89},  # 4p < 5p -> coalesces with People -> 8p!
            {"title": "Image Credits", "pdf_page": 93},     # 2p < 5p
            {"title": "Colophon", "pdf_page": 95},          # 2p < 5p -> coalesces -> 4p -> merges into 8p group!
        ]
        plan = bs.planner._build_split_plan(96, entries, [])
        back_parts = [p for p in plan if p["role"] == "back_matter"]
        self.assertEqual(len(back_parts), 2)
        self.assertEqual((back_parts[0]["start_page"], back_parts[0]["end_page"]), (71, 84))
        self.assertEqual((back_parts[1]["start_page"], back_parts[1]["end_page"]), (85, 96))

    def test_reading_order_keeps_superscript_shifted_heading_left_to_right(self) -> None:
        # Superscript raises right fragment's y0 slightly above left fragment on the same row.
        lines = [
            {
                "text": "Memorandum of Conversation1",
                "hf_text": "Memorandum of Conversation1",
                "size": 9.9,
                "max_size": 10.0,
                "bold": True,
                "chars": 27,
                "y0": 0.0946,
                "y1": 0.1125,
                "x0": 0.200,
                "x1": 0.543,
            },
            {
                "text": "10.",
                "hf_text": "10.",
                "size": 10.0,
                "max_size": 10.0,
                "bold": True,
                "chars": 3,
                "y0": 0.0973,
                "y1": 0.1125,
                "x0": 0.136,
                "x1": 0.166,
            },
            # Vertically stacked body lines right below must stay strictly top-to-bottom.
            {
                "text": "First body line",
                "hf_text": "First body line",
                "size": 10.0,
                "max_size": 10.0,
                "bold": False,
                "chars": 15,
                "y0": 0.1200,
                "y1": 0.1340,
                "x0": 0.500,
                "x1": 0.800,
            },
            {
                "text": "Second body line",
                "hf_text": "Second body line",
                "size": 10.0,
                "max_size": 10.0,
                "bold": False,
                "chars": 16,
                "y0": 0.1350,
                "y1": 0.1490,
                "x0": 0.136,
                "x1": 0.450,
            },
        ]
        ordered = bs.features._sort_lines_reading_order(lines)
        self.assertEqual(
            [ln["text"] for ln in ordered],
            ["10.", "Memorandum of Conversation1", "First body line", "Second body line"],
        )
        headings, _ = bs.features._extract_page_prominent_headings(ordered, body_size=10.0)
        texts = [h["text"] for h in headings]
        self.assertIn("10. Memorandum of Conversation1", texts)
        self.assertNotIn("Memorandum of Conversation1 10.", texts)

    def test_early_strong_back_matter_sandwich_propagation_and_guards(self) -> None:
        # 1. Data-heavy report: strong Appendix opener at 33% + 176p data guide + Acknowledgments at 98%
        entries = [
            {"title": "1: Overview", "pdf_page": 7},
            {"title": "2: Findings", "pdf_page": 45},
            {"title": "Appendix: Methodology", "pdf_page": 95},
            {"title": "User Guide", "pdf_page": 108},  # 176p -> auto-subdivided into 2 parts
            {"title": "Acknowledgments", "pdf_page": 284},
        ]
        plan = bs.planner._build_split_plan(290, entries, [], max_chapter_pages=100)
        order_map = {"front_matter": 0, "chapter": 1, "back_matter": 2}
        seq = [order_map[p["role"]] for p in plan]
        self.assertEqual(seq, sorted(seq))
        ug_roles = {p["role"] for p in plan if p["title"].startswith("User Guide")}
        self.assertEqual(ug_roles, {"back_matter"})

        # 2. Guard: if an explicit Chapter follows the early Appendix, do NOT promote sandwiched sections.
        entries_with_later_ch = [
            {"title": "1: Overview", "pdf_page": 7},
            {"title": "Appendix: Interim Data", "pdf_page": 95},
            {"title": "Case Profiles", "pdf_page": 115},
            {"title": "Chapter 3: Synthesis", "pdf_page": 180},
            {"title": "Acknowledgments", "pdf_page": 270},
        ]
        plan_guarded = bs.planner._build_split_plan(290, entries_with_later_ch, [], max_chapter_pages=100)
        by_t = {p["title"]: p["role"] for p in plan_guarded}
        self.assertEqual(by_t["Case Profiles"], "chapter")
        self.assertEqual(by_t["Chapter 3: Synthesis"], "chapter")

    def test_subsplit_heading_slack_avoids_midpoint_without_extra_splits(self) -> None:
        # 193p chapter (p.1..193): k=2 forces narrow cut window [94..101]. Placing headings only at p.72 & p.136
        # makes k=2 hit midpoint, while k+1=3 finds two clean headings with 0 midpoints.
        def _empty_feat(p: int) -> dict[str, object]:
            return {
                "pdf_page": p,
                "hf_nums": [],
                "hf_labels": set(),
                "headings": [],
                "top_body_norm": "",
                "top_body_ascii": "",
                "max_font_pt": 10.0,
                "has_large_top_heading": False,
                "head_lines": [],
                "tail_lines": [],
            }

        feats = [_empty_feat(p) for p in range(1, 194)]
        for hp, label in [(72, "12. First Dispatch"), (136, "24. Second Dispatch")]:
            feats[hp - 1]["headings"] = [
                {
                    "text": label,
                    "norm": label.lower(),
                    "norm_ascii": label.lower(),
                    "tokens_ascii": frozenset(label.lower().split()),
                    "size": 10.0,
                    "bold": True,
                    "y0": 0.10,
                }
            ]
        parts = bs.planner._subdivide_long_chapter("01", "Archive", 1, 193, 100, [], feats, 10.0)
        self.assertEqual(len(parts), 3)
        self.assertEqual([p["start_page"] for p in parts], [1, 72, 136])
        self.assertFalse(any(p.get("split_basis") == "midpoint" for p in parts))

        # Without any headings at all, k+1 would still have midpoints -> keep minimal k=2.
        blank_feats = [_empty_feat(p) for p in range(1, 194)]
        parts_blank = bs.planner._subdivide_long_chapter("01", "Dense", 1, 193, 100, [], blank_feats, 10.0)
        self.assertEqual(len(parts_blank), 2)

    def test_trailing_back_matter_rescue_and_per_chapter_references_guard(self) -> None:
        import pymupdf

        # 1. Book missing bookmarks for trailing Bibliography (p.48..54) & Index (p.55..60),
        #    plus a 1-page notice-style stub test.
        doc = pymupdf.open()
        try:
            for p in range(1, 61):
                pg = doc.new_page(width=420, height=600)
                if p == 48:
                    pg.insert_text((50, 90), "Bibliography", fontsize=20)
                elif p == 55:
                    pg.insert_text((50, 90), "Index", fontsize=20)
                pg.insert_text((50, 150), f"Standard body paragraph text on page {p} of this sample book.", fontsize=10)

            primaries = [
                {"title": "Chapter 1 Foundations", "pdf_page": 1},
                {"title": "Chapter 2 Systems", "pdf_page": 20},
                {"title": "Chapter 3 Applications", "pdf_page": 38},
            ]
            plan = bs.planner._build_split_plan(60, primaries, [], doc=doc)
            self.assertEqual(len(plan), 5)
            self.assertEqual((plan[2]["start_page"], plan[2]["end_page"], plan[2]["role"]), (38, 47, "chapter"))
            self.assertEqual((plan[3]["title"], plan[3]["start_page"], plan[3]["end_page"], plan[3]["role"]), ("Bibliography", 48, 54, "back_matter"))
            self.assertEqual((plan[4]["title"], plan[4]["start_page"], plan[4]["end_page"], plan[4]["role"]), ("Index", 55, 60, "back_matter"))
        finally:
            doc.close()

        # 2. Per-chapter References guard: every chapter ends with a "References" heading -> MUST NOT rescue last one,
        #    and a 1-page trailing "INDEX" stub on the very last page MUST NOT be rescued.
        doc_per_ch = pymupdf.open()
        try:
            for p in range(1, 61):
                pg = doc_per_ch.new_page(width=420, height=600)
                if p in (16, 34, 52):
                    pg.insert_text((50, 90), "References", fontsize=16)
                elif p == 60:
                    pg.insert_text((50, 90), "INDEX", fontsize=18)
                pg.insert_text((50, 150), f"Body text line for chapter content on page {p}.", fontsize=10)

            primaries = [
                {"title": "Chapter 1", "pdf_page": 1},
                {"title": "Chapter 2", "pdf_page": 20},
                {"title": "Chapter 3", "pdf_page": 38},
            ]
            plan_guard = bs.planner._build_split_plan(60, primaries, [], doc=doc_per_ch)
            self.assertEqual(len(plan_guard), 3)
            self.assertEqual((plan_guard[-1]["start_page"], plan_guard[-1]["end_page"], plan_guard[-1]["role"]), (38, 60, "chapter"))
        finally:
            doc_per_ch.close()


if __name__ == "__main__":
    unittest.main()
