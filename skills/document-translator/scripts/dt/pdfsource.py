"""PDF source with pymupdf4llm in layout mode (§5.2, §5.4, §5.6, §5.7).

The Markdown of pymupdf4llm, one chunk per page, is rewritten box by box (block formulas
become images cut out of the page, notes are marked, text that pandoc would read as
markup is escaped), joined with a page marker before each page and read by pandoc once.
The HTML then gets the rules proper to PDFs: notes moved to their call on the same
page, headings that are only an admonition keyword turned into admonitions.
"""

import contextlib
import io
import json
import os
import re
import sys
from html import escape
from pathlib import Path

from . import deps, pandocrun
from .constants import (PDF_COVER_DPI, PDF_COVER_WORDS, PDF_FORMULA_DPI, PDF_IMAGE_DPI,
                        SCANNED_MIN_CHARS_PER_PAGE, skill_dir)
from .htmltree import PAGE_MARKER, Node, is_page_marker, parse, top_blocks
from .normalize import HEADINGS
from .output import Stop

# pymupdf4llm names its pictures after the source file: they are renamed
# picture-0003-05.png (page, box), the same for the same content under any name
IMAGE_STEM = "page"
COVER_FILE = "cover.png"
FOOTNOTE_CLASS = "dt-footnote"

_IMAGE_MD = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")
_PICTURE_TEXT = re.compile(r"<!-- Start of picture text -->(.*?)(?:<!-- End of picture text -->|$)",
                           re.S)
_CODE_SPAN = re.compile(r"(`+).+?\1", re.S)
# tags pymupdf4llm writes itself; any other `<` of the text is text
_LT = re.compile(r"<(?!/?(?:sup|sub|u|mark|br)\s*/?>)", re.I)
_LINE_STARTS = (
    (re.compile(r"^(\s*\d{1,9})([.)])(\s|$)", re.M), r"\1\\\2\3"),  # "1995. was a year"
    (re.compile(r"^(\s*)([-+*])(\s|$)", re.M), r"\1\\\2\3"),        # "- 3 degrees"
    (re.compile(r"^(\s*)([#>])", re.M), r"\1\\\2"),
)
# the mark at the start of a note, and the text of a call: a number or note symbols
_NOTE_MARK = re.compile(r"^\s*(\d{1,4}|[*†‡§¶‖#]{1,3})(?=[\s.):\]]|$)[.):\]]?\s*")
_CALL = re.compile(r"^\s*(\d{1,4}|[*†‡§¶‖#]{1,3})\s*$")


# -- tools

def load():
    """pymupdf and pymupdf4llm of an accepted version, in layout mode (§5.2)."""
    pymupdf, pymupdf4llm = deps.require_pdf()
    if not pymupdf._layout_available():
        raise Stop(f"the layout mode of pymupdf {pymupdf.__version__} is not available",
                   "run install pdf again, then run this command again")
    pymupdf4llm.use_layout(True)
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    return pymupdf, pymupdf4llm


@contextlib.contextmanager
def _quiet():
    """pymupdf4llm prints with print(), MuPDF and onnxruntime write from C: stdout is the
    protocol of dt.py (§13.3), so both descriptors go to the null device meanwhile."""
    sys.stdout.flush()
    sys.stderr.flush()
    saved = os.dup(1), os.dup(2)
    null = os.open(os.devnull, os.O_WRONLY)
    try:
        os.dup2(null, 1)
        os.dup2(null, 2)
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            yield
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(saved[0], 1)
        os.dup2(saved[1], 2)
        for fd in (null, *saved):
            os.close(fd)


def admonition_keywords():
    """{keyword: class} for every language of data/admonition-keywords.json (§5.2)."""
    data = json.loads((skill_dir() / "data" / "admonition-keywords.json")
                      .read_text(encoding="utf-8"))
    return {w.casefold(): cls for cls, langs in data["classes"].items()
            for words in langs.values() for w in words}


