"""Tier 0 embedded bookmark validation/flattening and Tier 1 visual printed-TOC detection (1-col & 2-col)."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from . import constants
from .constants import (
    _AUX_BOOKMARK_CONTAINER_RE,
    _BACK_MATTER_INDEX_SUFFIX_RE,
    _BACK_MATTER_RE,
    _BARE_APPENDIX_TITLE_RE,
    _BARE_SPLIT_CHAPTER_LABEL_RE,
    _BARE_TOC_STRUCTURAL_LABEL_RE,
    _BARE_WRAPPER_BACK_RE,
    _CHAPTER_END_SECTION_RE,
    _EXPLICIT_CHAPTER_OR_PART_RE,
    _FILENAME_BOOKMARK_RE,
    _FRONT_MATTER_RE,
    _LEADING_BULLET_RE,
    _LONG_DOT_LEADER_RE,
    _MONTH_YEAR_TAIL_RE,
    _NON_TOC_LIST_RE,
    _PART_LABEL_RE,
    _RUNNING_TOC_HEADER_RE,
    _SECTION_LABEL_RE,
    _STOPWORDS,
    _TOC_DOTTED_RE,
    _TOC_HEADING_RE,
    _TOC_LINE_LEADING_PAGE_RE,
    _TOC_LINE_TRAILING_PAGE_RE,
    _TOC_PAGE_TOKEN_RE,
    _TOC_PROSE_MENTION_RE,
    _TOC_STOP_PROSE_HEAD_RE,
    _TOC_TABLE_HEADER_RE,
    _WEAK_TOC_HEAD_END_RE,
    _WORD_INTERNAL_BOOKMARK_RE,
    MAX_TOC_BYTES_OUT,
    MAX_TOC_PAGES_OUT,
    MIN_TOC_COVERAGE_RATIO,
    TOC_SCAN_WINDOW,
    _avg_entry_page_gap,
    _clean_bookmark_title,
    _display_bbox,
    _entry_numeric_page,
    _normalize_pua_digits,
    _normalize_text,
    _page_rotation_matrix,
    _parse_bare_roman_part,
)

def _choose_primary_level(entries: list[dict[str, Any]], total_pages: int = 0) -> int:
    """Choose level 1 by default; promote to level 2 when level 1 only holds Part dividers."""
    _ = total_pages
    by_level: Counter[int] = Counter(int(e.get("level", 1)) for e in entries)
    if not by_level:
        return 1
    min_lvl = min(by_level)
    lvl1 = [e for e in entries if int(e.get("level", 1)) == min_lvl]
    lvl2 = [e for e in entries if int(e.get("level", 1)) == min_lvl + 1]
    if not lvl2:
        return min_lvl

    # Case 0: Single root book-title wrapper (e.g. L1="Moby Dick" or "War and Peace" wrapping all L2 chapters)
    # ALWAYS descend to level 2 regardless of average chapter length.
    if len(lvl1) == 1 and len(lvl2) >= 2:
        return min_lvl + 1

    non_fb_lvl1 = [
        e
        for e in lvl1
        if not _FRONT_MATTER_RE.match((e.get("title") or "").strip())
        and not _BACK_MATTER_RE.match((e.get("title") or "").strip())
    ]

    # Case 1: Explicit Part / Book / Section wrappers (e.g. "Part I", "Phần 1"),
    # or <=2 non-front/back top-level wrappers whose level-2 children have chapter-sized spans (>= 8p avg).
    # For "Section N" top-level wrappers (like FJC Benchbook's Section 1..7 wrapping 2-4p 1.01 checklists),
    # require chapter-sized avg_lvl2 >= 8.0 AND non-decimal child titles before promoting.
    part_like = sum(1 for e in lvl1 if _PART_LABEL_RE.match((e.get("title") or "").strip()))
    section_like = sum(1 for e in lvl1 if _SECTION_LABEL_RE.match((e.get("title") or "").strip()))
    if (
        len(non_fb_lvl1) <= 12
        and len(lvl1) <= 25
        and len(lvl2) >= max(4, part_like * 2)
        and part_like >= max(2, len(non_fb_lvl1) // 2)
    ):
        if section_like > 0 and (part_like - section_like) == 0:
            avg_sec_lvl2 = _avg_entry_page_gap(lvl2)
            dec_sub_cnt = sum(
                1 for e in lvl2 if re.match(r"^\d+\.\d+\b", (e.get("title") or "").strip())
            )
            if avg_sec_lvl2 is not None and avg_sec_lvl2 >= 8.0 and dec_sub_cnt < max(2, len(lvl2) // 2):
                return min_lvl + 1
        else:
            return min_lvl + 1
    if len(lvl1) <= 3 and len(lvl2) >= 6:
        avg_lvl2 = _avg_entry_page_gap(lvl2)
        if avg_lvl2 is not None and avg_lvl2 >= 8.0:
            return min_lvl + 1
    if len(non_fb_lvl1) == 1 and len(lvl2) >= 4:
        # Single non-front/back container (e.g. World Bank L1="Overview" wrapping numbered L2 chapters 1, 2, 3)
        numbered_l2 = sum(
            1 for e in lvl2 if re.match(r"^(?:(?:chapter|ch\.?)\s+)?\d+(?:[.:]|\s+)\S", (e.get("title") or "").strip(), re.IGNORECASE)
        )
        avg_lvl2 = _avg_entry_page_gap(lvl2)
        if numbered_l2 >= 2 and avg_lvl2 is not None and avg_lvl2 >= 8.0:
            return min_lvl + 1

    # Case 2: Strict 3-condition structural check for LaTeX-style bare Roman Parts ("I ...", "II ...")
    #   (a) >= 2 entries in lvl1 form an ordered Roman sequence starting at I (1 -> 2 -> ...)
    #   (b) compact body top level (<= 8 non-front/back, <= 25 total incl. front/back) and >= 2x lvl2 chapters
    #   (c) average page span per lvl2 chapter under those Roman Parts >= 8.0 pages
    roman_vals: list[int] = []
    for e in lvl1:
        rv = _parse_bare_roman_part(str(e.get("title") or ""))
        if rv is not None:
            roman_vals.append(rv)
    expected_rom = 1
    for rv in roman_vals:
        if rv == expected_rom:
            expected_rom += 1
    roman_seq_len = expected_rom - 1

    if (
        roman_seq_len >= 2
        and len(non_fb_lvl1) <= 8
        and len(lvl1) <= 25
        and roman_seq_len >= max(2, len(non_fb_lvl1) // 2)
    ):
        roman_lvl2: list[dict[str, Any]] = []
        in_roman_part = False
        for e in entries:
            lvl = int(e.get("level", 1))
            if lvl == min_lvl:
                in_roman_part = _parse_bare_roman_part(str(e.get("title") or "")) is not None
            elif lvl == min_lvl + 1 and in_roman_part:
                roman_lvl2.append(e)
        if len(roman_lvl2) >= max(4, roman_seq_len * 2):
            avg_rom = _avg_entry_page_gap(roman_lvl2)
            if avg_rom is not None and avg_rom >= 8.0:
                return min_lvl + 1

    return min_lvl


def _extract_primary_and_subs(
    entries: list[dict[str, Any]],
    primary_lvl: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract primary chapter list and subsection list, preserving Part dividers and standalone lvl1 front/back."""
    if not entries:
        return [], []
    min_lvl = min(int(e.get("level", 1)) for e in entries)
    if primary_lvl <= min_lvl:
        primaries = []
        subs = []
        cur_primary: dict[str, Any] | None = None
        for e in entries:
            lvl = int(e.get("level", 1))
            if lvl == primary_lvl:
                item = dict(e)
                item["_has_own_children"] = False
                item["_first_child_page"] = None
                primaries.append(item)
                cur_primary = item
            elif lvl == primary_lvl + 1:
                if cur_primary is not None:
                    cur_primary["_has_own_children"] = True
                    cp = int(e.get("pdf_page", 0))
                    if cp > 0 and (cur_primary["_first_child_page"] is None or cp < cur_primary["_first_child_page"]):
                        cur_primary["_first_child_page"] = cp
                sub_item = dict(e)
                sub_item["sub_depth"] = 1
                subs.append(sub_item)
            elif lvl == primary_lvl + 2:
                sub_item = dict(e)
                sub_item["sub_depth"] = 2
                subs.append(sub_item)
        return _demote_repeated_chapter_end_sections(_merge_split_chapter_bookmarks(primaries), subs)

    parent_lvl = primary_lvl - 1
    primaries: list[dict[str, Any]] = []
    subs: list[dict[str, Any]] = []

    parent_titles = [str(e.get("title") or "").strip() for e in entries if int(e.get("level", 1)) == parent_lvl]
    is_single_root_wrapper = len(parent_titles) == 1
    has_labeled_parts = any(
        _PART_LABEL_RE.match(t) or (_parse_bare_roman_part(t) is not None) for t in parent_titles
    )

    idx = 0
    n = len(entries)
    cur_pre: dict[str, Any] | None = None
    # Any primary-level entries before the first parent_lvl node
    while idx < n and int(entries[idx].get("level", 1)) != parent_lvl:
        lvl = int(entries[idx].get("level", 1))
        if lvl == primary_lvl:
            item = dict(entries[idx])
            item["_has_own_children"] = False
            primaries.append(item)
            cur_pre = item
        elif lvl == primary_lvl + 1:
            if cur_pre is not None:
                cur_pre["_has_own_children"] = True
            sub_item = dict(entries[idx])
            sub_item["sub_depth"] = 1
            subs.append(sub_item)
        elif lvl == primary_lvl + 2:
            sub_item = dict(entries[idx])
            sub_item["sub_depth"] = 2
            subs.append(sub_item)
        idx += 1

    while idx < n:
        parent = entries[idx]
        idx += 1
        desc: list[dict[str, Any]] = []
        while idx < n and int(entries[idx].get("level", 1)) != parent_lvl:
            desc.append(entries[idx])
            idx += 1

        direct = [d for d in desc if int(d.get("level", 1)) == primary_lvl]
        grand = [d for d in desc if int(d.get("level", 1)) == primary_lvl + 1]
        p_title = str(parent.get("title") or "").strip()
        is_fb = bool(_FRONT_MATTER_RE.match(p_title) or _BACK_MATTER_RE.match(p_title))
        is_labeled_part = bool(_PART_LABEL_RE.match(p_title) or (_parse_bare_roman_part(p_title) is not None))

        if is_single_root_wrapper:
            unwrap_parent = bool(direct)
        elif has_labeled_parts:
            # In mixed-level trees (e.g. Chapter 1 "Introduction" at L1 before "Part I"),
            # ONLY unwrap genuine Part wrappers; keep standalone L1 chapters intact and route their L2 children to subs.
            unwrap_parent = bool(direct and is_labeled_part and not is_fb)
        else:
            decimal_sub_cnt = sum(
                1 for d in direct if re.match(r"^\d+\.\d+\b", str(d.get("title") or "").strip())
            )
            looks_like_chapter = bool(
                _EXPLICIT_CHAPTER_OR_PART_RE.match(p_title)
                or re.match(r"^\d+(?:\.|:)?\s+", p_title)
                or re.match(r"^introduction\b", p_title, re.IGNORECASE)
            )
            unwrap_parent = bool(
                direct and not is_fb and not looks_like_chapter and decimal_sub_cnt < max(1, len(direct) // 2)
            )

        if unwrap_parent:
            # For a single root book-title wrapper (e.g. L1="War and Peace" / "Moby Dick" at p.1),
            # drop the root title node so pages before its first child cleanly form `00_front_matter`.
            # For real Part dividers (Part I, Part II, Overview...), emit as a Part divider so 0-2p dividers
            # absorb cleanly into the first chapter while >2p Part intros remain preserved.
            if not is_single_root_wrapper:
                p_div = dict(parent)
                p_div["is_part_divider"] = True
                primaries.append(p_div)
            cur_d: dict[str, Any] | None = None
            for d in desc:
                dlvl = int(d.get("level", 1))
                if dlvl == primary_lvl:
                    d_item = dict(d)
                    d_item["_has_own_children"] = False
                    d_item["_first_child_page"] = None
                    primaries.append(d_item)
                    cur_d = d_item
                elif dlvl == primary_lvl + 1:
                    if cur_d is not None:
                        cur_d["_has_own_children"] = True
                        cp = int(d.get("pdf_page", 0))
                        if cp > 0 and (cur_d["_first_child_page"] is None or cp < cur_d["_first_child_page"]):
                            cur_d["_first_child_page"] = cp
                    g_item = dict(d)
                    g_item["sub_depth"] = 1
                    subs.append(g_item)
                elif dlvl == primary_lvl + 2:
                    gg_item = dict(d)
                    gg_item["sub_depth"] = 2
                    subs.append(gg_item)
        else:
            # Standalone lvl1 section (Front Matter, Chapter 1 Introduction, Solutions, Appendix, Index)
            p_item = dict(parent)
            p_item["_has_own_children"] = bool(direct)
            direct_pages = [int(d.get("pdf_page", 0)) for d in direct if int(d.get("pdf_page", 0)) > 0]
            p_item["_first_child_page"] = min(direct_pages) if direct_pages else None
            primaries.append(p_item)
            for d in direct:
                d_sub = dict(d)
                d_sub["sub_depth"] = 1
                subs.append(d_sub)
            for g in grand:
                g_sub = dict(g)
                g_sub["sub_depth"] = 2
                subs.append(g_sub)

    return _demote_repeated_chapter_end_sections(_merge_split_chapter_bookmarks(primaries), subs)


def _merge_split_chapter_bookmarks(primaries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Combine consecutive same-page `(Chapter N, Title)` bookmarks (e.g. Saylor/Flat World) into `Chapter N: Title`."""
    if len(primaries) < 2:
        return primaries
    merged: list[dict[str, Any]] = []
    idx = 0
    while idx < len(primaries):
        cur = primaries[idx]
        if idx + 1 < len(primaries):
            nxt = primaries[idx + 1]
            cur_p = _entry_numeric_page(cur)
            nxt_p = _entry_numeric_page(nxt)
            cur_t = str(cur.get("title") or "").strip()
            nxt_t = str(nxt.get("title") or "").strip()
            if (
                cur_p is not None
                and cur_p == nxt_p
                and not cur.get("is_part_divider")
                and not nxt.get("is_part_divider")
                and _BARE_SPLIT_CHAPTER_LABEL_RE.match(cur_t)
                and nxt_t
                and not _BARE_SPLIT_CHAPTER_LABEL_RE.match(nxt_t)
                and not _FRONT_MATTER_RE.match(nxt_t)
                and not _BACK_MATTER_RE.match(nxt_t)
            ):
                comb = dict(cur)
                comb["title"] = f"{cur_t.rstrip('.: ')}: {nxt_t}"
                comb["_has_own_children"] = bool(cur.get("_has_own_children") or nxt.get("_has_own_children"))
                if comb.get("_first_child_page") is None:
                    comb["_first_child_page"] = nxt.get("_first_child_page")
                merged.append(comb)
                idx += 2
                continue
        merged.append(cur)
        idx += 1
    return merged


def _demote_repeated_chapter_end_sections(
    primaries: list[dict[str, Any]],
    subs: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Demote repeated unnumbered end-of-chapter sections (e.g. `Exercises` after every chapter) into `subs`.

    Never demotes a single back-of-book section (count < 2), numbered chapters, or long (>20p) sections.
    """
    if len(primaries) < 3:
        return primaries, subs

    end_counts: Counter[str] = Counter()
    for e in primaries:
        t = str(e.get("title") or "").strip()
        if not e.get("is_part_divider") and _CHAPTER_END_SECTION_RE.match(t):
            key = _normalize_text(t, strip_accents=True)
            if key:
                end_counts[key] += 1

    repeated_keys = {k for k, cnt in end_counts.items() if cnt >= 2}
    if not repeated_keys:
        return primaries, subs

    kept: list[dict[str, Any]] = []
    demoted: list[dict[str, Any]] = []
    for idx, e in enumerate(primaries):
        t = str(e.get("title") or "").strip()
        key = _normalize_text(t, strip_accents=True)
        if idx > 0 and not e.get("is_part_divider") and key in repeated_keys:
            cur_p = _entry_numeric_page(e)
            nxt_p = _entry_numeric_page(primaries[idx + 1]) if idx + 1 < len(primaries) else None
            span_ok = (cur_p is None or nxt_p is None) or (0 <= (nxt_p - cur_p) <= 20)
            if span_ok:
                demoted.append(dict(e))
                continue
        kept.append(e)

    if not demoted:
        return primaries, subs
    merged_subs = list(subs) + demoted
    merged_subs.sort(key=lambda item: _entry_numeric_page(item) or 0)
    return kept, merged_subs


def _extract_page_heading_lines(page: Any) -> tuple[int, list[tuple[float, int, str, frozenset[str]]]]:
    """Extract cached non-header/footer normalized lines `(y0_norm, char_len, norm, token_set)` plus total text chars."""
    h_pg = max(1.0, float(page.rect.height))
    rot_mat = _page_rotation_matrix(page)
    raw = page.get_text("dict")
    lines_out: list[tuple[float, int, str, frozenset[str]]] = []
    total_chars = 0
    for blk in raw.get("blocks", []):
        if blk.get("type") != 0:
            continue
        for ln in blk.get("lines", []):
            spans = ln.get("spans", [])
            ltxt = _clean_bookmark_title("".join(sp.get("text", "") for sp in spans))
            if not ltxt:
                continue
            total_chars += len(ltxt)
            _, dy0, _, _ = _display_bbox(ln["bbox"], rot_mat)
            y0n = dy0 / h_pg
            if y0n < 0.025 or y0n > 0.93:
                continue
            # Preserve narrow-margin large/bold chapter/appendix headings at y0=0.025..0.065 (e.g. AsciiDoc),
            # while still skipping small running headers sitting in the top 6.5% band.
            if y0n < 0.065:
                max_sz = max((float(sp.get("size", 0.0) or 0.0) for sp in spans if (sp.get("text") or "").strip()), default=0.0)
                is_bold = any(
                    (int(sp.get("flags", 0) or 0) & 16)
                    or ("bold" in str(sp.get("font", "") or "").lower())
                    for sp in spans
                    if (sp.get("text") or "").strip()
                )
                if max_sz < 13.0 and not is_bold:
                    continue
            ln_norm = _normalize_text(ltxt, strip_accents=True)
            if not ln_norm:
                continue
            lines_out.append((y0n, len(ltxt), ln_norm, frozenset(ln_norm.split())))
    lines_out.sort(key=lambda item: item[0])
    return total_chars, lines_out


def _cached_lines_match_heading(
    lines: list[tuple[float, int, str, frozenset[str]]],
    title: str,
    *,
    top_only: bool = False,
) -> bool:
    """Match `title` against single lines and consecutive 2-line headings from `_extract_page_heading_lines`."""
    q_norm = _normalize_text(title, strip_accents=True)
    if not q_norm:
        return False
    q_toks = [t for t in q_norm.split() if len(t) >= 3 and t not in _STOPWORDS] or q_norm.split()
    is_plural_appendices = q_norm == "appendices"

    def _matches(y0n: float, raw_len: int, ln_norm: str, ln_set: frozenset[str]) -> bool:
        if top_only and (y0n > 0.35 or raw_len > 110):
            return False
        if ln_norm == q_norm:
            return True
        if is_plural_appendices and raw_len <= 80 and ("appendix" in ln_set or "appendices" in ln_set):
            return True
        if not top_only and len(q_norm) >= 5 and q_norm in ln_norm:
            return True
        if raw_len <= 110 and q_toks:
            if (sum(1 for t in q_toks if t in ln_set) / float(len(q_toks))) >= 0.80:
                return True
        return False

    for idx_ln, (y0n, raw_len, ln_norm, ln_set) in enumerate(lines):
        if _matches(y0n, raw_len, ln_norm, ln_set):
            return True
        # Join adjacent 2-line headings (e.g. "APPENDIX D" + "The Expenditure-Output Model")
        if idx_ln + 1 < len(lines):
            y2, len2, norm2, set2 = lines[idx_ln + 1]
            if 0.0 <= (y2 - y0n) <= 0.09 and (raw_len + len2) <= 120:
                if _matches(y0n, raw_len + 1 + len2, f"{ln_norm} {norm2}", ln_set | set2):
                    return True
    return False


def _snap_off_by_one_bookmarks(
    doc: Any,
    primaries: list[dict[str, Any]],
    subs: list[dict[str, Any]],
    total_pages: int,
) -> list[dict[str, Any]]:
    """Auto-correct classic LaTeX `hyperref` off-by-1/2 (or duplicate-anchor) back-matter bookmarks.

    Uses a per-page line cache + unique page-parse budget so even adversarial duplicate-bookmark bombs
    finish in milliseconds without throttling legitimate multi-appendix books.
    """
    if not primaries or total_pages <= 1:
        return primaries

    out = [dict(e) for e in primaries]
    page_cache: dict[int, tuple[int, list[tuple[float, int, str, frozenset[str]]]]] = {}
    budget = max(1, int(constants.MAX_BOOKMARK_SNAP_UNIQUE_PAGES))
    seen_collisions: set[tuple[str, int]] = set()

    def _get_page_data(p_1based: int) -> tuple[int, list[tuple[float, int, str, frozenset[str]]]] | None:
        if p_1based in page_cache:
            return page_cache[p_1based]
        if len(page_cache) >= budget:
            return None
        data = _extract_page_heading_lines(doc[p_1based - 1])
        page_cache[p_1based] = data
        return data

    for idx, entry in enumerate(out):
        if entry.get("is_part_divider"):
            continue
        title = str(entry.get("title") or "").strip()
        if not title:
            continue
        is_bm = bool(_BACK_MATTER_RE.match(title)) or bool(_BACK_MATTER_INDEX_SUFFIX_RE.match(title))
        if not is_bm:
            continue

        p = int(entry["pdf_page"])
        if p < 1 or p >= total_pages:
            continue

        t_key = _normalize_text(title, strip_accents=True)
        prev_p = int(out[idx - 1]["pdf_page"]) if idx > 0 else 0
        # Skip identical consecutive/repeated duplicate-title collisions on the same broken page (outline bomb guard)
        if idx > 0 and p <= prev_p and (t_key, p) in seen_collisions:
            continue

        cur_data = _get_page_data(p)
        if cur_data is None:
            break
        cur_chars, cur_lines = cur_data
        if _cached_lines_match_heading(cur_lines, title, top_only=False):
            continue

        # Upper bound: strictly before the next primary bookmark that sits strictly after `p`
        upper_bound = total_pages
        for nxt in out[idx + 1 :]:
            np = int(nxt["pdf_page"])
            if np > p:
                upper_bound = np - 1
                break

        # Case 1: Duplicate broken anchor collision (e.g. Index & Bibliography both anchored to last Appendix page)
        if idx > 0 and p <= prev_p and prev_p < upper_bound:
            seen_collisions.add((t_key, p))
            scan_hi = min(upper_bound, prev_p + 60)
            for cand_p in range(prev_p + 1, scan_hi + 1):
                c_data = _get_page_data(cand_p)
                if c_data is None:
                    break
                if _cached_lines_match_heading(c_data[1], title, top_only=True):
                    entry["pdf_page"] = cand_p
                    break
            continue

        # Case 2: Bare wrapper back-matter bookmark (e.g. "Appendices" / "Back Matter", NOT a titled
        # "Appendix D ...") sitting on last prose page of previous chapter right before its own first direct
        # child bookmark at p+1 or p+2 (never fires if its own child already starts on `p`).
        first_child_p = entry.get("_first_child_page")
        if (
            _BARE_WRAPPER_BACK_RE.match(title)
            and first_child_p is not None
            and p < int(first_child_p) <= min(upper_bound, p + 2)
            and cur_chars >= 80
        ):
            entry["pdf_page"] = int(first_child_p)
            continue

        # Case 3: Standard LaTeX off-by-1/2 snap (heading absent on p, crisp top heading on p+1 or p+2)
        snapped_c3 = False
        for cand_p in (p + 1, p + 2):
            if cand_p > upper_bound:
                break
            c_data = _get_page_data(cand_p)
            if c_data is None:
                break
            if _cached_lines_match_heading(c_data[1], title, top_only=True):
                entry["pdf_page"] = cand_p
                snapped_c3 = True
                break
        if snapped_c3:
            continue

        # Case 4: Phantom Pandoc/R Bookdown `# (APPENDIX) Appendix {-}` placeholder anchored onto a
        # subsection page of the preceding chapter (never owns direct children, sits within 1..15p of the
        # next real primary entry, and has no "Appendix"/"Appendices" heading on p..p+2).
        next_primary_p = int(out[idx + 1]["pdf_page"]) if idx + 1 < len(out) else 0
        if (
            idx > 0
            and idx + 1 < len(out)
            and _BARE_APPENDIX_TITLE_RE.match(title)
            and not entry.get("_has_own_children")
            and 0 < (next_primary_p - p) <= 15
            and any(int(s.get("sub_depth", 1)) == 1 and int(s["pdf_page"]) == p for s in subs)
        ):
            entry["_drop_phantom"] = True

    return [e for e in out if not e.get("_drop_phantom")]


def _validate_embedded_toc(raw_toc: list[list[Any]], total_pages: int) -> tuple[bool, list[dict[str, Any]], int]:
    """Validate `doc.get_toc()` and return `(is_valid, normalized_entries, recommended_split_level)`."""
    if not raw_toc or total_pages <= 0:
        return False, [], 1

    # Density-scaled outline bomb protection: allows up to 45k bookmarks on 3,000p manuals,
    # while rejecting pathological bombs (e.g. 20k bookmarks on a 50p PDF) cleanly to Tier 1/2.
    max_raw = min(
        constants.MAX_RAW_TOC_ABS,
        max(constants.MAX_RAW_TOC_FLOOR, int(total_pages) * constants.MAX_RAW_TOC_PER_PAGE),
    )
    if len(raw_toc) > max_raw:
        return False, [], 1

    prune_deep = len(raw_toc) > constants.RAW_TOC_PRUNE_THRESHOLD
    raw_cleaned: list[dict[str, Any]] = []
    for item in raw_toc:
        if len(item) < 3:
            continue
        lvl = max(1, int(item[0]))
        if prune_deep and lvl > 3:
            continue
        title = _clean_bookmark_title(item[1], max_chars=constants.MAX_BOOKMARK_TITLE_CHARS)
        page = int(item[2])
        if not title or page < 1 or page > total_pages:
            continue
        raw_cleaned.append({"level": lvl, "title": title, "pdf_page": page})

    raw_valid_count = len(raw_cleaned)
    if raw_valid_count < 2:
        return False, [], 1

    # Strip Microsoft Word internal hidden anchors (_Hlk..., _Ref..., _Toc..., _GoBack),
    # Adobe Acrobat "Combine Files" filename bookmarks (*.pdf, Cover-Front, blank-page, Interior-Screen),
    # and auxiliary catalog bookmark containers (BOXES, FIGURES, TABLES, MAPS...) along with their child subtrees.
    cleaned: list[dict[str, Any]] = []
    word_junk_count = 0
    file_junk_count = 0
    idx_rc = 0
    n_rc = len(raw_cleaned)
    while idx_rc < n_rc:
        entry = raw_cleaned[idx_rc]
        t_clean = entry["title"]
        lvl = entry["level"]
        if _WORD_INTERNAL_BOOKMARK_RE.match(t_clean):
            word_junk_count += 1
            idx_rc += 1
            continue
        if _FILENAME_BOOKMARK_RE.match(t_clean):
            file_junk_count += 1
            idx_rc += 1
            continue
        has_child = (idx_rc + 1 < n_rc) and (raw_cleaned[idx_rc + 1]["level"] > lvl)
        if _AUX_BOOKMARK_CONTAINER_RE.match(t_clean) and (has_child or t_clean.lower().startswith("list of ")):
            # Skip container AND its entire child subtree (prevents World Bank BOXES/FIGURES/TABLES from
            # breaking monotonicity or slicing real chapters in half).
            idx_rc += 1
            while idx_rc < n_rc and raw_cleaned[idx_rc]["level"] > lvl:
                idx_rc += 1
            continue
        cleaned.append(entry)
        idx_rc += 1

    if len(cleaned) < 2:
        return False, [], 1

    distinct_pages = {e["pdf_page"] for e in cleaned}
    if len(distinct_pages) < 2:
        return False, [], 1

    # Check monotonicity across primary-level candidates
    primary_lvl = _choose_primary_level(cleaned, total_pages=total_pages)
    primaries, subs = _extract_primary_and_subs(cleaned, primary_lvl)
    if len(primaries) < 2:
        primaries = cleaned
        subs = []
        primary_lvl = min(e["level"] for e in cleaned)

    non_decreasing = sum(
        1 for i in range(len(primaries) - 1) if primaries[i + 1]["pdf_page"] >= primaries[i]["pdf_page"]
    )
    if len(primaries) > 1 and (non_decreasing / float(len(primaries) - 1)) < 0.85:
        return False, [], 1

    max_p = max(e["pdf_page"] for e in primaries)
    if total_pages >= 20 and max_p < int(total_pages * 0.25):
        return False, [], 1

    # Reject corrupted MS Word bookmark exports that contain heavy _Hlk/_Ref pollution
    # (especially when combined with a large uncovered tail, e.g. UNDP HDR 2025) so Tier 1 reads printed TOC.
    if word_junk_count >= 3 and (
        (word_junk_count / float(raw_valid_count)) >= 0.15
        or (total_pages >= 60 and max_p < int(total_pages * 0.70))
    ):
        return False, [], 1

    # Reject sparse Acrobat-merge / wrapper-only outlines where <=3 entries with <3 subsections
    # leave a single giant unsplit lump covering >85% of a >=80p book.
    if total_pages >= 80 and len(primaries) <= 3 and len(subs) < 3:
        sorted_ps = sorted({int(e["pdf_page"]) for e in primaries})
        spans = [b - a for a, b in zip(sorted_ps, sorted_ps[1:])] + [total_pages - sorted_ps[-1] + 1]
        if max(spans, default=0) > int(total_pages * 0.85):
            return False, [], 1

    # Keep primary_lvl, wrapping Part level above, plus subsection levels L+1 (priority 1a) and L+2 (priority 1b fallback)
    keep_levels = {primary_lvl, primary_lvl + 1, primary_lvl + 2}
    if primary_lvl > 1:
        keep_levels.add(primary_lvl - 1)
    filtered = [e for e in cleaned if e["level"] in keep_levels]
    return True, filtered, primary_lvl


def _group_frags_into_visual_rows(
    frags: list[dict[str, Any]],
    *,
    page_h: float,
    col_left: float,
    col_right: float,
    col_id: int = 0,
) -> list[dict[str, Any]]:
    """Group text fragments within a single column `[col_left, col_right]` into horizontal rows by y-coordinate."""
    if not frags:
        return []
    col_w = max(1.0, col_right - col_left)
    ordered = sorted(frags, key=lambda f: (f["y_mid"], f["x0"]))
    row_groups: list[list[dict[str, Any]]] = []
    row_ymids: list[float] = []
    row_sizes: list[float] = []
    for f in ordered:
        if row_groups:
            tol = max(3.5, 0.42 * max(f["size"], row_sizes[-1]))
            if abs(f["y_mid"] - row_ymids[-1]) <= tol:
                row_groups[-1].append(f)
                n_grp = len(row_groups[-1])
                row_ymids[-1] = ((row_ymids[-1] * (n_grp - 1)) + f["y_mid"]) / float(n_grp)
                row_sizes[-1] = max(row_sizes[-1], f["size"])
                continue
        row_groups.append([f])
        row_ymids.append(f["y_mid"])
        row_sizes.append(f["size"])

    rows: list[dict[str, Any]] = []
    for grp in row_groups:
        grp.sort(key=lambda f: f["x0"])
        parts: list[str] = [grp[0]["text"]]
        for prev_f, cur_f in zip(grp, grp[1:]):
            gap = cur_f["x0"] - prev_f["x1"]
            parts.append("   " if gap >= 18.0 else " ")
            parts.append(cur_f["text"])
        row_text = "".join(parts).strip()
        y0_norm = min(f["y0"] for f in grp) / page_h
        y1_norm = max(f["y1"] for f in grp) / page_h
        x0_rel = (min(f["x0"] for f in grp) - col_left) / col_w
        max_sz = max(f["max_size"] for f in grp)
        has_dots = bool(_TOC_DOTTED_RE.search(row_text))
        is_top_running_toc = y0_norm < 0.085 and bool(_RUNNING_TOC_HEADER_RE.match(row_text))
        is_bare_struct = (not has_dots) and ("   " not in row_text) and bool(_BARE_TOC_STRUCTURAL_LABEL_RE.match(row_text))

        trailing_page = ""
        is_right_aligned_page = False
        if not is_top_running_toc and not is_bare_struct:
            if len(grp) >= 2:
                last_f = grp[-1]
                prev_f = grp[-2]
                last_txt = last_f["text"].strip()
                gap_last = last_f["x0"] - prev_f["x1"]
                head_txt = " ".join(f["text"] for f in grp[:-1]).strip()
                rel_x0 = (last_f["x0"] - col_left) / col_w
                if (
                    len(head_txt) >= 2
                    and _TOC_PAGE_TOKEN_RE.match(last_txt)
                    and (gap_last >= 14.0 or rel_x0 >= 0.65 or has_dots)
                ):
                    trailing_page = last_txt
                    is_right_aligned_page = True

            if not trailing_page and len(row_text) <= 500:
                m = _TOC_LINE_TRAILING_PAGE_RE.match(row_text)
                if m:
                    head_s = m.group("head").strip()
                    pg_s = m.group("page").strip()
                    is_month_year = (not has_dots) and bool(_MONTH_YEAR_TAIL_RE.search(row_text))
                    if not is_month_year and (has_dots or (not _WEAK_TOC_HEAD_END_RE.search(head_s))):
                        trailing_page = pg_s
                        if has_dots or "   " in row_text:
                            is_right_aligned_page = True

        # Left-side page number candidate (e.g. "27 STANDARDS FOR PRESERVATION", "19 “Crossing Bodies”")
        leading_page = ""
        if not trailing_page and not is_top_running_toc and not is_bare_struct and len(row_text) <= 500:
            if len(grp) >= 2:
                first_txt = grp[0]["text"].strip()
                tail_txt = " ".join(f["text"] for f in grp[1:]).strip()
                tail_alpha = tail_txt.lstrip("\"'“‘«")
                first_rel_x0 = (grp[0]["x0"] - col_left) / col_w
                if (
                    first_rel_x0 <= 0.25
                    and _TOC_PAGE_TOKEN_RE.match(first_txt)
                    and len(tail_alpha) >= 3
                    and tail_alpha[0].isalpha()
                ):
                    leading_page = first_txt
            if not leading_page:
                m_lead = _TOC_LINE_LEADING_PAGE_RE.match(row_text)
                if m_lead:
                    leading_page = m_lead.group("page").strip()

        rows.append(
            {
                "text": row_text,
                "y0_norm": y0_norm,
                "y1_norm": y1_norm,
                "x0_rel": x0_rel,
                "x0_abs": min(f["x0"] for f in grp),
                "x1_abs": max(f["x1"] for f in grp),
                "y0_abs": min(f["y0"] for f in grp),
                "y1_abs": max(f["y1"] for f in grp),
                "col_id": col_id,
                "max_size": max_sz,
                "trailing_page": trailing_page,
                "leading_page": leading_page,
                "goto_page": 0,
                "is_right_aligned_page": is_right_aligned_page,
                "has_dots": has_dots,
            }
        )
    return rows


def _find_column_gutters(
    frags: list[dict[str, Any]],
    page_w: float,
    lo_frac: float,
    hi_frac: float,
    *,
    min_gap: float = 6.0,
) -> list[float]:
    """Sweep-line interval union over horizontal fragment spans to locate exact whitespace gutters `[lo_frac, hi_frac]`."""
    if not frags:
        return []
    intervals = sorted((f["x0"], f["x1"]) for f in frags)
    cur_end = intervals[0][1]
    lo_x = page_w * lo_frac
    hi_x = page_w * hi_frac
    gutters: list[float] = []
    for x0, x1 in intervals[1:]:
        if x0 - cur_end >= min_gap:
            mid = 0.5 * (cur_end + x0)
            if lo_x <= mid <= hi_x:
                gutters.append(mid / page_w)
        if x1 > cur_end:
            cur_end = x1
    return gutters


def _attach_goto_links_to_rows(page: Any, rows: list[dict[str, Any]]) -> None:
    """Attach forward internal PDF `LINK_GOTO` target pages onto unnumbered TOC rows (zero work on numbered TOCs)."""
    if not rows:
        return
    printed_toc_cnt = sum(1 for r in rows if r.get("trailing_page") or r.get("leading_page"))
    if printed_toc_cnt >= 4:
        return
    get_links = getattr(page, "get_links", None)
    if not callable(get_links):
        return
    try:
        links = get_links() or []
    except Exception:
        return
    cur_pg = int(getattr(page, "number", 0) or 0) + 1
    fwd_links: list[tuple[float, float, float, float, int]] = []
    for lk in links:
        # PyMuPDF LINK_GOTO == 1
        if lk.get("kind") != 1 or "page" not in lk:
            continue
        t_pg = int(lk["page"]) + 1
        if t_pg <= cur_pg + 1:
            continue
        frm = lk.get("from")
        if frm is None:
            continue
        fwd_links.append((float(frm.x0), float(frm.y0), float(frm.x1), float(frm.y1), t_pg))
    if len(fwd_links) < 6:
        return
    for r in rows:
        if r.get("trailing_page") or r.get("leading_page"):
            continue
        ry0, ry1 = float(r.get("y0_abs", 0.0)), float(r.get("y1_abs", 0.0))
        rx0, rx1 = float(r.get("x0_abs", 0.0)), float(r.get("x1_abs", 0.0))
        ry_mid = 0.5 * (ry0 + ry1)
        for lx0, ly0, lx1, ly1, t_pg in fwd_links:
            if (ly0 - 2.0) <= ry_mid <= (ly1 + 2.0) and rx0 <= lx1 + 4.0 and rx1 >= lx0 - 4.0:
                r["goto_page"] = t_pg
                break


def _goto_link_stats(rows: list[dict[str, Any]], *, has_heading: bool = False) -> tuple[int, list[int], bool]:
    """Validate whether `rows` form a genuine monotonic hyperlinked unnumbered TOC."""
    linked = [int(r["goto_page"]) for r in rows if int(r.get("goto_page") or 0) > 0]
    if len(linked) < 8:
        return 0, [], False
    inc_pairs = sum(1 for a, b in zip(linked, linked[1:]) if 0 <= b - a <= 250)
    if (inc_pairs / float(len(linked) - 1)) < 0.75:
        return 0, [], False
    min_span = 8 if (has_heading or len(linked) >= 12) else 20
    if (max(linked) - min(linked)) < min_span:
        return 0, [], False
    return len(linked), linked, True


def _leading_page_stats(rows: list[dict[str, Any]]) -> tuple[int, list[int], bool]:
    """Validate whether `rows` form a genuine left-side-page-numbered TOC (filtering out 1,2,3... enumerations)."""
    lead_rows = [r for r in rows if r.get("leading_page") and not r.get("trailing_page")]
    if len(lead_rows) < 4:
        return 0, [], False
    lead_ints = [int(r["leading_page"]) for r in lead_rows if r["leading_page"].isdigit()]
    if lead_ints and all(1800 <= x <= 2099 for x in lead_ints):
        return 0, [], False
    clean_ints = [x for x in lead_ints if not (1800 <= x <= 2099)]
    if len(clean_ints) < 2:
        return 0, [], False
    inc_pairs = sum(1 for a, b in zip(clean_ints, clean_ints[1:]) if 0 <= b - a <= 250)
    if (inc_pairs / float(len(clean_ints) - 1)) < 0.65:
        return 0, [], False
    step_eq_1 = sum(1 for a, b in zip(clean_ints, clean_ints[1:]) if b - a == 1)
    if (step_eq_1 / float(len(clean_ints) - 1)) >= 0.65:
        return 0, [], False
    jumps_ge2 = sum(1 for a, b in zip(clean_ints, clean_ints[1:]) if 2 <= b - a <= 250)
    roman_count = sum(1 for r in lead_rows if not r["leading_page"].isdigit())
    min_jumps = max(2, int(len(clean_ints) * 0.25))
    has_page_spread = (
        (max(clean_ints) >= 15 and jumps_ge2 >= min_jumps and max(clean_ints) >= len(clean_ints) + 4)
        or (roman_count >= 2 and jumps_ge2 >= 1)
    )
    if not has_page_spread:
        return 0, [], False
    return len(lead_rows), clean_ints, True


def _extract_visual_rows(page: Any) -> list[dict[str, Any]]:
    """Reconstruct visual horizontal rows by y-coordinate (handles 1-column, 2-column, and rotated TOC layouts)."""
    rect = page.rect
    page_h = max(1.0, float(rect.height))
    page_w = max(1.0, float(rect.width))
    rot_mat = _page_rotation_matrix(page)
    raw = page.get_text("dict")
    frags: list[dict[str, Any]] = []
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            if not spans:
                continue
            pieces: list[str] = []
            weighted_size = 0.0
            max_size = 0.0
            char_count = 0
            for sp in spans:
                t = _normalize_pua_digits(sp.get("text", ""))
                if not t:
                    continue
                pieces.append(t)
                stripped = t.strip()
                if stripped:
                    sz = float(sp.get("size", 0.0) or 0.0)
                    max_size = max(max_size, sz)
                    weighted_size += sz * len(stripped)
                    char_count += len(stripped)
            text = _clean_bookmark_title("".join(pieces))
            if not text or char_count == 0:
                continue
            bbox = line.get("bbox", (0.0, 0.0, 0.0, 0.0))
            x0, y0, x1, y1 = _display_bbox(bbox, rot_mat)
            frags.append(
                {
                    "text": text,
                    "x0": x0,
                    "y0": y0,
                    "x1": x1,
                    "y1": y1,
                    "y_mid": 0.5 * (y0 + y1),
                    "size": weighted_size / float(char_count),
                    "max_size": max_size,
                }
            )

    if not frags:
        return []

    # Check strictly for a 2-column TOC page (both left half and right half carry independent TOC rows —
    # either trailing right-side page numbers OR validated left-side page numbers — separated by a clean vertical
    # gutter with minimal cross-gutter fragments). Keep body band 0.04..0.97 so narrow-margin 2-col / 2-up TOCs
    # (e.g. UNDP p.12-13 at y0=0.072, rotated 2-up LaValle p.3 at y1=0.955) split cleanly while spanning top
    # headings up to y0=0.18 still emit intact.
    header_frags = [f for f in frags if (f["y0"] / page_h) < 0.04]
    footer_frags = [f for f in frags if (f["y1"] / page_h) > 0.97]
    body_frags = [f for f in frags if 0.04 <= (f["y0"] / page_h) and (f["y1"] / page_h) <= 0.97]

    if len(body_frags) >= 12:
        # Try 2-column TOC split (standard y0<=0.18 header band, plus extended y0<=0.38 card-TOC top band
        # such as glossy corporate reports with a front-matter list above 2 columns).
        # Discover exact empty vertical gutters via sweep-line so slightly shifted recto/verso margins
        # (e.g. FAA PHAK gutter at 0.532) are never missed by a coarse fixed grid.
        best_split: tuple[
            float, float, list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]
        ] | None = None
        for top_cut in (0.18, 0.38):
            below_frags = [f for f in body_frags if (f["y0"] / page_h) > top_cut]
            top_band = [f for f in body_frags if (f["y0"] / page_h) <= top_cut]
            # In standard top_cut=0.18 mode, partition ALL body_frags so col 1/2 entries sitting at y=0.04..0.18
            # stay inside their own columns while only genuinely spanning headings go to top_span.
            # In extended top_cut=0.38 mode, keep top_band spanning above the columns and split below_frags only.
            part_pool = body_frags if top_cut <= 0.18 else below_frags
            if len(part_pool) < 10:
                continue
            gutter_pool = below_frags if len(below_frags) >= 8 else part_pool
            cand_fracs: list[float] = []
            for gf in _find_column_gutters(gutter_pool, page_w, 0.38, 0.62, min_gap=6.0):
                if all(abs(gf - existing) > 0.004 for existing in cand_fracs):
                    cand_fracs.append(gf)
            for gf in (0.42, 0.45, 0.48, 0.50, 0.52, 0.55, 0.58):
                if all(abs(gf - existing) > 0.004 for existing in cand_fracs):
                    cand_fracs.append(gf)
            for frac in cand_fracs:
                sx = page_w * frac
                left_f: list[dict[str, Any]] = []
                right_f: list[dict[str, Any]] = []
                span_f: list[dict[str, Any]] = []
                for f in part_pool:
                    x_mid = 0.5 * (f["x0"] + f["x1"])
                    if f["x1"] <= sx + 2.0 and x_mid < sx:
                        left_f.append(f)
                    elif f["x0"] >= sx - 2.0 and x_mid >= sx:
                        right_f.append(f)
                    else:
                        span_f.append(f)
                if len(left_f) < 6 or len(right_f) < 2:
                    continue
                non_head_span = [f for f in span_f if (f["y0"] / page_h) > top_cut]
                if len(non_head_span) > max(2, int(len(part_pool) * 0.08)):
                    continue
                left_rows = _group_frags_into_visual_rows(left_f, page_h=page_h, col_left=0.0, col_right=sx, col_id=1)
                right_rows = _group_frags_into_visual_rows(right_f, page_h=page_h, col_left=sx, col_right=page_w, col_id=2)
                l_toc = sum(1 for r in left_rows if r["trailing_page"])
                r_toc = sum(1 for r in right_rows if r["trailing_page"])
                gutter_w = min(f["x0"] for f in right_f) - max(f["x1"] for f in left_f)
                lone_nums = sum(
                    1
                    for r in (left_rows + right_rows)
                    if len(r["text"]) <= 5 and not r["text"].isalpha() and any(ch.isdigit() for ch in r["text"])
                )
                geom_adj = (
                    -float(len(non_head_span)) * 3.0
                    - float(lone_nums) * 1.5
                    - abs(frac - 0.50) * 45.0
                    + (2.0 if gutter_w >= 8.0 else (-4.0 if gutter_w < 2.0 else 0.0))
                    - (2.5 if top_cut > 0.18 else 0.0)
                )
                score_2col: float | None = None
                if len(right_f) >= 6 and l_toc >= 4 and r_toc >= 4:
                    score_2col = float(l_toc + r_toc) + geom_adj
                elif l_toc >= 10 and r_toc >= 2 and len(non_head_span) == 0 and gutter_w >= 8.0:
                    l_t_ints = [int(r["trailing_page"]) for r in left_rows if r["trailing_page"].isdigit()]
                    r_t_ints = [int(r["trailing_page"]) for r in right_rows if r["trailing_page"].isdigit()]
                    # Also accept letter-hyphenated tail pages (e.g. FAA Appendix A-1, Glossary G-1, Index I-1)
                    has_alpha_tail = any(
                        "-" in r["trailing_page"] and r["trailing_page"][0].isalpha()
                        for r in right_rows
                        if r["trailing_page"]
                    )
                    if (l_t_ints and r_t_ints and max(l_t_ints) <= min(r_t_ints) + 2) or has_alpha_tail:
                        score_2col = float(l_toc + r_toc) + geom_adj
                if score_2col is None and len(right_f) >= 6:
                    l_lead, l_ints, l_ok = _leading_page_stats(left_rows)
                    r_lead, r_ints, r_ok = _leading_page_stats(right_rows)
                    if l_ok and r_ok and max(l_ints) <= min(r_ints) + 5:
                        score_2col = float(l_lead + r_lead) + geom_adj
                if score_2col is not None and (best_split is None or score_2col > best_split[0]):
                    top_span = (
                        [f for f in span_f if (f["y0"] / page_h) <= 0.18]
                        if top_cut <= 0.18
                        else list(top_band) + [f for f in span_f if (f["y0"] / page_h) <= top_cut]
                    )
                    best_split = (score_2col, sx, left_rows, right_rows, top_span, non_head_span)

        # Check for 3-column card/magazine TOC (e.g. IRENA p.7 with Ch.3 / Ch.4 / Ch.5 side-by-side below y=0.35).
        # Run unconditionally when len(body_frags) >= 15 because a 3-column page can also spuriously satisfy a 2-col cut
        # between col 1 and cols 2+3; requiring 3 independent monotonically progressive columns prevents false 3-col splits.
        best_3col: tuple[
            float, list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]
        ] | None = None
        if len(body_frags) >= 15:
            below3 = [f for f in body_frags if (f["y0"] / page_h) > 0.35]
            top3 = [f for f in body_frags if (f["y0"] / page_h) <= 0.35]
            g1s = _find_column_gutters(below3, page_w, 0.28, 0.44, min_gap=6.0)
            g2s = _find_column_gutters(below3, page_w, 0.56, 0.72, min_gap=6.0)
            for f1 in g1s[:3]:
                for f2 in g2s[:3]:
                    if (f2 - f1) < 0.20:
                        continue
                    sx1, sx2 = page_w * f1, page_w * f2
                    c1_f, c2_f, c3_f, sp3_f = [], [], [], []
                    for f in below3:
                        xm = 0.5 * (f["x0"] + f["x1"])
                        if f["x1"] <= sx1 + 2.0 and xm < sx1:
                            c1_f.append(f)
                        elif f["x0"] >= sx1 - 2.0 and f["x1"] <= sx2 + 2.0 and sx1 <= xm < sx2:
                            c2_f.append(f)
                        elif f["x0"] >= sx2 - 2.0 and xm >= sx2:
                            c3_f.append(f)
                        else:
                            sp3_f.append(f)
                    if min(len(c1_f), len(c2_f), len(c3_f)) < 4:
                        continue
                    if len(sp3_f) > max(2, int(len(below3) * 0.06)):
                        continue
                    r1 = _group_frags_into_visual_rows(c1_f, page_h=page_h, col_left=0.0, col_right=sx1, col_id=1)
                    r2 = _group_frags_into_visual_rows(c2_f, page_h=page_h, col_left=sx1, col_right=sx2, col_id=2)
                    r3 = _group_frags_into_visual_rows(c3_f, page_h=page_h, col_left=sx2, col_right=page_w, col_id=3)
                    t1 = [int(r["trailing_page"]) for r in r1 if r["trailing_page"].isdigit()]
                    t2 = [int(r["trailing_page"]) for r in r2 if r["trailing_page"].isdigit()]
                    t3 = [int(r["trailing_page"]) for r in r3 if r["trailing_page"].isdigit()]
                    if len(t1) >= 3 and len(t2) >= 3 and len(t3) >= 3:
                        if max(t1) <= min(t2) + 5 and max(t2) <= min(t3) + 5:
                            sc3 = float(len(t1) + len(t2) + len(t3)) - float(len(sp3_f)) * 3.0
                            if best_3col is None or sc3 > best_3col[0]:
                                best_3col = (sc3, r1, r2, r3, top3, sp3_f)

        if best_3col is not None:
            _, r1, r2, r3, top3, sp3_f = best_3col
            out_rows: list[dict[str, Any]] = []
            if header_frags or top3:
                out_rows.extend(
                    _group_frags_into_visual_rows(header_frags + top3, page_h=page_h, col_left=0.0, col_right=page_w, col_id=0)
                )
            out_rows.extend(r1)
            out_rows.extend(r2)
            out_rows.extend(r3)
            if sp3_f:
                out_rows.extend(
                    _group_frags_into_visual_rows(sp3_f, page_h=page_h, col_left=0.0, col_right=page_w, col_id=0)
                )
            if footer_frags:
                out_rows.extend(
                    _group_frags_into_visual_rows(footer_frags, page_h=page_h, col_left=0.0, col_right=page_w, col_id=0)
                )
            _attach_goto_links_to_rows(page, out_rows)
            return out_rows

        if best_split is not None:
            _, _, left_rows, right_rows, top_span, other_span = best_split
            out_rows = []
            if header_frags or top_span:
                out_rows.extend(
                    _group_frags_into_visual_rows(header_frags + top_span, page_h=page_h, col_left=0.0, col_right=page_w, col_id=0)
                )
            out_rows.extend(left_rows)
            out_rows.extend(right_rows)
            if other_span:
                out_rows.extend(
                    _group_frags_into_visual_rows(other_span, page_h=page_h, col_left=0.0, col_right=page_w, col_id=0)
                )
            if footer_frags:
                out_rows.extend(
                    _group_frags_into_visual_rows(footer_frags, page_h=page_h, col_left=0.0, col_right=page_w, col_id=0)
                )
            _attach_goto_links_to_rows(page, out_rows)
            return out_rows

        # Landscape 2-up facing-page spread where ONLY ONE half is a TOC page and the facing half is
        # Copyright / Acknowledgments / Preface prose (e.g. Museum Multiplicities 964x709 p.4-5).
        if page_w >= page_h * 1.15:
            spread_gutters = _find_column_gutters(body_frags, page_w, 0.45, 0.55, min_gap=12.0)
            for frac in (spread_gutters[:2] or [0.50]):
                sx = page_w * frac
                lf = [f for f in body_frags if f["x1"] <= sx + 2.0 and 0.5 * (f["x0"] + f["x1"]) < sx]
                rf = [f for f in body_frags if f["x0"] >= sx - 2.0 and 0.5 * (f["x0"] + f["x1"]) >= sx]
                sf = [f for f in body_frags if f not in lf and f not in rf]
                if len(lf) < 4 or len(rf) < 4 or len(sf) > max(2, int(len(body_frags) * 0.04)):
                    continue
                if (min(f["x0"] for f in rf) - max(f["x1"] for f in lf)) < 12.0:
                    continue
                lr = _group_frags_into_visual_rows(lf, page_h=page_h, col_left=0.0, col_right=sx, col_id=1)
                rr = _group_frags_into_visual_rows(rf, page_h=page_h, col_left=sx, col_right=page_w, col_id=2)
                half_has_toc = any(
                    (
                        sum(1 for r in hr if r["trailing_page"]) >= 4
                        or _leading_page_stats(hr)[2]
                        or any(len(r["text"]) <= 65 and _TOC_HEADING_RE.search(r["text"]) for r in hr[:5])
                    )
                    for hr in (lr, rr)
                )
                if half_has_toc:
                    out_rows = []
                    if header_frags:
                        out_rows.extend(
                            _group_frags_into_visual_rows(header_frags, page_h=page_h, col_left=0.0, col_right=page_w, col_id=0)
                        )
                    out_rows.extend(lr)
                    out_rows.extend(rr)
                    if sf:
                        out_rows.extend(
                            _group_frags_into_visual_rows(sf, page_h=page_h, col_left=0.0, col_right=page_w, col_id=0)
                        )
                    if footer_frags:
                        out_rows.extend(
                            _group_frags_into_visual_rows(footer_frags, page_h=page_h, col_left=0.0, col_right=page_w, col_id=0)
                        )
                    _attach_goto_links_to_rows(page, out_rows)
                    return out_rows

    out_rows = _group_frags_into_visual_rows(frags, page_h=page_h, col_left=0.0, col_right=page_w, col_id=0)
    _attach_goto_links_to_rows(page, out_rows)
    return out_rows


