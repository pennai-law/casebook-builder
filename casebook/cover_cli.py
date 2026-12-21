"""`casebook cover`: argument handling for the cover command (casebook/cover.py).

    casebook cover <manifest> --pages N [--paper white|cream] [--trim T] [--out DIR]
    casebook cover <manifest> --from-pdf interior.pdf [...]
    casebook cover --check cover.pdf --pages N [--trim 7x10] [--paper white] [--report FILE]
"""
from __future__ import annotations

import argparse
from pathlib import Path

from casebook.cover import (
    SPINE_PER_PAGE_IN, TRIMS_IN, CoverError, build_cover, check_page_range,
    page_count_from_pdf, padded_page_count, trim_from_pdf,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="casebook cover",
        description="Build a KDP paperback cover wrap (back, spine and front on one page) "
                    "from a manifest's cover: block, and check it; or, with --check, "
                    "check an existing cover PDF.")
    parser.add_argument("manifest", type=Path, nargs="?",
                        help="volume (or unit) manifest with an optional cover: block")
    count = parser.add_mutually_exclusive_group()
    count.add_argument("--pages", type=int, help="interior page count (odd counts are "
                       "padded by one blank page, as KDP does)")
    count.add_argument("--from-pdf", type=Path, help="read the page count and the trim from the interior PDF")
    parser.add_argument("--paper", choices=sorted(SPINE_PER_PAGE_IN), default="white")
    parser.add_argument("--trim", choices=list(TRIMS_IN), default=None,
                        help="override the trim (default: the --from-pdf interior's page size, else "
                             "cover.trim, else the manifest's editorial layout trim, else "
                             "7x10); must agree with --from-pdf")
    parser.add_argument("--spine-text-min-pages", type=int, default=None,
                        help="page count below which the spine carries no text (default 80)")
    parser.add_argument("--out", type=Path, default=None,
                        help="output directory (default: <manifest dir>/build/<id>-cover)")
    parser.add_argument("--check", type=Path, default=None, metavar="COVER_PDF",
                        help="only check this cover PDF (needs --pages or --from-pdf)")
    parser.add_argument("--report", type=Path, default=None,
                        help="with --check: where to write the JSON report "
                             "(default: <cover stem>-check.json beside the PDF)")
    return parser


def _print_findings(report: dict) -> None:
    for f in report["findings"]:
        print(f"[{f['severity']}] {f['check']}: {f['message']}")


def run_cover(args: list[str], input_errors: tuple) -> int:
    parser = _parser()
    opts = parser.parse_args(args)
    if opts.pages is None and opts.from_pdf is None:
        parser.error("give --pages N or --from-pdf INTERIOR.pdf")
    try:
        pages = opts.pages if opts.pages is not None else page_count_from_pdf(opts.from_pdf)
        interior_trim = trim_from_pdf(opts.from_pdf) if opts.from_pdf is not None else None
        check_page_range(pages)
        if opts.check is not None:
            return _check_only(opts, pages, interior_trim)
        if opts.manifest is None:
            parser.error("give a manifest to build from (or --check COVER_PDF)")
        out_dir = opts.out
        if out_dir is None:
            import yaml
            data = yaml.safe_load(opts.manifest.read_text()) or {}
            out_dir = opts.manifest.resolve().parent / "build" / f"{data.get('id', 'book')}-cover"
        report = build_cover(opts.manifest, out_dir, pages=pages, paper=opts.paper,
                             trim=opts.trim, spine_text_min_pages=opts.spine_text_min_pages,
                             interior_trim=interior_trim)
    except (CoverError, *input_errors) as exc:
        print(f"cover failed: {exc}")
        return 1
    _print_findings(report)
    g = report["geometry"]
    for note in report["notes"]:
        print(f"note: {note}")
    print(f"{g['trim']} trim, {g['paper']} paper, {g['pages']} pages: spine "
          f"{g['spine_in']:.6f} in, sheet {g['sheet_width_in']:.6f} x {g['sheet_height_in']:.2f} in "
          f"({g['sheet_width_pt']:.2f} x {g['sheet_height_pt']:.2f} pt)")
    out_dir = Path(out_dir)
    print(f"built {(out_dir / 'cover.pdf').resolve()}")
    print(f"preview {(out_dir / 'cover-preview.png').resolve()}")
    print(f"check {(out_dir / 'cover-check.json').resolve()}: passed")
    return 0


def _check_only(opts, pages: int, interior_trim: str | None = None) -> int:
    from casebook.cover import DEFAULT_SPINE_TEXT_MIN_PAGES, DEFAULT_TRIM
    from casebook.cover_check import check_cover, write_report
    if interior_trim and opts.trim and opts.trim != interior_trim:
        raise CoverError(f"--trim {opts.trim} conflicts with the interior PDF, which is "
                         f"{interior_trim}")
    report = check_cover(opts.check, pages=pages, trim=opts.trim or interior_trim or DEFAULT_TRIM,
                         paper=opts.paper,
                         spine_text_min_pages=opts.spine_text_min_pages
                         or DEFAULT_SPINE_TEXT_MIN_PAGES)
    path = opts.report or opts.check.with_name(f"{opts.check.stem}-check.json")
    write_report(report, path)
    _print_findings(report)
    padded, was_padded = padded_page_count(pages)
    if was_padded:
        print(f"note: {pages} pages is odd; checked as the {padded} pages KDP prints")
    print(f"cover check: {'passed' if report['passed'] else 'FAILED'} ({path.resolve()})")
    return 0 if report["passed"] else 1
