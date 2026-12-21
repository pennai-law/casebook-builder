"""Convert assembled casebook markdown to Typst markup.

The converter maps structure and escapes characters. It never changes the
words: every edit to printed text belongs in the source or in `assemble`.
The only character substitutions are the ones Typst's own markup would get
wrong or that the brief fixes by rule: an apostrophe before a digit is set as
U+2019 (Typst's smart quotes would open a quote), an apostrophe between a
digit and a letter as U+2019 (Typst would set a prime; any other quote after
a digit is escaped and prints straight), TeX double quotes as U+201C/U+201D,
a TeX-style opening backtick as U+2018, and the space after "§" becomes
Typst's non-breaking `~`.

Escaping approach
-----------------
Body text is emitted as Typst *markup* inside content blocks (`[...]`), and
every character that markup could read as syntax is backslash-escaped
(`escape`):

- always: ``\\ # $ * _ ` < > @ [ ] ~ / = - +``. That covers functions,
  math, emphasis, raw, labels, references, links (an escaped "/" breaks the
  `https://` autolink), comments (`//`, `/*`), headings, the `--`/`---`
  dashes, `-?` soft hyphens, `~` spaces, minus signs and list and term
  markers;
- a "." that follows a digit (`1.` would start an enum) or touches another
  "." (`...` would become an ellipsis character);
- a "(" or "." directly after the closing bracket of an inline call
  (`#emph[f](x)` would call the result; `#emph[x].com` a field access).

Straight quotes are left to Typst's smart quotes, except where Typst
gets a closing quote wrong (after an inline call, or after the space the
source leaves between nested quotes): a straight quote whose direction is
unambiguous (see `_curl_closing`) is set as the curly closing mark. verify
tolerates curly quotes. Strings that are not printed text (image paths, alt text, part
numbers, footnote labels) go out as Typst string literals with `\\` and `"`
escaped.

Each markdown line is one paragraph, as in `render.build_story`; the
converter emits one paragraph per line, separated by blank lines, so no
escaped text ever starts a Typst source line inside a paragraph.

Output calls
------------
The output calls only functions the book template (Task 5) defines, plus
Typst built-ins it can style with set and show rules:

    #part-opener(num, title)  #section(num, title)  #subhead(level, title)
    #case-caption(name, cite) #judge(markup)        #statute(label, body)
    #blockquote(body)         #claim(..items)       #subdivision(kind, text)
    #disposition(text)        #notes-head()         #note(num, lead, body)
    #fig(src, width, caption, credit, alt)          #ellipsis(mark)
    #figs((src, width, caption, credit, alt), ...)  (consecutive figures)
    #noindent(body)  (the plain paragraph right after a #blockquote)
    #cb-mark(id)     (only with `marks`: an invisible component label)
    #cb-loc(id)      (only with `locs`: an invisible location marker, inline)
    #figure-group(level, title, (paras...), (src, width, caption, credit,
                  alt), ...)   (a "Figure N.N" head kept with its figure)
    built-ins: #table, #list, #enum, #footnote, #raw, #smallcaps, #strong,
               #emph, #super, #line, #pagebreak

A claim becomes #claim((num: n, pre: preamble), (label, element), ...),
with a new preamble for each further numbered claim in the span: the
preamble's leading number and each element's leading label ("(A)", "a.",
"[ii]") are split off, unchanged, so the template can hang them; `none`
where there is none. A legacy `:::claim label` fence puts the label first as
a plain content item; claims never get the statute callout.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from casebook.assemble import ROLE_FENCE_RE
from casebook.editorial import resolve
from casebook.figures import IMAGE_RE, AltTextMissing, figure_caption, parse_image_attrs
from casebook.inline import _is_emphasis_delimiter, paired_emphasis_positions
from casebook.typst.bindings import JUDGE_LINE_RE, plan_bindings

# --- escaping -----------------------------------------------------------------

_ALWAYS = set("\\#$*_`<>@[]~/=-+")
_APOS_DIGIT_RE = re.compile(r"(^|[\s(\[\u201c\"\u2014\u2013])'(?=\d)")
_SECTION_RE = re.compile(r"(§§?) ")
# After a digit Typst's smart quotes set ' and " as primes (U+2032, U+2033),
# which Baskervville lacks. Digit + apostrophe + letter ("the 1970's") is an
# apostrophe and is set as U+2019. Any other quote after a digit (an inch or
# foot mark, 5" or 10'; a closing quote) is escaped so it prints straight,
# exactly as the source has it.


def escape(text: str) -> str:
    """Typst markup that prints `text` literally (see the module docstring)."""
    text = _APOS_DIGIT_RE.sub("\\1\u2019", text)
    out: list[str] = []
    n = len(text)
    for i, ch in enumerate(text):
        if ch in _ALWAYS:
            out.append("\\" + ch)
        elif ch in "'\"" and i > 0 and text[i - 1].isdigit():
            if ch == "'" and i + 1 < n and text[i + 1].isalpha():
                out.append("\u2019")
            else:
                out.append("\\" + ch)
        elif ch == "." and (
            (i > 0 and (text[i - 1].isdigit() or text[i - 1] == "."))
            or (i + 1 < n and text[i + 1] == ".")
        ):
            out.append("\\.")
        else:
            out.append(ch)
    return _SECTION_RE.sub(r"\1~", "".join(out))


def tstr(s: str) -> str:
    """A Typst string literal. Location sentinels (see `loc_sentinel`)
    cannot live in a string and are dropped; a marker lost this way gets no
    page, which the volume build reports."""
    s = _LOC_RE.sub("", s)
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


# Location markers (the volume's table of cases and index): the volume
# inserts one sentinel character per marker into the markdown it renders,
# a code point from Supplementary Private Use Area-A, U+F0000 + k for the
# k-th id in `locs`. A sentinel prints nothing and is looked through by the
# quote logic; the converter carries it through escaping into the markup
# and replaces it, last of all, with `#cb-loc("id");` (the semicolon
# ends the call, so a following "(", "[" or "." prints as text). In a `# ` heading
# (whose title the template repeats in running heads) the sentinels move
# to just after the heading block.
LOC_BASE = 0xF0000
_LOC_RE = re.compile("[\U000F0000-\U000FFFFD]")
LOC_CALL_RE = re.compile(r'#cb-loc\("[^"\\]*"\);')


def loc_sentinel(k: int) -> str:
    """The sentinel character for the k-th location id."""
    return chr(LOC_BASE + k)


# A character right after the end of an inline call can extend or end the
# call instead of printing: "(" calls the result (`#emph[f](x)`), "." is a
# field access (`#emph[x].com`), and ";" terminates the expression and is
# consumed (`#emph[Amgen]; Part 2` printed "Amgen Part 2"). After a token
# (a footnote, raw or superscript call) a quote is also escaped: Typst would
# set it as a prime after a footnote number, a glyph Baskervville lacks.
# The guard runs before placeholder tokens are substituted, when every bare
# "]" closes one of our emphasis or small-caps calls (literal brackets are
# already "\]") and a closing NUL ends a token that will become a call.
_AFTER_CALL_RE = re.compile(r"(?<!\\)(\]|\x00)([(.;])|(\x00)(['\"])")


def _guard_calls(markup: str) -> str:
    return _AFTER_CALL_RE.sub(
        lambda m: (m.group(1) or m.group(3)) + "\\" + (m.group(2) or m.group(4)), markup)


def _bold_positions(text: str) -> list[int]:
    """Bold delimiter positions, as the engine pairs them, except that a
    bold span closed by "***" with an italic still open inside it closes on
    the last two stars, so the italic closes first and the calls nest:
    `**After *Medicines Co.***`, `***both***`. Which stars vanish is
    unchanged, so verify's view of the text is unaffected."""
    bold = paired_emphasis_positions(text, "**")
    for k in range(1, len(bold), 2):
        q = bold[k]
        if text[q:q + 3] != "***" or text[q + 3:q + 4] == "*":
            continue
        start = bold[k - 1] + 2
        inner = text[start:q]
        singles = [j for j in range(len(inner))
                   if inner[j] == "*" and inner[j - 1:j] != "*" and inner[j + 1:j + 2] != "*"
                   and _is_emphasis_delimiter(inner, j, "*")]
        if len(singles) % 2 == 1:
            bold[k] = q + 1
    return bold


