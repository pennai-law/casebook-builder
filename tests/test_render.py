import re
from pathlib import Path

import fitz  # pymupdf
import pytest

from casebook.render import AltTextMissing, inline_markdown, pair_emphasis, render_pdf

SAMPLE = """# Hotchkiss v. Greenwood

52 U.S. (11 How.) 248 (1851)

Justice NELSON delivered the opinion of the court.

The suit was brought against the defendants for the alleged infringement
of a patent for a new and useful improvement in making door knobs.

. . .

The judgment is affirmed.
"""


def test_renders_a_pdf_with_expected_text(tmp_path):
    out = render_pdf(SAMPLE, tmp_path / "unit.pdf", title="Part 0", version="v1")
    assert out.exists()
    doc = fitz.open(out)
    text = "".join(page.get_text() for page in doc)
    # level-1 headings are set in capitals
    assert "HOTCHKISS V. GREENWOOD" in text
    assert "door knobs" in text
    doc.close()


def test_embeds_only_redistributable_fonts(tmp_path):
    out = render_pdf(SAMPLE, tmp_path / "unit.pdf", title="Part 0", version="v1")
    doc = fitz.open(out)
    names = set()
    for page in doc:
        for font in page.get_fonts(full=True):
            names.add(font[3].lower())
    doc.close()
    assert names, "no fonts reported"
    assert not any("georgia" in n for n in names), f"Georgia embedded: {names}"
    assert any("termes" in n for n in names), f"expected TeX Gyre Termes, got {names}"


def test_version_stamp_appears(tmp_path):
    out = render_pdf(SAMPLE, tmp_path / "unit.pdf", title="Part 0", version="v3")
    doc = fitz.open(out)
    text = "".join(page.get_text() for page in doc)
    doc.close()
    assert "v3" in text


STATUTE = """# Part 0

:::statute 35 U.S.C. § 101
Whoever invents or discovers any new and useful process, machine,
manufacture, or composition of matter may obtain a patent therefor.
:::

:::claim Claim 1 of U.S. Patent No. 5,443,036
An apparatus for exercising a cat comprising a light source.
:::
"""


def test_statute_and_claim_blocks_render(tmp_path):
    out = render_pdf(STATUTE, tmp_path / "u.pdf", title="Part 0", version="v1")
    doc = fitz.open(out)
    text = "".join(page.get_text() for page in doc)
    doc.close()
    assert "35 U.S.C. § 101" in text
    assert "composition of matter" in text
    assert "Claim 1" in text


def test_image_without_alt_text_is_rejected(tmp_path):
    md = "# Part 0\n\n![](figures/fig1.png)\n"
    with pytest.raises(AltTextMissing):
        render_pdf(md, tmp_path / "u.pdf", title="Part 0", version="v1")


def test_real_image_renders_end_to_end(tmp_path):
    from PIL import Image as PILImage

    fig_dir = tmp_path / "figures"
    fig_dir.mkdir()
    img_path = fig_dir / "fig1.png"
    PILImage.new("RGB", (100, 60), color=(200, 30, 30)).save(img_path)

    md = "# Part 0\n\n![a red rectangle test figure](figures/fig1.png)\n"
    out = render_pdf(md, tmp_path / "u.pdf", title="Part 0", version="v1", base_dir=tmp_path)
    assert out.exists()

    doc = fitz.open(out)
    images_found = any(page.get_images(full=True) for page in doc)
    text = "".join(page.get_text() for page in doc)
    doc.close()
    assert images_found, "expected the PDF to embed the figure as an XObject"
    assert "a red rectangle test figure" in text


def test_very_tall_image_is_scaled_to_fit_the_frame_instead_of_raising(tmp_path):
    from PIL import Image as PILImage

    from casebook.render import FRAME_HEIGHT, FRAME_WIDTH, IMAGE_MAX_HEIGHT, IMAGE_MAX_WIDTH

    fig_dir = tmp_path / "figures"
    fig_dir.mkdir()
    img_path = fig_dir / "tall.png"
    iw, ih = 800, 2400
    PILImage.new("RGB", (iw, ih), color=(20, 60, 120)).save(img_path)

    # At the fixed target width, this image's natural height would exceed the
    # usable frame height — confirms the cap is actually needed for this case.
    natural_height = IMAGE_MAX_WIDTH * ih / iw
    assert natural_height > IMAGE_MAX_HEIGHT

    md = "# Part 0\n\n![a very tall portrait drawing sheet](figures/tall.png)\n"
    # Must not raise reportlab.platypus.doctemplate.LayoutError.
    out = render_pdf(md, tmp_path / "u.pdf", title="Part 0", version="v1", base_dir=tmp_path)
    assert out.exists()

    doc = fitz.open(out)
    images_found = any(page.get_images(full=True) for page in doc)
    text = "".join(page.get_text() for page in doc)
    doc.close()
    assert images_found
    assert "a very tall portrait drawing sheet" in text

    # The placement respects the frame: capped height fits within the usable
    # frame, and the scaled-down width stays within both the target and the
    # frame's width.
    assert IMAGE_MAX_HEIGHT <= FRAME_HEIGHT
    assert IMAGE_MAX_WIDTH <= FRAME_WIDTH


