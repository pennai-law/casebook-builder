"""Command-line entry point for the casebook engine."""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

from casebook import __version__
from casebook.assemble import AnchorError
from casebook.build import RENDERERS, UnitError, build_unit, default_out_dir
from casebook.editorial import PRESETS, TRIMS, EditorialError, resolve
from casebook.kdp import DEFAULT_PAPER, PAPERS
from casebook.preview import render_preview
from casebook.specs import SpecError, load_spec
from casebook.timing import summarise
from casebook.typst.render import FigureOutsideRoot
from casebook.typst.toolchain import TypstError, TypstMissing

COMMANDS = ("fetch", "assemble", "verify", "render", "build", "preview",
            "build-volume", "preflight", "locate", "cover", "export-ai")
IMPLEMENTED = ("build", "preview", "build-volume", "preflight", "locate", "cover", "export-ai")

# Errors that mean "the operator's input is wrong", as opposed to a bug in
# the engine. AnchorError belongs here: a spec anchor that no longer matches
# the raw text is the commonest real authoring error there is, and because
# it is a plain ValueError it used to escape as a raw traceback and skip the
# timing summary.
from casebook.volume import VolumeError

INPUT_ERRORS = (UnitError, SpecError, AnchorError, OSError, EditorialError,
                TypstMissing, TypstError, FigureOutsideRoot, VolumeError)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="casebook", add_help=True)
    parser.add_argument("--version", action="store_true", help="print version and exit")
    parser.add_argument("command", nargs="?", choices=COMMANDS)
    parser.add_argument("args", nargs=argparse.REMAINDER)
    return parser


def _print_stage_table(summary: dict, note: bool = False) -> None:
    if not summary:
        print("  (no stages recorded)")
        return
    for stage_name, stats in summary.items():
        failure_note = f" -- {stats['failures']} FAILED" if stats["failures"] else ""
        print(
            f"  {stage_name}: {stats['count']} run(s), "
            f"{stats['seconds']}s total, {stats['mean_seconds']}s mean{failure_note}"
        )
    if note and "verify" in summary:
        print("  note: 'verify' checks the assembly candidate before rendering")


def _print_timing_summary(timing_log: Path, run_id: str) -> None:
    # The log is append-only and accumulates across every invocation ever
    # run against it, so a plain aggregate is a lifetime mean -- a re-run
    # after a fix would silently blend a broken attempt into what looks
    # like a clean number. This run's own cost is the default someone would
    # quote, so it prints first, scoped to `run_id`; the lifetime view is a
    # clearly labelled second section, not the default.
    print(f"this run ({run_id}):")
    _print_stage_table(summarise(timing_log, run_id=run_id), note=True)
    print("lifetime (all runs recorded in this log):")
    _print_stage_table(summarise(timing_log))


def _add_preset_flag(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--preset", choices=sorted(PRESETS), default=None,
        help="editorial preset for this run, in place of the one the manifests "
             "resolve to (their explicit editorial settings still apply)",
    )


