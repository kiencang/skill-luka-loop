"""HTML Auto-QA: single-pass DOM & security scanner (scripts, tags, URIs, CSS, images, tables, anchors)."""

from __future__ import annotations

import re
from html.parser import HTMLParser

from layout_typography import find_typography_issues
from mathjax_guard import MATHJAX_LINK_GUARD_BODY
from reader_shell import normalize_script_body

_DATA_IMG_RX = re.compile(r"^data:image/(?:png|jpeg|jpg|webp|gif);base64,", re.IGNORECASE)
_EXTERNAL_URL_RX = re.compile(r"^(?:https?:)?//", re.IGNORECASE)
# MathJax is pinned to one exact release: a published npm version can never be republished with other content, while
# a range such as `mathjax@3` follows whatever 3.x is released next, into every translation already delivered (the
# CSP trusts the MathJax directory). 3.2.2 is the last 3.x release; si_layout.md gives the jsDelivr address.
MATHJAX_VERSION = "3.2.2"
MATHJAX_SRC = f"https://cdn.jsdelivr.net/npm/mathjax@{MATHJAX_VERSION}/es5/tex-mml-chtml.js"
_ALLOWED_MATHJAX_SRC_RX = re.compile(
    r"^https://(?:"
    rf"cdn\.jsdelivr\.net/npm/mathjax@{re.escape(MATHJAX_VERSION)}/es5/[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\.js"
    rf"|cdnjs\.cloudflare\.com/ajax/libs/mathjax/{re.escape(MATHJAX_VERSION)}/es5/[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\.js"
    r")$",
    re.IGNORECASE,
)
_ALLOWED_CSS_REMOTE_RX = re.compile(
    r"^https://fonts\.(?:googleapis|gstatic)\.com(?:/|$)",
    re.IGNORECASE,
)
_FORBIDDEN_HTML_TAGS = frozenset(
    {
        "iframe",
        "object",
        "embed",
        "applet",
        "base",
        "form",
        "frame",
        "frameset",
        "portal",
        "fencedframe",
        "foreignobject",
        "animate",
        "animatemotion",
        "animatetransform",
        "set",
        "handler",
        "template",
        "noscript",
    }
)
_FORBIDDEN_META_HTTP_EQUIV = frozenset({"refresh", "set-cookie"})
# Browsers end a comment at `<!-->`, `<!--->` (empty comment) and at `--!>`, while Python's HTMLParser
# keeps reading until the next `-->`. Tags placed after these forms (e.g. <meta http-equiv="refresh">)
# would be live in the browser yet hidden from this scanner, so the forms are rejected outright.
_MALFORMED_COMMENT_RX = re.compile(r"<!---?>|--!>")
# Outside <svg>/<math>, browsers read any `<!` that is neither `<!--` nor `<!DOCTYPE` (e.g. `<![CDATA[`, `<![if`,
# `<!x`) as a bogus comment ending at the first `>`, while HTMLParser keeps a marked section open until `]]>`/`]>`:
# tags in between would be live in the browser yet hidden from this scanner. `<code>`/`<pre>` do not make markup
# inert, so these forms are rejected everywhere; text that shows them is written escaped (`&lt;![CDATA[`).
_BOGUS_DECLARATION_RX = re.compile(r"<!(?!--|doctype)[^>\n]{0,16}", re.IGNORECASE)
# Intermediate markers the translation workflow writes into `work/translated.md` / `work/draft.html` and must
# convert or remove before packaging: page wrappers `<!-- p:N -->`/`<!-- /p:N -->`, the cross-page sentence marker
# `<!-- cont -->`, the batch-append marker `<!-- LUKA-CONTINUE -->`, and the bracket tags of the layout mode.
_MARKER_COMMENT_BODY = r"\s*(?:cont|/?p:\s*\d+|(?:MAX-)?LUKA-CONTINUE)\s*"
_LEFTOVER_MARKER_COMMENT_RX = re.compile(rf"^{_MARKER_COMMENT_BODY}$", re.IGNORECASE)
_LEFTOVER_MARKER_TEXT_RX = re.compile(
    rf"(?i:<!--{_MARKER_COMMENT_BODY}-->)"
    r"|\[/?(?:HEADER|FOOTER|FIG-LABELS|DIAGRAM-A|CALLOUT|FN|FIG)\]"
    r"|\[(?:FIG|TBL-IMG):[^\]\n]{0,200}\]"
)
# Inside <svg>/<math> (foreign content) browsers parse <style>/<script>/<textarea>/... bodies as markup, while
# Python's HTMLParser treats them as raw text. Hidden tags there (e.g. <img onerror>, <script href>) would
# reach the browser unseen, so these elements are rejected outright inside foreign content.
_FOREIGN_CONTENT_ROOTS = ("svg", "math")
_FOREIGN_RAW_TEXT_TAGS = frozenset(
    {"script", "style", "textarea", "title", "xmp", "iframe", "noembed", "noframes", "noscript", "plaintext"}
)
_EVENT_HANDLER_ATTR_RX = re.compile(r"^on[a-z]+$", re.IGNORECASE)
_URI_ATTRS = frozenset({"href", "src", "xlink:href", "action", "formaction", "poster", "data", "background"})
_SVG_URL_ATTRS = frozenset(
    {
        "fill",
        "stroke",
        "filter",
        "clip-path",
        "mask",
        "marker",
        "marker-start",
        "marker-mid",
        "marker-end",
        "cursor",
    }
)
_SVG_EXTERNAL_HREF_TAGS = frozenset({"image", "use", "feimage"})
_MEDIA_SRC_TAGS = frozenset({"audio", "video", "source", "track"})
_ALLOWED_LINK_RELS = frozenset({"stylesheet", "preconnect", "font"})
_STRIP_CTRL_WS_RX = re.compile(r"[\x00-\x20\x7f]+")
_URI_SCHEME_RX = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_SAFE_LINK_SCHEME_RX = re.compile(r"^(?:https?://|mailto:)", re.IGNORECASE)
_DANGEROUS_URI_SCHEME_RX = re.compile(r"^(?:javascript|vbscript|file):", re.IGNORECASE)
_CSS_COMMENT_RX = re.compile(r"/\*.*?\*/", re.DOTALL)
_CSS_ESCAPE_RX = re.compile(r"\\([0-9a-fA-F]{1,6})\s?|\\(.)")
_CSS_URL_RX = re.compile(
    r"""(?i)\burl\s*\(\s*(?:"([^"]*)"|'([^']*)'|([^)\s"']+))\s*\)"""
    r"""|@import\s+(?:url\s*\(\s*)?(?:"([^"]*)"|'([^']*)'|([^;\s"']+))"""
)
_CSS_IMAGE_SET_RX = re.compile(r"""(?is)(?:-webkit-)?image-set\s*\(([^)]*)\)""")
_CSS_QUOTED_STR_RX = re.compile(r"""(?:"([^"]*)"|'([^']*)')""")
_MATHJAX_GUARD_NORM = normalize_script_body(MATHJAX_LINK_GUARD_BODY)
_LATEX_ACTIVE_CMD_RX = re.compile(r"\\(href|url|style)(?![A-Za-z])")
# Macro definitions are rejected outright: aliases, parameters (`#1`), defaults and delimited templates let a definition
# hand `\href`/`\url`/`\style` a target the scanner cannot see without re-implementing MathJax's TeX parser. A PDF
# carries no macros, so a translation writes its formulas in full and never needs one.
_LATEX_MACRO_DEF_RX = re.compile(
    r"\\(?:[egx]?def|newcommand|renewcommand|providecommand|DeclareRobustCommand|(?:re)?newenvironment"
    r"|(?:future)?let|DeclarePairedDelimiter(?:X|XPP)?)(?![A-Za-z])"
)
# MathJax-only commands that write raw attributes or load code: `\mmlToken` sets `href`/`style` on a MathML node,
# `\bbox[...]` passes raw CSS into `style`, and `\require` loads further packages (with their own definers).
# Standard LaTeX never needs them (`\boxed{...}` frames a formula).
_LATEX_BANNED_CMD_RX = re.compile(r"\\(?:mmlToken|bbox|require)(?![A-Za-z])")
_LATEX_CONTROL_WORD_RX = re.compile(r"\\[A-Za-z]")
_LATEX_SAFE_URL_ESCAPES_RX = re.compile(r"\\([#%&~_])")
_HTML_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
_RAW_DOM_EXCLUDED_TAGS = frozenset({"script", "style", "textarea"})
_LATEX_IGNORED_TAGS = frozenset({"script", "style", "pre", "code", "textarea"})
_P_AUTO_CLOSE_TRIGGERS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "details",
        "dialog",
        "dd",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hgroup",
        "hr",
        "li",
        "main",
        "menu",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "ul",
    }
)
_P_SCOPE_BOUNDARIES = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "body",
        "details",
        "dialog",
        "div",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "header",
        "html",
        "li",
        "main",
        "nav",
        "section",
        "table",
        "td",
        "th",
    }
)


