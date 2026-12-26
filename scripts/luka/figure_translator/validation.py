"""Input/path/spec validation, font lookup, image safety guards, and dependency checks."""

from __future__ import annotations

import importlib.util
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from image_ops import assert_safe_image_file
from path_guards import (
    _match_root,
    _norm_abs_str,
    _validate_non_fs_prefix,
    _walk_below_no_reparse,
    assert_local_no_unc_path,
    assert_safe_output_path,
    get_allowed_crop_input_roots,
    get_repo_root,
    is_reparse_point,
    resolve_safe_crop_input_file,
)

# Limits matching image_ops.py without importing PyMuPDF
MAX_IMAGE_FILE_BYTES = 50 * 1024 * 1024
MAX_IMAGE_PIXELS = 50_000_000
MAX_IMAGE_DIM = 16000
MAX_SPEC_JSON_BYTES = 10 * 1024 * 1024
MAX_SPEC_ITEMS = 1000

_VALID_ERASE_MODES = frozenset({"auto", "solid", "inpaint_dark", "inpaint_light", "inpaint_both", "none"})
_VALID_ALIGNS = frozenset({"left", "center", "right"})
_VALID_VALIGNS = frozenset({"top", "middle", "bottom"})
_VALID_OUT_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
# Tesseract language names joined by "+" (eng, chi_sim, eng+vie), at most 64 characters: never starts with "-".
_VALID_TESS_LANG_RE = re.compile(r"^(?=.{1,64}$)[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*$")

