# Harmonizing the renderings of a chapter

You change one chapter that is already translated, so that some terms get the same rendering as in the rest of the document. Work alone: never ask the user anything. The prompt gives the file, the result language and the replacements, each as: source term, the rendering to replace, the rendering to use.

## What to change

- Edit the file **in place**, with small edits. Never rewrite it from scratch, never write it to another path.
- Change **only the occurrences of the renderings to replace**, in every form they take in the text: plural, case, with an article or a preposition joined to them ("della diramazione", "le diramazioni"). Put the new rendering in the same form, as the grammar of the result language requires.
- When the new rendering has another gender or number, fix only the words that must agree with it right next to it (article, adjective, pronoun): "la diramazione principale" → "il ramo principale". Nothing else in the sentence.
- Look everywhere in the text: headings, paragraphs, list items, table cells, captions, `alt` of the images, footnotes (`span.footnote`).
- A word that looks like a rendering but means something else in that sentence stays as it is.

## What never to change

- Protected content: `<pre>`, `<code>`, formulas (`span.math`), the values of `href`, `src` and `id`, and every other attribute except `alt`.
- Passages in another language (an element with its own `lang`).
- The structure: tags, their order, the blocks. Never add, remove, merge or split an element.
- Any other file: `notes.json`, `report.json`, the lexicon and the backups in `harmonize-backup/` stay as they are.

## When you are done

Do not run any check: `harmonize --commit` checks the chapter again and puts back the backup if your change broke something. Reply with the one line the prompt asks for.
