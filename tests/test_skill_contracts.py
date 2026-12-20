"""Contract tests: SKILL.md / si_*.md must stay in step with the scripts the agent is told to run.

The agent never reads `scripts/` (SKILL.md forbids it), so every command, sub-command and flag written in the
Markdown instructions has to exist in the real CLI, and every file the instructions point to has to exist.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
DOCS = sorted(REPO_ROOT.glob("*.md"))
INSTRUCTION_DOCS = [
    REPO_ROOT / n
    for n in ("SKILL.md", "si_translation.md", "si_layout.md", "si_split.md", "si_long_doc.md", "si_figure.md")
]

# A command starts at `python3 -B scripts/<name>.py` and ends at a backtick or end of line.
_CMD_RX = re.compile(r"python3 -B (scripts/[A-Za-z0-9_]+\.py)([^`\n]*)")
_LOCAL_LINK_RX = re.compile(r"\]\((\./[^)#\s]+)\)")
_FRONTMATTER_RX = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _documented_commands() -> list[tuple[str, str, list[str]]]:
    """Return (doc name, script path, argv tokens) for every scripted command in the instruction docs."""
    found: list[tuple[str, str, list[str]]] = []
    for doc in INSTRUCTION_DOCS:
        for m in _CMD_RX.finditer(_read(doc)):
            found.append((doc.name, m.group(1), shlex.split(m.group(2).strip())))
    return found


def _help_text(script: str, sub: str | None) -> str:
    argv = [sys.executable, "-B", str(REPO_ROOT / script)] + ([sub] if sub else []) + ["--help"]
    proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", cwd=REPO_ROOT, timeout=60)
    if proc.returncode != 0:
        raise AssertionError(f"{' '.join(argv)} failed:\n{proc.stderr}")
    return proc.stdout


class TestSkillManifest(unittest.TestCase):
    def test_frontmatter_has_name_and_description(self) -> None:
        m = _FRONTMATTER_RX.match(_read(REPO_ROOT / "SKILL.md"))
        self.assertIsNotNone(m, "SKILL.md must start with YAML frontmatter")
        assert m is not None
        fields = dict(line.split(":", 1) for line in m.group(1).splitlines() if ":" in line)
        self.assertEqual(fields.get("name", "").strip(), "skill-luka-loop")
        self.assertGreater(len(fields.get("description", "").strip()), 50)

    def test_local_markdown_links_resolve(self) -> None:
        for doc in DOCS:
            for target in _LOCAL_LINK_RX.findall(_read(doc)):
                with self.subTest(doc=doc.name, target=target):
                    self.assertTrue((REPO_ROOT / target).exists(), f"{doc.name} links to missing {target}")

    def test_requirements_pin_pymupdf(self) -> None:
        reqs = [ln.strip() for ln in _read(SCRIPTS_DIR / "requirements.txt").splitlines() if ln.strip()]
        self.assertTrue(any(re.fullmatch(r"PyMuPDF==\d+\.\d+\.\d+", r) for r in reqs), reqs)

    def test_no_bytecode_or_cache_committed(self) -> None:
        stray = [p for p in SCRIPTS_DIR.rglob("*") if p.suffix == ".pyc" or p.name == "__pycache__"]
        self.assertEqual(stray, [], "the skill folder may be read-only on the server; ship no bytecode")


_CHANGELOG_HEADING_RX = re.compile(r"^## \[(\d+\.\d+\.\d+)\]", re.MULTILINE)


def _version_key(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


class TestVersionAndChangelog(unittest.TestCase):
    """version.txt tells users which release they downloaded; CHANGELOG.md must describe that release."""

    def test_version_file_holds_one_semantic_version(self) -> None:
        text = _read(REPO_ROOT / "version.txt")
        self.assertRegex(text, r"\A\d+\.\d+\.\d+\n?\Z")

    def test_changelog_starts_with_the_current_version(self) -> None:
        versions = _CHANGELOG_HEADING_RX.findall(_read(REPO_ROOT / "CHANGELOG.md"))
        self.assertTrue(versions, "CHANGELOG.md has no '## [x.y.z]' entries")
        self.assertEqual(versions[0], _read(REPO_ROOT / "version.txt").strip())

    def test_changelog_versions_are_unique_and_newest_first(self) -> None:
        versions = _CHANGELOG_HEADING_RX.findall(_read(REPO_ROOT / "CHANGELOG.md"))
        keys = [_version_key(v) for v in versions]
        self.assertEqual(keys, sorted(set(keys), reverse=True))

    def test_only_version_txt_ships_in_the_skill_zip(self) -> None:
        proc = subprocess.run(
            ["git", "check-attr", "export-ignore", "--", "version.txt", "CHANGELOG.md", "README.md"],
            capture_output=True, text=True, cwd=REPO_ROOT,
        )
        if proc.returncode != 0:
            self.skipTest("not a git checkout")
        attrs = dict(line.split(": export-ignore: ", 1) for line in proc.stdout.splitlines())
        self.assertNotEqual(attrs.get("version.txt"), "set", "version.txt must be in the zip users download")
        self.assertEqual(attrs.get("CHANGELOG.md"), "set", "CHANGELOG.md stays on GitHub, out of the skill zip")
        self.assertEqual(attrs.get("README.md"), "set", "README.md stays on GitHub, out of the skill zip")

    def test_shipped_docs_do_not_link_to_the_changelog_locally(self) -> None:
        # Instruction docs ship in the zip while CHANGELOG.md does not: a relative link would be dead there.
        for doc in INSTRUCTION_DOCS:
            with self.subTest(doc=doc.name):
                self.assertNotRegex(_read(doc), r"\]\((?:\./)?CHANGELOG\.md")


class TestPythonVersionGuard(unittest.TestCase):
    def test_old_python_gets_a_clear_error_instead_of_a_regex_traceback(self) -> None:
        import contextlib
        import io
        from unittest import mock

        sys.path.insert(0, str(SCRIPTS_DIR))
        import _luka

        err = io.StringIO()
        with mock.patch.object(_luka.sys, "version_info", (3, 10, 0)), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as cm:
                _luka.run(["--help"])
        self.assertEqual(cm.exception.code, 1)
        self.assertIn("Python 3.11+ is required", err.getvalue())


class TestDocumentedCommands(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.commands = _documented_commands()
        cls._help_cache: dict[tuple[str, str | None], str] = {}

    def _help(self, script: str, sub: str | None) -> str:
        key = (script, sub)
        if key not in self._help_cache:
            self._help_cache[key] = _help_text(script, sub)
        return self._help_cache[key]

    def test_every_script_is_documented(self) -> None:
        documented = {script for _, script, _ in self.commands}
        public_scripts = sorted(p.name for p in SCRIPTS_DIR.glob("*.py") if not p.name.startswith("_"))
        self.assertIn("translate_figure.py", public_scripts)
        for name in public_scripts:
            with self.subTest(script=name):
                self.assertIn(f"scripts/{name}", documented)

    def test_documented_scripts_subcommands_and_flags_exist(self) -> None:
        self.assertGreaterEqual(len(self.commands), 10)
        for doc, script, tokens in self.commands:
            with self.subTest(doc=doc, script=script, argv=" ".join(tokens)):
                self.assertTrue((REPO_ROOT / script).is_file(), f"{doc} runs missing {script}")
                sub = tokens[0] if tokens and not tokens[0].startswith("-") else None
                help_text = self._help(script, sub)
                for raw_tok in tokens:
                    tok = raw_tok.lstrip("[").rstrip("]")
                    if tok.startswith("--"):
                        flag = tok.split("=", 1)[0]
                        self.assertRegex(help_text, rf"(?m)(^|\s){re.escape(flag)}\b", f"{doc}: {script} {sub or ''} has no {flag}")

    def test_documented_defaults_match_cli(self) -> None:
        # Defaults the instructions promise to the agent (SKILL.md "Contract" sections) must be what the
        # wrapper actually forwards to the Luka-Loop engine.
        cases = [
            ("extract_pdf_assets.py", ["extract", "--pdf", "a.pdf"], ["--dpi=180", "--max-meta-bytes=16384",
             "--max-meta-words=20", "--out-dir=work/assets"]),
            ("extract_pdf_assets.py", ["render", "--pdf", "a.pdf"], ["--scale=2.5", "--out-dir=work/pages"]),
            ("extract_pdf_assets.py", ["crop", "--spec", "s.json"], ["--out-dir=work/assets"]),
            ("extract_pdf_assets.py", ["plan-chunks"], ["--manifest=work/assets/manifest.json", "--out-dir=work/chunks", "--max-pages=20"]),
            ("extract_pdf_assets.py", ["check-chunks"], ["--plan=work/chunks/plan.json", "--glossary=work/glossary.md"]),
            ("pack_html.py", ["--html", "d.html", "--out", "o.html"], ["--quality=95", "--max-width=1400"]),
            ("pack_html.py", ["--head", "work/theme_head.html", "--plan", "work/chunks/plan.json", "--out", "o.html"],
             ["--head=work/theme_head.html", "--plan=work/chunks/plan.json", "--quality=95", "--max-width=1400"]),
            ("split_pdf_book.py", ["inspect", "--pdf", "b.pdf"], ["--max-chapter-pages=100"]),
            ("split_pdf_book.py", ["split", "--pdf", "b.pdf", "--spec", "p.json"],
             ["--out-dir=artifacts/file_generation/ttl=63d/intermediate/book-split"]),
        ]
        skill_text = (
            _read(REPO_ROOT / "SKILL.md")
            + _read(REPO_ROOT / "si_split.md")
            + _read(REPO_ROOT / "si_long_doc.md")
            + _read(REPO_ROOT / "si_figure.md")
        )
        for script, argv, expected in cases:
            with self.subTest(script=script, argv=argv):
                forwarded = _forwarded_argv(script, argv)
                for item in expected:
                    self.assertIn(item, forwarded)
                    flag, _, value = item.partition("=")
                    if value and flag not in ("--quality",):
                        self.assertIn(value, skill_text, f"SKILL docs no longer mention default {item}")


def _forwarded_argv(script: str, argv: list[str]) -> list[str]:
    """Run a wrapper's main() with `_luka.run` stubbed out and return the argv it forwards."""
    import importlib.util
    from unittest import mock

    spec = importlib.util.spec_from_file_location(f"wrapper_{script[:-3]}", SCRIPTS_DIR / script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    captured: list[list[str]] = []
    with mock.patch.object(module, "run", side_effect=captured.append), mock.patch.object(sys, "argv", [script, *argv]):
        module.main()
    assert len(captured) == 1
    return captured[0]


@unittest.skipIf(os.environ.get("LUKA_BUNDLED_TEST") == "1", "already running on the bundled layout")
class TestReleaseBundle(unittest.TestCase):
    """The zip users download ships scripts/luka/ folded into scripts/_luka.py (dev/bundle_scripts.py)."""

    def test_bundle_ships_six_files_and_every_luka_module_verbatim(self) -> None:
        spec = importlib.util.spec_from_file_location("bundle_scripts", REPO_ROOT / "dev" / "bundle_scripts.py")
        bundler = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bundler)
        with tempfile.TemporaryDirectory() as td:
            names = bundler.build(SCRIPTS_DIR, Path(td))
            bundle = (Path(td) / "_luka.py").read_text(encoding="utf-8")

        # Every script SKILL.md tells the agent to run ships, plus the bundle and requirements.txt; nothing else.
        named = {Path(m.group(1)).name for doc in INSTRUCTION_DOCS for m in _CMD_RX.finditer(_read(doc))}
        self.assertEqual(set(names), named | {"_luka.py", "requirements.txt"})

        stored = {}
        for node in ast.parse(bundle).body:
            if (
                isinstance(node, ast.Assign)
                and isinstance(node.targets[0], ast.Subscript)
                and getattr(node.targets[0].value, "id", "") == "_LB_MODULES"
            ):
                _is_pkg, rel, src = ast.literal_eval(node.value)
                stored[rel] = src
            elif isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "_LB_LAUNCHER_SOURCE":
                self.assertEqual(ast.literal_eval(node.value), (SCRIPTS_DIR / "_luka.py").read_text(encoding="utf-8"))
                stored["<launcher>"] = ""
        on_disk = {
            p.relative_to(SCRIPTS_DIR / "luka").as_posix(): p.read_text(encoding="utf-8")
            for p in (SCRIPTS_DIR / "luka").rglob("*.py")
            if "__pycache__" not in p.parts
        }
        self.assertIn("<launcher>", stored, "the original scripts/_luka.py launcher must be in the bundle")
        stored.pop("<launcher>")
        self.assertEqual(sorted(stored), sorted(on_disk))
        for rel, src in on_disk.items():
            self.assertEqual(stored[rel], src, f"{rel} must be stored verbatim")


if __name__ == "__main__":
    unittest.main()
