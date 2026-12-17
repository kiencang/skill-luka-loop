"""Build dev/samples/layout-behaviour-test.pdf, a 15-page synthetic English report for testing the skill. Dev-only.

Every page targets one rule of si_layout.md / SKILL.md, so a translation of this PDF shows at a glance whether
the agent followed it:

  p1   title page: abstract, "Key findings" callout box, a footnote; ends in the middle of a sentence whose long
       remainder opens p2
  p2   two-column text with two numbered equations (MathML) and a cross-reference to Fig. 1
  p3   vector flowchart, five boxes side by side (group A: rebuilt in HTML/CSS on a `.page-wide` page)
  p4   raster cutaway with 11 English labels (group B, Step 2.5 figure translation) and a raster micrograph
       with no text at all (group B, must not get [FIG-LABELS])
  p5   upright 9-column table on a portrait page (must NOT become `.page-landscape`)
  p6   table printed rotated 90 degrees on a portrait page (`.page-landscape`, rebuilt upright)
  p7   the same rotated table, continued (`.page-landscape` again, header row repeated)
  p8   a landscape page whose content is a table (the other `.page-landscape` case)
  p9   two-column bands: a figure inside one column with a paragraph split across the columns (`.col-grid`), a
       figure spanning both columns, a text-only band; ends mid-sentence with a short remainder on p10
  p10  merged-cell table (rowspan, two-level header) with raster icons in its cells (`placement: table_cell`)
  p11  a completely blank page (kept as a section with the faint "left blank" note)
  p12  vector bar chart with axes and legend, discussion
  p13  decision tree saved as a raster picture (rebuild it in HTML: group A exception), references
  p14  a scanned page: one picture of a typed and hand-filled form, no text layer (`scanned_pages`)
  p15  a few lines only (screen min-height of a sparse page)

All names, institutions, data and references are fictitious (dev/samples/README.md says so; the PDF itself does
not, so that it reads like a real report). The document is written as
HTML, printed by Microsoft Edge or Chrome in headless mode (real text, vector diagrams), with the two raster
figures drawn first: the cutaway as SVG captured to PNG by the same browser, the micrograph with numpy + Pillow.
Fonts are Windows ones (Cambria, Segoe UI, Calibri, Arial); elsewhere the browser substitutes and line breaks move.

  python -B dev/make_layout_test_pdf.py [--out dev/samples/layout-behaviour-test.pdf] [--browser PATH]
             [--keep DIR]   keep the HTML and the figure PNGs in DIR for inspection
"""

from __future__ import annotations

import argparse
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

REPO = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO / "dev" / "samples" / "layout-behaviour-test.pdf"
BROWSERS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "msedge", "microsoft-edge", "google-chrome", "chromium", "chromium-browser",
)

# --------------------------------------------------------------------------------------------------------------
# Data (Table 2 is the source; Table 3, Fig. 4 and the numbers in the text are derived from it and checked)
# --------------------------------------------------------------------------------------------------------------

SCHOOLS = {  # key: (name, year built, ventilation, mean outdoor PM2.5)
    "A": ("Alder Park", 1962, "N", 11.8),
    "B": ("Brookside", 1975, "N", 13.4),
    "C": ("Cedar Hill", 2019, "M", 9.6),
    "D": ("Dunmore", 1988, "H", 12.1),
    "E": ("Elmwood", 1968, "N", 15.2),
    "F": ("Fairhaven", 2008, "M", 10.3),
    "G": ("Glenrock", 1996, "H", 11.0),
    "H": ("Hollis Street", 1971, "N", 14.6),
}
# classroom, school, floor, pupils, valid days, indoor PM2.5, mean CO2, % occupied hours above 1,000 ppm
CLASSROOMS = (
    ("C-01", "A", 1, 27, 171, 7.6, 1240, 41), ("C-02", "A", 2, 29, 168, 7.1, 1310, 46),
    ("C-03", "A", 2, 26, 174, 7.9, 1180, 37), ("C-04", "B", 1, 28, 166, 8.9, 1350, 49),
    ("C-05", "B", 2, 30, 170, 8.2, 1420, 55), ("C-06", "C", 1, 25, 176, 4.4, 790, 6),
    ("C-07", "C", 2, 27, 177, 4.9, 820, 9), ("C-08", "C", 3, 26, 175, 4.6, 760, 4),
    ("C-09", "D", 1, 28, 172, 6.8, 1010, 31), ("C-10", "D", 2, 31, 169, 7.3, 980, 27),
    ("C-11", "E", 1, 29, 163, 11.6, 1290, 44), ("C-12", "E", 1, 27, 165, 10.9, 1220, 39),
    ("C-13", "E", 2, 30, 160, 11.2, 1380, 52), ("C-14", "F", 1, 26, 178, 5.1, 840, 11),
    ("C-15", "F", 2, 28, 176, 5.5, 870, 12), ("C-16", "G", 1, 27, 173, 6.4, 1040, 29),
    ("C-17", "G", 2, 25, 171, 6.0, 930, 19), ("C-18", "H", 1, 29, 167, 9.7, 1260, 42),
    ("C-19", "H", 2, 28, 164, 9.1, 1300, 45), ("C-20", "H", 3, 30, 162, 9.5, 1190, 36),
)
ROWS_ON_FIRST_ROTATED_PAGE = 12
MONTHS = ("Sep", "Oct", "Nov", "Dec", "Jan", "Feb", "Mar", "Apr", "May", "Jun")
SEASON = (0.82, 0.90, 1.05, 1.28, 1.31, 1.12, 0.97, 0.88, 0.81, 0.86)
JITTER = (0.1, -0.2, 0.0, 0.2, -0.1, 0.1, -0.1, 0.0, 0.2, -0.2)


def ratio(indoor: float, outdoor: float) -> float:
    return round(indoor / outdoor, 2)


def school_indoor_means() -> dict[str, float]:
    out: dict[str, list[float]] = {}
    for _room, school, *_rest in CLASSROOMS:
        out.setdefault(school, []).append(_rest[3])
    return {k: round(sum(v) / len(v), 1) for k, v in out.items()}


def monthly_table() -> list[tuple[str, list[float], float]]:
    rows = []
    means = school_indoor_means()
    for i, (key, (name, *_)) in enumerate(SCHOOLS.items()):
        vals = [round(means[key] * s + JITTER[(i + j) % len(JITTER)], 1) for j, s in enumerate(SEASON)]
        rows.append((name, vals, round(sum(vals) / len(vals), 1)))
    cols = list(zip(*(r[1] for r in rows)))
    all_vals = [round(sum(c) / len(c), 1) for c in cols]
    rows.append(("All schools", all_vals, round(sum(all_vals) / len(all_vals), 1)))
    return rows


def check_claims() -> dict[str, str]:
    """The numbers the text quotes, computed from the tables (raises if the text would be wrong)."""
    ratios = [ratio(r[5], SCHOOLS[r[1]][3]) for r in CLASSROOMS]
    over = sum(1 for r in CLASSROOMS if r[7] > 25)
    assert over == 14, over
    assert all(r[5] < SCHOOLS[r[1]][3] for r in CLASSROOMS)
    months = monthly_table()[-1][1]
    assert max(range(len(months)), key=months.__getitem__) in (3, 4), months  # peak in Dec or Jan
    return {"median_ratio": f"{statistics.median(ratios):.2f}", "over": str(over)}


# --------------------------------------------------------------------------------------------------------------
# Raster figures
# --------------------------------------------------------------------------------------------------------------

CUTAWAY_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="1800" height="1200" viewBox="0 0 1800 1200">
<defs>
  <linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f4f2ee"/><stop offset="1" stop-color="#e3e0da"/></linearGradient>
  <filter id="paper"><feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed="7"/><feColorMatrix values="0 0 0 0 0.5  0 0 0 0 0.5  0 0 0 0 0.5  0 0 0 0.06 0"/><feComposite in2="SourceGraphic" operator="in"/></filter>
  <filter id="shadow" x="-20%" y="-20%" width="140%" height="150%"><feGaussianBlur in="SourceAlpha" stdDeviation="22"/><feOffset dx="18" dy="26"/><feComponentTransfer><feFuncA type="linear" slope="0.35"/></feComponentTransfer><feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge></filter>
  <filter id="soft" x="-10%" y="-10%" width="120%" height="130%"><feGaussianBlur in="SourceAlpha" stdDeviation="6"/><feOffset dx="4" dy="7"/><feComponentTransfer><feFuncA type="linear" slope="0.45"/></feComponentTransfer><feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge></filter>
  <filter id="glow" x="-5%" y="-300%" width="110%" height="700%"><feGaussianBlur stdDeviation="5"/></filter>
  <filter id="plastic"><feTurbulence type="fractalNoise" baseFrequency="0.035" numOctaves="3" seed="3" result="n"/><feColorMatrix in="n" values="0 0 0 0 1  0 0 0 0 1  0 0 0 0 1  0 0 0 0.10 0" result="w"/><feComposite in="w" in2="SourceGraphic" operator="in" result="wm"/><feMerge><feMergeNode in="SourceGraphic"/><feMergeNode in="wm"/></feMerge></filter>
  <linearGradient id="shell" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f3f5f7"/><stop offset="0.55" stop-color="#d5dae0"/><stop offset="1" stop-color="#aeb5bd"/></linearGradient>
  <linearGradient id="cavity" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3a4149"/><stop offset="1" stop-color="#22272d"/></linearGradient>
  <pattern id="hatch" width="14" height="14" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="14" height="14" fill="#c4cad1"/><line x1="0" y1="0" x2="0" y2="14" stroke="#7d8690" stroke-width="3"/></pattern>
  <linearGradient id="chamber" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2a2a2c"/><stop offset="1" stop-color="#0d0d0f"/></linearGradient>
  <linearGradient id="brass" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f6e2a0"/><stop offset="0.45" stop-color="#c9982f"/><stop offset="1" stop-color="#7a5a12"/></linearGradient>
  <radialGradient id="fanhub" cx="0.4" cy="0.35" r="0.7"><stop offset="0" stop-color="#8b939c"/><stop offset="1" stop-color="#2b3036"/></radialGradient>
  <linearGradient id="pcb" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1a8a52"/><stop offset="1" stop-color="#0a5a32"/></linearGradient>
  <linearGradient id="chip" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#3b3f44"/><stop offset="1" stop-color="#111315"/></linearGradient>
  <linearGradient id="metal" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f1f3f5"/><stop offset="0.5" stop-color="#b6bcc3"/><stop offset="1" stop-color="#7f868e"/></linearGradient>
  <linearGradient id="cell" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#7fb2ff"/><stop offset="0.35" stop-color="#2f6fdb"/><stop offset="1" stop-color="#173d80"/></linearGradient>
  <linearGradient id="gold" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff1b8"/><stop offset="0.5" stop-color="#d9b23c"/><stop offset="1" stop-color="#8f6d12"/></linearGradient>
  <linearGradient id="rubber" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#0d0d0d"/><stop offset="0.35" stop-color="#4a4a4a"/><stop offset="1" stop-color="#111"/></linearGradient>
  <marker id="flow" viewBox="0 0 10 10" refX="6" refY="5" markerWidth="4" markerHeight="4" orient="auto"><path d="M0 0 L10 5 L0 10 z" fill="#2f8fe8"/></marker>
