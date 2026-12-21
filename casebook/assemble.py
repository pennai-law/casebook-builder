"""Turn a spec plus raw opinion text into assembled markdown.

Pure: no I/O. The block walk only copies slices of `raw`; every non-source
character comes from a declared `insert` block or a fixed notice template.
After the walk, logged passes remove star pages, cut footnote markers,
opted-in citations and lifted quotation marks, and add italics. Each
removal is recorded in the audit, and verify's raw trace
(`_lint_unlogged_changes`) checks the output against the raw kept text
using source intervals and exact transformation ledgers.
"""

from __future__ import annotations

import re
import hashlib
import json
from collections import defaultdict
from typing import NamedTuple

from casebook.editorial import EditorialOptions, resolve
from casebook.italics import italicize_citations
from casebook.specs import validate_spec

class RemovalLog(list):
    """Public audit entries plus exact sequential edit batches for replay."""

    def __init__(self):
        super().__init__()
        self.batches: list[dict] = []

    def begin(self, stage: str) -> None:
        self.batches.append({"stage": stage, "edits": []})

    def edit(self, text: str, start: int, end: int, replacement: str = "") -> None:
        self.batches[-1]["edits"].append({"start": start, "end": end,
                                           "old": text[start:end], "new": replacement,
                                           "before": text[max(0, start - 120):start],
                                           "after": text[end:end + 120]})


# The omission mark, the deletion notice and the judge title in it are
# editorial options (casebook/editorial.py): assemble() and verify read the
# same resolved EditorialOptions.

# A structural-role fence line: the opening `::: claim` / `::: subdivision` /
# `::: disposition` / `::: quote` or the closing `:::`, each on a line of its
# own. Task 4's converter and verify_pdf's `_sentences` use this to strip or
# read fences.
ROLE_FENCE_RE = re.compile(
    r"^:::(?: (?:claim|subdivision|disposition|quote))?[ \t]*$", re.MULTILINE
)

_FOOTNOTE_TAIL_RE = re.compile(r"(?:\[\^[^\]\s]+\])+\Z")


def quote_word_count(text: str) -> int:
    """Words in a quotation: whitespace-separated tokens that carry a
    letter or digit, so a bare ellipsis dot or dash is not a word."""
    return sum(1 for token in text.split() if any(c.isalnum() for c in token))


def outer_quotation_marks(text: str, strict: bool = True) -> tuple[int, int] | None:
    """Offsets (open, close) in `text` of one quotation's outermost marks,
    or None. The marks must be the first and last visible characters, apart
    from footnote references after the closing mark, and must pair with
    each other: curly marks by nesting depth (a mark between them closes
    nothing early), straight marks by there being exactly two. `strict=False`
    relaxes the straight-mark rule to "starts and ends with a straight mark",
    which the lint uses to notice a wrapper assembly declined to strip."""
    lead = len(text) - len(text.lstrip())
    body = text.strip()
    tail = _FOOTNOTE_TAIL_RE.search(body)
    core = body[: tail.start()] if tail else body
    if len(core) < 2:
        return None
    first, last = core[0], core[-1]
    if first == "\u201c" and last == "\u201d":
        depth = 0
        for i, ch in enumerate(core):
            if ch == "\u201c":
                depth += 1
            elif ch == "\u201d":
                depth -= 1
                if depth == 0 and i != len(core) - 1:
                    return None
        if depth != 0:
            return None
    elif first == '"' and last == '"':
        if strict and core.count('"') != 2:
            return None
    else:
        return None
    return lead, lead + len(core) - 1


def lift_quotation(text: str) -> tuple[str, bool]:
    """Remove the outermost pair of quotation marks from a span lifted out
    as a block quote. Returns (text, whether a pair was removed)."""
    found = outer_quotation_marks(text)
    if found is None:
        return text, False
    open_at, close_at = found
    return text[:open_at] + text[open_at + 1 : close_at] + text[close_at + 1 :], True


def wrap_role(text: str, role: str) -> str:
    """Fence a kept span for the typesetter: opening and closing fence on
    their own lines, the span between them with surrounding blank lines
    trimmed so a fence is never next to a blank line."""
    return f"::: {role}\n{text.strip()}\n:::"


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


# --- companion rule 20: star pagination and cut footnote markers ----------
#
# Both strips run as assemble()'s last step, on the finished markdown. Spec
# anchors and fixes are written against the raw text, star markers included
# (about 39 specs carry one), so every anchor has to resolve before a single
# marker is removed. verify._expected_markdown applies the same two
# functions in the same place, or provenance would fail on every case.

# A star page: one or two asterisks and one to five digits, standing alone.
# Not preceded by a word character, another asterisk or "[" (so "[*]" never
# matches); not followed by a word character, an asterisk, or a digit range
# or decimal ("*13-14", "*8.1" are Westlaw pin forms, not reporter pages).
_STAR_PAGE_RE = re.compile(
    r"(?<![\w*\[])\*{1,2}\d{1,5}(?![\w*])(?![-\u2013.]\d)"
    # CourtListener sometimes glues the marker to the next word ("ideas,
    # *2355id., at"): after whitespace, three to five digits, then a letter.
    r"|(?<=\s)\*{1,2}\d{3,5}(?=[A-Za-z])"
)

# Westlaw pin cites -- "at *14", "at *11, *13-14" -- cite a page of a
# database copy and must survive. Every star inside such a run is protected.
_WESTLAW_PIN_RE = re.compile(
    r"(?:\bat |\b(?:WL|LEXIS)\s+\d+\s*,\s*)\*{1,2}\d+(?:[-\u2013]\*?\d+)?"
    r"(?:,\s*\*{1,2}\d+(?:[-\u2013]\*?\d+)?)*"
)

# Characters after which a star page sits at the start of a phrase, so the
# space after it is the one to remove: "(*27 Fig." -> "(Fig.".
_OPENING_PUNCT = "([{\u201c\u2018\u2014\u2013-"


def _closes_as_emphasis(text: str, end: int) -> bool:
    """True if the `*`-digits token ending at `end` opens an emphasis span
    rather than marking a page: the next `*` in the same paragraph is a
    closer -- preceded by a non-space character and not itself followed by
    a digit -- as in `*35 U.S.C.*` or `**1.**`. A next star that opens
    something else (`*Graham*`, another star page) or no star at all means
    the token is a star page. A `[*]` footnote symbol is skipped over."""
    para_end = text.find("\n\n", end)
    if para_end == -1:
        para_end = len(text)
    j = text.find("*", end, para_end)
    while j != -1:
        if text[j - 1 : j] == "[" and text[j + 1 : j + 2] == "]":
            j = text.find("*", j + 1, para_end)
            continue
        if text[j - 1].isspace():
            return False
        nxt = text[j + 1 : j + 2]
        return not nxt.isdigit()
    return False


# Lines a star page between two paragraphs never joins: structure, not prose.
_NO_JOIN_PREFIXES = ("#", ":::", "![", ">", "\u2022", "|")
# Characters that may close a sentence after its terminal punctuation.
_SENTENCE_CLOSERS = "\u201d\"\u2019')]*"
# A last word before the marker that cannot end a sentence or a heading.
_JOIN_FUNCTION_WORDS = frozenset(
    {"with", "the", "of", "by", "on", "and", "to", "a", "an", "that", "is", "are", "or"}
)
# A star page alone on its line.
_STANDALONE_STAR_RE = re.compile(r"[ \t]*\*{1,2}\d{1,5}[ \t]*")


def _star_page_split_sentence(before: str, after: str) -> bool:
    """True if a star page standing alone on its line, between the text
    `before` and `after` it, interrupted a sentence rather than sitting
    between two paragraphs (CourtListener often prints "location on\n\n
    *1050\n\nthe touch"). Conservative: the line before must not end in
    terminal punctuation (. ? ! : ;, allowing closing marks and footnote
    references after it) and must not be all capitals (a heading); neither
    line may be structure (a heading, fence, figure, footnote, list item);
    and either the next line starts in lower case, or the line before ends
    in a comma or a function word ("speeds with / Kaulbach")."""
    prev = before.rsplit("\n", 1)[-1].strip()
    nxt = after.split("\n", 1)[0].strip()
    if not prev or not nxt:
        return False
    if prev.startswith(_NO_JOIN_PREFIXES) or nxt.startswith(_NO_JOIN_PREFIXES):
        return False
    if _FN_DEFINITION_RE.match(nxt) or _FN_DEFINITION_RE.match(prev):
        return False
    if not any(c.islower() for c in prev):
        return False
    core = _FOOTNOTE_TAIL_RE.sub("", re.sub(r"(?:\[\^?\d+\])+$", "", prev))
    core = core.rstrip(_SENTENCE_CLOSERS)
    if not core or core[-1] in ".?!:;":
        return False
    if nxt[0].islower():
        return True
    if core.endswith(","):
        return True
    return prev.split()[-1] in _JOIN_FUNCTION_WORDS


