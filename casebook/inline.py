"""Emphasis pairing shared by the renderers and verify."""

from __future__ import annotations


def _is_emphasis_delimiter(text: str, pos: int, marker: str) -> bool:
    """Decide whether an occurrence of `marker` can plausibly be an
    emphasis delimiter, as opposed to a character that happens to be a
    literal asterisk.

    Excluded:
      - a single `*` immediately followed by a digit (star pagination:
        `*4`, `*12`) -- star pagination is always a single asterisk, so
        this does not apply to `**`, which routinely opens on a digit in
        bold citations (e.g. `**520 U.S. 17 (1997)**`)
      - a single `*` enclosed in brackets (`[*]`)
      - flanked by whitespace (or string start/end) on both sides, which
        markdown itself would not treat as an opening or closing delimiter
    """
    end = pos + len(marker)
    before = text[pos - 1] if pos > 0 else ""
    after = text[end] if end < len(text) else ""

    if len(marker) == 1:
        if after.isdigit():
            return False
        if before == "[" and after == "]":
            return False

    def _flanking_space(ch: str) -> bool:
        return ch == "" or ch.isspace()

    if _flanking_space(before) and _flanking_space(after):
        return False

    return True


def paired_emphasis_positions(text: str, marker: str) -> list[int]:
    """Positions of `marker` in `text` that `pair_emphasis` will actually
    consume as opening/closing delimiters -- i.e. after excluding
    non-delimiter occurrences (`_is_emphasis_delimiter`) and, if what's left
    is odd, dropping the trailing unpaired one. Empty when fewer than two
    delimiter occurrences remain, since `pair_emphasis` leaves a lone
    occurrence untouched.

    Shared with `verify.py`, which needs the same set to know which `*`
    characters actually vanish from the rendered page (everything else --
    star pagination, `[*]`, a genuinely stray unbalanced `*` -- stays
    literal, and verify's markdown-vs-PDF comparison has to expect that).
    """
    positions: list[int] = []
    start = 0
    while True:
        pos = text.find(marker, start)
        if pos < 0:
            break
        if _is_emphasis_delimiter(text, pos, marker):
            positions.append(pos)
        start = pos + len(marker)
    if len(positions) < 2:
        return []
    if len(positions) % 2:
        positions = positions[:-1]
    return positions


def pair_emphasis(text: str, marker: str, tag: str) -> str:
    positions = paired_emphasis_positions(text, marker)
    if not positions:
        return text
    replacements: dict[int, str] = {}
    for index, pos in enumerate(positions):
        replacements[pos] = f"<{tag}>" if index % 2 == 0 else f"</{tag}>"
    output: list[str] = []
    cursor = 0
    for pos in positions:
        output.append(text[cursor:pos])
        output.append(replacements[pos])
        cursor = pos + len(marker)
    output.append(text[cursor:])
    return "".join(output)