def _norm(text):
    return " ".join(text.split()).casefold()


# -- the Markdown of pymupdf4llm, box by box

def _escape_text(md, line_starts=True):
    """Text that pandoc's gfm reader would take as markup stays text: a `<` that is not
    one of the tags pymupdf4llm writes, outside code spans; with line_starts, a number
    with a dot, a bullet, `#` or `>` at the start of a line of a paragraph."""
    out, pos = [], 0
    for m in _CODE_SPAN.finditer(md):
        out.append(_LT.sub("&lt;", md[pos:m.start()]))
        out.append(m.group())
        pos = m.end()
    out.append(_LT.sub("&lt;", md[pos:]))
    text = "".join(out)
    if line_starts:
        for pattern, repl in _LINE_STARTS:
            text = pattern.sub(repl, text)
    return text


def _written(media, page_index, k):
    """The file pymupdf4llm wrote for box k of the page: …-0003-05.png. Found by its
    suffix, not from the path in the Markdown, which breaks on spaces and parentheses
    of the source name or of the cache folder."""
    ours = {f"picture-{page_index:04d}-{k:02d}.png", f"formula-{page_index:04d}-{k:02d}.png"}
    found = [f for f in media.glob(f"*-{page_index:04d}-{k:02d}.png") if f.name not in ours]
    return found[0] if len(found) == 1 else None


def _picture_text(md):
    m = _PICTURE_TEXT.search(md)
    if not m:
        return ""
    text = re.sub(r"<br\s*/?>", " ", m.group(1))
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    return " ".join(text.split())


def page_markdown(chunk, crop, page_index, media):
    """The Markdown of one page, rebuilt from its boxes (page_boxes, with the position of
    each box in the text of the chunk). crop(bbox, name) writes a block formula cut out
    of the page and returns its path relative to the work folder; media is the folder of
    the pictures pymupdf4llm wrote.

    Returns (markdown, facts): facts counts the formulas and says whether the page has
    any text once running headers and footers are gone."""
    text = chunk["text"]
    parts, formulas, has_text = [], 0, False
    for k, box in enumerate(chunk["page_boxes"]):
        md = text[box["pos"][0]:box["pos"][1]]
        cls = box["class"]
        if cls in ("page-header", "page-footer") or not md.strip():
            continue
        if cls == "picture":
            written = _written(media, page_index, k)
            if written is not None:
                name = f"picture-{page_index:04d}-{k:02d}.png"
                written.replace(media / name)
                # the text inside a picture is part of the image: it is not body text
                parts.append(f"![](media/{name})")
            continue
        if cls == "formula":
            # cut out of the page as PNG, alt = the extracted text: the TeX is not in the
            # PDF and the processing must not "fix" the broken Unicode (§5.2)
            old = _written(media, page_index, k)
            if old is not None:
                old.unlink()
            src = crop(box["bbox"], f"formula-{page_index:04d}-{k:02d}.png")
            alt = _picture_text(md)
            parts.append(f'<p><img src="{escape(src)}" alt="{escape(alt)}"></p>')
            formulas += 1
            continue
        has_text = has_text or bool(re.search(r"\w", _IMAGE_MD.sub("", md)))
        if cls == "table":
            parts.append(md.strip())
            continue
        if md.lstrip().startswith("```"):
            parts.append(md.strip())  # a code block: verbatim
            continue
        if cls == "footnote" or (cls == "text" and md.startswith("> ")):
            # one note per paragraph; pymupdf4llm writes them as quotes
            notes = [re.sub(r"^>\s?", "", p.strip()) for p in md.strip().split("\n\n")]
            notes = [_escape_text(n) for n in notes if n]
            parts.append(f'<div class="{FOOTNOTE_CLASS}">\n\n' + "\n\n".join(notes)
                         + "\n\n</div>")
            continue
        if cls in ("title", "section-header"):
            parts.append(_escape_text(md.strip(), line_starts=False))
            continue
        if cls == "list-item":
            # the marker at the start is the list's; only the `<` of the text is escaped
            parts.append(_escape_text(md.rstrip(), line_starts=False))
            continue
        parts.append(_escape_text(md.strip()))
    return "\n\n".join(parts), {"formulas": formulas, "has_text": has_text}


