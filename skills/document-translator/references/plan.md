# Preparation and confirmation 2

Between confirmation 1 and confirmation 2 there are no questions.

## 1. Lexicon

A summary in the language of the document has **no lexicon**: `confirm-split` prints `lexicon: none`. Skip this section and go to step 2.

Run `lexicon-candidates -w <work folder> -v <variant>`. It writes `candidates.json` in the variant folder and prints, between `----- BEGIN PROMPT -----` and `----- END PROMPT -----`, the task of choosing the lexicon.

- **With subagents**: start **one** subagent with the text between the markers, passed verbatim. It reads only `candidates.json` and writes `lexicon.draft.json`.
- **Without subagents**: do it yourself, following the same text and `references/lexicon-selection.md`.

While the lexicon is chosen, translate the phrases (step 2). The feasibility check and the estimate (steps 3 and 4) do not depend on the lexicon: you may run them meanwhile too, and then not again after `lexicon --import` (its `next:` line names them for the case you did not). Then run:

```
lexicon -w <work folder> -v <variant> --import <the draft: lexicon.draft.json in the variant folder>
```

It checks the draft and writes `lexicon.json` and `lexicon-excluded.json`, then prints the whole table (`table:`), the number of terms (`terms:`) and of the valid candidates left out by the limit of 60 (`excluded_candidates:`). On `STOP` the `detail:` lines say what is wrong: have the draft fixed (by the same subagent, or by you) and import again. `--import` accepts only this draft: an external lexicon of the user cannot be imported.

## 2. Phrases of the result document

`confirm-split` prints a JSON object of phrases in English, already filled with the data of the document: the notice, the warning for a chapter left in the source language, the labels of the five admonitions, the title of the table of contents, the title of the document.

Translate **each phrase whole** into the result language, keeping the keys, and write the object to the `strings_draft:` path (`strings.draft.json` in the variant folder). Translate whole sentences: do not build them from pieces.

- The notice must keep the original title, the author and the date **exactly as written** in English: `confirm-plan` checks them letter by letter.
- `title` is the translated title of the document.

## 3. Feasibility check

Run `feasibility -w <work folder> -v <variant> --format <format>`. The format is the format of the source unless the user asked for another one: `pdf`, `epub`, `docx`, `html` or `md` (Markdown), the one in the `next:` line. It prints whether the format can be produced (`producible:`) and the proposed `name:` and `dir:` of the result document, plus:

- `name_conflict:` when the natural name is taken and a `-2`, `-3`, … name is proposed;
- `dir_fallback:` when the usual folder cannot take the document: it says why (the folder of the source, or in a regeneration the folder of the first result, no longer exists or is not writable) and which folder is proposed. Say so in the summary. With a download area (`status --out-dir`) the folder proposed is the download area;
- `zip:` for a Markdown with images and a download area: the result is one ZIP with the `.md` and its image folder, since the user downloads single files. Say so with the name and folder.

**PDF.** When the typst group is not installed, the `next:` line runs `install typst -w <work folder>` before `feasibility`: announce it in one line without asking (size, license, folder) and give it the longest timeout of your shell tool. If it fails, say so in one line and run `feasibility` anyway. If the user asked you not to install anything, skip it: `feasibility` then says that the PDF cannot be produced and proposes DOCX. `feasibility --format pdf` downloads the fonts that the scripts of the document need (Arabic, Indian scripts, CJK and others: from under 1 MB to about 18 MB each, kept in the cache for the next documents), compiles a test page with the real template and checks the fonts. Give it the longest timeout of your shell tool: the downloads can take some minutes.

- `font_download:` lines, one for each font downloaded now: tell the user each in one line, without asking (font, size, license, folder). `font_failed:` lines name a font that no source gave; they need no message of their own, the `font_warning:` or `reason:` lines say what follows;
- `producible: yes`: it also prints `scripts:`, `fonts:` and, when they apply, `font_warning:` lines, which go in the summary (point 9 below): a font of the system used in place of the one of the skill (and whether the bold will be visible), a script with no font (its characters will appear as empty boxes, and DOCX is proposed too), characters that no font covers;
- `producible: no`: one `reason:` line for each cause (no `typst`, a script outside the fonts of the skill, the script of the result language without a font, a test page that does not compile) and `proposed: DOCX, then HTML`. Run `feasibility --format docx` as its `next:` line says and show confirmation 2 with DOCX, saying in the summary that the PDF cannot be produced (the reasons) and that DOCX is proposed, then HTML. `confirm-plan --format pdf` stops on a PDF that is not producible. DOCX and HTML are always producible.

## 4. Estimate