def _decode_css_escapes(text: str) -> str:
    """Decode CSS backslash escapes (e.g. `\\68 ttps://`) before URL scheme inspection."""

    def _repl(m: re.Match[str]) -> str:
        hex_part = m.group(1)
        if hex_part is not None:
            try:
                cp = int(hex_part, 16)
                if 0 < cp <= 0x10FFFF:
                    return chr(cp)
            except ValueError:
                pass
            return ""
        return m.group(2) or ""

    return _CSS_ESCAPE_RX.sub(_repl, text)


def _normalize_uri(raw_uri: str) -> str:
    """Normalize an HTML URI attribute the way browsers read it before scheme/prefix checks.

    Browsers drop ASCII whitespace/control characters and, for http(s)/file URLs, read `\\` as `/`: `/\\host/share`
    and `\\/host/share` are network-path references (`//host/share`, an SMB share on Windows when the page is opened
    from file://), so prefix checks must see them with forward slashes.
    """
    return _STRIP_CTRL_WS_RX.sub("", raw_uri).replace("\\", "/")


def _is_allowed_css_url(raw_url: str, *, allow_remote_fonts: bool = True) -> bool:
    """Allowlist-only CSS URL filter: permits empty, #fragment, Base64 raster images, and (when enabled) Google Fonts."""
    cleaned = _STRIP_CTRL_WS_RX.sub("", raw_url)
    if not cleaned or cleaned.startswith("#"):
        return True
    if _DATA_IMG_RX.match(cleaned):
        return True
    if allow_remote_fonts and _ALLOWED_CSS_REMOTE_RX.match(cleaned):
        return True
    return False


def _skip_tex_ws_and_comments(text: str, pos: int) -> int:
    """Advance `pos` past whitespace and unescaped TeX `% ...\\n` comments.

    U+FEFF counts as whitespace: MathJax skips JavaScript `\\s`, which includes it, while `str.isspace()` does not.
    """
    n = len(text)
    i = pos
    while i < n:
        if text[i].isspace() or text[i] == "﻿":
            i += 1
        elif text[i] == "%":
            nl = text.find("\n", i)
            i = n if nl < 0 else nl + 1
        else:
            break
    return i


