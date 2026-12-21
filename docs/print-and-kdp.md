# From finished book to Amazon: the KDP pipeline

*Patent Law & Policy* is printed and sold through Amazon Kindle Direct Publishing (KDP) as print-on-demand paperbacks. Nothing is printed until someone orders a copy, so a book can stay inexpensive and be corrected between terms. This page walks through the pipeline as the patent volumes went through it. Other print-on-demand services work much the same way; only the upload screens and the cover arithmetic differ.

## The pipeline at a glance

| Step | Who | What happens |
|---|---|---|
| 1. Lock the content | Author | The text is final and recorded in a content lock. |
| 2. Create the paperback in KDP | Author | Title, author, description and categories; KDP assigns a free ISBN. |
| 3. Build the print interior | Engine | `build-volume --kdp` with the ISBN in the manifest; the print preflight runs. |
| 4. Make the cover | Engine (or a designer) | `casebook cover` builds one PDF wrap sized to the page count, with room for KDP's barcode, and checks it. |
| 5. Upload and preview | Author | Interior and cover go to KDP; the Print Previewer checks them. |
| 6. Order a proof | Author | A printed copy arrives in about a week. |
| 7. Correct and publish | Author + engine | Fix what the proof shows, rebuild, re-upload, set the price, publish. |
| 8. Update between terms | Author + engine | Re-upload new files to the same title; the ISBN and listing stay. |

## 1. Lock the content

Print only from a locked, verified build ([how-a-book-gets-made.md](how-a-book-gets-made.md), step 6). The lock records the hash of every input, so the printed book can always be traced back to the reviewed text. If the proof shows a mistake, the fix goes through a documented lock revision, not a quiet edit to the PDF.

## 2. Create the paperback in KDP

Sign in to KDP with an Amazon account and create a paperback. The first page asks for title, subtitle, series, edition, author, a description, categories and keywords. For a multi-volume casebook, set a series so Amazon links the volumes.

On the content page, take KDP's **free ISBN**; the imprint becomes "Independently published." Save the draft. You need the ISBN before the final interior build, because it prints on the copyright page.

## 3. Build the print interior

Put the ISBN and imprint in the volume manifest (`units/volume-N.yaml`), then:

```bash
casebook build-volume units/volume-1.yaml --kdp --out units/build/kdp/volume-1
```

The `--kdp` build drops the draft line, strips links and bookmarks, reverifies the stripped file and runs the print preflight: fonts embedded, page size, folio parity, a page count KDP prints at the trim (white paper by default) and no leftover `TODO-METADATA` markers. Run `casebook preflight <pdf>` to repeat the check by itself (`--paper cream` for a cream interior, whose page limit is lower).

**The build's exit status reflects content verification only.** A failed preflight is reported (its findings print as warnings, `preflight.json` records `passed: false`, the run's `run.json` records `preflight_passed: false`, and the command prints `KDP preflight: FAILED`), but `build-volume --kdp` and `build --kdp` still exit 0 and promote the PDF. Do not upload a PDF whose preflight failed. Any automation that uploads must require `preflight_passed: true` in `run.json` first.

Note the page count. **KDP pads an odd-length interior with a blank last page**, so a 433-page PDF prints as 434. Size the cover for the padded count.

For the hyperlinked PDF that ships beside the print book, build the same volume with `--digital` instead; see [The digital edition](digital-edition.md). For a text edition that AI tools can read, run `casebook export-ai` on the digital build; see [The AI-ready text edition](ai-edition.md).

In KDP, choose print options that match the build: black-and-white interior, white paper, the manifest's trim size (the patent books are 7 × 10 in), no bleed, and the cover finish you prefer (the patent books use matte).

