"""The AI-ready text edition (`casebook export-ai`).

Exports a built volume (or several) as Markdown that AI tools can read:

- `<volume>-full.md`: the whole volume in one file, after a short header
  and the volume's reuse notice;
- `<volume>/part-NN-<title>/NN-<name>.md`: one file per component (a case,
  a statute, a piece of commentary), each with a YAML header naming its
  part, section, title, kind, citation, source URL and printed pages;
- `chunks.jsonl`: every component split into passages (at `##`/`###`
  headings, then at paragraph breaks near a word limit) with page ranges;
- `llms.txt`: a linked table of contents with page ranges;
- `LICENSE-<volume>.md`: each volume's reuse notice; and `README.md`.

Page markers (`{{p. 77}}`) show where each printed page begins, using the
printed folios. A page that begins a paragraph gets its marker on a line
of its own before it; one that begins mid-line gets an inline marker.

Word-exactness is checked, not assumed. The export reads a verified run
(normally the digital edition's), re-assembles every part with
`assemble_components`, and refuses unless the pieces join to the run's
part Markdown byte for byte (so an engine or content change since the run
is caught). It finds each page's start from the run's PDF, then checks
that removing the markers and headers gives back the run's Markdown
exactly, and that the words after every marker appear on that printed page
and not at the foot of the page before.
"""
from __future__ import annotations

import bisect
import hashlib
import json
import re
import unicodedata
from pathlib import Path

import yaml

from casebook.build import assemble_components, join_pieces
from casebook.editorial import resolve
from casebook.verify import Finding

MARK = "{{p. %s}}"
_MARK_LINE_RE = re.compile(r"(?m)^\{\{p\. [^}]+\}\}\n\n")
_MARK_INLINE_RE = re.compile(r"\{\{p\. [^}]+\}\} ")
_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")
_FIGURE_LINE_RE = re.compile(r"(?m)^!\[.*$")
# Markdown that may open a line before its first word: a marker there goes
# on its own line before the line.
_LINE_LEAD_RE = re.compile(r"\s*(#{1,6} |> |[-*] |\d+\. |\*\*|\*|_|\(|\[|“|\")*")
_PART_HEADING_RE = re.compile(r"^# Part \d+\b")
KINDS = {"apparatus": "commentary"}
HEAD_MARGIN_PT = 55       # running head and folio sit above this line
CHUNK_WORDS = 900


