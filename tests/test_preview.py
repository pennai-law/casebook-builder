from casebook.preview import render_preview

RAW = (
    "Justice NELSON delivered the opinion of the court.\n"
    "The suit was brought against the defendants for infringement.\n"
    "The judgment is affirmed.\n"
)


def base_spec(blocks):
    return {
        "id": "t", "case_name": "T v. U", "citation": "1 U.S. 1",
        "source": {"provider": "cap", "retrieved": "2026-08-14"},
        "status": "draft", "blocks": blocks,
    }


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


def test_preview_preserves_every_character_of_raw():
    spec = base_spec([
        {"type": "omit", "start": "The suit", "end": "infringement.",
         "notice": "ellipsis"},
    ])
    out = render_preview(spec, RAW)
    assert out.replace("~~", "") == RAW
