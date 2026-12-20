"""Print each layout page at its on-screen size: Ctrl+P in Chrome/Edge gives one PDF sheet per HTML page.

The page heights depend on the reader's fonts, MathJax and line breaking, so they cannot be known while packaging
(the Gemini Task server has no browser). A small fixed script measures every `<section class="pdf-page">` in the
reader's browser instead, after web fonts and MathJax, and writes one named `@page` per section (the technique of
Luka-Loop's headless export). The A4 `@media print` blocks the Agent wrote are switched off, since they would shrink
every page to the paper width; plain `@media screen` rules do not apply when printing, as before.

Each sheet is 12px taller than the page, and the page is stretched to 2px short of it: a page laid out as a
flex column needs a few extra pixels when printed, or its last line (the page number) moves to a sheet of its own.

A page that the window squeezes narrower than its own width (`--page-width`, else `max-width`: phone, small window,
high zoom) keeps the size measured earlier at full width; without one it prints at its full width on sheets of A4
proportions (landscape above 1100px, as `.page-landscape`), flowing onto as many as it needs. The script runs under the page's CSP through its sha256 hash, like the MathJax link guard.
"""

from __future__ import annotations

import re

# ES5 on purpose: it is the one script that runs in every packaged layout page, in whatever browser opens it.
PRINT_FIT_BODY = """
(function () {
    var SLACK = 12;
    var sizes = {};
    function px(v) { var n = parseFloat(v); return isFinite(n) && n > 0 ? n : 0; }
    function fit() {
        if (window.matchMedia && window.matchMedia('print').matches) return;
        var pages = document.querySelectorAll('section.pdf-page');
        if (!pages.length) return;
        var css = '@media print {\\n' +
            'html, body { margin: 0 !important; padding: 0 !important; background: none !important; }\\n' +
            '.pdf-page { margin: 0 !important; border: none !important; border-radius: 0 !important; ' +
            'box-shadow: none !important; }\\n' +
            '* { -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }\\n';
        var pageRules = '';
        for (var i = 0; i < pages.length; i++) {
            var s = pages[i], name = 'luka-fit-' + (i + 1), r = s.getBoundingClientRect();
            var cs = getComputedStyle(s);
            var full = px(cs.getPropertyValue('--page-width')) || px(cs.maxWidth);
            if (!(full && r.width < full - 1) && r.width > 0) {
                sizes[name] = [Math.ceil(r.width), Math.ceil(r.height)];
            }
            var size = sizes[name];
            if (size) {
                pageRules += '@page ' + name + ' { size: ' + size[0] + 'px ' + (size[1] + SLACK) +
                    'px; margin: 0; }\\n';
                css += 'section.pdf-page[data-luka-page="' + name + '"] { min-height: ' + (size[1] + SLACK - 2) +
                    'px !important; }\\n';
            } else {
                var w = Math.ceil(full || r.width);
                var ratio = w > 1100 ? 0.7071 : 1.4142;
                pageRules += '@page ' + name + ' { size: ' + w + 'px ' + Math.round(w * ratio) +
                    'px; margin: 0; }\\n';
            }
            s.setAttribute('data-luka-page', name);
            s.style.setProperty('page', name);
            s.style.setProperty('break-after', 'page');
        }
        var st = document.getElementById('luka-print-fit-pages');
        if (!st) {
            st = document.createElement('style');
            st.id = 'luka-print-fit-pages';
            document.head.appendChild(st);
        }
        st.textContent = pageRules + css + '}\\n';
    }
    function later(ms) { return new Promise(function (done) { setTimeout(done, ms); }); }
    function settle() {
        var mj = window.MathJax && window.MathJax.startup && window.MathJax.startup.promise;
        var fonts = document.fonts ? document.fonts.ready : null;
        return Promise.all([Promise.resolve(fonts), Promise.resolve(mj)]).then(fit, fit);
    }
    var timer = null;
    window.addEventListener('resize', function () {
        clearTimeout(timer);
        timer = setTimeout(fit, 200);
    });
    window.addEventListener('beforeprint', fit);
    window.addEventListener('load', function () {
        settle().then(function () { return later(1000); }).then(fit)
            .then(function () { return later(3000); }).then(fit);
    });
    fit();
})();
"""

PRINT_FIT_TAG = f'<script data-luka-print-fit="1">{PRINT_FIT_BODY}</script>\n'

_TAG_ATTRS = r"""(?:[^>"']++|"[^"]*"|'[^']*')*+"""
_TAG_ATTRS_LAZY = r"""(?:[^>"']|"[^"]*"|'[^']*')*?"""
_IGNORED_SEGMENTS_RX = re.compile(
    rf"(?is)<!--.*?-->|<script\b{_TAG_ATTRS}>.*?</script>|<style\b{_TAG_ATTRS}>.*?</style>|<textarea\b{_TAG_ATTRS}>.*?</textarea>"
)
_STYLE_BLOCK_RX = re.compile(rf"(?is)(<style\b{_TAG_ATTRS}>)(.*?)(</style\s*>)")
_MEDIA_PRELUDE_RX = re.compile(r"(?i)@media\b([^{;]*)\{")
_LAYOUT_PAGE_RX = re.compile(
    rf"""(?is)<section\b{_TAG_ATTRS_LAZY}\bclass\s*=\s*["'][^"']*\bpdf-page\b"""
)
_BODY_CLOSE_RX = re.compile(r"(?i)</body\s*>")


def _markup_spans(text: str) -> list[tuple[int, int]]:
    """(start, end) of the text outside comments, scripts, styles and textareas."""
    spans: list[tuple[int, int]] = []
    pos = 0
    for seg in _IGNORED_SEGMENTS_RX.finditer(text):
        spans.append((pos, seg.start()))
        pos = seg.end()
    spans.append((pos, len(text)))
    return spans


def _disable_print_media(m: re.Match[str]) -> str:
    """Turn a print-only @media block into one that never applies; screen and mixed queries are kept."""
    q = m.group(1).lower()
    if "print" in q and "screen" not in q and "," not in q:
        return "@media not all {"
    return m.group(0)


def inject_print_fit(html_text: str) -> tuple[str, bool]:
    """Idempotently add the page-measuring print script to layout HTML; (html, True) when it was added.

    HTML without `<section class="pdf-page">` frames is returned unchanged (minus an old copy of the script).
    """
    cleaned = html_text.replace(PRINT_FIT_TAG, "")
    if not any(_LAYOUT_PAGE_RX.search(cleaned, a, b) for a, b in _markup_spans(cleaned)):
        return cleaned, False

    out = _STYLE_BLOCK_RX.sub(
        lambda m: m.group(1) + _MEDIA_PRELUDE_RX.sub(_disable_print_media, m.group(2)) + m.group(3), cleaned
    )
    body_close = None
    for a, b in _markup_spans(out):
        for m in _BODY_CLOSE_RX.finditer(out, a, b):
            body_close = m.start()
    if body_close is None:
        return out + PRINT_FIT_TAG, True
    return out[:body_close] + PRINT_FIT_TAG + out[body_close:], True