</defs>
<rect width="1800" height="1200" fill="url(#bg)"/>
<rect width="1800" height="1200" fill="#fff" filter="url(#paper)"/>

<!-- antenna -->
<g filter="url(#soft)">
  <rect x="1236" y="52" width="32" height="128" rx="15" fill="url(#rubber)"/>
  <g stroke="#2a2a2a" stroke-width="2"><line x1="1238" y1="120" x2="1266" y2="120"/><line x1="1238" y1="132" x2="1266" y2="132"/><line x1="1238" y1="144" x2="1266" y2="144"/><line x1="1238" y1="156" x2="1266" y2="156"/></g>
  <path d="M1226 172 h52 l8 12 h-68 z" fill="url(#metal)" stroke="#6b7279" stroke-width="2"/>
</g>

<!-- enclosure: section through the shell -->
<g filter="url(#shadow)">
  <path fill-rule="evenodd" fill="url(#hatch)" stroke="#5f6870" stroke-width="4"
        d="M490 180 h820 a60 60 0 0 1 60 60 v700 a60 60 0 0 1 -60 60 h-820 a60 60 0 0 1 -60 -60 v-700 a60 60 0 0 1 60 -60 z
           M506 222 h788 a34 34 0 0 1 34 34 v668 a34 34 0 0 1 -34 34 h-788 a34 34 0 0 1 -34 -34 v-668 a34 34 0 0 1 34 -34 z"/>
  <rect x="472" y="222" width="856" height="736" rx="34" fill="url(#cavity)"/>
  <rect x="472" y="222" width="856" height="736" rx="34" fill="#000" opacity="0.001" filter="url(#plastic)"/>
</g>
<!-- inlet and outlet slots cut through the shell -->
<g fill="#1b1f24">
  <rect x="428" y="316" width="46" height="12" rx="4"/><rect x="428" y="342" width="46" height="12" rx="4"/>
  <rect x="428" y="368" width="46" height="12" rx="4"/><rect x="428" y="394" width="46" height="12" rx="4"/>
  <rect x="428" y="420" width="46" height="12" rx="4"/><rect x="428" y="446" width="46" height="12" rx="4"/>
  <rect x="1326" y="326" width="46" height="12" rx="4"/><rect x="1326" y="352" width="46" height="12" rx="4"/>
  <rect x="1326" y="378" width="46" height="12" rx="4"/><rect x="1326" y="404" width="46" height="12" rx="4"/>
</g>

<!-- optical chamber -->
<g filter="url(#soft)">
  <rect x="520" y="270" width="420" height="200" rx="20" fill="url(#chamber)" stroke="#000" stroke-width="2"/>
  <rect x="540" y="350" width="74" height="40" rx="6" fill="url(#brass)" stroke="#5a420c" stroke-width="2"/>
  <rect x="604" y="358" width="16" height="24" rx="3" fill="#d8dde2"/>
  <rect x="734" y="284" width="52" height="30" rx="4" fill="#3b2f7a" stroke="#c9ced4" stroke-width="2"/>
  <rect x="742" y="290" width="36" height="16" rx="2" fill="#6a5bc0" opacity="0.8"/>
  <rect x="898" y="344" width="26" height="52" rx="4" fill="#050505" stroke="#333" stroke-width="2"/>
</g>
<polygon points="760,368 742,316 778,316" fill="#ff3b3b" opacity="0.18"/>
<line x1="620" y1="370" x2="898" y2="370" stroke="#ff2a2a" stroke-width="10" opacity="0.55" filter="url(#glow)"/>
<line x1="620" y1="370" x2="898" y2="370" stroke="#ff6b6b" stroke-width="3"/>

<!-- fan -->
<g filter="url(#soft)">
  <rect x="985" y="262" width="230" height="216" rx="22" fill="#30363d" stroke="#111" stroke-width="2"/>
  <circle cx="1100" cy="370" r="98" fill="#1d2126"/>
  <g fill="#4b535c" stroke="#15181b" stroke-width="2">
    <path d="M1100 370 C1110 318 1150 292 1176 300 C1160 330 1130 352 1100 370 z"/>
    <path d="M1100 370 C1110 318 1150 292 1176 300 C1160 330 1130 352 1100 370 z" transform="rotate(51 1100 370)"/>
    <path d="M1100 370 C1110 318 1150 292 1176 300 C1160 330 1130 352 1100 370 z" transform="rotate(103 1100 370)"/>
    <path d="M1100 370 C1110 318 1150 292 1176 300 C1160 330 1130 352 1100 370 z" transform="rotate(154 1100 370)"/>
    <path d="M1100 370 C1110 318 1150 292 1176 300 C1160 330 1130 352 1100 370 z" transform="rotate(206 1100 370)"/>
    <path d="M1100 370 C1110 318 1150 292 1176 300 C1160 330 1130 352 1100 370 z" transform="rotate(257 1100 370)"/>
    <path d="M1100 370 C1110 318 1150 292 1176 300 C1160 330 1130 352 1100 370 z" transform="rotate(309 1100 370)"/>
  </g>
  <circle cx="1100" cy="370" r="30" fill="url(#fanhub)" stroke="#111" stroke-width="2"/>
  <circle cx="1000" cy="277" r="6" fill="#8b939c"/><circle cx="1200" cy="277" r="6" fill="#8b939c"/>
  <circle cx="1000" cy="463" r="6" fill="#8b939c"/><circle cx="1200" cy="463" r="6" fill="#8b939c"/>
</g>
<!-- tubing between chamber and fan -->
<rect x="938" y="352" width="50" height="36" fill="#555c64" stroke="#222" stroke-width="2"/>

<!-- temperature / humidity sensor -->
<g filter="url(#soft)">
  <rect x="500" y="492" width="96" height="58" rx="6" fill="#1f4e8c" stroke="#0e2a50" stroke-width="2"/>
  <rect x="534" y="506" width="26" height="26" rx="3" fill="#e9edf1"/>
  <g stroke="#d9b23c" stroke-width="3"><line x1="510" y1="550" x2="510" y2="566"/><line x1="526" y1="550" x2="526" y2="566"/><line x1="570" y1="550" x2="570" y2="566"/><line x1="586" y1="550" x2="586" y2="566"/></g>
</g>

<!-- main board -->
<g filter="url(#soft)">
  <rect x="500" y="600" width="640" height="150" rx="10" fill="url(#pcb)" stroke="#063d22" stroke-width="2"/>
  <g stroke="#e0c25a" stroke-width="2" fill="none" opacity="0.75">
    <path d="M520 620 h40 v40 h90"/><path d="M520 735 h120 v-30 h60"/><path d="M700 640 h150 v30 h40"/>
    <path d="M720 730 h160 v-20 h20"/><path d="M1060 620 v50 h-120"/><path d="M1120 735 h-80 v-25"/>
  </g>
  <rect x="566" y="616" width="118" height="118" rx="6" fill="url(#chip)"/>
  <g fill="#c9ced4"><rect x="556" y="626" width="10" height="5"/><rect x="556" y="646" width="10" height="5"/><rect x="556" y="666" width="10" height="5"/><rect x="556" y="686" width="10" height="5"/><rect x="556" y="706" width="10" height="5"/>
  <rect x="684" y="626" width="10" height="5"/><rect x="684" y="646" width="10" height="5"/><rect x="684" y="666" width="10" height="5"/><rect x="684" y="686" width="10" height="5"/><rect x="684" y="706" width="10" height="5"/></g>
  <circle cx="584" cy="634" r="5" fill="#555"/>
  <rect x="890" y="624" width="160" height="96" rx="6" fill="url(#metal)" stroke="#6b7279" stroke-width="2"/>
  <g stroke="#9aa1a8" stroke-width="1.5"><line x1="900" y1="640" x2="1040" y2="640"/><line x1="900" y1="656" x2="1040" y2="656"/><line x1="900" y1="672" x2="1040" y2="672"/><line x1="900" y1="688" x2="1040" y2="688"/><line x1="900" y1="704" x2="1040" y2="704"/></g>
  <rect x="740" y="640" width="26" height="40" rx="8" fill="#2c2c2c"/><rect x="780" y="640" width="26" height="40" rx="8" fill="#2c2c2c"/>
  <rect x="820" y="700" width="40" height="18" rx="3" fill="#c46a1c"/><rect x="740" y="700" width="40" height="18" rx="3" fill="#c46a1c"/>
  <circle cx="515" cy="615" r="7" fill="#d9b23c"/><circle cx="1125" cy="615" r="7" fill="#d9b23c"/>
  <circle cx="515" cy="735" r="7" fill="#d9b23c"/><circle cx="1125" cy="735" r="7" fill="#d9b23c"/>
</g>

<!-- NDIR CO2 sensor -->
<g filter="url(#soft)">
  <rect x="1162" y="606" width="140" height="146" rx="10" fill="url(#gold)" stroke="#6d530e" stroke-width="2"/>
  <rect x="1186" y="628" width="92" height="64" rx="6" fill="#7c6a2c"/>
  <g stroke="#c9b36a" stroke-width="2"><line x1="1190" y1="640" x2="1274" y2="640"/><line x1="1190" y1="652" x2="1274" y2="652"/><line x1="1190" y1="664" x2="1274" y2="664"/><line x1="1190" y1="676" x2="1274" y2="676"/></g>
</g>

<!-- battery pack -->
<g filter="url(#soft)">
  <rect x="510" y="782" width="800" height="156" rx="14" fill="#1a1a1a"/>
  <g><rect x="530" y="792" width="740" height="40" rx="20" fill="url(#cell)"/><rect x="1262" y="800" width="24" height="24" rx="4" fill="url(#metal)"/>
  <rect x="530" y="840" width="740" height="40" rx="20" fill="url(#cell)"/><rect x="1262" y="848" width="24" height="24" rx="4" fill="url(#metal)"/>
  <rect x="530" y="888" width="740" height="40" rx="20" fill="url(#cell)"/><rect x="1262" y="896" width="24" height="24" rx="4" fill="url(#metal)"/></g>
  <g fill="#fff" opacity="0.18"><rect x="560" y="797" width="680" height="7" rx="3"/><rect x="560" y="845" width="680" height="7" rx="3"/><rect x="560" y="893" width="680" height="7" rx="3"/></g>
</g>

<!-- airflow -->
<g stroke="#2f8fe8" stroke-width="9" fill="none" stroke-linecap="round" marker-end="url(#flow)" opacity="0.9">
  <line x1="170" y1="388" x2="410" y2="388"/>
  <line x1="1380" y1="370" x2="1530" y2="370"/>
</g>

