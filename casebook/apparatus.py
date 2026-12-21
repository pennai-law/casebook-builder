"""The volume's Table of Cases and Index, generated from two ledgers.

A volume manifest may name `apparatus: {table_of_cases: <json>, index:
<json>}`. The ledgers carry no page numbers. Each occurrence (table of
cases) or locator (index) names a part (its unit id) and an anchor, a
verbatim substring of that part's assembled markdown that occurs exactly
once there. After verification and before rendering, the volume build
inserts an invisible location sentinel where each anchor starts
(`insert_locations`); the converter turns it into `#cb-loc("<id>")`, a
labelled metadata the template queries for its page. The pages are
computed by Typst in the same compile: `#table-of-cases(...)` and
`#index-section(...)` (book.typ) dedupe, sort and compress them.

Ledger shapes (only these fields are read):

- table of cases: a list of `{name, citation, principal, occurrences:
  [{part, anchor, form}]}`; `form == "heading"` marks a principal case's
  own caption, whose page prints in italics;
- index: a list of `{heading, locators: [{part, anchor, kind}],
  subentries: [{text, locators}], see: [heading], see_also: [heading]}`.

A sentinel is placed where it cannot change how the line is read: at the
start of the anchor's first word, past any structural prefix of the
line (a heading's `#`s, a list or quote marker, a footnote label, a
claim or note number, opening emphasis stars). In a heading it goes at
the start of the heading text; in a figure line, at the start of the
caption, or else of the credit (alt text does not print). The build then checks that the markup with
its `#cb-loc` calls removed is exactly the markup without markers.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field

from casebook.figures import IMAGE_RE
from casebook.typst.convert import escape, loc_sentinel, tstr
from casebook.verify import Finding

TOC_TITLE = "Table of Cases"
INDEX_TITLE = "Index"
TOC_NOTE = "Principal cases are indicated by bold type."
INDEX_NOTE = "Page numbers in bold mark where a term is defined."
_CASE_PREFIXES = ("in re ", "ex parte ", "application of ", "the ")


class ApparatusError(ValueError):
    """A ledger is malformed or names a cross-reference that is not a heading."""


# --- sorting ---------------------------------------------------------------------

def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch)).lower()


def sort_key(text: str, case: bool = False) -> str:
    """Letter-by-letter key: accents folded, case, spaces and punctuation
    ignored. For a case name, a trailing ", In re", ", Ex parte" or
    ", Application of" (the inverted printed form) is ignored, an entry
    "X; United States v." sorts on X, and a leading "In re", "Ex parte",
    "Application of" or "The" is ignored too."""
    folded = _fold(text).replace("*", "").strip()
    if case:
        # printed (inverted) forms: "Alonso, In re", "Adams; United States v."
        folded = re.sub(r",\s*(in re|ex parte|application of)\s*$", "", folded)
        if ";" in folded:
            folded = folded.split(";", 1)[0]
        for prefix in _CASE_PREFIXES:
            if folded.startswith(prefix):
                folded = folded[len(prefix):]
                break
    return re.sub(r"[^0-9a-z]", "", folded)


def letter_of(key: str) -> str:
    return key[:1].upper() if key[:1].isalpha() else "#"


# --- the table of cases' parentheticals ----------------------------------------------

_MONTH = r"(?:Jan|Feb|Mar|Apr|May|June?|July?|Aug|Sept?|Oct|Nov|Dec)\.?"
_PAREN_RE = re.compile(r"\(([^()]*?\b(1[6-9]|20)\d{2})\)")


def court_year(citation: str | None) -> str | None:
    """"(Fed. Cir. 2018)" from "882 F.3d 1121 (Fed. Cir. 2018)", "(2023)"
    from "598 U.S. 594 (2023)": the first parenthetical with a year, a
    month and day dropped. None when there is none."""
    if not citation:
        return None
    m = _PAREN_RE.search(citation)
    if not m:
        return None
    inner = m.group(1)
    year = inner[-4:]
    court = re.sub(rf"\s*{_MONTH}\s*\d{{1,2}},?\s*$", "", inner[:-4].strip()).strip().rstrip(",")
    court = re.sub(r"\s+", " ", court)
    return f"({court} {year})" if court else f"({year})"


_REPORTERS = {"F.": "F.", "F.2d": "F.2d", "F.3d": "F.3d", "F.4th": "F.4th", "U.S.": "U.S.",
              "F.Supp.": "F. Supp.", "F.Supp.2d": "F. Supp. 2d", "F.Supp.3d": "F. Supp. 3d",
              "S.Ct.": "S. Ct.", "USPQ": "USPQ", "USPQ2d": "USPQ2d", "U.S.P.Q.2d": "U.S.P.Q.2d"}
_REPORTER_RE = re.compile(r"^\s*(\d+)\s+([A-Za-z][A-Za-z.\s\d]*?)\s+(\d+)\b")
_DOCKET_DATE_RE = re.compile(rf"\(([^()]*?{_MONTH}\s*\d{{1,2}},\s*(?:1[6-9]|20)\d{{2}})\)")


def reporter_cite(citation: str | None) -> str | None:
    """"(378 F. Supp. 2d 780)" from "378 F.Supp.2d 780 (E.D.Mich. 2005)", the
    conventional casebook form for telling same-named cases apart; for an unreported order with no
    reporter, its court and full date, "(E.D. Mich. Jan. 26, 2005)". None
    when the citation gives neither."""
    if not citation:
        return None
    m = _REPORTER_RE.match(citation)
    if m:
        rep = re.sub(r"\s+", " ", m.group(2)).strip()
        rep = _REPORTERS.get(rep.replace(" ", ""), rep)
        return f"({m.group(1)} {rep} {m.group(3)})"
    d = _DOCKET_DATE_RE.search(citation)
    if d:
        return "(" + re.sub(r"\s+", " ", d.group(1)).strip() + ")"
    return court_year(citation)


def disambiguators(entries: list[dict]) -> dict[int, str]:
    """index -> parenthetical for every entry whose display name another entry
    shares: its reporter citation, as casebooks conventionally print it ("(797 F.3d 1020)").
    An entry with no citation gets none."""
    by_name: dict[str, list[int]] = {}
    for k, e in enumerate(entries):
        by_name.setdefault(e["name"].strip(), []).append(k)
    out: dict[int, str] = {}
    for group in by_name.values():
        if len(group) < 2:
            continue
        for k in group:
            cite = reporter_cite(entries[k].get("citation"))
            if cite:
                out[k] = cite
    return out


# --- loading ------------------------------------------------------------------

def load_ledgers(toc_bytes: bytes | None, index_bytes: bytes | None) -> tuple[list, list]:
    toc = json.loads(toc_bytes) if toc_bytes else []
    index = json.loads(index_bytes) if index_bytes else []
    if not isinstance(toc, list) or not isinstance(index, list):
        raise ApparatusError("each apparatus ledger must be a JSON list")
    for e in toc:
        if not isinstance(e, dict) or "name" not in e:
            raise ApparatusError(f"table-of-cases entry without a name: {str(e)[:80]}")
    for e in index:
        if not isinstance(e, dict) or "heading" not in e:
            raise ApparatusError(f"index entry without a heading: {str(e)[:80]}")
    headings = {e["heading"] for e in index}
    bad = [(e["heading"], kind, t) for e in index for kind in ("see", "see_also")
           for t in e.get(kind) or [] if t not in headings]
    if bad:
        raise ApparatusError("index cross-references name no heading: " + "; ".join(
            f"{h!r} {kind.replace('_', ' ')} {t!r}" for h, kind, t in bad[:20])
            + (f" (and {len(bad) - 20} more)" if len(bad) > 20 else ""))
    return toc, index


# --- location ids ------------------------------------------------------------------

@dataclass
class Loc:
    id: str
    part: str
    anchor: str
    item: str           # the ledger item, for messages and the page map
    section: str        # "table_of_cases" or "index"
    pos: int | None = None


@dataclass
class Plan:
    """Every location the ledgers ask for, by id, and each part's
    markdown with its sentinels in place."""
    locs: dict[str, Loc] = field(default_factory=dict)
    toc_items: list[dict] = field(default_factory=list)     # name, paren, principal, ids, heads
    index_items: list[dict] = field(default_factory=list)   # heading, ids, subs, see, see_also
    rendered: dict[str, str] = field(default_factory=dict)  # part id -> markdown with sentinels
    part_locs: dict[str, list[str]] = field(default_factory=dict)  # part id -> ids, k-th sentinel
    unresolved: list[str] = field(default_factory=list)


def plan_locations(toc: list[dict], index: list[dict]) -> Plan:
    plan = Plan()
    n = 0

    def new(prefix: str, part: str, anchor: str, item: str, section: str) -> str:
        nonlocal n
        n += 1
        lid = f"{prefix}{n:05d}"
        plan.locs[lid] = Loc(lid, part, anchor, item, section)
        return lid

    parens = disambiguators(toc)
    for k, e in enumerate(toc):
        ids, heads = [], []
        for o in e.get("occurrences") or []:
            lid = new("t", o["part"], o["anchor"], e["name"], "table_of_cases")
            ids.append(lid)
            if o.get("form") == "heading":
                heads.append(lid)
        plan.toc_items.append({"name": e["name"].strip(), "paren": parens.get(k),
                               "principal": bool(e.get("principal")), "ids": ids,
                               "heads": heads, "key": sort_key(e["name"], case=True)})
    for e in index:
        ids, defined = [], []
        for l in e.get("locators") or []:
            lid = new("x", l["part"], l["anchor"], e["heading"], "index")
            ids.append(lid)
            if l.get("kind") == "defined":
                defined.append(lid)
        subs = []
        for s in e.get("subentries") or []:
            label = f"{e['heading']} / {s['text']}"
            sids, sdef = [], []
            for l in s.get("locators") or []:
                lid = new("x", l["part"], l["anchor"], label, "index")
                sids.append(lid)
                if l.get("kind") == "defined":
                    sdef.append(lid)
            subs.append({"text": s["text"], "key": sort_key(s["text"]), "ids": sids, "defined": sdef})
        plan.index_items.append({"heading": e["heading"], "key": sort_key(e["heading"]),
                                 "ids": ids, "defined": defined, "subs": sorted(subs, key=lambda s: (s["key"], s["text"])),
                                 "see": list(e.get("see") or []),
                                 "see_also": list(e.get("see_also") or [])})
    plan.toc_items.sort(key=lambda i: (i["key"], i["name"], i["paren"] or ""))
    plan.index_items.sort(key=lambda i: (i["key"], i["heading"]))
    return plan


# --- placing the sentinels --------------------------------------------------------

_PREFIX_RES = [re.compile(p) for p in (
    r"#{1,6}\s+",                      # heading
    r">\s*",                           # block quote
    r"[-*+]\s+",                       # bullet
    r"\*{1,3}(?=\S)",                  # opening emphasis or bold lead-in
    r"\d+(?:\.\d+)+\s+",               # section number
    r"\d{1,3}\.\s+",                   # numbered item, note or claim
    r"\(\w{1,6}\)\s+",                 # claim element label
    r"\[\^?[^\]\s]{1,10}\]:?\s+",      # footnote definition or element label
    r"[A-Za-z]{1,4}\.\s+",             # claim element label (a., ii.)
    r":::\S*\s*",                      # fence
)]


def _prefix_end(line: str) -> int:
    i = len(line) - len(line.lstrip())
    while True:
        for rx in _PREFIX_RES:
            m = rx.match(line, i)
            if m and m.end() > i:
                i = m.end()
                break
        else:
            return i


def safe_offset(text: str, pos: int) -> int:
    """Where to put the sentinel for an anchor starting at `pos`: the
    start of the anchor's first word (after the space before it), never
    inside the line's structural prefix; in a heading, the start of the
    heading's text; in a figure line, the caption or credit (-1 when the
    figure prints neither)."""
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    end = len(text) if end < 0 else end
    line = text[start:end]
    col = pos - start
    image = IMAGE_RE.match(line.strip())
    if image:
        # a figure line: only its caption (title) and credit print
        lead = len(line) - len(line.lstrip())
        if image.group("title") is not None:
            return start + lead + image.start("title")
        credit = re.search(r'credit="', image.group("attrs") or "")
        if credit:
            return start + lead + image.start("attrs") + credit.end()
        return -1
    if line.lstrip().startswith("#"):
        col = len(line) - len(line.lstrip())
        col = re.match(r"#{1,6}\s*", line[col:]).end() + col
    prefix = _prefix_end(line)
    if col < prefix:
        col = prefix
    # the start of the word: a marker inside a word (or between an opening
    # parenthesis or quote and its word) splits the text run there
    while col > prefix and not line[col - 1].isspace():
        col -= 1
    return start + col


def _occurrences(text: str, anchor: str) -> list[int]:
    out, at = [], text.find(anchor)
    while at >= 0:
        out.append(at)
        at = text.find(anchor, at + 1)
    return out


def insert_locations(plan: Plan, parts: dict[str, str]) -> list[Finding]:
    """Find every anchor in its part (`parts`: unit id -> the markdown the
    part renders, as verified) and build each part's markdown with
    sentinels. A missing or repeated anchor, or an unknown part, is an
    error naming the ledger item and the part; its id is recorded in
    `plan.unresolved` and gets no marker."""
    findings: list[Finding] = []
    per_part: dict[str, list[tuple[int, str]]] = {p: [] for p in parts}
    for loc in plan.locs.values():
        section = "table of cases" if loc.section == "table_of_cases" else "index"
        if loc.part not in parts:
            problem = "names a part that is not in this volume"
        else:
            hits = _occurrences(parts[loc.part], loc.anchor) if loc.anchor else []
            at = safe_offset(parts[loc.part], hits[0]) if len(hits) == 1 else None
            if at is not None and at >= 0:
                loc.pos = hits[0]
                per_part[loc.part].append((at, loc.id))
                continue
            problem = ("anchor not found" if not hits
                       else f"anchor found {len(hits)} times (must be unique)" if len(hits) > 1
                       else "anchor is in a figure with no printed caption or credit")
        plan.unresolved.append(loc.id)
        findings.append(Finding("apparatus-anchor", "error",
                                f"{section} {loc.item!r}: {problem} in part {loc.part!r}: "
                                f"{loc.anchor!r}"))
    for part, text in parts.items():
        marks = sorted(per_part[part])
        ids = [lid for _pos, lid in marks]
        pieces, last = [], 0
        for k, (pos, _lid) in enumerate(marks):
            pieces.append(text[last:pos])
            pieces.append(loc_sentinel(k))
            last = pos
        pieces.append(text[last:])
        plan.rendered[part] = "".join(pieces)
        plan.part_locs[part] = ids
    return findings


# --- Typst for the two sections ------------------------------------------------------

def _arr(items) -> str:
    items = list(items)
    if not items:
        return "()"
    return "(" + ", ".join(items) + ("," if len(items) == 1 else "") + ")"


def _ids(ids) -> str:
    return _arr(tstr(i) for i in ids)


def _markup(text: str) -> str:
    return "[" + escape(text) + "]"


def table_of_cases_typst(plan: Plan) -> str:
    rows = []
    for item in plan.toc_items:
        rows.append(f"(letter: {tstr(letter_of(item['key']))}, name: {_markup(item['name'])}, "
                    f"paren: {_markup(item['paren']) if item['paren'] else 'none'}, "
                    f"principal: {'true' if item['principal'] else 'false'}, "
                    f"ids: {_ids(item['ids'])}, heads: {_ids(item['heads'])})")
    return (f"#table-of-cases({tstr(TOC_TITLE)}, [{escape(TOC_NOTE)}], "
            + _arr(rows) + ")\n")


def index_typst(plan: Plan) -> str:
    rows = []
    for item in plan.index_items:
        subs = _arr(f"(text: {_markup(s['text'])}, ids: {_ids(s['ids'])}, defined: {_ids(s['defined'])})"
                    for s in item["subs"])
        rows.append(f"(letter: {tstr(letter_of(item['key']))}, heading: {_markup(item['heading'])}, "
                    f"ids: {_ids(item['ids'])}, defined: {_ids(item['defined'])}, subs: {subs}, "
                    f"see: {_arr(_markup(t) for t in item['see'])}, "
                    f"see-also: {_arr(_markup(t) for t in item['see_also'])})")
    return (f"#index-section({tstr(INDEX_TITLE)}, [{escape(INDEX_NOTE)}], "
            + _arr(rows) + ")\n")


# --- after the compile --------------------------------------------------------------

def unplaced(plan: Plan, pages: dict[str, int]) -> dict[str, list[str]]:
    """Ledger items that print with no page: every location they asked
    for went missing. Items with no locations (a See-only heading) don't
    count."""
    out = {"table_of_cases": [], "index": []}
    for item in plan.toc_items:
        if item["ids"] and not any(i in pages for i in item["ids"]):
            out["table_of_cases"].append(item["name"] + (f" {item['paren']}" if item["paren"] else ""))
    for item in plan.index_items:
        if item["ids"] and not any(i in pages for i in item["ids"]):
            out["index"].append(item["heading"])
        for s in item["subs"]:
            if s["ids"] and not any(i in pages for i in s["ids"]):
                out["index"].append(f"{item['heading']} / {s['text']}")
    return out
