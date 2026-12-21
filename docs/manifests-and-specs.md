# Manifests and specs

Three file types drive a build. Each has a JSON Schema in [`casebook/schemas/`](../casebook/schemas/), and the engine validates every file before it does anything else. The schemas are the reference; this page is the orientation.

## Unit manifest (`units/<part>.yaml`, `unit.schema.json`)

One part of the book: `id`, `title` and the `components` in teaching order. Each component names its kind (`case`, `squib`, `statute` or `apparatus`), its path and its rights basis (`judicial-opinion`, `us-government-work`, `original-authored`, `licensed` or `public-domain-other`). Figures go inside case specs and apparatus files. `casebook build` takes one unit manifest.

## Case spec (`cases/<id>.spec.json`, `case-spec.schema.json`)

What to take from one raw opinion. The main fields:

| Field | What it does |
|---|---|
| `case_name`, `citation` | The heading the case prints under |
| `source` | The raw file and its provenance |
| `blocks` | Ordered keep, omit and insert operations, each anchored on exact text in the raw opinion |
| `fixes` | Declared repairs to the court's text (OCR errors, split words), each matched exactly once |
| `strip_citations`, `cut_citations` | Automatic citation stripping, and individual cites the editor declares for removal |
| `italicize_case_names`, `italicize`, `no_italicize` | Case-name italics, with exact-string overrides either way |

Anchors are exact phrases, so a spec breaks loudly if the raw text changes. Run `casebook preview` after every edit. The [README](../README.md) covers structural roles (block quotes, claims, footnotes), source coverage, the automatic formatting the engine applies, and figures.

## Volume manifest (`units/volume-N.yaml`, `volume.schema.json`)

A printed book: title matter (`title`, `volume_label`, `edition`, `author`, `isbn`, `imprint`, `license`, `colophon`), the optional `credit` line, the statutory appendix, the Table of Cases and Index sources under `apparatus`, and the ordered `parts`. `casebook build-volume` takes one volume manifest. See [print-and-kdp.md](print-and-kdp.md).