def _claim_fence_spans(markdown: str) -> list[tuple[int, int]]:
    """Character spans of `::: claim` fence bodies."""
    spans = []
    for m in re.finditer(r"(?m)^::: claim[ \t]*\n", markdown):
        close = re.search(r"(?m)^:::[ \t]*$", markdown[m.end():])
        spans.append((m.end(), m.end() + close.start() if close else len(markdown)))
    return spans


def _is_star_page(markdown: str, start: int, end: int, numbers: list[int]) -> bool:
    """A one-digit `*N` inside a line is a star page only if another
    candidate marker in the text lies within 15 pages of it: "claims 1 and
    *2 are" is prose, "the Court *3 held, as *4 it said" is pagination. A
    marker alone on its line, or with two or more digits, needs no
    corroboration."""
    token = markdown[start:end].lstrip("*")
    line_start = markdown.rfind("\n", 0, start) + 1
    line_end = markdown.find("\n", end)
    line = markdown[line_start : len(markdown) if line_end == -1 else line_end]
    if _STANDALONE_STAR_RE.fullmatch(line):
        return True
    # A numerical expression and a list of numbered claims cannot acquire
    # pagination status simply because another page marker occurs nearby.
    prior = markdown[line_start:start].rstrip()
    if re.search(r"\bclaims?\s+\d+(?:\s*[,–-]\s*\d+)*\s*(?:,?\s*(?:and|or))?$", prior, re.I):
        return False
    if re.search(r"(?:\b[A-Za-z]|[=+×÷*/]|\b\d+(?:\.\d+)?|\b(?:length|width|height|product|factor|ratio|value|frequency))$", prior, re.I):
        return False
    if len(token) > 1:
        return True
    n = int(token)
    return sum(1 for m in numbers if abs(m - n) <= 15) > 1


def strip_star_pages_with_joins(
    markdown: str,
) -> tuple[str, list[str], list[dict]]:
    """`strip_star_pages`, also returning one {"marker", "before", "after"}
    entry per sentence rejoined, with up to 40 characters of each edge."""
    protected = [m.span() for m in _WESTLAW_PIN_RE.finditer(markdown)]
    claims = _claim_fence_spans(markdown)
    candidates = [
        m for m in _STAR_PAGE_RE.finditer(markdown)
        if not any(a <= m.start() < b for a, b in protected)
    ]
    numbers = [int(re.sub(r"\D", "", m.group(0))) for m in candidates]
    out: list[str] = []
    removed = RemovalLog()
    removed.begin("star")
    joins: list[dict] = []
    last = 0
    for match in candidates:
        start, end = match.span()
        if start < last:
            continue
        if _closes_as_emphasis(markdown, end):
            continue
        if not _is_star_page(markdown, start, end, numbers):
            continue
        # Inside a claim even a standalone star can belong to a formula.
        # An actual reporter break requires an exact declared source repair.
        if any(a <= start < b for a, b in claims):
            continue
        before = markdown[start - 1] if start > 0 else "\n"
        after = markdown[end] if end < len(markdown) else "\n"
        if before == "\n" and after == "\n":
            # Alone on its line. Look past any further lone markers to the
            # real next line; if the run split a sentence, the whitespace
            # around it collapses to one space and the sentence rejoins.
            left = len(markdown[:start].rstrip())
            chain = [match.group(0)]
            right = len(markdown) - len(markdown[end:].lstrip())
            while True:
                line_end = markdown.find("\n", right)
                line = markdown[right : len(markdown) if line_end == -1 else line_end]
                if not line or not _STANDALONE_STAR_RE.fullmatch(line):
                    break
                chain.append(line.strip())
                rest = markdown[right + len(line):]
                right = len(markdown) - len(rest.lstrip())
            in_claim = any(a <= start < b for a, b in claims)
            if (
                left >= last
                and not in_claim
                and _star_page_split_sentence(markdown[:left], markdown[right:])
            ):
                out.append(markdown[last:left] + " ")
                removed.edit(markdown, left, right, " ")
                removed.extend(chain)
                joins.append({
                    "marker": chain[0] if len(chain) == 1 else " ".join(chain),
                    "before": markdown[max(0, left - 40):left].split("\n")[-1],
                    "after": markdown[right:right + 40].split("\n")[0],
                })
                last = right
                continue
            if len(chain) > 1:
                # Not a join: the whole run goes, leaving one paragraph break.
                out.append(markdown[last:left] + "\n\n")
                removed.edit(markdown, left, right, "\n\n")
                removed.extend(chain)
                last = right
                continue
        opens_phrase = (
            before.isspace()
            or before in _OPENING_PUNCT
            or (before in "\"'" and (start < 2 or markdown[start - 2].isspace()))
        )
        if after.isalpha():
            pass  # glued to the next word: the marker alone goes
        elif after in " \t":
            if opens_phrase:
                end += 1
        elif before in " \t":
            start = max(start - 1, last)
        out.append(markdown[last:start])
        removed.edit(markdown, start, end)
        removed.append(match.group(0))
        last = end
    out.append(markdown[last:])
    return "".join(out), removed, joins


def strip_star_pages(markdown: str) -> tuple[str, list[str]]:
    """Remove star pagination (companion rule 20), with one adjoining space.

    Returns the cleaned text and the markers removed, in order. The space
    removed is the one after the marker when the marker opens a phrase
    (start of a line, after whitespace or opening punctuation), and the one
    before it when punctuation follows ("claims *27, and" -> "claims, and").
    After closing punctuation the following space stays, so a marker glued
    to a footnote reference ("novelty.[13]*190 The") leaves "novelty.[13]
    The". A marker alone on its line that interrupted a sentence
    (`_star_page_split_sentence`, never inside a claim fence) takes the
    blank lines around it too, and the sentence rejoins with one space;
    `strip_star_pages_with_joins` also reports each rejoin. A one-digit
    marker inside a line needs a neighbouring marker to count
    (`_is_star_page`). Emphasis that begins with a digit (`*35 U.S.C.*`,
    `**1.**`), `[*]`, bare asterisks and Westlaw pin cites are left alone.
    """
    text, removed, _ = strip_star_pages_with_joins(markdown)
    return text, removed


# A footnote definition: a line that starts with the marker -- CourtListener
# writes "[4] text" (and "[*] text" for an unnumbered note such as Graham's
# consolidated-cases note), markdown "[^4]: text".
_FN_DEFINITION_RE = re.compile(r"(?m)^\[\^?(\d+|\*)\]:?[ \t]")
# A footnote reference anywhere else. Not a markdown link label "[1](...)".
_FN_MARKER_RE = re.compile(r"\[\^?(\d+|\*)\](?!\()")


def source_footnote_labels(text: str) -> set[str]:
    """Labels of the footnotes a source text defines: every line that
    starts with "[n] ", "[^n]: " or "[*] ". Run on the (fixed) raw opinion,
    this is the set of real footnotes; a bracketed number the source never
    defines -- a court's alteration ("the [26] working examples"), a
    treatise subsection ("\u00a7 7.03[1]"), a claim-element label -- is
    opinion text, not a footnote marker."""
    return {m.group(1) for m in _FN_DEFINITION_RE.finditer(text)}


def starts_footnote_block(text: str, source_labels: set[str]) -> bool:
    """True if a kept piece opens with the definition of a footnote the
    source defines -- the start of the case's footnote block (or a later
    note within it). No omission marker is printed before one: notes are
    cut silently (rule 20)."""
    match = _FN_DEFINITION_RE.match(text)
    return bool(match) and match.group(1) in source_labels


