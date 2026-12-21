"""`casebook cover`: building, checking and writing a wrap with Typst."""

import json
from pathlib import Path

import pymupdf
import pytest
import yaml

from casebook.cli import main
from casebook.cover import CoverError, build_cover, cover_geometry

pytestmark = pytest.mark.requires_typst

VOLUME = {
    "id": "volume-1", "title": "Patent Law & Policy",
    "volume_label": "Volume I — Patentability", "edition": "Spring 2027 Edition",
    "author": "R. Polk Wagner", "author_title": "Professor",
    "institution": "University of Pennsylvania Carey Law School", "version": "v1",
    "license": "LICENSE.md", "sources_component_suffix": "-sources.md",
    "parts": ["part01.yaml"],
    "cover": {
        "title": ["Patent Law", "& Policy"],
        "series": {"label": "Penn Carey Law Course Companion",
                   "other_volumes": ["Volume II — Enforcement"]},
        "back_text": "Volume I examines *patentability*.\n\nA second paragraph.",
        "author_bio": "R. Polk Wagner teaches patent law.",
    },
}
ART = ('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100" viewBox="0 0 200 100">'
       '<rect x="5" y="5" width="190" height="90" fill="none" stroke="#d5b986" stroke-width="2"/>'
       '</svg>')


def manifest(tmp_path: Path, **cover) -> Path:
    data = json.loads(json.dumps(VOLUME))
    data["cover"].update(cover)
    path = tmp_path / "volume-1.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True))
    return path


def page_text(pdf: Path) -> str:
    with pymupdf.open(pdf) as doc:
        return doc[0].get_text()


def test_build_writes_checked_cover_preview_and_report(tmp_path):
    out = tmp_path / "out"
    report = build_cover(manifest(tmp_path), out, pages=422)
    assert report["passed"], report["findings"]
    for name in ("cover.pdf", "cover-preview.png", "cover-check.json"):
        assert (out / name).is_file()
    assert json.loads((out / "cover-check.json").read_text())["passed"]
    with pymupdf.open(out / "cover.pdf") as doc:
        assert len(doc) == 1
        assert doc[0].rect.width == pytest.approx(1094.42, abs=0.01)
        assert doc[0].rect.height == pytest.approx(738, abs=0.01)
        assert not any(v for k, v in doc.metadata.items() if k not in ("format", "encryption"))
    text = page_text(out / "cover.pdf")
    for phrase in ("Patent Law", "& Policy", "R. Polk Wagner", "Patentability",
                   "PENN CAREY LAW COURSE COMPANION", "SPRING 2027 EDITION",
                   "Volume II — Enforcement", "Created by the Penn Carey Law AI Project",
                   "pennai.law/casebook", "patentability", "A second paragraph."):
        assert phrase in text, phrase
    assert report["measured"]["spine_text_spans"] >= 4
    assert report["measured"]["spine_text_min_fold_clearance_in"] >= 0.125
    assert pymupdf.Pixmap(str(out / "cover-preview.png")).width == pytest.approx(
        1094.42 / 72 * 100, abs=2)


def test_odd_page_count_is_padded_and_noted(tmp_path):
    report = build_cover(manifest(tmp_path), tmp_path / "out", pages=433)
    assert report["geometry"]["pages"] == 434
    assert report["geometry"]["spine_in"] == pytest.approx(0.977368)
    assert any("434" in note and "433" in note for note in report["notes"])


@pytest.mark.parametrize("trim", ["8x10", "6x9", "8.5x11"])
def test_other_trims(tmp_path, trim):
    report = build_cover(manifest(tmp_path, trim=trim), tmp_path / "out", pages=300)
    g = cover_geometry(300, trim=trim)
    assert report["passed"], report["findings"]
    assert report["measured"]["page_size_pt"] == pytest.approx(
        [g.sheet_width_pt, g.sheet_height_pt], abs=0.01)


def test_front_art_and_caption(tmp_path):
    (tmp_path / "art.svg").write_text(ART)
    out = tmp_path / "out"
    report = build_cover(manifest(tmp_path, front_art={"path": "art.svg",
                                                       "caption": "An original drawing"}),
                         out, pages=300)
    assert report["passed"], report["findings"]
    assert "AN ORIGINAL DRAWING" in page_text(out / "cover.pdf")


def test_no_spine_text_below_the_page_minimum(tmp_path):
    report = build_cover(manifest(tmp_path), tmp_path / "out", pages=60)
    assert report["passed"], report["findings"]
    assert report["measured"]["spine_text_spans"] == 0
    assert any("below the 80-page minimum" in note for note in report["notes"])


def test_narrow_spine_still_passes(tmp_path):
    # 100 white pages: a 0.225 in spine. Text shrinks or is left off; the
    # cover never breaks the fold clearance.
    report = build_cover(manifest(tmp_path), tmp_path / "out", pages=100)
    assert report["passed"], report["findings"]


