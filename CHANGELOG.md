# Changelog

## 1.0.0 (first public release)

- Engine: fetch, assemble against a validated extraction spec, verify every excerpt against the source, render with Typst.
- Editorial options at book, part and case level, with presets `neutral` (default), `wagner-patent` and `baker-torts`.
- Citation transforms, declared and verified: keep the first of a string of three or more case citations; drop citation-only footnotes.
- Continuous volumes with Selected Statutes, Table of Cases, Index and Contents; KDP print interior (`build-volume --kdp`) with print preflight; student draft PDF.
- `casebook cover`: builds and checks a KDP paperback cover wrap.
- Credit line and colophon lockup, configurable with `credit:`.
- Typst is the only renderer; the legacy ReportLab renderer and its TeX Gyre fonts were removed before release.
- Distributed as `casebook-builder`; the command and import remain `casebook`.

## 1.1.0 (planned)

- Currency register: per-source check date and citator status, with a build warning when a check is stale.
- Openly licensed text reprinted with license checks and required attribution.
- Hyperlinked digital edition PDF, word-exact to the print edition.

## 2.0.0 (planned)

- AI-drafted book text with anchored, verified claims and recorded review.
