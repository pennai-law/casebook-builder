// a commercial casebook-style casebook template: 7 x 10 in KDP paperback, no bleed.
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

// ---- running-head state ----------------------------------------------------
#let part-title-state = state("cb-part-title", none)

#let head-text(body) = text(font: sans, weight: "bold", stretch: 85%,
                            size: 9pt, hyphenate: false, body)
#let folio-text(n) = text(font: serif, weight: "bold", size: 11.5pt, str(n))

// The first family in the current font list, lower-cased (needs context).
#let first-face() = {
  let f = text.font
  let f = if type(f) == array { f.first() } else { f }
  lower(if type(f) == dictionary { f.name } else { f })
}

#let opener-pages() = query(<cb-opener>).map(o => o.location().page())

#let running-head() = context {
  let pg = here().page()
  if pg in opener-pages() { return }
  let n = counter(page).get().first()
  if calc.even(n) {
    // left-hand page: folio, then "Part N. Title" at the right
    grid(columns: (auto, 1fr), align: (left, right),
         folio-text(n), head-text(part-title-state.get()))
  } else {
    // right-hand page: the section in force, then the folio. A section
    // that starts on this page wins over the one carried in from before.
    let on-page = query(<cb-sec>).filter(m => m.location().page() == pg)
    let before = query(selector(<cb-sec>).before(here()))
    let cur = if on-page.len() > 0 { on-page.first().value }
              else if before.len() > 0 { before.last().value }
              else { none }
    grid(columns: (1fr, auto), align: (left, right), head-text(cur), folio-text(n))
  }
}

#let running-foot(draft) = context {
  let pg = here().page()
  let folio = if pg in opener-pages() {
    align(right, folio-text(counter(page).get().first()))
  }
  let line = if draft != none {
    align(center, text(font: sans, size: 7pt, draft))
  }
  stack(dir: ttb, spacing: 6pt, folio, line)
}

