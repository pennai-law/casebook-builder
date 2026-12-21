# Changelog

## 1.1.0

- Digital edition (`build-volume --digital`): the print interior's pages with live links, a PDF outline and document metadata. Every page's text is checked against the print interior, and the build fails on any difference.
- Case source links from a checked case-links ledger (`apparatus.case_links`, or `--case-links`), with fallback to each case's fetch record. URLs that are not reader pages are flagged, and `fetch` now records the cluster URL.
- A vector link icon after each linked case caption. It takes no layout width, so pages and text still match print.
- AI-ready text edition (`casebook export-ai`): whole volumes, one Markdown file per component with a YAML header, `chunks.jsonl` and `llms.txt`, with printed page markers. Word-exactness and every page marker are checked against the build.

## 1.0.0 (first public release)

- Engine: fetch, assemble against a validated extraction spec, verify every excerpt against the source, render with Typst.
- Editorial options at book, part and case level, with presets `neutral` (default), `wagner-patent` and `baker-torts`.
- Citation transforms, declared and verified: keep the first of a string of three or more case citations; drop citation-only footnotes.
- Continuous volumes with Selected Statutes, Table of Cases, Index and Contents; KDP print interior (`build-volume --kdp`) with print preflight; student draft PDF.
- `casebook cover`: builds and checks a KDP paperback cover wrap.
- Credit line and colophon lockup, configurable with `credit:`.
- Typst is the only renderer; the legacy ReportLab renderer and its TeX Gyre fonts were removed before release.
- Distributed as `casebook-builder`; the command and import remain `casebook`.

## 1.2.0 (planned)

- Currency register: per-source check date and citator status, with a build warning when a check is stale.
- Openly licensed text reprinted with license checks and required attribution.

## 2.0.0 (planned)

- AI-drafted book text with anchored, verified claims and recorded review.
