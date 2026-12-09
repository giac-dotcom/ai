# Execution

No questions during the execution: after the last "ok" the work goes to the end without waiting.

## Start

`next -w <work folder> -v <variant>` prints the chapters of this step (`chapters:`), takes the lock of the variant and registers them as the step. Without a batch the step is every chapter still to process; with a batch, at most that many (failed chapters first, then the next ones in the order of the split). The chapters of the `retry:` line take `prompt … --retry` instead of `prompt`.

- `STOP` on a recent lock: if this conversation was already working on this document (for example your context was compacted), run `next --takeover`: it goes on with the same step and prints only its chapters still to process, without adding any. Otherwise tell the user in one message that another conversation is working on this document, and stop.
- `chapters: none left in this step`: the batch is over; run `end-step` (below).

## With subagents (parallel)

- One subagent per chapter, **at most 5 at a time**; when one finishes, start the next chapter **of the step**.
- The prompt of each subagent is the output of `prompt -w <work folder> -v <variant> <chapter>`: the text between `----- BEGIN PROMPT -----` and `----- END PROMPT -----`, passed **verbatim**. Do not add the chapter text, do not summarize the prompt.
- Do not name a model: subagents use the model of the main thread.
- A subagent processes exactly one chapter and answers with one line.

## Without subagents (sequential)

Process the chapters of the step yourself, one after the other in the same turn, with the same prompt and the same rules: for each chapter run `prompt`, do what the text between the markers says (it names the files to read and to write, and the `check` to run), then `verify` it and go on with the next one. Never ask "shall I continue?": the work stops only at the end of the batch, when the user asks to stop, or when the environment ends it (then the next run resumes, see `references/resume.md`).

Your context grows with every chapter. If it is compacted, run `status` and, when `next` stops on the lock, `next --takeover`: the chapters done are not processed again.

## After each processing

Run `verify -w <work folder> -v <variant> <chapter>` and write to the user the line printed after `progress:`, in their language:

> c03 fatto, 3/5

`verify` checks the chapter again and its verdict is the one that counts. On a disk that does not survive the conversation (`status --no-persistent-disk`) it also updates the resume archive and prints its path in `resume_archive:`: that line is for you, the end-step message names the archive. Then follow the `next:` line of `verify`: more chapters of the step, `end-step` when the batch is over, or `next` after the last chapter.

**A failed chapter** gets one automatic retry:

- `progress: c07 failed, retrying`: write the line ("c07 fallito, riprovo"), run `prompt -w <work folder> -v <variant> c07 --retry` and start a new processing of the chapter with its text, verbatim (the defects of the failed attempt are at the end). Then `verify` it as usual. Meanwhile go on with the other chapters. If the user asked to stop, do not start the retry.
- `progress: c07 failed`: the retry failed too, or it was the retry chosen at confirmation 3. The chapter stays failed: write the line and go on with the other chapters. It waits for the next step or for confirmation 3.

## Batch and steps

- A **batch** is the most chapters processed before stopping on its own. The user asks for it ("5 chapters at a time") in the request, at confirmation 2 or when resuming. **Never propose one yourself.**
- Only chapters: a batch in other units becomes chapters. "About 20,000 words": `batch -w <work folder> -v <variant> --words 20000` (at confirmation 2: `estimate … --batch-words 20000`), which rounds up. "Half": half of the remaining chapters, rounded up.
- `batch -w <work folder> -v <variant> N` changes it, `batch … all` removes it. It holds for every next step until changed.
- Specific chapters ("only chapters 3 and 7") cannot be chosen: answer in one line that the chapters go in steps in the order of the split, or that the other chapters can be excluded from the split (and the result will be shorter).
- A batch that reaches the last chapter has no end of step: the work goes on to the final message.

## Stopping and resuming

- **The user asks to stop** ("stop", "basta per oggi", in any language): start no new processing, wait for the running ones (verify each), then run `end-step` and write the end-step message. Never abandon a running processing.
- **End of the batch**: `verify` says so; run `end-step` and write the end-step message.
- **"Continue"** in this conversation: run `next` (a new step). "Continue, 3 more chapters": `batch … 3`, then `next`.

`end-step -w <work folder> -v <variant>` removes the lock, empties the step and prints the data of the message; then run the `estimate` of its `next:` line for the remaining work.

**End-step message**, in this order, in the user's language:

1. chapters done out of the total and the title of the next chapter, from `done:` and `resume_from:` (the title as in the table of confirmation 1): "8/14 done; we restart from «…»";
2. the chapters failed in this step, in one line, from `failed_in_step:` (only when it is not `none`): they are processed again first in the next step;
3. the estimate of the remaining work: the `chapters:`, `words:`, `batch:` and `estimate:` lines of `estimate` (and `warning:`, `sequential:`, `steps:` when printed), translated, with the numbers as printed: only the decimal separator and the date follow the user's language;
4. how to resume: "run the skill again on the same document, or write 'continue' in this conversation", with the batch in force (`batch:` of `end-step`) and how to change it, in words ("all", "continue, 3 more chapters"), never as a command;
5. on a disk that does not survive the conversation (`end-step` prints `resume_archive:`): "download `<the file name of resume_archive:>` and upload it again with the document in a new conversation", without the path of the work folder;
6. otherwise, on a local disk: the date when the work folder will be deleted (`cleanup:`, 30 days without activity) and where to read the chapters done (`processed:`, `cNN.html` files that open in a browser);
7. after an autonomous run (`status --auto`), the choices made in place of the user: one line for each `auto_choice:` (confirmations accepted, the result language inferred, a name with a suffix, the warning of the estimate, a resume without asking, work files rebuilt) and for each `announced_install:`. `end-step` prints each choice once and forgets it; the next message does not repeat it. The step ends the autonomous request: "continue" in this conversation is not autonomous, unless the user asks again.

