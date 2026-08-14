"""Render a human-reviewable strikethrough preview from a spec.

The preview is always generated, never authored. It exists so a reviewer can
read an edit in context without creating a second artifact that could disagree
with the spec.
"""

from __future__ import annotations

from casebook.assemble import _find
from casebook.specs import validate_spec


def render_preview(spec: dict, raw: str) -> str:
    validate_spec(spec)
    spans: list[tuple[int, int]] = []
    cursor = 0
    for block in spec["blocks"]:
        if block["type"] not in ("keep", "omit"):
            continue
        start = _find(raw, block["start"], cursor, f"{block['type']} start")
        end = _find(raw, block["end"], start, f"{block['type']} end") + len(block["end"])
        if block["type"] == "omit":
            spans.append((start, end))
        cursor = end

    out: list[str] = []
    last = 0
    for start, end in sorted(spans):
        if start < last:
            continue
        out.append(raw[last:start])
        out.append("~~" + raw[start:end] + "~~")
        last = end
    out.append(raw[last:])
    return "".join(out)
