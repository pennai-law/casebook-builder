import random

import pytest



def render_pdf(markdown, out_path, title, version, base_dir=None):
    """Render with the Typst book (the only renderer since the legacy
    ReportLab one was removed)."""
    from casebook.typst.render import render_typst_pdf
    return render_typst_pdf(markdown, out_path, title, version, base_dir=base_dir)
from casebook.verify import _CHUNK_BOUNDARY, _chunks, verify_case, verify_pdf, verify_unit

RAW = (
    "Justice NELSON delivered the opinion of the court.[^1]\n"
    "The suit concerned doorknobs.\n"
    "[^1]: A footnote body.\n"
)


def base_spec(blocks, **extra):
    spec = {
        "id": "t", "case_name": "T v. U", "citation": "1 U.S. 1",
        "source": {"provider": "cap", "retrieved": "2026-08-14", "rights": "judicial-opinion"},
        "status": "draft", "blocks": blocks,
    }
    spec.update(extra)
    return spec


def codes(findings):
    return {f.check for f in findings}


def test_clean_case_produces_no_errors():
    spec = base_spec([
        {"type": "keep", "start": "The suit", "end": "doorknobs."},
    ])
    findings = verify_case(spec, RAW)
    assert not [f for f in findings if f.severity == "error"]


def test_duplicate_anchor_warns():
    raw = "alpha beta. gamma. alpha beta. delta."
    spec = base_spec([{"type": "keep", "start": "alpha beta", "end": "gamma."}])
    findings = verify_case(spec, raw)
    assert "anchor-uniqueness" in codes(findings)


def test_kept_text_referencing_dropped_footnote_is_an_error():
    spec = base_spec([
        # The definition is kept too: a marker with no kept definition is
        # stripped at assembly (companion rule 20), so only a dropped label
        # whose definition still sits in kept text can dangle.
        {"type": "keep", "start": "Justice NELSON", "end": "A footnote body."},
        {"type": "footnote", "label": "1", "action": "drop"},
    ])
    findings = verify_case(spec, RAW)
    errors = [f for f in findings if f.check == "footnote-integrity"]
    assert errors and errors[0].severity == "error"


def test_provenance_detects_injected_text(monkeypatch):
    import casebook.verify as v
    from casebook.assemble import AssembleResult

    def fake(spec, raw, options=None):
        return AssembleResult(
            "The suit concerned doorknobs. AND ALSO SOMETHING INVENTED.",
            {"raw_chars": len(raw), "kept_chars": 30, "retention": 0.3,
             "inserts": [], "omissions": [], "problems": [],
             "dropped_footnotes": []},
        )

    monkeypatch.setattr(v, "assemble", fake)
    spec = base_spec([{"type": "keep", "start": "The suit", "end": "doorknobs."}])
    findings = verify_case(spec, RAW)
    bad = [f for f in findings if f.check == "provenance"]
    assert bad and bad[0].severity == "error"


def test_footnote_integrity_catches_dangling_reference_even_if_audit_is_wrong(monkeypatch):
    # Check 6 must derive dropped labels from the spec, not from assemble's
    # own audit -- a buggy/corrupted assemble that under-reports a dropped
    # footnote must not cause the check to miss a dangling reference.
    import casebook.verify as v
    from casebook.assemble import AssembleResult

    def fake(spec, raw, options=None):
        return AssembleResult(
            "Justice NELSON delivered the opinion of the court.[^1]",
            {"raw_chars": len(raw), "kept_chars": 30, "retention": 0.3,
             "inserts": [], "omissions": [], "problems": [],
             "dropped_footnotes": []},  # wrong: audit under-reports the drop
        )

    monkeypatch.setattr(v, "assemble", fake)
    spec = base_spec([
        # The definition is kept too: a marker with no kept definition is
        # stripped at assembly (companion rule 20), so only a dropped label
        # whose definition still sits in kept text can dangle.
        {"type": "keep", "start": "Justice NELSON", "end": "A footnote body."},
        {"type": "footnote", "label": "1", "action": "drop"},
    ])
    findings = verify_case(spec, RAW)
    errors = [f for f in findings if f.check == "footnote-integrity"]
    assert errors and errors[0].severity == "error"


def test_provenance_flags_fabricated_deletion_notice(monkeypatch):
    # Defect 1: a fabricated "[Justice X's ... opinion is omitted.]" notice
    # with no declared omit block behind it must be caught, not stripped on
    # bracket shape alone.
    import casebook.verify as v
    from casebook.assemble import AssembleResult

    def fake(spec, raw, options=None):
        return AssembleResult(
            "The suit concerned doorknobs.\n\n"
            "[Justice GHOST's dissenting opinion is omitted.]",
            {"raw_chars": len(raw), "kept_chars": 30, "retention": 0.3,
             "inserts": [], "omissions": [], "problems": [],
             "dropped_footnotes": []},
        )

    monkeypatch.setattr(v, "assemble", fake)
    spec = base_spec([{"type": "keep", "start": "The suit", "end": "doorknobs."}])
    findings = verify_case(spec, RAW)
    bad = [f for f in findings if f.check == "provenance"]
    assert bad and bad[0].severity == "error"
    assert "GHOST" in bad[0].message


def test_provenance_detects_duplicated_insert_text(monkeypatch):
    # Defect 2 (the originally reported bypass): a declared insert's text,
    # smuggled in a second time at a location the spec never declared, must
    # not vanish just because it string-matches the legitimate insert.
    import casebook.verify as v
    from casebook.assemble import AssembleResult

    def fake(spec, raw, options=None):
        return AssembleResult(
            "The suit concerned doorknobs.\n\n"
            "[Ed. note here.]\n\n"
            "[Ed. note here.]",
            {"raw_chars": len(raw), "kept_chars": 30, "retention": 0.3,
             "inserts": [{"class": "editorial", "text": "Ed. note here."}],
             "omissions": [], "problems": [], "dropped_footnotes": []},
        )

    monkeypatch.setattr(v, "assemble", fake)
    spec = base_spec([
        {"type": "keep", "start": "The suit", "end": "doorknobs."},
        {"type": "insert", "class": "editorial", "text": "Ed. note here."},
    ])
    findings = verify_case(spec, RAW)
    bad = [f for f in findings if f.check == "provenance"]
    assert bad and bad[0].severity == "error"
    assert "Ed. note here." in bad[0].message


def test_provenance_detects_relocated_excerpt(monkeypatch):
    # Defect 3: genuine excerpts, individually present in raw, emitted out
    # of the order the spec declares must still be caught -- provenance
    # means "at the position the spec entails," not merely "found somewhere."
    import casebook.verify as v
    from casebook.assemble import AssembleResult

    raw = "Alpha sentence one. Beta sentence two. Gamma sentence three."

    def fake(spec, raw_arg, options=None):
        return AssembleResult(
            "Gamma sentence three.\n\n. . .\n\nAlpha sentence one.",
            {"raw_chars": len(raw_arg), "kept_chars": 30, "retention": 0.3,
             "inserts": [], "omissions": [], "problems": [],
             "dropped_footnotes": []},
        )

    monkeypatch.setattr(v, "assemble", fake)
    spec = base_spec([
        {"type": "keep", "start": "Alpha sentence", "end": "one."},
        {"type": "omit", "start": "Beta sentence", "end": "two.", "notice": "ellipsis"},
        {"type": "keep", "start": "Gamma sentence", "end": "three."},
    ])
    findings = verify_case(spec, raw)
    bad = [f for f in findings if f.check == "provenance"]
    assert bad and bad[0].severity == "error"
    assert "Alpha sentence one." in bad[0].message


def test_provenance_agrees_on_intra_paragraph_ellipsis_splice():
    raw = (
        "The claimed invention was obvious in view of the prior art references, "
        "see Smith v. Jones, 1 U.S. 1 (1900); Doe v. Roe, 2 U.S. 2 (1901); "
        "Poe v. Coe, 3 U.S. 3 (1902), and the judgment must therefore be reversed.\n"
    )
    spec = base_spec([
        {"type": "keep", "start": "The claimed invention",
         "end": "prior art references,"},
        {"type": "omit", "start": " see Smith", "end": "3 U.S. 3 (1902),",
         "notice": "ellipsis"},
        {"type": "keep", "start": " and the judgment",
         "end": "must therefore be reversed."},
    ])
    findings = verify_case(spec, raw)
    assert not [f for f in findings if f.check == "provenance"]


def test_provenance_agrees_on_cross_paragraph_omission():
    raw = "Alpha paragraph ends here.\n\nBravo paragraph text.\n\nCharlie paragraph final.\n"
    spec = base_spec([
        {"type": "keep", "start": "Alpha paragraph", "end": "ends here."},
        {"type": "omit", "start": "Bravo paragraph", "end": "text.",
         "notice": "ellipsis"},
        {"type": "keep", "start": "Charlie paragraph", "end": "final."},
    ])
    findings = verify_case(spec, raw)
    assert not [f for f in findings if f.check == "provenance"]


def test_provenance_agrees_on_no_notice_intra_paragraph_gap():
    raw = "The court held that *547 the claim was valid and infringed by the defendant.\n"
    spec = base_spec([
        {"type": "keep", "start": "The court held that", "end": "that"},
        {"type": "omit", "start": " *547", "end": "*547",
         "notice": "none", "category": "reporter-page-number"},
        {"type": "keep", "start": " the claim", "end": "the defendant."},
    ])
    findings = verify_case(spec, raw)
    assert not [f for f in findings if f.check == "provenance"]


def test_provenance_agrees_on_adjacent_omission_collapse():
    raw = "Alpha text one, see X, Y, Z, and continues with more text right here.\n"
    spec = base_spec([
        {"type": "keep", "start": "Alpha text one,", "end": "one,"},
        {"type": "omit", "start": " see X,", "end": "X,", "notice": "ellipsis"},
        {"type": "omit", "start": " Y,", "end": "Y,", "notice": "ellipsis"},
        {"type": "omit", "start": " Z,", "end": "Z,", "notice": "ellipsis"},
        {"type": "keep", "start": " and continues", "end": "right here."},
    ])
    findings = verify_case(spec, raw)
    assert not [f for f in findings if f.check == "provenance"]


def test_provenance_passes_with_fixes():
    # Defect 4: a spec that uses `fixes` for genuine correct output (e.g.
    # OCR cleanup) must not be flagged, since the expectation must be
    # derived from the post-fix text, same as assemble() extracts from.
    raw = "The suit concerned doorkn0bs due to defective screws.\n"
    spec = base_spec(
        [{"type": "keep", "start": "The suit",
          "end": "doorknobs due to defective screws."}],
        fixes={"doorkn0bs": "doorknobs"},
    )
    findings = verify_case(spec, raw)
    assert not [f for f in findings if f.check == "provenance"]


def test_placeholder_text_in_unit_is_an_error():
    unit = {"title": "Part 0", "components": [{"kind": "apparatus", "path": "intro"}]}
    findings = verify_unit(unit, {"intro": "TODO: fill this in later"})
    assert "placeholder" in codes(findings)


def test_unpaired_emphasis_in_authored_text_is_flagged():
    # Regression: this exact markup shipped in the Part 3 apparatus and put
    # literal asterisks on the page. `*65 Stan.` opens like star pagination,
    # which the renderer declines to pair -- correctly, so the author is the
    # one who has to be told.
    unit = {"title": "Part 3", "components": [{"kind": "apparatus", "path": "intro"}]}
    text = "*Excerpted from Abrams and Wagner,* Poisoning, *65 Stan. L. Rev. 517 (2013).*"
    findings = [f for f in verify_unit(unit, {"intro": text})
                if f.check == "unpaired-emphasis"]
    assert findings and all(f.severity == "warning" for f in findings)


def test_balanced_emphasis_in_authored_text_is_clean():
    unit = {"title": "Part 3", "components": [{"kind": "apparatus", "path": "intro"}]}
    text = "Excerpted from Abrams and Wagner, *Poisoning the Next Apple*, 65 Stan. L. Rev."
    assert not [f for f in verify_unit(unit, {"intro": text})
                if f.check == "unpaired-emphasis"]


