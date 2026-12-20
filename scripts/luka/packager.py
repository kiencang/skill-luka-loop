"""Step 4 packaging: embed local images as Base64, inject the MathJax link guard, the page-sized print script and the
CSP, run Auto-QA."""

from __future__ import annotations

import base64
import os
import re
import unicodedata
from pathlib import Path
from typing import Callable

from html_qa import run_html_qa_check
from mathjax_guard import inject_mathjax_link_guard
from output_paths import (
    assert_expected_output_extension,
    clean_dir_after_outputs,
    find_next_available_index,
    get_indexed_file_path,
    prepare_sanitized_output_path,
)
from path_guards import (
    assert_local_no_unc_path,
    assert_safe_output_path,
    is_reparse_point,
    resolve_safe_sub_image_path,
    validate_clean_dir,
)
from print_fit import PRINT_FIT_BODY, inject_print_fit
from reader_shell import inject_csp_meta, normalize_script_body, sub_outside_ignored

MAX_INPUT_HTML_BYTES = 256 * 1024 * 1024  # 256 MB sanity ceiling for raw input HTML

IMG_TAG_RX = re.compile(r'(?is)<img\b((?:[^>"\']|"[^"]*"|\'[^\']*\')*)>')
IMG_SRC_RX = re.compile(r'(?is)((?:^|\s)src\s*=\s*)(?:"([^"]*)"|\'([^\']*)\'|([^\s"\'=<>`]+))')
_EXT_IMG_RX = re.compile(r"(?i)^(?:data:|https?://)")
_LOCAL_OPT_EXT_RX = re.compile(r"(?i)\.(?:png|jpe?g)$")



_HTML_TITLE_RE = re.compile(r"(<title\b[^>]*>)(.*?)(</title>)", re.IGNORECASE | re.DOTALL)


