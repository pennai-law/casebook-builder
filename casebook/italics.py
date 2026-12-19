"""Italicize case names and Id. in assembled opinion text.

West- and CourtListener-sourced opinions reach the engine with no italics
(fetch drops every inline tag), but the a commercial casebook casebook this book follows
sets case names, Id., Ibid. and supra in italics in opinion text, block
quotes included. Signals ("See", "Cf.") stay roman.

The stage runs last in `assemble()`, after `strip_citations`, and verify's
`_expected_markdown` calls the same function, so provenance still compares
exactly. A spec controls it with three keys:

  "italicize_case_names": false  -- turn off full-name detection (default on)
  "italicize": [...]             -- literal strings (short forms such as
                                    "Graham", or a full name the regex gets
                                    wrong) italicized wherever they occur as
                                    whole words
  "no_italicize": [...]          -- suppress any hit whose text contains one
                                    of these strings

Id., id., Ibid. and supra are always on (a "no_italicize" entry can still
suppress them).

Guards. Only `*` pairs are inserted, so the stage must never upset how
`inline.paired_emphasis_positions` pairs a paragraph's delimiters:
  - a span inside existing emphasis (`*Darby v. Betton*`, bold) is skipped;
  - a line whose emphasis delimiters do not pair is left untouched;
  - a name that opens on a digit ("3M Co. v.") is skipped, since `*3` reads
    as star pagination; so is a span touching another `*`.
Never touched: headings, `:::` fence lines, figure lines, and the bodies of
claim, statute, subdivision and disposition fences. Quote fences are
italicized, as a commercial casebook does in quoted opinion text.
"""

from __future__ import annotations

import re

from casebook.inline import _is_emphasis_delimiter, paired_emphasis_positions

# --- the case-name regex (research approach "b2", 98/100 exact on Part 4) -------

# A party-name token: a capitalised word (abbreviations and "&" included), a
# camel-case name that opens lower-case ("eBay", "buySAFE"), or one of the
# lower-case particles names carry.
_W = (
    r"(?:[A-Z][\w'\u2019.&-]*|[a-z]+[A-Z][\w'\u2019.&-]*|&|of|de|du|la|the|for"
    r"|and|ex rel\.|[A-Z]\.)"
)
_PARTY = rf"{_W}(?:,? {_W}){{0,9}}?"
_TAIL = r"(?:,? (?:Inc|Co|Corp|Ltd|LLC|L\.P|S\.A|S\.L|N\.A|P\.C)(?: ?\.)?)*"
_REPORTER = (
    r"\d{1,4} (?:U\. ?S\.|S\. ?Ct\.|F\. ?(?:2d|3d|4th)|F\. ?Supp\.(?: ?[23]d)?"
    r"|F\. App'x|Fed\. ?Appx\.|How\.|Wall\.|Pet\.|Wheat\.|C\.C\.P\.A\.|CCPA"
    r"|USPQ|U\.S\.P\.Q\.)"
)
_CITE = (
    rf"(?=,? (?:{_REPORTER}|-{{2,4}} ?(?:F\. ?|U\. ?S\.|S\. ?Ct\.)|\d{{1,4}} [A-Z][\w. ']{{1,20}} \d|No\. |supra"
    rf"|\d{{4}} WL ))"
)
_VS = r",? v\. "
# With a citation after it.
_VS_CITED_RE = re.compile(
    rf"(?<![\w'\u2019.-])(?P<n>{_PARTY}{_TAIL}{_VS}{_PARTY}{_TAIL}){_CITE}"
)
_PREFIXED_CITED_RE = re.compile(
    rf"(?<![\w])(?P<n>(?:In re|Ex parte|Application of) {_PARTY}{_TAIL}){_CITE}"
)
# Without one: the name ends at a comma, parenthesis, sentence end or "and".
_END = (
    r"(?=,| \(|\.\s|\.$|;| and | decided"
    r"| (?:held|holds|found|finds|concluded|stated|explained|noted|reasoned)\b|$)"
)
_VS_BARE_RE = re.compile(
    rf"(?<![\w'\u2019.-])(?P<n>{_PARTY}{_TAIL}{_VS}{_W}(?: {_W}){{0,9}}?{_TAIL}){_END}",
    re.M,
)
# "In re X" / "Ex parte X" with no cite; the party must open on a capital
# ("Application of" in prose is too common to take uncited).
_PREFIXED_BARE_RE = re.compile(
    rf"(?<![\w])(?P<n>(?:In re|Ex parte) [A-Z][\w'\u2019.&-]*(?:,? {_W}){{0,9}}?{_TAIL}){_END}",
    re.M,
)

