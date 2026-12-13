"""Public book-splitting CLI actions: `inspect_book`, `resolve_split`, and `split_book`."""

from __future__ import annotations

import json
import os
from collections import Counter
from pathlib import Path
from typing import Any

from image_ops import _parse_page_list, ensure_pymupdf
from output_paths import clean_dir_after_outputs
from path_guards import assert_safe_output_path, sanitize_output_filename, validate_clean_dir

from . import constants
from .alignment import (
    _align_entries_dp,
    _align_primary_entries_two_phase,
    _build_candidate_snippets,
    _build_offset_model,
)
from .bookmarks import (
    _choose_primary_level,
    _extract_primary_and_subs,
    _snap_off_by_one_bookmarks,
    _validate_embedded_toc,
)
from .confinement import (
    BOOK_SPLIT_DIR,
    _compact_items_for_stdout,
    _print_book_json,
    _write_plan_out_json,
    resolve_confined_book_split_root,
    resolve_confined_input_pdf,
    resolve_confined_spec_json,
    resolve_confined_work_plan_out,
)
from .constants import (
    DEFAULT_MAX_CHAPTER_PAGES,
    MAX_BOOKMARK_BYTES,
    MAX_BOOKMARK_ITEMS,
    MAX_PROBE_PAGES,
    MAX_SNIPPET_ENTRIES,
    MAX_SPLIT_PAGES,
    MAX_TOC_BYTES_OUT,
    MAX_TOC_PAGES_OUT,
    MIN_PAGES_FOR_RATIO_GUARD,
    SUSPICIOUS_CHAPTER_PAGES,
    SUSPICIOUS_CHAPTER_RATIO,
    _clean_bookmark_title,
    _decode_page_label,
    _slugify_segment,
)
from .features import (
    _detect_fallback_headings,
    _detect_scanned_pdf,
    _extract_book_page_features,
    _extract_page_label_hints,
)
from .planner import _build_split_plan, _validate_and_normalize_parts
from .printed_toc import (
    _check_toc_page_coverage,
    _detect_garbled_toc_adjacent_pages,
    _detect_printed_toc_pages,
    _extract_bounded_pages_text,
)