def marker_line(page_number, label, has_text):
    no_text = "" if has_text else ' data-no-text="yes"'
    return (f'<div class="{PAGE_MARKER}" data-page="{page_number}" '
            f'data-label="{escape(label)}"{no_text}></div>')


# -- the HTML read by pandoc

def _segments(body):
    """The top-level nodes of each page: [(marker, [nodes])]."""
    out, cur = [], None
    for c in body.children:
        if c.tag is None:
            continue
        if is_page_marker(c):
            cur = (c, [])
            out.append(cur)
        elif cur is not None:
            cur[1].append(c)
    return out


def unwrap_heading_styles(body):
    """`# **Title**`: a heading made only of bold or italic loses that style."""
    for h in [n for n in body.iter() if n.tag in HEADINGS]:
        kids = [c for c in h.children if c.tag is not None or c.text.strip()]
        if kids and all(c.tag in ("strong", "em") for c in kids):
            for c in kids:
                c.unwrap()


def _strip_mark(note):
    """The note without its mark: (mark, inline content) or (None, None)."""
    first = next((c for c in note.children if c.tag is not None or c.text.strip()), None)
    if first is None:
        return None, None
    if first.tag == "sup" and _CALL.match(first.text_content()):
        mark = first.text_content().strip()
        first.remove()
        rest = next((c for c in note.children if c.tag is not None or c.text.strip()), None)
        if rest is not None and rest.tag is None:
            rest.text = rest.text.lstrip(" .):]")
        return mark, list(note.children)
    if first.tag is None:
        m = _NOTE_MARK.match(first.text)
        if m and first.text[m.end():].strip() or (m and len(note.children) > 1):
            first.text = first.text[m.end():]
            return m.group(1), list(note.children)
    return None, None


def link_footnotes(body):
    """The call <sup> goes to the note of the same page that starts with the same number
    or symbol, and the note becomes span.footnote at the call (§5.2). A note no call
    reaches stays a paragraph at the bottom of its page. Returns those notes as
    [{"page", "text"}]."""
    unmatched = []
    for marker, nodes in _segments(body):
        note_divs = [n for n in nodes if n.tag == "div" and FOOTNOTE_CLASS in n.classes()]
        if not note_divs:
            continue
        calls = []
        for n in nodes:
            if n in note_divs:
                continue
            calls.extend(s for s in n.find_all("sup") if _CALL.match(s.text_content()))
        used = set()
        for div in note_divs:
            for note in [c for c in div.children if c.tag is not None]:
                text = " ".join(note.text_content().split())
                mark, content = _strip_mark(note.clone()) if note.tag == "p" else (None, None)
                call = next((c for c in calls if id(c) not in used
                             and c.text_content().strip() == mark), None) if mark else None
                if call is None:
                    unmatched.append({"page": int(marker.get("data-page")), "text": text})
                    continue
                used.add(id(call))
                call.replace_with([Node("span", {"class": "footnote"}, content)])
                note.remove()
            div.unwrap()
    return unmatched


def admonitions(body, keywords):
    """A heading whose text is only an admonition keyword, with or without the colon,
    becomes a div of that class holding the next block (§5.2). The keyword is the label
    of the admonition, which the result document writes again."""
    blocks = [c for c in body.children if c.tag is not None]
    for i, h in enumerate(blocks):
        if h.tag not in HEADINGS or h.parent is None:
            continue
        word = _norm(h.text_content()).rstrip(":：").strip()
        cls = keywords.get(word)
        if not cls:
            continue
        nxt = next((b for b in blocks[i + 1:] if not is_page_marker(b)), None)
        if nxt is None or nxt.tag in HEADINGS or nxt.parent is None:
            continue
        nxt.remove()
        h.replace_with([Node("div", {"class": cls}, [nxt])])


