"""Long-chapter (>100p) automatic subdivision along clean subsection/heading boundaries."""

from __future__ import annotations

import math
import re
from typing import Any

from .constants import (
    _CHAPTER_END_SECTION_RE,
    _STOPWORDS,
    DEFAULT_MIN_CHAPTER_PAGES,
    _clean_bookmark_title,
    _display_bbox,
    _normalize_text,
    _page_get_text_dict,
    _page_rotation_matrix,
)


def _find_heading_y_norm(
    page_num: int,
    title: str,
    *,
    doc: Any = None,
    features: list[dict[str, Any]] | None = None,
) -> float | None:
    """Return normalized vertical start (`0.0=top .. 1.0=bottom`) of `title` on `page_num`, or `None`."""
    q_norm = _normalize_text(title, strip_accents=True)
    if not q_norm:
        return None
    q_toks = [t for t in q_norm.split() if len(t) >= 3 and t not in _STOPWORDS] or q_norm.split()

    if doc is not None and 1 <= page_num <= len(doc):
        pg = doc[page_num - 1]
        h_pg = max(1.0, float(pg.rect.height))
        rot_mat = _page_rotation_matrix(pg)
        best_y: float | None = None
        for blk in _page_get_text_dict(pg).get("blocks", []):
            if blk.get("type") != 0:
                continue
            for ln in blk.get("lines", []):
                _, dy0, _, _ = _display_bbox(ln["bbox"], rot_mat)
                y0n = dy0 / h_pg
                if y0n < 0.065 or y0n > 0.93:
                    continue
                ltxt = _clean_bookmark_title("".join(sp.get("text", "") for sp in ln.get("spans", [])))
                ln_norm = _normalize_text(ltxt, strip_accents=True)
                if not ln_norm:
                    continue
                if (len(q_norm) >= 5 and q_norm in ln_norm) or ln_norm == q_norm:
                    if best_y is None or y0n < best_y:
                        best_y = y0n
                    continue
                ln_set = set(ln_norm.split())
                if q_toks and (sum(1 for t in q_toks if t in ln_set) / float(len(q_toks))) >= 0.60:
                    if best_y is None or y0n < best_y:
                        best_y = y0n
        return best_y

    if features is not None and 1 <= page_num <= len(features):
        feat = features[page_num - 1]
        best_y = None
        for h in feat.get("headings", []):
            y0n = float(h.get("y0", 0.5))
            if y0n < 0.065 or y0n > 0.93:
                continue
            hn = str(h.get("norm_ascii") or "")
            if not hn:
                continue
            if (len(q_norm) >= 5 and q_norm in hn) or hn == q_norm:
                if best_y is None or y0n < best_y:
                    best_y = y0n
                continue
            h_set = h.get("tokens_ascii") or frozenset(hn.split())
            if q_toks and (sum(1 for t in q_toks if t in h_set) / float(len(q_toks))) >= 0.60:
                if best_y is None or y0n < best_y:
                    best_y = y0n
        return best_y

    return None