Write it in the same reply as the progress line of the last chapter. The `lock:` and `step:` lines are for you, not for the user, and so are the `announced_install:` lines outside an autonomous run: the installations were announced when they happened, so do not repeat them (`end-step` prints each once and forgets it).

> 2/5 fatti; si riparte da «2. Configuration: the basics».
>
> Fallito in questo step: 3 «2. Configuration: the basics», che si rielabora per primo.
>
> Restano 3 capitoli su 5, 414 parole; prossimo step: 2 capitoli, 346 parole. Stima, nuovi tentativi esclusi, per il prossimo step (2 capitoli): 230–500k token letti (in gran parte ripetuti a ogni turno) e 770–1,7k generati, 2 elaborazioni; per tutti i 3 restanti: 380–820k token letti e 930–2,0k generati, 3 elaborazioni; al massimo 5 in parallelo.
>
> Per riprendere rilancia la skill sullo stesso documento, oppure scrivi "continua" qui: si va avanti a lotti di 2 capitoli ("tutti" per toglierlo, oppure "continua, altri 3 capitoli").
>
> La cartella di lavoro resta fino al 2 gennaio 2027 (30 giorni senza attività); i capitoli fatti sono in `…/variants/full-it/processed/` (file `cNN.html`, si aprono nel browser).

The warnings of the chapters are not in this message: they go in the final message. Confirmation 3 never opens at the end of a step.

## End of the execution

After the last chapter, run `next -w <work folder> -v <variant>` again. It removes the lock and:

- `phase: executing` and `chapters: none left`: every chapter is done (or inserted in the source language); its `next:` line leads to `references/finish.md`;
- `phase: failed_pending` (with `chapters: none left to distribute`): some chapters failed; show confirmation 3.

## Confirmation 3: failed chapters

Only at the end of the whole execution, and only when `next` or `failed` prints `failed:` lines. One message, in the user's language, with in this order:

1. the failed chapters, one per line, from the `failed:` lines: the number of the chapter (`c03` → 3), its title and the short reason, translated literally. "the processing reported failed" means the processing gave up without a defect to name: say that the processing did not succeed. The `keep_original:` lines follow as a reminder of the chapters already going in the source language;
2. the three choices:
   - (a) try again;
   - (b) insert the chapter in the language of the source document (name it: "in English"), with a visible warning in the result document;
   - (c) stop without generating the result document.

> Due capitoli non sono riusciti:
> - 3 «2. Configuration: the basics»: tabella n. 1: 3 righe invece di 4
> - 5 «Notes & Sources»: l'elaborazione non è riuscita
>
> Posso (a) riprovare, (b) inserirli in inglese con un avviso visibile nel documento, oppure (c) interrompere senza generare il documento. Rispondi per tutti ("b") o per capitolo ("riprova 3, b per 5").
>
> Rispondi qui, oppure rilancia la skill sullo stesso documento con la tua risposta.

On a disk that does not survive the conversation (`next` or `failed` prints `resume_archive:`), add one line before the generic one: the user can download `<the file name of resume_archive:>` and answer in a new conversation by uploading it with the document.

The user answers for all or chapter by chapter. Run `failed -w <work folder> -v <variant>` with the choices; a chapter is its number (`3`) or its id (`c03`):

- "a" for some chapters → `--retry 3 5`; "b" → `--keep-original 3 5`; both can go in one command (`--retry 3 --keep-original 5`). A chapter left without a choice keeps waiting.
- "c", and also "stop" or "lascia perdere" at this point → `--abort`, alone. Say in one line that the result document is not generated, and that running the skill again on the same document shows this question again: the work folder, the chapters done and the choices (b) already given stay.
- With a `--retry`, write nothing more: follow `next:` to `next`. The chosen chapters are processed again, each with `prompt … --retry` and one attempt only, with the usual progress lines. A chapter that fails again comes back to confirmation 3.
- Without a `--retry`, `failed` prints the chapters still without a choice: show confirmation 3 again for them. When every failed chapter has (b), `next:` leads to the finish.
- `failed -w <work folder> -v <variant>` without options registers nothing and prints confirmation 3 again.
- After the first confirmation 3, `next` processes only the chapters with (a); the others wait for the next confirmation 3.

**Autonomous run** (`status --auto`): confirmation 3 is not shown. The `next:` line runs `failed -w <work folder> -v <variant> --auto`: every failed chapter without a choice goes in the language of the source with a visible warning (choice b), and the final message lists them among the choices made in place of the user. `--auto` goes alone. Without a new request of autonomy, confirmation 3 is asked as usual, even after an autonomous step.

The result document is never generated with a failed chapter without a choice.
