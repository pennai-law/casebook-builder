import json
import pytest
from casebook.specs import validate_spec, SpecError

VALID = {
    "id": "graham",
    "case_name": "Graham v. John Deere Co.",
    "citation": "383 U.S. 1",
    "source": {"provider": "cap", "retrieved": "2026-08-14"},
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
