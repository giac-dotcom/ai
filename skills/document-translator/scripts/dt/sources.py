"""DOCX, EPUB and HTML sources before and after pandoc (§5.5, §5.6, §5.7).

Before pandoc, on a copy in the work folder (the user's file is never touched):

- DOCX: every `w:fldSimple` becomes its result runs, since pandoc's reader drops their
  text ("see Figure 3"); an index or table-of-contents entry (`XE`, `TC`) goes whole.
- HTML and every XHTML file of an EPUB: an id that pandoc's HTML reader loses (on `p`,
  `blockquote`, lists, `dt`/`dd`, `em`, …) becomes an empty anchor `<a id>` at the first
  inline content of the element, which pandoc keeps (§6.5).
- EPUB: a link to another file of the book carries only the file name (`ch2.xhtml#x`),
  the form pandoc rewrites into `#ch2.xhtml_x`; with a folder in it pandoc would leave
  it as it is.

What pandoc does not give is read here: the metadata of a DOCX (core properties, `w:lang`
of the default style), the nav (or `toc.ncx`) and the cover of an EPUB. After pandoc,
`epub_body` takes the cover out of the text (it goes at the start of the result document,
§10.1) and resolves the empty markers pandoc puts at the start of every file.
"""

import html
import posixpath
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .output import Stop

# Elements whose id pandoc's HTML reader keeps (checked with pandoc 3.9): li moves it to
# a span inside, which the normalization turns into an anchor.
KEEPS_ID = {"h1", "h2", "h3", "h4", "h5", "h6", "div", "section", "figure", "table", "td",
            "th", "pre", "img", "span", "a", "li", "code"}
INLINE = {"a", "abbr", "acronym", "b", "bdi", "bdo", "big", "br", "cite", "code", "data",
          "del", "dfn", "em", "font", "i", "img", "ins", "kbd", "mark", "math", "q", "s",
          "samp", "small", "span", "strike", "strong", "sub", "sup", "svg", "time", "tt",
          "u", "var", "wbr"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
        "source", "track", "wbr"}
# Nothing inside these is touched.
OPAQUE = {"head", "math", "svg", "script", "style", "template"}
# Notes are found by pandoc's EPUB reader through these ids: never moved.
NOTE_TYPES = {"footnote", "endnote", "rearnote", "note", "footnotes", "endnotes",
              "rearnotes"}
NOTE_ROLES = {"doc-footnote", "doc-endnote", "doc-endnotes"}

_ID_ATTR = re.compile(r"""\s+id\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'>/=`]+)""", re.I)
_HREF_ATTR = re.compile(r"""(\shref\s*=\s*)(?:"[^"]*"|'[^']*'|[^\s"'>`]+)""", re.I)


class _Scan(HTMLParser):
    """The tokens of an HTML text with their offsets: (kind, tag, attrs, start, end)."""

    def __init__(self, text):
        super().__init__(convert_charrefs=False)
        self.text = text
        self.events = []
        self._lines = [0]
        for m in re.finditer("\n", text):
            self._lines.append(m.end())
        self.feed(text)
        self.close()

    def _at(self):
        line, col = self.getpos()
        return self._lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        start = self._at()
        raw = self.get_starttag_text()
        self.events.append(("start", tag, dict(attrs), start, start + len(raw)))

    def handle_startendtag(self, tag, attrs):
        start = self._at()
        raw = self.get_starttag_text()
        self.events.append(("startend", tag, dict(attrs), start, start + len(raw)))

    def handle_endtag(self, tag):
        self.events.append(("end", tag, None, self._at(), None))

    def handle_data(self, data):
        start = self._at()
        self.events.append(("data", None, data, start, start + len(data)))

    def handle_entityref(self, name):
        self.events.append(("data", None, "&", self._at(), None))

    def handle_charref(self, name):
        self.events.append(("data", None, "&", self._at(), None))


def _types(attrs):
    return set((attrs.get("epub:type") or "").split())


