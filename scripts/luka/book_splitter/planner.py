"""Split plan builder (separate Front/Back matter, >100p auto-subdivision, 100% page conservation QA)."""

from __future__ import annotations

import math
import re
from typing import Any

from . import constants
from .constants import (
    _BACK_MATTER_ABOUT_AUTHOR_RE,
    _BACK_MATTER_INDEX_SUFFIX_RE,
    _BACK_MATTER_LIST_RE,
    _BACK_MATTER_RE,
    _BACK_MATTER_TRAILING_ACK_RE,
    _BARE_NUMBERED_CH1_RE,
    _BODY_START_STOP_RE,
    _CHAPTER_END_SECTION_RE,
    _EXPLICIT_CHAPTER_OR_PART_RE,
    _FRONT_MATTER_RE,
    _LETTERED_APPENDIX_RE,
    _PART_LABEL_RE,
    _STOPWORDS,
    DEFAULT_MAX_CHAPTER_PAGES,
    DEFAULT_MIN_CHAPTER_PAGES,
    _clean_bookmark_title,
    _display_bbox,
    _normalize_text,
    _page_rotation_matrix,
    _parse_bare_roman_part,
    _slugify_segment,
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
        for blk in pg.get_text("dict").get("blocks", []):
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
    if has_sub_density and "midpoint" in cut_reasons and k < count // max(1, DEFAULT_MIN_CHAPTER_PAGES):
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


def _is_part_entry(entry: dict[str, Any]) -> bool:
    if entry.get("is_part_divider"):
        return True
    title = str(entry.get("title") or "").strip()
    return bool(_PART_LABEL_RE.match(title))


_CONFIDENCE_RANK = {"low": 0, "medium": 1, "high": 2}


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
    - Prefers merging backward into the previous same-role part; if first in its role (or backward would exceed
      `max_chapter_pages`), merges forward into the next same-role part.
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
        # Dominant contributor (more pages; tie breaks toward left) keeps filename slug, group id, and primary title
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
        if max_chapter_pages > 0 and (int(a["pages"]) + int(b["pages"])) > max_chapter_pages:
            return False
        return True

    changed = True
    while changed:
        changed = False
        for i, cur in enumerate(work):
            if cur.get("role") == "front_matter":
                continue
            if int(cur["pages"]) >= min_chapter_pages:
                continue
            # A tiny opener that absorbed a Part divider (e.g. "Part 2: Protocols" + 1p intro) must merge
            # FORWARD into the next chapter of the same Part, never backward into the previous Part.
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

    # Re-number sequential prefixes cleanly across non-front-matter parts while preserving subsplit group letters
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
    # Sort and deduplicate identical start pages (preferring a real chapter over a same-page Part divider)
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
            deduped[-1] = ch_copy
            continue
        deduped.append(dict(ch))

    if not deduped:
        return []

    # Separate leading front-matter entries into a single clean 00_front_matter section
    first_body_idx = 0
    while first_body_idx < len(deduped) - 1 and _FRONT_MATTER_RE.match(
        str(deduped[first_body_idx].get("title", "")).strip()
    ):
        first_body_idx += 1

    # Safe front-matter anchor lookahead: handles books (Pressbooks, AsciiDoc, DocBook, Word)
    # whose opening bookmark(s) are the book title or short publisher notes BEFORE Contents/Preface/Acknowledgments.
    # Strictly stops before any chapter opener, Part divider, Introduction, or chapter-sized (>=12p) entry.
    max_fm_page = min(40, int(total_pages * 0.15))
    last_fm_anchor: int | None = None
    scan_limit = min(len(deduped) - 1, first_body_idx + 10)
    for idx_fm in range(first_body_idx, scan_limit):
        cand = deduped[idx_fm]
        cand_p = int(cand["pdf_page"])
        if cand_p > max_fm_page:
            break
        if cand.get("is_part_divider") or cand.get("absorbed_part_divider"):
            break
        ct = str(cand.get("title") or "").strip()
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
                cand_title = str(cand.get("title") or "").strip()
                cand_label = str(cand.get("label") or "").strip()
                is_bare_ch1 = bool(
                    _BARE_NUMBERED_CH1_RE.match(cand_title)
                    and any(
                        re.match(r"^2(?:[.:]|\s+)\S", str(nxt.get("title") or "").strip())
                        for nxt in deduped[first_body_idx + 1 : first_body_idx + 4]
                    )
                )
                if (
                    cand.get("is_part_divider")
                    or cand.get("absorbed_part_divider")
                    or _EXPLICIT_CHAPTER_OR_PART_RE.match(cand_title)
                    or _EXPLICIT_CHAPTER_OR_PART_RE.match(cand_label)
                    or is_bare_ch1
                ):
                    break
                first_body_idx += 1

    body_entries = deduped[first_body_idx:]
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

    # Identify trailing lettered appendices (e.g. GNU Texinfo / LaTeX `\appendix`: `A Title`, `B Title`, ...)
    # strictly AFTER >=2 numbered chapters in the back half of the book (never triggers on "A Brief History...").
    numbered_idxs: list[int] = []
    for i_ch, ch_item in enumerate(body_entries):
        ct_raw = _clean_bookmark_title(ch_item.get("title") or ch_item.get("label") or "")
        if re.match(r"^(?:(?:chapter|ch\.|chương|chuong)\s+)?\d+(?:[.:]|\s+)\S", ct_raw, re.IGNORECASE):
            numbered_idxs.append(i_ch)
    lettered_appendix_idxs: set[int] = set()
    if len(numbered_idxs) >= 2:
        last_num_idx = numbered_idxs[-1]
        seq_run: list[int] = []
        expected_ord = ord("A")
        for i_ch in range(last_num_idx + 1, len(body_entries)):
            ch_item = body_entries[i_ch]
            if int(ch_item["pdf_page"]) < int(total_pages * 0.50):
                continue
            ct_raw = _clean_bookmark_title(ch_item.get("title") or ch_item.get("label") or "")
            m_let = _LETTERED_APPENDIX_RE.match(ct_raw)
            if m_let and ord(m_let.group(1)) == expected_ord:
                seq_run.append(i_ch)
                expected_ord += 1
            elif seq_run:
                break
        if len(seq_run) >= 2:
            lettered_appendix_idxs.update(seq_run)
        elif len(seq_run) == 1:
            ct_one = _clean_bookmark_title(body_entries[seq_run[0]].get("title") or "")
            if re.match(r"^A[.:]\s+\S", ct_one):
                lettered_appendix_idxs.add(seq_run[0])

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
        display_title = f"{label}: {title}" if (label and label.lower() not in title.lower()) else title
        explicit_back = str(ch.get("role") or "").strip().lower() == "back_matter"
        in_early_front_zone = (not has_seen_chapter) and s_p < int(total_pages * 0.25)
        is_unnumbered_back_index = bool(
            s_p >= int(total_pages * 0.65)
            and len(title.split()) <= 6
            and not _EXPLICIT_CHAPTER_OR_PART_RE.match(title)
            and not re.match(r"^\d", title)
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
        is_back = explicit_back or (
            (not in_early_front_zone)
            and (
                (idx in lettered_appendix_idxs)
                or bool(_BACK_MATTER_RE.match(title))
                or bool(_BACK_MATTER_RE.match(label))
                or is_unnumbered_back_index
                or is_trailing_back_list
                or is_trailing_about_author
                or is_trailing_ack
            )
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

    # Any untagged section strictly sandwiched between two `back_matter` parts in the final 35% of the book
    # (e.g. unprefixed Annex / Methodology / Links for Print Edition sitting between References and Notes/Versioning)
    # is also back_matter unless explicitly labeled as a numbered Chapter/Part/Epilogue/Afterword.
    back_indices = [i for i, p in enumerate(parts) if p.get("role") == "back_matter"]
    if len(back_indices) >= 2:
        first_bm, last_bm = back_indices[0], back_indices[-1]
        for i in range(first_bm + 1, last_bm):
            p = parts[i]
            if p.get("role") != "chapter":
                continue
            if int(p["start_page"]) < int(total_pages * 0.65):
                continue
            pt_title = str(p.get("title") or "").strip()
            if _EXPLICIT_CHAPTER_OR_PART_RE.match(pt_title) or re.match(
                r"^(?:(?:first|second|third)\s+)?(?:epilogue|afterword)\b", pt_title, re.IGNORECASE
            ):
                continue
            p["role"] = "back_matter"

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
            "output PDFs (group smaller sections or increase -MaxChapterPages)."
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
            f"{constants.MAX_SPLIT_PARTS} output PDFs (group smaller sections or increase -MaxChapterPages)."
        )
    return final_parts
