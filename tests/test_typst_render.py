"""a commercial casebook-style book template (casebook/typst/book.typ) and the single-part
Typst renderer (casebook/typst/render.py).

Each test renders a small unit of assembled markdown through
render_typst_pdf and reads the PDF back with PyMuPDF. Geometry is checked
against the Global Constraints: trim 504 x 720 pt, mirrored margins
(inside 76, outside 70, top and bottom 66).
"""
from pathlib import Path

import pymupdf
import pytest

from casebook.typst.render import render_typst_pdf

TOP, BOTTOM, H, W = 66, 66, 720, 504
ALLOWED_FONTS = ("Baskervville", "Cabin", "SourceSans3", "Libertinus")


def _png(path, size=(400, 300)):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color=(60, 60, 60)).save(path)


def _filler(k, sentences=6):
    words = ("The court considered whether a person of ordinary skill in the "
             "art would have combined the references to reach the claimed "
             "invention at the relevant time")
    return " ".join(f"Filler {k}.{j}: {words}." for j in range(sentences))


def unit_markdown(extra=""):
    """A part opener, an intro long enough to fill page 1 and 2, a numbered
    section, a case with a retained footnote and a block quote, a figure
    whose credit lies outside base_dir, and a Notes block."""
    intro = "\n\n".join(_filler(k) for k in range(8))
    body = "\n\n".join(_filler(k) for k in range(10, 22))
    return f"""# Part 4 — Nonobviousness

{intro}

# 4.1 Origins and the Framework

{body}

:::statute 35 U.S.C. § 103 — Conditions for patentability
A patent for a claimed invention may not be obtained if the differences
would have been obvious.
:::

## Hotchkiss v. Greenwood, 52 U.S. (11 How.) 248 (1851)

Mr. Justice NELSON delivered the opinion of the court.

The improvement consists in making knobs of clay or porcelain.[4] The knob receptor is a rod of NF-\u03baB grade.

[4] The court's own fourth footnote.

::: quote
{_filler(90, 3)}
:::

and so the patentees conclude as follows.

![A door knob drawing](../figures/knob.png "Figure 1. The knob"){{width=0.5 credit="U.S. Patent No. 2,197 (1841)"}}

### Notes

**1. The reasoning must be explicit.** {_filler(91, 2)}

`law.cornell.edu`
{extra}
"""


@pytest.fixture(scope="module")
def unit_pdf(tmp_path_factory):
    # content tree (units/ and figures/ side by side) and an out dir
    # outside it, as in a real build written to a scratch directory
    tmp = tmp_path_factory.mktemp("content")
    _png(tmp / "figures" / "knob.png")
    content = tmp / "units"
    content.mkdir()
    out_dir = tmp_path_factory.mktemp("out")
    out = render_typst_pdf(unit_markdown(), out_dir / "part04.pdf",
                           title="Part 4 — Nonobviousness", version="v9",
                           base_dir=content)
    doc = pymupdf.open(out)
    yield doc
    doc.close()


def _lines(page):
    """(x0, y0, x1, y1, text, size, font) per text line; x1 is the right
    edge of the last word (Typst keeps a trailing space in the line)."""
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if s["text"].strip()]
            if not spans:
                continue
            x0, y0, _x1, y1 = line["bbox"]
            last = spans[-1]
            x1 = last["bbox"][2]
            if last["text"] != last["text"].rstrip():
                chars = page.get_text("rawdict", clip=line["bbox"])
                x1 = max((c["bbox"][2] for b in chars["blocks"]
                          for ln in b.get("lines", []) for sp in ln["spans"]
                          for c in sp["chars"] if c["c"].strip()), default=x1)
            out.append((x0, y0, x1, y1, "".join(s["text"] for s in spans),
                        spans[0]["size"], spans[0]["font"]))
    return out


def _cy(l):
    return (l[1] + l[3]) / 2


