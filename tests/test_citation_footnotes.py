"""citations.drop_citation_only_footnotes: a footnote whose whole text is
citations goes, with its markers. A declared ledger stage ("cite_note"):
verify replays each edit and checks it independently -- the note is a
source footnote, its text is citation grammar, every marker of it goes and
nothing else does -- and rejects the stage when the option is off."""
import dataclasses

import pytest

from casebook.assemble import assemble, text_hash
from casebook.editorial import preset
from casebook.verify import verify_case

ON = preset("neutral")
OFF = preset("wagner-patent")

BODY = ("The claims are obvious.[1] The prior art taught the step.[2] "
        "We affirm.[3]")
NOTES = {
    "1": "[1] See Graham v. John Deere Co., 383 U.S. 1, 17-18 (1966); 35 U.S.C. \u00a7 103.",
    "2": "[2] The examiner relied on the Smith reference, which the Board found persuasive.",
    "3": "[3] Id. at 18.",
}


def raw_with(notes=("1", "2", "3"), body=BODY):
    return body + "\n\n" + "\n\n".join(NOTES[n] for n in notes) + "\n"


def spec_for(raw, **extra):
    return {"id": "f", "case_name": "F v. G", "citation": "1 F.4th 1 (Fed. Cir. 2021)",
            "source": {"provider": "courtlistener", "retrieved": "2026-08-14",
                       "rights": "judicial-opinion"},
            "status": "draft", "italicize_case_names": False,
            "blocks": [{"type": "keep", "start": "The claims", "end": raw.rstrip()[-12:]}],
            **extra}


def errors(findings):
    return [f for f in findings if f.severity == "error"]


def test_drops_citation_only_notes_and_their_markers():
    raw = raw_with()
    spec = spec_for(raw)
    out = assemble(spec, raw, ON)
    assert out.markdown == ("The claims are obvious. The prior art taught the step.[2] We affirm."
                            "\n\n" + NOTES["2"])
    dropped = [e for e in out.audit["citations_removed"] if e["kind"] == "cite_note"]
    assert {e["label"] for e in dropped} == {"1", "3"}
    assert any(b["stage"] == "cite_note" for b in out.audit["edit_batches"])
    assert not errors(verify_case(spec, raw, candidate=out, options=ON))


def test_last_note_dropped_cleanly():
    raw = raw_with(("2", "3"), body="The prior art taught the step.[2] We affirm.[3]")
    spec = spec_for(raw)
    spec["blocks"][0]["start"] = "The prior art"
    out = assemble(spec, raw, ON)
    assert out.markdown == "The prior art taught the step.[2] We affirm.\n\n" + NOTES["2"]
    assert not errors(verify_case(spec, raw, candidate=out, options=ON))


def test_off_under_wagner_patent_and_per_case():
    raw = raw_with()
    for spec, opts in ((spec_for(raw), OFF),
                       (spec_for(raw, editorial={"citations": {"drop_citation_only_footnotes": False}}), ON)):
        out = assemble(spec, raw, opts)
        assert NOTES["1"] in out.markdown and "obvious.[1]" in out.markdown
        assert not errors(verify_case(spec, raw, candidate=out, options=opts))


def test_a_note_with_any_prose_stays():
    raw = raw_with(("2",), body="The prior art taught the step.[2]")
    spec = spec_for(raw)
    spec["blocks"][0]["start"] = "The prior art"
    assert assemble(spec, raw, ON).markdown == raw.rstrip()


def test_a_note_followed_by_a_continuation_paragraph_stays():
    raw = ("The claims are obvious.[1]\n\n" + NOTES["1"] +
           "\n\nThe Board agreed with that reading of the statute.\n")
    spec = spec_for(raw)
    assert "[1] See Graham" in assemble(spec, raw, ON).markdown


