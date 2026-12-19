"""Turn a spec plus raw opinion text into assembled markdown.

Pure: no I/O. Opinion text is verbatim by construction — this module only
copies slices of `raw`, and every non-source character comes from a declared
`insert` block or a fixed notice template.
"""

from __future__ import annotations

import re
from typing import NamedTuple

from casebook.specs import validate_spec

ELLIPSIS = ". . ."
DELETION_NOTICE = "[Justice {author}'s {kind} opinion is omitted.]"

_FOOTNOTE_REF_RE = re.compile(r"\[\^([^\]\s]+)\]")

# A blank line in the raw text -- two or more newlines with only horizontal
# whitespace between them. Whether an omission's raw span contains one of
# these is what decides paragraph-standalone vs. inline splicing for the
# ellipsis (or silent gap) that replaces it.
_PARAGRAPH_BREAK_RE = re.compile(r"\n[ \t]*\n")


def _crosses_paragraph(span: str) -> bool:
    """True if `span` (a raw-text slice) contains a paragraph break.

    DEPENDS ON THE PARAGRAPH INVARIANT established in `fetch._clean` and its
    two helpers: a raw file separates paragraphs with a blank line, and no
    paragraph carries an internal newline. Feed this function raw text that
    breaks the invariant -- CAP's native one-newline-per-paragraph form, for
    instance -- and it answers "intra-paragraph" for every omission, silently
    splicing genuine cross-paragraph deletions into run-on text. It has no
    way to detect that; the guarantee has to come from the fetch boundary.
    Any new provider must establish the same invariant there.
    """
    return bool(_PARAGRAPH_BREAK_RE.search(span))


def _join_pieces(pieces: list[str], joins: list[str]) -> str:
    """Join `pieces` (stripping each) using `joins[i]` ("para" or "inline")
    as the join before `pieces[i + 1]`. Empty pieces are dropped, matching
    the previous unconditional-join behaviour. "para" joins with a blank
    line; "inline" joins with a single space, so an intra-paragraph
    omission's neighbors (and its ellipsis, if any) read as one sentence
    rather than fracturing into separate paragraphs.
    """
    out = ""
    for i, piece in enumerate(pieces):
        text = piece.strip()
        if not text:
            continue
        if not out:
            out = text
            continue
        join = joins[i - 1] if i - 1 < len(joins) else "para"
        out += ("\n\n" if join == "para" else " ") + text
    return out


def figure_markdown(block: dict) -> str:
    """The one-line markdown a `figure` insert assembles to, in the form
    render.py's IMAGE_RE reads: alt in the brackets, the printed caption as
    the title (an empty title prints no caption), credit and width in a
    trailing attribute block. The schema forbids the characters that would
    break this syntax (`]` in alt, `"` in caption and credit, `}` in credit),
    so no escaping is needed."""
    line = f'![{block["alt"]}]({block["src"]} "{block.get("caption", "")}")'
    attrs = []
    if "width" in block:
        attrs.append(f'width={block["width"]:g}')
    if "credit" in block:
        attrs.append(f'credit="{block["credit"]}"')
    if attrs:
        line += "{" + " ".join(attrs) + "}"
    return line


class AnchorError(ValueError):
    """Raised when an anchor or fix string is not found in the raw text."""


class AssembleResult(NamedTuple):
    markdown: str
    audit: dict


def _find(raw: str, needle: str, start_at: int, label: str) -> int:
    """Forward-authoritative anchor search.

    The forward search from ``start_at`` is the only search that may ever be
    used to extract text -- a block can never jump backward and re-emit text
    already copied. A global search is run only when the forward search
    fails, and only to build a more helpful error message.
    """
    idx = raw.find(needle, start_at)
    if idx != -1:
        return idx

    window = raw[start_at : start_at + 160].replace("\n", " ")
    global_idx = raw.find(needle)
    if global_idx == -1:
        raise AnchorError(
            f"{label} anchor {needle!r} not found in raw text. "
            f"Text near the current position: {window!r}"
        )
    raise AnchorError(
        f"{label} anchor {needle!r} found only earlier in the document "
        f"(at offset {global_idx}, expected at or after offset {start_at}); "
        f"spec blocks must be in document order. "
        f"Text near the current position: {window!r}"
    )