def _find_best_subsplit_page(
    start_p: int,
    end_p: int,
    target_p: int,
    subsections: list[dict[str, Any]],
    features: list[dict[str, Any]] | None,
    body_size: float,
    *,
    doc: Any = None,
    min_allowed: int | None = None,
    max_allowed: int | None = None,
) -> tuple[int, str, str]:
    """Choose the cleanest split start page near `target_p` inside `(start_p, end_p]`."""
    window = max(5, int((end_p - start_p + 1) * 0.22))
    lo = max(start_p + 1, target_p - window)
    hi = min(end_p, target_p + window)
    if min_allowed is not None:
        lo = max(lo, min_allowed)
    if max_allowed is not None:
        hi = min(hi, max_allowed)

    # Priority 1a: Level-2 subsection boundary inside `[lo, hi]`, strongly preferring subsections
    # that open cleanly near the top of their page (`y <= 0.18..0.30`) over mid/bottom-page starts.
    # Priority 1b: Level-3 subsection fallback ONLY when no Level-2 boundary falls in `[lo, hi]`
    # (avoids arbitrary mid-code/mid-paragraph cuts in long chapters with coarse L2 sections).
    valid_l2 = [s for s in subsections if int(s.get("sub_depth", 1)) == 1 and lo <= int(s["pdf_page"]) <= hi]
    valid_subs = valid_l2 or [
        s for s in subsections if int(s.get("sub_depth", 1)) >= 2 and lo <= int(s["pdf_page"]) <= hi
    ]
    if valid_subs:
        def _sub_cost(sub: dict[str, Any]) -> tuple[float, int]:
            sp = int(sub["pdf_page"])
            dist_norm = abs(sp - target_p) / float(max(1, window))
            y_norm = _find_heading_y_norm(sp, str(sub.get("title") or ""), doc=doc, features=features)
            if y_norm is None:
                y_pen = 0.25
            elif y_norm <= 0.25:
                y_pen = 0.0
            elif y_norm <= 0.38:
                y_pen = 0.25
            elif y_norm <= 0.60:
                y_pen = 0.75
            else:
                y_pen = 1.35
            return (0.60 * dist_norm + y_pen, abs(sp - target_p))

        chosen = min(valid_subs, key=_sub_cost)
        basis = "subsection" if valid_l2 else "subsection_l3"
        return int(chosen["pdf_page"]), basis, str(chosen.get("title", ""))

    # Priority 2: Prominent textual heading near top of page (from extracted page features).
    # Rejects math/diagram arrow fragments (e.g. "-----→H --→0") and trailing "Exercises"/"Problems" headers.
    if features is not None:
        def _is_valid_subsplit_heading(text: str) -> bool:
            t = str(text or "").strip()
            if not t or _CHAPTER_END_SECTION_RE.match(t):
                return False
            non_ws = [c for c in t if not c.isspace()]
            if not non_ws:
                return False
            alnum_ratio = sum(1 for c in non_ws if c.isalnum()) / float(len(non_ws))
            if alnum_ratio < 0.55:
                return False
            return bool(re.search(r"[A-Za-zÀ-Ỹ]{3,}", t))

        best_p: int | None = None
        best_score = -1.0
        best_title = ""
        for p in range(lo, hi + 1):
            feat = features[p - 1]
            top_h = [
                h
                for h in feat["headings"]
                if h["y0"] <= 0.30 and h["size"] >= body_size * 1.18 and _is_valid_subsplit_heading(h["text"])
            ]
            if not top_h:
                continue
            max_sz = max(h["size"] for h in top_h)
            dist_pen = abs(p - target_p) / float(max(1, window))
            sc = (max_sz / max(1.0, body_size)) - 0.35 * dist_pen
            if sc > best_score:
                best_score = sc
                best_p = p
                best_title = top_h[0]["text"][:80]
        if best_p is not None:
            return best_p, "heading", best_title

        # Priority 2b: Bold top-of-page structural heading (e.g. statutory `§ 107`, numbered document/section
        # headers in diplomatic/legal volumes where headings use bold body-sized or slightly larger font).
        for p in range(lo, hi + 1):
            feat = features[p - 1]
            top_bold = [
                h
                for h in feat["headings"]
                if 0.08 <= h["y0"] <= 0.30
                and h["bold"]
                and _is_valid_subsplit_heading(h["text"])
                and (
                    h["size"] >= body_size * 1.04
                    or bool(
                        re.match(
                            r"^(?:§\s*\d+|(?:section|sec\.|article|art\.|doc(?:ument)?|no\.)\s+\d+|\d+[.)]\s+\S|\d+\.\d+\b)",
                            str(h["text"]).strip(),
                            re.IGNORECASE,
                        )
                    )
                )
            ]
            if not top_bold:
                continue
            max_sz = max(h["size"] for h in top_bold)
            dist_pen = abs(p - target_p) / float(max(1, window))
            sc = (max_sz / max(1.0, body_size)) - 0.35 * dist_pen
            if sc > best_score:
                best_score = sc
                best_p = p
                best_title = top_bold[0]["text"][:80]
        if best_p is not None:
            return best_p, "heading", best_title

    # Priority 3: Balanced midpoint
    return max(start_p + 1, min(end_p, target_p)), "midpoint", ""


