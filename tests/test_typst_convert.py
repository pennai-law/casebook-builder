"""Markdown -> Typst converter (casebook/typst/convert.py).

Construct tests assert the emitted template call; the template that defines
those calls arrives in Task 5. Escaping tests compile a tiny stand-alone
document with Task 1's compile_typst and read the text back with PyMuPDF.
"""
import re

import pymupdf
import pytest

from casebook.figures import AltTextMissing
from casebook.typst.convert import escape, markdown_to_typst
from casebook.typst.toolchain import compile_typst


def conv(md, tmp_path=None, **kw):
    from pathlib import Path
    return markdown_to_typst(md, Path(tmp_path) if tmp_path else Path("."), **kw)


def _png(path):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (40, 20), color=(0, 0, 0)).save(path)


def _compile_text(tmp_path, markup, name="doc"):
    """Set `markup` in Baskervville and return the PDF's extracted text."""
    src = tmp_path / f"{name}.typ"
    src.write_text('#set text(font: "Baskervville", fallback: false)\n'
                   '#set page(width: 8in, height: 11in)\n' + markup + "\n",
                   encoding="utf-8")
    out = tmp_path / f"{name}.pdf"
    compile_typst(src, out, tmp_path)
    with pymupdf.open(out) as doc:
        return "".join(p.get_text() for p in doc)


def _flat(s):
    return re.sub(r"\s+", " ", s).strip()


# --- constructs -------------------------------------------------------------

def test_case_heading():
    out = conv("## Hotchkiss v. Greenwood, 52 U.S. (11 How.) 248 (1851)")
    assert "#case-caption([Hotchkiss v. Greenwood], [52 U.S. (11 How.) 248 (1851)])" in out


def test_part_heading():
    out = conv("# Part 4 — Nonobviousness")
    assert '#part-opener("4", [Nonobviousness])' in out


def test_section_hanging_number():
    out = conv("# 4.1 Origins and the Framework")
    assert '#section("4.1", [Origins and the Framework])' in out


def test_unnumbered_section():
    out = conv("# Introduction")
    assert "#section(none, [Introduction])" in out


def test_subheads_by_level():
    out = conv("## The *Graham* framework\n\n### A note on versions\n\n#### Deeper")
    assert "#subhead(2, [The #emph[Graham] framework])" in out
    assert "#subhead(3, [A note on versions])" in out
    assert "#subhead(4, [Deeper])" in out


def test_judge_line_smallcaps():
    out = conv("Justice KENNEDY delivered the opinion of the Court.")
    assert out.strip().startswith("#judge([")
    assert "K#smallcaps(all: true)[ENNEDY]" in out
    assert "Justice" in out  # mixed-case words untouched


@pytest.mark.requires_typst
def test_judge_line_smallcaps_keeps_letters(tmp_path):
    body = conv("MR. JUSTICE CLARK delivered the opinion of the Court.")
    inner = re.search(r"#judge\(\[(.*)\]\)", body, re.S).group(1)
    assert _flat(_compile_text(tmp_path, inner)) == \
        "MR. JUSTICE CLARK delivered the opinion of the Court."


def test_statute_fence():
    md = (":::statute 35 U.S.C. § 103 — Conditions for patentability\n"
          "A patent for a claimed invention may not be obtained\n"
          "though the claimed invention is not identically disclosed.\n"
          "\n"
          "Patentability shall not be negated.\n"
          ":::")
    out = conv(md)
    assert out.strip().startswith("#statute([35 U.S.C. §~103 — Conditions for patentability], [")
    # wrapped lines join; a blank line is a paragraph break
    assert "obtained though the claimed" in out
    assert "disclosed.]\n\n#st-para(-1)[Patentability" in out


def test_unterminated_statute_fence_raises():
    with pytest.raises(ValueError, match="line 1"):
        conv(":::statute 35 U.S.C. § 103\nbody never closed")


def test_blockquote():
    out = conv("> The question is\n> what the art contained.")
    assert "#blockquote([The question is what the art contained.])" in out


