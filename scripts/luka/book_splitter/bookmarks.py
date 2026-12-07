"""Tier 0 embedded PDF bookmark validation, hierarchy flattening, and off-by-one snapping."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from . import constants
from .constants import (
    _AUX_BOOKMARK_CONTAINER_RE,
    _BACK_MATTER_INDEX_SUFFIX_RE,
    _BACK_MATTER_RE,
    _BACK_WRAPPER_UNWRAP_RE,
    _BARE_APPENDIX_TITLE_RE,
    _BARE_SPLIT_CHAPTER_LABEL_RE,
    _BARE_WRAPPER_BACK_RE,
    _CHAPTER_END_SECTION_RE,
    _EXPLICIT_APPENDIX_CHILD_RE,
    _EXPLICIT_CHAPTER_OR_PART_RE,
    _FILENAME_BOOKMARK_RE,
    _FRONT_MATTER_RE,
    _PART_LABEL_RE,
    _SECTION_LABEL_RE,
    _STOPWORDS,
    _WORD_INTERNAL_BOOKMARK_RE,
    _avg_entry_page_gap,
    _clean_bookmark_title,
    _display_bbox,
    _entry_full_title,
    _entry_numeric_page,
    _normalize_text,
    _page_get_text_dict,
    _page_rotation_matrix,
    _parse_bare_roman_part,
)


def _is_explicit_part_wrapper_tree(
    lvl1: list[dict[str, Any]],
    lvl2: list[dict[str, Any]],
    non_fb_lvl1: list[dict[str, Any]],
) -> bool:
    """Case 1: Explicit Part / Book / Section wrappers or 1–2 top-level containers wrapping chapter-sized L2."""
    part_like = sum(1 for e in lvl1 if _PART_LABEL_RE.match(_entry_full_title(e)))
    section_like = sum(1 for e in lvl1 if _SECTION_LABEL_RE.match(_entry_full_title(e)))
    if (
        len(non_fb_lvl1) <= 15
        and len(lvl1) <= 30
        and len(lvl2) >= max(4, part_like * 2)
        and part_like >= max(2, len(non_fb_lvl1) // 2)
    ):
        if section_like > 0 and (part_like - section_like) == 0:
            avg_sec_lvl2 = _avg_entry_page_gap(lvl2)
            dec_sub_cnt = sum(1 for e in lvl2 if re.match(r"^\d+\.\d+\b", _entry_full_title(e)))
            if avg_sec_lvl2 is not None and avg_sec_lvl2 >= 8.0 and dec_sub_cnt < max(2, len(lvl2) // 2):
                return True
        else:
            return True
    if len(lvl1) <= 3 and len(lvl2) >= 6:
        avg_lvl2 = _avg_entry_page_gap(lvl2)
        if avg_lvl2 is not None and avg_lvl2 >= 8.0:
            return True
    if 1 <= len(non_fb_lvl1) <= 2 and len(lvl2) >= 4:
        numbered_l2 = sum(
            1
            for e in lvl2
            if re.match(
                r"^(?:(?:chapter|ch\.?|section|sec\.?)\s+)?\d+(?:[.:]\s*|\s+)\S",
                _entry_full_title(e),
                re.IGNORECASE,
            )
            and not re.match(r"^\d+\.\d+\b", _entry_full_title(e))
        )
        avg_lvl2 = _avg_entry_page_gap(lvl2)
        min_num_req = 2 if len(non_fb_lvl1) == 1 else 3
        if numbered_l2 >= min_num_req and avg_lvl2 is not None and avg_lvl2 >= 8.0:
            return True
    return False


def _is_bare_roman_part_tree(
    entries: list[dict[str, Any]],
    min_lvl: int,
    lvl1: list[dict[str, Any]],
    non_fb_lvl1: list[dict[str, Any]],
) -> bool:
    """Case 2: Strict 3-condition structural check for LaTeX-style bare Roman Parts (`I ...`, `II ...`)."""
    roman_vals = [rv for e in lvl1 if (rv := _parse_bare_roman_part(_entry_full_title(e))) is not None]
    expected_rom = 1
    for rv in roman_vals:
        if rv == expected_rom:
            expected_rom += 1
    roman_seq_len = expected_rom - 1
    if not (
        roman_seq_len >= 2
        and len(non_fb_lvl1) <= 15
        and len(lvl1) <= 30
        and roman_seq_len >= max(2, len(non_fb_lvl1) // 2)
    ):
        return False

    roman_lvl2: list[dict[str, Any]] = []
    in_roman_part = False
    for e in entries:
        lvl = int(e.get("level", 1))
        if lvl == min_lvl:
            in_roman_part = _parse_bare_roman_part(_entry_full_title(e)) is not None
        elif lvl == min_lvl + 1 and in_roman_part:
            roman_lvl2.append(e)
    if len(roman_lvl2) < max(4, roman_seq_len * 2):
        return False
    avg_rom = _avg_entry_page_gap(roman_lvl2)
    int_ch_cnt = sum(
        1
        for e in roman_lvl2
        if re.match(r"^(?:(?:chapter|ch\.?)\s+)?\d+(?:[.:]\s*|\s+)\S", _entry_full_title(e), re.IGNORECASE)
        and not re.match(r"^\d+\.\d+\b", _entry_full_title(e))
    )
    min_avg_rom = 5.0 if (int_ch_cnt / float(len(roman_lvl2))) >= 0.70 else 8.0
    return avg_rom is not None and avg_rom >= min_avg_rom


def _is_unlabeled_gap2_part_tree(entries: list[dict[str, Any]], min_lvl: int) -> bool:
    """Case 3: Unlabeled 2-page Part dividers (recto title + blank verso before first L2 child, `gap == 2`)."""
    body_l1_groups: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    cur_p_node: dict[str, Any] | None = None
    cur_children: list[dict[str, Any]] = []
    for e in entries:
        lvl = int(e.get("level", 1))
        if lvl == min_lvl:
            if cur_p_node is not None:
                body_l1_groups.append((cur_p_node, cur_children))
            cur_p_node = e
            cur_children = []
        elif lvl == min_lvl + 1 and cur_p_node is not None:
            cur_children.append(e)
    if cur_p_node is not None:
        body_l1_groups.append((cur_p_node, cur_children))

    unlabeled_dividers = 0
    gap2_dividers = 0
    explicit_ch_l1 = 0
    body_with_children = 0
    unlabeled_l2: list[dict[str, Any]] = []
    for p_node, chs in body_l1_groups:
        pt = _entry_full_title(p_node)
        if not chs or _FRONT_MATTER_RE.match(pt) or _BACK_MATTER_RE.match(pt):
            continue
        body_with_children += 1
        if re.match(r"^(?:chapter|ch\.|chương|chuong)\s+", pt, re.IGNORECASE):
            explicit_ch_l1 += 1
        p_pg = _entry_numeric_page(p_node)
        c0_pg = _entry_numeric_page(chs[0])
        looks_ch = bool(
            _EXPLICIT_CHAPTER_OR_PART_RE.match(pt)
            or re.match(r"^\d+(?:\.|:)?\s+", pt)
            or re.match(r"^introduction\b", pt, re.IGNORECASE)
        )
        if not looks_ch and len(chs) >= 2 and p_pg is not None and c0_pg is not None and 1 <= (c0_pg - p_pg) <= 2:
            unlabeled_dividers += 1
            if (c0_pg - p_pg) == 2:
                gap2_dividers += 1
            unlabeled_l2.extend(chs)

    if not (
        explicit_ch_l1 < 2
        and unlabeled_dividers >= 3
        and body_with_children > 0
        and (unlabeled_dividers / float(body_with_children)) >= 0.75
        and (gap2_dividers / float(body_with_children)) >= 0.60
        and len(unlabeled_l2) >= unlabeled_dividers * 2
    ):
        return False
    dec_l2 = sum(1 for e in unlabeled_l2 if re.match(r"^\d+\.\d+\b", _entry_full_title(e)))
    avg_u2 = _avg_entry_page_gap(unlabeled_l2)
    return (dec_l2 / float(len(unlabeled_l2))) < 0.30 and avg_u2 is not None and avg_u2 >= 8.0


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

    # Case 0: Single root book-title wrapper ALWAYS descends to level 2.
    if len(lvl1) == 1 and len(lvl2) >= 2:
        return min_lvl + 1

    non_fb_lvl1 = [
        e
        for e in lvl1
        if not _FRONT_MATTER_RE.match(_entry_full_title(e))
        and not _BACK_MATTER_RE.match(_entry_full_title(e))
    ]
    if (
        _is_explicit_part_wrapper_tree(lvl1, lvl2, non_fb_lvl1)
        or _is_bare_roman_part_tree(entries, min_lvl, lvl1, non_fb_lvl1)
        or _is_unlabeled_gap2_part_tree(entries, min_lvl)
    ):
        return min_lvl + 1
    return min_lvl


def _emit_unwrapped_back_wrapper(
    wrapper: dict[str, Any],
    desc: list[dict[str, Any]],
    child_lvl: int,
    primaries: list[dict[str, Any]],
    subs: list[dict[str, Any]],
) -> None:
    """Emit a bare back-matter wrapper as a divider and promote its direct children with `role='back_matter'`."""
    direct = [d for d in desc if int(d.get("level", 1)) == child_lvl]
    d_pages = [int(d.get("pdf_page", 0)) for d in direct if int(d.get("pdf_page", 0)) > 0]
    p_div = dict(wrapper)
    p_div["is_part_divider"] = True
    p_div["role"] = "back_matter"
    p_div["_has_own_children"] = True
    p_div["_first_child_page"] = min(d_pages) if d_pages else None
    primaries.append(p_div)
    cur_child: dict[str, Any] | None = None
    for d in desc:
        dlvl = int(d.get("level", 1))
        if dlvl == child_lvl:
            c_item = dict(d)
            c_item["role"] = "back_matter"
            c_item["_has_own_children"] = False
            c_item["_first_child_page"] = None
            primaries.append(c_item)
            cur_child = c_item
        elif dlvl == child_lvl + 1:
            if cur_child is not None:
                cur_child["_has_own_children"] = True
                cp = int(d.get("pdf_page", 0))
                if cp > 0 and (cur_child["_first_child_page"] is None or cp < cur_child["_first_child_page"]):
                    cur_child["_first_child_page"] = cp
            sub_item = dict(d)
            sub_item["sub_depth"] = 1
            subs.append(sub_item)


def _extract_primary_at_min_level(
    entries: list[dict[str, Any]],
    primary_lvl: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract primaries and subsections when `primary_lvl <= min_lvl` (unwrapping explicit back-matter containers)."""
    primaries: list[dict[str, Any]] = []
    subs: list[dict[str, Any]] = []
    idx0 = 0
    n0 = len(entries)
    while idx0 < n0:
        if int(entries[idx0].get("level", 1)) != primary_lvl:
            idx0 += 1
            continue
        p_node = entries[idx0]
        idx0 += 1
        desc0: list[dict[str, Any]] = []
        while idx0 < n0 and int(entries[idx0].get("level", 1)) > primary_lvl:
            desc0.append(entries[idx0])
            idx0 += 1
        direct0 = [d for d in desc0 if int(d.get("level", 1)) == primary_lvl + 1]
        p_title0 = _entry_full_title(p_node)
        explicit_app_cnt = sum(1 for d in direct0 if _EXPLICIT_APPENDIX_CHILD_RE.match(_entry_full_title(d)))
        if _BACK_WRAPPER_UNWRAP_RE.match(p_title0) and len(direct0) >= 2 and explicit_app_cnt >= 2:
            _emit_unwrapped_back_wrapper(p_node, desc0, primary_lvl + 1, primaries, subs)
        else:
            item = dict(p_node)
            item["_has_own_children"] = bool(direct0)
            d_pages = [int(d.get("pdf_page", 0)) for d in direct0 if int(d.get("pdf_page", 0)) > 0]
            item["_first_child_page"] = min(d_pages) if d_pages else None
            primaries.append(item)
            for d in desc0:
                dlvl = int(d.get("level", 1))
                if dlvl == primary_lvl + 1:
                    sub_item = dict(d)
                    sub_item["sub_depth"] = 1
                    subs.append(sub_item)
                elif dlvl == primary_lvl + 2:
                    sub_item = dict(d)
                    sub_item["sub_depth"] = 2
                    subs.append(sub_item)
    return _demote_repeated_chapter_end_sections(_merge_split_chapter_bookmarks(primaries), subs)