def drop_cover_images(body):
    """With the first page used as the cover, its blocks that hold only an image go: the
    cover image comes before the title block of the result document (§5.6)."""
    segs = _segments(body)
    if not segs or segs[0][0].get("data-page") != "1":
        return
    for n in segs[0][1]:
        kids = [c for c in n.iter() if c is not n and (c.tag is not None or c.text.strip())]
        if n.tag == "p" and kids and all(c.tag == "img" for c in kids):
            n.remove()


def block_pages(body):
    """Physical page of each top-level block (page markers left out)."""
    pages, page = [], 1
    for c in body.children:
        if c.tag is None:
            continue
        if is_page_marker(c):
            page = int(c.get("data-page"))
        else:
            pages.append(page)
    return pages


def resolve_outline(body, toc, cover):
    """The outline entries as blocks of the work page (§5.7): the first heading of the
    page of the entry whose text matches it (spaces, case and numbering normalized),
    else the first block of the page, as an approximate boundary. One entry per block,
    at its highest level; an exact entry wins over an approximate one."""
    from .split import _unnumbered
    blocks = top_blocks(body)
    pages = block_pages(body)
    out = {}
    for level, title, page in toc:
        if page < 1 or (cover and page == 1 and _norm(title) in PDF_COVER_WORDS):
            continue
        on_page = [i for i, p in enumerate(pages) if p == page]
        exact = next((i for i in on_page if blocks[i].tag in HEADINGS and (
            _norm(blocks[i].text_content()) == _norm(title)
            or _unnumbered(blocks[i].text_content()) == _unnumbered(title))), None)
        if exact is not None:
            i, approximate = exact, False
        else:
            i = next((k for k, p in enumerate(pages) if p >= page), None)
            approximate = True
            if i is None:
                continue
        entry = {"index": i, "level": level, "title": " ".join(title.split()),
                 "approximate": approximate}
        old = out.get(i)
        if old is None:
            out[i] = entry
        elif old["approximate"] and not approximate:
            out[i] = dict(entry, level=min(level, old["level"]))
        else:
            old["level"] = min(old["level"], level)
    return [out[i] for i in sorted(out)]


# -- metadata (§5.6, §5.7)

def _xmp_rights(doc):
    xml = doc.get_xml_metadata() or ""
    m = re.search(r"<dc:rights>.*?<rdf:li[^>]*>(.*?)</rdf:li>", xml, re.S)
    if not m:
        return ""
    from html import unescape
    return " ".join(unescape(re.sub(r"<[^>]+>", "", m.group(1))).split())


def _lang(doc):
    try:
        kind, value = doc.xref_get_key(doc.pdf_catalog(), "Lang")
    except Exception:  # noqa: BLE001 - a broken catalog is no language
        return ""
    if kind not in ("string", "name"):
        return ""
    return value.strip("()/ ")


def is_cover(toc, first_label):
    """§5.6: the first page is the cover when an outline entry of that page, or its
    printed label, says so."""
    if _norm(first_label or "") in PDF_COVER_WORDS:
        return True
    return any(page == 1 and _norm(title) in PDF_COVER_WORDS for _lvl, title, page in toc)


# -- extraction

