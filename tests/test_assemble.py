import pytest
from casebook.assemble import assemble, AnchorError

RAW = (
    "Justice NELSON delivered the opinion of the court.\n"
    "The suit was brought against the defendants for infringement.\n"
    "Messrs. Smith and Jones for petitioners.\n"
    "We now turn to the merits of this long discussion at length.\n"
    "The judgment is affirmed.\n"
)


def spec_with(blocks):
    return {
        "id": "t", "case_name": "T v. U", "citation": "1 U.S. 1",
        "source": {"provider": "cap", "retrieved": "2026-08-14"},
        "status": "draft", "blocks": blocks,
    }


def test_keep_emits_verbatim_source_text():
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
    ])
    out = assemble(spec, RAW)
    assert "Justice NELSON delivered the opinion of the court." in out.markdown
    assert "infringement" not in out.markdown


def test_omit_with_ellipsis_emits_one_ellipsis():
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
        {"type": "omit", "start": "The suit", "end": "infringement.",
         "notice": "ellipsis"},
        {"type": "keep", "start": "The judgment", "end": "affirmed."},
    ])
    out = assemble(spec, RAW)
    assert out.markdown.count(". . .") == 1


def test_adjacent_omissions_collapse_to_one_ellipsis():
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
        {"type": "omit", "start": "The suit", "end": "infringement.",
         "notice": "ellipsis"},
        {"type": "omit", "start": "We now turn", "end": "at length.",
         "notice": "ellipsis"},
        {"type": "keep", "start": "The judgment", "end": "affirmed."},
    ])
    out = assemble(spec, RAW)
    assert out.markdown.count(". . .") == 1


def test_no_ellipsis_category_emits_nothing():
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
        {"type": "omit", "start": "Messrs.", "end": "for petitioners.",
         "notice": "none", "category": "counsel-block"},
        {"type": "keep", "start": "The judgment", "end": "affirmed."},
    ])
    out = assemble(spec, RAW)
    assert ". . ." not in out.markdown
    assert "Messrs." not in out.markdown


def test_editorial_insert_is_bracketed_and_logged():
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
        {"type": "insert", "class": "editorial", "text": "the patentee"},
    ])
    out = assemble(spec, RAW)
    assert "[the patentee]" in out.markdown
    assert out.audit["inserts"] == [{"class": "editorial", "text": "the patentee"}]


def test_deletion_notice_uses_fixed_sentence():
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
        {"type": "omit", "start": "We now turn", "end": "at length.",
         "notice": "deletion-notice", "author": "HOLMES", "opinion_type": "dissent"},
    ])
    out = assemble(spec, RAW)
    assert "Justice HOLMES's dissenting opinion is omitted." in out.markdown


def test_missing_anchor_raises_with_context():
    spec = spec_with([
        {"type": "keep", "start": "Justice SCALIA", "end": "of the court."},
    ])
    with pytest.raises(AnchorError) as exc:
        assemble(spec, RAW)
    assert "Justice SCALIA" in str(exc.value)


def test_retention_is_reported():
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
    ])
    out = assemble(spec, RAW)
    assert 0 < out.audit["retention"] < 1
    assert out.audit["raw_chars"] == len(RAW)


def test_fixes_applied_before_extraction():
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
    ])
    spec["fixes"] = {"NELSON": "NELSON"}
    out = assemble(spec, RAW)
    assert "NELSON" in out.markdown


def test_fix_whose_source_is_absent_raises():
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
    ])
    spec["fixes"] = {"nonexistent-string": "x"}
    with pytest.raises(AnchorError) as exc:
        assemble(spec, RAW)
    assert "nonexistent-string" in str(exc.value)


def test_fix_matching_multiple_occurrences_raises():
    # "the" (lowercase) occurs 4 times in RAW -- not a unique anchor, so a
    # fix keyed on it must raise rather than silently rewriting all 4.
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
    ])
    spec["fixes"] = {"the": "THE"}
    with pytest.raises(AnchorError) as exc:
        assemble(spec, RAW)
    msg = str(exc.value)
    assert "the" in msg
    assert "4" in msg


def test_chained_footnote_renumber_keeps_markers_distinct():
    fn_raw = (
        "Justice NELSON delivered the opinion.[^1] "
        "The court also cites another case.[^2] "
        "A third footnote follows here.[^3]\n"
    )
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "follows here.[^3]"},
        {"type": "footnote", "label": "1", "action": "renumber", "new_label": "2"},
        {"type": "footnote", "label": "2", "action": "renumber", "new_label": "3"},
        {"type": "footnote", "label": "3", "action": "renumber", "new_label": "1"},
    ])
    out = assemble(spec, fn_raw)
    # A naive sequential str.replace() over this cyclic map collapses all
    # three markers into "[^1]" (the last replacement's target), because
    # each rename's output becomes the next rename's input. A correct,
    # single-pass rename keyed on the *original* label keeps all three
    # footnotes distinct and correctly permuted.
    assert "opinion.[^2]" in out.markdown
    assert "another case.[^3]" in out.markdown
    assert "follows here.[^1]" in out.markdown


def test_out_of_order_keep_block_raises():
    # The first block consumes text up to the end of RAW; the second block's
    # start anchor only exists earlier in the document. The forward search
    # from the cursor must be authoritative -- it must raise, not fall back
    # to a global search and extract backward.
    spec = spec_with([
        {"type": "keep", "start": "The judgment", "end": "affirmed."},
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
    ])
    with pytest.raises(AnchorError) as exc:
        assemble(spec, RAW)
    msg = str(exc.value)
    assert "Justice NELSON" in msg
    assert "earlier" in msg
    assert "document order" in msg
