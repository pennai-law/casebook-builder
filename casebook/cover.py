"""`casebook cover`: a KDP paperback cover wrap (back + spine + front, one
PDF page) built from a manifest's `cover:` block and checked before it is
written.

Geometry follows KDP's published paperback formula: 0.125 in bleed on every
outer edge, spine = pages x 0.002252 in (white paper) or x 0.0025 in
(cream), sheet = 2 x trim width + spine + 0.25 in by trim height + 0.25 in.
KDP rounds an odd page count up to the next even number, so the cover uses
the padded count.

The layout itself is casebook/typst/cover.typ; this module resolves the
content, computes the geometry, compiles, strips metadata, renders the
preview and runs casebook/cover_check.py on the result.
"""
from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

BLEED_IN = 0.125
SAFE_IN = 0.375                 # every text item at least this far inside the trim
SPINE_FOLD_MIN_IN = 0.0625      # KDP's minimum spine-text clearance from each fold
SPINE_FOLD_PREFERRED_IN = 0.125  # what the approved covers use, when the spine allows
BARCODE_IN = (2.0, 1.2)         # KDP barcode area, back cover lower right
MIN_TEXT_PT = 7.0
# KDP: "We only print spine text on books with more than 79 pages"
# (Paperback Submission Guidelines, G201857950, read 2026-12-21). Another
# KDP page (G201953020) says "at least 79 pages"; the stricter reading wins.
DEFAULT_SPINE_TEXT_MIN_PAGES = 80
SPINE_PER_PAGE_IN = {"white": 0.002252, "cream": 0.0025}
TRIMS_IN = {"7x10": (7.0, 10.0), "8x10": (8.0, 10.0), "6x9": (6.0, 9.0),
            "8.5x11": (8.5, 11.0)}
DEFAULT_TRIM = "7x10"
DEFAULT_COLORS = {"background": "#132b42", "text": "#f2ecdb", "accent": "#d5b986"}
DEFAULT_MARK_URL = "pennai.law/casebook"
DEFAULT_MARK_LINE = "Created by the Penn Carey Law AI Project"
MARK_NAME = "Casebook Builder"
COVER_TYP = Path(__file__).resolve().parent / "typst" / "cover.typ"
ICON = Path(__file__).resolve().parent / "assets" / "casebook-builder-icon-mono.svg"
PREVIEW_DPI = 100


class CoverError(ValueError):
    """The cover cannot be built as asked (bad trim, paper, page count,
    manifest, or a failed check)."""


def check_page_range(pages: int, trim: str = DEFAULT_TRIM, paper: str = "white") -> None:
    """Refuse a cover for a count KDP will not print at this trim and paper
    (casebook/kdp.py, the limits casebook/preflight.py also uses; the odd
    count is checked as KDP pads it) rather than check a wrap nobody can
    print."""
    from casebook.kdp import page_count_problem
    if trim not in TRIMS_IN:
        raise CoverError(f"unknown trim {trim!r}; choose from {', '.join(TRIMS_IN)}")
    if paper not in SPINE_PER_PAGE_IN:
        raise CoverError(f"unknown paper {paper!r}; choose white or cream")
    problem = page_count_problem(pages, trim, paper)
    if problem:
        raise CoverError(f"{problem}; no printable cover exists for it")


def padded_page_count(pages: int) -> tuple[int, bool]:
    """(the count KDP prints, whether a blank page was added)."""
    if pages < 1:
        raise CoverError(f"page count must be positive, got {pages}")
    return (pages + 1, True) if pages % 2 else (pages, False)