def _head(page):
    return " ".join(l[4] for l in _lines(page) if _cy(l) < TOP)


def _foot(page):
    return " ".join(l[4] for l in _lines(page) if _cy(l) > H - BOTTOM)


def _body(page):
    return [l for l in _lines(page) if TOP <= _cy(l) <= H - BOTTOM]


# --- geometry ---------------------------------------------------------------

def test_page_size_504x720(unit_pdf):
    assert len(unit_pdf) >= 4
    for page in unit_pdf:
        assert (round(page.rect.width), round(page.rect.height)) == (W, H)


def test_mirrored_margins(unit_pdf):
    for idx, page in enumerate(unit_pdf):
        folio = idx + 1
        body = _body(page)
        if len(body) < 10:
            continue
        left = min(l[0] for l in body)
        # justified lines end flush right; the most common right edge is
        # the margin (ragged block quotes and hyphen overhang excepted)
        rights = [round(l[2]) for l in body if l[2] - l[0] > 300]
        right = max(set(rights), key=rights.count)
        if folio % 2:  # right-hand page: inside margin on the left
            assert abs(left - 76) <= 2, (folio, left)
            assert abs(right - (W - 70)) <= 2, (folio, right)
        else:
            assert abs(left - 70) <= 2, (folio, left)
            assert abs(right - (W - 76)) <= 2, (folio, right)


def test_opener_has_no_running_head_and_bottom_folio(unit_pdf):
    opener = unit_pdf[0]
    assert _head(opener) == ""
    assert "1" in _foot(opener).split()
    assert "Nonobviousness" in opener.get_text()
    # other pages carry their folio in the head, not the foot
    assert "2" in _head(unit_pdf[1]).split()
    assert "2" not in _foot(unit_pdf[1]).split()


def test_running_heads_alternate(unit_pdf):
    assert "Part 4. Nonobviousness" in _head(unit_pdf[1])
    odd_heads = [_head(unit_pdf[i]) for i in range(2, len(unit_pdf), 2)]
    assert any("4.1 Origins and the Framework" in h for h in odd_heads), odd_heads
    for h in odd_heads:
        assert "Part 4." not in h


# --- type ---------------------------------------------------------------------

def test_fonts_embedded_no_fallback(unit_pdf):
    names = set()
    for page in unit_pdf:
        for _xref, ext, _typ, name, *_ in page.get_fonts(full=True):
            assert ext != "n/a", f"font {name} is not embedded"
            names.add(name)
    for name in names:
        assert any(a in name for a in ALLOWED_FONTS), names
    assert not any("DejaVu" in n or "Computer Modern" in n for n in names)
    text = "".join(p.get_text() for p in unit_pdf)
    assert "\x00" not in text
    assert "NF-\u03baB" in text


def _dash_fonts(doc, ch):
    """Fonts of the spans carrying `ch`, split by body and page foot."""
    body, foot = set(), set()
    for page in doc:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    if ch in span["text"]:
                        cy = (span["bbox"][1] + span["bbox"][3]) / 2
                        (foot if cy > H - BOTTOM else body).add(span["font"])
    return body, foot


def test_greek_and_em_dash_set_in_libertinus(unit_pdf):
    kappa, _ = _dash_fonts(unit_pdf, "\u03ba")
    assert kappa and all("Libertinus" in f for f in kappa)
    # the serif dash in the statute label is Libertinus
    body, _ = _dash_fonts(unit_pdf, "\u2014")
    assert body and all("Libertinus" in f for f in body), body


def test_em_dash_in_sans_keeps_its_face(unit_pdf):
    # Ruling 12: the draft line is Cabin; its dash stays Cabin
    _, foot = _dash_fonts(unit_pdf, "\u2014")
    assert foot and all("Cabin" in f for f in foot), foot
    assert not any("Libertinus" in f for f in foot)


def test_min_font_size_7(unit_pdf):
    for page in unit_pdf:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    if span["text"].strip():
                        assert span["size"] >= 6.95, (span["text"], span["size"])


