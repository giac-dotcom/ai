---
name: document-translator
description: Translate a whole document (PDF, DOCX, EPUB, HTML, Markdown) into another language, or write an extended summary that keeps its structure, and produce the result as PDF, EPUB, DOCX, HTML or Markdown. Use when the user asks to translate or summarize a book, manual, paper or other long document, or to convert it to another format in another language.
license: MIT
compatibility: Requires Python 3.10+ and the ability to run scripts. Downloads tools on first use (about 150–650 MB depending on source and result formats), which needs internet access.
metadata:
  version: "1.0.0"
---

# Document Translator

## First rule: status, then the `next:` line

At the start, and every time you do not remember where you are or your context was compacted, run:

```
python3 <skill folder>/scripts/dt.py status --source <path of the source document> [--out-dir <download folder>] [--no-persistent-disk] [--auto]
```

and do what its `next:` line says (the three options: see "Rules that always hold"; give them to every `status`). Trust `status`, not your memory or a summary of the conversation.

If `extract` or `next` then stops on a recent lock and this conversation was already working on this document (for example after a compaction), run the same command again with `--takeover`. Otherwise another conversation is working on it: tell the user and stop.

`<skill folder>` is the folder of this `SKILL.md`; `status` prints it as `skill:` and prints the work folder as `work_folder:`. Every other command takes `-w <work folder>`, most also `-v <variant>`. When a `next:` line says "run X", run `python3 <skill folder>/scripts/dt.py X`.

Every command prints `OK`, `STOP` or `ERROR` on its first line and `next: …` on its last line.

- `OK`: go on as `next:` says.
- `STOP`: explain the `reason:` to the user in one message, in their language, and do what `next:` says.
- `ERROR`: a wrong command (fix it) or an internal error (tell the user and stop).

## Python

The skill needs `python3` 3.10 or newer. If you cannot run `python3`, or `dt.py` says the version is too old, tell the user in one message what is missing and stop. There is no way to use the skill without running scripts.

## Rules that always hold

- **State**: `state.json` files are written only by the scripts. Never edit them by hand, and never edit the split or the lexicon by hand: changes go through the commands.
- **Language of your messages**: the language the user writes in, table headings included. Never the result language, unless they are the same.
- **Mode, from the request**: "summarize", "summary", "riassumi" and the like (in any language) → summary; otherwise full translation.
- **Defaults are shown, never asked**: full translation; in a summary, the level `extended` and the result language equal to the language of the document; the result format equal to the source format; Chinese is Simplified Chinese. Show them in the plan summary with "(default)"; the user changes them there. The user names a level with its English value: `extended` (about 75%), `reduced` (50%), `brief` (30%).
- **The only input without a default** is the result language of a full translation. Ask for it at confirmation 1, proposing it when the request lets you infer it ("for my Italian colleagues" → Italian).
- **Never overwrite** a file of the user: on a conflict the name gets `-2`, `-3`, … The scripts propose these names; show them.
- **Stopping**: when the user asks to stop during the execution ("stop", "basta per oggi", in any language), start no new processing, wait for the running ones, then run `end-step` (`references/execution.md`).
- **Batch**: only when the user asks for one ("5 chapters at a time"); never propose one.
- **Autonomous run**: only when the user asks for it explicitly ("without confirmations", "senza conferme" or the like), and only for the request that asks for it; never try to detect by yourself whether anyone answers (a headless run without that request stops on its first question). Pass `--auto` to every `status` of that request, also after a compaction; the `next:` lines then accept each confirmation without showing it (`--auto`), and the end-step or final message lists the choices made in place of the user (`auto_choice:` lines). A result language not named by the user is a language the request names indirectly ("for my German colleagues" → German), otherwise the language the request is written in. A later message of the user in this conversation (an answer to the question the autonomous run stopped on, "continue") is not autonomous unless it asks again: run `status` without `--auto`.
- **Confirmations**: only the main thread asks the user anything, before it hands out the work, and only at the confirmations of `references/split.md`, `references/plan.md` and, when chapters failed, `references/execution.md` (confirmation 3), plus the resume proposal and the proposal to start again of `references/resume.md`. Ask nothing else. Subagents never ask the user anything.
- **Form of a question**: a text message that ends your turn. Use a native question tool (such as `AskUserQuestion`) only for closed choices like a/b/c, and only if you have one. End every question with one generic line, in the user's language: "Answer here, or run the skill again on the same document with your answer." The state is saved before every question: a run that stops on it (a headless run) resumes from the answer.
- **Subagents**: if you can start subagents, process the chapters with them, at most 5 at a time, choose the lexicon with one, and harmonize the chapters with them at the finish. Otherwise do it yourself: the chapters one after the other, with the same prompt.
- **Installations**: announce them in one line without asking (size, license, folder: `status` prints them), then install; one attempt per group in a conversation. If the user asked you not to install anything ("install nothing" or the like), install nothing: `references/split.md` says what the skill does without each group.
- **Persistent disk**: decide yourself whether your disk survives this conversation (a sandbox recycled after the conversation does not). If it does not, pass `--no-persistent-disk` to `status`: the skill keeps a resume archive (`<result name>-resume.zip`) that the user downloads and uploads again with the document in a new conversation.
- **Download area**: if your platform has a folder from which the user downloads the files you write, pass it to `status` with `--out-dir <folder>`; the result document and the resume archive go there. Take it from your own context, never guess it.
- **Long commands** (`install`, `extract` of a long PDF, `feasibility --format pdf`, which may download fonts): run them with the longest timeout your shell tool allows, or in the background. On Claude Code a foreground command stops after 2 minutes unless you ask for more (10 at most).
- Never rewrite the source document to normalize it, and never infer the structure of the document by reading its text: the scripts do it.

## Phases and instructions

Read the file of `references/` for the phase you enter, when you enter it:

| Phase | What happens | Read |
|---|---|---|
| start with a previous run of the document (`resume:` or `waiting_for:` of `status`, a `cleanup:` other than `none`), a resume archive uploaded with the document, a variant on a split already confirmed, work files that expired (`new_work_folder:` after a confirmation already shown in this conversation), start again, delete the intermediate files | `status`, `archive --unpack`, `batch`, `clean` | `references/resume.md` |
| start, extraction, confirmation 1 and the corrections of the split | `status`, `install`, `extract`, `split`, `confirm-split` | `references/split.md` |
| preparation, confirmation 2, the corrections of the lexicon and the changes at confirmation 2; regeneration of a completed variant in another format | `lexicon-candidates`, lexicon chosen by a subagent, `lexicon`, phrases of the result document, `feasibility`, `estimate`, `confirm-split --replace`, `confirm-plan` | `references/plan.md`; the subagent that chooses the lexicon (or you, without subagents): `references/lexicon-selection.md` |
| execution, steps and batch, end of a step, failed chapters and confirmation 3 | `next`, one subagent per chapter with `prompt`, `verify`, `end-step`, `batch`, `failed` | `references/execution.md` |
| finish | `harmonize` (subagents change the chapters in conflict), `assemble`, `generate`, final message | `references/finish.md`; the subagents that change the chapters (or you, without subagents): `references/harmonize-fix.md` |

The processing of a chapter (by a subagent or by you) follows `references/chapter-rules.md` and `references/mode-full.md` or `references/mode-summary.md`, which the prompt printed by `prompt` names.