@dataclass(frozen=True)
class CoverGeometry:
    pages: int
    trim: str
    paper: str
    trim_width_in: float
    trim_height_in: float
    spine_in: float
    sheet_width_in: float
    sheet_height_in: float
    spine_text_min_pages: int

    # Positions in PDF points from the sheet's top-left corner.
    @property
    def sheet_width_pt(self) -> float:
        return self.sheet_width_in * 72

    @property
    def sheet_height_pt(self) -> float:
        return self.sheet_height_in * 72

    @property
    def back_left_pt(self) -> float:
        return BLEED_IN * 72

    @property
    def spine_left_pt(self) -> float:
        return (BLEED_IN + self.trim_width_in) * 72

    @property
    def spine_right_pt(self) -> float:
        return self.spine_left_pt + self.spine_in * 72

    @property
    def front_left_pt(self) -> float:
        return self.spine_right_pt

    @property
    def trim_top_pt(self) -> float:
        return BLEED_IN * 72

    @property
    def trim_bottom_pt(self) -> float:
        return (BLEED_IN + self.trim_height_in) * 72

    @property
    def barcode_rect_pt(self) -> tuple[float, float, float, float]:
        """(x0, y0, x1, y1) of the barcode reserve: lower right of the back
        cover, inside the safe area."""
        x1 = self.spine_left_pt - SAFE_IN * 72
        y1 = self.trim_bottom_pt - SAFE_IN * 72
        return (x1 - BARCODE_IN[0] * 72, y1 - BARCODE_IN[1] * 72, x1, y1)

    @property
    def spine_text_allowed(self) -> bool:
        return self.pages >= self.spine_text_min_pages

    def as_dict(self) -> dict:
        d = asdict(self)
        d.update(sheet_width_pt=round(self.sheet_width_pt, 4),
                 sheet_height_pt=round(self.sheet_height_pt, 4),
                 spine_left_pt=round(self.spine_left_pt, 4),
                 spine_right_pt=round(self.spine_right_pt, 4),
                 barcode_rect_pt=[round(v, 4) for v in self.barcode_rect_pt],
                 spine_text_allowed=self.spine_text_allowed)
        return d


def cover_geometry(pages: int, trim: str = DEFAULT_TRIM, paper: str = "white",
                   spine_text_min_pages: int = DEFAULT_SPINE_TEXT_MIN_PAGES) -> CoverGeometry:
    """The wrap for `pages` (already the even KDP count)."""
    if trim not in TRIMS_IN:
        raise CoverError(f"unknown trim {trim!r}; choose from {', '.join(TRIMS_IN)}")
    if paper not in SPINE_PER_PAGE_IN:
        raise CoverError(f"unknown paper {paper!r}; choose white or cream")
    if pages < 1 or pages % 2:
        raise CoverError(f"page count must be the even KDP count, got {pages}")
    width, height = TRIMS_IN[trim]
    spine = pages * SPINE_PER_PAGE_IN[paper]
    return CoverGeometry(pages=pages, trim=trim, paper=paper, trim_width_in=width,
                         trim_height_in=height, spine_in=spine,
                         sheet_width_in=2 * width + spine + 2 * BLEED_IN,
                         sheet_height_in=height + 2 * BLEED_IN,
                         spine_text_min_pages=spine_text_min_pages)


# ---------------------------------------------------------------- content

ART_SUFFIXES = (".svg", ".pdf", ".png", ".jpg", ".jpeg")


def _load_manifest(path: Path) -> dict:
    """A volume or a unit manifest, schema-validated (which validates its
    `cover:` block too)."""
    from casebook.build import load_unit
    from casebook.volume import load_volume
    raw = yaml.safe_load(Path(path).read_bytes())
    if isinstance(raw, dict) and "parts" in raw:
        return load_volume(path)
    return load_unit(path)


def _markup(markdown: str, base: Path) -> list[str]:
    """Markdown paragraphs as Typst markup, one string per paragraph."""
    from casebook.typst.convert import markdown_to_typst
    typst = markdown_to_typst(markdown.strip(), base)
    return [p.strip() for p in typst.split("\n\n") if p.strip()]


def _mark(manifest: dict, block: dict) -> dict | None:
    credit = manifest.get("credit", {})
    if credit is False or block.get("mark") is False:
        return None
    if "text" in credit:
        line, name = credit["text"], None
    else:
        line, name = DEFAULT_MARK_LINE, MARK_NAME
    url = DEFAULT_MARK_URL
    if "url" in credit:
        url = credit["url"].split("://", 1)[-1].rstrip("/")
    if credit.get("show_url", True) is False:
        url = None      # as on the copyright page: the text without the URL
    return {"icon": credit.get("icon", True), "line": line, "name": name, "url": url}


