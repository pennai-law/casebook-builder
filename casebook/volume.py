"""Build one printed volume from several unit manifests.

A volume manifest (`schemas/volume.schema.json`) names the title-page and
copyright metadata and the unit manifests that make up the body, in order.
`build_volume` produces one PDF:

- front matter, roman-numbered: half-title (i), blank (ii), title page
  (iii), copyright page (iv: license, edition, ISBN, imprint, figure
  credits), a
  contents hook, a second half-title on a recto and its blank verso;
- the body, arabic from 1: every part through the unit pipeline
  (`build.assemble_components`, the same anchor walk and audit record as a
  single-part build), each opening on a right-hand page; a blank verso,
  when parity needs one, carries no running head, folio or draft line;
- back matter: the parts' `*-sources-and-reuse.md` components gathered
  into one "Sources and Reuse" section with one `##` subsection per part,
  then an empty hook for statutes, then the Table of Cases and the Index
  when the manifest names `apparatus` ledgers (`casebook/apparatus.py`;
  empty hooks otherwise), each opening on a recto.

Verification mirrors `build_unit`. Every part is assembled and verified
whole (sources component included) before anything renders; the volume is
rendered once; then each part's page range, and the Sources and Reuse
range, is cut out of the PDF and checked with `verify_pdf` against exactly
the markdown that part contributed. The ranges come from Typst labels
read back with `typst eval` (see `page-map.json`), not from text search.
The KDP edition is verified with its links, stripped, and verified again.

The run is an immutable bundle under `<out>/runs/<volume>/<uuid>/`:
`run.json`, `<volume>.pdf`, `<volume>.typ`, `<volume>.md` (the whole
volume's markdown, for reading), `parts/<unit>.md` and `sources.md` (what
each range was verified against), `<volume>.audit.json`, `page-map.json`
and, for the KDP edition, `preflight.json`. Only a verified run is copied
to `<out>/<volume>.pdf` etc. and named in `<volume>.current.json`.

Page map
--------
`page-map.json` records, for the compiled volume: the physical page count;
`page_labels` (index = physical page - 1: "i", "ii", ... then "1", "2",
...); `body_start`; `blank_pages`; `openers` (kind "half-title", "title",
"part", "back", each with physical page and folio); `parts` and `sources`
(page ranges); `table_of_cases` and `index` (page ranges, when the
volume has apparatus, each with `unplaced`: ledger items that print with
no page); `locations` (each apparatus location id -> physical page);
`hooks`; and `components`, one entry per manifest component
in order, with its unit, manifest path, placement ("body" or
"back-matter"), the physical page its first block lands on, that page's
label, and the last page it can reach (the next component's first page).

To find the page of an exact snippet within a component (the Phase 3
locator: component path plus exact anchor text), call
`locate(page_map_path, component_path, snippet)` or run
`casebook locate <page-map.json> <component> "<snippet>"`. It searches only
that component's page range, comparing text the way `verify_pdf` does
(soft hyphens and line-end hyphenation undone, quotes folded, whitespace
and case collapsed), and returns the physical page and printed folio where
the snippet starts; LookupError if the snippet is not in the component.
"""
from __future__ import annotations

import dataclasses
import json
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

import jsonschema
import yaml

from casebook.build import (
    _atomic_json, _changed_inputs, _complete_run, _engine_identity, _file_hash,
    _parse_unit, _sha256, assemble_components, join_pieces, verify_components,
)
from casebook.editorial import resolve, validator_for
from casebook.figures import IMAGE_RE, figure_caption, parse_image_attrs
from casebook.timing import stage as _stage
from casebook.typst.render import CREDIT_ICON  # noqa: F401  (re-exported)
from casebook.typst.convert import LOC_CALL_RE, PART_HEADING_RE, markdown_to_typst, tstr
from casebook.verify import Finding, _normalise, _sentences, _vocabulary, verify_pdf

VOLUME_SCHEMA_PATH = Path(__file__).parent / "schemas" / "volume.schema.json"
TODO_MARK = "TODO-METADATA"
DEFAULT_CREDIT_TEXT = "Created by the Penn Carey Law AI Project Casebook Builder"
DEFAULT_CREDIT_URL = "https://pennai.law/casebook"


def credit_url_display(url: str) -> str:
    """The printed form of a credit URL: no scheme, no trailing slash."""
    return re.sub(r"^https?://", "", url).rstrip("/")
# Markers earlier manifests used; still detected so old drafts keep failing
# KDP preflight until their metadata is supplied.
LEGACY_TODO_MARKS = ("TODO-POLK",)
TODO_MARKS = (TODO_MARK, *LEGACY_TODO_MARKS)
SOURCES_TITLE = "Sources and Reuse"
STATUTES_TITLE = "Selected Patent Statutes"
BACK_TITLES = {None: SOURCES_TITLE, "sources": SOURCES_TITLE, "statutes": STATUTES_TITLE,
               "table-of-cases": "Table of Cases", "index": "Index"}
PAGE_MAP_QUERY = "query(<cb-page-map>).first().value"
METADATA_FIELDS = ("title", "volume_label", "edition", "author", "author_title",
                   "institution", "version", "isbn")


# Editorial options that shape the whole volume's pages: set at book level.
_PAGE_OPTIONS = ("trim", "notes_banner", "case_heading_style", "case_heading_court_line")


class VolumeError(ValueError):
    """A volume manifest failed schema validation or names a bad part."""


def load_volume(path: Path) -> dict:
    return _parse_volume(Path(path).read_bytes())


def _parse_volume(source: bytes) -> dict:
    volume = yaml.safe_load(source)
    schema = json.loads(VOLUME_SCHEMA_PATH.read_text())
    errors = sorted(validator_for(schema).iter_errors(volume),
                    key=lambda e: list(e.path))
    if errors:
        raise VolumeError("Volume manifest failed validation:\n" + "\n".join(
            f"  at {'/'.join(str(p) for p in e.absolute_path) or '(root)'}: {e.message}"
            for e in errors))
    return volume