def test_draft_line_on_every_page(unit_pdf):
    for page in unit_pdf:
        assert "Draft · Part 4 — Nonobviousness · v9" in _foot(page)


def test_footnote_keeps_court_number(unit_pdf):
    text = "".join(p.get_text() for p in unit_pdf).replace("\u2019", "'")
    flat = " ".join(text.split())
    # marker right after the sentence, entry opens with the same number
    assert "porcelain.4" in flat.replace(" 4", "4") or "porcelain.4" in flat
    # ruling 10: number and a space, no period
    assert "4 The court's own fourth footnote." in flat
    assert "4. The court's own" not in flat
    assert "1. The court's own" not in flat and "1 The court's own" not in flat


def test_statute_callout(unit_pdf):
    text = "".join(p.get_text() for p in unit_pdf)
    assert "STATUTE:" in text
    flat = " ".join(text.split())
    assert "35 U.S.C. § 103 — Conditions for patentability" in flat


def test_text_after_block_quote_has_no_indent(unit_pdf):
    for page in unit_pdf:
        for l in _body(page):
            if l[4].startswith("and so the patentees"):
                margin = 76 if (page.number + 1) % 2 else 70
                assert abs(l[0] - margin) <= 2, l
                return
    pytest.fail("continuation line not found")


def test_raw_text_uses_book_fonts(unit_pdf):
    for page in unit_pdf:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    if "law.cornell.edu" in span["text"]:
                        assert any(a in span["font"] for a in ALLOWED_FONTS), span
                        return
    pytest.fail("raw span not found")


# --- KDP mode -----------------------------------------------------------------

def test_draft_build_has_footnote_links(unit_pdf):
    # Typst links each footnote marker to its entry; KDP mode must remove it
    assert any(page.get_links() for page in unit_pdf)


def test_kdp_mode_strips_metadata_and_toc(tmp_path):
    _png(tmp_path / "figures" / "knob.png")
    (tmp_path / "units").mkdir()
    out = render_typst_pdf(unit_markdown(), tmp_path / "out" / "p.pdf",
                           title="Part 4 — Nonobviousness", version="v9",
                           base_dir=tmp_path / "units", kdp=True)
    with pymupdf.open(out) as doc:
        assert not any(v for v in doc.metadata.values()
                       if v and v not in ("PDF 1.7", "PDF 1.4", "PDF 1.5", "PDF 1.6"))
        assert doc.get_toc() == []
        assert not doc.get_xml_metadata()
        for page in doc:
            assert "Draft" not in page.get_text()
            assert not list(page.annots())
            assert page.annot_xrefs() == []
            assert page.get_links() == []
    assert sorted(p.name for p in out.parent.iterdir()) == ["p.pdf", "p.typ"]


def test_typ_source_written_beside_pdf(unit_pdf):
    assert Path(unit_pdf.name).with_suffix(".typ").is_file()


def test_out_dir_outside_content_gets_no_template(unit_pdf):
    # Ruling 11: the template and the compiled source live under the
    # content root, not in the out dir
    out_dir = Path(unit_pdf.name).parent
    assert sorted(p.name for p in out_dir.iterdir()) == ["part04.pdf", "part04.typ"]


def test_build_dir_under_content_root(tmp_path):
    content = tmp_path / "casebook"
    _png(content / "figures" / "knob.png")
    (content / "units").mkdir()
    out_dir = tmp_path / "elsewhere"
    render_typst_pdf(unit_markdown(), out_dir / "part04.pdf",
                     title="Part 4 — Nonobviousness", version="v9",
                     base_dir=content / "units")
    build = content / ".typst-build" / "part04"
    assert (build / "book.typ").is_file() and (build / "part04.typ").is_file()
    assert not (out_dir / "book.typ").exists()


