"""assemble, generate (§3.11, §10); harmonize is in harmonize.py (§9.5)."""

import datetime
import glob
import io
import os
import shutil
import zipfile
from pathlib import Path

from . import constants, deps, languages, pandocrun, render
from .doccheck import check_document
from .execute import chapter_ids, choices, load_variant, unresolved
from .htmltree import Node, page, parse
from .normalize import HEADINGS
from .output import Stop
from .plan import (default_folder, free_name, load_strings, markdown_zip, media_dir_name,
                   zip_name)
from .quality import final_lines, write_report
from .store import folder_size, human_size, write_bytes_atomic, write_text_atomic


def _require_all_done(wf, vid, var, st, root):
    """Every chapter done or inserted in the source language: never a failed chapter
    without a choice (§3.10)."""
    missing = unresolved(var, root, st)
    if missing:
        raise Stop("chapters not done and without the choice of confirmation 3: "
                   + ", ".join(missing),
                   f"run status --source F and follow its next: line")


def kept_original(var, st, root):
    """The chapters inserted in the source language (choice keep_original, §8.6)."""
    chosen = choices(st)
    return [c for c in chapter_ids(root)
            if chosen.get(c) == "keep_original" and not var.chapter_done(c)]


def source_language_section(section, source_lang, lang, warning):
    """A chapter inserted in the source language (§8.6): the cut chapter with lang and
    dir of the source language on its section, and right after its first heading a
    warning box in the result language with the text source_language_warning."""
    section.attrs["lang"] = source_lang
    section.attrs["dir"] = languages.direction(source_lang)
    box = Node("div", {"class": "warning", "lang": lang, "dir": languages.direction(lang)},
               [Node("p", {}, [Node.text_node(warning)])])
    heading = next((n for n in section.iter() if n.tag in HEADINGS), None)
    if heading is None:
        section.insert(0, box)
    else:
        parent = heading.parent
        parent.insert(heading.index() + 1, box)
    return section


def assemble(wf, vid):
    """VAR/assembled.html: the <body> of every processed chapter in the order of the split,
    language and direction of the result language once (§10.1). The start of the document
    (title block, table of contents) is written by each format at generation, from the
    metadata of strings.json and of the source (§10.2, §10.3). The checks on the document
    (§9.6) fix it before it is written; quality-report.md follows (§9.7)."""
    var, st, root = load_variant(wf, vid)
    if st["phase"] != "harmonized":
        raise Stop(f"variant {vid} is in phase {st['phase']}, not harmonized",
                   f"run status --source F and follow its next: line")
    _require_all_done(wf, vid, var, st, root)
    strings = load_strings(var)
    kept = set(kept_original(var, st, root))
    sections, sources = [], {}
    for cid in chapter_ids(root):
        src, _ = parse(wf.chapter(cid).read_text(encoding="utf-8"))
        sources[cid] = next(c for c in src.find("body").children if c.tag == "section")
        if cid in kept:
            again, _ = parse(wf.chapter(cid).read_text(encoding="utf-8"))
            section = next(c for c in again.find("body").children if c.tag == "section")
            sections.append(source_language_section(
                section, root["source_lang"], st["lang"], strings["source_language_warning"]))
            continue
        tree, _ = parse(var.processed_html(cid).read_text(encoding="utf-8"))
        body = tree.find("body")
        sections.extend(c for c in body.children if c.tag is not None)
    body = Node("body", {}, sections)
    found = check_document(body, sources, wf.path, root.get("source_lang"))
    if found.duplicates:
        shown = [f"{i} ({', '.join(c)})" for i, c in list(found.duplicates.items())[:5]]
        raise Stop("duplicate ids in the assembled document, an error of the skill: "
                   + "; ".join(shown),
                   "tell the user that the skill stopped on an internal error before the "
                   "generation, with the reason line, and stop")
    lang = st["lang"]
    write_text_atomic(var.assembled, page(body.children, strings["title"], lang=lang,
                                          direction=languages.direction(lang)))
    st["document_checks"] = {"repairs": found.repairs, "warnings": found.warnings,
                             "page_refs": found.page_refs}
    if st.get("format") == "pdf" and deps.typst_versions() is not None:
        # §9.6, §10.8: the characters that no font of the PDF covers, never a defect
        from .pdfresult import document_coverage
        st["document_checks"]["uncovered"] = document_coverage(
            body, st, root.get("source_lang"), strings, root.get("metadata", {}))
    report = write_report(var, st, root, strings["title"])
    st["phase"] = "assembled"
    var.save_state(st)
    return {"chapters": len(chapter_ids(root)), "quality_report": report,
            "repairs": len(found.repairs), "warnings": len(found.warnings)}


