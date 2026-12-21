"""Opinion headings that arrive as plain paragraphs (IV. Conclusion, B,
DISCUSSION, (a) Public Use, 3) keep with what follows, so none is left
alone at the foot of a page. The court's text prints unchanged."""
import re
import shutil

import pymupdf
import pytest

from casebook.typst.convert import is_bare_heading, loc_sentinel, markdown_to_typst
from casebook.typst.render import BOOK_TEMPLATE
from casebook.typst.toolchain import compile_typst
from pathlib import Path

CASE = "## A v. B, 1 U.S. 1 (1900)\n\n"


@pytest.mark.parametrize("s", ["IV. Conclusion", "BACKGROUND", "B", "DISCUSSION", "A.",
                               "III", "(a) Public Use", "A", "3", "C", "II.", "12.",
                               "A. Common Sense", "1. The Objective Indicia",
                               "1. § 102(b) on sale and public use bars"])
def test_bare_headings_recognized(s):
    assert is_bare_heading(s)
    assert is_bare_heading(loc_sentinel(2) + s)


@pytest.mark.parametrize("s", ["The court held that the patent was invalid.",
                               "A patent may not be obtained.", "Affirmed.",
                               "I think the majority is wrong about this.",
                               "U.S. 1", "See id.", "In re Wands, 858 F.2d 731.",
                               "1. § 102(b) applies to the claim.",
                               "1. § 102(b) requires the court to consider the entire record",
                               "1. § Just a stray symbol"])
def test_prose_is_not_a_heading(s):
    assert not is_bare_heading(s)


def test_converter_marks_heads_only_in_cases():
    typ = markdown_to_typst(CASE + "Opinion text.\n\nB\n\n. . .\n\nMore text.", Path("."))
    assert "#keep-head([B])" in typ
    assert "#ellipsis(\". . .\", sticky: true)" in typ
    plain = markdown_to_typst("# 1.1 Section\n\nB\n\nText.", Path("."))
    assert "#keep-head" not in plain


def _pages(tmp_path, markup):
    shutil.copyfile(BOOK_TEMPLATE, tmp_path / "book.typ")
    src = tmp_path / "doc.typ"
    src.write_text('#import "book.typ": *\n#show: book.with(part-title: none, draft: none)\n'
                   + markup + "\n", encoding="utf-8")
    out = tmp_path / "doc.pdf"
    compile_typst(src, out, tmp_path)
    with pymupdf.open(out) as doc:
        return [" ".join(p.get_text().split()) for p in doc]


@pytest.mark.requires_typst
def test_no_heading_left_at_page_foot(tmp_path):
    filler = ("The court considered the record and the arguments of the parties at "
              "length before reaching its conclusion on this point. ")
    # slide the head down the first page until it would fall at the foot
    for n in range(28, 48):
        md = CASE + "\n\n".join(filler * 2 for _ in range(n)) + \
            "\n\nZQ\n\nFollowing paragraph begins here and runs on."
        md = md.replace("ZQ", "IV. Conclusion")
        typ = markdown_to_typst(md, tmp_path)
        pages = _pages(tmp_path, typ)
        for k, text in enumerate(pages):
            if text.rstrip(" 0123456789").endswith("IV. Conclusion"):
                pytest.fail(f"heading alone at foot of page {k + 1} with n={n}")


@pytest.mark.requires_typst
def test_consecutive_statutory_heads_keep_with_body(tmp_path):
    filler = ("The court considered the record and the arguments of the parties at "
              "length before reaching its conclusion on this point. ")
    heading = "1. § 102(b) on sale and public use bars"
    for n in range(28, 48):
        md = (CASE + "\n\n".join(filler * 2 for _ in range(n))
              + f"\n\nOPINION\n\n{heading}\n\nFollowing paragraph begins here and runs on.")
        pages = _pages(tmp_path, markdown_to_typst(md, tmp_path))
        matching = [text for text in pages if heading in text]
        assert len(matching) == 1
        assert "OPINION" in matching[0] and "Following paragraph begins here" in matching[0], n
