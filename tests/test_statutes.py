"""Selected Patent Statutes: a Markdown file named by the manifest's
`statutes`, set on its own recto after Sources and Reuse and before the Table
of Cases, listed in the Contents, and verified like any other range."""
import json

import pymupdf
import pytest

from _volume_fixture import make_volume
from casebook.volume import build_volume


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("statutes")
    manifest = make_volume(root, part0_paragraphs=1, part1_paragraphs=8, apparatus=True, statutes=True)
    code, findings, pdf = build_volume(manifest, root / "out", kdp=True)
    assert code == 0, [f.message for f in findings if f.severity == "error"]
    run = json.loads((pdf.parent / "run.json").read_text())
    return pdf, json.loads((pdf.parent / "page-map.json").read_text()), run


@pytest.mark.requires_typst
def test_statutes_section_sits_between_sources_and_table_of_cases(built):
    pdf, pm, _ = built
    st = pm["statutes"]
    assert st["first_page"] % 2 == 1
    assert pm["sources"]["last_page"] < st["first_page"] <= st["last_page"] \
        < pm["table_of_cases"]["first_page"]
    with pymupdf.open(pdf) as doc:
        text = " ".join(" ".join(doc[p - 1].get_text().split())
                        for p in range(st["first_page"], st["last_page"] + 1))
    assert "SELECTED PATENT STATUTES" in text
    assert "35 U.S.C. § 999" in text and "new and useful knob" in text
    assert "Also printed in Part 1." in text
    assert "statutes" not in pm["hooks"]


@pytest.mark.requires_typst
def test_statutes_range_is_verified(built):
    _, _, run = built
    ranges = {r["part"]: r for r in run["verify_ranges"]}
    assert "statutes" in ranges and ranges["statutes"]["findings"] == 0
    assert any(i["kind"] == "statutes" for i in run["inputs"])


@pytest.mark.requires_typst
def test_summary_of_contents_lists_statutes(built):
    pdf, pm, _ = built
    folio = pm["page_labels"][pm["statutes"]["first_page"] - 1]
    with pymupdf.open(pdf) as doc:
        summary = next(" ".join(doc[p].get_text().split()) for p in range(pm["body_start"])
                       if "SUMMARY OF CONTENTS" in doc[p].get_text())
    assert f"Selected Patent Statutes {folio}" in summary
    assert summary.index("Sources and Reuse") < summary.index("Selected Patent Statutes") \
        < summary.index("Table of Cases")


def _spans(pdf, page, needle):
    with pymupdf.open(pdf) as doc:
        d = doc[page - 1].get_text("dict")
    return [(sp["bbox"][0], sp["font"], sp["flags"]) for b in d["blocks"] for l in b.get("lines", [])
            for sp in l["spans"] if needle in sp["text"]]


@pytest.mark.requires_typst
def test_appendix_style_no_callout_bold_cite_rule_and_nesting(built):
    pdf, pm, _ = built
    st = pm["statutes"]
    with pymupdf.open(pdf) as doc:
        pages = [doc[p - 1] for p in range(st["first_page"], st["last_page"] + 1)]
        text = " ".join(" ".join(p.get_text().split()) for p in pages)
        rules = sum(1 for p in pages for d in p.get_drawings()
                    for it in d["items"] if it[0] == "l" and abs(it[1].y - it[2].y) < 0.5)
    assert "STATUTE:" not in text
    assert "35 U.S.C. § 998 — Nested test provision" in text
    # one opener rule plus one rule between the two statute blocks
    assert rules == 2, rules
    page = st["first_page"]
    xa = _spans(pdf, page, "(a) In General")[0][0]
    x1 = _spans(pdf, page, "(1) the knob")[0][0]
    xA = _spans(pdf, page, "(A) the knob")[0][0]
    assert xa < x1 < xA


def test_parts_keep_the_statute_callout():
    from casebook.typst.convert import markdown_to_typst
    from pathlib import Path
    typ = markdown_to_typst(":::statute 35 U.S.C. § 1 — T\n(a) X.\n:::\n", Path("."))
    assert "cite: [35 U.S.C. §~1]" in typ and "#st-para(0)" in typ


def test_statute_levels():
    from casebook.typst.convert import _statute_levels
    assert _statute_levels(["A person—", "(a) x", "(1) y", "(A) z", "(i) w", "(ii) v",
                            "(i)(1) The term", "[Omitted.]"]) == [-1, 0, 1, 2, 3, 3, 0, -1]


def test_statute_levels_ignore_location_markers():
    from casebook.typst.convert import _statute_levels, loc_sentinel
    plain = ["(a) x", "(1) y", "(A) z"]
    marked = [loc_sentinel(3) + "(a) x", "(1) " + loc_sentinel(4) + "y", loc_sentinel(5) + "(A) z"]
    assert _statute_levels(marked) == _statute_levels(plain) == [0, 1, 2]