def strip_orphan_footnote_markers(
    markdown: str, source_labels: set[str]
) -> tuple[str, list[str]]:
    """Remove the markers of footnotes the case cut (rule 20).

    A marker `[n]`, `[^n]` or `[*]` is a cut footnote's marker only if its
    label is in `source_labels` -- the footnotes the raw source defines
    (`source_footnote_labels`, mapped through any renumbering) -- and the
    case's markdown keeps no definition for it: a line beginning `[n] `,
    `[^n]: ` or `[*] `, which is how a kept footnote stands after assembly
    (keep blocks copy the raw definition paragraph; `_renumber_footnotes`
    has already renamed definitions and references alike). Any other
    bracketed number is opinion text and is never touched (rule 24), and
    neither are definitions. The two forms share a label space -- a case
    uses one or the other. The marker is removed silently, with a space
    only where it stood between two spaces or before punctuation.
    """
    defined = {m.group(1) for m in _FN_DEFINITION_RE.finditer(markdown)}
    definition_starts = {m.start() for m in _FN_DEFINITION_RE.finditer(markdown)}
    out: list[str] = []
    removed: list[str] = []
    last = 0
    for match in _FN_MARKER_RE.finditer(markdown):
        start, end = match.span()
        label = match.group(1)
        if start in definition_starts or label in defined or label not in source_labels or not _source_reference(markdown, match):
            continue
        before = markdown[start - 1] if start > 0 else "\n"
        after = markdown[end] if end < len(markdown) else "\n"
        if before.isspace() and after in " \t":
            end += 1
        elif before in " \t" and not after.isalnum():
            start = max(start - 1, last)
        out.append(markdown[last:start])
        removed.append(match.group(0))
        last = end
    out.append(markdown[last:])
    return "".join(out), removed



def _source_reference(text: str, match: re.Match) -> bool:
    """Positive source context for an ordinary bracketed footnote reference.

    CourtListener references are attached to the preceding word or closing
    punctuation. A caret reference explicitly declares a note. A spaced
    `[3]` before a noun is often a court alteration or claim quantity;
    a decimal followed by `[n]` is often a treatise subdivision.
    """
    start, end = match.span()
    if match.group(0).startswith("[^"):
        return True
    if not start or text[start - 1].isspace():
        return False
    if re.search(r"(?:\d+\.\d+|\bmc)$", text[max(0, start - 20):start], re.I):
        return False
    return True


def source_footnote_plan(text: str, keeps: list[tuple[int, int]], claims: list[tuple[int, int]] | None = None) -> tuple[list[dict], list[str]]:
    """Resolve bracketed references against source definition occurrences.

    Raw opinions may collect majority and dissent footnotes at the end of
    all opinions. Where numbers repeat, ordered references and definitions
    must pair one-to-one before omitting either scope. A partial retained
    label set with other multiplicities is ambiguous and cannot be trusted.
    """
    definitions: dict[str, list[int]] = defaultdict(list)
    for match in _FN_DEFINITION_RE.finditer(text):
        definitions[match.group(1)].append(match.start())
    definition_starts = {p for positions in definitions.values() for p in positions}
    references: dict[str, list[re.Match]] = defaultdict(list)
    for match in _FN_MARKER_RE.finditer(text):
        in_claim = any(a <= match.start() < b for a, b in (claims or []))
        if (match.start() not in definition_starts and match.group(1) in definitions
                and (not in_claim or match.group(0).startswith("[^"))
                and _source_reference(text, match)):
            references[match.group(1)].append(match)

    def kept(pos: int, end: int | None = None) -> bool:
        return any(a <= pos < b and (end is None or end <= b) for a, b in keeps)

    plan = []
    issues = []
    for label, refs in references.items():
        defs = definitions[label]
        selected = [kept(pos) for pos in defs]
        if len(defs) == 1:
            linked = [defs[0]] * len(refs)
        elif len(defs) == len(refs):
            linked = defs
        elif not any(selected):
            # All potential definitions are cut. The individual association
            # is unknown but the removal decision is identical for all.
            linked = [None] * len(refs)
        else:
            if any(kept(m.start(), m.end()) for m in refs):
                issues.append(f"number [{label}] has {len(refs)} source references and {len(defs)} definitions with mixed retention; identify the opinion/footnote explicitly")
            continue
        for match, definition in zip(refs, linked):
            if kept(match.start(), match.end()):
                plan.append({"label": label, "start": match.start(), "end": match.end(),
                             "definition": definition, "definitions": defs,
                             "remove": definition is None or not kept(definition),
                             "text": match.group(0)})
    return sorted(plan, key=lambda e: e["start"]), issues


def remove_source_footnotes(text: str, offset: int, plan: list[dict]) -> str:
    """Remove only source-identified cut notes from a kept raw slice."""
    out = []
    last = 0
    for entry in plan:
        if not entry["remove"]:
            continue
        start, end = entry["start"] - offset, entry["end"] - offset
        if not (0 <= start < end <= len(text)):
            continue
        before, after = text[start - 1:start], text[end:end + 1]
        if before.isspace() and after in (" ", "\t"):
            end += 1
        elif before in (" ", "\t") and not after.isalnum():
            start = max(start - 1, last)
        out.append(text[last:start])
        last = end
    out.append(text[last:])
    return "".join(out)


def source_spans(spec: dict, working: str) -> list[dict]:
    """Anchored ranges plus uncovered intervals, in source order."""
    spans = []
    cursor = 0
    for index, block in enumerate(spec["blocks"]):
        if block["type"] not in ("keep", "omit"):
            continue
        start = _find(working, block["start"], cursor, f'{block["type"]} start')
        end = _find(working, block["end"], start, f'{block["type"]} end') + len(block["end"])
        if cursor < start:
            spans.append({"kind": "gap", "start": cursor, "end": start})
        spans.append({"kind": block["type"], "start": start, "end": end, "block": index})
        cursor = end
    if cursor < len(working):
        spans.append({"kind": "gap", "start": cursor, "end": len(working)})
    return spans


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

# --- companion rule 25: optional citation stripping ------------------------
#
# A spec opts in with "strip_citations": ["parallel", "record"]. Both kinds
# are deliberately narrow: a pattern that matches only part of a citation
# needs an unambiguous locator boundary. Each removal is recorded with
# its exact position for verification and source review.

