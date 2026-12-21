"""Build dev/samples/long-doc-figure-hires-test.pdf: a minimal-text 36-page English technical note
for testing Step 2.5 selective hi-res re-rendering (`--scale 4.0`) across long-document subagent batches.

Usage: python -B dev/make_long_doc_figure_hires_test_pdf.py [out.pdf]

Layout (36 pages -> plan-chunks splits into 2 chunks: 1-18 and 19-36; 9 figures -> 2 Step 2.5 batches: 5 + 4):
- Minimal prose (1-2 short sentences per page) to keep Phase 2/3 fast and cheap.
- 4 CLEAR Group B figures (wide rasters, ~1218 px wide at 180 DPI -> no `--scale 4.0` re-render needed):
    p4  (Fig 1, Chunk 1): Seasonal Heat-Recovery Efficiency
    p15 (Fig 3, Chunk 1): Filter Static Pressure Drop by Grade
    p21 (Fig 6, Chunk 2): Daily Solar Collector Thermal Yield
    p34 (Fig 9, Chunk 2): Annual Fan Energy by Control Mode
- 5 BLURRY / SMALL-TEXT Group B figures (compact ~485 px wide at 180 DPI -> jump to ~745 px at `--scale 4.0`):
    p12 (Fig 2, Chunk 1, high-res raster): Inlet Silencer Attenuation Spectrum
    p17 (Fig 4 & Fig 5, Chunk 1, TWO blurry figures on the SAME page: raster top + vector bottom):
        - Fig 4 (top, high-res raster): Hydronic Pump Power Profile
        - Fig 5 (bottom, dense vector): Bypass Manifold Thermal Profile
    p25 (Fig 7, Chunk 2, high-res raster): Compressor Superheat Step Response
    p30 (Fig 8, Chunk 2, dense vector): Coil Surface Dewpoint Margin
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
COMPACT_W = 186.0
COL_GAP = 18.0
HEADER = "Building Thermal Systems · Field Measurement Compendium"
FOOTER_PREFIX = "Northport HVAC Engineering Series — Page"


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


def _make_clear_line_chart(
    *,
    title: str,
    ylabel: str,
    xlabel: str,
    y_ticks: list[int],
    x_ticks: list[str],
    series: list[tuple[str, list[float], tuple[int, int, int]]],
    threshold: tuple[float, str] | None = None,
) -> bytes:
    """Wide crisp line chart (1400x780 px -> 479x267 pt; ~26 px text at 180 DPI)."""
    w, h = 1400, 780
    img = Image.new("RGB", (w, h), (250, 251, 253))
    d = ImageDraw.Draw(img)
    d.rectangle([2, 2, w - 3, h - 3], outline=(195, 204, 216), width=3)

    f_title = _font(36, bold=True)
    f_lbl = _font(28, bold=True)
    f_tick = _font(24)
    f_leg = _font(25)

    d.text((70, 24), title, fill=(22, 36, 56), font=f_title)
    d.text((70, 78), ylabel, fill=(45, 62, 85), font=f_lbl)

    px0, py0, px1, py1 = 125, 128, 1330, 650
    d.rectangle([px0, py0, px1, py1], fill=(255, 255, 255), outline=(140, 155, 175), width=2)

    ymin, ymax = float(min(y_ticks)), float(max(y_ticks))
    for val in y_ticks:
        yy = int(py1 - (val - ymin) / (ymax - ymin) * (py1 - py0))
        d.line([px0, yy, px1, yy], fill=(226, 232, 240), width=2)
        d.text((px0 - 68, yy - 14), str(val), fill=(55, 65, 81), font=f_tick)

    xs = [int(px0 + i / (len(x_ticks) - 1) * (px1 - px0)) for i in range(len(x_ticks))]
    for xx, xtxt in zip(xs, x_ticks):
        d.line([xx, py0, xx, py1], fill=(235, 240, 246), width=2)
        d.text((xx - 20, py1 + 14), xtxt, fill=(55, 65, 81), font=f_tick)

    d.text((480, py1 + 60), xlabel, fill=(45, 62, 85), font=f_lbl)

    if threshold is not None:
        tval, tname = threshold
        yt = int(py1 - (tval - ymin) / (ymax - ymin) * (py1 - py0))
        for sx in range(px0 + 8, px1 - 8, 28):
            d.line([sx, yt, min(sx + 16, px1 - 8), yt], fill=(180, 83, 9), width=3)
        d.text((px0 + 28, yt - 36), tname, fill=(180, 83, 9), font=f_leg)

    for _sname, vals, col in series:
        pts = [(xx, int(py1 - (v - ymin) / (ymax - ymin) * (py1 - py0))) for xx, v in zip(xs, vals)]
        d.line(pts, fill=col, width=5)
        for cx, cy in pts:
            d.ellipse([cx - 7, cy - 7, cx + 7, cy + 7], fill=col, outline=(255, 255, 255), width=2)

    lx0, ly0, lx1, ly1 = 915, 152, 1305, 174 + len(series) * 48
    d.rectangle([lx0, ly0, lx1, ly1], fill=(255, 255, 255), outline=(148, 163, 184), width=2)
    for idx, (sname, _vals, col) in enumerate(series):
        yy = ly0 + 28 + idx * 46
        d.line([lx0 + 20, yy, lx0 + 68, yy], fill=col, width=5)
        d.text((lx0 + 82, yy - 15), sname, fill=(20, 30, 45), font=f_leg)

    return _png_bytes(img)


def _make_clear_bar_chart(
    *,
    title: str,
    ylabel: str,
    xlabel: str,
    y_ticks: list[int],
    groups: list[str],
    series: list[tuple[str, list[float], tuple[int, int, int]]],
    limit: tuple[float, str],
) -> bytes:
    """Wide crisp grouped bar chart (1400x760 px -> 479x260 pt; ~26 px text at 180 DPI)."""
    w, h = 1400, 760
    img = Image.new("RGB", (w, h), (250, 251, 253))
    d = ImageDraw.Draw(img)
    d.rectangle([2, 2, w - 3, h - 3], outline=(195, 204, 216), width=3)

    f_title = _font(36, bold=True)
    f_lbl = _font(28, bold=True)
    f_tick = _font(24)
    f_leg = _font(25)

    d.text((70, 24), title, fill=(22, 36, 56), font=f_title)
    d.text((70, 78), ylabel, fill=(45, 62, 85), font=f_lbl)

    px0, py0, px1, py1 = 125, 128, 1330, 635
    d.rectangle([px0, py0, px1, py1], fill=(255, 255, 255), outline=(140, 155, 175), width=2)

    ymax = float(max(y_ticks))
    for val in y_ticks:
        yy = int(py1 - val / ymax * (py1 - py0))
        d.line([px0, yy, px1, yy], fill=(226, 232, 240), width=2)
        d.text((px0 - 68, yy - 14), str(val), fill=(55, 65, 81), font=f_tick)

    n_groups = len(groups)
    group_w = (px1 - px0) / n_groups
    bar_w = 56 if len(series) == 3 else 74
    for gi, gl in enumerate(groups):
        gx = px0 + gi * group_w + group_w / 2.0
        for si, (_name, vals, col) in enumerate(series):
            offset = (si - (len(series) - 1) / 2.0) * (bar_w + 10)
            bx0 = int(gx + offset - bar_w / 2.0)
            bx1 = bx0 + bar_w
            by0 = int(py1 - vals[gi] / ymax * (py1 - py0))
            d.rectangle([bx0, by0, bx1, py1], fill=col, outline=(255, 255, 255), width=2)
        d.text((int(gx - 22), py1 + 14), gl, fill=(55, 65, 81), font=f_tick)

    lval, lname = limit
    y_lim = int(py1 - lval / ymax * (py1 - py0))
    for sx in range(px0 + 8, px1 - 8, 28):
        d.line([sx, y_lim, min(sx + 16, px1 - 8), y_lim], fill=(185, 28, 28), width=3)
    d.text((px0 + 490, y_lim - 36), lname, fill=(185, 28, 28), font=f_leg)

    d.text((495, py1 + 58), xlabel, fill=(45, 62, 85), font=f_lbl)

    lx0, ly0, lx1, ly1 = px0 + 24, py0 + 18, px0 + 445, py0 + 36 + len(series) * 42
    d.rectangle([lx0, ly0, lx1, ly1], fill=(255, 255, 255), outline=(148, 163, 184), width=2)
    for idx, (name, _vals, col) in enumerate(series):
        yy = ly0 + 18 + idx * 42
        d.rectangle([lx0 + 18, yy + 4, lx0 + 48, yy + 26], fill=col)
        d.text((lx0 + 62, yy), name, fill=(20, 30, 45), font=f_leg)

    return _png_bytes(img)


def _make_blurry_compact_raster(
    *,
    title: str,
    ylabel: str,
    xlabel: str,
    y_ticks: list[int],
    x_ticks: list[str],
    series: list[tuple[str, list[float], tuple[int, int, int]]],
    band: tuple[float, float, str, tuple[int, int, int], tuple[int, int, int]],
) -> bytes:
    """High-res raster (2200x1430 px) placed into a compact 186x121 pt box.

    At 180 DPI extract (~485x324 px): text is ~7 px tall (blurry, OCR misses most/all labels).
    At `--scale 4.0` (~745x481 px): text is ~11-12 px tall (sharp, OCR reads all labels cleanly).
    """
    w, h = 2200, 1430
    img = Image.new("RGB", (w, h), (250, 251, 253))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(185, 196, 210), width=5)

    f_title = _font(36, bold=True)
    f_lbl = _font(31)
    f_txt = _font(30)
    f_tick = _font(28)

    d.text((88, 34), title, fill=(20, 34, 54), font=f_title)
    d.text((88, 96), ylabel, fill=(45, 62, 85), font=f_lbl)

    px0, py0, px1, py1 = 175, 165, 2105, 1210
    d.rectangle([px0, py0, px1, py1], fill=(255, 255, 255), outline=(130, 145, 165), width=4)

    bf0, bf1, b_label, b_fill, b_col = band
    zx0 = int(px0 + bf0 * (px1 - px0))
    zx1 = int(px0 + bf1 * (px1 - px0))
    d.rectangle([zx0, py0 + 4, zx1, py1 - 4], fill=b_fill)
    d.text((zx0 + 36, py0 + 36), b_label, fill=b_col, font=f_lbl)

    ymin, ymax = float(min(y_ticks)), float(max(y_ticks))
    for val in y_ticks:
        yy = int(py1 - (val - ymin) / (ymax - ymin) * (py1 - py0))
        d.line([px0, yy, px1, yy], fill=(224, 231, 239), width=3)
        d.text((px0 - 82, yy - 16), str(val), fill=(55, 65, 81), font=f_tick)

    b_xs = [int(px0 + i / (len(x_ticks) - 1) * (px1 - px0)) for i in range(len(x_ticks))]
    for bx, bname in zip(b_xs, x_ticks):
        d.line([bx, py0, bx, py1], fill=(232, 238, 245), width=3)
        d.text((bx - 22, py1 + 22), bname, fill=(55, 65, 81), font=f_tick)

    d.text((735, py1 + 92), xlabel, fill=(45, 62, 85), font=f_lbl)

    for idx, (_sname, vals, col) in enumerate(series):
        pts = [(bx, int(py1 - (v - ymin) / (ymax - ymin) * (py1 - py0))) for bx, v in zip(b_xs, vals)]
        d.line(pts, fill=col, width=8 if idx < 2 else 6)
        if idx == 0:
            for cx, cy in pts:
                d.ellipse([cx - 13, cy - 13, cx + 13, cy + 13], fill=col, outline=(255, 255, 255), width=4)
        elif idx == 1:
            for cx, cy in pts:
                d.rectangle([cx - 11, cy - 11, cx + 11, cy + 11], fill=col, outline=(255, 255, 255), width=4)

    lx0, ly0, lx1, ly1 = px0 + 36, py0 + 36, px0 + 575, py0 + 48 + len(series) * 68
    d.rectangle([lx0, ly0, lx1, ly1], fill=(255, 255, 255), outline=(148, 163, 184), width=3)
    for idx, (sname, _vals, col) in enumerate(series):
        yy = ly0 + 46 + idx * 66
        d.line([lx0 + 24, yy, lx0 + 96, yy], fill=col, width=8 if idx < 2 else 6)
        d.text((lx0 + 112, yy - 18), sname, fill=(20, 30, 45), font=f_txt)

    return _png_bytes(img)


def _draw_blurry_vector_chart(
    page: pymupdf.Page,
    rect: pymupdf.Rect,
    *,
    title: str,
    ylabel: str,
    xlabel: str,
    y_ticks: list[int],
    x_ticks: list[str],
    curve_a_fn,
    curve_b_fn,
    zero_val: float,
    pills: list[tuple[tuple[float, float, float, float], str, tuple[float, float, float]]],
) -> None:
    """Compact dense vector chart (186x124 pt, >45 primitives, 2.6-3.1 pt vector labels)."""
    x0, y0, x1, y1 = rect.x0, rect.y0, rect.x1, rect.y1
    sh = page.new_shape()
    sh.draw_rect(rect)
    sh.finish(color=(0.72, 0.77, 0.83), fill=(0.98, 0.985, 0.992), width=0.6)

    px0, py0, px1, py1 = x0 + 24, y0 + 22, x1 - 10, y1 - 21
    sh.draw_rect(pymupdf.Rect(px0, py0, px1, py1))
    sh.finish(color=(0.55, 0.62, 0.70), fill=(1, 1, 1), width=0.5)

    n_strips = 24
    sw = (px1 - px0) / n_strips
    for i in range(n_strips):
        t = i / (n_strips - 1)
        r = 0.88 + 0.11 * t
        g = 0.94 - 0.06 * abs(t - 0.5) * 2
        b = 0.99 - 0.14 * t
        sh.draw_rect(pymupdf.Rect(px0 + i * sw, py0 + 0.5, px0 + (i + 1) * sw, py1 - 0.5))
        sh.finish(color=None, fill=(r, g, b), width=0)

    for frac in (0.25, 0.5, 0.75):
        gy = py0 + frac * (py1 - py0)
        sh.draw_line(pymupdf.Point(px0, gy), pymupdf.Point(px1, gy))
        sh.finish(color=(0.82, 0.86, 0.90), width=0.35)
    for frac in (0.2, 0.4, 0.6, 0.8):
        gx = px0 + frac * (px1 - px0)
        sh.draw_line(pymupdf.Point(gx, py0), pymupdf.Point(gx, py1))
        sh.finish(color=(0.84, 0.88, 0.92), width=0.35)

    ymin, ymax = float(min(y_ticks)), float(max(y_ticks))
    pts_a: list[pymupdf.Point] = []
    pts_b: list[pymupdf.Point] = []
    for i in range(25):
        u = i / 24.0
        xx = px0 + u * (px1 - px0)
        ya = py1 - (curve_a_fn(u) - ymin) / (ymax - ymin) * (py1 - py0)
        yb = py1 - (curve_b_fn(u) - ymin) / (ymax - ymin) * (py1 - py0)
        pts_a.append(pymupdf.Point(xx, ya))
        pts_b.append(pymupdf.Point(xx, yb))

    sh.draw_polyline(pts_a)
    sh.finish(color=(0.11, 0.31, 0.85), width=1.0, closePath=False)
    sh.draw_polyline(pts_b)
    sh.finish(color=(0.75, 0.14, 0.14), width=1.0, closePath=False)

    for idx in range(0, 25, 4):
        sh.draw_circle(pts_a[idx], 1.3)
        sh.finish(color=(1, 1, 1), fill=(0.11, 0.31, 0.85), width=0.35)
        sh.draw_circle(pts_b[idx], 1.3)
        sh.finish(color=(1, 1, 1), fill=(0.75, 0.14, 0.14), width=0.35)

    y_zero = py1 - (zero_val - ymin) / (ymax - ymin) * (py1 - py0)
    sh.draw_line(pymupdf.Point(px0, y_zero), pymupdf.Point(px1, y_zero))
    sh.finish(color=(0.05, 0.45, 0.55), width=0.5, dashes="[3 2] 0")

    for (rx0, ry0, rx1, ry1), _label, col in pills:
        sh.draw_rect(pymupdf.Rect(px0 + rx0, py0 + ry0, px0 + rx1, py0 + ry1))
        sh.finish(color=col, fill=(1, 1, 1), width=0.35)
    sh.commit()

    page.insert_text((x0 + 7, y0 + 8.5), title, fontsize=3.1, fontname="hebo", color=(0.08, 0.14, 0.22))
    page.insert_text((x0 + 7, y0 + 15.5), ylabel, fontsize=2.7, fontname="helv", color=(0.18, 0.25, 0.34))
    page.insert_text((px0 + 30, y1 - 4.5), xlabel, fontsize=2.7, fontname="helv", color=(0.18, 0.25, 0.34))

    for val in y_ticks:
        yy = py1 - (val - ymin) / (ymax - ymin) * (py1 - py0)
        page.insert_text((x0 + 7, yy + 1.1), f"{val}", fontsize=2.6, fontname="helv", color=(0.25, 0.30, 0.36))
    for idx, txt in enumerate(x_ticks):
        gx = px0 + idx / (len(x_ticks) - 1) * (px1 - px0) - 3.5
        page.insert_text((gx, py1 + 6.0), txt, fontsize=2.6, fontname="helv", color=(0.25, 0.30, 0.36))

    for (rx0, ry0, _rx1, _ry1), label, col in pills:
        page.insert_text((px0 + rx0 + 2.5, py0 + ry0 + 5.6), label, fontsize=2.65, fontname="helv", color=col)


def _add_chrome(page: pymupdf.Page, pno: int) -> None:
    page.insert_text((X0, 36), HEADER, fontsize=8.5, fontname="helv", color=(0.42, 0.46, 0.52))
    sh = page.new_shape()
    sh.draw_line(pymupdf.Point(X0, 42), pymupdf.Point(X1, 42))
    sh.finish(color=(0.82, 0.85, 0.89), width=0.5)
    sh.commit()
    page.insert_text((X0, H - 30), f"{FOOTER_PREFIX} {pno}", fontsize=8.5, fontname="helv", color=(0.42, 0.46, 0.52))


def _write_para(
    page: pymupdf.Page,
    rect: pymupdf.Rect,
    text: str,
    *,
    size: float = 10.2,
    bold: bool = False,
    color: tuple[float, float, float] = (0.12, 0.16, 0.22),
) -> float:
    fontname = "hebo" if bold else "helv"
    rc = page.insert_textbox(rect, text, fontsize=size, fontname=fontname, color=color, lineheight=1.35)
    used = rect.height - rc if rc >= 0 else rect.height
    return rect.y0 + used


def _short_note(pno: int) -> tuple[str, str]:
    topics = [
        ("Site Instrumentation", "Ambient temperature and static pressure sensors were calibrated prior to each test interval."),
        ("Airflow Balancing", "Supply and exhaust dampers were trimmed to keep volumetric imbalance within 3% across operating speeds."),
        ("Sensor Placement", "Averaging duct probes were installed six hydraulic diameters downstream of each elbow."),
        ("Data Logging", "Channel readings were sampled at 10 s intervals and averaged into 5 min steady-state bins."),
        ("Envelope Airtightness", "Blower-door verification confirmed negligible casing bypass leakage during rated operation."),
        ("Thermal Calibration", "Platinum resistance thermometers matched reference ice-bath readings within 0.05 °C."),
        ("Acoustic Background", "Anechoic chamber background noise remained at least 12 dB below measured duct outlet levels."),
        ("Filter Conditioning", "Clean filter elements were stabilized for two hours under dry ambient airflow before logging."),
        ("Defrost Control", "Differential pressure across the core triggered timed bypass modulation during frost buildup."),
        ("Hydronic Balancing", "Circuit balancing valves maintained uniform branch flow across all test manifolds."),
        ("Solar Irradiance", "Pyranometer measurements were logged in the collector plane throughout clear-sky days."),
        ("Valve Dynamics", "Step changes in evaporator load verified controller damping without hunting."),
    ]
    title, body = topics[(pno - 1) % len(topics)]
    return f"Section {pno}. {title}", body


def main(out: Path) -> None:
    doc = pymupdf.open()

    fig1_bytes = _make_clear_line_chart(
        title="Seasonal Heat-Recovery Efficiency",
        ylabel="Heat Recovery Efficiency (%)",
        xlabel="Supply Airflow Rate (m³/h)",
        y_ticks=[60, 70, 80, 90, 100],
        x_ticks=["50", "100", "150", "200", "250", "300"],
        series=[
            ("Counterflow Core", [94.5, 92.0, 89.2, 86.4, 83.2, 80.0], (29, 78, 216)),
            ("Winter Bypass Mode", [76.0, 74.3, 72.5, 70.6, 68.5, 66.2], (185, 28, 28)),
        ],
        threshold=(80.0, "Design Threshold"),
    )

    fig2_bytes = _make_blurry_compact_raster(
        title="Inlet Silencer Attenuation Spectrum",
        ylabel="Insertion Loss (dB)",
        xlabel="Octave Band Center Frequency (Hz)",
        y_ticks=[0, 10, 20, 30, 40],
        x_ticks=["63", "125", "250", "500", "1k", "2k", "4k"],
        series=[
            ("Mineral Wool Liner", [6.5, 13.0, 22.5, 31.0, 36.5, 33.0, 26.0], (15, 118, 110)),
            ("Perforated Baffle", [4.0, 8.5, 15.0, 22.5, 26.0, 22.0, 17.0], (124, 58, 237)),
            ("Unlined Metal Duct", [1.5, 2.5, 4.0, 6.0, 7.5, 6.5, 5.0], (100, 116, 139)),
        ],
        band=(0.44, 0.78, "Peak Damping Zone", (236, 253, 245), (6, 95, 70)),
    )

    fig3_bytes = _make_clear_bar_chart(
        title="Filter Static Pressure Drop by Grade",
        ylabel="Static Pressure Drop (Pa)",
        xlabel="Volumetric Flow Rate (L/s)",
        y_ticks=[0, 50, 100, 150, 200, 250],
        groups=["25", "50", "75", "100"],
        series=[
            ("Coarse Pre-Filter (G4)", [18, 36, 62, 94], (37, 99, 235)),
            ("Fine Filter (F7)", [34, 72, 118, 168], (13, 148, 136)),
            ("HEPA Cartridge (H13)", [58, 114, 176, 232], (217, 119, 6)),
        ],
        limit=(200.0, "Replacement Limit"),
    )

    fig4_bytes = _make_blurry_compact_raster(
        title="Hydronic Pump Power Profile",
        ylabel="Shaft Power (W)",
        xlabel="Loop Flow Rate (L/min)",
        y_ticks=[0, 25, 50, 75, 100],
        x_ticks=["5", "10", "15", "20", "25", "30"],
        series=[
            ("Fixed Speed Pump", [38, 48, 60, 73, 86, 97], (185, 28, 28)),
            ("Variable Speed Drive", [10, 18, 29, 43, 60, 79], (29, 78, 216)),
            ("Night Setback Mode", [6, 11, 17, 25, 34, 44], (100, 116, 139)),
        ],
        band=(0.35, 0.72, "Optimal Operating Band", (239, 246, 255), (30, 64, 175)),
    )

    fig6_bytes = _make_clear_bar_chart(
        title="Daily Solar Collector Thermal Yield",
        ylabel="Thermal Output (kWh/m²)",
        xlabel="Season of Operation",
        y_ticks=[0, 2, 4, 6, 8],
        groups=["Winter", "Spring", "Summer", "Autumn"],
        series=[
            ("Evacuated Tube Array", [2.6, 5.2, 7.1, 4.5], (217, 119, 6)),
            ("Flat Plate Collector", [1.8, 4.4, 6.4, 3.7], (37, 99, 235)),
        ],
        limit=(5.5, "Design Target"),
    )

    fig7_bytes = _make_blurry_compact_raster(
        title="Compressor Superheat Step Response",
        ylabel="Superheat Margin (K)",
        xlabel="Elapsed Time (min)",
        y_ticks=[0, 4, 8, 12, 16],
        x_ticks=["0", "2", "4", "6", "8", "10"],
        series=[
            ("Thermostatic Valve", [6.0, 11.2, 4.2, 10.6, 5.5, 8.2], (180, 83, 9)),
            ("Electronic Expansion Valve", [6.0, 8.4, 6.9, 7.3, 7.1, 7.0], (15, 118, 110)),
            ("Setpoint Reference", [7.0, 7.0, 7.0, 7.0, 7.0, 7.0], (100, 116, 139)),
        ],
        band=(0.45, 0.88, "Safe Stability Band", (236, 253, 245), (6, 95, 70)),
    )

    fig9_bytes = _make_clear_bar_chart(
        title="Annual Fan Energy by Control Mode",
        ylabel="Annual Energy (kWh/yr)",
        xlabel="Ventilation Zone",
        y_ticks=[0, 100, 200, 300, 400, 500],
        groups=["North", "South", "East", "West"],
        series=[
            ("Constant Volume", [295, 315, 270, 305], (100, 116, 139)),
            ("Scheduled Timer", [220, 240, 205, 230], (37, 99, 235)),
            ("Demand Controlled", [135, 155, 125, 145], (13, 148, 136)),
        ],
        limit=(340.0, "Benchmark Cap"),
    )

    col_l_x0, col_l_x1 = X0, X0 + COMPACT_W
    col_r_x0, col_r_x1 = col_l_x1 + COL_GAP, X1

    for pno in range(1, 37):
        page = doc.new_page(width=W, height=H)
        if pno == 1:
            y = _write_para(
                page,
                pymupdf.Rect(X0, 90, X1, 175),
                "Field Performance of Residential Thermal and Ventilation Subsystems",
                size=17.0,
                bold=True,
                color=(0.08, 0.14, 0.24),
            )
            _write_para(
                page,
                pymupdf.Rect(X0, y + 10, X1, y + 110),
                "M. Lindholm, T. Nguyen · Northport Institute\n\n"
                "This concise technical compendium records 36 short field notes and nine measured instrument charts "
                "covering heat recovery, acoustic attenuation, filtration, hydronic pumping, solar thermal output, "
                "and refrigeration control.",
            )
            continue

        _add_chrome(page, pno)
        sec_title, sec_body = _short_note(pno)
        y = _write_para(page, pymupdf.Rect(X0, 60, X1, 86), sec_title, size=12.0, bold=True, color=(0.08, 0.14, 0.24))
        y = _write_para(page, pymupdf.Rect(X0, y + 4, X1, y + 60), sec_body)

        if pno == 4:
            r = pymupdf.Rect(X0, y + 14, X1, y + 14 + 267)
            page.insert_image(r, stream=fig1_bytes)
            _write_para(
                page,
                pymupdf.Rect(X0, r.y1 + 8, X1, r.y1 + 48),
                "Figure 1. Seasonal sensible heat-recovery efficiency across supply airflow rates from 50 to 300 m³/h.",
                size=9.0,
                color=(0.25, 0.30, 0.38),
            )
        elif pno == 12:
            r = pymupdf.Rect(col_l_x0, y + 14, col_l_x1, y + 14 + 121)
            page.insert_image(r, stream=fig2_bytes)
            _write_para(
                page,
                pymupdf.Rect(col_l_x0, r.y1 + 6, col_l_x1, r.y1 + 52),
                "Figure 2. Octave-band insertion loss for three inlet silencer liners.",
                size=8.6,
                color=(0.25, 0.30, 0.38),
            )
            _write_para(
                page,
                pymupdf.Rect(col_r_x0, y + 14, col_r_x1, y + 160),
                "Mineral wool lining raises peak attenuation above 35 dB near 1 kHz compared with an unlined duct.",
            )
        elif pno == 15:
            r = pymupdf.Rect(X0, y + 14, X1, y + 14 + 260)
            page.insert_image(r, stream=fig3_bytes)
            _write_para(
                page,
                pymupdf.Rect(X0, r.y1 + 8, X1, r.y1 + 48),
                "Figure 3. Clean-filter static pressure drop across coarse (G4), fine (F7), and HEPA (H13) grades.",
                size=9.0,
                color=(0.25, 0.30, 0.38),
            )
        elif pno == 17:
            # TWO blurry figures on the SAME page (top: compact high-res raster; bottom: compact dense vector)
            r_top = pymupdf.Rect(col_l_x0, y + 12, col_l_x1, y + 12 + 121)
            page.insert_image(r_top, stream=fig4_bytes)
            cap_top = _write_para(
                page,
                pymupdf.Rect(col_l_x0, r_top.y1 + 6, col_l_x1, r_top.y1 + 50),
                "Figure 4. Hydronic shaft power demand under fixed-speed, variable-speed, and night setback modes.",
                size=8.6,
                color=(0.25, 0.30, 0.38),
            )
            _write_para(
                page,
                pymupdf.Rect(col_r_x0, y + 12, col_r_x1, y + 150),
                "Variable-speed pumping trims loop shaft power by nearly half across the mid-range operating band.",
            )

            bot_y = max(cap_top, y + 175) + 40
            r_bot = pymupdf.Rect(col_l_x0, bot_y, col_l_x1, bot_y + 124)
            _draw_blurry_vector_chart(
                page,
                r_bot,
                title="Bypass Manifold Thermal Profile",
                ylabel="Air Temperature (°C)",
                xlabel="Normalized Core Channel Position (x/L)",
                y_ticks=[-10, 0, 10, 20],
                x_ticks=["0.0", "0.25", "0.50", "0.75", "1.0"],
                curve_a_fn=lambda u: -6.0 + 25.0 * (u**0.85) + 1.0 * math.sin(u * math.pi),
                curve_b_fn=lambda u: 21.5 - 23.0 * (1.0 - u) ** 1.15 - 0.8 * math.sin(u * math.pi),
                zero_val=0.0,
                pills=[
                    ((5, 4, 58, 12.5), "Warm Exhaust Stream", (0.70, 0.12, 0.12)),
                    ((78, 22, 138, 30.5), "Fresh Supply Preheating", (0.10, 0.26, 0.75)),
                    ((70, 48, 128, 56.5), "Frost Protection Limit", (0.04, 0.40, 0.50)),
                    ((5, 68, 62, 76.5), "Condensate Drain Zone", (0.16, 0.22, 0.30)),
                ],
            )
            _write_para(
                page,
                pymupdf.Rect(col_l_x0, r_bot.y1 + 6, col_l_x1, r_bot.y1 + 52),
                "Figure 5. Axial air-temperature distribution inside the bypass manifold during -6 °C intake.",
                size=8.6,
                color=(0.25, 0.30, 0.38),
            )
            _write_para(
                page,
                pymupdf.Rect(col_r_x0, bot_y, col_r_x1, bot_y + 140),
                "Exhaust air crosses the frost protection limit near the drain zone, triggering timed defrost modulation.",
            )
        elif pno == 21:
            r = pymupdf.Rect(X0, y + 14, X1, y + 14 + 260)
            page.insert_image(r, stream=fig6_bytes)
            _write_para(
                page,
                pymupdf.Rect(X0, r.y1 + 8, X1, r.y1 + 48),
                "Figure 6. Seasonal daily solar collector thermal yield for evacuated-tube and flat-plate arrays.",
                size=9.0,
                color=(0.25, 0.30, 0.38),
            )
        elif pno == 25:
            r = pymupdf.Rect(col_l_x0, y + 14, col_l_x1, y + 14 + 121)
            page.insert_image(r, stream=fig7_bytes)
            _write_para(
                page,
                pymupdf.Rect(col_l_x0, r.y1 + 6, col_l_x1, r.y1 + 52),
                "Figure 7. Compressor discharge superheat settling response following a 30% evaporator load step.",
                size=8.6,
                color=(0.25, 0.30, 0.38),
            )
            _write_para(
                page,
                pymupdf.Rect(col_r_x0, y + 14, col_r_x1, y + 160),
                "Electronic expansion control keeps superheat inside the safe stability band within four minutes.",
            )
        elif pno == 30:
            r = pymupdf.Rect(col_l_x0, y + 14, col_l_x1, y + 14 + 124)
            _draw_blurry_vector_chart(
                page,
                r,
                title="Coil Surface Dewpoint Margin",
                ylabel="Surface Margin (°C)",
                xlabel="Entering Relative Humidity (%)",
                y_ticks=[-4, 0, 4, 8],
                x_ticks=["30", "45", "60", "75", "90"],
                curve_a_fn=lambda u: 7.2 - 9.8 * (u**1.1),
                curve_b_fn=lambda u: 5.5 - 8.6 * (u**1.05),
                zero_val=0.0,
                pills=[
                    ((6, 5, 58, 13.5), "Dry Coil Regime", (0.10, 0.26, 0.75)),
                    ((80, 18, 136, 26.5), "High Flow Chilled Coil", (0.70, 0.12, 0.12)),
                    ((70, 44, 134, 52.5), "Condensation Threshold", (0.04, 0.40, 0.50)),
                    ((8, 66, 68, 74.5), "Latent Cooling Zone", (0.16, 0.22, 0.30)),
                ],
            )
            _write_para(
                page,
                pymupdf.Rect(col_l_x0, r.y1 + 6, col_l_x1, r.y1 + 52),
                "Figure 8. Cooling-coil surface margin relative to entering air dewpoint across humidity levels.",
                size=8.6,
                color=(0.25, 0.30, 0.38),
            )
            _write_para(
                page,
                pymupdf.Rect(col_r_x0, y + 14, col_r_x1, y + 160),
                "Above 65% entering humidity, surface temperature crosses the condensation threshold into latent cooling.",
            )
        elif pno == 34:
            r = pymupdf.Rect(X0, y + 14, X1, y + 14 + 260)
            page.insert_image(r, stream=fig9_bytes)
            _write_para(
                page,
                pymupdf.Rect(X0, r.y1 + 8, X1, r.y1 + 48),
                "Figure 9. Annual fan electricity use across four building zones under three airflow control strategies.",
                size=9.0,
                color=(0.25, 0.30, 0.38),
            )

    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out, deflate=True, garbage=4)
    doc.close()
    print(f"Wrote {out} ({out.stat().st_size:,} bytes, 36 pages)")


if __name__ == "__main__":
    target = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else Path(__file__).resolve().parent / "samples" / "long-doc-figure-hires-test.pdf"
    )
    main(target)
