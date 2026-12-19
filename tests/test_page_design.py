"""The default page design: casebook conventions (modelled on a commercial casebook, The Law
of Patents) -- black ink, case captions split from their citations, part
openers, small-capital judge lines, bold-italic lead-ins, and mirrored
running heads naming the part (verso) and the current section (recto)."""

import fitz  # pymupdf
import pytest

from casebook.render import (
    BOTTOM_MARGIN,
    PAGE_HEIGHT,
    TOP_MARGIN,
    build_story,
    is_judge_line,
    lead_in,
    render_pdf,
    running_head_text,
    running_part_title,
    small_caps_markup,
    split_case_heading,
    split_part_heading,
)
from casebook.verify import verify_pdf


# --- case captions -------------------------------------------------------------

@pytest.mark.parametrize(
    "heading, name, cite",
    [
        (
            "Hotchkiss v. Greenwood, 52 U.S. (11 How.) 248 (1851)",
            "Hotchkiss v. Greenwood",
            "52 U.S. (11 How.) 248 (1851)",
        ),
        (
            "Automotive Technologies International, Inc. v. BMW of North America, Inc., "
            "501 F.3d 1274 (Fed. Cir. 2007)",
            "Automotive Technologies International, Inc. v. BMW of North America, Inc.",
            "501 F.3d 1274 (Fed. Cir. 2007)",
        ),
        (
            "Apple Inc. v. Samsung Electronics Co., 839 F.3d 1034 (Fed. Cir. 2016) (en banc)",
            "Apple Inc. v. Samsung Electronics Co.",
            "839 F.3d 1034 (Fed. Cir. 2016) (en banc)",
        ),
        (
            "Chemours Co. FC, LLC v. Daikin Industries, Ltd., 4 F.4th 1370 (Fed. Cir. 2021)",
            "Chemours Co. FC, LLC v. Daikin Industries, Ltd.",
            "4 F.4th 1370 (Fed. Cir. 2021)",
        ),
        (
            "Consolidated Electric Light Co. v. McKeesport Light Co. (The Incandescent "
            "Lamp Patent), 159 U.S. 465 (1895)",
            "Consolidated Electric Light Co. v. McKeesport Light Co. (The Incandescent Lamp Patent)",
            "159 U.S. 465 (1895)",
        ),
    ],
)
def test_case_heading_splits_at_the_citation(heading, name, cite):
    assert split_case_heading(heading) == (name, cite)


@pytest.mark.parametrize(
    "heading",
    ["Exercise 4", "Why patent law requires nonobviousness", "The *Graham* framework",
     "Notes on 35 U.S.C. § 103"],
)
def test_heading_without_a_citation_is_not_a_case(heading):
    assert split_case_heading(heading) is None


CASE_MD = """# 4.1 Origins

## Hotchkiss v. Greenwood, 52 U.S. (11 How.) 248 (1851)

Mr. Justice NELSON delivered the opinion of the court.

The suit was brought for the alleged infringement of a patent for door knobs.
"""


def test_case_caption_puts_the_citation_on_its_own_line_in_sans(tmp_path):
    out = render_pdf(CASE_MD, tmp_path / "u.pdf", title="Part 4 — Nonobviousness", version="v1")
    doc = fitz.open(out)
    lines = {}
    for block in doc[1].get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(s["text"] for s in line["spans"]).strip()
            lines[text] = line["spans"]
    doc.close()
    assert "Hotchkiss v. Greenwood" in lines
    assert "52 U.S. (11 How.) 248 (1851)" in lines
    assert not any("Greenwood, 52" in t for t in lines)
    name_span = lines["Hotchkiss v. Greenwood"][0]
    cite_span = lines["52 U.S. (11 How.) 248 (1851)"][0]
    assert "helvetica" in name_span["font"].lower()
    assert "helvetica" in cite_span["font"].lower()
    assert cite_span["size"] < name_span["size"]
    assert verify_pdf(out, CASE_MD) == []


