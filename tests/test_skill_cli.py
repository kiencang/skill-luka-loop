"""End-to-end tests of the three skill entry points, run the way SKILL.md tells the agent to run them.

Each test works in a fresh temporary workspace (the agent's working directory on the Gemini Task server) and calls
`python -B scripts/<name>.py ...` in a subprocess. The same scenarios run twice: once with PyMuPDF and once with
the fallback stack forced (`LUKA_FORCE_COMPAT=1`: pypdf + pdfplumber + Pillow + pdftoppm), which is what the
server falls back to when it cannot install PyMuPDF.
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
FIXTURES = REPO_ROOT / "tests" / "fixtures"
SAMPLES = REPO_ROOT / "tests" / "layout_samples"

HAS_PYMUPDF = importlib.util.find_spec("pymupdf") is not None
HAS_FALLBACK = all(importlib.util.find_spec(m) is not None for m in ("pypdf", "pdfplumber", "PIL")) and bool(
    shutil.which("pdftoppm")
)

DRAFT_TEMPLATE = (
    "<!DOCTYPE html><html lang=\"vi\"><head><meta charset=\"utf-8\"><title>Bản dịch thử</title>"
    "<style>:root{{--font-sans:'Inter',sans-serif}}html{{font-size:18px}}body{{font-family:var(--font-sans)}}</style></head>"
    "<body><section id=\"pdf-page-1\" class=\"pdf-page\" data-page=\"1\"><h1 id=\"top\">Tiêu đề</h1>"
    "<p>{body}</p><figure><img src=\"assets/{img}\" alt=\"Hình 1\"><figcaption>Hình 1</figcaption></figure>"
    "<a href=\"#top\">Lên đầu</a></section></body></html>"
)


class _Workspace(unittest.TestCase):
    """Fresh agent working directory with input/ and helpers to run the skill scripts in it."""

    force_compat = False

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="skill_luka_")
        self.ws = Path(self._tmp.name)
        (self.ws / "input").mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_script(self, script: str, *args: str, expect_ok: bool = True) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        env.pop("LUKA_FORCE_COMPAT", None)
        if self.force_compat:
            env["LUKA_FORCE_COMPAT"] = "1"
        proc = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / script), *args],
            cwd=self.ws, env=env, capture_output=True, text=True, encoding="utf-8", timeout=600,
        )
        if expect_ok and proc.returncode != 0:
            self.fail(f"{script} {' '.join(args)} exited {proc.returncode}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        return proc

    def copy_input(self, src: Path, name: str | None = None) -> str:
        dest = self.ws / "input" / (name or src.name)
        shutil.copyfile(src, dest)
        return f"input/{dest.name}"

    def extract(self, pdf_rel: str) -> dict:
        proc = self.run_script("extract_pdf_assets.py", "extract", "--pdf", pdf_rel, "--out-dir", "work/assets")
        self.assertIn("Resolved PDF ->", proc.stdout)
        return json.loads((self.ws / "work" / "assets" / "manifest.json").read_text(encoding="utf-8"))

    def write_draft(self, body: str = "Nội dung", img: str = "fig.png") -> None:
        (self.ws / "work").mkdir(exist_ok=True)
        (self.ws / "work" / "draft.html").write_text(DRAFT_TEMPLATE.format(body=body, img=img), encoding="utf-8")

    def pack(self, out: str = "artifacts/file_generation/ttl=63d/output/thu_layout_vi.html", *extra: str,
             expect_ok: bool = True) -> subprocess.CompletedProcess[str]:
        return self.run_script("pack_html.py", "--html", "work/draft.html", "--out", out, *extra, expect_ok=expect_ok)


class _FlowB:
    """Luồng B: extract -> render/crop -> pack, on the repository's sample PDFs (mixin: run per engine below)."""

    def test_extract_journal_sample(self) -> None:
        meta = self.extract(self.copy_input(SAMPLES / "journal_2col_academic.pdf"))
        self.assertEqual(meta["total_pages"], 4)
        self.assertGreaterEqual(len(meta["figures"]), 3)
        for fig in meta["figures"]:
            with self.subTest(fig=fig["file"]):
                self.assertTrue((self.ws / "work" / "assets" / fig["file"]).is_file())
                self.assertEqual(len(fig["box"]), 4)
                self.assertTrue(all(0.0 <= v <= 1.0 for v in fig["box"]))
                self.assertIn(fig["placement"], ("figure", "table_cell"))
        self.assertEqual(meta["manual_crop_pages"], [])

    def test_extract_reports_scanned_pages(self) -> None:
        meta = self.extract(self.copy_input(SAMPLES / "executive_magazine_mixed.pdf"))
        self.assertEqual(meta["total_pages"], 3)
        self.assertIn(3, meta["scanned_pages"])

    def test_extract_handles_shell_metacharacters_in_filename(self) -> None:
        name = "bao cao $(whoami) `id` 'x'.pdf"
        meta = self.extract(self.copy_input(FIXTURES / "synthetic_urban_benchmark.pdf", name))
        self.assertTrue(meta["pdf"].endswith(".pdf"))

    def test_render_then_crop_then_pack(self) -> None:
        pdf = self.copy_input(SAMPLES / "product_datasheet_grid.pdf")
        proc = self.run_script("extract_pdf_assets.py", "render", "--pdf", pdf, "--out-dir", "work/pages", "--pages", "1-2")
        self.assertTrue((self.ws / "work/pages/page_1.png").is_file(), proc.stdout)
        self.assertTrue((self.ws / "work/pages/page_2.png").is_file())
        spec = [{"page_png": "work/pages/page_1.png", "box": [0.1, 0.1, 0.6, 0.5], "out_name": "fig_p1_x.png"}]
        (self.ws / "work" / "crop_spec.json").write_text(json.dumps(spec), encoding="utf-8")
        self.run_script("extract_pdf_assets.py", "crop", "--spec", "work/crop_spec.json", "--out-dir", "work/assets")
        self.assertTrue((self.ws / "work/assets/fig_p1_x.png").is_file())

        self.write_draft(img="fig_p1_x.png")
        proc = self.pack("artifacts/file_generation/ttl=63d/output/datasheet_layout_vi.html", "--clean-dir", "work")
        self.assertIn("[QA PASS]", proc.stdout)
        self.assertIn("Cleaned temp directory ->", proc.stdout)
        self.assertFalse((self.ws / "work").exists())
        out = self.ws / "artifacts/file_generation/ttl=63d/output/datasheet_layout_vi.html"
        html = out.read_text(encoding="utf-8")
        self.assertIn('src="data:image/', html)
        self.assertIn('http-equiv="Content-Security-Policy"', html)
        self.assertNotIn("assets/fig_p1_x.png", html)

    def test_dense_vector_page(self) -> None:
        # A scatter plot of 90,000 strokes (~3.8 MB content stream). PyMuPDF analyses it as usual; the fallback
        # engine would interpret that stream in pure Python several times, so it hands the page to render+crop.
        import time

        start = time.monotonic()
        meta = self.extract(self.copy_input(REPO_ROOT / "tests" / "heavy" / "dense_scatter.pdf"))
        elapsed = time.monotonic() - start
        if self.force_compat:
            self.assertEqual(meta["manual_crop_pages"], [1])
            self.assertEqual(meta["figures"], [])
            self.assertLess(elapsed, 30, "a skipped page must not be parsed")
        else:
            self.assertEqual(meta["manual_crop_pages"], [])
            self.assertGreaterEqual(len(meta["figures"]), 1)

    def test_render_rejects_page_range_past_end(self) -> None:
        pdf = self.copy_input(SAMPLES / "product_datasheet_grid.pdf")
        proc = self.run_script("extract_pdf_assets.py", "render", "--pdf", pdf, "--pages", "1-3", expect_ok=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("out of valid range", proc.stderr)


class TestFlowBPyMuPDF(_FlowB, _Workspace):
    pass


@unittest.skipUnless(HAS_FALLBACK, "fallback stack (pypdf + pdfplumber + Pillow + pdftoppm) not installed")
class TestFlowBFallback(_FlowB, _Workspace):
    force_compat = True


@unittest.skipUnless(HAS_PYMUPDF or HAS_FALLBACK, "no PDF engine available")
class TestPackAutoQA(_Workspace):
    """pack_html.py is the last gate before the HTML reaches the user: injected markup must never get through."""

    def setUp(self) -> None:
        super().setUp()
        assets = self.ws / "work" / "assets"
        assets.mkdir(parents=True)
        shutil.copyfile(FIXTURES / "tiny.png", assets / "fig.png")

    def test_clean_draft_passes_and_auto_numbers_on_collision(self) -> None:
        self.write_draft()
        first = self.pack()
        second = self.pack()
        self.assertIn("Embedded images into HTML ->", first.stdout)
        self.assertIn("auto-numbered", second.stdout)
        out_dir = self.ws / "artifacts/file_generation/ttl=63d/output"
        self.assertTrue((out_dir / "thu_layout_vi.html").is_file())
        self.assertTrue((out_dir / "thu_layout_vi_2.html").is_file())

    def test_output_name_and_title_become_ascii(self) -> None:
        self.write_draft()
        proc = self.pack("artifacts/file_generation/ttl=63d/output/Báo cáo $(id);#1_layout_vi.html")
        out_dir = self.ws / "artifacts/file_generation/ttl=63d/output"
        names = [p.name for p in out_dir.iterdir()]
        self.assertEqual(names, ["Bao_cao_id_1_layout_vi.html"], proc.stdout)
        self.assertIn("<title>Ban dich thu</title>", (out_dir / names[0]).read_text(encoding="utf-8"))

    def test_injected_markup_is_rejected_and_nothing_is_written(self) -> None:
        payloads = {
            "inline script": "<script>alert(1)</script>",
            "event handler": "<img src=x onerror=alert(1)>",
            "javascript link": '<a href="javascript:alert(1)">x</a>',
            "entity-encoded javascript": '<a href=" jav&#x61;script:alert(1)">x</a>',
            "iframe": '<iframe src="https://evil.example"></iframe>',
            "svg javascript link": '<svg><a href="javascript:alert(1)"><text>x</text></a></svg>',
            "object": '<object data="x.swf"></object>',
            "meta refresh": '<meta http-equiv="refresh" content="0;url=https://evil.example">',
            "form": '<form action="https://evil.example"><input></form>',
            "css beacon": "<style>body{background:url(https://evil.example/t.png)}</style>",
            "latex href": r"\( \href{javascript:alert(1)}{x} \)",
            "base tag": '<base href="https://evil.example/">',
            "remote script": '<script src="https://evil.example/x.js"></script>',
            "mathjax clobbering": '<div id="MathJax"></div>',
        }
        for label, payload in payloads.items():
            with self.subTest(payload=label):
                self.write_draft(body=payload)
                proc = self.pack(expect_ok=False)
                self.assertEqual(proc.returncode, 1, proc.stdout)
                self.assertIn("HTML Auto-QA FAILED", proc.stderr)
                self.assertFalse((self.ws / "artifacts").exists(), "a failed QA run must not write output")
                self.assertTrue((self.ws / "work" / "draft.html").is_file(), "work/ must be kept for the fix")

    def test_leftover_intermediate_tags_are_rejected(self) -> None:
        for leftover in ("[FIG: fig_p1_1.png]", "[HEADER]", "<!-- cont -->", "[/CALLOUT]"):
            with self.subTest(leftover=leftover):
                self.write_draft(body=f"Câu văn {leftover}")
                proc = self.pack(expect_ok=False)
                self.assertEqual(proc.returncode, 1)
                self.assertIn("HTML Auto-QA FAILED", proc.stderr)

    def test_image_src_cannot_escape_work_dir(self) -> None:
        (self.ws / "input" / "secret.png").write_bytes((FIXTURES / "tiny.png").read_bytes())
        self.write_draft(img="../../input/secret.png")  # becomes assets/../../input/secret.png
        proc = self.pack(expect_ok=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("Path traversal blocked", proc.stderr)

    def test_clean_dir_refuses_anything_but_work(self) -> None:
        keep = self.ws / "input" / "keep.txt"
        keep.write_text("x", encoding="utf-8")
        self.write_draft()
        for bad in ("input", ".", "..", "artifacts"):
            with self.subTest(clean_dir=bad):
                proc = self.pack("artifacts/file_generation/ttl=63d/output/c_layout_vi.html", "--clean-dir", bad,
                                 expect_ok=False)
                self.assertEqual(proc.returncode, 1)
                self.assertIn("Refusing to clean", proc.stderr)
        self.assertTrue(keep.is_file())
        self.assertFalse((self.ws / "artifacts/file_generation/ttl=63d/output/c_layout_vi.html").exists())


class _FlowA:
    """Luồng A: inspect -> split on a synthetic book with bookmarks (mixin: run per engine below)."""

    def _make_book(self) -> str:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from _book_splitter_helpers import _make_tier0_book

        path = self.ws / "input" / "book.pdf"
        _make_tier0_book(path)
        return "input/book.pdf"

    def test_inspect_then_split(self) -> None:
        pdf = self._make_book()
        self.run_script("split_pdf_book.py", "inspect", "--pdf", pdf, "--plan-out", "work/split_plan.json")
        plan = json.loads((self.ws / "work" / "split_plan.json").read_text(encoding="utf-8"))
        self.assertTrue(plan)
        proc = self.run_script("split_pdf_book.py", "split", "--pdf", pdf, "--spec", "work/split_plan.json",
                               "--clean-dir", "work")
        out_root = self.ws / "artifacts/file_generation/ttl=63d/intermediate/book-split"
        parts = sorted(out_root.rglob("*.pdf"))
        self.assertGreaterEqual(len(parts), 2, proc.stdout)
        self.assertFalse((self.ws / "work").exists())

    def test_split_refuses_out_dir_outside_book_split(self) -> None:
        pdf = self._make_book()
        self.run_script("split_pdf_book.py", "inspect", "--pdf", pdf, "--plan-out", "work/split_plan.json")
        proc = self.run_script("split_pdf_book.py", "split", "--pdf", pdf, "--spec", "work/split_plan.json",
                               "--out-dir", "input", expect_ok=False)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("Refusing --out-dir outside", proc.stderr)


@unittest.skipUnless(HAS_PYMUPDF, "PyMuPDF not installed")
class TestFlowAPyMuPDF(_FlowA, _Workspace):
    pass


@unittest.skipUnless(HAS_FALLBACK, "fallback stack (pypdf + pdfplumber + Pillow + pdftoppm) not installed")
class TestFlowAFallback(_FlowA, _Workspace):
    force_compat = True


if __name__ == "__main__":
    unittest.main()