// ---- the book ----------------------------------------------------------------
#let book(part-title: none, draft: none, body) = {
  set document(title: none)
  set page(
    width: 504pt, height: 720pt,
    margin: (inside: 76pt, outside: 70pt, top: 66pt, bottom: 66pt),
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
  set footnote.entry(separator: line(length: 1in, stroke: 0.4pt),
                     clearance: 8pt, gap: 2pt, indent: 0pt)
  show footnote.entry: it => {
    let loc = it.note.location()
    let num = numbering(it.note.numbering, ..counter(footnote).at(loc))
    set text(size: 8.5pt)
    set par(leading: 10.5pt - 8.5pt, spacing: 10.5pt - 8.5pt,
            first-line-indent: (amount: indent, all: true))
    par[#num #it.note.body]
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

  set table(stroke: 0.4pt, inset: 4pt)
  show table: set text(size: 9pt)
  show table: set par(justify: false, first-line-indent: (amount: 0pt, all: true))
  show table.cell.where(y: 0): set text(weight: "bold")
  show table: it => block(above: 8pt, below: 8pt, it)

  part-title-state.update(part-title)
  body
}

// ---- part opener -------------------------------------------------------------
// Opens on a right-hand page: a rule from the left margin into "PART 4",
// the title in large small caps below. No running head; folio at the foot.
#let part-opener(number, title) = {
  pagebreak(weak: true, to: "odd")
  part-title-state.update([Part #number. #title])
  [#metadata(number) <cb-opener>]
  block(width: 100%, above: 0pt, below: 0pt, {
    set par(first-line-indent: 0pt, justify: false)
    grid(columns: (1fr, auto), column-gutter: 5pt, align: bottom,
      pad(bottom: 4pt, line(length: 100%, stroke: 0.6pt)),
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

#let notes-head() = block(above: 20pt, below: 9pt, sticky: true, {
  set par(first-line-indent: 0pt, justify: false)
  text(font: sans, weight: "bold", size: 11pt, tracking: 0.02em)[NOTES]
})

// ---- case caption --------------------------------------------------------------------
// Title in Cabin 12.5 pt over a full-width rule, citation below in Cabin
// 8.5 pt. Sticky, as is the judge line, so a caption always keeps company
// with the opinion's first lines.
#let case-caption(name, cite) = block(above: 20pt, below: 12pt, sticky: true,
                                      breakable: false, width: 100%, {
  set par(first-line-indent: 0pt, justify: false, leading: 3pt)
  stack(dir: ttb, spacing: 3.5pt,
    text(font: sans, size: 12.5pt, hyphenate: false, name),
    line(length: 100%, stroke: 0.6pt),
    pad(left: 14pt, top: 1.5pt, text(font: sans, size: 8.5pt, hyphenate: false, cite)))
})

#let judge(body) = block(above: gap, below: gap, sticky: true, width: 100%,
                         par(justify: false, body))

// ---- statute callout -------------------------------------------------------------------
// A centered "STATUTE:" callout with the whole label below it, then the
// text indented on both sides, ragged right.
#let statute(label, body) = {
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

// ---- block quote and claim ---------------------------------------------------------------
// Indented on both sides, ragged right, body size. The paragraph after a
// block quote arrives wrapped in #noindent (the converter decides).
#let blockquote(body) = block(above: 7pt, below: 7pt, width: 100%,
                              inset: (left: indent, right: indent), {
  set par(first-line-indent: (amount: indent, all: false), justify: false)
  body
})

// A claim, as in a commercial casebook: a block indented 1.5 em on both sides, body size,
// ragged right, no quotation marks. Items come from the converter: the
// first (label, text) pair is the preamble, whose number ("1.") hangs so
// wrapped lines align after it; each later pair is an element, set one
// step in (under the preamble's text when it is numbered), its label
// ("(A)", "a.", "[ii]") hanging so wrapped lines align with the text after
// the label. All labels in a claim share one hang, the widest label's. An
// element with no label starts at that step and its wrapped lines hang a
// further 1.5 em. Plain content items (a fence label, a figure) print as
// they come.
#let claim(..items) = block(above: 8pt, below: 8pt, width: 100%,
                            inset: (left: indent, right: indent), context {
  set par(first-line-indent: (amount: 0pt, all: true), justify: false,
          spacing: 3pt)
  set block(spacing: 3pt)
  let space = 0.5em.to-absolute()
  let items = items.pos()
  let pairs = items.filter(it => type(it) == array)
  let num = if pairs.len() > 0 { pairs.first().first() } else { none }
  let num-w = if num == none { 0pt } else { measure(num).width + space }
  let base = if num == none { indent } else { num-w }
  let labels = pairs.slice(calc.min(1, pairs.len())).map(p => p.first())
                    .filter(l => l != none)
  let lab-w = calc.max(0pt, ..labels.map(l => measure(l).width)) + space
  // The label, a real space (so the text layer reads "1. A method") and
  // the rest of the hang as fixed space.
  let hang(lab, w) = lab + " " + h(w - measure(lab + " ").width)
  let first = true
  for it in items {
    if type(it) != array { it; continue }
    let (lab, body) = it
    if first {
      first = false
      if lab == none { par(body) }
      else { par(hanging-indent: num-w, hang(lab, num-w) + body) }
    } else if lab == none {
      pad(left: base, par(hanging-indent: indent, body))
    } else {
      pad(left: base, par(hanging-indent: lab-w, hang(lab, lab-w) + body))
    }
  }
})

#let noindent(body) = par(first-line-indent: (amount: 0pt, all: true), body)

// ---- opinion structure ------------------------------------------------------------------------
#let subdivision(body) = block(above: 9pt, below: 5pt, sticky: true, width: 100%,
                               par(justify: false, body))

#let disposition(body) = block(above: 9pt, below: 9pt, width: 100%, {
  set par(first-line-indent: 0pt, justify: false)
  align(center, body)
})

