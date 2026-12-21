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

## Cover

KDP wants one PDF covering back, spine and front, with 0.125 in bleed on each outer edge.

- Spine width (white paper) = printed pages × 0.002252 in.
- Full width = 2 × trim width + spine + 2 × 0.125 in. Height = trim height + 2 × 0.125 in.
- For 434 pages at 7 × 10: spine 0.977 in, sheet 15.227 × 10.25 in.
- Keep text at least 0.125 in inside the spine edges. Leave the lower right of the back cover clear for KDP's barcode.
- Put the Casebook Builder mark on the back cover, lower left (clear of the barcode), with the two-line credit "Created by the Penn Carey Law AI Project / Casebook Builder", and the icon alone at the foot of the spine. The icon files are in `docs/assets/`; use the mono or a light recolour on dark covers.

Rebuild the cover whenever the page count changes.

## Upload and proof

1. Create the paperback in KDP and take the free ISBN. Put it in the manifest and rebuild the interior.
2. Upload the interior and cover and check both in the Print Previewer.
3. Order a physical proof. Check figure legibility, the spine, running heads and the back matter on paper before you approve.

KDP asks whether AI tools were used to create the text, images or translation. Answer for your own book.
