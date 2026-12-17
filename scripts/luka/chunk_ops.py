"""Long-document chunk planning, Markdown verification, and HTML assembly for subagent workflows.

Used when a PDF has more than 35 pages so each subagent translates or lays out a balanced chunk
(default <= 20 pages) inside a fresh context window, then Python validates page completeness and
assembles one `work/draft.html` for `pack_html.py`'s existing Auto-QA and Base64 packaging pipeline.
"""

from __future__ import annotations

import json
import math
import os
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from path_guards import (
    _norm_abs_str,
    _path_key,
    _walk_below_no_reparse,
    assert_local_no_unc_path,
    assert_safe_output_path,
    get_repo_root,
    is_reparse_point,
    resolve_safe_out_directory,
)

DEFAULT_MAX_CHUNK_PAGES = 20
MIN_CHUNK_PAGES = 5
MAX_CHUNK_PAGES = 50
MAX_TOTAL_PAGES = 500
MAX_CHUNK_JSON_BYTES = 10 * 1024 * 1024  # 10 MB ceiling for manifest.json / plan.json
MAX_CHUNK_TEXT_BYTES = 32 * 1024 * 1024  # 32 MB ceiling for one chunk Markdown / HTML file

MIN_MD_WORDS_FOR_DROP_CHECK = 40
MIN_HTML_WORD_RATIO = 0.40
MIN_CSS_SAMPLE_PAGES = 10
FIG_BATCH_MAX = 8  # figures per Step 2.5 subagent batch

_PAGE_OPEN_RX = re.compile(r"<!--\s*p:\s*(\d+)\s*-->", re.IGNORECASE)
_PAGE_CLOSE_RX = re.compile(r"<!--\s*/p:\s*(\d+)\s*-->", re.IGNORECASE)
_PAGE_TAG_RX = re.compile(r"<!--\s*(/?)p:\s*(\d+)\s*-->", re.IGNORECASE)
_PAGE_ID_RX = re.compile(r"^pdf-page-(\d+)$")
_FIG_BATCH_NAME_RX = re.compile(r"^fig_batch_\d+\.json$")
_CONT_RX = re.compile(r"<!--\s*cont\s*-->", re.IGNORECASE)
_TRAILING_CONT_RX = re.compile(r"<!--\s*cont\s*-->\s*$", re.IGNORECASE)
_LEADING_HEADER_RX = re.compile(r"^\s*\[HEADER\].*?\[/HEADER\]", re.IGNORECASE | re.DOTALL)
_TRAILING_FN_FOOTER_RX = re.compile(
    r"(?:\[FN\](?:(?!\[FN\]).)*?\[/FN\]|\[FOOTER\](?:(?!\[FOOTER\]).)*?\[/FOOTER\])\s*$", re.IGNORECASE | re.DOTALL
)
_WS_RX = re.compile(r"\s+")

_FENCED_CODE_RX = re.compile(r"```.*?```|~~~.*?~~~", re.DOTALL)
_INLINE_CODE_RX = re.compile(r"`[^`\n]+`")
_LATEX_DELIM_RX = re.compile(r"\\\(|\\\[")
_FIG_BLOCK_RX = re.compile(r"\[FIG:\s*([^\]\n]+?)\s*\]((?:(?!\[FIG:).)*?)\[/FIG\]", re.IGNORECASE | re.DOTALL)
_FIG_LABELS_BLOCK_RX = re.compile(r"\[FIG-LABELS\](.*?)\[/FIG-LABELS\]", re.IGNORECASE | re.DOTALL)
_MD_MARKER_TAG_RX = re.compile(
    r"<!--.*?-->|\[/?(?:HEADER|FOOTER|FIG-LABELS|DIAGRAM-A|CALLOUT|FN|FIG)\]|\[(?:FIG|TBL-IMG):[^\]\n]*\]",
    re.IGNORECASE | re.DOTALL,
)
_WORD_RX = re.compile(r"\w+", re.UNICODE)
_GLOSSARY_ITEM_RX = re.compile(r"^\s*[-*]\s+\S")
_MD_TABLE_SEP_RX = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$", re.MULTILINE)
_MD_CALLOUT_RX = re.compile(r"\[CALLOUT\]", re.IGNORECASE)
_MD_FIGURE_RX = re.compile(r"\[(?:FIG:|DIAGRAM-A\]|TBL-IMG:)", re.IGNORECASE)
_MD_BLOCK_MATH_RX = re.compile(r"\\\[")
_MD_FOOTNOTE_RX = re.compile(r"\[FN\]", re.IGNORECASE)

_DOC_WRAPPER_TAGS = frozenset({"html", "head", "body"})
_FOREIGN_ROOTS = frozenset({"svg", "math"})
_HEAD_CLOSE_RX = re.compile(r"</head\s*>", re.IGNORECASE)
_HEAD_OPEN_RX = re.compile(r"<head(?:\s[^>]*)?>", re.IGNORECASE)
_BODY_OPEN_RX = re.compile(r"<body(?:\s[^>]*)?>", re.IGNORECASE)
_BODY_CLOSE_RX = re.compile(r"</body\s*>", re.IGNORECASE)
_HTML_CLOSE_RX = re.compile(r"</html\s*>", re.IGNORECASE)
_HTML_COMMENT_RX = re.compile(r"<!--.*?-->", re.DOTALL)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _workspace_root(repo_root: Path | None = None) -> Path:
    return Path(_norm_abs_str(repo_root if repo_root is not None else get_repo_root()))


def _assert_inside_workspace(abs_path: str, root_str: str, label: str, raw_display: str) -> None:
    key = _path_key(abs_path)
    root_key = _path_key(root_str)
    if key != root_key and not key.startswith(root_key + os.sep):
        raise ValueError(
            f"Path traversal blocked: {label} '{raw_display}' resolves outside workspace '{root_str}'"
        )


def _assert_no_reparse_from_root(root_str: str, abs_path: str, label: str, must_exist: bool) -> None:
    if os.path.lexists(root_str) and is_reparse_point(root_str):
        raise ValueError(f"Blocked reparse point (symlink/junction) at workspace root: {root_str}")
    missing = _walk_below_no_reparse(root_str, abs_path, f"Blocked reparse point (symlink/junction) for {label}")
    if missing and must_exist:
        raise FileNotFoundError(f"File not found for {label}: {abs_path}")


