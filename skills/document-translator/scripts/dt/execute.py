"""next, prompt, check, verify (§3.8, §8.2, §8.4, §8.5, §9.7)."""

import json
from datetime import date, timedelta

from . import languages, lock
from .checks import compare
from .constants import (CLEANUP_DAYS, MAX_SUBAGENTS, RETRY_DEFECTS_MAX, SELF_CHECK_ROUNDS,
                        SUMMARY_LEVELS, SUMMARY_LEXICON_MIN_OCCURRENCES, skill_dir)
from .modes import needs_lexicon, pair_factor
from .htmltree import page, parse
from .normalize import normalize
from .output import Stop, UsageError
from .store import read_json, write_json, write_text_atomic


def chapter_ids(root_state):
    return [c["id"] for c in (root_state.get("split") or {}).get("chapters", [])]


def load_variant(wf, vid):
    var = wf.variant(vid)
    st = var.load_state()
    root = wf.load_state()
    if (root.get("split") or {}).get("fingerprint") != st.get("split_fingerprint"):
        raise Stop(f"variant {vid} was made with a split different from the current one",
                   f"run status --source F and follow its next: line")
    return var, st, root


def dt_cmd(*args):
    return "python3 " + str(skill_dir() / "scripts" / "dt.py") + " " + " ".join(str(a) for a in args)


def todo(var, root):
    return [cid for cid in chapter_ids(root) if not var.chapter_done(cid)]


def failed(var, cid):
    """A chapter not done that has a report (failed, or with defects at the verdict), or
    one redistributed after a failure whose report is now report.prev.json (§4.5)."""
    if var.chapter_done(cid):
        return False
    return var.report(cid).exists() or var.report_prev(cid).exists()


def choices(st):
    """The choices of confirmation 3 by chapter: retry or keep_original (§3.10, §4.4)."""
    return dict(st.get("failed_choices") or {})


def unresolved(var, root, st):
    """Chapters not done and without the choice keep_original: a chapter inserted in the
    source language counts as resolved (§4.7)."""
    keep = {c for c, v in choices(st).items() if v == "keep_original"}
    return [c for c in todo(var, root) if c not in keep]


def distributable(var, root, st):
    """The chapters next may give to a step (§8.7): not done, never with keep_original,
    and after the first confirmation 3 only those with retry. compose, next and the
    next: line of verify all start from here."""
    left = unresolved(var, root, st)
    if st.get("failed_confirmation_reached"):
        retry = {c for c, v in choices(st).items() if v == "retry"}
        left = [c for c in left if c in retry]
    return left


def compose(var, root, st=None, batch=None):
    """The chapters of a step (§8.7): the distributable chapters, the failed ones first,
    then the others in the order of the split, up to the batch."""
    st = st if st is not None else var.load_state()
    left = distributable(var, root, st)
    order = [c for c in left if failed(var, c)] + [c for c in left if not failed(var, c)]
    return order[:batch] if batch else order


def retry_due(st, cid):
    """A chapter whose automatic retry is granted in this step (due) or started by
    prompt --retry (running), and not verified yet."""
    return (st.get("auto_retry") or {}).get(cid) in ("due", "running")


def failed_in_step(var, st):
    """Chapters of the step list already processed in this step without success, their
    automatic retry included: a redistributed failed chapter has no report until its
    verdict (§4.5, §8.7), and one whose automatic retry is due is still to process."""
    return [c for c in st.get("step_chapters") or []
            if not var.chapter_done(c) and var.report(c).exists() and not retry_due(st, c)]


def pending_in_step(var, st, left):
    """Chapters of the step still to process: without a report, or with the automatic
    retry due."""
    return [c for c in st.get("step_chapters") or []
            if c in left and (not var.report(c).exists() or retry_due(st, c))]


def needs_retry_prompt(st, cid):
    """The prompt of these chapters is prompt --retry: the choice retry of confirmation 3
    (§3.8), or the automatic retry due in this step (§8.6)."""
    return choices(st).get(cid) == "retry" or retry_due(st, cid)


def new_step_list(st, chapters):
    """The step list replaced or emptied: the automatic retries belong to the step."""
    st["step_chapters"] = chapters
    st["auto_retry"] = {}


