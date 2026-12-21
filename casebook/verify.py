"""Mechanical checks. Spec section 8, items 1-6."""

from __future__ import annotations

import contextvars
import re
import json
from collections import Counter
from difflib import SequenceMatcher
from typing import NamedTuple

from casebook.assemble import (
    _FOOTNOTE_TAIL_RE,
    ROLE_FENCE_RE,
    _apply_fixes,
    AssembleResult,
    text_hash,
    _crosses_paragraph,
    _find,
    _join_pieces,
    _renumber_footnotes,
    assemble,
    figure_markdown,
    figure_anchor_in,
    lift_quotation,
    outer_quotation_marks,
    quote_word_count,
    source_footnote_labels,
    starts_footnote_block,
    strip_citations,
    strip_orphan_footnote_markers,
    strip_star_pages,
    wrap_role,
)
from casebook.typst.bindings import footnote_bindings
from casebook.render import (
    BOTTOM_MARGIN,
    LEFT_MARGIN,
    PAGE_HEIGHT,
    IMAGE_RE,
    PAGE_WIDTH,
    RIGHT_MARGIN,
    TOP_MARGIN,
    paired_emphasis_positions,
    parse_image_attrs,
    split_case_heading,
    split_part_heading,
)
from casebook.editorial import EditorialOptions, resolve
from casebook.italics import italicize_citations
from casebook.specs import SpecError, validate_spec

PLACEHOLDER_PATTERNS = (
    r"\bTODO\b", r"\bTBD\b", r"\bFIXME\b",
    r"\[missing\b", r"\bfill (?:this )?in\b", r"\bplaceholder\b",
)


class Finding(NamedTuple):
    check: str
    severity: str
    message: str


def _independent_fixes(raw: str, fixes: dict) -> tuple[str, list[dict]]:
    """Apply declared replacements independently using exact occurrence ranges."""
    applied = []
    for source, value in fixes.items():
        if not source:
            raise ValueError("empty source fix")
        replacement, expected = (value["to"], value["count"]) if isinstance(value, dict) else (value, 1)
        offsets = [m.start() for m in re.finditer(re.escape(source), raw)]
        if len(offsets) != expected:
            raise ValueError(f"declared fix {source!r} expected {expected} occurrences, found {len(offsets)}")
        pieces = []
        cursor = 0
        for offset in offsets:
            pieces.extend((raw[cursor:offset], replacement))
            cursor = offset + len(source)
        pieces.append(raw[cursor:])
        raw = "".join(pieces)
        applied.append({"source": source, "replacement": replacement, "count": expected,
                        "offsets": offsets})
    return raw, applied


def _independent_spans(spec: dict, working: str) -> list[dict]:
    """Resolve each anchored block by ordered exact source offsets."""
    spans = []
    cursor = 0
    for index, block in enumerate(spec["blocks"]):
        kind = block["type"]
        if kind not in ("keep", "omit"):
            continue
        start = working.find(block["start"], cursor)
        if start < 0:
            raise ValueError(f"{kind} start not found after {cursor}: {block['start']!r}")
        end = working.find(block["end"], start)
        if end < 0:
            raise ValueError(f"{kind} end not found after {start}: {block['end']!r}")
        end += len(block["end"])
        if start < cursor or end <= start:
            raise ValueError(f"invalid or overlapping anchor range at block {index}")
        if start > cursor:
            spans.append({"kind": "gap", "start": cursor, "end": start})
        spans.append({"kind": kind, "start": start, "end": end, "block": index})
        cursor = end
    if cursor < len(working):
        spans.append({"kind": "gap", "start": cursor, "end": len(working)})
    return spans


_MANUAL_CITE = (
    r"\d{1,4} (?:U\. ?S\.|S\. ?Ct\.|L\. ?Ed\.(?: ?2d)?|F\. ?(?:2d|3d|4th)|"
    r"U\. ?S\. ?P\. ?Q\.(?: ?2d)?|USPQ(?: ?2d)?|CCPA|C\.C\.P\.A\.|USLW|"
    r"How\.|Wall\.|Pet\.|Wheat\.|Cranch|Black|Dall\.|WL|LEXIS) (?:at )?\d+"
)
_MANUAL_CITE_PART = rf"(?:{_MANUAL_CITE}|(?:at )?\d+(?:[-–]\d+)?(?: n\. \d+)?|n\. \d+)"


def _valid_source_note_body(raw: str, start: int, end: int) -> bool:
    """A silent note-body cut must identify actual source footnote definitions.

    A bracketed claim-list item has the same superficial grammar as a note.
    Require each omitted definition to have an earlier attached reference
    and the cut to end at the next note boundary (or the end of the source).
    Official slip-opinion footnote strips have separate provider-specific
    page-header evidence.
    """
    text = raw[start:end].strip()
    if text.startswith("——————"):
        return (raw.startswith("(Slip Opinion) OCTOBER TERM,") and bool(re.search(
            r"(?:Cite as: \d+ U\. S\. _+ \(\d{4}\) \d+ Opinion of the Court|\d+ [A-Z’., &]+ v\. [A-Z’., &]+ GORSUCH, J\., dissenting)$", text)))
    definitions = list(re.finditer(r"(?m)^\[\^?(\d+|\*)\]:?[ \t]", raw))
    first = start + len(raw[start:end]) - len(raw[start:end].lstrip())
    included = [m for m in definitions if first <= m.start() < end]
    if not included or included[0].start() != first:
        return False
    # Every nonempty paragraph must itself begin an identified definition.
    # An unlabeled continuation could be court body text and requires an
    # expressly marked omission instead of silent source-apparatus status.
    if any(not re.match(r"\[\^?(?:\d+|\*)\]:?[ \t]", para.strip())
           for para in re.split(r"\n[ \t]*\n", text) if para.strip()):
        return False
    prefix = raw[:first].rstrip()
    if prefix.endswith(":"):
        return False  # ongoing claim, enumeration or quotation introduction
    next_definition = next((m.start() for m in definitions if m.start() >= end), len(raw))
    if raw[end:next_definition].strip():
        return False  # does not end on a source note boundary
    definition_offsets = {m.start() for m in definitions}
    for definition in included:
        label = definition.group(1)
        earlier = False
        for reference in re.finditer(rf"\[\^?{re.escape(label)}\](?!\()", raw[:definition.start()]):
            if reference.start() in definition_offsets:
                continue
            prior = raw[max(0, reference.start() - 20):reference.start()]
            if reference.group(0).startswith("[^") or (
                prior and not prior[-1].isspace() and not re.search(r"(?:\d+\.\d+|\bmc)$", prior, re.I)
            ):
                earlier = True
                break
        if not earlier:
            return False
    return True


def _valid_silent_category(category: str, text: str, raw: str, start: int, end: int, leading: bool) -> bool:
    """Recognizer for declared silent categories. Broad editorial claims
    about body prose are not sufficient to authorize its omission."""
    raw_start = start + len(raw[start:end]) - len(raw[start:end].lstrip())
    raw_end = end - (len(raw[start:end]) - len(raw[start:end].rstrip()))
    line_before = raw.rfind("\n", 0, raw_start) + 1
    line_after = raw.find("\n", raw_end)
    standalone = (not raw[line_before:raw_start].strip()
                  and not raw[raw_end:line_after if line_after >= 0 else len(raw)].strip())
    if category == "reporter-page-number":
        if re.fullmatch(r"\*{1,2}\d{1,5}", text):
            return standalone or not re.search(r"(?:\b[a-zA-Z]|[=+×÷*/]|\bclaims? \d+ (?:and|or))$", raw[:raw_start].rstrip())
        return standalone and bool(re.fullmatch(r"\d+", text))
    if category == "paragraph-number":
        return standalone and bool(re.fullmatch(r"\d+", text))
    if category == "footnote-reference":
        # The known unbracketed provider convention places a number after
        # a completed sentence, before a new paragraph/sentence, with an
        # ordered numeric note series under the source's APPENDIX heading.
        if not re.fullmatch(r"\d{1,3}", text):
            return False
        preceding = raw[:raw_start].rstrip()
        following = raw[raw_end:].lstrip()
        appendix = re.search(r"(?m)^APPENDIX\s*\n", raw[raw_end:])
        if not appendix or not re.search(r'[.!?][)\]”\"]*$', preceding) or not re.match(r"(?:[A-Z]|\*\d+)", following):
            return False
        notes = raw[raw_end + appendix.end():]
        labels = re.findall(r"(?m)^(\d{1,3})[ \t]*\n[ \t]*\n\S", notes)
        return labels[:2] == ["1", "2"] and text in labels
    if category == "footnote-body":
        return _valid_source_note_body(raw, start, end)
    if category == "parallel-citation":
        return bool(re.search(_MANUAL_CITE, text) and re.fullmatch(rf"[ ,]*{_MANUAL_CITE_PART}(?:[ ,]+{_MANUAL_CITE_PART})*\.?", text))
    if category == "judge-block":
        return bool(re.fullmatch(r"Before [A-Za-z.,'’ -]+, (?:Circuit|Chief|District) Judges?\.", text)
                    or re.fullmatch(r"MR\. JUSTICE [A-Z]+ took no part in the (?:consideration or )?decision of this case\.", text)
                    or re.fullmatch(r"Concurring in the result without opinion Circuit Judge [A-Z]+\.", text))
    if category == "source-statement":
        if text in ("NOTES", "[[Image here]]"):
            return True
        if re.fullmatch(r"The syllabus constitutes no part of the opinion of the Court but has been prepared by the Reporter of Decisions for the convenience of the reader\. See United States v\. Detroit Timber & Lumber Co\., [0-9A-Za-z., }]+\.", text):
            return True
        if re.fullmatch(r"Cite as:\s*\d+ U\. S\. _+\s*\(\d{4}\) \d+ Opinion of the Court NOTICE: This opinion is subject to formal revision before publication in the United States Reports\. Readers are requested to notify the Reporter of Decisions, Supreme Court of the United States, Washington, D\. C\. 20543, pio@supremecourt\.gov, of any typographical or other formal errors\.", text):
            return True
        return leading and text.startswith("(Slip Opinion) OCTOBER TERM,") and "Syllabus NOTE: Where it is feasible, a syllabus (headnote)" in text
    if category == "caption-citation":
        if not leading:
            return bool(re.fullmatch(r"(?:Cite as:\s*\d+ U\. S\. _+\s*\(\d{4}\) \d+ [A-Z, .]+, dissenting )?SUPREME COURT OF THE UNITED STATES _+ No\. [\d–-]+ _+ [A-Z ,.’'&-]+ v\. [A-Z ,.’'&-]+ ON WRIT OF CERTIORARI TO THE UNITED STATES COURT OF APPEALS FOR THE FEDERAL CIRCUIT \[[A-Za-z]+ \d+, \d{4}\]", text))
        return bool(re.search(_MANUAL_CITE, text) or re.search(r"(?:^|\n)(?:v\.|In re |Nos?\. |Supreme Court|United States (?:Court|Supreme)|Circuit Court|Argued |Decided )", text))
    if category == "counsel-block":
        return leading and bool(re.search(r"\b(?:argued(?: the cause)?(?: for| by)|on the brief|filed a brief|of counsel|for (?:the )?(?:appellants?|appellees?|petitioners?|respondents?|plaintiffs?|defendants?|amicus))\b", text, re.I))
    return False


def _check_source_ranges(spec: dict, working: str, spans: list[dict]) -> list[Finding]:
    """Classify every interval; require declarations for non-whitespace
    internal gaps, and surface pre/post-excerpt material for editorial review.
    """
    findings = []
    kept = [span for span in spans if span["kind"] == "keep"]
    if not kept:
        return findings
    first, last = kept[0]["start"], kept[-1]["end"]
    for span in spans:
        start, end = span["start"], span["end"]
        text = working[start:end].strip()
        interior = first <= start and end <= last
        if not text:
            continue
        if span["kind"] == "gap":
            severity = "error" if interior else "warning"
            check = "source-gap" if interior else "source-boundary"
            findings.append(Finding(check, severity, f"{spec['id']}: uncovered {'internal' if interior else 'boundary'} source interval {start}:{end}: {text[:100]!r}; declare an omit/keep span or review excerpt boundary"))
        elif span["kind"] == "omit":
            block = spec["blocks"][span["block"]]
            if block["notice"] != "none":
                continue
            category = block["category"]
            if not _valid_silent_category(category, text, working, start, end, end <= first):
                findings.append(Finding("silent-omission", "error", f"{spec['id']}: {category} cannot silently remove {text[:100]!r} at {start}:{end}"))
    return findings


def _independent_note_plan(working: str, spans: list[dict], spec: dict) -> tuple[list[dict], list[str]]:
    """Inspect the immutable fixed source, never the assembly's note ledger.

    A duplicate identifier is resolved only by matching ordered source
    occurrences to ordered definitions, or by proving every possible
    definition was cut. All other mixed/kept possibilities fail closed.
    """
    kept = [(e["start"], e["end"]) for e in spans if e["kind"] == "keep"]
    claims = [(e["start"], e["end"]) for e in spans if e["kind"] == "keep" and spec["blocks"][e["block"]].get("role") == "claim"]
    def is_kept(start: int, end: int) -> bool:
        return any(a <= start and end <= b for a, b in kept)
    definitions = {}
    references = {}
    for m in re.finditer(r"(?m)^\[\^?(\d+|\*)\]:?[ \t]", working):
        definitions.setdefault(m.group(1), []).append(m.start())
    all_defs = {offset for offsets in definitions.values() for offset in offsets}
    for m in re.finditer(r"\[\^?(\d+|\*)\](?!\()", working):
        label = m.group(1)
        if label not in definitions or m.start() in all_defs:
            continue
        prefix = working[:m.start()]
        if not m.group(0).startswith("[^"):
            if any(a <= m.start() < b for a, b in claims):
                continue
            if not prefix or prefix[-1].isspace() or re.search(r"(?:\d+\.\d+|\bmc)$", prefix[-20:], re.I):
                continue
        references.setdefault(label, []).append(m)
    results = []
    errors = []
    for label, refs in references.items():
        defs = definitions[label]
        if len(defs) == 1:
            pairs = [defs[0]] * len(refs)
        elif len(defs) == len(refs):
            pairs = defs
        elif not any(is_kept(offset, offset + 1) for offset in defs):
            pairs = [None] * len(refs)
        else:
            if any(is_kept(m.start(), m.end()) for m in refs):
                errors.append(f"ambiguous [{label}] source footnote identity; {len(defs)} definitions, {len(refs)} references")
            continue
        for m, linked in zip(refs, pairs):
            if not is_kept(m.start(), m.end()):
                continue
            if linked is not None and len(defs) > 1 and m.start() >= linked:
                errors.append(f"[{label}] source reference at {m.start()} follows its proposed definition at {linked}")
            results.append({"label": label, "start": m.start(), "end": m.end(),
                            "definition": linked, "definitions": defs,
                            "remove": linked is None or not is_kept(linked, linked + 1),
                            "text": m.group(0)})
    return sorted(results, key=lambda item: item["start"]), errors


def _independent_note_cuts(text: str, offset: int, plan: list[dict]) -> str:
    cuts = []
    for note in plan:
        a, b = note["start"] - offset, note["end"] - offset
        if note["remove"] and 0 <= a < b <= len(text):
            if text[a:b] != note["text"]:
                raise ValueError("footnote marker differs from raw source")
            if a and text[a - 1].isspace() and b < len(text) and text[b] in " \t":
                b += 1
            elif a and text[a - 1] in " \t" and (b == len(text) or not text[b].isalnum()):
                a -= 1
            cuts.append((a, b))
    for a, b in reversed(cuts):
        text = text[:a] + text[b:]
    return text


def _independent_join(pieces: list[str], joins: list[str]) -> str:
    sections = []
    for index, piece in enumerate(pieces):
        if not piece.strip():
            continue
        if sections:
            sections.append(" " if index and joins[index - 1] == "inline" else "\n\n")
        sections.append(piece.strip())
    return "".join(sections)


def _expected_markdown(spec: dict, raw: str, opts: EditorialOptions | None = None, *,
                       transform: bool = True) -> str:
    """Independently re-derive the markdown the spec entails from raw text.

    Mirrors assemble()'s block walk, but is a separate implementation so the
    provenance check does not trust assemble's own bookkeeping (its audit
    dict). It resolves declared fixes, source intervals, source note
    identities, ordered joins and figures independently. With transform=False
    it yields the pre-formatting text for validation and exact ledger replay.
    With transform=True it also makes a comparison using the formatting
    helpers, a supplemental deterministic check.
    """
    if opts is None:
        opts = resolve().for_case(spec)
    working, _ = _independent_fixes(raw, spec.get("fixes", {}))
    source_labels = source_footnote_labels(working)
    spans = _independent_spans(spec, working)
    anchored = {span["block"]: span for span in spans if span["kind"] != "gap"}
    footnote_plan, _ = _independent_note_plan(working, spans, spec)
    pieces: list[str] = []
    joins: list[str] = []  # joins[i] is the join before pieces[i + 1]: "para" or "inline"
    renamed_footnotes: dict[str, str] = {}
    kept: list[str] = []
    figures: list[dict] = []
    cursor = 0
    pending_ellipsis = False
    # Same gap bookkeeping as assemble()'s walk, re-derived here rather than
    # imported: `last_real_end` is the raw offset right after the last real
    # piece; `gap_open` is True once an omit block has intervened since
    # then. The join before the next real piece (and the ellipsis, if any,
    # that precedes it) is decided lazily from working[last_real_end:point]
    # -- the true omitted span, declared omit ranges plus any connective
    # whitespace between blocks -- so a whole dropped paragraph is caught
    # even though no single omit block's own start/end pair spans the blank
    # lines on both sides of it.
    last_real_end = 0
    gap_open = False
    after_role = False  # last piece is a role fence block: next starts a paragraph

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

    for index, block in enumerate(spec["blocks"]):
        kind = block["type"]

        if kind == "keep":
            start, end = anchored[index]["start"], anchored[index]["end"]
            join = _join_for(start)
            original = working[start:end]
            start_trimmed = start + len(original) - len(original.lstrip())
            # Only an actual source definition linked to an attached
            # retained reference can terminate the body-excerpt notice.
            if any(note["definition"] == start_trimmed and not note["remove"] for note in footnote_plan):
                pending_ellipsis = False  # no ellipsis before the notes
            flush_ellipsis(join)
            role = block.get("role")
            text = working[start:end]
            kept.append(text)
            text = _independent_note_cuts(text, start, footnote_plan)
            if role in ("quote", "claim"):
                text, _ = lift_quotation(text)
            _append(text, "para" if role else join, role)
            cursor = end
            last_real_end = end
            gap_open = False

        elif kind == "omit":
            start, end = anchored[index]["start"], anchored[index]["end"]
            notice = block["notice"]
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
            figures.append(block)

        elif kind == "insert":
            join = _join_for(cursor)
            flush_ellipsis(join)
            cls, text = block["class"], block["text"]
            _append(f"[{text}]" if cls == "editorial" else text, join)
            last_real_end = cursor
            gap_open = False

        elif kind == "heading":
            flush_ellipsis("para")
            _append("#" * block["level"] + " " + block["text"], "para")
            last_real_end = cursor
            gap_open = False

        elif kind == "footnote":
            if block["action"] == "renumber":
                renamed_footnotes[block["label"]] = block["new_label"]

    # No ellipsis as the excerpt's last block: a pending one is dropped.
    markdown = _independent_join(pieces, joins)
    markdown = _expected_with_figures(markdown, kept, figures)
    markdown = _renumber_footnotes(markdown, renamed_footnotes)
    # Companion rule 20, in assemble()'s order: last, after every anchor and
    # figure has resolved against the raw text.
    if not transform:
        return markdown
    markdown, _ = strip_star_pages(markdown)
    renamed_labels = frozenset(renamed_footnotes.get(l, l) for l in source_labels)
    markdown, _ = strip_citations(markdown, spec.get("strip_citations", []), spec.get("cut_citations", []),
                                  string_cites=opts.string_cite_keep_first,
                                  citation_footnotes=renamed_labels if opts.drop_citation_only_footnotes else None)
    markdown, _ = italicize_citations(markdown, spec)
    return markdown


