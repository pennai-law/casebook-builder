"""Volume build (casebook/volume.py): one PDF from several unit manifests,
with roman front matter, arabic body from 1, recto part openers, blank
versos with no furniture, Sources and Reuse gathered into back matter, a
component page map, and per-part verification against page ranges."""
import json
import re

import pymupdf
import pytest

from _volume_fixture import make_volume
from casebook.volume import build_volume, load_volume, locate, VolumeError

TOP, BOTTOM, H = 66, 66, 720


@pytest.fixture(scope="module")
def odd_build(tmp_path_factory):
    """Part 0 ends on its opener page (folio 1), so a blank precedes Part 1."""
    root = tmp_path_factory.mktemp("odd")
    manifest = make_volume(root, part0_paragraphs=1)
    code, findings, pdf = build_volume(manifest, root / "out", kdp=False)
    return code, findings, pdf, root


@pytest.fixture(scope="module")
def even_build(tmp_path_factory):
    root = tmp_path_factory.mktemp("even")
    manifest = make_volume(root, part0_paragraphs=5)
    code, findings, pdf = build_volume(manifest, root / "out", kdp=False)
    return code, findings, pdf, root


def _map(pdf):
    return json.loads((pdf.parent / "page-map.json").read_text())


def _text(page):
    return page.get_text().strip()


def _band_text(page, band):
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            cy = (line["bbox"][1] + line["bbox"][3]) / 2
            text = "".join(s["text"] for s in line["spans"]).strip()
            if text and ((band == "head" and cy < TOP) or (band == "foot" and cy > H - BOTTOM)):
                out.append(text)
    return out


def _part_openers(page_map):
    return [o for o in page_map["openers"] if o["kind"] == "part"]


@pytest.mark.requires_typst
def test_build_succeeds(odd_build):
    code, findings, pdf, _ = odd_build
    assert code == 0, [f for f in findings if f.severity == "error"]
    assert pdf is not None and pdf.is_file()


@pytest.mark.requires_typst
def test_part_opens_on_recto(odd_build, even_build):
    for code, _f, pdf, _ in (odd_build, even_build):
        page_map = _map(pdf)
        openers = _part_openers(page_map)
        assert [o["label"] for o in openers] == ["0", "1"]
        for opener in openers:
            assert opener["page"] % 2 == 1
            assert int(opener["folio"]) % 2 == 1


@pytest.mark.requires_typst
def test_one_blank_when_part_ends_odd(odd_build):
    page_map = _map(odd_build[2])
    p1 = _part_openers(page_map)[1]
    assert p1["folio"] == "3"
    assert p1["page"] - 1 in page_map["blank_pages"]


@pytest.mark.requires_typst
def test_no_blank_when_part_ends_even(even_build):
    page_map = _map(even_build[2])
    p1 = _part_openers(page_map)[1]
    assert p1["folio"] == "3"
    assert p1["page"] - 1 not in page_map["blank_pages"]
    with pymupdf.open(even_build[2]) as doc:
        assert _text(doc[p1["page"] - 2])  # folio 2 carries Part 0's text


@pytest.mark.requires_typst
def test_blank_page_has_no_head_or_folio(odd_build):
    page_map = _map(odd_build[2])
    assert page_map["blank_pages"]
    with pymupdf.open(odd_build[2]) as doc:
        for p in page_map["blank_pages"]:
            page = doc[p - 1]
            assert _text(page) == "", (p, _text(page))
            assert not page.get_drawings() and not page.get_images()


@pytest.mark.requires_typst
def test_blank_pages_only_before_recto_openers(odd_build):
    page_map = _map(odd_build[2])
    recto = {o["page"] for o in page_map["openers"]}
    for p in page_map["blank_pages"]:
        assert p % 2 == 0 and p + 1 in recto


@pytest.mark.requires_typst
def test_front_matter_roman_body_arabic_from_1(odd_build):
    page_map = _map(odd_build[2])
    labels = page_map["page_labels"]
    body = page_map["body_start"]
    assert body % 2 == 1 and body > 1
    roman = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii"]
    assert body - 1 <= len(roman) and labels[:body - 1] == roman[:body - 1]
    assert labels[body - 1] == "1"
    assert all(re.fullmatch(r"\d+", label) for label in labels[body - 1:])
    # printed folios match the labels
    with pymupdf.open(odd_build[2]) as doc:
        for p in range(body + 1, len(doc) + 1):
            if p in page_map["blank_pages"] or p in {o["page"] for o in page_map["openers"]}:
                continue
            tokens = " ".join(_band_text(doc[p - 1], "head")).split()
            assert labels[p - 1] in (tokens[0], tokens[-1]), (p, tokens)
        for p in range(1, body):
            assert not _band_text(doc[p - 1], "head")