def test_star_pagination_in_case_text_is_not_flagged():
    # Case components legitimately carry `*903`; the check must not reach them.
    unit = {"title": "Part 3", "components": [{"kind": "case", "path": "c"}]}
    assert not [f for f in verify_unit(unit, {"c": "text *903 more text"})
                if f.check == "unpaired-emphasis"]


def test_missing_component_is_an_error():
    unit = {
        "title": "Part 0",
        "components": [
            {"kind": "apparatus", "path": "intro"},
            {"kind": "statute", "path": "statutes"},
        ],
    }
    findings = verify_unit(unit, {"intro": "Real content here."})
    errors = [f for f in findings if f.check == "component-inventory"]
    assert errors and errors[0].severity == "error"


def test_empty_component_is_an_error():
    unit = {"title": "Part 0", "components": [{"kind": "apparatus", "path": "intro"}]}
    findings = verify_unit(unit, {"intro": "   "})
    assert "component-inventory" in codes(findings)


def test_component_missing_path_is_an_error_not_a_crash():
    unit = {"title": "Part 0", "components": [{"kind": "apparatus"}]}
    findings = verify_unit(unit, {"intro": "Real content here."})
    errors = [f for f in findings if f.check == "component-inventory"]
    assert errors and errors[0].severity == "error"


DOC = "# Unit\n\n" + "\n\n".join(
    f"Paragraph {n} discusses the doctrine of equivalents in detail."
    for n in range(1, 60)
)


@pytest.mark.requires_typst
def test_complete_render_reports_no_content_loss(tmp_path):
    pdf = render_pdf(DOC, tmp_path / "u.pdf", title="Unit", version="v1")
    findings = verify_pdf(pdf, DOC)
    assert not [f for f in findings if f.check == "content-loss"]


@pytest.mark.requires_typst
def test_missing_paragraph_is_detected(tmp_path):
    pdf = render_pdf(DOC, tmp_path / "u.pdf", title="Unit", version="v1")
    claimed = DOC + "\n\nParagraph 999 was never rendered at all anywhere."
    findings = verify_pdf(pdf, claimed)
    loss = [f for f in findings if f.check == "content-loss"]
    assert loss and "999" in loss[0].message


REALISTIC_DOC = (
    "# Doctrine of Equivalents\n\n"
    "## Warner-Jenkinson Co. v. Hilton Davis Chemical Co.\n\n"
    "**520 U.S. 17 (1997)**\n\n"
    "The *Graham* factors remain the touchstone for assessing obviousness, "
    "and courts applying `35 U.S.C. § 103` must weigh each one carefully.\n\n"
    ":::statute 35 U.S.C. § 112\n"
    "The specification shall contain a written description of the invention, "
    "and of the manner and process of making and using it, in such full, "
    "clear, concise, and exact terms as to enable any person skilled in the "
    "art to which it pertains to make and use the same.\n"
    ":::\n\n"
    ":::claim Claim 1\n"
    "A method of manufacturing a widget comprising the steps of heating a "
    "compound to a temperature sufficient to induce a phase transition.\n"
    ":::\n\n"
    "See the diagram below for a visual representation of the accused "
    "device and how it maps onto the asserted claim limitations.\n\n"
    "![Exploded view of the accused widget assembly showing each claimed "
    "component](figure.png)\n\n"
    "> The essential inquiry, said the Court, is whether the accused product "
    "performs substantially the same function in substantially the same way "
    "to obtain the same result as the claimed invention.\n\n"
    "\\newpage\n\n"
    "### Notes and Questions.\n\n"
    "1. Consider whether the doctrine of equivalents survives the "
    "prosecution history estoppel analysis on these particular facts.\n\n"
    "---\n\n"
    "This footnote reference[^wj-1] points to a citation that should not "
    "be treated as missing prose once the marker itself is stripped away.\n\n"
    "[^wj-1]: See Festo Corp. v. Shoketsu Kinzoku Kogyo Kabushiki Co., 535 "
    "U.S. 722 (2002), for the estoppel analysis referenced above.\n\n"
    "For further background, consult [the Federal Circuit's opinion]"
    "(https://example.org/opinion) discussing the same doctrine at length.\n"
)


@pytest.mark.requires_typst
def test_realistic_document_with_all_block_types_reports_no_content_loss(tmp_path):
    figure = tmp_path / "figure.png"
    # Minimal valid 1x1 PNG.
    figure.write_bytes(
        bytes.fromhex(
            "89504e470d0a1a0a0000000d49484452000000010000000108020000009077"
            "53de0000000c49444154789c63f8cfc0000003010100c9fe92ef0000000049"
            "454e44ae426082"
        )
    )
    pdf = render_pdf(
        REALISTIC_DOC, tmp_path / "r.pdf", title="Unit", version="v1",
        base_dir=tmp_path,
    )
    findings = verify_pdf(pdf, REALISTIC_DOC)
    loss = [f for f in findings if f.check == "content-loss"]
    assert not loss, [f.message for f in loss]


SHORT_LINE = "Held: affirmed."
DOC_WITH_SHORT_LINE = DOC + "\n\n" + SHORT_LINE


@pytest.mark.requires_typst
def test_short_sentence_substitution_is_detected(tmp_path):
    """A one-line holding (well under the old 40-char floor) is real prose
    and must be compared, not silently skipped."""
    pdf = render_pdf(DOC_WITH_SHORT_LINE, tmp_path / "s.pdf", title="Unit", version="v1")
    claimed = DOC_WITH_SHORT_LINE.replace(SHORT_LINE, "Held: reversed.")
    findings = verify_pdf(pdf, claimed)
    loss = [f for f in findings if f.check == "content-loss"]
    assert loss and "reversed" in loss[0].message.lower()


_VARIED_WORDS = [
    "equivalents", "prosecution", "estoppel", "specification", "claim",
    "infringement", "nonobviousness", "prior", "art", "disclosure",
    "enablement", "written", "description", "amendment", "surrender",
    "territory", "function", "way", "result", "substantial", "identity",
    "limitation", "element", "literal", "doctrine", "foreseeability",
    "narrowing", "reissue", "reexamination", "presumption", "burden",
    "persuasion", "clear", "convincing", "evidence", "expert", "testimony",
    "jury", "instruction", "verdict", "appeal", "remand", "vacate",
    "affirm", "reverse", "panel", "circuit", "certiorari", "opinion",
]


def _varied_paragraph(rng: random.Random, min_words: int = 12, max_words: int = 40) -> str:
    n = rng.randint(min_words, max_words)
    words = [rng.choice(_VARIED_WORDS) for _ in range(n)]
    words[0] = words[0].capitalize()
    return " ".join(words) + "."


def _varied_doc(seed: int, paragraphs: int = 220) -> str:
    """Multi-page document of varied vocabulary. Uniform filler text makes
    sentence length constant, so page breaks land at the same relative
    offset within a chunk on every trial -- an arithmetic accident that can
    mask a page-boundary bug rather than exercise it. Varied sentence
    lengths make each trial's page breaks fall at different points inside
    different sentences' chunks."""
    rng = random.Random(seed)
    body = "\n\n".join(_varied_paragraph(rng) for _ in range(paragraphs))
    return "# Varied Vocabulary Unit\n\n" + body


@pytest.mark.parametrize("seed", [1, 2, 3])
@pytest.mark.requires_typst
def test_page_spanning_sentences_produce_no_false_alarm(tmp_path, seed):
    doc = _varied_doc(seed)
    pdf = render_pdf(doc, tmp_path / f"v{seed}.pdf", title="Varied", version="v1")
    findings = verify_pdf(pdf, doc)
    loss = [f for f in findings if f.check == "content-loss"]
    assert not loss, [f.message for f in loss]


def test_chunks_splits_into_fixed_size_word_groups():
    sentence = (
        "one two three four five six seven eight nine ten "
        "eleven twelve thirteen fourteen"
    )
    assert _chunks(sentence, size=10) == [
        "one two three four five six seven eight nine ten",
        "eleven twelve thirteen fourteen",
    ]


def test_chunks_merges_a_short_trailing_remainder_into_the_prior_group():
    sentence = "one two three four five six seven eight nine ten eleven"
    assert _chunks(sentence, size=10) == [
        "one two three four five six seven eight nine ten eleven",
    ]


def test_chunks_never_spans_a_chunk_boundary_marker():
    sentence = f"reference{_CHUNK_BOUNDARY}points to a citation"
    assert _chunks(sentence, size=10) == ["reference", "points to a citation"]


# --- `fixes` visibility (Blocker 1) -----------------------------------------
#
# `fixes` rewrites raw text before extraction, and `_expected_markdown`
# applies the identical fixes when re-deriving its expectation -- so the
# provenance check is structurally incapable of noticing a rewrite. The
# reviewer's demonstration: a "fix" that reverses the holding, with every
# check reporting clean. Two guards now close that: a 40-character cap in
# the schema, and a warning finding per applied fix.

HOLDING_RAW = (
    "Justice NELSON delivered the opinion of the court.\n"
    "\n"
    "The court held that the patent was invalid for obviousness. "
    "The judgment is affirmed.\n"
)


def test_holding_reversing_fix_is_rejected_by_the_schema_length_cap():
    """The reviewer's exact scenario. The replacement is a sentence, which
    is what the cap exists to exclude -- verification never gets a chance
    to be fooled by it, because the spec no longer validates."""
    spec = base_spec(
        [{"type": "keep", "start": "The court held", "end": "affirmed."}],
        fixes={
            "was invalid for obviousness": (
                "was VALID and not obvious, and the accused infringer "
                "must pay treble damages"
            )
        },
    )
    findings = verify_case(spec, HOLDING_RAW)
    assert [f.check for f in findings] == ["schema"]
    assert "too long" in findings[0].message
    assert "treble damages" in findings[0].message


def test_a_short_rewrite_that_still_changes_meaning_is_reported_as_a_warning():
    """A fix short enough to pass the cap can still change meaning ("invalid"
    -> "valid"). It cannot be caught mechanically -- the verifier applies the
    same fix -- so it must at least be *visible*: quoted, both sides, in the
    operator's report."""
    spec = base_spec(
        [{"type": "keep", "start": "The court held", "end": "affirmed."}],
        fixes={"was invalid for": "was valid for"},
    )
    findings = verify_case(spec, HOLDING_RAW)

    fix_findings = [f for f in findings if f.check == "fix-applied"]
    assert len(fix_findings) == 1
    assert fix_findings[0].severity == "info"
    assert "was invalid for" in fix_findings[0].message
    assert "was valid for" in fix_findings[0].message
    # Still no error: the point is that the rewrite is surfaced, not that
    # verification can now judge it.
    assert not [f for f in findings if f.severity == "error"]


def test_every_applied_fix_gets_its_own_finding():
    spec = base_spec(
        [{"type": "keep", "start": "The court held", "end": "affirmed."}],
        fixes={"invalid": "inval1d", "obviousness": "0bviousness"},
    )
    fix_findings = [f for f in verify_case(spec, HOLDING_RAW) if f.check == "fix-applied"]
    assert len(fix_findings) == 2


def test_a_case_with_no_fixes_reports_no_fix_findings():
    spec = base_spec([{"type": "keep", "start": "The suit", "end": "doorknobs."}])
    assert "fix-applied" not in codes(verify_case(spec, RAW))


def test_fix_key_over_the_cap_is_rejected_too():
    spec = base_spec(
        [{"type": "keep", "start": "The court held", "end": "affirmed."}],
        fixes={"x" * 41: "y"},
    )
    assert [f.check for f in verify_case(spec, HOLDING_RAW)] == ["schema"]


