#!/usr/bin/env python3
"""Pure-image figure label localization (Tesseract OCR + OpenCV + Pillow + optional PyCairo; no PyMuPDF).

  check
  ocr    --img <in.png> --out <work/fig_ocr.json> [--rotate 0|90|180|270] [--lang eng] [--psm N] [--min-conf 30]
  apply  --img <in.png> --spec <work/fig_spec.json> --out <work/assets/fig_vi.png>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _luka  # noqa: E402,F401  (in the skill zip, scripts/luka/ ships bundled inside _luka.py)

_LUKA_DIR = str(Path(__file__).resolve().parent / "luka")
if _LUKA_DIR not in sys.path:
    sys.path.insert(0, _LUKA_DIR)

from figure_translator import apply_figure_spec, check_dependencies, ocr_figure  # noqa: E402


def _configure_utf8_stdio() -> None:
    """Ensure stdout/stderr emit UTF-8 on Windows even when piped under cp1252."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    _configure_utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="action", required=True)

    sub.add_parser("check", help="Check availability of Tesseract OCR, OpenCV, Pillow, PyCairo, and Vietnamese fonts")

    p_ocr = sub.add_parser("ocr", help="Find and read the text labels of a figure image (Tesseract, two stages) and emit JSON boxes")
    p_ocr.add_argument("--img", required=True)
    p_ocr.add_argument("--out", required=True)
    p_ocr.add_argument("--rotate", type=int, default=0, choices=[0, 90, 180, 270])
    p_ocr.add_argument("--lang", default="eng")
    p_ocr.add_argument("--psm", type=int, default=None, help="Tesseract page-segmentation mode of the whole-image passes (default: 3 and 11)")
    p_ocr.add_argument("--min-conf", type=float, default=30.0)

    p_apply = sub.add_parser("apply", help="Erase English text and render Vietnamese labels from a JSON spec")
    p_apply.add_argument("--img", required=True)
    p_apply.add_argument("--spec", required=True)
    p_apply.add_argument("--out", required=True)

    args = ap.parse_args()
    try:
        if args.action == "check":
            status = check_dependencies()
            print(json.dumps(status, ensure_ascii=False, indent=2))
            if not status["ok"]:
                sys.exit(1)
        elif args.action == "ocr":
            ocr_figure(
                Path(args.img),
                Path(args.out),
                rotate=args.rotate,
                lang=args.lang,
                psm=args.psm,
                min_conf=args.min_conf,
            )
        else:
            apply_figure_spec(Path(args.img), Path(args.spec), Path(args.out))
    except (ValueError, FileNotFoundError, RuntimeError, TimeoutError, PermissionError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
