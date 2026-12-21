"""Build dev/samples/figure-hires-test.pdf: a 3-page English technical note with 2 clear and 2 small/blurry Group B figures.

Usage: python -B dev/make_figure_hires_test_pdf.py [out.pdf]

Purpose: test Step 2.5 selective high-resolution re-rendering (`si_figure.md` Section 2,
`render --scale 4.0` + `crop` -> `<fig>_hires.png`) on Group B figures with text labels:
- Page 1, Figure 1 (CLEAR, wide raster): crisp at default 180 DPI extract -> no re-render needed.
- Page 2, Figure 2 (BLURRY at 180 DPI, compact high-res raster): tiny ~9 px labels at 180 DPI,
  becomes sharp (~15 px) when re-rendered at `--scale 4.0` and cropped.
- Page 2, Figure 3 (CLEAR, wide raster): crisp at default 180 DPI extract -> no re-render needed.
- Page 3, Figure 4 (BLURRY at 180 DPI, compact dense vector chart): tiny ~9 px labels at 180 DPI,
  becomes sharp (~15 px) when re-rendered at `--scale 4.0` and cropped.
"""

from __future__ import annotations

import io
import math
import sys
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFont

W, H = 595.0, 842.0
X0, X1 = 58.0, 537.0
COL_GAP = 18.0
COL_W = (X1 - X0 - COL_GAP) / 2.0  # 230.5 pt
HEADER = "Building Ventilation Systems · Technical Evaluation Brief"