def resolve_cover(manifest_path: Path) -> dict:
    """Everything the cover template prints, from the manifest's `cover:`
    block with the manifest's own fields as fallbacks."""
    from casebook.editorial import resolve
    manifest_path = Path(manifest_path)
    manifest = _load_manifest(manifest_path)
    block = manifest.get("cover", {})
    base = manifest_path.resolve().parent

    title = block.get("title", manifest["title"])
    title_lines = [title] if isinstance(title, str) else list(title)
    label = manifest.get("volume_label", "")
    head, _, tail = label.partition(" — ")
    volume = block.get("volume", head or None)
    subtitle = block.get("subtitle", tail or None)

    art = block.get("front_art")
    front_art = None
    if art is not None:
        art = {"path": art} if isinstance(art, str) else art
        path = (base / art["path"]).resolve()
        if not path.is_file():
            raise CoverError(f"cover.front_art: no such file {path}")
        if path.suffix.lower() not in ART_SUFFIXES:
            raise CoverError(f"cover.front_art: {path.name} is not SVG, PDF, PNG or JPEG")
        front_art = {"path": path, "caption": art.get("caption")}

    series = block.get("series", {})
    return {
        "title_lines": title_lines,
        "title": " ".join(title_lines),
        "volume": volume,
        "subtitle": subtitle,
        "author": block.get("author", manifest.get("author")),
        "author_bio": "\n\n".join(_markup(block["author_bio"], base)) if "author_bio" in block else None,
        "back_paragraphs": _markup(block["back_text"], base) if "back_text" in block else [],
        "series": {"label": series.get("label"), "other_volumes": series.get("other_volumes", [])},
        "edition": block.get("edition", manifest.get("edition")),
        "institution": block.get("institution", manifest.get("institution")),
        "colors": {**DEFAULT_COLORS, **block.get("colors", {})},
        "front_art": front_art,
        "mark": _mark(manifest, block),
        "trim": block.get("trim") or resolve(manifest.get("editorial")).trim,
        "cover_trim": block.get("trim"),
        "spine_text_min_pages": block.get("spine_text_min_pages", DEFAULT_SPINE_TEXT_MIN_PAGES),
    }


# ------------------------------------------------------------------ build

SIDE_MARGIN_IN = 0.6
TOP_MARGIN_IN = 0.52
FRONT_BOTTOM_MARGIN_IN = 0.6
BACK_BOTTOM_MARGIN_IN = SAFE_IN + 0.005   # the lockup sits on the safe-area line
SPINE_END_IN = 0.5                        # spine text kept this far from top and bottom trim
SPINE_ICON_IN = 0.30
SPINE_ICON_MIN_IN = 0.15
SPINE_ICON_BOTTOM_IN = 0.40
SPINE_ICON_GAP_IN = 0.25


def _icon_svg(color: str) -> str:
    """The mono Casebook Builder mark in `color`, its view box tightened to
    the outline (as on the approved covers)."""
    svg = ICON.read_text()
    return (svg.replace('width="64" height="64" viewBox="0 0 64 64"',
                        'width="56" height="58" viewBox="4 3 56 58"')
               .replace("#000000", color))