def _forge(out, edits, labels):
    """Apply `edits` [(start, end)] to the final markdown as a cite_note batch."""
    md = out.markdown
    batch = {"stage": "cite_note", "edits": [
        {"start": s, "end": e, "old": md[s:e], "new": "", "before": "", "after": ""} for s, e in edits]}
    batches = [b for b in out.audit["edit_batches"] if b["stage"] not in ("italic", "cite_note")]
    batches += [batch] + [b for b in out.audit["edit_batches"] if b["stage"] == "italic"]
    new_md, last = [], 0
    for s, e in edits:
        new_md.append(md[last:s])
        last = e
    new_md.append(md[last:])
    new_md = "".join(new_md)
    entries = [{"kind": "cite_note", "label": l, "text": md[s:e].strip(), "removed": md[s:e]}
               for (s, e), l in zip(edits, labels)]
    audit = dict(out.audit, edit_batches=batches,
                 citations_removed=[e for e in out.audit["citations_removed"] if e["kind"] != "cite_note"] + entries,
                 markdown_sha256=text_hash(new_md))
    return out._replace(markdown=new_md, audit=audit)


@pytest.mark.parametrize("name", ["neutral", "baker-torts", "wagner-patent"])
def test_forged_drop_of_a_prose_note_fails(name):
    opts = dataclasses.replace(preset(name), drop_citation_only_footnotes=False)
    raw = raw_with(("2",), body="The prior art taught the step.[2]")
    spec = spec_for(raw)
    spec["blocks"][0]["start"] = "The prior art"
    out = assemble(spec, raw, opts)
    md = out.markdown
    m, d = md.index("[2]"), md.index("\n\n[2]")
    forged = _forge(out, [(m, m + 3), (d, len(md))], ["2", "2"])
    for check in (opts, preset(name)):
        assert errors(verify_case(spec, raw, candidate=forged, options=check))


@pytest.mark.parametrize("name", ["neutral", "baker-torts", "wagner-patent"])
def test_forged_drop_that_leaves_a_marker_fails(name):
    """Dropping a citation-only note but keeping one of its markers."""
    opts = preset(name)
    raw = raw_with(("1",), body="The claims are obvious.[1] Indeed so.[1]")
    spec = spec_for(raw, editorial={"citations": {"drop_citation_only_footnotes": False}})
    out = assemble(spec, raw, opts)
    md = out.markdown
    m, d = md.index("[1]"), md.index("\n\n[1]")
    forged = _forge(out, [(m, m + 3), (d, len(md))], ["1", "1"])
    assert errors(verify_case(spec, raw, candidate=forged, options=opts))


def test_candidate_with_notes_dropped_but_checked_with_option_off_fails():
    raw = raw_with()
    spec = spec_for(raw)
    out = assemble(spec, raw, ON)
    off = dataclasses.replace(ON, drop_citation_only_footnotes=False)
    found = errors(verify_case(spec, raw, candidate=out, options=off))
    assert any("cite_note" in f.message or "editorial" in f.message for f in found)


def test_batch_check_catches_a_marker_left_behind_and_a_stray_marker():
    from casebook.verify import _cite_note_problems
    text = "Obvious.[1] Indeed so.[1] Also.[2]\n\n" + NOTES["1"] + "\n\n" + NOTES["2"]
    d = text.index("\n\n[1]")
    dend = text.index("\n\n[2] ")
    m = text.index("[1]")
    edit = lambda s, e: {"start": s, "end": e, "old": text[s:e], "new": ""}
    problems = _cite_note_problems(text, [edit(m, m + 3), edit(d, dend)], frozenset({"1", "2"}))
    assert any("left in the text" in p for p in problems)
    m2 = text.index("[2]")
    problems = _cite_note_problems(text, [edit(m2, m2 + 3)], frozenset({"1", "2"}))
    assert any("its note is kept" in p for p in problems)
    m1b = text.index("[1]", m + 1)
    assert _cite_note_problems(text, [edit(m, m + 3), edit(m1b, m1b + 3), edit(d, dend)],
                               frozenset({"1", "2"})) == []