<!-- labels -->
<g font-family="Segoe UI, Arial, sans-serif" font-size="33" fill="#1d2733">
  <g stroke="#1d2733" stroke-width="2.2" fill="none">
    <polyline points="396,196 470,196 572,358"/>
    <line x1="396" y1="330" x2="446" y2="330"/>
    <polyline points="396,522 430,522 520,522"/>
    <line x1="396" y1="676" x2="600" y2="676"/>
    <polyline points="396,876 520,876 560,860"/>
    <line x1="760" y1="122" x2="760" y2="292"/>
    <polyline points="560,72 560,90 610,282"/>
    <line x1="1406" y1="112" x2="1270" y2="112"/>
    <polyline points="1406,292 1330,292 1196,322"/>
    <polyline points="1406,452 1380,452 1352,416"/>
    <polyline points="1406,646 1340,646 1290,660"/>
  </g>
  <g fill="#fff" stroke="#1d2733" stroke-width="2.5">
    <circle cx="572" cy="358" r="7"/><circle cx="446" cy="330" r="7"/><circle cx="520" cy="522" r="7"/>
    <circle cx="600" cy="676" r="7"/><circle cx="560" cy="860" r="7"/><circle cx="760" cy="292" r="7"/>
    <circle cx="610" cy="282" r="7"/><circle cx="1270" cy="112" r="7"/><circle cx="1196" cy="322" r="7"/>
    <circle cx="1352" cy="416" r="7"/><circle cx="1290" cy="660" r="7"/>
  </g>
  <g text-anchor="end">
    <text x="388" y="207">Laser diode, 650 nm</text>
    <text x="388" y="341">Air inlet grille</text>
    <text x="388" y="512">Temperature &amp;</text><text x="388" y="552">humidity sensor</text>
    <text x="388" y="687">Microcontroller board</text>
    <text x="388" y="866">Li-ion battery pack,</text><text x="388" y="906">3 × 18650 cells</text>
  </g>
  <text x="760" y="110" text-anchor="middle">Photodetector</text>
  <text x="560" y="60" text-anchor="middle">Optical scattering chamber</text>
  <g text-anchor="start">
    <text x="1414" y="123">LoRa antenna, 868 MHz</text>
    <text x="1414" y="303">Exhaust fan, 5 V</text>
    <text x="1414" y="463">Air outlet</text>
    <text x="1414" y="657">NDIR CO₂ sensor</text>
  </g>
  <text x="96" y="446" font-style="italic" fill="#1d6fbf">Airflow ≈ 0.1 L/min</text>
</g>
</svg>"""


def add_photo_noise(img: Image.Image, sigma: float, seed: int) -> Image.Image:
    rng = np.random.default_rng(seed)
    arr = np.asarray(img.convert("RGB"), dtype=np.float32)
    h, w = arr.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    vignette = 1.0 - 0.10 * (((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2)
    arr = arr * vignette[..., None] + rng.normal(0.0, sigma, arr.shape)
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def make_micrograph(path: Path, seed: int = 11) -> None:
    """A text-free SEM-like image of particles on a fibrous filter (scale bar without a number)."""
    w, h = 1600, 1000
    rng = np.random.default_rng(seed)
    base = Image.new("L", (w, h), 70)
    d = ImageDraw.Draw(base)
    for _ in range(260):  # fibres
        x0, y0 = rng.uniform(-200, w + 200), rng.uniform(-200, h + 200)
        ang = rng.uniform(0, np.pi)
        length = rng.uniform(500, 1600)
        x1, y1 = x0 + np.cos(ang) * length, y0 + np.sin(ang) * length
        width = int(rng.integers(4, 16))
        shade = int(rng.integers(85, 170))
        d.line((x0, y0, x1, y1), fill=shade, width=width)
        d.line((x0, y0 - width / 3, x1, y1 - width / 3), fill=min(255, shade + 45), width=max(1, width // 4))
    base = base.filter(ImageFilter.GaussianBlur(2.2))
    layer = Image.new("L", (w, h), 0)
    mask = Image.new("L", (w, h), 0)
    dl, dm = ImageDraw.Draw(layer), ImageDraw.Draw(mask)
    for _ in range(420):  # particles: mostly small, a few large and irregular
        r = float(np.clip(rng.lognormal(1.6, 0.65), 2, 55))
        cx, cy = rng.uniform(0, w), rng.uniform(0, h)
        if r > 18 and rng.random() < 0.6:
            n = int(rng.integers(6, 11))
            angles = np.sort(rng.uniform(0, 2 * np.pi, n))
            radii = r * rng.uniform(0.6, 1.25, n)
            pts = [(cx + rr * np.cos(a), cy + rr * np.sin(a)) for a, rr in zip(angles, radii)]
            dm.polygon(pts, fill=255)
            dl.polygon(pts, fill=int(rng.integers(150, 215)))
        else:
            dm.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
            dl.ellipse((cx - r, cy - r, cx + r, cy + r), fill=int(rng.integers(170, 240)))
            dl.ellipse((cx - r * 0.55 - r * 0.2, cy - r * 0.55 - r * 0.2, cx + r * 0.2, cy + r * 0.2),
                       fill=255)
    layer = layer.filter(ImageFilter.GaussianBlur(1.3))
    mask = mask.filter(ImageFilter.GaussianBlur(1.0))
    halo = mask.filter(ImageFilter.GaussianBlur(6)).point(lambda v: int(v * 0.35))
    img = Image.composite(layer, base, mask)
    img = Image.composite(Image.new("L", (w, h), 0), img, halo.point(lambda v: v // 2))
    img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=2))
    d2 = ImageDraw.Draw(img)
    d2.rectangle((w - 300, h - 70, w - 60, h - 52), fill=245)  # scale bar, value given in the caption only
    rgb = Image.merge("RGB", (img, img, img))
    add_photo_noise(rgb, 7.0, seed + 1).convert("L").save(path, quality=90)


def capture(browser: str, work: Path, name: str, body: str, size: tuple[int, int], css: str = "") -> Image.Image:
    """Screenshot `body` (HTML/SVG) at exactly `size` pixels with the headless browser."""
    page = work / f"{name}.html"
    page.write_text("<!DOCTYPE html><html><head><meta charset='utf-8'><style>html,body{margin:0;overflow:hidden}"
                    + css + "</style></head><body>" + body + "</body></html>", encoding="utf-8", newline="\n")
    shot = work / f"{name}_raw.png"
    run_browser(browser, work, ["--screenshot=" + str(shot), f"--window-size={size[0]},{size[1]}",
                                "--hide-scrollbars", "--force-device-scale-factor=1", page.as_uri()])
    img = Image.open(shot).convert("RGB")
    if img.size != size:
        raise SystemExit(f"ERROR: {name} screenshot is {img.size}, expected {size}")
    return img


def make_cutaway(browser: str, work: Path, path: Path) -> None:
    add_photo_noise(capture(browser, work, "cutaway", CUTAWAY_SVG, (1800, 1200)), 3.0, 5).save(path, quality=92)


def make_icons(work: Path) -> None:
    """Two small raster status icons for the table cells of Table 4 (no letters, so nothing to OCR)."""
    s = 192
    ok = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(ok)
    d.ellipse((8, 8, s - 8, s - 8), fill=(46, 158, 91, 255))
    d.line(((52, 100), (84, 132), (142, 66)), fill="white", width=20, joint="curve")
    ok.resize((96, 96), Image.LANCZOS).save(work / "icon_ok.png")
    warn = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(warn)
    d.polygon(((s / 2, 14), (s - 10, s - 20), (10, s - 20)), fill=(224, 160, 32, 255))
    d.rounded_rectangle((s / 2 - 10, 62, s / 2 + 10, 128), radius=8, fill="white")
    d.ellipse((s / 2 - 11, 140, s / 2 + 11, 162), fill="white")
    warn.resize((96, 96), Image.LANCZOS).save(work / "icon_warn.png")
    make_pictograms(work)


def make_pictograms(work: Path) -> None:
    """Text-free pictures for the first column of Table 4, big enough (15 mm) to be extracted as table-cell images."""
    s = 360
    ink, sky = (38, 50, 66), (170, 214, 245)

    def canvas(bg: tuple[int, int, int]) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        im = Image.new("RGB", (s, s), "white")
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((6, 6, s - 6, s - 6), radius=46, fill=bg)
        return im, d

    def save(im: Image.Image, name: str) -> None:
        add_photo_noise(im.resize((240, 240), Image.LANCZOS), 1.5, len(name)).save(work / name)

    im, d = canvas((223, 238, 250))  # open window
    d.rectangle((70, 60, 290, 300), fill=sky, outline=ink, width=12)
    d.line((180, 60, 180, 300), fill=ink, width=10)
    d.polygon(((180, 66), (110, 96), (110, 284), (180, 294)), fill=(205, 228, 246), outline=ink)
    d.line(((110, 96), (110, 284)), fill=ink, width=10)
    for k in range(3):
        d.arc((200 + k * 22, 150, 330 + k * 22, 230), 120, 240, fill=(47, 111, 179), width=9)
    save(im, "pict_window.png")
    im, d = canvas((243, 236, 226))  # door
    d.rectangle((110, 50, 250, 310), fill=(176, 122, 76), outline=ink, width=12)
    d.rectangle((132, 80, 228, 170), outline=(120, 78, 44), width=8)
    d.rectangle((132, 196, 228, 286), outline=(120, 78, 44), width=8)
    d.ellipse((214, 176, 236, 198), fill=(230, 190, 80))
    save(im, "pict_door.png")
    im, d = canvas((230, 234, 238))  # fan unit
    d.rounded_rectangle((60, 60, 300, 300), radius=24, fill=(70, 78, 88), outline=ink, width=8)
    d.ellipse((90, 90, 270, 270), fill=(32, 36, 42))
    for k in range(6):
        d.pieslice((100, 100, 260, 260), k * 60, k * 60 + 34, fill=(150, 160, 172))
    d.ellipse((160, 160, 200, 200), fill=(200, 205, 210))
    save(im, "pict_fan.png")
    im, d = canvas((226, 243, 233))  # air purifier
    d.rounded_rectangle((105, 40, 255, 318), radius=30, fill=(250, 251, 252), outline=ink, width=10)
    for k in range(8):
        d.line((132, 120 + k * 22, 228, 120 + k * 22), fill=(150, 158, 166), width=8)
    d.ellipse((168, 62, 192, 86), fill=(46, 158, 91))
    save(im, "pict_purifier.png")
    im, d = canvas((238, 232, 248))  # CO2 display
    d.rounded_rectangle((50, 90, 310, 260), radius=18, fill=(30, 34, 40), outline=ink, width=8)
    for k, hgt in enumerate((40, 70, 110, 90, 130)):
        col = (46, 158, 91) if hgt < 100 else (224, 160, 32)
        d.rectangle((84 + k * 46, 236 - hgt, 114 + k * 46, 236), fill=col)
    d.rectangle((160, 260, 200, 300), fill=(90, 96, 104))
    d.rectangle((120, 296, 240, 312), fill=(90, 96, 104))
    save(im, "pict_display.png")


DECISION_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="1100" viewBox="0 0 1600 1100"
 font-family="Segoe UI, Arial, sans-serif" font-size="31" text-anchor="middle">
<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">
<path d="M0 0 L10 5 L0 10 z" fill="#3b4148"/></marker></defs>
<rect width="1600" height="1100" fill="#ffffff"/>
<g stroke="#3b4148" stroke-width="4" fill="none" marker-end="url(#a)">
  <line x1="800" y1="130" x2="800" y2="186"/>
  <line x1="1030" y1="290" x2="1196" y2="290"/>
  <line x1="800" y1="390" x2="800" y2="466"/>
  <polyline points="550,570 330,570 330,716"/>
  <polyline points="1050,570 1270,570 1270,716"/>
  <polyline points="330,820 330,900 800,900 800,946"/>
  <polyline points="1270,846 1270,900 800,900"/>
  <polyline points="590,995 80,995 80,290 566,290"/>
</g>
<rect x="590" y="60" width="420" height="70" rx="35" fill="#e8f1fb" stroke="#2f6fb3" stroke-width="4"/>
<text x="800" y="106">Read the CO₂ display</text>
<polygon points="800,190 1030,290 800,390 570,290" fill="#fff4e0" stroke="#d08a1c" stroke-width="4"/>
<text x="800" y="282">CO₂ above</text><text x="800" y="320">1,000 ppm?</text>
<polygon points="800,470 1050,570 800,670 550,570" fill="#fff4e0" stroke="#d08a1c" stroke-width="4"/>
<text x="800" y="562">Outdoor PM2.5</text><text x="800" y="600">above 25 µg/m³?</text>
<rect x="1200" y="245" width="330" height="90" rx="12" fill="#f2f3f4" stroke="#7a8086" stroke-width="4"/>
<text x="1365" y="301">No action needed</text>
<rect x="140" y="720" width="380" height="100" rx="12" fill="#e6f5ec" stroke="#2e8b57" stroke-width="4"/>
<text x="330" y="762">Open windows fully</text><text x="330" y="800">for 10 minutes</text>
<rect x="1060" y="720" width="420" height="126" rx="12" fill="#e6f5ec" stroke="#2e8b57" stroke-width="4"/>
<text x="1270" y="762">Run the air purifier;</text><text x="1270" y="800">open windows for</text>
<text x="1270" y="838">3 minutes only</text>
<rect x="590" y="950" width="420" height="90" rx="12" fill="#e8f1fb" stroke="#2f6fb3" stroke-width="4"/>
<text x="800" y="993">Check again after</text><text x="800" y="1029">15 minutes</text>
<g font-size="26" font-weight="700">
  <rect x="1078" y="270" width="72" height="40" rx="20" fill="#fff" stroke="#7a8086" stroke-width="3"/>
  <text x="1114" y="299" fill="#5b6167">No</text>
  <rect x="760" y="408" width="80" height="40" rx="20" fill="#fff" stroke="#2e8b57" stroke-width="3"/>
  <text x="800" y="437" fill="#2e8b57">Yes</text>
  <rect x="404" y="550" width="72" height="40" rx="20" fill="#fff" stroke="#7a8086" stroke-width="3"/>
  <text x="440" y="579" fill="#5b6167">No</text>
  <rect x="1120" y="550" width="80" height="40" rx="20" fill="#fff" stroke="#2e8b57" stroke-width="3"/>
  <text x="1160" y="579" fill="#2e8b57">Yes</text>
</g>
<text x="70" y="660" font-size="26" font-style="italic" fill="#2f6fb3" text-anchor="start"
 transform="rotate(-90 70 660)">repeat until below 1,000 ppm</text>
</svg>"""