_RANGE = r"\d+(?:[-\u2013]\d+)?"
# A pin cite after a reporter page: ", 418" or ", 580-81", only when what
# follows is punctuation -- so the next citation's volume number ("187, 101
# S.Ct.") is never taken for a pin.
_PIN = rf"(?: ?, {_RANGE}(?= *[,(;.)]))*"
# A full cite may close its pins with a footnote: "844, 847, n. 4, 102 S.Ct."
# (a short form with a footnote pin is left whole rather than guessed at).
_NOTE_PIN = rf"(?: ?, nn?\. ?{_RANGE}(?= *[,(;.):]))?"
# The older pin form, page then "at" pin: "100 F.2d 326 at 335".
_AT_PIN = rf"(?: at {_RANGE}(?= *[,(;.)]))?"
# A blank volume or page in a cite the official reports have not yet paged:
# "607 U.S. —, —", "— U.S. -", "549 U.S. ___", "566 U.S. ----".
_BLANK = r"(?:\u2014|\u2013|-{1,4}|_{2,})"
_BLANK_RANGE = rf"{_BLANK}(?: ?[-\u2013] ?{_BLANK})?"
# "Parallel": S. Ct., L. Ed., U.S.P.Q. and Court of Claims reporters
# following a first official cite inside one citation. Official means U.S.
# (with the nominative reports How., Wall., Pet., Wheat., Cranch, Black,
# Dall., alone or in parentheses: "78 U.S. (11 Wall.) 516"), F.2d/F.3d/
# F.4th, F. Supp., Fed. Cl., Cl. Ct., or a short form with a page ("Id., at
# 599", "Bilski, supra, at 601-602"). The official cite needs a real page;
# when its page is blank, the citation is left whole.
_NOMINATIVE_PAREN = r"(?: \(\d{1,3} (?:Wall|How|Pet|Wheat|Black|Dall)\.\)| \(\d{1,3} Cranch\))?"
_OFFICIAL = (
    r"(?:\b\d{1,4} (?:U\.\s?S\." + _NOMINATIVE_PAREN + r"|How\.|Wall\.|Pet\.|Wheat\.|Cranch|Black|Dall\."
    r"|F\.\s?(?:2d|3d|4th)|F\.\s?Supp\.(?:\s?[23]d)?|Fed\.\s?Cl\.|Cl\.\s?Ct\.),? (?:at )?"
    + _RANGE + _AT_PIN + _PIN + _NOTE_PIN
    + r"|\b(?:[Ii]d\.|supra),? at " + _RANGE + _PIN + r")"
)
_PARALLEL_REPORTER = (
    r"(?:S\.\s?Ct\.|L\.\s?Ed\.(?:\s?2d)?|U\.\s?S\.\s?P\.\s?Q\.(?:\s?2d)?|USPQ(?:\s?2d)?|Ct\.\s?Cl\.)"
)
# " ?," throughout: CourtListener's HTML sometimes leaves a space before
# each comma ("535 U.S. 722 , 730, 122 S.Ct. 1831 , 152 L.Ed.2d 944"). A
# parallel may itself be blank ("— S.Ct. —", "— L.Ed.2d —").
_PARALLEL_ONE = (
    rf" ?, (?:\d{{1,4}}|{_BLANK}) {_PARALLEL_REPORTER},? (?:at )?"
    rf"(?:{_RANGE}{_AT_PIN}{_PIN}{_NOTE_PIN}|{_BLANK_RANGE})"
)
# What may follow a citation: punctuation (a colon only before text, never
# a record page "1955:12"), or the end of the text.
_CITE_END = r"(?=\s*(?:[(,;.)]|:(?!\d))|\s*$)"
_PARALLEL_RE = re.compile(
    rf"(?P<official>{_OFFICIAL})(?P<parallel>(?:{_PARALLEL_ONE})+){_CITE_END}"
)
# "Record": joint-appendix cites -- "J.A. 123", "J.A. 10638:17-19",
# "J.A. 11982:23-11983:2", "J.A. 3958 at 6:27-36", "J.A. 1150-1151 at
# ¶ 32", "J.A. 15649 ll. 9-16", "J.A. 13035:12-18, 13036:13-20", the
# bare "JA5970" form ("JA 5970" with a space only after a signal or "; ",
# since "JA 400" is as often a model number) and a court's own defined
# short form "Joint Appendix (“JA”) 5957" -- and "A123" appendix pages.
# "Appx" is not matched.
_JA_PAGE = r"\d+(?::\d+)?(?:[-\u2013]\d+(?::\d+)?)?"
_JA = (
    r"(?:J\.\s?A\.\s?|(?<![\w.])JA(?=\d)"
    r"|(?:(?<=[Ss]ee )|(?<=[Cc]f\. )|(?<=also )|(?<=; ))JA "
    r"|Joint Appendix (?:\((?:\u201cJ\.?A\.?\u201d|\"J\.?A\.?\")\) )?"
    r"|(?<![\w.])(?:\d+ )?(?:Supp\. |Supplemental )?App\. (?:to Pet\. for Cert\. )?(?:at )?|R\., pp?\.\s+)"
    + _JA_PAGE + r"a?"
    + r"(?: at \d+:" + _RANGE + r")?(?: at \u00b6{1,2} ?" + _RANGE + r")?"
    r"(?: ll?\. " + _RANGE + r")?"
    r"(?:, \d+(?::" + _RANGE + r"|[-\u2013]\d+)?(?= *[,;.)(]))*"
)
# Parentheticals containing only record locators may go with the cite.
# Preserve document names, product labels, testimony, alteration signals,
# and other substantive parentheticals; strip only the record number.
_ALTERATION = r"\b(?:omitted|added|original|supplied|cleaned up|ours|removed)\b"
_EXHIBIT = r"(?:PTX|DTX|JTX|PX|DX|Exs?\.) ?[A-Z]?\d+[\w.-]*"
_ID_BODY = (
    rf"(?:quoting|citing) J\.\s?A\.\s?{_JA_PAGE}(?:[;,] (?:J\.\s?A\.\s?)?{_JA_PAGE})*"
    rf"|{_EXHIBIT}(?:(?: at [\d, -]+)?(?:[,;] {_EXHIBIT})*)"
)
_ID_PAREN = rf" \((?![^()]*{_ALTERATION})(?:{_ID_BODY})\)"
_JA_ID = rf"{_JA}(?:{_ID_PAREN})*"
_ALTERATION_PAREN = rf"\([^()]*{_ALTERATION}[^()]*\)"
_A_PAGE = r"(?<![\w.])A\d{2,6}(?:[-\u2013]A?\d+)?(?!\w)"
# Without a signal, an A page counts only as a range ("A123-24"): a bare
# "(A123)" or "(A12, A13)" is as likely a sample or compound label.
_A_RANGE = r"(?<![\w.])A\d{2,6}[-\u2013]A?\d+(?!\w)"
_SIGNAL = r"(?:(?:[Ss]ee also|[Ss]ee|[Cc]f\.)(?: supra)? )?"
_PAREN_SIGNAL = r"(?:(?:[Ss]ee also|[Ss]ee|[Cc]f\.|quoting|citing) )?"
_STRONG_SIGNAL = r"(?:[Ss]ee also|[Ss]ee|[Cc]f\.) "


def _chain(cite: str) -> str:
    return rf"{cite}(?:[;,] {_SIGNAL}{cite})*"


# A parenthetical holding nothing but record cites goes with its parens and
# the space before them: "infringement (J.A. 57)." -> "infringement.", and
# "Samsung Br. 35-36 (quoting J.A. 20743)." -> "Samsung Br. 35-36.".
_RECORD_PAREN_RE = re.compile(
    rf" ?\((?:{_PAREN_SIGNAL}{_chain(rf'(?:{_JA}|{_A_RANGE})')}"
    rf"|{_STRONG_SIGNAL}{_chain(rf'(?:{_JA}|{_A_PAGE})')})\)"
)
# What may stand before a citation sentence: a sentence end, optionally
# closed by one quotation mark or parenthesis. Not ",”" -- a cite after a
# comma-quote is part of the sentence, and _RECORD_COMMA_QUOTE_RE handles it.
_SENTENCE_END = r"(?:(?<=[.?!])|(?<=[.?!][\u201d\"\u2019)]))"
# A citation sentence of J.A. cites, after a sentence end or at a line
# start: "$26.75. J.A. 11533. Thereafter" -> "$26.75. Thereafter". A bare
# "A123" is removed only inside parentheses -- as a sentence it is too easy
# to confuse with a figure or sample label ("See Fig. A12.").
_RECORD_SENTENCE_RE = re.compile(
    rf"{_SENTENCE_END} {_SIGNAL}{_chain(_JA_ID)}\.\.?(?=\s|$)"
    # At a line start the sentence takes the space after it instead.
    rf"|(?m:^){_SIGNAL}{_chain(_JA_ID)}\.\.?(?: |(?=\n|$))"
)
# A J.A. cite followed by "(citations omitted)" or the like: the cite goes,
# the court's signal stays. "J.A. 55 (citations omitted)." ->
# "(citations omitted).".
_RECORD_BEFORE_SIGNAL_RE = re.compile(
    rf"{_SENTENCE_END} {_SIGNAL}{_chain(_JA_ID)}(?= {_ALTERATION_PAREN})"
    rf"|(?m:^){_SIGNAL}{_chain(_JA_ID)} (?={_ALTERATION_PAREN})"
)
# A J.A. cite after a comma-quote that ends its sentence or list item:
# "Sample A11,” J.A. 50." -> "Sample A11.”" (the period moves inside
# the mark, American style), "unlock,” J.A. 50950;" -> "unlock”;".
_RECORD_COMMA_QUOTE_RE = re.compile(
    rf",(?P<q>[\u201d\"]) {_SIGNAL}{_chain(_JA_ID)}(?P<end>[.;])(?=\s|$)"
)
# A J.A. clause after a comma-quote, inside the sentence:
# "“improved efficiency,” J.A. 1959, but" -> "“improved efficiency,” but".
_RECORD_QUOTE_CLAUSE_RE = re.compile(
    rf"(?<=,[\u201d\"]) {_SIGNAL}{_chain(_JA_ID)},(?= )"
)
# A J.A. clause set off by commas, "applications, J.A. 13036:13-20, and",
# or ending a list item, "like the iPhone, J.A. 57 (JMOL Order);".
_RECORD_CLAUSE_RE = re.compile(
    rf", {_SIGNAL}{_chain(_JA_ID)}(?=,(?! \d)|;[ \t]*$|\.(?:\s|$))", re.MULTILINE
)

