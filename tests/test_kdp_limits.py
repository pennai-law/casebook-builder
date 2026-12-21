"""KDP black-ink paperback page limits by trim and paper (casebook/kdp.py),
shared by preflight, cover build and cover check."""

import pymupdf
import pytest

from casebook.kdp import page_count_problem, page_limits


@pytest.mark.parametrize("trim, paper, ok, too_many", [
    ("7x10", "white", 828, 830),
    ("7x10", "cream", 776, 778),
    ("6x9", "cream", 776, 778),
    ("8x10", "cream", 776, 778),
    ("8.5x11", "white", 590, 592),
    ("8.5x11", "cream", 550, 552),
])
def test_boundaries(trim, paper, ok, too_many):
    assert page_count_problem(ok, trim, paper) is None
    assert page_count_problem(ok - 1, trim, paper) is None       # odd, pads to `ok`
    assert page_count_problem(ok + 1, trim, paper) is not None   # pads past the limit
    assert page_count_problem(too_many, trim, paper) is not None


def test_minimum_is_checked_after_padding():
    assert page_count_problem(23, "7x10") is None   # KDP pads to 24
    assert page_count_problem(22, "7x10") is not None
    assert page_limits("7x10") == (24, 828)


def test_unknown_combination_is_an_error():
    with pytest.raises(ValueError):
        page_limits("5x8", "white")


def _blank_pdf(path, pages, width=612, height=792):
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page(width=width, height=height)
    doc.save(path)
    return path


@pytest.mark.parametrize("paper, pages, flagged", [
    ("white", 590, False), ("white", 592, True), ("cream", 550, False), ("cream", 552, True),
])
def test_preflight_page_count_uses_trim_and_paper(tmp_path, paper, pages, flagged):
    from casebook.preflight import kdp_preflight
    pdf = _blank_pdf(tmp_path / "i.pdf", pages)
    found = [f for f in kdp_preflight(pdf, {}, trim="8.5x11", paper=paper)
             if f.check == "page-count" and f.severity == "error"]
    assert bool(found) is flagged


def test_preflight_cli_takes_paper(tmp_path, capsys):
    from casebook.cli import main
    pdf = _blank_pdf(tmp_path / "i.pdf", 780, 504, 720)
    main(["preflight", str(pdf), "--trim", "7x10"])
    assert "[error] page-count" not in capsys.readouterr().out
    main(["preflight", str(pdf), "--trim", "7x10", "--paper", "cream"])
    assert "on cream paper (24-776)" in capsys.readouterr().out


@pytest.mark.parametrize("trim, paper, pages", [
    ("7x10", "cream", 777), ("8.5x11", "white", 591), ("8.5x11", "cream", 551),
])
def test_cover_check_reports_interior_pages(tmp_path, trim, paper, pages):
    from casebook.cover_check import check_cover
    pdf = _blank_pdf(tmp_path / "c.pdf", 1)
    report = check_cover(pdf, pages=pages, trim=trim, paper=paper)
    assert any(f["check"] == "interior-pages" for f in report["findings"])
    ok = check_cover(pdf, pages=pages - 1, trim=trim, paper=paper)
    assert not any(f["check"] == "interior-pages" for f in ok["findings"])
