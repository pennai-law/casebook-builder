"""Mechanical checks. Spec section 8, items 1-6."""

from __future__ import annotations

import re
from typing import NamedTuple

from casebook.assemble import (
    DELETION_NOTICE,
    ELLIPSIS,
    QUOTE_BLOCK_MIN_WORDS,
    ROLE_FENCE_RE,
    _apply_fixes,
    _crosses_paragraph,
    _find,
    _join_pieces,
    _renumber_footnotes,
    assemble,
    figure_markdown,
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
from casebook.specs import SpecError, validate_spec

PLACEHOLDER_PATTERNS = (
    r"\bTODO\b", r"\bTBD\b", r"\bFIXME\b",
    r"\[missing\b", r"\bfill (?:this )?in\b", r"\bplaceholder\b",
)


class Finding(NamedTuple):
    check: str
    severity: str
    message: str


def _expected_markdown(spec: dict, raw: str) -> str:
    """Independently re-derive the markdown the spec entails from raw text.

    Mirrors assemble()'s block walk, but is a separate implementation so the
    provenance check does not trust assemble's own bookkeeping (its audit
    dict) -- only the spec and the raw text it was given. Anchor resolution
    reuses `_find` (a shared primitive); the rest of the walk -- cursor
    advance, ellipsis flushing, insert/heading formatting, footnote
    renumbering -- is re-derived here rather than delegated to assemble().
    """
    working, _ = _apply_fixes(raw, spec.get("fixes", {}))
    source_labels = source_footnote_labels(working)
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
            _append(ELLIPSIS, join)
            pending_ellipsis = False

    for block in spec["blocks"]:
        kind = block["type"]

        if kind == "keep":
            start = _find(working, block["start"], cursor, "keep start")
            end = _find(working, block["end"], start, "keep end") + len(block["end"])
            join = _join_for(start)
            if starts_footnote_block(working[start:end], source_labels):
                pending_ellipsis = False  # no ellipsis before the notes
            flush_ellipsis(join)
            role = block.get("role")
            text = working[start:end]
            kept.append(text)
            if role == "quote":
                text, _ = lift_quotation(text)
            _append(text, "para" if role else join, role)
            cursor = end
            last_real_end = end
            gap_open = False

        elif kind == "omit":
            start = _find(working, block["start"], cursor, "omit start")
            end = _find(working, block["end"], start, "omit end") + len(block["end"])
            notice = block["notice"]
            gap_open = True
            if notice == "ellipsis":
                pending_ellipsis = True
            elif notice == "deletion-notice":
                flush_ellipsis(_join_for(start))
                _append(
                    DELETION_NOTICE.format(
                        author=block["author"],
                        kind="dissenting"
                        if block["opinion_type"] == "dissent"
                        else "concurring",
                    ),
                    "para",
                )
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
            pending_ellipsis = False  # no ellipsis directly before a heading
            _append("#" * block["level"] + " " + block["text"], "para")
            last_real_end = cursor
            gap_open = False

        elif kind == "footnote":
            if block["action"] == "renumber":
                renamed_footnotes[block["label"]] = block["new_label"]

    # No ellipsis as the excerpt's last block: a pending one is dropped.
    markdown = _join_pieces(pieces, joins)
    markdown = _expected_with_figures(markdown, kept, figures)
    markdown = _renumber_footnotes(markdown, renamed_footnotes)
    # Companion rule 20, in assemble()'s order: last, after every anchor and
    # figure has resolved against the raw text.
    markdown, _ = strip_star_pages(markdown)
    markdown, _ = strip_orphan_footnote_markers(
        markdown, {renamed_footnotes.get(label, label) for label in source_labels}
    )
    markdown, _ = strip_citations(markdown, spec.get("strip_citations", []))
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
        if sum(t.count(anchor) for t in kept) != 1 or markdown.count(anchor) != 1:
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


def verify_case(spec: dict, raw: str) -> list[Finding]:
    findings: list[Finding] = []

    # 1. Schema validation.
    try:
        validate_spec(spec)
    except SpecError as exc:
        return [Finding("schema", "error", str(exc))]

    result = assemble(spec, raw)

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
                "warning",
                f"raw text was rewritten before extraction ({raw.count(source)}x): "
                f"{source!r} -> {replacement!r}",
            )
        )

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
    expected = _expected_markdown(spec, raw)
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

    # 7. Lint (warnings only): back-references whose antecedent was cut
    #    (rule 22) and caption material kept before the judge line (rule 26).
    findings.extend(_lint_back_references(spec, raw))
    findings.extend(_lint_role_spans(spec, raw))
    findings.extend(_lint_caption_before_judge(spec, result.markdown))
    findings.extend(_lint_quotations(result.markdown, spec["id"]))

    return findings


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
        if s == "::: quote":
            flush()
            body: list[str] = []
            i += 1
            while i < len(lines) and lines[i].strip() != ":::":
                body.append(lines[i])
                i += 1
            units.append(("quote-role", "\n".join(body).strip()))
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


def _lint_quotations(text: str, label: str) -> list[Finding]:
    """Companion rule 27, as warnings: a quotation of QUOTE_BLOCK_MIN_WORDS
    or more words belongs in a block quote; a shorter block quote belongs
    inline; and a block quote carries no outer quotation marks."""
    findings = []
    for kind, unit in _quotation_units(text):
        if kind == "para":
            for quotation in _top_level_quotations(unit):
                words = quote_word_count(quotation)
                if words >= QUOTE_BLOCK_MIN_WORDS:
                    findings.append(Finding(
                        "long-inline-quote", "warning",
                        f"{label}: inline quotation of {words} words "
                        f"(block-quote threshold is {QUOTE_BLOCK_MIN_WORDS}): "
                        f"{quotation.strip()[:60]!r}",
                    ))
            continue
        words = quote_word_count(unit)
        first = unit[:60]
        if words < QUOTE_BLOCK_MIN_WORDS:
            findings.append(Finding(
                "short-block-quote", "warning",
                f"{label}: block quote of {words} words "
                f"(under {QUOTE_BLOCK_MIN_WORDS}; set it inline): {first!r}",
            ))
        if outer_quotation_marks(unit, strict=False) is not None:
            findings.append(Finding(
                "quoted-block-quote", "warning",
                f"{label}: block quote still wrapped in quotation marks: {first!r}",
            ))
    return findings


