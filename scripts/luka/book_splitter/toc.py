"""Backward-compatible facade re-exporting Tier 0 (`bookmarks`) and Tier 1 (`printed_toc`)."""

from __future__ import annotations

from .bookmarks import (
    _cached_lines_match_heading,
    _choose_primary_level,
    _demote_repeated_chapter_end_sections,
    _extract_page_heading_lines,
    _extract_primary_and_subs,
    _merge_split_chapter_bookmarks,
    _snap_off_by_one_bookmarks,
    _validate_embedded_toc,
)
from .printed_toc import (
    _attach_goto_links_to_rows,
    _check_toc_page_coverage,
    _detect_garbled_toc_adjacent_pages,
    _detect_printed_toc_pages,
    _extract_bounded_pages_text,
    _extract_visual_rows,
    _find_column_gutters,
    _goto_link_stats,
    _group_frags_into_visual_rows,
    _leading_page_stats,
    _score_row_subset,
    _score_toc_page,
    _score_toc_page_visual,
)

__all__ = [
    "_attach_goto_links_to_rows",
    "_cached_lines_match_heading",
    "_check_toc_page_coverage",
    "_choose_primary_level",
    "_demote_repeated_chapter_end_sections",
    "_detect_garbled_toc_adjacent_pages",
    "_detect_printed_toc_pages",
    "_extract_bounded_pages_text",
    "_extract_page_heading_lines",
    "_extract_primary_and_subs",
    "_extract_visual_rows",
    "_find_column_gutters",
    "_goto_link_stats",
    "_group_frags_into_visual_rows",
    "_leading_page_stats",
    "_merge_split_chapter_bookmarks",
    "_score_row_subset",
    "_score_toc_page",
    "_score_toc_page_visual",
    "_snap_off_by_one_bookmarks",
    "_validate_embedded_toc",
]
