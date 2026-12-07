"""Tier 1 multi-signal alignment engine (piecewise offset + fast fuzzy heading match + monotonic DP)."""

from __future__ import annotations

import difflib
import json
from collections import Counter
from typing import Any

from .constants import (
    _BARE_NUMBERED_CH1_RE,
    _EXPLICIT_CHAPTER_OR_PART_RE,
    _FRONT_MATTER_RE,
    _HEADING_STRUCT_STOPWORDS,
    _STOPWORDS,
    _TOC_SELF_ENTRY_RE,
    MAX_SNIPPET_CANDIDATES,
    MAX_SNIPPET_CHARS,
    MAX_SNIPPET_ENTRIES,
    MAX_SNIPPET_TOTAL_BYTES,
    _entry_full_title,
    _is_roman_numeral_page,
    _normalize_text,
    _parse_bare_roman_part,
    _parse_printed_page,
    _roman_to_int,
)

def _build_offset_model(
    features: list[dict[str, Any]],
    page_label_hints: dict[str, Any],
    toc_pages: set[int],
) -> dict[str, Any]:
    """Estimate global & piecewise offset (`pdf_page - printed_page`) from running headers/footers."""
    by_page_nums: dict[int, set[int]] = {
        f["pdf_page"]: set(f["hf_nums"]) for f in features if f["pdf_page"] not in toc_pages
    }
    supported_anchors: list[tuple[int, int, int]] = []  # (pdf_page, printed_page, offset)
    offset_counts: Counter[int] = Counter()

    for p, nums in by_page_nums.items():
        for n in nums:
            # Check consecutive or odd/even page neighbors
            supported = (
                ((p - 1) in by_page_nums and (n - 1) in by_page_nums[p - 1])
                or ((p + 1) in by_page_nums and (n + 1) in by_page_nums[p + 1])
                or ((p - 2) in by_page_nums and (n - 2) in by_page_nums[p - 2])
                or ((p + 2) in by_page_nums and (n + 2) in by_page_nums[p + 2])
            )
            if supported:
                off = p - n
                supported_anchors.append((p, n, off))
                offset_counts[off] += 1

    total_pages = len(features)
    # Scale minimum cluster support gently with book length so 2-3 stray header/footer numbers
    # on a 500p unnumbered or 2-up book cannot poison global_offset with a bogus constant shift.
    min_global_support = max(3, min(12, int(total_pages * 0.04)))

    global_offset: int | None = None
    if offset_counts:
        top_off, top_cnt = offset_counts.most_common(1)[0]
        if top_cnt >= min_global_support:
            global_offset = top_off
    if global_offset is None and "page_label_offset" in page_label_hints:
        global_offset = int(page_label_hints["page_label_offset"])

    # Keep anchors consistent with major clusters to avoid stray list numbers.
    # When no reliable global_offset exists on a long book (>=80p), require min_global_support
    # so isolated 2-page coincidences do not poison DP predictions.
    top_cnt = offset_counts[global_offset] if (global_offset is not None and global_offset in offset_counts) else 0
    min_cluster_cnt = 2 if (global_offset is not None or total_pages < 80) else min_global_support
    valid_offsets: set[int] = set()
    for off, cnt in offset_counts.items():
        if cnt < min_cluster_cnt:
            continue
        if global_offset is not None and top_cnt >= 15 and abs(off - global_offset) > 15:
            min_far = max(6, int(top_cnt * 0.10)) if (global_offset >= 0 and off < 0) else 4
            if cnt < min_far:
                continue
        valid_offsets.add(off)
    clean_anchors = [a for a in supported_anchors if a[2] in valid_offsets]
    clean_anchors.sort(key=lambda a: (a[1], a[0]))  # sort by printed_page, pdf_page

    return {
        "global_offset": global_offset,
        "anchors": clean_anchors,
        "offset_counts": dict(offset_counts),
        "offset_clusters": dict(offset_counts.most_common(5)),
        "supported_anchor_count": len(clean_anchors),
    }


def _predict_pdf_page_from_offset(printed_page: int, offset_model: dict[str, Any], total_pages: int) -> tuple[int | None, bool]:
    """Predict PDF page for `printed_page` using nearest piecewise anchors, returning `(pdf_page, is_anchored)`."""
    anchors: list[tuple[int, int, int]] = offset_model["anchors"]
    g_off: int | None = offset_model["global_offset"]
    off_counts: dict[int, int] = offset_model.get("offset_counts") or offset_model.get("offset_clusters") or {}

    def _anchor_strength(anc: tuple[int, int, int]) -> tuple[int, int, int]:
        off = anc[2]
        return (
            off_counts.get(off, 0),
            1 if (g_off is not None and off == g_off) else 0,
            -abs(off - g_off) if g_off is not None else 0,
        )

    if anchors:
        # Exact printed_page match in header/footer anchors (prefer strongest offset cluster on collision)
        exact = [a for a in anchors if a[1] == printed_page]
        if exact:
            best_exact = max(exact, key=_anchor_strength)
            return best_exact[0], True
        # Find nearest anchor(s) bracketing printed_page
        prev_a = [a for a in anchors if a[1] < printed_page]
        next_a = [a for a in anchors if a[1] > printed_page]
        if prev_a and next_a:
            p_anc = prev_a[-1]
            n_anc = next_a[0]
            # If both brackets share the exact same offset -> rock-solid interpolation
            if p_anc[2] == n_anc[2]:
                cand = printed_page + p_anc[2]
                if 1 <= cand <= total_pages:
                    return cand, True
            # Otherwise pick the closer anchor by printed page distance (breaking ties by cluster support)
            d_prev = printed_page - p_anc[1]
            d_next = n_anc[1] - printed_page
            if d_prev < d_next:
                closer = p_anc
            elif d_next < d_prev:
                closer = n_anc
            else:
                closer = max((p_anc, n_anc), key=_anchor_strength)
            cand = printed_page + closer[2]
            if 1 <= cand <= total_pages:
                return cand, (abs(printed_page - closer[1]) <= 15)
        elif prev_a or next_a:
            closer = prev_a[-1] if prev_a else next_a[0]
            cand = printed_page + closer[2]
            if 1 <= cand <= total_pages:
                return cand, (abs(printed_page - closer[1]) <= 20)

    if g_off is not None:
        cand = printed_page + g_off
        if 1 <= cand <= total_pages:
            return cand, False
    return None, False