def default_volume_out_dir(volume_path: Path, volume_id: str) -> Path:
    return Path(volume_path).resolve().parent / "build" / volume_id


def todo_fields(volume: dict) -> list[str]:
    """Metadata fields still marked TODO-METADATA (or the legacy marker), or
    missing, for the ISBN."""
    missing = [k for k in METADATA_FIELDS
               if any(mark in str(volume.get(k, "")) for mark in TODO_MARKS)]
    if "isbn" not in volume:
        missing.append("isbn")
    return missing


def _builder_credit(volume: dict, kdp: bool) -> tuple[str, bool, str | None, str | None] | None:
    """(text, icon, link, shown) for the engine credit line, or None when
    the manifest turns it off with `credit: false`. `shown` is the URL as
    printed after the text (None with `show_url: false`); every edition
    prints it. `link` makes the line a live link; the print (KDP)
    interior carries none."""
    credit = volume.get("credit", {})
    if credit is False:
        return None
    url = credit.get("url", DEFAULT_CREDIT_URL)
    shown = credit_url_display(url) if credit.get("show_url", True) else None
    return (credit.get("text", DEFAULT_CREDIT_TEXT), credit.get("icon", True),
            None if kdp else url, shown)


def _roman(n: int) -> str:
    out = ""
    for value, digits in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"),
                          (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"),
                          (5, "v"), (4, "iv"), (1, "i")):
        while n >= value:
            out += digits
            n -= value
    return out


def page_labels(pages: int, body_start: int) -> list[str]:
    """The printed page label of every physical page: roman before the
    body, arabic from 1 at `body_start`."""
    return [_roman(p) if p < body_start else str(p - body_start + 1)
            for p in range(1, pages + 1)]


def part_manifest(entry) -> str | None:
    """The unit manifest path a `parts:` entry names, in either schema form:
    a bare string or `{unit: ..., opener: ...}`. None for anything else."""
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict) and isinstance(entry.get("unit"), str):
        return entry["unit"]
    return None


class _Part:
    """One unit as the volume uses it."""

    def __init__(self, entry, volume_dir: Path):
        self.manifest = part_manifest(entry)
        self.opener = None if isinstance(entry, str) else entry.get("opener")
        self.path = (volume_dir / self.manifest).resolve()
        self.dir = self.path.parent
        self.unit: dict = {}
        self.assembled = None
        self.options = None         # resolved book + part editorial options
        self.markdown = ""          # what the part's page range is verified against
        self.marks: dict[int, str] = {}
        self.sources: list[tuple[dict, str]] = []
        self.assets: dict[Path, bytes] = {}
        self.components: list[tuple[dict, int | None]] = []  # body components, first lines
        self.case_urls: dict[int, str] = {}  # digital edition: caption line -> source URL

    @property
    def id(self) -> str:
        return self.unit["id"]


def _starts(texts: list[str], offset: int = 0) -> list[int]:
    """The markdown line on which each non-empty text starts once they are
    joined by `join_pieces` (None for an empty text, which is dropped)."""
    line, starts = offset, []
    for text in texts:
        if not text.strip():
            starts.append(None)
            continue
        starts.append(line)
        line += text.strip().count("\n") + 2
    return starts


_SOURCES_HEAD_RE = re.compile(r"^#\s+sources and reuse\s*$", re.I)
_HEADING_RE = re.compile(r"^(#{1,5}) ")


def _demote(text: str) -> str:
    """A component's own `# Sources and reuse` title is dropped (the
    section and its part subsection replace it), as is a `\\newpage`
    before it (a single-part build's page break, which prints nothing);
    every other heading moves one level down, under the part's `##`
    subsection."""
    lines = text.strip().split("\n")
    while lines and (lines[0].strip() == "\\newpage" or not lines[0].strip()):
        lines = lines[1:]
    if lines and _SOURCES_HEAD_RE.match(lines[0].strip()):
        lines = lines[1:]
        while lines and not lines[0].strip():
            lines = lines[1:]
    return "\n".join(_HEADING_RE.sub(lambda m: "#" + m.group(1) + " ", line) for line in lines)


def _figure_credits(parts: list[_Part]) -> list[str]:
    """One markdown line per placed figure with a credit, in book order:
    "caption: credit", or the credit alone for an uncaptioned figure."""
    out = []
    for part in parts:
        for line in part.markdown.splitlines():
            image = IMAGE_RE.match(line.strip())
            if not image:
                continue
            credit = parse_image_attrs(image.group("attrs")).get("credit")
            if credit:
                caption = figure_caption(image) if image.group("title") is not None else ""
                out.append(f"{caption}: {credit}" if caption else credit)
    return out


def _plain(markdown: str) -> str:
    """Markdown as the page prints it, normalised for comparison."""
    return _normalise(" ".join(_sentences(markdown, renderer="typst")).replace("\x00", " "))