def _extract_tex_braced_arg(text: str, pos: int, *, tex_comments: bool = True) -> tuple[str, int] | None:
    """Read a balanced `{...}` TeX argument at `pos` (after whitespace/comments), or None if absent/unclosed.

    With `tex_comments=False`, `%` inside the braces is a literal character, which is how MathJax reads the
    arguments of `\\href`, `\\url` and `\\style` (percent-encoded URLs such as `a%20b`).
    """
    n = len(text)
    i = _skip_tex_ws_and_comments(text, pos)
    if i >= n or text[i] != "{":
        return None
    depth = 1
    i += 1
    buf: list[str] = []
    while i < n and depth > 0:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            buf.append(ch)
            buf.append(text[i + 1])
            i += 2
            continue
        if ch == "%" and tex_comments:
            nl = text.find("\n", i)
            i = n if nl < 0 else nl + 1
            continue
        if ch == "{":
            depth += 1
            buf.append(ch)
        elif ch == "}":
            depth -= 1
            if depth > 0:
                buf.append(ch)
        else:
            buf.append(ch)
        i += 1
    if depth != 0:
        return None
    return "".join(buf), i


def _format_sample_items(items: list[str], limit: int = 5) -> str:
    shown = ", ".join(items[:limit])
    if len(items) > limit:
        shown += f" (+{len(items) - limit} more)"
    return shown


