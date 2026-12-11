"""Shared limits, compiled patterns, and pure text/number helpers for `book_splitter`."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

# Generous hard caps for high reliability while keeping token usage tightly bounded
MAX_SPLIT_PAGES = 3000  # safety ceiling for book splitting (0 disables in Python dev calls)
DEFAULT_MAX_CHAPTER_PAGES = 100
DEFAULT_MIN_CHAPTER_PAGES = 5  # merge <5p fragments into same-role neighbors on books >= 30p
MIN_PAGES_FOR_TINY_MERGE = 30
SUSPICIOUS_CHAPTER_PAGES = 200  # trigger Agent visual TOC check if any resolved chapter/gap > 200 pages
SUSPICIOUS_CHAPTER_RATIO = 0.35  # trigger Agent visual TOC check if any resolved chapter/gap > 35% of book
MIN_PAGES_FOR_RATIO_GUARD = 60  # skip >35% ratio trigger on tiny <60p booklets with 2-3 natural parts
MIN_TOC_COVERAGE_RATIO = 0.60  # warn in Tier-1 InspectBook if numeric TOC max page < 60% of total pages
SCAN_SAMPLE_COUNT = 20
MIN_TEXT_CHARS_PER_PAGE = 30
MIN_TEXT_PAGE_RATIO = 0.25

TOC_SCAN_WINDOW = 60  # scan first 60 pages internally (0 tokens) to locate printed TOC
MAX_TOC_PAGES_OUT = 25  # max TOC text pages emitted to stdout
MAX_TOC_BYTES_OUT = 48 * 1024  # 48 KB hard cap for printed TOC text
MAX_PROBE_PAGES = 25  # max pages per explicit --probe-pages request
MAX_BOOKMARK_ITEMS = 400
MAX_BOOKMARK_BYTES = 32 * 1024

MAX_SNIPPET_ENTRIES = 12  # max uncertain entries with candidate snippets
MAX_SNIPPET_CANDIDATES = 5  # candidate pages per uncertain entry
MAX_SNIPPET_CHARS = 700  # max chars per candidate page snippet
MAX_SNIPPET_TOTAL_BYTES = 24 * 1024

MAX_PLAN_STDOUT_ITEMS = 120  # compact stdout plan preview only above 120 parts (when --plan-out saves full JSON)
MAX_PLAN_STDOUT_BYTES = 40 * 1024  # 40 KB soft ceiling for stdout suggested_plan / resolved_entries preview
MAX_SPLIT_STDOUT_FILES = 150  # print every split filename up to 150 files; summarize head+tail beyond that
MAX_SUBDIR_COLLISIONS = 9999  # hard cap for auto-numbered book-split/<stem>_N collision loop

# Security caps against PDF outline bombs, disk amplification, invisible prompt injection, and oversized JSON specs
MAX_BOOKMARK_TITLE_CHARS = 300  # soft truncation cap per bookmark/plan title (never applied to raw TOC page rows)
MAX_RAW_TOC_ABS = 50_000  # absolute hard cap on raw bookmarks
MAX_RAW_TOC_FLOOR = 5_000  # minimum raw-bookmark allowance for short PDFs
MAX_RAW_TOC_PER_PAGE = 15  # density-scaled allowance: min(50_000, max(5_000, total_pages * 15))
RAW_TOC_PRUNE_THRESHOLD = 10_000  # above 10k raw bookmarks, keep levels <= 3 cleanly in O(N)
MAX_SPLIT_PARTS = 500  # hard cap on output PDF files in split_book (safe for 3,000p books, blocks disk bombs)
MAX_RESOLVE_ENTRIES = 1000  # hard cap on Tier-1 ResolveSplit TOC entries (prevents O(E*P) CPU exhaustion)
MAX_BOOKMARK_SNAP_UNIQUE_PAGES = 250  # unique page-parse budget in _snap_off_by_one_bookmarks
MAX_SPEC_JSON_BYTES = 10 * 1024 * 1024  # 10 MB hard cap for --spec files

_TOC_HEADING_RE = re.compile(
    r"(?:^|\b)(?:table\s+of\s+contents?|brief\s+contents?|detailed\s+contents?|contents|mục\s+lục|muc\s+luc)(?:\b|$)",
    re.IGNORECASE,
)
_TOC_TABLE_HEADER_RE = re.compile(
    r"\b(?:sl\.?|s\.?\s*no\.?|sr\.?\s*no\.?|chapter(?:/s)?|title)\b[^\n]{0,80}\bpage(?:\s*no\.?)?\b",
    re.IGNORECASE,
)
_TOC_PROSE_MENTION_RE = re.compile(r"\bthe\s+contents\s+of\b", re.IGNORECASE)
_NON_TOC_LIST_RE = re.compile(
    r"(?:^|\b)(?:(?:list\s*of|table\s+of)\s+(?:figures(?:\s+and\s+tables)?|tables(?:\s+and\s+figures)?|"
    r"illustrations|abbreviations|symbols|acronyms|boxes|maps|plates|charts|graphs|diagrams|"
    r"examples|algorithms|(?:code\s+)?listings|changes)|"
    r"errata|change\s+log|revision\s+history|document\s+history|record\s+of\s+changes|summary\s+of\s+changes|"
    r"danh\s+mục\s+(?:hình|bảng|từ\s+viết\s+tắt))(?:\b|$)|"
    r"^\s*(?:figures|tables|boxes|illustrations|maps|charts|graphs|diagrams|plates)\s*$",
    re.IGNORECASE,
)
_TOC_STOP_PROSE_HEAD_RE = re.compile(
    r"^\s*(?:preface|foreword|acknowledg(?:e)?ments?|executive\s+summary|introduction|abbreviations(?:\s+and\s+acronyms)?)\s*$",
    re.IGNORECASE,
)
_STRICT_ROMAN_PAGE_PAT = (
    r"(?:c(?:xc|xl|l?x{0,3})?(?:ix|iv|v?i{0,3})?|"
    r"(?:xc|xl|l?x{1,3}|l)(?:ix|iv|v?i{0,3})?|"
    r"(?:ix|iv|v?i{1,3}|v))"
)
_TOC_PAGE_TOKEN_RE = re.compile(
    rf"^(?:\d{{1,4}}|{_STRICT_ROMAN_PAGE_PAT}|\d{{1,2}}-\d{{1,3}}|[A-Z]{{1,2}}-\d{{1,3}})$",
    re.IGNORECASE,
)
_TOC_LINE_TRAILING_PAGE_RE = re.compile(
    r"^(?P<head>.{3,}?)(?:(?<![.·\-–—_\ufffd])[.·\-–—_\ufffd]{2,}+|(?<!\s)\s++)\s*+"
    rf"(?P<page>\d{{1,4}}|{_STRICT_ROMAN_PAGE_PAT}|\d{{1,2}}-\d{{1,3}}|[A-Z]{{1,2}}-\d{{1,3}})[ \t]*+$",
    re.IGNORECASE,
)
_TOC_LINE_LEADING_PAGE_RE = re.compile(
    rf"^(?P<page>\d{{1,4}}|{_STRICT_ROMAN_PAGE_PAT})\s++(?P<tail>[\"'“‘«]?[A-Za-zÀ-Ỹ][^\n]{{2,}})$",
    re.IGNORECASE,
)
_BARE_TOC_STRUCTURAL_LABEL_RE = re.compile(
    rf"^(?:\d{{1,3}}[.)]\s++)?"
    rf"(?:chapter|ch\.|part|unit|section|book|module|lesson|appendix|annex|volume|vol\.|phần|chương)"
    rf"\s++(?:\d{{1,3}}|{_STRICT_ROMAN_PAGE_PAT}|[A-Z])\.?\s*+$",
    re.IGNORECASE,
)
_RUNNING_TOC_HEADER_RE = re.compile(
    rf"^(?:(?:\d{{1,4}}|{_STRICT_ROMAN_PAGE_PAT})\s++(?:table\s+of\s+)?contents|"
    rf"(?:table\s+of\s+)?contents\s++(?:\d{{1,4}}|{_STRICT_ROMAN_PAGE_PAT}))$",
    re.IGNORECASE,
)
_MONTH_YEAR_TAIL_RE = re.compile(
    r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r",?\s+(?:1[89]\d{2}|20\d{2})\s*$",
    re.IGNORECASE,
)
_WEAK_TOC_HEAD_END_RE = re.compile(r"[=+\-,({\[<>]$")
_TOC_DOTTED_RE = re.compile(r"(?:\.{3,}|·{3,}|-{3,}|–{3,}|—{3,}|_{3,}|…{2,}|\ufffd{3,})")
_LONG_DOT_LEADER_RE = re.compile(
    r"(?:(?:\. ?){4,}|(?:· ?){4,}|(?:- ?){4,}|(?:– ?){4,}|(?:— ?){4,}|(?:_ ?){4,}|…{2,}|(?:\ufffd ?){3,})"
)
_WORD_NUM_PAT = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_PART_LABEL_RE = re.compile(
    rf"^(?:part|phần|phan|book|section)\s+(?:[ivxlcdm]+|\d+|{_WORD_NUM_PAT})\b",
    re.IGNORECASE,
)
_SECTION_LABEL_RE = re.compile(
    rf"^section\s+(?:[ivxlcdm]+|\d+|{_WORD_NUM_PAT})\b",
    re.IGNORECASE,
)
_WORD_INTERNAL_BOOKMARK_RE = re.compile(
    r"^_(?:Hlk|Ref|Toc|GoBack|Hlt|OLE_LINK|BookMark)\w*$",
    re.IGNORECASE,
)
_FILENAME_BOOKMARK_RE = re.compile(
    r"(?:\.(?:pdf|docx?|indd|qxd|fm|eps|ps|ai)\s*$|"
    r"^(?!.*\s).*(?:cover[-_]?front|cover[-_]?back|front[-_]?cover|back[-_]?cover|"
    r"blank[-_]?page|interior[-_]?screen|pdfx\d|press[-_]?ready|print[-_]?ready|final[-_]?v?\d))",
    re.IGNORECASE,
)
_AUX_BOOKMARK_CONTAINER_RE = re.compile(
    r"^(?:list\s+of\s+)?(?:boxes|figures|tables|maps|charts|illustrations|diagrams|text\s+boxes|"
    r"tables\s+and\s+figures|figures\s+and\s+tables)$",
    re.IGNORECASE,
)
_BARE_SPLIT_CHAPTER_LABEL_RE = re.compile(
    rf"^(?:chapter|ch\.|chương|chuong|appendix|annex)\s+(?:\d+|[A-Z]|[ivxlcdm]+|{_WORD_NUM_PAT})\.?\s*$",
    re.IGNORECASE,
)
_BARE_ROMAN_PART_RE = re.compile(
    r"^(?P<rom>(?:X{1,3}(?:IX|IV|V?I{0,3})?|IX|IV|VI{0,3}|I{1,3}))(?:[.:]|\s+[-–—])?\s+[A-ZÀ-Ỹ]"
)
_EXPLICIT_CHAPTER_OR_PART_RE = re.compile(
    rf"^(?:chapter|ch\.|chương|chuong|part|phần|phan|unit|module)\s+(?:\d+|[ivxlcdm]+|{_WORD_NUM_PAT})\b",
    re.IGNORECASE,
)
_BARE_NUMBERED_CH1_RE = re.compile(r"^1(?:[.:]\s*|\s+)\S")
_BODY_START_STOP_RE = re.compile(
    rf"^(?:chapter|ch\.|chương|chuong|part|phần|phan|unit|module)\s+(?:\d+|[ivxlcdm]+|{_WORD_NUM_PAT})\b|"
    r"^\d+(?:\.|:)?\s+[A-ZÀ-Ỹ]|^introduction\s*$",
    re.IGNORECASE,
)
_CHAPTER_HEADING_RE = re.compile(
    rf"^(?:chapter|ch\.|chương|chuong|part|phần|phan|unit|module|lesson|bài|bai)\s+"
    rf"(?:\d+|[ivxlcdm]+|{_WORD_NUM_PAT})(?:\b|[:.\-\s])|"
    r"^(?:appendix|annex(?:es)?|phụ\s+lục|phu\s+luc)(?:\s+[a-z0-9]+)?(?:\b|[:.\-\s])|"
    r"^(?:preface|foreword|introduction|epilogue|references|bibliography|index|glossary|"
    r"lời\s+nói\s+đầu|lời\s+mở\s+đầu|tài\s+liệu\s+tham\s+khảo|chỉ\s+mục)\s*$",
    re.IGNORECASE,
)
_BACK_MATTER_RE = re.compile(
    r"^(?:appendi(?:x|ces|xes)|statistical\s+appendi(?:x|ces|xes)|(?:general\s+|statistical\s+|technical\s+)?annex(?:es)?|back\s+matter|"
    r"(?:list\s+of\s+|statistical\s+)?references|bibliography|selected\s+bibliography|works\s+cited|"
    r"index|symbol\s+index|glossary|acronyms|abbreviations|"
    r"(?:end)?notes|further\s+reading|suggested\s+reading|(?:exercise\s+)?solutions|answers|answer\s+key|"
    r"(?:statistical|aid|distribution)\s+tables|dissenting\s+statements?|"
    r"colophon|back\s*cover|"
    r"(?:photo|image|figure|illustration)\s+credits|versioning\s+history|links\s+for\s+print(?:\s+edition)?|"
    r"phụ\s+lục|tài\s+liệu\s+tham\s+khảo|chỉ\s+mục|thuật\s+ngữ)\b|"
    r"^\d+[.:]?\s+(?:references|bibliography|glossary|index)\s*$",
    re.IGNORECASE,
)
_BARE_APPENDIX_TITLE_RE = re.compile(r"^appendi(?:x|ces|xes)\s*$", re.IGNORECASE)
_BARE_WRAPPER_BACK_RE = re.compile(r"^(?:appendi(?:x|ces|xes)|annex(?:es)?|back\s+matter)\s*$", re.IGNORECASE)
_BACK_WRAPPER_UNWRAP_RE = re.compile(
    r"^(?:appendi(?:x|ces|xes)|annex(?:es)?|back\s+matter|dissenting\s+statements?)\s*$",
    re.IGNORECASE,
)
_EXPLICIT_APPENDIX_CHILD_RE = re.compile(
    r"^(?:(?i:appendix|annex)\s+[A-Za-z0-9]+|[A-Z][.:]\s+\S|[IVXLCDM]+[.:]\s+\S)"
)
_BACK_MATTER_INDEX_SUFFIX_RE = re.compile(r"^[A-Za-zÀ-Ỹ].*\bindex(?:es)?$", re.IGNORECASE)
_BACK_MATTER_LIST_RE = re.compile(
    r"^list\s+of\s+(?:figures|tables|exercises|problems|illustrations|symbols|notations|algorithms|listings|abbreviations|acronyms)\b",
    re.IGNORECASE,
)
_BACK_MATTER_ABOUT_AUTHOR_RE = re.compile(r"^about\s+(?:the\s+)?authors?\b", re.IGNORECASE)
_BACK_MATTER_TRAILING_ACK_RE = re.compile(r"^acknowledg(?:e)?ments?\b", re.IGNORECASE)
_BACK_MATTER_TRAILING_CONTRIBUTORS_RE = re.compile(
    r"^(?:contributors?|collaborators?|exhibition\s+credits)\b",
    re.IGNORECASE,
)
_MID_BOOK_CAUTION_BACK_RE = re.compile(
    r"^(?:glossary|abbreviations|acronyms|notes|index)\b",
    re.IGNORECASE,
)
_LETTERED_APPENDIX_RE = re.compile(r"^([A-Z])(?:\.|:)?\s+\S")
_CHAPTER_END_SECTION_RE = re.compile(
    r"^(?:exercises?|problems?|problem\s+sets?|review\s+questions?|study\s+questions?|"
    r"discussion\s+questions?|key\s+terms?|chapter\s+summary|summary|conclusions?|"
    r"further\s+reading|suggested\s+reading|bibliographical\s+(?:remarks?|notes?)|"
    r"historical\s+notes?|notes\s+and\s+references?|references?\s+and\s+notes?)\s*$",
    re.IGNORECASE,
)
_FRONT_MATTER_RE = re.compile(
    r"^(?:cover|front\s*cover|title\s+page|half[\s-]+title|copyright|license|dedications?|contributors?|collaborators?|epigraph|"
    r"contents|table\s+of\s+contents|brief\s+contents|summary\s+of\s+contents|series\s+page|"
    r"list\s+of\s+(?:figures|tables|contributors|abbreviations|acronyms|symbols|boxes|maps|plates|charts|illustrations|cases)|"
    r"(?:photo|image|figure|illustration)\s+credits|"
    r"abstract|keywords|errata|executive\s+summary|short\s+summary|key\s+findings|overview\s+of\s+methodology|"
    r"revision\s+history|change\s+log|reader['’]s\s+guide|note\s+on\s+the\s+text|"
    r"(?:(?:translators?|authors?|editors?)['’]?\s+)?preface|foreword|acknowledg(?:e)?ments?|"
    r"about\s+(?:the|this)\s+(?:[\w'’\-]+\s+){0,4}(?:author|book|manual|report|project|edition|handbook|guide)|"
    r"how\s+to\s+use|(?:summary\s+of\s+|standard\s+)?notations?|abbreviations(?:\s+and\s+glossary)?|"
    r"commissioners?(?:\s+votes|\s+staff\s+list)?|"
    r"bìa|mục\s+lục|lời\s+nói\s+đầu|lời\s+tựa|lời\s+cảm\s+ơn)\b|"
    r"^distribution\s*$|"
    r"(?>^.*?creative\s+commons).*?\bpreface\s*$",
    re.IGNORECASE,
)
_STRICT_ROMAN_PAGE_ONLY_RE = re.compile(rf"^{_STRICT_ROMAN_PAGE_PAT}$", re.IGNORECASE)
_UTF16BE_HEX_PREFIX_RE = re.compile(r"<FEFF([0-9A-Fa-f]*)>", re.IGNORECASE)
_TOC_SELF_ENTRY_RE = re.compile(
    r"^(?:table\s+of\s+contents?|brief\s+contents?|detailed\s+contents?|contents|mục\s+lục)\s*$",
    re.IGNORECASE,
)
_TRAILING_BACK_MATTER_RESCUE_RE = re.compile(
    r"^(?:bibliography|works\s+cited|references|index|(?:author|subject|name|general)\s+index)$",
    re.IGNORECASE,
)
_TRAILING_REFS_RESCUE_RE = re.compile(
    r"^(?:bibliography|works\s+cited|references)$",
    re.IGNORECASE,
)
_STANDALONE_PAGE_NUM_RE = re.compile(
    r"^(?:page\s+|trang\s+|p\.?\s*)?[—–\-\|•·\[\(]*+\s*+(\d{1,4})\s*+[—–\-\|•·\]\)]*+$",
    re.IGNORECASE,
)
_STANDALONE_ROMAN_PAGE_RE = re.compile(
    rf"^(?:page\s+|trang\s+|p\.?\s*)?[—–\-\|•·\[\(]*+\s*+({_STRICT_ROMAN_PAGE_PAT})\s*+[—–\-\|•·\]\)]*+$",
    re.IGNORECASE,
)
_EDGE_LOWER_ROMAN_PAGE_RE = re.compile(
    rf"(?:^|(?<!\s)\s{{2,}}+|\|\s*+|[—–]\s*+)({_STRICT_ROMAN_PAGE_PAT})\s*+$|"
    rf"^\s*+({_STRICT_ROMAN_PAGE_PAT})(?:\s{{2,}}+|\s*+\||\s*+[—–])"
)
_EDGE_PAGE_NUM_RE = re.compile(
    r"(?:^|(?<!\s)\s{2,}+|\|\s*+|[—–]\s*+)(\d{1,4})\s*+$|^\s*+(\d{1,4})(?:\s{2,}+|\s*+\||\s*+[—–])"
)
_LETTERSPACED_EDGE_NUM_RE = re.compile(
    r"(?:^|(?<!\s)\s{2,}+|\|\s*+)(\d(?: \d){1,3})\s*+$|^\s*+(\d(?: \d){1,3})(?:\s{2,}+|\s*+\|)"
)
_PUA_DIGIT_TRANS = str.maketrans(
    {
        **{0xF643 + i: str(i) for i in range(10)},  # Adobe Minion/Garamond/Caslon Pro oldstyle PUA digits
        **{0xF730 + i: str(i) for i in range(10)},  # Adobe Corporate Use standard oldstyle PUA digits
    }
)
_PUA_SYMBOL_RE = re.compile(r"[\ue000-\uf8ff]")
_LEADING_BULLET_RE = re.compile(r"^[•●▪▫▸‣◆◇○■□\-\s]+")
_NON_ALNUM_RE = re.compile(r"[^\w\s]+", re.UNICODE)
_CTRL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")
_WHITESPACE_RE = re.compile(r"\s+")
_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "from", "into", "that", "this", "of", "in", "on", "to", "a", "an",
        "by", "at", "as", "or", "is", "are", "be", "via", "using",
        "và", "của", "các", "những", "trong", "về", "cho", "với", "từ", "đến", "một",
    }
)
_HEADING_STRUCT_STOPWORDS = frozenset(
    {
        "chapter", "ch", "part", "section", "sec", "appendix", "annex",
        "unit", "module", "lesson", "book", "volume", "vol",
    }
)


# ------------------------------------------------------------------------------


def _normalize_pua_digits(text: str) -> str:
    """Convert Adobe Expert/Pro PUA oldstyle digits (U+F643..F64C, U+F730..F739) to ASCII '0'..'9'."""
    if not text:
        return ""
    return text.translate(_PUA_DIGIT_TRANS)


def _clean_bookmark_title(raw: Any, *, max_chars: int = 0) -> str:
    """Strip control/NUL bytes and invisible Unicode `Cf` chars (Zero-Width, Bidi, Tag), normalize PUA digits & whitespace."""
    s = _normalize_pua_digits(_CTRL_CHARS_RE.sub(" ", str(raw or "")))
    # Strip invisible Unicode Format characters (Cf): Zero-Width (U+200B..U+200F, U+FEFF),
    # Bidi overrides (U+202A..U+202E, U+2066..U+2069), soft hyphen (U+00AD), and Unicode Tag block (U+E0000..U+E007F).
    if any(ord(ch) >= 0xAD for ch in s):
        s = "".join(ch for ch in s if unicodedata.category(ch) != "Cf")
    s = _WHITESPACE_RE.sub(" ", s).strip()
    if max_chars > 0 and len(s) > max_chars:
        s = s[:max_chars].rstrip()
    return s


def _decode_page_label(raw: Any) -> str:
    """Normalize native PDF PageLabels, decoding raw UTF-16BE hex prefixes like `<FEFF>1` or `<FEFF0031002D>1`."""
    s = str(raw or "")
    if "<FEFF" in s or "<feff" in s:

        def _repl(m: re.Match[str]) -> str:
            hex_body = m.group(1)
            if not hex_body or len(hex_body) % 4 != 0:
                return ""
            try:
                return bytes.fromhex(hex_body).decode("utf-16-be", errors="ignore")
            except ValueError:
                return ""

        s = _UTF16BE_HEX_PREFIX_RE.sub(_repl, s)
    return _clean_bookmark_title(s)


def _entry_full_title(entry: dict[str, Any]) -> str:
    """Combine `label` and `title` without duplicating a prefix already present in `title`."""
    title = str(entry.get("title") or "").strip()
    label = str(entry.get("label") or "").strip()
    if not label:
        return title
    if not title:
        return label
    t_low = title.lower()
    l_low = label.lower().rstrip(".: ")
    if l_low and t_low.startswith(l_low) and (len(t_low) == len(l_low) or not t_low[len(l_low)].isalnum()):
        return title
    return f"{label} {title}"


def _is_roman_numeral_page(val: Any) -> bool:
    """Return True when `val` is a strict Roman numeral page label (e.g. 'iv', 'xii', 'xxviii')."""
    if val is None or isinstance(val, int):
        return False
    s = _normalize_pua_digits(str(val)).strip()
    return bool(s and _STRICT_ROMAN_PAGE_ONLY_RE.match(s))


_TEXT_DICT_NO_IMAGES_FLAGS: int | None = None


def _page_get_text_dict(page: Any) -> dict[str, Any]:
    """Call `page.get_text('dict')` without extracting raw image bytes (3-5x faster on illustrated PDFs)."""
    global _TEXT_DICT_NO_IMAGES_FLAGS
    if _TEXT_DICT_NO_IMAGES_FLAGS is None:
        try:
            import pymupdf

            _TEXT_DICT_NO_IMAGES_FLAGS = int(pymupdf.TEXTFLAGS_DICT) & ~int(pymupdf.TEXT_PRESERVE_IMAGES)
        except Exception:
            _TEXT_DICT_NO_IMAGES_FLAGS = 0
    if _TEXT_DICT_NO_IMAGES_FLAGS:
        try:
            return page.get_text("dict", flags=_TEXT_DICT_NO_IMAGES_FLAGS)
        except TypeError:
            pass
    return page.get_text("dict")


def _normalize_text(text: str, *, strip_accents: bool = False) -> str:
    s = unicodedata.normalize("NFKC", text or "")
    s = s.replace("\u00ad", "")  # soft hyphen
    s = s.replace("đ", "d").replace("Đ", "D") if strip_accents else s
    if strip_accents:
        s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    s = _NON_ALNUM_RE.sub(" ", s.lower())
    return _WHITESPACE_RE.sub(" ", s).strip()


def _slugify_segment(text: str, max_len: int = 48) -> str:
    """Create a clean, portable ASCII-friendly filename slug from a chapter title."""
    s = unicodedata.normalize("NFKC", text or "").strip()
    s = s.replace("đ", "d").replace("Đ", "D")
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").lower()
    if len(s) > max_len:
        s = s[:max_len].rstrip("_")
    return s or "section"


def _parse_printed_page(val: Any) -> tuple[int | None, str]:
    """Return `(int_page_or_None, normalized_label_str)`."""
    if val is None:
        return None, ""
    if isinstance(val, int) and val >= 1:
        return val, str(val)
    s = _normalize_pua_digits(str(val)).strip()
    if s.isdigit():
        n = int(s)
        return (n if n >= 1 else None), s
    return None, s.lower()


def _roman_to_int(tok: str, *, max_val: int = 39) -> int | None:
    """Convert strict Roman numeral (I..C) to integer within `1..max_val`, else None."""
    if not tok:
        return None
    s = tok.strip().upper()
    if not s or not _STRICT_ROMAN_PAGE_ONLY_RE.match(s):
        return None
    vals = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}
    total = 0
    prev = 0
    for ch in reversed(s):
        v = vals.get(ch)
        if v is None:
            return None
        if v < prev:
            total -= v
        else:
            total += v
            prev = v
    return total if 1 <= total <= max_val else None


def _parse_bare_roman_part(title: str) -> int | None:
    """Parse LaTeX-style bare uppercase Roman Part titles like `I Fundamentals`, `II. Methods`."""
    t = (title or "").strip()
    if not t or _PART_LABEL_RE.match(t):
        return None
    m = _BARE_ROMAN_PART_RE.match(t)
    if not m:
        return None
    return _roman_to_int(m.group("rom"))


def _entry_numeric_page(entry: dict[str, Any]) -> int | None:
    if "pdf_page" in entry and entry["pdf_page"] is not None:
        try:
            v = int(entry["pdf_page"])
            return v if v >= 1 else None
        except (TypeError, ValueError):
            return None
    return _parse_printed_page(entry.get("printed_page"))[0]


def _avg_entry_page_gap(entries: list[dict[str, Any]]) -> float | None:
    pages = [p for p in (_entry_numeric_page(e) for e in entries) if p is not None]
    gaps = [p2 - p1 for p1, p2 in zip(pages, pages[1:]) if p2 >= p1]
    if len(gaps) < 2:
        return None
    return sum(gaps) / float(len(gaps))


def _page_rotation_matrix(page: Any) -> tuple[float, float, float, float, float, float] | None:
    """Return affine `(a, b, c, d, e, f)` mapping `get_text('dict')` cropbox coords to rotated `page.rect` coords."""
    rot = int(getattr(page, "rotation", 0) or 0) % 360
    if not rot:
        return None
    mat = getattr(page, "rotation_matrix", None)
    if mat is None:
        return None
    return (float(mat.a), float(mat.b), float(mat.c), float(mat.d), float(mat.e), float(mat.f))


def _display_bbox(
    bbox: Any,
    rot_mat: tuple[float, float, float, float, float, float] | None,
) -> tuple[float, float, float, float]:
    """Convert raw `get_text('dict')` bbox into rotated visual display coordinates matching `page.rect`."""
    x0, y0, x1, y1 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
    if rot_mat is None:
        return x0, y0, x1, y1
    a, b, c, d, e, f = rot_mat
    px0 = a * x0 + c * y0 + e
    py0 = b * x0 + d * y0 + f
    px1 = a * x1 + c * y1 + e
    py1 = b * x1 + d * y1 + f
    return (
        px0 if px0 <= px1 else px1,
        py0 if py0 <= py1 else py1,
        px1 if px0 <= px1 else px0,
        py1 if py0 <= py1 else py0,
    )