def _used_media(assembled_html):
    tree, _ = parse(assembled_html)
    out = []
    for img in tree.find_all("img"):
        src = img.get("src") or ""
        if src.startswith("media/") and src not in out:
            out.append(src)
    return out


def remove_partial(folder, st):
    """A result left partial by an interrupted generate is deleted and generated again
    (§4.7): its temporary files, its media folder and the file itself. Only the name this
    variant registered right before writing, which was free then (§10.6)."""
    name = st.get("generating")
    if not name:
        return
    if not folder.is_dir():
        return
    for tmp in folder.glob(f".{glob.escape(name)}.*.tmp"):
        tmp.unlink(missing_ok=True)
    # only the Markdown has a media folder (§10.6); in a ZIP it is inside the ZIP
    if Path(name).suffix != ".md":
        if (folder / name).is_file():
            (folder / name).unlink()
        return
    media = folder / media_dir_name(name)
    shutil.rmtree(folder / f".{media.name}.tmp", ignore_errors=True)
    if media.is_dir() and not media.is_symlink():
        shutil.rmtree(media)
    if (folder / name).is_file():
        (folder / name).unlink()


def _readable(path):
    """The result document gets the permissions of a file the user creates (umask), not
    those of the temporary file it was written to."""
    mask = os.umask(0)
    os.umask(mask)
    os.chmod(path, 0o666 & ~mask)


def _claim_name(var, st, folder, wanted, with_media, zipped=False):
    """The free name for the result, registered before writing: what an interrupted
    generate leaves is ours to remove (§4.7, §10.6). For a Markdown in a ZIP the file
    written, and registered, is the ZIP."""
    name = free_name(folder, wanted, with_media, zipped)
    st["generating"] = zip_name(name) if zipped else name
    var.save_state(st)
    return name


def _generate_pdf(wf, var, st, strings, meta, folder, cover, toc, assembled):
    """result.typ, then the PDF (§10.4); None when Typst fails: result.typ stays and the
    error with its chapter goes in the state (§10.5)."""
    from . import fontfiles, fonts, pdfresult
    if deps.typst_versions() is None:
        # the group went away after confirmation 2 (a new container, a cleaned cache)
        raise Stop(f"the PDF cannot be compiled: {deps.typst_missing()}",
                   f"tell the user in one line, without asking, that you install the tools "
                   f"for the PDF ({deps.announcement('typst')}), run install typst -w "
                   f"{wf.path}, then generate -w {wf.path} -v {var.id} again; if the "
                   f"installation fails, the PDF cannot be made here: run feasibility -w "
                   f"{wf.path} -v {var.id} --format docx and show the reduced confirmation 2 "
                   "(references/plan.md, \"Regeneration\") with DOCX, then HTML")
    if deps.pandoc(pdf=True) is None:
        # §11.3: never the pandoc of the system for the PDF (the pandoc group failed in
        # this run, or the user asked to install nothing)
        raise Stop(f"the PDF cannot be compiled: {deps.pair_missing()}",
                   f"tell the user in one line that the PDF cannot be made here; run "
                   f"feasibility -w {wf.path} -v {var.id} --format docx and show the reduced "
                   "confirmation 2 (references/plan.md, \"Regeneration\") with DOCX, then "
                   "HTML")
    tree, _ = parse(assembled)
    body = tree.find("body")
    sections = [c for c in body.children if c.tag == "section"] if body is not None else []
    # §10.8: the fonts chosen by the feasibility check; a font missing from the cache (a
    # new environment) is downloaded again, or replaced by a font of the system
    plan = fonts.plan(pdfresult.document_texts(sections, strings, meta, st), st["lang"],
                      wf.load_state().get("source_lang"), fontfiles.Fetcher(),
                      recorded=pdfresult.recorded_fonts(st))
    st["pdf_fonts"] = {
        "downloads": [fonts.describe_download(*d) for d in plan.downloads],
        "failures": [fonts.describe_failure(*f) for f in plan.failures],
        "warnings": fonts.describe_system(plan) + fonts.describe_missing(plan)}
    if not plan.producible:
        var.save_state(st)
        raise Stop("the PDF cannot be compiled: " + "; ".join(
                       fonts.describe_unavailable(plan)),
                   "tell the user that the fonts of the PDF are not available here, with the "
                   f"reason line; then run feasibility -w {wf.path} -v {var.id} --format pdf "
                   "and follow its next: line (it proposes DOCX, then HTML)")
    args = render.pandoc_args("pdf", wf, var, strings, meta, st, cover, toc, None,
                              pdf_fonts=plan.families())
    typ = pdfresult.write_result_typ(var, args)
    try:
        with fonts.typst_font_dir(plan) as font_paths:
            data = pdfresult.compile_typ(typ, wf.path, font_paths)
    except pdfresult.CompileError as e:
        st["pdf_failed"] = {"error": e.message, "line": e.line, "chapter": e.chapter}
        var.save_state(st)
        return None
    name = _claim_name(var, st, folder, st["name"], False)
    target = folder / name
    write_bytes_atomic(target, data)
    return name, target