def _extract_query_tokens(text_ascii: str) -> tuple[str, ...]:
    toks = [t for t in text_ascii.split() if len(t) >= 2 and t not in _STOPWORDS]
    if not toks:
        toks = text_ascii.split()
    return tuple(toks)


def _token_match_score(
    query_norm: str,
    query_ascii: str,
    target_norm: str,
    target_ascii: str,
    *,
    q_tokens: tuple[str, ...] | None = None,
    t_tokens: frozenset[str] | None = None,
) -> float:
    """Compute robust fuzzy match score in [0.0, 1.0] combining token recall and sequence similarity."""
    if not query_norm or not target_norm:
        return 0.0
    if query_norm == target_norm or (query_ascii and query_ascii == target_ascii):
        return 1.0
    if len(query_norm) >= 5 and (query_norm in target_norm or (query_ascii and query_ascii in target_ascii)):
        # Discount single-word queries contained inside more specific multi-word headings
        # (e.g. "Index" inside "Index of People", "Notes" inside "Release Notes") while keeping
        # structural prefix hits (e.g. "Chapter 1 Introduction") near 1.0.
        q_c = [t for t in (q_tokens if q_tokens is not None else _extract_query_tokens(query_ascii)) if t not in _HEADING_STRUCT_STOPWORDS and not t.isdigit()]
        t_raw = t_tokens if t_tokens is not None else frozenset(target_ascii.split())
        t_c = [t for t in t_raw if len(t) >= 2 and t not in _STOPWORDS and t not in _HEADING_STRUCT_STOPWORDS and not t.isdigit()]
        if len(q_c) == 1 and len(t_c) >= 2:
            prec = 1.0 / float(len(t_c))
            return 0.55 + 0.25 * prec
        # Strong containment; slightly discount if target is dramatically longer
        len_ratio = min(1.0, len(query_norm) / float(max(1, len(target_norm))))
        return 0.85 + 0.15 * len_ratio

    qt_list = q_tokens if q_tokens is not None else _extract_query_tokens(query_ascii)
    tt_set = t_tokens if t_tokens is not None else frozenset(target_ascii.split())
    if not qt_list or not tt_set:
        return 0.0

    hits = 0.0
    t_len = len(tt_set)
    for qt in qt_list:
        if qt in tt_set:
            hits += 1.0
        elif len(qt) >= 4 and t_len <= 24:
            q_len = len(qt)
            max_diff = max(2, int(q_len * 0.25))
            q_chars = set(qt)
            best_tok = 0.0
            for tt in tt_set:
                if abs(len(tt) - q_len) > max_diff:
                    continue
                if len(q_chars.intersection(tt)) < 2:
                    continue
                r = difflib.SequenceMatcher(None, qt, tt).ratio()
                if r > best_tok:
                    best_tok = r
                    if best_tok >= 0.95:
                        break
            if best_tok >= 0.82:
                hits += best_tok

    recall = hits / float(len(qt_list))
    # Mathematically, when recall == 0.0 then 0.70*0 + 0.30*seq <= 0.30 (< 0.35 threshold in caller).
    if recall <= 0.0:
        return 0.0
    sm = difflib.SequenceMatcher(None, query_ascii, target_ascii)
    if 0.70 * recall + 0.30 * sm.quick_ratio() < 0.34:
        return 0.0
    return min(1.0, 0.70 * recall + 0.30 * sm.ratio())


def _prepare_entry_query(entry: dict[str, Any]) -> dict[str, Any]:
    """Pre-compute normalized query strings and tokens once per TOC entry before page scanning."""
    raw_title = str(entry.get("title") or "").strip()
    raw_label = str(entry.get("label") or "").strip()
    q_title = _normalize_text(raw_title)
    q_title_a = _normalize_text(raw_title, strip_accents=True)
    q_label = _normalize_text(raw_label)
    q_label_a = _normalize_text(raw_label, strip_accents=True)
    q_full = _normalize_text(f"{raw_label} {raw_title}") if raw_label else q_title
    q_full_a = _normalize_text(f"{raw_label} {raw_title}", strip_accents=True) if raw_label else q_title_a
    return {
        "q_title": q_title,
        "q_title_a": q_title_a,
        "q_title_tokens": _extract_query_tokens(q_title_a) if q_title_a else (),
        "q_label": q_label,
        "q_label_a": q_label_a,
        "q_full": q_full,
        "q_full_a": q_full_a,
        "q_full_tokens": _extract_query_tokens(q_full_a) if q_full_a else (),
    }