def _front_matter(volume: dict, license_md: str, license_dir: Path, credits: list[str],
                  root: Path, colophon: tuple[str, Path] | None = None,
                  kdp: bool = False) -> tuple[str, list[str]]:
    """Typst for the front matter, and the texts it must print, in order."""
    lines = license_md.strip().split("\n")
    license_head = lines[0][2:].strip() if lines and lines[0].startswith("# ") else None
    license_body = "\n".join(lines[1:] if license_head else lines).strip()
    edition, isbn = volume["edition"], volume.get("isbn", TODO_MARK)
    copyright_parts = []
    expected = [volume["title"], volume["title"], volume["volume_label"], edition,
                volume["author"], volume["author_title"], volume["institution"]]
    if license_head:
        copyright_parts.append(f"#copyright-head[{markdown_to_typst(license_head, license_dir).strip()}]")
        expected.append(license_head)
    copyright_parts.append(markdown_to_typst(license_body, license_dir, root=root))
    expected.append(license_body)
    copyright_parts.append(f"#copyright-head[Edition]\n#text({tstr(edition)})")
    copyright_parts.append(f"#copyright-head[ISBN]\n#text({tstr(isbn)})")
    expected += ["Edition", edition, "ISBN", isbn]
    if volume.get("imprint"):
        # its own line under the ISBN, as a copyright page sets the imprint
        copyright_parts.append(f"#text({tstr(volume['imprint'])})")
        expected.append(volume["imprint"])
    builder = _builder_credit(volume, kdp)
    if credits:
        credit_md = "\n".join(f"- {c}" for c in credits)
        copyright_parts.append("#copyright-head[Figure credits]")
        copyright_parts.append("#[#set text(size: 8pt)\n"
                               + markdown_to_typst(credit_md, license_dir, root=root) + "]")
        expected += ["Figure credits", *credits]
    if builder is not None:
        text, icon, url, shown = builder
        copyright_parts.append(
            f"#builder-credit({tstr(text)}, icon: {'true' if icon else 'false'}, "
            f"url: {tstr(url) if url else 'none'}, shown: {tstr(shown) if shown else 'none'})")
        expected.append(f"{text} \u00b7 {shown}" if shown else text)
    colophon_src = ""
    if colophon:
        c_md, c_dir = colophon
        c_lines = c_md.strip().split("\n")
        c_head = c_lines[0][2:].strip() if c_lines and c_lines[0].startswith("# ") else None
        c_body = "\n".join(c_lines[1:] if c_head else c_lines).strip()
        head_src = markdown_to_typst(c_head, c_dir).strip() if c_head else ""
        mark_src = ""
        if builder is not None and volume.get("credit", {}).get("colophon_mark", True):
            _text, _icon, url, shown = builder
            mark_src = (f", mark: (url: {tstr(url) if url else 'none'}, "
                        f"shown: {tstr(shown) if shown else 'none'})")
        colophon_src = (f"#colophon-page([{head_src}]{mark_src})[\n"
                        + markdown_to_typst(c_body, c_dir, root=root) + "\n]\n")
        expected += [*([c_head] if c_head else []), c_body]
        if mark_src:
            _text, _icon, _url, shown = builder
            expected.append("Created by the Penn Carey Law AI Project Casebook Builder"
                            + (f" \u00b7 {shown}" if shown else ""))
    expected.append(volume["title"])  # the second half-title
    source = (
        "#front-start()\n"
        f"#half-title({tstr(volume['title'])})\n"
        f"#title-page(title: {tstr(volume['title'])}, volume-label: {tstr(volume['volume_label'])}, "
        f"edition: {tstr(edition)}, author: {tstr(volume['author'])}, "
        f"author-title: {tstr(volume['author_title'])}, institution: {tstr(volume['institution'])})\n"
        "#copyright-page[\n" + "\n\n".join(copyright_parts) + "\n]\n"
        + colophon_src +
        '#summary-of-contents()\n#contents-section()\n'
        f"#half-title({tstr(volume['title'])})\n"
    )
    return source, expected


def _check_front(pdf: Path, body_start: int, expected: list[str]) -> list[Finding]:
    """The front matter prints every expected text, in order. Its pages
    carry no running heads, so the whole page text is content."""
    import pymupdf
    with pymupdf.open(pdf) as doc:
        text = " ".join(doc[p].get_text() for p in range(body_start - 1))
    # the front matter is set without hyphenation: compare as printed
    page = _normalise(text)
    findings, cursor = [], 0
    for item in expected:
        want = _plain(item) if any(ch in item for ch in "*[`#") else _normalise(item)
        found = page.find(want, cursor)
        if found < 0:
            findings.append(Finding("front-matter", "error",
                                    f"front matter does not print {item[:100]!r} where expected"))
        else:
            cursor = found + len(want)
    return findings


def _extract(pdf: Path, first: int, last: int, dest: Path) -> Path:
    import pymupdf
    with pymupdf.open(pdf) as src, pymupdf.open() as out:
        out.insert_pdf(src, from_page=first - 1, to_page=last - 1, links=True, annots=True)
        out.save(dest)
    return dest