def test_image_resolves_against_base_dir_not_cwd(tmp_path, monkeypatch):
    from PIL import Image as PILImage

    content_dir = tmp_path / "content"
    fig_dir = content_dir / "figures"
    fig_dir.mkdir(parents=True)
    img_path = fig_dir / "fig1.png"
    PILImage.new("RGB", (40, 20), color=(10, 10, 10)).save(img_path)

    other_cwd = tmp_path / "elsewhere"
    other_cwd.mkdir()
    monkeypatch.chdir(other_cwd)  # CWD has no "figures/" dir at all

    md = "# Part 0\n\n![a small test figure](figures/fig1.png)\n"
    out = render_pdf(
        md, tmp_path / "u.pdf", title="Part 0", version="v1", base_dir=content_dir
    )
    assert out.exists()
    doc = fitz.open(out)
    images_found = any(page.get_images(full=True) for page in doc)
    doc.close()
    assert images_found


def test_unterminated_fence_raises_with_line_number(tmp_path):
    md = "# Part 0\n\n:::statute 35 U.S.C. § 101\nWhoever invents or discovers.\n"
    with pytest.raises(ValueError) as exc_info:
        render_pdf(md, tmp_path / "u.pdf", title="Part 0", version="v1")
    message = str(exc_info.value)
    assert "unterminated" in message
    assert ":::statute" in message
    assert "35 U.S.C. § 101" in message
    assert "line 3" in message


def test_fence_without_label_renders(tmp_path):
    md = "# Part 0\n\n:::statute\nText with no label at all.\n:::\n"
    out = render_pdf(md, tmp_path / "u.pdf", title="Part 0", version="v1")
    doc = fitz.open(out)
    text = "".join(page.get_text() for page in doc)
    doc.close()
    assert "Text with no label at all." in text


def test_blank_line_in_fence_starts_a_new_paragraph(tmp_path):
    # Regression: the whole fence body used to collapse into one paragraph, so
    # 35 U.S.C. 112(b) ran onto the tail of 112(a) in the Part 2 build.
    md = (
        "# Part 0\n\n"
        ":::statute 35 U.S.C. § 112(a)–(b)\n"
        "(a) In General.— The specification shall contain a written description.\n"
        "\n"
        "(b) Conclusion.— The specification shall conclude with one or more claims.\n"
        ":::\n"
    )
    from casebook.render import _fence_blocks

    blocks = _fence_blocks(
        [
            "(a) In General.— The specification shall contain a written description.",
            "",
            "(b) Conclusion.— The specification shall conclude with one or more claims.",
        ]
    )
    assert len(blocks) == 2
    assert blocks[0].startswith("(a)")
    assert blocks[1].startswith("(b)")

    out = render_pdf(md, tmp_path / "u.pdf", title="Part 0", version="v1")
    doc = fitz.open(out)
    text = "".join(page.get_text() for page in doc)
    doc.close()
    assert "description. (b)" not in text


def test_fence_wrapped_lines_stay_one_paragraph(tmp_path):
    from casebook.render import _fence_blocks

    blocks = _fence_blocks(["A sentence broken", "across two source lines."])
    assert blocks == ["A sentence broken across two source lines."]


def test_fence_with_empty_body_does_not_crash(tmp_path):
    md = "# Part 0\n\n:::statute empty section\n:::\n"
    out = render_pdf(md, tmp_path / "u.pdf", title="Part 0", version="v1")
    assert out.exists()


# --- course-agnostic headings (Major 8) -------------------------------------

HEADINGS = """# A. The Origins of the Nonobviousness Requirement

## Notes and Questions.

### A follow-up note

#### Discussion Questions

Body text after the headings.
"""


def test_no_synthesised_topic_kicker_and_no_letter_stripped_from_the_title(tmp_path):
    """The renderer used to print the literal word "TOPIC" above a level-1
    heading -- "TOPIC A" for "# A. Foo" -- and drop the "A." from the title
    on the way through. Both are conventions of a different course, and the
    strip silently deleted authored text from the page."""
    out = render_pdf(HEADINGS, tmp_path / "u.pdf", title="Part 0", version="v1")
    doc = fitz.open(out)
    text = "".join(page.get_text() for page in doc)
    doc.close()
    flat = re.sub(r"\s+", " ", text)

    assert "TOPIC" not in flat
    # set in capitals, but every word of the authored heading is there
    assert "A. THE ORIGINS OF THE NONOBVIOUSNESS REQUIREMENT" in flat


