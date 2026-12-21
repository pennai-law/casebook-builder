"""A location marker reports the page its anchor text is printed on, even
when that text begins a page (Codex final review A2: Eibel 245/246,
Diehr footnote 345/346)."""
import shutil
from pathlib import Path

import pymupdf
import pytest

from casebook.typst.convert import loc_sentinel, markdown_to_typst, place_locs
from casebook.typst.render import BOOK_TEMPLATE
from casebook.typst.toolchain import compile_typst

S = loc_sentinel


@pytest.mark.parametrize("src, expect", [
    (f"invention. {S(0)}Eibel thus", 'invention. Eibel#cb-loc("a"); thus'),
    (f"in {S(0)}#emph[Diehr] improved", 'in #emph[Diehr]#cb-loc("a"); improved'),
    (f"x {S(0)}#emph[Illinois Tool]", 'x #emph[Illinois#cb-loc("a"); Tool]'),
    (f"rubber {S(0)}rubber\\-curing it", 'rubber rubber\\-curing#cb-loc("a"); it'),
    (f"{S(0)}{S(1)}For many", 'For#cb-loc("a");#cb-loc("b"); many'),
    (f"spec {S(0)}(#emph[Phillips v. AWH]", 'spec (#emph[Phillips#cb-loc("a"); v. AWH]'),
    (f"head]){S(0)}\n\nNext", 'head])#cb-loc("a");\n\nNext'),
    (f"end {S(0)}", 'end #cb-loc("a");'),
    (f"x {S(0)}word.", 'x #cb-loc("a");word.'),
    (f"x {S(0)}\u00a7~101 y", 'x #cb-loc("a");\u00a7~101 y'),
    (f"x {S(0)}a#super[1] b", 'x #cb-loc("a");a#super[1] b'),
    (f'#note("4", [After #emph[Celanese]\\.],{S(0)} [The court', '#note("4", [After #emph[Celanese]\\.],#cb-loc("a"); [The court'),
    (f'#note("4", [After {S(0)}#emph[Celanese]\\.], [The', '#note("4", [After #cb-loc("a");#emph[Celanese]\\.], [The'),
    (f"#emph[{S(0)}Chakrabarty] and", '#emph[Chakrabarty#cb-loc("a");] and'),
    (f"#emph[{S(0)}Auld], and", '#emph[#cb-loc("a");Auld], and'),
])
def test_markers_follow_first_word(src, expect):
    assert place_locs(src, ["a", "b"]) == expect


def test_text_unchanged_when_markers_removed():
    md = f"Opinion {S(0)}*Eibel* thus {S(1)}stands.\n\n{S(2)}Next para."
    with_locs = markdown_to_typst(md, Path("."), locs=["a", "b", "c"])
    without = markdown_to_typst(md, Path("."))
    import re
    assert re.sub(r'#cb-loc\("[^"]+"\);', "", with_locs) == without


@pytest.mark.requires_typst
def test_marker_at_page_start_reports_that_page(tmp_path):
    shutil.copyfile(BOOK_TEMPLATE, tmp_path / "book.typ")
    word = "lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor "
    ns = list(range(30, 90, 3))
    paras = [word[: n * 3] + " " + word * (n // 6) + f" {S(k)}Target{n} rest of text here and more words follow on."
             for k, n in enumerate(ns)]
    body = markdown_to_typst("\n\n".join(paras), tmp_path, locs=[f"t{n}" for n in ns])
    src = tmp_path / "doc.typ"
    src.write_text('#import "book.typ": cb-loc, toc-mode\n'
                   '#set page(width: 3in, height: 2in)\n#set par(justify: true)\n'
                   + "#pagebreak(weak: true)\n" + body.replace("\n\n", "\n\n#pagebreak(weak: true)\n")
                   + '\n#pagebreak()\n#context [#for m in query(<cb-loc>) '
                     '[#m.value=#m.location().page() ]]\n', encoding="utf-8")
    out = tmp_path / "doc.pdf"
    compile_typst(src, out, tmp_path)
    with pymupdf.open(out) as doc:
        pages = [p.get_text() for p in doc]
    reported = dict(x.split("=") for x in pages[-1].split())
    starts = 0
    for n in ns:
        actual = next(i + 1 for i, t in enumerate(pages[:-1]) if f"Target{n}" in t)
        starts += any(t.lstrip().startswith(f"Target{n}") for t in pages[:-1])
        assert int(reported[f"t{n}"]) == actual, f"Target{n}"
    assert starts >= 2, "fixture no longer puts a marker at a page start"