def _score_row_subset(rows: list[dict[str, Any]], median_sz: float) -> tuple[float, int, bool, list[int]]:
    """Score a single visual-row sequence (whole page or one half of a 2-up facing spread)."""
    if not rows:
        return 0.0, 0, False, []

    # Detect genuine Contents / Table of Contents headings:
    # - Standard top band (y0 <= 0.35) OR dropped chapter-style display title in rows[:3] (y0 <= 0.60, >= 13pt)
    # - Front-of-book "Index" ONLY when paired with a TOC table column header (e.g. "Sl. Chapter/s ... Page No.")
    # - Exclude tiny running headers carrying a page number (e.g. "Contents 7" at y0=0.039, 9pt on ILO p.9)
    has_heading = False
    has_index_word = False
    has_toc_table_hdr = False
    for idx_r, r in enumerate(rows[:6]):
        txt = r["text"]
        if len(txt) > 85:
            continue
        in_heading_zone = (r["y0_norm"] <= 0.35) or (
            idx_r <= 2 and r["y0_norm"] <= 0.60 and r["max_size"] >= 13.0 and not r["trailing_page"]
        )
        if not in_heading_zone:
            continue
        is_tiny_running_hdr = (
            r["y0_norm"] < 0.075
            and r["max_size"] <= max(10.5, median_sz * 1.15)
            and bool(_RUNNING_TOC_HEADER_RE.match(txt))
        )
        if is_tiny_running_hdr:
            continue
        stripped_t = _LEADING_BULLET_RE.sub("", txt).strip()
        if len(stripped_t) <= 65 and (
            _TOC_HEADING_RE.search(stripped_t)
            and not _TOC_PROSE_MENTION_RE.search(txt)
            and not _NON_TOC_LIST_RE.search(stripped_t)
        ):
            has_heading = True
            break
        if stripped_t.lower() == "index":
            has_index_word = True
        if _TOC_TABLE_HEADER_RE.search(stripped_t):
            has_toc_table_hdr = True
    if not has_heading and has_index_word and has_toc_table_hdr:
        has_heading = True

    # Penalize List of Figures / Tables / Illustrations / Graphs / Errata / Revision History ONLY when it is the page
    # heading (within top 5 rows y <= 0.35, no trailing page, and no Contents heading above it).
    is_non_toc_list = False
    has_stop_prose_head = False
    if not has_heading:
        top_non_toc = [r for r in rows[:5] if r["y0_norm"] <= 0.35]
        for r in top_non_toc:
            stripped_h = _LEADING_BULLET_RE.sub("", r["text"]).strip()
            if len(stripped_h) <= 65 and not r["trailing_page"]:
                if _NON_TOC_LIST_RE.search(stripped_h):
                    is_non_toc_list = True
                    break
                if _TOC_STOP_PROSE_HEAD_RE.match(stripped_h):
                    has_stop_prose_head = True

    right_toc_lines = 0
    weak_toc_lines = 0
    dotted_lines = 0
    trailing_ints: list[int] = []
    long_prose_lines = 0

    for r in rows:
        pg_str = r["trailing_page"]
        if pg_str:
            if r["is_right_aligned_page"]:
                right_toc_lines += 1
            else:
                weak_toc_lines += 1
            if r["has_dots"]:
                dotted_lines += 1
            if pg_str.isdigit():
                trailing_ints.append(int(pg_str))
        elif len(r["text"]) >= 75 and not r["text"].endswith((".", ":")):
            long_prose_lines += 1

    toc_lines = right_toc_lines + weak_toc_lines

    # Left-side page-number TOC support (e.g. USNPS, Museum Multiplicities) and hyperlinked unnumbered TOC support
    # (e.g. KeysToRome "Table of Content" with monotonic internal LINK_GOTO targets).
    lead_cnt, lead_ints, lead_ok = _leading_page_stats(rows)
    use_leading = lead_ok and lead_cnt > max(3, toc_lines * 2)
    goto_cnt, goto_ints, goto_ok = (0, [], False)
    use_goto = False
    if not use_leading and toc_lines < 4 and long_prose_lines < 4:
        goto_cnt, goto_ints, goto_ok = _goto_link_stats(rows, has_heading=has_heading)
        use_goto = goto_ok

    if use_leading:
        effective_ints = lead_ints
        effective_lines = lead_cnt
        effective_strong_lines = lead_cnt
    elif use_goto:
        effective_ints = goto_ints
        effective_lines = goto_cnt
        effective_strong_lines = goto_cnt
    else:
        effective_ints = trailing_ints
        effective_lines = toc_lines
        effective_strong_lines = right_toc_lines

    inc_pairs = sum(1 for a, b in zip(effective_ints, effective_ints[1:]) if 0 <= b - a <= 250)
    score = 0.0
    if has_heading:
        score += 6.0
    if use_leading:
        score += min(lead_cnt, 25) * 0.90
    elif use_goto:
        score += min(goto_cnt, 25) * 0.85
    else:
        score += min(right_toc_lines, 25) * 0.95
        score += min(weak_toc_lines, 25) * 0.45
        score += min(dotted_lines, 15) * 0.5
    if len(effective_ints) >= 3:
        inc_ratio = inc_pairs / float(len(effective_ints) - 1)
        if inc_ratio >= 0.55:
            score += 4.5
        elif len(effective_ints) >= 5 and inc_ratio < 0.35:
            score -= 4.0
    if is_non_toc_list:
        score = min(score - 25.0, -5.0)
    if (
        has_stop_prose_head
        and long_prose_lines >= 4
        and dotted_lines < 3
        and (effective_strong_lines < 3 or long_prose_lines >= effective_lines * 2)
    ):
        score = min(score - 15.0, -3.0)
    if long_prose_lines >= 6 and effective_strong_lines < 3:
        score -= 6.0
    elif long_prose_lines >= 12 and long_prose_lines >= effective_lines * 3 and dotted_lines < 3 and not has_heading:
        score -= 8.0
    return score, effective_lines, has_heading, effective_ints


