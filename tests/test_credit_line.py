"""The engine credit line at the foot of the copyright page: printed by
default with a small icon, off with `credit: false`, and customizable."""
import json

import pymupdf
import pytest
import yaml

from _volume_fixture import make_volume
from casebook.volume import (CREDIT_ICON, DEFAULT_CREDIT_TEXT, DEFAULT_CREDIT_URL,
                             VolumeError, build_volume, load_volume)

COPYRIGHT = 3  # page iv, the verso after the title page


def _build(root, credit="absent", kdp=False):
    manifest = make_volume(root, part0_paragraphs=1)
    if credit != "absent":
        data = yaml.safe_load(manifest.read_text())
        data["credit"] = credit
        manifest.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
    code, findings, pdf = build_volume(manifest, root / "out", kdp=kdp)
    assert code == 0, [f.message for f in findings if f.severity == "error"]
    return pdf


def _copyright(pdf):
    with pymupdf.open(pdf) as doc:
        page = doc[COPYRIGHT]
        return (" ".join(page.get_text().split()), page.get_links(),
                len(page.get_drawings()))


def test_credit_defaults():
    assert DEFAULT_CREDIT_TEXT == "Created by the Penn Carey Law AI Project Casebook Builder"
    assert DEFAULT_CREDIT_URL == "https://pennai.law/casebook"
    assert CREDIT_ICON.name == "casebook-builder-icon-mono.svg" and CREDIT_ICON.exists()


def test_credit_schema(tmp_path):
    manifest = make_volume(tmp_path, part0_paragraphs=1)
    data = yaml.safe_load(manifest.read_text())
    for good in (False, {}, {"text": "Made here", "icon": False, "show_url": False,
                             "colophon_mark": False, "url": "https://example.org/"}):
        manifest.write_text(yaml.safe_dump({**data, "credit": good}))
        load_volume(manifest)
    for bad in (True, {"text": ""}, {"colour": "red"}, "yes", {"show_url": "no"},
                {"colophon_mark": 1}):
        manifest.write_text(yaml.safe_dump({**data, "credit": bad}))
        with pytest.raises(VolumeError):
            load_volume(manifest)


@pytest.mark.requires_typst
def test_default_credit_printed(tmp_path):
    with_credit = _build(tmp_path / "on")
    without = _build(tmp_path / "off", credit=False)
    text, links, drawings = _copyright(with_credit)
    assert DEFAULT_CREDIT_TEXT + " \u00b7 pennai.law/casebook" in text
    # the credit sits at the foot: last thing on the page
    assert text.rstrip().endswith("pennai.law/casebook")
    # the digital edition links it
    assert any(link.get("uri") == DEFAULT_CREDIT_URL for link in links)
    # the icon is drawn (vector paths) beside it
    assert drawings > _copyright(without)[2]
    # front matter pagination is unchanged: same body start, same page count
    on_map = json.loads((with_credit.parent / "page-map.json").read_text())
    off_map = json.loads((without.parent / "page-map.json").read_text())
    assert on_map["body_start"] == off_map["body_start"]
    with pymupdf.open(with_credit) as a, pymupdf.open(without) as b:
        assert a.page_count == b.page_count


@pytest.mark.requires_typst
def test_credit_false_omits(tmp_path):
    text, links, _ = _copyright(_build(tmp_path, credit=False))
    assert "Casebook Builder" not in text
    assert not any(link.get("uri") == DEFAULT_CREDIT_URL for link in links)


@pytest.mark.requires_typst
def test_credit_custom_text(tmp_path):
    pdf = _build(tmp_path / "custom", credit={"text": "Set with the Casebook Builder engine",
                                              "icon": False})
    text, _, drawings = _copyright(pdf)
    assert "Set with the Casebook Builder engine" in text
    assert DEFAULT_CREDIT_TEXT not in text
    assert drawings == _copyright(_build(tmp_path / "off", credit=False))[2]
    assert "casebook-builder-icon" not in (pdf.parent / "vol-test.typ").read_text()