# --- inline markdown ------------------------------------------------------------

_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)")
_MD_FN_REF_RE = re.compile(r"\[\^([^\]]+)\]")
_CAPS_WORD_RE = re.compile(r"(?<![\w&;#])([A-Z])([A-Z\u2019'\-]+)(?![\w])")
_TOKEN = "\x00{}\x00"
_TOKEN_RE = re.compile(r"\x00(\d+)\x00")


def _quotes_and_code(raw: str, keep) -> str:
    """Backticks: TeX double quotes (``x'') become U+201C/U+201D; a
    TeX-style opening quote (`x') becomes U+2018 and its
    closing apostrophe U+2019; a `code span` becomes #raw; a lone backtick
    becomes U+2018."""
    out: list[str] = []
    i = 0
    while i < len(raw):
        ch = raw[i]
        if ch != "`":
            out.append(ch)
            i += 1
            continue
        if raw.startswith("``", i):
            close = raw.find("''", i + 2)
            if close >= 0:
                out.append("\u201c" + raw[i + 2:close] + "\u201d")
                i = close + 2
            else:
                out.append("\u201c")
                i += 2
            continue
        nxt_tick = raw.find("`", i + 1)
        nxt_apos = raw.find("'", i + 1)
        if nxt_apos >= 0 and (nxt_tick < 0 or nxt_apos < nxt_tick):
            out.append("\u2018" + raw[i + 1:nxt_apos] + "\u2019")
            i = nxt_apos + 1
        elif nxt_tick >= 0:
            out.append(keep(f"#raw({tstr(raw[i + 1:nxt_tick])})"))
            i = nxt_tick + 1
        else:
            out.append("\u2018")
            i += 1
    return "".join(out)


# Straight quotes Typst's smart quotes get wrong. Typst decides a quote's
# direction from the text around it as it sees it, so a closing quote right
# after an inline call (`#emph[Graham]" and`) or after a space
# (`is 'None.' " Vinal`, the source's spacing between nested quotes) comes
# out as an opening mark. Where the direction is unambiguous the converter
# sets the closing mark itself: a quote that follows a non-space character
# other than an opener and is followed by a space, punctuation or the end
# of the text; or a quote between spaces whose previous mark is a closing
# quote. A double quote between a dash and a word is set as the opening
# mark, which Typst would also get wrong. Markup that does not print (emphasis stars, stashed calls such as
# a footnote marker, which count as non-space) is looked through. A quote
# after a digit is left to `escape`.
_OPENERS = set(" \t([{\u201c\u2018\u2014\u2013/-")
_AFTER_CLOSE = set(" \t.,;:!?)]}\u2019\u201d\u2014\u2013")
_CLOSERS = set("\u2019\u201d")


def _curl_closing(text: str) -> str:
    chars = list(text)
    n = len(chars)

    def prev_index(i: int) -> int:
        j = i - 1
        while j >= 0:
            if chars[j] == "*" or _LOC_RE.match(chars[j]):
                j -= 1
            elif chars[j] == "\x00":
                return j          # a stashed call: prints, non-space
            else:
                return j
        return -1

    def next_char(i: int) -> str:
        j = i + 1
        while j < n and (chars[j] == "*" or _LOC_RE.match(chars[j])):
            j += 1
        if j < n and chars[j] == "\x00":
            # a stashed call right after: only a footnote-like marker would
            # follow a closing quote; treat it as punctuation
            return "."
        return chars[j] if j < n else ""

    for i, ch in enumerate(chars):
        if ch not in "\"'":
            continue
        close = "\u201d" if ch == '"' else "\u2019"
        j = prev_index(i)
        if j < 0:
            continue
        prev = chars[j]
        nxt = next_char(i)
        if ch == '"' and prev in "\u2014\u2013" and nxt.isalnum():
            # a double quote between a dash and a word opens; Typst would
            # close it
            chars[i] = "\u201c"
            continue
        if nxt and nxt not in _AFTER_CLOSE:
            continue
        if prev.isdigit():
            continue
        if prev not in _OPENERS:
            chars[i] = close
        elif prev in " \t" and nxt in ("", " ", "\t"):
            k = j
            while k >= 0 and chars[k] in " \t":
                k -= 1
            if k >= 0 and chars[k] in _CLOSERS:
                chars[i] = close
    return "".join(chars)


