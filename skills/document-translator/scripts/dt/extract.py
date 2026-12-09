"""extract: the whole source document in one work page, WF/work.html (§5.1, §5.2, §5.5,
§5.6)."""

import json
import shutil
from pathlib import Path

from . import deps, pandocrun, pdfreduced, pdfsource, sources
from .constants import SOURCE_FORMATS, SOURCE_FINGERPRINT_CHARS
from .htmltree import Node, page, parse, top_blocks
from .normalize import final_id, link_targets, normalize
from .output import Stop
from .split import document_title, structure
from .store import sha256_file, write_text_atomic

# Pandoc reader per source format. GitHub-flavoured Markdown: its reader emulates
# GitHub's heading slugs, which is what `#…` links in Markdown documents rely on.
READERS = {"markdown": "gfm", "docx": "docx", "epub": "epub", "html": "html"}
# The extractor of each source format (§4.3); a resume with another one is refused (§3.3).
# A PDF has two, decided at its extraction (pdf_extractor).
EXTRACTORS = {"markdown": "pandoc", "docx": "pandoc", "epub": "pandoc", "html": "pandoc"}
FORMAT_NAMES = "PDF (.pdf), Markdown (.md), DOCX (.docx), EPUB (.epub), HTML (.html, .htm, .xhtml)"


def expected_extractor(source_format):
    """The extractor this environment would use now for the source format, or None when
    it is not known before the extraction: a PDF keeps the extractor it was first
    extracted with, and only extract can tell that it is not available (pdf_extractor)."""
    return EXTRACTORS.get(source_format)


def pdf_extractor(wf, state, reduced):
    """The extractor of a PDF (§5.2, §5.3, §11.3).

    - A PDF extracted before keeps its extractor, so that the chapters match (§3.3); one
      extracted with pymupdf4llm where only the reduced extraction is possible now (the
      user asked to install nothing, or install pdf failed) cannot be resumed.
    - Otherwise pymupdf4llm when it imports without installing anything.
    - Otherwise --reduced (the user asked to install nothing) or a failed install pdf of
      this document (pdf_install_failed in the state of the root) give the reduced
      extraction; without them pymupdf4llm, which stops with "the pdf group is not
      installed" and leads to install pdf."""
    registered = (state.get("extractor") or {}).get("name")
    ready = deps.pdf_ready()
    fallback = reduced or bool(state.get("pdf_install_failed"))
    if registered == pdfreduced.NAME:
        return pdfreduced.NAME
    if registered == "pymupdf4llm":
        if not ready and fallback:
            from .resume import restart_next
            raise Stop("the document was extracted with pymupdf4llm, and here only the "
                       "reduced extraction is possible: the chapters would not match, the "
                       "run cannot be resumed", restart_next(wf))
        return "pymupdf4llm"
    return pdfreduced.NAME if fallback and not ready else "pymupdf4llm"


def source_path(state):
    src = Path(state.get("session", {}).get("source", ""))
    if not src.is_file():
        raise Stop(f"the source document is not available: {src}",
                   "ask the user to provide the source document again, then run status --source F")
    if sha256_file(src)[:SOURCE_FINGERPRINT_CHARS] != state["fingerprint"]:
        raise Stop("the source document changed since status: it is a new document",
                   "run status --source F again and follow its next: line")
    return src


BACK_LINK_CLASSES = {"footnote-back", "footnote-backref", "reversefootnote"}


def _is_notes_list(node):
    return node.tag in ("section", "div", "aside", "ol") and (
        "footnotes" in node.classes() or node.get("id") == "footnotes"
        or node.get("role") == "doc-endnotes")


def _note_id(li):
    """The id of a note: on the li, or on the span pandoc's HTML reader moves it to."""
    if li.get("id"):
        return li.get("id")
    first = next((c for c in li.children if c.tag is not None), None)
    while first is not None and first.tag in ("p", "span"):
        if first.get("id"):
            return first.get("id")
        first = next((c for c in first.children if c.tag is not None), None)
    return None


def _note_call(a):
    """The element a call of a note replaces: the link, or the sup around it."""
    parent = a.parent
    in_sup = (parent is not None and parent.tag == "sup"
              and [c for c in parent.children if c.tag is not None or c.text.strip()] == [a])
    if ("footnote-ref" in a.classes() or "footnote" in a.classes()
            or a.get("role") == "doc-noteref"):
        return parent if in_sup else a
    if in_sup and parent.get("role") == "doc-noteref":
        return parent
    return None


