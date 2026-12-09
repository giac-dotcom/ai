# Start, extraction and confirmation 1

## Start and extraction

1. `status --source F` (with `--out-dir` and `--no-persistent-disk` when they apply, see `SKILL.md`) prints the skill folder, the work folder, the state and `next:`. If the user gave a resume archive (`<result name>-resume.zip`) with the document, `references/resume.md` says how to resume from it: no extraction and no confirmation 1.
2. If a dependency group is missing, `status` prints its announcement on the `install:` line: for a PDF the `pdf` group first, then `pandoc` (the `next:` line of `install pdf` leads to it). Tell the user in one line, without asking, for example:
   > I'm installing the PDF tools (about 350 MB, PyMuPDF with the AGPL license) in `~/.cache/document-translator/`: once only, the next runs start at once.

   > I'm installing the document tools (about 155 MB, pandoc with the GPL license) in `~/.cache/document-translator/`: once only, the next runs start at once.

   Then run `install pdf -w <work folder>` or `install pandoc -w <work folder>` with the longest timeout of your shell tool, or in the background, and follow its `next:` line. Each group gets **one attempt per conversation**: after a failure, do not run the same `install` again (a later run tries again). If the user asked you not to install anything, do not run it: for the `pdf` group run `extract -w <work folder> --reduced` instead (the reduced extraction, below); for `pandoc` the `next:` line of `status` says what follows (below).
   - **Without the pandoc group** (it failed, or the user asked you not to install anything), a pandoc 3.1 or newer already on the PATH does the extraction and the DOCX, EPUB, HTML and Markdown results, never a PDF: a failed `install pandoc` says so in its reason; tell the user in one line, without waiting for an answer, and go on as its `next:` line says. The final message carries the warning. Some details of the source may be lost with that pandoc (for example the GitHub admonitions of a Markdown source).
   - **No pandoc at all** (neither the group nor a pandoc 3.1 or newer on the PATH): the skill cannot work. `extract` and a failed `install pandoc` stop with the reason, for any source, before anything is extracted: tell the user in one message and stop.
   - **Neither pip nor uv**: `status` says so on its `install:` line; do not announce anything and run the `install` it names: it goes to what the skill does without that group or stops with what is missing and **one command** that fixes it (for example `sudo apt install python3-pip`). Give the user that command; never run it yourself, and never install uv or packages of the system.
   - `STOP` on a recent lock of `deps/`: another conversation is installing the tools. If an `install` of this conversation was interrupted (for example by the timeout of your shell tool), run it again with `--takeover`; otherwise tell the user and stop.
   - **Reduced extraction of a PDF**: without the `pdf` group the skill reads a PDF with pypdf and pdfplumber, when they import (they are preinstalled in some environments). Internal headings, lists and notes are not recognized: they stay paragraphs; chapters still start where the bookmarks of the PDF say. You get there in two ways: the user asked you not to install anything (`extract --reduced`), or `install pdf` failed. A failed `install pdf` stops with the reason: tell the user in one line that the PDF tools could not be installed and that the PDF is read with the reduced extraction, without waiting for an answer, and go on as its `next:` line says. Once a document is extracted, it keeps its extraction: a later run does not install the `pdf` group for it.
   - If neither the `pdf` group nor pypdf and pdfplumber are available, `extract --reduced` (or a failed `install pdf`) stops with one message: tell the user that the PDF cannot be read here and stop.
3. `extract -w <work folder>` builds the work page. No questions. A long PDF takes time (the layout analysis reads every page): run it like `install`, with the longest timeout or in the background. `STOP` on a recent lock: another conversation is extracting this document or is at its confirmation 1. If this conversation was already working on it (for example after a compaction), run `extract --takeover`; otherwise tell the user and stop. `split` keeps the lock while confirmation 1 waits; `confirm-split` removes it.
   - **Scanned PDF**: `extract` stops when the PDF has almost no selectable text. Tell the user in one message that the PDF is probably scanned and suggest passing it through an OCR first; the skill does not do OCR. Stop there.
   - For a PDF, `extract` also prints `pages:`, `outline:` (the boundaries taken from the bookmarks, and how many are approximate), `formulas:`, `cover:`, `pages_without_text:` and `unmatched_notes:` (notes whose call was not found on their page: they stay as paragraphs and the quality report lists them). They are for you; confirmation 1 does not repeat them.

## The proposal

`split -w <work folder>` prints:

