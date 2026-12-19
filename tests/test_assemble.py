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
    assert strip_orphan_footnote_markers(text, {"1", "2"}) == ("Held.[^1] More.\n\n[^1]: Kept.", ["[^2]"])


def test_orphan_marker_spacing():
    assert strip_orphan_footnote_markers("patent[14] involved", {"14"})[0] == "patent involved"
    assert strip_orphan_footnote_markers("a word [3] and", {"3"})[0] == "a word [3] and"
    assert strip_orphan_footnote_markers("a word [3].", {"3"})[0] == "a word [3]."


def test_markdown_link_label_is_not_a_footnote_marker():
    text = "see [1](https://example.com)"
    assert strip_orphan_footnote_markers(text, {"1"}) == (text, [])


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
    assert strip_orphan_footnote_markers(text, {"*"}) == (
        "Decided February 21, 1966. The opinion follows.", ["[*]"]
    )


def test_star_symbol_marker_with_kept_definition_stays():
    text = "Decided 1966.[*] The opinion.\n\n[*] Together with No. 37."
    assert strip_orphan_footnote_markers(text, {"*"}) == (text, [])


def test_star_symbol_definition_does_not_keep_numbered_markers():
    text = "Held.[*] More.[1]\n\n[*] Kept."
    assert strip_orphan_footnote_markers(text, {"*", "1"})[0] == "Held.[*] More.\n\n[*] Kept."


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


def test_declared_ellipsis_prints_before_a_heading():
    spec = spec_with([
        {"type": "keep", "start": "First kept", "end": "paragraph."},
        {"type": "omit", "start": "An omitted", "end": "paragraph.",
         "notice": "ellipsis"},
        {"type": "heading", "level": 3, "text": "II."},
        {"type": "keep", "start": "Second kept", "end": "paragraph.[1]"},
    ])
    out = assemble(spec, ELLIPSIS_RAW)
    assert out.markdown == "First kept paragraph.\n\n. . .\n\n### II.\n\nSecond kept paragraph."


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


# --- addendum, rule 25: strip_citations ["parallel", "record"] --------------

from casebook.assemble import strip_citations


@pytest.mark.parametrize("before, after", [
    ("KSR, 550 U.S. 398, 127 S.Ct. 1727, 167 L.Ed.2d 705 (2007).",
     "KSR, 550 U.S. 398 (2007)."),
    ("Diehr, 450 U.S. 175, 187, 101 S.Ct. 1048, 67 L.Ed.2d 155 (1981)).",
     "Diehr, 450 U.S. 175, 187 (1981))."),
    ("Alice, 573 U.S. at 217, 134 S.Ct. 2347 (quoting Mayo).",
     "Alice, 573 U.S. at 217 (quoting Mayo)."),
    ("Benson, 409 U.S., at 71-72, 93 S.Ct. 253. And",
     "Benson, 409 U.S., at 71-72. And"),
    ("Graham, 383 U. S. 1, 86 S. Ct. 684, 15 L. Ed. 2d 545 (1966).",
     "Graham, 383 U. S. 1 (1966)."),
    ("In re Schreiber, 128 F.3d 1473, 1477, 44 USPQ2d 1429, 1431 (Fed.Cir.1997).",
     "In re Schreiber, 128 F.3d 1473, 1477 (Fed.Cir.1997)."),
    ("Ex parte X, 123 F.4th 45, 2024 U.S.P.Q.2d 100 (Fed. Cir. 2024).",
     "Ex parte X, 123 F.4th 45 (Fed. Cir. 2024)."),
    # Short forms carry the official page too.
    ("transactions. Id., at 599, 130 S.Ct. 3218. Claim 4",
     "transactions. Id., at 599. Claim 4"),
    ("Benson, supra, at 67, 93 S.Ct. 253 (quoting Rubber-Tip).",
     "Benson, supra, at 67 (quoting Rubber-Tip)."),
    ("Bilski,supra, at 601-602, 130 S.Ct. 3218; see also",
     "Bilski,supra, at 601-602; see also"),
    # CourtListener's HTML sometimes leaves a space before each comma.
    ("Festo, 535 U.S. 722 , 730, 122 S.Ct. 1831 , 152 L.Ed.2d 944 (2002).",
     "Festo, 535 U.S. 722, 730 (2002)."),
    # Nominative reports are official U.S. reports.
    ("O'Reilly v. Morse, 15 How. 62, 112-120, 14 L.Ed. 601 (1854);",
     "O'Reilly v. Morse, 15 How. 62, 112-120 (1854);"),
    ("Rubber-Tip Pencil Co. v. Howard, 20 Wall. 498, 507, 22 L.Ed. 410 (1874)",
     "Rubber-Tip Pencil Co. v. Howard, 20 Wall. 498, 507 (1874)"),
])
def test_parallel_citations_removed(before, after):
    text, removed = strip_citations(before, ["parallel"])
    assert text == after
    assert removed and all(r["kind"] == "parallel" for r in removed)


@pytest.mark.parametrize("text", [
    "under 35 U.S.C. § 103 and § 112.",
    "A. & P. Tea Co. v. Supermarket Corp., 340 U.S. 147, 152 (1950).",
    # No official page yet: the S. Ct. cite is the only usable one.
    "Mayo, 566 U.S. ----, 132 S.Ct. 1289, 182 L.Ed.2d 321 (2012).",
    "Mayo, 566 U.S., at ----, 132 S.Ct., at 1293.",
    # A USPQ cite with no official cite before it is the citation itself.
    "In re Hibberd, 227 U.S.P.Q. 443 (1985).",
    "Myriad, supra, at ----, 133 S.Ct., at 2116.",
    # A short form with a footnote pin is left whole rather than guessed at.
    "Flook,supra, at 593, n. 15, 98 S.Ct. 2522).",
])
def test_parallel_strip_leaves_non_parallels_alone(text):
    assert strip_citations(text, ["parallel"]) == (text, [])