def keep_ids(text, rewrite_href=None):
    """The HTML text with every id pandoc would lose moved into an empty anchor, and the
    hrefs passed through rewrite_href (href → new href or None). Only start tags change."""
    scan = _Scan(text)
    events = scan.events
    note_targets = set()
    # the ids inside a list with role="doc-endnotes", which pandoc's HTML reader turns into
    # notes, and the start tags inside it (whose ids are left to pandoc)
    endnote_ids, in_endnotes, stack = set(), set(), []
    for i, (kind, tag, attrs, _s, _e) in enumerate(events):
        if kind == "end":
            for k in range(len(stack) - 1, -1, -1):
                if stack[k][0] == tag:
                    del stack[k:]
                    break
            continue
        if kind not in ("start", "startend"):
            continue
        if any(a.get("role") == "doc-endnotes" for _t, a in stack):
            in_endnotes.add(i)
            if attrs.get("id"):
                endnote_ids.add(attrs["id"])
        if tag == "a" and ("noteref" in _types(attrs) or attrs.get("role") == "doc-noteref"):
            href = attrs.get("href") or ""
            if "#" in href:
                note_targets.add(unquote(href.split("#", 1)[1]))
        if kind == "start" and tag not in VOID:
            stack.append((tag, attrs))
    edits = []  # (offset, order, end, text)
    opaque = 0
    for i, (kind, tag, attrs, start, end) in enumerate(events):
        if kind == "end":
            if tag in OPAQUE and opaque:
                opaque -= 1
            continue
        if kind not in ("start", "startend"):
            continue
        if opaque:
            if kind == "start" and tag in OPAQUE:
                opaque += 1
            continue
        if kind == "start" and tag in OPAQUE:
            opaque += 1
            continue
        raw = text[start:end]
        new = raw
        href = attrs.get("href") or ""
        if (tag == "a" and i not in in_endnotes and href.startswith("#")
                and unquote(href[1:]) in endnote_ids and attrs.get("role") != "doc-noteref"):
            # a call of a note without its role: pandoc would drop the note
            new = re.sub(r"\s*(/?>)$", r' role="doc-noteref"\1', new, count=1)
        if rewrite_href and tag == "a" and attrs.get("href"):
            target = rewrite_href(attrs["href"])
            if target is not None:
                value = html.escape(target, quote=True)
                new = _HREF_ATTR.sub(lambda m: f'{m.group(1)}"{value}"', new, count=1)
        idv = attrs.get("id")
        if (idv and tag not in KEEPS_ID and tag not in VOID and kind == "start"
                and i not in in_endnotes
                and not (_types(attrs) & NOTE_TYPES) and attrs.get("role") not in NOTE_ROLES
                and idv not in note_targets):
            new = _ID_ATTR.sub("", new, count=1)
            at = end
            for kind2, tag2, data2, start2, _e2 in events[i + 1:]:
                if kind2 == "data":
                    if data2.strip():
                        at = start2
                        break
                    continue
                if kind2 == "end":
                    break
                if tag2 in INLINE:
                    at = start2
                    break
            edits.append((at, 0, at, f'<a id="{html.escape(idv, quote=True)}"></a>'))
        if new != raw:
            edits.append((start, 1, end, new))
    if not edits:
        return text
    out, pos = [], 0
    for at, _order, until, insert in sorted(edits, key=lambda e: (e[0], e[1])):
        out.append(text[pos:at])
        out.append(insert)
        pos = until
    out.append(text[pos:])
    return "".join(out)


def _read_text(data):
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


# -- HTML

def prepare_html(src, folder):
    """A copy of the HTML source with the ids pandoc would lose kept as anchors."""
    dest = Path(folder) / ("source.tmp" + src.suffix.lower())
    dest.write_text(keep_ids(_read_text(src.read_bytes())), encoding="utf-8")
    return dest


