"""Build dev/samples/diagram-behaviour-test.pdf, a 10-page synthetic English handbook full of figures. Dev-only.

It tests how the agent handles group A diagrams (rebuilt in HTML/CSS or inline SVG) against group B figures
(kept as pictures), in different places on the page. Figures, from easy to hard:

  group A (diagrams: boxes, text and connectors)
    Fig. 1   p1   full width       easy    three boxes in a row, straight arrows
    Fig. 2   p2   left column      easy    five steps in a vertical line
    Fig. 3   p2   right column     medium  four-stage cycle with curved arrows
    Fig. 4   p3   full width       medium  organisation chart: forks (T-shaped connectors), a dashed side link
    Fig. 5   p4   landscape page   hard    swimlane, three lanes: cross-lane arrows, a decision, a merge
    Fig. 6   p5   spans 2 columns  medium  timeline, labels alternately above and below the axis
    Fig. 8   p6   left column      medium  2 x 2 matrix with items placed in the quadrants
    Fig. 9   p6   right column     medium  pyramid with brackets at the side
    Fig. 10  p7   full width       hard    flowchart: three decisions, a loop back, two merges, a dashed note
    Fig. 11  p8   full width       hard    architecture: dashed group boxes, a cylinder, a two-way arrow,
                                           an arrow that ends on a group border, labels on connectors
    Fig. 12  p9   centred, 70 %    easy    a simple flowchart saved as a PNG (group A exception for pictures)
  group B (keep the picture)
    Fig. 7   p5   left column      vector scatter plot, 220 points (a data chart)
    Fig. 13  p9   full width       raster floor plan with a colour field and 6 English labels (Step 2.5)
    Fig. 14  p10  full width       vector line chart, three series with bands and point markers
  borderline
    Fig. 15  p10  left column      a simple vector bar chart with 3 bars: few drawings (group A by count) but a data
                                   chart; whatever the agent does, the values must stay exactly right

All names, institutions and data are fictitious (dev/samples/README.md says so; the PDF itself does not). The
document is HTML printed by Edge or Chrome in headless mode; the two pictures are drawn first (SVG captured to PNG
by the same browser; the colour field with numpy). Helpers and the page CSS come from make_layout_test_pdf.py.

  python -B dev/make_diagram_test_pdf.py [--out dev/samples/diagram-behaviour-test.pdf] [--browser PATH]
             [--keep DIR]   keep the HTML and the figure pictures in DIR for inspection
"""

from __future__ import annotations

import argparse
import base64
import io
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_layout_test_pdf import CSS as BASE_CSS  # noqa: E402
from make_layout_test_pdf import add_photo_noise, capture, find_browser, run_browser  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO / "dev" / "samples" / "diagram-behaviour-test.pdf"

FONT = "'Segoe UI', Arial, sans-serif"
INK, MUTED, LINE = "#1f2933", "#5b6470", "#3a3f47"
BLUE, BLUE_BG = "#2f6fb3", "#e8f0fb"
GREEN, GREEN_BG = "#2c8c55", "#e6f5ec"
ORANGE, ORANGE_BG = "#d18a1c", "#fff4e0"
PURPLE, PURPLE_BG = "#6d4fa3", "#f1ecf9"
GREY, GREY_BG = "#7d828a", "#f2f3f5"
RED = "#c0392b"

# --------------------------------------------------------------------------------------------------------------
# SVG helpers (1 viewBox unit = 1 CSS pixel at the size the figure is printed)
# --------------------------------------------------------------------------------------------------------------


def svg_open(fid: str, w: int, h: int, extra_defs: str = "") -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" font-family="{FONT}" fill="{INK}">'
            f'<defs><marker id="{fid}a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            f'orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{LINE}"/></marker>{extra_defs}</defs>')


def lines_text(cx: float, cy: float, lines: list[str] | tuple[str, ...], size: float = 11, weight: int = 400,
               colour: str = INK, gap: float | None = None, bold_first: bool = False) -> str:
    gap = gap or size * 1.25
    y0 = cy - gap * (len(lines) - 1) / 2 + size * 0.36
    out = []
    for i, text in enumerate(lines):
        w = 700 if (bold_first and i == 0) else weight
        out.append(f'<text x="{cx:g}" y="{y0 + i * gap:.1f}" font-size="{size}" font-weight="{w}" '
                   f'fill="{colour}" text-anchor="middle">{text}</text>')
    return "".join(out)


def box(cx: float, cy: float, w: float, h: float, lines, fill: str, stroke: str, size: float = 11,
        rx: float = 6, bold_first: bool = False, dash: str = "") -> str:
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<rect x="{cx - w / 2:g}" y="{cy - h / 2:g}" width="{w:g}" height="{h:g}" rx="{rx:g}" fill="{fill}" '
            f'stroke="{stroke}" stroke-width="1.6"{d}/>' + lines_text(cx, cy, lines, size, bold_first=bold_first))


def pill_node(cx: float, cy: float, w: float, h: float, lines, fill: str, stroke: str, size: float = 11) -> str:
    return box(cx, cy, w, h, lines, fill, stroke, size, rx=h / 2)


def diamond(cx: float, cy: float, w: float, h: float, lines, size: float = 10.5) -> str:
    pts = f"{cx},{cy - h / 2} {cx + w / 2},{cy} {cx},{cy + h / 2} {cx - w / 2},{cy}"
    return (f'<polygon points="{pts}" fill="{ORANGE_BG}" stroke="{ORANGE}" stroke-width="1.6"/>'
            + lines_text(cx, cy, lines, size))


def arrow(fid: str, d: str, dashed: bool = False, both: bool = False, colour: str = LINE) -> str:
    dash = ' stroke-dasharray="5 4"' if dashed else ""
    start = f' marker-start="url(#{fid}a)"' if both else ""
    return (f'<path d="{d}" fill="none" stroke="{colour}" stroke-width="1.5"{dash}{start} '
            f'marker-end="url(#{fid}a)"/>')


def line(d: str, dashed: bool = False, colour: str = LINE, width: float = 1.5) -> str:
    dash = ' stroke-dasharray="5 4"' if dashed else ""
    return f'<path d="{d}" fill="none" stroke="{colour}" stroke-width="{width}"{dash}/>'