def chapters_for_words(var, root, st, words, batch_order=None):
    """A batch asked in words (§8.7): the chapters of the next step, in its order, until
    their words reach `words`; a chapter reached in part counts whole (rounded up)."""
    order = batch_order if batch_order is not None else compose(var, root, st)
    size = {c["id"]: c.get("words", 0) for c in root["split"]["chapters"]}
    total = 0
    for n, cid in enumerate(order, 1):
        total += size[cid]
        if total >= words:
            return n
    return max(len(order), 1)


def step_words(root, chapters):
    size = {c["id"]: c.get("words", 0) for c in root["split"]["chapters"]}
    return sum(size[c] for c in chapters)


def next_step(wf, vid, takeover=False):
    """next (§3.8, §8.7): a new step, the step continued with --takeover, the end of a
    step, or the end of the execution. A recent lock stops before anything is written."""
    var, st, root = load_variant(wf, vid)
    if st["phase"] == "failed_pending":
        raise Stop(f"variant {vid} waits for confirmation 3 (failed chapters)",
                   f"run failed -w {wf.path} -v {vid} and show confirmation 3 "
                   "(references/execution.md)")
    if st["phase"] not in ("plan_confirmed", "executing"):
        raise Stop(f"variant {vid} is in phase {st['phase']}, not in execution",
                   f"run status --source F and follow its next: line")
    total = len(chapter_ids(root))
    recent = lock.recent(var.lock)
    step = list(st.get("step_chapters") or [])
    # the step goes on with a recent lock or --takeover: a failed chapter already
    # distributed in it is not distributed again
    same_step = recent or takeover
    left = distributable(var, root, st)
    if same_step:
        done_in_step = failed_in_step(var, st)
        left = [c for c in left if c not in done_in_step]
    res = {"variant": var, "state": st, "total": total, "batch": st.get("batch"),
           "chapters": [], "kind": "none_left", "retry": []}
    if not left:
        # nothing to distribute: the step list is emptied and the lock removed unchecked;
        # failed chapters without the choice keep_original wait for confirmation 3
        new_step_list(st, [])
        res["failed"] = unresolved(var, root, st)
        res["kept"] = [c for c in todo(var, root) if c not in res["failed"]]
        if res["failed"]:
            st["phase"] = "failed_pending"
            res["first_confirmation"] = not st.get("failed_confirmation_reached")
            st["failed_confirmation_reached"] = True
        else:
            st["phase"] = "executing"
        var.save_state(st)
        lock.release(var.lock)
        return res
    if recent and not takeover:
        raise Stop(lock.stop_reason(f"the execution of variant {vid}", var.lock),
                   lock.TAKEOVER.replace("the same command", "next"))
    if takeover and step:
        pending = pending_in_step(var, st, left)
        lock.write(var.lock)
        if st["phase"] != "executing":
            st["phase"] = "executing"
            var.save_state(st)
        res["kind"] = "continued" if pending else "step_over"
        res["chapters"] = pending
        res["retry"] = [c for c in pending if needs_retry_prompt(st, c)]
        return res
    # a new step: after end-step, at a resume, or with an abandoned lock (§4.7, §8.7)
    chapters = compose(var, root, st, st.get("batch"))
    for cid in chapters:
        if var.report(cid).exists():  # a failed chapter distributed again (§4.5)
            var.report(cid).replace(var.report_prev(cid))
    new_step_list(st, chapters)
    st["phase"] = "executing"
    var.save_state(st)
    lock.write(var.lock)
    res["kind"] = "new"
    res["chapters"] = chapters
    res["retry"] = [c for c in chapters if needs_retry_prompt(st, c)]
    return res


def end_step(wf, vid):
    """end-step (§3.8): lock removed, step list emptied, the data of the end-step message;
    the chapters failed in this step are read before the list is emptied."""
    var, st, root = load_variant(wf, vid)
    if st["phase"] != "executing":
        raise Stop(f"variant {vid} is in phase {st['phase']}, not in execution",
                   f"run status --source F and follow its next: line")
    failed_here = [c for c in st.get("step_chapters") or []
                   if not var.chapter_done(c) and var.report(c).exists()]
    new_step_list(st, [])
    var.save_state(st)
    lock.release(var.lock)
    ids = chapter_ids(root)
    order = compose(var, root, st)
    titles = {c["id"]: c["title"] for c in root["split"]["chapters"]}
    return {"variant": var, "state": st, "done": sum(1 for c in ids if var.chapter_done(c)),
            "total": len(ids), "resume_from": (order[0], titles[order[0]]) if order else None,
            "remaining": len(order), "batch": st.get("batch"), "failed": failed_here,
            "titles": titles, "cleanup": date.today() + timedelta(days=CLEANUP_DAYS)}