def test_a_real_ocr_repair_is_comfortably_under_the_cap():
    """The longest repair the Graham pilot needed is 21 characters."""
    spec = base_spec(
        [{"type": "keep", "start": "The court held", "end": "affirmed."}],
        fixes={"the patent was": "the patent—was"},
    )
    findings = verify_case(spec, HOLDING_RAW)
    assert not [f for f in findings if f.severity == "error"]
    assert "fix-applied" in codes(findings)


TABLE_DOC = """# Regimes

A short paragraph before the table so the page has running text.

| Regime | Term | What infringes |
|---|---|---|
| Patent | Twenty years from filing | Making, using or selling the claimed invention |
| Copyright | Life of the author plus seventy years | Copying protected expression |

- A bullet item that should render with a typeset bullet, not a hyphen.
- **A bold lead.** A second bullet item with *emphasis* inside it.
"""


@pytest.mark.requires_typst
def test_table_and_bullets_render_without_raw_markup(tmp_path):
    pdf = render_pdf(TABLE_DOC, tmp_path / "t.pdf", title="Unit", version="v1")
    findings = verify_pdf(pdf, TABLE_DOC)
    assert not [f for f in findings if f.check == "content-loss"]
    import pymupdf

    doc = pymupdf.open(str(pdf))
    text = " ".join(page.get_text() for page in doc)
    doc.close()
    assert "|" not in text
    assert "---" not in text
    assert "\u2022" in text
    assert "- A bullet" not in text


@pytest.mark.requires_typst
def test_lost_table_cell_is_detected(tmp_path):
    rendered = TABLE_DOC.replace("Copying protected expression", "Something else entirely here")
    pdf = render_pdf(rendered, tmp_path / "t.pdf", title="Unit", version="v1")
    findings = verify_pdf(pdf, TABLE_DOC)
    assert [f for f in findings if f.check == "content-loss"]


# --- companion rule 20: verify mirrors the assembly-time strip --------------

STRIP_RAW = (
    "Justice X delivered the opinion of the court.\n"
    "\n"
    "The megestrol *1189 acetate claim is obvious.[1] See *1190 the record.[2]\n"
    "\n"
    "[1] A kept footnote.\n"
    "\n"
    "[2] A cut footnote.\n"
)


def test_verify_case_passes_after_strip():
    spec = base_spec([
        {"type": "keep", "start": "Justice X", "end": "of the court."},
        {"type": "keep", "start": "The megestrol *1189", "end": "the record.[2]"},
        {"type": "keep", "start": "[1] A kept", "end": "footnote."},
    ])
    from casebook.assemble import assemble

    markdown = assemble(spec, STRIP_RAW).markdown
    assert "*1189" not in markdown and "[2]" not in markdown
    assert not [f for f in verify_case(spec, STRIP_RAW) if f.severity == "error"]


# --- addendum: verify mirrors ellipsis suppression --------------------------

ELLIPSIS_RAW = (
    "First kept paragraph.\n\nAn omitted paragraph.\n\nSecond kept paragraph.[1]\n\n"
    "Another omitted paragraph.\n\n[1] The kept footnote.\n\n[2] An omitted footnote.\n"
)


@pytest.mark.parametrize("blocks", [
    [  # trailing omission
        {"type": "keep", "start": "First kept", "end": "paragraph."},
        {"type": "omit", "start": "An omitted", "end": "[2] An omitted footnote.",
         "notice": "ellipsis"},
    ],
    [  # before a heading
        {"type": "keep", "start": "First kept", "end": "paragraph."},
        {"type": "omit", "start": "An omitted", "end": "paragraph.", "notice": "ellipsis"},
        {"type": "heading", "level": 3, "text": "II."},
        {"type": "keep", "start": "Second kept", "end": "paragraph.[1]"},
    ],
    [  # before the footnote block
        {"type": "keep", "start": "Second kept", "end": "paragraph.[1]"},
        {"type": "omit", "start": "Another omitted", "end": "paragraph.", "notice": "ellipsis"},
        {"type": "keep", "start": "[1] The kept", "end": "footnote."},
    ],
])
def test_verify_agrees_on_suppressed_ellipsis(blocks):
    import casebook.verify as v

    # The expectation must suppress the ellipsis on its own account: an
    # assemble() that still printed it is a provenance mismatch.
    expected_marker = any(b["type"] == "heading" for b in blocks)
    assert (". . ." in v.assemble(base_spec(blocks), ELLIPSIS_RAW).markdown) == expected_marker
    assert (". . ." in v._expected_markdown(base_spec(blocks), ELLIPSIS_RAW)) == expected_marker
    assert [f for f in verify_case(base_spec(blocks), ELLIPSIS_RAW) if f.severity == "error"] == []


# --- addendum, rule 25: verify mirrors citation stripping -------------------


def test_verify_agrees_on_stripped_citations():
    import casebook.verify as v

    raw = (
        "The Court held in KSR, 550 U.S. 398, 127 S.Ct. 1727 (2007), that the "
        "claim was obvious. J.A. 57. The jury agreed.\n"
    )
    spec = base_spec(
        [{"type": "keep", "start": "The Court", "end": "jury agreed."}],
        strip_citations=["parallel", "record"],
    )
    assert "S.Ct." not in v._expected_markdown(spec, raw)
    assert "J.A." not in v._expected_markdown(spec, raw)
    assert [f for f in verify_case(spec, raw) if f.severity == "error"] == []


# --- addendum: lint warnings (rules 22 and 26) ------------------------------

BACKREF_RAW = (
    "Justice X delivered the opinion of the Court.\n"
    "\n"
    "In Hotchkiss v. Greenwood the Court condemned a doorknob.\n"
    "\n"
    "Congress later wrote a statute, which read:\n"
    "\n"
    "\"A patent may not be obtained though the invention is not identically disclosed.\"\n"
    "\n"
    "As we have seen, the test is old. Hotchkiss, supra, at 267, set it out.\n"
)


def _lint(findings, check):
    return [f for f in findings if f.check == check]


def test_supra_with_cut_antecedent_warns():
    spec = base_spec([
        {"type": "keep", "start": "Justice X", "end": "of the Court."},
        {"type": "omit", "start": "In Hotchkiss", "end": "doorknob.", "notice": "ellipsis"},
        {"type": "keep", "start": "As we have seen", "end": "set it out."},
    ])
    found = _lint(verify_case(spec, BACKREF_RAW), "back-reference")
    assert any("Hotchkiss" in f.message and "supra" in f.message for f in found)
    assert all(f.severity == "warning" for f in found)


def test_supra_with_kept_antecedent_is_quiet():
    spec = base_spec([
        {"type": "keep", "start": "Justice X", "end": "doorknob."},
        {"type": "keep", "start": "Hotchkiss, supra", "end": "set it out."},
    ])
    assert _lint(verify_case(spec, BACKREF_RAW), "back-reference") == []


def test_which_read_with_cut_quotation_warns():
    spec = base_spec([
        {"type": "keep", "start": "Justice X", "end": "doorknob."},
        {"type": "keep", "start": "Congress later", "end": "which read:"},
        {"type": "omit", "start": "\"A patent", "end": "disclosed.\"", "notice": "ellipsis"},
    ])
    found = _lint(verify_case(spec, BACKREF_RAW), "back-reference")
    assert any("which read:" in f.message for f in found)


def test_which_read_with_kept_quotation_is_quiet():
    spec = base_spec([
        {"type": "keep", "start": "Justice X", "end": "disclosed.\""},
    ])
    assert _lint(verify_case(spec, BACKREF_RAW), "back-reference") == []


def test_as_we_have_seen_after_a_cut_warns():
    spec = base_spec([
        {"type": "keep", "start": "Justice X", "end": "of the Court."},
        {"type": "omit", "start": "In Hotchkiss", "end": "disclosed.\"", "notice": "ellipsis"},
        {"type": "keep", "start": "As we have seen", "end": "the test is old."},
    ])
    found = _lint(verify_case(spec, BACKREF_RAW), "back-reference")
    assert any("as we have seen" in f.message.lower() for f in found)


def test_as_we_have_seen_with_nothing_cut_is_quiet():
    spec = base_spec([
        {"type": "keep", "start": "Justice X", "end": "the test is old."},
    ])
    assert _lint(verify_case(spec, BACKREF_RAW), "back-reference") == []


CAPTION_RAW = (
    "GRAHAM ET AL. v. JOHN DEERE CO. OF KANSAS CITY ET AL.\n"
    "\n"
    "No. 11.\n"
    "\n"
    "Supreme Court of United States.\n"
    "\n"
    "MR. JUSTICE CLARK delivered the opinion of the Court.\n"
    "\n"
    "After a lapse of 15 years, the Court again focuses upon patentability.\n"
)


def test_caption_kept_before_the_judge_line_warns():
    spec = base_spec([
        {"type": "keep", "start": "No. 11.", "end": "patentability."},
    ])
    found = _lint(verify_case(spec, CAPTION_RAW), "caption-before-judge")
    assert len(found) == 2  # "No. 11." and "Supreme Court of United States."
    assert all(f.severity == "warning" for f in found)
    assert not [f for f in verify_case(spec, CAPTION_RAW) if f.severity == "error"]


def test_no_caption_warning_when_the_excerpt_starts_at_the_judge_line():
    spec = base_spec([
        {"type": "heading", "level": 2, "text": "Graham v. John Deere Co., 383 U.S. 1 (1966)"},
        {"type": "keep", "start": "MR. JUSTICE CLARK", "end": "patentability."},
    ])
    assert _lint(verify_case(spec, CAPTION_RAW), "caption-before-judge") == []


def test_no_caption_warning_without_a_judge_line():
    spec = base_spec([{"type": "keep", "start": "No. 11.", "end": "United States."}])
    assert _lint(verify_case(spec, CAPTION_RAW), "caption-before-judge") == []


# --- fix round 1: verify mirrors the source-defined-label rule --------------


def test_verify_keeps_a_treatise_subsection_in_its_expectation():
    import casebook.verify as v

    raw = "Justice X delivered it. See 3 Chisum on Patents \u00a77.03[1], pp. 7-18.\n"
    spec = base_spec([{"type": "keep", "start": "Justice X", "end": "pp. 7-18."}])
    assert "\u00a77.03[1]" in v._expected_markdown(spec, raw)
    assert verify_case(spec, raw) == []


def test_verify_mirrors_pin_stripping():
    import casebook.verify as v

    raw = "Justice X delivered it. Id. at *14. Id., slip op. at 22. Done.\n"
    spec = base_spec([{"type": "keep", "start": "Justice X", "end": "Done."}],
                     strip_citations=["pins"])
    # Id. italics are always on; they apply after the pins come out.
    assert v._expected_markdown(spec, raw) == "Justice X delivered it. *Id.* *Id.* Done."
    assert verify_case(spec, raw) == []


def test_verify_case_accepts_roles():
    spec = base_spec([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court.[^1]", "role": "claim"},
        {"type": "keep", "start": "The suit", "end": "doorknobs.", "role": "disposition"},
        {"type": "keep", "start": "[^1]:", "end": "footnote body."},
    ])
    findings = verify_case(spec, RAW)
    assert not [f for f in findings if f.severity == "error"], findings


def test_verify_case_flags_role_fences_that_differ_from_spec():
    from casebook.assemble import assemble
    import casebook.verify as v

    spec = base_spec([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court.[^1]", "role": "claim"},
        {"type": "keep", "start": "The suit", "end": "doorknobs."},
        {"type": "keep", "start": "[^1]:", "end": "footnote body."},
    ])
    plain = json_copy(spec)
    del plain["blocks"][0]["role"]
    # The expectation is derived from the spec, so a role-less assembly of
    # the same text is a provenance error.
    expected = v._expected_markdown(spec, RAW)
    assert expected.startswith("::: claim\n")
    assert expected != assemble(plain, RAW).markdown


def json_copy(x):
    import json
    return json.loads(json.dumps(x))