@pytest.mark.requires_typst
def test_kdp_build_prints_credit_without_link(tmp_path):
    text, links, _ = _copyright(_build(tmp_path, kdp=True))
    assert DEFAULT_CREDIT_TEXT + " \u00b7 pennai.law/casebook" in text
    assert links == []


@pytest.mark.requires_typst
def test_show_url_false_omits_the_url(tmp_path):
    text, links, _ = _copyright(_build(tmp_path, credit={"show_url": False}))
    assert text.rstrip().endswith(DEFAULT_CREDIT_TEXT)
    assert "pennai.law" not in text
    assert any(link.get("uri") == DEFAULT_CREDIT_URL for link in links)


@pytest.mark.requires_typst
def test_custom_url_is_displayed_and_linked(tmp_path):
    text, links, _ = _copyright(_build(tmp_path, credit={"url": "https://example.org/books/"}))
    assert DEFAULT_CREDIT_TEXT + " \u00b7 example.org/books" in text
    assert "pennai.law" not in text
    assert any(link.get("uri") == "https://example.org/books/" for link in links)


# ---- the colophon lockup -------------------------------------------------------

def _colophon_build(root, credit="absent", kdp=False):
    manifest = make_volume(root, part0_paragraphs=1, colophon=True)
    if credit != "absent":
        data = yaml.safe_load(manifest.read_text())
        data["credit"] = credit
        manifest.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
    code, findings, pdf = build_volume(manifest, root / "out", kdp=kdp)
    assert code == 0, [f.message for f in findings if f.severity == "error"]
    return pdf


def _colophon_page(pdf):
    with pymupdf.open(pdf) as doc:
        for page in doc:
            if "Colophon" in page.get_text() or "COLOPHON" in page.get_text():
                return page.number, " ".join(page.get_text().split()), page.get_links()
    raise AssertionError("no colophon page")


LOCKUP = "Created by the Penn Carey Law AI Project Casebook Builder \u00b7 pennai.law/casebook"


@pytest.mark.requires_typst
def test_colophon_lockup_by_default(tmp_path):
    pdf = _colophon_build(tmp_path)
    number, text, links = _colophon_page(pdf)
    assert text.endswith(LOCKUP)
    assert any(link.get("uri") == DEFAULT_CREDIT_URL for link in links)
    with pymupdf.open(pdf) as doc:
        page = doc[number]
        icons = [i for i in page.get_image_info()] + [d for d in page.get_drawings()]
        assert icons  # the mono icon
        # centred as a unit: the group's left and right gaps match
        line1 = page.search_for("Created by the Penn Carey Law AI Project")[0]
        drawn = [d["rect"] for d in page.get_drawings() if d["rect"].y0 > line1.y0 - 80]
        left = min(r.x0 for r in drawn)
        right = max(line1.x1, page.search_for("pennai.law/casebook")[-1].x1)
        body_mid = (76 + 504 - 70) / 2 if (number + 1) % 2 else (70 + 504 - 76) / 2
        assert abs((left + right) / 2 - body_mid) < 4


@pytest.mark.requires_typst
def test_colophon_lockup_kdp_has_no_link(tmp_path):
    _number, text, links = _colophon_page(_colophon_build(tmp_path, kdp=True))
    assert text.endswith(LOCKUP) and links == []


@pytest.mark.requires_typst
def test_colophon_mark_false_omits_the_lockup(tmp_path):
    _number, text, _ = _colophon_page(_colophon_build(tmp_path, credit={"colophon_mark": False}))
    assert "Casebook Builder" not in text


@pytest.mark.requires_typst
def test_credit_false_omits_the_lockup(tmp_path):
    _number, text, _ = _colophon_page(_colophon_build(tmp_path, credit=False))
    assert "Casebook Builder" not in text
