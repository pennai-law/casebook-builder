"""Resolve footnote definitions to specific markdown reference occurrences.

Provider-style numeric markers are also used for claim labels and quoted
text. A case heading or a new judge attribution starts a new opinion scope;
only attached numeric markers and explicit Markdown references qualify. Source
assembly resolves retained references to their raw definition occurrences
before this layout planner runs. A definition with no qualifying reference
stays visible as body text, as in the former converter.
"""
from __future__ import annotations

import re
from typing import NamedTuple

JUDGE_LINE_RE = re.compile(
    r"^(?:\*\d+\s+)?(?:"
    r"(?:(?:MR|Mr)\.\s+)?(?:(?:CHIEF|Chief)\s+)?(?:JUSTICE|Justice)\s+[A-Z][A-Z\u2019'\-]+"
    r"|(?:[A-Z][A-Z\u2019'\-. ]*[A-Z]|[A-Z][a-z\u2019'\-]+(?: [A-Z][a-z\u2019'\-]+){0,2}),"
    r"\s+(?:(?:Chief|Circuit|District|Senior)\s+)*(?:Judge|Justice|J\.)(?=[.,:]|$)"
    r"|(?:[A-Z][a-z]+\s+)?Opinion\s.{0,60}?filed\s+by\s"
    r")"
)
OPINION_FN_DEF_RE = re.compile(r"^\[(\d+|\*)\]\s+(.*)$")
MD_FN_DEF_RE = re.compile(r"^\[\^([^\]]+)\]:\s*(.*)$")


class NoteBinding(NamedTuple):
    definition: int
    line: int
    offset: int
    label: str
    marker: str
    text: str
    continuation: tuple[int, ...]


def _continuation(lines: list[str], start: int, text: str) -> tuple[int, ...]:
    """An explicit claim fence introduced by a note's colon remains part
    of that note, as does its following standalone appendix locator."""
    if not text.rstrip().endswith(":"):
        return ()
    i = start + 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i == len(lines) or lines[i].strip() != "::: claim":
        return ()
    first = i
    i += 1
    while i < len(lines) and lines[i].strip() != ":::":
        i += 1
    if i == len(lines):
        raise ValueError(f"unterminated claim in note at line {start + 1}")
    end = i + 1
    i = end
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and re.fullmatch(r"(?:App\.|J\.A\.)\s+[\d,–-]+\.?", lines[i].strip()):
        end = i + 1
    return tuple(range(first, end))


def plan_bindings(markdown: str) -> list[NoteBinding]:
    lines = markdown.splitlines()
    definitions = {}
    scopes = []
    cases = []
    scope = 0
    case = 0
    claim = False
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith(("# ", "## ")):
            scope += 1
            case += 1
        elif JUDGE_LINE_RE.match(s) and not re.search(r"\b(?:dissents|concurs)\.$", s):
            scope += 1
        scopes.append(scope)
        cases.append(case)
        if s == "::: claim" or s.startswith(":::claim"):
            claim = True
        elif s == ":::":
            claim = False
        match = MD_FN_DEF_RE.match(s)
        if match:
            definitions[i] = (f"[^{match[1]}]", match[1].rsplit("-", 1)[-1], match[2])
        elif not claim and (match := OPINION_FN_DEF_RE.match(s)):
            definitions[i] = (f"[{match[1]}]", match[1], match[2])

    plan = []
    windows: dict[tuple[int, str], int] = {}
    for i, (marker, label, text) in definitions.items():
        key = cases[i], marker
        lower = windows.get(key, 0)
        windows[key] = i + 1
        candidates = []
        for j in range(lower, i):
            if cases[j] != cases[i] or j in definitions:
                continue
            for m in re.finditer(re.escape(marker), lines[j]):
                explicit = marker.startswith("[^")
                attached = m.start() > 0 and not lines[j][m.start() - 1].isspace()
                # A spaced bracketed number can identify a quantity or
                # claim element; only an attached marker or explicit
                # markdown reference is evidence of a note.
                if not (explicit or attached):
                    continue
                candidates.append((j, m.start()))
        if not candidates:
            continue
        # Some providers aggregate an opinion's notes after the final
        # separate opinion. Prefer the current opinion, but allow a unique
        # case-wide attached reference when no local one exists.
        hits = candidates
        local = [c for c in hits if scopes[c[0]] == scopes[i]]
        if local:
            hits = local
        elif len(hits) != 1:
            continue
        j, offset = hits[0]
        plan.append(NoteBinding(i, j, offset, label, marker, text,
                                _continuation(lines, i, text)))
    return plan


def footnote_bindings(markdown: str) -> list[tuple[int, int, str, str]]:
    """Compatibility view of the planner, in definition order."""
    return [(n.definition, n.line, n.label, n.marker) for n in plan_bindings(markdown)]
