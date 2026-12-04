"""Path confinement (`input/`, `work/`, `book-split/`), `-PlanOut` writer, and stdout compaction."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from path_guards import (
    _is_within_system_temp,
    _norm_abs_str,
    _path_key,
    _validate_non_fs_prefix,
    assert_local_no_unc_path,
    assert_safe_output_path,
    get_repo_root,
    is_reparse_point,
)

from . import constants
from .constants import MAX_PLAN_STDOUT_BYTES, MAX_PLAN_STDOUT_ITEMS

# skill-luka-loop port: split books go to Gemini's long-lived storage instead of Luka-Loop's `book-split/`.
BOOK_SPLIT_DIR = "artifacts/file_generation/ttl=63d/intermediate/book-split"

def _get_allowed_subdir_roots(subdir: str, repo_root: Path | None = None) -> list[str]:
    """Return canonical `<repo>/<subdir>` roots (plus `<CWD>/<subdir>` when CWD is inside system temp)."""
    roots: list[str] = []
    seen: set[str] = set()
    r_root = _norm_abs_str(repo_root if repo_root is not None else get_repo_root())
    if r_root:
        cand = _norm_abs_str(os.path.join(r_root, subdir))
        seen.add(_path_key(cand))
        roots.append(cand)

    cwd = _norm_abs_str(Path.cwd())
    if cwd and _is_within_system_temp(cwd):
        cwd_cand = _norm_abs_str(os.path.join(cwd, subdir))
        if _path_key(cwd_cand) not in seen:
            seen.add(_path_key(cwd_cand))
            roots.append(cwd_cand)
    return roots


def resolve_confined_input_pdf(
    raw_pdf_path: str | Path,
    *,
    repo_root: Path | None = None,
) -> Path:
    """Resolve a PDF strictly inside `<repo>/input/` (blocking traversal, UNC, ADS, symlinks, non-PDF)."""
    raw = str(raw_pdf_path or "").strip()
    if not raw:
        raise ValueError("-PdfPath is required.")
    _validate_non_fs_prefix(raw, "-PdfPath")
    assert_local_no_unc_path(raw, "-PdfPath")

    allowed_roots = _get_allowed_subdir_roots("input", repo_root=repo_root)
    abs_pdf = _norm_abs_str(raw)
    matched_root = None
    for root in allowed_roots:
        if _path_key(abs_pdf).startswith(_path_key(root) + os.sep):
            matched_root = root
            break
    if not matched_root:
        raise ValueError(
            f"Refusing --pdf outside 'input/' directory (only PDFs inside 'input/' may be split): {raw}"
        )

    if os.path.lexists(matched_root) and is_reparse_point(matched_root):
        raise ValueError(f"Blocked reparse point (symlink/junction) at input root: {matched_root}")

    rel = abs_pdf[len(matched_root) :].lstrip("\\/")
    probe = matched_root
    for seg in re.split(r"[\\/]+", rel):
        if not seg:
            continue
        probe = os.path.join(probe, seg)
        if not os.path.lexists(probe):
            raise FileNotFoundError(f"Input PDF file not found inside input/: {raw}")
        if is_reparse_point(probe):
            raise ValueError(f"Blocked reparse point (symlink/junction) in -PdfPath: {probe}")

    p = Path(abs_pdf)
    if not p.is_file():
        raise FileNotFoundError(f"Input PDF file not found: {raw}")
    if p.suffix.lower() != ".pdf":
        raise ValueError(f"Refusing non-PDF input file for -PdfPath: {raw}")
    return p


def resolve_confined_book_split_root(
    raw_out_dir: str | Path,
    *,
    repo_root: Path | None = None,
    create: bool = False,
) -> Path:
    """Resolve output root strictly inside `<repo>/<BOOK_SPLIT_DIR>/` (blocking escape and symlinks)."""
    raw = str(raw_out_dir or BOOK_SPLIT_DIR).strip() or BOOK_SPLIT_DIR
    _validate_non_fs_prefix(raw, "-OutDir")
    assert_local_no_unc_path(raw, "-OutDir")
    out_full = assert_safe_output_path(raw, label="-OutDir", is_directory=True)
    assert out_full is not None

    allowed_roots = _get_allowed_subdir_roots(BOOK_SPLIT_DIR, repo_root=repo_root)
    norm_out = _norm_abs_str(out_full)
    matched = False
    for root in allowed_roots:
        r_key = _path_key(root)
        o_key = _path_key(norm_out)
        if o_key == r_key or o_key.startswith(r_key + os.sep):
            matched = True
            break
    if not matched:
        raise ValueError(
            f"Refusing -OutDir outside '{BOOK_SPLIT_DIR}/' directory (split books must be written inside '{BOOK_SPLIT_DIR}/'): {raw}"
        )
    if create:
        out_full.mkdir(parents=True, exist_ok=True)
    return out_full


def resolve_confined_spec_json(
    raw_spec_path: str | Path,
    *,
    repo_root: Path | None = None,
) -> Path:
    """Resolve `-SpecJson` safely inside workspace (`work\\` or repo root / temp CWD), blocking traversal/symlinks."""
    raw = str(raw_spec_path or "").strip()
    if not raw:
        raise ValueError("-SpecJson is required.")
    _validate_non_fs_prefix(raw, "-SpecJson")
    assert_local_no_unc_path(raw, "-SpecJson")
    abs_spec = _norm_abs_str(raw)

    allowed_roots: list[str] = []
    r_root = _norm_abs_str(repo_root if repo_root is not None else get_repo_root())
    if r_root:
        allowed_roots.append(r_root)
    cwd = _norm_abs_str(Path.cwd())
    if cwd and _is_within_system_temp(cwd) and _path_key(cwd) not in [_path_key(a) for a in allowed_roots]:
        allowed_roots.append(cwd)

    matched_root = None
    for root in allowed_roots:
        if _path_key(abs_spec).startswith(_path_key(root) + os.sep):
            matched_root = root
            break
    if not matched_root:
        raise ValueError(f"Refusing -SpecJson outside workspace: {raw}")

    rel = abs_spec[len(matched_root) :].lstrip("\\/")
    probe = matched_root
    for seg in re.split(r"[\\/]+", rel):
        if not seg:
            continue
        probe = os.path.join(probe, seg)
        if not os.path.lexists(probe):
            raise FileNotFoundError(f"Spec JSON file not found: {raw}")
        if is_reparse_point(probe):
            raise ValueError(f"Blocked reparse point (symlink/junction) in -SpecJson: {probe}")
    p = Path(abs_spec)
    if not p.is_file():
        raise FileNotFoundError(f"Spec JSON file not found: {raw}")
    if p.suffix.lower() != ".json":
        raise ValueError(f"Refusing non-JSON -SpecJson file (must end with '.json'): {raw}")
    size_b = p.stat().st_size
    if size_b > constants.MAX_SPEC_JSON_BYTES:
        raise ValueError(
            f"Refusing oversized -SpecJson file ({size_b} bytes > {constants.MAX_SPEC_JSON_BYTES} byte limit): {raw}"
        )
    return p


def resolve_confined_work_plan_out(
    raw_plan_out: str | Path,
    *,
    repo_root: Path | None = None,
) -> Path:
    """Resolve `-PlanOut` strictly inside `<repo>/work/` as a `.json` file (blocking traversal/symlinks)."""
    raw = str(raw_plan_out or "").strip()
    if not raw:
        raise ValueError("-PlanOut path cannot be empty.")
    _validate_non_fs_prefix(raw, "-PlanOut")
    assert_local_no_unc_path(raw, "-PlanOut")
    out_full = assert_safe_output_path(raw, label="-PlanOut", is_directory=False)
    assert out_full is not None

    allowed_roots = _get_allowed_subdir_roots("work", repo_root=repo_root)
    norm_out = _norm_abs_str(out_full)
    matched = any(_path_key(norm_out).startswith(_path_key(root) + os.sep) for root in allowed_roots)
    if not matched:
        raise ValueError(
            f"Refusing --plan-out outside 'work/' directory (split plans must be written inside 'work/'): {raw}"
        )
    if out_full.suffix.lower() != ".json":
        raise ValueError(f"Refusing non-JSON -PlanOut file (must end with '.json'): {raw}")
    return out_full


def _write_plan_out_json(plan_path: Path, suggested_plan: list[dict[str, Any]]) -> None:
    """Write `{\"parts\": suggested_plan}` cleanly as UTF-8 LF inside `work\\`."""
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps({"parts": suggested_plan}, ensure_ascii=False, indent=2) + "\n"
    with plan_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    print(f"Wrote split plan -> {plan_path} ({len(suggested_plan)} parts)")


def _compact_items_for_stdout(
    items: list[dict[str, Any]],
    *,
    max_items: int = MAX_PLAN_STDOUT_ITEMS,
    max_bytes: int = MAX_PLAN_STDOUT_BYTES,
    head_keep: int = 25,
    tail_keep: int = 25,
) -> tuple[list[dict[str, Any]], bool]:
    """Return full list within limits; otherwise emit head + tail + uncertain/subdivided entries under max_bytes."""
    if not items:
        return [], False
    raw_bytes = len(json.dumps(items, ensure_ascii=False, indent=2).encode("utf-8"))
    if len(items) <= max_items and raw_bytes <= max_bytes:
        return items, False

    n = len(items)
    priority_indices: list[int] = []
    seen: set[int] = set()

    def _add(idx: int) -> None:
        if 0 <= idx < n and idx not in seen:
            seen.add(idx)
            priority_indices.append(idx)

    for i, it in enumerate(items):
        if it.get("confidence") in ("low", "medium"):
            _add(i)
    for i in range(min(head_keep, n)):
        _add(i)
    for i in range(max(0, n - tail_keep), n):
        _add(i)
    for i, it in enumerate(items):
        if it.get("auto_subdivided"):
            _add(i)

    chosen: list[int] = []
    used_bytes = 4
    sanitized_by_idx: dict[int, dict[str, Any]] = {}
    for idx in priority_indices:
        item = items[idx]
        item_bytes = len(json.dumps(item, ensure_ascii=False, indent=2).encode("utf-8")) + 4
        if item_bytes > max_bytes:
            # Cap oversized string fields on a copy so no single entry can bypass MAX_PLAN_STDOUT_BYTES
            trimmed = dict(item)
            for k in ("title", "name", "label"):
                if isinstance(trimmed.get(k), str) and len(trimmed[k]) > constants.MAX_BOOKMARK_TITLE_CHARS:
                    trimmed[k] = trimmed[k][: constants.MAX_BOOKMARK_TITLE_CHARS].rstrip()
            sanitized_by_idx[idx] = trimmed
            item_bytes = len(json.dumps(trimmed, ensure_ascii=False, indent=2).encode("utf-8")) + 4
        if chosen and used_bytes + item_bytes > max_bytes:
            continue
        if not chosen and item_bytes > max_bytes:
            continue
        chosen.append(idx)
        used_bytes += item_bytes
    chosen.sort()
    return [sanitized_by_idx.get(i, items[i]) for i in chosen], True


_BOOK_JSON_MARKERS: dict[str, tuple[str, str]] = {
    "BOOK INSPECT": ("=== BOOK INSPECT JSON START ===", "=== BOOK INSPECT JSON END ==="),
    "BOOK RESOLVE": ("=== BOOK RESOLVE JSON START ===", "=== BOOK RESOLVE JSON END ==="),
}


def _print_book_json(tag: str, payload: dict[str, Any]) -> None:
    start_marker, end_marker = _BOOK_JSON_MARKERS[tag]
    print(start_marker)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    print(end_marker)
