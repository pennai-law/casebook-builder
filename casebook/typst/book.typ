// Casebook template (the conventional casebook layout): 7 x 10 in KDP paperback, no bleed.
//
// Used as `#show: book.with(part-title: [...], draft: "...")`. Defines every
// call casebook/typst/convert.py emits (see its module docstring) and
// styles the Typst built-ins it uses (#list, #enum, #table, #footnote,
// #raw, #smallcaps, #super). Values follow the Global Constraints of the
// KDP Typst plan: trim 504 x 720 pt, mirrored margins (inside 76, outside
// 70, top and bottom 66), Baskervville 10.2/12 at weight 450.
//
// Fonts load only from casebook/fonts plus Typst's embedded Libertinus
// Serif, and `fallback: false` holds everywhere: a character the face lacks
// is a build error (toolchain._reject_missing_glyphs), never a substitute.

#let serif = "Baskervville"
#let sans = "Cabin"
#let sc-sans = "Source Sans 3"     // true small caps in the part opener
#let dash-face = "Libertinus Serif" // em dash and Greek, which Baskervville lacks

#let body-size = 10.2pt
#let body-weight = 450
#let lead = 12pt
#let indent = 1.5em
#let gap = lead - body-size          // leading between lines, no par spacing

// ---- editorial options -------------------------------------------------------
// The build passes the resolved editorial options (casebook/editorial.py)
// as `typst compile --input` values. The defaults are the 7 x 10 design
// and the neutral preset, for a source compiled without them.
#let option(key, default) = sys.inputs.at(key, default: default)
#let points(key, default) = float(option(key, str(default))) * 1pt
#let notes-banner = option("cb-notes-banner", "Notes")
#let case-heading-style = option("cb-case-heading", "ruled-sans")
#let court-line = option("cb-court-line", "false") == "true"

// Live links (the digital edition, `cb-links` = "true"): Contents entries,
// Table of Cases and Index page numbers, and case names linked to the
// opinion's source. A link changes nothing on the page (Typst gives links
// no colour or underline), so the digital and print editions print the
// same text on the same pages; off, these calls set exactly the print text.
#let links-on = option("cb-links", "false") == "true"
#let maybe-link(dest, body) = if links-on and dest != none { link(dest, body) } else { body }

// ---- page geometry (trim and mirrored margins) -----------------------------
#let trim-width = points("cb-trim-width", 504)
#let trim-height = points("cb-trim-height", 720)
#let margin-inside = points("cb-margin-inside", 76)
#let margin-outside = points("cb-margin-outside", 70)
#let margin-top = points("cb-margin-top", 66)
#let margin-bottom = points("cb-margin-bottom", 66)
#let text-measure = trim-width - margin-inside - margin-outside
#let text-height = trim-height - margin-top - margin-bottom

// ---- running-head state ----------------------------------------------------
#let part-title-state = state("cb-part-title", none)
// Folio numbering: "1" in the body; "i" in a volume's front matter, until
// #body-start() resets the page counter to 1 and switches to arabic.
#let folio-style = state("cb-folio-style", "1")
// "front" in a volume's front matter (display pages: no head, folio or
// draft line), else "body".
#let matter = state("cb-matter", "body")

// Rules: KDP asks for lines of at least 0.75 pt, so no rule is thinner.
#let rule-weight = 0.75pt

#let head-text(body) = text(font: sans, weight: "bold", stretch: 85%,
                            size: 9pt, hyphenate: false, body)
#let folio-text(n) = text(font: serif, weight: "bold", size: 11.5pt,
                          numbering(folio-style.get(), n))

// The first family in the current font list, lower-cased (needs context).
#let first-face() = {
  let f = text.font
  let f = if type(f) == array { f.first() } else { f }
  lower(if type(f) == dictionary { f.name } else { f })
}

// Pages that open something on a right-hand page (a part, the back
// matter, a display page of the front matter): no running head there.
#let opener-pages() = query(<cb-opener>).map(o => o.location().page())

// Blank pages: those a #to-recto() break skipped over, strictly between the
// page of the label before the break and the page of the label after it.
// Neither label moves to a later page (zero-height tags stay with the
// content before them), so no layout decision depends on introspection.
#let blank-pages() = {
  let before = query(<cb-before-break>).map(m => m.location().page())
  let after = query(<cb-after-break>).map(m => m.location().page())
  let out = ()
  for (b, a) in before.zip(after) {
    for p in range(b + 1, a) { out.push(p) }
  }
  out
}

// A section head "opens" a page when its block starts at the top margin;
// the slack absorbs rounding, never a line of text (about 14pt).
#let top-slack = 4pt

#let running-head() = context {
  let pg = here().page()
  if matter.get() == "front" or pg in opener-pages() or pg in blank-pages() { return }
  let n = counter(page).get().first()
  if calc.even(pg) {
    // left-hand page: folio, then "Part N. Title" at the right
    grid(columns: (auto, 1fr), align: (left, right),
         folio-text(n), head-text(part-title-state.get()))
  } else {
    // right-hand page: the section in force at the top of the page, then
    // the folio (the casebook convention). That is the last section begun
    // before the page, or one whose head opens the page itself; a section
    // that begins lower down waits for the next recto. Only sections of
    // the current part count (those after the last opener); with none in
    // force yet, the part title stands in.
    let openers = query(selector(<cb-opener>).before(here()))
    let scope = if openers.len() > 0 {
      selector(<cb-sec>).after(openers.last().location())
    } else { selector(<cb-sec>) }
    let at-top = query(scope).filter(m => m.location().page() == pg
                                     and m.location().position().y <= margin-top + top-slack)
    let before = query(scope.before(here()))
    let cur = if at-top.len() > 0 { at-top.first().value }
              else if before.len() > 0 { before.last().value }
              else { part-title-state.get() }
    grid(columns: (1fr, auto), align: (left, right), head-text(cur), folio-text(n))
  }
}

