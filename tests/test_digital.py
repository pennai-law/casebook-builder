"""The digital edition (`build-volume --digital`, casebook/digital.py): the
print interior's pages and text with live links, a PDF outline and document
metadata, checked page by page against the print interior."""
import json
import re
import shutil
from pathlib import Path

import pymupdf
import pytest
import yaml

from _volume_fixture import make_volume
from casebook.cli import main
from casebook.digital import compare_page_texts, reader_url_problem
from casebook.fetch import _reader_url
from casebook.volume import _print_equivalence, build_volume

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "minimal"
MILBURN_URL = "https://www.courtlistener.com/opinion/100/alexander-milburn/"


@pytest.fixture(scope="module")
def digital(tmp_path_factory):
    root = tmp_path_factory.mktemp("digital")
    manifest = make_volume(root, part0_paragraphs=1, part1_paragraphs=8, apparatus=True,
                           colophon=True)
    code, findings, pdf = build_volume(manifest, root / "out", digital=True)
    assert code == 0, [f.message for f in findings if f.severity == "error"]
    run = json.loads((pdf.parent / "run.json").read_text())
    page_map = json.loads((pdf.parent / "page-map.json").read_text())
    return pdf, run, page_map


def _goto_links(pdf, page):
    """[(link text, target physical page)] for the internal links on `page`."""
    with pymupdf.open(pdf) as doc:
        p = doc[page - 1]
        return [(" ".join(p.get_textbox(link["from"]).split()), link["page"] + 1)
                for link in p.get_links() if link["kind"] == pymupdf.LINK_GOTO]


def _text(pdf, page):
    with pymupdf.open(pdf) as doc:
        return " ".join(doc[page - 1].get_text().split())


def test_cli_kdp_and_digital_are_exclusive(tmp_path, capsys):
    manifest = make_volume(tmp_path)
    with pytest.raises(SystemExit) as exc:
        main(["build-volume", str(manifest), "--kdp", "--digital"])
    assert exc.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


def test_build_volume_rejects_both_editions(tmp_path):
    manifest = make_volume(tmp_path)
    with pytest.raises(ValueError):
        build_volume(manifest, tmp_path / "out", kdp=True, digital=True)


@pytest.mark.requires_typst
def test_digital_run_records_the_edition_and_print_equivalence(digital):
    _pdf, run, _map = digital
    assert run["edition"] == "digital" and run["digital"] and not run["kdp"]
    eq = run["print_equivalence"]
    assert eq["identical"] and eq["digital_pages"] == eq["print_pages"] == run["pages"]
    assert eq["stripped_vs_print"]["differing_pages"] == []
    assert "preflight_passed" not in run


@pytest.mark.requires_typst
def test_outline_lists_front_matter_parts_cases_and_back_matter(digital):
    pdf, run, page_map = digital
    with pymupdf.open(pdf) as doc:
        toc = doc.get_toc()
    titles = [t for _lvl, t, _p in toc]
    for want in ("Title Page", "Copyright", "Colophon", "Summary of Contents", "Contents",
                 "Part 0. Zero Things", "Part 1. Beta Things", "1.1 The First Section",
                 "Sources and Reuse", "Table of Cases", "Index"):
        assert want in titles, (want, titles)
    case = next(row for row in toc if row[1] == "In re Zebra Widget")
    assert case[0] == 3          # Part 1 > Introduction > the case
    assert "In re Zebra Widget" in _text(pdf, case[2])
    index = next(row for row in toc if row[1] == "Index")
    assert index[2] == page_map["index"]["first_page"]
    assert run["links"]["outline_entries"] == len(toc)


@pytest.mark.requires_typst
def test_document_metadata_comes_from_the_manifest(digital):
    pdf, _run, _map = digital
    with pymupdf.open(pdf) as doc:
        meta = doc.metadata
    assert meta["title"] == "Patent Law"
    assert meta["author"] == "Polk Wagner"
    assert meta["subject"] == "Volume I: Patentability"


@pytest.mark.requires_typst
def test_contents_entries_link_to_their_headings(digital):
    pdf, _run, page_map = digital
    links = dict(_goto_links(pdf, page_map["hooks"]["contents"]))
    target = links["The First Section"]
    assert "THE FIRST SECTION" in _text(pdf, target)
    assert page_map["page_labels"][target - 1] in links  # the folio links too


