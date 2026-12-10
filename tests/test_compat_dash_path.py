"""Fallback engine: a PDF whose name looks like a command-line option reaches pdftoppm/pdfimages as an absolute path."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "scripts" / "luka"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

FIXTURE = REPO_ROOT / "tests" / "fixtures" / "synthetic_scanned_memo.pdf"
HAS_COMPAT_LIBS = all(importlib.util.find_spec(m) is not None for m in ("pypdf", "pdfplumber", "PIL"))


@unittest.skipUnless(HAS_COMPAT_LIBS, "fallback libraries are needed")
class TestOptionLikePdfName(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        shutil.copyfile(FIXTURE, Path(self._tmp.name) / "-mono")
        old_cwd = os.getcwd()
        os.chdir(self._tmp.name)
        self.addCleanup(os.chdir, old_cwd)

    def test_relative_option_like_name_is_made_absolute(self) -> None:
        import _pymupdf_compat as compat

        doc = compat.Document("-mono")
        self.assertTrue(doc._path.is_absolute())
        self.assertEqual(doc._path, (Path(self._tmp.name) / "-mono").resolve())

    def test_external_tools_get_the_absolute_path(self) -> None:
        import _pymupdf_compat as compat

        calls: list[list[str]] = []

        def fake_run(args, **kwargs):
            calls.append(list(args))
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

        doc = compat.Document("-mono")
        with mock.patch.object(compat.subprocess, "run", side_effect=fake_run):
            doc._pdfimages_page("pdfimages", 1)
        self.assertTrue(calls)
        self.assertNotIn("-mono", calls[0])
        self.assertIn(str(doc._path), calls[0])

    @unittest.skipUnless(shutil.which("pdftoppm"), "pdftoppm is needed")
    def test_render_page_of_option_like_name(self) -> None:
        import _pymupdf_compat as compat

        with compat.Document("-mono") as doc:
            pix = doc[0].get_pixmap(dpi=72)
        self.assertGreater(pix.width, 0)


if __name__ == "__main__":
    unittest.main()
