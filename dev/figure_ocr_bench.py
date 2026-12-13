"""Measure the figure-label OCR (`translate_figure.py ocr`) on a set of labelled diagrams. Dev-only tool.

The test set never enters the repository: diagrams, source SVGs and answer keys live in a data folder
(by default no-upload-dev/images_translation_test, which .gitignore keeps out of git). Layout of that folder:

  <set>/manifest.csv     one or more sets; columns id, filename, sample_ocr_words (comma separated); each
                         image is found by its filename anywhere below the folder that holds the manifest
  _svg/<id>.svg          source SVG of a diagram, when it has one (answer key from its <text> elements)
  manual_gt.json         {"<id>": ["label line", ...]} answer keys typed by hand (PNG sources, SVGs whose
                         text was converted to paths); written over the SVG key of the same id
  _gt/<id>.json          answer keys built by the `gt` command
  <run>/<id>.json        output of one `run` (plus <id>.log and _times.txt)

Commands (the data folder is --data, default above; run `run` and `overlay` with the Python of an environment
like Gemini Task's: Debian 12, Tesseract 5.3.0, OpenCV 4.11, Inter font, see dev/figure_ocr.md):

  python dev/figure_ocr_bench.py gt                       build _gt/ from _svg/ and manual_gt.json
  python dev/figure_ocr_bench.py run _ocr9 [--jobs 6]     OCR every image with the current scripts/ code
  python dev/figure_ocr_bench.py score _ocr9 [-v] [--ids 16 052] [--save 1.0.24]
  python dev/figure_ocr_bench.py overlay _ocr9 16 052     draw the boxes into _ocr9/overlay/<id>.png

Scores (per run, over the images that have an answer key):
  label recall  answer-key lines with at least 60% of their words found in the OCR output
  word recall   distinct answer-key words found
  junk lines    OCR lines with no word from the answer key (a drawing read as text, a garbled label)
  sample words  the manifest's sample_ocr_words found in the OCR output
Words are tokens of 2+ characters with a letter (numbers need no translation, so they are neither required nor
counted as junk); a word of 5+ characters also matches at edit distance 1.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_DATA = REPO / "no-upload-dev" / "images_translation_test"
RESULTS = REPO / "dev" / "results" / "figure-ocr"
SODIPODI_ROLE = "{http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd}role"


# ---------------------------------------------------------------- data set


def manifest_rows(data: Path) -> list[tuple[dict[str, str], Path]]:
    """Every manifest row with the path of its image."""
    rows = []
    for man in sorted(data.glob("*/manifest.csv")):
        with open(man, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                hits = sorted(man.parent.rglob(row["filename"]))
                if not hits:
                    raise FileNotFoundError(f"{man}: image {row['filename']} not found")
                rows.append((row, hits[0]))
    return rows


# ---------------------------------------------------------------- answer keys from SVG


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _hidden(el: ET.Element) -> bool:
    style = (el.get("style") or "").replace(" ", "")
    return (
        el.get("display") == "none"
        or "display:none" in style
        or el.get("visibility") == "hidden"
        or "visibility:hidden" in style
    )


def _switch_child(sw: ET.Element) -> ET.Element | None:
    """The child of <switch> that an English viewer shows."""
    kids = [k for k in sw if not _hidden(k)]
    for k in kids:
        lang = k.get("systemLanguage")
        if lang and any(part.strip().lower().startswith("en") for part in lang.split(",")):
            return k
    return next((k for k in kids if not k.get("systemLanguage")), None)


_SKIP = {"defs", "metadata", "title", "desc", "style", "script", "clipPath", "mask", "symbol", "pattern", "marker"}


def _svg_lines(el: ET.Element, lines: list[str]) -> None:
    tag = _local(el.tag)
    if _hidden(el) or tag in _SKIP:
        return
    if tag == "switch":
        kid = _switch_child(el)
        if kid is not None:
            _svg_lines(kid, lines)
        return
    if tag not in ("text", "flowRoot"):
        for child in el:
            _svg_lines(child, lines)
        return

    # Each tspan/flowPara placed on its own (y, dy or sodipodi:role="line") is a separate line.
    cur: list[str] = []

    def emit() -> None:
        s = " ".join("".join(cur).split())
        if s:
            lines.append(s)
        cur.clear()

    def rec(node: ET.Element, top: bool = False) -> None:
        nt = _local(node.tag)
        if _hidden(node) or nt in ("flowRegion", "title", "desc"):
            return
        own_line = (not top) and nt in ("tspan", "flowPara", "flowDiv") and (
            node.get("y") is not None
            or node.get("dy") not in (None, "0", "0px")
            or "line" in (node.get(SODIPODI_ROLE) or "")
            or nt != "tspan"
        )
        if own_line:
            emit()
        if node.text:
            cur.append(node.text)
        for child in node:
            rec(child)
            if child.tail:
                cur.append(child.tail)
        if own_line:
            emit()

    rec(el, top=True)
    emit()


def cmd_gt(args: argparse.Namespace) -> None:
    data: Path = args.data
    out = data / "_gt"
    out.mkdir(exist_ok=True)
    n_svg = n_manual = 0
    for svg in sorted((data / "_svg").glob("*.svg")):
        try:
            tree = ET.parse(svg)
        except ET.ParseError as e:
            print(f"{svg.stem}: SVG parse error: {e}")
            continue
        lines: list[str] = []
        _svg_lines(tree.getroot(), lines)
        if lines:
            _write_key(out, svg.stem, "svg", lines)
            n_svg += 1
    manual = data / "manual_gt.json"
    if manual.exists():
        for rid, lines in json.loads(manual.read_text(encoding="utf-8")).items():
            _write_key(out, rid, "manual", lines)
            n_manual += 1
    print(f"answer keys: {n_svg} from SVG, {n_manual} typed by hand -> {out}")


def _write_key(out: Path, rid: str, source: str, lines: list[str]) -> None:
    key = {"id": rid, "source": source, "lines": lines}
    (out / f"{rid}.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


# ---------------------------------------------------------------- running the OCR


def cmd_run(args: argparse.Namespace) -> None:
    data: Path = args.data
    run_dir = data / args.run
    run_dir.mkdir(parents=True, exist_ok=True)
    tool = REPO / "scripts" / "translate_figure.py"
    # Several Tesseract processes with OpenMP threads each stall the CPU (about 20x slower).
    env = dict(os.environ, OMP_THREAD_LIMIT="1", PYTHONDONTWRITEBYTECODE="1")
    rows = manifest_rows(data)

    def one(item: tuple[dict[str, str], Path]) -> str:
        row, img = item
        rid = row["id"]
        start = time.monotonic()
        # Paths relative to the data folder: the tool only reads and writes below its working directory.
        cmd = [sys.executable, "-B", str(tool), "ocr", "--img", img.relative_to(data).as_posix(), "--out", f"{args.run}/{rid}.json"]
        proc = subprocess.run(cmd, cwd=data, env=env, capture_output=True, text=True)
        (run_dir / f"{rid}.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
        return f"{rid} {proc.returncode} {time.monotonic() - start:.1f}"

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        times = list(pool.map(one, rows))
    (run_dir / "_times.txt").write_text("\n".join(times) + "\n", encoding="utf-8", newline="\n")
    failed = [t.split()[0] for t in times if t.split()[1] != "0"]
    avg = sum(float(t.split()[2]) for t in times) / max(1, len(times))
    print(f"{len(times)} images, {len(failed)} failed {failed or ''}, {avg:.1f} s per image with {args.jobs} jobs")


# ---------------------------------------------------------------- scoring


def _tokens(s: str) -> list[str]:
    s = unicodedata.normalize("NFKC", s).lower().replace("’", "'")
    return [t for t in re.findall(r"[a-z0-9µα-ω]+", s) if len(t) >= 2 and any(c.isalpha() for c in t)]


def _near(a: str, b: str) -> bool:
    """Equal, or one edit apart for words of 5+ characters."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1 or min(len(a), len(b)) < 5:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    return a[i:] == b[i + 1 :]