def inspect_book(
    pdf_path: str | Path,
    *,
    probe_pages: str = "",
    max_chapter_pages: int = DEFAULT_MAX_CHAPTER_PAGES,
    plan_out: str | Path = "",
    max_pages: int = MAX_SPLIT_PAGES,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Inspect a standard PDF book in `input/`: reject scans, read Tier 0 bookmarks or Tier 1 TOC text."""
    target_pdf = resolve_confined_input_pdf(pdf_path, repo_root=repo_root)
    plan_out_path = (
        resolve_confined_work_plan_out(plan_out, repo_root=repo_root)
        if str(plan_out or "").strip()
        else None
    )
    pymupdf = ensure_pymupdf()

    doc = pymupdf.open(str(target_pdf))
    try:
        if doc.needs_pass:
            raise RuntimeError(f"PDF is password-protected/encrypted and cannot be split: {target_pdf}")
        total_pages = len(doc)
        if total_pages == 0:
            raise ValueError(f"PDF has 0 pages: {target_pdf}")
        if max_pages > 0 and total_pages > max_pages:
            raise ValueError(
                f"PDF has {total_pages} pages, exceeding the book-splitter safety limit of {max_pages} pages."
            )

        is_scanned, scan_stats = _detect_scanned_pdf(doc)
        if is_scanned:
            raise ValueError(
                f"SCANNED_PDF: '{target_pdf.name}' appears to be a scanned/image-only PDF "
                f"(text detected on only {scan_stats['text_pages']}/{scan_stats['sampled']} sampled pages). "
                "Smart book splitting only supports standard PDFs with a text layer."
            )

        page_label_hints = _extract_page_label_hints(doc)

        # Explicit --probe-pages mode (allows Agent to fetch additional TOC text window cleanly)
        if probe_pages and probe_pages.strip():
            req_pages = _parse_page_list(probe_pages, total_pages)
            if len(req_pages) > MAX_PROBE_PAGES:
                req_pages = req_pages[:MAX_PROBE_PAGES]
                probe_capped = True
            else:
                probe_capped = False
            pages_text, truncated = _extract_bounded_pages_text(
                doc, req_pages, max_pages=MAX_PROBE_PAGES, max_bytes=MAX_TOC_BYTES_OUT
            )
            payload: dict[str, Any] = {
                "pdf": str(target_pdf),
                "book_stem": target_pdf.stem,
                "total_pages": total_pages,
                "mode": "probe_pages",
                "scan_check": scan_stats,
                "page_labels": page_label_hints,
                "toc_pages": [it["pdf_page"] for it in pages_text],
                "toc_pages_truncated": truncated or probe_capped,
                "toc_pages_text": pages_text,
            }
            _print_book_json("BOOK INSPECT", payload)
            return payload

        # Tier 0: Native PDF Bookmarks / Outlines
        raw_toc = doc.get_toc(simple=True) or []
        toc_ok, norm_toc, primary_lvl = _validate_embedded_toc(raw_toc, total_pages)
        if toc_ok:
            primaries, subs = _extract_primary_and_subs(norm_toc, primary_lvl)
            primaries = _snap_off_by_one_bookmarks(doc, primaries, subs, total_pages)
            # Emit compact primary-level bookmarks (plus parent Part level when primary_lvl > 1)
            # while still retaining `subs` internally for >100p chapter auto-subdivision.
            display_toc = [e for e in norm_toc if e["level"] <= primary_lvl]
            bounded_toc: list[dict[str, Any]] = []
            toc_bytes = 0
            toc_truncated = False
            for item in display_toc[:MAX_BOOKMARK_ITEMS]:
                b = len(json.dumps(item, ensure_ascii=False).encode("utf-8"))
                if toc_bytes + b > MAX_BOOKMARK_BYTES:
                    toc_truncated = True
                    break
                bounded_toc.append(item)
                toc_bytes += b
            if len(display_toc) > MAX_BOOKMARK_ITEMS:
                toc_truncated = True

            # Only run heading scan if any chapter exceeds max_chapter_pages without subsections
            need_heading_scan = False
            for i, ch in enumerate(primaries):
                s_p = ch["pdf_page"]
                e_p = (primaries[i + 1]["pdf_page"] - 1) if i + 1 < len(primaries) else total_pages
                if (e_p - s_p + 1) > max_chapter_pages:
                    has_subs = any(s_p < s["pdf_page"] <= e_p for s in subs)
                    if not has_subs:
                        need_heading_scan = True
                        break
            feats, body_sz = _extract_book_page_features(doc) if need_heading_scan else (None, 10.0)
            suggested_plan = _build_split_plan(
                total_pages,
                primaries,
                subs,
                max_chapter_pages=max_chapter_pages,
                features=feats,
                body_size=body_sz,
                page_label_hints=page_label_hints,
                doc=doc,
            )

            payload = {
                "pdf": str(target_pdf),
                "book_stem": target_pdf.stem,
                "total_pages": total_pages,
                "tier": "tier0_bookmarks",
                "confidence": "high",
                "needs_confirmation": False,
                "scan_check": scan_stats,
                "page_labels": page_label_hints,
                "recommended_split_level": primary_lvl,
                "total_bookmarks_in_pdf": len(raw_toc),
                "bookmarks_count": len(display_toc),
                "subsection_bookmarks_count": len(subs),
                "bookmarks_truncated": toc_truncated,
                "bookmarks": bounded_toc,
                "suggested_plan": suggested_plan,
                "suggested_plan_total_count": len(suggested_plan),
                "suggested_plan_truncated": False,
            }
            stdout_payload = dict(payload)
            if plan_out_path is not None and suggested_plan:
                _write_plan_out_json(plan_out_path, suggested_plan)
                payload["plan_out"] = str(plan_out_path)
                stdout_payload["plan_out"] = str(plan_out_path)
                compact_plan, plan_trunc = _compact_items_for_stdout(suggested_plan)
                if plan_trunc:
                    payload["suggested_plan_truncated"] = True
                    stdout_payload["suggested_plan_truncated"] = True
                    stdout_payload["suggested_plan"] = compact_plan
            print(
                f"Inspected book (Tier 0 bookmarks) -> {target_pdf.name} "
                f"({total_pages} pages, {len(suggested_plan)} planned parts)"
            )
            _print_book_json("BOOK INSPECT", stdout_payload)
            return payload

        # Tier 1: Auto-locate printed Table of Contents in first 60 pages
        detected_toc_pages = _detect_printed_toc_pages(doc)
        if detected_toc_pages:
            garbled_adj = _detect_garbled_toc_adjacent_pages(doc, detected_toc_pages)
            toc_cov_warn = _check_toc_page_coverage(doc, detected_toc_pages, total_pages)
            pages_text, truncated = _extract_bounded_pages_text(
                doc, detected_toc_pages, max_pages=MAX_TOC_PAGES_OUT, max_bytes=MAX_TOC_BYTES_OUT
            )
            payload = {
                "pdf": str(target_pdf),
                "book_stem": target_pdf.stem,
                "total_pages": total_pages,
                "tier": "tier1_printed_toc",
                "scan_check": scan_stats,
                "page_labels": page_label_hints,
                "toc_pages": [it["pdf_page"] for it in pages_text],
                "toc_pages_truncated": truncated,
                "toc_pages_text": pages_text,
            }
            if garbled_adj:
                payload["garbled_toc_adjacent_pages"] = garbled_adj
            if toc_cov_warn is not None:
                payload["toc_coverage_warning"] = toc_cov_warn
            print(
                f"Inspected book (Tier 1 printed TOC) -> {target_pdf.name} "
                f"({total_pages} pages, TOC pages {payload['toc_pages'][0]}-{payload['toc_pages'][-1]})"
            )
            _print_book_json("BOOK INSPECT", payload)
            return payload

        # Tier 2 Fallback: No bookmarks and no clear printed TOC detected in front 60 pages
        fallback_probe = list(range(1, min(15, total_pages) + 1))
        pages_text, truncated = _extract_bounded_pages_text(
            doc, fallback_probe, max_pages=15, max_bytes=MAX_TOC_BYTES_OUT
        )
        feats, body_sz = _extract_book_page_features(doc)
        headings = _detect_fallback_headings(feats, body_sz, exclude_pages=set())
        payload = {
            "pdf": str(target_pdf),
            "book_stem": target_pdf.stem,
            "total_pages": total_pages,
            "tier": "tier2_no_toc_detected",
            "needs_confirmation": True,
            "scan_check": scan_stats,
            "page_labels": page_label_hints,
            "toc_pages": [it["pdf_page"] for it in pages_text],
            "toc_pages_truncated": truncated,
            "toc_pages_text": pages_text,
            "detected_headings": headings,
        }
        print(
            f"Inspected book (Tier 2 fallback) -> {target_pdf.name} "
            f"({total_pages} pages, {len(headings)} candidate headings detected)"
        )
        _print_book_json("BOOK INSPECT", payload)
        return payload
    finally:
        doc.close()


def _resolve_entries_on_doc(
    doc: Any,
    entries: list[dict[str, Any]],
    *,
    toc_pages_hint: list[int] | None = None,
    max_chapter_pages: int = DEFAULT_MAX_CHAPTER_PAGES,
) -> dict[str, Any]:
    """Core Tier 1 resolution pipeline shared by `resolve_split` and dev evaluation."""
    total_pages = len(doc)
    page_label_hints = _extract_page_label_hints(doc)
    doc_labels: dict[str, int] = {}
    if page_label_hints.get("has_page_labels"):
        for idx in range(total_pages):
            try:
                lbl = _decode_page_label(doc[idx].get_label() or "").lower()
            except Exception:
                lbl = ""
            if lbl and lbl not in doc_labels:
                doc_labels[lbl] = idx + 1

    toc_pages_set = set(toc_pages_hint) if toc_pages_hint else set(_detect_printed_toc_pages(doc))
    features, body_size = _extract_book_page_features(doc)
    offset_model = _build_offset_model(features, page_label_hints, toc_pages_set)

    primary_lvl = _choose_primary_level(entries, total_pages=total_pages)
    raw_primaries, _ = _extract_primary_and_subs(entries, primary_lvl)
    # Skip unnumbered Part dividers in DP alignment so they never produce false low-confidence hits
    primary_entries = [
        e
        for e in raw_primaries
        if not (e.get("is_part_divider") and e.get("printed_page") in (None, ""))
    ]
    if not primary_entries:
        primary_entries = entries
        primary_lvl = min(e["level"] for e in entries)

    # Avoid matching printed TOC pages themselves as body chapter starts; align leading front-matter
    # entries in a dedicated second phase scoped strictly before the first resolved body chapter.
    min_body_p = (max(toc_pages_set) + 1) if toc_pages_set and max(toc_pages_set) < total_pages else 1

    resolved_primaries = _align_primary_entries_two_phase(
        primary_entries,
        features,
        body_size,
        offset_model,
        toc_pages_set,
        doc_labels,
        min_body_page=min_body_p,
        max_page=total_pages,
    )

    # Preserve `is_part_divider`, inherited `role`, and any caller-attached `_gt_*` tracking metadata cleanly
    for orig_e, res_e in zip(primary_entries, resolved_primaries):
        if orig_e.get("is_part_divider"):
            res_e["is_part_divider"] = True
        if orig_e.get("role"):
            res_e["role"] = orig_e["role"]
        for k, v in orig_e.items():
            if k.startswith("_gt_"):
                res_e[k] = v

    # Resolve level-2 subsections scoped strictly within their parent chapter boundaries
    sub_entries = [e for e in entries if e["level"] == primary_lvl + 1]
    resolved_subs: list[dict[str, Any]] = []
    if sub_entries:
        # Partition sub_entries by their position in the original `entries` list
        parent_idx = -1
        subs_by_parent: dict[int, list[dict[str, Any]]] = {}
        for e in entries:
            if e["level"] == primary_lvl:
                parent_idx += 1
            elif e["level"] == primary_lvl + 1 and parent_idx >= 0:
                subs_by_parent.setdefault(parent_idx, []).append(e)

        # Map primary_lvl ordinal to resolved_primaries index (skipping non-primary_lvl entries)
        primary_lvl_indices = [
            idx for idx, orig_e in enumerate(primary_entries) if orig_e["level"] == primary_lvl
        ]
        for p_ord, group_subs in subs_by_parent.items():
            if p_ord >= len(primary_lvl_indices):
                continue
            r_idx = primary_lvl_indices[p_ord]
            ch_start = int(resolved_primaries[r_idx]["pdf_page"])
            ch_end = (
                int(resolved_primaries[r_idx + 1]["pdf_page"]) - 1
                if r_idx + 1 < len(resolved_primaries)
                else total_pages
            )
            if (ch_end - ch_start + 1) <= max_chapter_pages:
                continue
            sub_res = _align_entries_dp(
                group_subs,
                features,
                body_size,
                offset_model,
                toc_pages_set,
                doc_labels,
                min_page=ch_start + 1,
                max_page=ch_end,
            )
            resolved_subs.extend(sub_res)

    suggested_plan = _build_split_plan(
        total_pages,
        resolved_primaries,
        resolved_subs,
        max_chapter_pages=max_chapter_pages,
        features=features,
        body_size=body_size,
        page_label_hints=page_label_hints,
        doc=doc,
    )

    # Detect abnormally oversized chapters or leading front-matter gaps (>35% of book on >=60p books,
    # OR >200 pages) so the Agent is triggered to visually inspect the printed TOC pages and verify no
    # chapters were missed or truncated before splitting.
    suspicious_long_chapters: list[dict[str, Any]] = []
    non_div_primaries = [r for r in resolved_primaries if not r.get("is_part_divider")]
    if non_div_primaries and total_pages > 0:
        first_ch_p = int(non_div_primaries[0]["pdf_page"])
        lead_gap = first_ch_p - 1
        if lead_gap > SUSPICIOUS_CHAPTER_PAGES or (
            total_pages >= MIN_PAGES_FOR_RATIO_GUARD
            and (lead_gap / float(total_pages)) > SUSPICIOUS_CHAPTER_RATIO
        ):
            suspicious_long_chapters.append(
                {
                    "title": "Front Matter (leading gap before first entry)",
                    "start_page": 1,
                    "end_page": first_ch_p - 1,
                    "pages": lead_gap,
                    "book_ratio": round(lead_gap / float(total_pages), 3),
                    "reason": "leading_front_matter_gap",
                }
            )
        for idx_p, ch_r in enumerate(non_div_primaries):
            s_p = int(ch_r["pdf_page"])
            e_p = (
                int(non_div_primaries[idx_p + 1]["pdf_page"]) - 1
                if idx_p + 1 < len(non_div_primaries)
                else total_pages
            )
            span_p = max(0, e_p - s_p + 1)
            if span_p > SUSPICIOUS_CHAPTER_PAGES or (
                total_pages >= MIN_PAGES_FOR_RATIO_GUARD
                and (span_p / float(total_pages)) > SUSPICIOUS_CHAPTER_RATIO
            ):
                suspicious_long_chapters.append(
                    {
                        "title": str(ch_r.get("title") or ch_r.get("label") or f"Entry {idx_p + 1}"),
                        "start_page": s_p,
                        "end_page": e_p,
                        "pages": span_p,
                        "book_ratio": round(span_p / float(total_pages), 3),
                        "reason": "trailing_last_chapter" if idx_p == len(non_div_primaries) - 1 else "oversized_chapter",
                    }
                )

    needs_toc_visual_check = bool(suspicious_long_chapters)
    conf_counts = Counter(r["confidence"] for r in resolved_primaries)
    low_count = conf_counts.get("low", 0)
    med_count = conf_counts.get("medium", 0)
    too_many_low = (low_count > MAX_SNIPPET_ENTRIES) or (
        len(resolved_primaries) > 0 and (low_count / float(len(resolved_primaries))) > 0.50
    )
    needs_confirmation = (
        low_count > 0
        or needs_toc_visual_check
        or (len(resolved_primaries) > 0 and ((low_count + med_count) / float(len(resolved_primaries))) > 0.40)
    )
    return {
        "primary_level": primary_lvl,
        "body_size": body_size,
        "features": features,
        "toc_pages_set": toc_pages_set,
        "offset_model": offset_model,
        "resolved_primaries": resolved_primaries,
        "suggested_plan": suggested_plan,
        "suspicious_long_chapters": suspicious_long_chapters,
        "needs_toc_visual_check": needs_toc_visual_check,
        "conf_counts": conf_counts,
        "low_count": low_count,
        "med_count": med_count,
        "too_many_low": too_many_low,
        "needs_confirmation": needs_confirmation,
    }


def resolve_split(
    pdf_path: str | Path,
    spec_json: str | Path,
    *,
    max_chapter_pages: int = DEFAULT_MAX_CHAPTER_PAGES,
    plan_out: str | Path = "",
    max_pages: int = MAX_SPLIT_PAGES,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Resolve AI-parsed TOC entries (`[{label, title, printed_page, level}]`) to real PDF pages."""
    target_pdf = resolve_confined_input_pdf(pdf_path, repo_root=repo_root)
    spec_path = resolve_confined_spec_json(spec_json, repo_root=repo_root)
    plan_out_path = (
        resolve_confined_work_plan_out(plan_out, repo_root=repo_root)
        if str(plan_out or "").strip()
        else None
    )

    raw_spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    if isinstance(raw_spec, list):
        raw_entries = raw_spec
        toc_pages_hint: list[int] = []
    elif isinstance(raw_spec, dict):
        raw_entries = raw_spec.get("entries") or raw_spec.get("chapters") or []
        toc_pages_hint = [int(p) for p in raw_spec.get("toc_pages", []) if str(p).isdigit()]
    else:
        raise ValueError("ResolveSplit spec JSON must be a list of entries or an object with 'entries'.")

    if not raw_entries:
        raise ValueError("ResolveSplit spec JSON contains no TOC entries.")
    if len(raw_entries) > constants.MAX_RESOLVE_ENTRIES:
        raise ValueError(
            f"ResolveSplit spec JSON has {len(raw_entries)} entries, exceeding safety limit of "
            f"{constants.MAX_RESOLVE_ENTRIES}."
        )

    entries: list[dict[str, Any]] = []
    for item in raw_entries:
        if not isinstance(item, dict):
            continue
        title = _clean_bookmark_title(item.get("title") or "", max_chars=constants.MAX_BOOKMARK_TITLE_CHARS)
        label = _clean_bookmark_title(item.get("label") or "", max_chars=constants.MAX_BOOKMARK_TITLE_CHARS)
        if not title and not label:
            continue
        entries.append(
            {
                "label": label,
                "title": title,
                "printed_page": item.get("printed_page"),
                "level": max(1, int(item.get("level", 1))),
            }
        )
    if not entries:
        raise ValueError("No valid TOC entries found in spec JSON.")

    pymupdf = ensure_pymupdf()
    doc = pymupdf.open(str(target_pdf))
    try:
        if doc.needs_pass:
            raise RuntimeError(f"PDF is password-protected/encrypted and cannot be split: {target_pdf}")
        total_pages = len(doc)
        if max_pages > 0 and total_pages > max_pages:
            raise ValueError(
                f"PDF has {total_pages} pages, exceeding the book-splitter safety limit of {max_pages} pages."
            )
        is_scanned, scan_stats = _detect_scanned_pdf(doc)
        if is_scanned:
            raise ValueError(
                f"SCANNED_PDF: '{target_pdf.name}' appears to be a scanned/image-only PDF "
                f"({scan_stats['text_pages']}/{scan_stats['sampled']} text pages)."
            )

        res = _resolve_entries_on_doc(
            doc,
            entries,
            toc_pages_hint=toc_pages_hint,
            max_chapter_pages=max_chapter_pages,
        )
        body_size = res["body_size"]
        features = res["features"]
        toc_pages_set = res["toc_pages_set"]
        offset_model = res["offset_model"]
        resolved_primaries = res["resolved_primaries"]
        suggested_plan = res["suggested_plan"]
        suspicious_long_chapters = res["suspicious_long_chapters"]
        needs_toc_visual_check = res["needs_toc_visual_check"]
        conf_counts = res["conf_counts"]
        low_count = res["low_count"]
        med_count = res["med_count"]
        too_many_low = res["too_many_low"]
        needs_confirmation = res["needs_confirmation"]

        snippets: list[dict[str, Any]] = []
        snippets_truncated = False
        if (low_count > 0 or med_count > 0) and not too_many_low:
            snippets, snippets_truncated = _build_candidate_snippets(
                resolved_primaries, features, body_size, toc_pages_set
            )

        payload: dict[str, Any] = {
            "pdf": str(target_pdf),
            "book_stem": target_pdf.stem,
            "total_pages": total_pages,
            "body_font_pt": body_size,
            "offset_model": {
                "global_offset": offset_model["global_offset"],
                "supported_anchor_count": offset_model["supported_anchor_count"],
                "offset_clusters": offset_model["offset_clusters"],
            },
            "confidence_summary": {
                "high": conf_counts.get("high", 0),
                "medium": med_count,
                "low": low_count,
            },
            "needs_confirmation": needs_confirmation,
            "needs_toc_visual_check": needs_toc_visual_check,
            "too_many_uncertain": too_many_low,
            "suspicious_long_chapters": suspicious_long_chapters,
            "resolved_entries": resolved_primaries,
            "resolved_entries_total_count": len(resolved_primaries),
            "resolved_entries_truncated": False,
            "suggested_plan": suggested_plan,
            "suggested_plan_total_count": len(suggested_plan),
            "suggested_plan_truncated": False,
            "verification_snippets": snippets,
            "snippets_truncated": snippets_truncated,
        }
        stdout_payload = dict(payload)
        if plan_out_path is not None and suggested_plan:
            _write_plan_out_json(plan_out_path, suggested_plan)
            payload["plan_out"] = str(plan_out_path)
            stdout_payload["plan_out"] = str(plan_out_path)
            compact_plan, plan_trunc = _compact_items_for_stdout(suggested_plan)
            if plan_trunc:
                payload["suggested_plan_truncated"] = True
                stdout_payload["suggested_plan_truncated"] = True
                stdout_payload["suggested_plan"] = compact_plan
            compact_res, res_trunc = _compact_items_for_stdout(resolved_primaries)
            if res_trunc:
                payload["resolved_entries_truncated"] = True
                stdout_payload["resolved_entries_truncated"] = True
                stdout_payload["resolved_entries"] = compact_res
        print(
            f"Resolved split boundaries -> {target_pdf.name} "
            f"(high={conf_counts.get('high', 0)}, medium={med_count}, low={low_count}, "
            f"planned_parts={len(suggested_plan)})"
        )
        _print_book_json("BOOK RESOLVE", stdout_payload)
        return payload
    finally:
        doc.close()


def _choose_unique_book_subdir(out_root: Path, book_stem: str) -> tuple[Path, bool]:
    """Create a sanitized, collision-free subdirectory `<out_root>/<book_stem>` (auto-numbered `_2`, `_3`...)."""
    sanitized_leaf, _ = sanitize_output_filename(out_root / f"{book_stem}.pdf")
    clean_stem = sanitized_leaf.stem or "book"
    base_dir = out_root / clean_stem
    if not os.path.lexists(base_dir):
        dest = assert_safe_output_path(base_dir, label="--out-dir", is_directory=True)
        assert dest is not None
        return dest, False

    for idx in range(2, constants.MAX_SUBDIR_COLLISIONS + 1):
        cand = out_root / f"{clean_stem}_{idx}"
        if not os.path.lexists(cand):
            dest = assert_safe_output_path(cand, label="--out-dir", is_directory=True)
            assert dest is not None
            return dest, True
    raise RuntimeError(
        f"Too many output directory collisions under '{out_root}' for '{clean_stem}' (>{constants.MAX_SUBDIR_COLLISIONS})."
    )


def _preclean_source_toc(raw_toc: list[list[Any]], total_pages: int) -> list[tuple[int, str, int]]:
    """Pre-clean source bookmarks once before splitting (enforces density cap and title sanitization)."""
    if not raw_toc or total_pages <= 0:
        return []
    max_raw = min(
        constants.MAX_RAW_TOC_ABS,
        max(constants.MAX_RAW_TOC_FLOOR, int(total_pages) * constants.MAX_RAW_TOC_PER_PAGE),
    )
    if len(raw_toc) > max_raw:
        return []
    prune_deep = len(raw_toc) > constants.RAW_TOC_PRUNE_THRESHOLD
    cleaned: list[tuple[int, str, int]] = []
    for item in raw_toc:
        if len(item) < 3:
            continue
        lvl = max(1, int(item[0]))
        if prune_deep and lvl > 3:
            continue
        pg = int(item[2])
        if pg < 1 or pg > total_pages:
            continue
        title = _clean_bookmark_title(item[1], max_chars=constants.MAX_BOOKMARK_TITLE_CHARS)
        if title:
            cleaned.append((lvl, title, pg))
    return cleaned


def _filter_subdoc_toc(
    src_toc: list[Any],
    start_page: int,
    end_page: int,
    *,
    precleaned: bool = False,
) -> list[list[Any]]:
    """Filter and rebase native bookmarks that fall inside `[start_page, end_page]`."""
    out: list[list[Any]] = []
    min_lvl = None
    for item in src_toc:
        if len(item) < 3:
            continue
        if precleaned:
            lvl, title, pg = int(item[0]), str(item[1]), int(item[2])
        else:
            lvl = int(item[0])
            title = _clean_bookmark_title(item[1], max_chars=constants.MAX_BOOKMARK_TITLE_CHARS)
            pg = int(item[2])
        if not title:
            continue
        if start_page <= pg <= end_page:
            if min_lvl is None or lvl < min_lvl:
                min_lvl = lvl
            out.append([lvl, title, pg - start_page + 1])
    if not out or min_lvl is None:
        return []
    # Normalize minimum level to 1 (PyMuPDF requires TOC hierarchy to start at level 1)
    shift = min_lvl - 1
    normalized: list[list[Any]] = []
    prev_lvl = 0
    for lvl, title, pg in out:
        adj = max(1, lvl - shift)
        if prev_lvl == 0:
            adj = 1
        elif adj > prev_lvl + 1:
            adj = prev_lvl + 1
        normalized.append([adj, title, pg])
        prev_lvl = adj
    return normalized


def split_book(
    pdf_path: str | Path,
    spec_json: str | Path,
    *,
    out_dir: str | Path = BOOK_SPLIT_DIR,
    max_chapter_pages: int = DEFAULT_MAX_CHAPTER_PAGES,
    clean_dir: str = "",
    max_pages: int = MAX_SPLIT_PAGES,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Execute lossless PDF splitting into `<BOOK_SPLIT_DIR>/<book_stem>/` with 100% page conservation."""
    target_pdf = resolve_confined_input_pdf(pdf_path, repo_root=repo_root)
    spec_path = resolve_confined_spec_json(spec_json, repo_root=repo_root)
    out_root = resolve_confined_book_split_root(out_dir, repo_root=repo_root, create=True)

    # Validate --clean-dir upfront before writing any files
    if clean_dir and clean_dir.strip():
        validate_clean_dir(clean_dir, protected_paths=[out_root], repo_root=repo_root)

    raw_spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    if isinstance(raw_spec, list):
        raw_parts = raw_spec
    elif isinstance(raw_spec, dict):
        raw_parts = raw_spec.get("parts") or raw_spec.get("suggested_plan") or []
    else:
        raise ValueError("SplitBook spec JSON must be a list of parts or an object with 'parts'.")

    pymupdf = ensure_pymupdf()
    doc = pymupdf.open(str(target_pdf))
    try:
        if doc.needs_pass:
            raise RuntimeError(f"PDF is password-protected/encrypted and cannot be split: {target_pdf}")
        total_pages = len(doc)
        if max_pages > 0 and total_pages > max_pages:
            raise ValueError(
                f"PDF has {total_pages} pages, exceeding the book-splitter safety limit of {max_pages} pages."
            )

        # Check if any part needs heading scan for >max_chapter_pages auto-subdivision
        need_feats = any(
            isinstance(p, dict)
            and "start_page" in p
            and "end_page" in p
            and not p.get("allow_over_limit", False)
            and max_chapter_pages > 0
            and (int(p["end_page"]) - int(p["start_page"]) + 1) > max_chapter_pages
            and not p.get("subsections")
            for p in raw_parts
        )
        feats, body_sz = _extract_book_page_features(doc) if need_feats else (None, 10.0)
        parts = _validate_and_normalize_parts(
            raw_parts,
            total_pages,
            max_chapter_pages=max_chapter_pages,
            features=feats,
            body_size=body_sz,
            doc=doc,
        )

        # Final 100% conservation assertion after any auto-subdivision
        covered = sum(p["pages"] for p in parts)
        if covered != total_pages:
            raise ValueError(f"Internal page conservation error: covered {covered} != {total_pages}.")

        book_dir, collided = _choose_unique_book_subdir(out_root, target_pdf.stem)
        if collided:
            print(f"Output collision avoided; auto-numbered -> {book_dir}")
        book_dir.mkdir(parents=True, exist_ok=True)

        src_toc = _preclean_source_toc(doc.get_toc(simple=True) or [], total_pages)
        pg_width = max(3, len(str(total_pages)))
        written_files: list[dict[str, Any]] = []
        used_names: set[str] = set()

        for part in parts:
            s_p = int(part["start_page"])
            e_p = int(part["end_page"])
            raw_stem = _slugify_segment(part["name"], max_len=64)
            base_fname = f"{raw_stem}_p{s_p:0{pg_width}d}-{e_p:0{pg_width}d}.pdf"
            cand_path, _ = sanitize_output_filename(book_dir / base_fname)
            fname = cand_path.name
            dedup_i = 2
            while fname.lower() in used_names:
                fname = f"{cand_path.stem}_{dedup_i}.pdf"
                dedup_i += 1
            used_names.add(fname.lower())
            out_file = assert_safe_output_path(book_dir / fname, label="SplitPartPdf", is_directory=False)
            assert out_file is not None

            sub_doc = pymupdf.open()
            try:
                sub_doc.insert_pdf(doc, from_page=s_p - 1, to_page=e_p - 1, links=True, annots=True)
                sub_toc = _filter_subdoc_toc(src_toc, s_p, e_p, precleaned=True)
                if sub_toc:
                    try:
                        sub_doc.set_toc(sub_toc)
                    except Exception:
                        pass
                sub_doc.save(str(out_file), garbage=3, deflate=True)
            finally:
                sub_doc.close()

            written_files.append(
                {
                    "file": fname,
                    "path": str(out_file),
                    "title": part["title"],
                    "start_page": s_p,
                    "end_page": e_p,
                    "pages": part["pages"],
                    "bytes": out_file.stat().st_size,
                }
            )
    finally:
        doc.close()

    print(
        f"[SPLIT QA PASS] Parts: {len(written_files)} | "
        f"Total pages: {total_pages}/{total_pages} (100% covered, 0 gaps, 0 overlaps)"
    )
    print(f"Split book into -> {book_dir} ({len(written_files)} files, {total_pages} pages)")
    if len(written_files) <= constants.MAX_SPLIT_STDOUT_FILES:
        for wf in written_files:
            print(f"  - {wf['file']} (p.{wf['start_page']}-{wf['end_page']}, {wf['pages']} pages)")
    else:
        head_n = min(40, max(1, (constants.MAX_SPLIT_STDOUT_FILES * 2) // 3))
        tail_n = min(20, max(0, constants.MAX_SPLIT_STDOUT_FILES - head_n))
        for wf in written_files[:head_n]:
            print(f"  - {wf['file']} (p.{wf['start_page']}-{wf['end_page']}, {wf['pages']} pages)")
        omitted = len(written_files) - head_n - tail_n
        if omitted > 0:
            print(f"  ... ({omitted} more files written in {book_dir}) ...")
        if tail_n > 0:
            for wf in written_files[-tail_n:]:
                print(f"  - {wf['file']} (p.{wf['start_page']}-{wf['end_page']}, {wf['pages']} pages)")

    if clean_dir and clean_dir.strip():
        clean_dir_after_outputs(clean_dir, protected_paths=[book_dir], repo_root=repo_root)

    return {
        "out_dir": str(book_dir),
        "total_pages": total_pages,
        "parts": written_files,
    }
