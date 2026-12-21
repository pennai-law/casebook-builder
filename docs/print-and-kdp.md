# Printing with Kindle Direct Publishing

The patent volumes print through Amazon KDP as 7 × 10 in paperbacks: black and white, white paper, matte cover, no bleed. Other print-on-demand services work the same way. Only the cover arithmetic and the upload screens differ.

## The volume manifest

`units/volume-N.yaml` holds the title matter: title, volume label, edition, author, ISBN, imprint, copyright and license text, and the ordered list of part manifests. Leave the ISBN as `TODO-METADATA` until KDP assigns one. The preflight refuses to pass a PDF that still prints the marker.

Every book prints a credit line at the foot of the copyright page, with the Casebook Builder icon: "Created by the Penn Carey Law AI Project Casebook Builder · pennai.law/casebook." The URL prints in every edition; in the digital edition the line is also a link. Change or remove it with the `credit` key:

```yaml
credit: false                     # no credit line
credit: {text: "Built with Casebook Builder", icon: false}
credit: {show_url: false}         # the text without the URL
credit: {url: "https://example.org/books/"}   # links there and prints example.org/books
credit: {colophon_mark: false}    # no lockup on the colophon page
```

A book with a colophon page also carries the large Casebook Builder lockup under the colophon text: the icon with "Created by the Penn Carey Law AI Project / Casebook Builder · pennai.law/casebook", centred. `credit: false` removes it along with the credit line.

## Interior

```bash
casebook build-volume units/volume-1.yaml --kdp --out units/build/kdp/volume-1
```

Check the page count. KDP pads an odd-length interior with a blank last page, so a 433-page PDF prints as 434 pages.

For the hyperlinked PDF that ships beside the print book, build the same volume with `--digital` instead; see [The digital edition](digital-edition.md).

## Cover

KDP wants one PDF covering back, spine and front, with 0.125 in bleed on each outer edge.

- Spine width (white paper) = printed pages × 0.002252 in.
- Full width = 2 × trim width + spine + 2 × 0.125 in. Height = trim height + 2 × 0.125 in.
- For 434 pages at 7 × 10: spine 0.977 in, sheet 15.227 × 10.25 in.
- Keep text at least 0.125 in inside the spine edges. Leave the lower right of the back cover clear for KDP's barcode.
- Put the Casebook Builder mark on the back cover, lower left (clear of the barcode), with the two-line credit "Created by the Penn Carey Law AI Project / Casebook Builder", and the icon alone at the foot of the spine. The icon files are in `docs/assets/`; use the mono or a light recolour on dark covers.

Rebuild the cover whenever the page count changes.

## Make the cover

`casebook cover` builds the whole wrap (back, spine and front on one page) from the volume manifest's `cover:` block and checks it before writing it.

```bash
casebook cover units/volume-1.yaml --pages 422 --out units/build/kdp/volume-1-cover
casebook cover units/volume-1.yaml --from-pdf units/build/kdp/volume-1/volume-1.pdf
```

- `--pages N` or `--from-pdf INTERIOR.pdf` gives the page count. An odd count is padded by one blank page, as KDP pads it, and the command says so.
- `--paper white|cream` (default white) sets the spine: pages × 0.002252 in on white, × 0.0025 in on cream.
- The trim comes from `cover.trim`, else the manifest's `editorial.layout.trim`, else 7 × 10; `--trim` overrides it. 7 × 10, 8 × 10, 6 × 9 and 8.5 × 11 are supported.
- Output (default `<manifest dir>/build/<id>-cover/`): `cover.pdf` (the upload file, metadata stripped), `cover-preview.png` (100 dpi) and `cover-check.json`.

The layout keeps every text item at least 0.375 in inside the trim and the folds, sets spine text 0.125 in from each fold where the spine allows and never closer than KDP's 0.0625 in, keeps a 2.0 × 1.2 in barcode area at the back's lower right (inside the safe area) completely clear, and uses no text under 7 pt. Spine text is left off below 80 pages (KDP prints spine text only on books with more than 79 pages; set `cover.spine_text_min_pages` or `--spine-text-min-pages` if KDP changes that), and on spines too narrow to hold it at 7 pt (below about 125 pages on white paper at 7 × 10). The Casebook Builder lockup goes at the back's lower left and the icon at the spine foot, unless the manifest says `credit: false` or `cover.mark: false`.

The build runs the cover check and fails on any error. To check a cover PDF on its own, from this engine or not:

```bash
casebook cover --check cover.pdf --pages 422 --trim 7x10 --paper white
```

It checks one page, the exact sheet size, embedded fonts, the 7 pt minimum, live-area and spine clearances, the spine-text page minimum, a clear barcode reserve and no links or annotations, and writes `<cover>-check.json` (or `--report FILE`). Exit status 1 means it failed.

Back-cover text that will not fit above the barcode reserve stops the build with a message; shorten `back_text` or `author_bio`. See [manifests-and-specs.md](manifests-and-specs.md) for the `cover:` block.

## Upload and proof

1. Create the paperback in KDP and take the free ISBN. Put it in the manifest and rebuild the interior.
2. Upload the interior and cover and check both in the Print Previewer.
3. Order a physical proof. Check figure legibility, the spine, running heads and the back matter on paper before you approve.

KDP asks whether AI tools were used to create the text, images or translation. Answer for your own book.
