#!/usr/bin/env python3
"""Figure extraction, page rendering, fallback cropping and long-document chunk helpers (Luka-Loop engine).

  extract      --pdf <in.pdf> [--out-dir work/assets] [--dpi 180] [--max-meta-bytes 16384] [--max-meta-words 20]
  render       --pdf <in.pdf> [--out-dir work/pages] [--pages '1-8'] [--scale 2.5]
  crop         --spec work/crop_spec.json [--out-dir work/assets]
  plan-chunks  [--manifest work/assets/manifest.json] [--out-dir work/chunks] [--max-pages 20] [--pdf <input.pdf>]
  check-chunks [--plan work/chunks/plan.json] [--glossary work/glossary.md]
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
    sub = ap.add_subparsers(dest="action", required=True)

    p_ext = sub.add_parser("extract", help="Extract figures and write manifest.json")
    p_ext.add_argument("--pdf", required=True)
    p_ext.add_argument("--out-dir", default="work/assets")
    p_ext.add_argument("--dpi", default="180")
    p_ext.add_argument("--max-meta-bytes", default="16384")
    p_ext.add_argument("--max-meta-words", default="20")

    p_ren = sub.add_parser("render", help="Render PDF pages to work/pages/page_<p>.png")
    p_ren.add_argument("--pdf", required=True)
    p_ren.add_argument("--out-dir", default="work/pages")
    p_ren.add_argument("--pages", default="")
    p_ren.add_argument("--scale", default="2.5")

    p_crop = sub.add_parser("crop", help="Crop regions of rendered pages from a JSON spec")
    p_crop.add_argument("--spec", required=True)
    p_crop.add_argument("--out-dir", default="work/assets")

    p_plan = sub.add_parser("plan-chunks", help="Split manifest.json into balanced page chunks for subagents")
    p_plan.add_argument("--manifest", default="work/assets/manifest.json")
    p_plan.add_argument("--out-dir", default="work/chunks")
    p_plan.add_argument("--max-pages", default="20")
    p_plan.add_argument("--pdf", default="")

    p_check = sub.add_parser("check-chunks", help="Verify Phase 2 chunk Markdown files cover pages 1..N")
    p_check.add_argument("--plan", default="work/chunks/plan.json")
    p_check.add_argument("--glossary", default="work/glossary.md")

    a = ap.parse_args()
    if a.action == "extract":
        run([
            "--mode", "extract",
            f"--out-dir={a.out_dir}", f"--dpi={a.dpi}",
            f"--max-meta-bytes={a.max_meta_bytes}", f"--max-meta-words={a.max_meta_words}",
            "--meta", "--stdout-meta", "--print-resolved",
            "--", a.pdf,
        ])
    elif a.action == "render":
        argv = ["--mode", "render-pages", f"--out-dir={a.out_dir}", f"--scale={a.scale}"]
        if a.pages.strip():
            argv.append(f"--pages={a.pages}")
        run([*argv, "--", a.pdf])
    elif a.action == "crop":
        run(["--mode", "crop-json", f"--spec={a.spec}", f"--out-dir={a.out_dir}"])
    elif a.action == "plan-chunks":
        argv = ["--mode", "plan-chunks", f"--manifest={a.manifest}", f"--out-dir={a.out_dir}", f"--max-pages={a.max_pages}"]
        if a.pdf.strip():
            argv.append(f"--pdf={a.pdf}")
        run(argv)
    else:
        run(["--mode", "check-chunks", f"--plan={a.plan}", f"--glossary={a.glossary}"])


if __name__ == "__main__":
    main()
