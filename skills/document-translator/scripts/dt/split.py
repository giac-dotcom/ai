"""split: proposal of the split from the headings of work.html (§5.7) and its
corrections (§5.8).

A split is a partition of the top-level blocks of the work page, from the first
block after the title of the document to the last one, into chapters (rows of the
table). Each row stores its block range and a few facts; its title, level, position,
size and notes are derived from the range, so that the corrections compose:

- `starts`: where the entries joined in the row begin (more than one after a merge);
- `kind`: `part` for the pieces of a document without structure, else null;
- `group`: start of the chapter of origin, for the pieces of a chapter split by size;
- `excluded`, `page_numbers` (printed table of contents or index), `renamed`.
"""

import difflib
import re

from .constants import (CHAPTER_MAX_WORDS, CHAPTER_MIN_WORDS, GRANULARITY_MIN_ENTRIES,
                        LANGUAGE_SAMPLE_CHARS, LANGUAGE_SAMPLE_PARAGRAPHS,
                        PAGE_LIST_MIN_ENTRIES, PAGE_LIST_MIN_SHARE, SPLIT_NEAREST_POINTS,
                        UNSTRUCTURED_MAX_HEADINGS)
from .htmltree import body_of, is_page_marker, parse, top_blocks
from .normalize import HEADINGS
from .output import Stop, UsageError
from .store import dump_json, read_json, sha256_bytes, sha256_file, write_text_atomic
from .words import count_words

FRONT_MATTER = "Front matter"
CONTINUED = "(continued)"
MERGED = "A – C"
PART = "Part N"
SPLIT_VERSION = 2

ROW_FACTS = ("start", "end", "starts", "kind", "group", "excluded", "page_numbers", "renamed")


def _norm(text):
    return " ".join(text.split()).casefold()


_NUMBERING = re.compile(r"^\(?(?:\d+(?:\.\d+)*|[ivxlcdm]+|[a-z])[.):]?\s+", re.I)


def _unnumbered(text):
    return _NUMBERING.sub("", _norm(text), count=1)


def structure(body):
    """Top-level blocks of the work page and its headings; for a PDF also the physical
    page of each block and the pages ({number, label, no_text, first}: first is the
    index of the first block at or after the page marker)."""
    blocks, pages, markers = [], [], []
    for c in body.children:
        if c.tag is None:
            continue
        if is_page_marker(c):
            number = int(c.get("data-page"))
            markers.append({"number": number, "label": c.get("data-label") or str(number),
                            "no_text": c.get("data-no-text") == "yes", "first": len(blocks)})
            continue
        blocks.append(c)
        pages.append(markers[-1]["number"] if markers else None)
    headings = []
    for i, b in enumerate(blocks):
        if b.tag in HEADINGS:
            headings.append({"index": i, "level": int(b.tag[1]),
                             "text": " ".join(b.text_content().split()), "id": b.get("id")})
    return {"blocks": blocks, "headings": headings, "pages": pages, "markers": markers}


def document_title(struct, meta_title):
    """Title of the document (§5.6): metadata, else the single heading at the top.

    Returns (title, index of the title heading left out of the chapters or None).
    A single heading at the top (first block, only heading of the highest level) is
    the title of the document and is not a chapter boundary (§5.7); it is left out
    of the chapters when it repeats the metadata title or there is none, since the
    title block of the result document already carries it (§10.1)."""
    heads = struct["headings"]
    if not heads or heads[0]["index"] != 0:
        return meta_title, None
    top = heads[0]["level"]
    if any(h["level"] <= top for h in heads[1:]):
        return meta_title, None
    if not meta_title:
        return heads[0]["text"], 0
    if _norm(meta_title) == _norm(heads[0]["text"]):
        return meta_title, 0
    return meta_title, None


# -- the work page as the split sees it