def build_page_map(raw: dict, pages: int, parts: list[_Part], ids: dict[str, dict],
                   volume_id: str, pdf_name: str,
                   apparatus=None) -> tuple[dict, list[Finding]]:
    """Turn the labels `typst eval` read back into the page map."""
    findings: list[Finding] = []
    body_start = raw["body"][0] if raw.get("body") else 1
    labels = page_labels(pages, body_start)
    blanks = sorted(raw.get("blanks", []))
    top = raw.get("top")
    comps = []
    for entry in raw["comps"]:
        info = ids[entry["id"]]
        page = entry["page"]
        if page >= body_start and str(entry["folio"]) != labels[page - 1]:
            findings.append(Finding("page-map", "error",
                                    f"component {info['path']!r}: Typst folio {entry['folio']} "
                                    f"differs from page label {labels[page - 1]!r}"))
        comps.append({**info, "page": page, "folio": labels[page - 1],
                      "y": round(entry["y"], 2) if "y" in entry else None,
                      "_top": top is not None and entry.get("y", top + 99) <= top + 1})
    titles = {}
    for part in parts:
        m = PART_HEADING_RE.match(part.unit["title"].strip())
        titles[m.group("number") if m else None] = m.group("title").strip() if m else part.unit["title"]
    openers = []
    for o in raw["openers"]:
        page = o["page"]
        entry = {"kind": o["kind"], "label": o["label"], "page": page, "folio": labels[page - 1]}
        if o["kind"] == "part":
            entry["title"] = titles.get(o["label"])
        elif o["kind"] == "back":
            entry["title"] = BACK_TITLES.get(o["label"], o["label"])
        openers.append(entry)
    body_comps = [c for c in comps if c["placement"] == "body"]
    back = [o for o in openers if o["kind"] == "back"]
    sources_first = back[0]["page"] if back else pages + 1

    def back_range(k: int) -> dict:
        """The k-th back-matter section: its opener to the page before the
        next section's opener (a blank verso left out), or the last page."""
        first = back[k]["page"]
        last = back[k + 1]["page"] - 1 if k + 1 < len(back) else pages
        while last in blanks and last > first:
            last -= 1
        return {"first_page": first, "last_page": last,
                "first_folio": labels[first - 1], "last_folio": labels[last - 1]}
    part_ranges = []
    for k, part in enumerate(parts):
        mine = [c for c in body_comps if c["unit"] == part.id]
        if not mine:
            continue
        first = mine[0]["page"]
        later = [c["page"] for c in body_comps[body_comps.index(mine[-1]) + 1:]]
        last = (later[0] if later else sources_first) - 1
        while last in blanks and last > first:
            last -= 1
        part_ranges.append({"unit": part.id, "manifest": part.manifest,
                            "title": part.unit["title"], "first_page": first, "last_page": last,
                            "first_folio": labels[first - 1], "last_folio": labels[last - 1]})
    # a component reaches at most to the next component's first page, and
    # never past the end of its own part (or of the back matter)
    part_last = {r["unit"]: r["last_page"] for r in part_ranges}
    sections = {o["label"]: back_range(k) for k, o in enumerate(back)}
    sources = sections.get(None) or sections.get("sources")
    for i, comp in enumerate(comps):
        if i + 1 < len(comps):
            after = comps[i + 1]
            # a successor that opens its page leaves this one on the page before
            nxt = after["page"] - 1 if after["_top"] else after["page"]
            while nxt in blanks and nxt > comp["page"]:
                nxt -= 1
        else:
            nxt = pages
        if comp["placement"] == "body":
            bound = part_last.get(comp["unit"], pages)
        else:
            bound = sources["last_page"] if sources else pages
        comp["last_page"] = max(comp["page"], min(nxt, bound))
    for comp in comps:
        del comp["_top"]
    hooks = {h["name"]: h["page"] for h in raw.get("hooks", [])}
    page_map = {
        "volume": volume_id, "pdf": pdf_name, "pages": pages, "body_start": body_start,
        "page_labels": labels, "blank_pages": blanks, "openers": openers,
        "parts": part_ranges, "sources": sources, "hooks": hooks, "components": comps,
        "statutes": sections.get("statutes"),
        "locate": "casebook locate <page-map.json> <component path> \"<exact snippet>\"",
    }
    if apparatus is not None:
        from casebook.apparatus import unplaced
        locations = {}
        for loc in raw.get("locs", []):
            locations.setdefault(loc["id"], loc["page"])
        missing = unplaced(apparatus, locations)
        for key, label in (("table_of_cases", "table-of-cases"), ("index", "index")):
            rng = sections.get(label)
            page_map[key] = ({**rng, "unplaced": missing[key]} if rng
                             else {"unplaced": missing[key]})
        page_map["locations"] = locations
    return page_map, findings


def _page_texts(pdf: Path, first: int, last: int, trim: str | None = None) -> list[str]:
    """Each page's printed content (head and foot bands left out), as
    verify_pdf reads it. `trim`: the volume's layout option (the page map
    records it); default 7 x 10."""
    import pymupdf
    from casebook.verify import _PRESENTATION, _typst_page_streams
    texts = []
    token = _PRESENTATION.set(dataclasses.replace(resolve(), trim=trim) if trim else None)
    try:
        with pymupdf.open(pdf) as doc:
            for p in range(first, last + 1):
                streams = _typst_page_streams(doc[p - 1], p)
                lines = streams["body"] + streams["figures"] + [t for _c, t, _y in streams["tables"]] \
                    + streams["footnotes"]
                texts.append("\n".join(lines))
    finally:
        _PRESENTATION.reset(token)
    return texts


def locate(page_map_path: Path, component: str, snippet: str, *, unit: str | None = None,
           pdf: Path | None = None) -> dict:
    """The physical page and folio where `snippet` starts within
    `component` (its manifest path; pass `unit` when the same path appears
    in more than one part). Searches only the component's page range."""
    page_map_path = Path(page_map_path)
    page_map = json.loads(page_map_path.read_text())
    candidates = [c for c in page_map["components"]
                  if c["path"] == component and (unit is None or c["unit"] == unit)]
    if not candidates:
        raise LookupError(f"component {component!r} is not in the page map")
    pdf = Path(pdf) if pdf else page_map_path.parent / page_map["pdf"]
    want = _normalise(snippet)
    for comp in candidates:
        first, last = comp["page"], comp["last_page"]
        texts = _page_texts(pdf, first, last, page_map.get("trim"))
        vocabulary = _vocabulary("\n".join(texts) + "\n" + snippet)
        want = _normalise(snippet, vocabulary)
        whole = _normalise("\n".join(texts), vocabulary)
        at = whole.find(want)
        if at < 0:
            continue
        # the page holding the snippet's start: the first page whose
        # cumulative text reaches past it
        for k in range(len(texts)):
            if len(_normalise("\n".join(texts[:k + 1]), vocabulary)) > at:
                page = first + k
                return {"component": component, "unit": comp["unit"], "page": page,
                        "folio": page_map["page_labels"][page - 1],
                        "occurrences": whole.count(want)}
    raise LookupError(f"snippet {snippet[:60]!r} not found in component {component!r}")


