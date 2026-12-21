"""KDP paperback cover-wrap geometry (casebook/cover.py)."""

import pytest

from casebook.cover import (
    BARCODE_IN, BLEED_IN, SAFE_IN, CoverError, cover_geometry, padded_page_count,
)


def test_regression_volume_one_matches_the_approved_cover():
    g = cover_geometry(422, trim="7x10", paper="white")
    assert g.spine_in == pytest.approx(0.950344, abs=1e-9)
    assert g.sheet_width_pt == pytest.approx(1094.42, abs=0.01)
    assert g.sheet_height_pt == pytest.approx(738, abs=1e-9)


def test_regression_volume_two_matches_the_approved_cover():
    g = cover_geometry(434, trim="7x10", paper="white")
    assert g.spine_in == pytest.approx(0.977368, abs=1e-9)
    assert g.sheet_width_pt == pytest.approx(1096.37, abs=0.01)
    assert g.sheet_height_pt == pytest.approx(738, abs=1e-9)


def test_cream_paper_is_thicker():
    assert cover_geometry(400, paper="cream").spine_in == pytest.approx(1.0)


@pytest.mark.parametrize("trim,w,h", [("7x10", 7, 10), ("8x10", 8, 10),
                                      ("6x9", 6, 9), ("8.5x11", 8.5, 11)])
def test_supported_trims(trim, w, h):
    g = cover_geometry(200, trim=trim)
    assert g.sheet_width_in == pytest.approx(2 * w + 200 * 0.002252 + 2 * BLEED_IN)
    assert g.sheet_height_in == pytest.approx(h + 2 * BLEED_IN)


def test_unknown_trim_and_paper_are_errors():
    with pytest.raises(CoverError):
        cover_geometry(200, trim="5x8")
    with pytest.raises(CoverError):
        cover_geometry(200, paper="glossy")


def test_odd_page_count_is_padded_like_kdp():
    assert padded_page_count(421) == (422, True)
    assert padded_page_count(422) == (422, False)
    with pytest.raises(CoverError):
        cover_geometry(421)


def test_panel_positions_and_barcode_reserve():
    g = cover_geometry(422)
    assert g.spine_left_pt == pytest.approx(9 + 504)
    assert g.spine_right_pt == pytest.approx(513 + 0.950344 * 72)
    assert g.front_left_pt == pytest.approx(g.spine_right_pt)
    x0, y0, x1, y1 = g.barcode_rect_pt
    assert x1 == pytest.approx(g.spine_left_pt - SAFE_IN * 72)
    assert y1 == pytest.approx(9 + 720 - SAFE_IN * 72)
    assert (x1 - x0, y1 - y0) == pytest.approx((BARCODE_IN[0] * 72, BARCODE_IN[1] * 72))


def test_spine_text_threshold_is_configurable():
    assert cover_geometry(80).spine_text_allowed
    assert not cover_geometry(78).spine_text_allowed
    assert cover_geometry(78, spine_text_min_pages=60).spine_text_allowed