def _smallcaps(text: str, offset: int, limit: int | None) -> str:
    """Escape `text`, setting all-capital words as small capitals with the
    first letter at full size. The letters stay capitals, so the PDF text
    layer still reads "KENNEDY"."""
    parts: list[str] = []
    last = 0
    for m in _CAPS_WORD_RE.finditer(text):
        if limit is not None and offset + m.start() >= limit:
            break
        parts.append(escape(text[last:m.start()]))
        parts.append(escape(m.group(1)) + "#smallcaps(all: true)["
                     + escape(m.group(2)) + "]")
        last = m.end()
    parts.append(escape(text[last:]))
    return "".join(parts)


class _Inline:
    """Inline markdown -> Typst markup. Footnote markers the converter has
    bound arrive as sentinels ("\\x03N\\x03", an index into
    `footnote_calls`)."""

    def __init__(self, footnote_calls: list[str] | None = None):
        self.footnote_calls = footnote_calls if footnote_calls is not None else []

    def __call__(self, raw: str, smallcaps_limit: int | None | bool = False) -> str:
        stash: list[str] = []

        def keep(fragment: str) -> str:
            stash.append(fragment)
            return _TOKEN.format(len(stash) - 1)

        text = _LINK_RE.sub(lambda m: keep(self(m.group(1))), raw)
        text = re.sub("\x03(\\d+)\x03",
                      lambda m: keep(self.footnote_calls[int(m.group(1))]), text)

        def md_ref(m: re.Match) -> str:
            label = m.group(1).rsplit("-", 1)[-1]
            return keep(f"#super[{escape(label)}]")

        text = _MD_FN_REF_RE.sub(md_ref, text)
        text = _quotes_and_code(text, keep)
        text = _curl_closing(text)

        bold = _bold_positions(text)
        marks: dict[int, tuple[int, str]] = {}
        for k, p in enumerate(bold):
            marks[p] = (2, "#strong[" if k % 2 == 0 else "]")
        masked = list(text)
        for p in bold:
            masked[p] = masked[p + 1] = "\x02"
        for k, p in enumerate(paired_emphasis_positions("".join(masked), "*")):
            marks[p] = (1, "#emph[" if k % 2 == 0 else "]")

        out: list[str] = []
        buf_start = 0
        i = 0

        def flush(end: int) -> None:
            chunk = text[buf_start:end]
            if smallcaps_limit is False:
                out.append(escape(chunk))
            else:
                limit = None if smallcaps_limit is True else smallcaps_limit
                out.append(_smallcaps(chunk, buf_start, limit))

        while i < len(text):
            if i in marks:
                flush(i)
                width, rep = marks[i]
                out.append(rep)
                i += width
                buf_start = i
            else:
                i += 1
        flush(len(text))
        # Tokens hold only NULs and digits, which escape() leaves alone.
        res = _guard_calls("".join(out))
        return _TOKEN_RE.sub(lambda m: stash[int(m.group(1))], res)


# --- block recognisers -------------------------------------------------------------

STATUTE_FENCE_RE = re.compile(r"^:::(statute|claim)\s*(.*)$")
CASE_HEADING_RE = re.compile(
    r"^(?P<name>.+?),\s+"
    r"(?P<cite>\d+\s+[A-Z].*?\(\s*[^()]*\d{4}\s*\)(?:\s*\([^()]*\))*)\s*$"
)
# The court a case caption's citation names, for the court line (editorial
# option case_heading.court_line). Only courts the citation identifies
# unambiguously; anything else prints no court line.
_ORDINALS = {"1st": "First", "2d": "Second", "2nd": "Second", "3d": "Third", "3rd": "Third",
             "4th": "Fourth", "5th": "Fifth", "6th": "Sixth", "7th": "Seventh",
             "8th": "Eighth", "9th": "Ninth", "10th": "Tenth", "11th": "Eleventh"}
_SCOTUS_CITE_RE = re.compile(r"\b\d{1,4} (?:U\.\s?S\.\s+(?:\(\d{1,3} [A-Z][a-z]+\.?\)\s+)?\d|S\.\s?Ct\.|L\.\s?Ed\.)")
_CIRCUIT_RE = re.compile(r"\((?:[^()]*?\s)?(Fed\.|D\.C\.|\d{1,2}(?:st|nd|rd|th|d)) Cir\.")


def court_for_citation(cite: str) -> str | None:
    """The court's name from a case citation, or None."""
    if _SCOTUS_CITE_RE.search(cite):
        return "Supreme Court of the United States"
    circuit = _CIRCUIT_RE.search(cite)
    if circuit:
        which = circuit.group(1)
        if which == "Fed.":
            return "United States Court of Appeals for the Federal Circuit"
        if which == "D.C.":
            return "United States Court of Appeals for the District of Columbia Circuit"
        if which in _ORDINALS:
            return f"United States Court of Appeals for the {_ORDINALS[which]} Circuit"
        return None
    if re.search(r"\(C\.C\.P\.A\.", cite):
        return "United States Court of Customs and Patent Appeals"
    if re.search(r"\bFed\.\s?Cl\.", cite):
        return "United States Court of Federal Claims"
    if re.search(r"\bCt\.\s?Cl\.", cite):
        return "United States Court of Claims"
    return None


PART_HEADING_RE = re.compile(r"^Part\s+(?P<number>[\w.]+)\s*[\u2014\u2013-]+\s*(?P<title>.+)$")
SECTION_NUM_RE = re.compile(r"^(?P<num>\d+(?:\.\d+)+)\s+(?P<title>.+)$")
# A Notes head is exactly "Notes", or a qualified plural "Notes on <topic>".
# Singular "Note on ..." / "Note: ..." heads stay ordinary subheads.
NOTES_HEAD_RE = re.compile(r"^notes\.?$|^notes on\s+\S", re.I)
NOTES_BARE_RE = re.compile(r"^notes\.?$", re.I)
# A level-3 or level-4 head titling a figure ("Figure 3.4 — Priority of
# independent inventors"). When at most FIGURE_GROUP_PARAS plain paragraphs
# separate it from the figure, the head, the paragraphs and the figure are
# kept together, in flow (see `_figure_group`).
FIGURE_HEAD_RE = re.compile(r"^Figure\s+\d+(?:\.\d+)*\b")
FIGURE_GROUP_PARAS = 3
TABLE_ROW_RE = re.compile(r"^\|.*\|$")
TABLE_SEP_RE = re.compile(r"^\|(\s*:?-{3,}:?\s*\|)+$")
BULLET_RE = re.compile(r"^[-*]\s+(.*)$")
NUMBERED_RE = re.compile(r"^(\d+)\.\s+(.*)$")
OPINION_FN_DEF_RE = re.compile(r"^\[(\d+|\*)\]\s+(.*)$")
MD_FN_DEF_RE = re.compile(r"^\[\^([^\]]+)\]:\s*(.*)$")
_NOTE_LABEL_RE = re.compile(r"^(\d+)\.\s+(.*)$", re.S)


