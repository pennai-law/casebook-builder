"""Command-line entry point for the casebook engine."""

from __future__ import annotations

import argparse
import uuid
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
        # verify_case re-runs assemble() internally (independent provenance
        # check, per spec) -- the 'verify' row above bills that second
        # assembly pass to verify, not to 'assemble'. Noted so Phase B's
        # rates are read correctly rather than over-attributing cost to
        # verification.
        print("  note: 'verify' includes a second internal assemble pass per case (for provenance independence)")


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
    run_id = uuid.uuid4().hex

    try:
        exit_code, findings, pdf_path = build_unit(
            opts.unit, out_dir, timing_log=timing_log, run_id=run_id
        )
    except (UnitError, SpecError, OSError) as exc:
        print(f"build failed: {exc}")
        _print_timing_summary(timing_log, run_id)
        return 1

    for finding in findings:
        print(f"[{finding.severity}] {finding.check}: {finding.message}")

    if pdf_path is not None:
        print(f"built {pdf_path.resolve()}")
    else:
        print("build stopped before rendering (see errors above)")

    _print_timing_summary(timing_log, run_id)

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
