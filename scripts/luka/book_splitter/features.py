"""Scan detection, native PageLabels inspection, and lightweight single-pass page feature extraction."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .constants import (
    _CHAPTER_HEADING_RE,
    _CTRL_CHARS_RE,
    _EDGE_LOWER_ROMAN_PAGE_RE,
    _EDGE_PAGE_NUM_RE,
    _LETTERSPACED_EDGE_NUM_RE,
    _PUA_SYMBOL_RE,
    _STANDALONE_PAGE_NUM_RE,
    _STANDALONE_ROMAN_PAGE_RE,
    _TRAILING_BACK_MATTER_RESCUE_RE,
    _TRAILING_REFS_RESCUE_RE,
    _WHITESPACE_RE,
    MIN_TEXT_CHARS_PER_PAGE,
    MIN_TEXT_PAGE_RATIO,
    SCAN_SAMPLE_COUNT,
    _decode_page_label,
    _display_bbox,
    _entry_full_title,
    _normalize_pua_digits,
    _normalize_text,
    _page_get_text_dict,
    _page_rotation_matrix,
    _roman_to_int,
)

def _detect_scanned_pdf(doc: Any) -> tuple[bool, dict[str, Any]]:
    """Sample pages across the book to detect scanned/image-only PDFs early."""
    total = len(doc)
    if total == 0:
        return True, {"sampled": 0, "text_pages": 0, "text_ratio": 0.0}

    if total <= SCAN_SAMPLE_COUNT:
        indices = list(range(total))
    else:
        lo = max(0, int(total * 0.05))
        hi = min(total - 1, max(lo + 1, int(total * 0.95)))
        step = (hi - lo) / float(SCAN_SAMPLE_COUNT - 1)
        indices = sorted({min(total - 1, int(round(lo + i * step))) for i in range(SCAN_SAMPLE_COUNT)})

    text_pages = 0
    for idx in indices:
        txt = (doc[idx].get_text("text") or "").strip()
        if len(txt) >= MIN_TEXT_CHARS_PER_PAGE:
            text_pages += 1

    ratio = text_pages / float(len(indices)) if indices else 0.0
    is_scanned = ratio < MIN_TEXT_PAGE_RATIO
    return is_scanned, {
        "sampled": len(indices),
        "text_pages": text_pages,
        "text_ratio": round(ratio, 3),
    }


def _extract_page_label_hints(doc: Any) -> dict[str, Any]:
    """Read native PDF PageLabels when present (e.g. Arabic '1' starting at PDF page 17)."""
    hints: dict[str, Any] = {"has_page_labels": False}
    try:
        raw_rules = doc.get_page_labels()
    except Exception:
        return hints
    if not raw_rules:
        return hints

    total = len(doc)
    arabic_first: tuple[int, int] | None = None
    has_non_arabic_prefix = False
    label_to_pdf: dict[str, int] = {}
    for p_idx in range(total):
        try:
            lbl = _decode_page_label(doc[p_idx].get_label() or "")
        except Exception:
            continue
        if not lbl:
            continue
        low = lbl.lower()
        if low not in label_to_pdf:
            label_to_pdf[low] = p_idx + 1
        if arabic_first is None:
            if lbl.isdigit():
                arabic_first = (p_idx + 1, int(lbl))
            else:
                has_non_arabic_prefix = True

    if not label_to_pdf:
        return hints

    hints["has_page_labels"] = True
    hints["rules_count"] = len(raw_rules)
    hints["has_non_arabic_prefix"] = has_non_arabic_prefix
    if arabic_first is not None:
        pdf_p, printed_n = arabic_first
        hints["arabic_start_pdf_page"] = pdf_p
        hints["arabic_start_printed"] = printed_n
        hints["page_label_offset"] = pdf_p - printed_n
    return hints


def _sort_lines_reading_order(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort lines top-to-bottom while keeping vertically overlapping same-row fragments left-to-right.

    Prevents superscripts or footnote markers on a right-side fragment (e.g. ``10.`` + ``Title¹``)
    from raising its ``y0`` slightly above the left-side number and scrambling reading order.
    """
    if len(lines) <= 1:
        return list(lines)
    ordered = sorted(lines, key=lambda it: (round(it["y0"], 4), round(it["x0"], 4)))
    rows: list[list[dict[str, Any]]] = []
    row_spans: list[tuple[float, float]] = []
    for ln in ordered:
        y0 = float(ln["y0"])
        y1 = float(ln["y1"])
        h = max(1e-4, y1 - y0)
        if rows:
            ry0, ry1 = row_spans[-1]
            rh = max(1e-4, ry1 - ry0)
            overlap = min(y1, ry1) - max(y0, ry0)
            if (y0 - ry0) <= 0.015 and overlap >= 0.45 * min(h, rh):
                rows[-1].append(ln)
                new_y1 = min(ry1, y1) if abs(y1 - ry1) > 0.015 else max(ry1, y1)
                row_spans[-1] = (min(ry0, y0), new_y1)
                continue
        rows.append([ln])
        row_spans.append((y0, y1))

    result: list[dict[str, Any]] = []
    for row in rows:
        if len(row) > 1:
            row.sort(key=lambda it: (round(it["x0"], 4), round(it["y0"], 4)))
        result.extend(row)
    return result