Run `estimate -w <work folder> -v <variant> --parallel` if you can start subagents, `--sequential` if you process the chapters yourself, adding `--batch N` only if the user asked for a batch of N chapters. A batch asked in other units becomes chapters: "about 20,000 words" is `--batch-words 20000` (the script counts the words and rounds up to whole chapters); "half" is half of the chapters, rounded up. Specific chapters cannot be chosen (see `references/execution.md`). It prints:

- `chapters:` and `words:`, the chapters still to process and their words;
- `batch:`, only with a batch: its chapters and the words of the first step;
- `estimate:`, the estimate line; with a batch, one value for the step and one for all the remaining chapters;
- `warning:`, only over the threshold, with the alternatives;
- `sequential:`, the fixed line of the sequential mode, only with `--sequential`;
- `steps:`, the example of working in steps, only with `warning:` or `sequential:` and without a batch.

Copy these lines into confirmation 2, translated into the user's language, **with the numbers exactly as printed**: never compute or round them again. Never propose a batch yourself: the `steps:` example is all. Run `estimate` again when the user asks for a batch or changes it.

## 5. Confirmation 2: one message, in this order

1. **The lexicon**, first (not in a summary in the language of the document):
   - a numbered table with n., term, rendering and type (technical term, proper noun, acronym, in the user's language), in the order of `n`, **not grouped by type**. Take it from the table of `lexicon --import`, or from `lexicon --show all` if it is not in your context;
   - if `excluded_candidates:` is more than 0, one line: "23 more candidates left out, ask to see them".
2. **Mode, summary level (only in a summary), result language and result format**, each with "(default)" when the user did not choose it: "Full translation (default) into Italian, Markdown (default)."; "Summary, level extended (default), in English (default), Markdown (default)." Chinese named without saying which is "Simplified Chinese (default)". The level and the result language of a summary are never asked: the user changes them here. A DOCX proposed because the PDF cannot be produced is not "(default)": "DOCX (the PDF cannot be produced here, see below)".
3. **Chapters and words**, from `chapters:` and `words:` of `estimate`.
4. **The translated title** of the document, which the user can correct.
5. **Name and folder** of the result document, from `feasibility`. Say so when the name has a `-2`, `-3` suffix because of a conflict, and when the current folder replaces the folder of the source. "Letter page" only if the user asked for it.
6. **The batch**, only if the user asked for one, from `batch:`: "Batch: 4 chapters, 21,300 words in the first step".
7. **The estimate**, from `estimate:`; then the `warning:` line, the `sequential:` line and the `steps:` example, each only when `estimate` printed it.
8. **How to answer**: "ok" to start, or the corrections (lexicon, title, name, folder, batch).
9. **The feasibility check**, only when it is not clean: a PDF that cannot be produced, with its reasons and the proposal of DOCX, then HTML; each `font_warning:`: "PDF with the system font X in place of Noto Sans JP" (and "the bold will not be visible" when it says so), a script without a font (script, chapters, "its characters will appear as empty boxes", and the proposal of DOCX too), the characters that will appear as empty boxes. It goes before "How to answer".

Ask nothing else: defaults are shown, not asked.

> **Lessico**
>
> | n. | Termine | Resa | Tipo |
> |---|---|---|---|
> | 1 | Beacon | Beacon | nome proprio |
> | 2 | commit | commit | termine tecnico |
> | 3 | branch | ramo | termine tecnico |
>
> Altri 23 candidati esclusi, chiedi per vederli.
>
> Traduzione integrale (default) in italiano, Markdown (default). 14 capitoli, 52.300 parole. Titolo: «Guida di campo di Beacon». Il file sarà `beacon-guide-it.md` nella cartella del documento.
>
> Stima, nuovi tentativi esclusi: 2,6–5,6 M token letti (in gran parte ripetuti a ogni turno) e 90–200k generati; 14 elaborazioni, al massimo 5 in parallelo.
>
> Rispondi "ok" per iniziare, oppure correggi il lessico ("rendi 3 come 'diramazione'", "lascia 2 invariato", "togli 1", "aggiungi 'merge'") o il riepilogo.
>
> Rispondi qui, oppure rilancia la skill sullo stesso documento con la tua risposta.

A summary in the language of the document, for the same user:

> Sintesi estesa, livello extended (default, circa il 75% del testo), in inglese (default), Markdown (default). 5 capitoli, 597 parole. Titolo: «The Beacon Field Guide». Il file sarà `beacon-guide-summary-extended-en.md` nella cartella del documento.
>
> Stima, nuovi tentativi esclusi: 1,7–3,7 M token letti (in gran parte ripetuti a ogni turno) e 860–1,8k generati; 5 elaborazioni, uno alla volta.
>
> Su questo agente i capitoli si elaborano uno alla volta, nella stessa conversazione: un documento lungo può superare il limite d'uso del tuo piano o la durata dell'ambiente; il lavoro si salva capitolo per capitolo e si riprende (con l'archivio di ripresa dove serve). Puoi lavorare a step, es. "5 capitoli alla volta".
>
> Rispondi "ok" per iniziare, oppure correggi il riepilogo (livello `reduced` o `brief`, un'altra lingua, il titolo, il nome, la cartella).
>
> Rispondi qui, oppure rilancia la skill sullo stesso documento con la tua risposta.

The first example, when the user asked for "circa 20.000 parole alla volta" (`estimate … --batch-words 20000`, then `confirm-plan … --batch 4`), has the batch after name and folder, and two values in the estimate:

> … Il file sarà `beacon-guide-it.md` nella cartella del documento. Lotto: 4 capitoli, 21.300 parole nel primo step.
>
> Stima, nuovi tentativi esclusi, per questo step (4 capitoli): 680k–1,5 M token letti (in gran parte ripetuti a ogni turno) e 25–54k generati, 4 elaborazioni; per tutti i 14 restanti: 2,6–5,6 M token letti e 90–200k generati, 14 elaborazioni; al massimo 5 in parallelo.

## Autonomous run

When the user asked for no confirmations (`status --auto`), confirmation 2 is not shown: the `next:` lines of `feasibility` and `estimate` say so. The lexicon, the phrases, the feasibility check and the estimate are done as usual (announce the installations and the `font_download:` lines in one line each, as usual); then run the `confirm-plan` printed by `feasibility` with `--auto`, adding `--batch N` only if the user asked for a batch. It accepts the lexicon and the defaults, and the name and folder proposed (a name with `-2`, `-3` included). It records for the end-step or final message what it accepted, a name changed because of a conflict and the `warning:` of the estimate; do not show them now.

- **PDF that cannot be produced** (`producible: no`): the run stops before the execution, without choosing another format: tell the user in one message that the PDF cannot be produced (the `reason:` lines), that DOCX, then HTML, can be produced instead, and that nothing was processed. End with the generic line of every question and stop. `confirm-plan --auto --format pdf` stops the same way.
- A regeneration asked without confirmations ("rifallo in EPUB senza conferme") runs the `confirm-plan` of `feasibility` with `--auto` too.

## Corrections of the lexicon

Turn what the user asks into the operations of `lexicon`, several in one command when they ask for several things. The numbers are the `n` of the table: they never change, even after a removal.

| The user says | Operation |
|---|---|
| "render 4 as 'ramo'" | `--set 4 "ramo"` |
| "leave 7 unchanged" | `--keep 7` |
| "remove 9", "remove 9 and 12" | `--remove 9`, `--remove 9 12` |
| "add 'commit' → 'commit'" | `--add "commit" "commit" --type technical` |
| "add 'merge'" (no rendering) | you propose the rendering: `--add "merge" "<your rendering>" --type technical` |
| "show the excluded candidates" | `--show excluded` |
| "show the whole lexicon" | `--show all` |

Example: `lexicon -w <work folder> -v <variant> --set 4 "ramo" --keep 7 --add "merge" "unione" --type technical`.

- Every `--add` is followed by its `--type` (`technical`, `proper_noun`, `acronym`). The rendering is required: when the user gives none, propose one; it appears among the changed rows, so the user sees it.
- `--set` and `--keep` remove the `note` of the term, written for the old rendering: the changed row says "note removed". Tell the user.
- A term that is not among the candidates is accepted: the changed row says "not among the candidates: 0 occurrences"; tell the user. A term among the excluded candidates leaves that list.
- The limit of 60 terms is only for the choice of the lexicon, not for the user's additions.
- After every correction show **only the changed rows** (`changed:`) and the number of terms (`terms:`), then the summary again. The whole table only if the user asks for it.
- `--show excluded` lists the candidates left out by the limit, by occurrences, with chapters and a context sentence: show them; the user can add any of them.
- `STOP`: nothing changed; the `detail:` lines say why (e.g. a number not in the table, a term already in the lexicon). Tell the user and ask again.
- Never edit `lexicon.json` by hand. The lexicon is corrected only here, at confirmation 2: during the processing it is read-only.

## Changing your mind at confirmation 2

Redo only the steps that depend on the change, then show confirmation 2 again:

- **Result language, mode or summary level**: they are part of the variant id, so a new variant replaces the current one. Run `split -w <work folder>` without operations, then:

  ```
  confirm-split -w <work folder> --mode full|summary [--level L] --lang <result> --source-lang <the registered one> --split-hash <the split-hash just printed> --replace <current variant>
  ```

  The cut is not done again (same chapters, same ids). `--replace` deletes the abandoned variant, so a later run does not propose it again; it stops if that variant is already past confirmation 2, and nothing is deleted. If `phase:` ends with "(variant already there)", the variant asked now exists already, from an earlier run: there is no new confirmation 2 for it. Follow the `next:` line: a variant already generated is not processed again (tell the user in one line that it was already made and where its result document is: lexicon, estimate and title are those of that run; a regeneration if the user asks for another format, title, page or notice); an incomplete one goes on from its phase, with confirmation 2 if it was waiting for it. The phrases are printed again: translate them again (the notice names mode and level). If `lexicon:` says "copied from …" (only the level changed, or a full translation became a summary in the same result language), the lexicon with the user's corrections is already there: skip section 1 and take the table from `lexicon --show all`. Otherwise the lexicon is chosen again (section 1). Then feasibility, estimate and confirmation 2.
- **The split** ("review the split", "merge 3 and 4"): confirmation 1 again (`references/split.md`), then the whole preparation.
- **Format, name, folder, page, notice**: only the summary changes; a new format needs `feasibility` again, for its name.
- **Batch**: `estimate` again with the new batch.

Run `estimate` again after every change of mode, level, language, split or batch.

## After the user's "ok"

Run:

```
confirm-plan -w <work folder> -v <variant> --format <format> --name <name> --dir <folder> [--title "<corrected title>"] [--batch N] [--paper letter] [--no-notice]
```

- `--title` only if the user corrected the title.
- `--paper letter` only if the user asked for Letter pages (it changes the DOCX; the default is A4). Never propose or ask the page: when the user asked for Letter, the summary says "Letter page".
- `--no-notice` only if the user asked explicitly to leave out the notice ("without the note on the automatic translation"): it is then missing at the start of the document and in its metadata. Never propose or ask it: when the user asked for it, the summary says "without notice".
- `--batch N` only if the user asked for a batch: the number of chapters of the `batch:` line. It holds for every step until the user changes it.
- `STOP` with `detail:` lines: the phrases are not valid (a missing key, or a notice without the original title, author or date). Fix `strings.draft.json` and run `confirm-plan` again.
- `STOP` because the lexicon is missing (full translation, or a summary into another language): run `lexicon-candidates` and follow section 1.
- `STOP` because the name or the folder is taken or not writable: tell the user and ask for another one.

Then go on with `references/execution.md`.

## Regeneration: a completed variant in another format

A variant already processed (`status` shows it in phase `generated`, or `assembled`) is written again in another format, or with another title, page or notice ("make it an EPUB too"), without processing any chapter. A request that names no format, title, page or notice asks for what is already there: tell the user where the result document is, whatever its format; do not generate it again in the default format. If that document no longer exists (`status` says "no longer exists"), propose to generate it again in its format: the same steps.

1. `feasibility -w <work folder> -v <variant> --format <format>`. It prints `regeneration:` (the fixed line: no processing, only the file is generated again), the name and folder (next to the first result, while that folder exists; `dir_fallback:` says when it does not), the registered `title:`, and `paper:` and `notice:` when they are not the default. For a PDF, when the typst group is not installed, the `next:` line of `status` runs `install typst` first, as in section 3: announced in one line, skipped if the user asked you not to install anything.
2. **Reduced confirmation 2**, one message: format, name and folder, title, the page and the notice only when they are not the default, and the `regeneration:` line in the user's language. No lexicon, no estimate.

   > Nessuna elaborazione: si rigenera solo il file. EPUB, titolo «Guida di campo di Beacon». Il file sarà `beacon-guide-it.epub` nella cartella del documento.
   >
   > Rispondi "ok" per generarlo, oppure correggi il riepilogo (formato, titolo, nome, cartella).
   >
   > Rispondi qui, oppure rilancia la skill sullo stesso documento con la tua risposta.

   A correction of the lexicon makes `lexicon` stop: answer in one line that it would need the chapters processed again, that is starting the variant again, and go on with the regeneration.
3. After the "ok", the `confirm-plan` printed by `feasibility`. It keeps `--paper letter` and `--no-notice` when the variant had them: drop them only when the user asks for A4 or for the notice again. `--title` only if the user corrects the title; never `--batch`. The phase goes back to `harmonized`.
4. `assemble`, then `generate` (`references/finish.md`, steps 2 and 3): no harmonization. Then the final message.

**Several formats in one request** ("also in PDF, EPUB and DOCX"): run `feasibility` for each format first (`install typst` before the PDF, as above), then show one reduced confirmation 2 with every format, its name and folder; a format that cannot be produced is said there. After the "ok", for each format in turn: its `confirm-plan`, `assemble`, `generate`. Then one final message with every result document; the warnings of the chapters are said once (`references/finish.md`).

The first result document stays where it is. The same format again gets a `-2` name: a file is never overwritten.