def make_decision_tree(browser: str, work: Path, path: Path) -> None:
    """A flowchart saved as a picture: raster, but with text, so the rules say rebuild it (group A)."""
    capture(browser, work, "decision", DECISION_SVG, (1600, 1100)).save(path, optimize=True)


SCAN_HTML = """<div class="sheet">
<div class="top"><span>Harbourview Institute for Environmental Health</span><span>Form FI-2</span></div>
<h1>APPENDIX A &mdash; FIELD INSTALLATION CHECKLIST</h1>
<table class="meta"><tr><td>School:</td><td class="fill">Brookside Primary</td><td>Classroom:</td>
<td class="fill">C-05</td></tr><tr><td>Date:</td><td class="fill">4 September 2025</td><td>Installer:</td>
<td class="fill">D. Okoro</td></tr></table>
<ol>
<li><span class="box">&#x2715;</span>Mount the node 1.1&ndash;1.5 m above the floor, away from doors and windows.</li>
<li><span class="box">&#x2715;</span>Keep at least 1 m from radiators, kettles, printers and pupils' desks.</li>
<li><span class="box">&#x2715;</span>Check that the fan runs and the inlet grille is free of dust.</li>
<li><span class="box">&#x2715;</span>Confirm that the first LoRa packet has reached the gateway.</li>
<li><span class="box">&#x2715;</span>Photograph the installation and record the serial number below.</li>
<li><span class="box"></span>Hand the teacher the information leaflet (to follow in October).</li>
</ol>
<table class="meta"><tr><td>Serial no.:</td><td class="fill">PX-210-0457</td><td>Firmware:</td>
<td class="fill">2.3.1</td></tr></table>
<p class="lbl">Notes:</p>
<p class="hand">Node on the back wall, next to the bookshelf. The window above the radiator is usually kept
shut in winter &mdash; asked the teacher to open it during breaks.</p>
<div class="sign"><div><span class="hand big">D. Okoro</span><br>Installer</div>
<div><span class="hand big">J. Marsh</span><br>Head teacher</div></div>
<div class="pno">A-1</div>
</div>"""

SCAN_CSS = """
body{background:#fff}
.sheet{width:1240px;height:1754px;box-sizing:border-box;padding:150px 150px 120px;font:26px/1.55 'Courier New',
monospace;color:#1a1a1a;position:relative}
.top{display:flex;justify-content:space-between;font-size:21px;border-bottom:2px solid #222;padding-bottom:10px}
h1{font-size:31px;letter-spacing:1px;margin:70px 0 46px;font-weight:700}
table.meta{border-collapse:collapse;margin:0 0 34px}
table.meta td{padding:10px 18px 10px 0;white-space:nowrap}
td.fill{border-bottom:2px dotted #555;min-width:280px;font-family:'Segoe Script','Comic Sans MS',cursive;
font-size:27px;color:#1b2f6b}
ol{padding-left:44px;margin:0 0 40px}
li{margin-bottom:20px}
.box{display:inline-block;width:30px;height:30px;border:2px solid #222;margin-right:20px;vertical-align:-5px;
text-align:center;line-height:30px;font-family:'Segoe Script',cursive;color:#1b2f6b;font-size:26px}
.lbl{margin:10px 0 6px;font-weight:700}
.hand{font-family:'Segoe Script','Comic Sans MS',cursive;color:#1b2f6b;font-size:27px;line-height:1.8;margin:0}
.big{font-size:34px}
.sign{display:flex;justify-content:space-between;margin-top:150px}
.sign div{width:380px;border-top:2px solid #222;padding-top:8px;font-size:22px;position:relative}
.sign .hand{position:absolute;top:-62px;left:20px}
.pno{position:absolute;bottom:40px;left:0;right:0;text-align:center;font-size:22px}
"""


def make_scan_page(browser: str, work: Path, path: Path, seed: int = 21) -> None:
    """A typed and hand-filled form, printed and scanned: a whole page that is one picture, no text layer."""
    img = capture(browser, work, "scan", SCAN_HTML, (1240, 1754), SCAN_CSS).convert("L")
    rng = np.random.default_rng(seed)
    img = img.rotate(-0.7, resample=Image.BICUBIC, expand=False, fillcolor=255)
    arr = np.asarray(img, dtype=np.float32)
    h, w = arr.shape
    yy, xx = np.mgrid[0:h, 0:w]
    paper = 236 - 10 * (xx / w) - 6 * (yy / h)  # uneven scanner lighting
    arr = np.minimum(arr, paper) * (0.97 + 0.03 * rng.random((h, w)))
    arr += rng.normal(0, 4.5, arr.shape)
    for _ in range(45):  # dust
        x, y = int(rng.integers(0, w)), int(rng.integers(0, h))
        arr[y:y + 2, x:x + 2] = rng.uniform(60, 140)
    arr[:, :18] *= 0.55  # shadow of the scanner lid along the edge
    out = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.6))
    out.save(path, quality=82)


# --------------------------------------------------------------------------------------------------------------
# Vector figures (inline SVG, printed as real paths and text)
# --------------------------------------------------------------------------------------------------------------

def flowchart_svg() -> str:
    steps = (
        ("1", "Collection", ("1-min PM2.5, CO₂,", "temperature, RH")),
        ("2", "Quality control", ("Flag fan faults,", "RH > 95 %, spikes")),
        ("3", "Calibration", ("Humidity correction", "+ drift term")),
        ("4", "Aggregation", ("Hourly means; keep", "≥ 45 valid minutes")),
        ("5", "Dashboard", ("Alert when CO₂", "> 1,000 ppm")),
    )
    colours = ("#2f6fb3", "#7a5bb0", "#c0602a", "#2e8b6a", "#b03a5b")
    out = ['<svg class="flow" viewBox="0 0 1000 400" xmlns="http://www.w3.org/2000/svg" '
           'font-family="Segoe UI, Arial, sans-serif">',
           '<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
           'orient="auto"><path d="M0 0 L10 5 L0 10 z" fill="#444"/></marker></defs>']
    bw, gap, top, bh = 170, 37.5, 40, 150
    for i, ((num, title, lines), col) in enumerate(zip(steps, colours)):
        x = i * (bw + gap)
        out.append(f'<rect x="{x}" y="{top}" width="{bw}" height="{bh}" rx="12" fill="#fff" stroke="{col}" '
                   'stroke-width="2.5"/>')
        out.append(f'<path d="M{x} {top + 12} a12 12 0 0 1 12 -12 h{bw - 24} a12 12 0 0 1 12 12 v34 h-{bw} z" '
                   f'fill="{col}"/>')
        out.append(f'<circle cx="{x + 24}" cy="{top + 23}" r="13" fill="#fff"/>')
        out.append(f'<text x="{x + 24}" y="{top + 28.5}" font-size="15" font-weight="700" fill="{col}" '
                   f'text-anchor="middle">{num}</text>')
        out.append(f'<text x="{x + 44}" y="{top + 29}" font-size="15.5" font-weight="700" fill="#fff">{title}'
                   '</text>')
        for j, line in enumerate(lines):
            out.append(f'<text x="{x + bw / 2}" y="{top + 88 + j * 24}" font-size="15" fill="#222" '
                       f'text-anchor="middle">{line.replace("&", "&amp;").replace(">", "&gt;")}</text>')
        if i < len(steps) - 1:
            out.append(f'<line x1="{x + bw + 3}" y1="{top + 95}" x2="{x + bw + gap - 3}" y2="{top + 95}" '
                       'stroke="#444" stroke-width="2.5" marker-end="url(#arr)"/>')
    cx3 = 2 * (bw + gap)
    out.append(f'<rect x="{cx3}" y="300" width="{bw}" height="70" rx="10" fill="#f3f4f6" stroke="#666" '
               'stroke-width="2"/>')
    out.append(f'<text x="{cx3 + bw / 2}" y="330" font-size="15" font-weight="700" fill="#222" '
               'text-anchor="middle">Reference monitor</text>')
    out.append(f'<text x="{cx3 + bw / 2}" y="352" font-size="13.5" fill="#444" text-anchor="middle">'
               'co-location, 2 weeks</text>')
    out.append(f'<line x1="{cx3 + 50}" y1="300" x2="{cx3 + 50}" y2="{top + bh + 4}" stroke="#444" '
               'stroke-width="2.5" marker-end="url(#arr)"/>')
    x5 = 4 * (bw + gap) + bw / 2
    out.append(f'<path d="M{x5} {top + bh} V255 H{cx3 + 125} V{top + bh + 4}" fill="none" stroke="#b03a5b" '
               'stroke-width="2.5" stroke-dasharray="8 6" marker-end="url(#arr)"/>')
    out.append(f'<text x="{(x5 + cx3 + 125) / 2 + 20}" y="245" font-size="14.5" font-style="italic" '
               'fill="#b03a5b" text-anchor="middle">Recalibrate every 90 days</text>')
    out.append("</svg>")
    return "\n".join(out)


