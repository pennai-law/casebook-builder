#!/usr/bin/env python3
"""Typeset assembled casebook markdown as a PDF."""

from __future__ import annotations

import html
import re
from datetime import date
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import inch
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import (
    EmbeddedType1Face,
    Font,
    registerFont,
    registerFontFamily,
    registerTypeFace,
)
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    Image,
    KeepTogether,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)


class AltTextMissing(ValueError):
    """Raised when a figure has no alt text. Accessibility is not optional."""


FENCE_RE = re.compile(r"^:::(statute|claim)\s*(.*)$")
# A figure line: ``![alt](src)``, optionally with a title that is printed as
# the caption, and an attribute block for the source credit and width:
#
#     ![alt text](../figures/x.png "Printed caption"){width=0.6 credit="U.S. Patent No. 1, Fig. 1"}
#
# Without a title the alt text is printed as the caption (the original
# behaviour, kept for existing apparatus). An empty title (``""``) prints no
# caption at all -- the form a case-spec figure insert without a caption
# assembles to, matching a commercial casebook's uncaptioned patent drawings.
IMAGE_RE = re.compile(
    r'^!\[(?P<alt>[^\]]*)\]'
    r'\((?P<src>[^)"]+?)(?:\s+"(?P<title>[^"]*)")?\s*\)'
    r'(?:\{(?P<attrs>[^}]*)\})?\s*$'
)
_IMAGE_ATTR_RE = re.compile(r'(\w+)=(?:"([^"]*)"|(\S+))')
IMAGE_ATTRS = ("width", "credit")


def parse_image_attrs(attrs: str | None) -> dict:
    """Parse a figure line's ``{key=value key="quoted value"}`` block.

    Only ``width`` (a fraction of the text width, 0 < w <= 1) and ``credit``
    are recognised. Anything else -- an unknown key, a malformed pair, a bad
    width -- raises ValueError rather than being silently ignored, so a typo
    cannot quietly drop a credit line.
    """
    result: dict = {}
    if not attrs or not attrs.strip():
        return result
    rest = _IMAGE_ATTR_RE.sub("", attrs).strip()
    if rest:
        raise ValueError(f"figure attributes {attrs!r}: cannot parse {rest!r}")
    for key, quoted, bare in _IMAGE_ATTR_RE.findall(attrs):
        value = quoted if quoted or bare == "" else bare
        if key not in IMAGE_ATTRS:
            raise ValueError(
                f"figure attributes {attrs!r}: unknown key {key!r} "
                f"(expected one of {', '.join(IMAGE_ATTRS)})"
            )
        if key == "width":
            try:
                width = float(value)
            except ValueError:
                raise ValueError(f"figure width {value!r} is not a number") from None
            if not 0 < width <= 1:
                raise ValueError(
                    f"figure width {value!r} must be a fraction of the text "
                    f"width, greater than 0 and at most 1"
                )
            result["width"] = width
        else:
            if not value.strip():
                raise ValueError(f"figure attributes {attrs!r}: empty {key}")
            result[key] = value
    return result


def figure_caption(image: re.Match) -> str:
    """The caption render.py prints under a figure: the title if the line
    has one (possibly empty, meaning no caption), else the alt text."""
    title = image.group("title")
    return image.group("alt").strip() if title is None else title.strip()



# --- Page design ------------------------------------------------------------
#
# The default design follows the page conventions of a mid-market American
# law casebook (modelled on a commercial casebook, *a commercial casebook*): all-black ink, a
# Times-style serif set justified with a first-line indent and no space
# between paragraphs, sans-serif case captions over a full-width rule,
# bold-italic section heads, and mirrored running heads with the folio at
# the outside top corner. Only typography and layout are borrowed; page
# design conventions are not anyone's expression.
#
# The trim stays 7.5 x 10 in. The measure (5.2 in) matches the model's, and
# with an 11/13.2 Termes body gives about the same characters per line as
# its wider 10.5-point face. The margins are symmetric (not mirrored) so a
# single frame serves every page -- verify.py clips extracted text to that
# frame, and a mirrored frame would need two clips.

PAGE_WIDTH = 7.5 * inch
PAGE_HEIGHT = 10 * inch
LEFT_MARGIN = 1.15 * inch
RIGHT_MARGIN = 1.15 * inch
TOP_MARGIN = 0.9 * inch
BOTTOM_MARGIN = 0.75 * inch
# Baseline of the running head, measured down from the top edge. Sits well
# above the frame so verify.py's body clip never picks it up.
RUNNING_HEAD_Y = PAGE_HEIGHT - 0.6 * inch

FRAME_WIDTH = PAGE_WIDTH - LEFT_MARGIN - RIGHT_MARGIN
FRAME_HEIGHT = PAGE_HEIGHT - TOP_MARGIN - BOTTOM_MARGIN
IMAGE_MAX_WIDTH = 4.5 * inch
# Reserve room below the image for its alt-text caption and spacing, and so a
# figure at the cap doesn't land exactly on the frame boundary.
IMAGE_HEIGHT_HEADROOM = 0.5 * inch
IMAGE_MAX_HEIGHT = FRAME_HEIGHT - IMAGE_HEIGHT_HEADROOM

# All black. No accent colour, no tinted boxes.
INK = colors.black

BODY_SIZE = 11
BODY_LEADING = 13.2
SMALL_SIZE = 10
SMALL_LEADING = 12
PARA_INDENT = 13
BLOCK_INDENT = 20
# Synthesised small capitals: TeX Gyre's small-cap glyphs are unreachable
# through WinAnsi, so lowercase-height capitals are set as full capitals at
# this fraction of the surrounding size.
SMALL_CAPS_RATIO = 0.8

SANS = "Helvetica"
SANS_BOLD = "Helvetica-Bold"
SANS_BOLD_ITALIC = "Helvetica-BoldOblique"

