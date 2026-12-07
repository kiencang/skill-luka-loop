"""Shared lazy PyMuPDF handle, detector thresholds (`DetectorConfig`), caption regexes and data models."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from image_ops import ensure_pymupdf


class _LazyPyMuPDF:
    """Stand-in for the `pymupdf` module shared by every detector submodule.

    Importing PyMuPDF loads the MuPDF DLLs, so it is deferred until the first attribute access
    (e.g. `pymupdf.Rect`). Each attribute is then cached on the instance, so later lookups cost
    the same as a plain module attribute.
    """

    def __getattr__(self, name: str):
        value = getattr(ensure_pymupdf(), name)
        setattr(self, name, value)
        return value


pymupdf = _LazyPyMuPDF()

RENDER_PAD = 4.0  # pt of page drawn around each detected box when the figure is rendered


def _ensure_pymupdf():
    """Return the real PyMuPDF module (importing it on first use) via the shared loader in `image_ops`."""
    return ensure_pymupdf()


@dataclass(frozen=True)
class DetectorConfig:
    """Centralized geometric and heuristic thresholds (units: PDF points or page fractions)."""

    # Phase 1: Text & caption segmentation
    col_split_gap_x: float = 12.0
    caption_cont_max_gap_y: float = 5.5
    # Phase 2 & 3: Page background, bleed, and ornament thresholds
    bg_area_ratio: float = 0.78
    bg_width_ratio: float = 0.90
    bg_height_ratio: float = 0.85
    vert_bleed_h_ratio: float = 0.92
    vert_bleed_w_ratio: float = 0.18
    horiz_bleed_w_ratio: float = 0.92
    horiz_bleed_h_ratio: float = 0.16
    hero_banner_h_ratio: float = 0.22
    hero_banner_min_words: int = 4
    # Phase 2: Raster dimensions
    min_raster_dim: float = 36.0
    min_raster_area: float = 1600.0
    min_strip_short_dim: float = 16.0
    min_strip_long_dim: float = 100.0
    min_strip_area: float = 1800.0
    # Phase 2: White-margin trimming of embedded images
    raster_trim_max_images: int = 40           # skip trimming on pages tiled with many images
    raster_trim_max_pixels: int = 60_000_000   # skip decoding absurdly large images
    raster_trim_min_gain: float = 0.03         # apply only when the box shrinks by >= 3% of its area
    # Phase 6: Line-level label attachment (max gap per side, pt; max growth per side from the original box)
    label_gap_left: float = 28.0
    label_gap_right: float = 20.0
    label_gap_top: float = 18.0
    label_gap_bottom: float = 26.0
    label_max_growth: float = 60.0
    # A tick-value or short-label row (numbers or words of <= 4 characters) is not prose despite its word count
    label_row_max_gap: float = 5.0           # max gap from the box to the row, pt
    label_row_max_words: int = 24
    label_row_max_rows: int = 2
    label_row_max_word_len: int = 4
    # Phase 6b: labels joined to a figure by a thin stroke (leader line, axis, reference line)
    stroke_label_touch: float = 6.0          # max distance from the stroke's outer end to the label line, pt
    stroke_label_max_growth: float = 100.0   # max growth per side from the box before this step, pt
    # Main text block (main_text.py): a plain text block of at least `main_text_min_words` words that scores at least
    # `main_text_min_score` of 100 points is body text, never part of a figure; no merge or label step may make a box
    # newly overlap one (Surgical Atlas p248). 13 words leaves out 12-word axis titles and in-figure sentences
    # (DocLayNet 1206.2292 p33, Book of Proof p193). main_text_min_words = 0 disables the guard.
    main_text_min_words: int = 13
    main_text_min_score: int = 70
    # Phase 6c: axis tick values drawn as one tiny image per glyph (old PDFs): such images within this gap of the
    # box are taken in (tick rows sit 3-8 pt from the plot frame; axis titles farther out are left out on purpose)
    glyph_image_max_dim: float = 12.0        # longest side of a glyph image, pt (tick digits are 5-11 pt)
    glyph_image_max_gap: float = 8.0         # max gap from the box to the image, pt
    # Phase 3: Vector clustering & text density
    cluster_tol_x: float = 5.0
    cluster_tol_y: float = 5.0
    min_vector_dim: float = 42.0
    max_vector_words: int = 200
    max_uncaptioned_vector_words: int = 80
    max_page_drawings: int = 200000
    dense_drawing_downsample_threshold: int = 2500
    dense_drawing_grid_pt: float = 6.0
    max_clustered_drawings: int = 12000
    # Phase 3b: regroup too_small pieces of figures split by the 5 pt clustering (gap per axis, pt)
    small_rescue_gap: float = 20.0
    small_rescue_max_pieces: int = 400
    # Phase 4: Caption linking & sibling propagation
    caption_below_max_gap: float = 64.0
    caption_below_bridge_gap: float = 96.0
    caption_above_max_gap: float = 68.0
    caption_side_max_gap_x: float = 35.0
    caption_side_align_y: float = 35.0
    caption_side_min_v_overlap: float = 10.0     # side caption must share this much height with the figure ...
    caption_side_v_overlap_frac: float = 0.35    # ... or this share of its own height, if smaller (1-2 line captions)
    edge_tab_band_frac: float = 0.10             # a box bleeding off the top/bottom edge and staying in this band is a page tab
    sibling_col_max_gap: float = 68.0
    sibling_row_max_gap: float = 42.0
    # Phase 5: Candidate merging
    touch_pad: float = 2.0
    same_caption_merge_gap: float = 68.0
    same_caption_row_merge_gap: float = 74.0
    merge_foreign_caption_frac: float = 0.30     # a merge may not cover this share of a caption neither box owns
    touching_merge_gap: float = 4.0
    # Final pass: a page's last unpaired figure and last unpaired caption are linked
    orphan_pair_max_gap: float = 150.0           # never link across a wider gap
    orphan_pair_swap_margin: float = 10.0        # caption this close to a captioned box hints at a mislink: skip
    orphan_pair_max_caption_lines: int = 10      # a longer "caption" is likely body text that starts with "Figure"
    # Text between a figure and its caption blocks the link only when it reads like body text
    caption_blocker_max_label_words: int = 8     # up to this many words ...
    caption_blocker_max_label_rows: int = 3      # ... in up to this many visual rows is a label, not a blocker
    # Per-page wall-clock budget (seconds); <= 0 disables the cap.
    max_page_seconds: float = 30.0
    # Fallback engine only (pypdf + pdfplumber): a page whose decompressed content stream is larger than this is
    # not analysed automatically and is reported in manifest `manual_crop_pages` for render+crop instead.
    # DocLayNet test (scientific_articles, 943 pages): only 2 pages exceed 2 MB, and they are the two slowest
    # under the fallback engine (44 s and 17-20 s alone, vs 10 s and 6 s with PyMuPDF). <= 0 disables the check.
    max_compat_content_bytes: int = 2_000_000
    # Vector clusters still judged (largest first, table lookups skipped) when the budget runs out mid-phase
    budget_late_clusters: int = 40


DEFAULT_CONFIG = DetectorConfig()


def heavy_page_content_bytes(page, cfg: DetectorConfig = DEFAULT_CONFIG) -> int:
    """Content-stream size of `page` when it is too heavy for the fallback engine, else 0.

    Only the fallback engine's Page offers `content_stream_bytes`; with PyMuPDF this is always 0.
    """
    limit = cfg.max_compat_content_bytes
    probe = getattr(page, "content_stream_bytes", None)
    if limit <= 0 or not callable(probe):
        return 0
    size = int(probe() or 0)
    return size if size > limit else 0


def heavy_page_warning(pno: int, size: int, cfg: DetectorConfig = DEFAULT_CONFIG) -> str:
    return (
        f"WARNING: Page {pno} has {size / 1e6:.1f} MB of vector content (> {cfg.max_compat_content_bytes / 1e6:g} MB "
        f"limit for the fallback PDF engine); skipped automatic figure detection on this page. "
        f"Render it and crop its figures manually (manifest: manual_crop_pages)."
    )
_LEAD_TRIM_RE = re.compile(r"^[\s•·▪▫▶►▸●○■□.\-–—*:]+")
_OPT_SUPP_PREFIX = r"(?:(?i:supplementary|extended\s+data|appendix)\s+)?"
_CAPTION_ID_BODY = (
    r"(?:(?:\s+|(?<=\.)\s*)(?:\d+(?:[.\-]\d+)*(?:[a-zA-Z])?|[IVXLCDM]+|[SA-Z]\.?\d+(?:[.\-]\d+)*(?:[a-zA-Z])?)"
    r"|\d+(?:[.\-]\d+)*(?:[a-zA-Z])?)"
)
_CAPTION_BOUNDARY = r"(?=$|[\s.:;\-–—|)\],])"
_FIG_CAPTION_RE = re.compile(
    rf"^{_OPT_SUPP_PREFIX}"
    r"(?i:figures?\.?|figs?\.?|hình(?:\s+(?:ảnh|minh\s+họa))?|sơ\s*đồ|biểu\s*đồ|scheme|chart|plate|diagram)"
    rf"{_CAPTION_ID_BODY}{_CAPTION_BOUNDARY}"
)
_TAB_CAPTION_RE = re.compile(
    rf"^{_OPT_SUPP_PREFIX}"
    r"(?i:tables?\.?|tabs?\.?|bảng)"
    rf"{_CAPTION_ID_BODY}{_CAPTION_BOUNDARY}"
)
_PROSE_AFTER_NUM_RE = re.compile(
    r"^\s+(?:shows|illustrates|presents|depicts|demonstrates|summarizes|compares|contrasts|displays|"
    r"indicates|lists|provides|gives|reports|reveals|confirms|suggests|highlights|describes|details|"
    r"evaluates|examines|explains|explores|contains|includes|measures|outlines|plots|records|reflects|"
    r"tracks|traces|is|was|are|were|has|have|can|may|will|"
    r"that|where|when|which|while|whereas|because|since|if|unless|although|though|after|before|until|"
    r"during|between|among|within|without|under|over|above|below|through|across|along|around|near|"
    r"against|despite|could|would|should|must|might|had|does|did|do|we|it|they|this|these|those|our|"
    r"their|its|here|there|also|only|still|already|clearly|further|again|"
    r"cho\s+thấy|minh\s+họa|mô\s+tả|trình\s+bày|tóm\s+tắt|so\s+sánh|chỉ\s+ra|thể\s+hiện)\b",
)
_PLURAL_CAPTION_NOUN_RE = re.compile(
    rf"^{_OPT_SUPP_PREFIX}(?i:figures\.?|figs\.?|tables\.?|tabs\.?)\b"
)
_PLURAL_PROSE_AFTER_NUM_RE = re.compile(
    r"^\s+(?:show|illustrate|present|depict|demonstrate|summarize|compare|contrast|display|indicate|"
    r"list|provide|give|report|reveal|confirm|suggest|highlight|describe|detail|evaluate|examine|"
    r"explain|explore|contain|include|measure|outline|plot|record|reflect|track|trace)\b",
)
_COMMA_PROSE_AFTER_NUM_RE = re.compile(r"^\s*,\s+[a-z]")
_INLINE_REF_AFTER_NUM_RE = re.compile(
    r"^(?:\s*[\)\]]|\s+(?:and|or)\s+(?i:fig(?:ure)?s?\.?|tables?\.?|tabs?\.?)\b|"
    r"\s+(?:for|as|to|in|on|at|with|by|from)\s+(?:a|an|the|this|more|further|details?|comparison|illustration|explanation)\b)"
)
_SUBPANEL_LABEL_RE = re.compile(r"^(?:\([a-zA-Z0-9]{1,2}\)|[a-zA-Z]\)\s)")
_NUMERIC_TOKEN_RE = re.compile(r"^[($€£¥+\-−±≈~<>≤≥]?\d[\d,./:%×x^eE+\-–—]*[)%°]?$|^(?:n/a|na|-|—|–)$", re.IGNORECASE)
_TICK_TOKEN_RE = re.compile(
    r"^[($€£¥+\-−±]?\d[\d,./:%^eE+\-]*[)%°]?$|^\([a-zA-Z0-9]{1,2}\)$|^[xyztrfkpqvnmXYZT]$"
)
_SECTION_HEADING_RE = re.compile(
    r"^(?:(?:\d+(?:\.\d+)*\.?|[IVXLCDM]+\.)\s+[A-Z][a-zA-Z]{2,}|(?:Abstract|Introduction|Conclusion|References|Appendix|Methods|Results|Discussion)\b)"
)


@dataclass
class TextBlock:
    rect: pymupdf.Rect
    text: str
    kind: str  # "fig_caption", "tab_caption", "text"
    word_count: int = 0
    rows: int = 0  # visual rows: PDF lines that overlap vertically count once

    def __post_init__(self) -> None:
        if self.word_count == 0 and self.text:
            self.word_count = len(self.text.split())
        if self.rows == 0 and self.text:
            self.rows = len(self.text.splitlines())


@dataclass
class CandidateBox:
    rect: pymupdf.Rect
    caption_idx: int | None = None
    caption_side: str = ""  # "below", "above", "side", ""
    caption_score: float = float("inf")
    source: str = "vector"  # "raster", "vector", "hybrid"
    drawings: int = 0
    origin_kind: str = "vector"  # "raster" | "vector"


@dataclass(frozen=True)
class FilterDecision:
    keep: bool
    reason: str
    soft_reject: bool = False


@dataclass
class PageTableInfo:
    rect: pymupdf.Rect
    row_count: int
    col_count: int


@dataclass
class PageContext:
    """Single-pass extracted structure of one PDF page shared across all pipeline phases."""

    page: pymupdf.Page
    page_rect: pymupdf.Rect
    pw: float
    ph: float
    text_blocks: list[TextBlock]
    fig_captions: list[TextBlock]
    tab_captions: list[TextBlock]
    words: list[tuple]
    word_rects: list[pymupdf.Rect]
    drawings: list[dict]
    separator_rules: list[pymupdf.Rect]
    trace: list[str] = field(default_factory=list)
    running_heads: list[pymupdf.Rect] = field(default_factory=list)  # repeated heads/folios (running_heads.py)
    small_vector_rejects: list[pymupdf.Rect] = field(default_factory=list)  # clusters rejected as too_small
    image_rects: list[pymupdf.Rect] = field(default_factory=list)  # every placed image (set by detect_raster_regions)
    main_text: list[pymupdf.Rect] | None = None  # main text blocks, filled on first use (main_text.main_text_rects)
    _page_tables: list[PageTableInfo] | None = None
    deadline: float | None = None
    _clock: Callable[[], float] = field(default=time.monotonic, repr=False)
    timed_out: bool = False

    def budget_exceeded(self, stage: str = "") -> bool:
        """True once the per-page time budget has elapsed (sticky once triggered).

        Pages finishing under the budget never trigger this, keeping their code path identical.
        """
        if not self.timed_out and self.deadline is not None and self._clock() >= self.deadline:
            self.timed_out = True
            self.log("budget:exceeded")
        if self.timed_out:
            if stage:
                self.log(f"budget:skip {stage}")
            return True
        return False

    def is_running_head(self, rect: pymupdf.Rect) -> bool:
        """True when at least half of `rect` is covered by running heads or folios of the document."""
        if not self.running_heads or rect.is_empty:
            return False
        covered = sum((rect & h).get_area() for h in self.running_heads)
        return covered >= 0.5 * rect.get_area()

    def _table_paths_kwargs(self) -> dict:
        """Reuse `self.drawings` for `find_tables()` on private copies.

        PyMuPDF's table finder edits the paths it is given: it widens `rect` in place and appends a closing
        segment to `items` of every closed line path. Both are cloned so the detector's own drawings (whose item
        counts several rules read) stay as extracted, however many times tables are searched. `rect` is the drawn,
        unclipped bbox: a white page background clipped to a figure would otherwise frame it as a table
        (DocLayNet 1001.0583 p6).
        """
        if getattr(self.page, "rotation", 0) % 360 != 0:
            return {}
        return {
            "paths": [
                {**dr, "rect": pymupdf.Rect(dr.get("unclipped_rect", dr["rect"])), "items": list(dr["items"])}
                for dr in self.drawings
            ]
        }

    def find_tables_in_clip(self, clip: pymupdf.Rect) -> list[PageTableInfo]:
        """Run `find_tables(clip=...)` reusing already-extracted page drawings."""
        if self.budget_exceeded("find_tables_clip"):
            return []
        return [
            PageTableInfo(pymupdf.Rect(t.bbox), t.row_count, t.col_count)
            for t in self.page.find_tables(clip=clip, **self._table_paths_kwargs()).tables
        ]

    def get_page_tables(self) -> list[PageTableInfo]:
        """Lazily run whole-page `find_tables()` at most once per page."""
        if self._page_tables is None:
            if self.budget_exceeded("find_tables"):
                return []
            self._page_tables = [
                PageTableInfo(pymupdf.Rect(t.bbox), t.row_count, t.col_count)
                for t in self.page.find_tables(**self._table_paths_kwargs()).tables
            ]
        return self._page_tables

    def log(self, msg: str) -> None:
        self.trace.append(msg)
