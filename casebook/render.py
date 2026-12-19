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
IMAGE_RE = re.compile(r"^!\[(?P<alt>[^\]]*)\]\((?P<src>[^)]+)\)\s*$")


PAGE_WIDTH = 7.5 * inch
PAGE_HEIGHT = 10 * inch
LEFT_MARGIN = 0.78 * inch
RIGHT_MARGIN = 0.72 * inch
TOP_MARGIN = 0.72 * inch
BOTTOM_MARGIN = 0.68 * inch

FRAME_WIDTH = PAGE_WIDTH - LEFT_MARGIN - RIGHT_MARGIN
FRAME_HEIGHT = PAGE_HEIGHT - TOP_MARGIN - BOTTOM_MARGIN
IMAGE_MAX_WIDTH = 4.5 * inch
# Reserve room below the image for its alt-text caption and spacing, and so a
# figure at the cap doesn't land exactly on the frame boundary.
IMAGE_HEIGHT_HEADROOM = 0.5 * inch
IMAGE_MAX_HEIGHT = FRAME_HEIGHT - IMAGE_HEIGHT_HEADROOM

INK = colors.HexColor("#202326")
MUTED = colors.HexColor("#5E6265")
ACCENT = colors.HexColor("#7A2934")
ACCENT_DARK = colors.HexColor("#55202A")
HAIRLINE = colors.HexColor("#B9B1A8")
WARM_GRAY = colors.HexColor("#F2EFEA")

# Inside the package, not beside it: fonts declared as package data travel
# with a wheel, so a non-editable install can find them. `parent.parent`
# pointed at the repo root, which does not exist once installed.
# GUST-FONT-LICENSE.txt lives here too -- the licence has to travel with
# the fonts.
FONT_DIR = Path(__file__).parent / "fonts"


