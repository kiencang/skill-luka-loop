"""Tests of the optional figure-label translation step (scripts/translate_figure.py, Bước 2.5 in SKILL.md).

The path, spec and box checks run everywhere: they happen before OpenCV is imported. The end-to-end scenarios
(OCR an English label, erase it, draw the Vietnamese one) need Tesseract, OpenCV, pytesseract and a
Vietnamese-capable font; CI installs them, a machine without them skips those tests.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS / "luka"))

import figure_translator as ft  # noqa: E402
from figure_translator import ocr as ft_ocr, validation as ft_validation  # noqa: E402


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

    def test_inflated_outlier_word_does_not_bloat_line_y_bounds_or_swallow_next_line(self) -> None:
        # Mirrors a real failure where 1 inflated word ('Binary', h=72) and 1 detached weak noise token ('f', y=94)
        # dragged line 1's y1 from 64 down to 100, swallowing '1998 WW31' (y=65..93) via _same_place.
        seg = [
            ((569, 28, 657, 57), "Orbit", 95.0),
            ((671, 28, 705, 57), "of", 96.0),
            ((680, 94, 693, 96), "f", 32.0),
            ((722, 28, 829, 100), "Binary", 78.0),
            ((845, 28, 957, 64), "Kuiper", 96.0),
            ((972, 28, 1038, 57), "belt", 95.0),
            ((1052, 28, 1161, 64), "object", 96.0),
        ]
        rec = ft._reading(seg, "normal/psm3")
        self.assertEqual(rec["text"], "Orbit of Binary Kuiper belt object")
        self.assertEqual(rec["box"], [569, 28, 1161, 64])
        self.assertFalse(ft._same_place(rec["box"], [955, 65, 1170, 93]))

        # Multi-word 90-degree vertical labels must preserve their full vertical span.
        vert = [
            ((1042, 779, 1078, 975), "BOSONS", 96.0),
            ((1042, 990, 1078, 1166), "GAUGE", 96.0),
            ((1042, 1175, 1078, 1260), "TEST", 95.0),
        ]
        self.assertTrue(ft._is_vertical_segment(vert))
        vrec = ft._reading(vert, "normal/psm3")
        self.assertEqual(vrec["box"], [1042, 779, 1078, 1260])

    @unittest.skipUnless(importlib.util.find_spec("cv2") is not None and importlib.util.find_spec("numpy") is not None, "needs cv2+numpy")
    def test_reread_clamps_bloated_word_boxes_to_candidate_y_span(self) -> None:
        import numpy as np

        gray = np.full((960, 440), 20, dtype=np.uint8)
        gray[808:844, 72:370] = 240
        cand = (72, 808, 370, 844)  # height = 36, pad = 12 -> crop cy0=796, crop_h=60, scale=1.0

        # Simulate Tesseract --psm 6 bloating words to h=68 (even extending 4px outside the crop into mosaic margin).
        def fake_image_to_data(*_a: object, **_k: object) -> dict[str, list[object]]:
            return {
                "text": ["(comprising", "up", "to"],
                "conf": ["96", "96", "96"],
                "left": [42, 253, 304],
                "top": [30, 26, 26],
                "width": [298, 35, 40],
                "height": [60, 68, 68],
                "block_num": [1, 1, 1],
                "par_num": [1, 1, 1],
                "line_num": [1, 1, 1],
            }

        with _fake_pytesseract(fake_image_to_data):
            recs = ft._reread_lines(gray, [cand], "eng", [])
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["text"], "(comprising up to")
        self.assertGreaterEqual(recs[0]["box"][1], cand[1])
        self.assertLessEqual(recs[0]["box"][3], cand[3])
        self.assertFalse(ft._same_place(recs[0]["box"], [136, 843, 303, 871]))


class CliGuardTests(_Workspace):
    def test_check_reports_json_and_exit_code_matches_ok(self) -> None:
        proc = self.run_cli("check")
        status = json.loads(proc.stdout)
        self.assertEqual(proc.returncode == 0, status["ok"], proc.stderr)
        for key in ("font_regular", "font_bold", "font_italic", "font_bold_italic"):
            self.assertIn(key, status)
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

    def test_lang_accepts_tesseract_language_names_only(self) -> None:
        for lang in ("eng", "vie", "chi_sim", "chi_sim_vert", "eng+vie", "eng+chi_sim+vie", "a" * 64):
            with self.subTest(lang=lang):
                self.assertTrue(ft._VALID_TESS_LANG_RE.fullmatch(lang))
        for lang in ("", "-psm", "--version", "-l", "eng+-x", "eng-x", "eng+", "+eng", "eng++vie", "eng vie",
                     "../eng", "eng.traineddata", "a" * 65):
            with self.subTest(lang=lang):
                self.assertIsNone(ft._VALID_TESS_LANG_RE.fullmatch(lang))

    def test_ocr_rejects_invalid_lang_psm_and_min_conf_cleanly(self) -> None:
        (self.ws / "work" / "assets" / "fig.png").write_bytes(b"not really a png")
        for extra, expected in (
            (["--lang", "eng --psm 6"], "Invalid --lang"),
            (["--lang=-psm"], "Invalid --lang"),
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
            ("non-string group", {"items": [{"erase_box": [0, 0, 10, 10], "group": 123}]}, "Invalid group"),
            ("oversized group", {"items": [{"erase_box": [0, 0, 10, 10], "group": "g" * 65}]}, "Invalid group"),
            ("non-bool italic", {"items": [{"erase_box": [0, 0, 10, 10], "italic": "yes"}]}, "Invalid italic"),
            ("non-bool curved italic", {"curved_items": [{"cx": 50, "cy": 50, "radius": 30, "center_angle_deg": 0, "italic": 1, "text": "A"}]}, "Invalid italic"),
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
        with mock.patch.object(ft_validation.importlib.util, "find_spec", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "pycairo"):
                ft._validate_spec_payload(spec, Path("work/fig_spec.json"))

    def test_spec_file_size_limit_is_enforced(self) -> None:
        spec_file = self.ws / "work" / "big_spec.json"
        spec_file.write_text('{"items": []}', encoding="utf-8")
        old_cwd = os.getcwd()
        os.chdir(self.ws)
        try:
            roots = ft._get_workspace_roots()
            with mock.patch.object(ft_validation, "MAX_SPEC_JSON_BYTES", 4):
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
                f"import sys; sys.path[:0] = [{str(SCRIPTS)!r}, {str(SCRIPTS / 'luka')!r}]; "
                "import _luka, figure_translator; assert 'pymupdf' not in sys.modules and '_pymupdf_compat' not in sys.modules",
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


def _fake_pytesseract(image_to_data: object) -> mock._patch_dict:
    """Stand-in for the pytesseract module: Tesseract need not be installed to test the timeout handling."""
    fake = types.SimpleNamespace(image_to_data=image_to_data, Output=types.SimpleNamespace(DICT="dict"))
    return mock.patch.dict(sys.modules, {"pytesseract": fake})


def _no_words(*_args: object, **_kwargs: object) -> dict:
    return {key: [] for key in ("text", "conf", "left", "top", "width", "height", "block_num", "par_num", "line_num")}


def _timeout(*_args: object, **_kwargs: object) -> dict:
    raise RuntimeError("Tesseract process timeout")


class TesseractTimeoutTests(unittest.TestCase):
    def test_every_run_has_a_timeout_and_a_timed_out_run_gives_none(self) -> None:
        calls: list[dict] = []

        def record(*args: object, **kwargs: object) -> dict:
            calls.append(kwargs)
            return _no_words()

        with _fake_pytesseract(record):
            self.assertEqual(ft._tesseract_pass(object(), "eng", 11, 30.0, "normal/psm11"), ([], []))
        self.assertEqual(calls[0]["timeout"], ft.TESSERACT_TIMEOUT_S)
        with _fake_pytesseract(_timeout):
            self.assertIsNone(ft._ocr_data(object(), "eng", "--psm 3"))
            self.assertIsNone(ft._tesseract_pass(object(), "eng", 3, 30.0, "normal/psm3"))

    def test_other_tesseract_errors_still_raise(self) -> None:
        def broken(*_args: object, **_kwargs: object) -> dict:
            raise RuntimeError("Failed loading language 'xyz'")

        with _fake_pytesseract(broken), self.assertRaisesRegex(RuntimeError, "Failed loading language"):
            ft._ocr_data(object(), "xyz", "--psm 3")


@unittest.skipUnless(all(importlib.util.find_spec(m) for m in ("cv2", "numpy", "PIL")), "needs OpenCV, NumPy and Pillow")
class OcrTimeoutTests(_Workspace):
    def setUp(self) -> None:
        super().setUp()
        import cv2  # noqa: F401  # loaded outside the patched sys.modules, which would drop it again afterwards
        from PIL import Image, ImageDraw

        img = Image.new("RGB", (320, 120), (255, 255, 255))
        ImageDraw.Draw(img).rectangle([20, 40, 300, 80], outline=(0, 0, 0), width=3)
        img.save(self.ws / "work" / "assets" / "fig.png")
        self._cwd = os.getcwd()
        os.chdir(self.ws)

    def tearDown(self) -> None:
        os.chdir(self._cwd)  # before the workspace is removed: Windows cannot delete the current directory
        super().tearDown()

    def _ocr(self) -> Path:
        return ft.ocr_figure("work/assets/fig.png", "work/fig_ocr.json")

    def test_ocr_fails_clearly_when_every_pass_times_out(self) -> None:
        with _fake_pytesseract(_timeout), self.assertRaisesRegex(RuntimeError, "timed out .* on every pass"):
            self._ocr()
        self.assertFalse((self.ws / "work" / "fig_ocr.json").exists())

    def test_ocr_skips_a_timed_out_pass_and_warns(self) -> None:
        def slow_psm3(*_args: object, **kwargs: object) -> dict:
            return _timeout() if kwargs.get("config") == "--psm 3" else _no_words()

        out = io.StringIO()
        with _fake_pytesseract(slow_psm3), contextlib.redirect_stdout(out):
            self._ocr()
        self.assertTrue((self.ws / "work" / "fig_ocr.json").is_file())
        warn = [ln for ln in out.getvalue().splitlines() if ln.startswith("WARN Tesseract timed out")]
        self.assertEqual(len(warn), 1, out.getvalue())
        self.assertIn("normal/psm3", warn[0])
        self.assertIn("inverted/psm3", warn[0])

    def test_giant_drawing_sized_word_box_does_not_suppress_stroke_candidates(self) -> None:
        from PIL import Image, ImageDraw

        img = Image.new("RGB", (320, 120), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        for i in range(5):
            x = 40 + i * 16
            draw.rectangle([x, 70, x + 10, 88], fill=(0, 0, 0))
        img.save(self.ws / "work" / "assets" / "fig.png")

        def giant_hallucination(*_args: object, **kwargs: object) -> dict:
            if kwargs.get("config") == "--psm 11":
                return {
                    "text": ["JUDD"],
                    "conf": ["36"],
                    "left": [10],
                    "top": [5],
                    "width": [290],
                    "height": [105],
                    "block_num": [1],
                    "par_num": [1],
                    "line_num": [1],
                }
            return _no_words()

        seen_cands: list[tuple[int, int, int, int]] = []

        def capture_reread(_gray: object, cands: list[tuple[int, int, int, int]], _lang: str, _to: list[str]) -> list:
            seen_cands.extend(cands)
            return []

        with _fake_pytesseract(giant_hallucination), mock.patch.object(ft_ocr, "_reread_lines", side_effect=capture_reread):
            self._ocr()
        self.assertFalse(
            any((b[2] - b[0]) > 200 and (b[3] - b[1]) > 80 for b in seen_cands),
            f"giant hallucinated box was not filtered: {seen_cands}",
        )
        self.assertTrue(
            any(35 <= b[0] <= 45 and 65 <= b[1] <= 75 and b[2] >= 100 for b in seen_cands),
            f"character stroke line underneath giant box was suppressed: {seen_cands}",
        )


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

    def test_apply_erase_modes_solid_bg_color_inpaint_and_none(self) -> None:
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (600, 320), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        font = ImageFont.truetype(ft._resolve_font_path("bold"), 22)

        # Row 1 (y=15..65): solid bg_color fill test — white bg with black text, erase with explicit yellow-orange RGB [240, 200, 50].
        draw.text((30, 25), "SolidBox", font=font, fill=(10, 10, 10))
        # Row 2 (y=80..130): inpaint_dark on light horizontal gradient.
        for x in range(20, 260):
            draw.line([(x, 80), (x, 130)], fill=(210 + (x - 20) // 8, 225, 240))
        draw.text((35, 92), "DarkInk", font=font, fill=(15, 15, 15))
        # Row 2 right (x=310..560): inpaint_light on dark gradient.
        for x in range(310, 560):
            draw.line([(x, 80), (x, 130)], fill=(30 + (x - 310) // 10, 50, 95))
        draw.text((330, 92), "LightInk", font=font, fill=(250, 250, 250))
        # Row 3 (y=155..205): inpaint_both on mid-gray bg with both black and white text.
        draw.rectangle([20, 155, 290, 205], fill=(128, 128, 128))
        draw.text((30, 168), "Blk", font=font, fill=(10, 10, 10))
        draw.text((130, 168), "Wht", font=font, fill=(250, 250, 250))
        # Row 4 (y=230..280): erase_mode='none' must leave existing black bar untouched.
        draw.rectangle([30, 245, 200, 265], fill=(10, 10, 10))
        img.save(self.ws / "work" / "assets" / "modes.png")

        spec = {
            "items": [
                {"erase_box": [22, 18, 175, 62], "erase_mode": "solid", "bg_color": [240, 200, 50], "text": ""},
                {"erase_box": [28, 86, 170, 124], "erase_mode": "inpaint_dark", "text": ""},
                {"erase_box": [322, 86, 470, 124], "erase_mode": "inpaint_light", "text": ""},
                {"erase_box": [24, 160, 240, 200], "erase_mode": "inpaint_both", "text": ""},
                {"erase_box": [25, 238, 210, 272], "erase_mode": "none", "text": ""},
            ]
        }
        (self.ws / "work" / "modes_spec.json").write_text(json.dumps(spec), encoding="utf-8")
        proc = self.run_cli(
            "apply", "--img", "work/assets/modes.png", "--spec", "work/modes_spec.json", "--out", "work/assets/modes_out.png"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        with Image.open(self.ws / "work" / "assets" / "modes_out.png") as out:
            px = out.convert("RGB")
            # 1) solid + bg_color=[240, 200, 50]: replaced stroke pixels must be warm yellow (R > 220, B < 80), not BGR blue.
            warm = [px.getpixel((x, y)) for x in range(25, 170) for y in range(22, 58) if px.getpixel((x, y))[0] > 220 and px.getpixel((x, y))[2] < 80]
            self.assertGreater(len(warm), 100, "solid bg_color did not paint RGB yellow-orange")
            # 2) inpaint_dark: no dark ink left in row 2 left.
            dark_left = [(x, y) for x in range(30, 165) for y in range(88, 122) if sum(px.getpixel((x, y))) < 300]
            self.assertEqual(dark_left, [], "inpaint_dark left dark strokes behind")
            # 3) inpaint_light: no bright white ink left in row 2 right.
            light_left = [(x, y) for x in range(325, 465) for y in range(88, 122) if sum(px.getpixel((x, y))) > 500]
            self.assertEqual(light_left, [], "inpaint_light left white strokes behind")
            # 4) inpaint_both: neither black nor white strokes left on mid-gray row 3.
            extreme_both = [
                (x, y)
                for x in range(28, 235)
                for y in range(164, 196)
                if sum(px.getpixel((x, y))) < 200 or sum(px.getpixel((x, y))) > 560
            ]
            self.assertEqual(extreme_both, [], "inpaint_both left black or white strokes behind")
            # 5) erase_mode='none': black bar remains intact.
            self.assertEqual(px.getpixel((115, 255)), (10, 10, 10))

    def test_apply_draw_box_separate_from_erase_box_and_custom_text_color(self) -> None:
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (480, 120), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.text((24, 38), "Old", font=ImageFont.truetype(ft._resolve_font_path("bold"), 24), fill=(0, 0, 0))
        img.save(self.ws / "work" / "assets" / "split_box.png")

        spec = {
            "items": [
                {
                    "erase_box": [18, 30, 95, 75],
                    "draw_box": [150, 30, 450, 75],
                    "text": "Nhãn tiếng Việt màu đỏ",
                    "weight": "bold",
                    "color": [200, 25, 25],
                    "align": "left",
                    "max_size": 22,
                }
            ]
        }
        (self.ws / "work" / "split_spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        proc = self.run_cli(
            "apply", "--img", "work/assets/split_box.png", "--spec", "work/split_spec.json", "--out", "work/assets/split_out.png"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        with Image.open(self.ws / "work" / "assets" / "split_out.png") as out:
            px = out.convert("RGB")
            old_leftover = [(x, y) for x in range(18, 95) for y in range(30, 75) if sum(px.getpixel((x, y))) < 600]
            self.assertEqual(old_leftover, [], "erase_box was not fully cleared")
            red_px = [
                (x, y)
                for x in range(150, 450)
                for y in range(30, 75)
                if px.getpixel((x, y))[0] > 150 and px.getpixel((x, y))[1] < 90 and px.getpixel((x, y))[2] < 90
            ]
            self.assertGreater(len(red_px), 150, "custom RGB red text was not drawn inside separate draw_box")

    def test_apply_multiline_wrapping_and_alignments(self) -> None:
        from PIL import Image

        img = Image.new("RGB", (480, 260), (255, 255, 255))
        img.save(self.ws / "work" / "assets" / "wrap.png")

        spec = {
            "items": [
                # Left + top alignment
                {"erase_box": [20, 15, 220, 85], "erase_mode": "none", "text": "Trái trên", "align": "left", "valign": "top", "max_size": 18, "color": [0, 0, 0]},
                # Right + bottom alignment
                {"erase_box": [250, 15, 460, 85], "erase_mode": "none", "text": "Phải dưới", "align": "right", "valign": "bottom", "max_size": 18, "color": [0, 0, 0]},
                # Automatic wrapping + explicit newline across multiple lines
                {
                    "erase_box": [30, 110, 260, 235],
                    "erase_mode": "none",
                    "text": "Dòng một khá dài để tự ngắt\nDòng hai có dấu tiếng Việt",
                    "align": "center",
                    "valign": "middle",
                    "max_size": 18,
                    "color": [0, 0, 0],
                },
            ]
        }
        (self.ws / "work" / "wrap_spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        proc = self.run_cli(
            "apply", "--img", "work/assets/wrap.png", "--spec", "work/wrap_spec.json", "--out", "work/assets/wrap_out.png"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("WARN", proc.stdout)

        with Image.open(self.ws / "work" / "assets" / "wrap_out.png") as out:
            px = out.convert("RGB")
            lt = [(x, y) for x in range(18, 222) for y in range(13, 87) if sum(px.getpixel((x, y))) < 600]
            rb = [(x, y) for x in range(248, 462) for y in range(13, 87) if sum(px.getpixel((x, y))) < 600]
            ml = [(x, y) for x in range(28, 262) for y in range(108, 237) if sum(px.getpixel((x, y))) < 600]
            self.assertLessEqual(min(x for x, _ in lt), 24, "left-aligned text did not start near x0")
            self.assertLessEqual(min(y for _, y in lt), 19, "top-aligned text did not start near y0")
            self.assertGreaterEqual(max(x for x, _ in rb), 452, "right-aligned text did not end near x1")
            self.assertGreaterEqual(max(y for _, y in rb), 79, "bottom-aligned text did not end near y1")
            ml_h = max(y for _, y in ml) - min(y for _, y in ml)
            self.assertGreater(ml_h, 40, f"multi-line wrapped text height too small ({ml_h}px)")

    def test_apply_rotated_right_axis_and_edge_clipping(self) -> None:
        from PIL import Image

        img = Image.new("RGB", (320, 260), (255, 255, 255))
        img.save(self.ws / "work" / "assets" / "rot_edge.png")

        spec = {
            "items": [
                # Right Y-axis reading top-to-bottom (-90 deg)
                {"erase_box": [275, 40, 312, 220], "erase_mode": "none", "text": "Nhiệt độ (°C)", "weight": "bold", "angle": -90, "max_size": 16, "color": [0, 0, 0]},
                # Slanted label placed right against top-left image boundary (tests safe edge clipping)
                {"erase_box": [0, 0, 95, 65], "erase_mode": "none", "text": "Mép góc", "weight": "bold", "angle": 30, "max_size": 16, "color": [0, 0, 0]},
            ]
        }
        (self.ws / "work" / "rot_edge_spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        proc = self.run_cli(
            "apply", "--img", "work/assets/rot_edge.png", "--spec", "work/rot_edge_spec.json", "--out", "work/assets/rot_edge_out.png"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        with Image.open(self.ws / "work" / "assets" / "rot_edge_out.png") as out:
            px = out.convert("RGB")
            right_ink = [(x, y) for x in range(268, 320) for y in range(30, 230) if sum(px.getpixel((x, y))) < 500]
            self.assertTrue(right_ink, "right Y-axis (-90) label produced no ink")
            x_span = max(x for x, _ in right_ink) - min(x for x, _ in right_ink)
            y_span = max(y for _, y in right_ink) - min(y for _, y in right_ink)
            self.assertGreater(y_span, 2.5 * max(1, x_span))
            corner_ink = [(x, y) for x in range(0, 105) for y in range(0, 75) if sum(px.getpixel((x, y))) < 500]
            self.assertTrue(corner_ink, "edge-clipped slanted label produced no ink")

    def test_erase_curved_arc_removes_arc_text_without_damaging_borders(self) -> None:
        import cv2
        import numpy as np

        img_bgr = np.full((320, 320, 3), 255, dtype=np.uint8)
        cx, cy = 160, 160
        ring_bgr = (210, 90, 25)  # blue ring in BGR
        cv2.circle(img_bgr, (cx, cy), 140, ring_bgr, thickness=-1)
        cv2.circle(img_bgr, (cx, cy), 70, (255, 255, 255), thickness=-1)
        # Draw dark circular inner & outer borders right at r=70 and r=140.
        cv2.circle(img_bgr, (cx, cy), 140, (10, 10, 10), thickness=2)
        cv2.circle(img_bgr, (cx, cy), 70, (10, 10, 10), thickness=2)
        # Put white text strokes cleanly inside the active arc band (r in [78, 132]) on both right (0 deg) and left (180 deg).
        cv2.putText(img_bgr, "AB", (250, 166), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        cv2.putText(img_bgr, "CD", (42, 166), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)

        ft._erase_curved_arc(
            img_bgr,
            {"r_in": 70, "r_out": 140, "start_angle_deg": -35, "end_angle_deg": 35},
            cx,
            cy,
        )
        # Wrap-around arc across +/-180 deg (start_angle_deg > end_angle_deg).
        ft._erase_curved_arc(
            img_bgr,
            {"r_in": 70, "r_out": 140, "start_angle_deg": 145, "end_angle_deg": -145},
            cx,
            cy,
        )
        right_patch = img_bgr[148:172, 245:285]
        left_patch = img_bgr[148:172, 38:78]
        self.assertEqual(int(np.sum(np.all(right_patch > 200, axis=2))), 0, "right arc text was not erased")
        self.assertEqual(int(np.sum(np.all(left_patch > 200, axis=2))), 0, "wrap-around left arc text was not erased")
        # Inner & outer dark borders on both sides must remain dark and untouched.
        for dx in (-140, -70, 70, 140):
            self.assertLess(int(np.sum(img_bgr[cy, cx + dx])), 100, f"arc border at dx={dx} was damaged")

    def test_text_crossing_gridlines_and_colored_contour_is_fully_erased(self) -> None:
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (440, 220), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        font_bold = ImageFont.truetype(ft._resolve_font_path("bold"), 24)

        # Top panel: pastel orange chart with thin grey vertical gridlines crossed by black bold text.
        draw.rectangle([20, 16, 420, 108], fill=(245, 215, 170))
        for gx in range(44, 410, 26):
            draw.line([(gx, 16), (gx, 108)], fill=(185, 165, 138), width=1)
        draw.text((48, 46), "Triple point", font=font_bold, fill=(0, 0, 0))

        # Bottom panel: white background with a vertical light-pink contour running behind 'C' of "Cecum".
        draw.line([(72, 125), (72, 205)], fill=(255, 180, 180), width=5)
        draw.text((68, 150), "Cecum", font=font_bold, fill=(0, 0, 0))
        img.save(self.ws / "work" / "assets" / "grid_contour.png")

        spec = {
            "items": [
                # Tight vertical bounds with pad=0 also exercises zero-padded morphological opening on tall stems ('l', 'p').
                {"erase_box": [42, 46, 210, 78], "pad": 0, "text": ""},
                {"erase_box": [62, 146, 175, 182], "erase_mode": "solid", "bg_color": [255, 255, 255], "text": ""},
            ]
        }
        (self.ws / "work" / "grid_contour_spec.json").write_text(json.dumps(spec), encoding="utf-8")
        proc = self.run_cli(
            "apply",
            "--img",
            "work/assets/grid_contour.png",
            "--spec",
            "work/grid_contour_spec.json",
            "--out",
            "work/assets/grid_contour_out.png",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        with Image.open(self.ws / "work" / "assets" / "grid_contour_out.png") as out:
            px = out.convert("RGB")
            # Zero black text remnants along vertical gridlines in top panel.
            dark_top = [(x, y) for x in range(42, 210) for y in range(46, 78) if sum(px.getpixel((x, y))) < 250]
            self.assertEqual(dark_top, [], f"black text remnants left along gridlines: {len(dark_top)}")
            # Zero black 'C' sliver left on top of pink contour in bottom panel.
            dark_bot = [(x, y) for x in range(62, 175) for y in range(146, 182) if sum(px.getpixel((x, y))) < 250]
            self.assertEqual(dark_bot, [], f"black text remnants left on pink contour: {len(dark_bot)}")
            # Pink contour above and below "Cecum" stays pink and intact.
            for py in (144, 183):
                r, g, b = px.getpixel((72, py))
                self.assertGreater(r, 230)
                self.assertLess(g, 210)
                self.assertLess(b, 210)

    def test_narrow_bar_label_with_pad_zero_erases_cleanly_without_bleeding_outside(self) -> None:
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (300, 120), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        # 14px-tall dark grey piston bar with 2px medium-grey outer border.
        draw.rectangle([40, 48, 260, 65], fill=(130, 130, 130))
        draw.rectangle([42, 50, 258, 63], fill=(70, 70, 70))
        font_sm = ImageFont.truetype(ft._resolve_font_path("regular"), 11)
        draw.text((120, 50), "Piston", font=font_sm, fill=(255, 255, 255))
        img.save(self.ws / "work" / "assets" / "narrow_bar.png")

        spec = {
            "items": [
                {
                    "erase_box": [112, 50, 180, 63],
                    "draw_box": [95, 50, 205, 63],
                    "pad": 0,
                    "erase_mode": "inpaint_light",
                    "text": "Pít-tông",
                    "color": [255, 255, 255],
                    "align": "center",
                    "valign": "middle",
                    "max_size": 11,
                }
            ]
        }
        (self.ws / "work" / "narrow_spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        proc = self.run_cli(
            "apply",
            "--img",
            "work/assets/narrow_bar.png",
            "--spec",
            "work/narrow_spec.json",
            "--out",
            "work/assets/narrow_out.png",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        with Image.open(self.ws / "work" / "assets" / "narrow_out.png") as out:
            px = out.convert("RGB")
            # White region immediately outside the bar border (y=44..47 and y=66..72) must remain pure white.
            smudge = [
                (x, y)
                for x in range(100, 200)
                for y in (*range(44, 48), *range(66, 73))
                if px.getpixel((x, y)) != (255, 255, 255)
            ]
            self.assertEqual(smudge, [], f"narrow bar erase bled into white area: {len(smudge)} px")
            # White Vietnamese text rendered inside the bar.
            bright = [(x, y) for x in range(105, 195) for y in range(50, 63) if sum(px.getpixel((x, y))) > 600]
            self.assertGreater(len(bright), 30, "Vietnamese text was not rendered inside narrow bar")

    def test_tight_pad_zero_bold_letters_and_text_straddling_colored_shape_are_fully_erased(self) -> None:
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (340, 220), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        font_bold = ImageFont.truetype(ft._resolve_font_path("bold"), 32)

        # Top panel: bold "Feed" whose tight pad=0 erase_box touches 'F' and 'd' directly on the ROI perimeter.
        draw.text((80, 24), "Feed", font=font_bold, fill=(15, 23, 42))
        arr = np.array(img)
        top_sub = arr[15:75, 60:220]
        ys, xs = np.where(top_sub.mean(axis=2) < 200)
        tight_box = [int(xs.min()) + 60, int(ys.min()) + 15, int(xs.max()) + 61, int(ys.max()) + 16]

        # Bottom panel: black "Outer petal" straddling pure white bg (left) and a warm yellow ellipse (right).
        draw.ellipse([186, 114, 326, 208], fill=(240, 200, 65), outline=(175, 130, 20), width=2)
        draw.text((48, 144), "Outer petal", font=ImageFont.truetype(ft._resolve_font_path("bold"), 28), fill=(15, 15, 15))
        img.save(self.ws / "work" / "assets" / "keep_blob_edge.png")

        spec = {
            "items": [
                {"erase_box": tight_box, "pad": 0, "text": ""},
                {"erase_box": [22, 136, 245, 184], "text": ""},
            ]
        }
        (self.ws / "work" / "keep_blob_spec.json").write_text(json.dumps(spec), encoding="utf-8")
        proc = self.run_cli(
            "apply",
            "--img",
            "work/assets/keep_blob_edge.png",
            "--spec",
            "work/keep_blob_spec.json",
            "--out",
            "work/assets/keep_blob_out.png",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        with Image.open(self.ws / "work" / "assets" / "keep_blob_out.png") as out:
            px = out.convert("RGB")
            # Top panel: zero dark remnants of 'F' or 'd' inside tight pad=0 box.
            dark_top = [
                (x, y)
                for x in range(tight_box[0], tight_box[2])
                for y in range(tight_box[1], tight_box[3])
                if sum(px.getpixel((x, y))) < 500
            ]
            self.assertEqual(dark_top, [], f"tight pad=0 bold letter stems were not erased: {len(dark_top)} px")

            # Bottom panel: zero dark remnants of "Outer petal" (including letters over the yellow ellipse).
            dark_bot = [
                (x, y)
                for x in range(22, 245)
                for y in range(136, 184)
                if sum(px.getpixel((x, y))) < 300
            ]
            self.assertEqual(dark_bot, [], f"text over yellow shape was not erased: {len(dark_bot)} px")

            # Yellow interior where 'al' used to sit (around x=196..228, y=144..174) must be warm yellow (no white hole).
            white_holes = [
                (x, y)
                for x in range(198, 232)
                for y in range(144, 174)
                if min(px.getpixel((x, y))) > 220
            ]
            self.assertEqual(white_holes, [], f"flat white hole punched inside yellow shape: {len(white_holes)} px")
            r, g, b = px.getpixel((215, 160))
            self.assertGreater(r, 200)
            self.assertGreater(g, 160)
            self.assertLess(b, 120)

    def test_apply_group_locks_uniform_font_size_and_warns_with_needed_box_size(self) -> None:
        from PIL import Image

        img = Image.new("RGB", (520, 340), (255, 255, 255))
        img.save(self.ws / "work" / "assets" / "group_blank.png")

        def ink_height(px: Image.Image, box: tuple[int, int, int, int]) -> int:
            x0, y0, x1, y1 = box
            ys = [y for x in range(x0, x1) for y in range(y0, y1) if sum(px.getpixel((x, y))) < 600]
            self.assertTrue(ys, f"no text ink rendered inside {box}")
            return max(ys) - min(ys) + 1

        # 1) Grouped labels with 1 narrow box pulling the group down + 1 ungrouped shrunk label + 1 auto-sized group.
        spec = {
            "items": [
                {"erase_box": [20, 16, 300, 58], "erase_mode": "none", "text": "Xương đùi", "group": "bones", "max_size": 26, "color": [0, 0, 0]},
                {"erase_box": [20, 68, 300, 110], "erase_mode": "none", "text": "Xương chày", "group": "bones", "max_size": 26, "color": [0, 0, 0]},
                {"erase_box": [20, 120, 108, 148], "erase_mode": "none", "text": "Xương mác", "group": "bones", "max_size": 26, "color": [0, 0, 0]},
                # Ungrouped explicit max_size shrunk >= 2px must warn with needed size (without group message).
                {"erase_box": [340, 16, 430, 44], "erase_mode": "none", "text": "Nhãn bị co", "max_size": 26, "color": [0, 0, 0]},
                # Group without explicit max_size but differing box heights (29px vs 21px) must unify via median.
                {"erase_box": [340, 110, 420, 139], "erase_mode": "none", "text": "Nước", "group": "water", "color": [0, 0, 0]},
                {"erase_box": [340, 160, 410, 181], "erase_mode": "none", "text": "Nước", "group": "water", "color": [0, 0, 0]},
            ]
        }
        (self.ws / "work" / "group_spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        proc = self.run_cli(
            "apply",
            "--img",
            "work/assets/group_blank.png",
            "--spec",
            "work/group_spec.json",
            "--out",
            "work/assets/group_out.png",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("WARN item #3 ('Xương mác'): font shrunk 26->", proc.stdout)
        self.assertIn("pulling group 'bones' (3 items) down to", proc.stdout)
        self.assertIn("needs ", proc.stdout)
        self.assertIn("WARN item #4 ('Nhãn bị co'): font shrunk 26->", proc.stdout)
        self.assertNotIn("WARN item #1", proc.stdout)
        self.assertNotIn("WARN item #2", proc.stdout)
        self.assertNotIn("WARN item #5", proc.stdout)
        self.assertNotIn("WARN item #6", proc.stdout)

        with Image.open(self.ws / "work" / "assets" / "group_out.png") as out:
            px = out.convert("RGB")
            h1_shrunk = ink_height(px, (18, 14, 302, 60))
            h2_shrunk = ink_height(px, (18, 66, 302, 112))
            h3_shrunk = ink_height(px, (18, 118, 112, 152))
            self.assertLessEqual(abs(h1_shrunk - h2_shrunk), 2)
            self.assertLessEqual(abs(h1_shrunk - h3_shrunk), 3)

            w1 = ink_height(px, (338, 108, 422, 141))
            w2 = ink_height(px, (338, 158, 412, 183))
            self.assertLessEqual(abs(w1 - w2), 1, f"auto-sized group 'water' diverged: {w1}px vs {w2}px")

        # 2) Widening item #3's draw_box lets the entire 'bones' group expand cleanly to full 26px with 0 WARN.
        spec["items"][2]["draw_box"] = [20, 120, 300, 162]
        spec["items"][3]["draw_box"] = [340, 16, 510, 58]
        (self.ws / "work" / "group_spec_wide.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        proc_wide = self.run_cli(
            "apply",
            "--img",
            "work/assets/group_blank.png",
            "--spec",
            "work/group_spec_wide.json",
            "--out",
            "work/assets/group_out_wide.png",
        )
        self.assertEqual(proc_wide.returncode, 0, proc_wide.stderr)
        self.assertNotIn("WARN", proc_wide.stdout)

        with Image.open(self.ws / "work" / "assets" / "group_out_wide.png") as out_wide:
            px_w = out_wide.convert("RGB")
            h1_full = ink_height(px_w, (18, 14, 302, 60))
            h3_full = ink_height(px_w, (18, 118, 302, 164))
            self.assertGreater(h1_full, h1_shrunk + 4, f"group did not expand after widening item #3: {h1_shrunk}->{h1_full}")
            self.assertLessEqual(abs(h1_full - h3_full), 3)

    def test_apply_italic_renders_slanted_vietnamese_text_differently_from_upright(self) -> None:
        from PIL import Image

        for wt in ("regular", "medium", "semibold", "bold"):
            up = ft._resolve_font_path(wt, italic=False)
            it = ft._resolve_font_path(wt, italic=True)
            self.assertNotEqual(up, it, f"italic font fell back to upright for weight={wt}: {it}")
            self.assertTrue(
                any(tok in it.lower() for tok in ("italic", "oblique")),
                f"resolved italic font for weight={wt} is not italic/oblique: {it}",
            )

        img = Image.new("RGB", (480, 180), (255, 255, 255))
        img.save(self.ws / "work" / "assets" / "italic_blank.png")

        spec = {
            "items": [
                {"erase_box": [20, 18, 220, 74], "erase_mode": "none", "text": "III Tiếng Việt", "weight": "regular", "italic": False, "max_size": 28, "color": [0, 0, 0]},
                {"erase_box": [240, 18, 460, 74], "erase_mode": "none", "text": "III Tiếng Việt", "weight": "regular", "italic": True, "max_size": 28, "color": [0, 0, 0]},
                {"erase_box": [20, 96, 120, 156], "erase_mode": "none", "text": "III", "weight": "bold", "italic": False, "max_size": 36, "color": [0, 0, 0]},
                {"erase_box": [240, 96, 340, 156], "erase_mode": "none", "text": "III", "weight": "bold", "italic": True, "max_size": 36, "color": [0, 0, 0]},
            ]
        }
        (self.ws / "work" / "italic_spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        proc = self.run_cli(
            "apply",
            "--img",
            "work/assets/italic_blank.png",
            "--spec",
            "work/italic_spec.json",
            "--out",
            "work/assets/italic_out.png",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("WARN", proc.stdout)

        with Image.open(self.ws / "work" / "assets" / "italic_out.png") as out:
            px = out.convert("RGB")
            # Regular Vietnamese italic produced clean ink inside its box.
            it_ink = [(x, y) for x in range(240, 460) for y in range(18, 74) if sum(px.getpixel((x, y))) < 500]
            self.assertGreater(len(it_ink), 200)

            def slant_dx(box: tuple[int, int, int, int]) -> float:
                x0, y0, x1, y1 = box
                pts = [(x, y) for x in range(x0, x1) for y in range(y0, y1) if sum(px.getpixel((x, y))) < 500]
                self.assertTrue(pts, f"no ink in {box}")
                min_y, max_y = min(y for _, y in pts), max(y for _, y in pts)
                band = max(3, (max_y - min_y) // 4)
                top_xs = [x for x, y in pts if y <= min_y + band]
                bot_xs = [x for x, y in pts if y >= max_y - band]
                return (sum(top_xs) / len(top_xs)) - (sum(bot_xs) / len(bot_xs))

            upright_slant = slant_dx((20, 96, 120, 156))
            italic_slant = slant_dx((240, 96, 340, 156))
            self.assertLess(abs(upright_slant), 1.0, f"upright 'III' unexpectedly slanted: {upright_slant:.2f}")
            self.assertGreater(italic_slant, 2.0, f"italic 'III' did not lean right as expected: {italic_slant:.2f}")

    def test_equal_luminance_chromatic_text_on_colored_bg_and_crossing_line_is_erased(self) -> None:
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (460, 220), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        font_bold = ImageFont.truetype(ft._resolve_font_path("bold"), 30)

        # Top panel: ocean-blue left half + land-green right half, horizontal yellow line, magenta "HIGH" crossing both.
        draw.rectangle([10, 10, 230, 105], fill=(60, 115, 190))
        draw.rectangle([230, 10, 450, 105], fill=(140, 195, 130))
        draw.line([(10, 58), (450, 58)], fill=(235, 235, 45), width=4)
        draw.text((168, 40), "HIGH", font=font_bold, fill=(235, 0, 235))

        # Bottom panel: uniform blue ocean (lum ~105) with equal-luminance magenta "HIGH" (lum ~105) crossing yellow line.
        draw.rectangle([10, 118, 450, 210], fill=(45, 108, 185))
        draw.line([(10, 165), (450, 165)], fill=(235, 235, 45), width=4)
        draw.text((168, 147), "HIGH", font=font_bold, fill=(235, 0, 235))
        img.save(self.ws / "work" / "assets" / "chroma.png")

        spec = {
            "items": [
                {"erase_box": [155, 36, 285, 82], "erase_mode": "inpaint_both", "pad": 2, "text": ""},
                {"erase_box": [155, 143, 285, 189], "erase_mode": "auto", "pad": 2, "text": ""},
            ]
        }
        (self.ws / "work" / "chroma_spec.json").write_text(json.dumps(spec), encoding="utf-8")
        proc = self.run_cli(
            "apply",
            "--img",
            "work/assets/chroma.png",
            "--spec",
            "work/chroma_spec.json",
            "--out",
            "work/assets/chroma_out.png",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("erased 0 pixels", proc.stdout)

        with Image.open(self.ws / "work" / "assets" / "chroma_out.png") as out:
            px = out.convert("RGB")
            for label, y0, y1, line_y in (("inpaint_both two-surface", 36, 82, 58), ("auto equal-lum", 143, 189, 165)):
                magenta_left = [
                    (x, y)
                    for x in range(155, 285)
                    for y in range(y0, y1)
                    if px.getpixel((x, y))[0] > 180 and px.getpixel((x, y))[2] > 180 and px.getpixel((x, y))[1] < 90
                ]
                self.assertEqual(magenta_left, [], f"{label} left magenta strokes behind: {len(magenta_left)} px")
                # Yellow horizontal line flanking the text stays yellow and intact.
                for lx in (160, 275):
                    r, g, b = px.getpixel((lx, line_y))
                    self.assertGreater(r, 180, f"{label} damaged yellow line at x={lx}")
                    self.assertGreater(g, 180, f"{label} damaged yellow line at x={lx}")
                    self.assertLess(b, 120, f"{label} damaged yellow line at x={lx}")
            # Two-surface top panel keeps blue on the left and green on the right (no flat single-color smear).
            bl_r, bl_g, bl_b = px.getpixel((175, 44))
            gr_r, gr_g, gr_b = px.getpixel((265, 44))
            self.assertGreater(bl_b, bl_g, f"top-left ocean turned non-blue: {(bl_r, bl_g, bl_b)}")
            self.assertGreater(gr_g, gr_b, f"top-right land turned non-green: {(gr_r, gr_g, gr_b)}")

    def test_solid_mode_erases_dark_text_with_bright_glow_halo_on_colored_fill(self) -> None:
        from PIL import Image, ImageDraw, ImageFilter, ImageFont

        bg = (26, 194, 26)
        img = Image.new("RGB", (420, 140), bg)
        font_bold = ImageFont.truetype(ft._resolve_font_path("bold"), 42)
        glow_layer = Image.new("RGBA", (420, 140), (0, 0, 0, 0))
        ImageDraw.Draw(glow_layer).text((68, 42), "Electrolysis", font=font_bold, fill=(255, 255, 255, 255))
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=6))
        base = img.convert("RGBA")
        base.alpha_composite(glow_layer)
        img = base.convert("RGB")
        ImageDraw.Draw(img).text((68, 42), "Electrolysis", font=font_bold, fill=(0, 0, 0))
        img.save(self.ws / "work" / "assets" / "glow.png")

        spec = {"items": [{"erase_box": [48, 28, 372, 108], "erase_mode": "solid", "pad": 2, "text": ""}]}
        (self.ws / "work" / "glow_spec.json").write_text(json.dumps(spec), encoding="utf-8")
        proc = self.run_cli(
            "apply", "--img", "work/assets/glow.png", "--spec", "work/glow_spec.json", "--out", "work/assets/glow_out.png"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        with Image.open(self.ws / "work" / "assets" / "glow_out.png") as out:
            px = out.convert("RGB")
            dark_left = [(x, y) for x in range(48, 372) for y in range(28, 108) if px.getpixel((x, y))[1] < 120]
            bright_glow_left = [
                (x, y)
                for x in range(48, 372)
                for y in range(28, 108)
                if px.getpixel((x, y))[0] > 90 or px.getpixel((x, y))[2] > 90
            ]
            self.assertEqual(dark_left, [], f"solid mode left dark text behind: {len(dark_left)} px")
            self.assertEqual(bright_glow_left, [], f"solid mode left bright white glow halo behind: {len(bright_glow_left)} px")

    def test_slanted_rotated_label_uses_exact_aabb_without_crushing_font_size(self) -> None:
        from PIL import Image, ImageDraw

        img = Image.new("RGB", (360, 200), (255, 255, 255))
        img.save(self.ws / "work" / "assets" / "slant.png")

        # Previously _rotated_text_box_size(256, 115, 22) solved est_h=15px and crushed max_size down to 15-16px!
        draw = ImageDraw.Draw(img)
        font_path = ft._resolve_font_path("bold")
        fit_font, fit_lines, _, _, _, _, _, overflow = ft._fit_rotated_text_layout(
            draw, 256, 115, "Nước: 9,1 tấn", font_path, angle_deg=22, max_size=36, min_size=11
        )
        self.assertFalse(overflow)
        self.assertEqual(len(fit_lines), 1, f"single-line slanted label unexpectedly wrapped: {fit_lines}")
        self.assertGreaterEqual(int(fit_font.size), 30, f"slanted font size was crushed to {fit_font.size}px")

        # max_size=28 fits at full size on both Inter and wider DejaVu Sans Bold (old est_h=15px crushed it to 15px).
        spec = {
            "items": [
                {
                    "erase_box": [50, 40, 306, 155],
                    "draw_box": [50, 40, 306, 155],
                    "erase_mode": "none",
                    "text": "Nước: 9,1 tấn",
                    "angle": 22,
                    "weight": "bold",
                    "max_size": 28,
                    "color": [0, 0, 0],
                }
            ]
        }
        (self.ws / "work" / "slant_spec.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        proc = self.run_cli(
            "apply", "--img", "work/assets/slant.png", "--spec", "work/slant_spec.json", "--out", "work/assets/slant_out.png"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("WARN", proc.stdout)

        with Image.open(self.ws / "work" / "assets" / "slant_out.png") as out:
            px = out.convert("RGB")
            ink = [(x, y) for x in range(40, 316) for y in range(30, 165) if sum(px.getpixel((x, y))) < 500]
            self.assertGreater(len(ink), 600, "slanted label ink too sparse / font shrunk unexpectedly")

    def test_distinct_color_diagonal_curve_and_arrow_survive_single_box_erase(self) -> None:
        import math
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (480, 300), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        font_md = ImageFont.truetype(ft._resolve_font_path("regular"), 22)

        # Panel 1 (top-left): thin 5px diagonal yellow curve + slanted black text right next to it (single erase_box).
        yellow = (240, 200, 0)
        pts_y = [(30 + i * 3, int(30 + 0.55 * i * 3 + 0.0012 * (i * 3) ** 2)) for i in range(75)]
        draw.line(pts_y, fill=yellow, width=5)
        txt_layer = Image.new("RGBA", (200, 50), (0, 0, 0, 0))
        ImageDraw.Draw(txt_layer).text((10, 8), "isentropic", font=font_md, fill=(0, 0, 0, 255))
        rot_txt = txt_layer.rotate(-30, expand=True, resample=Image.Resampling.BICUBIC)
        img.paste(rot_txt, (92, 22), rot_txt)

        # Panel 2 (top-right): thin 5px diagonal blue curve crossed directly by horizontal black text.
        blue = (120, 130, 255)
        draw.line([(255, 25), (455, 145)], fill=blue, width=5)
        draw.text((280, 68), "Process", font=ImageFont.truetype(ft._resolve_font_path("bold"), 24), fill=(0, 0, 0))

        # Panel 3 (bottom): gray text right beside a yellow-filled, orange-outlined arrow poking into box corner.
        draw.text((60, 200), "Flow field", font=ImageFont.truetype(ft._resolve_font_path("regular"), 24), fill=(102, 102, 102))
        arrow_poly = [(184, 172), (196, 172), (196, 232), (206, 232), (190, 260), (174, 232), (184, 232)]
        draw.polygon(arrow_poly, fill=(255, 240, 0), outline=(255, 102, 0), width=3)
        img.save(self.ws / "work" / "assets" / "diag_curve.png")

        spec = {
            "items": [
                {"erase_box": [86, 24, 235, 140], "erase_mode": "auto", "pad": 2, "text": ""},
                {"erase_box": [274, 62, 395, 102], "erase_mode": "auto", "pad": 2, "text": ""},
                {"erase_box": [55, 194, 196, 234], "erase_mode": "auto", "pad": 2, "text": ""},
            ]
        }
        (self.ws / "work" / "diag_spec.json").write_text(json.dumps(spec), encoding="utf-8")
        proc = self.run_cli(
            "apply", "--img", "work/assets/diag_curve.png", "--spec", "work/diag_spec.json", "--out", "work/assets/diag_out.png"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("erased 0 pixels", proc.stdout)

        with Image.open(self.ws / "work" / "assets" / "diag_curve.png") as orig_im, Image.open(
            self.ws / "work" / "assets" / "diag_out.png"
        ) as out_im:
            orig = orig_im.convert("RGB")
            px = out_im.convert("RGB")

            # 1) Slanted black text erased completely, while yellow diagonal curve stays >=95% intact.
            black1 = [(x, y) for x in range(86, 235) for y in range(24, 140) if max(px.getpixel((x, y))) < 80]
            self.assertEqual(black1, [], f"slanted black text left behind: {len(black1)} px")
            y_orig = [(x, y) for x in range(86, 235) for y in range(24, 140) if orig.getpixel((x, y))[0] > 200 and orig.getpixel((x, y))[1] > 160 and orig.getpixel((x, y))[2] < 80]
            y_kept = [p for p in y_orig if math.dist(orig.getpixel(p), px.getpixel(p)) < 30]
            self.assertGreater(len(y_orig), 100)
            self.assertGreaterEqual(len(y_kept) / len(y_orig), 0.95, f"yellow diagonal curve damaged: {len(y_kept)}/{len(y_orig)}")

            # 2) Crossing black text erased with zero dark remnants, while flanking blue curve stays blue.
            black2 = [(x, y) for x in range(274, 395) for y in range(62, 102) if max(px.getpixel((x, y))) < 90]
            self.assertEqual(black2, [], f"black text crossing blue curve left behind: {len(black2)} px")
            b_orig = [(x, y) for x in range(274, 395) for y in range(62, 102) if orig.getpixel((x, y))[2] > 220 and orig.getpixel((x, y))[0] < 160]
            b_kept = [p for p in b_orig if px.getpixel(p)[2] > 190 and px.getpixel(p)[0] < 180]
            self.assertGreaterEqual(len(b_kept) / max(1, len(b_orig)), 0.90, f"blue curve damaged: {len(b_kept)}/{len(b_orig)}")

            # 3) Gray text erased while yellow/orange arrow poking into box right edge stays intact.
            gray3 = [
                (x, y)
                for x in range(55, 178)
                for y in range(194, 234)
                if max(px.getpixel((x, y))) < 180 and (max(px.getpixel((x, y))) - min(px.getpixel((x, y)))) < 30
            ]
            self.assertEqual(gray3, [], f"gray text left behind: {len(gray3)} px")
            arr_orig = [(x, y) for x in range(175, 196) for y in range(194, 234) if orig.getpixel((x, y))[0] > 210 and orig.getpixel((x, y))[2] < 60]
            arr_kept = [p for p in arr_orig if math.dist(orig.getpixel(p), px.getpixel(p)) < 35]
            self.assertGreater(len(arr_orig), 100)
            self.assertGreaterEqual(len(arr_kept) / len(arr_orig), 0.90, f"corner arrow damaged: {len(arr_kept)}/{len(arr_orig)}")

    def test_inpaint_dark_on_yellow_shape_with_white_margin_and_inpaint_both_outlined_text_on_coastline(self) -> None:
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (440, 260), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        font_md = ImageFont.truetype(ft._resolve_font_path("regular"), 24)
        font_bd = ImageFont.truetype(ft._resolve_font_path("bold"), 30)

        # Top panel (mirrors img_14): yellow shape (>60% of box) with black outline next to white margin;
        # black text straddles the black outline under inpaint_dark (white margin must not fool fg_bgr!).
        draw.polygon([(115, 24), (410, 24), (410, 120), (50, 120)], fill=(242, 202, 32), outline=(0, 0, 0), width=2)
        draw.text((40, 52), "pollen tube", font=font_md, fill=(0, 0, 0))

        # Bottom panel (mirrors img_37): ocean-blue + land-green divided by a dark-gray diagonal coastline,
        # horizontal yellow line, and magenta "HIGH" with 1px black outline under inpaint_both.
        draw.rectangle([10, 145, 430, 248], fill=(60, 115, 190))
        draw.polygon([(205, 145), (430, 145), (430, 248), (155, 248)], fill=(140, 195, 130))
        draw.line([(205, 145), (155, 248)], fill=(95, 95, 95), width=2)
        draw.line([(10, 196), (430, 196)], fill=(235, 235, 45), width=4)
        draw.text((150, 178), "HIGH", font=font_bd, fill=(235, 0, 235), stroke_width=1, stroke_fill=(0, 0, 0))
        img.save(self.ws / "work" / "assets" / "reg60_guards.png")

        spec = {
            "items": [
                {"erase_box": [34, 42, 230, 92], "erase_mode": "inpaint_dark", "pad": 1, "text": ""},
                {"erase_box": [140, 172, 275, 218], "erase_mode": "inpaint_both", "pad": 1, "text": ""},
            ]
        }
        (self.ws / "work" / "reg60_spec.json").write_text(json.dumps(spec), encoding="utf-8")
        proc = self.run_cli(
            "apply",
            "--img",
            "work/assets/reg60_guards.png",
            "--spec",
            "work/reg60_spec.json",
            "--out",
            "work/assets/reg60_out.png",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        with Image.open(self.ws / "work" / "assets" / "reg60_out.png") as out:
            px = out.convert("RGB")
            # Top panel: zero black text remnants left behind on the yellow polygon / outline.
            dark_top = [(x, y) for x in range(36, 228) for y in range(44, 90) if max(px.getpixel((x, y))) < 60]
            self.assertEqual(dark_top, [], f"black text left behind under inpaint_dark: {len(dark_top)} px")
            # Bottom panel: zero black-outline or magenta remnants left behind from outlined "HIGH".
            dark_bot = [(x, y) for x in range(145, 270) for y in range(175, 215) if max(px.getpixel((x, y))) < 65]
            self.assertEqual(dark_bot, [], f"outlined text left dark ghost under inpaint_both: {len(dark_bot)} px")
            magenta_bot = [
                (x, y)
                for x in range(145, 270)
                for y in range(175, 215)
                if px.getpixel((x, y))[0] > 180 and px.getpixel((x, y))[2] > 180 and px.getpixel((x, y))[1] < 90
            ]
            self.assertEqual(magenta_bot, [], f"magenta remnants left behind: {len(magenta_bot)} px")

    def test_low_conf_drawing_noise_box_does_not_suppress_stroke_candidates(self) -> None:
        from unittest import mock

        from PIL import Image, ImageDraw, ImageFont

        # Crisp dark label on a brown strip; Stage 1 returns a medium-sized low-confidence junk box
        # (smaller than the 25% giant-box filter, failing _keep_reading) covering most of the word.
        # Proposal 1 ensures `clear_of_words` ignores unconfirmed junk boxes so Stage 2 recovers the full label.
        img = Image.new("RGB", (640, 320), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        draw.rectangle([20, 220, 620, 295], fill=(200, 113, 55), outline=(0, 0, 0), width=2)
        font_lg = ImageFont.truetype(ft._resolve_font_path("regular"), 36)
        draw.text((60, 238), "Lithosphere", font=font_lg, fill=(0, 0, 0))
        img_path = self.ws / "work" / "assets" / "low_conf_noise.png"
        out_json = self.ws / "work" / "low_conf_noise_ocr.json"
        img.save(img_path)

        junk_box = (45, 210, 240, 290)  # 195x80 (< 25% height/width guard), overlaps "Lithosph"
        junk_reading = {"text": "ome)", "box": list(junk_box), "conf": 43.0, "pass": "binary-inverted/psm11"}

        def fake_stage1(_src, _lang, _psm, _min_conf, tag):
            if tag == "binary-inverted/psm11":
                return [junk_box], [junk_reading]
            return [], []

        cwd = os.getcwd()
        os.chdir(self.ws)
        try:
            with mock.patch.object(ft_ocr, "_tesseract_pass", side_effect=fake_stage1):
                ft.ocr_figure(img_path, out_json)
        finally:
            os.chdir(cwd)

        data = json.loads(out_json.read_text(encoding="utf-8"))
        texts = [ln["text"] for ln in data["lines"]]
        self.assertTrue(
            any("lithosphere" in t.lower() for t in texts),
            f"low-conf junk box suppressed full label recovery; got {texts}",
        )

    def test_colored_curve_sliced_into_interior_islands_by_crossing_text_survives_erase(self) -> None:
        from PIL import Image, ImageDraw, ImageFont

        # Mirrors a plot curve (e.g. red isotherm) entering the top border of an erase_box, getting sliced into
        # multiple interior islands by crossing bold black letters, and terminating inside the box.
        img = Image.new("RGB", (460, 160), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        red = (205, 18, 18)
        draw.line([(80, 10), (390, 92)], fill=red, width=4)
        font_bd = ImageFont.truetype(ft._resolve_font_path("bold"), 38)
        draw.text((40, 56), "Compression", font=font_bd, fill=(0, 0, 0))
        img.save(self.ws / "work" / "assets" / "sliced_curve.png")

        spec = {
            "items": [
                {"erase_box": [34, 48, 430, 112], "erase_mode": "inpaint_dark", "pad": 2, "text": ""},
            ]
        }
        (self.ws / "work" / "sliced_curve_spec.json").write_text(json.dumps(spec), encoding="utf-8")
        proc = self.run_cli(
            "apply",
            "--img",
            "work/assets/sliced_curve.png",
            "--spec",
            "work/sliced_curve_spec.json",
            "--out",
            "work/assets/sliced_curve_out.png",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        with Image.open(self.ws / "work" / "assets" / "sliced_curve.png") as orig_im, Image.open(
            self.ws / "work" / "assets" / "sliced_curve_out.png"
        ) as out_im:
            orig = orig_im.convert("RGB")
            px = out_im.convert("RGB")
            # Zero black text strokes left behind inside the box.
            dark_left = [(x, y) for x in range(36, 428) for y in range(50, 110) if max(px.getpixel((x, y))) < 70]
            self.assertEqual(dark_left, [], f"black text left behind: {len(dark_left)} px")
            # Interior red curve islands past the crossing letters (x >= 260, ending at x=390 inside box) survive.
            tail_orig = [
                (x, y)
                for x in range(260, 395)
                for y in range(50, 110)
                if orig.getpixel((x, y))[0] > 150 and orig.getpixel((x, y))[1] < 70 and orig.getpixel((x, y))[2] < 70
            ]
            tail_kept = [
                p for p in tail_orig if px.getpixel(p)[0] > 140 and px.getpixel(p)[1] < 95 and px.getpixel(p)[2] < 95
            ]
            self.assertGreater(len(tail_orig), 100)
            self.assertGreaterEqual(
                len(tail_kept) / len(tail_orig),
                0.90,
                f"sliced red curve interior tail was erased: {len(tail_kept)}/{len(tail_orig)}",
            )

    def test_vertical_edge_label_anti_aliased_fringe_is_fully_erased_without_breaking_real_gridline(self) -> None:
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (480, 340), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        font_bd = ImageFont.truetype(ft._resolve_font_path("bold"), 28)

        # 1) Vertical Y-axis label right at the left image boundary (x0=0), mirroring Moody diagram:
        # anti-aliased gray fringe rows next to horizontal strokes must NOT be mistaken for distinct-color gridlines.
        tmp = Image.new("RGBA", (260, 38), (255, 255, 255, 0))
        ImageDraw.Draw(tmp).text((6, 4), "Friction Factor", font=font_bd, fill=(0, 0, 0, 255))
        rot = tmp.transpose(Image.Transpose.ROTATE_90)
        img.paste(rot, (2, 35), rot)

        # 2) Red horizontal gridline continuing past both box edges + red text right underneath it:
        # the real gridline continuing past the ROI must remain intact.
        red = (190, 20, 20)
        draw.line([(90, 180), (460, 180)], fill=red, width=2)
        draw.text((140, 184), "Boiling point", font=ImageFont.truetype(ft._resolve_font_path("bold"), 22), fill=red)
        img.save(self.ws / "work" / "assets" / "aa_fringe.png")

        spec = {
            "items": [
                {"erase_box": [0, 30, 42, 300], "erase_mode": "solid", "pad": 1, "angle": 90, "text": ""},
                {"erase_box": [134, 179, 320, 214], "erase_mode": "inpaint_dark", "pad": 2, "text": ""},
            ]
        }
        (self.ws / "work" / "aa_fringe_spec.json").write_text(json.dumps(spec), encoding="utf-8")
        proc = self.run_cli(
            "apply",
            "--img",
            "work/assets/aa_fringe.png",
            "--spec",
            "work/aa_fringe_spec.json",
            "--out",
            "work/assets/aa_fringe_out.png",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        with Image.open(self.ws / "work" / "assets" / "aa_fringe_out.png") as out_im:
            px = out_im.convert("RGB")
            # Zero gray/black anti-aliased fringe left on the vertical axis margin.
            left_rem = [(x, y) for x in range(0, 42) for y in range(30, 300) if min(px.getpixel((x, y))) < 235]
            self.assertEqual(left_rem, [], f"vertical edge AA fringe left behind: {len(left_rem)} px")
            # Real horizontal red gridline continuing past the ROI survives >=90%.
            line_cols = [x for x in range(134, 320) if px.getpixel((x, 180))[0] > 140 and px.getpixel((x, 180))[1] < 100]
            self.assertGreaterEqual(
                len(line_cols) / (320 - 134),
                0.90,
                f"real continuing red gridline damaged: {len(line_cols)}/{320 - 134}",
            )

    def test_slanted_angle_oriented_erase_preserves_corner_arrow_and_ticks(self) -> None:
        from PIL import Image, ImageDraw, ImageFont

        img = Image.new("RGB", (460, 460), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        font_bd = ImageFont.truetype(ft._resolve_font_path("bold"), 26)
        red = (200, 15, 15)

        # Slanted -60 deg text along the main diagonal of [90, 60, 330, 380].
        txt = Image.new("RGBA", (320, 44), (255, 255, 255, 0))
        ImageDraw.Draw(txt).text((12, 6), "Silt Separate (%)", font=font_bd, fill=(*red, 255))
        rot = txt.rotate(-60, expand=True, resample=Image.Resampling.BICUBIC)
        cx, cy = 210, 220
        img.paste(rot, (cx - rot.width // 2, cy - rot.height // 2), rot)

        # Place tick number "50" in the lower-left empty corner and an arrow line in the upper-right empty corner
        # — both strictly INSIDE the axis-aligned erase_box [90, 60, 330, 380], OUTSIDE the rotated -60 deg band!
        draw.text((100, 315), "50", font=font_bd, fill=red)
        draw.line([(260, 72), (322, 178)], fill=red, width=4)
        img.save(self.ws / "work" / "assets" / "slanted_erase.png")

        spec = {
            "items": [
                {
                    "erase_box": [90, 60, 330, 380],
                    "erase_mode": "auto",
                    "pad": 3,
                    "angle": -60,
                    "text": "",
                }
            ]
        }
        (self.ws / "work" / "slanted_erase_spec.json").write_text(json.dumps(spec), encoding="utf-8")
        proc = self.run_cli(
            "apply",
            "--img",
            "work/assets/slanted_erase.png",
            "--spec",
            "work/slanted_erase_spec.json",
            "--out",
            "work/assets/slanted_erase_out.png",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        with Image.open(self.ws / "work" / "assets" / "slanted_erase.png") as orig_im, Image.open(
            self.ws / "work" / "assets" / "slanted_erase_out.png"
        ) as out_im:
            orig = orig_im.convert("RGB")
            px = out_im.convert("RGB")

            # Center band along the slanted text must have zero red ink left.
            band_rem = [
                (x, y)
                for x in range(175, 245)
                for y in range(180, 260)
                if px.getpixel((x, y))[0] > 140 and px.getpixel((x, y))[1] < 120
            ]
            self.assertEqual(band_rem, [], f"slanted text not erased in center band: {len(band_rem)} px")

            # Both corner tick "50" and corner red arrow must survive untouched (>=98%).
            tick_orig = [(x, y) for x in range(95, 145) for y in range(310, 355) if orig.getpixel((x, y))[1] < 120]
            tick_kept = [p for p in tick_orig if px.getpixel(p) == orig.getpixel(p)]
            self.assertGreater(len(tick_orig), 40)
            self.assertGreaterEqual(len(tick_kept) / len(tick_orig), 0.98, "corner tick '50' was clipped by slanted erase")

            arr_orig = [(x, y) for x in range(255, 326) for y in range(68, 184) if orig.getpixel((x, y))[1] < 120]
            arr_kept = [p for p in arr_orig if px.getpixel(p) == orig.getpixel(p)]
            self.assertGreater(len(arr_orig), 80)
            self.assertGreaterEqual(len(arr_kept) / len(arr_orig), 0.98, "corner arrow was clipped by slanted erase")

    def test_auto_mode_uses_inpaint_on_smooth_gradient_without_flat_patch_seam(self) -> None:
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont

        # Smooth vertical cyan sky gradient (mirrors Atmospheric EM Opacity: bg_std ~ 6 < 10, p90-p10 ~ 24).
        h, w = 220, 420
        arr = np.zeros((h, w, 3), dtype=np.uint8)
        for y in range(h):
            t = y / max(1, h - 1)
            arr[y, :, 0] = int(round(195 - 75 * t))  # R
            arr[y, :, 1] = int(round(232 - 22 * t))  # G
            arr[y, :, 2] = 242  # B
        img = Image.fromarray(arr, mode="RGB")
        draw = ImageDraw.Draw(img)
        font_md = ImageFont.truetype(ft._resolve_font_path("regular"), 22)
        draw.text((70, 52), "Radio waves observable", font=font_md, fill=(10, 10, 10))
        draw.text((70, 86), "from Earth surface.", font=font_md, fill=(10, 10, 10))
        img.save(self.ws / "work" / "assets" / "grad_sky.png")

        import cv2

        bgr = cv2.imread(str(self.ws / "work" / "assets" / "grad_sky.png"))
        appear = ft._estimate_box_appearance(bgr, 60, 44, 340, 126)
        self.assertFalse(appear["bg_uniform"], f"smooth gradient misclassified as uniform: {appear}")

        spec = {"items": [{"erase_box": [60, 44, 340, 126], "erase_mode": "auto", "pad": 3, "text": ""}]}
        (self.ws / "work" / "grad_spec.json").write_text(json.dumps(spec), encoding="utf-8")
        proc = self.run_cli(
            "apply",
            "--img",
            "work/assets/grad_sky.png",
            "--spec",
            "work/grad_spec.json",
            "--out",
            "work/assets/grad_out.png",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        out_arr = np.array(Image.open(self.ws / "work" / "assets" / "grad_out.png").convert("RGB"), dtype=np.int16)
        # Compare erased interior against the clean gradient background outside the box on the same rows.
        interior = out_arr[48:122, 68:332]
        reference = out_arr[48:122, 10:40].mean(axis=1, keepdims=True)
        max_err = float(np.max(np.abs(interior - reference)))
        self.assertLess(max_err, 8.0, f"auto mode left a flat seam on smooth gradient (max_err={max_err:.1f})")

    def test_auto_mode_erases_dual_polarity_drop_shadow_text(self) -> None:
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont

        # Bright yellow label with a heavy black drop shadow on a mid-tone sky/cloud backdrop.
        img = Image.new("RGB", (380, 140), (130, 148, 165))
        draw = ImageDraw.Draw(img)
        font_bd = ImageFont.truetype(ft._resolve_font_path("bold"), 30)
        draw.text((48, 49), "Photosynthesis", font=font_bd, fill=(10, 10, 10))  # drop shadow
        draw.text((45, 46), "Photosynthesis", font=font_bd, fill=(255, 240, 80))  # bright foreground
        img.save(self.ws / "work" / "assets" / "shadow_lbl.png")

        import cv2

        bgr = cv2.imread(str(self.ws / "work" / "assets" / "shadow_lbl.png"))
        appear = ft._estimate_box_appearance(bgr, 36, 36, 320, 92)
        self.assertTrue(appear.get("dual_polarity"), f"drop-shadow text not detected as dual_polarity: {appear}")

        spec = {"items": [{"erase_box": [36, 36, 320, 92], "erase_mode": "auto", "pad": 3, "text": ""}]}
        (self.ws / "work" / "shadow_spec.json").write_text(json.dumps(spec), encoding="utf-8")
        proc = self.run_cli(
            "apply",
            "--img",
            "work/assets/shadow_lbl.png",
            "--spec",
            "work/shadow_spec.json",
            "--out",
            "work/assets/shadow_out.png",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

        out_arr = np.array(Image.open(self.ws / "work" / "assets" / "shadow_out.png").convert("RGB"), dtype=np.int16)
        patch = out_arr[36:92, 36:320]
        # Neither bright yellow text nor dark drop-shadow ghosts remain.
        dark_ghosts = int(np.count_nonzero(np.mean(patch, axis=2) < 95))
        bright_ghosts = int(np.count_nonzero(np.mean(patch, axis=2) > 190))
        self.assertEqual(dark_ghosts, 0, f"drop-shadow dark ghost left behind: {dark_ghosts} px")
        self.assertEqual(bright_ghosts, 0, f"bright yellow text left behind: {bright_ghosts} px")


class TestCrossPlatformFontDiscovery(unittest.TestCase):
    def test_windows_font_resolution_and_linux_fallback(self) -> None:
        from unittest import mock
        from figure_translator import validation as val

        win_segoe = r"C:\Windows\Fonts\segoeui.ttf"
        win_segoe_bi = r"C:\Windows\Fonts\segoeuiz.ttf"
        linux_dejavu = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"

        with (
            mock.patch.object(val.sys, "platform", "win32"),
            mock.patch.dict(val.os.environ, {"WINDIR": r"C:\Windows", "LOCALAPPDATA": ""}, clear=False),
            mock.patch.object(val.os.path, "isfile", side_effect=lambda p: p in {win_segoe, win_segoe_bi}),
        ):
            self.assertEqual(val._resolve_font_path("regular"), win_segoe)
            self.assertEqual(val._resolve_font_path("bold", italic=True), win_segoe_bi)

        # When Windows native fonts are missing, falls back to Linux default font candidates
        with (
            mock.patch.object(val.sys, "platform", "win32"),
            mock.patch.dict(val.os.environ, {"WINDIR": r"C:\Windows", "LOCALAPPDATA": ""}, clear=False),
            mock.patch.object(val.os.path, "isfile", side_effect=lambda p: p == linux_dejavu),
        ):
            self.assertEqual(val._resolve_font_path("regular"), linux_dejavu)

    def test_macos_font_resolution_and_linux_fallback(self) -> None:
        from unittest import mock
        from figure_translator import validation as val

        mac_arial = "/System/Library/Fonts/Supplemental/Arial.ttf"
        linux_inter = "/usr/share/fonts/opentype/inter/Inter-Regular.otf"

        with (
            mock.patch.object(val.sys, "platform", "darwin"),
            mock.patch.object(val.os.path, "isfile", side_effect=lambda p: p == mac_arial),
        ):
            self.assertEqual(val._resolve_font_path("regular"), mac_arial)

        # When macOS native fonts are missing, falls back to Linux default font candidates
        with (
            mock.patch.object(val.sys, "platform", "darwin"),
            mock.patch.object(val.os.path, "isfile", side_effect=lambda p: p == linux_inter),
        ):
            self.assertEqual(val._resolve_font_path("regular"), linux_inter)


if __name__ == "__main__":
    unittest.main()
