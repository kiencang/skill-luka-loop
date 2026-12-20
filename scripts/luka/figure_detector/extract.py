"""Phase 6 — render detected figures to PNG and build manifest entries (`extract_images()`)."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from pathlib import Path

from image_ops import (
    MAX_EXTRACTED_FIGURES,
    MAX_PDF_PAGES,
    MAX_RENDER_DIM,
    MAX_RENDER_PIXELS,
    compute_safe_render_zoom,
)
from manifest import emit_compacted_manifest_stdout
from path_guards import assert_local_no_unc_path, is_reparse_point, resolve_safe_out_directory

from .caption_match import (
    _is_table_row_pair,
    _row_aligned_text_indices,
)
from .geometry import (
    _horiz_overlap,
    _rect_gap,
)
from .model import (
    DEFAULT_CONFIG,
    RENDER_PAD,
    CandidateBox,
    PageContext,
    TextBlock,
    _ensure_pymupdf,
    heavy_page_content_bytes,
    heavy_page_warning,
    pymupdf,
)
from .merge import (
    reading_order,
)
from .pipeline import (
    _run_page_pipeline,
    unrotated_page,
)
from .running_heads import EdgeLine, find_running_heads, page_edge_lines
from .text import (
    _clean_text,
)


def _extract_context_snippet(rect: pymupdf.Rect, text_blocks: list[TextBlock]) -> str | None:
    """Find concise nearby row or paragraph text when a figure has no explicit caption."""
    row_indices = _row_aligned_text_indices(rect, text_blocks, max_gap_x=120.0)
    if row_indices:
        joined = " | ".join(_clean_text(text_blocks[i].text) for i in row_indices)
        return joined[:220]

    best_tb: TextBlock | None = None
    best_gap = float("inf")
    for tb in text_blocks:
        gap = _rect_gap(rect, tb.rect)
        if gap < best_gap and gap <= 65.0 and tb.word_count >= 2:
            best_gap = gap
            best_tb = tb
    if best_tb is not None:
        return _clean_text(best_tb.text)[:220]
    return None


def _detect_table_placement(
    candidates: list[CandidateBox],
    idx: int,
    ctx: PageContext,
    table_bboxes: list[pymupdf.Rect],
) -> str:
    """Classify uncaptioned candidate as 'table_cell' or standalone 'figure'."""
    cand = candidates[idx]
    if cand.caption_idx is not None:
        return "figure"

    bb = cand.rect
    bb_area = max(1.0, bb.get_area())
    if any((bb & tb_rect).get_area() >= 0.65 * bb_area for tb_rect in table_bboxes):
        return "table_cell"

    row_indices = _row_aligned_text_indices(bb, ctx.text_blocks, max_gap_x=120.0)
    if len(row_indices) >= 2:
        return "table_cell"
    if len(row_indices) == 1 and ctx.text_blocks[row_indices[0]].word_count <= 25:
        if any(i != idx and _is_table_row_pair(bb, other.rect, ctx.text_blocks) for i, other in enumerate(candidates)):
            return "table_cell"
        row_span = bb | ctx.text_blocks[row_indices[0]].rect
        for tb in ctx.tab_captions:
            if 0.0 <= bb.y0 - tb.rect.y1 <= 55.0 and _horiz_overlap(tb.rect, row_span) >= 40.0:
                return "table_cell"

    return "figure"


def _normalize_box(bb: pymupdf.Rect, page_rect: pymupdf.Rect) -> list[float]:
    """Normalize `bb` onto [0.0, 1.0] relative to `page_rect` (handles CropBox offsets)."""
    pw = max(1.0, float(page_rect.width))
    ph = max(1.0, float(page_rect.height))

    def _norm(val: float, origin: float, span: float) -> float:
        return round(max(0.0, min(1.0, (val - origin) / span)), 3)

    return [
        _norm(bb.x0, page_rect.x0, pw),
        _norm(bb.y0, page_rect.y0, ph),
        _norm(bb.x1, page_rect.x0, pw),
        _norm(bb.y1, page_rect.y0, ph),
    ]


def _discard_partial_extracted(saved: list[Path], out_dir: Path, created_out_dir: bool) -> None:
    """Remove partial PNGs (and a newly created empty `out_dir`) when extraction aborts on a safety cap."""
    for p in saved:
        try:
            if os.path.lexists(p) and not is_reparse_point(p) and os.path.isfile(p):
                os.remove(p)
        except OSError:
            pass
    if created_out_dir:
        try:
            out_dir.rmdir()
        except OSError:
            pass



# ------------------------------------------------------------------------------
# Multiprocessing helpers (chunk-affine persistent workers for Compat backend)
# ------------------------------------------------------------------------------

_MP_DOC = None
_MP_BATCH_PAGES = 4


def _is_compat_backend() -> bool:
    mod_name = str(getattr(pymupdf, "__name__", ""))
    mod_file = str(getattr(pymupdf, "__file__", ""))
    return mod_name.endswith("_pymupdf_compat") or mod_file.endswith("_pymupdf_compat.py")


def _resolve_worker_count(total_pages: int, workers: int, use_compat: bool) -> int:
    if workers < 0:
        raise ValueError(f"workers must be >= 0 (got {workers})")
    eff = workers
    if eff == 0:
        env_w = os.environ.get("LUKA_WORKERS", "").strip()
        if env_w.isdigit():
            eff = int(env_w)
    if eff == 0:
        cpus = os.cpu_count() or 1
        if use_compat and total_pages >= 16 and cpus >= 2:
            eff = min(4, cpus, max(1, total_pages // 8))
        else:
            eff = 1
    return max(1, min(eff, total_pages))


def _mp_init_worker(pdf_path_str: str, use_compat: bool, luka_root: str) -> None:
    global _MP_DOC
    sys.dont_write_bytecode = True
    if luka_root and luka_root not in sys.path:
        sys.path.insert(0, luka_root)
    if use_compat:
        import _pymupdf_compat as compat_mod
        sys.modules["pymupdf"] = compat_mod
        sys.modules["fitz"] = compat_mod
        # Rebind module-level pymupdf references inside figure_detector if already imported
        for mname in list(sys.modules):
            if mname == "figure_detector" or mname.startswith("figure_detector."):
                mod = sys.modules.get(mname)
                if mod is not None and hasattr(mod, "pymupdf"):
                    setattr(mod, "pymupdf", compat_mod)
    import pymupdf as active_fitz
    _MP_DOC = active_fitz.open(pdf_path_str)


def _mp_close_worker() -> None:
    global _MP_DOC
    if _MP_DOC is not None:
        try:
            _MP_DOC.close()
        except Exception:
            pass
        _MP_DOC = None
_MP_BATCH_PAGES = 4


def _mp_edge_lines(page_indices: list[int]) -> list[list[tuple[str, str, str, tuple[float, float, float, float]]]]:
    out: list[list[tuple[str, str, str, tuple[float, float, float, float]]]] = []
    for idx in page_indices:
        page = _MP_DOC[idx]
        with unrotated_page(page):
            els = page_edge_lines(page)
        out.append([
            (el.side, el.key, el.text, (float(el.rect.x0), float(el.rect.y0), float(el.rect.x1), float(el.rect.y1)))
            for el in els
        ])
    return out


def _mp_extract_chunk(
    page_indices: list[int],
    heads_chunk: list[list[tuple[float, float, float, float]]],
    out_dir_str: str,
    dpi: int,
    write_meta: bool,
    max_figures: int = 0,
) -> tuple[list[tuple[int, bool, bool, list[str], list[dict], list[str]]], int | None]:
    import pymupdf as active_fitz
    out_dir = Path(out_dir_str)
    results: list[tuple[int, bool, bool, list[str], list[dict], list[str]]] = []
    rendered_in_batch = 0
    hit_cap_pno: int | None = None
    for idx, head_tuples in zip(page_indices, heads_chunk):
        pno = idx + 1
        page = _MP_DOC[idx]
        heavy = heavy_page_content_bytes(page)
        if heavy:
            # (pno, is_scanned, needs_manual_crop, saved_names, page_manifest, warnings)
            results.append((pno, False, True, [], [], [heavy_page_warning(pno, heavy)]))
            continue
        rheads = [active_fitz.Rect(*t) for t in head_tuples]
        with unrotated_page(page) as to_display:
            ctx, candidates, is_scanned = _run_page_pipeline(page, running_heads=rheads)
            table_bboxes: list[active_fitz.Rect] = []
            if write_meta and any(c.caption_idx is None for c in candidates):
                table_bboxes = [t.rect for t in ctx.get_page_tables()]
            found: list[tuple[CandidateBox, active_fitz.Rect, dict | None]] = []
            for idx0, cand in enumerate(candidates):
                meta = None
                if write_meta:
                    cap_text = (
                        _clean_text(ctx.fig_captions[cand.caption_idx].text)
                        if cand.caption_idx is not None
                        else None
                    )
                    meta = {
                        "caption": cap_text,
                        "context": None if cap_text is not None else _extract_context_snippet(cand.rect, ctx.text_blocks),
                        "placement": _detect_table_placement(candidates, idx0, ctx, table_bboxes),
                    }
                found.append((cand, cand.rect * to_display, meta))
        warnings: list[str] = []
        if ctx.timed_out:
            warnings.append(
                f"WARNING: Page {pno} exceeded {DEFAULT_CONFIG.max_page_seconds:g}s detection budget; "
                f"skipped remaining heavy passes and kept {len(found)} figure(s) found so far."
            )
        page_rect = page.rect
        if page.rotation % 360:
            found = [found[i] for i in reading_order([bb for _, bb, _ in found])]
        saved_names: list[str] = []
        page_manifest: list[dict] = []
        for idx0, (cand, bb, meta) in enumerate(found):
            fidx = idx0 + 1
            clip = active_fitz.Rect(bb.x0 - RENDER_PAD, bb.y0 - RENDER_PAD, bb.x1 + RENDER_PAD, bb.y1 + RENDER_PAD) & page_rect
            if clip.is_empty:
                continue
            if max_figures > 0 and rendered_in_batch >= max_figures:
                hit_cap_pno = pno
                break
            out_name = f"fig_p{pno}_{fidx}.png"
            out_path = out_dir / out_name
            desired_zoom = dpi / 72.0
            safe_zoom, was_clamped = compute_safe_render_zoom(clip.width, clip.height, desired_zoom)
            if was_clamped:
                warnings.append(
                    f"WARNING: Clamped {out_name} render DPI ({dpi} -> {int(round(safe_zoom * 72.0))}) "
                    f"to stay within {MAX_RENDER_DIM}px / {MAX_RENDER_PIXELS:,}px safety limit."
                )
            pix = page.get_pixmap(clip=clip, matrix=active_fitz.Matrix(safe_zoom, safe_zoom))
            pix.save(out_path)
            saved_names.append(out_name)
            rendered_in_batch += 1
            if meta is not None:
                page_manifest.append(
                    {
                        "file": out_name,
                        "page": pno,
                        "source": cand.source,
                        "drawings": cand.drawings,
                        "placement": meta["placement"],
                        "box": _normalize_box(bb, page_rect),
                        "width_px": pix.width,
                        "height_px": pix.height,
                        "caption": meta["caption"],
                        "context": meta["context"],
                    }
                )
        results.append((pno, bool(is_scanned), bool(ctx.timed_out), saved_names, page_manifest, warnings))
        if hit_cap_pno is not None:
            break
    return results, hit_cap_pno


def _extract_images_parallel(
    pdf_path: Path,
    safe_out_dir: Path,
    created_out_dir: bool,
    total_pages: int,
    dpi: int,
    write_meta: bool,
    max_figures: int,
    num_workers: int,
    use_compat: bool,
) -> tuple[list[Path], list[int], list[dict], list[int]]:
    luka_root = str(Path(__file__).resolve().parent.parent)
    # Partition 0..total_pages-1 with strided assignment so dense/sparse chapters balance evenly
    chunks: list[list[int]] = [list(range(k, total_pages, num_workers)) for k in range(num_workers)]

    # Stage rendered PNGs in a private folder inside `safe_out_dir` so any abort (max_figures exceeded or
    # worker error triggering single-process fallback) leaves zero orphaned PNGs in `safe_out_dir`.
    staging_dir = Path(tempfile.mkdtemp(prefix=".luka_mp_", dir=safe_out_dir))
    executors: list[ProcessPoolExecutor] = []
    all_page_results: list[tuple[int, bool, bool, list[str], list[dict], list[str]]] = []
    exceeded_pno: int | None = None
    try:
        try:
            for _ in range(num_workers):
                executors.append(
                    ProcessPoolExecutor(
                        max_workers=1,
                        initializer=_mp_init_worker,
                        initargs=(str(pdf_path), use_compat, luka_root),
                    )
                )
            # Pass 1: edge_lines in parallel (warms per-worker Document/Page caches)
            futs1 = [(ch, ex.submit(_mp_edge_lines, ch)) for ex, ch in zip(executors, chunks)]
            raw_edges: list[list[tuple[str, str, str, tuple[float, float, float, float]]]] = [[] for _ in range(total_pages)]
            for ch, fut in futs1:
                for idx, pg_els in zip(ch, fut.result()):
                    raw_edges[idx] = pg_els
            edge_lines = [
                [EdgeLine(side, pat, txt, pymupdf.Rect(*bb)) for side, pat, txt, bb in pg_els]
                for pg_els in raw_edges
            ]
            running_heads = find_running_heads(edge_lines)

            # Pass 2: submit small batches to each persistent worker so max_figures stops extraction early.
            pending_batches: list[list[list[int]]] = [
                [ch[i : i + _MP_BATCH_PAGES] for i in range(0, len(ch), _MP_BATCH_PAGES)]
                for ch in chunks
            ]
            in_flight: dict[Future[tuple[list[tuple[int, bool, bool, list[str], list[dict], list[str]]], int | None]], int] = {}
            running_total = 0

            def _submit_next(w_idx: int) -> None:
                if not pending_batches[w_idx]:
                    return
                batch = pending_batches[w_idx].pop(0)
                heads_batch = [
                    [(float(r.x0), float(r.y0), float(r.x1), float(r.y1)) for r in running_heads[idx]]
                    for idx in batch
                ]
                remaining = max(1, max_figures - running_total) if max_figures > 0 else 0
                fut = executors[w_idx].submit(
                    _mp_extract_chunk,
                    batch,
                    heads_batch,
                    str(staging_dir),
                    dpi,
                    write_meta,
                    remaining,
                )
                in_flight[fut] = w_idx

            for w_idx in range(num_workers):
                _submit_next(w_idx)

            while in_flight:
                done, _ = wait(in_flight, return_when=FIRST_COMPLETED)
                for fut in done:
                    w_idx = in_flight.pop(fut)
                    batch_results, hit_cap = fut.result()
                    all_page_results.extend(batch_results)
                    running_total += sum(len(item[3]) for item in batch_results)
                    if hit_cap is not None:
                        exceeded_pno = hit_cap if exceeded_pno is None else min(exceeded_pno, hit_cap)
                    if max_figures > 0 and (running_total > max_figures or exceeded_pno is not None):
                        # Stop queuing further batches once the cap is known to be exceeded.
                        for q in pending_batches:
                            q.clear()
                    else:
                        _submit_next(w_idx)
        finally:
            for ex in executors:
                try:
                    ex.submit(_mp_close_worker).result(timeout=5)
                except Exception:
                    pass
                ex.shutdown(wait=True, cancel_futures=True)

        all_page_results.sort(key=lambda item: item[0])

        # Verify max_figures in deterministic page order BEFORE promoting any PNG from staging_dir.
        if max_figures > 0:
            cum = 0
            cap_pno: int | None = None
            for pno, _is_sc, _mc, saved_names, _pm, _warns in all_page_results:
                cum += len(saved_names)
                if cum > max_figures:
                    cap_pno = pno
                    break
            if cap_pno is None and exceeded_pno is not None:
                cap_pno = exceeded_pno
            if cap_pno is not None:
                shutil.rmtree(staging_dir, ignore_errors=True)
                _discard_partial_extracted([], safe_out_dir, created_out_dir)
                raise ValueError(
                    f"PDF exceeded the {max_figures:,}-figure extraction safety limit on page {cap_pno}/{total_pages}: "
                    f"{pdf_path} (split the PDF into smaller parts/chapters before translating)."
                )

        saved: list[Path] = []
        scanned_pages: list[int] = []
        manual_crop_pages: list[int] = []
        manifest_items: list[dict] = []
        try:
            for pno, is_scanned, needs_manual_crop, saved_names, page_manifest, warnings in all_page_results:
                for w in warnings:
                    print(w, file=sys.stderr)
                if is_scanned:
                    scanned_pages.append(pno)
                if needs_manual_crop:
                    manual_crop_pages.append(pno)
                for name in saved_names:
                    dest = safe_out_dir / name
                    os.replace(staging_dir / name, dest)
                    saved.append(dest)
                manifest_items.extend(page_manifest)
        except Exception:
            _discard_partial_extracted(saved, safe_out_dir, created_out_dir=False)
            raise
        return saved, scanned_pages, manifest_items, manual_crop_pages
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)


def extract_images(
    pdf_path: Path,
    out_dir: Path,
    dpi: int = 180,
    write_meta: bool = False,
    stdout_meta: bool = False,
    max_meta_words: int = 20,
    max_meta_bytes: int = 16384,
    *,
    max_pages: int = MAX_PDF_PAGES,
    max_figures: int = MAX_EXTRACTED_FIGURES,
    workers: int = 0,
) -> list[Path]:
    """Phase 6: Render every detected bitmap or vector figure region in `pdf_path` to PNG."""
    _ensure_pymupdf()
    assert_local_no_unc_path(pdf_path, "ResolvedPdf")
    if is_reparse_point(pdf_path):
        raise ValueError(f"Refusing --pdf that is a symlink/junction (ReparsePoint): {pdf_path}")
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")
    if dpi < 36 or dpi > 1200:
        raise ValueError(f"dpi must be between 36 and 1200 (got {dpi})")

    safe_out_dir = resolve_safe_out_directory(out_dir, "--out-dir", create=False)
    saved: list[Path] = []
    scanned_pages: list[int] = []
    manual_crop_pages: list[int] = []  # too heavy for the fallback engine, or over the per-page time budget
    manifest_items: list[dict] = []

    with pymupdf.open(pdf_path) as doc:
        if doc.needs_pass:
            raise RuntimeError(f"PDF is password-protected/encrypted and cannot be extracted: {pdf_path}")

        total_pages = len(doc)
        if max_pages > 0 and total_pages > max_pages:
            raise ValueError(
                f"PDF has {total_pages:,} pages, exceeding the {max_pages:,}-page safety limit: {pdf_path} "
                f"(split the PDF into smaller parts/chapters before translating)."
            )

        created_out_dir = not safe_out_dir.exists()
        safe_out_dir.mkdir(parents=True, exist_ok=True)
        use_compat = _is_compat_backend()
        num_workers = _resolve_worker_count(total_pages, workers, use_compat)
        used_parallel = False
        if num_workers > 1:
            try:
                saved, scanned_pages, manifest_items, manual_crop_pages = _extract_images_parallel(
                    pdf_path,
                    safe_out_dir,
                    created_out_dir,
                    total_pages,
                    dpi,
                    write_meta,
                    max_figures,
                    num_workers,
                    use_compat,
                )
                used_parallel = True
            except ValueError:
                raise
            except Exception as exc:
                print(f"[Note] Parallel extraction fallback to single-process: {exc}", file=sys.stderr)
                _discard_partial_extracted(saved, safe_out_dir, created_out_dir=False)
                saved, scanned_pages, manifest_items, manual_crop_pages = [], [], [], []
        if not used_parallel:
            edge_lines = []
            for page in doc:
                with unrotated_page(page):
                    edge_lines.append(page_edge_lines(page))
            running_heads = find_running_heads(edge_lines)

            for pno, page in enumerate(doc, 1):
                heavy = heavy_page_content_bytes(page)
                if heavy:
                    print(heavy_page_warning(pno, heavy), file=sys.stderr)
                    manual_crop_pages.append(pno)
                    continue
                # Detect (and read every text/table fact) on the unrotated page, then render on the displayed page.
                with unrotated_page(page) as to_display:
                    ctx, candidates, is_scanned = _run_page_pipeline(page, running_heads=running_heads[pno - 1])
                    table_bboxes: list[pymupdf.Rect] = []
                    if write_meta and any(c.caption_idx is None for c in candidates):
                        table_bboxes = [t.rect for t in ctx.get_page_tables()]
                    found: list[tuple[CandidateBox, pymupdf.Rect, dict | None]] = []
                    for idx0, cand in enumerate(candidates):
                        meta = None
                        if write_meta:
                            cap_text = (
                                _clean_text(ctx.fig_captions[cand.caption_idx].text)
                                if cand.caption_idx is not None
                                else None
                            )
                            meta = {
                                "caption": cap_text,
                                "context": None if cap_text is not None else _extract_context_snippet(cand.rect, ctx.text_blocks),
                                "placement": _detect_table_placement(candidates, idx0, ctx, table_bboxes),
                            }
                        found.append((cand, cand.rect * to_display, meta))
                if ctx.timed_out:
                    print(
                        f"WARNING: Page {pno} exceeded {DEFAULT_CONFIG.max_page_seconds:g}s detection budget; "
                        f"skipped remaining heavy passes and kept {len(found)} figure(s) found so far.",
                        file=sys.stderr,
                    )
                    manual_crop_pages.append(pno)
                if is_scanned:
                    scanned_pages.append(pno)
                page_rect = page.rect
                if page.rotation % 360:
                    # Unrotated reading order runs sideways on the displayed page; renumber in displayed order.
                    found = [found[i] for i in reading_order([bb for _, bb, _ in found])]

                for idx0, (cand, bb, meta) in enumerate(found):
                    idx = idx0 + 1
                    clip = pymupdf.Rect(bb.x0 - RENDER_PAD, bb.y0 - RENDER_PAD, bb.x1 + RENDER_PAD, bb.y1 + RENDER_PAD) & page_rect
                    if clip.is_empty:
                        continue
                    if max_figures > 0 and len(saved) >= max_figures:
                        _discard_partial_extracted(saved, safe_out_dir, created_out_dir)
                        raise ValueError(
                            f"PDF exceeded the {max_figures:,}-figure extraction safety limit on page {pno}/{total_pages}: "
                            f"{pdf_path} (split the PDF into smaller parts/chapters before translating)."
                        )
                    out_name = f"fig_p{pno}_{idx}.png"
                    out_path = safe_out_dir / out_name
                    desired_zoom = dpi / 72.0
                    safe_zoom, was_clamped = compute_safe_render_zoom(clip.width, clip.height, desired_zoom)
                    if was_clamped:
                        print(
                            f"WARNING: Clamped {out_name} render DPI ({dpi} -> {int(round(safe_zoom * 72.0))}) "
                            f"to stay within {MAX_RENDER_DIM}px / {MAX_RENDER_PIXELS:,}px safety limit.",
                            file=sys.stderr,
                        )
                    pix = page.get_pixmap(clip=clip, matrix=pymupdf.Matrix(safe_zoom, safe_zoom))
                    pix.save(out_path)
                    saved.append(out_path)

                    if meta is not None:
                        manifest_items.append(
                            {
                                "file": out_name,
                                "page": pno,
                                "source": cand.source,
                                "drawings": cand.drawings,
                                "placement": meta["placement"],
                                "box": _normalize_box(bb, page_rect),
                                "width_px": pix.width,
                                "height_px": pix.height,
                                "caption": meta["caption"],
                                "context": meta["context"],
                            }
                        )

    print(f"Extracted {len(saved)} figures -> {safe_out_dir}")
    if scanned_pages:
        print(f"[Note] Detected {len(scanned_pages)} scanned/full-page image page(s): {scanned_pages}")
    if manual_crop_pages:
        print(f"[Note] {len(manual_crop_pages)} page(s) need manual render+crop: {manual_crop_pages}")
    if write_meta:
        meta_path = safe_out_dir / "manifest.json"
        safe_pdf_name = re.sub(r"[\x00-\x1F\x7F]+", " ", pdf_path.name).strip()
        meta = {
            "pdf": safe_pdf_name,
            "dpi": dpi,
            "total_pages": total_pages,
            "scanned_pages": scanned_pages,
            "manual_crop_pages": manual_crop_pages,
            "figures": manifest_items,
        }
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"Wrote manifest -> {meta_path}")
        if stdout_meta:
            emit_compacted_manifest_stdout(
                meta,
                meta_path,
                max_words=max_meta_words,
                max_bytes=max_meta_bytes,
            )
    return saved