- `extractor:` the extraction tool, and `reduced_extraction:` with the reduced extraction of a PDF;
- `table:` the numbered chapters, with title, heading level in the source, position (path of the headings above; for a "Part N", its first and last words), size in words, `excluded` for excluded material, and notes. For a PDF the position column is `pages`: the physical pages of the file, plus the printed page numbers when they differ (`2–5 (printed ii–2)`);
- `metadata_language:` the language declared in the metadata of the source, only a hint, often wrong;
- `sample:` paragraphs from different points of the document;
- `split-hash:` the fingerprint of this table.

In an EPUB the chapters come from the entries of the book's own table of contents (its nav), not from its files or headings: a row with level `-` is an entry that starts without a heading, titled as in that table of contents. In a PDF they come from its bookmarks (outline) when it has them, otherwise from the headings found by the extraction, otherwise from the size alone.

**The extraction line** (first element of confirmation 1, PDF only): say which tool extracted the PDF, from `extractor:` (for example "estratto con pymupdf4llm"). With the reduced extraction `split` also prints `reduced_extraction:`: the line says so, with its warning in the user's language, for example "estrazione ridotta (pypdf e pdfplumber): titoli interni, elenchi e note non riconosciuti".

The script applies the size limits of one processing: a chapter over 6,000 words is split into pieces, small chapters are joined, a document under 1,000 words is one chapter. A printed table of contents or an index is proposed as excluded, because its page numbers lose their meaning in the result.

**Automatic titles.** A title marked `[automatic: …]` is, in whole or in part, a label written by the script in English. Show it in the user's language and without the mark. They never end up in the result document.

| Label | Example for an Italian user |
|---|---|
| `Front matter` | Materiale iniziale |
| `X (continued)` | X (continua) |
| `A – C` (chapters joined) | A – C, with the titles as they are |
| `Part N` | Parte N |

**Notes**, last column, in the user's language:

- `piece 2/3 of «X»`: a piece of chapter X, split by size. Show the pieces of the same chapter together, for example with the title of X once and the pieces indented under it, keeping their numbers;
- `block over the threshold`: a single table, list or code block over 6,000 words, kept whole: say that this chapter is longer than the others;
- `printed table of contents or index` (on an excluded row): why it is excluded;
- `source page numbers` (on an included row): the user included a printed table of contents or an index, and it keeps the page numbers of the source;
- `approximate boundary` (PDF): the bookmark of this chapter matches no heading of its page, so the chapter starts at the top of that page; the user may move it;
- `page without text: 3`, `pages without text: 3, 9` (PDF): pages of this chapter with no text at all (blank, or only pictures).

## Confirmation 1: one message, in this order

1. For a PDF, **one line on the extraction**: the tool used and, with the reduced extraction, its warning.
2. **The whole table**, with all its rows and columns (excluded and notes included), the headings in the user's language.
3. **The language of the document**, always: decide it yourself by reading the `sample:` paragraphs, with `metadata_language:` only as a hint. For a document in several languages, the prevailing one. Example: "Language of the document: English."
4. **The result language**, only in a full translation and only if the user did not give it: propose it when the request lets you infer it ("I propose Italian, from your request"), otherwise ask for it. A summary without a language named in the request is in the language of the document (default): do not ask; it is shown at confirmation 2.
5. **How to answer**: confirm with "ok", correct the split in their words ("merge 3 and 4", "split 5 at 'Installation'", "exclude 12"), or correct the language of the document or the result language.

Example, for an Italian user:

> Ho estratto il documento e propongo questa suddivisione:
>
> | n. | titolo | livello | posizione | parole | escluso | note |
> |---|---|---|---|---|---|---|
> | 1 | Materiale iniziale | – | – | 80 | | |
> | 2 | Contents | h2 | – | 41 | escluso | sommario stampato o indice |
> | | **Alpha**, diviso per dimensione: | | | | | |
> | 3 | ↳ Alpha | h2 | – | 4.054 | | pezzo 1/2 |
> | 4 | ↳ Alpha three | h3 | Alpha | 4.004 | | pezzo 2/2 |
> | 5 | Gamma – Delta | h2 | – | 700 | | |
>
> Lingua del documento: inglese. Propongo di tradurlo in italiano, come dalla tua richiesta.
> Rispondi "ok" per confermare, oppure correggi la suddivisione ("unisci 3 e 4", "dividi 5 a 'Installazione'", "escludi 2", "includi 2") o le lingue.
>
> Rispondi qui, oppure rilancia la skill sullo stesso documento con la tua risposta.