# Words that can open a match but belong to the sentence, not the name.
_LEAD_RE = re.compile(
    r"^(?:(?:In|See also|See generally|See|Cf\.|But see|But|Accord|Compare|E\.g\.,?"
    r"|Also|Since|Finally|And|The|As|Thus|Under|After|Unlike|Like|Following"
    r"|Citing|Quoting|quoting|citing|of|de|du|la|the|for)[ ,]+)+"
)
# A signal later in the plaintiff's part starts a new sentence or clause:
# "the PTO. See Jacuzzi v. ..." -> the name starts at "Jacuzzi".
_INNER_SIGNAL_RE = re.compile(
    r"(?:^|[.,;:] )(?:See also|See generally|See|Cf\.|But see|Compare|Accord|In"
    r"|Citing|Quoting|E\.g\.,) "
)
# A final abbreviation whose period the bare regex left outside the name
# ("Cook Chemical Co" + ". The").
_ABBREV_END_RE = re.compile(
    r"(?:\b(?:Co|Inc|Corp|Ltd|Bros|Mfg|Ass'n|Int'l|Cos|Assocs|Labs|Pharms?|Techs"
    r"|Sys|Indus|Prods|Elecs|Mach|Equip|Sup|R|Ry|Cal|Am|Mich|Ill)|\b[A-Z])$"
)

_ALWAYS_RE = re.compile(r"(?<![\w.])(?:Id|id|Ibid|ibid)\.|(?<![\w])supra(?![\w])")

# Lines and fenced bodies the stage never touches.
_FENCE_OPEN_RE = re.compile(r"^:::\s*(\w+)")
_SKIP_FENCES = frozenset({"claim", "statute", "subdivision", "disposition"})
_FN_DEF_RE = re.compile(r"^\[\^[^\]\s]+\]:\s*")
# Spans inside a line that are never touched: links, footnote references,
# code spans.
_PROTECTED_INLINE_RE = re.compile(r"\[[^\]]*\]\([^)]*\)|\[\^[^\]\s]+\]|`[^`]*`")


# Words a period can follow inside a case name: party abbreviations
# (Bluebook T6), single initials, and anything with an inner period
# ("U.S", "L.P").
_ABBREVIATIONS = frozenset("""
Co Cos Inc Corp Ltd LLC Mfg Servs Serv Labs Lab Bros Ass'n Ass’n Int'l Int’l
Assocs Assoc Pharms Pharm Techs Tech Sys Indus Prods Prod Elecs Elec Mach Equip
Sup Ry Cal Am Mich Ill Mass Pa Tex Fla Ga Va Wis Minn Del Conn Dist Ct Comm'n
Comm’n Dep't Dep’t Bd Univ Sec Chem Gen Nat'l Nat’l Ins Mut Fed Hosp
Med Mgmt Commc'ns Commc’ns Inv Invs Enters Grp Distrib Mktg Res Sols
No Nos Envtl Fin Auth Admin Adm'r Ctr Cty Twp Gov't Gov’t Dev
Transp Tel Prop Props Rd Ref Sch Soc'y Soc’y Sur Sav Indem
rel Atl All Auto Off Cnty Electrs Pat Cont'l Cont’l Eng'g Eng’g Dr
""".split())


def _is_abbreviation(word: str) -> bool:
    return len(word) == 1 or "." in word or word in _ABBREVIATIONS