@pytest.mark.requires_typst
def test_title_and_copyright_pages(odd_build):
    with pymupdf.open(odd_build[2]) as doc:
        assert "patent law" in _text(doc[0]).lower()
        title = _text(doc[2]).lower()
        assert "volume i: patentability" in title and "polk wagner" in title
        copyright = _text(doc[3]).lower()
        assert "test license" in copyright and "000-0-00-000000-0" in copyright


@pytest.mark.requires_typst
def test_running_heads(odd_build):
    page_map = _map(odd_build[2])
    with pymupdf.open(odd_build[2]) as doc:
        p1 = _part_openers(page_map)[1]["page"]
        assert not _band_text(doc[p1 - 1], "head")         # no head on opener
        assert _band_text(doc[p1 - 1], "foot")[0] == _part_openers(page_map)[1]["folio"]
        verso = " ".join(_band_text(doc[p1], "head"))        # next page is a verso
        assert verso.endswith("Part 1. Beta Things")
        # a right-hand page of Part 1 never shows a Part 0 section
        for p in range(p1 + 1, page_map["sources"]["first_page"]):
            if p % 2 == 1 and p not in page_map["blank_pages"]:
                assert "How This Works" not in " ".join(_band_text(doc[p - 1], "head"))


@pytest.mark.requires_typst
def test_part0_gets_generated_opener(odd_build):
    page_map = _map(odd_build[2])
    p0 = _part_openers(page_map)[0]
    assert p0["page"] == page_map["body_start"] and p0["title"] == "Zero Things"
    with pymupdf.open(odd_build[2]) as doc:
        text = _text(doc[p0["page"] - 1])
        assert "Part 0" in text and "Zero Things" in text


@pytest.mark.requires_typst
def test_sources_gathered_in_back_matter(odd_build):
    page_map = _map(odd_build[2])
    sources = page_map["sources"]
    last_part = page_map["parts"][-1]
    assert sources["first_page"] > last_part["last_page"]
    assert sources["first_page"] % 2 == 1
    with pymupdf.open(odd_build[2]) as doc:
        body = " ".join(doc[p - 1].get_text() for p in range(page_map["body_start"], sources["first_page"]))
        back = " ".join(doc[p - 1].get_text() for p in range(sources["first_page"], len(doc) + 1))
    assert "sources paragraph" not in body
    assert back.index("Part 0") < back.index("Zero sources paragraph") < back.index("Part 1") \
        < back.index("One sources paragraph")
    sources_md = (odd_build[2].parent / "sources.md").read_text()
    assert "\\newpage" not in sources_md            # a single-part page break
    assert not re.search(r"(?im)^#+ sources and reuse$", sources_md.split("\n", 1)[1])
    assert "### Principal opinion sources" in sources_md
    gathered = [c for c in page_map["components"] if c["path"].endswith("-sources-and-reuse.md")]
    assert gathered and all(c["placement"] == "back-matter" for c in gathered)


@pytest.mark.requires_typst
def test_hooks_present_and_empty(odd_build):
    page_map = _map(odd_build[2])
    assert set(page_map["hooks"]) == {"summary-of-contents", "contents", "statutes",
                                      "table-of-cases", "index"}
    assert page_map["hooks"]["summary-of-contents"] < page_map["hooks"]["contents"] \
        < page_map["body_start"]


@pytest.mark.requires_typst
def test_verify_per_part_clean(odd_build):
    code, findings, pdf, _ = odd_build
    assert not [f for f in findings if f.severity == "error"]
    run = json.loads((pdf.parent / "run.json").read_text())
    assert run["status"] == "verified"
    ranges = run["verify_ranges"]
    assert [r["part"] for r in ranges] == ["p0", "p1", "sources"]
    for r in ranges:
        assert r["findings"] == 0 and r["first_page"] <= r["last_page"]


@pytest.mark.requires_typst
def test_page_map_components_and_locate(odd_build):
    page_map = _map(odd_build[2])
    comps = {c["path"]: c for c in page_map["components"]}
    intro = comps["../apparatus/p1-intro.md"]
    assert intro["page"] == _part_openers(page_map)[1]["page"]
    hit = locate(odd_build[2].parent / "page-map.json", "../apparatus/p1-intro.md",
                 "Filler 31.2: The court considered")
    assert hit["page"] >= intro["page"]
    assert hit["folio"] == page_map["page_labels"][hit["page"] - 1]
    with pymupdf.open(odd_build[2]) as doc:
        assert "Filler 31.2" in doc[hit["page"] - 1].get_text().replace("\xad", "")
    with pytest.raises(LookupError):
        locate(odd_build[2].parent / "page-map.json", "../apparatus/p1-intro.md",
               "Zero sources paragraph")