def tag(cx: float, cy: float, text: str, colour: str, k: float = 1.0) -> str:
    """Yes/No label on a connector: a small pill with a border (k scales it)."""
    w, h = (8 + 6.2 * len(text)) * k, 16 * k
    return (f'<rect x="{cx - w / 2:.1f}" y="{cy - h / 2:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{h / 2:.1f}" '
            f'fill="#fff" stroke="{colour}" stroke-width="{1.2 * k:.1f}"/><text x="{cx:g}" y="{cy + 3.6 * k:.1f}" '
            f'font-size="{9.5 * k:.1f}" font-weight="700" fill="{colour}" text-anchor="middle">{text}</text>')


def note(x: float, y: float, text: str, size: float = 9.5, anchor: str = "middle", colour: str = MUTED,
         rotate: bool = False, italic: bool = True) -> str:
    rot = f' transform="rotate(-90 {x:g} {y:g})"' if rotate else ""
    style = ' font-style="italic"' if italic else ""
    return (f'<text x="{x:g}" y="{y:g}" font-size="{size}" fill="{colour}" text-anchor="{anchor}"{style}{rot}>'
            f'{text}</text>')


# --------------------------------------------------------------------------------------------------------------
# Group A diagrams
# --------------------------------------------------------------------------------------------------------------


def fig1_steps() -> str:
    f = "f1"
    out = [svg_open(f, 640, 110)]
    steps = (("1  Order parts", "from the approved list"), ("2  Assemble and test", "in the workshop"),
             ("3  Install and register", "in the classroom"))
    for i, lines in enumerate(steps):
        out.append(box(108 + i * 212, 55, 176, 64, lines, BLUE_BG, BLUE, 11.5, bold_first=True))
    out.append(arrow(f, "M196 55H230") + arrow(f, "M408 55H442"))
    return "".join(out) + "</svg>"


def fig2_install() -> str:
    f = "f2"
    out = [svg_open(f, 306, 276)]
    steps = (("Unpack the node", "and check all parts"), ("Mount it 1.1–1.5 m", "above the floor"),
             ("Connect the", "power supply"), ("Wait for the LED", "to turn green"),
             ("Scan the QR code", "to register the node"))
    for i, lines in enumerate(steps):
        cy = 24 + i * 57
        last = i == len(steps) - 1
        out.append(box(153, cy, 200, 40, lines, GREEN_BG if last else BLUE_BG, GREEN if last else BLUE, 10.5))
        if not last:
            out.append(arrow(f, f"M153 {cy + 20}V{cy + 35}"))
    return "".join(out) + "</svg>"


def fig3_cycle() -> str:
    f = "f3"
    out = [svg_open(f, 306, 270)]
    out.append(lines_text(153, 135, ("Monthly", "review cycle"), 10.5, colour=MUTED))
    out.append(arrow(f, "M205 30Q250 30 250 111"))
    out.append(arrow(f, "M250 159Q250 240 207 240"))
    out.append(arrow(f, "M99 240Q56 240 56 159"))
    out.append(arrow(f, "M56 111Q56 30 99 30"))
    nodes = ((153, 30, ("1  Measure", "hourly data"), BLUE_BG, BLUE),
             (250, 135, ("2  Review", "monthly report"), PURPLE_BG, PURPLE),
             (153, 240, ("3  Act", "agree changes"), ORANGE_BG, ORANGE),
             (56, 135, ("4  Check", "next month"), GREEN_BG, GREEN))
    for cx, cy, lines, fill, stroke in nodes:
        out.append(box(cx, cy, 104, 44, lines, fill, stroke, 10.5, bold_first=True))
    return "".join(out) + "</svg>"


def fig4_org() -> str:
    f = "f4"
    out = [svg_open(f, 640, 222)]
    out.append(line("M320 52V72M110 72H530M110 72V90M320 72V90M530 72V90"))
    out.append(line("M110 130V150M60 150H160M60 150V170M160 150V170"))
    out.append(line("M320 130V150M270 150H370M270 150V170M370 150V170"))
    out.append(line("M530 130V170"))
    out.append(line("M405 32H478", dashed=True, colour=GREY) + note(441, 25, "advises", 9))
    out.append(box(320, 32, 170, 40, ("Programme lead", "M. Holloway"), BLUE, BLUE, 11, bold_first=True)
               .replace(f'fill="{INK}"', 'fill="#ffffff"'))
    out.append(box(555, 32, 150, 40, ("Advisory board", "meets twice a year"), GREY_BG, GREY, 10.5,
                   bold_first=True, dash="4 3"))
    for cx, lines in ((110, ("Field team", "lead: D. Okoro")), (320, ("Data team", "lead: L. Tran")),
                      (530, ("School liaison", "lead: J. Marsh"))):
        out.append(box(cx, 110, 160, 40, lines, BLUE_BG, BLUE, 10.5, bold_first=True))
    for cx, lines in ((60, ("Installers", "(4 staff)")), (160, ("Maintenance", "(2 staff)")),
                      (270, ("Analysts", "(2 staff)")), (370, ("Dashboard", "developer")),
                      (530, ("Teacher", "champions (8)"))):
        out.append(box(cx, 190, 92, 40, lines, "#ffffff", BLUE, 10))
    return "".join(out) + "</svg>"


def fig5_swimlane() -> str:
    f = "f5"
    out = [svg_open(f, 900, 430)]
    lanes = (("Data team", 10, "#f5f8fc"), ("Teacher", 145, "#ffffff"), ("School office", 280, "#f5f8fc"))
    for name, y, fill in lanes:
        out.append(f'<rect x="10" y="{y}" width="880" height="135" fill="{fill}" stroke="#9aa5b1" stroke-width="1"/>'
                   f'<rect x="10" y="{y}" width="96" height="135" fill="#e3e9f0" stroke="#9aa5b1" stroke-width="1"/>')
        out.append(lines_text(58, y + 67, (name,), 11, weight=700, colour="#12324f"))
    out.append(arrow(f, "M210 100V190"))
    out.append(arrow(f, "M285 212H333"))
    out.append(arrow(f, "M483 212H525"))
    out.append(arrow(f, "M615 162V99") + tag(615, 132, "Yes", GREEN))
    out.append(arrow(f, "M615 262V326") + tag(615, 294, "No", GREY))
    out.append(arrow(f, "M690 348H733"))
    out.append(arrow(f, "M810 326V99"))
    out.append(arrow(f, "M735 77H702"))
    out.append(pill_node(210, 77, 190, 46, ("CO₂ above 1,000 ppm", "for 20 minutes"), BLUE_BG, BLUE, 10.5))
    out.append(box(210, 212, 150, 44, ("Read the SMS alert",), "#ffffff", BLUE, 10.5))
    out.append(box(408, 212, 150, 44, ("Open all windows", "for 10 minutes"), "#ffffff", BLUE, 10.5))
    out.append(diamond(615, 212, 180, 100, ("Below 1,000 ppm", "after 15 minutes?")))
    out.append(pill_node(615, 77, 170, 44, ("Close the alert",), GREEN_BG, GREEN, 10.5))
    out.append(box(615, 348, 150, 44, ("Log a ventilation", "problem"), "#ffffff", BLUE, 10.5))
    out.append(box(810, 348, 150, 44, ("Book a maintenance", "visit"), "#ffffff", BLUE, 10.5))
    out.append(box(810, 77, 150, 44, ("Check the sensor", "calibration"), "#ffffff", BLUE, 10.5))
    return "".join(out) + "</svg>"


