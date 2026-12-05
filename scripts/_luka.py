"""Shared launcher: unpack compressed Luka-Loop bundle once per session and run CLI in-process."""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import io
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True  # the skill folder may be read-only on the server
_SCRIPTS_DIR = Path(__file__).resolve().parent
_LUKA_DIR = _SCRIPTS_DIR / "luka"


def _has_engine() -> bool:
    force_compat = os.environ.get("LUKA_FORCE_COMPAT", "").strip().lower() in ("1", "true", "yes")
    if not force_compat and importlib.util.find_spec("pymupdf") is not None:
        return True
    needed = ("pypdf", "pdfplumber", "PIL")
    return all(importlib.util.find_spec(m) is not None for m in needed) and shutil.which("pdftoppm") is not None


def _resolve_luka_dir() -> Path:
    if (_LUKA_DIR / "extract_assets.py").is_file():
        return _LUKA_DIR
    if str(_SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS_DIR))
    from _luka_bundle import BUNDLE_B64

    zip_bytes = base64.b64decode(BUNDLE_B64)
    digest = hashlib.sha256(zip_bytes).hexdigest()[:16]
    cache_dir = Path(tempfile.gettempdir()) / f"luka_runtime_{digest}"
    marker = cache_dir / ".ready"
    if not marker.is_file():
        tmp_dir = Path(tempfile.gettempdir()) / f"luka_runtime_{digest}_{os.getpid()}"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            zf.extractall(tmp_dir)
        (tmp_dir / ".ready").write_text("ok", encoding="utf-8")
        try:
            os.replace(tmp_dir, cache_dir)
        except OSError:
            if not marker.is_file():
                return tmp_dir
    return cache_dir


def run(argv: list[str]) -> None:
    """Forward `argv` to Luka-Loop's extract_assets.main (exits 1 with `ERROR: ...` on failure)."""
    luka_dir = _resolve_luka_dir()
    if str(luka_dir) not in sys.path:
        sys.path.insert(0, str(luka_dir))
    if not _has_engine():
        print(
            "ERROR: Need either PyMuPDF (`pip install -r scripts/requirements.txt`) "
            "or the fallback stack (pypdf + pdfplumber + Pillow + pdftoppm).",
            file=sys.stderr,
        )
        sys.exit(1)
    from extract_assets import main

    main(argv)