@pytest.mark.parametrize("before, after", [
    ("a total award of $26,641,876.75. J.A. 11533. Thereafter, the court",
     "a total award of $26,641,876.75. Thereafter, the court"),
    ("a lump-sum damages award. See J.A. 15747. ADASA contends",
     "a lump-sum damages award. ADASA contends"),
    ("He testified so. J.A. 10638:17-19. Next",
     "He testified so. Next"),
    ("access that code.\u201d J.A. 13035:12-18, 13036:13-20. He testified",
     "access that code.\u201d He testified"),
    ("affixed. J.A. 3958 at 6:27-36. Kuhno's label",
     "affixed. Kuhno's label"),
    ("the operator. See J.A. 3692 at 14:20-28; J.A. 3963 at 16:28-34. In",
     "the operator. In"),
    ("the jury found infringement (J.A. 57).", "the jury found infringement."),
    ("the examiner rejected it (A123-24), and", "the examiner rejected it, and"),
    ("as the record shows (see A55).", "as the record shows."),
    ("different applications, J.A. 13036:13-20, and that",
     "different applications, and that"),
    ("to a given workstation, see J.A. 3959 at 7:50-52, the encoded",
     "to a given workstation, the encoded"),
])
def test_record_citations_removed(before, after):
    text, removed = strip_citations(before, ["record"])
    assert text == after
    assert removed and all(r["kind"] == "record" for r in removed)


@pytest.mark.parametrize("text", [
    "Kaulbach discloses (in Sample A11) a melt flow rate. Sample A11 has a range.",
    "See Fig. A12. The figure shows",
    "under 35 U.S.C. § 103.",
    "A. & P. Tea Co. v. Supermarket Corp.",
    "the record. Appx123. See Appx 4567.",
])
def test_record_strip_leaves_non_citations_alone(text):
    assert strip_citations(text, ["record"]) == (text, [])


def test_strip_citations_does_nothing_without_the_switch():
    text = "KSR, 550 U.S. 398, 127 S.Ct. 1727 (2007). J.A. 5."
    assert strip_citations(text, []) == (text, [])
    assert strip_citations(text, ["record"])[0] == "KSR, 550 U.S. 398, 127 S.Ct. 1727 (2007)."


CITE_RAW = (
    "The Court held in KSR, 550 U.S. 398, 418, 127 S.Ct. 1727, 167 L.Ed.2d 705 "
    "(2007), that the claim was obvious. J.A. 57. The jury agreed (J.A. 58).\n"
)


def test_assemble_strips_citations_when_the_spec_asks():
    spec = spec_with([{"type": "keep", "start": "The Court", "end": "(J.A. 58)."}])
    spec["strip_citations"] = ["parallel", "record"]
    out = assemble(spec, CITE_RAW)
    assert out.markdown == (
        "The Court held in KSR, 550 U.S. 398, 418 (2007), that the claim was "
        "obvious. The jury agreed."
    )
    assert [{"kind": c["kind"], "text": c["text"]} for c in out.audit["citations_removed"]] == [
        {"kind": "parallel", "text": "127 S.Ct. 1727, 167 L.Ed.2d 705"},
        # In the order applied: parentheticals, then citation sentences.
        {"kind": "record", "text": "(J.A. 58)"},
        {"kind": "record", "text": "J.A. 57."},
    ]


def test_assemble_leaves_citations_without_the_switch():
    spec = spec_with([{"type": "keep", "start": "The Court", "end": "(J.A. 58)."}])
    out = assemble(spec, CITE_RAW)
    assert out.markdown == CITE_RAW.strip()
    assert out.audit["citations_removed"] == []


def test_strip_citations_rejects_unknown_kinds_in_the_schema():
    from casebook.specs import SpecError

    spec = spec_with([{"type": "keep", "start": "The Court", "end": "(J.A. 58)."}])
    spec["strip_citations"] = ["parallel", "everything"]
    with pytest.raises(SpecError):
        assemble(spec, CITE_RAW)


def test_record_sentence_at_line_start_takes_its_space_and_nothing_else():
    text = "J.A. 12. The court agreed.\n\n    an indented claim line, J.A. 5."
    assert strip_citations(text, ["record"])[0] == (
        "The court agreed.\n\n    an indented claim line, J.A. 5."
    )


# --- fix round 1: only a footnote the source defines is a cut footnote ------

from casebook.assemble import source_footnote_labels


def test_source_footnote_labels_reads_definition_lines_only():
    raw = "Held.[1] See Chisum \u00a7 7.03[2].\n\n[1] A note.\n\n[^3]: Another.\n\n[*] Star note.\n"
    assert source_footnote_labels(raw) == {"1", "3", "*"}


@pytest.mark.parametrize("kept", [
    # The Court's bracketed alteration inside a quotation (Amgen).
    "beyond the narrow scope of the [26] working examples",
    # Treatise subsections (Amgen, Griffith).
    "3 Chisum on Patents \u00a77.03[1], pp. 7\u201318",
    "D. Chisum, Patents \u00a7 10.07[2] at 10-122",
    # A claim-element label.
    "a method comprising: [1] heating the mixture",
])
def test_bracketed_numbers_in_a_case_without_footnotes_survive(kept):
    raw = f"Justice X delivered it. {kept} and more.\n"
    spec = spec_with([{"type": "keep", "start": "Justice X", "end": "and more."}])
    out = assemble(spec, raw)
    assert kept in out.markdown
    assert out.audit["footnote_markers_removed"] == []


def test_bracketed_number_without_a_source_definition_survives_beside_cut_footnotes():
    raw = (
        "Held.[4] See Chisum \u00a7 7.03[1] and more.[5]\n\n"
        "[4] Kept note.\n\n[5] Cut note.\n"
    )
    spec = spec_with([
        {"type": "keep", "start": "Held.", "end": "more.[5]"},
        {"type": "keep", "start": "[4] Kept", "end": "note."},
    ])
    out = assemble(spec, raw)
    assert out.markdown == "Held.[4] See Chisum \u00a7 7.03[1] and more.\n\n[4] Kept note."
    assert out.audit["footnote_markers_removed"] == ["[5]"]


def test_ellipsis_survives_before_a_keep_that_only_looks_like_a_note():
    # The keep opens with "[1] " but the source never defines a footnote 1
    # (the "[1]" sits mid-line, as a claim-element label), so this is not
    # the footnote block and the omission keeps its ellipsis.
    raw = "First.\n\nOmitted.\n\nThe claim reads: [1] heating the mixture.\n"
    spec = spec_with([
        {"type": "keep", "start": "First.", "end": "First."},
        {"type": "omit", "start": "Omitted.", "end": "Omitted.", "notice": "ellipsis"},
        {"type": "keep", "start": "[1] heating", "end": "mixture."},
    ])
    out = assemble(spec, raw)
    assert out.markdown == "First.\n\n. . .\n\n[1] heating the mixture."


