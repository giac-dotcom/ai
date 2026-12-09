"""Start with a previous run, resume and cleanup (§3.3, §4.7, §4.9, §14.4).

status deletes the work folders untouched for CLEANUP_DAYS, refuses to resume a run of
another major version or made with another extractor, and describes the variant to
resume; clean is "start again" (-v V) and "delete the intermediate files" (--all).
"""

import os
import re
import shutil
import time
from pathlib import Path

from . import lock
from .constants import CLEANUP_DAYS, SKILL_VERSION, cache_root
from .output import Stop

# §4.2: a work folder is CACHE/<first 12 hex characters of the SHA-256 of the source>
WORK_FOLDER_NAME = re.compile(r"^[0-9a-f]{12}$")
# a variant id is a plain name: full-it, summary-extended-en, full-zh-hant
VARIANT_NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)+$")

# §3.3: where a variant stopped, in words, and the confirmation it waits for
STOPPED_AT = {
    "split_confirmed": ("the preparation, before confirmation 2", "confirmation 2"),
    "plan_confirmed": ("the start of the execution", None),
    "executing": ("the execution", None),
    "failed_pending": ("confirmation 3 (failed chapters)", "confirmation 3"),
    "harmonized": ("the finish: assembly", None),
    "assembled": ("the finish: generation", None),
}


def last_activity(path: Path) -> float:
    """The newest modification time in the folder, without following links (§4.9)."""
    newest = path.lstat().st_mtime
    for root, dirs, files in os.walk(path, followlinks=False):
        for name in dirs + files:
            try:
                newest = max(newest, os.lstat(os.path.join(root, name)).st_mtime)
            except OSError:
                pass
    return newest


def cleanup(keep: Path):
    """Delete the work folders untouched for more than CLEANUP_DAYS (§4.9). deps/, fonts/
    and the files of the cache root are never touched; `keep`, the work folder of the
    document status is opening, is spared. Returns the number of folders deleted."""
    root = cache_root()
    if not root.is_dir():
        return 0
    limit = time.time() - CLEANUP_DAYS * 86400
    deleted = 0
    for p in root.iterdir():
        if not WORK_FOLDER_NAME.match(p.name) or p.is_symlink() or not p.is_dir():
            continue
        if p.resolve() == keep.resolve():
            continue
        try:
            if last_activity(p) >= limit:
                continue
        except OSError:
            continue
        shutil.rmtree(p, ignore_errors=True)
        deleted += 1
    return deleted


def major(version):
    return str(version or "").split(".")[0]


def restart_next(wf):
    return (f"tell the user in one message, with the reason in their words, and propose to "
            f"start again (the work done is lost; the result documents already written "
            f"stay); if they agree run clean -w {wf.path} --all, then status --source F "
            "again; otherwise stop")


def check_version(wf, state):
    """§3.3, §14.4: a run of another major version is never resumed; a minor or a patch
    is."""
    started = state.get("skill_version")
    if started and major(started) != major(SKILL_VERSION):
        raise Stop(f"the work on this document was started with version {started} of the "
                   f"skill, this is version {SKILL_VERSION}: a run of another major version "
                   "cannot be resumed", restart_next(wf))


def check_extractor(wf, state):
    """§3.3: with an extractor other than the registered one the run is not resumed."""
    from .extract import expected_extractor
    registered = (state.get("extractor") or {}).get("name")
    expected = expected_extractor(state.get("source_format"))
    if registered and expected and registered != expected:
        raise Stop(f"the document was extracted with {registered}, and here it would be "
                   f"extracted with {expected}: the chapters would not match, the run "
                   "cannot be resumed", restart_next(wf))


def extraction_pandoc(state):
    """The version of the pandoc the document was extracted with: recorded since ticket
    53; before, the version of the extractor when it is pandoc."""
    if state.get("extraction_pandoc"):
        return state["extraction_pandoc"]
    ext = state.get("extractor") or {}
    return ext.get("version") if ext.get("name") == "pandoc" else None


