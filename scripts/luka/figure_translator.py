"""Pure-image figure label OCR, erase/inpainting, and Vietnamese overlay (zero PyMuPDF dependency).

Uses Tesseract OCR (`pytesseract`), OpenCV (`cv2`), NumPy, Pillow (with libraqm), and optional PyCairo
for curved arc labels. Designed for agent-in-the-loop figure localization (`ocr` -> edit spec -> `apply`).
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import unicodedata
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

# Tesseract page-segmentation modes of the whole-image passes of `ocr` when --psm is not given.
DEFAULT_PSMS = (3, 11)
# Re-read crops are scaled so their text is about this tall (px), the size Tesseract reads best.
REREAD_TEXT_HEIGHT = 36
# Ceiling (s) for one Tesseract run. A pass over a figure takes about 1-2 s (4-13 s for all passes of one image), so
# only a pathological image gets near it; pytesseract then kills the process and that pass is skipped.
TESSERACT_TIMEOUT_S = 60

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


def _resolve_font_path(weight: str = "medium", *, italic: bool = False) -> str:
    """Find an installed Vietnamese-capable sans-serif TrueType/OpenType font."""
    key = (weight or "medium").strip().lower()
    if key not in _FONT_CANDIDATES:
        key = "medium"
    if italic:
        for cand in _ITALIC_FONT_CANDIDATES[key]:
            if os.path.isfile(cand):
                return cand
    else:
        for cand in _FONT_CANDIDATES[key]:
            if os.path.isfile(cand):
                return cand
    # Fallback via fontconfig `fc-match`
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
        for cand in _FONT_CANDIDATES[key]:
            if os.path.isfile(cand):
                return cand
    raise FileNotFoundError(
        f"No Vietnamese-capable sans-serif font found for weight='{weight}', italic={italic}. "
        "Install Inter, Noto Sans, or DejaVu Sans."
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


def _estimate_box_appearance(img_bgr: Any, x0: int, y0: int, x1: int, y1: int) -> dict[str, Any]:
    """Estimate background colour, text colour and polarity from the core of the box.

    The core (the box minus a thin inset) is used instead of the box border: a box drawn around a label inside a
    coloured pill or badge often reaches past the pill onto the page around it, and that border would be taken for
    the background. Text strokes are a minority of the core, so the median core colour is the background.
    """
    import cv2
    import numpy as np

    h, w = img_bgr.shape[:2]
    x0, x1 = max(0, min(w, x0)), max(0, min(w, x1))
    y0, y1 = max(0, min(h, y0)), max(0, min(h, y1))
    roi = img_bgr[y0:y1, x0:x1]
    if roi.size == 0:
        return {"bg_uniform": True, "bg_bgr": [255, 255, 255], "fg_bgr": [17, 24, 39], "fg_mode": "dark_on_light"}

    rh, rw = roi.shape[:2]
    iy, ix = max(1, rh // 8), max(1, rw // 25)
    core = roi[iy : rh - iy, ix : rw - ix] if (rh > 2 * iy + 2 and rw > 2 * ix + 2) else roi
    core_px = core.reshape(-1, 3).astype(np.float32)
    bg = np.median(core_px, axis=0)
    bg_bgr = [int(round(v)) for v in bg]

    gray = cv2.cvtColor(core, cv2.COLOR_BGR2GRAY).reshape(-1).astype(np.float32)
    bg_lum = float(0.114 * bg[0] + 0.587 * bg[1] + 0.299 * bg[2])
    delta = gray - bg_lum
    # RMS per-channel colour distance equals |delta| on grayscale and also detects equal-luminance coloured text.
    cdist_rms = np.linalg.norm(core_px - bg, axis=1) / 1.7320508
    contrast = np.maximum(np.abs(delta), cdist_rms)
    text = contrast > 40.0
    chromatic = False
    if np.any(text):
        fg_mode = "light_on_dark" if float(np.mean(delta[text])) > 0 else "dark_on_light"
        strong = contrast >= 0.6 * float(np.max(contrast))
        fg_bgr = [int(round(v)) for v in np.median(core_px[strong], axis=0)]
        fg_lum = 0.114 * fg_bgr[0] + 0.587 * fg_bgr[1] + 0.299 * fg_bgr[2]
        fg_crms = float(np.linalg.norm(np.array(fg_bgr, dtype=np.float32) - bg)) / 1.7320508
        chromatic = fg_crms > 40.0 and abs(fg_lum - bg_lum) < 40.0
    else:
        fg_mode = "light_on_dark" if bg_lum < 128 else "dark_on_light"
        fg_bgr = [255, 255, 255] if fg_mode == "light_on_dark" else [39, 24, 17]
    plain = contrast <= 25.0
    plain_count = int(np.count_nonzero(plain))
    bg_std = float(np.max(np.std(core_px[plain], axis=0))) if plain_count > 4 else 0.0
    plain_ratio = plain_count / max(1, len(core_px))

    return {
        "bg_uniform": bg_std < 10.0 and plain_ratio >= 0.55,
        "bg_std": bg_std,
        "bg_bgr": bg_bgr,
        "fg_bgr": fg_bgr,
        "fg_mode": fg_mode,
        "chromatic": chromatic,
    }


Box = tuple[int, int, int, int]


def _keep_reading(text: str, conf: float) -> bool:
    """A reading counts as a label when Tesseract is sure of it, or fairly sure of a longer one.

    Drawings read as text (an animal, a leaf vein, an arrow head) come out as one to three characters at middling
    confidence, so short readings need a high confidence; a row of identical shapes (arrows, hatching) comes out as
    one character repeated, which no label is.
    """
    n = sum(ch.isalnum() for ch in text)
    if _repeated(text):
        return False
    return n >= 2 and (conf >= 85 or (n >= 4 and conf >= 70))


def _repeated(text: str) -> bool:
    """One character four or more times ("444444"): a row of identical shapes (arrows, hatching), not a word."""
    chars = [ch.lower() for ch in text if ch.isalnum()]
    return len(chars) >= 4 and len(set(chars)) == 1


def _weak(word: tuple[Box, str, float]) -> bool:
    """A token that may be a stroke of the drawing: unsure, or under two letters/digits. It cannot join two labels."""
    return word[2] < 60 or sum(ch.isalnum() for ch in word[1]) < 2 or _repeated(word[1])


def _stray(word: tuple[Box, str, float]) -> bool:
    """A token at the end of a label that is most likely a stroke: trimmed. A sure single letter ("W boson") stays."""
    n = sum(ch.isalnum() for ch in word[1])
    return word[2] < 60 or n == 0 or (n == 1 and word[2] < 80) or _repeated(word[1])


_LINE_GLYPHS = "<>|—_=~"


def _strip_line_glyphs(word: tuple[Box, str, float]) -> tuple[Box, str, float]:
    """Cut an arrow or line read into the end of a word ("<—Inversion") off its text and, pro rata, its box."""
    box, text, conf = word
    core = text.strip(_LINE_GLYPHS)
    if not core or core == text:
        return word
    lead = len(text) - len(text.lstrip(_LINE_GLYPHS))
    trail = len(text) - len(text.rstrip(_LINE_GLYPHS))
    per_char = (box[2] - box[0]) / len(text)
    return (box[0] + round(lead * per_char), box[1], box[2] - round(trail * per_char), box[3]), core, conf


def _split_at_gaps(words: list[tuple[Box, str, float]]) -> list[list[tuple[Box, str, float]]]:
    """Split one line of words into labels and trim stroke tokens off each label's ends.

    A gap wider than 1.5 text heights between sure tokens separates two labels in a row; unsure tokens between
    them (a drawing read as "fe)") do not bridge it, so two labels are not read as one across a picture.
    """
    words = sorted((_strip_line_glyphs(wd) for wd in words), key=lambda wd: wd[0][0])
    heights = sorted(wd[0][3] - wd[0][1] for wd in words)
    height = heights[len(heights) // 2]
    segments: list[list[tuple[Box, str, float]]] = [[]]
    last_sure: Box | None = None
    for wd in words:
        if segments[-1] and wd[0][0] - segments[-1][-1][0][2] > 1.5 * height:
            segments.append([])
            last_sure = None
        if not _weak(wd):
            if last_sure is not None and wd[0][0] - last_sure[2] > 1.5 * height:
                segments.append([])
            last_sure = wd[0]
        segments[-1].append(wd)
    out = []
    for seg in segments:
        while len(seg) > 1 and _stray(seg[0]):
            seg = seg[1:]
        while len(seg) > 1 and _stray(seg[-1]):
            seg = seg[:-1]
        out.append(seg)
    return out


def _is_vertical_segment(segment: list[tuple[Box, str, float]]) -> bool:
    """True when multi-word tokens from Tesseract are stacked vertically along y (e.g., 90-deg vertical labels)."""
    if len(segment) < 2:
        return False
    x0 = min(wd[0][0] for wd in segment)
    y0 = min(wd[0][1] for wd in segment)
    x1 = max(wd[0][2] for wd in segment)
    y1 = max(wd[0][3] for wd in segment)
    if (y1 - y0) <= (x1 - x0):
        return False
    tall_words = sum(1 for wd in segment if (wd[0][3] - wd[0][1]) > (wd[0][2] - wd[0][0]))
    return tall_words >= (len(segment) + 1) // 2


def _reading(segment: list[tuple[Box, str, float]], pass_tag: str) -> dict[str, Any]:
    """Build a line reading from word tokens without letting a single bloated word inflate the line's y-span."""
    seg = segment
    vertical = _is_vertical_segment(seg)
    if not vertical and len(seg) >= 3:
        heights = sorted(wd[0][3] - wd[0][1] for wd in seg)
        med_h = heights[len(heights) // 2]
        normal = [wd for wd in seg if (wd[0][3] - wd[0][1]) <= 1.6 * med_h and not _weak(wd)]
        if len(normal) >= 2:
            ny0 = min(wd[0][1] for wd in normal)
            ny1 = max(wd[0][3] for wd in normal)
            # Drop detached weak/stray noise tokens sitting completely outside the line's vertical band.
            cleaned = [wd for wd in seg if not (_weak(wd) and (wd[0][3] < ny0 or wd[0][1] > ny1))]
            if cleaned:
                seg = cleaned
            return {
                "text": " ".join(wd[1] for wd in seg),
                "box": [min(wd[0][0] for wd in seg), ny0, max(wd[0][2] for wd in seg), ny1],
                "conf": round(sum(wd[2] for wd in seg) / len(seg), 1),
                "pass": pass_tag,
            }
    return {
        "text": " ".join(wd[1] for wd in seg),
        "box": [min(wd[0][0] for wd in seg), min(wd[0][1] for wd in seg),
                max(wd[0][2] for wd in seg), max(wd[0][3] for wd in seg)],
        "conf": round(sum(wd[2] for wd in seg) / len(seg), 1),
        "pass": pass_tag,
    }


def _ocr_data(img: Any, lang: str, config: str) -> dict[str, Any] | None:
    """pytesseract.image_to_data as a dict, or None when the run passed TESSERACT_TIMEOUT_S and was stopped."""
    import pytesseract

    try:
        return pytesseract.image_to_data(
            img, lang=lang, config=config, output_type=pytesseract.Output.DICT, timeout=TESSERACT_TIMEOUT_S
        )
    except RuntimeError as exc:  # pytesseract: "Tesseract process timeout", after killing the process
        if "timeout" not in str(exc).lower():
            raise
        return None


def _tesseract_pass(
    img: Any, lang: str, psm: int, min_conf: float, pass_tag: str
) -> tuple[list[Box], list[dict[str, Any]]] | None:
    """OCR a whole image: every word box found (proposals for the re-read) and the line readings; None on timeout."""
    data = _ocr_data(img, lang, f"--psm {int(psm)}")
    if data is None:
        return None
    boxes: list[Box] = []
    grouped: dict[tuple[int, int, int], list[tuple[Box, str, float]]] = {}
    for i in range(len(data["text"])):
        txt = (data["text"][i] or "").strip()
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if not txt or conf < 0 or not any(ch.isalnum() for ch in txt):
            continue
        x, y = int(data["left"][i]), int(data["top"][i])
        box = (x, y, x + int(data["width"][i]), y + int(data["height"][i]))
        boxes.append(box)
        if conf >= min_conf:
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            grouped.setdefault(key, []).append((box, txt, conf))
    readings = [_reading(seg, pass_tag) for words in grouped.values() for seg in _split_at_gaps(words)]
    return boxes, readings


def _stroke_boxes(binary: Any, img_h: int) -> list[Box]:
    """Character-sized dark components of a black-on-white image: text that page layout analysis may skip."""
    import cv2

    _n, _labels, stats, _c = cv2.connectedComponentsWithStats(255 - binary, connectivity=8)
    out: list[Box] = []
    for x, y, w, h, area in stats[1:]:
        if 6 <= h <= max(32, 0.08 * img_h) and w <= 3 * h and area >= 0.1 * w * h and w * h <= 6000:
            out.append((int(x), int(y), int(x + w), int(y + h)))
    return out


def _group_into_lines(boxes: list[Box], gap_k: float) -> list[tuple[Box, int]]:
    """Join boxes that sit side by side on one text line; return (line box, number of pieces)."""
    boxes = sorted(set(boxes))
    parent = list(range(len(boxes)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(boxes):
        ha = a[3] - a[1]
        for j in range(i + 1, len(boxes)):
            b = boxes[j]
            if b[0] - a[2] > gap_k * max(ha, 8):
                break
            hb = b[3] - b[1]
            overlap = min(a[3], b[3]) - max(a[1], b[1])
            if overlap >= 0.5 * min(ha, hb) and max(ha, hb) <= 1.6 * min(ha, hb) and b[0] - a[2] <= gap_k * max(ha, hb):
                parent[find(j)] = find(i)
    groups: dict[int, list[Box]] = {}
    for i, b in enumerate(boxes):
        groups.setdefault(find(i), []).append(b)
    out: list[tuple[Box, int]] = []
    for g in groups.values():
        box = (min(b[0] for b in g), min(b[1] for b in g), max(b[2] for b in g), max(b[3] for b in g))
        median_h = sorted(b[3] - b[1] for b in g)[len(g) // 2]
        if len(g) > 1 and box[3] - box[1] > 1.8 * median_h:
            out += [(b, 1) for b in g]  # chained down a drawing between labels: keep the pieces apart
        else:
            out.append((box, len(g)))
    return out


def _prepare_crop(gray: Any, box: Box) -> tuple[Any, tuple[int, int, float]]:
    """Crop a line with a margin, scale its text to REREAD_TEXT_HEIGHT and binarize it to black on white.

    Otsu inside the crop separates text from a coloured badge or band that defeats a whole-image threshold.
    """
    import cv2
    import numpy as np

    x0, y0, x1, y1 = box
    h_img, w_img = gray.shape[:2]
    pad = max(3, int(0.35 * (y1 - y0)))
    cx0, cy0, cx1, cy1 = max(0, x0 - pad), max(0, y0 - pad), min(w_img, x1 + pad), min(h_img, y1 + pad)
    scale = min(4.0, max(1.0, REREAD_TEXT_HEIGHT / max(1, y1 - y0)))
    crop = cv2.resize(gray[cy0:cy1, cx0:cx1], None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    _t, binary = cv2.threshold(crop, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    border = np.concatenate([binary[0], binary[-1], binary[:, 0], binary[:, -1]])
    if float(np.mean(border)) < 128:  # the background is the dark class: light text
        binary = 255 - binary
    return binary, (cx0, cy0, scale)


def _reread_lines(gray: Any, cands: list[Box], lang: str, timeouts: list[str]) -> list[dict[str, Any]]:
    """Re-read every candidate line on its own crop; the crops share a few mosaic images to save Tesseract runs.

    A mosaic whose Tesseract run times out is skipped (its lines keep the readings of the whole-image passes) and
    noted in `timeouts`.
    """
    import numpy as np

    crops = [_prepare_crop(gray, c) for c in cands]
    words: list[list[tuple[Box, str, float, tuple[int, int, int]]]] = [[] for _ in cands]
    margin = 30
    width = min(4000, max((c[0].shape[1] for c in crops), default=0) + 2 * margin)
    i = 0
    while i < len(crops):
        placed: list[tuple[int, int]] = []  # (top in mosaic, crop index)
        y = margin
        while i < len(crops) and y < 12000:
            placed.append((y, i))
            y += crops[i][0].shape[0] + margin
            i += 1
        mosaic = np.full((y, width), 255, np.uint8)
        for top, idx in placed:
            b = crops[idx][0][:, : width - 2 * margin]
            mosaic[top : top + b.shape[0], margin : margin + b.shape[1]] = b
        data = _ocr_data(mosaic, lang, "--psm 6")
        if data is None:
            timeouts.append(f"re-read of {len(placed)} line(s)")
            continue
        for k in range(len(data["text"])):
            txt = (data["text"][k] or "").strip()
            if not txt:
                continue
            cy = data["top"][k] + data["height"][k] / 2
            for top, idx in placed:
                crop_h, crop_w = crops[idx][0].shape[:2]
                if top <= cy < top + crop_h:
                    cx0, cy0, sc = crops[idx][1]
                    cx1 = cx0 + crop_w / sc
                    cy1 = cy0 + crop_h / sc
                    rx0 = max(cx0, cx0 + (data["left"][k] - margin) / sc)
                    ry0 = max(cy0, cy0 + (data["top"][k] - top) / sc)
                    rx1 = min(cx1, cx0 + (data["left"][k] + data["width"][k] - margin) / sc)
                    ry1 = min(cy1, cy0 + (data["top"][k] + data["height"][k] - top) / sc)
                    if rx1 > rx0 and ry1 > ry0:
                        box = (int(rx0), int(ry0), int(rx1), int(ry1))
                        key = (data["block_num"][k], data["par_num"][k], data["line_num"][k])
                        words[idx].append((box, txt, float(data["conf"][k]), key))
                    break

    out: list[dict[str, Any]] = []
    for cand, found in zip(cands, words):
        cand_h = max(1, cand[3] - cand[1])
        slack = 0.3 * cand_h

        def inside(b: Box, c: Box = cand, m: float = slack) -> bool:
            return c[0] - m <= (b[0] + b[2]) / 2 <= c[2] + m and c[1] - m <= (b[1] + b[3]) / 2 <= c[3] + m

        # Tightly stacked paragraphs bleed neighboring lines into the 0.35*h crop pad; when --psm 6 bloats
        # a word's vertical span far beyond the candidate height, clamp it back to the candidate's y-span
        # so the re-read cannot swallow the neighboring line during merge.
        max_word_h = max(cand_h + 6, 1.45 * cand_h)
        lines: dict[tuple[int, int, int], list[tuple[Box, str, float]]] = {}
        for box, txt, conf, key in found:
            if conf >= 40 and any(ch.isalnum() for ch in txt) and inside(box):
                if (box[3] - box[1]) > max_word_h:
                    box = (box[0], max(box[1], cand[1]), box[2], min(box[3], cand[3]))
                    if box[3] <= box[1]:
                        continue
                lines.setdefault(key, []).append((box, txt, conf))
        for line in lines.values():
            heights = sorted(wd[0][3] - wd[0][1] for wd in line)
            line = [wd for wd in line if wd[0][3] - wd[0][1] <= 1.6 * heights[len(heights) // 2]]
            out += [_reading(seg, "reread") for seg in _split_at_gaps(line)]
    return out


def _same_place(a: list[int], b: list[int]) -> bool:
    """Two readings of one label: they overlap across most of the smaller box, both across and down."""
    ix = min(a[2], b[2]) - max(a[0], b[0])
    iy = min(a[3], b[3]) - max(a[1], b[1])
    if ix <= 0 or iy <= 0:
        return False
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return iy >= 0.5 * min(a[3] - a[1], b[3] - b[1]) and ix * iy >= 0.4 * smaller


def ocr_figure(
    img_path: Path,
    out_json: Path,
    *,
    rotate: int = 0,
    lang: str = "eng",
    psm: int | None = None,
    min_conf: float = 30.0,
) -> Path:
    """Find and read the text labels of a figure PNG and write their boxes to JSON.

    Stage 1 reads the whole image (grey and inverted, page modes DEFAULT_PSMS; locally binarized, sparse mode) and
    collects every word box, plus character-sized strokes where no word was found. Stage 2 groups those into
    candidate lines and re-reads each on its own binarized, scaled crop: labels on coloured bands and badges that
    page layout analysis skips are read there, half-read labels are read in full, and boxes shrink to the text.
    Readings of both stages that pass _keep_reading compete per place; the one with more confident text wins.
    """
    assert_local_no_unc_path(img_path, "--img")
    allowed_roots = _get_workspace_roots()
    safe_out = _resolve_workspace_output_file(
        out_json, allowed_roots, label="--out", expected_exts=frozenset({".json"})
    )
    safe_in = resolve_safe_crop_input_file(str(img_path), allowed_roots)
    _check_safe_image(safe_in)
    rot = _validate_rotation(rotate)
    if not isinstance(lang, str) or not _VALID_TESS_LANG_RE.fullmatch(lang.strip()):
        raise ValueError(f"Invalid --lang value {lang!r}; expected Tesseract language code (e.g. 'eng').")
    lang = lang.strip()
    if psm is not None:
        _validate_int_in_range(psm, "--psm", 0, 13)
    min_conf_val = _validate_finite_number(min_conf, "--min-conf")
    if min_conf_val < 0.0 or min_conf_val > 100.0:
        raise ValueError(f"--min-conf must be between 0 and 100 (got {min_conf})")
    min_conf = min_conf_val
    _check_pil_header_before_decode(safe_in)

    import cv2

    # Tesseract's OpenMP threads gain nothing on figure-sized images and stall badly when several runs share the CPU.
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")

    img_bgr = cv2.imread(str(safe_in), cv2.IMREAD_COLOR)
    if img_bgr is None:
        raise ValueError(f"Could not decode image: {safe_in}")
    h, w = img_bgr.shape[:2]
    if max(w, h) > MAX_IMAGE_DIM or (w * h) > MAX_IMAGE_PIXELS:
        raise ValueError(f"Refusing oversized image ({w}x{h}): {safe_in}")

    img_bgr = _rotate_bgr(img_bgr, rot)
    h, w = img_bgr.shape[:2]

    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    inv = 255 - gray
    # Local thresholds turn dark text on a coloured band (and, inverted, light text on a dark one) into black on white.
    bin_dark = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 12)
    bin_light = cv2.adaptiveThreshold(inv, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 12)

    psms = (int(psm),) if psm is not None else DEFAULT_PSMS
    word_boxes: list[Box] = []
    readings: list[dict[str, Any]] = []
    passes = [(f"{tag}/psm{m}", src, m) for m in psms for tag, src in (("normal", gray), ("inverted", inv))]
    sparse = 11 if psm is None else int(psm)
    passes += [(f"binary/psm{sparse}", bin_dark, sparse), (f"binary-inverted/psm{sparse}", bin_light, sparse)]
    timeouts: list[str] = []
    for tag, src, mode in passes:
        result = _tesseract_pass(src, lang, mode, min_conf, tag)
        if result is None:
            timeouts.append(tag)
            continue
        boxes, found = result
        word_boxes += boxes
        readings += found
    if len(timeouts) == len(passes):
        raise RuntimeError(
            f"Tesseract timed out (over {TESSERACT_TIMEOUT_S} s per run) on every pass of {safe_in.name}; "
            "leave this figure untranslated and keep its labels in the caption."
        )

    # Drop giant drawing-sized Tesseract boxes (both tall and wide, e.g. a full-figure polygon misread
    # as a low-confidence word) so they cannot waste re-read crops or suppress real text underneath.
    max_box_h = max(80, int(0.25 * h))
    max_box_w = max(80, int(0.25 * w))
    word_boxes = [box for box in word_boxes if not (box[3] - box[1] > max_box_h and box[2] - box[0] > max_box_w)]
    lines = [
        box
        for box, _n in _group_into_lines(word_boxes, 0.9)
        if box[3] - box[1] >= 7
        and box[2] - box[0] >= 10
        and not (box[3] - box[1] > max_box_h and box[2] - box[0] > max_box_w)
    ]

    # Only skip stroke-candidate discovery where Stage 1 already produced a valid high-confidence reading;
    # low-confidence drawing noise boxes (which fail _keep_reading anyway) must never blind Stage 2 to real text.
    kept_stage1_boxes = [
        r["box"]
        for r in readings
        if _keep_reading(r["text"], r["conf"])
        and not (r["box"][3] - r["box"][1] > max_box_h and r["box"][2] - r["box"][0] > max_box_w)
    ]

    def clear_of_words(b: Box) -> bool:
        return all(
            min(b[2], c[2]) <= max(b[0], c[0]) or min(b[3], c[3]) <= max(b[1], c[1]) for c in kept_stage1_boxes
        )

    strokes = [b for b in _stroke_boxes(bin_dark, h) + _stroke_boxes(bin_light, h) if clear_of_words(b)]
    lines += [box for box, n in _group_into_lines(strokes, 0.6) if n >= 3 and box[2] - box[0] >= 1.5 * (box[3] - box[1])]
    readings += _reread_lines(gray, lines, lang, timeouts)

    kept_readings = [r for r in readings if _keep_reading(r["text"], r["conf"])]

    def key(text: str) -> str:
        return "".join(ch.lower() for ch in text if ch.isalnum())

    def confirmed(r: dict[str, Any]) -> bool:
        # Texture of a photo or a drawing read as two or three letters shows up in one pass only; a real short label
        # ("Fan", "DNA", "pH") is read the same way by another pass or by the re-read.
        k = key(r["text"])
        return len(k) > 3 or sum(1 for o in readings if key(o["text"]) == k and _same_place(o["box"], r["box"])) >= 2

    kept_readings = [r for r in kept_readings if confirmed(r)]
    kept_readings.sort(key=lambda r: -r["conf"] * sum(ch.isalnum() for ch in r["text"]))
    merged: list[dict[str, Any]] = []
    for cand in kept_readings:
        if not any(_same_place(cand["box"], ex["box"]) for ex in merged):
            merged.append(cand)
    if merged:
        # A short reading far taller than the figure's text is a piece of drawing (a blade, a leaf) read as letters.
        heights = sorted(r["box"][3] - r["box"][1] for r in merged)
        tall = 1.8 * heights[len(heights) // 2]
        merged = [r for r in merged if r["box"][3] - r["box"][1] <= tall or sum(ch.isalnum() for ch in r["text"]) > 3]

    merged.sort(key=lambda d: (d["box"][1] // 20, d["box"][0]))

    enriched: list[dict[str, Any]] = []
    for idx, entry in enumerate(merged, start=1):
        x0, y0, x1, y1 = entry["box"]
        appear = _estimate_box_appearance(img_bgr, x0, y0, x1, y1)
        enriched.append(
            {
                "id": idx,
                "text": entry["text"],
                "box": [x0, y0, x1, y1],
                "norm_box": [round(x0 / w, 4), round(y0 / h, 4), round(x1 / w, 4), round(y1 / h, 4)],
                "conf": entry["conf"],
                "pass": entry["pass"],
                "fg_mode": appear["fg_mode"],
                "fg_rgb": appear["fg_bgr"][::-1],
                "bg_uniform": appear["bg_uniform"],
                "bg_rgb": appear["bg_bgr"][::-1],
            }
        )

    payload = {
        "source_image": str(safe_in),
        "image_size": [w, h],
        "rotate": rot,
        "line_count": len(enriched),
        "lines": enriched,
    }
    safe_out.parent.mkdir(parents=True, exist_ok=True)
    safe_out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"OCR detected {len(enriched)} lines ({w}x{h}, rotate={rot}) -> {safe_out}")
    if timeouts:
        print(
            f"WARN Tesseract timed out (over {TESSERACT_TIMEOUT_S} s) and was skipped for: {', '.join(timeouts)}; "
            "labels may be missing, check the figure before writing the spec."
        )
    return safe_out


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


def _structural_edge_mask(
    mask: Any,
    *,
    roi_bgr: Any = None,
    fg_bgr: list[int] | None = None,
    bg_bgr: Any = None,
    pad: int = 3,
    ext_mask: Any = None,
    ext_bgr: Any = None,
) -> tuple[Any, bool]:
    """Return `(protected_mask, has_distinct_surface)` for structural regions touching the ROI edge.

    Used by `_erase_rect_region` so page background around a pill/badge, straight box borders or chart axes
    touching the erase box, distinct-color graphic shapes, gridlines/contours, and thin diagonal or curved
    distinct-color lines/arrows stay intact while text strokes attached to, crossing, or sitting on top of
    them are erased cleanly.

    `ext_mask`, when provided with shape `(rh + 4, rw + 4)`, is the 2-px exterior halo around the ROI under
    the same contrast threshold: a true external border, axis, page margin, curve, or shape continues at
    least 2 px outside the erase box, whereas a bold letter stem at `pad=0/1` stops at the box edge.
    """
    import cv2
    import numpy as np

    rh, rw = mask.shape
    protected = np.zeros_like(mask)
    has_distinct_surface = False
    if rh < 4 or rw < 4:
        return protected, has_distinct_surface

    def _dil1d(v: Any) -> Any:
        out = v.copy()
        if len(v) > 1:
            out[:-1] |= v[1:]
            out[1:] |= v[:-1]
        return out

    if ext_mask is not None and ext_mask.shape == (rh + 4, rw + 4):
        cont_top = _dil1d((ext_mask[1, 2:-2] > 0) & (ext_mask[0, 2:-2] > 0))
        cont_bot = _dil1d((ext_mask[-2, 2:-2] > 0) & (ext_mask[-1, 2:-2] > 0))
        cont_left = _dil1d((ext_mask[2:-2, 1] > 0) & (ext_mask[2:-2, 0] > 0))
        cont_right = _dil1d((ext_mask[2:-2, -2] > 0) & (ext_mask[2:-2, -1] > 0))
    else:
        cont_top = np.ones(rw, dtype=bool)
        cont_bot = np.ones(rw, dtype=bool)
        cont_left = np.ones(rh, dtype=bool)
        cont_right = np.ones(rh, dtype=bool)

    def _continues_outside(comp_bool: Any, c_top: Any = cont_top, c_bot: Any = cont_bot, c_left: Any = cont_left, c_right: Any = cont_right) -> bool:
        return bool(
            np.any(comp_bool[0, :] & c_top)
            or np.any(comp_bool[-1, :] & c_bot)
            or np.any(comp_bool[:, 0] & c_left)
            or np.any(comp_bool[:, -1] & c_right)
        )

    blob_k = max(9, min(15, int(round(min(rh, rw) * 0.30)) | 1))
    k_blob = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (blob_k, blob_k))
    k_blob_guard = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))

    line_w = min(rw, max(20, int(round(rw * 0.45))))
    line_h = min(rh, max(16, int(round(rh * 0.85))))
    k_hline = cv2.getStructuringElement(cv2.MORPH_RECT, (line_w, 1)) if line_w >= 16 else None
    k_vline = cv2.getStructuringElement(cv2.MORPH_RECT, (1, line_h)) if line_h >= 14 else None

    fg_vec = np.array(fg_bgr, dtype=np.float32) if (roi_bgr is not None and fg_bgr is not None) else None
    roi_f = roi_bgr.astype(np.float32) if roi_bgr is not None else None
    edge_y = max(6, pad + 4)
    edge_x = max(6, pad + 4)

    # Precompute per-pixel perpendicular distance to the [bg, fg] colour segment in BGR space.
    # Anti-aliased text strokes lie along [bg, fg] (d_perp ~ 0), whereas distinct-color curves, arrows,
    # and leader lines (e.g., yellow/blue plot curves or orange arrows beside black/grey text) sit far
    # off the segment and continue outside the ROI with their true colour(s) visible on the exterior halo.
    d_perp_map: Any = None
    d_fg_map: Any = None
    ext_distinct_map: Any = None
    ext_bgr_f: Any = None
    cc_top, cc_bot, cc_left, cc_right = cont_top, cont_bot, cont_left, cont_right
    if fg_vec is not None and roi_f is not None and bg_bgr is not None:
        bg_raw = np.asarray(bg_bgr, dtype=np.float32)
        bg_arr = bg_raw if bg_raw.shape == roi_f.shape else bg_raw.reshape(1, 1, 3)

        def _segment_perp_dist(pts_bgr: Any, bg_ref: Any) -> tuple[Any, Any]:
            seg = fg_vec.reshape(1, 1, 3) - bg_ref
            seg_len2 = np.sum(seg * seg, axis=2, keepdims=True)
            diff_bg = pts_bgr - bg_ref
            t = np.where(
                seg_len2 > 1e-3,
                np.sum(diff_bg * seg, axis=2, keepdims=True) / np.maximum(seg_len2, 1e-3),
                0.0,
            )
            t = np.clip(t, 0.0, 1.0)
            proj = bg_ref + t * seg
            return np.linalg.norm(pts_bgr - proj, axis=2), np.linalg.norm(pts_bgr - fg_vec, axis=2)

        d_perp_map, d_fg_map = _segment_perp_dist(roi_f, bg_arr)
        if ext_bgr is not None and ext_bgr.shape == (rh + 4, rw + 4, 3) and ext_mask is not None and ext_mask.shape == (rh + 4, rw + 4):
            if bg_arr.shape == roi_f.shape:
                ext_bg_ref = np.pad(bg_arr, ((2, 2), (2, 2), (0, 0)), mode="edge")
            else:
                ext_bg_ref = bg_arr
            ext_bgr_f = ext_bgr.astype(np.float32)
            ext_d_perp, ext_d_fg = _segment_perp_dist(ext_bgr_f, ext_bg_ref)
            ext_distinct_map = (ext_mask > 0) & (ext_d_perp >= 35.0) & (ext_d_fg >= 50.0)
            cc_top = _dil1d(ext_distinct_map[1, 2:-2] & ext_distinct_map[0, 2:-2])
            cc_bot = _dil1d(ext_distinct_map[-2, 2:-2] & ext_distinct_map[-1, 2:-2])
            cc_left = _dil1d(ext_distinct_map[2:-2, 1] & ext_distinct_map[2:-2, 0])
            cc_right = _dil1d(ext_distinct_map[2:-2, -2] & ext_distinct_map[2:-2, -1])

    def _filter_line_pixels(line_mask: Any, *, horizontal: bool) -> Any:
        if fg_vec is None or roi_f is None or not np.any(line_mask):
            return line_mask
        out = np.zeros_like(line_mask)
        if horizontal:
            for r in np.where(np.any(line_mask > 0, axis=1))[0]:
                cols = np.where(line_mask[r] > 0)[0]
                pts = roi_f[r, cols]
                d_fg = np.linalg.norm(pts - fg_vec, axis=1)
                k_top = max(1, int(len(d_fg) * 0.35))
                line_col = np.median(pts[np.argsort(d_fg)[-k_top:]], axis=0)
                if float(np.linalg.norm(line_col - fg_vec)) >= 50.0:
                    # Distinct-color line (gridline / colored contour): protect only line pixels, never crossing text ink.
                    d_line = np.linalg.norm(pts - line_col, axis=1)
                    keep = (d_line <= 45.0) & (d_line < 0.8 * d_fg)
                    out[r, cols[keep]] = 255
                elif (r < edge_y or r >= rh - edge_y) and (
                    (cols[0] == 0 and cont_left[r]) or (cols[-1] == rw - 1 and cont_right[r])
                ):
                    # Same-color line as text ink: protect only straight borders / axes continuing past ROI perimeter.
                    out[r, cols] = 255
        else:
            for c in np.where(np.any(line_mask > 0, axis=0))[0]:
                rows = np.where(line_mask[:, c] > 0)[0]
                pts = roi_f[rows, c]
                d_fg = np.linalg.norm(pts - fg_vec, axis=1)
                k_top = max(1, int(len(d_fg) * 0.35))
                line_col = np.median(pts[np.argsort(d_fg)[-k_top:]], axis=0)
                if float(np.linalg.norm(line_col - fg_vec)) >= 50.0:
                    d_line = np.linalg.norm(pts - line_col, axis=1)
                    keep = (d_line <= 45.0) & (d_line < 0.8 * d_fg)
                    out[rows[keep], c] = 255
                elif (c < edge_x or c >= rw - edge_x) and (
                    (rows[0] == 0 and cont_top[c]) or (rows[-1] == rh - 1 and cont_bot[c])
                ):
                    out[rows, c] = 255
        return out

    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    for k in range(1, n):
        cx, cy, cw, ch = stats[k, :4]
        touches = cx == 0 or cy == 0 or cx + cw >= rw or cy + ch >= rh
        if not touches:
            continue
        comp_bool = labels == k
        if not _continues_outside(comp_bool):
            continue
        comp = comp_bool.astype(np.uint8) * 255
        is_large_span = ch >= 0.8 * rh or cw >= 0.5 * rw
        keep_struct = np.zeros_like(comp)
        blob_covered = np.zeros_like(comp_bool)

        if is_large_span:
            # 1) Thick solid regions touching the ROI border (e.g., white page around a rounded pill/badge,
            # or a colored graphic shape). Require at least one true interior seed (BORDER_CONSTANT=0) plus
            # exterior continuation so thin edge-touching letter stems are never falsely inflated by
            # BORDER_REPLICATE, while genuine margins/shapes keep their outer strip intact.
            raw_zero = cv2.morphologyEx(comp, cv2.MORPH_OPEN, k_blob, borderType=cv2.BORDER_CONSTANT, borderValue=0)
            keep_blob = np.zeros_like(comp)
            if np.any(raw_zero):
                raw_rep = cv2.morphologyEx(comp, cv2.MORPH_OPEN, k_blob, borderType=cv2.BORDER_REPLICATE)
                bn, blabels, bstats, _ = cv2.connectedComponentsWithStats(raw_rep, connectivity=8)
                for bk in range(1, bn):
                    bx, by, bcw, bch = bstats[bk, :4]
                    if not (bx == 0 or by == 0 or bx + bcw >= rw or by + bch >= rh):
                        continue
                    bk_mask = blabels == bk
                    if not np.any(raw_zero[bk_mask]) or not _continues_outside(bk_mask):
                        continue
                    blob_covered |= bk_mask
                    if fg_vec is not None and roi_f is not None:
                        pts = roi_f[bk_mask]
                        d_fg = np.linalg.norm(pts - fg_vec, axis=1)
                        k_top = max(1, int(len(d_fg) * 0.35))
                        blob_col = np.median(pts[np.argsort(d_fg)[-k_top:]], axis=0)
                        if float(np.linalg.norm(blob_col - fg_vec)) >= 50.0:
                            # Colored shape distinct from text ink (e.g., yellow petal / pink organ under dark text):
                            # protect only shape pixels so text ink sitting on top is erased and inpainted seamlessly.
                            d_blob = np.linalg.norm(pts - blob_col, axis=1)
                            keep = (d_blob <= 55.0) & (d_blob < 0.85 * d_fg)
                            ys_b, xs_b = np.where(bk_mask)
                            keep_blob[ys_b[keep], xs_b[keep]] = 255
                            has_distinct_surface = True
                            continue
                    same_part = np.zeros_like(comp)
                    same_part[bk_mask] = 255
                    same_part = cv2.dilate(same_part, k_blob_guard, iterations=1)
                    keep_blob = cv2.bitwise_or(keep_blob, same_part)

            # 2) Long straight horizontal/vertical border, axis, or grid lines (exact pixels, zero-padded border so
            # edge-touching letter stems are never falsely extended by OpenCV's default 255 erosion border).
            keep_struct = keep_blob
            if k_hline is not None:
                raw_h = cv2.morphologyEx(comp, cv2.MORPH_OPEN, k_hline, borderType=cv2.BORDER_CONSTANT, borderValue=0)
                keep_struct = cv2.bitwise_or(keep_struct, _filter_line_pixels(raw_h, horizontal=True))
            if k_vline is not None:
                raw_v = cv2.morphologyEx(comp, cv2.MORPH_OPEN, k_vline, borderType=cv2.BORDER_CONSTANT, borderValue=0)
                keep_struct = cv2.bitwise_or(keep_struct, _filter_line_pixels(raw_v, horizontal=False))

        # 3) Thin diagonal/curved distinct-color lines, curves, and arrows touching & continuing past the ROI
        # perimeter with colours far off the [bg, fg] segment and matching their own exterior halo palette
        # (never catches same-color text, text AA on a coloured shape, or text-curve crossing blends).
        if d_perp_map is not None and d_fg_map is not None:
            core_color = comp_bool & (~blob_covered) & (d_perp_map >= 45.0) & (d_fg_map >= 60.0)
            if np.any(core_color):
                cn, clabels, cstats, _ = cv2.connectedComponentsWithStats(core_color.astype(np.uint8) * 255, connectivity=8)
                keep_color = np.zeros_like(comp)
                comp_palettes: list[Any] = []
                interior_cks: list[int] = []
                for ck in range(1, cn):
                    if int(cstats[ck, cv2.CC_STAT_AREA]) < 8:
                        continue
                    ck_mask = clabels == ck
                    if not _continues_outside(ck_mask, cc_top, cc_bot, cc_left, cc_right):
                        interior_cks.append(ck)
                        continue
                    # Sample true curve colour(s) from the 2-px exterior halo where this component exits the ROI.
                    palette: Any = None
                    if ext_bgr_f is not None and ext_distinct_map is not None:
                        ext_chunks = []
                        t_cols = np.where(ck_mask[0, :] & cc_top)[0]
                        if t_cols.size:
                            sub_m = ext_distinct_map[0:2, t_cols + 2]
                            if np.any(sub_m):
                                ext_chunks.append(ext_bgr_f[0:2, t_cols + 2][sub_m])
                        b_cols = np.where(ck_mask[-1, :] & cc_bot)[0]
                        if b_cols.size:
                            sub_m = ext_distinct_map[-2:, b_cols + 2]
                            if np.any(sub_m):
                                ext_chunks.append(ext_bgr_f[-2:, b_cols + 2][sub_m])
                        l_rows = np.where(ck_mask[:, 0] & cc_left)[0]
                        if l_rows.size:
                            sub_m = ext_distinct_map[l_rows + 2, 0:2]
                            if np.any(sub_m):
                                ext_chunks.append(ext_bgr_f[l_rows + 2, 0:2][sub_m])
                        r_rows = np.where(ck_mask[:, -1] & cc_right)[0]
                        if r_rows.size:
                            sub_m = ext_distinct_map[r_rows + 2, -2:]
                            if np.any(sub_m):
                                ext_chunks.append(ext_bgr_f[r_rows + 2, -2:][sub_m])
                        if ext_chunks:
                            ext_pts = np.concatenate(ext_chunks, axis=0)
                            palette = np.unique(np.round(ext_pts / 8.0) * 8.0, axis=0)
                    if palette is not None and len(palette) > 0:
                        comp_palettes.append(palette)
                        ys_c, xs_c = np.where(ck_mask)
                        pts_c = roi_f[ys_c, xs_c]
                        d_ext = np.min(np.linalg.norm(pts_c[:, None, :] - palette[None, :, :], axis=2), axis=1)
                        d_fg_c = d_fg_map[ys_c, xs_c]
                        keep_c = (d_ext <= 45.0) & (d_ext < 0.75 * d_fg_c)
                        keep_color[ys_c[keep_c], xs_c[keep_c]] = 255
                    else:
                        keep_color[ck_mask] = 255
                # Recover interior segments of the same coloured curve/line that crossing text strokes sliced off
                # from the ROI border (e.g., a plot curve cut into islands between crossing letters) by matching
                # against the exterior halo palette already verified on this connected component.
                if interior_cks and comp_palettes:
                    merged_palette = np.unique(np.concatenate(comp_palettes, axis=0), axis=0)
                    for ck in interior_cks:
                        ck_mask = clabels == ck
                        ys_c, xs_c = np.where(ck_mask)
                        pts_c = roi_f[ys_c, xs_c]
                        d_ext = np.min(np.linalg.norm(pts_c[:, None, :] - merged_palette[None, :, :], axis=2), axis=1)
                        d_fg_c = d_fg_map[ys_c, xs_c]
                        keep_c = (d_ext <= 45.0) & (d_ext < 0.75 * d_fg_c)
                        keep_color[ys_c[keep_c], xs_c[keep_c]] = 255
                if np.any(keep_color):
                    # Preserve the 1-px off-segment anti-aliased edge of the curve away from text strokes.
                    text_core = (comp_bool & ((d_perp_map < 45.0) | (d_fg_map < 60.0))).astype(np.uint8) * 255
                    near_text = cv2.dilate(text_core, k_blob_guard, iterations=1) > 0
                    fringe = cv2.dilate(keep_color, k_blob_guard, iterations=1)
                    fringe_keep = (fringe > 0) & comp_bool & (~blob_covered) & (~near_text) & (d_perp_map >= 18.0) & (d_fg_map >= 50.0)
                    keep_color[fringe_keep] = 255
                    keep_struct = cv2.bitwise_or(keep_struct, keep_color)
                    # Only switch `auto` to TELEA inpainting if erased text strokes actually touch/cross the curve.
                    remaining = comp_bool & (keep_struct == 0)
                    if np.any(remaining) and np.any((cv2.dilate(keep_color, k_blob_guard, iterations=1) > 0) & remaining):
                        has_distinct_surface = True

        if np.any(keep_struct):
            protected = cv2.bitwise_or(protected, cv2.bitwise_and(comp, keep_struct))
    return protected, has_distinct_surface


def _erase_rect_region(
    img_bgr: Any,
    box_px: tuple[int, int, int, int],
    *,
    erase_mode: str = "auto",
    bg_rgb: list[int] | None = None,
    pad: int = 3,
) -> tuple[str, list[int], int]:
    """Erase the text strokes inside `box_px`; return `(fg_mode, fg_bgr, erased_pixels)`.

    Only stroke pixels are touched: a uniform background is restored by filling them with its colour, any other
    background by TELEA inpainting. Thick edge-touching background regions (page around a pill/badge), straight
    border/axis lines at the ROI perimeter, distinct-color graphic shapes, and gridlines/contours are preserved
    while text strokes attached to, crossing, or sitting on top of them are erased cleanly.
    """
    import cv2
    import numpy as np

    h, w = img_bgr.shape[:2]
    x0 = max(0, box_px[0] - pad)
    y0 = max(0, box_px[1] - pad)
    x1 = min(w, box_px[2] + pad)
    y1 = min(h, box_px[3] + pad)

    appear = _estimate_box_appearance(img_bgr, x0, y0, x1, y1)
    fg_mode = appear["fg_mode"]
    mode = (erase_mode or "auto").strip().lower()
    if mode == "none":
        return fg_mode, appear["fg_bgr"], 0

    roi = img_bgr[y0:y1, x0:x1]
    if roi.size == 0:
        return fg_mode, appear["fg_bgr"], 0
    bg = appear["bg_bgr"]
    bg_vec = np.array(bg, dtype=np.float32)
    bg_lum = 0.114 * bg[0] + 0.587 * bg[1] + 0.299 * bg[2]
    fg_bgr_for_struct = appear["fg_bgr"]

    effective_mode = mode
    if mode == "solid":
        # Uniform-fill mode erases both dark/light strokes and soft glow/outline halos while still protecting borders.
        effective_mode = "both_solid"
    elif mode == "auto":
        if appear.get("chromatic"):
            effective_mode = "inpaint_both"
        else:
            effective_mode = "inpaint_light" if fg_mode == "light_on_dark" else "inpaint_dark"

    rh, rw = roi.shape[:2]
    ex0, ey0 = max(0, x0 - 2), max(0, y0 - 2)
    ex1, ey1 = min(w, x1 + 2), min(h, y1 + 2)
    ext_mask = np.full((rh + 4, rw + 4), 255, dtype=np.uint8)
    ext_bgr_padded = np.broadcast_to(bg_vec.astype(np.uint8), (rh + 4, rw + 4, 3)).copy()
    ext_bgr_padded[ey0 - (y0 - 2) : ey1 - (y0 - 2), ex0 - (x0 - 2) : ex1 - (x0 - 2)] = img_bgr[ey0:ey1, ex0:ex1]
    bg_for_struct: Any = bg

    if effective_mode == "inpaint_both":
        # Compare against a local median background computed on a padded context patch so multi-surface
        # backgrounds (e.g., ocean + continent, gradients) never get masked while chromatic/outlined text does.
        k_med = 29 if min(rh, rw) >= 24 else 21
        ctx_med = k_med // 2 + 4
        mx0, my0 = max(0, x0 - ctx_med), max(0, y0 - ctx_med)
        mx1, my1 = min(w, x1 + ctx_med), min(h, y1 + ctx_med)
        med_patch = img_bgr[my0:my1, mx0:mx1]
        loc_bg = cv2.medianBlur(med_patch, k_med)

        def _local_contrast(sub_bgr: Any, sub_bg: Any) -> tuple[Any, Any]:
            g_diff = np.abs(
                cv2.cvtColor(sub_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
                - cv2.cvtColor(sub_bg, cv2.COLOR_BGR2GRAY).astype(np.float32)
            )
            c_diff = np.linalg.norm(sub_bgr.astype(np.float32) - sub_bg.astype(np.float32), axis=2) / 1.7320508
            return g_diff, c_diff

        roi_bg = loc_bg[y0 - my0 : y1 - my0, x0 - mx0 : x1 - mx0]
        # Skip Branch 3 (single-colour segment check) under inpaint_both because outlined/chromatic labels
        # carry two distinct foreground tones (e.g., magenta fill + black outline); Branches 1 & 2 still run.
        bg_for_struct = None
        g_loc, c_loc = _local_contrast(roi, roi_bg)
        mask = ((g_loc > 22.0) | (c_loc > 36.0)).astype(np.uint8) * 255
        # Refine fg_bgr from locally contrasting pixels so _structural_edge_mask distinguishes text from colored lines.
        loc_score = np.maximum(g_loc, c_loc)
        loc_max = float(np.max(loc_score)) if loc_score.size else 0.0
        if loc_max > 40.0:
            loc_strong = loc_score >= 0.6 * loc_max
            fg_bgr_for_struct = [int(round(v)) for v in np.median(roi[loc_strong].reshape(-1, 3), axis=0)]

        ext_sub = med_patch[ey0 - my0 : ey1 - my0, ex0 - mx0 : ex1 - mx0]
        ext_bg = loc_bg[ey0 - my0 : ey1 - my0, ex0 - mx0 : ex1 - mx0]
        eg_loc, ec_loc = _local_contrast(ext_sub, ext_bg)
        ext_mask[ey0 - (y0 - 2) : ey1 - (y0 - 2), ex0 - (x0 - 2) : ex1 - (x0 - 2)] = (
            ((eg_loc > 22.0) | (ec_loc > 36.0)).astype(np.uint8) * 255
        )
    else:
        def _contrast_mask(patch_bgr: Any) -> Any:
            g = cv2.cvtColor(patch_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
            if effective_mode == "inpaint_dark":
                return (g < bg_lum - 22).astype(np.uint8) * 255
            if effective_mode == "inpaint_light":
                return (g > bg_lum + 22).astype(np.uint8) * 255
            c_rms = np.linalg.norm(patch_bgr.astype(np.float32) - bg_vec, axis=2) / 1.7320508
            return ((np.abs(g - bg_lum) > 20) | (c_rms > 22)).astype(np.uint8) * 255

        mask = _contrast_mask(roi)
        if effective_mode in ("inpaint_dark", "inpaint_light") and np.any(mask):
            # Sample structural fg colour strictly from the active erase polarity so opposite-polarity page
            # regions (e.g., white margin next to a yellow shape under inpaint_dark) never masquerade as text.
            roi_g = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY).astype(np.float32)
            pol_diff = (bg_lum - roi_g) if effective_mode == "inpaint_dark" else (roi_g - bg_lum)
            m_diff = pol_diff[mask > 0]
            m_max = float(np.max(m_diff)) if m_diff.size else 0.0
            if m_max > 22.0:
                strong_m = (mask > 0) & (pol_diff >= 0.6 * m_max)
                fg_bgr_for_struct = [int(round(v)) for v in np.median(roi[strong_m].reshape(-1, 3), axis=0)]
        ext_bgr = img_bgr[ey0:ey1, ex0:ex1]
        ext_mask[ey0 - (y0 - 2) : ey1 - (y0 - 2), ex0 - (x0 - 2) : ex1 - (x0 - 2)] = _contrast_mask(ext_bgr)

    # Preserve structural edge-touching regions (page background around pills, box borders, chart axes,
    # distinct-color shapes, gridlines/contours, and thin diagonal/curved colored lines/arrows) while
    # keeping attached, crossing, or overlapping text in the erase mask.
    protected, has_distinct_surface = _structural_edge_mask(
        mask,
        roi_bgr=roi,
        fg_bgr=fg_bgr_for_struct,
        bg_bgr=bg_for_struct,
        pad=pad,
        ext_mask=ext_mask,
        ext_bgr=ext_bgr_padded,
    )
    mask[protected > 0] = 0

    dilate_k = 3 if min(roi.shape[:2]) <= 18 else 5
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (dilate_k, dilate_k))
    mask = cv2.dilate(mask, kernel, iterations=1)
    mask[protected > 0] = 0
    erased_px = int(np.count_nonzero(mask))

    if bg_rgb is not None:
        fill = [int(bg_rgb[2]), int(bg_rgb[1]), int(bg_rgb[0])]
        roi[mask > 0] = fill
        return fg_mode, fg_bgr_for_struct, erased_px
    is_truly_flat = appear["bg_uniform"] and (not appear.get("chromatic") or appear.get("bg_std", 0.0) < 3.0)
    if mode == "solid" or (mode == "auto" and is_truly_flat and not has_distinct_surface):
        roi[mask > 0] = bg
        return fg_mode, fg_bgr_for_struct, erased_px

    ctx = 6
    cx0, cy0 = max(0, x0 - ctx), max(0, y0 - ctx)
    cx1, cy1 = min(w, x1 + ctx), min(h, y1 + ctx)
    full_mask = np.zeros((cy1 - cy0, cx1 - cx0), dtype=np.uint8)
    full_mask[y0 - cy0 : y1 - cy0, x0 - cx0 : x1 - cx0] = mask
    patch = img_bgr[cy0:cy1, cx0:cx1]
    img_bgr[cy0:cy1, cx0:cx1] = cv2.inpaint(patch, full_mask, inpaintRadius=4, flags=cv2.INPAINT_TELEA)
    return fg_mode, fg_bgr_for_struct, erased_px


def _erase_curved_arc(img_bgr: Any, arc_cfg: dict[str, Any], cx: float, cy: float) -> None:
    """Erase contrasting text pixels strictly inside a circular arc band without touching arc borders."""
    import cv2
    import numpy as np

    h, w = img_bgr.shape[:2]
    r_in = float(arc_cfg["r_in"])
    r_out = float(arc_cfg["r_out"])
    start_deg = float(arc_cfg["start_angle_deg"])
    end_deg = float(arc_cfg["end_angle_deg"])
    margin = float(arc_cfg.get("margin", 8.0))
    diff_thresh = float(arc_cfg.get("diff_threshold", 20.0))

    yy, xx = np.mgrid[:h, :w]
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    ang = np.degrees(np.arctan2(yy - cy, xx - cx))  # -180..180

    # Normalize angular span allowing wrap-around across +/-180 deg
    if start_deg <= end_deg:
        ang_mask = (ang >= start_deg) & (ang <= end_deg)
    else:
        ang_mask = (ang >= start_deg) | (ang <= end_deg)

    region = (dist >= r_in + margin) & (dist <= r_out - margin) & ang_mask
    if not np.any(region):
        return

    if "bg_color" in arc_cfg and arc_cfg["bg_color"] is not None:
        rgb = arc_cfg["bg_color"]
        col_bgr = np.array([int(rgb[2]), int(rgb[1]), int(rgb[0])], dtype=np.uint8)
    else:
        hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
        sat_region = region & (hsv[:, :, 1] > 100)
        sample_px = img_bgr[sat_region] if np.any(sat_region) else img_bgr[region]
        col_bgr = np.median(sample_px, axis=0).astype(np.uint8)

    diff = np.linalg.norm(img_bgr.astype(np.float32) - col_bgr.astype(np.float32), axis=2)
    text_mask = (region & (diff > diff_thresh)).astype(np.uint8) * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    text_mask = cv2.dilate(text_mask, kernel, iterations=1)
    text_mask &= region.astype(np.uint8) * 255
    img_bgr[text_mask > 0] = col_bgr


def _draw_curved_text_cairo(pil_img: Any, item: dict[str, Any]) -> Any:
    """Draw curved Vietnamese text along a circular arc using PyCairo."""
    try:
        import cairo
    except ImportError as exc:
        raise RuntimeError(
            "curved_items requires optional dependency 'pycairo' (cairo), which is not installed in this environment."
        ) from exc
    import cv2
    import numpy as np
    from PIL import Image

    text = unicodedata.normalize("NFC", str(item.get("text", "")))
    if not text:
        return pil_img
    cx = _validate_finite_number(item["cx"], "cx")
    cy = _validate_finite_number(item["cy"], "cy")
    radius = _validate_finite_number(item["radius"], "radius")
    if radius <= 0:
        raise ValueError(f"Invalid curved text radius: {radius} (must be > 0).")
    center_angle_deg = _validate_finite_number(item["center_angle_deg"], "center_angle_deg")
    font_size = _validate_finite_number(item.get("font_size", 28), "font_size")
    clockwise = bool(item.get("clockwise", True))
    letter_spacing = _validate_finite_number(item.get("letter_spacing", 1.2), "letter_spacing")
    raw_rgb = item.get("color")
    rgb = _validate_rgb(raw_rgb, "color") if raw_rgb is not None else [255, 255, 255]
    color_rgba = (rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0, 1.0)
    font_family = str(item.get("font_family", "Inter"))

    rgba = pil_img.convert("RGBA")
    bgra = cv2.cvtColor(np.array(rgba), cv2.COLOR_RGBA2BGRA)
    h, w = bgra.shape[:2]
    surface = cairo.ImageSurface.create_for_data(bgra, cairo.FORMAT_ARGB32, w, h, w * 4)
    ctx = cairo.Context(surface)
    weight = cairo.FONT_WEIGHT_BOLD if str(item.get("weight", "bold")).lower() in ("bold", "semibold") else cairo.FONT_WEIGHT_NORMAL
    slant = cairo.FONT_SLANT_ITALIC if bool(item.get("italic", False)) else cairo.FONT_SLANT_NORMAL
    ctx.select_font_face(font_family, slant, weight)
    ctx.set_font_size(font_size)
    ctx.set_source_rgba(*color_rgba)

    advances = [ctx.text_extents(ch).x_advance + letter_spacing for ch in text]
    total_w = sum(advances) - letter_spacing
    total_angle = total_w / radius
    v_shift = ctx.text_extents("H").height / 2.0

    center_rad = math.radians(center_angle_deg)
    cur_angle = center_rad - total_angle / 2.0 if clockwise else center_rad + total_angle / 2.0

    for ch, adv in zip(text, advances):
        char_angle = adv / radius
        mid_angle = cur_angle + (char_angle / 2.0 if clockwise else -char_angle / 2.0)

        ctx.save()
        ctx.translate(cx + radius * math.cos(mid_angle), cy + radius * math.sin(mid_angle))
        ctx.rotate(mid_angle + math.pi / 2.0 if clockwise else mid_angle - math.pi / 2.0)
        ext = ctx.text_extents(ch)
        ctx.move_to(-ext.x_advance / 2.0, v_shift)
        ctx.show_text(ch)
        ctx.restore()

        cur_angle += char_angle if clockwise else -char_angle

    surface.flush()
    return Image.fromarray(cv2.cvtColor(bgra, cv2.COLOR_BGRA2RGBA)).convert("RGB")


def _wrap_text(draw: Any, text: str, font: Any, max_w: int) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        words = para.split(" ")
        cur = ""
        for word in words:
            test = (cur + " " + word).strip()
            bb = draw.textbbox((0, 0), test, font=font)
            if (bb[2] - bb[0]) <= max_w or not cur:
                cur = test
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
    return lines


def _measure_text_block(
    draw: Any,
    lines: list[str],
    font: Any,
    line_spacing: float,
) -> tuple[float, float, list[tuple[int, int, int, int]], float, float]:
    """Return (max_line_width, visual_ink_height, line_bboxes, top_ink_offset, line_step)."""
    if not lines:
        return 0.0, 0.0, [], 0.0, 0.0
    bbs = [draw.textbbox((0, 0), ln, font=font) for ln in lines]
    max_lw = float(max(b[2] - b[0] for b in bbs))
    lh = float(font.size) * line_spacing
    top_ink = float(bbs[0][1])
    bot_ink = (len(bbs) - 1) * lh + float(bbs[-1][3])
    ink_h = max(0.0, bot_ink - top_ink)
    return max_lw, ink_h, bbs, top_ink, lh


def _fit_text_layout(
    draw: Any,
    bw: int,
    bh: int,
    text: str,
    font_path: str,
    *,
    max_size: int,
    min_size: int = 11,
    line_spacing: float = 1.18,
) -> tuple[Any, list[str], list[tuple[int, int, int, int]], float, float, float, float, bool]:
    """Find the largest font size in `[min_size, max_size]` whose wrapped ink fits `(bw, bh)`."""
    from PIL import ImageFont

    eff_min = min(min_size, max_size)
    for size in range(max_size, eff_min - 1, -1):
        font = ImageFont.truetype(font_path, size)
        lines = _wrap_text(draw, text, font, bw)
        max_lw, ink_h, bbs, top_ink, lh = _measure_text_block(draw, lines, font, line_spacing)
        if max_lw <= bw + 2 and ink_h <= bh + 2:
            return font, lines, bbs, top_ink, max_lw, ink_h, lh, False

    font = ImageFont.truetype(font_path, eff_min)
    lines = _wrap_text(draw, text, font, bw)
    max_lw, ink_h, bbs, top_ink, lh = _measure_text_block(draw, lines, font, line_spacing)
    overflow = bool(max_lw > bw + 2 or ink_h > bh + 2)
    return font, lines, bbs, top_ink, max_lw, ink_h, lh, overflow


def _measure_needed_layout_at_size(
    draw: Any,
    text: str,
    font_path: str,
    size: int,
    *,
    bw: int,
    line_spacing: float = 1.18,
) -> tuple[int, int]:
    """Estimate layout `(width, height)` in pixels needed to render `text` cleanly at `size`."""
    from PIL import ImageFont

    font = ImageFont.truetype(font_path, size)
    raw_lines = [ln for ln in text.split("\n") if ln]
    if not raw_lines:
        return 0, 0
    raw_w, raw_h, _, _, _ = _measure_text_block(draw, raw_lines, font, line_spacing)
    if len(raw_lines) == 1 and raw_w > bw * 1.8:
        wrapped = _wrap_text(draw, text, font, bw)
        wrap_w, wrap_h, _, _, _ = _measure_text_block(draw, wrapped, font, line_spacing)
        if wrap_w <= bw + 2:
            return int(math.ceil(wrap_w)), int(math.ceil(wrap_h))
    return int(math.ceil(raw_w)), int(math.ceil(raw_h))


def _draw_fitted_text(
    draw: Any,
    box_px: tuple[int, int, int, int],
    text: str,
    font_path: str,
    *,
    max_size: int,
    min_size: int = 11,
    color_rgb: tuple[int, int, int] | tuple[int, int, int, int] = (17, 24, 39),
    align: str = "left",
    valign: str = "middle",
    line_spacing: float = 1.18,
) -> dict[str, Any]:
    x0, y0, x1, y1 = box_px
    bw = max(1, x1 - x0)
    bh = max(1, y1 - y0)

    chosen_font, chosen_lines, chosen_bbs, top_ink, max_lw, ink_h, chosen_lh, overflow = _fit_text_layout(
        draw,
        bw,
        bh,
        text,
        font_path,
        max_size=max_size,
        min_size=min_size,
        line_spacing=line_spacing,
    )
    if not chosen_lines:
        return {
            "font_size": min(min_size, max_size),
            "lines": 0,
            "text_w": 0,
            "text_h": 0,
            "box_w": bw,
            "box_h": bh,
            "overflow": False,
        }

    if valign == "top":
        base_y = float(y0) - top_ink
    elif valign == "bottom":
        base_y = float(y1) - ink_h - top_ink
    else:
        base_y = float(y0) + (bh - ink_h) / 2.0 - top_ink

    for idx, (ln, bb) in enumerate(zip(chosen_lines, chosen_bbs)):
        lw = bb[2] - bb[0]
        if align == "center":
            lx = x0 + (bw - lw) / 2.0 - bb[0]
        elif align == "right":
            lx = x1 - lw - bb[0]
        else:
            lx = float(x0) - bb[0]
        draw.text((lx, base_y + idx * chosen_lh), ln, font=chosen_font, fill=color_rgb)

    return {
        "font_size": int(chosen_font.size),
        "lines": len(chosen_lines),
        "text_w": int(round(max_lw)),
        "text_h": int(round(ink_h)),
        "box_w": bw,
        "box_h": bh,
        "overflow": overflow,
    }


def _rotated_text_box_size(bw: int, bh: int, angle_deg: float, max_dim: int) -> tuple[int, int]:
    """Compute horizontal layout dimensions `(text_w, text_h)` for a label rotated by `angle_deg` CCW inside `(bw, bh)`."""
    rad = math.radians(angle_deg)
    c = abs(math.cos(rad))
    s = abs(math.sin(rad))
    if s >= 0.999:
        return max(1, bh), max(1, bw)
    if c >= 0.999:
        return max(1, bw), max(1, bh)

    denom = c * c - s * s
    if abs(denom) > 0.15:
        est_w = (bw * c - bh * s) / denom
        est_h = (bh * c - bw * s) / denom
        if est_w >= 8.0 and est_h >= 8.0:
            return (
                max(1, min(max_dim, int(round(est_w)))),
                max(1, min(max_dim, int(round(est_h)))),
            )
    diag = math.hypot(bw, bh)
    text_w = max(1, min(max_dim, int(round(max(float(max(bw, bh)), 0.85 * diag)))))
    text_h = max(1, min(max_dim, int(round(max(12.0, min(bw, bh) * 0.45)))))
    return text_w, text_h


def _fit_rotated_text_layout(
    draw: Any,
    bw: int,
    bh: int,
    text: str,
    font_path: str,
    *,
    angle_deg: float,
    max_size: int,
    min_size: int = 11,
    line_spacing: float = 1.18,
) -> tuple[Any, list[str], list[tuple[int, int, int, int]], float, float, float, float, bool]:
    """Find the largest font size in `[min_size, max_size]` whose rotated AABB fits `(bw, bh)`.

    Unlike solving a single fixed `(est_w, est_h)` rectangle before measuring the text (which artificially crushes
    height whenever the text is shorter than the full diagonal of a slanted box), this evaluates the exact
    rotated bounding-box inequalities `W*cos + H*sin <= bw + 2` and `W*sin + H*cos <= bh + 2` per candidate size.
    """
    from PIL import ImageFont

    rad = math.radians(angle_deg)
    c = abs(math.cos(rad))
    s = abs(math.sin(rad))
    if s >= 0.999:
        return _fit_text_layout(
            draw, bh, bw, text, font_path, max_size=max_size, min_size=min_size, line_spacing=line_spacing
        )
    if c >= 0.999:
        return _fit_text_layout(
            draw, bw, bh, text, font_path, max_size=max_size, min_size=min_size, line_spacing=line_spacing
        )

    def _avail_w_for_h(h_val: float) -> float:
        return min((bw + 2.0 - h_val * s) / c, (bh + 2.0 - h_val * c) / s)

    def _measure_single_line(size: int) -> tuple[Any, list[str], list[tuple[int, int, int, int]], float, float, float, float, bool]:
        font = ImageFont.truetype(font_path, size)
        lines = [text]
        max_lw, ink_h, bbs, top_ink, lh = _measure_text_block(draw, lines, font, line_spacing)
        fits = (max_lw * c + ink_h * s <= bw + 2.0) and (max_lw * s + ink_h * c <= bh + 2.0)
        return font, lines, bbs, top_ink, max_lw, ink_h, lh, not fits

    def _measure_wrapped(size: int) -> tuple[Any, list[str], list[tuple[int, int, int, int]], float, float, float, float, bool]:
        font = ImageFont.truetype(font_path, size)
        bb_ref = draw.textbbox((0, 0), "Ág", font=font)
        h_single = max(1.0, float(bb_ref[3] - bb_ref[1]))
        w_cap = _avail_w_for_h(h_single)
        wrap_w = max(1, int(math.floor(w_cap))) if w_cap >= 8.0 else max(1, int(round(max(bw, bh))))
        lines = _wrap_text(draw, text, font, wrap_w)
        max_lw, ink_h, bbs, top_ink, lh = _measure_text_block(draw, lines, font, line_spacing)
        fits = (max_lw * c + ink_h * s <= bw + 2.0) and (max_lw * s + ink_h * c <= bh + 2.0)
        if not fits and len(lines) > 1:
            w_cap2 = _avail_w_for_h(ink_h)
            if w_cap2 >= 8.0 and int(math.floor(w_cap2)) < wrap_w:
                lines2 = _wrap_text(draw, text, font, max(1, int(math.floor(w_cap2))))
                lw2, ih2, bbs2, top2, lh2 = _measure_text_block(draw, lines2, font, line_spacing)
                if (lw2 * c + ih2 * s <= bw + 2.0) and (lw2 * s + ih2 * c <= bh + 2.0):
                    return font, lines2, bbs2, top2, lw2, ih2, lh2, False
        return font, lines, bbs, top_ink, max_lw, ink_h, lh, not fits

    eff_min = min(min_size, max_size)
    # Single-line slanted labels (e.g. along tilted arrows/lines) should stay on one line when they fit near target
    # size, rather than unexpectedly stacking into 2 lines inside the tall vertical projection of a slanted box.
    if "\n" not in text:
        single_res = None
        for size in range(max_size, eff_min - 1, -1):
            cand = _measure_single_line(size)
            if not cand[7]:
                single_res = cand
                break
        if single_res is not None and int(single_res[0].size) >= max(eff_min, int(round(max_size * 0.75))):
            return single_res
        for size in range(max_size, eff_min - 1, -1):
            cand = _measure_wrapped(size)
            if not cand[7]:
                if single_res is not None and int(single_res[0].size) >= int(cand[0].size):
                    return single_res
                return cand
        return single_res if single_res is not None else _measure_wrapped(eff_min)

    for size in range(max_size, eff_min - 1, -1):
        res = _measure_wrapped(size)
        if not res[7]:
            return res
    return _measure_wrapped(eff_min)


def _draw_rotated_fitted_text(
    pil_img: Any,
    box_px: tuple[int, int, int, int],
    text: str,
    font_path: str,
    *,
    angle_deg: float,
    max_size: int,
    min_size: int = 11,
    color_rgb: tuple[int, int, int] = (17, 24, 39),
    align: str = "center",
    valign: str = "middle",
    line_spacing: float = 1.18,
) -> tuple[Any, dict[str, Any]]:
    """Render `text` rotated by `angle_deg` degrees counter-clockwise (90 = vertical bottom-to-top) centered on `box_px`."""
    from PIL import Image, ImageDraw

    x0, y0, x1, y1 = box_px
    bw = max(1, x1 - x0)
    bh = max(1, y1 - y0)
    max_dim = max(pil_img.width, pil_img.height, 1)
    rad = math.radians(angle_deg)
    c = abs(math.cos(rad))
    s = abs(math.sin(rad))

    if s >= 0.999 or c >= 0.999:
        text_w, text_h = _rotated_text_box_size(bw, bh, angle_deg, max_dim)
        pad = 6
        canvas = Image.new("RGBA", (text_w + 2 * pad, text_h + 2 * pad), (0, 0, 0, 0))
        cdraw = ImageDraw.Draw(canvas)
        fit_info = _draw_fitted_text(
            cdraw,
            (pad, pad, pad + text_w, pad + text_h),
            text,
            font_path,
            max_size=max_size,
            min_size=min_size,
            color_rgb=(color_rgb[0], color_rgb[1], color_rgb[2], 255),
            align=align,
            valign=valign,
            line_spacing=line_spacing,
        )
    else:
        probe = ImageDraw.Draw(pil_img)
        chosen_font, chosen_lines, chosen_bbs, top_ink, max_lw, ink_h, chosen_lh, overflow = _fit_rotated_text_layout(
            probe,
            bw,
            bh,
            text,
            font_path,
            angle_deg=angle_deg,
            max_size=max_size,
            min_size=min_size,
            line_spacing=line_spacing,
        )
        text_w = max(1, min(max_dim, int(math.ceil(max_lw))))
        text_h = max(1, min(max_dim, int(math.ceil(ink_h))))
        pad = 6
        canvas = Image.new("RGBA", (text_w + 2 * pad, text_h + 2 * pad), (0, 0, 0, 0))
        cdraw = ImageDraw.Draw(canvas)
        base_y = float(pad) + (text_h - ink_h) / 2.0 - top_ink
        for idx_ln, (ln, bb) in enumerate(zip(chosen_lines, chosen_bbs)):
            lw = bb[2] - bb[0]
            if align == "center":
                lx = pad + (text_w - lw) / 2.0 - bb[0]
            elif align == "right":
                lx = pad + text_w - lw - bb[0]
            else:
                lx = float(pad) - bb[0]
            cdraw.text(
                (lx, base_y + idx_ln * chosen_lh),
                ln,
                font=chosen_font,
                fill=(color_rgb[0], color_rgb[1], color_rgb[2], 255),
            )
        fit_info = {
            "font_size": int(chosen_font.size),
            "lines": len(chosen_lines),
            "text_w": int(round(max_lw * c + ink_h * s)),
            "text_h": int(round(max_lw * s + ink_h * c)),
            "box_w": bw,
            "box_h": bh,
            "overflow": overflow,
        }

    norm_ang = angle_deg % 360.0
    if abs(norm_ang - 90.0) < 1e-6:
        rotated = canvas.transpose(Image.Transpose.ROTATE_90)
    elif abs(norm_ang - 180.0) < 1e-6:
        rotated = canvas.transpose(Image.Transpose.ROTATE_180)
    elif abs(norm_ang - 270.0) < 1e-6:
        rotated = canvas.transpose(Image.Transpose.ROTATE_270)
    else:
        rotated = canvas.rotate(angle_deg, resample=Image.Resampling.BICUBIC, expand=True)

    dst_x = (x0 + x1 - rotated.width) // 2
    dst_y = (y0 + y1 - rotated.height) // 2

    # Clip cleanly if the padded rotated canvas extends past the image edge.
    src_x0 = max(0, -dst_x)
    src_y0 = max(0, -dst_y)
    src_x1 = min(rotated.width, pil_img.width - dst_x)
    src_y1 = min(rotated.height, pil_img.height - dst_y)
    if src_x1 <= src_x0 or src_y1 <= src_y0:
        return pil_img, fit_info

    cropped = rotated.crop((src_x0, src_y0, src_x1, src_y1))
    base = pil_img.convert("RGBA") if pil_img.mode != "RGBA" else pil_img
    base.alpha_composite(cropped, (max(0, dst_x), max(0, dst_y)))
    out_img = base.convert("RGB") if pil_img.mode == "RGB" else base
    return out_img, fit_info


def apply_figure_spec(img_path: Path, spec_path: Path, out_path: Path) -> Path:
    """Erase English text and render Vietnamese labels onto a figure PNG according to a JSON spec."""
    assert_local_no_unc_path(img_path, "--img")
    allowed_roots = _get_workspace_roots()
    safe_out = _resolve_workspace_output_file(
        out_path, allowed_roots, label="--out", expected_exts=_VALID_OUT_IMAGE_EXTS
    )
    safe_in = resolve_safe_crop_input_file(str(img_path), allowed_roots)
    _check_safe_image(safe_in)
    safe_spec = _resolve_workspace_spec_file(spec_path, allowed_roots)

    spec = json.loads(safe_spec.read_text(encoding="utf-8-sig"))
    rot, items, curved_items = _validate_spec_payload(spec, safe_spec)
    _check_pil_header_before_decode(safe_in)

    import cv2
    from PIL import Image, ImageDraw

    img_bgr = cv2.imread(str(safe_in), cv2.IMREAD_COLOR)
    if img_bgr is None:
        raise ValueError(f"Could not decode image: {safe_in}")
    h, w = img_bgr.shape[:2]
    if max(w, h) > MAX_IMAGE_DIM or (w * h) > MAX_IMAGE_PIXELS:
        raise ValueError(f"Refusing oversized image ({w}x{h}): {safe_in}")

    img_bgr = _rotate_bgr(img_bgr, rot)
    h, w = img_bgr.shape[:2]

    # 1. Erase curved arc text regions first (if any)
    for c_item in curved_items:
        if isinstance(c_item.get("erase_arc"), dict):
            _erase_curved_arc(img_bgr, c_item["erase_arc"], float(c_item["cx"]), float(c_item["cy"]))

    # 2. Erase all rectangular text regions
    warnings: list[str] = []
    resolved_items: list[tuple[int, dict[str, Any], tuple[int, int, int, int], list[int]]] = []
    for idx, item in enumerate(items, start=1):
        erase_box_raw = item.get("erase_box") if item.get("erase_box") is not None else item.get("box")
        erase_px = _resolve_box_px(erase_box_raw, w, h)
        draw_raw = item.get("draw_box") if item.get("draw_box") is not None else erase_box_raw
        draw_px = _resolve_box_px(draw_raw, w, h)

        erase_mode_str = str(item.get("erase_mode") or "auto").strip().lower()
        _, fg_bgr, erased_px = _erase_rect_region(
            img_bgr,
            erase_px,
            erase_mode=erase_mode_str,
            bg_rgb=_validate_rgb(item["bg_color"], "bg_color") if item.get("bg_color") is not None else None,
            pad=int(item.get("pad", 3)) if item.get("pad") is not None else 3,
        )
        if erase_mode_str != "none" and erased_px == 0:
            raw_lbl = " ".join(str(item.get("text", "")).split())
            preview = (raw_lbl[:28] + "...") if len(raw_lbl) > 28 else raw_lbl
            warnings.append(
                f"WARN item #{idx} ({preview!r}): erased 0 pixels in erase_box {list(erase_px)} "
                "(check coordinates or erase_mode)"
            )
        resolved_items.append((idx, item, draw_px, fg_bgr))

    pil_img = Image.fromarray(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB))

    # 3. Draw curved Vietnamese labels with PyCairo (if requested)
    if curved_items:
        for c_item in curved_items:
            if str(c_item.get("text", "")).strip():
                pil_img = _draw_curved_text_cairo(pil_img, c_item)

    # 4. Draw rectangular (horizontal or rotated) Vietnamese labels with Pillow (libraqm)
    # Two-pass layout: Pass 1 measures every label, unifies font sizes within each `group`, and warns
    # whenever a label shrinks below its target size (reporting the exact box size needed at target size).
    draw = ImageDraw.Draw(pil_img)
    font_cache: dict[tuple[str, bool], str] = {}
    max_dim = max(pil_img.width, pil_img.height, 1)
    draw_plans: list[dict[str, Any]] = []
    groups: dict[str, list[dict[str, Any]]] = {}

    for idx, item, draw_px, detected_fg_bgr in resolved_items:
        text = unicodedata.normalize("NFC", str(item.get("text", ""))).strip()
        if not text:
            continue
        weight = str(item.get("weight", "medium")).lower()
        italic = bool(item.get("italic", False))
        font_key = (weight, italic)
        if font_key not in font_cache:
            font_cache[font_key] = _resolve_font_path(weight, italic=italic)

        if "color" in item and item["color"] is not None:
            rgb = _validate_rgb(item["color"], "color")
            color_rgb = (rgb[0], rgb[1], rgb[2])
        else:
            color_rgb = (int(detected_fg_bgr[2]), int(detected_fg_bgr[1]), int(detected_fg_bgr[0]))  # original text colour

        angle_deg = float(item["angle"]) if item.get("angle") is not None else 0.0
        has_rotation = abs(angle_deg % 360.0) > 1e-6 and abs((angle_deg % 360.0) - 360.0) > 1e-6
        bw = max(1, draw_px[2] - draw_px[0])
        bh = max(1, draw_px[3] - draw_px[1])
        layout_w, layout_h = _rotated_text_box_size(bw, bh, angle_deg, max_dim) if has_rotation else (bw, bh)
        rad_item = math.radians(angle_deg)
        is_slanted = has_rotation and abs(math.cos(rad_item)) < 0.999 and abs(math.sin(rad_item)) < 0.999
        eff_default_h = max(layout_h, min(bw, bh) // 2) if is_slanted else layout_h

        min_size = int(item["min_size"]) if item.get("min_size") is not None else 11
        default_max = max(min_size, min(42, max(14, int(eff_default_h * 0.72))))
        explicit_max = int(item["max_size"]) if item.get("max_size") is not None else None
        group_name = str(item["group"]).strip() if item.get("group") is not None else ""
        group_key = group_name or None

        plan: dict[str, Any] = {
            "idx": idx,
            "draw_px": draw_px,
            "bw": bw,
            "bh": bh,
            "layout_w": layout_w,
            "layout_h": layout_h,
            "text": text,
            "font_path": font_cache[font_key],
            "color_rgb": color_rgb,
            "angle_deg": angle_deg,
            "has_rotation": has_rotation,
            "min_size": min_size,
            "default_max": default_max,
            "explicit_max": explicit_max,
            "group": group_key,
            "align": str(item.get("align") or ("center" if has_rotation else "left")).strip().lower(),
            "valign": str(item.get("valign") or "middle").strip().lower(),
            "line_spacing": float(item["line_spacing"]) if item.get("line_spacing") is not None else 1.18,
        }
        draw_plans.append(plan)
        if group_key is not None:
            groups.setdefault(group_key, []).append(plan)

    # Pass 1a: Resolve target_max (unified within multi-item groups so descender jitter disappears).
    group_targets: dict[str, int] = {}
    for gname, gplans in groups.items():
        if len(gplans) < 2:
            continue
        explicit_vals = [p["explicit_max"] for p in gplans if p["explicit_max"] is not None]
        if explicit_vals:
            g_target = int(round(statistics.median(explicit_vals)))
        else:
            g_target = int(round(statistics.median(p["default_max"] for p in gplans)))
        group_targets[gname] = g_target

    # Pass 1b: Measure natural fit_size for every label.
    for plan in draw_plans:
        gname = plan["group"]
        if gname is not None and gname in group_targets:
            target_max = max(plan["min_size"], group_targets[gname])
        else:
            target_max = plan["explicit_max"] if plan["explicit_max"] is not None else plan["default_max"]
        plan["target_max"] = target_max
        if plan["has_rotation"]:
            fit_font, _, _, _, _, _, _, fit_overflow = _fit_rotated_text_layout(
                draw,
                plan["bw"],
                plan["bh"],
                plan["text"],
                plan["font_path"],
                angle_deg=plan["angle_deg"],
                max_size=target_max,
                min_size=plan["min_size"],
                line_spacing=plan["line_spacing"],
            )
        else:
            fit_font, _, _, _, _, _, _, fit_overflow = _fit_text_layout(
                draw,
                plan["layout_w"],
                plan["layout_h"],
                plan["text"],
                plan["font_path"],
                max_size=target_max,
                min_size=plan["min_size"],
                line_spacing=plan["line_spacing"],
            )
        plan["fit_size"] = int(fit_font.size)
        plan["fit_overflow"] = fit_overflow
        plan["final_max"] = target_max
        plan["final_min"] = plan["min_size"]

    def _format_needed_hint(plan: dict[str, Any], target_sz: int) -> str:
        need_w, need_h = _measure_needed_layout_at_size(
            draw,
            plan["text"],
            plan["font_path"],
            target_sz,
            bw=plan["layout_w"],
            line_spacing=plan["line_spacing"],
        )
        if not plan["has_rotation"]:
            return f"needs {need_w}x{need_h}px at {target_sz}px"
        rad = math.radians(plan["angle_deg"])
        c_ang, s_ang = abs(math.cos(rad)), abs(math.sin(rad))
        if s_ang >= 0.999:
            return f"needs {need_h}x{need_w}px at {target_sz}px"
        if c_ang >= 0.999:
            return f"needs {need_w}x{need_h}px at {target_sz}px"
        rot_w = int(math.ceil(need_w * c_ang + need_h * s_ang))
        rot_h = int(math.ceil(need_w * s_ang + need_h * c_ang))
        return f"rotated draw_box needs {rot_w}x{rot_h}px at {target_sz}px"

    # Pass 1c: Lock uniform size within each multi-item group & emit shrinkage diagnostics.
    group_finals: dict[str, int] = {}
    for gname, gplans in groups.items():
        if len(gplans) < 2:
            continue
        g_final = min(p["fit_size"] for p in gplans)
        group_finals[gname] = g_final
        for p in gplans:
            p["final_max"] = g_final
            p["final_min"] = min(p["min_size"], g_final)

    for plan in draw_plans:
        raw_lbl = " ".join(plan["text"].split())
        preview = (raw_lbl[:28] + "...") if len(raw_lbl) > 28 else raw_lbl
        gname = plan["group"]
        if gname is not None and gname in group_finals:
            g_target = group_targets[gname]
            g_final = group_finals[gname]
            g_count = len(groups[gname])
            if plan["fit_size"] < g_target:
                need_hint = _format_needed_hint(plan, g_target)
                if plan["fit_size"] == g_final and g_final < g_target:
                    warnings.append(
                        f"WARN item #{plan['idx']} ({preview!r}): font shrunk {g_target}->{plan['fit_size']}px "
                        f"in draw_box {plan['bw']}x{plan['bh']}px ({need_hint}), pulling group {gname!r} "
                        f"({g_count} items) down to {g_final}px — widen draw_box if space allows, or drop group if tightly boxed"
                    )
                else:
                    warnings.append(
                        f"WARN item #{plan['idx']} ({preview!r}): font shrunk {g_target}->{plan['fit_size']}px "
                        f"in draw_box {plan['bw']}x{plan['bh']}px ({need_hint}; group {gname!r} drawn at {g_final}px) "
                        "— widen draw_box if space allows"
                    )
        elif (
            plan["explicit_max"] is not None
            and plan["fit_size"] <= plan["explicit_max"] - 2
            and not plan["fit_overflow"]
        ):
            need_hint = _format_needed_hint(plan, plan["explicit_max"])
            warnings.append(
                f"WARN item #{plan['idx']} ({preview!r}): font shrunk {plan['explicit_max']}->{plan['fit_size']}px "
                f"in draw_box {plan['bw']}x{plan['bh']}px ({need_hint}) — widen draw_box if space allows"
            )

    # Pass 2: Render all labels using their resolved final font bounds.
    for plan in draw_plans:
        if plan["has_rotation"]:
            pil_img, fit_info = _draw_rotated_fitted_text(
                pil_img,
                plan["draw_px"],
                plan["text"],
                plan["font_path"],
                angle_deg=plan["angle_deg"],
                max_size=plan["final_max"],
                min_size=plan["final_min"],
                color_rgb=plan["color_rgb"],
                align=plan["align"],
                valign=plan["valign"],
                line_spacing=plan["line_spacing"],
            )
            draw = ImageDraw.Draw(pil_img)
        else:
            fit_info = _draw_fitted_text(
                draw,
                plan["draw_px"],
                plan["text"],
                plan["font_path"],
                max_size=plan["final_max"],
                min_size=plan["final_min"],
                color_rgb=plan["color_rgb"],
                align=plan["align"],
                valign=plan["valign"],
                line_spacing=plan["line_spacing"],
            )
        if fit_info["overflow"]:
            raw_lbl = " ".join(plan["text"].split())
            preview = (raw_lbl[:28] + "...") if len(raw_lbl) > 28 else raw_lbl
            warnings.append(
                f"WARN item #{plan['idx']} ({preview!r}): text overflowed draw_box at min_size={plan['min_size']} "
                f"(text {fit_info['text_w']}x{fit_info['text_h']}px > box {fit_info['box_w']}x{fit_info['box_h']}px, "
                f"{fit_info['lines']} lines) — widen draw_box or shorten text"
            )

    safe_out.parent.mkdir(parents=True, exist_ok=True)
    pil_img.save(str(safe_out), optimize=True)
    total_labels = len(resolved_items) + len(curved_items)
    print(f"Translated figure -> {safe_out} ({pil_img.width}x{pil_img.height}, {total_labels} labels)")
    for warn in warnings:
        print(warn)
    return safe_out
