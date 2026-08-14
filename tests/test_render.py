import re
from pathlib import Path

import fitz  # pymupdf
import pytest

from casebook.render import render_pdf

SAMPLE = """# Hotchkiss v. Greenwood

52 U.S. (11 How.) 248 (1851)

Justice NELSON delivered the opinion of the court.

The suit was brought against the defendants for the alleged infringement
of a patent for a new and useful improvement in making door knobs.

. . .

The judgment is affirmed.
"""


def test_renders_a_pdf_with_expected_text(tmp_path):
    out = render_pdf(SAMPLE, tmp_path / "unit.pdf", title="Part 0", version="v1")
    assert out.exists()
    doc = fitz.open(out)
    text = "".join(page.get_text() for page in doc)
    assert "Hotchkiss v. Greenwood" in text
    assert "door knobs" in text
    doc.close()


def test_embeds_only_redistributable_fonts(tmp_path):
    out = render_pdf(SAMPLE, tmp_path / "unit.pdf", title="Part 0", version="v1")
    doc = fitz.open(out)
    names = set()
    for page in doc:
        for font in page.get_fonts(full=True):
            names.add(font[3].lower())
    doc.close()
    assert names, "no fonts reported"
    assert not any("georgia" in n for n in names), f"Georgia embedded: {names}"
    assert any("schola" in n for n in names), f"expected TeX Gyre Schola, got {names}"


def test_version_stamp_appears(tmp_path):
    out = render_pdf(SAMPLE, tmp_path / "unit.pdf", title="Part 0", version="v3")
    doc = fitz.open(out)
    text = "".join(page.get_text() for page in doc)
    doc.close()
    assert "v3" in text