# Inside the package, not beside it: fonts declared as package data travel
# with a wheel, so a non-editable install can find them. `parent.parent`
# pointed at the repo root, which does not exist once installed.
# GUST-FONT-LICENSE.txt lives here too -- the licence has to travel with
# the fonts.
FONT_DIR = Path(__file__).parent / "fonts"


def register_fonts() -> None:
    # TeX Gyre Termes (a Times-style serif, GUST Font License) ships from
    # CTAN as OpenType/CFF or Type 1 (.pfb + .afm). ReportLab's TTFont
    # loader rejects CFF-outline OTF files outright ("postscript outlines
    # are not supported" -- verified against reportlab 4.4.10), so the four
    # faces are embedded as Type 1 via EmbeddedType1Face/Font, registered
    # under the "Casebook*" names the paragraph styles below expect. The
    # CTAN files are qtmr/qtmb/qtmri/qtmbi; they are shipped under GUST's
    # own release names (texgyretermes-*), unmodified.
    faces = {
        "Casebook": ("texgyretermes-regular.afm", "texgyretermes-regular.pfb"),
        "Casebook-Bold": ("texgyretermes-bold.afm", "texgyretermes-bold.pfb"),
        "Casebook-Italic": ("texgyretermes-italic.afm", "texgyretermes-italic.pfb"),
        "Casebook-BoldItalic": (
            "texgyretermes-bolditalic.afm",
            "texgyretermes-bolditalic.pfb",
        ),
    }
    missing = [
        str(FONT_DIR / fname)
        for afm, pfb in faces.values()
        for fname in (afm, pfb)
        if not (FONT_DIR / fname).exists()
    ]
    if missing:
        raise RuntimeError(
            "Redistributable fonts not installed: " + ", ".join(missing)
        )
    for name, (afm, pfb) in faces.items():
        face = EmbeddedType1Face(str(FONT_DIR / afm), str(FONT_DIR / pfb))
        registerTypeFace(face)
        registerFont(Font(name, face.name, "WinAnsiEncoding"))
    registerFontFamily(
        "Casebook",
        normal="Casebook",
        bold="Casebook-Bold",
        italic="Casebook-Italic",
        boldItalic="Casebook-BoldItalic",
    )