def _expected_with_figures(markdown: str, kept: list[str], figures: list[dict]) -> str:
    """Re-derive figure placement by paragraph index rather than by offset
    splicing (assemble's method): the anchor's end falls in paragraph N of
    the markdown, and the figure follows paragraph N. Anchor-count rules
    are assemble's to enforce -- it raises before verify could get here --
    so a violation is reported here only as a mismatch, never silently
    resolved."""
    segments = markdown.split("\n\n")
    after: dict[int, list[str]] = {}
    for block in figures:
        anchor = block["after"]
        if sum(t.count(anchor) for t in kept) != 1:
            continue
        anchor = figure_anchor_in(markdown, anchor)
        if markdown.count(anchor) != 1:
            continue
        end = markdown.index(anchor) + len(anchor)
        after.setdefault(markdown[:end].count("\n\n"), []).append(figure_markdown(block))
    out: list[str] = []
    for i, segment in enumerate(segments):
        out.append(segment)
        out.extend(after.get(i, []))
    return "\n\n".join(out)


def _first_mismatch(expected: str, actual: str) -> tuple[int, str, str] | None:
    """Return (segment index, expected segment, actual segment) of the first
    "\\n\\n"-delimited segment where expected and actual diverge, or None if
    they match. Segments beyond the shorter side compare against "" so a
    length mismatch is reported at the first extra/missing segment."""
    exp_segments = expected.split("\n\n")
    act_segments = actual.split("\n\n")
    for i in range(max(len(exp_segments), len(act_segments))):
        e = exp_segments[i] if i < len(exp_segments) else ""
        a = act_segments[i] if i < len(act_segments) else ""
        if e != a:
            return i, e, a
    return None


def _lint_citation_policy(spec: dict, markdown: str) -> list[Finding]:
    """Report retained candidate record/database locators for rule 25 review.

    A warning identifies source context requiring an editor's classification;
    it does not authorize another deletion. An unresolved official reporter
    page can legitimately require a slip locator.
    """
    patterns = (
        ("record", r"(?<![\w.])(?:J\.\s?A\.\s*|Joint Appendix |(?:Supp\. )?App\. (?:to Pet\. for Cert\. )?(?:at )?)\d+"),
        ("pins", r"(?:\bat |\b(?:WL|LEXIS)\s+\d+\s*,\s*)\*\d+(?:[-–]\*?\d+)?|[Ss]lip [Oo]p\.,? at \d+"),
        ("record", r"(?<![\w.\u2019'-])(?:[A-Z][A-Za-z\u2019'\-]*\.? ){1,3}(?:Br\.|Brief) (?:at )?\d+|\bBrief (?:for|of) [^.;()]{1,80}?\d+|Tr\. of Oral Arg\. \d+|Oral Arg(?:ument|\.) at \d"),
        ("parallel", r"\b\d+ (?:U\. ?S\.|F\. ?(?:2d|3d|4th)|How\.|Pet\.)[,]? (?:at )?\d+(?:[-–]\d+)?(?: *, ?(?:\d+(?:[-–]\d+)?|n\. \d+))* *[,;] *\d+ (?:S\. ?Ct\.|L\. ?Ed\.|USPQ|U\. ?S\. ?P\. ?Q\.)"),
    )
    findings = []
    for kind, pattern in patterns:
        for match in re.finditer(pattern, markdown):
            findings.append(Finding("citation-policy", "warning", f"{spec['id']}: remaining {kind} locator candidate {match.group(0)!r}; review rule 25 and preserve any necessary authority identifier"))
    return findings


# What ends an "Id." chain back to a removed brief: any other citation.
_BRIEF_ID_STOP = (
    r"\b\d{1,4} (?:U\. ?S\.|F\.|S\. ?Ct\.|F\. ?Supp|USPQ|Fed\. ?(?:Cl|Appx))|J\.\s?A\.|\bv\. |\u00a7|\bcol\.|\bFig\.|"
)
# Any "Id."/"Ibid." short form, sentence-initial or not, emphasis or not.
# "Id. at col. 5" names a patent, not a brief, and is left alone.
_ANY_ID_RE = re.compile(r"(?<![A-Za-z])\*?(?:[Ii]d|[Ii]bid)\*? ?\.(?!\*?,? (?:at )?col\.)")
_FIGURE_MD_RE = re.compile(r"!\[[^\]\n]*\]\([^)\n]*\)(?:\{[^}\n]*\})?")
_DECLARED_ID_RE = re.compile(r"[;,\s]*(?:(?:[Ss]ee|[Cc]f\.),? (?:also )?(?:e\.g\., )?)?(?:[Ii]d|[Ii]bid)\.")
# A declared Id. pinned only to appendix pages ("Id., at 42a", "see id., at
# 78a-86a") can mean nothing but the appendix, so it needs no antecedent.
_APPENDIX_ID_RE = re.compile(
    r"[;,\s]*(?:(?:[Ss]ee|[Cc]f\.),? (?:also )?(?:e\.g\., )?)?[Ii]d\.,? at "
    r"\d+a(?:[-\u2013]\d+a)?(?:, \d+a(?:[-\u2013]\d+a)?)*[.,;]?\s*$")


def _lint_brief_ids(spec: dict, result: AssembleResult, base: str | None = None) -> list[Finding]:
    """Warn on each "Id." that may refer back to a removed party-brief cite,
    and on each declared Id. cut with no removed brief before it.

    Text alone cannot tell which authority an "Id." means, so the editor
    reads each one and, where it refers to the brief, lists it in the
    spec's cut_citations; a leftover "Id." would otherwise point at the
    wrong authority. The search starts where the brief was removed, found
    through the edit ledger, and stops at the next other authority. A
    declared Id. cut is checked the other way: some removed locator (a
    record or brief cite) must come before it with no authority between.
    """
    if base is None:
        return []
    findings, seen = [], set()
    sites, declared_ids = _replay_sites(result, base)
    md = result.markdown
    stop_re = re.compile(_BRIEF_ID_STOP + _CITE_BRIEF)
    for at in sites:
        window = md[at:at + 2500]
        stop = stop_re.search(window.replace("*", " "))
        limit = stop.start() if stop else len(window)
        for m in _ANY_ID_RE.finditer(window):
            if m.start() >= limit:
                break
            pos = at + m.start()
            if pos in seen:
                continue
            seen.add(pos)
            findings.append(Finding("brief-id", "warning", f"{spec['id']}: 'Id.' after a removed brief cite may refer to the brief; if so, list it in cut_citations. Context: ...{md[max(0, pos - 80):pos + 30]}..."))
    for cut_at, brief_at, text in declared_ids:
        # A figure's credit line ("U.S. Patent No. 5,337,753, Fig. 1") is
        # not an authority the Id. could mean.
        between = _FIGURE_MD_RE.sub(lambda m: " " * len(m.group(0)), text[brief_at:cut_at]) if brief_at >= 0 else ""
        if brief_at < 0 or cut_at - brief_at > 2500 or stop_re.search(between):
            findings.append(Finding("declared-id", "warning", f"{spec['id']}: declared cut of an Id. with no removed record or brief cite before it; check it does not refer to a court authority. Context: ...{text[max(0, cut_at - 100):cut_at + 30]}..."))
    return findings


def _replay_sites(result: AssembleResult, base: str) -> tuple[list[int], list[tuple[int, int, str]]]:
    """Replay the ledger from `base`, carrying removed-citation positions to
    the final text (see _lint_brief_ids).

    Returns the final offsets just after each removed brief cite, and for
    each declared Id./Ibid. cut its offset in the text it was cut from, the
    offset there of the nearest earlier removed record or brief locator (-1
    if none) and that text. Assumes a ledger that _verify_edit_batches has
    accepted; a bad one yields no sites."""
    briefs: list[int] = []
    locators: list[int] = []
    declared_ids: list[tuple[int, int, str]] = []
    current = base
    for batch in result.audit.get("edit_batches", []):
        stage, edits = batch.get("stage"), batch.get("edits", [])
        if stage == "declared":
            # An earlier declared cut in the same batch is an antecedent too:
            # "App. 41 ... Id., at 61 ... Ibid." goes as one chain.
            chain: list[int] = []
            for edit in edits:
                if _DECLARED_ID_RE.match(edit["old"]) and not _APPENDIX_ID_RE.match(edit["old"]):
                    prior = [p for p in locators + chain if p <= edit["start"]]
                    declared_ids.append((edit["start"], max(prior) if prior else -1, current))
                chain.append(edit["end"])

        def move(points):
            return [p + sum(len(e["new"]) - (e["end"] - e["start"]) for e in edits if e["end"] <= p)
                    for p in points]
        briefs, locators = move(briefs), move(locators)
        shift, pieces, cursor = 0, [], 0
        for edit in edits:
            if current[edit["start"]:edit["end"]] != edit["old"]:
                return [], []
            at = edit["start"] + shift + len(edit["new"])
            if stage in ("record", "declared"):
                locators.append(at)
                if stage == "declared" or re.search(_CITE_BRIEF, edit["old"]):
                    briefs.append(at)
            shift += len(edit["new"]) - (edit["end"] - edit["start"])
            pieces.extend((current[cursor:edit["start"]], edit["new"]))
            cursor = edit["end"]
        pieces.append(current[cursor:])
        current = "".join(pieces)
        briefs, locators = sorted(set(briefs)), sorted(set(locators))
    return briefs, declared_ids


def verify_case(spec: dict, raw: str, candidate: AssembleResult | None = None,
                options: EditorialOptions | None = None) -> list[Finding]:
    """Verify one case's candidate against its spec and raw text under
    `options` (as for assemble(): book and part options, the spec's own
    block applied on top; None means the neutral defaults)."""
    findings: list[Finding] = []

    # 1. Schema validation.
    try:
        validate_spec(spec)
    except SpecError as exc:
        return [Finding("schema", "error", str(exc))]

    base_options = options if options is not None else resolve()
    opts = base_options.for_case(spec)
    result = candidate if candidate is not None else assemble(spec, raw, base_options)
    try:
        working, fixes = _independent_fixes(raw, spec.get("fixes", {}))
        spans = _independent_spans(spec, working)
    except ValueError as exc:
        return [Finding("provenance", "error", str(exc))]
    findings.extend(_check_source_ranges(spec, working, spans))
    checks = {
        "raw_sha256": text_hash(raw), "fixed_sha256": text_hash(working),
        "spec_sha256": text_hash(json.dumps(spec, sort_keys=True, ensure_ascii=False)),
        "markdown_sha256": text_hash(result.markdown), "fixes": fixes, "spans": spans,
        "editorial": opts.text_options(),
    }
    for key, expected_value in checks.items():
        if result.audit.get(key) != expected_value:
            findings.append(Finding("provenance-audit", "error", f"{spec['id']}: {key} does not match the independently checked source/candidate"))
    footnotes, problems = _independent_note_plan(working, spans, spec)
    if result.audit.get("footnote_plan") != footnotes:
        findings.append(Finding("provenance-audit", "error", f"{spec['id']}: source footnote plan differs from independent source ranges"))
    for problem in problems:
        findings.append(Finding("footnote-integrity", "error", f"{spec['id']}: {problem}"))
    for index, block in enumerate(spec["blocks"]):
        if block["type"] != "insert":
            continue
        cls, text = block["class"], block.get("text", "")
        if cls == "deletion-notice" and not re.fullmatch(r"\[[^\[\]\n]+(?:omitted|deleted)[^\[\]\n]*\]", text, re.I):
            findings.append(Finding("authored-insert", "error", f"{spec['id']}: a deletion notice must be bracketed and identify the omission"))
        elif cls == "star-page" and not re.fullmatch(r"\*{1,2}\d{1,5}", text.strip()):
            findings.append(Finding("authored-insert", "error", f"{spec['id']}: invalid inserted star page"))
        elif cls == "source-table":
            rows = text.splitlines()
            context = spec["blocks"][max(0, index - 2):index]
            table_ok = (len(rows) >= 3 and all(row.startswith("|") and row.endswith("|") for row in rows)
                        and len({row.count("|") for row in rows}) == 1
                        and bool(re.fullmatch(r"\|(?:\s*:?-+:?\s*\|)+", rows[1])))
            disclosure = (len(context) == 2 and context[0]["type"] == "omit"
                          and context[1]["type"] == "insert" and context[1].get("class") == "editorial")
            if not table_ok or not disclosure:
                findings.append(Finding("authored-insert", "error", f"{spec['id']}: a source-table must have rectangular Markdown rows, an adjacent raw omission and a bracketed editorial explanation"))
        elif cls == "heading" and not text.startswith("#"):
            findings.append(Finding("authored-insert", "error", f"{spec['id']}: inserted heading must use heading markup"))

    # 0. Fix visibility. `fixes` is the one channel in a spec that rewrites
    #    source text before extraction, and it is structurally invisible to
    #    the provenance check below: `_expected_markdown` applies the very
    #    same fixes when re-deriving its expectation, so a fix that reverses
    #    a holding produces an expectation that agrees with the output. The
    #    schema caps a fix at 40 characters so it cannot carry a sentence;
    #    this reports every one that remains, quoting both sides, so the
    #    rewrite lands in the operator's report instead of a discarded audit
    #    dict. Read from the spec directly (never from `result.audit`) so
    #    the report does not depend on assemble's own bookkeeping.
    for source, replacement in spec.get("fixes", {}).items():
        findings.append(
            Finding(
                "fix-applied",
                "info",
                f"raw text was rewritten before extraction ({raw.count(source)}x): "
                f"{source!r} -> {replacement!r}",
            )
        )

    # Judge title: 'auto' that cannot place the court falls back to
    # 'Justice'; say so where a deletion notice prints it.
    if any(b.get("notice") == "deletion-notice" for b in spec["blocks"]):
        _title, warning = opts.judge_title_resolved(spec)
        if warning:
            findings.append(Finding("judge-title", "warning", warning))

    # 3. Anchor uniqueness.
    for block in spec["blocks"]:
        anchor = block.get("start")
        if anchor and raw.count(anchor) > 1:
            findings.append(
                Finding(
                    "anchor-uniqueness",
                    "warning",
                    f"start anchor {anchor!r} occurs {raw.count(anchor)} times; "
                    f"extraction takes the first occurrence",
                )
            )

    # 2. Provenance: independently re-derive what the spec entails from the
    #    spec and raw text alone (never from assemble's audit), and compare
    #    that expectation against the actual assembled markdown.
    expected = _expected_markdown(spec, raw, opts)
    mismatch = _first_mismatch(expected, result.markdown)
    if mismatch is not None:
        idx, expected_segment, actual_segment = mismatch
        findings.append(
            Finding(
                "provenance",
                "error",
                f"segment {idx} does not match the spec-derived expectation: "
                f"expected {expected_segment[:160]!r}, found {actual_segment[:160]!r}",
            )
        )

    # 6. Footnote reference integrity. Dropped labels are re-derived from
    #    the spec directly, not read from assemble's audit -- a buggy or
    #    corrupted assemble that under-reports a dropped label must not
    #    cause this check to miss a dangling reference.
    dropped = {
        b["label"] for b in spec["blocks"]
        if b.get("type") == "footnote" and b.get("action") == "drop"
    }
    referenced = set(re.findall(r"\[\^([^\]]+)\]", result.markdown))
    for label in sorted(dropped & referenced):
        findings.append(
            Finding(
                "footnote-integrity",
                "error",
                f"footnote [^{label}] was dropped but kept text still "
                f"references it",
            )
        )

    # 2b. Raw trace: independent of every removal helper (Rex Major 1).
    base_text = _expected_markdown(spec, raw, opts, transform=False)
    renames = {b["label"]: b["new_label"] for b in spec["blocks"]
               if b["type"] == "footnote" and b["action"] == "renumber"}
    note_labels = frozenset(renames.get(l, l) for l in source_footnote_labels(working))
    findings.extend(_verify_edit_batches(spec, base_text, result, opts, note_labels))
    findings.extend(_lint_unlogged_changes(spec, raw, result.markdown, result.audit, opts))

    # Star-page rejoins (rule 20): every one is listed, since a join can
    # also glue the halves of a word a page break split ("disclo sure").
    for join in result.audit.get("star_pages_rejoined", []):
        findings.append(Finding(
            "star-join", "warning",
            f"{spec['id']}: star page {join['marker']} removed and the lines "
            f"around it joined: ...{join['before']!r} + {join['after']!r}...; "
            f"check the join is one sentence and no word was split",
        ))

    # 7. Lint (warnings only): back-references whose antecedent was cut
    #    (rule 22) and caption material kept before the judge line (rule 26).
    findings.extend(_lint_back_references(spec, raw))
    findings.extend(_lint_role_spans(spec, raw))
    findings.extend(_lint_caption_before_judge(spec, result.markdown, opts.omission_mark))
    findings.extend(_lint_quotations(result.markdown, spec["id"], opts.block_quote_min_words))
    findings.extend(_lint_citation_policy(spec, result.markdown))
    findings.extend(_lint_brief_ids(spec, result, base_text))

    return findings


