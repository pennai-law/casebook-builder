import pytest
from casebook.assemble import assemble, AnchorError, _apply_fixes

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
        "source": {"provider": "cap", "retrieved": "2026-08-14", "rights": "judicial-opinion"},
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


def test_intra_paragraph_omission_splices_inline_with_ellipsis():
    # Pilot repro: cutting a mid-sentence string cite must not fracture the
    # sentence into three paragraphs -- the ellipsis should splice inline.
    raw = (
        "The claimed invention was obvious in view of the prior art references, "
        "see Smith v. Jones, 1 U.S. 1 (1900); Doe v. Roe, 2 U.S. 2 (1901); "
        "Poe v. Coe, 3 U.S. 3 (1902), and the judgment must therefore be reversed.\n"
    )
    spec = spec_with([
        {"type": "keep", "start": "The claimed invention",
         "end": "prior art references,"},
        {"type": "omit", "start": " see Smith", "end": "3 U.S. 3 (1902),",
         "notice": "ellipsis"},
        {"type": "keep", "start": " and the judgment",
         "end": "must therefore be reversed."},
    ])
    out = assemble(spec, raw)
    assert out.markdown == (
        "The claimed invention was obvious in view of the prior art "
        "references, . . . and the judgment must therefore be reversed."
    )
    assert "\n\n" not in out.markdown


def test_cross_paragraph_omission_stays_standalone():
    raw = "Alpha paragraph ends here.\n\nBravo paragraph text.\n\nCharlie paragraph final.\n"
    spec = spec_with([
        {"type": "keep", "start": "Alpha paragraph", "end": "ends here."},
        {"type": "omit", "start": "Bravo paragraph", "end": "text.",
         "notice": "ellipsis"},
        {"type": "keep", "start": "Charlie paragraph", "end": "final."},
    ])
    out = assemble(spec, raw)
    assert out.markdown == (
        "Alpha paragraph ends here.\n\n. . .\n\nCharlie paragraph final."
    )


def test_no_notice_intra_paragraph_omission_leaves_no_gap():
    # E.g. a star-page marker cut mid-sentence: no ellipsis, no fracture.
    raw = "The court held that *547 the claim was valid and infringed by the defendant.\n"
    spec = spec_with([
        {"type": "keep", "start": "The court held that", "end": "that"},
        {"type": "omit", "start": " *547", "end": "*547",
         "notice": "none", "category": "reporter-page-number"},
        {"type": "keep", "start": " the claim", "end": "the defendant."},
    ])
    out = assemble(spec, raw)
    assert out.markdown == (
        "The court held that the claim was valid and infringed by the defendant."
    )
    assert "*547" not in out.markdown


def test_adjacent_intra_paragraph_omissions_still_collapse_to_one_inline_ellipsis():
    raw = "Alpha text one, see X, Y, Z, and continues with more text right here.\n"
    spec = spec_with([
        {"type": "keep", "start": "Alpha text one,", "end": "one,"},
        {"type": "omit", "start": " see X,", "end": "X,", "notice": "ellipsis"},
        {"type": "omit", "start": " Y,", "end": "Y,", "notice": "ellipsis"},
        {"type": "omit", "start": " Z,", "end": "Z,", "notice": "ellipsis"},
        {"type": "keep", "start": " and continues", "end": "right here."},
    ])
    out = assemble(spec, raw)
    assert out.markdown == (
        "Alpha text one, . . . and continues with more text right here."
    )
    assert out.markdown.count(". . .") == 1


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


# --- counted fixes: systematic OCR damage ----------------------------------


def test_counted_fix_repairs_every_occurrence():
    raw = "NF-êB binds. IêB inhibits NF-êB."
    fixed, applied = _apply_fixes(raw, {"êB": {"to": "κB", "count": 3}})
    assert fixed == "NF-κB binds. IκB inhibits NF-κB."
    assert applied[0]["count"] == 3


def test_counted_fix_fails_when_the_raw_disagrees():
    """The declared count is the safety property: a raw text carrying a
    different number is a changed source, not a fix to apply anyway."""
    raw = "NF-êB binds."
    with pytest.raises(AnchorError) as excinfo:
        _apply_fixes(raw, {"êB": {"to": "κB", "count": 3}})
    assert "declares count 3" in str(excinfo.value)


def test_bare_string_fix_still_requires_exactly_one_match():
    raw = "the reeliner and the reeliner"
    with pytest.raises(AnchorError) as excinfo:
        _apply_fixes(raw, {"reeliner": "recliner"})
    assert "exactly one occurrence" in str(excinfo.value)