def _font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        ("arialbd.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf")
        if bold
        else ("arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf")
    )
    for name in candidates:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _make_fig1_clear() -> bytes:
    """Wide crisp line plot (1400x800 px -> placed at 479x274 pt; ~26 px text at 180 DPI)."""
    w, h = 1400, 800
    img = Image.new("RGB", (w, h), (250, 251, 253))
    d = ImageDraw.Draw(img)
    d.rectangle([2, 2, w - 3, h - 3], outline=(195, 204, 216), width=3)

    f_title = _font(36, bold=True)
    f_lbl = _font(28, bold=True)
    f_tick = _font(24)
    f_leg = _font(26)

    d.text((70, 26), "Seasonal Heat-Recovery Efficiency", fill=(22, 36, 56), font=f_title)
    d.text((70, 80), "Heat Recovery Efficiency (%)", fill=(45, 62, 85), font=f_lbl)

    px0, py0, px1, py1 = 125, 130, 1330, 675
    d.rectangle([px0, py0, px1, py1], fill=(255, 255, 255), outline=(140, 155, 175), width=2)

    # Horizontal grid + Y ticks (60..100%)
    for val in (60, 70, 80, 90, 100):
        yy = int(py1 - (val - 60) / 40.0 * (py1 - py0))
        d.line([px0, yy, px1, yy], fill=(226, 232, 240), width=2)
        d.text((px0 - 65, yy - 14), f"{val}%", fill=(55, 65, 81), font=f_tick)

    # Vertical grid + X ticks (50..300 m3/h)
    for val in (50, 100, 150, 200, 250, 300):
        xx = int(px0 + (val - 50) / 250.0 * (px1 - px0))
        d.line([xx, py0, xx, py1], fill=(235, 240, 246), width=2)
        d.text((xx - 22, py1 + 14), str(val), fill=(55, 65, 81), font=f_tick)

    d.text((485, py1 + 60), "Supply Airflow Rate (m³/h)", fill=(45, 62, 85), font=f_lbl)

    def _pt(xval: float, yval: float) -> tuple[int, int]:
        xx = int(px0 + (xval - 50.0) / 250.0 * (px1 - px0))
        yy = int(py1 - (yval - 60.0) / 40.0 * (py1 - py0))
        return xx, yy

    # Shaded uncertainty band around Counterflow Core
    xs = [50 + i * 10 for i in range(26)]
    upper = [_pt(x, 94.5 - 0.048 * (x - 50) - 0.00004 * (x - 50) ** 2 + 2.2) for x in xs]
    lower = [_pt(x, 94.5 - 0.048 * (x - 50) - 0.00004 * (x - 50) ** 2 - 2.2) for x in xs]
    d.polygon(upper + list(reversed(lower)), fill=(219, 234, 254))

    # Dashed design threshold at 80%
    y_thr = _pt(50, 80.0)[1]
    for sx in range(px0 + 8, px1 - 8, 28):
        d.line([sx, y_thr, min(sx + 16, px1 - 8), y_thr], fill=(180, 83, 9), width=3)
    d.text((px0 + 30, y_thr - 36), "Design Threshold", fill=(180, 83, 9), font=f_leg)

    # Curve 1: Counterflow Core
    c1 = [_pt(x, 94.5 - 0.048 * (x - 50) - 0.00004 * (x - 50) ** 2) for x in xs]
    d.line(c1, fill=(29, 78, 216), width=5)
    for x in (50, 100, 150, 200, 250, 300):
        cx, cy = _pt(x, 94.5 - 0.048 * (x - 50) - 0.00004 * (x - 50) ** 2)
        d.ellipse([cx - 8, cy - 8, cx + 8, cy + 8], fill=(29, 78, 216), outline=(255, 255, 255), width=2)

    # Curve 2: Winter Bypass Mode
    c2 = [_pt(x, 76.0 - 0.032 * (x - 50) - 0.00003 * (x - 50) ** 2) for x in xs]
    d.line(c2, fill=(185, 28, 28), width=5)
    for x in (50, 100, 150, 200, 250, 300):
        cx, cy = _pt(x, 76.0 - 0.032 * (x - 50) - 0.00003 * (x - 50) ** 2)
        d.rectangle([cx - 7, cy - 7, cx + 7, cy + 7], fill=(185, 28, 28), outline=(255, 255, 255), width=2)

    # Legend box
    lx0, ly0, lx1, ly1 = 910, 156, 1300, 315
    d.rectangle([lx0, ly0, lx1, ly1], fill=(255, 255, 255), outline=(148, 163, 184), width=2)
    d.line([lx0 + 20, ly0 + 34, lx0 + 70, ly0 + 34], fill=(29, 78, 216), width=5)
    d.text((lx0 + 84, ly0 + 18), "Counterflow Core", fill=(20, 30, 45), font=f_leg)
    d.line([lx0 + 20, ly0 + 84, lx0 + 70, ly0 + 84], fill=(185, 28, 28), width=5)
    d.text((lx0 + 84, ly0 + 68), "Winter Bypass Mode", fill=(20, 30, 45), font=f_leg)
    d.rectangle([lx0 + 20, ly0 + 122, lx0 + 70, ly0 + 142], fill=(219, 234, 254), outline=(147, 197, 253), width=2)
    d.text((lx0 + 84, ly0 + 116), "Measured Range", fill=(20, 30, 45), font=f_leg)

    return _png_bytes(img)