def _clean_case_span(text: str, start: int, end: int, bare: bool = False) -> tuple[int, int]:
    """Trim sentence words off the front of a matched name and pull a final
    abbreviation's period inside it."""
    name = text[start:end]
    v = re.search(_VS, name)
    plaintiff = name[: v.start()] if v else ""
    if v:
        inner = None
        for inner in _INNER_SIGNAL_RE.finditer(plaintiff):
            pass
        cut = inner.end() if inner is not None and inner.end() < len(plaintiff) else 0
        # A sentence ends at a full word's period ("in England. Lewis v.");
        # abbreviations in names are short ("Co.", "Pharms.").
        for m in re.finditer(r"\b[A-Za-z]{7,}\. (?=[A-Z])", plaintiff):
            cut = max(cut, m.end())
        # An exhibit list before the name: "Br. at Exs. J, K, Contour IP
        # Holding, LLC v. GoPro" -> the name starts at "Contour".
        for m in re.finditer(r"\bExs?\. (?:[A-Z]\d*, )*[A-Z]\d*,? (?=[A-Z])", plaintiff):
            cut = max(cut, m.end())
        # A clause that names a court or office before the case: "the
        # District Court for the Eastern District of X, Burroughs v. ..."
        for m in re.finditer(r", (?=[A-Z])", plaintiff[cut:]):
            if " the " in f" {plaintiff[cut:cut + m.start()]} ":
                cut += m.end()
                break
        if cut:
            start += cut
            name = text[start:end]
    if v:
        # A reporter-era court identifier is citation information, not a party.
        court_tail = re.search(r",\s*C\.\s*C\.(?:[A-Za-z. ]*)$", text[start:end])
        if court_tail:
            end = start + court_tail.start()
    if v and bare:
        # A bare name (no citation to end it) stops at an interior sentence
        # end on the defendant's side -- a period after a word that is not
        # an abbreviation, then a capital
        # ("Smith v. Jones. Next, ..."), and a sentence-final period after
        # such a word stays roman ("Parker v. Flook.").
        v = re.search(_VS, name)
        d0 = start + v.end()
        for m in re.finditer(r"([A-Za-z][\w'\u2019-]*)\.(?= [A-Z])", text[d0:end]):
            if not _is_abbreviation(m.group(1)):
                end = d0 + m.end(1)
                break
        last = re.search(r"([A-Za-z][\w'\u2019.-]*)\.$", text[d0:end])
        if last and not _is_abbreviation(last.group(1)):
            end -= 1
    lead = _LEAD_RE.match(name)
    if lead and not name.startswith(("In re ", "Ex parte ")):
        start += lead.end()
    if text[end : end + 1] == "." and _ABBREV_END_RE.search(text[start:end]):
        end += 1
    return start, end


def _case_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for regex in (_VS_CITED_RE, _PREFIXED_CITED_RE, _VS_BARE_RE, _PREFIXED_BARE_RE):
        for m in regex.finditer(text):
            s, e = m.span("n")
            if regex in (_VS_CITED_RE, _VS_BARE_RE):
                s, e = _clean_case_span(text, s, e, bare=regex is _VS_BARE_RE)
            elif text[e : e + 1] == "." and _ABBREV_END_RE.search(text[s:e]):
                e += 1
            if s >= e or " v. " not in text[s:e] and regex in (_VS_CITED_RE, _VS_BARE_RE):
                continue
            # The bare patterns only add names the cited ones missed.
            if regex in (_VS_BARE_RE, _PREFIXED_BARE_RE) and any(
                a < e and s < b for a, b in spans
            ):
                continue
            spans.append((s, e))
    return spans


def _literal_spans(text: str, needle: str) -> list[tuple[int, int]]:
    pattern = re.compile(rf"(?<![\w]){re.escape(needle)}(?![\w])")
    return [m.span() for m in pattern.finditer(text)]


def _protected(line: str) -> list[tuple[int, int]] | None:
    """Spans of `line` already in emphasis, links and references; None when
    the line's delimiters don't pair (the line is then left alone)."""
    bold = paired_emphasis_positions(line, "**")
    masked = list(line)
    for p in bold:
        masked[p] = masked[p + 1] = "\x02"
    masked_line = "".join(masked)
    # Every delimiter, paired or not: an odd count means some `*` will be
    # left literal, and a new pair would change which ones.
    single = [
        i for i, ch in enumerate(masked_line)
        if ch == "*" and _is_emphasis_delimiter(masked_line, i, "*")
    ]
    bold_all = [
        m.start() for m in re.finditer(r"\*\*", line)
        if _is_emphasis_delimiter(line, m.start(), "**")
    ]
    if len(single) % 2 or len(bold_all) % 2:
        return None
    spans = [(bold[k], bold[k + 1] + 2) for k in range(0, len(bold), 2)]
    spans += [(single[k], single[k + 1] + 1) for k in range(0, len(single), 2)]
    spans += [m.span() for m in _PROTECTED_INLINE_RE.finditer(line)]
    return spans


