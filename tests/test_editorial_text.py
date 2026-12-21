"""Editorial options that change a case's text are read identically by
assembly and verification, recorded in the audit, and a candidate made
under other options fails verification."""
import dataclasses

import pytest

from casebook.assemble import assemble
from casebook.editorial import preset, resolve
from casebook.verify import verify_case

RAW = (
    "Judge NEWMAN delivered the opinion of the court.\n\n"
    "The suit was brought against the defendants for infringement.\n\n"
    "We hold the patent valid.\n\n"
    "LOURIE, Circuit Judge, dissenting. I would reverse the judgment.\n"
)


def spec_with(blocks, citation="415 F.3d 1303 (Fed. Cir. 2005)", **extra):
    return {"id": "t", "case_name": "T v. U", "citation": citation,
            "source": {"provider": "courtlistener", "retrieved": "2026-08-14",
                       "rights": "judicial-opinion"},
            "status": "draft", "blocks": blocks, **extra}


BLOCKS = [
    {"type": "keep", "start": "Judge NEWMAN", "end": "of the court."},
    {"type": "omit", "start": "The suit", "end": "infringement.", "notice": "ellipsis"},
    {"type": "keep", "start": "We hold", "end": "valid."},
    {"type": "omit", "start": "LOURIE", "end": "the judgment.", "notice": "deletion-notice",
     "author": "Lourie", "opinion_type": "dissent"},
]


def errors(findings):
    return [f for f in findings if f.severity == "error"]


@pytest.mark.parametrize("name, mark, title", [
    ("wagner-patent", ". . .", "Justice"),
    ("neutral", ". . .", "Judge"),
    ("baker-torts", "\u2026", "Judge"),
])
def test_mark_and_notice_follow_the_preset(name, mark, title):
    spec = spec_with(BLOCKS)
    opts = preset(name)
    out = assemble(spec, RAW, opts)
    assert out.markdown == (f"Judge NEWMAN delivered the opinion of the court.\n\n{mark}\n\n"
                            f"We hold the patent valid.\n\n"
                            f"[{title} Lourie's dissenting opinion is omitted.]")
    assert out.audit["editorial"] == opts.text_options()
    assert not errors(verify_case(spec, RAW, candidate=out, options=opts))


def test_default_options_are_neutral():
    spec = spec_with(BLOCKS)
    assert assemble(spec, RAW).markdown == assemble(spec, RAW, preset("neutral")).markdown


@pytest.mark.parametrize("made, checked", [
    ("wagner-patent", "neutral"), ("neutral", "baker-torts"), ("baker-torts", "wagner-patent"),
])
def test_candidate_made_under_other_options_fails(made, checked):
    spec = spec_with(BLOCKS)
    out = assemble(spec, RAW, preset(made))
    found = errors(verify_case(spec, RAW, candidate=out, options=preset(checked)))
    assert any(f.check == "provenance-audit" and "editorial" in f.message for f in found)


@pytest.mark.parametrize("name", ["wagner-patent", "neutral", "baker-torts"])
def test_hand_edited_mark_fails_under_every_preset(name):
    """A candidate whose omission mark was swapped after assembly (audit
    left claiming the preset's) fails: the trace finds an unexplained token."""
    spec = spec_with(BLOCKS)
    opts = preset(name)
    out = assemble(spec, RAW, opts)
    other = "\u2026" if opts.omission_mark == ". . ." else ". . ."
    tampered = out._replace(markdown=out.markdown.replace(opts.omission_mark, other))
    tampered.audit["markdown_sha256"] = __import__("casebook.assemble", fromlist=["x"]).text_hash(tampered.markdown)
    assert errors(verify_case(spec, RAW, candidate=tampered, options=opts))


def test_case_spec_overrides_judge_title():
    spec = spec_with(BLOCKS, editorial={"judge_title": "Justice"})
    out = assemble(spec, RAW, preset("neutral"))
    assert "[Justice Lourie's" in out.markdown
    assert out.audit["editorial"]["judge_title"] == "Justice"
    assert not errors(verify_case(spec, RAW, candidate=out, options=preset("neutral")))


def test_custom_deletion_notice_template():
    opts = resolve({"deletion_notice": "[Opinion of {title} {author}, {kind}, deleted.]"})
    spec = spec_with(BLOCKS)
    out = assemble(spec, RAW, opts)
    assert out.markdown.endswith("[Opinion of Judge Lourie, dissenting, deleted.]")
    assert not errors(verify_case(spec, RAW, candidate=out, options=opts))


def test_undetermined_court_falls_back_and_warns():
    spec = spec_with(BLOCKS, citation="217 N.Y. 382 (1916)")
    out = assemble(spec, RAW, preset("neutral"))
    assert "[Justice Lourie's" in out.markdown
    found = verify_case(spec, RAW, candidate=out, options=preset("neutral"))
    assert any(f.check == "judge-title" and f.severity == "warning" for f in found)
    # A fixed title, or no deletion notice, has nothing to warn about.
    found = verify_case(spec, RAW, candidate=assemble(spec, RAW, preset("wagner-patent")),
                        options=preset("wagner-patent"))
    assert not any(f.check == "judge-title" for f in found)


def test_block_quote_threshold_follows_the_options():
    words = " ".join(["word"] * 30)
    raw = f"The court said \u201c{words}.\u201d And so on.\n"
    spec = spec_with([{"type": "keep", "start": "The court", "end": "so on."}])
    low = dataclasses.replace(preset("neutral"), block_quote_min_words=20)
    out = assemble(spec, raw, low)
    assert any(f.check == "long-inline-quote" for f in verify_case(spec, raw, candidate=out, options=low))
    for opts in (preset("neutral"), preset("baker-torts")):   # 50, and null = off
        out = assemble(spec, raw, opts)
        assert not any(f.check == "long-inline-quote" for f in verify_case(spec, raw, candidate=out, options=opts))


def _unit_dir(tmp_path, editorial=None, case_editorial=None):
    import json
    spec = spec_with(BLOCKS, **({"editorial": case_editorial} if case_editorial else {}))
    (tmp_path / "case.spec.json").write_text(json.dumps(spec))
    (tmp_path / "case.md").write_text(RAW)
    unit = {"id": "u", "title": "U", "version": "v1",
            "components": [{"kind": "case", "path": "case.spec.json", "raw": "case.md",
                            "rights": "judicial-opinion"}]}
    if editorial:
        unit["editorial"] = editorial
    return unit


def _assemble_unit(tmp_path, unit, options=None):
    from casebook.build import assemble_components, verify_components
    findings = []
    read = lambda name, kind: (tmp_path / name).read_bytes()
    assembled = assemble_components(unit, tmp_path, read, findings, options)
    return assembled, verify_components(unit, assembled, tmp_path)


def test_unit_block_reaches_assembly_and_verification(tmp_path):
    unit = _unit_dir(tmp_path, editorial={"preset": "baker-torts"})
    assembled, found = _assemble_unit(tmp_path, unit)
    assert "\u2026" in assembled.markdown and "[Judge Lourie's" in assembled.markdown
    assert assembled.options.preset == "baker-torts"
    assert not errors(found)


def test_case_block_beats_the_unit_block(tmp_path):
    unit = _unit_dir(tmp_path, editorial={"preset": "baker-torts"},
                     case_editorial={"omission_mark": ". . .", "judge_title": "Justice"})
    assembled, found = _assemble_unit(tmp_path, unit)
    assert ". . ." in assembled.markdown and "[Justice Lourie's" in assembled.markdown
    assert not errors(found)
