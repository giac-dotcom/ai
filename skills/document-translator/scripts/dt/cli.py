"""Commands of dt.py (§13.3, §13.4)."""

import argparse
import json
import sys
import traceback
from pathlib import Path

from . import auto, deps, languages, lock, pdfreduced
from .constants import (CHECK_LINES_MAX, CLEANUP_DAYS, MAX_SUBAGENTS, PAPERS, RESULT_FORMATS,
                        SKILL_VERSION, SOURCE_FINGERPRINT_CHARS, SUMMARY_LEVELS, cache_root,
                        skill_dir)
from .modes import MODES, describe, needs_lexicon
from .plan import COMPLETED
from .output import (EXIT_INTERNAL, EXIT_OK, EXIT_STOP, EXIT_USAGE, Out, Stop, UsageError,
                     render)
from .store import WorkFolder, sha256_file

# §3.7, §12.1: a completed variant in another format
REGENERATION_LINE = "no processing: only the file is generated again"

# §3.2: the result format is the format of the source unless the user asks for another
SOURCE_TO_RESULT_FORMAT = {"markdown": "md", "docx": "docx", "epub": "epub", "html": "html",
                           "pdf": "pdf"}


def install_typst_step(wf):
    """The installation of the typst group before a PDF feasibility (§3.6 point 3), with
    its exception: the scripts cannot know that the user asked to install nothing
    (§3.4; ticket 53, F44)."""
    return (f"install typst -w {wf.path} (tell the user in one line, without asking, that "
            f"you install the tools for the PDF: {deps.announcement('typst')}; if the user "
            "asked you not to install anything, skip it: feasibility then says that the PDF "
            "cannot be produced and proposes DOCX)")


def feasibility_step(wf, vid, fmt):
    """feasibility of the format; for the PDF the typst group first (§3.6 point 3)."""
    feas = _cmd(wf, "feasibility", "-v", vid, "--format", fmt)
    if fmt != "pdf":
        return feas
    # §3.2: it may download fonts for up to 8 minutes (§10.8)
    feas += " (with the longest timeout of your shell tool: it may download fonts)"
    if deps.typst_versions() is not None:
        return feas
    return f"{install_typst_step(wf)}, then {feas}"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message, "fix the command and run it again "
                                  "(python3 dt.py <command> --help lists the arguments)")


def _wf(args):
    wf = WorkFolder(args.w)
    wf.load_state()
    return wf


def _cmd(wf, *parts):
    return " ".join([parts[0], "-w", str(wf.path)] + [str(p) for p in parts[1:]])


def next_for_variant(wf, vid, st):
    """The step after the registered phase of a variant."""
    phase = st["phase"]
    if phase == "split_confirmed":
        root = wf.load_state()
        fmt = SOURCE_TO_RESULT_FORMAT.get(root.get("source_format"), "md")
        var = wf.variant(vid)
        lexicon = needs_lexicon(st, root.get("source_lang"))
        if lexicon and not var.lexicon.exists():
            if var.candidates.exists() and var.lexicon_draft.exists():
                return (f"run {_cmd(wf, 'lexicon', '-v', vid, '--import', var.lexicon_draft)}; "
                        f"if it stops, run {_cmd(wf, 'lexicon-candidates', '-v', vid)} and "
                        "follow its next: line")
            return (f"read references/plan.md, then run "
                    f"{_cmd(wf, 'lexicon-candidates', '-v', vid)}")
        if not var.strings_draft.exists():
            level = f" --level {st['level']}" if st["mode"] == "summary" else ""
            return (f"run split -w {wf.path}, then confirm-split -w {wf.path} --mode "
                    f"{st['mode']}{level} --lang {st['lang']} --source-lang "
                    f"{root.get('source_lang')} --split-hash <the split-hash just printed>: "
                    "it keeps the cut and prints the phrases to translate; then follow its "
                    "next: line")
        feas = (f"run {feasibility_step(wf, vid, fmt)} and "
                f"{estimate_cmd(wf, vid)}, then show ")
        if auto.active(root):
            return feas[:-len("show ")] + _confirmation_2(wf)
        if not lexicon:
            return feas + ("confirmation 2 (references/plan.md): the plan summary only, "
                           "there is no lexicon")
        return feas + ("confirmation 2 (references/plan.md): the lexicon table first, from "
                       f"{_cmd(wf, 'lexicon', '-v', vid, '--show', 'all')} if it is not in "
                       "your context")
    if phase == "failed_pending":
        from .execute import unresolved
        var, root = wf.variant(vid), wf.load_state()
        if not unresolved(var, root, st) and not st.get("aborted"):
            return finish_next(wf, vid)
        if auto.active(root):
            return (f"read references/execution.md, then run "
                    f"{_cmd(wf, 'failed', '-v', vid, '--auto')}: {AUTO_CONFIRMATION_3}")
        return (f"read references/execution.md, then run {_cmd(wf, 'failed', '-v', vid)} "
                "and show confirmation 3")
    if phase == "executing" and wf.variant(vid).harmonize_backup.is_dir():
        return (f"read references/finish.md, then run "
                f"{_cmd(wf, 'harmonize', '-v', vid, '--plan')}: it prints the fixes of the "
                "harmonization again")
    if phase in ("plan_confirmed", "executing"):
        return f"read references/execution.md, then run {_cmd(wf, 'next', '-v', vid)}"
    if phase == "harmonized":
        return f"run {_cmd(wf, 'assemble', '-v', vid)}"
    if phase == "assembled":
        return (f"run {_cmd(wf, 'generate', '-v', vid)}; if the user asks for another format, "
                f"title, page or notice instead, {_regeneration(wf, vid)}")
    if phase == "generated":
        result = st.get("result")
        if result and not Path(result).exists():
            # moved, deleted, or a new environment (ticket 53, F17)
            return (f"the result document {result} no longer exists: tell the user, and "
                    f"propose to generate it again in {st.get('format')} (or in another "
                    "format), without processing anything; after the user's ok "
                    f"{_regeneration(wf, vid)}")
        return (f"the result document is {result}; tell the user, whatever its format, "
                "unless the request names another format. If the user asks for it in "
                f"another format, or with another title, page or notice, "
                f"{_regeneration(wf, vid)}")
    return "tell the user that this phase is not handled by this version and stop"


AUTO_CONFIRMATION_3 = ("in this autonomous run (status --auto) confirmation 3 is not shown: "
                       "every failed chapter goes in the language of the source, with a "
                       "visible warning (choice b)")


def _regeneration(wf, vid):
    """The regeneration of a completed variant (§3.7, §4.4): for a PDF the typst group
    first, when it is not installed (ticket 53, F2, F35)."""
    typst = ("" if deps.typst_versions() is not None else
             f"for a PDF first run {install_typst_step(wf)}, then ")
    return (f"read references/plan.md (\"Regeneration\") and {typst}run "
            f"{_cmd(wf, 'feasibility', '-v', vid, '--format', '<format>')}: no processing")


def finish_next(wf, vid):
    var = wf.variant(vid)
    if var.harmonize_backup.is_dir():
        return (f"read references/finish.md, then run "
                f"{_cmd(wf, 'harmonize', '-v', vid, '--plan')}: it prints the fixes of the "
                "harmonization again")
    return f"read references/finish.md, then run {_cmd(wf, 'harmonize', '-v', vid, '--plan')}"


def estimate_cmd(wf, vid, batch=True):
    """The estimate of §3.6 point 4, with the strategy and the batch decided by the agent."""
    text = (f"{_cmd(wf, 'estimate', '-v', vid)} --parallel (if you can start subagents, "
            "otherwise --sequential)")
    if not batch:
        return text + " (the registered batch applies)"
    return text + (", with --batch N only if the user asked for a batch of N chapters "
                   "(--batch-words W for a batch of about W words)")


# -- commands

def _variant_line(var, st, ids, current):
    """A variant with its phase, parameters and progress (§3.3 point 2)."""
    done = sum(1 for c in ids if var.chapter_done(c))
    parts = [f"phase {st['phase']}", f"{describe(st)} into {languages.name(st['lang'])}",
             f"{done}/{len(ids)} chapters done"]
    if st.get("format"):
        parts.append(f"format {st['format']}")
    if st.get("batch"):
        parts.append(f"batch {_batch_text(st['batch'])}")
    if st["phase"] == "generated" and st.get("result"):
        parts.append(f"result {st['result']}" + ("" if Path(st["result"]).exists() else
                                                   " (no longer exists)"))
    if not current:
        parts.append("made with another split: ignored, as if it did not exist")
    return ", ".join(parts), done


def _confirmation_1_waiting(wf, state):
    """split.json shown at confirmation 1 and not confirmed: no confirmed split, or one
    other than the split now proposed (§3.13)."""
    from .cut import split_fingerprint
    from .store import read_json
    split = read_json(wf.split_json) if wf.split_json.exists() else None
    if not split:
        return False
    confirmed = (state.get("split") or {}).get("fingerprint")
    return confirmed != split_fingerprint(split, state.get("source_lang"))


def _resume_next(wf, vid, st, waiting, after):
    """The next: line of status for an incomplete variant (§3.3, §3.13)."""
    if waiting:
        return (f"read references/resume.md: variant {vid} waits for {waiting}. If the "
                "user's request answers it (a run stopped on that question), take the "
                "request as the answer; if this conversation was already working on it, go "
                "on; otherwise present it again, after one line on the interrupted work "
                f"(the resume: line). To get there: {after}")
    return (f"read references/resume.md: unless this conversation was already working on "
            f"{vid}, the request already says to resume or to start again, or it asks for "
            "another variant, show the resume proposal from the resume: line and stop. To "
            "resume (with "
            f"{_cmd(wf, 'batch', '-v', vid)} N|all first if the user changes the batch): "
            f"{after}. To start again: run {_cmd(wf, 'clean', '-v', vid)}, then status again")


def _resume_auto(wf, vid, waiting, after):
    """§3.12: in an autonomous run a previous run is always resumed, without the resume
    proposal; a confirmation that waits is accepted as the others."""
    answer = f", accepting {waiting} without showing it," if waiting else ""
    return (f"read references/resume.md: {auto.AUTO_NOTE}: resume variant {vid} without "
            f"asking{answer} (with {_cmd(wf, 'batch', '-v', vid)} N|all first if the request "
            f"changes the batch): {after}")


REBUILT_CHOICE = "the work files had expired: they were rebuilt from the source document"