def test_headings_render_by_level_not_by_matching_their_text(tmp_path):
    """`## Notes and Questions.` (trailing period required) and
    `#### Discussion Questions` used to be matched by exact string. A
    heading that says something else must now be typeset the same way as
    one that says those things."""
    from casebook.render import STYLES, build_story

    matched = build_story(HEADINGS)
    renamed = build_story(
        HEADINGS.replace("Notes and Questions.", "Problems")
        .replace("Discussion Questions", "Questions for Discussion")
    )

    def styles(story):
        return [f.style.name for f in story if hasattr(f, "style")]

    assert styles(matched) == styles(renamed)
    # and the level-3 heading is no longer typeset differently depending on
    # what the level-2 heading above it happened to say
    assert STYLES["subhead"].name in styles(matched)


def test_level_3_heading_renders_as_subhead_uppercased(tmp_path):
    """Owner decision (2026-08): restore the pre-refactor look for `###`
    headings outside a Notes section -- bold sans, uppercased (9.5pt in the
    2026-12 casebook design),
    the `subhead` style -- without reintroducing the removed
    `current_section` state machine or any matching on heading text. Style
    selection depends only on heading level."""
    from casebook.render import STYLES, build_story

    md = "# Part 0\n\n### Supplementary Readings\n\nBody text.\n"
    story = build_story(md)
    headings = [f for f in story if hasattr(f, "style") and f.style.name == STYLES["subhead"].name]
    assert len(headings) == 1
    assert "SUPPLEMENTARY READINGS" in headings[0].text


def test_every_heading_survives_the_content_loss_check(tmp_path):
    """The dropped "A." was exactly the kind of loss verify_pdf exists to
    catch -- text present in the markdown and absent from the page."""
    from casebook.verify import verify_pdf

    out = render_pdf(HEADINGS, tmp_path / "u.pdf", title="Part 0", version="v1")
    assert verify_pdf(out, HEADINGS) == []


def test_star_pagination_is_not_consumed_as_emphasis():
    text = "The opinion continues at *4 and again at *12 of the reporter."
    out = pair_emphasis(text, "*", "i")
    assert out == text
    assert "<i>" not in out


def test_bracketed_star_footnote_marker_is_not_consumed_as_emphasis():
    text = "Decided February 21, 1966.[*]"
    out = pair_emphasis(text, "*", "i")
    assert out == text
    assert "<i>" not in out


def test_legitimate_italics_still_render():
    assert pair_emphasis("*Graham* v. John Deere Co.", "*", "i") == (
        "<i>Graham</i> v. John Deere Co."
    )
    assert pair_emphasis("*id.* at 17.", "*", "i") == "<i>id.</i> at 17."
    assert pair_emphasis("*see* Smith v. Jones.", "*", "i") == "<i>see</i> Smith v. Jones."


def test_bold_still_renders():
    assert pair_emphasis("**Held.**", "**", "b") == "<b>Held.</b>"


def test_star_pagination_and_italics_on_the_same_line_both_behave():
    text = "This holds true, *see id.* at *16, notwithstanding the dissent."
    out = pair_emphasis(text, "*", "i")
    assert out == "This holds true, <i>see id.</i> at *16, notwithstanding the dissent."


def test_unbalanced_emphasis_still_degrades_instead_of_pairing():
    # A lone, genuinely-unbalanced delimiter (odd count after exclusions)
    # is truncated to the leading balanced pairs rather than raising.
    text = "*a* stray *b"
    out = pair_emphasis(text, "*", "i")
    assert out == "<i>a</i> stray *b"


def test_inline_markdown_keeps_italics_when_line_also_has_star_pagination():
    text = "*Graham v. John Deere Co.*, 383 U.S. 1, 4 (1966), citing the record at *4."
    out = inline_markdown(text)
    assert "<i>Graham v. John Deere Co.</i>" in out
    assert "*4" in out


def test_mixed_pagination_and_italics_line_renders_italic_span_in_pdf(tmp_path):
    """End-to-end: a line with both star pagination and legitimate italics
    must not fall back to plain text -- the italic run must actually reach
    the page as an italic font, not merely survive as a string."""
    md = (
        "# Part 0\n\n"
        "As the Court explained in *Graham*, the analysis proceeds at *4 "
        "of the reporter.\n"
    )
    out = render_pdf(md, tmp_path / "u.pdf", title="Part 0", version="v1")
    doc = fitz.open(out)
    italic_span_found = False
    for page in doc:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    if "Graham" in span["text"] and "italic" in span["font"].lower():
                        italic_span_found = True
    text = "".join(page.get_text() for page in doc)
    doc.close()
    assert "*4" in text, "star pagination marker should still be present in the text"
    assert italic_span_found, "expected 'Graham' to render in an italic font"