def test_credit_false_leaves_off_the_mark(tmp_path):
    path = manifest(tmp_path)
    data = yaml.safe_load(path.read_text())
    data["credit"] = False
    path.write_text(yaml.safe_dump(data, allow_unicode=True))
    build_cover(path, tmp_path / "out", pages=300)
    assert "Casebook Builder" not in page_text(tmp_path / "out" / "cover.pdf")


def test_overlong_back_text_fails_clearly(tmp_path):
    long = "\n\n".join(["A long paragraph of back-cover copy that goes on and on. " * 6] * 6)
    with pytest.raises(Exception, match="back-cover text is too long"):
        build_cover(manifest(tmp_path, back_text=long), tmp_path / "out", pages=300)


def test_cli_cover_with_pages(tmp_path, capsys):
    out = tmp_path / "out"
    assert main(["cover", str(manifest(tmp_path)), "--pages", "421", "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "422" in printed and "blank page" in printed
    assert "spine 0.950344 in" in printed
    assert (out / "cover.pdf").is_file()


def test_cli_cover_from_pdf(tmp_path, capsys):
    interior = tmp_path / "interior.pdf"
    doc = pymupdf.open()
    for _ in range(301):
        doc.new_page(width=504, height=720)
    doc.save(interior)
    out = tmp_path / "out"
    assert main(["cover", str(manifest(tmp_path)), "--from-pdf", str(interior),
                 "--out", str(out), "--paper", "cream"]) == 0
    report = json.loads((out / "cover-check.json").read_text())
    assert report["geometry"]["pages"] == 302 and report["geometry"]["paper"] == "cream"


def test_cli_check_only(tmp_path, capsys):
    out = tmp_path / "out"
    build_cover(manifest(tmp_path), out, pages=422)
    report_path = tmp_path / "check.json"
    assert main(["cover", "--check", str(out / "cover.pdf"), "--pages", "422",
                 "--trim", "7x10", "--paper", "white", "--report", str(report_path)]) == 0
    assert json.loads(report_path.read_text())["passed"]
    # The same PDF checked against the wrong page count fails.
    assert main(["cover", "--check", str(out / "cover.pdf"), "--pages", "300"]) == 1


def test_cli_cover_failure_exits_nonzero(tmp_path, capsys):
    long = "\n\n".join(["A long paragraph of back-cover copy that goes on and on. " * 6] * 6)
    assert main(["cover", str(manifest(tmp_path, back_text=long)), "--pages", "300",
                 "--out", str(tmp_path / "out")]) == 1
    assert "too long" in capsys.readouterr().out


def test_cover_error_on_bad_trim(tmp_path):
    with pytest.raises(CoverError):
        build_cover(manifest(tmp_path), tmp_path / "out", pages=300, trim="5x8")


def test_minimal_example_cover(tmp_path):
    example = Path(__file__).resolve().parent.parent / "examples" / "minimal" / "minimal.yaml"
    out = tmp_path / "out"
    assert main(["cover", str(example), "--pages", "24", "--out", str(out)]) == 0
    report = json.loads((out / "cover-check.json").read_text())
    assert report["passed"] and report["measured"]["spine_text_spans"] == 0
    assert "Two Supreme Court Patent Opinions" in page_text(out / "cover.pdf")


# ---------------------------------------------------- page range (KDP 24-828)

@pytest.mark.parametrize("pages", [8, 22, 829])
def test_cover_rejects_a_page_count_kdp_cannot_print(tmp_path, pages, capsys):
    with pytest.raises(CoverError, match="outside KDP's paperback range"):
        build_cover(manifest(tmp_path), tmp_path / "out", pages=pages)
    assert main(["cover", str(manifest(tmp_path)), "--pages", str(pages),
                 "--out", str(tmp_path / "cli")]) == 1
    assert "24-828" in capsys.readouterr().out
    assert not (tmp_path / "cli" / "cover.pdf").exists()


# ------------------------------------------------- trim from the interior PDF

def _interior(path: Path, pages: int, width: float, height: float) -> Path:
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page(width=width, height=height)
    doc.save(path)
    return path


def test_from_pdf_uses_the_interior_trim(tmp_path):
    interior = _interior(tmp_path / "interior.pdf", 300, 576, 720)   # 8 x 10
    out = tmp_path / "out"
    assert main(["cover", str(manifest(tmp_path)), "--from-pdf", str(interior),
                 "--out", str(out)]) == 0
    report = json.loads((out / "cover-check.json").read_text())
    assert report["geometry"]["trim"] == "8x10"
    with pymupdf.open(out / "cover.pdf") as doc:
        expected = cover_geometry(300, trim="8x10")
        assert abs(doc[0].rect.width - expected.sheet_width_pt) < 0.5


def test_from_pdf_conflicting_trim_flag_is_an_error(tmp_path, capsys):
    interior = _interior(tmp_path / "interior.pdf", 300, 576, 720)
    assert main(["cover", str(manifest(tmp_path)), "--from-pdf", str(interior),
                 "--trim", "7x10", "--out", str(tmp_path / "out")]) == 1
    assert "conflicts with the interior PDF" in capsys.readouterr().out


def test_from_pdf_conflicting_cover_trim_is_an_error(tmp_path):
    from casebook.cover import trim_from_pdf
    interior = _interior(tmp_path / "interior.pdf", 300, 576, 720)
    with pytest.raises(CoverError, match="cover.trim 7x10 conflicts"):
        build_cover(manifest(tmp_path, trim="7x10"), tmp_path / "out", pages=300,
                    interior_trim=trim_from_pdf(interior))


def test_trim_from_pdf_rejects_unsupported_and_mixed_sizes(tmp_path):
    from casebook.cover import trim_from_pdf
    with pytest.raises(CoverError, match="matches no supported trim"):
        trim_from_pdf(_interior(tmp_path / "a4.pdf", 30, 595, 842))
    doc = pymupdf.open()
    doc.new_page(width=504, height=720)
    doc.new_page(width=576, height=720)
    doc.save(tmp_path / "mixed.pdf")
    with pytest.raises(CoverError, match="mixes page sizes"):
        trim_from_pdf(tmp_path / "mixed.pdf")


# ------------------------------------------ a failed check never overwrites

def _failing(tmp_path):
    """A cover that compiles but fails the check (the series list runs out of
    the live area), so the failure comes after the render."""
    others = [f"Volume {n} — A Long Subtitle For The Series" for n in range(2, 9)]
    return manifest(tmp_path, series={"label": "Series", "other_volumes": others})


def test_failed_check_keeps_the_previous_cover_and_marks_the_attempt(tmp_path):
    out = tmp_path / "out"
    build_cover(manifest(tmp_path), out, pages=300)
    good = (out / "cover.pdf").read_bytes()
    good_preview = (out / "cover-preview.png").read_bytes()
    good_report = (out / "cover-check.json").read_text()
    with pytest.raises(CoverError, match="cover.failed.pdf"):
        build_cover(_failing(tmp_path), out, pages=300)
    assert (out / "cover.pdf").read_bytes() == good
    assert (out / "cover-preview.png").read_bytes() == good_preview
    assert (out / "cover-check.json").read_text() == good_report
    assert (out / "cover.failed.pdf").is_file()
    assert (out / "cover-preview.failed.png").is_file()
    assert not json.loads((out / "cover-check.failed.json").read_text())["passed"]
    # A later passing build clears the failed attempt.
    build_cover(manifest(tmp_path), out, pages=300)
    assert not (out / "cover.failed.pdf").exists()
    assert not (out / "cover-check.failed.json").exists()


def test_failed_first_build_writes_no_upload_file(tmp_path):
    out = tmp_path / "out"
    with pytest.raises(CoverError):
        build_cover(_failing(tmp_path), out, pages=300)
    assert not (out / "cover.pdf").exists()
    assert not (out / "cover-preview.png").exists()
    assert not (out / "cover-check.json").exists()
    assert (out / "cover.failed.pdf").is_file()


def test_credit_show_url_false_leaves_the_url_off_the_cover(tmp_path):
    path = manifest(tmp_path)
    data = yaml.safe_load(path.read_text())
    data["credit"] = {"show_url": False}
    path.write_text(yaml.safe_dump(data, allow_unicode=True))
    report = build_cover(path, tmp_path / "out", pages=300)
    assert report["passed"], report["findings"]
    text = page_text(tmp_path / "out" / "cover.pdf")
    assert "Casebook Builder" in text
    assert "pennai.law/casebook" not in text


def test_cover_mark_prints_the_url_by_default(tmp_path):
    build_cover(manifest(tmp_path), tmp_path / "out", pages=300)
    assert "pennai.law/casebook" in page_text(tmp_path / "out" / "cover.pdf")


@pytest.mark.parametrize("trim, paper, ok, bad", [
    ("7x10", "cream", 776, 777), ("8.5x11", "white", 590, 591), ("8.5x11", "cream", 550, 551),
])
def test_cover_build_limit_depends_on_trim_and_paper(tmp_path, trim, paper, ok, bad):
    with pytest.raises(CoverError, match=f"{trim} on {paper} paper"):
        build_cover(manifest(tmp_path), tmp_path / "bad", pages=bad, trim=trim, paper=paper)
    report = build_cover(manifest(tmp_path), tmp_path / "ok", pages=ok, trim=trim, paper=paper)
    assert report["passed"], report["findings"]


def _report_matches_its_file(out, report_name):
    import hashlib
    report = json.loads((out / report_name).read_text())
    named = out / report["file"]
    assert named.is_file()
    assert hashlib.sha256(named.read_bytes()).hexdigest() == report["sha256"]
    return report


def test_cover_reports_name_the_file_they_describe(tmp_path):
    out = tmp_path / "out"
    build_cover(manifest(tmp_path), out, pages=300)
    assert _report_matches_its_file(out, "cover-check.json")["file"] == "cover.pdf"
    with pytest.raises(CoverError):
        build_cover(_failing(tmp_path), out, pages=300)
    failed = _report_matches_its_file(out, "cover-check.failed.json")
    assert failed["file"] == "cover.failed.pdf" and not failed["passed"]
    _report_matches_its_file(out, "cover-check.json")   # the passing pair is intact
