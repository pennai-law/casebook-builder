# open-casebook

`casebook` is a Python engine that assembles law school casebooks from
public-domain judicial opinions. It fetches opinion text from sources such as
CourtListener and the Harvard Caselaw Access Project, assembles it against a
JSON-Schema-validated extraction spec, runs verification checks, and renders
the result to PDF. All book-level configuration (which cases, which
excerpts, front matter) lives in a content manifest supplied at run time —
the engine itself has no course- or institution-specific content baked in.

This repository is MIT-licensed code; content manifests and the casebooks
built from them live in separate content repositories. For an example of how
a manifest and workflow are structured, see
`the content repository's workflow plan` in the
companion content repository.

## Quickstart

```bash
pip install -e .
casebook --version
casebook build path/to/manifest.yaml
```

On a PEP 668 "externally managed" Python (e.g. Homebrew's), `pip install -e .`
into the system interpreter will refuse to run. Install into a virtualenv
instead (`python3 -m venv .venv && .venv/bin/pip install -e .`), or, if
running `python3 -m casebook.cli ...` directly without installing, set
`PYTHONPATH` to the repo root first — otherwise `casebook` is not importable
from outside it and every invocation fails with `ModuleNotFoundError`.

Two subcommands are implemented:

- `casebook build <manifest.yaml>` runs a unit end to end — load and
  validate the manifest, assemble each case from its spec and raw text,
  verify, render the PDF, then verify the rendered PDF for content loss.
  It writes the PDF, an assembly audit (`<unit>.audit.json`) and a timing
  log beside the manifest (override with `--out`), prints every finding,
  and exits non-zero if any finding is error severity.
- `casebook preview <spec.json> <raw.md>` writes the human-review preview:
  the raw text with omitted spans struck through and every editorial
  insertion marked, so a reviewer can see at a glance what is source and
  what is not.

`fetch`, `assemble`, `verify` and `render` have no subcommand yet — the
library functions behind them are implemented and used by `build`, but
invoking them from the CLI prints to stderr and exits non-zero rather than
reporting a success it did not perform.
