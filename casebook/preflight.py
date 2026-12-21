"""KDP preflight for a print interior PDF (paperback, no bleed).

`kdp_preflight(pdf, page_map=None, trim=None, paper="white")` returns
Findings; any "error" fails the preflight. `trim` is the editorial layout
option ("7x10", "8x10", "8.5x11"); without it, the page map's recorded trim,
else 7 x 10. `paper` ("white" or "cream") selects KDP's page-count limit.
Checks, each its own `check` name:

- page-size: every page at the trim (504 x 720 pt for 7 x 10);
- font-embedding: every font embedded;
- min-font-size: no text smaller than 7 pt;
- annotations: no annotations, widgets or links;
- outline: no bookmarks;
- metadata: empty document info and no XMP;
- folio-parity: a printed folio (head or foot band) is odd on a right-hand
  (odd physical) page and even on a left-hand one;
- image-resolution: every placed image at least 300 dpi at its placed size;
- stroke-weight: no drawn line thinner than 0.75 pt;
- page-count: within KDP's black-ink paperback range for the trim and paper
  (casebook/kdp.py; 24 to 828 on white at 7 x 10, odd counts checked as KDP
  pads them; `paper` defaults to white) (error), above 550 a warning (the
  hardcover ceiling);
- blank-page: a page with nothing on it is allowed only as a left-hand page
  immediately before a right-hand opener. With a page map (the volume
  build's `page-map.json`, found beside the PDF when not passed) the
  openers are the mapped ones (part openers, the back-matter opener, the
  title page and half-titles); without one, a blank must at least be a
  left-hand page followed by a page with content. A page with nothing in
  its text block but a running head, folio or draft line is an error;
- todo-metadata: no page prints "TODO-METADATA" or the legacy "TODO-POLK"
  (unsupplied volume metadata);
- apparatus-unplaced: with a page map from a volume with apparatus, every
  table-of-cases entry and index heading or subentry that has locations
  prints at least one page.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from casebook.editorial import trim_geometry
from casebook.kdp import page_count_problem
from casebook.verify import Finding

DEFAULT_TRIM = "7x10"
MIN_SIZE = 7.0
MIN_DPI = 300
MIN_STROKE = 0.75
PAGES_HARDCOVER = 550
_ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}


def _roman_value(token: str) -> int | None:
    if not re.fullmatch(r"[ivxlcdm]+", token):
        return None
    total = 0
    for a, b in zip(token, token[1:] + " "):
        value = _ROMAN[a]
        total += -value if b != " " and _ROMAN[b] > value else value
    return total


def _folio_value(token: str) -> int | None:
    if re.fullmatch(r"\d{1,4}", token):
        return int(token)
    return _roman_value(token)


def _load_map(pdf: Path, page_map):
    if isinstance(page_map, dict):
        return page_map
    if page_map is not None:
        return json.loads(Path(page_map).read_text())
    for candidate in (pdf.with_name(pdf.stem + ".page-map.json"), pdf.parent / "page-map.json"):
        if candidate.is_file():
            data = json.loads(candidate.read_text())
            if data.get("pdf") in (None, pdf.name):
                return data
    return None


def _folios(page, band: float) -> list[int]:
    """Folio numbers printed in the head or foot band: a band line that is
    a number by itself, or the first or last word of a running head."""
    height = page.rect.height
    values = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(s["text"] for s in line["spans"]).strip()
            cy = (line["bbox"][1] + line["bbox"][3]) / 2
            if not text or band <= cy <= height - band:
                continue
            tokens = text.split()
            for token in {tokens[0], tokens[-1]}:
                value = _folio_value(token)
                if value is not None:
                    values.append(value)
    return values


def _is_blank(page) -> bool:
    return not page.get_text().strip() and not page.get_images() and not page.get_drawings()


def _body_empty(page, band: float) -> bool:
    """Nothing inside the text block (between the head and foot bands)."""
    import pymupdf
    height = page.rect.height
    body = pymupdf.Rect(0, band, page.rect.width, height - band)
    if page.get_text(clip=body).strip():
        return False
    if any(pymupdf.Rect(i["bbox"]).intersects(body) for i in page.get_image_info()):
        return False
    return not any(pymupdf.Rect(d["rect"]).intersects(body) for d in page.get_drawings())


def kdp_preflight(pdf: Path, page_map: dict | Path | None = None,
                  trim: str | None = None, paper: str = "white") -> list[Finding]:
    import pymupdf

    from casebook.volume import TODO_MARKS

    pdf = Path(pdf)
    page_map = _load_map(pdf, page_map)
    trim = trim or (page_map or {}).get("trim") or DEFAULT_TRIM
    geometry = trim_geometry(trim)
    size = (geometry.width, geometry.height)
    band = geometry.top           # the head and foot bands are the top and bottom margins
    findings: list[Finding] = []

    def add(check: str, message: str, severity: str = "error") -> None:
        findings.append(Finding(check, severity, message))

    with pymupdf.open(pdf) as doc:
        n = len(doc)
        problem = page_count_problem(n, trim, paper)
        if problem:
            add("page-count", problem)
        elif n > PAGES_HARDCOVER:
            add("page-count", f"{n} pages, above the {PAGES_HARDCOVER}-page hardcover ceiling",
                "warning")
        if doc.get_toc():
            add("outline", f"the PDF has {len(doc.get_toc())} bookmarks")
        info = {k: v for k, v in (doc.metadata or {}).items()
                if v and k not in ("format", "encryption")}
        if info or (doc.get_xml_metadata() or "").strip():
            add("metadata", f"document metadata present: {sorted(info) or ['XMP']}")

        openers = None
        if page_map is not None:
            openers = {o["page"] for o in page_map.get("openers", [])}
        unembedded: set[str] = set()
        todo_pages = []
        for index, page in enumerate(doc):
            p = index + 1
            w, h = page.rect.width, page.rect.height
            if abs(w - size[0]) > 0.5 or abs(h - size[1]) > 0.5:
                add("page-size", f"page {p} is {w:.1f} x {h:.1f} pt, not {size[0]} x {size[1]}")
            for font in page.get_fonts(full=True):
                if font[1] == "n/a":
                    unembedded.add(font[3])
            small = []
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    for span in line["spans"]:
                        if span["text"].strip() and span["size"] < MIN_SIZE - 0.05:
                            small.append(f"{span['size']:.1f} pt {span['text'].strip()[:30]!r}")
            if small:
                add("min-font-size", f"page {p}: text below {MIN_SIZE:g} pt: {', '.join(small[:3])}")
            annots = list(page.annots()) + list(page.widgets())
            links = page.get_links()
            if annots or links:
                add("annotations", f"page {p}: {len(annots)} annotations, {len(links)} links")
            for folio in _folios(page, band):
                if folio % 2 != p % 2:
                    side = "right" if p % 2 else "left"
                    add("folio-parity", f"page {p} ({side}-hand) prints folio {folio}")
            for info in page.get_image_info():
                x0, y0, x1, y1 = info["bbox"]
                if x1 - x0 <= 0 or y1 - y0 <= 0:
                    continue
                dpi = min(info["width"] / ((x1 - x0) / 72), info["height"] / ((y1 - y0) / 72))
                if dpi < MIN_DPI - 0.5:
                    add("image-resolution",
                        f"page {p}: a {info['width']} x {info['height']} px image placed at "
                        f"{x1 - x0:.0f} x {y1 - y0:.0f} pt is {dpi:.0f} dpi (< {MIN_DPI})")
            thin = [d["width"] for d in page.get_drawings()
                    if d.get("width") is not None and d["type"] in ("s", "fs")
                    and d["width"] < MIN_STROKE - 0.01]
            if thin:
                add("stroke-weight", f"page {p}: {len(thin)} lines thinner than {MIN_STROKE} pt "
                                     f"(thinnest {min(thin):.2f} pt)")
            text = page.get_text()
            if any(mark in text for mark in TODO_MARKS):
                todo_pages.append(p)
            if not _is_blank(page) and _body_empty(page, band):
                add("blank-page", f"page {p} has no content but carries a running head, "
                                  "folio or draft line")
            elif _is_blank(page):
                nxt = p + 1 if p < n else None
                if openers is not None:
                    ok = p % 2 == 0 and nxt in openers
                else:
                    ok = p % 2 == 0 and nxt is not None and nxt % 2 == 1 and not _is_blank(doc[p])
                if not ok:
                    add("blank-page", f"page {p} is blank but is not a left-hand page "
                                      "immediately before a right-hand opener")
        if unembedded:
            add("font-embedding", f"fonts not embedded: {', '.join(sorted(unembedded))}")
        if page_map is not None:
            for key, title in (("table_of_cases", "table of cases"), ("index", "index")):
                missing = (page_map.get(key) or {}).get("unplaced") or []
                if missing:
                    add("apparatus-unplaced",
                        f"{len(missing)} {title} item(s) print with no page: "
                        + "; ".join(missing[:10]) + (" ..." if len(missing) > 10 else ""))
        if todo_pages:
            add("todo-metadata", f"TODO metadata placeholder printed on page(s) {', '.join(map(str, todo_pages))}: "
                             "supply the volume metadata before printing")
    return findings
