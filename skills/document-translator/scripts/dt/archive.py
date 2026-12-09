"""Resume archive on a disk that does not survive the conversation (§4.8).

verify writes it after every verdict (end-step too, so that a step stopped before its
first verdict leaves one), only when status --no-persistent-disk is registered for this
session; archive --unpack puts it back in an empty cache and extracts the source again
for media/ and the work page.
"""

import html
import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

from . import lock
from .constants import (CONFLICT_SUFFIX_START, RESUME_ARCHIVE_MAX_BYTES, RESUME_ARCHIVE_SUFFIX,
                        SOURCE_FINGERPRINT_CHARS, cache_root)
from .output import Stop
from .plan import default_folder, no_persistent_disk, out_dir, writable
from .store import WorkFolder, sha256_file

# §4.8: exactly these files, nothing else (no work.html, media/, candidates.json,
# lexicon.draft.json, lexicon-excluded.json, harmonize-backup/, result.typ, feasibility/,
# locks or temporary files)
ROOT_FILES = ("state.json", "split.json", "id-map.json")
VARIANT_FILES = ("state.json", "lexicon.json", "strings.json")
CHAPTER = re.compile(r"^c\d{2,}\.html$")
PROCESSED = re.compile(r"^c\d{2,}\.(html|notes\.json|report\.json|report\.prev\.json)$")
VARIANT_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)+$")


def members(wf, var):
    """(name in the archive, file) for the files of §4.8 that exist."""
    out = [(name, wf.path / name) for name in ROOT_FILES if (wf.path / name).is_file()]
    if wf.chapters.is_dir():
        out += [(f"chapters/{f.name}", f) for f in sorted(wf.chapters.iterdir())
                if CHAPTER.match(f.name) and f.is_file() and not f.is_symlink()]
    base = f"variants/{var.id}"
    out += [(f"{base}/{name}", var.path / name) for name in VARIANT_FILES
            if (var.path / name).is_file()]
    if var.processed.is_dir():
        out += [(f"{base}/processed/{f.name}", f) for f in sorted(var.processed.iterdir())
                if PROCESSED.match(f.name) and f.is_file() and not f.is_symlink()]
    return out


def folder_for(root, st):
    """Where the archive goes: the download area, else the confirmed folder of the result
    document (§4.8); when that folder is gone (a new environment after a resume from an
    archive), the default folder of this session."""
    area = out_dir(root)
    if area is not None and writable(area):
        return area
    if st.get("dir") and writable(Path(st["dir"])):
        return Path(st["dir"])
    return default_folder(root)[0]


def _ours(path, fingerprint, vid):
    """A file there is replaced only when it is a resume archive of this document and
    variant: a file of the user is never overwritten (§3.2)."""
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if "state.json" not in names or f"variants/{vid}/state.json" not in names:
                return False
            return json.loads(z.read("state.json")).get("fingerprint") == fingerprint
    except (OSError, ValueError, zipfile.BadZipFile, KeyError):
        return False


def archive_path(folder, name, fingerprint, vid):
    """<result name without extension>-resume.zip, or -resume-2.zip, … when a file that
    is not ours has the name."""
    stem = Path(name).stem
    k = None
    while True:
        candidate = folder / (f"{stem}{RESUME_ARCHIVE_SUFFIX}" if k is None else
                              f"{stem}-resume-{k}.zip")
        if not candidate.exists() or _ours(candidate, fingerprint, vid):
            return candidate
        k = CONFLICT_SUFFIX_START if k is None else k + 1


def write(wf, var):
    """Write the archive of the variant, replacing the previous one; None when the disk
    is persistent or the name of the result is not confirmed yet."""
    root = wf.load_state()
    st = var.load_state()
    if not no_persistent_disk(root) or not st.get("name"):
        return None
    folder = folder_for(root, st)
    target = archive_path(folder, st["name"], root["fingerprint"], var.id)
    fd, tmp = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "wb") as f, zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
            for name, path in members(wf, var):
                z.write(path, name)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
    return target


def existing(wf, var):
    """The archive of the variant in this session, if it exists (for the messages)."""
    root = wf.load_state()
    st = var.load_state()
    if not no_persistent_disk(root) or not st.get("name"):
        return None
    folder = folder_for(root, st)
    path = archive_path(folder, st["name"], root["fingerprint"], var.id)
    return path if path.exists() else None


# -- archive --unpack (§3.3 point 6, §4.8)

def _check_members(infos):
    """The variant id of an archive holding only the files of §4.8, or the problems."""
    problems, variants = [], set()
    for info in infos:
        name = info.filename
        parts = name.split("/")
        ok = False
        if info.is_dir() or name.startswith("/") or "\\" in name or ".." in parts:
            ok = False
        elif len(parts) == 1:
            ok = name in ROOT_FILES
        elif len(parts) == 2 and parts[0] == "chapters":
            ok = bool(CHAPTER.match(parts[1]))
        elif parts[0] == "variants" and len(parts) in (3, 4) and VARIANT_ID.match(parts[1]):
            variants.add(parts[1])
            ok = (parts[2] in VARIANT_FILES if len(parts) == 3 else
                  parts[2] == "processed" and bool(PROCESSED.match(parts[3])))
        if not ok:
            problems.append(f"unexpected file {name}")
    names = {i.filename for i in infos}
    for required in ("state.json", "split.json"):
        if required not in names:
            problems.append(f"{required} is missing")
    if len(variants) != 1:
        problems.append(f"{len(variants)} variants instead of one")
    elif f"variants/{next(iter(variants))}/state.json" not in names:
        problems.append("the state of the variant is missing")
    return (next(iter(variants)) if len(variants) == 1 else None), problems