MILESTONES = (("Jun 2025", ("Pilot in two", "classrooms")), ("Aug 2025", ("Parts ordered", "(30 nodes)")),
              ("Sep 2025", ("Installation in", "eight schools")), ("Nov 2025", ("First", "recalibration")),
              ("Jan 2026", ("CO₂ displays", "in six rooms")), ("Mar 2026", ("Mid-year", "review")),
              ("Jun 2026", ("Final report", "published")))


def fig6_timeline() -> str:
    f = "f6"
    out = [svg_open(f, 640, 180)]
    out.append(f'<rect x="230" y="156" width="360" height="14" rx="3" fill="{BLUE_BG}" stroke="{BLUE}" '
               f'stroke-width="1"/>' + note(410, 166.5, "school year 2025–26", 9, colour=BLUE, italic=False))
    out.append(arrow(f, "M20 82H626"))
    for i, (date, text) in enumerate(MILESTONES):
        x = 50 + i * 90
        up = i % 2 == 0
        out.append(f'<circle cx="{x}" cy="82" r="6" fill="#ffffff" stroke="{BLUE}" stroke-width="2.4"/>')
        out.append(line(f"M{x} {70 if up else 94}V{60 if up else 104}", colour=BLUE, width=1.2))
        y = 22 if up else 117
        out.append(f'<text x="{x}" y="{y}" font-size="10" font-weight="700" fill="#12324f" '
                   f'text-anchor="middle">{date}</text>')
        out.append(lines_text(x, y + 19, text, 9.5, colour=INK, gap=12))
    return "".join(out) + "</svg>"


def fig8_matrix() -> str:
    f = "f8"
    out = [svg_open(f, 306, 268)]
    out.append('<rect x="40" y="10" width="128" height="112" fill="#eaf6ee"/>'
               '<rect x="168" y="10" width="128" height="112" fill="#eef3fb"/>'
               '<rect x="40" y="122" width="128" height="112" fill="#f6f7f8"/>'
               '<rect x="168" y="122" width="128" height="112" fill="#fbf1ef"/>')
    out.append(line("M168 10V234M40 122H296", colour="#9aa5b1", width=1))
    out.append(arrow(f, "M40 234H298") + arrow(f, "M40 234V8"))
    for x, y, t in ((46, 25, "Quick wins"), (174, 25, "Major projects"), (46, 137, "Fill-ins"),
                    (174, 137, "Not worth it")):
        out.append(f'<text x="{x}" y="{y}" font-size="10" font-weight="700" fill="{MUTED}">{t}</text>')
    for x, y, w, t, c in ((46, 40, 116, "Open windows at breaks", GREEN), (58, 72, 84, "CO₂ display", GREEN),
                          (178, 44, 108, "Service supply fan", BLUE), (186, 78, 92, "HEPA purifier", BLUE),
                          (60, 160, 88, "Open the door", GREY), (180, 168, 104, "Replace windows", RED)):
        out.append(f'<rect x="{x}" y="{y}" width="{w}" height="20" rx="10" fill="#ffffff" stroke="{c}" '
                   f'stroke-width="1.3"/>' + note(x + w / 2, y + 13.6, t, 9.3, colour=INK, italic=False))
    out.append(note(168, 256, "Effort →", 10, colour=INK, italic=False))
    out.append(note(22, 122, "Impact →", 10, colour=INK, italic=False, rotate=True))
    return "".join(out) + "</svg>"


def fig9_pyramid() -> str:
    f = "f9"
    out = [svg_open(f, 306, 244)]

    def half(y: float) -> float:
        return 120 * (y - 10) / 220

    levels = ((10, 65, "#12324f", ("Policy",), "#ffffff"), (65, 120, "#2f6fb3", ("Monthly", "reports"), "#ffffff"),
              (120, 175, "#8db4e2", ("Hourly data checks",), INK),
              (175, 230, "#dce9f7", ("A sensor in every classroom",), INK))
    for y0, y1, fill, text, colour in levels:
        pts = (f"{130 - half(y0):.1f},{y0} {130 + half(y0):.1f},{y0} {130 + half(y1):.1f},{y1} "
               f"{130 - half(y1):.1f},{y1}")
        out.append(f'<polygon points="{pts}" fill="{fill}" stroke="#ffffff" stroke-width="2"/>')
        cy = (y0 + y1) / 2 + (10 if y0 == 10 else 0)
        out.append(lines_text(130, cy, text, 10, weight=600, colour=colour, gap=12))
    out.append(line("M258 14H266V116H258") + line("M258 124H266V226H258"))
    out.append(note(284, 65, "Staff time", 10, colour=INK, rotate=True, italic=False))
    out.append(note(284, 175, "Automatic", 10, colour=INK, rotate=True, italic=False))
    return "".join(out) + "</svg>"