def _italicize_line(line: str, spec: dict, entries: list[dict]) -> str:
    prefix = ""
    fn = _FN_DEF_RE.match(line)
    if fn:
        prefix, line = line[: fn.end()], line[fn.end():]
    if not any(ch.isalpha() for ch in line):
        return prefix + line

    candidates: list[tuple[int, int, str]] = []
    for m in _ALWAYS_RE.finditer(line):
        candidates.append((m.start(), m.end(), "id" if m.group(0) != "supra" else "supra"))
    if spec.get("italicize_case_names", True):
        candidates += [(s, e, "case-name") for s, e in _case_spans(line)]
    for needle in spec.get("italicize", []):
        candidates += [(s, e, "short-form") for s, e in _literal_spans(line, needle)]
    if not candidates:
        return prefix + line

    suppress = spec.get("no_italicize", [])
    candidates = [c for c in candidates if not any(n in line[c[0]:c[1]] for n in suppress)]
    if not candidates:
        return prefix + line

    protected = _protected(line)
    if protected is None:
        entries.append({
            "kind": "skipped", "reason": "unpaired emphasis delimiter on the line",
            "text": line[:80],
        })
        return prefix + line

    chosen: list[tuple[int, int, str]] = []
    for s, e, kind in sorted(candidates, key=lambda c: (c[0], -(c[1] - c[0]))):
        if any(a < e and s < b for a, b in protected):
            continue
        if any(a < e and s < b for a, b, _ in chosen):
            continue
        # A digit-initial name ("3M Co. v.") would open on "*3", which the
        # emphasis pairing reads as star pagination. The regex cannot see a
        # digit-initial word, so also check the word just before the span.
        before = re.search(r"(?:^|\s)(\S+)\s$", line[:s])
        if line[s].isdigit() or (
            kind == "case-name" and before and re.fullmatch(r"\d+[A-Za-z]\w*", before.group(1))
        ):
            entries.append({"kind": "skipped", "reason": "digit-initial name",
                            "text": line[s:e]})
            continue
        if line[s - 1 : s] == "*" or line[e : e + 1] == "*":
            entries.append({"kind": "skipped", "reason": "touches an asterisk",
                            "text": line[s:e]})
            continue
        chosen.append((s, e, kind))

    out: list[str] = []
    last = 0
    for s, e, kind in sorted(chosen):
        out.append(line[last:s])
        out.append(f"*{line[s:e]}*")
        last = e
        entries.append({"kind": kind, "text": line[s:e]})
    out.append(line[last:])
    return prefix + "".join(out)


def italicize_citations(markdown: str, spec: dict) -> tuple[str, list[dict]]:
    """Italicize Id./supra, case names and listed short forms (module
    docstring). Returns the text and one {"kind", "text"} entry per span
    italicized, in document order, plus {"kind": "skipped", "reason",
    "text"} entries for hits a guard refused."""
    entries: list[dict] = []
    out: list[str] = []
    skip_fence = False
    in_fence = False
    for line in markdown.split("\n"):
        stripped = line.strip()
        if stripped.startswith(":::"):
            opener = _FENCE_OPEN_RE.match(stripped)
            if opener:
                in_fence = True
                skip_fence = opener.group(1) in _SKIP_FENCES
            elif in_fence:
                in_fence = skip_fence = False
            out.append(line)
            continue
        if skip_fence or stripped.startswith(("#", "![")) or not stripped:
            out.append(line)
            continue
        before = len([e for e in entries if e["kind"] != "skipped"])
        new = _italicize_line(line, spec, entries)
        added = len([e for e in entries if e["kind"] != "skipped"]) - before
        # Self-check: the stage only ever inserts `*` pairs. Removing every
        # star from both sides must give the same text, and exactly two
        # stars per italicized span must have been added.
        if new.replace("*", "") != line.replace("*", "") or (
            new.count("*") != line.count("*") + 2 * added
        ):
            raise RuntimeError(
                f"italicize_citations changed more than emphasis on a line: "
                f"{line[:80]!r} -> {new[:80]!r}"
            )
        out.append(new)
    return "\n".join(out), entries