def _make_fig2_blurry_small_text() -> bytes:
    """High-res raster (2200x1430 px) placed in a compact 186x121 pt inset column.

    Font sizes 29-34 px on 2200x1430 correspond to 2.5-2.9 pt on the PDF page:
    - At 180 DPI extract (2.5x -> ~465x303 px): text is only ~6.5-7.5 px tall (visibly blurry/tiny; OCR struggles).
    - At `--scale 4.0` (4.0x -> ~744x484 px): text is ~10.5-12 px tall (sharp and cleanly readable by eye & OCR).
    """
    w, h = 2200, 1430
    img = Image.new("RGB", (w, h), (250, 251, 253))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(185, 196, 210), width=5)

    f_title = _font(36, bold=True)
    f_lbl = _font(31, bold=False)
    f_txt = _font(30, bold=False)
    f_tick = _font(28, bold=False)

    d.text((88, 34), "Inlet Silencer Attenuation Spectrum", fill=(20, 34, 54), font=f_title)
    d.text((88, 96), "Insertion Loss (dB)", fill=(45, 62, 85), font=f_lbl)

    px0, py0, px1, py1 = 175, 165, 2105, 1210
    d.rectangle([px0, py0, px1, py1], fill=(255, 255, 255), outline=(130, 145, 165), width=4)

    # Shaded peak damping zone around 500-2000 Hz
    zx0 = int(px0 + 0.44 * (px1 - px0))
    zx1 = int(px0 + 0.78 * (px1 - px0))
    d.rectangle([zx0, py0 + 4, zx1, py1 - 4], fill=(236, 253, 245))
    d.text((zx0 + 42, py0 + 36), "Peak Damping Zone", fill=(6, 95, 70), font=f_lbl)

    for val in (0, 10, 20, 30, 40):
        yy = int(py1 - val / 40.0 * (py1 - py0))
        d.line([px0, yy, px1, yy], fill=(224, 231, 239), width=3)
        d.text((px0 - 78, yy - 16), str(val), fill=(55, 65, 81), font=f_tick)

    bands = ["63", "125", "250", "500", "1k", "2k", "4k"]
    b_xs = [int(px0 + i / (len(bands) - 1) * (px1 - px0)) for i in range(len(bands))]
    for bx, bname in zip(b_xs, bands):
        d.line([bx, py0, bx, py1], fill=(232, 238, 245), width=3)
        d.text((bx - 22, py1 + 22), bname, fill=(55, 65, 81), font=f_tick)

    d.text((735, py1 + 92), "Octave Band Center Frequency (Hz)", fill=(45, 62, 85), font=f_lbl)

    def _y(db: float) -> int:
        return int(py1 - db / 40.0 * (py1 - py0))

    # Curve 1: Mineral Wool Liner
    vals1 = [6.5, 13.0, 22.5, 31.0, 36.5, 33.0, 26.0]
    pts1 = list(zip(b_xs, [_y(v) for v in vals1]))
    d.line(pts1, fill=(15, 118, 110), width=8)
    for cx, cy in pts1:
        d.ellipse([cx - 13, cy - 13, cx + 13, cy + 13], fill=(15, 118, 110), outline=(255, 255, 255), width=4)

    # Curve 2: Perforated Baffle
    vals2 = [4.0, 8.5, 15.0, 22.5, 26.0, 22.0, 17.0]
    pts2 = list(zip(b_xs, [_y(v) for v in vals2]))
    d.line(pts2, fill=(124, 58, 237), width=8)
    for cx, cy in pts2:
        d.rectangle([cx - 11, cy - 11, cx + 11, cy + 11], fill=(124, 58, 237), outline=(255, 255, 255), width=4)

    # Curve 3: Unlined Metal Duct
    vals3 = [1.5, 2.5, 4.0, 6.0, 7.5, 6.5, 5.0]
    pts3 = list(zip(b_xs, [_y(v) for v in vals3]))
    d.line(pts3, fill=(100, 116, 139), width=6)

    # Legend box (top left inside plot)
    lx0, ly0, lx1, ly1 = px0 + 36, py0 + 36, px0 + 520, py0 + 255
    d.rectangle([lx0, ly0, lx1, ly1], fill=(255, 255, 255), outline=(148, 163, 184), width=3)
    d.line([lx0 + 24, ly0 + 46, lx0 + 96, ly0 + 46], fill=(15, 118, 110), width=8)
    d.text((lx0 + 112, ly0 + 28), "Mineral Wool Liner", fill=(20, 30, 45), font=f_txt)
    d.line([lx0 + 24, ly0 + 112, lx0 + 96, ly0 + 112], fill=(124, 58, 237), width=8)
    d.text((lx0 + 112, ly0 + 94), "Perforated Baffle", fill=(20, 30, 45), font=f_txt)
    d.line([lx0 + 24, ly0 + 178, lx0 + 96, ly0 + 178], fill=(100, 116, 139), width=6)
    d.text((lx0 + 112, ly0 + 160), "Unlined Metal Duct", fill=(20, 30, 45), font=f_txt)

    return _png_bytes(img)


