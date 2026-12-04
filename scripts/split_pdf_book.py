#!/usr/bin/env python3
"""Smart splitting of standard PDF books (Luka-Loop engine, PyMuPDF).

  inspect  --pdf input/<book>.pdf [--plan-out work/split_plan.json] [--probe-pages '26-45'] [--max-chapter-pages 100]
  resolve  --pdf input/<book>.pdf --spec work/toc_chapters.json [--plan-out work/split_plan.json] [--max-chapter-pages 100]
  split    --pdf input/<book>.pdf --spec work/split_plan.json [--out-dir artifacts/file_generation/ttl=63d/intermediate/book-split] [--max-chapter-pages 100] [--clean-dir work]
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

    p_ins = sub.add_parser("inspect")
    p_ins.add_argument("--pdf", required=True)
    p_ins.add_argument("--plan-out", default="")
    p_ins.add_argument("--probe-pages", default="")
    p_ins.add_argument("--max-chapter-pages", default="100")

    p_res = sub.add_parser("resolve")
    p_res.add_argument("--pdf", required=True)
    p_res.add_argument("--spec", required=True)
    p_res.add_argument("--plan-out", default="")
    p_res.add_argument("--max-chapter-pages", default="100")

    p_spl = sub.add_parser("split")
    p_spl.add_argument("--pdf", required=True)
    p_spl.add_argument("--spec", required=True)
    p_spl.add_argument("--out-dir", default="artifacts/file_generation/ttl=63d/intermediate/book-split")
    p_spl.add_argument("--max-chapter-pages", default="100")
    p_spl.add_argument("--clean-dir", default="")

    a = ap.parse_args()
    if a.action == "inspect":
        argv = ["--mode", "inspect-book", f"--max-chapter-pages={a.max_chapter_pages}"]
        if a.probe_pages.strip():
            argv.append(f"--probe-pages={a.probe_pages}")
        if a.plan_out.strip():
            argv.append(f"--plan-out={a.plan_out}")
    elif a.action == "resolve":
        argv = ["--mode", "resolve-split", f"--spec={a.spec}", f"--max-chapter-pages={a.max_chapter_pages}"]
        if a.plan_out.strip():
            argv.append(f"--plan-out={a.plan_out}")
    else:
        argv = [
            "--mode", "split-book", f"--spec={a.spec}", f"--out-dir={a.out_dir}",
            f"--max-chapter-pages={a.max_chapter_pages}",
        ]
        if a.clean_dir.strip():
            argv.append(f"--clean-dir={a.clean_dir}")
    run([*argv, "--", a.pdf])


if __name__ == "__main__":
    main()
