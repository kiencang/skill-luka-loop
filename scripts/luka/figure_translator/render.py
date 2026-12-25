"""Text wrapping, layout fitting, and rendering for horizontal, rotated, and curved Vietnamese labels."""

from __future__ import annotations

import math
import unicodedata
from typing import Any

from .validation import _validate_finite_number, _validate_rgb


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


__all__ = [
    "_draw_curved_text_cairo",
    "_draw_fitted_text",
    "_draw_rotated_fitted_text",
    "_fit_rotated_text_layout",
    "_fit_text_layout",
    "_measure_needed_layout_at_size",
    "_measure_text_block",
    "_rotated_text_box_size",
    "_wrap_text",
]