# --- fix round 1, Polk: "pins" strips Westlaw/LEXIS star pins and slip-op pages


@pytest.mark.parametrize("before, after", [
    ("Rule 12(c) Order, 2021 WL 4148651, at *6. In its ruling",
     "Rule 12(c) Order, 2021 WL 4148651. In its ruling"),
    ("obligations.\" Id. at *14. Pursuant", "obligations.\" Id. Pursuant"),
    ("Summary Judgment Order, at *11-12. On appeal", "Summary Judgment Order. On appeal"),
    ("Post-Trial Order, at *11, *13-14. It explained", "Post-Trial Order. It explained"),
    ("Post-Trial Memorandum, at *1 n. 1. TWi does not", "Post-Trial Memorandum. TWi does not"),
    ("convincing, id. at *19 n. 20, and, regardless", "convincing, id., and, regardless"),
    ("See Post-Trial Memorandum, at *19 & n. 20. In re", "See Post-Trial Memorandum. In re"),
    ("Meds. Co., 2014 WL 1292802, at *2, 2014 U.S. Dist. LEXIS 41190, at *8 (D. Del.)",
     "Meds. Co., 2014 WL 1292802, 2014 U.S. Dist. LEXIS 41190 (D. Del.)"),
    ("ITC Decision, 2022 WL 142328, at *7 (citing BASF)", "ITC Decision, 2022 WL 142328 (citing BASF)"),
    ("Id., slip op. at 22. The parties", "Id. The parties"),
    ("Infringement Order, slip op. at 11. Because", "Infringement Order. Because"),
    ("the order slip op. at 12\u201313 says", "the order says"),
    ("the Board's Decision, Slip Op. at 7.", "the Board's Decision."),
    ("Cuozzo, supra, at ___ (slip op., at 15). When", "Cuozzo, supra. When"),
    ("Cuozzo, 579 U. S., at ___ (slip op., at 16). The Board", "Cuozzo, 579 U. S., at ___ (slip op., at 16). The Board"),
    ("(ROBERTS, C. J., dissenting) (slip op., at 12). Today", "(ROBERTS, C. J., dissenting). Today"),
])
def test_pins_removed(before, after):
    text, removed = strip_citations(before, ["pins"])
    assert text == after
    if before != after:
        assert removed and all(r["kind"] == "pins" for r in removed)
    else:
        assert not removed


@pytest.mark.parametrize("text", [
    "Graham, 383 U.S. at 17. Id. at 1195.",
    "See id. at 1195 n. 3; Chisum, supra, n. 4.",
    "megestrol *1189 acetate",  # a star page is the other stripper's
    "(Slip Opinion) OCTOBER TERM, 2015",
    "a slip of the pen at 5 o'clock",
    "wherein * marks claim 1 at * positions",
    # A broken range (Helsinn's "at *51-") is not a whole pin.
    "the critical date. Id., at ---- - ----, at *51-.",
])
def test_pins_leave_non_pins_alone(text):
    assert strip_citations(text, ["pins"]) == (text, [])


def test_pins_are_off_unless_asked_for():
    text = "Order, 2021 WL 4148651, at *6. Id., slip op. at 22."
    assert strip_citations(text, ["parallel", "record"]) == (text, [])


def test_assemble_and_schema_accept_pins():
    raw = "Justice X delivered it. See Order, 2021 WL 4148651, at *6. Done.\n"
    spec = spec_with([{"type": "keep", "start": "Justice X", "end": "Done."}])
    spec["strip_citations"] = ["pins"]
    out = assemble(spec, raw)
    assert out.markdown == "Justice X delivered it. See Order, 2021 WL 4148651. Done."
    assert out.audit["citations_removed"] == [{"kind": "pins", "text": ", at *6", "removed": ", at *6"}]


# --- structural roles --------------------------------------------------------

from casebook.assemble import ROLE_FENCE_RE


def test_assemble_wraps_role_block():
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
        {"type": "omit", "start": "The suit", "end": "merits of this long discussion at length.",
         "notice": "none", "category": "source-statement"},
        {"type": "keep", "start": "The judgment is ", "end": "affirmed.", "role": "disposition"},
    ])
    md = assemble(spec, RAW).markdown
    assert md.endswith("\n\n::: disposition\nThe judgment is affirmed.\n:::")
    assert md.startswith("Justice NELSON delivered the opinion of the court.")


def test_role_spanning_paragraphs_wraps_whole_span():
    raw = "Intro.\n\nFirst para of claim.\n\nSecond para of claim.\n\nOutro.\n"
    spec = spec_with([
        {"type": "keep", "start": "Intro.", "end": "Intro."},
        {"type": "keep", "start": "First para", "end": "of claim.\n\nSecond para of claim.",
         "role": "claim"},
        {"type": "keep", "start": "Outro.", "end": "Outro."},
    ])
    md = assemble(spec, raw).markdown
    assert md == (
        "Intro.\n\n::: claim\nFirst para of claim.\n\nSecond para of claim.\n:::\n\nOutro."
    )


def test_role_fence_is_on_its_own_lines_after_inline_omission():
    # An intra-paragraph omission splices inline; a role block must still
    # start and end on its own lines.
    raw = "Alpha beta gamma delta epsilon zeta.\n"
    spec = spec_with([
        {"type": "keep", "start": "Alpha", "end": "beta"},
        {"type": "omit", "start": " gamma", "end": "delta", "notice": "ellipsis"},
        {"type": "keep", "start": "epsilon", "end": "epsilon", "role": "claim"},
        {"type": "keep", "start": "zeta", "end": "zeta."},
    ])
    md = assemble(spec, raw).markdown
    assert md == "Alpha beta . . .\n\n::: claim\nepsilon\n:::\n\nzeta."


