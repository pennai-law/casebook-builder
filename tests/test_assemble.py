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
        "\n[^1]: One.\n\n[^2]: Two.\n\n[^3]: Three.\n"
    )
    # The definitions are kept: a marker with no kept definition is an
    # orphan and is stripped at assembly (companion rule 20).
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "[^3]: Three."},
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
    assert "[^2]: One." in out.markdown and "[^1]: Three." in out.markdown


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


# --- companion rule 20: star pagination and cut footnote markers ------------

from casebook.assemble import strip_orphan_footnote_markers, strip_star_pages


def test_star_page_removed_with_one_space():
    assert strip_star_pages("megestrol *1189 acetate") == ("megestrol acetate", ["*1189"])


def test_star_page_at_paragraph_start():
    assert strip_star_pages("*1332 Here, the")[0] == "Here, the"
    assert strip_star_pages("First.\n\n*1332 Here, the")[0] == "First.\n\nHere, the"


def test_star_page_before_punctuation():
    assert strip_star_pages("claims *27, and")[0] == "claims, and"


def test_double_star_page_removed():
    assert strip_star_pages("the L. Ed. page **1189 begins")[0] == "the L. Ed. page begins"


def test_star_page_after_closing_punctuation_keeps_the_space():
    # CourtListener glues a star page to the footnote marker before it.
    assert strip_star_pages("novelty.[13]*190 The question")[0] == "novelty.[13] The question"


def test_star_page_after_opening_parenthesis():
    assert strip_star_pages("(see Appendix, *27 Fig. 3)")[0] == "(see Appendix, Fig. 3)"


def test_star_page_glued_to_the_next_word():
    # CourtListener sometimes glues the marker to the word after it (Alice:
    # "ideas, *2355id., at"). Three or more digits after whitespace.
    assert strip_star_pages("ideas, *2355id., at")[0] == "ideas, id., at"
    assert strip_star_pages("See, e.g., *2360Diehr, 450")[0] == "See, e.g., Diehr, 450"


def test_emphasis_untouched():
    text = "*35 U.S.C.* and **1.** and [*]"
    assert strip_star_pages(text) == (text, [])


def test_star_page_not_confused_by_later_emphasis():
    text = "megestrol *1189 acetate, as *Graham* holds"
    assert strip_star_pages(text)[0] == "megestrol acetate, as *Graham* holds"


def test_westlaw_pin_cites_are_not_star_pages():
    text = "Post-Trial Order, at *11, *13-14. Id. at *14."
    assert strip_star_pages(text) == (text, [])


def test_claim_asterisks_untouched():
    text = "wherein * denotes a wildcard and claim 1* is marked"
    assert strip_star_pages(text) == (text, [])


def test_anchor_containing_star_still_resolves():
    raw = "Justice X delivered it. The megestrol *1189 acetate formulation works.\n"
    spec = spec_with([
        {"type": "keep", "start": "megestrol *1189", "end": "works."},
    ])
    out = assemble(spec, raw)
    assert out.markdown == "megestrol acetate formulation works."
    assert "*1189" not in out.markdown


FN_RAW = (
    "The court held so.[4] It also held more.[5] And *12 finally this.\n"
    "\n"
    "[4] Kept footnote body.\n"
    "\n"
    "[5] Cut footnote body.\n"
)


def test_orphan_marker_removed_kept_footnote_stays():
    spec = spec_with([
        {"type": "keep", "start": "The court held", "end": "finally this."},
        {"type": "keep", "start": "[4] Kept", "end": "body."},
    ])
    out = assemble(spec, FN_RAW)
    assert out.markdown == (
        "The court held so.[4] It also held more. And finally this.\n\n"
        "[4] Kept footnote body."
    )


def test_caret_form_orphan_marker_removed():
    text = "Held.[^1] More.[^2]\n\n[^1]: Kept."
    assert strip_orphan_footnote_markers(text) == ("Held.[^1] More.\n\n[^1]: Kept.", ["[^2]"])


