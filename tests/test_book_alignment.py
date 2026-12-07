"""Tier 1 page features, PageLabels, offset model, fuzzy scoring, and monotonic DP alignment tests."""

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
    _make_chapter_numbered_book,
    _make_tier1_book,
    bs,
    pymupdf,
)


class TestBookAlignment(BookSplitterTestBase):
    def test_tier1_printed_toc_hidden_opener_numbers_resolve_high_confidence(self) -> None:
        pdf = self.root / "input" / "microfluidics.pdf"
        _make_tier1_book(pdf, shift_at_ch3=0)

        with contextlib.redirect_stdout(io.StringIO()):
            info = bs.inspect_book(pdf, repo_root=self.root)
        self.assertEqual(info["tier"], "tier1_printed_toc")
        self.assertEqual(info["toc_pages"], [3, 4])

        entries = [
            {"label": "Chapter 1", "title": "Introduction to Fluidics", "printed_page": 1, "level": 1},
            {"label": "Chapter 2", "title": "Thermal Acoustic Calibration", "printed_page": 11, "level": 1},
            {"label": "Chapter 3", "title": "State Space Estimation", "printed_page": 21, "level": 1},
            {"label": "Appendix A", "title": "Calibration Tables", "printed_page": 31, "level": 1},
            {"label": "References", "title": "References", "printed_page": 37, "level": 1},
            {"label": "Index", "title": "Index", "printed_page": 41, "level": 1},
        ]
        toc_json = self.root / "work" / "toc.json"
        toc_json.write_text(json.dumps({"toc_pages": info["toc_pages"], "entries": entries}), encoding="utf-8")

        with contextlib.redirect_stdout(io.StringIO()):
            resolved = bs.resolve_split(pdf, toc_json, repo_root=self.root)
        self.assertEqual(resolved["offset_model"]["global_offset"], 6)
        self.assertFalse(resolved["needs_confirmation"])
        self.assertEqual(resolved["confidence_summary"]["low"], 0)
        got_pages = [r["pdf_page"] for r in resolved["resolved_entries"]]
        self.assertEqual(got_pages, [7, 17, 27, 37, 43, 47])
        self.assertEqual(sum(p["pages"] for p in resolved["suggested_plan"]), 50)
        self.assertEqual(resolved["suggested_plan"][0]["role"], "front_matter")
        self.assertEqual(resolved["suggested_plan"][0]["end_page"], 6)

    def test_tier1_mid_book_offset_shift_resolved_accurately(self) -> None:
        pdf = self.root / "input" / "shifted.pdf"
        _make_tier1_book(pdf, shift_at_ch3=2)

        entries = [
            {"label": "Chapter 1", "title": "Introduction to Fluidics", "printed_page": 1, "level": 1},
            {"label": "Chapter 2", "title": "Thermal Acoustic Calibration", "printed_page": 11, "level": 1},
            {"label": "Chapter 3", "title": "State Space Estimation", "printed_page": 21, "level": 1},
            {"label": "Appendix A", "title": "Calibration Tables", "printed_page": 31, "level": 1},
            {"label": "References", "title": "References", "printed_page": 37, "level": 1},
            {"label": "Index", "title": "Index", "printed_page": 41, "level": 1},
        ]
        toc_json = self.root / "work" / "toc_shift.json"
        toc_json.write_text(json.dumps({"toc_pages": [3, 4], "entries": entries}), encoding="utf-8")

        with contextlib.redirect_stdout(io.StringIO()):
            resolved = bs.resolve_split(pdf, toc_json, repo_root=self.root)
        got_pages = [r["pdf_page"] for r in resolved["resolved_entries"]]
        # Pages 1..20 have offset +6 (Ch1=7, Ch2=17); 2 plates inserted before Ch3 shift Ch3+ to offset +8
        self.assertEqual(got_pages, [7, 17, 29, 39, 45, 49])
        self.assertEqual(resolved["confidence_summary"]["low"], 0)

    def test_non_continuous_chapter_page_numbers_fallback(self) -> None:
        pdf = self.root / "input" / "manual.pdf"
        _make_chapter_numbered_book(pdf)
        entries = [
            {"label": "Chapter 1", "title": "Installation Guide", "printed_page": "1-1", "level": 1},
            {"label": "Chapter 2", "title": "Calibration Procedure", "printed_page": "2-1", "level": 1},
            {"label": "Chapter 3", "title": "Troubleshooting", "printed_page": "3-1", "level": 1},
        ]
        toc_json = self.root / "work" / "toc_manual.json"
        toc_json.write_text(json.dumps({"toc_pages": [2], "entries": entries}), encoding="utf-8")

        with contextlib.redirect_stdout(io.StringIO()):
            resolved = bs.resolve_split(pdf, toc_json, repo_root=self.root)
        got_pages = [r["pdf_page"] for r in resolved["resolved_entries"]]
        self.assertEqual(got_pages, [3, 9, 15])
        self.assertEqual(resolved["confidence_summary"]["high"], 3)

    def test_low_confidence_emits_bounded_verification_snippets(self) -> None:
        pdf = self.root / "input" / "ambiguous.pdf"
        _make_tier1_book(pdf)
        entries = [
            {"label": "Chapter 1", "title": "Introduction to Fluidics", "printed_page": 1, "level": 1},
            {"label": "Chapter 2", "title": "Totally Missing Unrelated Title XYZ", "printed_page": None, "level": 1},
            {"label": "Chapter 3", "title": "State Space Estimation", "printed_page": 21, "level": 1},
        ]
        toc_json = self.root / "work" / "toc_ambig.json"
        toc_json.write_text(json.dumps({"toc_pages": [3, 4], "entries": entries}), encoding="utf-8")

        with contextlib.redirect_stdout(io.StringIO()):
            resolved = bs.resolve_split(pdf, toc_json, repo_root=self.root)
        self.assertTrue(resolved["needs_confirmation"])
        self.assertGreaterEqual(resolved["confidence_summary"]["low"], 1)
        self.assertTrue(resolved["verification_snippets"])
        for sn in resolved["verification_snippets"]:
            self.assertLessEqual(len(sn["candidates"]), bs.MAX_SNIPPET_CANDIDATES)
            for c in sn["candidates"]:
                self.assertLessEqual(len(c["excerpt"]), bs.MAX_SNIPPET_CHARS + 3)

    def test_offset_model_rejects_errata_fluke_and_prefers_dominant_cluster(self) -> None:
        # Simulate a 70-page book: dominant offset +10 on pdf_page 11..50 (printed 1..40),
        # a 2-page Errata fluke on pdf_page 8..9 citing printed 35..36 (off = -27),
        # AND a genuine 8-page restarted Appendix on pdf_page 61..68 with printed 1..8 (off = +60).
        feats: list[dict[str, object]] = []
        for p in range(1, 71):
            hf: list[int] = []
            if 11 <= p <= 50:
                hf.append(p - 10)
            if p == 8:
                hf.append(35)
            elif p == 9:
                hf.append(36)
            if 61 <= p <= 68:
                hf.append(p - 60)
            feats.append({"pdf_page": p, "hf_nums": hf})

        model = bs.alignment._build_offset_model(feats, {}, toc_pages={3})
        self.assertEqual(model["global_offset"], 10)
        anchor_offs = {a[2] for a in model["anchors"]}
        # Errata negative 2-page fluke (-27) must be filtered out; dominant (+10) & genuine 8p Appendix (+60) kept!
        self.assertIn(10, anchor_offs)
        self.assertNotIn(-27, anchor_offs)
        self.assertIn(60, anchor_offs)
        self.assertEqual(bs.alignment._predict_pdf_page_from_offset(36, model, 70), (46, True))

        # Even if two exact anchors collide directly in a custom model, strongest cluster MUST win!
        colliding_model = {
            "global_offset": 10,
            "anchors": [(9, 36, -27), (46, 36, 10)],
            "offset_counts": {10: 40, -27: 2},
            "offset_clusters": {10: 40, -27: 2},
            "supported_anchor_count": 2,
        }
        self.assertEqual(bs.alignment._predict_pdf_page_from_offset(36, colliding_model, 70), (46, True))

    def test_offset_model_rejects_tiny_noise_cluster_on_long_book_and_keeps_short_book(self) -> None:
        # 500-page unnumbered/2-up book with only 3 coincidental pairs at off=+236 -> MUST return None & 0 anchors
        long_feats = [{"pdf_page": p, "hf_nums": []} for p in range(1, 501)]
        long_feats[250]["hf_nums"] = [15]  # 251 - 15 = 236
        long_feats[251]["hf_nums"] = [16]  # 252 - 16 = 236
        long_feats[252]["hf_nums"] = [17]  # 253 - 17 = 236
        m_long = bs.alignment._build_offset_model(long_feats, {}, toc_pages={3})
        self.assertIsNone(m_long["global_offset"])
        self.assertEqual(m_long["supported_anchor_count"], 0)

        # Short 40-page book with 4 genuine anchors at off=+6 -> MUST still detect global_offset=6
        short_feats = [{"pdf_page": p, "hf_nums": [p - 6] if 10 <= p <= 13 else []} for p in range(1, 41)]
        m_short = bs.alignment._build_offset_model(short_feats, {}, toc_pages={2})
        self.assertEqual(m_short["global_offset"], 6)
        self.assertEqual(m_short["supported_anchor_count"], 4)

    def test_inline_tall_math_symbol_does_not_create_fake_large_heading(self) -> None:
        doc = pymupdf.open()
        for idx in range(1, 5):
            pg = doc.new_page(width=595, height=842)
            # Body lines (10pt) with one tall 18pt math arrow span on page 2
            if idx == 2:
                pg.insert_text((50, 95), "3.A Universal Coefficients", fontsize=15.0, fontname="hebo")
                # Same visual line y=160: 10pt prose + single 18pt tall symbol + 10pt prose
                pg.insert_text((50, 160), "Consider the exact sequence of groups A ", fontsize=10.0, fontname="helv")
                pg.insert_text((240, 160), "->", fontsize=18.0, fontname="helv")
                pg.insert_text((262, 160), " B with trivial boundary maps.", fontsize=10.0, fontname="helv")
            for k in range(8):
                pg.insert_text(
                    (50, 220 + k * 22),
                    f"Normal body text paragraph line {k} on page {idx} for font size baseline estimation.",
                    fontsize=10.0,
                    fontname="helv",
                )
        feats, body_sz = bs.features._extract_book_page_features(doc)
        doc.close()
        self.assertAlmostEqual(body_sz, 10.0, delta=0.5)
        p2_heads = [h["text"] for h in feats[1]["headings"]]
        self.assertTrue(any("3.A Universal Coefficients" in t for t in p2_heads))
        self.assertFalse(any("exact sequence" in t for t in p2_heads))

        # Priority-2 subsplit must reject math-diagram arrows ("-----→H --→0") and "Exercises",
        # choosing a real textual heading instead.
        syn_feats = [{"pdf_page": p, "headings": []} for p in range(1, 131)]
        syn_feats[64]["headings"] = [{"text": "-----→H --→0", "size": 16.5, "y0": 0.16}]  # p.65
        syn_feats[65]["headings"] = [{"text": "Exercises", "size": 15.0, "y0": 0.18}]  # p.66 (exact target)
        syn_feats[69]["headings"] = [{"text": "3.A Universal Coefficients", "size": 14.0, "y0": 0.15}]  # p.70
        chosen_p, basis, _ = bs.planner._find_best_subsplit_page(
            1, 130, 66, [], syn_feats, 10.0, min_allowed=31, max_allowed=101
        )
        self.assertEqual(chosen_p, 70)
        self.assertEqual(basis, "heading")

    def test_running_header_edge_numbers_preserve_spaces_tabs_and_wide_margins(self) -> None:
        doc = pymupdf.open()
        for p in range(1, 31):
            pg = doc.new_page(width=612, height=792)
            # Test 3 distinct real-world header/footer patterns across pages:
            # 1) OpenStax/Pressbooks multi-space same-line header (p.1-10)
            # 2) NASA/InDesign right-indent control byte \x1f footer (p.11-20)
            # 3) Wide-margin 6x9-on-Letter topmost header at y0=0.175 (p.21-30)
            printed = p + 10
            if p <= 10:
                if p % 2 == 0:
                    pg.insert_text((45, 32), f"{printed}     1 • American Government", fontsize=9.5)
                else:
                    pg.insert_text((260, 32), f"1.1 • What is Government?     {printed}", fontsize=9.5)
                pg.insert_text((50, 220), f"Body prose line for page {p} standard margins.", fontsize=10.5)
            elif p <= 20:
                pg.insert_text((50, 120), f"Body prose line for page {p} NASA InDesign.", fontsize=10.5)
                pg.insert_text((50, 725), f"NASA Systems Engineering Handbook   Rev 2\x1f{printed}", fontsize=9.0)
            else:
                # Topmost line at y=140/792 = 0.177 (outside rigid 0.14 band!)
                pg.insert_text((100, 140), str(printed), fontsize=9.5)
                pg.insert_text((150, 140), "Chapter 2. Wide Margin Preprint", fontsize=9.5)
                pg.insert_text((100, 300), f"Body prose line for page {p} centered 6x9 preprint.", fontsize=10.5)
        feats, _ = bs.features._extract_book_page_features(doc)
        doc.close()
        om = bs.alignment._build_offset_model(feats, set(), {})
        self.assertEqual(om["global_offset"], -10)
        self.assertGreaterEqual(len(om["anchors"]), 28)

    def test_pua_digits_pua_pipe_letterspaced_headers_and_monotonic_dp(self) -> None:
        # Use lightweight mock page objects carrying exact PyMuPDF dict spans so Adobe PUA codepoints
        # (U+F643..U+F64C, U+F07C) are preserved verbatim regardless of installed host TTF fonts.
        class _Rect:
            width = 612.0
            height = 792.0

        class _MockPage:
            rect = _Rect()

            def __init__(self, hdr: str, body: str) -> None:
                self._dict = {
                    "blocks": [
                        {
                            "type": 0,
                            "lines": [
                                {"bbox": (50.0, 35.0, 560.0, 48.0), "spans": [{"text": hdr, "size": 9.5, "flags": 0, "font": "MinionPro", "bbox": (50.0, 35.0, 560.0, 48.0)}]},
                                {"bbox": (50.0, 200.0, 560.0, 214.0), "spans": [{"text": body, "size": 10.5, "flags": 0, "font": "MinionPro", "bbox": (50.0, 200.0, 560.0, 214.0)}]},
                            ],
                        }
                    ]
                }

            def get_text(self, mode: str = "dict") -> dict:
                return self._dict

        mock_doc: list[_MockPage] = []
        for p in range(1, 31):
            printed = p + 10
            if p <= 10:
                # Adobe PUA oldstyle digits U+F643..U+F64C (CUP / GPO FCIC pattern)
                hdr = "".join(chr(0xF643 + int(ch)) for ch in str(printed))
            elif p <= 20:
                # PUA pipe separator (OECD ESG pattern: "22 \uf07c" / "\uf07c 23")
                hdr = f"{printed} \uf07c" if p % 2 == 0 else f"\uf07c {printed}"
            else:
                # Letterspaced Small-Caps header (World Bank pattern: "3 1\u2003   G E N D E R")
                hdr = f"{' '.join(str(printed))}\u2003   G E N D E R   R E P O R T"
            mock_doc.append(_MockPage(hdr, f"Body prose line on page {p} for PUA and letterspaced header tests."))

        feats, _ = bs.features._extract_book_page_features(mock_doc)
        om = bs.alignment._build_offset_model(feats, {}, set())
        self.assertEqual(om["global_offset"], -10)
        self.assertEqual(om["supported_anchor_count"], 30)

        # Zero-anchor DP must stay strictly monotonic (never jump backward like 85 -> 11)
        syn_feats = []
        for p in range(1, 51):
            heads = []
            if p == 8:
                heads = [{"text": "Executive summary", "norm": "executive summary", "norm_ascii": "executive summary", "tokens_ascii": frozenset({"executive", "summary"}), "size": 15.0, "bold": True, "y0": 0.12}]
            elif p == 13:
                heads = [{"text": "Introduction", "norm": "introduction", "norm_ascii": "introduction", "tokens_ascii": frozenset({"introduction"}), "size": 15.0, "bold": True, "y0": 0.12}]
            elif p == 45:
                # Deliberate late decoy matching Ch 1 words
                heads = [{"text": "Alpha Markets Review", "norm": "alpha markets review", "norm_ascii": "alpha markets review", "tokens_ascii": frozenset({"alpha", "markets", "review"}), "size": 14.0, "bold": True, "y0": 0.12}]
            elif p == 10:
                # Deliberate early decoy matching Ch 2 words
                heads = [{"text": "Policy Way Forward", "norm": "policy way forward", "norm_ascii": "policy way forward", "tokens_ascii": frozenset({"policy", "way", "forward"}), "size": 14.0, "bold": True, "y0": 0.12}]
            syn_feats.append({"pdf_page": p, "hf_nums": [], "hf_labels": set(), "headings": heads, "top_body_norm": "", "top_body_ascii": "", "max_font_pt": 15.0, "has_large_top_heading": bool(heads), "head_lines": [], "tail_lines": []})
        aligned = bs.alignment._align_entries_dp(
            [
                {"label": "", "title": "Executive summary", "printed_page": 6, "level": 1},
                {"label": "", "title": "Introduction", "printed_page": 11, "level": 1},
                {"label": "1", "title": "Alpha Markets Review", "printed_page": 20, "level": 1},
                {"label": "2", "title": "Policy Way Forward", "printed_page": 35, "level": 1},
            ],
            syn_feats,
            10.0,
            {"global_offset": None, "anchors": [], "offset_counts": {}, "offset_clusters": {}, "supported_anchor_count": 0},
            set(),
            {},
            min_page=5,
        )
        pages_out = [int(a["pdf_page"]) for a in aligned]
        self.assertEqual(pages_out, sorted(pages_out))
        self.assertEqual(len(set(pages_out)), len(pages_out))

    def test_utf16be_page_labels_decoding_and_hints(self) -> None:
        self.assertEqual(bs.constants._decode_page_label("<FEFF>1"), "1")
        self.assertEqual(bs.constants._decode_page_label("<FEFF>xiii"), "xiii")
        self.assertEqual(bs.constants._decode_page_label("<FEFF00430031>"), "C1")
        self.assertEqual(bs.constants._decode_page_label("<FEFF006300760072>1"), "cvr1")

        class _LabelPage:
            def __init__(self, lbl: str) -> None:
                self._lbl = lbl

            def get_label(self) -> str:
                return self._lbl

        class _LabelDoc(list):
            def get_page_labels(self) -> list[dict]:
                return [{"startpage": 0, "style": "r"}, {"startpage": 10, "style": "D"}]

        mock_doc = _LabelDoc(
            [_LabelPage(f"<FEFF>{r}") for r in ("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x")]
            + [_LabelPage(f"<FEFF>{n}") for n in range(1, 41)]
        )
        hints = bs.features._extract_page_label_hints(mock_doc)
        self.assertTrue(hints["has_page_labels"])
        self.assertTrue(hints["has_non_arabic_prefix"])
        self.assertEqual(hints["arabic_start_printed"], 1)
        self.assertEqual(hints["arabic_start_pdf_page"], 11)
        self.assertEqual(hints["page_label_offset"], 10)

    def test_two_phase_front_matter_alignment_prevents_pre_toc_bleed_and_folds_roman(self) -> None:
        pdf = self.root / "input" / "pre_toc_bleed_guard.pdf"
        doc = pymupdf.open()
        _add_text_page(doc, heading="Synthetic Handbook")  # p.1
        _add_text_page(doc, body="Copyright notice and publisher colophon.")  # p.2
        _add_text_page(doc, heading="Acknowledgments", footer="iii")  # p.3
        _add_text_page(doc, heading="Introduction", footer="iv")  # p.4
        # p.5-6: Printed TOC
        toc_p5 = (
            "Acknowledgments ........................................ iii\n"
            "Introduction ........................................... iv\n"
            "Table of Contents ...................................... v\n"
            "Preface ................................................ vii\n"
            "Chapter 1: System Architecture ......................... 1\n"
            "Chapter 2: Data Pipelines .............................. 15\n"
            "Chapter 3: Deployment Strategies ....................... 30\n"
        )
        _add_text_page(doc, heading="Table of Contents", body=toc_p5, footer="v")  # p.5
        _add_text_page(doc, body="Chapter 4: Reliability Engineering ..................... 45\nReferences ............................................. 58\n", footer="vi")  # p.6
        _add_text_page(doc, heading="Preface", footer="vii")  # p.7
        _add_text_page(doc, body="Blank verso before chapter 1.")  # p.8
        _add_text_page(doc, body="Epigraph page.")  # p.9
        # Body starts p.10 = printed p.1 (offset +9)
        ch_starts = {
            10: "Chapter 1: System Architecture",
            24: "Chapter 2: Data Pipelines",
            39: "Chapter 3: Deployment Strategies",
            54: "Chapter 4: Reliability Engineering",
            67: "References",
        }
        for p in range(10, 74):
            pr = p - 9
            # Deliberate body-page decoys that previously caused PreTocBleed!
            if p == 45:
                _add_text_page(doc, heading="Acknowledgments", body="Project credits inside chapter 3.", footer=str(pr))
            elif p == 47:
                _add_text_page(doc, heading="Preface", body="Section preface decoy.", footer=str(pr))
            else:
                _add_text_page(doc, heading=ch_starts.get(p, ""), footer="" if p in ch_starts else str(pr))
        doc.save(str(pdf))
        doc.close()

        spec_entries = [
            {"label": "", "title": "Acknowledgments", "printed_page": "iii", "level": 1},
            {"label": "", "title": "Introduction", "printed_page": "iv", "level": 1},
            {"label": "", "title": "Table of Contents", "printed_page": "v", "level": 1},
            {"label": "", "title": "Preface", "printed_page": "vii", "level": 1},
            {"label": "Chapter 1", "title": "System Architecture", "printed_page": "1", "level": 1},
            {"label": "Chapter 2", "title": "Data Pipelines", "printed_page": "15", "level": 1},
            {"label": "Chapter 3", "title": "Deployment Strategies", "printed_page": "30", "level": 1},
            {"label": "Chapter 4", "title": "Reliability Engineering", "printed_page": "45", "level": 1},
            {"label": "", "title": "References", "printed_page": "58", "level": 1},
        ]
        spec_path = self.root / "work" / "pre_toc_spec.json"
        spec_path.write_text(json.dumps({"toc_pages": [5, 6], "entries": spec_entries}), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            res = bs.resolve_split(pdf, spec_path, repo_root=self.root)

        by_title = {r["title"]: r["pdf_page"] for r in res["resolved_entries"]}
        # Zero PreTocBleed: every front-matter entry stays strictly before body start (p.10)
        self.assertEqual(by_title["Acknowledgments"], 3)
        self.assertEqual(by_title["Introduction"], 4)
        self.assertEqual(by_title["Table of Contents"], 5)
        self.assertEqual(by_title["Preface"], 7)
        self.assertEqual(by_title["System Architecture"], 10)
        self.assertEqual(by_title["References"], 67)
        # Roman-paged front-matter (including Introduction on "iv") folds cleanly into 00_front_matter (p.1-9)
        plan = res["suggested_plan"]
        self.assertEqual(plan[0]["role"], "front_matter")
        self.assertEqual((plan[0]["start_page"], plan[0]["end_page"]), (1, 9))
        self.assertEqual(plan[1]["role"], "chapter")
        self.assertEqual(plan[1]["start_page"], 10)
        self.assertEqual(plan[-1]["role"], "back_matter")
        self.assertEqual(plan[-1]["start_page"], 67)

    def test_silent_high_conf_downgrade_toc_typo_override_and_priority2b_bold_subsplit(self) -> None:
        def _mk_feat(p: int, *, hf: list[int], headings: list[dict] | None = None, n_lines: int = 12, large_top: bool = False) -> dict:
            h_list = headings or []
            return {
                "pdf_page": p,
                "hf_nums": hf,
                "hf_labels": set(),
                "headings": h_list,
                "top_body_ascii": "",
                "has_large_top_heading": large_top,
                "max_font_pt": 18.0 if large_top else 10.0,
                "head_lines": [f"Dense prose line {k}" for k in range(n_lines)],
                "tail_lines": [],
            }

        def _mk_heading(txt: str, sz: float = 18.0, bold: bool = True, y0: float = 0.20) -> dict:
            n = bs.constants._normalize_text(txt)
            na = bs.constants._normalize_text(txt, strip_accents=True)
            return {"text": txt, "norm": n, "norm_ascii": na, "tokens_ascii": frozenset(na.split()), "size": sz, "bold": bold, "y0": y0}

        # Build 40p synthetic features with constant offset +5 (pdf = printed + 5)
        feats = [_mk_feat(p, hf=[p - 5] if p >= 6 else []) for p in range(1, 41)]
        # Ch.1 real heading on p.6 (printed 1), Ch.2 real heading on p.20 (printed 15, TOC typo says 17 -> p.22!),
        # Ch.3 dense prose with NO heading anywhere near p.32 (printed 27) -> must NOT get "high" confidence!
        feats[5] = _mk_feat(6, hf=[1], headings=[_mk_heading("Foundations")], large_top=True)
        feats[19] = _mk_feat(20, hf=[15], headings=[_mk_heading("Historical Context")], large_top=True)
        feats[34] = _mk_feat(35, hf=[30], headings=[_mk_heading("Conclusion")], large_top=True)
        om = bs.alignment._build_offset_model(feats, {}, set())

        entries = [
            {"label": "1", "title": "Foundations", "printed_page": "1", "level": 1},
            {"label": "2", "title": "Historical Context", "printed_page": "17", "level": 1},  # +2p TOC typo!
            {"label": "3", "title": "Missing Heading Section", "printed_page": "27", "level": 1},
            {"label": "4", "title": "Conclusion", "printed_page": "30", "level": 1},
        ]
        res = bs.alignment._align_entries_dp(entries, feats, 10.0, om, set(), {}, min_page=1, max_page=40)
        # Exact prominent heading at p.20 overrides the +2p TOC typo at dense-prose p.22
        self.assertEqual(res[1]["pdf_page"], 20)
        # Dense prose page p.32 with ts=0.0 must be downgraded to "medium" (never silent "high"!)
        self.assertEqual(res[2]["pdf_page"], 32)
        self.assertNotEqual(res[2]["confidence"], "high")

        # Priority 2b subsplit: bold body-sized statutory heading ("§ 107. ...") chosen over midpoint
        sub_feats = [_mk_feat(p, hf=[p], headings=[], n_lines=12) for p in range(1, 151)]
        sub_feats[73] = _mk_feat(
            74,
            hf=[74],
            headings=[_mk_heading("§ 107. Limitations on exclusive rights", sz=10.0, bold=True, y0=0.16)],
        )
        chosen_p, basis, _ = bs.planner._find_best_subsplit_page(1, 150, 75, [], sub_feats, 10.0)
        self.assertEqual(chosen_p, 74)
        self.assertEqual(basis, "heading")

    def test_roman_hf_labels_alignment_and_single_word_substring_precision(self) -> None:
        # 1. Single-word substring precision discount vs structural prefix preservation
        s_exact = bs.alignment._token_match_score("index", "index", "index", "index")
        s_specific = bs.alignment._token_match_score("index", "index", "index of people", "index of people")
        s_struct = bs.alignment._token_match_score(
            "introduction", "introduction", "chapter 1 introduction", "chapter 1 introduction"
        )
        self.assertEqual(s_exact, 1.0)
        self.assertLess(s_specific, 0.70)
        self.assertGreaterEqual(s_struct, 0.90)

        # 2. Roman footers ("vii", "ix", "xi") extracted into hf_labels align identical-heading Forewords exactly
        pdf = self.root / "input" / "roman_footer_forewords.pdf"
        doc = pymupdf.open()
        _add_text_page(doc, heading="Handbook Cover")  # p.1
        _add_text_page(doc, body="Copyright notice.")  # p.2
        _add_text_page(doc, body="Dedication.")  # p.3
        _add_text_page(doc, heading="Foreword", body="Opening institutional remarks one.", footer="vii")  # p.4
        _add_text_page(doc, body="Signature of Author One.", footer="viii")  # p.5
        _add_text_page(doc, heading="Foreword", body="Opening institutional remarks two.", footer="ix")  # p.6
        _add_text_page(doc, body="Signature of Author Two.", footer="x")  # p.7
        _add_text_page(doc, heading="Foreword", body="Opening institutional remarks three.", footer="xi")  # p.8
        _add_text_page(doc, heading="Contents", body="Foreword ... vii\nChapter 1 ... 1\n", footer="xii")  # p.9
        for p in range(10, 35):
            pr = p - 9
            _add_text_page(
                doc,
                heading=("Chapter 1: Main Topic" if p == 10 else "Chapter 2: Results" if p == 22 else ""),
                footer=str(pr),
            )
        doc.save(str(pdf))
        feats, bsz = bs.features._extract_book_page_features(doc)
        doc.close()
        self.assertIn("vii", feats[3]["hf_labels"])
        self.assertIn("ix", feats[5]["hf_labels"])
        self.assertIn("xi", feats[7]["hf_labels"])

        om = bs.alignment._build_offset_model(feats, {}, {9})
        entries = [
            {"label": "", "title": "Foreword: Director Alpha of National Institute", "printed_page": "vii", "level": 1},
            {"label": "", "title": "Foreword: Director Beta of Regional Commission", "printed_page": "ix", "level": 1},
            {"label": "", "title": "Foreword: Director Gamma of Research Board", "printed_page": "xi", "level": 1},
            {"label": "Chapter 1", "title": "Main Topic", "printed_page": "1", "level": 1},
            {"label": "Chapter 2", "title": "Results", "printed_page": "13", "level": 1},
        ]
        res = bs.alignment._align_primary_entries_two_phase(
            entries, feats, bsz, om, {9}, {}, min_body_page=10, max_page=34
        )
        self.assertEqual([r["pdf_page"] for r in res], [4, 6, 8, 10, 22])


if __name__ == "__main__":
    unittest.main()
