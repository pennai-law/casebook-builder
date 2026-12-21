"""Editorial options (casebook/editorial.py): presets, the book > part >
case resolution order, and schema validation of every `editorial:` block."""
import dataclasses

import pytest

from casebook.editorial import (
    DEFAULT_PRESET, EditorialError, EditorialOptions, PRESETS, judge_title_for,
    preset, resolve, validate_editorial,
)


def test_three_presets_and_neutral_default():
    assert set(PRESETS) == {"neutral", "wagner-patent", "baker-torts"}
    assert DEFAULT_PRESET == "neutral"
    assert resolve() == preset("neutral")
    assert resolve({}, {}, {}) == preset("neutral")


def test_options_are_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        preset("neutral").omission_mark = "x"


def test_wagner_patent_is_todays_behaviour():
    w = preset("wagner-patent")
    assert w.omission_mark == ". . ."
    assert w.deletion_notice == "[{title} {author}'s {kind} opinion is omitted.]"
    assert w.judge_title == "Justice"
    assert w.block_quote_min_words == 50
    assert w.notes_banner == "Notes"
    assert w.string_cite_keep_first is False
    assert w.drop_citation_only_footnotes is False
    assert w.case_heading_style == "ruled-sans"
    assert w.case_heading_court_line is False
    assert w.trim == "7x10"


def test_baker_and_neutral_values():
    b, n = preset("baker-torts"), preset("neutral")
    assert b.omission_mark == "\u2026" and n.omission_mark == ". . ."
    assert b.judge_title == n.judge_title == "auto"
    assert b.block_quote_min_words is None and n.block_quote_min_words == 50
    assert b.notes_banner == "Notes and Questions" and n.notes_banner == "Notes"
    assert b.string_cite_keep_first and n.string_cite_keep_first
    assert b.drop_citation_only_footnotes and n.drop_citation_only_footnotes
    assert b.case_heading_style == "centered-bold" and b.case_heading_court_line
    assert n.case_heading_style == "ruled-sans"
    assert b.trim == "8x10" and n.trim == "7x10"


def test_case_overrides_part_overrides_book():
    book = {"preset": "wagner-patent", "omission_mark": "\u2026", "judge_title": "Judge"}
    part = {"judge_title": "auto", "citations": {"string_cite_keep_first": True}}
    case = {"judge_title": "Justice"}
    o = resolve(book, part, case)
    assert o.preset == "wagner-patent"
    assert o.omission_mark == "\u2026"           # from the book
    assert o.string_cite_keep_first is True        # from the part
    assert o.judge_title == "Justice"              # the case wins
    assert o.drop_citation_only_footnotes is False  # preset default


def test_most_specific_preset_wins_and_override_replaces_it():
    assert resolve({"preset": "wagner-patent"}, {"preset": "baker-torts"}).preset == "baker-torts"
    o = resolve({"preset": "baker-torts", "omission_mark": ". . ."}, preset_override="wagner-patent")
    assert o.preset == "wagner-patent"
    assert o.trim == "7x10"            # the override's preset defaults
    assert o.omission_mark == ". . ."  # explicit keys still apply


def test_nested_blocks_flatten():
    o = resolve({"notes": {"banner": "Notes and Comments"},
                 "case_heading": {"style": "centered-bold", "court_line": True},
                 "layout": {"trim": "8.5x11"}})
    assert (o.notes_banner, o.case_heading_style, o.case_heading_court_line, o.trim) == (
        "Notes and Comments", "centered-bold", True, "8.5x11")


@pytest.mark.parametrize("block", [
    {"bogus": 1},
    {"preset": "nope"},
    {"omission_mark": "* * *"},
    {"citations": {"strip": ["parallel"]}},
    {"layout": {"trim": "6x9", "font": "Georgia"}},
    {"judge_title": "Magistrate"},
    {"deletion_notice": "Justice {author}'s {kind} opinion is omitted."},   # not bracketed
    {"deletion_notice": "[{author} wrote something.]"},                     # no {kind}, no omitted
    {"deletion_notice": "[{title} {author}'s {kind} opinion is omitted {x}.]"},
])
def test_unknown_or_bad_keys_are_errors(block):
    with pytest.raises(EditorialError):
        validate_editorial(block, level="book")


@pytest.mark.parametrize("key", ["preset", "notes", "case_heading", "layout"])
def test_case_level_accepts_only_text_options(key):
    value = {"preset": "neutral", "notes": {"banner": "x"},
             "case_heading": {"style": "ruled-sans"}, "layout": {"trim": "7x10"}}[key]
    with pytest.raises(EditorialError):
        validate_editorial({key: value}, level="case")
    validate_editorial({key: value}, level="book")


