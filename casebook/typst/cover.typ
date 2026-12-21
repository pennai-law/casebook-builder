// KDP paperback cover wrap: back | spine | front on one page, with bleed.
// casebook/cover.py writes data.json beside this file and compiles it; all
// lengths in data.json are points measured from the sheet's top-left.
//
// The layout follows the approved Patent Law & Policy covers: a thin accent
// stripe across the top, spaced capitals for the series and edition, a
// large serif title, an accent rule, the volume line, the front-art frame,
// the author and institution; on the back the title again, the description,
// the author note, the series list, the Casebook Builder lockup at lower
// left and the barcode reserve, kept clear, at lower right.

#let d = json("data.json")
#let pt-of(v) = v * 1pt
#let g = d.geometry
#let bleed = pt-of(g.bleed)
#let trim-w = pt-of(g.trim_width)
#let trim-h = pt-of(g.trim_height)
#let spine = pt-of(g.spine)
#let sheet-w = pt-of(g.sheet_width)
#let sheet-h = pt-of(g.sheet_height)
#let back-x = bleed
#let spine-x = bleed + trim-w
#let front-x = spine-x + spine

#let serif = "Baskervville"
#let sans = "Source Sans 3"
#let ground = rgb(d.colors.background)
#let ink = rgb(d.colors.text)
#let accent = rgb(d.colors.accent)
// Title sizes scale with the trim from the 7 x 10 design.
#let k = d.scale

#set document(title: none, author: ())
#set page(width: sheet-w, height: sheet-h, margin: 0pt, fill: ground)
#set text(font: sans, size: 12pt, fill: ink, hyphenate: false)
#set par(justify: false)

#let at(x, y, body) = place(top + left, dx: x, dy: y, body)
#let caps(body, size: 10pt, weight: "semibold", tracking: 1pt) = text(
  font: sans, size: size, weight: weight, fill: accent, tracking: tracking, upper(body))
#let rule(width, thickness) = line(length: width, stroke: thickness + accent)
#let markup(s) = eval(s, mode: "markup")

// Panel margins, from the trim.
#let mx = pt-of(d.margins.side)
#let mt = pt-of(d.margins.top)
#let mb = pt-of(d.margins.bottom)
#let col = trim-w - 2 * mx

// Accent stripe across the whole sheet, bleed included.
#at(0pt, 0pt, rect(width: sheet-w, height: bleed + 0.15in, fill: accent, stroke: none))

#let head-lines = {
  if d.series.label != none { block(caps(d.series.label, size: 10.4pt, tracking: .95pt)) }
  if d.series.label != none and d.edition != none { v(.18in) }
  if d.edition != none { block(caps(d.edition, size: 10pt, weight: "medium", tracking: 1.2pt)) }
}

#let volume-line = {
  let parts = (d.volume, d.subtitle).filter(p => p != none)
  parts.join(" — ")
}

// ---------------------------------------------------------------- front
#at(front-x + mx, bleed + mt, block(width: col, height: trim-h - mt - pt-of(d.margins.front_bottom), {
  set par(leading: .45em, spacing: 0pt)
  head-lines
  v(.38in)
  block(text(font: serif, size: 56pt * k, weight: "medium",
             d.title_lines.join(linebreak())))
  v(.40in)
  rule(col, 1.6pt)
  v(.22in)
  if d.volume != none { caps(d.volume, size: 11pt, tracking: 1.6pt); v(.12in) }
  if d.subtitle != none { block(text(font: serif, size: 30pt * k, d.subtitle)) }
  v(.35in)
  if d.front_art != none {
    block(width: col, height: 1fr, {
      set align(center + horizon)
      let cap = d.front_art.caption
      if cap != none {
        stack(dir: ttb, spacing: .14in,
          block(width: col, height: 100% - .3in, align(center + horizon,
            image(d.front_art.file, width: 100%, height: 100%, fit: "contain"))),
          text(size: 7.5pt, fill: ink.mix((accent, 50%)), tracking: .14pt, upper(cap)))
      } else {
        image(d.front_art.file, width: 100%, height: 100%, fit: "contain")
      }
    })
    v(.35in)
  } else {
    v(1fr)
  }
  if d.author != none { block(text(font: serif, size: 28pt * k, weight: "medium", d.author)) }
  if d.institution != none {
    v(.25in)
    text(size: 10.5pt, weight: "medium", tracking: .2pt, d.institution)
  }
}))

