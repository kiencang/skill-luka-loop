"""Shared launcher: run Luka-Loop CLI from scripts/luka/ in-process (PyMuPDF or built-in fallback stack)."""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # the skill folder may be read-only on the server
_LUKA_DIR = Path(__file__).resolve().parent / "luka"


def _has_engine() -> bool:
    force_compat = os.environ.get("LUKA_FORCE_COMPAT", "").strip().lower() in ("1", "true", "yes")
    if not force_compat and importlib.util.find_spec("pymupdf") is not None:
        return True
    needed = ("pypdf", "pdfplumber", "PIL")
    return all(importlib.util.find_spec(m) is not None for m in needed) and shutil.which("pdftoppm") is not None


def run(argv: list[str]) -> None:
    """Forward `argv` to Luka-Loop's extract_assets.main (exits 1 with `ERROR: ...` on failure)."""
    if str(_LUKA_DIR) not in sys.path:
        sys.path.insert(0, str(_LUKA_DIR))
    if not _has_engine():
        print(
            "ERROR: Need either PyMuPDF (`pip install -r scripts/requirements.txt`) "
            "or the fallback stack (pypdf + pdfplumber + Pillow + pdftoppm).",
            file=sys.stderr,
        )
        sys.exit(1)
    from extract_assets import main

    main(argv)