def test_role_claim():
    md = "::: claim\n1. A method comprising:\n(a) sending e-mail;\n:::"
    out = conv(md)
    # the number and the element label are split off to hang; they print
    # as written. Inside a role fence, "1." is claim text, never an enum.
    assert out.strip() == ("#claim((num: [1\\.], pre: [A method comprising:]), "
                           "([(a)], [sending e\\-mail;]))")
    assert "#enum" not in out


def test_role_subdivision():
    out = conv("::: subdivision\nII.\n:::")
    assert '#subdivision("roman", [II.])' in out


@pytest.mark.parametrize("head,kind", [
    ("I", "roman"), ("II.", "roman"), ("IV", "roman"), ("VI.", "roman"),
    ("A", "letter"), ("B.", "letter"), ("C", "letter"), ("a.", "letter"),
    ("BACKGROUND", "caps"), ("DISCUSSION", "caps"), ("CONCLUSION", "caps"),
    ("A. Common Sense", "head"), ("1. The Objective Indicia", "head"),
    ("Obviousness", "head"), ("IV. Conclusion", "head"),
    ("The Obviousness of the Differences.", "head"),
])
def test_subdivision_kinds(head, kind):
    from casebook.typst.convert import subdivision_kind
    assert subdivision_kind(head) == kind
    out = conv(f"::: subdivision\n{head}\n:::")
    assert out.strip().startswith(f'#subdivision("{kind}", [')


def test_role_disposition():
    out = conv("::: disposition\nAFFIRMED\n:::")
    assert "#disposition([AFFIRMED])" in out


def test_convert_quote_fence_to_blockquote():
    md = "::: quote\nFirst paragraph \u2018inner\u2019 here.\n\nSecond paragraph.\n:::"
    out = conv(md)
    assert out.strip().startswith("#blockquote([")
    assert "First paragraph \u2018inner\u2019 here." in out and "Second paragraph." in out
    assert "#quote" not in out


def test_figure_inside_role_fence(tmp_path):
    _png(tmp_path / "figures" / "f.png")
    md = ("::: claim\n7. A device comprising:\n\n"
          "![a sketch](figures/f.png \"\")\n\n"
          "a touch-sensitive display;\n:::")
    out = conv(md, tmp_path)
    head, _, rest = out.partition("#claim(")
    assert "#fig(" in rest and "#fig(" not in head
    assert rest.index("#fig(") < rest.index("display;")
    assert out.rstrip().endswith("]))")


def test_unterminated_role_fence_raises():
    with pytest.raises(ValueError, match="role"):
        conv("::: claim\n1. A method.")


def test_notes_head_and_numbered_note():
    md = ("### Notes\n\n"
          "**1. The reasoning must be explicit.** *In re NuVasive, Inc.*, 842 F.3d 1376.")
    out = conv(md)
    assert "#notes-head()" in out
    # a "." after a digit is escaped ("1." would start an enum)
    assert ('#note("1", [The reasoning must be explicit.], '
            '[#emph[In re NuVasive, Inc.], 842 F.3d 1376\\.])') in out


def test_note_lead_with_italics():
    out = conv("**3. *KSR* reaches design patents.** Body.")
    assert out.strip().startswith('#note("3", [#emph[KSR] reaches design patents')


def test_unnumbered_lead_in():
    out = conv("**Inducement.** The second form of liability.")
    assert out.strip() == "#strong[#emph[Inducement.]] The second form of liability."


def test_figure_attrs(tmp_path):
    _png(tmp_path / "figures" / "fig1.png")
    md = ('![The knob, four views](figures/fig1.png "Hotchkiss knob")'
          '{width=0.6 credit="U.S. Patent No. 2,197"}')
    out = conv(md, tmp_path)
    m = re.search(r'#fig\("([^"]+)", 60%, \[(.*?)\], \[(.*?)\], "(.*?)"\)', out)
    assert m, out
    assert m.group(1) == str((tmp_path / "figures" / "fig1.png").resolve())
    assert m.group(2) == "Hotchkiss knob"
    assert "Patent No" in m.group(3)
    assert m.group(4) == "The knob, four views"


def test_figure_root_relative(tmp_path):
    _png(tmp_path / "content" / "figures" / "fig1.png")
    out = conv("![alt](../figures/fig1.png)", tmp_path / "content" / "units",
               root=tmp_path)
    assert '#fig("/content/figures/fig1.png", none, [alt], none, "alt")' in out


