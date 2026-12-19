"""The converter's footnote bindings, exposed for verify.

`convert._Converter._plan_footnotes` decides which definition line becomes
a footnote and which marker occurrence calls it. verify used to keep its
own copy of that rule, and the copy drifted (commit 7cdb65d changed the
converter only): a note defined before its marker was expected in the
footnote stream though the converter prints it as a body paragraph. This
module runs the converter's own planner and reads its result, so there is
one owner of the rule. It does not change convert.py.
"""
from __future__ import annotations

import re
from pathlib import Path

from casebook.typst.convert import _Converter

_SENTINEL_RE = re.compile("\x03(\\d+)\x03")


def footnote_bindings(markdown: str) -> list[tuple[int, int, str, str]]:
    """(definition line, marker line, label, marker) for every footnote the
    converter binds, in definition order. Line numbers index
    `markdown.splitlines()`. The bound marker is the first occurrence of
    `marker` on the marker line."""
    conv = _Converter(markdown, Path("."), None)
    # The planner appends one call per bound definition, scope by scope and
    # line by line, so the k-th call belongs to the k-th bound definition.
    def_lines = sorted(conv.footnote_lines)
    original = markdown.splitlines()
    calls: dict[int, int] = {}
    for line_no, line in enumerate(conv.lines):
        for m in _SENTINEL_RE.finditer(line):
            calls[int(m.group(1))] = line_no
    out = []
    for k, def_line in enumerate(def_lines):
        text = original[def_line].strip()
        md = re.match(r"^\[\^([^\]]+)\]:", text)
        if md:
            marker, label = f"[^{md.group(1)}]", md.group(1).rsplit("-", 1)[-1]
        else:
            label = re.match(r"^\[(\d+|\*)\]", text).group(1)
            marker = f"[{label}]"
        out.append((def_line, calls[k], label, marker))
    return out