def _make_fig3_clear() -> bytes:
    """Wide crisp grouped bar + limit chart (1400x760 px -> placed at 479x260 pt; ~26 px text at 180 DPI)."""
    w, h = 1400, 760
    img = Image.new("RGB", (w, h), (250, 251, 253))
    d = ImageDraw.Draw(img)
    d.rectangle([2, 2, w - 3, h - 3], outline=(195, 204, 216), width=3)

    f_title = _font(36, bold=True)
    f_lbl = _font(28, bold=True)
    f_tick = _font(24)
    f_leg = _font(25)

    d.text((70, 24), "Filter Static Pressure Drop by Grade", fill=(22, 36, 56), font=f_title)
    d.text((70, 78), "Static Pressure Drop (Pa)", fill=(45, 62, 85), font=f_lbl)

    px0, py0, px1, py1 = 125, 128, 1330, 635
    d.rectangle([px0, py0, px1, py1], fill=(255, 255, 255), outline=(140, 155, 175), width=2)

    for val in (0, 50, 100, 150, 200, 250):
        yy = int(py1 - val / 250.0 * (py1 - py0))
        d.line([px0, yy, px1, yy], fill=(226, 232, 240), width=2)
        d.text((px0 - 65, yy - 14), str(val), fill=(55, 65, 81), font=f_tick)

    flows = ["25", "50", "75", "100"]
    series = [
        ("Coarse Pre-Filter (G4)", [18, 36, 62, 94], (37, 99, 235)),
        ("Fine Filter (F7)", [34, 72, 118, 168], (13, 148, 136)),
        ("HEPA Cartridge (H13)", [58, 114, 176, 232], (217, 119, 6)),
    ]
    n_groups = len(flows)
    group_w = (px1 - px0) / n_groups
    bar_w = 56
    for gi, fl in enumerate(flows):
        gx = px0 + gi * group_w + group_w / 2.0
        for si, (_name, vals, col) in enumerate(series):
            bx0 = int(gx + (si - 1.5) * (bar_w + 10))
            bx1 = bx0 + bar_w
            by0 = int(py1 - vals[gi] / 250.0 * (py1 - py0))
            d.rectangle([bx0, by0, bx1, py1], fill=col, outline=(255, 255, 255), width=2)
        d.text((int(gx - 18), py1 + 14), fl, fill=(55, 65, 81), font=f_tick)

    # Replacement limit dashed line at 200 Pa
    y_lim = int(py1 - 200 / 250.0 * (py1 - py0))
    for sx in range(px0 + 8, px1 - 8, 28):
        d.line([sx, y_lim, min(sx + 16, px1 - 8), y_lim], fill=(185, 28, 28), width=3)
    d.text((px0 + 485, y_lim - 36), "Replacement Limit", fill=(185, 28, 28), font=f_leg)

    d.text((495, py1 + 58), "Volumetric Flow Rate (L/s)", fill=(45, 62, 85), font=f_lbl)

    # Legend box (top-left)
    lx0, ly0, lx1, ly1 = px0 + 24, py0 + 18, px0 + 440, py0 + 158
    d.rectangle([lx0, ly0, lx1, ly1], fill=(255, 255, 255), outline=(148, 163, 184), width=2)
    for idx, (name, _vals, col) in enumerate(series):
        yy = ly0 + 18 + idx * 42
        d.rectangle([lx0 + 18, yy + 4, lx0 + 48, yy + 26], fill=col)
        d.text((lx0 + 62, yy), name, fill=(20, 30, 45), font=f_leg)

    return _png_bytes(img)


