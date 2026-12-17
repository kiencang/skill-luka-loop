"""Tests for long-document chunk planning, Markdown verification, HTML assembly and CLI integration."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
LUKA_DIR = SCRIPTS_DIR / "luka"

if str(LUKA_DIR) not in sys.path:
    sys.path.insert(0, str(LUKA_DIR))

import chunk_ops  # noqa: E402


def _make_tiny_png(width: int = 8, height: int = 8, rgb: tuple[int, int, int] = (30, 100, 200)) -> bytes:
    """Build a valid tiny RGB PNG using stdlib zlib only (no Pillow required)."""
    raw_row = b"\x00" + bytes(rgb) * width
    idat = zlib.compress(raw_row * height)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _base_theme_head(with_mathjax: bool = False) -> str:
    mj = (
        '\n  <script id="MathJax-script" async '
        'src="https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/tex-mml-chtml.js"></script>'
        if with_mathjax
        else ""
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="vi">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        "  <title>Test Long Document</title>\n"
        "  <style>\n"
        "    :root { --font-sans: 'Inter', 'Segoe UI', Arial, sans-serif; --page-width: 780px; --page-pad-x: 52px; }\n"
        "    html { font-size: 18px; }\n"
        "    body { font-family: var(--font-sans); font-size: 1rem; }\n"
        "    .pdf-page { max-width: var(--page-width); padding: 40px var(--page-pad-x); height: auto; }\n"
        "  </style>"
        f"{mj}\n"
        "</head>\n"
    )


def _write_manifest(root: Path, total_pages: int, figures: list[dict] | None = None,
                    scanned: list[int] | None = None, manual: list[int] | None = None) -> Path:
    manifest_path = root / "work" / "assets" / "manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "pdf": str(root / "input" / "book.pdf"),
        "dpi": 180,
        "total_pages": total_pages,
        "scanned_pages": scanned or [],
        "manual_crop_pages": manual or [],
        "figures": figures or [],
    }
    manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest_path


class TestPlanChunks(unittest.TestCase):
    def test_balanced_chunk_splitting_and_manifest_filtering(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            figs = [
                {"file": "fig_p2_1.png", "page": 2, "source": "raster"},
                {"file": "fig_p14_1.png", "page": 14, "source": "vector"},
                {"file": "fig_p38_1.png", "page": 38, "source": "hybrid"},
                {"file": "fig_p50_1.png", "page": 50, "source": "raster"},
            ]
            manifest = _write_manifest(root, total_pages=50, figures=figs, scanned=[5, 42], manual=[26])

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                plan = chunk_ops.plan_chunks(manifest, out_dir=root / "work" / "chunks", max_pages=15, repo_root=root)

            self.assertEqual(plan["total_pages"], 50)
            self.assertEqual([(c["start_page"], c["end_page"]) for c in plan["chunks"]], [
                (1, 13), (14, 26), (27, 38), (39, 50),
            ])
            self.assertEqual([c["figure_count"] for c in plan["chunks"]], [1, 1, 1, 1])
            self.assertEqual(plan["chunks"][0]["scanned_pages"], [5])
            self.assertEqual(plan["chunks"][1]["manual_crop_pages"], [26])
            self.assertEqual(plan["chunks"][3]["scanned_pages"], [42])
            self.assertEqual(plan["draft_html"], "work/draft.html")

            # Verify LF endings and per-chunk manifest contents
            plan_bytes = (root / "work" / "chunks" / "plan.json").read_bytes()
            self.assertNotIn(b"\r\n", plan_bytes)
            c2_manifest = json.loads((root / plan["chunks"][1]["manifest_file"]).read_text(encoding="utf-8"))
            self.assertEqual([f["file"] for f in c2_manifest["figures"]], ["fig_p14_1.png"])
            self.assertEqual(c2_manifest["manual_crop_pages"], [26])
            self.assertEqual(c2_manifest["scanned_pages"], [])
            self.assertIn("Planned 4 chunks for 50 pages", buf.getvalue())

    def test_plan_chunks_validation_rejects_bad_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            manifest = _write_manifest(root, total_pages=25)
            with self.assertRaisesRegex(ValueError, "--max-pages"):
                chunk_ops.plan_chunks(manifest, max_pages=4, repo_root=root)
            with self.assertRaisesRegex(ValueError, "--max-pages"):
                chunk_ops.plan_chunks(manifest, max_pages=51, repo_root=root)

            bad = _write_manifest(root, total_pages=501)
            with self.assertRaisesRegex(ValueError, "total_pages"):
                chunk_ops.plan_chunks(bad, repo_root=root)

            bool_manifest = root / "work" / "assets" / "bool.json"
            bool_manifest.write_text('{"total_pages": true, "figures": []}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "total_pages"):
                chunk_ops.plan_chunks(bool_manifest, repo_root=root)

    def test_plan_chunks_default_max_pages_is_20(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            manifest = _write_manifest(root, total_pages=60)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                plan = chunk_ops.plan_chunks(manifest, out_dir=root / "work" / "chunks", repo_root=root)

            self.assertEqual(plan["max_pages_per_chunk"], 20)
            self.assertEqual(
                [(c["start_page"], c["end_page"]) for c in plan["chunks"]],
                [(1, 20), (21, 40), (41, 60)],
            )
            self.assertIn("Planned 3 chunks for 60 pages (max 20 pages/chunk)", buf.getvalue())


HAS_PYMUPDF = importlib.util.find_spec("pymupdf") is not None
HAS_COMPAT_LIBS = all(importlib.util.find_spec(m) is not None for m in ("pypdf", "pdfplumber", "PIL"))


def _write_numbered_pdf(path: Path, pages: int, *, link_to_image_page: bool = False) -> None:
    """A PDF whose page N reads `Original page N`, so a chunk PDF shows which source pages it holds.

    With `link_to_image_page`, the last page carries an image and page 1 links to it.
    """
    import pymupdf

    path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    for n in range(1, pages + 1):
        doc.new_page().insert_text((72, 72), f"Original page {n}")
    if link_to_image_page:
        doc[-1].insert_image(pymupdf.Rect(72, 100, 300, 328), stream=_make_tiny_png(64, 64))
        doc[0].insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(72, 60, 200, 80), "page": pages - 1})
    doc.save(str(path))
    doc.close()


def _page_texts(path: Path) -> list[str]:
    import pymupdf

    with pymupdf.open(path) as doc:
        return [page.get_text().strip() for page in doc]


def _write_book_manifest(root: Path, total_pages: int) -> Path:
    manifest = _write_manifest(root, total_pages=total_pages)
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["pdf"] = "book.pdf"  # extract writes the file name only
    manifest.write_text(json.dumps(data) + "\n", encoding="utf-8", newline="\n")
    return manifest


@unittest.skipUnless(HAS_PYMUPDF, "PyMuPDF is needed to build and read the test PDF")
class TestPlanChunksPdf(unittest.TestCase):
    def test_each_chunk_pdf_holds_its_pages_plus_the_next_page_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_numbered_pdf(root / "input" / "book.pdf", 41)
            manifest = _write_book_manifest(root, 41)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                plan = chunk_ops.plan_chunks(
                    manifest, out_dir=root / "work" / "chunks", pdf_path=root / "input" / "book.pdf", repo_root=root
                )

            chunks = plan["chunks"]
            self.assertEqual([c["pages"] for c in chunks], ["1-14", "15-28", "29-41"])
            self.assertEqual([c["lookahead_page"] for c in chunks], [15, 29, None])
            self.assertEqual([c["pdf_file"] for c in chunks],
                             [f"work/chunks/chunk_0{i}.pdf" for i in (1, 2, 3)])
            for c, first, last in zip(chunks, (1, 15, 29), (15, 29, 41)):
                texts = _page_texts(root / c["pdf_file"])
                self.assertEqual(texts, [f"Original page {n}" for n in range(first, last + 1)], c["id"])
            # The chunk manifest is all a subagent reads: it must carry the PDF, lookahead and neighbour files too.
            manifests = [json.loads((root / c["manifest_file"]).read_text(encoding="utf-8")) for c in chunks]
            self.assertEqual([m["pdf_file"] for m in manifests], [c["pdf_file"] for c in chunks])
            self.assertEqual([m["lookahead_page"] for m in manifests], [15, 29, None])
            self.assertEqual([m["md_file"] for m in manifests], [f"work/chunks/chunk_0{i}.md" for i in (1, 2, 3)])
            self.assertEqual([m["html_file"] for m in manifests],
                             [f"work/chunks/chunk_0{i}_sections.html" for i in (1, 2, 3)])
            self.assertEqual([m["prev_md_file"] for m in manifests],
                             [None, "work/chunks/chunk_01.md", "work/chunks/chunk_02.md"])
            self.assertEqual([m["carry_in_file"] for m in manifests],
                             [None, "work/chunks/chunk_01_carry.md", "work/chunks/chunk_02_carry.md"])
            self.assertEqual([m["carry_out_file"] for m in manifests],
                             ["work/chunks/chunk_01_carry.md", "work/chunks/chunk_02_carry.md", None])
            out = buf.getvalue()
            self.assertIn("pdf=work/chunks/chunk_02.pdf (pages 15-28, +p29 read-only)", out)
            self.assertIn("pdf=work/chunks/chunk_03.pdf (pages 29-41)", out)

    def test_a_pdf_that_does_not_match_the_manifest_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_numbered_pdf(root / "input" / "book.pdf", 40)
            _write_numbered_pdf(root / "input" / "other.pdf", 41)
            manifest = _write_book_manifest(root, 41)
            with self.assertRaisesRegex(ValueError, "40 pages but manifest.json has total_pages=41"):
                chunk_ops.plan_chunks(manifest, pdf_path=root / "input" / "book.pdf", repo_root=root)
            with self.assertRaisesRegex(ValueError, "is not the PDF manifest.json was extracted from"):
                chunk_ops.plan_chunks(manifest, pdf_path=root / "input" / "other.pdf", repo_root=root)
            with self.assertRaisesRegex(FileNotFoundError, "--pdf file not found"):
                chunk_ops.plan_chunks(manifest, pdf_path=root / "input" / "missing.pdf", repo_root=root)
            self.assertFalse((root / "work" / "chunks" / "plan.json").exists())

    def test_without_pdf_no_chunk_pdf_is_written(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            manifest = _write_book_manifest(root, 41)
            with contextlib.redirect_stdout(io.StringIO()):
                plan = chunk_ops.plan_chunks(manifest, out_dir=root / "work" / "chunks", repo_root=root)
            self.assertEqual({c["pdf_file"] for c in plan["chunks"]}, {None})
            self.assertEqual({c["lookahead_page"] for c in plan["chunks"]}, {None})
            self.assertEqual(list((root / "work" / "chunks").glob("*.pdf")), [])
            last = json.loads((root / plan["chunks"][-1]["manifest_file"]).read_text(encoding="utf-8"))
            self.assertEqual((last["pdf_file"], last["lookahead_page"], last["carry_out_file"]), (None, None, None))
            self.assertEqual(last["carry_in_file"], "work/chunks/chunk_02_carry.md")

    @unittest.skipUnless(HAS_COMPAT_LIBS, "fallback libraries are needed")
    def test_cli_writes_chunk_pdfs_with_the_fallback_engine(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            _write_numbered_pdf(ws / "input" / "book.pdf", 41, link_to_image_page=True)
            _write_book_manifest(ws, 41)
            proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "extract_pdf_assets.py"), "plan-chunks",
                 "--pdf", "input/book.pdf"],
                cwd=ws, capture_output=True, text=True, encoding="utf-8", timeout=120,
                env=dict(os.environ, LUKA_FORCE_COMPAT="1", PYTHONDONTWRITEBYTECODE="1"),
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(_page_texts(ws / "work" / "chunks" / "chunk_02.pdf"),
                             [f"Original page {n}" for n in range(15, 30)])
            # The link on page 1 must not drag page 41 (and its image) into chunk_01.pdf.
            import pymupdf

            with pymupdf.open(ws / "work" / "chunks" / "chunk_01.pdf") as part:
                self.assertEqual(len(part), 15)
                streams = [part.xref_get_key(x, "Subtype")[1] for x in range(1, part.xref_length())]
                self.assertNotIn("/Image", streams)
            with pymupdf.open(ws / "work" / "chunks" / "chunk_03.pdf") as part:
                self.assertEqual(len(part[-1].get_images()), 1)


class TestCheckMdChunks(unittest.TestCase):
    def _setup_two_chunks(self, root: Path, total_pages: int = 24) -> Path:
        manifest = _write_manifest(root, total_pages=total_pages)
        with contextlib.redirect_stdout(io.StringIO()):
            chunk_ops.plan_chunks(manifest, out_dir=root / "work" / "chunks", max_pages=15, repo_root=root)
        return root / "work" / "chunks" / "plan.json"

    def test_check_md_chunks_pass_latex_glossary_and_fig_labels(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan_path = self._setup_two_chunks(root, total_pages=22)
            plan = json.loads(plan_path.read_text(encoding="utf-8"))

            for idx, ch in enumerate(plan["chunks"]):
                blocks = []
                for p in range(ch["start_page"], ch["end_page"] + 1):
                    extra = ""
                    if p == 5:
                        extra = "\n[FIG: fig_p5_1.png]\nHình 1.\n[FIG-LABELS] Speed -> Tốc độ [/FIG-LABELS]\n[/FIG]\n"
                    if idx == 1 and p == 18:
                        extra = "\nCông thức \\( x < y \\) trong văn bản.\n"
                    blocks.append(f"<!-- p:{p} -->\nNội dung trang {p}.{extra}\n<!-- /p:{p} -->")
                (root / ch["md_file"]).write_text("\n\n".join(blocks) + "\n", encoding="utf-8", newline="\n")

            (root / "work" / "glossary.md").write_text(
                "# Glossary\n- step response → đáp ứng bậc thang [đã chú thích lần đầu]\n* gain → độ lợi\n",
                encoding="utf-8",
                newline="\n",
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                res = chunk_ops.check_md_chunks(plan_path, glossary_path=root / "work" / "glossary.md", repo_root=root)

            self.assertEqual(res["chunks"], 2)
            self.assertEqual(res["pages"], 22)
            self.assertTrue(res["has_latex"])
            self.assertEqual(res["fig_label_blocks"], 1)
            self.assertEqual(res["fig_labels_file"], "work/chunks/fig_labels.json")
            self.assertEqual(
                res["fig_labels"],
                [{"file": "fig_p5_1.png", "page": 5, "chunk_id": "chunk_01", "labels": "Speed -> Tốc độ"}],
            )
            self.assertEqual(res["glossary_entries"], 2)
            self.assertIn("[CHUNKS MD PASS]", buf.getvalue())
            self.assertIn("Has LaTeX: yes", buf.getvalue())
            self.assertIn(
                "Figure labels index (1 figures, optional Step 2.5): work/chunks/fig_labels.json",
                buf.getvalue(),
            )

            fig_index_path = root / "work" / "chunks" / "fig_labels.json"
            self.assertTrue(fig_index_path.is_file())
            self.assertNotIn(b"\r\n", fig_index_path.read_bytes())
            self.assertEqual(
                json.loads(fig_index_path.read_text(encoding="utf-8")),
                {
                    "count": 1,
                    "figures": [{"file": "fig_p5_1.png", "page": 5, "chunk_id": "chunk_01", "labels": "Speed -> Tốc độ"}],
                },
            )

    def test_check_md_chunks_fig_labels_index_multiline_prefix_stray_and_stale_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan_path = self._setup_two_chunks(root, total_pages=22)
            plan = json.loads(plan_path.read_text(encoding="utf-8"))

            for ch in plan["chunks"]:
                blocks = []
                for p in range(ch["start_page"], ch["end_page"] + 1):
                    extra = ""
                    if p == 2:
                        extra = (
                            "\n[FIG: fig_p2_unclosed.png]\nHình 1 bị quên thẻ đóng.\n"
                            "[FIG: fig_p2_1.png]\nẢnh không có nhãn chữ.\n[/FIG]\n"
                            "[FIG: assets/fig_p2_2.png]\nHình 2.\n[FIG-LABELS]\n"
                            "(a) Input -> Đầu vào\n(b) Output -> Đầu ra\n[/FIG-LABELS]\n[/FIG]\n"
                        )
                    elif p == 15:
                        extra = (
                            "\n[FIG: work/assets/custom_crop_p15.png]\n"
                            "[FIG-LABELS] Pressure -> Áp suất [/FIG-LABELS]\n[/FIG]\n"
                            "[FIG-LABELS] Stray -> Nhãn rời [/FIG-LABELS]\n"
                        )
                    blocks.append(f"<!-- p:{p} -->\nNội dung trang {p}.{extra}\n<!-- /p:{p} -->")
                (root / ch["md_file"]).write_text("\n\n".join(blocks) + "\n", encoding="utf-8", newline="\n")

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                res = chunk_ops.check_md_chunks(plan_path, repo_root=root)

            self.assertEqual(res["fig_label_blocks"], 3)
            self.assertEqual(res["fig_labels_file"], "work/chunks/fig_labels.json")
            self.assertEqual(
                res["fig_labels"],
                [
                    {
                        "file": "fig_p2_2.png",
                        "page": 2,
                        "chunk_id": "chunk_01",
                        "labels": "(a) Input -> Đầu vào\n(b) Output -> Đầu ra",
                    },
                    {
                        "file": "custom_crop_p15.png",
                        "page": 15,
                        "chunk_id": "chunk_02",
                        "labels": "Pressure -> Áp suất",
                    },
                    {
                        "file": None,
                        "page": 15,
                        "chunk_id": "chunk_02",
                        "labels": "Stray -> Nhãn rời",
                    },
                ],
            )
            self.assertIn(
                "Figure labels index (3 figures, optional Step 2.5): work/chunks/fig_labels.json",
                buf.getvalue(),
            )
            fig_index_path = root / "work" / "chunks" / "fig_labels.json"
            self.assertTrue(fig_index_path.is_file())

            # Remove all [FIG-LABELS] and re-run -> stale fig_labels.json must be cleaned up
            for ch in plan["chunks"]:
                blocks = [
                    f"<!-- p:{p} -->\nNội dung trang {p}.\n<!-- /p:{p} -->"
                    for p in range(ch["start_page"], ch["end_page"] + 1)
                ]
                (root / ch["md_file"]).write_text("\n\n".join(blocks) + "\n", encoding="utf-8", newline="\n")

            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                res2 = chunk_ops.check_md_chunks(plan_path, repo_root=root)
            self.assertEqual(res2["fig_label_blocks"], 0)
            self.assertIsNone(res2["fig_labels_file"])
            self.assertEqual(res2["fig_labels"], [])
            self.assertFalse(fig_index_path.exists())
            self.assertNotIn("Figure labels index", buf2.getvalue())

    def test_check_md_chunks_ignores_latex_inside_code_spans(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan_path = self._setup_two_chunks(root, total_pages=10)
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            ch = plan["chunks"][0]
            blocks = [
                f"<!-- p:{p} -->\nVí dụ mã `\\( x \\)` và:\n```\n\\[ y \\]\n```\n<!-- /p:{p} -->"
                for p in range(1, 11)
            ]
            (root / ch["md_file"]).write_text("\n".join(blocks), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                res = chunk_ops.check_md_chunks(plan_path, repo_root=root)
            self.assertFalse(res["has_latex"])
            self.assertIsNone(res["fig_labels_file"])
            self.assertFalse((root / "work" / "chunks" / "fig_labels.json").exists())
            self.assertEqual(res["glossary_entries"], 0)

    def test_check_md_chunks_rejects_missing_empty_unclosed_and_out_of_order_pages(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan_path = self._setup_two_chunks(root, total_pages=12)
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            md_path = root / plan["chunks"][0]["md_file"]

            # Missing page 6 and empty page 3
            blocks = []
            for p in range(1, 13):
                if p == 6:
                    continue
                body = "   " if p == 3 else f"Nội dung trang {p}"
                blocks.append(f"<!-- p:{p} -->\n{body}\n<!-- /p:{p} -->")
            md_path.write_text("\n".join(blocks), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r"missing page blocks.*\[6\]") as cm:
                chunk_ops.check_md_chunks(plan_path, repo_root=root)
            self.assertIn("page 3 block", str(cm.exception))

            # Out of order
            bad_order = [f"<!-- p:{p} -->\nTrang {p}\n<!-- /p:{p} -->" for p in [2, 1, *range(3, 13)]]
            md_path.write_text("\n".join(bad_order), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "out of order"):
                chunk_ops.check_md_chunks(plan_path, repo_root=root)

            # Unclosed page tag
            unclosed = [f"<!-- p:{p} -->\nTrang {p}" if p == 12 else f"<!-- p:{p} -->\nTrang {p}\n<!-- /p:{p} -->"
                        for p in range(1, 13)]
            md_path.write_text("\n".join(unclosed), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing closing tag"):
                chunk_ops.check_md_chunks(plan_path, repo_root=root)

    def test_check_md_chunks_selects_at_least_10_representative_css_sample_pages(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan_path = self._setup_two_chunks(root, total_pages=50)
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            prose = " ".join(f"chữ{i}" for i in range(1, 95))  # 94 words (>= 80)

            for ch in plan["chunks"]:
                blocks = []
                for p in range(ch["start_page"], ch["end_page"] + 1):
                    if p in (1, 2, 3):
                        body = f"Trang bìa hoặc mục lục ngắn {p}."  # < 80 words -> skipped for `body`
                    elif p == 8:
                        body = f"{prose}\n\n| Cột A | Cột B |\n|---|---|\n| 1 | 2 |"
                    elif p == 12:
                        body = f"{prose}\n\n[FIG: fig_p12_1.png]\nHình 1\n[/FIG]"
                    elif p == 22:
                        body = f"{prose}\n\n[CALLOUT]\n**Định lý 1:** Nội dung.\n[/CALLOUT]"
                    else:
                        body = prose
                    blocks.append(f"<!-- p:{p} -->\n{body}\n<!-- /p:{p} -->")
                (root / ch["md_file"]).write_text("\n\n".join(blocks) + "\n", encoding="utf-8")

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                res = chunk_ops.check_md_chunks(plan_path, repo_root=root)

            samples = res["sample_pages"]
            pages = [s["page"] for s in samples]
            reasons = {s["page"]: s["reason"] for s in samples}
            self.assertGreaterEqual(len(samples), 10)
            self.assertEqual(pages, sorted(set(pages)))
            self.assertEqual(reasons[1], "first")
            self.assertEqual(reasons[4], "body")
            self.assertEqual(reasons[8], "table")
            self.assertEqual(reasons[12], "figure")
            self.assertEqual(reasons[22], "callout")
            self.assertEqual(reasons[50], "end")
            # Remaining slots must be spread across the second half (23..49) rather than clustered at the front
            self.assertTrue(any(30 <= p <= 45 for p in pages), f"Expected mid/late spread pages in {pages}")
            self.assertIn("Sample pages for Global CSS (10 pages):", buf.getvalue())


    def test_check_md_chunks_writes_balanced_figure_batches_of_existing_images(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan_path = self._setup_two_chunks(root, total_pages=22)
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            assets = root / "work" / "assets"
            for n in range(1, 19):
                (assets / f"fig_{n}.png").write_bytes(_make_tiny_png())
            chunks_dir = root / "work" / "chunks"
            (chunks_dir / "fig_batch_09.json").write_text("{}", encoding="utf-8")  # stale, from an earlier run

            def write_md(with_labels: bool) -> None:
                figs = iter(range(1, 21))
                for ch in plan["chunks"]:
                    blocks = []
                    for p in range(ch["start_page"], ch["end_page"] + 1):
                        extra = ""
                        if with_labels and p <= 20:
                            n = next(figs)
                            name = "fig_missing.png" if n == 19 else f"fig_{n}.png"
                            ref = f"[FIG: {name}]\nHình.\n" if n != 20 else ""
                            labels = f"[FIG-LABELS] Label {n} -> Nhãn {n} [/FIG-LABELS]\n"
                            extra = f"\n{ref}{labels}[/FIG]\n" if ref else f"\n{labels}"
                        blocks.append(f"<!-- p:{p} -->\nNội dung trang {p}.{extra}\n<!-- /p:{p} -->")
                    (root / ch["md_file"]).write_text("\n\n".join(blocks) + "\n", encoding="utf-8", newline="\n")

            write_md(with_labels=True)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                res = chunk_ops.check_md_chunks(plan_path, repo_root=root)

            # 20 label blocks: 18 with an image on disk, 1 naming a missing file, 1 with no [FIG:] at all.
            self.assertEqual(len(res["fig_labels"]), 20)
            self.assertEqual(res["fig_labels_left_out"], 2)
            self.assertEqual(res["fig_batches"], [f"work/chunks/fig_batch_0{i}.json" for i in (1, 2, 3)])
            batches = [json.loads((root / b).read_text(encoding="utf-8")) for b in res["fig_batches"]]
            self.assertEqual([len(b["figures"]) for b in batches], [6, 6, 6])
            self.assertEqual({b["batch_count"] for b in batches}, {3})
            self.assertEqual([f["file"] for b in batches for f in b["figures"]], [f"fig_{n}.png" for n in range(1, 19)])
            self.assertFalse((chunks_dir / "fig_batch_09.json").exists())
            self.assertIn(
                "Figure batches for Step 2.5 (3 batches, <= 8 figures each; 2 left out: no image file in assets/): "
                "work/chunks/fig_batch_01.json .. work/chunks/fig_batch_03.json",
                buf.getvalue(),
            )

            write_md(with_labels=False)
            with contextlib.redirect_stdout(io.StringIO()):
                res2 = chunk_ops.check_md_chunks(plan_path, repo_root=root)
            self.assertEqual(res2["fig_batches"], [])
            self.assertEqual(sorted(chunks_dir.glob("fig_batch_*.json")), [])


class TestChunkSeams(unittest.TestCase):
    """check-chunks pairs the <!-- cont --> at each chunk boundary with the carry file (30 pages: 1-10, 11-20, 21-30)."""

    REST = "dần đều khi các hạt tích tụ trên bề mặt màng."

    def _plan(self, root: Path) -> Path:
        manifest = _write_manifest(root, total_pages=30)
        with contextlib.redirect_stdout(io.StringIO()):
            chunk_ops.plan_chunks(manifest, out_dir=root / "work" / "chunks", max_pages=10, repo_root=root)
        return root / "work" / "chunks" / "plan.json"

    def _write_chunks(self, root: Path, plan_path: Path, bodies: dict[int, str]) -> None:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        for ch in plan["chunks"]:
            blocks = []
            for p in range(ch["start_page"], ch["end_page"] + 1):
                body = bodies.get(p, f"[HEADER] Cẩm nang [/HEADER]\nNội dung trang {p}.\n[FOOTER] {p} [/FOOTER]")
                blocks.append(f"<!-- p:{p} -->\n{body}\n<!-- /p:{p} -->")
            (root / ch["md_file"]).write_text("\n\n".join(blocks) + "\n", encoding="utf-8", newline="\n")

    def _carry(self, root: Path, chunk_id: str, text: str) -> None:
        (root / "work" / "chunks" / f"{chunk_id}_carry.md").write_text(text + "\n", encoding="utf-8", newline="\n")

    def _check(self, root: Path, plan_path: Path) -> tuple[dict, str]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            res = chunk_ops.check_md_chunks(plan_path, glossary_path="", repo_root=root)
        return res, buf.getvalue()

    def _fail(self, root: Path, plan_path: Path) -> str:
        with self.assertRaises(ValueError) as cm, contextlib.redirect_stdout(io.StringIO()):
            chunk_ops.check_md_chunks(plan_path, glossary_path="", repo_root=root)
        return str(cm.exception)

    def _split_bodies(self, opening: str | None = None) -> dict[int, str]:
        """Page 10 ends mid-sentence (before footnote and footer); page 11 opens with the carried rest."""
        return {
            10: "[HEADER] Cẩm nang [/HEADER]\nNếu lịch vệ sinh bị chậm trễ, độ chênh áp sẽ tăng<!-- cont -->\n"
                "[FN] 1 Ghi chú. [/FN]\n[FOOTER] 10 [/FOOTER]",
            11: "[HEADER] Cẩm nang [/HEADER]\n"
                + (opening if opening is not None else f"<!-- cont -->{self.REST}")
                + "\nCâu kế tiếp của trang 11.\n[FOOTER] 11 [/FOOTER]",
        }

    def test_seam_with_carry_copied_verbatim_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan_path = self._plan(root)
            bodies = self._split_bodies(opening="<!-- cont -->dần  đều khi các hạt\ntích tụ trên bề mặt màng.")
            self._write_chunks(root, plan_path, bodies)
            self._carry(root, "chunk_01", self.REST)
            res, out = self._check(root, plan_path)
            self.assertEqual(res["seam_warnings"], [])
            self.assertIn("[CHUNKS MD PASS]", out)
            self.assertNotIn("[CHUNKS MD WARN]", out)

    def test_cont_inside_a_chunk_and_stale_carry_are_left_alone(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan_path = self._plan(root)
            bodies = {
                4: "Câu vắt sang trang sau<!-- cont -->\n[FOOTER] 4 [/FOOTER]",
                5: "[HEADER] Cẩm nang [/HEADER]\n<!-- cont -->phần còn lại.",
            }
            self._write_chunks(root, plan_path, bodies)
            self._carry(root, "chunk_02", "mảnh cũ từ lần chạy trước.")
            res, _ = self._check(root, plan_path)
            self.assertEqual(res["seam_warnings"], [])

    def test_seam_complete_without_carry_file_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan_path = self._plan(root)
            self._write_chunks(root, plan_path, self._split_bodies())
            res, _ = self._check(root, plan_path)
            self.assertEqual(res["seam_warnings"], [])

    def test_next_chunk_ignoring_the_carry_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan_path = self._plan(root)
            self._write_chunks(root, plan_path, self._split_bodies(opening="Tự dịch lại nửa sau câu."))
            self._carry(root, "chunk_01", self.REST)
            msg = self._fail(root, plan_path)
            self.assertIn("1 issue(s)", msg)
            self.assertIn("chunk_02: chunk_01 ends page 10 with <!-- cont --> but page 11 does not open with it", msg)
            self.assertIn("re-translate chunk_02 (open page 11 with <!-- cont --> and the text of "
                          "work/chunks/chunk_01_carry.md)", msg)

    def test_broken_seam_without_carry_asks_for_the_earlier_chunk_first(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan_path = self._plan(root)
            self._write_chunks(root, plan_path, self._split_bodies(opening="Tự dịch lại nửa sau câu."))
            self._carry(root, "chunk_01", "   ")
            msg = self._fail(root, plan_path)
            self.assertIn("work/chunks/chunk_01_carry.md is missing or empty, so re-translate chunk_01 first", msg)
            self.assertIn("then chunk_02", msg)

    def test_next_chunk_opening_with_cont_after_a_full_sentence_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan_path = self._plan(root)
            bodies = self._split_bodies()
            bodies[10] = "Câu đã trọn ý.\n[FOOTER] 10 [/FOOTER]"
            self._write_chunks(root, plan_path, bodies)
            self._carry(root, "chunk_01", self.REST)
            msg = self._fail(root, plan_path)
            self.assertIn("chunk_02: page 11 opens with <!-- cont --> but chunk_01 page 10 does not end with it", msg)
            self.assertIn("ignore any old work/chunks/chunk_01_carry.md", msg)

    def test_reworded_carry_is_a_warning_only(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan_path = self._plan(root)
            self._write_chunks(root, plan_path, self._split_bodies(opening="<!-- cont -->từ từ khi hạt bám lên màng."))
            self._carry(root, "chunk_01", self.REST)
            res, out = self._check(root, plan_path)
            self.assertEqual(len(res["seam_warnings"]), 1)
            self.assertIn("[CHUNKS MD PASS]", out)
            self.assertIn(
                "[CHUNKS MD WARN] chunk_02: page 11 does not open with the exact text of work/chunks/chunk_01_carry.md",
                out,
            )

    def test_every_broken_seam_is_reported_at_once(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            plan_path = self._plan(root)
            bodies = self._split_bodies(opening="Không nối.")
            bodies[21] = "<!-- cont -->mảnh không có chủ."
            self._write_chunks(root, plan_path, bodies)
            self._carry(root, "chunk_01", self.REST)
            msg = self._fail(root, plan_path)
            self.assertIn("2 issue(s)", msg)
            self.assertIn("chunk_02: chunk_01 ends page 10", msg)
            self.assertIn("chunk_03: page 21 opens with <!-- cont --> but chunk_02 page 20 does not end with it", msg)


class TestAssembleHtmlFromChunks(unittest.TestCase):
    def _build_fixture(self, root: Path, total_pages: int = 22) -> tuple[Path, Path, dict]:
        manifest = _write_manifest(root, total_pages=total_pages)
        with contextlib.redirect_stdout(io.StringIO()):
            plan = chunk_ops.plan_chunks(manifest, out_dir=root / "work" / "chunks", max_pages=15, repo_root=root)
        head = root / "work" / "theme_head.html"
        head.write_text(_base_theme_head(), encoding="utf-8", newline="\n")
        return head, root / "work" / "chunks" / "plan.json", plan

    def test_assemble_hoists_top_level_style_and_keeps_nested_sections(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            head, plan_path, plan = self._build_fixture(root, total_pages=22)

            for idx, ch in enumerate(plan["chunks"]):
                style_hdr = f"<style>#pdf-page-{ch['start_page']} .accent {{ color: #0369a1; }}</style>\n"
                secs = []
                for p in range(ch["start_page"], ch["end_page"] + 1):
                    inner = '<section class="subbox"><p>Khối con hợp lệ.</p></section>' if p == 1 else ""
                    secs.append(
                        f'<section id="pdf-page-{p}" class="pdf-page" data-page="{p}">'
                        f"<p>Nội dung đầy đủ trang {p}.</p>{inner}</section>"
                    )
                (root / ch["html_file"]).write_text(style_hdr + "\n".join(secs) + "\n", encoding="utf-8", newline="\n")

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                draft = chunk_ops.assemble_html_from_chunks(head, plan_path, repo_root=root)

            text = draft.read_text(encoding="utf-8")
            self.assertNotIn("\r\n", draft.read_bytes().decode("latin1"))
            head_end = text.index("</head>")
            body_start = text.index("<body>")
            # Both scoped styles hoisted into <head> and stripped from <body>
            self.assertIn("#pdf-page-1 .accent", text[:head_end])
            self.assertIn("#pdf-page-12 .accent", text[:head_end])
            self.assertNotIn("<style>", text[body_start:])
            self.assertIn('<section id="pdf-page-22"', text[body_start:])
            self.assertIn("Assembled 2 chunks (22 pages)", buf.getvalue())

    def test_assemble_accepts_empty_body_shell_in_theme_head_but_rejects_body_content(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            head, plan_path, plan = self._build_fixture(root, total_pages=6)
            ch = plan["chunks"][0]
            secs = "\n".join(
                f'<section id="pdf-page-{p}" class="pdf-page"><p>Trang {p}</p></section>' for p in range(1, 7)
            )
            (root / ch["html_file"]).write_text(secs, encoding="utf-8")

            head.write_text(_base_theme_head() + "<body>\n<!-- placeholder -->\n</body></html>\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                draft = chunk_ops.assemble_html_from_chunks(head, plan_path, repo_root=root)
            self.assertTrue(draft.is_file())

            head.write_text(_base_theme_head() + "<body><p>Unexpected</p></body></html>\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "contains body content"):
                chunk_ops.assemble_html_from_chunks(head, plan_path, repo_root=root)

    def test_assemble_rejects_wrapper_tags_nested_pages_and_missing_pages(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            head, plan_path, plan = self._build_fixture(root, total_pages=6)
            html_file = root / plan["chunks"][0]["html_file"]

            # Wrapper tags
            html_file.write_text(
                "<!DOCTYPE html><html><body>"
                + "".join(f'<section id="pdf-page-{p}" class="pdf-page"><p>T{p}</p></section>' for p in range(1, 7))
                + "</body></html>",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "wrapper tags"):
                chunk_ops.assemble_html_from_chunks(head, plan_path, repo_root=root)

            # Nested pdf-page-2 inside unclosed pdf-page-1
            html_file.write_text(
                '<section id="pdf-page-1" class="pdf-page"><p>T1</p>'
                '<section id="pdf-page-2" class="pdf-page"><p>T2</p></section>'
                + "".join(f'<section id="pdf-page-{p}" class="pdf-page"><p>T{p}</p></section>' for p in range(3, 7)),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "nested page section"):
                chunk_ops.assemble_html_from_chunks(head, plan_path, repo_root=root)

    def test_assemble_catches_severe_content_drop_but_ignores_fig_labels(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            head, plan_path, plan = self._build_fixture(root, total_pages=6)
            ch = plan["chunks"][0]

            long_para = " ".join(f"từ{i}" for i in range(1, 101))  # 100 words
            md_blocks = []
            html_blocks = []
            for p in range(1, 7):
                if p == 4:
                    # Page 4: 100 prose words in MD, truncated to 10 words in HTML -> must FAIL
                    md_blocks.append(f"<!-- p:4 -->\n{long_para}\n<!-- /p:4 -->")
                    html_blocks.append('<section id="pdf-page-4" class="pdf-page"><p>Bị tóm tắt quá ngắn.</p></section>')
                elif p == 5:
                    # Page 5: 15 prose words + 100 words inside [FIG-LABELS] (omitted when Step 2.5 translates figure)
                    md_blocks.append(
                        f"<!-- p:5 -->\nHình minh họa cho kết quả thí nghiệm chính.\n"
                        f"[FIG: fig_p5_1.png]\nHình 5: Kết quả.\n[FIG-LABELS] {long_para} [/FIG-LABELS]\n[/FIG]\n<!-- /p:5 -->"
                    )
                    html_blocks.append(
                        '<section id="pdf-page-5" class="pdf-page"><p>Hình minh họa cho kết quả thí nghiệm chính.</p>'
                        '<figure><figcaption>Hình 5: Kết quả.</figcaption></figure></section>'
                    )
                else:
                    md_blocks.append(f"<!-- p:{p} -->\n{long_para}\n<!-- /p:{p} -->")
                    html_blocks.append(f'<section id="pdf-page-{p}" class="pdf-page"><p>{long_para}</p></section>')

            (root / ch["md_file"]).write_text("\n".join(md_blocks), encoding="utf-8")
            (root / ch["html_file"]).write_text("\n".join(html_blocks), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, r"pdf-page-4.*severe content drop") as cm:
                chunk_ops.assemble_html_from_chunks(head, plan_path, repo_root=root)
            # Page 5 must NOT trigger false positive
            self.assertNotIn("pdf-page-5", str(cm.exception))

            # Fix page 4 -> assembly passes
            html_blocks[3] = f'<section id="pdf-page-4" class="pdf-page"><p>{long_para}</p></section>'
            (root / ch["html_file"]).write_text("\n".join(html_blocks), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                draft = chunk_ops.assemble_html_from_chunks(head, plan_path, repo_root=root)
            self.assertTrue(draft.is_file())

    def test_assemble_does_not_hoist_style_inside_svg(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            head, plan_path, plan = self._build_fixture(root, total_pages=6)
            ch = plan["chunks"][0]
            secs = [
                '<section id="pdf-page-1" class="pdf-page"><svg><style>rect{fill:red}</style></svg></section>',
                *(f'<section id="pdf-page-{p}" class="pdf-page"><p>Trang {p}</p></section>' for p in range(2, 7)),
            ]
            (root / ch["html_file"]).write_text("\n".join(secs), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                draft = chunk_ops.assemble_html_from_chunks(head, plan_path, repo_root=root)
            body = draft.read_text(encoding="utf-8").split("<body>", 1)[1]
            # The foreign <style> remains inside <svg> so Auto-QA #6 catches and rejects it
            self.assertIn("<svg><style>", body)


class TestChunkPathSecurity(unittest.TestCase):
    def test_traversal_outside_workspace_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as outer:
            outer_path = Path(outer)
            ws = outer_path / "workspace"
            ws.mkdir()
            outside_manifest = outer_path / "secret.json"
            outside_manifest.write_text('{"total_pages": 10, "figures": []}', encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "outside workspace"):
                chunk_ops.plan_chunks(outside_manifest, repo_root=ws)

            manifest = _write_manifest(ws, total_pages=10)
            with contextlib.redirect_stdout(io.StringIO()):
                chunk_ops.plan_chunks(manifest, out_dir=ws / "work" / "chunks", repo_root=ws)

            # Tamper plan.json to point html_file outside workspace
            plan_path = ws / "work" / "chunks" / "plan.json"
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            plan["chunks"][0]["html_file"] = "../secret.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            head = ws / "work" / "theme_head.html"
            head.write_text(_base_theme_head(), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "outside workspace"):
                chunk_ops.assemble_html_from_chunks(head, plan_path, repo_root=ws)

    def test_symlink_rejected_when_supported(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            manifest = _write_manifest(root, total_pages=10)
            link = root / "work" / "assets" / "link_manifest.json"
            try:
                os.symlink(manifest, link)
            except (OSError, NotImplementedError):
                self.skipTest("OS/user cannot create symlinks without elevated privilege")
            with self.assertRaisesRegex(ValueError, "symlink/junction"):
                chunk_ops.plan_chunks(link, repo_root=root)


class TestChunkCliEndToEnd(unittest.TestCase):
    def test_e2e_plan_check_and_pack_html_chunks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            assets = ws / "work" / "assets"
            assets.mkdir(parents=True)
            (assets / "fig_p1_1.png").write_bytes(_make_tiny_png(16, 16, (20, 90, 180)))
            (assets / "fig_p32_1.png").write_bytes(_make_tiny_png(16, 16, (180, 90, 20)))
            _write_manifest(
                ws,
                total_pages=32,
                figures=[
                    {"file": "fig_p1_1.png", "page": 1, "source": "raster"},
                    {"file": "fig_p32_1.png", "page": 32, "source": "raster"},
                ],
            )

            # 1. plan-chunks via CLI (default --max-pages=20 splits 32 pages into 2 balanced 16-page chunks)
            p1 = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "extract_pdf_assets.py"), "plan-chunks"],
                cwd=ws, capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(p1.returncode, 0, p1.stderr)
            self.assertIn("Planned 2 chunks for 32 pages", p1.stdout)

            plan = json.loads((ws / "work" / "chunks" / "plan.json").read_text(encoding="utf-8"))
            self.assertEqual(len(plan["chunks"]), 2)

            # 2. Write Phase 2 Markdown chunks + glossary and run check-chunks
            for ch in plan["chunks"]:
                md_blocks = []
                for p in range(ch["start_page"], ch["end_page"] + 1):
                    math_txt = " Công thức \\( x < y \\)." if p == 24 else ""
                    md_blocks.append(f"<!-- p:{p} -->\nNội dung tiếng Việt đầy đủ trang {p}.{math_txt}\n<!-- /p:{p} -->")
                (ws / ch["md_file"]).write_text("\n\n".join(md_blocks) + "\n", encoding="utf-8", newline="\n")
            (ws / "work" / "glossary.md").write_text("- torque → mô-men xoắn [đã chú thích lần đầu]\n", encoding="utf-8")

            p2 = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "extract_pdf_assets.py"), "check-chunks"],
                cwd=ws, capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(p2.returncode, 0, p2.stderr)
            self.assertIn("[CHUNKS MD PASS] Chunks: 2/2 | Pages: 32/32 | Has LaTeX: yes", p2.stdout)
            self.assertIn("Glossary entries: 1", p2.stdout)

            # 3. Write theme_head.html + Phase 3 HTML chunks
            (ws / "work" / "theme_head.html").write_text(_base_theme_head(with_mathjax=True), encoding="utf-8", newline="\n")
            for ch in plan["chunks"]:
                secs = [f"<style>#pdf-page-{ch['start_page']} .tag {{ color: #1d4ed8; }}</style>"]
                for p in range(ch["start_page"], ch["end_page"] + 1):
                    img_html = ""
                    if p == 1:
                        img_html = '<figure><img src="assets/fig_p1_1.png" alt="Hình 1"></figure>'
                    elif p == 32:
                        img_html = '<figure><img src="assets/fig_p32_1.png" alt="Hình 32"></figure>'
                    math_html = " Công thức \\( x < y \\)." if p == 24 else ""
                    secs.append(
                        f'<section id="pdf-page-{p}" class="pdf-page" data-page="{p}">'
                        f'<p class="tag">Nội dung tiếng Việt đầy đủ trang {p}.{math_html}</p>{img_html}</section>'
                    )
                (ws / ch["html_file"]).write_text("\n".join(secs) + "\n", encoding="utf-8", newline="\n")

            # 4. Assemble + Auto-QA + package + clean work/ via pack_html.py
            out_rel = "artifacts/file_generation/ttl=63d/output/book_layout_vi.html"
            p3 = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "pack_html.py"),
                    "--head", "work/theme_head.html",
                    "--plan", "work/chunks/plan.json",
                    "--out", out_rel,
                    "--clean-dir", "work",
                ],
                cwd=ws, capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(p3.returncode, 0, p3.stderr + p3.stdout)
            self.assertIn("Assembled 2 chunks (32 pages) -> work/draft.html", p3.stdout)
            self.assertIn("[QA PASS] Base64 images: 2", p3.stdout)
            self.assertIn("Injected MathJax link guard", p3.stdout)
            self.assertIn("Cleaned temp directory", p3.stdout)

            out_file = ws / out_rel
            self.assertTrue(out_file.is_file())
            self.assertFalse((ws / "work").exists())
            html_out = out_file.read_text(encoding="utf-8")
            self.assertIn("data:image/", html_out)
            self.assertIn('id="pdf-page-1"', html_out)
            self.assertIn('id="pdf-page-32"', html_out)
            self.assertIn("Content-Security-Policy", html_out)
            self.assertIn("#pdf-page-17 .tag", html_out.split("</head>", 1)[0])

    def test_e2e_pack_html_qa_failure_preserves_work_dir_and_creates_no_output(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            _write_manifest(ws, total_pages=6)
            subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "extract_pdf_assets.py"), "plan-chunks"],
                cwd=ws, check=True, capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            (ws / "work" / "theme_head.html").write_text(_base_theme_head(), encoding="utf-8")
            # Deliberately include a text-only .col-grid on page 4 (Auto-QA #8 violation)
            secs = [
                '<section id="pdf-page-4" class="pdf-page"><div class="col-grid"><div><p>A</p></div><div><p>B</p></div></div></section>'
                if p == 4
                else f'<section id="pdf-page-{p}" class="pdf-page"><p>Trang {p}</p></section>'
                for p in range(1, 7)
            ]
            (ws / "work" / "chunks" / "chunk_01_sections.html").write_text("\n".join(secs), encoding="utf-8")

            out_rel = "artifacts/file_generation/ttl=63d/output/fail_layout_vi.html"
            proc = subprocess.run(
                [
                    sys.executable, "-B", str(SCRIPTS_DIR / "pack_html.py"),
                    "--head", "work/theme_head.html",
                    "--plan", "work/chunks/plan.json",
                    "--out", out_rel,
                    "--clean-dir", "work",
                ],
                cwd=ws, capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("ERROR:", proc.stderr)
            self.assertIn("pdf-page-4", proc.stderr)
            self.assertFalse((ws / out_rel).exists())
            self.assertTrue((ws / "work" / "chunks" / "chunk_01_sections.html").is_file())

    def test_pack_html_cli_argument_exclusivity(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            for extra in (
                ["--out", "o.html"],
                ["--html", "d.html", "--head", "h.html", "--plan", "p.json", "--out", "o.html"],
                ["--head", "h.html", "--out", "o.html"],
            ):
                proc = subprocess.run(
                    [sys.executable, "-B", str(SCRIPTS_DIR / "pack_html.py"), *extra],
                    cwd=td, capture_output=True, text=True, encoding="utf-8", timeout=30,
                )
                self.assertEqual(proc.returncode, 2, f"Expected argparse error for {extra}: {proc.stderr}")


if __name__ == "__main__":
    unittest.main()
