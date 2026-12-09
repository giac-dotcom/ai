"""Harmonization of the new terms (§9.5): after the execution, a new term rendered in
different ways in at least two chapters gets one rendering.

`harmonize --plan` finds the conflicts in the `new_terms` of the reports, chooses the
winning rendering, backs up the chapters to change and records the plan in the state of
the variant. Subagents (or the main thread) change the chapters in place with
references/harmonize-fix.md. `harmonize --commit` checks the changed chapters again,
restores the backup of a chapter the change made worse, records the substitutions and
moves to `harmonized`. The variant state keeps everything under `harmonization`:

- `plan`: the conflicts of the last --plan, until --commit;
- `terms`: the substitutions applied, `{term, rendering, replaced: {cNN: [old, …]}}`;
- `not_applied`: `[term key, cNN]` of a fix undone or not made, never planned again;
- `warnings`: `[cNN, warning]` for the quality report and the final message.
"""

import shutil

from . import languages
from .constants import HARMONIZE_MIN_CHAPTERS, skill_dir
from .execute import chapter_ids, load_variant, unresolved
from .htmltree import parse
from .lexicon import found_in, prose_text, substring_language
from .output import Stop
from .store import read_json, write_bytes_atomic


def norm(text):
    return " ".join(str(text).split())


def key(text):
    """Terms and renderings compare without case and with the spaces reduced to one."""
    return norm(text).casefold()


def _require_end_of_execution(wf, vid, var, st, root):
    """executing with every chapter done, or with the failed ones inserted in the source
    language; failed_pending when every failed chapter has that choice and the user did
    not abort (§3.10, §4.4)."""
    if st["phase"] not in ("executing", "failed_pending"):
        raise Stop(f"variant {vid} is in phase {st['phase']}, not at the end of the execution",
                   "run status --source F and follow its next: line")
    missing = unresolved(var, root, st)
    if missing:
        raise Stop("chapters not done and without the choice of confirmation 3: "
                   + ", ".join(missing),
                   "run status --source F and follow its next: line")
    if st.get("aborted"):
        raise Stop("the user stopped at confirmation 3: no result document",
                   f"run failed -w {wf.path} -v {vid} and show confirmation 3 again only if "
                   "the user asks to go on")


def _done(var, root):
    """The chapters processed: those inserted in the source language are not harmonized
    (§9.5)."""
    return [c for c in chapter_ids(root) if var.chapter_done(c)]


def _lexicon_keys(var):
    lexicon = read_json(var.lexicon, [])
    return {key(e["term"]) for e in lexicon if isinstance(e, dict) and e.get("term")}


def new_terms(var, cids, lexicon_keys=()):
    """{term key: {"term": …, "chapters": {cNN: [rendering, …]}}} from the new_terms of the
    reports, in the order of the split. Malformed entries and terms of the lexicon (its
    rendering wins already) are skipped."""
    terms = {}
    for cid in cids:
        report = read_json(var.report(cid)) or {}
        notes = report.get("notes") if isinstance(report, dict) else None
        for t in (notes or {}).get("new_terms") or []:
            if not isinstance(t, dict):
                continue
            term, rendering = t.get("term"), t.get("rendering")
            if not (isinstance(term, str) and isinstance(rendering, str)
                    and term.strip() and rendering.strip()):
                continue
            k = key(term)
            if k in lexicon_keys:
                continue
            entry = terms.setdefault(k, {"term": norm(term), "chapters": {}})
            used = entry["chapters"].setdefault(cid, [])
            if key(rendering) not in {key(r) for r in used}:
                used.append(norm(rendering))
    return terms


def overlay(terms, harmonization):
    """The renderings after the committed harmonizations: an applied substitution counts
    as the winning rendering, a fix undone or not made drops the chapter from that term.
    So a plan made again after --commit never repeats them (§4.4, §9.5)."""
    for done in harmonization.get("terms", []):
        entry = terms.get(key(done["term"]))
        if not entry:
            continue
        for cid, olds in done["replaced"].items():
            used = entry["chapters"].get(cid)
            if used is None:
                continue
            gone = {key(o) for o in olds}
            kept = [r for r in used if key(r) not in gone]
            if key(done["rendering"]) not in {key(r) for r in kept}:
                kept.append(done["rendering"])
            entry["chapters"][cid] = kept
    for k, cid in harmonization.get("not_applied", []):
        if k in terms:
            terms[k]["chapters"].pop(cid, None)
    return terms