def test_figure_empty_title_has_no_caption(tmp_path):
    _png(tmp_path / "f.png")
    out = conv('![alt text](f.png "")', tmp_path)
    assert re.search(r'#fig\("[^"]+", none, none, none, "alt text"\)', out)


def test_figure_without_alt_raises(tmp_path):
    _png(tmp_path / "f.png")
    with pytest.raises(AltTextMissing):
        conv("![](f.png)", tmp_path)


def test_figure_missing_file_raises(tmp_path):
    with pytest.raises(ValueError, match="nope.png"):
        conv("![alt](nope.png)", tmp_path)


def test_footnote_definition_becomes_footnote():
    md = ("## Adams v. Us, 383 U.S. 39 (1966)\n\n"
          "Such cells cannot be used.[5] For these reasons we hold.\n\n"
          "NOTES\n\n"
          "[5] The standard text in the art states it.")
    out = conv(md)
    assert 'used.#footnote(numbering: n => "5")[The standard text in the art states it.] For' in out
    # the definition paragraph leaves the flow
    assert "\n[5]" not in out and "\\[5\\] The standard" not in out


def test_markdown_footnote_definition_becomes_footnote():
    out = conv("Text here.[^n-2]\n\n[^n-2]: A markdown footnote.")
    assert '#footnote(numbering: n => "2")[A markdown footnote' in out
    assert "\\[\\^" not in out


def test_footnote_scoped_per_case():
    md = ("## A v. B, 1 U.S. 1 (1900)\n\nFirst.[4]\n\n[4] Note of A.\n\n"
          "## C v. D, 2 U.S. 2 (1901)\n\nSecond.[4]\n\n[4] Note of C.")
    out = conv(md)
    assert out.index("Note of A") < out.index("Second")
    assert out.count("#footnote(") == 2


def test_unanchored_footnote_definition_stays_a_paragraph():
    out = conv("## A v. B, 1 U.S. 1 (1900)\n\nNo marker here.\n\n[6] Orphan definition.")
    assert "#footnote" not in out
    assert "\\[6\\] Orphan definition" in out


def test_table():
    md = "| Case | Year |\n|---|---|\n| *Graham* | 1966 |\n| KSR | 2007 |"
    out = conv(md)
    assert out.strip().startswith("#table(columns: 2,")
    assert "table.header([Case], [Year])" in out
    assert "[#emph[Graham]], [1966]" in out


def test_bullet_list():
    md = "- **(A) Combining known elements.** Each element.\n- Plain second item."
    out = conv(md)
    assert out.strip().startswith("#list(")
    assert "[#strong[#emph[(A) Combining known elements" in out
    assert "[Plain second item" in out
    assert out.count("#list(") == 1


def test_numbered_list_keeps_its_numbers():
    out = conv("1. it is from the same field; or\n2. it is reasonably pertinent.")
    assert out.strip().startswith("#enum(")
    assert "enum.item(1)[it is from the same field; or]" in out
    assert "enum.item(2)[it is reasonably pertinent" in out


def test_ellipsis_line():
    out = conv("First paragraph.\n\n. . .\n\nSecond paragraph.")
    assert "\n#ellipsis(\". . .\")\n" in out


def test_rule_and_pagebreak():
    out = conv("A.\n\n---\n\n\\newpage\n\nB.")
    assert "#line(" in out and "#pagebreak()" in out


def test_paragraphs_one_per_line():
    out = conv("First line.\nSecond line.")
    assert "First line.\n\nSecond line." in out


# --- escaping ---------------------------------------------------------------

SPECIALS = ["#", "$", "@", "<", ">", "~", "_", "\\", "[", "]", "=", "/", "--",
            "*", "`", "+", "-", "'", '"']


@pytest.mark.requires_typst
@pytest.mark.parametrize("ch", SPECIALS)
def test_escape_specials(tmp_path, ch):
    text = f"a {ch} b{ch}c {ch}{ch} d"
    got = _flat(_compile_text(tmp_path, escape(text)))
    expect = text
    if ch in ("'", '"'):  # Typst sets straight quotes curly; verify tolerates it
        got = got.replace("\u2019", "'").replace("\u2018", "'") \
                 .replace("\u201c", '"').replace("\u201d", '"')
    assert got == expect