def cmd_status(args, out):
    from . import resume
    from .execute import chapter_ids
    src = Path(args.source).expanduser().resolve()
    if not src.is_file():
        raise Stop(f"the source document does not exist: {src}",
                   "ask the user for the path of the document")
    area = None
    if args.out_dir:
        area = Path(args.out_dir).expanduser().resolve()
        if not area.is_dir() or not _writable(area):
            raise Stop(f"the download area {area} does not exist or is not writable",
                       "run status again with the folder from which the user downloads "
                       "files, or without --out-dir if there is none")
    if args.rebuilt and not args.auto:
        raise UsageError("--rebuilt goes only with --auto: the work files of an autonomous "
                         "run expired and were rebuilt")
    fp = sha256_file(src)[:SOURCE_FINGERPRINT_CHARS]
    wf = WorkFolder(cache_root() / fp)
    cleaned = resume.cleanup(keep=wf.path)  # §4.9, before anything else
    new = not wf.state_path.exists()
    state = {} if new else wf.load_state()
    if not new:
        # §3.3: never resumed, before anything is written
        resume.check_version(wf, state)
        resume.check_extractor(wf, state)
    wf.path.mkdir(parents=True, exist_ok=True)
    state.setdefault("fingerprint", fp)
    state.setdefault("skill_version", SKILL_VERSION)
    state["source_name"] = src.name
    # §4.3: the data of this session replace those of the previous one; the announced
    # installations stay
    session = state.setdefault("session", {})
    session["source"] = str(src)
    session.pop("out_dir", None)
    session.pop("no_persistent_disk", None)
    # §3.12: autonomy holds only for the invocation that asks for it; a status with --auto
    # after another one with --auto is the same invocation (a compaction)
    was_auto = bool(session.pop("auto", None))
    if area is not None:
        session["out_dir"] = str(area)
    if args.no_persistent_disk:
        session["no_persistent_disk"] = True
    if args.auto:
        session["auto"] = True
    if args.rebuilt:
        # §3.13: reported by the messages; moved into the variant by confirm-split --auto
        pending = [e for e in session.get("auto_pending", []) if e["key"] != "rebuilt"]
        session["auto_pending"] = pending + [{"key": "rebuilt", "text": REBUILT_CHOICE}]
    wf.save_state(state)

    out.kv("skill", skill_dir())
    out.kv("work_folder", wf.path)
    out.kv("source", src)
    out.kv("fingerprint", fp)
    if area is not None:
        out.kv("out_dir", f"{area} (result documents and resume archive go here)")
    if args.no_persistent_disk:
        out.kv("persistent_disk", "no: the resume archive is updated after every chapter")
    if args.auto:
        out.kv("autonomous", "yes: the confirmations are accepted without asking, for this "
                             "request only (§3.12)")
    out.kv("cleanup", f"{cleaned} work folder{'' if cleaned == 1 else 's'} of other documents "
                      f"untouched for more than {CLEANUP_DAYS} days deleted" if cleaned
           else "none")
    if new:
        out.kv("new_work_folder", "yes: no previous run of this document in the cache")
    out.kv("skill_version_of_run", state["skill_version"])
    ext = state.get("extractor")
    out.kv("extractor", f"{ext['name']} {ext['version']}" if ext else "-")
    extracted = bool(state.get("extracted") and wf.work_html.exists())
    out.kv("extracted", "yes" if extracted else "no")
    split = state.get("split")
    if split:
        out.kv("confirmed_split", f"{len(split['chapters'])} chapters, on {split['confirmed']}, "
                                  f"source language {state.get('source_lang')}")
    ids = chapter_ids(state)
    variants = wf.variants()
    incomplete, ignored, generated = [], [], []
    for var in variants:
        st = var.load_state()
        current = st.get("split_fingerprint") == (split or {}).get("fingerprint")
        text, done = _variant_line(var, st, ids, current)
        out.kv(f"variant {var.id}", text)
        if not current:
            ignored.append(var.id)
        elif st["phase"] == "generated":
            generated.append(var.id)
        else:
            incomplete.append((var, st, done))

    # locks with their age, without stopping (§3.3 point 3)
    if wf.lock.exists():
        out.kv("lock", f"root (extraction and confirmation 1), {lock.describe(wf.lock)}")
    for var in variants:
        if var.lock.exists():
            out.kv("lock", f"variant {var.id} (execution), {lock.describe(var.lock)}")
    if deps.deps_lock().exists():
        out.kv("lock", f"deps/ (installation of the tools of the skill), "
                       f"{lock.describe(deps.deps_lock())}")

    pending = resume.pick_pending(incomplete)
    conf1 = extracted and not pending and _confirmation_1_waiting(wf, state)
    if pending:
        var, st, done = pending
        where, waiting = resume.stopped_at(var, st, state)
        out.kv("resume", f"{var.id}: {describe(st)} into {languages.name(st['lang'])}, "
                         f"{done}/{len(ids)} chapters done, stopped at {where}"
                         + (f", batch {_batch_text(st['batch'])}" if st.get("batch") else ""))
        if waiting:
            out.kv("waiting_for", waiting)
        if args.auto and not was_auto:
            # §3.12: a previous run is always resumed, and the messages say so
            auto.record(st, "resume", f"the interrupted work was resumed without asking: "
                                      f"{describe(st)} into {languages.name(st['lang'])}, "
                                      f"{done}/{len(ids)} chapters done, stopped at {where}")
            var.save_state(st)
    elif conf1:
        out.kv("waiting_for", "confirmation 1")
    if ignored:
        out.kv("ignored", " ".join(ignored) + " (made with another split: say so to the user "
                                              "in one line if the request is about them)")

    rest = _status_next(wf, state, new, extracted, pending, conf1, split, generated,
                        args.auto)
    say = out.next
    registered = (state.get("extractor") or {}).get("name")
    pdf_install = (src.suffix.lower() == ".pdf" and not extracted and not deps.pdf_ready()
                   and not state.get("pdf_install_failed") and registered != pdfreduced.NAME)
    if not split:
        # §3.3 point 6: a resume archive given with the document replaces the extraction
        say = _with_archive_hint(out.next, src,
                                 installs=pdf_install or not deps.pandoc_ready())
    if pdf_install and state.get("pdf_unreadable"):
        # the document already stopped: the PDF cannot be read here without the pdf
        # group, and the user asked to install nothing (ticket 53, F33)
        out.kv("install", _install_line("pdf"))
        out.kv("stopped_before", "this PDF cannot be read here without the PDF tools: the "
                                 "reduced extraction has no pypdf and pdfplumber")
        say("unless the user now allows the installation of the PDF tools, tell the user "
            "again in one message that this PDF cannot be read here without them (size and "
            "license from the install: line), end with the generic line of every question "
            "and stop. If the user allows it: " + _install_step("pdf", wf.path,
                                                                "the tools for PDFs"))
    elif pdf_install:
        # §3.4: the pdf group first, then pandoc; "install nothing" → the reduced
        # extraction (§5.3, §11.3), but only with a pandoc: without one the skill stops
        # before the extraction, for any source
        out.kv("install", _install_line("pdf"))
        nothing = (f"run extract -w {wf.path} --reduced instead (the reduced extraction)"
                   if deps.pandoc() else NO_PANDOC_MESSAGE)
        say(_install_step("pdf", wf.path, "the tools for PDFs") + " If the user asked "
            f"you not to install anything, do not install: {nothing}")
    elif not deps.pandoc_ready():
        # §11.3: the pandoc group for every source; without it a pandoc 3.1 or newer of
        # the system, never for the PDF; without any pandoc the skill stops
        out.kv("install", _install_line("pandoc"))
        fallback = deps.pandoc()
        if fallback:
            skip = ("If install pandoc was already tried in this conversation (it failed) or "
                    "the user asked you not to install anything, do not install: the skill "
                    f"uses the pandoc of the system ({fallback.version}, not tested with the "
                    f"skill, never for a PDF result); go on: {rest}")
        else:
            skip = f"If the user asked you not to install anything: {NO_PANDOC_MESSAGE}"
        say(_install_step("pandoc", wf.path, "pandoc") + " " + skip)
    else:
        say(rest)


def _writable(folder):
    from .plan import writable
    return writable(folder)


def _with_archive_hint(next_fn, src, installs=False):
    """The next: of status prefixed with the resume archive (§3.3 point 6). The
    installations come first: the archive is extracted again with the pandoc of the run,
    which may be that of the group (ticket 53, F49)."""
    def hint(step):
        if installs:
            first = ("first the installations of this line (each announced in one line; "
                     "none if the user asked you not to install anything), then "
                     f"archive --unpack <the archive> --source {src} in place of extract")
        else:
            first = f"run archive --unpack <the archive> --source {src} before anything else"
        next_fn(f"if the user gave a resume archive of this document "
                f"(<result name>-resume.zip) with it, read references/resume.md: {first}; "
                f"otherwise: {step}")
    return hint


NO_PANDOC_MESSAGE = ("tell the user in one message that the skill needs pandoc (its pandoc "
                     "group, or a pandoc 3.1 or newer on the PATH) and that there is none "
                     "here, then stop")


def _install_line(group):
    """The install: line of status: the announcement, or why nothing can install."""
    if deps.installer() is None:
        return (f"{deps.announcement(group)}; it cannot be installed here: neither pip nor uv "
                "is available")
    return deps.announcement(group)


def _install_step(group, where, what):
    """The start of a next: line that installs a group (§3.4, §11.4, §11.5)."""
    if deps.installer() is None:
        return (f"do not announce an installation: neither pip nor uv is here. Run install "
                f"{group} -w {where} and follow its next: line (it says what the skill does "
                "without it).")
    return (f"tell the user in one line, without asking, that you install {what} "
            f"({deps.announcement(group)}): once only, the next runs start at once; then run "
            f"install {group} -w {where} (it can take a few minutes: give it the longest "
            "timeout of your shell tool, or run it in the background) and follow its next: "
            "line.")


def _status_next(wf, state, new, extracted, pending, conf1, split, generated, autonomous):
    """The next: line of status once the dependency groups are there."""
    if not extracted:
        if new and autonomous:
            # §3.12, §3.13: rebuilt without asking, and said in the messages
            return (f"run extract -w {wf.path}; if this conversation was already working on "
                    "this document, its work files expired: in this autonomous run rebuild "
                    "them without asking (references/resume.md) and first run this status "
                    "again adding --rebuilt, so the messages say so")
        return (f"run extract -w {wf.path}"
                + ("; if this conversation had already shown a confirmation for this "
                   "document, its work files expired: read references/resume.md first"
                   if new else ""))
    if pending:
        from . import resume
        var, st, _done = pending
        waiting = resume.stopped_at(var, st, state)[1]
        if autonomous:
            return _resume_auto(wf, var.id, waiting, next_for_variant(wf, var.id, st))
        return _resume_next(wf, var.id, st, waiting, next_for_variant(wf, var.id, st))
    if conf1 and autonomous:
        return (f"read references/resume.md: confirmation 1 waits; {auto.AUTO_NOTE}: run "
                f"split -w {wf.path} (with the corrections of the request, if it gives any) "
                "and follow its next: line, which confirms the split without showing it")
    if conf1:
        return (f"read references/resume.md and references/split.md: confirmation 1 waits. "
                "If the user's request answers it (a run stopped on that question), run "
                f"split -w {wf.path} with the corrections of the request (or without "
                "operations); if the request also confirms, run confirm-split with the "
                "split-hash just printed, otherwise show the whole new table. If it answers "
                "nothing, run split without operations and show confirmation 1 again")
    if split:
        gone = [v for v in generated if not _result_exists(wf, v)]
        done = (f"; for a variant already generated ({' '.join(generated)}) tell the user "
                "where its result document is"
                + (f" (that of {' '.join(gone)} no longer exists: say so and propose to "
                   "generate it again, without processing anything)" if gone else "")
                + ", or, for it in another format (or with another "
                f"title, page or notice), {_regeneration(wf, '<variant>')}" if generated
                else "")
        flag = " --auto" if autonomous else ""
        return (f"read references/resume.md: the split is confirmed. For a variant not "
                f"listed above, skip confirmation 1 with the line on the split confirmed "
                f"on {split['confirmed']}, then run split -w {wf.path} without operations "
                f"and confirm-split -w {wf.path}{flag} --mode full|summary [--level L] --lang "
                f"<result> --source-lang {state.get('source_lang')} --split-hash <the "
                f"split-hash just printed>{done}")
    return f"read references/split.md, then run split -w {wf.path}"


