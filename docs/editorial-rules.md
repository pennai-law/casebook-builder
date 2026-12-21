# Editorial rules

These rules governed *Patent Law & Policy*. They generalize to any casebook built from judicial opinions. The engine enforces the mechanical ones and flags others; the rest are for the editor and the reviewers. Adopt them, change them, and write your own in your review brief. Rules marked *(option)* are editorial settings a book can change; the default named is the `neutral` preset's, and [manifests-and-specs.md](manifests-and-specs.md#editorial-options-editorial-editorialschemajson) lists every preset.

## Integrity

1. **Never fabricate.** Verify every citation against a primary source: CourtListener or the official reporter for cases, the U.S. Code for statutes, the journal or OpenAlex for scholarship. Tag anything uncertain `[VERIFY]` while drafting and resolve every tag before a build is reviewed.
2. **The raw opinion is never edited by hand.** Every change to the court's text is a declared spec operation: a keep or omit range, an inserted bracketed summary, or a `fix` with its reason.
3. **Notes are original.** Commercial casebooks can guide which cases to choose and what notes should cover. Their text, and close paraphrases of it, stay out of the book.
4. **Copyrighted secondary sources are cited, not reproduced.**

## Editing an opinion

5. **Every case runs to its disposition** and keeps every holding the part teaches.
6. **Mark every cut inside the court's own text** with an ellipsis or an omission line. *(option: `omission_mark`, `. . .` or `…`; `deletion_notice` and `judge_title` for an omitted separate opinion.)* Only a short list of removals is silent: reporter star pages, cut footnote markers, the caption and counsel blocks, and the citation forms in rule 8.
7. **Keep what the holding turns on.** If the court compares the claim with a prior-art reference, or a statute with a regulation, the reader sees both.
8. **Strip apparatus the student doesn't need.** Remove parallel reporter citations (keep the first official one), record and appendix cites, Westlaw and LEXIS star pins, slip-opinion page cites, and party-brief and oral-argument cites. An "Id." that points back to a removed cite goes with it. A brief cite whose parenthetical carries substance is an editorial call, not an automatic cut. Two further cuts are on by default: keep only the first cite of a string of three or more case citations, and drop a footnote that is nothing but citations. *(options: `citations.string_cite_keep_first`, `citations.drop_citation_only_footnotes`; both off in `wagner-patent`.)*
9. **No dangling back-references.** Whatever "supra," "as noted above" or "which read:" points to stays in the excerpt, or a bracketed editorial summary replaces it.
10. **No captions or docket blocks.** The case heading carries the name and citation.
11. **Quotations of 50 or more words become block quotes,** with no surrounding quotation marks. This applies to the court's text and to the notes. *(option: `block_quote_min_words`, default 50; `null` turns the check off.)*
12. **Repair source glitches only when you are sure.** Fix OCR errors and words split by page markers through declared fixes. Leave a spelling that may be the court's own unless the official reporter shows otherwise.

## Building the book

13. **Every item earns its place.** Each case and note should serve something in the course. Measure the reading load (words ÷ 500 gives a printed-page equivalent) and judge it against what the week needs, not against a page target.
14. **Pair classic cases with modern ones.** Foundational opinions read better next to recent appellate decisions that apply them, and next to scholarship that explains why the rule exists.
15. **Review as a critical book editor would.** Judge coherence across parts, the teaching arc, prose, consistent terms and cross-references, and whether every page earns its place, not only correctness.
16. **Lock content before producing the apparatus.** After the lock, any change is a documented revision with new hashes.