# --- independent raw trace (Rex Major 1) ------------------------------------
#
# `_expected_markdown` mirrors assemble's walk and calls the same removal
# helpers, so a helper that deletes a word deletes it on both sides and the
# comparison passes. This check does not call any of them. It takes the raw
# text of each kept span (after declared fixes), diffs it against the
# assembled case token by token, and requires every deleted token to be
# accounted for by a valid audit removal entry (star page, footnote marker,
# stripped citation's exact text, lifted quotation mark) and every added
# token by an insert, heading, notice, ellipsis, role fence, figure line, a
# citation removal's recorded replacement, or a `*` of a logged italic span.
# Whitespace is not a token, so joins and spacing are free. What is left is
# an `unlogged-change` error: text changed that no log explains.
# Entries are validated by class first (`_validate_removals`); the trace
# still accounts by count, not position, and ignores whitespace.

# A star page is one token, so it can never align with an italic `*`;
# letters and digits split ("*2355id." is a page glued to "id.").
_TRACE_TOKEN_RE = re.compile(r"\*{1,2}\d+|[^\W\d_]+|\d+|_|[^\w\s]")


def _trace_tokens(text: str) -> list[str]:
    return _TRACE_TOKEN_RE.findall(text)


# --- audit-entry validation ---------------------------------------------------
#
# The trace trusts the removal log, and the regex that removes text also
# writes the log, so a greedy pattern that eats prose logs the prose as
# "removed" and the trace balances. Each entry is therefore checked against
# its class before it earns any allowance. An entry that fails earns none
# and is reported as an `invalid-removal` error.

_STAR_ENTRY_RE = re.compile(r"\*{1,2}\d{1,5}")
_FN_ENTRY_RE = re.compile(r"\[\^?(?:\d{1,4}|\*{1,3})\]")
_QUOTE_MARKS = frozenset("\u201c\u201d\u2018\u2019\"'")
# A citation removal is screened positively: its text must tokenize fully
# into the citation grammar below, or it is `invalid-removal`. The pieces
# are record anchors, reporter cites, star and slip pins, signals,
# separators, and parentheticals allowed only in the exact shapes found in
# the corpus. A new kind of record parenthetical is added here on purpose,
# never by loosening a word list.
_CITE_NUM = r"\d+(?::\d+)?(?:[-\u2013]\d+(?::\d+)?)?"
# An appendix page in the Supreme Court's form, "45a" or "285a-298a": the
# "a" names a page of the petition appendix, so it marks a record cite.
_CITE_APP_PAGE = r"\d+a(?:[-\u2013]\d+a)?(?!\w)"
# A page of a docketed appendix: "pp. A-1904 to A-1906", "p. 64a", "pp. 483-484".
_CITE_DOCKET_PAGE = r"(?:A-?)?\d+a?"
_CITE_ANCHOR = (
    rf"(?:J\.\s?A\.\s?{_CITE_NUM}|JA\s?{_CITE_NUM}"
    rf"|Joint Appendix (?:\((?:\u201cJ\.?A\.?\u201d|\"J\.?A\.?\")\) )?{_CITE_NUM}"
    rf"|(?:(?:\d+ )?(?:Supp\. |Supplemental )?App\. (?:to Pet\. for Cert\. )?(?:at )?)(?:{_CITE_APP_PAGE}|{_CITE_NUM}a?)"
    # The appendix to a party's brief: "App. to Brief for Respondent 49".
    rf"|App\. to (?:Reply )?Brief for (?:[A-Z][\w.&\u2019'-]*,? ){{1,4}}(?:as Amic(?:us|i) Curiae )?(?:{_CITE_APP_PAGE}|{_CITE_NUM}a?)"
    # An appendix filed in another docket: "App. in No. 2009-1099 etc. (CA
    # Fed.), pp. A-1904 to A-1906", "App. to Pet. for Cert. in No. 14-1513, p. 64a".
    rf"|App\. (?:to Pet\. for Cert\. )?in No\. \d+-\d+(?: etc\.)?(?: \((?:CA ?[\w.]+|Fed\. Cir\.)\))?, "
    rf"pp?\. {_CITE_DOCKET_PAGE}(?:(?:[-\u2013]| to ){_CITE_DOCKET_PAGE})?(?!\w)"
    # A supplemental appendix: "S.A. 961–80", "Supp. App. SA11-SA19".
    rf"|S\.\s?A\.\s?{_CITE_NUM}|Supp\. App\. SA\d+(?:[-\u2013](?:SA)?\d+)?"
    rf"|R\., pp?\. {_CITE_NUM}"
    rf"|(?:PTX|DTX|JTX|PX|DX|Ex\.) ?{_CITE_NUM}|A{_CITE_NUM})"
)
# A blank volume or page in a cite not yet paged ("607 U.S. —, —", "— S.Ct. —").
_CITE_BLANK = r"(?:\u2014|\u2013|-{1,4}|_{2,})(?: ?[-\u2013] ?(?:\u2014|\u2013|-{1,4}|_{2,}))?"
_CITE_REPORTER = (
    rf"(?:\d{{1,4}}|{_CITE_BLANK}) (?:S\.\s?Ct\.|L\.\s?Ed\.(?:\s?2d)?|U\.\s?S\.\s?P\.\s?Q\.(?:\s?2d)?"
    rf"|USPQ(?:\s?2d)?|Ct\.\s?Cl\.),? (?:at )?(?:{_CITE_NUM}|{_CITE_BLANK})"
)
# A U.S. Reports cite with a blank page, removed as parallel only directly
# before the S. Ct. cite that replaces it (_verify_edit_batches checks that).
_CITE_BLANK_OFFICIAL = rf"(?:\d{{1,4}}|{_CITE_BLANK}) U\.\s?S\.,? (?:at )?{_CITE_BLANK}"
_CITE_STAR = r"\*\d+(?:[-\u2013]\*?\d+)?"
# A party-brief cite or oral-argument locator, with the alteration note that
# may go with it (assemble's _BRIEF). Its own token kind, so the note is
# admitted only directly after one.
_CITE_BRIEF_PAGES = r"(?:at )?\d+(?:[-\u2013]\d+)?(?:, \d+(?:[-\u2013]\d+)?)*"
_CITE_BRIEF = (
    rf"(?:(?<![\w.\u2019'-])(?:[A-Z][A-Za-z\u2019'\-]*\.? ){{1,3}}(?:Br\.|Brief)(?: on [A-Z][a-z]+(?: [A-Z][a-z]+){{0,3}})? {_CITE_BRIEF_PAGES}"
    rf"|(?<![\w.])(?:Reply )?Brief (?:for|of) (?:(?:[A-Z][\w.&\u2019'-]*|et al\.|of|and|the|for),? )+?"
    rf"(?:as Amic(?:us|i) Curiae )?{_CITE_BRIEF_PAGES}(?: \((?:[A-Z][\w\u2019'-]* )?Brief ?\))?"
    rf"|Tr\. of Oral Arg\. {_CITE_BRIEF_PAGES}"
    r"|Oral Arg(?:ument|\.) at \d+:\d+(?:[-\u2013]\d+:\d+)?)"
)
_CITE_TOKENS: list[tuple[str, re.Pattern]] = [(kind, re.compile(rx)) for kind, rx in (
    ("space", r"\s+"),
    ("quote-lead", r",[\u201d\"]"),  # comma-quote form; position 0 only
    # Parentheticals, whole, in the shapes the corpus has.
    ("paren-cite", rf"\((?:quoting|citing) {_CITE_ANCHOR}(?:, {_CITE_NUM})*\)"),
    # An exhibit number alone in parentheses: "memo (PX 58), and".
    ("paren-cite", r"\((?:PTX|DTX|JTX|PX|DX) ?\d+\)"),
    ("paren", rf"\((?:at _{{2,}} ?)?[Ss]lip [Oo]p\.,? at {_CITE_NUM}\)"),
    ("brief", _CITE_BRIEF),
    # A lower-court brief cited by docket, page and note (accepted only in
    # declared cuts, which assemble never makes on its own).
    ("brief", r"(?:En Banc )?(?:Response |Reply |Opening )?Brief for [A-Z][\w-]*(?: [A-Z][\w-]*)* "
              r"in No\. \d+-\d+ \((?:CA ?[\w.]+|Fed\. Cir\.)\) p\. \d+(?:, n\. \d+)?"),
    # A district-court brief cited by exhibit, case and ECF number (declared
    # cuts only): "GoPro's Responsive Claim Construction Br. at Exs. J, K,
    # Contour IP Holding, LLC v. GoPro, Inc., No. 3:17-cv-04738-WHO (N.D.
    # Cal. May 18, 2018), ECF No. 235".
    ("brief", r"(?:[A-Z][A-Za-z\u2019'\-]*\.? ){1,5}(?:Br\.|Brief) at Exs?\. [A-Z](?:, [A-Z])*, "
              r"[A-Z][^()]{0,120}? v\. [^()]{0,120}?, No\. [\w:-]+ "
              r"\([A-Z][\w. ]{1,20} [A-Z][a-z]{2}\.? \d{1,2}, \d{4}\), ECF No\. \d+"),
    ("paren-alt", r"\((?:(?:alterations?|emphasis) (?:in original|added|deleted)|(?:internal )?quotation marks omitted|citations? omitted)\)"),
    ("cite", _CITE_REPORTER),
    ("cite", _CITE_BLANK_OFFICIAL),
    ("cite", _CITE_ANCHOR),
    ("idref", r"(?:[Ii]d|[Ii]bid)\.,?"),
    ("cite", rf"(?:at )?{_CITE_STAR}(?:, {_CITE_STAR})*(?:(?: &)? nn?\. ?{_CITE_NUM})?"),
    ("cite", rf"(?:at _{{2,}} ?)?[Ss]lip [Oo]p\.,? at {_CITE_NUM}"),
    ("pin", r"at \u00b6 ?\d+(?:[-\u2013]\d+)?"),
    ("pin", r"at \d+:\d+(?:[-\u2013]\d+(?::\d+)?)?"),
    ("pin", rf"at {_CITE_APP_PAGE}"),
    ("pin", r"ll?\. \d+(?:[-\u2013]\d+)?"),
    ("pin", r"at _{2,}"),
    ("pin", r"at \d+(?:[-\u2013]\d+)?"),
    ("signal", r"[Ss]ee, e\.g\.,(?=\s)"),
    ("signal", r"(?:[Ss]ee also|[Ss]ee|[Cc]f\.|e\.g\.,?|[Aa]ccord|supra)(?=\s)"),
    ("pin", r"nn?\. ?\d+(?:[-\u2013]\d+)?"),
    ("number", _CITE_APP_PAGE),
    ("number", _CITE_NUM),
    ("number", _CITE_BLANK),
    ("sep", r"[,;]"),
    ("end", r"\."),
)]


_BRIEF_URL_RE = re.compile(r" ?https?://[^\s;]+(?: [^\s;]*[/?=][^\s;]*)*")
_BALANCED_PAREN_RE = re.compile(r"\((?:[^()]|\([^()]*\))*\)")


def _cite_grammar_problem(text: str, comma_quote: bool, brief_paren: bool = False) -> str | None:
    """None if `text` is wholly citation grammar, else what is wrong.

    `brief_paren` admits one parenthetical of any content directly after a
    brief cite. Only an editor's declared cut sets it: the editor has read
    the parenthetical, and it must still hang on a brief cite.
    """
    if brief_paren:
        # A declared cut may end on the next cite's signal ("...; see also"),
        # leaving the sentence's own "See" to introduce that cite.
        text = re.sub(r"; (?:[Ss]ee also|[Ss]ee|[Cc]f\.)$", ";", text)
    pos, kinds = 0, []  # kinds: significant tokens so far
    saw_cite = False
    last_brief = ""
    while pos < len(text):
        if brief_paren and kinds and kinds[-1] == "brief" and re.match(r"(?:Oral Arg|Tr\. of Oral)", last_brief):
            # The recording link an oral-argument cite gives, even one the
            # source breaks with a space; each later piece must look like URL.
            m = _BRIEF_URL_RE.match(text, pos)
            if m:
                kinds.append("url")
                pos = m.end()
                continue
        if brief_paren and kinds and kinds[-1] == "brief" and text[pos] == "(":
            m = _BALANCED_PAREN_RE.match(text, pos)
            if m:
                kinds.append("paren-brief")
                pos = m.end()
                continue
        for kind, pattern in _CITE_TOKENS:
            m = pattern.match(text, pos)
            if m and m.end() > pos:
                break
        else:
            return f"has text outside citation grammar at {text[pos:pos + 40]!r}"
        if kind == "quote-lead" and (pos != 0 or not comma_quote):
            return f"has a quotation mark outside the comma-quote form at {text[pos:pos + 40]!r}"
        if kind == "paren-alt" and (not kinds or kinds[-1] not in ("brief", "idref")):
            return f"has an alteration note that follows no brief cite at {text[pos:pos + 40]!r}"
        if kind == "number" and kinds[-2:] not in (["cite", "sep"], ["number", "sep"],
                                                   ["brief", "sep"], ["pin", "sep"],
                                                   ["idref", "sep"]) and not (
                brief_paren and kinds[-1:] == ["idref"]):
            # (A declared "Id. 1909." names a record page by number alone.)
            # A bare number only continues a cite: "J.A. 40872, 40874".
            return f"has a number that continues no cite at {text[pos:pos + 40]!r}"
        if kind != "space":
            # A sentence end inside the text must lead into another cite.
            if kinds and kinds[-1] == "end" and kind not in ("cite", "signal", "brief", "idref"):
                return f"runs past a sentence end at {text[pos:pos + 40]!r}"
            kinds.append(kind)
            if kind == "brief":
                last_brief = m.group(0)
            saw_cite = saw_cite or kind in ("cite", "paren-cite", "brief", "idref")
        pos = m.end()
    if not saw_cite:
        return "names no reporter, record or pin"
    return None


_REPLACEMENT_RE = re.compile(r"[.,;:\"\u201d\u2019']{0,3}")

# Editorial option citations.string_cite_keep_first ("string" stage). An
# independent grammar, written apart from assemble's: one case citation is
# a full cite (a name with " v. " or "In re", "Ex parte", "Application of";
# one or more "volume reporter page[, pin...]" groups; a parenthetical
# ending in a four-digit year, optionally "(en banc)") or a short form
# ("Name, 383 U.S., at 36"). A removal must be two or more of them, each
# after "; ", taken from a string whose first cite stays: the text before
# the removal ends with one cite opening a citation sentence or clause
# (sentence end, line start or "(", then at most one signal), and the text
# after it starts with "." or ")".
_VS_VOLUME_REPORTER = (
    r"\d{1,4} (?:U\.\s?S\.|S\.\s?Ct\.|L\.\s?Ed\.(?:\s?2d)?|F\.(?:\s?2d|\s?3d|\s?4th)?"
    r"|F\.\s?Supp\.(?:\s?2d|\s?3d)?|F\.\s?App'x|Fed\.\s?Appx|Fed\.\s?Cl\.|Cl\.\s?Ct\.|Ct\.\s?Cl\."
    r"|C\.C\.P\.A\.|USPQ(?:\s?2d)?|U\.\s?S\.\s?P\.\s?Q\.(?:\s?2d)?"
    r"|(?:[A-Z][a-z]{0,5}\.\s?){1,3}(?:2d|3d|4th)?)"
)
_VS_PAGES = r" \d{1,5}(?:, \d{1,5}(?:[-\u2013]\d{1,5})?)*(?:, nn?\. \d{1,3}(?:[-\u2013]\d{1,3})?)?"
_VS_PARTY = r"[A-Z0-9][^;()\n]{0,100}?"
_VS_CITE = (
    r"(?:(?:(?:In re|Ex parte|Application of) [A-Z][^;()\n]{0,80}?"
    rf"|[A-Z][^;()\n]{{0,100}}? v\. {_VS_PARTY})"
    rf", {_VS_VOLUME_REPORTER}{_VS_PAGES}(?:, {_VS_VOLUME_REPORTER}{_VS_PAGES})*"
    r" \((?:[A-Z][\w.' ]{0,30} )?\d{4}\)(?: \(en banc\))?"
    rf"|[A-Z][\w.'&\- ]{{0,40}}?, {_VS_VOLUME_REPORTER},? at \d{{1,5}}(?:[-\u2013]\d{{1,5}})?"
    r"(?:, \d{1,5}(?:[-\u2013]\d{1,5})?)*)"
)
_VS_REMOVED_RE = re.compile(rf"(?:; {_VS_CITE}){{2,}}")
_VS_FIRST_RE = re.compile(
    r"(?:\A|\n|[.?!] |\()(?:(?:[Ss]ee, e\.g\.,|[Ss]ee also|[Ss]ee|[Cc]f\.|[Aa]ccord|citing|quoting) )?"
    rf"{_VS_CITE}\Z")


# Editorial option citations.drop_citation_only_footnotes ("cite_note"
# stage), verify's own grammar: a note body is citation sentences, each an
# optional signal and authorities joined by "; ", ending in "." -- case
# cites (_VS_CITE), Id./ibid. with pins, U.S.C. and C.F.R. sections, and
# "Name, supra[, at N]".
_VN_SIGNAL = r"(?:(?:[Ss]ee, e\.g\.,|[Ss]ee also|[Ss]ee generally|[Ss]ee|[Bb]ut see|[Cc]f\.|[Aa]ccord|E\.g\.,) )?"
_VN_AUTHORITY = (
    rf"(?:{_VS_CITE}"
    r"|(?:[Ii]d|[Ii]bid)\.(?:,? at \d{1,5}(?:[-\u2013]\d{1,5})?(?:, \d{1,5}(?:[-\u2013]\d{1,5})?)*(?: (?:&|and) nn?\. ?\d{1,3})?)?"
    r"|\d{1,3} (?:U\.\s?S\.\s?C\.(?: A\.)?|C\.\s?F\.\s?R\.) \u00a7{1,2} ?[\w.()\-\u2013]*[\w)]"
    r"(?:(?:, | and | ?[-\u2013] ?)[\w.()]*[\w)])*(?: \(\d{4}(?: ed\.)?\))?"
    r"|[A-Z][\w.'&\- ]{0,40}?, supra(?:, at \d{1,5}(?:[-\u2013]\d{1,5})?)?)"
)
_VN_SENTENCE = rf"{_VN_SIGNAL}{_VN_AUTHORITY}(?:; {_VN_SIGNAL}{_VN_AUTHORITY})*\."
_VN_BODY_RE = re.compile(rf"{_VN_SENTENCE}(?: {_VN_SENTENCE})*")
_VN_DEFINITION_RE = re.compile(r"(\n\n)?\[\^?(\d{1,4}|\*)\]:?[ \t]([^\n]+?)(\n\n)?")
_VN_MARKER_RE = re.compile(r"\[\^?(\d{1,4}|\*)\]")
_VN_DEFINITION_START_RE = re.compile(r"\[\^?(?:\d{1,4}|\*)\]:?[ \t]")


