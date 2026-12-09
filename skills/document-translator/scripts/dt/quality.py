"""The quality report (§9.7) and the quality lines of the final message (§3.11)."""

from .constants import FINAL_WARNING_LINES
from .execute import chapter_ids
from .store import read_json, write_text_atomic


def _plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def processed_title(var, cid, fallback):
    """The title of a processed chapter as the result has it: its first heading, in the
    result language, not the title of the split in the language of the source (ticket 53,
    F26)."""
    from .htmltree import parse
    path = var.processed_html(cid)
    if not path.exists():
        return fallback
    tree, _ = parse(path.read_text(encoding="utf-8"))
    for node in tree.iter():
        if node.tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            text = " ".join(node.text_content().split())
            if text:
                return text
    return fallback


def collect(var, st, root):
    """Chapters with their reports, and the document checks stored by assemble. A
    chapter inserted in the source language keeps only the reason of its failure: the
    repairs and warnings of the failed processing are not in the document (§8.6)."""
    from .execute import reason
    titles = {c["id"]: c["title"] for c in root["split"]["chapters"]}
    chosen = st.get("failed_choices") or {}
    chapters = []
    for cid in chapter_ids(root):
        if chosen.get(cid) == "keep_original" and not var.chapter_done(cid):
            chapters.append({
                "id": cid, "title": titles.get(cid, ""), "outcome": "source language",
                "checked_by": "-", "repairs": [], "defects": [], "warnings": [], "notes": [],
                "source_language": reason(var, cid)})
            continue
        report = read_json(var.report(cid)) or {}
        checks = report.get("checks") or {}
        notes = report.get("notes") or {}
        chapters.append({
            "id": cid, "title": processed_title(var, cid, titles.get(cid, "")),
            "outcome": checks.get("outcome", "-"), "checked_by": report.get("checked_by", "-"),
            "repairs": list(checks.get("repairs") or []),
            "defects": list(checks.get("defects") or []),
            "warnings": list(checks.get("warnings") or []),
            "notes": [str(w) for w in notes.get("warnings") or []],
        })
    doc = st.get("document_checks") or {}
    return chapters, doc


def _all_warnings(chapters, doc, harmonization_warnings=()):
    """(chapter, warning) of the checks, of the harmonization (§9.5), of the document
    checks, then of the notes."""
    titles = {c["id"]: c["title"] for c in chapters}
    out = []
    for c in chapters:
        out += [(c["id"], w) for w in c["warnings"]]
    out += [(cid, w) for cid, w in harmonization_warnings]
    out += [(cid, w) for cid, w in doc.get("warnings", [])]
    for c in chapters:
        out += [(c["id"], f"note of the processing: {w}") for w in c["notes"]]
    return [(cid, titles.get(cid, ""), w) for cid, w in out]


def harmonization(st):
    h = st.get("harmonization") or {}
    return h.get("terms", []), h.get("warnings", [])


def counts_line(chapters, doc, st):
    terms, h_warnings = harmonization(st)
    harmonized = len(terms)
    repairs = sum(len(c["repairs"]) for c in chapters) + len(doc.get("repairs", []))
    warnings = _all_warnings(chapters, doc, h_warnings)
    where = len({cid for cid, _, _ in warnings})
    return (f"{_plural(repairs, 'repair')}, {_plural(len(warnings), 'warning')} in "
            f"{_plural(where, 'chapter')}, {_plural(harmonized, 'harmonized term')}")


def final_lines(var, st, root):
    """The counts line, at most FINAL_WARNING_LINES warning lines and how many more."""
    chapters, doc = collect(var, st, root)
    warnings = _all_warnings(chapters, doc, harmonization(st)[1])
    lines = [f'{cid} "{title}": {w}' for cid, title, w in warnings[:FINAL_WARNING_LINES]]
    more = max(0, len(warnings) - FINAL_WARNING_LINES)
    return counts_line(chapters, doc, st), lines, more


def write_report(var, st, root, title):
    chapters, doc = collect(var, st, root)
    terms, h_warnings = harmonization(st)
    out = [f"# Quality report: {title}", "",
           f"Variant: {var.id}. Checks: {counts_line(chapters, doc, st)}.", "",
           "## Chapters", ""]
    for c in chapters:
        out.append(f"### {c['id']} {c['title']}")
        out.append("")
        if c.get("source_language"):
            out.append(f"Inserted in the source language with a visible warning: the "
                       f"processing failed ({c['source_language']}).")
            out.append("")
            continue
        out.append(f"Outcome: {c['outcome']} (checked by {c['checked_by']}).")
        items = ([f"- repair: {x}" for x in c["repairs"]]
                 + [f"- defect: {x}" for x in c["defects"]]
                 + [f"- warning: {x}" for x in c["warnings"]]
                 + [f"- note of the processing: {x}" for x in c["notes"]])
        if items:
            out.append("")
            out += items
        out.append("")
    unmatched = root.get("unmatched_notes") or []
    if unmatched:
        # §5.2: a note of a PDF whose call was not found on its page stays a paragraph
        out += ["## Extraction", ""]
        for n in unmatched:
            text = n["text"] if len(n["text"]) <= 80 else n["text"][:80].rsplit(" ", 1)[0] + " …"
            out.append(f"- note without a call on page {n['page']} of the source, kept as a "
                       f"paragraph at the bottom of its page: “{text}”")
        out.append("")
    out += ["## Document checks", ""]
    items = ([f"- repair ({cid}): {m}" for cid, m in doc.get("repairs", [])]
             + [f"- warning ({cid}): {m}" for cid, m in doc.get("warnings", [])])
    if doc.get("uncovered"):
        # §9.6, §10.8: characters that no font of the PDF covers, never a defect
        from .fonts import describe_uncovered
        items.append("- characters that no font of the PDF covers, drawn as empty boxes: "
                     + describe_uncovered(doc["uncovered"], limit=200))
    refs = doc.get("page_refs")
    if refs:
        items.append(f"- references to page numbers in the source: {refs}; they keep the "
                     "page numbers of the source")
    out += items or ["No duplicate ids, every link has its destination, every image file "
                     "is there."]
    out += ["", "## Harmonized terms", ""]
    for t in terms:
        replaced = "; ".join(f"{cid}: " + ", ".join(f'"{o}"' for o in olds)
                             for cid, olds in t["replaced"].items())
        out.append(f'- "{t["term"]}" now "{t["rendering"]}", replaced in {replaced}')
    out += [f"- warning ({cid}): {w}" for cid, w in h_warnings]
    if not terms and not h_warnings:
        out.append("None.")
    write_text_atomic(var.quality_report, "\n".join(out) + "\n")
    return var.quality_report
