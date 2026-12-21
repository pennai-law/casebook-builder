"""Conventional casebook template (casebook/typst/book.typ) and the single-part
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

@pytest.mark.requires_typst
def test_page_size_504x720(unit_pdf):
    assert len(unit_pdf) >= 4
    for page in unit_pdf:
        assert (round(page.rect.width), round(page.rect.height)) == (W, H)


@pytest.mark.requires_typst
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


@pytest.mark.requires_typst
def test_opener_has_no_running_head_and_bottom_folio(unit_pdf):
    opener = unit_pdf[0]
    assert _head(opener) == ""
    assert "1" in _foot(opener).split()
    assert "Nonobviousness" in opener.get_text()
    # other pages carry their folio in the head, not the foot
    assert "2" in _head(unit_pdf[1]).split()
    assert "2" not in _foot(unit_pdf[1]).split()


@pytest.mark.requires_typst
def test_running_heads_alternate(unit_pdf):
    assert "Part 4. Nonobviousness" in _head(unit_pdf[1])
    odd_heads = [_head(unit_pdf[i]) for i in range(2, len(unit_pdf), 2)]
    assert any("4.1 Origins and the Framework" in h for h in odd_heads), odd_heads
    # A recto head names the section in force at the top of the page; until
    # 4.1 is in force there (it begins lower on its first page), the part
    # title stands in. After that no recto names the part.
    first = next(i for i, h in enumerate(odd_heads) if "4.1 Origins" in h)
    for h in odd_heads[first:]:
        assert "Part 4." not in h


# --- type ---------------------------------------------------------------------

@pytest.mark.requires_typst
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


@pytest.mark.requires_typst
def test_greek_and_em_dash_set_in_libertinus(unit_pdf):
    kappa, _ = _dash_fonts(unit_pdf, "\u03ba")
    assert kappa and all("Libertinus" in f for f in kappa)
    # the serif dash in the statute label is Libertinus
    body, _ = _dash_fonts(unit_pdf, "\u2014")
    assert body and all("Libertinus" in f for f in body), body


@pytest.mark.requires_typst
def test_em_dash_in_sans_keeps_its_face(unit_pdf):
    # Ruling 12: the draft line is Cabin; its dash stays Cabin
    _, foot = _dash_fonts(unit_pdf, "\u2014")
    assert foot and all("Cabin" in f for f in foot), foot
    assert not any("Libertinus" in f for f in foot)


@pytest.mark.requires_typst
def test_min_font_size_7(unit_pdf):
    for page in unit_pdf:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    if span["text"].strip():
                        assert span["size"] >= 6.95, (span["text"], span["size"])


@pytest.mark.requires_typst
def test_draft_line_on_every_page(unit_pdf):
    for page in unit_pdf:
        assert "Draft · Part 4 — Nonobviousness · v9" in _foot(page)


@pytest.mark.requires_typst
def test_footnote_keeps_court_number(unit_pdf):
    text = "".join(p.get_text() for p in unit_pdf).replace("\u2019", "'")
    flat = " ".join(text.split())
    # marker right after the sentence, entry opens with the same number
    assert "porcelain.4" in flat.replace(" 4", "4") or "porcelain.4" in flat
    # ruling 10: number and a space, no period
    assert "4 The court's own fourth footnote." in flat
    assert "4. The court's own" not in flat
    assert "1. The court's own" not in flat and "1 The court's own" not in flat


@pytest.mark.requires_typst
def test_statute_callout(unit_pdf):
    text = "".join(p.get_text() for p in unit_pdf)
    assert "STATUTE:" in text
    flat = " ".join(text.split())
    assert "35 U.S.C. § 103 — Conditions for patentability" in flat


@pytest.mark.requires_typst
def test_text_after_block_quote_has_no_indent(unit_pdf):
    for page in unit_pdf:
        for l in _body(page):
            if l[4].startswith("and so the patentees"):
                margin = 76 if (page.number + 1) % 2 else 70
                assert abs(l[0] - margin) <= 2, l
                return
    pytest.fail("continuation line not found")


@pytest.mark.requires_typst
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

@pytest.mark.requires_typst
def test_draft_build_has_footnote_links(unit_pdf):
    # Typst links each footnote marker to its entry; KDP mode must remove it
    assert any(page.get_links() for page in unit_pdf)


@pytest.mark.requires_typst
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


@pytest.mark.requires_typst
def test_typ_source_written_beside_pdf(unit_pdf):
    assert Path(unit_pdf.name).with_suffix(".typ").is_file()


@pytest.mark.requires_typst
def test_out_dir_outside_content_gets_no_template(unit_pdf):
    # Ruling 11: the template and the compiled source live under the
    # content root, not in the out dir
    out_dir = Path(unit_pdf.name).parent
    assert sorted(p.name for p in out_dir.iterdir()) == ["part04.pdf", "part04.typ"]


@pytest.mark.requires_typst
def test_private_build_does_not_write_to_content_root(tmp_path):
    content = tmp_path / "casebook"
    _png(content / "figures" / "knob.png")
    (content / "units").mkdir()
    out_dir = tmp_path / "elsewhere"
    render_typst_pdf(unit_markdown(), out_dir / "part04.pdf",
                     title="Part 4 — Nonobviousness", version="v9",
                     base_dir=content / "units")
    assert not (content / ".typst-build").exists()
    assert (out_dir / "part04.typ").is_file()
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


@pytest.mark.requires_typst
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


@pytest.mark.requires_typst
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


# --- figure placement: a figure lands at most one page after its anchor --------

def _anchor_and_figure_pages(doc, anchor_marker, credits):
    """(anchor page, [page of each figure]) read from the PDF: the anchor is
    the page holding the last words of the paragraph the figures follow;
    each figure's page is the page holding its image, caption and credit."""
    anchor = [p.number for p in doc if anchor_marker in p.get_text()]
    assert len(anchor) == 1, anchor
    fig_pages = []
    for credit in credits:
        hits = [p.number for p in doc if credit in p.get_text()]
        assert len(hits) == 1, (credit, hits)
        fig_pages.append(hits[0])
    return anchor[0], fig_pages


