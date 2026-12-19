import pytest

from casebook.assemble import AnchorError, assemble
from casebook.preview import render_preview

RAW = (
    "Justice NELSON delivered the opinion of the court.\n"
    "The suit was brought against the defendants for infringement.\n"
    "The judgment is affirmed.\n"
)


def base_spec(blocks, fixes=None):
    spec = {
        "id": "t", "case_name": "T v. U", "citation": "1 U.S. 1",
        "source": {"provider": "cap", "retrieved": "2026-08-14", "rights": "judicial-opinion"},
        "status": "draft", "blocks": blocks,
    }
    if fixes:
        spec["fixes"] = fixes
    return spec


def test_omitted_span_is_struck_and_kept_text_is_not():
    spec = base_spec([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
        {"type": "omit", "start": "The suit", "end": "infringement.",
         "notice": "ellipsis"},
        {"type": "keep", "start": "The judgment", "end": "affirmed."},
    ])
    out = render_preview(spec, RAW)
    assert "~~The suit was brought against the defendants for infringement.~~" in out
    assert "~~Justice NELSON" not in out


def test_preview_preserves_every_character_of_fixed_text():
    """The round-trip property holds against the *fixed* text, not the raw
    input verbatim -- render_preview resolves anchors and emits spans against
    whatever `assemble` would resolve them against. With no `fixes` in this
    spec, the fixed text and `raw` are identical, so the property still reads
    as "reproduces RAW" here; test_render_preview_agrees_with_assemble_after_fixes
    below exercises the case where they diverge.
    """
    spec = base_spec([
        {"type": "omit", "start": "The suit", "end": "infringement.",
         "notice": "ellipsis"},
    ])
    out = render_preview(spec, RAW)
    assert out.replace("~~", "") == RAW


def test_multiple_omit_blocks_are_all_struck():
    spec = base_spec([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
        {"type": "omit", "start": "The suit", "end": "defendants",
         "notice": "ellipsis"},
        {"type": "keep", "start": "for infringement.", "end": "for infringement."},
        {"type": "omit", "start": "The judgment", "end": "affirmed.",
         "notice": "ellipsis"},
    ])
    out = render_preview(spec, RAW)
    assert "~~The suit was brought against the defendants~~" in out
    assert "~~The judgment is affirmed.~~" in out
    assert out.replace("~~", "") == RAW


def test_exactly_adjacent_omit_blocks_both_struck_with_no_gap():
    raw = "AAABBBCCCDDD\n"
    spec = base_spec([
        {"type": "omit", "start": "AAA", "end": "BBB", "notice": "ellipsis"},
        {"type": "omit", "start": "CCC", "end": "DDD", "notice": "ellipsis"},
    ])
    out = render_preview(spec, raw)
    assert out == "~~AAABBB~~~~CCCDDD~~\n"
    assert out.replace("~~", "") == raw


def test_trailing_remainder_after_last_block_is_shown_as_unselected():
    spec = base_spec([
        {"type": "omit", "start": "Justice NELSON", "end": "of the court.",
         "notice": "ellipsis"},
    ])
    out = render_preview(spec, RAW)
    # Everything after the single omitted block -- two full sentences --
    # survives untouched and unstruck.
    assert "~~\nThe suit was brought against the defendants for infringement.\nThe judgment is affirmed.\n~~" in out


def test_spec_with_zero_omit_blocks_has_no_strikethrough():
    spec = base_spec([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
        {"type": "keep", "start": "The suit", "end": "affirmed."},
    ])
    out = render_preview(spec, RAW)
    assert "~~" not in out
    assert out == RAW


def test_anchor_error_propagates_rather_than_being_swallowed():
    spec = base_spec([
        {"type": "keep", "start": "NOT IN THE DOCUMENT", "end": "of the court."},
    ])
    with pytest.raises(AnchorError):
        render_preview(spec, RAW)


def test_render_preview_agrees_with_assemble_after_fixes():
    """The regression test for the fixes bug: render_preview must resolve
    anchors and emit text against the same fixed text `assemble` uses, not
    the original raw. The anchor here ("The opinion...") only exists in the
    text *after* the fix is applied -- it is not present in `raw` at all --
    so this also covers the "anchor only findable after fix" failure mode.
    """
    raw = "The opinoin is affirmed.\n"
    spec = base_spec(
        [{"type": "keep", "start": "The opinion", "end": "affirmed."}],
        fixes={"opinoin": "opinion"},
    )

    preview = render_preview(spec, raw)
    preview_text = preview.split("\n\n---\n\n")[0].replace("~~", "").strip()
    assembled_text = assemble(spec, raw).markdown

    assert preview_text == assembled_text
    assert "opinoin" not in preview_text
    assert "~~opinoin~~{++opinion++}" in preview
    assert "opinoin" not in assembled_text


def test_preview_shows_role_marker():
    spec = base_spec([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
        {"type": "omit", "start": "The suit", "end": "infringement.", "notice": "ellipsis"},
        {"type": "keep", "start": "The judgment", "end": "affirmed.", "role": "disposition"},
    ])
    out = render_preview(spec, RAW)
    assert "{++::: disposition++}\nThe judgment is affirmed.\n{++:::++}" in out
    assert out.count("{++::: ") == 1


def test_preview_strikes_the_outer_quotation_marks_of_a_quote_role():
    raw = "He said \u201cAlpha beta.\u201d and left.\n"
    spec = base_spec([
        {"type": "keep", "start": "He said", "end": "said"},
        {"type": "keep", "start": "\u201cAlpha", "end": "beta.\u201d", "role": "quote"},
    ])
    out = render_preview(spec, raw)
    assert "{++::: quote++}\n~~\u201c~~Alpha beta.~~\u201d~~\n{++:::++}" in out


def test_preview_strikes_the_outer_quotation_marks_of_a_claim_role():
    raw = "Claim:\n\n\u201c1. A widget.\u201d\n\nEnd.\n"
    spec = base_spec([
        {"type": "keep", "start": "Claim:", "end": "Claim:"},
        {"type": "keep", "start": "\u201c1. A", "end": "widget.\u201d", "role": "claim"},
    ])
    out = render_preview(spec, raw)
    assert "{++::: claim++}\n~~\u201c~~1. A widget.~~\u201d~~\n{++:::++}" in out