def _result_exists(wf, vid):
    result = wf.variant(vid).load_state().get("result")
    return bool(result) and Path(result).exists()


def _install_wf(args):
    """(path of -w or a placeholder, WorkFolder with a root state or None)."""
    if not args.w:
        return "<the work folder printed by status>", None
    path = Path(args.w).resolve()
    return path, (WorkFolder(path) if (path / "state.json").exists() else None)


def _after_pandoc(args, tried=False):
    """The step after the pandoc group (installed, already there, or its fallback): the
    extraction, or for a document already extracted the next: line of status."""
    where, work = _install_wf(args)
    state = work.load_state() if work else {}
    if state.get("extracted"):
        source = (state.get("session") or {}).get("source") or "<the source document>"
        if auto.active(state):
            source += " --auto"
        return (f"run status --source {source} and follow its next: line"
                + (" (it announces install pandoc again: skip it, it was tried)" if tried
                   else ""))
    return f"run extract -w {where}"


def _record_installation(args, group):
    """§4.3: the installation goes in the root state, reported and emptied by the first
    end-step or generate that follows."""
    _where, work = _install_wf(args)
    if work is None:
        return
    state = work.load_state()
    state.setdefault("session", {}).setdefault("installations", []).append(
        deps.announcement(group))
    work.save_state(state)


def _pdf_install_failed(args, stop):
    """§11.3: a failed install pdf goes to the reduced extraction when pypdf and pdfplumber
    import; otherwise one STOP with both reasons, before the extraction (§3.4)."""
    if deps.reduced_versions() is None:
        reason = (f"{stop.reason}; and the skill cannot read a PDF without it here: "
                  f"{deps.no_pdf_library()}")
        if isinstance(stop, deps.NoInstaller):  # §11.5: what is missing, one command
            raise Stop(reason, "tell the user in one message that this PDF cannot be read "
                               "here because nothing can install the PDF tools, and give the "
                               f"one command that fixes it: {stop.command}; then stop")
        raise Stop(reason, "tell the user in one message that this PDF cannot be read here "
                           "because the PDF tools could not be installed, then stop")
    where, work = _install_wf(args)
    if work is not None:
        state = work.load_state()
        state["pdf_install_failed"] = stop.reason
        work.save_state(state)
    then = (f"run install pandoc -w {where} (announced in one line) and follow its next: "
            f"line, using extract -w {where} --reduced for the extraction"
            if not deps.pandoc_ready() else f"run extract -w {where} --reduced")
    raise Stop(f"{stop.reason}; the PDF is read with the reduced extraction (pypdf and "
               "pdfplumber): internal headings, lists and notes are not recognized",
               "tell the user in one line that the PDF tools could not be installed and that "
               "the PDF is read with the reduced extraction, without waiting for an answer; "
               f"do not run install pdf again in this conversation; then {then}")


def _pandoc_install_failed(args, stop):
    """§11.3: a failed install pandoc goes to a pandoc 3.1 or newer of the system, for
    everything but the PDF; without one the skill stops before the extraction (§3.4);
    without pip and uv the message gives the one command (§11.5)."""
    deps.forget()
    fallback = deps.pandoc()
    if fallback is not None and fallback.system:
        raise Stop(f"{stop.reason}; the skill uses the pandoc of the system, "
                   f"{fallback.version} ({fallback.path}): not tested with the skill, and "
                   "never for a PDF result",
                   "tell the user in one line that pandoc could not be installed and that the "
                   "skill uses the pandoc of the system, without waiting for an answer; do "
                   "not run install pandoc again in this conversation; then "
                   + _after_pandoc(args, tried=True))
    if isinstance(stop, deps.NoInstaller):
        raise Stop(f"{deps.no_pandoc()}; and {stop.reason}",
                   "tell the user in one message that the skill needs pandoc and that "
                   "nothing can install it here, and give the one command that fixes it: "
                   f"{stop.command}; then stop")
    raise Stop(f"{stop.reason}; {deps.no_pandoc()}", NO_PANDOC_MESSAGE)


def _typst_install_failed(args, stop):
    """§11.3: without typst the PDF cannot be produced; feasibility says so and proposes
    DOCX, then HTML (§10.7)."""
    where, _work = _install_wf(args)
    raise Stop(f"{stop.reason}; the PDF cannot be produced here",
               "tell the user in one line that the tools for the PDF could not be "
               "installed, without waiting for an answer; do not run install typst again in "
               f"this conversation; then run feasibility -w {where} -v <the variant> --format "
               "pdf: it says that the PDF cannot be produced and proposes DOCX, then HTML")


INSTALL_FAILED = {"pdf": _pdf_install_failed, "pandoc": _pandoc_install_failed,
                  "typst": _typst_install_failed}


def cmd_install(args, out):
    try:
        facts = deps.install(args.group, takeover=args.takeover)
    except deps.Locked:
        raise  # another conversation is installing: nothing failed (§4.6)
    except Stop as stop:
        INSTALL_FAILED[args.group](args, stop)
    out.kv("group", args.group)
    out.kv("folder", deps.group_dir(args.group))
    out.kv("installed", facts["installed"])
    if facts.get("with"):
        out.kv("installer", facts["with"])
    for name in facts.get("rotated", []):
        out.kv("removed_old", f"{deps.deps_root() / name} (another version of the "
                              "requirements, §11.4)")
    where, _work = _install_wf(args)
    if args.group == "typst":
        versions = deps.typst_versions()
        if versions is None:
            _typst_install_failed(args, Stop(f"the typst group is installed but "
                                             f"{deps.typst_missing()}", ""))
        out.kv("typst", versions[0])
        out.kv("fonttools", versions[1])
        nxt = (f"run feasibility -w {where} -v <the variant> --format pdf (with the longest "
               "timeout of your shell tool: it may download fonts)")
    elif args.group == "pdf":
        versions = deps.pdf_versions()
        if versions is None:  # still a failed pdf group (§11.3)
            _pdf_install_failed(args, Stop("the pdf group is installed but pymupdf 2.x does "
                                           "not import", "tell the user and stop"))
        out.kv("pymupdf", versions[0])
        out.kv("pymupdf4llm", versions[1])
        nxt = (_install_step("pandoc", where, "pandoc") if not deps.pandoc_ready()
               else _after_pandoc(args))
    else:
        found = deps.pair_pandoc()
        if found is None:
            _pandoc_install_failed(args, Stop("the pandoc group is installed but its pandoc "
                                              f"{deps.PANDOC_VERSION} does not run", ""))
        out.kv("pandoc", f"{found.version} ({found.path})")
        nxt = _after_pandoc(args)
    if facts["installed"].startswith("yes"):
        _record_installation(args, args.group)
    out.next(nxt)


def cmd_extract(args, out):
    from .extract import extract
    wf = _wf(args)
    # the lock of the root is checked before anything is touched (§4.6)
    if lock.recent(wf.lock) and not args.takeover:
        raise Stop(lock.stop_reason("the extraction of this document", wf.lock),
                   lock.TAKEOVER.replace("the same command", "extract"))
    lock.write(wf.lock)
    try:
        facts = extract(wf, reduced=args.reduced)
    except deps.NoPdfReader:
        lock.release(wf.lock)
        # status remembers the stop, so it does not lead to it again (ticket 53, F33)
        state = wf.load_state()
        state["pdf_unreadable"] = True
        wf.save_state(state)
        raise
    except BaseException:
        lock.release(wf.lock)  # taken by this call: nothing is being extracted now
        raise
    out.kv("extractor", facts["extractor"])
    if facts.get("pandoc") is not None and facts["pandoc"].system:
        out.kv("system_pandoc", f"{facts['pandoc'].version} ({facts['pandoc'].path}), not "
                                "tested with the skill: the final message says so")
    out.kv("work_page", wf.work_html)
    out.kv("title", facts["title"])
    out.kv("author", facts["author"])
    out.kv("images", facts["images"])
    if "pages" in facts:
        # PDF (§5.2, §5.4, §5.6)
        out.kv("pages", facts["pages"])
        if facts["outline"]:
            outline = f"{facts['outline']} boundaries, {facts['approximate']} approximate"
        elif facts["reduced"]:
            # §5.3: without an outline the reduced extraction finds no headings (ticket
            # 53, F45)
            outline = ("none: the reduced extraction recognizes no headings without an "
                       "outline, so the document is one chapter; corrections at confirmation "
                       "1 can divide it (split --divide with text:)")
        else:
            outline = "none: boundaries from the headings found"
        out.kv("outline", outline)
        out.kv("formulas", "none: the reduced extraction leaves formulas as text"
               if facts["reduced"] else
               f"{facts['formulas']} block formulas cut out as images")
        out.kv("cover", facts["cover"] or "none")
        if facts["no_text"]:
            out.kv("pages_without_text", ", ".join(str(p) for p in facts["no_text"]))
        notes = facts["unmatched_notes"]
        if notes:
            out.kv("unmatched_notes", f"{len(notes)} notes without a call stay as paragraphs "
                   "(pages " + ", ".join(sorted({str(n['page']) for n in notes}, key=int))
                   + "): the quality report lists them")
        if facts["reduced"]:
            out.kv("reduced_extraction", pdfreduced.WARNING)
    out.next(f"read references/split.md, then run split -w {wf.path}")