class Doc:
    def __init__(self, body, meta_title="", nav=None):
        """nav: the entries of an EPUB nav, or of the outline of a PDF, as blocks of the
        work page ({index, level, title[, approximate]}, from extract); they replace the
        headings as sources of the boundaries."""
        struct = structure(body)
        self.blocks = struct["blocks"]
        self.pages = struct["pages"]
        self.markers = struct["markers"]
        self.paginated = bool(self.markers)
        self.page_info = {m["number"]: m for m in self.markers}
        heads = struct["headings"]
        self.title, self.title_index = document_title(struct, meta_title)
        self.first = 1 if self.title_index == 0 else 0
        # a single heading at the top is skipped even when kept in the front matter (§5.7)
        self.skip_top = bool(heads) and heads[0]["index"] == 0 and \
            not any(h["level"] <= heads[0]["level"] for h in heads[1:])
        self.candidates = heads[1:] if self.skip_top else heads
        self.heads = {h["index"]: h for h in heads if h["index"] >= self.first}
        self.nav_titles = {}
        # PDF: outline entries without a matching heading, at the start of their page
        self.approx = {e["index"] for e in nav or [] if e.get("approximate")}
        entries = self._nav_candidates(nav or [])
        if entries:
            # EPUB: boundaries from the entries of the nav, not from the files of the spine
            # nor from the headings (§5.5, §5.7)
            self.candidates = entries
            self.nav_titles = {e["index"]: e["text"] for e in entries}
        self.texts = [" ".join(b.text_content().split()) for b in self.blocks]
        self.words = [count_words(t) for t in self.texts]
        self._cum = [0]
        for w in self.words:
            self._cum.append(self._cum[-1] + w)
        self._paths = self._compute_paths()

    def _nav_candidates(self, nav):
        top = 0 if self.skip_top else None
        out = []
        for e in nav:
            i = e["index"]
            if i < self.first or i == top or i >= len(self.blocks):
                continue
            text = self.heads[i]["text"] if i in self.heads and not e.get("approximate") \
                else " ".join(e["title"].split())
            out.append({"index": i, "level": e["level"], "text": text,
                        "id": self.blocks[i].get("id")})
        return out

    def wsum(self, s, e):
        return self._cum[e] - self._cum[s]

    def _compute_paths(self):
        paths, stack = [], []
        cands = {h["index"]: h for h in self.candidates}
        for i in range(len(self.blocks)):
            h = cands.get(i)
            if h:
                while stack and stack[-1]["level"] >= h["level"]:
                    stack.pop()
            paths.append([s["text"] for s in stack])
            if h:
                stack.append(h)
        return paths

    def path(self, b):
        return self._paths[b] if b < len(self._paths) else []

    def heading_before(self, b, lo):
        """The nearest heading in [lo, b)."""
        for i in range(b - 1, lo - 1, -1):
            if i in self.heads:
                return self.heads[i]
        return None

    def page_range(self, s, e, first_row=False):
        """Physical pages of the blocks [s, e), with the pages without blocks that follow
        them; the first row also takes the pages before its first block."""
        a = self.markers[0]["number"] if first_row else self.pages[s]
        last = self.pages[e - 1]
        nxt = self.pages[e] if e < len(self.blocks) else self.markers[-1]["number"] + 1
        return a, max(last, nxt - 1)

    def pages_text(self, a, b):
        """"3–5", plus the printed labels when they differ: "3–5 (printed i–iii)"."""
        def label(p):
            return self.page_info[p]["label"] if p in self.page_info else str(p)
        text = f"{a}–{b}" if b > a else f"{a}"
        printed = f"{label(a)}–{label(b)}" if b > a else label(a)
        return text if printed == text else f"{text} (printed {printed})"

    def page_start(self, n):
        """Block where physical page n starts (the first block after its marker)."""
        info = self.page_info.get(n)
        if info is None or info["first"] >= len(self.blocks):
            return None
        return info["first"]

    def first_words(self, b, n=8):
        words = self.texts[b].split()
        return " ".join(words[:n]) + (" …" if len(words) > n else "")


# -- proposal (§5.7)

def _block_units(doc, s, e):
    """Units for a split between paragraphs: one top-level block each, a heading glued
    to the block that follows it. Never inside a table, a list, a pre or a figure."""
    units, i = [], s
    while i < e:
        j = i
        while j < e - 1 and j in doc.heads:
            j += 1
        units.append((i, j + 1))
        i = j + 1
    return units


def _pack(doc, units, recurse):
    """Consecutive units packed up to the maximum; a unit over it is split again
    (heading units) or stays whole (a single block over the threshold)."""
    out, cur = [], None
    for a, b in units:
        if doc.wsum(a, b) > CHAPTER_MAX_WORDS:
            pieces = split_range(doc, a, b) if recurse else [(a, b)]
            if cur and all(i in doc.heads for i in range(*cur)):
                # headings alone never make a piece: they go with what follows them
                pieces[0] = (cur[0], pieces[0][1])
            elif cur:
                out.append(cur)
            cur = None
            out.extend(pieces)
        elif cur and doc.wsum(cur[0], b) <= CHAPTER_MAX_WORDS:
            cur = (cur[0], b)
        else:
            if cur:
                out.append(cur)
            cur = (a, b)
    if cur:
        out.append(cur)
    return out


