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
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
        with self.assertRaises(ValueError):
            ft._resolve_box_px([True, 0, 10, 10], 200, 200)  # type: ignore[list-item]
        with self.assertRaises(ValueError):
            ft._resolve_box_px([float("nan"), 0, 10, 10], 200, 200)

    def test_rotation_accepts_right_angles_only(self) -> None:
        self.assertEqual(ft._validate_rotation(450), 90)
        with self.assertRaises(ValueError):
            ft._validate_rotation(45)
        with self.assertRaises(ValueError):
            ft._validate_rotation(True)

    def test_rotated_text_box_size_swaps_for_vertical_and_inverts_slanted(self) -> None:
        self.assertEqual(ft._rotated_text_box_size(30, 180, 90, 1000), (180, 30))
        self.assertEqual(ft._rotated_text_box_size(30, 180, -90, 1000), (180, 30))
        self.assertEqual(ft._rotated_text_box_size(30, 180, 270, 1000), (180, 30))
        self.assertEqual(ft._rotated_text_box_size(180, 30, 0, 1000), (180, 30))
        self.assertEqual(ft._rotated_text_box_size(180, 30, 180, 1000), (180, 30))
        # A 140x20 label rotated 30 deg CCW has AABB ~131x87 -> exact inversion recovers ~140x20.
        tw30, th30 = ft._rotated_text_box_size(131, 87, 30, 1000)
        self.assertAlmostEqual(tw30, 140, delta=3)
        self.assertAlmostEqual(th30, 20, delta=3)
        # Near 45 deg falls back cleanly without negative or oversized dimensions.
        tw45, th45 = ft._rotated_text_box_size(113, 113, 45, 500)
        self.assertTrue(100 <= tw45 <= 500 and 20 <= th45 <= 113)

    def test_validate_spec_payload_checks_item_angle(self) -> None:
        for ok_ang in (0, 90, -90, 270, 45.5, -360, 360):
            spec = {"items": [{"erase_box": [10, 10, 50, 120], "text": "Nhãn", "angle": ok_ang}]}
            _, items, _ = ft._validate_spec_payload(spec, Path("spec.json"))
            self.assertEqual(len(items), 1)
        for bad_ang in (True, "90", float("nan"), float("inf"), 361, -361):
            spec = {"items": [{"erase_box": [10, 10, 50, 120], "text": "Nhãn", "angle": bad_ang}]}
            with self.assertRaises(ValueError):
                ft._validate_spec_payload(spec, Path("spec.json"))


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
        self.assertNotIn("Traceback", proc.stderr)

    def _write_fake_png_header(self, path: Path, width: int, height: int) -> None:
        # Minimal PNG signature + IHDR chunk claiming width x height (no pixel payload needed for header peek).
        ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr + b"\x00\x00\x00\x00")

    def test_external_spec_or_out_cannot_widen_allowed_image_roots(self) -> None:
        # Regression: --spec / --out outside workspace must be rejected and never grant read access to --img there.
        with tempfile.TemporaryDirectory() as other:
            ext_dir = Path(other)
            ext_img = ext_dir / "fig.png"
            ext_spec = ext_dir / "fig_spec.json"
            ext_out_json = ext_dir / "fig_ocr.json"
            ext_out_png = ext_dir / "fig_vi.png"
            ext_img.write_bytes(b"not really a png")
            ext_spec.write_text('{"items": []}', encoding="utf-8")

            p_ocr = self.run_cli("ocr", "--img", str(ext_img), "--out", str(ext_out_json))
            self.assertEqual(p_ocr.returncode, 1)
            self.assertIn("ERROR: Path traversal blocked", p_ocr.stderr)
            self.assertNotIn("Traceback", p_ocr.stderr)
            self.assertFalse(ext_out_json.exists())

            p_apply = self.run_cli(
                "apply", "--img", str(ext_img), "--spec", str(ext_spec), "--out", str(ext_out_png)
            )
            self.assertEqual(p_apply.returncode, 1)
            self.assertIn("ERROR: Path traversal blocked", p_apply.stderr)
            self.assertNotIn("Traceback", p_apply.stderr)
            self.assertFalse(ext_out_png.exists())

            # Even when --img and --out are inside workspace, an external --spec is refused.
            (self.ws / "work" / "assets" / "fig.png").write_bytes(b"not really a png")
            p_ext_spec = self.run_cli(
                "apply", "--img", "work/assets/fig.png", "--spec", str(ext_spec), "--out", "work/assets/fig_vi.png"
            )
            self.assertEqual(p_ext_spec.returncode, 1)
            self.assertIn("ERROR: Path traversal blocked", p_ext_spec.stderr)
            self.assertNotIn("Traceback", p_ext_spec.stderr)

    def test_non_json_spec_and_bad_output_extensions_are_rejected(self) -> None:
        (self.ws / "work" / "assets" / "fig.png").write_bytes(b"not really a png")
        (self.ws / "work" / "fig_spec.txt").write_text('{"items": []}', encoding="utf-8")
        (self.ws / "work" / "fig_spec.json").write_text('{"items": []}', encoding="utf-8")

        p_spec = self.run_cli(
            "apply", "--img", "work/assets/fig.png", "--spec", "work/fig_spec.txt", "--out", "work/assets/fig_vi.png"
        )
        self.assertEqual(p_spec.returncode, 1)
        self.assertIn("ERROR: Refusing non-JSON --spec", p_spec.stderr)
        self.assertNotIn("Traceback", p_spec.stderr)

        p_ocr_ext = self.run_cli("ocr", "--img", "work/assets/fig.png", "--out", "work/fig_ocr.txt")
        self.assertEqual(p_ocr_ext.returncode, 1)
        self.assertIn("ERROR: Refusing invalid output file extension", p_ocr_ext.stderr)

        p_apply_ext = self.run_cli(
            "apply", "--img", "work/assets/fig.png", "--spec", "work/fig_spec.json", "--out", "work/assets/fig_vi.html"
        )
        self.assertEqual(p_apply_ext.returncode, 1)
        self.assertIn("ERROR: Refusing invalid output file extension", p_apply_ext.stderr)

    def test_decompression_bomb_png_is_rejected_before_cv2_decode(self) -> None:
        bomb = self.ws / "work" / "assets" / "bomb.png"
        self._write_fake_png_header(bomb, 20000, 20000)
        (self.ws / "work" / "fig_spec.json").write_text('{"items": []}', encoding="utf-8")

        p_ocr = self.run_cli("ocr", "--img", "work/assets/bomb.png", "--out", "work/fig_ocr.json")
        self.assertEqual(p_ocr.returncode, 1)
        self.assertIn("decompression-bomb / oversized image", p_ocr.stderr)
        self.assertNotIn("Traceback", p_ocr.stderr)

        p_apply = self.run_cli(
            "apply", "--img", "work/assets/bomb.png", "--spec", "work/fig_spec.json", "--out", "work/assets/fig_vi.png"
        )
        self.assertEqual(p_apply.returncode, 1)
        self.assertIn("decompression-bomb / oversized image", p_apply.stderr)
        self.assertNotIn("Traceback", p_apply.stderr)

    def test_ocr_rejects_invalid_lang_psm_and_min_conf_cleanly(self) -> None:
        (self.ws / "work" / "assets" / "fig.png").write_bytes(b"not really a png")
        for extra, expected in (
            (["--lang", "eng --psm 6"], "Invalid --lang"),
            (["--psm", "99"], "Invalid '--psm'"),
            (["--min-conf", "150"], "--min-conf must be between 0 and 100"),
        ):
            with self.subTest(extra=extra):
                proc = self.run_cli("ocr", "--img", "work/assets/fig.png", "--out", "work/fig_ocr.json", *extra)
                self.assertEqual(proc.returncode, 1)
                self.assertIn("ERROR:", proc.stderr)
                self.assertIn(expected, proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)

    def test_apply_validates_spec_item_bounds_and_curved_items(self) -> None:
        (self.ws / "work" / "assets" / "fig.png").write_bytes(b"not really a png")
        bad_specs = [
            ("bool rotate", {"rotate": True, "items": []}, "Invalid --rotate"),
            ("bad erase_mode", {"items": [{"erase_box": [0, 0, 10, 10], "erase_mode": "typo"}]}, "Invalid erase_mode"),
            ("min_size zero", {"items": [{"erase_box": [0, 0, 10, 10], "min_size": 0}]}, "Invalid 'items[0].min_size'"),
            ("max < min", {"items": [{"erase_box": [0, 0, 10, 10], "min_size": 20, "max_size": 12}]}, "max_size (12) < min_size (20)"),
            ("bad rgb", {"items": [{"erase_box": [0, 0, 10, 10], "color": [300, 0, 0]}]}, "RGB channel out of range"),
            ("non-positive curved radius", {"curved_items": [{"cx": 50, "cy": 50, "radius": 0, "center_angle_deg": 0, "text": "A"}]}, "Invalid radius"),
            ("bad erase_arc radii", {"curved_items": [{"cx": 50, "cy": 50, "radius": 40, "center_angle_deg": 0, "erase_arc": {"r_in": 50, "r_out": 40, "start_angle_deg": 0, "end_angle_deg": 90}}]}, "Invalid arc radii"),
        ]
        for label, payload, expected in bad_specs:
            with self.subTest(case=label):
                (self.ws / "work" / "fig_spec.json").write_text(json.dumps(payload), encoding="utf-8")
                proc = self.run_cli(
                    "apply", "--img", "work/assets/fig.png", "--spec", "work/fig_spec.json", "--out", "work/assets/fig_vi.png"
                )
                self.assertEqual(proc.returncode, 1)
                self.assertIn("ERROR:", proc.stderr)
                self.assertIn(expected, proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)

    def test_curved_items_without_pycairo_fails_with_clear_runtime_error(self) -> None:
        spec = {"curved_items": [{"cx": 50, "cy": 50, "radius": 40, "center_angle_deg": 0, "text": "Nhãn cong"}]}
        with mock.patch.object(ft.importlib.util, "find_spec", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "pycairo"):
                ft._validate_spec_payload(spec, Path("work/fig_spec.json"))

    def test_spec_file_size_limit_is_enforced(self) -> None:
        spec_file = self.ws / "work" / "big_spec.json"
        spec_file.write_text('{"items": []}', encoding="utf-8")
        old_cwd = os.getcwd()
        os.chdir(self.ws)
        try:
            roots = ft._get_workspace_roots()
            with mock.patch.object(ft, "MAX_SPEC_JSON_BYTES", 4):
                with self.assertRaisesRegex(ValueError, "Refusing oversized --spec"):
                    ft._resolve_workspace_spec_file(Path("work/big_spec.json"), roots)
        finally:
            os.chdir(old_cwd)

    def test_translate_figure_does_not_import_pymupdf(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                f"import sys; sys.path.insert(0, {str(SCRIPTS / 'luka')!r}); "
                "import figure_translator; assert 'pymupdf' not in sys.modules and '_pymupdf_compat' not in sys.modules",
            ],
            cwd=self.ws,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    @unittest.skipIf(sys.platform == "win32", "POSIX symlink check")
    def test_symlink_spec_is_blocked_on_posix(self) -> None:
        (self.ws / "work" / "assets" / "fig.png").write_bytes(b"not really a png")
        with tempfile.TemporaryDirectory() as other:
            ext_spec = Path(other) / "fig_spec.json"
            ext_spec.write_text('{"items": []}', encoding="utf-8")
            link = self.ws / "work" / "link_spec.json"
            os.symlink(ext_spec, link)
            proc = self.run_cli(
                "apply", "--img", "work/assets/fig.png", "--spec", "work/link_spec.json", "--out", "work/assets/fig_vi.png"
            )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("ERROR: Blocked reparse point", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)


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

    def test_rotated_item_angle_replaces_vertical_y_axis_and_slanted_label(self) -> None:
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (560, 380), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        font_bold = ImageFont.truetype(ft._resolve_font_path("bold"), 18)
        draw.text((210, 16), "Temperature", font=font_bold, fill=(15, 23, 42))

        # Draw vertical Y-axis English label (90 deg CCW, bottom-to-top) in the left margin.
        tmp = Image.new("RGBA", (180, 32), (255, 255, 255, 0))
        ImageDraw.Draw(tmp).text((6, 4), "Pressure (kPa)", font=font_bold, fill=(15, 23, 42, 255))
        rot_en = tmp.transpose(Image.Transpose.ROTATE_90)
        img.paste(rot_en, (20, 100), rot_en)
        img.save(self.ws / "work" / "assets" / "chart.png")

        y_box = [18, 96, 56, 284]
        spec = {
            "rotate": 0,
            "items": [
                {"erase_box": [195, 10, 360, 44], "text": "Nhiệt độ", "weight": "bold", "align": "center", "max_size": 18},
                {"erase_box": y_box, "draw_box": y_box, "text": "Áp suất (kPa)", "weight": "bold", "angle": 90, "max_size": 18},
                {"erase_box": [380, 60, 520, 180], "erase_mode": "none", "text": "Tăng nhanh", "weight": "bold", "angle": 45, "max_size": 16, "color": [15, 23, 42]},
            ],
        }
        (self.ws / "work" / "chart_spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        proc = self.run_cli(
            "apply", "--img", "work/assets/chart.png", "--spec", "work/chart_spec.json", "--out", "work/assets/chart_vi.png"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        with Image.open(self.ws / "work" / "assets" / "chart_vi.png") as out:
            self.assertEqual(out.size, (560, 380))
            px = out.convert("RGB")
            dark_y = [
                (x, y)
                for x in range(12, 62)
                for y in range(85, 295)
                if sum(px.getpixel((x, y))) < 380
            ]
            self.assertTrue(dark_y, "vertical Vietnamese Y-axis label produced no ink")
            x_span = max(x for x, _ in dark_y) - min(x for x, _ in dark_y)
            y_span = max(y for _, y in dark_y) - min(y for _, y in dark_y)
            self.assertGreater(y_span, 2.5 * max(1, x_span), f"Y-axis text was not vertical (x_span={x_span}, y_span={y_span})")
            leaked_right = [
                (x, y)
                for x in range(68, 120)
                for y in range(96, 284)
                if sum(px.getpixel((x, y))) < 380
            ]
            self.assertEqual(leaked_right, [], "vertical Y-axis label leaked horizontally into the plot area")

            dark_slanted = [
                (x, y)
                for x in range(370, 535)
                for y in range(45, 195)
                if sum(px.getpixel((x, y))) < 380
            ]
            self.assertTrue(dark_slanted, "slanted 45-degree Vietnamese label produced no ink")

    def test_vietnamese_diacritics_vertical_alignment_is_balanced_and_stays_inside_box(self) -> None:
        from PIL import Image

        img = Image.new("RGB", (400, 180), (255, 255, 255))
        img.save(self.ws / "work" / "assets" / "blank.png")

        spec = {
            "items": [
                {
                    "erase_box": [40, 20, 360, 56],
                    "erase_mode": "none",
                    "text": "ĐIỀU KHIỂN NHIỆT ĐỘ",
                    "weight": "bold",
                    "align": "center",
                    "valign": "middle",
                    "max_size": 20,
                    "color": [0, 0, 0],
                },
                {
                    "erase_box": [40, 95, 360, 145],
                    "erase_mode": "none",
                    "text": "CỔNG ĐIỆN ÁP",
                    "weight": "bold",
                    "align": "center",
                    "valign": "bottom",
                    "max_size": 20,
                    "color": [0, 0, 0],
                },
            ]
        }
        (self.ws / "work" / "align_spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        proc = self.run_cli(
            "apply", "--img", "work/assets/blank.png", "--spec", "work/align_spec.json", "--out", "work/assets/align_vi.png"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        with Image.open(self.ws / "work" / "assets" / "align_vi.png") as out:
            px = out.convert("RGB")
            mid_ys = [y for x in range(40, 360) for y in range(10, 68) if sum(px.getpixel((x, y))) < 700]
            self.assertTrue(mid_ys, "middle-aligned Vietnamese label produced no ink")
            top_margin = min(mid_ys) - 20
            bot_margin = (56 - 1) - max(mid_ys)
            self.assertLessEqual(abs(top_margin - bot_margin), 3, f"unbalanced vertical centering: top={top_margin}, bot={bot_margin}")
            self.assertGreaterEqual(min(mid_ys), 19)
            self.assertLessEqual(max(mid_ys), 56)

            bot_ys = [y for x in range(40, 360) for y in range(95, 165) if sum(px.getpixel((x, y))) < 700]
            self.assertTrue(bot_ys, "bottom-aligned Vietnamese label produced no ink")
            self.assertLessEqual(max(bot_ys), 146, f"Vietnamese subdot leaked past bottom edge y=145: max_y={max(bot_ys)}")
            self.assertGreaterEqual(max(bot_ys), 139, f"bottom-aligned text sat too high: max_y={max(bot_ys)}")

    def test_text_touching_box_border_and_axis_is_erased_while_line_stays_intact(self) -> None:
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (440, 220), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        font_bold = ImageFont.truetype(ft._resolve_font_path("bold"), 22)

        # Horizontal border at y=74 touched directly by descenders ('y', 'g', 'p') of the label.
        draw.rectangle([30, 36, 360, 74], fill=(248, 250, 252), outline=(15, 23, 42), width=2)
        draw.text((65, 48), "Enzyme pygp", font=font_bold, fill=(15, 23, 42))

        # Vertical wall at x=40 touched directly on the left by a capital letter, plus tight pad=0 box.
        draw.line([(40, 110), (40, 195)], fill=(15, 23, 42), width=2)
        draw.text((41, 136), "Flow", font=font_bold, fill=(15, 23, 42))
        img.save(self.ws / "work" / "assets" / "edge_touch.png")

        # Erase-only (empty text) so we can assert every pixel of the English text is gone while borders remain.
        spec = {
            "items": [
                {"erase_box": [60, 44, 290, 76], "text": ""},
                {"erase_box": [38, 132, 120, 166], "text": ""},
            ]
        }
        (self.ws / "work" / "edge_spec.json").write_text(json.dumps(spec), encoding="utf-8")
        proc = self.run_cli(
            "apply",
            "--img",
            "work/assets/edge_touch.png",
            "--spec",
            "work/edge_spec.json",
            "--out",
            "work/assets/edge_erased.png",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        with Image.open(self.ws / "work" / "assets" / "edge_erased.png") as out:
            px = out.convert("RGB")
            # Interior of top box above the border line must be clean (0 residual English strokes).
            leftover_top = [
                (x, y)
                for x in range(62, 285)
                for y in range(44, 71)
                if sum(px.getpixel((x, y))) < 500
            ]
            self.assertEqual(leftover_top, [], f"residual text pixels left above border: {len(leftover_top)}")
            # Horizontal bottom border at y=73..74 must still be dark and intact across the erased span.
            border_dark = sum(1 for x in range(65, 280) if min(sum(px.getpixel((x, y))) for y in (73, 74)) < 200)
            self.assertGreater(border_dark, 200, f"horizontal border was damaged (dark px={border_dark}/215)")

            # Interior right of vertical wall (x >= 44) must have 0 residual strokes of "Flow".
            leftover_vert = [
                (x, y)
                for x in range(44, 118)
                for y in range(132, 166)
                if sum(px.getpixel((x, y))) < 500
            ]
            self.assertEqual(leftover_vert, [], f"residual text pixels left beside vertical line: {len(leftover_vert)}")
            # Vertical wall at x=40..41 must stay dark and intact across the erased span.
            wall_dark = sum(1 for y in range(132, 166) if min(sum(px.getpixel((x, y))) for x in (40, 41)) < 200)
            self.assertGreater(wall_dark, 30, f"vertical wall was damaged (dark px={wall_dark}/34)")

    def test_ocr_emits_bg_rgb_and_apply_warns_on_overflow_and_zero_erase(self) -> None:
        from PIL import Image, ImageDraw, ImageFont

        # Blue background (R=25, G=90, B=210) so RGB vs BGR channel order is unmistakable.
        img = Image.new("RGB", (500, 220), (25, 90, 210))
        draw = ImageDraw.Draw(img)
        font_bold = ImageFont.truetype(ft._resolve_font_path("bold"), 32)
        draw.text((40, 30), "Oxygen", font=font_bold, fill=(255, 255, 255))
        img.save(self.ws / "work" / "assets" / "blue.png")

        ocr = self._ocr("work/assets/blue.png", "work/blue_ocr.json")
        hits = [ln for ln in ocr["lines"] if "Oxygen" in ln["text"]]
        self.assertTrue(hits, f"OCR missed 'Oxygen': {[ln['text'] for ln in ocr['lines']]}")
        ln = hits[0]
        self.assertIn("bg_rgb", ln)
        self.assertNotIn("bg_bgr", ln)
        # Verify R is small (~25) and B is large (~210) in bg_rgb.
        self.assertLess(ln["bg_rgb"][0], 60)
        self.assertGreater(ln["bg_rgb"][2], 170)

        spec = {
            "items": [
                # Item #1: clean hit + fits cleanly -> must produce NO warning.
                {"erase_box": ln["box"], "draw_box": [30, 20, 280, 80], "text": "Oxy", "weight": "bold"},
                # Item #2: erase_box on empty blue space -> must warn 'erased 0 pixels'.
                {"erase_box": [340, 140, 460, 190], "text": "Nhãn trống", "weight": "bold"},
                # Item #3: erase_mode='none' + tiny draw_box -> no erase warning, MUST warn 'text overflowed draw_box'.
                {
                    "erase_box": [40, 140, 110, 158],
                    "erase_mode": "none",
                    "text": "Nhãn tiếng Việt rất dài không thể vừa khung nhỏ này",
                    "min_size": 12,
                    "color": [255, 255, 255],
                },
            ]
        }
        (self.ws / "work" / "diag_spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        proc = self.run_cli(
            "apply",
            "--img",
            "work/assets/blue.png",
            "--spec",
            "work/diag_spec.json",
            "--out",
            "work/assets/blue_vi.png",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("WARN item #1", proc.stdout)
        self.assertIn("WARN item #2", proc.stdout)
        self.assertIn("erased 0 pixels", proc.stdout)
        self.assertIn("WARN item #3", proc.stdout)
        self.assertIn("text overflowed draw_box", proc.stdout)
        self.assertNotIn("WARN item #3 ('Nhãn tiếng Việt rất dài khôn...'): erased 0 pixels", proc.stdout)


if __name__ == "__main__":
    unittest.main()