def _normalize_html_title_ascii(html_text: str, fallback_stem: str = "document", max_len: int = 55) -> str:
    """Normalize <title> to clean, short ASCII (no diacritics) so browser/Canvas downloads get friendly filenames."""
    def _clean_title(raw: str) -> str:
        t = raw.replace("đ", "d").replace("Đ", "D")
        t = unicodedata.normalize("NFKD", t)
        t = "".join(ch for ch in t if unicodedata.category(ch) != "Mn")
        t = re.sub(r"[^A-Za-z0-9 -]+", " ", t)
        t = re.sub(r"\s+", " ", t).strip(" -")
        if len(t) > max_len:
            cut = t[:max_len]
            sp = cut.rfind(" ")
            if sp >= max(12, max_len // 2):
                cut = cut[:sp]
            t = cut.rstrip(" -")
        return t or fallback_stem

    return _HTML_TITLE_RE.sub(lambda m: f"{m.group(1)}{_clean_title(m.group(2))}{m.group(3)}", html_text, count=1)

def _get_img_src_value(src_match: re.Match[str]) -> str:
    if src_match.group(2) is not None:
        return src_match.group(2)
    if src_match.group(3) is not None:
        return src_match.group(3)
    return src_match.group(4) or ""


def embed_images_and_package(
    html_path: str | Path,
    optimize_image_bytes_fn: Callable[[Path, int, int], tuple[bytes, str, int]],
    out_html_path: str = "",
    quality: int = 95,
    max_width: int = 1400,
    clean_dir: str = "",
) -> Path:
    """Embed & optimize local images in memory, inject the MathJax link guard and print script, run Auto-QA, add the CSP."""
    if quality < 1 or quality > 100:
        raise ValueError(f"--jpeg-quality out of valid range (1..100): {quality}")
    if max_width < 0 or max_width > 10000:
        raise ValueError(f"MaxImageWidth out of valid range (0..10000): {max_width}")

    assert_local_no_unc_path(html_path, "--html")
    assert_local_no_unc_path(out_html_path, "--out")
    assert_local_no_unc_path(clean_dir, "--clean-dir")

    raw_in = str(html_path or "").strip()
    if not raw_in:
        raise FileNotFoundError(f"HTML file not found: {html_path}")
    if is_reparse_point(raw_in):
        raise ValueError(f"Refusing --html that is a symlink/junction (ReparsePoint): {html_path}")
    if not os.path.isfile(raw_in):
        raise FileNotFoundError(f"HTML file not found: {html_path}")
    abs_html = Path(os.path.abspath(raw_in))
    assert_local_no_unc_path(abs_html, "--html")
    html_sz = abs_html.stat().st_size
    if html_sz > MAX_INPUT_HTML_BYTES:
        raise ValueError(f"Refusing oversized HTML input ({html_sz:,} bytes > {MAX_INPUT_HTML_BYTES:,} byte limit): {abs_html}")
    base_dir = abs_html.parent
    content = abs_html.read_text(encoding="utf-8-sig")

    opt_cache: dict[str, tuple[str, int, int]] = {}
    stats = {"total": 0, "compressed": 0, "orig_bytes": 0, "final_bytes": 0}

    def _replace_src(src_match: re.Match[str]) -> str:
        prefix = src_match.group(1)
        rel = _get_img_src_value(src_match).strip()
        if not rel or _EXT_IMG_RX.match(rel):
            return src_match.group(0)
        if _LOCAL_OPT_EXT_RX.search(rel):
            img_path = resolve_safe_sub_image_path(base_dir, rel)
            if img_path is not None:
                key = str(img_path).lower()
                if key not in opt_cache:
                    out_bytes, mime, orig_len = optimize_image_bytes_fn(img_path, quality, max_width)
                    b64 = base64.b64encode(out_bytes).decode("ascii")
                    opt_cache[key] = (f"data:{mime};base64,{b64}", orig_len, len(out_bytes))
                data_uri, orig_len, final_len = opt_cache[key]
                stats["total"] += 1
                stats["orig_bytes"] += orig_len
                stats["final_bytes"] += final_len
                if final_len < orig_len:
                    stats["compressed"] += 1
                return f'{prefix}"{data_uri}"'
        return src_match.group(0)

    def _replace_img_tag(img_match: re.Match[str]) -> str:
        return "<img" + IMG_SRC_RX.sub(_replace_src, img_match.group(1)) + ">"

    updated, _ = sub_outside_ignored(content, IMG_TAG_RX, _replace_img_tag)

    updated, guard_injected = inject_mathjax_link_guard(updated)
    updated, print_fit_injected = inject_print_fit(updated)

    updated = updated.replace("\r\n", "\n").replace("\r", "\n")
    qa_scanner = run_html_qa_check(
        updated,
        skip_table_wrapper_check=True,
        allowed_inline_scripts=frozenset({normalize_script_body(PRINT_FIT_BODY)}),
        require_mathjax_guard=True,
        check_column_grids=True,
        check_typography=True,
    )
    updated = inject_csp_meta(
        updated,
        mathjax_srcs=qa_scanner.mathjax_srcs,
        inline_script_raw_bodies=qa_scanner.allowed_inline_script_raw_bodies,
    )

    has_explicit_out_html = bool(out_html_path and out_html_path.strip())
    if has_explicit_out_html:
        dest = prepare_sanitized_output_path(out_html_path, label="--out", expected_ext=".html")
        html_idx = find_next_available_index([dest])
        if html_idx > 1:
            dest = assert_safe_output_path(get_indexed_file_path(dest, html_idx), label="--out", is_directory=False)
            assert dest is not None
            print(f"Output collision avoided; auto-numbered -> {dest}")
    else:
        assert_expected_output_extension(abs_html, ".html", "--html", raw_display=raw_in)
        dest = assert_safe_output_path(abs_html, label="--out", is_directory=False)
        assert dest is not None

    # Validate --clean-dir before writing anything: a bad value must fail while output\ is still untouched.
    has_clean_dir = bool(clean_dir and clean_dir.strip())
    if has_clean_dir:
        validate_clean_dir(clean_dir, protected_paths=[dest])

    updated = _normalize_html_title_ascii(updated, fallback_stem=dest.stem)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(updated, encoding="utf-8", newline="\n")
    sz = dest.stat().st_size

    if stats["total"] > 0:
        saved_kb = round((stats["orig_bytes"] - stats["final_bytes"]) / 1024.0, 1)
        print(f"Optimized {stats['compressed']}/{stats['total']} images (Quality={quality}%, saved {saved_kb:,.1f} KB raw)")

    if guard_injected:
        print("Injected MathJax link guard (non-http(s)/mailto/# links in formulas are disabled)")
    if print_fit_injected:
        print("Injected page-sized print script (Ctrl+P prints each page at its on-screen size)")
    print(f"Embedded images into HTML -> {dest} ({sz:,} bytes)")

    if has_clean_dir:
        clean_dir_after_outputs(clean_dir, protected_paths=[dest])

    return dest