def split_range(doc, s, e):
    """Pieces of [s, e) under the maximum: at the next heading level, repeating, then
    between paragraphs (§5.7)."""
    if doc.wsum(s, e) <= CHAPTER_MAX_WORDS:
        return [(s, e)]
    subs = [i for i in range(s + 1, e) if i in doc.heads]
    if subs:
        level = min(doc.heads[i]["level"] for i in subs)
        bounds = [s] + [i for i in subs if doc.heads[i]["level"] == level] + [e]
        return _pack(doc, list(zip(bounds, bounds[1:])), True)
    return _pack(doc, _block_units(doc, s, e), False)


_PAGE_NUMBERS = re.compile(
    r"[^\W\d_].*?(?:(?:\s|,|\.{2,}|…|·)\s*\d{1,4}(?:\s*[-–]\s*\d{1,4})?"
    r"(?:\s*,\s*\d{1,4}(?:\s*[-–]\s*\d{1,4})?)*"
    r"|(?:\.{2,}|…)\s*[ivxlcdm]{1,7})\s*$", re.I | re.S)


def _entries(block):
    """Text of the entries of a block: list items without their sublists, table rows,
    paragraphs outside lists and tables."""
    out = []
    for n in block.iter():
        if n.tag == "li":
            out.append(" ".join(t for c in n.children if c.tag not in ("ul", "ol")
                                for t in [c.text if c.tag is None else c.text_content()]))
        elif n.tag == "tr":
            out.append(" ".join(c.text_content() for c in n.children if c.tag is not None))
        elif n.tag in ("p", "dt", "dd"):
            anc, inside = n.parent, False
            while anc is not None:
                if anc.tag in ("li", "td", "th"):
                    inside = True
                    break
                anc = anc.parent
            if not inside:
                out.append(n.text_content())
    return [" ".join(t.split()) for t in out if t.strip()]


def has_page_numbers(doc, s, e):
    """A printed table of contents or an index: entries that end with page numbers (§5.7)."""
    total = doc.wsum(s, e)
    if not total:
        return False
    matching, words = 0, 0
    for b in doc.blocks[s:e]:
        for text in _entries(b):
            if _PAGE_NUMBERS.match(text):
                matching += 1
                words += count_words(text)
    return matching >= PAGE_LIST_MIN_ENTRIES and words >= PAGE_LIST_MIN_SHARE * total


def _row(start, end, starts=None, kind=None, group=None, excluded=False,
         page_numbers=False, renamed=None):
    return {"start": start, "end": end, "starts": starts or [start], "kind": kind,
            "group": group, "excluded": excluded, "page_numbers": page_numbers,
            "renamed": renamed}


def _entries_of(doc):
    """Front matter and entries of the granularity level, with their parent."""
    counts = {}
    for h in doc.candidates:
        counts[h["level"]] = counts.get(h["level"], 0) + 1
    levels = sorted(lv for lv, n in counts.items() if n >= GRANULARITY_MIN_ENTRIES)
    if len(doc.candidates) <= UNSTRUCTURED_MAX_HEADINGS or not levels:
        return None
    level = levels[0]
    starts = [h["index"] for h in doc.candidates if h["level"] <= level]
    entries = []
    if starts[0] > doc.first:
        entries.append({"start": doc.first, "end": starts[0], "front": True, "parent": None})
    bounds = starts + [len(doc.blocks)]
    for a, b in zip(bounds, bounds[1:]):
        entries.append({"start": a, "end": b, "front": False, "parent": tuple(doc.path(a))})
    return entries