#let running-foot(draft) = context {
  let pg = here().page()
  if matter.get() == "front" or pg in blank-pages() { return }
  let folio = if pg in opener-pages() {
    align(right, folio-text(counter(page).get().first()))
  }
  let line = if draft != none {
    align(center, text(font: sans, size: 7pt, draft))
  }
  stack(dir: ttb, spacing: 6pt, folio, line)
}

// Break to the next right-hand (odd) page. A blank left-hand page, when
// parity needs one, carries no running head, folio or draft line (see
// blank-pages()); the page counter still counts it.
#let to-recto() = {
  [#metadata(none) <cb-before-break>]
  pagebreak(weak: true, to: "odd")
  [#metadata(none) <cb-after-break>]
}

// An invisible component label, placed by the converter's `marks`.
#let cb-mark(id) = [#metadata(id) <cb-comp>]

// An invisible location marker, inline where a table-of-cases or index
// anchor starts (the converter's `locs`). The apparatus asks for its page.
// Off inside the Contents, which repeats captions that carry markers: a
// marker laid out there would send its entry to a front-matter page.
#let toc-mode = state("cb-toc-mode", false)
#let cb-loc(id) = context { if not toc-mode.get() [#metadata(id) <cb-loc>] }

// A Contents entry: kind "part", "section", "case", "notes" or "back".
#let toc-entry(kind, num, title) = [#metadata((kind: kind, num: num, title: title)) <cb-toc>]

// ---- the book ----------------------------------------------------------------
#let book(part-title: none, draft: none, folio-numbering: "1", body) = {
  // Document metadata: the digital edition passes the manifest's title,
  // author and subject; the print interior carries none (strip_for_kdp).
  set document(title: option("cb-doc-title", none), author: option("cb-doc-author", ()),
               description: option("cb-doc-subject", none))
  set page(
    width: trim-width, height: trim-height,
    margin: (inside: margin-inside, outside: margin-outside,
             top: margin-top, bottom: margin-bottom),
    header: running-head(), header-ascent: 22pt,
    footer: running-foot(draft), footer-descent: 22pt,
  )
  set text(font: serif, size: body-size, weight: body-weight, fallback: false,
           lang: "en", region: "us", hyphenate: true, number-type: "lining",
           top-edge: 0.8em, bottom-edge: -0.2em,
           costs: (hyphenation: 80%, runt: 100%, widow: 100%, orphan: 100%))
  set par(justify: true, leading: gap, spacing: gap,
          first-line-indent: (amount: indent, all: true),
          justification-limits: (spacing: (min: 80%, max: 150%),
                                 tracking: (min: -0.008em, max: 0.008em)))

  // Em dash and Greek come from Libertinus Serif (Baskervville's dash is
  // too short; it has no Greek at all). Weight follows the surrounding
  // text: 450 resolves to Libertinus Regular, bold to Libertinus Bold. The
  // dash swap applies to serif text only: a dash in Cabin or Source Sans
  // (running heads, captions, the draft line) keeps its own face.
  show "\u{2014}": it => context {
    if first-face() == lower(serif) { text(font: dash-face, it) } else { it }
  }
  show regex("[\u{0370}-\u{03FF}]+"): set text(font: dash-face)

  // Superscripts use the face's sups glyphs where it has them; synthesized
  // ones (e.g. a footnote marked "*") stay at the 7 pt floor.
  set super(size: 7pt)

  // Opinion footnotes: 8.5/10.5 under a 1 in rule. Marker and entry both
  // print the note's own numbering (the converter passes the court's
  // number, `numbering: n => "4"`), never the running footnote counter.
  // The entry prints the number and a space, as the opinion numbers it.
  set footnote(numbering: "1")
  set footnote.entry(separator: line(length: 1in, stroke: rule-weight),
                     clearance: 8pt, gap: 2pt, indent: 0pt)
  show footnote.entry: it => {
    let loc = it.note.location()
    let num = numbering(it.note.numbering, ..counter(footnote).at(loc))
    set text(size: 8.5pt)
    set par(leading: 10.5pt - 8.5pt, spacing: 10.5pt - 8.5pt,
            first-line-indent: (amount: indent, all: true))
    [#num #it.note.body]
  }

  // Code spans print in the body face: Typst's embedded mono font is not
  // one of the book's fonts.
  show raw: it => text(font: serif, size: 1em / 0.8, it.text)

  set list(indent: 1em, body-indent: 0.6em, spacing: gap + 2pt)
  set enum(indent: 1em, body-indent: 0.6em, spacing: gap + 2pt)
  show list: set par(first-line-indent: (amount: 0pt, all: true), justify: true)
  show enum: set par(first-line-indent: (amount: 0pt, all: true), justify: true)
  show list: it => block(above: 5pt, below: 5pt, it)
  show enum: it => block(above: 5pt, below: 5pt, it)

  set table(stroke: rule-weight, inset: 4pt)
  show table: set text(size: 9pt)
  show table: set par(justify: false, first-line-indent: (amount: 0pt, all: true))
  show table.cell.where(y: 0): set text(weight: "bold")
  show table: it => block(above: 8pt, below: 8pt, it)

  part-title-state.update(part-title)
  folio-style.update(folio-numbering)
  body
}

// ---- part opener -------------------------------------------------------------
// Opens on a right-hand page: a rule from the left margin into "PART 4",
// the title in large small caps below. No running head; folio at the foot.
#let part-opener(number, title) = {
  to-recto()
  part-title-state.update([Part #number. #title])
  [#metadata((kind: "part", label: number)) <cb-opener>]
  toc-entry("part", number, title)
  block(width: 100%, above: 0pt, below: 0pt, {
    set par(first-line-indent: 0pt, justify: false)
    grid(columns: (1fr, auto), column-gutter: 5pt, align: bottom,
      pad(bottom: 4pt, line(length: 100%, stroke: rule-weight)),
      text(font: sc-sans, weight: 430, size: 24pt, hyphenate: false,
           smallcaps[Part #number]))
  })
  v(4pt)
  block(width: 100%, above: 0pt, below: 0pt, {
    set par(first-line-indent: 0pt, justify: false, leading: 6pt)
    align(center, text(font: sc-sans, weight: 430, size: 32pt, hyphenate: false,
                       smallcaps(title)))
  })
  v(70pt)
}

// ---- section heads (4.2 FROM THE TSM TEST TO KSR) ------------------------------
// Bold italic capitals with a hanging decimal number; an italic case name
// inside the title toggles back to roman. Records the running head.
#let section(num, title) = {
  let running = if num == none { title } else { [#num #title] }
  block(above: 22pt, below: 13pt, sticky: true, breakable: false, width: 100%, {
    [#metadata(running) <cb-sec>]
    toc-entry("section", num, title)
    set par(first-line-indent: 0pt, justify: false, leading: 3pt)
    set text(size: 12.5pt, weight: "bold", style: "italic", hyphenate: false)
    if num == none { upper(title) } else {
      grid(columns: (2.6em, 1fr), num, upper(title))
    }
  })
}

// ---- lower heads ------------------------------------------------------------------
#let subhead(level, title) = {
  let (size, above, below, weight) = if level <= 2 { (11pt, 16pt, 7pt, "bold") }
    else if level == 3 { (body-size, 12pt, 5pt, "bold") }
    else { (body-size, 10pt, 4pt, body-weight) }
  block(above: above, below: below, sticky: true, breakable: false, width: 100%, {
    set par(first-line-indent: 0pt, justify: false, leading: 2pt)
    set text(size: size, weight: weight, style: "italic", hyphenate: false)
    title
  })
}

// With no title, the head is the Notes banner (an editorial option, default
// "Notes") in capitals; "Notes on <topic>" prints its full text as written
// (the verifier compares body text case-sensitively).
#let notes-head(title: none) = block(above: 20pt, below: 9pt, sticky: true, {
  toc-entry("notes", none, if title == none { notes-banner } else { title })
  set par(first-line-indent: 0pt, justify: false)
  text(font: sans, weight: "bold", size: 11pt, tracking: 0.02em, if title == none { upper(notes-banner) } else { title })
})

// ---- case caption --------------------------------------------------------------------
// The case heading style is an editorial option. "ruled-sans": title in
// Cabin 12.5 pt over a full-width rule, citation below in Cabin 8.5 pt.
// "centered-bold": title centered in bold serif 12.5 pt, citation centered
// below. With the court-line option, the court's name (the converter
// derives it from the citation) prints under the citation. Sticky, as is
// the judge line, so a caption always keeps company with the opinion's
// first lines.
// Content as plain text, for PDF bookmarks: text, spaces and quotes kept,
// markup dropped.
#let plain-text(c) = {
  if c == none { "" }
  else if type(c) == str { c }
  else if type(c) != content { str(c) }
  else if c.has("text") { plain-text(c.text) }
  else if c.has("children") { c.children.map(plain-text).join("") }
  else if c.has("body") { plain-text(c.body) }
  else if c.func() == smartquote { if c.double { "\u{201C}" } else { "\u{2019}" } }
  else if c == [ ] { " " }
  else { "" }
}

// ---- caption link icon (digital edition) ---------------------------------------
// A small chain link drawn with shapes (no glyph, so text extraction is
// unchanged): two rounded links at 45 degrees, overlapping by a third,
// fitting a `size` square, stroked in `fill` (the text colour).
#let link-icon(size, fill: black) = box(width: size, height: size, {
  let t = size * 0.36            // each link's thickness
  let w = size * 0.56            // each link's length
  let s = size * 0.1             // stroke
  let link-shape = rect(width: w, height: t, radius: t / 2, stroke: s + fill)
  place(center + horizon, rotate(-45deg, reflow: false, {
    box(width: w * 1.65, height: t, {
      place(left + horizon, link-shape)
      place(right + horizon, link-shape)
    })
  }))
})

// The icon after the last line of a linked case name: a zero-width box, so
// the name's lines break exactly as in print, linked to `url`; the icon is placed 0.25em
// past the name, centred on the x-height, and is labelled <cb-icon> with
// its right edge and the text area's, so the build can check it stays
// inside the text area.
#let caption-icon(name, url) = box(width: 0pt, context {
  let size = 0.7em
  let gap = 0.25em
  let pos = here().position()
  let left-margin = if calc.odd(pos.page) { margin-inside } else { margin-outside }
  let text-right = left-margin + text-measure
  let edge = pos.x + (gap + size).to-absolute()
  [#metadata((page: pos.page, right: edge.pt(), text-right: text-right.pt(),
              name: plain-text(name))) <cb-icon>]
  // its own link annotation (a zero-width box gives the caption's link no
  // area here), covering the gap and the icon
  place(left + horizon, dy: -0.25em,
        link(url, box(width: gap + size, height: size, place(right + horizon, link-icon(size, fill: text.fill)))))
})