def fig10_flow() -> str:
    f = "f10"
    out = [svg_open(f, 640, 560)]
    out.append(arrow(f, "M250 44V66"))
    out.append(arrow(f, "M250 152V186") + tag(250, 169, "Yes", GREEN))
    out.append(arrow(f, "M335 110H480V206") + tag(400, 110, "No", GREY))
    out.append(arrow(f, "M250 272V306") + tag(250, 289, "Yes", GREEN))
    out.append(arrow(f, "M335 230H413") + tag(374, 230, "No", GREY))
    out.append(arrow(f, "M160 350H112") + tag(136, 350, "Yes", GREEN))
    out.append(arrow(f, "M60 328V110H163") + note(47, 222, "retry, up to 3 times", 9.5, rotate=True))
    out.append(arrow(f, "M250 392V428") + tag(250, 410, "No", GREY))
    out.append(arrow(f, "M480 252V428"))
    out.append(line("M545 230H585V278", dashed=True, colour=GREY))
    out.append(line("M250 470V495H480V470") + arrow(f, "M365 495V510"))
    out.append(pill_node(250, 26, 170, 36, ("New hourly record",), BLUE_BG, BLUE))
    out.append(diamond(250, 110, 170, 84, ("Fan current", "in range?")))
    out.append(diamond(250, 230, 170, 84, ("RH at or", "below 95 %?")))
    out.append(diamond(250, 350, 180, 84, ("Jump > 500 µg/m³", "within 1 minute?")))
    out.append(box(60, 350, 100, 44, ("Repeat the", "reading"), "#ffffff", BLUE, 10.5))
    out.append(box(480, 230, 130, 44, ("Mark the record", "as invalid"), "#fdecea", RED, 10.5))
    out.append(box(585, 300, 100, 40, ("Weekly manual", "review"), GREY_BG, GREY, 10, dash="4 3"))
    out.append(box(250, 450, 170, 40, ("Store as valid",), GREEN_BG, GREEN))
    out.append(box(480, 450, 150, 40, ("Store with a flag",), "#fdecea", RED))
    out.append(pill_node(365, 530, 190, 36, ("Publish the hourly value",), BLUE_BG, BLUE))
    return "".join(out) + "</svg>"


def cylinder(cx: float, cy: float, w: float, h: float, lines) -> str:
    rx, ry = w / 2, 7
    top, bot = cy - h / 2 + ry, cy + h / 2 - ry
    return (f'<path d="M{cx - rx} {top}V{bot}A{rx} {ry} 0 0 0 {cx + rx} {bot}V{top}" fill="{PURPLE_BG}" '
            f'stroke="{PURPLE}" stroke-width="1.6"/><ellipse cx="{cx}" cy="{top}" rx="{rx}" ry="{ry}" '
            f'fill="{PURPLE_BG}" stroke="{PURPLE}" stroke-width="1.6"/>' + lines_text(cx, cy + 4, lines, 10.5))


def fig11_architecture() -> str:
    f = "f11"
    out = [svg_open(f, 640, 310)]
    for x, w, title in ((10, 190, "School site"), (235, 235, "Institute server"), (505, 125, "Users")):
        out.append(f'<rect x="{x}" y="10" width="{w}" height="290" rx="10" fill="#fbfcfd" stroke="#7d8793" '
                   f'stroke-width="1.4" stroke-dasharray="6 4"/>'
                   f'<text x="{x + 12}" y="30" font-size="11" font-weight="700" fill="#12324f">{title}</text>')
    out.append(arrow(f, "M62 112L88 206") + arrow(f, "M155 108L122 206")
               + note(105, 158, "LoRa", 9) + note(105, 169, "868 MHz", 9))
    out.append(arrow(f, "M175 230H217V90H248") + note(229, 160, "4G, HTTPS", 9, rotate=True))
    out.append(arrow(f, "M300 112V166"))
    out.append(arrow(f, "M352 200H378", both=True))
    out.append(arrow(f, "M338 172L392 114"))
    out.append(arrow(f, "M460 90H503") + note(482, 82, "web, SMS", 8.5))
    out.append(arrow(f, "M517 240H490V214H462", dashed=True) + note(488, 262, "drift", 8.5)
               + note(488, 273, "update", 8.5))
    for dx in (8, 4):
        out.append(f'<rect x="{15 + dx}" y="{72 - dx}" width="90" height="44" rx="6" fill="{BLUE_BG}" '
                   f'stroke="{BLUE}" stroke-width="1.2"/>')
    out.append(box(60, 94, 90, 44, ("Sensor nodes", "× 20"), BLUE_BG, BLUE, 10.5))
    out.append(box(155, 94, 80, 40, ("Outdoor", "node"), BLUE_BG, BLUE, 10.5))
    out.append(box(105, 230, 140, 44, ("LoRaWAN", "gateway"), "#ffffff", BLUE, 10.5))
    out.append(box(300, 90, 100, 44, ("Ingest", "service"), "#ffffff", PURPLE, 10.5))
    out.append(cylinder(300, 200, 100, 64, ("Time-series", "database")))
    out.append(box(420, 200, 80, 44, ("Calibration", "job"), "#ffffff", PURPLE, 10.5))
    out.append(box(420, 90, 80, 44, ("Dashboard",), "#ffffff", PURPLE, 10.5))
    for cy, lines in ((80, ("Teachers", "(phone)")), (155, ("Head", "teachers")), (240, ("Data team",))):
        out.append(box(567, cy, 100, 42, lines, GREEN_BG, GREEN, 10.5))
    return "".join(out) + "</svg>"


def fig12_help_svg() -> str:
    """Saved as a PNG: a simple diagram that the agent must still rebuild (group A exception for pictures)."""
    f = "f12"
    out = [svg_open(f, 1500, 1000).replace('font-family', 'width="1500" height="1000" font-family', 1)
           .replace('markerWidth="7" markerHeight="7"', 'markerWidth="5" markerHeight="5"')]
    out.append('<rect width="1500" height="1000" fill="#ffffff"/>')
    parts = [arrow(f, "M700 125V186"), arrow(f, "M700 310V356"), arrow(f, "M960 470H1056"),
             arrow(f, "M700 580V646"), arrow(f, "M700 750V831")]
    parts += [tag(1008, 470, "No", GREY, 3), tag(700, 613, "Yes", GREEN, 3)]
    parts.append(pill_node(700, 80, 540, 90, ("Node LED shows red",), "#fdecea", RED, 38))
    parts.append(box(700, 250, 660, 120, ("Restart the node:", "hold the button for 5 s"), BLUE_BG, BLUE, 36))
    parts.append(diamond(700, 470, 520, 220, ("Still red after", "10 minutes?"), 36))
    parts.append(box(1250, 470, 380, 130, ("Done: note it in", "the classroom log"), GREEN_BG, GREEN, 34))
    parts.append(box(700, 700, 660, 100, ("Call the school liaison",), BLUE_BG, BLUE, 36))
    parts.append(box(700, 900, 660, 130, ("Field team visit within", "two working days"), PURPLE_BG, PURPLE, 36))
    out.append("".join(parts).replace('stroke-width="1.6"', 'stroke-width="4"')
               .replace('stroke-width="1.5"', 'stroke-width="4"'))
    return "".join(out) + "</svg>"