def propose(body, meta_title, nav=None):
    doc = Doc(body, meta_title, nav)
    first, end = doc.first, len(doc.blocks)
    split = {"version": SPLIT_VERSION, "title": doc.title, "title_index": doc.title_index,
             "first": first, "mode": "structured", "front_end": None, "corrections": []}
    rows = []
    entries = _entries_of(doc)
    total = doc.wsum(first, end)
    if first >= end:
        pass
    elif total < CHAPTER_MIN_WORDS or (entries is None and total <= CHAPTER_MAX_WORDS):
        # under the minimum, or without structure under the maximum: one chapter (§5.7)
        split["mode"] = "single"
        rows.append(_row(first, end))
    elif entries is None:
        split["mode"] = "parts"
        rows = [_row(a, b, kind="part") for a, b in _pack(doc, _block_units(doc, first, end),
                                                         False)]
    else:
        if entries[0]["front"]:
            split["front_end"] = entries[0]["end"]
        for ent in entries:
            ent["words"] = doc.wsum(ent["start"], ent["end"])
            ent["excluded"] = has_page_numbers(doc, ent["start"], ent["end"])
            ent["pieces"] = split_range(doc, ent["start"], ent["end"])
        i = 0
        while i < len(entries):
            ent = entries[i]

            def mergeable(e):
                return not e["front"] and not e["excluded"] and len(e["pieces"]) == 1

            if not mergeable(ent) or ent["words"] >= CHAPTER_MIN_WORDS:
                group = ent["start"] if len(ent["pieces"]) > 1 else None
                for a, b in ent["pieces"]:
                    rows.append(_row(a, b, group=group, excluded=ent["excluded"],
                                     page_numbers=ent["excluded"]))
                i += 1
                continue
            # under the minimum: joined with the next entries of the same parent until
            # the group reaches the minimum, never over the maximum (§5.7). Only the
            # processing changes: the cut keeps every heading of the source.
            group, words, j = [ent], ent["words"], i + 1
            while (words < CHAPTER_MIN_WORDS and j < len(entries) and mergeable(entries[j])
                   and entries[j]["parent"] == ent["parent"]
                   and words + entries[j]["words"] <= CHAPTER_MAX_WORDS):
                group.append(entries[j])
                words += entries[j]["words"]
                j += 1
            rows.append(_row(ent["start"], group[-1]["end"], [g["start"] for g in group]))
            i = j
    split["chapters"] = rows
    return derive(doc, split)


# -- derived facts of each row

def _label_at(doc, split, b, lo):
    """Title of a row or of a joined entry starting at block b: (text, automatic part)."""
    if split["mode"] == "structured" and split.get("front_end") and b == split["first"]:
        return FRONT_MATTER, FRONT_MATTER
    if b in doc.heads:
        return doc.heads[b]["text"], None
    if b in doc.nav_titles:
        return doc.nav_titles[b], None
    if b == split["first"]:
        # the whole document as one chapter carries its title; once divided, the text
        # before the first heading is the front matter
        if doc.title and len(split["chapters"]) == 1:
            return doc.title, None
        return FRONT_MATTER, FRONT_MATTER
    h = doc.heading_before(b, split["first"])
    base = h["text"] if h else _label_at(doc, split, split["first"], lo)[0]
    if base.endswith(" " + CONTINUED):
        base = base[:-len(CONTINUED) - 1]
    return f"{base} {CONTINUED}", CONTINUED


def _oversize_ok(doc, row):
    """A row over the maximum is allowed only as a single block over the threshold,
    with at most the headings glued to it."""
    big = [i for i in range(row["start"], row["end"]) if doc.words[i] > CHAPTER_MAX_WORDS]
    return len(big) == 1 and all(i in doc.heads for i in range(row["start"], row["end"])
                                 if i != big[0])


def derive(doc, split):
    rows = split["chapters"]
    split["paginated"] = doc.paginated
    part = 0
    groups = {}
    for row in rows:
        if row["group"] is not None:
            groups.setdefault(row["group"], []).append(row)
    for row in rows:
        autos = []
        if row["kind"] == "part":
            part += 1
            title, autos = f"Part {part}", [PART]
        else:
            title, auto = _label_at(doc, split, row["start"], row["start"])
            if auto:
                autos.append(auto)
            if len(row["starts"]) > 1:
                last, auto = _label_at(doc, split, row["starts"][-1], row["start"])
                title = f"{title} – {last}"
                autos.append(MERGED)
                if auto and auto not in autos:
                    autos.append(auto)
        if row["renamed"]:
            title, autos = row["renamed"], []
        row["title"] = title
        row["auto_title"] = ", ".join(autos) or None
        row["level"] = doc.heads[row["start"]]["level"] if row["start"] in doc.heads \
            and row["kind"] != "part" else None
        row["path"] = doc.path(row["start"])
        row["words"] = doc.wsum(row["start"], row["end"])
        notes = []
        members = groups.get(row["group"], [])
        if len(members) > 1:
            origin = _label_at(doc, split, row["group"], row["group"])[0]
            notes.append(f"piece {members.index(row) + 1}/{len(members)} of «{origin}»")
        if row["words"] > CHAPTER_MAX_WORDS:
            notes.append("block over the threshold")
        if row["page_numbers"]:
            notes.append("printed table of contents or index" if row["excluded"]
                         else "source page numbers")
        if any(s in doc.approx for s in row["starts"]):
            notes.append("approximate boundary")
        if doc.paginated:
            a, b = doc.page_range(row["start"], row["end"], row["start"] == split["first"])
            empty = [str(p) for p in range(a, b + 1)
                     if doc.page_info.get(p, {}).get("no_text")]
            if empty:
                notes.append(f"page{'s' if len(empty) > 1 else ''} without text: "
                             + ", ".join(empty))
            row["position"] = doc.pages_text(a, b)
        elif row["kind"] == "part":
            row["position"] = (f"from “{doc.first_words(row['start'], 4)}” to "
                               f"“{doc.first_words(row['end'] - 1, 4)}”")
        else:
            row["position"] = " › ".join(row["path"])
        row["notes"] = notes
    return split


