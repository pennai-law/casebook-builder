"""Table of Cases and Index (casebook/apparatus.py): ledger anchors become
inline location markers, Typst computes the pages, the sections sit after
Sources and Reuse on rectos, and the page map and preflight record them."""
import copy
import json

import pymupdf
import pytest

from _volume_fixture import ledgers, make_volume
from casebook.apparatus import (court_year, disambiguators, safe_offset, sort_key)
from casebook.preflight import kdp_preflight
from casebook.typst.convert import LOC_CALL_RE, loc_sentinel, markdown_to_typst
from casebook.volume import build_volume


@pytest.fixture(scope="module")
def app_build(tmp_path_factory):
    root = tmp_path_factory.mktemp("apparatus")
    manifest = make_volume(root, part0_paragraphs=1, part1_paragraphs=8, apparatus=True)
    code, findings, pdf = build_volume(manifest, root / "out", kdp=False)
    assert code == 0, [f.message for f in findings if f.severity == "error"]
    return pdf, json.loads((pdf.parent / "page-map.json").read_text())


def _lines(pdf, page):
    """(text, italic?) per span of a page's text block."""
    return [(t, i) for t, i, _b in _styled(pdf, page)]


def _styled(pdf, page):
    """(text, italic?, bold?) per span of a page's text block."""
    with pymupdf.open(pdf) as doc:
        out = []
        for block in doc[page - 1].get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    if span["text"].strip():
                        font = span["font"].lower()
                        out.append((span["text"], "italic" in font or bool(span["flags"] & 2),
                                    "bold" in font or bool(span["flags"] & 16)))
        return out


def _glyph_widths(pdf, page, line_start):
    """[(char, ink)] for the line beginning `line_start`: the share of dark
    pixels in each glyph's box. Baskervville is a variable font, so a bold
    span reports no weight in the PDF; bold shows only as more ink."""
    with pymupdf.open(pdf) as doc:
        pg = doc[page - 1]
        for block in pg.get_text("rawdict")["blocks"]:
            for line in block.get("lines", []):
                chars = [c for span in line["spans"] for c in span["chars"]]
                text = "".join(c["c"] for c in chars)
                if text.startswith(line_start):
                    out = []
                    for c in chars:
                        r = pymupdf.Rect(c["bbox"])
                        if c["c"].isspace() or r.is_empty:
                            out.append((c["c"], 0.0))
                            continue
                        pix = pg.get_pixmap(dpi=600, clip=r, colorspace=pymupdf.csGRAY)
                        dark = sum(1 for v in pix.samples if v < 128)
                        out.append((c["c"], dark / max(1, pix.width * pix.height)))
                    return out
    raise AssertionError(f"no line starting {line_start!r} on page {page}")


def _is_bold(widths, plain, index):
    """Whether char `index` carries clearly more ink than the same char in `plain`."""
    ch, ink = widths[index]
    ref = [pi for pc, pi in plain if pc == ch]
    assert ref, ch
    return ink > max(ref) * 1.2


def _page_text(pdf, page):
    with pymupdf.open(pdf) as doc:
        return doc[page - 1].get_text()


def _folio(page_map, lid):
    return page_map["page_labels"][page_map["locations"][lid] - 1]


def _entry_line(pdf, page, start):
    text = _page_text(pdf, page)
    return next(line for line in text.splitlines() if line.startswith(start))


# --- unit pieces ----------------------------------------------------------------

def test_sort_key_ignores_case_prefixes_and_punctuation():
    assert sort_key("In re Zebra Widget", case=True) == "zebrawidget"
    assert sort_key("Ex parte Able", case=True) == "able"
    assert sort_key("Application of Baker", case=True) == "baker"
    assert sort_key("The Telephone Cases", case=True) == "telephonecases"
    assert sort_key("A. O. Smith Corp.", case=True) == "aosmithcorp"
    assert sort_key("Alonso, In re", case=True) == "alonso"
    assert sort_key("Bakelite Corp., Ex parte", case=True) == "bakelitecorp"
    assert sort_key("Adams; United States v.", case=True) == "adams"
    assert sort_key("Actavis; FTC v.", case=True) == "actavis"


