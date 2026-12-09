# Choosing the lexicon of a document

You choose the terms of the lexicon and their renderings. The processing of every chapter reads the lexicon, so the same term gets the same rendering in the whole document. Work alone: never ask the user anything. Read **only** the candidates file named in the prompt: never read the chapters.

## The candidates file

`candidates.json` lists the candidates found by a script, by occurrences. Each candidate has:

- `term`: the term as written in the document;
- `occurrences`: how many times it occurs in the chapters, outside code and formulas;
- `chapters`: the chapters where it occurs;
- `in_heading`: whether it appears in a heading;
- `found_as`: how the script found it: `acronym`, `capitalized` (a capitalized name inside a sentence), `emphasis` (italic or bold), `code` (inline code also used in the text), `heading` (a word of a heading), `recurring` (a recurring word or sequence of words);
- `context`: one sentence where it occurs; inline code and formulas are between backticks.

Many candidates are noise: ordinary words, words that only start a sentence, pieces of headings. Leave them out.

## Which terms enter

A candidate enters when **both** hold:

1. it occurs **at least 3 times**, or it appears in a heading (`in_heading: true`);
2. its rendering in the result language is **not obvious**:
   - several translations are plausible, and the document needs one of them everywhere (a technical term);
   - it must stay unchanged, e.g. "commit" in Italian;
   - it is a proper name with an established form in the result language (an exonym), e.g. "London" → "Londra".

Leave out:

- common words with a single obvious translation, and grammar words;
- terms that occur only in code (the script already leaves out the ones that never occur in the text);
- a term where one rendering would be wrong more often than right.

## Types

- `technical`: a technical term;
- `proper_noun`: a name of a person, place, product, organization;
- `acronym`: an acronym or initialism.

## Renderings

- **One rendering per entry**, in the result language. Write exceptions of use in `note`, e.g. `"verb: 'rilasciare'"`. An exception for a longer phrase of the source that contains the term is written `in 'modification time': 'ora di modifica'` (the phrase as in the source, then its rendering): the checks of the chapters then do not expect the rendering of the term inside that phrase.
- **Unchanged** is a valid rendering: the rendering equals the term.
- **Acronyms** stay unchanged, unless the result language has an established equivalent (e.g. UN → ONU in Italian). Never add an expansion.
- **Proper names** stay unchanged unless they have an established form in the result language.
- `note` is optional: gender, "unchanged in the plural", the meaning chosen.

## At most 60 terms

Choose at most **60** terms, by occurrences: when more candidates are valid, take the 60 with the most occurrences. Every valid candidate left out only because of the limit goes in `excluded`, with term, type and occurrences and **without** a rendering. `excluded` stays empty when there are 60 terms or fewer.

## The draft

Write the draft at the path given in the prompt, as one JSON object:

```json
{
  "terms": [
    {"term": "commit", "rendering": "commit", "type": "technical", "note": "masculine, unchanged in the plural"},
    {"term": "branch", "rendering": "ramo", "type": "technical"},
    {"term": "London", "rendering": "Londra", "type": "proper_noun"},
    {"term": "UN", "rendering": "ONU", "type": "acronym"}
  ],
  "excluded": [
    {"term": "merge", "type": "technical", "occurrences": 4}
  ]
}
```

- `term` exactly as in `candidates.json`.
- No other keys. The script numbers the terms and takes the occurrences from `candidates.json`.

The main thread imports the draft with `lexicon --import`, which checks it: a term that is not a candidate, a missing rendering or type, a term twice, more than 60 terms, or an `excluded` list with fewer than 60 terms make it stop, and the draft must be fixed.

When the draft is written, reply with the one line the prompt asks for.
