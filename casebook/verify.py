"""Mechanical checks. Spec section 8, items 1-6."""

from __future__ import annotations

import re
from typing import NamedTuple

from casebook.assemble import (
    DELETION_NOTICE,
    ELLIPSIS,
    _apply_fixes,
    _find,
    _renumber_footnotes,
    assemble,
)
from casebook.specs import SpecError, validate_spec

PLACEHOLDER_PATTERNS = (
    r"\bTODO\b", r"\bTBD\b", r"\bFIXME\b",
    r"\[missing\b", r"\bfill (?:this )?in\b", r"\bplaceholder\b",
)


class Finding(NamedTuple):
    check: str
    severity: str
    message: str


def _expected_markdown(spec: dict, raw: str) -> str:
    """Independently re-derive the markdown the spec entails from raw text.

    Mirrors assemble()'s block walk, but is a separate implementation so the
    provenance check does not trust assemble's own bookkeeping (its audit
    dict) -- only the spec and the raw text it was given. Anchor resolution
    reuses `_find` (a shared primitive); the rest of the walk -- cursor
    advance, ellipsis flushing, insert/heading formatting, footnote
    renumbering -- is re-derived here rather than delegated to assemble().
    """
    working, _ = _apply_fixes(raw, spec.get("fixes", {}))
    pieces: list[str] = []
    renamed_footnotes: dict[str, str] = {}
    cursor = 0
    pending_ellipsis = False

    def flush_ellipsis() -> None:
        nonlocal pending_ellipsis
        if pending_ellipsis:
            pieces.append(ELLIPSIS)
            pending_ellipsis = False

    for block in spec["blocks"]:
        kind = block["type"]

        if kind == "keep":
            start = _find(working, block["start"], cursor, "keep start")
            end = _find(working, block["end"], start, "keep end") + len(block["end"])
            flush_ellipsis()
            pieces.append(working[start:end])
            cursor = end

        elif kind == "omit":
            start = _find(working, block["start"], cursor, "omit start")
            end = _find(working, block["end"], start, "omit end") + len(block["end"])
            notice = block["notice"]
            if notice == "ellipsis":
                pending_ellipsis = True
            elif notice == "deletion-notice":
                flush_ellipsis()
                pieces.append(
                    DELETION_NOTICE.format(
                        author=block["author"],
                        kind="dissenting"
                        if block["opinion_type"] == "dissent"
                        else "concurring",
                    )
                )
            cursor = end

        elif kind == "insert":
            flush_ellipsis()
            cls, text = block["class"], block["text"]
            pieces.append(f"[{text}]" if cls == "editorial" else text)

        elif kind == "heading":
            flush_ellipsis()
            pieces.append("#" * block["level"] + " " + block["text"])

        elif kind == "footnote":
            if block["action"] == "renumber":
                renamed_footnotes[block["label"]] = block["new_label"]

    flush_ellipsis()
    markdown = "\n\n".join(p.strip() for p in pieces if p.strip())
    return _renumber_footnotes(markdown, renamed_footnotes)


def _first_mismatch(expected: str, actual: str) -> tuple[int, str, str] | None:
    """Return (segment index, expected segment, actual segment) of the first
    "\\n\\n"-delimited segment where expected and actual diverge, or None if
    they match. Segments beyond the shorter side compare against "" so a
    length mismatch is reported at the first extra/missing segment."""
    exp_segments = expected.split("\n\n")
    act_segments = actual.split("\n\n")
    for i in range(max(len(exp_segments), len(act_segments))):
        e = exp_segments[i] if i < len(exp_segments) else ""
        a = act_segments[i] if i < len(act_segments) else ""
        if e != a:
            return i, e, a
    return None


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

    # 2. Provenance: independently re-derive what the spec entails from the
    #    spec and raw text alone (never from assemble's audit), and compare
    #    that expectation against the actual assembled markdown.
    expected = _expected_markdown(spec, raw)
    mismatch = _first_mismatch(expected, result.markdown)
    if mismatch is not None:
        idx, expected_segment, actual_segment = mismatch
        findings.append(
            Finding(
                "provenance",
                "error",
                f"segment {idx} does not match the spec-derived expectation: "
                f"expected {expected_segment[:160]!r}, found {actual_segment[:160]!r}",
            )
        )

    # 6. Footnote reference integrity. Dropped labels are re-derived from
    #    the spec directly, not read from assemble's audit -- a buggy or
    #    corrupted assemble that under-reports a dropped label must not
    #    cause this check to miss a dangling reference.
    dropped = {
        b["label"] for b in spec["blocks"]
        if b.get("type") == "footnote" and b.get("action") == "drop"
    }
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
        path = component.get("path")
        if not path:
            findings.append(
                Finding("component-inventory", "error",
                        f"component entry missing 'path': {component!r}")
            )
            continue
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
