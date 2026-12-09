"""PDF source with the reduced extraction: pypdf and pdfplumber (§5.3).

Used when pymupdf4llm neither imports nor installs (no network, or "install nothing").
pdfplumber gives the lines of each page with their position, the bordered tables and the
images; pypdf gives the outline, the printed page labels, the metadata and the image
data. Running headers and footers go by position and repetition. Paragraphs follow the
lines in reading order (one column); lists, notes and internal headings stay paragraphs.
The only headings are the lines that match an outline entry of their page, so that the
boundary falls on that line (§5.7); without an outline the document has no structure.
"""

import re
from collections import Counter
from html import escape
from pathlib import Path

from . import deps
from .constants import (OUTLINE_TITLE_LINES, PARAGRAPH_FONT_STEP, PARAGRAPH_GAP_SHARE,
                        PARAGRAPH_INDENT_SHARE, PDF_COVER_DPI, PDF_COVER_WORDS,
                        RUNNING_BAND, RUNNING_MIN_PAGES, RUNNING_MIN_SHARE,
                        SCANNED_MIN_CHARS_PER_PAGE)
from .htmltree import Node, parse
from .output import Stop
from .pdfsource import COVER_FILE, drop_cover_images, is_cover, marker_line

NAME = "reduced"
WARNING = "internal headings, lists and notes not recognized"

_DIGITS = re.compile(r"\d+")


def _norm(text):
    return " ".join(text.split()).casefold()


# -- lines (plain dicts: text, x0, x1, top, bottom, size), independent of pdfplumber

def _size(line):
    sizes = [round(c.get("size", 0), 1) for c in line.get("chars", ()) if c.get("text", "").strip()]
    return Counter(sizes).most_common(1)[0][0] if sizes else round(line["bottom"] - line["top"], 1)


def _running_key(text):
    """The text of a line compared across pages: spaces, case and digits normalized."""
    return _DIGITS.sub("#", _norm(text))


def running_lines(pages):
    """The running headers and footers (§5.3): a line in the top or bottom RUNNING_BAND of
    its page whose text (digits normalized) is in the same band on at least half of the
    pages, and on at least RUNNING_MIN_PAGES. pages: [(height, [line])].
    Returns {(page index, line index)}."""
    where = {}
    for p, (height, lines) in enumerate(pages):
        for i, line in enumerate(lines):
            if line["bottom"] <= height * RUNNING_BAND:
                band = "top"
            elif line["top"] >= height * (1 - RUNNING_BAND):
                band = "bottom"
            else:
                continue
            where.setdefault((band, _running_key(line["text"])), []).append((p, i))
    least = max(RUNNING_MIN_PAGES, len(pages) * RUNNING_MIN_SHARE)
    out = set()
    for spots in where.values():
        if len({p for p, _i in spots}) >= least:
            out.update(spots)
    return out


def _starts_paragraph(prev, line, left):
    height = min(prev["bottom"] - prev["top"], line["bottom"] - line["top"])
    if line["top"] - prev["bottom"] > height * PARAGRAPH_GAP_SHARE:
        return True
    if abs(prev["size"] - line["size"]) >= PARAGRAPH_FONT_STEP:
        return True
    indent = line["size"] * PARAGRAPH_INDENT_SHARE
    return line["x0"] - left >= indent and line["x0"] - prev["x0"] >= indent


def _join(lines):
    """The text of consecutive lines: a line ending with a hyphen after a letter joins the
    next one without a space, the hyphen kept (no word is ever changed)."""
    out = ""
    for line in lines:
        text = " ".join(line["text"].split())
        if not text:
            continue
        if out and not re.search(r"\w-$", out):
            out += " "
        out += text
    return out


def _outline_match(lines, start, titles):
    """(index of the title matched, number of lines) for a run of 1–OUTLINE_TITLE_LINES
    lines from start whose text is an outline title of the page, or None."""
    from .split import _unnumbered
    for n in range(1, OUTLINE_TITLE_LINES + 1):
        if start + n > len(lines):
            break
        text = _join(lines[start:start + n])
        for k, title in enumerate(titles):
            if title is None:
                continue
            if _norm(text) == _norm(title) or (_unnumbered(text) and
                                               _unnumbered(text) == _unnumbered(title)):
                return k, n
    return None