def cmd_split(args, out):
    from .split import (correct, current_split, load_work, sample, split_hash, table_header,
                        table_rows)
    wf = _wf(args)
    state = wf.load_state()
    if not state.get("extracted"):
        raise Stop("the document is not extracted yet", f"run extract -w {wf.path}")
    lock.write(wf.lock)  # taken or updated by every split, never a stop (§4.6)
    ops = getattr(args, "ops", None) or []
    split = correct(wf, state, ops) if ops else current_split(wf, state)
    ext = state.get("extractor", {})
    out.kv("extractor", f"{ext.get('name')} {ext.get('version')}")
    if ext.get("name") == pdfreduced.NAME:
        out.kv("reduced_extraction", pdfreduced.WARNING)  # §3.5 point 1
    if ops:
        out.kv("corrections", f"{len(ops)} applied, numbers of the table refer to the new "
                              "table below")
    out.kv("chapters", sum(1 for c in split["chapters"] if not c["excluded"]))
    excluded = sum(1 for c in split["chapters"] if c["excluded"])
    if excluded:
        out.kv("excluded", excluded)
    out.line("table:")
    out.line(table_header(split))
    for row in table_rows(split):
        out.line(row)
    hint = state.get("metadata", {}).get("lang_hint")
    out.kv("metadata_language", hint or "-")
    out.line("sample:")
    for i, text in enumerate(sample(load_work(wf), split), 1):
        out.line(f"[{i}] {text}")
    h = split_hash(wf)
    out.kv("split-hash", h)
    confirmed = state.get("split")
    if not ops and confirmed and not _confirmation_1_waiting(wf, state):
        # the split shown is the one confirmed: a new variant skips confirmation 1
        # (§3.3, resume.md; ticket 53, F9)
        flag = " --auto" if auto.active(state) else ""
        out.next(f"the split is confirmed (on {confirmed['confirmed']}, source language "
                 f"{state.get('source_lang')}): do not show confirmation 1, write only the "
                 "line on the split already confirmed (references/resume.md, \"A new variant "
                 f"on a confirmed split\") and run confirm-split -w {wf.path}{flag} --mode "
                 "full|summary [--level L] --lang <result> --source-lang "
                 f"{state.get('source_lang')} --split-hash {h}. Only if the user asked to "
                 "review the split (\"rivedi\"), show confirmation 1 instead, as "
                 "references/split.md says")
        return
    if auto.active(state):
        out.next(f"{auto.AUTO_NOTE}: do not show confirmation 1. Decide the language of the "
                 "document from the sample, then run "
                 f"confirm-split -w {wf.path} --auto --mode full|summary [--level L] --lang "
                 f"<result> [--lang-inferred] --source-lang <source> --split-hash {h}: the "
                 "result language the user named; otherwise a language the request names "
                 "indirectly (\"for my German colleagues\"), else the language the request is "
                 "written in, both with --lang-inferred (references/split.md, \"Autonomous "
                 "run\")")
        return
    out.next("show confirmation 1 as references/split.md says (whole table, source language "
             "read from the sample, result language); corrections go through split with "
             "operations, then show the whole new table; after the user's ok run "
             f"confirm-split -w {wf.path} --mode full|summary [--level L] --lang <result> "
             f"--source-lang <source> --split-hash {h}")


class _Op(argparse.Action):
    """Keeps the operations of split in the order of the command line (§13.4)."""

    def __call__(self, parser, namespace, values, option_string=None):
        ops = list(getattr(namespace, "ops", None) or [])
        ops.append((self.dest, list(values)))
        namespace.ops = ops


def cmd_confirm_split(args, out):
    from .cut import confirm_split
    from .strings import english
    wf = _wf(args)
    if args.level and args.mode != "summary":
        raise UsageError("--level goes only with --mode summary")
    if args.lang_inferred and not args.auto:
        raise UsageError("--lang-inferred goes only with --auto: at confirmation 1 the user "
                         "sees the language proposed")
    if args.auto and args.mode == "full" and args.lang == args.source_lang:
        # §3.12: the language inferred is the language of the document: the skill stops
        # after the extraction, in place of confirmation 1, saying what is missing
        raise Stop(f"the document is already in {languages.name(args.lang)}: a full "
                   "translation needs another result language",
                   "tell the user in one message, without showing confirmation 1, that the "
                   f"document is already in {languages.name(args.lang)} and that the result "
                   "language is missing: propose another language, or an extended summary in "
                   "the same language; end with the generic line of every question and stop")
    res = confirm_split(wf, args.mode, args.lang, args.source_lang, args.split_hash,
                        level=args.level, replace=args.replace)
    lock.release(wf.lock)  # confirmation 1 is over (§4.6)
    var, st, root = res["variant"], res["state"], res["root"]
    if args.auto:
        _record_confirmation_1(wf, var, st, res, args)
    out.kv("variant", var.id)
    out.kv("mode", describe(st))
    out.kv("phase", st["phase"] + ("" if res["created"] else " (variant already there)"))
    out.kv("cut", "reused: same split, same ids" if res["reused_cut"] else "done")
    out.kv("chapters", res["chapters"])
    out.kv("source_lang", root["source_lang"])
    if args.replace:
        out.kv("replaced", f"variant {res['replaced']} deleted" if res["replaced"]
               else f"nothing: variant {args.replace} does not exist")
    if st["phase"] != "split_confirmed":
        out.next(next_for_variant(wf, var.id, st))
        return
    phrases = english(root.get("metadata", {}), root["source_lang"], st["lang"], st["created"],
                      mode=st["mode"], level=st.get("level"))
    copied = res["lexicon_copied"]
    if copied is not None:
        out.kv("lexicon", f"copied from {res['replaced']} with the user's corrections: "
                          f"{copied} terms; its steps are skipped")
    else:
        out.kv("lexicon", "yes" if needs_lexicon(st, root["source_lang"]) else
               "none: a summary in the language of the source")
    out.kv("strings_draft", var.strings_draft)
    if _english(st):
        # already in the result language: nothing to translate (ticket 53, F4)
        out.line("strings (English, already the result language: write each value as it "
                 "is, keep the keys):")
    else:
        out.line(f"strings (English; translate each value whole into "
                 f"{languages.name(st['lang'])}, keep the keys):")
    out.block(json.dumps(phrases, ensure_ascii=False, indent=2))
    if copied is not None:
        out.next("read references/plan.md; the lexicon is already there, do not choose it "
                 "again: " + _strings_then_feasibility(wf, var) + ", the lexicon table first "
                 f"(from {_cmd(wf, 'lexicon', '-v', var.id, '--show', 'all')})")
        return
    if not needs_lexicon(st, root["source_lang"]):
        out.next("read references/plan.md; there is no lexicon: "
                 + _strings_then_feasibility(wf, var))
        return
    write = ("write these phrases, as they are," if _english(st) else
             "translate these phrases")
    out.next(f"read references/plan.md, then run "
             f"{_cmd(wf, 'lexicon-candidates', '-v', var.id)}; {write} into "
             f"{var.strings_draft} while the lexicon is chosen")


def _english(st):
    """The result language is English, the language of the phrases (§3.9)."""
    from .checks import base_lang
    return base_lang(st["lang"]) == "en"


def _record_confirmation_1(wf, var, st, res, args):
    """§3.12: confirmation 1 accepted in place of the user (only when the split is
    confirmed now), the result language inferred, the work files rebuilt."""
    from .store import read_json
    root = wf.load_state()
    if not res["reused_cut"]:
        rows = (read_json(wf.split_json) or {}).get("chapters", [])
        excluded = sum(1 for c in rows if c.get("excluded"))
        auto.record(st, "split", f"confirmation 1 accepted as proposed: {res['chapters']} "
                                 f"chapters" + (f", {excluded} excluded" if excluded else "")
                    + f"; language of the document: {languages.name(args.source_lang)}")
    if args.lang_inferred and res["created"]:
        auto.record(st, "lang", f"result language {languages.name(args.lang)}: inferred from "
                                "the request")
    if auto.take_root_pending(root, st):
        wf.save_state(root)
    var.save_state(st)


def _confirmation_2(wf, what="show confirmation 2 (references/plan.md)"):
    """The end of a next: line that leads to confirmation 2; in an autonomous run it is
    accepted without being shown (§3.12)."""
    if auto.active(wf.load_state()):
        return (f"in this {auto.AUTO_NOTE} do not show confirmation 2: run the confirm-plan "
                "of the next: line of feasibility with --auto")
    return what


def _strings_then_feasibility(wf, var):
    root = wf.load_state()
    fmt = SOURCE_TO_RESULT_FORMAT.get(root.get("source_format"), "md")
    feas = feasibility_step(wf, var.id, fmt)
    if var.strings_draft.exists():
        return (f"run {feas}, then {estimate_cmd(wf, var.id)}, then "
                + _confirmation_2(wf))
    how = ("as they are (already in English)" if _english(var.load_state())
           else "translated")
    return (f"write the phrases printed by confirm-split, {how}, to {var.strings_draft} "
            f"(references/plan.md); then run {feas}, then {estimate_cmd(wf, var.id)}, and "
            + _confirmation_2(wf, "show confirmation 2"))


def cmd_lexicon_candidates(args, out):
    from .lexicon import candidates, selection_prompt
    wf = _wf(args)
    var = wf.variant(args.v)
    data, st, root = candidates(wf, var)
    out.kv("candidates", var.candidates)
    out.kv("found", data["found"])
    out.kv("written", data["written"])
    out.kv("search", data["search"])
    out.kv("draft", var.lexicon_draft)
    out.line("----- BEGIN PROMPT -----")
    out.block(selection_prompt(wf, var, st, root, data))
    out.line("----- END PROMPT -----")
    out.next("start one subagent with the text between the markers, verbatim (without "
             "subagents, do it yourself); meanwhile translate the phrases printed by "
             f"confirm-split into {var.strings_draft}; when the draft is written run "
             f"{_cmd(wf, 'lexicon', '-v', var.id, '--import', var.lexicon_draft)}")


def _lexicon_counts(out, lexicon, excluded):
    out.kv("terms", len(lexicon))
    out.kv("excluded_candidates", len(excluded))


def cmd_lexicon(args, out):
    from . import lexicon as lx
    wf = _wf(args)
    var = wf.variant(args.v)
    ops = getattr(args, "ops", None) or []
    modes = sum(1 for x in (args.import_, args.show, ops) if x)
    if modes != 1:
        raise UsageError("give exactly one of --import F, --show all|excluded, or corrections "
                         "(--set, --keep, --remove, --add)")
    after = ("show only the changed rows and the number of terms, then the summary again "
             "(references/plan.md); after the user's ok run the confirm-plan of "
             "confirmation 2")
    if args.import_:
        lexicon, excluded = lx.import_draft(wf, var, args.import_)
        out.kv("lexicon", var.lexicon)
        _lexicon_counts(out, lexicon, excluded)
        out.line("table:")
        out.line(lx.TABLE_HEADER)
        for e in lexicon:
            out.line(lx.table_row(e))
        out.next("if you already ran feasibility and estimate for this variant while the "
                 "lexicon was chosen (references/plan.md), do not run them again: their "
                 "lines hold; otherwise " + _strings_then_feasibility(wf, var))
        return
    if args.show == "all":
        lexicon = lx.load_lexicon(var)
        _lexicon_counts(out, lexicon, lx.load_excluded(var))
        out.line("table:")
        out.line(lx.TABLE_HEADER)
        for e in lexicon:
            out.line(lx.table_row(e))
        out.next("show the table as references/plan.md says")
        return
    if args.show == "excluded":
        lexicon = lx.load_lexicon(var)
        rows = lx.excluded_rows(var)
        _lexicon_counts(out, lexicon, rows)
        out.line("excluded:")
        out.line(lx.EXCLUDED_HEADER)
        for row in rows:
            out.line(row)
        out.next("show these candidates to the user; one they want goes in with "
                 "lexicon --add \"term\" \"rendering\" --type T (you propose the rendering)")
        return
    if any(op == "add" and len(values) < 3 for op, values in ops):
        raise UsageError("every --add needs its --type right after it")
    lexicon, excluded, changed = lx.correct(wf, var, ops)
    out.line("changed:")
    out.line(lx.TABLE_HEADER + " | change")
    for e, change in changed:
        out.line(lx.table_row(e, change))
    _lexicon_counts(out, lexicon, excluded)
    out.next(after)