def test_text_options_record_what_changes_the_text():
    t = preset("neutral").text_options()
    assert set(t) == {"omission_mark", "deletion_notice", "judge_title",
                      "string_cite_keep_first", "drop_citation_only_footnotes"}


def test_for_case_applies_the_spec_block():
    spec = {"id": "x", "citation": "1 F.3d 2 (Fed. Cir. 1993)",
            "editorial": {"judge_title": "Justice"}}
    assert preset("neutral").for_case(spec).judge_title == "Justice"
    assert preset("neutral").for_case({"id": "x", "citation": "c"}) == preset("neutral")


@pytest.mark.parametrize("citation, expected", [
    ("383 U.S. 1 (1966)", "Justice"),
    ("550 U.S. 398, 127 S. Ct. 1727 (2007)", "Justice"),
    ("78 U.S. (11 Wall.) 516 (1870)", "Justice"),
    ("141 S. Ct. 1970 (2021)", "Justice"),
    ("415 F.3d 1303 (Fed. Cir. 2005) (en banc)", "Judge"),
    ("1 Fed. (2d) 227 (2d Cir. 1924)", "Judge"),
    ("234 F. Supp. 2d 1 (D. Mass. 2002)", "Judge"),
    ("454 F.2d 1386 (C.C.P.A. 1972)", "Judge"),
    ("217 N.Y. 382 (1916)", None),
    ("2023 WL 1234567", None),
])
def test_judge_title_from_citation(citation, expected):
    assert judge_title_for({"citation": citation}) == expected


def test_resolved_judge_title_falls_back_to_justice():
    auto = preset("neutral")
    assert auto.judge_title_resolved({"citation": "415 F.3d 1303 (Fed. Cir. 2005)"}) == ("Judge", None)
    title, warning = auto.judge_title_resolved({"id": "macpherson", "citation": "217 N.Y. 382 (1916)"})
    assert title == "Justice" and "macpherson" in warning
    fixed = preset("wagner-patent")
    assert fixed.judge_title_resolved({"citation": "415 F.3d 1303 (Fed. Cir. 2005)"}) == ("Justice", None)


def test_deletion_notice_text():
    spec = {"citation": "415 F.3d 1303 (Fed. Cir. 2005)"}
    block = {"author": "Newman", "opinion_type": "dissent"}
    assert preset("wagner-patent").deletion_notice_text(spec, block) == \
        "[Justice Newman's dissenting opinion is omitted.]"
    assert preset("neutral").deletion_notice_text(spec, block) == \
        "[Judge Newman's dissenting opinion is omitted.]"


def test_typst_inputs_and_geometry():
    w, b = preset("wagner-patent"), preset("baker-torts")
    gw, gb = w.geometry(), b.geometry()
    assert (gw.width, gw.height, gw.inside, gw.outside, gw.top, gw.bottom) == (504, 720, 76, 70, 66, 66)
    assert (gb.width, gb.height) == (576, 720)
    assert gb.inside > gw.inside and gb.top == gw.top
    inputs = b.typst_inputs()
    assert inputs["cb-trim-width"] == "576" and inputs["cb-notes-banner"] == "Notes and Questions"
    assert inputs["cb-case-heading"] == "centered-bold" and inputs["cb-court-line"] == "true"


# --- the editorial block in each schema ------------------------------------

def _spec(**extra):
    return {"id": "x", "case_name": "A v. B", "citation": "1 U.S. 2 (1800)", "status": "draft",
            "source": {"provider": "courtlistener", "retrieved": "2026-01-01",
                       "rights": "judicial-opinion"},
            "blocks": [{"type": "keep", "start": "a", "end": "b"}], **extra}


def test_case_spec_accepts_case_level_block():
    from casebook.specs import SpecError, validate_spec
    validate_spec(_spec(editorial={"judge_title": "Judge",
                                   "citations": {"string_cite_keep_first": False}}))
    with pytest.raises(SpecError):
        validate_spec(_spec(editorial={"preset": "neutral"}))
    with pytest.raises(SpecError):
        validate_spec(_spec(editorial={"bogus": True}))


