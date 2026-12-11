"""Split plan builder (separate Front/Back matter, >100p auto-subdivision, 100% page conservation QA)."""

from __future__ import annotations

import re
from typing import Any

from . import constants
from .constants import (
    _BACK_MATTER_ABOUT_AUTHOR_RE,
    _BACK_MATTER_INDEX_SUFFIX_RE,
    _BACK_MATTER_LIST_RE,
    _BACK_MATTER_RE,
    _BACK_MATTER_TRAILING_ACK_RE,
    _BACK_MATTER_TRAILING_CONTRIBUTORS_RE,
    _BARE_NUMBERED_CH1_RE,
    _BODY_START_STOP_RE,
    _EXPLICIT_CHAPTER_OR_PART_RE,
    _FRONT_MATTER_RE,
    _LETTERED_APPENDIX_RE,
    _MID_BOOK_CAUTION_BACK_RE,
    _PART_LABEL_RE,
    DEFAULT_MAX_CHAPTER_PAGES,
    DEFAULT_MIN_CHAPTER_PAGES,
    _clean_bookmark_title,
    _entry_full_title,
    _is_roman_numeral_page,
    _parse_bare_roman_part,
    _slugify_segment,
)
from .features import _detect_trailing_back_matter
from .subsplit import _find_best_subsplit_page, _find_heading_y_norm, _subdivide_long_chapter

__all__ = [
    "_build_split_plan",
    "_find_best_subsplit_page",
    "_find_heading_y_norm",
    "_merge_tiny_parts",
    "_subdivide_long_chapter",
    "_validate_and_normalize_parts",
]


def _is_part_entry(entry: dict[str, Any]) -> bool:
    if entry.get("is_part_divider"):
        return True
    return bool(_PART_LABEL_RE.match(_entry_full_title(entry)))


_CONFIDENCE_RANK = {"low": 0, "medium": 1, "high": 2}