# -- corrections (§5.8)

def _stop_points(doc, shown, points, reason, extra=None, query=None):
    details = list(extra or [])
    if not points and query:
        # nothing valid inside the chapter: the most similar points of the document
        everywhere = [b for b in range(shown[0]["start"] + 1, len(doc.blocks))] if shown else []
        points = _similar(doc, query, everywhere, lambda b: _norm(doc.texts[b]))
    for b in points[:SPLIT_NEAREST_POINTS]:
        details.append("valid: " + _describe(doc, shown, b))
    raise Stop(reason, "tell the user, show the nearest valid points, and ask where the "
                       "chapter should start", details)


def _row_number(shown, b):
    for n, row in enumerate(shown, 1):
        if row["start"] <= b < row["end"]:
            return n
    return None


def _describe(doc, shown, b):
    n = _row_number(shown, b)
    if b in doc.heads:
        return f"\"{doc.heads[b]['text']}\" (chapter {n}, heading h{doc.heads[b]['level']})"
    h = doc.heading_before(b, 0)
    where = f"after the heading \"{h['text']}\"" if h else "at the start of the document"
    return f"text:\"{doc.first_words(b)}\" (chapter {n}, {where})"


def _similar(doc, query, points, key):
    q = _norm(query)
    scored = []
    for b in points:
        text = key(b)
        if text:
            scored.append((difflib.SequenceMatcher(None, q, text[:len(q) + 10]).ratio(), b))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [b for _r, b in scored]


def _parse_selector(sel):
    if sel.startswith("page:"):
        return "page", sel[5:]
    if sel.startswith("text:"):
        text = sel[5:].strip()
        if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'“”":
            text = text[1:-1]
        return "text", text.strip("“”\"' ")
    text = sel.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1]
    return "title", text


def _top_index(doc, node):
    while node.parent is not None and node.parent.tag != "body":
        node = node.parent
    for i, b in enumerate(doc.blocks):
        if b is node:
            return i
    return None


def _starts_block(doc, b, node):
    """True when node is where the text of top-level block b starts."""
    for n in doc.blocks[b].iter():
        if n.text_content().strip():
            if n is node:
                return True
            if n.tag in ("p", "li", "td", "th", "dt", "dd", "pre", "figcaption") or \
                    n.tag in HEADINGS:
                return False
    return False