**Result language equal to the language of the document**: if the result language the user asked for (or the one you would propose) is the language of the document, say so in this message ("the document is already in English") and propose another language, or an extended summary in the same language. `confirm-split` stops on a full translation into the language of the document.

## Corrections

Turn what the user asks into the closed operations of `split`, several in one command if they ask for several things. The numbers are those of the table the user saw, even when an earlier operation of the same command changes the numbering:

| The user says | Operation |
|---|---|
| "merge 3 and 4", "merge 3 to 6" | `--merge 3 4`, `--merge 3 6` |
| "split 5 at 'Installation'" (a heading) | `--divide 5 "Installation"` |
| "split 5 where the paragraph 'In this case…' starts" | `--divide 5 text:"In this case"` |
| "chapter 2 ends at 'Installation'" (moves the boundary between 2 and 3) | `--end 2 "Installation"` or `--end 2 text:"…"` |
| PDF: "split 5 at page 40" | `--divide 5 page:40` |
| PDF: "chapter 2 ends at page 40" (page 40 is its last page) | `--end 2 page:41` |
| "exclude 12", "include 12" | `--exclude 12`, `--include 12` |
| "call 3 'Introduction'" | `--rename 3 "Introduction"` |

Example: `split -w <work folder> --merge 3 4 --exclude 12 --rename 5 "Introduction"`.

- A boundary falls only on a heading, at the start of a top-level paragraph or, in a PDF, at the start of a page. `text:` takes the first words of a paragraph, spaces and case do not matter. `page:N` is where physical page N starts (the number of the `pages` column, not the printed one: with printed numbers, convert them with the table); with `--end` it names the first page of the next chapter.
- After every correction, show **the whole new table** again, with the same elements of confirmation 1, until the user says "ok". Remember the `split-hash:` of the last table you showed.
- `STOP` on a correction: nothing changed. Tell the user why in one message, and show the `detail:` lines in their words: `valid:` lines are the nearest valid boundaries (heading, first words of the paragraph or `page:N`, with the chapter of the table), and with several matches they are the candidates to choose from. Ask where the chapter should start; do not guess.
- A chapter may not grow over 6,000 words: that limit belongs to the skill (one processing), not to the user. If the user insists, explain it and propose to keep the chapters apart.
- Never edit `split.json` by hand.

## After the user's "ok"

Run:

```
confirm-split -w <work folder> --mode full --lang <result language> --source-lang <document language> --split-hash <split-hash of the split whose table you showed>
```

For a summary (the request says "summarize", "summary" or the like):

```
confirm-split -w <work folder> --mode summary --level <extended|reduced|brief> --lang <result language> --source-lang <document language> --split-hash <…>
```

- `--level` is `extended` unless the user named another level; `--lang` is the language of the document unless the user named another one.
- Languages are ISO 639-1 codes (`en`, `it`, `de`, …).

- `--split-hash` is always the one printed by the last `split` whose table the user saw. If the command answers `STOP` because the split changed (for example another conversation corrected it), run `split` again and show the whole table again.
- `confirm-split` cuts the chapters, creates the variant (`full-it`, `summary-extended-en`, …) and prints the phrases of the result document in English. Go on with `references/plan.md`.
- If the user corrects the language of the document, use the corrected one.

## Autonomous run

When the user asked for no confirmations (`status --auto`, see `SKILL.md`), the `next:` line of `split` says so: do not show confirmation 1. Decide the language of the document from the `sample:` as usual, and run at once:

```
confirm-split -w <work folder> --auto --mode full --lang <result language> [--lang-inferred] --source-lang <document language> --split-hash <split-hash just printed>
```

- The split is accepted as proposed, with its exclusions; no corrections.
- The result language: the one the user named; otherwise a language the request names indirectly ("for my German colleagues" → `de`), otherwise the language the request is written in. In these two cases add `--lang-inferred`: the end-step or final message says the language was inferred.
- If that language is the language of the document, `confirm-split --auto` stops (full translation only): tell the user in one message that the document is already in that language and that the result language is missing, proposing another language or an extended summary in the same language; do not show confirmation 1. End with the generic line of every question and stop.
- A summary follows the same rules as without `--auto`: without a language named, it is in the language of the document (default), without `--lang-inferred`.
