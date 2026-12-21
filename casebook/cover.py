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
        "spine_text_min_pages": block.get("spine_text_min_pages", DEFAULT_SPINE_TEXT_MIN_PAGES),
    }