#let case-caption(name, cite, court: none, url: none) = block(above: 20pt, below: 12pt,
                                                   sticky: true, breakable: false, width: 100%, {
  toc-entry("case", none, name)
  // with links on, the icon follows the name, linked to the same URL
  let name = if links-on and url != none { link(url, name) + caption-icon(name, url) } else { name }
  set par(first-line-indent: 0pt, justify: false, leading: 3pt)
  let court = if court-line and court != none { court } else { none }
  if case-heading-style == "centered-bold" {
    set align(center)
    stack(dir: ttb, spacing: 5pt,
      text(size: 12.5pt, weight: "bold", hyphenate: false, name),
      text(size: body-size, hyphenate: false, cite),
      ..if court != none { (text(size: body-size, style: "italic", hyphenate: false, court),) })
  } else {
    stack(dir: ttb, spacing: 3.5pt,
      text(font: sans, size: 12.5pt, hyphenate: false, name),
      line(length: 100%, stroke: rule-weight),
      pad(left: 14pt, top: 1.5pt, text(font: sans, size: 8.5pt, hyphenate: false, cite)),
      ..if court != none { (pad(left: 14pt, text(font: sans, size: 8.5pt, hyphenate: false, court)),) })
  }
})

#let judge(body) = block(above: gap, below: gap, sticky: true, width: 100%,
                         par(justify: false, body))