def test_case_caption_has_a_full_width_rule(tmp_path):
    out = render_pdf(CASE_MD, tmp_path / "u.pdf", title="Part 4", version="v1")
    doc = fitz.open(out)
    page = doc[1]
    width = page.rect.width
    rules = [
        d for d in page.get_drawings()
        for item in d["items"]
        if item[0] == "l" and abs(item[1].y - item[2].y) < 0.1 and abs(item[2].x - item[1].x) > width * 0.6
    ]
    doc.close()
    assert rules, "expected a full-width rule under the case name"


# --- part opener ----------------------------------------------------------------

def test_part_heading_splits():
    assert split_part_heading("Part 4 — Nonobviousness") == ("4", "Nonobviousness")
    assert split_part_heading("4.3 The PHOSITA") is None
    assert running_part_title("Part 4 — Nonobviousness") == "Part 4. Nonobviousness"


def test_part_opener_survives_the_content_loss_check(tmp_path):
    md = "# Part 4 — Nonobviousness\n\nAn invention must be nonobvious to be patentable.\n"
    out = render_pdf(md, tmp_path / "u.pdf", title="Part 4 — Nonobviousness", version="v1")
    doc = fitz.open(out)
    text = " ".join(doc[1].get_text().split())
    doc.close()
    assert "PART 4" in text
    assert "NONOBVIOUSNESS" in text
    assert verify_pdf(out, md) == []


# --- running heads -----------------------------------------------------------------

def test_running_head_text_is_mirrored():
    title = "Part 4 — Nonobviousness"
    assert running_head_text(2, title, "4.3 The PHOSITA") == "Part 4. Nonobviousness"
    assert running_head_text(3, title, "4.3 The PHOSITA") == "4.3 The PHOSITA"
    # recto before the first section: fall back to the part
    assert running_head_text(1, title, None) == "Part 4. Nonobviousness"


def _head_lines(page):
    """Text drawn above the body frame, with the x of each line."""
    clip = fitz.Rect(0, 0, page.rect.width, TOP_MARGIN - 4)
    out = []
    for block in page.get_text("dict", clip=clip)["blocks"]:
        for line in block.get("lines", []):
            out.append(("".join(s["text"] for s in line["spans"]).strip(), line["bbox"][0]))
    return out


def test_running_heads_end_to_end(tmp_path):
    filler = "\n\n".join(
        "This paragraph of running text is here to fill the page so the document "
        "runs over several pages and the running heads can be checked on each. " * 3
        for _ in range(30)
    )
    md = (
        "# Part 4 — Nonobviousness\n\n" + filler +
        "\n\n# 4.1 Origins and the Framework\n\n" + filler +
        "\n\n# 4.2 From the TSM Test to *KSR*\n\n" + filler + "\n"
    )
    out = render_pdf(md, tmp_path / "u.pdf", title="Part 4 — Nonobviousness", version="v1")
    doc = fitz.open(out)
    assert doc.page_count > 6
    mid = doc[0].rect.width / 2
    # page index 1 is the opener: no running head, no folio anywhere
    assert _head_lines(doc[1]) == []
    seen_sections = []
    for index in range(2, doc.page_count):
        page = doc[index]
        folio = str(index)  # cover page is unnumbered
        heads = dict(_head_lines(page))
        assert folio in heads, f"page {folio}: no folio in {heads}"
        # nothing below the frame: no bottom folio
        bottom = fitz.Rect(0, PAGE_HEIGHT - BOTTOM_MARGIN + 2, page.rect.width, page.rect.height)
        assert page.get_text(clip=bottom).strip() == ""
        text = next(t for t in heads if t != folio)
        if index % 2 == 0:  # verso: folio at the left, part at the right
            assert heads[folio] < mid
            assert text == "Part 4. Nonobviousness"
        else:  # recto: section at the left, folio at the right
            assert heads[folio] > mid
            seen_sections.append(text)
    doc.close()
    assert "Part 4. Nonobviousness" in seen_sections  # before 4.1 starts
    assert "4.1 Origins and the Framework" in seen_sections
    assert "4.2 From the TSM Test to KSR" in seen_sections
    # never goes backwards
    order = ["Part 4. Nonobviousness", "4.1 Origins and the Framework", "4.2 From the TSM Test to KSR"]
    ranks = [order.index(s) for s in seen_sections]
    assert ranks == sorted(ranks)
    assert verify_pdf(out, md) == []


