"""Render assembled casebook markdown to a single-part PDF through Typst.

The markdown goes through `convert.markdown_to_typst`, is wrapped in the
a commercial casebook-style book template (`book.typ`) and is compiled with
`toolchain.compile_typst`. The Typst source is kept beside the PDF as
`<out>.typ`, with a copy of the template next to it, for debugging.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from casebook.figures import IMAGE_RE
from casebook.typst.convert import PART_HEADING_RE, markdown_to_typst, tstr
from casebook.typst.toolchain import compile_typst

BOOK_TEMPLATE = Path(__file__).resolve().parent / "book.typ"


def _figure_dirs(markdown: str, base_dir: Path) -> list[Path]:
    dirs = []
    for line in markdown.splitlines():
        m = IMAGE_RE.match(line.strip())
        if m:
            dirs.append((base_dir / m.group("src")).resolve().parent)
    return dirs


def compile_root(markdown: str, out_dir: Path, base_dir: Path) -> Path:
    """The Typst --root: the deepest directory holding the output (the .typ
    source and its template copy) and every figure the markdown places.
    Typst reads nothing outside its root, so figures that sit beside the
    content tree ("../figures/x.png") and an out_dir elsewhere both fit."""
    paths = [out_dir.resolve(), base_dir.resolve(), *_figure_dirs(markdown, base_dir)]
    return Path(os.path.commonpath([str(p) for p in paths]))


def running_part_title(title: str) -> str:
    """"Part 4 — Nonobviousness" -> "Part 4. Nonobviousness", the left-hand
    running head; any other title is used as given."""
    m = PART_HEADING_RE.match(title.strip())
    return f"Part {m.group('number')}. {m.group('title').strip()}" if m else title


def strip_for_kdp(pdf: Path) -> None:
    """KDP interior file: no metadata, no XMP, no bookmarks, no annotations."""
    import pymupdf
    with pymupdf.open(pdf) as doc:
        doc.set_metadata({})
        doc.del_xml_metadata()
        doc.set_toc([])
        for page in doc:
            for annot in list(page.annots()):
                page.delete_annot(annot)
        fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=pdf.parent)
        os.close(fd)
        doc.save(tmp, garbage=3, deflate=True)
    os.replace(tmp, pdf)


def render_typst_pdf(
    markdown: str,
    out_path: Path,
    title: str,
    version: str,
    base_dir: Path | None = None,
    kdp: bool = False,
) -> Path:
    """Render assembled markdown to a part PDF; same contract as
    `render.render_pdf`, plus `kdp`.

    With `kdp=False` (a review draft) every page carries
    "Draft · {title} · {version}" in 7 pt at its foot. With `kdp=True` the
    draft line is dropped and metadata, XMP and bookmarks are stripped.
    Neither prints a cover page.
    """
    out_path = Path(out_path).resolve()
    out_dir = out_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    base_dir = Path(base_dir).resolve() if base_dir is not None else Path.cwd()

    root = compile_root(markdown, out_dir, base_dir)
    body = markdown_to_typst(markdown, base_dir, root=root)

    template = out_dir / BOOK_TEMPLATE.name
    shutil.copyfile(BOOK_TEMPLATE, template)
    draft = "none" if kdp else tstr(f"Draft \u00b7 {title} \u00b7 {version}")
    source = out_path.with_suffix(".typ")
    source.write_text(
        f'#import "{template.name}": *\n'
        f"#show: book.with(part-title: {tstr(running_part_title(title))}, "
        f"draft: {draft})\n\n" + body,
        encoding="utf-8",
    )
    compile_typst(source, out_path, root)
    if kdp:
        strip_for_kdp(out_path)
    return out_path
