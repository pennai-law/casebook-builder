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
  and immutable copies of the referenced figure assets.
  The page-setting back end is Typst by default (the KDP-ready book; needs
  `typst` 0.15.1 or newer on PATH, `brew install typst`). `--renderer
  reportlab` selects the legacy ReportLab back end, kept for one release.
  `--kdp` builds the KDP interior file: no draft line, metadata, bookmarks
  or links (Typst only). Without it the PDF is a review draft.
- `casebook preview <spec.json> <raw.md>` writes the human-review preview:
  the raw text with omitted spans struck through and every editorial
  insertion marked, so a reviewer can see at a glance what is source and
  what is not.

`fetch`, `assemble`, `verify` and `render` have no subcommand yet — the
library functions behind them are implemented and used by `build`, but
invoking them from the CLI prints to stderr and exits non-zero rather than
reporting a success it did not perform.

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
| `quote`       | a quotation of 50 or more words, set as a block quote          |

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
outer quotation marks; 49 or fewer stays inline in quotation marks. Mark the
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
rule, because a commercial casebook prints a claim set apart without them. `verify` and
`casebook preview` mirror this, and the audit lists each claim span under
`claim_quotes_lifted` with whether marks came off. A claim whose marks do not
pair (a straight opening mark with a curly closing one, or extra straight
marks inside) keeps them. A figure anchored on the lifted closing mark still
places: the anchor resolves without the mark. `verify` warns
(`quoted-block-quote`) on a claim fence that still prints wrapped in marks.

`verify` and `verify_unit` also warn, never fail, when:

- `long-inline-quote`: an inline quotation of 50 or more words, in kept
  opinion text or apparatus;
- `short-block-quote`: a `::: quote` or `>` block of 49 or fewer words;
- `quoted-block-quote`: a block quote still wrapped in quotation marks.

Words are counted between a matched opening and closing double quotation
mark (curly or straight); single quotes never open a quotation. A paragraph
whose marks do not pair cleanly is skipped.

## Text removal and the raw trace

Assembly removes some source text after the block walk, and logs every
removal in the case's audit (`<unit>.audit.json`):

- **Star pages** (companion rule 20, always on): `star_pages_removed`. A
  one-digit marker inside a line ("claims 1 and *2 are") counts only when
  another marker within 15 pages corroborates it. A marker alone on its line
  that interrupted a sentence (no terminal punctuation before it, and either
  a lower-case next line or a comma or function word before it; never inside
  a claim fence) rejoins the sentence: `star_pages_rejoined` records both
  edges, and `verify` lists every join as a `star-join` warning, since a join
  can also glue the halves of a split word.
- **Cut footnote markers** (rule 20): `footnote_markers_removed`.
- **Citations** (rule 25, opt-in per spec with `"strip_citations"`:
  `parallel`, `record`, `pins`): `citations_removed`, each with the exact
  substring removed and any replacement. A record cite's parenthetical goes
  with it only when it is on an allow-list (exhibit tokens, document names,
  a short product name, "quoting/citing J.A. ..."); one that opens on a
  participle or quotes anything keeps the whole cite. "(citations
  omitted)"-type signals stay when their cite goes. **Known gap:** a mixed
  string cite ("See Smith v. Jones, 1 F.3d 2; J.A. 5.") is left whole.
- **Quotation marks** lifted from `quote` and `claim` spans, and italics
  (`italicized`).

`verify` checks these removals without calling the code that made them.

1. **Each audit entry is checked against its class** (`invalid-removal`,
   an error). A star page must look like `*1050` or `**12`; a footnote
   marker like `[3]`, `[^3]` or `[*]`; lifted marks must be at most two
   quotation-mark characters. A citation removal is screened positively:
   its exact removed text must tokenize completely into citation grammar
   (`_CITE_TOKENS` in `verify.py`), with nothing left over. The grammar
   holds record anchors (J.A., JA, Joint Appendix ("JA"), PTX/DTX/JTX,
   Ex., A-pages, with page, page:line and range numbers, and "at ¶ N");
   S.Ct., L.Ed. and USPQ reporter cites; star and slip-opinion pins; the
   signals see, see also, cf., e.g., accord and supra; commas,
   semicolons and periods; a number only where it continues a cite
   ("J.A. 40872, 40874"); a leading comma-quote only when the entry
   records a replacement; and parentheticals only in the shapes the
   corpus has ("(quoting J.A. N)", "(citing J.A. N)", "(PTX N)",
   "(JMOL Order citing PTX N)", "(JMOL Order citing several Samsung
   documents)", "(Megace ES)" / "(Megace OS)", "(slip op. at N)"). A
   period inside the removed text must be followed by another cite or
   signal, or end the text. At least one anchor, reporter cite or pin
   must be present, and a replacement may only be punctuation taken from
   the removed text. An entry that fails earns no allowance below.

   This screens what each removal *is*, not whether the stripper should
   have taken it: a genuine J.A. cite removed from a place the spec meant
   to keep passes. It is also deliberately narrow. A new record
   parenthetical that assembly strips (say, a different product name)
   will fail verify until its exact shape is added to `_CITE_TOKENS`;
   that is the intended way to widen it.
2. **The raw trace** (`unlogged-change`, an error) diffs the raw text of
   every kept span, after declared fixes, against the assembled case token
   by token. Every deleted token must be covered by a valid audit entry,
   and every added token by an insert, heading, notice, an ellipsis that
   was actually printed, a role fence, a figure line, a citation's
   replacement, or the `*` of a logged italic span.

What the trace does not guarantee:

- **It accounts by count, not position.** A log entry whose tokens were
  not actually removed can cover the same tokens removed elsewhere: if
  `J.A. 5` is logged but left in place and a prose `5` is deleted instead,
  the counts balance.
- **Whitespace is not a token.** A paragraph merge or split, or a changed
  line break, passes the trace; star-page joins are listed separately as
  `star-join` warnings.

The italics stage also checks itself: with its stars removed, its output
must equal its input.

Findings print as `[error]`, `[warning]` or `[info]`. Info findings (each
applied `fixes` rewrite) print as one count line per check; the audit JSON
lists them. Typst's own compile warnings appear as `typst-warning`.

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
optional. Leave out `caption` to print the drawing uncaptioned, as a commercial casebook
does with patent drawings. The schema rejects characters that would break
the image line (`]` in alt, `"` in caption or credit, `}` in credit). The
provenance check re-derives the figure's placement independently, the
assembly audit records each figure, and the content-loss check expects a
printed caption and credit on the page.

**Accessibility limit.** reportlab cannot write a tagged PDF, so there is no
structure tree to carry `/Alt`. Alt text lives in the spec, the component
markdown and the assembled `.md`, not in the PDF itself.
