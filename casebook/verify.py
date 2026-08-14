"""Mechanical checks. Spec section 8, items 1-6."""

from __future__ import annotations

import re
from typing import NamedTuple

from casebook.assemble import assemble
from casebook.specs import SpecError, validate_spec

PLACEHOLDER_PATTERNS = (
    r"\bTODO\b", r"\bTBD\b", r"\bFIXME\b",
    r"\[missing\b", r"\bfill (?:this )?in\b", r"\bplaceholder\b",
)

DELETION_NOTICE_RE = re.compile(r"\[Justice .+? opinion is omitted\.\]")


class Finding(NamedTuple):
    check: str
    severity: str
    message: str


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def verify_case(spec: dict, raw: str) -> list[Finding]:
    findings: list[Finding] = []

    # 1. Schema validation.
    try:
        validate_spec(spec)
    except SpecError as exc:
        return [Finding("schema", "error", str(exc))]

    result = assemble(spec, raw)

    # 3. Anchor uniqueness.
    for block in spec["blocks"]:
        anchor = block.get("start")
        if anchor and raw.count(anchor) > 1:
            findings.append(
                Finding(
                    "anchor-uniqueness",
                    "warning",
                    f"start anchor {anchor!r} occurs {raw.count(anchor)} times; "
                    f"extraction takes the first occurrence",
                )
            )

    # 2. Provenance: every run of output text is source text, a declared
    #    insert, an ellipsis, or a deletion notice.
    allowed = _normalise(raw)
    body = result.markdown
    body = DELETION_NOTICE_RE.sub(" ", body)
    body = body.replace(". . .", " ")
    for ins in result.audit["inserts"]:
        body = body.replace(f"[{ins['text']}]", " ").replace(ins["text"], " ")
    for block in spec["blocks"]:
        if block["type"] == "heading":
            body = body.replace("#" * block["level"] + " " + block["text"], " ")
    for chunk in (c for c in re.split(r"\n\n+", body) if c.strip()):
        if _normalise(chunk) not in allowed:
            findings.append(
                Finding(
                    "provenance",
                    "error",
                    f"output text not found in raw source and not a declared "
                    f"insert: {_normalise(chunk)[:120]!r}",
                )
            )

    # 6. Footnote reference integrity.
    dropped = set(result.audit.get("dropped_footnotes", []))
    referenced = set(re.findall(r"\[\^([^\]]+)\]", result.markdown))
    for label in sorted(dropped & referenced):
        findings.append(
            Finding(
                "footnote-integrity",
                "error",
                f"footnote [^{label}] was dropped but kept text still "
                f"references it",
            )
        )

    return findings


def verify_unit(unit: dict, components: dict[str, str]) -> list[Finding]:
    findings: list[Finding] = []

    # 4. Component inventory.
    for component in unit.get("components", []):
        path = component["path"]
        if path not in components:
            findings.append(
                Finding("component-inventory", "error",
                        f"component {path!r} listed in the unit but absent")
            )
        elif not components[path].strip():
            findings.append(
                Finding("component-inventory", "error",
                        f"component {path!r} is empty")
            )

    # 5. Placeholder gate.
    for path, text in components.items():
        for pattern in PLACEHOLDER_PATTERNS:
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if match:
                findings.append(
                    Finding("placeholder", "error",
                            f"component {path!r} contains placeholder text "
                            f"{match.group(0)!r}")
                )
                break

    return findings