def _draw_fig4_blurry_vector(page: pymupdf.Page, rect: pymupdf.Rect) -> None:
    """Compact dense vector chart + thermal profile in a 230x148 pt column with 3.7-4.2 pt vector text.

    - High drawing count (>70 primitives) so it is unmistakably a Group B data/instrument figure.
    - At 180 DPI extract (2.5x -> ~575x370 px): text is only ~9-10 px tall (visibly blurry/tiny).
    - At `--scale 4.0` (4.0x -> ~920x592 px): text renders directly from PDF vectors at ~15-17 px (razor sharp).
    """
    x0, y0, x1, y1 = rect.x0, rect.y0, rect.x1, rect.y1
    sh = page.new_shape()
    sh.draw_rect(rect)
    sh.finish(color=(0.72, 0.77, 0.83), fill=(0.98, 0.985, 0.992), width=0.6)

    # Inner plot box
    px0, py0, px1, py1 = x0 + 24, y0 + 24, x1 - 10, y1 - 22
    sh.draw_rect(pymupdf.Rect(px0, py0, px1, py1))
    sh.finish(color=(0.55, 0.62, 0.70), fill=(1, 1, 1), width=0.5)

    # Vertical thermal-gradient stripes across the manifold (24 strips -> rich visual + Group B)
    n_strips = 24
    sw = (px1 - px0) / n_strips
    for i in range(n_strips):
        t = i / (n_strips - 1)
        r = 0.88 + 0.11 * t
        g = 0.94 - 0.06 * abs(t - 0.5) * 2
        b = 0.99 - 0.14 * t
        sh.draw_rect(pymupdf.Rect(px0 + i * sw, py0 + 0.5, px0 + (i + 1) * sw, py1 - 0.5))
        sh.finish(color=None, fill=(r, g, b), width=0)

    # Grid lines
    for frac in (0.25, 0.5, 0.75):
        gy = py0 + frac * (py1 - py0)
        sh.draw_line(pymupdf.Point(px0, gy), pymupdf.Point(px1, gy))
        sh.finish(color=(0.82, 0.86, 0.90), width=0.35)
    for frac in (0.2, 0.4, 0.6, 0.8):
        gx = px0 + frac * (px1 - px0)
        sh.draw_line(pymupdf.Point(gx, py0), pymupdf.Point(gx, py1))
        sh.finish(color=(0.84, 0.88, 0.92), width=0.35)

    # Smooth supply & exhaust temperature curves (25 points each)
    pts_sup: list[pymupdf.Point] = []
    pts_exh: list[pymupdf.Point] = []
    for i in range(25):
        u = i / 24.0
        xx = px0 + u * (px1 - px0)
        temp_sup = -6.0 + 25.0 * (u ** 0.85) + 1.0 * math.sin(u * math.pi)
        temp_exh = 21.5 - 23.0 * (1.0 - u) ** 1.15 - 0.8 * math.sin(u * math.pi)
        ys = py1 - (temp_sup + 10.0) / 35.0 * (py1 - py0)
        ye = py1 - (temp_exh + 10.0) / 35.0 * (py1 - py0)
        pts_sup.append(pymupdf.Point(xx, ys))
        pts_exh.append(pymupdf.Point(xx, ye))

    sh.draw_polyline(pts_sup)
    sh.finish(color=(0.11, 0.31, 0.85), width=1.0, closePath=False)
    sh.draw_polyline(pts_exh)
    sh.finish(color=(0.75, 0.14, 0.14), width=1.0, closePath=False)

    for idx in range(0, 25, 4):
        sh.draw_circle(pts_sup[idx], 1.3)
        sh.finish(color=(1, 1, 1), fill=(0.11, 0.31, 0.85), width=0.35)
        sh.draw_circle(pts_exh[idx], 1.3)
        sh.finish(color=(1, 1, 1), fill=(0.75, 0.14, 0.14), width=0.35)

    # Frost-risk marker line at 0 C
    y_zero = py1 - 10.0 / 35.0 * (py1 - py0)
    sh.draw_line(pymupdf.Point(px0, y_zero), pymupdf.Point(px1, y_zero))
    sh.finish(color=(0.05, 0.45, 0.55), width=0.5, dashes="[3 2] 0")

    # Small white callout pills inside plot so labels sit on clean background
    pills = [
        (pymupdf.Rect(px0 + 5, py0 + 4, px0 + 58, py0 + 12.5), (0.75, 0.14, 0.14)),
        (pymupdf.Rect(px0 + 78, py0 + 22, px0 + 138, py0 + 30.5), (0.11, 0.31, 0.85)),
        (pymupdf.Rect(px0 + 70, y_zero - 10.5, px0 + 128, y_zero - 2), (0.05, 0.45, 0.55)),
        (pymupdf.Rect(px0 + 5, py1 - 13, px0 + 62, py1 - 4.5), (0.20, 0.28, 0.38)),
    ]
    for r_pill, col in pills:
        sh.draw_rect(r_pill)
        sh.finish(color=col, fill=(1, 1, 1), width=0.35)
    sh.commit()

    # Tiny vector labels (2.6 - 3.1 pt -> ~6.5-7.8 px at 180 DPI, ~10.5-12.4 px at --scale 4.0)
    page.insert_text((x0 + 7, y0 + 9.0), "Bypass Manifold Thermal Profile", fontsize=3.1, fontname="hebo", color=(0.08, 0.14, 0.22))
    page.insert_text((x0 + 7, y0 + 16.0), "Air Temperature (°C)", fontsize=2.7, fontname="helv", color=(0.18, 0.25, 0.34))
    page.insert_text((px0 + 34, y1 - 4.5), "Normalized Core Channel Position (x/L)", fontsize=2.7, fontname="helv", color=(0.18, 0.25, 0.34))

    for val in (-10, 0, 10, 20):
        yy = py1 - (val + 10.0) / 35.0 * (py1 - py0)
        page.insert_text((x0 + 7, yy + 1.1), f"{val}", fontsize=2.6, fontname="helv", color=(0.25, 0.30, 0.36))
    for frac, txt in ((0.0, "0.0"), (0.25, "0.25"), (0.5, "0.50"), (0.75, "0.75"), (1.0, "1.0")):
        gx = px0 + frac * (px1 - px0) - 3.5
        page.insert_text((gx, py1 + 6.0), txt, fontsize=2.6, fontname="helv", color=(0.25, 0.30, 0.36))

    page.insert_text((px0 + 7.5, py0 + 9.5), "Warm Exhaust Stream", fontsize=2.65, fontname="helv", color=(0.70, 0.12, 0.12))
    page.insert_text((px0 + 80.5, py0 + 27.5), "Fresh Supply Preheating", fontsize=2.65, fontname="helv", color=(0.10, 0.26, 0.75))
    page.insert_text((px0 + 72.5, y_zero - 5.0), "Frost Protection Limit", fontsize=2.65, fontname="helv", color=(0.04, 0.40, 0.50))
    page.insert_text((px0 + 7.5, py1 - 7.5), "Condensate Drain Zone", fontsize=2.65, fontname="helv", color=(0.16, 0.22, 0.30))