def _score_title_on_page(
    entry: dict[str, Any],
    feat: dict[str, Any],
    body_size: float,
    *,
    q_info: dict[str, Any] | None = None,
) -> tuple[float, bool]:
    """Score how well `entry`'s title/label matches prominent headings on page `feat`."""
    qi = q_info if q_info is not None else _prepare_entry_query(entry)
    q_title = qi["q_title"]
    q_title_a = qi["q_title_a"]
    q_title_tokens = qi["q_title_tokens"]
    q_label = qi["q_label"]
    q_label_a = qi["q_label_a"]
    q_full = qi["q_full"]
    q_full_a = qi["q_full_a"]
    q_full_tokens = qi["q_full_tokens"]

    best_score = 0.0
    prominent_hit = False

    for h in feat["headings"]:
        h_tokens = h.get("tokens_ascii")
        s_title = (
            _token_match_score(
                q_title,
                q_title_a,
                h["norm"],
                h["norm_ascii"],
                q_tokens=q_title_tokens,
                t_tokens=h_tokens,
            )
            if q_title
            else 0.0
        )
        s_full = (
            _token_match_score(
                q_full,
                q_full_a,
                h["norm"],
                h["norm_ascii"],
                q_tokens=q_full_tokens,
                t_tokens=h_tokens,
            )
            if q_label
            else 0.0
        )
        raw_sim = max(s_title, s_full)
        if raw_sim < 0.35:
            continue
        if h["size"] >= body_size * 1.22:
            weight = 1.0
            if raw_sim >= 0.65:
                prominent_hit = True
        elif h["size"] >= body_size * 1.10 or h["bold"]:
            weight = 0.82
            if raw_sim >= 0.72:
                prominent_hit = True
        else:
            weight = 0.55
        sc = raw_sim * weight
        if q_label and (q_label_a in h["norm_ascii"]):
            sc = min(1.0, sc + 0.12)
        if sc > best_score:
            best_score = sc

    # Also check label-only prominence (e.g. "Chapter 5" alone on a divider line)
    if best_score < 0.45 and q_label and len(q_label_a) >= 4:
        for h in feat["headings"]:
            if h["size"] >= body_size * 1.22 and q_label_a in h["norm_ascii"]:
                best_score = max(best_score, 0.55)
                prominent_hit = True

    # Weak fallback in top body text (helps when heading font equals body font)
    if best_score < 0.35 and q_title and len(q_title_a) >= 8 and feat["top_body_ascii"]:
        if q_title_a in feat["top_body_ascii"]:
            best_score = max(best_score, 0.32)

    return round(best_score, 3), prominent_hit


def _bootstrap_coarse_offset_model(
    entries: list[dict[str, Any]],
    features: list[dict[str, Any]],
    body_size: float,
    offset_model: dict[str, Any],
    toc_pages: set[int],
    lo_page: int,
    hi_page: int,
) -> dict[str, Any]:
    """Bootstrap a coarse global offset from >=2 unambiguous title hits when no header/footer anchors exist."""
    if offset_model.get("global_offset") is not None or offset_model.get("anchors"):
        return offset_model

    numeric_entries = [
        (entry, p_int)
        for entry in entries
        for p_int, _ in (_parse_printed_page(entry.get("printed_page")),)
        if p_int is not None
    ]
    if len(numeric_entries) > 40:
        step_b = len(numeric_entries) / 40.0
        numeric_entries = [numeric_entries[int(i * step_b)] for i in range(40)]

    implied_counts: Counter[int] = Counter()
    for entry, p_int in numeric_entries:
        q_info = _prepare_entry_query(entry)
        best_ts = 0.0
        best_ps: list[int] = []
        for p in range(lo_page, hi_page + 1):
            if p in toc_pages:
                continue
            ts, prom = _score_title_on_page(entry, features[p - 1], body_size, q_info=q_info)
            if prom and ts >= 0.78:
                if ts > best_ts + 0.02:
                    best_ts = ts
                    best_ps = [p]
                elif abs(ts - best_ts) <= 0.02:
                    best_ps.append(p)
        if len(best_ps) == 1:
            off_cand = best_ps[0] - p_int
            implied_counts[off_cand] += 1
            if implied_counts[off_cand] >= 5:
                break

    if implied_counts:
        top_off, top_cnt = implied_counts.most_common(1)[0]
        if top_cnt >= 2:
            eff_offset_model = dict(offset_model)
            eff_offset_model["global_offset"] = top_off
            return eff_offset_model
    return offset_model