def _extract_page_lines(page: Any) -> tuple[list[dict[str, Any]], float]:
    """Return structured text lines sorted top-to-bottom plus page height."""
    rect = page.rect
    page_h = max(1.0, float(rect.height))
    page_w = max(1.0, float(rect.width))
    rot_mat = _page_rotation_matrix(page)
    raw = _page_get_text_dict(page)
    lines_out: list[dict[str, Any]] = []
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            if not spans:
                continue
            pieces: list[str] = []
            hf_pieces: list[str] = []
            prev_sp_x1: float | None = None
            max_size = 0.0
            weighted_size = 0.0
            char_count = 0
            is_bold = False
            for sp in spans:
                t = _normalize_pua_digits(sp.get("text", ""))
                if not t:
                    continue
                pieces.append(t)
                sp_bbox = sp.get("bbox")
                sp_dx0, _, sp_dx1, _ = _display_bbox(sp_bbox, rot_mat) if sp_bbox else (0.0, 0.0, 0.0, 0.0)
                if prev_sp_x1 is not None and sp_bbox and (sp_dx0 - prev_sp_x1) >= 10.0:
                    hf_pieces.append("   ")
                # Preserve control/tab/em/en separators (e.g. InDesign right-indent tab \x1f, \u2002/\u2003),
                # isolated PUA separator glyphs (e.g. OECD Wingdings pipe \uf07c), and >=2 spaces for edge page nums.
                hf_t = _CTRL_CHARS_RE.sub("   ", t)
                hf_t = _PUA_SYMBOL_RE.sub(" | ", hf_t)
                hf_t = re.sub(r"[\u2002-\u2009\t]+", "   ", hf_t)
                hf_t = re.sub(r"[ \u00a0]{2,}", "   ", hf_t)
                hf_pieces.append(hf_t)
                if sp_bbox and t.strip():
                    prev_sp_x1 = sp_dx1
                stripped = t.strip()
                if stripped:
                    sz = float(sp.get("size", 0.0) or 0.0)
                    max_size = max(max_size, sz)
                    weighted_size += sz * len(stripped)
                    char_count += len(stripped)
                    flags = int(sp.get("flags", 0) or 0)
                    font_name = str(sp.get("font", "") or "").lower()
                    if (flags & 16) or ("bold" in font_name) or ("black" in font_name) or ("heavy" in font_name):
                        is_bold = True
            text = _WHITESPACE_RE.sub(" ", "".join(pieces)).strip()
            if not text or char_count == 0:
                continue
            hf_text = re.sub(r"[ \u00a0]{2,}", "   ", "".join(hf_pieces)).strip()
            bbox = line.get("bbox", (0.0, 0.0, 0.0, 0.0))
            dx0, dy0, dx1, dy1 = _display_bbox(bbox, rot_mat)
            y0 = dy0 / page_h
            y1 = dy1 / page_h
            x0 = dx0 / page_w
            x1 = dx1 / page_w
            lines_out.append(
                {
                    "text": text,
                    "hf_text": hf_text,
                    "size": weighted_size / float(char_count),
                    "max_size": max_size,
                    "bold": is_bold,
                    "chars": char_count,
                    "y0": y0,
                    "y1": y1,
                    "x0": x0,
                    "x1": x1,
                }
            )
    return _sort_lines_reading_order(lines_out), page_h