def bar_chart_svg() -> str:
    means = school_indoor_means()
    left, right, top, bottom, ymax = 80, 985, 30, 360, 18
    out = ['<svg class="chart" viewBox="0 0 1000 440" xmlns="http://www.w3.org/2000/svg" '
           'font-family="Segoe UI, Arial, sans-serif">']

    def y(v: float) -> float:
        return bottom - (bottom - top) * v / ymax

    for t in range(0, ymax + 1, 3):
        out.append(f'<line x1="{left}" y1="{y(t):.1f}" x2="{right}" y2="{y(t):.1f}" stroke="#e1e4e8" '
                   'stroke-width="1"/>')
        out.append(f'<text x="{left - 10}" y="{y(t) + 5:.1f}" font-size="14" fill="#444" text-anchor="end">{t}'
                   '</text>')
    out.append(f'<text transform="translate(24 {(top + bottom) / 2}) rotate(-90)" font-size="15" fill="#222" '
               'text-anchor="middle">PM2.5 (µg/m³)</text>')
    slot = (right - left) / len(SCHOOLS)
    for i, (key, (name, _b, _v, outdoor)) in enumerate(SCHOOLS.items()):
        x0 = left + i * slot + slot * 0.18
        bw = slot * 0.3
        for j, (val, col) in enumerate(((means[key], "#2f6fb3"), (outdoor, "#e08a3c"))):
            out.append(f'<rect x="{x0 + j * bw:.1f}" y="{y(val):.1f}" width="{bw - 2:.1f}" '
                       f'height="{bottom - y(val):.1f}" fill="{col}"/>')
        out.append(f'<text x="{left + i * slot + slot / 2:.1f}" y="{bottom + 24}" font-size="14" fill="#222" '
                   f'text-anchor="middle">{name}</text>')
    out.append(f'<line x1="{left}" y1="{bottom}" x2="{right}" y2="{bottom}" stroke="#333" stroke-width="1.5"/>')
    out.append(f'<line x1="{left}" y1="{y(15):.1f}" x2="{right}" y2="{y(15):.1f}" stroke="#c0392b" '
               'stroke-width="2" stroke-dasharray="9 6"/>')
    out.append(f'<text x="{right - 4}" y="{y(15) - 8:.1f}" font-size="14" fill="#c0392b" text-anchor="end">'
               'WHO 24-hour guideline</text>')
    lx = left + 20
    out.append(f'<rect x="{lx}" y="{bottom + 48}" width="18" height="14" fill="#2f6fb3"/>'
               f'<text x="{lx + 26}" y="{bottom + 60}" font-size="14.5" fill="#222">Indoor (classroom mean)</text>'
               f'<rect x="{lx + 230}" y="{bottom + 48}" width="18" height="14" fill="#e08a3c"/>'
               f'<text x="{lx + 256}" y="{bottom + 60}" font-size="14.5" fill="#222">Outdoor</text>')
    out.append("</svg>")
    return "\n".join(out)


TIMES = ("08:00", "08:30", "09:00", "09:30", "10:00", "10:30", "11:00", "11:30", "12:00", "12:30", "13:00",
         "13:30", "14:00", "14:30", "15:00", "15:30")
CO2_CLOSED = (520, 900, 1180, 1420, 1610, 1450, 1580, 1720, 1800, 1350, 1180, 1430, 1610, 1700, 1760, 1500)
CO2_BREAKS = (510, 860, 1120, 1350, 1530, 720, 1010, 1240, 1390, 640, 600, 930, 1180, 1340, 1450, 1050)
HOURS = ("08", "09", "10", "11", "12", "13", "14", "15")
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri")
HOUR_BASE = (700, 1050, 1250, 1150, 1310, 900, 1210, 1360)
DAY_FACTOR = (1.00, 1.04, 1.06, 1.02, 0.91)


def co2_day_svg() -> str:
    """Line chart for one column: CO2 over a school day, windows closed vs opened at breaks."""
    left, right, top, bottom, lo, hi = 62, 505, 18, 250, 400, 2000
    out = ['<svg class="chart" viewBox="0 0 520 330" xmlns="http://www.w3.org/2000/svg" '
           'font-family="Segoe UI, Arial, sans-serif">']

    def y(v: float) -> float:
        return bottom - (bottom - top) * (v - lo) / (hi - lo)

    def x(i: int) -> float:
        return left + (right - left) * i / (len(TIMES) - 1)

    for t in range(lo, hi + 1, 400):
        out.append(f'<line x1="{left}" y1="{y(t):.1f}" x2="{right}" y2="{y(t):.1f}" stroke="#e3e6ea"/>')
        out.append(f'<text x="{left - 7}" y="{y(t) + 4:.1f}" font-size="12" fill="#444" text-anchor="end">{t:,}'
                   '</text>')
    for i in range(0, len(TIMES), 4):
        out.append(f'<text x="{x(i):.1f}" y="{bottom + 18}" font-size="12" fill="#444" text-anchor="middle">'
                   f'{TIMES[i]}</text>')
    out.append(f'<line x1="{left}" y1="{bottom}" x2="{right}" y2="{bottom}" stroke="#333" stroke-width="1.2"/>')
    out.append(f'<line x1="{left}" y1="{y(1000):.1f}" x2="{right}" y2="{y(1000):.1f}" stroke="#c0392b" '
               'stroke-width="1.5" stroke-dasharray="6 4"/>')
    out.append(f'<text transform="translate(14 {(top + bottom) / 2}) rotate(-90)" font-size="12.5" fill="#222" '
               'text-anchor="middle">CO₂ (ppm)</text>')
    for series, col in ((CO2_CLOSED, "#b03a5b"), (CO2_BREAKS, "#2f6fb3")):
        pts = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(series))
        out.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="2.6"/>')
    out.append(f'<line x1="{left + 6}" y1="{bottom + 42}" x2="{left + 30}" y2="{bottom + 42}" stroke="#b03a5b" '
               f'stroke-width="3"/><text x="{left + 36}" y="{bottom + 46}" font-size="12.5" fill="#222">'
               'Windows closed</text>')
    out.append(f'<line x1="{left + 180}" y1="{bottom + 42}" x2="{left + 204}" y2="{bottom + 42}" '
               f'stroke="#2f6fb3" stroke-width="3"/><text x="{left + 210}" y="{bottom + 46}" font-size="12.5" '
               'fill="#222">Windows opened at breaks</text>')
    out.append("</svg>")
    return "\n".join(out)


def heat_colour(v: float) -> str:
    t = max(0.0, min(1.0, (v - 600) / 1000))
    stops = ((255, 247, 214), (253, 190, 110), (230, 110, 60), (165, 30, 45))
    seg = min(int(t * 3), 2)
    f = t * 3 - seg
    c = [round(a + (b - a) * f) for a, b in zip(stops[seg], stops[seg + 1])]
    return f"#{c[0]:02x}{c[1]:02x}{c[2]:02x}"


def heatmap_svg() -> str:
    """Full-width heat map: mean CO2 by weekday and hour (contiguous cells, values printed in them)."""
    left, top, cw, ch = 70, 30, 96, 44
    out = ['<svg class="chart" viewBox="0 0 1000 300" xmlns="http://www.w3.org/2000/svg" '
           'font-family="Segoe UI, Arial, sans-serif">']
    for j, hour in enumerate(HOURS):
        out.append(f'<text x="{left + j * cw + cw / 2}" y="{top - 9}" font-size="14" fill="#333" '
                   f'text-anchor="middle">{hour}:00</text>')
    for i, day in enumerate(WEEKDAYS):
        out.append(f'<text x="{left - 10}" y="{top + i * ch + ch / 2 + 5}" font-size="14" fill="#333" '
                   f'text-anchor="end">{day}</text>')
        for j, base in enumerate(HOUR_BASE):
            v = round(base * DAY_FACTOR[i] / 10) * 10
            out.append(f'<rect x="{left + j * cw}" y="{top + i * ch}" width="{cw}" height="{ch}" '
                       f'fill="{heat_colour(v)}"/>')
            ink = "#fff" if v >= 1300 else "#222"
            out.append(f'<text x="{left + j * cw + cw / 2}" y="{top + i * ch + ch / 2 + 5}" font-size="13.5" '
                       f'fill="{ink}" text-anchor="middle">{v:,}</text>')
    lx = left + 8 * cw + 34
    for k in range(20):
        v = 600 + k * 50
        out.append(f'<rect x="{lx}" y="{top + 5 * ch - (k + 1) * 11}" width="22" height="11.5" '
                   f'fill="{heat_colour(v + 25)}"/>')
    for v in (600, 1000, 1600):
        yy = top + 5 * ch - (v - 600) / 50 * 11
        out.append(f'<text x="{lx + 30}" y="{yy + 5:.1f}" font-size="13" fill="#333">{v:,}</text>')
    out.append(f'<text x="{lx - 4}" y="{top - 9}" font-size="13" fill="#333">ppm</text>')
    out.append("</svg>")
    return "\n".join(out)


