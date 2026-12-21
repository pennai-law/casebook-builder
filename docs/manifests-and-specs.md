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

### The `cover:` block

Optional, in a volume (or unit) manifest; read only by `casebook cover`. Every field may be left out: `title`, `author`, `edition` and `institution` fall back to the manifest's own fields, and `volume` and `subtitle` to the two halves of `volume_label` ("Volume I — Patentability"). `back_text` and `author_bio` are Markdown. `front_art` is an SVG, PDF, PNG or JPEG, relative to the manifest, fitted into the frame between the subtitle and the author's name. `mark: false` (or the manifest's `credit: false`) leaves off the Casebook Builder lockup and spine icon; `credit.icon`, `credit.text` and `credit.url` shape them as they do the copyright-page credit. The schema is `cover.schema.json`.

```yaml
cover:
  title: ["Patent Law", "& Policy"]     # a list sets the front cover's line breaks
  volume: "Volume I"                     # default: from volume_label
  subtitle: "Patentability"
  series:
    label: "Penn Carey Law Course Companion"
    other_volumes: ["Volume II — Enforcement"]
  back_text: |
    Volume I examines the conditions under which an invention qualifies for a patent.

    This book is a companion to the Patent Law & Policy course at Penn Carey Law.
  author_bio: "R. Polk Wagner is the Michael A. Fitts Professor of Law at the University of Pennsylvania Carey Law School."
  colors: {background: "#551a29", accent: "#d5b986", text: "#f2ecdb"}  # default background #132b42
  front_art: {path: "../cover/elevation.svg", caption: "An original elevation"}
  trim: "7x10"                 # default: editorial.layout.trim
  spine_text_min_pages: 80     # the default
  mark: true                   # the default
```