def _resolve_workspace_input_file(
    raw_path: str | Path,
    label: str,
    *,
    max_bytes: int,
    repo_root: Path | None = None,
) -> Path:
    text = str(raw_path or "").strip()
    if not text:
        raise ValueError(f"{label} cannot be empty.")
    assert_local_no_unc_path(text, label)
    root = _workspace_root(repo_root)
    root_str = _norm_abs_str(root)
    candidate = Path(text)
    if not candidate.is_absolute():
        candidate = root / candidate
    abs_str = _norm_abs_str(candidate)
    _assert_inside_workspace(abs_str, root_str, label, text)
    _assert_no_reparse_from_root(root_str, abs_str, label, must_exist=True)
    if not os.path.isfile(abs_str):
        raise FileNotFoundError(f"Expected file for {label}, not found or is directory: {text}")
    size = os.path.getsize(abs_str)
    if size > max_bytes:
        raise ValueError(f"Refusing oversized file for {label} ({size:,} bytes > {max_bytes:,} byte limit): {text}")
    return Path(abs_str)


def _resolve_workspace_output_file(
    raw_path: str | Path,
    label: str,
    *,
    repo_root: Path | None = None,
) -> Path:
    text = str(raw_path or "").strip()
    if not text:
        raise ValueError(f"{label} cannot be empty.")
    root = _workspace_root(repo_root)
    root_str = _norm_abs_str(root)
    candidate = Path(text)
    if not candidate.is_absolute():
        candidate = root / candidate
    safe = assert_safe_output_path(candidate, label=label, is_directory=False)
    assert safe is not None
    abs_str = _norm_abs_str(safe)
    _assert_inside_workspace(abs_str, root_str, label, text)
    _assert_no_reparse_from_root(root_str, abs_str, label, must_exist=False)
    return Path(abs_str)


def _resolve_workspace_output_dir(
    raw_path: str | Path,
    label: str,
    *,
    create: bool = True,
    repo_root: Path | None = None,
) -> Path:
    text = str(raw_path or "").strip()
    if not text:
        raise ValueError(f"{label} cannot be empty.")
    root = _workspace_root(repo_root)
    root_str = _norm_abs_str(root)
    candidate = Path(text)
    if not candidate.is_absolute():
        candidate = root / candidate
    abs_str = _norm_abs_str(candidate)
    _assert_inside_workspace(abs_str, root_str, label, text)
    return resolve_safe_out_directory(abs_str, param_name=label, create=create)


def _rel_posix(path: Path, root: Path) -> str:
    return Path(os.path.relpath(_norm_abs_str(path), _norm_abs_str(root))).as_posix()