def test_ellipsis_before_role_fence_still_prints():
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
        {"type": "omit", "start": "The suit", "end": "merits of this long discussion at length.",
         "notice": "ellipsis"},
        {"type": "keep", "start": "The judgment is ", "end": "affirmed.", "role": "disposition"},
    ])
    md = assemble(spec, RAW).markdown
    assert md.endswith("of the court. . . .\n\n::: disposition\nThe judgment is affirmed.\n:::")


def test_ellipsis_before_real_heading_prints_with_roles_present():
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court.", "role": "claim"},
        {"type": "omit", "start": "The suit", "end": "at length.", "notice": "ellipsis"},
        {"type": "heading", "level": 2, "text": "II"},
        {"type": "keep", "start": "The judgment is ", "end": "affirmed."},
    ])
    md = assemble(spec, RAW).markdown
    assert ". . ." in md
    assert "::: claim\nJustice NELSON delivered the opinion of the court.\n:::\n\n. . .\n\n## II" in md


def test_role_fences_survive_the_stripping_stage():
    raw = "Intro 35 U.S.C. *102* text [*] here.\n\n*12 Star page.\n\nTail.\n"
    spec = spec_with([
        {"type": "keep", "start": "Intro", "end": "Tail.", "role": "claim"},
    ])
    md = assemble(spec, raw).markdown
    assert md.startswith("::: claim\n") and md.endswith("\n:::")
    assert len(ROLE_FENCE_RE.findall(md)) == 2


def test_role_fence_regex_matches_open_and_close_only():
    assert ROLE_FENCE_RE.fullmatch("::: claim")
    assert ROLE_FENCE_RE.fullmatch("::: subdivision")
    assert ROLE_FENCE_RE.fullmatch("::: disposition")
    assert ROLE_FENCE_RE.fullmatch("::: quote")
    assert ROLE_FENCE_RE.fullmatch(":::")
    assert not ROLE_FENCE_RE.fullmatch("::: holding")
    assert not ROLE_FENCE_RE.search("see ::: claim in text")


GOLDEN_NO_ROLES = (
    "Justice NELSON delivered the opinion of the court. . . . The judgment is affirmed."
)


def test_specs_without_roles_assemble_byte_identically():
    # Golden output captured before roles existed.
    spec = spec_with([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court."},
        {"type": "omit", "start": "The suit", "end": "at length.", "notice": "ellipsis"},
        {"type": "keep", "start": "The judgment", "end": "affirmed."},
    ])
    assert assemble(spec, RAW).markdown == GOLDEN_NO_ROLES


def test_role_span_with_blank_lines_in_anchors_keeps_fences_tight():
    raw = "Intro.\n\nClaim text.\n\nOutro.\n"
    spec = spec_with([
        {"type": "keep", "start": "Intro.", "end": "Intro."},
        {"type": "keep", "start": "\n\nClaim", "end": "text.\n\n", "role": "claim"},
        {"type": "keep", "start": "Outro.", "end": "Outro."},
    ])
    md = assemble(spec, raw).markdown
    assert md == "Intro.\n\n::: claim\nClaim text.\n:::\n\nOutro."


def test_figure_in_non_final_paragraph_of_role_span_sits_inside_fence():
    raw = "Intro.\n\nFirst para of claim.\n\nSecond para of claim.\n\nOutro.\n"
    spec = spec_with([
        {"type": "keep", "start": "Intro.", "end": "Intro."},
        {"type": "keep", "start": "First para", "end": "Second para of claim.", "role": "claim"},
        {"type": "insert", "class": "figure", "after": "First para of claim.",
         "src": "fig.png", "alt": "A figure"},
        {"type": "keep", "start": "Outro.", "end": "Outro."},
    ])
    md = assemble(spec, raw).markdown
    fig = md.index("![A figure]")
    assert md.index("::: claim") < fig < md.index("Second para of claim.") < md.rindex("\n:::")


QUOTE_RAW = (
    "The court said \u201cAlpha beta gamma \u2018inner words\u2019 delta.\u201d and went on.\n"
)


def _quote_spec(raw_start="\u201cAlpha", raw_end="delta.\u201d"):
    return spec_with([
        {"type": "keep", "start": "The court said", "end": "said"},
        {"type": "keep", "start": raw_start, "end": raw_end, "role": "quote"},
        {"type": "keep", "start": "and went", "end": "on."},
    ])


def test_quote_role_lifts_inline_quotation():
    out = assemble(_quote_spec(), QUOTE_RAW)
    assert out.markdown == (
        "The court said\n\n::: quote\nAlpha beta gamma \u2018inner words\u2019 delta.\n:::"
        "\n\nand went on."
    )


def test_quote_role_strips_outer_quotation_marks_only():
    md = assemble(_quote_spec(), QUOTE_RAW).markdown
    assert "\u2018inner words\u2019" in md
    assert "\u201c" not in md and "\u201d" not in md


def test_quote_role_handles_straight_and_curly_marks():
    from casebook.assemble import lift_quotation
    assert lift_quotation('"Alpha beta."') == ("Alpha beta.", True)
    assert lift_quotation("\u201cAlpha beta.\u201d") == ("Alpha beta.", True)
    # a closing footnote reference after the mark does not hide the pair
    assert lift_quotation("\u201cAlpha beta.\u201d[^3]") == ("Alpha beta.[^3]", True)
    # two quotations in one span are not one wrapped quotation
    two = "\u201cAlpha\u201d and \u201cBeta\u201d"
    assert lift_quotation(two) == (two, False)
    # no marks, one mark, or ambiguous straight marks: untouched
    for text in ("Alpha beta.", "\u201cAlpha beta.", 'Alpha "x" beta."', '"A "x" b."'):
        assert lift_quotation(text) == (text, False)


def test_quote_role_records_each_lifted_quotation_in_the_audit():
    audit = assemble(_quote_spec(), QUOTE_RAW).audit
    assert audit["quotations_lifted"] == [
        {"words": 6, "marks_removed": True, "marks": "\u201c\u201d",
         "text": "Alpha beta gamma \u2018inner words\u2019 delta."}
    ]