# A record-only chain before a descriptive parenthetical: remove the record
# locators, preserving the explanatory words, quotation, or product name.
_RECORD_BEFORE_PAREN_RE = re.compile(
    rf"{_SENTENCE_END} {_SIGNAL}{_chain(_JA_ID)}(?= \()"
    rf"|(?m:^){_SIGNAL}{_chain(_JA_ID)} (?=\()"
    rf"|(?<=,[\u201d\"]) {_SIGNAL}{_chain(_JA_ID)}(?= \()"
    rf"|, {_SIGNAL}{_chain(_JA_ID)}(?= \()"
    rf"|(?<=\)); {_SIGNAL}{_chain(_JA_ID)}(?= \()"
)
# Record-only prefix of a mixed citation sentence. The unrelated authority
# after the semicolon stays. A record-only chain is handled first above.
_RECORD_MIXED_HEAD_RE = re.compile(
    rf"{_SENTENCE_END} {_SIGNAL}{_chain(_JA)};(?= [’'A-Za-z])"
    rf"|(?m:^){_SIGNAL}{_chain(_JA)}; (?=[’'A-Za-z])"
)
_RECORD_MIXED_TAIL_RE = re.compile(rf"; {_SIGNAL}{_chain(_JA_ID)}(?=\.)(?!\.\s*\d)")
_RECORD_HISTORICAL_RE = re.compile(rf", (?:Supplemental App\.|R\., pp?\.) {_JA_PAGE}(?:, {_JA_PAGE})*(?=\s*[.);,]| \()")

# "Briefs": a party's brief and an oral-argument recording are locators into
# the appellate record, not authority (Polk, 2026-12-19). One to three
# capitalized words name the filer -- "Samsung Br. 35-36", "Hospira's En
# Banc Br. 19, 47", "Samsung Resp. Br. 19-20", "Winter Brief 10" -- and
# "Oral Argument at 15:40-18:15" may chain with them. A note about the
# brief's own quotation ("(alteration in original)", "(emphasis added)")
# goes with the cite: it describes a document the reader no longer sees.
# A brief cite with any other parenthetical is left for the editor, since
# the parenthetical may carry the court's substance. An "Id." that refers
# back to a removed brief cannot be told from text alone; verify warns
# ("brief-id") and the spec's cut_citations removes it once reviewed.
_BRIEF_PARTY = r"(?<![\w.\u2019'-])(?:[A-Z][A-Za-z\u2019'\-]*\.? ){1,3}"
_BRIEF_PAGES = r"(?:at )?\d+(?:[-\u2013]\d+)?(?:, \d+(?:[-\u2013]\d+)?(?= *[,;.]))*"
# Supreme Court form: "Brief for Respondents 7", "Reply Brief for Petitioner
# 22-23", "Brief for Arnold Ventures et al. as Amici Curiae 17-20". The filer
# is capitalized words joined by "of", "and", "the", "for" or "et al.", so a
# docket ("in No. 11-1301") never passes for a page.
_BRIEF_FILER = r"(?:(?:[A-Z][\w.&\u2019'-]*|et al\.|of|and|the|for),? )+?"
_BRIEF_SHORT = r"(?: \((?:[A-Z][\w\u2019'-]* )?Brief ?\))?"
_BRIEF = (
    # "Ariad Br. on Rehearing En Banc at 38-39": a capitalized description may follow
    rf"(?:{_BRIEF_PARTY}(?:Br\.|Brief)(?: on [A-Z][a-z]+(?: [A-Z][a-z]+){{0,3}})? {_BRIEF_PAGES}"
    rf"|(?<![\w.])(?:Reply )?Brief (?:for|of) {_BRIEF_FILER}(?:as Amic(?:us|i) Curiae )?{_BRIEF_PAGES}{_BRIEF_SHORT}"
    rf"|Tr\. of Oral Arg\. {_BRIEF_PAGES}"
    rf"|Oral Arg(?:ument|\.) at \d+:\d+(?:[-\u2013]\d+:\d+)?)"
)
_BRIEF_ALTERATION = (
    r"(?: \((?:(?:alterations?|emphasis) (?:in original|added|deleted)"
    r"|(?:internal )?quotation marks omitted|citations? omitted)\))?"
)
_BRIEF_SIGNAL = r"(?:(?:[Ss]ee also|[Ss]ee|[Cc]f\.)(?:, e\.g\.,)? )?"
_BRIEF_CHAIN = rf"{_BRIEF_SIGNAL}{_BRIEF}{_BRIEF_ALTERATION}(?:[;,] {_BRIEF_SIGNAL}{_BRIEF}{_BRIEF_ALTERATION})*"
_BRIEF_SENTENCE_RE = re.compile(
    # also after a closing mark set off by a space: "claim .... \u201d Samsung Br. 37."
    rf"(?:{_SENTENCE_END}|(?<=[.?!] [\u201d\"])) {_BRIEF_CHAIN}\.(?=\s|$)"
    rf"|(?m:^){_BRIEF_CHAIN}\.(?: |(?=\n|$))"
)
_BRIEF_CLAUSE_RE = re.compile(
    rf", {_BRIEF_CHAIN}(?=,(?! \d)|;[ \t]*$|\.(?:\s|$))"
    # after a comma-quote, inside the sentence: "felicitous,\u201d Brief for Respondent 34, Biosig"
    rf"|(?<=,[\u201d\"]) {_BRIEF_CHAIN},(?= )", re.MULTILINE
)
# After another authority: "...); Brief for United States as Amicus Curiae 28-30."
# After an abbreviation's period ("Id.; Brief ... 7.") the cite's own period
# goes with it, so the sentence keeps one.
_BRIEF_TAIL_RE = re.compile(rf"(?<=\.); {_BRIEF_CHAIN}\.(?=\s|$)|; {_BRIEF_CHAIN}(?=\.(?:\s|$))")
# Before another authority, the signal staying: "See Brief for ... 8 (Winter
# Brief ); M. Lemley" -> "See M. Lemley". Only when what follows is plainly
# a citation (a reporter, a "v." or a year in parentheses before the next
# semicolon) and opens with no signal of its own; anything else ("See See
# also ...", "See We hold ...") is left for the editor to cut.
_BRIEF_HEAD_AUTHORITY = (
    r"(?=(?!(?:[Ss]ee|[Cc]f\.|[Aa]ccord|[Bb]ut)\b)[A-Z*][^;\n]{0,300}?"
    r"(?:\b\d{1,4} (?:U\. ?S\.|F\.|S\. ?Ct\.|USPQ|Fed\.|L\. ?Ed\.)|\bv\. |\(\d{4}\)))"
)
_BRIEF_HEAD_RE = re.compile(
    rf"(?:(?<=[Ss]ee )|(?<=[Cc]f\. )|(?<=[Ss]ee also )){_BRIEF}{_BRIEF_ALTERATION}; {_BRIEF_HEAD_AUTHORITY}"
)


# "Pins": Westlaw/LEXIS star pins and slip-opinion page cites. The case
# name and the WL, LEXIS or docket number stay: "2008 WL 123456, at *4" ->
# "2008 WL 123456"; "Id. at *5" -> "Id."; "Id., slip op. at 3" -> "Id.".
# A star pin is "at" plus one or more "*N" or "*N-M", with an optional
# "n. N" or "& n. N" attached; the comma or space before it goes too.
# Reporter pages ("at 1195") and bare "n." references are never touched;
# star pages are strip_star_pages's job.
_STAR_PIN = r"\*\d+(?:[-\u2013]\*?\d+)?(?![\d*\-\u2013])"
_PIN_NOTE = r"(?: &)? nn?\. ?\d+(?:[-\u2013]\d+)?"
_STAR_PIN_RE = re.compile(
    rf",? at {_STAR_PIN}(?:, {_STAR_PIN})*(?:{_PIN_NOTE})?"
)
_SLIP_PAGE = r"[Ss]lip [Oo]p\.,? at \d+(?:[-\u2013]\d+)?(?!\d)"
# "at ___ (slip op., at 15)": the blank U.S. page and the parenthetical go
# together, with the space before them.
_SLIP_PAREN_RE = re.compile(rf"(?:,? at _{{2,}})? ?\({_SLIP_PAGE}\)")
_BARE_DB_PIN_RE = re.compile(
    rf"(?P<database>\b(?:WL|LEXIS)\s+\d+)(?P<pin>\s*,\s*{_STAR_PIN}(?:,\s*{_STAR_PIN})*(?:{_PIN_NOTE})?)"
)
_SLIP_RE = re.compile(rf",? {_SLIP_PAGE}")


def _remove_pins(pattern: re.Pattern, text: str, removed: list[dict]) -> str:
    """Remove every match of a pin pattern. When the text before the pin
    ends in an abbreviation's period and a sentence period follows it
    ("Id. at *14." -> "Id."), one period goes with the pin."""
    out: list[str] = []
    last = 0
    for match in pattern.finditer(text):
        start, end = match.span()
        if _citation_protected(text, start, end):
            continue
        if re.search(r"\b\d{1,4} (?:U\. ?S\.|F\. ?(?:2d|3d|4th))$", text[:start]):
            continue  # this slip pin may be the only page identifier
        if text[start - 1 : start] == "." and text[end : end + 1] == ".":
            end += 1
        removed.edit(text, start, end)
        removed.append({"kind": "pins", "text": match.group(0), "removed": text[start:end]})
        out.append(text[last:start])
        last = end
    out.append(text[last:])
    return "".join(out)