# --------------------------------------------------------------------------------------------------------------
# Group B and borderline figures
# --------------------------------------------------------------------------------------------------------------


def fig7_scatter() -> str:
    rng = np.random.default_rng(7)
    ref = np.clip(rng.lognormal(2.0, 0.55, 220), 1.0, 29.0)
    sensor = np.clip(ref * 0.97 + 0.4 + rng.normal(0, 1.0 + 0.08 * ref, ref.size), 0.3, 29.5)
    slope, icept = np.polyfit(ref, sensor, 1)
    r2 = np.corrcoef(ref, sensor)[0, 1] ** 2
    x0, y0, sx, sy = 42, 214, 250 / 30, 200 / 30
    out = [svg_open("f7", 306, 250)]
    for v in (0, 10, 20, 30):
        out.append(line(f"M{x0} {y0 - v * sy:.1f}H{x0 + 250}", colour="#e3e7eb", width=0.8))
        out.append(note(x0 - 5, y0 - v * sy + 3.5, str(v), 9, anchor="end", colour=MUTED, italic=False))
        out.append(note(x0 + v * sx, y0 + 14, str(v), 9, colour=MUTED, italic=False))
    out.append(line(f"M{x0} {y0}H{x0 + 252}M{x0} {y0}V{y0 - 202}", colour=LINE, width=1))
    for a, b in zip(ref, sensor):
        out.append(f'<circle cx="{x0 + a * sx:.1f}" cy="{y0 - b * sy:.1f}" r="2" fill="{BLUE}" '
                   f'fill-opacity="0.55"/>')
    out.append(line(f"M{x0} {y0}L{x0 + 30 * sx} {y0 - 30 * sy}", dashed=True, colour=GREY, width=1.1))
    out.append(line(f"M{x0} {y0 - icept * sy:.1f}L{x0 + 29 * sx} {y0 - (icept + 29 * slope) * sy:.1f}",
                    colour=RED, width=1.6))
    out.append(note(x0 + 8, 26, f"R² = {r2:.2f}", 10, anchor="start", colour=INK, italic=False))
    out.append(note(x0 + 8, 40, "n = 220 hours", 9.5, anchor="start", colour=MUTED, italic=False))
    out.append(note(x0 + 125, 244, "Reference PM2.5 (µg/m³)", 9.5, colour=INK, italic=False))
    out.append(note(11, y0 - 100, "Sensor PM2.5 (µg/m³)", 9.5, colour=INK, italic=False, rotate=True))
    return "".join(out) + "</svg>", round(float(r2), 2)


WEEKS = 38
TYPES = (("Natural", 1080, 330, RED), ("Hybrid", 900, 210, ORANGE), ("Mechanical", 760, 90, BLUE))


def weekly_series() -> dict[str, np.ndarray]:
    rng = np.random.default_rng(14)
    t = np.arange(WEEKS)
    winter = np.exp(-((t - 17) / 9.0) ** 2)
    return {name: base + amp * winter + rng.normal(0, 22, WEEKS) for name, base, amp, _ in TYPES}


def fig14_lines() -> str:
    series = weekly_series()
    x0, y0, w, h = 46, 214, 570, 196
    lo, hi = 600, 1600

    def X(i: float) -> float:
        return x0 + i * w / (WEEKS - 1)

    def Y(v: float) -> float:
        return y0 - (v - lo) / (hi - lo) * h

    out = [svg_open("f14", 640, 262)]
    for v in (600, 800, 1000, 1200, 1400, 1600):
        out.append(line(f"M{x0} {Y(v):.1f}H{x0 + w}", colour="#e3e7eb", width=0.8))
        out.append(note(x0 - 6, Y(v) + 3.5, f"{v:,}", 9, anchor="end", colour=MUTED, italic=False))
    out.append(line(f"M{x0} {Y(1000):.1f}H{x0 + w}", dashed=True, colour=RED, width=1))
    for i, m in enumerate(("Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar", "Apr", "May", "Jun")):
        out.append(note(X(i * 4 + 1.5), y0 + 15, m, 9, colour=MUTED, italic=False))
    out.append(line(f"M{x0} {y0}H{x0 + w}M{x0} {y0}V{y0 - h}", colour=LINE, width=1))
    for name, _, _, colour in TYPES:
        s = series[name]
        upper = " ".join(f"{X(i):.1f},{Y(v + 70):.1f}" for i, v in enumerate(s))
        lower = " ".join(f"{X(i):.1f},{Y(v - 70):.1f}" for i, v in reversed(list(enumerate(s))))
        out.append(f'<polygon points="{upper} {lower}" fill="{colour}" fill-opacity="0.13"/>')
    for name, _, _, colour in TYPES:
        s = series[name]
        pts = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(s))
        out.append(f'<polyline points="{pts}" fill="none" stroke="{colour}" stroke-width="1.6"/>')
        for i, v in enumerate(s):
            out.append(f'<circle cx="{X(i):.1f}" cy="{Y(v):.1f}" r="1.9" fill="{colour}"/>')
    lx = 120
    for name, _, _, colour in TYPES:
        out.append(f'<rect x="{lx}" y="244" width="16" height="4" fill="{colour}"/>'
                   + note(lx + 22, 250, name, 9.5, anchor="start", colour=INK, italic=False))
        lx += 130
    out.append(note(12, y0 - h / 2, "CO₂ (ppm)", 9.5, colour=INK, italic=False, rotate=True))
    return "".join(out) + "</svg>"


SHARES = (("Natural", 46, RED), ("Hybrid", 27, ORANGE), ("Mechanical", 9, BLUE))