def test_court_year_and_disambiguation():
    assert court_year("882 F.3d 1121 (Fed. Cir. 2018)") == "(Fed. Cir. 2018)"
    assert court_year("598 U.S. 594 (2023)") == "(2023)"
    assert court_year("598 F.3d 1336 (Fed. Cir. 2010) (en banc)") == "(Fed. Cir. 2010)"
    assert court_year("No. 01-CV-1 (E.D. Mich. Jan. 26, 2005)") == "(E.D. Mich. 2005)"
    assert court_year(None) is None
    # The conventional casebook form: entries sharing a name carry their reporter citation
    entries = [{"name": "X v. Y", "citation": "1 F.3d 1 (Fed. Cir. 2001)"},
               {"name": "X v. Y", "citation": "2 F.Supp.2d 2 (D. Del. 2000)"},
               {"name": "P v. Q", "citation": "598 U.S. 594 (2023)"},
               {"name": "P v. Q", "citation": "872 F. 3d 1367 (CA Fed. 2017)"},
               {"name": "R v. S", "citation": "1 F.3d 9 (Fed. Cir. 2001)"}]
    out = disambiguators(entries)
    assert out == {0: "(1 F.3d 1)", 1: "(2 F. Supp. 2d 2)", 2: "(598 U.S. 594)", 3: "(872 F.3d 1367)"}
    # an unreported order: court and full date, never nested parentheses
    docket = [{"name": "A v. B", "citation": "378 F.Supp.2d 780 (E.D.Mich. 2005)"},
              {"name": "A v. B", "citation": "No. 01-CV-71700-DT (E.D. Mich. Jan. 26, 2005) (Noninfringement Order)"},
              {"name": "A v. B", "citation": "30 USPQ2d 1132 (D.Mass.1994)"},
              {"name": "A v. B", "citation": None}]
    assert disambiguators(docket) == {0: "(378 F. Supp. 2d 780)", 1: "(E.D. Mich. Jan. 26, 2005)",
                                      2: "(30 USPQ2d 1132)"}
    assert all(v.count("(") == 1 for v in disambiguators(docket).values())


@pytest.mark.parametrize("line, anchor", [
    ("1. A numbered item names Foo v. Bar here.", "1. A numbered"),
    ("- A bullet about Foo.", "- A bullet"),
    ("> Quoted text.", "> Quoted"),
    ("**2. Lead.** The note body.", "**2. Lead"),
    ("## *In re Fisher*, 421 F.3d 1365 (Fed. Cir. 2005)", "421 F.3d"),
])
def test_safe_offset_never_breaks_structure(tmp_path, line, anchor):
    md = "Intro paragraph.\n\n" + line + "\n"
    pos = safe_offset(md, md.index(anchor))
    marked = md[:pos] + loc_sentinel(0) + md[pos:]
    plain = markdown_to_typst(md, tmp_path)
    with_loc = markdown_to_typst(marked, tmp_path, locs=["t1"])
    assert '#cb-loc("t1")' in with_loc
    assert LOC_CALL_RE.sub("", with_loc) == plain


def test_loc_in_level1_heading_moves_after_block(tmp_path):
    md = "# 1.1 " + loc_sentinel(0) + "The First Section\n\nText.\n"
    out = markdown_to_typst(md, tmp_path, locs=["x1"])
    assert '#section("1.1", [The First Section])#cb-loc("x1");' in out


# --- the fixture volume -------------------------------------------------------------

@pytest.mark.requires_typst
def test_page_map_records_both_sections(app_build):
    pdf, page_map = app_build
    toc, index, sources = page_map["table_of_cases"], page_map["index"], page_map["sources"]
    assert sources["last_page"] < toc["first_page"] <= toc["last_page"] < index["first_page"]
    assert toc["first_page"] % 2 == 1 and index["first_page"] % 2 == 1
    assert toc["unplaced"] == [] and index["unplaced"] == []
    titles = [o.get("title") for o in page_map["openers"] if o["kind"] == "back"]
    assert titles == ["Sources and Reuse", "Table of Cases", "Index"]
    assert page_map["hooks"]["statutes"] <= toc["first_page"]
    assert "TABLE OF CASES" in _page_text(pdf, toc["first_page"])
    assert "Principal cases are indicated by bold type." in _page_text(pdf, toc["first_page"])
    assert "Page numbers in bold mark where a term is defined." in _page_text(pdf, index["first_page"])
    assert "INDEX" in _page_text(pdf, index["first_page"])
    # the sources range still verifies on its own pages
    run = json.loads((pdf.parent / "run.json").read_text())
    assert [r["part"] for r in run["verify_ranges"]] == ["p0", "p1", "sources"]
    assert all(r["findings"] == 0 for r in run["verify_ranges"])


