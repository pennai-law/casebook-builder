"""Figures inside a case excerpt (`insert` class `figure`) and captioned
apparatus figures (`![alt](src "Caption")`)."""

import json

import fitz  # pymupdf
import pytest
import yaml

from casebook.assemble import AnchorError, assemble, figure_markdown
from casebook.build import build_unit
from casebook.preview import render_preview
from casebook.render import IMAGE_RE, figure_caption, parse_image_attrs, render_pdf
from casebook.specs import SpecError, validate_spec
from casebook.verify import _sentences, verify_case, verify_figures, verify_pdf

RAW = (
    "Justice CLARK delivered the opinion of the Court.\n\n"
    "The patent covers a clamp for vibrating shank plows. The shank is "
    "pivoted to the frame and held down by a spring.\n\n"
    "Counsel for petitioners argued at length.\n\n"
    "We now turn to the question of obviousness under the statute.\n\n"
    "The judgment is affirmed."
)

FIGURE = {
    "type": "insert",
    "class": "figure",
    "after": "held down by a spring.",
    "src": "figures/fig1.png",
    "caption": "The Graham clamp",
    "alt": "Side view of a plow shank clamped to a frame, with a spring rod above the hinge plate.",
    "credit": "U.S. Patent No. 2,627,798, Fig. 1",
}


def spec_with(blocks):
    return {
        "id": "t", "case_name": "Graham v. John Deere Co.", "citation": "383 U.S. 1 (1966)",
        "source": {"provider": "courtlistener", "retrieved": "2026-12-19", "rights": "judicial-opinion"},
        "status": "draft", "blocks": blocks,
    }


BLOCKS = [
    {"type": "keep", "start": "Justice CLARK", "end": "held down by a spring."},
    FIGURE,
    {"type": "omit", "start": "Counsel for", "end": "at length.", "notice": "ellipsis"},
    {"type": "keep", "start": "We now turn", "end": "affirmed."},
]


def _png(path, size=(120, 80)):
    from PIL import Image as PILImage

    path.parent.mkdir(parents=True, exist_ok=True)
    PILImage.new("RGB", size, color=(40, 40, 40)).save(path)
    return path


# --- Schema -----------------------------------------------------------------


def test_schema_accepts_a_full_figure_insert():
    validate_spec(spec_with(BLOCKS))


def test_schema_accepts_a_minimal_figure_insert_without_caption():
    minimal = {k: FIGURE[k] for k in ("type", "class", "after", "src", "alt")}
    validate_spec(spec_with([BLOCKS[0], minimal]))


@pytest.mark.parametrize(
    "change",
    [
        {"alt": None},                       # alt is required
        {"after": None},                     # anchor is required
        {"src": None},                       # source is required
        {"alt": "   "},                      # blank alt
        {"alt": "a ] bracket"},              # would break ![alt]
        {"caption": 'a "quoted" caption'},   # would break the title
        {"credit": "a } brace"},             # would break the attribute block
        {"src": "figures/fig 1.png"},        # whitespace in path
        {"src": "figures/fig1.gif"},         # not png/jpg
        {"width": 0},
        {"width": 1.5},
        {"after": " leading space"},
        {"text": "figures carry no text"},
        {"bogus": 1},
    ],
)
def test_schema_rejects_bad_figure_inserts(change):
    block = dict(FIGURE)
    for key, value in change.items():
        if value is None:
            block.pop(key)
        else:
            block[key] = value
    with pytest.raises(SpecError):
        validate_spec(spec_with([BLOCKS[0], block]))


def test_schema_rejects_figure_fields_on_a_text_insert():
    with pytest.raises(SpecError):
        validate_spec(spec_with([
            BLOCKS[0],
            {"type": "insert", "class": "editorial", "text": "x", "src": "figures/fig1.png"},
        ]))


def test_schema_still_requires_text_on_a_text_insert():
    with pytest.raises(SpecError):
        validate_spec(spec_with([BLOCKS[0], {"type": "insert", "class": "editorial"}]))


# --- Assemble ---------------------------------------------------------------


def test_figure_markdown_form_is_readable_by_the_renderer():
    line = figure_markdown(dict(FIGURE, width=0.6))
    image = IMAGE_RE.match(line)
    assert image
    assert image.group("alt") == FIGURE["alt"]
    assert image.group("src") == FIGURE["src"]
    assert figure_caption(image) == "The Graham clamp"
    assert parse_image_attrs(image.group("attrs")) == {
        "width": 0.6, "credit": "U.S. Patent No. 2,627,798, Fig. 1",
    }


def test_figure_without_caption_assembles_to_an_empty_title():
    block = {k: FIGURE[k] for k in ("type", "class", "after", "src", "alt")}
    image = IMAGE_RE.match(figure_markdown(block))
    assert image and image.group("title") == "" and figure_caption(image) == ""