def _pair_md(img_h, lead_sentences):
    parts = ["# Part 4 — Nonobviousness", "", "# 4.1 Figures", "",
             "\\newpage", "", _filler(400, lead_sentences) + " AnchorEnd here.", ""]
    for k in (1, 2):
        parts += [f'![Pair figure {k}](../figures/pair{k}.png "Figure {k}. Pair {k}.")'
                  f'{{width=0.5 credit="Pair credit {k} end"}}', ""]
    parts += ["\n\n".join(_filler(500 + j) for j in range(12)), ""]
    return "\n".join(parts)


@pytest.mark.requires_typst
@pytest.mark.parametrize("img_h,lead", [(290, 9), (300, 12), (280, 20), (250, 14), (330, 6), (200, 30)])
def test_two_large_figures_in_one_paragraph_land_within_a_page(tmp_path, img_h, lead):
    # Two consecutive figures after one paragraph; neither fits in what is
    # left of the anchor's page and together they overfill a page at full
    # size. Each must still land at most one page after the anchor, in
    # order, each with its caption and credit, at no less than 85% width.
    for k in (1, 2):
        _png(tmp_path / "figures" / f"pair{k}.png", size=(179, img_h))
    (tmp_path / "units").mkdir()
    out = render_typst_pdf(_pair_md(img_h, lead), tmp_path / "out" / "p.pdf",
                           title="Part 4 — Nonobviousness", version="v1",
                           base_dir=tmp_path / "units")
    with pymupdf.open(out) as doc:
        anchor, (p1, p2) = _anchor_and_figure_pages(
            doc, "AnchorEnd", ["Pair credit 1 end", "Pair credit 2 end"])
        assert p1 - anchor <= 1 and p2 - anchor <= 1, (anchor, p1, p2)
        assert p1 <= p2
        for k, pno in ((1, p1), (2, p2)):
            assert f"Figure {k}. Pair {k}." in doc[pno].get_text()
        images = [(p.number, i["bbox"]) for p in doc for i in p.get_image_info()]
        assert [n for n, _ in images] == [p1, p2]
        for _, bbox in images:
            assert bbox[2] - bbox[0] >= 0.85 * 179 - 0.5
            assert bbox[3] < H - BOTTOM + 1
        if p1 == p2:
            (_, b1), (_, b2) = images
            assert b1[3] <= b2[1], "figure order on the page"