@pytest.mark.requires_typst
def test_kdp_volume_strips_links_and_reverifies(tmp_path):
    manifest = make_volume(tmp_path, part0_paragraphs=1)
    code, findings, pdf = build_volume(manifest, tmp_path / "out", kdp=True)
    assert code == 0, [f for f in findings if f.severity == "error"]
    with pymupdf.open(pdf) as doc:
        assert not doc.get_toc()
        assert not any(page.get_links() for page in doc)
        assert not any(v for k, v in doc.metadata.items() if k not in ("format", "encryption"))


@pytest.mark.requires_typst
def test_draft_line_only_in_student_edition(odd_build):
    page_map = _map(odd_build[2])
    with pymupdf.open(odd_build[2]) as doc:
        page = doc[page_map["body_start"] - 1]
        assert any(t.startswith("Draft") for t in _band_text(page, "foot"))
        assert not any(t.startswith("Draft") for t in _band_text(doc[2], "foot"))


def test_volume_schema_rejects_missing_parts(tmp_path):
    path = tmp_path / "v.yaml"
    path.write_text("id: v\ntitle: T\n")
    with pytest.raises(VolumeError):
        load_volume(path)


@pytest.mark.requires_typst
def test_template_rules_at_least_0_75pt(odd_build):
    with pymupdf.open(odd_build[2]) as doc:
        widths = [d["width"] for page in doc for d in page.get_drawings()
                  if d.get("width") is not None and d["type"] in ("s", "fs")]
    assert widths and min(widths) >= 0.75 - 1e-6


@pytest.mark.requires_typst
def test_cli_build_volume_locate_and_preflight(tmp_path, capsys):
    from casebook.cli import main
    manifest = make_volume(tmp_path, part0_paragraphs=1)
    out = tmp_path / "out"
    assert main(["build-volume", str(manifest), "--out", str(out), "--kdp"]) == 0
    printed = capsys.readouterr().out
    assert "KDP preflight: FAILED" in printed   # the fixture is under 24 pages
    page_map = out / "vol-test.page-map.json"
    assert page_map.is_file() and (out / "vol-test.pdf").is_file()
    assert main(["locate", str(page_map), "../apparatus/p1-intro.md", "Filler 30.3"]) == 0
    assert "folio" in capsys.readouterr().out
    assert main(["locate", str(page_map), "../apparatus/p1-intro.md", "not in the book"]) == 1
    assert main(["preflight", str(out / "vol-test.pdf")]) == 1
    assert "page-count" in capsys.readouterr().out


@pytest.mark.requires_typst
def test_colophon_page_follows_copyright_on_a_recto(tmp_path):
    root = tmp_path / "colophon"
    manifest = make_volume(root, part0_paragraphs=1, colophon=True)
    code, findings, pdf = build_volume(manifest, root / "out", kdp=False)
    assert code == 0, [f.message for f in findings]
    page_map = _map(pdf)
    body = page_map["body_start"]
    with pymupdf.open(pdf) as doc:
        texts = [_text(doc[p]).lower() for p in range(body - 1)]
    hits = [i + 1 for i, t in enumerate(texts) if "set in typst from markdown" in t]
    assert hits == [5], hits                 # page v: recto after the copyright verso
    assert "colophon" in texts[4]
    assert body % 2 == 1
    assert page_map["page_labels"][4] == "v"


@pytest.mark.requires_typst
def test_imprint_printed_under_isbn(tmp_path):
    import yaml
    manifest = make_volume(tmp_path, part0_paragraphs=1)
    data = yaml.safe_load(manifest.read_text())
    data["imprint"] = "Independently published"
    manifest.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
    assert load_volume(manifest)["imprint"] == "Independently published"
    code, findings, pdf = build_volume(manifest, tmp_path / "out", kdp=False)
    assert code == 0, [f.message for f in findings if f.severity == "error"]
    with pymupdf.open(pdf) as doc:
        copyright = _text(doc[3])
    assert copyright.index("000-0-00-000000-0") < copyright.index("Independently published")


@pytest.mark.requires_typst
def test_each_sources_mark_precedes_its_parts_subhead(odd_build):
    """A part's sources text spans several lines; every mark after the
    first still lands at its own part's subhead (Codex D5)."""
    typ = (odd_build[2].parent / "volume-1.typ").read_text() if (odd_build[2].parent / "volume-1.typ").exists() \
        else odd_build[2].with_suffix(".typ").read_text()
    back = typ[typ.index("#back-opener("):]
    marks = [m.end() for m in re.finditer(r'#cb-mark\("[^"]+"\)', back)]
    heads = [back.index("Part 0 — Zero Things"), back.index("Part 1 — Beta Things")]
    assert len(marks) >= 2
    for mark_end, head in zip(marks[:2], heads):
        between = back[mark_end:head]
        assert "sources paragraph" not in between and "#list(" not in between
