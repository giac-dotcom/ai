// Template of the PDF of document-translator (spec §10.4), derived from the Typst
// templates of pandoc 3.9 (default.typst and template.typst): see THIRD_PARTY_NOTICES.md.
// Changes: one template file; a list of fonts instead of one main font; page, margins,
// language and region always explicit; no automatic numbering of the headings; every
// level-1 heading on a new page; page number at the bottom center, no running header;
// cover, title page and table of contents each on a page of its own; the notice and the
// rights on the title page; tables as wide as the column, images at most as wide;
// captions without automatic numbers.

#let horizontalrule = line(start: (25%,0%), end: (75%,0%))

#show terms.item: it => block(breakable: false)[
  #text(weight: "bold")[#it.term]
  #block(inset: (left: 1.5em, top: -0.4em))[#it.description]
]

#set table(
  inset: 6pt,
  stroke: 0.5pt + luma(160)
)
// pandoc centers the table in its figure: a cell without an alignment of its own starts
// at the start of the line, not at the center
#show table.cell.where(align: auto): set align(start)

// figures and tables keep the captions of the source, without a number of their own
#set figure(numbering: none)

#show figure.where(
  kind: table
): set figure.caption(position: top)

#show figure.where(
  kind: image
): set figure.caption(position: bottom)

$if(highlighting-definitions)$
// syntax highlighting functions from skylighting:
$highlighting-definitions$

$endif$
#let content-to-string(content) = {
  if content.has("text") {
    content.text
  } else if content.has("children") {
    content.children.map(content-to-string).join("")
  } else if content.has("body") {
    content-to-string(content.body)
  } else if content == [ ] {
    " "
  }
}

// an admonition (spec §10.3): a block with a thin border, the same for the five classes;
// its label in bold is the first paragraph of the body (common.lua)
#let dt-admonition(body) = block(
  width: 100%,
  inset: 8pt,
  radius: 2pt,
  stroke: 0.5pt + luma(120),
  breakable: true,
)[#body]

$for(header-includes)$
$header-includes$

$endfor$
// metadata of the result document (spec §10.2): title, author, the notice as the
// description; the date only inside the notice
#set document(
$if(title)$
  title: [$title$],
$endif$
$if(author)$
  author: ($for(author)$content-to-string([$author$]), $endfor$),
$endif$
$if(description)$
  description: content-to-string([$description$]),
$endif$
  date: none,
)

#set page(
  paper: "$dt-paper$",
  margin: $dt-margin$,
  numbering: "1",
  number-align: center + bottom,
  header: none,
)

#set par(justify: true, leading: 0.65em)
#set text(
  lang: "$lang$",
  region: none,
  size: $dt-fontsize$,
  font: ($for(dt-font)$"$dt-font$", $endfor$),
$if(dt-script)$
  script: "$dt-script$",
$endif$
)
#show raw: set text(font: ($for(dt-codefont)$"$dt-codefont$", $endfor$))
#set heading(numbering: none)

// every level-1 heading on a new page; the title of the table of contents is a level-1
// heading too, but not outlined, so it is left alone
#show heading.where(level: 1, outlined: true): it => {
  pagebreak(weak: true)
  it
}

$if(dt-cover)$
#page(margin: 0pt, numbering: none)[
  #align(center + horizon)[#image("$dt-cover$", width: 100%, height: 100%, fit: "contain")]
]

$endif$
#page(numbering: none)[
  #align(center + horizon)[
$if(title)$
    #block(text(weight: "bold", size: 1.8em, hyphenate: false)[$title$])
$endif$
$if(author)$
    #v(1em)
    #block(text(size: 1.2em)[$for(author)$$author$$sep$, $endfor$])
$endif$
$if(description)$
    #v(2em)
    #block(width: 80%, text(style: "italic", size: 0.9em)[$description$])
$endif$
$if(rights)$
    #v(1em)
    #block(width: 80%, text(size: 0.85em)[$rights$])
$endif$
  ]
]

$if(toc)$
#page[
#outline(
  title: [$toc-title$],
  depth: $toc-depth$
)
]

$endif$
$body$