def build_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()

    def style(name: str, **kw) -> ParagraphStyle:
        kw.setdefault("parent", base["Normal"])
        kw.setdefault("textColor", INK)
        return ParagraphStyle(name, **kw)

    return {
        "cover_title": style(
            "CoverTitle",
            fontName="Casebook-Bold",
            fontSize=30,
            leading=35,
            alignment=TA_LEFT,
            spaceAfter=13,
        ),
        "cover_unit": style(
            "CoverUnit",
            fontName=SANS,
            fontSize=9,
            leading=12,
            alignment=TA_LEFT,
            spaceAfter=10,
        ),
        # Level-1 heading: "4.3 THE PHOSITA AND ANALOGOUS ART", bold italic
        # capitals, flush left.
        "topic": style(
            "Topic",
            fontName="Casebook-BoldItalic",
            fontSize=12.5,
            leading=15.5,
            alignment=TA_LEFT,
            spaceBefore=20,
            spaceAfter=9,
            keepWithNext=True,
        ),
        # Case caption: name in sans over a full-width rule, citation on its
        # own line beneath in smaller sans.
        "case": style(
            "Case",
            fontName=SANS,
            fontSize=12,
            leading=14.5,
            alignment=TA_LEFT,
            spaceBefore=18,
            spaceAfter=0,
            keepWithNext=True,
            allowWidows=0,
            allowOrphans=0,
        ),
        "case_cite": style(
            "CaseCite",
            fontName=SANS,
            fontSize=8.5,
            leading=10.5,
            alignment=TA_LEFT,
            leftIndent=PARA_INDENT,
            spaceBefore=0,
            spaceAfter=14,
            keepWithNext=True,
        ),
        # Level-2 heading that is not a case caption: bold italic, upper and
        # lower case, slightly indented.
        "doctrine": style(
            "Doctrine",
            fontName="Casebook-BoldItalic",
            fontSize=11,
            leading=14,
            alignment=TA_LEFT,
            leftIndent=PARA_INDENT,
            spaceBefore=12,
            spaceAfter=7,
            keepWithNext=True,
        ),
        "squib": style(
            "Squib",
            fontName="Casebook-BoldItalic",
            fontSize=BODY_SIZE,
            leading=BODY_LEADING,
            alignment=TA_LEFT,
            spaceBefore=8,
            spaceAfter=4,
            keepWithNext=True,
        ),
        # Level-3 and level-4 headings ("Notes on ...") in bold sans
        # capitals, as a casebook sets COMMENTS or NOTES AND QUESTIONS.
        "subhead": style(
            "Subhead",
            fontName=SANS_BOLD,
            fontSize=9.5,
            leading=12,
            alignment=TA_LEFT,
            spaceBefore=13,
            spaceAfter=6,
            keepWithNext=True,
        ),
        "body": style(
            "Body",
            fontName="Casebook",
            fontSize=BODY_SIZE,
            leading=BODY_LEADING,
            alignment=TA_JUSTIFY,
            firstLineIndent=PARA_INDENT,
            spaceAfter=0,
            allowWidows=0,
            allowOrphans=0,
            splitLongWords=True,
        ),
        "citation": style(
            "Citation",
            fontName="Casebook-Bold",
            fontSize=BODY_SIZE,
            leading=BODY_LEADING,
            alignment=TA_LEFT,
            firstLineIndent=0,
            spaceBefore=2,
            spaceAfter=2,
            keepWithNext=True,
        ),
        "quote": style(
            "Quote",
            fontName="Casebook",
            fontSize=SMALL_SIZE,
            leading=SMALL_LEADING,
            alignment=TA_JUSTIFY,
            leftIndent=BLOCK_INDENT,
            rightIndent=BLOCK_INDENT,
            firstLineIndent=0,
            spaceBefore=5,
            spaceAfter=6,
            allowWidows=0,
            allowOrphans=0,
        ),
        "footnote": style(
            "Footnote",
            fontName="Casebook",
            fontSize=8.5,
            leading=10.2,
            alignment=TA_JUSTIFY,
            firstLineIndent=PARA_INDENT,
            spaceBefore=1.5,
            spaceAfter=1.5,
            allowWidows=0,
            allowOrphans=0,
        ),
        "caption": style(
            "Caption",
            fontName="Casebook",
            fontSize=8.5,
            leading=10.2,
            alignment=TA_CENTER,
            spaceBefore=3,
            spaceAfter=9,
        ),
        "caption_over_credit": style(
            "CaptionOverCredit",
            fontName="Casebook",
            fontSize=8.5,
            leading=10.2,
            alignment=TA_CENTER,
            spaceBefore=3,
            spaceAfter=1,
        ),
        # A figure's source line ("U.S. Patent No. 2,627,798, Fig. 1"), below
        # the caption if there is one.
        "figure_credit": style(
            "FigureCredit",
            fontName="Casebook",
            fontSize=7.5,
            leading=9,
            alignment=TA_CENTER,
            spaceBefore=1,
            spaceAfter=9,
        ),
        "bullet": style(
            "Bullet",
            fontName="Casebook",
            fontSize=BODY_SIZE,
            leading=BODY_LEADING,
            alignment=TA_JUSTIFY,
            leftIndent=PARA_INDENT + 12,
            bulletIndent=PARA_INDENT,
            firstLineIndent=0,
            spaceAfter=1.5,
            allowWidows=0,
            allowOrphans=0,
        ),
        "table_cell": style(
            "TableCell",
            fontName="Casebook",
            fontSize=9,
            leading=11,
            alignment=TA_LEFT,
            firstLineIndent=0,
            splitLongWords=True,
        ),
        "table_head": style(
            "TableHead",
            fontName="Casebook-Bold",
            fontSize=9,
            leading=11,
            alignment=TA_LEFT,
            firstLineIndent=0,
        ),
        # Numbered paragraphs: set like a casebook's numbered notes -- the
        # number in bold at the paragraph indent, the text running back to
        # the margin.
        "question": style(
            "Question",
            fontName="Casebook",
            fontSize=BODY_SIZE,
            leading=BODY_LEADING,
            alignment=TA_JUSTIFY,
            leftIndent=0,
            firstLineIndent=PARA_INDENT,
            spaceBefore=2,
            spaceAfter=0,
            allowWidows=0,
            allowOrphans=0,
        ),
        "source": style(
            "Source",
            fontName="Casebook-Italic",
            fontSize=8.5,
            leading=10.2,
            alignment=TA_LEFT,
            firstLineIndent=0,
            spaceBefore=3,
            spaceAfter=5,
        ),
        # Statutes: an indented block quotation, no box or tint.
        "statute": style(
            "Statute",
            fontName="Casebook",
            fontSize=SMALL_SIZE,
            leading=SMALL_LEADING,
            alignment=TA_JUSTIFY,
            leftIndent=BLOCK_INDENT,
            rightIndent=BLOCK_INDENT,
            firstLineIndent=0,
            spaceBefore=0,
            spaceAfter=4,
        ),
        "statute_label": style(
            "StatuteLabel",
            fontName="Casebook-Bold",
            fontSize=SMALL_SIZE,
            leading=SMALL_LEADING,
            alignment=TA_LEFT,
            leftIndent=BLOCK_INDENT,
            rightIndent=BLOCK_INDENT,
            spaceBefore=9,
            spaceAfter=3,
            keepWithNext=True,
        ),
    }


STYLES = build_styles()


class LegalRule(Flowable):
    def __init__(self, color=INK, width=0.5, before=4, after=7):
        super().__init__()
        self.rule_color = color
        self.rule_width = width
        self.before = before
        self.after = after
        self.height = before + width + after

    def wrap(self, avail_width, avail_height):
        self.width = avail_width
        return avail_width, self.height

    def draw(self):
        self.canv.setStrokeColor(self.rule_color)
        self.canv.setLineWidth(self.rule_width)
        self.canv.line(0, self.after, self.width, self.after)


# --- Small capitals -----------------------------------------------------------

_CAPS_WORD_RE = re.compile(r"(?<![\w&;#])([A-Z])([A-Z\u2019'\-]+)(?![\w])")


def small_caps_markup(markup: str, size: float, limit: int | None = None) -> str:
    """Set each all-capitals word in already-built paragraph markup as small
    capitals: the first letter at full size, the rest at SMALL_CAPS_RATIO.
    Only words starting before `limit` (a character offset into `markup`)
    are touched. Tag names and attributes are lower case, so they never
    match. The letters are unchanged, so extracted text still reads
    "KENNEDY" -- what verify.py compares against."""
    small = round(size * SMALL_CAPS_RATIO, 2)

    def repl(match: re.Match[str]) -> str:
        if limit is not None and match.start() >= limit:
            return match.group(0)
        return f'{match.group(1)}<font size="{small}">{match.group(2)}</font>'

    return _CAPS_WORD_RE.sub(repl, markup)


def small_caps_text(text: str, size: float) -> str:
    """Paragraph markup for `text` in synthesised small capitals: capitals
    at full size, lower case raised to capitals at SMALL_CAPS_RATIO."""
    small = round(size * SMALL_CAPS_RATIO, 2)
    out: list[str] = []
    for run in re.findall(r"[a-z\u00df-\u00ff]+|[^a-z\u00df-\u00ff]+", text):
        if run[0].islower():
            out.append(f'<font size="{small}">{html.escape(run.upper(), quote=False)}</font>')
        else:
            out.append(html.escape(run, quote=False))
    return "".join(out)


