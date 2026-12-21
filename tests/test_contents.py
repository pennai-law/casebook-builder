"""Summary of Contents and Contents (conventional casebook front matter): generated from the
compiled book on every build, so the pages can never drift. Parts, sections,
principal cases and notes heads list with their folios; back matter follows."""
import json

import pymupdf
import pytest

from _volume_fixture import make_volume
from casebook.volume import build_volume


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("contents")
    manifest = make_volume(root, part0_paragraphs=1, part1_paragraphs=8, apparatus=True)
    code, findings, pdf = build_volume(manifest, root / "out", kdp=False)
    assert code == 0, [f.message for f in findings if f.severity == "error"]
    return pdf, json.loads((pdf.parent / "page-map.json").read_text())


def _text(pdf, page):
    with pymupdf.open(pdf) as doc:
        return " ".join(doc[page - 1].get_text().split())


def _find(pdf, needle, last):
    with pymupdf.open(pdf) as doc:
        for p in range(last):
            if needle in " ".join(doc[p].get_text().split()):
                return p + 1
    return None


def _opener_folio(page_map, kind, label):
    o = next(o for o in page_map["openers"] if o["kind"] == kind and o.get("label") == label)
    return page_map["page_labels"][o["page"] - 1]


@pytest.mark.requires_typst
def test_summary_lists_parts_and_back_matter_with_folios(built):
    pdf, pm = built
    page = _find(pdf, "SUMMARY OF CONTENTS", pm["body_start"])
    assert page and page % 2 == 1, page                       # a recto in the front matter
    text = _text(pdf, page)
    p0, p1 = _opener_folio(pm, "part", "0"), _opener_folio(pm, "part", "1")
    assert f"Part 0 Zero Things {p0}" in text
    assert f"Part 1 Beta Things {p1}" in text
    toc = pm["page_labels"][pm["table_of_cases"]["first_page"] - 1]
    idx = pm["page_labels"][pm["index"]["first_page"] - 1]
    assert f"Sources and Reuse {pm['page_labels'][pm['sources']['first_page'] - 1]}" in text
    assert f"Table of Cases {toc}" in text and f"Index {idx}" in text
    assert text.index("Part 0") < text.index("Part 1") < text.index("Table of Cases")
    assert "1.1" not in text                                  # sections are for the Contents


@pytest.mark.requires_typst
def test_contents_lists_sections_after_the_summary(built):
    pdf, pm = built
    summary = _find(pdf, "SUMMARY OF CONTENTS", pm["body_start"])
    with pymupdf.open(pdf) as doc:
        pages = [p + 1 for p in range(pm["body_start"] - 1)
                 if " ".join(doc[p].get_text().split()).startswith("CONTENTS")]
    assert pages and pages[0] > summary and pages[0] % 2 == 1
    text = _text(pdf, pages[0])
    assert "0.1 How This Works" in text
    assert "Introduction" in text
    assert "1.1 The First Section" in text
    assert text.index("Part 0") < text.index("0.1 How This Works") < text.index("Part 1") \
        < text.index("1.1 The First Section") < text.index("Table of Cases")


@pytest.mark.requires_typst
def test_contents_do_not_duplicate_location_markers(built):
    """A caption copied into the Contents must not repeat its table-of-cases
    marker: every location still lands in the body, never the front matter."""
    pdf, pm = built
    assert pm["locations"]
    assert all(page >= pm["body_start"] for page in pm["locations"].values())


@pytest.mark.requires_typst
def test_contents_entry_folios_match_the_pages(built):
    pdf, pm = built
    with pymupdf.open(pdf) as doc:
        contents = next(p + 1 for p in range(pm["body_start"] - 1)
                        if " ".join(doc[p].get_text().split()).startswith("CONTENTS"))
        body = {i + 1: " ".join(doc[i].get_text().split()) for i in range(len(doc))}
    text = _text(pdf, contents)
    # the folio printed after "1.1 The First Section" is the page that heading starts on
    after = text.split("1.1 The First Section", 1)[1].split()[0]
    page = pm["page_labels"].index(after) + 1
    assert "1.1 THE FIRST SECTION" in body[page] or "The First Section" in body[page]