def test_quote_role_without_marks_is_fenced_and_recorded():
    raw = "As follows: Alpha beta gamma delta. End.\n"
    spec = spec_with([
        {"type": "keep", "start": "As follows:", "end": "follows:"},
        {"type": "keep", "start": "Alpha", "end": "delta.", "role": "quote"},
        {"type": "keep", "start": "End.", "end": "End."},
    ])
    out = assemble(spec, raw)
    assert "::: quote\nAlpha beta gamma delta.\n:::" in out.markdown
    assert out.audit["quotations_lifted"][0]["marks_removed"] is False


def test_quote_word_count_ignores_bare_punctuation():
    from casebook.assemble import quote_word_count
    assert quote_word_count("Alpha . . . beta \u2014 gamma") == 3


# --- fix A (Part 4 review): record-cite gaps, `,”` periods, star-page splits,
# claim quotation marks ------------------------------------------------------


@pytest.mark.parametrize("before, after", [
    # page:line ranges that cross a page
    ("interaction design.\u201d J.A. 11982:23-11983:2. Samsung points",
     "interaction design.\u201d Samsung points"),
    # a paragraph pin after the page range
    ("onto a wire. J.A. 1150-1151 at \u00b6 32. Claim 1 of",
     "onto a wire. Claim 1 of"),
    # a parenthetical that only explains the record cite goes with it
    ("of claim 8.\u201d J.A. 57 (citing J.A. 10640-52).\n\n. . .",
     "of claim 8.\u201d\n\n. . ."),
    ("solutions.\u201d J.A. 57 (quoting J.A. 10638-39). While the expert",
     "solutions.\u201d While the expert"),
    ("See J.A. 56-57 (JMOL Order citing several Samsung documents). Such internal",
     "(JMOL Order citing several Samsung documents). Such internal"),
    # a string of record cites, each identified by exhibit
    ("the alternatives. See supra J.A. 50950 (PTX 119); J.A. 51028, 51084 (PTX 120); "
     "J.A. 51289 (PTX 121); J.A. 57 (JMOL Order citing PTX 157); J.A. 51603 (PTX 219). "
     "And many",
     "the alternatives. (JMOL Order citing PTX 157) (PTX 219). And many"),
    # a "(quoting J.A. ...)" parenthetical after a non-record cite
    ("inadvertently.\u201d Samsung Br. 35-36 (quoting J.A. 20743).",
     "inadvertently.\u201d"),
    ("commercial success,\u2019\" Maj. Op. 1378 (quoting J.A. 57), and \"by",
     "commercial success,\u2019\" Maj. Op. 1378, and \"by"),
    # a J.A. clause after a closing quotation mark
    ("provided \"improved efficiency,\" J.A. 1959, but cited",
     "provided \"improved efficiency,\" but cited"),
    ("distributions,\u201d J.A. 50-51, the Board also", "distributions,\u201d the Board also"),
    # the court's own "JA" short form, and bare "JA5970"
    ("not been evaluated.\u201d Joint Appendix (\u201cJA\u201d) 5957 (Megace ES); "
     "JA5970 (Megace OS).\n\n. . .",
     "not been evaluated.\u201d (Megace ES) (Megace OS).\n\n. . ."),
    # a J.A. cite ending a list item, after a comma-quote and after a comma
    ("erroneous unlock,\u201d J.A. 50950;\n\n\u2022 PTX 121 at 100:",
     "erroneous unlock\u201d;\n\n\u2022 PTX 121 at 100:"),
    ("like the iPhone, J.A. 57 (JMOL Order citing PTX 157);\n\n\u2022 PTX 219",
     "like the iPhone (JMOL Order citing PTX 157);\n\n\u2022 PTX 219"),
])
def test_fix_a_record_citations_removed(before, after):
    assert strip_citations(before, ["record"])[0] == after


def test_citations_omitted_signal_survives_its_record_cite():
    # "(citations omitted)" is the court's signal about the quoted passage,
    # not an explanation of the record cite: only the cite goes.
    text = "the sliding [toggle] mechanism.\u201d\n:::\n\nJ.A. 55 (citations omitted).\n\n. . ."
    assert strip_citations(text, ["record"])[0] == (
        "the sliding [toggle] mechanism.\u201d\n:::\n\n(citations omitted).\n\n. . ."
    )
    inline = "as the court held.\u201d J.A. 55 (citations omitted). Next"
    assert strip_citations(inline, ["record"])[0] == (
        "as the court held.\u201d (citations omitted). Next"
    )


@pytest.mark.parametrize("text", [
    "Samsung documents). Such",
    # exhibit lists the court sets out are opinion text
    "\u2022 PTX 119 at 11: presentation prepared by Samsung\u2019s design team",
    "a Japanese JA standard and JAX 12",
])
def test_fix_a_record_strip_leaves_these_alone(text):
    assert strip_citations(text, ["record"]) == (text, [])


def test_removing_a_cite_after_comma_quote_keeps_the_sentence_period():
    text = "the range of Sample A11,\u201d J.A. 50. The Board"
    assert strip_citations(text, ["record"])[0] == "the range of Sample A11.\u201d The Board"
    straight = 'the range of Sample A11," J.A. 50.\n\nNext.'
    assert strip_citations(straight, ["record"])[0] == 'the range of Sample A11."\n\nNext.'


@pytest.mark.parametrize("before, after", [
    ("location on\n\n*1050\n\nthe touch", "location on the touch"),
    ("is, is\n\n*1051\n\njust a very", "is, is just a very"),
    ("speeds with\n\n*1376\n\nKaulbach discloses", "speeds with Kaulbach discloses"),
    ("the jury\u2019s\n\n*1055\n\nfact finding", "the jury\u2019s fact finding"),
])
def test_star_page_that_split_a_sentence_rejoins_it(before, after):
    assert strip_star_pages(before)[0] == after


@pytest.mark.parametrize("text", [
    "The claim is valid.\n\n*1050\n\nWe turn next",
    "B. The \u2019721 Patent\n\n*1050\n\nWe turn next",
    "as follows:\n\n*1050\n\nthe first",
    "erroneous unlock,\u201d J.A. 50950;\n\n*1052\n\n\u2022 PTX 120",
    ":::\n\n*1050\n\nthe next",
    "the end of a note\n\n*1050\n\n[12] A note.",
    # fix H: the last-word branch needs a function word or a comma
    "A. Claim construction\n\n*1050\n\nThe district court construed",
    "1. Commercial success\n\n*1050\n\nSamsung argues",
    "the touch screen (emphasis added)\n\n*1050\n\nThe jury",
    "OPINION\n\n*1050\n\nthe court",
    "claim\n\n*1380\n\n1 and Kaulbach",
])
def test_star_page_between_real_paragraphs_does_not_join(text):
    out = strip_star_pages(text)[0]
    assert "\n\n" in out and "*10" not in out


