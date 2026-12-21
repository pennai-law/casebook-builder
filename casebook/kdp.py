"""KDP paperback page-count limits (black ink), shared by the interior
preflight (casebook/preflight.py) and the cover build and check
(casebook/cover.py, casebook/cover_check.py).

From KDP's US paperback table, "Set Trim Size, Bleed, and Margins"
(https://kdp.amazon.com/en_US/help/topic/GVBQ3CMEQW3W2VL6/, read
2026-12-21): every trim starts at 24 pages; black ink on white paper tops
out at 828 pages (590 at 8.5 x 11), on cream at 776 (550 at 8.5 x 11).
KDP pads an odd count by one blank page, so callers check the padded count.
"""
from __future__ import annotations

PAGES_MIN = 24
DEFAULT_PAPER = "white"
PAPERS = ("white", "cream")
PAPERBACK_MAX_PAGES = {
    ("6x9", "white"): 828, ("6x9", "cream"): 776,
    ("7x10", "white"): 828, ("7x10", "cream"): 776,
    ("8x10", "white"): 828, ("8x10", "cream"): 776,
    ("8.5x11", "white"): 590, ("8.5x11", "cream"): 550,
}


def page_limits(trim: str, paper: str = DEFAULT_PAPER) -> tuple[int, int]:
    """(minimum, maximum) printable pages for a black-ink paperback."""
    try:
        return PAGES_MIN, PAPERBACK_MAX_PAGES[(trim, paper)]
    except KeyError:
        raise ValueError(f"no KDP paperback page limits for trim {trim!r} on {paper!r} paper") from None


def page_count_problem(pages: int, trim: str, paper: str = DEFAULT_PAPER) -> str | None:
    """None when KDP prints `pages` (after padding an odd count) at this trim
    and paper; otherwise the reason it does not."""
    low, high = page_limits(trim, paper)
    padded = pages + 1 if pages % 2 else pages
    if low <= padded <= high:
        return None
    shown = f"{pages} pages" + (f" ({padded} as KDP pads it)" if padded != pages else "")
    return (f"{shown} is outside KDP's paperback range for {trim} on {paper} paper "
            f"({low}-{high})")