@pytest.mark.requires_typst
def test_table_of_cases_and_index_pages_link_to_the_pages_they_name(digital):
    pdf, _run, page_map = digital
    toc_links = _goto_links(pdf, page_map["table_of_cases"]["first_page"])
    assert toc_links
    for text, target in toc_links:
        # a link runs from its number to the next (", " and "–" included)
        assert re.search(r"\d+", text).group() == page_map["page_labels"][target - 1]
    zebra = [p for p in range(1, page_map["pages"] + 1) if "Zebra Widget" in _text(pdf, p)]
    assert any(target in zebra for _f, target in toc_links)
    index_links = _goto_links(pdf, page_map["index"]["first_page"])
    assert index_links
    prior_art = [t for f, t in index_links
                 if re.search(r"\d+", f).group() == page_map["page_labels"][t - 1]]
    assert len(prior_art) == len(index_links)
    assert prior_art
    assert any("Filler 0.1" in _text(pdf, t) for t in prior_art)


@pytest.mark.requires_typst
def test_digital_edition_prints_no_draft_line(digital):
    pdf, _run, _map = digital
    with pymupdf.open(pdf) as doc:
        assert not any("Draft \u00b7" in page.get_text() for page in doc)


def _cases_volume(tmp_path, apparatus=None):
    shutil.copytree(EXAMPLE, tmp_path / "minimal")
    (tmp_path / "minimal" / "cases" / "raw" / "milburn.meta.json").write_text(
        json.dumps({"id": "milburn", "url": MILBURN_URL}))
    (tmp_path / "LICENSE.md").write_text("# Reuse\n\nTest license.\n")
    manifest = tmp_path / "minimal" / "volume.yaml"
    manifest.write_text(yaml.safe_dump({
        "id": "vol-cases", "title": "Cases", "volume_label": "Volume I",
        "edition": "Test Edition", "author": "A. Author", "author_title": "Professor",
        "institution": "Test School", "version": "v1", "isbn": "000",
        "license": "../LICENSE.md", "sources_component_suffix": "-sources-and-reuse.md",
        "parts": ["minimal.yaml"], **({"apparatus": apparatus} if apparatus else {})}))
    return manifest


@pytest.mark.requires_typst
def test_case_name_links_to_its_source_and_a_missing_url_is_reported(tmp_path):
    manifest = _cases_volume(tmp_path)
    code, findings, pdf = build_volume(manifest, tmp_path / "out", digital=True)
    assert code == 0, [f.message for f in findings if f.severity == "error"]
    with pymupdf.open(pdf) as doc:
        uri = [(page, link) for page in doc for link in page.get_links()
               if link["kind"] == pymupdf.LINK_URI and link["uri"] == MILBURN_URL]
        assert uri
        page, link = uri[0]
        assert "Alexander Milburn Co." in page.get_textbox(link["from"])
    assert any(f.check == "case-link" and "graver-tank" in f.message for f in findings)
    run = json.loads((pdf.parent / "run.json").read_text())
    assert run["links"]["case_source_links"] == 1
    assert run["links"]["uri_links"]["www.courtlistener.com"] == 2   # the name and its icon


def test_compare_page_texts_flags_text_and_page_count():
    same = compare_page_texts(["a", "b"], ["a", "b"])
    assert same["identical"]
    differs = compare_page_texts(["a", "b", "c"], ["a", "x", "c"])
    assert not differs["identical"] and differs["differing_pages"] == [2]
    shorter = compare_page_texts(["a", "b"], ["a"])
    assert not shorter["identical"] and not shorter["same_page_count"]


def _pdf(path, pages):
    with pymupdf.open() as doc:
        for text in pages:
            doc.new_page(width=300, height=300).insert_text((40, 60), text)
        doc.save(path)
    return path


def test_print_equivalence_fails_when_the_print_text_differs(tmp_path):
    digital_pdf = _pdf(tmp_path / "digital.pdf", ["Page one.", "Page two."])

    def compile_print(_source, dest):
        _pdf(dest, ["Page one.", "Page 2."])

    record = {}
    found = _print_equivalence(digital_pdf, tmp_path, record, "", compile_print, set())
    assert any(f.check == "print-equivalence" and f.severity == "error"
               and "on 1 page(s): 2" in f.message for f in found)
    assert record["print_equivalence"]["identical"] is False
    assert not list(tmp_path.glob(".print-equivalent*")), "temporary files are removed"