class _LexOp(argparse.Action):
    """Keeps the corrections of lexicon in order; --type belongs to the --add before it."""

    def __call__(self, parser, namespace, values, option_string=None):
        ops = list(getattr(namespace, "ops", None) or [])
        if self.dest == "type":
            if not ops or ops[-1][0] != "add" or len(ops[-1][1]) == 3:
                raise UsageError("--type goes right after its --add \"term\" \"rendering\"")
            ops[-1] = ("add", ops[-1][1] + [values])
        else:
            if ops and ops[-1][0] == "add" and len(ops[-1][1]) == 2:
                raise UsageError("every --add needs its --type right after it")
            ops.append((self.dest, list(values)))
        namespace.ops = ops


def cmd_feasibility(args, out):
    from .plan import feasibility
    wf = _wf(args)
    var = wf.variant(args.v)
    res = feasibility(wf, var, args.format)
    out.kv("format", res["format"])
    out.kv("producible", res["producible"])
    pdf = res["pdf"]
    if pdf is not None and not pdf["producible"]:
        _pdf_not_producible(out, wf, var, res, pdf)
        return
    if pdf is not None:
        from .fonts import describe_uncovered, script_name
        out.kv("scripts", ", ".join(f"{script_name(s)} ({s})" for s in pdf["scripts"]))
        out.kv("fonts", ", ".join(pdf["fonts"]))
        _font_lines(out, pdf)
        out.kv("test_pdf", pdf["test_pdf"])
        for line in pdf["system"] + pdf["missing"]:
            out.kv("font_warning", line)
        if pdf["uncovered"]:
            out.kv("font_warning", "characters that no font of the PDF covers (they will "
                                   "appear as empty boxes): "
                                   + describe_uncovered(pdf["uncovered"]))
    out.kv("name", res["name"])
    out.kv("dir", res["dir"])
    if res["zip"]:
        out.kv("zip", f"{res['zip']}: the Markdown and its images in one file to download "
                      "(say so in the summary)")
    if res["conflict"]:
        out.kv("name_conflict", f"{res['conflict']} already exists: proposed {res['name']}")
    if res["fallback"]:
        out.kv("dir_fallback", f"{res['fallback']}: {res['dir']} proposed")
    if res["regeneration"]:
        st = res["state"]
        out.kv("regeneration", REGENERATION_LINE)
        out.kv("title", st.get("title"))
        extra = ""
        if st.get("paper", "a4") != "a4":
            out.kv("paper", st["paper"])
            extra += " --paper letter"
        if st.get("notice") is False:
            out.kv("notice", "none")
            extra += " --no-notice"
        if auto.active(wf.load_state()):
            out.next(_font_note(pdf) + f"in this {auto.AUTO_NOTE} do not show the reduced "
                     "confirmation 2: run "
                     f"{_cmd(wf, 'confirm-plan', '-v', var.id, '--format', res['format'])} "
                     f"--name {res['name']} --dir {res['dir']}{extra} --auto (--title only if "
                     "the request corrects the title)")
            return
        out.next(_font_note(pdf) +
                 "show the reduced confirmation 2 (references/plan.md, \"Regeneration\"): "
                 "format, name, folder, title, the page and the notice only when they are not "
                 "the default, and the regeneration: line; no lexicon, no estimate. After the "
                 f"user's ok run {_cmd(wf, 'confirm-plan', '-v', var.id, '--format', res['format'])}"
                 f" --name {res['name']} --dir {res['dir']}{extra} (keep these options unless "
                 "the user changes the page or asks for the notice again; --title only if the "
                 "user corrects the title)")
        return
    first = ("the lexicon table first, then the summary" if needs_lexicon(
        var.load_state(), wf.load_state().get("source_lang")) else
        "the plan summary only, there is no lexicon")
    if auto.active(wf.load_state()):
        out.next(_font_note(pdf, summary=False) + f"run {estimate_cmd(wf, var.id)}; in this "
                 f"{auto.AUTO_NOTE} do not show confirmation 2: run "
                 f"{_cmd(wf, 'confirm-plan', '-v', var.id, '--format', res['format'])} "
                 f"--name {res['name']} --dir {res['dir']} --auto, adding --batch N if the user "
                 "asked for a batch")
        return
    out.next(_font_note(pdf) + f"run {estimate_cmd(wf, var.id)}; then show confirmation 2 "
             f"(references/plan.md): {first}; after the user's ok run "
             f"{_cmd(wf, 'confirm-plan', '-v', var.id, '--format', res['format'])} "
             f"--name {res['name']} --dir {res['dir']}")


def _font_note(pdf, summary=True):
    """The start of the next: line of a producible PDF: the announcement of the fonts
    downloaded, and the font warnings for point 9 of the summary (none in an autonomous
    run: generate repeats them for the final message)."""
    if pdf is None:
        return ""
    note = ""
    if pdf.get("downloads"):
        note += ("tell the user, without asking, each font_download: line in one line (font, "
                 "size, license, folder); ")
    if summary and (pdf.get("system") or pdf.get("missing") or pdf.get("uncovered")):
        note += "the font_warning: lines go in point 9 of the summary"
        if pdf.get("missing"):
            note += ", with the proposal of DOCX too"
        note += "; "
    return note


def _font_lines(out, pdf):
    """§3.6 point 3: one line for each font downloaded (name, size, license, folder), and
    the fonts that no source gave."""
    for line in pdf.get("downloads", []):
        out.kv("font_download", line)
    for line in pdf.get("failures", []):
        out.kv("font_failed", line)


def _pdf_not_producible(out, wf, var, res, pdf):
    """§3.7 point 9, §10.7: the summary says so and proposes DOCX, then HTML."""
    _font_lines(out, pdf)
    for reason in pdf["reasons"]:
        out.kv("reason", reason)
    out.kv("proposed", ", then ".join(f.upper() for f in pdf["proposed"]))
    docx = _cmd(wf, "feasibility", "-v", var.id, "--format", pdf["proposed"][0])
    if pdf.get("typst_missing"):
        first = ("unless install typst was already tried in this conversation or the user "
                 "asked you not to install anything, tell the user in one line, without "
                 "asking, that you install the tools for the PDF "
                 f"({deps.announcement('typst')}), run install typst -w {wf.path} and then "
                 "this feasibility again; otherwise ")
    else:
        first = ""
    announce = ("tell the user, without asking, each font_download: line in one line (font, "
                "size, license, folder); " if pdf.get("downloads") else "")
    if auto.active(wf.load_state()):
        # §3.12, §10.7: the autonomous run stops before the execution, without choosing
        # another format on its own
        out.next(f"{announce}{first}{auto.AUTO_NOT_PRODUCIBLE}")
        return
    if res["regeneration"]:
        then = ("show the reduced confirmation 2 with DOCX instead of the PDF")
    else:
        then = "show confirmation 2 with DOCX as the format"
    out.next(f"{announce}{first}run {docx} and {then}, saying in the summary that the PDF "
             "cannot be produced (the reason: lines, translated) and that DOCX is proposed instead, "
             "then HTML; if the user still wants the PDF, tell them it cannot be made here")


def cmd_estimate(args, out):
    from .estimate import estimate
    wf = _wf(args)
    if args.batch is not None and args.batch < 1:
        raise UsageError("--batch takes a number of chapters, at least 1")
    if args.batch_words is not None and args.batch_words < 1:
        raise UsageError("--batch-words takes a number of words, at least 1")
    if wf.variant(args.v).load_state()["phase"] in COMPLETED:
        out.kv("estimate", REGENERATION_LINE)
        out.next("a completed variant is only generated again: the reduced confirmation 2 has "
                 "no estimate (references/plan.md, \"Regeneration\"); run "
                 f"{_cmd(wf, 'feasibility', '-v', args.v, '--format', '<format>')} if you have "
                 "not yet")
        return
    res = estimate(wf, args.v, args.parallel, args.batch, args.batch_words)
    remaining, total = len(res["remaining"]), res["total"]
    out.kv("chapters", remaining if remaining == total else f"{remaining} remaining of {total}")
    out.kv("words", res["words"])
    if res["batch_line"]:
        out.kv("batch", res["batch_line"])
    if not remaining:
        out.kv("estimate", "no processing left: every chapter is done")
    else:
        out.kv("estimate", res["line"])
    for key in ("warning", "sequential", "steps"):
        if res[key]:
            out.kv(key, res[key])
    lines = ("chapters:, words:, estimate: and, when printed, batch:, warning:, sequential: "
             "and steps:, each translated whole into the user's language with the numbers "
             "unchanged (never compute them again)")
    if res["state"]["phase"] == "split_confirmed":
        batch = (f", adding --batch {res['batch']} (from the batch: line)"
                 if res["batch"] and remaining else "")
        if auto.active(wf.load_state()):
            out.next(f"in this {auto.AUTO_NOTE} do not show confirmation 2: run the "
                     f"confirm-plan printed by feasibility with --auto{batch}; it records a "
                     "warning: line for the final message")
            return
        out.next(f"show confirmation 2 (references/plan.md) with the lines {lines}; after the "
                 f"user's ok run the confirm-plan printed by feasibility{batch}; run estimate "
                 "again when the user changes the batch")
    else:
        out.next(f"write the end-step message (references/execution.md) with the lines "
                 f"{lines} as the estimate of the remaining work; if the user only asked how "
                 "much work is left, write just these lines")


def cmd_confirm_plan(args, out):
    from .plan import confirm_plan
    wf = _wf(args)
    var = wf.variant(args.v)
    if args.batch is not None and args.batch < 1:
        raise UsageError("--batch takes a number of chapters, at least 1")
    warning = None
    if args.auto and var.load_state()["phase"] not in COMPLETED:
        # §12.4: in an autonomous run the warning of the threshold goes in the final
        # message; the tokens generated do not depend on the strategy
        from .estimate import estimate
        warning = estimate(wf, var.id, True, args.batch)["warning"]
    st = confirm_plan(wf, var, args.format, args.name, args.dir, args.title, args.batch,
                      args.paper, notice=not args.no_notice, auto=args.auto, warning=warning)
    out.kv("variant", var.id)
    out.kv("phase", st["phase"])
    regeneration = st["phase"] == "harmonized"
    if regeneration:
        out.kv("regeneration", REGENERATION_LINE)
    else:
        out.kv("batch", _batch_text(st.get("batch")))
    out.kv("result", Path(st["dir"]) / st["name"])
    out.kv("title", st["title"])
    if st.get("paper", "a4") != "a4":
        out.kv("paper", st["paper"])
    if not st["notice"]:
        out.kv("notice", "none: not at the start of the document nor in its metadata")
    out.kv("strings", var.strings)
    if regeneration:
        out.next(f"read references/finish.md, then run {_cmd(wf, 'assemble', '-v', var.id)} "
                 "and generate: no harmonization, no processing")
        return
    out.next(f"read references/execution.md, then run {_cmd(wf, 'next', '-v', var.id)}")


def _batch_text(batch):
    if not batch:
        return "none: every remaining chapter in one step"
    return f"{batch} chapter{'' if batch == 1 else 's'} per step"


def _failed_lines(out, var, root, failed, kept):
    """The data of confirmation 3 (§3.10): the failed chapters without a choice with
    their short reason, then those kept in the source language, as a reminder."""
    from .execute import reason
    titles = {c["id"]: c["title"] for c in root["split"]["chapters"]}
    for cid in failed:
        out.kv("failed", f"{cid} «{titles[cid]}»: {reason(var, cid)}")
    for cid in kept:
        out.kv("keep_original", f"{cid} «{titles[cid]}»: {reason(var, cid)}")


