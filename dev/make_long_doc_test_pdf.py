"""Build dev/samples/long-doc-flow-test.pdf: a made-up 50-page English handbook for the long-document flow.

Usage: python -B dev/make_long_doc_test_pdf.py [out.pdf]

Planted cases (50 pages -> chunks 1-17, 18-34, 35-50):
- p10 -> p11: sentence runs across pages inside chunk 1
- p17 -> p18: sentence runs across the chunk 1/2 boundary
- p34 -> p35: table runs across the chunk 2/3 boundary (rows continue, no repeated header)
- p5, p22, p40: raster figures with English labels and captions
- p12: vector flow diagram (Group A)
- p27: scanned page (full-page image, no text layer)
- p8: footnote; p30: formula
"""

from __future__ import annotations

import io
import sys

import pymupdf
from PIL import Image, ImageDraw, ImageFont

W, H = 595, 842
X0, X1 = 64, 531
HEADER = "Water Filtration Field Guide"

TOPICS = [
    ("Introduction", "Small communities often depend on simple filters to make river water safe to drink."),
    ("Source water", "The quality of the source water decides how much treatment a filter must provide."),
    ("Sand filters", "A slow sand filter removes particles as water passes through a deep bed of fine sand."),
    ("Biological layer", "Over a few weeks a thin biological layer forms on top of the sand and traps pathogens."),
    ("Gravel support", "Graded gravel below the sand keeps the fine grains from washing into the outlet pipe."),
    ("Flow rate", "Operators keep the flow rate low, because fast flow pushes dirt deeper into the bed."),
    ("Membranes", "Membrane units can replace sand where space is limited, but they need careful cleaning."),
    ("Pressure", "A pressure gauge on each side of the membrane tells the operator when cleaning is due."),
    ("Maintenance", "Most failures come from skipped maintenance rather than from faults in the design."),
    ("Testing", "Simple field tests for turbidity and chlorine give a quick picture of filter performance."),
]
FILLER = [
    "Each step in the process should be written down so that new staff can repeat it without guesswork.",
    "Records kept over a full year show seasonal patterns that a single visit would miss.",
    "Spare parts should be stored close to the site, since a missing valve can stop the whole system.",
    "Training sessions work best when operators handle the equipment themselves rather than watch.",
    "Local materials keep costs down, but every batch of sand must be washed before it is used.",
    "Community meetings help explain why the filter must sometimes be taken out of service.",
]


