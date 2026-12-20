"""Build dev/samples/header-footer-consistency-test.pdf: a minimal 36-page English PDF to test running header and
running footer consistency across chunks via work/glossary.md.

Usage: python -B dev/make_header_footer_test_pdf.py [out.pdf]

Design (36 pages -> 2 chunks with default --max-pages 20: 1-18, 19-36; seam at 18/19):
- p1: cover page (no running header or footer)
- Even pages (2, 4, ..., 36): fixed long running header with multiple valid Vietnamese phrasings
- Odd pages (3, 5, ..., 35): chapter running header that changes at Chapter 2 (p22):
  - Chapter 1 (p2-p21): crosses the chunk 1/2 seam (18/19)
  - Chapter 2 (p22-p36): starts inside chunk 2
- All pages 2-36: fixed long running footer ending with "Page N"
- Body text: 1-2 short sentences per page, no figures or tables, so runs stay fast and cheap.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pymupdf

W, H = 595, 842
X0, X1 = 64, 531

EVEN_HEADER = "Practical Field Manual for Resilient Municipal Water Distribution Systems"
CH1_HEADER = "Chapter 1: Long-Term Pipe Condition Assessment and Leakage Control"
CH2_HEADER = "Chapter 2: Emergency Pressure Regulation and Field Valve Maintenance"
FOOTER_PREFIX = "Municipal Water Engineering Advisory Series · Revised Technical Edition — Page"

CH1_LINES = [
    "Routine acoustic inspections locate underground pipe leaks before surface damage appears.",
    "District meters compare night-time inflow against expected household consumption.",
    "Crews log pipe material, soil moisture, and joint wear after every excavation.",
    "Aging cast-iron mains benefit from scheduled flushing to clear mineral deposits.",
    "Accurate valve maps shorten response times when a transmission line loses pressure.",
    "Monthly water-balance sheets help engineers prioritize sections for targeted renewal.",
]
CH2_LINES = [
    "Pressure-reducing valves stabilize downstream zones during sudden pump shutdowns.",
    "Field teams exercise isolation valves twice a year so stems do not seize under load.",
    "Temporary bypass hoses keep clinics and schools supplied during planned main repairs.",
    "Operators verify air-release valves after refilling a drained distribution trunk.",
    "Clear communication between dispatch and repair crews prevents water-hammer surges.",
    "Post-repair pressure logs confirm that service levels meet municipal standards.",
]


def write_block(page: pymupdf.Page, y: float, text: str, size: float = 11.0, bold: bool = False) -> float:
    rect = pymupdf.Rect(X0, y, X1, y + 200)
    fontname = "hebo" if bold else "helv"
    rc = page.insert_textbox(rect, text, fontsize=size, fontname=fontname)
    used = 200 - rc if rc >= 0 else 200
    return y + used + 10


def main(out: str) -> None:
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()

    for n in range(1, 37):
        page = doc.new_page(width=W, height=H)
        if n == 1:
            y = write_block(page, 140, EVEN_HEADER, size=20, bold=True)
            y = write_block(page, y + 6, "Municipal Water Engineering Advisory Series · Revised Technical Edition", size=12)
            write_block(page, y + 18, "Prepared for operational training and long-document consistency testing.", size=10.5)
            continue

        header = EVEN_HEADER if n % 2 == 0 else (CH1_HEADER if n <= 21 else CH2_HEADER)
        footer = f"{FOOTER_PREFIX} {n}"

        page.insert_text((X0, 42), header, fontsize=8.5, fontname="helv", color=(0.35, 0.35, 0.35))
        page.draw_line((X0, 48), (X1, 48), color=(0.78, 0.78, 0.78), width=0.5)
        page.draw_line((X0, 796), (X1, 796), color=(0.78, 0.78, 0.78), width=0.5)
        page.insert_text((X0, 812), footer, fontsize=8.5, fontname="helv", color=(0.35, 0.35, 0.35))

        y = 78.0
        if n == 2:
            y = write_block(page, y, CH1_HEADER, size=14, bold=True)
        elif n == 22:
            y = write_block(page, y, CH2_HEADER, size=14, bold=True)

        pool = CH1_LINES if n <= 21 else CH2_LINES
        line1 = pool[(n - 2) % len(pool)]
        line2 = pool[(n + 1) % len(pool)]
        y = write_block(page, y, f"Section {n - 1}. Field note", size=11.5, bold=True)
        write_block(page, y, f"{line1} {line2}", size=11)

    doc.save(str(out_path), garbage=4, deflate=True)
    print(f"wrote {out_path}: {len(doc)} pages ({out_path.stat().st_size:,} bytes)")
    doc.close()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "dev/samples/header-footer-consistency-test.pdf")