def _is_bullet(s: str) -> bool:
    return bool(BULLET_RE.match(s)) and not s.startswith("**") and not s.startswith("* *")


_ROMAN_RE = re.compile(r"^\((?:ii|iii|iv|v|vi|vii|viii|ix|x)\)")


def _statute_levels(blocks: list[str]) -> list[int]:
    """Nesting depth of each statute paragraph by its opening designator, as
    the U.S. Code nests them: (a) 0, (1) 1, (A) 2, (i) 3; -1 for a paragraph
    with no designator (a lead-in or an editor's bracketed note). A lone
    "(i)" is a clause only right after a subparagraph, and never when a
    paragraph designator follows it ("(i)(1)"); otherwise a letter."""
    levels, prev = [], -1
    for b in blocks:
        b = _LOC_RE.sub("", b)   # an index marker prints nothing and must not hide "(a)"
        m = re.match(r"^\(([^)]{1,5})\)", b)
        if not m:
            lv = -1
        elif m[1].isdigit():
            lv = 1
        elif _ROMAN_RE.match(b) or (m[1] == "i" and prev >= 2 and not b.startswith("(i)(")):
            lv = 3
        elif m[1].isupper():
            lv = 2
        else:
            lv = 0
        levels.append(lv)
        prev = lv if lv >= 0 else prev
    return levels


def _fence_blocks(body: list[str]) -> list[str]:
    """Paragraphs of a statute fence: blank lines split, wrapped lines join."""
    blocks: list[str] = []
    cur: list[str] = []
    for line in body:
        if line.strip():
            cur.append(line.strip())
        elif cur:
            blocks.append(" ".join(cur))
            cur = []
    if cur:
        blocks.append(" ".join(cur))
    return blocks


# A claim's preamble may open with its number ("1."); each element may open
# with a label: (A), (a), (1), (ii), [a], a., 1., ii. The number and the
# labels are split off only so the template can hang them; they print as
# written.
_CLAIM_NUM_RE = re.compile(r"^(\d{1,3}\.)\s+(\S.*)$")
# After the preamble, a numbered paragraph whose text starts with a capital
# ("8. The device of claim 7 ...") is the next claim, not an element.
_CLAIM_NEXT_RE = re.compile(r"^(\d{1,3}\.)\s+([A-Z].*)$")
_ROMAN_LO = r"(?=[ivx])x{0,3}(?:ix|iv|v?i{0,3})"
_ROMAN_UP = r"(?=[IVX])X{0,3}(?:IX|IV|V?I{0,3})"
_CLAIM_LABEL_RE = re.compile(
    r"^(\((?:[A-Za-z]|\d{1,3}|" + _ROMAN_LO + "|" + _ROMAN_UP + r")\)"
    r"|\[(?:[A-Za-z]|\d{1,3}|" + _ROMAN_LO + r")\]"
    # a bare "a." / "A." only before a lower-case word or the end, so
    # "A. B. Dick device" is text, not a label
    r"|[A-Za-z]\.(?=\s+[a-z(\[\"\u201c]|\s*$)"
    r"|(?:\d{1,3}|" + _ROMAN_LO + r")\.)\s+(\S.*)$")


# Opinion subdivision heads, as casebooks set them (see book.typ `subdivision`):
# an all-capital word head, a roman numeral alone, a letter alone, or a
# head with words (a label and words, or words alone).
_SUB_ROMAN_RE = re.compile(r"^(?=[IVX])X{0,3}(?:IX|IV|V?I{0,3})\.?$")
_SUB_LETTER_RE = re.compile(r"^[A-Za-z]\.?$")
_SUB_CAPS_RE = re.compile(r"^[A-Z][A-Z\u2019'&\- ]*[A-Z]\.?$")


_HEAD_DESIGNATOR_RE = re.compile(
    r"^(?:(?=[IVX])X{0,3}(?:IX|IV|V?I{0,3})\.|[A-Z]\.|\d{1,2}\.|\([a-z0-9]{1,4}\))\s+(.+)$")
_HEAD_NUMBER_RE = re.compile(r"^\d{1,2}\.?$")
_HEAD_STATUTE_RE = re.compile(r"^§\s*\d+[A-Za-z]?(?:\([A-Za-z0-9]+\))*\s+(\S.*)$")


def is_bare_heading(text: str) -> bool:
    """A paragraph that is only an opinion heading: a roman numeral, letter
    or number alone (III, B., 3), an all-capitals head (DISCUSSION), or a
    designator with a short title and no closing punctuation (IV. Conclusion,
    (a) Public Use, 1. § 102(b) on sale and public use bars). Index markers are ignored."""
    t = _LOC_RE.sub("", text).strip()
    if not t or len(t) > 60:
        return False
    if _SUB_ROMAN_RE.match(t) or _HEAD_NUMBER_RE.match(t) or re.fullmatch(r"[A-Z]\.?", t):
        return True
    if _SUB_CAPS_RE.match(t) and len(t.split()) <= 5:
        return True
    m = _HEAD_DESIGNATOR_RE.match(t)
    if m:
        title = m.group(1)
        statute = _HEAD_STATUTE_RE.match(title)
        words = statute.group(1) if statute else title
        return (len(words.split()) <= 6 and (statute is not None or title[0].isupper())
                and not re.search(r"[.;:,?!\]\)]$", title))
    return False


_LOC_RUN_RE = re.compile(f"(?:{_LOC_RE.pattern})+")
_OPENER_RE = re.compile(r"#(?:emph|strong)\[")


