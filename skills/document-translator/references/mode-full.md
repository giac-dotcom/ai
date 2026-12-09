# Mode: full translation

Translate the whole chapter into the result language, without omissions.

- **Everything is translated**: headings, paragraphs, list items, table cells and captions, figure captions, image `alt`, footnotes, admonitions, the text of links, the `<title>`.
- **Nothing is left out or added**: no summaries, no explanations, no translator's notes.
- **Same skeleton of blocks, one to one**: every block of the input (`p`, `li`, `blockquote`, `dt`, `dd`, `figure`, `table` and its cells, admonition `div`, `hr`) has exactly one block of the same kind in the output, in the same order. Never merge or split paragraphs, list items or table cells.
- **Admonitions** stay `div` elements with the same class.
- **Protected content** (code, TeX, `src`, `href`, ids) stays identical and in the same order.
- Keep the emphasis (`em`, `strong`) on the words that carry it in the translation.
- Write natural, fluent text in the result language, with its own punctuation and typographic conventions, while keeping the meaning of the source exactly.
