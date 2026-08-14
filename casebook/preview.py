"""Render a human-reviewable strikethrough preview from a spec.

The preview is always generated, never authored. It exists so a reviewer can
read an edit in context without creating a second artifact that could disagree
with the spec.
"""

from __future__ import annotations

from casebook.assemble import _apply_fixes, _find
from casebook.specs import validate_spec


def render_preview(spec: dict, raw: str) -> str:
    """Render `raw` with omitted spans struck through.

    Anchors are resolved against the fixed text -- the same text `assemble`
    resolves anchors against -- not the original `raw`, so the preview can
    never disagree with the assembled document about what a fix changed or
    where an anchor lands.
    """
    validate_spec(spec)
    working, _ = _apply_fixes(raw, spec.get("fixes", {}))
    spans: list[tuple[int, int]] = []
    cursor = 0
    for block in spec["blocks"]:
        if block["type"] not in ("keep", "omit"):
            continue
        start = _find(working, block["start"], cursor, f"{block['type']} start")
        end = _find(working, block["end"], start, f"{block['type']} end") + len(block["end"])
        if block["type"] == "omit":
            spans.append((start, end))
        cursor = end

    out: list[str] = []
    last = 0
    for start, end in sorted(spans):
        assert start >= last, (
            "omit spans out of order or overlapping -- unreachable under "
            "_find's forward-authoritative contract; a preview must never "
            "silently drop a struck span"
        )
        out.append(working[last:start])
        out.append("~~" + working[start:end] + "~~")
        last = end
    out.append(working[last:])
    return "".join(out)