// ---- statute callout -------------------------------------------------------------------
// A centered "STATUTE:" callout with the whole label below it, then the
// text indented on both sides, ragged right.
// "callout" in the parts; "appendix" in the Selected Patent Statutes, where
// each block opens with its citation in bold, a rule separates the blocks
// and the paragraphs nest by designator.
#let statute-style = state("cb-statute-style", "callout")
#let appendix-statutes = counter("cb-appendix-statutes")

// One statute paragraph at nesting `level` (-1: no designator). Flat in the
// parts; indented 1.4 em a level, designator hanging, in the appendix.
#let st-para(level, body) = context {
  if statute-style.get() == "appendix" {
    let step = 1.4em
    block(above: 5pt, below: 5pt, width: 100%,
      inset: (left: calc.max(level, 0) * step),
      par(hanging-indent: if level >= 0 { step } else { 0pt }, body))
  } else { body }
}

#let statute(label, body, cite: none, title: none) = context {
  if statute-style.get() == "appendix" {
    block(above: 16pt, below: 0pt, sticky: true, breakable: false, width: 100%, {
      if appendix-statutes.get().first() > 0 {
        line(length: 100%, stroke: rule-weight)
        v(10pt)
      }
      set par(first-line-indent: 0pt, justify: false, leading: 3pt)
      set text(hyphenate: false)
      if cite != none { strong(cite) + [ \u{2014} ] + title }
      else if label != none { strong(label) }
    })
    appendix-statutes.step()
    block(above: 8pt, below: 14pt, width: 100%, {
      set par(first-line-indent: 0pt, justify: false, spacing: 5pt)
      body
    })
  } else {
  block(above: 16pt, below: 0pt, sticky: true, breakable: false, width: 100%, {
    set par(first-line-indent: 0pt, justify: false, leading: 3pt)
    set text(hyphenate: false)
    align(center, text(weight: "bold", style: "italic")[STATUTE:])
    if label != none {
      v(4pt)
      pad(left: indent, right: indent, align(center, label))
    }
  })
  block(above: 8pt, below: 14pt, inset: (left: indent, right: indent), width: 100%, {
    set par(first-line-indent: 0pt, justify: false, spacing: 5pt)
    body
  })
  }
}

// ---- block quote and claim ---------------------------------------------------------------
// Indented on both sides, ragged right, body size. The paragraph after a
// block quote arrives wrapped in #noindent (the converter decides).
#let blockquote(body) = block(above: 7pt, below: 7pt, width: 100%,
                              inset: (left: indent, right: indent), {
  set par(first-line-indent: (amount: indent, all: false), justify: false)
  body
})

// A claim, as casebooks conventionally print it: a block indented 1.5 em on both sides, body size,
// ragged right, no quotation marks. Items come from the converter. A
// preamble, `(num: [1.] or none, pre: [...])`, hangs its number so wrapped
// lines align after it; a span can hold several claims, each with its own
// preamble. An element, `(label or none, text)`, is set one step in (under
// its preamble's text when that is numbered), its label ("(A)", "a.",
// "[ii]") hanging so wrapped lines align with the text after the label;
// the labels of one claim share one hang, the widest label's. An element
// with no label starts at that step and its wrapped lines hang a further
// 1.5 em. Plain content items (a fence label, a figure) print as they come.
// A preamble stays with its first element, and a claim span shorter than
// about eight lines never breaks across pages.
#let claim-short = 8 * lead

#let claim(..items) = context {
  let items = items.pos()
  let space = 0.5em.to-absolute()
  // The label, a real space (so the text layer reads "1. A method") and
  // the rest of the hang as fixed space.
  let hang(lab, w) = lab + " " + h(w - measure(lab + " ").width)
  let is-pre(it) = type(it) == dictionary
  let is-el(it) = type(it) == array
  let body = {
    set par(first-line-indent: (amount: 0pt, all: true), justify: false,
            spacing: 3pt)
    set block(spacing: 3pt)
    let num-w = 0pt
    let base = indent
    let lab-w = 0pt
    for (i, it) in items.enumerate() {
      if is-pre(it) {
        num-w = if it.num == none { 0pt } else { measure(it.num).width + space }
        base = if it.num == none { indent } else { num-w }
        // this claim's elements: up to the next preamble
        let labels = ()
        for later in items.slice(i + 1) {
          if is-pre(later) { break }
          if is-el(later) and later.first() != none { labels.push(later.first()) }
        }
        lab-w = calc.max(0pt, ..labels.map(l => measure(l).width)) + space
        let line = if it.num == none { par(it.pre) }
                   else { par(hanging-indent: num-w, hang(it.num, num-w) + it.pre) }
        block(sticky: true, line)
      } else if is-el(it) {
        let (lab, words) = it
        let element = if lab == none {
          pad(left: base, par(hanging-indent: indent, words))
        } else {
          pad(left: base, par(hanging-indent: lab-w, hang(lab, lab-w) + words))
        }
        // Keep a labeled element together when it can fit a usable page.
        let fits = measure(block(width: text-measure - 2 * indent, element)).height <= text-height - lead
        block(breakable: not fits, element)
      } else {
        it
      }
    }
  }
  let inner-width = text-measure - 2 * indent
  let short = measure(block(width: inner-width, body)).height <= claim-short
  block(above: 8pt, below: 8pt, width: 100%, breakable: not short,
        inset: (left: indent, right: indent), body)
}

#let noindent(body) = par(first-line-indent: (amount: 0pt, all: true), body)

