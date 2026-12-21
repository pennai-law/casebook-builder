"""Render a human-reviewable strikethrough preview from a spec.

The preview is always generated, never authored. It exists so a reviewer can
read an edit in context without creating a second artifact that could disagree
with the spec.
"""

from __future__ import annotations

from casebook.assemble import (
    AnchorError,
    _apply_fixes,
    _find,
    assemble,
    source_spans,
    figure_markdown,
    outer_quotation_marks,
)
from casebook.specs import validate_spec

# CriticMarkup-style insertion marks. Struck source keeps the `~~` it has
# always used; anything the spec ADDS to the source is wrapped in `{++ ++}`
# so a reviewer can tell editorial text from opinion text at a glance. That
# distinction is the whole point of the artefact: the preview is the human
# review gate, and the content that most needs a human is precisely the
# content that is not verbatim.
INSERT_OPEN = "{++"
INSERT_CLOSE = "++}"


def _mark(text: str) -> str:
    return f"{INSERT_OPEN}{text}{INSERT_CLOSE}"


def render_preview(spec: dict, raw: str, options=None) -> str:
    """Render `raw` with omitted spans struck through and inserted content
    marked.

    Anchors are resolved against the fixed text -- the same text `assemble`
    resolves anchors against -- not the original `raw`, so the preview can
    never disagree with the assembled document about what a fix changed or
    where an anchor lands.

    `insert` and `heading` blocks carry no anchors; like `assemble`, this
    places them at the cursor, i.e. immediately after the preceding
    anchored block. Silently dropping them, as this used to, hid from the
    review artefact exactly the content that is NOT verbatim -- the content
    a human reviewer is there to judge.

    `options` are the book's resolved editorial options (as for
    `assemble`); None means the neutral defaults.
    """
    validate_spec(spec)
    working, _ = _apply_fixes(raw, spec.get("fixes", {}))
    result = assemble(spec, raw, options)
    spans: list[tuple[int, int]] = []
    additions: list[tuple[int, str]] = []
    fences: list[tuple[int, str]] = []
    figures: list[dict] = []
    cursor = 0
    for block in spec["blocks"]:
        kind = block["type"]
        if kind in ("keep", "omit"):
            start = _find(working, block["start"], cursor, f"{kind} start")
            end = _find(working, block["end"], start, f"{kind} end") + len(block["end"])
            if kind == "omit":
                spans.append((start, end))
            elif block.get("role"):
                # Fence markers are inserted source-side, so they take the
                # insertion mark; the line breaks around them stay plain.
                fences.append((start, _mark(f"::: {block['role']}") + "\n"))
                fences.append((end, "\n" + _mark(":::")))
                if block["role"] in ("quote", "claim"):
                    # Rule 27 (and claims, as casebooks print them): the
                    # outermost quotation marks come off.
                    marks = outer_quotation_marks(working[start:end])
                    if marks:
                        spans.append((start + marks[0], start + marks[0] + 1))
                        spans.append((start + marks[1], start + marks[1] + 1))
            cursor = end
        elif kind == "insert" and block["class"] == "figure":
            figures.append(block)
        elif kind == "insert":
            text = block["text"]
            additions.append(
                (cursor, f"[{text}]" if block["class"] == "editorial" else text)
            )
        elif kind == "heading":
            additions.append((cursor, "#" * block["level"] + " " + block["text"]))

    # Show uncovered source text too. A preview must never make skipped
    # text appear to be retained. Whitespace itself remains unchanged.
    for span in source_spans(spec, working):
        if span["kind"] == "gap" and working[span["start"]:span["end"]].strip():
            spans.append((span["start"], span["end"]))
    for note in result.audit.get("footnote_plan", []):
        if note["remove"]:
            spans.append((note["start"], note["end"]))

    # A figure is anchored, not positional. The preview marks it right after
    # its anchor -- the first occurrence outside every struck span, i.e. in
    # kept text -- rather than at the following paragraph break, which in
    # the raw text may fall inside an omission. `assemble` enforces the
    # anchor's uniqueness; the preview only has to show where it lands.
    for block in figures:
        anchor = block["after"]
        pos = working.find(anchor)
        while pos != -1 and any(s <= pos < e for s, e in spans):
            pos = working.find(anchor, pos + 1)
        if pos == -1:
            raise AnchorError(
                f"figure {block['src']!r}: anchor {anchor!r} not found in kept text"
            )
        additions.append((pos + len(anchor), "\n\n" + figure_markdown(block) + "\n\n"))

    out: list[str] = []
    last = 0
    # Struck spans and additions are interleaved by position. An addition
    # sorts before a span STARTING at the same offset: an insert recorded at
    # the cursor belongs before whatever the next block strikes there.
    events: list[tuple[int, int, object]] = [
        *((pos, 0, ("add", text)) for pos, text in additions),
        *((pos, 0, ("raw", text)) for pos, text in fences),
        *((start, 1, ("strike", end)) for start, end in spans),
    ]
    for pos, _rank, payload in sorted(events, key=lambda e: (e[0], e[1])):
        assert pos >= last, (
            "omit spans out of order or overlapping -- unreachable under "
            "_find's forward-authoritative contract; a preview must never "
            "silently drop a struck span"
        )
        out.append(working[last:pos])
        if payload[0] == "strike":
            end = payload[1]
            out.append("~~" + working[pos:end] + "~~")
            last = end
        elif payload[0] == "raw":
            out.append(payload[1])
            last = pos
        else:
            out.append(_mark(payload[1]))
            last = pos
    out.append(working[last:])
    # The raw preview already shows structural selection and exact note
    # references. Changes on assembled text have stage-local offsets; list
    # them separately rather than misrepresenting fixed-source offsets.
    review = []
    for fix in result.audit.get("fixes", []):
        review.append(f'- Declared correction at {fix["offsets"]}: '
                      f'~~{fix["source"]}~~' + _mark(fix["replacement"]))
    for batch in result.audit.get("edit_batches", []):
        if batch["stage"] == "italic":
            continue
        for edit in batch["edits"]:
            before, after = edit.get("before", ""), edit.get("after", "")
            review.append(f'- {batch["stage"]} {edit["start"]}:{edit["end"]}: '
                          + repr(before) + " ~~" + repr(edit["old"]) + "~~ "
                          + (_mark(repr(edit["new"])) if edit["new"] else "")
                          + repr(after))
    for entry in result.audit.get("italicized", []):
        review.append(f'- Emphasis ({entry["kind"]}): ' + _mark("*" + entry["text"] + "*"))
    preview = "".join(out)
    if review:
        preview += "\n\n---\n\n## Automatic edits and declared corrections (review only)\n\n" + "\n".join(review) + "\n"
    return preview
