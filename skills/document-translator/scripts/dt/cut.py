"""confirm-split: the cut of the work page into chapters (§5.9) and the new variant (§3.5)."""

import datetime
import re
import shutil

from . import languages
from .modes import variant_id
from .constants import CHAPTER_ID_DIGITS, CHAPTER_ID_DIGITS_MANY
from .htmltree import Node, body_of, page, parse, top_blocks
from .normalize import (ANCHOR_HOSTS, HEADINGS, ID_HOLDERS, href_target, link_targets,
                        normalize)
from .output import Stop
from .split import split_hash
from .store import dump_json, read_json, sha256_bytes, sha256_file, write_json


def split_fingerprint(split, source_lang):
    """Fingerprint of the split (§4.3): chapters and exclusions, plus the source language."""
    items = [{"start": c["start"], "end": c["end"], "title": c["title"],
              "excluded": c["excluded"]} for c in split["chapters"]]
    return sha256_bytes(dump_json({"chapters": items, "source_lang": source_lang}).encode())


def _slug(text):
    s = re.sub(r"[^\w]+", "-", text.casefold(), flags=re.UNICODE).strip("-_")
    return s


def _attach_title_id(section, title_id):
    """The heading used as the title of the document is left out of the chapters (§5.7):
    a link to it leads to the start of the text that follows it (§6.5). Returns the
    element whose id the title id becomes an alias of, or None when an empty anchor or a
    free id slot took it."""
    for n in section.iter():
        if n is section:
            continue
        if n.tag in ANCHOR_HOSTS:
            n.insert(0, Node("a", {"id": title_id}))
            return None
        if n.tag in ID_HOLDERS:
            if n.get("id"):
                return n
            n.attrs["id"] = title_id
            return None
    section.insert(0, Node("p", {}, [Node("a", {"id": title_id})]))
    return None


def cut(wf, split, source_lang):
    """Write chapters/cNN.html and id-map.json. Same work page and split → same files."""
    root, _ = parse(wf.work_html.read_text(encoding="utf-8"))
    blocks = top_blocks(body_of(root))  # page markers dropped (§5.9 point 4)
    included = [c for c in split["chapters"] if not c["excluded"]]
    digits = CHAPTER_ID_DIGITS if len(included) <= 99 else CHAPTER_ID_DIGITS_MANY

    id_map, used, chapters = {}, set(), []

    def unique(base):
        new, k = base, 2
        while new in used:
            new, k = f"{base}-{k}", k + 1
        used.add(new)
        return new

    title_id = None
    if split.get("title_index") is not None:
        title_id = blocks[split["title_index"]].get("id")

    for k, ch in enumerate(included, 1):
        cid = f"c{k:0{digits}d}"
        used.add(cid)
        section = Node("section", {"id": cid}, [b.clone() for b in blocks[ch["start"]:ch["end"]]])
        alias_of = None
        if title_id and k == 1:
            alias_of = _attach_title_id(section, title_id)
        for n in section.iter():
            if n is section:
                continue
            old = n.get("id")
            if old:
                new = unique(f"{cid}-{old}")
                id_map.setdefault(old, new)
                n.attrs["id"] = new
            elif n.tag in HEADINGS:
                n.attrs["id"] = unique(f"{cid}-{_slug(n.text_content()) or 'heading'}")
        if alias_of is not None:
            id_map.setdefault(title_id, alias_of.get("id"))
        title_id = None
        chapters.append((cid, ch, section))

    # every href in its final form, links to other chapters included (§5.9 point 3)
    for _cid, _ch, section in chapters:
        for a in section.find_all("a"):
            target = href_target(a.get("href"))
            if target is None:
                continue
            if target in id_map:
                a.attrs["href"] = "#" + id_map[target]
            else:
                a.unwrap()  # destination excluded or missing: text kept, no warning

    targets = set()
    for _cid, _ch, section in chapters:
        targets |= link_targets(section)

    tmp = wf.path / "chapters.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    meta = []
    for cid, ch, section in chapters:
        body = Node("body", {}, [section])
        normalize(body, targets=targets, section_id=cid)
        first = next((n for n in section.children if n.tag is not None), None)
        heading_id = first.get("id") if first is not None and first.tag in HEADINGS else None
        title = ch["title"]
        (tmp / f"{cid}.html").write_text(
            page(body.children, title, lang=source_lang,
                 direction=languages.direction(source_lang)), encoding="utf-8")
        meta.append({"id": cid, "title": title, "auto_title": ch["auto_title"],
                     "level": ch["level"], "heading_id": heading_id, "words": ch["words"],
                     "source_page_numbers": bool(ch.get("page_numbers")),
                     "first_id": next((n.get("id") for n in section.iter()
                                       if n is not section and n.get("id")), None)})
    shutil.rmtree(wf.chapters, ignore_errors=True)
    tmp.rename(wf.chapters)
    write_json(wf.id_map, dict(sorted(id_map.items())))
    return meta