CONFIRMATION_3 = ("show confirmation 3 (references/execution.md): the failed: chapters "
                  "with their reason{kept}, and the three choices; after the user's answer "
                  "run {cmd} with --retry N… and --keep-original N… (both can go in one "
                  "command), or --abort alone")


def _confirmation_3(wf, vid, kept):
    if auto.active(wf.load_state()):
        return f"run {_cmd(wf, 'failed', '-v', vid, '--auto')}: {AUTO_CONFIRMATION_3}"
    return CONFIRMATION_3.format(
        kept=", then the keep_original: ones as a reminder" if kept else "",
        cmd=_cmd(wf, "failed", "-v", vid))


def cmd_next(args, out):
    from .execute import NEXT_PARALLEL, next_step
    wf = _wf(args)
    res = next_step(wf, args.v, args.takeover)
    var, kind, chapters = res["variant"], res["kind"], res["chapters"]
    end_step = (f"run {_cmd(wf, 'end-step', '-v', var.id)} and write the end-step message "
                "(references/execution.md)")
    if kind in ("new", "continued"):
        out.kv("phase", "executing")
        out.kv("step", "new" if kind == "new" else
               "continued (--takeover): only the chapters of the step still to process")
        out.kv("chapters", " ".join(chapters))
        if res["retry"]:
            out.kv("retry", " ".join(res["retry"]) + " (their prompt is prompt … --retry)")
        out.kv("to_process", f"{len(chapters)} of {res['total']}")
        out.kv("batch", _batch_text(res["batch"]))
        out.next(NEXT_PARALLEL.format(wf=wf.path, v=var.id))
    elif kind == "step_over":
        out.kv("phase", "executing")
        out.kv("chapters", "none left in this step: the batch is over")
        out.next(end_step)
    elif res["failed"]:
        root = wf.load_state()
        out.kv("phase", "failed_pending")
        out.kv("chapters", "none left to distribute")
        _write_archive(wf, var, out)  # confirmation 3 waits: the archive says so
        _failed_lines(out, var, root, res["failed"], res["kept"])
        out.next(_confirmation_3(wf, var.id, res["kept"]))
    else:
        out.kv("phase", "executing")
        out.kv("chapters", "none left")
        _write_archive(wf, var, out)
        if res["kept"]:
            out.kv("keep_original", " ".join(res["kept"])
                   + " (inserted in the source language)")
        out.next(finish_next(wf, var.id))


def cmd_failed(args, out):
    from .execute import register_failed
    wf = _wf(args)
    if args.abort and (args.retry or args.keep_original):
        raise UsageError("--abort goes alone, without --retry or --keep-original")
    if args.auto and (args.abort or args.retry or args.keep_original):
        raise UsageError("--auto goes alone: every failed chapter without a choice goes in "
                         "the source language")
    res = register_failed(wf, args.v, args.retry or [], args.keep_original or [],
                          args.abort, auto=args.auto)
    var, st, root = res["variant"], res["state"], res["root"]
    out.kv("phase", st["phase"])
    _write_archive(wf, var, out)  # the choices of confirmation 3
    if res["retry"]:
        out.kv("retry", " ".join(res["retry"]))
    if res["keep"]:
        out.kv("keep_original", " ".join(res["keep"]) + " (registered)")
    if res["retry"]:
        out.next(f"read references/execution.md, then run {_cmd(wf, 'next', '-v', var.id)}")
        return
    if st.get("aborted"):
        out.kv("aborted", "yes: no result document; the choices registered stay")
        if args.abort:
            out.next("tell the user in one line that the result document is not generated "
                     "and that running the skill again on the same document shows "
                     "confirmation 3 again; stop")
            return
    if not res["failed"] and not st.get("aborted"):
        out.kv("failed", "none without a choice: every failed chapter goes in the source "
                         "language")
        out.next(finish_next(wf, var.id))
        return
    _failed_lines(out, var, root, res["failed"], res["kept"])
    out.next(_confirmation_3(wf, var.id, res["kept"]))


def cmd_end_step(args, out):
    from .execute import end_step
    wf = _wf(args)
    res = end_step(wf, args.v)
    var = res["variant"]
    out.kv("done", f"{res['done']}/{res['total']}")
    if res["resume_from"]:
        cid, title = res["resume_from"]
        out.kv("resume_from", f"{cid} «{title}»")
    out.kv("failed_in_step", " ".join(f"{c} «{res['titles'][c]}»" for c in res["failed"])
           if res["failed"] else "none")
    out.kv("batch", _batch_text(res["batch"]))
    out.kv("change_batch", f"{_cmd(wf, 'batch', '-v', var.id)} N|all, before next")
    out.kv("lock", "removed")
    autonomous = auto.active(wf.load_state())
    choices = _auto_choices(wf, var, out) if res["remaining"] else []
    if _write_archive(wf, var, out) is None:
        # §3.8 point 6: a local disk; on a disk that does not survive the conversation
        # the resume archive replaces these lines (point 5)
        out.kv("processed", f"{var.processed} (cNN.html, open them in a browser)")
        out.kv("cleanup", f"{res['cleanup'].isoformat()} (the work folder is deleted after "
                          f"{CLEANUP_DAYS} days without activity)")
    installs = _announced_installations(wf, out)
    if not res["remaining"]:
        out.next(f"every chapter is processed: run {_cmd(wf, 'next', '-v', var.id)}")
        return
    auto.end(wf)  # the step ends the autonomous request (§3.12)
    out.next(f"run {estimate_cmd(wf, var.id, batch=False)} for the estimate of the remaining "
             "work, then write the end-step message (references/execution.md)"
             + _choices_point(choices, autonomous and installs, 7) + " and stop: "
             "the user resumes with \"continue\" here or by running the skill again on the "
             "same document")


def _announced_installations(wf, out):
    """§4.3: the installations announced since the last end-step or generate, one line
    each, then emptied, also outside the autonomous execution: each is reported once."""
    root = wf.load_state()
    done = (root.get("session") or {}).pop("installations", None)
    if done is None:
        return []
    for line in done:
        out.kv("announced_install", line)
    wf.save_state(root)
    return done


def _auto_choices(wf, var, out):
    """§3.12: the choices made in place of the user not reported yet, one auto_choice:
    line each; each is reported once (§4.4)."""
    st = var.load_state()
    choices = auto.report(st)
    if choices:
        var.save_state(st)
    for text in choices:
        out.kv("auto_choice", text)
    return choices


def _choices_point(choices, installs, point):
    """The part of the next: line of end-step and generate on the choices made in place of
    the user (point 7 of the end-step message, point 2 of the final message)."""
    if not choices and not installs:
        return ""
    what = "the auto_choice: lines" if choices else ""
    if installs:
        what += (" and " if what else "") + ("the announced_install: lines (in an autonomous "
                                             "run the installations go there too)")
    return (f", with {what} as point {point}: the choices made in place of the user, in "
            "the user's language")


def cmd_batch(args, out):
    from .execute import set_batch
    wf = _wf(args)
    if (args.n is None) == (args.words is None):
        raise UsageError("give either N (chapters) or all, or --words W")
    value = None
    if args.words is not None:
        if args.words < 1:
            raise UsageError("--words takes a number of words, at least 1")
    elif args.n != "all":
        if not args.n.isdigit() or int(args.n) < 1:
            raise UsageError("the batch is a number of chapters (at least 1) or all")
        value = int(args.n)
    var, st, root, value = set_batch(wf, args.v, value, args.words)
    if args.words is not None:
        out.kv("words_asked", args.words)
    out.kv("batch", _batch_text(value))
    out.next(f"run {_cmd(wf, 'next', '-v', var.id)}")


def cmd_prompt(args, out):
    from .execute import build_prompt
    wf = _wf(args)
    text = build_prompt(wf, args.v, args.chapter, retry=args.retry)
    out.line("----- BEGIN PROMPT -----")
    out.block(text)
    out.line("----- END PROMPT -----")
    out.next(f"start one subagent with the text between the markers, verbatim (without "
             f"subagents, process the chapter yourself following that text, in this same "
             f"turn); when it is done run "
             f"{_cmd(wf, 'verify', '-v', args.v, args.chapter)}")


def _print_checks(out, report, path):
    """Only repairs, defects and warnings, compact (§9.1): at most CHECK_LINES_MAX lines
    of each kind, the rest stays in report.json."""
    checks = report["checks"]
    out.kv("status", report["status"])
    out.kv("outcome", checks["outcome"])
    for kind in ("repairs", "defects", "warnings"):
        items = checks[kind]
        for item in items[:CHECK_LINES_MAX]:
            out.line(f"{kind[:-1]}: {item}")
        if len(items) > CHECK_LINES_MAX:
            out.line(f"{kind[:-1]}: {len(items) - CHECK_LINES_MAX} more in {path}")


def cmd_check(args, out):
    from .execute import run_checks
    wf = _wf(args)
    var, report, _root = run_checks(wf, args.v, args.chapter, "check")
    _print_checks(out, report, var.report(args.chapter))
    if report["checks"]["defects"]:
        out.next(f"fix {var.processed_html(args.chapter)} in place (do not rewrite it), then "
                 "run check again; at most 2 rounds, then reply with your one line")
    else:
        out.next(f"reply to the main thread with one line: \"{args.chapter} {report['status']} "
                 f"{var.processed_html(args.chapter)}\"")


def cmd_verify(args, out):
    from .execute import progress, record_verdict, run_checks, step_after_verify
    wf = _wf(args)
    var, report, root = run_checks(wf, args.v, args.chapter, "verify")
    _print_checks(out, report, var.report(args.chapter))
    if var.lock.exists():
        lock.write(var.lock)  # the main thread updates the lock after every verdict (§4.6)
    line, done, total = progress(var, root, args.chapter, report)
    retry = record_verdict(var, args.chapter, var.chapter_done(args.chapter))
    out.kv("progress", line + (", retrying" if retry else ""))
    _write_archive(wf, var, out)
    after = step_after_verify(var, root)
    nxt = _cmd(wf, 'next', '-v', args.v)
    if retry:
        out.next(f"write the progress line to the user; unless the user asked to stop, run "
                 f"{_cmd(wf, 'prompt', '-v', args.v, args.chapter, '--retry')} and start one "
                 "subagent with its text, verbatim, as a new processing of the chapter "
                 "(without subagents, process it yourself), then verify it; meanwhile go on "
                 "with the other chapters of the step. If the user asked to stop, start "
                 f"nothing and run {_cmd(wf, 'end-step', '-v', args.v)} when the running "
                 "ones are verified")
        return
    if after == "next":
        out.next(f"write the progress line to the user, then run {nxt}")
    elif after == "end_step":
        out.kv("step", "every chapter of the batch is processed")
        out.next(f"write the progress line to the user, then run "
                 f"{_cmd(wf, 'end-step', '-v', args.v)} and write the end-step message "
                 "(references/execution.md)")
    else:
        out.next("write the progress line to the user; start the next chapter of the step "
                 f"(the chapters: of next) if fewer than {MAX_SUBAGENTS} subagents are "
                 "running (without subagents, process the next chapter yourself, in this "
                 "same turn, without asking); if the user asked to stop, start none and run "
                 f"{_cmd(wf, 'end-step', '-v', args.v)} when the running ones are verified; "
                 f"when every chapter of the step is verified run {nxt}")


