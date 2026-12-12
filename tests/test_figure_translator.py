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


class ReadingRuleTests(unittest.TestCase):
    """The OCR rules that decide what a label is and where it ends (no Tesseract needed)."""

    def test_keep_reading(self) -> None:
        self.assertTrue(ft._keep_reading("Vegetation", 72))
        self.assertTrue(ft._keep_reading("Na", 90))
        self.assertFalse(ft._keep_reading("wn", 53), "a drawing read as two letters")
        self.assertFalse(ft._keep_reading("ae", 80), "short readings need high confidence")
        self.assertFalse(ft._keep_reading("444444", 96), "a row of identical shapes")
        self.assertFalse(ft._keep_reading("—", 95))

    def test_whole_image_pass_leaves_out_symbol_only_tokens(self) -> None:
        # A tick mark or leader line read as "—" must not stretch the label box over it (apply erases the box).
        data = {
            "text": ["—", "400", "nm"], "conf": ["90", "95", "96"],
            "left": [100, 147, 205], "top": [450, 443, 447], "width": [24, 50, 48], "height": [4, 23, 19],
            "block_num": [1, 1, 1], "par_num": [1, 1, 1], "line_num": [1, 1, 1],
        }
        fake = type(sys)("pytesseract")
        fake.Output = type("Output", (), {"DICT": "dict"})
        fake.image_to_data = lambda *a, **k: data
        real = sys.modules.get("pytesseract")
        sys.modules["pytesseract"] = fake
        try:
            boxes, readings = ft._tesseract_pass(None, "eng", 11, 30.0, "normal/psm11")
        finally:
            if real is None:
                del sys.modules["pytesseract"]
            else:
                sys.modules["pytesseract"] = real
        self.assertEqual(len(boxes), 2)
        self.assertEqual([(r["text"], r["box"][0]) for r in readings], [("400 nm", 147)])

    def test_two_labels_are_not_joined_across_a_drawing(self) -> None:
        # "Dendrites fe) Microtubule": a stroke between two labels in a row, read as an unsure token.
        words = [((175, 60, 274, 92), "Dendrites", 96.0), ((360, 50, 395, 80), "fe)", 40.0), ((420, 62, 548, 92), "Microtubule", 95.0)]
        self.assertEqual([[w[1] for w in seg] for seg in ft._split_at_gaps(words)], [["Dendrites"], ["Microtubule"]])
        # "channel 0": a stray far from the label is not part of it.
        words = [((67, 447, 225, 495), "channel", 96.0), ((480, 450, 529, 490), "0", 85.0)]
        self.assertEqual(ft._split_at_gaps(words)[0], [words[0]])
        # A sure single letter at the end of a label stays: "W boson".
        words = [((828, 882, 850, 912), "W", 93.0), ((862, 882, 974, 912), "boson", 96.0)]
        self.assertEqual(len(ft._split_at_gaps(words)[0]), 2)

    def test_an_arrow_read_into_a_word_is_cut_off_its_box(self) -> None:
        box, text, _conf = ft._strip_line_glyphs(((621, 184, 896, 238), "<—Inversion", 87.0))
        self.assertEqual(text, "Inversion")
        self.assertGreater(box[0], 660)
        self.assertEqual(ft._strip_line_glyphs(((0, 0, 50, 20), "(Nissl", 90.0))[1], "(Nissl")

    def test_boxes_chained_down_a_drawing_stay_apart(self) -> None:
        # Word boxes stepping diagonally through a drawing would join labels on different lines into one tall box.
        chain = [(100 + 30 * i, 100 + 12 * i, 125 + 30 * i, 120 + 12 * i) for i in range(8)]
        lines = ft._group_into_lines(chain, 0.9)
        self.assertEqual(len(lines), 8)
        row = [(100, 100, 160, 120), (166, 101, 230, 121)]
        self.assertEqual(ft._group_into_lines(row, 0.9), [((100, 100, 230, 121), 2)])

    def test_same_place(self) -> None:
        self.assertTrue(ft._same_place([10, 10, 200, 40], [40, 12, 120, 38]), "a half reading inside the full one")
        self.assertFalse(ft._same_place([118, 442, 259, 474], [73, 461, 259, 530]), "lines touching at the edge")
        self.assertFalse(ft._same_place([0, 0, 50, 20], [60, 0, 90, 20]))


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

    def test_label_on_a_coloured_band_inside_a_drawing_is_read(self) -> None:
        # Whole-image page layout analysis takes a filled band under a busy drawing for a picture and skips the
        # text on it; the re-read of each candidate line on its own crop finds it.
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (900, 420), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        for i, colour in enumerate([(253, 160, 90), (170, 0, 0), (255, 102, 0), (253, 160, 90)]):
            x = 60 + i * 200
            draw.polygon([(x, 40), (x + 90, 30), (x + 150, 120), (x + 120, 260), (x + 20, 250)], fill=colour, outline=(0, 0, 0))
        draw.rectangle([40, 300, 860, 380], fill=(200, 113, 55), outline=(0, 0, 0), width=2)
        draw.polygon([(420, 380), (530, 270), (640, 380)], fill=(255, 128, 128), outline=(0, 0, 0))
        font = ImageFont.truetype(ft._resolve_font_path("regular"), 40)
        draw.text((80, 314), "Lithosphere", font=font, fill=(0, 0, 0))
        draw.text((660, 314), "Crust", font=font, fill=(0, 0, 0))
        img.save(self.ws / "work" / "assets" / "fig.png")

        texts = " ".join(ln["text"] for ln in self._ocr("work/assets/fig.png", "work/fig_ocr.json")["lines"])
        self.assertIn("Lithosphere", texts)
        self.assertIn("Crust", texts)

    def test_a_drawing_without_text_gives_no_labels(self) -> None:
        # Leaves, blobs, hatching and arrows used to come back as two- or three-letter "labels", which apply would
        # then erase out of the figure.
        from PIL import Image, ImageDraw

        img = Image.new("RGB", (800, 400), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        for i in range(6):
            x = 40 + i * 120
            draw.ellipse([x, 40, x + 70, 90], fill=(40, 120, 40), outline=(0, 60, 0))
            draw.polygon([(x + 10, 150), (x + 40, 110), (x + 70, 150), (x + 40, 190)], fill=(120, 70, 30))
            draw.line([(x, 260), (x + 60, 320)], fill=(0, 0, 0), width=3)
            draw.line([(x + 60, 320), (x + 45, 318)], fill=(0, 0, 0), width=3)
            draw.line([(x + 60, 320), (x + 58, 305)], fill=(0, 0, 0), width=3)
        for y in range(210, 240, 6):
            draw.line([(30, y), (770, y)], fill=(90, 90, 200), width=2)
        img.save(self.ws / "work" / "assets" / "fig.png")

        lines = self._ocr("work/assets/fig.png", "work/fig_ocr.json")["lines"]
        self.assertEqual([ln["text"] for ln in lines], [])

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
