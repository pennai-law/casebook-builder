"""Parse a citation string into the components CAP and CourtListener need."""

from __future__ import annotations

import re
from typing import NamedTuple


class UnknownReporter(ValueError):
    """Raised when a citation names a reporter we cannot map to a CAP slug."""


class Citation(NamedTuple):
    reporter: str
    volume: int
    page: int


# Longest patterns first: "F. Supp. 2d" must win over "F.".
_REPORTERS: list[tuple[str, str]] = [
    (r"F\.\s*Supp\.\s*3d", "f-supp-3d"),
    (r"F\.\s*Supp\.\s*2d", "f-supp-2d"),
    (r"F\.\s*Supp\.", "f-supp"),
    (r"U\.\s*S\.", "us"),
    (r"S\.\s*Ct\.", "s-ct"),
    (r"F\.\s*4th", "f4th"),
    (r"F\.\s*3d", "f3d"),
    (r"F\.\s*2d", "f2d"),
    (r"F\.", "f"),
]

# A nominative reporter in parentheses, e.g. "52 U.S. (11 How.) 248".
_NOMINATIVE = re.compile(r"\(\s*\d+\s+[A-Za-z.]+\s*\)")


def parse_citation(text: str) -> Citation:
    cleaned = text.strip()
    cleaned = re.sub(r"\(\s*\d{4}\s*\)\s*$", "", cleaned).strip()
    cleaned = _NOMINATIVE.sub(" ", cleaned)

    for pattern, slug in _REPORTERS:
        match = re.search(
            rf"(\d+)\s+{pattern}\s+(\d+)", cleaned, flags=re.IGNORECASE
        )
        if match:
            return Citation(slug, int(match.group(1)), int(match.group(2)))

    raise UnknownReporter(
        f"Cannot map citation {text!r} to a known reporter. "
        f"Supported: U.S., S. Ct., F., F.2d, F.3d, F.4th, F. Supp., "
        f"F. Supp. 2d, F. Supp. 3d."
    )