// ----------------------------------------------------------------- back
#let reserve = d.barcode.map(pt-of)   // (x0, y0, x1, y1)
#let upper-h = reserve.at(1) - .6in - (bleed + mt)
#let back-top = {
  set par(leading: .45em, spacing: 0pt)
  head-lines
  v(.45in)
  block(text(font: serif, size: 32pt * k, weight: "medium", d.title))
  if volume-line != "" {
    v(.22in)
    block(text(size: 16pt * k, weight: "semibold", fill: accent, volume-line))
  }
  v(.30in)
  block(rule(col, 1.4pt))
  if d.back_paragraphs.len() > 0 {
    v(.34in)
    block(width: col - .15in, {
      set text(font: serif, size: calc.max(15pt * k, 10pt))
      set par(leading: .57em, spacing: 1.12em)
      for p in d.back_paragraphs { par(markup(p)) }
    })
  }
}
// The author note sits at the foot of the space above the series list.
#let back-bio = if d.author_bio != none {
  set par(leading: .45em, spacing: 0pt)
  block(rule(.65in, 1.2pt))
  v(.22in)
  block(width: calc.min(col - .15in, 5in * k), {
    set text(size: calc.max(12.5pt * k, 9pt))
    set par(leading: .45em, spacing: .8em)
    markup(d.author_bio)
  })
}
#let bio-gap = .45in
#context {
  let h = measure(block(width: col, back-top)).height + bio-gap + measure(block(width: col, back-bio)).height
  assert(h <= upper-h, message: "cover: the back-cover text is too long for the space above "
    + "the barcode reserve (" + repr(h) + " needed, " + repr(upper-h)
    + " available); shorten cover.back_text or cover.author_bio")
}
#at(back-x + mx, bleed + mt, block(width: col, height: upper-h, {
  back-top
  v(1fr, weak: false)
  back-bio
}))

// Lower left: the series list above, the lockup on the safe-area line.
#let lower-w = reserve.at(0) - .3in - (back-x + mx)
#let lower-top = reserve.at(1)
#let lower-h = (bleed + trim-h - mb) - lower-top
#at(back-x + mx, lower-top, block(width: lower-w, height: lower-h, {
  set par(leading: .45em, spacing: 0pt)
  if d.series.other_volumes.len() > 0 {
    caps([Also in this series], size: 9.5pt, tracking: 1.3pt)
    v(.14in)
    for (i, vol) in d.series.other_volumes.enumerate() {
      if i > 0 { v(.08in) }
      block(text(font: serif, size: calc.max(15pt * k, 11pt), weight: "medium", vol))
    }
  }
  v(1fr)
  if d.mark != none {
    let lines = {
      set par(leading: 0pt, spacing: 0pt)
      set text(size: 8pt, top-edge: "cap-height", bottom-edge: "baseline")
      // credit.show_url: false leaves the URL off, as on the copyright page
      let second = if d.mark.name != none and d.mark.url != none [#text(weight: "semibold", d.mark.name) · #d.mark.url]
        else if d.mark.name != none [#text(weight: "semibold", d.mark.name)]
        else if d.mark.url != none [#d.mark.url]
        else { none }
      stack(dir: ttb, spacing: 4.4pt,
        text(d.mark.line),
        ..(if second != none { (second,) } else { () }))
    }
    if d.mark.icon != none {
      grid(columns: (auto, auto), column-gutter: .10in, align: horizon,
        image(d.mark.icon, height: .32in), lines)
    } else { lines }
  }
}))

// ---------------------------------------------------------------- spine
#let sp = d.spine
#if sp.icon_size > 0 {
  let size = pt-of(sp.icon_size)
  let bottom = bleed + trim-h - pt-of(sp.icon_bottom)
  context {
    let icon = rotate(90deg, reflow: true, image(d.mark.icon, height: size))
    let m = measure(icon)
    at(spine-x + (spine - m.width) / 2, bottom - m.height, icon)
  }
}
#if sp.show {
  let top = bleed + pt-of(sp.top)
  let len = trim-h - pt-of(sp.top) - pt-of(sp.bottom)
  let body(f) = {
    set text(top-edge: "ascender", bottom-edge: "descender")
    let sz(base) = calc.max(base * f, 7pt)
    let items = ()
    if d.volume != none {
      items.push(text(size: sz(11.8pt), weight: "semibold", fill: accent, tracking: .8pt, upper(d.volume)))
    }
    items.push(text(font: serif, size: sz(18pt), weight: "medium", d.title))
    if d.subtitle != none { items.push(text(size: sz(12.8pt), weight: "medium", d.subtitle)) }
    if d.author != none { items.push(text(size: sz(12.8pt), weight: "medium", d.author)) }
    box(items.join(h(.22in * calc.max(f, .5))))
  }
  context {
    // The largest scale (at most 1) at which the line fits across the
    // spine with `clear` at each fold and along the spine's length. Items
    // never go below 7 pt, so the fit is refined by measuring.
    let fits(f, clear) = {
      let m = measure(body(f))
      m.height <= spine - 2 * clear and m.width <= len
    }
    let fit(clear) = {
      let natural = measure(body(1.0))
      let f = calc.min(1.0, (spine - 2 * clear) / natural.height, len / natural.width)
      for _ in range(12) {
        if fits(f, clear) { break }
        let m = measure(body(f))
        f = f * calc.min((spine - 2 * clear) / m.height, len / m.width) * 0.98
      }
      if fits(f, clear) { f } else { none }
    }
    // 0.125 in from each fold wherever the line fits at 7 pt or more;
    // KDP's 0.0625 in only when it does not.
    let f = fit(pt-of(sp.clear_preferred))
    if f == none { f = fit(pt-of(sp.clear_min)) }
    if f != none {
      let content = body(f)
      let m = measure(content)
      let r = rotate(90deg, reflow: true, content)
      at(spine-x + (spine - m.height) / 2, top + (len - m.width) / 2, r)
    }
  }
}