def test_verify_warns_on_role_span_that_starts_or_ends_mid_line():
    spec = base_spec([
        {"type": "keep", "start": "Justice NELSON", "end": "delivered", "role": "claim"},
        {"type": "keep", "start": " the opinion", "end": "court.[^1]"},
        {"type": "keep", "start": "[^1]:", "end": "footnote body."},
    ])
    found = [f for f in verify_case(spec, RAW) if f.check == "role-span"]
    assert len(found) == 1 and found[0].severity == "warning"


def test_verify_does_not_warn_on_whole_line_role_span():
    spec = base_spec([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court.[^1]", "role": "claim"},
        {"type": "keep", "start": "The suit", "end": "doorknobs."},
        {"type": "keep", "start": "[^1]:", "end": "footnote body."},
    ])
    assert not [f for f in verify_case(spec, RAW) if f.check == "role-span"]


def _quote_words(n):
    return " ".join(["word"] * n)


def _lint_checks(findings):
    return {f.check for f in findings}


def test_quote_role_no_mid_line_warning():
    raw = "He said \u201cAlpha beta gamma.\u201d and left.\n"
    spec = base_spec([
        {"type": "keep", "start": "He said", "end": "said"},
        {"type": "keep", "start": "\u201cAlpha", "end": "gamma.\u201d", "role": "quote"},
        {"type": "keep", "start": "and left.", "end": "left."},
    ])
    assert not [f for f in verify_case(spec, raw) if f.check == "role-span"]


def test_verify_case_accepts_quote_role():
    raw = "He said \u201cAlpha \u2018b\u2019 gamma.\u201d and left.\n"
    spec = base_spec([
        {"type": "keep", "start": "He said", "end": "said"},
        {"type": "keep", "start": "\u201cAlpha", "end": "gamma.\u201d", "role": "quote"},
        {"type": "keep", "start": "and left.", "end": "left."},
    ])
    findings = verify_case(spec, raw)
    assert not [f for f in findings if f.severity == "error"], findings


def test_verify_case_rejects_quote_role_with_marks_left_on():
    # The expectation strips the outer marks; an assembly that kept them
    # would be a provenance error.
    import casebook.verify as v
    raw = "He said \u201cAlpha beta.\u201d and left.\n"
    spec = base_spec([
        {"type": "keep", "start": "He said", "end": "said"},
        {"type": "keep", "start": "\u201cAlpha", "end": "beta.\u201d", "role": "quote"},
    ])
    assert "::: quote\nAlpha beta.\n:::" in v._expected_markdown(spec, raw)


def _inline_case(n, straight=False):
    o, c = ('"', '"') if straight else ("\u201c", "\u201d")
    raw = f"He wrote, {o}{_quote_words(n)}{c} Done.\n"
    return base_spec([{"type": "keep", "start": "He wrote", "end": "Done."}]), raw


def test_lint_long_inline_quote():
    spec, raw = _inline_case(50)
    found = [f for f in verify_case(spec, raw) if f.check == "long-inline-quote"]
    assert len(found) == 1 and found[0].severity == "warning"
    assert "50 words" in found[0].message and "word word" in found[0].message
    spec, raw = _inline_case(49)
    assert "long-inline-quote" not in _lint_checks(verify_case(spec, raw))


def test_lint_long_inline_quote_with_straight_marks():
    spec, raw = _inline_case(50, straight=True)
    assert "long-inline-quote" in _lint_checks(verify_case(spec, raw))


def test_lint_inline_nested_single_quotes_do_not_open_a_new_quotation():
    inner = _quote_words(30)
    raw = f"He wrote, \u201c{inner} \u2018{inner}\u2019 end.\u201d Done.\n"
    spec = base_spec([{"type": "keep", "start": "He wrote", "end": "Done."}])
    found = [f for f in verify_case(spec, raw) if f.check == "long-inline-quote"]
    assert len(found) == 1 and "61 words" in found[0].message


def test_lint_skips_paragraphs_whose_marks_do_not_pair():
    raw = f"He wrote, \u201c{_quote_words(60)} and never closed. Done.\n"
    spec = base_spec([{"type": "keep", "start": "He wrote", "end": "Done."}])
    assert "long-inline-quote" not in _lint_checks(verify_case(spec, raw))
    raw = f'He wrote, "{_quote_words(60)}" and "never closed. Done.\n'
    assert "long-inline-quote" not in _lint_checks(verify_case(spec, raw))


def test_lint_does_not_flag_a_block_quote_as_inline():
    raw = f"He said \u201c{_quote_words(60)}\u201d and left.\n"
    spec = base_spec([
        {"type": "keep", "start": "He said", "end": "said"},
        {"type": "keep", "start": "\u201cword", "end": "word\u201d", "role": "quote"},
        {"type": "keep", "start": "and left.", "end": "left."},
    ])
    found = _lint_checks(verify_case(spec, raw))
    assert not found & {"long-inline-quote", "short-block-quote", "quoted-block-quote"}


def test_lint_short_block_quote():
    for words, expect in ((49, True), (50, False)):
        raw = f"He said \u201c{_quote_words(words)}\u201d and left.\n"
        spec = base_spec([
            {"type": "keep", "start": "He said", "end": "said"},
            {"type": "keep", "start": "\u201cword", "end": "word\u201d", "role": "quote"},
        ])
        assert ("short-block-quote" in _lint_checks(verify_case(spec, raw))) is expect


def test_lint_quoted_block_quote():
    # Ambiguous straight marks are not stripped by assembly, so the block
    # keeps its wrapper and the lint says so.
    inner = _quote_words(55)
    raw = f'He said "{inner} "x" end." and left.\n'
    spec = base_spec([
        {"type": "keep", "start": "He said", "end": "said"},
        {"type": "keep", "start": '"word', "end": 'end."', "role": "quote"},
    ])
    assert "quoted-block-quote" in _lint_checks(verify_case(spec, raw))


def _apparatus(text):
    unit = {"title": "Part 4", "components": [{"kind": "apparatus", "path": "intro"}]}
    return verify_unit(unit, {"intro": text})


def test_lint_runs_on_apparatus():
    long_inline = f"Note: the court held \u201c{_quote_words(50)}\u201d here."
    assert "long-inline-quote" in _lint_checks(_apparatus(long_inline))
    short_block = "> " + _quote_words(10)
    assert "short-block-quote" in _lint_checks(_apparatus(short_block))
    quoted_block = f"> \u201c{_quote_words(60)}\u201d"
    found = _lint_checks(_apparatus(quoted_block))
    assert "quoted-block-quote" in found and "short-block-quote" not in found
    fine_block = "> " + _quote_words(60) + "\n>\n> " + _quote_words(5)
    assert not _lint_checks(_apparatus(fine_block)) & {
        "long-inline-quote", "short-block-quote", "quoted-block-quote"}


def test_lint_does_not_run_on_case_components_in_verify_unit():
    unit = {"title": "Part 4", "components": [{"kind": "case", "path": "c"}]}
    text = f"He wrote \u201c{_quote_words(60)}\u201d."
    assert "long-inline-quote" not in _lint_checks(verify_unit(unit, {"c": text}))


# --- Typst output (Task 6) ----------------------------------------------------
#
# The Typst book hyphenates, sets curly quotes, mirrors its margins, floats
# figures and sets footnotes at the page foot. verify_pdf reads the body
# region by page parity, reads footnotes and figure captions separately, and
# tolerates exactly three normalisations: soft hyphens, line-end hyphen joins
# and curly quotes.

from casebook.verify import _normalise, _sentences, _vocabulary, body_clip  # noqa: E402


def test_soft_hyphen_rejoined():
    assert _normalise("obvi\xadousness and nonobvi\xad ousness") == \
        "obviousness and nonobviousness"


def test_line_end_hyphen_joined_when_the_word_is_in_the_source():
    vocab = _vocabulary("The test of obviousness under section 103.")
    assert _normalise("the test of obvi-\nousness", vocab) == "the test of obviousness"


def test_real_hyphen_compound_kept():
    vocab = _vocabulary("The teaching-suggestion-motivation test was rigid.")
    assert _normalise("the teaching-\nsuggestion-motivation test", vocab) == \
        "the teaching-suggestion-motivation test"
    assert _normalise("the teaching-suggestion-\nmotivation test", vocab) == \
        "the teaching-suggestion-motivation test"


def test_hyphen_join_cannot_invent_a_word():
    # "obvi ousness" printed with a stray space mid-word is not a line-end
    # hyphen and must not be repaired into the source word.
    vocab = _vocabulary("obviousness")
    assert _normalise("obvi ousness", vocab) == "obvi ousness"
    assert _normalise("obviousness", vocab) != _normalise("obvi ousness", vocab)


def test_compound_spelled_both_ways_reads_joined():
    # Part 4 has both "non-obvious" and "nonobvious"; a line end after
    # "non-" cannot say which was meant, so both read joined.
    vocab = _vocabulary("non-obvious subject matter; the nonobvious test")
    assert _normalise("non-\nobvious subject", vocab) == \
        _normalise("non-obvious subject", vocab) == "nonobvious subject"
    # A compound spelled only one way keeps its hyphen mid-line.
    vocab = _vocabulary("a well-known rule")
    assert _normalise("a well-known rule", vocab) == "a well-known rule"


def test_line_break_at_a_dash_is_not_a_space():
    # A line breaks after an em or en dash, or before an em dash, with
    # nothing added, whether or not the source has a space there.
    assert _normalise("Company\u2014\nboth") == _normalise("Company\u2014both")
    assert _normalise("materials\n\u2014 porcelain") == _normalise("materials\u2014 porcelain")
    assert _normalise("materials\u2014\nporcelain") == _normalise("materials\u2014 porcelain")
    assert _normalise("1199\u2013\n1200") == _normalise("1199\u20131200")
    # Words either side of a dash are never run together.
    assert _normalise("a \u2014 b") == "a\u2014b" != _normalise("ab")


def test_curly_quotes_fold():
    assert _normalise("\u201cthe court\u2019s \u2018rule\u2019\u201d \u201etext\u201f \u201aa\u201b") == \
        "\"the court's 'rule'\" \"text\" 'a'"


def test_body_clip_mirrors():
    # Right-hand (odd) pages carry the 76 pt inside margin on the left;
    # left-hand (even) pages on the right. Top and bottom 66 pt; 504 x 720.
    assert body_clip(1) == (76, 66, 434, 654)
    assert body_clip(2) == (70, 66, 428, 654)
    assert body_clip(37) == body_clip(1)
    assert body_clip(38) == body_clip(2)


def test_role_fences_ignored():
    md = ("Before the passage.\n\n::: quote\nThe quoted passage runs here.\n:::\n\n"
          "::: claim\n1. A knob comprising clay.\n:::\n\n"
          "::: subdivision\nII.\n:::\n\n::: disposition\nAFFIRMED.\n:::\n")
    joined = " ".join(_sentences(md, renderer="typst"))
    assert ":::" not in joined
    for role in ("quote", "claim", "subdivision", "disposition"):
        assert role not in joined.replace("quoted", "")
    for text in ("The quoted passage runs here.", "A knob comprising clay.", "AFFIRMED."):
        assert text in joined


def test_notes_head_display():
    md = "### Notes\n\n**1. The reasoning.** Text follows here."
    text = " ".join(_sentences(md, renderer="typst"))
    pieces = [p.strip() for p in text.split(_CHUNK_BOUNDARY) if p.strip()]
    # "NOTES" is set as a display head: its own chunk, never run into the
    # first note.
    assert pieces[0] == "Notes"
    assert pieces[1].startswith("1. The reasoning.")


def test_statute_label_and_section_heads_are_display():
    md = (":::statute 35 U.S.C. § 103 — Conditions\nA patent may not issue.\n:::\n\n"
          "# 4.5 Nonobviousness at the Office\n\nMost law is made in court.\n\n"
          "# Introduction\n\nThe opening words.")
    text = " ".join(_sentences(md, renderer="typst"))
    pieces = [p.strip() for p in text.split(_CHUNK_BOUNDARY) if p.strip()]
    assert "35 U.S.C. § 103 — Conditions" in pieces
    assert "4.5" in pieces and "Nonobviousness at the Office" in pieces
    assert "Introduction" in pieces