class AIEditionError(ValueError):
    """The run cannot be exported as it stands (not verified, or the text
    no longer re-assembles to what the run printed)."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def slug(text: str, limit: int = 60) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:limit]


# ---------- page markers ----------

def strip_marks(text: str) -> str:
    """The text with every page marker removed (the inverse of `insert_marks`)."""
    return _MARK_INLINE_RE.sub("", _MARK_LINE_RE.sub("", text))


def insert_marks(markdown: str, marks: dict[int, str]) -> str:
    """Insert a page marker at each character offset in `marks` (offset ->
    folio). `strip_marks` of the result is `markdown`."""
    out, last = [], 0
    for pos in sorted(marks):
        line_start = markdown.rfind("\n", 0, pos) + 1
        lead = markdown[line_start:pos]
        if _LINE_LEAD_RE.fullmatch(lead) and not markdown.startswith("|", line_start):
            out += [markdown[last:line_start], MARK % marks[pos] + "\n\n"]
            last = line_start
        else:
            out += [markdown[last:pos], MARK % marks[pos] + " "]
            last = pos
    out.append(markdown[last:])
    return "".join(out)


def markdown_tokens(markdown: str) -> list[tuple[str, int]]:
    """(lower-cased word, offset) for the printed words of `markdown`: figure
    lines (whose alt text is not printed), link targets and `\\newpage`
    are skipped."""
    blocked = sorted((m.start(), m.end()) for rx in
                     (_FIGURE_LINE_RE, re.compile(r"\]\([^)]*\)"),
                      re.compile(r"(?m)^\\newpage\s*$"))
                     for m in rx.finditer(markdown))
    out, i = [], 0
    for m in _TOKEN_RE.finditer(markdown):
        while i < len(blocked) and blocked[i][1] <= m.start():
            i += 1
        if i < len(blocked) and blocked[i][0] <= m.start() < blocked[i][1]:
            continue
        out.append((m.group().lower(), m.start()))
    return out


def page_tokens(page) -> list[str]:
    """The lower-cased words of a PDF page's body, below the running head,
    with line-end hyphenation undone."""
    text = "\n".join(b[4] for b in page.get_text("blocks") if b[1] >= HEAD_MARGIN_PT)
    text = text.replace("\xad\n", "").replace("\xad", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    return [t.lower() for t in _TOKEN_RE.findall(unicodedata.normalize("NFKC", text))]


def locate_pages(markdown: str, doc, page_map: dict, last_body_page: int
                 ) -> tuple[dict[int, str], list[str]]:
    """({offset in markdown: folio}, [folios not found]) for every non-blank
    body page from `body_start` to `last_body_page`. Each page's opening
    words are searched for in order after the previous page's start; a page
    that opens with a floated figure is matched on the first words that are
    in the text flow. A page with no running text (a full-page figure) is
    marked at the figure line between its neighbours that matches it best."""
    toks = markdown_tokens(markdown)
    words = [t for t, _ in toks]
    labels = page_map["page_labels"]
    blank = set(page_map.get("blank_pages", []))
    found: dict[int, str] = {}
    unplaced: list[tuple[int, set]] = []
    cursor = 0
    for pno in range(page_map["body_start"], last_body_page + 1):
        if pno in blank:
            continue
        pt = page_tokens(doc[pno - 1])
        hit = None
        for off in range(0, min(len(pt), 60), 6):
            win = pt[off:off + 8]
            if len(win) < 5:
                break
            limit = min(len(words), cursor + 60000) - len(win) + 1
            for i in range(cursor, max(cursor, limit)):
                if words[i] == win[0] and words[i:i + len(win)] == win:
                    back = 0
                    for j in range(off, 0, -1):   # back up only over matching words
                        if i - j >= cursor and words[i - j:i] == pt[off - j:off]:
                            back = j
                            break
                    hit = i - back
                    break
            if hit is not None:
                break
        if hit is None:
            unplaced.append((pno, set(pt)))
            continue
        found[toks[hit][1]] = labels[pno - 1]
        cursor = hit + 1
    missed = []
    for pno, pset in unplaced:
        lo = max((o for o, f in found.items() if labels.index(f) < pno - 1), default=0)
        hi = min((o for o, f in found.items() if labels.index(f) > pno - 1),
                 default=len(markdown))
        best, score = None, 0.0
        for m in _FIGURE_LINE_RE.finditer(markdown, lo, hi):
            fig = {t.lower() for t in _TOKEN_RE.findall(m.group())}
            sc = len(fig & pset) / max(1, len(pset))
            if sc > score:
                best, score = m.start(), sc
        if best is not None and score >= 0.6:
            found[best] = labels[pno - 1]
        else:
            missed.append(labels[pno - 1])
    return found, missed


def check_marks(marked: str, doc, page_map: dict) -> list[str]:
    """Folios of markers whose following words do not open that printed page
    and, failing that (a page that opens with a floated figure), are not on
    it or already end the page before. A first word hyphenated across the
    page break is not compared."""
    labels = page_map["page_labels"]
    bad = []
    for m in re.finditer(r"\{\{p\. ([^}]+)\}\}", marked):
        folio = m.group(1)
        pno = labels.index(folio, page_map["body_start"] - 1) + 1
        after = strip_marks(marked[m.end():m.end() + 3000])
        mt = [t for t, _ in markdown_tokens(after.lstrip())][:11]
        here = page_tokens(doc[pno - 1])
        prev = page_tokens(doc[pno - 2])[-80:] if pno > 1 else []

        def has(seq, sub):
            return bool(sub) and any(seq[i:i + len(sub)] == sub
                                     for i in range(len(seq) - len(sub) + 1))
        if not mt:
            continue
        if after.lstrip().startswith("!["):     # a full-page figure: matched on its words
            continue
        if mt[1:8] == here[1:8]:                # the page opens with these words
            continue                            # (the first may be hyphen-split)
        if not has(here, mt[1:11]) or has(prev, mt[:10]):
            bad.append(folio)
    return bad


# ---------- the run ----------

def current_run(build_dir: Path, vid: str) -> Path:
    """The run directory of the volume's current verified build in
    `build_dir` (the directory holding `<vid>.current.json`)."""
    pointer = Path(build_dir) / f"{vid}.current.json"
    if not pointer.is_file():
        raise AIEditionError(f"no current build of {vid} in {build_dir} (build the volume first)")
    cur = json.loads(pointer.read_text())
    run_dir = (Path(build_dir) / cur["run"]).parent
    run = json.loads((run_dir / "run.json").read_text())
    if run.get("status") != "verified":
        raise AIEditionError(f"{vid}: the current run is {run.get('status')!r}, not verified")
    return run_dir


def _input_path(run: dict, kind: str, volume_dir: Path) -> Path | None:
    for item in run.get("inputs", []):
        if item["kind"] == kind:
            path = Path(item["path"])
            path = path if path.is_absolute() else (volume_dir / path).resolve()
            if path.is_file() and _sha256(path.read_bytes()) == item["sha256"]:
                return path
            raise AIEditionError(f"{kind} input {item['path']} changed since the run; rebuild")
    return None


def reassemble(volume_path: Path, run_dir: Path) -> dict:
    """The run's volume Markdown and each part's components, re-assembled
    with the engine and checked byte for byte against the run."""
    from casebook.volume import _parse_unit, _parse_volume, _starts

    volume_path = Path(volume_path).resolve()
    volume_dir = volume_path.parent
    volume = _parse_volume(volume_path.read_bytes())
    vid = volume["id"]
    run = json.loads((run_dir / "run.json").read_text())
    vol_md = (run_dir / f"{vid}.md").read_text(encoding="utf-8")
    if _sha256(vol_md.encode("utf-8")) != run.get("volume_markdown_sha256"):
        raise AIEditionError(f"{vid}: the run's Markdown does not match its record")
    suffix = volume["sources_component_suffix"]
    findings: list[Finding] = []
    parts = []
    for entry in volume["parts"]:
        manifest = entry if isinstance(entry, str) else entry["unit"]
        opener = None if isinstance(entry, str) else entry.get("opener")
        mpath = (volume_dir / manifest).resolve()
        unit = _parse_unit(mpath.read_bytes())
        options = resolve(volume.get("editorial"), unit.get("editorial"))

        def read(name, kind, _dir=mpath.parent):
            return (_dir / name).read_bytes()
        assembled = assemble_components(unit, mpath.parent, read, findings, options)
        body = [(c, t) for c, t in assembled.pieces if not c["path"].endswith(suffix)]
        prefix = f"# {unit['title'].strip()}\n\n" if opener == "from-title" else ""
        texts = [t for _c, t in body]
        part_md = prefix + join_pieces(texts)
        printed = (run_dir / "parts" / f"{unit['id']}.md").read_text(encoding="utf-8")
        if part_md != printed:
            raise AIEditionError(f"{unit['id']}: the text no longer re-assembles to what the run "
                                 f"printed (content or engine changed since); rebuild the volume")
        starts = _starts(texts, offset=2 if prefix else 0)
        parts.append({"unit": unit, "dir": mpath.parent, "markdown": part_md,
                      "pieces": [(c, t.strip(), s) for (c, t), s in zip(body, starts)
                                 if s is not None]})
    sources_md = (run_dir / "sources.md").read_text(encoding="utf-8")
    if "\n\n".join([*(p["markdown"] for p in parts), sources_md]).strip() + "\n" != vol_md:
        raise AIEditionError(f"{vid}: the parts do not join to the run's volume Markdown")
    return {"volume": volume, "volume_dir": volume_dir, "run": run, "markdown": vol_md,
            "parts": parts}


# ---------- export ----------

def _chunks(seg: str, base: int, folio_at, meta: dict, rel: str, words: int) -> list[dict]:
    out: list[dict] = []
    buf: list[str] = []
    heading, start, pos = None, 0, 0

    def flush(end: int) -> None:
        body = "\n\n".join(buf).strip()
        if body:
            out.append({"id": f"{rel}#{len(out) + 1:03d}", "file": rel,
                        "volume": meta["volume"], "part": meta["part"],
                        "section": meta.get("section"), "title": meta["title"],
                        "kind": meta["kind"], "citation": meta.get("citation"),
                        "heading": heading, "page_start": folio_at(base + start),
                        "page_end": folio_at(base + max(start, end - 1)), "text": body})
        buf.clear()

    for para in seg.split("\n\n"):
        is_head = para.startswith(("## ", "### "))
        if buf and (is_head or sum(len(p.split()) for p in buf) + len(para.split()) > words):
            flush(pos)
        if is_head:
            heading = re.sub(r"^#+\s*", "", para.split("\n")[0])
        if not buf:
            start = pos
        buf.append(para)
        pos += len(para) + 2
    flush(len(seg))
    return out


def export_volume(volume_path: Path, build_dir: Path, out_dir: Path,
                  chunk_words: int = CHUNK_WORDS) -> dict:
    """Export one volume into `out_dir`; returns its report (with the llms.txt
    lines and chunks for the bundle)."""
    import pymupdf

    run_dir = current_run(build_dir, _volume_id(volume_path))
    data = reassemble(volume_path, run_dir)
    volume, run, vol_md = data["volume"], data["run"], data["markdown"]
    vid = volume["id"]
    page_map = json.loads((run_dir / "page-map.json").read_text())
    labels = page_map["page_labels"]
    back = [page_map[k]["first_page"] for k in ("sources", "statutes", "table_of_cases", "index")
            if isinstance(page_map.get(k), dict) and page_map[k].get("first_page")]
    last_body = (min(back) - 1) if back else page_map["pages"]
    findings: list[Finding] = []
    with pymupdf.open(run_dir / f"{vid}.pdf") as doc:
        marks, missed = locate_pages(vol_md, doc, page_map, last_body)
        marked = insert_marks(vol_md, marks)
        bad = check_marks(marked, doc, page_map)
    if strip_marks(marked) != vol_md:
        raise AIEditionError(f"{vid}: page markers do not strip back to the run's text")
    for folio in missed:
        findings.append(Finding("ai-page-unplaced", "error", f"{vid}: page {folio} not found"))
    for folio in bad:
        findings.append(Finding("ai-page-check", "error",
                                f"{vid}: the words after the p. {folio} marker are not on that page"))

    license_path = _input_path(run, "license", data["volume_dir"])
    license_text = license_path.read_text(encoding="utf-8").strip() if license_path else ""
    links_path = _input_path(run, "case-links", data["volume_dir"])
    links = json.loads(links_path.read_text()) if links_path else {}

    label = volume.get("volume_label") or volume["title"]
    bits = [f"**{label}**", volume.get("edition"), volume.get("author"),
            f"ISBN {volume['isbn']}" if volume.get("isbn") else None]
    header = (f"# {volume['title']}\n\n{' · '.join(b for b in bits if b)}\n\n"
              "*AI-ready text edition. The text below is word for word the printed "
              "edition's. A marker in double curly braces gives the printed page on which "
              "the text after it begins; cite those page numbers. Figures appear as their "
              "descriptions.*\n\n")
    if license_text:
        header += license_text + "\n\n"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{vid}-full.md").write_text(header + "---\n\n" + marked, encoding="utf-8")
    if license_text:
        (out_dir / f"LICENSE-{vid}.md").write_text(license_text + "\n", encoding="utf-8")

    mark_pos = sorted(marks)
    first_folio = labels[page_map["body_start"] - 1]

    def folio_at(off: int) -> str:
        i = bisect.bisect_right(mark_pos, off) - 1
        return marks[mark_pos[i]] if i >= 0 else first_folio

    pm_body = iter(c for c in page_map["components"] if c["placement"] == "body")
    llms = [f"## {label}", "", f"- [{label}, whole volume]({vid}-full.md)", ""]
    chunks: list[dict] = []
    offset, section, listed = 0, None, None
    count = 0
    for pi, part in enumerate(data["parts"]):
        unit = part["unit"]
        num = re.match(r"Part (\d+)", unit["title"])
        title_tail = unit["title"].split("—")[-1] if "—" in unit["title"] else unit["title"]
        pdir_name = f"part-{int(num.group(1)) if num else pi:02d}-{slug(title_tail)}"
        pdir = out_dir / vid / pdir_name
        pdir.mkdir(parents=True, exist_ok=True)
        llms += [f"### {unit['title'].strip()}", ""]
        line_off = [0]
        for line in part["markdown"].split("\n"):
            line_off.append(line_off[-1] + len(line) + 1)
        for k, (comp, text, start) in enumerate(part["pieces"]):
            a = 0 if k == 0 else line_off[start]
            b = part["markdown"].index(text, line_off[start]) + len(text)
            seg = part["markdown"][a:b]
            abs_a, abs_b = offset + a, offset + b
            seg_marked = insert_marks(seg, {p - abs_a: f for p, f in marks.items()
                                            if abs_a <= p < abs_b})
            heads = [ln for ln in text.split("\n") if ln.startswith("#")]
            first_h = heads[0] if heads else ""
            if (len(heads) > 1 and _PART_HEADING_RE.match(first_h)
                    and heads[1].strip() == "# Introduction"):
                first_h = f"# Introduction to {unit['title'].split('—')[0].strip()}"
            title = re.sub(r"^#+\s*", "", first_h).strip() or Path(comp["path"]).stem
            if comp["kind"] == "apparatus":
                top = [h for h in heads if h.startswith("# ") and not _PART_HEADING_RE.match(h)]
                if top:
                    section = (title if top[0].strip() == "# Introduction"
                               else top[0][2:].strip())
            meta = {"book": " ".join(x for x in (volume["title"], f"({volume['edition']})"
                                                  if volume.get("edition") else None) if x),
                    "volume": label, "part": unit["title"].strip(), "section": section,
                    "title": title, "kind": KINDS.get(comp["kind"], comp["kind"])}
            if comp["kind"] == "case":
                spec = json.loads((part["dir"] / comp["path"]).read_text())
                meta["title"] = spec.get("case_name") or title
                meta["citation"] = spec.get("citation")
                meta["source_url"] = _source_url(spec.get("id"), comp, part["dir"], links)
            pmc = next(pm_body)
            if pmc["unit"] != unit["id"] or pmc["path"] != comp["path"]:
                raise AIEditionError(f"{vid}: page map and parts disagree at {comp['path']}")
            p_first, p_last = pmc["folio"], folio_at(abs_b - 1)
            if labels.index(p_last) < labels.index(p_first):
                p_last = p_first
            meta["print_pages"] = p_first if p_first == p_last else f"{p_first}–{p_last}"
            if license_text:
                meta["reuse"] = f"LICENSE-{vid}.md"
            meta = {key: v for key, v in meta.items() if v}
            stem = re.sub(r"^part\d+[a-z]?-", "", Path(comp["path"]).name
                          .replace(".spec.json", "").replace(".md", ""))
            fname = f"{k + 1:02d}-{slug(stem)}.md"
            front = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False, width=1000)
            (pdir / fname).write_text(f"---\n{front}---\n\n{seg_marked}\n", encoding="utf-8")
            rel = f"{vid}/{pdir_name}/{fname}"
            if section and section != listed:
                llms += ([""] if llms[-1] else []) + [f"#### {section}", ""]
            listed = section
            cite = f", {meta['citation']}" if meta.get("citation") else ""
            llms.append(f"- [{meta['title']}{cite}]({rel}): {meta['kind']}, "
                        f"p. {meta['print_pages']}")
            chunks += _chunks(seg, abs_a, folio_at, meta, rel, chunk_words)
            count += 1
        llms.append("")
        offset += len(part["markdown"]) + 2
    return {"volume": vid, "label": label, "run": run["run_id"], "edition": run.get("edition"),
            "pages_marked": len(marks), "components": count, "chunks": len(chunks),
            "findings": findings, "llms": llms, "chunk_records": chunks,
            "title": volume["title"], "book_edition": volume.get("edition"),
            "author": volume.get("author"), "license": bool(license_text)}


def _source_url(case_id, comp: dict, part_dir: Path, ledger: dict) -> str | None:
    """The case's source URL as the digital edition links it: the ledger's
    checked URL, else the fetch record's (`<raw>.meta.json`)."""
    from casebook.digital import meta_path_for

    entry = ledger.get(case_id) if case_id else None
    if isinstance(entry, dict) and entry.get("url"):
        return entry["url"]
    if comp.get("raw"):
        try:
            return json.loads((part_dir / meta_path_for(comp["raw"])).read_text()).get("url")
        except (OSError, json.JSONDecodeError):
            return None
    return None


