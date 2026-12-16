"""Fallback decoding of raw PDF image samples: bit depths, Decode arrays, CMYK, tint, DeviceN, palettes.

`_raw_pdf_image` turns the unfiltered samples of an image XObject into a picture when Pillow cannot open the stream.
A wrong layout guess turns a figure into noise, so every colour space and bit depth it accepts is pinned here with
hand-computed pixels.
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "scripts" / "luka"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

HAS_COMPAT_LIBS = all(importlib.util.find_spec(m) is not None for m in ("pypdf", "pdfplumber", "PIL"))


def _pixels(img, mode: str) -> list:
    img = img.convert(mode)
    return [img.getpixel((x, y)) for y in range(img.height) for x in range(img.width)]


@unittest.skipUnless(HAS_COMPAT_LIBS, "fallback libraries are needed")
class TestRawImageSamples(unittest.TestCase):
    def setUp(self) -> None:
        import _pymupdf_compat as compat

        self.decode = compat._raw_pdf_image

    def test_image_mask_is_one_bit_gray(self) -> None:
        # /ImageMask without /BitsPerComponent: 1 bit per sample, 1 = unpainted (white), 0 = painted (black).
        img = self.decode({"/ImageMask": True}, bytes([0b10100000]), 3, 1)
        self.assertEqual(_pixels(img, "L"), [255, 0, 255])

    def test_sixteen_bit_gray_keeps_the_high_byte(self) -> None:
        img = self.decode({"/BitsPerComponent": 16, "/ColorSpace": "/DeviceGray"}, bytes([0x12, 0x34, 0xAB, 0xCD]), 2, 1)
        self.assertEqual(_pixels(img, "L"), [0x12, 0xAB])

    def test_four_bit_gray_is_scaled_to_full_range(self) -> None:
        img = self.decode({"/BitsPerComponent": 4, "/ColorSpace": "/DeviceGray"}, bytes([0x0F, 0x80]), 4, 1)
        self.assertEqual(_pixels(img, "L"), [0, 255, 136, 0])

    def test_decode_array_one_to_zero_inverts_gray(self) -> None:
        obj = {"/BitsPerComponent": 2, "/ColorSpace": "/DeviceGray", "/Decode": [1, 0]}
        img = self.decode(obj, bytes([0b00011011]), 4, 1)
        self.assertEqual(_pixels(img, "L"), [255, 170, 85, 0])

    def test_malformed_decode_array_is_ignored(self) -> None:
        obj = {"/BitsPerComponent": 8, "/ColorSpace": "/DeviceGray", "/Decode": ["x"]}
        self.assertEqual(_pixels(self.decode(obj, bytes([10, 200]), 2, 1), "L"), [10, 200])

    def test_separation_tint_draws_full_ink_dark(self) -> None:
        from pypdf.generic import ArrayObject, NameObject

        cs = ArrayObject([NameObject("/Separation"), NameObject("/Spot"), NameObject("/DeviceGray"), NameObject("/F")])
        img = self.decode({"/BitsPerComponent": 8, "/ColorSpace": cs}, bytes([255, 0]), 2, 1)
        self.assertEqual(_pixels(img, "L"), [0, 255])

    def test_cmyk_samples_become_rgb(self) -> None:
        raw = bytes([0, 0, 0, 0, 0, 0, 0, 255, 255, 0, 0, 0])
        img = self.decode({"/BitsPerComponent": 8, "/ColorSpace": "/DeviceCMYK"}, raw, 3, 1)
        self.assertEqual(_pixels(img, "RGB"), [(255, 255, 255), (0, 0, 0), (0, 255, 255)])

    def test_devicen_uses_the_darkness_of_its_first_ink(self) -> None:
        from pypdf.generic import ArrayObject, NameObject

        inks = ArrayObject([NameObject("/Cyan"), NameObject("/Spot")])
        cs = ArrayObject([NameObject("/DeviceN"), inks, NameObject("/DeviceCMYK"), NameObject("/F")])
        img = self.decode({"/BitsPerComponent": 8, "/ColorSpace": cs}, bytes([200, 0, 0, 50]), 2, 1)
        self.assertEqual(_pixels(img, "L"), [55, 255])

    def test_devicen_without_inks_is_refused(self) -> None:
        from pypdf.generic import ArrayObject, NameObject

        cs = ArrayObject([NameObject("/DeviceN"), ArrayObject([]), NameObject("/DeviceCMYK"), NameObject("/F")])
        with self.assertRaisesRegex(ValueError, "component count"):
            self.decode({"/BitsPerComponent": 8, "/ColorSpace": cs}, bytes([1, 2]), 2, 1)

    def test_low_bit_depth_colour_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "4-bit rgb"):
            self.decode({"/BitsPerComponent": 4, "/ColorSpace": "/DeviceRGB"}, bytes(3), 2, 1)

    def test_indexed_over_gray_with_a_short_table(self) -> None:
        from pypdf.generic import ArrayObject, ByteStringObject, NameObject, NumberObject

        # hival 2 but the table holds only two entries: the missing third colour is black.
        cs = ArrayObject([NameObject("/Indexed"), NameObject("/DeviceGray"), NumberObject(2), ByteStringObject(b"\x40\xff")])
        img = self.decode({"/BitsPerComponent": 8, "/ColorSpace": cs}, bytes([0, 1, 2]), 3, 1)
        self.assertEqual(_pixels(img, "RGB"), [(64, 64, 64), (255, 255, 255), (0, 0, 0)])

    def test_indexed_over_cmyk(self) -> None:
        from pypdf.generic import ArrayObject, ByteStringObject, NameObject, NumberObject

        table = bytes([0, 0, 0, 0, 0, 0, 0, 255])  # white, black
        cs = ArrayObject([NameObject("/Indexed"), NameObject("/DeviceCMYK"), NumberObject(1), ByteStringObject(table)])
        img = self.decode({"/BitsPerComponent": 8, "/ColorSpace": cs}, bytes([1, 0]), 2, 1)
        self.assertEqual(_pixels(img, "RGB"), [(0, 0, 0), (255, 255, 255)])


if __name__ == "__main__":
    unittest.main()