# -- DOCX

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DC = "{http://purl.org/dc/elements/1.1/}"
_ATTRS = r"""(?:[^>"']|"[^"]*"|'[^']*')*?"""
_FLD_EMPTY = re.compile(r"<w:fldSimple\b(" + _ATTRS + r")/>", re.S)
_FLD = re.compile(r"<w:fldSimple\b(" + _ATTRS + r")>((?:(?!<w:fldSimple\b).)*?)</w:fldSimple>",
                  re.S)
_INSTR = re.compile(r"""w:instr\s*=\s*(?:"([^"]*)"|'([^']*)')""")
# fields that are index or table-of-contents entries: hidden, they go whole
HIDDEN_FIELDS = {"XE", "TC", "RD"}


def _field_kind(attrs):
    m = _INSTR.search(attrs)
    instr = html.unescape((m.group(1) or m.group(2) or "") if m else "")
    words = instr.split()
    return words[0].upper() if words else ""


def flatten_simple_fields(xml):
    """Every w:fldSimple becomes its result runs, innermost first (§5.5)."""
    def keep_runs(m):
        return "" if _field_kind(m.group(1)) in HIDDEN_FIELDS else m.group(2)

    xml = _FLD_EMPTY.sub("", xml)
    while True:
        new = _FLD.sub(keep_runs, xml)
        if new == xml:
            return new
        xml = new


def _xml(z, name):
    try:
        return ET.fromstring(z.read(name))
    except (KeyError, ET.ParseError):
        return None


def docx_facts(z):
    """Metadata pandoc does not read from a DOCX: title, author and language of the core
    properties, rights of the custom properties, w:lang of the default style (§5.6, §5.7)."""
    facts = {}
    core = _xml(z, "docProps/core.xml")
    if core is not None:
        for key, tag in (("title", "title"), ("author", "creator")):
            el = core.find(DC + tag)
            if el is not None and (el.text or "").strip():
                facts[key] = " ".join(el.text.split())
    custom = _xml(z, "docProps/custom.xml")
    if custom is not None:
        for prop in custom:
            if (prop.get("name") or "").casefold() in ("rights", "copyright"):
                text = " ".join("".join(prop.itertext()).split())
                if text:
                    facts["rights"] = text
    styles = _xml(z, "word/styles.xml")
    if styles is not None:
        lang = styles.find(f"{W}docDefaults/{W}rPrDefault/{W}rPr/{W}lang")
        if lang is None:
            for style in styles.findall(f"{W}style"):
                if style.get(W + "type") == "paragraph" and style.get(W + "default") in ("1", "true"):
                    lang = style.find(f"{W}rPr/{W}lang")
                    break
        if lang is not None and lang.get(W + "val"):
            facts["lang_hint"] = lang.get(W + "val")
    return facts


def prepare_docx(src, folder):
    """A copy of the DOCX with the simple fields flattened, and the facts of docx_facts."""
    dest = Path(folder) / "source.tmp.docx"
    try:
        with zipfile.ZipFile(src) as z, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as out:
            facts = docx_facts(z)
            for info in z.infolist():
                data = z.read(info.filename)
                if info.filename.startswith("word/") and info.filename.endswith(".xml") \
                        and b"fldSimple" in data:
                    data = flatten_simple_fields(data.decode("utf-8")).encode("utf-8")
                out.writestr(info, data)
    except zipfile.BadZipFile:
        dest.unlink(missing_ok=True)
        raise Stop("the DOCX file cannot be read (not a valid DOCX)",
                   "tell the user the document seems damaged and stop")
    return dest, facts


# -- EPUB

OPF = "{http://www.idpf.org/2007/opf}"
OPS = "{http://www.idpf.org/2007/ops}"
XHTML = "{http://www.w3.org/1999/xhtml}"
NCX = "{http://www.daisy.org/z3986/2005/ncx/}"
CONTAINER = "{urn:oasis:names:tc:opendocument:xmlns:container}"
DOC_TYPES = {"application/xhtml+xml", "text/html"}


