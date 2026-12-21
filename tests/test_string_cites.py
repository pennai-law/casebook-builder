"""citations.string_cite_keep_first: in a string of three or more case
citations, keep the first. A declared ledger stage ("string"): verify
replays each edit, checks it against an independent grammar, and rejects
it when the option is off or the removal is not such a string."""
import dataclasses

import pytest

from casebook.assemble import assemble, text_hash
from casebook.editorial import preset
from casebook.verify import verify_case

ON = preset("neutral")
OFF = preset("wagner-patent")

A = "Graham v. John Deere Co., 383 U.S. 1, 17-18 (1966)"
B = "KSR Int'l Co. v. Teleflex Inc., 550 U.S. 398, 406 (2007)"
C = "In re Kubin, 561 F.3d 1351, 1360 (Fed. Cir. 2009)"
D = "Graham, 383 U.S., at 36"


def spec_for(raw, **extra):
    return {"id": "s", "case_name": "S v. T", "citation": "1 F.4th 1 (Fed. Cir. 2021)",
            "source": {"provider": "courtlistener", "retrieved": "2026-08-14",
                       "rights": "judicial-opinion"},
            "status": "draft", "italicize_case_names": False,
            "blocks": [{"type": "keep", "start": raw[:12], "end": raw[-12:]}], **extra}


def errors(findings):
    return [f for f in findings if f.severity == "error"]


@pytest.mark.parametrize("raw, expected", [
    (f"The test is settled. See {A}; {B}; {C}. We apply it.",
     f"The test is settled. See {A}. We apply it."),
    (f"The test is settled. {A}; {B}; {C}; {D}. We apply it.",
     f"The test is settled. {A}. We apply it."),
    (f"The rule holds (citing {A}; {B}; {C}) here.",
     f"The rule holds (citing {A}) here."),
])
def test_keeps_the_first_of_three_or_more(raw, expected):
    spec = spec_for(raw)
    out = assemble(spec, raw, ON)
    assert out.markdown == expected
    removed = [e for e in out.audit["citations_removed"] if e["kind"] == "string"]
    assert len(removed) == 1
    assert any(b["stage"] == "string" for b in out.audit["edit_batches"])
    assert not errors(verify_case(spec, raw, candidate=out, options=ON))


@pytest.mark.parametrize("raw", [
    f"The test is settled. See {A}; {B}. We apply it.",                       # only two
    f"The test is settled. See {A}; see also {B}; {C}. We apply it.",         # signal change
    f"The test is settled. See {A}; {B} (holding the claims obvious); {C}. We apply it.",  # explanatory parenthetical
    f"The test as stated in {A}; {B}; {C} and later cases.",                  # not a citation sentence
    f"The test is settled. See {A}; 35 U.S.C. \u00a7 103; {C}. We apply it.",  # a statute in the string
])
def test_leaves_other_strings_alone(raw):
    out = assemble(spec_for(raw), raw, ON)
    assert out.markdown == raw


def test_off_under_wagner_patent():
    raw = f"The test is settled. See {A}; {B}; {C}. We apply it."
    spec = spec_for(raw)
    out = assemble(spec, raw, OFF)
    assert out.markdown == raw
    assert not errors(verify_case(spec, raw, candidate=out, options=OFF))


def test_case_level_switch():
    raw = f"The test is settled. See {A}; {B}; {C}. We apply it."
    spec = spec_for(raw, editorial={"citations": {"string_cite_keep_first": False}})
    assert assemble(spec, raw, ON).markdown == raw


def _forge(out, start, end):
    """Remove markdown[start:end] as if a 'string' stage had done it."""
    md = out.markdown
    batches = [b for b in out.audit["edit_batches"] if b["stage"] != "italic"]
    batches.append({"stage": "string", "edits": [{"start": start, "end": end, "old": md[start:end],
                                                  "new": "", "before": "", "after": ""}]})
    batches += [b for b in out.audit["edit_batches"] if b["stage"] == "italic"]
    new_md = md[:start] + md[end:]
    audit = dict(out.audit, edit_batches=batches,
                 citations_removed=list(out.audit["citations_removed"]) + [
                     {"kind": "string", "text": md[start:end].strip("; "), "removed": md[start:end]}],
                 markdown_sha256=text_hash(new_md))
    return out._replace(markdown=new_md, audit=audit)


@pytest.mark.parametrize("name", ["neutral", "baker-torts", "wagner-patent"])
def test_forged_removal_from_a_two_cite_string_fails(name):
    opts = preset(name)
    raw = f"The test is settled. See {A}; {B}. We apply it."
    spec = spec_for(raw)
    out = assemble(spec, raw, opts)
    at = out.markdown.index("; KSR")
    forged = _forge(out, at, at + len("; " + B))
    assert errors(verify_case(spec, raw, candidate=forged, options=opts))


@pytest.mark.parametrize("name", ["neutral", "baker-torts", "wagner-patent"])
def test_forged_removal_of_prose_fails(name):
    opts = preset(name)
    raw = f"The test is settled. See {A}; {B}; {C}. We apply it with care."
    spec = spec_for(raw, editorial={"citations": {"string_cite_keep_first": False}})
    out = assemble(spec, raw, opts)
    at = out.markdown.index(" with care")
    forged = _forge(out, at, at + len(" with care"))
    assert errors(verify_case(spec, raw, candidate=forged, options=opts))


def test_extra_dropped_citation_fails_even_when_option_is_on():
    """The option authorizes trimming strings of three or more, not
    dropping some other citation: a second removal of the kept first cite
    fails."""
    raw = f"The test is settled. See {A}; {B}; {C}. We apply it."
    spec = spec_for(raw)
    out = assemble(spec, raw, ON)
    at = out.markdown.index(A)
    forged = _forge(out, at - 1, at + len(A))   # " Graham ... (1966)" after "See"
    assert errors(verify_case(spec, raw, candidate=forged, options=ON))


def test_candidate_trimmed_but_checked_with_option_off_fails():
    raw = f"The test is settled. See {A}; {B}; {C}. We apply it."
    spec = spec_for(raw)
    out = assemble(spec, raw, ON)
    off = dataclasses.replace(ON, string_cite_keep_first=False)
    found = errors(verify_case(spec, raw, candidate=out, options=off))
    assert any("string" in f.message for f in found)
