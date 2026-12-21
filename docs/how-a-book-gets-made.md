# How a book gets made

This is the workflow behind *Patent Law & Policy* (two volumes, about 850 pages, Spring 2027). It was built with this engine, Claude Code and Codex. The engine handles the mechanical part. The judgment stays with the author: which cases go in, where to cut them, what the notes say.

The whole process rests on one principle. **Nothing that reaches a student is unverified.** Every excerpt is checked against the full opinion, and every cut is either marked or falls into a short list of silent removals. Every citation is checked against a primary source. Every printed page is compared with what was supposed to print.

## The pieces

A book is a content repository the engine reads. A typical layout:

```
my-casebook/
  units/part01-*.yaml        one manifest per part, components in teaching order
  units/volume-1.yaml        a printed volume: title matter plus its parts
  cases/<id>.spec.json       what to keep from each opinion, and any repairs
  cases/raw/<id>.md          the full opinion as fetched, never edited by hand
  cases/raw/<id>.meta.json   where it came from (CourtListener or Caselaw Access Project)
  apparatus/*.md             the author's own prose: part intros, notes
  statutes/*.md              statutory text
  figures/                   patent drawings and original diagrams
```

[manifests-and-specs.md](manifests-and-specs.md) documents each file. [`examples/minimal/`](../examples/minimal/) is a two-case book you can build in a minute.

## 1. Choose the cases

Start from the course, not the engine. For each part, list principal cases and note cases. Write down what each one is for: the holding it teaches, the exercise or class it supports.

An AI agent is useful here as a researcher. It can propose modern cases that extend a classic, find the opinion, and verify the citation on CourtListener. It should not pick for you. In the patent book, every case list went through an author review gate before anything was fetched.

## 2. Fetch and edit each opinion

The `casebook fetch` subcommand isn't wired up yet. Fetch from Python, which tries CourtListener first and falls back to the Harvard Caselaw Access Project. It writes the raw text and a provenance file:

```python
from pathlib import Path
from casebook.fetch import fetch_case
fetch_case("339 U.S. 605", "graver-tank", Path("cases/raw"))
```

CourtListener's API needs a token: set `COURTLISTENER_TOKEN`, or put the token alone in `~/.config/courtlistener/api-key` (mode 600; the environment variable wins). Get one from courtlistener.com under Profile, API. Without a token the default `provider="auto"` skips CourtListener and fetches from CAP only. With a token, auto mode tries CourtListener first; if that request fails (a 401, a rate limit, a timeout or a network error) it records the failure in the provenance file's `misses`, issues a `ProviderFallbackWarning`, and falls back to CAP. `provider="courtlistener"` or `provider="cap"` uses that source alone and raises its errors unchanged.

The raw file is the source of truth and is never edited. All editing happens in the spec: keep and omit ranges anchored on exact phrases in the opinion, inserted editorial summaries, and declared `fixes` for OCR errors. Then preview the result:

```bash
casebook preview cases/<id>.spec.json cases/raw/<id>.md --out cases/<id>.spec.preview.md
```

Read the preview the way a student will. The editing rules are in [editorial-rules.md](editorial-rules.md). The most important ones: every case runs to its disposition, every cut is marked, and nothing the excerpt points back to ("as noted above") is left dangling.

Agents can draft specs well, but each one needs a human or second-agent read against the full opinion.

## 3. Write the notes

Notes and part introductions are the author's original prose, in `apparatus/`. Commercial casebooks are useful guides to coverage. Their text and close paraphrases stay out. The patent book's notes are short: what the case held, why it matters, how it connects. They include no discussion questions.

## 4. Build and verify each part

```bash
casebook build units/part01-foundations.yaml --out units/build/part01
```

A build assembles every component and verifies the assembled text against the raw opinions and specs before rendering anything. It then renders the PDF and verifies that too. Each attempt leaves a run bundle, and `<unit>.current.json` points at the last verified one. Read every warning in context. A passing build is evidence for the editor, not a sign-off.

## 5. Review in a loop until two reviewers agree

Each part was reviewed by Claude and by Codex independently, against a written brief. The brief carries the editorial rules, the review standard ("review as a critical book editor would") and a fixed output format ending in `Verdict: APPROVE` or `Verdict: REVISE`.

The runner needs the [Codex CLI](https://github.com/openai/codex) (`codex`) on PATH and signed in. Run it from the engine checkout and point it at your content repository; the brief, the part and the output directory are yours to supply (the paths below are placeholders, not files this repository ships):

```bash
# <engine>: this checkout; <book>: your content repository
<engine>/tools/review/codex_review.sh <book> zz_docs/review-brief.md part07 1 <book>/zz_docs/review-loop
```

The brief path is relative to the content repository; the output directory is resolved to an absolute path before Codex starts, so every round's files land in one place. From round 2 on, the prompt points Codex at the previous round's `<scope>-r<N>-codex-review.md`, `<scope>-r<N>-claude-review.md` and `<scope>-r<N>-response.md` in that directory. The verdict is the review's last line.

The coordinator reads both reviews and fixes what's real. A response file records what changed and what was declined, and why. Then the next round runs, with each reviewer reading the earlier reviews and the response. The loop ends when both approve. Every loop also includes one overall-fit review that asks whether the part works in the book, not just whether it is correct.

Treat every agent report as a claim to check. In the patent book, reviewers caught fabricated-looking citations, silent cuts, stale cross-references and at least one unauthorized change recorded as authorized.

## 6. Lock the content

When a volume's parts are approved, record a content lock: a JSON file with the hash of every input (specs, raw opinions, apparatus, figures, manifests) and of the verified build. After the lock, a change needs a documented lock revision. This is what keeps the print edition, the digital edition and the reviewed text the same book.

## 7. Produce the apparatus

After the lock, the engine derives the Contents and helps build the Table of Cases and the Index from ledgers the author curates. Statutory appendices come from the official U.S. Code XML and are checked word for word. A Claude and Codex loop reviews the apparatus the same way as the parts.

## 8. Print

```bash
casebook build-volume units/volume-1.yaml --kdp --out units/build/kdp/volume-1
```

The `--kdp` build drops the draft line, strips links, metadata and bookmarks, reverifies the stripped file and runs the print preflight: fonts embedded, page size, folio parity and leftover metadata markers. Run `casebook preflight <pdf>` to repeat the check by itself. [print-and-kdp.md](print-and-kdp.md) covers the cover (spine width from page count), the ISBN and the proof.

## What it took

The engine's test suite grew from about 150 tests to more than 1,000 while the two volumes were made. Most of the new tests came from a specific failure a reviewer found in a real opinion: a page marker splitting a word, a parallel citation left behind, a cut that went unmarked. That is the intended way to extend it.