# --- type details -------------------------------------------------------------------

def test_judge_lines_are_recognised():
    assert is_judge_line("Justice KENNEDY delivered the opinion of the Court.")
    assert is_judge_line("*264 Mr. Justice NELSON delivered the opinion of the court.")
    assert is_judge_line("MR. JUSTICE CLARK delivered the opinion of the Court.")
    assert is_judge_line("LOURIE, Circuit Judge.")
    assert is_judge_line("O\u2019MALLEY, Circuit Judge.")
    assert is_judge_line("Dissenting Opinion filed by Circuit Judge DYK.")
    assert not is_judge_line("The Court held that the claim was obvious.")
    assert not is_judge_line("DNA sequences are not patentable as such.")


def test_small_caps_markup_shrinks_all_but_the_first_capital():
    out = small_caps_markup("Justice KENNEDY delivered", 10.5)
    assert out == 'Justice K<font size="8.4">ENNEDY</font> delivered'


def test_judge_name_renders_in_small_caps_and_survives_verify(tmp_path):
    out = render_pdf(CASE_MD, tmp_path / "u.pdf", title="Part 4", version="v1")
    doc = fitz.open(out)
    sizes = {}
    for block in doc[1].get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                sizes.setdefault(span["text"].strip(), span["size"])
    text = " ".join(doc[1].get_text().split())
    doc.close()
    assert "NELSON" in text
    # "N" at body size, "ELSON" as a smaller capital
    assert "ELSON" in sizes
    assert sizes["ELSON"] < 10


def test_bold_label_lead_in_is_bold_italic():
    assert lead_in("<b>Inducement.</b> The case for") == (
        "<b><i>Inducement.</i></b> The case for"
    )
    # the author's italics inside the label flip to roman
    assert lead_in("<b>The <i>Par</i> standard.</b> Text") == (
        "<b><i>The </i>Par<i> standard.</i></b> Text"
    )
    # a bolded defined term opening a sentence is not a label
    assert lead_in("<b>Enablement</b> asks whether") == "<b>Enablement</b> asks whether"


def test_all_ink_is_black_and_statutes_have_no_box(tmp_path):
    md = (
        "# 4.1 Origins\n\n"
        ":::statute 35 U.S.C. § 103\nA patent may not be obtained.\n:::\n\n"
        "> A block quotation.\n\n"
        "| A | B |\n|---|---|\n| one | two |\n\n"
        "Body with a [link](https://example.com).\n"
    )
    out = render_pdf(md, tmp_path / "u.pdf", title="Part 4", version="v1")
    doc = fitz.open(out)
    for page in doc:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    assert span["color"] == 0, f"non-black text: {span['text']!r}"
        for drawing in page.get_drawings():
            assert drawing.get("fill") in (None, (0.0, 0.0, 0.0)), "tinted fill found"
            assert drawing.get("color") in (None, (0.0, 0.0, 0.0)), "coloured stroke found"
    doc.close()


def test_body_paragraphs_have_no_space_between_them():
    from casebook.render import STYLES

    body = STYLES["body"]
    assert body.spaceAfter == 0 and body.spaceBefore == 0
    assert body.firstLineIndent > 0
    assert body.fontName == "Casebook"
    assert 10 <= body.fontSize <= 11