def _load_json_dict(path: Path, label: str) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {label} ({path.name}): {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{label} must contain a JSON object: {path.name}")
    return data


def _balanced_page_ranges(total_pages: int, max_pages: int) -> list[tuple[int, int]]:
    chunk_count = max(1, math.ceil(total_pages / max_pages))
    base, rem = divmod(total_pages, chunk_count)
    ranges: list[tuple[int, int]] = []
    cur = 1
    for idx in range(chunk_count):
        size = base + (1 if idx < rem else 0)
        ranges.append((cur, cur + size - 1))
        cur += size
    return ranges


def _open_source_pdf(pdf_path: str | Path, manifest: dict[str, Any], total_pages: int) -> Any:
    """Open the PDF that `manifest.json` was extracted from, refusing a different file (name or page count)."""
    from image_ops import ensure_pymupdf

    assert_local_no_unc_path(pdf_path, "--pdf")
    src = Path(os.path.abspath(str(pdf_path)))
    if not src.is_file():
        raise FileNotFoundError(f"--pdf file not found: {pdf_path}")
    if is_reparse_point(src):
        raise ValueError(f"Refusing --pdf that is a link or reparse point: {pdf_path}")
    expected_name = Path(str(manifest.get("pdf") or "")).name
    if expected_name and re.sub(r"[\x00-\x1F\x7F]+", " ", src.name).strip() != expected_name:
        raise ValueError(f"--pdf {src.name!r} is not the PDF manifest.json was extracted from ({expected_name!r}).")
    doc = ensure_pymupdf().open(src)
    if doc.needs_pass:
        doc.close()
        raise RuntimeError(f"PDF is password-protected/encrypted and cannot be split: {pdf_path}")
    if len(doc) != total_pages:
        pages = len(doc)
        doc.close()
        raise ValueError(f"--pdf has {pages} pages but manifest.json has total_pages={total_pages}: {pdf_path}")
    return doc


def _write_chunk_pdf(doc: Any, first_page: int, last_page: int, out_path: Path) -> None:
    """Copy pages `first_page..last_page` (1-based) of `doc` into a new PDF at `out_path`.

    Links and annotations are left out: a subagent only reads the page content, and with pypdf an annotation that
    points elsewhere drags the rest of the book into the chunk file.
    """
    from image_ops import ensure_pymupdf

    part = ensure_pymupdf().open()
    try:
        part.insert_pdf(doc, from_page=first_page - 1, to_page=last_page - 1, links=False, annots=False)
        part.save(str(out_path), garbage=3, deflate=True)
    finally:
        part.close()


def plan_chunks(
    manifest_path: str | Path = "work/assets/manifest.json",
    out_dir: str | Path = "work/chunks",
    max_pages: int = DEFAULT_MAX_CHUNK_PAGES,
    *,
    pdf_path: str | Path | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Split `manifest.json` into balanced page chunks (<= `max_pages`) for subagent processing.

    With `pdf_path` (the PDF the manifest came from), each chunk also gets its own `chunk_XX.pdf` so a translation
    subagent reads only its pages instead of the whole book. Every chunk but the last carries one extra trailing page
    (`lookahead_page`, the first page of the next chunk), read only to finish a sentence or table that runs on.
    """
    if not _is_int(max_pages) or max_pages < MIN_CHUNK_PAGES or max_pages > MAX_CHUNK_PAGES:
        raise ValueError(f"--max-pages must be between {MIN_CHUNK_PAGES} and {MAX_CHUNK_PAGES} (got {max_pages})")

    root = _workspace_root(repo_root)
    safe_manifest = _resolve_workspace_input_file(
        manifest_path, "--manifest", max_bytes=MAX_CHUNK_JSON_BYTES, repo_root=root
    )
    manifest = _load_json_dict(safe_manifest, "--manifest")

    total_pages = manifest.get("total_pages")
    if not _is_int(total_pages) or total_pages < 1 or total_pages > MAX_TOTAL_PAGES:
        raise ValueError(f"manifest.json has invalid total_pages (expected 1..{MAX_TOTAL_PAGES}, got {total_pages!r})")

    figures = manifest.get("figures", [])
    if not isinstance(figures, list):
        raise ValueError("manifest.json 'figures' must be a JSON list.")
    scanned_raw = manifest.get("scanned_pages", [])
    if not isinstance(scanned_raw, list):
        raise ValueError("manifest.json 'scanned_pages' must be a JSON list.")
    manual_raw = manifest.get("manual_crop_pages", [])
    if not isinstance(manual_raw, list):
        raise ValueError("manifest.json 'manual_crop_pages' must be a JSON list.")

    safe_out_dir = _resolve_workspace_output_dir(out_dir, "--out-dir", create=True, repo_root=root)

    # Derive `work_dir` so assembled `draft.html` sits next to `assets/` (making `src="assets/..."` resolve cleanly).
    if safe_manifest.parent.name.lower() == "assets":
        work_dir = safe_manifest.parent.parent
    else:
        work_dir = safe_out_dir.parent
    if not _path_key(_norm_abs_str(work_dir)).startswith(_path_key(_norm_abs_str(root)) + os.sep):
        work_dir = safe_out_dir
    draft_html = work_dir / "draft.html"

    ranges = _balanced_page_ranges(total_pages, max_pages)
    chunk_count = len(ranges)
    width = max(2, len(str(chunk_count)))
    chunks: list[dict[str, Any]] = []
    source_doc = _open_source_pdf(pdf_path, manifest, total_pages) if pdf_path is not None else None
    try:
        for idx, (start_page, end_page) in enumerate(ranges, start=1):
            chunk_id = f"chunk_{idx:0{width}d}"
            chunk_figures = [
                fig
                for fig in figures
                if isinstance(fig, dict) and _is_int(fig.get("page")) and start_page <= fig["page"] <= end_page
            ]
            chunk_scanned = sorted(
                p for p in scanned_raw if _is_int(p) and start_page <= p <= end_page
            )
            chunk_manual = sorted(
                p for p in manual_raw if _is_int(p) and start_page <= p <= end_page
            )

            pdf_file: str | None = None
            lookahead_page = end_page + 1 if end_page < total_pages else None
            if source_doc is not None:
                chunk_pdf_path = _resolve_workspace_output_file(
                    safe_out_dir / f"{chunk_id}.pdf", f"{chunk_id} pdf", repo_root=root
                )
                _write_chunk_pdf(source_doc, start_page, lookahead_page or end_page, chunk_pdf_path)
                pdf_file = _rel_posix(chunk_pdf_path, root)

            # Everything a subagent needs to find its neighbours' files, so the brief only names the chunk.
            prev_id = f"chunk_{idx - 1:0{width}d}" if idx > 1 else None
            md_file = _rel_posix(safe_out_dir / f"{chunk_id}.md", root)
            html_file = _rel_posix(safe_out_dir / f"{chunk_id}_sections.html", root)
            prev_md_file = _rel_posix(safe_out_dir / f"{prev_id}.md", root) if prev_id else None
            carry_in_file = _rel_posix(safe_out_dir / f"{prev_id}_carry.md", root) if prev_id else None
            carry_out_file = _rel_posix(safe_out_dir / f"{chunk_id}_carry.md", root) if idx < chunk_count else None

            chunk_manifest_path = _resolve_workspace_output_file(
                safe_out_dir / f"{chunk_id}_manifest.json", f"{chunk_id} manifest", repo_root=root
            )
            chunk_manifest_data = {
                "pdf": manifest.get("pdf", ""),
                "dpi": manifest.get("dpi", 180),
                "total_pages": total_pages,
                "chunk_id": chunk_id,
                "chunk_index": idx,
                "chunk_count": chunk_count,
                "start_page": start_page,
                "end_page": end_page,
                "scanned_pages": chunk_scanned,
                "manual_crop_pages": chunk_manual,
                "pdf_file": pdf_file,
                "lookahead_page": lookahead_page if pdf_file else None,
                "md_file": md_file,
                "html_file": html_file,
                "prev_md_file": prev_md_file,
                "carry_in_file": carry_in_file,
                "carry_out_file": carry_out_file,
                "figures": chunk_figures,
            }
            chunk_manifest_path.write_text(
                json.dumps(chunk_manifest_data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
                newline="\n",
            )


            chunks.append(
                {
                    "id": chunk_id,
                    "index": idx,
                    "start_page": start_page,
                    "end_page": end_page,
                    "pages": f"{start_page}-{end_page}",
                    "page_count": end_page - start_page + 1,
                    "manifest_file": _rel_posix(chunk_manifest_path, root),
                    "md_file": md_file,
                    "html_file": html_file,
                    "figure_count": len(chunk_figures),
                    "scanned_pages": chunk_scanned,
                    "manual_crop_pages": chunk_manual,
                    "pdf_file": pdf_file,
                    "lookahead_page": lookahead_page if pdf_file else None,
                }
            )
    finally:
        if source_doc is not None:
            source_doc.close()

    plan_path = _resolve_workspace_output_file(safe_out_dir / "plan.json", "plan.json", repo_root=root)
    plan: dict[str, Any] = {
        "version": 1,
        "pdf": manifest.get("pdf", ""),
        "dpi": manifest.get("dpi", 180),
        "total_pages": total_pages,
        "max_pages_per_chunk": max_pages,
        "work_dir": _rel_posix(work_dir, root),
        "manifest": _rel_posix(safe_manifest, root),
        "draft_html": _rel_posix(draft_html, root),
        "chunks": chunks,
    }
    plan_path.write_text(
        json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    rel_plan = _rel_posix(plan_path, root)
    print(f"Planned {chunk_count} chunks for {total_pages} pages (max {max_pages} pages/chunk) -> {rel_plan}")
    for c in chunks:
        extras: list[str] = []
        if c["scanned_pages"]:
            extras.append(f"scanned={c['scanned_pages']}")
        if c["manual_crop_pages"]:
            extras.append(f"manual_crop={c['manual_crop_pages']}")
        if c["pdf_file"]:
            read_only = f", +p{c['lookahead_page']} read-only" if c["lookahead_page"] else ""
            extras.append(f"pdf={c['pdf_file']} (pages {c['pages']}{read_only})")
        extra_str = f" | {' '.join(extras)}" if extras else ""
        print(
            f"  {c['id']}: pages {c['pages']} ({c['page_count']}p, {c['figure_count']} figs) -> "
            f"md={c['md_file']} | html={c['html_file']}{extra_str}"
        )
    return plan


def _load_and_validate_plan(plan_path: str | Path, repo_root: Path) -> tuple[Path, dict[str, Any]]:
    safe_plan = _resolve_workspace_input_file(
        plan_path, "--plan", max_bytes=MAX_CHUNK_JSON_BYTES, repo_root=repo_root
    )
    plan = _load_json_dict(safe_plan, "--plan")
    total_pages = plan.get("total_pages")
    if not _is_int(total_pages) or total_pages < 1 or total_pages > MAX_TOTAL_PAGES:
        raise ValueError(f"plan.json has invalid total_pages (expected 1..{MAX_TOTAL_PAGES}, got {total_pages!r})")
    chunks = plan.get("chunks")
    if not isinstance(chunks, list) or not chunks:
        raise ValueError("plan.json must contain a non-empty 'chunks' list.")

    expected_next = 1
    seen_ids: set[str] = set()
    for idx, ch in enumerate(chunks, start=1):
        if not isinstance(ch, dict):
            raise ValueError(f"plan.json chunks[{idx - 1}] must be an object.")
        cid = ch.get("id")
        if not isinstance(cid, str) or not cid.strip():
            raise ValueError(f"plan.json chunks[{idx - 1}] missing valid 'id'.")
        if cid in seen_ids:
            raise ValueError(f"plan.json has duplicate chunk id '{cid}'.")
        seen_ids.add(cid)
        sp, ep = ch.get("start_page"), ch.get("end_page")
        if not _is_int(sp) or not _is_int(ep) or sp < 1 or ep < sp or ep > total_pages:
            raise ValueError(f"plan.json chunk '{cid}' has invalid page range {sp!r}-{ep!r}.")
        if sp != expected_next:
            raise ValueError(
                f"plan.json chunk '{cid}' starts at page {sp}, expected contiguous page {expected_next}."
            )
        expected_next = ep + 1
        for key in ("md_file", "html_file"):
            if not isinstance(ch.get(key), str) or not ch[key].strip():
                raise ValueError(f"plan.json chunk '{cid}' missing valid '{key}'.")
    if expected_next - 1 != total_pages:
        raise ValueError(
            f"plan.json chunks end at page {expected_next - 1}, expected total_pages={total_pages}."
        )
    return safe_plan, plan


def _parse_md_pages(md_text: str, chunk_id: str, start_page: int, end_page: int) -> tuple[dict[int, str], list[str]]:
    """Extract `<!-- p:N --> ... <!-- /p:N -->` page blocks and collect any structural errors."""
    errors: list[str] = []
    pages: dict[int, str] = {}
    open_page: int | None = None
    open_content_start = 0

    for m in _PAGE_TAG_RX.finditer(md_text):
        is_close = bool(m.group(1))
        pno = int(m.group(2))
        if not is_close:
            if open_page is not None:
                errors.append(f"{chunk_id}: unclosed <!-- p:{open_page} --> before <!-- p:{pno} -->")
            open_page = pno
            open_content_start = m.end()
        else:
            if open_page is None:
                errors.append(f"{chunk_id}: stray closing tag <!-- /p:{pno} --> without matching opening tag")
                continue
            if open_page != pno:
                errors.append(f"{chunk_id}: mismatched page close <!-- /p:{pno} --> for open <!-- p:{open_page} -->")
                open_page = None
                continue
            body = md_text[open_content_start : m.start()]
            if pno in pages:
                errors.append(f"{chunk_id}: duplicate page block <!-- p:{pno} -->")
            else:
                pages[pno] = body
            open_page = None

    if open_page is not None:
        errors.append(f"{chunk_id}: missing closing tag <!-- /p:{open_page} -->")

    expected = list(range(start_page, end_page + 1))
    extra = sorted(p for p in pages if p < start_page or p > end_page)
    missing = [p for p in expected if p not in pages]
    if extra:
        errors.append(f"{chunk_id}: unexpected page markers outside {start_page}-{end_page}: {extra}")
    if missing:
        errors.append(f"{chunk_id}: missing page blocks for pages {missing}")

    # Check page ordering in source file
    seen_order = [int(m.group(1)) for m in _PAGE_OPEN_RX.finditer(md_text)]
    if not errors and seen_order != expected:
        errors.append(f"{chunk_id}: page blocks out of order (got {seen_order}, expected {expected})")

    for pno in expected:
        if pno in pages and not pages[pno].strip():
            errors.append(f"{chunk_id}: page {pno} block <!-- p:{pno} --> is empty")

    return pages, errors


def _page_opens_with_cont(page_md: str) -> tuple[bool, str]:
    """Whether a page block opens with `<!-- cont -->` (after any [HEADER]); also returns the text after it."""
    body = page_md
    while True:
        m = _LEADING_HEADER_RX.match(body)
        if not m:
            break
        body = body[m.end() :]
    body = body.lstrip()
    m = _CONT_RX.match(body)
    return (True, body[m.end() :]) if m else (False, "")


def _page_ends_with_cont(page_md: str) -> bool:
    """Whether a page block ends with `<!-- cont -->`, ignoring trailing [FN]/[FOOTER] blocks (si_translation rule)."""
    body = page_md.rstrip()
    while True:
        m = _TRAILING_FN_FOOTER_RX.search(body)
        if not m:
            break
        body = body[: m.start()].rstrip()
    return bool(_TRAILING_CONT_RX.search(body))


def _check_chunk_seams(
    chunks: list[dict[str, Any]], chunk_pages: dict[str, dict[int, str]], chunks_dir: Path, root: Path
) -> tuple[list[str], list[str]]:
    """Pair the `<!-- cont -->` at each chunk boundary with the carry file the next chunk must open with.

    Returns (errors, warnings). A sentence split across chunks is translated whole by the earlier chunk, which ends its
    last page with `<!-- cont -->` and writes the rest of the sentence to `<id>_carry.md`; the next chunk opens its
    first page with `<!-- cont -->` plus that text verbatim. Only a broken seam is an error: once both sides carry the
    marker the carry file is no longer needed, and wording that differs from it is only a warning.
    """
    errors: list[str] = []
    warnings: list[str] = []
    for prev, nxt in zip(chunks, chunks[1:]):
        prev_pages, next_pages = chunk_pages.get(prev["id"]), chunk_pages.get(nxt["id"])
        end_page, start_page = prev["end_page"], nxt["start_page"]
        if not prev_pages or not next_pages or end_page not in prev_pages or start_page not in next_pages:
            continue
        carry_rel = _rel_posix(chunks_dir / f"{prev['id']}_carry.md", root)
        prev_ends = _page_ends_with_cont(prev_pages[end_page])
        next_opens, after_cont = _page_opens_with_cont(next_pages[start_page])
        carry_text = ""
        if prev_ends or next_opens:
            try:
                carry_path = _resolve_workspace_input_file(
                    carry_rel, f"{prev['id']} carry file", max_bytes=MAX_CHUNK_TEXT_BYTES, repo_root=root
                )
                carry_text = carry_path.read_text(encoding="utf-8-sig").strip()
            except FileNotFoundError:
                carry_text = ""
        if prev_ends and not next_opens:
            if carry_text:
                fix = (
                    f"re-translate {nxt['id']} (open page {start_page} with <!-- cont --> and the text of "
                    f"{carry_rel})"
                )
            else:
                fix = (
                    f"{carry_rel} is missing or empty, so re-translate {prev['id']} first (it writes the rest of "
                    f"that sentence there), then {nxt['id']}"
                )
            errors.append(
                f"{nxt['id']}: {prev['id']} ends page {end_page} with <!-- cont --> but page {start_page} does not "
                f"open with it: {fix}"
            )
        elif next_opens and not prev_ends:
            errors.append(
                f"{nxt['id']}: page {start_page} opens with <!-- cont --> but {prev['id']} page {end_page} does not "
                f"end with it: re-translate {nxt['id']} (page {start_page} starts a new sentence; ignore any old "
                f"{carry_rel})"
            )
        elif prev_ends and next_opens and carry_text:
            want = _WS_RX.sub(" ", carry_text)
            got = _WS_RX.sub(" ", after_cont).strip()
            if not got.startswith(want):
                warnings.append(
                    f"{nxt['id']}: page {start_page} does not open with the exact text of {carry_rel} "
                    f"(the sentence may be repeated or cut); check the seam between pages {end_page} and {start_page}"
                )
    return errors, warnings


def _has_latex_outside_code(md_text: str) -> bool:
    stripped = _FENCED_CODE_RX.sub("", md_text)
    stripped = _INLINE_CODE_RX.sub("", stripped)
    return bool(_LATEX_DELIM_RX.search(stripped))


def _normalize_fig_ref(raw: str) -> str:
    cleaned = raw.strip().replace("\\", "/")
    for prefix in ("work/assets/", "assets/"):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :]
    return cleaned.strip()


def _extract_page_fig_labels(page_md: str, page_num: int, chunk_id: str) -> list[dict[str, Any]]:
    """Extract `[FIG-LABELS]` blocks on one Markdown page along with their enclosing `[FIG: <file>]` name."""
    entries: list[dict[str, Any]] = []
    consumed_spans: list[tuple[int, int]] = []

    for fig_match in _FIG_BLOCK_RX.finditer(page_md):
        consumed_spans.append(fig_match.span())
        fig_file = _normalize_fig_ref(fig_match.group(1))
        fig_body = fig_match.group(2)
        label_parts = [
            m.group(1).strip()
            for m in _FIG_LABELS_BLOCK_RX.finditer(fig_body)
            if m.group(1).strip()
        ]
        if label_parts:
            entries.append(
                {
                    "file": fig_file or None,
                    "page": page_num,
                    "chunk_id": chunk_id,
                    "labels": "\n".join(label_parts),
                }
            )

    for lbl_match in _FIG_LABELS_BLOCK_RX.finditer(page_md):
        start, end = lbl_match.span()
        if any(s <= start and end <= e for s, e in consumed_spans):
            continue
        text = lbl_match.group(1).strip()
        if text:
            entries.append(
                {
                    "file": None,
                    "page": page_num,
                    "chunk_id": chunk_id,
                    "labels": text,
                }
            )

    return entries


def _count_md_comparable_words(md_page_body: str) -> int:
    """Count prose/table/caption words in one Markdown page, ignoring intermediate tags and `[FIG-LABELS]`."""
    text = _FIG_LABELS_BLOCK_RX.sub(" ", md_page_body)
    text = _MD_MARKER_TAG_RX.sub(" ", text)
    return len(_WORD_RX.findall(text))


def _select_css_sample_pages(
    all_pages_md: dict[int, str],
    total_pages: int,
    min_samples: int = MIN_CSS_SAMPLE_PAGES,
) -> list[tuple[int, str]]:
    """Pick >= `min_samples` representative pages across the full document for Global CSS inspection.

    Prioritizes structural archetypes (first, body, table, figure, callout, block math, footnotes, end),
    then fills remaining slots up to `min(min_samples, len(all_pages_md))` via farthest-point gap filling
    so every section of a long book is inspected before locking `work/theme_head.html`.
    """
    selected: list[tuple[int, str]] = []
    used: set[int] = set()

    def _add(pno: int | None, reason: str) -> None:
        if pno is not None and pno not in used and pno in all_pages_md:
            selected.append((pno, reason))
            used.add(pno)

    word_counts = {p: _count_md_comparable_words(body) for p, body in all_pages_md.items()}
    ordered_pages = sorted(all_pages_md)
    if not ordered_pages:
        return []

    # 1. Cover / first page
    _add(ordered_pages[0], "first")

    # 2. First substantial body page after page 1 (avoids cover/TOC biasing 1-col vs 2-col width)
    body_page = next((p for p in ordered_pages if p >= 2 and word_counts[p] >= 80), None)
    if body_page is None:
        non_first = [p for p in ordered_pages if p >= 2 and word_counts[p] > 0]
        if non_first:
            body_page = max(non_first, key=lambda p: (word_counts[p], -p))
    _add(body_page, "body")

    def _first_matching(pred_rx: re.Pattern[str]) -> int | None:
        for p in ordered_pages:
            if p >= 2 and p not in used and pred_rx.search(all_pages_md[p]):
                return p
        for p in ordered_pages:
            if p not in used and pred_rx.search(all_pages_md[p]):
                return p
        return None

    # 3-7. Structural archetypes across the document
    _add(_first_matching(_MD_TABLE_SEP_RX), "table")
    _add(_first_matching(_MD_FIGURE_RX), "figure")
    _add(_first_matching(_MD_CALLOUT_RX), "callout")
    _add(_first_matching(_MD_BLOCK_MATH_RX), "math")
    _add(_first_matching(_MD_FOOTNOTE_RX), "footnote")

    # 8. End / references / appendix page
    if ordered_pages[-1] not in used:
        _add(ordered_pages[-1], "end")

    # 9. Fill largest page gaps evenly across the document until reaching at least `min_samples`
    target = min(max(1, min_samples), len(ordered_pages))
    while len(selected) < target:
        chosen = sorted(used)
        # Find the widest uncovered interval between already-chosen pages (including boundaries)
        best_gap: tuple[int, int, int] | None = None  # (gap_width, left_page, right_page)
        for left, right in zip(chosen, chosen[1:]):
            gap = right - left
            if gap > 1 and (best_gap is None or gap > best_gap[0]):
                best_gap = (gap, left, right)
        if best_gap is None:
            # Fallback: pick any remaining unused page
            remaining = [p for p in ordered_pages if p not in used]
            if not remaining:
                break
            _add(remaining[0], "spread")
            continue

        _, left, right = best_gap
        midpoint = (left + right) / 2.0
        in_gap = [p for p in ordered_pages if left < p < right and p not in used]
        if not in_gap:
            remaining = [p for p in ordered_pages if p not in used]
            if not remaining:
                break
            _add(remaining[0], "spread")
            continue
        substantial = [p for p in in_gap if word_counts[p] >= 50]
        pool = substantial if substantial else in_gap
        pick = min(pool, key=lambda p: (abs(p - midpoint), p))
        _add(pick, "spread")

    selected.sort(key=lambda item: item[0])
    return selected


def _write_fig_batches(
    chunks_dir: Path, plan: dict[str, Any], entries: list[dict[str, Any]], root: Path
) -> tuple[list[str], int]:
    """Split figure-label entries into balanced `fig_batch_XX.json` files (<= FIG_BATCH_MAX each) for Step 2.5.

    Only entries naming an image that exists in `<work_dir>/assets/` go into a batch: the rest cannot be translated
    and simply keep their labels in the caption. Stale batch files from an earlier run are removed first.
    Returns the batch paths (workspace-relative) and the number of entries left out.
    """
    for old in chunks_dir.iterdir():
        if _FIG_BATCH_NAME_RX.match(old.name) and old.is_file() and not is_reparse_point(old):
            old.unlink()

    work_dir_raw = str(plan.get("work_dir") or "work")
    assets_abs = _norm_abs_str(root / work_dir_raw / "assets")
    _assert_inside_workspace(assets_abs, _norm_abs_str(root), "plan.json work_dir", work_dir_raw)
    assets_dir = Path(assets_abs)

    usable: list[dict[str, Any]] = []
    for entry in entries:
        name = entry.get("file")
        if (
            isinstance(name, str)
            and name
            and "/" not in name
            and name not in (".", "..")
            and (assets_dir / name).is_file()
            and not is_reparse_point(assets_dir / name)
        ):
            usable.append(entry)
    if not usable:
        return [], len(entries)

    ranges = _balanced_page_ranges(len(usable), FIG_BATCH_MAX)
    width = max(2, len(str(len(ranges))))
    written: list[str] = []
    for idx, (first, last) in enumerate(ranges, start=1):
        target = _resolve_workspace_output_file(
            chunks_dir / f"fig_batch_{idx:0{width}d}.json", "fig_batch", repo_root=root
        )
        payload = {"batch": idx, "batch_count": len(ranges), "figures": usable[first - 1 : last]}
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        written.append(_rel_posix(target, root))
    return written, len(entries) - len(usable)


def check_md_chunks(
    plan_path: str | Path = "work/chunks/plan.json",
    glossary_path: str | Path = "work/glossary.md",
    *,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Verify all Phase 2 chunk Markdown files cover pages 1..total_pages cleanly before Phase 3."""
    root = _workspace_root(repo_root)
    safe_plan, plan = _load_and_validate_plan(plan_path, root)
    total_pages: int = plan["total_pages"]
    chunks: list[dict[str, Any]] = plan["chunks"]

    errors: list[str] = []
    has_latex = False
    fig_label_blocks = 0
    fig_label_entries: list[dict[str, Any]] = []
    total_checked_pages = 0
    all_pages_md: dict[int, str] = {}
    chunk_pages: dict[str, dict[int, str]] = {}

    for ch in chunks:
        cid = ch["id"]
        md_rel = ch["md_file"]
        try:
            md_path = _resolve_workspace_input_file(
                md_rel, f"{cid} md_file", max_bytes=MAX_CHUNK_TEXT_BYTES, repo_root=root
            )
        except (FileNotFoundError, ValueError) as exc:
            errors.append(f"{cid} ({md_rel}): {exc}")
            continue

        md_text = md_path.read_text(encoding="utf-8-sig")
        pages, page_errs = _parse_md_pages(md_text, f"{cid} ({md_rel})", ch["start_page"], ch["end_page"])
        errors.extend(page_errs)
        total_checked_pages += len(pages)
        all_pages_md.update(pages)
        chunk_pages[cid] = pages
        for pno in sorted(pages):
            fig_label_entries.extend(_extract_page_fig_labels(pages[pno], pno, cid))
        if _has_latex_outside_code(md_text):
            has_latex = True
        fig_label_blocks += len(_FIG_LABELS_BLOCK_RX.findall(md_text))

    glossary_entries = 0
    if glossary_path and str(glossary_path).strip():
        g_raw = str(glossary_path).strip()
        assert_local_no_unc_path(g_raw, "--glossary")
        g_cand = Path(g_raw)
        if not g_cand.is_absolute():
            g_cand = root / g_cand
        g_abs = _norm_abs_str(g_cand)
        _assert_inside_workspace(g_abs, _norm_abs_str(root), "--glossary", g_raw)
        if os.path.lexists(g_abs):
            _assert_no_reparse_from_root(_norm_abs_str(root), g_abs, "--glossary", must_exist=True)
            if os.path.isfile(g_abs):
                if os.path.getsize(g_abs) > MAX_CHUNK_TEXT_BYTES:
                    raise ValueError(f"Refusing oversized --glossary file: {g_raw}")
                g_text = Path(g_abs).read_text(encoding="utf-8-sig")
                glossary_entries = sum(1 for ln in g_text.splitlines() if _GLOSSARY_ITEM_RX.match(ln))

    seam_errors, seam_warnings = _check_chunk_seams(chunks, chunk_pages, safe_plan.parent, root)
    errors.extend(seam_errors)

    if errors:
        bullet_list = "\n".join(f"  - {e}" for e in errors)
        raise ValueError(f"Chunk Markdown check FAILED ({len(errors)} issue(s)):\n{bullet_list}")

    sample_pages = _select_css_sample_pages(all_pages_md, total_pages)
    sample_str = ", ".join(f"{p} ({reason})" for p, reason in sample_pages)

    fig_labels_rel: str | None = None
    fig_labels_target = _resolve_workspace_output_file(
        safe_plan.parent / "fig_labels.json", "fig_labels.json", repo_root=root
    )
    if fig_label_entries:
        fig_labels_payload = {
            "count": len(fig_label_entries),
            "figures": fig_label_entries,
        }
        fig_labels_target.write_text(
            json.dumps(fig_labels_payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        fig_labels_rel = _rel_posix(fig_labels_target, root)
    elif fig_labels_target.is_file():
        fig_labels_target.unlink()
    fig_batches, fig_skipped = _write_fig_batches(safe_plan.parent, plan, fig_label_entries, root)

    latex_flag = "yes" if has_latex else "no"
    print(
        f"[CHUNKS MD PASS] Chunks: {len(chunks)}/{len(chunks)} | Pages: {total_checked_pages}/{total_pages} | "
        f"Has LaTeX: {latex_flag} | Fig-label blocks: {fig_label_blocks} | Glossary entries: {glossary_entries}"
    )
    for warning in seam_warnings:
        print(f"[CHUNKS MD WARN] {warning}")
    print(f"Sample pages for Global CSS ({len(sample_pages)} pages): {sample_str}")
    if fig_labels_rel is not None:
        print(f"Figure labels index ({len(fig_label_entries)} figures, optional Step 2.5): {fig_labels_rel}")
        skipped_str = f"; {fig_skipped} left out: no image file in assets/" if fig_skipped else ""
        if fig_batches:
            span = fig_batches[0] if len(fig_batches) == 1 else f"{fig_batches[0]} .. {fig_batches[-1]}"
            print(
                f"Figure batches for Step 2.5 ({len(fig_batches)} batches, <= {FIG_BATCH_MAX} figures each"
                f"{skipped_str}): {span}"
            )
        else:
            print(f"Figure batches for Step 2.5: none{skipped_str}")
    return {
        "chunks": len(chunks),
        "pages": total_checked_pages,
        "total_pages": total_pages,
        "has_latex": has_latex,
        "fig_label_blocks": fig_label_blocks,
        "fig_labels_file": fig_labels_rel,
        "fig_labels": fig_label_entries,
        "fig_batches": fig_batches,
        "fig_labels_left_out": fig_skipped,
        "glossary_entries": glossary_entries,
        "seam_warnings": seam_warnings,
        "sample_pages": [{"page": p, "reason": reason} for p, reason in sample_pages],
    }


class _ChunkHtmlInspector(HTMLParser):
    """Single-pass HTML parser to validate a chunk fragment, extract top-level `<style>` spans, and count page words."""

    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=True)
        self._source = source
        self._line_offsets = self._compute_line_offsets(source)

        self.wrapper_tags: list[str] = []
        self.has_doctype = False
        self.style_spans: list[tuple[int, int, str]] = []  # (start_idx, end_idx, full_tag_html)
        self.page_ids: list[int] = []
        self.page_word_counts: dict[int, int] = {}
        self.nested_pages: list[tuple[int, int]] = []
        self.unclosed_sections: list[int] = []
        self.unclosed_style = False

        self._foreign_depth = 0
        self._in_style = False
        self._style_start = -1
        self._in_script = False

        self._section_stack: list[int | None] = []
        self._active_page: int | None = None
        self._page_chunks: dict[int, list[str]] = {}

    @staticmethod
    def _compute_line_offsets(source: str) -> list[int]:
        offsets = [0]
        pos = 0
        for line in source.splitlines(keepends=True):
            pos += len(line)
            offsets.append(pos)
        return offsets

    def _cur_offset(self) -> int:
        line, col = self.getpos()
        if 1 <= line <= len(self._line_offsets):
            return self._line_offsets[line - 1] + col
        return len(self._source)

    def handle_decl(self, decl: str) -> None:
        if decl.strip().lower().startswith("doctype"):
            self.has_doctype = True

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        if low in _DOC_WRAPPER_TAGS and self._foreign_depth == 0:
            self.wrapper_tags.append(low)
        if low in _FOREIGN_ROOTS:
            self._foreign_depth += 1

        if low == "style" and self._foreign_depth == 0 and not self._in_style:
            self._in_style = True
            self._style_start = self._cur_offset()
            return
        if low == "script" and self._foreign_depth == 0:
            self._in_script = True
            return

        if low == "section" and self._foreign_depth == 0:
            attr_map = {k.lower(): (v or "") for k, v in attrs}
            m = _PAGE_ID_RX.match(attr_map.get("id", "").strip())
            if m and self._active_page is None:
                pno = int(m.group(1))
                self.page_ids.append(pno)
                self._section_stack.append(pno)
                self._active_page = pno
                self._page_chunks.setdefault(pno, [])
            elif m and self._active_page is not None:
                self.nested_pages.append((int(m.group(1)), self._active_page))
                self._section_stack.append(None)
            else:
                self._section_stack.append(None)

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if low == "style" and self._in_style:
            start = self._style_start
            off = self._cur_offset()
            end_gt = self._source.find(">", off)
            end = end_gt + 1 if end_gt >= 0 else len(self._source)
            self.style_spans.append((start, end, self._source[start:end]))
            self._in_style = False
            self._style_start = -1
            return
        if low == "script" and self._in_script:
            self._in_script = False
            return

        if low in _FOREIGN_ROOTS and self._foreign_depth > 0:
            self._foreign_depth -= 1
        elif low == "section" and self._foreign_depth == 0 and self._section_stack:
            popped = self._section_stack.pop()
            if popped is not None and popped == self._active_page:
                self._active_page = None

    def handle_data(self, data: str) -> None:
        if self._active_page is not None and not self._in_style and not self._in_script:
            self._page_chunks[self._active_page].append(data)

    def finalize(self) -> None:
        if self._in_style:
            self.unclosed_style = True
        self.unclosed_sections = [p for p in self._section_stack if p is not None]
        for pno, parts in self._page_chunks.items():
            self.page_word_counts[pno] = len(_WORD_RX.findall(" ".join(parts)))


def _strip_spans(text: str, spans: list[tuple[int, int, str]]) -> str:
    if not spans:
        return text
    parts: list[str] = []
    cursor = 0
    for start, end, _ in spans:
        parts.append(text[cursor:start])
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts)


def _split_theme_head(head_text: str, head_label: str) -> str:
    """Validate `theme_head.html` and return the markup strictly before `</head>`."""
    normalized = head_text.replace("\r\n", "\n").replace("\r", "\n")
    open_m = _HEAD_OPEN_RX.search(normalized)
    close_m = _HEAD_CLOSE_RX.search(normalized)
    if not open_m or not close_m or close_m.start() < open_m.end():
        raise ValueError(f"{head_label} must contain a valid <head>...</head> block.")

    trailing = normalized[close_m.end() :]
    if trailing.strip():
        # Allow an empty `<body></body></html>` shell, reject any real body content so nothing gets silently dropped.
        body_open = _BODY_OPEN_RX.search(trailing)
        if body_open:
            after_body = trailing[body_open.end() :]
            after_body = _BODY_CLOSE_RX.sub("", after_body)
            after_body = _HTML_CLOSE_RX.sub("", after_body)
            after_body = _HTML_COMMENT_RX.sub("", after_body)
            if after_body.strip():
                raise ValueError(
                    f"{head_label} contains body content after </head>; keep theme_head.html to <!DOCTYPE html>...<head>...</head> only."
                )
        else:
            cleaned_tail = _HTML_CLOSE_RX.sub("", _HTML_COMMENT_RX.sub("", trailing))
            if cleaned_tail.strip():
                raise ValueError(f"{head_label} has unexpected content after </head>.")

    return normalized[: close_m.start()].rstrip()


def assemble_html_from_chunks(
    head_path: str | Path,
    plan_path: str | Path,
    out_draft_path: str | Path | None = None,
    *,
    repo_root: Path | None = None,
) -> Path:
    """Assemble `work/theme_head.html` + chunk section HTML files into `work/draft.html` with integrity checks."""
    root = _workspace_root(repo_root)
    safe_head = _resolve_workspace_input_file(
        head_path, "--head", max_bytes=MAX_CHUNK_TEXT_BYTES, repo_root=root
    )
    _, plan = _load_and_validate_plan(plan_path, root)

    total_pages: int = plan["total_pages"]
    chunks: list[dict[str, Any]] = plan["chunks"]
    head_prefix = _split_theme_head(safe_head.read_text(encoding="utf-8-sig"), str(head_path))

    errors: list[str] = []
    hoisted_styles: list[str] = []
    body_fragments: list[str] = []
    all_page_ids: list[int] = []

    for ch in chunks:
        cid = ch["id"]
        start_page: int = ch["start_page"]
        end_page: int = ch["end_page"]
        html_rel: str = ch["html_file"]
        md_rel: str = ch["md_file"]

        try:
            html_path = _resolve_workspace_input_file(
                html_rel, f"{cid} html_file", max_bytes=MAX_CHUNK_TEXT_BYTES, repo_root=root
            )
        except (FileNotFoundError, ValueError) as exc:
            errors.append(f"{cid} ({html_rel}): {exc}")
            continue

        raw_frag = html_path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
        inspector = _ChunkHtmlInspector(raw_frag)
        inspector.feed(raw_frag)
        inspector.close()
        inspector.finalize()

        if inspector.has_doctype or inspector.wrapper_tags:
            found = (["<!DOCTYPE>"] if inspector.has_doctype else []) + sorted(set(inspector.wrapper_tags))
            errors.append(
                f"{cid} ({html_rel}): must contain only <section id=\"pdf-page-N\"> fragments (found wrapper tags: {', '.join(found)})"
            )
        if inspector.unclosed_style:
            errors.append(f"{cid} ({html_rel}): unclosed <style> tag")
        if inspector.nested_pages:
            pairs = ", ".join(f"pdf-page-{inner} inside pdf-page-{outer}" for inner, outer in inspector.nested_pages)
            errors.append(f"{cid} ({html_rel}): nested page section(s) ({pairs}) — close </section> before starting next page")
        if inspector.unclosed_sections:
            errors.append(f"{cid} ({html_rel}): unclosed <section> for page(s) {inspector.unclosed_sections}")

        expected_pages = list(range(start_page, end_page + 1))
        seen_set = set(inspector.page_ids)
        dupes = sorted({p for p in inspector.page_ids if inspector.page_ids.count(p) > 1})
        missing = [p for p in expected_pages if p not in seen_set]
        extra = sorted(p for p in seen_set if p < start_page or p > end_page)

        if dupes:
            errors.append(f"{cid} ({html_rel}): duplicate pdf-page sections: {dupes}")
        if missing:
            errors.append(f"{cid} ({html_rel}): missing <section id=\"pdf-page-N\"> for page(s) {missing}")
        if extra:
            errors.append(f"{cid} ({html_rel}): unexpected pdf-page sections outside {start_page}-{end_page}: {extra}")
        if not dupes and not missing and not extra and inspector.page_ids != expected_pages:
            errors.append(
                f"{cid} ({html_rel}): pdf-page sections out of order (got {inspector.page_ids}, expected {expected_pages})"
            )

        # Cross-check per-page word counts against Phase 2 Markdown when available to catch truncation in Phase 3.
        md_path: Path | None = None
        try:
            md_path = _resolve_workspace_input_file(
                md_rel, f"{cid} md_file", max_bytes=MAX_CHUNK_TEXT_BYTES, repo_root=root
            )
        except FileNotFoundError:
            md_path = None
        except ValueError as exc:
            errors.append(f"{cid} ({md_rel}): {exc}")
            md_path = None

        if md_path is not None:
            md_pages, _ = _parse_md_pages(md_path.read_text(encoding="utf-8-sig"), cid, start_page, end_page)
            for pno in expected_pages:
                if pno not in md_pages or pno not in inspector.page_word_counts:
                    continue
                md_words = _count_md_comparable_words(md_pages[pno])
                if md_words < MIN_MD_WORDS_FOR_DROP_CHECK:
                    continue
                html_words = inspector.page_word_counts[pno]
                ratio = html_words / md_words
                if ratio < MIN_HTML_WORD_RATIO:
                    errors.append(
                        f"{cid} ({html_rel}, pdf-page-{pno}): severe content drop vs {md_rel} "
                        f"({html_words} HTML words vs {md_words} Markdown words, {ratio * 100:.1f}% < "
                        f"{int(MIN_HTML_WORD_RATIO * 100)}% minimum) — restore missing content before packaging."
                    )

        for _, _, style_block in inspector.style_spans:
            hoisted_styles.append(style_block.strip())

        body_clean = _strip_spans(raw_frag, inspector.style_spans).strip()
        body_fragments.append(body_clean)
        all_page_ids.extend(inspector.page_ids)

    expected_all = list(range(1, total_pages + 1))
    if not errors and all_page_ids != expected_all:
        errors.append(f"Assembled pages do not match 1..{total_pages} (got {len(all_page_ids)} pages).")

    if errors:
        bullet_list = "\n".join(f"  - {e}" for e in errors)
        raise ValueError(f"Chunk HTML assembly FAILED ({len(errors)} issue(s)):\n{bullet_list}")

    draft_target_raw = out_draft_path if out_draft_path is not None else plan.get("draft_html", "work/draft.html")
    safe_draft = _resolve_workspace_output_file(draft_target_raw, "draft HTML", repo_root=root)

    style_section = ("\n" + "\n".join(hoisted_styles)) if hoisted_styles else ""
    assembled = (
        f"{head_prefix}{style_section}\n"
        "</head>\n"
        "<body>\n"
        + "\n\n".join(body_fragments)
        + "\n</body>\n"
        "</html>\n"
    )
    safe_draft.parent.mkdir(parents=True, exist_ok=True)
    safe_draft.write_text(assembled, encoding="utf-8", newline="\n")

    print(f"Assembled {len(chunks)} chunks ({total_pages} pages) -> {_rel_posix(safe_draft, root)}")
    return safe_draft