def _lint_caption_before_judge(spec: dict, markdown: str) -> list[Finding]:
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
        if not text or text.startswith(("#", "![")) or text == ELLIPSIS:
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


def verify_unit(unit: dict, components: dict[str, str]) -> list[Finding]:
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
        findings.extend(_lint_quotations(components[path], path))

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


def _normalise(text: str) -> str:
    """Lowercase and collapse all whitespace runs (including newlines) to a
    single space. Used to compare markdown prose against PDF-extracted text,
    where line-wrap boundaries insert or drop whitespace unpredictably."""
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


def _sentences(markdown: str) -> list[str]:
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
    """
    text = markdown
    text = re.sub(r"(?m)^:::\s*$", "", text)
    text = re.sub(r"(?m)^:::(?:statute|claim)\s*(.*)$", r"\1", text)
    text = IMAGE_LINE_RE.sub(_figure_as_typeset, text)
    text = re.sub(r"(?m)^\\newpage\s*$", "", text)
    text = re.sub(r"(?m)^---\s*$", "", text)
    text = re.sub(r"(?m)^#\s+(.+)$", _part_heading_as_typeset, text)
    text = re.sub(r"(?m)^##\s+(.+)$", _case_heading_as_typeset, text)
    text = re.sub(r"(?m)^#{1,6}\s+", "", text)
    text = re.sub(r"(?m)^>\s*", "", text)
    # Pipe tables: render.py typesets each cell as its own paragraph, so the
    # separator row disappears and a cell boundary is a chunk boundary, not
    # adjacent prose. Bullets: the "- " marker becomes a typeset bullet.
    text = re.sub(r"(?m)^\|(\s*:?-{3,}:?\s*\|)+\s*$", "", text)
    text = re.sub(
        r"(?m)^\|(.*)\|\s*$",
        lambda m: _CHUNK_BOUNDARY.join(c.strip() for c in m.group(1).split("|")) + _CHUNK_BOUNDARY + ".",
        text,
    )
    # The typeset bullet glyph sits between items, so each item starts a new chunk.
    text = re.sub(r"(?m)^(?:-\s+|\*\s+(?!\*))", _CHUNK_BOUNDARY, text)
    text = re.sub(r"(?m)^\[\^[^\]]+\]:\s*", "", text)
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


# Clip rectangle for the body frame render.py lays running text out in
# (see render.py's Frame(LEFT_MARGIN, BOTTOM_MARGIN, ...)), expressed in
# pymupdf's top-left-origin page coordinates rather than PDF/reportlab's
# bottom-left-origin ones -- pymupdf flips the y-axis for you, so the
# frame's reportlab y-span [BOTTOM_MARGIN, PAGE_HEIGHT - TOP_MARGIN]
# (measured up from the bottom) becomes [TOP_MARGIN, PAGE_HEIGHT -
# BOTTOM_MARGIN] (measured down from the top) here. Validated empirically
# against a real rendered page, not derived from arithmetic alone: with
# this clip, `make_draw_running_page`'s running head and folio (drawn well
# outside the frame, on a baseline 0.6in from the top against a 0.9in top
# margin; nothing is drawn below the frame) are excluded from every content
# page's extracted text, while every body paragraph -- including ones
# running to a page's last visible line -- survives intact.
_BODY_CLIP = (LEFT_MARGIN, TOP_MARGIN, PAGE_WIDTH - RIGHT_MARGIN, PAGE_HEIGHT - BOTTOM_MARGIN)


def verify_pdf(pdf_path, markdown: str) -> list[Finding]:
    """Check that every substantial sentence of the assembled markdown
    survived rendering into the PDF a student actually receives.

    This is deliberately one-directional: markdown -> PDF. Content the
    renderer adds that markdown never contained -- the title page, the
    version stamp, running headers, a legacy figure's alt-text caption -- is
    never flagged, because this check is not a diff of the two documents, only a
    check that nothing was lost on the way to the page.

    Errs toward false alarms over false passes: a sentence is flagged the
    moment any one of its word-chunks is missing from the rendered text,
    rather than only when the whole sentence is missing. A check that can
    be satisfied by partial survival would pass PDFs that dropped half a
    paragraph at a page break -- exactly the defect class this check exists
    to catch.

    Text is extracted clipped to the body frame (`_BODY_CLIP`) rather than
    from the whole page, so the running head `make_draw_running_page`
    draws on every content page is never joined into the middle of a
    sentence that happens to wrap a page -- which is the ordinary case for
    any sentence near a page break, not a rare one.
    """
    import pymupdf

    doc = pymupdf.open(str(pdf_path))
    rendered = _normalise(" ".join(page.get_text(clip=_BODY_CLIP) for page in doc))
    doc.close()

    findings: list[Finding] = []
    for sentence in _sentences(markdown):
        normalised = _normalise(sentence)
        if any(chunk not in rendered for chunk in _chunks(normalised)):
            findings.append(
                Finding(
                    "content-loss",
                    "error",
                    f"text present in markdown but absent from the rendered "
                    f"PDF: {sentence[:100]!r}",
                )
            )
    return findings
