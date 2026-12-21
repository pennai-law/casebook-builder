"""The recto running head names the section in force at the top of the
page (engine fix pass, 2026-12-20), as casebooks conventionally do: the last
section that began before the page, or a section that begins at the very
top of it. A section that begins lower down waits for the next recto, so
"Sources and reuse" no longer stands over a page that is mostly EcoFactor.
"""
import pymupdf
import pytest

from casebook.typst.render import render_typst_pdf

TOP, BOTTOM, H = 66, 66, 720

TITLES = ["Alpha Origins", "Beta Framework", "Gamma Doctrine", "Delta Remedies",
          "Epsilon Defenses", "Zeta Damages", "Eta Injunctions", "Theta Sources"]


def _filler(k, sentences):
    words = ("The court considered whether a person of ordinary skill in the "
             "art would have combined the references to reach the claimed invention")
    return " ".join(f"Filler {k}.{j}: {words}." for j in range(sentences))


def _markdown():
    parts = ["# Part 4 — Nonobviousness", _filler(0, 30)]
    # Uneven section lengths put headings at many heights; a \newpage before
    # some puts a heading at the very top of a page.
    lengths = [37, 23, 41, 19, 33, 27, 45, 21]
    for i, (title, n) in enumerate(zip(TITLES, lengths)):
        if i in (3, 4, 6):
            parts.append(r"\newpage")
        parts.append(f"# 4.{i + 1} {title}")
        parts.append("\n\n".join(_filler(10 * i + k, 6) for k in range(n // 6 + 1)))
    return "\n\n".join(parts) + "\n"


@pytest.fixture(scope="module")
def pdf(tmp_path_factory):
    out_dir = tmp_path_factory.mktemp("rh")
    out = render_typst_pdf(_markdown(), out_dir / "part04.pdf",
                           title="Part 4 — Nonobviousness", version="v9",
                           base_dir=out_dir)
    doc = pymupdf.open(out)
    yield doc
    doc.close()


def _lines(page):
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(s["text"] for s in line["spans"]).strip()
            if text:
                out.append(((line["bbox"][1] + line["bbox"][3]) / 2, text))
    return sorted(out)


def _head(page):
    return " ".join(t for y, t in _lines(page) if y < TOP)


def _body(page):
    return [t for y, t in _lines(page) if TOP <= y <= H - BOTTOM]


def _headings(page):
    """(index of the body line, section number) for each section heading."""
    body = _body(page)
    found = []
    for i, text in enumerate(body):
        for n, title in enumerate(TITLES):
            if title.upper() in text:
                found.append((i, n))
    return found


@pytest.mark.requires_typst
def test_recto_head_is_the_section_in_force_at_the_top(pdf):
    in_force = None
    mid_page_seen = top_seen = False
    for index, page in enumerate(pdf):
        headings = _headings(page)
        top = in_force
        if headings and headings[0][0] <= 1:  # the number and title lead the page
            top = headings[0][1]
        recto = (index + 1) % 2 == 1
        if recto and index > 0 and top is not None:
            head = _head(page)
            assert f"4.{top + 1} {TITLES[top]}" in head, (index + 1, head, headings)
            if headings and headings[0][0] > 1:
                mid_page_seen = True
            if headings and headings[0][0] <= 1:
                top_seen = True
        if headings:
            in_force = headings[-1][1]
    # the fixture must exercise both halves of the rule
    assert mid_page_seen and top_seen