def _inline_footnotes(body):
    """Pandoc's notes (a.footnote-ref + section.footnotes) become span.footnote at the
    call point (§6.3); paragraphs of a note are separated by <br>. An HTML source written
    in the same form, or with role="doc-noteref" and role="doc-endnotes" (on the link or
    on the sup around it), gives the same. A note no call reaches stays where it is."""
    notes, lists, inside = {}, [], set()
    for sec in [n for n in body.iter() if _is_notes_list(n)]:
        if id(sec) in inside:
            continue
        lists.append(sec)
        inside |= {id(n) for n in sec.iter()}
        for li in sec.find_all("li"):
            idv = _note_id(li)
            if idv:
                notes.setdefault(idv, li)
    if not notes:
        return
    inlined = set()
    for a in body.find_all("a"):
        target = (a.get("href") or "").lstrip("#")
        li = notes.get(target)
        call = _note_call(a) if li is not None and id(a) not in inside else None
        if call is None or id(li) in inlined:
            continue
        for back in li.find_all("a"):
            if BACK_LINK_CLASSES & set(back.classes()) or back.get("role") == "doc-backlink":
                back.remove()
        parts = []
        for child in li.children:
            if child.tag is None:
                if child.text.strip():
                    parts.append([Node.text_node(child.text)])
            elif child.tag in ("p", "span"):
                parts.append(list(child.children))
            elif child.tag == "pre":
                parts.append([Node("code", {}, [Node.text_node(child.text_content())])])
            else:
                parts.append([Node.text_node(" ".join(child.text_content().split()))])
        content = []
        for i, part in enumerate(parts):
            if i:
                content.append(Node("br"))
            content.extend(part)
        call.replace_with([Node("span", {"class": "footnote"}, content)])
        inlined.add(id(li))
    # the lists go once every note of theirs is at its call; a note no call reaches stays
    for sec in lists:
        items = sec.find_all("li")
        if all(id(li) in inlined for li in items):
            sec.remove()
        else:
            for li in items:
                if id(li) in inlined:
                    li.remove()


def _metadata(src, reader, own):
    """Title, author, rights and the language hint (§5.6, §5.7): pandoc's metadata (the
    YAML block of Markdown, <title> and <meta> of HTML, the OPF of an EPUB, the Title and
    Author paragraphs of a DOCX), then what extract reads by itself (own)."""
    data = json.loads(pandocrun.run([src, "-f", reader, "-t", "json"]))
    meta = data.get("meta", {})
    found = {
        "title": pandocrun.stringify(meta.get("title")).strip(),
        "author": pandocrun.stringify(meta.get("author") or meta.get("creator")).strip(),
        "rights": pandocrun.stringify(meta.get("rights") or meta.get("copyright")).strip(),
        "lang_hint": pandocrun.stringify(meta.get("lang") or meta.get("language")).strip(),
    }
    for key, value in own.items():
        if not found.get(key):
            found[key] = value
    return found


def _prepare(fmt, src, folder):
    """(file given to pandoc, own metadata, EPUB package or None)."""
    if fmt == "docx":
        path, facts = sources.prepare_docx(src, folder)
        return path, facts, None
    if fmt == "epub":
        path, book = sources.prepare_epub(src, folder)
        return path, {}, book
    if fmt == "html":
        return sources.prepare_html(src, folder), {}, None
    return src, {}, None


def _nav_entries(body, nav, aliases):
    """The nav entries as blocks of the work page: the top-level block that holds the id
    of each entry, in reading order, one entry per block (the first, at its highest
    level). Entries whose place is gone are skipped (§5.7)."""
    blocks = top_blocks(body)
    where = {}
    for i, b in enumerate(blocks):
        for n in b.iter():
            if n.get("id"):
                where.setdefault(n.get("id"), i)
    out = {}
    for e in nav:
        i = where.get(final_id(aliases, e["id"]))
        if i is None:
            continue
        if i not in out:
            out[i] = {"index": i, "level": e["level"], "title": e["title"]}
        else:
            out[i]["level"] = min(out[i]["level"], e["level"])
    return [out[i] for i in sorted(out)]