def fig15_bars() -> str:
    out = [svg_open("f15", 306, 200)]
    x0, y0, h = 40, 170, 150
    for v in (0, 10, 20, 30, 40, 50):
        y = y0 - v / 50 * h
        out.append(line(f"M{x0} {y:.1f}H296", colour="#e3e7eb", width=0.8))
        out.append(note(x0 - 5, y + 3.5, str(v), 9, anchor="end", colour=MUTED, italic=False))
    for i, (name, v, colour) in enumerate(SHARES):
        x = 62 + i * 80
        top = y0 - v / 50 * h
        out.append(f'<rect x="{x}" y="{top:.1f}" width="50" height="{y0 - top:.1f}" fill="{colour}"/>')
        out.append(note(x + 25, top - 5, f"{v} %", 10, colour=INK, italic=False))
        out.append(note(x + 25, y0 + 15, name, 9.5, colour=INK, italic=False))
    out.append(line(f"M{x0} {y0}H296", colour=LINE, width=1))
    out.append(note(12, y0 - 75, "Lessons above 1,000 ppm (%)", 9, colour=INK, italic=False, rotate=True))
    return "".join(out) + "</svg>"


def make_help_card(browser: str, work: Path, path: Path) -> None:
    img = capture(browser, work, "help_card", fig12_help_svg(), (1500, 1000))
    ink = np.asarray(img.convert("L")) < 245
    ys, xs = np.nonzero(ink)
    img.crop((max(0, xs.min() - 30), max(0, ys.min() - 30), min(1500, xs.max() + 31),
              min(1000, ys.max() + 31))).save(path)


def co2_field(w: int, h: int) -> np.ndarray:
    yy, xx = np.mgrid[0:h, 0:w] / np.array([h, w])[:, None, None]
    field = 720 + 650 * xx ** 1.3 + 160 * np.exp(-(((xx - 0.55) / 0.22) ** 2 + ((yy - 0.55) / 0.3) ** 2))
    field += 90 * np.exp(-(((xx - 0.9) / 0.15) ** 2 + ((yy - 0.15) / 0.2) ** 2))
    return field


def colour_map(v: np.ndarray) -> np.ndarray:
    stops = np.array([[255, 247, 214], [253, 205, 118], [244, 134, 64], [207, 61, 38], [142, 22, 28]], float)
    t = np.clip((v - 600) / 1000, 0, 1) * (len(stops) - 1)
    i = np.minimum(t.astype(int), len(stops) - 2)
    f = (t - i)[..., None]
    return (stops[i] * (1 - f) + stops[i + 1] * f).astype(np.uint8)