def _join(base_file, href):
    """(path inside the zip, fragment) of an href written in base_file, or None for an
    external href."""
    parts = urlsplit(href)
    if parts.scheme or parts.netloc:
        return None
    path = unquote(parts.path)
    frag = unquote(parts.fragment)
    if not path:
        return base_file, frag
    return posixpath.normpath(posixpath.join(posixpath.dirname(base_file), path)), frag


def pandoc_id(path, frag):
    """The id pandoc gives a place of an EPUB: the file name, then `_` and the id."""
    name = posixpath.basename(path)
    return f"{name}_{frag}" if frag else name


class Epub:
    """The package of an EPUB: its documents, nav entries and cover."""

    def __init__(self, z):
        container = _xml(z, "META-INF/container.xml")
        rootfile = container.find(f"{CONTAINER}rootfiles/{CONTAINER}rootfile") \
            if container is not None else None
        if rootfile is None or not rootfile.get("full-path"):
            raise Stop("the EPUB file cannot be read (no package document)",
                       "tell the user the document seems damaged and stop")
        self.opf_path = rootfile.get("full-path")
        opf = _xml(z, self.opf_path)
        if opf is None:
            raise Stop("the EPUB file cannot be read (damaged package document)",
                       "tell the user the document seems damaged and stop")
        base = posixpath.dirname(self.opf_path)
        self.items = {}
        for item in opf.iter(OPF + "item"):
            href = item.get("href")
            if not href:
                continue
            self.items[item.get("id")] = {
                "path": posixpath.normpath(posixpath.join(base, unquote(href))),
                "href": posixpath.normpath(unquote(href)),
                "type": item.get("media-type") or "",
                "properties": set((item.get("properties") or "").split())}
        self.docs = {i["path"] for i in self.items.values() if i["type"] in DOC_TYPES}
        spine = opf.find(OPF + "spine")
        self.ncx_id = spine.get("toc") if spine is not None else None
        cover = next((i for i in self.items.values() if "cover-image" in i["properties"]), None)
        if cover is None:
            for meta in opf.iter(OPF + "meta"):
                if meta.get("name") == "cover" and meta.get("content") in self.items:
                    cover = self.items[meta.get("content")]
                    break
        # pandoc extracts the cover with the other images, to media/ + its href (§5.6)
        self.cover = f"media/{cover['href']}" if cover and cover["type"].startswith("image/") \
            else None
        self.nav = self._nav(z) or self._ncx(z)

    def rewrite(self, base_file):
        """href → the same place with only the file name, for links between files."""
        def rewrite(href):
            if href.startswith("#"):
                return None
            joined = _join(base_file, href)
            if joined is None or joined[0] not in self.docs:
                return None
            name = posixpath.basename(joined[0])
            return f"{name}#{joined[1]}" if joined[1] else name
        return rewrite

    def _entry(self, base_file, href, level, label):
        joined = _join(base_file, href or "")
        if joined is None or joined[0] not in self.docs:
            return None
        return {"id": pandoc_id(*joined), "level": level, "title": " ".join(label.split())}

    def _nav(self, z):
        item = next((i for i in self.items.values() if "nav" in i["properties"]), None)
        root = _xml(z, item["path"]) if item else None
        if root is None:
            return []
        toc = next((n for n in root.iter(XHTML + "nav")
                    if "toc" in (n.get(OPS + "type") or "").split()), None)
        if toc is None:
            return []
        entries = []

        def walk(ol, level):
            for li in ol.findall(XHTML + "li"):
                link = li.find(XHTML + "a")
                if link is not None:
                    e = self._entry(item["path"], link.get("href"), level,
                                    "".join(link.itertext()))
                    if e:
                        entries.append(e)
                sub = li.find(XHTML + "ol")
                if sub is not None:
                    walk(sub, level + 1)

        top = toc.find(XHTML + "ol")
        if top is not None:
            walk(top, 1)
        return entries

    def _ncx(self, z):
        item = self.items.get(self.ncx_id) or next(
            (i for i in self.items.values() if i["type"] == "application/x-dtbncx+xml"), None)
        root = _xml(z, item["path"]) if item else None
        nav_map = root.find(NCX + "navMap") if root is not None else None
        if nav_map is None:
            return []
        entries = []

        def walk(parent, level):
            for point in parent.findall(NCX + "navPoint"):
                content = point.find(NCX + "content")
                label = point.find(f"{NCX}navLabel/{NCX}text")
                if content is not None:
                    e = self._entry(item["path"], content.get("src"), level,
                                    "".join(label.itertext()) if label is not None else "")
                    if e:
                        entries.append(e)
                walk(point, level + 1)

        walk(nav_map, 1)
        return entries