def blocks_of_lines(lines, entries=()):
    """The text blocks of a page (§5.3): paragraphs, and a heading for each run of lines
    that matches an outline entry of the page (entries: [(level, title)], each used
    once). Returns [(top, tag, text)]."""
    if not lines:
        return []
    left = min(line["x0"] for line in lines)
    titles = [t for _lvl, t in entries]
    out, para = [], []

    def flush():
        if para:
            out.append((para[0]["top"], "p", _join(para)))
            para.clear()

    i = 0
    while i < len(lines):
        hit = _outline_match(lines, i, titles) if titles else None
        if hit is not None:
            k, n = hit
            flush()
            level = min(max(entries[k][0], 1), 6)
            out.append((lines[i]["top"], f"h{level}", _join(lines[i:i + n])))
            titles[k] = None
            i += n
            continue
        if para and _starts_paragraph(para[-1], lines[i], left):
            flush()
        para.append(lines[i])
        i += 1
    flush()
    return [b for b in out if b[2]]


# -- the HTML of the work page

def table_html(rows):
    """A bordered table found by find_tables: the first row is the header row."""
    rows = [[" ".join((c or "").split()) for c in row] for row in rows if row]
    if not rows or not any(any(c for c in row) for row in rows):
        return ""

    def tr(row, cell):
        return "<tr>" + "".join(f"<{cell}>{escape(c)}</{cell}>" for c in row) + "</tr>"

    head = f"<thead>{tr(rows[0], 'th')}</thead>"
    body = "".join(tr(r, "td") for r in rows[1:])
    return "<table>" + head + (f"<tbody>{body}</tbody>" if body else "") + "</table>"


def page_html(items):
    """The blocks of one page in order of their vertical position: [(top, html)]."""
    return "\n".join(html for _top, html in sorted(items, key=lambda x: x[0]))


# -- pypdf: outline, labels, metadata, images

def _outline(reader):
    """[(level, title, page)] with pages from 1, like PyMuPDF's get_toc (§5.7)."""
    out = []

    def walk(items, level):
        for item in items:
            if isinstance(item, list):
                walk(item, level + 1)
                continue
            try:
                page = reader.get_destination_page_number(item) + 1
            except Exception:  # noqa: BLE001 - an entry without a page is skipped
                page = 0
            title = getattr(item, "title", None) or ""
            out.append((level, title, page))

    try:
        walk(reader.outline, 1)
    except Exception:  # noqa: BLE001 - a broken outline is no outline
        return []
    return out


def _labels(reader, count):
    try:
        labels = list(reader.page_labels)
    except Exception:  # noqa: BLE001 - broken labels: the physical numbers
        labels = []
    if len(labels) != count:
        labels = [str(k + 1) for k in range(count)]
    return [label or str(k + 1) for k, label in enumerate(labels)]


def _metadata(reader):
    try:
        info = reader.metadata
    except Exception:  # noqa: BLE001 - broken information: no title nor author
        info = None
    rights = ""
    try:
        xmp = reader.xmp_metadata
        values = (xmp.dc_rights or {}) if xmp is not None else {}
        rights = values.get("x-default") or next(iter(values.values()), "")
    except Exception:  # noqa: BLE001 - broken XMP: no rights
        rights = ""
    lang = ""
    try:
        lang = str(reader.trailer["/Root"].get("/Lang") or "")
    except Exception:  # noqa: BLE001
        lang = ""

    def text(key):
        try:
            value = getattr(info, key, None) if info is not None else None
        except Exception:  # noqa: BLE001
            value = None
        # an empty entry can be a null object: only strings are text
        return " ".join(value.split()) if isinstance(value, str) else ""

    return {"title": text("title"), "author": text("author"),
            "rights": " ".join(str(rights or "").split()), "lang_hint": lang.strip("()/ ")}


def _save_png(image, path):
    if image.mode not in ("1", "L", "LA", "P", "RGB", "RGBA", "I"):
        image = image.convert("RGB")
    image.save(str(path), format="PNG")


def _images(reader_page, plumber_page, page_number, media):
    """The images of a page as files in media/ (§5.3): [(top, html)]. The data comes from
    pypdf by the name of the image; an image pypdf cannot decode is rendered from its
    region when pypdfium2 is there, otherwise left out."""
    try:
        data = {Path(im.name).stem: im for im in reader_page.images}
    except Exception:  # noqa: BLE001 - images pypdf cannot list
        data = {}
    placed = sorted(plumber_page.images, key=lambda im: (im["top"], im["x0"]))
    out = []
    for k, im in enumerate(placed):
        if im["x1"] - im["x0"] < 1 or im["bottom"] - im["top"] < 1:
            continue
        name = f"picture-{page_number:04d}-{k:02d}.png"
        found = data.get(str(im.get("name") or ""))
        try:
            if found is not None:
                _save_png(found.image, media / name)
            else:
                bbox = (max(im["x0"], 0), max(im["top"], 0), min(im["x1"], plumber_page.width),
                        min(im["bottom"], plumber_page.height))
                shot = plumber_page.crop(bbox).to_image(resolution=PDF_COVER_DPI)
                _save_png(shot.original, media / name)
        except Exception:  # noqa: BLE001 - an image that cannot be written is left out
            continue
        out.append((im["top"], f'<p><img src="media/{name}" alt=""></p>'))
    return out