def test_compile_root_is_content_root_never_filesystem_root(tmp_path):
    from casebook.typst.render import FigureOutsideRoot, compile_root
    content = tmp_path / "casebook"
    (content / "units").mkdir(parents=True)
    md = "![x](../figures/k.png)"
    assert compile_root(md, content / "units") == content.resolve()
    assert compile_root("no figures", content / "units") == (content / "units").resolve()
    with pytest.raises(FigureOutsideRoot, match="outside the content tree"):
        compile_root("![x](/elsewhere/k.png)", content / "units")


# --- keeps ----------------------------------------------------------------------

N_FIGS = 16


def _figures_md():
    """Each trial starts a fresh page with the same paragraph, then a figure
    whose image grows 4 pt per trial, so across the sweep the image ends
    at every height near the page foot, some where the image fits but its
    caption and credit would not."""
    parts = ["# Part 4 — Nonobviousness", "", "# 4.1 Figures", ""]
    for k in range(N_FIGS):
        parts += ["\\newpage", "", _filler(100 + k, 7), "",
                  f'![Tall figure {k}](../figures/tall{k}.png "Figure {k} tall.")'
                  f'{{width=0.5 credit="Credit line {k} end"}}', ""]
    return "\n".join(parts)


def test_figure_keeps_credit_on_same_page(tmp_path):
    # width 0.5 of the 358 pt measure = 179 pt; height = 179 * h / w
    for k in range(N_FIGS):
        h_pt = 360 + 4 * k
        _png(tmp_path / "figures" / f"tall{k}.png", size=(179, h_pt))
    (tmp_path / "units").mkdir()
    out = render_typst_pdf(_figures_md(), tmp_path / "out" / "f.pdf",
                           title="Part 4 — Nonobviousness", version="v1",
                           base_dir=tmp_path / "units")
    with pymupdf.open(out) as doc:
        image_pages = [p.number for p in doc for _ in p.get_image_info()]
        assert len(image_pages) == N_FIGS
        credit_pages = []
        for k in range(N_FIGS):
            hits = [p.number for p in doc if f"Credit line {k} end" in p.get_text()]
            assert len(hits) == 1
            credit_pages.append(hits[0])
        assert sorted(image_pages) == sorted(credit_pages)
        for k, pno in enumerate(credit_pages):
            page = doc[pno]
            assert any(f"Figure {k} tall." in l[4] for l in _lines(page))
            img_bottom = max(i["bbox"][3] for i in page.get_image_info())
            assert img_bottom < H - BOTTOM + 1
        for page in doc:
            assert _body(page) or page.get_image_info(), \
                f"page {page.number + 1} carries only a running head"


def _captions_md(n=10):
    parts = ["# Part 4 — Nonobviousness", "", "# 4.1 Cases", ""]
    for k in range(n):
        parts += [_filler(200 + k, 1 + (k * 2) % 9), "",
                  f"## Case{k} v. Doe, {k + 1} U.S. {k + 10} (1900)", "",
                  f"Justice NELSON delivered the opinion of the court.", "",
                  f"Opening{k} " + _filler(300 + k, 3), ""]
    return "\n".join(parts)


def test_caption_kept_with_first_lines(tmp_path):
    (tmp_path / "units").mkdir()
    out = render_typst_pdf(_captions_md(), tmp_path / "out" / "c.pdf",
                           title="Part 4 — Nonobviousness", version="v1",
                           base_dir=tmp_path / "units")
    with pymupdf.open(out) as doc:
        for k in range(10):
            pages = [p for p in doc if f"Case{k} v. Doe" in p.get_text()]
            assert len(pages) == 1, k
            page = pages[0]
            assert f"Opening{k}" in page.get_text(), \
                f"caption {k} is separated from its first lines"
            body = _body(page)
            idx = next(i for i, l in enumerate(body) if f"Case{k} v. Doe" in l[4])
            # caption, citation, judge line and at least two body lines
            assert len(body) - idx >= 5, (k, [l[4][:30] for l in body[idx:]])