def _run_build(args: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="casebook build", epilog=KDP_CONTRACT)
    parser.add_argument("unit", type=Path, help="path to the unit manifest (YAML)")
    parser.add_argument(
        "--out", type=Path, default=None,
        help="output directory for the rendered PDF (default: <content dir>/build)",
    )
    parser.add_argument(
        "--renderer", choices=RENDERERS, default="typst",
        help="page-setting back end; typst is the only one (the legacy reportlab "
             "renderer has been removed)",
    )
    parser.add_argument(
        "--kdp", action="store_true",
        help="KDP interior file: no draft line, metadata, bookmarks or links; "
             "KDP preflight run (white paper). A failed preflight still exits 0 "
             "and promotes the PDF; see below",
    )
    _add_preset_flag(parser)
    opts = parser.parse_args(args)

    # A build must be self-contained relative to its manifest, not the
    # operator's cwd -- default the output directory (and, inside it, the
    # timing log) to sit beside the content. `summarise()` below reads this
    # same `timing_log`, so the printed table always reflects this run's
    # location rather than some unrelated file at a default path.
    out_dir = opts.out if opts.out is not None else default_out_dir(opts.unit)
    timing_log = out_dir / "timings.jsonl"
    run_id = uuid.uuid4().hex

    try:
        exit_code, findings, pdf_path = build_unit(
            opts.unit, out_dir, timing_log=timing_log, run_id=run_id,
            renderer=opts.renderer, kdp=opts.kdp, preset=opts.preset,
        )
    except INPUT_ERRORS as exc:
        print(f"build failed: {exc}")
        _print_timing_summary(timing_log, run_id)
        return 1

    _print_findings(findings)

    if pdf_path is not None:
        print(f"built {pdf_path.resolve()}")
        print(f"current PDF copy: {(out_dir / pdf_path.name).resolve()}")
        _print_preflight_status(pdf_path.parent / "preflight.json")
    else:
        print("build failed verification (see errors and the last-attempt manifest)")

    _print_timing_summary(timing_log, run_id)

    return exit_code


KDP_CONTRACT = (
    "Exit status reflects content verification only. With --kdp a failed KDP print "
    "preflight is reported (findings as warnings, preflight.json, run.json "
    "preflight_passed: false) but the build still exits 0 and promotes the PDF. "
    "Before uploading, automation must require preflight_passed: true in the run's "
    "run.json.")


def _print_preflight_status(preflight: Path) -> None:
    """The KDP preflight verdict of a --kdp build, when it ran."""
    if preflight.is_file():
        import json
        passed = json.loads(preflight.read_text())["passed"]
        if passed:
            print("KDP preflight: passed")
        else:
            print("KDP preflight: FAILED (see preflight.json). The build still exits 0 and "
                  "the PDF is promoted because verification is content-only; do not upload "
                  "it: automation must require preflight_passed: true in run.json")


def _print_findings(findings) -> None:
    """Print errors and warnings in full; collapse info findings (each
    `fixes` rewrite, for one) to one count line per check, since the
    audit JSON beside the PDF lists every one."""
    infos: dict[str, int] = {}
    for finding in findings:
        if finding.severity == "info":
            infos[finding.check] = infos.get(finding.check, 0) + 1
            continue
        print(f"[{finding.severity}] {finding.check}: {finding.message}")
    for check, count in infos.items():
        print(f"[info] {check}: {count} (listed in the audit JSON)")


def _run_build_volume(args: list[str]) -> int:
    """Build one volume PDF from a volume manifest (casebook/volume.py)."""
    from casebook.volume import build_volume, default_volume_out_dir, load_volume

    parser = argparse.ArgumentParser(prog="casebook build-volume", epilog=KDP_CONTRACT)
    parser.add_argument("volume", type=Path, help="path to the volume manifest (YAML)")
    parser.add_argument("--out", type=Path, default=None,
                        help="output directory (default: <manifest dir>/build/<volume id>)")
    edition = parser.add_mutually_exclusive_group()
    edition.add_argument("--kdp", action="store_true",
                         help="KDP print interior: no draft line; links, metadata and "
                              "bookmarks stripped and the stripped file reverified; "
                              "KDP preflight run (white paper). A failed preflight still "
                              "exits 0 and promotes the PDF; see below")
    edition.add_argument("--digital", action="store_true",
                         help="digital edition: the print interior's pages and text with "
                              "live links, a PDF outline and document metadata; fails "
                              "unless every page's text matches the print interior")
    parser.add_argument("--case-links", type=Path, default=None,
                        help="with --digital: a case-links ledger (JSON) to use in place of "
                             "the manifest's apparatus.case_links")
    _add_preset_flag(parser)
    opts = parser.parse_args(args)
    if opts.case_links and not opts.digital:
        parser.error("--case-links needs --digital")
    run_id = uuid.uuid4().hex
    try:
        out_dir = opts.out or default_volume_out_dir(opts.volume, load_volume(opts.volume)["id"])
        timing_log = out_dir / "timings.jsonl"
        exit_code, findings, pdf_path = build_volume(opts.volume, out_dir, kdp=opts.kdp,
                                                     timing_log=timing_log, run_id=run_id,
                                                     preset=opts.preset, digital=opts.digital,
                                                     case_links=opts.case_links)
    except INPUT_ERRORS as exc:
        print(f"build-volume failed: {exc}")
        return 1
    _print_findings(findings)
    if pdf_path is not None:
        page_map = pdf_path.parent / "page-map.json"
        print(f"built {pdf_path.resolve()}")
        print(f"page map: {page_map.resolve()}")
        print(f"current PDF copy: {(out_dir / pdf_path.name).resolve()}")
        _print_preflight_status(pdf_path.parent / "preflight.json")
        if opts.digital:
            import json
            run = json.loads((pdf_path.parent / "run.json").read_text())
            eq, links = run.get("print_equivalence", {}), run.get("links", {})
            print(f"print equivalence: {eq.get('digital_pages')} pages, text identical to the "
                  f"print interior on every page: {eq.get('identical')}")
            print(f"links: {links.get('internal_links')} internal, URI by host "
                  f"{links.get('uri_links')}, outline entries {links.get('outline_entries')}")
    else:
        print("build-volume failed verification (see errors and the last-attempt manifest)")
    _print_timing_summary(timing_log, run_id)
    return exit_code


