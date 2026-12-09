"""feasibility and confirm-plan (§3.7, §10.6, §10.7)."""

import json
import os
import re
from pathlib import Path

from .constants import CONFLICT_SUFFIX_START, RESULT_EXTENSIONS
from .modes import needs_lexicon
from .output import Stop, UsageError
from .store import read_json, write_json
from .strings import check_draft


def has_media(wf):
    return wf.media.is_dir() and any(p.is_file() for p in wf.media.rglob("*"))


def media_dir_name(name):
    return f"{Path(name).stem}-media"


def zip_name(name):
    """§10.6: the ZIP of a Markdown result with its media folder: <result name>.zip."""
    return f"{Path(name).stem}.zip"


def out_dir(root_state):
    """The download area of this session (status --out-dir, §4.3), or None."""
    path = (root_state.get("session") or {}).get("out_dir")
    return Path(path) if path else None


def no_persistent_disk(root_state):
    """status --no-persistent-disk in this session (§4.3, §4.8)."""
    return bool((root_state.get("session") or {}).get("no_persistent_disk"))


def markdown_zip(root_state, fmt, with_media):
    """§10.6: with a download area (a hosted agent downloads single files only) a
    Markdown with images or a cover goes in one ZIP with its media folder."""
    return fmt == "md" and with_media and out_dir(root_state) is not None


def taken(folder: Path, name: str, with_media: bool, zipped=False) -> bool:
    if zipped:
        return (folder / zip_name(name)).exists()
    if (folder / name).exists():
        return True
    return with_media and (folder / media_dir_name(name)).exists()


def free_name(folder: Path, name: str, with_media: bool, zipped=False):
    """The name itself, or the first free one with -2, -3, … (§10.6). For a Markdown in
    a ZIP the conflict is on the ZIP."""
    if not taken(folder, name, with_media, zipped):
        return name
    stem, ext = Path(name).stem, Path(name).suffix
    k = CONFLICT_SUFFIX_START
    m = re.match(r"^(.*)-(\d{1,2})$", stem)
    if m and int(m.group(2)) >= CONFLICT_SUFFIX_START and taken(folder, m.group(1) + ext,
                                                                 with_media, zipped):
        # already a conflict name (x-2.md, with x.md there): go on with x-3.md
        stem, k = m.group(1), int(m.group(2)) + 1
    while True:
        candidate = f"{stem}-{k}{ext}"
        if not taken(folder, candidate, with_media, zipped):
            return candidate
        k += 1


def writable(folder: Path) -> bool:
    return folder.is_dir() and os.access(folder, os.W_OK | os.X_OK)


def default_folder(root_state):
    """The download area (--out-dir), else the source folder, else the current one
    (§10.6). The second value, when the current folder replaces the source folder, says
    why: the source folder is gone or not writable (ticket 53, F50)."""
    area = out_dir(root_state)
    if area is not None and writable(area):
        return area, None
    src = Path(root_state.get("session", {}).get("source", "."))
    if writable(src.parent):
        return src.parent, None
    return Path.cwd(), folder_problem("the source folder", src.parent)


def folder_problem(what, folder):
    """Why a folder cannot take the result document, in words."""
    if not folder.is_dir():
        return f"{what} {folder} no longer exists"
    return f"{what} {folder} is not writable"


def default_name(root_state, var_state, fmt):
    """<source>-<lang>, or <source>-summary-<level>-<lang> in a summary (§10.6)."""
    stem = Path(root_state.get("source_name", "document")).stem
    if var_state.get("mode") == "summary":
        stem += f"-summary-{var_state['level']}"
    return f"{stem}-{var_state['lang']}{RESULT_EXTENSIONS[fmt]}"


# a completed variant is generated again in another format, without processing (§3.7)
COMPLETED = ("assembled", "generated")
PLAN_PHASES = ("split_confirmed", "plan_confirmed") + COMPLETED