# A judge line: "Justice KENNEDY delivered ...", "MR. JUSTICE CLARK ...",
# "LOURIE, Circuit Judge.", "Opinion for the court filed by Circuit Judge
# LOURIE ...". An optional leading star-page marker ("*264 ") is allowed.
JUDGE_LINE_RE = re.compile(
    r"^(?:\*\d+\s+)?(?:"
    r"(?:(?:MR|Mr)\.\s+)?(?:(?:CHIEF|Chief)\s+)?(?:JUSTICE|Justice)\s+[A-Z][A-Z\u2019'\-]+"
    r"|[A-Z][A-Z\u2019'\-. ]*[A-Z],\s+(?:(?:Chief|Circuit|District|Senior)\s+)*(?:Judge|Justice|J\.)"
    r"|(?:[A-Z][a-z]+\s+)?Opinion\s.{0,60}?filed\s+by\s"
    r")"
)


def is_judge_line(text: str) -> bool:
    return bool(JUDGE_LINE_RE.match(text))


# --- Case captions and part openers ----------------------------------------

# "Hotchkiss v. Greenwood, 52 U.S. (11 How.) 248 (1851)": the name, then a
# citation that starts with a volume number and a capitalised reporter and
# ends in a parenthetical carrying the year, optionally followed by further
# parentheticals ("(en banc)"). The name is matched lazily, so the split
# falls at the first ", <volume> <Reporter>".
CASE_HEADING_RE = re.compile(
    r"^(?P<name>.+?),\s+"
    r"(?P<cite>\d+\s+[A-Z].*?\(\s*[^()]*\d{4}\s*\)(?:\s*\([^()]*\))*)\s*$"
)

PART_HEADING_RE = re.compile(r"^Part\s+(?P<number>[\w.]+)\s*[\u2014\u2013-]+\s*(?P<title>.+)$")


def split_case_heading(text: str) -> tuple[str, str] | None:
    """(name, citation) for a case heading, or None if the heading carries
    no trailing citation. Shared with verify.py, which must expect the
    comma between the two to vanish from the page."""
    match = CASE_HEADING_RE.match(text.strip())
    if not match:
        return None
    return match.group("name").strip(), match.group("cite").strip()


def split_part_heading(text: str) -> tuple[str, str] | None:
    """("4", "Nonobviousness") for "Part 4 — Nonobviousness", else None.
    Shared with verify.py: the opener sets the number and the title on
    separate lines and drops the dash."""
    match = PART_HEADING_RE.match(text.strip())
    if not match:
        return None
    return match.group("number"), match.group("title").strip()


def running_part_title(title: str) -> str:
    """The verso running head: "Part 4. Nonobviousness"."""
    split = split_part_heading(title)
    if split:
        return f"Part {split[0]}. {split[1]}"
    return title


class SectionHeading(Paragraph):
    """A level-1 heading that records itself as the current section when
    drawn, for the recto running head."""

    def __init__(self, text, style, section_title: str = "", **kw):
        super().__init__(text, style, **kw)
        self.section_title = section_title

    def draw(self):
        self.canv._casebook_section = self.section_title
        super().draw()


class PartOpener(Flowable):
    """A part's opening display: a rule running in from the left margin to
    "PART 4" set at the right, and beneath it the part title in large small
    capitals. Marks its page so the running head is suppressed there."""

    LABEL_SIZE = 22
    TITLE_SIZE = 30
    GAP = 4

    def __init__(self, number: str, title: str):
        super().__init__()
        self.number = number
        self.title = title
        self.heading = Paragraph(
            small_caps_text(title, self.TITLE_SIZE),
            ParagraphStyle(
                "PartTitle",
                fontName="Casebook",
                fontSize=self.TITLE_SIZE,
                leading=self.TITLE_SIZE * 1.12,
                alignment=TA_CENTER,
                textColor=INK,
            ),
        )

    def _label_runs(self) -> list[tuple[str, float]]:
        small = round(self.LABEL_SIZE * SMALL_CAPS_RATIO, 2)
        runs = []
        for run in re.findall(r"[a-z]+|[^a-z]+", f"Part {self.number}"):
            runs.append((run.upper(), small) if run[0].islower() else (run, self.LABEL_SIZE))
        return runs

    def wrap(self, avail_width, avail_height):
        self.width = avail_width
        _, self.heading_h = self.heading.wrap(avail_width, avail_height)
        self.height = self.LABEL_SIZE + self.GAP + self.heading_h
        return avail_width, self.height

    def draw(self):
        from reportlab.pdfbase.pdfmetrics import stringWidth

        canv = self.canv
        canv._casebook_opener_page = canv.getPageNumber()
        runs = self._label_runs()
        label_width = sum(stringWidth(t, "Casebook", s) for t, s in runs)
        baseline = self.height - self.LABEL_SIZE * 0.8
        x = self.width - label_width
        canv.setFillColor(INK)
        for text, size in runs:
            canv.setFont("Casebook", size)
            canv.drawString(x, baseline, text)
            x += stringWidth(text, "Casebook", size)
        canv.setStrokeColor(INK)
        canv.setLineWidth(0.6)
        canv.line(0, baseline, max(self.width - label_width - 6, 0), baseline)
        self.heading.drawOn(canv, 0, 0)


def part_opener_story(number: str, title: str) -> list[Flowable]:
    return [PartOpener(number, title), Spacer(1, 0.85 * inch)]


# --- Running heads ------------------------------------------------------------

RUNNING_HEAD_SIZE = 8.2
FOLIO_SIZE = 9.5


def _running_segments(text: str) -> list[tuple[str, bool]]:
    """Split markdown into (text, italic) runs for the running head."""
    text = text.replace("**", "")
    segments: list[tuple[str, bool]] = []
    for index, piece in enumerate(re.split(r"\*", text)):
        if piece:
            segments.append((piece, index % 2 == 1))
    return segments