def test_claim_role_strips_outer_quotation_marks():
    raw = "Claim 1 reads:\n\n\u201c1. A widget comprising a \u2018gear\u2019.\u201d\n\nEnd.\n"
    spec = spec_with([
        {"type": "keep", "start": "Claim 1", "end": "reads:"},
        {"type": "keep", "start": "\u201c1. A", "end": "\u2019.\u201d", "role": "claim"},
        {"type": "keep", "start": "End.", "end": "End."},
    ])
    out = assemble(spec, raw)
    assert "::: claim\n1. A widget comprising a \u2018gear\u2019.\n:::" in out.markdown
    assert out.audit["claim_quotes_lifted"] == [
        {"marks_removed": True, "marks": "\u201c\u201d",
         "text": "1. A widget comprising a \u2018gear\u2019."}
    ]
    assert out.audit["quotations_lifted"] == []


def test_figure_anchored_on_a_lifted_claim_mark_still_places():
    # Hotchkiss and Egbert anchor a figure on the claim's closing mark.
    raw = 'Claim:\n\n"1. A knob of clay."\n\nEnd.\n'
    spec = spec_with([
        {"type": "keep", "start": "Claim:", "end": "Claim:"},
        {"type": "keep", "start": '"1. A', "end": 'clay."', "role": "claim"},
        {"type": "insert", "class": "figure", "after": 'knob of clay."',
         "src": "fig.png", "alt": "A knob"},
        {"type": "keep", "start": "End.", "end": "End."},
    ])
    md = assemble(spec, raw).markdown
    assert md.index("1. A knob of clay.") < md.index("![A knob]") < md.index("End.")
    import casebook.verify as v
    assert v._expected_markdown(spec, raw) == md


# --- fix H: review of fix A ---------------------------------------------------

from casebook.assemble import strip_star_pages_with_joins


@pytest.mark.parametrize("text", [
    # single curly quotes count as quoting
    # a lower-case free-text note is not on the allow-list
    # bare "JA 400" with a space, not after a signal or ";"
    "an LED (JA 2) assembly",
    "the device, JA 400, was sold",
    "See Fig. 3. JA 12. Next",
    "compound (A123) as a white solid",
    "labelled (A12, A13) in the table",
])
def test_fix_h_record_strip_leaves_these_alone(text):
    assert strip_citations(text, ["record"]) == (text, [])


@pytest.mark.parametrize("before, after", [
    ("The expert agreed. J.A. 5 (cleaned up). Next", "The expert agreed. (cleaned up). Next"),
    ("The expert agreed. J.A. 5 (emphasis ours). Next", "The expert agreed. (emphasis ours). Next"),
    ("The expert agreed. J.A. 5 (footnote removed). Next", "The expert agreed. (footnote removed). Next"),
    # allow-listed identifying parentheticals still go with their cite
    ("held so. J.A. 5 (DTX 12). Next", "held so. Next"),
    ("held so. J.A. 5 (Ex. 4). Next", "held so. Next"),
    ("held so. J.A. 5 (Trial Tr. 45). Next", "held so. (Trial Tr. 45). Next"),
    ("held so. J.A. 5 (Smith Decl.). Next", "held so. (Smith Decl.). Next"),
    ("held so. J.A. 5 (jury instruction 12). Next", "held so. (jury instruction 12). Next"),
    ("held so. J.A. 5 (Megace ES). Next", "held so. (Megace ES). Next"),
    # the space form after a signal or a semicolon
    ("as found. See JA 12. Next", "as found. Next"),
    ("as found. JA5; JA 6. Next", "as found. Next"),
    # A pages with a range or a signal
    ("the examiner rejected it (A123-24), and", "the examiner rejected it, and"),
    ("as the record shows (see A55).", "as the record shows."),
])
def test_fix_h_record_citations_removed(before, after):
    assert strip_citations(before, ["record"])[0] == after


def test_star_page_inside_prose_with_a_small_number_is_not_a_page():
    assert strip_star_pages("claims 1 and *2 are") == ("claims 1 and *2 are", [])
    # corroborated by a neighbouring marker, a small number is a page
    assert strip_star_pages("the Court *3 held, as *4 it said")[0] == "the Court held, as it said"
    # alone on its line it is a page
    assert strip_star_pages("First.\n\n*2\n\nSecond.")[1] == ["*2"]


def test_star_rejoin_function_word_or_comma():
    assert strip_star_pages("a housing having a slot,\n\n*12\n\nA lever pivots")[0] == (
        "a housing having a slot, A lever pivots"
    )
    assert strip_star_pages("held by the court in\n\n*1050\n\nGraham that")[0] == (
        "held by the court in\n\n\n\nGraham that"
    )
    assert strip_star_pages("the patents of\n\n*1050\n\nGraham were")[0] == (
        "the patents of Graham were"
    )


def test_star_rejoin_never_inside_a_claim_fence():
    text = "::: claim\n1. A device comprising:\n\na housing,\n\n*12\n\na lever, and\n\na spring.\n:::"
    out = strip_star_pages(text)[0]
    assert "a housing,\n\n*12\n\na lever" in out


def test_star_rejoin_is_recorded_with_both_edges():
    text, removed, joins = strip_star_pages_with_joins("the location on\n\n*1050\n\nthe touch screen")
    assert text == "the location on the touch screen"
    assert removed == ["*1050"]
    assert joins == [{"marker": "*1050", "before": "the location on", "after": "the touch screen"}]


def test_two_standalone_star_markers_rejoin_cleanly():
    assert strip_star_pages("ends with the\n\n*1050\n\n*1051\n\nnext word")[0] == (
        "ends with the next word"
    )
    # not a join: both markers go, no stray space
    out = strip_star_pages("It ends.\n\n*1050\n\n*1051\n\nNext.")[0]
    assert out.replace("\n", "") == "It ends.Next." and " \n" not in out