def _cite_note_entry_problem(removed: str) -> str | None:
    """Why an audit entry of kind cite_note is neither a footnote marker
    nor a citation-only footnote paragraph."""
    if _VN_MARKER_RE.fullmatch(removed):
        return None
    m = _VN_DEFINITION_RE.fullmatch(removed)
    if not m or not _VN_BODY_RE.fullmatch(m.group(3).strip()):
        return "is neither a footnote marker nor a citation-only footnote"
    return None


def _cite_note_problems(current: str, edits: list[dict], labels: frozenset) -> list[str]:
    """Problems with one "cite_note" batch, judged on the text before it:
    each definition removal is one whole citation-only paragraph of a
    source footnote defined once, followed by another note or nothing;
    each marker removal is an attached reference to a note removed in the
    same batch; and no marker of a removed note survives the batch."""
    problems: list[str] = []
    dropped: set[str] = set()
    markers: list[tuple[str, dict]] = []
    for edit in edits:
        old, start, end = edit["old"], edit["start"], edit["end"]
        if edit["new"]:
            problems.append(f"cite_note edit {old!r} replaces text; it may only delete")
            continue
        marker = _VN_MARKER_RE.fullmatch(old)
        if marker:
            if start == 0 or current[start - 1].isspace():
                problems.append(f"cite_note marker {old!r} at {start} is not an attached reference")
            markers.append((marker.group(1), edit))
            continue
        m = _VN_DEFINITION_RE.fullmatch(old)
        if not m or bool(m.group(1)) == bool(m.group(4)) and not (start == 0 and end == len(current)):
            problems.append(f"cite_note removal {old!r} is not one footnote paragraph")
            continue
        label, body = m.group(2), m.group(3).strip()
        if label not in labels:
            problems.append(f"cite_note removal of [{label}]: not a footnote the source defines")
        if not _VN_BODY_RE.fullmatch(body):
            problems.append(f"cite_note removal of [{label}]: its text is not citations only: {body[:80]!r}")
        if len([d for d in _VN_DEFINITION_START_RE.finditer(current)
                if _VN_MARKER_RE.match(current, d.start()).group(1) == label
                and (d.start() == 0 or current[d.start() - 1] == "\n")]) != 1:
            problems.append(f"cite_note removal of [{label}]: the note is not defined exactly once")
        if m.group(1) and current[end:] and not current[end:].startswith("\n\n"):
            problems.append(f"cite_note removal of [{label}] ends inside a paragraph")
        rest = current[end:].lstrip("\n")
        if rest and not _VN_DEFINITION_START_RE.match(rest):
            problems.append(f"cite_note removal of [{label}]: a paragraph that may continue the note follows it")
        dropped.add(label)
    for label, edit in markers:
        if label not in dropped:
            problems.append(f"cite_note marker [{label}] removed but its note is kept")
    if dropped:
        removed_at = {(e["start"], e["end"]) for e in edits}
        for m in _VN_MARKER_RE.finditer(current):
            if m.group(1) in dropped and current[m.end():m.end() + 1] != "(" and not any(
                    a <= m.start() and m.end() <= b for a, b in removed_at):
                problems.append(f"marker [{m.group(1)}] of a removed citation-only note is left in the text")
    return problems


def _string_removal_problem(removed: str) -> str | None:
    """Why `removed` is not two or more '; '-joined case citations."""
    if not _VS_REMOVED_RE.fullmatch(removed):
        return "is not two or more case citations of a citation string"
    return None


def _string_cite_problem(current: str, start: int, end: int, old: str, new: str) -> str | None:
    """Why a "string" edit is not the trimming of a citation string of
    three or more case citations to its first."""
    if new:
        return "string-cite trimming may only delete"
    problem = _string_removal_problem(old)
    if problem:
        return problem
    window = current[max(0, start - 600):start]
    if start > 600:
        window = "\n" + window  # never let the window's cut pose as a line start
    if not _VS_FIRST_RE.search(window):
        return "the citation kept before it does not open a citation sentence or clause"
    if current[end:end + 1] not in (".", ")"):
        return "the string does not end at '.' or ')'"
    return None


def _invalid_citation(entry: dict) -> str | None:
    """Why a citation audit entry is not a citation, or None if it is."""
    removed = entry.get("removed", entry.get("text", ""))
    replacement = entry.get("replacement", "")
    if entry.get("kind") == "string":
        return "has a replacement" if replacement else _string_removal_problem(removed)
    if entry.get("kind") == "cite_note":
        return "has a replacement" if replacement else _cite_note_entry_problem(removed)
    if entry.get("kind") == "declared" and replacement:
        # A declared cut that keeps the authority its cite quotes: the
        # replacement is exactly that authority, and what goes is citation.
        lead = removed[:len(removed) - len(removed.lstrip())] or (removed[0] + " " if removed[:1] in ";," else "")
        inner = replacement[len(lead):]
        tail = "(quoting " + inner + ")"
        if not (replacement.startswith(lead) and inner and removed.endswith(tail)):
            return f"kept text {replacement!r} is not the '(quoting ...)' authority of the removed cite"
        if not re.match(r"[A-Z][^,()]{0,80}, (?:\d{1,4} [A-Z]|supra\b)", inner):
            return f"kept text {inner!r} names no authority (a name and a reporter or supra cite)"
        head = removed[:len(removed) - len(tail)].rstrip()
        return _cite_grammar_problem(head, False) if head.strip() else "nothing but the quoted authority"
    problem = _cite_grammar_problem(removed, bool(replacement), entry.get("kind") == "declared")
    if problem:
        return problem
    if replacement and (not _REPLACEMENT_RE.fullmatch(replacement)
                        or Counter(replacement) - Counter(removed)):
        return f"replacement {replacement!r} is not punctuation taken from the removed text"
    return None


def _validate_removals(audit: dict) -> tuple[dict, list[str]]:
    """Return a copy of the audit with only the valid removal entries, and
    a list of problems for the invalid ones."""
    valid: dict = dict(audit)
    problems: list[str] = []
    for key, pattern in (("star_pages_removed", _STAR_ENTRY_RE),
                         ("footnote_markers_removed", _FN_ENTRY_RE)):
        valid[key] = []
        for marker in audit.get(key, []):
            if pattern.fullmatch(marker):
                valid[key].append(marker)
            else:
                problems.append(f"{key} entry {marker!r} is not marker-shaped")
    for key in ("quotations_lifted", "claim_quotes_lifted"):
        valid[key] = []
        for entry in audit.get(key, []):
            marks = entry.get("marks", "")
            if len(marks) <= 2 and set(marks) <= _QUOTE_MARKS:
                valid[key].append(entry)
            else:
                problems.append(f"{key} entry removed {marks!r}, not quotation marks")
    valid["citations_removed"] = []
    for entry in audit.get("citations_removed", []):
        why = _invalid_citation(entry)
        if why is None:
            valid["citations_removed"].append(entry)
        else:
            removed = entry.get("removed", entry.get("text", ""))
            problems.append(f"{entry.get('kind', '?')} citation removal {removed!r} {why}")
    return valid, problems


def _verify_edit_batches(spec: dict, base: str, candidate: AssembleResult,
                         opts: EditorialOptions | None = None,
                         note_labels: frozenset = frozenset()) -> list[Finding]:
    """Independently replay source-authorized exact edits in ordered batches.

    Each batch's offsets address its immediate input and cannot overlap.
    Edits must pass narrow grammar checks and may never alter unspecified
    punctuation or whitespace. Replay proves exact candidate equality even
    when a shared transformation helper incorrectly predicts its own output.
    """
    if opts is None:
        opts = resolve().for_case(spec)
    findings = []
    current = base
    previous = 0
    seen_stages = []
    # Declared cuts are authorized once per case: one list for the whole
    # replay, each entry consumed by exactly one edit.
    cuts = list(spec.get("cut_citations", []))
    if candidate.audit.get("base_sha256") != text_hash(base):
        findings.append(Finding("provenance-ledger", "error", "independently reconstructed base text does not match assembly base"))
    for batch in candidate.audit.get("edit_batches", []):
        stage = batch.get("stage")
        ranks = {"star": 0, "parallel": 1, "pins": 2, "record": 3, "declared": 3.5,
                 "string": 3.6, "cite_note": 3.65, "spacing": 3.7, "italic": 4}
        if stage not in ranks or ranks[stage] < previous:
            return findings + [Finding("provenance-ledger", "error", f"invalid or out-of-order transformation stage {stage!r}")]
        if stage in ("parallel", "pins", "record") and stage not in spec.get("strip_citations", []):
            return findings + [Finding("provenance-ledger", "error", f"undeclared citation transformation {stage!r}")]
        if stage == "string" and not opts.string_cite_keep_first:
            return findings + [Finding("provenance-ledger", "error",
                                       "undeclared citation transformation 'string': the editorial "
                                       "option citations.string_cite_keep_first is off")]
        if stage == "cite_note" and not opts.drop_citation_only_footnotes:
            return findings + [Finding("provenance-ledger", "error",
                                       "undeclared citation transformation 'cite_note': the editorial "
                                       "option citations.drop_citation_only_footnotes is off")]
        if stage in ("string", "cite_note") and stage in seen_stages:
            return findings + [Finding("provenance-ledger", "error", f"{stage} applied in more than one batch")]
        if stage == "cite_note":
            edits = [e for e in batch.get("edits", []) if isinstance(e, dict)]
            if all(isinstance(e.get("start"), int) and isinstance(e.get("end"), int)
                   and isinstance(e.get("old"), str) and isinstance(e.get("new"), str)
                   and current[e["start"]:e["end"]] == e["old"] for e in edits):
                for problem in _cite_note_problems(current, edits, note_labels):
                    findings.append(Finding("invalid-removal", "error", f"{spec['id']}: {problem}"))
        if stage == "string" and "string" in seen_stages:
            return findings + [Finding("provenance-ledger", "error", "string-cite trimming applied in more than one batch")]
        if stage == "declared":
            if "declared" in seen_stages:
                return findings + [Finding("provenance-ledger", "error", "declared citation cuts applied in more than one batch")]
            if len(batch.get("edits", [])) != len(cuts):
                return findings + [Finding("provenance-ledger", "error", "declared citation cuts do not match the spec's cut_citations")]
        previous = ranks[stage]
        seen_stages.append(stage)
        pieces = []
        cursor = 0
        italic_offsets = []
        for edit in batch.get("edits", []):
            start, end = edit.get("start"), edit.get("end")
            old, new = edit.get("old"), edit.get("new")
            if (not isinstance(start, int) or not isinstance(end, int) or
                    not isinstance(new, str) or not (cursor <= start <= end <= len(current)) or
                    current[start:end] != old):
                return findings + [Finding("provenance-ledger", "error", f"{stage} edit does not match its exact source range: {edit!r}")]
            problem = None
            if stage == "star":
                if not re.fullmatch(r"\s*\*{1,2}\d{1,5}(?:\s+\*{1,2}\d{1,5})*\s*", old) or new not in ("", " ", "\n\n"):
                    problem = "not reporter marker/adjacent whitespace"
                else:
                    left = current[:start].rstrip()
                    if any(m.start() < end and start < m.end() for m in re.finditer(r"(?ms)^::: claim\s*\n.*?^:::[ \t]*$", current)):
                        problem = "star removal intersects protected claim text"
                    # Database pins and mathematical/claim enumeration syntax
                    # are never reporter pagination, including bare database pins.
                    if re.search(r"(?:\bat|\b(?:WL|LEXIS)\s+\d+\s*,|\b[A-Za-z]|[=+×÷*/])$", left, re.I) and not old.startswith("\n"):
                        problem = "database pin or numerical expression, not reporter pagination"
                    if re.search(r"\bclaims?\s+\d+(?:\s*[,–-]\s*\d+)*\s*(?:,?\s*(?:and|or))?$", left, re.I):
                        problem = "claim enumeration, not reporter pagination"
            elif stage == "spacing":
                # One stray space before punctuation, judged on the whole
                # text after it: never in an ellipsis (spaced dots, however
                # spaced), claim text or a code span, and never after a lone
                # lower-case letter, which is a variable ("x . y").
                left, right = current[start - 1:start], current[end:]
                word = re.search(r"(?:^|[^A-Za-z0-9])([A-Za-z0-9]+)$", current[:start])
                ok = old == " " and new == "" and (
                    (re.match(r"[A-Za-z0-9)\]]", left) and re.match(r"[,;](?:\s|$)", right))
                    or (re.match(r"[A-Za-z0-9)\]]", left) and re.match(r"\.(?:[,;]|\n|\Z|[ \t](?![ \t]*\.))", right))
                    or (left == "(" and right[:1] in "\"\u201c'\u2018" and right[:1] != "")
                    or (left == ")" and right[:1] == ")"))
                if ok and right[:1] in ",;." and word and len(word.group(1)) == 1 and word.group(1).islower():
                    ok = False
                if not ok:
                    problem = "spacing edit is not a stray space before punctuation"
                elif any(m.start() <= start < m.end() for m in re.finditer(r"(?ms)^::: claim\s*\n.*?^:::[ \t]*$", current)):
                    problem = "spacing edit intersects protected claim text"
                elif any(m.start() <= start < m.end() for m in re.finditer(r"`[^`\n]*`", current)):
                    problem = "spacing edit intersects a code span"
            elif stage == "string":
                problem = _string_cite_problem(current, start, end, old, new)
                if not problem and any(m.start() < end and start < m.end() for m in
                                       re.finditer(r"(?ms)^::: claim\s*\n.*?^:::[ \t]*$", current)):
                    problem = "citation removal intersects protected claim text"
            elif stage == "cite_note":
                problem = None  # judged as a batch above (_cite_note_problems)
            elif stage == "italic":
                if old or new != "*":
                    problem = "emphasis may only insert an asterisk"
                italic_offsets.append(start)
            else:
                problem = _invalid_citation({"kind": stage, "removed": old, "replacement": new})
                claim_ranges = [m.span() for m in re.finditer(r"(?ms)^::: claim\s*\n.*?^:::[ \t]*$", current)]
                if any(a < end and start < b for a, b in claim_ranges):
                    problem = "citation removal intersects protected claim text"
                if stage == "parallel" and re.fullmatch(rf"\s*{_CITE_BLANK_OFFICIAL}[\s\S]*", old) and not re.search(_CITE_REPORTER, old):
                    if not re.match(r"\d{1,4} S\.\s?Ct\.,? (?:at )?\d", current[end:]):
                        problem = "blank official cite removed without the S. Ct. cite that replaces it"
                elif stage == "parallel" and not re.search(_CITE_REPORTER, old):
                    problem = "parallel deletion does not identify a parallel reporter"
                elif stage == "pins" and not re.search(r"\*\d|[Ss]lip [Oo]p\.", old):
                    problem = "pin deletion does not identify a star/slip pin"
                elif stage == "record" and not (re.search(_CITE_ANCHOR, old) or re.search(_CITE_BRIEF, old)):
                    problem = "record deletion identifies no record locator"
                elif stage == "declared":
                    def _join(c):
                        return "" if c.get("cite", "")[:1] in ";," else " "
                    def _kept(c):
                        if not c.get("keep"):
                            return ""
                        return (c["cite"][0] + " " if _join(c) == "" else " ") + c["keep"]
                    match = [c for c in cuts
                             if old == _join(c) + c.get("cite", "")
                             and new == _kept(c)
                             and current[:start].endswith(c.get("after", "\0"))
                             and current.count(c.get("after", "") + old) == 1]
                    if not match:
                        problem = "declared cut is not a listed cite at its listed position"
                    else:
                        cuts.remove(match[0])
            if not problem and stage in ("record", "declared"):
                # The text the removal closes up must not read "See See also"
                # or "Id..": a joined signal or period.
                before, after = current[:start], new + current[end:]
                if ((re.search(r"\b(?:[Ss]ee|[Cc]f\.)(?: also)? $", before)
                        and re.match(r"(?:[Ss]ee|[Cc]f\.)\b", after))
                        or (before.endswith(".") and after.startswith("."))):
                    problem = f"removal joins a doubled signal or period: {before[-20:] + after[:20]!r}"
            if problem:
                findings.append(Finding("invalid-removal", "error", f"{spec['id']}: {stage} at {start}:{end} {old!r}: {problem}"))
            pieces.extend((current[cursor:start], new))
            cursor = end
        if stage == "italic":
            texts = [current[a:b] for a, b in zip(italic_offsets[::2], italic_offsets[1::2])]
            logged = [entry.get("text") for entry in candidate.audit.get("italicized", [])]
            if len(italic_offsets) % 2 or texts != logged:
                findings.append(Finding("provenance-ledger", "error", "emphasis pairs do not match logged exact spans"))
        pieces.append(current[cursor:])
        current = "".join(pieces)
    if not seen_stages or seen_stages[0] != "star" or seen_stages[-1] != "italic":
        findings.append(Finding("provenance-ledger", "error", "missing required source transformation stages"))
    if cuts:
        findings.append(Finding("provenance-ledger", "error", f"declared citation cuts never applied: {[c.get('cite') for c in cuts]!r}"))
    if current != candidate.markdown:
        mismatch = _first_mismatch(current, candidate.markdown)
        findings.append(Finding("provenance-ledger", "error", f"exact edit replay disagrees with assembled candidate: {mismatch!r}"))
    return findings