def _found(word: str, pool: set[str]) -> bool:
    return word in pool or any(_near(word, p) for p in pool if abs(len(p) - len(word)) <= 1)


def score_run(data: Path, run_dir: Path, ids: set[str]) -> tuple[dict[str, object], list[str]]:
    words = words_found = labels = labels_found = junk = n_lines = images = 0
    rows: list[str] = []
    for key_file in sorted((data / "_gt").glob("*.json")):
        rid = key_file.stem
        out_file = run_dir / f"{rid}.json"
        if (ids and rid not in ids) or not out_file.exists():
            continue
        key = json.loads(key_file.read_text(encoding="utf-8"))["lines"]
        if not key:
            continue
        lines = json.loads(out_file.read_text(encoding="utf-8"))["lines"]
        ocr_words = {t for ln in lines for t in _tokens(ln["text"])}
        key_words = {t for ln in key for t in _tokens(ln)}
        wf = sum(_found(t, ocr_words) for t in key_words)
        nl = lf = 0
        for ln in key:
            toks = _tokens(ln)
            if toks:
                nl += 1
                lf += sum(_found(t, ocr_words) for t in toks) >= max(1, round(0.6 * len(toks)))
        jk = sum(1 for ln in lines if _tokens(ln["text"]) and not any(_found(t, key_words) for t in _tokens(ln["text"])))
        images += 1
        words += len(key_words)
        words_found += wf
        labels += nl
        labels_found += lf
        junk += jk
        n_lines += len(lines)
        rows.append(f"{rid:>4}  labels {lf:>3}/{nl:<3}  words {wf:>3}/{len(key_words):<3}  junk {jk:>3}/{len(lines)}")

    hit = total = 0
    for row, _img in manifest_rows(data):
        out_file = run_dir / f"{row['id']}.json"
        if (ids and row["id"] not in ids) or not out_file.exists():
            continue
        raw = " ".join(ln["text"] for ln in json.loads(out_file.read_text(encoding="utf-8"))["lines"]).lower()
        spaced, joined = re.sub(r"[^a-z0-9]+", " ", raw), re.sub(r"[^a-z0-9]+", "", raw)
        for w in (w.strip() for w in row.get("sample_ocr_words", "").split(",")):
            k = re.sub(r"[^a-z0-9]", "", w.lower())
            if k:
                total += 1
                hit += bool(re.search(rf"\b{k}\b", spaced)) or (len(k) >= 6 and k in joined)

    def pct(a: int, b: int) -> float:
        return round(100 * a / max(b, 1), 1)

    summary: dict[str, object] = {
        "images": images,
        "label_recall_pct": pct(labels_found, labels),
        "labels": [labels_found, labels],
        "word_recall_pct": pct(words_found, words),
        "words": [words_found, words],
        "junk_lines_pct": pct(junk, n_lines),
        "junk_lines": [junk, n_lines],
        "sample_word_recall_pct": pct(hit, total),
        "sample_words": [hit, total],
    }
    times = run_dir / "_times.txt"
    if times.exists():
        secs = [float(t.split()[2]) for t in times.read_text(encoding="utf-8").split("\n") if t.strip()]
        summary["seconds_per_image"] = round(sum(secs) / max(1, len(secs)), 1)
    return summary, rows