def test_figure_is_placed_unbracketed_after_the_anchor_paragraph():
    out = assemble(spec_with(BLOCKS), RAW)
    paragraphs = out.markdown.split("\n\n")
    line = figure_markdown(FIGURE)
    assert line in paragraphs
    i = paragraphs.index(line)
    assert paragraphs[i - 1].endswith("held down by a spring.")
    assert paragraphs[i + 1] == ". . ."
    assert f"[{line}]" not in out.markdown
    assert {"class": "figure", "text": "The Graham clamp", "src": "figures/fig1.png",
            "after": "held down by a spring."} in out.audit["inserts"]


def test_mid_paragraph_anchor_places_the_figure_at_the_paragraph_end():
    block = dict(FIGURE, after="clamp for vibrating shank plows.")
    out = assemble(spec_with([BLOCKS[0], block, *BLOCKS[2:]]), RAW)
    paragraphs = out.markdown.split("\n\n")
    i = paragraphs.index(figure_markdown(block))
    assert paragraphs[i - 1].endswith("held down by a spring.")


def test_figure_block_position_in_the_list_does_not_matter():
    moved = [FIGURE, BLOCKS[0], *BLOCKS[2:]]
    assert assemble(spec_with(moved), RAW).markdown == assemble(spec_with(BLOCKS), RAW).markdown


def test_figure_anchored_in_the_last_paragraph_goes_at_the_end():
    block = dict(FIGURE, after="The judgment is affirmed.")
    out = assemble(spec_with([*BLOCKS[:1], *BLOCKS[2:], block]), RAW)
    assert out.markdown.endswith("The judgment is affirmed.\n\n" + figure_markdown(block))


def test_two_figures_on_one_paragraph_keep_spec_order():
    second = dict(FIGURE, src="figures/fig2.png", after="pivoted to the frame")
    out = assemble(spec_with([BLOCKS[0], FIGURE, second, *BLOCKS[2:]]), RAW)
    md = out.markdown
    assert md.index(figure_markdown(FIGURE)) < md.index(figure_markdown(second))


def test_anchor_missing_from_kept_text_is_an_error():
    # Present in the raw text, but only inside the omitted span.
    block = dict(FIGURE, after="argued at length.")
    with pytest.raises(AnchorError, match="0 times in the kept"):
        assemble(spec_with([*BLOCKS[:1], block, *BLOCKS[2:]]), RAW)


def test_ambiguous_anchor_is_an_error():
    block = dict(FIGURE, after="the")
    with pytest.raises(AnchorError, match="exactly once"):
        assemble(spec_with([*BLOCKS[:1], block, *BLOCKS[2:]]), RAW)


def test_anchor_that_also_appears_in_an_insert_is_an_error():
    block = dict(FIGURE, after="held down by a spring.")
    blocks = [
        BLOCKS[0],
        {"type": "insert", "class": "editorial", "text": "held down by a spring."},
        block, *BLOCKS[2:],
    ]
    with pytest.raises(AnchorError, match="insert or heading"):
        assemble(spec_with(blocks), RAW)


def test_preview_marks_the_figure_after_its_anchor():
    preview = render_preview(spec_with(BLOCKS), RAW)
    assert "held down by a spring.{++\n\n" + figure_markdown(FIGURE) in preview


# --- Verify (provenance and pre-render checks) ------------------------------


def test_verify_case_passes_with_a_figure():
    findings = verify_case(spec_with(BLOCKS), RAW)
    assert not [f for f in findings if f.severity == "error"], findings


def test_sentences_expect_caption_and_credit_but_not_alt_or_markup():
    md = assemble(spec_with(BLOCKS), RAW).markdown
    joined = " ".join(_sentences(md))
    assert "The Graham clamp" in joined
    assert "2,627,798, Fig. 1" in joined
    assert "Side view" not in joined
    assert "figures/fig1.png" not in joined and "credit=" not in joined


def test_verify_figures_reports_missing_source_and_bad_lines(tmp_path):
    _png(tmp_path / "figures" / "ok.png")
    components = {
        "a.md": "![fine](figures/ok.png \"Caption\")\n",
        "b.md": "![lost](figures/missing.png)\n",
        "c.md": "![](figures/ok.png)\n",
        "d.md": "![bad attrs](figures/ok.png){colour=red}\n",
        "e.md": "![unterminated(figures/ok.png)\n",
    }
    findings = verify_figures(components, tmp_path)
    messages = " | ".join(f.message for f in findings)
    assert all(f.severity == "error" and f.check == "figure" for f in findings)
    assert "'a.md'" not in messages
    assert "missing.png" in messages and "not found" in messages
    assert "no alt text" in messages
    assert "unknown key 'colour'" in messages
    assert "cannot be read" in messages


# --- Render -----------------------------------------------------------------


def _page_with_image(doc):
    return next(p for p in doc if p.get_images(full=True))


