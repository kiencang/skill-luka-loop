"""POSIX/OS symlink security regression tests for `path_guards` and `book_splitter.confinement`.

On Linux (CI and Gemini Task), `os.symlink` always works and every test in this module executes.
On Windows without Developer Mode / elevated symlink privilege, tests skip cleanly with a clear
reason while `test_extract_assets.test_reparse_junction_detected_and_blocked` covers NTFS junctions.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[1]
_LUKA_DIR = _REPO_ROOT / "scripts" / "luka"
if str(_LUKA_DIR) not in sys.path:
    sys.path.insert(0, str(_LUKA_DIR))

import figure_detector as fd  # noqa: E402
import image_ops as iops  # noqa: E402
import packager as pkg  # noqa: E402
import path_guards as pg  # noqa: E402
from book_splitter import confinement as bsc  # noqa: E402


class TestSymlinkGuards(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory(prefix="luka_symlink_test_")
        self.root = Path(self._td.name).resolve()
        self.outside = self.root / "outside"
        self.outside.mkdir(parents=True, exist_ok=True)
        self.ws = self.root / "workspace"
        self.ws.mkdir(parents=True, exist_ok=True)
        self._orig_cwd = os.getcwd()

    def tearDown(self) -> None:
        os.chdir(self._orig_cwd)
        self._td.cleanup()

    def _symlink(self, target: Path, link: Path, *, is_dir: bool = False) -> None:
        try:
            os.symlink(target, link, target_is_directory=is_dir)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"OS/user cannot create symlinks without elevated privilege: {exc}")

    def test_is_reparse_point_detects_file_dir_and_dangling_symlinks(self) -> None:
        real_file = self.outside / "secret.txt"
        real_file.write_text("secret", encoding="utf-8")
        real_dir = self.outside / "secret_dir"
        real_dir.mkdir()

        sym_file = self.ws / "link_file.txt"
        sym_dir = self.ws / "link_dir"
        dangling = self.ws / "dangling_link.html"
        self._symlink(real_file, sym_file, is_dir=False)
        self._symlink(real_dir, sym_dir, is_dir=True)
        self._symlink(self.outside / "does_not_exist.html", dangling, is_dir=False)

        self.assertFalse(pg.is_reparse_point(real_file))
        self.assertFalse(pg.is_reparse_point(real_dir))
        self.assertFalse(pg.is_reparse_point(self.ws / "missing.txt"))
        self.assertTrue(pg.is_reparse_point(sym_file))
        self.assertTrue(pg.is_reparse_point(sym_dir))
        self.assertTrue(pg.is_reparse_point(dangling))

    def test_assert_safe_output_path_and_resolve_out_dir_block_symlinks(self) -> None:
        real_target = self.outside / "real_target"
        real_sub = real_target / "sub"
        real_sub.mkdir(parents=True)
        (real_target / "existing.html").write_text("old", encoding="utf-8")
        (real_sub / "nested.html").write_text("old", encoding="utf-8")

        sym_dir = self.ws / "sym_dir"
        self._symlink(real_target, sym_dir, is_dir=True)

        sym_file = self.ws / "sym_file.html"
        self._symlink(real_target / "existing.html", sym_file, is_dir=False)

        dangling_file = self.ws / "dangling.html"
        self._symlink(real_target / "new_target.html", dangling_file, is_dir=False)

        for blocked in (
            sym_dir,
            sym_dir / "out.html",
            sym_dir / "sub" / "nested.html",
            sym_file,
            dangling_file,
        ):
            with self.subTest(blocked=blocked.name):
                with self.assertRaisesRegex(ValueError, "symlink/junction"):
                    pg.assert_safe_output_path(blocked, "--out", is_directory=(blocked == sym_dir))

        # resolve_safe_out_directory must also reject a real directory containing a symlink entry.
        dirty_dir = self.ws / "dirty_out"
        dirty_dir.mkdir()
        self._symlink(real_target / "existing.html", dirty_dir / "trap.html", is_dir=False)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            pg.resolve_safe_out_directory(dirty_dir, "--out-dir", create=False)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            pg.resolve_safe_out_directory(sym_dir / "sub", "--out-dir", create=False)

        # Outside-anchor `else` branch: ancestor walk up to filesystem root.
        isolated = str(self.root / "__isolated_anchor__")
        with (
            mock.patch.object(pg.tempfile, "gettempdir", return_value=isolated),
            mock.patch.object(pg, "get_repo_root", return_value=Path(isolated)),
        ):
            for blocked_out in (
                sym_dir / "sub" / "new.html",
                sym_dir / "sub" / "nested.html",
                sym_dir / "existing.html",
            ):
                with self.subTest(outside_anchor=blocked_out.name):
                    with self.assertRaisesRegex(ValueError, "symlink/junction"):
                        pg.assert_safe_output_path(blocked_out, "--out", is_directory=False)

            if not any(pg.is_reparse_point(p) for p in real_sub.parents):
                ok_out = pg.assert_safe_output_path(real_sub / "clean.html", "--out", is_directory=False)
                self.assertEqual(ok_out, Path(os.path.abspath(real_sub / "clean.html")))

    def test_resolve_safe_sub_image_path_blocks_symlinks(self) -> None:
        secret_png = self.outside / "secret.png"
        secret_png.write_bytes(b"\x89PNG\r\n\x1a\n")

        work = self.ws / "work"
        assets = work / "assets"
        assets.mkdir(parents=True)
        good_png = assets / "fig_p1_1.png"
        good_png.write_bytes(b"\x89PNG\r\n\x1a\n")

        self._symlink(secret_png, assets / "leak.png", is_dir=False)
        self._symlink(self.outside, work / "sym_assets", is_dir=True)
        sym_base = self.ws / "sym_work"
        self._symlink(work, sym_base, is_dir=True)

        self.assertEqual(pg.resolve_safe_sub_image_path(work, "assets/fig_p1_1.png"), good_png)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            pg.resolve_safe_sub_image_path(work, "assets/leak.png")
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            pg.resolve_safe_sub_image_path(work, "sym_assets/secret.png")
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            pg.resolve_safe_sub_image_path(sym_base, "assets/fig_p1_1.png")

    def test_crop_input_and_output_guards_block_symlinks(self) -> None:
        secret_png = self.outside / "page_secret.png"
        secret_png.write_bytes(b"\x89PNG\r\n\x1a\n")

        pages = self.ws / "work" / "pages"
        assets = self.ws / "work" / "assets"
        pages.mkdir(parents=True)
        assets.mkdir(parents=True)
        good_page = pages / "page_1.png"
        good_page.write_bytes(b"\x89PNG\r\n\x1a\n")

        sym_page = pages / "page_link.png"
        self._symlink(secret_png, sym_page, is_dir=False)
        sym_pages_dir = self.ws / "work" / "sym_pages"
        self._symlink(self.outside, sym_pages_dir, is_dir=True)
        sym_root = self.root / "sym_ws"
        self._symlink(self.ws, sym_root, is_dir=True)

        allowed = pg.get_allowed_crop_input_roots(self.ws / "work", assets, repo_root=self.ws)
        self.assertEqual(pg.resolve_safe_crop_input_file(str(good_page), allowed), good_page)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            pg.resolve_safe_crop_input_file(str(sym_page), allowed)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            pg.resolve_safe_crop_input_file(str(sym_pages_dir / "page_secret.png"), allowed)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            pg.resolve_safe_crop_input_file(str(sym_root / "work" / "pages" / "page_1.png"), [sym_root])

        # Crop output file guards: symlink dest_dir, existing file symlink, and dangling symlink.
        sym_assets = self.ws / "work" / "sym_assets"
        self._symlink(self.outside, sym_assets, is_dir=True)
        self._symlink(secret_png, assets / "existing_link.png", is_dir=False)
        self._symlink(self.outside / "new_pwn.png", assets / "dangling_link.png", is_dir=False)

        self.assertEqual(pg.resolve_safe_crop_out_file(assets, "fig_p1_1.png"), assets / "fig_p1_1.png")
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            pg.resolve_safe_crop_out_file(sym_assets, "fig_p1_1.png")
        with self.assertRaisesRegex(ValueError, "symlink/reparse"):
            pg.resolve_safe_crop_out_file(assets, "existing_link.png")
        with self.assertRaisesRegex(ValueError, "symlink/reparse"):
            pg.resolve_safe_crop_out_file(assets, "dangling_link.png")

    def test_validate_clean_dir_blocks_symlink_root_and_nested_symlinks(self) -> None:
        victim = self.outside / "victim"
        victim.mkdir()
        (victim / "important.txt").write_text("keep", encoding="utf-8")

        # 1) `work` itself is a symlink pointing outside.
        work_link = self.ws / "work"
        self._symlink(victim, work_link, is_dir=True)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            pg.validate_clean_dir(work_link, repo_root=self.ws)
        work_link.unlink()

        # 2) Real `work/` containing a symlink subdirectory.
        work_real = self.ws / "work"
        work_real.mkdir()
        sub_link = work_real / "sub_escape"
        self._symlink(victim, sub_link, is_dir=True)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            pg.validate_clean_dir(work_real, repo_root=self.ws)
        sub_link.unlink()

        # 3) Real `work/nested/` containing a dangling file symlink.
        nested = work_real / "nested"
        nested.mkdir()
        file_link = nested / "dangling.txt"
        self._symlink(victim / "missing.txt", file_link, is_dir=False)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            pg.validate_clean_dir(work_real, repo_root=self.ws)
        file_link.unlink()

        # 4) Clean real `work/` passes validation and leaves victim untouched.
        (nested / "draft.md").write_text("ok", encoding="utf-8")
        validated = pg.validate_clean_dir(work_real, repo_root=self.ws)
        self.assertEqual(validated, os.path.abspath(work_real))
        self.assertTrue((victim / "important.txt").exists())

    def test_book_splitter_confinement_blocks_symlinks(self) -> None:
        outside_pdf = self.outside / "secret.pdf"
        outside_pdf.write_bytes(b"%PDF-1.4\n")
        outside_json = self.outside / "spec.json"
        outside_json.write_text('{"parts": []}\n', encoding="utf-8")

        # 1) Symlinked `input/` root.
        sym_input_root = self.ws / "input"
        self._symlink(self.outside, sym_input_root, is_dir=True)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            bsc.resolve_confined_input_pdf(sym_input_root / "secret.pdf", repo_root=self.ws)
        sym_input_root.unlink()

        # 2) Real `input/` with symlinked PDF file and symlinked subdir.
        real_input = self.ws / "input"
        real_input.mkdir()
        real_pdf = real_input / "book.pdf"
        real_pdf.write_bytes(b"%PDF-1.4\n")
        self._symlink(outside_pdf, real_input / "linked.pdf", is_dir=False)
        self._symlink(self.outside, real_input / "linked_dir", is_dir=True)

        self.assertEqual(bsc.resolve_confined_input_pdf(real_pdf, repo_root=self.ws), real_pdf)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            bsc.resolve_confined_input_pdf(real_input / "linked.pdf", repo_root=self.ws)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            bsc.resolve_confined_input_pdf(real_input / "linked_dir" / "secret.pdf", repo_root=self.ws)

        # 3) Confined `BOOK_SPLIT_DIR` with symlinked output directory.
        split_root = self.ws / bsc.BOOK_SPLIT_DIR
        split_root.parent.mkdir(parents=True, exist_ok=True)
        self._symlink(self.outside, split_root, is_dir=True)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            bsc.resolve_confined_book_split_root(split_root, repo_root=self.ws)
        split_root.unlink()
        split_root.mkdir()
        self._symlink(self.outside, split_root / "linked_book", is_dir=True)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            bsc.resolve_confined_book_split_root(split_root / "linked_book", repo_root=self.ws)
        self.assertEqual(bsc.resolve_confined_book_split_root(split_root, repo_root=self.ws), split_root)

        # 4) Confined `--spec` and `--plan-out` under `work/`.
        work_dir = self.ws / "work"
        work_dir.mkdir()
        real_spec = work_dir / "spec.json"
        real_spec.write_text('{"parts": []}\n', encoding="utf-8")
        self._symlink(outside_json, work_dir / "linked_spec.json", is_dir=False)
        self._symlink(self.outside, work_dir / "linked_sub", is_dir=True)
        self._symlink(self.outside / "new_plan.json", work_dir / "dangling_plan.json", is_dir=False)

        self.assertEqual(bsc.resolve_confined_spec_json(real_spec, repo_root=self.ws), real_spec)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            bsc.resolve_confined_spec_json(work_dir / "linked_spec.json", repo_root=self.ws)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            bsc.resolve_confined_spec_json(work_dir / "linked_sub" / "spec.json", repo_root=self.ws)

        self.assertEqual(
            bsc.resolve_confined_work_plan_out(work_dir / "clean_plan.json", repo_root=self.ws),
            work_dir / "clean_plan.json",
        )
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            bsc.resolve_confined_work_plan_out(work_dir / "dangling_plan.json", repo_root=self.ws)
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            bsc.resolve_confined_work_plan_out(work_dir / "linked_sub" / "plan.json", repo_root=self.ws)

    def test_input_pdf_html_and_crop_spec_block_symlinks(self) -> None:
        secret_pdf = self.outside / "secret.pdf"
        secret_pdf.write_bytes(b"%PDF-1.4\n")
        secret_html = self.outside / "secret.html"
        secret_html.write_text("<html><head></head><body></body></html>", encoding="utf-8")
        secret_spec = self.outside / "secret_spec.json"
        secret_spec.write_text("[]", encoding="utf-8")

        sym_pdf = self.ws / "link.pdf"
        sym_html = self.ws / "link.html"
        sym_spec = self.ws / "link_spec.json"
        self._symlink(secret_pdf, sym_pdf, is_dir=False)
        self._symlink(secret_html, sym_html, is_dir=False)
        self._symlink(secret_spec, sym_spec, is_dir=False)

        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            fd.extract_images(sym_pdf, self.ws / "assets")
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            iops.render_pages(sym_pdf, self.ws / "pages")
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            iops.crop_from_json(sym_spec, self.ws / "crops")
        with self.assertRaisesRegex(ValueError, "symlink/junction"):
            pkg.embed_images_and_package(
                html_path=sym_html,
                optimize_image_bytes_fn=iops._optimize_image_bytes,
                out_html_path=str(self.ws / "out.html"),
            )


if __name__ == "__main__":
    unittest.main()
