"""Figure-line syntax shared by the ReportLab and Typst renderers."""

from __future__ import annotations

import re


class AltTextMissing(ValueError):
    """Raised when a figure has no alt text. Accessibility is not optional."""


# A figure line: ``![alt](src)``, optionally with a title that is printed as
# the caption, and an attribute block for the source credit and width:
#
#     ![alt text](../figures/x.png "Printed caption"){width=0.6 credit="U.S. Patent No. 1, Fig. 1"}
#
# Without a title the alt text is printed as the caption (the original
# behaviour, kept for existing apparatus). An empty title (``""``) prints no
# caption at all -- the form a case-spec figure insert without a caption
# assembles to, matching a commercial casebook's uncaptioned patent drawings.
IMAGE_RE = re.compile(
    r'^!\[(?P<alt>[^\]]*)\]'
    r'\((?P<src>[^)"]+?)(?:\s+"(?P<title>[^"]*)")?\s*\)'
    r'(?:\{(?P<attrs>[^}]*)\})?\s*$'
)
_IMAGE_ATTR_RE = re.compile(r'(\w+)=(?:"([^"]*)"|(\S+))')
IMAGE_ATTRS = ("width", "credit")


def parse_image_attrs(attrs: str | None) -> dict:
    """Parse a figure line's ``{key=value key="quoted value"}`` block.

    Only ``width`` (a fraction of the text width, 0 < w <= 1) and ``credit``
    are recognised. Anything else -- an unknown key, a malformed pair, a bad
    width -- raises ValueError rather than being silently ignored, so a typo
    cannot quietly drop a credit line.
    """
    result: dict = {}
    if not attrs or not attrs.strip():
        return result
    rest = _IMAGE_ATTR_RE.sub("", attrs).strip()
    if rest:
        raise ValueError(f"figure attributes {attrs!r}: cannot parse {rest!r}")
    for key, quoted, bare in _IMAGE_ATTR_RE.findall(attrs):
        value = quoted if quoted or bare == "" else bare
        if key not in IMAGE_ATTRS:
            raise ValueError(
                f"figure attributes {attrs!r}: unknown key {key!r} "
                f"(expected one of {', '.join(IMAGE_ATTRS)})"
            )
        if key == "width":
            try:
                width = float(value)
            except ValueError:
                raise ValueError(f"figure width {value!r} is not a number") from None
            if not 0 < width <= 1:
                raise ValueError(
                    f"figure width {value!r} must be a fraction of the text "
                    f"width, greater than 0 and at most 1"
                )
            result["width"] = width
        else:
            if not value.strip():
                raise ValueError(f"figure attributes {attrs!r}: empty {key}")
            result[key] = value
    return result


def figure_caption(image: re.Match) -> str:
    """The caption render.py prints under a figure: the title if the line
    has one (possibly empty, meaning no caption), else the alt text."""
    title = image.group("title")
    return image.group("alt").strip() if title is None else title.strip()
