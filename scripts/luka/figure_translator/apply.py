"""Orchestration of `apply_figure_spec`: erase regions, unify grouped font sizes, render labels, and emit diagnostics."""

from __future__ import annotations

import json
import math
import statistics
import unicodedata
from pathlib import Path
from typing import Any

from .erase import _erase_curved_arc, _erase_rect_region
from .render import (
    _draw_curved_text_cairo,
    _draw_fitted_text,
    _draw_rotated_fitted_text,
    _fit_rotated_text_layout,
    _fit_text_layout,
    _measure_needed_layout_at_size,
    _rotated_text_box_size,
)
from .validation import (
    MAX_IMAGE_DIM,
    MAX_IMAGE_PIXELS,
    _VALID_OUT_IMAGE_EXTS,
    _check_pil_header_before_decode,
    _check_safe_image,
    _get_workspace_roots,
    _resolve_box_px,
    _resolve_font_path,
    _resolve_workspace_output_file,
    _resolve_workspace_spec_file,
    _rotate_bgr,
    _validate_rgb,
    _validate_spec_payload,
    assert_local_no_unc_path,
    resolve_safe_crop_input_file,
)


def _preview_label(text: Any) -> str:
    raw_lbl = " ".join(str(text).split())
    return (raw_lbl[:28] + "...") if len(raw_lbl) > 28 else raw_lbl


def _build_draw_plans(
    resolved_items: list[tuple[int, dict[str, Any], tuple[int, int, int, int], list[int]]],
    *,
    max_dim: int,
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """Build normalized per-label layout plans and group index for Pass 1 font-size resolution."""
    font_cache: dict[tuple[str, bool], str] = {}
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

    return draw_plans, groups


def _format_needed_hint(draw: Any, plan: dict[str, Any], target_sz: int) -> str:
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


def _resolve_group_font_sizes(
    draw: Any,
    draw_plans: list[dict[str, Any]],
    groups: dict[str, list[dict[str, Any]]],
    warnings: list[str],
) -> None:
    """Pass 1: measure every label, unify font sizes within each multi-item `group`, and record shrink warnings."""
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
        preview = _preview_label(plan["text"])
        gname = plan["group"]
        if gname is not None and gname in group_finals:
            g_target = group_targets[gname]
            g_final = group_finals[gname]
            g_count = len(groups[gname])
            if plan["fit_size"] < g_target:
                need_hint = _format_needed_hint(draw, plan, g_target)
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
            need_hint = _format_needed_hint(draw, plan, plan["explicit_max"])
            warnings.append(
                f"WARN item #{plan['idx']} ({preview!r}): font shrunk {plan['explicit_max']}->{plan['fit_size']}px "
                f"in draw_box {plan['bw']}x{plan['bh']}px ({need_hint}) — widen draw_box if space allows"
            )


def _render_draw_plans(
    pil_img: Any,
    draw: Any,
    draw_plans: list[dict[str, Any]],
    warnings: list[str],
) -> Any:
    """Pass 2: render all rectangular/rotated labels using their resolved final font bounds."""
    from PIL import ImageDraw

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
            preview = _preview_label(plan["text"])
            warnings.append(
                f"WARN item #{plan['idx']} ({preview!r}): text overflowed draw_box at min_size={plan['min_size']} "
                f"(text {fit_info['text_w']}x{fit_info['text_h']}px > box {fit_info['box_w']}x{fit_info['box_h']}px, "
                f"{fit_info['lines']} lines) — widen draw_box or shorten text"
            )
    return pil_img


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
            angle_deg=float(item["angle"]) if item.get("angle") is not None else 0.0,
        )
        if erase_mode_str != "none" and erased_px == 0:
            preview = _preview_label(item.get("text", ""))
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
    draw = ImageDraw.Draw(pil_img)
    draw_plans, groups = _build_draw_plans(resolved_items, max_dim=max(pil_img.width, pil_img.height, 1))
    _resolve_group_font_sizes(draw, draw_plans, groups, warnings)
    pil_img = _render_draw_plans(pil_img, draw, draw_plans, warnings)

    safe_out.parent.mkdir(parents=True, exist_ok=True)
    pil_img.save(str(safe_out), optimize=True)
    total_labels = len(resolved_items) + len(curved_items)
    print(f"Translated figure -> {safe_out} ({pil_img.width}x{pil_img.height}, {total_labels} labels)")
    for warn in warnings:
        print(warn)
    return safe_out


__all__ = ["apply_figure_spec"]