def extract_pdf(src, wf):
    """(body with page markers, metadata, facts) of a PDF source (§5.2)."""
    pymupdf, pymupdf4llm = load()
    media = wf.media
    try:
        doc = pymupdf.open(str(src))
    except Exception as e:  # noqa: BLE001 - any failure to open is an unreadable source
        raise Stop(f"the PDF cannot be opened: {e}", "tell the user and stop")
    if not doc.is_pdf:
        raise Stop("the file is not a PDF", "tell the user and stop")
    if doc.needs_pass:
        raise Stop("the PDF is protected by a password",
                   "tell the user to provide a copy without a password, then stop")
    if doc.page_count == 0:
        raise Stop("the PDF has no pages", "tell the user and stop")

    # §5.4: scanned, before any processing
    chars = [len("".join(p.get_text().split())) for p in doc]
    average = sum(chars) / len(chars)
    if average < SCANNED_MIN_CHARS_PER_PAGE:
        raise Stop(f"the PDF is probably scanned: {average:.0f} characters of selectable text "
                   f"per page on average (under {SCANNED_MIN_CHARS_PER_PAGE})",
                   "tell the user in one message that the PDF has no selectable text and "
                   "suggest passing it through an OCR first (out of scope for the skill), "
                   "then stop")

    labels = [p.get_label() or str(p.number + 1) for p in doc]
    toc = [(lvl, title, page) for lvl, title, page, *_ in doc.get_toc(simple=True)]
    meta = doc.metadata or {}
    cover = is_cover(toc, doc[0].get_label())

    media.mkdir(parents=True, exist_ok=True)
    # pymupdf4llm writes each picture to its Markdown path, where spaces, parentheses and
    # brackets of the folder and of the source name are replaced: from inside the work
    # folder that path is only media/<name>, and the work folder is a fingerprint
    here = os.getcwd()
    os.chdir(wf.path)
    try:
        with _quiet():
            chunks = pymupdf4llm.to_markdown(
                doc, header=False, footer=False, page_chunks=True, write_images=True,
                image_path=media.name, filename=IMAGE_STEM, dpi=PDF_IMAGE_DPI,
                image_format="png", use_ocr=False, force_text=True, show_progress=False)
    finally:
        os.chdir(here)

    def crop(bbox, name):
        page = doc[current]
        pix = page.get_pixmap(clip=pymupdf.Rect(bbox), dpi=PDF_FORMULA_DPI)
        pix.save(str(media / name))
        return "media/" + name

    pages_md, formulas, no_text = [], 0, []
    for current, chunk in enumerate(chunks):
        number = chunk["metadata"]["page_number"]
        md, facts = page_markdown(chunk, crop, number, media)
        formulas += facts["formulas"]
        if not facts["has_text"]:
            no_text.append(number)
        pages_md.append(marker_line(number, labels[number - 1], facts["has_text"])
                        + ("\n\n" + md if md else ""))
    if cover:
        pix = doc[0].get_pixmap(dpi=PDF_COVER_DPI)
        pix.save(str(media / COVER_FILE))

    tmp = wf.path / "source.tmp.md"
    tmp.write_text("\n\n".join(pages_md) + "\n", encoding="utf-8")
    try:
        html = pandocrun.run([tmp, "-f", "gfm", "-t", "html5", "--mathjax", "--wrap=none"],
                             cwd=wf.path)
    finally:
        tmp.unlink(missing_ok=True)

    root, _defects = parse(html)
    body = Node("body", {}, list(root.children))
    unwrap_heading_styles(body)
    unmatched = link_footnotes(body)
    admonitions(body, admonition_keywords())
    if cover:
        drop_cover_images(body)
    used = {Path(img.get("src") or "").name for img in body.find_all("img")} | {COVER_FILE}
    for f in media.iterdir():
        if f.name not in used:
            f.unlink()

    found = {
        "title": " ".join((meta.get("title") or "").split()),
        "author": " ".join((meta.get("author") or "").split()),
        "rights": _xmp_rights(doc),
        "lang_hint": _lang(doc),
    }
    facts = {"version": pymupdf4llm.__version__, "pages": doc.page_count, "toc": toc,
             "cover": "media/" + COVER_FILE if cover else None, "formulas": formulas,
             "no_text": no_text, "unmatched_notes": unmatched}
    doc.close()
    return body, found, facts