def test_assemble_audits_star_page_rejoins():
    raw = "The device locates on\n\n*1050\n\nthe touch screen.\n"
    spec = spec_with([{"type": "keep", "start": "The device", "end": "screen."}])
    out = assemble(spec, raw)
    assert out.audit["star_pages_rejoined"][0]["marker"] == "*1050"


@pytest.mark.parametrize("before, after", [
    ('opinions. J.A. 15675 (Q: "You have no opinion?" A: "No.").', 'opinions. (Q: "You have no opinion?" A: "No.").'),
    ("The expert agreed. J.A. 5 (testifying that no skilled artisan would combine the references). Next", "The expert agreed. (testifying that no skilled artisan would combine the references). Next"),
    ("The expert agreed. J.A. 5 (conceding obviousness). Next", "The expert agreed. (conceding obviousness). Next"),
    ("The expert agreed, J.A. 5 (admitting the iPhone embodied claim 8), and the jury found", "The expert agreed (admitting the iPhone embodied claim 8), and the jury found"),
    ("The expert agreed. J.A. 5 (describing the Tr. 45 exhibit as decisive). Next", "The expert agreed. (describing the Tr. 45 exhibit as decisive). Next"),
    ("The expert agreed. J.A. 5 (Q: ‘Is it?’ A: ‘No.’). Next", "The expert agreed. (Q: ‘Is it?’ A: ‘No.’). Next"),
    ("The expert agreed. J.A. 5 (a point nobody disputed). Next", "The expert agreed. (a point nobody disputed). Next"),
    ("this invention.” J.A. 12879:20-22; see also J.A. 11984:24-25 (“[T]here’s no question.”) (Saul Greenberg, Samsung’s expert). Critically", "this invention.” (“[T]here’s no question.”) (Saul Greenberg, Samsung’s expert). Critically"),
    ("letter, R., pp. 415, 416. Next", "letter. Next"),
    ("The court agreed. 2 App. 10. Next", "The court agreed. Next"),
    ("The court agreed. App. to Pet. for Cert. 195a. Next", "The court agreed. Next"),
])
def test_record_locator_removed_without_explanatory_text(before, after):
    assert strip_citations(before, ["record"])[0] == after


def test_bare_database_pin_is_not_a_reporter_marker():
    raw = "2019 WL 4058927\n\n, *10–*13. Next."
    assert strip_star_pages(raw)[0] == raw
    assert strip_citations(raw, ["pins"])[0] == "2019 WL 4058927. Next."


def test_claim_math_star_is_preserved():
    for text in ("A product of x *10.", "A product of w *100."):
        assert strip_star_pages(text)[0] == text
        raw = "::: claim\n" + text + "\n:::"
        assert strip_star_pages(raw)[0] == raw
    assert strip_star_pages("claims 1 and *2 are at issue.\n\n*3\n\nAffirmed.")[0].startswith("claims 1 and *2")


# --- party-brief citations (rule 25, Polk 2026-12-19) -------------------------

@pytest.mark.parametrize("before, after", [
    ("inadvertently.” Samsung Br. 35-36.\nApple counters", "inadvertently.”\nApple counters"),
    ("pipeline.” Hospira’s En Banc Br. 19, 47. But commercial", "pipeline.” But commercial"),
    ("design.\" Perfect Web's Br. 57. However, Perfect Web", "design.\" However, Perfect Web"),
    ("with Neonode.” Samsung Resp. Br. 19-20. Its expert", "with Neonode.” Its expert"),
    ("during extrusion. Appellant's Br. 3. The higher", "during extrusion. The higher"),
    ("“what an antibody is.” Winter Brief 10. Antibodies are", "“what an antibody is.” Antibodies are"),
    ("time of the invention. See, e.g., Appellee's Br. 25-26. Even so", "time of the invention. Even so"),
    ("window. Intervenor Br. 38. We need not", "window. We need not"),
    # an alteration note about the brief's own quotation goes with it
    ("was unsolved.” Samsung Br. 37 (alteration in original). In its", "was unsolved.” In its"),
    ("no disclosure.\" Appellant Br. 25 (emphasis added). So according", "no disclosure.\" So according"),
    # a clause, with an oral-argument locator chained to it
    ("to the present case, Ap-pellee’s Br. 18, see also Oral Argument at 15:40-18:15, the claims here",
     "to the present case, the claims here"),
])
def test_brief_citations_removed(before, after):
    assert strip_citations(before, ["record"])[0] == after


@pytest.mark.parametrize("text", [
    # a substantive parenthetical is an editorial decision, not a locator
    'requirement. See Appellee Br. 2 ("Under a plain reading, a specification must contain a description."). Instead',
    "In its brief, Samsung argued the point. Next",
    "See Br. Med. J. 5 (1999). Next",
    "He read the Amicus Brief 10 times. Next",
])
def test_brief_strip_leaves_these_alone(text):
    assert strip_citations(text, ["record"])[0] == text


def test_declared_citation_cut_removes_exactly_the_listed_cite():
    raw = "Chemours argues the polymer is better. Appellant's Br. 19. The Board agreed. Id. at 21. Next.\n"
    spec = spec_with([{"type": "keep", "start": "Chemours argues", "end": "Next."}])
    spec["strip_citations"] = ["record"]
    spec["cut_citations"] = [{"after": "The Board agreed.", "cite": "Id. at 21."}]
    out = assemble(spec, raw)
    assert out.markdown.strip() == "Chemours argues the polymer is better. The Board agreed. Next."
    assert [e["kind"] for e in out.audit["citations_removed"]] == ["record", "declared"]


def test_declared_citation_cut_must_be_found_once():
    raw = "The Board agreed. Id. at 21. Next.\n"
    spec = spec_with([{"type": "keep", "start": "The Board", "end": "Next."}])
    spec["cut_citations"] = [{"after": "The Board disagreed.", "cite": "Id. at 21."}]
    with pytest.raises(AnchorError):
        assemble(spec, raw)


def test_brief_cite_after_a_spaced_closing_mark():
    text = "the claim .... \u201d Samsung Br. 37. The district court"
    assert strip_citations(text, ["record"])[0] == "the claim .... \u201d The district court"