def _search_entry_title_hits(
    entry: dict[str, Any],
    features: list[dict[str, Any]],
    body_size: float,
    eff_offset_model: dict[str, Any],
    toc_pages: set[int],
    lo_page: int,
    hi_page: int,
    printed_int: int | None,
    expected_p: int | None,
    label_pdf_p: int | None,
    q_info: dict[str, Any],
) -> tuple[list[tuple[float, bool, int]], int | None]:
    """Run two-stage title search (local window first, widening globally if < 0.65) and include global_offset safeguard."""
    title_hits: list[tuple[float, bool, int]] = []
    scanned_global = False
    win_lo = lo_page
    win_hi = hi_page
    if expected_p is not None:
        win_lo = max(lo_page, expected_p - 15)
        win_hi = min(hi_page, expected_p + 15)
        for p in range(win_lo, win_hi + 1):
            if p in toc_pages:
                continue
            ts, prom = _score_title_on_page(entry, features[p - 1], body_size, q_info=q_info)
            if ts >= 0.30:
                title_hits.append((ts, prom, p))
        if max((x[0] for x in title_hits), default=0.0) < 0.65:
            title_hits.clear()
            scanned_global = True
    else:
        scanned_global = True

    if scanned_global:
        for p in range(lo_page, hi_page + 1):
            if p in toc_pages:
                continue
            ts, prom = _score_title_on_page(entry, features[p - 1], body_size, q_info=q_info)
            if ts >= 0.30:
                title_hits.append((ts, prom, p))
    elif label_pdf_p is not None and label_pdf_p not in toc_pages and not (win_lo <= label_pdf_p <= win_hi):
        ts, prom = _score_title_on_page(entry, features[label_pdf_p - 1], body_size, q_info=q_info)
        if ts >= 0.30:
            title_hits.append((ts, prom, label_pdf_p))

    global_cand: int | None = None
    g_off_val = eff_offset_model.get("global_offset")
    if printed_int is not None and g_off_val is not None:
        cand_g = printed_int + int(g_off_val)
        if cand_g != expected_p and lo_page <= cand_g <= hi_page and cand_g not in toc_pages:
            global_cand = cand_g
            if not scanned_global and (expected_p is None or not (win_lo <= cand_g <= win_hi)):
                ts, prom = _score_title_on_page(entry, features[cand_g - 1], body_size, q_info=q_info)
                if ts >= 0.30:
                    title_hits.append((ts, prom, cand_g))

    title_hits.sort(key=lambda x: (-x[0], x[2]))
    return title_hits, global_cand


