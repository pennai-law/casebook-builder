"""Load and validate case extraction specs."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import jsonschema

SCHEMA_PATH = Path(__file__).parent / "schemas" / "case-spec.schema.json"


class SpecError(ValueError):
    """Raised when a spec fails schema validation."""


@lru_cache(maxsize=1)
def _schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text())


def _narrow_error(error: jsonschema.exceptions.ValidationError) -> jsonschema.exceptions.ValidationError:
    """Descend into a oneOf/anyOf failure to find the most specific sub-error.

    A block that matches no branch of the ``block`` union (see the schema's
    ``$defs.block``) produces one error per candidate branch, flattened
    together in ``error.context``. Each sub-error's ``schema_path`` starts
    with the index of the branch it came from, so grouping by that index and
    keeping the smallest group finds the branch the author most likely
    intended (the one closest to matching) -- and its errors name the actual
    field at fault instead of a wall of "wrong branch" noise.
    """
    while error.context:
        groups: dict = {}
        for sub in error.context:
            key = sub.schema_path[0] if sub.schema_path else None
            groups.setdefault(key, []).append(sub)
        candidates = min(groups.values(), key=len)
        error = max(candidates, key=lambda e: len(e.absolute_path))
    return error


def validate_spec(spec: dict) -> None:
    validator = jsonschema.Draft202012Validator(_schema())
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