def cover_data(content: dict, g: CoverGeometry) -> dict:
    """data.json for cover.typ (points from the sheet's top-left)."""
    mark = content["mark"]
    icon_in = 0.0
    if mark and mark["icon"]:
        icon_in = min(SPINE_ICON_IN, g.spine_in - 2 * SPINE_FOLD_PREFERRED_IN)
        if icon_in < SPINE_ICON_MIN_IN:
            icon_in = 0.0
    spine_bottom_in = SPINE_END_IN
    if icon_in:
        spine_bottom_in = max(SPINE_END_IN, SPINE_ICON_BOTTOM_IN + icon_in + SPINE_ICON_GAP_IN)
    art = content["front_art"]
    return {
        "geometry": {"bleed": BLEED_IN * 72, "trim_width": g.trim_width_in * 72,
                     "trim_height": g.trim_height_in * 72, "spine": g.spine_in * 72,
                     "sheet_width": g.sheet_width_pt, "sheet_height": g.sheet_height_pt},
        "margins": {"side": SIDE_MARGIN_IN * 72, "top": TOP_MARGIN_IN * 72,
                    "bottom": BACK_BOTTOM_MARGIN_IN * 72,
                    "front_bottom": FRONT_BOTTOM_MARGIN_IN * 72},
        "barcode": list(g.barcode_rect_pt),
        "scale": min(g.trim_width_in / 7, g.trim_height_in / 10),
        "colors": content["colors"],
        "title_lines": content["title_lines"], "title": content["title"],
        "volume": content["volume"], "subtitle": content["subtitle"],
        "author": content["author"], "author_bio": content["author_bio"],
        "back_paragraphs": content["back_paragraphs"], "series": content["series"],
        "edition": content["edition"], "institution": content["institution"],
        "front_art": ({"file": "art" + art["path"].suffix.lower(), "caption": art["caption"]}
                      if art else None),
        "mark": ({"icon": "icon.svg" if mark["icon"] else None, "line": mark["line"],
                  "name": mark["name"], "url": mark["url"]} if mark else None),
        "spine": {"show": g.spine_text_allowed, "top": SPINE_END_IN * 72,
                  "bottom": spine_bottom_in * 72,
                  "clear_preferred": SPINE_FOLD_PREFERRED_IN * 72,
                  "clear_min": SPINE_FOLD_MIN_IN * 72 + 0.5,  # half a point of margin over the check
                  "icon_size": icon_in * 72, "icon_bottom": SPINE_ICON_BOTTOM_IN * 72},
    }


def page_count_from_pdf(pdf: Path) -> int:
    import pymupdf
    with pymupdf.open(pdf) as doc:
        return len(doc)


TRIM_TOLERANCE_PT = 1.0


def trim_from_pdf(pdf: Path) -> str:
    """The supported trim whose size every page of the interior PDF has.
    Raises CoverError when the pages differ in size or match no trim."""
    import pymupdf
    with pymupdf.open(pdf) as doc:
        sizes = {(round(p.rect.width, 1), round(p.rect.height, 1)) for p in doc}
    if not sizes:
        raise CoverError(f"{pdf} has no pages")
    if len(sizes) > 1:
        listed = ", ".join(f"{w:g} x {h:g} pt" for w, h in sorted(sizes))
        raise CoverError(f"{pdf} mixes page sizes ({listed}); a print interior has one trim")
    width, height = sizes.pop()
    for name, (tw, th) in TRIMS_IN.items():
        if abs(width - tw * 72) <= TRIM_TOLERANCE_PT and abs(height - th * 72) <= TRIM_TOLERANCE_PT:
            return name
    raise CoverError(f"{pdf} pages are {width:g} x {height:g} pt, which matches no supported "
                     f"trim ({', '.join(TRIMS_IN)})")


def _strip_metadata(raw: Path, out: Path) -> None:
    """Write `raw` to `out` with no document metadata (as the approved
    covers' prepare-kdp-cover.py does), checking the visible page is
    unchanged."""
    import pymupdf
    with pymupdf.open(raw) as doc:
        text = doc[0].get_text()
        pixels = doc[0].get_pixmap(dpi=72, alpha=False).samples
        doc.set_metadata({})
        doc.del_xml_metadata()
        doc.save(out, garbage=4, deflate=True)
    with pymupdf.open(out) as doc:
        if doc[0].get_text() != text or doc[0].get_pixmap(dpi=72, alpha=False).samples != pixels:
            raise CoverError("removing the PDF metadata changed the cover")


def _resolve_trim(content: dict, trim: str | None, interior_trim: str | None) -> str:
    """--trim, else the measured interior trim, else cover.trim, else the
    editorial layout trim. A measured trim that disagrees with --trim or an
    explicit cover.trim is an error: the wrap would not fit the book."""
    if interior_trim is None:
        return trim or content["trim"]
    if trim is not None and trim != interior_trim:
        raise CoverError(f"--trim {trim} conflicts with the interior PDF, which is "
                         f"{interior_trim}")
    if content.get("cover_trim") and content["cover_trim"] != interior_trim:
        raise CoverError(f"cover.trim {content['cover_trim']} conflicts with the interior PDF, "
                         f"which is {interior_trim}")
    return interior_trim