# --- claims, set as casebooks set them---------------------------------------------

def _claim_md():
    return "\n".join([
        "# Part 4 — Nonobviousness", "", "# 4.1 Claims", "",
        _filler(600, 2), "",
        "::: claim",
        "1. A method for managing bulk e-mail distribution comprising the steps "
        "of sending and receiving very many messages over a long network path:",
        "(A) matching a target recipient profile with a group of target recipients;",
        "(B) transmitting a set of bulk e-mails to said target recipients in said "
        "matched group of many target recipients across the network; and",
        "(C) if said calculated quantity does not exceed a prescribed minimum "
        "quantity of successfully received e-mails, repeating steps (A)-(C).",
        ":::", "",
        _filler(601, 2), "",
        "::: claim",
        "4. A vehicle control pedal apparatus comprising:",
        "a support adapted to be mounted to a vehicle structure and holding an "
        "adjustable pedal assembly having a pedal arm moveable in fore and aft "
        "directions;",
        "a pivot for pivotally supporting said adjustable pedal assembly.",
        ":::", "",
        _filler(602, 2), "",
    ])


def _line_starting(lines, text):
    hits = [l for l in lines if l[4].startswith(text)]
    assert len(hits) == 1, (text, [l[4][:40] for l in lines])
    return hits[0]


def _line_after(lines, line):
    i = lines.index(line)
    return lines[i + 1]


@pytest.mark.requires_typst
def test_claim_hangs_number_and_labels(tmp_path):
    (tmp_path / "units").mkdir()
    out = render_typst_pdf(_claim_md(), tmp_path / "out" / "cl.pdf",
                           title="Part 4 — Nonobviousness", version="v1",
                           base_dir=tmp_path / "units")
    with pymupdf.open(out) as doc:
        pages = [p for p in doc if "1. A method" in p.get_text()]
        assert len(pages) == 1
        page = pages[0]
        lines = sorted(_body(page), key=lambda l: (l[1], l[0]))
        body_left = min(l[0] for l in lines)
        pre = _line_starting(lines, "1. A method")
        pre2 = _line_after(lines, pre)
        a = _line_starting(lines, "(A) matching")
        b = _line_starting(lines, "(B) transmitting")
        b2 = _line_after(lines, b)
        c = _line_starting(lines, "(C) if said")
        c2 = _line_after(lines, c)
        # the block is indented about 1.5 em from the text's left edge
        assert 12 <= pre[0] - body_left <= 18, (pre[0], body_left)
        # the number hangs: the wrapped preamble aligns after "1. "
        assert pre2[0] > pre[0] + 5
        # each label starts under the preamble's text, one step in
        for el in (a, b, c):
            assert abs(el[0] - pre2[0]) < 1, (el[4][:10], el[0], pre2[0])
        # the label hangs: wrapped element lines align with the text after it
        for el, wrapped in ((b, b2), (c, c2)):
            assert wrapped[0] > el[0] + 8, (el[4][:10], wrapped[0], el[0])
        assert abs(b2[0] - c2[0]) < 1
        # labels and words print as written, no quotation marks added
        text = page.get_text()
        assert "\u201c" not in text and "\u201d" not in text
        assert "(B) transmitting" in text and "steps (A)-(C)." in _flat_text(page)

        pages = [p for p in doc if "4. A vehicle" in p.get_text()]
        page = pages[0]
        lines = sorted(_body(page), key=lambda l: (l[1], l[0]))
        pre = _line_starting(lines, "4. A vehicle")
        sup = _line_starting(lines, "a support adapted")
        sup2 = _line_after(lines, sup)
        piv = _line_starting(lines, "a pivot for")
        # unlabelled elements start one step under the preamble's text and
        # their wrapped lines hang a further step
        assert sup[0] > pre[0] + 5 and abs(sup[0] - piv[0]) < 1
        assert sup2[0] > sup[0] + 10


def _flat_text(page):
    import re
    return re.sub(r"\s+", " ", page.get_text())