def verified(var, cid):
    """The report of the chapter was written by verify, the verdict of the main thread:
    the check of a subagent writes one too, before the chapter is verified (§8.5)."""
    report = read_json(var.report(cid)) if var.report(cid).exists() else None
    return isinstance(report, dict) and report.get("checked_by") == "verify"


def unverified_in_step(var, st, left):
    """Chapters of the step the main thread has not verified yet: still to process (as
    pending_in_step), or processed and checked by their subagent only (ticket 53, F1)."""
    pending = pending_in_step(var, st, left)
    return pending + [c for c in st.get("step_chapters") or []
                      if c not in pending and var.report(c).exists() and not verified(var, c)]


def step_after_verify(var, root):
    """What follows a verdict: more chapters of the step, the end of the batch, or next."""
    st = var.load_state()
    step = st.get("step_chapters") or []
    left = distributable(var, root, st)
    if not step:
        return "next" if not left else "more"
    if unverified_in_step(var, st, left):
        return "more"
    outside = [c for c in left if c not in step]
    return "end_step" if outside else "next"


def record_verdict(var, cid, ok):
    """After the verdict of verify (§3.10, §8.6): the choice retry goes, whatever the
    outcome. A failure gets one automatic retry in the step, unless it was already the
    automatic retry (started by prompt --retry) or the retry chosen at confirmation 3.
    Returns True when the automatic retry is due."""
    st = var.load_state()
    chosen = choices(st)
    was_choice = chosen.get(cid) == "retry"
    if was_choice:
        del chosen[cid]
        st["failed_choices"] = chosen
    auto = dict(st.get("auto_retry") or {})
    grant = False
    if cid in auto and (ok or auto[cid] == "running"):
        auto[cid] = "used"  # the verdict of the automatic retry
    elif not ok and not was_choice and auto.get(cid) in (None, "due"):
        auto[cid] = "due"  # also a verify run again before the retry started
        grant = True
    st["auto_retry"] = auto
    var.save_state(st)
    return grant


def chapter_arg(root, value):
    """A chapter named at confirmation 3: its number (3, 03) or its id (c03)."""
    text = str(value).strip().lower()
    digits = text[1:] if text.startswith("c") else text
    if not digits.isdigit():
        raise UsageError(f"{value} is not a chapter: give its number (3) or its id (c03)")
    for cid in chapter_ids(root):
        if int(cid[1:]) == int(digits):
            return cid
    raise Stop(f"{value} is not a chapter of the confirmed split",
               "use the chapters of the failed: lines")


def reason(var, cid):
    """The short reason of a failure (§9.7), from report.json or report.prev.json."""
    for path in (var.report(cid), var.report_prev(cid)):
        report = read_json(path)
        if isinstance(report, dict):
            return report.get("reason") or "the processing reported failed"
    return "no report"


def register_failed(wf, vid, retry=(), keep=(), abort=False, auto=False):
    """failed (§3.10): the choices of confirmation 3 for the failed chapters, only in
    failed_pending. A new choice for a chapter replaces the old one; --retry or
    --keep-original removes aborted, --abort keeps the choices registered. At least one
    retry brings the variant back to executing. Without choices nothing is written.
    auto (§3.12): (b) for every failed chapter without a choice, recorded for the
    messages; it also removes aborted (the autonomous run answers confirmation 3)."""
    var, st, root = load_variant(wf, vid)
    if st["phase"] != "failed_pending":
        raise Stop(f"variant {vid} is in phase {st['phase']}: confirmation 3 is not waiting",
                   f"run status --source F and follow its next: line")
    if auto:
        keep = unresolved(var, root, st)
    retry = [chapter_arg(root, x) for x in retry]
    keep = [chapter_arg(root, x) for x in keep]
    both = sorted(set(retry) & set(keep))
    if both:
        raise UsageError(f"{', '.join(both)} cannot be both retried and kept in the source "
                         "language: give one choice per chapter")
    failed_now = todo(var, root)
    wrong = [c for c in retry + keep if c not in failed_now]
    if wrong:
        raise Stop(f"{', '.join(sorted(set(wrong)))} did not fail: there is nothing to choose",
                   f"use the chapters of the failed: lines of failed -w {wf.path} -v {vid}")
    chosen = choices(st)
    for cid in retry:
        chosen[cid] = "retry"
    for cid in keep:
        chosen[cid] = "keep_original"
    if retry or keep:
        st["failed_choices"] = chosen
        st.pop("aborted", None)
    if abort:
        st["aborted"] = True
    if retry:
        st["phase"] = "executing"
    if auto:
        _record_kept(st, root, keep)
    if retry or keep or abort or auto:
        var.save_state(st)
    return {"variant": var, "state": st, "root": root, "retry": retry, "keep": keep,
            "failed": unresolved(var, root, st), "kept": [c for c in failed_now
                                                       if chosen.get(c) == "keep_original"]}


