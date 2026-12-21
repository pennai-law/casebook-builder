"""Shared pure helpers kept when the legacy ReportLab renderer was removed:
the heading splits the verifier relies on, and emphasis pairing."""

import pytest

from casebook.headings import split_case_heading, split_part_heading
from casebook.inline import pair_emphasis



@pytest.mark.parametrize(
    "heading, name, cite",
    [
        (
            "Hotchkiss v. Greenwood, 52 U.S. (11 How.) 248 (1851)",
            "Hotchkiss v. Greenwood",
            "52 U.S. (11 How.) 248 (1851)",
        ),
        (
            "Automotive Technologies International, Inc. v. BMW of North America, Inc., "
            "501 F.3d 1274 (Fed. Cir. 2007)",
            "Automotive Technologies International, Inc. v. BMW of North America, Inc.",
            "501 F.3d 1274 (Fed. Cir. 2007)",
        ),
        (
            "Apple Inc. v. Samsung Electronics Co., 839 F.3d 1034 (Fed. Cir. 2016) (en banc)",
            "Apple Inc. v. Samsung Electronics Co.",
            "839 F.3d 1034 (Fed. Cir. 2016) (en banc)",
        ),
        (
            "Chemours Co. FC, LLC v. Daikin Industries, Ltd., 4 F.4th 1370 (Fed. Cir. 2021)",
            "Chemours Co. FC, LLC v. Daikin Industries, Ltd.",
            "4 F.4th 1370 (Fed. Cir. 2021)",
        ),
        (
            "Consolidated Electric Light Co. v. McKeesport Light Co. (The Incandescent "
            "Lamp Patent), 159 U.S. 465 (1895)",
            "Consolidated Electric Light Co. v. McKeesport Light Co. (The Incandescent Lamp Patent)",
            "159 U.S. 465 (1895)",
        ),
    ],
)
def test_case_heading_splits_at_the_citation(heading, name, cite):
    assert split_case_heading(heading) == (name, cite)


@pytest.mark.parametrize(
    "heading",
    ["Exercise 4", "Why patent law requires nonobviousness", "The *Graham* framework",
     "Notes on 35 U.S.C. § 103"],
)
def test_heading_without_a_citation_is_not_a_case(heading):
    assert split_case_heading(heading) is None



def test_part_heading_splits():
    assert split_part_heading("Part 4 — Nonobviousness") == ("4", "Nonobviousness")
    assert split_part_heading("4.3 The PHOSITA") is None


def test_star_pagination_is_not_consumed_as_emphasis():
    text = "The opinion continues at *4 and again at *12 of the reporter."
    out = pair_emphasis(text, "*", "i")
    assert out == text
    assert "<i>" not in out


def test_bracketed_star_footnote_marker_is_not_consumed_as_emphasis():
    text = "Decided February 21, 1966.[*]"
    out = pair_emphasis(text, "*", "i")
    assert out == text
    assert "<i>" not in out


def test_legitimate_italics_still_render():
    assert pair_emphasis("*Graham* v. John Deere Co.", "*", "i") == (
        "<i>Graham</i> v. John Deere Co."
    )
    assert pair_emphasis("*id.* at 17.", "*", "i") == "<i>id.</i> at 17."
    assert pair_emphasis("*see* Smith v. Jones.", "*", "i") == "<i>see</i> Smith v. Jones."


def test_bold_still_renders():
    assert pair_emphasis("**Held.**", "**", "b") == "<b>Held.</b>"


def test_star_pagination_and_italics_on_the_same_line_both_behave():
    text = "This holds true, *see id.* at *16, notwithstanding the dissent."
    out = pair_emphasis(text, "*", "i")
    assert out == "This holds true, <i>see id.</i> at *16, notwithstanding the dissent."


def test_unbalanced_emphasis_still_degrades_instead_of_pairing():
    # A lone, genuinely-unbalanced delimiter (odd count after exclusions)
    # is truncated to the leading balanced pairs rather than raising.
    text = "*a* stray *b"
    out = pair_emphasis(text, "*", "i")
    assert out == "<i>a</i> stray *b"