def _draw_segments(canvas, x: float, y: float, segments, size: float, align: str) -> None:
    from reportlab.pdfbase.pdfmetrics import stringWidth

    fonts = [(SANS_BOLD_ITALIC if italic else SANS_BOLD) for _, italic in segments]
    total = sum(stringWidth(t, f, size) for (t, _), f in zip(segments, fonts))
    if align == "right":
        x -= total
    for (piece, _), font in zip(segments, fonts):
        canvas.setFont(font, size)
        canvas.drawString(x, y, piece)
        x += stringWidth(piece, font, size)


def running_head_text(page: int, part_title: str, section: str | None) -> str:
    """Verso (even folio) carries the part; recto (odd) the current
    section, falling back to the part before the first section starts."""
    if page % 2 == 0:
        return running_part_title(part_title)
    return section or running_part_title(part_title)


def make_draw_running_page(title: str):
    """Page-end callback: mirrored running heads with the folio at the
    outside top corner. Runs after the page's flowables are drawn, so the
    latest level-1 heading on the page has already registered itself."""

    def draw_running_page(canvas, doc):
        page = canvas.getPageNumber()
        if page == 1:
            return
        if getattr(canvas, "_casebook_opener_page", None) == page:
            return
        visible_page = page - 1
        section = getattr(canvas, "_casebook_section", None)
        head = running_head_text(visible_page, title, section)
        segments = _running_segments(head)
        canvas.saveState()
        canvas.setFillColor(INK)
        y = RUNNING_HEAD_Y
        left, right = LEFT_MARGIN, PAGE_WIDTH - RIGHT_MARGIN
        canvas.setFont(SANS_BOLD, FOLIO_SIZE)
        if visible_page % 2 == 0:
            canvas.drawString(left, y, str(visible_page))
            _draw_segments(canvas, right, y, segments, RUNNING_HEAD_SIZE, "right")
        else:
            canvas.drawRightString(right, y, str(visible_page))
            _draw_segments(canvas, left, y, segments, RUNNING_HEAD_SIZE, "left")
        canvas.restoreState()

    return draw_running_page



def protect_links_and_notes(text: str) -> tuple[str, list[str]]:
    placeholders: list[str] = []

    def stash(fragment: str) -> str:
        token = f"@@CBTOKEN{len(placeholders)}@@"
        placeholders.append(fragment)
        return token

    def link_repl(match: re.Match[str]) -> str:
        label = html.escape(match.group(1), quote=False)
        href = html.escape(match.group(2), quote=True)
        return stash(f'<link href="{href}" color="black"><u>{label}</u></link>')

    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", link_repl, text)

    def footnote_repl(match: re.Match[str]) -> str:
        label = match.group(1).rsplit("-", 1)[-1]
        return stash(f'<super><font size="6.2">{html.escape(label)}</font></super>')

    text = re.sub(r"\[\^([^\]]+)\]", footnote_repl, text)
    return text, placeholders


def _is_emphasis_delimiter(text: str, pos: int, marker: str) -> bool:
    """Decide whether an occurrence of `marker` can plausibly be an
    emphasis delimiter, as opposed to a character that happens to be a
    literal asterisk.

    Excluded:
      - a single `*` immediately followed by a digit (star pagination:
        `*4`, `*12`) -- star pagination is always a single asterisk, so
        this does not apply to `**`, which routinely opens on a digit in
        bold citations (e.g. `**520 U.S. 17 (1997)**`)
      - a single `*` enclosed in brackets (`[*]`)
      - flanked by whitespace (or string start/end) on both sides, which
        markdown itself would not treat as an opening or closing delimiter
    """
    end = pos + len(marker)
    before = text[pos - 1] if pos > 0 else ""
    after = text[end] if end < len(text) else ""

    if len(marker) == 1:
        if after.isdigit():
            return False
        if before == "[" and after == "]":
            return False

    def _flanking_space(ch: str) -> bool:
        return ch == "" or ch.isspace()

    if _flanking_space(before) and _flanking_space(after):
        return False

    return True


def paired_emphasis_positions(text: str, marker: str) -> list[int]:
    """Positions of `marker` in `text` that `pair_emphasis` will actually
    consume as opening/closing delimiters -- i.e. after excluding
    non-delimiter occurrences (`_is_emphasis_delimiter`) and, if what's left
    is odd, dropping the trailing unpaired one. Empty when fewer than two
    delimiter occurrences remain, since `pair_emphasis` leaves a lone
    occurrence untouched.

    Shared with `verify.py`, which needs the same set to know which `*`
    characters actually vanish from the rendered page (everything else --
    star pagination, `[*]`, a genuinely stray unbalanced `*` -- stays
    literal, and verify's markdown-vs-PDF comparison has to expect that).
    """
    positions: list[int] = []
    start = 0
    while True:
        pos = text.find(marker, start)
        if pos < 0:
            break
        if _is_emphasis_delimiter(text, pos, marker):
            positions.append(pos)
        start = pos + len(marker)
    if len(positions) < 2:
        return []
    if len(positions) % 2:
        positions = positions[:-1]
    return positions


def pair_emphasis(text: str, marker: str, tag: str) -> str:
    positions = paired_emphasis_positions(text, marker)
    if not positions:
        return text
    replacements: dict[int, str] = {}
    for index, pos in enumerate(positions):
        replacements[pos] = f"<{tag}>" if index % 2 == 0 else f"</{tag}>"
    output: list[str] = []
    cursor = 0
    for pos in positions:
        output.append(text[cursor:pos])
        output.append(replacements[pos])
        cursor = pos + len(marker)
    output.append(text[cursor:])
    return "".join(output)