def _write_archive(wf, var, out):
    """§4.8: on a disk that does not survive the conversation, the resume archive after
    every verdict (and at the end of a step)."""
    from . import archive
    path = archive.write(wf, var)
    if path is not None:
        out.kv("resume_archive", f"{path} (updated)")
    return path


def cmd_harmonize(args, out):
    from . import harmonize as hz
    wf = _wf(args)
    assemble = f"run {_cmd(wf, 'assemble', '-v', args.v)}"
    commit = _cmd(wf, "harmonize", "-v", args.v, "--commit")
    if args.plan:
        res = hz.plan(wf, args.v)
        if res["done"]:
            out.kv("conflicts", "0, the harmonization is already committed")
            out.kv("harmonized_terms", res["terms"])
            out.next(assemble)
            return
        conflicts, fixes = res["conflicts"], res["fixes"]
        out.kv("conflicts", len(conflicts))
        if res["resumed"]:
            out.kv("resumed", "plan already made: same fixes, backups kept")
        for c in conflicts[:CHECK_LINES_MAX]:
            others = "; ".join(f'"{r["rendering"]}" ({" ".join(r["chapters"])})'
                               for r in c["renderings"] if hz.key(r["rendering"])
                               != hz.key(c["rendering"]))
            wins = next(r for r in c["renderings"]
                        if hz.key(r["rendering"]) == hz.key(c["rendering"]))
            out.kv("conflict", f'"{c["term"]}" -> "{c["rendering"]}" '
                               f'({" ".join(wins["chapters"])}); replaces {others}')
        if len(conflicts) > CHECK_LINES_MAX:
            out.kv("conflicts_more", len(conflicts) - CHECK_LINES_MAX)
        if not fixes:
            out.next(f"run {commit}")
            return
        out.kv("backup", wf.variant(args.v).harmonize_backup)
        out.kv("chapters_to_fix", " ".join(fixes))
        for cid, items in fixes.items():
            out.line(f"----- BEGIN PROMPT {cid} -----")
            out.block(hz.fix_prompt(wf, res["variant"], res["state"], res["root"], cid, items))
            out.line(f"----- END PROMPT {cid} -----")
        out.next(f"start one subagent per chapter to fix, at most {MAX_SUBAGENTS} at a time, "
                 "each with the text between its markers, verbatim (without subagents, do "
                 f"each fix yourself as the text says); when all have replied run {commit}")
        return
    res = hz.commit(wf, args.v)
    out.kv("phase", "harmonized")
    out.kv("harmonized_terms", res["terms"])
    if res["restored"]:
        out.kv("restored", " ".join(res["restored"]))
    for cid, w in res["warnings"][:CHECK_LINES_MAX]:
        out.kv("warning", f"{cid}: {w}")
    if len(res["warnings"]) > CHECK_LINES_MAX:
        out.kv("warnings_more", f"{len(res['warnings']) - CHECK_LINES_MAX}, in the quality "
                                "report")
    out.next(assemble)


def cmd_assemble(args, out):
    from .finish import assemble
    wf = _wf(args)
    res = assemble(wf, args.v)
    var = wf.variant(args.v)
    out.kv("assembled", var.assembled)
    out.kv("chapters", res["chapters"])
    out.kv("document_checks", f"{res['repairs']} repair{'' if res['repairs'] == 1 else 's'}, "
                              f"{res['warnings']} warning{'' if res['warnings'] == 1 else 's'} "
                              "on the whole document (links, ids, page references); those of "
                              "the chapters are counted by generate, for the final message")
    out.kv("quality_report", res["quality_report"])
    out.kv("phase", "assembled")
    out.next(f"run {_cmd(wf, 'generate', '-v', args.v)}")


def cmd_generate(args, out):
    from .finish import generate
    wf = _wf(args)
    res = generate(wf, args.v)
    var = wf.variant(args.v)
    out.kv("result", res["result"])
    if res["zip_contents"]:
        out.kv("zip_contents", res["zip_contents"])
    if res["moved_from"]:
        out.kv("dir_changed", f"the confirmed folder {res['moved_from']} no longer exists "
                              f"here: written in {Path(res['result']).parent}")
    fonts_used = res["pdf_fonts"] or {}
    for line in fonts_used.get("downloads", []):
        out.kv("font_download", line)
    for line in fonts_used.get("failures", []):
        out.kv("font_failed", line)
    if res["pdf_failed"]:
        failed = res["pdf_failed"]
        titles = {c["id"]: c["title"] for c in wf.load_state()["split"]["chapters"]}
        where = (f"chapter {failed['chapter']} «{titles.get(failed['chapter'], '')}»"
                 if failed["chapter"] else "the start of the document (title page or table "
                                               "of contents)")
        out.kv("generation_warning", f"the PDF did not compile, in {where} (line "
                                     f"{failed['line']} of result.typ): {failed['error']}; "
                                     "the same document is generated in HTML")
    if res["result_typ"]:
        out.kv("typst_source", res["result_typ"])
    if res["media"]:
        out.kv("media", res["media"])
    if res["renamed_from"]:
        out.kv("name_changed", f"{res['renamed_from']} already existed: written as "
                               f"{Path(res['result']).name}")
    out.kv("chapters", res["chapters"])
    out.kv("source_language_chapters", len(res["kept_original"]))
    if res["kept_original"]:
        from .execute import reason
        titles = {c["id"]: c["title"] for c in wf.load_state()["split"]["chapters"]}
        for cid in res["kept_original"]:
            out.kv("source_language_chapter", f"{cid} «{titles[cid]}»: {reason(var, cid)}")
    counts, warnings, more = res["quality"]
    out.kv("checks", counts)
    if res["previous_result"] and warnings:
        # a regeneration: the warnings of the chapters were given with the first result
        # (ticket 53, F11)
        out.kv("warnings_given", f"{len(warnings) + more}, with an earlier result of this "
                                 f"variant ({Path(res['previous_result']).name}): not "
                                 "repeated; they are in the quality report")
    else:
        for line in warnings:
            out.kv("warning", line)
        if more:
            out.kv("warnings_more", f"{more}, in the quality report")
    out.kv("quality_report", res["quality_report"])
    notes = res["unmatched_notes"]
    if notes and not res["previous_result"]:
        # §5.4: found at the extraction of a PDF, said in the final message too (ticket
        # 53, F28)
        pages = ", ".join(sorted({str(n["page"]) for n in notes}, key=int))
        out.kv("unmatched_notes", f"{len(notes)} note{'s' if len(notes) > 1 else ''} of the "
                                  "source without a call in the text, left as paragraphs "
                                  f"where they were (page{'s' if ',' in pages else ''} "
                                  f"{pages}); the quality report lists them")
    if res["system_pandoc"]:
        out.kv("generation_warning", res["system_pandoc"])  # §3.11 point 4
    for line in fonts_used.get("warnings", []):
        out.kv("generation_warning", line)  # §3.11: system font, script without font
    if res["uncovered"]:
        from .fonts import describe_uncovered
        out.kv("generation_warning", "characters that no font of the PDF covers, drawn as "
                                     "empty boxes: " + describe_uncovered(res["uncovered"]))
    if res["format"] == "docx" and res["toc"]:
        out.kv("generation_warning", "DOCX: Word asks to update the table of contents when "
                                     "the file opens; in LibreOffice it appears with Tools › "
                                     "Update › Update All")
    if res["page_refs"]:
        n = res["page_refs"]
        out.kv("generation_warning", f"the source has {n} reference{'s' if n > 1 else ''} to "
                                     "page numbers (\"page 42\" and similar): they keep the "
                                     "page numbers of the source")
    reincluded = [f"{c['id']} ({c['title']})"
                  for c in (wf.load_state().get("split") or {}).get("chapters", [])
                  if c.get("source_page_numbers")]
    if reincluded:
        out.kv("generation_warning", "printed table of contents or index included at the "
                                     "user's request, with the page numbers of the source: "
                                     + ", ".join(reincluded))
    if res["size_warning"]:
        out.kv("generation_warning", res["size_warning"])  # §10.6, last of §3.11 point 4
    out.kv("reports", var.processed)
    if var.lexicon.exists():
        out.kv("lexicon", var.lexicon)
    out.kv("work_folder_size", res["work_size"])
    from . import archive
    kept = archive.existing(wf, var)
    if kept is not None:
        out.kv("resume_archive", f"{kept} (no longer needed: it can be deleted)")
    autonomous = auto.active(wf.load_state())
    if autonomous:
        _record_generation(wf, var, res)
    choices = _auto_choices(wf, var, out)
    installs = _announced_installations(wf, out)
    auto.end(wf)  # the final message ends the autonomous request (§3.12)
    out.kv("phase", "generated")
    out.next("write the final message (references/finish.md)"
             + _choices_point(choices, autonomous and installs, 2))


def _record_generation(wf, var, res):
    """§3.11 point 2, §10.5: in an autonomous run the PDF that became HTML and a name
    changed by a conflict born after confirmation 2 are choices made in place of the user."""
    st = var.load_state()
    if res["pdf_failed"]:
        auto.record(st, "html", "the PDF did not compile: the same document was generated "
                                f"in HTML, {Path(res['result']).name}")
    if res["renamed_from"]:
        auto.record(st, "renamed", f"name {Path(res['result']).name}: {res['renamed_from']} "
                                   "already existed")
    var.save_state(st)


def cmd_archive(args, out):
    from . import archive
    from .execute import chapter_ids
    res = archive.unpack(args.unpack, args.source, reduced=args.reduced,
                         takeover=args.takeover)
    wf, var, st, facts = res["wf"], res["variant"], res["state"], res["facts"]
    root = wf.load_state()
    ids = chapter_ids(root)
    done = sum(1 for c in ids if var.chapter_done(c))
    out.kv("unpacked", f"{res['archive']} into {wf.path}")
    out.kv("variant", f"{var.id}: phase {st['phase']}, {describe(st)} into "
                      f"{languages.name(st['lang'])}, {done}/{len(ids)} chapters done")
    out.kv("extractor", facts["extractor"])
    out.kv("work_page", wf.work_html)
    out.kv("images", facts["images"])
    session = root.get("session") or {}
    out.kv("session", "from status in this conversation, not from the archive: "
                      f"out_dir {session.get('out_dir') or 'none'}, persistent disk "
                      f"{'no' if session.get('no_persistent_disk') else 'yes'}")
    if res["missing_media"]:
        out.kv("missing_media", ", ".join(res["missing_media"][:CHECK_LINES_MAX])
               + " (the new extraction did not give them back: they will be missing from "
                 "the result; tell the user)")
    if auto.active(root):
        out.next(f"run status --source {root['session'].get('source')} again (with the "
                 "same --out-dir, --no-persistent-disk and --auto) and follow its next: line: "
                 "it resumes the variant without asking")
        return
    out.next(f"run status --source {root['session'].get('source')} again (with the same "
             "--out-dir and --no-persistent-disk) and follow its next: line: it proposes to "
             "resume the variant, unless the request already says to resume")