def resolve(doc, shown, sel, lo, hi, label):
    """Block index of a selector strictly inside [lo, hi), or a STOP (§5.8)."""
    kind, value = _parse_selector(sel)
    inside = list(range(lo + 1, hi))
    if kind == "page":
        if not doc.paginated:
            raise Stop("page: selectors work only for paginated sources such as PDF",
                       "use a heading or text:\"start of the paragraph\" as the boundary")
        return _resolve_page(doc, shown, value, lo, hi, label)
    if not value:
        raise UsageError(f"empty selector for {label}")
    if kind == "title":
        heads = [b for b in range(lo, hi) if b in doc.heads]
        hits = [b for b in heads if _norm(doc.heads[b]["text"]) == _norm(value)]
        if not hits:
            hits = [b for b in heads if _unnumbered(doc.heads[b]["text"]) == _unnumbered(value)]
        if len(hits) > 1:
            _stop_points(doc, shown, hits, f"the heading \"{value}\" appears more than once "
                         f"in {label}")
        if hits and hits[0] > lo:
            return hits[0]
        if hits:
            _stop_points(doc, shown, [b for b in inside if b in doc.heads] or inside,
                         f"\"{value}\" is already the start of {label}")
        points = [b for b in inside if b in doc.heads] or inside
        _stop_points(doc, shown, _similar(doc, value, points, lambda b: _norm(doc.texts[b])),
                     f"no heading \"{value}\" in {label}", query=value)
    # text: the start of a paragraph, spaces and case normalized
    q = _norm(value)
    valid, invalid = set(), set()
    for b in range(len(doc.blocks)):
        for n in doc.blocks[b].iter():
            if n.tag in ("p", "li", "td", "th", "dt", "dd", "pre", "figcaption"):
                if _norm(n.text_content()).startswith(q):
                    (valid if _starts_block(doc, b, n) else invalid).add(b)
    here = sorted(b for b in valid if lo <= b < hi)
    if len(here) > 1:
        _stop_points(doc, shown, here, f"text:\"{value}\" starts more than one paragraph in "
                     f"{label}: say which one")
    if here and here[0] > lo:
        return here[0]
    if here:
        _stop_points(doc, shown, inside, f"text:\"{value}\" is already the start of {label}")
    within = sorted(b for b in invalid if lo <= b < hi)
    if within:
        b = within[0]
        tag = doc.blocks[b].tag
        points = [p for p in (b, b + 1) if lo < p < hi]
        _stop_points(doc, shown, points, f"text:\"{value}\" is inside a block ({tag}) that "
                     "cannot be split: a boundary falls only between top-level blocks")
    elsewhere = sorted(valid | invalid)
    extra = [f"found in chapter {_row_number(shown, b)}" for b in elsewhere[:3]]
    _stop_points(doc, shown, _similar(doc, value, inside, lambda b: _norm(doc.texts[b])),
                 f"no paragraph of {label} starts with \"{value}\"", extra, query=value)


def _resolve_page(doc, shown, value, lo, hi, label):
    """page:N, N the physical page of the table: the boundary falls where page N starts,
    on the first block after its marker (§5.8)."""
    try:
        n = int(value.strip())
    except ValueError:
        raise UsageError(f"page:{value}: give the physical page number shown in the table")
    b = doc.page_start(n)
    if b is not None and lo < b < hi:
        return b
    last = doc.markers[-1]["number"]
    if n not in doc.page_info:
        reason = f"there is no page {n}: the document has pages 1–{last}"
    elif b == lo:
        reason = f"page {n} is already the start of {label}"
    else:
        reason = f"page {n} is not a boundary inside {label}"
    starts = sorted({m["first"]: m for m in doc.markers
                     if lo < m["first"] < hi and doc.pages[m["first"]] == m["number"]}.values(),
                    key=lambda m: (abs(m["number"] - n), m["number"]))
    details = []
    for m in starts[:SPLIT_NEAREST_POINTS]:
        printed = "" if m["label"] == str(m["number"]) else f", printed {m['label']}"
        details.append(f"valid: page:{m['number']} (chapter {_row_number(shown, m['first'])}"
                       f"{printed})")
    if not details:
        _stop_points(doc, shown, [b for b in range(lo + 1, hi) if b in doc.heads]
                     or list(range(lo + 1, hi)), reason)
    raise Stop(reason, "tell the user, show the nearest valid points, and ask where the "
                       "chapter should start", details)


def _int(value, op):
    try:
        return int(value)
    except ValueError:
        raise UsageError(f"--{op} takes chapter numbers of the table, not \"{value}\"")


