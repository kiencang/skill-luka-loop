"""Tests of the optional figure-label translation step (scripts/translate_figure.py, Bước 2.5 in SKILL.md).

The path, spec and box checks run everywhere: they happen before OpenCV is imported. The end-to-end scenarios
(OCR an English label, erase it, draw the Vietnamese one) need Tesseract, OpenCV, pytesseract and a
Vietnamese-capable font; CI installs them, a machine without them skips those tests.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS / "luka"))

import figure_translator as ft  # noqa: E402


def _has_font() -> bool:
    try:
        ft._resolve_font_path("regular")
        ft._resolve_font_path("bold")
    except FileNotFoundError:
        return False
    return True


HAS_DEPS = (
    all(importlib.util.find_spec(m) is not None for m in ("cv2", "numpy", "PIL", "pytesseract"))
    and bool(shutil.which("tesseract"))
    and _has_font()
)


class _Workspace(unittest.TestCase):
    """Fresh agent working directory; runs translate_figure.py the way SKILL.md does."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self._tmp.name)
        (self.ws / "work" / "assets").mkdir(parents=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "translate_figure.py"), *args],
            cwd=self.ws,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            timeout=300,
        )


class BoxAndRotationTests(unittest.TestCase):
    def test_normalized_box_is_scaled_to_pixels(self) -> None:
        self.assertEqual(ft._resolve_box_px([0.1, 0.2, 0.5, 0.6], 1000, 500), (100, 100, 500, 300))

    def test_pixel_box_is_kept_and_clamped_to_the_image(self) -> None:
        self.assertEqual(ft._resolve_box_px([10, 20, 300, 2000], 200, 400), (10, 20, 200, 400))

    def test_empty_or_malformed_box_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            ft._resolve_box_px([50, 50, 50, 80], 200, 200)
        with self.assertRaises(ValueError):
            ft._resolve_box_px([1, 2, 3], 200, 200)

    def test_rotation_accepts_right_angles_only(self) -> None:
        self.assertEqual(ft._validate_rotation(450), 90)
        with self.assertRaises(ValueError):
            ft._validate_rotation(45)