@pytest.mark.requires_typst
def test_marker_pages_match_the_text(app_build):
    pdf, page_map = app_build
    toc, index = ledgers()
    occ = [o for e in toc for o in e["occurrences"]]
    for e in index:
        occ += e["locators"] + [l for s in e["subentries"] for l in s["locators"]]
    # ids are issued in ledger order: t for cases, then x for index
    ids = sorted(page_map["locations"], key=lambda i: int(i[1:]))
    assert len(ids) == len(occ)
    with pymupdf.open(pdf) as doc:
        for lid, o in zip(ids, occ):
            words = o["anchor"].replace("*", "").split(",")[0][:18]
            page = page_map["locations"][lid]
            # casefolded: a section head prints in capitals, and the running
            # head names only the section in force at the top of the page
            assert words.casefold() in " ".join(doc[page - 1].get_text().replace("\xad", "").split()).casefold(), \
                (lid, o["anchor"], page)


@pytest.mark.requires_typst
def test_table_of_cases_order_runs_and_bold(app_build):
    pdf, page_map = app_build
    first = page_map["table_of_cases"]["first_page"]
    text = _page_text(pdf, first)
    names = ["Alpha Corp. v. Beta Inc.", "Kappa Ltd. v. Lambda Co.",
             "Mu Industries v. Nu Co.", "In re Zebra Widget"]
    assert [text.index(n) for n in names] == sorted(text.index(n) for n in names)
    for letter in ("A", "K", "M", "Z"):
        assert f"\n{letter}\n" in text
    # runs compress: Mu's eight mentions span consecutive pages
    mu = [_folio(page_map, f"t{k:05d}") for k in range(6, 14)]
    lo, hi = min(map(int, mu)), max(map(int, mu))
    assert hi > lo
    assert f"Mu Industries v. Nu Co., {lo}\u2013{hi}" in text
    # principal name in bold (Polk, 2026-12-20), and the page of its caption
    zebra_w = _glyph_widths(pdf, first, "In re Zebra Widget")
    plain = _glyph_widths(pdf, first, "Alpha Corp.") + _glyph_widths(pdf, first, "Kappa Ltd.")
    assert _is_bold(zebra_w, plain, 1)                  # the "n" of "In re"
    assert not any(i for t, i in _lines(pdf, first) if "Zebra" in t)
    head = _folio(page_map, "t00001")
    text_z = "".join(c for c, _ in zebra_w)
    pages_at = len("In re Zebra Widget, ")
    first_page = text_z[pages_at:].split(",")[0]
    assert _is_bold(zebra_w, plain, pages_at) == (first_page == head)
    zebra = _entry_line(pdf, first, "In re Zebra Widget")
    pages = sorted({_folio(page_map, i) for i in ("t00001", "t00002", "t00003")}, key=int)
    assert zebra == "In re Zebra Widget, " + ", ".join(pages)


@pytest.mark.requires_typst
def test_index_entries_subentries_and_cross_references(app_build):
    pdf, page_map = app_build
    first = page_map["index"]["first_page"]
    text = _page_text(pdf, first)
    obv = sorted({_folio(page_map, i) for i in ("x00016", "x00017")}, key=int)
    # Chicago: with subentries, "See also" closes the entry as its last line
    flat = text.replace("\n", " ")
    assert "Obviousness, " + ", ".join(obv) + " motivation to combine" in flat
    assert f"motivation to combine, {_folio(page_map, 'x00018')} See also Prior art" in flat
    assert "Obviousness, " + ", ".join(obv) + ". See also" not in flat
    assert "References. See Prior art" in text
    spans = _lines(pdf, first)
    assert ("See also", True) in [(t.strip(), i) for t, i in spans]
    assert ("See", True) in [(t.strip(), i) for t, i in spans]
    # a "defined" locator's page is bold; a heading word is not
    obv_w = _glyph_widths(pdf, first, "Obviousness")
    plain = _glyph_widths(pdf, first, "Prior art") + _glyph_widths(pdf, first, "References") \
        + _glyph_widths(pdf, first, "motivation to combine")
    toc_plain = _glyph_widths(pdf, page_map["table_of_cases"]["first_page"], "Mu Industries")
    assert not _is_bold(obv_w, plain, 2)                # the heading is roman ("v")
    at = len("Obviousness, ")
    assert "".join(c for c, _ in obv_w)[at:].startswith(_folio(page_map, "x00016"))
    assert _is_bold(obv_w, plain + toc_plain, at)       # its defined page is bold


