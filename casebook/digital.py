"""The digital edition of a volume (`casebook build-volume --digital`).

The digital edition is the print (KDP) interior with live links: the same
layout and the same text on the same pages, plus

- a PDF outline (bookmarks): the front matter, each part, section and
  case, and each back-matter section (`outline_entries`, `apply_outline`);
- links from the Summary of Contents and Contents entries to their
  headings, from Table of Cases and Index page numbers to the pages they
  name, and from each case name to the opinion's source URL (the template
  sets these when the build passes `cb-links`; see book.typ);
- the document title, author and subject from the volume manifest.

Word-exactness is checked, not assumed. A digital build also compiles the
print interior from the same inputs, strips both files exactly as the KDP
edition is stripped (`strip_for_kdp`), and compares the text of every page
(`compare_page_texts`): the digital file against its stripped copy, and the
stripped copy against the print interior. Any difference in page count or
page text fails the build.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from casebook.typst.convert import CASE_HEADING_RE

# Contents entry kinds that become bookmarks, and their nesting.
_BODY_KINDS = ("part", "section", "case", "back")


def meta_path_for(raw_path: Path) -> Path:
    """cases/raw/<id>.md -> cases/raw/<id>.meta.json (the fetch record)."""
    raw_path = Path(raw_path)
    return raw_path.with_name(raw_path.name.rsplit(".", 1)[0] + ".meta.json")


CASE_LINKS_SCHEMA_PATH = Path(__file__).parent / "schemas" / "case-links.schema.json"


class CaseLinksError(ValueError):
    """A case-links ledger is not valid JSON or fails its schema."""


def load_case_links(data: bytes) -> dict[str, dict]:
    """Parse and validate a case-links ledger (case-links.schema.json)."""
    from casebook.editorial import validator_for
    try:
        ledger = json.loads(data)
    except json.JSONDecodeError as exc:
        raise CaseLinksError(f"case-links ledger is not JSON: {exc}") from exc
    schema = json.loads(CASE_LINKS_SCHEMA_PATH.read_text())
    errors = sorted(validator_for(schema).iter_errors(ledger), key=lambda e: list(e.path))
    if errors:
        raise CaseLinksError("case-links ledger failed validation:\n" + "\n".join(
            f"  at {'/'.join(str(p) for p in e.absolute_path) or '(root)'}: {e.message}"
            for e in errors))
    return ledger


def case_urls(markdown: str, components: list[tuple[dict, int | None]], all_starts: list[int],
              read_meta, ledger: dict[str, dict] | None = None,
              case_ids: dict[str, str] | None = None) -> tuple[dict[int, str], list[str]]:
    """{caption line: source URL} for the case components of one part.

    `components` is [(component, first line)] for every component of the
    part in order; `all_starts` the first lines of all of them (to bound
    the caption search); `read_meta(component)` returns the parsed
    `<raw>.meta.json` or None. Returns the map and a list of problems (a
    captioned case with no meta file or no URL). A case component with no
    caption of its own (a dissent set as its own component) is skipped.

    `ledger` (a case-links ledger) and `case_ids` (component path -> case
    spec id): a case with a ledger entry links to the entry's checked URL;
    one without falls back to its meta url."""
    problems: list[str] = []
    starts_sorted = sorted(s for s in all_starts if s is not None)
    lines = markdown.split("\n")
    out: dict[int, str] = {}
    for component, start in components:
        if component.get("kind") != "case" or start is None:
            continue
        end = next((s for s in starts_sorted if s > start), len(lines))
        caption = next((i for i in range(start, end)
                        if lines[i].strip().startswith("## ")
                        and CASE_HEADING_RE.match(lines[i].strip()[3:].strip())), None)
        entry = (ledger or {}).get((case_ids or {}).get(component["path"], ""))
        if entry is not None:
            if caption is not None:
                out[caption] = entry["url"]
            continue
        meta = read_meta(component)
        url = meta.get("url") if isinstance(meta, dict) else None
        if caption is None:
            continue  # a component without its own caption (e.g. a separate dissent)
        if not url:
            problems.append(f"{component['path']}: no source URL "
                            f"({meta_path_for(component['raw']).as_posix()} "
                            f"{'has no url' if meta is not None else 'is missing'}); "
                            "its case name carries no source link")
        else:
            out[caption] = url
            problem = reader_url_problem(url)
            if problem:
                problems.append(f"{component['path']}: source URL {url} {problem}")
    return out, problems


_CL_API_RE = re.compile(r"^https?://(?:www\.)?courtlistener\.com/api/")


def reader_url_problem(url: str) -> str | None:
    """Why a source URL is no page for a reader, or None. CourtListener
    API URLs answer 401 without a token; a bare host names no case."""
    if _CL_API_RE.match(url):
        return ("is a CourtListener API endpoint (readers get 401); refetch the case "
                "or set the meta url to its /opinion/<cluster id>/ page")
    if urlparse(url).path in ("", "/"):
        return "names no case (a bare host)"
    return None


def outline_entries(page_map: dict, toc: list[dict], colophon: bool) -> list[list]:
    """The PDF outline: [level, title, page, dest] rows for `set_toc`.

    Front matter (title page, copyright page, colophon, Summary of
    Contents, Contents) at level 1; then each part at level 1, its
    sections at 2 and its cases under the section (or under the part
    when no section precedes them); each back-matter section at level 1.
    Notes heads are left out. `toc` is the template's export (kind, num,
    title as plain text, page, y)."""
    import pymupdf
    rows: list[list] = []

    def row(level, title, page, y=None):
        dest = {"kind": pymupdf.LINK_GOTO, "page": page - 1, "zoom": 0,
                "to": pymupdf.Point(0, max(0.0, (y or 0.0) - 6.0))}
        rows.append([level, " ".join(str(title).split()), page, dest])

    hooks = page_map.get("hooks", {})
    titles = [o for o in page_map.get("openers", []) if o["kind"] == "title"]
    hook_pages = {hooks.get("summary-of-contents"), hooks.get("contents")}
    if titles:
        title_page = titles[0]["page"]
        row(1, "Title Page", title_page)
        row(1, "Copyright", title_page + 1)
        if colophon:
            later = [o["page"] for o in titles[1:] if o["page"] not in hook_pages]
            if later:
                row(1, "Colophon", later[0])
    if hooks.get("summary-of-contents"):
        row(1, "Summary of Contents", hooks["summary-of-contents"])
    if hooks.get("contents"):
        row(1, "Contents", hooks["contents"])

    level_part = level_section = None
    for e in toc:
        kind = e["kind"]
        if kind not in _BODY_KINDS:
            continue
        title = e["title"]
        if kind == "part":
            row(1, f"Part {e['num']}. {title}", e["page"], e["y"])
            level_part, level_section = 1, None
        elif kind == "back":
            row(1, title, e["page"], e["y"])
            level_part = level_section = None
        elif kind == "section":
            level = (level_part or 0) + 1
            row(level, f"{e['num']} {title}" if e.get("num") else title, e["page"], e["y"])
            level_section = level
        else:  # case
            parent = level_section or level_part or 0
            row(parent + 1, title, e["page"], e["y"])
    return rows


def apply_outline(pdf: Path, rows: list[list], metadata: dict[str, str]) -> None:
    """Write the outline into `pdf`, open it with the bookmarks panel
    showing, and fill in any document metadata Typst left empty."""
    import pymupdf
    pdf = Path(pdf)
    fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=pdf.parent)
    os.close(fd)
    try:
        with pymupdf.open(pdf) as doc:
            doc.set_toc(rows)
            meta = dict(doc.metadata or {})
            for key, value in metadata.items():
                if value and not meta.get(key):
                    meta[key] = value
            doc.set_metadata({k: v for k, v in meta.items()
                              if k in ("title", "author", "subject", "keywords",
                                       "creator", "producer", "creationDate", "modDate")
                              and v})
            doc.set_pagemode("UseOutlines")
            doc.save(tmp, garbage=3, deflate=True)
        os.replace(tmp, pdf)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def page_texts(pdf: Path) -> list[str]:
    """The text of every page, as pymupdf extracts it (running heads,
    folios and footnotes included)."""
    import pymupdf
    with pymupdf.open(pdf) as doc:
        return [page.get_text() for page in doc]


def compare_page_texts(a: list[str], b: list[str]) -> dict:
    """Page count and per-page text equality of two extractions."""
    differing = [k + 1 for k in range(min(len(a), len(b))) if a[k] != b[k]]
    return {"pages": len(a), "other_pages": len(b), "same_page_count": len(a) == len(b),
            "differing_pages": differing,
            "identical": len(a) == len(b) and not differing}


def link_inventory(pdf: Path) -> dict:
    """Counts of the file's links and outline entries: internal links,
    URI links by host, the distinct URIs, and outline rows by level."""
    import pymupdf
    internal = 0
    hosts: Counter = Counter()
    uris: set[str] = set()
    with pymupdf.open(pdf) as doc:
        for page in doc:
            for link in page.get_links():
                if link["kind"] == pymupdf.LINK_GOTO or link["kind"] == pymupdf.LINK_NAMED:
                    internal += 1
                elif link["kind"] == pymupdf.LINK_URI:
                    hosts[urlparse(link.get("uri", "")).netloc] += 1
                    uris.add(link.get("uri", ""))
        toc = doc.get_toc()
        metadata = {k: v for k, v in (doc.metadata or {}).items()
                    if k in ("title", "author", "subject") and v}
    return {"internal_links": internal, "uri_links": dict(sorted(hosts.items())),
            "distinct_uris": len(uris), "outline_entries": len(toc),
            "outline_by_level": dict(sorted(Counter(lvl for lvl, *_ in toc).items())),
            "metadata": metadata, "_uris": sorted(uris)}


def read_meta_json(path: Path) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