@pytest.mark.requires_typst
def test_three_large_figures_pack_two_then_one(tmp_path):
    # Three 179 x 300 figures after one paragraph cannot share one page even
    # at 85%; they must pack greedily (two, then one), never one per page.
    parts = ["# Part 4 — Nonobviousness", "", "# 4.1 Figures", "",
             "\\newpage", "", _filler(400, 12) + " AnchorEnd here.", ""]
    for k in (1, 2, 3):
        _png(tmp_path / "figures" / f"tri{k}.png", size=(179, 300))
        parts += [f'![Tri figure {k}](../figures/tri{k}.png "Figure {k}. Tri {k}.")'
                  f'{{width=0.5 credit="Tri credit {k} end"}}', ""]
    parts += ["\n\n".join(_filler(500 + j) for j in range(14)), ""]
    (tmp_path / "units").mkdir()
    out = render_typst_pdf("\n".join(parts), tmp_path / "out" / "t.pdf",
                           title="Part 4 — Nonobviousness", version="v1",
                           base_dir=tmp_path / "units")
    with pymupdf.open(out) as doc:
        anchor, (p1, p2, p3) = _anchor_and_figure_pages(
            doc, "AnchorEnd", [f"Tri credit {k} end" for k in (1, 2, 3)])
        assert p1 - anchor <= 1 and p2 - anchor <= 1, (anchor, p1, p2, p3)
        assert p1 == p2 and p3 == p2 + 1, (anchor, p1, p2, p3)
        images = [(p.number, i["bbox"]) for p in doc for i in p.get_image_info()]
        assert [n for n, _ in images] == [p1, p2, p3]
        for _, bbox in images:
            assert bbox[2] - bbox[0] >= 0.85 * 179 - 0.5
            assert bbox[3] < H - BOTTOM + 1


@pytest.mark.requires_typst
def test_second_claim_in_span_gets_its_own_preamble(tmp_path):
    md = "\n".join([
        "# Part 4 — Nonobviousness", "", "# 4.1 Claims", "", _filler(610, 2), "",
        "::: claim",
        "7. A portable electronic device, comprising:",
        "a touch-sensitive display;",
        "memory; and",
        "8. The device of claim 7, further comprising a sensor that detects "
        "contact with the display at a predefined location on its surface.",
        ":::", "", _filler(611, 2), ""])
    (tmp_path / "units").mkdir()
    out = render_typst_pdf(md, tmp_path / "out" / "c8.pdf",
                           title="Part 4 — Nonobviousness", version="v1",
                           base_dir=tmp_path / "units")
    with pymupdf.open(out) as doc:
        page = next(p for p in doc if "7. A portable" in p.get_text())
        lines = sorted(_body(page), key=lambda l: (l[1], l[0]))
        c7 = _line_starting(lines, "7. A portable")
        el = _line_starting(lines, "a touch-sensitive")
        c8 = _line_starting(lines, "8. The device")
        c8b = _line_after(lines, c8)
        assert abs(c8[0] - c7[0]) < 1, "claim 8 starts where claim 7 does"
        assert el[0] > c7[0] + 5
        # claim 8's number hangs like claim 7's (its own width: digits differ)
        assert c8b[0] > c8[0] + 5 and abs(c8b[0] - el[0]) < 4


def _claim_sweep_md(n_trials, elements):
    parts = ["# Part 4 — Nonobviousness", "", "# 4.1 Claims", ""]
    for k in range(n_trials):
        # a page of text, then k one-line paragraphs, so across the sweep
        # the claim starts on every line near the page foot
        parts += ["\\newpage", "", _filler(700 + k, 17) + f" Lead{k}.", ""]
        parts += [f"Short line {k}.{j}." for j in range(k)] + [""]
        parts += ["::: claim", f"1. A method number {k} comprising:"]
        parts += [f"({chr(65 + j)}) step {j} of claim {k} which does a thing;"
                  for j in range(elements)]
        parts += [f"({chr(65 + elements)}) last step of claim {k} End{k}.", ":::", "",
                  _filler(800 + k, 6), ""]
    return "\n".join(parts)