def apply_corrections(doc, split, ops):
    """Apply the closed operations of split, numbered as in the table shown (§5.8).
    Nothing is written if one of them stops."""
    shown = [dict(r) for r in split["chapters"]]
    rows = [{k: (list(r[k]) if isinstance(r[k], list) else r[k]) for k in ROW_FACTS}
            for r in shown]
    for n, r in enumerate(rows, 1):
        r["_orig"] = {n}

    def number(value, op):
        n = _int(value, op)
        if not 1 <= n <= len(shown):
            raise Stop(f"there is no chapter {n}: the table has chapters 1–{len(shown)}",
                       "check the numbers against the table shown and run split again")
        return n

    def of(n):
        return [r for r in rows if n in r["_orig"]]

    def label(n):
        return f"chapter {n}"

    for op, args in ops:
        if op == "merge":
            a, b = number(args[0], op), number(args[1], op)
            if a >= b:
                raise Stop(f"--merge {a} {b}: give the first and the last chapter to merge",
                           "run split again with the numbers in order")
            i, j = rows.index(of(a)[0]), rows.index(of(b)[-1])
            if any(r["excluded"] for r in rows[i:j + 1]) and \
                    not all(r["excluded"] for r in rows[i:j + 1]):
                raise Stop(f"chapters {a}–{b} mix included and excluded material",
                           "include the excluded chapter first, or merge around it")
            starts = [s for r in rows[i:j + 1] for s in r["starts"]]
            groups = {r["group"] for r in rows[i:j + 1]}
            merged = _row(rows[i]["start"], rows[j]["end"], starts,
                          kind="part" if all(r["kind"] == "part" for r in rows[i:j + 1])
                          else None,
                          group=groups.pop() if len(groups) == 1 else None,
                          excluded=rows[i]["excluded"],
                          page_numbers=any(r["page_numbers"] for r in rows[i:j + 1]))
            merged["_orig"] = set().union(*(r["_orig"] for r in rows[i:j + 1]))
            rows[i:j + 1] = [merged]
        elif op == "divide":
            n = number(args[0], op)
            mine = of(n)
            b = resolve(doc, shown, args[1], mine[0]["start"], mine[-1]["end"], label(n))
            row = next(r for r in mine if r["start"] <= b < r["end"])
            if b == row["start"]:
                raise Stop(f"chapter {n} is already divided there",
                           "show the table again")
            first = dict(row, end=b, starts=[s for s in row["starts"] if s < b])
            second = dict(row, start=b, starts=[b] + [s for s in row["starts"] if s > b],
                          renamed=None, _orig=set(row["_orig"]))
            first["_orig"] = set(row["_orig"])
            i = rows.index(row)
            rows[i:i + 1] = [first, second]
        elif op == "end":
            n = number(args[0], op)
            row = of(n)[-1]
            i = rows.index(row)
            if i + 1 >= len(rows):
                raise Stop(f"chapter {n} is the last one: it ends with the document",
                           "to cut it, use --divide; to drop its end, divide and exclude")
            nxt = rows[i + 1]
            b = resolve(doc, shown, args[1], row["start"], nxt["end"], f"chapters {n}–"
                        f"{min(nxt['_orig'])}")
            if b == row["end"]:
                continue
            starts = row["starts"] + nxt["starts"]
            rows[i] = dict(row, end=b, starts=[s for s in starts if s < b])
            rows[i + 1] = dict(nxt, start=b, starts=[b] + [s for s in starts if s > b])
        elif op in ("exclude", "include"):
            for value in args:
                for r in of(number(value, op)):
                    r["excluded"] = op == "exclude"
        elif op == "rename":
            n = number(args[0], op)
            mine = of(n)
            if len(mine) > 1:
                raise Stop(f"chapter {n} was divided by this same command: rename the "
                           "pieces after showing the new table", "run split again")
            title = " ".join(args[1].split())
            if not title:
                raise UsageError("--rename needs a title")
            mine[0]["renamed"] = title
        else:
            raise UsageError(f"unknown operation {op}")

    # an included chapter over the maximum is split again (only an --include can bring
    # one); any other row over the maximum stops, unless it is a single block
    out = []
    for r in rows:
        if not r["excluded"] and doc.wsum(r["start"], r["end"]) > CHAPTER_MAX_WORDS and \
                not _oversize_ok(doc, r) and any(shown[k - 1]["excluded"] for k in r["_orig"]):
            pieces = split_range(doc, r["start"], r["end"])
            for a, b in pieces:
                out.append(dict(r, start=a, end=b, starts=[a],
                                group=r["start"] if len(pieces) > 1 else r["group"]))
            continue
        out.append(r)
    for r in out:
        w = doc.wsum(r["start"], r["end"])
        if not r["excluded"] and w > CHAPTER_MAX_WORDS and not _oversize_ok(doc, r):
            nums = "–".join(str(k) for k in sorted(r["_orig"]))
            raise Stop(f"chapter {nums} would have {w} words, over the maximum of "
                       f"{CHAPTER_MAX_WORDS} of the skill for one processing",
                       "tell the user that the limit belongs to the skill and propose to "
                       "keep the chapters apart")
    if all(r["excluded"] for r in out):
        raise Stop("every chapter would be excluded: nothing left to translate",
                   "show the table again and ask what to keep")
    _check_partition(split, out, len(doc.blocks))
    split = dict(split, chapters=[{k: r[k] for k in ROW_FACTS} for r in out])
    split["corrections"] = list(split.get("corrections", [])) + \
        [" ".join([f"--{op}"] + [str(a) for a in args]) for op, args in ops]
    return derive(doc, split)


