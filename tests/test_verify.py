from casebook.verify import verify_case, verify_unit

RAW = (
    "Justice NELSON delivered the opinion of the court.[^1]\n"
    "The suit concerned doorknobs.\n"
    "[^1]: A footnote body.\n"
)


def base_spec(blocks, **extra):
    spec = {
        "id": "t", "case_name": "T v. U", "citation": "1 U.S. 1",
        "source": {"provider": "cap", "retrieved": "2026-08-14"},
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
        {"type": "keep", "start": "Justice NELSON", "end": "of the court.[^1]"},
        {"type": "footnote", "label": "1", "action": "drop"},
    ])
    findings = verify_case(spec, RAW)
    errors = [f for f in findings if f.check == "footnote-integrity"]
    assert errors and errors[0].severity == "error"


def test_provenance_detects_injected_text(monkeypatch):
    import casebook.verify as v
    from casebook.assemble import AssembleResult

    def fake(spec, raw):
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

    def fake(spec, raw):
        return AssembleResult(
            "Justice NELSON delivered the opinion of the court.[^1]",
            {"raw_chars": len(raw), "kept_chars": 30, "retention": 0.3,
             "inserts": [], "omissions": [], "problems": [],
             "dropped_footnotes": []},  # wrong: audit under-reports the drop
        )

    monkeypatch.setattr(v, "assemble", fake)
    spec = base_spec([
        {"type": "keep", "start": "Justice NELSON", "end": "of the court.[^1]"},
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

    def fake(spec, raw):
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

    def fake(spec, raw):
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

    def fake(spec, raw_arg):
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
