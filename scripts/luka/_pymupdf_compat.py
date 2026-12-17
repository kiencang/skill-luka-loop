"""Pure-Python PyMuPDF compatibility layer using pypdf + pdfplumber + pdftoppm + Pillow.

Activated automatically by `image_ops.ensure_pymupdf()` when `pymupdf` is not installed
(e.g. offline/free environments where `pip install pymupdf` is unavailable).
"""

from __future__ import annotations
import re

import io
import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image

# Constants matching PyMuPDF flags
TEXTFLAGS_DICT = 0
TEXT_PRESERVE_IMAGES = 1


class _Colorspace:
    def __init__(self, name: str, n: int) -> None:
        self.name = name
        self.n = n

    def __repr__(self) -> str:
        return f"Colorspace({self.name})"


csRGB = _Colorspace("DeviceRGB", 3)
csGRAY = _Colorspace("DeviceGray", 1)


class Point:
    __slots__ = ("x", "y")

    def __init__(self, x: Any = 0.0, y: float | None = None) -> None:
        if y is None and isinstance(x, Point):
            self.x, self.y = x.x, x.y
        elif y is None and isinstance(x, (tuple, list)) and len(x) >= 2:
            self.x, self.y = float(x[0]), float(x[1])
        else:
            self.x = float(x)
            self.y = float(0.0 if y is None else y)

    def __iter__(self):
        yield self.x
        yield self.y

    def __getitem__(self, idx: int) -> float:
        return (self.x, self.y)[idx]

    def __len__(self) -> int:
        return 2

    def __add__(self, other: Any) -> Point:
        if isinstance(other, Point):
            return Point(self.x + other.x, self.y + other.y)
        if isinstance(other, (tuple, list)) and len(other) >= 2:
            return Point(self.x + other[0], self.y + other[1])
        return NotImplemented

    def __sub__(self, other: Any) -> Point:
        if isinstance(other, Point):
            return Point(self.x - other.x, self.y - other.y)
        if isinstance(other, (tuple, list)) and len(other) >= 2:
            return Point(self.x - other[0], self.y - other[1])
        return NotImplemented

    def __truediv__(self, other: Any) -> Point:
        if isinstance(other, (int, float)):
            return Point(self.x / other, self.y / other)
        return NotImplemented

    def __rmul__(self, other: Any) -> Point:
        if isinstance(other, (int, float)):
            return Point(self.x * other, self.y * other)
        return NotImplemented

    def __abs__(self) -> float:
        return math.hypot(self.x, self.y)

    def distance_to(self, other: Any) -> float:
        p = other if isinstance(other, Point) else Point(other)
        return math.hypot(self.x - p.x, self.y - p.y)

    def __mul__(self, m: Any) -> Point:
        if isinstance(m, Matrix):
            return Point(self.x * m.a + self.y * m.c + m.e, self.x * m.b + self.y * m.d + m.f)
        if isinstance(m, (int, float)):
            return Point(self.x * m, self.y * m)
        return NotImplemented

    def __repr__(self) -> str:
        return f"Point({self.x}, {self.y})"


class Matrix:
    __slots__ = ("a", "b", "c", "d", "e", "f")

    def __init__(self, a: Any = 1.0, b: Any = 0.0, c: Any = 0.0, d: Any = 1.0, e: Any = 0.0, f: Any = 0.0) -> None:
        if isinstance(a, Matrix):
            self.a, self.b, self.c, self.d, self.e, self.f = a.a, a.b, a.c, a.d, a.e, a.f
        elif isinstance(a, (tuple, list)) and len(a) == 6:
            self.a, self.b, self.c, self.d, self.e, self.f = (float(v) for v in a)
        elif b != 0.0 and c == 0.0 and d == 1.0 and e == 0.0 and f == 0.0 and isinstance(a, (int, float)) and isinstance(b, (int, float)):
            self.a, self.b, self.c, self.d, self.e, self.f = float(a), 0.0, 0.0, float(b), 0.0, 0.0
        else:
            self.a, self.b, self.c, self.d, self.e, self.f = float(a), float(b), float(c), float(d), float(e), float(f)

    def __iter__(self):
        yield from (self.a, self.b, self.c, self.d, self.e, self.f)

    def __repr__(self) -> str:
        return f"Matrix({self.a}, {self.b}, {self.c}, {self.d}, {self.e}, {self.f})"


