"""Smart standard-PDF book splitter (`InspectBook`, `ResolveSplit`, `SplitBook`).

Designed exclusively for text-layer (born-digital / OCR'd) PDF books placed inside `input/`
and writes split chapter PDFs to `book-split/<book_stem>/` using PyMuPDF (zero extra deps).

Submodules, in strictly acyclic layering order:
  constants    shared safety limits, compiled regexes, pure text/Roman-numeral helpers
  confinement  strict path confinement (`input/`, `work/`, `book-split/`), `-PlanOut`, stdout compaction
  features     scan detection, native `PageLabels`, single-pass page feature & fallback heading extraction
  toc          Tier 0 bookmark validation/flattening + Tier 1 visual 1-col/2-col printed TOC detection
  alignment    Tier 1 multi-signal alignment (piecewise offset + fast fuzzy heading match + monotonic DP)
  planner      split plan builder (Front/Back matter, >100p auto-subdivision, 100% page conservation QA)
  actions      public actions (`inspect_book`, `resolve_split`, `split_book`) and lossless PDF writing

This package keeps the public names of the former single-file `book_splitter.py`.
"""

from __future__ import annotations

from . import constants
from .actions import _choose_unique_book_subdir, inspect_book, resolve_split, split_book
from .confinement import (
    _compact_items_for_stdout,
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
    "DEFAULT_MAX_CHAPTER_PAGES",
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
    "constants",
    "inspect_book",
    "resolve_confined_book_split_root",
    "resolve_confined_input_pdf",
    "resolve_confined_spec_json",
    "resolve_confined_work_plan_out",
    "resolve_split",
    "split_book",
]
