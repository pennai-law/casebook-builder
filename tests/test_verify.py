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