def extract(wf, reduced=False):
    state = wf.load_state()
    src = source_path(state)
    fmt = SOURCE_FORMATS.get(src.suffix.lower())
    if fmt is None:
        raise Stop(f"this version of the skill cannot read {src.suffix or 'this'} files yet",
                   f"tell the user which source formats work: {FORMAT_NAMES}")
    if reduced and fmt != "pdf":
        raise Stop("--reduced is only for a PDF source", "run extract without --reduced")
    # §3.4: without any pandoc (the group, or a pandoc 3.1 or newer of the system) the skill
    # stops before the extraction, for any source: even the reduced extraction of a PDF,
    # which does not use it, would end in a document that cannot be written
    used = deps.require_pandoc()
    if fmt == "pdf":
        extractor = pdf_extractor(wf, state, reduced)  # before anything is touched
        shutil.rmtree(wf.media, ignore_errors=True)
        return _extract_pdf(wf, state, src, extractor, used)
    shutil.rmtree(wf.media, ignore_errors=True)
    reader = READERS[fmt]
    given, own, book = _prepare(fmt, src, wf.path)
    try:
        html = pandocrun.run([given, "-f", reader, "-t", "html5", "--mathjax",
                              pandocrun.no_highlighting(), "--wrap=none",
                              "--extract-media=media", "--resource-path", src.parent],
                             cwd=wf.path)
        meta = _metadata(given, reader, own)
    finally:
        if given != src:
            sources.cleanup(given)

    root, _defects = parse(html)
    body = Node("body", {}, list(root.children))
    _inline_footnotes(body)
    nav, cover = [], None
    if book is not None:
        nav_ids = {e["id"] for e in book.nav}
        file_aliases = sources.epub_body(body, book, link_targets(body) | nav_ids)
        nav = [dict(e, id=file_aliases.get(e["id"], e["id"])) for e in book.nav]
        if book.cover and (wf.path / book.cover).is_file():
            cover = book.cover
    aliases = normalize(body, targets="auto", keep={e["id"] for e in nav})
    nav = _nav_entries(body, nav, aliases)
    if book is not None:
        sources.drop_file_ids(body, book, link_targets(body))

    title, _index = document_title(structure(body), meta["title"])
    meta["title"] = title or src.stem
    write_text_atomic(wf.work_html, page(body.children, meta["title"]))

    images = len(body.find_all("img"))
    state["extracted"] = True
    state["extractor"] = {"name": EXTRACTORS[fmt], "version": used.version}
    _record_pandoc(state, used)
    state["source_format"] = fmt
    state["metadata"] = meta
    # EPUB: chapter boundaries from the nav (§5.7) and the cover (§5.6), else absent
    for key, value in (("nav", nav), ("cover", cover)):
        if value:
            state[key] = value
        else:
            state.pop(key, None)
    wf.save_state(state)
    return {"extractor": f"pandoc {used.version}", "pandoc": used, "images": images,
            "title": meta["title"], "author": meta["author"] or "-", "cover": cover, "nav": len(nav)}


def _record_pandoc(state, used):
    """§3.11 point 4: the pandoc of the system used for the extraction gives the warning
    of the final message, even when the generation uses the pandoc of the group. The
    version of the pandoc of the extraction is recorded too: another one gives other
    chapters, so a resume archive is unpacked only with the same (§3.3; ticket 53, F49)."""
    if used is not None and used.system:
        state["system_pandoc"] = used.version
    else:
        state.pop("system_pandoc", None)
    if used is not None:
        state["extraction_pandoc"] = used.version
    else:
        state.pop("extraction_pandoc", None)


def _extract_pdf(wf, state, src, extractor, used):
    """§5.2, §5.3: pymupdf4llm or the reduced extraction, page markers kept by the
    normalization, outline entries as blocks of the work page for the boundaries
    (§5.7)."""
    module = pdfreduced if extractor == pdfreduced.NAME else pdfsource
    body, meta, facts = module.extract_pdf(src, wf)
    normalize(body, targets="auto", pages=True)
    outline = pdfsource.resolve_outline(body, facts["toc"], bool(facts["cover"]))
    title, _index = document_title(structure(body), meta["title"])
    meta["title"] = title or src.stem
    write_text_atomic(wf.work_html, page(body.children, meta["title"]))

    state["extracted"] = True
    state["extractor"] = {"name": extractor, "version": facts["version"]}
    # pymupdf4llm's Markdown goes through pandoc; the reduced extraction does not use it
    _record_pandoc(state, None if extractor == pdfreduced.NAME else used)
    state["source_format"] = "pdf"
    state["metadata"] = meta
    state.pop("nav", None)
    state.pop("pdf_install_failed", None)  # the extractor now records the choice
    state.pop("pdf_unreadable", None)
    for key, value in (("outline", outline), ("cover", facts["cover"]),
                       ("unmatched_notes", facts["unmatched_notes"])):
        if value:
            state[key] = value
        else:
            state.pop(key, None)
    wf.save_state(state)
    return {"extractor": f"{extractor} {facts['version']}", "reduced": extractor == pdfreduced.NAME,
            "images": len(body.find_all("img")), "title": meta["title"],
            "author": meta["author"] or "-", "cover": facts["cover"], "nav": 0,
            "pages": facts["pages"], "outline": len(outline),
            "approximate": sum(1 for e in outline if e["approximate"]),
            "pandoc": None if extractor == pdfreduced.NAME else used,
            "formulas": facts["formulas"], "no_text": facts["no_text"],
            "unmatched_notes": facts["unmatched_notes"]}