def _print_equivalence(digital_pdf: Path, run_dir: Path, record: dict, print_source: str,
                       compile_print, case_urls: set[str]) -> list[Finding]:
    """The digital edition's integrity check (casebook/digital.py).

    Strips a copy of the digital PDF exactly as the KDP edition is
    stripped, compiles the print interior from the same inputs
    (`print_source`, via `compile_print(source, dest)`) and strips it,
    then compares the text of every page: digital against its stripped
    copy, and stripped copy against the print interior. Also takes the
    link inventory and checks that every case source URL is linked.
    Records everything under `print_equivalence` and `links`."""
    import shutil

    from casebook.digital import compare_page_texts, link_inventory, page_texts
    from casebook.typst.render import strip_for_kdp

    findings: list[Finding] = []
    stripped = run_dir / ".digital-stripped.pdf"
    printed = run_dir / ".print-equivalent.pdf"
    try:
        shutil.copyfile(digital_pdf, stripped)
        strip_for_kdp(stripped)
        compile_print(print_source, printed)
        strip_for_kdp(printed)
        digital_text = page_texts(digital_pdf)
        stripped_text = page_texts(stripped)
        print_text = page_texts(printed)
        self_check = compare_page_texts(digital_text, stripped_text)
        print_check = compare_page_texts(stripped_text, print_text)
        record["print_equivalence"] = {
            "digital_pages": len(digital_text), "print_pages": len(print_text),
            "digital_vs_stripped": self_check, "stripped_vs_print": print_check,
            "print_sha256": _file_hash(printed), "stripped_sha256": _file_hash(stripped),
            "identical": self_check["identical"] and print_check["identical"],
        }
    finally:
        stripped.unlink(missing_ok=True)
        printed.unlink(missing_ok=True)
        printed.with_suffix(".typ").unlink(missing_ok=True)
    for name, check in (("its stripped copy", self_check), ("the print interior", print_check)):
        if not check["same_page_count"]:
            findings.append(Finding("print-equivalence", "error",
                                    f"digital edition has {check['pages']} pages, "
                                    f"{name} {check['other_pages']}"))
        if check["differing_pages"]:
            pages = ", ".join(str(p) for p in check["differing_pages"][:20])
            findings.append(Finding("print-equivalence", "error",
                                    f"digital edition text differs from {name} on "
                                    f"{len(check['differing_pages'])} page(s): {pages}"))
    inventory = link_inventory(digital_pdf)
    uris = set(inventory.pop("_uris"))
    missing = sorted(case_urls - uris)
    inventory["case_source_links"] = len(case_urls) - len(missing)
    record["links"] = inventory
    if missing:
        findings.append(Finding("case-link", "error",
                                f"{len(missing)} case source URL(s) are not linked in the "
                                f"digital PDF: {', '.join(missing[:5])}"))
    return findings


