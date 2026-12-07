"""The fallback Pixmap's premultiplied-alpha bytes must match the reference formula exactly."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "scripts" / "luka"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from PIL import Image  # noqa: E402

import _pymupdf_compat as compat  # noqa: E402


class TestPremultiply(unittest.TestCase):
    def test_every_channel_alpha_pair_matches_the_reference(self) -> None:
        rgba = bytes(v for c in range(256) for a in range(256) for v in (c, 255 - c, (c * 7) % 256, a))
        la = bytes(v for c in range(256) for a in range(256) for v in (c, a))
        for mode, px in (("RGBA", rgba), ("LA", la)):
            img = Image.frombytes(mode, (256, 256), px)
            self.assertEqual(compat._premultiply_rgba(img), compat._premultiply_rgba_py(img), mode)

    def test_random_image_matches_the_reference(self) -> None:
        img = Image.frombytes("RGBA", (97, 61), os.urandom(97 * 61 * 4))
        self.assertEqual(compat._premultiply_rgba(img), compat._premultiply_rgba_py(img))

    def test_falls_back_to_the_loop_when_pillow_rounds_differently(self) -> None:
        img = Image.frombytes("RGBA", (16, 16), os.urandom(16 * 16 * 4))
        with mock.patch.dict(compat._PIL_PREMULTIPLY_OK, {"RGBA": False}), \
                mock.patch.object(Image.Image, "convert", side_effect=AssertionError("Pillow path used")):
            self.assertEqual(compat._premultiply_rgba(img), compat._premultiply_rgba_py(img))

    def test_opaque_modes_are_untouched(self) -> None:
        img = Image.frombytes("RGB", (8, 8), os.urandom(8 * 8 * 3))
        self.assertEqual(compat._premultiply_rgba(img), img.tobytes())


if __name__ == "__main__":
    unittest.main()