def prepare_epub(src, folder):
    """A copy of the EPUB with the ids kept and the links between files rewritten, and
    its package (nav entries as pandoc ids, cover)."""
    dest = Path(folder) / "source.tmp.epub"
    try:
        with zipfile.ZipFile(src) as z:
            book = Epub(z)
            with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as out:
                for info in z.infolist():
                    data = z.read(info.filename)
                    if info.filename in book.docs:
                        data = keep_ids(_read_text(data), book.rewrite(info.filename)) \
                            .encode("utf-8")
                    if info.filename == "mimetype":
                        out.writestr(info, data, compress_type=zipfile.ZIP_STORED)
                    else:
                        out.writestr(info, data)
    except zipfile.BadZipFile:
        dest.unlink(missing_ok=True)
        raise Stop("the EPUB file cannot be read (not a valid EPUB)",
                   "tell the user the document seems damaged and stop")
    return dest, book


def _only_child(node):
    kids = [c for c in node.children if c.tag is not None or c.text.strip()]
    return kids[0] if len(kids) == 1 else None


def _is_cover_block(node, cover):
    """A block that holds only the cover image (pandoc's own one at the top, or the
    page of the cover)."""
    while node is not None and node.tag in ("p", "div", "figure", "section"):
        node = _only_child(node)
    return node is not None and node.tag == "img" and node.get("src") == cover


def _file_marker(node, names):
    """The id of an empty marker pandoc puts at the start of every file, or None."""
    if node.tag != "p":
        return None
    child = _only_child(node)
    if child is None or child.tag != "span" or child.children or child.get("id") not in names:
        return None
    return child.get("id")


def epub_body(body, book, links):
    """The cover out of the text, and the markers of the file starts resolved (§5.9): the
    id of a file start that a link or a nav entry points to goes on the block that follows
    the marker, or becomes an alias of its id. Returns the aliases {file id: id}."""
    if book.cover:
        for block in [c for c in body.children if c.tag is not None]:
            if _is_cover_block(block, book.cover):
                block.remove()
    names = {posixpath.basename(p) for p in book.docs}
    aliases = {}
    blocks = [c for c in body.children if c.tag is not None]
    markers = [(b, _file_marker(b, names)) for b in blocks]
    for k, (block, idv) in enumerate(markers):
        if idv is None:
            continue
        block.remove()
        if idv not in links:
            continue
        following = next((b for b, other in markers[k + 1:] if other is None), None)
        if following is None:
            continue
        if following.get("id"):
            aliases[idv] = following.get("id")
        else:
            following.attrs["id"] = idv
    if aliases:
        for a in body.find_all("a"):
            href = a.get("href") or ""
            if href.startswith("#") and unquote(href[1:]) in aliases:
                a.attrs["href"] = "#" + aliases[unquote(href[1:])]
    return aliases


def drop_file_ids(body, book, links):
    """The id of a file start kept only for a nav entry, now resolved to its block, goes:
    the heading it landed on gets its id from its text at the cut, like any other."""
    names = {posixpath.basename(p) for p in book.docs}
    for n in list(body.iter()):
        idv = n.get("id")
        if idv in names and idv not in links:
            if n.tag == "a" and not n.children:
                n.remove()
            else:
                del n.attrs["id"]


def cleanup(path):
    if path is not None and Path(path).exists():
        if Path(path).is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            Path(path).unlink()