def check_extraction_pandoc(wf, state):
    """§3.3: a confirmed split extracted again (archive --unpack) with another version of
    pandoc gives other chapters and other ids (notes, id-map.json): the run is not
    resumed. When the pandoc group of this version of the skill has the version of the
    run, installing it first is enough (ticket 53, F49)."""
    from . import deps
    registered = extraction_pandoc(state)
    if not registered:
        return
    found = deps.pandoc()
    here = found.version if found is not None else None
    if here == registered:
        return
    reason = (f"the document was extracted with pandoc {registered}, and here it would be "
              f"extracted with {f'pandoc {here}' if here else 'no pandoc'}: the chapters "
              "would not match")
    if registered == deps.PANDOC_VERSION and not deps.pandoc_ready():
        raise Stop(f"{reason} until the pandoc group of the skill is installed",
                   "unless install pandoc was already tried in this conversation or the user "
                   "asked you not to install anything: tell the user in one line, without "
                   "asking, that you install pandoc "
                   f"({deps.announcement('pandoc')}), run install pandoc -w {wf.path} "
                   "(without following its next: line), then this archive --unpack again. "
                   f"Otherwise the run cannot be resumed: {restart_next(wf)}")
    raise Stop(f"{reason}, the run cannot be resumed", restart_next(wf))


def pick_pending(candidates):
    """Among the incomplete variants of the current split, the one touched last."""
    if not candidates:
        return None
    return max(candidates, key=lambda c: last_activity(c[0].path))


def stopped_at(var, st, root=None):
    phase = st["phase"]
    if phase == "executing" and var.harmonize_backup.is_dir():
        return "the finish: harmonization", None
    if phase == "split_confirmed" and not preparation_done(var, st, root or {}):
        # the preparation is still going on: confirmation 2 has not been shown yet
        # (ticket 53, F10)
        return STOPPED_AT[phase][0], None
    return STOPPED_AT.get(phase, (phase, None))


def preparation_done(var, st, root):
    """The phrases translated and, when the variant needs one, the lexicon imported: what
    confirmation 2 shows, besides feasibility and estimate that print without asking."""
    from .modes import needs_lexicon
    if not var.strings_draft.exists():
        return False
    return var.lexicon.exists() or not needs_lexicon(st, root.get("source_lang"))


# -- clean (§3.3 point 5, §4.9)

def work_folder(path) -> Path:
    """The work folder given to clean, only if it is one of the skill: a folder named by a
    fingerprint right inside the cache root. Nothing else is ever deleted."""
    p = Path(path).expanduser()
    if p.is_symlink() or not WORK_FOLDER_NAME.match(p.name) or \
            p.resolve().parent != cache_root().resolve():
        raise Stop(f"{p} is not a work folder of the skill",
                   "run status --source F and use the work_folder: it prints")
    return p.resolve()


def _recent(path):
    return path.exists() and lock.recent(path)


def clean(path, vid=None, everything=False):
    """-v V deletes one variant; --all the whole work folder. A recent lock stops (§4.9);
    there is no --takeover. deps/ and fonts/ are outside the work folder."""
    from .store import WorkFolder, folder_size, human_size, read_json
    wf = WorkFolder(work_folder(path))
    state = read_json(wf.state_path, {}) if wf.path.is_dir() else {}
    source = (state.get("session") or {}).get("source")
    if everything:
        if not wf.path.is_dir():
            return {"deleted": None, "source": source, "wf": wf}
        locks = [("the root (extraction and confirmation 1)", wf.lock)]
        base = wf.path / "variants"
        if base.is_dir():
            locks += [(f"variant {p.name}", p / "lock") for p in sorted(base.iterdir())]
        for what, path_ in locks:
            if _recent(path_):
                raise Stop(lock.stop_reason(f"{what} of this document", path_),
                           "tell the user in one message that another conversation is "
                           "working on this document and that nothing was deleted; stop")
        size = human_size(folder_size(wf.path))
        shutil.rmtree(wf.path)
        return {"deleted": size, "source": source, "wf": wf}
    if not VARIANT_NAME.match(vid or ""):
        raise Stop(f"{vid} is not a variant id",
                   f"run status --source F: it lists the variants of {wf.path}")
    var = wf.variant(vid)
    if var.path.is_symlink() or not var.path.is_dir():
        return {"deleted": None, "source": source, "wf": wf}
    if _recent(var.lock):
        raise Stop(lock.stop_reason(f"variant {vid} of this document", var.lock),
                   "tell the user in one message that another conversation is working on "
                   "this variant and that nothing was deleted; stop")
    size = human_size(folder_size(var.path))
    shutil.rmtree(var.path)
    return {"deleted": size, "source": source, "wf": wf}