# -- extraction

def _open(src, pypdf, pdfplumber):
    try:
        reader = pypdf.PdfReader(str(src))
        if reader.is_encrypted and not reader.decrypt(""):
            raise Stop("the PDF is protected by a password",
                       "tell the user to provide a copy without a password, then stop")
        count = len(reader.pages)
    except Stop:
        raise
    except Exception as e:  # noqa: BLE001 - any failure to open is an unreadable source
        raise Stop(f"the PDF cannot be opened: {e}", "tell the user and stop")
    if count == 0:
        raise Stop("the PDF has no pages", "tell the user and stop")
    try:
        plumber = pdfplumber.open(str(src), password="")
    except Exception as e:  # noqa: BLE001
        raise Stop(f"the PDF cannot be opened: {e}", "tell the user and stop")
    return reader, plumber


def _page_lines(page, tables):
    """The lines of a page outside its tables, as plain dicts."""
    view = page
    for t in tables:
        try:
            view = view.outside_bbox(t.bbox)
        except ValueError:
            continue
    lines = []
    for line in view.extract_text_lines(return_chars=True, strip=True):
        if not line["text"].strip():
            continue
        lines.append({"text": line["text"], "x0": line["x0"], "x1": line["x1"],
                      "top": line["top"], "bottom": line["bottom"], "size": _size(line)})
    return lines


def extract_pdf(src, wf):
    """(body with page markers, metadata, facts) of a PDF source with the reduced
    extraction (§5.3)."""
    pypdf, pdfplumber = deps.require_reduced()
    versions = deps.reduced_versions()
    reader, plumber = _open(src, pypdf, pdfplumber)
    media = wf.media
    try:
        pages = plumber.pages
        # §5.4: scanned, before anything is written
        chars = [sum(1 for c in p.chars if c.get("text", "").strip()) for p in pages]
        average = sum(chars) / len(chars)
        if average < SCANNED_MIN_CHARS_PER_PAGE:
            raise Stop(f"the PDF is probably scanned: {average:.0f} characters of selectable "
                       f"text per page on average (under {SCANNED_MIN_CHARS_PER_PAGE})",
                       "tell the user in one message that the PDF has no selectable text and "
                       "suggest passing it through an OCR first (out of scope for the skill), "
                       "then stop")

        labels = _labels(reader, len(pages))
        toc = _outline(reader)
        cover = is_cover(toc, labels[0])
        found = _metadata(reader)

        # first pass: lines outside the tables, and the tables
        raw = []
        for page in pages:
            tables = page.find_tables()
            raw.append((page, tables, _page_lines(page, tables)))
        running = running_lines([(page.height, lines) for page, _t, lines in raw])

        media.mkdir(parents=True, exist_ok=True)
        parts, no_text = [], []
        for p, (page, tables, lines) in enumerate(raw):
            number = p + 1
            kept = [line for i, line in enumerate(lines) if (p, i) not in running]
            entries = [(lvl, title) for lvl, title, page_no in toc if page_no == number
                       and title.strip()
                       and not (cover and number == 1 and _norm(title) in PDF_COVER_WORDS)]
            items = [(top, f"<{tag}>{escape(text)}</{tag}>")
                     for top, tag, text in blocks_of_lines(kept, entries)]
            for t in tables:
                html = table_html(t.extract())
                if html:
                    items.append((t.bbox[1], html))
            items.extend(_images(reader.pages[p], page, number, media))
            has_text = any(re.search(r"\w", line["text"]) for line in kept) or any(
                re.search(r"\w", " ".join(c or "" for row in t.extract() for c in row))
                for t in tables)
            if not has_text:
                no_text.append(number)
            body = page_html(items)
            parts.append(marker_line(number, labels[p], has_text) + ("\n" + body if body else ""))
        if cover:
            try:
                shot = pages[0].to_image(resolution=PDF_COVER_DPI)
                _save_png(shot.original, media / COVER_FILE)
            except Exception:  # noqa: BLE001 - without pypdfium2 there is no cover
                cover = False
    finally:
        plumber.close()

    root, _defects = parse("\n".join(parts))
    body = Node("body", {}, list(root.children))
    if cover:
        drop_cover_images(body)
    used = {Path(img.get("src") or "").name for img in body.find_all("img")} | {COVER_FILE}
    for f in media.iterdir():
        if f.name not in used:
            f.unlink()
    facts = {"version": f"pypdf {versions[0]}, pdfplumber {versions[1]}", "pages": len(pages),
             "toc": toc, "cover": "media/" + COVER_FILE if cover else None, "formulas": 0,
             "no_text": no_text, "unmatched_notes": []}
    return body, found, facts