LEGAL = [
    "35 U.S.C. § 102(a)(1)",
    "J.A. 10638:17-19",
    "[*]",
    "<https://example.com>",
    "https://example.com/a//b",
    "user@example.com",
    "Claim 1 -- the 'means' clause",
    "obvious. . . to provide... the device",
    "x = y + z; a ~ b; #1; $5; a_b; *x*; //c; /*d*/",
    "1. The court held",
    "- item in prose",
    "+ plus at start",
    "= heading at start",
    "/ term: at start",
    "-?soft and ---em",
]


@pytest.mark.requires_typst
@pytest.mark.parametrize("text", LEGAL)
def test_escape_legal_strings_round_trip(tmp_path, text):
    got = _flat(_compile_text(tmp_path, escape(text)))
    got = got.replace("\u00a0", " ").replace("\u2019", "'").replace("\u2018", "'")
    assert got == text


@pytest.mark.requires_typst
def test_converted_document_round_trips(tmp_path):
    """Whole-converter round trip: plain paragraphs, emphasis and a
    footnote compile and print their text unchanged."""
    md = ("Section 102(a)(1) of 35 U.S.C. bars it; see *Graham*, 383 U.S. at 17-18.\n"
          "1. The court held a line may start with a number.\n"
          "Visit <https://example.com> or user@example.com; [*] stays.\n"
          "*Amazon*.com and *f*(x) and **bold**.")
    typ = conv(md)
    got = _flat(_compile_text(tmp_path, typ)).replace("\u00a0", " ")
    assert "Section 102(a)(1) of 35 U.S.C. bars it; see Graham, 383 U.S. at 17-18." in got
    assert "1. The court held a line may start with a number." in got
    assert "Visit <https://example.com> or user@example.com; [*] stays." in got
    assert "Amazon.com and f(x) and bold." in got


@pytest.mark.requires_typst
def test_line_start_enum_markers_literal(tmp_path):
    """Inside an opinion (case scope), a line starting "1." or "- " is
    prose and prints literally, also under an opinion subhead."""
    md = ("## A v. B, 1 U.S. 1 (1900)\n\n"
          "JUSTICE CLARK delivered the opinion of the Court.\n\n"
          "1. The court below erred.\n"
          "- item in the opinion\n\n"
          "### Discussion\n\n"
          "2. The court again.\n"
          "- another item")
    typ = conv(md)
    assert "#enum" not in typ and "#list" not in typ
    body = typ[typ.index("1\\. The court"):]
    body = body.replace("#subhead(3, [Discussion])", "Discussion")
    got = _flat(_compile_text(tmp_path, body))
    assert got == ("1. The court below erred. - item in the opinion Discussion "
                   "2. The court again. - another item")


def test_case_scope_ends_at_non_case_heading():
    md = ("## A v. B, 1 U.S. 1 (1900)\n\nOpinion.\n\n"
          "## Notes on the case\n\n1. A question.\n- A point.")
    typ = conv(md)
    assert "#enum(enum.item(1)[A question.])" in typ
    assert "#list([A point.])" in typ


@pytest.mark.requires_typst
def test_fence_bodies_keep_line_start_markers_literal(tmp_path):
    md = (":::statute Label\n1. The court\n\n- item\n:::\n\n"
          "::: claim\n1. The court\n- item\n:::")
    typ = conv(md)
    assert "#enum" not in typ and "#list" not in typ
    statute = re.search(r"#statute\(.*?\n\]\)", typ, re.S).group(0)
    inner = ['#import "book.typ": statute, st-para\n'
             '#show: body => { set text(font: "Baskervville"); body }\n' + statute]
    # the claim's number is split off to hang: its paragraphs print the
    # same characters through the template
    import shutil
    from casebook.typst.render import BOOK_TEMPLATE
    shutil.copyfile(BOOK_TEMPLATE, tmp_path / "book.typ")
    claim = re.search(r"#claim\(.*\)", typ, re.S).group(0)
    inner.append('#import "book.typ": claim\n' + claim)
    assert len(inner) == 2
    for i, chunk in enumerate(inner):
        got = _flat(_compile_text(tmp_path, chunk, name=f"c{i}"))
        assert got.replace("STATUTE: Label ", "") == "1. The court - item"