@pytest.mark.parametrize("before, after", [
    ("to target PCSK9. See Brief for Respondents 7; Brief for Arnold Ventures et al. as Amici Curiae 17\u201320. More precisely",
     "to target PCSK9. More precisely"),
    ("amino acid sequence. See id., at 1371\u20131372; Brief for Respondents 8\u201310. In 2011",
     "amino acid sequence. See id., at 1371\u20131372. In 2011"),
    ("set to 20 different positions.\u201d Brief for Intellectual Property Law Professors and Scholars as Amici Curiae 20. \u201cThrough",
     "set to 20 different positions.\u201d \u201cThrough"),
    ("defined by their function. Brief for Petitioners 25 (internal quotation marks omitted). This is",
     "defined by their function. This is"),
    ("the patent was filed .\" Brief for Respondent 55 (emphasis added). See generally",
     "the patent was filed .\" See generally"),
    ("not be felicitous,\" Brief for Respondent 34, Biosig argues", "not be felicitous,\" Biosig argues"),
    ("intermediated settlement, see Brief for Petitioner 4, but rejects", "intermediated settlement, but rejects"),
    ("computer technology ...\"); Brief for United States as Amicus Curiae 28-30. Nor do",
     "computer technology ...\"). Nor do"),
    ("was warranted. Reply Brief for Petitioner 22-23. That argument", "was warranted. That argument"),
    ("Chakrabarty is central. Brief for Respondents 14, 23-27. In Chakrabarty", "Chakrabarty is central. In Chakrabarty"),
    ("make and use them. See Tr. of Oral Arg. 68. But the", "make and use them. But the"),
    ("candidates\u201d); see also Tr. of Oral Arg. 52\u201353. Much", "candidates\u201d). Much"),
    ("lower the standard of proof, see Tr. of Oral Arg. 10. Moreover", "lower the standard of proof. Moreover"),
    ("(CA Fed. 1993); see also Brief for International Business Machines Corp. as Amicus Curiae 31-37. Although",
     "(CA Fed. 1993). Although"),
    ("harm to the body. See Brief for Sir Gregory Paul Winter et al. as Amici Curiae 8 (Winter Brief ); M. Lemley & J. Sherkow, The Antibody Patent Paradox, 132 Yale L. J. 994, 1003 (2023).",
     "harm to the body. See M. Lemley & J. Sherkow, The Antibody Patent Paradox, 132 Yale L. J. 994, 1003 (2023)."),
])
def test_supreme_court_brief_citations_removed(before, after):
    assert strip_citations(before, ["record"])[0] == after


@pytest.mark.parametrize("text", [
    "ambiguous. cf. Brief for United States as Amicus Curiae 33 (arguing that the rationale has no force). Next",
    "into their claims. See Brief for Petitioner 30-32 (citing patent treatises and drafting guides). See also",
    "a broad claim. See Brief for Petitioners 24\u201329; see also Holland Furniture Co., 277 U.S. 245. Next",
    "with its method claims. En Banc Response Brief for Defendant-Appellant in No. 11-1301 (CA Fed.) p. 50, n. 3. As to",
    "the world \" 'that has always existed,' \" Brief for Petitioner 22 (quoting Flook, supra, at 593, n. 15). One",
])
def test_supreme_court_brief_left_for_the_editor(text):
    assert strip_citations(text, ["record"])[0] == text


def test_brief_with_description_removed():
    text = "basic scientific research. Ariad Br. on Rehearing En Banc at 38-39. This question"
    assert strip_citations(text, ["record"])[0] == "basic scientific research. This question"


def test_declared_cut_starting_with_semicolon_joins_without_space():
    raw = "It held so (CA Fed. 1990); cf. Brief for United States as Amicus Curiae 33 (arguing x). Next.\n"
    spec = spec_with([{"type": "keep", "start": "It held", "end": "Next."}])
    spec["cut_citations"] = [{"after": "It held so (CA Fed. 1990)",
                              "cite": "; cf. Brief for United States as Amicus Curiae 33 (arguing x)"}]
    assert assemble(spec, raw).markdown.strip() == "It held so (CA Fed. 1990). Next."


def test_declared_cut_keeps_the_quoted_authority():
    raw = ("Not a truth \" 'that has always existed,' \" Brief for Petitioner 22 "
           "(quoting Flook, supra, at 593, n. 15). Next.\n")
    spec = spec_with([{"type": "keep", "start": "Not a truth", "end": "Next."}])
    spec["cut_citations"] = [{"after": "'that has always existed,' \"",
                              "cite": "Brief for Petitioner 22 (quoting Flook, supra, at 593, n. 15)",
                              "keep": "Flook, supra, at 593, n. 15"}]
    assert assemble(spec, raw).markdown.strip() == (
        "Not a truth \" 'that has always existed,' \" Flook, *supra*, at 593, n. 15. Next.")


def test_declared_keep_must_be_the_quoting_parenthetical():
    import pytest
    raw = "Held so. Brief for Petitioner 22 (citing Flook, supra, at 593). Next.\n"
    spec = spec_with([{"type": "keep", "start": "Held so", "end": "Next."}])
    spec["cut_citations"] = [{"after": "Held so.", "cite": "Brief for Petitioner 22 (citing Flook, supra, at 593)",
                              "keep": "Flook, supra, at 593"}]
    with pytest.raises(Exception):
        assemble(spec, raw)


def test_stray_spaces_before_punctuation_removed():
    from casebook.assemble import strip_citations
    text = ('See 715 F.3d 891 , 898 (2013) ; Helsinn Healthcare S . A . v. Dr . Reddy\'s Labs . Ltd ., '
            'id., at 41 . Cf. ( "quoted") and (CA Fed. 2005) ).\n')
    out, _ = strip_citations(text, [])
    assert out == ('See 715 F.3d 891, 898 (2013); Helsinn Healthcare S. A. v. Dr. Reddy\'s Labs. Ltd., '
                   'id., at 41. Cf. ("quoted") and (CA Fed. 2005)).\n')


def test_stray_space_rule_leaves_ellipses_and_claims():
    from casebook.assemble import strip_citations
    text = ("any person skilled in the art . . . to make and use . . . .\n\n"
            "::: claim\n1. A widget , comprising a part .\n:::\n")
    out, _ = strip_citations(text, [])
    assert out == text