def font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for name in ("arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def figure_png(labels: list[tuple[str, tuple[int, int]]], title: str) -> bytes:
    img = Image.new("RGB", (900, 520), (246, 248, 250))
    d = ImageDraw.Draw(img)
    d.rectangle([40, 40, 860, 480], outline=(40, 70, 110), width=4)
    d.rectangle([300, 140, 600, 400], fill=(200, 215, 230), outline=(40, 70, 110), width=3)
    for y in range(160, 400, 30):
        d.line([310, y, 590, y], fill=(150, 170, 190), width=2)
    f = font(30)
    for text, (x, y) in labels:
        d.text((x, y), text, fill=(20, 30, 40), font=f)
    d.text((60, 52), title, fill=(90, 40, 40), font=font(26))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def page_text(n: int) -> list[str]:
    title, lead = TOPICS[(n - 1) % len(TOPICS)]
    paras = [f"{n}. {title}" if n % 3 == 1 else "", lead]
    paras.append(" ".join(FILLER[(n + k) % len(FILLER)] for k in range(2)))
    return [p for p in paras if p]


def write_block(page: pymupdf.Page, y: float, text: str, size: float = 11, bold: bool = False) -> float:
    rect = pymupdf.Rect(X0, y, X1, y + 400)
    fontname = "hebo" if bold else "helv"
    rc = page.insert_textbox(rect, text, fontsize=size, fontname=fontname)
    used = 400 - rc if rc >= 0 else 400
    return y + used + 8


def main(out: str) -> None:
    doc = pymupdf.open()
    for n in range(1, 51):
        page = doc.new_page(width=W, height=H)
        page.insert_text((X0, 40), HEADER, fontsize=9, fontname="helv", color=(0.4, 0.4, 0.4))
        page.insert_text((W / 2 - 6, 812), str(n), fontsize=9, fontname="helv", color=(0.4, 0.4, 0.4))
        y = 70.0
        if n == 1:
            y = write_block(page, 120, "Water Filtration Field Guide", size=24, bold=True)
            y = write_block(page, y, "A practical handbook for operators of small community systems", size=14)
            y = write_block(page, y + 20, "Prepared for training courses. Second edition.", size=11)
            continue
        if n == 27:  # scanned page: an image of text, no text layer
            img = Image.new("L", (1240, 1754), 238)
            d = ImageDraw.Draw(img)
            f = font(34)
            lines = ["27. Field notes from site visits", "",
                     "Operators at three sites reported that the outlet valve",
                     "was left half open after cleaning. This lowered the head",
                     "of water above the sand and reduced the treated volume.",
                     "", "Recommendation: mark the correct valve position with",
                     "paint and check it at every visit."]
            for i, ln in enumerate(lines):
                d.text((120, 160 + i * 60), ln, fill=30, font=f)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            page.insert_image(page.rect, stream=buf.getvalue())
            continue
        if n == 11:
            y = write_block(page, y, "deeper scraping would destroy the biological layer that does most of the cleaning.")
        if n == 18:
            y = write_block(page, y, "steadily as particles build up on its surface, which is why operators plan backwashing in advance.")
        for para in page_text(n):
            y = write_block(page, y, para, bold=para[:3].rstrip(".").isdigit())
        if n == 5:
            png = figure_png([("Inlet", (90, 200)), ("Sand layer", (620, 200)), ("Gravel", (620, 330)),
                              ("Outlet", (90, 400))], "Slow sand filter")
            page.insert_image(pymupdf.Rect(X0, y, X1, y + 270), stream=png)
            y = write_block(page, y + 280, "Figure 1. Cross-section of a slow sand filter showing the main layers.", size=10)
        if n == 22:
            png = figure_png([("Pump", (90, 200)), ("Pressure gauge", (620, 200)), ("Valve", (90, 400))],
                             "Membrane skid")
            page.insert_image(pymupdf.Rect(X0, y, X1, y + 270), stream=png)
            y = write_block(page, y + 280, "Figure 2. Layout of a small membrane unit with its gauges.", size=10)
        if n == 40:
            png = figure_png([("Before", (90, 200)), ("After", (620, 200)), ("Turbidity (NTU)", (90, 400))],
                             "Turbidity test")
            page.insert_image(pymupdf.Rect(X0, y, X1, y + 270), stream=png)
            y = write_block(page, y + 280, "Figure 3. Turbidity of raw and filtered water at one site.", size=10)
        if n == 12:  # vector flow diagram (Group A)
            boxes = ["Intake", "Screen", "Sand filter", "Storage tank"]
            bx = X0
            for i, label in enumerate(boxes):
                r = pymupdf.Rect(bx, y + 10, bx + 95, y + 60)
                page.draw_rect(r, color=(0.1, 0.3, 0.5), fill=(0.85, 0.9, 0.95), width=1.2)
                page.insert_textbox(r + (4, 16, -4, 0), label, fontsize=10, fontname="helv", align=1)
                if i < len(boxes) - 1:
                    page.draw_line((bx + 95, y + 35), (bx + 122, y + 35), color=(0.1, 0.3, 0.5), width=1.5)
                bx += 122
            y = write_block(page, y + 75, "Figure 4. The four stages of a gravity-fed treatment line.", size=10)
        if n == 8:
            write_block(page, 760, "1 Turbidity is measured in nephelometric turbidity units (NTU).", size=8)
            y = write_block(page, y, "Clear water usually reads below one NTU on a hand-held meter.1")
        if n == 30:
            y = write_block(page, y, "The flow through the bed follows Q = A x v, where A is the bed area and v the filtration velocity.")
        if n == 10:
            write_block(page, 700, "When the sand is scraped, operators remove only the top two centimetres, because")
        if n == 17:
            write_block(page, 700, "If the cleaning schedule slips, the pressure drop across the membrane increases")
        if n in (34, 35):
            rows = ([("Site A", "12.0", "0.8"), ("Site B", "9.5", "0.6"), ("Site C", "15.2", "1.1"), ("Site D", "7.8", "0.4")]
                    if n == 34 else
                    [("Site E", "11.1", "0.7"), ("Site F", "13.4", "0.9"), ("Site G", "8.2", "0.5"), ("Site H", "10.6", "0.6")])
            ty = 560 if n == 34 else y
            if n == 34:
                page.insert_text((X0, ty - 12), "Table 3. Field test results before and after filtration", fontsize=10, fontname="hebo")
                hdr = ("Site", "Raw turbidity (NTU)", "Filtered turbidity (NTU)")
                for j, h in enumerate(hdr):
                    page.insert_text((X0 + j * 160, ty + 8), h, fontsize=10, fontname="hebo")
                ty += 20
            for i, row in enumerate(rows):
                for j, cell in enumerate(row):
                    page.insert_text((X0 + j * 160, ty + 8 + i * 20), cell, fontsize=10, fontname="helv")
                page.draw_line((X0, ty + 13 + i * 20), (X1, ty + 13 + i * 20), color=(0.6, 0.6, 0.6), width=0.5)
            if n == 35:
                page.insert_text((X0, ty + 100), "Table 3 (continued). All sites met the target of 1 NTU except Site C.", fontsize=9, fontname="helv")
    doc.save(out, garbage=4, deflate=True)
    print(f"wrote {out}: {len(doc)} pages")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "dev/samples/long-doc-flow-test.pdf")
