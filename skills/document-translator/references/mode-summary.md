# Mode: summary

Write a summary of the chapter in the result language that keeps the structure of the source. The prompt gives the level:

| Level | Prose of each subsection |
|---|---|
| `extended` | about 75% of the words of the source |
| `reduced` | about 50% |
| `brief` | about 30% |

## Length

- Measure **each subsection** (the text between a heading and the next), not the whole chapter: every subsection shrinks to its share. Do not cut one subsection to keep another whole.
- Only the prose counts. Tables, code, images and footnotes are kept whole and are left out of the measure.
- `check` warns when a subsection is far from its share. A warning blocks nothing, but read it: shorten or lengthen that subsection if it is really off.

## What stays whole

- **Headings**: all of them, at every level, translated, in the same order and with the same ids. A short subsection keeps its heading: never merge two subsections.
- **Tables**: complete, every row and every cell, translated.
- **Code** (`pre`): verbatim, console output included, never shortened.
- **Images**: every one, with the same `src`; translate `alt` and the caption.
- **Formulas** in display (`span.math.display`): identical, in the same order.
- **Footnotes**: every one, translated in full. If the sentence that calls a note disappears, attach the note to the sentence that sums up its content, in the same subsection.
- **Lists**: only where the source has them, and complete: the same number of items.

## What changes

- **Style**: prose. Do not turn paragraphs into bullet points.
- **Paragraphs** may be merged, split or dropped inside a subsection, as the summary needs.
- **Admonitions** (`div.note` and the other four classes) go into the prose: write their content as part of the text, without the `div`.
- **Quotations**: keep the quoted words verbatim in the language of the source, inside `<span lang="xx">` (or a `div` with `lang` for a long one), followed by their translation.
- **Inline code, inline formulas and external links** may disappear with the prose they belong to. Those you keep stay exactly as in the source: never change them, never add new ones.

## Links and ids

- **Every internal link** of the source (`<a href="#c05-…">`) must still be in the summary, in any order, with its `href` unchanged: keep it as a textual reference plus the link, e.g. "(see <a href="#c05-install">Installation</a>)".
- The ids of the headings never change.
- An empty anchor `<a id="…"></a>` marks where a link lands. Keep it at the start of the block that still holds that content; if that content disappears, drop the anchor: the link then leads to the heading around it.

## Language

- In another language, translate everything you keep: a paragraph of 8 or more words left identical to the source is a defect.
- In the language of the source (no lexicon in the prompt), rewrite the text shorter in the same language.