def _open(zip_path):
    path = Path(zip_path).expanduser().resolve()
    if not path.is_file():
        raise Stop(f"the resume archive does not exist: {path}",
                   "ask the user for the resume archive (<result name>-resume.zip), or go on "
                   "without it: run status --source F and follow its next: line")
    try:
        z = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as e:
        raise Stop(f"{path.name} is not a resume archive of the skill: {e}",
                   "tell the user, and ask for the resume archive (<result name>-resume.zip) "
                   "or go on without it")
    return path, z


def unpack(zip_path, source, reduced=False, takeover=False):
    from . import deps, resume
    from .extract import extract, pdf_extractor
    src = Path(source).expanduser().resolve()
    if not src.is_file():
        raise Stop(f"the source document does not exist: {src}",
                   "ask the user for the path of the document")
    fp = sha256_file(src)[:SOURCE_FINGERPRINT_CHARS]
    path, z = _open(zip_path)
    with z:
        infos = z.infolist()
        vid, problems = _check_members(infos)
        if problems:
            raise Stop(f"{path.name} is not a resume archive of the skill", "tell the user, "
                       "and ask for the resume archive (<result name>-resume.zip) or go on "
                       "without it", details=problems[:10])
        if sum(i.file_size for i in infos) > RESUME_ARCHIVE_MAX_BYTES:
            raise Stop(f"{path.name} is too large for a resume archive",
                       "tell the user, and ask for the resume archive or go on without it")
        try:
            archived = json.loads(z.read("state.json"))
        except ValueError as e:
            raise Stop(f"the state in {path.name} is not valid: {e}",
                       "tell the user, and ask for the resume archive or go on without it")
        if archived.get("fingerprint") != fp:
            raise Stop(f"{path.name} is the resume archive of another document, not of "
                       f"{src.name}", "tell the user: the archive goes with the document it "
                       "was made from; ask for that document or go on without the archive")
        wf = WorkFolder(cache_root() / fp)
        if not wf.state_path.exists():
            raise Stop("status has not run on this document in this conversation",
                       f"run status --source {src} (with --out-dir and --no-persistent-disk "
                       "when they apply), then this command again")
        current = wf.load_state()
        if current.get("split"):
            raise Stop("the cache already holds the work on this document, with its split "
                       "confirmed: the archive would replace it",
                       f"do not use the archive: run status --source {src} and follow its "
                       f"next: line. Only if the user asks for the archive in place of the "
                       f"work in the cache: clean -w {wf.path} --all, then status and this "
                       "command again")
        if lock.recent(wf.lock) and not takeover:
            raise Stop(lock.stop_reason("the extraction of this document", wf.lock),
                       lock.TAKEOVER)
        # never resumed, before anything is written (§3.3)
        resume.check_version(wf, archived)
        resume.check_extractor(wf, archived)
        resume.check_extraction_pandoc(wf, archived)
        merged = dict(archived)
        merged["session"] = current.get("session") or {}  # never the archived ones (§4.8)
        merged.pop("pdf_install_failed", None)
        if current.get("pdf_install_failed"):
            merged["pdf_install_failed"] = current["pdf_install_failed"]
        merged.pop("extracted", None)
        deps.require_pandoc()
        if archived.get("source_format") == "pdf":
            pdf_extractor(wf, merged, reduced)
        lock.write(wf.lock)
        try:
            for stale in (wf.split_json, wf.id_map):
                stale.unlink(missing_ok=True)
            for folder in (wf.chapters, wf.path / "variants"):
                if folder.is_dir() and not folder.is_symlink():
                    shutil.rmtree(folder)
            for info in infos:
                if info.filename != "state.json":
                    dest = wf.path / info.filename
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(z.read(info))
            wf.save_state(merged)  # last: a broken unpack can run again
        except BaseException:
            lock.release(wf.lock)
            raise
    try:
        facts = extract(wf, reduced=reduced)
    except Stop as e:
        raise Stop(f"the archive is unpacked, but the extraction stopped: {e.reason}",
                   e.next_step.replace("run this command again", f"run extract -w {wf.path}")
                   + f" (once extracted, run status --source {src})", details=e.details)
    finally:
        lock.release(wf.lock)  # the split is confirmed: no confirmation 1 to protect
    var = wf.variant(vid)
    return {"wf": wf, "variant": var, "state": var.load_state(), "facts": facts,
            "missing_media": missing_media(wf), "archive": path}


def missing_media(wf):
    """Images of the chapters that the new extraction did not give back."""
    missing = set()
    for f in sorted(wf.chapters.glob("c*.html")):
        for src in re.findall(r'src="(media/[^"]+)"', f.read_text(encoding="utf-8")):
            src = html.unescape(src)
            if not (wf.path / src).is_file():
                missing.add(src)
    return sorted(missing)