def test_orphan_marker_spacing():
    assert strip_orphan_footnote_markers("patent[14] involved")[0] == "patent involved"
    assert strip_orphan_footnote_markers("a word [3] and")[0] == "a word and"
    assert strip_orphan_footnote_markers("a word [3].")[0] == "a word."


def test_markdown_link_label_is_not_a_footnote_marker():
    text = "see [1](https://example.com)"
    assert strip_orphan_footnote_markers(text) == (text, [])


def test_audit_lists_removals():
    spec = spec_with([
        {"type": "keep", "start": "The court held", "end": "finally this."},
        {"type": "keep", "start": "[4] Kept", "end": "body."},
    ])
    out = assemble(spec, FN_RAW)
    assert out.audit["star_pages_removed"] == ["*12"]
    assert out.audit["footnote_markers_removed"] == ["[5]"]


# --- addendum: [*] footnote symbols get the same treatment -----------------


def test_orphan_star_symbol_marker_removed():
    text = "Decided February 21, 1966.[*] The opinion follows."
    assert strip_orphan_footnote_markers(text) == (
        "Decided February 21, 1966. The opinion follows.", ["[*]"]
    )


def test_star_symbol_marker_with_kept_definition_stays():
    text = "Decided 1966.[*] The opinion.\n\n[*] Together with No. 37."
    assert strip_orphan_footnote_markers(text) == (text, [])


def test_star_symbol_definition_does_not_keep_numbered_markers():
    text = "Held.[*] More.[1]\n\n[*] Kept."
    assert strip_orphan_footnote_markers(text)[0] == "Held.[*] More.\n\n[*] Kept."


# --- addendum: no ellipsis at the end, before a heading, or before notes ---

ELLIPSIS_RAW = (
    "First kept paragraph.\n"
    "\n"
    "An omitted paragraph.\n"
    "\n"
    "Second kept paragraph.[1]\n"
    "\n"
    "Another omitted paragraph.\n"
    "\n"
    "[1] The kept footnote.\n"
    "\n"
    "[2] An omitted footnote.\n"
)


def test_no_ellipsis_at_end_of_excerpt():
    spec = spec_with([
        {"type": "keep", "start": "First kept", "end": "paragraph."},
        {"type": "omit", "start": "An omitted", "end": "[2] An omitted footnote.",
         "notice": "ellipsis"},
    ])
    out = assemble(spec, ELLIPSIS_RAW)
    assert out.markdown == "First kept paragraph."


def test_no_ellipsis_directly_before_a_heading():
    spec = spec_with([
        {"type": "keep", "start": "First kept", "end": "paragraph."},
        {"type": "omit", "start": "An omitted", "end": "paragraph.",
         "notice": "ellipsis"},
        {"type": "heading", "level": 3, "text": "II."},
        {"type": "keep", "start": "Second kept", "end": "paragraph.[1]"},
    ])
    out = assemble(spec, ELLIPSIS_RAW)
    assert out.markdown == "First kept paragraph.\n\n### II.\n\nSecond kept paragraph."


def test_no_ellipsis_before_the_footnote_block():
    spec = spec_with([
        {"type": "keep", "start": "Second kept", "end": "paragraph.[1]"},
        {"type": "omit", "start": "Another omitted", "end": "paragraph.",
         "notice": "ellipsis"},
        {"type": "keep", "start": "[1] The kept", "end": "footnote."},
    ])
    out = assemble(spec, ELLIPSIS_RAW)
    assert out.markdown == "Second kept paragraph.[1]\n\n[1] The kept footnote."


def test_ellipsis_between_kept_paragraphs_survives():
    spec = spec_with([
        {"type": "keep", "start": "First kept", "end": "paragraph."},
        {"type": "omit", "start": "An omitted", "end": "paragraph.",
         "notice": "ellipsis"},
        {"type": "keep", "start": "Second kept", "end": "paragraph.[1]"},
    ])
    out = assemble(spec, ELLIPSIS_RAW)
    assert out.markdown == "First kept paragraph.\n\n. . .\n\nSecond kept paragraph."