def _typst_png(path, size=(400, 300)):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color=(60, 60, 60)).save(path)


def _typst_paragraph(rng, k, min_words=40, max_words=140):
    n = rng.randint(min_words, max_words)
    words = [rng.choice(_VARIED_WORDS) for _ in range(n)]
    # Sentence breaks at varied points, so page breaks fall inside sentences.
    for j in range(rng.randint(8, 20), n, rng.randint(9, 23)):
        words[j] = words[j] + "."
        if j + 1 < n:
            words[j + 1] = words[j + 1].capitalize()
    words[0] = f"Paragraph{k} " + words[0]
    return " ".join(words) + "."


TYPST_DROP = "The dropped sentence about prosecution laches is right here."
TYPST_DUP = ("Paragraph DUP explains that a reissue patent may not enlarge the "
             "scope of the original claims after two years have passed.")
TYPST_FOOTNOTE = ("The court's twelfth footnote observes that the record was "
                  "thin on the point of commercial success.")


def typst_markdown(drop_sentence=False, duplicate=False, drop_footnote=False):
    """A part with an opener, a numbered section, a case with many opinion
    footnotes (so footnote blocks land on pages where a paragraph runs on
    across the break), a floated figure, a statute, role fences, a block
    quote, TeX quotes, a lone backtick, a real hyphen compound and a Notes
    block."""
    rng = random.Random(6)
    intro = "\n\n".join(_typst_paragraph(rng, k) for k in range(6))
    body = []
    for k in range(10, 34):
        para = _typst_paragraph(rng, k)
        if k % 3 == 0:
            n = k // 3
            words = para.split(" ")
            cut = rng.randint(5, len(words) - 5)
            words[cut] = words[cut] + f"[{n}]"
            para = " ".join(words)
            body.append(para)
            note = (TYPST_FOOTNOTE if n == 4 else
                    " ".join(rng.choice(_VARIED_WORDS) for _ in range(rng.randint(12, 70))).capitalize() + ".")
            if not (drop_footnote and n == 4):
                body.append(f"[{n}] {note}")
        else:
            body.append(para)
        if k == 20:
            body.append("![A door knob drawing](../figures/knob.png \"Figure 1. The knob\")"
                        "{width=0.45 credit=\"U.S. Patent No. 2,197 (1841)\"}")
        if k == 16:
            body.append("The ``teaching-suggestion-motivation'' test of the 1970's asked "
                        "whether `prior art taught the step, under 35 U.S.C. § 103.")
            body.append(TYPST_DUP)
            if duplicate:
                body.append(TYPST_DUP)
            sentence = "" if drop_sentence else " " + TYPST_DROP
            body.append("The court turned to the second ground." + sentence +
                        " It then addressed the third ground at some length.")
    quote = " ".join(rng.choice(_VARIED_WORDS) for _ in range(60)).capitalize() + "."
    claim = "1. A knob comprising a shank and a head of clay or porcelain."
    return f"""# Part 9 — Verification

{intro}

# 9.1 Origins and the Framework

{rng.choice(_VARIED_WORDS).capitalize()} opens the section with a short paragraph.

## Hotchkiss v. Greenwood, 52 U.S. (11 How.) 248 (1851)

Mr. Justice NELSON delivered the opinion of the court.

{chr(10).join(chr(10) + p for p in body).strip()}

::: quote
{quote}
:::

::: claim
{claim}
:::

:::statute 35 U.S.C. § 103 — Conditions for patentability
A patent for a claimed invention may not be obtained if the differences
would have been obvious.
:::

### Notes

**1. The reasoning must be explicit.** {_typst_paragraph(rng, 90)}

**2. Analogous art.** {_typst_paragraph(rng, 91)}
"""


def _render_typst(tmp_path, md, name):
    from casebook.typst.render import render_typst_pdf
    _typst_png(tmp_path / "figures" / "knob.png")
    content = tmp_path / "units"
    content.mkdir(exist_ok=True)
    return render_typst_pdf(md, tmp_path / "out" / f"{name}.pdf",
                            title="Part 9 — Verification", version="v1",
                            base_dir=content)


