"""Command-line entry point for the casebook engine."""

from __future__ import annotations

import argparse

from casebook import __version__

COMMANDS = ("fetch", "assemble", "verify", "render", "build")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="casebook", add_help=True)
    parser.add_argument("--version", action="store_true", help="print version and exit")
    parser.add_argument("command", nargs="?", choices=COMMANDS)
    parser.add_argument("args", nargs=argparse.REMAINDER)
    return parser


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
    print(f"{opts.command}: not implemented yet")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