def _should_unwrap_parent(
    parent: dict[str, Any],
    direct: list[dict[str, Any]],
    is_single_root_wrapper: bool,
    has_labeled_parts: bool,
) -> tuple[bool, bool]:
    """Decide whether a `parent_lvl` node should be unwrapped into its `direct` children and whether it is back matter."""
    p_title = _entry_full_title(parent)
    is_back_parent = bool(_BACK_MATTER_RE.match(p_title))
    is_back_wrapper = bool(_BACK_WRAPPER_UNWRAP_RE.match(p_title))
    is_fb = bool(_FRONT_MATTER_RE.match(p_title) or is_back_parent)
    is_labeled_part = bool(_PART_LABEL_RE.match(p_title) or (_parse_bare_roman_part(p_title) is not None))

    if is_single_root_wrapper:
        unwrap_parent = bool(direct)
    elif is_back_wrapper and len(direct) >= 2:
        unwrap_parent = True
    elif has_labeled_parts:
        unwrap_parent = bool(direct and is_labeled_part and not is_fb)
    else:
        decimal_sub_cnt = sum(1 for d in direct if re.match(r"^\d+\.\d+\b", _entry_full_title(d)))
        looks_like_chapter = bool(
            _EXPLICIT_CHAPTER_OR_PART_RE.match(p_title)
            or re.match(r"^\d+(?:\.|:)?\s+", p_title)
            or re.match(r"^introduction\b", p_title, re.IGNORECASE)
        )
        unwrap_parent = bool(
            direct and not is_fb and not looks_like_chapter and decimal_sub_cnt < max(1, len(direct) // 2)
        )
    return unwrap_parent, is_back_parent


def _emit_unwrapped_parent_children(
    desc: list[dict[str, Any]],
    primary_lvl: int,
    is_single_root_wrapper: bool,
    is_back_parent: bool,
    primaries: list[dict[str, Any]],
    subs: list[dict[str, Any]],
) -> None:
    """Emit children of an unwrapped parent node, also unwrapping nested explicit back-matter containers."""
    d_idx = 0
    while d_idx < len(desc):
        d = desc[d_idx]
        dlvl = int(d.get("level", 1))
        d_idx += 1
        if dlvl != primary_lvl:
            continue
        sub_block: list[dict[str, Any]] = []
        while d_idx < len(desc) and int(desc[d_idx].get("level", 1)) > primary_lvl:
            sub_block.append(desc[d_idx])
            d_idx += 1
        d_title = _entry_full_title(d)
        direct_g = [g for g in sub_block if int(g.get("level", 1)) == primary_lvl + 1]
        exp_app_g = sum(1 for g in direct_g if _EXPLICIT_APPENDIX_CHILD_RE.match(_entry_full_title(g)))
        if (
            is_single_root_wrapper
            and _BACK_WRAPPER_UNWRAP_RE.match(d_title)
            and len(direct_g) >= 2
            and exp_app_g >= 2
        ):
            _emit_unwrapped_back_wrapper(d, sub_block, primary_lvl + 1, primaries, subs)
        else:
            d_item = dict(d)
            if is_back_parent:
                d_item["role"] = "back_matter"
            d_item["_has_own_children"] = bool(direct_g)
            gp_nums = [int(g.get("pdf_page", 0)) for g in direct_g if int(g.get("pdf_page", 0)) > 0]
            d_item["_first_child_page"] = min(gp_nums) if gp_nums else None
            primaries.append(d_item)
            for g in sub_block:
                glvl = int(g.get("level", 1))
                if glvl == primary_lvl + 1:
                    g_item = dict(g)
                    g_item["sub_depth"] = 1
                    subs.append(g_item)
                elif glvl == primary_lvl + 2:
                    gg_item = dict(g)
                    gg_item["sub_depth"] = 2
                    subs.append(gg_item)


def _extract_primary_and_subs(
    entries: list[dict[str, Any]],
    primary_lvl: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract primary chapter list and subsection list, preserving Part dividers and standalone lvl1 front/back."""
    if not entries:
        return [], []
    min_lvl = min(int(e.get("level", 1)) for e in entries)
    if primary_lvl <= min_lvl:
        return _extract_primary_at_min_level(entries, primary_lvl)

    parent_lvl = primary_lvl - 1
    primaries: list[dict[str, Any]] = []
    subs: list[dict[str, Any]] = []

    parent_titles = [_entry_full_title(e) for e in entries if int(e.get("level", 1)) == parent_lvl]
    is_single_root_wrapper = len(parent_titles) == 1
    has_labeled_parts = any(
        _PART_LABEL_RE.match(t) or (_parse_bare_roman_part(t) is not None) for t in parent_titles
    )

    idx = 0
    n = len(entries)
    cur_pre: dict[str, Any] | None = None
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
        unwrap_parent, is_back_parent = _should_unwrap_parent(parent, direct, is_single_root_wrapper, has_labeled_parts)

        if unwrap_parent:
            if not is_single_root_wrapper:
                p_div = dict(parent)
                p_div["is_part_divider"] = True
                if is_back_parent:
                    p_div["role"] = "back_matter"
                    direct_pages = [int(d.get("pdf_page", 0)) for d in direct if int(d.get("pdf_page", 0)) > 0]
                    p_div["_has_own_children"] = bool(direct)
                    p_div["_first_child_page"] = min(direct_pages) if direct_pages else None
                primaries.append(p_div)
            _emit_unwrapped_parent_children(desc, primary_lvl, is_single_root_wrapper, is_back_parent, primaries, subs)
        else:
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
    raw = _page_get_text_dict(page)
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


def _find_top_heading_in_range(
    lo_p: int,
    hi_p: int,
    title: str,
    get_page_data: Any,
) -> int | None:
    """Return the first page in `[lo_p, hi_p]` with a crisp top heading matching `title`, or `None`."""
    for cand_p in range(lo_p, hi_p + 1):
        c_data = get_page_data(cand_p)
        if c_data is None:
            return None
        if _cached_lines_match_heading(c_data[1], title, top_only=True):
            return cand_p
    return None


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
        title = str(entry.get("title") or "").strip()
        if not title:
            continue
        is_part_div = bool(entry.get("is_part_divider"))
        is_bare_back_div = bool(
            is_part_div
            and _BARE_WRAPPER_BACK_RE.match(title)
            and entry.get("_first_child_page") is not None
        )
        if is_part_div and not is_bare_back_div:
            continue
        if not (_BACK_MATTER_RE.match(title) or _BACK_MATTER_INDEX_SUFFIX_RE.match(title)):
            continue

        p = int(entry["pdf_page"])
        if p < 1 or p >= total_pages:
            continue

        t_key = _normalize_text(title, strip_accents=True)
        prev_p = int(out[idx - 1]["pdf_page"]) if idx > 0 else 0
        if idx > 0 and p <= prev_p and (t_key, p) in seen_collisions:
            continue

        cur_data = _get_page_data(p)
        if cur_data is None:
            break
        cur_chars, cur_lines = cur_data
        if _cached_lines_match_heading(cur_lines, title, top_only=False):
            continue

        if is_bare_back_div:
            first_child_p = entry.get("_first_child_page")
            if first_child_p is not None and p < int(first_child_p) <= p + 2 and cur_chars >= 80:
                entry["pdf_page"] = int(first_child_p)
            continue

        upper_bound = next((int(nxt["pdf_page"]) - 1 for nxt in out[idx + 1 :] if int(nxt["pdf_page"]) > p), total_pages)

        # Case 1: Duplicate broken anchor collision (e.g. Index & Bibliography anchored to last Appendix page)
        if idx > 0 and p <= prev_p and prev_p < upper_bound:
            seen_collisions.add((t_key, p))
            found_p = _find_top_heading_in_range(prev_p + 1, min(upper_bound, prev_p + 60), title, _get_page_data)
            if found_p is not None:
                entry["pdf_page"] = found_p
            continue

        # Case 2: Bare wrapper back-matter bookmark sitting on dense prose right before its first child at p+1..p+2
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
        found_c3 = _find_top_heading_in_range(p + 1, min(upper_bound, p + 2), title, _get_page_data)
        if found_c3 is not None:
            entry["pdf_page"] = found_c3
            continue

        # Case 4: Phantom Pandoc/R Bookdown `# (APPENDIX) Appendix {-}` placeholder anchored onto a subsection page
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