# the lexicon of a variant abandoned at confirmation 2, copied with the user's corrections
LEXICON_FILES = ("candidates.json", "lexicon.json", "lexicon-excluded.json")


def _replaced(wf, replace, vid):
    """The variant abandoned at confirmation 2 (--replace, §3.5), checked before anything
    is written: only a variant still in split_confirmed is deleted, so processed work is
    never lost. None when it does not exist (already deleted by an interrupted run)."""
    from .resume import VARIANT_NAME
    if not VARIANT_NAME.match(replace):
        raise Stop(f"{replace} is not a variant id",
                   f"run status --source F: it lists the variants of {wf.path}")
    if replace == vid:
        raise Stop(f"--replace {replace} names the variant being confirmed: mode, level and "
                   "language did not change",
                   "run confirm-split again without --replace")
    old = wf.variant(replace)
    if old.path.is_symlink() or not old.exists():
        return None
    phase = old.load_state()["phase"]
    if phase != "split_confirmed":
        raise Stop(f"variant {replace} is in phase {phase}, not split_confirmed: --replace "
                   "deletes only a variant abandoned at confirmation 2, never processed work",
                   "run confirm-split again without --replace; the other variant stays")
    return old


def _copy_lexicon(old, var, var_state, fp, source_lang):
    """The lexicon of the abandoned variant goes to the new one when it has the same
    result language and split and the new one needs a lexicon (§3.5, §7.1): the
    preparation then skips the steps of the lexicon. Returns the number of terms."""
    from .modes import needs_lexicon
    old_state = old.load_state()
    if not (old.lexicon.exists() and old_state.get("lang") == var_state["lang"]
            and old_state.get("split_fingerprint") == fp
            and needs_lexicon(var_state, source_lang)):
        return None
    for name in LEXICON_FILES:
        if (old.path / name).exists():
            shutil.copy2(old.path / name, var.path / name)
    return len(read_json(var.lexicon, []))


def confirm_split(wf, mode, lang, source_lang, given_hash, level=None, replace=None):
    """level: the summary level, only in a summary (extended when not given). replace: the
    variant abandoned at confirmation 2, deleted once the new one exists (§3.5)."""
    state = wf.load_state()
    if not state.get("extracted") or not wf.split_json.exists():
        raise Stop("there is no split to confirm", f"run split -w {wf.path} and show its table")
    if split_hash(wf) != given_hash:
        raise Stop("the split changed from the one shown: run split again and present the "
                   "whole table again",
                   f"run split -w {wf.path} and show confirmation 1 again")
    for code in (lang, source_lang):
        if not languages.valid_code(code):
            raise Stop(f"{code} is not an ISO 639-1 language code",
                       "use two-letter codes such as en, it, de")
    if mode == "full" and lang == source_lang:
        raise Stop(f"the document is already in {languages.name(lang)}",
                   "tell the user, show confirmation 1 again and propose another result "
                   "language, or an extended summary in the same language")
    split = read_json(wf.split_json)
    if split.get("work_hash") != sha256_file(wf.work_html):
        raise Stop("the work page changed after the split was proposed",
                   f"run split -w {wf.path} and show confirmation 1 again")
    vid = variant_id(mode, level, lang)
    old = _replaced(wf, replace, vid) if replace else None

    fp = split_fingerprint(split, source_lang)
    confirmed = state.get("split") or {}
    reused = confirmed.get("fingerprint") == fp and wf.chapters.is_dir() and wf.id_map.exists()
    today = datetime.date.today().isoformat()
    if not reused:
        chapters = cut(wf, split, source_lang)
        state["split"] = {"fingerprint": fp, "confirmed": today, "chapters": chapters}
    state["source_lang"] = source_lang
    wf.save_state(state)

    var = wf.variant(vid)
    existing = var.load_state() if var.exists() else None
    if existing and existing.get("split_fingerprint") == fp:
        var_state = existing
        created = False
    else:
        shutil.rmtree(var.path, ignore_errors=True)
        var_state = {"variant": vid, "mode": mode, "lang": lang, "phase": "split_confirmed",
                     "split_fingerprint": fp, "created": today}
        if mode == "summary":
            var_state["level"] = vid.split("-")[1]
        var.path.mkdir(parents=True, exist_ok=True)
        var.save_state(var_state)
        created = True
    copied = None
    if old is not None:
        if created:
            copied = _copy_lexicon(old, var, var_state, fp, source_lang)
        shutil.rmtree(old.path)
    return {"variant": var, "state": var_state, "created": created, "reused_cut": reused,
            "chapters": len(state["split"]["chapters"]), "root": state,
            "replaced": old.id if old is not None else None, "lexicon_copied": copied}