def _lint_unlogged_changes(spec: dict, raw: str, markdown: str, audit: dict,
                           opts: EditorialOptions) -> list[Finding]:
    working, _ = _independent_fixes(raw, spec.get("fixes", {}))
    kept: list[str] = []
    allowed_in: Counter = Counter()
    renamed: dict[str, str] = {}
    cursor = 0
    omits = 0
    for block in spec["blocks"]:
        kind = block["type"]
        if kind in ("keep", "omit"):
            start = _find(working, block["start"], cursor, f"{kind} start")
            end = _find(working, block["end"], start, f"{kind} end") + len(block["end"])
            cursor = end
            if kind == "keep":
                kept.append(working[start:end])
                if block.get("role"):
                    allowed_in.update(_trace_tokens(f"::: {block['role']} :::"))
            else:
                omits += 1
                if block["notice"] == "deletion-notice":
                    allowed_in.update(_trace_tokens(opts.deletion_notice_text(spec, block)))
        elif kind == "insert" and block["class"] == "figure":
            allowed_in.update(_trace_tokens(figure_markdown(block)))
        elif kind == "insert":
            text = block["text"]
            allowed_in.update(_trace_tokens(f"[{text}]" if block["class"] == "editorial" else text))
        elif kind == "heading":
            allowed_in.update(_trace_tokens("#" * block["level"] + " " + block["text"]))
        elif kind == "footnote" and block["action"] == "renumber":
            renamed[block["label"]] = block["new_label"]
    source = "\n\n".join(kept)
    # Only ellipses actually printed earn allowance: an omit whose ellipsis
    # was not emitted must not license stray periods elsewhere. Ellipses
    # already in the kept raw text are not the omits'.
    mark = opts.omission_mark
    emitted = max(0, markdown.count(mark) - source.count(mark))
    for _ in range(min(omits, emitted)):
        allowed_in.update(_trace_tokens(mark))
    if renamed:
        source = re.sub(
            r"\[\^([^\]\s]+)\]",
            lambda m: f"[^{renamed.get(m.group(1), m.group(1))}]", source,
        )

    audit, problems = _validate_removals(audit)
    findings = [
        Finding("invalid-removal", "error",
                f"{spec['id']}: {problem}; it earns no allowance in the raw trace")
        for problem in problems
    ]
    allowed_out: Counter = Counter()
    for marker in audit.get("star_pages_removed", []):
        allowed_out.update(_trace_tokens(marker))
    for marker in audit.get("footnote_markers_removed", []):
        allowed_out.update(_trace_tokens(marker))
    for entry in audit.get("citations_removed", []):
        allowed_out.update(_trace_tokens(entry.get("removed", entry["text"])))
        allowed_in.update(_trace_tokens(entry.get("replacement", "")))
    for key in ("quotations_lifted", "claim_quotes_lifted"):
        for entry in audit.get(key, []):
            allowed_out.update(entry.get("marks", ""))
    allowed_in["*"] += 2 * len(audit.get("italicized", []))

    src, out = _trace_tokens(source), _trace_tokens(markdown)
    deleted: Counter = Counter()
    inserted: Counter = Counter()
    where: list[tuple[int, int, int, int]] = []
    matcher = SequenceMatcher(None, src, out, autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            continue
        deleted.update(src[i1:i2])
        inserted.update(out[j1:j2])
        where.append((i1, i2, j1, j2))
    lost = deleted - allowed_out
    added = inserted - allowed_in
    if not lost and not added:
        return findings
    # Point at the first diff region holding an unexplained token.
    context = ""
    for i1, i2, j1, j2 in where:
        if any(t in lost for t in src[i1:i2]) or any(t in added for t in out[j1:j2]):
            context = (
                f" First at: raw {' '.join(src[max(0, i1 - 8):i2 + 8])!r} -> "
                f"output {' '.join(out[max(0, j1 - 8):j2 + 8])!r}"
            )
            break
    parts = []
    if lost:
        parts.append("removed without a log entry: " + ", ".join(
            f"{t!r}x{n}" for t, n in list(lost.items())[:12]))
    if added:
        parts.append("added without a source: " + ", ".join(
            f"{t!r}x{n}" for t, n in list(added.items())[:12]))
    return findings + [Finding(
        "unlogged-change", "error",
        f"{spec['id']}: the output differs from the raw kept text in ways no "
        f"audit entry explains; " + "; ".join(parts) + "." + context,
    )]


# --- lint warnings: companion rules 22 and 26 ------------------------------
#
# Both are heuristics and report at warning severity only: they point an
# editor at a likely problem and never fail a build.

_BACK_REFERENCE_RE = re.compile(
    r"\bsupra\b|\bas we have seen\b|\bwhich read:|\bset out above\b", re.IGNORECASE
)
# The capitalised word just before "supra" names its antecedent:
# "Hotchkiss, supra" -> "Hotchkiss"; "H. R. Rep., supra" -> "Rep.".
_SUPRA_ANTECEDENT_RE = re.compile(r"([A-Z][\w.'&-]*)\s*,?\s*$")


def _spec_spans(spec: dict, working: str) -> tuple[list[tuple[int, int]], list[tuple[int, int, str]], list[tuple[int, str]]]:
    """Walk the spec against the fixed raw text and return its keep spans,
    its omit spans (with their notice), and its heading/insert texts keyed
    by the raw offset at which they appear."""
    keeps: list[tuple[int, int]] = []
    omits: list[tuple[int, int, str]] = []
    authored: list[tuple[int, str]] = []
    cursor = 0
    for block in spec["blocks"]:
        kind = block["type"]
        if kind in ("keep", "omit"):
            start = _find(working, block["start"], cursor, f"{kind} start")
            end = _find(working, block["end"], start, f"{kind} end") + len(block["end"])
            if kind == "keep":
                keeps.append((start, end))
            else:
                omits.append((start, end, block["notice"]))
            cursor = end
        elif kind == "heading" or (kind == "insert" and "text" in block):
            authored.append((cursor, block["text"]))
    return keeps, omits, authored


def _lint_back_references(spec: dict, raw: str) -> list[Finding]:
    """Rule 22: a back-reference in kept text whose antecedent was cut.

    Heuristic, per phrase:
    - "supra": the capitalised word before it is the antecedent. Warn if
      that word appears earlier in the raw opinion but nowhere earlier in
      the kept text (or the spec's headings and inserts). A supra with no
      capitalised antecedent ("n. 3, supra"), or one the raw text never
      names earlier, is not judged.
    - "which read:": the quotation it introduces must be kept. Warn if the
      first character after the colon falls outside every keep span.
    - "as we have seen", "set out above": the antecedent can't be located
      textually. Warn if any ellipsis omission precedes the phrase, so the
      editor checks the earlier discussion survives.
    """
    working, _ = _apply_fixes(raw, spec.get("fixes", {}))
    keeps, omits, authored = _spec_spans(spec, working)
    findings: list[Finding] = []

    def kept_before(point: int) -> str:
        parts = [working[a:min(b, point)] for a, b in keeps if a < point]
        parts += [text for at, text in authored if at <= point]
        return "\n".join(parts)

    def in_keep(point: int) -> bool:
        return any(a <= point < b for a, b in keeps)

    for start, end in keeps:
        for match in _BACK_REFERENCE_RE.finditer(working, start, end):
            phrase = match.group(0)
            pos = match.start()
            context = working[max(start, pos - 60) : match.end() + 20].replace("\n", " ")
            lowered = phrase.lower()
            if lowered == "supra":
                antecedent = _SUPRA_ANTECEDENT_RE.search(working[max(start, pos - 60) : pos])
                if not antecedent:
                    continue
                word = antecedent.group(1)
                word_at = max(start, pos - 60) + antecedent.start(1)
                if word in working[:word_at] and word not in kept_before(word_at):
                    findings.append(Finding(
                        "back-reference", "warning",
                        f"{spec['id']}: {word!r}, supra refers back to text that was cut "
                        f"-- {word!r} is named earlier in the opinion but not in the "
                        f"kept text. Context: ...{context.strip()}...",
                    ))
            elif lowered == "which read:":
                after = match.end()
                while after < len(working) and working[after].isspace():
                    after += 1
                if after < len(working) and not in_keep(after):
                    findings.append(Finding(
                        "back-reference", "warning",
                        f"{spec['id']}: 'which read:' introduces text that was cut. "
                        f"Context: ...{context.strip()}...",
                    ))
            elif any(o_end <= pos and notice == "ellipsis" for _o, o_end, notice in omits):
                findings.append(Finding(
                    "back-reference", "warning",
                    f"{spec['id']}: {phrase!r} follows an omission; check that what "
                    f"it refers back to was kept. Context: ...{context.strip()}...",
                ))
    return findings


# The judge line that opens the opinion proper.
_JUDGE_LINE_RE = re.compile(
    r"delivered the opinion|^PER CURIAM|^Per Curiam|Opinion for the court filed by"
    r"|^[A-Z][A-Za-z'\-]+, (?:Chief )?(?:Circuit|District) Judge\.",
    re.MULTILINE,
)
# What a caption paragraph looks like: docket and court lines, argument and
# decision dates, party designations, a bare reporter cite, "Before" lines.
_CAPTION_RE = re.compile(
    r"\bNo\. ?\d|\bNos\. ?\d|\bArgued\b|\bDecided\b|\bCERTIORARI\b|\bSupreme Court of\b"
    r"|\bCourt of Appeals\b|\bAppeal from\b|\b(?:Plaintiffs?|Defendants?)-(?:Appellants?|Appellees?)\b"
    r"|\b(?:Petitioners?|Respondents?|Appellants?|Appellees?)\.?$|^Before\b"
    r"|^\d+ (?:U\.\s?S\.|F\.\s?[234]d|F\.4th|S\.\s?Ct\.) \d+(?: \(\d{4}\))?\.?$",
    re.MULTILINE,
)


def _looks_like_caption(paragraph: str) -> bool:
    if len(paragraph) > 400:
        return False
    if _CAPTION_RE.search(paragraph):
        return True
    letters = [c for c in paragraph if c.isalpha()]
    return len(letters) >= 10 and sum(c.isupper() for c in letters) / len(letters) > 0.6 \
        and " v. " in paragraph


def _lint_role_spans(spec: dict, raw: str) -> list[Finding]:
    """A role span is a whole-line unit: warn when one begins or ends
    mid-line, since fencing it splits the surrounding paragraph."""
    working, _ = _apply_fixes(raw, spec.get("fixes", {}))
    findings = []
    cursor = 0
    for block in spec["blocks"]:
        if block["type"] not in ("keep", "omit"):
            continue
        start = _find(working, block["start"], cursor, "keep start")
        end = _find(working, block["end"], start, "keep end") + len(block["end"])
        cursor = end
        if block["type"] != "keep" or not block.get("role"):
            continue
        if block["role"] == "quote":
            # An inline quotation lifted out of its paragraph starts and
            # ends mid-line by design.
            continue
        # Blank space inside the anchors is trimmed by the fence; judge the
        # span by its first and last visible characters.
        text = working[start:end]
        lead = len(text) - len(text.lstrip())
        trail = len(text) - len(text.rstrip())
        s, e = start + lead, end - trail
        if (s > 0 and working[s - 1] != "\n") or (e < len(working) and working[e] != "\n"):
            findings.append(Finding(
                "role-span", "warning",
                f"{spec['id']}: role {block['role']!r} span {text.strip()[:60]!r} "
                f"does not begin and end on a line boundary; fencing it will "
                f"split the surrounding paragraph",
            ))
    return findings


def _top_level_quotations(paragraph: str) -> list[str]:
    """The text inside each outermost pair of double quotation marks in one
    paragraph. Curly marks pair by nesting depth, so a quotation inside a
    quotation does not start a new one; single quotes never count. Straight
    marks pair in order, and only when there is an even number of them and
    no curly marks to confuse them. A paragraph whose marks do not pair
    cleanly yields nothing: a quotation that runs on into the next paragraph
    is not judged by half."""
    if "\u201c" in paragraph or "\u201d" in paragraph:
        found: list[str] = []
        depth = 0
        start = 0
        for i, ch in enumerate(paragraph):
            if ch == "\u201c":
                if depth == 0:
                    start = i + 1
                depth += 1
            elif ch == "\u201d":
                if depth == 0:
                    return []
                depth -= 1
                if depth == 0:
                    found.append(paragraph[start:i])
        return found if depth == 0 else []
    if paragraph.count('"') % 2:
        return []
    parts = paragraph.split('"')
    return parts[1::2]


def _quotation_units(text: str) -> list[tuple[str, str]]:
    """Split markdown into ("para" | "quote-role" | "blockquote", text)
    units for the quotation lint. Headings, figures, other role fences and
    their lines are not quotations; a `::: quote` fence and a run of `>`
    lines are block quotes."""
    units: list[tuple[str, str]] = []
    lines = text.splitlines()
    i = 0
    para: list[str] = []

    def flush() -> None:
        if para:
            units.append(("para", " ".join(para)))
            para.clear()

    while i < len(lines):
        s = lines[i].strip()
        if s in ("::: quote", "::: claim"):
            flush()
            body: list[str] = []
            i += 1
            while i < len(lines) and lines[i].strip() != ":::":
                body.append(lines[i])
                i += 1
            kind = "quote-role" if s == "::: quote" else "claim-role"
            units.append((kind, "\n".join(body).strip()))
        elif s.startswith(">"):
            flush()
            body = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                body.append(lines[i].strip()[1:].lstrip())
                i += 1
            units.append(("blockquote", "\n".join(body).strip()))
            continue
        elif not s or ROLE_FENCE_RE.match(s) or s.startswith(("#", "![")):
            flush()
        else:
            para.append(s)
        i += 1
    flush()
    return units


def _lint_quotations(text: str, label: str, threshold: int | None = 50) -> list[Finding]:
    """Companion rule 27, as warnings: a quotation of `threshold`
    (block_quote_min_words) or more words belongs in a block quote; a
    shorter block quote belongs inline; and a block quote carries no outer
    quotation marks. A threshold of None keeps the source's formatting:
    no length warnings either way."""
    findings = []
    for kind, unit in _quotation_units(text):
        if kind == "para":
            for quotation in _top_level_quotations(unit):
                words = quote_word_count(quotation)
                if threshold is not None and words >= threshold:
                    findings.append(Finding(
                        "long-inline-quote", "warning",
                        f"{label}: inline quotation of {words} words "
                        f"(block-quote threshold is {threshold}): "
                        f"{quotation.strip()[:60]!r}",
                    ))
            continue
        first = unit[:60]
        if kind == "claim-role":
            # A claim keeps its marks only when assembly refused to lift
            # them (marks that do not pair, a straight opening mark with a
            # curly closing one): say so, since the claim prints quoted.
            core = _FOOTNOTE_TAIL_RE.sub("", unit.strip())
            if core[:1] in "\u201c\"" and core[-1:] in "\u201d\"":
                findings.append(Finding(
                    "quoted-block-quote", "warning",
                    f"{label}: claim still wrapped in quotation marks (assembly "
                    f"could not pair them): {first!r}",
                ))
            continue
        words = quote_word_count(unit)
        if threshold is not None and words < threshold:
            findings.append(Finding(
                "short-block-quote", "warning",
                f"{label}: block quote of {words} words "
                f"(under {threshold}; set it inline): {first!r}",
            ))
        if outer_quotation_marks(unit, strict=False) is not None:
            findings.append(Finding(
                "quoted-block-quote", "warning",
                f"{label}: block quote still wrapped in quotation marks: {first!r}",
            ))
    return findings


def _lint_caption_before_judge(spec: dict, markdown: str, omission_mark: str) -> list[Finding]:
    """Rule 26: a kept block before the judge line that looks like a
    caption. Headings, editorial inserts, figures and ellipses are the
    editor's own and are skipped. No judge line, no judgement."""
    # Role fences are markup, not text: drop their lines, and any paragraph
    # that was only a fence, before judging what is caption material.
    paragraphs = [
        ROLE_FENCE_RE.sub("", p).strip("\n") for p in markdown.split("\n\n")
    ]
    judge = next((i for i, p in enumerate(paragraphs) if _JUDGE_LINE_RE.search(p)), None)
    if judge is None:
        return []
    findings = []
    for paragraph in paragraphs[:judge]:
        text = paragraph.strip()
        if not text or text.startswith(("#", "![")) or text == omission_mark:
            continue
        if text.startswith("[") and text.endswith("]"):
            continue
        if _looks_like_caption(text):
            findings.append(Finding(
                "caption-before-judge", "warning",
                f"{spec['id']}: kept text before the judge line looks like caption "
                f"material: {text[:100]!r}",
            ))
    return findings


def verify_unit(unit: dict, components: dict[str, str],
                options: EditorialOptions | None = None) -> list[Finding]:
    findings: list[Finding] = []

    # 4. Component inventory.
    for component in unit.get("components", []):
        path = component.get("path")
        if not path:
            findings.append(
                Finding("component-inventory", "error",
                        f"component entry missing 'path': {component!r}")
            )
            continue
        if path not in components:
            findings.append(
                Finding("component-inventory", "error",
                        f"component {path!r} listed in the unit but absent")
            )
        elif not components[path].strip():
            findings.append(
                Finding("component-inventory", "error",
                        f"component {path!r} is empty")
            )

    # 5. Placeholder gate.
    for path, text in components.items():
        for pattern in PLACEHOLDER_PATTERNS:
            match = re.search(pattern, text, flags=re.IGNORECASE)
            if match:
                findings.append(
                    Finding("placeholder", "error",
                            f"component {path!r} contains placeholder text "
                            f"{match.group(0)!r}")
                )
                break

    # 6. Unpaired emphasis in authored text.
    #
    # `pair_emphasis` deliberately leaves a `*` literal when it cannot be
    # paired, because opinion text carries star pagination (`*903`) that must
    # survive to the page. Authored components carry no star pagination, so a
    # `*` that survives there is always an unclosed or unrecognised emphasis
    # marker, and it reaches the PDF as a literal asterisk.
    #
    # This shipped twice in the Part 3 apparatus. One case was genuinely
    # ambiguous -- `*65 Stan. L. Rev. 517` opens exactly like a star page, so
    # the renderer was right to decline it -- which is why the author needs
    # telling rather than the pairing rule needs loosening. The PDF
    # content-loss check caught both, but reported them as missing text, which
    # points at the wrong thing.
    authored = {
        c.get("path")
        for c in unit.get("components", [])
        if c.get("kind") in ("apparatus", "statute")
    }
    for path in sorted(p for p in authored if p in components):
        surviving = _strip_consumed_emphasis(components[path])
        for match in re.finditer(r"\*", surviving):
            line = surviving.count("\n", 0, match.start()) + 1
            context = surviving[max(0, match.start() - 40) : match.start() + 40]
            findings.append(
                Finding(
                    "unpaired-emphasis",
                    "warning",
                    f"component {path!r} line {line}: a '*' will render "
                    f"literally -- unclosed emphasis, or an opening marker "
                    f"the renderer cannot distinguish from star pagination "
                    f"(it declines `*` followed by a digit). Context: "
                    f"...{context.strip()}...",
                )
            )

    # 7. Lint (warnings only): block-quote rule 27 in authored apparatus.
    apparatus = {
        c.get("path") for c in unit.get("components", []) if c.get("kind") == "apparatus"
    }
    for path in sorted(p for p in apparatus if p in components):
        threshold = (options if options is not None else resolve()).block_quote_min_words
        findings.extend(_lint_quotations(components[path], path, threshold))

    return findings


def _strip_consumed_emphasis(text: str) -> str:
    """Remove exactly the `**`/`*` characters render.py's `pair_emphasis`
    converts to tags -- mirroring `inline_markdown`'s two-pass order
    (`**` before `*`, since pairing off a `**` run also removes the `*`
    characters a later single-`*` pass would otherwise see). Any `*` that
    `pair_emphasis` leaves as literal text (star pagination, `[*]`, an
    unbalanced leftover) is left untouched here as well, since that is
    what will actually be on the rendered page."""
    for marker in ("**", "*"):
        positions = paired_emphasis_positions(text, marker)
        if not positions:
            continue
        pieces: list[str] = []
        cursor = 0
        for pos in positions:
            pieces.append(text[cursor:pos])
            cursor = pos + len(marker)
        pieces.append(text[cursor:])
        text = "".join(pieces)
    return text


IMAGE_LINE_RE = re.compile(r"(?m)^!\[.*$")


def _figure_as_typeset(match: re.Match) -> str:
    """What render.py prints for one figure line: its title caption and its
    credit, each a separate chunk. Lines IMAGE_RE cannot read are left for
    `verify_figures` to report, and contribute nothing here."""
    image = IMAGE_RE.match(match.group(0))
    if not image:
        return ""
    printed = []
    if image.group("title"):
        printed.append(image.group("title").strip())
    try:
        credit = parse_image_attrs(image.group("attrs")).get("credit")
    except ValueError:
        credit = None
    if credit:
        printed.append(credit)
    if not printed:
        return ""
    return _CHUNK_BOUNDARY + _CHUNK_BOUNDARY.join(printed) + _CHUNK_BOUNDARY


def verify_figures(components: dict[str, str], base_dir) -> list[Finding]:
    """Pre-render figure checks across every component, cases included.

    Every line that opens like an image must parse as one (otherwise it
    would be typeset as literal markdown), carry alt text, resolve to a
    file under ``base_dir`` (the unit directory, as render.py resolves it),
    and have well-formed attributes. Reported as findings so a build lists
    every bad figure at once instead of dying in the renderer on the first.
    """
    from pathlib import Path

    findings: list[Finding] = []
    for path, text in components.items():
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped.startswith("!["):
                continue
            image = IMAGE_RE.match(stripped)
            if not image:
                findings.append(
                    Finding("figure", "error",
                            f"component {path!r}: figure line cannot be read "
                            f"and would print as literal text: {stripped[:120]!r}")
                )
                continue
            src = image.group("src").strip()
            if not image.group("alt").strip():
                findings.append(
                    Finding("figure", "error",
                            f"component {path!r}: figure {src!r} has no alt text")
                )
            if not (Path(base_dir) / src).is_file():
                findings.append(
                    Finding("figure", "error",
                            f"component {path!r}: figure source {src!r} not found "
                            f"(resolved against the unit directory)")
                )
            try:
                parse_image_attrs(image.group("attrs"))
            except ValueError as exc:
                findings.append(
                    Finding("figure", "error", f"component {path!r}: {exc}")
                )
    return findings


_SOFT_HYPHEN_RE = re.compile(r"\xad\s*")
# A hyphen after any printed character ("[pre]- solution" too), then a break.
_LINE_END_HYPHEN_RE = re.compile(r"(?<=\S)-\s+(?=\S)")
_INNER_HYPHEN_RE = re.compile(r"(?<=\w)-(?=\w)")
# A line may break after an em or en dash, and before an em dash, with
# nothing added. The break then stands either for a space the source has
# there ("materials\u2014 porcelain") or for none ("Company\u2014both"), and the
# page cannot say which, so whitespace beside a dash is dropped on both
# sides of the comparison.
_LINE_END_DASH_RE = re.compile(r"\s*([\u2014\u2013])\s*")
# Likewise after a slash ("law.cornell.edu/uscode/ text") and between a
# closing and an opening bracket ("102(b) (2)", "1995) (en banc)").
_LINE_END_BREAK_RE = re.compile(r"(?<=/)\s+|(?<=[)\]])\s+(?=[(\[])")
_LEFT_FRAGMENT_RE = re.compile(r"\w+\Z")
_RIGHT_FRAGMENT_RE = re.compile(r"\w+")
_QUOTE_FOLD = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"',
})


