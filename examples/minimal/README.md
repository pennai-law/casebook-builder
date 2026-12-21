# Minimal example

A one-unit book built from two short U.S. Supreme Court patent opinions:

- *Alexander Milburn Co. v. Davis-Bournonville Co.*, 270 U.S. 390 (1926)
- *Graver Tank & Mfg. Co. v. Linde Air Products Co.*, 339 U.S. 605 (1950)

## Files

- `minimal.yaml` is the unit manifest: the components of the unit, in
  print order, each with its rights basis.
- `intro.md` is a short original note printed before the cases.
- `cases/<id>.spec.json` is each case's extraction spec: which spans of the
  opinion to keep or omit, the heading to print, citation stripping, and
  any text fixes. The engine assembles the case by applying the spec to the
  raw text and verifies that every kept word comes from the source.
- `cases/raw/<id>.md` is the full opinion text as fetched from
  CourtListener. Judicial opinions are in the public domain. Because the
  raw text is saved here, the build needs no network access.

## Build it

From the repository root, with the package installed (`pip install -e .`)
and `typst` 0.15.1 or newer on PATH:

```bash
casebook build examples/minimal/minimal.yaml --out /tmp/minimal-build
```

The run writes `minimal.pdf`, its assembly audit and the run record
(`minimal.current.json`, status `verified` on success) to the output
directory. Without `--out` it writes to `examples/minimal/build/`.

## Cover

The example also carries a `cover:` block, so `casebook cover` can show a
wrap. The built interior is only a few pages, and KDP prints paperbacks of
24 to 828 pages, so this book is not printable as it stands: `casebook
build --kdp` reports `KDP preflight: FAILED`, and `casebook cover
--from-pdf` on its PDF refuses the page count. To see a cover, give an
illustrative page count instead:

```bash
casebook cover examples/minimal/minimal.yaml --pages 300 --out /tmp/minimal-cover
```
