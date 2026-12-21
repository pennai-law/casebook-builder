"""Check a KDP paperback cover wrap PDF: the checks of the approved covers'
verify-cover.py, generalised to any trim, paper and page count.

Errors (any one fails the cover):
  page-count       exactly one page
  interior-pages   the interior page count (padded) is one KDP prints at
                   this trim and paper (casebook/kdp.py)
  page-size        the media box is the KDP sheet for the page count, trim
                   and paper (within 0.02 pt)
  fonts-embedded   every font on the page is embedded
  min-text-size    no text smaller than 7 pt
  live-area        front and back text at least 0.375 in inside the trim
                   and the folds
  spine-clearance  spine text at least 0.0625 in from each fold (KDP's
                   minimum) and 0.375 in from the top and bottom trim
  spine-text-threshold  no spine text below the spine-text page minimum
  barcode-reserve  the 2.0 x 1.2 in area at the back's lower right holds
                   no text and renders as one flat colour
  annotations      no links, annotations or embedded files
Warnings: spine text closer than 0.125 in to a fold; document metadata.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pymupdf

from casebook.cover import (
    DEFAULT_SPINE_TEXT_MIN_PAGES, DEFAULT_TRIM, MIN_TEXT_PT, SAFE_IN, SPINE_FOLD_MIN_IN,
    SPINE_FOLD_PREFERRED_IN, CoverError, cover_geometry, padded_page_count,
)

SIZE_TOLERANCE_PT = 0.02
EDGE_TOLERANCE_PT = 0.01


def _spans(page) -> list[dict]:
    out = []
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block["lines"]:
            for span in line["spans"]:
                if span["text"].strip():
                    out.append(span)
    return out


def _flat(page, rect: pymupdf.Rect, dpi: int = 144) -> bool:
    """True when `rect` renders as a single colour."""
    pix = page.get_pixmap(clip=rect, dpi=dpi, alpha=False)
    samples = pix.samples
    n = pix.n
    first = samples[:n]
    return all(samples[i:i + n] == first for i in range(0, len(samples), n))


def check_cover(pdf: Path, pages: int, trim: str = DEFAULT_TRIM, paper: str = "white",
                spine_text_min_pages: int = DEFAULT_SPINE_TEXT_MIN_PAGES) -> dict:
    """The JSON-ready report for `pdf`; `report["passed"]` is False on any
    error finding. `pages` may be odd; it is padded as KDP pads it."""
    pdf = Path(pdf)
    padded, was_padded = padded_page_count(pages)
    g = cover_geometry(padded, trim=trim, paper=paper,
                       spine_text_min_pages=spine_text_min_pages)
    findings: list[dict] = []

    def add(check, severity, message):
        findings.append({"check": check, "severity": severity, "message": message})

    from casebook.kdp import page_count_problem
    problem = page_count_problem(pages, trim, paper)
    if problem:
        add("interior-pages", "error", problem)

    measured: dict = {}
    with pymupdf.open(pdf) as doc:
        measured["page_count"] = len(doc)
        if len(doc) != 1:
            add("page-count", "error", f"cover has {len(doc)} pages; it must have exactly one")
        page = doc[0]
        size = [page.rect.width, page.rect.height]
        measured["page_size_pt"] = [round(v, 4) for v in size]
        want = [g.sheet_width_pt, g.sheet_height_pt]
        if any(abs(a - b) > SIZE_TOLERANCE_PT for a, b in zip(size, want)):
            add("page-size", "error",
                f"page is {size[0]:.3f} x {size[1]:.3f} pt; the {g.trim} {g.paper}-paper wrap "
                f"for {g.pages} pages is {want[0]:.3f} x {want[1]:.3f} pt")

        fonts = doc.get_page_fonts(0)
        unembedded = [f[3] for f in fonts if f[1] in ("n/a", "")]
        measured["fonts"] = len(fonts)
        if unembedded:
            add("fonts-embedded", "error", f"fonts not embedded: {', '.join(sorted(set(unembedded)))}")

        spans = _spans(page)
        measured["text_spans"] = len(spans)
        if spans:
            smallest = min(spans, key=lambda s: s["size"])
            measured["min_text_pt"] = round(smallest["size"], 3)
            if smallest["size"] < MIN_TEXT_PT - 1e-6:
                add("min-text-size", "error",
                    f"text at {smallest['size']:.2f} pt (minimum {MIN_TEXT_PT:g} pt): "
                    f"{smallest['text'][:40]!r}")
        else:
            measured["min_text_pt"] = None

        safe = SAFE_IN * 72
        top, bottom = g.trim_top_pt + safe, g.trim_bottom_pt - safe
        back_box = (g.back_left_pt + safe, top, g.spine_left_pt - safe, bottom)
        front_box = (g.front_left_pt + safe, top, g.front_left_pt + g.trim_width_in * 72 - safe, bottom)
        spine_spans, min_fold = [], None
        for span in spans:
            x0, y0, x1, y1 = span["bbox"]
            centre = (x0 + x1) / 2
            if g.spine_left_pt <= centre <= g.spine_right_pt:
                spine_spans.append(span)
                fold = min(x0 - g.spine_left_pt, g.spine_right_pt - x1)
                min_fold = fold if min_fold is None else min(min_fold, fold)
                if fold < SPINE_FOLD_MIN_IN * 72 - EDGE_TOLERANCE_PT:
                    add("spine-clearance", "error",
                        f"spine text {fold / 72:.4f} in from a fold (minimum "
                        f"{SPINE_FOLD_MIN_IN} in): {span['text'][:40]!r}")
                if y0 < top - EDGE_TOLERANCE_PT or y1 > bottom + EDGE_TOLERANCE_PT:
                    add("spine-clearance", "error",
                        f"spine text within {SAFE_IN} in of the top or bottom trim: "
                        f"{span['text'][:40]!r}")
                continue
            box = back_box if centre < g.spine_left_pt else front_box
            if (x0 < box[0] - EDGE_TOLERANCE_PT or y0 < box[1] - EDGE_TOLERANCE_PT
                    or x1 > box[2] + EDGE_TOLERANCE_PT or y1 > box[3] + EDGE_TOLERANCE_PT):
                add("live-area", "error",
                    f"text less than {SAFE_IN} in inside the trim or fold at "
                    f"({x0:.1f}, {y0:.1f}, {x1:.1f}, {y1:.1f}) pt: {span['text'][:40]!r}")
        measured["spine_text_spans"] = len(spine_spans)
        measured["spine_text_min_fold_clearance_in"] = (
            round(min_fold / 72, 4) if min_fold is not None else None)
        if min_fold is not None and SPINE_FOLD_MIN_IN * 72 <= min_fold < SPINE_FOLD_PREFERRED_IN * 72:
            add("spine-clearance", "warning",
                f"spine text {min_fold / 72:.4f} in from a fold; {SPINE_FOLD_PREFERRED_IN} in "
                f"is preferred")
        if spine_spans and not g.spine_text_allowed:
            add("spine-text-threshold", "error",
                f"spine text on a {g.pages}-page book; spine text needs at least "
                f"{g.spine_text_min_pages} pages")

        barcode = pymupdf.Rect(g.barcode_rect_pt)
        intruders = [s for s in spans if pymupdf.Rect(s["bbox"]).intersects(barcode)]
        for span in intruders:
            add("barcode-reserve", "error",
                f"text inside the barcode reserve: {span['text'][:40]!r}")
        inner = pymupdf.Rect(barcode.x0 + 1, barcode.y0 + 1, barcode.x1 - 1, barcode.y1 - 1)
        flat = _flat(page, inner)
        measured["barcode_reserve_flat"] = flat
        if not flat and not intruders:
            add("barcode-reserve", "error",
                "something is drawn inside the barcode reserve (it does not render as one colour)")

        links = page.get_links()
        annots = list(page.annots() or [])
        if links or annots or doc.embfile_count():
            add("annotations", "error",
                f"{len(links)} link(s), {len(annots)} annotation(s), "
                f"{doc.embfile_count()} embedded file(s); the cover must have none")
        if doc.get_xml_metadata() or any(v for k, v in doc.metadata.items()
                                         if k not in ("format", "encryption") and v):
            add("metadata", "warning", "the PDF carries document metadata")

    report = {
        "file": pdf.name,
        "sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
        "geometry": g.as_dict(),
        "measured": measured,
        "findings": findings,
        "passed": not any(f["severity"] == "error" for f in findings),
    }
    if was_padded:
        report["pages_padded_from"] = pages
    return report


def write_report(report: dict, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + "\n")
    return path


__all__ = ["check_cover", "write_report", "CoverError"]