def _generate_other(wf, var, st, fmt, strings, meta, folder, cover, toc, media, zipped):
    # a result already there, created after confirmation 2, is never overwritten (§10.6);
    # only the Markdown has a media folder: the other formats carry their images
    with_media = fmt == "md" and bool(media)
    name = _claim_name(var, st, folder, st["name"], with_media, zipped)
    media_name = media_dir_name(name)
    args = render.pandoc_args(fmt, wf, var, strings, meta, st, cover, toc, media_name)
    target = folder / name
    if fmt in ("epub", "docx"):
        render.write_binary(fmt, args, target, var, strings["title"], meta.get("author"))
        return name, target
    text = pandocrun.run(args, cwd=var.path)
    if zipped:
        # §10.6: the .md and its media folder in one <result name>.zip
        target = folder / zip_name(name)
        write_bytes_atomic(target, _markdown_zip(wf, name, media_name, text, media))
        return name, target
    if with_media:
        target_media = folder / media_name
        tmp_media = folder / f".{media_name}.tmp"
        shutil.rmtree(tmp_media, ignore_errors=True)
        for src in media:
            dest = tmp_media / src[len("media/"):]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(wf.path / src, dest)
        tmp_media.rename(target_media)
    write_text_atomic(target, text)
    return name, target


def _markdown_zip(wf, name, media_name, text, media):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, text.encode("utf-8"))
        for src in media:
            z.write(wf.path / src, f"{media_name}/{src[len('media/'):]}")
    return buf.getvalue()