def _record_kept(st, root, keep):
    """§3.12: the chapters that the autonomous run put in the source language, with the
    ones of an earlier confirmation 3 of the same run not reported yet."""
    from . import auto, languages
    st.pop("aborted", None)
    chapters = auto.pending_chapters(st, "keep_original")
    chapters += [c for c in keep if c not in chapters]
    if not chapters:
        return
    titles = {c["id"]: c["title"] for c in root["split"]["chapters"]}
    names = ", ".join(f"{c} «{titles[c]}»" for c in chapters)
    auto.record(st, "keep_original", f"confirmation 3: {names} inserted in the language of "
                                     f"the source ({languages.name(root['source_lang'])}), "
                                     "with a visible warning", chapters=chapters)


def set_batch(wf, vid, value=None, words=None):
    """batch (§8.7): the batch of the next steps, None for all the remaining chapters;
    `words` converts a batch asked in words into chapters first."""
    var, st, root = load_variant(wf, vid)
    if st["phase"] == "split_confirmed":
        raise Stop("the plan is not confirmed yet: the batch goes with confirmation 2",
                   "pass --batch N to estimate and to the confirm-plan of confirmation 2")
    if st["phase"] not in ("plan_confirmed", "executing", "failed_pending"):
        raise Stop(f"variant {vid} is in phase {st['phase']}: no chapter is left to process",
                   f"run status --source F and follow its next: line")
    if words is not None:
        value = chapters_for_words(var, root, st, words)
    st["batch"] = value
    var.save_state(st)
    return var, st, root, value


# defects that only say the processing did not finish: an error or a timeout is retried
# with the same input (§8.6)
UNFINISHED = ("output chapter missing", "notes.json missing")


def previous_defects(var, cid):
    """The defects of the previous attempt, from report.json or, if it is missing, from
    report.prev.json (§8.2); none when the attempt did not finish."""
    report = read_json(var.report(cid))
    if not isinstance(report, dict):
        report = read_json(var.report_prev(cid))
    if not isinstance(report, dict):
        return []
    defects = (report.get("checks") or {}).get("defects") or []
    return [d for d in defects if d not in UNFINISHED]


def start_retry(var, st, cid):
    """prompt --retry: the automatic retry due is now running, and the report of the
    failure becomes report.prev.json, so the new processing starts from zero (§4.5,
    §9.7)."""
    auto = dict(st.get("auto_retry") or {})
    if auto.get(cid) == "due":
        auto[cid] = "running"
        st["auto_retry"] = auto
        var.save_state(st)
    if var.report(cid).exists():
        var.report(cid).replace(var.report_prev(cid))


