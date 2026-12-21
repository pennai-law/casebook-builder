# Contributing

## Running the tests

```bash
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install 'setuptools>=77' wheel   # tests/test_packaging.py builds a wheel with --no-build-isolation
.venv/bin/pip install -e . pytest
.venv/bin/pytest -q
```

This is the same install CI runs (`.github/workflows/tests.yml`).

Tests that compile with Typst need `typst` 0.15.1 or newer on PATH
(`brew install typst`, or see the Typst releases page). Without it those
tests are skipped with the reason "typst not installed"; everything else
still runs. CI runs the full suite on Python 3.11 and 3.12 with Typst
installed.

## Expectations

- **Test first.** Write a failing test, watch it fail, make it pass, and
  keep the full suite green. Every change, bug fix or feature, comes with
  the test that proves it.
- **Keep the engine content-agnostic.** No course, casebook, institution or
  author-specific content belongs in `casebook/`. Book-level choices live in
  the manifests and specs a content repository supplies at run time.
- **No copyrighted text in fixtures.** Test fixtures and examples use
  public-domain judicial opinions or text you wrote yourself. Do not paste
  in editorial notes, headnotes or other material from published casebooks
  or commercial reporters.
- **Open an issue first for big changes.** New subcommands, schema changes,
  or changes to the page design are worth discussing before you write the
  code.