Identity = Matrix(1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


class Rect:
    __slots__ = ("x0", "y0", "x1", "y1")

    def __init__(self, x0: Any = 0.0, y0: Any = None, x1: Any = None, y1: Any = None) -> None:
        if y0 is None:
            if isinstance(x0, Rect):
                self.x0, self.y0, self.x1, self.y1 = x0.x0, x0.y0, x0.x1, x0.y1
            elif isinstance(x0, (tuple, list)) and len(x0) >= 4:
                self.x0, self.y0, self.x1, self.y1 = float(x0[0]), float(x0[1]), float(x0[2]), float(x0[3])
            else:
                self.x0 = self.y0 = self.x1 = self.y1 = 0.0
        else:
            self.x0 = float(x0)
            self.y0 = float(y0)
            self.x1 = float(0.0 if x1 is None else x1)
            self.y1 = float(0.0 if y1 is None else y1)

    @property
    def width(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(0.0, self.y1 - self.y0)

    @property
    def is_empty(self) -> bool:
        return self.x1 <= self.x0 or self.y1 <= self.y0

    @property
    def is_infinite(self) -> bool:
        return False

    @property
    def tl(self) -> Point:
        return Point(self.x0, self.y0)

    @property
    def tr(self) -> Point:
        return Point(self.x1, self.y0)

    @property
    def bl(self) -> Point:
        return Point(self.x0, self.y1)

    @property
    def br(self) -> Point:
        return Point(self.x1, self.y1)

    @property
    def irect(self) -> IRect:
        return IRect(self.x0, self.y0, self.x1, self.y1)

    def get_area(self) -> float:
        if self.is_empty:
            return 0.0
        return (self.x1 - self.x0) * (self.y1 - self.y0)

    def intersects(self, other: Rect) -> bool:
        if self.is_empty or other.is_empty:
            return False
        return self.x0 < other.x1 and other.x0 < self.x1 and self.y0 < other.y1 and other.y0 < self.y1

    def contains(self, item: Any) -> bool:
        if self.is_empty:
            return False
        if isinstance(item, Point):
            return self.x0 <= item.x <= self.x1 and self.y0 <= item.y <= self.y1
        if isinstance(item, Rect):
            if item.x1 < item.x0 or item.y1 < item.y0:
                return False
            return self.x0 <= item.x0 and self.y0 <= item.y0 and self.x1 >= item.x1 and self.y1 >= item.y1
        if isinstance(item, (tuple, list)):
            if len(item) == 2:
                return self.contains(Point(item))
            if len(item) == 4:
                return self.contains(Rect(item))
        return False

    def include_rect(self, other: Rect) -> Rect:
        if other.is_empty:
            return self
        if self.is_empty:
            self.x0, self.y0, self.x1, self.y1 = other.x0, other.y0, other.x1, other.y1
        else:
            self.x0 = min(self.x0, other.x0)
            self.y0 = min(self.y0, other.y0)
            self.x1 = max(self.x1, other.x1)
            self.y1 = max(self.y1, other.y1)
        return self

    def __and__(self, other: Rect) -> Rect:
        if self.is_empty or other.is_empty:
            return Rect(0, 0, 0, 0)
        x0 = max(self.x0, other.x0)
        y0 = max(self.y0, other.y0)
        x1 = min(self.x1, other.x1)
        y1 = min(self.y1, other.y1)
        if x1 <= x0 or y1 <= y0:
            return Rect(0, 0, 0, 0)
        return Rect(x0, y0, x1, y1)

    def __or__(self, other: Rect) -> Rect:
        if self.is_empty:
            return Rect(other)
        if other.is_empty:
            return Rect(self)
        return Rect(
            min(self.x0, other.x0),
            min(self.y0, other.y0),
            max(self.x1, other.x1),
            max(self.y1, other.y1),
        )

    def __add__(self, other: Any) -> Rect:
        if isinstance(other, (int, float)):
            return Rect(self.x0 + other, self.y0 + other, self.x1 + other, self.y1 + other)
        if isinstance(other, (tuple, list, Rect)) and len(other) == 4:
            return Rect(self.x0 + other[0], self.y0 + other[1], self.x1 + other[2], self.y1 + other[3])
        return NotImplemented

    def __sub__(self, other: Any) -> Rect:
        if isinstance(other, (int, float)):
            return Rect(self.x0 - other, self.y0 - other, self.x1 - other, self.y1 - other)
        if isinstance(other, (tuple, list, Rect)) and len(other) == 4:
            return Rect(self.x0 - other[0], self.y0 - other[1], self.x1 - other[2], self.y1 - other[3])
        return NotImplemented

    def __truediv__(self, other: Any) -> Rect:
        if isinstance(other, (int, float)):
            return Rect(self.x0 / other, self.y0 / other, self.x1 / other, self.y1 / other)
        return NotImplemented

    def __mul__(self, m: Any) -> Rect:
        if isinstance(m, Matrix):
            pts = [
                Point(self.x0, self.y0) * m,
                Point(self.x1, self.y0) * m,
                Point(self.x0, self.y1) * m,
                Point(self.x1, self.y1) * m,
            ]
            return Rect(
                min(p.x for p in pts),
                min(p.y for p in pts),
                max(p.x for p in pts),
                max(p.y for p in pts),
            )
        if isinstance(m, (int, float)):
            return Rect(self.x0 * m, self.y0 * m, self.x1 * m, self.y1 * m)
        return NotImplemented

    def __iter__(self):
        yield from (self.x0, self.y0, self.x1, self.y1)

    def __getitem__(self, idx: int) -> float:
        return (self.x0, self.y0, self.x1, self.y1)[idx]

    def __len__(self) -> int:
        return 4

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Rect):
            return False
        return (self.x0, self.y0, self.x1, self.y1) == (other.x0, other.y0, other.x1, other.y1)

    def __repr__(self) -> str:
        return f"Rect({self.x0}, {self.y0}, {self.x1}, {self.y1})"


class IRect(Rect):
    def __init__(self, x0: Any = 0, y0: Any = None, x1: Any = None, y1: Any = None) -> None:
        super().__init__(x0, y0, x1, y1)
        self.x0 = int(math.floor(self.x0))
        self.y0 = int(math.floor(self.y0))
        self.x1 = int(math.ceil(self.x1))
        self.y1 = int(math.ceil(self.y1))

    @property
    def width(self) -> int:
        return max(0, int(self.x1 - self.x0))

    @property
    def height(self) -> int:
        return max(0, int(self.y1 - self.y0))


def _pil_to_mode(img: Image.Image) -> Image.Image:
    if img.mode in ("L", "LA", "RGB", "RGBA"):
        return img
    if img.mode in ("P", "PA") and ("transparency" in img.info or img.mode == "PA"):
        return img.convert("RGBA")
    return img.convert("RGB")


def _pdf_colorspace(cs: Any) -> tuple[str, int, Any]:
    """(kind, components, palette) of a pypdf colour space; kind is gray, rgb, cmyk, indexed, tint or devicen."""
    cs = cs.get_object() if hasattr(cs, "get_object") else cs
    if isinstance(cs, list) and cs:
        head = str(cs[0])
        if head == "/ICCBased":
            n = int(cs[1].get_object().get("/N", 3))
            return ({1: "gray", 4: "cmyk"}.get(n, "rgb"), n, None)
        if head in ("/Indexed", "/I"):
            base = _pdf_colorspace(cs[1])
            lut = cs[3].get_object() if hasattr(cs[3], "get_object") else cs[3]
            if hasattr(lut, "get_data"):
                table = lut.get_data()
            elif isinstance(lut, bytes):
                table = bytes(lut)
            else:
                table = getattr(lut, "original_bytes", None) or str(lut).encode("latin-1")
            return ("indexed", 1, (base, int(cs[2]), table))
        if head in ("/CalGray",):
            return ("gray", 1, None)
        if head in ("/CalRGB", "/Lab"):
            return ("rgb", 3, None)
        if head == "/Separation":
            return ("tint", 1, None)
        if head == "/DeviceN":
            n = len(cs[1].get_object() if hasattr(cs[1], "get_object") else cs[1])
            return ("cmyk", 4, None) if n == 4 else ("devicen", n, None)
        return _pdf_colorspace(cs[0])
    name = str(cs)
    if name in ("/DeviceGray", "/G", "/CalGray"):
        return ("gray", 1, None)
    if name in ("/DeviceCMYK", "/CMYK"):
        return ("cmyk", 4, None)
    return ("rgb", 3, None)


def _raw_pdf_image(obj: Any, raw: bytes, w: int, h: int) -> Image.Image:
    """Decode the unfiltered samples of a PDF image XObject (any bit depth, gray/RGB/CMYK/indexed/tint).

    Used when the stream is not a file Pillow can open (Flate/LZW data are raw samples). A wrong guess at the layout
    would turn bytes into noise (the figure detector then sees ink everywhere), so a size mismatch raises instead.
    """
    bpc = int(obj.get("/BitsPerComponent", 1 if obj.get("/ImageMask") else 8))
    if obj.get("/ImageMask"):
        kind, ncomp, extra = "gray", 1, None
    else:
        kind, ncomp, extra = _pdf_colorspace(obj.get("/ColorSpace", "/DeviceRGB"))
    if bpc == 16:  # keep the high byte of each sample
        raw = raw[0::2]
        bpc = 8
    row = (w * ncomp * bpc + 7) // 8
    if bpc not in (1, 2, 4, 8) or len(raw) < row * h:
        raise ValueError(f"image samples do not match {w}x{h}, {ncomp} x {bpc} bit")
    raw = raw[: row * h]
    sub = {1: ";1", 2: ";2", 4: ";4", 8: ""}[bpc]
    if kind == "indexed":
        (bkind, bn, _), hival, table = extra
        if hival < 0 or hival > 255:
            raise ValueError(f"Invalid /Indexed palette hival={hival} (PDF limit 0..255)")
        colors = []
        for i in range(hival + 1):
            e = table[i * bn:(i + 1) * bn]
            if len(e) < bn:
                e = bytes(bn)
            if bkind == "gray":
                colors += [e[0]] * 3
            elif bkind == "cmyk":
                k = e[3]
                colors += [(255 - c) * (255 - k) // 255 for c in e[:3]]
            else:
                colors += list(e[:3]) + [0] * (3 - len(e[:3]))
        im = Image.frombytes("P", (w, h), raw, "raw", "P" + sub)
        im.putpalette(colors + [0] * (768 - len(colors)))
        return im.convert("RGB")
    if ncomp == 1:
        if bpc == 1:
            im = Image.frombytes("1", (w, h), raw).convert("L")
        else:
            im = Image.frombytes("L", (w, h), raw, "raw", "L" + sub)
            if bpc < 8:
                im = im.point(lambda v, m=(1 << bpc) - 1: v * 255 // m if v <= m else v)
        decode = obj.get("/Decode")
        try:
            inverted = decode is not None and float(decode[0]) > float(decode[1])
        except (TypeError, ValueError, IndexError):
            inverted = False
        if kind == "tint" or inverted:  # tint 1 = full ink, drawn dark
            im = im.point(lambda v: 255 - v)
        return im
    if bpc != 8:
        raise ValueError(f"{bpc}-bit {kind} images are not decoded")
    if kind == "cmyk":
        return Image.frombytes("CMYK", (w, h), raw).convert("RGB")
    if kind == "rgb":
        return Image.frombytes("RGB", (w, h), raw)
    # DeviceN with other than 4 inks: darkness of the first ink
    if ncomp <= 0:
        raise ValueError(f"Invalid color component count {ncomp} for {kind} image")
    return Image.frombytes("L", (w, h), raw[0::ncomp]).point(lambda v: 255 - v)


def _premultiply_rgba_py(img: Image.Image) -> bytes:
    """Reference implementation: premultiplied-alpha bytes, channel = (channel * alpha + 127) // 255."""
    raw = bytearray(img.tobytes())
    if img.mode == "RGBA":
        for i in range(0, len(raw), 4):
            a = raw[i + 3]
            if a < 255:
                raw[i] = (raw[i] * a + 127) // 255
                raw[i + 1] = (raw[i + 1] * a + 127) // 255
                raw[i + 2] = (raw[i + 2] * a + 127) // 255
    elif img.mode == "LA":
        for i in range(0, len(raw), 2):
            a = raw[i + 1]
            if a < 255:
                raw[i] = (raw[i] * a + 127) // 255
    return bytes(raw)


# Upper bound for one pdftoppm page render. A normal page takes well under a few seconds even at 300 dpi; the
# limit only stops a malformed or hostile PDF from hanging the fallback engine (the figure detector's per-page
# time budget is checked between stages and cannot interrupt a child process).
PDFTOPPM_TIMEOUT_S = 120.0
# Ceilings for one pdftoppm rasterization, matching image_ops.MAX_RENDER_DIM / MAX_RENDER_PIXELS.
# When a full-page render fits within these bounds (normal pages at 180-300 dpi), the page is rendered once and
# cached; when it would exceed them (high DPI or large-format pages), clipped requests use pdftoppm's -x/-y/-W/-H
# crop flags and unclipped requests clamp the resolution so RAM never spikes past the ceiling.
PDFTOPPM_MAX_DIM = 6000
PDFTOPPM_MAX_PIXELS = 25_000_000


def _clamp_dpi_for_rect(w_pt: float, h_pt: float, dpi_int: int) -> int:
    """Return <= `dpi_int` so ceil(w_pt * dpi/72) x ceil(h_pt * dpi/72) stays within PDFTOPPM_MAX_DIM/PIXELS."""
    w = max(1e-6, float(w_pt))
    h = max(1e-6, float(h_pt))
    max_z = min(PDFTOPPM_MAX_DIM / w, PDFTOPPM_MAX_DIM / h, math.sqrt(PDFTOPPM_MAX_PIXELS / (w * h)))
    cap_dpi = min(dpi_int, max(1, int(max_z * 72.0 + 1e-6)))
    while cap_dpi > 1:
        cw = int(math.ceil(w * (cap_dpi / 72.0)))
        ch = int(math.ceil(h * (cap_dpi / 72.0)))
        if cw <= PDFTOPPM_MAX_DIM and ch <= PDFTOPPM_MAX_DIM and (cw * ch) <= PDFTOPPM_MAX_PIXELS:
            break
        cap_dpi -= 1
    return cap_dpi

# Image codecs Pillow cannot decode from a PDF stream as pypdf hands it over: CCITT G3/G4 with options the TIFF
# wrapper drops (EncodedByteAlign, as in scanned books), JBIG2, and JPEG 2000 without OpenJPEG. Such an image is
# decoded by Poppler's `pdfimages` (shipped with pdftoppm) instead of having its raw bytes read as pixels.
_POPPLER_ONLY_FILTERS = ("/CCITTFaxDecode", "/JBIG2Decode", "/JPXDecode")
PDFIMAGES_TIMEOUT_S = 60.0
# Largest image (width x height) pdfimages may be asked to decode: the same ceiling as the figure detector's
# `DetectorConfig.raster_trim_max_pixels`, above which the PyMuPDF path does not decode an image either.
# pdfimages cannot export one image alone (it decodes every image of the page), so one oversized image anywhere on
# the page leaves the whole page undecoded here; a JBIG2/CCITT image of a few KB can declare billions of pixels.
PDFIMAGES_MAX_PIXELS = 60_000_000
# Limits matching image_ops.MAX_IMAGE_DIM / MAX_IMAGE_PIXELS for Pixmap(file_path).
_PIXMAP_FILE_MAX_DIM = 16000
_PIXMAP_FILE_MAX_PIXELS = 50_000_000

_PREMULTIPLIED_MODE = {"RGBA": "RGBa", "LA": "La"}
_PIL_PREMULTIPLY_OK: dict[str, bool] = {}


def _pil_premultiply_matches(mode: str) -> bool:
    """Check once per process that Pillow's C premultiply gives byte-identical results to the reference formula
    on every (channel, alpha) pair; older or newer Pillow builds that round differently fall back to the loop."""
    ok = _PIL_PREMULTIPLY_OK.get(mode)
    if ok is None:
        try:
            if mode == "RGBA":
                px = bytes(v for c in range(256) for a in range(256) for v in (c, 255 - c, (c * 7) % 256, a))
            else:
                px = bytes(v for c in range(256) for a in range(256) for v in (c, a))
            probe = Image.frombytes(mode, (256, 256), px)
            ok = probe.convert(_PREMULTIPLIED_MODE[mode]).tobytes() == _premultiply_rgba_py(probe)
        except Exception:
            ok = False
        _PIL_PREMULTIPLY_OK[mode] = ok
    return ok


def _premultiply_rgba(img: Image.Image) -> bytes:
    """Return premultiplied-alpha raw bytes matching PyMuPDF's Pixmap.samples_mv convention.

    Uses Pillow's C conversion to RGBa / La (about 100x faster than the per-pixel loop) when it was verified to
    produce exactly the same bytes; otherwise the reference loop.
    """
    if img.mode in _PREMULTIPLIED_MODE and _pil_premultiply_matches(img.mode):
        return img.convert(_PREMULTIPLIED_MODE[img.mode]).tobytes()
    return _premultiply_rgba_py(img)


class Pixmap:
    """Pillow-backed drop-in replacement for `pymupdf.Pixmap`."""

    def __init__(self, *args: Any) -> None:
        self._origin = (0, 0)
        self._samples_cache: bytes | None = None
        if len(args) == 1 and isinstance(args[0], (str, Path)):
            try:
                with Image.open(args[0]) as im:
                    w, h = im.size
                    if w <= 0 or h <= 0 or max(w, h) > _PIXMAP_FILE_MAX_DIM or (w * h) > _PIXMAP_FILE_MAX_PIXELS:
                        raise ValueError(
                            f"Refusing decompression-bomb / oversized image ({w}x{h} = {w * h:,} px; "
                            f"limit {_PIXMAP_FILE_MAX_DIM}px/edge, {_PIXMAP_FILE_MAX_PIXELS:,} px total): {args[0]}"
                        )
                    self._img = _pil_to_mode(im.copy())
            except Image.DecompressionBombError as exc:
                raise ValueError(f"Refusing decompression-bomb / oversized image: {args[0]}") from exc
        elif len(args) == 1 and isinstance(args[0], Image.Image):
            self._img = _pil_to_mode(args[0])
        elif len(args) == 2 and isinstance(args[0], _Colorspace) and isinstance(args[1], Pixmap):
            cs, src = args
            if cs is csRGB:
                self._img = src._img.convert("RGBA" if src.alpha else "RGB")
            else:
                self._img = src._img.convert("LA" if src.alpha else "L")
        elif len(args) == 2 and isinstance(args[0], Pixmap) and isinstance(args[1], int):
            src, want_alpha = args
            if want_alpha:
                self._img = src._img.convert("LA" if src._img.mode in ("L", "LA") else "RGBA")
            else:
                if src.alpha:
                    bg = Image.new("RGB", src._img.size, (255, 255, 255))
                    rgba = src._img.convert("RGBA")
                    bg.paste(rgba, mask=rgba.split()[3])
                    self._img = bg
                else:
                    self._img = src._img.copy()
        elif len(args) == 2 and isinstance(args[0], Pixmap) and isinstance(args[1], Pixmap):
            src, mask = args
            rgb = src._img.convert("RGB")
            m = mask._img.convert("L")
            if m.size != rgb.size:
                m = m.resize(rgb.size, Image.Resampling.BILINEAR)
            rgb.putalpha(m)
            self._img = rgb
        elif len(args) == 2 and isinstance(args[0], Document) and isinstance(args[1], int):
            doc, xref = args
            self._img = doc._decode_xref_image(xref)
        elif len(args) == 3 and isinstance(args[0], _Colorspace) and isinstance(args[1], Rect):
            cs, rect, alpha = args
            w = max(1, int(rect.width))
            h = max(1, int(rect.height))
            mode = ("LA" if alpha else "L") if cs is csGRAY else ("RGBA" if alpha else "RGB")
            fill = (255, 0) if mode == "LA" else (255 if mode == "L" else ((255, 255, 255, 0) if mode == "RGBA" else (255, 255, 255)))
            self._img = Image.new(mode, (w, h), fill)
            self._origin = (int(rect.x0), int(rect.y0))
        elif len(args) == 4 and isinstance(args[0], Pixmap):
            src, new_w, new_h, _clip = args
            self._img = src._img.resize((max(1, int(new_w)), max(1, int(new_h))), Image.Resampling.LANCZOS)
        else:
            raise TypeError(f"Unsupported Pixmap constructor args: {[type(a).__name__ for a in args]}")

    @property
    def width(self) -> int:
        return self._img.width

    @property
    def height(self) -> int:
        return self._img.height

    @property
    def alpha(self) -> int:
        return 1 if self._img.mode in ("LA", "RGBA") else 0

    @property
    def colorspace(self) -> _Colorspace:
        return csGRAY if self._img.mode in ("L", "LA") else csRGB

    @property
    def n(self) -> int:
        return len(self._img.getbands())

    @property
    def samples_mv(self) -> memoryview:
        if self._samples_cache is None:
            self._samples_cache = _premultiply_rgba(self._img) if self.alpha else self._img.tobytes()
        return memoryview(self._samples_cache)

    def copy(self, src: Pixmap, rect: Rect) -> None:
        x0 = max(0, int(rect.x0))
        y0 = max(0, int(rect.y0))
        x1 = min(src.width, int(rect.x1))
        y1 = min(src.height, int(rect.y1))
        cropped = src._img.crop((x0, y0, max(x0 + 1, x1), max(y0 + 1, y1)))
        if cropped.mode != self._img.mode:
            cropped = cropped.convert(self._img.mode)
        self._img = cropped
        self._samples_cache = None

    def set_origin(self, x: int, y: int) -> None:
        self._origin = (int(x), int(y))

    def shrink(self, n: int) -> None:
        factor = 1 << max(1, int(n))
        nw = max(1, self._img.width // factor)
        nh = max(1, self._img.height // factor)
        self._img = self._img.resize((nw, nh), Image.Resampling.BILINEAR)
        self._samples_cache = None

    def tobytes(self, output: str = "png", *, jpg_quality: int = 95) -> bytes:
        buf = io.BytesIO()
        fmt = output.lower()
        if fmt in ("jpg", "jpeg"):
            img = self._img.convert("RGB") if self._img.mode != "RGB" else self._img
            img.save(buf, format="JPEG", quality=int(jpg_quality), optimize=True)
        else:
            self._img.save(buf, format="PNG")
        return buf.getvalue()

    def save(self, filename: str | Path, output: str | None = None, *, jpg_quality: int = 95) -> None:
        p = Path(filename)
        fmt = output or (p.suffix.lstrip(".") or "png")
        p.write_bytes(self.tobytes(fmt, jpg_quality=jpg_quality))


class _CompatTableRow:
    def __init__(self, bbox: tuple[float, float, float, float], cells: list[tuple[float, float, float, float] | None]) -> None:
        self.bbox = bbox
        self.cells = cells


class _CompatTable:
    def __init__(
        self,
        bbox: tuple[float, float, float, float],
        rows: int,
        cols: int,
        cells: list[tuple[float, float, float, float]] | None = None,
        row_objs: list[_CompatTableRow] | None = None,
    ) -> None:
        self.bbox = bbox
        self.row_count = rows
        self.col_count = cols
        self.cells = cells or []
        self.rows = row_objs or []


class _CompatTableFinder:
    def __init__(self, tables: list[_CompatTable]) -> None:
        self.tables = tables


_CID_RE = re.compile(r"\(cid:\d+\)")

def _with_clean_cid(ch: dict) -> dict:
    """A glyph pdfminer cannot map to Unicode ("(cid:169)", e.g. a TeX brace) reads as U+FFFD, as in get_text("words").

    Left as is, the placeholder made a label such as "{a,b,c}" a 24-letter word, so the detector took it for prose
    and did not attach it to the figure (Book of Proof p25).
    """
    t = ch.get("text")
    if not isinstance(t, str) or "(cid:" not in t:
        return ch
    out = dict(ch)
    out["text"] = _clean_cid(t)
    return out


def _clean_cid(text: str) -> str:
    if "(cid:" not in text:
        return text
    # U+FFFD, the replacement character PyMuPDF gives such glyphs: the book splitter counts it as broken text when it
    # looks for a garbled page beside the table of contents ("?" was read as ordinary punctuation).
    return _CID_RE.sub("\ufffd", text)

def _norm_color(val: Any) -> tuple[float, ...] | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        v = float(val)
        return (v, v, v)
    if isinstance(val, (tuple, list)):
        if len(val) == 1:
            v = float(val[0])
            return (v, v, v)
        if len(val) == 3:
            return (float(val[0]), float(val[1]), float(val[2]))
        if len(val) == 4:
            c, m, y, k = (float(x) for x in val)
            return ((1.0 - c) * (1.0 - k), (1.0 - m) * (1.0 - k), (1.0 - y) * (1.0 - k))
    return None


def _color_to_int(val: Any) -> int:
    rgb = _norm_color(val)
    if not rgb:
        return 0
    r = max(0, min(255, int(round(rgb[0] * 255))))
    g = max(0, min(255, int(round(rgb[1] * 255))))
    b = max(0, min(255, int(round(rgb[2] * 255))))
    return (r << 16) | (g << 8) | b


def _font_flags(fontname: str) -> int:
    low = (fontname or "").lower()
    flags = 0
    if any(k in low for k in ("italic", "oblique", "slant")):
        flags |= 2
    if any(k in low for k in ("bold", "black", "heavy", "demi", "semibold", "medi")):
        flags |= 16
    if any(k in low for k in ("mono", "courier", "consolas", "typewriter")):
        flags |= 8
    return flags


def _rows_of(seg: list[dict[str, Any]]) -> list[tuple[tuple[float, float, float, float], list[dict[str, Any]]]]:
    """Split a run of words into the text rows it holds: (bbox, words left to right) per row, top to bottom.

    A horizontal band grows with every word put into it, so a column of closely set body lines can chain two label
    rows 18 pt apart beside it into one band; read left to right they interleaved into one "line" spanning both
    rows (Surgical Atlas p127). A word joins a row when it overlaps the row's first word vertically by half the
    smaller height; the row's extent does not grow, so rows cannot chain either (Surgical Atlas p266).
    """
    rows: list[list[Any]] = []  # [top, bottom of the first word, words]
    for w in sorted(seg, key=lambda x: (float(x["top"]), float(x["x0"]))):
        wt, wb = float(w["top"]), float(w["bottom"])
        for row in rows:
            if min(row[1], wb) - max(row[0], wt) >= 0.5 * max(0.5, min(row[1] - row[0], wb - wt)):
                row[2].append(w)
                break
        else:
            rows.append([wt, wb, [w]])
    out = []
    for _, _, ws in sorted(rows, key=lambda r: r[0]):
        ws.sort(key=lambda x: float(x["x0"]))
        bbox = (
            min(float(x["x0"]) for x in ws),
            min(float(x["top"]) for x in ws),
            max(float(x["x1"]) for x in ws),
            max(float(x["bottom"]) for x in ws),
        )
        out.append((bbox, ws))
    return out


_FALLBACK_ADVANCE_EM = 0.5


def _with_fallback_advance(ch: dict) -> dict:
    """Give a character with no advance width a box of half its font size along the writing direction.

    pdfminer reports `adv = 0` for glyphs whose font carries no width table (non-embedded Symbol fonts in older
    papers, e.g. a rotated λ axis title). Its box then has no extent along the writing direction: a vertical label
    becomes zero-height, which the figure detector discards as empty. PyMuPDF falls back to built-in font metrics
    instead (λ = 0.55 em). The extent across the writing direction is still right and gives the font size.
    """
    try:
        x0, x1 = float(ch["x0"]), float(ch["x1"])
        top, bottom = float(ch["top"]), float(ch["bottom"])
    except (KeyError, TypeError, ValueError):
        return ch
    dx, dy = _char_dir(ch)
    if abs(dx) >= 0.995:  # horizontal: the advance runs along x
        along, across = x1 - x0, bottom - top
    elif abs(dy) >= 0.995:  # vertical
        along, across = bottom - top, x1 - x0
    else:
        return ch  # slanted glyphs keep pdfminer's box
    if along > 0.01 or across <= 0.5:
        return ch
    ext = _FALLBACK_ADVANCE_EM * across
    out = dict(ch)
    if dx > 0.5:
        out["x1"] = x0 + ext
    elif dx < -0.5:
        out["x0"] = x1 - ext
    elif dy < 0:  # written bottom to top: the glyph rises above its origin
        out["top"] = bottom - ext
    else:
        out["bottom"] = top + ext
    if not float(ch.get("size") or 0.0) > 0.0:
        out["size"] = across
    return out


def _char_dir(ch: dict) -> tuple[float, float]:
    """Return unit text-flow direction vector in top-down page coords (matching PyMuPDF `line['dir']`)."""
    mat = ch.get("matrix")
    if mat and len(mat) >= 2:
        a, b = float(mat[0]), float(mat[1])
        norm = math.hypot(a, b)
        if norm > 1e-6:
            dx, dy = a / norm, -b / norm
            if abs(dx) >= 0.995:
                return (1.0 if dx > 0 else -1.0, 0.0)
            if abs(dy) >= 0.995:
                return (0.0, 1.0 if dy > 0 else -1.0)
            return (round(dx, 4), round(dy, 4))
    return (1.0, 0.0)



def _diag_char_size(ch: dict) -> float:
    """Return effective font size for obliquely rotated chars (handles scaled CTM where hypot(a,b) < 2.5)."""
    cmat = ch.get("matrix")
    if cmat is not None and len(cmat) >= 4:
        h = math.hypot(float(cmat[0]), float(cmat[1]))
        if h >= 2.5:
            return h
    top = float(ch.get("top", 0.0))
    bottom = float(ch.get("bottom", top + 1.0))
    return max(1.0, float(ch.get("size") or (bottom - top)))


def _chars_to_dict(chars: list[dict], pw: float, ph: float) -> dict[str, Any]:
    """Group pdfplumber chars into PyMuPDF-compatible `get_text('dict')` blocks/lines/spans.

    Processes characters in PDF content-stream order (matching MuPDF `fz_stext_page`),
    handling both horizontal and rotated (90°/270°) text lines via `char['matrix']`,
    breaking lines on baseline shifts, backward jumps, or column-gutter gaps,
    then grouping consecutive same-column lines into blocks.
    """
    if not chars:
        return {"width": pw, "height": ph, "blocks": []}
    chars = [_with_fallback_advance(_with_clean_cid(ch)) for ch in chars]

    raw_lines: list[tuple[tuple[float, float], list[dict]]] = []
    cur_line: list[dict] = []
    cur_dir: tuple[float, float] = (1.0, 0.0)
    for ch in chars:
        txt = ch.get("text", "")
        if not txt or txt in ("\r", "\n"):
            continue
        cdir = _char_dir(ch)
        is_diag = abs(cdir[0]) > 0.05 and abs(cdir[1]) > 0.05
        is_vert = (not is_diag) and abs(cdir[1]) > abs(cdir[0])
        x0 = float(ch.get("x0", 0.0))
        x1 = float(ch.get("x1", x0))
        top = float(ch.get("top", 0.0))
        bottom = float(ch.get("bottom", top + 1.0))
        if is_diag:
            sz = _diag_char_size(ch)
        else:
            sz = float(ch.get("size", max(1.0, bottom - top)))
        cx = 0.5 * (x0 + x1)
        cy = 0.5 * (top + bottom)
        if cur_line:
            prev = cur_line[-1]
            px0 = float(prev.get("x0", 0.0))
            px1 = float(prev.get("x1", px0))
            ptop = float(prev.get("top", 0.0))
            pbot = float(prev.get("bottom", ptop + 1.0))
            if is_diag:
                psz = _diag_char_size(prev)
            else:
                psz = float(prev.get("size", max(1.0, pbot - ptop)))
            pcx = 0.5 * (px0 + px1)
            pcy = 0.5 * (ptop + pbot)
            if (cdir[0] * cur_dir[0] + cdir[1] * cur_dir[1]) < 0.998:
                raw_lines.append((cur_dir, cur_line))
                cur_line = [ch]
                cur_dir = cdir
            elif is_diag:
                min_s, max_s = min(sz, psz), max(sz, psz)
                ref_sz = max(4.0, max_s if max_s <= 2.2 * min_s else min_s)
                perp = abs((cx - pcx) * (-cdir[1]) + (cy - pcy) * cdir[0])
                along = (cx - pcx) * cdir[0] + (cy - pcy) * cdir[1]
                if perp > max(2.8, 0.55 * ref_sz) or along < -2.0 or along > max(12.0, 2.0 * ref_sz):
                    raw_lines.append((cur_dir, cur_line))
                    cur_line = [ch]
                    cur_dir = cdir
                else:
                    cur_line.append(ch)
            elif is_vert:
                ref_x = max(x1 - x0, px1 - px0, 6.0)
                x_tol = max(4.5, 0.65 * ref_x)
                ygap = (ptop - bottom) if cdir[1] < 0 else (top - pbot)
                if abs(cx - pcx) > x_tol or ygap < -3.0 or ygap > max(12.0, 1.5 * ref_x):
                    raw_lines.append((cur_dir, cur_line))
                    cur_line = [ch]
                    cur_dir = cdir
                else:
                    cur_line.append(ch)
            else:
                min_sz = max(1.0, min(sz, psz))
                max_sz = max(sz, psz)
                ref_y_sz = max_sz if max_sz <= 2.2 * min_sz else min_sz
                y_tol = max(2.4, 0.45 * ref_y_sz)
                xgap = x0 - px1
                cmat = ch.get("matrix")
                pmat = prev.get("matrix")
                same_base = (
                    cmat is not None and pmat is not None and len(cmat) >= 6 and len(pmat) >= 6
                    and abs(float(cmat[5]) - float(pmat[5])) <= y_tol
                )
                if (not same_base and abs(cy - pcy) > y_tol) or x0 < px0 - 2.0 or xgap > max(8.5, 1.25 * min_sz):
                    raw_lines.append((cur_dir, cur_line))
                    cur_line = [ch]
                    cur_dir = cdir
                else:
                    cur_line.append(ch)
        else:
            cur_line = [ch]
            cur_dir = cdir
    if cur_line:
        raw_lines.append((cur_dir, cur_line))

    line_objs: list[dict[str, Any]] = []
    for ldir, lchars in raw_lines:
        is_diag = abs(ldir[0]) > 0.05 and abs(ldir[1]) > 0.05
        is_vert = (not is_diag) and abs(ldir[1]) > abs(ldir[0])
        spans: list[dict[str, Any]] = []
        cur_chars: list[dict] = []
        cur_key: tuple[str, float, int] | None = None

        def _flush_span() -> None:
            if not cur_chars:
                return
            pieces: list[str] = []
            if is_vert:
                prev_edge: float | None = None
                for c in cur_chars:
                    ctop = float(c.get("top", 0.0))
                    cbot = float(c.get("bottom", ctop))
                    ref_w = max(4.0, float(c.get("x1", 0.0)) - float(c.get("x0", 0.0)))
                    ct = c.get("text", "")
                    if prev_edge is not None:
                        vgap = (prev_edge - cbot) if ldir[1] < 0 else (ctop - prev_edge)
                        if vgap > max(1.5, 0.25 * ref_w) and ct != " " and (not pieces or not pieces[-1].endswith(" ")):
                            pieces.append(" ")
                    pieces.append(ct)
                    if ldir[1] < 0:
                        prev_edge = min(prev_edge, ctop) if prev_edge is not None else ctop
                    else:
                        prev_edge = max(prev_edge, cbot) if prev_edge is not None else cbot
            elif is_diag:
                prev_c: tuple[float, float] | None = None
                for c in cur_chars:
                    ccx = 0.5 * (float(c.get("x0", 0.0)) + float(c.get("x1", 0.0)))
                    ccy = 0.5 * (float(c.get("top", 0.0)) + float(c.get("bottom", 0.0)))
                    csz = max(4.0, _diag_char_size(c))
                    ct = c.get("text", "")
                    if prev_c is not None:
                        along = (ccx - prev_c[0]) * ldir[0] + (ccy - prev_c[1]) * ldir[1]
                        if along > max(4.0, 0.95 * csz) and ct != " " and (not pieces or not pieces[-1].endswith(" ")):
                            pieces.append(" ")
                    pieces.append(ct)
                    prev_c = (ccx, ccy)
            else:
                prev_x1: float | None = None
                for c in cur_chars:
                    cx0 = float(c.get("x0", 0.0))
                    cx1 = float(c.get("x1", cx0))
                    csz = float(c.get("size", 10.0))
                    ct = c.get("text", "")
                    if prev_x1 is not None and (cx0 - prev_x1) > max(1.2, 0.22 * csz) and ct != " " and (not pieces or not pieces[-1].endswith(" ")):
                        pieces.append(" ")
                    pieces.append(ct)
                    prev_x1 = max(prev_x1 or cx1, cx1)
            stext = "".join(pieces)
            if not stext.strip():
                return
            sx0 = min(float(c.get("x0", 0.0)) for c in cur_chars)
            sy0 = min(float(c.get("top", 0.0)) for c in cur_chars)
            sx1 = max(float(c.get("x1", 0.0)) for c in cur_chars)
            sy1 = max(float(c.get("bottom", 0.0)) for c in cur_chars)
            fn = str(cur_chars[0].get("fontname") or "")
            has_alnum = any(ch.isalnum() for ch in stext)
            if is_vert:
                advs = [abs(float(c.get("bottom", 0.0)) - float(c.get("top", 0.0))) for c in cur_chars if str(c.get("text", "")).isalnum()]
                est_sz = min(36.0, max(advs) * 1.45) if advs else 0.0
                if has_alnum and est_sz >= 3.0 and (sx1 - sx0) < 0.35 * est_sz:
                    if ldir[1] < 0:
                        sx0 = max(0.0, sx1 - est_sz)
                    else:
                        sx1 = min(pw, sx0 + est_sz)
                sz = max(4.0, sx1 - sx0)
            elif is_diag:
                sz = max(4.0, _diag_char_size(cur_chars[0]))
            else:
                raw_sz = float(cur_chars[0].get("size") or max(1.0, sy1 - sy0))
                advs = [abs(float(c.get("x1", 0.0)) - float(c.get("x0", 0.0))) for c in cur_chars if str(c.get("text", "")).isalnum()]
                est_sz = min(36.0, max(advs) * 1.45) if advs else 0.0
                if has_alnum and raw_sz < 2.5 and est_sz >= 3.0 and (sy1 - sy0) < 0.35 * est_sz:
                    sy0 = max(0.0, sy1 - est_sz)
                    sz = max(4.0, sy1 - sy0)
                else:
                    sz = raw_sz
            col = _color_to_int(cur_chars[0].get("non_stroking_color"))
            spans.append({
                "size": sz,
                "flags": _font_flags(fn),
                "font": fn,
                "color": col,
                "ascender": 0.8,
                "descender": -0.2,
                "text": stext,
                "origin": (sx1, sy1) if is_vert and ldir[1] < 0 else (sx0, sy1),
                "bbox": (sx0, sy0, sx1, sy1),
            })

        for c in lchars:
            ct = c.get("text", "")
            # LaTeX/pdfminer often emits space glyphs in a fallback font (e.g. Times-Roman inside CMR10);
            # keep spaces attached to the current span so `_flush_span` doesn't discard whitespace-only spans.
            if ct and ct.isspace():
                if cur_chars:
                    cur_chars.append(c)
                continue
            fn = str(c.get("fontname") or "")
            if is_diag:
                cmat = c.get("matrix")
                sz = round(max(4.0, math.hypot(float(cmat[0]), float(cmat[1]))) if (cmat is not None and len(cmat) >= 4) else float(c.get("size") or 10.0), 1)
            elif is_vert:
                sz = round(max(4.0, float(c.get("x1", 0.0)) - float(c.get("x0", 0.0))), 1)
            else:
                sz = round(float(c.get("size") or 10.0), 1)
            col = _color_to_int(c.get("non_stroking_color"))
            key = (fn, sz, col)
            if cur_chars and key != cur_key:
                _flush_span()
                cur_chars = [c]
                cur_key = key
            else:
                cur_chars.append(c)
                cur_key = key
        _flush_span()
        if not spans:
            continue
        lx0 = min(s["bbox"][0] for s in spans)
        ly0 = min(s["bbox"][1] for s in spans)
        lx1 = max(s["bbox"][2] for s in spans)
        ly1 = max(s["bbox"][3] for s in spans)
        line_objs.append({
            "bbox": (lx0, ly0, lx1, ly1),
            "wmode": 0,
            "dir": ldir,
            "spans": spans,
        })

    # Re-join adjacent same-line fragments split only by tiny stream-order kerning/style changes
    merged_lines: list[dict[str, Any]] = []
    for ln in line_objs:
        if merged_lines and merged_lines[-1]["dir"] == ln["dir"]:
            prev = merged_lines[-1]
            px0, py0, px1, py1 = prev["bbox"]
            lx0, ly0, lx1, ly1 = ln["bbox"]
            if abs(ln["dir"][1]) > abs(ln["dir"][0]):
                pcx = 0.5 * (px0 + px1)
                lcx = 0.5 * (lx0 + lx1)
                ref_x = max(px1 - px0, lx1 - lx0, 6.0)
                ygap = (py0 - ly1) if ln["dir"][1] < 0 else (ly0 - py1)
                if abs(lcx - pcx) <= max(4.5, 0.65 * ref_x) and -3.0 <= ygap <= max(12.0, 1.5 * ref_x):
                    prev["spans"].extend(ln["spans"])
                    prev["bbox"] = (min(px0, lx0), min(py0, ly0), max(px1, lx1), max(py1, ly1))
                    continue
            else:
                pcy = 0.5 * (py0 + py1)
                lcy = 0.5 * (ly0 + ly1)
                min_h = max(1.0, min(py1 - py0, ly1 - ly0))
                max_h = max(py1 - py0, ly1 - ly0)
                ref_y_h = max_h if max_h <= 2.2 * min_h else min_h
                xgap = lx0 - px1
                if abs(lcy - pcy) <= max(2.4, 0.45 * ref_y_h) and -2.0 <= xgap <= max(8.5, 1.25 * min_h):
                    prev["spans"].extend(ln["spans"])
                    prev["bbox"] = (min(px0, lx0), min(py0, ly0), max(px1, lx1), max(py1, ly1))
                    continue
        merged_lines.append(ln)

    # Group consecutive stream-order lines into same-column blocks (matching MuPDF block semantics)
    blocks: list[dict[str, Any]] = []
    for ln in merged_lines:
        lx0, ly0, lx1, ly1 = ln["bbox"]
        is_non_horiz = abs(ln["dir"][1]) > 0.05
        lh = max(4.0, ly1 - ly0)
        attached = False
        if blocks and not is_non_horiz:
            blk = blocks[-1]
            last_ln = blk["lines"][-1]
            if abs(last_ln["dir"][1]) <= 0.05:
                px0, py0, px1, py1 = last_ln["bbox"]
                bx0, by0, bx1, by1 = blk["bbox"]
                plh = max(4.0, py1 - py0)
                ref_h = min(lh, plh)
                vgap = ly0 - py1
                horiz_ov = min(lx1, bx1) - max(lx0, bx0)
                min_w = max(1.0, min(lx1 - lx0, bx1 - bx0))
                # A first-line indent opens a paragraph, as MuPDF splits it into its own block: the line starts
                # 0.6-6 line heights right of the block's left edge yet runs to its right edge (justified text, so
                # not a centred heading), after a line set flush left. Without it a page of prose was one block,
                # and the detector missed a scanned page under its OCR text (Getty Maiolica p11).
                indent = lx0 - bx0
                new_paragraph = (
                    len(blk["lines"]) >= 2
                    and 0.6 * ref_h <= indent <= 6.0 * ref_h
                    and abs(lx1 - bx1) <= max(2.0, 0.5 * ref_h)
                    and abs(px0 - bx0) <= 0.3 * ref_h
                )
                if (
                    -0.25 * ref_h <= vgap <= 0.55 * ref_h
                    and (horiz_ov > 0.25 * min_w or abs(lx0 - bx0) <= 18.0)
                    and not new_paragraph
                ):
                    blk["lines"].append(ln)
                    blk["bbox"] = (min(bx0, lx0), min(by0, ly0), max(bx1, lx1), max(by1, ly1))
                    attached = True
        if not attached:
            blocks.append({
                "type": 0,
                "number": len(blocks),
                "bbox": (lx0, ly0, lx1, ly1),
                "lines": [ln],
            })
    return {"width": pw, "height": ph, "blocks": blocks}


def _extract_drawings_with_clips(
    pp, shadings_out: list[Rect] | None = None
) -> list[tuple[dict[str, Any], Rect | None]] | None:
    """Extract PDF vector drawings with PDF 1.7 clipping path (W/W*, q/Q, Form BBox) via pdfminer.six.

    The area each shading operator (`sh`) paints is appended to `shadings_out`: MuPDF reports a shading as an
    image, so a gradient panel behind a chart counts as part of the figure (ESC guideline flowcharts).
    """
    try:
        from pdfminer.pdfdevice import PDFDevice
        from pdfminer.pdfinterp import LITERAL_FORM, PDFPageInterpreter, PDFResourceManager
        from pdfminer.pdftypes import dict_value, list_value, stream_value
        from pdfminer.psparser import literal_name
        from pdfminer.utils import MATRIX_IDENTITY, apply_matrix_pt, mult_matrix
    except Exception:
        return None

    page_obj = getattr(pp, "page_obj", None)
    if page_obj is None:
        return None

    mb = getattr(page_obj, "mediabox", None)
    rot = int(getattr(page_obj, "rotate", 0) or 0) % 360
    if mb and len(mb) == 4:
        mw = float(mb[2]) - float(mb[0])
        mh = float(mb[3]) - float(mb[1])
        media_h = mw if rot in (90, 270) else mh
    else:
        media_h = float(pp.height)
    bbox = getattr(pp, "bbox", None)
    crop_dx = float(bbox[0]) if bbox and len(bbox) == 4 else 0.0
    crop_dy = float(bbox[1]) if bbox and len(bbox) == 4 else 0.0

    def _to_td(pt: tuple[float, float]) -> tuple[float, float]:
        return (float(pt[0]) - crop_dx, media_h - float(pt[1]) - crop_dy)

    def _bbox_from_td_pts(pts: list[tuple[float, float]]) -> Rect:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return Rect(min(xs), min(ys), max(xs), max(ys))

    def _intersect_clip(a: Rect | None, b: Rect | None) -> Rect | None:
        if a is None:
            return b
        if b is None:
            return a
        x0 = max(a.x0, b.x0)
        y0 = max(a.y0, b.y0)
        x1 = min(a.x1, b.x1)
        y1 = min(a.y1, b.y1)
        if x0 > x1 or y0 > y1:
            return Rect(x0, y0, x0 - 1.0, y0 - 1.0)
        return Rect(x0, y0, x1, y1)

    class _DrawClipDevice(PDFDevice):
        def __init__(self, rsrcmgr):
            super().__init__(rsrcmgr)
            self.entries: list[tuple[dict[str, Any], Rect | None]] = []
            self.current_clip: Rect | None = None
            self.shadings: list[Rect] = []

        def _path_td_pts(self, path) -> list[tuple[float, float]]:
            pts: list[tuple[float, float]] = []
            for seg in path:
                coords = seg[1:]
                for i in range(0, len(coords) - 1, 2):
                    pts.append(_to_td(apply_matrix_pt(self.ctm, (coords[i], coords[i + 1]))))
            return pts

        def paint_path(self, graphicstate, stroke, fill, evenodd, path):
            if not path:
                return
            scol = _norm_color(getattr(graphicstate, "scolor", None)) if stroke else None
            fcol = _norm_color(getattr(graphicstate, "ncolor", None)) if fill else None
            has_stroke = bool(stroke) and scol is not None
            has_fill = bool(fill) and fcol is not None
            if not has_stroke and not has_fill:
                return

            td_pts: list[tuple[float, float]] = []
            items: list[tuple] = []
            cur: tuple[float, float] | None = None
            start: tuple[float, float] | None = None
            has_curve = False

            for seg in path:
                op = seg[0]
                if op == "m" and len(seg) >= 3:
                    p = _to_td(apply_matrix_pt(self.ctm, (seg[1], seg[2])))
                    cur = p
                    start = p
                elif op == "l" and len(seg) >= 3:
                    p = _to_td(apply_matrix_pt(self.ctm, (seg[1], seg[2])))
                    if cur is not None:
                        items.append(("l", Point(cur[0], cur[1]), Point(p[0], p[1])))
                        td_pts.append(cur)
                    cur = p
                    td_pts.append(p)
                elif op == "c" and len(seg) >= 7:
                    p1 = _to_td(apply_matrix_pt(self.ctm, (seg[1], seg[2])))
                    p2 = _to_td(apply_matrix_pt(self.ctm, (seg[3], seg[4])))
                    p3 = _to_td(apply_matrix_pt(self.ctm, (seg[5], seg[6])))
                    p0 = cur if cur is not None else p1
                    items.append(("c", Point(p0[0], p0[1]), Point(p1[0], p1[1]), Point(p2[0], p2[1]), Point(p3[0], p3[1])))
                    cur = p3
                    td_pts.extend((p0, p1, p2, p3))
                    has_curve = True
                elif op == "v" and len(seg) >= 5:
                    p2 = _to_td(apply_matrix_pt(self.ctm, (seg[1], seg[2])))
                    p3 = _to_td(apply_matrix_pt(self.ctm, (seg[3], seg[4])))
                    p0 = cur if cur is not None else p2
                    items.append(("c", Point(p0[0], p0[1]), Point(p0[0], p0[1]), Point(p2[0], p2[1]), Point(p3[0], p3[1])))
                    cur = p3
                    td_pts.extend((p0, p2, p3))
                    has_curve = True
                elif op == "y" and len(seg) >= 5:
                    p1 = _to_td(apply_matrix_pt(self.ctm, (seg[1], seg[2])))
                    p3 = _to_td(apply_matrix_pt(self.ctm, (seg[3], seg[4])))
                    p0 = cur if cur is not None else p1
                    items.append(("c", Point(p0[0], p0[1]), Point(p1[0], p1[1]), Point(p3[0], p3[1]), Point(p3[0], p3[1])))
                    cur = p3
                    td_pts.extend((p0, p1, p3))
                    has_curve = True
                elif op == "h":
                    if cur is not None and start is not None and (cur[0] != start[0] or cur[1] != start[1]):
                        items.append(("l", Point(cur[0], cur[1]), Point(start[0], start[1])))
                        td_pts.extend((cur, start))
                    cur = start

            if not td_pts:
                return
            rc = _bbox_from_td_pts(td_pts)
            # Collapse simple axis-aligned closed 4-edge rectangles into ("re", rc, -1) like PyMuPDF
            if not has_curve and len(path) == 5 and path[0][0] == "m" and path[4][0] == "h":
                uniq_pts = {(round(p[0], 3), round(p[1], 3)) for p in td_pts}
                xs_u = {p[0] for p in uniq_pts}
                ys_u = {p[1] for p in uniq_pts}
                if len(uniq_pts) == 4 and len(xs_u) == 2 and len(ys_u) == 2:
                    items = [("re", rc, -1)]
            if not items:
                items = [("re", rc, -1)]

            ctm_scale = math.hypot(float(self.ctm[0]), float(self.ctm[1])) or 1.0
            lw = float(getattr(graphicstate, "linewidth", 0.5) or 0.5) * ctm_scale
            kind = "fs" if (has_stroke and has_fill) else ("f" if has_fill else "s")
            dr = {
                "type": kind,
                "level": 0,
                "rect": rc,
                "items": items,
                "color": scol if has_stroke else None,
                "fill": fcol if has_fill else None,
                "width": lw,
                "fill_opacity": 1.0,
                "stroke_opacity": 1.0,
            }
            self.entries.append((dr, self.current_clip))

    class _DrawClipInterpreter(PDFPageInterpreter):
        def __init__(self, rsrcmgr, device):
            super().__init__(rsrcmgr, device)
            self._pending_clip = False
            self._clip_stack: list[tuple[Rect | None, bool]] = []

        def _apply_pending_clip(self) -> None:
            if not self._pending_clip:
                return
            self._pending_clip = False
            if not self.curpath:
                return
            pts = self.device._path_td_pts(self.curpath)
            if pts:
                self.device.current_clip = _intersect_clip(self.device.current_clip, _bbox_from_td_pts(pts))

        def do_W(self) -> None:
            self._pending_clip = True

        def do_W_a(self) -> None:
            self._pending_clip = True

        def do_q(self) -> None:
            super().do_q()
            self._clip_stack.append((self.device.current_clip, self._pending_clip))

        def do_Q(self) -> None:
            super().do_Q()
            if self._clip_stack:
                self.device.current_clip, self._pending_clip = self._clip_stack.pop()
            else:
                self._pending_clip = False

        def do_n(self) -> None:
            self._apply_pending_clip()
            self.curpath = []

        def do_S(self) -> None:
            self.device.paint_path(self.graphicstate, True, False, False, self.curpath)
            self._apply_pending_clip()
            self.curpath = []

        def do_s(self) -> None:
            self.do_h()
            self.do_S()

        def do_f(self) -> None:
            self.device.paint_path(self.graphicstate, False, True, False, self.curpath)
            self._apply_pending_clip()
            self.curpath = []

        def do_F(self) -> None:
            self.do_f()

        def do_f_a(self) -> None:
            self.device.paint_path(self.graphicstate, False, True, True, self.curpath)
            self._apply_pending_clip()
            self.curpath = []

        def do_B(self) -> None:
            self.device.paint_path(self.graphicstate, True, True, False, self.curpath)
            self._apply_pending_clip()
            self.curpath = []

        def do_B_a(self) -> None:
            self.device.paint_path(self.graphicstate, True, True, True, self.curpath)
            self._apply_pending_clip()
            self.curpath = []

        def do_b(self) -> None:
            self.do_h()
            self.do_B()

        def do_b_a(self) -> None:
            self.do_h()
            self.do_B_a()

        def do_sh(self, name) -> None:
            # A shading paints the whole current clip (a page without clip: the page), limited by its /BBox.
            area = self.device.current_clip
            try:
                sh = dict_value(self.resources.get("Shading", {})).get(literal_name(name))
                sh_bbox = list_value(dict_value(stream_value(sh) if hasattr(sh, "get_data") else sh).get("BBox", []))
                sh_bbox = [float(v) for v in sh_bbox]
            except Exception:
                sh_bbox = []
            if len(sh_bbox) == 4:
                corners = [
                    _to_td(apply_matrix_pt(self.ctm, (sh_bbox[0], sh_bbox[1]))),
                    _to_td(apply_matrix_pt(self.ctm, (sh_bbox[2], sh_bbox[1]))),
                    _to_td(apply_matrix_pt(self.ctm, (sh_bbox[2], sh_bbox[3]))),
                    _to_td(apply_matrix_pt(self.ctm, (sh_bbox[0], sh_bbox[3]))),
                ]
                area = _intersect_clip(area, _bbox_from_td_pts(corners))
            if area is None:
                area = Rect(0.0, 0.0, float(pp.width), float(pp.height))
            if area.width > 0.5 and area.height > 0.5:
                self.device.shadings.append(Rect(area))

        def do_Do(self, xobjid_arg) -> None:
            xobjid = literal_name(xobjid_arg)
            xobj = self.xobjmap.get(xobjid)
            if xobj is None:
                return
            try:
                xobj = stream_value(xobj)
            except Exception:
                return
            if xobj.get("Subtype") is LITERAL_FORM and "BBox" in xobj:
                saved_clip = self.device.current_clip
                try:
                    fb = list_value(xobj["BBox"])
                    mat = list_value(xobj.get("Matrix", MATRIX_IDENTITY))
                    form_ctm = mult_matrix(mat, self.ctm)
                    corners = [
                        _to_td(apply_matrix_pt(form_ctm, (fb[0], fb[1]))),
                        _to_td(apply_matrix_pt(form_ctm, (fb[2], fb[1]))),
                        _to_td(apply_matrix_pt(form_ctm, (fb[2], fb[3]))),
                        _to_td(apply_matrix_pt(form_ctm, (fb[0], fb[3]))),
                    ]
                    self.device.current_clip = _intersect_clip(saved_clip, _bbox_from_td_pts(corners))
                    sub = _DrawClipInterpreter(self.rsrcmgr, self.device)
                    xobjres = xobj.get("Resources")
                    resources = dict_value(xobjres) if xobjres else self.resources.copy()
                    sub.render_contents(resources, [xobj], ctm=form_ctm)
                finally:
                    self.device.current_clip = saved_clip

        # Skip text operators completely for speed
        def do_Tj(self, s): pass
        def do_TJ(self, seq): pass
        def do__q(self, s): pass
        def do__w(self, aw, ac, s): pass

    try:
        rsrc = PDFResourceManager()
        dev = _DrawClipDevice(rsrc)
        interp = _DrawClipInterpreter(rsrc, dev)
        interp.process_page(page_obj)
        if shadings_out is not None:
            shadings_out.extend(dev.shadings)
        return dev.entries
    except Exception:
        return None


_CLIP_OP_RE = re.compile(rb"(?:^|[\s\[\]<>()/])W\*?(?:$|[\s\[\]<>()/])")


def _page_has_clip_or_form(page_obj) -> bool:
    """Return False only when the page provably has neither W/W* clip ops nor Form XObjects."""
    try:
        from pdfminer.pdfinterp import LITERAL_FORM
        from pdfminer.pdftypes import dict_value, stream_value
    except Exception:
        return True
    try:
        res = dict_value(getattr(page_obj, "resources", None) or {})
        xobjs = dict_value(res.get("XObject")) if "XObject" in res else {}
        for v in xobjs.values():
            try:
                if stream_value(v).get("Subtype") is LITERAL_FORM:
                    return True
            except Exception:
                return True
    except Exception:
        return True
    try:
        for cs in (getattr(page_obj, "contents", None) or []):
            if _CLIP_OP_RE.search(stream_value(cs).get_data()):
                return True
    except Exception:
        return True
    return False


def _extract_clipped_char_keys(pp, rsrcmgr: Any = None) -> dict[tuple[str, float, float], int]:
    """Return counts of (text, round(x0, 1), round(top, 1)) for characters clipped outside PDF clip paths."""
    from collections import Counter

    try:
        from pdfminer.converter import PDFPageAggregator
        from pdfminer.layout import LTChar
        from pdfminer.pdfinterp import LITERAL_FORM, PDFPageInterpreter, PDFResourceManager
        from pdfminer.pdftypes import list_value, stream_value
        from pdfminer.psparser import literal_name
        from pdfminer.utils import MATRIX_IDENTITY, apply_matrix_pt, mult_matrix
    except Exception:
        return {}

    page_obj = getattr(pp, "page_obj", None)
    if page_obj is None or not _page_has_clip_or_form(page_obj):
        return {}

    bbox = getattr(pp, "bbox", None)
    if not bbox or len(bbox) < 4:
        return {}
    bx0, by0, bx1, by1 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
    pw, ph = bx1 - bx0, by1 - by0
    if pw <= 0 or ph <= 0:
        return {}
    mb = getattr(page_obj, "mediabox", None)
    rot = int(getattr(page_obj, "rotate", 0) or 0) % 360
    if mb and len(mb) == 4:
        mw = float(mb[2]) - float(mb[0])
        mh = float(mb[3]) - float(mb[1])
        media_h = mw if rot in (90, 270) else mh
    else:
        media_h = by1

    def _to_td(pt: tuple[float, float]) -> tuple[float, float]:
        return (pt[0] - bx0, media_h - pt[1] - by0)

    def _inter(a: tuple[float, float, float, float] | None, b: tuple[float, float, float, float] | None):
        if a is None:
            return b
        if b is None:
            return a
        return (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))

    class _CharClipAgg(PDFPageAggregator):
        def __init__(self, rsrcmgr_arg):
            super().__init__(rsrcmgr_arg, laparams=None)
            self.current_clip: tuple[float, float, float, float] | None = None
            self.clipped: Counter[tuple[str, float, float]] = Counter()

        def paint_path(self, gstate, stroke, fill, evenodd, path):
            return

        def render_image(self, name, stream):
            return

        def render_char(self, matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate):
            cl = self.current_clip
            if cl is None:
                return 0.0
            adv = super().render_char(matrix, font, fontsize, scaling, rise, cid, ncs, graphicstate)
            objs = getattr(self.cur_item, "_objs", None)
            item = objs[-1] if objs else None
            if isinstance(item, LTChar):
                x0, y0, x1, y1 = item.bbox
                tx0, ty0 = _to_td((x0, y1))
                tx1, ty1 = _to_td((x1, y0))
                mx, my = 0.5 * (tx0 + tx1), 0.5 * (ty0 + ty1)
                if (
                    cl[0] >= cl[2]
                    or cl[1] >= cl[3]
                    or mx < cl[0] - 1.0
                    or mx > cl[2] + 1.0
                    or my < cl[1] - 1.0
                    or my > cl[3] + 1.0
                ):
                    self.clipped[(item.get_text(), round(tx0, 1), round(ty0, 1))] += 1
            return adv

    class _CharClipInterp(PDFPageInterpreter):
        def __init__(self, rsrcmgr_arg, device):
            super().__init__(rsrcmgr_arg, device)
            self._pending_clip = False
            self._clip_stack: list[tuple[tuple[float, float, float, float] | None, bool]] = []

        def _apply_pending_clip(self) -> None:
            if not self._pending_clip:
                return
            self._pending_clip = False
            if not self.curpath:
                return
            pts: list[tuple[float, float]] = []
            for seg in self.curpath:
                coords = seg[1:]
                for i in range(0, len(coords) - 1, 2):
                    pts.append(_to_td(apply_matrix_pt(self.ctm, (float(coords[i]), float(coords[i + 1])))))
            if pts:
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                self.device.current_clip = _inter(self.device.current_clip, (min(xs), min(ys), max(xs), max(ys)))

        def do_W(self) -> None:
            self._pending_clip = True

        def do_W_a(self) -> None:
            self._pending_clip = True

        def do_q(self) -> None:
            super().do_q()
            self._clip_stack.append((self.device.current_clip, self._pending_clip))

        def do_Q(self) -> None:
            super().do_Q()
            if self._clip_stack:
                self.device.current_clip, self._pending_clip = self._clip_stack.pop()
            else:
                self._pending_clip = False

        def do_n(self) -> None:
            self._apply_pending_clip()
            self.curpath = []

        def do_S(self) -> None:
            self._apply_pending_clip()
            self.curpath = []

        def do_s(self) -> None:
            self._apply_pending_clip()
            self.curpath = []

        def do_f(self) -> None:
            self._apply_pending_clip()
            self.curpath = []

        def do_F(self) -> None:
            self._apply_pending_clip()
            self.curpath = []

        def do_f_a(self) -> None:
            self._apply_pending_clip()
            self.curpath = []

        def do_B(self) -> None:
            self._apply_pending_clip()
            self.curpath = []

        def do_B_a(self) -> None:
            self._apply_pending_clip()
            self.curpath = []

        def do_b(self) -> None:
            self._apply_pending_clip()
            self.curpath = []

        def do_b_a(self) -> None:
            self._apply_pending_clip()
            self.curpath = []

        def do_Tj(self, s) -> None:
            if self.device.current_clip is not None:
                super().do_Tj(s)

        def do_TJ(self, seq) -> None:
            if self.device.current_clip is not None:
                super().do_TJ(seq)

        def do__q(self, s) -> None:
            if self.device.current_clip is not None:
                super().do__q(s)

        def do__w(self, aw, ac, s) -> None:
            if self.device.current_clip is not None:
                super().do__w(aw, ac, s)

        def do_Do(self, xobjid_arg) -> None:
            xobjid = literal_name(xobjid_arg)
            xobj = self.xobjmap.get(xobjid)
            if xobj is None:
                return
            try:
                xobj = stream_value(xobj)
            except Exception:
                return
            if xobj.get("Subtype") is not LITERAL_FORM:
                return
            try:
                xdata = xobj.get_data()
                if b"BT" not in xdata and b"Do" not in xdata:
                    return
            except Exception:
                pass
            if "BBox" in xobj:
                saved = self.device.current_clip
                try:
                    fb = list_value(xobj["BBox"])
                    mat = list_value(xobj.get("Matrix", MATRIX_IDENTITY))
                    form_ctm = mult_matrix(mat, self.ctm)
                    corners = [
                        _to_td(apply_matrix_pt(form_ctm, (float(fb[0]), float(fb[1])))),
                        _to_td(apply_matrix_pt(form_ctm, (float(fb[2]), float(fb[1])))),
                        _to_td(apply_matrix_pt(form_ctm, (float(fb[2]), float(fb[3])))),
                        _to_td(apply_matrix_pt(form_ctm, (float(fb[0]), float(fb[3])))),
                    ]
                    xs = [p[0] for p in corners]
                    ys = [p[1] for p in corners]
                    self.device.current_clip = _inter(saved, (min(xs), min(ys), max(xs), max(ys)))
                    super().do_Do(xobjid_arg)
                finally:
                    self.device.current_clip = saved
            else:
                super().do_Do(xobjid_arg)

    try:
        rsrc = rsrcmgr if rsrcmgr is not None else PDFResourceManager(caching=True)
        dev = _CharClipAgg(rsrc)
        interp = _CharClipInterp(rsrc, dev)
        interp.process_page(page_obj)
        return dict(dev.clipped)
    except Exception:
        return {}

class Page:
    """pdfplumber + pdftoppm + pypdf backed drop-in replacement for `pymupdf.Page`."""

    def __init__(self, doc: Document, index: int) -> None:
        self.parent = doc
        self.number = index
        self._dict_cache: dict[str, Any] | None = None
        self._words_cache: list[tuple] | None = None
        self._drawings_cache: list[dict[str, Any]] | None = None
        self._shadings_cache: list[Rect] | None = None  # filled together with _drawings_cache
        self._filtered_pp_cache: Any = None
        self._rotation_override: int | None = None

    def _pp(self):
        return self.parent._get_plumber_page(self.number)

    def content_stream_bytes(self) -> int:
        """Decompressed size of the page's content streams plus the Form XObjects its resources reach,
        read without interpreting any operator.

        The fallback engine interprets the content stream in pure Python several times (text, drawings, clips),
        so its cost grows with this size; the detector uses it to hand pathologically dense pages (plots with
        tens of thousands of strokes, often wrapped in a Form XObject) to manual render+crop instead of spending
        minutes on them. Image XObjects are not counted: they are decoded once, not interpreted.
        Not part of the PyMuPDF API: callers must use `getattr(page, "content_stream_bytes", None)`.
        """
        cached = getattr(self, "_content_bytes_cache", None)
        if cached is not None:
            return cached
        total = 0
        try:
            from pdfminer.pdftypes import PDFStream, resolve1, stream_value

            page_obj = getattr(self._pp(), "page_obj", None)
            for cs in (getattr(page_obj, "contents", None) or []):
                total += len(stream_value(cs).get_data())
            seen: set[int] = set()
            pending = [getattr(page_obj, "resources", None)]
            while pending and len(seen) < 2000:
                res = resolve1(pending.pop())
                xobjects = resolve1(res.get("XObject")) if isinstance(res, dict) else None
                if not isinstance(xobjects, dict):
                    continue
                for ref in xobjects.values():
                    key = getattr(ref, "objid", None) or id(ref)
                    if key in seen:
                        continue
                    seen.add(key)
                    xobj = resolve1(ref)
                    if not isinstance(xobj, PDFStream) or getattr(resolve1(xobj.get("Subtype")), "name", None) != "Form":
                        continue
                    total += len(xobj.get_data())
                    pending.append(xobj.get("Resources"))
        except Exception:
            pass
        self._content_bytes_cache = total
        return total

    def _crop_offset(self, pp=None) -> tuple[float, float]:
        p = self._pp() if pp is None else pp
        bb = getattr(p, "bbox", None)
        if bb and len(bb) == 4:
            return (float(bb[0]), float(bb[1]))
        return (0.0, 0.0)

    def _text_pp(self):
        if self._filtered_pp_cache is not None:
            return self._filtered_pp_cache
        pp = self._pp()
        dx, dy = self._crop_offset(pp)
        rsrc = getattr(self.parent, "_clip_rsrcmgr", None)
        if rsrc is None:
            try:
                from pdfminer.pdfinterp import PDFResourceManager
                rsrc = PDFResourceManager(caching=True)
                self.parent._clip_rsrcmgr = rsrc
            except Exception:
                rsrc = None
        clipped = _extract_clipped_char_keys(pp, rsrcmgr=rsrc)
        if not clipped:
            self._filtered_pp_cache = pp
            return pp
        rem = dict(clipped)
        def _keep_obj(obj: dict[str, Any]) -> bool:
            if obj.get("object_type") != "char":
                return True
            key = (str(obj.get("text", "")), round(float(obj.get("x0", 0.0)) - dx, 1), round(float(obj.get("top", 0.0)) - dy, 1))
            cnt = rem.get(key, 0)
            if cnt > 0:
                rem[key] = cnt - 1
                return False
            return True
        self._filtered_pp_cache = pp.filter(_keep_obj)
        return self._filtered_pp_cache

    @property
    def rect(self) -> Rect:
        pp = self._pp()
        return Rect(0.0, 0.0, float(pp.width), float(pp.height))

    @property
    def rotation(self) -> int:
        if self._rotation_override is not None:
            return self._rotation_override
        return 0

    @property
    def rotation_matrix(self) -> Matrix:
        return Identity

    def set_rotation(self, rot: int) -> None:
        self._rotation_override = int(rot) % 360

    def get_label(self) -> str:
        return self.parent._get_page_label(self.number)

    def get_text(self, option: str = "text", *, flags: int = 0, clip: Rect | None = None) -> Any:
        opt = (option or "text").lower()
        pp = self._text_pp()
        dx, dy = self._crop_offset(pp)
        if clip is not None:
            pr = self.rect
            c = Rect(clip) & pr
            if c.is_empty:
                return [] if opt == "words" else ({"width": pr.width, "height": pr.height, "blocks": []} if opt == "dict" else "")
            target = pp.crop((c.x0 + dx, c.y0 + dy, c.x1 + dx, c.y1 + dy))
        else:
            target = pp

        if opt == "text":
            d = self.get_text("dict", clip=clip)
            lines_out: list[str] = []
            for blk in d.get("blocks", ()):
                if blk.get("type") != 0:
                    continue
                for ln in blk.get("lines", ()):
                    ltxt = "".join(str(sp.get("text", "")) for sp in ln.get("spans", ()))
                    if ltxt.strip():
                        lines_out.append(ltxt)
            return "\n".join(lines_out)

        if opt == "words":
            if clip is None and self._words_cache is not None:
                return self._words_cache
            dict_data = self.get_text("dict", clip=clip)
            oblique_lines: list[dict[str, Any]] = []
            non_oblique_bboxes: list[tuple[float, float, float, float]] = []
            for _blk in dict_data.get("blocks", ()):
                if _blk.get("type") != 0:
                    continue
                for _ln in _blk.get("lines", ()):
                    _d = _ln.get("dir", (1.0, 0.0))
                    # Every non-horizontal line (vertical axis titles as well as slanted text) is taken from the
                    # dict, which reads it in writing order, and becomes its own block. pdfplumber's word grouping
                    # assumes horizontal text: it would reverse bottom-to-top text and merge a tall vertical word
                    # into the rows of tick labels beside it, so the figure detector lost rotated axis titles.
                    if abs(_d[1]) > 0.05:
                        oblique_lines.append(_ln)
                    else:
                        non_oblique_bboxes.append(tuple(_ln.get("bbox", (0.0, 0.0, 0.0, 0.0))))
            raw_words = target.extract_words(
                x_tolerance=2.0,
                y_tolerance=2.0,
                keep_blank_chars=False,
                use_text_flow=False,
            ) or []
            if oblique_lines and raw_words:
                ob_bboxes = [tuple(_ln.get("bbox", (0.0, 0.0, 0.0, 0.0))) for _ln in oblique_lines]
                filtered_rw = []
                for _w in raw_words:
                    _cx = 0.5 * (float(_w["x0"]) + float(_w["x1"])) - dx
                    _cy = 0.5 * (float(_w["top"]) + float(_w["bottom"])) - dy
                    in_ob = any(b[0] - 0.5 <= _cx <= b[2] + 0.5 and b[1] - 0.5 <= _cy <= b[3] + 0.5 for b in ob_bboxes)
                    if in_ob:
                        in_norm = any(b[0] - 0.5 <= _cx <= b[2] + 0.5 and b[1] - 0.5 <= _cy <= b[3] + 0.5 for b in non_oblique_bboxes)
                        if not in_norm:
                            continue
                    filtered_rw.append(_w)
                raw_words = filtered_rw
            out: list[tuple] = []
            blocks_w: list[dict[str, Any]] = []
            if raw_words:
                # 1) Group words into horizontal bands by vertical overlap
                w_sorted = sorted(raw_words, key=lambda w: (float(w["top"]), float(w["x0"])))
                y_bands: list[list[dict[str, Any]]] = []
                band_bounds: list[list[float]] = []  # [y0, y1]
                for w in w_sorted:
                    wy0, wy1 = float(w["top"]), float(w["bottom"])
                    wh = max(1.0, wy1 - wy0)
                    wmid = 0.5 * (wy0 + wy1)
                    placed = False
                    for idx_b in range(len(y_bands) - 1, max(-1, len(y_bands) - 6), -1):
                        by0, by1 = band_bounds[idx_b]
                        bh = max(1.0, by1 - by0)
                        bmid = 0.5 * (by0 + by1)
                        ov = min(wy1, by1) - max(wy0, by0)
                        if ov >= 0.35 * min(wh, bh) or abs(wmid - bmid) <= 0.45 * max(wh, bh):
                            y_bands[idx_b].append(w)
                            band_bounds[idx_b][0] = min(by0, wy0)
                            band_bounds[idx_b][1] = max(by1, wy1)
                            placed = True
                            break
                    if not placed:
                        y_bands.append([w])
                        band_bounds.append([wy0, wy1])

                # 2) Split each horizontal band into its text rows, then each row into column/label line segments on
                # large x-gaps (rows first: a label between two rows must not bridge the gap of either)
                line_segs: list[tuple[tuple[float, float, float, float], list[dict[str, Any]]]] = []
                for band in y_bands:
                    for _, row in _rows_of(band):
                        cur: list[dict[str, Any]] = [row[0]]
                        for w in row[1:]:
                            prev = cur[-1]
                            lh = max(4.0, max(float(w["bottom"]) - float(w["top"]), float(prev["bottom"]) - float(prev["top"])))
                            gap = float(w["x0"]) - float(prev["x1"])
                            if gap > max(9.5, 1.3 * lh):
                                line_segs.extend(_rows_of(cur))
                                cur = [w]
                            else:
                                cur.append(w)
                        line_segs.extend(_rows_of(cur))

                # 3) Group line segments into blocks (matching PyMuPDF block_no / line_no semantics)
                line_segs.sort(key=lambda item: (item[0][1], item[0][0]))
                for bbox, seg_words in line_segs:
                    lx0, ly0, lx1, ly1 = bbox
                    lh = max(4.0, ly1 - ly0)
                    attached = False
                    for blk in reversed(blocks_w[-6:]):
                        bx0, by0, bx1, by1 = blk["bbox"]
                        vgap = ly0 - by1
                        horiz_ov = min(lx1, bx1) - max(lx0, bx0)
                        min_w = max(1.0, min(lx1 - lx0, bx1 - bx0))
                        if -0.3 * lh <= vgap <= 0.9 * lh and (horiz_ov > 0.25 * min_w or abs(lx0 - bx0) <= 20.0):
                            blk["lines"].append(seg_words)
                            blk["bbox"] = (min(bx0, lx0), min(by0, ly0), max(bx1, lx1), max(by1, ly1))
                            attached = True
                            break
                    if not attached:
                        blocks_w.append({"bbox": bbox, "lines": [seg_words]})

            # Each non-horizontal line is a block of its own, placed among the others by position (top, then left)
            # as PyMuPDF orders them. The detector grows a figure label by label in block order: a rotated axis
            # title listed last was only reached after the tick labels beside it had widened the box over it, when
            # it no longer sat beside the box (DocLayNet 1002.1987 p8).
            for _ln in oblique_lines:
                _txt = _clean_cid("".join(str(sp.get("text", "")) for sp in _ln.get("spans", ()))).strip()
                if _txt:
                    _bb = _ln.get("bbox", (0.0, 0.0, 0.0, 0.0))
                    ob_box = (float(_bb[0]) + dx, float(_bb[1]) + dy, float(_bb[2]) + dx, float(_bb[3]) + dy)
                    blocks_w.append({"bbox": ob_box, "oblique": _txt})
            # stable: horizontal blocks are already in this order
            blocks_w.sort(key=lambda blk: (blk["bbox"][1], blk["bbox"][0]))
            for bno, blk in enumerate(blocks_w):
                if "oblique" in blk:
                    x0, y0, x1, y1 = blk["bbox"]
                    for wno, tok in enumerate(blk["oblique"].split()):
                        out.append((x0 - dx, y0 - dy, x1 - dx, y1 - dy, tok, bno, 0, wno))
                    continue
                for lno, seg_words in enumerate(blk["lines"]):
                    for wno, w in enumerate(seg_words):
                        out.append((
                            float(w["x0"]) - dx,
                            float(w["top"]) - dy,
                            float(w["x1"]) - dx,
                            float(w["bottom"]) - dy,
                            _clean_cid(str(w.get("text", ""))),
                            bno,
                            lno,
                            wno,
                        ))
            if clip is None:
                self._words_cache = out
            return out

        if opt == "dict":
            if clip is None and self._dict_cache is not None:
                return self._dict_cache
            raw_chars = target.chars or []
            if (dx != 0.0 or dy != 0.0) and raw_chars:
                shifted = []
                for ch in raw_chars:
                    c2 = dict(ch)
                    c2["x0"] = float(ch.get("x0", 0.0)) - dx
                    c2["x1"] = float(ch.get("x1", 0.0)) - dx
                    c2["top"] = float(ch.get("top", 0.0)) - dy
                    c2["bottom"] = float(ch.get("bottom", 0.0)) - dy
                    shifted.append(c2)
                raw_chars = shifted
            d = _chars_to_dict(raw_chars, float(pp.width), float(pp.height))
            if clip is None:
                self._dict_cache = d
            return d

        return target.extract_text() or ""

    def get_drawings(self, *, extended: bool = False) -> list[dict[str, Any]]:
        if self._drawings_cache is None:
            pp = self._pp()
            shadings: list[Rect] = []
            clipped_entries = _extract_drawings_with_clips(pp, shadings)
            pr = self.rect
            self._shadings_cache = [r & pr for r in shadings if not (r & pr).is_empty]
            if clipped_entries is not None:
                pr = self.rect
                dx, dy = self._crop_offset(pp)
                if dx != 0.0 or dy != 0.0:
                    clipped_entries = [
                        (dr, cl) for dr, cl in clipped_entries
                        if not (Rect(dr["rect"]) & pr).is_empty
                    ]
                self._drawings_cache = clipped_entries
            else:
                out: list[tuple[dict[str, Any], Rect | None]] = []
                for r in pp.rects or []:
                    x0, y0, x1, y1 = float(r["x0"]), float(r["top"]), float(r["x1"]), float(r["bottom"])
                    rc = Rect(x0, y0, x1, y1)
                    has_stroke = bool(r.get("stroke", True)) and r.get("stroking_color") is not None
                    has_fill = bool(r.get("fill", False)) and r.get("non_stroking_color") is not None
                    if not has_stroke and not has_fill:
                        continue
                    kind = "fs" if (has_stroke and has_fill) else ("f" if has_fill else "s")
                    out.append(({
                        "type": kind,
                        "level": 0,
                        "rect": rc,
                        "items": [("re", rc, -1)],
                        "color": _norm_color(r.get("stroking_color")) if has_stroke else None,
                        "fill": _norm_color(r.get("non_stroking_color")) if has_fill else None,
                        "width": float(r.get("linewidth") or 0.5),
                        "fill_opacity": 1.0,
                        "stroke_opacity": 1.0,
                    }, None))
                for ln in pp.lines or []:
                    x0, y0, x1, y1 = float(ln["x0"]), float(ln["top"]), float(ln["x1"]), float(ln["bottom"])
                    rc = Rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
                    col = _norm_color(ln.get("stroking_color"))
                    if col is None:
                        continue
                    out.append(({
                        "type": "s",
                        "level": 0,
                        "rect": rc,
                        "items": [("l", Point(x0, y0), Point(x1, y1))],
                        "color": col,
                        "fill": None,
                        "width": float(ln.get("linewidth") or 0.5),
                        "fill_opacity": 1.0,
                        "stroke_opacity": 1.0,
                    }, None))
                for cv in pp.curves or []:
                    x0, y0, x1, y1 = float(cv["x0"]), float(cv["top"]), float(cv["x1"]), float(cv["bottom"])
                    rc = Rect(x0, y0, x1, y1)
                    has_stroke = bool(cv.get("stroke", True)) and cv.get("stroking_color") is not None
                    has_fill = bool(cv.get("fill", False)) and cv.get("non_stroking_color") is not None
                    if not has_stroke and not has_fill:
                        continue
                    kind = "fs" if (has_stroke and has_fill) else ("f" if has_fill else "s")
                    pts = cv.get("pts") or []
                    raw_path = cv.get("path") or []
                    has_bezier = any(op and op[0] in ("c", "v", "y") for op in raw_path)
                    items: list[tuple] = []
                    if has_bezier and len(pts) >= 4:
                        for idx_p in range(0, len(pts) - 1, 3):
                            seg = pts[idx_p : idx_p + 4]
                            while len(seg) < 4:
                                seg = list(seg) + [seg[-1]]
                            items.append((
                                "c",
                                Point(seg[0][0], seg[0][1]),
                                Point(seg[1][0], seg[1][1]),
                                Point(seg[2][0], seg[2][1]),
                                Point(seg[3][0], seg[3][1]),
                            ))
                    elif len(pts) >= 2:
                        for p1, p2 in zip(pts, pts[1:]):
                            items.append(("l", Point(p1[0], p1[1]), Point(p2[0], p2[1])))
                    else:
                        items.append(("re", rc, -1))
                    out.append(({
                        "type": kind,
                        "level": 0,
                        "rect": rc,
                        "items": items,
                        "color": _norm_color(cv.get("stroking_color")) if has_stroke else None,
                        "fill": _norm_color(cv.get("non_stroking_color")) if has_fill else None,
                        "width": float(cv.get("linewidth") or 0.5),
                        "fill_opacity": 1.0,
                        "stroke_opacity": 1.0,
                    }, None))
                self._drawings_cache = out

        if not extended:
            return [dict(dr) for dr, _ in self._drawings_cache]

        res: list[dict[str, Any]] = []
        active_clip: Rect | None = None
        for dr, clip_rc in self._drawings_cache:
            if clip_rc is not None:
                if active_clip is None or (
                    clip_rc.x0 != active_clip.x0
                    or clip_rc.y0 != active_clip.y0
                    or clip_rc.x1 != active_clip.x1
                    or clip_rc.y1 != active_clip.y1
                ):
                    res.append({"type": "clip", "level": 1, "scissor": Rect(clip_rc)})
                    active_clip = clip_rc
                d_copy = dict(dr)
                d_copy["level"] = 2
                res.append(d_copy)
            else:
                active_clip = None
                d_copy = dict(dr)
                d_copy["level"] = 0
                res.append(d_copy)
        return res

    def cluster_drawings(
        self,
        clip: Rect | None = None,
        drawings: list[dict[str, Any]] | None = None,
        x_tolerance: float = 3.0,
        y_tolerance: float = 3.0,
        final_filter: bool = True,
    ) -> list[Rect]:
        parea = self.rect if clip is None else Rect(clip)
        delta_x = float(x_tolerance)
        delta_y = float(y_tolerance)
        drs = self.get_drawings() if drawings is None else drawings

        def _are_neighbors(r1: Rect, r2: Rect) -> bool:
            r1x0, r1x1 = (r1.x0, r1.x1) if r1.x1 > r1.x0 else (r1.x1, r1.x0)
            r1y0, r1y1 = (r1.y0, r1.y1) if r1.y1 > r1.y0 else (r1.y1, r1.y0)
            r2x0, r2x1 = (r2.x0, r2.x1) if r2.x1 > r2.x0 else (r2.x1, r2.x0)
            r2y0, r2y1 = (r2.y0, r2.y1) if r2.y1 > r2.y0 else (r2.y1, r2.y0)
            return not (
                r1x1 < r2x0 - delta_x
                or r1x0 > r2x1 + delta_x
                or r1y1 < r2y0 - delta_y
                or r1y0 > r2y1 + delta_y
            )

        prects: list[Rect] = []
        seen: set[tuple[float, float, float, float]] = set()
        for d in drs:
            if "rect" not in d:
                continue
            rc = Rect(d["rect"])
            if rc.x0 >= parea.x0 and rc.x1 <= parea.x1 and rc.y0 >= parea.y0 and rc.y1 <= parea.y1:
                key = (rc.x0, rc.y0, rc.x1, rc.y1)
                if key not in seen:
                    seen.add(key)
                    prects.append(rc)

        prects.sort(key=lambda r: (r.y1, r.x0))
        new_rects: list[Rect] = []
        while prects:
            r = Rect(prects[0])
            repeat = True
            while repeat:
                repeat = False
                for i in range(len(prects) - 1, 0, -1):
                    if _are_neighbors(prects[i], r):
                        p = prects[i]
                        r = Rect(min(r.x0, p.x0), min(r.y0, p.y0), max(r.x1, p.x1), max(r.y1, p.y1))
                        del prects[i]
                        repeat = True
            new_rects.append(r)
            del prects[0]

        dedup: list[Rect] = []
        seen_out: set[tuple[float, float, float, float]] = set()
        for r in new_rects:
            k = (r.x0, r.y0, r.x1, r.y1)
            if k not in seen_out:
                seen_out.add(k)
                dedup.append(r)
        dedup.sort(key=lambda r: (r.y1, r.x0))
        if not final_filter:
            return dedup
        return [r for r in dedup if r.width > delta_x and r.height > delta_y]

    def find_tables(self, *, clip: Rect | None = None, **kwargs: Any) -> _CompatTableFinder:
        pp = self._pp()
        dx, dy = self._crop_offset(pp)
        if clip is not None:
            pr = self.rect
            c = Rect(clip) & pr
            if c.is_empty:
                return _CompatTableFinder([])
            target = pp.crop((c.x0 + dx, c.y0 + dy, c.x1 + dx, c.y1 + dy))
        else:
            target = pp
        try:
            found = target.find_tables() or []
        except Exception:
            return _CompatTableFinder([])
        def _sh(bb):
            return (float(bb[0]) - dx, float(bb[1]) - dy, float(bb[2]) - dx, float(bb[3]) - dy)
        out: list[_CompatTable] = []
        for t in found:
            t_rows = getattr(t, "rows", None) or []
            rows = len(t_rows)
            cols = len(t.columns) if getattr(t, "columns", None) else 0
            if rows < 2 or cols < 2:
                continue
            # Reject empty chart/facet grids that pdfplumber detects as tables (Native PyMuPDF ignores them)
            try:
                ext = t.extract() or []
                non_empty = sum(1 for row in ext for cell in row if cell and str(cell).strip())
                if non_empty < 2:
                    continue
            except Exception:
                pass
            cells_out = [_sh(c) for c in (getattr(t, "cells", None) or []) if c is not None]
            row_objs = [
                _CompatTableRow(
                    _sh(r.bbox),
                    [_sh(c) if c is not None else None for c in (getattr(r, "cells", None) or [])],
                )
                for r in t_rows
            ]
            out.append(_CompatTable(_sh(t.bbox), rows, cols, cells=cells_out, row_objs=row_objs))
        return _CompatTableFinder(out)

    def _xobject_name_to_xref(self) -> dict[str, int]:
        mapping: dict[str, int] = {}
        try:
            pypdf_page = self.parent._reader.pages[self.number]
            res = pypdf_page.get("/Resources")
            if res is None:
                return mapping
            res = res.get_object()
            xobjs = res.get("/XObject")
            if xobjs is None:
                return mapping
            xobjs = xobjs.get_object()
            for k, ref in xobjs.items():
                name = str(k).lstrip("/")
                if hasattr(ref, "idnum"):
                    mapping[name] = int(ref.idnum)
        except Exception:
            pass
        return mapping

    def get_images(self, *, full: bool = False) -> list[tuple]:
        xmap = self._xobject_name_to_xref()
        return [(xref, 0, 0, 0, 8, "", "", name, "") for name, xref in xmap.items()]

    def get_image_info(self, *, xrefs: bool = False) -> list[dict[str, Any]]:
        pp = self._pp()
        dx, dy = self._crop_offset(pp)
        xmap = self._xobject_name_to_xref() if xrefs else {}
        out: list[dict[str, Any]] = []
        for im in pp.images or []:
            x0 = float(im["x0"]) - dx
            y0 = float(im["top"]) - dy
            x1 = float(im["x1"]) - dx
            y1 = float(im["bottom"]) - dy
            srcsize = im.get("srcsize") or (int(round(x1 - x0)), int(round(y1 - y0)))
            w = int(srcsize[0] or 0)
            h = int(srcsize[1] or 0)
            name = str(im.get("name") or "").lstrip("/")
            xref = 0
            if xrefs:
                st = im.get("stream")
                objid = getattr(st, "objid", None) if st is not None else None
                if isinstance(objid, int) and objid > 0:
                    xref = objid
                else:
                    xref = xmap.get(name, 0)
                if xref:
                    self.parent._xref_page.setdefault(xref, self.number)
            out.append({
                "number": len(out),
                "bbox": (x0, y0, x1, y1),
                "width": w,
                "height": h,
                "xref": xref,
                "transform": (x1 - x0, 0.0, 0.0, y1 - y0, x0, y0),
            })
        # Shadings, as MuPDF lists them: an image with no xref covering the painted area
        if self._shadings_cache is None:
            self.get_drawings()
        for r in self._shadings_cache or ():
            out.append({
                "number": len(out),
                "bbox": (r.x0, r.y0, r.x1, r.y1),
                "width": max(1, int(round(r.width))),
                "height": max(1, int(round(r.height))),
                "xref": 0,
                "transform": (r.width, 0.0, 0.0, r.height, r.x0, r.y0),
            })
        return out

    def get_pixmap(
        self,
        *,
        matrix: Matrix | None = None,
        clip: Rect | None = None,
        alpha: bool = False,
        dpi: float | None = None,
    ) -> Pixmap:
        zoom = float(dpi) / 72.0 if dpi else (float(matrix.a) if matrix is not None else 1.0)
        zoom = max(0.1, zoom)
        pr = self.rect
        dpi_int = max(36, int(zoom * 72.0 + 1e-6))
        full_w = int(math.ceil(pr.width * (dpi_int / 72.0)))
        full_h = int(math.ceil(pr.height * (dpi_int / 72.0)))
        full_fits = (
            full_w <= PDFTOPPM_MAX_DIM
            and full_h <= PDFTOPPM_MAX_DIM
            and (full_w * full_h) <= PDFTOPPM_MAX_PIXELS
        )
        if clip is not None:
            c = Rect(clip) & pr
            if c.is_empty:
                bg = (255, 255, 255, 255) if alpha else (255, 255, 255)
                return Pixmap(Image.new("RGBA" if alpha else "RGB", (1, 1), bg))
            if not full_fits:
                cropped = self.parent._render_clip_pil(self.number, dpi_int, pr, c)
                return Pixmap(cropped.convert("RGBA") if alpha else cropped)
            full_img = self.parent._render_page_pil(self.number, zoom)
            sx = full_img.width / max(1e-6, pr.width)
            sy = full_img.height / max(1e-6, pr.height)
            x0 = max(0, int(math.floor(c.x0 * sx)))
            y0 = max(0, int(math.floor(c.y0 * sy)))
            x1 = min(full_img.width, int(math.ceil(c.x1 * sx)))
            y1 = min(full_img.height, int(math.ceil(c.y1 * sy)))
            cropped = full_img.crop((x0, y0, max(x0 + 1, x1), max(y0 + 1, y1)))
            return Pixmap(cropped.convert("RGBA") if alpha else cropped)
        full_img = self.parent._render_page_pil(self.number, zoom)
        return Pixmap(full_img.convert("RGBA") if alpha else full_img.copy())


_PDFMINER_DEBUG_MUTED = False


def _noop(*_args: Any, **_kwargs: Any) -> None:
    return None


def _mute_pdfminer_debug() -> None:
    """Make pdfminer's per-token `log.debug(...)` calls free when DEBUG logging is off.

    pdfminer logs every token it parses at DEBUG level: millions of calls on a dense page. Even when nothing is
    printed, each call still pays for a method call plus a level check (about 7% of the fallback engine's time).
    This rebinds `debug` to a no-op on pdfminer's own loggers only, and only on those for which DEBUG is not
    enabled at that point, so turning on DEBUG logging before the first PDF is opened still shows everything.
    No output of pdfminer changes: only log calls that would have been discarded are skipped.
    """
    global _PDFMINER_DEBUG_MUTED
    if _PDFMINER_DEBUG_MUTED:
        return
    _PDFMINER_DEBUG_MUTED = True
    import logging

    try:
        import pdfminer.pdfinterp  # noqa: F401  (imports the parser, page, font and type modules with it)
        import pdfplumber  # noqa: F401
    except Exception:
        return
    for name in list(logging.root.manager.loggerDict):
        if name != "pdfminer" and not name.startswith("pdfminer."):
            continue
        logger = logging.getLogger(name)
        if not logger.isEnabledFor(logging.DEBUG):
            logger.debug = _noop  # type: ignore[method-assign]


class Document:
    """pypdf + pdfplumber + pdftoppm backed drop-in replacement for `pymupdf.Document`."""

    def __init__(self, path: str | Path | None = None) -> None:
        from pypdf import PdfReader, PdfWriter

        # Absolute, so pdftoppm/pdfimages never read a file named like an option ("-mono") as one.
        self._path = Path(path).resolve() if path is not None else None
        self._reader: Any = PdfReader(str(self._path)) if self._path is not None else None
        self._needs_pass = False
        if self._reader is not None and self._reader.is_encrypted:
            # Match PyMuPDF: try the empty user password so owner-password-only PDFs (e.g. copy/print
            # restricted papers that open without a prompt) are accepted; pypdf leaves is_encrypted True.
            try:
                self._needs_pass = not bool(self._reader.decrypt(""))
            except Exception:
                self._needs_pass = True
        self._writer: Any = PdfWriter() if self._path is None else None
        self._plumber: Any = None
        self._pages_cache: dict[int, Page] = {}
        self._render_cache: dict[tuple[int, int], Image.Image] = {}
        # xref -> index of a page that shows the image (filled by get_image_info), for decoding with pdfimages
        self._xref_page: dict[int, int] = {}
        self._pdfimages_cache: dict[int, dict[int, Image.Image]] = {}
        self._page_labels_cache: list[str] | None = None
        self._toc_to_write: list[list[Any]] = []

    @property
    def needs_pass(self) -> bool:
        return self._needs_pass

    def __len__(self) -> int:
        if self._reader is not None:
            return len(self._reader.pages)
        return len(self._writer.pages) if self._writer is not None else 0

    def __getitem__(self, idx: int) -> Page:
        n = len(self)
        if idx < 0:
            idx += n
        if idx < 0 or idx >= n:
            raise IndexError(f"Page index {idx} out of range (0..{n - 1})")
        if idx not in self._pages_cache:
            self._pages_cache[idx] = Page(self, idx)
        return self._pages_cache[idx]

    def __enter__(self) -> Document:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        if self._plumber is not None:
            try:
                self._plumber.close()
            except Exception:
                pass
            self._plumber = None
        if self._reader is not None:
            try:
                if hasattr(self._reader, "close"):
                    self._reader.close()
            except Exception:
                pass
            self._reader = None
        if self._writer is not None:
            try:
                if hasattr(self._writer, "close"):
                    self._writer.close()
            except Exception:
                pass
            self._writer = None
        self._render_cache.clear()
        self._pages_cache.clear()
        self._pdfimages_cache.clear()
        self._xref_page.clear()
        self._page_labels_cache = None
        self._toc_to_write.clear()

    def _get_plumber_page(self, index: int):
        if self._plumber is None:
            if self._path is None:
                raise RuntimeError("Cannot read page geometry from an unsaved write-only PDF.")
            import pdfplumber

            _mute_pdfminer_debug()
            self._plumber = pdfplumber.open(str(self._path))
        raw = self._plumber.pages[index]
        cb = getattr(raw, "cropbox", None)
        mb = getattr(raw, "bbox", None)
        if cb and mb and len(cb) == 4 and len(mb) == 4:
            cx0 = max(float(mb[0]), float(cb[0]))
            cy0 = max(float(mb[1]), float(cb[1]))
            cx1 = min(float(mb[2]), float(cb[2]))
            cy1 = min(float(mb[3]), float(cb[3]))
            if (
                cx1 - cx0 > 1.0
                and cy1 - cy0 > 1.0
                and (
                    abs(cx0 - float(mb[0])) > 0.5
                    or abs(cy0 - float(mb[1])) > 0.5
                    or abs(cx1 - float(mb[2])) > 0.5
                    or abs(cy1 - float(mb[3])) > 0.5
                )
            ):
                return raw.crop((cx0, cy0, cx1, cy1))
        return raw

    def _get_page_label(self, index: int) -> str:
        if self._page_labels_cache is None:
            try:
                self._page_labels_cache = list(self._reader.page_labels) if self._reader is not None else []
            except Exception:
                self._page_labels_cache = []
        if 0 <= index < len(self._page_labels_cache):
            return str(self._page_labels_cache[index] or "")
        return ""

    def get_page_labels(self) -> list[dict[str, Any]]:
        if self._reader is None:
            return []
        try:
            root = self._reader.trailer.get("/Root")
            if root is None:
                return []
            root = root.get_object()
            pl = root.get("/PageLabels")
            if pl is None:
                return []
            pl = pl.get_object()
            nums = pl.get("/Nums")
            if not nums:
                return []
            rules = []
            for i in range(0, len(nums), 2):
                rules.append({"startpage": int(nums[i])})
            return rules
        except Exception:
            return []

    def get_toc(self, *, simple: bool = True) -> list[list[Any]]:
        if self._reader is None:
            return []
        try:
            outline = self._reader.outline
        except Exception:
            return []
        if not outline:
            return []

        entries: list[list[Any]] = []

        def _walk(items: list[Any], level: int) -> None:
            for item in items:
                if isinstance(item, list):
                    _walk(item, level + 1)
                else:
                    try:
                        title = str(getattr(item, "title", "") or item.get("/Title", ""))
                        p_idx = self._reader.get_destination_page_number(item)
                        if p_idx is not None and p_idx >= 0:
                            entries.append([level, title, int(p_idx) + 1])
                    except Exception:
                        continue

        _walk(outline, 1)
        return entries

    def xref_get_key(self, xref: int, key: str) -> tuple[str, str]:
        if self._reader is None:
            return ("null", "null")
        try:
            from pypdf.generic import IndirectObject

            obj = self._reader.get_object(IndirectObject(xref, 0, self._reader))
            if not isinstance(obj, dict):
                return ("null", "null")
            pdf_key = f"/{key.lstrip('/')}"
            raw = obj.raw_get(pdf_key) if hasattr(obj, "raw_get") else obj.get(pdf_key)
            if raw is None:
                return ("null", "null")
            if isinstance(raw, IndirectObject):
                return ("xref", f"{raw.idnum} {raw.generation} R")
            return ("int" if isinstance(raw, int) else "name", str(raw))
        except Exception:
            return ("null", "null")

    def _decode_xref_image(self, xref: int) -> Image.Image:
        from pypdf.generic import IndirectObject

        obj = self._reader.get_object(IndirectObject(xref, 0, self._reader))
        try:
            decl_w = int(obj.get("/Width", 0))
            decl_h = int(obj.get("/Height", 0))
        except (TypeError, ValueError):
            decl_w, decl_h = 0, 0
        if decl_w > 0 and decl_h > 0 and (decl_w * decl_h) > PDFIMAGES_MAX_PIXELS:
            raise ValueError(
                f"Refusing oversized PDF image xref={xref} ({decl_w}x{decl_h} > {PDFIMAGES_MAX_PIXELS:,} px limit)"
            )
        filters = obj.get("/Filter")
        filters = [str(f) for f in filters] if isinstance(filters, list) else [str(filters)]
        poppler_only = any(f in _POPPLER_ONLY_FILTERS for f in filters)
        if poppler_only:
            # Pillow may "succeed" on these with a corrupt image (libtiff only warns) or decode an oversized image
            # that pdfimages intentionally refused, so never fall through to Pillow for Poppler-only codecs.
            decoded = self._decode_with_pdfimages(xref)
            if decoded is None:
                raise ValueError(f"Cannot decode image xref={xref} ({', '.join(filters)}) without pdfimages")
            return _pil_to_mode(decoded)
        raw = obj.get_data()
        oversized_err: ValueError | None = None
        try:
            with Image.open(io.BytesIO(raw)) as im:
                if im.width <= 0 or im.height <= 0 or (im.width * im.height) > PDFIMAGES_MAX_PIXELS:
                    oversized_err = ValueError(
                        f"Refusing oversized PDF image xref={xref} "
                        f"({im.width}x{im.height} > {PDFIMAGES_MAX_PIXELS:,} px limit)"
                    )
                else:
                    im_copy = im.copy()
                    if im_copy.mode == "CMYK":
                        # Adobe APP14 CMYK/YCCK JPEGs store inverted channels; in PDF,
                        # unless /Decode explicitly specifies inverted [1 0 ...], invert
                        # before RGB conversion so 0% ink maps to white (255,255,255).
                        dec = obj.get("/Decode")
                        try:
                            dec_vals = [float(v) for v in dec] if dec is not None else None
                        except Exception:
                            dec_vals = None
                        is_inv_decode = (
                            dec_vals is not None
                            and len(dec_vals) >= 8
                            and dec_vals[0] > dec_vals[1]
                        )
                        if not is_inv_decode:
                            im_copy = im_copy.point(lambda v: 255 - v)
                    return _pil_to_mode(im_copy)
        except Image.DecompressionBombError as exc:
            oversized_err = ValueError(f"Refusing oversized PDF image xref={xref}")
            oversized_err.__cause__ = exc
        except Exception:
            pass
        if oversized_err is not None:
            raise oversized_err
        if decl_w <= 0 or decl_h <= 0:
            raise ValueError(f"Cannot decode image xref={xref}")
        return _pil_to_mode(_raw_pdf_image(obj, raw, decl_w, decl_h))

    def _decode_with_pdfimages(self, xref: int) -> Image.Image | None:
        """Decode image `xref` with Poppler's pdfimages, on the page get_image_info last saw it on (None if unknown)."""
        index = self._xref_page.get(xref)
        pdfimages = shutil.which("pdfimages")
        if index is None or pdfimages is None or self._path is None:
            return None
        if index not in self._pdfimages_cache:
            if len(self._pdfimages_cache) >= 2:
                self._pdfimages_cache.pop(next(iter(self._pdfimages_cache)))
            self._pdfimages_cache[index] = self._pdfimages_page(pdfimages, index + 1)
        return self._pdfimages_cache[index].get(xref)

    def _pdfimages_page(self, pdfimages: str, pno: int) -> dict[int, Image.Image]:
        """Every image XObject of page `pno` that Pillow cannot decode itself, by xref, decoded by pdfimages."""
        page_args = ["-f", str(pno), "-l", str(pno)]
        try:
            listing = subprocess.run(
                [pdfimages, "-list", *page_args, str(self._path)],
                check=True, capture_output=True, text=True, timeout=PDFIMAGES_TIMEOUT_S,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return {}
        # columns: page num type width height color comp bpc enc interp object ID ...; num = output file number
        wanted: dict[int, int] = {}
        for row in listing.splitlines()[2:]:
            cols = row.split()
            if len(cols) < 5 or not cols[0].isdigit():
                continue
            # Every listed image (masks too) is decoded by the export below: refuse the page if any is oversized.
            if not (cols[3].isdigit() and cols[4].isdigit()) or int(cols[3]) * int(cols[4]) > PDFIMAGES_MAX_PIXELS:
                return {}
            if len(cols) >= 11 and cols[2] == "image" and cols[8] in ("ccitt", "jbig2", "jpx"):
                if cols[1].isdigit() and cols[10].isdigit():
                    wanted.setdefault(int(cols[10]), int(cols[1]))
        if not wanted:
            return {}
        out: dict[int, Image.Image] = {}
        with tempfile.TemporaryDirectory(prefix="luka_pim_") as td:
            prefix = str(Path(td) / "img")
            try:
                subprocess.run(
                    [pdfimages, "-png", "-j", *page_args, str(self._path), prefix],  # -j: JPEGs copied, not re-encoded
                    check=True, capture_output=True, timeout=PDFIMAGES_TIMEOUT_S,
                )
            except (OSError, subprocess.SubprocessError):
                return {}
            for obj_id, num in wanted.items():
                png = Path(f"{prefix}-{num:03d}.png")
                if png.is_file():
                    with Image.open(png) as im:
                        out[obj_id] = im.copy()
        return out

    def _run_pdftoppm(
        self,
        index: int,
        dpi_int: int,
        crop_px: tuple[int, int, int, int] | None = None,
    ) -> Image.Image:
        if self._path is None:
            raise RuntimeError("Cannot render an unsaved PDF document.")
        pdftoppm = shutil.which("pdftoppm")
        if not pdftoppm:
            raise RuntimeError("pdftoppm not found on PATH (required for rendering without PyMuPDF).")
        pno = index + 1
        # -cropbox: pdftoppm renders the MediaBox by default, but page coordinates here (like PyMuPDF's)
        # are relative to the CropBox, so clips and figure crops would be offset and mis-scaled otherwise.
        cmd = [pdftoppm, "-png", "-cropbox", "-r", str(dpi_int)]
        if crop_px is not None:
            x0, y0, w, h = crop_px
            cmd.extend(["-x", str(x0), "-y", str(y0), "-W", str(w), "-H", str(h)])
        cmd.extend(["-f", str(pno), "-l", str(pno), "-singlefile", str(self._path)])
        with tempfile.TemporaryDirectory(prefix="luka_ppm_") as td:
            out_prefix = str(Path(td) / "page")
            try:
                subprocess.run(
                    [*cmd, out_prefix],
                    check=True,
                    capture_output=True,
                    timeout=PDFTOPPM_TIMEOUT_S,
                )
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(
                    f"pdftoppm did not finish rendering page {pno} within {PDFTOPPM_TIMEOUT_S:g} s; the process was stopped."
                ) from exc
            png_path = Path(f"{out_prefix}.png")
            with Image.open(png_path) as im:
                return im.convert("RGB")

    def _render_clip_pil(self, index: int, dpi_int: int, page_rect: Rect, clip: Rect) -> Image.Image:
        """Render only `clip` via pdftoppm -x/-y/-W/-H so large/high-DPI pages never rasterize the full sheet."""
        clip_dpi = _clamp_dpi_for_rect(clip.width, clip.height, dpi_int)
        scale = clip_dpi / 72.0
        full_w = max(1, int(math.ceil(page_rect.width * scale)))
        full_h = max(1, int(math.ceil(page_rect.height * scale)))
        x0 = max(0, min(full_w - 1, int(math.floor(clip.x0 * scale))))
        y0 = max(0, min(full_h - 1, int(math.floor(clip.y0 * scale))))
        x1 = max(x0 + 1, min(full_w, int(math.ceil(clip.x1 * scale))))
        y1 = max(y0 + 1, min(full_h, int(math.ceil(clip.y1 * scale))))
        w = min(PDFTOPPM_MAX_DIM, x1 - x0)
        h = min(PDFTOPPM_MAX_DIM, y1 - y0)
        return self._run_pdftoppm(index, clip_dpi, crop_px=(x0, y0, w, h))

    def _page_size_pt(self, index: int) -> tuple[float, float] | None:
        """Fast page (width, height) in points from pypdf (avoids opening pdfplumber just to clamp render DPI)."""
        if self._reader is None or not (0 <= index < len(self._reader.pages)):
            return None
        try:
            pg = self._reader.pages[index]
            box = getattr(pg, "cropbox", None) or getattr(pg, "mediabox", None)
            if box is None:
                return None
            w = abs(float(box.right) - float(box.left))
            h = abs(float(box.top) - float(box.bottom))
            if w > 0.0 and h > 0.0:
                return (w, h)
        except Exception:
            return None
        return None

    def _render_page_pil(self, index: int, zoom: float) -> Image.Image:
        # Round the resolution down (pdftoppm takes whole dpi): a zoom clamped to the render-size limit (image_ops.
        # compute_safe_render_zoom) rounded up rendered past that limit. Whole-dpi zooms (150, 180, 300) are unchanged.
        dpi_int = max(36, int(zoom * 72.0 + 1e-6))
        size_pt = self._page_size_pt(index)
        if size_pt is not None:
            dpi_int = _clamp_dpi_for_rect(size_pt[0], size_pt[1], dpi_int)
        key = (index, dpi_int)
        if key in self._render_cache:
            return self._render_cache[key]
        rendered = self._run_pdftoppm(index, dpi_int)
        if len(self._render_cache) >= 4:
            self._render_cache.pop(next(iter(self._render_cache)))
        self._render_cache[key] = rendered
        return rendered

    def insert_pdf(
        self,
        src: Document,
        *,
        from_page: int = 0,
        to_page: int = -1,
        links: bool = True,
        annots: bool = True,
    ) -> None:
        if self._writer is None or src._reader is None:
            raise RuntimeError("insert_pdf requires a writable destination and readable source document.")
        total = len(src._reader.pages)
        end = total - 1 if to_page < 0 else min(total - 1, int(to_page))
        start = max(0, int(from_page))
        if end < start:
            return
        # Annotations (and article beads) can point at other pages, and a plain `add_page` copies everything they
        # reach: one page may drag in the images of the whole book. `append` keeps only links whose target page is
        # copied too (as PyMuPDF does); without links or annotations, keep only the page's own visible content.
        if links or annots:
            self._writer.append(src._reader, pages=(start, end + 1), import_outline=False)
            return
        for idx in range(start, end + 1):
            self._writer.add_page(src._reader.pages[idx], excluded_keys=("/Annots", "/B"))

    def set_toc(self, toc: list[list[Any]]) -> None:
        self._toc_to_write = list(toc or [])

    def save(self, filename: str | Path, **kwargs: Any) -> None:
        if self._writer is None:
            raise RuntimeError("save() is only supported on writable Document instances.")
        if self._toc_to_write:
            parent_stack: list[tuple[int, Any]] = []
            max_idx = max(0, len(self._writer.pages) - 1)
            for item in self._toc_to_write:
                try:
                    lvl = max(1, int(item[0]))
                    title = str(item[1])
                    p_idx = max(0, min(max_idx, int(item[2]) - 1))
                    while parent_stack and parent_stack[-1][0] >= lvl:
                        parent_stack.pop()
                    parent = parent_stack[-1][1] if parent_stack else None
                    bm = self._writer.add_outline_item(title, p_idx, parent=parent)
                    parent_stack.append((lvl, bm))
                except Exception:
                    continue
        with Path(filename).open("wb") as fh:
            self._writer.write(fh)


def open(filename: str | Path | None = None, *args: Any, **kwargs: Any) -> Document:  # noqa: A001
    return Document(filename)