def _run_preflight(args: list[str]) -> int:
    """KDP preflight of a print PDF; exit 1 on any error finding."""
    from casebook.preflight import kdp_preflight

    parser = argparse.ArgumentParser(prog="casebook preflight")
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--page-map", type=Path, default=None,
                        help="the volume's page map (default: found beside the PDF)")
    parser.add_argument("--trim", choices=sorted(TRIMS), default=None,
                        help="the trim size the PDF was set at (default: the page map's, else 7x10)")
    parser.add_argument("--paper", choices=PAPERS, default=DEFAULT_PAPER,
                        help="the KDP paper, which sets the page-count limit (default: white)")
    opts = parser.parse_args(args)
    try:
        findings = kdp_preflight(opts.pdf, opts.page_map, trim=opts.trim, paper=opts.paper)
    except INPUT_ERRORS as exc:
        print(f"preflight failed: {exc}")
        return 1
    _print_findings(findings)
    errors = [f for f in findings if f.severity == "error"]
    print(f"KDP preflight: {'FAILED, ' + str(len(errors)) + ' error(s)' if errors else 'passed'}")
    return 1 if errors else 0


def _run_export_ai(args: list[str]) -> int:
    """Export built volumes as the AI-ready text edition (casebook/ai_edition.py)."""
    from casebook.ai_edition import CHUNK_WORDS, AIEditionError, export_ai_edition
    from casebook.volume import default_volume_out_dir, load_volume

    parser = argparse.ArgumentParser(
        prog="casebook export-ai",
        description="Export the current verified build of each volume as Markdown for AI "
                    "tools: whole volumes, one file per component, chunks.jsonl and "
                    "llms.txt, with printed page markers. Fails unless the text is word for "
                    "word the build's and every page marker checks against the PDF.")
    parser.add_argument("volumes", type=Path, nargs="+", help="volume manifest(s), in order")
    parser.add_argument("--out", type=Path, required=True, help="a new, empty output directory")
    parser.add_argument("--build-root", type=Path, default=None,
                        help="directory holding each volume's build directory, <root>/<volume "
                             "id> (e.g. the --out parent of a digital build); default: each "
                             "manifest's own build/<volume id>")
    parser.add_argument("--readme", type=Path, default=None,
                        help="a README to ship in place of the generated one")
    parser.add_argument("--chunk-words", type=int, default=CHUNK_WORDS,
                        help=f"word limit for a chunk in chunks.jsonl (default {CHUNK_WORDS})")
    opts = parser.parse_args(args)
    try:
        pairs = []
        for manifest in opts.volumes:
            vid = load_volume(manifest)["id"]
            build_dir = (opts.build_root / vid) if opts.build_root else \
                default_volume_out_dir(manifest, vid)
            pairs.append((manifest, build_dir))
        code, findings, summary = export_ai_edition(pairs, opts.out, readme=opts.readme,
                                                    chunk_words=opts.chunk_words)
    except (AIEditionError, *INPUT_ERRORS) as exc:
        print(f"export-ai failed: {exc}")
        return 1
    _print_findings(findings)
    for v in summary["volumes"]:
        print(f"{v['volume']}: {v['components']} components, {v['pages_marked']} page markers, "
              f"{v['chunks']} chunks (from {v['edition']} run {v['run']})")
    print(f"{'exported' if code == 0 else 'export FAILED its checks:'} {summary['out']}")
    return code


