# Previous runs, resume, start again

`status` is the only point of resume: at the start and after a compaction. It never stops on a lock. Read this file when its `next:` line sends you here.

## What `status` prints

- `cleanup:` work folders of other documents untouched for 30 days, already deleted. When it is not `none`, say so in one line ("I deleted the work files of 2 documents unused for more than 30 days"). The work folder of this document is never deleted by `status`.
- `new_work_folder: yes`: there is no previous run of this document in the cache.
- `variant <id>:` every variant with its phase, mode and language, chapters done, format, batch, and `result` once generated. A variant `made with another split: ignored` was made before the split or the language of the document changed: it is treated as if it did not exist. When the request is about it, say so in one line ("the Italian translation made with the old split is not reused").
- `resume:` the incomplete variant to propose (the one touched last), and `waiting_for:` the confirmation it waits for, if any.
- `lock:` the locks with their age. A recent lock is not a reason to stop here: `next` and `extract` stop on it.

## Runs that cannot be resumed

`status` answers `STOP` when the work was started with another **major** version of the skill, or extracted with another extraction tool than the one this environment would use (`archive --unpack` also with another version of pandoc). One message, with the reason in the user's words, before any other work, proposing to start again:

> Il lavoro su questo documento è stato iniziato con la versione 1 della skill e non si può riprendere con questa versione. Ricomincio da capo? I documenti già generati restano dove sono.
>
> Rispondi qui, oppure rilancia la skill sullo stesso documento con la tua risposta.

On "yes": `clean -w <work folder> --all`, then `status` again. A different minor or patch version resumes normally.

## The resume proposal

When `resume:` names a variant that does not wait for a confirmation, and the request is about that variant or does not name one ("translate this document"), ask once, in one message, with in this order:

1. mode and language;
2. chapters done out of the total;
3. where it stopped;
4. the batch, if there is one;
5. the question "resume or start again?", proposing to resume.

> Trovato un lavoro interrotto: traduzione integrale in italiano, 8/14 capitoli, fermo all'esecuzione. Riprendo con i prossimi 5 capitoli o ricomincio?
>
> Rispondi qui, oppure rilancia la skill sullo stesso documento con la tua risposta.

Do not ask when this conversation was already working on that variant (for example after a compaction), or when the request already says to resume ("continue the translation") or to start again: act on it. A request for another variant (another language, a summary instead of a translation) is not about the interrupted one: go to "A new variant on a confirmed split" below; the interrupted variant stays, and a later run proposes it again.

Dates go in the user's language ("4 dicembre 2026" for `2026-12-04`).

The answer:

- **resume**: follow the steps after "To resume" in the `next:` line of `status`. If the user changes the batch ("resume, 3 at a time", "all the rest"), first run `batch -w <work folder> -v <variant> 3` or `… all`.
- **start again**: `clean -w <work folder> -v <variant>`, then `status` again: the extraction and the confirmed split stay, so the next step is the new variant without confirmation 1 (below). `clean --all` only if the user asks to delete everything.

When resuming the execution, the chapters done are not processed again; a chapter without its report and the failed ones are processed again, failed ones first.

## Autonomous run

With `status --auto` (the user asked for no confirmations, see `SKILL.md`) there is no resume proposal: a previous run is always resumed, and the `next:` line says so. `status` records the resume for the end-step or final message (once: a `status --auto` after a compaction does not record it again). A confirmation that waits is accepted like the others: confirmation 1 through `split` and `confirm-split --auto`, confirmation 2 through `confirm-plan --auto`, confirmation 3 through `failed --auto`. A run that cannot be resumed (another major version or extraction tool) still stops and proposes to start again: never `clean` on your own.

**Work files that expired** in an autonomous run: rebuild them without asking and go on. Run `status --auto --rebuilt` once (it records the rebuild for the messages), then follow its `next:` line from the extraction; confirmation 1 and 2 are accepted again without showing them.

## A resume archive uploaded with the document

On a disk that does not survive the conversation (`status --no-persistent-disk`) the skill keeps the resume archive `<result name>-resume.zip`, updated after every chapter, and the end-step message asks the user to download it. When the user gives it back with the document (in a new conversation, in a new environment):

1. Run `status --source <document>` with the `--out-dir` and `--no-persistent-disk` of this conversation, never those of the old one. While the cache has no confirmed split for this document, its `next:` line says to unpack the archive before anything else.
2. Do the installations of that `next:` line first, each announced in one line as usual (none if the user asked you not to install anything): the document is extracted again with the pandoc it was extracted with, usually that of the pandoc group. Then run `archive --unpack <archive> --source <document>` in place of the `extract` of that line. Add `--reduced` if the user asked you not to install anything. Give it the longest timeout of your shell tool, as for `extract`. It checks that the archive belongs to this document, unpacks it into the work folder and extracts the document again for its images. The download area and the disk stay those of this `status`.
3. Run `status` again and follow its `next:` line: the resume proposal above, unless the request already says to resume. The chapters in the archive are not processed again.

