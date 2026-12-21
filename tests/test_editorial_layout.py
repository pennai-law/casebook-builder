"""Presentation options: trim (with scaled margins), the Notes banner and
the case heading style reach the Typst template as inputs; verify_pdf and
KDP preflight read the same options."""
import json
import shutil
from pathlib import Path

import pymupdf
import pytest

from casebook.build import build_unit
from casebook.cli import main
from casebook.editorial import preset, trim_geometry
from casebook.typst.convert import court_for_citation, markdown_to_typst
from casebook.verify import body_clip

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "minimal"


@pytest.mark.parametrize("cite, court", [
    ("383 U.S. 1 (1966)", "Supreme Court of the United States"),
    ("415 F.3d 1303 (Fed. Cir. 2005) (en banc)", "United States Court of Appeals for the Federal Circuit"),
    ("1 F.2d 227 (2d Cir. 1924)", "United States Court of Appeals for the Second Circuit"),
    ("454 F.2d 1386 (C.C.P.A. 1972)", "United States Court of Customs and Patent Appeals"),
    ("217 N.Y. 382 (1916)", None),
])
def test_court_from_citation(cite, court):
    assert court_for_citation(cite) == court


def test_converter_passes_the_court():
    typ = markdown_to_typst("## Graham v. John Deere Co., 383 U.S. 1 (1966)\n\nText.", Path("."), court_line=True)
    assert 'court: "Supreme Court of the United States"' in typ
    assert "court:" not in markdown_to_typst("## Graham v. John Deere Co., 383 U.S. 1 (1966)", Path("."))


def test_body_clip_follows_the_geometry():
    assert body_clip(1) == (76, 66, 434, 654)
    g = trim_geometry("8x10")
    assert body_clip(1, g) == (g.inside, g.top, g.width - g.outside, g.height - g.bottom)
    assert body_clip(2, g) == (g.outside, g.top, g.width - g.inside, g.height - g.bottom)


def _unit_with_notes(tmp_path):
    shutil.copytree(EXAMPLE, tmp_path / "ex")
    (tmp_path / "ex" / "notes.md").write_text(
        "### Notes\n\n1. **Prior art.** Milburn treats a filed application as prior art.\n")
    manifest = tmp_path / "ex" / "minimal.yaml"
    manifest.write_text(manifest.read_text() + "  - kind: apparatus\n    path: notes.md\n"
                        "    rights: original-authored\n")
    return manifest


@pytest.fixture(scope="module")
def baker_build(tmp_path_factory):
    from conftest import require_typst
    require_typst()
    root = tmp_path_factory.mktemp("baker")
    manifest = _unit_with_notes(root)
    code, findings, pdf = build_unit(manifest, root / "out", preset="baker-torts", kdp=True)
    return code, findings, pdf


@pytest.mark.requires_typst
def test_baker_build_is_8x10_and_verified(baker_build):
    code, findings, pdf = baker_build
    assert code == 0, [f for f in findings if f.severity == "error"]
    with pymupdf.open(pdf) as doc:
        assert {(round(p.rect.width), round(p.rect.height)) for p in doc} == {(576, 720)}
        text = "\n".join(p.get_text() for p in doc)
    assert "NOTES AND QUESTIONS" in text
    assert "Supreme Court of the United States" in text
    assert "\u2026" in text
    run = json.loads((pdf.parent / "run.json").read_text())
    assert run["editorial"]["preset"] == "baker-torts"


@pytest.mark.requires_typst
def test_baker_caption_is_centered(baker_build):
    _code, _findings, pdf = baker_build
    with pymupdf.open(pdf) as doc:
        for page in doc:
            hits = page.search_for("Alexander Milburn Co. v. Davis-Bournonville Co.")
            if hits:
                g = trim_geometry("8x10")
                left, right = (g.inside, g.width - g.outside) if (page.number + 1) % 2 else (g.outside, g.width - g.inside)
                mid = (hits[0].x0 + hits[0].x1) / 2
                assert abs(mid - (left + right) / 2) < 3
                return
    pytest.fail("caption not found")


@pytest.mark.requires_typst
def test_wagner_build_keeps_the_ruled_caption_and_7x10(tmp_path):
    manifest = _unit_with_notes(tmp_path)
    code, findings, pdf = build_unit(manifest, tmp_path / "out", preset="wagner-patent")
    assert code == 0
    with pymupdf.open(pdf) as doc:
        assert (round(doc[0].rect.width), round(doc[0].rect.height)) == (504, 720)
        text = "\n".join(p.get_text() for p in doc)
    assert "NOTES\n" in text and "NOTES AND QUESTIONS" not in text
    assert "Supreme Court of the United States" not in text


@pytest.mark.requires_typst
def test_preflight_accepts_the_configured_trim(baker_build, capsys):
    from casebook.preflight import kdp_preflight
    _code, _findings, pdf = baker_build
    sizes = [f for f in kdp_preflight(pdf, trim="8x10") if f.check == "page-size"]
    assert sizes == []
    assert [f for f in kdp_preflight(pdf) if f.check == "page-size"]  # 7 x 10 by default
    main(["preflight", str(pdf), "--trim", "8x10"])
    assert "page-size" not in capsys.readouterr().out


@pytest.mark.requires_typst
def test_cli_preset_flag(tmp_path):
    manifest = _unit_with_notes(tmp_path)
    assert main(["build", str(manifest), "--out", str(tmp_path / "o"), "--preset", "baker-torts"]) == 0
    with pymupdf.open(tmp_path / "o" / "minimal.pdf") as doc:
        assert round(doc[0].rect.width) == 576
    with pytest.raises(SystemExit):
        main(["build", str(manifest), "--out", str(tmp_path / "o2"), "--preset", "nope"])


@pytest.mark.requires_typst
def test_baker_volume_at_8x10_verifies_and_locates(tmp_path):
    from _volume_fixture import make_volume
    from casebook.volume import build_volume, locate
    manifest = make_volume(tmp_path, part0_paragraphs=1, part1_paragraphs=8, apparatus=True)
    code, findings, pdf = build_volume(manifest, tmp_path / "out", kdp=True, preset="baker-torts")
    assert code == 0, [f for f in findings if f.severity == "error"]
    with pymupdf.open(pdf) as doc:
        assert {(round(p.rect.width), round(p.rect.height)) for p in doc} == {(576, 720)}
    page_map = json.loads((pdf.parent / "page-map.json").read_text())
    assert page_map["trim"] == "8x10"
    preflight = json.loads((pdf.parent / "preflight.json").read_text())
    assert not [f for f in preflight["findings"] if f["check"] == "page-size"]
    hit = locate(pdf.parent / "page-map.json", "../apparatus/p1-intro.md",
                 "Filler 31.2: The court considered")
    assert hit["page"] >= 1
    run = json.loads((pdf.parent / "run.json").read_text())
    assert run["editorial"]["preset"] == "baker-torts"