def _add_chrome(page: pymupdf.Page, pno: int) -> None:
    page.insert_text((X0, 36), HEADER, fontsize=8.5, fontname="helv", color=(0.42, 0.46, 0.52))
    sh = page.new_shape()
    sh.draw_line(pymupdf.Point(X0, 42), pymupdf.Point(X1, 42))
    sh.finish(color=(0.82, 0.85, 0.89), width=0.5)
    sh.commit()
    page.insert_text((X1 - 36, H - 30), f"Page {pno}", fontsize=8.5, fontname="helv", color=(0.42, 0.46, 0.52))


def _write_para(page: pymupdf.Page, rect: pymupdf.Rect, text: str, *, size: float = 10.2, bold: bool = False, color=(0.12, 0.16, 0.22)) -> float:
    fontname = "hebo" if bold else "helv"
    rc = page.insert_textbox(rect, text, fontsize=size, fontname=fontname, color=color, lineheight=1.35)
    used = rect.height - rc if rc >= 0 else rect.height
    return rect.y0 + used


def main(out: Path) -> None:
    doc = pymupdf.open()

    # ---------------- Page 1: Intro + Figure 1 (CLEAR) ----------------
    p1 = doc.new_page(width=W, height=H)
    _add_chrome(p1, 1)
    y = _write_para(
        p1,
        pymupdf.Rect(X0, 62, X1, 130),
        "Thermal Efficiency and Acoustic Performance of Compact Heat-Recovery Ventilation Units",
        size=15.5,
        bold=True,
        color=(0.08, 0.14, 0.24),
    )
    y = _write_para(
        p1,
        pymupdf.Rect(X0, y + 4, X1, y + 26),
        "M. Lindholm, T. Nguyen · Indoor Climate Laboratory, Northport Institute",
        size=9.5,
        color=(0.35, 0.40, 0.48),
    )
    y = _write_para(
        p1,
        pymupdf.Rect(X0, y + 12, X1, y + 100),
        "1. Overview. Balanced mechanical ventilation with heat recovery reduces heating demand in airtight "
        "residential buildings while maintaining indoor air quality. This brief summarizes laboratory "
        "measurements of sensible thermal efficiency, inlet silencer insertion loss, filter pressure drop, "
        "and cold-weather bypass temperatures on a 300 m³/h residential unit.",
    )

    fig1_rect = pymupdf.Rect(X0, y + 14, X1, y + 14 + 274)
    p1.insert_image(fig1_rect, stream=_make_fig1_clear())
    y = _write_para(
        p1,
        pymupdf.Rect(X0, fig1_rect.y1 + 8, X1, fig1_rect.y1 + 52),
        "Figure 1. Measured sensible heat-recovery efficiency across supply airflow rates from 50 to 300 m³/h "
        "for the counterflow core and winter bypass operating modes.",
        size=9.2,
        color=(0.25, 0.30, 0.38),
    )
    _write_para(
        p1,
        pymupdf.Rect(X0, y + 14, X1, y + 120),
        "Across nominal residential flows (100–220 m³/h), the counterflow core remains well above the 80% "
        "design threshold. Engaging the winter bypass damper lowers sensible heat transfer as intended during "
        "shoulder-season night cooling.",
    )

    # ---------------- Page 2: Figure 2 (BLURRY compact) + Figure 3 (CLEAR wide) ----------------
    p2 = doc.new_page(width=W, height=H)
    _add_chrome(p2, 2)
    y = _write_para(
        p2,
        pymupdf.Rect(X0, 60, X1, 86),
        "2. Acoustic Attenuation and Filter Resistance",
        size=12.5,
        bold=True,
        color=(0.08, 0.14, 0.24),
    )

    # Left column: compact Figure 2 (high-res raster with tiny text -> blurry at 180 DPI, sharp at scale 4.0)
    compact_w = 186.0
    col_l_x0, col_l_x1 = X0, X0 + compact_w
    col_r_x0, col_r_x1 = col_l_x1 + COL_GAP, X1
    fig2_rect = pymupdf.Rect(col_l_x0, y + 10, col_l_x1, y + 10 + 121)
    p2.insert_image(fig2_rect, stream=_make_fig2_blurry_small_text())
    cap2_end = _write_para(
        p2,
        pymupdf.Rect(col_l_x0, fig2_rect.y1 + 6, col_l_x1, fig2_rect.y1 + 62),
        "Figure 2. Octave-band insertion loss measured for three inlet silencer configurations from 63 Hz to 4 kHz.",
        size=8.8,
        color=(0.25, 0.30, 0.38),
    )

    # Right column: concise prose alongside Figure 2
    _write_para(
        p2,
        pymupdf.Rect(col_r_x0, y + 10, col_r_x1, y + 215),
        "Inlet fan noise dominates the 500 Hz to 2 kHz octave bands. Adding a 40 mm mineral wool liner "
        "increases insertion loss by up to 29 dB relative to an unlined metal duct, keeping bedroom supply "
        "sound levels below 24 dBA at nominal flow.\n\n"
        "A perforated baffle cassette provides intermediate attenuation where compact duct depth prevents "
        "full-thickness acoustic lining.",
    )

    # Full-width Figure 3 (CLEAR)
    fig3_top = max(cap2_end, y + 225) + 14
    fig3_rect = pymupdf.Rect(X0, fig3_top, X1, fig3_top + 260)
    p2.insert_image(fig3_rect, stream=_make_fig3_clear())
    y3 = _write_para(
        p2,
        pymupdf.Rect(X0, fig3_rect.y1 + 8, X1, fig3_rect.y1 + 52),
        "Figure 3. Clean-filter static pressure drop as a function of volumetric flow rate across coarse (G4), "
        "fine (F7), and HEPA (H13) filter media.",
        size=9.2,
        color=(0.25, 0.30, 0.38),
    )
    _write_para(
        p2,
        pymupdf.Rect(X0, y3 + 10, X1, y3 + 95),
        "Coarse G4 and fine F7 filters remain below the 200 Pa replacement limit across the full test range, "
        "whereas HEPA H13 media requires reduced face velocity or dual-cartridge staging above 85 L/s.",
    )

    # ---------------- Page 3: Figure 4 (BLURRY compact vector) + Summary ----------------
    p3 = doc.new_page(width=W, height=H)
    _add_chrome(p3, 3)
    y = _write_para(
        p3,
        pymupdf.Rect(X0, 60, X1, 86),
        "3. Sub-Zero Manifold Thermal Profile and Conclusions",
        size=12.5,
        bold=True,
        color=(0.08, 0.14, 0.24),
    )

    fig4_rect = pymupdf.Rect(col_l_x0, y + 12, col_l_x1, y + 12 + 124)
    _draw_fig4_blurry_vector(p3, fig4_rect)
    cap4_end = _write_para(
        p3,
        pymupdf.Rect(col_l_x0, fig4_rect.y1 + 6, col_l_x1, fig4_rect.y1 + 62),
        "Figure 4. Axial air-temperature distribution inside the bypass manifold during -6 °C outdoor intake testing.",
        size=8.8,
        color=(0.25, 0.30, 0.38),
    )

    _write_para(
        p3,
        pymupdf.Rect(col_r_x0, y + 12, col_r_x1, y + 220),
        "During sub-zero outdoor intake (-6 °C, 84% RH), warm exhaust air transfers sensible and latent heat "
        "along the counterflow plates, preheating fresh supply air to 19 °C before room distribution.\n\n"
        "Because the exhaust stream crosses the 0 °C frost protection limit near the condensate drain zone, "
        "periodic defrost modulation is triggered whenever exhaust outlet temperature drops below 1 °C.",
    )

    _write_para(
        p3,
        pymupdf.Rect(X0, max(cap4_end, y + 228) + 18, X1, max(cap4_end, y + 228) + 150),
        "4. Summary. Combining a counterflow core with mineral-wool inlet attenuation and staged F7 filtration "
        "achieves above-84% thermal recovery at low acoustic output while avoiding excessive fan pressure drop. "
        "Controlled defrost staging protects the condensate drain zone during cold snaps without interrupting "
        "continuous supply ventilation.",
    )

    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out, deflate=True, garbage=4)
    doc.close()
    print(f"Wrote {out} ({out.stat().st_size:,} bytes)")


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "samples" / "figure-hires-test.pdf"
    main(target)