def inline_markdown(raw: str) -> str:
    protected, placeholders = protect_links_and_notes(raw)
    escaped = html.escape(protected, quote=False)
    escaped = pair_emphasis(escaped, "**", "b")
    escaped = pair_emphasis(escaped, "*", "i")
    escaped = re.sub(r"`([^`]+)`", r'<font name="Courier">\1</font>', escaped)
    for index, fragment in enumerate(placeholders):
        escaped = escaped.replace(f"@@CBTOKEN{index}@@", fragment)
    return escaped


def plain_fallback(raw: str) -> str:
    protected, placeholders = protect_links_and_notes(raw)
    protected = protected.replace("**", "").replace("*", "")
    escaped = html.escape(protected, quote=False)
    for index, fragment in enumerate(placeholders):
        escaped = escaped.replace(f"@@CBTOKEN{index}@@", fragment)
    return escaped


def paragraph(raw: str, style: ParagraphStyle) -> Paragraph:
    try:
        return Paragraph(inline_markdown(raw), style)
    except Exception:
        return Paragraph(plain_fallback(raw), style)



def title_page_story(title: str, version: str) -> list[Flowable]:
    stamp = f"{version} — {date.today().isoformat()}"
    return [
        Spacer(1, 1.2 * inch),
        Paragraph(title, STYLES["cover_title"]),
        LegalRule(color=INK, width=0.8, before=0, after=21),
        Spacer(1, 2.85 * inch),
        Paragraph(stamp, STYLES["cover_unit"]),
    ]


def _roman_within(markup: str, roman_font: str) -> str:
    """Inside a run that is already italic, set the author's italics in
    roman, as a casebook does with a case name inside an italic head
    ("Hotchkiss *and the Invention Requirement*")."""
    return re.sub(r"<i>(.*?)</i>", rf'<font name="{roman_font}">\1</font>', markup)


def topic_story(raw_title: str) -> list[Flowable]:
    """Typeset a level-1 heading.

    The heading text is whatever the markdown says, typeset whole. This used
    to synthesise the literal word "TOPIC" above it as a kicker -- and, for a
    heading like "# A. Foo", "TOPIC A", stripping the "A." off the title on
    the way through. Both are conventions inherited from a different course:
    the engine is course-agnostic, no manifest field asks for a kicker, and
    a renderer that deletes part of an author's heading is worse than one
    that does not. Note the second-order effect of the strip: "A." vanished
    from the page while remaining in the markdown, which verify_pdf's
    content-loss check is entitled to flag.

    "Part N — Title" opens the part with a display; any other level-1
    heading is a section head in bold italic capitals and becomes the recto
    running head from the page it lands on.
    """
    part = split_part_heading(raw_title)
    if part:
        return part_opener_story(*part)
    markup = _roman_within(inline_markdown(raw_title.upper()), "Casebook-Bold")
    try:
        heading = SectionHeading(markup, STYLES["topic"], section_title=raw_title)
    except Exception:
        heading = SectionHeading(
            plain_fallback(raw_title.upper()), STYLES["topic"], section_title=raw_title
        )
    return [heading]


def case_caption_story(name: str, cite: str) -> list[Flowable]:
    """Case name in sans over a full-width rule; the citation beneath."""
    rule = LegalRule(color=INK, width=0.6, before=1.5, after=2.5)
    rule.keepWithNext = True
    return [
        paragraph(name, STYLES["case"]),
        rule,
        paragraph(cite, STYLES["case_cite"]),
    ]


def lead_in(markup: str) -> str:
    """A paragraph that opens with a bold label ("<b>Inducement.</b> ...")
    gets the label in bold italic, as a casebook sets the lead-in of a
    numbered note. Italics inside the label flip to bold roman."""
    if not markup.startswith("<b>"):
        return markup
    end = markup.find("</b>")
    if end < 0:
        return markup
    # Only a label that is punctuated as one ("Inducement." / "Held:"); a
    # paragraph that merely opens on a bolded defined term stays roman bold.
    if not re.search(r"[.:?!\u2014]\W*$", re.sub(r"<[^>]+>", "", markup[3:end])):
        return markup
    label = (
        markup[3:end]
        .replace("<i>", "\x01")
        .replace("</i>", "<i>")
        .replace("\x01", "</i>")
    )
    return f"<b><i>{label}</i></b>{markup[end + 4:]}"


def judge_line_markup(markup: str, raw: str) -> str:
    """Set the all-capitals names in a judge line as small capitals. A long
    paragraph that merely opens with the judge line (slip opinions run the
    first sentence of the opinion on) only has its opening touched."""
    limit = None if len(raw) <= 240 else 100
    return small_caps_markup(markup, BODY_SIZE, limit=limit)


def is_all_bold(line: str) -> bool:
    return bool(re.fullmatch(r"\*\*.+\*\*", line.strip()))


def is_source(line: str) -> bool:
    plain = line.strip().lstrip("*").lower()
    return plain.startswith("source:")


def _fence_blocks(body: list[str]) -> list[str]:
    """Split a fence body into paragraphs on blank lines, joining wrapped lines."""
    blocks: list[str] = []
    current: list[str] = []
    for line in body:
        if line.strip():
            current.append(line.strip())
        elif current:
            blocks.append(" ".join(current))
            current = []
    if current:
        blocks.append(" ".join(current))
    return blocks


TABLE_ROW_RE = re.compile(r"^\|.*\|$")
TABLE_SEP_RE = re.compile(r"^\|(\s*:?-{3,}:?\s*\|)+$")
BULLET_RE = re.compile(r"^[-*]\s+(.*)$")


def split_table_row(line: str) -> list[str]:
    """Cells of a pipe-table row. Leading and trailing pipes are framing."""
    return [cell.strip() for cell in line.strip()[1:-1].split("|")]