class CliGuardTests(_Workspace):
    def test_check_reports_json_and_exit_code_matches_ok(self) -> None:
        proc = self.run_cli("check")
        status = json.loads(proc.stdout)
        self.assertEqual(proc.returncode == 0, status["ok"], proc.stderr)
        if not status["ok"]:
            self.assertTrue(status["missing"])

    def test_ocr_refuses_an_image_outside_the_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as other:
            outside = Path(other) / "fig.png"
            outside.write_bytes(b"not really a png")
            proc = self.run_cli("ocr", "--img", str(outside), "--out", "work/fig_ocr.json")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Path traversal blocked", proc.stderr)
        self.assertFalse((self.ws / "work" / "fig_ocr.json").exists())

    def test_apply_refuses_an_image_outside_the_workspace(self) -> None:
        (self.ws / "work" / "fig_spec.json").write_text('{"items": []}', encoding="utf-8")
        with tempfile.TemporaryDirectory() as other:
            outside = Path(other) / "fig.png"
            outside.write_bytes(b"not really a png")
            proc = self.run_cli(
                "apply", "--img", str(outside), "--spec", "work/fig_spec.json", "--out", "work/assets/fig_vi.png"
            )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Path traversal blocked", proc.stderr)
        self.assertFalse((self.ws / "work" / "assets" / "fig_vi.png").exists())

    def test_apply_rejects_a_spec_that_is_not_an_object(self) -> None:
        (self.ws / "work" / "assets" / "fig.png").write_bytes(b"not really a png")
        (self.ws / "work" / "fig_spec.json").write_text("[]", encoding="utf-8")
        proc = self.run_cli(
            "apply", "--img", "work/assets/fig.png", "--spec", "work/fig_spec.json", "--out", "work/assets/fig_vi.png"
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("must be a JSON object", proc.stderr)

    def test_apply_rejects_a_spec_rotation_that_is_not_a_right_angle(self) -> None:
        (self.ws / "work" / "assets" / "fig.png").write_bytes(b"not really a png")
        (self.ws / "work" / "fig_spec.json").write_text('{"rotate": 45, "items": []}', encoding="utf-8")
        proc = self.run_cli(
            "apply", "--img", "work/assets/fig.png", "--spec", "work/fig_spec.json", "--out", "work/assets/fig_vi.png"
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("Invalid --rotate", proc.stderr)


@unittest.skipUnless(HAS_DEPS, "needs Tesseract, OpenCV, pytesseract and a Vietnamese-capable font")
class EndToEndTests(_Workspace):
    LABEL = "Blood pressure"

    def _make_figure(self, rotate_source: int = 0) -> Path:
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (640, 220), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.rectangle([20, 150, 620, 200], fill=(30, 64, 175))
        draw.text((60, 40), self.LABEL, font=ImageFont.truetype(ft._resolve_font_path("bold"), 44), fill=(0, 0, 0))
        if rotate_source:
            img = img.rotate(rotate_source, expand=True)  # counter-clockwise, as a sideways figure in a PDF
        path = self.ws / "work" / "assets" / "fig.png"
        img.save(path)
        return path

    def _ocr(self, img: str, out: str, *extra: str) -> dict:
        proc = self.run_cli("ocr", "--img", img, "--out", out, *extra)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads((self.ws / out).read_text(encoding="utf-8"))

    def _label_line(self, ocr: dict) -> dict:
        hits = [ln for ln in ocr["lines"] if "Blood" in ln["text"]]
        self.assertTrue(hits, f"OCR did not find the label: {[ln['text'] for ln in ocr['lines']]}")
        return hits[0]

    def test_ocr_then_apply_replaces_the_english_label(self) -> None:
        self._make_figure()
        ocr = self._ocr("work/assets/fig.png", "work/fig_ocr.json")
        self.assertEqual(ocr["image_size"], [640, 220])
        line = self._label_line(ocr)
        self.assertEqual(line["fg_mode"], "dark_on_light")

        spec = {"items": [{"erase_box": line["box"], "text": "Huyết áp", "weight": "bold"}]}
        (self.ws / "work" / "fig_spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        proc = self.run_cli(
            "apply", "--img", "work/assets/fig.png", "--spec", "work/fig_spec.json", "--out", "work/assets/fig_vi.png"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        from PIL import Image

        with Image.open(self.ws / "work" / "assets" / "fig_vi.png") as out:
            self.assertEqual(out.size, (640, 220))
            self.assertEqual(out.convert("RGB").getpixel((320, 175)), (30, 64, 175), "bar outside the label changed")
        after = self._ocr("work/assets/fig_vi.png", "work/fig_vi_ocr.json")
        self.assertFalse([ln for ln in after["lines"] if "Blood" in ln["text"]], "English label still readable")

    def test_white_label_in_a_coloured_pill_is_read_and_replaced_in_white(self) -> None:
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (700, 200), (255, 255, 255))
        pill = Image.new("RGB", (420, 60))
        for x in range(420):  # left-to-right gradient, like the badges in clinical guideline figures
            ImageDraw.Draw(pill).line([(x, 0), (x, 59)], fill=(150 - x // 8, 110 + x // 10, 190))
        mask = Image.new("L", (420, 60), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, 419, 59], radius=30, fill=255)
        img.paste(pill, (140, 70), mask)
        draw = ImageDraw.Draw(img)
        draw.text((175, 79), "Final diagnosis", font=ImageFont.truetype(ft._resolve_font_path("bold"), 34), fill=(255, 255, 255))
        draw.text((20, 10), "Further investigations", font=ImageFont.truetype(ft._resolve_font_path("regular"), 22), fill=(0, 0, 0))
        img.save(self.ws / "work" / "assets" / "fig.png")

        ocr = self._ocr("work/assets/fig.png", "work/fig_ocr.json")
        hits = [ln for ln in ocr["lines"] if "Final" in ln["text"]]
        self.assertTrue(hits, f"OCR missed the white label: {[ln['text'] for ln in ocr['lines']]}")
        self.assertEqual(hits[0]["fg_mode"], "light_on_dark")

        # The agent's box overlaps the white page at the pill's rounded ends; no erase_mode or colour is given.
        spec = {"items": [{"erase_box": [120, 62, 580, 138], "text": "Chẩn đoán cuối cùng", "weight": "bold", "align": "center"}]}
        (self.ws / "work" / "fig_spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        proc = self.run_cli(
            "apply", "--img", "work/assets/fig.png", "--spec", "work/fig_spec.json", "--out", "work/assets/fig_vi.png"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        with Image.open(self.ws / "work" / "assets" / "fig_vi.png") as out:
            px = out.convert("RGB")
            self.assertEqual(px.getpixel((125, 100)), (255, 255, 255), "page around the pill was repainted")
            r, g, b = px.getpixel((160, 125))
            self.assertLess(min(r, g, b), 230, "pill colour was wiped near its edge")
            text_px = [px.getpixel((x, y)) for x in range(180, 520) for y in range(85, 115)]
            self.assertTrue(any(min(p) > 235 for p in text_px), "the Vietnamese label was not drawn in white")
        after = self._ocr("work/assets/fig_vi.png", "work/fig_vi_ocr.json")
        self.assertFalse([ln for ln in after["lines"] if "Final" in ln["text"]], "English label still readable")

    def test_rotate_reads_a_sideways_label_and_turns_the_output_upright(self) -> None:
        self._make_figure(rotate_source=90)
        ocr = self._ocr("work/assets/fig.png", "work/fig_ocr.json", "--rotate", "90")
        self.assertEqual((ocr["rotate"], ocr["image_size"]), (90, [640, 220]))
        line = self._label_line(ocr)

        spec = {"rotate": 90, "items": [{"erase_box": line["box"], "text": "Huyết áp"}]}
        (self.ws / "work" / "fig_spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        proc = self.run_cli(
            "apply", "--img", "work/assets/fig.png", "--spec", "work/fig_spec.json", "--out", "work/assets/fig_vi.png"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        from PIL import Image

        with Image.open(self.ws / "work" / "assets" / "fig_vi.png") as out:
            self.assertEqual(out.size, (640, 220))


if __name__ == "__main__":
    unittest.main()