def find_conflicts(terms):
    """Terms with different renderings in at least HARMONIZE_MIN_CHAPTERS chapters. The
    rendering used in the most chapters wins; on a tie, the one that appears first in the
    order of the split. Each chapter with another rendering gets a fix."""
    conflicts = []
    for k, entry in terms.items():
        chapters = {cid: used for cid, used in entry["chapters"].items() if used}
        if len(chapters) < HARMONIZE_MIN_CHAPTERS:
            continue
        renderings = {}
        for cid, used in chapters.items():
            for r in used:
                renderings.setdefault(key(r), {"rendering": r, "chapters": []})
                if cid not in renderings[key(r)]["chapters"]:
                    renderings[key(r)]["chapters"].append(cid)
        if len(renderings) < 2:
            continue
        order = list(renderings)
        win = max(order, key=lambda rk: (len(renderings[rk]["chapters"]), -order.index(rk)))
        fixes = {}
        for cid, used in chapters.items():
            olds = [r for r in used if key(r) != win]
            if olds:
                fixes[cid] = olds
        conflicts.append({
            "key": k, "term": entry["term"], "rendering": renderings[win]["rendering"],
            "renderings": [renderings[rk] for rk in order], "fixes": fixes,
        })
    return conflicts


def _backup_paths(var, cid):
    folder = var.harmonize_backup
    return folder / f"{cid}.html", folder / f"{cid}.report.json"


def fixes_by_chapter(conflicts, cids):
    """{cNN: [(conflict, [old, …]), …]} in the order of the split."""
    out = {}
    for cid in cids:
        items = [(c, c["fixes"][cid]) for c in conflicts if cid in c["fixes"]]
        if items:
            out[cid] = items
    return out


def plan(wf, vid):
    """`harmonize --plan`. A plan already recorded (a resume before --commit) is printed
    again: its backups hold the chapters as they were before any fix, so none is copied
    again."""
    var, st, root = load_variant(wf, vid)
    harmonization = st.get("harmonization") or {}
    if st["phase"] == "harmonized":
        return {"done": True, "conflicts": [], "fixes": {}, "resumed": False,
                "terms": len(harmonization.get("terms", []))}
    _require_end_of_execution(wf, vid, var, st, root)
    cids = _done(var, root)
    resumed = harmonization.get("plan") is not None
    if resumed:
        conflicts = harmonization["plan"]
    else:
        terms = overlay(new_terms(var, cids, _lexicon_keys(var)), harmonization)
        conflicts = find_conflicts(terms)
    fixes = fixes_by_chapter(conflicts, cids)
    for cid in fixes:
        html_copy, report_copy = _backup_paths(var, cid)
        if not html_copy.exists():
            write_bytes_atomic(report_copy, var.report(cid).read_bytes())
            write_bytes_atomic(html_copy, var.processed_html(cid).read_bytes())
    if not resumed:
        harmonization["plan"] = conflicts
        st["harmonization"] = harmonization
        var.save_state(st)
    return {"done": False, "conflicts": conflicts, "fixes": fixes, "resumed": resumed,
            "variant": var, "state": st, "root": root}


def fix_prompt(wf, var, st, root, cid, items):
    """The prompt of the subagent that harmonizes one chapter."""
    titles = {c["id"]: c["title"] for c in root["split"]["chapters"]}
    lang = st["lang"]
    lines = [
        "You harmonize the renderings of some terms in one chapter for the "
        "document-translator skill. Work alone and never ask the user anything.",
        "",
        f"Read this file first and follow it exactly: "
        f"{skill_dir() / 'references' / 'harmonize-fix.md'}",
        "",
        f"Chapter {cid} \"{titles.get(cid, '')}\", already translated into "
        f"{languages.name(lang)} ({lang}).",
        f"File to change in place: {var.processed_html(cid)}",
        "",
        "Replacements:",
    ]
    for conflict, olds in items:
        old = " / ".join(f'"{o}"' for o in olds)
        lines.append(f"- source term \"{conflict['term']}\": replace the rendering {old} "
                     f"with \"{conflict['rendering']}\"")
    lines += ["", f"When you are done, reply with one line only: \"{cid} harmonized\"."]
    return "\n".join(lines)


