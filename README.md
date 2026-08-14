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

`casebook` is currently a skeleton: the `fetch`, `assemble`, `verify`,
`render`, and `build` subcommands are stubbed and print
`"<command>: not implemented yet"` until later work fills them in.
