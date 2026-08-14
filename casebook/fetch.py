"""Fetch raw opinion text: CourtListener primary, Harvard CAP fallback."""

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

    Matches the convention used by (another tool's credential file) and
    (another tool's credential file). Never logged, never written to output.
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


class FetchResult(NamedTuple):
    raw_path: Path
    meta_path: Path
    provider: str
    chars: int


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = text.replace("■", "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _cap_get(cite, session: requests.Session) -> dict:
    for ordinal in (1, 2, 3):
        url = CAP_URL.format(
            reporter=cite.reporter, volume=cite.volume, page=cite.page, ordinal=ordinal
        )
        resp = session.get(url, timeout=30)
        if resp.status_code == 200:
            return resp.json()
    raise SourceMiss(f"CAP has no case at {cite.reporter}/{cite.volume}/{cite.page}")


def _cap_text(payload: dict) -> str:
    opinions = payload.get("casebody", {}).get("opinions", [])
    for op in opinions:
        if op.get("type") == "majority" and op.get("text"):
            return op["text"]
    for op in opinions:
        if op.get("text"):
            return op["text"]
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
    """Strip tags to prose. CourtListener serves HTML, not plain text."""
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", markup)
    text = re.sub(r"(?i)<(/?)(p|div|br|h[1-6]|blockquote)[^>]*>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = unescape(text)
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
    """Collapse whitespace only — reporter strings vary in spacing, but two
    genuinely different citations must never be treated as the same one."""
    return re.sub(r"\s+", " ", text).strip()


def _citation_matches(requested: str, returned: list[str]) -> bool:
    target = _normalize_cite(requested)
    return any(_normalize_cite(c) == target for c in returned)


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

    # Prefer a non-dissent, non-concurrence opinion when the cluster has
    # more than one (routine for Federal Circuit patent cases). CourtListener's
    # type vocabulary isn't CAP's (e.g. "combined-opinion"), so this is
    # deliberately a substring check, not a taxonomy — fall back to the
    # first opinion if nothing looks unambiguously like the lead one.
    chosen = opinions[0]
    for op in opinions:
        op_type = (op.get("type") or "").lower()
        if "dissent" not in op_type and "concur" not in op_type:
            chosen = op
            break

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
            text = _html_to_text(value) if field != "plain_text" else value
            if text.strip():
                return {
                    "text": text,
                    "id": opinion_id,
                    "field": field,
                    "url": f"https://www.courtlistener.com/opinion/{opinion_id}/",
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
    for name in order:
        try:
            if name == "cap":
                payload = _cap_get(parse_citation(citation), session)
                text = _cap_text(payload)
                url = "https://static.case.law/"
            else:
                got = _courtlistener_search(citation, token, session)
                text, url = got["text"], got["url"]
                cl_detail = got
            used = name
            break
        except (SourceMiss, UnknownReporter) as exc:
            misses.append(f"{name}: {exc}")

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
    meta_path.write_text(json.dumps(meta, indent=2))
    return FetchResult(raw_path, meta_path, used, len(body))
