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

A case spec may also carry an `editorial:` block, limited to the text options (see below).

Anchors are exact phrases, so a spec breaks loudly if the raw text changes. Run `casebook preview` after every edit. The [README](../README.md) covers structural roles (block quotes, claims, footnotes), source coverage, the automatic formatting the engine applies, and figures.

## Volume manifest (`units/volume-N.yaml`, `volume.schema.json`)

A printed book: title matter (`title`, `volume_label`, `edition`, `author`, `isbn`, `imprint`, `license`, `colophon`), the optional `credit` line, the statutory appendix, the Table of Cases and Index sources under `apparatus`, and the ordered `parts`. `casebook build-volume` takes one volume manifest. See [print-and-kdp.md](print-and-kdp.md).

## Editorial options (`editorial:`, `editorial.schema.json`)

House style is configurable. A volume manifest, a unit manifest and a case spec can each carry an `editorial:` block. The most specific setting wins: case, then unit, then volume, then the preset. `preset:` (volume or unit only) names the starting point; the default is `neutral`. An unknown key is a schema error.

```yaml
editorial:
  preset: baker-torts
  omission_mark: ". . ."
  citations: {string_cite_keep_first: false}
  layout: {trim: 8x10}
```

| Option | What it sets | `neutral` | `wagner-patent` | `baker-torts` |
|---|---|---|---|---|
| `omission_mark` | The mark for a cut inside the court's text | `. . .` | `. . .` | `…` |
| `deletion_notice` | The line that replaces an omitted separate opinion; must keep `{author}` and `{kind}`, may use `{title}` | `[{title} {author}'s {kind} opinion is omitted.]` | same | same |
| `judge_title` | `{title}` in the notice: `Justice`, `Judge`, or `auto` (Justice for the Supreme Court, Judge for other courts the citation identifies) | `auto` | `Justice` | `auto` |
| `block_quote_min_words` | Length at which the verifier asks for a block quote; `null` turns the check off | 50 | 50 | `null` |
| `citations.string_cite_keep_first` | Keep only the first cite of a string of three or more case citations | on | off | on |
| `citations.drop_citation_only_footnotes` | Drop a footnote whose whole text is citations, with its markers | on | off | on |
| `notes.banner` | The head over a bare Notes section | `Notes` | `Notes` | `Notes and Questions` |
| `case_heading.style` | `ruled-sans` (title over a rule) or `centered-bold` | `ruled-sans` | `ruled-sans` | `centered-bold` |
| `case_heading.court_line` | Print the court's name under the citation | off | off | on |
| `layout.trim` | `7x10`, `8x10` or `8.5x11`; margins scale with it | `7x10` | `7x10` | `8x10` |

A case spec takes only the first six (the options that change text). The page options (banner, heading, trim) apply to the whole volume; a unit that sets a different one gets a warning and the volume's value. A single-unit `casebook build` uses the unit's options and its preset.

`wagner-patent` reproduces *Patent Law & Policy* exactly. `--preset NAME` on `casebook build` or `casebook build-volume` replaces the resolved preset for one run; explicit settings in the manifests still apply. `casebook preflight --trim` checks a PDF set at a trim other than 7 x 10 (the volume build passes its own).

Every option that changes the court's text is read the same way by assembly and by verification, and each removal is recorded in the audit as a declared transform that the verifier checks on its own terms. An option can change what a book prints; it cannot turn verification off.