def _volume_id(volume_path: Path) -> str:
    from casebook.volume import load_volume
    return load_volume(volume_path)["id"]


README = """# {title}: AI-ready text edition

The full text of {what}, formatted for AI tools. The words match the printed book. A
marker in double curly braces, such as `{{{{p. 77}}}}`, shows where a printed page
begins; cite those page numbers.

- `*-full.md`: each volume in one file.
- One folder per volume, one file per reading (a case, a statute or commentary), each
  with a YAML header giving its part, section, citation and printed pages.
- `llms.txt`: a linked table of contents with page ranges.
- `chunks.jsonl`: passages with page ranges, for building a search index.
- `LICENSE-*.md`: the reuse terms of each volume.

Figures appear as their written descriptions. Built by Casebook Builder (`casebook export-ai`).
"""


def export_ai_edition(volumes: list[tuple[Path, Path]], out_dir: Path,
                      readme: Path | None = None, chunk_words: int = CHUNK_WORDS
                      ) -> tuple[int, list[Finding], dict]:
    """Export each (volume manifest, build directory) into one bundle at
    `out_dir`. Returns (exit code, findings, report)."""
    out_dir = Path(out_dir)
    if readme is not None and not Path(readme).is_file():
        raise AIEditionError(f"README {readme} not found")
    if out_dir.exists() and any(out_dir.iterdir()):
        raise AIEditionError(f"{out_dir} is not empty; export into a new directory")
    out_dir.mkdir(parents=True, exist_ok=True)
    reports = [export_volume(v, b, out_dir, chunk_words) for v, b in volumes]
    first = reports[0]
    title = first["title"] + (f" ({first['book_edition']})" if first["book_edition"] else "")
    labels = [r["label"] for r in reports]
    what = labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " and " + labels[-1]
    by = f", by {first['author']}" if first["author"] else ""
    llms = [f"# {title}", "",
            f"> {first['title']}{by}: {what}. AI-ready text edition. Its words are the "
            "printed edition's; markers in double curly braces give the printed page on "
            "which the text after them begins.", ""]
    llms += [f"- [{r['label']}]({r['volume']}-full.md): the whole volume in one file"
             for r in reports]
    llms += ["- [chunks.jsonl](chunks.jsonl): passages with page references", ""]
    if any(r["license"] for r in reports):
        llms += ["Reuse terms: " + ", ".join(f"[{r['volume']}](LICENSE-{r['volume']}.md)"
                                            for r in reports if r["license"]), ""]
    for r in reports:
        llms += r["llms"]
    llms += ["## Optional", "", "- [README.md](README.md): about this edition", ""]
    (out_dir / "llms.txt").write_text("\n".join(llms), encoding="utf-8")
    with (out_dir / "chunks.jsonl").open("w", encoding="utf-8") as fh:
        for r in reports:
            for c in r["chunk_records"]:
                fh.write(json.dumps(c, ensure_ascii=False) + "\n")
    text = (Path(readme).read_text(encoding="utf-8") if readme
            else README.format(title=title, what=what))
    (out_dir / "README.md").write_text(text, encoding="utf-8")
    findings = [f for r in reports for f in r["findings"]]
    summary = {"out": str(out_dir.resolve()),
               "volumes": [{k: r[k] for k in ("volume", "run", "edition", "pages_marked",
                                               "components", "chunks")} for r in reports]}
    record = {k: v for k, v in summary.items() if k != "out"}   # no local paths in the bundle
    (out_dir / "export.json").write_text(json.dumps(record, indent=1) + "\n")
    return (1 if any(f.severity == "error" for f in findings) else 0), findings, summary