def _space_after_word(typst: str, j: int) -> int | None:
    """The index of the first space after the word that starts at `j`,
    looking through #emph[ and #strong[ openers and closing brackets, or
    None if anything else (another call, math, a label, a non-breaking
    space, a line end) comes first."""
    k, seen, depth = j, False, 0
    while k < len(typst):
        c = typst[k]
        opener = _OPENER_RE.match(typst, k)
        if opener:
            k, depth = opener.end(), depth + 1
        elif c == "]" and depth:
            k, depth = k + 1, depth - 1
        elif c == "]":
            # the end of a bracket opened before the word: stop inside it,
            # and only where a space follows, never in code after it
            return k if seen and typst[k + 1:k + 2] == " " else None
        elif c == "\\":
            k, seen = k + 2, True
        elif c == " ":
            return k if seen else None
        elif c in "\t\n#$*_<@~[" or _LOC_RE.match(c):
            return None
        else:
            k, seen = k + 1, True
    return None


def place_locs(typst: str, locs: list[str]) -> str:
    """Replace each run of location sentinels with #cb-loc markers, set at
    the space that ends the first word after them. A zero-width marker set
    before a word lands at the end of the previous line when a line break
    falls there, and so reports the previous page when the word begins a
    page; at the word's end it shares the word's line. It goes only before
    a space: between two glyphs it would open a gap. A run with no such
    word after it (a heading's marker, a paragraph end) stays put."""
    out: list[str] = []
    pos = 0
    for m in _LOC_RUN_RE.finditer(typst):
        if m.start() < pos:
            continue
        markers = "".join(f"#cb-loc({tstr(locs[ord(c) - LOC_BASE])});" for c in m.group())
        out.append(typst[pos:m.start()])
        k = _space_after_word(typst, m.end())
        if k is None:
            out.append(markers)
            pos = m.end()
        else:
            out.append(typst[m.end():k] + markers)
            pos = k
    out.append(typst[pos:])
    return "".join(out)


def subdivision_kind(text: str) -> str:
    """"roman", "letter", "caps" or "head" for a subdivision's text."""
    t = text.strip()
    if _SUB_ROMAN_RE.match(t):
        return "roman"
    if _SUB_LETTER_RE.match(t):
        return "letter"
    if _SUB_CAPS_RE.match(t):
        return "caps"
    return "head"


def _split_row(line: str) -> list[str]:
    return [c.strip() for c in line.strip()[1:-1].split("|")]


@dataclass
class Conversion:
    typst: str
    # (line number, construct, text) for lines that fell through to a plain
    # paragraph although they look like structure the template may want.
    fallthrough: list[tuple[int, str, str]] = field(default_factory=list)


_MARK_PREFIX = "#cb-mark("