def test_print_equivalence_fails_on_page_count_and_missing_case_links(tmp_path):
    digital_pdf = _pdf(tmp_path / "digital.pdf", ["Page one.", "Page two."])

    def compile_print(_source, dest):
        _pdf(dest, ["Page one.", "Page two.", "Page three."])

    found = _print_equivalence(digital_pdf, tmp_path, {}, "", compile_print,
                               {"https://www.courtlistener.com/opinion/1/"})
    messages = [f.message for f in found if f.severity == "error"]
    assert any("2 pages, the print interior 3" in m for m in messages)
    assert any("case source URL" in m for m in messages)


def test_print_equivalence_passes_for_identical_text(tmp_path):
    digital_pdf = _pdf(tmp_path / "digital.pdf", ["Page one.", "Page two."])
    found = _print_equivalence(digital_pdf, tmp_path, {}, "",
                               lambda _s, dest: _pdf(dest, ["Page one.", "Page two."]), set())
    assert found == []


def test_reader_url_problem_flags_api_and_bare_host_urls():
    assert reader_url_problem("https://www.courtlistener.com/api/rest/v4/opinions/1/")
    assert reader_url_problem("https://static.case.law/")
    assert reader_url_problem("https://www.courtlistener.com/opinion/8168051/alice/") is None


def test_fetch_links_the_cluster_page_not_the_opinion_id():
    # Alice: opinion 8129826 sits in cluster 8168051
    cluster = {"cluster_id": 8168051, "absolute_url": "/opinion/8168051/alice-corp-v-cls-bank-intl/"}
    assert (_reader_url(cluster, {}, 8129826)
            == "https://www.courtlistener.com/opinion/8168051/alice-corp-v-cls-bank-intl/")
    assert _reader_url({"cluster_id": 8168051}, {}, 8129826) == \
        "https://www.courtlistener.com/opinion/8168051/"


GRAVER = {"url": "https://www.courtlistener.com/opinion/112437/graver-tank-mfg-co-v-linde-air-products-co/",
          "cluster_id": 112437, "case_name": "Graver Tank & Mfg. Co. v. Linde Air Products Co.",
          "citation": "339 U.S. 605", "checked": "2026-12-21"}


def _uris(pdf):
    with pymupdf.open(pdf) as doc:
        return {link["uri"] for page in doc for link in page.get_links()
                if link["kind"] == pymupdf.LINK_URI}


@pytest.mark.requires_typst
def test_case_links_ledger_takes_precedence_over_meta(tmp_path):
    """The manifest's apparatus.case_links: graver-tank (no meta file) links
    to its ledger URL; milburn (meta only) falls back to the meta url."""
    (tmp_path / "links.json").write_text(json.dumps({"graver-tank": GRAVER}))
    manifest = _cases_volume(tmp_path, apparatus={"case_links": "../links.json"})
    code, findings, pdf = build_volume(manifest, tmp_path / "out", digital=True)
    assert code == 0, [f.message for f in findings if f.severity == "error"]
    assert {GRAVER["url"], MILBURN_URL} <= _uris(pdf)
    assert not any(f.check == "case-link" for f in findings)
    run = json.loads((pdf.parent / "run.json").read_text())
    assert run["case_links_ledger"] == 1 and run["links"]["case_source_links"] == 2


@pytest.mark.requires_typst
def test_case_links_override_replaces_the_manifest_ledger(tmp_path):
    other = {**GRAVER, "url": "https://www.courtlistener.com/opinion/1/other/", "cluster_id": 1}
    milburn = {"url": "https://www.courtlistener.com/opinion/2/milburn/", "cluster_id": 2,
               "case_name": "Alexander Milburn Co. v. Davis-Bournonville Co.",
               "citation": "270 U.S. 390", "checked": "2026-12-21"}
    (tmp_path / "links.json").write_text(json.dumps({"graver-tank": other}))
    (tmp_path / "override.json").write_text(json.dumps({"graver-tank": GRAVER, "milburn": milburn}))
    manifest = _cases_volume(tmp_path, apparatus={"case_links": "../links.json"})
    code, findings, pdf = build_volume(manifest, tmp_path / "out", digital=True,
                                       case_links=tmp_path / "override.json")
    assert code == 0, [f.message for f in findings if f.severity == "error"]
    uris = _uris(pdf)
    assert {GRAVER["url"], milburn["url"]} <= uris and other["url"] not in uris
    assert MILBURN_URL not in uris


