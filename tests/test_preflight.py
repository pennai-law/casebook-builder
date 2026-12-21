"""KDP preflight (casebook/preflight.py): each check fires on a PDF broken in
exactly that way, a clean synthetic PDF passes, and the KDP volume build
passes apart from TODO-METADATA metadata."""
from pathlib import Path

import pymupdf
import pytest

from _volume_fixture import make_volume
from casebook.preflight import kdp_preflight
from casebook.volume import build_volume

FONT = Path(__file__).resolve().parent.parent / "casebook" / "fonts" / "Baskervville[wght].ttf"


def _page(doc, n, *, folio=True, text=True, size=(504, 720)):
    page = doc.new_page(width=size[0], height=size[1])
    if text:
        page.insert_text((80, 120), f"Body text on page {n}.", fontfile=str(FONT),
                         fontname="bask", fontsize=10)
    if folio:
        x = 420 if n % 2 else 72
        page.insert_text((x, 690), str(n), fontfile=str(FONT), fontname="bask", fontsize=11)
    return page


def _clean(path, pages=24, edit=None):
    doc = pymupdf.open()
    for n in range(1, pages + 1):
        _page(doc, n)
    if edit:
        edit(doc)
    doc.set_metadata({})
    doc.save(path)
    doc.close()
    return path


def _checks(findings, severity="error"):
    return {f.check for f in findings if f.severity == severity}


def test_clean_pdf_passes(tmp_path):
    assert kdp_preflight(_clean(tmp_path / "ok.pdf")) == []


def _wrong_size(doc):
    doc.delete_page(3)
    page = doc.new_page(3, width=612, height=792)
    page.insert_text((80, 120), "Letter page.", fontfile=str(FONT), fontname="bask", fontsize=10)
    page.insert_text((72, 760), "4", fontfile=str(FONT), fontname="bask", fontsize=11)


def _unembedded(doc):
    doc[2].insert_text((80, 200), "Helvetica is not embedded.", fontname="helv", fontsize=10)


def _tiny(doc):
    doc[2].insert_text((80, 200), "Six point text.", fontfile=str(FONT), fontname="bask", fontsize=6)


def _annot(doc):
    doc[2].add_text_annot((100, 100), "a comment")


def _link(doc):
    doc[2].insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(80, 110, 200, 125),
                        "uri": "https://example.com"})


def _outline(doc):
    doc.set_toc([[1, "Part 1", 1]])


def _parity(doc):
    page = doc[4]  # physical page 5, a recto, gets an even folio
    page.add_redact_annot(pymupdf.Rect(400, 670, 504, 700))
    page.apply_redactions()
    page.insert_text((420, 690), "6", fontfile=str(FONT), fontname="bask", fontsize=11)


def _low_dpi(doc):
    pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 100, 100), False)
    pix.clear_with(128)
    doc[6].insert_image(pymupdf.Rect(80, 200, 280, 400), pixmap=pix)


def _blank(doc):
    doc.delete_page(9)
    doc.new_page(9, width=504, height=720)  # physical page 10, before page 11


def _todo(doc):
    doc[0].insert_text((80, 300), "Edition: TODO-METADATA", fontfile=str(FONT),
                       fontname="bask", fontsize=10)


def _legacy_todo(doc):
    doc[0].insert_text((80, 300), "Edition: TODO-POLK", fontfile=str(FONT),
                       fontname="bask", fontsize=10)


@pytest.mark.parametrize("edit, check", [
    (_wrong_size, "page-size"),
    (_unembedded, "font-embedding"),
    (_tiny, "min-font-size"),
    (_annot, "annotations"),
    (_link, "annotations"),
    (_outline, "outline"),
    (_parity, "folio-parity"),
    (_low_dpi, "image-resolution"),
    (_blank, "blank-page"),
    (_todo, "todo-metadata"),
    (_legacy_todo, "todo-metadata"),
])
def test_preflight_flags(tmp_path, edit, check):
    findings = kdp_preflight(_clean(tmp_path / "bad.pdf", edit=edit), page_map={"openers": []})
    assert check in _checks(findings), findings


def test_preflight_flags_metadata(tmp_path):
    path = _clean(tmp_path / "meta.pdf")
    with pymupdf.open(path) as doc:
        doc.set_metadata({"title": "A title", "producer": "x"})
        doc.saveIncr()
    assert "metadata" in _checks(kdp_preflight(path))


def test_preflight_page_count(tmp_path):
    assert "page-count" in _checks(kdp_preflight(_clean(tmp_path / "short.pdf", pages=10)))
    long = kdp_preflight(_clean(tmp_path / "long.pdf", pages=552))
    assert "page-count" in _checks(long, "warning") and "page-count" not in _checks(long)


def test_blank_before_opener_allowed(tmp_path):
    path = _clean(tmp_path / "b.pdf", edit=_blank)
    assert kdp_preflight(path, page_map={"openers": [{"page": 11}]}) == []


@pytest.fixture(scope="module")
def kdp_volume(tmp_path_factory):
    root = tmp_path_factory.mktemp("kdpvol")
    code, findings, pdf = build_volume(make_volume(root), root / "out", kdp=True)
    assert code == 0, [f for f in findings if f.severity == "error"]
    return pdf


@pytest.mark.requires_typst
def test_preflight_passes_on_kdp_volume(kdp_volume):
    findings = kdp_preflight(kdp_volume)
    # a 24-page minimum is KDP's; the fixture volume is short by design
    assert _checks(findings) <= {"page-count"}, findings


@pytest.mark.requires_typst
def test_todo_metadata_blocks_kdp_preflight(tmp_path):
    code, findings, pdf = build_volume(make_volume(tmp_path, todo=True), tmp_path / "out", kdp=True)
    assert code == 0  # a draft with TODO-METADATA metadata still builds
    pre = kdp_preflight(pdf)
    assert "todo-metadata" in _checks(pre)
    assert any(f.check == "todo-metadata" for f in findings)


def test_todo_marker_neutral():
    from casebook import volume
    assert volume.TODO_MARK == "TODO-METADATA"
    assert "TODO-POLK" in volume.LEGACY_TODO_MARKS
    base = {"title": "T", "volume_label": "V", "edition": "E", "author": "A",
            "author_title": "AT", "institution": "I", "version": "v1", "isbn": "0"}
    assert volume.todo_fields(base) == []
    assert volume.todo_fields({**base, "edition": "TODO-METADATA"}) == ["edition"]
    assert volume.todo_fields({**base, "edition": "TODO-POLK"}) == ["edition"]