def _check_partition(split, rows, n_blocks):
    pos = split["first"]
    for r in rows:
        assert r["start"] == pos and r["end"] > r["start"], "split rows are not a partition"
        assert r["starts"][0] == r["start"] and r["starts"] == sorted(set(r["starts"]))
        pos = r["end"]
    assert pos == n_blocks or not rows, "split rows do not cover the work page"


# -- files

def load_work(wf):
    if not wf.work_html.exists():
        raise Stop("the work page is missing", f"run extract -w {wf.path}")
    root, _ = parse(wf.work_html.read_text(encoding="utf-8"))
    return body_of(root)


def _meta_title(state):
    return state.get("metadata", {}).get("title", "")


def boundaries(state):
    """Entries that replace the headings as boundaries: the EPUB nav or the PDF outline."""
    return state.get("nav") or state.get("outline")


def current_split(wf, state):
    """split.json for the current work page: kept if it matches, proposed again otherwise."""
    work_hash = sha256_file(wf.work_html)
    split = read_json(wf.split_json)
    if not split or split.get("work_hash") != work_hash or split.get("version") != SPLIT_VERSION:
        split = propose(load_work(wf), _meta_title(state), boundaries(state))
        split["work_hash"] = work_hash
        write_text_atomic(wf.split_json, dump_json(split))
    return split


def correct(wf, state, ops):
    """Apply corrections to the split shown and write split.json once."""
    work_hash = sha256_file(wf.work_html)
    split = read_json(wf.split_json)
    if not split or split.get("work_hash") != work_hash or split.get("version") != SPLIT_VERSION:
        raise Stop("the split shown is no longer the current one",
                   f"run split -w {wf.path} without operations and show the whole table again")
    doc = Doc(load_work(wf), _meta_title(state), boundaries(state))
    new = apply_corrections(doc, split, ops)
    write_text_atomic(wf.split_json, dump_json(new))
    return new


def split_hash(wf):
    return sha256_bytes(wf.split_json.read_bytes())


def sample(body, split):
    """Paragraphs from different points of the included chapters (§5.7)."""
    blocks = top_blocks(body)
    included = [ch for ch in split["chapters"] if not ch["excluded"]]
    if not included:
        return []
    picks = sorted({0, len(included) // 2, len(included) - 1})
    out = []
    for i in picks[:LANGUAGE_SAMPLE_PARAGRAPHS]:
        ch = included[i]
        paras = [p for blk in blocks[ch["start"]:ch["end"]] for p in blk.iter() if p.tag == "p"]
        texts = [_text_without_notes(p) for p in paras]
        texts = [t for t in texts if t]
        if not texts:
            continue
        good = [t for t in texts if count_words(t) >= 8]
        text = good[0] if good else max(texts, key=len)
        if len(text) > LANGUAGE_SAMPLE_CHARS:
            text = text[:LANGUAGE_SAMPLE_CHARS].rsplit(" ", 1)[0] + " …"
        out.append(text)
    return out


def _text_without_notes(node):
    """The text of a paragraph without its notes (span.footnote, §6.3), which would stick
    to the sentence they are called from (ticket 53, F7)."""
    parts = []

    def walk(n):
        for c in n.children:
            if c.tag is None:
                parts.append(c.text)
            elif "footnote" in c.classes():
                parts.append(" ")
            else:
                walk(c)
    walk(node)
    return re.sub(r" ([.,;:!?])", r"\1", " ".join("".join(parts).split()))


TABLE_HEADER = "n | title | level | position | words | excluded | notes"
PAGES_HEADER = "n | title | level | pages | words | excluded | notes"


def table_header(split):
    """PDF: the pages column (physical pages, plus the printed label when it differs)."""
    return PAGES_HEADER if split.get("paginated") else TABLE_HEADER


def table_rows(split):
    rows = []
    for n, ch in enumerate(split["chapters"], 1):
        title = ch["title"] + (f" [automatic: {ch['auto_title']}]" if ch["auto_title"] else "")
        level = f"h{ch['level']}" if ch["level"] else "-"
        position = ch.get("position") or "-"
        rows.append(f"{n} | {title} | {level} | {position} | {ch['words']} | "
                    f"{'excluded' if ch['excluded'] else ''} | {'; '.join(ch['notes'])}"
                    .rstrip(" |"))
    return rows