def table4_html() -> str:
    ok = '<img class="icon" src="icon_ok.png" alt="">'
    warn = '<img class="icon" src="icon_warn.png" alt="">'
    groups = (
        ("Natural", (
            ("Open windows fully for 10 min at every break", "−28", "−35", "+6", "+4", "0", ok, "window"),
            ("Keep one window open 5 cm during lessons", "−22", "−26", "+9", "+5", "0", warn, "window"),
            ("Open the classroom door for cross-ventilation", "−15", "−19", "+3", "+2", "0", warn, "door"),
        )),
        ("Mechanical", (
            ("Service the supply fan and replace filters", "−18", "−14", "−21", "−17", "220", ok, "fan"),
            ("Raise the supply air rate by 30%", "−24", "−20", "−5", "−3", "0", warn, "fan"),
        )),
        ("Portable", (
            ("HEPA air purifier (CADR 250 m³/h)", "0", "0", "−45", "−38", "260", ok, "purifier"),
            ("CO₂ display visible from the teacher's desk", "−12", "−9", "+2", "+1", "60", ok, "display"),
        )),
    )
    out = ['<table class="t4"><caption><b>Table 4.</b> Effect of ventilation and filtration measures, relative to '
           'the four weeks before each measure.</caption><thead>',
           '<tr><th rowspan="2">Type</th><th rowspan="2" colspan="2">Measure</th><th colspan="2" class="grp">CO₂ change (%)'
           '</th><th colspan="2" class="grp">PM2.5 change (%)</th><th rowspan="2" class="n">Cost per room '
           '(USD)</th><th rowspan="2" class="c">Feasibility</th></tr>',
           '<tr><th class="n">Winter</th><th class="n">Summer</th><th class="n">Winter</th>'
           '<th class="n">Summer</th></tr></thead><tbody>']
    for gname, rows in groups:
        for k, (measure, c1, c2, p1, p2, cost, icon, pict) in enumerate(rows):
            first = f'<td rowspan="{len(rows)}" class="type">{gname}</td>' if k == 0 else ""
            cls = ' class="gstart"' if k == 0 else ""
            out.append(f'<tr{cls}>{first}<td class="pict"><img src="pict_{pict}.png" alt=""></td><td>{measure}</td>' + "".join(f'<td class="n">{v}</td>' for v in
                       (c1, c2, p1, p2, cost)) + f'<td class="c">{icon}</td></tr>')
    out.append("</tbody></table>")
    return "".join(out)


# --------------------------------------------------------------------------------------------------------------
# The report
# --------------------------------------------------------------------------------------------------------------

CSS = """
@page { size: A4; margin: 0; }
@page land { size: A4 landscape; margin: 0; }
html, body { margin: 0; padding: 0; }
body { font-family: Cambria, Georgia, 'Times New Roman', serif; font-size: 10pt; line-height: 1.45; color: #1b1b1b;
       -webkit-print-color-adjust: exact; print-color-adjust: exact; }
.page { width: 210mm; height: 296.6mm; box-sizing: border-box; padding: 20mm 20mm 18mm; position: relative;
        overflow: hidden; break-after: page; }
.page:last-child { break-after: auto; }
.page.land { page: land; width: 297mm; height: 209.6mm; padding: 18mm 18mm 15mm; }
.runhead { position: absolute; top: 9mm; left: 20mm; right: 20mm; display: flex; justify-content: space-between;
           font: 8pt 'Segoe UI', Arial, sans-serif; color: #6a6f75; border-bottom: 0.5pt solid #b9bec4;
           padding-bottom: 1.4mm; }
.land .runhead { left: 18mm; right: 18mm; }
.folio { position: absolute; bottom: 8mm; left: 0; right: 0; text-align: center;
         font: 8.5pt 'Segoe UI', Arial, sans-serif; color: #555; }
h1, h2, h3 { font-family: 'Segoe UI', Arial, sans-serif; color: #12324f; }
h1 { font-size: 20pt; line-height: 1.2; margin: 6mm 0 2mm; font-weight: 700; }
h2 { font-size: 12.5pt; margin: 5mm 0 2mm; }
h3 { font-size: 10.5pt; margin: 3.5mm 0 1.2mm; }
p { margin: 0 0 2.2mm; text-align: justify; hyphens: auto; }
.kicker { font: 600 9pt 'Segoe UI', Arial, sans-serif; letter-spacing: 0.08em; text-transform: uppercase;
          color: #2f6fb3; }
.authors { font: 10.5pt 'Segoe UI', Arial, sans-serif; margin: 0 0 1mm; }
.affil { font-size: 8.8pt; color: #555; margin: 0 0 5mm; line-height: 1.35; }
.abstract { border-top: 1pt solid #12324f; border-bottom: 1pt solid #12324f; padding: 3mm 0; margin-bottom: 4mm; }
.abstract b { font-family: 'Segoe UI', Arial, sans-serif; color: #12324f; }
.callout { background: #eef4fb; border-left: 4pt solid #2f6fb3; padding: 3mm 4mm 2mm; margin: 0 0 3mm; }
.callout h3 { margin: 0 0 1.5mm; }
.callout ul { margin: 0; padding-left: 5mm; }
.callout li { margin-bottom: 1mm; }
sup.fn { font-size: 7pt; }
.footnotes { position: absolute; bottom: 16mm; left: 20mm; right: 20mm; font-size: 8pt; line-height: 1.35;
             color: #333; border-top: 0.5pt solid #999; padding-top: 1.6mm; }
.footnotes p { margin: 0 0 0.8mm; text-align: left; }
.two-col { column-count: 2; column-gap: 8mm; }
.two-col h2:first-child { margin-top: 0; }
.eq { display: flex; align-items: center; margin: 2.5mm 0 3mm; break-inside: avoid; }
.eq math { flex: 1; font-size: 11pt; }
.eq .no { width: 9mm; text-align: right; }
figure { margin: 3mm 0 4mm; }
figure img, figure svg { display: block; width: 100%; height: auto; }
figcaption { font-size: 8.8pt; line-height: 1.4; color: #333; margin-top: 2mm; }
figcaption b { font-family: 'Segoe UI', Arial, sans-serif; color: #12324f; }
table { border-collapse: collapse; width: 100%; font-family: Calibri, 'Segoe UI', Arial, sans-serif; }
caption { caption-side: top; text-align: left; font-size: 9pt; margin-bottom: 1.6mm; }
caption b { font-family: 'Segoe UI', Arial, sans-serif; color: #12324f; }
th, td { padding: 1.1mm 1.4mm; vertical-align: top; }
thead th { border-top: 1.2pt solid #12324f; border-bottom: 0.8pt solid #12324f; text-align: left;
           font-weight: 700; background: #f2f5f8; }
tbody tr:last-child td { border-bottom: 1.2pt solid #12324f; }
td.n, th.n { text-align: right; font-variant-numeric: tabular-nums; }
td.n, .t1 td:nth-child(2) { white-space: nowrap; }
tr.total td { font-weight: 700; border-top: 0.6pt solid #12324f; }
.t1 { font-size: 8.4pt; line-height: 1.3; }
.t2 { font-size: 8.6pt; line-height: 1.32; }
.t2 tbody tr:nth-child(even) td, .t3 tbody tr:nth-child(even) td { background: #f7f9fb; }
.t3 { font-size: 9.6pt; }
.tnote { font-size: 8pt; color: #444; margin-top: 1.6mm; line-height: 1.35; text-align: left; }
.rot { position: absolute; top: 20mm; left: 20mm; width: 170mm; height: 258mm; }
.rot-inner { position: absolute; top: 0; left: 0; width: 258mm; height: 170mm; transform-origin: 0 0;
             transform: translateY(258mm) rotate(-90deg); }
.refs { font-size: 8.6pt; line-height: 1.38; padding-left: 6mm; margin: 0; }
.refs li { margin-bottom: 1mm; }
p.cont { text-indent: 0; }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; column-gap: 8mm; align-items: start; }
.grid2 p:last-child { margin-bottom: 0; }
figure.incol { margin: 2mm 0 3mm; }
figure.span { margin: 4mm 0 4mm; }
.t4 { font-size: 8.6pt; line-height: 1.3; margin-top: 3mm; }
.t4 thead th { vertical-align: bottom; }
.t4 thead tr:first-child th { border-bottom: none; }
.t4 thead th.grp { text-align: center; border-bottom: 0.6pt solid #12324f; }
.t4 thead tr + tr th { border-top: none; }
.t4 td.type { font-weight: 700; color: #12324f; border-right: 0.5pt solid #c9d1d9; }
.t4 tr.gstart td { border-top: 0.6pt solid #9aa5b1; }
.t4 td.c, .t4 th.c { text-align: center; }
.t4 td { vertical-align: middle; }
.t4 td.pict { width: 16mm; padding: 1mm; }
.t4 td.pict img { display: block; width: 15mm; height: 15mm; }
img.icon { width: 4.6mm; height: 4.6mm; display: inline-block; vertical-align: middle; }
.page.scan { padding: 0; }
.page.scan img { display: block; width: 210mm; height: 296.6mm; }
"""

RUNHEAD = ('<div class="runhead"><span>Low-Cost Air-Quality Sensors in Primary Schools</span>'
           '<span>Technical Report TR-2026-07</span></div>')


def page(n: int, body: str, cls: str = "") -> str:
    return (f'<div class="page{(" " + cls) if cls else ""}">{RUNHEAD}{body}'
            f'<div class="folio">{n}</div></div>')


def table2_html(rows: tuple, continued: bool, med: str) -> str:
    head = ("Classroom", "School", "Built", "Vent.", "Floor", "Pupils", "Valid days", "PM2.5 indoor (µg/m³)",
            "PM2.5 outdoor (µg/m³)", "I/O ratio", "Mean CO₂ (ppm)", "Occupied hours &gt; 1,000 ppm (%)")
    num = {2, 4, 5, 6, 7, 8, 9, 10, 11}
    cap = ("<b>Table 2 (continued).</b> Deployment summary by classroom." if continued else
           "<b>Table 2.</b> Deployment summary by classroom, September 2025 – June 2026.")
    out = [f'<table class="t2"><caption>{cap}</caption><thead><tr>']
    out += [f'<th{" class=n" if i in num else ""}>{h}</th>' for i, h in enumerate(head)]
    out.append("</tr></thead><tbody>")
    for room, school, floor, pupils, days, indoor, co2, pct in rows:
        name, built, vent, outdoor = SCHOOLS[school]
        cells = (room, name, built, vent, floor, pupils, days, f"{indoor:.1f}", f"{outdoor:.1f}",
                 f"{ratio(indoor, outdoor):.2f}", f"{co2:,}", pct)
        out.append("<tr>" + "".join(f'<td{" class=n" if i in num else ""}>{c}</td>' for i, c in enumerate(cells))
                   + "</tr>")
    out.append("</tbody></table>")
    if continued:
        out.append('<p class="tnote">Vent. = ventilation: N, natural (opening windows); M, mechanical; H, hybrid. '
                   'Valid days are school days with at least six valid occupied hours (maximum 178). Occupied hours '
                   'are 08:00–15:30 on school days. I/O ratio = mean indoor PM2.5 ÷ mean outdoor PM2.5 over the '
                   f'same hours; the median across the 20 classrooms is {med}.</p>')
    return "".join(out)


def table3_html() -> str:
    out = ['<table class="t3"><caption><b>Table 3.</b> Monthly mean indoor PM2.5 by school (µg/m³), occupied '
           'hours only.</caption><thead><tr><th>School</th>']
    out += [f'<th class="n">{m}</th>' for m in MONTHS]
    out.append('<th class="n">Year</th></tr></thead><tbody>')
    for name, vals, year in monthly_table():
        cls = ' class="total"' if name == "All schools" else ""
        out.append(f"<tr{cls}><td>{name}</td>" + "".join(f'<td class="n">{v:.1f}</td>' for v in vals)
                   + f'<td class="n">{year:.1f}</td></tr>')
    out.append("</tbody></table>")
    return "".join(out)