// ---- opinion structure ------------------------------------------------------------------------
// Subdivision heads, as casebooks conventionally set them; `kind` comes from the converter
// (convert.subdivision_kind), which reads the head's text:
//   "caps"   an all-capital word head (BACKGROUND, DISCUSSION): bold small
//            capitals (the converter sets them), flush left;
//   "roman"  a roman numeral alone (I, II.): bold, indented one step;
//   "letter" a letter alone (A, B.): roman, indented one step;
//   "head"   a head with words (A. Common Sense, 1. The Objective Indicia,
//            Obviousness): bold, flush left.
// About 0.8 line above, and kept with the paragraph that follows.
#let subdivision(kind, body) = block(above: 0.8 * lead + gap, below: gap + 2pt,
                                     sticky: true, width: 100%, {
  set par(first-line-indent: (amount: 0pt, all: true), justify: false)
  set text(hyphenate: false)
  let indented = kind in ("roman", "letter")
  let words = if kind == "letter" { body } else { strong(body) }
  pad(left: if indented { indent } else { 0pt }, par(words))
})

#let disposition(body) = block(above: 9pt, below: 9pt, width: 100%, {
  set par(first-line-indent: 0pt, justify: false)
  align(center, body)
})

// The omission mark is an editorial option; the converter passes it.
#let ellipsis(mark, sticky: false) = block(above: gap, below: gap, sticky: sticky,
                                          par(justify: false, mark))

// An opinion head that arrives as a plain paragraph (IV. Conclusion, B,
// DISCUSSION): set as the court printed it, but kept with what follows.
#let keep-head(body) = block(above: gap, below: gap, sticky: true, breakable: false,
                             width: 100%, par(justify: false, body))

// ---- numbered note with run-in lead-in ------------------------------------------------------------
// The number in bold, the lead-in in bold italic (a case name in it
// toggles to bold roman), then the note.
#let note(num, lead, body) = par[#strong[#num.] #strong(emph(lead)) #body]

// ---- figure ---------------------------------------------------------------------------------------------
// Centered, never split from its caption and credit (7.5 pt). A float, as
// casebooks conventionally place it: it goes to the top or foot of the page it is called on, or the
// top of the next page if it does not fit, and the text runs on around it
// instead of leaving the rest of the page empty.
//
// Figures that follow one another with no text between them (`figs`) must
// not queue up as separate floats: two large ones would then take a page
// each, and the second would land two pages past its paragraph. So the
// group is packed greedily in source order using the available full-page
// measure. The grouping is independent of the anchor's current position;
// querying here() to decide a split can cause pagination to oscillate.
// The float then goes on the anchor page when space permits, or the next.
#let fig-measure = text-measure
#let fig-body-bottom = trim-height - margin-bottom  // the foot of the text block
#let fig-body-height = text-height
#let fig-clearance = 14pt                   // between a float and the text
#let fig-gap = 14pt                         // between figures in a group
#let fig-min-scale = 0.85

#let fig-block(src, width, caption, credit, alt) = block(breakable: false, width: 100%, {
  set par(first-line-indent: 0pt, justify: false, leading: 2pt)
  align(center, image(src, width: width, alt: alt))
  if caption != none { v(4pt); align(center, text(size: 8.5pt, caption)) }
  if credit != none { v(2pt); align(center, text(size: 7.5pt, credit)) }
})

#let fig-float(body) = place(auto, float: true, clearance: fig-clearance, body)

// The scale at which `items` (each (src, absolute width, caption, credit,
// alt, full height, image height)) fill no more than the text block: 1 if
// they fit as they are.
#let fig-scale(items) = {
  let total = items.map(it => it.at(5)).sum() + fig-gap * (items.len() - 1)
  let img-total = items.map(it => it.at(6)).sum()
  if total <= fig-body-height { 1.0 }
  else { (fig-body-height - (total - img-total)) / img-total }
}

// One float holding `items`, stacked in order, shrunk to the text block if
// need be. Only ever called with items that fit at fig-min-scale, or with
// a single figure, which is set at full size if even 85% overfills.
#let fig-float-of(items) = {
  let scale = fig-scale(items)
  if scale < fig-min-scale { scale = 1.0 }
  fig-float(stack(dir: ttb, spacing: fig-gap,
    ..items.map(((src, w, caption, credit, alt, ..)) =>
      fig-block(src, w * scale, caption, credit, alt))))
}

// Greedy packing: each float takes as many of the remaining figures, in
// order, as fit on one page at 85% or more.
#let fig-group(items) = {
  let rest = items
  while rest.len() > 0 {
    let k = 1
    while k < rest.len() and fig-scale(rest.slice(0, k + 1)) >= fig-min-scale {
      k += 1
    }
    fig-float-of(rest.slice(0, k))
    rest = rest.slice(k)
  }
}

// Each item is (src, width, caption, credit, alt); width is a ratio of the
// measure or none (the image's own size, capped at the measure).
#let figs(..items) = context {
  let items = items.pos().map(((src, width, caption, credit, alt)) => {
    let w = if width == none { measure(image(src), width: fig-measure).width }
            else { width * fig-measure }
    let full = measure(fig-block(src, w, caption, credit, alt), width: fig-measure).height
    (src, w, caption, credit, alt, full, measure(image(src, width: w)).height)
  })
  fig-group(items)
}

#let fig(src, width, caption, credit, alt) = figs((src, width, caption, credit, alt))

// A head that titles a figure ("Figure 3.4 — ..."), the short explanation
// under it and the figure itself, set in flow and kept on one page (unless
// the group is taller than a page), so the title stays with its figure.
#let figure-group(level, title, paras, ..figures) = context {
  let body = {
    subhead(level, title)
    for p in paras { par(p) }
    for (src, width, caption, credit, alt) in figures.pos() {
      let w = if width == none { measure(image(src), width: fig-measure).width }
              else { width * fig-measure }
      v(fig-clearance, weak: true)
      fig-block(src, w, caption, credit, alt)
    }
  }
  let fits = measure(block(width: text-measure, body)).height <= text-height
  block(width: 100%, breakable: not fits, above: 16pt, below: fig-clearance, body)
}


