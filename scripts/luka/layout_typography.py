"""Layout-mode typography and page-frame checks for Auto-QA (si_layout.md Mục 2).

Only the document-wide rules are enforced, so the smaller sizes si_layout.md allows for tables, captions and labels
are left alone:
  - every page is `<section id="pdf-page-N" class="pdf-page">` (the Base CSS page frame);
  - the root font size (`html` / `:root`, outside any @media query but plain `screen`) is 18px;
  - `body` sets a font family, and its font size, if any, is 1rem / 1em / 100% / 18px;
  - every font family (stylesheet or inline style, `font-family` or the `font` shorthand) resolves to Inter or ends in
    `monospace`; other stacks (the CJK fonts) only in rules for `.cjk`.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

_CSS_COMMENT_RX = re.compile(r"/\*.*?\*/", re.DOTALL)
_DECL_RX = re.compile(r"(--[\w-]+|[a-zA-Z-]+)\s*:\s*([^;]*)")
_VAR_RX = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*(?:\([^()]*\)[^()]*)*))?\)")
_IMPORTANT_RX = re.compile(r"\s*!\s*important\s*$", re.I)
_PAGE_ID_RX = re.compile(r"^pdf-page-\d+$")
# `font` shorthand: [style variant weight stretch] <size>[/<line-height>] <family>
_FONT_SHORTHAND_RX = re.compile(
    r"(?:^|\s)((?:\d*\.?\d+)(?:px|pt|pc|em|rem|ex|ch|%|vw|vh|cm|mm|in|q)|(?:xx?-)?small|(?:xx?-)?large|medium|"
    r"smaller|larger|var\([^)]*\)|calc\([^)]*\))(?:\s*/\s*\S+)?\s+(.+)$",
    re.I,
)
_WIDE_KEYWORDS = frozenset({"inherit", "initial", "unset", "revert", "revert-layer"})
_ROOT_SIZES = frozenset({"18px", "112.5%"})
_BODY_SIZES = frozenset({"1rem", "1em", "100%", "18px"}) | _WIDE_KEYWORDS
_UNCONDITIONAL_MEDIA = frozenset({"@media screen", "@media all", "@media only screen"})
_HINT = "si_layout.md Mục 2"


class _Rule:
    __slots__ = ("selector", "decls", "conditional")

    def __init__(self, selector: str, decls: list[tuple[str, str]], conditional: bool) -> None:
        self.selector = selector
        self.decls = decls
        self.conditional = conditional

    def selects(self, name: str) -> bool:
        return name in (s.strip().lower() for s in self.selector.split(","))


def _parse_decls(block: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for m in _DECL_RX.finditer(block):
        name = m.group(1).strip()
        out.append((name if name.startswith("--") else name.lower(), _IMPORTANT_RX.sub("", m.group(2).strip())))
    return out


def _parse_css(css: str, conditional: bool = False) -> list[_Rule]:
    """Split CSS into style rules, descending into @media/@supports/@layer/@container; skip other at-rules."""
    css = _CSS_COMMENT_RX.sub("", css)
    rules: list[_Rule] = []
    i, n = 0, len(css)
    while i < n:
        open_at = css.find("{", i)
        if open_at < 0:
            break
        semi_at = css.find(";", i)
        if 0 <= semi_at < open_at and css[i:semi_at].strip().startswith("@"):
            i = semi_at + 1  # @import / @charset / @namespace statement
            continue
        prelude = " ".join(css[i:open_at].split())
        depth, j = 1, open_at + 1
        while j < n and depth:
            if css[j] == "{":
                depth += 1
            elif css[j] == "}":
                depth -= 1
            j += 1
        body = css[open_at + 1 : j - 1]
        low = prelude.lower()
        if low.startswith("@media"):
            rules += _parse_css(body, conditional or low not in _UNCONDITIONAL_MEDIA)
        elif low.startswith("@layer"):
            rules += _parse_css(body, conditional)
        elif low.startswith(("@supports", "@container")):
            rules += _parse_css(body, True)
        elif not low.startswith("@"):
            rules.append(_Rule(prelude, _parse_decls(body), conditional))
        i = j
    return rules


def _resolve(value: str, variables: dict[str, str], depth: int = 0) -> str:
    if depth > 10:
        return value

    def _sub(m: re.Match[str]) -> str:
        name, fallback = m.group(1), m.group(2)
        if name in variables:
            return _resolve(variables[name], variables, depth + 1)
        return _resolve(fallback or "", variables, depth + 1)

    return _VAR_RX.sub(_sub, value)


def _font_parts(name: str, value: str, variables: dict[str, str]) -> tuple[str | None, str | None]:
    """(size, family) set by one declaration; the `font` shorthand gives both, system-font keywords give neither."""
    if name == "font-family":
        return None, value
    if name == "font-size":
        return value, None
    if name == "font":
        resolved = " ".join(_resolve(value, variables).split())
        if resolved.lower() in _WIDE_KEYWORDS:
            return resolved, resolved
        m = _FONT_SHORTHAND_RX.search(resolved)
        if m:
            return m.group(1), m.group(2)
    return None, None


def _families(value: str, variables: dict[str, str]) -> list[str]:
    resolved = _resolve(value, variables)
    return [f.strip().strip("'\"").strip().lower() for f in resolved.split(",") if f.strip()]


def _family_ok(value: str, variables: dict[str, str]) -> bool:
    fams = _families(value, variables)
    return not fams or fams[0] == "inter" or fams[-1] == "monospace" or (len(fams) == 1 and fams[0] in _WIDE_KEYWORDS)


def _norm(value: str) -> str:
    return value.replace(" ", "").lower()


class _StyleCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.css: list[str] = []
        self.inline: list[tuple[str, bool, str]] = []  # (element, is .cjk, style attribute)
        self.page_sections = 0
        self.bad_page_sections: list[str] = []
        self._in_style = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = {k.lower(): (v or "") for k, v in attrs}
        classes = attr.get("class", "").split()
        if tag == "style":
            self._in_style = True
        elif tag == "section":
            sid = attr.get("id", "").strip()
            if "pdf-page" in classes and _PAGE_ID_RX.match(sid):
                self.page_sections += 1
            elif "pdf-page" in classes or _PAGE_ID_RX.match(sid):
                self.bad_page_sections.append(f'<section id="{sid}" class="{attr.get("class", "")}">')
        style = attr.get("style", "")
        if style:
            label = f'<{tag} class="{attr["class"]}">' if classes else f"<{tag}>"
            self.inline.append((label, "cjk" in classes, style))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self._in_style = False

    def handle_endtag(self, tag: str) -> None:
        if tag == "style":
            self._in_style = False

    def handle_data(self, data: str) -> None:
        if self._in_style:
            self.css.append(data)


def find_typography_issues(html_text: str) -> list[str]:
    """Return Auto-QA messages for a missing page frame, a wrong root/body font size and non-Inter font families."""
    doc = _StyleCollector()
    doc.feed(html_text)
    doc.close()

    issues: list[str] = []
    if not doc.page_sections:
        issues.append(
            'No page frame <section id="pdf-page-N" class="pdf-page"> found: build every source page as one such '
            f"section on the Base CSS ({_HINT}.2 and 2.4), not with page classes of your own."
        )
    if doc.bad_page_sections:
        issues.append(
            'Page section(s) need both id="pdf-page-N" and class="pdf-page": '
            + ", ".join(dict.fromkeys(doc.bad_page_sections[:5]))
        )

    rules = _parse_css("\n".join(doc.css))
    variables = {name: value for rule in rules for name, value in rule.decls if name.startswith("--")}

    def _sizes_and_families(selector: str) -> tuple[list[str], list[str]]:
        sizes: list[str] = []
        fams: list[str] = []
        for rule in rules:
            if rule.conditional or not rule.selects(selector):
                continue
            for name, value in rule.decls:
                size, fam = _font_parts(name, value, variables)
                if size is not None:
                    sizes.append(size)
                if fam is not None:
                    fams.append(fam)
        return sizes, fams

    root_sizes = _sizes_and_families("html")[0] + _sizes_and_families(":root")[0]
    if not root_sizes:
        issues.append(f"No root font size: add html {{ font-size: 18px; }} as in the Base CSS ({_HINT}.4).")
    elif _norm(_resolve(root_sizes[-1], variables)) not in _ROOT_SIZES:
        issues.append(
            f"Root font size must be 18px (html {{ font-size: 18px; }}; 10.5pt only inside @media print), found: "
            f"{root_sizes[-1]} ({_HINT}.1)."
        )

    body_sizes, body_fams = _sizes_and_families("body")
    if not body_fams:
        issues.append(f"body sets no font family: add body {{ font-family: var(--font-sans); }} (Inter, {_HINT}.1).")
    if body_sizes and _norm(_resolve(body_sizes[-1], variables)) not in _BODY_SIZES:
        issues.append(
            f"body font size must be 1rem (18px from html), found: {body_sizes[-1]}; only secondary parts such as "
            f"tables, captions and labels may be smaller ({_HINT}.1)."
        )

    bad: list[str] = []
    for rule in rules:
        cjk_rule = ".cjk" in rule.selector.lower()
        for name, value in rule.decls:
            if name == "--font-sans":
                fams = _families(value, variables)
                if not fams or fams[0] != "inter":
                    bad.append(f"--font-sans: {value[:80]}")
                continue
            fam = _font_parts(name, value, variables)[1]
            if fam is not None and not cjk_rule and not _family_ok(fam, variables):
                bad.append(f"{rule.selector[:60]} {{ {name}: {value[:80]} }}")
    for element, is_cjk, style in doc.inline:
        for name, value in _parse_decls(style):
            fam = _font_parts(name, value, variables)[1]
            if fam is not None and not is_cjk and not _family_ok(fam, variables):
                bad.append(f'{element} style="{name}: {value[:80]}"')
    if bad:
        shown = list(dict.fromkeys(bad))
        more = f" (+{len(shown) - 6} more)" if len(shown) > 6 else ""
        issues.append(
            "Font family other than Inter: all text uses var(--font-sans) ('Inter' first), code var(--font-mono), "
            f"CJK text the .cjk class; never copy the source PDF's fonts ({_HINT}.1): " + "; ".join(shown[:6]) + more
        )
    return issues