def _run_locate(args: list[str]) -> int:
    """Print the page and folio where an exact snippet of a component starts."""
    from casebook.volume import locate

    parser = argparse.ArgumentParser(prog="casebook locate")
    parser.add_argument("page_map", type=Path, help="a volume's page-map.json")
    parser.add_argument("component", help="the component's path as its unit manifest gives it")
    parser.add_argument("snippet", help="exact text from the component")
    parser.add_argument("--unit", default=None, help="unit id, if the path is in several parts")
    opts = parser.parse_args(args)
    try:
        hit = locate(opts.page_map, opts.component, opts.snippet, unit=opts.unit)
    except (LookupError, OSError) as exc:
        print(f"locate failed: {exc}", file=sys.stderr)
        return 1
    print(f"page {hit['page']} (folio {hit['folio']}), unit {hit['unit']}, "
          f"{hit['occurrences']} occurrence(s) in the component's pages")
    return 0


def _run_preview(args: list[str]) -> int:
    """Write the human-review preview for one case.

    The preview is the project's human review gate, and until now no CLI
    command produced one.
    """
    parser = argparse.ArgumentParser(prog="casebook preview")
    parser.add_argument("spec", type=Path, help="path to the case extraction spec (JSON)")
    parser.add_argument("raw", type=Path, help="path to the raw opinion text")
    parser.add_argument(
        "--out", type=Path, default=None,
        help="where to write the preview (default: <spec dir>/<spec stem>.preview.md)",
    )
    _add_preset_flag(parser)
    opts = parser.parse_args(args)

    out_path = opts.out or opts.spec.parent / f"{opts.spec.stem}.preview.md"
    try:
        spec = load_spec(opts.spec)
        text = render_preview(spec, opts.raw.read_text(),
                              resolve(preset_override=opts.preset))
    except INPUT_ERRORS as exc:
        print(f"preview failed: {exc}", file=sys.stderr)
        return 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text)
    print(f"wrote {out_path.resolve()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        opts = parser.parse_args(argv)
    except SystemExit as exc:
        # --help exits 0; a usage error exits 2. Keep argparse's code.
        return exc.code if isinstance(exc.code, int) else 2
    if opts.version:
        print(f"casebook {__version__}")
        return 0
    if opts.command is None:
        parser.print_help()
        return 1
    if opts.command == "build":
        return _run_build(opts.args)
    if opts.command == "preview":
        return _run_preview(opts.args)
    if opts.command == "build-volume":
        return _run_build_volume(opts.args)
    if opts.command == "preflight":
        return _run_preflight(opts.args)
    if opts.command == "locate":
        return _run_locate(opts.args)
    if opts.command == "export-ai":
        return _run_export_ai(opts.args)
    if opts.command == "cover":
        from casebook.cover_cli import run_cover
        return run_cover(opts.args, INPUT_ERRORS)
    # An unimplemented command must fail. `casebook verify anything` exiting
    # 0 is the one direction a verification tool can never take: a CI step
    # or a script calling a subcommand this build does not have would read
    # the success and conclude the document was verified.
    print(
        f"{opts.command}: not implemented in this build; "
        f"implemented commands are: {', '.join(IMPLEMENTED)}",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