def _vocabulary(markdown: str) -> frozenset[str]:
    """The lower-cased words of the source markdown, plus every adjacent
    pair of a hyphenated compound ("teaching-suggestion",
    "suggestion-motivation"). They decide whether a hyphen at a line end is
    the typesetter's (the joined word is in the source) or the author's
    (it is not)."""
    text = markdown.lower()
    return frozenset(re.findall(r"\w+", text)) | frozenset(
        re.findall(r"(?=\b(\w+-\w+))", text))


def _fragments(text: str, start: int, end: int) -> tuple[str, str] | None:
    """The word fragments either side of text[start:end], or None unless
    both sides are word characters."""
    left = _LEFT_FRAGMENT_RE.search(text, max(0, start - 80), start)
    right = _RIGHT_FRAGMENT_RE.match(text, end)
    if not (left and right):
        return None
    return left.group(0).lower(), right.group(0).lower()


def _join_line_end_hyphen(text: str, vocabulary: frozenset[str]) -> str:
    """Rule 2 of `_normalise`: line-end joins."""
    def at_line_end(m: re.Match) -> str:
        pair = _fragments(m.string, m.start(), m.end())
        if pair and "".join(pair) in vocabulary:
            return ""  # the typesetter's hyphen: rejoin the word
        return "-"  # the author's hyphen: keep it, drop the line break

    text = _LINE_END_HYPHEN_RE.sub(at_line_end, text)

    # A compound the source spells both ways ("non-obvious" and
    # "nonobvious") cannot be told apart at a line end, where the rule
    # above joins it. Its joined spelling is used on both sides.
    def inner(m: re.Match) -> str:
        left, right = _fragments(m.string, m.start(), m.end())
        if left + right in vocabulary and f"{left}-{right}" in vocabulary:
            return ""
        return "-"

    text = _INNER_HYPHEN_RE.sub(inner, text)
    text = _LINE_END_DASH_RE.sub(r"\1", text)
    return _LINE_END_BREAK_RE.sub("", text)


def _normalise(text: str, vocabulary: frozenset[str] = frozenset()) -> str:
    """Bring markdown prose and PDF-extracted text to one comparable form.

    Exactly three typesetting normalisations, in this order, then case and
    whitespace:

    1. a soft hyphen and any break after it are removed;
    2. line-end joins. A hyphen followed by a line break (``obvi-
       ousness``) is rejoined when the joined word occurs in the source
       (`vocabulary`); otherwise the hyphen is the author's
       (``teaching-suggestion- motivation``), so it is kept and only the
       break is dropped. A compound the source spells both ways
       ("non-obvious", "nonobvious") is read in its joined spelling on
       both sides, since a line end cannot tell the two apart. Whitespace
       beside an em or en dash, after a slash, and between a closing and an
       opening bracket is dropped: Typst breaks a line there with nothing
       added, and the break may stand for a source space or for none;
    3. curly quotes fold to straight ones (Typst's smart quotes and the
       converter's TeX-quote rule set them; the source mostly has straight).

    Then all whitespace runs (including newlines) collapse to one space and
    the text is lower-cased, since line wraps insert or drop whitespace
    unpredictably and display type changes case.

    The same function runs on both sides of the comparison, so a hyphen
    followed by a space in the source ("pre- and post-trial") is treated
    exactly as it is on the page.
    """
    text = _SOFT_HYPHEN_RE.sub("", text)
    text = _join_line_end_hyphen(text, vocabulary)
    text = text.translate(_QUOTE_FOLD)
    return re.sub(r"\s+", " ", text).strip().lower()


def _case_heading_as_typeset(match: re.Match) -> str:
    """render.py sets a case heading's name and citation on separate lines,
    dropping the comma between them; expect exactly that."""
    split = split_case_heading(match.group(1))
    if not split:
        return match.group(0)
    return f"{split[0]}{_CHUNK_BOUNDARY}{split[1]}"


def _part_heading_as_typeset(match: re.Match) -> str:
    """render.py's part opener sets "Part 4" and the title on separate
    lines, without the dash."""
    split = split_part_heading(match.group(1))
    if not split:
        return match.group(0)
    return f"Part {split[0]}{_CHUNK_BOUNDARY}{split[1]}"


def _typst_section_as_typeset(match: re.Match, *, exact=False) -> str:
    """A level-1 heading in the Typst book: the part opener sets "Part 4"
    and the title as separate display lines; a numbered section sets its
    number and its title in separate grid cells; any other section prints
    its title. Each is display, ended by a chunk boundary."""
    heading = match.group(1).strip()
    part = split_part_heading(heading)
    if part:
        return f"Part {part[0]}{_CHUNK_BOUNDARY}{part[1]}{_CHUNK_BOUNDARY}"
    numbered = re.match(r"^(\d+(?:\.\d+)+)\s+(.+)$", heading)
    if numbered:
        title = numbered.group(2).upper() if exact else numbered.group(2)
        return f"{numbered.group(1)}{_CHUNK_BOUNDARY}{title}{_CHUNK_BOUNDARY}"
    return (heading.upper() if exact else heading) + _CHUNK_BOUNDARY


def _typst_subhead_as_typeset(match: re.Match) -> str:
    """A level-2 heading in the Typst book: a case caption (name and
    citation on separate lines, the comma between them dropped) or a plain
    subhead. Display, so its own chunk either way."""
    split = split_case_heading(match.group(1))
    heading = f"{split[0]}{_CHUNK_BOUNDARY}{split[1]}" if split else match.group(1)
    if split and _presentation().case_heading_court_line:
        from casebook.typst.convert import CASE_HEADING_RE, court_for_citation
        case = CASE_HEADING_RE.match(match.group(1).strip())
        court = court_for_citation(case.group("cite")) if case else None
        if court:
            heading += f"{_CHUNK_BOUNDARY}{court}"
    return f"{_CHUNK_BOUNDARY}{heading}{_CHUNK_BOUNDARY}"


def _typst_quotes_and_code(line: str) -> str:
    """The converter's backtick rule (convert._quotes_and_code), with the
    code span's text in place of the #raw call: ``x'' -> \u201cx\u201d,
    `x' -> \u2018x\u2019, `code` -> code, a lone backtick -> \u2018."""
    out: list[str] = []
    i = 0
    while i < len(line):
        ch = line[i]
        if ch != "`":
            out.append(ch)
            i += 1
            continue
        if line.startswith("``", i):
            close = line.find("''", i + 2)
            if close >= 0:
                out.append("\u201c" + line[i + 2:close] + "\u201d")
                i = close + 2
            else:
                out.append("\u201c")
                i += 2
            continue
        nxt_tick = line.find("`", i + 1)
        nxt_apos = line.find("'", i + 1)
        if nxt_apos >= 0 and (nxt_tick < 0 or nxt_apos < nxt_tick):
            out.append("\u2018" + line[i + 1:nxt_apos] + "\u2019")
            i = nxt_apos + 1
        elif nxt_tick >= 0:
            out.append(line[i + 1:nxt_tick])
            i = nxt_tick + 1
        else:
            out.append("\u2018")
            i += 1
    return "".join(out)


# False while verifying a range set in appendix style, whose statute blocks
# print their label without the "STATUTE:" callout (the statutes appendix).
_STATUTE_CALLOUT: contextvars.ContextVar[bool] = contextvars.ContextVar("statute_callout", default=True)
# The editorial options the PDF was rendered under (verify_pdf's `options`):
# trim and margins, the Notes banner and the court line. None: the neutral
# defaults.
_PRESENTATION: contextvars.ContextVar = contextvars.ContextVar("presentation", default=None)


def _presentation() -> EditorialOptions:
    options = _PRESENTATION.get()
    return options if options is not None else resolve()