def _plan_open(var, st):
    if st["phase"] not in PLAN_PHASES:
        raise Stop(f"variant {var.id} is in phase {st['phase']}: the plan is already confirmed",
                   f"run status --source F and follow its next: line")
    return st["phase"] in COMPLETED


def feasibility(wf, var, fmt):
    root = wf.load_state()
    st = var.load_state()
    regeneration = _plan_open(var, st)
    folder, fallback = default_folder(root)
    if regeneration and writable(Path(st["dir"])):
        folder, fallback = Path(st["dir"]), None  # next to the first result
    elif regeneration:
        # §3.7: the folder of the first result is gone (or not writable): the default
        # folder, and the line says why (ticket 53, F22, F50)
        first = folder_problem("the folder of the first result", Path(st["dir"]))
        fallback = first + (f"; {fallback}" if fallback else "")
    wanted = default_name(root, st, fmt)
    with_media = fmt == "md" and has_media(wf)
    zipped = markdown_zip(root, fmt, with_media)
    name = free_name(folder, wanted, with_media, zipped)
    out = {"format": fmt, "producible": "yes", "name": name, "dir": str(folder),
           "conflict": (zip_name(wanted) if zipped else wanted) if name != wanted else None,
           "fallback": fallback, "regeneration": regeneration, "state": st, "pdf": None,
           "zip": zip_name(name) if zipped else None}
    if fmt == "pdf":
        from .pdfresult import feasibility as pdf_feasibility
        out["pdf"] = pdf_feasibility(wf, var, st, root)
        out["producible"] = "yes" if out["pdf"]["producible"] else "no"
    return out