class _QADOMScanner(HTMLParser):
    """Single-pass DOM & security scanner tracking tag nesting while ignoring HTML comments and raw blocks."""

    def __init__(
        self,
        *,
        allowed_inline_scripts: frozenset[str] = frozenset(),
        allow_external_images: bool = False,
    ) -> None:
        super().__init__(convert_charrefs=True)
        self._allowed_inline_scripts = allowed_inline_scripts
        self._allow_external_images = allow_external_images
        self._open_stack: list[tuple[str, bool, str]] = []
        self._prose_buf: list[str] = []
        # Every prose text node in document order, rescanned as one string at close(): browsers and MathJax join
        # text across <wbr>, <br>, HTML comments and ignored stray tags (e.g. `\hr<wbr>ef{...}` or an unmatched
        # `</span>`), which this per-node scanner would otherwise see as separate pieces.
        self._all_prose: list[str] = []
        self._active_script: dict[str, object] | None = None
        self._style_buf: list[str] = []
        self.has_head_open = False
        self.has_head_close = False
        self.has_body_open = False
        self.has_body_close = False
        self.b64_count = 0
        self.unembedded_imgs = 0
        self.unembedded_img_srcs: list[str] = []
        self._seen_unembedded_imgs: set[str] = set()
        self.external_img_srcs: list[str] = []
        self._seen_ext_imgs: set[str] = set()
        self.missing_alt_imgs = 0
        self.table_count = 0
        self.wrapped_table_count = 0
        self.has_latex = False
        self.has_mathjax_in_head = False
        self.mathjax_srcs: list[str] = []
        # The MathJax link guard (mathjax_guard.py) only works when it runs before MathJax loads.
        self._mathjax_guard_seen = False
        self.mathjax_without_guard = False
        # Open <svg>/<math> counted by explicit start/end tags only (not the implied-close stack), so the
        # scanner never believes foreign content ended while the browser still considers it open.
        self._foreign_depth: dict[str, int] = {name: 0 for name in _FOREIGN_CONTENT_ROOTS}
        self.allowed_inline_script_raw_bodies: list[str] = []
        self.seen_ids: set[str] = set()
        self.anchor_refs: list[str] = []
        self.disallowed_scripts: list[str] = []
        self._seen_scripts: set[str] = set()
        self.disallowed_tags: list[str] = []
        self._seen_tags: set[str] = set()
        self.disallowed_event_handlers: list[str] = []
        self._seen_handlers: set[str] = set()
        self.dangerous_uris: list[str] = []
        self._seen_uris: set[str] = set()
        self.latex_macro_defs: list[str] = []
        self._seen_macro_defs: set[str] = set()
        self.latex_banned_cmds: list[str] = []
        self._seen_banned_cmds: set[str] = set()
        self.disallowed_external_resources: list[str] = []
        self._seen_ext_res: set[str] = set()
        self.leftover_markers: list[str] = []
        self._seen_leftover_markers: set[str] = set()

    @staticmethod
    def _add_issue(bucket: list[str], seen: set[str], value: str) -> None:
        if value not in seen:
            seen.add(value)
            bucket.append(value)

    def _in_tags(self, tag_set: frozenset[str]) -> bool:
        return any(t in tag_set for t, _, _ in self._open_stack)

    def _current_raw_tag(self) -> str | None:
        for t, _, _ in reversed(self._open_stack):
            if t in _RAW_DOM_EXCLUDED_TAGS:
                return t
        return None

    def _flush_prose(self) -> None:
        if not self._prose_buf:
            return
        chunk = "".join(self._prose_buf)
        self._prose_buf.clear()
        self._all_prose.append(chunk)
        if not self.has_latex and (r"\(" in chunk or r"\[" in chunk):
            self.has_latex = True
        self._scan_latex_text(chunk)

    def _scan_latex_text(self, chunk: str) -> None:
        if "\\" not in chunk:
            return
        for dm in _LATEX_MACRO_DEF_RX.finditer(chunk):
            self._add_issue(self.latex_macro_defs, self._seen_macro_defs, dm.group(0))
        for bm in _LATEX_BANNED_CMD_RX.finditer(chunk):
            self._add_issue(self.latex_banned_cmds, self._seen_banned_cmds, bm.group(0))
        if _LATEX_ACTIVE_CMD_RX.search(chunk):
            self._scan_latex_active_commands(chunk)

    def _scan_latex_active_commands(self, chunk: str) -> None:
        """Validate `\\href`, `\\url`, and `\\style` arguments with balanced braces (macro definitions are rejected)."""
        for m in _LATEX_ACTIVE_CMD_RX.finditer(chunk):
            cmd = m.group(1).lower()
            parsed = _extract_tex_braced_arg(chunk, m.end(), tex_comments=False)
            if parsed is None:
                if cmd == "style":
                    self._add_issue(
                        self.disallowed_external_resources,
                        self._seen_ext_res,
                        "LaTeX \\style (missing or unbraced argument)",
                    )
                else:
                    self._add_issue(
                        self.dangerous_uris,
                        self._seen_uris,
                        f"LaTeX \\{cmd} (missing or unbraced argument)",
                    )
                continue

            arg, _ = parsed
            if cmd in ("href", "url"):
                unescaped = _LATEX_SAFE_URL_ESCAPES_RX.sub(r"\1", arg)
                raw_target = _STRIP_CTRL_WS_RX.sub("", unescaped)
                if (
                    not raw_target
                    or "\\" in raw_target
                    or not (raw_target.startswith("#") or _SAFE_LINK_SCHEME_RX.match(raw_target))
                ):
                    shown = _STRIP_CTRL_WS_RX.sub("", arg)[:60]
                    self._add_issue(
                        self.dangerous_uris,
                        self._seen_uris,
                        f"LaTeX \\{cmd}{{{shown}}}",
                    )
            else:
                if _LATEX_CONTROL_WORD_RX.search(arg):
                    self._add_issue(
                        self.disallowed_external_resources,
                        self._seen_ext_res,
                        f"LaTeX \\style{{{arg.strip()[:60]}}}",
                    )
                if arg:
                    self._scan_css_text(arg, source="LaTeX \\style")
                    if "expression(" in _STRIP_CTRL_WS_RX.sub("", arg).lower():
                        self._add_issue(
                            self.disallowed_external_resources,
                            self._seen_ext_res,
                            "LaTeX \\style expression(...)",
                        )

    def _close_implicit_p(self) -> None:
        for idx in range(len(self._open_stack) - 1, -1, -1):
            t, _, _ = self._open_stack[idx]
            if t == "p":
                del self._open_stack[idx:]
                return
            if t in _P_SCOPE_BOUNDARIES:
                return

    def _pop_open_tag(self, target_tag: str) -> None:
        for idx in range(len(self._open_stack) - 1, -1, -1):
            if self._open_stack[idx][0] == target_tag:
                del self._open_stack[idx:]
                return

    def _scan_css_text(self, css_text: str, source: str, *, allow_remote_fonts: bool = True) -> None:
        stripped = _decode_css_escapes(_CSS_COMMENT_RX.sub("", css_text))
        for m in _CSS_URL_RX.finditer(stripped):
            raw_url = next((g for g in m.groups() if g is not None), "")
            if raw_url and not _is_allowed_css_url(raw_url, allow_remote_fonts=allow_remote_fonts):
                self._add_issue(
                    self.disallowed_external_resources,
                    self._seen_ext_res,
                    f"{source} url({raw_url.strip()[:100]})",
                )
        for im in _CSS_IMAGE_SET_RX.finditer(stripped):
            body = im.group(1) or ""
            for qm in _CSS_QUOTED_STR_RX.finditer(body):
                cand_url = qm.group(1) if qm.group(1) is not None else (qm.group(2) or "")
                if cand_url and not _is_allowed_css_url(cand_url, allow_remote_fonts=allow_remote_fonts):
                    self._add_issue(
                        self.disallowed_external_resources,
                        self._seen_ext_res,
                        f"{source} image-set({cand_url.strip()[:100]})",
                    )

    def _finalize_style_block(self) -> None:
        if not self._style_buf:
            return
        self._scan_css_text("".join(self._style_buf), source="<style>")
        self._style_buf.clear()

    def _finalize_active_script(self) -> None:
        if self._active_script is None:
            return
        info = self._active_script
        self._active_script = None
        in_head = bool(info["in_head"])
        src_val = info["src"]
        body_chunks = info["body"]
        assert isinstance(body_chunks, list)
        raw_body = "".join(body_chunks)
        body_norm = normalize_script_body(raw_body)

        if src_val is not None:
            cleaned_src = str(src_val).strip()
            if in_head and not body_norm and _ALLOWED_MATHJAX_SRC_RX.match(cleaned_src):
                self.has_mathjax_in_head = True
                if not self._mathjax_guard_seen:
                    self.mathjax_without_guard = True
                if cleaned_src not in self.mathjax_srcs:
                    self.mathjax_srcs.append(cleaned_src)
                return
            desc = f'<script src="{cleaned_src[:100]}">' if cleaned_src else '<script src="">'
            self._add_issue(self.disallowed_scripts, self._seen_scripts, desc)
            return

        if body_norm and body_norm in self._allowed_inline_scripts:
            self.allowed_inline_script_raw_bodies.append(raw_body)
            if in_head and body_norm == _MATHJAX_GUARD_NORM:
                self._mathjax_guard_seen = True
            return

        snippet = (body_norm[:40] + "...") if len(body_norm) > 40 else (body_norm or "<empty>")
        self._add_issue(self.disallowed_scripts, self._seen_scripts, f"<script>{snippet}</script>")

    # --- Start tags -------------------------------------------------------------------------------------------
    # `_process_start_tag` runs the checks below in a fixed order. Several results are ordered lists, so keep the
    # order of the calls (and of the per-attribute checks) when changing anything here.

    def _process_start_tag(self, tag: str, attrs: list[tuple[str, str | None]], self_closing: bool) -> None:
        self._flush_prose()
        t = tag.lower()
        if self._in_tags(_RAW_DOM_EXCLUDED_TAGS):
            return

        self._track_structure_open(t, self_closing)

        if t == "head":
            self.has_head_open = True
        elif t == "body":
            self.has_body_open = True
        elif t == "script":
            self._start_script(attrs, self_closing)
        elif t == "style" and not self_closing:
            self._style_buf.clear()
        elif t == "img":
            self._start_img(attrs)
        elif t == "table":
            self._start_table()

        is_wrapper, elem_id, meta_http_equiv = self._scan_attributes(t, attrs)

        if t == "meta" and meta_http_equiv in _FORBIDDEN_META_HTTP_EQUIV:
            self._add_issue(self.disallowed_tags, self._seen_tags, f'<meta http-equiv="{meta_http_equiv}">')

        if not self_closing and t not in _HTML_VOID_TAGS:
            self._open_stack.append((t, is_wrapper, elem_id))

    def _track_structure_open(self, t: str, self_closing: bool) -> None:
        """Close an implicit <p>, flag forbidden tags and raw-text tags inside SVG/MathML, track foreign depth."""
        if t in _P_AUTO_CLOSE_TRIGGERS:
            self._close_implicit_p()

        if t in _FORBIDDEN_HTML_TAGS:
            self._add_issue(self.disallowed_tags, self._seen_tags, f"<{t}>")

        if t in _FOREIGN_RAW_TEXT_TAGS:
            foreign_root = next((name for name in _FOREIGN_CONTENT_ROOTS if self._foreign_depth[name] > 0), None)
            if foreign_root is not None:
                self._add_issue(
                    self.disallowed_tags,
                    self._seen_tags,
                    f"<{t}> inside <{foreign_root}> (parsed as markup by browsers)",
                )
        if t in self._foreign_depth and not self_closing:
            self._foreign_depth[t] += 1

    def _start_script(self, attrs: list[tuple[str, str | None]], self_closing: bool) -> None:
        """Reject self-closing / duplicate-src scripts; otherwise buffer the script for `_finalize_active_script`."""
        in_head = any(t_name == "head" for t_name, _, _ in self._open_stack)
        script_srcs = ["" if v is None else v for k, v in attrs if (k or "").lower() == "src"]
        if self_closing:
            first_src = script_srcs[0].strip()[:80] if script_srcs else ""
            desc = f'<script src="{first_src}"/>' if script_srcs else "<script/>"
            self._add_issue(self.disallowed_scripts, self._seen_scripts, desc)
        elif len(script_srcs) > 1:
            self._add_issue(self.disallowed_scripts, self._seen_scripts, "<script (duplicate src)>")
            self._active_script = {"in_head": False, "src": script_srcs[0], "body": []}
        else:
            script_src = script_srcs[0] if script_srcs else None
            self._active_script = {"in_head": in_head, "src": script_src, "body": []}

    def _start_img(self, attrs: list[tuple[str, str | None]]) -> None:
        """Count embedded/unembedded/external images and missing alt (dangerous schemes: `_check_img_src_uri`)."""
        has_alt = False
        has_nonempty_src = False
        for k, v in attrs:
            kl = (k or "").lower()
            if kl == "alt":
                has_alt = True
            elif kl == "src" and v is not None:
                src_val = v.strip()
                if not src_val:
                    continue
                has_nonempty_src = True
                norm_uri = _normalize_uri(src_val)
                if _DATA_IMG_RX.match(norm_uri):
                    self.b64_count += 1
                elif (
                    norm_uri.startswith("//")
                    or (_URI_SCHEME_RX.match(norm_uri) and not _EXTERNAL_URL_RX.match(norm_uri))
                ):
                    pass  # Reported by the URI allowlist in `_check_uri_attr`
                elif _EXTERNAL_URL_RX.match(norm_uri):
                    if not self._allow_external_images:
                        self._add_issue(self.external_img_srcs, self._seen_ext_imgs, src_val[:120])
                else:
                    self.unembedded_imgs += 1
                    self._add_issue(self.unembedded_img_srcs, self._seen_unembedded_imgs, src_val[:120])
        if not has_nonempty_src:
            self.unembedded_imgs += 1
            self._add_issue(self.unembedded_img_srcs, self._seen_unembedded_imgs, "<empty src>")
        if not has_alt:
            self.missing_alt_imgs += 1

    def _start_table(self) -> None:
        self.table_count += 1
        if any(is_w for _, is_w, _ in self._open_stack):
            self.wrapped_table_count += 1

    def _scan_attributes(self, t: str, attrs: list[tuple[str, str | None]]) -> tuple[bool, str, str]:
        """Check every attribute of `<t>`; return (is table wrapper, lower-cased id, meta http-equiv)."""
        is_wrapper = False
        elem_id = ""
        meta_http_equiv = ""
        link_rels: set[str] = set()
        for k, v in attrs:
            kl = (k or "").lower()
            if kl == "rel" and t == "link" and v:
                link_rels.update(tok for tok in v.lower().split() if tok)

        for k, v in attrs:
            kl = (k or "").lower()
            val_str = "" if v is None else v
            self._check_active_attr(t, kl, val_str)

            if kl == "id" and val_str:
                id_val = val_str.strip()
                if id_val:
                    elem_id = id_val.lower()
                    self.seen_ids.add(id_val)
            elif kl == "class" and val_str and t != "table":
                if "table-wrapper" in val_str.lower().split():
                    is_wrapper = True
            elif kl == "http-equiv" and t == "meta" and val_str:
                meta_http_equiv = val_str.strip().lower()
            elif kl == "style" and val_str:
                self._scan_css_text(val_str, source=f"<{t} style>")
            elif kl in _SVG_URL_ATTRS and val_str:
                self._scan_css_text(val_str, source=f"<{t} {kl}>", allow_remote_fonts=False)

            if kl in _URI_ATTRS and val_str:
                self._check_uri_attr(t, kl, val_str, link_rels)
                if kl == "href":
                    href_val = val_str.strip()
                    if href_val.startswith("#") and len(href_val) > 1:
                        self.anchor_refs.append(href_val[1:])
        return is_wrapper, elem_id, meta_http_equiv

    def _check_active_attr(self, t: str, kl: str, val_str: str) -> None:
        """Flag event handlers, srcdoc/ping, srcset and MathJax DOM clobbering via id/name."""
        if _EVENT_HANDLER_ATTR_RX.match(kl) or kl in ("srcdoc", "ping"):
            self._add_issue(self.disallowed_event_handlers, self._seen_handlers, f"<{t} {kl}>")
        if kl == "srcset" and val_str.strip():
            self._add_issue(
                self.disallowed_external_resources,
                self._seen_ext_res,
                f'<{t} srcset="{val_str.strip()[:100]}">',
            )
        if kl in ("id", "name") and val_str.strip().lower() == "mathjax":
            self._add_issue(
                self.disallowed_tags,
                self._seen_tags,
                f'<{t} {kl}="MathJax"> (DOM clobbering)',
            )

    def _check_uri_attr(self, t: str, kl: str, val_str: str, link_rels: set[str]) -> None:
        """Strict URI allowlist by element/attribute role."""
        norm_uri = _normalize_uri(val_str)
        if not norm_uri:
            return
        if norm_uri.startswith("//"):
            self._add_issue(self.dangerous_uris, self._seen_uris, f'<{t} {kl}="{norm_uri[:60]}">')
        elif t in ("a", "area") and kl == "href":
            if _URI_SCHEME_RX.match(norm_uri) and not _SAFE_LINK_SCHEME_RX.match(norm_uri):
                self._add_issue(self.dangerous_uris, self._seen_uris, f'<{t} {kl}="{norm_uri[:60]}">')
        elif t == "link" and kl == "href":
            self._check_link_href(norm_uri, val_str, link_rels)
        elif t == "img" and kl == "src":
            self._check_img_src_uri(norm_uri)
        elif t == "script" and kl == "src":
            self._check_script_src_uri(norm_uri)
        else:
            self._check_other_uri(t, kl, norm_uri, val_str)

    def _check_link_href(self, norm_uri: str, val_str: str, link_rels: set[str]) -> None:
        """<link href>: only the allowed remote stylesheets/fonts, with allowed rel values."""
        if _URI_SCHEME_RX.match(norm_uri) and not _ALLOWED_CSS_REMOTE_RX.match(norm_uri):
            if _DANGEROUS_URI_SCHEME_RX.match(norm_uri) or norm_uri.lower().startswith("data:"):
                self._add_issue(self.dangerous_uris, self._seen_uris, f'<link href="{norm_uri[:60]}">')
            else:
                self._add_issue(
                    self.disallowed_external_resources,
                    self._seen_ext_res,
                    f'<link href="{val_str.strip()[:100]}">',
                )
        elif not _ALLOWED_CSS_REMOTE_RX.match(norm_uri) or (link_rels and not (link_rels <= _ALLOWED_LINK_RELS)):
            self._add_issue(
                self.disallowed_external_resources,
                self._seen_ext_res,
                f'<link href="{val_str.strip()[:100]}">',
            )

    def _check_img_src_uri(self, norm_uri: str) -> None:
        """<img src>: any scheme other than data:image or http(s) is dangerous (counting is in `_start_img`)."""
        if _URI_SCHEME_RX.match(norm_uri) and not (_DATA_IMG_RX.match(norm_uri) or _EXTERNAL_URL_RX.match(norm_uri)):
            self._add_issue(self.dangerous_uris, self._seen_uris, f'<img src="{norm_uri[:60]}">')

    def _check_script_src_uri(self, norm_uri: str) -> None:
        """<script src>: a non-http scheme is dangerous (allowlisting happens in `_finalize_active_script`)."""
        if (
            _URI_SCHEME_RX.match(norm_uri)
            and not _ALLOWED_MATHJAX_SRC_RX.match(norm_uri)
            and not _EXTERNAL_URL_RX.match(norm_uri)
        ):
            self._add_issue(self.dangerous_uris, self._seen_uris, f'<script src="{norm_uri[:60]}">')

    def _check_other_uri(self, t: str, kl: str, norm_uri: str, val_str: str) -> None:
        """All remaining URI attributes (SVG <use>/<image>/<feImage>, <audio>/<video>/<source>,
        background/poster/data/action/formaction): allow only internal #fragment references."""
        if norm_uri.startswith("#"):
            return
        if _EXTERNAL_URL_RX.match(norm_uri) and (
            (t in _SVG_EXTERNAL_HREF_TAGS and kl in ("href", "xlink:href"))
            or (t in _MEDIA_SRC_TAGS and kl == "src")
            or kl in ("background", "poster")
        ):
            self._add_issue(
                self.disallowed_external_resources,
                self._seen_ext_res,
                f'<{t} {kl}="{val_str.strip()[:100]}">',
            )
        elif _URI_SCHEME_RX.match(norm_uri):
            self._add_issue(self.dangerous_uris, self._seen_uris, f'<{t} {kl}="{norm_uri[:60]}">')
        else:
            self._add_issue(
                self.disallowed_external_resources,
                self._seen_ext_res,
                f'<{t} {kl}="{val_str.strip()[:100]}">',
            )

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._process_start_tag(tag, attrs, self_closing=False)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._process_start_tag(tag, attrs, self_closing=True)

    def handle_endtag(self, tag: str) -> None:
        self._flush_prose()
        t = tag.lower()
        raw_tag = self._current_raw_tag()
        if raw_tag is not None:
            if t != raw_tag:
                return
            if raw_tag == "script":
                self._finalize_active_script()
            elif raw_tag == "style":
                self._finalize_style_block()
            self._pop_open_tag(t)
            return
        if t == "head":
            self.has_head_close = True
        elif t == "body":
            self.has_body_close = True
        elif t in self._foreign_depth and self._foreign_depth[t] > 0:
            self._foreign_depth[t] -= 1
        self._pop_open_tag(t)

    def handle_data(self, data: str) -> None:
        if self._active_script is not None:
            body_chunks = self._active_script["body"]
            assert isinstance(body_chunks, list)
            body_chunks.append(data)
            return
        if self._current_raw_tag() == "style":
            self._style_buf.append(data)
            return
        if self._in_tags(_LATEX_IGNORED_TAGS):
            return
        self._prose_buf.append(data)

    def handle_comment(self, data: str) -> None:
        self._flush_prose()
        if self._current_raw_tag() is None and _LEFTOVER_MARKER_COMMENT_RX.match(data):
            self._add_issue(self.leftover_markers, self._seen_leftover_markers, f"<!-- {data.strip()} -->")

    def close(self) -> None:
        self._flush_prose()
        all_prose = "".join(self._all_prose)
        if len(self._all_prose) > 1:
            self._scan_latex_text(all_prose)
        # Visible prose only (<pre>/<code>/<textarea>/<script>/<style> are never collected): catches bracket tags and
        # escaped markers such as `&lt;!-- cont --&gt;` that would show up as text in the translated page.
        for m in _LEFTOVER_MARKER_TEXT_RX.finditer(all_prose):
            self._add_issue(self.leftover_markers, self._seen_leftover_markers, m.group(0)[:60])
        self._finalize_active_script()
        self._finalize_style_block()
        super().close()