def register_fonts() -> None:
    # TeX Gyre Schola ships from CTAN only as OpenType/CFF (opentype/) or
    # Type 1 (type1/ + afm/). ReportLab's TTFont loader rejects CFF-outline
    # OTF files outright ("postscript outlines are not supported" — verified
    # against reportlab 4.4.10), so the four faces are embedded here as
    # Type 1 (.pfb + .afm) via EmbeddedType1Face/Font, registered under the
    # same "Casebook*" names the paragraph styles below expect.
    faces = {
        "Casebook": ("texgyreschola-regular.afm", "texgyreschola-regular.pfb"),
        "Casebook-Bold": ("texgyreschola-bold.afm", "texgyreschola-bold.pfb"),
        "Casebook-Italic": ("texgyreschola-italic.afm", "texgyreschola-italic.pfb"),
        "Casebook-BoldItalic": (
            "texgyreschola-bolditalic.afm",
            "texgyreschola-bolditalic.pfb",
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
    return {
        "cover_title": ParagraphStyle(
            "CoverTitle",
            parent=base["Normal"],
            fontName="Casebook-Bold",
            fontSize=35,
            leading=39,
            textColor=ACCENT_DARK,
            alignment=TA_LEFT,
            spaceAfter=13,
        ),
        "cover_unit": ParagraphStyle(
            "CoverUnit",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=10,
            leading=12,
            tracking=1.4,
            textColor=MUTED,
            alignment=TA_LEFT,
            spaceAfter=10,
        ),
        "cover_subtitle": ParagraphStyle(
            "CoverSubtitle",
            parent=base["Normal"],
            fontName="Casebook-Bold",
            fontSize=27,
            leading=31,
            textColor=INK,
            alignment=TA_LEFT,
            spaceAfter=16,
        ),
        "cover_author": ParagraphStyle(
            "CoverAuthor",
            parent=base["Normal"],
            fontName="Casebook",
            fontSize=12,
            leading=15,
            textColor=MUTED,
            alignment=TA_LEFT,
        ),
        "topic": ParagraphStyle(
            "Topic",
            parent=base["Normal"],
            fontName="Casebook-Bold",
            fontSize=22,
            leading=26,
            textColor=INK,
            alignment=TA_LEFT,
            spaceAfter=17,
            keepWithNext=True,
        ),
        "case": ParagraphStyle(
            "Case",
            parent=base["Normal"],
            fontName="Casebook-Bold",
            fontSize=16.5,
            leading=20,
            textColor=ACCENT_DARK,
            alignment=TA_LEFT,
            spaceBefore=16,
            spaceAfter=8,
            keepWithNext=True,
            allowWidows=0,
            allowOrphans=0,
        ),
        "doctrine": ParagraphStyle(
            "Doctrine",
            parent=base["Normal"],
            fontName="Casebook-Bold",
            fontSize=14,
            leading=17,
            textColor=ACCENT_DARK,
            alignment=TA_LEFT,
            spaceBefore=13,
            spaceAfter=8,
            keepWithNext=True,
        ),
        "squib": ParagraphStyle(
            "Squib",
            parent=base["Normal"],
            fontName="Casebook-Bold",
            fontSize=12.2,
            leading=15,
            textColor=INK,
            alignment=TA_LEFT,
            spaceBefore=10,
            spaceAfter=5,
            keepWithNext=True,
        ),
        "subhead": ParagraphStyle(
            "Subhead",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.5,
            leading=11,
            tracking=0.35,
            textColor=ACCENT_DARK,
            alignment=TA_LEFT,
            spaceBefore=10,
            spaceAfter=5,
            keepWithNext=True,
        ),
        "body": ParagraphStyle(
            "Body",
            parent=base["Normal"],
            fontName="Casebook",
            fontSize=9.35,
            leading=12.45,
            textColor=INK,
            alignment=TA_JUSTIFY,
            firstLineIndent=13,
            spaceAfter=5.2,
            allowWidows=0,
            allowOrphans=0,
            splitLongWords=True,
        ),
        "citation": ParagraphStyle(
            "Citation",
            parent=base["Normal"],
            fontName="Casebook-Bold",
            fontSize=9,
            leading=11.5,
            textColor=MUTED,
            alignment=TA_LEFT,
            firstLineIndent=0,
            spaceAfter=2.5,
            keepWithNext=True,
        ),
        "quote": ParagraphStyle(
            "Quote",
            parent=base["Normal"],
            fontName="Casebook",
            fontSize=8.75,
            leading=11.9,
            textColor=colors.HexColor("#35393C"),
            alignment=TA_JUSTIFY,
            leftIndent=19,
            rightIndent=8,
            firstLineIndent=0,
            borderColor=colors.HexColor("#D8D0C7"),
            borderWidth=0.45,
            borderPadding=(6, 8, 6, 8),
            backColor=colors.HexColor("#F8F6F2"),
            spaceBefore=4,
            spaceAfter=7,
            allowWidows=0,
            allowOrphans=0,
        ),
        "footnote": ParagraphStyle(
            "Footnote",
            parent=base["Normal"],
            fontName="Casebook",
            fontSize=7.15,
            leading=9.45,
            textColor=colors.HexColor("#414548"),
            alignment=TA_JUSTIFY,
            leftIndent=15,
            firstLineIndent=-15,
            spaceBefore=1.5,
            spaceAfter=2.8,
            allowWidows=0,
            allowOrphans=0,
        ),
        "bullet": ParagraphStyle(
            "Bullet",
            parent=base["Normal"],
            fontName="Casebook",
            fontSize=9.35,
            leading=12.45,
            textColor=INK,
            alignment=TA_LEFT,
            leftIndent=22,
            bulletIndent=9,
            firstLineIndent=0,
            spaceAfter=3,
            allowWidows=0,
            allowOrphans=0,
        ),
        "table_cell": ParagraphStyle(
            "TableCell",
            parent=base["Normal"],
            fontName="Casebook",
            fontSize=8.2,
            leading=10.3,
            textColor=INK,
            alignment=TA_LEFT,
            firstLineIndent=0,
            splitLongWords=True,
        ),
        "table_head": ParagraphStyle(
            "TableHead",
            parent=base["Normal"],
            fontName="Casebook-Bold",
            fontSize=8.2,
            leading=10.3,
            textColor=INK,
            alignment=TA_LEFT,
            firstLineIndent=0,
        ),
        "question": ParagraphStyle(
            "Question",
            parent=base["Normal"],
            fontName="Casebook",
            fontSize=9.3,
            leading=12.5,
            textColor=INK,
            alignment=TA_LEFT,
            leftIndent=20,
            firstLineIndent=-16,
            spaceBefore=3,
            spaceAfter=7,
            allowWidows=0,
            allowOrphans=0,
        ),
        "source": ParagraphStyle(
            "Source",
            parent=base["Normal"],
            fontName="Casebook-Italic",
            fontSize=7.15,
            leading=9.3,
            textColor=MUTED,
            alignment=TA_LEFT,
            firstLineIndent=0,
            spaceBefore=3,
            spaceAfter=5,
        ),
        "statute": ParagraphStyle(
            "Statute",
            parent=base["Normal"],
            fontName="Casebook",
            fontSize=9.5,
            leading=13,
            leftIndent=18,
            rightIndent=18,
            spaceBefore=8,
            spaceAfter=8,
            borderPadding=6,
            backColor=colors.HexColor("#F4F2EC"),
        ),
        "statute_label": ParagraphStyle(
            "StatuteLabel",
            parent=base["Normal"],
            fontName="Casebook-Bold",
            fontSize=9.5,
            leading=13,
            leftIndent=18,
            spaceBefore=8,
            spaceAfter=2,
        ),
    }


STYLES = build_styles()


class LegalRule(Flowable):
    def __init__(self, color=HAIRLINE, width=0.45, before=4, after=7):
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


class TopicRule(LegalRule):
    def __init__(self):
        super().__init__(color=ACCENT, width=1.35, before=0, after=18)


def make_draw_running_page(title: str):
    def draw_running_page(canvas, doc):
        page = canvas.getPageNumber()
        if page == 1:
            return

        visible_page = page - 1
        canvas.saveState()
        canvas.setStrokeColor(HAIRLINE)
        canvas.setLineWidth(0.35)
        y = PAGE_HEIGHT - 0.44 * inch
        canvas.line(LEFT_MARGIN, y, PAGE_WIDTH - RIGHT_MARGIN, y)

        canvas.setFillColor(MUTED)
        canvas.setFont("Helvetica-Bold", 6.7)
        canvas.drawRightString(PAGE_WIDTH - RIGHT_MARGIN, y + 8, title.upper())

        canvas.setFillColor(ACCENT_DARK)
        canvas.setFont("Casebook-Bold", 8)
        footer_y = 0.37 * inch
        if visible_page % 2:
            canvas.drawRightString(PAGE_WIDTH - RIGHT_MARGIN, footer_y, str(visible_page))
        else:
            canvas.drawString(LEFT_MARGIN, footer_y, str(visible_page))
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
        return stash(f'<link href="{href}" color="#6B2530"><u>{label}</u></link>')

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
        LegalRule(color=ACCENT, width=2.2, before=0, after=21),
        Spacer(1, 2.85 * inch),
        Paragraph(stamp, STYLES["cover_unit"]),
    ]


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
    """
    return [
        Spacer(1, 0.42 * inch),
        Paragraph(inline_markdown(raw_title), STYLES["topic"]),
        TopicRule(),
    ]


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
    floors = []
    for c in range(ncols):
        widest = 0.0
        for i, row in enumerate(rows):
            font = "Casebook-Bold" if i == 0 else "Casebook"
            for word in plain(row[c]).split():
                widest = max(widest, stringWidth(word, font, 8.2))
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
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BACKGROUND", (0, 0), (-1, 0), WARM_GRAY),
                ("LINEABOVE", (0, 0), (-1, 0), 0.6, HAIRLINE),
                ("LINEBELOW", (0, 0), (-1, 0), 0.6, HAIRLINE),
                ("LINEBELOW", (0, 1), (-1, -1), 0.3, HAIRLINE),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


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
            width = IMAGE_MAX_WIDTH
            height = width * image_height / image_width
            if height > IMAGE_MAX_HEIGHT:
                width = width * (IMAGE_MAX_HEIGHT / height)
                height = IMAGE_MAX_HEIGHT
            if width <= 0 or height <= 0 or width > FRAME_WIDTH or height > IMAGE_MAX_HEIGHT:
                raise ValueError(
                    f"figure {str(src_path)!r} (alt: {alt!r}) could not be sized to "
                    f"fit the page; check its dimensions"
                )
            story.append(Image(str(src_path), width=width, height=height))
            story.append(paragraph(alt, STYLES["footnote"]))
            index += 1
            continue

        if stripped == r"\newpage":
            story.append(PageBreak())
            index += 1
            continue

        if stripped == "---":
            story.append(LegalRule())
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
        if stripped.startswith("# "):
            story.extend(topic_story(stripped[2:].strip()))
            index += 1
            continue

        if stripped.startswith("## "):
            story.append(paragraph(stripped[3:].strip(), STYLES["case"]))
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
                story.append(Spacer(1, 3))
                story.append(table_flowable(rows))
                story.append(Spacer(1, 7))
            continue

        bullet = BULLET_RE.match(stripped)
        if bullet and not stripped.startswith("**") and not stripped.startswith("* *"):
            item = bullet.group(1)
            try:
                story.append(Paragraph(inline_markdown(item), STYLES["bullet"], bulletText="\u2022"))
            except Exception:
                story.append(Paragraph(plain_fallback(item), STYLES["bullet"], bulletText="\u2022"))
            index += 1
            continue

        footnote = re.match(r"^\[\^([^\]]+)\]:\s*(.*)$", stripped)
        if footnote:
            note_id, note_text = footnote.groups()
            label = note_id.rsplit("-", 1)[-1]
            rendered = f'<super><b>{html.escape(label)}</b></super>&nbsp;&nbsp;{inline_markdown(note_text)}'
            try:
                story.append(Paragraph(rendered, STYLES["footnote"]))
            except Exception:
                safe = f'<super><b>{html.escape(label)}</b></super>&nbsp;&nbsp;{plain_fallback(note_text)}'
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
            rendered = f"<b>{number}.</b>&nbsp;&nbsp;{inline_markdown(question)}"
            try:
                story.append(Paragraph(rendered, STYLES["question"]))
            except Exception:
                safe = f"<b>{number}.</b>&nbsp;&nbsp;{plain_fallback(question)}"
                story.append(Paragraph(safe, STYLES["question"]))
            index += 1
            continue

        if is_source(stripped):
            story.append(paragraph(stripped, STYLES["source"]))
        elif is_all_bold(stripped):
            story.append(paragraph(stripped, STYLES["citation"]))
        else:
            story.append(paragraph(stripped, STYLES["body"]))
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
    resolved against; it defaults to the current working directory.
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
                onPage=make_draw_running_page(title),
            )
        ]
    )
    doc.build(story)
    return out_path