@pytest.mark.requires_typst
def test_an_invalid_case_links_ledger_fails_the_build(tmp_path):
    (tmp_path / "links.json").write_text(json.dumps(
        {"graver-tank": {**GRAVER, "url": "https://www.courtlistener.com/api/rest/v4/opinions/1/"}}))
    manifest = _cases_volume(tmp_path, apparatus={"case_links": "../links.json"})
    code, findings, _pdf = build_volume(manifest, tmp_path / "out", digital=True)
    assert code == 1
    assert any(f.check == "case-links-ledger" and f.severity == "error" for f in findings)


def test_cli_case_links_needs_digital(tmp_path, capsys):
    manifest = make_volume(tmp_path)
    with pytest.raises(SystemExit) as exc:
        main(["build-volume", str(manifest), "--kdp", "--case-links", str(tmp_path / "x.json")])
    assert exc.value.code == 2


# ---- caption link icon ----------------------------------------------------------

def _icon_drawings(page, rect):
    """Vector drawings on `page` inside `rect` (the icon is two stroked shapes)."""
    return [d for d in page.get_drawings() if rect.contains(d["rect"])]


@pytest.mark.requires_typst
def test_linked_caption_carries_an_icon_inside_its_link_in_digital_only(tmp_path):
    manifest = _cases_volume(tmp_path)
    code, findings, pdf = build_volume(manifest, tmp_path / "digital", digital=True)
    assert code == 0, [f.message for f in findings if f.severity == "error"]
    run = json.loads((pdf.parent / "run.json").read_text())
    assert run["caption_icons"] == {"count": 1, "overflow": []}   # milburn only: graver has no URL
    assert run["print_equivalence"]["identical"]
    assert not any(f.check == "caption-icon" for f in findings)
    with pymupdf.open(pdf) as doc:
        hits = [(page, link["from"]) for page in doc for link in page.get_links()
                if link["kind"] == pymupdf.LINK_URI and link["uri"] == MILBURN_URL]
        assert len(hits) == 2      # the name, and the icon after it
        page = hits[0][0]
        icon_page = page.number
        name_rect, icon_rect = sorted((r for _p, r in hits), key=lambda r: r.x0)
        assert "Milburn" in page.get_textbox(name_rect)
        assert page.get_textbox(icon_rect + (2, 0, 0, 0)).strip() == ""   # the icon is no text
        assert abs(icon_rect.x0 - name_rect.x1) < 0.5             # it continues the name's link
        icon = _icon_drawings(page, icon_rect + (-1, -1, 1, 1))
        assert len(icon) == 2
    kdp_manifest = _cases_volume(tmp_path / "k")
    code, findings, kdp_pdf = build_volume(kdp_manifest, tmp_path / "kdp", kdp=True)
    assert code == 0
    with pymupdf.open(pdf) as doc, pymupdf.open(kdp_pdf) as kdp:
        assert len(doc) == len(kdp)
        assert [p.get_text() for p in doc] == [p.get_text() for p in kdp]
        assert not _icon_drawings(kdp[icon_page], icon_rect + (-1, -1, 1, 1))
        assert not any(p.get_links() for p in kdp)


@pytest.mark.requires_typst
def test_draft_build_has_no_caption_icon(tmp_path):
    manifest = _cases_volume(tmp_path)
    code, findings, pdf = build_volume(manifest, tmp_path / "out", kdp=False)
    assert code == 0
    run = json.loads((pdf.parent / "run.json").read_text())
    assert "caption_icons" not in run
    with pymupdf.open(pdf) as doc:
        assert not any(link["kind"] == pymupdf.LINK_URI and "courtlistener" in link.get("uri", "")
                       for page in doc for link in page.get_links())