def build_volume(volume_path: Path, out_dir: Path | None = None, kdp: bool | None = None,
                 timing_log: Path | None = None, run_id: str | None = None,
                 allow_unresolved: bool = False,
                 preset: str | None = None,
                 digital: bool = False,
                 case_links: Path | None = None) -> tuple[int, list[Finding], Path | None]:
    """Build the volume end to end; returns (exit_code, findings, pdf_path).

    `kdp=True` builds the print interior (no draft line; links, metadata and
    bookmarks stripped after verification, then the stripped file verified
    again) and runs `kdp_preflight` on it. Preflight findings are reported
    as warnings and written to `preflight.json`; they do not fail the build,
    so a draft with TODO-METADATA metadata still builds, but the preflight
    itself fails (`casebook preflight` exits 1). `kdp=False` builds the
    student edition, with the draft line and live footnote links. `kdp`
    defaults to True.

    `digital=True` (not with `kdp`) builds the digital edition
    (casebook/digital.py): the print layout and text with live links, a
    PDF outline and document metadata. It also compiles the print interior
    from the same inputs and fails unless, stripped as the KDP edition is,
    both files have the same pages with the same text (`run.json`
    `print_equivalence`). No preflight: the file is not for KDP.

    `case_links` (digital only) is a case-links ledger to use in place of
    the manifest's `apparatus.case_links` (the CLI's `--case-links`).

    `allow_unresolved` (temporary) turns apparatus anchors that are missing
    or repeated in their part into warnings, so the book still builds; the
    items they belong to are left without those pages.

    Editorial options: the volume's `editorial:` block (book level) over its
    preset, each part's block over that, each case spec's over that. The
    volume's own resolution sets the page (trim, Notes banner, case
    heading); a part whose block changes those is reported and ignored.
    `preset` replaces the preset for this run (the CLI's `--preset`).
    """
    from casebook.typst.render import BOOK_TEMPLATE, compile_private, strip_for_kdp

    if digital and kdp:
        raise ValueError("build_volume: digital and kdp are different editions; pass one")
    kdp = (not digital) if kdp is None else bool(kdp)
    edition = "digital" if digital else "kdp" if kdp else "draft"
    volume_path = Path(volume_path).resolve()
    volume_dir = volume_path.parent
    run_id = run_id or uuid.uuid4().hex
    source = volume_path.read_bytes()
    volume = _parse_volume(source)
    vid = volume["id"]
    options = resolve(volume.get("editorial"), preset_override=preset)
    out_dir = Path(out_dir) if out_dir is not None else default_volume_out_dir(volume_path, vid)
    out_dir.mkdir(parents=True, exist_ok=True)
    timing_log = Path(timing_log) if timing_log is not None else out_dir / "timings.jsonl"

    def stage(name):
        return _stage(name, vid, log_path=timing_log, run_id=run_id, renderer="typst")

    run_dir = out_dir / "runs" / vid / uuid.uuid4().hex
    (run_dir / "parts").mkdir(parents=True)
    record = {
        "volume": vid, "title": volume["title"], "version": volume["version"],
        "run_id": run_id, "status": "started", "kdp": kdp, "digital": digital,
        "edition": edition,
        "editorial": dataclasses.asdict(options),
        "started": datetime.now(timezone.utc).isoformat(),
        "engine": _engine_identity("typst"),
        "inputs": [{"path": volume_path.name, "kind": "volume-manifest", "sha256": _sha256(source)}],
    }
    _atomic_json(run_dir / "run.json", record)
    findings: list[Finding] = []
    pdf_name = f"{vid}.pdf"
    out_pdf = run_dir / pdf_name
    artifacts = [(pdf_name, pdf_name, True), (f"{vid}.audit.json", f"{vid}.audit.json", True),
                 (f"{vid}.typ", f"{vid}.typ", False), ("page-map.json", f"{vid}.page-map.json", True),
                 ("preflight.json", f"{vid}.preflight.json", False)]

    def finish(status: str) -> None:
        record["status"] = status
        record["finished"] = datetime.now(timezone.utc).isoformat()
        record["findings"] = [f._asdict() for f in findings]
        record["artifacts"] = {
            str(p.relative_to(run_dir)): {"sha256": _file_hash(p), "bytes": p.stat().st_size}
            for p in sorted(run_dir.rglob("*")) if p.is_file() and p.name != "run.json"}
        _complete_run(run_dir, out_dir, vid, record, artifacts)

    def read_source(rel: str, kind: str) -> bytes:
        data = (volume_dir / rel).read_bytes()
        record["inputs"].append({"path": rel, "kind": kind, "sha256": _sha256(data)})
        return data

    for name in todo_fields(volume):
        findings.append(Finding("todo-metadata", "warning",
                                f"volume metadata {name!r} is still a TODO placeholder; "
                                "KDP preflight fails until it is supplied"))

    parts = [_Part(entry, volume_dir) for entry in volume["parts"]]
    suffix = volume["sources_component_suffix"]
    ids: dict[str, dict] = {}

    def new_id(part: _Part, component: dict, placement: str) -> str:
        cid = f"c{len(ids) + 1:04d}"
        ids[cid] = {"id": cid, "unit": part.id, "path": component["path"],
                    "kind": component["kind"], "placement": placement}
        return cid

    try:
        with stage("assemble"):
            audits = []
            for part in parts:
                rel_manifest = os.path.relpath(part.path, volume_dir)
                part.unit = _parse_unit(read_source(rel_manifest, "manifest"))

                def part_read(name, kind, _dir=part.dir):
                    return read_source(os.path.relpath(_dir / name, volume_dir), kind)

                part.options = resolve(volume.get("editorial"), part.unit.get("editorial"),
                                       preset_override=preset)
                for field in _PAGE_OPTIONS:
                    if getattr(part.options, field) != getattr(options, field):
                        findings.append(Finding("editorial-scope", "warning",
                            f"{part.manifest}: editorial {field} is set for the whole volume; "
                            f"the part's {getattr(part.options, field)!r} is ignored"))
                part.assembled = assemble_components(part.unit, part.dir, part_read, findings,
                                                     part.options)
                body = [(c, t) for c, t in part.assembled.pieces if not c["path"].endswith(suffix)]
                part.sources = [(c, t) for c, t in part.assembled.pieces if c["path"].endswith(suffix)]
                prefix = ""
                if part.opener == "from-title":
                    if not PART_HEADING_RE.match(part.unit["title"].strip()):
                        findings.append(Finding("part-opener", "error",
                            f"{part.manifest}: opener from-title needs a title like "
                            f"'Part N — Title', not {part.unit['title']!r}"))
                    prefix = f"# {part.unit['title'].strip()}\n\n"
                texts = [t for _c, t in body]
                starts = _starts(texts, offset=2 if prefix else 0)
                part.markdown = prefix + join_pieces(texts)
                part.components = [(component, start) for (component, _t), start
                                   in zip(body, starts)]
                for (component, _t), start in zip(body, starts):
                    if start is not None:
                        line = 0 if prefix and start == 2 else start
                        part.marks[line] = new_id(part, component, "body")
                first = part.markdown.lstrip().split("\n", 1)[0]
                if not (first.startswith("# ") and PART_HEADING_RE.match(first[2:].strip())):
                    findings.append(Finding("part-opener", "warning",
                        f"{part.manifest}: the part's text does not open with a "
                        f"'# Part N — Title' heading, so it gets no part opener "
                        f"(declare opener: from-title in the volume manifest)"))
                (run_dir / "parts" / f"{part.id}.md").write_text(part.markdown, encoding="utf-8")
                unit_candidate = part.assembled.markdown
                audits.append({"unit": part.id, "manifest": part.manifest,
                               "unit_candidate_sha256": _sha256(unit_candidate.encode("utf-8")),
                               "volume_part_sha256": _sha256(part.markdown.encode("utf-8")),
                               "generated_opener": prefix.strip() or None,
                               "gathered_sources": [c["path"] for c, _t in part.sources],
                               "cases": part.assembled.audits})

            # Sources and Reuse: one ## subsection per part, in part order
            sources_lines: list[str] = []
            sources_marks: dict[int, str] = {}
            for part in parts:
                if not part.sources:
                    continue
                if sources_lines:
                    sources_lines.append("")
                sources_lines += [f"## {part.unit['title'].strip()}", ""]
                for k, (component, text) in enumerate(part.sources):
                    at = len(sources_lines) - 2 if k == 0 else len(sources_lines)
                    sources_marks[at] = new_id(part, component, "back-matter")
                    # one list item per line: the marks are line numbers
                    sources_lines += _demote(text).split("\n") + [""]
            sources_body = "\n".join(sources_lines).strip()
            sources_md = f"# {SOURCES_TITLE}\n\n{sources_body}" if sources_body else ""
            (run_dir / "sources.md").write_text(sources_md, encoding="utf-8")
            volume_md = "\n\n".join([*(p.markdown for p in parts), sources_md]).strip() + "\n"
            (run_dir / f"{vid}.md").write_text(volume_md, encoding="utf-8")
            record["volume_markdown_sha256"] = _sha256(volume_md.encode("utf-8"))
            license_md = read_source(volume["license"], "license").decode("utf-8")
            colophon_md = (read_source(volume["colophon"], "colophon").decode("utf-8")
                           if volume.get("colophon") else None)
            statutes_md, statutes_title, statutes_body = "", STATUTES_TITLE, ""
            if volume.get("statutes"):
                statutes_md = read_source(volume["statutes"], "statutes").decode("utf-8").strip() + "\n"
                s_lines = statutes_md.split("\n")
                if s_lines[0].startswith("# "):
                    statutes_title, s_lines = s_lines[0][2:].strip(), s_lines[1:]
                statutes_body = "\n".join(s_lines).strip()
            apparatus = None
            if volume.get("apparatus"):
                from casebook.apparatus import ApparatusError, load_ledgers, plan_locations
                spec = volume["apparatus"]
                try:
                    toc_ledger, index_ledger = load_ledgers(
                        read_source(spec["table_of_cases"], "apparatus-table-of-cases")
                        if spec.get("table_of_cases") else None,
                        read_source(spec["index"], "apparatus-index")
                        if spec.get("index") else None)
                    apparatus = plan_locations(toc_ledger, index_ledger)
                except (ApparatusError, KeyError, json.JSONDecodeError) as exc:
                    findings.append(Finding("apparatus-ledger", "error",
                                            f"apparatus ledger: {exc}"))
            if digital:
                from casebook.digital import CaseLinksError, case_urls, load_case_links, meta_path_for

                ledger = None
                try:
                    if case_links is not None:
                        data = Path(case_links).read_bytes()
                        record["inputs"].append({"path": str(Path(case_links).resolve()),
                                                 "kind": "case-links", "sha256": _sha256(data)})
                        ledger = load_case_links(data)
                    elif volume.get("apparatus", {}).get("case_links"):
                        ledger = load_case_links(read_source(volume["apparatus"]["case_links"],
                                                             "case-links"))
                except (CaseLinksError, OSError) as exc:
                    findings.append(Finding("case-links-ledger", "error", str(exc)))
                record["case_links_ledger"] = len(ledger) if ledger is not None else None
                for part in parts:
                    case_ids = {a["component"]: a["case_id"] for a in part.assembled.audits
                                if a.get("case_id")}
                    def read_meta(component, _dir=part.dir):
                        meta = (_dir / meta_path_for(component["raw"])).resolve()
                        try:
                            data = read_source(os.path.relpath(meta, volume_dir), "raw-meta")
                            return json.loads(data)
                        except (OSError, json.JSONDecodeError):
                            return None
                    part.case_urls, problems = case_urls(
                        part.markdown, part.components,
                        [start for _c, start in part.components], read_meta, ledger, case_ids)
                    findings.extend(Finding("case-link", "warning", f"{part.manifest}: {problem}")
                                    for problem in problems)
            _atomic_json(run_dir / f"{vid}.audit.json",
                         {"volume": vid, "run_id": run_id, "parts": audits,
                          "sources_sha256": _sha256(sources_md.encode("utf-8"))})

        with stage("verify"):
            from casebook.build import _asset_snapshot
            for part in parts:
                findings.extend(verify_components(part.unit, part.assembled, part.dir))
            if not any(f.severity == "error" for f in findings):
                for part in parts:
                    part.assets = _asset_snapshot(part.markdown, part.dir)
                    for path, data in part.assets.items():
                        record["inputs"].append({"path": os.path.relpath(path, volume_dir),
                                                 "kind": "figure", "sha256": _sha256(data)})
        if any(f.severity == "error" for f in findings):
            finish("failed")
            return 1, findings, None

        with stage("render"):
            assets = {k: v for part in parts for k, v in part.assets.items()}
            license_dir = (volume_dir / volume["license"]).resolve().parent
            extra_dirs = [str((volume_dir / volume[k]).resolve().parent)
                          for k in ("colophon", "statutes") if volume.get(k)]
            root = Path(os.path.commonpath([str(volume_dir), str(license_dir), *extra_dirs,
                                            *(str(p.dir) for p in parts),
                                            *(str(f.parent) for f in assets)]))
            credits = _figure_credits(parts)
            colophon = None
            if volume.get("colophon"):
                colophon = (colophon_md, (volume_dir / volume["colophon"]).resolve().parent)
            front, front_expected = _front_matter(volume, license_md, license_dir, credits, root,
                                                  colophon, kdp=kdp)
            # the digital edition prints the print interior's pages; its
            # front matter differs only in the credit line's live link
            front_print = (_front_matter(volume, license_md, license_dir, credits, root,
                                         colophon, kdp=True)[0] if digital else None)
            draft = ("none" if kdp or digital else
                     tstr(f"Draft \u00b7 {volume['title']}, {volume['volume_label']} \u00b7 {volume['version']}"))
            if apparatus is not None:
                from casebook.apparatus import index_typst, insert_locations, table_of_cases_typst
                anchor_findings = insert_locations(apparatus, {p.id: p.markdown for p in parts})
                if allow_unresolved:
                    anchor_findings = [Finding(f.check, "warning", f.message)
                                       for f in anchor_findings]
                findings.extend(anchor_findings)
                record["apparatus"] = {"locations": len(apparatus.locs),
                                       "unresolved": len(apparatus.unresolved)}
            def render_body(links: bool, check: bool) -> list[str]:
                out = []
                for part in parts:
                    urls = part.case_urls if links else None
                    typ = markdown_to_typst(part.markdown, part.dir, root=root, marks=part.marks,
                                            omission_mark=part.options.omission_mark,
                                            court_line=options.case_heading_court_line,
                                            case_urls=urls)
                    if apparatus is not None and apparatus.part_locs.get(part.id):
                        marked = markdown_to_typst(apparatus.rendered[part.id], part.dir,
                                                   root=root, marks=part.marks,
                                                   locs=apparatus.part_locs[part.id],
                                                   omission_mark=part.options.omission_mark,
                                                   court_line=options.case_heading_court_line,
                                                   case_urls=urls)
                        # the markers print nothing and change nothing else
                        if check and LOC_CALL_RE.sub("", marked) != typ:
                            findings.append(Finding("apparatus-anchor", "error",
                                f"{part.manifest}: location markers changed the part's markup"))
                        typ = marked
                    out.append(typ)
                return out
            body = render_body(links=digital, check=True)
            back = ""
            if sources_md:
                back = (f"#back-opener({tstr(SOURCES_TITLE)})\n\n"
                        + markdown_to_typst(sources_body, volume_dir, root=root, marks=sources_marks))
            if statutes_body:
                statutes_dir = (volume_dir / volume["statutes"]).resolve().parent
                back += (f'\n\n#back-opener({tstr(statutes_title)}, label: "statutes")\n'
                         '#statute-style.update("appendix")\n\n'
                         + markdown_to_typst(statutes_body, statutes_dir, root=root)
                         + '\n#statute-style.update("callout")\n')
            else:
                back += '\n\n#hook("statutes")\n'
            if apparatus is not None and apparatus.toc_items:
                back += table_of_cases_typst(apparatus)
            else:
                back += '#hook("table-of-cases")\n'
            if apparatus is not None and apparatus.index_items:
                back += index_typst(apparatus)
            else:
                back += '#hook("index")\n'
            if any(f.severity == "error" for f in findings):
                finish("failed")
                return 1, findings, None
            def volume_source(front_src: str, body_src: list[str]) -> str:
                return (
                    f'#import "{BOOK_TEMPLATE.name}": *\n'
                    f"#show: book.with(part-title: none, draft: {draft}, folio-numbering: \"i\")\n\n"
                    + front_src + "\n#body-start()\n\n" + "\n\n".join(body_src) + "\n\n" + back
                    + "#page-map-export()\n")
            source_text = volume_source(front, body)
            inputs = options.typst_inputs()
            if digital:
                inputs = {**inputs, "cb-links": "true", "cb-doc-title": volume["title"],
                          "cb-doc-author": volume["author"],
                          "cb-doc-subject": volume["volume_label"]}
            warnings, raw_map = compile_private(source_text, out_pdf, root, list(assets),
                                                assets, query=PAGE_MAP_QUERY, inputs=inputs)
            findings.extend(Finding("typst-warning", "warning", w) for w in warnings)

        import pymupdf
        with pymupdf.open(out_pdf) as doc:
            pages = len(doc)
        page_map, map_findings = build_page_map(raw_map, pages, parts, ids, vid, pdf_name,
                                                apparatus)
        findings.extend(map_findings)
        page_map["trim"] = options.trim
        _atomic_json(run_dir / "page-map.json", page_map)
        record["pages"] = pages
        record["body_start"] = page_map["body_start"]

        if digital:
            from casebook.digital import apply_outline, outline_entries
            with stage("outline"):
                rows = outline_entries(page_map, raw_map.get("toc", []),
                                       bool(volume.get("colophon")))
                if not rows:
                    findings.append(Finding("digital-outline", "error",
                                            "the digital edition has no outline entries"))
                else:
                    apply_outline(out_pdf, rows, {"title": volume["title"],
                                                  "author": volume["author"],
                                                  "subject": volume["volume_label"]})
                record["outline_entries"] = len(rows)
                icons = raw_map.get("icons", [])
                over = [i for i in icons if i["right"] > i["text-right"] + 0.01]
                record["caption_icons"] = {
                    "count": len(icons),
                    "overflow": [{"page": i["page"], "name": i["name"],
                                  "past_text_area_pt": round(i["right"] - i["text-right"], 2)}
                                 for i in over]}
                findings.extend(Finding("caption-icon", "warning",
                                        f"page {i['page']}: the link icon after {i['name']!r} "
                                        f"reaches {i['right'] - i['text-right']:.1f} pt past the "
                                        "text area (into the outer margin)") for i in over)

        by_id = {part.id: part for part in parts}
        ranges = [(r["unit"], r["first_page"], r["last_page"], by_id[r["unit"]].markdown,
                   by_id[r["unit"]].dir, by_id[r["unit"]].assets) for r in page_map["parts"]]
        if len(ranges) != len(parts):
            findings.append(Finding("page-map", "error",
                                    "a part has no component marks in the compiled volume"))
        if page_map["sources"]:
            ranges.append(("sources", page_map["sources"]["first_page"],
                           page_map["sources"]["last_page"], sources_md, volume_dir, {}))
        if page_map.get("statutes"):
            ranges.append(("statutes", page_map["statutes"]["first_page"],
                           page_map["statutes"]["last_page"], statutes_md,
                           (volume_dir / volume["statutes"]).resolve().parent, {}))

        def verify_ranges(linked: bool) -> list[dict]:
            results = []
            for name, first, last, markdown, base, part_assets in ranges:
                sub = _extract(out_pdf, first, last, run_dir / f".range-{name}.pdf")
                try:
                    found = verify_pdf(sub, markdown, renderer="typst", base_dir=base,
                                       asset_bytes=part_assets, require_footnote_links=linked,
                                       statute_callout=name != "statutes", options=options)
                finally:
                    sub.unlink(missing_ok=True)
                findings.extend(Finding(f.check, f.severity, f"[{name}, pages {first}-{last}] {f.message}")
                                for f in found)
                results.append({"part": name, "first_page": first, "last_page": last,
                                "findings": len(found)})
            findings.extend(_check_front(out_pdf, page_map["body_start"], front_expected))
            return results

        with stage("verify_pdf"):
            record["verify_ranges"] = verify_ranges(linked=True)
            if kdp and not any(f.severity == "error" for f in findings):
                strip_for_kdp(out_pdf)
                record["verify_ranges_stripped"] = verify_ranges(linked=False)

        if digital and not any(f.severity == "error" for f in findings):
            with stage("print_equivalence"):
                findings.extend(_print_equivalence(
                    out_pdf, run_dir, record, volume_source(front_print,
                                                            render_body(links=False, check=False)),
                    lambda src, dest: compile_private(src, dest, root, list(assets), assets,
                                                      inputs=options.typst_inputs()),
                    {url for part in parts for url in part.case_urls.values()}))

        if kdp:
            from casebook.preflight import kdp_preflight
            with stage("preflight"):
                pre = kdp_preflight(out_pdf, page_map, trim=options.trim)
            _atomic_json(run_dir / "preflight.json",
                         {"pdf": pdf_name, "passed": not any(f.severity == "error" for f in pre),
                          "findings": [f._asdict() for f in pre]})
            record["preflight_passed"] = not any(f.severity == "error" for f in pre)
            findings.extend(Finding(f.check, "warning", f"preflight: {f.message}") for f in pre)

        findings.extend(_changed_inputs(record["inputs"], volume_dir))
        if _engine_identity("typst") != record["engine"]:
            findings.append(Finding("engine-changed", "error",
                                    "engine or renderer changed during the build; rebuild from a stable revision"))
        if any(f.severity == "error" for f in findings):
            finish("failed")
            return 1, findings, None
        finish("verified")
        return 0, findings, out_pdf
    except Exception as exc:
        record["exception"] = f"{type(exc).__name__}: {exc}"
        finish("failed")
        raise