def _finalize_merged_parts(work: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Strip internal fields, format merged titles, and re-number sequential prefixes cleanly."""
    group_order: list[int] = []
    group_counts: dict[int, int] = {}
    for item in work:
        if item.get("role") == "front_matter":
            continue
        gid = int(item.get("_group_id", -1))
        if gid not in group_counts:
            group_order.append(gid)
            group_counts[gid] = 0
        group_counts[gid] += 1

    group_to_num = {gid: idx + 1 for idx, gid in enumerate(group_order)}
    num_width = max(2, len(str(len(group_order)))) if group_order else 2
    group_seen: dict[int, int] = {}

    finalized: list[dict[str, Any]] = []
    for item in work:
        clean = {k: v for k, v in item.items() if not k.startswith("_")}
        if clean.get("role") != "front_matter":
            host_t = str(item["_host_title"])
            others = [t for t in item["_all_titles"] if t and t != host_t]
            if others:
                clean["merged_titles"] = others
                joined = ", ".join(others)
                cand_t = f"{host_t} (+ {joined})"
                if len(cand_t) <= 95:
                    clean["title"] = cand_t
                else:
                    noun = "section" if len(others) == 1 else "sections"
                    clean["title"] = f"{host_t} (+ {len(others)} {noun})"
            gid = int(item.get("_group_id", -1))
            base_num = str(group_to_num.get(gid, 1)).zfill(num_width)
            if group_counts.get(gid, 1) > 1:
                sub_i = group_seen.get(gid, 0)
                group_seen[gid] = sub_i + 1
                letter = chr(ord("a") + sub_i) if sub_i < 26 else f"p{sub_i + 1}"
                prefix = f"{base_num}{letter}"
            else:
                prefix = base_num
            clean["name"] = f"{prefix}_{_slugify_segment(host_t)}"
        finalized.append(clean)
    return finalized


def _merge_tiny_parts(
    parts: list[dict[str, Any]],
    total_pages: int,
    *,
    min_chapter_pages: int = DEFAULT_MIN_CHAPTER_PAGES,
    max_chapter_pages: int = DEFAULT_MAX_CHAPTER_PAGES,
) -> list[dict[str, Any]]:
    """Merge parts shorter than `min_chapter_pages` into adjacent same-role neighbors.

    Safeguards:
    - Never runs on short booklets (`total_pages < MIN_PAGES_FOR_TINY_MERGE`).
    - Never merges across `front_matter` / `chapter` / `back_matter` boundaries (preserves separate front & back).
    - Coalesces adjacent tiny same-role parts before absorbing leftovers into larger neighbors.
    - Never exceeds `max_chapter_pages` (`100` by default).
    - Re-numbers sequential `01_`, `02_`, ... prefixes cleanly after merging.
    """
    if (
        min_chapter_pages <= 1
        or total_pages < constants.MIN_PAGES_FOR_TINY_MERGE
        or len(parts) <= 2
    ):
        return [{k: v for k, v in p.items() if not k.startswith("_")} for p in parts]

    work: list[dict[str, Any]] = []
    for p in parts:
        item = dict(p)
        item["_host_title"] = str(item.get("title") or "")
        item["_host_pages"] = int(item.get("pages") or 0)
        item["_all_titles"] = [str(item.get("title") or "")]
        work.append(item)

    def _combine(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
        host = left if int(left["_host_pages"]) >= int(right["_host_pages"]) else right
        out = dict(host)
        out["start_page"] = int(left["start_page"])
        out["end_page"] = int(right["end_page"])
        out["pages"] = out["end_page"] - out["start_page"] + 1
        out["auto_subdivided"] = bool(left.get("auto_subdivided") or right.get("auto_subdivided"))
        out["_absorbed_part_divider"] = bool(left.get("_absorbed_part_divider"))
        out["_host_title"] = host["_host_title"]
        out["_host_pages"] = host["_host_pages"]
        out["_all_titles"] = list(left["_all_titles"]) + list(right["_all_titles"])
        c_l = left.get("confidence")
        c_r = right.get("confidence")
        if c_l is not None and c_r is not None:
            out["confidence"] = c_l if _CONFIDENCE_RANK.get(c_l, 2) <= _CONFIDENCE_RANK.get(c_r, 2) else c_r
        elif c_l is not None or c_r is not None:
            out["confidence"] = c_l or c_r
        return out

    def _fits(a: dict[str, Any], b: dict[str, Any]) -> bool:
        if a.get("role") != b.get("role"):
            return False
        return not (max_chapter_pages > 0 and (int(a["pages"]) + int(b["pages"])) > max_chapter_pages)

    # Pass 1: Coalesce adjacent tiny (< min_chapter_pages) same-role parts with each other first.
    coalesced = True
    while coalesced:
        coalesced = False
        for i in range(len(work) - 1):
            left, right = work[i], work[i + 1]
            if (
                left.get("role") != "front_matter"
                and int(left["pages"]) < min_chapter_pages
                and int(right["pages"]) < min_chapter_pages
                and not right.get("_absorbed_part_divider")
                and _fits(left, right)
            ):
                work[i] = _combine(left, right)
                work.pop(i + 1)
                coalesced = True
                break

    # Pass 2: Absorb remaining tiny parts backward (or forward if first / absorbed divider / overflow).
    changed = True
    while changed:
        changed = False
        for i, cur in enumerate(work):
            if cur.get("role") == "front_matter" or int(cur["pages"]) >= min_chapter_pages:
                continue
            can_prev = (not cur.get("_absorbed_part_divider")) and i > 0 and _fits(work[i - 1], cur)
            can_next = (i + 1) < len(work) and _fits(cur, work[i + 1])
            if can_prev:
                work[i - 1] = _combine(work[i - 1], cur)
                work.pop(i)
                changed = True
                break
            if can_next:
                work[i] = _combine(cur, work[i + 1])
                work.pop(i + 1)
                changed = True
                break

    return _finalize_merged_parts(work)


def _dedupe_and_absorb_dividers(
    primary_chapters: list[dict[str, Any]],
    total_pages: int,
) -> list[dict[str, Any]]:
    """Sort primary entries, deduplicate same-page starts, and absorb 1–2p Part/back-matter dividers."""
    ordered = sorted(
        [c for c in primary_chapters if 1 <= int(c["pdf_page"]) <= total_pages],
        key=lambda c: int(c["pdf_page"]),
    )
    deduped: list[dict[str, Any]] = []
    for ch in ordered:
        p = int(ch["pdf_page"])
        if deduped and int(deduped[-1]["pdf_page"]) == p:
            if _is_part_entry(deduped[-1]) and not _is_part_entry(ch):
                ch_copy = dict(ch)
                ch_copy["absorbed_part_divider"] = True
                if deduped[-1].get("role") and not ch_copy.get("role"):
                    ch_copy["role"] = deduped[-1]["role"]
                deduped[-1] = ch_copy
            continue
        # Absorb 1-2 page Part dividers into the immediately following chapter (never dropping pages)
        if (
            deduped
            and _is_part_entry(deduped[-1])
            and (p - int(deduped[-1]["pdf_page"])) <= 2
            and not _is_part_entry(ch)
        ):
            ch_copy = dict(ch)
            ch_copy["pdf_page"] = int(deduped[-1]["pdf_page"])
            ch_copy.pop("is_part_divider", None)
            ch_copy["absorbed_part_divider"] = True
            if deduped[-1].get("role") and not ch_copy.get("role"):
                ch_copy["role"] = deduped[-1]["role"]
            deduped[-1] = ch_copy
            continue
        deduped.append(dict(ch))
    return deduped


def _find_first_body_index(
    deduped: list[dict[str, Any]],
    total_pages: int,
    page_label_hints: dict[str, Any] | None,
) -> int:
    """Identify the index in `deduped` where main body content begins (everything before forms `00_front_matter`)."""
    first_body_idx = 0
    while (
        first_body_idx < len(deduped) - 1
        and not deduped[first_body_idx].get("is_part_divider")
        and not deduped[first_body_idx].get("absorbed_part_divider")
        and _FRONT_MATTER_RE.match(_entry_full_title(deduped[first_body_idx]))
    ):
        first_body_idx += 1

    # Safe front-matter anchor lookahead: handles books (Pressbooks, AsciiDoc, DocBook, Word)
    # whose opening bookmark(s) are the book title or short publisher notes BEFORE Contents/Preface/Acknowledgments.
    # Strictly stops before any chapter opener, Part divider, Introduction, or chapter-sized (>=12p) entry.
    max_fm_page = min(60, int(total_pages * 0.25))
    last_fm_anchor: int | None = None
    scan_limit = min(len(deduped) - 1, first_body_idx + 10)
    for idx_fm in range(first_body_idx, scan_limit):
        cand = deduped[idx_fm]
        cand_p = int(cand["pdf_page"])
        if cand_p > max_fm_page:
            break
        if cand.get("is_part_divider") or cand.get("absorbed_part_divider"):
            break
        ct = _entry_full_title(cand)
        cl = str(cand.get("label") or "").strip()
        if (
            _BODY_START_STOP_RE.match(ct)
            or _BODY_START_STOP_RE.match(cl)
            or (_parse_bare_roman_part(ct) is not None)
        ):
            break
        span = int(deduped[idx_fm + 1]["pdf_page"]) - cand_p
        if _FRONT_MATTER_RE.match(ct):
            last_fm_anchor = idx_fm
        elif span >= 12:
            break
    if last_fm_anchor is not None:
        first_body_idx = last_fm_anchor + 1

    # Strict PageLabels front-matter folding: only when non-Arabic labels (e.g. i..xix) precede Arabic 1
    if page_label_hints and page_label_hints.get("has_non_arabic_prefix"):
        arabic_printed = page_label_hints.get("arabic_start_printed")
        arabic_pdf = int(page_label_hints.get("arabic_start_pdf_page") or 0)
        if arabic_printed == 1 and 2 <= arabic_pdf <= max_fm_page:
            while first_body_idx < len(deduped) - 1:
                cand = deduped[first_body_idx]
                if int(cand["pdf_page"]) >= arabic_pdf:
                    break
                cand_full = _entry_full_title(cand)
                cand_label = str(cand.get("label") or "").strip()
                is_bare_ch1 = bool(
                    _BARE_NUMBERED_CH1_RE.match(cand_full)
                    and any(
                        re.match(r"^2(?:[.:]\s*|\s+)\S", _entry_full_title(nxt))
                        for nxt in deduped[first_body_idx + 1 : first_body_idx + 4]
                    )
                )
                if (
                    cand.get("is_part_divider")
                    or cand.get("absorbed_part_divider")
                    or _EXPLICIT_CHAPTER_OR_PART_RE.match(cand_full)
                    or _EXPLICIT_CHAPTER_OR_PART_RE.match(cand_label)
                    or is_bare_ch1
                ):
                    break
                first_body_idx += 1

    # Roman printed-page front-matter folding (Tier 1 entries with Roman numeral printed pages i..lx
    # preceding an Arabic-numbered or explicit Chapter/Part body start when PDF lacks PageLabels).
    while first_body_idx < len(deduped) - 1:
        cand = deduped[first_body_idx]
        if int(cand["pdf_page"]) > max_fm_page:
            break
        if not _is_roman_numeral_page(cand.get("printed_page")):
            break
        cand_full = _entry_full_title(cand)
        cand_label = str(cand.get("label") or "").strip()
        if (
            cand.get("is_part_divider")
            or cand.get("absorbed_part_divider")
            or _EXPLICIT_CHAPTER_OR_PART_RE.match(cand_full)
            or _EXPLICIT_CHAPTER_OR_PART_RE.match(cand_label)
        ):
            break
        has_upcoming_body = any(
            str(nxt.get("printed_page") or "").strip().isdigit()
            or bool(_EXPLICIT_CHAPTER_OR_PART_RE.match(_entry_full_title(nxt)))
            or bool(nxt.get("is_part_divider") or nxt.get("absorbed_part_divider"))
            for nxt in deduped[first_body_idx + 1 : first_body_idx + 13]
        )
        if not has_upcoming_body:
            break
        first_body_idx += 1

    # Fold any remaining standard front-matter entries uncovered immediately after Roman/PageLabel folding
    while (
        first_body_idx < len(deduped) - 1
        and not deduped[first_body_idx].get("is_part_divider")
        and not deduped[first_body_idx].get("absorbed_part_divider")
        and _FRONT_MATTER_RE.match(_entry_full_title(deduped[first_body_idx]))
    ):
        first_body_idx += 1

    return first_body_idx


def _find_lettered_appendix_indices(
    body_entries: list[dict[str, Any]],
    total_pages: int,
) -> set[int]:
    """Identify trailing sequential lettered appendices (`A ...`, `B ...`) without false positives in body prose."""
    numbered_idxs: list[int] = []
    for i_ch, ch_item in enumerate(body_entries):
        ct_raw = _clean_bookmark_title(_entry_full_title(ch_item))
        if re.match(r"^(?:(?:chapter|ch\.|chương|chuong)\s+)?\d+(?:[.:]\s*|\s+)\S", ct_raw, re.IGNORECASE):
            numbered_idxs.append(i_ch)

    lettered_appendix_idxs: set[int] = set()
    if len(numbered_idxs) >= 2:
        last_num_idx = numbered_idxs[-1]
        seq_run: list[int] = []
        expected_ord = ord("A")
        for i_ch in range(last_num_idx + 1, len(body_entries)):
            ch_item = body_entries[i_ch]
            if int(ch_item["pdf_page"]) < int(total_pages * 0.25):
                continue
            ct_raw = _clean_bookmark_title(_entry_full_title(ch_item))
            m_let = _LETTERED_APPENDIX_RE.match(ct_raw)
            if m_let and ord(m_let.group(1)) == expected_ord:
                seq_run.append(i_ch)
                expected_ord += 1
            elif seq_run:
                break
        if len(seq_run) >= 2:
            lettered_appendix_idxs.update(seq_run)
        elif len(seq_run) == 1:
            one_idx = seq_run[0]
            ct_one = _clean_bookmark_title(_entry_full_title(body_entries[one_idx]))
            has_punct_a = bool(re.match(r"^A[.:]\s+\S", ct_one))
            followed_by_back = bool(
                int(body_entries[one_idx]["pdf_page"]) >= int(total_pages * 0.70)
                and (one_idx + 1) < len(body_entries)
                and _BACK_MATTER_RE.match(_entry_full_title(body_entries[one_idx + 1]))
            )
            if has_punct_a or followed_by_back:
                lettered_appendix_idxs.add(one_idx)
    else:
        # Unnumbered-chapter books (e.g. Bookdown/LaTeX guides) with sequential trailing `A ...`, `B ...`
        # appendices in the final 35% of the book.
        seq_run = []
        expected_ord = ord("A")
        for i_ch, ch_item in enumerate(body_entries):
            if int(ch_item["pdf_page"]) < int(total_pages * 0.65):
                continue
            ct_raw = _clean_bookmark_title(_entry_full_title(ch_item))
            m_let = _LETTERED_APPENDIX_RE.match(ct_raw)
            if m_let and ord(m_let.group(1)) == expected_ord:
                seq_run.append(i_ch)
                expected_ord += 1
            elif seq_run:
                break
        if len(seq_run) >= 2:
            lettered_appendix_idxs.update(seq_run)
    return lettered_appendix_idxs


def _is_back_matter_entry(
    ch: dict[str, Any],
    idx: int,
    s_p: int,
    e_p: int,
    total_pages: int,
    has_seen_chapter: bool,
    lettered_appendix_idxs: set[int],
    title: str,
    label: str,
    full_t: str,
) -> bool:
    """Classify a single post-front-matter entry as `back_matter` vs `chapter` with mid-book guards."""
    explicit_back = str(ch.get("role") or "").strip().lower() == "back_matter"
    in_early_front_zone = (not has_seen_chapter) and s_p < int(total_pages * 0.25)
    is_unnumbered_back_index = bool(
        s_p >= int(total_pages * 0.65)
        and len(title.split()) <= 6
        and not _EXPLICIT_CHAPTER_OR_PART_RE.match(full_t)
        and not re.match(r"^\d", full_t)
        and _BACK_MATTER_INDEX_SUFFIX_RE.match(title)
    )
    is_trailing_back_list = bool(
        s_p >= int(total_pages * 0.65) and _BACK_MATTER_LIST_RE.match(title)
    )
    is_trailing_about_author = bool(
        s_p >= int(total_pages * 0.85) and _BACK_MATTER_ABOUT_AUTHOR_RE.match(title)
    )
    is_trailing_ack = bool(
        s_p >= int(total_pages * 0.80) and _BACK_MATTER_TRAILING_ACK_RE.match(title)
    )
    is_trailing_contributors = bool(
        s_p >= int(total_pages * 0.80) and _BACK_MATTER_TRAILING_CONTRIBUTORS_RE.match(title)
    )
    is_back_re = bool(
        _BACK_MATTER_RE.match(title) or _BACK_MATTER_RE.match(label) or _BACK_MATTER_RE.match(full_t)
    )
    is_mid_book_caution = bool(
        not explicit_back
        and (idx not in lettered_appendix_idxs)
        and _MID_BOOK_CAUTION_BACK_RE.match(title)
        and s_p < int(total_pages * 0.60)
        and (total_pages - e_p) >= max(100, int(total_pages * 0.30))
    )
    return explicit_back or (
        (not in_early_front_zone)
        and (not is_mid_book_caution)
        and (
            (idx in lettered_appendix_idxs)
            or is_back_re
            or is_unnumbered_back_index
            or is_trailing_back_list
            or is_trailing_about_author
            or is_trailing_ack
            or is_trailing_contributors
        )
    )


def _propagate_monotonic_back_matter(parts: list[dict[str, Any]], total_pages: int) -> None:
    """Promote untagged sandwiched or trailing sections to `back_matter` while preserving chapter headings."""
    group_start_page: dict[int, int] = {}
    for p in parts:
        gid = p.get("_group_id")
        if gid is not None and gid not in group_start_page:
            group_start_page[gid] = int(p["start_page"])

    def _is_explicit_body_heading(pt_title: str) -> bool:
        return bool(
            _EXPLICIT_CHAPTER_OR_PART_RE.match(pt_title)
            or re.match(r"^(?:(?:first|second|third)\s+)?(?:epilogue|afterword)\b", pt_title, re.IGNORECASE)
        )

    def _can_promote_to_back_matter(p: dict[str, Any], *, min_ratio: float = 0.65) -> bool:
        if p.get("role") != "chapter":
            return False
        gid = p.get("_group_id")
        eff_start = group_start_page.get(gid, int(p["start_page"])) if gid is not None else int(p["start_page"])
        if eff_start < int(total_pages * min_ratio):
            return False
        pt_title = str(p.get("title") or "").strip()
        return not _is_explicit_body_heading(pt_title)

    back_indices = [i for i, p in enumerate(parts) if p.get("role") == "back_matter"]
    if len(back_indices) >= 2:
        first_bm, last_bm = back_indices[0], back_indices[-1]
        first_title = str(parts[first_bm].get("title") or "").strip()
        # Allow earlier sandwich propagation (>=30% of book) when a strong back-matter opener
        # (e.g. Appendix/Annex/References, not mid-book Glossary/Notes) is followed solely by
        # non-chapter data/profile sections before a trailing back-matter anchor (>=65%).
        has_body_heading_after = any(
            _is_explicit_body_heading(str(parts[k].get("title") or "").strip())
            for k in range(first_bm + 1, len(parts))
        )
        strong_early_sandwich = bool(
            not _MID_BOOK_CAUTION_BACK_RE.match(first_title)
            and int(parts[last_bm]["start_page"]) >= int(total_pages * 0.65)
            and not has_body_heading_after
        )
        sandwich_min_ratio = 0.30 if strong_early_sandwich else 0.65
        for i in range(first_bm + 1, last_bm):
            if _can_promote_to_back_matter(parts[i], min_ratio=sandwich_min_ratio):
                parts[i]["role"] = "back_matter"
    if back_indices:
        last_bm = back_indices[-1]
        if int(parts[last_bm]["start_page"]) >= int(total_pages * 0.65):
            for i in range(last_bm + 1, len(parts)):
                if _can_promote_to_back_matter(parts[i], min_ratio=0.65):
                    parts[i]["role"] = "back_matter"


def _build_split_plan(
    total_pages: int,
    primary_chapters: list[dict[str, Any]],
    all_subsections: list[dict[str, Any]],
    *,
    max_chapter_pages: int = DEFAULT_MAX_CHAPTER_PAGES,
    min_chapter_pages: int = DEFAULT_MIN_CHAPTER_PAGES,
    features: list[dict[str, Any]] | None = None,
    body_size: float = 10.0,
    page_label_hints: dict[str, Any] | None = None,
    doc: Any = None,
) -> list[dict[str, Any]]:
    """Build a contiguous 1..total_pages split plan with separate Front/Back matter and >100p auto-split."""
    deduped = _dedupe_and_absorb_dividers(primary_chapters, total_pages)
    if not deduped:
        return []

    first_body_idx = _find_first_body_index(deduped, total_pages, page_label_hints)
    body_entries = deduped[first_body_idx:]
    rescued_back = _detect_trailing_back_matter(
        total_pages,
        body_entries,
        all_subsections,
        features=features,
        body_size=body_size,
        doc=doc,
        min_part_pages=min_chapter_pages,
    )
    if rescued_back:
        body_entries = body_entries + rescued_back
    first_body_page = int(body_entries[0]["pdf_page"])

    parts: list[dict[str, Any]] = []
    if first_body_page > 1:
        parts.append(
            {
                "name": "00_front_matter",
                "title": "Front Matter",
                "role": "front_matter",
                "start_page": 1,
                "end_page": first_body_page - 1,
                "pages": first_body_page - 1,
                "auto_subdivided": False,
            }
        )

    lettered_appendix_idxs = _find_lettered_appendix_indices(body_entries, total_pages)
    num_width = max(2, len(str(len(body_entries))))
    has_seen_chapter = False
    for idx, ch in enumerate(body_entries):
        s_p = int(ch["pdf_page"])
        e_p = (int(body_entries[idx + 1]["pdf_page"]) - 1) if idx + 1 < len(body_entries) else total_pages
        if e_p < s_p:
            continue
        title = _clean_bookmark_title(
            ch.get("title") or ch.get("label") or f"Chapter {idx + 1}",
            max_chars=constants.MAX_BOOKMARK_TITLE_CHARS,
        ) or f"Chapter {idx + 1}"
        label = _clean_bookmark_title(ch.get("label") or "", max_chars=constants.MAX_BOOKMARK_TITLE_CHARS)
        full_t = _clean_bookmark_title(_entry_full_title(ch), max_chars=constants.MAX_BOOKMARK_TITLE_CHARS) or title
        display_title = f"{label}: {title}" if (label and label.lower() not in title.lower()) else title
        is_back = _is_back_matter_entry(
            ch, idx, s_p, e_p, total_pages, has_seen_chapter, lettered_appendix_idxs, title, label, full_t
        )
        role = "back_matter" if is_back else "chapter"
        if role == "chapter":
            has_seen_chapter = True

        chapter_subs = [s for s in all_subsections if s_p < int(s["pdf_page"]) <= e_p]
        base_num = str(idx + 1).zfill(num_width)
        sub_parts = _subdivide_long_chapter(
            base_num,
            display_title,
            s_p,
            e_p,
            max_chapter_pages,
            chapter_subs,
            features,
            body_size,
            doc=doc,
        )
        for sp in sub_parts:
            slug = _slugify_segment(sp["title"])
            item = {
                "name": f"{sp['prefix']}_{slug}",
                "title": sp["title"],
                "role": role,
                "start_page": sp["start_page"],
                "end_page": sp["end_page"],
                "pages": sp["pages"],
                "auto_subdivided": sp["auto_subdivided"],
                "_group_id": idx,
                "_absorbed_part_divider": bool(ch.get("absorbed_part_divider") and sp["start_page"] == s_p),
            }
            if "split_basis" in sp:
                item["split_basis"] = sp["split_basis"]
            if "confidence" in ch:
                item["confidence"] = ch["confidence"]
            parts.append(item)

    _propagate_monotonic_back_matter(parts, total_pages)
    return _merge_tiny_parts(
        parts,
        total_pages,
        min_chapter_pages=min_chapter_pages,
        max_chapter_pages=max_chapter_pages,
    )


def _validate_and_normalize_parts(
    raw_parts: list[dict[str, Any]],
    total_pages: int,
    *,
    max_chapter_pages: int = DEFAULT_MAX_CHAPTER_PAGES,
    features: list[dict[str, Any]] | None = None,
    body_size: float = 10.0,
    doc: Any = None,
) -> list[dict[str, Any]]:
    """Validate 100% contiguous page conservation (1..total_pages, 0 gaps, 0 overlaps) and enforce <=max_chapter_pages."""
    if not raw_parts:
        raise ValueError("Split plan contains no parts.")
    if constants.MAX_SPLIT_PARTS > 0 and len(raw_parts) > constants.MAX_SPLIT_PARTS:
        raise ValueError(
            f"Split plan has {len(raw_parts)} parts, exceeding the safety limit of {constants.MAX_SPLIT_PARTS} "
            "output PDFs (group smaller sections or increase --max-chapter-pages)."
        )

    normalized: list[dict[str, Any]] = []
    for idx, p in enumerate(raw_parts):
        if not isinstance(p, dict):
            raise ValueError(f"Invalid part entry at index {idx}: expected object.")
        if "start_page" not in p or "end_page" not in p:
            raise ValueError(f"Part entry at index {idx} is missing 'start_page' or 'end_page'.")
        s = int(p["start_page"])
        e = int(p["end_page"])
        if s < 1 or e < s or e > total_pages:
            raise ValueError(
                f"Invalid page range ({s}..{e}) at part index {idx} for {total_pages}-page PDF."
            )
        raw_name = _clean_bookmark_title(
            p.get("name") or p.get("title") or f"part_{idx + 1:02d}",
            max_chars=constants.MAX_BOOKMARK_TITLE_CHARS,
        ) or f"part_{idx + 1:02d}"
        normalized.append(
            {
                "name": raw_name,
                "title": _clean_bookmark_title(
                    p.get("title") or raw_name,
                    max_chars=constants.MAX_BOOKMARK_TITLE_CHARS,
                ) or raw_name,
                "start_page": s,
                "end_page": e,
                "allow_over_limit": bool(p.get("allow_over_limit", False)),
                "subsections": p.get("subsections") or [],
            }
        )

    # Verify strict contiguous coverage of 1..total_pages
    if normalized[0]["start_page"] != 1:
        raise ValueError(
            f"Page conservation failed: first part starts at page {normalized[0]['start_page']} instead of 1 "
            "(100% of front-matter pages must be preserved)."
        )
    for i in range(len(normalized) - 1):
        cur_end = normalized[i]["end_page"]
        nxt_start = normalized[i + 1]["start_page"]
        if nxt_start <= cur_end:
            raise ValueError(
                f"Page conservation failed: overlap between part {i + 1} (ends p.{cur_end}) "
                f"and part {i + 2} (starts p.{nxt_start})."
            )
        if nxt_start != cur_end + 1:
            raise ValueError(
                f"Page conservation failed: gap between page {cur_end} and page {nxt_start} "
                "(100% of book pages must be covered)."
            )
    if normalized[-1]["end_page"] != total_pages:
        raise ValueError(
            f"Page conservation failed: last part ends at page {normalized[-1]['end_page']} instead of {total_pages} "
            "(100% of back-matter pages must be preserved)."
        )

    # Safety net: auto-subdivide any part still exceeding max_chapter_pages (unless explicitly opted out)
    final_parts: list[dict[str, Any]] = []
    for part in normalized:
        count = part["end_page"] - part["start_page"] + 1
        if max_chapter_pages > 0 and count > max_chapter_pages and not part["allow_over_limit"]:
            # Preserve numeric prefix if present (e.g. "04_chapter_name" -> base "04", rest "chapter_name")
            m_pre = re.match(r"^(\d+)[_-](.+)$", part["name"])
            base_num = m_pre.group(1) if m_pre else ""
            base_title = part["title"]
            subs = [s for s in part["subsections"] if isinstance(s, dict) and "pdf_page" in s]
            sub_list = _subdivide_long_chapter(
                base_num or "part",
                base_title,
                part["start_page"],
                part["end_page"],
                max_chapter_pages,
                subs,
                features,
                body_size,
                doc=doc,
            )
            for sp in sub_list:
                slug = _slugify_segment(sp["title"])
                prefix = sp["prefix"] if base_num else f"{part['name']}_{sp['prefix']}"
                final_parts.append(
                    {
                        "name": f"{prefix}_{slug}" if base_num else prefix,
                        "title": sp["title"],
                        "start_page": sp["start_page"],
                        "end_page": sp["end_page"],
                        "pages": sp["pages"],
                    }
                )
        else:
            final_parts.append(
                {
                    "name": part["name"],
                    "title": part["title"],
                    "start_page": part["start_page"],
                    "end_page": part["end_page"],
                    "pages": count,
                }
            )
    if constants.MAX_SPLIT_PARTS > 0 and len(final_parts) > constants.MAX_SPLIT_PARTS:
        raise ValueError(
            f"Split plan has {len(final_parts)} parts after auto-subdivision, exceeding the safety limit of "
            f"{constants.MAX_SPLIT_PARTS} output PDFs (group smaller sections or increase --max-chapter-pages)."
        )
    return final_parts
