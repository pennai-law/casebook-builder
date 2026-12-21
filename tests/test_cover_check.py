"""The cover verifier (casebook/cover_check.py) on synthetic wraps built
with PyMuPDF, so each rule can be broken on purpose."""

import json
from pathlib import Path

import pymupdf
import pytest

from casebook.cover import cover_geometry
from casebook.cover_check import check_cover, write_report

FONT = Path(__file__).resolve().parent.parent / "casebook" / "fonts" / "SourceSans3[wght].ttf"


def make(tmp_path, pages=422, *, size=None, texts=(), spine=(), font_embedded=True,
         rect_in_barcode=False, link=False, name="cover.pdf"):
    """A blank wrap with `texts` [(x, y, text, size)] in points and spine
    lines [(x, y)] rotated 90 degrees."""
    g = cover_geometry(pages)
    doc = pymupdf.open()
    width, height = size or (g.sheet_width_pt, g.sheet_height_pt)
    page = doc.new_page(width=width, height=height)
    page.draw_rect(page.rect, color=None, fill=(0.07, 0.17, 0.26))
    if font_embedded:
        page.insert_font(fontname="ss3", fontfile=str(FONT))
        fontname = "ss3"
    else:
        fontname = "helv"
    for x, y, text, pt in texts:
        page.insert_text((x, y), text, fontsize=pt, fontname=fontname, color=(1, 1, 1))
    for x, y in spine:
        page.insert_text((x, y), "Spine Title", fontsize=12, fontname=fontname,
                         color=(1, 1, 1), rotate=-90)
    if rect_in_barcode:
        x0, y0, x1, y1 = g.barcode_rect_pt
        page.draw_rect(pymupdf.Rect(x0 + 20, y0 + 20, x0 + 40, y0 + 40), fill=(1, 1, 1))
    if link:
        page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(60, 60, 90, 90),
                          "uri": "https://example.org"})
    out = tmp_path / name
    doc.save(out)
    return out, g


GOOD_TEXT = [(60, 100, "Back cover text", 12), (700, 100, "Front cover title", 24)]


def good_spine(g):
    # Rotated text: baseline runs down the spine; place it mid-spine.
    return [(g.spine_left_pt + g.spine_in * 36 - 4, 200)]


def errors(report):
    return {f["check"] for f in report["findings"] if f["severity"] == "error"}


def test_clean_wrap_passes(tmp_path):
    g = cover_geometry(422)
    pdf, _ = make(tmp_path, texts=GOOD_TEXT, spine=good_spine(g))
    report = check_cover(pdf, pages=422)
    assert report["passed"], report["findings"]
    assert report["measured"]["page_size_pt"] == pytest.approx([1094.4248, 738], abs=0.01)
    assert report["measured"]["spine_text_spans"] >= 1
    assert report["measured"]["min_text_pt"] == pytest.approx(12, abs=0.01)


def test_wrong_page_size(tmp_path):
    pdf, _ = make(tmp_path, size=(1000, 738), texts=GOOD_TEXT)
    assert "page-size" in errors(check_cover(pdf, pages=422))


def test_unembedded_font(tmp_path):
    pdf, _ = make(tmp_path, texts=GOOD_TEXT, font_embedded=False)
    assert "fonts-embedded" in errors(check_cover(pdf, pages=422))


def test_small_text(tmp_path):
    pdf, _ = make(tmp_path, texts=GOOD_TEXT + [(60, 200, "tiny", 6)])
    assert "min-text-size" in errors(check_cover(pdf, pages=422))


def test_text_outside_live_area(tmp_path):
    # 20 pt from the left sheet edge is 11 pt inside the trim: under 0.375 in.
    pdf, _ = make(tmp_path, texts=GOOD_TEXT + [(20, 300, "Too close", 12)])
    assert "live-area" in errors(check_cover(pdf, pages=422))


def test_text_in_barcode_reserve(tmp_path):
    g = cover_geometry(422)
    x0, y0, _, _ = g.barcode_rect_pt
    pdf, _ = make(tmp_path, texts=GOOD_TEXT + [(x0 + 10, y0 + 30, "ISBN", 12)])
    assert "barcode-reserve" in errors(check_cover(pdf, pages=422))


def test_drawing_in_barcode_reserve(tmp_path):
    pdf, _ = make(tmp_path, texts=GOOD_TEXT, rect_in_barcode=True)
    assert "barcode-reserve" in errors(check_cover(pdf, pages=422))


def test_spine_text_too_close_to_fold(tmp_path):
    g = cover_geometry(422)
    pdf, _ = make(tmp_path, texts=GOOD_TEXT, spine=[(g.spine_left_pt + 2, 200)])
    assert "spine-clearance" in errors(check_cover(pdf, pages=422))


def test_spine_text_below_kdp_threshold(tmp_path):
    g = cover_geometry(78)
    pdf, _ = make(tmp_path, pages=78, texts=GOOD_TEXT, spine=good_spine(g))
    report = check_cover(pdf, pages=78)
    assert "spine-text-threshold" in errors(report)
    assert "spine-text-threshold" not in errors(check_cover(pdf, pages=78,
                                                           spine_text_min_pages=60))


def test_links_are_errors(tmp_path):
    pdf, _ = make(tmp_path, texts=GOOD_TEXT, link=True)
    assert "annotations" in errors(check_cover(pdf, pages=422))


def test_two_pages_is_an_error(tmp_path):
    pdf, g = make(tmp_path, texts=GOOD_TEXT)
    doc = pymupdf.open(pdf)
    doc.new_page(width=g.sheet_width_pt, height=g.sheet_height_pt)
    two = tmp_path / "two.pdf"
    doc.save(two)
    assert "page-count" in errors(check_cover(two, pages=422))


def test_odd_pages_are_padded_and_reported(tmp_path):
    pdf, _ = make(tmp_path, texts=GOOD_TEXT)
    report = check_cover(pdf, pages=421)
    assert report["geometry"]["pages"] == 422
    assert report["pages_padded_from"] == 421


def test_report_is_json(tmp_path):
    pdf, _ = make(tmp_path, texts=GOOD_TEXT)
    out = write_report(check_cover(pdf, pages=422), tmp_path / "cover-check.json")
    data = json.loads(out.read_text())
    assert data["file"] == "cover.pdf" and len(data["sha256"]) == 64
