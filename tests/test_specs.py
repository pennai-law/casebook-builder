import json
import pytest
from casebook.specs import validate_spec, SpecError

VALID = {
    "id": "graham",
    "case_name": "Graham v. John Deere Co.",
    "citation": "383 U.S. 1",
    "source": {"provider": "cap", "retrieved": "2026-08-14", "rights": "judicial-opinion"},
    "status": "draft",
    "blocks": [
        {"type": "heading", "level": 1, "text": "Graham v. John Deere Co."},
        {"type": "keep", "start": "Mr. Justice CLARK", "end": "delivered the opinion"},
        {"type": "omit", "start": "Messrs. ", "end": " for petitioners.",
         "notice": "none", "category": "counsel-block"},
        {"type": "omit", "start": "We begin", "end": "at length.", "notice": "ellipsis"},
        {"type": "insert", "class": "editorial", "text": "the patentee"},
        {"type": "footnote", "label": "3", "action": "drop"},
    ],
}


def test_valid_spec_passes():
    validate_spec(VALID)


def test_unknown_block_type_rejected():
    bad = json.loads(json.dumps(VALID))
    bad["blocks"].append({"type": "sprinkle", "text": "x"})
    with pytest.raises(SpecError) as exc:
        validate_spec(bad)
    assert "type" in str(exc.value)


def test_unknown_insertion_class_rejected():
    bad = json.loads(json.dumps(VALID))
    bad["blocks"].append({"type": "insert", "class": "freehand", "text": "x"})
    with pytest.raises(SpecError) as exc:
        validate_spec(bad)
    assert "class" in str(exc.value)


def test_omit_requires_notice():
    bad = json.loads(json.dumps(VALID))
    bad["blocks"].append({"type": "omit", "start": "a", "end": "b"})
    with pytest.raises(SpecError) as exc:
        validate_spec(bad)
    # Regression: the missing field must be diagnosed against the branch the
    # instance actually matches (`type: "omit"`), not misattributed to a
    # different branch (e.g. reported as "should have been type: keep").
    assert "notice" in str(exc.value)


def test_no_ellipsis_category_required_when_notice_is_none():
    bad = json.loads(json.dumps(VALID))
    bad["blocks"].append({"type": "omit", "start": "a", "end": "b", "notice": "none"})
    with pytest.raises(SpecError) as exc:
        validate_spec(bad)
    assert "category" in str(exc.value)


def test_renumber_without_new_label_is_rejected_by_the_schema():
    """A schema-valid spec must never reach assemble() and die on a bare
    KeyError -- `renumber` reads block["new_label"]."""
    spec = dict(VALID)
    spec["blocks"] = [{"type": "footnote", "label": "1", "action": "renumber"}]
    with pytest.raises(SpecError) as exc:
        validate_spec(spec)
    assert "new_label" in str(exc.value)


def test_renumber_with_new_label_validates():
    spec = dict(VALID)
    spec["blocks"] = [
        {"type": "footnote", "label": "1", "action": "renumber", "new_label": "2"}
    ]
    validate_spec(spec)


def test_source_without_rights_is_rejected():
    spec = dict(VALID)
    spec["source"] = {"provider": "cap", "retrieved": "2026-08-14"}
    with pytest.raises(SpecError) as exc:
        validate_spec(spec)
    assert "rights" in str(exc.value)


def test_licensed_rights_requires_a_note():
    spec = dict(VALID)
    spec["source"] = {
        "provider": "cap", "retrieved": "2026-08-14", "rights": "licensed",
    }
    with pytest.raises(SpecError) as exc:
        validate_spec(spec)
    assert "rights_note" in str(exc.value)
    spec["source"]["rights_note"] = "Reproduced by permission of the publisher."
    validate_spec(spec)


def test_schema_accepts_role():
    for role in ("claim", "subdivision", "disposition", "quote"):
        good = json.loads(json.dumps(VALID))
        good["blocks"][1]["role"] = role
        validate_spec(good)


def test_schema_rejects_unknown_role():
    bad = json.loads(json.dumps(VALID))
    bad["blocks"][1]["role"] = "holding"
    with pytest.raises(SpecError):
        validate_spec(bad)


def test_role_is_rejected_on_non_keep_blocks():
    bad = json.loads(json.dumps(VALID))
    bad["blocks"][3]["role"] = "claim"
    with pytest.raises(SpecError):
        validate_spec(bad)
