"""Inject the CSP <meta> into translated HTML, plus HTML-aware substitution helpers.

The module name comes from Luka-Loop, where it also injects a reader-shell template; this Linux
HTML-only port packages in layout mode only, so that part is not here.
"""

from __future__ import annotations

import base64
import hashlib
import re
from typing import Callable

_TAG_ATTRS = r"""(?:[^>"']++|"[^"]*"|'[^']*')*+"""
_TAG_ATTRS_LAZY = r"""(?:[^>"']|"[^"]*"|'[^']*')*?"""
_HTML_IGNORED_SEGMENTS_RX = re.compile(
    rf"(?is)<!--.*?-->|<script\b{_TAG_ATTRS}>.*?</script>|<style\b{_TAG_ATTRS}>.*?</style>|<textarea\b{_TAG_ATTRS}>.*?</textarea>"
)
_CSP_META_TAG_RX = re.compile(
    rf"""(?is)<meta\b{_TAG_ATTRS_LAZY}\bdata-luka-csp\s*=\s*["']1["']{_TAG_ATTRS}>\s*"""
)
_HEAD_OPEN_TAG_RX = re.compile(rf"(?i)<head\b{_TAG_ATTRS}>")
_CSP_SAFE_SOURCE_RX = re.compile(r"^https://[A-Za-z0-9.-]+/[A-Za-z0-9_.@/-]+$")


def sub_outside_ignored(
    text: str,
    target_rx: re.Pattern[str],
    repl: Callable[[re.Match[str]], str] | str,
    count: int = 0,
) -> tuple[str, int]:
    """Apply `target_rx` substitutions only on HTML markup outside comments, scripts, styles, and textareas."""
    parts: list[str] = []
    pos = 0
    total_subs = 0
    for ign in _HTML_IGNORED_SEGMENTS_RX.finditer(text):
        seg = text[pos : ign.start()]
        if seg and (count == 0 or total_subs < count):
            rem = (count - total_subs) if count > 0 else 0
            seg, n = target_rx.subn(repl, seg, count=rem)
            total_subs += n
        parts.append(seg)
        parts.append(ign.group(0))
        pos = ign.end()
    tail = text[pos:]
    if tail and (count == 0 or total_subs < count):
        rem = (count - total_subs) if count > 0 else 0
        tail, n = target_rx.subn(repl, tail, count=rem)
        total_subs += n
    parts.append(tail)
    return "".join(parts), total_subs


def normalize_script_body(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def mathjax_csp_sources(mathjax_srcs: list[str]) -> list[str]:
    """Return the `.../es5/` directory of each QA-approved MathJax src as a path-restricted CSP source.

    MathJax loads its components and fonts from that directory, so allowing the whole CDN origin is
    unnecessary — and unsafe, since anyone can publish scripts to jsDelivr/cdnjs.
    """
    sources: list[str] = []
    for src in mathjax_srcs:
        cut = src.lower().find("/es5/")
        if cut < 0 or not _CSP_SAFE_SOURCE_RX.match(src):
            raise ValueError(f"Unexpected MathJax src for CSP: {src[:100]}")
        base = src[: cut + len("/es5/")]
        if base not in sources:
            sources.append(base)
    return sources


def inject_csp_meta(
    html_text: str,
    *,
    mathjax_srcs: list[str],
    inline_script_raw_bodies: list[str],
) -> str:
    """Idempotently inject a defense-in-depth Content-Security-Policy <meta> right inside <head>."""
    cleaned, _ = sub_outside_ignored(html_text, _CSP_META_TAG_RX, "")
    mathjax_sources = mathjax_csp_sources(mathjax_srcs)

    script_tokens: list[str] = []
    seen_hashes: set[str] = set()
    for raw_body in inline_script_raw_bodies:
        norm_lf = raw_body.replace("\r\n", "\n").replace("\r", "\n")
        if not norm_lf.strip():
            continue
        digest = base64.b64encode(hashlib.sha256(norm_lf.encode("utf-8")).digest()).decode("ascii")
        token = f"'sha256-{digest}'"
        if token not in seen_hashes:
            seen_hashes.add(token)
            script_tokens.append(token)
    script_tokens.extend(mathjax_sources)
    script_src = " ".join(script_tokens) if script_tokens else "'none'"

    font_tokens = ["https://fonts.gstatic.com", "data:"]
    font_tokens.extend(mathjax_sources)
    font_src = " ".join(font_tokens)

    policy = (
        f"default-src 'none'; "
        f"img-src data:; "
        f"style-src 'unsafe-inline' https://fonts.googleapis.com; "
        f"font-src {font_src}; "
        f"script-src {script_src}; "
        f"connect-src 'none'; "
        f"object-src 'none'; "
        f"frame-src 'none'; "
        f"base-uri 'none'; "
        f"form-action 'none';"
    )
    meta_tag = f'<meta http-equiv="Content-Security-Policy" data-luka-csp="1" content="{policy}">'
    updated, count = sub_outside_ignored(
        cleaned,
        _HEAD_OPEN_TAG_RX,
        lambda m: f"{m.group(0)}\n{meta_tag}",
        count=1,
    )
    return updated if count > 0 else cleaned