def _citation_protected(text: str, start: int, end: int) -> bool:
    line_start = text.rfind("\n", 0, start) + 1
    return (text[line_start:line_start + 4] == "    "
            or any(a < end and start < b for a, b in _claim_fence_spans(text)))


# Stray spaces some source texts leave around citations: "891 , 898",
# "Inc . v.", "Ltd .,", "( \"[A]", "2005) )". Each match is one space to
# delete. An ellipsis (". . .", however spaced) is never touched: a period
# followed on its line by another spaced period is left alone.
_STRAY_SPACE_RE = re.compile(
    r"(?<=[A-Za-z0-9)\]]) (?=[,;](?:\s|$))"
    r"|(?<=[A-Za-z0-9)\]]) (?=\.(?:[,;]|\n|\Z|[ \t](?![ \t]*\.)))"
    r"|(?<=\() (?=[\"\u201c'\u2018])"
    r"|(?<=\)) (?=\))",
    re.M,
)
_FENCED_CLAIM_RE = re.compile(r"(?ms)^::: claim\s*\n.*?^:::[ \t]*$")
_CODE_SPAN_RE = re.compile(r"`[^`\n]*`")


def _spacing_exempt(text: str, at: int, protected) -> bool:
    """A stray-space candidate the spacing stage must leave: inside claim
    text or a code span, or after a lone lower-case letter, which is a
    variable ("x . y", "x , y"), not a citation."""
    if any(a <= at < b for a, b in protected):
        return True
    return (text[at + 1:at + 2] in ",;." and text[at - 1:at].islower()
            and not text[at - 2:at - 1].isalnum())

# --- editorial option citations.string_cite_keep_first ----------------------
#
# In a string of three or more case citations joined by semicolons, keep
# the first. Deliberately narrow: every element must be a whole case
# citation (a full cite with its year, or a short form "Name, 383 U.S., at
# 36"); the string must open a citation sentence or clause (after a
# sentence end, a line start or "(", with at most one signal) and end at
# "." or ")". A signal change, an explanatory parenthetical, a statute or
# any other text inside the string leaves it whole. verify checks each
# removal against its own grammar (verify._string_cite_problem).
_SC_REPORTER = (
    r"(?:U\.\s?S\.|S\.\s?Ct\.|L\.\s?Ed\.(?:\s?2d)?|F\.\s?Supp\.(?:\s?[23]d)?|F\.\s?App'x"
    r"|Fed\.\s?Appx|Fed\.\s?Cl\.|Cl\.\s?Ct\.|Ct\.\s?Cl\.|C\.C\.P\.A\.|USPQ(?:\s?2d)?"
    r"|U\.\s?S\.\s?P\.\s?Q\.(?:\s?2d)?|F\.(?:\s?(?:2d|3d|4th))?"
    r"|(?:[A-Z][a-z]{0,5}\.\s?){1,3}(?:2d|3d|4th)?)"
)
_SC_PINS = r"(?:, \d{1,5}(?:[-\u2013]\d{1,5})?)*(?:, nn?\. \d{1,3}(?:[-\u2013]\d{1,3})?)?"
_SC_REPORTER_CITE = rf"\d{{1,4}} {_SC_REPORTER} \d{{1,5}}{_SC_PINS}"
_SC_NAME = (r"(?:(?:In re|Ex parte|Application of) [A-Z][^;()\n]{0,80}?"
            r"|[A-Z][^;()\n]{0,100}? v\. [A-Z0-9][^;()\n]{0,100}?)")
_SC_FULL = (rf"{_SC_NAME}, {_SC_REPORTER_CITE}(?:, {_SC_REPORTER_CITE})*"
            r" \((?:[A-Z][\w.' ]{0,30} )?\d{4}\)(?: \(en banc\))?")
_SC_SHORT = rf"[A-Z][\w.'&\- ]{{0,40}}?, \d{{1,4}} {_SC_REPORTER},? at \d{{1,5}}(?:[-\u2013]\d{{1,5}})?(?:, \d{{1,5}}(?:[-\u2013]\d{{1,5}})?)*"
_SC_ELEMENT = rf"(?:{_SC_FULL}|{_SC_SHORT})"
_SC_SIGNAL = r"(?:(?:See, e\.g\.,|See also|See|Cf\.|Accord|see, e\.g\.,|see also|see|cf\.|accord|citing|quoting) )?"
_STRING_CITE_RE = re.compile(
    rf"(?:^|(?<=[.?!] )|(?<=\())(?P<lead>{_SC_SIGNAL}{_SC_ELEMENT})"
    rf"(?P<rest>(?:; {_SC_ELEMENT}){{2,}})(?=[.)])",
    re.M,
)


# --- editorial option citations.drop_citation_only_footnotes ----------------
#
# A source footnote whose whole text is citations goes, with every marker of
# it. A citation-only text is one or more citation sentences, each a signal
# at most, then authorities joined by "; ", ending in ".": case cites (as
# above), "Id."/"id." with a pin, statutes and regulations ("35 U.S.C.
# § 103(a)", "37 C.F.R. § 1.56"), and "Name, supra, at 5". Any
# other word keeps the note. The note must be one paragraph (the next
# paragraph is another note, or nothing), defined once, and every bracketed
# occurrence of its number elsewhere must be an attached reference, so
# nothing is left dangling. verify checks each removal with its own grammar
# (verify._cite_note_problems).
_CN_ID = r"(?:[Ii]d|[Ii]bid)\.(?:,? at \d{1,5}(?:[-\u2013]\d{1,5})?(?:, \d{1,5}(?:[-\u2013]\d{1,5})?)*(?: (?:&|and) nn?\. ?\d{1,3})?)?"
_CN_CODE = (r"\d{1,3} (?:U\.\s?S\.\s?C\.(?: A\.)?|C\.\s?F\.\s?R\.) \u00a7{1,2} ?"
            r"[\w.()\-\u2013]*[\w)](?:(?:, | and | ?[-\u2013] ?)[\w.()]*[\w)])*(?: \(\d{4}(?: ed\.)?\))?")
_CN_SUPRA = r"[A-Z][\w.'&\- ]{0,40}?, supra(?:, at \d{1,5}(?:[-\u2013]\d{1,5})?)?"
_CN_ITEM = rf"(?:{_SC_ELEMENT}|{_CN_ID}|{_CN_CODE}|{_CN_SUPRA})"
_CN_SIGNAL = r"(?:(?:[Ss]ee, e\.g\.,|[Ss]ee also|[Ss]ee generally|[Ss]ee|[Bb]ut see|[Cc]f\.|[Aa]ccord|E\.g\.,) )?"
_CN_SENTENCE = rf"{_CN_SIGNAL}{_CN_ITEM}(?:; {_CN_SIGNAL}{_CN_ITEM})*\."
_CITATION_ONLY_RE = re.compile(rf"{_CN_SENTENCE}(?: {_CN_SENTENCE})*")


def _citation_only_footnote_edits(markdown: str, labels: frozenset) -> list[tuple[int, int, str]]:
    """(start, end, label) of each removal, in text order: the markers and
    the definition paragraph (with the blank line before it) of every
    citation-only source footnote."""
    definitions = list(_FN_DEFINITION_RE.finditer(markdown))
    defined: dict[str, int] = defaultdict(int)
    for match in definitions:
        defined[match.group(1)] += 1
    edits: list[tuple[int, int, str]] = []
    for match in definitions:
        label = match.group(1)
        if label not in labels or defined[label] != 1:
            continue
        start = match.start()
        stop = markdown.find("\n\n", start)
        end = len(markdown) if stop < 0 else stop
        following = markdown[end:].lstrip("\n")
        if following and not _FN_DEFINITION_RE.match(following):
            continue  # a continuation paragraph may belong to the note
        body = markdown[match.end():end].strip()
        if "\n" in body or not _CITATION_ONLY_RE.fullmatch(body):
            continue
        markers = [m for m in _FN_MARKER_RE.finditer(markdown)
                   if m.group(1) == label and m.start() != start]
        if any(not _source_reference(markdown, m) for m in markers):
            continue
        if start >= 2 and markdown[start - 2:start] == "\n\n":
            edits.append((start - 2, end, label))
        elif stop >= 0:
            edits.append((start, end + 2, label))
        else:
            edits.append((start, end, label))
        edits.extend((m.start(), m.end(), label) for m in markers)
    return sorted(edits)