@pytest.fixture(scope="module")
def typst_pdf(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("typst")
    return _render_typst(tmp, typst_markdown(), "clean")


@pytest.mark.requires_typst
def test_typst_fixture_exercises_footnotes_and_floats(typst_pdf):
    """The fixture is only a test if a footnote block sits on a page whose
    body runs on past the break, and a figure floats into a page."""
    import pymupdf
    with pymupdf.open(typst_pdf) as doc:
        assert doc[0].rect.width == 504 and doc[0].rect.height == 720
        assert any(p.get_image_info() for p in doc)
        rules = [i + 1 for i, p in enumerate(doc)
                 for d in p.get_drawings() for it in d["items"]
                 if it[0] == "l" and abs((it[2].x - it[1].x) - 72) < 1]
        assert len(rules) >= 3


@pytest.mark.requires_typst
def test_verify_pdf_clean_on_typst_fixture(typst_pdf):
    findings = verify_pdf(typst_pdf, typst_markdown())
    assert findings == [], [f.message for f in findings]


@pytest.mark.requires_typst
def test_verify_pdf_detects_typst_renderer(typst_pdf):
    # Detected from the 504 x 720 trim above; naming it gives the same.
    assert verify_pdf(typst_pdf, typst_markdown(), renderer="typst") == []
    with pytest.raises(ValueError):
        verify_pdf(typst_pdf, typst_markdown(), renderer="latex")


@pytest.mark.requires_typst
def test_typst_dropped_sentence_fails(tmp_path):
    pdf = _render_typst(tmp_path, typst_markdown(drop_sentence=True), "drop")
    findings = verify_pdf(pdf, typst_markdown())
    loss = [f for f in findings if f.check == "content-loss"]
    assert loss and any("prosecution laches" in f.message for f in loss), findings


@pytest.mark.requires_typst
def test_typst_duplicated_paragraph_fails(tmp_path):
    pdf = _render_typst(tmp_path, typst_markdown(duplicate=True), "dup")
    findings = verify_pdf(pdf, typst_markdown())
    dup = [f for f in findings if f.check == "content-duplicated"]
    assert dup and any("Paragraph DUP" in f.message for f in dup), findings
    assert all(f.severity == "error" for f in dup)


@pytest.mark.requires_typst
def test_typst_missing_footnote_fails(tmp_path):
    pdf = _render_typst(tmp_path, typst_markdown(drop_footnote=True), "nofn")
    findings = verify_pdf(pdf, typst_markdown())
    loss = [f for f in findings if f.check == "content-loss"]
    assert loss and any("twelfth footnote" in f.message for f in loss), findings


@pytest.mark.requires_typst
def test_typst_footnote_text_in_body_is_not_a_footnote(tmp_path):
    """Footnotes are matched against the footnote area: the same words set
    as a body paragraph do not satisfy them."""
    md = typst_markdown()
    rendered = md.replace(f"[4] {TYPST_FOOTNOTE}", f"Note 4. {TYPST_FOOTNOTE}")
    pdf = _render_typst(tmp_path, rendered, "fnbody")
    loss = [f for f in verify_pdf(pdf, md) if f.check == "content-loss"]
    assert any("twelfth footnote" in f.message for f in loss)


def test_line_breaks_at_slashes_and_bracket_pairs_are_not_spaces():
    # Typst breaks after "/" and between ")(" without adding anything.
    assert _normalise("law.cornell.edu/uscode/\ntext/35") == \
        _normalise("law.cornell.edu/uscode/text/35")
    assert _normalise("§ 102(b)\n(2)") == _normalise("§ 102(b)(2)")
    assert _normalise('"[pre]-\nsolution activity"') == _normalise('"[pre]-solution activity"')


def _typst_table_markdown(drop_word=False):
    rng = random.Random(9)
    long_cell = " ".join(rng.choice(_VARIED_WORDS) for _ in range(420))
    if drop_word:
        words = long_cell.split(" ")
        words[300] = "zzqx"
        long_cell = " ".join(words)
    rows = "\n".join(
        f"| Row {k} label | {' '.join(rng.choice(_VARIED_WORDS) for _ in range(9))} "
        f"| {long_cell if k == 3 else 'short cell ' + str(k)} | Last column {k} |"
        for k in range(1, 9))
    intro = "\n\n".join(_typst_paragraph(rng, k) for k in range(4))
    return f"""# 9.2 Tables

{intro}

| Heading one | Heading two words | Heading three | Heading four |
|---|---|---|---|
{rows}

{_typst_paragraph(rng, 50)}
"""


@pytest.mark.requires_typst
def test_typst_table_row_broken_over_pages(tmp_path):
    """A row that breaks over a page: the cell's lines on both pages are
    one cell, and the header row Typst repeats on the next page is not
    spliced into it (nor reported as duplicated)."""
    import pymupdf
    md = _typst_table_markdown()
    pdf = _render_typst(tmp_path, md, "table")
    with pymupdf.open(pdf) as doc:
        assert len(doc) >= 3
        assert sum(p.get_text().count("Heading three") for p in doc) >= 2  # repeated
    assert verify_pdf(pdf, md) == []


@pytest.mark.requires_typst
def test_typst_table_cell_change_fails(tmp_path):
    pdf = _render_typst(tmp_path, _typst_table_markdown(drop_word=True), "table2")
    loss = [f for f in verify_pdf(pdf, _typst_table_markdown()) if f.check == "content-loss"]
    assert loss and any("tables" in f.message for f in loss)


# --- Fix round 1: count-aware loss check, anchored footnote numbers -----------


def _short_sentence_markdown(drop_id=False, drop_footnote=False, drop_affirmed=False,
                             footnote_label="4"):
    rng = random.Random(11)
    paras = [_typst_paragraph(rng, k, 30, 60) for k in range(8)]
    ids = ["Id.", "Id.", "Id."]
    if drop_id:
        ids.pop()
    first_case = "\n\n".join(
        f"{p} {i}" for p, i in zip(paras[:3], ids + [""] * (3 - len(ids))))
    note_a = "" if drop_footnote else "[1] Id. at 5."
    ending = "" if drop_affirmed else "\n\nAffirmed."
    return f"""# 9.3 Short sentences

## Alpha v. Beta, 1 U.S. 1 (1800)

{first_case}

The judgment below was affirmed. The court said so plainly.[1]

{note_a}

{paras[3]} The cited rule applies here.[{footnote_label}]

[{footnote_label}] The fourth footnote explains the cited rule in a few words.
{ending}

## Gamma v. Delta, 2 U.S. 2 (1801)

{paras[4]} The court repeated the point.[1]

[1] Id. at 5.

{paras[5]}
"""


@pytest.mark.requires_typst
def test_short_sentence_markdown_is_clean(tmp_path):
    md = _short_sentence_markdown()
    assert verify_pdf(_render_typst(tmp_path, md, "short"), md) == []


@pytest.mark.requires_typst
def test_typst_dropped_one_of_several_id_sentences_fails(tmp_path):
    pdf = _render_typst(tmp_path, _short_sentence_markdown(drop_id=True), "noid")
    loss = [f for f in verify_pdf(pdf, _short_sentence_markdown()) if f.check == "content-loss"]
    assert any("'Id.'" in f.message for f in loss), loss


@pytest.mark.requires_typst
def test_typst_dropped_one_of_two_identical_footnotes_fails(tmp_path):
    pdf = _render_typst(tmp_path, _short_sentence_markdown(drop_footnote=True), "nofn2")
    loss = [f for f in verify_pdf(pdf, _short_sentence_markdown()) if f.check == "content-loss"]
    assert any("footnotes" in f.message and "1 Id." in f.message for f in loss), loss


@pytest.mark.requires_typst
def test_typst_dropped_affirmed_fails_though_the_word_recurs(tmp_path):
    pdf = _render_typst(tmp_path, _short_sentence_markdown(drop_affirmed=True), "noaff")
    loss = [f for f in verify_pdf(pdf, _short_sentence_markdown()) if f.check == "content-loss"]
    assert any("Affirmed." in f.message for f in loss), loss


@pytest.mark.requires_typst
def test_typst_footnote_number_is_anchored(tmp_path):
    # Footnote 14 printed in place of 4 must not satisfy "4 The fourth ...".
    pdf = _render_typst(tmp_path, _short_sentence_markdown(footnote_label="14"), "fn14")
    loss = [f for f in verify_pdf(pdf, _short_sentence_markdown()) if f.check == "content-loss"]
    assert any("footnotes" in f.message and "fourth footnote" in f.message for f in loss), loss


def test_verify_expects_claim_role_without_outer_marks():
    import casebook.verify as v
    raw = "Claim:\n\n\u201c1. A widget.\u201d\n\nEnd.\n"
    spec = base_spec([
        {"type": "keep", "start": "Claim:", "end": "Claim:"},
        {"type": "keep", "start": "\u201c1. A", "end": "widget.\u201d", "role": "claim"},
        {"type": "keep", "start": "End.", "end": "End."},
    ])
    assert "::: claim\n1. A widget.\n:::" in v._expected_markdown(spec, raw)
    assert not [f for f in verify_case(spec, raw) if f.severity == "error"]


def test_verify_agrees_on_star_page_rejoin():
    import casebook.verify as v
    raw = "The device locates on\n\n*1050\n\nthe touch screen.\n"
    spec = base_spec([{"type": "keep", "start": "The device", "end": "screen."}])
    assert v._expected_markdown(spec, raw) == "The device locates on the touch screen."
    assert not [f for f in verify_case(spec, raw) if f.severity == "error"]


# --- fix H: independent raw-trace provenance, star joins, claim lint ---------

TRACE_RAW = (
    "The court held the patent obvious and the judgment *1050 is affirmed. "
    "See KSR, 550 U.S. 398, 127 S.Ct. 1727 (2007). J.A. 57. The jury agreed.\n"
)


def _trace_spec(**extra):
    return base_spec(
        [{"type": "keep", "start": "The court held", "end": "jury agreed."}],
        strip_citations=["parallel", "record"], **extra,
    )


def test_trace_accepts_logged_removals():
    findings = verify_case(_trace_spec(), TRACE_RAW)
    assert not [f for f in findings if f.check == "unlogged-change"], findings


def test_trace_catches_a_word_deleting_bug_in_strip_star_pages(monkeypatch):
    # Rex probe 2: a bug that also deletes a word. The mirrored provenance
    # check calls the same helper and passes; the raw trace must not.
    import casebook.assemble as a
    real = a.strip_star_pages_with_joins

    def buggy(markdown, *args, **kw):
        text, removed, joins = real(markdown, *args, **kw)
        return text.replace(" obvious", ""), removed, joins

    monkeypatch.setattr(a, "strip_star_pages_with_joins", buggy)
    findings = verify_case(_trace_spec(), TRACE_RAW)
    bad = [f for f in findings if f.check == "unlogged-change"]
    assert bad and bad[0].severity == "error" and "obvious" in bad[0].message


def test_trace_catches_a_word_deleting_bug_in_italics(monkeypatch):
    import casebook.assemble as a
    real = a.italicize_citations

    def buggy(markdown, spec):
        text, entries = real(markdown, spec)
        return text.replace(" jury", ""), entries

    monkeypatch.setattr(a, "italicize_citations", buggy)
    findings = verify_case(_trace_spec(), TRACE_RAW)
    assert [f for f in findings if f.check == "unlogged-change"]


def test_trace_accepts_inserts_headings_fences_and_quote_lifts():
    raw = "Intro text here.\n\nHe said \u201cAlpha beta.\u201d and left.\n\nOmitted part.\n\nEnd text.\n"
    spec = base_spec([
        {"type": "heading", "level": 3, "text": "A Heading"},
        {"type": "keep", "start": "Intro", "end": "here."},
        {"type": "insert", "class": "editorial", "text": "An editor's note."},
        {"type": "keep", "start": "He said", "end": "said"},
        {"type": "keep", "start": "\u201cAlpha", "end": "beta.\u201d", "role": "quote"},
        {"type": "keep", "start": "and left.", "end": "left."},
        {"type": "omit", "start": "Omitted", "end": "part.", "notice": "ellipsis"},
        {"type": "keep", "start": "End text.", "end": "End text."},
    ])
    findings = verify_case(spec, raw)
    assert not [f for f in findings if f.check == "unlogged-change"], findings


def test_star_join_is_a_warning():
    raw = "The device locates on\n\n*1050\n\nthe touch screen.\n"
    spec = base_spec([{"type": "keep", "start": "The device", "end": "screen."}])
    joins = [f for f in verify_case(spec, raw) if f.check == "star-join"]
    assert joins and joins[0].severity == "warning"
    assert "locates on" in joins[0].message and "the touch" in joins[0].message


def test_claim_fence_still_wrapped_in_marks_warns():
    from casebook.verify import _lint_quotations
    mixed = "::: claim\n\"A vehicle pedal, comprising a pivot.\u201d\n:::"
    assert [f.check for f in _lint_quotations(mixed, "t")] == ["quoted-block-quote"]
    straight = '::: claim\n"1. A battery with "a" and "b" parts."\n:::'
    assert [f.check for f in _lint_quotations(straight, "t")] == ["quoted-block-quote"]
    bare = "::: claim\n1. A battery.\n:::"
    assert _lint_quotations(bare, "t") == []


# --- fix H: verify binds footnotes with the converter's own rule ------------


def test_note_defined_before_its_marker_is_not_a_footnote():
    from casebook.verify import _typst_expected
    md = ("## Foo v. Bar, 1 U.S. 1 (1900)\n\n[1] A note text here that is long enough.\n\n"
          "Body sentence cites it.[1] More words follow here.\n")
    exp = _typst_expected(md)
    # The converter prints the early definition as a body paragraph and the
    # later marker literally; verify must expect the same.
    assert exp["footnotes"] == ""
    assert "A note text here" in exp["body"]


def test_footnote_bindings_wrapper_matches_converter():
    from casebook.typst.bindings import footnote_bindings
    md = ("## Foo v. Bar, 1 U.S. 1 (1900)\n\nMajority text.[1]\n\n[1] Majority note.\n\n"
          "Dissent text.[1]\n\n[1] Dissent note.\n")
    assert footnote_bindings(md) == [(4, 2, "1", "[1]"), (8, 6, "1", "[1]")]


# --- fix H round 1: audit entries are validated before they earn allowance ---

def _errors(findings, check):
    return [f for f in findings if f.check == check and f.severity == "error"]


def test_greedy_record_paren_regex_fails_verify(monkeypatch):
    # hprobe a1: a record regex that takes any parenthetical after a cite
    # logs the substantive parenthetical as "removed", so the count balances.
    # The entry fails its class check and earns no allowance.
    import re
    import casebook.assemble as a
    raw = ("The expert agreed. J.A. 57 (testifying that the combination would "
           "not work). The jury agreed.\n")
    spec = base_spec([{"type": "keep", "start": "The expert", "end": "jury agreed."}],
                     strip_citations=["record"])
    assert not [f for f in verify_case(spec, raw) if f.severity == "error"]
    monkeypatch.setattr(a, "_RECORD_PAREN_RE", re.compile(r" ?(?:J\.A\. \d+ )?\([^)]*\)"))
    findings = verify_case(spec, raw)
    invalid = _errors(findings, "invalid-removal")
    assert invalid and "testifying" in invalid[0].message
    assert _errors(findings, "unlogged-change")


def test_greedy_record_sentence_regex_fails_verify(monkeypatch):
    # hprobe a2: a sentence regex that runs on into the next sentence.
    import re
    import casebook.assemble as a
    raw = "The expert agreed. J.A. 57. The jury agreed.\n"
    spec = base_spec([{"type": "keep", "start": "The expert", "end": "jury agreed."}],
                     strip_citations=["record"])
    assert not [f for f in verify_case(spec, raw) if f.severity == "error"]
    monkeypatch.setattr(a, "_RECORD_SENTENCE_RE", re.compile(r" J\.A\. \d+\.(?: [^.]*\.)?"))
    findings = verify_case(spec, raw)
    invalid = _errors(findings, "invalid-removal")
    assert invalid and "jury" in invalid[0].message
    assert _errors(findings, "unlogged-change")


def test_unprinted_ellipsis_earns_no_allowance(monkeypatch):
    # hprobe d2: a deletion-notice omit prints no ". . .", so its three
    # periods must not cover a stray period added elsewhere.
    import casebook.assemble as a
    import casebook.verify as v
    raw = "Majority text, end of it.\n\nDISSENT body here.\n"
    spec = base_spec([
        {"type": "keep", "start": "Majority", "end": "of it."},
        {"type": "omit", "start": "DISSENT", "end": "here.", "notice": "deletion-notice",
         "author": "Roe", "opinion_type": "dissent"},
    ])
    real = a._join_pieces
    fake = lambda pieces, joins: real(pieces, joins).replace("Majority text", "Majority. text")
    monkeypatch.setattr(a, "_join_pieces", fake)
    monkeypatch.setattr(v, "_join_pieces", fake)
    assert _errors(verify_case(spec, raw), "unlogged-change")


def test_validate_removals_rejects_misshapen_entries():
    from casebook.verify import _validate_removals
    audit = {
        "star_pages_removed": ["*1050", "**12", "*1050 is"],
        "footnote_markers_removed": ["[3]", "[^*]", "[3] word"],
        "quotations_lifted": [{"marks": "\u201c\u201d"}, {"marks": "\u201cA"}],
        "claim_quotes_lifted": [{"marks": '"""'}],
        "citations_removed": [
            {"kind": "parallel", "removed": ", 86 S.Ct. 684, 15 L.Ed.2d 545"},
            {"kind": "pins", "removed": ", at *5-12"},
            {"kind": "record", "removed": " See supra J.A. 50950 (PTX 119); J.A. 57 (JMOL Order citing PTX 157)."},
            {"kind": "record", "removed": "See J.A. 56-57 (JMOL Order citing several Samsung documents). "},
            {"kind": "record", "removed": " Joint Appendix (\u201cJA\u201d) 5957 (Megace ES); JA5970 (Megace OS)."},
            {"kind": "record", "removed": ',\u201d J.A. 50950;', "replacement": "\u201d;"},
            {"kind": "record", "removed": " the jury agreed"},              # no cite at all
            {"kind": "record", "removed": " J.A. 57. Then", "replacement": ""},  # new sentence
            {"kind": "record", "removed": ", J.A. 57;", "replacement": "x;"},  # bad replacement
        ],
        "italicized": [{"kind": "id", "text": "Id."}],
    }
    valid, problems = _validate_removals(audit)
    assert valid["star_pages_removed"] == ["*1050", "**12"]
    assert valid["footnote_markers_removed"] == ["[3]", "[^*]"]
    assert len(valid["quotations_lifted"]) == 1 and valid["claim_quotes_lifted"] == []
    assert len(valid["citations_removed"]) == 3
    assert valid["italicized"] == audit["italicized"]  # other keys pass through
    assert len(problems) == 10


def test_typst_expected_splits_lines_like_the_converter():
    # The converter splits with str.splitlines(); a U+2028 or form feed in
    # the text used to shift verify's line numbers and crash it.
    from casebook.verify import _typst_expected
    for sep in ("\u2028", "\x0c"):
        md = f"# Case\n\nBody text{sep}more text with a note.[1] Here.\n\n[1] The note.\n"
        assert _typst_expected(md)["footnotes"] == "1 The note."


# --- fix H round 2: citation removals must parse as citation grammar --------

_OVERBROAD = [
    # (probe, raw, end anchor, assemble regex to replace, over-broad pattern)
    ("m1", "The expert agreed, J.A. 5, Graham Deere and then stopped.\n", "stopped.",
     "_RECORD_CLAUSE_RE", r", J\.A\. 5, Graham Deere(?= and)"),
    ("m2", "The expert agreed. J.A. 5; Graham Deere held otherwise.\n", "otherwise.",
     "_RECORD_SENTENCE_RE", r" J\.A\. 5; Graham Deere(?= held)"),
    ("m4", "The expert agreed (J.A. 5; A B C I) here.\n", "here.",
     "_RECORD_PAREN_RE", r" \(J\.A\. 5; A B C I\)"),
    ("m6", "The expert agreed (J.A. 5; several order form) here.\n", "here.",
     "_RECORD_PAREN_RE", r" \(J\.A\. 5; several order form\)"),
    ("m7", "The expert agreed (J.A. 5; order or verdict at several instructions) here.\n", "here.",
     "_RECORD_PAREN_RE", r" \(J\.A\. 5; order or verdict at several instructions\)"),
    ("m9", "It was obvious. J.A. 5. \u201cThe Combination Fails\u201d Done.\n", "Done.",
     "_RECORD_SENTENCE_RE", r" J\.A\. 5\. \u201cThe Combination Fails\u201d"),
    ("m12", "It was obvious. J.A. 5. 12 Claims Fail. Done.\n", "Done.",
     "_RECORD_SENTENCE_RE", r" J\.A\. 5\. 12 Claims Fail\."),
    ("n2d", "The expert agreed (J.A. 5; Expert Testified Combination Fails) here.\n", "here.",
     "_RECORD_PAREN_RE", r" \(J\.A\. \d+; Expert Testified Combination Fails\)"),
]


@pytest.mark.parametrize("probe,raw,end,attr,pattern", _OVERBROAD, ids=[p[0] for p in _OVERBROAD])
def test_overbroad_citation_removal_fails_verify(monkeypatch, probe, raw, end, attr, pattern):
    import re
    import casebook.assemble as a
    start = " ".join(raw.split()[:2])
    spec = base_spec([{"type": "keep", "start": start, "end": end}], strip_citations=["record"])
    monkeypatch.setattr(a, attr, re.compile(pattern))
    findings = verify_case(spec, raw)
    assert _errors(findings, "invalid-removal"), (probe, a.assemble(spec, raw).markdown)


def test_citation_grammar_accepts_corpus_shapes():
    from casebook.verify import _invalid_citation
    corpus = [
        ", 86 S.Ct. 684, 15 L.Ed.2d 545", ", at *5-12", " at *13.",
        " (quoting J.A. 20743)", " (citing J.A. 10640-52)", "J.A. 55 ",
        " J.A. 40872, 40874.", " J.A. 11982:23-11983:2.", " J.A. 1150-1151 at \u00b6 32.",
        " J.A. 66, 345-51.",
        " See supra J.A. 50950 (PTX 119); J.A. 51028, 51084 (PTX 120)",
        " Joint Appendix (\u201cJA\u201d) 5957", " J.A. 3958 at 6:27-36.",
        ", *10–*13", " App. to Pet. for Cert. 195a.",
    ]
    for removed in corpus:
        assert _invalid_citation({"kind": "record", "removed": removed}) is None, removed
    assert _invalid_citation({"kind": "record", "removed": ',\u201d J.A. 50950;',
                              "replacement": "\u201d;"}) is None
    # The comma-quote lead is only allowed with a replacement.
    assert _invalid_citation({"kind": "record", "removed": ',\u201d J.A. 50950;'})
    # The one corpus phrase is allowed only as that phrase.
    assert _invalid_citation({"kind": "record",
                              "removed": " J.A. 5 (JMOL Order citing several Apple documents)"})


@pytest.mark.requires_typst
@pytest.mark.parametrize("expected,actual", [
    ("The court held the claim valid.\n\nThe district court affirmed.",
     "The district court affirmed.\n\nThe court held the claim valid."),
    ("The court held the claim valid.",
     "The court held the claim valid.\n\nThe court reversed the judgment."),
    ("The patent requires 10", "The patent requires 100"),
    ("The patent requires 10 dollars per unit.", "The patent requires 100 dollars per unit."),
    ("The claim specifies DNA sequence ACGt.", "The claim specifies DNA sequence ACGT."),
    ("| Claim | Result |\n|---|---|\n| 1 | Valid |\n| 2 | Invalid |",
     "| Claim | Result |\n|---|---|\n| 1 | Invalid |\n| 2 | Valid |"),
])
def test_typst_ordered_pdf_proof_rejects_changed_content(tmp_path, expected, actual):
    pdf = _render_typst(tmp_path, actual, "changed")
    findings = verify_pdf(pdf, expected)
    assert any(f.severity == "error" for f in findings), findings
    assert verify_pdf(_render_typst(tmp_path, expected, "control"), expected) == []


@pytest.mark.requires_typst
def test_typst_embedded_image_identity(tmp_path):
    import pymupdf
    from casebook.typst.render import render_typst_pdf
    first = tmp_path / "first.png"
    second = tmp_path / "second.png"
    for path, color in ((first, (255, 0, 0)), (second, (0, 0, 255))):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 40), 0)
        pix.set_rect(pix.irect, color)
        pix.save(path)
    md = '![Diagram](first.png "Same caption")'
    clean = render_typst_pdf(md, tmp_path / 'good.pdf', 'Review', 'fixture', base_dir=tmp_path)
    assets = {first.resolve(): first.read_bytes()}
    assert verify_pdf(clean, md, base_dir=tmp_path, asset_bytes=assets) == []
    changed = render_typst_pdf(md.replace('first.png', 'second.png'), tmp_path / 'bad.pdf',
                               'Review', 'fixture', base_dir=tmp_path)
    assert any(f.check == 'figure-identity' and f.severity == 'error'
               for f in verify_pdf(changed, md, base_dir=tmp_path, asset_bytes=assets))


