import pytest
from casebook.reporters import parse_citation, UnknownReporter

CASES = [
    ("383 U.S. 1", "us", 383, 1),
    ("550 U.S. 398", "us", 550, 398),
    ("52 U.S. (11 How.) 248", "us", 52, 248),
    ("383 F.2d 1", "f2d", 383, 1),
    ("545 F.3d 943", "f3d", 545, 943),
    ("32 F.4th 1161", "f4th", 32, 1161),
    ("9 F. Supp. 2d 1116", "f-supp-2d", 9, 1116),
]


@pytest.mark.parametrize("text,reporter,volume,page", CASES)
def test_parses_known_reporters(text, reporter, volume, page):
    cite = parse_citation(text)
    assert (cite.reporter, cite.volume, cite.page) == (reporter, volume, page)


def test_tolerates_surrounding_whitespace_and_trailing_year():
    cite = parse_citation("  550 U.S. 398 (2007)  ")
    assert (cite.reporter, cite.volume, cite.page) == ("us", 550, 398)


def test_unknown_reporter_raises_with_helpful_message():
    with pytest.raises(UnknownReporter) as exc:
        parse_citation("12 Blah. 34")
    assert "Blah" in str(exc.value)