def generate(wf, vid):
    var, st, root = load_variant(wf, vid)
    if st["phase"] not in ("assembled", "generated"):
        raise Stop(f"variant {vid} is in phase {st['phase']}, not assembled",
                   f"run status --source F and follow its next: line")
    if not var.assembled.exists():
        raise Stop("assembled.html is missing", f"run assemble -w {wf.path} -v {vid}")
    strings = dated_strings(load_strings(var), st)
    meta = root.get("metadata", {})
    fmt = st["format"]
    folder = Path(st["dir"])
    # a variant already generated is generated again (§3.7, §4.4): the warnings of its
    # chapters were given with the first result (ticket 53, F11)
    previous = st.get("result")
    assembled = var.assembled.read_text(encoding="utf-8")
    media = _used_media(assembled)
    # the cover of the source, at the start of the document in both modes (§5.6, §10.1)
    cover = root.get("cover")
    if cover and not (wf.path / cover).is_file():
        cover = None
    if cover and cover not in media:
        media.insert(0, cover)

    remove_partial(folder, st)
    moved_from = None
    if not folder.is_dir():
        # the confirmed folder is gone, as after a resume from an archive in a new
        # environment: the default folder of this session (§10.6), said in the message
        moved_from, (folder, _fallback) = folder, default_folder(root)
        st["dir"] = str(folder)
    zipped = False
    st.pop("pdf_failed", None)
    st.pop("pdf_fonts", None)
    toc = render.has_toc(assembled)
    if fmt == "pdf":
        written = _generate_pdf(wf, var, st, strings, meta, folder, cover, toc, assembled)
        if written is None:  # the PDF did not compile: the same document in HTML (§10.5)
            fmt = "html"
            st["name"] = Path(st["name"]).stem + ".html"
        else:
            name, target = written
    if fmt != "pdf":
        zipped = markdown_zip(root, fmt, bool(media))
        name, target = _generate_other(wf, var, st, fmt, strings, meta, folder, cover, toc,
                                       media, zipped)
    _readable(target)
    size = target.stat().st_size  # the file of result:, the ZIP of a Markdown included

    st["phase"] = "generated"
    st["result"] = str(target)
    st["format"] = fmt
    st.pop("generating", None)
    var.save_state(st)
    with_media = fmt == "md" and bool(media)
    return {
        "result": target,
        "format": fmt,
        "toc": toc,
        "media": (folder / media_dir_name(name)) if with_media and not zipped else None,
        "zip_contents": f"{name}, {media_dir_name(name)}/" if zipped else None,
        "moved_from": moved_from,
        "pdf_failed": st.get("pdf_failed"),
        # only for a PDF that did not compile (§10.5; ticket 53, F5)
        "result_typ": var.path / "result.typ" if st.get("pdf_failed") else None,
        "uncovered": (st.get("document_checks") or {}).get("uncovered") if fmt == "pdf"
                     else None,
        "pdf_fonts": st.get("pdf_fonts") if fmt == "pdf" or st.get("pdf_failed") else None,
        "renamed_from": ((zip_name(st["name"]) if zipped else st["name"])
                         if name != st["name"] else None),
        "chapters": len(chapter_ids(root)),
        "kept_original": kept_original(var, st, root),
        "work_size": human_size(folder_size(wf.path)),
        "quality": final_lines(var, st, root),
        "quality_report": var.quality_report,
        "page_refs": (st.get("document_checks") or {}).get("page_refs", 0),
        "system_pandoc": system_pandoc_warning(root, fmt),
        "size_warning": size_warning(size),
        "previous_result": previous,
        "unmatched_notes": root.get("unmatched_notes") or [],
    }


def dated_strings(strings, st):
    """The notice carries the date of the generation (§3.9, §10.2; ticket 53, F21):
    confirm-plan checked the date of the creation of the variant, written letter by
    letter in the translated notice, and generate puts the date of today in its place."""
    created, today = st.get("created"), datetime.date.today().isoformat()
    notice = strings.get("notice")
    if not created or not isinstance(notice, str) or created == today or created not in notice:
        return strings
    k = notice.rindex(created)
    return dict(strings, notice=notice[:k] + today + notice[k + len(created):])


def size_warning(size):
    """§10.6: a result not under 30 MB, the per-file limit of claude.ai, in decimal
    megabytes like the limit; its images are never compressed."""
    limit = constants.RESULT_WARNING_BYTES
    if size < limit:
        return None
    return (f"the result is {size / 1_000_000:.1f} MB ({size:,} bytes), not under "
            f"{limit // 1_000_000} MB, the per-file limit of claude.ai: it may not be "
            "possible to download it from claude.ai or to upload it there again; its "
            "images are as in the source, not compressed")


def system_pandoc_warning(root, fmt):
    """§3.11 point 4: the pandoc of the system, for the extraction or for this result
    (never a PDF), with its version."""
    versions = []
    if root.get("system_pandoc"):
        versions.append(root["system_pandoc"])
    if fmt != "pdf":
        used = deps.pandoc()
        if used is not None and used.system and used.version not in versions:
            versions.append(used.version)
    if not versions:
        return None
    return f"system pandoc {', '.join(versions)}, not tested with the skill"