@pytest.mark.requires_typst
def test_running_heads_name_the_sections(tmp_path):
    toc, index = ledgers()
    # enough entries to run the table of cases onto a second page
    extra = [{"name": f"Case {k:03d} v. Other", "citation": None, "principal": False,
              "components": [], "occurrences": []} for k in range(160)]
    manifest = make_volume(tmp_path, part0_paragraphs=1, part1_paragraphs=8,
                           apparatus=(toc + extra, index))
    code, findings, pdf = build_volume(manifest, tmp_path / "out", kdp=False)
    assert code == 0, [f.message for f in findings if f.severity == "error"]
    page_map = json.loads((pdf.parent / "page-map.json").read_text())
    rng = page_map["table_of_cases"]
    assert rng["last_page"] > rng["first_page"]
    with pymupdf.open(pdf) as doc:
        head = doc[rng["first_page"]].get_text("text").split("\n")
    assert any("Table of Cases" in line for line in head[:3])


def _failing(tmp_path, mutate):
    toc, index = copy.deepcopy(ledgers())
    mutate(toc, index)
    manifest = make_volume(tmp_path, part0_paragraphs=1, part1_paragraphs=8,
                           apparatus=(toc, index))
    code, findings, pdf = build_volume(manifest, tmp_path / "out", kdp=False)
    return code, [f for f in findings if f.severity == "error"], pdf


def test_missing_anchor_fails(tmp_path):
    def mutate(toc, index):
        toc[1]["occurrences"][0]["anchor"] = "text that is nowhere"
    code, errors, pdf = _failing(tmp_path, mutate)
    assert code == 1 and pdf is None
    assert any("Alpha Corp. v. Beta Inc." in e.message and "'p1'" in e.message
               and "not found" in e.message for e in errors)


def test_duplicate_anchor_fails(tmp_path):
    def mutate(toc, index):
        index[1]["locators"][0]["anchor"] = "The court considered"
    code, errors, _pdf = _failing(tmp_path, mutate)
    assert code == 1
    assert any("Prior art" in e.message and "'p0'" in e.message and "times" in e.message
               for e in errors)


def test_bad_cross_reference_fails(tmp_path):
    def mutate(toc, index):
        index[2]["see"] = ["Nonexistent heading"]
    code, errors, _pdf = _failing(tmp_path, mutate)
    assert code == 1
    assert any("Nonexistent heading" in e.message for e in errors)


@pytest.mark.requires_typst
def test_allow_unresolved_builds_and_preflight_flags_unplaced(tmp_path):
    toc, index = copy.deepcopy(ledgers())
    toc[3]["occurrences"] = [{"part": "p1", "anchor": "text that is nowhere", "form": "full"}]
    manifest = make_volume(tmp_path, part0_paragraphs=1, part1_paragraphs=8,
                           apparatus=(toc, index))
    code, findings, pdf = build_volume(manifest, tmp_path / "out", kdp=False,
                                       allow_unresolved=True)
    assert code == 0
    page_map = json.loads((pdf.parent / "page-map.json").read_text())
    assert page_map["table_of_cases"]["unplaced"] == ["Kappa Ltd. v. Lambda Co."]
    assert any(f.check == "apparatus-unplaced" for f in kdp_preflight(pdf, page_map))


@pytest.mark.requires_typst
def test_ledgers_recorded_as_inputs(app_build):
    pdf, _ = app_build
    run = json.loads((pdf.parent / "run.json").read_text())
    kinds = {i["kind"]: i for i in run["inputs"]}
    assert kinds["apparatus-table-of-cases"]["path"].endswith("toc.json")
    assert len(kinds["apparatus-index"]["sha256"]) == 64


def test_anchor_in_figure_line_goes_to_caption_or_credit(tmp_path):
    line = '![A knob](k.png "Figure 1.1 The knob"){credit="Editor"}'
    md = "Intro.\n\n" + line + "\n"
    pos = safe_offset(md, md.index("A knob"))
    assert md[pos:].startswith("Figure 1.1")
    bare = '![A knob](k.png){credit="Editor"}'
    md = "Intro.\n\n" + bare + "\n"
    assert md[safe_offset(md, md.index("A knob")):].startswith("Editor")
    md = "Intro.\n\n![A knob](k.png)\n"
    assert safe_offset(md, md.index("A knob")) == -1