`missing_media:` lists images that the new extraction did not give back: tell the user in one line that they will be missing from the result.

The `STOP`s of `archive --unpack`, each in one message:

- the archive belongs to another document, is not a resume archive, or does not exist: say so and ask for the right file, or go on without it (`status` and its `next:` line);
- another major version or another extraction tool: as in "Runs that cannot be resumed";
- another version of pandoc than the one the document was extracted with (the chapters would not match): when the pandoc group has that version and is not installed, the `next:` line installs it (announced in one line) and runs `archive --unpack` again. If the user asked you not to install anything, or the installation fails, the run cannot be resumed: as in "Runs that cannot be resumed", the archive is not used;
- "the cache already holds the work on this document": the work in the cache is used and the archive is not needed. Follow the `next:` line;
- a recent lock of the root: if this conversation ran `extract` before it saw the archive, run the same command with `--takeover`;
- "the archive is unpacked, but the extraction stopped": the archive is in place. Do what the `next:` line says (for example install the pdf group, then `extract`), then run `status`.

## A confirmation that waits (a run stopped on a question)

`waiting_for: confirmation 1|2|3`: the previous run stopped on that question, for example a headless run (`claude -p`) whose output was the question. The new request of the user is the answer:

- it answers the question (an "ok", corrections, a choice for the failed chapters): take it as the answer and go on as the confirmation's reference file says;
  - confirmation 1: run `split` (it never stops on the lock of the root, nor does `confirm-split`) with the corrections of the answer, or without operations. If the answer also confirms ("ok", "then go on"), run `confirm-split` with the `split-hash:` just printed: mode and result language from the request, the language of the document from the `sample:` of that `split`. With corrections only, show the whole new table: that is the new question;
  - confirmation 2: the corrections through `lexicon` or the plan, then `confirm-plan`;
  - confirmation 3: `failed` with the choices;
- it answers nothing ("translate this document"): present the same question again, after one line on the interrupted work (from `resume:`; for confirmation 1, that the split was waiting for confirmation), with the reference file of that confirmation. After `failed --abort`, confirmation 3 is shown again like this.

## A new variant on a confirmed split

The split is confirmed and the request asks for a variant not listed (another language, a summary, or a variant started again): do not show confirmation 1. Write one line, then go on:

> Uso la suddivisione confermata il 3 dicembre 2026 (lingua del documento: inglese); rispondi "rivedi" per cambiarla.

Run `split -w <work folder>` without operations, then `confirm-split` with the mode and the languages of the request, `--source-lang` as registered (`confirmed_split:`) and the `split-hash:` just printed. The cut is not done again: same chapters, same ids. If the variant already exists with the same split, `confirm-split` does not create it again and its `next:` resumes it from its phase.

## A completed variant

A variant in phase `generated` (with its `result`) that the request asks again: if it asks for it in another format, or with another title, page or notice ("rifallo in EPUB"), go straight to the regeneration of `references/plan.md`: confirmation 1 and the lexicon are skipped, nothing is processed again. Otherwise tell the user where its result document is.

**"Rivedi"**: show confirmation 1 as `references/split.md` says, from `split` without operations. A corrected language of the document goes to `confirm-split --source-lang`: the chapters are cut again with the same ids and the new language, and the variants made with the old language are ignored.

## Work files that expired

`new_work_folder: yes` (or `extracted: no`) while this conversation had already shown a confirmation for this document: the work files expired between two confirmations (for example the container was recycled). If the source document is still there:

1. run `extract` (after the installation, if `status` asks for it), then `split` without operations and the corrections the user gave in this conversation: one `split` per round of corrections, in the same order, since the numbers refer to the table of that round;
2. waiting for confirmation 1: show the whole table again;
3. waiting for confirmation 2: if the `split-hash:` is the one of the table the user confirmed, run `confirm-split` as before, then the preparation (lexicon with the user's corrections, phrases, feasibility, estimate); if it differs, show confirmation 1 again. The lexicon is chosen again by a subagent, then the corrections the user gave to it are applied again;
4. present **the same confirmation again**, with the line: "the work files expired, I rebuilt them from the document: check and confirm".

Never go on from a rebuild the user has not confirmed, except in an autonomous run ("Autonomous run" above). Without the source document, ask the user to upload it again.

## Start again, delete the intermediate files

- "Start again" a variant: `clean -w <work folder> -v <variant>`.
- "Delete the intermediate files", at any moment: `clean -w <work folder> --all`. It deletes the whole work folder of the document; the result documents, the installed tools and the fonts stay.
- `clean` stops on a recent lock (another conversation is working on the document): tell the user, nothing was deleted.
