# Casebook Builder

Casebook Builder (the `casebook` command and Python package) is an engine
that assembles law school casebooks from public-domain judicial opinions. It
fetches opinion text from sources such as CourtListener and the Harvard
Caselaw Access Project, assembles it against a JSON-Schema-validated
extraction spec, runs verification checks, and renders the result to PDF
with Typst. Book-level configuration (which cases, which excerpts, front
matter) lives in a content manifest supplied at run time, and course text
lives in separate content repositories, not in the engine. The engine does
ship a few house-style presets (`wagner-patent`, `baker-torts`) and a
default credit line naming the Penn Carey Law AI Project, which a manifest
can change or turn off (`credit:`).

This repository's own code is MIT-licensed; see [License](#license) for the
third-party components it depends on. Content manifests and the casebooks
built from them live in separate content repositories. Worked guides to the
manifests, specs and workflow live in [`docs/`](docs/README.md); start with
[How a book gets made](docs/how-a-book-gets-made.md).

House style is set by editorial options in the manifests (omission mark,
citation trimming, Notes banner, case heading, trim size), with presets for
a neutral default, *Patent Law & Policy* (`wagner-patent`) and Tom Baker's
*Torts* (`baker-torts`); see [manifests-and-specs.md](docs/manifests-and-specs.md#editorial-options-editorial-editorialschemajson).
`--preset NAME` overrides the preset for one build.

A runnable offline example (two Supreme Court opinions, one unit) is in
[`examples/minimal/`](examples/minimal/README.md).

## Quickstart

Requirements: Python 3.11 or newer, and [Typst](https://github.com/typst/typst#installation)
0.15.1 or newer on PATH (`brew install typst` on macOS; release binaries,
`cargo install`, winget and Linux packages are listed on that page).

From a fresh checkout:

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .
casebook --version
typst --version                    # must report 0.15.1 or newer
casebook build examples/minimal/minimal.yaml --out /tmp/minimal-build
```

The last command builds the offline example and writes
`/tmp/minimal-build/minimal.pdf`, its audit and its run record. Commands
below assume the virtualenv is active (or call `.venv/bin/casebook`).

Seven subcommands are implemented:

- `casebook build <manifest.yaml>` runs a unit end to end — load and
  validate the manifest, assemble each case from its spec and raw text,
  verify the exact assembly candidate, render it, then verify the PDF.
  It writes a run bundle under `build/runs/<unit>/<run>/` beside the
  manifest (override the output directory with `--out`). Each bundle
  records its input and candidate hashes, assembled Markdown, assembly
  audit, findings and produced artifacts. After successful verification,
  `<unit>.current.json` atomically selects the verified bundle and
  `<unit>.pdf` / `<unit>.audit.json` are updated as convenience copies.
  `<unit>.last-attempt.json` identifies the most recent completed attempt,
  including failures. A failed build leaves the previous verified bundle
  and convenience copies intact. The timing log remains in the output
  directory. The command prints its findings and exits non-zero if any
  finding is error severity. Typst compiles with a private temporary root
  and immutable copies of the referenced figure assets. Typst is the only
  page-setting back end (the legacy ReportLab renderer has been removed;
  `--renderer` accepts only `typst`). `--kdp` builds the KDP interior
  file: no draft line, metadata, bookmarks or links, then the KDP print
  preflight (`preflight.json` in the run bundle; the command prints
  `KDP preflight: passed` or `FAILED`). Without it the PDF is a review
  draft. **Exit status reflects content verification only.** A failed KDP
  preflight is reported (warnings, `preflight.json`, `preflight_passed:
  false` in the run's `run.json`) but the build still exits 0 and promotes
  the PDF. Automation must require `preflight_passed: true` in `run.json`
  before uploading. The same holds for `build-volume --kdp`. Builds
  preflight for white paper; check a cream-paper interior with `casebook
  preflight --paper cream`.
- `casebook preview <spec.json> <raw.md>` writes the human-review preview:
  the raw text with omitted spans struck through and every editorial
  insertion marked, so a reviewer can see at a glance what is source and
  what is not.
  Pass `--preset NAME` to preview under a book's house style (without it,
  the neutral preset).
- `casebook build-volume <volume.yaml>` builds a continuous volume (front
  matter, parts, statutes, table of cases, index); `--kdp` adds print
  preflight (see [print-and-kdp.md](docs/print-and-kdp.md)), and
  `--digital` builds the hyperlinked edition, checked page by page against
  print (see [digital-edition.md](docs/digital-edition.md)).
- `casebook preflight <interior.pdf>` runs the KDP print preflight on a PDF.
- `casebook locate <page-map.json> <component> <snippet>` prints the page
  and folio where a snippet of a component starts in a built volume.
- `casebook cover <manifest.yaml> --pages N` (or `--from-pdf
  interior.pdf`) builds and checks a KDP paperback cover wrap; `casebook
  cover --check cover.pdf --pages N` checks an existing one.
- `casebook export-ai <volume.yaml>...` exports built volumes as Markdown
  for AI tools, with printed page markers, one file per component,
  `chunks.jsonl` and `llms.txt`. See [ai-edition.md](docs/ai-edition.md).

`fetch`, `assemble`, `verify` and `render` have no subcommand yet — they are
library-only: the functions behind them are implemented and used by
`build`, but invoking them from the CLI prints to stderr and exits non-zero
rather than reporting a success it did not perform.

## Structural roles

A `keep` block may carry an optional `"role"` that marks what the kept span
is, so the typesetter can set it apart. The text itself is never changed,
except that a `quote` or `claim` span loses its outermost pair of quotation
marks (see below).

| Role          | Marks                                                         |
|---------------|---------------------------------------------------------------|
| `claim`       | a patent claim reproduced in the opinion                      |
| `subdivision` | an opinion subdivision line (`I.`, `II.`, `A.`)               |
| `disposition` | the court's disposition (`AFFIRMED`, `REVERSED`, and the like) |
| `quote`       | a quotation set as a block quote (50 or more words by default) |

```json
{"type": "keep", "start": "It is so ordered.", "end": "It is so ordered.", "role": "disposition"}
```

Assembly wraps the span in a fence, each fence line on its own line:

```
::: disposition
It is so ordered.
:::
```

A role span always starts and ends its own paragraph, even after an
intra-paragraph omission. An omission marker directly before a role span
still prints, ahead of the opening fence. `verify` re-derives the same fences
from the spec, and `casebook preview` shows them as `{++::: role++}` and
`{++:::++}`. Specs without `role` assemble exactly as before. Other tools
find fence lines with `casebook.assemble.ROLE_FENCE_RE`.

A figure may sit inside a fence (anchored in a non-final paragraph of a
multi-paragraph role span), so the converter must handle a figure line
inside `::: ... :::`. `verify` warns when a role span begins or ends
mid-line, and blank lines at the edges of a role span are trimmed.

### Block quotes (the `quote` role)

Companion rule 27: a quotation of 50 or more words is a block quote, with no
outer quotation marks; 49 or fewer stays inline in quotation marks. Fifty
words is the neutral preset's threshold: the `block_quote_min_words`
editorial option changes it, and `null` turns the check off. Mark the
quotation with `"role": "quote"`. The span may start or end mid-paragraph, the
normal case for an inline quotation being lifted out, so `verify` does not
give `quote` the mid-line role-span warning. Assembly removes only the
outermost pair of quotation marks (curly or straight) at the span's two ends,
if they pair with each other, and keeps any inner marks. `verify` re-derives
the same text, `casebook preview` strikes the two marks, and the assembly
audit lists each span under `quotations_lifted` with its word count and whether
marks came off. The typesetter reads `::: quote` as `#blockquote`; a markdown
`>` block quote keeps working.

A `claim` span loses its outermost quotation marks the same way, by the same
rule, because casebooks conventionally print a claim set apart without them. `verify` and
`casebook preview` mirror this, and the audit lists each claim span under
`claim_quotes_lifted` with whether marks came off. A claim whose marks do not
pair (a straight opening mark with a curly closing one, or extra straight
marks inside) keeps them. A figure anchored on the lifted closing mark still
places: the anchor resolves without the mark. `verify` warns
(`quoted-block-quote`) on a claim fence that still prints wrapped in marks.

`verify` and `verify_unit` also warn, never fail, when (at the default
threshold of 50 words):

- `long-inline-quote`: an inline quotation of 50 or more words, in kept
  opinion text or apparatus;
- `short-block-quote`: a `::: quote` or `>` block of 49 or fewer words;
- `quoted-block-quote`: a block quote still wrapped in quotation marks.

Words are counted between a matched opening and closing double quotation
mark (curly or straight); single quotes never open a quotation. A paragraph
whose marks do not pair cleanly is skipped.

## Source coverage and reproducible assembly

The build verifies the exact `AssembleResult` that it renders. Callers of
`verify_case(spec, raw)` may still request standalone verification. Callers
that already assembled the text pass `candidate=result`.

Each case audit contains:

- SHA-256 digests of raw source, spec, fixed source, pre-formatting Markdown
  and final candidate Markdown.
- Declared corrections and each exact matched offset in the sequentially
  corrected input. The verifier independently applies the declared fixes
  to the unchanged raw source and compares the result.
- Ordered `spans`, with explicit keeps, omissions and gaps accounting for
  the entire fixed source. A non-whitespace internal gap is an error;
  uncovered source before or after the excerpt is a review warning. Silent
  omissions must satisfy their stated class. For example, provider paragraph
  numbers must occupy a source line, a reporter page must have the marker
  form, and a `footnote-reference` must have a corresponding source number.
  A real internal omission retains its marker across a heading.
- `footnote_plan`: kept reference offsets, matching source definition
  occurrences and whether the definition was retained. Repeated numbers
  require compatible source occurrence order or a determination that all
  potential definitions were cut. Ambiguous partial retention fails review.
- Ordered `edit_batches`: exact old/new text and offsets relative to each
  batch's input. Star pagination, citation removal and italics are replayed
  against independently reconstructed Markdown. Overlapping edits, incorrect
  source slices, invalid removal grammar, undeclared citation transforms and
  an exact candidate/replay mismatch are errors.

### Automatic formatting and source alterations

- **Rule 20.** Standalone reporter-page markers are removed. Inline claim
  stars and common numerical syntax are protected; genuine ambiguous
  reporter breaks can be handled by a narrowly scoped declared correction
  after review. Each rejoined sentence generates a `star-join` warning.
  Cut footnotes are identified by source occurrence rather than global
  numerical label. A spaced bracketed number is preserved as possible court
  wording unless explicitly identified as a note.
- **Rule 25.** `strip_citations` enables `parallel`, `record`, and `pins`.
  The stripper removes redundant reporter locators and pure record locators
  only, preserving quotations, document/product descriptions and other
  nonlocator parentheticals. A missing official reporter page may require
  keeping a database or slip locator. Claim fences are protected. The
  `citation-policy` lint identifies remaining candidate locators for review.
- **Rules 21–27.** Role-block and quotation checks remain in place. A table
  reconstructed from an opinion uses an explicit `source-table` insert with
  a corresponding source omission and adjacent bracketed editorial disclosure.
  The `deletion-notice` insert class requires an actual bracketed notice.

The independent lexical checks and exact replay supplement the original
count-based token trace (`unlogged-change`). Exact replay now detects
unlogged changes to whitespace and duplicate occurrences which the count
trace by itself could miss. Source classification still requires editorial
judgment: context and grammar can identify obvious markers, but only reading
the source establishes whether every cut, restoration, join, and typography
choice is correct and preserves the holding. The raw-source digest identifies
which supplied text was checked; it does not authenticate the source with the
court or reporter.

`casebook preview` strikes omitted and otherwise unselected source ranges,
marks additions and source-identified cut notes, and lists declared corrections
and exact automatic changes with surrounding context. The preview and audit
are intended for editor signoff as well as machine checks.

Findings print as `[error]`, `[warning]` or `[info]`. Info findings (each
applied `fixes` rewrite) print as one count line per check. Typst's compile
warnings appear as `typst-warning`.

## Figures

A figure is a markdown image line on its own paragraph. Paths resolve from
the unit manifest's directory.

```markdown
![Alt text for screen readers](../figures/x.png "Printed caption"){width=0.6 credit="U.S. Patent No. 2,627,798, Fig. 1"}
```

- **Alt text** (in the brackets) is required; the build fails without it.
- **Caption.** A title (`"..."`) is printed as the caption in small type,
  and the alt text is then not printed. With no title, the alt text is
  printed as the caption, as before. An empty title (`""`) prints no
  caption.
- **Attributes** (optional): `width` is a fraction of the text width
  (0 < w ≤ 1; default 4.5 in.); `credit` prints as a smaller source line
  under the caption. Any other key is an error.
- The figure is centred, scaled to fit the page, and kept on one page with
  its caption and credit. Before rendering, the build checks every figure
  line in every component: it must parse, carry alt text, and point at a
  file that exists.

**Inside a case.** Add a `figure` insert to the case spec. It is anchored
rather than positional: it goes after the paragraph of kept opinion text
that contains `after`, wherever the block sits in the list (by convention,
right after the keep block holding the anchor). The anchor must occur
exactly once in the kept text and nowhere else in the assembled case, and
may not begin or end with whitespace. The figure is never bracketed.

```json
{
  "type": "insert",
  "class": "figure",
  "after": "permits the shank to flex under stress for its entire length.",
  "src": "../figures/graham-fig-1.png",
  "alt": "Patent drawing of the spring clamp in normal and open positions.",
  "caption": "The '798 patent clamp",
  "credit": "U.S. Patent No. 2,627,798, Fig. 1",
  "width": 0.7
}
```

`after`, `src` and `alt` are required; `caption`, `credit` and `width` are
optional. Leave out `caption` to print the drawing uncaptioned, as casebooks
conventionally print patent drawings. The schema rejects characters that would break
the image line (`]` in alt, `"` in caption or credit, `}` in credit). The
provenance check re-derives the figure's placement independently, the
assembly audit records each figure, and the content-loss check expects a
printed caption and credit on the page.

**Alt text.** The Typst book passes each figure's alt text to Typst's
`image` element. It also lives in the spec, the component markdown and the
assembled `.md`, so it can be reviewed without opening the PDF.

## License

Casebook Builder's own code and documentation are released under the MIT
License ([LICENSE](LICENSE)). The MIT License covers this project's original
work only. The engine depends on third-party components under their own
terms; [NOTICE](NOTICE) lists them. In particular, it requires PyMuPDF,
which Artifex licenses under the GNU AGPL-3.0 or a commercial license.
Anyone who redistributes the combined application (for example, a bundled
or hosted build that includes PyMuPDF) must comply with PyMuPDF's license
terms. The bundled fonts are under the SIL Open Font License; the judicial
opinions in the example and test fixtures are public domain.