class _Converter:
    def __init__(self, markdown: str, base_dir: Path, root: Path | None,
                 marks: dict[int, str] | None = None, locs: list[str] | None = None,
                 omission_mark: str | None = None, court_line: bool = False,
                 case_urls: dict[int, str] | None = None):
        self.lines = markdown.splitlines()
        # line index of a case caption -> the opinion's source URL (the
        # digital edition links the case name to it)
        self.case_urls = dict(case_urls or {})
        # A paragraph that is exactly the omission mark is set as #ellipsis.
        self.omission_mark = omission_mark if omission_mark is not None else resolve().omission_mark
        self.court_line = court_line
        self.locs = list(locs or [])
        # line index -> mark id; each becomes #cb-mark("id") before the
        # block that starts at (or first after) that line
        self.marks = sorted((marks or {}).items())
        self._after_opener: list[str] = []
        self.base_dir = Path(base_dir)
        self.root = Path(root).resolve() if root is not None else None
        self.fallthrough: list[tuple[int, str, str]] = []
        self.footnote_lines: set[int] = set()
        self.footnote_calls: list[str] = []
        self.inline = _Inline(self.footnote_calls)
        self._plan_footnotes()

    # -- footnotes ------------------------------------------------------------
    def _plan_footnotes(self) -> None:
        """Apply source-aware reference positions without mutating other markers."""
        plan = plan_bindings("\n".join(self.lines))
        replacements = []
        for note in plan:
            self.footnote_lines.add(note.definition)
            self.footnote_lines.update(note.continuation)
            content = _Inline()(note.text)
            if note.continuation:
                extra = [self.lines[i].strip() for i in note.continuation]
                close = extra.index(":::")
                elements = [s for s in extra[1:close] if s]
                tail = " ".join(s for s in extra[close + 1:] if s)
                # The source locator belongs to the end of the claim, so
                # keep it there instead of stranding it on another page.
                if tail and elements:
                    elements[-1] += " " + tail
                content += "\n\n" + self._claim(elements, note.definition)
            self.footnote_calls.append(
                f"#footnote(numbering: n => {tstr(note.label)})[{content}]")
            replacements.append((note.line, note.offset, note.marker,
                                 f"\x03{len(self.footnote_calls) - 1}\x03"))
        # Replacing right-to-left preserves each original line offset.
        for line, offset, marker, sentinel in sorted(replacements, reverse=True):
            text = self.lines[line]
            self.lines[line] = text[:offset] + sentinel + text[offset + len(marker):]

    def _inline(self, raw: str, line_no: int, **kw) -> str:
        return self.inline(raw, **kw)

    # -- helpers --------------------------------------------------------------
    def _lead_in(self, raw: str, line_no: int) -> str:
        split = self._split_lead(raw)
        if split is None:
            return self._inline(raw, line_no)
        label, rest = split
        body = self._inline(rest, line_no)
        return f"#strong[#emph[{self._inline(label, line_no)}]]" + (
            " " + body if body else "")

    @staticmethod
    def _split_lead(raw: str) -> tuple[str, str] | None:
        """("Label.", "rest") for a line that opens with a bold label that is
        punctuated as one, as render.lead_in decides."""
        bold = _bold_positions(raw)
        if not bold or bold[0] != 0:
            return None
        label, rest = raw[2:bold[1]], raw[bold[1] + 2:]
        if not re.search(r"[.:?!\u2014]\W*$", label.replace("*", "")):
            return None
        # A label is set off by a space. "***Case v. Party***, 416 U.S." is a
        # bold-italic case name, not a label: splitting it put a space
        # before the comma.
        if rest and not rest[0].isspace():
            return None
        # A label that is one italic span is a bold-italic run as written;
        # as a lead-in its italics would flip to roman.
        if label.startswith("*") and label.endswith("*") and \
                paired_emphasis_positions(label, "*") == [0, len(label) - 1]:
            return None
        return label, rest.strip()

    def _figure(self, image: re.Match, line_no: int) -> str:
        return "#fig" + self._figure_args(image, line_no)

    def _figure_args(self, image: re.Match, line_no: int) -> str:
        """"(src, width, caption, credit, alt)", the arguments of #fig and
        one item of #figs."""
        alt = image.group("alt").strip()
        if not alt:
            raise AltTextMissing(f"figure {image.group('src')!r} has no alt text; "
                                 f"every figure must carry a description")
        attrs = parse_image_attrs(image.group("attrs"))
        path = (self.base_dir / image.group("src")).resolve()
        if not path.is_file():
            raise ValueError(f"could not read image {str(path)!r} (line {line_no + 1})")
        if self.root is not None:
            try:
                src = "/" + path.relative_to(self.root).as_posix()
            except ValueError:
                raise ValueError(f"image {str(path)!r} lies outside the Typst root "
                                 f"{str(self.root)!r}") from None
        else:
            src = path.as_posix()
        width = f"{attrs['width'] * 100:g}%" if "width" in attrs else "none"
        caption = figure_caption(image)
        cap = f"[{self._inline(caption, line_no)}]" if caption else "none"
        credit = f"[{self._inline(attrs['credit'], line_no)}]" if "credit" in attrs else "none"
        return f"({tstr(src)}, {width}, {cap}, {credit}, {tstr(alt)})"

    def _figure_group(self, start: int, level: int, title: str) -> tuple[str, int] | None:
        """A figure-titling head, the plain paragraphs after it (at most
        FIGURE_GROUP_PARAS) and the figures that follow them, as one
        #figure-group: set in flow and kept on one page, so the title never
        parts from its figure (a float would carry the figure away from
        its head). None when anything else (a heading, list, fence, table,
        footnote or more paragraphs) comes first."""
        lines = self.lines
        paras: list[str] = []
        j = start + 1
        while j < len(lines):
            s = lines[j].strip()
            if not s:
                j += 1
                continue
            if IMAGE_RE.match(s):
                break
            if (j in self.footnote_lines or s.startswith(("#", ">", "|", ":::", "!["))
                    or s in (r"\newpage", "---", self.omission_mark) or _is_bullet(s)
                    or NUMBERED_RE.match(s) or len(paras) == FIGURE_GROUP_PARAS):
                return None
            paras.append((j, s))
            j += 1
        else:
            return None
        # convert only once the group is certain: inline conversion records
        # footnote calls
        paras = [self._lead_in(s, j_) for j_, s in paras]
        figures = []
        while j < len(lines) and IMAGE_RE.match(lines[j].strip()):
            figures.append(self._figure_args(IMAGE_RE.match(lines[j].strip()), j))
            j += 1
            k = j
            while k < len(lines) and not lines[k].strip():
                k += 1
            if k < len(lines) and IMAGE_RE.match(lines[k].strip()):
                j = k
        body = "".join(f"[{p}], " for p in paras)
        return (f"#figure-group({level}, [{self._inline(title, start)}], ({body}), "
                + ", ".join(figures) + ")", j)

    def _claim(self, paras: list[str | tuple[str]], line_no: int,
               plain: int = 0) -> str:
        """#claim(item, ...). A preamble is `(num: [1.] or none, pre: [..])`,
        an element `([label] or none, [text])`. `paras` are raw paragraphs;
        a 1-tuple holds markup to pass through untouched (a figure). The
        first `plain` paragraphs (a fence label) and any markup go out as
        plain content items. The first other paragraph is a preamble, and
        so is every later one that opens with a number and a capital (the
        next claim, as in "8. The device of claim 7"); the rest are
        elements."""
        items: list[str] = []
        seen_preamble = False
        for k, para in enumerate(paras):
            if isinstance(para, tuple):
                items.append(f"[{para[0]}]")
                continue
            if k < plain:
                items.append(f"[{self._inline(para, line_no)}]")
                continue
            m = _CLAIM_NUM_RE.match(para) if not seen_preamble else _CLAIM_NEXT_RE.match(para)
            if not seen_preamble or m:
                seen_preamble = True
                num = f"[{self._inline(m.group(1), line_no)}]" if m else "none"
                pre = self._inline(m.group(2) if m else para, line_no)
                items.append(f"(num: {num}, pre: [{pre}])")
                continue
            m = _CLAIM_LABEL_RE.match(para)
            if m:
                lab, rest = m.group(1), m.group(2)
                items.append(f"([{self._inline(lab, line_no)}], "
                             f"[{self._inline(rest, line_no)}])")
            else:
                items.append(f"(none, [{self._inline(para, line_no)}])")
        return "#claim(" + ", ".join(items) + ")"

    def _note_fallthrough(self, i: int, kind: str, s: str) -> None:
        self.fallthrough.append((i + 1, kind, s[:100]))

    # -- role fences ----------------------------------------------------------
    def _role(self, start: int) -> tuple[str, int]:
        role = self.lines[start].strip()[3:].strip()
        i = start + 1
        parts: list[str] = []
        raw: list[str | tuple[str]] = []
        while i < len(self.lines):
            s = self.lines[i].strip()
            if ROLE_FENCE_RE.match(s) and s == ":::":
                break
            if ROLE_FENCE_RE.match(s) and s != ":::":
                raise ValueError(f"role fence opened at line {start + 1} ({role}) "
                                 f"contains another role fence at line {i + 1}")
            if s:
                image = IMAGE_RE.match(s)
                if image:
                    parts.append(self._figure(image, i))
                    raw.append((parts[-1],))
                else:
                    # Inside a role span every line is text: "1." starts a
                    # claim, not a list.
                    parts.append(self._inline(s, i))
                    raw.append(s)
            i += 1
        else:
            raise ValueError(f"unterminated ::: {role} role fence opened at "
                             f"line {start + 1}")
        if role == "claim":
            return self._claim(raw, start), i + 1
        if role == "subdivision" and raw and all(isinstance(r, str) for r in raw):
            text = " ".join(raw)
            kind = subdivision_kind(_LOC_RE.sub("", text))
            body = self._inline(text, start, smallcaps_limit=True) if kind == "caps" \
                else self._inline(text, start)
            return f'#subdivision("{kind}", [{body}])', i + 1
        call = "blockquote" if role == "quote" else role
        return f"#{call}([" + "\n\n".join(parts) + "])", i + 1

    # -- main loop ------------------------------------------------------------
    def convert(self) -> Conversion:
        out: list[str] = []
        lines = self.lines
        i = 0
        case_scope = False
        marks = list(self.marks)
        while i < len(lines):
            s = lines[i].strip()
            if not s or i in self.footnote_lines:
                i += 1
                continue
            if marks and marks[0][0] <= i:
                due = []
                while marks and marks[0][0] <= i:
                    due.append(f"{_MARK_PREFIX}{tstr(marks.pop(0)[1])})")
                if s.startswith("# ") and PART_HEADING_RE.match(_LOC_RE.sub("", s[2:]).strip()):
                    # after the opener, which breaks to a new right-hand page
                    self._after_opener = due
                else:
                    out.extend(due)

            if ROLE_FENCE_RE.match(s) and s != ":::":
                block, i = self._role(i)
                out.append(block)
                continue

            fence = STATUTE_FENCE_RE.match(s)
            if fence:
                kind, label = fence.group(1), fence.group(2).strip()
                start = i
                body: list[str] = []
                i += 1
                while i < len(lines) and lines[i].strip() != ":::":
                    body.append(lines[i])
                    i += 1
                if i >= len(lines):
                    raise ValueError(f'unterminated :::{kind} fence opened at line '
                                     f'{start + 1} ("{label}")')
                i += 1
                if kind == "claim":
                    # Claims get no "STATUTE:" callout (ruling 15): the
                    # claim block, the label (text the author wrote) as a
                    # plain first line.
                    paras = _fence_blocks(body)
                    out.append(self._claim(([label] if label else []) + paras,
                                           start, plain=1 if label else 0))
                    continue
                raw = _fence_blocks(body)
                blocks = [f"#st-para({lv})[{self._inline(b, start)}]"
                          for b, lv in zip(raw, _statute_levels(raw))]
                lab = f"[{self._inline(label, start)}]" if label else "none"
                head = ""
                if label and " \u2014 " in label:
                    cite, title = label.split(" \u2014 ", 1)
                    head = (f", cite: [{self._inline(cite, start)}],"
                            f" title: [{self._inline(title, start)}]")
                paras = "\n\n".join(blocks)
                out.append(f"#statute({lab}, [\n{paras}\n]{head})" if paras
                           else f"#statute({lab}, []{head})")
                continue

            image = IMAGE_RE.match(s)
            if image:
                # Figures with nothing but blank lines between them form
                # one group: #figs sets them in a single float.
                group = [self._figure_args(image, i)]
                i += 1
                while True:
                    j = i
                    while j < len(lines) and not lines[j].strip():
                        j += 1
                    nxt = IMAGE_RE.match(lines[j].strip()) if j < len(lines) else None
                    if not nxt:
                        break
                    group.append(self._figure_args(nxt, j))
                    i = j + 1
                out.append("#fig" + group[0] if len(group) == 1
                           else "#figs(" + ", ".join(group) + ")")
                continue

            if s == r"\newpage":
                # a component mark due here goes after the break, onto the
                # page where the component's text begins
                held = []
                while out and out[-1].startswith(_MARK_PREFIX):
                    held.insert(0, out.pop())
                out.append("#pagebreak()")
                out.extend(held)
                i += 1
                continue
            if s == "---":
                out.append("#line(length: 100%, stroke: 0.75pt)")
                i += 1
                continue
            if s == self.omission_mark:
                prior = [b for b in out if not b.startswith(_MARK_PREFIX)]
                sticky = ", sticky: true" if prior and prior[-1].startswith("#keep-head(") else ""
                out.append(f"#ellipsis({tstr(self.omission_mark)}{sticky})")
                i += 1
                continue

            if s.startswith("# "):
                text = s[2:].strip()
                # the template repeats a level-1 title in running heads:
                # its location markers go just after the heading block
                moved = "".join(_LOC_RE.findall(text))
                text = _LOC_RE.sub("", text)
                part = PART_HEADING_RE.match(text)
                sec = SECTION_NUM_RE.match(text)
                if part:
                    out.append(f"#part-opener({tstr(part.group('number'))}, "
                               f"[{self._inline(part.group('title').strip(), i)}])")
                    out.extend(self._after_opener)
                    self._after_opener = []
                elif sec:
                    out.append(f"#section({tstr(sec.group('num'))}, "
                               f"[{self._inline(sec.group('title'), i)}])")
                else:
                    out.append(f"#section(none, [{self._inline(text, i)}])")
                out[-1] += moved
                case_scope = False
                i += 1
                continue

            if s.startswith("## "):
                text = s[3:].strip()
                case = CASE_HEADING_RE.match(text)
                if case:
                    court = court_for_citation(case.group("cite")) if self.court_line else None
                    court_arg = f", court: {tstr(court)}" if court else ""
                    if i in self.case_urls:
                        court_arg += f", url: {tstr(self.case_urls[i])}"
                    out.append(f"#case-caption([{self._inline(case.group('name').strip(), i)}], "
                               f"[{self._inline(case.group('cite').strip(), i)}]{court_arg})")
                    case_scope = True
                else:
                    out.append(f"#subhead(2, [{self._inline(text, i)}])")
                    case_scope = False
                i += 1
                continue

            if s.startswith("### ") or s.startswith("#### "):
                level = 3 if s.startswith("### ") else 4
                text = s[level + 1:].strip()
                bare = _LOC_RE.sub("", text)   # classify as if no marker were there
                group = self._figure_group(i, level, text) if FIGURE_HEAD_RE.match(bare) else None
                if group:
                    block, i = group
                    out.append(block)
                    continue
                if level == 3 and NOTES_HEAD_RE.match(bare):
                    arg = "" if NOTES_BARE_RE.match(bare) else f"title: [{self._inline(bare.strip(), i)}]"
                    out.append(f"#notes-head({arg})" + "".join(_LOC_RE.findall(text)))
                else:
                    out.append(f"#subhead({level}, [{self._inline(text, i)}])")
                # An opinion subhead does not end the case: case scope ends
                # at the next level-1 or level-2 heading, or at a Notes head
                # (our apparatus, where lists are lists).
                if NOTES_HEAD_RE.match(bare):
                    case_scope = False
                i += 1
                continue

            if TABLE_ROW_RE.match(s):
                start = i
                rows: list[list[str]] = []
                while i < len(lines) and TABLE_ROW_RE.match(lines[i].strip()):
                    if not TABLE_SEP_RE.match(lines[i].strip()):
                        rows.append(_split_row(lines[i]))
                    i += 1
                if rows:
                    ncols = max(len(r) for r in rows)
                    rows = [r + [""] * (ncols - len(r)) for r in rows]
                    cell = lambda c: f"[{self._inline(c, start)}]"  # noqa: E731
                    head = ", ".join(cell(c) for c in rows[0])
                    body_cells = ", ".join(cell(c) for r in rows[1:] for c in r)
                    out.append(f"#table(columns: {ncols}, table.header({head})"
                               + (f", {body_cells})" if body_cells else ")"))
                continue

            if case_scope and (_is_bullet(s) or NUMBERED_RE.match(s)):
                # Inside an opinion a line opening "1." or "- " is prose (a
                # claim, a numbered subdivision, a quoted list) and prints
                # literally; a role fence gives it structure.
                self._note_fallthrough(i, "numbered or bulleted line in a case (role?)", s)
                text = self._inline(s, i)
                out.append(f"#keep-head([{text}])" if is_bare_heading(s) else text)
                i += 1
                continue

            if _is_bullet(s):
                items: list[str] = []
                while i < len(lines) and _is_bullet(lines[i].strip()):
                    item = BULLET_RE.match(lines[i].strip()).group(1)
                    items.append(f"[{self._lead_in(item, i)}]")
                    i += 1
                out.append(f"#list({', '.join(items)})")
                continue

            if s.startswith(">"):
                start = i
                quote: list[str] = []
                while i < len(lines) and lines[i].strip().startswith(">"):
                    quote.append(lines[i].strip()[1:].lstrip())
                    i += 1
                out.append(f"#blockquote([{self._inline(' '.join(quote), start)}])")
                continue

            if NUMBERED_RE.match(s):
                items = []
                while i < len(lines) and NUMBERED_RE.match(lines[i].strip()):
                    num, item = NUMBERED_RE.match(lines[i].strip()).groups()
                    items.append(f"enum.item({int(num)})[{self._lead_in(item, i)}]")
                    i += 1
                out.append(f"#enum({', '.join(items)})")
                continue

            if JUDGE_LINE_RE.match(_LOC_RE.sub("", s)):
                limit = True if len(s) <= 240 else 100
                out.append(f"#judge([{self._inline(s, i, smallcaps_limit=limit)}])")
                i += 1
                continue

            lead = self._split_lead(s)
            if lead:
                note = _NOTE_LABEL_RE.match(lead[0])
                if note:
                    out.append(f"#note({tstr(note.group(1))}, "
                               f"[{self._inline(note.group(2), i)}], "
                               f"[{self._inline(lead[1], i)}])")
                    i += 1
                    continue

            self._classify_fallthrough(i, s, case_scope)
            para = self._lead_in(s, i)
            if case_scope and is_bare_heading(s):
                # an opinion head set as a plain paragraph keeps with what
                # follows, so it never ends a page alone
                out.append(f"#keep-head([{para}])")
                i += 1
                continue
            # The paragraph right after a block quote continues the quoted
            # passage's paragraph and is set flush left (ruling 4).
            previous = [block for block in out if not block.startswith(_MARK_PREFIX)]
            if previous and previous[-1].startswith("#blockquote("):
                para = f"#noindent([{para}])"
            out.append(para)
            i += 1

        out.extend(f"{_MARK_PREFIX}{tstr(mark)})" for _line, mark in marks)
        typst = "\n\n".join(out) + "\n"
        if self.locs:
            typst = place_locs(typst, self.locs)
        else:
            typst = _LOC_RE.sub("", typst)
        return Conversion(typst, self.fallthrough)

    def _classify_fallthrough(self, i: int, s: str, case_scope: bool) -> None:
        if s.lower().lstrip("*").startswith("source:"):
            self._note_fallthrough(i, "source line", s)
        elif re.fullmatch(r"\*\*.+\*\*", s):
            self._note_fallthrough(i, "all-bold line", s)
        elif OPINION_FN_DEF_RE.match(s) or MD_FN_DEF_RE.match(s):
            self._note_fallthrough(i, "footnote definition without a marker", s)
        elif s in ("* * *", "***"):
            self._note_fallthrough(i, "section-break line", s)
        elif case_scope and re.fullmatch(r"[A-Z0-9 ,.'\u2019\-]{2,60}", s):
            self._note_fallthrough(i, "all-caps line in a case (role?)", s)


