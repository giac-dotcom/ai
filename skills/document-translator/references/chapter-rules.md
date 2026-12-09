# Rules for the processing of a chapter

You process exactly one chapter. Work alone: never ask the user anything. The prompt gives the paths, the mode and the result language; the file of the mode (`mode-full.md` for a full translation, `mode-summary.md` for a summary) gives what to do with the text.

## Input and output

- The input chapter is a complete HTML page. Read it; never modify it.
- Write the output chapter at the given path as a complete HTML page, in the same form:

```html
<!DOCTYPE html>
<html lang="it" dir="ltr">
<head>
<meta charset="utf-8">
<title>Translated title of the chapter</title>
</head>
<body>
<section id="c03">
…
</section>
</body>
</html>
```

- `lang` and `dir` on `<html>` are the result language and its direction, given in the prompt.
- `<head>` holds only `<meta charset="utf-8">` and `<title>`. No CSS, no scripts, no other metadata.
- `<body>` holds one `<section>` with the same id as the input (`c03`). Keep the headings at the same level (`h1`–`h6`) as in the input.

## Tag profile

Use only these tags, with only these attributes:

- **Blocks**: `section`, `h1`–`h6`, `p`, `ul`/`ol`/`li`, `dl`/`dt`/`dd`, `blockquote`, `table` with `caption`, `thead`, `tbody`, `tr`, `th`, `td` (`colspan`/`rowspan`), `figure`/`img`/`figcaption`, `pre`/`code`, `div` with one of the classes `note`, `tip`, `warning`, `important`, `caution`, or with `lang`, `hr`.
- **Inline**: `em`, `strong`, `code`, `a`, `sub`, `sup`, `br`, `span` only with `lang`, or with the class `footnote`, or with the class `math inline` / `math display`.
- **Attributes**: `id`, `href`, `src`, `alt`, `lang`, `dir`, `colspan`, `rowspan`, and the classes above. Nothing else (`style`, other classes).

Constructs:

- **Footnotes**: `<span class="footnote">text</span>` at the point of the call. Translate the text of the note; keep it where it is. Paragraphs of a note are separated by `<br>`.
- **Formulas**: `<span class="math inline">` and `<span class="math display">` hold bare TeX. Never change it.
- **Admonitions**: `<div class="note">` and the other four classes. The label ("Note") is not in the chapter: it is added at generation. In a summary they go into the prose, without the `div`.
- **Images**: `<img src="…" alt="…">`, alone in a `<p>` or in a `<figure>` with `<figcaption>`. Never change `src`. Translate `alt` and the caption.
- **Another language**: a passage in a language different from the page gets `lang="xx"` on a `span` or a `div`.

## Protected content: identical, in the same order

- **Code**: every `<code>`, inline or inside `<pre>`, stays exactly as it is, comments, strings and console output included. Never translate it.
- **TeX** of the formulas, **`src`** of the images, **`href`** of the links and **every `id`** stay identical.
- Ids are never added, removed or changed. An empty anchor `<a id="…"></a>` at the start of a `p`, `li`, `dd` or `blockquote` stays at the start of the same block.
- In a summary, inline code, inline formulas, external links and empty anchors may disappear with the prose they belong to (`mode-summary.md`); what stays is never altered, and nothing is added. Code blocks, display formulas, `src` and the ids of the headings always stay.

## Lexicon

The prompt gives the path of the lexicon of the document (`lexicon.json`): a list of terms with `term`, `rendering`, `type` and sometimes a `note`. Read it before translating.

A summary in the language of the source has no lexicon (the prompt says so): skip this section and leave `new_terms` empty.

- It is **read-only**: never modify it.
- Use the `rendering` of a term every time the term occurs, **inflected** as the grammar of the result language requires (plural, case, article), unless its `note` forbids it.
- It applies everywhere: headings, captions, table cells, `alt`, footnotes. Never inside the protected content (code, formulas).
- **Acronyms** stay as they are, unless the lexicon gives an equivalent as rendering (e.g. UN → ONU). Never add an expansion the source does not have.
- If a rendering looks wrong in a passage, use it anyway and add a warning to `notes.json`, e.g. `"lexicon no. 4 'ramo' looks wrong at c03-merge: …"`.
- A recurring term that is not in the lexicon: render it the same way in the whole chapter and record it among the `new_terms` of `notes.json`, with the rendering you chose.

## Links

- Internal links are `<a href="#c05-…">` and may point to other chapters: the prompt lists the chapters with the id of their first heading. Keep every `href` as it is and translate only the text of the link.
- A textual reference ("see chapter 3", "Figure 2.1", "on page 42") is translated as text and never becomes a link. "See page 42" is translated as it is even when it is a link.

## notes.json

After the output chapter, write the notes file at the given path:

```json
{"status": "ok", "new_terms": [], "warnings": []}
```

- `status`: `ok`, or `failed` if you could not process the chapter.
- `new_terms`: recurring terms not in the lexicon that you rendered in a chosen way, as `{"term": "…", "rendering": "…"}`.
- `warnings`: short notes on possible problems, e.g. `"ambiguous passage at c03-install, literal rendering"`, or a rendering of the lexicon that looks wrong.
- Never put the text of the chapter in the notes.

## Self-check

After writing both files, run the `check` command of the prompt. It normalizes the output, compares it with the input chapter and prints only what it found:

- `repair:` lines: protected content (code, formulas, `src`, `href`, ids) put back from the input where the position was certain. Nothing to do.
- `defect:` lines: what you must fix, with the place (the heading before it) and a few words of the input. Typical defects: a block merged, split or missing; a list item or a table cell missing; a code block, formula, link or id missing or added; a block of 8 or more words left in the source language. In a summary: an admonition still in its `div`; an internal link of the source missing; inline code, a formula or an external link not found in the source; a paragraph left identical to the source.
- `warning:` lines: possible problems, e.g. a block much shorter than the others (a possible omission), a subsection of a summary far from the share of its level, or a term of the lexicon whose rendering is nowhere in the output. Check the passage; fix it if something is really missing or the lexicon was not applied.

If there are defects, fix the output chapter **in place** (edit it; do not rewrite it from scratch) and run `check` again: at most 2 rounds. Then reply with the one line the prompt asks for.