def _collect_candidate_pages(
    entry: dict[str, Any],
    features: list[dict[str, Any]],
    body_size: float,
    toc_pages: set[int],
    lo_page: int,
    hi_page: int,
    expected_p: int | None,
    global_cand: int | None,
    label_pdf_p: int | None,
    printed_lbl: str,
    title_hits: list[tuple[float, bool, int]],
    title_score_by_p: dict[int, tuple[float, bool]],
    q_info: dict[str, Any],
) -> set[int]:
    """Assemble the union of offset, label, hf_labels, top title-hit, and emergency fallback candidate pages."""
    cand_pages: set[int] = set()
    if expected_p is not None:
        for p in range(max(lo_page, expected_p - 12), min(hi_page, expected_p + 12) + 1):
            if p not in toc_pages:
                cand_pages.add(p)
    if global_cand is not None:
        cand_pages.add(global_cand)
    if label_pdf_p is not None and label_pdf_p not in toc_pages:
        cand_pages.add(label_pdf_p)
    if printed_lbl and not printed_lbl.isdigit():
        for p in range(lo_page, hi_page + 1):
            if p not in toc_pages and printed_lbl in features[p - 1]["hf_labels"]:
                cand_pages.add(p)
                if p not in title_score_by_p:
                    ts, prom = _score_title_on_page(entry, features[p - 1], body_size, q_info=q_info)
                    if ts >= 0.30:
                        title_score_by_p[p] = (ts, prom)
    for _, _, p in title_hits[:12]:
        cand_pages.add(p)
    if not cand_pages:
        step = max(1, (hi_page - lo_page + 1) // 20)
        cand_pages.update(p for p in range(lo_page, hi_page + 1, step) if p not in toc_pages)
        if not cand_pages:
            for p in range(lo_page, hi_page + 1):
                if p not in toc_pages:
                    cand_pages.add(p)
                    if len(cand_pages) >= 20:
                        break
        if not cand_pages:
            cand_pages.add(lo_page)
    return cand_pages


def _compute_candidate_unary(
    p: int,
    feat: dict[str, Any],
    ts: float,
    prom: bool,
    printed_int: int | None,
    printed_lbl: str,
    expected_p: int | None,
    is_anchored: bool,
    label_pdf_p: int | None,
) -> dict[str, Any]:
    """Compute the multi-signal unary score dictionary for one candidate PDF page."""
    hf_label_hit = bool(printed_lbl and not printed_lbl.isdigit() and printed_lbl in feat["hf_labels"])
    exact_hf_num = bool(printed_int is not None and printed_int in feat["hf_nums"])

    off_score = 0.0
    off_diff: int | None = None
    if expected_p is not None:
        off_diff = abs(p - expected_p)
        if off_diff == 0:
            off_score = 4.2 if is_anchored else 3.2
        elif off_diff == 1:
            off_score = 2.6 if is_anchored else 2.0
        elif off_diff <= 3:
            off_score = 1.2
        elif off_diff <= 8:
            off_score = 0.3
        else:
            off_score = -0.8

    lbl_score = (3.2 if expected_p is None else 2.5) if (label_pdf_p == p or hf_label_hit) else 0.0
    title_pts = ts * (5.5 if prom else 3.5) + (1.8 if (prom and ts >= 0.82) else 0.0)
    opener_pts = 0.45 if feat["has_large_top_heading"] else 0.0
    hf_bonus = 0.6 if exact_hf_num else 0.0
    dense_non_opener_pen = (
        -1.2 if (ts == 0.0 and not feat["has_large_top_heading"] and len(feat["head_lines"]) >= 10) else 0.0
    )
    unary = off_score + lbl_score + title_pts + opener_pts + hf_bonus + dense_non_opener_pen

    return {
        "pdf_page": p,
        "unary": unary,
        "title_score": ts,
        "prominent_title": prom,
        "off_diff": off_diff,
        "is_anchored": is_anchored,
        "exact_hf_num": exact_hf_num,
        "label_hit": (label_pdf_p == p or hf_label_hit),
        "expected_p": expected_p,
    }


def _score_entry_candidates(
    entry: dict[str, Any],
    features: list[dict[str, Any]],
    body_size: float,
    eff_offset_model: dict[str, Any],
    toc_pages: set[int],
    doc_labels: dict[str, int],
    lo_page: int,
    hi_page: int,
) -> list[dict[str, Any]]:
    """Collect candidate PDF pages for one TOC entry and compute multi-signal unary scores."""
    total_pages = len(features)
    printed_int, printed_lbl = _parse_printed_page(entry.get("printed_page"))
    expected_p: int | None = None
    is_anchored = False
    if printed_int is not None:
        expected_p, is_anchored = _predict_pdf_page_from_offset(printed_int, eff_offset_model, total_pages)
        if expected_p is not None and not (lo_page <= expected_p <= hi_page):
            expected_p = None

    label_pdf_p = doc_labels.get(printed_lbl) if printed_lbl else None
    if label_pdf_p is not None and not (lo_page <= label_pdf_p <= hi_page):
        label_pdf_p = None

    q_info = _prepare_entry_query(entry)
    title_hits, global_cand = _search_entry_title_hits(
        entry, features, body_size, eff_offset_model, toc_pages, lo_page, hi_page,
        printed_int, expected_p, label_pdf_p, q_info,
    )
    title_score_by_p = {p: (ts, prom) for ts, prom, p in title_hits}
    cand_pages = _collect_candidate_pages(
        entry, features, body_size, toc_pages, lo_page, hi_page,
        expected_p, global_cand, label_pdf_p, printed_lbl, title_hits, title_score_by_p, q_info,
    )
    return [
        _compute_candidate_unary(
            p, features[p - 1], *title_score_by_p.get(p, (0.0, False)),
            printed_int, printed_lbl, expected_p, is_anchored, label_pdf_p,
        )
        for p in sorted(cand_pages)
    ]


def _solve_monotonic_dp(
    candidates_per_entry: list[list[dict[str, Any]]],
    expected_delta_fn: Any,
    toc_pages: set[int],
    lo_page: int,
    hi_page: int,
) -> list[int]:
    """Run strictly increasing dynamic programming over candidate pages and backtrack optimal indices."""
    m = len(candidates_per_entry)
    dp: list[list[float]] = [[c["unary"] for c in candidates_per_entry[0]]]
    back: list[list[int]] = [[-1] * len(candidates_per_entry[0])]

    for i in range(1, m):
        cur_cands = candidates_per_entry[i]
        prev_cands = candidates_per_entry[i - 1]
        expected_delta = expected_delta_fn(i - 1, i)

        # Guarantee at least one strictly forward candidate (> min_prev_p) when pruned title hits all sit
        # at/before the preceding entry's pages, preventing backward-jumping DP alignments.
        min_prev_p = min(c["pdf_page"] for c in prev_cands) if prev_cands else lo_page
        max_avail_for_i = max(min_prev_p + 1, hi_page - (m - 1 - i))
        if cur_cands and all(c["pdf_page"] <= min_prev_p for c in cur_cands) and min_prev_p < hi_page:
            best_prev_idx = max(range(len(prev_cands)), key=lambda idx_: dp[i - 1][idx_])
            anchor_prev_p = prev_cands[best_prev_idx]["pdf_page"]
            fallback_p = (
                anchor_prev_p + expected_delta
                if expected_delta is not None
                else anchor_prev_p + max(1, (hi_page - anchor_prev_p) // max(1, m - i))
            )
            fallback_p = max(min_prev_p + 1, min(max_avail_for_i, hi_page, fallback_p))
            if fallback_p in toc_pages and fallback_p < hi_page:
                fallback_p += 1
            cur_cands.append(
                {
                    "pdf_page": fallback_p,
                    "unary": -3.0,
                    "title_score": 0.0,
                    "prominent_title": False,
                    "off_diff": None,
                    "is_anchored": False,
                    "exact_hf_num": False,
                    "label_hit": False,
                    "expected_p": None,
                }
            )

        cur_dp = [-1e9] * len(cur_cands)
        cur_back = [-1] * len(cur_cands)

        for cj_idx, cj in enumerate(cur_cands):
            pj = cj["pdf_page"]
            best_val = -1e9
            best_pi = -1
            for pi_idx, pi in enumerate(prev_cands):
                prev_p = pi["pdf_page"]
                if pj <= prev_p:
                    continue
                trans = 0.0
                if expected_delta is not None:
                    actual_delta = pj - prev_p
                    delta_err = abs(actual_delta - expected_delta)
                    if delta_err == 0:
                        trans = 3.2
                    elif delta_err == 1:
                        trans = 2.0
                    elif delta_err <= 3:
                        trans = 0.8
                    elif delta_err <= 8:
                        trans = -0.5
                    else:
                        trans = -2.2
                val = dp[i - 1][pi_idx] + cj["unary"] + trans
                if val > best_val:
                    best_val = val
                    best_pi = pi_idx
            # Only allow non-monotonic fallback if NO forward transition existed anywhere in cur_cands
            if best_pi == -1 and prev_cands:
                best_pi = max(range(len(prev_cands)), key=lambda idx_: dp[i - 1][idx_])
                best_val = dp[i - 1][best_pi] + cj["unary"] - 25.0
            cur_dp[cj_idx] = best_val
            cur_back[cj_idx] = best_pi
        dp.append(cur_dp)
        back.append(cur_back)

    best_last = max(range(len(dp[-1])), key=lambda idx_: dp[-1][idx_])
    chosen_indices = [0] * m
    chosen_indices[-1] = best_last
    for i in range(m - 1, 0, -1):
        chosen_indices[i - 1] = back[i][chosen_indices[i]]
    return chosen_indices


def _build_resolved_alignment(
    entries: list[dict[str, Any]],
    candidates_per_entry: list[list[dict[str, Any]]],
    chosen_indices: list[int],
    features: list[dict[str, Any]],
    expected_delta_fn: Any,
) -> list[dict[str, Any]]:
    """Classify alignment confidence (`high`/`medium`/`low`) and format resolved entries."""
    m = len(entries)
    resolved: list[dict[str, Any]] = []
    for i, entry in enumerate(entries):
        cand = candidates_per_entry[i][chosen_indices[i]]
        # Pairwise delta check with neighbor(s) for confidence scoring (supports both Arabic and Roman runs)
        delta_ok = False
        if i > 0:
            exp_d = expected_delta_fn(i - 1, i)
            if exp_d is not None:
                prev_cand = candidates_per_entry[i - 1][chosen_indices[i - 1]]
                act_d = cand["pdf_page"] - prev_cand["pdf_page"]
                if abs(act_d - exp_d) <= 1:
                    delta_ok = True
        if i + 1 < m:
            exp_d = expected_delta_fn(i, i + 1)
            if exp_d is not None:
                next_cand = candidates_per_entry[i + 1][chosen_indices[i + 1]]
                act_d = next_cand["pdf_page"] - cand["pdf_page"]
                if abs(act_d - exp_d) <= 1:
                    delta_ok = True

        ts = cand["title_score"]
        prom = cand["prominent_title"]
        off_diff = cand["off_diff"]
        anchored = cand["is_anchored"]
        label_hit = cand["label_hit"]

        # Classify confidence strictly: require either textual title support (`ts >= 0.25`) or a sparse/graphic
        # opener page (`len(head_lines) <= 3`) before granting `"high"` from pure page-number offset alone.
        is_sparse_opener = len(features[cand["pdf_page"] - 1]["head_lines"]) <= 3
        if (
            (ts >= 0.70 and off_diff is not None and off_diff <= 2)
            or (ts >= 0.85 and prom)
            or (label_hit and ts >= 0.55)
            or (off_diff == 0 and anchored and delta_ok and (ts >= 0.25 or is_sparse_opener))
            or (off_diff == 0 and cand["exact_hf_num"] and delta_ok and (ts >= 0.25 or is_sparse_opener))
        ):
            confidence = "high"
        elif (
            (off_diff is not None and off_diff <= 1 and (anchored or delta_ok))
            or (ts >= 0.65 and (off_diff is None or off_diff <= 5))
            or label_hit
        ):
            confidence = "medium"
        else:
            confidence = "low"

        # Verify strict monotonicity against previous resolved page
        if resolved and cand["pdf_page"] <= resolved[-1]["pdf_page"]:
            confidence = "low"

        resolved.append(
            {
                "label": str(entry.get("label") or "").strip(),
                "title": str(entry.get("title") or "").strip(),
                "printed_page": entry.get("printed_page"),
                "level": int(entry.get("level", 1)),
                "pdf_page": cand["pdf_page"],
                "confidence": confidence,
                "signals": {
                    "title_score": ts,
                    "prominent_title": prom,
                    "offset_diff": off_diff,
                    "anchored_offset": anchored,
                    "delta_consistent": delta_ok,
                },
            }
        )
    return resolved


def _align_entries_dp(
    entries: list[dict[str, Any]],
    features: list[dict[str, Any]],
    body_size: float,
    offset_model: dict[str, Any],
    toc_pages: set[int],
    doc_labels: dict[str, int],
    *,
    min_page: int = 1,
    max_page: int | None = None,
) -> list[dict[str, Any]]:
    """Align TOC entries onto strictly increasing PDF pages using multi-signal dynamic programming."""
    total_pages = len(features)
    hi_page = min(total_pages, max_page if max_page is not None else total_pages)
    lo_page = max(1, min_page)
    if not entries or lo_page > hi_page:
        return []

    eff_offset_model = _bootstrap_coarse_offset_model(
        entries, features, body_size, offset_model, toc_pages, lo_page, hi_page
    )
    candidates_per_entry = [
        _score_entry_candidates(entry, features, body_size, eff_offset_model, toc_pages, doc_labels, lo_page, hi_page)
        for entry in entries
    ]

    printed_ints = [_parse_printed_page(e.get("printed_page"))[0] for e in entries]
    printed_romans = [
        _roman_to_int(_parse_printed_page(e.get("printed_page"))[1], max_val=80)
        if printed_ints[idx_r] is None
        else None
        for idx_r, e in enumerate(entries)
    ]

    def _expected_printed_delta(idx_a: int, idx_b: int) -> int | None:
        pa, pb = printed_ints[idx_a], printed_ints[idx_b]
        if pa is not None and pb is not None and pb > pa:
            return pb - pa
        ra, rb = printed_romans[idx_a], printed_romans[idx_b]
        if ra is not None and rb is not None and rb > ra:
            return rb - ra
        return None

    chosen_indices = _solve_monotonic_dp(
        candidates_per_entry, _expected_printed_delta, toc_pages, lo_page, hi_page
    )
    return _build_resolved_alignment(
        entries, candidates_per_entry, chosen_indices, features, _expected_printed_delta
    )


def _find_front_matter_prefix_len(primary_entries: list[dict[str, Any]]) -> int:
    """Return length of leading front-matter prefix in `primary_entries` that may live before/within the TOC."""
    if len(primary_entries) <= 1:
        return 0

    def _is_body_blocker(idx: int) -> bool:
        e = primary_entries[idx]
        if e.get("is_part_divider"):
            return True
        ft = _entry_full_title(e)
        if _EXPLICIT_CHAPTER_OR_PART_RE.match(ft) or (_parse_bare_roman_part(ft) is not None):
            return True
        if _BARE_NUMBERED_CH1_RE.match(ft) and any(
            str(_entry_full_title(nxt)).startswith(("2 ", "2.", "2:"))
            for nxt in primary_entries[idx + 1 : idx + 4]
        ):
            return True
        return False

    # 1. If a TOC self-entry ("Contents" / "Table of Contents") appears before any body chapter/part,
    #    everything up through that TOC self-entry is front-matter (e.g. Acknowledgments, Introduction, TOC).
    fm_end = 0
    scan_toc_lim = min(len(primary_entries) - 1, 12)
    for i in range(scan_toc_lim):
        if _is_body_blocker(i):
            break
        if _TOC_SELF_ENTRY_RE.match(_entry_full_title(primary_entries[i])):
            fm_end = i + 1

    # 2. Continue across any immediately following standard front-matter or Roman-paged entries
    while fm_end < len(primary_entries) - 1:
        if _is_body_blocker(fm_end):
            break
        e = primary_entries[fm_end]
        ft = _entry_full_title(e)
        if _FRONT_MATTER_RE.match(ft) or _TOC_SELF_ENTRY_RE.match(ft):
            fm_end += 1
            continue
        if _is_roman_numeral_page(e.get("printed_page")):
            has_upcoming_body = any(
                str(nxt.get("printed_page") or "").strip().isdigit()
                or bool(_EXPLICIT_CHAPTER_OR_PART_RE.match(_entry_full_title(nxt)))
                or bool(nxt.get("is_part_divider"))
                for nxt in primary_entries[fm_end + 1 : fm_end + 13]
            )
            if has_upcoming_body:
                fm_end += 1
                continue
        break
    return fm_end


def _make_resolved_front_item(
    entry: dict[str, Any],
    pdf_page: int,
    *,
    confidence: str = "medium",
    title_score: float = 0.0,
) -> dict[str, Any]:
    return {
        "label": str(entry.get("label") or "").strip(),
        "title": str(entry.get("title") or "").strip(),
        "printed_page": entry.get("printed_page"),
        "level": int(entry.get("level", 1)),
        "pdf_page": int(pdf_page),
        "confidence": confidence,
        "signals": {
            "title_score": title_score,
            "prominent_title": False,
            "offset_diff": None,
            "anchored_offset": False,
            "delta_consistent": False,
        },
    }


def _align_primary_entries_two_phase(
    primary_entries: list[dict[str, Any]],
    features: list[dict[str, Any]],
    body_size: float,
    offset_model: dict[str, Any],
    toc_pages: set[int],
    doc_labels: dict[str, int],
    *,
    min_body_page: int,
    max_page: int,
) -> list[dict[str, Any]]:
    """Two-phase alignment: align body/back entries first after TOC, then scope front-matter entries before body.

    Eliminates pre-TOC front-matter bleed (entries listed in the TOC that actually live before or at the TOC
    pages, which otherwise got forced into body pages when `min_page = max(toc_pages) + 1`).
    """
    fm_end = _find_front_matter_prefix_len(primary_entries)
    if fm_end <= 0 or min_body_page <= 1:
        return _align_entries_dp(
            primary_entries,
            features,
            body_size,
            offset_model,
            toc_pages,
            doc_labels,
            min_page=min_body_page,
            max_page=max_page,
        )

    front_entries = primary_entries[:fm_end]
    body_entries = primary_entries[fm_end:]
    resolved_body = _align_entries_dp(
        body_entries,
        features,
        body_size,
        offset_model,
        toc_pages,
        doc_labels,
        min_page=min_body_page,
        max_page=max_page,
    )
    if not resolved_body or int(resolved_body[0]["pdf_page"]) <= 1:
        return _align_entries_dp(
            primary_entries,
            features,
            body_size,
            offset_model,
            toc_pages,
            doc_labels,
            min_page=min_body_page,
            max_page=max_page,
        )

    fm_hi = int(resolved_body[0]["pdf_page"]) - 1
    toc_self_idx = -1
    for i, e in enumerate(front_entries):
        if _TOC_SELF_ENTRY_RE.match(_entry_full_title(e)):
            toc_self_idx = i

    resolved_front: list[dict[str, Any]] = []
    if toc_self_idx >= 0 and toc_pages and 1 <= min(toc_pages) <= fm_hi:
        toc_min = min(toc_pages)
        toc_max = max(toc_pages)
        pre_entries = front_entries[:toc_self_idx]
        mid_entry = front_entries[toc_self_idx]
        post_entries = front_entries[toc_self_idx + 1 :]

        if pre_entries:
            if toc_min > 1:
                resolved_front.extend(
                    _align_entries_dp(
                        pre_entries,
                        features,
                        body_size,
                        offset_model,
                        toc_pages,
                        doc_labels,
                        min_page=1,
                        max_page=toc_min - 1,
                    )
                )
            else:
                resolved_front.extend(_make_resolved_front_item(e, 1, confidence="medium") for e in pre_entries)

        resolved_front.append(_make_resolved_front_item(mid_entry, toc_min, confidence="high", title_score=1.0))

        if post_entries:
            if toc_max < fm_hi:
                resolved_front.extend(
                    _align_entries_dp(
                        post_entries,
                        features,
                        body_size,
                        offset_model,
                        toc_pages,
                        doc_labels,
                        min_page=toc_max + 1,
                        max_page=fm_hi,
                    )
                )
            else:
                resolved_front.extend(_make_resolved_front_item(e, fm_hi, confidence="medium") for e in post_entries)
    else:
        avail_fm = [p for p in range(1, fm_hi + 1) if p not in toc_pages]
        if avail_fm:
            resolved_front = _align_entries_dp(
                front_entries,
                features,
                body_size,
                offset_model,
                toc_pages,
                doc_labels,
                min_page=1,
                max_page=fm_hi,
            )
        else:
            resolved_front = [_make_resolved_front_item(e, fm_hi, confidence="medium") for e in front_entries]

    return resolved_front + resolved_body


def _build_candidate_snippets(
    resolved: list[dict[str, Any]],
    features: list[dict[str, Any]],
    body_size: float,
    toc_pages: set[int],
) -> tuple[list[dict[str, Any]], bool]:
    """Attach bounded verification snippets (<=12 entries x <=5 pages x <=700 chars, <=24 KB total)."""
    uncertain = [r for r in resolved if r["confidence"] == "low"]
    if len(uncertain) < MAX_SNIPPET_ENTRIES:
        meds = [r for r in resolved if r["confidence"] == "medium"]
        uncertain.extend(meds[: max(0, MAX_SNIPPET_ENTRIES - len(uncertain))])

    out: list[dict[str, Any]] = []
    total_bytes = 0
    truncated = False
    total_pages = len(features)

    for item in uncertain[:MAX_SNIPPET_ENTRIES]:
        center = int(item["pdf_page"])
        cand_pages = [
            p
            for p in range(max(1, center - 2), min(total_pages, center + 2) + 1)
            if p not in toc_pages
        ][:MAX_SNIPPET_CANDIDATES]
        page_snips: list[dict[str, Any]] = []
        for p in cand_pages:
            f = features[p - 1]
            lines_txt = "\n".join(f["head_lines"])
            if f["tail_lines"]:
                lines_txt += "\n---\n" + "\n".join(f["tail_lines"])
            if len(lines_txt) > MAX_SNIPPET_CHARS:
                lines_txt = lines_txt[:MAX_SNIPPET_CHARS].rstrip() + "..."
            snip_obj = {
                "pdf_page": p,
                "max_font_pt": f["max_font_pt"],
                "body_font_pt": body_size,
                "hf_nums": f["hf_nums"],
                "excerpt": lines_txt,
            }
            size_b = len(json.dumps(snip_obj, ensure_ascii=False).encode("utf-8"))
            if total_bytes + size_b > MAX_SNIPPET_TOTAL_BYTES:
                truncated = True
                break
            page_snips.append(snip_obj)
            total_bytes += size_b
        if page_snips:
            out.append(
                {
                    "label": item["label"],
                    "title": item["title"],
                    "printed_page": item["printed_page"],
                    "predicted_pdf_page": center,
                    "confidence": item["confidence"],
                    "candidates": page_snips,
                }
            )
        if truncated:
            break

    if len([r for r in resolved if r["confidence"] == "low"]) > MAX_SNIPPET_ENTRIES:
        truncated = True
    return out, truncated