def _score_toc_page_visual(page: Any) -> tuple[float, int, bool, list[int]]:
    """Score how strongly a PDF page looks like a printed Table of Contents using visual horizontal rows."""
    rows = _extract_visual_rows(page)
    if not rows:
        return 0.0, 0, False, []

    row_sizes = sorted(float(r["max_size"]) for r in rows if r["max_size"] > 0)
    median_sz = row_sizes[len(row_sizes) // 2] if row_sizes else 10.0

    whole = _score_row_subset(rows, median_sz)

    # On landscape 2-up facing-page spreads (width >= 1.15 * height), when one facing page is TOC and the other
    # is Copyright / Acknowledgments prose, score each half independently so facing-page prose cannot poison the TOC.
    rect = page.rect
    if float(rect.width) >= float(rect.height) * 1.15:
        col1 = [r for r in rows if int(r.get("col_id", 0)) == 1]
        col2 = [r for r in rows if int(r.get("col_id", 0)) == 2]
        if col1 and col2:
            s1 = _score_row_subset(col1, median_sz)
            s2 = _score_row_subset(col2, median_sz)
            if (s1[0] >= 5.5 or (s1[2] and s1[1] >= 3)) and s2[0] <= 1.0:
                return s1
            if (s2[0] >= 5.5 or (s2[2] and s2[1] >= 3)) and s1[0] <= 1.0:
                return s2
    return whole


def _score_toc_page(text: str) -> tuple[float, int, bool]:
    """Score plain text for how strongly it looks like a printed Table of Contents."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return 0.0, 0, False

    has_heading = any(
        len(ln) <= 65
        and _TOC_HEADING_RE.search(ln)
        and not _TOC_PROSE_MENTION_RE.search(ln)
        and not _NON_TOC_LIST_RE.search(ln)
        for ln in lines[:6]
    )
    is_non_toc_list = False
    if not has_heading:
        for ln in lines[:5]:
            if len(ln) <= 65 and _NON_TOC_LIST_RE.search(ln) and not _TOC_LINE_TRAILING_PAGE_RE.match(ln):
                is_non_toc_list = True
                break

    toc_lines = 0
    dotted_lines = 0
    trailing_ints: list[int] = []
    long_prose_lines = 0

    for ln in lines:
        m = _TOC_LINE_TRAILING_PAGE_RE.match(ln) if len(ln) <= 500 else None
        if m:
            head_s = m.group("head").strip()
            has_dots = bool(_TOC_DOTTED_RE.search(ln))
            if has_dots or (not _WEAK_TOC_HEAD_END_RE.search(head_s)):
                toc_lines += 1
                if has_dots:
                    dotted_lines += 1
                pg_str = m.group("page")
                if pg_str.isdigit():
                    trailing_ints.append(int(pg_str))
        elif len(ln) >= 75 and not ln.endswith((".", ":")):
            long_prose_lines += 1

    inc_pairs = sum(1 for i in range(len(trailing_ints) - 1) if 0 <= trailing_ints[i + 1] - trailing_ints[i] <= 250)
    score = 0.0
    if has_heading:
        score += 6.0
    score += min(toc_lines, 25) * 0.7
    score += min(dotted_lines, 15) * 0.5
    if len(trailing_ints) >= 3 and inc_pairs >= len(trailing_ints) // 2:
        score += 4.0
    if is_non_toc_list:
        score = min(score - 25.0, -5.0)
    if long_prose_lines >= 8 and toc_lines < 4:
        score -= 5.0
    return score, toc_lines, has_heading


def _detect_printed_toc_pages(doc: Any) -> list[int]:
    """Scan up to TOC_SCAN_WINDOW front pages and return 1-based page numbers of the printed TOC."""
    limit = min(len(doc), TOC_SCAN_WINDOW)
    scores: list[tuple[int, float, int, bool, list[int]]] = []
    for idx in range(limit):
        sc, n_lines, has_head, t_ints = _score_toc_page_visual(doc[idx])
        scores.append((idx + 1, sc, n_lines, has_head, t_ints))

    # Find best contiguous run starting at a high-confidence TOC page (preferring heading match)
    strong = [s for s in scores if s[1] >= 5.5 or (s[3] and s[2] >= 2)]
    if not strong:
        return []

    best_run: list[int] = []
    best_rank: tuple[int, float] = (-1, -1.0)
    by_page = {s[0]: s for s in scores}

    # Build contiguous runs allowing 1 blank/low bridge page between TOC pages
    visited: set[int] = set()
    for p, sc, n_lines, has_head, p_ints in strong:
        if p in visited:
            continue
        run = [p]
        run_score = sc + (4.0 if has_head else 0.0)
        run_has_head = bool(has_head)
        run_toc_lines = n_lines
        run_max_sc = sc
        last_max_int = max(p_ints) if p_ints else None
        cur = p + 1
        gaps = 0
        while cur <= limit and len(run) < MAX_TOC_PAGES_OUT:
            _, c_sc, c_lines, c_head, c_ints = by_page[cur]
            # Stop if we hit List of Figures / List of Tables / Illustrations / Preface prose / Errata
            if c_sc < 0:
                break
            # Stop if page numbers genuinely reset sharply backward (e.g. end of book TOC -> Chapter 1 mini-TOC
            # starting back at page 1-15, or unheaded List of Figures resetting from p.366 back to p.16).
            # Use median of the first 3 numbers + majority check so a single stray chapter/unit number can never cut TOC.
            c_open: int | None = None
            if c_ints:
                head_s = sorted(c_ints[:3])
                c_open = head_s[len(head_s) // 2]
            continues_past_max = bool(
                last_max_int is not None
                and c_ints
                and max(c_ints) > last_max_int
                and (sum(1 for x in c_ints if x >= (last_max_int - 2)) / float(len(c_ints))) >= 0.40
            )
            if (
                last_max_int is not None
                and last_max_int >= 40
                and c_open is not None
                and c_open <= 20
                and c_open < (last_max_int - 25)
                and (sum(1 for x in c_ints[:5] if x < (last_max_int - 25)) / float(len(c_ints[:5]))) >= 0.60
                and not continues_past_max
                and not c_head
            ):
                break
            continues_nums = bool(
                last_max_int is not None
                and c_open is not None
                and (last_max_int - 2) <= c_open <= (last_max_int + 250)
                and c_sc >= 1.8
            )
            if c_sc >= 3.5 or (c_lines >= 4 and c_sc >= 2.5) or continues_nums:
                if gaps == 1:
                    run.append(cur - 1)
                    gaps = 0
                run.append(cur)
                run_score += c_sc
                if c_head and len(run) <= 2:
                    run_has_head = True
                run_toc_lines += c_lines
                run_max_sc = max(run_max_sc, c_sc)
                if c_ints:
                    last_max_int = max(c_ints)
            elif gaps == 0 and cur + 1 <= limit and by_page[cur + 1][1] >= 4.0:
                gaps = 1
            else:
                break
            cur += 1
        visited.update(run)
        # Prefer an explicitly titled Contents/TOC run with solid TOC substance over any headless
        # front-matter table (e.g. multi-page Errata, Change Log, or numeric reference tables).
        strong_headed = 1 if (run_has_head and run_toc_lines >= 4 and run_max_sc >= 8.0) else 0
        rank = (strong_headed, run_score)
        if rank > best_rank:
            best_rank = rank
            best_run = run

    return best_run[:MAX_TOC_PAGES_OUT]


def _detect_garbled_toc_adjacent_pages(doc: Any, toc_pages: list[int]) -> list[int]:
    """Detect pages immediately adjacent to detected TOC pages whose text has broken ToUnicode CMap encoding.

    Flags pages with >=40 non-whitespace characters where >=30% are ASCII control bytes (0x01..0x1f excluding
    tab/LF/CR) or Unicode replacement chars (`\\ufffd`), signaling that the AI Agent should inspect them visually.
    """
    if not toc_pages:
        return []
    total = len(doc)
    first_p = min(toc_pages)
    last_p = max(toc_pages)
    candidates = [p for p in range(max(1, first_p - 3), first_p)] + [p for p in range(last_p + 1, min(total, last_p + 2) + 1)]
    toc_set = set(toc_pages)
    garbled: list[int] = []
    for p in candidates:
        if p in toc_set or p < 1 or p > total:
            continue
        raw = doc[p - 1].get_text("text") or ""
        # Ignore InDesign `\ufffd` dot-leader runs when the page already contains substantial readable English words
        # (e.g. List of Figures using `\ufffd` leaders), while still catching true broken ToUnicode CMap pages.
        check_text = raw
        if "\ufffd" in raw and len(re.findall(r"[A-Za-zÀ-ỹ]{3,}", raw)) >= 15:
            check_text = re.sub(r"\ufffd{6,}", "", raw)
        non_ws = [ch for ch in check_text if ch not in (" ", "\t", "\n", "\r", "\u00a0")]
        if len(non_ws) < 40:
            continue
        bad = sum(1 for ch in non_ws if (ord(ch) < 0x20) or ch == "\ufffd")
        if (bad / float(len(non_ws))) >= 0.30:
            garbled.append(p)
    return garbled


def _check_toc_page_coverage(doc: Any, toc_pages: list[int], total_pages: int) -> dict[str, Any] | None:
    """Warn if detected numeric printed TOC stops suspiciously early (<60% of book), suggesting truncated TOC."""
    if not toc_pages or total_pages < 80 or max(toc_pages) >= total_pages:
        return None
    is_spread = any(
        1 <= p <= total_pages and float(doc[p - 1].rect.width) >= float(doc[p - 1].rect.height) * 1.15
        for p in toc_pages
    )
    eff_total = (total_pages * 2) if is_spread else total_pages
    valid_ints: list[int] = []
    for p in toc_pages:
        if 1 <= p <= total_pages:
            _, _, _, ints = _score_toc_page_visual(doc[p - 1])
            valid_ints.extend(x for x in ints if 1 <= x <= eff_total + 30)
    if len(valid_ints) < 5:
        return None
    max_toc_int = max(valid_ints)
    if max_toc_int < 10:
        return None
    cov_ratio = max_toc_int / float(eff_total)
    if cov_ratio >= MIN_TOC_COVERAGE_RATIO:
        return None
    return {
        "max_toc_printed_page": max_toc_int,
        "total_pages": total_pages,
        "coverage_ratio": round(cov_ratio, 3),
        "next_unscanned_page": max(toc_pages) + 1,
    }


def _extract_bounded_pages_text(
    doc: Any,
    pages_1based: list[int],
    *,
    max_pages: int = MAX_TOC_PAGES_OUT,
    max_bytes: int = MAX_TOC_BYTES_OUT,
) -> tuple[list[dict[str, Any]], bool]:
    """Extract visually row-aligned page text bounded by both page count and UTF-8 byte budget."""
    out: list[dict[str, Any]] = []
    total_bytes = 0
    truncated = False
    for p in pages_1based[:max_pages]:
        if p < 1 or p > len(doc):
            continue
        rows = _extract_visual_rows(doc[p - 1])
        if rows:
            printed_cnt = sum(1 for r in rows if r.get("trailing_page") or r.get("leading_page"))
            _, _, use_goto_labels = _goto_link_stats(rows, has_heading=True) if printed_cnt < 4 else (0, [], False)
            # Compute base left margin per column from TOC-like rows so genuine visual hierarchy indentation
            # (0 / 2 / 4 spaces) is preserved for AI level discrimination without indenting centered headings.
            base_x0_by_col: dict[int, float] = {}
            for cid in {int(r.get("col_id", 0)) for r in rows}:
                col_xs = sorted(
                    float(r.get("x0_rel", 0.0))
                    for r in rows
                    if int(r.get("col_id", 0)) == cid
                    and (
                        r.get("trailing_page")
                        or r.get("leading_page")
                        or (use_goto_labels and int(r.get("goto_page") or 0) > 0)
                    )
                )
                if len(col_xs) >= 3:
                    base_x0_by_col[cid] = col_xs[max(0, len(col_xs) // 10)]

            out_lines: list[str] = []
            for r in rows:
                if not r["text"]:
                    continue
                cleaned = re.sub(r"[ \t]{3,}", "   ", _LONG_DOT_LEADER_RE.sub("   ", r["text"])).strip()
                if not cleaned:
                    continue
                cid = int(r.get("col_id", 0))
                has_goto = use_goto_labels and int(r.get("goto_page") or 0) > 0
                is_toc_row = bool(r.get("trailing_page") or r.get("leading_page") or has_goto)
                indent = ""
                if cid in base_x0_by_col and float(r.get("y1_norm", 0.5)) <= 0.94 and is_toc_row:
                    dx = float(r.get("x0_rel", 0.0)) - base_x0_by_col[cid]
                    if 0.018 <= dx < 0.060:
                        indent = "  "
                    elif 0.060 <= dx < 0.30:
                        indent = "    "
                if has_goto and not r.get("trailing_page") and not r.get("leading_page"):
                    out_lines.append(f"{indent}{cleaned}   [pdf p.{int(r['goto_page'])}]")
                else:
                    out_lines.append(f"{indent}{cleaned}")
            # Collapse long dotted leaders ("......." / ". . . .") linearly to save ~40-50% TOC tokens cleanly
            text = "\n".join(out_lines)
        else:
            raw_txt = doc[p - 1].get_text("text") or ""
            cleaned_lines = [
                re.sub(r"[ \t]{3,}", "   ", _LONG_DOT_LEADER_RE.sub("   ", _clean_bookmark_title(ln))).strip()
                for ln in raw_txt.splitlines()
            ]
            text = "\n".join(ln for ln in cleaned_lines if ln)
        encoded = text.encode("utf-8")
        if total_bytes + len(encoded) > max_bytes:
            remain = max(0, max_bytes - total_bytes)
            if remain >= 200:
                text = encoded[:remain].decode("utf-8", errors="ignore").rstrip() + "\n... [truncated]"
                out.append({"pdf_page": p, "text": text})
            truncated = True
            break
        out.append({"pdf_page": p, "text": text})
        total_bytes += len(encoded)
    if len(pages_1based) > max_pages:
        truncated = True
    return out, truncated