def confirm_plan(wf, var, fmt, name, folder, title, batch=None, paper="a4", notice=True,
                 auto=False, warning=None):
    """Confirmation 2 (§3.7). On a completed variant it is a regeneration: the new
    parameters, the translated phrases already confirmed (with the new title, if any) and
    the phase back to harmonized, so assemble and generate write the file again (§4.4).
    auto: accepted in place of the user (§3.12), recorded with a name changed by a conflict
    and the warning of the threshold of the estimate."""
    root = wf.load_state()
    st = var.load_state()
    regeneration = _plan_open(var, st)
    if regeneration and batch is not None:
        raise UsageError("--batch has no effect on a regeneration: no chapter is processed")
    if regeneration and st.get("generating"):
        # a generate interrupted before this regeneration left a partial file under the
        # old name and folder: it goes now, before they change (§4.7)
        from .finish import remove_partial
        remove_partial(Path(st["dir"]), st)
        st.pop("generating")
        var.save_state(st)
    if "/" in name or "\\" in name or name in (".", ".."):
        raise UsageError("--name is a file name, without folders")
    if Path(name).suffix.lower() != RESULT_EXTENSIONS[fmt]:
        raise UsageError(f"--name must end with {RESULT_EXTENSIONS[fmt]} for --format {fmt}")
    if fmt == "pdf":
        # §10.7: only a PDF that the feasibility check found producible
        found = (st.get("feasibility") or {}).get("pdf")
        if not found:
            raise Stop("the feasibility of the PDF was not checked",
                       f"run feasibility -w {wf.path} -v {var.id} --format pdf and follow "
                       "its next: line")
        if not found["producible"]:
            if auto:
                from .auto import AUTO_NOT_PRODUCIBLE
                raise Stop("the PDF cannot be produced: " + "; ".join(found["reasons"]),
                           AUTO_NOT_PRODUCIBLE)
            raise Stop("the PDF cannot be produced: " + "; ".join(found["reasons"]),
                       "show confirmation 2 with DOCX (then HTML) instead: run feasibility "
                       f"-w {wf.path} -v {var.id} --format docx")
    folder = Path(folder).expanduser().resolve()
    if not writable(folder):
        raise Stop(f"the folder {folder} does not exist or is not writable",
                   "tell the user and ask for another folder at confirmation 2")
    with_media = fmt == "md" and has_media(wf)
    zipped = markdown_zip(root, fmt, with_media)
    if taken(folder, name, with_media, zipped):
        what = folder / zip_name(name) if zipped else f"{folder / name} (or its media folder)"
        raise Stop(f"{what} already exists: never overwritten",
                   f"run feasibility -w {wf.path} -v {var.id} --format {fmt} for a free name, "
                   "and show it at confirmation 2")
    if auto:
        _record_plan(wf, var, root, st, fmt, name, folder, batch, warning, regeneration,
                     with_media, zipped)
    if regeneration:
        return _regenerate(var, st, fmt, name, folder, title, paper, notice)
    if needs_lexicon(st, root.get("source_lang")) and not var.lexicon.exists():
        raise Stop("the lexicon is missing: confirmation 2 shows it before the summary",
                   f"run lexicon-candidates -w {wf.path} -v {var.id} and follow its next: line")
    if not var.strings_draft.exists():
        raise Stop("strings.draft.json is missing",
                   f"translate the phrases printed by confirm-split into {var.strings_draft}")
    try:
        draft = json.loads(var.strings_draft.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Stop(f"strings.draft.json is not valid JSON: {e}",
                   f"write {var.strings_draft} again as one JSON object")
    errors = check_draft(draft, root.get("metadata", {}), st["created"])
    if errors:
        raise Stop("the translated phrases are not valid", f"fix {var.strings_draft} and run "
                   "confirm-plan again", details=errors)
    strings = dict(draft)
    if title:
        strings["title"] = title
    write_json(var.strings, strings)
    st.update({"format": fmt, "name": name, "dir": str(folder), "title": strings["title"],
               "notice": notice, "paper": paper or "a4", "batch": batch,
               "phase": "plan_confirmed"})
    var.save_state(st)
    return st


def _record_plan(wf, var, root, st, fmt, name, folder, batch, warning, regeneration,
                 with_media, zipped):
    """§3.12: confirmation 2 accepted in place of the user, recorded in the state of the
    variant (saved with the plan); a name with -2 because the natural one is taken."""
    from . import auto, languages
    from .lexicon import load_lexicon
    from .modes import describe
    what = f"{name} in {folder}"
    if regeneration:
        auto.record(st, "plan", f"confirmation 2 accepted: the variant generated again as "
                                f"{fmt.upper()}, {what}, without processing")
    else:
        terms = (f"lexicon of {len(load_lexicon(var))} terms, "
                 if needs_lexicon(st, root.get("source_lang")) and var.lexicon.exists() else "")
        auto.record(st, "plan", f"confirmation 2 accepted with the defaults: {terms}"
                                f"{describe(st)} into {languages.name(st['lang'])}, "
                                f"{fmt.upper()}, {what}"
                    + (f", batch of {batch} chapters" if batch else ""))
    wanted = default_name(root, st, fmt)
    if name != wanted and taken(folder, wanted, with_media, zipped):
        auto.record(st, "name", f"name {zip_name(name) if zipped else name}: "
                                f"{zip_name(wanted) if zipped else wanted} already existed")
    if warning:
        auto.record(st, "threshold", f"warning of the estimate: {warning}")


def _regenerate(var, st, fmt, name, folder, title, paper, notice):
    """The phrases are those confirmed the first time: the title stays the one registered
    unless --title corrects it."""
    strings = load_strings(var)
    if title:
        strings["title"] = title
        write_json(var.strings, strings)
    st.update({"format": fmt, "name": name, "dir": str(folder), "title": strings["title"],
               "notice": notice, "paper": paper or "a4", "phase": "harmonized"})
    var.save_state(st)
    return st


def load_strings(var):
    strings = read_json(var.strings)
    if not strings:
        raise Stop("strings.json is missing", "run confirm-plan again")
    return strings