def _subdivide_long_chapter(
    base_num: str,
    title: str,
    start_p: int,
    end_p: int,
    max_chapter_pages: int,
    subsections: list[dict[str, Any]],
    features: list[dict[str, Any]] | None,
    body_size: float,
    *,
    doc: Any = None,
) -> list[dict[str, Any]]:
    """Split a chapter exceeding `max_chapter_pages` into `k = ceil(len / max)` balanced parts."""
    count = end_p - start_p + 1
    if max_chapter_pages <= 0 or count <= max_chapter_pages:
        return [
            {
                "prefix": base_num,
                "title": title,
                "start_page": start_p,
                "end_page": end_p,
                "pages": count,
                "auto_subdivided": False,
            }
        ]

    def _run_subsplit_pass(n_parts: int) -> tuple[list[int], list[str]]:
        starts: list[int] = [start_p]
        reasons: list[str] = ["chapter_start"]
        cur_start = start_p
        for idx in range(1, n_parts):
            remaining_parts = n_parts - idx + 1
            remaining_pages = end_p - cur_start + 1
            ideal_len = int(round(remaining_pages / float(remaining_parts)))
            target_p = cur_start + ideal_len
            # Ensure neither left nor right exceeds max_chapter_pages where feasible
            min_allowed = max(cur_start + 1, end_p - (n_parts - idx) * max_chapter_pages + 1)
            max_allowed = min(end_p - (n_parts - idx) + 1, cur_start + max_chapter_pages)
            if min_allowed > max_allowed:
                chosen_p = max(cur_start + 1, min(end_p, target_p))
                reason = "midpoint"
            else:
                cand_p, reason, _ = _find_best_subsplit_page(
                    cur_start,
                    end_p,
                    target_p,
                    subsections,
                    features,
                    body_size,
                    doc=doc,
                    min_allowed=min_allowed,
                    max_allowed=max_allowed,
                )
                if min_allowed <= cand_p <= max_allowed:
                    chosen_p = cand_p
                else:
                    chosen_p = max(min_allowed, min(max_allowed, target_p))
                    reason = "midpoint"
            starts.append(chosen_p)
            reasons.append(reason)
            cur_start = chosen_p
        return starts, reasons

    k = int(math.ceil(count / float(max_chapter_pages)))
    has_sub_density = len(subsections) >= k
    # When minimal k packs average chunk length >90% of max_chapter_pages (e.g. 861p/9 = 95.7p),
    # early chunks easily exhaust total slack and force later chunks onto mid-sentence midpoint cuts.
    if k >= 2 and has_sub_density and (count / float(k)) > (max_chapter_pages * 0.90):
        k += 1
    cut_starts, cut_reasons = _run_subsplit_pass(k)
    has_split_candidates = has_sub_density or (features is not None)
    if has_split_candidates and "midpoint" in cut_reasons and k < count // max(1, DEFAULT_MIN_CHAPTER_PAGES):
        alt_starts, alt_reasons = _run_subsplit_pass(k + 1)
        if alt_reasons.count("midpoint") < cut_reasons.count("midpoint"):
            cut_starts, cut_reasons = alt_starts, alt_reasons

    out_parts: list[dict[str, Any]] = []
    for i, s_p in enumerate(cut_starts):
        e_p = (cut_starts[i + 1] - 1) if i + 1 < len(cut_starts) else end_p
        letter = chr(ord("a") + i) if i < 26 else f"p{i + 1}"
        out_parts.append(
            {
                "prefix": f"{base_num}{letter}",
                "title": f"{title} (Part {i + 1}/{len(cut_starts)})",
                "start_page": s_p,
                "end_page": e_p,
                "pages": e_p - s_p + 1,
                "auto_subdivided": True,
                "split_basis": cut_reasons[i],
            }
        )
    return out_parts