def _string_cite_edits(markdown: str) -> list[tuple[int, int]]:
    """(start, end) of the cites to remove: everything after the first cite
    of each qualifying string."""
    return [match.span("rest") for match in _STRING_CITE_RE.finditer(markdown)
            if not _citation_protected(markdown, match.start(), match.end())]


# An authority a declared cut may keep from its cite's "(quoting ...)":
# a name and a reporter or supra cite ("Mayo, 566 U.S., at ----",
# "Flook, supra, at 593").
_KEEP_AUTHORITY_RE = re.compile(r"[A-Z][^,()]{0,80}, (?:\d{1,4} [A-Z]|supra\b)")


def strip_citations(markdown: str, kinds, cuts=(), *,
                    string_cites: bool = False,
                    citation_footnotes: frozenset | None = None) -> tuple[str, list[dict]]:
    """Remove parallel, pin and/or record citations (companion rule 25).

    `kinds` is the spec's "strip_citations" list. Returns the cleaned text
    and one {"kind", "text", "removed"} entry per removal, in the order
    applied: "text" is the citation for display, "removed" the exact
    substring taken out (commas, spaces and periods included), and
    "replacement", when present, what was put in its place. verify's raw
    trace accounts for every deleted character against "removed".
    Parallel stripping keeps the official cite and its pin and year:
    "550 U.S. 398, 127 S.Ct. 1727, 167 L.Ed.2d 705 (2007)" becomes
    "550 U.S. 398 (2007)". Record stripping removes J.A. citation sentences,
    comma-set J.A. clauses (also after a comma-quote, whose sentence keeps
    its terminal punctuation), and parentheticals of J.A. or A-page cites. A
    parenthetical containing only record locators goes with its cite.
    Substantive parentheticals and quotation-alteration signals survive
    removal of their adjacent record number.

    `string_cites` (editorial option citations.string_cite_keep_first)
    trims each string of three or more case citations to its first, as
    the "string" stage, after declared cuts. `citation_footnotes`, when
    not None, is the set of source footnote labels (after renumbering):
    option citations.drop_citation_only_footnotes removes each
    citation-only footnote among them with its markers, as the "cite_note"
    stage, after string trimming.
    """
    removed = RemovalLog()

    if "parallel" in kinds:
        removed.begin("parallel")

        def _parallel(match: re.Match) -> str:
            if _citation_protected(markdown, match.start(), match.end()):
                return match.group(0)
            removed.edit(markdown, match.start("parallel"), match.end("parallel"))
            removed.append({
                "kind": "parallel",
                "text": match.group("parallel").lstrip(" ,"),
                "removed": match.group("parallel"),
            })
            return match.group("official")

        markdown = _PARALLEL_RE.sub(_parallel, markdown)

    if "pins" in kinds:
        removed.begin("pins")
        def _database_pin(match: re.Match) -> str:
            if _citation_protected(markdown, match.start(), match.end()):
                return match.group(0)
            removed.edit(markdown, match.start("pin"), match.end("pin"))
            removed.append({"kind": "pins", "text": match.group("pin").strip(),
                            "removed": match.group("pin")})
            return match.group("database")
        markdown = _BARE_DB_PIN_RE.sub(_database_pin, markdown)
        for pattern in (_SLIP_PAREN_RE, _SLIP_RE, _STAR_PIN_RE):
            removed.begin("pins")
            markdown = _remove_pins(pattern, markdown, removed)

    if "record" in kinds:
        def _record(match: re.Match) -> str:
            if _citation_protected(markdown, match.start(), match.end()):
                return match.group(0)
            removed.edit(markdown, match.start(), match.end())
            removed.append({
                "kind": "record", "text": match.group(0).strip(" ,"),
                "removed": match.group(0),
            })
            return ""

        def _comma_quote(match: re.Match) -> str:
            if _citation_protected(markdown, match.start(), match.end()):
                return match.group(0)
            quote, end = match.group("q"), match.group("end")
            replacement = "." + quote if end == "." else quote + end
            removed.edit(markdown, match.start(), match.end(), replacement)
            removed.append({
                "kind": "record", "text": match.group(0)[3:].rstrip(".;"),
                "removed": match.group(0), "replacement": replacement,
            })
            return replacement

        for pattern in (_RECORD_PAREN_RE, _RECORD_BEFORE_SIGNAL_RE, _RECORD_SENTENCE_RE,
                        _RECORD_COMMA_QUOTE_RE, _RECORD_QUOTE_CLAUSE_RE, _RECORD_CLAUSE_RE,
                        _RECORD_BEFORE_PAREN_RE, _RECORD_MIXED_HEAD_RE,
                        _RECORD_MIXED_TAIL_RE, _RECORD_HISTORICAL_RE,
                        _BRIEF_SENTENCE_RE, _BRIEF_CLAUSE_RE, _BRIEF_TAIL_RE,
                        _BRIEF_HEAD_RE):
            removed.begin("record")
            rewrite = _comma_quote if pattern is _RECORD_COMMA_QUOTE_RE else _record
            markdown = pattern.sub(rewrite, markdown)

    if cuts:
        # Declared citation cuts (spec "cut_citations"): an editor-reviewed
        # citation, found by the exact text just before it. verify checks
        # each against the citation grammar. A brief cite's parenthetical is
        # the editor's own call: its words are not checked, only its place.
        removed.begin("declared")
        found = []
        for cut in cuts:
            # A cut that opens with ";" (a cite after another authority) or
            # "," (a cite set off in its sentence) joins the text before it
            # directly: "...); cf. Brief ... 33", "unreliable, S.A. 961–80".
            joiner = "" if cut["cite"][:1] in ";," else " "
            needle = cut["after"] + joiner + cut["cite"]
            at = markdown.find(needle)
            if at < 0 or markdown.find(needle, at + 1) >= 0:
                raise AnchorError(
                    f"cut_citations: {cut['cite']!r} after {cut['after']!r} "
                    f"must occur exactly once in the assembled text"
                )
            # "keep": the cite is a brief or Id. that quotes an authority;
            # the authority inside "(quoting ...)" stays in the text.
            kept = ""
            if cut.get("keep"):
                if not cut["cite"].endswith("(quoting " + cut["keep"] + ")"):
                    raise AnchorError(
                        f"cut_citations: keep {cut['keep']!r} must be the whole "
                        f"'(quoting ...)' parenthetical that ends {cut['cite']!r}"
                    )
                if not _KEEP_AUTHORITY_RE.match(cut["keep"]):
                    raise AnchorError(
                        f"cut_citations: keep {cut['keep']!r} names no authority "
                        f"(a name and a reporter or supra cite)"
                    )
                # A cut after another authority keeps its semicolon: "(2003); Mayo".
                kept = (cut["cite"][0] + " " if joiner == "" else " ") + cut["keep"]
            found.append((at + len(cut["after"]), at + len(needle), cut, kept))
        found.sort(key=lambda item: item[0])
        out, last = [], 0
        for start, end, cut, kept in found:
            if start < last:
                raise AnchorError(f"cut_citations: {cut['cite']!r} overlaps another cut")
            removed.edit(markdown, start, end, kept)
            entry = {"kind": "declared", "text": cut["cite"], "removed": markdown[start:end]}
            if kept:
                entry["replacement"] = kept
            removed.append(entry)
            out.append(markdown[last:start] + kept)
            last = end
        out.append(markdown[last:])
        markdown = "".join(out)

    if string_cites:
        removed.begin("string")
        out, last = [], 0
        for start, end in _string_cite_edits(markdown):
            removed.edit(markdown, start, end)
            removed.append({"kind": "string", "text": markdown[start:end].lstrip("; "),
                            "removed": markdown[start:end]})
            out.append(markdown[last:start])
            last = end
        out.append(markdown[last:])
        markdown = "".join(out)

    if citation_footnotes is not None:
        removed.begin("cite_note")
        out, last = [], 0
        for start, end, label in _citation_only_footnote_edits(markdown, citation_footnotes):
            removed.edit(markdown, start, end)
            removed.append({"kind": "cite_note", "label": label,
                            "text": markdown[start:end].strip(), "removed": markdown[start:end]})
            out.append(markdown[last:start])
            last = end
        out.append(markdown[last:])
        markdown = "".join(out)

    # Stray spaces before punctuation, outside claim text and code (always on).
    protected = [m.span() for r in (_FENCED_CLAIM_RE, _CODE_SPAN_RE) for m in r.finditer(markdown)]
    spots = [m.start() for m in _STRAY_SPACE_RE.finditer(markdown)
             if not _spacing_exempt(markdown, m.start(), protected)]
    if spots:
        removed.begin("spacing")
        out, last = [], 0
        for at in spots:
            removed.edit(markdown, at, at + 1)
            out.append(markdown[last:at])
            last = at + 1
        out.append(markdown[last:])
        markdown = "".join(out)

    return markdown, removed