def test_footnote_marker_consumed_once():
    """A recurring [4] gets one footnote; later occurrences stay literal."""
    md = ("## A v. B, 1 U.S. 1 (1900)\n\nFirst.[4] Again [4] here.\n\n"
          "Later see [4].\n\n[4] The note.")
    typ = conv(md)
    assert typ.count("#footnote(") == 1
    assert "Again \\[4\\] here" in typ
    assert "Later see \\[4\\]." in typ


def test_tex_double_quotes():
    out = conv("He said ``plainly'' and left.")
    assert "\u201cplainly\u201d" in out
    assert "#raw" not in out


def test_section_sign_nbsp():
    assert escape("§ 103") == "§~103"
    assert escape("§§ 102 and 103") == "§§~102 and 103"
    assert "§~103" in conv("Under § 103 the claim fails.")


def test_apostrophe_before_digit():
    assert "\u2019798" in escape("the '798 patent")
    assert "\u2019798" in conv("The '798 patent.")


def test_tex_quotes():
    out = conv("He asked `x' and left.")
    assert "\u2018x\u2019" in out
    assert "`" not in out.replace("\\`", "")


def test_code_span_is_raw():
    out = conv("See `law.cornell.edu/uscode` for text.")
    assert '#raw("law.cornell.edu/uscode")' in out


@pytest.mark.requires_typst
def test_converter_changes_no_text(tmp_path):
    """The printed words equal the markdown words (modulo markup)."""
    md = "Justice CLARK said the '798 clamp at 17-19 was old. . . . *Id.* at 5."
    got = _flat(_compile_text(tmp_path, re.sub(r"^#judge\(\[|\]\)\s*$", "", conv(md).strip())))
    got = got.replace("\u2019", "'")
    assert got == "Justice CLARK said the '798 clamp at 17-19 was old. . . . Id. at 5."


@pytest.mark.requires_typst
def test_footnote_call_compiles_with_original_number(tmp_path):
    md = "Such cells cannot be used.[5] We hold.\n\n[5] The standard text."
    got = _flat(_compile_text(tmp_path, conv(md)))
    assert got.startswith("Such cells cannot be used.5 We hold.")
    assert got.endswith("5The standard text.") or got.endswith("5 The standard text.")


@pytest.mark.requires_typst
def test_quote_after_digit_is_not_a_prime(tmp_path):
    """Typst's smart quotes set a quote after a digit as a prime (U+2032,
    U+2033), which Baskervville lacks; found in Part 4 ("1970's").
    Digit + apostrophe + letter is an apostrophe (U+2019). Any other quote
    after a digit (an inch or foot mark, a closing quote) is escaped and
    prints straight, as the source has it."""
    assert escape("the 1970's and A11's") == "the 1970\u2019s and A11\u2019s"
    assert escape("a 5\" pipe, a 10' pole") == "a 5\\\" pipe, a 10\\' pole"
    assert escape('called "1966".') == 'called "1966\\".'
    got = _flat(_compile_text(
        tmp_path, escape("in the 1970's, a 5\" pipe and a 10' pole; \"Sample 11\"")))
    assert "\u2032" not in got and "\u2033" not in got
    assert got.startswith("in the 1970\u2019s, a 5\" pipe and a 10' pole;")
    assert got.endswith("Sample 11\"")


@pytest.mark.parametrize("head", ["### Notes", "### NOTES", "#### Notes"])
def test_notes_head_ends_case_scope(head):
    """Notes are apparatus, not opinion text: lists after a Notes head
    render as lists even when it directly follows a case."""
    md = ("## A v. B, 1 U.S. 1 (1900)\n\nOpinion.\n\n1. In the opinion.\n\n"
          f"{head}\n\n1. A question.\n- A point.")
    typ = conv(md)
    assert "1\\. In the opinion." in typ
    assert "#enum(enum.item(1)[A question.])" in typ
    assert "#list([A point.])" in typ


def test_paragraph_after_block_quote_is_noindent():
    # Ruling 4: text after a block quote continues the paragraph and is set
    # without a first-line indent; later paragraphs are indented as usual.
    md = "::: quote\nQuoted words.\n:::\n\nand so it continues.\n\nNext paragraph."
    out = conv(md)
    assert "#noindent([and so it continues.])" in out
    assert "\n\nNext paragraph." in out
    md = "> Quoted words.\n\nand so it continues."
    assert "#noindent([and so it continues.])" in conv(md)


