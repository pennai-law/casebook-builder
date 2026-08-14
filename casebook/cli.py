"""Command-line entry point for the casebook engine."""

from __future__ import annotations

import argparse
from pathlib import Path

from casebook import __version__
from casebook.build import UnitError, build_unit, default_out_dir
from casebook.specs import SpecError
from casebook.timing import summarise

COMMANDS = ("fetch", "assemble", "verify", "render", "build")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="casebook", add_help=True)
    parser.add_argument("--version", action="store_true", help="print version and exit")
    parser.add_argument("command", nargs="?", choices=COMMANDS)
    parser.add_argument("args", nargs=argparse.REMAINDER)
    return parser


def _print_timing_summary(timing_log: Path) -> None:
    summary = summarise(timing_log)
    for stage_name, stats in summary.items():
        print(
            f"{stage_name}: {stats['count']} run(s), "
            f"{stats['seconds']}s total, {stats['mean_seconds']}s mean"
        )
    if "verify" in summary:
        # verify_case re-runs assemble() internally (independent provenance
        # check, per spec) -- the 'verify' row above bills that second
        # assembly pass to verify, not to 'assemble'. Noted so Phase B's
        # rates are read correctly rather than over-attributing cost to
        # verification.
        print("note: 'verify' includes a second internal assemble pass per case (for provenance independence)")


def _run_build(args: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="casebook build")
    parser.add_argument("unit", type=Path, help="path to the unit manifest (YAML)")
    parser.add_argument(
        "--out", type=Path, default=None,
        help="output directory for the rendered PDF (default: <content dir>/build)",
    )
    opts = parser.parse_args(args)

    # A build must be self-contained relative to its manifest, not the
    # operator's cwd -- default the output directory (and, inside it, the
    # timing log) to sit beside the content. `summarise()` below reads this
    # same `timing_log`, so the printed table always reflects this run's
    # location rather than some unrelated file at a default path.
    out_dir = opts.out if opts.out is not None else default_out_dir(opts.unit)
    timing_log = out_dir / "timings.jsonl"

    try:
        exit_code, findings, pdf_path = build_unit(opts.unit, out_dir, timing_log=timing_log)
    except (UnitError, SpecError, OSError) as exc:
        print(f"build failed: {exc}")
        _print_timing_summary(timing_log)
        return 1

    for finding in findings:
        print(f"[{finding.severity}] {finding.check}: {finding.message}")

    if pdf_path is not None:
        print(f"built {pdf_path.resolve()}")
    else:
        print("build stopped before rendering (see errors above)")

    _print_timing_summary(timing_log)

    return exit_code


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        opts = parser.parse_args(argv)
    except SystemExit:
        return 2
    if opts.version:
        print(f"casebook {__version__}")
        return 0
    if opts.command is None:
        parser.print_help()
        return 1
    if opts.command == "build":
        return _run_build(opts.args)
    print(f"{opts.command}: not implemented yet")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
