import re
from pathlib import Path

import fitz  # pymupdf
import pytest

from casebook.render import AltTextMissing, render_pdf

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


STATUTE = """# Part 0

:::statute 35 U.S.C. § 101
Whoever invents or discovers any new and useful process, machine,
manufacture, or composition of matter may obtain a patent therefor.
:::

:::claim Claim 1 of U.S. Patent No. 5,443,036
An apparatus for exercising a cat comprising a light source.
:::
"""


def test_statute_and_claim_blocks_render(tmp_path):
    out = render_pdf(STATUTE, tmp_path / "u.pdf", title="Part 0", version="v1")
    doc = fitz.open(out)
    text = "".join(page.get_text() for page in doc)
    doc.close()
    assert "35 U.S.C. § 101" in text
    assert "composition of matter" in text
    assert "Claim 1" in text


def test_image_without_alt_text_is_rejected(tmp_path):
    md = "# Part 0\n\n![](figures/fig1.png)\n"
    with pytest.raises(AltTextMissing):
        render_pdf(md, tmp_path / "u.pdf", title="Part 0", version="v1")