// ---- volume: front matter, body and back matter ---------------------------
// A volume (casebook/volume.py) is laid out as
//   #front-start()
//   #half-title  (i)   blank (ii)   #title-page (iii)   #copyright-page (iv)
//   #colophon-page (v, optional; then a blank verso)
//   #hook("contents")   #half-title (second, a recto)   blank
//   #body-start()       parts, each from its #part-opener, arabic from 1
//   #back-opener("Sources and Reuse")   #hook("statutes")
//   #table-of-cases(...) or #hook("table-of-cases")
//   #index-section(...) or #hook("index")   #page-map-export()
// Front-matter pages carry no running head, folio or draft line (the
// `matter` state). Each recto display page is labelled <cb-opener> (kind
// "half-title" or "title"), so preflight accepts the blank verso before it.

#let display(body) = block(width: 100%, height: 1fr, above: 0pt, below: 0pt, {
  set par(first-line-indent: (amount: 0pt, all: true), justify: false)
  set text(hyphenate: false)
  body
})

// A rule, then the title in small caps at the right.
#let half-title(title) = {
  to-recto()
  [#metadata((kind: "half-title", label: none)) <cb-opener>]
  display({
    v(150pt)
    line(length: 100%, stroke: rule-weight)
    v(8pt)
    align(right, text(font: sc-sans, weight: 430, size: 24pt, smallcaps(title)))
  })
}

#let title-page(title: none, volume-label: none, edition: none, author: none,
                author-title: none, institution: none) = {
  to-recto()
  [#metadata((kind: "title", label: none)) <cb-opener>]
  display({
    v(96pt)
    align(center, text(font: sc-sans, weight: 430, size: 36pt, smallcaps(title)))
    v(16pt)
    align(center, text(font: sc-sans, weight: 430, size: 15pt, tracking: 0.04em,
                       upper(volume-label)))
    v(26pt)
    align(center, text(style: "italic", size: 12pt, edition))
    v(1fr)
    align(center, text(font: sc-sans, weight: 430, size: 17pt, author))
    v(5pt)
    align(center, text(style: "italic", size: 11pt, author-title))
    v(1fr)
    align(center, text(font: sc-sans, weight: 430, size: 11pt, tracking: 0.03em,
                       upper(institution)))
    v(12pt)
  })
}

// The copyright page, the verso after the title page: small type set from
// the foot of the page.
#let copyright-page(body) = {
  pagebreak(weak: true)
  display({
    set text(size: 8.5pt)
    set par(leading: 10.5pt - 8.5pt, spacing: 6pt)
    v(1fr)
    body
  })
}

// The Casebook Builder lockup under the colophon text, matching the back
// cover's badge: 0.5 in below the text, centred on the text block as a
// unit, the mono icon (0.8 in) then, 12 pt to its right and vertically
// centred, two left-aligned lines in Source Sans 3 13 pt: "Created by the
// Penn Carey Law AI Project" and "Casebook Builder" (semibold) with " · "
// and the URL as printed (`shown`). A link to `url` when given (the
// digital edition).
#let colophon-mark(url: none, shown: none) = {
  v(0.5in)
  let words = {
    set text(font: sc-sans, size: 13pt)
    set par(leading: 2.6pt, justify: false, first-line-indent: 0pt)
    [Created by the Penn Carey Law AI Project \
     #text(weight: "semibold")[Casebook Builder]#if shown != none [~·~#shown]]
  }
  let lockup = grid(columns: 2, column-gutter: 12pt, align: horizon,
                    image("casebook-builder-icon-mono.svg", height: 0.8in), words)
  align(center, if url != none { link(url, lockup) } else { lockup })
}

// The colophon: how the book was made, on the recto after the copyright page.
// `mark`, when given, is (url: .., shown: ..) for the lockup below the text.
#let colophon-page(head, body, mark: none) = {
  to-recto()
  [#metadata((kind: "title", label: none)) <cb-opener>]
  display({
    set text(size: 9pt)
    set par(leading: 11.5pt - 9pt, spacing: 7pt, justify: true)
    v(72pt)
    if head != [] {
      align(center, text(font: sc-sans, weight: 430, size: 13pt, tracking: 0.04em, smallcaps(head)))
      v(14pt)
    }
    body
    if mark != none { colophon-mark(url: mark.url, shown: mark.shown) }
  })
}

// The engine credit, last on the copyright page and so at its foot: one
// point smaller than the page's body, with the icon (0.22 in) inline before
// the text when `icon` is true, then " · " and the URL as printed (`shown`),
// the whole line a link when `url` is given. If the line is too long, the
// URL wraps as a unit to a short second line rather than breaking.
#let builder-credit(body, icon: true, url: none, shown: none) = block(above: 12pt, {
  set text(size: 7.5pt)
  set par(justify: false)
  let words = if shown != none { [#body#box[~·~#shown]] } else { body }
  let line = if icon {
    box(baseline: 30%, image("casebook-builder-icon-mono.svg", height: 0.22in))
    h(4pt)
    words
  } else { words }
  if url != none { link(url, line) } else { line }
})

#let copyright-head(body) = block(above: 10pt, below: 4pt, sticky: true,
                                  text(weight: "bold", body))

// ---- Summary of Contents and Contents --------------------------------------------
// Both are built from the <cb-toc> entries the openers, section heads, case
// captions and notes heads leave, with the folio each one lands on, so they
// are regenerated on every build. Front-matter pages: no head or folio.
#let front-opener(title, label) = {
  to-recto()
  [#metadata((kind: "title", label: none)) <cb-opener>]
  [#metadata(label) <cb-hook>]
  block(width: 100%, above: 0pt, below: 0pt, line(length: 100%, stroke: rule-weight))
  v(10pt)
  block(width: 100%, above: 0pt, below: 0pt, {
    set par(first-line-indent: 0pt, justify: false, leading: 6pt)
    align(center, text(font: sc-sans, weight: 430, size: 26pt, tracking: 0.02em,
                       hyphenate: false, upper(title)))
  })
  v(40pt)
}

#let toc-folio(loc) = {
  let n = counter(page).at(loc).first()
  let style = loc.page-numbering()
  if style == none { str(n) } else { numbering(style, n) }
}