def build_html(claims: dict[str, str]) -> str:
    med, over = claims["median_ratio"], claims["over"]
    p1 = f"""
<div class="kicker">Technical Report TR-2026-07 · June 2026</div>
<h1>Field Evaluation of Low-Cost Air-Quality Sensors in Urban Primary Schools</h1>
<p class="authors">Maren Holloway<sup>1</sup>, Daniel Okoro<sup>2</sup> and Linh Tran<sup>1</sup></p>
<p class="affil"><sup>1</sup> Harbourview Institute for Environmental Health<br>
<sup>2</sup> Department of Civil Engineering, Eastmere University</p>
<div class="abstract"><p><b>Abstract.</b> Children spend roughly a third of their weekday hours in classrooms, yet
indoor air in schools is rarely measured. We installed 28 low-cost sensor nodes, one in each of 20 classrooms
and one outdoors at each of eight primary schools, and ran them for a full school year (September 2025 – June
2026) alongside co-located reference instruments. After a two-stage calibration that corrects for relative
humidity and sensor drift, hourly PM2.5 estimates agreed closely with the reference (R² = 0.91; RMSE =
2.4 µg/m³). Carbon dioxide readings showed that {over} of the 20 classrooms exceeded 1,000 ppm for more than a
quarter of occupied hours, which points to poor ventilation, rather than outdoor pollution, as the main problem.
We describe the hardware, the calibration workflow and the data-quality rules, and discuss what schools can
realistically do with the results.</p></div>
<div class="callout"><h3>Key findings</h3><ul>
<li>Calibrated sensors stayed within ±3 µg/m³ of the reference PM2.5 for 92% of hours.</li>
<li>Indoor PM2.5 was lower than outdoor PM2.5 in every classroom (median indoor/outdoor ratio {med}).</li>
<li>Ventilation, not outdoor air, drove most problems: CO₂ exceeded 1,000 ppm for over 25% of occupied hours in
{over} of 20 classrooms.</li>
<li>A complete node costs about USD 140, roughly one fiftieth of a reference monitor.</li></ul></div>
<h2>1&nbsp;&nbsp;Introduction</h2>
<p>Fine particulate matter (PM2.5)<sup class="fn">a</sup> and carbon dioxide (CO₂) are two of the most useful
indicators of classroom air quality. PM2.5 is associated with respiratory and cardiovascular effects, while high
CO₂ is a proxy for an insufficient supply of fresh air and has been linked to poorer attention. Reference-grade
monitors are accurate but cost several thousand dollars each, which puts continuous, room-by-room monitoring out
of reach for most school districts.</p>
<p>Schools are also a difficult setting for any measurement campaign. Rooms are shared by different classes
during the day, windows and doors are opened and closed for reasons that have nothing to do with air quality, and
staff have little time to look after instruments. Whatever is installed must keep working for months without
attention, survive curious pupils, and produce results that a head teacher can understand without help.</p>
<p>Low-cost optical sensors have changed that calculation, but their raw output drifts over time and is strongly
affected by humidity. This report asks a practical question: with a modest calibration effort, are such sensors
good enough to guide ventilation decisions in real schools? Section 2 describes the sites, the instruments and
the calibration procedure, Section 3 the sensor hardware, and Section 4 the results, from sensor accuracy to the
daily and seasonal patterns in classrooms. Section 5 discusses what the results mean for schools, including the
short decision guide that we gave to teachers at the end of the study, which</p>
<div class="footnotes">
<p><sup>a</sup> PM2.5 denotes airborne particles with an aerodynamic diameter of 2.5 µm or less.</p>
</div>"""

    p2 = """
<div class="two-col">
<p class="cont">turned out to be the part of the project that teachers used most, even in schools where the
online dashboard itself was rarely opened after the first few weeks.</p>
<h2>2&nbsp;&nbsp;Methods</h2>
<h3>2.1&nbsp;&nbsp;Study sites</h3>
<p>The study covered eight public primary schools in a coastal city with a temperate maritime climate. They were
chosen to span a range of building ages (1962–2019), ventilation strategies (natural, mechanical and hybrid) and
distances from major roads (40–850 m). In each school we instrumented two or three classrooms, giving 20
classrooms in total, plus one outdoor location on the roof or a sheltered wall.</p>
<h3>2.2&nbsp;&nbsp;Sensor nodes</h3>
<p>Each node combines an optical particle sensor, a non-dispersive infrared (NDIR) CO₂ sensor and a combined
temperature and humidity sensor (Section 3). Nodes record one-minute averages and transmit them every ten minutes
over a LoRaWAN network; a memory card keeps a backup copy in case the radio link fails. Field staff installed
every node with the same checklist (Appendix A).</p>
<h3>2.3&nbsp;&nbsp;Calibration</h3>
<p>Raw PM2.5 readings were corrected in two stages. The first stage removes the growth of hygroscopic particles
at high relative humidity (RH):</p>
<div class="eq"><math display="block"><msub><mi>PM</mi><mi>c</mi></msub><mo>=</mo><mfrac><mrow><msub><mi>PM</mi>
<mtext>raw</mtext></msub><mo>−</mo><msub><mi>β</mi><mn>0</mn></msub></mrow><mrow><msub><mi>β</mi><mn>1</mn></msub>
<mo>+</mo><msub><mi>β</mi><mn>2</mn></msub><mo>·</mo><mfrac><msup><mi>RH</mi><mn>2</mn></msup><mrow><mn>1</mn>
<mo>−</mo><mi>RH</mi></mrow></mfrac></mrow></mfrac></math><span class="no">(1)</span></div>
<p>where RH is expressed as a fraction and β<sub>0</sub>, β<sub>1</sub> and β<sub>2</sub> are fitted against a
co-located reference monitor during two weeks at the start of the year. The second stage re-estimates a slowly
varying drift term every 90 days from repeated co-location (Fig. 1). Agreement with the reference is summarized by
the root-mean-square error</p>
<div class="eq"><math display="block"><mtext>RMSE</mtext><mo>=</mo><msqrt><mrow><mfrac><mn>1</mn><mi>n</mi></mfrac>
<munderover><mo>∑</mo><mrow><mi>i</mi><mo>=</mo><mn>1</mn></mrow><mi>n</mi></munderover><msup><mrow><mo>(</mo>
<msub><mover><mi>y</mi><mo>^</mo></mover><mi>i</mi></msub><mo>−</mo><msub><mi>y</mi><mi>i</mi></msub><mo>)</mo>
</mrow><mn>2</mn></msup></mrow></msqrt></math><span class="no">(2)</span></div>
<p>where ŷ<sub><i>i</i></sub> is the calibrated sensor value and <i>y<sub>i</sub></i> the reference value for
hour <i>i</i>.</p>
<h3>2.4&nbsp;&nbsp;Data-quality rules</h3>
<p>An hour was kept only if at least 45 of its 60 one-minute records were valid. A record was marked invalid when
the fan current was out of range, when relative humidity exceeded 95%, or when the reading jumped by more than
500 µg/m³ within one minute, which usually means an insect or a dust deposit in the inlet. Overall, 96.8% of
classroom-hours passed these checks.</p>
<h3>2.5&nbsp;&nbsp;Processing workflow</h3>
<p>Figure 1 summarizes the processing chain. Steps 1 to 4 run automatically on a small server at the institute;
step 5 publishes the hourly values to a dashboard that teachers can open on any phone, and sends a short message
to the class teacher when CO₂ stays above 1,000 ppm for more than 20 minutes.</p>
</div>"""

    p3 = f"""
<h2 style="margin-top:2mm">Processing workflow</h2>
<figure>{flowchart_svg()}
<figcaption><b>Figure 1.</b> Data-processing workflow, from one-minute raw readings to the school dashboard. The
reference monitor feeds the calibration step; the dashed arrow shows the 90-day recalibration loop.</figcaption>
</figure>
<p>Each step writes its own log, so that a suspicious value on the dashboard can be traced back to the raw
one-minute records. Calibration coefficients are versioned: when the drift term is re-estimated, earlier hours are
not recomputed, which keeps published values stable for teachers who have already acted on them.</p>"""

    p4 = """
<h2 style="margin-top:2mm">3&nbsp;&nbsp;Sensor hardware</h2>
<p>All components fit in a wall-mounted enclosure of 160 × 120 × 55 mm (Fig. 2). A small fan draws classroom air
through the inlet grille and past a laser beam; particles scatter light onto a photodetector, and the pulse
heights are converted into particle counts and mass concentrations. The CO₂ sensor and the climate sensor sit in
the same air stream, away from the warm electronics.</p>
<figure style="width:150mm;margin-left:auto;margin-right:auto"><img src="fig2_cutaway.jpg" alt="">
<figcaption><b>Figure 2.</b> Cutaway view of a sensor node. Air enters through the inlet grille, passes the laser
beam in the optical chamber and leaves through the fan outlet.</figcaption></figure>
<figure style="width:105mm;margin-left:auto;margin-right:auto"><img src="fig3_micrograph.jpg" alt="">
<figcaption><b>Figure 3.</b> Scanning electron micrograph of a reference filter after 30 days in classroom C-07.
Scale bar: 50 µm.</figcaption></figure>"""

    t1_head = ("Component", "Model", "Measurand", "Principle", "Range", "Resolution", "Unit cost (USD)",
               "Data completeness (%)", "R² vs reference")
    t1_rows = (
        ("Particle sensor", "PX-210", "PM1, PM2.5, PM10", "Laser scattering", "0–1,000 µg/m³", "1 µg/m³", "38",
         "96.8", "0.91"),
        ("CO₂ sensor", "CX-40", "CO₂", "NDIR", "400–5,000 ppm", "1 ppm", "46", "98.1", "0.97"),
        ("Climate sensor", "HT-3", "Temperature", "Band-gap", "−40 to 85\u00a0°C", "0.01\u00a0°C", "4", "99.4", "0.99"),
        ("", "", "Relative humidity", "Capacitive", "0–100%", "0.01%", "", "99.4", "0.95"),
        ("Radio module", "LR-868", "—", "LoRaWAN", "up to 5 km", "—", "12", "97.5", "—"),
        ("Controller, enclosure", "—", "—", "—", "—", "—", "40", "—", "—"),
    )
    num1 = {6, 7, 8}
    t1 = ['<table class="t1"><caption><b>Table 1.</b> Characteristics and field performance of the node components.'
          '</caption><thead><tr>']
    t1 += [f'<th{" class=n" if i in num1 else ""}>{h}</th>' for i, h in enumerate(t1_head)]
    t1.append("</tr></thead><tbody>")
    for r in t1_rows:
        t1.append("<tr>" + "".join(f'<td{" class=n" if i in num1 else ""}>{c}</td>' for i, c in enumerate(r))
                  + "</tr>")
    t1.append('<tr class="total"><td>Complete node</td><td></td><td></td><td></td><td></td><td></td>'
              '<td class="n">140</td><td></td><td></td></tr></tbody></table>')
    p5 = f"""
<h2 style="margin-top:2mm">4&nbsp;&nbsp;Results</h2>
<h3>4.1&nbsp;&nbsp;Sensor performance</h3>
<p>Table 1 lists the components of a node together with their field performance over the year. Data completeness
is the share of scheduled hours with a valid record after quality control; R² refers to hourly values against the
co-located reference instruments.</p>
{"".join(t1)}
<p class="tnote">— not applicable. The climate sensor measures both temperature and relative humidity; its cost
is shown once. Prices are for orders of 50 units in 2025.</p>
<p style="margin-top:3mm">The particle sensor met the target set at the start of the project (R² ≥ 0.85) only
after calibration: before correction, R² was 0.64 and readings were biased high by 38% on humid days. The CO₂
sensor needed no correction beyond its built-in automatic baseline, although we disabled that feature in the
three classrooms that were occupied at weekends, where it would otherwise have treated a busy room as clean
air.</p>
<h3>4.2&nbsp;&nbsp;Classroom conditions</h3>
<p>Table 2 summarizes conditions in each classroom. Indoor PM2.5 was lower than outdoor PM2.5 everywhere, by the
largest margin in the two mechanically ventilated schools, whose supply air passes through filters. CO₂ told a
different story: in all eleven naturally ventilated classrooms the mean exceeded 1,000 ppm, and windows were
usually closed during lessons in the colder months.</p>"""

    first, rest = CLASSROOMS[:ROWS_ON_FIRST_ROTATED_PAGE], CLASSROOMS[ROWS_ON_FIRST_ROTATED_PAGE:]
    p6 = f'<div class="rot"><div class="rot-inner">{table2_html(first, False, med)}</div></div>'
    p7 = f'<div class="rot"><div class="rot-inner">{table2_html(rest, True, med)}</div></div>'
    p8 = f"""
<h3 style="margin-top:0">4.3&nbsp;&nbsp;Seasonal pattern</h3>
<p>Indoor PM2.5 peaked in December and January, when windows stayed closed and outdoor concentrations rose
during cold, still weather (Table 3). The ranking of schools hardly changed from month to month: Elmwood, 40 m
from a ring road, was the highest in every month, and Cedar Hill, with filtered mechanical ventilation, the
lowest.</p>
{table3_html()}
<p class="tnote">Values are means of all classrooms in a school. Months with fewer than 10 valid school days in a
classroom (none in this study) would be shown in italics.</p>"""
    p9 = f"""
<div class="grid2">
<div>
<h3 style="margin-top:0">4.4&nbsp;&nbsp;A typical school day</h3>
<p>The daily cycle of CO₂ follows the timetable closely. Concentrations rise steeply in the first lesson, fall
while pupils are out at break and lunch, and climb again as soon as they return. How far they fall depends almost
entirely on what happens to the windows.</p>
<figure class="incol">{co2_day_svg()}
<figcaption><b>Figure 4.</b> CO₂ in classroom C-05 on two Tuesdays in November, with the windows kept closed and
with the windows opened fully at each break. The dashed line marks 1,000 ppm.</figcaption></figure>
<p>On the day with the windows closed, CO₂ in C-05 passed 1,000 ppm before 09:00 and stayed above it for the rest
of the day apart from lunch (Fig. 4). When the teacher opened the windows fully at each break, the concentration
fell</p>
</div>
<div>
<p class="cont">to about 700 ppm within ten minutes, and the share of lessons spent above 1,000 ppm dropped from
81% to 52%. The effect did not last through a whole lesson, but it reset the room to a much lower starting point
each time.</p>
<p>The same pattern appears in every naturally ventilated classroom. Averaged over the year, the highest values
occur in the last lesson before lunch and the last lesson of the day, and Friday is the cleanest day of the week
because two classes have their sports lessons outdoors (Fig. 5).</p>
<p>Mechanically ventilated classrooms show a much flatter profile: their supply fans run on a fixed schedule from
07:30, so CO₂ rarely rises above 900 ppm even in a full room, and breaks make little difference.</p>
</div>
</div>
<figure class="span">{heatmap_svg()}
<figcaption><b>Figure 5.</b> Mean CO₂ (ppm) by weekday and hour in the eleven naturally ventilated classrooms,
September 2025 – June 2026. Lunch is 12:00–12:45.</figcaption></figure>
<div class="grid2">
<div>
<h3 style="margin-top:0">4.5&nbsp;&nbsp;Teachers and windows</h3>
<p>Teachers' habits explained much of the difference between classrooms in similar buildings. In interviews at
the end of the year, most teachers knew that a stuffy room is bad for concentration, but few had a reliable sense
of when a room had become stuffy: after a morning in the same room, a teacher usually noticed it only once CO₂ was
well above 1,500 ppm.</p>
</div>
<div>
<p>The interviews also showed why windows stayed closed: street noise, draughts onto the pupils next to the
window and, in winter, the cost of heating.</p>
<p>Simple feedback helped. In the six classrooms that received a CO₂ display in January, windows were opened at
more breaks than before, and the share of lessons above 1,000 ppm fell by a third. Where the display hung on the
back wall the effect was smaller: teachers were far more likely to open windows when the display was visible
from</p>
</div>
</div>"""

    p10 = f"""
<div class="two-col">
<p class="cont">the front of the room.</p>
<h3>4.6&nbsp;&nbsp;Which measures worked</h3>
<p>From January onwards, schools tried the measures listed in Table 4. Each measure was introduced in at least
two classrooms for four weeks and compared with the four weeks before it. Opening the windows fully at every break
was the most effective measure that cost nothing, while a portable air purifier reduced PM2.5 sharply but, as
expected, did nothing for CO₂.</p>
</div>
{table4_html()}
<p class="tnote">Negative values are reductions. Feasibility: green, easy to keep up without extra staff time;
amber, effective but with drawbacks reported by teachers (draughts, noise or higher energy use).</p>
<p style="margin-top:3mm">Measures that relied on teachers changing a habit worked only while someone reminded
them. In the two schools where the head teacher mentioned ventilation at the weekly staff meeting, the effect of
opening windows at breaks lasted for the whole trial; elsewhere it faded after about two weeks.</p>"""

    p12 = f"""
<h2 style="margin-top:2mm">5&nbsp;&nbsp;Discussion</h2>
<p>Three results matter most for schools. First, after calibration the sensors were accurate enough for the
decisions schools actually make, such as when to open windows or whether a ventilation unit needs servicing.
Second, indoor particle levels stayed below the outdoor levels and below the WHO 24-hour guideline in every school
(Fig. 6). Third, CO₂ was the measurement that teachers found most useful, because it responds within minutes to
opening a window.</p>
<figure>{bar_chart_svg()}
<figcaption><b>Figure 6.</b> Mean indoor and outdoor PM2.5 by school during occupied hours. The dashed line marks
the WHO 24-hour guideline of 15 µg/m³.</figcaption></figure>
<p>The study has two main limitations. It covers a single city with a mild climate, where opening windows in
winter is uncomfortable but possible; and the classrooms were not chosen at random, since schools volunteered to
take part. Neither limitation is likely to change the main conclusion that ventilation, not outdoor pollution, is
the first thing to fix.</p>"""

    p13 = """
<h3 style="margin-top:2mm">5.1&nbsp;&nbsp;Guidance for teachers</h3>
<p>At the end of the study we condensed the results into a one-page decision guide (Fig. 7), which was printed
and pinned next to the CO₂ display in each classroom. It deliberately asks only two questions, because teachers
told us that anything longer would not be read in the middle of a lesson.</p>
<figure style="width:140mm;margin-left:auto;margin-right:auto"><img src="fig7_decision.png" alt="">
<figcaption><b>Figure 7.</b> Decision guide for teachers. The outdoor PM2.5 value comes from the school's
outdoor node and is shown on the same display.</figcaption></figure>
<h2>References</h2>
<ol class="refs">
<li>Holloway, M. and Tran, L. (2024). Humidity artefacts in optical particle counters: a field comparison.
<i>Harbourview Technical Notes</i>, 12, 45–59.</li>
<li>Okoro, D. (2023). Ventilation retrofits in naturally ventilated schools. <i>Eastmere Journal of Building
Science</i>, 8(2), 101–118.</li>
<li>Harbourview Institute for Environmental Health (2025). <i>Classroom Air Quality: A Guide for School
Leaders</i>. Harbourview: HIEH Press.</li>
<li>Tran, L., Holloway, M. and Okoro, D. (2026). Drift correction for low-cost PM2.5 sensors using periodic
co-location. <i>Harbourview Technical Notes</i>, 14, 3–17.</li>
</ol>"""
    p15 = """
<h2 style="margin-top:2mm">Acknowledgements</h2>
<p>We thank the staff and pupils of the eight participating schools for hosting the sensors, and the city's
environmental monitoring unit for lending the reference instruments.</p>
<p>Contact: Air Quality Team, Harbourview Institute for Environmental Health, aq-team@example.org</p>"""

    pages = [
        page(1, p1), page(2, p2), page(3, p3), page(4, p4), page(5, p5), page(6, p6), page(7, p7),
        page(8, p8, "land"), page(9, p9), page(10, p10), '<div class="page"></div>', page(12, p12),
        page(13, p13), '<div class="page scan"><img src="appendix_scan.jpg" alt=""></div>', page(15, p15),
    ]
    return ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Field Evaluation of Low-Cost '
            'Air-Quality Sensors in Urban Primary Schools</title><style>' + CSS + "</style></head><body>"
            + "\n".join(pages) + "</body></html>")