def _apply_fixes(raw: str, fixes: dict) -> tuple[str, list[dict]]:
    """Apply declared repairs to the raw text before extraction.

    A fix value is either a string -- which must match exactly once -- or
    {"to": ..., "count": N}, which must match exactly N times.

    The exactly-once default exists so a repair cannot silently reach
    further than its author looked. Systematic OCR damage defeats it: Ariad
    arrives with 68 occurrences of "NF-eB" where the reporter prints
    "NF-kappa-B", and no amount of lengthening makes one anchor cover them.
    The alternative was 68 near-identical entries, which buries a real fix
    in noise.

    Declaring the count keeps the same safety property at a different
    arity: state how many you found, and a raw text that disagrees fails
    loudly rather than being quietly over- or under-repaired.
    """
    applied: list[dict] = []
    for source, value in fixes.items():
        if isinstance(value, dict):
            replacement, expected = value["to"], value["count"]
        else:
            replacement, expected = value, 1
        count = raw.count(source)
        if count == 0:
            raise AnchorError(
                f"fix source string {source!r} not present in raw text; "
                f"remove the fix or correct it"
            )
        if count != expected:
            detail = (
                "fixes must match exactly one occurrence -- lengthen the "
                "anchor to make it unique, or declare a count"
                if expected == 1
                else f"the fix declares count {expected}"
            )
            raise AnchorError(
                f"fix source string {source!r} occurs {count} times in raw "
                f"text; {detail}"
            )
        raw = raw.replace(source, replacement)
        applied.append({"source": source, "replacement": replacement, "count": count})
    return raw, applied


def _renumber_footnotes(markdown: str, renamed: dict[str, str]) -> str:
    """Rename footnote references in one pass over the original markers.

    Every match is decided from the label present in the *original* text --
    never from another match's replacement -- so a chained or cyclic mapping
    (e.g. {"1": "2", "2": "3", "3": "1"}) can never cascade one rename into
    the next.
    """

    def _sub(match: re.Match) -> str:
        label = match.group(1)
        new = renamed.get(label)
        return f"[^{new}]" if new else match.group(0)

    return _FOOTNOTE_REF_RE.sub(_sub, markdown)


def _place_figures(markdown: str, kept: list[str], figures: list[dict]) -> str:
    """Splice each figure line in after the paragraph whose kept text
    contains the figure's `after` anchor.

    The anchor must occur exactly once across the kept opinion text, and
    exactly once in the assembled markdown as a whole -- so it can neither
    be ambiguous nor land in an editorial insert or heading. The figure
    goes at the first paragraph break at or after the anchor's end (or the
    end of the case), never mid-paragraph: a block image inside a sentence
    would split the sentence. Figures sharing a paragraph appear in spec
    order.
    """
    placements: list[tuple[int, int, str]] = []
    for order, block in enumerate(figures):
        anchor = block["after"]
        in_kept = sum(text.count(anchor) for text in kept)
        if in_kept != 1:
            raise AnchorError(
                f"figure {block['src']!r}: anchor {anchor!r} occurs {in_kept} "
                f"times in the kept opinion text; it must occur exactly once"
                + (" -- lengthen it" if in_kept else "")
            )
        in_all = markdown.count(anchor)
        if in_all != 1:
            raise AnchorError(
                f"figure {block['src']!r}: anchor {anchor!r} occurs once in "
                f"kept text but {in_all} times in the assembled case (it also "
                f"appears in an insert or heading); lengthen it"
            )
        end = markdown.index(anchor) + len(anchor)
        brk = markdown.find("\n\n", end)
        placements.append((len(markdown) if brk == -1 else brk, order, figure_markdown(block)))

    out: list[str] = []
    last = 0
    for pos, _order, line in sorted(placements):
        out.append(markdown[last:pos])
        out.append("\n\n" + line)
        last = pos
    out.append(markdown[last:])
    return "".join(out)