@pytest.mark.requires_typst
def test_short_claim_never_breaks_and_preamble_keeps_first_element(tmp_path):
    (tmp_path / "units").mkdir()
    n = 12
    short = render_typst_pdf(_claim_sweep_md(n, 3), tmp_path / "out" / "s.pdf",
                             title="Part 4 — Nonobviousness", version="v1",
                             base_dir=tmp_path / "units")
    long = render_typst_pdf(_claim_sweep_md(n, 12), tmp_path / "out" / "l.pdf",
                            title="Part 4 — Nonobviousness", version="v1",
                            base_dir=tmp_path / "units")

    def page_of(doc, text):
        hits = [p.number for p in doc if text in p.get_text()]
        assert len(hits) == 1, (text, hits)
        return hits[0]

    with pymupdf.open(short) as doc:
        for k in range(n):
            assert page_of(doc, f"method number {k} ") == page_of(doc, f"End{k}."), k
    with pymupdf.open(long) as doc:
        for k in range(n):
            assert page_of(doc, f"method number {k} ") == \
                page_of(doc, f"step 0 of claim {k} "), k


# --- opinion subdivision heads, casebook style------------------------------------

def _spans(page):
    return [s for b in page.get_text("dict")["blocks"] for l in b.get("lines", [])
            for s in l["spans"] if s["text"].strip()]


@pytest.mark.requires_typst
def test_subdivision_heads_styled_by_kind(tmp_path):
    # The book face is a variable font, so bold and small capitals do not
    # show in font names or span sizes. They are read from widths instead:
    # each head word is compared with the same word set plainly in a body
    # paragraph (bold is wider; bold small capitals are narrower than plain
    # full capitals).
    md = "\n".join([
        "# Part 4 — Nonobviousness", "", "# 4.1 Heads", "",
        "Plain words set in the body: DISCUSSION and Obviousness and I and A here.", "",
        "::: subdivision", "DISCUSSION", ":::", "",
        "::: subdivision", "Obviousness", ":::", "", "After obviousness " + _filler(621, 1), "",
        "::: subdivision", "A. \"Common Sense\"", ":::", "", "After common " + _filler(622, 1), "",
        "::: subdivision", "I", ":::", "",
        "::: subdivision", "A", ":::", "", "After letter " + _filler(623, 1), ""])
    (tmp_path / "units").mkdir()
    out = render_typst_pdf(md, tmp_path / "out" / "h.pdf",
                           title="Part 4 — Nonobviousness", version="v1",
                           base_dir=tmp_path / "units")
    with pymupdf.open(out) as doc:
        page = next(p for p in doc if "DISCUSSION" in p.get_text())
        lines = sorted(_body(page), key=lambda l: (l[1], l[0]))
        left = min(l[0] for l in lines)
        # printed characters unchanged
        for head in ("DISCUSSION", "Obviousness", "A. \u201cCommon Sense\u201d"):
            assert head in page.get_text()

        def head(t):
            return next(l for l in lines if l[4].strip() == t or
                        (len(t) > 1 and l[4].startswith(t)))

        def width(l):
            return l[2] - l[0]

        disc, obv = head("DISCUSSION"), head("Obviousness")
        first = head("Plain words")
        clip = pymupdf.Rect(0, first[1] - 1, 504, disc[1] - 1)
        plain = {w: page.search_for(w, clip=clip)[0]
                 for w in ("DISCUSSION", "Obviousness")}
        chars = [c for b in page.get_text("rawdict", clip=clip)["blocks"]
                 for ln in b.get("lines", []) for sp in ln["spans"] for c in sp["chars"]]
        for ch in ("I", "A"):    # exact-case glyphs (search_for ignores case)
            plain[ch] = pymupdf.Rect(next(c["bbox"] for c in chars if c["c"] == ch))
        # DISCUSSION: bold small capitals, flush left
        assert width(disc) < plain["DISCUSSION"].width - 3
        assert abs(disc[0] - left) < 1
        # word heads and labelled heads: bold, flush left
        assert width(obv) > plain["Obviousness"].width + 1
        assert abs(obv[0] - left) < 1
        assert abs(head("A. \u201cCommon")[0] - left) < 1
        # a roman numeral alone: bold, indented; a letter alone: roman, indented
        i_line = next(l for l in lines if l[4].strip() == "I")
        a_line = next(l for l in lines if l[4].strip() == "A")
        assert 12 <= i_line[0] - left <= 18 and abs(a_line[0] - i_line[0]) < 1
        assert width(i_line) > plain["I"].width + 0.05   # bold I is wider
        assert abs(width(a_line) - plain["A"].width) < 0.05  # roman A
        # space above a head: more than the plain line gap
        prev = lines[lines.index(i_line) - 1]
        assert i_line[1] - prev[3] >= 8, (prev[4][:20], prev[3], i_line[1])
        # each head stays with the paragraph after it
        assert lines.index(a_line) + 1 < len(lines)