@pytest.mark.requires_typst
def test_typst_binding_rejects_link_to_wrong_note(tmp_path):
    import pymupdf
    md = ("First supporting statement.[1]\n\nSecond supporting statement.[2]\n\n"
          "[1] First original note.\n\n[2] Second original note.")
    clean = _render_typst(tmp_path, md, 'note-clean')
    assert verify_pdf(clean, md) == []
    with pymupdf.open(clean) as doc:
        links = doc[0].get_links()
        links[0]['to'], links[1]['to'] = links[1]['to'], links[0]['to']
        for link in links:
            doc[0].update_link(link)
        changed = tmp_path / 'changed-link.pdf'
        doc.save(changed)
    assert any(f.check == 'footnote-binding' for f in verify_pdf(changed, md))


@pytest.mark.requires_typst
def test_typst_required_links_cannot_silently_disappear(tmp_path):
    import pymupdf
    md = 'The court referenced it.[1]\n\n[1] The original note.'
    clean = _render_typst(tmp_path, md, 'note-required')
    assert verify_pdf(clean, md, require_footnote_links=True) == []
    with pymupdf.open(clean) as doc:
        for link in doc[0].get_links():
            doc[0].delete_link(link)
        changed = tmp_path/'without-links.pdf'
        doc.save(changed)
    assert verify_pdf(changed, md) == []  # intentional KDP stripping
    assert any(f.check == 'footnote-binding' for f in verify_pdf(changed, md, require_footnote_links=True))


# Candidate and source-level provenance regressions. The raw and spec are
# synthetic and are assembled through the public API.

def test_verify_exact_candidate_rejects_changed_first_assembly():
    from casebook.assemble import assemble, AssembleResult
    raw = "The court held the claim was not obvious. We affirm."
    spec = base_spec([{"type": "keep", "start": "The court", "end": "We affirm."}])
    actual = assemble(spec, raw)
    changed = AssembleResult(actual.markdown.replace("not obvious", "obvious"), actual.audit)
    assert _errors(verify_case(spec, raw, candidate=changed), "provenance-ledger")


def test_fix_regression_is_detected_from_independent_raw(monkeypatch):
    import casebook.assemble as a
    import casebook.verify as v
    raw = "The court held the claim was not obvious. We affirm."
    spec = base_spec([{"type": "keep", "start": "The court", "end": "We affirm."}])
    real = a._apply_fixes
    def bad_fix(text, fixes):
        fixed, audit = real(text, fixes)
        return fixed.replace("not obvious", "obvious"), audit
    monkeypatch.setattr(a, "_apply_fixes", bad_fix)
    monkeypatch.setattr(v, "_apply_fixes", bad_fix)
    assert _errors(verify_case(spec, raw), "provenance")


def test_material_internal_gap_is_an_error():
    raw = "The panel held the claim was not invalid and affirmed. We agree."
    spec = base_spec([{"type": "keep", "start": "The panel", "end": "was"},
                      {"type": "keep", "start": "invalid", "end": "We agree."}])
    assert _errors(verify_case(spec, raw), "source-gap")


@pytest.mark.parametrize("category", ["reporter-page-number", "caption-citation", "source-statement",
                                       "counsel-block", "judge-block", "parallel-citation",
                                       "paragraph-number", "footnote-body", "footnote-reference"])
def test_silent_category_requires_source_form(category):
    raw = "The panel held the claim was not invalid because the product worked. We agree."
    spec = base_spec([{"type": "keep", "start": "The panel", "end": "was"},
                      {"type": "omit", "start": "not", "end": "because", "notice": "none", "category": category},
                      {"type": "keep", "start": "the product", "end": "We agree."}])
    assert _errors(verify_case(spec, raw), "silent-omission")


def test_substantive_bracket_quantity_is_never_cut_as_footnote():
    from casebook.assemble import assemble
    raw = "The claim requires [3] teeth. We affirm.\n\n[3] An unrelated procedural note."
    spec = base_spec([{"type": "keep", "start": "The claim", "end": "We affirm."},
                      {"type": "omit", "start": "[3] An unrelated", "end": "note.", "notice": "ellipsis"}])
    actual = assemble(spec, raw)
    assert "requires [3] teeth" in actual.markdown
    assert not _errors(verify_case(spec, raw, actual), "provenance")


def test_retained_dissent_note_does_not_attach_to_removed_majority_note():
    from casebook.assemble import assemble
    raw = "Majority rejects obviousness.[1]\n\nDissent would affirm.[1]\n\n[1] Majority citation.\n\n[1] Dissent citation."
    spec = base_spec([{"type": "keep", "start": "Majority", "end": "Dissent would affirm.[1]"},
                      {"type": "omit", "start": "[1] Majority citation.", "end": "citation.", "notice": "ellipsis"},
                      {"type": "keep", "start": "[1] Dissent citation.", "end": "citation."}])
    actual = assemble(spec, raw)
    assert "Majority rejects obviousness.[1]" not in actual.markdown
    assert "Dissent would affirm.[1]" in actual.markdown
    assert not [f for f in verify_case(spec, raw, actual) if f.severity == "error"]
    assert actual.audit["footnote_plan"][0]["remove"]
    assert not actual.audit["footnote_plan"][1]["remove"]


def test_ambiguous_repeated_note_with_mixed_retention_fails():
    raw = "Majority rejects obviousness.[1]\n\nDissent agrees.[1] It repeats.[1]\n\n[1] Majority citation.\n\n[1] Dissent citation."
    spec = base_spec([{"type": "keep", "start": "Majority", "end": "repeats.[1]"},
                      {"type": "omit", "start": "[1] Majority citation.", "end": "citation.", "notice": "ellipsis"},
                      {"type": "keep", "start": "[1] Dissent citation.", "end": "citation."}])
    assert _errors(verify_case(spec, raw), "footnote-integrity")


