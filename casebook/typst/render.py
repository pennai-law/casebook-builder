"""Render assembled casebook markdown to a single-part PDF through Typst.

The markdown goes through `convert.markdown_to_typst`, is wrapped in the
conventional casebook template (`book.typ`) and is compiled with
`toolchain.compile_typst` against the content root (`compile_root`). The
source and template are written in a private temporary root containing
only the image assets used by this build. The PDF and a debug copy of the
source go to the requested path.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from casebook.figures import IMAGE_RE
from casebook.typst.convert import PART_HEADING_RE, markdown_to_typst, tstr
from casebook.typst.toolchain import compile_typst, eval_typst

BOOK_TEMPLATE = Path(__file__).resolve().parent / "book.typ"
# The engine credit icon (copyright page); copied beside the template so
# book.typ can place it by its bare name.
CREDIT_ICON = Path(__file__).resolve().parent.parent / "assets" / "casebook-builder-icon-mono.svg"


BUILD_DIR = ".typst-build"


class FigureOutsideRoot(ValueError):
    """A figure lies outside any directory the content shares with it."""


def _figure_paths(markdown: str, base_dir: Path) -> list[Path]:
    paths = []
    for line in markdown.splitlines():
        m = IMAGE_RE.match(line.strip())
        if m:
            paths.append((base_dir / m.group("src")).resolve())
    return paths


def compile_root(markdown: str, base_dir: Path) -> Path:
    """The Typst --root: the content root, the deepest directory holding
    base_dir and every figure the markdown places (figures sit beside the
    content tree, "../figures/x.png"). Never the filesystem root: a figure
    that shares nothing deeper with base_dir is an error."""
    base_dir = base_dir.resolve()
    figures = _figure_paths(markdown, base_dir)
    root = Path(os.path.commonpath([str(base_dir), *(str(f.parent) for f in figures)]))
    if root == Path(root.anchor):
        outside = [str(f) for f in figures
                   if Path(os.path.commonpath([str(base_dir), str(f)])) == root]
        raise FigureOutsideRoot(
            f"figure(s) outside the content tree of {str(base_dir)!r}: "
            + ", ".join(outside))
    return root


def running_part_title(title: str) -> str:
    """"Part 4 — Nonobviousness" -> "Part 4. Nonobviousness", the left-hand
    running head; any other title is used as given."""
    m = PART_HEADING_RE.match(title.strip())
    return f"Part {m.group('number')}. {m.group('title').strip()}" if m else title


def strip_for_kdp(pdf: Path) -> None:
    """KDP interior file: no metadata, no XMP, no bookmarks, no annotations
    and no links (Typst links each footnote marker to its entry, and
    page.annots() does not list links)."""
    import pymupdf
    fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=pdf.parent)
    os.close(fd)
    try:
        with pymupdf.open(pdf) as doc:
            doc.set_metadata({})
            doc.del_xml_metadata()
            doc.set_toc([])
            for page in doc:
                for link in page.get_links():
                    page.delete_link(link)
                for annot in list(page.annots()):
                    page.delete_annot(annot)
            doc.save(tmp, garbage=3, deflate=True)
        os.replace(tmp, pdf)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def compile_private(source_text: str, out_path: Path, root: Path, figures: list[Path],
                    asset_bytes: dict[Path, bytes] | None = None,
                    query: str | None = None,
                    inputs: dict[str, str] | None = None) -> tuple[list[str], object]:
    """Compile `source_text` (which imports the book template) to
    `out_path` in a private temporary root holding only the template and
    immutable copies of `figures` (paths under `root`). Even simultaneous
    builds never share generated files. A debug copy of the source goes
    beside the PDF (`.typ`). With `query`, also evaluate that Typst
    expression against the same document (`toolchain.eval_typst`) and
    return its value. Returns (warnings, query value or None)."""
    out_path = Path(out_path)
    value = None
    with tempfile.TemporaryDirectory(prefix="casebook-typst-") as temporary:
        private_root = Path(temporary)
        build = private_root / BUILD_DIR
        build.mkdir()
        for figure in dict.fromkeys(figures):
            target = private_root / figure.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(asset_bytes[figure] if asset_bytes is not None
                               else figure.read_bytes())
        shutil.copyfile(BOOK_TEMPLATE, build / BOOK_TEMPLATE.name)
        shutil.copyfile(CREDIT_ICON, build / CREDIT_ICON.name)
        source = build / f"{out_path.stem}.typ"
        source.write_text(source_text, encoding="utf-8")
        typst_warnings = compile_typst(source, out_path, private_root, inputs)
        if query is not None:
            value = eval_typst(source, private_root, query, inputs)
        # The debug source records the exact generated text. Its template
        # lives in the installed engine and its assets belong to this run.
        shutil.copyfile(source, out_path.with_suffix(".typ"))
    return typst_warnings, value


def render_typst_pdf(
    markdown: str,
    out_path: Path,
    title: str,
    version: str,
    base_dir: Path | None = None,
    kdp: bool = False,
    warnings: list[str] | None = None,
    *,
    asset_bytes: dict[Path, bytes] | None = None,
    strip_kdp: bool = True,
    options=None,
) -> Path:
    """Render assembled markdown to a part PDF at `out_path` (title and
    version on the title page and draft line), resolving figures against
    `base_dir`; `kdp` sets the print interior.

    With `kdp=False` (a review draft) every page carries
    "Draft · {title} · {version}" in 7 pt at its foot. With `kdp=True` the
    draft line is dropped and metadata, XMP and bookmarks are stripped.
    Neither prints a cover page. Typst's own warnings are appended to
    `warnings` when a list is passed.
    """
    out_path = Path(out_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    base_dir = Path(base_dir).resolve() if base_dir is not None else Path.cwd()

    # Generate root-relative references from the original content paths,
    # then compile against a private root containing their immutable copies.
    # Even simultaneous builds of the same unit never share generated files.
    root = compile_root(markdown, base_dir)
    if options is None:
        from casebook.editorial import resolve
        options = resolve()
    body = markdown_to_typst(markdown, base_dir, root=root, omission_mark=options.omission_mark,
                             court_line=options.case_heading_court_line)
    figures = _figure_paths(markdown, base_dir)
    draft = "none" if kdp else tstr(f"Draft \u00b7 {title} \u00b7 {version}")
    source_text = (f'#import "{BOOK_TEMPLATE.name}": *\n'
                   f"#show: book.with(part-title: {tstr(running_part_title(title))}, "
                   f"draft: {draft})\n\n" + body)
    typst_warnings, _ = compile_private(source_text, out_path, root, figures, asset_bytes,
                                        inputs=options.typst_inputs())
    if warnings is not None:
        warnings.extend(typst_warnings)
    if kdp and strip_kdp:
        strip_for_kdp(out_path)
    return out_path