def cmd_score(args: argparse.Namespace) -> None:
    summary, rows = score_run(args.data, args.data / args.run, set(args.ids or []))
    if args.verbose or args.ids:
        print("\n".join(rows))
    s = summary
    print(
        f"{args.run}: {s['images']} images  labels {s['label_recall_pct']}%  words {s['word_recall_pct']}%  "
        f"junk lines {s['junk_lines_pct']}%  sample words {s['sample_word_recall_pct']}%"
        + (f"  {s['seconds_per_image']} s/image" if "seconds_per_image" in s else "")
    )
    if args.save:
        RESULTS.mkdir(parents=True, exist_ok=True)
        path = RESULTS / f"{args.save}.json"
        path.write_text(json.dumps({"version": args.save, **summary}, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"saved {path.relative_to(REPO)}")


# ---------------------------------------------------------------- overlays


def cmd_overlay(args: argparse.Namespace) -> None:
    from PIL import Image, ImageDraw, ImageFont

    data: Path = args.data
    run_dir = data / args.run
    (run_dir / "overlay").mkdir(exist_ok=True)
    images = {row["id"]: img for row, img in manifest_rows(data)}
    font = ImageFont.load_default(size=13)
    for rid in args.ids:
        im = Image.open(images[rid]).convert("RGB")
        draw = ImageDraw.Draw(im)
        for i, ln in enumerate(json.loads((run_dir / f"{rid}.json").read_text(encoding="utf-8"))["lines"], 1):
            x0, y0, x1, y1 = ln["box"]
            colour = (255, 0, 200) if ln.get("pass") == "reread" else (0, 160, 255)
            draw.rectangle([x0 - 1, y0 - 1, x1 + 1, y1 + 1], outline=colour, width=2)
            draw.text((x0, max(0, y0 - 14)), str(i), fill=colour, font=font)
        im.save(run_dir / "overlay" / f"{rid}.png")
    print(f"{len(args.ids)} overlays -> {run_dir / 'overlay'}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA, help="data folder (default: %(default)s)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("gt", help="build _gt/ answer keys from _svg/ and manual_gt.json")
    p = sub.add_parser("run", help="OCR every image of the manifests into <data>/<run>/")
    p.add_argument("run")
    p.add_argument("--jobs", type=int, default=6)
    p = sub.add_parser("score", help="score a run against the answer keys")
    p.add_argument("run")
    p.add_argument("-v", "--verbose", action="store_true", help="one line per image")
    p.add_argument("--ids", nargs="+", help="only these image ids")
    p.add_argument("--save", metavar="VERSION", help="write the summary to dev/results/figure-ocr/VERSION.json")
    p = sub.add_parser("overlay", help="draw the OCR boxes of some images")
    p.add_argument("run")
    p.add_argument("ids", nargs="+")
    args = ap.parse_args()
    args.data = args.data.resolve()
    {"gt": cmd_gt, "run": cmd_run, "score": cmd_score, "overlay": cmd_overlay}[args.cmd](args)


if __name__ == "__main__":
    main()