def test_unit_manifest_accepts_part_level_block(tmp_path):
    from casebook.build import UnitError, load_unit
    base = ("id: u\ntitle: U\nversion: v1\ncomponents:\n"
            "  - {kind: apparatus, path: a.md, rights: original-authored}\n")
    (tmp_path / "ok.yaml").write_text(base + "editorial:\n  preset: baker-torts\n  layout: {trim: 8x10}\n")
    assert load_unit(tmp_path / "ok.yaml")["editorial"]["preset"] == "baker-torts"
    (tmp_path / "bad.yaml").write_text(base + "editorial:\n  layout: {font: Georgia}\n")
    with pytest.raises(UnitError):
        load_unit(tmp_path / "bad.yaml")


def test_volume_manifest_accepts_book_level_block(tmp_path):
    from casebook.volume import VolumeError, load_volume
    base = ("id: v\ntitle: T\nvolume_label: L\nedition: E\nauthor: A\nauthor_title: AT\n"
            "institution: I\nversion: v1\nlicense: l.md\nsources_component_suffix: -s.md\n"
            "parts: [u.yaml]\n")
    (tmp_path / "ok.yaml").write_text(base + "editorial: {preset: wagner-patent}\n")
    assert load_volume(tmp_path / "ok.yaml")["editorial"] == {"preset": "wagner-patent"}
    (tmp_path / "bad.yaml").write_text(base + "editorial: {preset: house}\n")
    with pytest.raises(VolumeError):
        load_volume(tmp_path / "bad.yaml")


def test_judge_title_ignores_supreme_court_subsequent_history():
    from casebook.editorial import judge_title_for
    spec = {"citation": "40 F.3d 1223 (Fed. Cir. 1994), cert. denied, 516 U.S. 1070 (1996)"}
    assert judge_title_for(spec) == "Judge"


def _valid_volume(path, parts, preset):
    """A volume manifest that passes the volume schema (load_volume)."""
    import yaml
    from casebook.volume import load_volume
    path.write_text(yaml.safe_dump({
        "id": path.stem, "title": "T", "volume_label": "Volume I — L", "edition": "E",
        "author": "A", "author_title": "AT", "institution": "I", "version": "v1",
        "license": "l.md", "sources_component_suffix": "-s.md", "parts": parts,
        "editorial": {"preset": preset}}, allow_unicode=True))
    load_volume(path)          # the fixture itself must be valid
    return path


def test_unit_build_reads_the_volume_editorial_block(tmp_path):
    from casebook.build import _volume_editorial
    (tmp_path / "part01.yaml").write_text("id: part01\n")
    _valid_volume(tmp_path / "volume.yaml", ["part01.yaml"], "wagner-patent")
    assert _volume_editorial(tmp_path / "part01.yaml") == {"preset": "wagner-patent"}
    (tmp_path / "other.yaml").write_text("id: other\n")
    assert _volume_editorial(tmp_path / "other.yaml") is None


def test_unit_build_reads_an_object_form_parts_entry(tmp_path):
    from casebook.build import _volume_editorial
    (tmp_path / "part01.yaml").write_text("id: part01\n")
    _valid_volume(tmp_path / "volume.yaml", [{"unit": "part01.yaml", "opener": "from-title"}],
                  "baker-torts")
    assert _volume_editorial(tmp_path / "part01.yaml") == {"preset": "baker-torts"}


def test_unit_named_by_two_volumes_inherits_neither(tmp_path):
    from casebook.build import _parent_volumes, _volume_editorial
    (tmp_path / "part01.yaml").write_text("id: part01\n")
    _valid_volume(tmp_path / "a.yaml", ["part01.yaml"], "baker-torts")
    _valid_volume(tmp_path / "b.yaml", [{"unit": "part01.yaml"}], "wagner-patent")
    volumes, malformed = _parent_volumes(tmp_path / "part01.yaml")
    assert [p.name for p, _, _ in volumes] == ["a.yaml", "b.yaml"] and malformed == []
    assert _volume_editorial(tmp_path / "part01.yaml") is None


def test_malformed_sibling_naming_the_part_is_not_inherited(tmp_path):
    # Shaped like a volume (parts + editorial) but missing the required
    # volume metadata: it must neither restyle the part nor manufacture
    # ambiguity with the real volume.
    from casebook.build import _parent_volumes, _volume_editorial
    (tmp_path / "part01.yaml").write_text("id: part01\n")
    (tmp_path / "unrelated.yaml").write_text(
        "parts: [part01.yaml]\neditorial: {preset: baker-torts}\n")
    assert _volume_editorial(tmp_path / "part01.yaml") is None
    volumes, malformed = _parent_volumes(tmp_path / "part01.yaml")
    assert volumes == [] and [p.name for p, _ in malformed] == ["unrelated.yaml"]
    _valid_volume(tmp_path / "volume.yaml", ["part01.yaml"], "wagner-patent")
    assert _volume_editorial(tmp_path / "part01.yaml") == {"preset": "wagner-patent"}


