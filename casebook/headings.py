"""Case-caption and part-opener heading splits, shared by the verifier.

The Typst book (casebook/typst/convert.py) sets a case heading's name and
citation on separate lines and a part opener's number and title on
separate lines, so verify.py must expect the comma or dash between them to
vanish from the page.
"""
from __future__ import annotations

import re

# "Hotchkiss v. Greenwood, 52 U.S. (11 How.) 248 (1851)": the name, then a
# citation that starts with a volume number and a capitalised reporter and
# ends in a parenthetical carrying the year, optionally followed by further
# parentheticals ("(en banc)"). The name is matched lazily, so the split
# falls at the first ", <volume> <Reporter>".
CASE_HEADING_RE = re.compile(
    r"^(?P<name>.+?),\s+"
    r"(?P<cite>\d+\s+[A-Z].*?\(\s*[^()]*\d{4}\s*\)(?:\s*\([^()]*\))*)\s*$"
)

PART_HEADING_RE = re.compile(r"^Part\s+(?P<number>[\w.]+)\s*[\u2014\u2013-]+\s*(?P<title>.+)$")


def split_case_heading(text: str) -> tuple[str, str] | None:
    """(name, citation) for a case heading, or None if the heading carries
    no trailing citation."""
    match = CASE_HEADING_RE.match(text.strip())
    if not match:
        return None
    return match.group("name").strip(), match.group("cite").strip()


def split_part_heading(text: str) -> tuple[str, str] | None:
    """("4", "Nonobviousness") for "Part 4 — Nonobviousness", else None."""
    match = PART_HEADING_RE.match(text.strip())
    if not match:
        return None
    return match.group("number"), match.group("title").strip()