def table_flowable(rows: list[list[str]]) -> Table:
    """A GitHub-style pipe table: first row is the header. Cells wrap; column
    widths are shared out by each column's longest cell, with a floor so a
    short column is never squeezed to nothing."""
    ncols = max(len(r) for r in rows)
    rows = [r + [""] * (ncols - len(r)) for r in rows]
    from reportlab.pdfbase.pdfmetrics import stringWidth

    def plain(cell: str) -> str:
        return re.sub(r"[*`]", "", cell)

    # A column is never narrower than its longest single word, so no word is
    # broken mid-letter; the rest of the width goes out in proportion to each
    # column's longest cell.
    pad = 9
    size = STYLES["table_cell"].fontSize
    floors = []
    for c in range(ncols):
        widest = 0.0
        for i, row in enumerate(rows):
            font = "Casebook-Bold" if i == 0 else "Casebook"
            for word in plain(row[c]).split():
                widest = max(widest, stringWidth(word, font, size))
        floors.append(widest + pad)
    longest = [max(len(plain(r[c])) for r in rows) or 1 for c in range(ncols)]
    spare = max(FRAME_WIDTH - sum(floors), 0)
    widths = [f + spare * n / sum(longest) for f, n in zip(floors, longest)]
    if sum(widths) > FRAME_WIDTH:
        scale = FRAME_WIDTH / sum(widths)
        widths = [w * scale for w in widths]
    data = [
        [paragraph(cell, STYLES["table_head" if i == 0 else "table_cell"]) for cell in row]
        for i, row in enumerate(rows)
    ]
    table = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    # Black rules only: heavier above and below the header and under the
    # last row, hairlines between body rows. No fill.
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEABOVE", (0, 0), (-1, 0), 0.8, INK),
                ("LINEBELOW", (0, 0), (-1, 0), 0.5, INK),
                ("LINEBELOW", (0, 1), (-1, -2), 0.25, INK),
                ("LINEBELOW", (0, -1), (-1, -1), 0.8, INK),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


def _styled(markup_fn, fallback_fn, style, **kw) -> Paragraph:
    try:
        return Paragraph(markup_fn(), style, **kw)
    except Exception:
        return Paragraph(fallback_fn(), style, **kw)


