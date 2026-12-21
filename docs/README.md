# Casebook Builder documentation

- [How a book gets made](how-a-book-gets-made.md): the full workflow, from case list to printed proof, as used for *Patent Law & Policy*.
- [Editorial rules](editorial-rules.md): the editing standard for opinions and notes.
- [Manifests and specs](manifests-and-specs.md): the three files that drive a build.
- [Printing with KDP](print-and-kdp.md): interior, cover arithmetic, ISBN and proof.
- [The digital edition](digital-edition.md): `build-volume --digital`, the print pages with live links, bookmarks and metadata, checked page by page against the print interior.
- [The AI-ready text edition](ai-edition.md): `export-ai`, the book as Markdown for AI tools, with printed page markers, per-component files, chunks and `llms.txt`.
- [`examples/minimal/`](../examples/minimal/): a two-case book you can build offline.
- [`tools/review/codex_review.sh`](../tools/review/codex_review.sh): launches a read-only Codex review round.
- [History](history/): where the project started, and a summary of the original 2026 design, which this engine superseded.
