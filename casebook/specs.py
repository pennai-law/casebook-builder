"""Load and validate case extraction specs."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import jsonschema

from casebook.editorial import validator_for

SCHEMA_PATH = Path(__file__).parent / "schemas" / "case-spec.schema.json"


class SpecError(ValueError):
    """Raised when a spec fails schema validation."""


@lru_cache(maxsize=1)
def _schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text())


def _narrow_error(error: jsonschema.exceptions.ValidationError) -> jsonschema.exceptions.ValidationError:
    """Descend into a oneOf/anyOf failure to find the sub-error worth showing.

    A block that matches no branch of the ``block`` union (see the schema's
    ``$defs.block``) produces one error per candidate branch, flattened
    together in ``error.context``. Each sub-error's ``schema_path`` starts
    with the index of the branch it came from, so group by that index first.

    Branch selection is discriminant-aware: every branch schema pins its
    ``type`` keyword with ``const``, so the branch whose ``type`` const
    matches the instance is the one the author actually meant, regardless of
    how many other fields it's missing. A branch group with no ``type``-const
    error of its own is exactly that branch. When precisely one group
    qualifies, use it -- this guarantees a `type: "omit"` block is diagnosed
    against the `omit` schema, never reported as "should have been `keep`".

    If no branch's discriminant matches (an instance with an unrecognized
    `type`), or more than one does (which the schema shouldn't allow, since
    `const` values are unique per branch), fall back to the group with the
    fewest violations as a best-effort guess -- not a guarantee, since ties
    are broken by dict insertion order, i.e. `oneOf` branch order.
    """
    while error.context:
        groups: dict = {}
        for sub in error.context:
            key = sub.schema_path[0] if sub.schema_path else None
            groups.setdefault(key, []).append(sub)

        def _is_type_mismatch(sub: jsonschema.exceptions.ValidationError) -> bool:
            path = list(sub.absolute_path)
            return sub.validator == "const" and path[-1:] == ["type"]

        discriminant_matches = {
            key: errs for key, errs in groups.items()
            if not any(_is_type_mismatch(e) for e in errs)
        }
        candidate_groups = discriminant_matches if len(discriminant_matches) == 1 else groups

        candidates = min(candidate_groups.values(), key=len)
        # Best-effort tie-break among equally-small error sets: prefer the
        # deepest (most specific) path. Ties beyond this still resolve by
        # dict insertion order, i.e. oneOf branch order -- not a guarantee.
        error = max(candidates, key=lambda e: len(e.absolute_path))
    return error


def validate_spec(spec: dict) -> None:
    validator = validator_for(_schema())
    errors = sorted(validator.iter_errors(spec), key=lambda e: list(e.path))
    if not errors:
        return
    lines = []
    for err in errors:
        narrowed = _narrow_error(err)
        where = "/".join(str(p) for p in narrowed.absolute_path) or "(root)"
        lines.append(f"  at {where}: {narrowed.message}")
    raise SpecError("Spec failed validation:\n" + "\n".join(lines))


def load_spec(path: Path) -> dict:
    spec = json.loads(Path(path).read_text())
    validate_spec(spec)
    return spec