def test_noindent_only_after_block_quote():
    out = conv("::: claim\n1. A claim.\n:::\n\nThe claim is long.")
    assert "#noindent" not in out


# --- fix round 2: characters after inline calls, nested emphasis, claims ---

AFTER_CALL = [";", ",", ".", ":", ")", "]", "'"]


@pytest.mark.requires_typst
@pytest.mark.parametrize("ch", AFTER_CALL)
def test_char_after_emphasis_and_footnote_prints(tmp_path, ch):
    """Typst consumes a ";" that ends an embedded expression; every
    character after an inline call must print literally. Found in Part 0:
    "(*Ariad*, *Amgen*; Part 2)" printed "Amgen Part 2"."""
    md = (f"(*Ariad*{ch} x) **bold**{ch} y[5]{ch} z\n\n[5] Note.")
    got = _flat(_compile_text(tmp_path, conv(md)))
    got = got.replace("\u2019", "'")
    assert got.startswith(f"(Ariad{ch} x) bold{ch} y5{ch} z"), got


@pytest.mark.requires_typst
@pytest.mark.parametrize("ch", AFTER_CALL)
def test_char_after_smallcaps_prints(tmp_path, ch):
    out = conv(f"Justice KENNEDY{ch} delivered the opinion.")
    inner = re.search(r"#judge\(\[(.*)\]\)", out, re.S).group(1)
    got = _flat(_compile_text(tmp_path, inner)).replace("\u2019", "'")
    assert got == f"Justice KENNEDY{ch} delivered the opinion."


def test_semicolon_after_italic_in_table(tmp_path):
    out = conv("| Case |\n|---|\n| *Metallizing*; *Celanese* |")
    cells = out[out.index("table.header"):]
    assert "#emph[Metallizing]\\;" in cells


def test_bold_lead_with_nested_italic_closed_by_triple_star():
    out = conv("**4. After *Medicines Co.*** The on-sale bar.")
    assert '#note("4", [After #emph[Medicines Co.]], [The on\\-sale bar.])' in out


@pytest.mark.requires_typst
def test_nested_italic_in_bold_compiles(tmp_path):
    md = ("**After *Medicines Co.*** Body one.\n"
          "Text **bold *ital*** more and ***both*** end.")
    out = conv(md)
    got = _flat(_compile_text(tmp_path, out))
    assert "*" not in got
    assert got == "After Medicines Co. Body one. Text bold ital more and both end."


@pytest.mark.requires_typst
def test_claim_fence_has_no_statute_label(tmp_path):
    from casebook.typst.render import render_typst_pdf
    md = (":::claim Claim 1 of the '798 patent\n"
          "1. A clamp for vibrating shank plows, comprising:\n"
          "a spring.\n:::")
    out = conv(md)
    assert "#statute" not in out and out.strip().startswith("#claim(")
    pdf = render_typst_pdf("# Part 9 — Test\n\n" + md, tmp_path / "c.pdf",
                           "Part 9 — Test", "v1", base_dir=tmp_path)
    with pymupdf.open(pdf) as doc:
        text = "".join(p.get_text() for p in doc)
    assert "STATUTE" not in text
    assert "Claim 1 of the" in text and "A clamp for vibrating" in text


# --- fix round 3: bold-italic case names, same-scope footnote numbers ---

@pytest.mark.requires_typst
@pytest.mark.parametrize("after,expect", [
    (", 416 U.S. 470", "Kewanee Oil Co. v. Bicron Corp., 416 U.S. 470"),
    (". Next.", "Kewanee Oil Co. v. Bicron Corp.. Next."),
    ("; see also", "Kewanee Oil Co. v. Bicron Corp.; see also"),
    (" next", "Kewanee Oil Co. v. Bicron Corp. next"),
])
def test_bold_italic_case_name_keeps_following_text(tmp_path, after, expect):
    """`***Case***,` is not a lead-in label: no space is inserted before the
    comma, and the name stays bold italic (no roman flip)."""
    md = f"***Kewanee Oil Co. v. Bicron Corp.***{after}"
    out = conv(md)
    assert "#emph[#emph[" not in out
    assert _flat(_compile_text(tmp_path, out)) == expect


