"""Fetch raw opinion text: CourtListener primary, Harvard CAP fallback.

CourtListener's API needs a token (COURTLISTENER_TOKEN, else the file
~/.config/courtlistener/api-key). Without one, `provider="auto"` uses CAP
only. In auto mode a CourtListener HTTP or network failure (401, rate
limit, timeout, connection error) is recorded and the fetch falls back to
CAP; with `provider="courtlistener"` the same failure is raised as is.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from datetime import date
from html import unescape
from pathlib import Path
from typing import NamedTuple

import requests

from casebook.reporters import UnknownReporter, parse_citation

CAP_URL = "https://static.case.law/{reporter}/{volume}/cases/{page:04d}-{ordinal:02d}.json"
CL_SEARCH = "https://www.courtlistener.com/api/rest/v4/search/"
CL_OPINION = "https://www.courtlistener.com/api/rest/v4/opinions/{id}/"

TOKEN_FILE = Path.home() / ".config" / "courtlistener" / "api-key"


def courtlistener_token() -> str | None:
    """Environment variable first, then the machine's credential file.

    The file follows the common ~/.config/<service>/api-key convention.
    Never logged, never written to output.
    """
    from_env = os.environ.get("COURTLISTENER_TOKEN")
    if from_env and from_env.strip():
        return from_env.strip()
    if TOKEN_FILE.exists():
        value = TOKEN_FILE.read_text().strip()
        if value:
            return value
    return None


class SourceMiss(RuntimeError):
    """Raised when a provider has no usable text for a citation."""


class ProviderFallbackWarning(RuntimeWarning):
    """Auto mode fell back to CAP after a CourtListener request failed."""


class FetchResult(NamedTuple):
    raw_path: Path
    meta_path: Path
    provider: str
    chars: int


# THE PARAGRAPH INVARIANT
#
# Every raw file this module writes has its paragraphs separated by a blank
# line, and no paragraph carries an internal newline. It is not cosmetic:
# `assemble._crosses_paragraph` decides whether an omission is
# intra-paragraph (splice the neighbours inline) or cross-paragraph (keep
# the break) by looking for exactly that blank line. A provider whose text
# has none makes the heuristic answer "intra-paragraph" for every omission
# and collapse the chapter into run-on text.
#
# That was the state of the CAP path. CAP's `casebody` text is one line per
# paragraph with single newlines -- the committed fixture has 132 lines and
# zero blank ones -- and `_clean`'s `\n{3,}` collapse never creates a blank
# line that isn't already there. CourtListener only satisfied the invariant
# by accident, because `_html_to_text` maps both `<p>` and `</p>` to a
# newline and so happens to emit `\n\n` between paragraphs.
#
# Each provider now establishes the invariant explicitly, on the signal its
# own format actually carries:
#   - CAP text: a newline IS a paragraph break -> `_split_paragraphs`
#   - CourtListener HTML: a block tag is a paragraph break, and any other
#     newline is source formatting inside one -> `_html_to_text`
#   - CourtListener `plain_text`: hard-wrapped, blank-line delimited, so a
#     blank line is the break and a lone newline is a wrap -> `_unwrap_paragraphs`
# Both helpers are idempotent, so re-normalising already-conforming text is
# a no-op.


# Stands in for a block tag while layout whitespace is flattened, so the
# paragraph break survives the flattening that removes every other newline.
# A control character, because it must not occur in opinion text.
_BLOCK_MARK = "\x00"


def _split_paragraphs(text: str) -> str:
    """One paragraph per non-blank line, separated by a blank line."""
    return "\n\n".join(
        stripped for line in text.split("\n") if (stripped := line.strip())
    )


def _unwrap_paragraphs(text: str) -> str:
    """Blank lines separate paragraphs; a lone newline is a soft wrap and
    becomes a space."""
    paragraphs = re.split(r"\n[ \t]*\n", text)
    return "\n\n".join(
        joined
        for para in paragraphs
        if (joined := " ".join(line.strip() for line in para.split("\n")).strip())
    )


# A word broken across a line by the typesetter, with the break flattened
# into a space: "blood- stream", "an- tibodies", "hunting li- cense". Seen in
# CourtListener's slip-opinion text, whose justified two-column PDF layout
# hyphenates heavily -- Amgen alone carried 181, against zero in every other
# Part 2 source. It is not cosmetic: "hunting li- cense" makes one of the
# opinion's most quoted phrases unsearchable and unquotable.
#
# The guard is the suspended compound -- "pre- and post-trial", "co- or
# counter-claim" -- where the hyphen is the author's and the space is real.
# It takes BOTH halves to identify one: a genuine prefix before the hyphen
# AND a conjunction or preposition after it.
#
# Testing only what follows is not enough, and the failure is silent.
# Rosaire carries "the pri- or art"; "or" is a conjunction, so a
# follows-only guard refuses the join and leaves broken text on the page.
# English is full of words whose broken tail is also a function word --
# pri|or, fact|or, maj|or, with|in, there|by.
#
# Both halves are anchored to this hyphen -- the prefix must end where the
# hyphen begins, the function word must start where it ends. A window search
# would let a suspended compound elsewhere in the sentence suppress a real
# join a few words away.
_HYPHEN_BREAK = re.compile(r"(?<=[a-z])- (?=[a-z])")
_PREFIX_BEFORE = re.compile(
    r"(?:^|\W)(?:pre|post|non|co|anti|self|inter|intra|multi|pseudo|quasi"
    r"|sub|super|semi|over|under|counter|cross|mid|extra|proto)$",
    re.IGNORECASE,
)
_FUNCTION_AFTER = re.compile(
    r"(?:and|or|nor|to|but|the|of|a|an|in|for|with|by)\b",
    re.IGNORECASE,
)


def _rejoin_hyphenation(text: str) -> str:
    def repl(match: re.Match) -> str:
        before = text[max(0, match.start() - 12) : match.start()]
        after = text[match.end() : match.end() + 12]
        suspended = _PREFIX_BEFORE.search(before) and _FUNCTION_AFTER.match(after)
        return "- " if suspended else ""

    return _HYPHEN_BREAK.sub(repl, text)


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = text.replace("■", "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = _rejoin_hyphenation(text)
    return text.strip()


def _cap_get(cite, session: requests.Session, requested: str) -> tuple[dict, int, list[str]]:
    """Walk the ordinals at a reporter page and return the case that
    actually carries `requested`.

    The ordinal exists precisely because two cases can begin on the same
    reporter page, so "first URL that returns 200" is not an answer to
    "which case is this" -- and a credential-less run reaches CAP with no
    CourtListener guard ahead of it, so an unchecked hit here becomes a raw
    file the rest of the pipeline treats as verified. Every payload carries
    its own `citations`, so the check costs nothing but reading them.

    Matching reuses `_citation_matches`, the same normalisation the
    CourtListener path applies, so the two providers accept and reject the
    same things.

    Returns (payload, ordinal, the payload's citation strings).
    """
    seen: list[str] = []
    for ordinal in (1, 2, 3):
        url = CAP_URL.format(
            reporter=cite.reporter, volume=cite.volume, page=cite.page, ordinal=ordinal
        )
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            continue
        payload = resp.json()
        citations = [
            c.get("cite") for c in payload.get("citations", []) if c.get("cite")
        ]
        if _citation_matches(requested, citations):
            return payload, ordinal, citations
        seen.append(f"ordinal {ordinal}: {payload.get('name_abbreviation')} {citations}")

    if seen:
        raise SourceMiss(
            f"CAP has cases at {cite.reporter}/{cite.volume}/{cite.page} but none "
            f"carries the requested citation {requested!r}. Found -- "
            + "; ".join(seen)
            + ". Refusing to use a possible mismatch."
        )
    raise SourceMiss(f"CAP has no case at {cite.reporter}/{cite.volume}/{cite.page}")


def _cap_text(payload: dict) -> str:
    opinions = payload.get("casebody", {}).get("opinions", [])
    for op in opinions:
        if op.get("type") == "majority" and op.get("text"):
            return _split_paragraphs(op["text"])
    for op in opinions:
        if op.get("text"):
            return _split_paragraphs(op["text"])
    raise SourceMiss("CAP payload contained no opinion text")


def _build_cp1252_repair_table() -> dict[int, str]:
    """Map each CP1252 C1-range codepoint (0x80-0x9F) to the character it
    should have been -- skipping the handful of codepoints CP1252 leaves
    undefined in that range."""
    table: dict[int, str] = {}
    for codepoint in range(0x80, 0xA0):
        try:
            table[codepoint] = bytes([codepoint]).decode("cp1252")
        except UnicodeDecodeError:
            continue
    return table


# CourtListener's `html_lawbox` field carries mojibake baked into its
# stored text, not a decoding bug on our end: verified live against
# opinion 107160 (Graham v. John Deere, 383 U.S. 1) with a byte-level
# check on the raw HTTP response -- the wire bytes are `\xc2\x97`, valid
# UTF-8 for U+0097, exactly where the source opinion has an em dash. That
# is what you get when a CP1252 byte (0x97 = em dash) is decoded as
# Latin-1 (giving U+0097, a C1 control code) and the result is then
# correctly UTF-8-encoded for storage/transmission -- so the mis-decode
# happened once, upstream, on CourtListener's side, and every hop since
# (their JSON encoding, this client's `requests` decoding, confirmed
# above to select UTF-8 correctly for both) has faithfully preserved that
# already-wrong codepoint. A scan of html_lawbox across several older
# opinions (2026-08-14) found only U+0097 in practice, but a genuine C1
# control code (U+0080-U+009F) has no legitimate place in case-law prose,
# so the repair below covers the whole CP1252 control range on general
# principle rather than patching the one character seen so far. It is
# scoped to `_html_to_text` -- the CourtListener HTML-to-text boundary --
# so CAP text (which never passes through this function) is untouched,
# and it runs before `_clean`, so `_clean`'s own contract doesn't change.
_CP1252_MOJIBAKE_TABLE = _build_cp1252_repair_table()


def _html_to_text(markup: str) -> str:
    """Strip tags to prose. CourtListener serves HTML, not plain text.

    Block tags become a blank line, not a single newline: they are the only
    paragraph signal in the markup, and the paragraph invariant above
    depends on the result carrying one.

    A BLOCK TAG IS THE ONLY THING PERMITTED TO CREATE ONE. Every other
    newline in the markup is HTML source formatting, and `xml_harvard` is
    pretty-printed, so an inline tag routinely sits alone on its own
    indented line:

        <em>
         In
        </em>
        re

    Removing the tag leaves the newlines that bracketed it adjacent, and
    `\\n  \\n` is indistinguishable from a paragraph break -- so every
    italicised case name, `Id.`, and emphasised phrase used to split into
    standalone paragraphs, fracturing citations mid-sentence. That damaged
    317 paragraph joins across Parts 2 and 3, reached the shipped Part 2
    PDF, and additionally corrupted `assemble._crosses_paragraph`, which
    reads blank lines to decide whether an omission's ellipsis stands alone.

    The fix is to make the block tag the *only* newline source: mark block
    tags with a sentinel, drop every other tag, flatten all remaining
    whitespace to single spaces, and only then expand the sentinel. Layout
    whitespace cannot survive to be mistaken for structure.
    """
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", markup)
    text = re.sub(r"(?i)<(/?)(p|div|br|h[1-6]|blockquote)[^>]*>", _BLOCK_MARK, text)
    text = re.sub(r"<[^>]+>", "", text)
    text = unescape(text)
    text = re.sub(r"\s+", " ", text)
    text = text.replace(_BLOCK_MARK, "\n\n")
    return _unwrap_paragraphs(_repair_cp1252(text))


def _repair_cp1252(text: str) -> str:
    """Undo the upstream Latin-1/CP1252 mis-decode described above.

    Applied to every CourtListener text field, not just the HTML ones: the
    mojibake is baked into CourtListener's stored text, so `plain_text` is
    exposed to it exactly as `html_lawbox` is, and scoping the repair to
    `_html_to_text` left the one field that bypasses HTML also bypassing
    the repair.
    """
    return text.translate(_CP1252_MOJIBAKE_TABLE)


# Verified against the live v4 API on 2026-08-14 (Graham, opinion 107160):
#   - search results are CLUSTERS and carry no top-level "id"; the opinion id
#     is results[0]["opinions"][0]["id"]
#   - plain_text was EMPTY; html_lawbox / xml_harvard / html_with_citations
#     carried the text
#   - html_lawbox retains the caption, counsel block, and star pagination
#     ("*2"), all of which the spec has explicit omit categories and a
#     star-page insert class for — so it is preferred over the Harvard body,
#     which begins at "Mr. Justice Clark delivered the opinion".
_TEXT_FIELDS = ("html_lawbox", "xml_harvard", "html_with_citations", "html", "plain_text")


def _normalize_cite(text: str) -> str:
    """Collapse whitespace and drop a trailing parenthesised year.

    Nothing else — reporter strings vary in spacing, and a spec's citation
    is routinely written with the decision year ("383 U.S. 1 (1966)") where
    a provider's citation field carries the bare reporter cite ("383 U.S.
    1"); volume, reporter and page already identify the case, so the year
    is decoration, not a discriminant. Two genuinely different citations
    must still never normalise to the same string, so no other slack is
    given.
    """
    text = re.sub(r"\(\s*\d{4}\s*\)\s*$", "", text.strip())
    return re.sub(r"\s+", " ", text).strip()


def _citation_matches(requested: str, returned: list[str]) -> bool:
    target = _normalize_cite(requested)
    return any(_normalize_cite(c) == target for c in returned)


def _reader_url(cluster: dict, opinion: dict, opinion_id) -> str:
    """The opinion's page for readers. CourtListener's pages are keyed by
    cluster, not opinion: /opinion/<cluster id>/<slug>/. An opinion id in
    that slot opens a different case whenever the two ids differ (Alice:
    opinion 8129826, cluster 8168051), so prefer the absolute_url the API
    gives, then the cluster id; the opinion id only as a last resort."""
    for path in (opinion.get("absolute_url"), cluster.get("absolute_url")):
        if path:
            return "https://www.courtlistener.com" + path if path.startswith("/") else path
    cluster_id = cluster.get("cluster_id") or opinion.get("cluster_id")
    return f"https://www.courtlistener.com/opinion/{cluster_id or opinion_id}/"


def _courtlistener_search(citation: str, token: str | None, session) -> dict:
    if not token:
        raise SourceMiss(
            "No CourtListener token. Set COURTLISTENER_TOKEN, or store the "
            f"token at {TOKEN_FILE} (mode 600). Get one from "
            "courtlistener.com → Profile → API."
        )
    headers = {"Authorization": f"Token {token}"}
    # A bare quoted citation (q='"383 U.S. 1"') is a full-text search and
    # matches any opinion that merely *cites* this case, not the case
    # itself — verified live 2026-08-14, where it returned a Federal
    # Circuit dissent quoting Graham instead of Graham. The `citation:`
    # field-scoped query restricts the match to the citation field and
    # returns exactly one result for a real citation.
    resp = session.get(
        CL_SEARCH, params={"q": f'citation:"{citation}"', "type": "o"},
        headers=headers, timeout=45,
    )
    resp.raise_for_status()
    results = resp.json().get("results") or []
    if not results:
        raise SourceMiss(f"CourtListener returned no results for {citation!r}")

    top = results[0]
    returned_citations = top.get("citation") or []
    if not _citation_matches(citation, returned_citations):
        raise SourceMiss(
            f"CourtListener's top result does not carry the requested "
            f"citation. Requested {citation!r}, cluster carried "
            f"{returned_citations!r} (case: {top.get('caseName')!r}). "
            "Refusing to use a possible mismatch."
        )
    competing = [r.get("citation") for r in results] if len(results) > 1 else None

    opinions = top.get("opinions") or []
    if not opinions:
        raise SourceMiss("CourtListener cluster carried no opinion id")

    # Pick the opinion carrying the court's holding. This must be a positive
    # preference, not an exclusion list: Ariad's en banc cluster offers
    # ["in-part-opinion", "in-part-opinion", "combined-opinion",
    # "lead-opinion", "concurrence-opinion"], and an exclude-dissent-and-
    # concurrence filter admits "in-part-opinion" (Rader's dissent-in-part)
    # as the first survivor — verified live 2026-08-14, which silently
    # sourced a dissent as if it were the opinion of the court.
    #
    # "combined" ranks first because it is the whole case, separate opinions
    # included: strictly more raw text for a spec to select from, and what
    # every single-opinion cluster already returns. If a cluster offers
    # nothing recognisable, refuse rather than guess — a wrong opinion reads
    # as perfectly well-formed and will not trip any downstream check.
    if len(opinions) == 1:
        # Nothing to choose between, and the type may be absent entirely.
        chosen = opinions[0]
    else:
        for want in ("combined", "lead", "majority", "unanim", "plurality"):
            chosen = next(
                (op for op in opinions if want in (op.get("type") or "").lower()),
                None,
            )
            if chosen:
                break
        else:
            raise SourceMiss(
                f"CourtListener cluster for {citation!r} offers no lead or "
                f"combined opinion among {len(opinions)}; available types "
                f"were {[op.get('type') for op in opinions]!r}. Refusing to "
                "guess which opinion carries the holding."
            )

    opinion_id = chosen.get("id")
    if not opinion_id:
        raise SourceMiss("CourtListener cluster carried no opinion id")

    detail = session.get(
        CL_OPINION.format(id=opinion_id), headers=headers, timeout=45
    )
    detail.raise_for_status()
    body = detail.json()

    for field in _TEXT_FIELDS:
        value = body.get(field) or ""
        if value.strip():
            text = (
                _html_to_text(value)
                if field != "plain_text"
                else _unwrap_paragraphs(_repair_cp1252(value))
            )
            if text.strip():
                return {
                    "text": text,
                    "id": opinion_id,
                    "field": field,
                    "url": _reader_url(top, body, opinion_id),
                    "opinion_type": chosen.get("type"),
                    "citation_match": returned_citations,
                    "result_count": len(results),
                    "competing_citations": competing,
                }

    raise SourceMiss(
        f"CourtListener opinion {opinion_id} had no usable text in any of "
        f"{_TEXT_FIELDS}"
    )


def fetch_case(
    citation: str,
    case_id: str,
    out_dir: Path,
    provider: str = "auto",
    session: requests.Session | None = None,
) -> FetchResult:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    session = session or requests.Session()
    token = courtlistener_token()

    order = {
        "auto": ("courtlistener", "cap"),
        "courtlistener": ("courtlistener",),
        "cap": ("cap",),
    }[provider]

    misses: list[str] = []
    text = ""
    used = ""
    url = ""
    cl_detail: dict = {}
    cap_detail: dict = {}
    for name in order:
        try:
            if name == "cap":
                payload, ordinal, cap_citations = _cap_get(
                    parse_citation(citation), session, citation
                )
                text = _cap_text(payload)
                url = "https://static.case.law/"
                cap_detail = {
                    "ordinal": ordinal,
                    "citations": cap_citations,
                    "name": payload.get("name_abbreviation") or payload.get("name"),
                }
            else:
                got = _courtlistener_search(citation, token, session)
                text, url = got["text"], got["url"]
                cl_detail = got
            used = name
            break
        except (SourceMiss, UnknownReporter) as exc:
            misses.append(f"{name}: {exc}")
        except (requests.RequestException, ValueError) as exc:
            # A provider/network failure (HTTP error, timeout, bad JSON).
            # Only auto mode recovers; an explicit provider fails as it did.
            if provider != "auto" or name != "courtlistener":
                raise
            note = (f"courtlistener: request failed ({type(exc).__name__}: {exc}); "
                    "falling back to CAP")
            misses.append(note)
            import warnings
            warnings.warn(note, ProviderFallbackWarning, stacklevel=2)

    if not used:
        raise SourceMiss(
            f"No source had {citation!r}. Tried:\n  " + "\n  ".join(misses)
        )

    body = _clean(text)
    raw_path = out_dir / f"{case_id}.md"
    meta_path = out_dir / f"{case_id}.meta.json"
    raw_path.write_text(body)
    meta: dict = {
        "id": case_id,
        "citation": citation,
        "provider": used,
        "url": url,
        "retrieved": date.today().isoformat(),
        "chars": len(body),
        "misses": misses,
    }
    if used == "courtlistener":
        # Auditability for the citation-match and opinion-selection guards:
        # what was requested, what the cluster actually carried, whether the
        # search was ambiguous, and which opinion (and type) was chosen.
        meta["courtlistener_opinion_id"] = cl_detail.get("id")
        meta["courtlistener_opinion_type"] = cl_detail.get("opinion_type")
        meta["courtlistener_matched_citation"] = cl_detail.get("citation_match")
        meta["courtlistener_result_count"] = cl_detail.get("result_count")
        if cl_detail.get("competing_citations"):
            meta["courtlistener_competing_citations"] = cl_detail["competing_citations"]
    if used == "cap" and cap_detail:
        # Same auditability the CourtListener path records: which ordinal at
        # this reporter page was taken, and what citations that payload
        # actually carried to justify taking it.
        meta["cap_ordinal"] = cap_detail["ordinal"]
        meta["cap_matched_citation"] = cap_detail["citations"]
        meta["cap_case_name"] = cap_detail["name"]
    meta_path.write_text(json.dumps(meta, indent=2))
    return FetchResult(raw_path, meta_path, used, len(body))
