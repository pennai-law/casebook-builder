# The digital edition

The digital edition is the print interior with live links. It has the same pages as the KDP file, with the same text on each page. The only differences are links, bookmarks and document metadata, none of which changes what a page shows.

```bash
casebook build-volume units/volume-1.yaml --digital --out units/build/digital/volume-1
```

`--digital` and `--kdp` are separate editions; the command refuses both at once. Output is named as the other editions are: `<out>/<volume>.pdf`, with the run bundle under `<out>/runs/<volume>/<run id>/`.

## What it adds

- **Outline (bookmarks):** title page, copyright page, colophon, Summary of Contents and Contents; each part, its sections, and each case under its section (or under the part when no section precedes it); then each back-matter section: Sources and Reuse, the statutes appendix, Table of Cases and Index. Notes heads are left out. The file opens with the bookmarks panel showing.
- **Contents links:** every entry in the Summary of Contents and the Contents, title and folio, links to its heading.
- **Table of Cases and Index links:** every page number links to the page it names; in a run such as 45–47, both ends link.
- **Case source links:** each case name in a case caption links to the opinion's source, the `url` field of `cases/raw/<id>.meta.json` (the fetch record; CourtListener for this book). A case with no meta file or no URL keeps its caption and gets no link; the build reports it as a `case-link` warning. So does a URL that is no page for a reader: a CourtListener API URL (`/api/rest/...`, which answers 401 without a token) or a bare host. CourtListener pages are keyed by cluster, not opinion, so a link must be `/opinion/<cluster id>/...`; `casebook fetch` now records the API's `absolute_url`, but meta files written by earlier fetches may carry the API URL or `/opinion/<opinion id>/`, which opens a different case whenever the two ids differ. Refetch or correct those before shipping.
- **Link icon:** a linked case caption (a principal case) ends with a small chain-link icon, drawn as vector shapes, 0.25em after the name, about 0.7em tall and centred on the x-height, linked to the same URL. It sits in a zero-width box after the name's last line, so no line break or page changes, and it is no text, so text extraction matches print. The build checks every icon stays inside the text area; one that would reach into the outer margin is drawn there and reported as a `caption-icon` warning. `run.json` records `caption_icons` (count and any overflow).
- **Metadata:** document title, author and subject (the manifest's `title`, `author` and `volume_label`).
- The footnote links and the credit-line link that the draft edition also carries.

Links take no colour or underline, so the page looks as it does in print. The draft line is off, as in the KDP edition.

## Case links ledger

Checked reader URLs can live in a ledger instead of the meta files: name it under the volume manifest's `apparatus:` block,

```yaml
apparatus:
  case_links: "../apparatus-data/volume-1/case-links.json"
```

or pass one for a single run with `--case-links <file>` (digital only; it replaces the manifest's ledger). The ledger is a JSON object keyed by case spec id, validated against `casebook/schemas/case-links.schema.json`:

```json
{"alice": {"url": "https://www.courtlistener.com/opinion/8168051/alice-corp-v-cls-bank-intl/",
           "cluster_id": 8168051, "case_name": "Alice Corp. v. CLS Bank International",
           "citation": "573 U.S. 208", "checked": "2026-12-21"}}
```

A case with an entry links to its `url`; a case without one falls back to its meta `url`, with the warnings above. An invalid ledger fails the build. `run.json` records the ledger's entry count as `case_links_ledger`.

## The integrity check

A digital build checks word-exactness itself, every time; a failure fails the build. After rendering the linked PDF it:

1. runs the usual `verify_pdf` checks on every part, the Sources and Reuse section and the statutes appendix, and checks the front matter;
2. copies the digital PDF and strips the copy exactly as the KDP edition is stripped (metadata, bookmarks, links and annotations removed);
3. compiles the print interior from the same inputs, with links off and the print credit line, and strips it the same way;
4. compares the text of every page (pymupdf extraction, running heads and folios included): the digital file against its stripped copy, and the stripped copy against the print interior. A different page count, or any page whose text differs, is an error.

`run.json` records the result under `print_equivalence` (page counts, the pages that differ, hashes of the two stripped files) and a link inventory under `links`: internal links, URI links by host, outline entries by level, the metadata and how many case source URLs are linked. A case URL from a meta file that is not linked in the PDF is an error.

The digital file is not for KDP, so no preflight runs. Upload the `--kdp` build to KDP.