def test_figure_in_a_case_renders_with_caption_and_credit_and_passes_content_check(tmp_path):
    _png(tmp_path / "figures" / "fig1.png")
    md = assemble(spec_with(BLOCKS), RAW).markdown
    pdf = render_pdf(md, tmp_path / "c.pdf", title="Part 4", version="v1", base_dir=tmp_path)
    doc = fitz.open(pdf)
    page = _page_with_image(doc)
    text = page.get_text()
    # The image sits between the two kept paragraphs, centered.
    rect = page.get_image_rects(page.get_images(full=True)[0][0])[0]
    assert abs((rect.x0 + rect.x1) / 2 - page.rect.width / 2) < 2
    assert "The Graham clamp" in text and "2,627,798, Fig. 1" in text
    assert "Side view" not in text  # alt is not printed when a caption is given
    assert text.index("held down by a spring") < text.index("The Graham clamp")
    assert text.index("The Graham clamp") < text.index("2,627,798") < text.index("obviousness")
    doc.close()
    loss = [f for f in verify_pdf(pdf, md) if f.check == "content-loss"]
    assert not loss, [f.message for f in loss]


def test_uncaptioned_figure_prints_no_caption(tmp_path):
    _png(tmp_path / "figures" / "fig1.png")
    block = {k: FIGURE[k] for k in ("type", "class", "after", "src", "alt")}
    md = assemble(spec_with([BLOCKS[0], block, *BLOCKS[2:]]), RAW).markdown
    pdf = render_pdf(md, tmp_path / "c.pdf", title="Part 4", version="v1", base_dir=tmp_path)
    doc = fitz.open(pdf)
    text = "".join(p.get_text() for p in doc)
    assert any(p.get_images(full=True) for p in doc)
    assert "Side view" not in text and "Graham clamp" not in text
    doc.close()


def test_width_fraction_scales_the_figure(tmp_path):
    from casebook.render import FRAME_WIDTH

    _png(tmp_path / "figures" / "fig1.png")
    md = "Text before.\n\n" + figure_markdown(dict(FIGURE, width=0.5)) + "\n\nText after."
    pdf = render_pdf(md, tmp_path / "w.pdf", title="T", version="v1", base_dir=tmp_path)
    doc = fitz.open(pdf)
    page = _page_with_image(doc)
    rect = page.get_image_rects(page.get_images(full=True)[0][0])[0]
    assert abs(rect.width - 0.5 * FRAME_WIDTH) < 1
    doc.close()


def test_apparatus_title_is_printed_as_caption_and_alt_is_not(tmp_path):
    _png(tmp_path / "figures" / "fig1.png")
    md = '![A long screen-reader description of the timeline](figures/fig1.png "Figure 3-1. Secret prior art")\n'
    pdf = render_pdf(md, tmp_path / "a.pdf", title="T", version="v1", base_dir=tmp_path)
    text = "".join(p.get_text() for p in fitz.open(pdf))
    assert "Figure 3-1. Secret prior art" in text
    assert "screen-reader description" not in text


def test_apparatus_without_title_still_prints_alt_as_caption(tmp_path):
    _png(tmp_path / "figures" / "fig1.png")
    md = "![The legacy alt caption](figures/fig1.png)\n"
    pdf = render_pdf(md, tmp_path / "a.pdf", title="T", version="v1", base_dir=tmp_path)
    assert "The legacy alt caption" in "".join(p.get_text() for p in fitz.open(pdf))


def test_bad_attribute_fails_the_render(tmp_path):
    _png(tmp_path / "figures" / "fig1.png")
    with pytest.raises(ValueError, match="width"):
        render_pdf('![x](figures/fig1.png){width=2}\n', tmp_path / "b.pdf",
                   title="T", version="v1", base_dir=tmp_path)


# --- End to end -------------------------------------------------------------


def _write_unit(tmp_path, spec, figure_exists=True):
    if figure_exists:
        _png(tmp_path / "figures" / "fig1.png")
    (tmp_path / "spec.json").write_text(json.dumps(spec))
    (tmp_path / "raw.txt").write_text(RAW)
    unit = {
        "id": "part04", "title": "Part 4: Nonobviousness", "version": "v1",
        "components": [{"kind": "case", "path": "spec.json", "raw": "raw.txt",
                        "rights": "judicial-opinion"}],
    }
    path = tmp_path / "unit.yaml"
    path.write_text(yaml.safe_dump(unit))
    return path


@pytest.mark.requires_typst
def test_build_with_a_case_figure_is_clean(tmp_path):
    unit = _write_unit(tmp_path, spec_with(BLOCKS))
    code, findings, pdf = build_unit(unit, tmp_path / "out")
    assert code == 0, findings
    assert not [f for f in findings if f.severity == "error"]
    assert any(p.get_images(full=True) for p in fitz.open(pdf))


def test_build_stops_before_render_when_the_figure_file_is_missing(tmp_path):
    unit = _write_unit(tmp_path, spec_with(BLOCKS), figure_exists=False)
    code, findings, pdf = build_unit(unit, tmp_path / "out")
    assert code == 1 and pdf is None
    assert any(f.check == "figure" and "not found" in f.message for f in findings)
