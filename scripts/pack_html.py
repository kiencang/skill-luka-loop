#!/usr/bin/env python3
"""Package work/draft.html into one self-contained HTML (layout-preserving mode, Luka-Loop engine).

Runs Luka-Loop's Auto-QA, embeds images as Base64, injects the MathJax link guard + CSP, numbers the
output `_2`, `_3`... instead of overwriting, then removes `--clean-dir` (only `work`). No PDF export.

  pack_html.py --html work/draft.html --out <out>_layout_vi.html [--jpeg-quality 95] [--max-width 1400] [--clean-dir work]
  pack_html.py --head work/theme_head.html --plan work/chunks/plan.json --out <out>_layout_vi.html [--jpeg-quality 95] [--max-width 1400] [--clean-dir work]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _luka import run  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--html", default="")
    ap.add_argument("--head", default="")
    ap.add_argument("--plan", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--jpeg-quality", default="95")
    ap.add_argument("--max-width", default="1400")
    ap.add_argument("--clean-dir", default="")
    a = ap.parse_args()

    has_html = bool(a.html.strip())
    has_head = bool(a.head.strip())
    has_plan = bool(a.plan.strip())
    if has_html and (has_head or has_plan):
        ap.error("Pass either --html OR (--head and --plan), not both.")
    if has_head != has_plan:
        ap.error("Both --head and --plan are required together when assembling chunked HTML.")
    if not has_html and not has_head:
        ap.error("Provide either --html or both --head and --plan.")

    argv = ["--mode", "embed-images"]
    if has_html:
        argv.append(f"--html={a.html}")
    else:
        argv.extend([f"--head={a.head}", f"--plan={a.plan}"])
    argv.extend([
        f"--out-html={a.out}",
        f"--quality={a.jpeg_quality}",
        f"--max-width={a.max_width}",
    ])
    if a.clean_dir.strip():
        argv.append(f"--clean-dir={a.clean_dir}")
    run(argv)


if __name__ == "__main__":
    main()
