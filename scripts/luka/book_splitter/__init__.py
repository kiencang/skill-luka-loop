"""Smart standard-PDF book splitter (`InspectBook`, `ResolveSplit`, `SplitBook`).

Designed exclusively for text-layer (born-digital / OCR'd) PDF books placed inside `input/`
and writes split chapter PDFs to `book-split/<book_stem>/` using PyMuPDF (zero extra deps).

Submodules, in strictly acyclic layering order:
  constants    shared safety limits, compiled regexes, pure text/Roman-numeral helpers
  confinement  strict path confinement (`input/`, `work/`, `book-split/`), `--plan-out`, stdout compaction
  features     scan detection, native `PageLabels`, single-pass page feature & fallback heading extraction
  bookmarks    Tier 0 embedded PDF bookmark validation, hierarchy flattening, and off-by-one snapping
  printed_toc  Tier 1 visual 1/2/3-col & 2-up printed TOC detection, GOTO links, coverage & CMap checks
  toc          backward-compatible facade re-exporting `bookmarks` + `printed_toc`
  alignment    Tier 1 multi-signal alignment (piecewise offset + fast fuzzy heading match + monotonic DP)
  subsplit     >100p long-chapter automatic subdivision along clean subsection/heading boundaries
  planner      split plan builder (Front/Back matter, tiny-part merging, 100% page conservation QA)
  actions      public actions (`inspect_book`, `resolve_split`, `split_book`) and lossless PDF writing

This package keeps the public names of the former single-file `book_splitter.py`.
"""

from __future__ import annotations

from . import bookmarks, constants, printed_toc, subsplit, toc
from .actions import _choose_unique_book_subdir, inspect_book, resolve_split, split_book
from .confinement import (
    ALLOWED_BOOK_SPLIT_DIRS,
    BOOK_SPLIT_DIR,
    GEMINI_BOOK_SPLIT_DIR,
    _compact_items_for_stdout,
    default_book_split_dir,
    resolve_confined_book_split_root,
    resolve_confined_input_pdf,
    resolve_confined_spec_json,
    resolve_confined_work_plan_out,
)
from .constants import (
    _FRONT_MATTER_RE,
    _PART_LABEL_RE,
    DEFAULT_MAX_CHAPTER_PAGES,
    MAX_BOOKMARK_BYTES,
    MAX_BOOKMARK_ITEMS,
    MAX_PLAN_STDOUT_BYTES,
    MAX_PLAN_STDOUT_ITEMS,
    MAX_PROBE_PAGES,
    MAX_SNIPPET_CANDIDATES,
    MAX_SNIPPET_CHARS,
    MAX_SNIPPET_ENTRIES,
    MAX_SNIPPET_TOTAL_BYTES,
    MAX_SPLIT_PAGES,
    MAX_SPLIT_STDOUT_FILES,
    MAX_SUBDIR_COLLISIONS,
    MAX_TOC_BYTES_OUT,
    MAX_TOC_PAGES_OUT,
    _clean_bookmark_title,
    _normalize_text,
    _parse_bare_roman_part,
)
from .planner import _build_split_plan
from .toc import _choose_primary_level, _extract_primary_and_subs

__all__ = [
    "ALLOWED_BOOK_SPLIT_DIRS",
    "BOOK_SPLIT_DIR",
    "DEFAULT_MAX_CHAPTER_PAGES",
    "GEMINI_BOOK_SPLIT_DIR",
    "MAX_BOOKMARK_BYTES",
    "MAX_BOOKMARK_ITEMS",
    "MAX_PLAN_STDOUT_BYTES",
    "MAX_PLAN_STDOUT_ITEMS",
    "MAX_PROBE_PAGES",
    "MAX_SNIPPET_CANDIDATES",
    "MAX_SNIPPET_CHARS",
    "MAX_SNIPPET_ENTRIES",
    "MAX_SNIPPET_TOTAL_BYTES",
    "MAX_SPLIT_PAGES",
    "MAX_SPLIT_STDOUT_FILES",
    "MAX_SUBDIR_COLLISIONS",
    "MAX_TOC_BYTES_OUT",
    "MAX_TOC_PAGES_OUT",
    "_FRONT_MATTER_RE",
    "_PART_LABEL_RE",
    "_build_split_plan",
    "_choose_primary_level",
    "_choose_unique_book_subdir",
    "_clean_bookmark_title",
    "_compact_items_for_stdout",
    "_extract_primary_and_subs",
    "_normalize_text",
    "_parse_bare_roman_part",
    "bookmarks",
    "constants",
    "default_book_split_dir",
    "inspect_book",
    "printed_toc",
    "resolve_confined_book_split_root",
    "resolve_confined_input_pdf",
    "resolve_confined_spec_json",
    "resolve_confined_work_plan_out",
    "resolve_split",
    "split_book",
    "subsplit",
    "toc",
]