def _estimate_body_font_size(doc: Any) -> float:
    """Estimate dominant body font size (rounded to 0.5 pt) from sampled pages."""
    total = len(doc)
    sample_n = min(total, 25)
    if sample_n == 0:
        return 10.0
    step = max(1, total // sample_n)
    hist: Counter[float] = Counter()
    for idx in range(0, total, step):
        lines, _ = _extract_page_lines(doc[idx])
        for ln in lines:
            if ln["chars"] >= 15 and 0.10 <= ln["y0"] <= 0.90:
                bucket = round(ln["size"] * 2.0) / 2.0
                if 6.0 <= bucket <= 24.0:
                    hist[bucket] += ln["chars"]
    if not hist:
        return 10.0
    return float(hist.most_common(1)[0][0])


def _extract_page_hf_tokens(lines: list[dict[str, Any]]) -> tuple[float, list[int], set[str]]:
    """Extract `(max_font, hf_nums, hf_labels)` from running header/footer bands of a single page."""
    hf_nums: list[int] = []
    hf_labels: set[str] = set()
    max_font = 0.0
    min_y0 = min((ln["y0"] for ln in lines), default=1.0)
    max_y1 = max((ln["y1"] for ln in lines), default=0.0)
    for ln in lines:
        max_font = max(max_font, ln["max_size"])
        in_band = (
            ln["y0"] <= 0.14
            or ln["y1"] >= 0.86
            or (min_y0 <= 0.25 and (ln["y0"] - min_y0) <= 0.015)
            or (max_y1 >= 0.75 and (max_y1 - ln["y1"]) <= 0.015)
        )
        if not in_band:
            continue
        txt = ln["text"].strip()
        hf_txt = str(ln.get("hf_text") or txt).strip()
        if len(txt) > 500 or len(hf_txt) > 500:
            continue
        m_standalone = _STANDALONE_PAGE_NUM_RE.match(txt) or _STANDALONE_PAGE_NUM_RE.match(hf_txt)
        if m_standalone:
            val = int(m_standalone.group(1))
            if 1 <= val <= 9999:
                hf_nums.append(val)
        else:
            matched_edge = False
            for m_edge in _EDGE_PAGE_NUM_RE.finditer(hf_txt):
                raw_n = m_edge.group(1) or m_edge.group(2)
                if raw_n:
                    val = int(raw_n)
                    if 1 <= val <= 9999:
                        hf_nums.append(val)
                        matched_edge = True
            if not matched_edge:
                for m_ls in _LETTERSPACED_EDGE_NUM_RE.finditer(hf_txt):
                    raw_ls = (m_ls.group(1) or m_ls.group(2) or "").replace(" ", "")
                    if raw_ls.isdigit():
                        val = int(raw_ls)
                        if 1 <= val <= 9999:
                            hf_nums.append(val)
        for tok in re.findall(r"\b(?:[A-Z]|\d{1,2})-\d{1,3}\b", txt):
            hf_labels.add(tok.lower())
        if len(txt) <= 24:
            m_rom = _STANDALONE_ROMAN_PAGE_RE.match(txt) or _STANDALONE_ROMAN_PAGE_RE.match(hf_txt)
            if m_rom and _roman_to_int(m_rom.group(1), max_val=80) is not None:
                hf_labels.add(m_rom.group(1).lower())
        elif len(hf_txt) <= 200:
            for m_er in _EDGE_LOWER_ROMAN_PAGE_RE.finditer(hf_txt):
                raw_r = m_er.group(1) or m_er.group(2)
                if raw_r and _roman_to_int(raw_r, max_val=80) is not None:
                    hf_labels.add(raw_r.lower())
    return max_font, sorted(set(hf_nums)), hf_labels


def _extract_page_prominent_headings(
    lines: list[dict[str, Any]],
    body_size: float,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Collect and merge prominent 1–3 line top headings plus top body lines for one page."""
    large_prominent: list[dict[str, Any]] = []
    bold_prominent: list[dict[str, Any]] = []
    top_body: list[str] = []
    for ln in lines:
        if ln["y0"] > 0.60:
            continue
        eff_size = ln["size"]
        if ln["y0"] < 0.09 and eff_size <= body_size * 1.10:
            continue
        if eff_size >= body_size * 1.12:
            if len(large_prominent) < 16:
                large_prominent.append(ln)
        elif ln["bold"] and len(ln["text"]) <= 100:
            if len(bold_prominent) < 6:
                bold_prominent.append(ln)
        elif len(top_body) < 12:
            top_body.append(ln["text"])

    top_prominent = _sort_lines_reading_order(large_prominent + bold_prominent)

    def _make_heading_item(text_val: str, size_val: float, bold_val: bool, y0_val: float) -> dict[str, Any]:
        norm = _normalize_text(text_val)
        norm_ascii = _normalize_text(text_val, strip_accents=True)
        return {
            "text": text_val,
            "norm": norm,
            "norm_ascii": norm_ascii,
            "tokens_ascii": frozenset(norm_ascii.split()),
            "size": size_val,
            "bold": bold_val,
            "y0": y0_val,
        }

    merged_headings: list[dict[str, Any]] = [
        _make_heading_item(ln["text"], ln["size"], ln["bold"], ln["y0"]) for ln in top_prominent
    ]
    for i in range(len(top_prominent) - 1):
        a = top_prominent[i]
        b = top_prominent[i + 1]
        if (b["y0"] - a["y1"]) <= 0.09:
            comb = f"{a['text']} {b['text']}"
            merged_headings.append(
                _make_heading_item(comb, max(a["size"], b["size"]), a["bold"] or b["bold"], a["y0"])
            )
        if i + 2 < len(top_prominent):
            c = top_prominent[i + 2]
            if (b["y0"] - a["y1"]) <= 0.09 and (c["y0"] - b["y1"]) <= 0.09:
                comb3 = f"{a['text']} {b['text']} {c['text']}"
                merged_headings.append(
                    _make_heading_item(
                        comb3,
                        max(a["max_size"], b["max_size"], c["max_size"]),
                        a["bold"] or b["bold"] or c["bold"],
                        a["y0"],
                    )
                )
    return merged_headings, top_body


def _extract_book_page_features(doc: Any) -> tuple[list[dict[str, Any]], float]:
    """Single-pass lightweight feature extraction for all pages in the book."""
    body_size = _estimate_body_font_size(doc)
    features: list[dict[str, Any]] = []
    for idx in range(len(doc)):
        lines, _ = _extract_page_lines(doc[idx])
        max_font, hf_nums, hf_labels = _extract_page_hf_tokens(lines)
        merged_headings, top_body = _extract_page_prominent_headings(lines, body_size)
        head_lines = [ln["text"] for ln in lines[:12]]
        tail_lines = [ln["text"] for ln in lines[-3:]] if len(lines) > 12 else []
        features.append(
            {
                "pdf_page": idx + 1,
                "hf_nums": hf_nums,
                "hf_labels": hf_labels,
                "headings": merged_headings,
                "top_body_norm": _normalize_text(" ".join(top_body)),
                "top_body_ascii": _normalize_text(" ".join(top_body), strip_accents=True),
                "max_font_pt": round(max_font, 1),
                "has_large_top_heading": any(h["size"] >= body_size * 1.25 and h["y0"] <= 0.45 for h in merged_headings),
                "head_lines": head_lines,
                "tail_lines": tail_lines,
            }
        )
    return features, body_size


def _detect_fallback_headings(features: list[dict[str, Any]], body_size: float, exclude_pages: set[int]) -> list[dict[str, Any]]:
    """Tier-2 heuristic: detect prominent chapter/section opening headings across the book."""
    found: list[dict[str, Any]] = []
    for feat in features:
        p = feat["pdf_page"]
        if p in exclude_pages:
            continue
        best: dict[str, Any] | None = None
        for h in feat["headings"]:
            if h["y0"] > 0.45 or h["size"] < body_size * 1.22:
                continue
            if _CHAPTER_HEADING_RE.match(h["text"]):
                if best is None or h["size"] > best["size"]:
                    best = h
        if best is not None:
            found.append(
                {
                    "pdf_page": p,
                    "title": best["text"][:140],
                    "font_pt": round(best["size"], 1),
                }
            )
            if len(found) >= 100:
                break
    return found


_TRAILING_BM_KEYWORDS = ("bibliography", "works cited", "references", "index")
_TRAILING_REFS_KEYWORDS = ("bibliography", "works cited", "references")


def _page_has_keywords(page: Any, keywords: tuple[str, ...]) -> bool:
    """Fast plain-text pre-filter to skip pages that cannot contain a target trailing heading."""
    raw = (page.get_text("text") or "")[:1500].lower()
    return any(kw in raw for kw in keywords)


def _find_matching_top_heading_on_page(
    page: Any,
    pattern: re.Pattern[str],
    min_size: float,
) -> str | None:
    """Return the first prominent top-half single line matching `pattern` on `page`, or `None`."""
    lines, _ = _extract_page_lines(page)
    for ln in lines:
        if 0.07 <= ln["y0"] <= 0.45 and ln["size"] >= min_size:
            txt = ln["text"].strip()
            if pattern.match(txt):
                return txt
    return None


def _has_per_chapter_references(
    body_entries: list[dict[str, Any]],
    all_subsections: list[dict[str, Any]],
    last_p: int,
    eff_body_size: float,
    *,
    features: list[dict[str, Any]] | None = None,
    doc: Any = None,
) -> bool:
    """Detect whether the book places per-chapter `References`/`Bibliography` sections inside earlier chapters."""
    sub_ref_cnt = sum(
        1
        for s in all_subsections
        if _TRAILING_REFS_RESCUE_RE.match(str(s.get("title") or "").strip())
    )
    if sub_ref_cnt >= 2:
        return True

    min_ref_size = eff_body_size * 1.25
    if features is not None:
        for feat in features[: max(0, last_p - 1)]:
            for h in feat.get("headings", []):
                if (
                    0.07 <= float(h.get("y0", 1.0)) <= 0.45
                    and float(h.get("size", 0.0)) >= min_ref_size
                    and _TRAILING_REFS_RESCUE_RE.match(str(h.get("text") or "").strip())
                ):
                    return True
        return False

    if doc is None:
        return False

    # Tier 0 fast probe: inspect the trailing half (up to 25p) of up to 4 preceding chapters.
    ordered_starts = sorted({int(e["pdf_page"]) for e in body_entries if int(e["pdf_page"]) <= last_p})
    prev_ranges: list[tuple[int, int]] = []
    for i in range(len(ordered_starts) - 1):
        ch_s = ordered_starts[i]
        ch_e = ordered_starts[i + 1] - 1
        if ch_e > ch_s + 2:
            prev_ranges.append((ch_s, ch_e))
    for ch_s, ch_e in prev_ranges[-4:]:
        span = ch_e - ch_s + 1
        probe_from = max(ch_s + 1, ch_e - min(25, max(6, span // 2)) + 1)
        for p in range(probe_from, ch_e + 1):
            pg = doc[p - 1]
            if not _page_has_keywords(pg, _TRAILING_REFS_KEYWORDS):
                continue
            if _find_matching_top_heading_on_page(pg, _TRAILING_REFS_RESCUE_RE, min_ref_size):
                return True
    return False


def _scan_trailing_candidates_from_features(
    features: list[dict[str, Any]],
    scan_start: int,
    total_pages: int,
    body_size: float,
    existing_canons: set[str],
) -> list[dict[str, Any]]:
    """Collect distinct prominent trailing back-matter headings from pre-extracted page features."""
    min_sz = body_size * 1.35
    seen_canons = set(existing_canons)
    candidates: list[dict[str, Any]] = []
    for p in range(scan_start, min(total_pages, len(features)) + 1):
        for h in features[p - 1].get("headings", []):
            if not (0.07 <= float(h.get("y0", 1.0)) <= 0.45 and float(h.get("size", 0.0)) >= min_sz):
                continue
            txt = str(h.get("text") or "").strip()
            if not _TRAILING_BACK_MATTER_RESCUE_RE.match(txt):
                continue
            canon = _normalize_text(txt)
            if canon in seen_canons:
                continue
            seen_canons.add(canon)
            display = txt.title() if txt.isupper() else txt
            candidates.append({"title": display, "pdf_page": p, "role": "back_matter", "confidence": "high"})
            break
    return candidates


def _scan_trailing_candidates_from_doc(
    doc: Any,
    scan_start: int,
    total_pages: int,
    existing_canons: set[str],
) -> tuple[list[dict[str, Any]], float]:
    """Lazily scan tail pages of `doc` for unbookmarked Bibliography/References/Index headings."""
    seen_canons = set(existing_canons)
    candidates: list[dict[str, Any]] = []
    eff_body_size: float | None = None
    for p in range(scan_start, min(total_pages, len(doc)) + 1):
        pg = doc[p - 1]
        if not _page_has_keywords(pg, _TRAILING_BM_KEYWORDS):
            continue
        lines, _ = _extract_page_lines(pg)
        matched_line: dict[str, Any] | None = None
        for ln in lines:
            if 0.07 <= ln["y0"] <= 0.45 and _TRAILING_BACK_MATTER_RESCUE_RE.match(ln["text"].strip()):
                matched_line = ln
                break
        if matched_line is None:
            continue
        if eff_body_size is None:
            eff_body_size = _estimate_body_font_size(doc)
        if matched_line["size"] < eff_body_size * 1.35:
            continue
        txt = matched_line["text"].strip()
        canon = _normalize_text(txt)
        if canon in seen_canons:
            continue
        seen_canons.add(canon)
        display = txt.title() if txt.isupper() else txt
        candidates.append({"title": display, "pdf_page": p, "role": "back_matter", "confidence": "high"})
    return candidates, (eff_body_size if eff_body_size is not None else 10.0)


def _detect_trailing_back_matter(
    total_pages: int,
    body_entries: list[dict[str, Any]],
    all_subsections: list[dict[str, Any]],
    *,
    features: list[dict[str, Any]] | None = None,
    body_size: float = 10.0,
    doc: Any = None,
    min_part_pages: int = 5,
) -> list[dict[str, Any]]:
    """Rescue prominent unbookmarked trailing Bibliography/References/Index sections in the final 25% of a book."""
    if total_pages < 40 or not body_entries or (features is None and doc is None):
        return []
    min_tail = max(3, int(min_part_pages))
    last_p = max(int(e["pdf_page"]) for e in body_entries)
    scan_start = max(last_p + 5, int(total_pages * 0.75))
    if scan_start > total_pages - min_tail + 1:
        return []

    existing_canons: set[str] = set()
    for e in body_entries:
        existing_canons.add(_normalize_text(_entry_full_title(e)))
        existing_canons.add(_normalize_text(str(e.get("title") or "")))
    existing_canons.discard("")

    if features is not None:
        eff_body_size = body_size
        candidates = _scan_trailing_candidates_from_features(
            features, scan_start, total_pages, body_size, existing_canons
        )
    else:
        candidates, eff_body_size = _scan_trailing_candidates_from_doc(
            doc, scan_start, total_pages, existing_canons
        )

    if not candidates:
        return []

    if any(_TRAILING_REFS_RESCUE_RE.match(str(c["title"])) for c in candidates):
        if _has_per_chapter_references(
            body_entries, all_subsections, last_p, eff_body_size, features=features, doc=doc
        ):
            candidates = [c for c in candidates if not _TRAILING_REFS_RESCUE_RE.match(str(c["title"]))]

    # Drop short trailing stubs (e.g. a 1-page "Index available online" notice at the final page).
    while candidates and (total_pages - int(candidates[-1]["pdf_page"]) + 1) < min_tail:
        candidates.pop()
    filtered: list[dict[str, Any]] = []
    for idx_c, cand in enumerate(candidates):
        c_start = int(cand["pdf_page"])
        c_end = int(candidates[idx_c + 1]["pdf_page"]) - 1 if idx_c + 1 < len(candidates) else total_pages
        if (c_end - c_start + 1) >= min_tail:
            filtered.append(cand)
    return filtered
