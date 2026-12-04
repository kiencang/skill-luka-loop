"""Scan detection, native PageLabels inspection, and lightweight single-pass page feature extraction."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .constants import (
    _CHAPTER_HEADING_RE,
    _CTRL_CHARS_RE,
    _EDGE_PAGE_NUM_RE,
    _LETTERSPACED_EDGE_NUM_RE,
    _PUA_SYMBOL_RE,
    _STANDALONE_PAGE_NUM_RE,
    _WHITESPACE_RE,
    MIN_TEXT_CHARS_PER_PAGE,
    MIN_TEXT_PAGE_RATIO,
    SCAN_SAMPLE_COUNT,
    _clean_bookmark_title,
    _display_bbox,
    _normalize_pua_digits,
    _normalize_text,
    _page_rotation_matrix,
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
            lbl = _clean_bookmark_title(doc[p_idx].get_label() or "")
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


def _extract_page_lines(page: Any) -> tuple[list[dict[str, Any]], float]:
    """Return structured text lines sorted top-to-bottom plus page height."""
    rect = page.rect
    page_h = max(1.0, float(rect.height))
    page_w = max(1.0, float(rect.width))
    rot_mat = _page_rotation_matrix(page)
    raw = page.get_text("dict")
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
    lines_out.sort(key=lambda it: (round(it["y0"], 4), round(it["x0"], 4)))
    return lines_out, page_h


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


def _extract_book_page_features(doc: Any) -> tuple[list[dict[str, Any]], float]:
    """Single-pass lightweight feature extraction for all pages in the book."""
    body_size = _estimate_body_font_size(doc)
    features: list[dict[str, Any]] = []
    for idx in range(len(doc)):
        lines, _ = _extract_page_lines(doc[idx])
        hf_nums: list[int] = []
        hf_labels: set[str] = set()
        max_font = 0.0
        min_y0 = min((ln["y0"] for ln in lines), default=1.0)
        max_y1 = max((ln["y1"] for ln in lines), default=0.0)
        for ln in lines:
            max_font = max(max_font, ln["max_size"])
            # Include standard 14% top/bottom bands PLUS topmost/bottommost text rows on wide-margin books
            # (e.g. 6x9 trim centered on US Letter/A4 where running headers sit at y0=0.14..0.20).
            in_band = (
                ln["y0"] <= 0.14
                or ln["y1"] >= 0.86
                or (min_y0 <= 0.25 and (ln["y0"] - min_y0) <= 0.015)
                or (max_y1 >= 0.75 and (max_y1 - ln["y1"]) <= 0.015)
            )
            if in_band:
                txt = ln["text"].strip()
                hf_txt = str(ln.get("hf_text") or txt).strip()
                if len(txt) <= 500 and len(hf_txt) <= 500:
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
                        # Support letterspaced running-header digits (e.g. "3 8   TITLE" or "TITLE   1 0 9")
                        if not matched_edge:
                            for m_ls in _LETTERSPACED_EDGE_NUM_RE.finditer(hf_txt):
                                raw_ls = (m_ls.group(1) or m_ls.group(2) or "").replace(" ", "")
                                if raw_ls.isdigit():
                                    val = int(raw_ls)
                                    if 1 <= val <= 9999:
                                        hf_nums.append(val)
                    # Also capture chapter-page labels like "2-1", "A-3"
                    for tok in re.findall(r"\b(?:[A-Z]|\d{1,2})-\d{1,3}\b", txt):
                        hf_labels.add(tok.lower())

        # Collect prominent lines in top 60% (excluding tiny running headers in top 9%).
        # Keep all larger-than-body headings (up to 16) and cap body-sized bold lines (up to 6)
        # so math/textbook pages full of "Theorem"/"Proof"/"Definition" markers stay compact and fast.
        large_prominent: list[dict[str, Any]] = []
        bold_prominent: list[dict[str, Any]] = []
        top_body: list[str] = []
        for ln in lines:
            if ln["y0"] > 0.60:
                continue
            eff_size = ln["size"]
            is_running_head = ln["y0"] < 0.09 and eff_size <= body_size * 1.10
            if is_running_head:
                continue
            if eff_size >= body_size * 1.12:
                if len(large_prominent) < 16:
                    large_prominent.append(ln)
            elif ln["bold"] and len(ln["text"]) <= 100:
                if len(bold_prominent) < 6:
                    bold_prominent.append(ln)
            elif len(top_body) < 12:
                top_body.append(ln["text"])

        top_prominent = sorted(large_prominent + bold_prominent, key=lambda it: (round(it["y0"], 4), round(it["x0"], 4)))

        # Merge consecutive prominent lines (handles multi-line chapter titles and "Chapter 2\nTitle")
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

        # Build compact preview lines (top 12 + bottom 3) for candidate snippets
        head_lines = [ln["text"] for ln in lines[:12]]
        tail_lines = [ln["text"] for ln in lines[-3:]] if len(lines) > 12 else []

        features.append(
            {
                "pdf_page": idx + 1,
                "hf_nums": sorted(set(hf_nums)),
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