// One line: `indent`, then the title (wrapping under itself), the folio at
// the right margin on the title's last line.
// `dest` (a location): with links on, the title and folio link to it.
#let toc-line(indent, num, title, folio, above: 0pt, weight: "regular", num-width: 2.6em,
              dest: none) = block(
    above: above, below: 3pt, breakable: false, width: 100%, {
  set par(first-line-indent: 0pt, justify: false, hanging-indent: 0pt)
  set text(weight: weight, hyphenate: false)
  let title = maybe-link(dest, title)
  let folio = maybe-link(dest, folio)
  grid(columns: (indent, 1fr, auto), column-gutter: (0pt, 10pt),
    [], if num == none { title } else { grid(columns: (num-width, 1fr), num, title) },
    align(bottom + right, folio))
})

#let toc-entries() = query(<cb-toc>).filter(m => m.location().page() > here().page())

#let summary-of-contents() = {
  front-opener("Summary of Contents", "summary-of-contents")
  set text(size: 10pt)
  context {
    toc-mode.update(true)
    for m in toc-entries() {
      let e = m.value
      if e.kind == "part" {
        toc-line(0pt, [Part #e.num], e.title, toc-folio(m.location()), above: 5pt, num-width: 4em,
                 dest: m.location())
      } else if e.kind == "back" {
        toc-line(0pt, none, e.title, toc-folio(m.location()), above: 5pt, dest: m.location())
      }
    }
    toc-mode.update(false)
  }
}

#let contents-section() = {
  front-opener("Contents", "contents")
  set text(size: 9.5pt)
  context {
    toc-mode.update(true)
    let first-back = true
    for m in toc-entries() {
      let e = m.value
      let f = toc-folio(m.location())
      let d = m.location()
      if e.kind == "part" {
        toc-line(0pt, [Part #e.num], e.title, f, above: 14pt, weight: "bold", num-width: 4em,
                 dest: d)
      } else if e.kind == "section" {
        toc-line(0pt, e.num, e.title, f, above: 3pt, dest: d)
      } else if e.kind == "case" {
        toc-line(4em, none, emph(e.title), f, dest: d)
      } else if e.kind == "notes" {
        toc-line(4em, none, e.title, f, dest: d)
      } else if e.kind == "back" {
        toc-line(0pt, none, e.title, f, above: if first-back { 14pt } else { 3pt }, weight: "bold",
                 dest: d)
        first-back = false
      }
    }
    toc-mode.update(false)
  }
}

// Phase 3 fills these (contents, statutes, table of cases, index); for now
// each is an invisible label recording where its pages will go.
#let hook(name) = [#metadata(name) <cb-hook>]

// The volume's front matter starts: no running heads, roman folios.
#let front-start() = {
  matter.update("front")
  folio-style.update("i")
}

// The body starts on a right-hand page numbered 1, in arabic.
#let body-start() = {
  to-recto()
  counter(page).update(1)
  folio-style.update("1")
  matter.update("body")
  [#metadata("body") <cb-body>]
}

// A back-matter section opener (Sources and Reuse, Table of Cases, Index):
// a right-hand page, a full rule, the title in capitals. Its title runs as
// the left- and right-hand head. `label` names the section in the page map.
#let back-opener(title, label: none) = {
  to-recto()
  part-title-state.update(title)
  [#metadata((kind: "back", label: label)) <cb-opener>]
  toc-entry("back", none, title)
  block(width: 100%, above: 0pt, below: 0pt, line(length: 100%, stroke: rule-weight))
  v(10pt)
  block(width: 100%, above: 0pt, below: 0pt, {
    set par(first-line-indent: 0pt, justify: false, leading: 6pt)
    align(center, text(font: sc-sans, weight: 430, size: 26pt, tracking: 0.02em,
                       hyphenate: false, upper(title)))
  })
  v(54pt)
}

// Every label the page map needs, with its physical page, gathered into
// one queryable value: `typst eval 'query(<cb-page-map>).first().value'`.
// With links on, also `toc`: each Contents entry (kind, number, title as
// plain text) with its page and height, for the PDF outline.
#let page-map-export() = context {
  let at(m) = m.location().page()
  [#metadata((
    icons: if links-on { query(<cb-icon>).map(m => m.value) } else { () },
    toc: if links-on { query(<cb-toc>).map(m => (kind: m.value.kind,
           num: if m.value.num == none { none } else { plain-text(m.value.num) },
           title: plain-text(m.value.title), page: at(m),
           y: m.location().position().y.pt())) } else { () },
    comps: query(<cb-comp>).map(m => (id: m.value, page: at(m),
                                      folio: counter(page).at(m.location()).first(),
                                      y: m.location().position().y.pt())),
    top: margin-top.pt(),
    openers: query(<cb-opener>).map(m => (kind: m.value.kind, label: m.value.label,
                                          page: at(m),
                                          folio: counter(page).at(m.location()).first())),
    blanks: blank-pages(),
    body: query(<cb-body>).map(at),
    hooks: query(<cb-hook>).map(m => (name: m.value, page: at(m))),
    locs: query(<cb-loc>).map(m => (id: m.value, page: at(m),
                                    folio: counter(page).at(m.location()).first())),
  )) <cb-page-map>]
}

// ---- table of cases and index (casebook/apparatus.py) -----------------------
// Both are set in two columns at 8.5/10.5 with a bold letter at each new
// initial. Entries carry location ids, never pages: the pages come from the
// <cb-loc> markers in the same compile, deduplicated, sorted and with runs
// compressed (45–47). An id with no marker is skipped (the build reports
// it). Entries arrive sorted.

