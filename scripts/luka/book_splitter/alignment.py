"""Tier 1 multi-signal alignment engine (piecewise offset + fast fuzzy heading match + monotonic DP)."""

from __future__ import annotations

import difflib
import json
from collections import Counter
from typing import Any

from .constants import (
    _STOPWORDS,
    MAX_SNIPPET_CANDIDATES,
    MAX_SNIPPET_CHARS,
    MAX_SNIPPET_ENTRIES,
    MAX_SNIPPET_TOTAL_BYTES,
    _normalize_text,
    _parse_printed_page,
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

    # When no header/footer anchors or PageLabels offset exist (e.g. unnumbered books), bootstrap a coarse
    # global offset from >=2 unambiguous prominent title hits that agree on the same `pdf_page - printed_page`.
    # Sample at most 40 numeric entries evenly and stop early once a consensus offset reaches >=5 hits.
    eff_offset_model = offset_model
    if offset_model.get("global_offset") is None and not offset_model.get("anchors"):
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

    # Pre-score candidate pages per entry
    candidates_per_entry: list[list[dict[str, Any]]] = []
    for entry in entries:
        printed_int, printed_lbl = _parse_printed_page(entry.get("printed_page"))
        expected_p: int | None = None
        is_anchored = False
        if printed_int is not None:
            expected_p, is_anchored = _predict_pdf_page_from_offset(printed_int, eff_offset_model, total_pages)
            if expected_p is not None and not (lo_page <= expected_p <= hi_page):
                expected_p = None

        # Exact native PDF page label hit (works for chapter-numbered pages like "2-1" too!)
        label_pdf_p = doc_labels.get(printed_lbl) if printed_lbl else None
        if label_pdf_p is not None and not (lo_page <= label_pdf_p <= hi_page):
            label_pdf_p = None

        # Two-stage title search: scan local offset window first; widen to full book only when
        # no offset prediction exists or the local window lacks a strong heading match (< 0.65).
        q_info = _prepare_entry_query(entry)
        title_hits: list[tuple[float, bool, int]] = []
        scanned_global = False
        if expected_p is not None:
            win_lo = max(lo_page, expected_p - 15)
            win_hi = min(hi_page, expected_p + 15)
            for p in range(win_lo, win_hi + 1):
                if p in toc_pages:
                    continue
                ts, prom = _score_title_on_page(entry, features[p - 1], body_size, q_info=q_info)
                if ts >= 0.30:
                    title_hits.append((ts, prom, p))
            best_local_ts = max((x[0] for x in title_hits), default=0.0)
            if best_local_ts < 0.65:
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

        # Safeguard: if global_offset predicts a different page than a local anchor, also score & include it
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
        title_score_by_p = {p: (ts, prom) for ts, prom, p in title_hits}

        cand_pages: set[int] = set()
        if expected_p is not None:
            for p in range(max(lo_page, expected_p - 12), min(hi_page, expected_p + 12) + 1):
                if p not in toc_pages:
                    cand_pages.add(p)
        if global_cand is not None:
            cand_pages.add(global_cand)
        if label_pdf_p is not None and label_pdf_p not in toc_pages:
            cand_pages.add(label_pdf_p)
        for _, _, p in title_hits[:12]:
            cand_pages.add(p)
        if not cand_pages:
            # Emergency fallback: sample evenly so DP never starves
            step = max(1, (hi_page - lo_page + 1) // 20)
            for p in range(lo_page, hi_page + 1, step):
                if p not in toc_pages:
                    cand_pages.add(p)

        scored_cands: list[dict[str, Any]] = []
        for p in sorted(cand_pages):
            feat = features[p - 1]
            ts, prom = title_score_by_p.get(p, (0.0, False))
            # Check non-numeric chapter-page label in header/footer (e.g. "2-1")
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

            lbl_score = 2.5 if (label_pdf_p == p or hf_label_hit) else 0.0
            title_pts = ts * (5.5 if prom else 3.5)
            opener_pts = 0.45 if feat["has_large_top_heading"] else 0.0
            hf_bonus = 0.6 if exact_hf_num else 0.0
            unary = off_score + lbl_score + title_pts + opener_pts + hf_bonus

            scored_cands.append(
                {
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
            )
        candidates_per_entry.append(scored_cands)

    # Dynamic Programming over entries (strictly increasing PDF pages)
    m = len(entries)
    dp: list[list[float]] = []
    back: list[list[int]] = []

    dp.append([c["unary"] for c in candidates_per_entry[0]])
    back.append([-1] * len(candidates_per_entry[0]))

    printed_ints = [_parse_printed_page(e.get("printed_page"))[0] for e in entries]

    for i in range(1, m):
        cur_cands = candidates_per_entry[i]
        prev_cands = candidates_per_entry[i - 1]
        p_prev_printed = printed_ints[i - 1]
        p_cur_printed = printed_ints[i]
        expected_delta = (
            (p_cur_printed - p_prev_printed)
            if (p_prev_printed is not None and p_cur_printed is not None and p_cur_printed > p_prev_printed)
            else None
        )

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

    # Backtrack optimal alignment
    best_last = max(range(len(dp[-1])), key=lambda idx_: dp[-1][idx_])
    chosen_indices = [0] * m
    chosen_indices[-1] = best_last
    for i in range(m - 1, 0, -1):
        chosen_indices[i - 1] = back[i][chosen_indices[i]]

    resolved: list[dict[str, Any]] = []
    for i, entry in enumerate(entries):
        cand = candidates_per_entry[i][chosen_indices[i]]
        # Pairwise delta check with neighbor(s) for confidence scoring
        delta_ok = False
        if i > 0 and printed_ints[i] is not None and printed_ints[i - 1] is not None:
            prev_cand = candidates_per_entry[i - 1][chosen_indices[i - 1]]
            exp_d = printed_ints[i] - printed_ints[i - 1]
            act_d = cand["pdf_page"] - prev_cand["pdf_page"]
            if exp_d > 0 and abs(act_d - exp_d) <= 1:
                delta_ok = True
        if i + 1 < m and printed_ints[i] is not None and printed_ints[i + 1] is not None:
            next_cand = candidates_per_entry[i + 1][chosen_indices[i + 1]]
            exp_d = printed_ints[i + 1] - printed_ints[i]
            act_d = next_cand["pdf_page"] - cand["pdf_page"]
            if exp_d > 0 and abs(act_d - exp_d) <= 1:
                delta_ok = True

        ts = cand["title_score"]
        prom = cand["prominent_title"]
        off_diff = cand["off_diff"]
        anchored = cand["is_anchored"]
        label_hit = cand["label_hit"]

        # Classify confidence strictly
        if (
            (ts >= 0.70 and off_diff is not None and off_diff <= 2)
            or (ts >= 0.85 and prom)
            or (label_hit and ts >= 0.55)
            or (off_diff == 0 and anchored and delta_ok)
            or (off_diff == 0 and cand["exact_hf_num"] and delta_ok)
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

        res_item = {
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
        resolved.append(res_item)

    return resolved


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