def _auto_before_clean(path):
    """status --auto in this session, read before clean --all deletes the root state."""
    try:
        return auto.active(WorkFolder(path).load_state())
    except Exception:  # noqa: BLE001 - clean says what is wrong with the folder
        return False


def cmd_clean(args, out):
    from .resume import clean
    if bool(args.v) == bool(args.all):
        raise UsageError("give either -v V (start the variant again) or --all (delete the "
                         "intermediate files of the document)")
    autonomous = _auto_before_clean(args.w)
    res = clean(args.w, args.v, args.all)
    status = f"status --source {res['source']}" if res["source"] else "status --source F"
    if autonomous:
        status += " --auto"
    if args.all:
        out.kv("deleted", f"work folder {res['wf'].path} ({res['deleted']})" if res["deleted"]
               else f"nothing: {res['wf'].path} does not exist")
        out.kv("kept", "the result documents, the installed tools (deps/) and the fonts "
                       "(fonts/)")
        out.next("tell the user in one line that the intermediate files of this document are "
                 "deleted and the result documents stay where they are; if they asked to "
                 f"start again, run {status} and follow its next: line; otherwise stop")
        return
    out.kv("deleted", f"variant {args.v} ({res['deleted']})" if res["deleted"]
           else f"nothing: variant {args.v} does not exist")
    out.kv("kept", "the extraction, the confirmed split and the other variants")
    out.next(f"run {status} and follow its next: line")


# -- parser

def build_parser():
    p = _Parser(prog="dt.py", description="document-translator commands")
    sub = p.add_subparsers(dest="command", required=True, parser_class=_Parser)

    s = sub.add_parser("status", help="state of a source document and next step")
    s.add_argument("--source", required=True)
    s.add_argument("--out-dir", metavar="D",
                   help="the folder from which the user downloads files (hosted agents)")
    s.add_argument("--no-persistent-disk", action="store_true",
                   help="the disk does not survive the conversation: keep a resume archive")
    s.add_argument("--auto", action="store_true",
                   help="autonomous run: the user asked for no confirmations, in this "
                        "request (give it to every status of the request)")
    s.add_argument("--rebuilt", action="store_true",
                   help="with --auto: the work files of this run expired and are rebuilt")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("install", help="install a dependency group")
    s.add_argument("group", choices=sorted(deps.DEPENDENCY_GROUPS))
    s.add_argument("-w", help="work folder: the next step, and the installation recorded "
                              "for the next end-step or generate")
    s.add_argument("--takeover", action="store_true",
                   help="an install of this conversation was interrupted: ignore its lock")
    s.set_defaults(func=cmd_install)

    def with_wf(name, func, help_text, variant=False):
        s = sub.add_parser(name, help=help_text)
        s.add_argument("-w", required=True, help="work folder printed by status")
        if variant:
            s.add_argument("-v", required=True, help="variant id, e.g. full-it or "
                                                      "summary-extended-en")
        s.set_defaults(func=func)
        return s

    s = with_wf("extract", cmd_extract, "extract the source into the work page")
    s.add_argument("--takeover", action="store_true",
                   help="go on although the lock of the root is recent: only for the "
                        "conversation that was already working on this document")
    s.add_argument("--reduced", action="store_true",
                   help="PDF: the user asked to install nothing, so without the pdf group "
                        "use the reduced extraction (pypdf and pdfplumber)")
    s = with_wf("split", cmd_split, "proposal of the split and its corrections")
    s.set_defaults(ops=[])
    for name, nargs, meta, text in (
            ("merge", 2, ("FIRST", "LAST"), "merge chapters FIRST to LAST"),
            ("divide", 2, ("N", "SELECTOR"), "divide chapter N where SELECTOR starts: "
                                             "\"Heading\" or text:\"start of a paragraph\""),
            ("end", 2, ("N", "SELECTOR"), "chapter N ends where SELECTOR starts"),
            ("exclude", "+", "N", "exclude chapters"),
            ("include", "+", "N", "include excluded chapters"),
            ("rename", 2, ("N", "TITLE"), "rename chapter N")):
        s.add_argument(f"--{name}", nargs=nargs, metavar=meta, action=_Op, dest=name,
                       help=text)
    s = with_wf("confirm-split", cmd_confirm_split, "cut the chapters, create the variant")
    s.add_argument("--mode", required=True, choices=list(MODES))
    s.add_argument("--level", choices=list(SUMMARY_LEVELS),
                   help="summary level, only with --mode summary (default extended)")
    s.add_argument("--lang", required=True)
    s.add_argument("--source-lang", required=True)
    s.add_argument("--split-hash", required=True)
    s.add_argument("--replace", metavar="V",
                   help="the variant abandoned at confirmation 2, deleted (only in "
                        "split_confirmed)")
    s.add_argument("--auto", action="store_true",
                   help="autonomous run: the split accepted without showing it, recorded "
                        "for the messages")
    s.add_argument("--lang-inferred", action="store_true",
                   help="with --auto: the user did not name the result language, it is "
                        "inferred from the request")
    with_wf("lexicon-candidates", cmd_lexicon_candidates, "candidates of the lexicon", True)
    s = with_wf("lexicon", cmd_lexicon, "import, show and correct the lexicon", True)
    s.set_defaults(ops=[])
    s.add_argument("--import", dest="import_", metavar="DRAFT",
                   help="the draft written by the lexicon selection (lexicon.draft.json)")
    s.add_argument("--show", choices=["all", "excluded"])
    for name, nargs, meta, text in (
            ("set", 2, ("N", "RENDERING"), "new rendering of term N"),
            ("keep", "+", "N", "leave term N unchanged (rendering = term)"),
            ("remove", "+", "N", "remove term N; the other numbers do not change"),
            ("add", 2, ("TERM", "RENDERING"), "add a term, followed by its --type"),
            ("type", None, "TYPE", "type of the --add before it: technical, proper_noun "
                                   "or acronym")):
        s.add_argument(f"--{name}", nargs=nargs, metavar=meta, action=_LexOp, dest=name,
                       help=text)
    s = with_wf("feasibility", cmd_feasibility, "feasibility of the result format", True)
    s.add_argument("--format", required=True, choices=list(RESULT_FORMATS))
    s = with_wf("estimate", cmd_estimate, "estimate of the chapters to process", True)
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--parallel", action="store_true", help="chapters processed by subagents")
    g.add_argument("--sequential", action="store_true",
                   help="chapters processed one at a time by the main thread")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--batch", type=int, metavar="N",
                   help="batch asked by the user, in chapters: the estimate of this step too")
    g.add_argument("--batch-words", type=int, metavar="W",
                   help="batch asked in words: converted to chapters, rounded up")
    s = with_wf("confirm-plan", cmd_confirm_plan, "register confirmation 2", True)
    s.add_argument("--format", required=True, choices=list(RESULT_FORMATS))
    s.add_argument("--name", required=True)
    s.add_argument("--dir", required=True)
    s.add_argument("--title")
    s.add_argument("--batch", type=int, metavar="N", help="batch asked by the user, in chapters")
    s.add_argument("--paper", choices=list(PAPERS), default="a4",
                   help="page of the DOCX: letter only if the user asks for it")
    s.add_argument("--no-notice", action="store_true",
                   help="no notice, only when the user asks for it explicitly")
    s.add_argument("--auto", action="store_true",
                   help="autonomous run: lexicon and defaults accepted without showing them, "
                        "recorded for the messages")
    s = with_wf("batch", cmd_batch, "change the batch of the next steps", True)
    s.add_argument("n", nargs="?", metavar="N|all", help="chapters per step, or all")
    s.add_argument("--words", type=int, metavar="W",
                   help="a batch of about W words, converted to chapters (rounded up)")
    s = with_wf("next", cmd_next, "chapters to process", True)
    s.add_argument("--takeover", action="store_true",
                   help="continue the step of this conversation although the lock is recent")
    with_wf("end-step", cmd_end_step, "end of a step: lock removed, data of the message", True)
    for name, func, text in (("prompt", cmd_prompt, "prompt of a processing"),
                             ("check", cmd_check, "self-check of a processing"),
                             ("verify", cmd_verify, "verdict of the main thread")):
        s = with_wf(name, func, text, True)
        s.add_argument("chapter")
        if name == "prompt":
            s.add_argument("--retry", action="store_true",
                           help="a new attempt: the defects of the previous one at the end")
    s = with_wf("failed", cmd_failed, "choices of confirmation 3 for the failed chapters; "
                                      "without options it prints them", True)
    s.add_argument("--retry", nargs="+", metavar="N", help="chapters to process again")
    s.add_argument("--keep-original", nargs="+", metavar="N",
                   help="chapters inserted in the source language, with a visible warning")
    s.add_argument("--abort", action="store_true",
                   help="stop without generating the result document")
    s.add_argument("--auto", action="store_true",
                   help="autonomous run: every failed chapter without a choice goes in the "
                        "source language (b), recorded for the messages")
    s = with_wf("harmonize", cmd_harmonize, "harmonization of the new terms", True)
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--plan", action="store_true")
    g.add_argument("--commit", action="store_true")
    with_wf("assemble", cmd_assemble, "assemble the document", True)
    with_wf("generate", cmd_generate, "generate the result document", True)
    s = sub.add_parser("archive", help="resume from a resume archive (<result>-resume.zip)")
    s.add_argument("--unpack", required=True, metavar="ZIP", help="the resume archive")
    s.add_argument("--source", required=True, help="the source document of the archive")
    s.add_argument("--reduced", action="store_true",
                   help="the user asked to install nothing: for a PDF, the reduced "
                        "extraction when the pdf group is missing")
    s.add_argument("--takeover", action="store_true",
                   help="go on although the lock of the root is recent: only when this "
                        "conversation took it (it ran extract before the archive)")
    s.set_defaults(func=cmd_archive)
    s = with_wf("clean", cmd_clean, "start a variant again (-v V) or delete the intermediate "
                                    "files of the document (--all)")
    s.add_argument("-v", help="the variant to delete")
    s.add_argument("--all", action="store_true", help="delete the whole work folder")
    return p


def main(argv):
    out = Out()
    try:
        args = build_parser().parse_args(argv)
        deps.activate()
        args.func(args, out)
    except Stop as e:
        lines = [f"reason: {e.reason}"] + [f"detail: {d}" for d in e.details]
        sys.stdout.write(render("STOP", lines, e.next_step))
        return EXIT_STOP
    except UsageError as e:
        sys.stdout.write(render("ERROR", [f"usage: {e.message}"], e.next_step))
        return EXIT_USAGE
    except SystemExit as e:  # --help
        return e.code if isinstance(e.code, int) else EXIT_OK
    except Exception as e:  # internal error
        tb = traceback.extract_tb(e.__traceback__)[-1]
        sys.stdout.write(render("ERROR", [f"internal: {type(e).__name__}: {e}",
                                          f"at: {Path(tb.filename).name}:{tb.lineno}"],
                                "tell the user that the skill hit an internal error, with "
                                "these two lines, and stop"))
        return EXIT_INTERNAL
    sys.stdout.write(render("OK", out.lines, out.next_step or "none"))
    return EXIT_OK