def floor_plan_svg() -> str:
    rw, rh = 1100, 830
    field = Image.fromarray(colour_map(co2_field(rw // 2, rh // 2))).resize((rw, rh), Image.BICUBIC)
    buf = io.BytesIO()
    field.save(buf, "PNG")
    uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    bar = Image.fromarray(colour_map(np.linspace(1600, 600, 400)[:, None].repeat(30, 1)))
    buf = io.BytesIO()
    bar.save(buf, "PNG")
    bar_uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    s = ['<svg xmlns="http://www.w3.org/2000/svg" width="1900" height="1100" viewBox="0 0 1900 1100" '
         f'font-family="{FONT}"><rect width="1900" height="1100" fill="#f4f1ea"/><g transform="translate(100 0)">'
         f'<image href="{uri}" x="250" y="140" width="{rw}" height="{rh}"/>']
    for r in range(4):  # pupils' desks
        for c in range(5):
            x, y = 470 + c * 150, 380 + r * 130
            s.append(f'<rect x="{x}" y="{y}" width="110" height="60" rx="6" fill="#ffffff" fill-opacity="0.55" '
                     f'stroke="#5b4636" stroke-width="3"/>')
    s.append('<rect x="560" y="200" width="300" height="80" rx="6" fill="#d9c2a3" stroke="#5b4636" '
             'stroke-width="4"/>')
    s.append('<rect x="250" y="140" width="1100" height="830" fill="none" stroke="#2b2b2b" stroke-width="18"/>')
    for y in (230, 480, 730):  # windows on the left wall
        s.append(f'<rect x="241" y="{y}" width="18" height="170" fill="#9fd3f0" stroke="#2b6f99" stroke-width="3"/>')
    s.append('<rect x="280" y="210" width="26" height="640" rx="6" fill="#b8bcc2" stroke="#555" stroke-width="3"/>')
    s.append('<rect x="1160" y="961" width="150" height="18" fill="#f4f1ea"/>'
             '<path d="M1160 970A150 150 0 0 0 1310 820" fill="none" stroke="#2b2b2b" stroke-width="4" '
             'stroke-dasharray="10 8"/><path d="M1160 970V820" stroke="#2b2b2b" stroke-width="6"/>')
    s.append('<circle cx="1300" cy="190" r="22" fill="#ffffff" stroke="#12324f" stroke-width="7"/>'
             '<circle cx="1300" cy="190" r="8" fill="#12324f"/>')
    for x, y, v in ((420, 920, "800"), (760, 935, "1,000"), (1120, 600, "1,200")):
        s.append(f'<text x="{x}" y="{y}" font-size="30" fill="#3d2a1e" text-anchor="middle" '
                 f'font-style="italic">{v}</text>')

    def label(x: float, y: float, text: str, tx: float, ty: float, anchor: str) -> None:
        s.append(f'<path d="M{x} {y}L{tx} {ty}" stroke="#222" stroke-width="3" fill="none"/>'
                 f'<circle cx="{x}" cy="{y}" r="7" fill="#222"/>'
                 f'<text x="{tx + (10 if anchor == "start" else -10)}" y="{ty + 11}" font-size="36" fill="#1b1b1b" '
                 f'text-anchor="{anchor}">{text}</text>')

    label(250, 315, "Windows", 150, 120, "end")
    label(293, 640, "Radiator", 150, 700, "end")
    label(710, 240, "Teacher's desk", 710, 70, "start")
    label(1235, 900, "Door", 1420, 1040, "start")
    label(1300, 190, "Sensor node", 1420, 120, "start")
    label(1045, 650, "Pupils' desks", 1420, 520, "start")
    s.append(f'<image href="{bar_uri}" x="1440" y="620" width="34" height="300"/>'
             '<rect x="1440" y="620" width="34" height="300" fill="none" stroke="#444" stroke-width="2"/>')
    for v, y in ((1600, 626), (1000, 806), (600, 926)):
        s.append(f'<text x="1484" y="{y}" font-size="26" fill="#1b1b1b">{v:,}</text>')
    s.append('<text x="1440" y="600" font-size="28" fill="#1b1b1b">ppm</text></g></svg>')
    return "".join(s)


def make_floor_plan(browser: str, work: Path, path: Path) -> None:
    img = capture(browser, work, "floor_plan", floor_plan_svg(), (1900, 1100))
    add_photo_noise(img, 2.5, 13).save(path, quality=90)


# --------------------------------------------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------------------------------------------

CSS = BASE_CSS + """
figure.w70 img { width: 70%; margin: 0 auto; }
figure.w88 img { width: 88%; margin: 0 auto; }
.grid2 > div > h2:first-child { margin-top: 0; }
.span-fig { margin: 3mm 0 4mm; }
"""

RUNHEAD = ('<div class="runhead"><span>Schools Air-Quality Network</span>'
           '<span>Deployment Handbook HB-2026-03</span></div>')


def page(n: int, body: str, cls: str = "") -> str:
    return (f'<div class="page{(" " + cls) if cls else ""}">{RUNHEAD}{body}'
            f'<div class="folio">{n}</div></div>')


def fig(svg_or_img: str, num: int, caption: str, cls: str = "") -> str:
    c = f' class="{cls}"' if cls else ""
    return f'<figure{c}>{svg_or_img}<figcaption><b>Figure {num}.</b> {caption}</figcaption></figure>'


def build_html(r2: float) -> str:
    r2s = f"{r2:.2f}"
    pages = []
    pages.append(page(1, f"""
<p class="kicker" style="margin-top:6mm">Deployment Handbook · HB-2026-03 · March 2026</p>
<h1>Installing and Running Classroom Air-Quality Sensors</h1>
<p class="authors">Field Team and Data Team</p>
<p class="affil">Harbourview Institute for Environmental Health</p>
<h2>1&nbsp;&nbsp;About this handbook</h2>
<p>This handbook explains how the schools air-quality network is installed, run and maintained. It is written for
the institute's field staff, for the teachers who act as champions in each school, and for anyone who needs to
understand where the numbers on the classroom dashboard come from. Each chapter is built around one diagram; the
text explains the steps that the diagram leaves out.</p>
<p>Getting a node into a classroom takes three steps (Fig. 1). Parts are ordered only from the approved list,
because a cheaper particle sensor with a different fan would invalidate the calibration. Every node is assembled
and run for 48 hours in the workshop before it goes to a school, and it is registered on the day it is installed,
so that no data are ever collected under the wrong room.</p>
{fig(fig1_steps(), 1, "From parts to a working node. Each step has its own checklist in the appendix.")}
<h2>2&nbsp;&nbsp;What the network measures</h2>
<p>Each classroom node measures fine particles (PM2.5), carbon dioxide (CO₂), temperature and relative humidity
every minute. An outdoor node at each school measures the same quantities, except CO₂, on a sheltered wall. Hourly
values are sent to the institute's server, checked, calibrated and published on the dashboard.</p>
<p>The rest of this handbook follows a node through its life: installation (Section 3), the monthly review cycle
(Section 4), the people involved (Section 5), what happens when an alert is raised (Section 6), the first year of
the programme (Section 7), choosing measures (Sections 8 and 9), and how the data are checked and stored (Sections 10
and 11).</p>
"""))
    pages.append(page(2, f"""
<div class="grid2">
<div>
<h2>3&nbsp;&nbsp;Installing a node</h2>
<p>The installer follows the same five steps in every classroom (Fig. 2). The height matters: below 1.1 m the node
reads the air that pupils breathe out at their desks, and above 1.5 m it misses the layer where most people
sit.</p>
{fig(fig2_install(), 2, "Installation steps in the classroom. The last step links the node to its room on the "
     "server.", "incol")}
<p>If the LED stays amber for more than five minutes, the node has no radio link. Move it at least one metre away
from metal shelving and try again before calling the field team.</p>
</div>
<div>
<h2>4&nbsp;&nbsp;The monthly cycle</h2>
<p>Once the network is running, each school goes through a short cycle every month (Fig. 3). The teacher champion
receives a one-page report, discusses it with colleagues and agrees on one or two changes, such as opening the
windows at every break.</p>
{fig(fig3_cycle(), 3, "The monthly review cycle in each school.", "incol")}
<p>The following month's report shows whether the change worked. Most schools needed two or three cycles before the
share of lessons above 1,000 ppm stopped falling, and a few needed help from the field team to find out why a room
stayed stuffy.</p>
</div>
</div>
"""))
    pages.append(page(3, f"""
<h2>5&nbsp;&nbsp;Who does what</h2>
<p>About twenty people take part in running the network (Fig. 4). The programme lead is responsible for the budget
and for reporting to the city; the three teams below share the daily work. An advisory board of two head teachers
and an engineer from the city's building department meets twice a year and has no line authority.</p>
{fig(fig4_org(), 4, "Organisation of the programme. The dashed line marks an advisory role.")}
<p>In practice the school liaison is the busiest role. Teachers rarely contact the field team directly; questions
about a red LED, a broken display or a confusing report almost always go through the liaison first, which keeps the
number of unnecessary visits low.</p>
<p>New staff spend their first week with the field team, whatever their final role. Everyone who later answers
questions from schools should have installed at least one node themselves.</p>
"""))
    pages.append(page(4, f"""
<h2 style="margin-top:2mm">6&nbsp;&nbsp;When an alert is raised</h2>
<p>An alert is sent when CO₂ in a classroom stays above 1,000 ppm for twenty minutes. Fig. 5 shows who acts on it.
Most alerts end in the teacher's lane: the windows are opened and the concentration falls within a quarter of an
hour. Alerts that do not clear point to a building problem, such as a fan that has stopped, or to a faulty
sensor.</p>
{fig(fig5_swimlane(), 5, "Handling a CO₂ alert. Each lane shows who carries out the step.")}
<p>The data team closes every alert within one working day, even when no action was needed, so that the alert
history stays clean.</p>
""", "land"))
    pages.append(page(5, f"""
<h2>7&nbsp;&nbsp;One year of the programme</h2>
<div class="two-col">
<p>The programme ran from a pilot in June 2025 to the final report in June 2026 (Fig. 6). The pilot in two
classrooms showed that the particle sensors read up to 40 % too high on humid days, which is why the calibration
step was added before the full installation in September.</p>
<p>The CO₂ displays added in January were not part of the original plan. They were suggested by teachers at the
first review meeting and turned out to be the most effective change of the year.</p>
</div>
{fig(fig6_timeline(), 6, "Main milestones of the programme, June 2025 – June 2026.", "span")}
<div class="grid2">
<div>
{fig(fig7_scatter()[0], 7, "Hourly PM2.5 from one calibrated classroom node against the co-located reference "
     "monitor, November 2025. Dashed line: 1:1; red line: least-squares fit.", "incol")}
</div>
<div>
<h3 style="margin-top:2mm">7.1&nbsp;&nbsp;How well the calibration works</h3>
<p>After calibration, hourly sensor values agree closely with the reference monitor (R² = {r2s}; Fig. 7). Most
of the remaining scatter comes from short events, such as a door opening next to the node, that the two
instruments see a few minutes apart.</p>
<p>Agreement is worst at very low concentrations, below 3 µg/m³, where the resolution of the sensor limits what
it can report. These hours matter little for decisions in schools.</p>
</div>
</div>
"""))
    pages.append(page(6, f"""
<div class="grid2">
<div>
<h2>8&nbsp;&nbsp;Choosing what to do</h2>
<p>Schools asked which changes are worth the effort. Fig. 8 places the measures tested during the year by effort
and impact. Opening the windows at breaks and installing a CO₂ display are cheap and work well; servicing a fan or
buying an air purifier works too, but needs money and planning.</p>
{fig(fig8_matrix(), 8, "Measures tested during the year, by effort and impact.", "incol")}
<p>Measures in the lower half of the matrix were tried in only one or two classrooms and are not
recommended.</p>
</div>
<div>
<h2>9&nbsp;&nbsp;From data to decisions</h2>
<p>Not every number needs a person to look at it. Fig. 9 shows how the data are used at four levels. The two lower
levels run automatically; the two upper levels take staff time and are kept short on purpose.</p>
{fig(fig9_pyramid(), 9, "Four levels at which the data are used.", "incol")}
<p>Policy decisions, such as the city's plan to service all supply fans every year, are based on a whole year of
data, never on a single month.</p>
</div>
</div>
"""))
    pages.append(page(7, f"""
<h2>10&nbsp;&nbsp;Checking each hourly value</h2>
<p>Every hourly value passes through the same checks before it is published (Fig. 10). A value that fails a check
is not deleted: it is stored with a flag, so that the analysts can see how often each problem occurs and which
nodes need a visit.</p>
{fig(fig10_flow(), 10, "Quality checks applied to each hourly value. Flagged values are reviewed once a week.")}
<p>Sudden jumps are usually caused by an insect in the inlet or by chalk dust. The node repeats the reading up to
three times before the value is marked as invalid.</p>
"""))
    pages.append(page(8, f"""
<h2>11&nbsp;&nbsp;How the system fits together</h2>
<p>Fig. 11 shows the parts of the system and how data move between them. Nodes in the classroom do not connect to
the internet themselves; they send short radio packets to a gateway in the school, which forwards them to the
institute's server over a mobile connection.</p>
{fig(fig11_architecture(), 11, "System architecture. Dashed boxes group the parts that sit in the same place.")}
<p>The calibration job runs every night. When the data team re-estimates the drift term, the job reads the raw
values from the database and writes calibrated values back, which the dashboard then shows.</p>
<p>Teachers see only the dashboard and the SMS alerts. Head teachers also receive the monthly report by e-mail, and
the data team has direct access to the database for analysis.</p>
"""))
    pages.append(page(9, f"""
<h2>12&nbsp;&nbsp;Help for teachers</h2>
<p>A printed card next to each node tells teachers what to do when the LED turns red (Fig. 12). Most red LEDs are
caused by a power cut and clear after a restart.</p>
{fig('<img src="fig12_help.png" alt="">', 12, "The help card printed next to each node.", "w70")}
<h2>13&nbsp;&nbsp;Where the air is worst</h2>
<p>Moving a node around one classroom for a week showed that CO₂ is not the same everywhere in the room (Fig. 13).
It is highest at the back, away from the windows, which is where the node is normally mounted.</p>
{fig('<img src="fig13_floor.jpg" alt="">', 13, "Mean CO₂ in classroom C-05 during lessons, measured at 24 points "
     "over one week in November 2025.", "w88")}
"""))
    pages.append(page(10, f"""
<h2>14&nbsp;&nbsp;The school year in CO₂</h2>
<p>Weekly means show the same seasonal pattern in all three types of building, but at very different levels
(Fig. 14). Naturally ventilated classrooms stayed above 1,000 ppm for most of the winter; mechanically ventilated
ones never did.</p>
{fig(fig14_lines(), 14, "Weekly mean CO₂ during lessons by type of ventilation. Shaded bands show the range between "
     "classrooms; the dashed line marks 1,000 ppm.")}
<div class="grid2">
<div>
{fig(fig15_bars(), 15, "Share of lessons above 1,000 ppm by type of ventilation, whole school year.", "incol")}
</div>
<div>
<h2 style="margin-top:2mm">15&nbsp;&nbsp;Summary</h2>
<p>The network has run for a full school year with few interruptions. Fig. 15 sums up the main result: in
naturally ventilated classrooms almost half of all lessons were above 1,000 ppm, against fewer than one in ten in
mechanically ventilated ones.</p>
<p>The next step is to bring the same alerts and the same monthly review cycle to every primary school in the
city.</p>
</div>
</div>
"""))
    return ("<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>Deployment Handbook HB-2026-03"
            f"</title><style>{CSS}</style></head><body>{''.join(pages)}</body></html>")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--browser")
    ap.add_argument("--keep", type=Path, help="keep the HTML and figures in this folder")
    a = ap.parse_args()
    browser = find_browser(a.browser)
    with tempfile.TemporaryDirectory(prefix="luka_diagram_test_") as tmp:
        work = Path(a.keep).resolve() if a.keep else Path(tmp)
        work.mkdir(parents=True, exist_ok=True)
        make_help_card(browser, work, work / "fig12_help.png")
        make_floor_plan(browser, work, work / "fig13_floor.jpg")
        html = work / "handbook.html"
        html.write_text(build_html(fig7_scatter()[1]), encoding="utf-8", newline="\n")
        a.out.parent.mkdir(parents=True, exist_ok=True)
        pdf = work / "handbook.pdf"
        run_browser(browser, work, [f"--print-to-pdf={pdf}", "--no-pdf-header-footer",
                                    "--virtual-time-budget=10000", html.as_uri()])
        shutil.copyfile(pdf, a.out)
        shutil.rmtree(work / "profile", ignore_errors=True)
    print(f"Wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