def test_non_volume_siblings_are_skipped_silently(tmp_path):
    from casebook.build import _parent_volumes
    (tmp_path / "part01.yaml").write_text("id: part01\n")
    (tmp_path / "notes.yaml").write_text("just: a mapping\n")
    (tmp_path / "list.yaml").write_text("- a\n- b\n")
    (tmp_path / "broken.yaml").write_text("key: [unclosed\n")
    (tmp_path / "other-book.yaml").write_text("parts: [part02.yaml]\n")
    assert _parent_volumes(tmp_path / "part01.yaml") == ([], [])


def _one_case_unit(tmp_path):
    import json
    import yaml
    (tmp_path / "raw.txt").write_text(
        "Justice NELSON delivered the opinion of the court.\nThe suit concerned doorknobs.\n")
    (tmp_path / "spec.json").write_text(json.dumps({
        "id": "hotchkiss", "case_name": "Hotchkiss v. Greenwood", "citation": "52 U.S. 248",
        "source": {"provider": "cap", "retrieved": "2026-08-14", "rights": "judicial-opinion"},
        "status": "draft",
        "blocks": [{"type": "keep", "start": "Justice NELSON", "end": "doorknobs."}]}))
    unit = tmp_path / "part01.yaml"
    unit.write_text(yaml.safe_dump({
        "id": "part01", "title": "Part 1 — Origins", "version": "v1",
        "components": [{"kind": "case", "path": "spec.json", "raw": "raw.txt",
                        "rights": "judicial-opinion"}]}))
    return unit


@pytest.mark.requires_typst
def test_unit_build_records_the_inherited_volume_manifest(tmp_path):
    import hashlib
    import json
    from casebook.build import build_unit
    unit = _one_case_unit(tmp_path)
    volume = _valid_volume(tmp_path / "volume.yaml",
                           [{"unit": "part01.yaml", "opener": "from-title"}], "baker-torts")
    code, findings, pdf = build_unit(unit, tmp_path / "out", timing_log=tmp_path / "t.jsonl")
    assert code == 0, findings
    run = json.loads((pdf.parent / "run.json").read_text())
    assert run["editorial"]["preset"] == "baker-torts"
    entry = [i for i in run["inputs"] if i["kind"] == "volume-manifest"]
    assert entry == [{"path": "volume.yaml", "kind": "volume-manifest",
                      "sha256": hashlib.sha256(volume.read_bytes()).hexdigest()}]


@pytest.mark.requires_typst
def test_unit_build_warns_when_two_volumes_name_it(tmp_path):
    import json
    from casebook.build import build_unit
    unit = _one_case_unit(tmp_path)
    _valid_volume(tmp_path / "a.yaml", ["part01.yaml"], "baker-torts")
    _valid_volume(tmp_path / "b.yaml", ["part01.yaml"], "wagner-patent")
    code, findings, pdf = build_unit(unit, tmp_path / "out", timing_log=tmp_path / "t.jsonl")
    assert code == 0
    assert any(f.check == "volume-ambiguous" and f.severity == "warning" for f in findings)
    run = json.loads((pdf.parent / "run.json").read_text())
    assert run["editorial"]["preset"] == "neutral"
    assert not [i for i in run["inputs"] if i["kind"] == "volume-manifest"]


@pytest.mark.requires_typst
def test_unit_build_warns_on_a_malformed_volume_that_names_it(tmp_path):
    import json
    from casebook.build import build_unit
    unit = _one_case_unit(tmp_path)
    (tmp_path / "unrelated.yaml").write_text(
        "parts: [part01.yaml]\neditorial: {preset: baker-torts}\n")
    code, findings, pdf = build_unit(unit, tmp_path / "out", timing_log=tmp_path / "t.jsonl")
    assert code == 0
    assert any(f.check == "volume-invalid" and "unrelated.yaml" in f.message for f in findings)
    run = json.loads((pdf.parent / "run.json").read_text())
    assert run["editorial"]["preset"] == "neutral"
    assert run["editorial"]["trim"] == "7x10"
    assert not [i for i in run["inputs"] if i["kind"] == "volume-manifest"]