#let ellipsis() = block(above: gap, below: gap, par(justify: false)[. . .])

// ---- numbered note with run-in lead-in ------------------------------------------------------------
// The number in bold, the lead-in in bold italic (a case name in it
// toggles to bold roman), then the note.
#let note(num, lead, body) = par[#strong[#num.] #strong(emph(lead)) #body]

// ---- figure ---------------------------------------------------------------------------------------------
// Centered, never split from its caption and credit (7.5 pt). A float, as
// in a commercial casebook: it goes to the top or foot of the page it is called on, or the
// top of the next page if it does not fit, and the text runs on around it
// instead of leaving the rest of the page empty.
//
// Figures that follow one another with no text between them (`figs`) must
// not queue up as separate floats: two large ones would then take a page
// each, and the second would land two pages past its paragraph. So the
// leading figures that fit in what is left of the anchor's page go there
// as one float, at full size; the rest share one float at the top of the
// next page, stacked in order. A group taller than the text block is
// shrunk to fit it, every image by the same factor and never below 85% of
// its width; captions and credits keep their size. A group that would not
// fit even at 85% is set as separate floats at full size.
#let fig-measure = 504pt - 76pt - 70pt      // the text measure
#let fig-body-bottom = 720pt - 66pt         // the foot of the text block
#let fig-body-height = 720pt - 66pt - 66pt  // the text block height
#let fig-clearance = 14pt                   // between a float and the text
#let fig-gap = 14pt                         // between figures in a group
#let fig-min-scale = 0.85

// The height the footnotes on the current page take at its foot (needs
// context): entries at 8.5/10.5 plus the separator's clearance.
#let footnotes-height() = {
  let pg = here().page()
  let notes = query(footnote).filter(n => n.location().page() == pg)
  if notes.len() == 0 { return 0pt }
  8pt + notes.map(n => measure(block(width: fig-measure, {
    set text(size: 8.5pt)
    set par(leading: 10.5pt - 8.5pt)
    n.body
  })).height + 2pt).sum()
}

#let fig-block(src, width, caption, credit, alt) = block(breakable: false, width: 100%, {
  set par(first-line-indent: 0pt, justify: false, leading: 2pt)
  align(center, image(src, width: width, alt: alt))
  if caption != none { v(4pt); align(center, text(size: 8.5pt, caption)) }
  if credit != none { v(2pt); align(center, text(size: 7.5pt, credit)) }
})

#let fig-float(body) = place(auto, float: true, clearance: fig-clearance, body)

// One float holding `items` (each (src, absolute width, caption, credit,
// alt, full height, image height)), shrunk to the text block if need be.
#let fig-group(items) = {
  let total = items.map(it => it.at(5)).sum() + fig-gap * (items.len() - 1)
  let img-total = items.map(it => it.at(6)).sum()
  let scale = if total <= fig-body-height { 1.0 }
              else { (fig-body-height - (total - img-total)) / img-total }
  if scale < fig-min-scale {
    for (src, w, caption, credit, alt, ..) in items {
      fig-float(fig-block(src, w, caption, credit, alt))
    }
  } else {
    fig-float(stack(dir: ttb, spacing: fig-gap,
      ..items.map(((src, w, caption, credit, alt, ..)) =>
        fig-block(src, w * scale, caption, credit, alt))))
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
  // How many leading figures fit, unshrunk, below the call on this page.
  let room = (fig-body-bottom - here().position().y - fig-clearance
              - footnotes-height())
  let k = 0
  let used = 0pt
  for it in items {
    let need = used + it.at(5) + if k > 0 { fig-gap } else { 0pt }
    if need > room { break }
    used = need
    k += 1
  }
  if k == items.len() or k == 0 {
    fig-group(items)
  } else {
    fig-group(items.slice(0, k))
    fig-group(items.slice(k))
  }
}

#let fig(src, width, caption, credit, alt) = figs((src, width, caption, credit, alt))