@pytest.mark.requires_typst
def test_same_scope_footnotes_bind_in_document_order(tmp_path):
    """A majority and a dissent under one heading both define [1]: each
    marker takes the next definition after it, both print as 1."""
    md = ("## A v. B, 1 U.S. 1 (1900)\n\n"
          "Majority text.[1] More.\n\n"
          "[1] Majority note.\n\n"
          "JUSTICE WHITE, dissenting.\n\n"
          "Dissent text.[1] End.\n\n"
          "[1] Dissent note.")
    out = conv(md)
    assert out.count("#footnote(") == 2
    first = out.index("Majority text.")
    assert out.index("Majority note") < out.index("Dissent text.")
    assert out.index("Dissent note") > out.index("Dissent text.")
    assert first < out.index("Majority note")
    body = out[out.index("Majority text."):]
    body = re.sub(r"#judge\(\[(.*?)\]\)", r"\1", body)
    got = _flat(_compile_text(tmp_path, body))
    assert got.startswith("Majority text.1 More.")
    assert "Dissent text.1 End." in got
    assert got.endswith("1Majority note. 1Dissent note.") or \
        got.endswith("1 Majority note. 1 Dissent note.")


# --- closing quotes Typst's smart quotes would open ------------------------------

QUOTE_CASES = [
    # after an inline call, followed by a space: Typst set an opening mark
    ('The *Graham*" and *Deere*", then.', "The Graham\u201d and Deere\u201d, then."),
    ("It was **bold**' here.", "It was bold\u2019 here."),
    # the source's space between nested quotes (Adams n.5)
    ("is 'None.' \" Vinal, Primary Batteries.",
     "is \u2018None.\u2019 \u201d Vinal, Primary Batteries."),
    # unchanged: openers, apostrophes, inch marks, quotes inside words
    ('He said "a \'b\' c" d.', "He said \u201ca \u2018b\u2019 c\u201d d."),
    ("the students' books and don't.", "the students\u2019 books and don\u2019t."),
    ('a 5" gap', 'a 5" gap'),
    ('("quoted") and \u2014"dash"', "(\u201cquoted\u201d) and \u2014\u201cdash\u201d"),
]


@pytest.mark.requires_typst
@pytest.mark.parametrize("md,want", QUOTE_CASES)
def test_closing_quotes_compile_as_closing(tmp_path, md, want):
    got = _flat(_compile_text(tmp_path, conv(md).strip()))
    assert got == want


@pytest.mark.requires_typst
def test_quote_across_paragraphs_closes(tmp_path):
    md = ('"The first paragraph of a long quotation runs on.\n\n'
          '"The second paragraph ends it *here*." Then the court.')
    got = _flat(_compile_text(tmp_path, conv(md)))
    assert got == ("\u201cThe first paragraph of a long quotation runs on. "
                   "\u201cThe second paragraph ends it here.\u201d Then the court.")


@pytest.mark.requires_typst
def test_closing_quote_after_footnote_marker(tmp_path):
    md = ('## A v. B, 1 U.S. 1 (1900)\n\n'
          '"The words end here.[4]" And the court went on.\n\n[4] The note.')
    typ = conv(md)
    body = next(l for l in typ.split("\n\n") if "The words" in l)
    got = _flat(_compile_text(tmp_path, body))
    assert "here.4\u201d And" in got, got


def test_second_numbered_claim_in_span_is_a_new_preamble():
    md = ("::: claim\n7. A portable electronic device, comprising:\n"
          "a touch-sensitive display;\n"
          "1. said display being a screen;\n"
          "8. The device of claim 7, further comprising a sensor.\n:::")
    out = conv(md).strip()
    assert out.count("(num: ") == 2
    assert "(num: [8\\.], pre: [The device of claim 7, further comprising a sensor.])" in out
    # a numbered paragraph that starts lower case is an element
    assert "([1\\.], [said display being a screen;])" in out