Every volume prints a credit line at the foot of the copyright page, with the Casebook Builder icon: "Created by the Penn Carey Law AI Project Casebook Builder · pennai.law/casebook." The URL prints in every edition; in the digital edition the line is also a link. Change or remove it with the `credit` key in the volume manifest (a unit manifest has no copyright page and does not take `credit`; for a unit's cover use `cover.mark: false`). The same settings shape the cover's lockup, `show_url: false` included:

```yaml
credit: false                     # no credit line
credit: {text: "Built with Casebook Builder", icon: false}
credit: {show_url: false}         # the text without the URL
credit: {url: "https://example.org/books/"}   # links there and prints example.org/books
credit: {colophon_mark: false}    # no lockup on the colophon page
```

A book with a colophon page also carries the large Casebook Builder lockup under the colophon text: the icon with "Created by the Penn Carey Law AI Project / Casebook Builder · pennai.law/casebook", centred. `credit: false` removes it along with the credit line.

## 4. Make the cover

`casebook cover` builds the whole wrap (back, spine and front on one page) from the volume manifest's `cover:` block, checks it in a scratch directory, and writes the upload file only if the check passes.

```bash
casebook cover units/volume-1.yaml --pages 422 --out units/build/kdp/volume-1-cover
casebook cover units/volume-1.yaml --from-pdf units/build/kdp/volume-1/volume-1.pdf
```

- `--pages N` or `--from-pdf INTERIOR.pdf` gives the page count. An odd count is padded by one blank page, as KDP pads it, and the command says so. A count KDP will not print at the trim and paper is refused, checked after padding. The limits are KDP's black-ink paperback table, shared with `casebook preflight`: 24 pages minimum; at most 828 on white and 776 on cream for 6 × 9, 7 × 10 and 8 × 10; at 8.5 × 11, 590 on white and 550 on cream. `cover --check` reports the same limit as an `interior-pages` error.
- `--paper white|cream` (default white) sets the spine: pages × 0.002252 in on white, × 0.0025 in on cream.
- The trim: with `--from-pdf`, the interior's own page size (every page must be one supported trim); otherwise `cover.trim`, else the manifest's `editorial.layout.trim`, else 7 × 10. `--trim` overrides it, but with `--from-pdf` a `--trim` or an explicit `cover.trim` that disagrees with the interior is an error, since the wrap would not fit the book. 7 × 10, 8 × 10, 6 × 9 and 8.5 × 11 are supported. The engine sets interiors at 7 × 10, 8 × 10 and 8.5 × 11 only, and `casebook preflight` checks those three; 6 × 9 is for covers of interiors made elsewhere.
- Output (default `<manifest dir>/build/<id>-cover/`): `cover.pdf` (the upload file, metadata stripped), `cover-preview.png` (100 dpi) and `cover-check.json`, written only when the check passes. A cover that fails leaves any earlier passing files untouched and writes the candidate as `cover.failed.pdf`, `cover-preview.failed.png` and `cover-check.failed.json`; the next passing build removes them.

The layout keeps every text item at least 0.375 in inside the trim and the folds, sets spine text 0.125 in from each fold where the spine allows and never closer than KDP's 0.0625 in, keeps a 2.0 × 1.2 in barcode area at the back's lower right (inside the safe area) completely clear, and uses no text under 7 pt. Spine text is left off below 80 pages (KDP prints spine text only on books with more than 79 pages; set `cover.spine_text_min_pages` or `--spine-text-min-pages` if KDP changes that), and on spines too narrow to hold it at 7 pt (below about 125 pages on white paper at 7 × 10). The Casebook Builder lockup goes at the back's lower left and the icon at the spine foot, unless the volume manifest says `credit: false` or the `cover:` block says `mark: false`.

The build runs the cover check and fails on any error, without replacing `cover.pdf`. To check a cover PDF on its own, from this engine or not:

```bash
casebook cover --check cover.pdf --pages 422 --trim 7x10 --paper white
```

It checks one page, the exact sheet size, embedded fonts, the 7 pt minimum, live-area and spine clearances, the spine-text page minimum, a clear barcode reserve and no links or annotations, and writes `<cover>-check.json` (or `--report FILE`). Exit status 1 means it failed.

Back-cover text that will not fit above the barcode reserve stops the build with a message; shorten `back_text` or `author_bio`. See [manifests-and-specs.md](manifests-and-specs.md) for the `cover:` block.

### The arithmetic, if you make the cover yourself

KDP wants one PDF covering back, spine and front, with 0.125 in bleed on every outer edge.

- Spine width (white paper) = printed pages × 0.002252 in.
- Full width = 2 × trim width + spine + 2 × 0.125 in. Height = trim height + 2 × 0.125 in.
- Example: 434 pages at 7 × 10 gives a 0.977 in spine and a 15.227 × 10.25 in sheet.
- Keep text at least 0.125 in inside the spine edges and at least 0.375 in from the trim.
- Leave the lower right of the back cover clear; KDP prints the barcode there.
- Put the Casebook Builder mark at the lower left of the back cover with the credit "Created by the Penn Carey Law AI Project / Casebook Builder · pennai.law/casebook", and the icon alone at the foot of the spine, turned to run with the spine text. The icon files are in [`docs/assets/`](assets/).

Rebuild the cover whenever the page count changes. KDP's cover calculator gives the exact dimensions for any page count and paper.

## 5. Upload and preview

Upload the interior and the cover PDF, and let KDP add the barcode. Open the **Print Previewer** and page through the whole book: it flags text in the margins, page-size mismatches and cover problems. Fix and re-upload until it passes.

KDP asks whether the book contains AI-generated text, images or translations. Answer for your own book. For a book made with this workflow, consider AI-assisted drafting and review of the text, and any AI-produced cover art or diagrams.

## 6. Order a proof

From the bookshelf, order a printed proof. It costs the printing price plus shipping and usually arrives in about a week. Read it as a student will: figure legibility, running heads, the page references in the Table of Cases and Index, the spine, and the cover colours on real paper.

## 7. Correct and publish

Corrections go back through the engine: fix the spec or apparatus, record a lock revision, rebuild with `--kdp`, and replace the files with "Edit paperback content." You don't start over or lose the ISBN. Set territories, royalty plan and list price on the pricing page, then publish. KDP reviews the book, which usually takes up to three days. The paperback is typically orderable within a few days of approval; tell students to allow about a week for delivery.

## 8. Update between terms

To revise the book, rebuild and re-upload the interior (and the cover, if the page count changed) on the same title. KDP re-reviews the new files before they go live. For a substantial new edition, consider a new title and ISBN so students can tell editions apart. A dated edition line in the manifest ("Spring 2028 Edition") helps either way.