def convert(markdown: str, base_dir: Path, root: Path | None = None,
            marks: dict[int, str] | None = None, locs: list[str] | None = None,
            omission_mark: str | None = None, court_line: bool = False,
            case_urls: dict[int, str] | None = None) -> Conversion:
    """Like markdown_to_typst, also returning the lines that fell through
    to a plain paragraph although they look like structure."""
    return _Converter(markdown, base_dir, root, marks, locs, omission_mark, court_line,
                      case_urls).convert()


def markdown_to_typst(markdown: str, base_dir: Path, root: Path | None = None,
                      marks: dict[int, str] | None = None,
                      locs: list[str] | None = None,
                      omission_mark: str | None = None, court_line: bool = False,
                      case_urls: dict[int, str] | None = None) -> str:
    """Typst markup for assembled casebook markdown.

    `base_dir` resolves figure paths, as in render.build_story. Figure paths
    are emitted absolute; pass `root` (the directory given to
    `typst compile --root`) to emit them root-relative ("/figures/x.png")
    instead. Without `root`, compile with root "/".

    `marks` (markdown line index -> id) places an invisible
    `#cb-mark("id")` (a labelled metadata, `<cb-comp>`) before the block
    starting at that line, or the first block after it; a mark due at a
    part heading goes after the `#part-opener`, so it lands on the opener's
    right-hand page rather than the page the opener breaks away from. The
    volume build uses one mark per manifest component to map components to
    pages. Marks print nothing.

    `locs` (a list of ids) turns each location sentinel in the markdown
    (`loc_sentinel(k)`, already inserted by the caller) into an inline
    `#cb-loc("locs[k]")`. Without `locs`, sentinels are dropped.

    `omission_mark` is the editorial option (default: the neutral preset's):
    a paragraph that is exactly the mark is set as `#ellipsis(mark)`.
    `court_line` (option case_heading.court_line) passes each case
    caption the court its citation names (`court_for_citation`), if any.

    `case_urls` (markdown line index of a `## Name, cite` caption -> URL)
    passes that caption `url:`; the template links the case name to it
    only when the build turns links on (the digital edition).
    """
    return convert(markdown, base_dir, root, marks, locs, omission_mark, court_line,
                   case_urls).typst