@pytest.mark.parametrize("para,label", [
    ("(A) matching a profile;", "(A)"),
    ("(iv) the fourth step;", "(iv)"),
    ("a. a support;", "a."),
    ("ii. the second step;", "ii."),
    ("[b] a bracket;", "[b]"),
    ("A. B. Dick device was known.", None),   # a name, not a label
    ("(vv) not a numeral;", None),
    ("iiii. not a numeral;", None),
    ("A. Matching with a capital;", None),
])
def test_claim_element_labels(para, label):
    out = conv(f"::: claim\n1. A method comprising:\n{para}\n:::").strip()
    if label is None:
        assert "(none, [" in out, out
    else:
        assert f"([{escape(label)}], [" in out, out


def test_spaced_claim_label_does_not_steal_real_footnote():
    md = ('A device comprising a component labeled [1] in the drawing.\n\n'
          'The court relied on the testimony.[1]\n\n[1] The witness testified.')
    typ = conv(md)
    assert r'labeled \[1\] in the drawing' in typ
    assert 'testimony.#footnote(numbering: n => "1")' in typ


def test_spaced_quantity_does_not_bind_to_unrelated_definition():
    typ = conv('The claim requires [3] teeth.\n\n[3] The retained note.')
    assert r'\[3\] teeth' in typ
    assert '#footnote(' not in typ


def test_title_case_dyk_is_a_judge_but_narrative_is_prose():
    attributed = conv('Dyk, Circuit Judge, concurring in part and dissenting in part.')
    assert attributed.startswith('#judge(')
    ordinary = conv('Writing for a five-member plurality, Judge Lourie concluded the claims were invalid.')
    assert not ordinary.startswith('#judge(')


# --- figure-titling heads and component marks ---------------------------------

def test_figure_head_kept_with_its_figure(tmp_path):
    _png(tmp_path / "f.png")
    md = ("### Figure 3.4 — Priority of inventors\n\nWhen inventors claim it, the first wins.\n\n"
          "![Timeline](f.png)\n\nAfter the figure.\n")
    out = conv(md, tmp_path)
    assert out.startswith("#figure-group(3, [Figure 3\\.4 — Priority of inventors], "
                          "([When inventors claim it, the first wins.], ), (")
    assert "#fig(" not in out and "After the figure." in out


def test_figure_head_with_long_text_is_a_plain_subhead(tmp_path):
    _png(tmp_path / "f.png")
    paras = "\n\n".join(f"Paragraph {k}." for k in range(4))
    out = conv(f"### Figure 3.4 — Long\n\n{paras}\n\n![Timeline](f.png)\n", tmp_path)
    assert "#figure-group" not in out and out.startswith("#subhead(3,")
    out = conv("### Figure 3.4 — Then a head\n\nText.\n\n### Notes\n\n![T](f.png)\n", tmp_path)
    assert "#figure-group" not in out


def test_component_marks(tmp_path):
    md = "# Part 4 — Nonobviousness\n\nIntro text.\n\n# 4.1 Origins\n\nMore text.\n"
    out = conv(md, tmp_path, marks={0: "c1", 4: "c2"})
    blocks = out.strip().split("\n\n")
    assert blocks[0].startswith("#part-opener(") and blocks[1] == '#cb-mark("c1")'
    assert blocks[3] == '#cb-mark("c2")' and blocks[4].startswith("#section(")
    assert conv(md, tmp_path) == conv(md, tmp_path, marks=None)
    assert "cb-mark" not in conv(md, tmp_path)


def test_mark_does_not_break_noindent_after_quote(tmp_path):
    md = "> A quoted passage.\n\nand so it continues.\n"
    assert "#noindent(" in conv(md, tmp_path, marks={2: "c9"})


def test_notes_on_head_is_a_notes_head_with_full_title():
    out = conv("### Notes on lost profits\n\n**1. A point.** Text.")
    assert "#notes-head(title: [Notes on lost profits])" in out
    assert "#subhead" not in out
    # plain "Notes" keeps its fixed form
    assert "#notes-head()" in conv("### Notes\n\n**1. A point.** Text.")


def test_singular_note_heads_stay_subheads():
    for head in ("Note on Willis Electric", "Note: the cathedral and its critics"):
        out = conv(f"### {head}\n\nProse.")
        assert "#notes-head" not in out and "#subhead(3" in out