def build_prompt(wf, vid, cid, retry=False):
    var, st, root = load_variant(wf, vid)
    if cid not in chapter_ids(root):
        raise Stop(f"{cid} is not a chapter of the confirmed split", "use an id printed by next")
    if retry and var.chapter_done(cid):
        raise Stop(f"{cid} is done: there is nothing to retry",
                   "follow the next: line of the last verify or next")
    tail = []
    if retry:
        defects = previous_defects(var, cid)
        start_retry(var, st, cid)
        if defects:
            tail = ["", "This is a new attempt: the previous one failed with these defects. "
                        "Process the chapter from zero and avoid them:",
                    *[f"- {d}" for d in defects[:RETRY_DEFECTS_MAX]]]
            if len(defects) > RETRY_DEFECTS_MAX:
                tail.append(f"- and {len(defects) - RETRY_DEFECTS_MAX} more of the same kinds")
    # the folder of the output chapter exists before the processing writes it: an agent
    # without subagents may write it with the shell, which does not create folders
    var.processed.mkdir(parents=True, exist_ok=True)
    strings = read_json(var.strings) or {}
    meta = root.get("metadata", {})
    lang, src = st["lang"], root["source_lang"]
    chapter = next(c for c in root["split"]["chapters"] if c["id"] == cid)
    refs = skill_dir() / "references"
    outline = []
    for c in root["split"]["chapters"]:
        first = c.get("first_id") or c["heading_id"]
        target = f"starts at #{first}" if first else "no link target"
        outline.append(f"- {c['id']}: {c['title']} ({target})")
    if st["mode"] == "summary":
        level = st["level"]
        share = round(SUMMARY_LEVELS[level] * 100)
        task = (f"Task: summary at the {level} level (the prose of every subsection down to "
                f"about {share}% of the words of the source) in {languages.name(lang)} "
                f"({lang}) of chapter {cid}")
        mode_file = "mode-summary.md"
    else:
        task = f"Task: full translation into {languages.name(lang)} ({lang}) of chapter {cid}"
        mode_file = "mode-full.md"
    lexicon = ([f"Lexicon (read only; apply it as chapter-rules.md says): {var.lexicon}"]
               if needs_lexicon(st, src) else
               ["Lexicon: none, the summary is in the language of the source."])
    return "\n".join([
        f"You are processing one chapter for the document-translator skill. Work alone and "
        f"never ask the user anything.",
        "",
        f"{task} \"{chapter['title']}\" of the document \"{meta.get('title', '')}\".",
        f"Source language: {languages.name(src)} ({src}). "
        f"Result language: {languages.name(lang)} ({lang}), direction {languages.direction(lang)}.",
        "",
        "Read these two files first and follow them exactly:",
        f"- {refs / 'chapter-rules.md'}",
        f"- {refs / mode_file}",
        "",
        f"Input chapter (read only): {wf.chapter(cid)}",
        f"Output chapter (write): {var.processed_html(cid)}",
        f"Notes (write after the output chapter): {var.notes(cid)}",
        *lexicon,
        "",
        f"Self-check, after writing both files: {dt_cmd('check', '-w', wf.path, '-v', vid, cid)}",
        f"If it reports defects, fix the output chapter in place (do not rewrite it from "
        f"scratch) and run the self-check again: at most {SELF_CHECK_ROUNDS} rounds.",
        "",
        f"Document title in {languages.name(lang)}: {strings.get('title', meta.get('title', ''))}",
        "Confirmed split (chapter ids, titles and the first id of each chapter), to understand "
        "where the #cNN-… links point:",
        *outline,
        "",
        f"When you are done, reply with one line only: \"{cid} ok {var.processed_html(cid)}\" "
        f"or \"{cid} failed {var.processed_html(cid)}\".",
        *tail,
    ])


def _read_notes(var, cid, defects):
    path = var.notes(cid)
    if not path.exists():
        defects.append("notes.json missing")
        return {}
    try:
        notes = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        defects.append(f"notes.json is not valid JSON: {e}")
        return {}
    if not isinstance(notes, dict) or notes.get("status") not in ("ok", "failed"):
        defects.append('notes.json: "status" must be "ok" or "failed"')
        return notes if isinstance(notes, dict) else {}
    return notes


def _section(tree, cid):
    body = tree.find("body")
    if body is None:
        return None
    return next((c for c in body.children if c.tag == "section" and c.get("id") == cid), None)


def _previous_repairs(var, cid):
    """Repairs already made by an earlier check of the same processing: a later check
    finds nothing left to repair, and the count must not drop (§8.5, §9.7)."""
    old = read_json(var.report(cid))
    if not isinstance(old, dict) or old.get("chapter") != cid:
        return []
    return list((old.get("checks") or {}).get("repairs") or [])