def build_story(markdown_text: str, base_dir: Path | None = None) -> list[Flowable]:
    lines = markdown_text.splitlines()
    story: list[Flowable] = []
    index = 0
    base_dir = Path(base_dir) if base_dir is not None else Path.cwd()

    while index < len(lines):
        line = lines[index].rstrip()
        stripped = line.strip()

        if not stripped:
            index += 1
            continue

        fence = FENCE_RE.match(stripped)
        if fence:
            kind, label = fence.group(1), fence.group(2).strip()
            fence_line_no = index + 1
            body: list[str] = []
            index += 1
            while index < len(lines) and lines[index].strip() != ":::":
                body.append(lines[index])
                index += 1
            if index >= len(lines):
                raise ValueError(
                    f'unterminated :::{kind} fence opened at line {fence_line_no} '
                    f'("{label}")'
                )
            index += 1  # consume closing fence
            if label:
                story.append(paragraph(label, STYLES["statute_label"]))
            # A blank line inside the fence is a paragraph break, not filler.
            # Joining the whole body into one paragraph ran 35 U.S.C. 112(b)
            # onto the tail of 112(a) in Part 2; a section like 102, nested to
            # (b)(2)(C), would be unreadable that way.
            for block in _fence_blocks(body):
                story.append(paragraph(block, STYLES["statute"]))
            if story and _fence_blocks(body):
                story.append(Spacer(1, 5))
            continue

        image = IMAGE_RE.match(stripped)
        if image:
            alt = image.group("alt").strip()
            if not alt:
                raise AltTextMissing(
                    f"figure {image.group('src')!r} has no alt text; "
                    f"every figure must carry a description"
                )
            src_path = base_dir / image.group("src")
            try:
                image_width, image_height = ImageReader(str(src_path)).getSize()
            except Exception as exc:
                raise ValueError(f"could not read image {str(src_path)!r}: {exc}") from exc
            if not image_width:
                raise ValueError(f"image {str(src_path)!r} reports zero width; cannot scale")
            attrs = parse_image_attrs(image.group("attrs"))
            width = FRAME_WIDTH * attrs["width"] if "width" in attrs else IMAGE_MAX_WIDTH
            height = width * image_height / image_width
            if height > IMAGE_MAX_HEIGHT:
                width = width * (IMAGE_MAX_HEIGHT / height)
                height = IMAGE_MAX_HEIGHT
            if width <= 0 or height <= 0 or width > FRAME_WIDTH or height > IMAGE_MAX_HEIGHT:
                raise ValueError(
                    f"figure {str(src_path)!r} (alt: {alt!r}) could not be sized to "
                    f"fit the page; check its dimensions"
                )
            # Keep the figure, its caption and its credit on one page. The PDF
            # is not tagged -- reportlab cannot write a structure tree, so
            # there is nowhere to attach /Alt -- and the alt text therefore
            # lives in the markdown source and the assembled .md, not in the
            # PDF. See the README.
            caption = figure_caption(image)
            group: list[Flowable] = [Image(str(src_path), width=width, height=height)]
            if caption:
                caption_style = STYLES["caption_over_credit" if "credit" in attrs else "caption"]
                group.append(paragraph(caption, caption_style))
            if "credit" in attrs:
                group.append(paragraph(attrs["credit"], STYLES["figure_credit"]))
            if len(group) == 1:
                group.append(Spacer(1, 9))
            story.append(Spacer(1, 6))
            story.append(KeepTogether(group))
            index += 1
            continue

        if stripped == r"\newpage":
            story.append(PageBreak())
            index += 1
            continue

        if stripped == "---":
            story.append(LegalRule(width=0.4))
            index += 1
            continue

        # Headings render by LEVEL, uniformly. There used to be a second
        # axis: `## Notes and Questions.` (trailing period required) got a
        # banner style and put the renderer into a "notes" mode that changed
        # how the next `###` was typeset, and `#### Discussion Questions`
        # got its own style. Those are conventions of one particular course,
        # matched by exact string, in an engine whose whole premise is that
        # nothing course-specific lives in `casebook/`. A manifest field to
        # configure them would only relocate the problem, since nothing
        # actually asks for them.
        #
        # Within a level, the heading's *form* may still choose the layout:
        # a level-1 "Part N — Title" is the part opener, and a level-2
        # heading ending in a reporter citation is a case caption. That is
        # structure the text itself declares, not a match on wording.
        if stripped.startswith("# "):
            story.extend(topic_story(stripped[2:].strip()))
            index += 1
            continue

        if stripped.startswith("## "):
            text = stripped[3:].strip()
            case = split_case_heading(text)
            if case:
                story.extend(case_caption_story(*case))
            else:
                story.append(
                    _styled(
                        lambda: _roman_within(inline_markdown(text), "Casebook-Bold"),
                        lambda: plain_fallback(text),
                        STYLES["doctrine"],
                    )
                )
            index += 1
            continue

        if stripped.startswith("### "):
            story.append(paragraph(stripped[4:].strip().upper(), STYLES["subhead"]))
            index += 1
            continue

        if stripped.startswith("#### "):
            story.append(paragraph(stripped[5:].strip().upper(), STYLES["subhead"]))
            index += 1
            continue

        if TABLE_ROW_RE.match(stripped):
            table_lines: list[str] = []
            while index < len(lines) and TABLE_ROW_RE.match(lines[index].strip()):
                table_lines.append(lines[index].strip())
                index += 1
            rows = [split_table_row(t) for t in table_lines if not TABLE_SEP_RE.match(t)]
            if rows:
                story.append(Spacer(1, 6))
                story.append(table_flowable(rows))
                story.append(Spacer(1, 8))
            continue

        bullet = BULLET_RE.match(stripped)
        if bullet and not stripped.startswith("**") and not stripped.startswith("* *"):
            item = bullet.group(1)
            story.append(
                _styled(
                    lambda: lead_in(inline_markdown(item)),
                    lambda: plain_fallback(item),
                    STYLES["bullet"],
                    bulletText="\u2022",
                )
            )
            index += 1
            continue

        footnote = re.match(r"^\[\^([^\]]+)\]:\s*(.*)$", stripped)
        if footnote:
            note_id, note_text = footnote.groups()
            label = note_id.rsplit("-", 1)[-1]
            rendered = f'<super>{html.escape(label)}</super>&nbsp;{inline_markdown(note_text)}'
            try:
                story.append(Paragraph(rendered, STYLES["footnote"]))
            except Exception:
                safe = f'<super>{html.escape(label)}</super>&nbsp;{plain_fallback(note_text)}'
                story.append(Paragraph(safe, STYLES["footnote"]))
            index += 1
            continue

        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quote_lines.append(lines[index].strip()[1:].lstrip())
                index += 1
            story.append(paragraph(" ".join(quote_lines), STYLES["quote"]))
            continue

        numbered = re.match(r"^(\d+)\.\s+(.*)$", stripped)
        if numbered:
            number, question = numbered.groups()
            story.append(
                _styled(
                    lambda: f"<b>{number}.</b>&nbsp;&nbsp;{lead_in(inline_markdown(question))}",
                    lambda: f"<b>{number}.</b>&nbsp;&nbsp;{plain_fallback(question)}",
                    STYLES["question"],
                )
            )
            index += 1
            continue

        if is_source(stripped):
            story.append(paragraph(stripped, STYLES["source"]))
        elif is_all_bold(stripped):
            story.append(paragraph(stripped, STYLES["citation"]))
        elif is_judge_line(stripped):
            story.append(
                _styled(
                    lambda: judge_line_markup(inline_markdown(stripped), stripped),
                    lambda: plain_fallback(stripped),
                    STYLES["body"],
                )
            )
        else:
            story.append(
                _styled(
                    lambda: lead_in(inline_markdown(stripped)),
                    lambda: plain_fallback(stripped),
                    STYLES["body"],
                )
            )
        index += 1

    return story


def render_pdf(
    markdown: str,
    out_path: Path,
    title: str,
    version: str,
    base_dir: Path | None = None,
) -> Path:
    """Render assembled markdown to a chapter PDF.

    ``base_dir`` is the directory image sources in ``![alt](src)`` lines are
    resolved against; it defaults to the current working directory. See
    ``IMAGE_RE`` for the figure line's optional caption title and
    ``{width=... credit="..."}`` attributes.
    """
    register_fonts()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    story: list = []
    story.extend(title_page_story(title, version))
    story.append(PageBreak())
    story.extend(build_story(markdown, base_dir=base_dir))

    frame = Frame(
        LEFT_MARGIN,
        BOTTOM_MARGIN,
        PAGE_WIDTH - LEFT_MARGIN - RIGHT_MARGIN,
        PAGE_HEIGHT - TOP_MARGIN - BOTTOM_MARGIN,
        leftPadding=0,
        rightPadding=0,
        topPadding=0,
        bottomPadding=0,
        id="body",
    )
    doc = BaseDocTemplate(
        str(out_path),
        pagesize=(PAGE_WIDTH, PAGE_HEIGHT),
        leftMargin=LEFT_MARGIN,
        rightMargin=RIGHT_MARGIN,
        topMargin=TOP_MARGIN,
        bottomMargin=BOTTOM_MARGIN,
        title=title,
        creator="Casebook Builder",
        showBoundary=0,
        pageCompression=1,
    )
    doc.addPageTemplates(
        [
            PageTemplate(
                id="Casebook",
                frames=[frame],
                # onPageEnd, not onPage: the running head names the latest
                # section heading on the page, which is only known once the
                # page's flowables have been drawn.
                onPageEnd=make_draw_running_page(title),
            )
        ]
    )
    doc.build(story)
    return out_path