def emphasis_edits(before: str, after: str) -> list[dict]:
    """Exact offsets of added emphasis, or an empty ledger on wrong output.

    Verify independently replays these insertions, including whitespace.
    """
    edits = []
    cursor = 0
    for char in after:
        if cursor < len(before) and before[cursor] == char:
            cursor += 1
        elif char == "*":
            edits.append({"start": cursor, "end": cursor, "old": "", "new": "*"})
        else:
            return []
    return edits if cursor == len(before) else []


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
        offsets = [match.start() for match in re.finditer(re.escape(source), raw)]
        raw = raw.replace(source, replacement)
        applied.append({"source": source, "replacement": replacement, "count": count,
                        "offsets": offsets})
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


def figure_anchor_in(markdown: str, anchor: str) -> str:
    """The form of a figure's `after` anchor to look for in the assembled
    markdown. Anchors are written against raw text, so one that ends on the
    closing quotation mark of a `claim` or `quote` span (or starts on its
    opening mark) no longer matches once assembly lifts that pair; it then
    resolves without the lifted mark. An anchor that still matches as
    written is used as written."""
    if anchor in markdown:
        return anchor
    trimmed = anchor
    if trimmed[-1:] in "\u201d\"":
        trimmed = trimmed[:-1]
    if trimmed[:1] in "\u201c\"":
        trimmed = trimmed[1:]
    return trimmed if trimmed and trimmed in markdown else anchor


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
        anchor = figure_anchor_in(markdown, anchor)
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


def assemble(spec: dict, raw: str, options: EditorialOptions | None = None) -> AssembleResult:
    """Assemble one case under `options` (the resolved book and part
    options; the spec's own `editorial` block is applied on top). None
    means the defaults: the neutral preset."""
    validate_spec(spec)
    opts = (options if options is not None else resolve()).for_case(spec)
    raw_chars = len(raw)
    working, fixes_applied = _apply_fixes(raw, spec.get("fixes", {}))
    source_labels = source_footnote_labels(working)
    spans = source_spans(spec, working)
    footnote_plan, note_problems = source_footnote_plan(
        working, [(e["start"], e["end"]) for e in spans if e["kind"] == "keep"],
        [(e["start"], e["end"]) for e in spans if e["kind"] == "keep" and spec["blocks"][e["block"]].get("role") == "claim"])

    pieces: list[str] = []
    joins: list[str] = []  # joins[i] is the join before pieces[i + 1]: "para" or "inline"
    audit = {
        "raw_chars": raw_chars,
        "raw_sha256": text_hash(raw),
        "spec_sha256": text_hash(json.dumps(spec, sort_keys=True, ensure_ascii=False)),
        "fixed_sha256": text_hash(working),
        "spans": spans,
        "footnote_plan": footnote_plan,
        "footnote_problems": note_problems,
        "kept_chars": 0,
        "retention": 0.0,
        "inserts": [],
        "omissions": [],
        "problems": [],
        "fixes": fixes_applied,
        "quotations_lifted": [],
        "claim_quotes_lifted": [],
        "editorial": opts.text_options(),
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
    # True while the last piece emitted is a role fence block: the next
    # piece must start on its own paragraph, never splice inline after the
    # closing fence.
    after_role = False

    def _join_for(point: int) -> str:
        if after_role or not gap_open:
            return "para"
        return "para" if _crosses_paragraph(working[last_real_end:point]) else "inline"

    def _append(text: str, join: str, role: str | None = None) -> None:
        nonlocal after_role
        if pieces:
            joins.append(join)
        pieces.append(wrap_role(text, role) if role else text)
        after_role = bool(role)

    def flush_ellipsis(join: str) -> None:
        nonlocal pending_ellipsis
        if pending_ellipsis:
            _append(opts.omission_mark, join)
            pending_ellipsis = False

    def drop_ellipsis() -> None:
        # Trailing omissions and omissions immediately before endnotes have
        # no further opinion body text to delimit. Internal topic headings
        # preserve a declared ellipsis.
        nonlocal pending_ellipsis
        pending_ellipsis = False

    for block in spec["blocks"]:
        kind = block["type"]

        if kind == "keep":
            start = _find(working, block["start"], cursor, "keep start")
            end = _find(working, block["end"], start, "keep end") + len(block["end"])
            join = _join_for(start)
            text = working[start:end]
            note_start = start + len(text) - len(text.lstrip())
            if any(note["definition"] == note_start and not note["remove"] for note in footnote_plan):
                drop_ellipsis()
            flush_ellipsis(join)
            role = block.get("role")
            kept.append(text)
            text = remove_source_footnotes(text, start, footnote_plan)
            if role in ("quote", "claim"):
                found = outer_quotation_marks(text)
                marks = text[found[0]] + text[found[1]] if found else ""
            if role == "quote":
                # Rule 27: a block quote carries no outer quotation marks.
                text, removed = lift_quotation(text)
                audit["quotations_lifted"].append(
                    {
                        "words": quote_word_count(text),
                        "marks_removed": removed,
                        "marks": marks,
                        "text": text.strip(),
                    }
                )
            elif role == "claim":
                # Casebooks print a claim set apart without the quotation marks
                # an opinion wraps it in; the same outermost pair comes off.
                text, removed = lift_quotation(text)
                audit["claim_quotes_lifted"].append(
                    {"marks_removed": removed, "marks": marks, "text": text.strip()}
                )
            # A role block always opens on its own line, even after an
            # inline omission; the ellipsis above keeps the natural join.
            _append(text, "para" if role else join, role)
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
                _append(opts.deletion_notice_text(spec, block), "para")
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
            flush_ellipsis("para")
            _append("#" * block["level"] + " " + block["text"], "para")
            last_real_end = cursor
            gap_open = False

        elif kind == "footnote":
            action = block["action"]
            if action == "drop":
                dropped_footnotes.add(block["label"])
            elif action == "renumber":
                renamed_footnotes[block["label"]] = block["new_label"]

    drop_ellipsis()
    markdown = _join_pieces(pieces, joins)
    # Figures are placed before footnote renumbering so their anchors are
    # matched against the text as it stands in the raw source.
    markdown = _place_figures(markdown, kept, figures)
    markdown = _renumber_footnotes(markdown, renamed_footnotes)
    # Last: anchors, fixes and figures above all resolve against raw text,
    # star markers included.
    audit["base_sha256"] = text_hash(markdown)
    (
        markdown, audit["star_pages_removed"], audit["star_pages_rejoined"]
    ) = strip_star_pages_with_joins(markdown)
    audit["edit_batches"] = list(getattr(audit["star_pages_removed"], "batches", []))
    audit["footnote_markers_removed"] = [entry["text"] for entry in footnote_plan if entry["remove"]]
    markdown, audit["citations_removed"] = strip_citations(
        markdown, spec.get("strip_citations", []), spec.get("cut_citations", []),
        string_cites=opts.string_cite_keep_first,
        citation_footnotes=(frozenset(renamed_footnotes.get(l, l) for l in source_labels)
                            if opts.drop_citation_only_footnotes else None),
    )
    audit["edit_batches"].extend(getattr(audit["citations_removed"], "batches", []))
    # After citation stripping, so a removed cite never leaves a stray pair.
    before_italics = markdown
    markdown, italics = italicize_citations(markdown, spec)
    audit["edit_batches"].append({"stage": "italic", "edits": emphasis_edits(before_italics, markdown)})
    audit["italicized"] = [e for e in italics if e["kind"] != "skipped"]
    audit["italics_skipped"] = [e for e in italics if e["kind"] == "skipped"]

    audit["retention"] = (
        audit["kept_chars"] / raw_chars if raw_chars else 0.0
    )
    audit["dropped_footnotes"] = sorted(dropped_footnotes)
    audit["markdown_sha256"] = text_hash(markdown)
    return AssembleResult(markdown, audit)
