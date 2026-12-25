"""Appearance estimation, structural artwork preservation, and text-stroke erasure/inpainting."""

from __future__ import annotations

import math
from typing import Any


def _oriented_band_mask(
    rh: int,
    rw: int,
    *,
    cx: float,
    cy: float,
    eb_w: int,
    eb_h: int,
    angle_deg: float,
    pad: int,
) -> Any | None:
    """Return a rotated-band uint8 mask (`0`/`255`) inside the ROI for slanted labels, or `None` for 0/90/180 deg.

    Uses PIL's CCW rotation convention (`u = dx*cos - dy*sin` along the text line, `v = dx*sin + dy*cos`
    perpendicular to the text line) so slanted erase boxes drop the two empty triangular corners that would
    otherwise clip adjacent arrows, tick numbers, or chart curves.
    """
    import numpy as np

    rad = math.radians(angle_deg)
    c, s = abs(math.cos(rad)), abs(math.sin(rad))
    if c >= 0.999 or s >= 0.999 or eb_w < 16 or eb_h < 16:
        return None

    denom = c * c - s * s
    diag = (eb_w + eb_h) / max(c + s, 1e-6)
    if abs(denom) >= 0.12:
        sol_l = (eb_w * c - eb_h * s) / denom
        sol_h = (eb_h * c - eb_w * s) / denom
        if sol_l >= 16.0 and 8.0 <= sol_h <= 0.75 * sol_l:
            band_l = sol_l + 2.0 * pad + 4.0
            band_h = sol_h + 2.0 * pad + min(24.0, max(12.0, 0.08 * sol_l))
        elif sol_h < 8.0:
            band_l = math.hypot(eb_w, eb_h) + 2.0 * pad
            band_h = min(float(min(eb_w, eb_h)), max(22.0, 0.15 * band_l, 0.45 * min(eb_w, eb_h))) + 2.0 * pad
        else:
            band_l = diag + 2.0 * pad
            band_h = min(float(min(eb_w, eb_h)), max(44.0, 0.36 * diag)) + 2.0 * pad
    else:
        band_l = diag + 2.0 * pad
        band_h = min(float(min(eb_w, eb_h)), max(44.0, 0.36 * diag)) + 2.0 * pad

    ux, uy = math.cos(rad), -math.sin(rad)
    vx, vy = math.sin(rad), math.cos(rad)
    yy, xx = np.mgrid[:rh, :rw]
    dx = xx.astype(np.float32) - float(cx)
    dy = yy.astype(np.float32) - float(cy)
    u = dx * ux + dy * uy
    v = dx * vx + dy * vy
    band = ((np.abs(u) <= band_l * 0.5) & (np.abs(v) <= band_h * 0.5)).astype(np.uint8) * 255
    return band if np.any(band) else None