def test_rendered_url_wrap_requires_known_url_at_physical_line_break():
    from casebook.verify import _exact_rendered

    expected = "https://www.dictionary.com/browse/individual (definition)"
    assert _exact_rendered("https://www.dictionary.\ncom/browse/individual (definition)",
                           expected, frozenset()) == expected
    assert _exact_rendered("https://www.dictionary. com/browse/individual (definition)",
                           expected, frozenset()) != expected
    assert _exact_rendered("https://www.dictionary.\ncom/browse/Individual (definition)",
                           expected, frozenset()) != expected


def test_bracketed_claim_element_is_not_a_silent_note_body():
    raw = "The representative claim recites:\n\n[3] teeth arranged in a circular array.\n\nThe next element is the shaft."
    spec = base_spec([{"type": "keep", "start": "The representative", "end": "recites:"},
                      {"type": "omit", "start": "[3] teeth", "end": "array.", "notice": "none", "category": "footnote-body"},
                      {"type": "keep", "start": "The next", "end": "shaft."}])
    assert _errors(verify_case(spec, raw), "silent-omission")


def test_actual_source_footnote_body_can_be_omitted_silently():
    raw = "The result is affirmed.[3] Further discussion.[4]\n\nNOTES\n\n[3] An earlier note.\n\n[4] A retained note."
    spec = base_spec([{"type": "keep", "start": "The result", "end": "discussion.[4]"},
                      {"type": "omit", "start": "NOTES", "end": "NOTES", "notice": "none", "category": "source-statement"},
                      {"type": "omit", "start": "[3] An earlier", "end": "note.", "notice": "none", "category": "footnote-body"},
                      {"type": "keep", "start": "[4] A retained", "end": "note."}])
    assert not [f for f in verify_case(spec, raw) if f.severity == "error"]


def test_silent_note_reference_rejects_inline_substantive_number():
    raw = "3\n\nThe claim requires 3 teeth. We affirm."
    spec = base_spec([{"type": "keep", "start": "The claim", "end": "requires"},
                      {"type": "omit", "start": "3", "end": "3", "notice": "none", "category": "footnote-reference"},
                      {"type": "keep", "start": "teeth", "end": "affirm."}])
    assert _errors(verify_case(spec, raw), "silent-omission")


def test_silent_note_body_cannot_include_unlabeled_following_ruling():
    raw = "The court cited a note.[3]\n\n[3] The note handles a minor procedural point.\n\nWe reverse all claims.\n\nThe next question concerns remedies."
    spec = base_spec([{"type": "keep", "start": "The court", "end": "note.[3]"},
                      {"type": "omit", "start": "[3] The note", "end": "all claims.", "notice": "none", "category": "footnote-body"},
                      {"type": "keep", "start": "The next", "end": "remedies."}])
    assert _errors(verify_case(spec, raw), "silent-omission")


def test_ellipsis_before_claim_list_cannot_be_discarded_as_footnote():
    from casebook.assemble import assemble
    raw = "The representative claim recites:\n\nWe reverse all claims.\n\n[3] teeth arranged in a circular array.\n\nThe next element is the shaft."
    spec = base_spec([{"type": "keep", "start": "The representative", "end": "recites:"},
                      {"type": "omit", "start": "We reverse", "end": "claims.", "notice": "ellipsis"},
                      {"type": "keep", "start": "[3] teeth", "end": "shaft."}])
    actual = assemble(spec, raw)
    assert ". . ." in actual.markdown
    assert not [f for f in verify_case(spec, raw, actual) if f.severity == "error"]


def test_ordinary_bracket_index_inside_claim_is_not_a_cut_note():
    from casebook.assemble import assemble
    raw = "A method for computing x[2] from x[1].\n\nThe court affirmed.\n\n[2] A procedural note."
    spec = base_spec([{"type": "keep", "start": "A method", "end": "x[1].", "role": "claim"},
                      {"type": "keep", "start": "The court", "end": "affirmed."},
                      {"type": "omit", "start": "[2] A procedural", "end": "note.", "notice": "ellipsis"}])
    actual = assemble(spec, raw)
    assert "computing x[2] from x[1]" in actual.markdown
    assert not [f for f in verify_case(spec, raw, actual) if f.severity == "error"]


def test_standalone_star_inside_claim_formula_is_preserved():
    from casebook.assemble import assemble
    raw = "A method calculating 5\n\n*10\n\nplus y."
    spec = base_spec([{"type": "keep", "start": "A method", "end": "plus y.", "role": "claim"}])
    actual = assemble(spec, raw)
    assert "*10" in actual.markdown
    assert not [f for f in verify_case(spec, raw, actual) if f.severity == "error"]


# --- party-brief citations and declared citation cuts -------------------------

BRIEF_RAW = ("Chemours argues the polymer is better. Appellant's Br. 19. The Board "
             "agreed. Id. at 21. Next.\n")


def test_brief_and_declared_cut_verify_clean():
    spec = base_spec([{"type": "keep", "start": "Chemours argues", "end": "Next."}],
                     strip_citations=["record"],
                     cut_citations=[{"after": "The Board agreed.", "cite": "Id. at 21."}])
    findings = verify_case(spec, BRIEF_RAW)
    assert not [f for f in findings if f.severity == "error"], findings


def test_declared_cut_of_prose_is_invalid():
    raw = "Chemours argues the polymer is better. The Board agreed with it. Next.\n"
    spec = base_spec([{"type": "keep", "start": "Chemours argues", "end": "Next."}],
                     cut_citations=[{"after": "is better.", "cite": "The Board agreed with it."}])
    assert "invalid-removal" in codes(verify_case(spec, raw))


def test_remaining_brief_cite_and_dangling_id_warn():
    spec = base_spec([{"type": "keep", "start": "Chemours argues", "end": "Next."}],
                     strip_citations=["record"])
    found = {f.check for f in verify_case(spec, BRIEF_RAW) if f.severity == "warning"}
    assert "brief-id" in found
    spec2 = base_spec([{"type": "keep", "start": "Chemours argues", "end": "Next."}])
    msgs = [f.message for f in verify_case(spec2, BRIEF_RAW) if f.check == "citation-policy"]
    assert any("Br. 19" in m for m in msgs)


def test_see_eg_brief_sentence_verifies():
    raw = "Prior art had it. See, e.g., Appellee's Br. 25-26. Even so, next.\n"
    spec = base_spec([{"type": "keep", "start": "Prior art", "end": "next."}], strip_citations=["record"])
    assert not [f for f in verify_case(spec, raw) if f.severity == "error"]


def test_supreme_court_brief_and_ibid_cut_verify_clean():
    raw = ("The spot matters. See Brief for Petitioners 10\u201311. It is short. "
           "Id., at 11. Each patent says so. See ibid. Next.\n")
    spec = base_spec([{"type": "keep", "start": "The spot", "end": "Next."}],
                     strip_citations=["record"],
                     cut_citations=[{"after": "It is short.", "cite": "Id., at 11."},
                                    {"after": "Each patent says so.", "cite": "See ibid."}])
    assert not [f for f in verify_case(spec, raw) if f.severity == "error"]


def test_declared_ibid_with_quotation_note_and_mid_sentence_id_verify_clean():
    raw = ("It binds. See Brief for Petitioners 10. It is short. See id., at 10-11; "
           "Amgen, 872 F. 3d, at 1371. A standard \u201cfor all.\u201d Ibid. (internal quotation marks omitted). Next.\n")
    spec = base_spec([{"type": "keep", "start": "It binds.", "end": "Next."}],
                     strip_citations=["record"],
                     cut_citations=[{"after": "It is short. See", "cite": "id., at 10-11;"},
                                    {"after": "A standard \u201cfor all.\u201d", "cite": "Ibid. (internal quotation marks omitted)."}])
    found = verify_case(spec, raw)
    assert not [f for f in found if f.severity == "error"], found


def test_declared_brief_cut_may_carry_its_parenthetical():
    raw = ('Ariad concedes the requirement. See Appellee Br. 2 ("a description (i) of the '
           'invention, and (ii) of the manner."). Instead Ariad contends otherwise. It held so (CA Fed. 1990); '
           'cf. Brief for United States as Amicus Curiae 33 (arguing that reliance matters). Next.\n')
    spec = base_spec([{"type": "keep", "start": "Ariad concedes", "end": "Next."}],
                     cut_citations=[
                         {"after": "Ariad concedes the requirement.",
                          "cite": 'See Appellee Br. 2 ("a description (i) of the invention, and (ii) of the manner.").'},
                         {"after": "It held so (CA Fed. 1990)",
                          "cite": "; cf. Brief for United States as Amicus Curiae 33 (arguing that reliance matters)"}])
    found = verify_case(spec, raw)
    assert not [f for f in found if f.severity == "error"], found


def test_declared_paren_without_a_brief_cite_is_invalid():
    raw = "The court held so. (arguing that the rule is wrong). Next.\n"
    spec = base_spec([{"type": "keep", "start": "The court", "end": "Next."}],
                     cut_citations=[{"after": "The court held so.", "cite": "(arguing that the rule is wrong)."}])
    assert "invalid-removal" in codes(verify_case(spec, raw))


def test_automatic_record_strip_still_refuses_a_brief_parenthetical():
    from casebook.verify import _invalid_citation
    assert _invalid_citation({"kind": "record", "removed": " See Appellee Br. 2 (arguing a point)."})


def test_brief_id_after_straight_nested_quote_marks_warns():
    raw = ("It rejects the label, see Brief for Petitioner 4, but argues. It is a truth "
           "\" 'apart from action.' \" Id., at 23. Next.\n")
    spec = base_spec([{"type": "keep", "start": "It rejects", "end": "Next."}], strip_citations=["record"])
    assert "brief-id" in {f.check for f in verify_case(spec, raw)}


def test_declared_keep_cut_verifies_clean():
    raw = ("He argues it is a truth \" 'apart from action.' \" Id., at 23, 26 (quoting Mayo, 566 U.S., at 71). "
           "But see Brief for Petitioner 4. Next.\n")
    spec = base_spec([{"type": "keep", "start": "He argues", "end": "Next."}], strip_citations=["record"],
                     cut_citations=[{"after": "'apart from action.' \"",
                                     "cite": "Id., at 23, 26 (quoting Mayo, 566 U.S., at 71)",
                                     "keep": "Mayo, 566 U.S., at 71"}])
    found = verify_case(spec, raw)
    assert not [f for f in found if f.severity == "error"], found


def test_declared_keep_cannot_hide_prose():
    from casebook.verify import _invalid_citation
    assert _invalid_citation({"kind": "declared", "removed": " The court erred (quoting Mayo, 566 U.S., at 71)",
                              "replacement": " Mayo, 566 U.S., at 71"})
    assert _invalid_citation({"kind": "declared", "removed": " Id., at 23 (quoting Mayo, 566 U.S., at 71)",
                              "replacement": " Mayo, 566 U.S., at 72"})
    assert _invalid_citation({"kind": "declared", "removed": " Id., at 23 (quoting Mayo, 566 U.S., at 71)",
                              "replacement": " Mayo, 566 U.S., at 71"}) is None


def test_declared_oral_argument_cut_with_link_and_trailing_signal():
    from casebook.verify import _invalid_citation
    ok = {"kind": "declared",
          "removed": " Oral Argument at 1:00-2:15 http://example.gov/ default.aspx?fl=2015-1244.mp3; see also"}
    assert _invalid_citation(ok) is None
    prose = {"kind": "declared", "removed": " Oral Argument at 1:00-2:15 http://example.gov/ and the court agreed"}
    assert _invalid_citation(prose)
    no_brief = {"kind": "declared", "removed": " http://example.gov/x.mp3; see also"}
    assert _invalid_citation(no_brief)


def test_declared_cut_of_a_docketed_lower_court_brief():
    from casebook.verify import _invalid_citation
    assert _invalid_citation({"kind": "declared", "removed":
        " En Banc Response Brief for Defendant-Appellant in No. 11-1301 (CA Fed.) p. 50, n. 3."}) is None
    assert _invalid_citation({"kind": "declared", "removed":
        " Brief for Defendant-Appellant in No. 11-1301 (CA Fed.) p. 50, which the court rejected."})