_FONT_CANDIDATES: dict[str, list[str]] = {
    "bold": [
        "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
        "/usr/share/fonts/truetype/inter/Inter-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ],
    "semibold": [
        "/usr/share/fonts/opentype/inter/Inter-SemiBold.otf",
        "/usr/share/fonts/truetype/inter/Inter-SemiBold.ttf",
        "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ],
    "medium": [
        "/usr/share/fonts/opentype/inter/Inter-Medium.otf",
        "/usr/share/fonts/truetype/inter/Inter-Medium.ttf",
        "/usr/share/fonts/opentype/inter/Inter-Regular.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
    "regular": [
        "/usr/share/fonts/opentype/inter/Inter-Regular.otf",
        "/usr/share/fonts/truetype/inter/Inter-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ],
}


_ITALIC_FONT_CANDIDATES: dict[str, list[str]] = {
    "bold": [
        "/usr/share/fonts/opentype/inter/Inter-BoldItalic.otf",
        "/usr/share/fonts/truetype/inter/Inter-BoldItalic.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-BoldItalic.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-BoldItalic.ttf",
    ],
    "semibold": [
        "/usr/share/fonts/opentype/inter/Inter-SemiBoldItalic.otf",
        "/usr/share/fonts/truetype/inter/Inter-SemiBoldItalic.ttf",
        "/usr/share/fonts/opentype/inter/Inter-BoldItalic.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf",
    ],
    "medium": [
        "/usr/share/fonts/opentype/inter/Inter-MediumItalic.otf",
        "/usr/share/fonts/truetype/inter/Inter-MediumItalic.ttf",
        "/usr/share/fonts/opentype/inter/Inter-Italic.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
    ],
    "regular": [
        "/usr/share/fonts/opentype/inter/Inter-Italic.otf",
        "/usr/share/fonts/truetype/inter/Inter-Italic.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Italic.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf",
    ],
}


_WIN_FONT_FILES: dict[tuple[str, bool], list[str]] = {
    ("bold", False): ["Inter-Bold.otf", "Inter-Bold.ttf", "NotoSans-Bold.ttf", "segoeuib.ttf", "arialbd.ttf", "calibrib.ttf", "tahomabd.ttf", "DejaVuSans-Bold.ttf"],
    ("semibold", False): ["Inter-SemiBold.otf", "Inter-SemiBold.ttf", "Inter-Bold.otf", "Inter-Bold.ttf", "seguisb.ttf", "segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"],
    ("medium", False): ["Inter-Medium.otf", "Inter-Medium.ttf", "Inter-Regular.otf", "Inter-Regular.ttf", "segoeui.ttf", "arial.ttf", "calibri.ttf", "tahoma.ttf", "DejaVuSans.ttf"],
    ("regular", False): ["Inter-Regular.otf", "Inter-Regular.ttf", "NotoSans-Regular.ttf", "segoeui.ttf", "arial.ttf", "calibri.ttf", "tahoma.ttf", "DejaVuSans.ttf"],
    ("bold", True): ["Inter-BoldItalic.otf", "Inter-BoldItalic.ttf", "NotoSans-BoldItalic.ttf", "segoeuiz.ttf", "arialbi.ttf", "calibriz.ttf", "DejaVuSans-BoldOblique.ttf"],
    ("semibold", True): ["Inter-SemiBoldItalic.otf", "Inter-SemiBoldItalic.ttf", "Inter-BoldItalic.otf", "Inter-BoldItalic.ttf", "seguisbi.ttf", "segoeuiz.ttf", "arialbi.ttf", "DejaVuSans-BoldOblique.ttf"],
    ("medium", True): ["Inter-MediumItalic.otf", "Inter-MediumItalic.ttf", "Inter-Italic.otf", "Inter-Italic.ttf", "segoeuii.ttf", "ariali.ttf", "calibrii.ttf", "DejaVuSans-Oblique.ttf"],
    ("regular", True): ["Inter-Italic.otf", "Inter-Italic.ttf", "NotoSans-Italic.ttf", "segoeuii.ttf", "ariali.ttf", "calibrii.ttf", "DejaVuSans-Oblique.ttf"],
}

_MAC_FONT_FILES: dict[tuple[str, bool], list[str]] = {
    ("bold", False): ["Inter-Bold.otf", "Inter-Bold.ttf", "NotoSans-Bold.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf", "HelveticaNeue.ttc", "SFNS.ttf"],
    ("semibold", False): ["Inter-SemiBold.otf", "Inter-SemiBold.ttf", "Inter-Bold.otf", "Inter-Bold.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf", "HelveticaNeue.ttc", "SFNS.ttf"],
    ("medium", False): ["Inter-Medium.otf", "Inter-Medium.ttf", "Inter-Regular.otf", "Inter-Regular.ttf", "Arial.ttf", "DejaVuSans.ttf", "HelveticaNeue.ttc", "SFNS.ttf"],
    ("regular", False): ["Inter-Regular.otf", "Inter-Regular.ttf", "NotoSans-Regular.ttf", "Arial.ttf", "DejaVuSans.ttf", "HelveticaNeue.ttc", "SFNS.ttf"],
    ("bold", True): ["Inter-BoldItalic.otf", "Inter-BoldItalic.ttf", "NotoSans-BoldItalic.ttf", "Arial Bold Italic.ttf", "DejaVuSans-BoldOblique.ttf", "HelveticaNeue.ttc"],
    ("semibold", True): ["Inter-SemiBoldItalic.otf", "Inter-SemiBoldItalic.ttf", "Inter-BoldItalic.otf", "Inter-BoldItalic.ttf", "Arial Bold Italic.ttf", "DejaVuSans-BoldOblique.ttf", "HelveticaNeue.ttc"],
    ("medium", True): ["Inter-MediumItalic.otf", "Inter-MediumItalic.ttf", "Inter-Italic.otf", "Inter-Italic.ttf", "Arial Italic.ttf", "DejaVuSans-Oblique.ttf", "HelveticaNeue.ttc"],
    ("regular", True): ["Inter-Italic.otf", "Inter-Italic.ttf", "NotoSans-Italic.ttf", "Arial Italic.ttf", "DejaVuSans-Oblique.ttf", "HelveticaNeue.ttc"],
}


def _platform_font_candidates(weight_key: str, *, italic: bool = False) -> list[str]:
    """Return OS-native font paths for Windows and macOS before falling back to Linux paths."""
    if sys.platform == "win32":
        dirs: list[str] = []
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app:
            dirs.append(os.path.join(local_app, "Microsoft", "Windows", "Fonts"))
        win_dir = (os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows").strip()
        if win_dir:
            dirs.append(os.path.join(win_dir, "Fonts"))
        names = _WIN_FONT_FILES.get((weight_key, italic), _WIN_FONT_FILES[("medium", italic)])
        return [os.path.join(d, name) for name in names for d in dirs]
    if sys.platform == "darwin":
        dirs = [
            os.path.expanduser("~/Library/Fonts"),
            "/Library/Fonts",
            "/System/Library/Fonts/Supplemental",
            "/System/Library/Fonts",
        ]
        names = _MAC_FONT_FILES.get((weight_key, italic), _MAC_FONT_FILES[("medium", italic)])
        return [f"{d.rstrip('/')}/{name}" for name in names for d in dirs]
    return []


def _resolve_font_path(weight: str = "medium", *, italic: bool = False) -> str:
    """Find an installed Vietnamese-capable sans-serif TrueType/OpenType font (Windows, macOS, or Linux)."""
    key = (weight or "medium").strip().lower()
    if key not in _FONT_CANDIDATES:
        key = "medium"
    linux_cands = _ITALIC_FONT_CANDIDATES[key] if italic else _FONT_CANDIDATES[key]
    for cand in (*_platform_font_candidates(key, italic=italic), *linux_cands):
        if os.path.isfile(cand):
            return cand
    # Fallback via fontconfig `fc-match` (Linux / macOS / MSYS2)
    fc_match = shutil.which("fc-match")
    if fc_match:
        slant_tag = ":italic" if italic else ""
        weight_tag = ":bold" if key in ("bold", "semibold") else ""
        pattern = f"sans-serif{weight_tag}{slant_tag}:lang=vi"
        try:
            out = subprocess.check_output(
                [fc_match, "-f", "%{file}", pattern],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
            ).strip()
            if out and os.path.isfile(out):
                return out
        except (OSError, subprocess.SubprocessError):
            pass
    if italic:
        for cand in (*_platform_font_candidates(key, italic=False), *_FONT_CANDIDATES[key]):
            if os.path.isfile(cand):
                return cand
    raise FileNotFoundError(
        f"No Vietnamese-capable sans-serif font found for weight='{weight}', italic={italic}. "
        "Install Inter, Noto Sans, DejaVu Sans, or a system Vietnamese sans-serif font."
    )


def _get_workspace_roots() -> list[str]:
    """Return canonical workspace roots (never expanded by user-supplied --spec or --out parents)."""
    root = get_repo_root()
    return get_allowed_crop_input_roots(json_dir=root, dest_dir=root)


def _resolve_workspace_output_file(
    out_path: Path | str,
    allowed_roots: list[str],
    *,
    label: str = "--out",
    expected_exts: frozenset[str],
) -> Path:
    """Confine an output file strictly inside the workspace with safe extension and no reparse points."""
    safe_out = assert_safe_output_path(out_path, label=label, is_directory=False)
    assert safe_out is not None
    norm_out = _norm_abs_str(safe_out)
    matched_root = _match_root(norm_out, allowed_roots)
    if not matched_root:
        raise ValueError(f"Path traversal blocked: {label} '{out_path}' resolves outside workspace ({norm_out})")
    if os.path.lexists(matched_root) and is_reparse_point(matched_root):
        raise ValueError(f"Blocked reparse point (symlink/junction) at workspace root: {matched_root}")
    if safe_out.suffix.lower() not in expected_exts:
        allowed_str = ", ".join(sorted(expected_exts))
        raise ValueError(f"Refusing invalid output file extension for {label} (expected one of {allowed_str}): {out_path}")
    return safe_out


def _resolve_workspace_spec_file(spec_path: Path | str, allowed_roots: list[str]) -> Path:
    """Confine `--spec` strictly inside the workspace, blocking symlinks, non-JSON files, and oversized payloads."""
    raw = str(spec_path or "").strip()
    if not raw:
        raise ValueError("--spec is required.")
    _validate_non_fs_prefix(raw, "--spec")
    assert_local_no_unc_path(raw, "--spec")
    abs_spec = _norm_abs_str(raw)
    matched_root = _match_root(abs_spec, allowed_roots)
    if not matched_root:
        raise ValueError(f"Path traversal blocked: --spec '{spec_path}' resolves outside workspace ({abs_spec})")
    if os.path.lexists(matched_root) and is_reparse_point(matched_root):
        raise ValueError(f"Blocked reparse point (symlink/junction) at workspace root: {matched_root}")

    if _walk_below_no_reparse(matched_root, abs_spec, "Blocked reparse point (symlink/junction) in --spec path"):
        raise FileNotFoundError(f"Spec JSON not found: {spec_path}")

    p = Path(abs_spec)
    if not p.is_file():
        raise FileNotFoundError(f"Spec JSON not found: {spec_path}")
    if p.suffix.lower() != ".json":
        raise ValueError(f"Refusing non-JSON --spec file (must end with '.json'): {spec_path}")
    size_bytes = p.stat().st_size
    if size_bytes > MAX_SPEC_JSON_BYTES:
        raise ValueError(
            f"Refusing oversized --spec file ({size_bytes:,} bytes > {MAX_SPEC_JSON_BYTES:,} byte limit): {spec_path}"
        )
    return p


def _check_safe_image(img_path: Path) -> None:
    """Check file size and image header dimensions before decoding pixels into memory."""
    assert_safe_image_file(img_path)


def _check_pil_header_before_decode(img_path: Path) -> None:
    """Fallback header-dimension check via Pillow (covers TIFF/PPM/JP2/EXIF-heavy JPEGs) before cv2.imread."""
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError:
        return
    try:
        with Image.open(img_path) as im:
            w, h = im.size
    except Image.DecompressionBombError as exc:
        raise ValueError(f"Refusing decompression-bomb / oversized image: {img_path}") from exc
    except (UnidentifiedImageError, OSError):
        return
    if w <= 0 or h <= 0 or max(w, h) > MAX_IMAGE_DIM or (w * h) > MAX_IMAGE_PIXELS:
        raise ValueError(
            f"Refusing decompression-bomb / oversized image ({w}x{h} = {w * h:,} px; "
            f"limit {MAX_IMAGE_DIM}px/edge, {MAX_IMAGE_PIXELS:,} px total): {img_path}"
        )


def _validate_rotation(rotate: Any) -> int:
    if isinstance(rotate, bool) or not isinstance(rotate, int):
        raise ValueError(f"Invalid --rotate value {rotate!r}; must be one of 0, 90, 180, 270 (clockwise degrees).")
    rot = rotate % 360
    if rot not in (0, 90, 180, 270):
        raise ValueError(f"Invalid --rotate value {rotate}; must be one of 0, 90, 180, 270 (clockwise degrees).")
    return rot


def _validate_finite_number(val: Any, field: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
        raise ValueError(f"Invalid numeric value for '{field}': {val!r}")
    return float(val)


def _validate_int_in_range(val: Any, field: str, lo: int, hi: int) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < lo or val > hi:
        raise ValueError(f"Invalid '{field}' value {val!r}; expected integer in {lo}..{hi}.")
    return val


def _validate_rgb(val: Any, field: str) -> list[int]:
    if not isinstance(val, (list, tuple)) or len(val) != 3:
        raise ValueError(f"Invalid RGB triple for '{field}': expected 3 numbers [r, g, b], got {val!r}")
    rgb: list[int] = []
    for ch in val:
        n = _validate_finite_number(ch, field)
        if n < 0 or n > 255:
            raise ValueError(f"RGB channel out of range (0..255) for '{field}': {val!r}")
        rgb.append(int(round(n)))
    return rgb


def _validate_box_structure(box: Any, field: str) -> None:
    if not isinstance(box, list) or len(box) != 4:
        raise ValueError(f"Expected 4-element box [x0, y0, x1, y1] for '{field}', got: {box!r}")
    for v in box:
        _validate_finite_number(v, field)


def _resolve_box_px(box: list[float], w: int, h: int) -> tuple[int, int, int, int]:
    if not isinstance(box, list) or len(box) != 4:
        raise ValueError(f"Expected 4-element box [x0, y0, x1, y1], got: {box}")
    vals = [_validate_finite_number(v, "box") for v in box]
    if all(0.0 <= v <= 1.0 for v in vals) and vals[2] <= 1.0 and vals[3] <= 1.0 and (vals[2] - vals[0]) <= 1.0:
        x0, y0, x1, y1 = int(round(vals[0] * w)), int(round(vals[1] * h)), int(round(vals[2] * w)), int(round(vals[3] * h))
    else:
        x0, y0, x1, y1 = int(round(vals[0])), int(round(vals[1])), int(round(vals[2])), int(round(vals[3]))
    x0, x1 = max(0, min(w, x0)), max(0, min(w, x1))
    y0, y1 = max(0, min(h, y0)), max(0, min(h, y1))
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"Invalid box coordinates {box} -> ({x0}, {y0}, {x1}, {y1})")
    return x0, y0, x1, y1


def _validate_spec_payload(spec: Any, spec_path: Path) -> tuple[int, list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate figure-translation spec structure and parameter bounds before decoding the image."""
    if not isinstance(spec, dict):
        raise ValueError(f"Figure translation spec must be a JSON object: {spec_path}")
    rot = _validate_rotation(spec.get("rotate", 0))

    items = spec.get("items")
    if items is None:
        items = []
    if not isinstance(items, list):
        raise ValueError(f"Spec 'items' must be a JSON array: {spec_path}")
    if len(items) > MAX_SPEC_ITEMS:
        raise ValueError(f"Spec 'items' exceeds safety limit ({len(items)} > {MAX_SPEC_ITEMS}): {spec_path}")

    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"Spec items[{idx}] must be a JSON object.")
        erase_raw = item.get("erase_box") if item.get("erase_box") is not None else item.get("box")
        if erase_raw is None:
            raise ValueError(f"Spec items[{idx}] missing 'erase_box' or 'box'.")
        _validate_box_structure(erase_raw, f"items[{idx}].erase_box")
        if item.get("draw_box") is not None:
            _validate_box_structure(item["draw_box"], f"items[{idx}].draw_box")
        if item.get("erase_mode") is not None:
            mode = str(item["erase_mode"]).strip().lower()
            if mode not in _VALID_ERASE_MODES:
                raise ValueError(
                    f"Invalid erase_mode '{item['erase_mode']}' in items[{idx}]; "
                    f"expected one of {sorted(_VALID_ERASE_MODES)}."
                )
        if item.get("bg_color") is not None:
            _validate_rgb(item["bg_color"], f"items[{idx}].bg_color")
        if item.get("color") is not None:
            _validate_rgb(item["color"], f"items[{idx}].color")
        min_sz = _validate_int_in_range(item["min_size"], f"items[{idx}].min_size", 1, 500) if item.get("min_size") is not None else None
        max_sz = _validate_int_in_range(item["max_size"], f"items[{idx}].max_size", 1, 500) if item.get("max_size") is not None else None
        if min_sz is not None and max_sz is not None and max_sz < min_sz:
            raise ValueError(f"Invalid font size bounds in items[{idx}]: max_size ({max_sz}) < min_size ({min_sz}).")
        if item.get("pad") is not None:
            _validate_int_in_range(item["pad"], f"items[{idx}].pad", 0, 100)
        if item.get("line_spacing") is not None:
            ls = _validate_finite_number(item["line_spacing"], f"items[{idx}].line_spacing")
            if ls < 0.5 or ls > 5.0:
                raise ValueError(f"Invalid line_spacing in items[{idx}]: {ls} (expected 0.5..5.0).")
        if item.get("align") is not None and str(item["align"]).strip().lower() not in _VALID_ALIGNS:
            raise ValueError(f"Invalid align '{item['align']}' in items[{idx}]; expected one of {sorted(_VALID_ALIGNS)}.")
        if item.get("valign") is not None and str(item["valign"]).strip().lower() not in _VALID_VALIGNS:
            raise ValueError(f"Invalid valign '{item['valign']}' in items[{idx}]; expected one of {sorted(_VALID_VALIGNS)}.")
        if item.get("angle") is not None:
            ang = _validate_finite_number(item["angle"], f"items[{idx}].angle")
            if ang < -360.0 or ang > 360.0:
                raise ValueError(f"Invalid angle in items[{idx}]: {ang} (expected -360..360 degrees).")
        if item.get("group") is not None:
            if not isinstance(item["group"], str) or len(item["group"].strip()) > 64:
                raise ValueError(f"Invalid group in items[{idx}]: expected a string (<= 64 chars).")
        if item.get("italic") is not None and not isinstance(item["italic"], bool):
            raise ValueError(f"Invalid italic in items[{idx}]: expected boolean true or false.")

    curved_items = spec.get("curved_items")
    if curved_items is None:
        curved_items = []
    if not isinstance(curved_items, list):
        raise ValueError(f"Spec 'curved_items' must be a JSON array: {spec_path}")
    if len(curved_items) > MAX_SPEC_ITEMS:
        raise ValueError(f"Spec 'curved_items' exceeds safety limit ({len(curved_items)} > {MAX_SPEC_ITEMS}): {spec_path}")

    needs_cairo = False
    for idx, c_item in enumerate(curved_items):
        if not isinstance(c_item, dict):
            raise ValueError(f"Spec curved_items[{idx}] must be a JSON object.")
        _validate_finite_number(c_item.get("cx"), f"curved_items[{idx}].cx")
        _validate_finite_number(c_item.get("cy"), f"curved_items[{idx}].cy")
        radius = _validate_finite_number(c_item.get("radius"), f"curved_items[{idx}].radius")
        if radius <= 0:
            raise ValueError(f"Invalid radius in curved_items[{idx}]: {radius} (must be > 0).")
        _validate_finite_number(c_item.get("center_angle_deg"), f"curved_items[{idx}].center_angle_deg")
        if c_item.get("font_size") is not None:
            fs = _validate_finite_number(c_item["font_size"], f"curved_items[{idx}].font_size")
            if fs <= 0 or fs > 500:
                raise ValueError(f"Invalid font_size in curved_items[{idx}]: {fs} (expected 0 < font_size <= 500).")
        if c_item.get("letter_spacing") is not None:
            _validate_finite_number(c_item["letter_spacing"], f"curved_items[{idx}].letter_spacing")
        if c_item.get("color") is not None:
            _validate_rgb(c_item["color"], f"curved_items[{idx}].color")
        if c_item.get("italic") is not None and not isinstance(c_item["italic"], bool):
            raise ValueError(f"Invalid italic in curved_items[{idx}]: expected boolean true or false.")
        if c_item.get("erase_arc") is not None:
            arc = c_item["erase_arc"]
            if not isinstance(arc, dict):
                raise ValueError(f"Spec curved_items[{idx}].erase_arc must be a JSON object.")
            r_in = _validate_finite_number(arc.get("r_in"), f"curved_items[{idx}].erase_arc.r_in")
            r_out = _validate_finite_number(arc.get("r_out"), f"curved_items[{idx}].erase_arc.r_out")
            if r_in < 0 or r_out <= r_in:
                raise ValueError(f"Invalid arc radii in curved_items[{idx}].erase_arc: require 0 <= r_in < r_out.")
            _validate_finite_number(arc.get("start_angle_deg"), f"curved_items[{idx}].erase_arc.start_angle_deg")
            _validate_finite_number(arc.get("end_angle_deg"), f"curved_items[{idx}].erase_arc.end_angle_deg")
            if arc.get("bg_color") is not None:
                _validate_rgb(arc["bg_color"], f"curved_items[{idx}].erase_arc.bg_color")
        if str(c_item.get("text", "")).strip():
            needs_cairo = True

    if needs_cairo and importlib.util.find_spec("cairo") is None:
        raise RuntimeError(
            "Spec contains 'curved_items' text, which requires optional dependency 'pycairo' (cairo), "
            "but PyCairo is not installed in this environment."
        )
    return rot, items, curved_items


def _rotate_bgr(img_bgr: Any, rotate: int) -> Any:
    import cv2

    rot = _validate_rotation(rotate)
    if rot == 90:
        return cv2.rotate(img_bgr, cv2.ROTATE_90_CLOCKWISE)
    if rot == 180:
        return cv2.rotate(img_bgr, cv2.ROTATE_180)
    if rot == 270:
        return cv2.rotate(img_bgr, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return img_bgr


def check_dependencies() -> dict[str, Any]:
    """Check availability of pure-image figure translation dependencies (no PyMuPDF)."""
    status: dict[str, Any] = {"ok": True, "missing": [], "optional_missing": []}
    for mod in ("cv2", "numpy", "PIL", "pytesseract"):
        try:
            __import__(mod)
            status[mod] = True
        except ImportError:
            status[mod] = False
            status["ok"] = False
            status["missing"].append(mod)

    tess = shutil.which("tesseract")
    status["tesseract_cli"] = bool(tess)
    if not tess:
        status["ok"] = False
        status["missing"].append("tesseract (CLI)")

    try:
        import cairo  # noqa: F401

        status["cairo"] = True
    except ImportError:
        status["cairo"] = False
        status["optional_missing"].append("pycairo (curved arc text)")

    try:
        from PIL import features

        status["pillow_raqm"] = bool(features.check("raqm"))
    except Exception:
        status["pillow_raqm"] = False

    try:
        status["font_regular"] = _resolve_font_path("regular")
        status["font_bold"] = _resolve_font_path("bold")
        status["font_italic"] = _resolve_font_path("regular", italic=True)
        status["font_bold_italic"] = _resolve_font_path("bold", italic=True)
    except FileNotFoundError:
        status["font_regular"] = None
        status["font_bold"] = None
        status["font_italic"] = None
        status["font_bold_italic"] = None
        status["ok"] = False
        status["missing"].append("Vietnamese sans-serif font")

    return status


__all__ = [
    "MAX_IMAGE_DIM",
    "MAX_IMAGE_FILE_BYTES",
    "MAX_IMAGE_PIXELS",
    "MAX_SPEC_ITEMS",
    "MAX_SPEC_JSON_BYTES",
    "_VALID_ALIGNS",
    "_VALID_ERASE_MODES",
    "_VALID_OUT_IMAGE_EXTS",
    "_VALID_TESS_LANG_RE",
    "_VALID_VALIGNS",
    "_check_pil_header_before_decode",
    "_check_safe_image",
    "_get_workspace_roots",
    "_resolve_box_px",
    "_resolve_font_path",
    "_resolve_workspace_output_file",
    "_resolve_workspace_spec_file",
    "_rotate_bgr",
    "_validate_box_structure",
    "_validate_finite_number",
    "_validate_int_in_range",
    "_validate_rgb",
    "_validate_rotation",
    "_validate_spec_payload",
    "assert_local_no_unc_path",
    "check_dependencies",
    "resolve_safe_crop_input_file",
]