def _estimate_box_appearance(
    img_bgr: Any,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    *,
    mask_roi: Any | None = None,
) -> dict[str, Any]:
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
        return {
            "bg_uniform": True,
            "bg_bgr": [255, 255, 255],
            "fg_bgr": [17, 24, 39],
            "fg_mode": "dark_on_light",
            "dual_polarity": False,
        }

    rh, rw = roi.shape[:2]
    iy, ix = max(1, rh // 8), max(1, rw // 25)
    use_inset = rh > 2 * iy + 2 and rw > 2 * ix + 2
    core = roi[iy : rh - iy, ix : rw - ix] if use_inset else roi
    ch, cw = core.shape[:2]
    if mask_roi is not None and mask_roi.shape == (rh, rw):
        sub_mask = (mask_roi[iy : rh - iy, ix : rw - ix] > 0) if use_inset else (mask_roi > 0)
        core_mask_2d = sub_mask if int(np.count_nonzero(sub_mask)) >= 16 else np.ones((ch, cw), dtype=bool)
    else:
        core_mask_2d = np.ones((ch, cw), dtype=bool)

    core_f = core.astype(np.float32)
    core_px = core_f[core_mask_2d]
    bg = np.median(core_px, axis=0)
    bg_bgr = [int(round(v)) for v in bg]

    gray_2d = cv2.cvtColor(core, cv2.COLOR_BGR2GRAY).astype(np.float32)
    bg_lum = float(0.114 * bg[0] + 0.587 * bg[1] + 0.299 * bg[2])
    delta_2d = gray_2d - bg_lum
    delta = delta_2d[core_mask_2d]
    # RMS per-channel colour distance equals |delta| on grayscale and also detects equal-luminance coloured text.
    cdist_rms_2d = np.linalg.norm(core_f - bg.reshape(1, 1, 3), axis=2) / 1.7320508
    contrast_2d = np.maximum(np.abs(delta_2d), cdist_rms_2d)
    contrast = contrast_2d[core_mask_2d]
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

    plain_2d = (contrast_2d <= 25.0) & core_mask_2d
    plain_px = core_f[plain_2d]
    plain_count = len(plain_px)
    bg_std = float(np.max(np.std(plain_px, axis=0))) if plain_count > 4 else 0.0
    plain_ratio = plain_count / max(1, len(core_px))
    bg_span = (
        float(np.max(np.percentile(plain_px, 90, axis=0) - np.percentile(plain_px, 10, axis=0)))
        if plain_count > 8
        else 0.0
    )
    bg_half_shift = 0.0
    if ch >= 4:
        top_m, bot_m = plain_2d[: ch // 2], plain_2d[ch // 2 :]
        if int(np.count_nonzero(top_m)) >= 4 and int(np.count_nonzero(bot_m)) >= 4:
            bg_half_shift = max(
                bg_half_shift,
                float(np.max(np.abs(np.median(core_f[: ch // 2][top_m], axis=0) - np.median(core_f[ch // 2 :][bot_m], axis=0)))),
            )
    if cw >= 4:
        lef_m, rig_m = plain_2d[:, : cw // 2], plain_2d[:, cw // 2 :]
        if int(np.count_nonzero(lef_m)) >= 4 and int(np.count_nonzero(rig_m)) >= 4:
            bg_half_shift = max(
                bg_half_shift,
                float(np.max(np.abs(np.median(core_f[:, : cw // 2][lef_m], axis=0) - np.median(core_f[:, cw // 2 :][rig_m], axis=0)))),
            )

    # Detect dual-polarity text (e.g., bright text with dark drop-shadow or dark text with bright glow halo):
    # require both polarities to be present AND the minor polarity to hug the major polarity closely.
    dual_polarity = False
    pos_2d = (delta_2d > 40.0) & core_mask_2d
    neg_2d = (delta_2d < -40.0) & core_mask_2d
    pos_cnt = int(np.count_nonzero(pos_2d))
    neg_cnt = int(np.count_nonzero(neg_2d))
    denom_px = max(1, len(core_px))
    pf, nf = pos_cnt / denom_px, neg_cnt / denom_px
    if min(pf, nf) >= 0.03 and min(pf, nf) >= 0.18 * max(pf, nf):
        if min(pf, nf) >= 0.15:
            dual_polarity = True
        else:
            major_2d = pos_2d if pos_cnt >= neg_cnt else neg_2d
            minor_2d = neg_2d if pos_cnt >= neg_cnt else pos_2d
            k_adj = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
            adj_cnt = int(np.count_nonzero(minor_2d & (cv2.dilate(major_2d.astype(np.uint8), k_adj) > 0)))
            dual_polarity = (adj_cnt / max(1, min(pos_cnt, neg_cnt))) >= 0.72

    return {
        "bg_uniform": bg_std < 10.0 and plain_ratio >= 0.55 and bg_span < 8.0 and bg_half_shift < 6.0,
        "bg_std": bg_std,
        "bg_bgr": bg_bgr,
        "fg_bgr": fg_bgr,
        "fg_mode": fg_mode,
        "chromatic": chromatic,
        "dual_polarity": dual_polarity,
    }


def _dilate_1d_bool(v: Any) -> Any:
    out = v.copy()
    if len(v) > 1:
        out[:-1] |= v[1:]
        out[1:] |= v[:-1]
    return out


def _continues_outside(comp_bool: Any, cont_edges: tuple[Any, Any, Any, Any]) -> bool:
    import numpy as np

    c_top, c_bot, c_left, c_right = cont_edges
    return bool(
        np.any(comp_bool[0, :] & c_top)
        or np.any(comp_bool[-1, :] & c_bot)
        or np.any(comp_bool[:, 0] & c_left)
        or np.any(comp_bool[:, -1] & c_right)
    )


def _segment_perp_dist(pts_bgr: Any, bg_ref: Any, fg_vec: Any) -> tuple[Any, Any]:
    """Per-pixel perpendicular distance to the `[bg, fg]` BGR segment and Euclidean distance to `fg`."""
    import numpy as np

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


def _protect_solid_blobs(
    comp: Any,
    *,
    k_blob: Any,
    k_blob_guard: Any,
    roi_f: Any,
    fg_vec: Any,
    cont_edges: tuple[Any, Any, Any, Any],
) -> tuple[Any, Any, bool]:
    """Branch 1: protect thick solid regions touching & continuing past the ROI border (page margins, shapes).

    Requires at least one true interior seed (`BORDER_CONSTANT=0`) plus exterior continuation so thin
    edge-touching letter stems are never falsely inflated by `BORDER_REPLICATE`, while genuine margins/shapes
    keep their outer strip intact. Distinct-color shapes protect only shape pixels so dark text sitting on top
    is erased and TELEA-inpainted seamlessly.
    """
    import cv2
    import numpy as np

    rh, rw = comp.shape
    keep_blob = np.zeros_like(comp)
    blob_covered = np.zeros((rh, rw), dtype=bool)
    has_distinct_surface = False

    raw_zero = cv2.morphologyEx(comp, cv2.MORPH_OPEN, k_blob, borderType=cv2.BORDER_CONSTANT, borderValue=0)
    if not np.any(raw_zero):
        return keep_blob, blob_covered, has_distinct_surface

    raw_rep = cv2.morphologyEx(comp, cv2.MORPH_OPEN, k_blob, borderType=cv2.BORDER_REPLICATE)
    bn, blabels, bstats, _ = cv2.connectedComponentsWithStats(raw_rep, connectivity=8)
    for bk in range(1, bn):
        bx, by, bcw, bch = bstats[bk, :4]
        if not (bx == 0 or by == 0 or bx + bcw >= rw or by + bch >= rh):
            continue
        bk_mask = blabels == bk
        if not np.any(raw_zero[bk_mask]) or not _continues_outside(bk_mask, cont_edges):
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

    return keep_blob, blob_covered, has_distinct_surface


def _is_aa_text_fringe(line_col: Any, bg_vec: Any, fg_vec: Any, neighbor_slices: list[Any]) -> bool:
    """Return True if a candidate line row/column is an anti-aliased fringe along `[bg, fg]` hugging a fg stroke."""
    import numpy as np

    if bg_vec is None or not neighbor_slices:
        return False
    seg = fg_vec - bg_vec
    seg_len2 = float(np.dot(seg, seg))
    if seg_len2 <= 1e-3:
        return False
    t = max(0.0, min(1.0, float(np.dot(line_col - bg_vec, seg)) / seg_len2))
    proj = bg_vec + t * seg
    if float(np.linalg.norm(line_col - proj)) >= 25.0:
        return False
    return any(
        float(np.mean(np.linalg.norm(pts_adj - fg_vec, axis=1) < 45.0)) >= 0.45
        for pts_adj in neighbor_slices
        if len(pts_adj) > 0
    )


def _filter_straight_line_pixels(
    line_mask: Any,
    *,
    horizontal: bool,
    roi_f: Any,
    fg_vec: Any,
    bg_vec: Any = None,
    edge_x: int,
    edge_y: int,
    cont_edges: tuple[Any, Any, Any, Any],
    real_cont_edges: tuple[Any, Any, Any, Any] | None = None,
) -> Any:
    """Branch 2 pixel filter: keep distinct-color gridlines/contours and same-color perimeter borders/axes."""
    import numpy as np

    if fg_vec is None or roi_f is None or not np.any(line_mask):
        return line_mask
    rh, rw = line_mask.shape
    cont_top, cont_bot, cont_left, cont_right = cont_edges
    r_top, r_bot, r_left, r_right = real_cont_edges if real_cont_edges is not None else cont_edges
    out = np.zeros_like(line_mask)

    if horizontal:
        for r in np.where(np.any(line_mask > 0, axis=1))[0]:
            cols = np.where(line_mask[r] > 0)[0]
            pts = roi_f[r, cols]
            d_fg = np.linalg.norm(pts - fg_vec, axis=1)
            k_top = max(1, int(len(d_fg) * 0.35))
            line_col = np.median(pts[np.argsort(d_fg)[-k_top:]], axis=0)
            if float(np.linalg.norm(line_col - fg_vec)) >= 50.0:
                touches_real_ext = (cols[0] == 0 and bool(r_left[r])) or (cols[-1] == rw - 1 and bool(r_right[r]))
                neighbors = [roi_f[nr, cols] for nr in (r - 1, r + 1) if 0 <= nr < rh]
                if not touches_real_ext and _is_aa_text_fringe(line_col, bg_vec, fg_vec, neighbors):
                    continue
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
                touches_real_ext = (rows[0] == 0 and bool(r_top[c])) or (rows[-1] == rh - 1 and bool(r_bot[c]))
                neighbors = [roi_f[rows, nc] for nc in (c - 1, c + 1) if 0 <= nc < rw]
                if not touches_real_ext and _is_aa_text_fringe(line_col, bg_vec, fg_vec, neighbors):
                    continue
                d_line = np.linalg.norm(pts - line_col, axis=1)
                keep = (d_line <= 45.0) & (d_line < 0.8 * d_fg)
                out[rows[keep], c] = 255
            elif (c < edge_x or c >= rw - edge_x) and (
                (rows[0] == 0 and cont_top[c]) or (rows[-1] == rh - 1 and cont_bot[c])
            ):
                out[rows, c] = 255
    return out


def _protect_colored_curves(
    comp: Any,
    comp_bool: Any,
    *,
    blob_covered: Any,
    d_perp_map: Any,
    d_fg_map: Any,
    roi_f: Any,
    ext_bgr_f: Any,
    ext_distinct_map: Any,
    cc_edges: tuple[Any, Any, Any, Any],
    k_blob_guard: Any,
) -> tuple[Any, bool]:
    """Branch 3: protect thin diagonal/curved distinct-color lines, curves, and arrows (incl. sliced islands).

    Matches candidate off-segment pixels (`d_perp >= 45`, `d_fg >= 60`) against the exterior 2-px halo palette
    where the curve exits the ROI, then also recovers interior islands of the same curve sliced off from the
    border by crossing text strokes inside the same connected component.
    """
    import cv2
    import numpy as np

    keep_color = np.zeros_like(comp)
    core_color = comp_bool & (~blob_covered) & (d_perp_map >= 45.0) & (d_fg_map >= 60.0)
    if not np.any(core_color):
        return keep_color, False

    cc_top, cc_bot, cc_left, cc_right = cc_edges
    cn, clabels, cstats, _ = cv2.connectedComponentsWithStats(core_color.astype(np.uint8) * 255, connectivity=8)
    comp_palettes: list[Any] = []
    interior_cks: list[int] = []

    for ck in range(1, cn):
        if int(cstats[ck, cv2.CC_STAT_AREA]) < 8:
            continue
        ck_mask = clabels == ck
        if not _continues_outside(ck_mask, cc_edges):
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

    if not np.any(keep_color):
        return keep_color, False

    # Preserve the 1-px off-segment anti-aliased edge of the curve away from text strokes.
    text_core = (comp_bool & ((d_perp_map < 45.0) | (d_fg_map < 60.0))).astype(np.uint8) * 255
    near_text = cv2.dilate(text_core, k_blob_guard, iterations=1) > 0
    fringe = cv2.dilate(keep_color, k_blob_guard, iterations=1)
    fringe_keep = (fringe > 0) & comp_bool & (~blob_covered) & (~near_text) & (d_perp_map >= 18.0) & (d_fg_map >= 50.0)
    keep_color[fringe_keep] = 255
    return keep_color, True


def _structural_edge_mask(
    mask: Any,
    *,
    roi_bgr: Any = None,
    fg_bgr: list[int] | None = None,
    bg_bgr: Any = None,
    aa_bg_bgr: list[int] | None = None,
    pad: int = 3,
    ext_mask: Any = None,
    ext_bgr: Any = None,
    real_edges: tuple[bool, bool, bool, bool] = (True, True, True, True),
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

    if ext_mask is not None and ext_mask.shape == (rh + 4, rw + 4):
        cont_edges = (
            _dilate_1d_bool((ext_mask[1, 2:-2] > 0) & (ext_mask[0, 2:-2] > 0)),
            _dilate_1d_bool((ext_mask[-2, 2:-2] > 0) & (ext_mask[-1, 2:-2] > 0)),
            _dilate_1d_bool((ext_mask[2:-2, 1] > 0) & (ext_mask[2:-2, 0] > 0)),
            _dilate_1d_bool((ext_mask[2:-2, -2] > 0) & (ext_mask[2:-2, -1] > 0)),
        )
    else:
        cont_edges = (
            np.ones(rw, dtype=bool),
            np.ones(rw, dtype=bool),
            np.ones(rh, dtype=bool),
            np.ones(rh, dtype=bool),
        )
    has_top, has_bot, has_left, has_right = real_edges
    real_cont_edges = (
        cont_edges[0] if has_top else np.zeros(rw, dtype=bool),
        cont_edges[1] if has_bot else np.zeros(rw, dtype=bool),
        cont_edges[2] if has_left else np.zeros(rh, dtype=bool),
        cont_edges[3] if has_right else np.zeros(rh, dtype=bool),
    )

    blob_k = max(9, min(15, int(round(min(rh, rw) * 0.30)) | 1))
    k_blob = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (blob_k, blob_k))
    k_blob_guard = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    line_w = min(rw, max(20, int(round(rw * 0.45))))
    line_h = min(rh, max(16, int(round(rh * 0.85))))
    k_hline = cv2.getStructuringElement(cv2.MORPH_RECT, (line_w, 1)) if line_w >= 16 else None
    k_vline = cv2.getStructuringElement(cv2.MORPH_RECT, (1, line_h)) if line_h >= 14 else None

    fg_vec = np.array(fg_bgr, dtype=np.float32) if (roi_bgr is not None and fg_bgr is not None) else None
    aa_bg_ref = aa_bg_bgr if aa_bg_bgr is not None else (bg_bgr if isinstance(bg_bgr, (list, tuple)) and len(bg_bgr) == 3 else None)
    aa_bg_vec = np.array(aa_bg_ref, dtype=np.float32) if aa_bg_ref is not None else None
    roi_f = roi_bgr.astype(np.float32) if roi_bgr is not None else None
    edge_y = max(6, pad + 4)
    edge_x = max(6, pad + 4)

    # Precompute per-pixel perpendicular distance to the [bg, fg] colour segment in BGR space.
    # Anti-aliased text strokes lie along [bg, fg] (d_perp ~ 0), whereas distinct-color curves, arrows,
    # and leader lines sit far off the segment and continue outside the ROI on the exterior halo.
    d_perp_map: Any = None
    d_fg_map: Any = None
    ext_distinct_map: Any = None
    ext_bgr_f: Any = None
    cc_edges = cont_edges
    if fg_vec is not None and roi_f is not None and bg_bgr is not None:
        bg_raw = np.asarray(bg_bgr, dtype=np.float32)
        bg_arr = bg_raw if bg_raw.shape == roi_f.shape else bg_raw.reshape(1, 1, 3)
        d_perp_map, d_fg_map = _segment_perp_dist(roi_f, bg_arr, fg_vec)
        if ext_bgr is not None and ext_bgr.shape == (rh + 4, rw + 4, 3) and ext_mask is not None and ext_mask.shape == (rh + 4, rw + 4):
            ext_bg_ref = np.pad(bg_arr, ((2, 2), (2, 2), (0, 0)), mode="edge") if bg_arr.shape == roi_f.shape else bg_arr
            ext_bgr_f = ext_bgr.astype(np.float32)
            ext_d_perp, ext_d_fg = _segment_perp_dist(ext_bgr_f, ext_bg_ref, fg_vec)
            ext_distinct_map = (ext_mask > 0) & (ext_d_perp >= 35.0) & (ext_d_fg >= 50.0)
            cc_edges = (
                _dilate_1d_bool(ext_distinct_map[1, 2:-2] & ext_distinct_map[0, 2:-2]),
                _dilate_1d_bool(ext_distinct_map[-2, 2:-2] & ext_distinct_map[-1, 2:-2]),
                _dilate_1d_bool(ext_distinct_map[2:-2, 1] & ext_distinct_map[2:-2, 0]),
                _dilate_1d_bool(ext_distinct_map[2:-2, -2] & ext_distinct_map[2:-2, -1]),
            )

    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    for k in range(1, n):
        cx, cy, cw, ch = stats[k, :4]
        touches = cx == 0 or cy == 0 or cx + cw >= rw or cy + ch >= rh
        if not touches:
            continue
        comp_bool = labels == k
        if not _continues_outside(comp_bool, cont_edges):
            continue
        comp = comp_bool.astype(np.uint8) * 255
        is_large_span = ch >= 0.8 * rh or cw >= 0.5 * rw
        keep_struct = np.zeros_like(comp)
        blob_covered = np.zeros_like(comp_bool)

        if is_large_span:
            # 1) Thick solid regions touching the ROI border (page margins, colored graphic shapes).
            keep_struct, blob_covered, blob_distinct = _protect_solid_blobs(
                comp,
                k_blob=k_blob,
                k_blob_guard=k_blob_guard,
                roi_f=roi_f,
                fg_vec=fg_vec,
                cont_edges=cont_edges,
            )
            if blob_distinct:
                has_distinct_surface = True

            # 2) Long straight horizontal/vertical border, axis, or grid lines (zero-padded border so
            # edge-touching letter stems are never falsely extended by OpenCV's default 255 erosion border).
            if k_hline is not None:
                raw_h = cv2.morphologyEx(comp, cv2.MORPH_OPEN, k_hline, borderType=cv2.BORDER_CONSTANT, borderValue=0)
                keep_struct = cv2.bitwise_or(
                    keep_struct,
                    _filter_straight_line_pixels(
                        raw_h,
                        horizontal=True,
                        roi_f=roi_f,
                        fg_vec=fg_vec,
                        bg_vec=aa_bg_vec,
                        edge_x=edge_x,
                        edge_y=edge_y,
                        cont_edges=cont_edges,
                        real_cont_edges=real_cont_edges,
                    ),
                )
            if k_vline is not None:
                raw_v = cv2.morphologyEx(comp, cv2.MORPH_OPEN, k_vline, borderType=cv2.BORDER_CONSTANT, borderValue=0)
                keep_struct = cv2.bitwise_or(
                    keep_struct,
                    _filter_straight_line_pixels(
                        raw_v,
                        horizontal=False,
                        roi_f=roi_f,
                        fg_vec=fg_vec,
                        bg_vec=aa_bg_vec,
                        edge_x=edge_x,
                        edge_y=edge_y,
                        cont_edges=cont_edges,
                        real_cont_edges=real_cont_edges,
                    ),
                )

        # 3) Thin diagonal/curved distinct-color lines, curves, and arrows touching & continuing past the ROI.
        if d_perp_map is not None and d_fg_map is not None:
            keep_color, has_color = _protect_colored_curves(
                comp,
                comp_bool,
                blob_covered=blob_covered,
                d_perp_map=d_perp_map,
                d_fg_map=d_fg_map,
                roi_f=roi_f,
                ext_bgr_f=ext_bgr_f,
                ext_distinct_map=ext_distinct_map,
                cc_edges=cc_edges,
                k_blob_guard=k_blob_guard,
            )
            if has_color:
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
    angle_deg: float = 0.0,
) -> tuple[str, list[int], int]:
    """Erase the text strokes inside `box_px`; return `(fg_mode, fg_bgr, erased_pixels)`.

    Only stroke pixels are touched: a uniform background is restored by filling them with its colour, any other
    background by TELEA inpainting. Thick edge-touching background regions (page around a pill/badge), straight
    border/axis lines at the ROI perimeter, distinct-color graphic shapes, and gridlines/contours are preserved
    while text strokes attached to, crossing, or sitting on top of them are erased cleanly. For slanted labels
    (`angle_deg` not a multiple of 90), erasing is constrained to the oriented text band inside `box_px` so the
    empty triangular corners do not clip adjacent arrows, tick numbers, or chart curves.
    """
    import cv2
    import numpy as np

    h, w = img_bgr.shape[:2]
    x0 = max(0, box_px[0] - pad)
    y0 = max(0, box_px[1] - pad)
    x1 = min(w, box_px[2] + pad)
    y1 = min(h, box_px[3] + pad)

    roi = img_bgr[y0:y1, x0:x1]
    if roi.size == 0:
        appear_empty = _estimate_box_appearance(img_bgr, x0, y0, x1, y1)
        return appear_empty["fg_mode"], appear_empty["fg_bgr"], 0

    rh, rw = roi.shape[:2]
    band_mask = _oriented_band_mask(
        rh,
        rw,
        cx=(box_px[0] + box_px[2]) * 0.5 - x0,
        cy=(box_px[1] + box_px[3]) * 0.5 - y0,
        eb_w=max(0, box_px[2] - box_px[0]),
        eb_h=max(0, box_px[3] - box_px[1]),
        angle_deg=angle_deg,
        pad=pad,
    )

    appear = _estimate_box_appearance(img_bgr, x0, y0, x1, y1, mask_roi=band_mask)
    fg_mode = appear["fg_mode"]
    mode = (erase_mode or "auto").strip().lower()
    if mode == "none":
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
        if appear.get("chromatic") or appear.get("dual_polarity"):
            effective_mode = "inpaint_both"
        else:
            effective_mode = "inpaint_light" if fg_mode == "light_on_dark" else "inpaint_dark"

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

    if band_mask is not None:
        mask = cv2.bitwise_and(mask, band_mask)

    # Preserve structural edge-touching regions (page background around pills, box borders, chart axes,
    # distinct-color shapes, gridlines/contours, and thin diagonal/curved colored lines/arrows) while
    # keeping attached, crossing, or overlapping text in the erase mask.
    protected, has_distinct_surface = _structural_edge_mask(
        mask,
        roi_bgr=roi,
        fg_bgr=fg_bgr_for_struct,
        bg_bgr=bg_for_struct,
        aa_bg_bgr=bg,
        pad=pad,
        ext_mask=ext_mask,
        ext_bgr=ext_bgr_padded,
        real_edges=(y0 >= 2, y1 <= h - 2, x0 >= 2, x1 <= w - 2),
    )
    mask[protected > 0] = 0

    dilate_k = 3 if min(roi.shape[:2]) <= 18 else 5
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (dilate_k, dilate_k))
    mask = cv2.dilate(mask, kernel, iterations=1)
    if band_mask is not None:
        mask = cv2.bitwise_and(mask, band_mask)
    mask[protected > 0] = 0
    erased_px = int(np.count_nonzero(mask))

    if bg_rgb is not None:
        fill = [int(bg_rgb[2]), int(bg_rgb[1]), int(bg_rgb[0])]
        roi[mask > 0] = fill
        return fg_mode, fg_bgr_for_struct, erased_px
    is_truly_flat = (
        appear["bg_uniform"]
        and (not appear.get("chromatic") or appear.get("bg_std", 0.0) < 3.0)
        and not appear.get("dual_polarity")
    )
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


__all__ = [
    "_erase_curved_arc",
    "_erase_rect_region",
    "_estimate_box_appearance",
    "_structural_edge_mask",
]