// id -> folio of every location marker (the first, should an id repeat).
#let cb-loc-folios() = {
  let out = (:)
  for m in query(<cb-loc>) {
    if m.value not in out { out.insert(m.value, counter(page).at(m.location()).first()) }
  }
  out
}

// id -> location of every location marker (the first), with links on;
// empty otherwise.
#let cb-loc-places() = {
  let out = (:)
  if not links-on { return out }
  for m in query(<cb-loc>) {
    if m.value not in out { out.insert(m.value, m.location()) }
  }
  out
}

// Pages for `ids`, with the pages of `bold` ids in bold (a principal
// case's opening page; where an index term is defined). A bold page
// always starts its own run, so it is never hidden inside one.
//
// With links on, each printed page number links to its page (`places`,
// from cb-loc-places), and `tail` (what follows the last number, e.g.
// ". " before "See") is set inside the last link. A link reaches from its
// number to the next number, punctuation and space included: a link that
// ended between a number and the comma after it would change how the line
// breaks (the comma no longer hangs), and the digital edition must break
// every line where the print edition does. Links off, the print text,
// built exactly as before.
#let cb-pages(ids, folios, bold: (), places: (:), tail: none) = {
  let pages = ids.filter(i => i in folios).map(i => folios.at(i)).dedup().sorted()
  let ital = bold.filter(i => i in folios).map(i => folios.at(i))
  let runs = ()
  for p in pages {
    if runs.len() > 0 and runs.last().at(1) + 1 == p and p not in ital {
      let (a, _) = runs.pop()
      runs.push((a, p))
    } else { runs.push((p, p)) }
  }
  if runs.len() == 0 { return none }
  if not links-on {
    return runs.map(((a, b)) => {
      let first = if a in ital { strong(str(a)) } else { str(a) }
      if a == b { first } else { first + "\u{2013}" + str(b) }
    }).join(", ")
  }
  let dest = (:)
  for i in ids {
    if i in places and i in folios and str(folios.at(i)) not in dest {
      dest.insert(str(folios.at(i)), places.at(i))
    }
  }
  let num(p, body) = maybe-link(dest.at(str(p), default: none), body)
  let items = ()
  for (k, (a, b)) in runs.enumerate() {
    let after = if k == runs.len() - 1 { if tail == none { [] } else { tail } } else { [, ] }
    let first = if a in ital { strong(str(a)) } else { str(a) }
    if a == b { items.push(num(a, first + after)) } else {
      items.push(num(a, first + "\u{2013}"))
      items.push(num(b, str(b) + after))
    }
  }
  items.join()
}

#let apparatus-letter(letter) = block(above: 9pt, below: 5pt, sticky: true, breakable: false,
  text(font: sans, weight: "bold", size: 9.5pt, letter))

#let apparatus-body(body) = {
  set text(size: 8.5pt, hyphenate: false)
  set par(leading: 10.5pt - 8.5pt, spacing: 10.5pt - 8.5pt, justify: false,
          first-line-indent: (amount: 0pt, all: true))
  columns(2, gutter: 16pt, body)
}

#let table-of-cases(title, note, entries) = {
  back-opener(title, label: "table-of-cases")
  [#metadata("table-of-cases") <cb-hook>]
  block(above: 0pt, below: 14pt, width: 100%,
        align(center, text(style: "italic", size: 9pt, note)))
  apparatus-body(context {
    let folios = cb-loc-folios()
    let places = cb-loc-places()
    let letter = none
    for e in entries {
      if e.letter != letter {
        letter = e.letter
        apparatus-letter(letter)
      }
      let name = if e.principal { strong(e.name) } else { e.name }
      if e.paren != none { name = name + [ ] + e.paren }
      let pages = cb-pages(e.ids, folios, bold: e.heads, places: places)
      par(hanging-indent: 1em, if pages == none { name } else { name + [, ] + pages })
    }
  })
}

// An index heading: its pages, then "See X" (See in italics, casebook style),
// then its subentries indented one step, "See also X; Y" last. A heading
// with subentries stays with its first one.
#let index-section(title, note, entries) = {
  back-opener(title, label: "index")
  [#metadata("index") <cb-hook>]
  block(above: 0pt, below: 14pt, width: 100%,
        align(center, text(style: "italic", size: 9pt, note)))
  apparatus-body(context {
    let folios = cb-loc-folios()
    let places = cb-loc-places()
    let letter = none
    for e in entries {
      if e.letter != letter {
        letter = e.letter
        apparatus-letter(letter)
      }
      // Chicago 16.20: without subentries "See also" follows the pages;
      // with them it closes the entry as its last subentry line.
      let trailing = e.subs.len() > 0 and e.see-also.len() > 0
      // with links on, the ". " after the pages goes inside the last link
      let follows = e.see.len() > 0 or (e.see-also.len() > 0 and not trailing)
      let pages = cb-pages(e.ids, folios, bold: e.defined, places: places,
                           tail: if links-on and follows { [. ] } else { none })
      let dot = if links-on and follows and pages != none { [] } else { [. ] }
      let line = e.heading
      if pages != none { line = line + [, ] + pages }
      if e.see.len() > 0 {
        line = line + dot + emph[See] + [ ] + e.see.join([; ])
        dot = [. ]
      }
      if e.see-also.len() > 0 and not trailing {
        line = line + dot + emph[See also] + [ ] + e.see-also.join([; ])
      }
      block(above: 0pt, below: 0pt, sticky: e.subs.len() > 0,
            par(hanging-indent: 2em, line))
      for s in e.subs {
        let sp = cb-pages(s.ids, folios, bold: s.defined, places: places)
        pad(left: 1em, par(hanging-indent: 2em,
                           if sp == none { s.text } else { s.text + [, ] + sp }))
      }
      if trailing {
        pad(left: 1em, par(hanging-indent: 2em,
                           emph[See also] + [ ] + e.see-also.join([; ])))
      }
    }
  })
}