# --------------------------------------------------------------------------------------------------------------

def find_browser(explicit: str | None) -> str:
    for cand in ((explicit,) if explicit else BROWSERS):
        if cand and (Path(cand).is_file() or shutil.which(cand)):
            return str(Path(cand)) if Path(cand).is_file() else str(shutil.which(cand))
    raise SystemExit("ERROR: no Edge/Chrome found; pass --browser PATH")


def run_browser(browser: str, work: Path, args: list[str]) -> None:
    profile = work / "profile"
    cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
           "--disable-extensions", f"--user-data-dir={profile}", *args]
    subprocess.run(cmd, check=True, timeout=180, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--browser")
    ap.add_argument("--keep", type=Path, help="keep the HTML and figures in this folder")
    a = ap.parse_args()
    browser = find_browser(a.browser)
    claims = check_claims()
    with tempfile.TemporaryDirectory(prefix="luka_layout_test_") as tmp:
        work = Path(a.keep).resolve() if a.keep else Path(tmp)
        work.mkdir(parents=True, exist_ok=True)
        make_cutaway(browser, work, work / "fig2_cutaway.jpg")
        make_micrograph(work / "fig3_micrograph.jpg")
        make_icons(work)
        make_decision_tree(browser, work, work / "fig7_decision.png")
        make_scan_page(browser, work, work / "appendix_scan.jpg")
        html = work / "report.html"
        html.write_text(build_html(claims), encoding="utf-8", newline="\n")
        a.out.parent.mkdir(parents=True, exist_ok=True)
        pdf = work / "report.pdf"
        run_browser(browser, work, [f"--print-to-pdf={pdf}", "--no-pdf-header-footer",
                                    "--virtual-time-budget=10000", html.as_uri()])
        shutil.copyfile(pdf, a.out)
        shutil.rmtree(work / "profile", ignore_errors=True)
    print(f"Wrote {a.out} (median I/O ratio {claims['median_ratio']}, {claims['over']} classrooms over 25%)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