def run_checks(wf, vid, cid, by):
    """Normalization, structural defects (§6.4), comparison with the cut chapter and
    repairs (§9.2, §9.3), report.json written last (§4.5, §9.7)."""
    var, st, root = load_variant(wf, vid)
    if cid not in chapter_ids(root):
        raise Stop(f"{cid} is not a chapter of the confirmed split", "use an id printed by next")
    lang = st["lang"]
    defects, warnings = [], []
    repairs = _previous_repairs(var, cid)
    found = None
    out = var.processed_html(cid)
    if not out.exists():
        defects.append("output chapter missing")
    else:
        tree, parse_defects = parse(out.read_text(encoding="utf-8"))
        defects.extend(parse_defects)
        body = tree.find("body")
        title_node = tree.find("title")
        title = " ".join(title_node.text_content().split()) if title_node else ""
        if body is None or (not body.text_content().strip() and not body.find_all("img")):
            defects.append("<body> is empty")
        else:
            sections = [c for c in body.children if c.tag == "section"]
            if not sections:
                defects.append(f'<section id="{cid}"> missing')
            elif sections[0].get("id") != cid:
                defects.append(f'the section has id "{sections[0].get("id")}" instead of "{cid}"')
            if not parse_defects and not defects:
                normalize(body, targets=None, section_id=cid)
                src_tree, _ = parse(wf.chapter(cid).read_text(encoding="utf-8"))
                source_lang = root.get("source_lang")
                found = compare(_section(src_tree, cid), _section(tree, cid),
                                mode=st["mode"], source_lang=source_lang, lang=lang,
                                level=st.get("level"),
                                factor=pair_factor(source_lang, lang))
                repairs += [r for r in found.repairs if r not in repairs]
                defects += found.defects
                warnings += found.warnings
                if needs_lexicon(st, source_lang) and var.lexicon.exists():
                    # §9.4: every term in a full translation, the terms with at least 3
                    # occurrences in the chapter in a summary into another language
                    from .lexicon import lexicon_warnings, load_lexicon
                    least = SUMMARY_LEXICON_MIN_OCCURRENCES if st["mode"] == "summary" else 1
                    warnings += lexicon_warnings(_section(src_tree, cid), _section(tree, cid),
                                                 load_lexicon(var), source_lang, lang,
                                                 min_occurrences=least)
                write_text_atomic(out, page(body.children, title, lang=lang,
                                            direction=languages.direction(lang)))
    notes = _read_notes(var, cid, defects)
    status = notes.get("status") if notes.get("status") in ("ok", "failed") else "failed"
    if not out.exists():
        status = "failed"
    # short reason for confirmation 3 (§9.7): the other defects, then the summary of
    # the comparison
    reason = "; ".join([d for d in defects if found is None or d not in found.defects][:3]
                       + ([found.reason()] if found is not None and found.defects else []))
    if status == "failed" and not reason:
        reason = "the processing reported failed"
    outcome = "defects" if defects else ("warnings" if warnings else "ok")
    report = {
        "chapter": cid,
        "status": status,
        "notes": {"new_terms": notes.get("new_terms", []), "warnings": notes.get("warnings", [])},
        "checks": {"outcome": outcome, "repairs": repairs, "defects": defects,
                   "warnings": warnings},
        "reason": reason,
        "checked_by": by,
    }
    write_json(var.report(cid), report)
    return var, report, root


def progress(var, root, cid, report):
    """The progress line of verify: the chapters done, those of the current step only once
    verified, not when the check of their subagent wrote a report (ticket 53, F1)."""
    ids = chapter_ids(root)
    step = set(var.load_state().get("step_chapters") or [])
    done = sum(1 for c in ids if var.chapter_done(c) and (c not in step or verified(var, c)))
    ok = report["status"] == "ok" and report["checks"]["outcome"] != "defects"
    return (f"{cid} done, {done}/{len(ids)}" if ok else f"{cid} failed"), done, len(ids)


NEXT_PARALLEL = (f"start one subagent per chapter of chapters:, at most {MAX_SUBAGENTS} at a "
                 "time, each with the text printed by prompt -w {wf} -v {v} <chapter> between "
                 "the markers (adding --retry for the chapters of retry:), passed verbatim "
                 "(without subagents, process them yourself one "
                 "after the other with the same text); after each one returns run verify -w "
                 "{wf} -v {v} <chapter>, write its progress line and follow its next: line")
