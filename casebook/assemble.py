"""Turn a spec plus raw opinion text into assembled markdown.

Pure: no I/O. Opinion text is verbatim by construction — this module only
copies slices of `raw`, and every non-source character comes from a declared
`insert` block or a fixed notice template.
"""

from __future__ import annotations

from typing import NamedTuple

from casebook.specs import validate_spec

ELLIPSIS = ". . ."
DELETION_NOTICE = "[Justice {author}'s {kind} opinion is omitted.]"


class AnchorError(ValueError):
    """Raised when an anchor or fix string is not found in the raw text."""


class AssembleResult(NamedTuple):
    markdown: str
    audit: dict


def _find(raw: str, needle: str, start_at: int, label: str) -> int:
    idx = raw.find(needle, start_at)
    if idx == -1:
        idx = raw.find(needle)
    if idx == -1:
        window = raw[start_at : start_at + 160].replace("\n", " ")
        raise AnchorError(
            f"{label} anchor {needle!r} not found in raw text. "
            f"Text near the current position: {window!r}"
        )
    return idx


def _apply_fixes(raw: str, fixes: dict[str, str]) -> str:
    for source, replacement in fixes.items():
        if source not in raw:
            raise AnchorError(
                f"fix source string {source!r} not present in raw text; "
                f"remove the fix or correct it"
            )
        raw = raw.replace(source, replacement)
    return raw


def assemble(spec: dict, raw: str) -> AssembleResult:
    validate_spec(spec)
    raw_chars = len(raw)
    working = _apply_fixes(raw, spec.get("fixes", {}))

    pieces: list[str] = []
    audit = {
        "raw_chars": raw_chars,
        "kept_chars": 0,
        "retention": 0.0,
        "inserts": [],
        "omissions": [],
        "problems": [],
    }
    dropped_footnotes: set[str] = set()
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
            text = working[start:end]
            pieces.append(text)
            audit["kept_chars"] += len(text)
            cursor = end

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
            rendered = f"[{text}]" if cls == "editorial" else text
            pieces.append(rendered)
            audit["inserts"].append({"class": cls, "text": text})

        elif kind == "heading":
            flush_ellipsis()
            pieces.append("#" * block["level"] + " " + block["text"])

        elif kind == "footnote":
            action = block["action"]
            if action == "drop":
                dropped_footnotes.add(block["label"])
            elif action == "renumber":
                renamed_footnotes[block["label"]] = block["new_label"]

    flush_ellipsis()
    markdown = "\n\n".join(p.strip() for p in pieces if p.strip())

    for label, new in renamed_footnotes.items():
        markdown = markdown.replace(f"[^{label}]", f"[^{new}]")

    audit["retention"] = (
        audit["kept_chars"] / raw_chars if raw_chars else 0.0
    )
    audit["dropped_footnotes"] = sorted(dropped_footnotes)
    return AssembleResult(markdown, audit)