def _section(path, cid):
    tree, _ = parse(path.read_text(encoding="utf-8"))
    body = tree.find("body")
    if body is None:
        return None
    return next((c for c in body.children if c.tag == "section" and c.get("id") == cid), None)


def commit(wf, vid):
    """`harmonize --commit`: for each chapter of the plan, unchanged → the fix was not
    made; changed → checked again (§9.2), restored from the backup if the check finds a
    defect, otherwise each replacement counts as applied when its rendering is in the
    chapter. The state is saved before the backups are deleted."""
    from .execute import run_checks
    var, st, root = load_variant(wf, vid)
    harmonization = st.get("harmonization") or {}
    if st["phase"] == "harmonized":
        shutil.rmtree(var.harmonize_backup, ignore_errors=True)
        return {"done": True, "terms": len(harmonization.get("terms", [])), "restored": [],
                "warnings": []}
    _require_end_of_execution(wf, vid, var, st, root)
    conflicts = harmonization.get("plan")
    if conflicts is None:
        raise Stop("the harmonization has no plan yet",
                   f"run harmonize -w {wf.path} -v {vid} --plan")
    cids = _done(var, root)
    fixes = fixes_by_chapter(conflicts, cids)
    for cid in fixes:
        if not _backup_paths(var, cid)[0].exists():
            raise Stop(f"the backup of {cid} is missing from {var.harmonize_backup}",
                       "tell the user that the harmonization cannot be checked without its "
                       "backups, and stop")
    substring = substring_language(st["lang"])
    applied = {done["key"]: done for done in harmonization.get("terms", [])}
    not_applied = list(harmonization.get("not_applied", []))
    warnings, restored = [], []

    def skip(cid, items, why):
        for conflict, olds in items:
            not_applied.append([conflict["key"], cid])
            old = " / ".join(f'"{o}"' for o in olds)
            warnings.append([cid, f'harmonization {why}: "{conflict["term"]}" stays {old} '
                                  f'instead of "{conflict["rendering"]}"'])

    for cid, items in fixes.items():
        html_copy, report_copy = _backup_paths(var, cid)
        if var.processed_html(cid).read_bytes() == html_copy.read_bytes():
            skip(cid, items, "not made, the chapter did not change")
            continue
        _var, report, _root = run_checks(wf, vid, cid, "verify")
        if report["status"] != "ok" or report["checks"]["outcome"] == "defects":
            write_bytes_atomic(var.processed_html(cid), html_copy.read_bytes())
            write_bytes_atomic(var.report(cid), report_copy.read_bytes())
            restored.append(cid)
            skip(cid, items, f"undone, the change brought a defect "
                             f"({report['reason'] or 'failed'}); backup restored")
            continue
        text = prose_text(_section(var.processed_html(cid), cid))
        for conflict, olds in items:
            if found_in(text, conflict["rendering"], substring):
                done = applied.setdefault(conflict["key"], {
                    "key": conflict["key"], "term": conflict["term"],
                    "rendering": conflict["rendering"], "replaced": {}})
                done["replaced"][cid] = olds
            else:
                skip(cid, [(conflict, olds)], "not made, the new rendering is not in the "
                                              "chapter")
    harmonization.pop("plan", None)
    harmonization["terms"] = list(applied.values())
    harmonization["not_applied"] = not_applied
    harmonization["warnings"] = harmonization.get("warnings", []) + warnings
    st["harmonization"] = harmonization
    st["phase"] = "harmonized"
    var.save_state(st)
    shutil.rmtree(var.harmonize_backup, ignore_errors=True)
    return {"done": False, "terms": len(harmonization["terms"]), "restored": restored,
            "warnings": warnings}