def assemble(spec: dict, raw: str) -> AssembleResult:
    validate_spec(spec)
    raw_chars = len(raw)
    working, fixes_applied = _apply_fixes(raw, spec.get("fixes", {}))

    pieces: list[str] = []
    joins: list[str] = []  # joins[i] is the join before pieces[i + 1]: "para" or "inline"
    audit = {
        "raw_chars": raw_chars,
        "kept_chars": 0,
        "retention": 0.0,
        "inserts": [],
        "omissions": [],
        "problems": [],
        "fixes": fixes_applied,
    }
    dropped_footnotes: set[str] = set()
    kept: list[str] = []  # keep-block texts, for figure anchor resolution
    figures: list[dict] = []
    renamed_footnotes: dict[str, str] = {}
    cursor = 0
    pending_ellipsis = False
    # `last_real_end` is the raw offset right after the last *real* piece
    # (keep, insert, heading, deletion-notice) was emitted. `gap_open` is
    # True once at least one omit block has intervened since then. The join
    # before the next real piece -- and before the ellipsis that may precede
    # it -- is decided lazily, from working[last_real_end:point]: this is
    # the true omitted span (declared omit ranges plus any connective
    # whitespace between blocks), so a whole dropped paragraph is caught
    # even though no single omit block's own start/end pair spans the blank
    # lines on both sides of it.
    last_real_end = 0
    gap_open = False

    def _join_for(point: int) -> str:
        if not gap_open:
            return "para"
        return "para" if _crosses_paragraph(working[last_real_end:point]) else "inline"

    def _append(text: str, join: str) -> None:
        if pieces:
            joins.append(join)
        pieces.append(text)

    def flush_ellipsis(join: str) -> None:
        nonlocal pending_ellipsis
        if pending_ellipsis:
            _append(ELLIPSIS, join)
            pending_ellipsis = False

    for block in spec["blocks"]:
        kind = block["type"]

        if kind == "keep":
            start = _find(working, block["start"], cursor, "keep start")
            end = _find(working, block["end"], start, "keep end") + len(block["end"])
            join = _join_for(start)
            flush_ellipsis(join)
            text = working[start:end]
            _append(text, join)
            kept.append(text)
            audit["kept_chars"] += len(text)
            cursor = end
            last_real_end = end
            gap_open = False

        elif kind == "omit":
            start = _find(working, block["start"], cursor, "omit start")
            end = _find(working, block["end"], start, "omit end") + len(block["end"])
            notice = block["notice"]
            audit["omissions"].append(
                {
                    "notice": notice,
                    "category": block.get("category"),
                    "chars": end - start,
                }
            )
            gap_open = True
            if notice == "ellipsis":
                pending_ellipsis = True
            elif notice == "deletion-notice":
                flush_ellipsis(_join_for(start))
                _append(
                    DELETION_NOTICE.format(
                        author=block["author"],
                        kind="dissenting"
                        if block["opinion_type"] == "dissent"
                        else "concurring",
                    ),
                    "para",
                )
                last_real_end = end
                gap_open = False
            cursor = end

        elif kind == "insert" and block["class"] == "figure":
            # Anchored, not positional: placed after the walk, once the
            # kept text it anchors to exists. It does not touch the cursor
            # or the gap bookkeeping.
            figures.append(block)
            audit["inserts"].append(
                {
                    "class": "figure",
                    "text": block.get("caption", ""),
                    "src": block["src"],
                    "after": block["after"],
                }
            )

        elif kind == "insert":
            join = _join_for(cursor)
            flush_ellipsis(join)
            cls, text = block["class"], block["text"]
            rendered = f"[{text}]" if cls == "editorial" else text
            _append(rendered, join)
            audit["inserts"].append({"class": cls, "text": text})
            last_real_end = cursor
            gap_open = False

        elif kind == "heading":
            flush_ellipsis(_join_for(cursor))
            _append("#" * block["level"] + " " + block["text"], "para")
            last_real_end = cursor
            gap_open = False

        elif kind == "footnote":
            action = block["action"]
            if action == "drop":
                dropped_footnotes.add(block["label"])
            elif action == "renumber":
                renamed_footnotes[block["label"]] = block["new_label"]

    flush_ellipsis(_join_for(cursor))
    markdown = _join_pieces(pieces, joins)
    # Figures are placed before footnote renumbering so their anchors are
    # matched against the text as it stands in the raw source.
    markdown = _place_figures(markdown, kept, figures)
    markdown = _renumber_footnotes(markdown, renamed_footnotes)

    audit["retention"] = (
        audit["kept_chars"] / raw_chars if raw_chars else 0.0
    )
    audit["dropped_footnotes"] = sorted(dropped_footnotes)
    return AssembleResult(markdown, audit)
