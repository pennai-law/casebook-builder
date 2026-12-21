# The AI-ready text edition

`casebook export-ai` turns built volumes into Markdown that AI tools can read: Claude Projects, NotebookLM, ChatGPT, or a search index of your own. The words are the build's exactly. Page markers give the printed page numbers, so a reader citing a page lands on the same page in print.

```bash
casebook build-volume units/volume-1.yaml --digital --out units/build/digital/volume-1
casebook build-volume units/volume-2.yaml --digital --out units/build/digital/volume-2
casebook export-ai units/volume-1.yaml units/volume-2.yaml \
    --build-root units/build/digital --out ai-edition
```

Each volume is read from its current verified build: `<build root>/<volume id>/<volume id>.current.json`, or the manifest's own `build/<volume id>/` when `--build-root` is left out. Normally that is the digital build. The output directory must be new or empty.

## What it writes

| File | Contents |
|---|---|
| `<volume>-full.md` | The whole volume: a short header, the volume's reuse notice, then the text |
| `<volume>/part-NN-<title>/NN-<name>.md` | One file per component (a case, a statute, a piece of commentary), with a YAML header: `book`, `volume`, `part`, `section`, `title`, `kind`, and where known `citation`, `source_url`, `print_pages` and `reuse` |
| `chunks.jsonl` | Every component split into passages, at `##`/`###` headings and then at paragraph breaks near `--chunk-words` (default 900), each with its file, part, section, title, citation, heading and `page_start`/`page_end` |
| `llms.txt` | A linked table of contents, by volume, part and section, with page ranges |
| `LICENSE-<volume>.md` | Each volume's `license` file |
| `README.md` | A short description of the edition; `--readme FILE` ships your own instead (for example, one written for students) |
| `export.json` | The runs exported and the counts |

A case's `source_url` is the one the digital edition links: the case-links ledger's checked URL, else the fetch record's. Figures appear as their written descriptions. The Table of Cases and Index are left out, since a reader's search tool does their work.

## Page markers

`{{p. 77}}` marks where printed page 77 begins, using the printed folio. A page that begins a paragraph, heading, quotation or list item gets its marker on a line of its own before it. A page that begins mid-sentence or inside a table cell gets an inline marker before its first word. A page with no running text, such as a full-page drawing, is marked before that figure.

## Checks

The export fails rather than ship text that differs from the book:

- It re-assembles every part with the engine and refuses unless the result is byte for byte the run's part Markdown. An edit to the content, or an engine change, since the build is caught here, with a message to rebuild.
- Removing the markers from each full volume gives back the run's Markdown exactly.
- Every non-blank body page gets a marker. The words after each marker must open that printed page. For a page that opens with a floated figure, they must appear on the page and not at the foot of the page before. A failure is an `ai-page-check` or `ai-page-unplaced` error, and the command exits 1.