_COL_GRID_CLASS = "col-grid"
# Elements that make a .col-grid band legitimate: a figure or table pinned inside one column (si_layout §3.1).
_COL_GRID_ANCHOR_TAGS = frozenset({"img", "svg", "table", "figure", "picture", "canvas", "video"})


class _ColumnGridScanner(HTMLParser):
    """Find `.col-grid` blocks whose cells hold no figure or table (text-only bands must use .multi-column-flow).

    Elements are matched by name on their end tag, so implicitly closed <p>/<li> inside a column do not
    shift the nesting the way a plain depth counter would.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._stack: list[tuple[str, dict[str, object] | None]] = []
        self._section = ""
        self._grids: list[dict[str, object]] = []
        self.text_only_grids: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = {k: (v or "") for k, v in attrs}
        if tag == "section" and attr.get("id", "").startswith("pdf-page-"):
            self._section = attr["id"]
        if tag in _COL_GRID_ANCHOR_TAGS:
            for grid in self._grids:
                grid["anchored"] = True
        if tag in _HTML_VOID_TAGS:
            return
        frame = None
        if _COL_GRID_CLASS in attr.get("class", "").split():
            frame = {"section": self._section or "(no pdf-page section)", "anchored": False}
            self._grids.append(frame)
        self._stack.append((tag, frame))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _HTML_VOID_TAGS and self._stack and self._stack[-1][0] == tag:
            self._close_to(len(self._stack) - 1)

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                self._close_to(i)
                return

    def _close_to(self, index: int) -> None:
        for _tag, frame in self._stack[index:]:
            if frame is not None:
                self._finish(frame)
        del self._stack[index:]

    def _finish(self, frame: dict[str, object]) -> None:
        self._grids.remove(frame)
        if not frame["anchored"]:
            self.text_only_grids.append(str(frame["section"]))

    def close(self) -> None:
        super().close()
        self._close_to(0)


def find_text_only_column_grids(html_text: str) -> list[str]:
    """Return the pdf-page section id of every `.col-grid` block without a figure or table, in document order."""
    scanner = _ColumnGridScanner()
    scanner.feed(html_text)
    scanner.close()
    return scanner.text_only_grids


def run_html_qa_check(
    html_text: str,
    skip_table_wrapper_check: bool = False,
    *,
    allowed_inline_scripts: frozenset[str] = frozenset(),
    allow_external_images: bool = False,
    require_mathjax_guard: bool = False,
    check_column_grids: bool = False,
    check_typography: bool = False,
) -> _QADOMScanner:
    """Validate structure, security policy, Base64 images, alt tags, .table-wrapper nesting, MathJax, and anchors.

    The fixed MathJax link guard script is always allowed; `require_mathjax_guard` (set by the packager, which
    injects it) also demands that it precedes every MathJax <script>. `check_column_grids` (layout mode)
    rejects `.col-grid` blocks that hold no figure or table. `check_typography` (layout mode) enforces the page
    frame, the 18px root size and Inter as the only text font (layout_typography.py).
    """
    allowed_scripts = allowed_inline_scripts | {_MATHJAX_GUARD_NORM}

    scanner = _QADOMScanner(
        allowed_inline_scripts=allowed_scripts,
        allow_external_images=allow_external_images,
    )
    scanner.feed(html_text)
    scanner.close()

    issues: list[str] = []
    if not (
        scanner.has_head_open
        and scanner.has_head_close
        and scanner.has_body_open
        and scanner.has_body_close
    ):
        issues.append("HTML must contain complete <head>...</head> and <body>...</body> sections.")

    if scanner.disallowed_scripts:
        issues.append(
            f"Disallowed <script> tag(s) (only MathJax {MATHJAX_VERSION} from the trusted CDN in <head> is permitted, "
            f'e.g. <script id="MathJax-script" async src="{MATHJAX_SRC}"></script>): '
            f"{_format_sample_items(scanner.disallowed_scripts)}"
        )
    if scanner.disallowed_tags:
        issues.append(f"Disallowed HTML tag(s): {_format_sample_items(scanner.disallowed_tags)}")
    malformed_comments = sorted({m.group(0) for m in _MALFORMED_COMMENT_RX.finditer(html_text)})
    if malformed_comments:
        issues.append(
            "Disallowed malformed HTML comment(s) (browsers end the comment early; "
            f"write comments as <!-- ... -->): {_format_sample_items(malformed_comments)}"
        )
    bogus_declarations = sorted({m.group(0).strip() for m in _BOGUS_DECLARATION_RX.finditer(html_text)})
    if bogus_declarations:
        issues.append(
            "Disallowed <! markup other than <!-- comments --> and <!DOCTYPE> (browsers end <![CDATA[, <![if ... at "
            "the first >, so tags after it would be live; to show such text, even inside <code>/<pre>, write it "
            f"escaped as &lt;![CDATA[ ...): {_format_sample_items(bogus_declarations)}"
        )
    if scanner.leftover_markers:
        issues.append(
            "Leftover intermediate translation marker(s) (convert each into HTML/CSS and remove it from the draft; "
            "<!-- cont --> means the sentence must be joined across the page boundary): "
            f"{_format_sample_items(scanner.leftover_markers)}"
        )
    if scanner.disallowed_event_handlers:
        issues.append(
            f"Disallowed inline event handler attribute(s): {_format_sample_items(scanner.disallowed_event_handlers)}"
        )
    if scanner.dangerous_uris:
        issues.append(f"Disallowed dangerous URI(s): {_format_sample_items(scanner.dangerous_uris)}")
    if scanner.latex_macro_defs:
        issues.append(
            "Disallowed LaTeX macro definition(s) (write formulas in full without defining macros; "
            "put LaTeX command names mentioned in prose inside <code>): "
            f"{_format_sample_items(scanner.latex_macro_defs)}"
        )
    if scanner.latex_banned_cmds:
        issues.append(
            "Disallowed MathJax-only LaTeX command(s) (use standard LaTeX, e.g. \\boxed{...} instead of \\bbox; "
            "put LaTeX command names mentioned in prose inside <code>): "
            f"{_format_sample_items(scanner.latex_banned_cmds)}"
        )
    if scanner.external_img_srcs:
        issues.append(
            f"Disallowed external <img> URL(s) (images must be local Base64 assets): "
            f"{_format_sample_items(scanner.external_img_srcs)}"
        )
    if scanner.disallowed_external_resources:
        issues.append(
            f"Disallowed external resource reference(s): "
            f"{_format_sample_items(scanner.disallowed_external_resources)}"
        )

    if scanner.unembedded_imgs > 0:
        detail = f": {_format_sample_items(scanner.unembedded_img_srcs)}" if scanner.unembedded_img_srcs else ""
        issues.append(f"Found {scanner.unembedded_imgs} un-embedded local <img> src link(s){detail}.")
    if scanner.missing_alt_imgs > 0:
        issues.append(f"Found {scanner.missing_alt_imgs} <img> tag(s) missing alt attribute.")

    unwrapped_tables = scanner.table_count - scanner.wrapped_table_count
    if not skip_table_wrapper_check and unwrapped_tables > 0:
        issues.append(
            f"Found {unwrapped_tables} <table> element(s) not wrapped inside a .table-wrapper container."
        )

    if scanner.has_latex and not scanner.has_mathjax_in_head:
        issues.append("Detected LaTeX math delimiters without MathJax <script> in <head>.")
    if require_mathjax_guard and scanner.mathjax_without_guard:
        issues.append("MathJax <script> is not preceded by the MathJax link guard <script> that pack_html.py injects in <head>.")

    broken_anchors: list[str] = []
    seen_broken: set[str] = set()
    for anchor in scanner.anchor_refs:
        if anchor not in scanner.seen_ids and anchor not in seen_broken:
            seen_broken.add(anchor)
            broken_anchors.append(f"#{anchor}")
    if broken_anchors:
        issues.append(f"Broken internal anchor(s): {', '.join(broken_anchors)}")

    if check_column_grids:
        text_only = find_text_only_column_grids(html_text)
        if text_only:
            pages = list(dict.fromkeys(text_only))
            issues.append(
                f"Found {len(text_only)} text-only .col-grid block(s) with no figure or table in any column "
                "(a text-only band must be one .multi-column-flow block so the browser balances the columns; "
                ".col-grid is only for bands with a figure/table inside one column): "
                f"{_format_sample_items(pages, limit=40)}"
            )

    if check_typography:
        issues.extend(find_typography_issues(html_text))

    if issues:
        raise ValueError("HTML Auto-QA FAILED:\n - " + "\n - ".join(issues))

    table_status = (
        f"Tables: {scanner.table_count} (wrapper optional)"
        if skip_table_wrapper_check
        else f"Tables wrapped: {scanner.wrapped_table_count}/{scanner.table_count}"
    )
    print(f"[QA PASS] Base64 images: {scanner.b64_count} | {table_status} | LaTeX/MathJax OK | Broken anchors: 0")
    return scanner