@pytest.mark.requires_typst
def test_same_stem_concurrent_render_has_private_source(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from casebook.typst import render

    entered = Event()
    release = Event()
    sources = []
    compile_pdf = render.compile_typst

    def controlled_compile(source, out_pdf, root, inputs=None):
        sources.append(source)
        if "VERSION-A" in source.read_text():
            entered.set()
            assert release.wait(20)
        return compile_pdf(source, out_pdf, root, inputs)

    monkeypatch.setattr(render, "compile_typst", controlled_compile)
    body = "The court affirmed the judgment."
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(render.render_typst_pdf, body, tmp_path / "a" / "unit.pdf",
                        "Unit", "VERSION-A", base_dir=tmp_path)
        try:
            assert entered.wait(20)
            b = pool.submit(render.render_typst_pdf, body, tmp_path / "b" / "unit.pdf",
                            "Unit", "VERSION-B", base_dir=tmp_path)
            b_pdf = b.result(timeout=20)
        finally:
            release.set()
        a_pdf = a.result(timeout=20)
    assert len(set(sources)) == 2
    with pymupdf.open(a_pdf) as doc:
        assert "VERSION-A" in doc[0].get_text()
        assert "VERSION-B" not in doc[0].get_text()
    with pymupdf.open(b_pdf) as doc:
        assert "VERSION-B" in doc[0].get_text()
        assert "VERSION-A" not in doc[0].get_text()


@pytest.mark.requires_typst
def test_claim_continuation_prints_inside_footnote(tmp_path):
    from casebook.verify import verify_pdf
    md = ('The court cited the claim.[1]\n\n[1] The claim recites:\n\n::: claim\n'
          'A device comprising:\n\n(a) a body with a primary mark;\n\n(b) a second part.\n:::\n\n'
          'App. 22-23.\n\n[2] A distinct unbound definition.')
    pdf = render_typst_pdf(md, tmp_path/'note.pdf', 'Claim note', 'test', base_dir=tmp_path)
    assert verify_pdf(pdf, md) == []
    with pymupdf.open(pdf) as doc:
        from casebook.verify import _typst_page_streams
        pages = [_typst_page_streams(p, p.number + 1) for p in doc]
        notes = ' '.join(t for p in pages for t in p['footnotes'])
        assert 'primary mark' in notes and 'App. 22-23.' in notes
        assert not any('primary mark' in t for p in pages for t in p['body'])


@pytest.mark.requires_typst
def test_figure_title_stays_with_figure(tmp_path):
    """A "Figure N.N" head near the foot of a page moves with its text and
    figure to the next page instead of leaving the figure behind."""
    _png(tmp_path / "figures" / "t.png", size=(800, 300))
    content = tmp_path / "units"
    content.mkdir()
    md = ("# Part 3 — Novelty\n\n" + "\n\n".join(_filler(k) for k in range(6))
          + "\n\n### Figure 3.4 — Priority of independent inventors\n\n" + _filler(50, 3)
          + "\n\n![Timeline](../figures/t.png)\n\n" + _filler(60))
    out = render_typst_pdf(md, tmp_path / "out" / "g.pdf", title="Part 3 — Novelty",
                           version="v", base_dir=content)
    with pymupdf.open(out) as doc:
        head = next(i for i, p in enumerate(doc) if "Figure 3.4" in p.get_text())
        image = next(i for i, p in enumerate(doc) if p.get_images())
    assert head == image