FAILED_NAMES = {"cover.pdf": "cover.failed.pdf",
                "cover-preview.png": "cover-preview.failed.png",
                "cover-check.json": "cover-check.failed.json"}


def build_cover(manifest_path: Path, out_dir: Path, *, pages: int, paper: str = "white",
                trim: str | None = None, spine_text_min_pages: int | None = None,
                interior_trim: str | None = None) -> dict:
    """Build and check a cover in a scratch directory, then write
    <out_dir>/cover.pdf, cover-preview.png and cover-check.json only if it
    passes. A failed candidate is kept as cover.failed.pdf,
    cover-preview.failed.png and cover-check.failed.json, and any earlier
    passing cover is left in place. Returns the check report (with `notes`
    for the operator). Raises CoverError when the cover fails a check.

    `interior_trim` is the trim measured from the interior PDF
    (`trim_from_pdf`); it becomes the default and must agree with `trim`
    and with an explicit cover.trim."""
    import pymupdf

    from casebook.cover_check import check_cover, write_report
    from casebook.typst.toolchain import compile_typst

    content = resolve_cover(manifest_path)
    trim = _resolve_trim(content, trim, interior_trim)
    check_page_range(pages, trim, paper)
    min_pages = spine_text_min_pages or content["spine_text_min_pages"]
    padded, was_padded = padded_page_count(pages)
    g = cover_geometry(padded, trim=trim, paper=paper, spine_text_min_pages=min_pages)
    notes = []
    if was_padded:
        notes.append(f"{pages} pages is odd; KDP adds a blank page, so the cover is sized "
                     f"for {padded} pages")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="casebook-cover-") as tmp:
        build = Path(tmp)
        shutil.copyfile(COVER_TYP, build / "cover.typ")
        (build / "icon.svg").write_text(_icon_svg(content["colors"]["text"]))
        if content["front_art"]:
            art = content["front_art"]["path"]
            shutil.copyfile(art, build / ("art" + art.suffix.lower()))
        (build / "data.json").write_text(json.dumps(cover_data(content, g), indent=2))
        raw = build / "cover-raw.pdf"
        compile_typst(build / "cover.typ", raw, root=build)
        candidate = build / "cover.pdf"
        _strip_metadata(raw, candidate)
        with pymupdf.open(candidate) as doc:
            doc[0].get_pixmap(dpi=PREVIEW_DPI, alpha=False).save(build / "cover-preview.png")
        report = check_cover(candidate, pages=padded, trim=trim, paper=paper,
                             spine_text_min_pages=min_pages)
        if not g.spine_text_allowed:
            notes.append(f"no spine text: {padded} pages is below the {min_pages}-page minimum "
                         f"for spine text")
        elif not report["measured"]["spine_text_spans"]:
            notes.append(f"no spine text: the {g.spine_in:.4f} in spine is too narrow for the "
                         f"spine text at {MIN_TEXT_PT:g} pt")
        if interior_trim is not None:
            notes.append(f"trim {trim}, measured from the interior PDF")
        report["notes"] = notes
        report["manifest"] = str(Path(manifest_path).resolve())
        # The report names the file it describes as it will sit in out_dir:
        # a failed candidate is promoted as cover.failed.pdf, not cover.pdf.
        report["file"] = "cover.pdf" if report["passed"] else FAILED_NAMES["cover.pdf"]
        write_report(report, build / "cover-check.json")
        names = (FAILED_NAMES.items() if not report["passed"]
                 else ((n, n) for n in FAILED_NAMES))
        for src, dest in names:
            shutil.copyfile(build / src, out_dir / dest)
    if not report["passed"]:
        errors = [f"{f['check']}: {f['message']}" for f in report["findings"]
                  if f["severity"] == "error"]
        raise CoverError("cover failed its checks; the candidate is cover.failed.pdf and the "
                         "report cover-check.failed.json (any earlier cover.pdf is unchanged):\n  "
                         + "\n  ".join(errors))
    for stale in FAILED_NAMES.values():
        (out_dir / stale).unlink(missing_ok=True)
    return report