def _sentences(markdown: str, renderer: str = "reportlab", *, exact: bool = False) -> list[str]:
    """Pull the substantial prose sentences out of assembled markdown --
    the text the renderer is expected to typeset onto the page verbatim
    (modulo markup). Strips everything the renderer treats as a directive
    rather than running text, so the comparison in verify_pdf is not
    comparing markdown syntax against typeset prose:

    - fenced ``:::statute``/``:::claim`` delimiter lines (the fence *body*
      is real prose and is kept; a label on the opening line is kept too,
      since render.py typesets it as its own paragraph)
    - image embeds (``![alt](src "caption"){credit="..."}``) -- the
      markdown line never reaches the page. A printed caption given as a
      title, and a credit, are expected on the page as their own chunks;
      an untitled legacy figure's alt-text caption is not required (it
      never was), and alt text behind a title is never printed at all
    - ``\\newpage`` and bare ``---`` rule markers -- layout-only, no text
    - heading ``#`` prefixes and blockquote ``>`` prefixes; a case heading's
      name and citation, and a part heading's number and title, are split
      where render.py splits them (the comma or dash between them never
      reaches the page)
    - footnote definition prefixes (``[^label]: ``), which are dropped
      entirely (the definition is re-typeset as a leading numeral)
    - inline footnote references (``[^label]``), which are rendered as a
      small superscript number glued directly onto the preceding word with
      no separating space -- exactly as the markdown source usually has no
      space before the marker either. These are replaced with a chunk
      boundary (see `_chunks`) rather than deleted outright, because
      deleting them would claim "reference points" is contiguous prose when
      the page actually reads "reference[superscript-1] points": a one
      character narrower gap than the source, but still a gap.
    - markdown link syntax -- rendered as just the link label
    - code markers (backtick) -- render.py always converts a paired code
      span to a font tag, so the backticks themselves never reach the page
    - ``_``/``~`` -- render.py's ``inline_markdown`` does nothing special
      with these; they are stripped here only because they are not
      meaningful prose punctuation, not because the renderer removes them
    - ``*``/``**`` emphasis markers, but *only* the ones render.py's
      ``pair_emphasis`` actually consumes into `<b>`/`<i>` tags
      (``paired_emphasis_positions``). Star pagination (``*4``), a
      bracketed footnote-style marker (``[*]``), and any other `*`
      `pair_emphasis` treats as literal text are left alone here too,
      because they stay literal on the rendered page -- stripping them
      unconditionally would compare against text the PDF was never going
      to contain.

    With ``renderer="typst"`` (the Typst book, casebook/typst/):

    - role fence lines (``::: claim|subdivision|disposition|quote`` and the
      closing ``:::``, `ROLE_FENCE_RE`) never print and are stripped; their
      body is prose and is kept;
    - every heading, the statute callout label and the Notes head are
      typeset display, set as blocks of their own: each is its own chunk,
      never run into the prose after it (the template sets "NOTES",
      "STATUTE:" and upper-cased section titles; case does not matter
      after `_normalise`, and the added "STATUTE:" is not source text);
      a numbered section's number and title are separate grid cells;
    - figure lines are not body text: `_typst_expected` moves their caption
      and credit to the figure stream before this runs;
    - backticks follow the converter's rule (``x'' and `x' are quotes, a
      paired `code` span prints its text, a lone backtick prints as an
      opening quote), applied line by line as the converter applies it.
    """
    typst = renderer == "typst"
    text = markdown
    if typst:
        text = ROLE_FENCE_RE.sub("", text)
        text = re.sub(r"(?m)^:::(statute|claim)\s*(.*)$",
                      lambda m: _CHUNK_BOUNDARY + ("STATUTE: " if exact and m[1] == "statute" and _STATUTE_CALLOUT.get() else "")
                      + m[2] + _CHUNK_BOUNDARY, text)
        # A bare Notes head prints the Notes banner (an editorial option),
        # in capitals.
        banner = _presentation().notes_banner
        text = re.sub(r"(?im)^###\s+notes\.?$", lambda _m: "### " + (banner.upper() if exact else banner), text)
    text = re.sub(r"(?m)^:::\s*$", "", text)
    text = re.sub(r"(?m)^:::(?:statute|claim)\s*(.*)$", r"\1", text)
    text = IMAGE_LINE_RE.sub(_figure_as_typeset, text)
    text = re.sub(r"(?m)^\\newpage\s*$", "", text)
    text = re.sub(r"(?m)^---\s*$", "", text)
    if typst:
        text = re.sub(r"(?m)^#\s+(.+)$",
                      lambda m: _CHUNK_BOUNDARY + _typst_section_as_typeset(m, exact=exact), text)
        text = re.sub(r"(?m)^##\s+(.+)$", _typst_subhead_as_typeset, text)
        text = re.sub(r"(?m)^#{3,6}\s+(.+)$",
                      lambda m: f"{_CHUNK_BOUNDARY}{m.group(1)}{_CHUNK_BOUNDARY}", text)
    text = re.sub(r"(?m)^#\s+(.+)$", _part_heading_as_typeset, text)
    text = re.sub(r"(?m)^##\s+(.+)$", _case_heading_as_typeset, text)
    text = re.sub(r"(?m)^#{1,6}\s+", "", text)
    text = re.sub(r"(?m)^>\s*", "", text)
    # Pipe tables: render.py typesets each cell as its own paragraph, so the
    # separator row disappears and a cell boundary is a chunk boundary, not
    # adjacent prose. Bullets: the "- " marker becomes a typeset bullet.
    text = re.sub(r"(?m)^\|(\s*:?-{3,}:?\s*\|)+\s*$", "", text)
    # The Typst table prints no period after a row; ReportLab's does.
    row_end = _CHUNK_BOUNDARY if typst else _CHUNK_BOUNDARY + "."
    text = re.sub(
        r"(?m)^\|(.*)\|\s*$",
        lambda m: _CHUNK_BOUNDARY.join(c.strip() for c in m.group(1).split("|")) + row_end,
        text,
    )
    # The typeset bullet glyph sits between items, so each item starts a new chunk.
    if not exact:
        text = re.sub(r"(?m)^(?:-\s+|\*\s+(?!\*))", _CHUNK_BOUNDARY, text)
    if not exact:
        text = re.sub(r"(?m)^\[\^[^\]]+\]:\s*", "", text)
    if exact:
        text = re.sub(r"\[\^([^\]]+)\]", lambda m: m[1].rsplit("-", 1)[-1], text)
    else:
        text = re.sub(r"\[\^[^\]]+\]", _CHUNK_BOUNDARY, text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = _strip_consumed_emphasis(text)
    # Only a *paired* backtick becomes a font tag; render.py's code-span
    # regex needs both. A lone backtick stays literal on the page, and legal
    # sources are full of them -- OCR renders an opening single quote as a
    # backtick, so Ariad carries "actual `possession'" and Graham carries
    # "`marriage'". Stripping every backtick made the checker expect text the
    # PDF was never going to contain. `_` and `~` are not stripped at all:
    # inline_markdown does nothing with them, so they reach the page as-is.
    #
    # The newline exclusion is not cosmetic. render.py applies its code-span
    # regex one paragraph at a time, so a pair can never span a break. This
    # function sees the whole document, and without the guard it paired a
    # stray backtick in one paragraph with an unrelated one paragraphs away,
    # stripping both -- which is how four Ariad passages were reported as
    # lost from a PDF that plainly contained them.
    if typst:
        text = "\n".join(_typst_quotes_and_code(line) for line in text.split("\n"))
    else:
        text = re.sub(r"`([^`\n]+)`", r"\1", text)
    parts = re.split(r"(?<=[.?!])\s+", text)
    # Everything reaching this point has already had directive syntax
    # stripped above, so whatever is left -- however short -- is real prose
    # the renderer is expected to have typeset: a one-line holding, "Id.",
    # a short parenthetical. Excluding short sentences from the comparison
    # would silently exempt exactly that content from the content-loss
    # check, so the floor here only rules out genuinely empty fragments
    # (e.g. a blank line, or a fence label that was left empty), not short
    # sentences.
    return [p for p in parts if _normalise(p)]


# Non-whitespace sentinel marking a spot where the renderer inserts content
# (a footnote's superscript number) that the comparison must not require to
# be absent -- but also must not paper over by letting words on either side
# of it be treated as adjacent. `_normalise`'s whitespace collapse leaves it
# untouched since it isn't whitespace.
_CHUNK_BOUNDARY = "\x00"


def _chunks(normalised_sentence: str, size: int = 10) -> list[str]:
    """Split a normalised sentence into word groups of `size`, merging a
    short trailing remainder into the prior group, and never letting a
    group span a `_CHUNK_BOUNDARY`.

    Checking chunks rather than the whole sentence (or a fixed-length
    prefix) means a sentence that loses only its back half -- e.g. a page
    break that swallows the rest of a paragraph -- still fails the check,
    where a prefix probe would see the intact opening and pass it. It also
    means a single garbled word or an unlucky page-break splice sinks only
    the one chunk it lands in rather than the whole sentence.
    """
    chunks: list[str] = []
    for segment in normalised_sentence.split(_CHUNK_BOUNDARY):
        words = [w for w in segment.split(" ") if w]
        groups = [words[i:i + size] for i in range(0, len(words), size)]
        if len(groups) > 1 and len(groups[-1]) < 4:
            groups[-2].extend(groups.pop())
        chunks.extend(" ".join(g) for g in groups)
    return chunks


# Clip rectangle for the body frame the ReportLab renderer (render.py) lays
# running text out in (see render.py's Frame(LEFT_MARGIN, BOTTOM_MARGIN,
# ...)), expressed in pymupdf's top-left-origin page coordinates rather than
# PDF/reportlab's bottom-left-origin ones -- pymupdf flips the y-axis for
# you, so the frame's reportlab y-span [BOTTOM_MARGIN, PAGE_HEIGHT -
# TOP_MARGIN] (measured up from the bottom) becomes [TOP_MARGIN, PAGE_HEIGHT
# - BOTTOM_MARGIN] (measured down from the top) here. Validated empirically
# against a real rendered page, not derived from arithmetic alone: with
# this clip, `make_draw_running_page`'s running head and folio (drawn well
# outside the frame, on a baseline 0.6in from the top against a 0.9in top
# margin; nothing is drawn below the frame) are excluded from every content
# page's extracted text, while every body paragraph -- including ones
# running to a page's last visible line -- survives intact. The Typst book
# mirrors its margins and uses `body_clip` instead.
_REPORTLAB_BODY_CLIP = (LEFT_MARGIN, TOP_MARGIN, PAGE_WIDTH - RIGHT_MARGIN,
                        PAGE_HEIGHT - BOTTOM_MARGIN)

# The Typst book's page comes from the editorial layout option
# (editorial.trim_geometry): 7 x 10 is 504 x 720 pt with mirrored margins,
# inside 76, outside 70, top and bottom 66; other trims scale them.
# The footnote separator: a 1 in rule at the body's left edge.
_FOOTNOTE_RULE_LENGTH = 72


def body_clip(page_number: int, geometry=None) -> tuple[float, float, float, float]:
    """The Typst book's body frame on 1-based page `page_number`, as
    (x0, y0, x1, y1) in pymupdf's top-left-origin coordinates.

    Odd pages are right-hand pages, with the inside margin on the left;
    even pages are left-hand pages, with the inside margin on the right.
    The head band above and the foot band below (running head, folio,
    opener folio, draft line) lie outside it; footnotes print inside it,
    below their rule, and are told apart by `_typst_page_streams`.
    `geometry` (editorial.Geometry) defaults to the trim of the options
    verify_pdf was given (7 x 10 without any).
    """
    g = geometry if geometry is not None else _presentation().geometry()
    if page_number % 2:
        left, right = g.inside, g.outside
    else:
        left, right = g.outside, g.inside
    return (left, g.top, g.width - right, g.height - g.bottom)


def _detect_renderer(doc) -> str:
    """Return "typst" for the Typst book's configured trim (504 x 720 pt
    by default), else "reportlab"."""
    g = _presentation().geometry()
    if len(doc) and all(
        abs(page.rect.width - g.width) < 0.5
        and abs(page.rect.height - g.height) < 0.5
        for page in doc
    ):
        return "typst"
    return "reportlab"


def _footnote_rule_y(page, clip) -> float | None:
    """The y of the footnote separator on `page`: the lowest horizontal
    rule 1 in long that starts at the body's left edge and stands alone on
    its line. Case-caption and section rules span the measure; a table's
    edge is drawn cell by cell, so a 1 in first-column edge has another
    segment beside it at the same height."""
    x0 = clip[0]
    segments = []
    for drawing in page.get_drawings():
        for item in drawing["items"]:
            if item[0] == "l" and abs(item[1].y - item[2].y) < 0.5:
                a, b = sorted((item[1], item[2]), key=lambda pt: pt.x)
                segments.append((a.x, b.x, a.y))
    found = None
    for left, right, y in segments:
        if (abs(left - x0) < 1 and abs((right - left) - _FOOTNOTE_RULE_LENGTH) < 1.5
                and not any(abs(y2 - y) < 0.5 and (l2, r2) != (left, right)
                            for l2, r2, y2 in segments)
                and (found is None or y > found)):
            found = y
    return found


def _figure_regions(page, lines) -> list[list[float]]:
    """Each floated figure's region on `page`: the image, extended down
    through the caption and credit lines set under it (8.5 and 7.5 pt,
    each starting within a few points of the line above). The float's
    14 pt clearance and the body's 10.2 pt size keep body text out."""
    regions = []
    for info in page.get_image_info():
        x0, y0, x1, y1 = info["bbox"]
        region = [x0, y0, x1, y1]
        grew = True
        while grew:
            grew = False
            for (lx0, ly0, lx1, ly1), size, _text in lines:
                if (size <= 8.6 and region[3] - 1 <= ly0 <= region[3] + 8
                        and lx1 > region[0] and lx0 < region[2] and ly1 > region[3]):
                    region[3] = ly1
                    grew = True
        regions.append(region)
    return regions


# Table text is 9 pt (book.typ: `show table: set text(size: 9pt)`); body
# text is 10.2, footnotes and captions 8.5 or less, and the 9 pt running
# head (Cabin) lies outside the clip.
_TABLE_SIZE = (8.8, 9.2)


def _link_marked_line(line, links) -> str:
    """Wrap the actual characters inside each PDF footnote link with a
    sentinel. Use character geometry: embedded superscript glyphs often
    extract as ordinary digits in the same span as the body text."""
    out = []
    active = None
    for span in line["spans"]:
        for char in span["chars"]:
            x0, y0, x1, y1 = char["bbox"]
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            marker = next((i for i, link in enumerate(links)
                           if link["from"].x0 <= cx <= link["from"].x1
                           and link["from"].y0 <= cy <= link["from"].y1), None)
            if marker != active:
                if active is not None:
                    out.append("\x01")
                if marker is not None:
                    out.append("\x01")
                active = marker
            out.append(char["c"])
    if active is not None:
        out.append("\x01")
    return "".join(out)


def _footnote_links(page):
    return sorted((link for link in page.get_links() if link["kind"] == 1),
                  key=lambda link: (round(link["from"].y0, 1), link["from"].x0))


def _typst_page_streams(page, page_number: int, *, linked=False) -> dict[str, list]:
    """One Typst page's text lines by stream, in reading order. A line
    belongs to the region its centre falls in:

    - outside `body_clip` (head and foot bands): dropped;
    - below the footnote rule: "footnotes";
    - inside a figure region (image, caption, credit): "figures";
    - 9 pt serif text: "tables", as (column, text, y) triples, the column
      being the line's left edge measured from the body's. Every line of a
      cell starts at its column's inset, so a cell's lines stay together
      even when its row breaks across a page and the next cell's lines
      come between;
    - otherwise: "body".

    Also "table_rules": the y of every horizontal rule but the footnote
    separator, for `_repeated_header`.
    """
    import pymupdf

    clip = body_clip(page_number)
    lines = []
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_LIGATURES & ~pymupdf.TEXT_PRESERVE_IMAGES
    links = _footnote_links(page) if linked else []
    for block in page.get_text("rawdict", flags=flags)["blocks"]:
        for line in block.get("lines", []):
            spans = [span for span in line["spans"] if any(c["c"].strip() for c in span["chars"])]
            if not spans:
                continue
            text = _link_marked_line(line, links)
            size = max(span["size"] for span in spans)
            serif = not any(span["font"].startswith("Cabin") for span in spans)
            lines.append((line["bbox"], size, text, serif))
    rule_y = _footnote_rule_y(page, clip)
    figures = _figure_regions(page, [(b, size, t) for b, size, t, _ in lines])
    streams: dict[str, list] = {"body": [], "footnotes": [], "figures": [], "tables": [], "note_lines": []}
    for (x0, y0, x1, y1), size, text, serif in lines:
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if not (clip[0] <= cx <= clip[2] and clip[1] <= cy <= clip[3]):
            continue
        if rule_y is not None and cy > rule_y:
            streams["footnotes"].append(text)
            streams["note_lines"].append((cy, text))
        elif any(f[0] <= cx <= f[2] and f[1] <= cy <= f[3] for f in figures):
            streams["figures"].append(text)
        elif serif and _TABLE_SIZE[0] <= size <= _TABLE_SIZE[1]:
            # measured from the body's left edge, which moves with page parity
            streams["tables"].append((round(x0 - clip[0]), text, cy))
        else:
            streams["body"].append(text)
    streams["table_rules"] = sorted(
        item[1].y for drawing in page.get_drawings() for item in drawing["items"]
        if item[0] == "l" and abs(item[1].y - item[2].y) < 0.5
        and (rule_y is None or abs(item[1].y - rule_y) > 0.5))
    return streams


def _repeated_header(page_streams: dict, clip, continued: bool) -> set[int]:
    """Indices (into page_streams["tables"]) of a repeated table header:
    when a table runs on from the page before, Typst sets its header row
    again at the top of this page, between the table's first two rules.
    The original header, on the table's first page, is content and stays."""
    tables = page_streams["tables"]
    rules = page_streams["table_rules"]
    if not (continued and tables and rules and abs(rules[0] - clip[1]) < 1):
        return set()
    below = [y for y in rules if y > rules[0] + 1]
    if not below:
        return set()
    return {i for i, (_col, _text, cy) in enumerate(tables) if rules[0] < cy < below[0]}


def _table_runs_off(page_streams: dict, clip) -> bool:
    """A table reaches the foot of the body on this page (its last rule at
    the bottom of the clip), so it may run on to the next."""
    rules = page_streams["table_rules"]
    return bool(page_streams["tables"] and rules and abs(rules[-1] - clip[3]) < 1)


_TYPST_STREAMS = ("body", "footnotes", "figures", "tables")


def _typst_rendered(doc, *, linked=False) -> dict[str, str]:
    """The PDF's text as streams, each the concatenation of its lines page
    after page: body text runs on across page breaks with no running head,
    footnote, floated figure or table spliced into a sentence; footnotes
    run on across pages, so a footnote Typst breaks over a page is whole.
    Table text runs column by column, so a cell broken over a page is
    whole (cells are separate chunks, so their order does not matter); a
    header row Typst repeats on a continuation page is left out."""
    streams: dict[str, list[str]] = {name: [] for name in _TYPST_STREAMS}
    columns: dict[int, list[str]] = {}
    continued = False
    for index, page in enumerate(doc):
        clip = body_clip(index + 1)
        page_streams = _typst_page_streams(page, index + 1, linked=linked)
        for name in ("body", "footnotes", "figures"):
            streams[name].extend(page_streams[name])
        repeated = _repeated_header(page_streams, clip, continued)
        for i, (column, text, _cy) in enumerate(page_streams["tables"]):
            if i not in repeated:
                columns.setdefault(column, []).append(text)
        continued = _table_runs_off(page_streams, clip)
    streams["tables"] = [line for column in columns.values() for line in column + [""]]
    return {name: "\n".join(lines) for name, lines in streams.items()}


_OPINION_FN_DEF_RE = re.compile(r"^\[(\d+|\*)\]\s+(.*)$")
_MD_FN_DEF_RE = re.compile(r"^\[\^([^\]]+)\]:\s*(.*)$")


def _typst_expected(markdown: str, *, exact: bool = False, linked: bool = False) -> dict[str, str]:
    """Derive printable streams from the reviewed markdown. The exact form
    retains note labels in their original positions and accounts for the
    template's explicit display text (STATUTE and list bullets)."""
    from casebook.figures import figure_caption
    from casebook.typst.bindings import plan_bindings

    lines = markdown.splitlines()
    body = list(lines)
    notes: list[str] = []
    captions: list[str] = []
    replacements = []
    for note in sorted(plan_bindings(markdown), key=lambda n: (n.line, n.offset)):
        body[note.definition] = ""
        continuation = "\n".join(lines[i] for i in note.continuation)
        for i in note.continuation:
            body[i] = ""
        notes.append(f"{note.label} {note.text}" + ("\n" + continuation if continuation else ""))
        if exact:
            marker = f"\x01{note.label}\x01" if linked else note.label
        else:
            marker = _CHUNK_BOUNDARY
        replacements.append((note.line, note.offset, note.marker, marker))
    for line, offset, old, new in sorted(replacements, reverse=True):
        original = body[line]
        body[line] = original[:offset] + new + original[offset + len(old):]

    headers: list[str] = []
    rows: list[str] = []
    in_table = False
    case_scope = False
    role = False
    from casebook.typst.convert import CASE_HEADING_RE, NOTES_HEAD_RE
    for i, line in enumerate(body):
        stripped = line.strip()
        if image := IMAGE_RE.match(stripped):
            cap = figure_caption(image)
            credit = parse_image_attrs(image.group("attrs")).get("credit", "")
            printed = _CHUNK_BOUNDARY.join(c for c in (cap, credit) if c)
            body[i] = ""
            if printed:
                captions.append(printed)
        if re.match(r"^\|.*\|$", stripped):
            (rows if in_table else headers).append(stripped)
            in_table = True
            body[i] = ""
        else:
            in_table = False
        if stripped.startswith(":::"):
            role = stripped != ":::"
        elif not role:
            if stripped.startswith("# "):
                case_scope = False
            elif stripped.startswith("## "):
                case_scope = bool(CASE_HEADING_RE.match(stripped[3:]))
            elif re.match(r"^#{3,4} ", stripped) and NOTES_HEAD_RE.match(stripped.split(" ", 1)[1]):
                case_scope = False
            elif exact and not case_scope and re.match(r"^(?:-\s+|\*\s+(?!\*))", stripped):
                body[i] = "• " + stripped[2:].lstrip()

    boundary = f"\n{_CHUNK_BOUNDARY}\n"
    return {"body": "\n".join(body), "footnotes": boundary.join(notes),
            "figures": boundary.join(captions), "tables": "\n".join(rows),
            "table-headers": "\n".join(headers)}


# Chunks shorter than this are not counted for duplication: a short phrase
# ("Id.", "Part 4") recurs legitimately, and display the template adds
# ("NOTES", a superscript numeral) can repeat it.
_DUPLICATE_MIN_WORDS = 5


# (expected stream, rendered stream, where it prints, check duplication)
_TYPST_CHECKS = (
    ("body", "body", "the rendered PDF", True),
    ("footnotes", "footnotes", "the PDF's footnotes", True),
    ("figures", "figures", "the PDF's figure captions", True),
    ("tables", "tables", "the PDF's tables", True),
    # a header row repeats on every page its table runs onto
    ("table-headers", "tables", "the PDF's tables", False),
)


def _occurrences(chunk: str, text: str, cache: dict, key: str) -> int:
    """Non-overlapping occurrences of `chunk` in `text` that start a word:
    a chunk opening with a letter has no letter directly before it, and
    one opening with a digit no digit. The anchor is what keeps "said."
    from counting as "Id." and a printed footnote "14 text" from counting
    as the expected "4 text"."""
    if (key, chunk) not in cache:
        first, last = chunk[:1], chunk[-1:]
        count, pos = 0, text.find(chunk)
        while pos >= 0:
            before = text[pos - 1] if pos else " "
            # A letter never runs into a word ("said." is not "Id."); a
            # digit never runs into a number ("14 text" is not "4 text").
            # A digit before a letter is a superscript footnote marker the
            # source glues to the next word ("arts.[5]See") and is allowed.
            after = text[pos + len(chunk):pos + len(chunk) + 1]
            if ((first.isalpha() and before.isalpha()) or (first.isdigit() and before.isdigit())
                    or (last.isalpha() and after.isalpha()) or (last.isdigit() and after.isdigit())):
                pos = text.find(chunk, pos + 1)  # mid-word: not a match
            else:
                count += 1
                pos = text.find(chunk, pos + len(chunk))
        cache[key, chunk] = count
    return cache[key, chunk]


def _table_markdown(markdown: str) -> list[list[list[str]]]:
    tables: list[list[list[str]]] = []
    current = None
    for line in markdown.splitlines():
        line = line.strip()
        if re.fullmatch(r"\|.*\|", line):
            if current is None:
                current = []
                tables.append(current)
            if not re.fullmatch(r"\|(\s*:?-{3,}:?\s*\|)+", line):
                current.append([cell.strip() for cell in line[1:-1].split("|")])
        else:
            current = None
    for table in tables:
        n = max((len(row) for row in table), default=0)
        for row in table:
            row.extend([""] * (n - len(row)))
    return tables


def _table_fragments(doc) -> list[tuple[int, float, float, list[list[str]]]]:
    """Read actual table cells from their strokes and text rectangles.

    The Typst template draws continuous vertical boundaries and one full
    horizontal stroke per row. The row/column intersections preserve empty
    cells too. Each page fragment includes its actual repeated header.
    """
    import pymupdf

    fragments = []
    flags = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES
    for page in doc:
        vertical: dict[tuple[float, float], set[float]] = {}
        horizontal = []
        for drawing in page.get_drawings():
            for item in drawing["items"]:
                if item[0] != "l":
                    continue
                _, a, b = item
                if abs(a.x - b.x) < .1 and abs(a.y - b.y) > 5:
                    key = (round(min(a.y, b.y), 1), round(max(a.y, b.y), 1))
                    vertical.setdefault(key, set()).add(round(a.x, 1))
                elif abs(a.y - b.y) < .1:
                    horizontal.append((min(a.x, b.x), max(a.x, b.x), a.y))
        for (top, bottom), xs in sorted(vertical.items()):
            cols = sorted(xs)
            if len(cols) < 2:
                continue
            edges = sorted({round(y, 2) for a, b, y in horizontal
                if abs(a - cols[0]) < .6 and abs(b - cols[-1]) < .6
                and top - .6 <= y <= bottom + .6})
            if len(edges) < 2 or abs(edges[0] - top) > .6 or abs(edges[-1] - bottom) > .6:
                continue
            rows = []
            for y0, y1 in zip(edges, edges[1:]):
                row = []
                for x0, x1 in zip(cols, cols[1:]):
                    row.append(page.get_text(clip=pymupdf.Rect(x0, y0, x1, y1), flags=flags))
                rows.append(row)
            fragments.append((page.number, top, bottom, rows))
    return fragments


def _verify_table_cells(doc, markdown: str, vocabulary: frozenset[str]) -> list[Finding]:
    """Every cell matches its own row and column in the reviewed table.

    A page break may split the final row of one fragment. Rejoin it only
    with the next page's first body row, after verifying the exact repeated
    header, and compare the complete cells. A missing/extra cell or row
    cannot be paid for by equal text elsewhere in the table.
    """
    expected = _table_markdown(markdown)
    actual = _table_fragments(doc)
    at = 0
    for index, table in enumerate(expected):
        if not table:
            continue
        source = [[_exact_text(cell, vocabulary, markdown=True) for cell in row] for row in table]
        pending = None
        row_no = 1
        previous_page = None
        while True:
            if at == len(actual):
                return [Finding("content-loss", "error", f"tables: missing table {index + 1}, row {row_no + 1}")]
            page, top, bottom, rows = actual[at]
            at += 1
            header = [_exact_text(cell, vocabulary) for cell in rows[0]]
            intervening = [] if previous_page is None else list(range(previous_page + 1, page))
            figure_only = all(doc[j].get_image_info() and not _typst_page_streams(doc[j], j + 1)["body"]
                              and not _typst_page_streams(doc[j], j + 1)["tables"] for j in intervening)
            if header != source[0] or (previous_page is not None and
                    (page <= previous_page or not figure_only or abs(top - _presentation().geometry().top) > 1)):
                return [Finding("content-loss", "error", f"tables: unexpected header or continuation in table {index + 1}, PDF page {page + 1}: {header!r}")]
            for row_index, cells in enumerate(rows[1:], 1):
                if pending is not None:
                    cells = [a + "\n" + b for a, b in zip(pending, cells)]
                    pending = None
                rendered = [_exact_text(cell, vocabulary) for cell in cells]
                if row_no >= len(source):
                    return [Finding("content-added", "error", f"tables: extra row in table {index + 1}, PDF page {page + 1}: {rendered!r}")]
                if rendered == source[row_no]:
                    row_no += 1
                    continue
                at_page_end = row_index == len(rows) - 1
                if at_page_end and len(rendered) == len(source[row_no]) and all(
                        s.startswith(a) for s, a in zip(source[row_no], rendered)):
                    pending = cells
                    continue
                col = next((i for i, (a, b) in enumerate(zip(source[row_no], rendered), 1) if a != b), 1)
                return [Finding("content-loss", "error",
                    f"tables: table {index + 1}, row {row_no + 1}, column {col}, PDF page {page + 1}: "
                    f"expected {source[row_no][col - 1][:120]!r}, found {rendered[col - 1][:120]!r}")]
            if row_no == len(source) and pending is None:
                break
            previous_page = page
    if at < len(actual):
        return [Finding("content-added", "error", f"tables: unexpected additional table on PDF page {actual[at][0] + 1}")]
    return []


def _pixel_identity(pixmap):
    """Decoded image identity rather than compressed-stream bytes. Typst
    can change PNG compression and separate an alpha channel in the PDF."""
    import pymupdf
    from hashlib import sha256

    pix = pixmap
    if pix.alpha and all(a == 255 for a in pix.samples[pix.n - 1::pix.n]):
        pix = pymupdf.Pixmap(pix, 0)
    if pix.colorspace and pix.colorspace.n not in (1, 3):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    return (pix.width, pix.height, pix.n, sha256(pix.samples).hexdigest())


def _verify_images(doc, markdown: str, base_dir, asset_bytes) -> list[Finding]:
    from pathlib import Path
    import pymupdf

    expected = [IMAGE_RE.match(line.strip()) for line in markdown.splitlines()]
    expected = [m for m in expected if m]
    actual = [(page, info) for page in doc for info in page.get_image_info(xrefs=True)]
    if len(expected) != len(actual):
        return [Finding("figure-identity", "error", f"expected {len(expected)} figures but PDF contains {len(actual)} images")]
    if base_dir is None and asset_bytes is None:
        return []  # a standalone text-only check has no approved asset bytes
    findings = []
    for match, (page, info) in zip(expected, actual):
        path = (Path(base_dir or ".") / match.group("src").strip()).resolve()
        try:
            data = asset_bytes[path] if asset_bytes is not None else path.read_bytes()
            approved = pymupdf.Pixmap(data)
            xref = info["xref"]
            embedded = pymupdf.Pixmap(doc, xref)
            kind, mask = doc.xref_get_key(xref, "SMask")
            if kind == "xref":
                embedded = pymupdf.Pixmap(embedded, pymupdf.Pixmap(doc, int(mask.split()[0])))
            if _pixel_identity(approved) != _pixel_identity(embedded):
                findings.append(Finding("figure-identity", "error",
                    f"PDF page {page.number + 1}: embedded image differs from approved asset {match.group('src')!r}"))
        except (OSError, KeyError, ValueError, RuntimeError) as exc:
            findings.append(Finding("figure-identity", "error",
                f"could not establish image identity for {match.group('src')!r}: {exc}"))
    return findings


def _exact_text(text: str, vocabulary: frozenset[str], *, markdown=False) -> str:
    if markdown:
        text = " ".join(_sentences(text, renderer="typst", exact=True))
    text = text.replace(_CHUNK_BOUNDARY, " ")
    # Typst encodes discretionary hyphens in the text layer as U+00AD.
    # Preserve hard hyphens and case, including within claims and symbols.
    text = _SOFT_HYPHEN_RE.sub("", text)
    text = _LINE_END_HYPHEN_RE.sub("-", text)
    text = _LINE_END_DASH_RE.sub(r"\1", text)
    text = _LINE_END_BREAK_RE.sub("", text)
    return re.sub(r"\s+", " ", text.translate(_QUOTE_FOLD)).strip()



def _exact_rendered(text: str, expected: str, vocabulary: frozenset[str]) -> str:
    """Unwrap only source-identical URLs across physical PDF line breaks.

    Typst allows URL breaks after a period or other URL punctuation. An
    ordinary added space inside a URL must still fail comparison. Matching
    the complete approved URL, with optional newlines at punctuation, also
    preserves the exact host and path (including case and digits).
    """
    for url in dict.fromkeys(re.findall(r"https?://[^\s]+", expected)):
        parts = [part for part in re.split(r"(?<=[./?&=:_-])", url) if part]
        if len(parts) < 2:
            continue
        match = r"(?<!\w)" + r"(?:[ \t]*\n[ \t]*)?".join(map(re.escape, parts))
        match += r"(?=$|\s|[)\],.;])"
        text = re.sub(match, lambda item: url if "\n" in item.group() else item.group(), text)
    return _exact_text(text, vocabulary)


def _ordered_text_findings(expected: str, actual: str, stream: str) -> list[Finding]:
    """A bidirectional, ordered check. Report a bounded local context;
    sequence equality itself does not depend on the diff heuristic."""
    if expected == actual:
        return []
    source, rendered = expected.split(), actual.split()
    matcher = SequenceMatcher(None, source, rendered, autojunk=True)
    findings = []
    for op, start, stop, a, b in matcher.get_opcodes():
        if op == "equal":
            continue
        context = " ".join(source[max(0, start - 5):min(len(source), stop + 5)])[:180]
        lost = " ".join(source[start:stop])[:180]
        added = " ".join(rendered[a:b])[:180]
        if lost:
            findings.append(Finding("content-loss", "error",
                f"ordered text in {stream} differs from markdown: expected {lost!r}; "
                f"found {added!r}. Context: {context!r}"))
        if added:
            findings.append(Finding("content-added", "error",
                f"unexpected or out-of-order text in {stream}: {added!r}. Context: {context!r}"))
        if len(findings) >= 20:
            break
    if not findings:  # differing whitespace adjacent to a sentinel or symbol
        findings.append(Finding("content-order", "error", f"text order differs in {stream}"))
    return findings


def _verify_note_links(doc, markdown: str, vocabulary: frozenset[str], links: list) -> list[Finding]:
    from casebook.typst.bindings import plan_bindings

    notes = sorted(plan_bindings(markdown), key=lambda n: (n.line, n.offset))
    if len(notes) != len(links):
        return [Finding("footnote-binding", "error", f"expected {len(notes)} footnote links, found {len(links)}")]
    if not notes:
        return []
    lines = markdown.splitlines()
    # Typst anchors each note above its first line by 13.8 pt. The
    # preceding note's final line centre is only 3.3 pt below that anchor;
    # use a cut within the gap so adjacent notes never exchange a line.
    destinations = [(link["page"], link["to"].y + 8) for link in links]
    ordered = sorted(destinations)
    actual_lines = [(p.number, y, text) for p in doc
                    for y, text in _typst_page_streams(p, p.number + 1)["note_lines"]]
    results = []
    for note, destination in zip(notes, destinations):
        rank = ordered.index(destination)
        stop = ordered[rank + 1] if rank + 1 < len(ordered) else (len(doc), 0)
        rendered = "\n".join(text for page, y, text in actual_lines if destination <= (page, y) < stop)
        body = "\n".join([f"{note.label} {note.text}", *(lines[i] for i in note.continuation)])
        expected = _exact_text(body, vocabulary, markdown=True)
        if expected != _exact_rendered(rendered, expected, vocabulary):
            results.append(Finding("footnote-binding", "error",
                f"marker {note.marker!r} at markdown line {note.line + 1} links to the wrong note; "
                f"PDF page {destination[0] + 1}, expected {expected[:150]!r}, got {rendered[:150]!r}"))
    return results


def _verify_typst(doc, markdown: str, vocabulary: frozenset[str], base_dir=None,
                  asset_bytes=None, require_footnote_links=False) -> list[Finding]:
    """Verify ordered, case-sensitive body, note and figure text; table
    cell associations; decoded image identity; and actual note links when
    present. On failure, the older chunk checks supply extra sentence-level
    diagnostic context, without determining whether the PDF passes."""
    rendered_raw = _typst_rendered(doc)
    rendered = {name: _normalise(text, vocabulary) for name, text in rendered_raw.items()}
    expected = _typst_expected(markdown)
    links = [link for page in doc for link in _footnote_links(page)]
    exact = _typst_expected(markdown, exact=True, linked=bool(links))
    linked_streams = _typst_rendered(doc, linked=True) if links else rendered_raw
    findings: list[Finding] = []
    if links or require_footnote_links:
        findings.extend(_verify_note_links(doc, markdown, vocabulary, links))
    for stream in ("body", "footnotes", "figures"):
        source_text = _exact_text(exact[stream], vocabulary, markdown=True)
        page_text = _exact_rendered(linked_streams[stream], source_text, vocabulary)
        findings.extend(_ordered_text_findings(source_text, page_text, stream))
    findings.extend(_verify_table_cells(doc, markdown, vocabulary))
    findings.extend(_verify_images(doc, markdown, base_dir, asset_bytes))
    if not findings:
        return findings
    cache: dict = {}
    for stream, target, where, check_duplicates in _TYPST_CHECKS:
        sentences = _sentences(expected[stream], renderer="typst")
        normalised = [_normalise(s, vocabulary) for s in sentences]
        page_text = rendered[target]
        # one string per chunk-bounded segment, joined by a separator no
        # chunk contains (chunks carry no NUL)
        source_segments = _CHUNK_BOUNDARY.join(
            seg.strip() for seg in " ".join(normalised).split(_CHUNK_BOUNDARY))
        source_text = re.sub(r" +", " ", " ".join(normalised).replace(_CHUNK_BOUNDARY, " "))
        for sentence, norm in zip(sentences, normalised):
            chunks = _chunks(norm)
            if any(_occurrences(c, page_text, cache, f"page:{target}")
                   < _occurrences(c, source_segments, cache, f"segments:{stream}")
                   for c in chunks):
                findings.append(Finding(
                    "content-loss", "error",
                    f"text present in markdown but absent from {where}: "
                    f"{sentence[:100]!r}"))
                continue
            if check_duplicates and any(
                    len(c.split(" ")) >= _DUPLICATE_MIN_WORDS
                    and _occurrences(c, page_text, cache, f"page:{target}")
                    > _occurrences(c, source_text, cache, f"source:{stream}")
                    for c in chunks):
                findings.append(Finding(
                    "content-duplicated", "error",
                    f"text printed in {where} more often than the "
                    f"markdown has it: {sentence[:100]!r}"))
    return findings


def verify_pdf(pdf_path, markdown: str, renderer: str | None = None, *,
               base_dir=None, asset_bytes=None, require_footnote_links=False,
               statute_callout=True, options: EditorialOptions | None = None) -> list[Finding]:
    """Check the PDF a student actually receives against reviewed markdown.
    `options` are the editorial options it was rendered under (trim,
    Notes banner, court line); None means the neutral defaults.
    `statute_callout=False` for a range whose statute blocks carry no
    "STATUTE:" label (the statutes appendix).

    Typst verification compares the complete ordered text of the body,
    footnotes and floated captions, in both directions. It preserves case
    and hard hyphens, folds equivalent quotes, removes discretionary soft
    hyphens and normalizes layout whitespace and explicitly generated
    headings and labels. Table strokes define actual row and column cells;
    repeated headers and rows split by pagination are handled explicitly.
    For figures, pass the original `base_dir` and optional `asset_bytes`
    (resolved Path keys, immutable original file bytes) to verify the
    decoded embedded image against the approved asset. The body and image
    count still match in text-only standalone verification. PDF footnote
    links identify actual reference positions and full note destinations.
    Set `require_footnote_links=True` for a linked proof before producing
    the link-free KDP interior; the final print PDF still receives the
    ordered note and reference text checks.

    `renderer` is detected from page dimensions when omitted. ReportLab's
    legacy verifier checks source sentence survival with word boundaries.
    """
    import pymupdf

    vocabulary = _vocabulary(markdown)
    presentation = _PRESENTATION.set(options)
    try:
        return _verify_pdf(pdf_path, markdown, renderer, vocabulary, base_dir, asset_bytes,
                           require_footnote_links, statute_callout)
    finally:
        _PRESENTATION.reset(presentation)


def _verify_pdf(pdf_path, markdown, renderer, vocabulary, base_dir, asset_bytes,
                require_footnote_links, statute_callout) -> list[Finding]:
    import pymupdf

    with pymupdf.open(str(pdf_path)) as doc:
        if renderer is None:
            renderer = _detect_renderer(doc)
        if renderer == "typst":
            # a sentence the source repeats reports one shortfall once
            token = _STATUTE_CALLOUT.set(statute_callout)
            try:
                return list(dict.fromkeys(_verify_typst(doc, markdown, vocabulary, base_dir,
                                                        asset_bytes, require_footnote_links)))
            finally:
                _STATUTE_CALLOUT.reset(token)
        if renderer != "reportlab":
            raise ValueError(f"unknown renderer {renderer!r}")
        rendered = _normalise(
            " ".join(page.get_text(clip=_REPORTLAB_BODY_CLIP) for page in doc), vocabulary)

    findings: list[Finding] = []
    for sentence in _sentences(markdown):
        normalised = _normalise(sentence, vocabulary)
        if any(_occurrences(chunk, rendered, {}, "reportlab") == 0 for chunk in _chunks(normalised)):
            findings.append(
                Finding(
                    "content-loss",
                    "error",
                    f"text present in markdown but absent from the rendered "
                    f"PDF: {sentence[:100]!r}",
                )
            )
    return findings
