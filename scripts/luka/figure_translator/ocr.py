"""Two-stage Tesseract OCR label detection, candidate grouping, crop re-reading, and filtering."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .erase import _estimate_box_appearance
from .validation import (
    MAX_IMAGE_DIM,
    MAX_IMAGE_PIXELS,
    _VALID_TESS_LANG_RE,
    _check_pil_header_before_decode,
    _check_safe_image,
    _get_workspace_roots,
    _resolve_workspace_output_file,
    _rotate_bgr,
    _validate_finite_number,
    _validate_int_in_range,
    _validate_rotation,
    assert_local_no_unc_path,
    resolve_safe_crop_input_file,
)

# Tesseract page-segmentation modes of the whole-image passes of `ocr` when --psm is not given.
DEFAULT_PSMS = (3, 11)
# Re-read crops are scaled so their text is about this tall (px), the size Tesseract reads best.
REREAD_TEXT_HEIGHT = 36
# Ceiling (s) for one Tesseract run. A pass over a figure takes about 1-2 s (4-13 s for all passes of one image), so
# only a pathological image gets near it; pytesseract then kills the process and that pass is skipped.
TESSERACT_TIMEOUT_S = 60

Box = tuple[int, int, int, int]

_LINE_GLYPHS = "<>|—_=~"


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
        "box": [
            min(wd[0][0] for wd in seg),
            min(wd[0][1] for wd in seg),
            max(wd[0][2] for wd in seg),
            max(wd[0][3] for wd in seg),
        ],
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


__all__ = [
    "Box",
    "DEFAULT_PSMS",
    "REREAD_TEXT_HEIGHT",
    "TESSERACT_TIMEOUT_S",
    "_group_into_lines",
    "_is_vertical_segment",
    "_keep_reading",
    "_ocr_data",
    "_reading",
    "_reread_lines",
    "_same_place",
    "_split_at_gaps",
    "_strip_line_glyphs",
    "_tesseract_pass",
    "ocr_figure",
]
