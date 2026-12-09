"""Checks on the assembled document (§9.6), inside assemble, before the generation.

`check_document` fixes the assembled body in place and returns what it did; it reads
the image files and the page-reference patterns, nothing else.
"""

import json
import re
from functools import lru_cache
from urllib.parse import urlsplit

from .constants import skill_dir
from .htmltree import Node
from .normalize import HEADINGS, href_target

PROTECTED_TEXT = {"pre", "code"}


class DocumentFindings:
    def __init__(self):
        self.duplicates = {}     # id → chapters where it appears
        self.repairs = []        # (chapter, message)
        self.warnings = []       # (chapter, message)
        self.page_refs = 0


def _chapter_of(node):
    p = node
    while p is not None:
        if p.tag == "section" and p.get("id"):
            return p.get("id")
        p = p.parent
    return None


def _duplicates(body):
    seen = {}
    for n in body.iter():
        idv = n.get("id")
        if idv:
            seen.setdefault(idv, []).append(_chapter_of(n) or "-")
    return {k: v for k, v in seen.items() if len(v) > 1}


def _heading_trail(src_sec, target):
    """The headings that contain target in its source chapter, innermost first: the last
    heading before it (or target itself), then its parents level by level."""
    stack = []
    for n in src_sec.iter():
        if n.tag in HEADINGS:
            level = int(n.tag[1])
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, n.get("id")))
        if n.get("id") == target:
            return [h for _, h in reversed(stack) if h]
    return None


def _source_trail(sources, target):
    prefix = target.split("-", 1)[0]
    order = ([prefix] if prefix in sources else []) + [c for c in sources if c != prefix]
    for cid in order:
        trail = _heading_trail(sources[cid], target)
        if trail is not None:
            return trail
    return []


def _fix_links(body, sources, ids, f):
    """A href="#…" without destination points to the nearest heading still present
    around the destination in the source; otherwise the link becomes text (§9.6)."""
    for a in body.find_all("a"):
        target = href_target(a.get("href"))
        if target is None or target in ids:
            continue
        chapter = _chapter_of(a) or "-"
        heading = next((h for h in _source_trail(sources, target) if h in ids), None)
        if heading:
            a.attrs["href"] = "#" + heading
            f.repairs.append((chapter, f"link #{target} pointed to #{heading}, the nearest "
                                       "heading still present"))
        else:
            text = " ".join(a.text_content().split())
            a.unwrap()
            f.warnings.append((chapter, f'link "{text}" to #{target} removed: its destination '
                                        "is not in the document; the text stays"))


def _local(src):
    parts = urlsplit(src or "")
    return bool(src) and not parts.scheme and not parts.netloc and not src.startswith("/")


def _paragraph(nodes, anchor=None):
    p = Node("p")
    if anchor:
        p.append(Node("a", {"id": anchor}))
    for n in nodes:
        p.append(n)
    return p


def _drop_image(img):
    """The figure becomes its alt plus the caption (§9.6); a lone image its alt."""
    alt = img.get("alt") or ""
    fig = img.parent if img.parent is not None and img.parent.tag == "figure" else None
    if fig is None:
        img.replace_with([Node.text_node(alt)] if alt else [])
        return
    caption = next((c for c in fig.children if c.tag == "figcaption"), None)
    blocks = []
    if alt:
        blocks.append(_paragraph([Node.text_node(alt)]))
    if caption is not None and caption.text_content().strip():
        blocks.append(_paragraph([c.clone() for c in caption.children]))
    if fig.get("id"):
        if not blocks:
            blocks.append(_paragraph([]))
        blocks[0].insert(0, Node("a", {"id": fig.get("id")}))
    fig.replace_with(blocks)


def _fix_images(body, base, f):
    for img in body.find_all("img"):
        src = img.get("src")
        if not _local(src) or (base / src).is_file():
            continue
        f.warnings.append((_chapter_of(img) or "-",
                           f"image file {src} missing: replaced by its alt text and caption"))
        _drop_image(img)


@lru_cache(maxsize=None)
def _patterns(lang):
    path = skill_dir() / "data" / "page-ref-patterns.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    pats = data.get("patterns", {}).get(lang)
    if not pats:
        return None
    return re.compile("|".join(f"(?:{p})" for p in pats), re.I)


def _prose(node, out):
    for c in node.children:
        if c.tag is None:
            out.append(c.text)
        elif c.tag in PROTECTED_TEXT or (c.tag == "span" and "math" in c.classes()):
            out.append(" ")
        else:
            _prose(c, out)


def page_references(sources, source_lang):
    """References to page numbers in the source chapters (§9.6); None without patterns."""
    rx = _patterns((source_lang or "").split("-")[0].lower())
    if rx is None:
        return None
    total = 0
    for sec in sources.values():
        parts = []
        _prose(sec, parts)
        total += len(rx.findall(" ".join(parts)))
    return total


def check_document(body, sources, base, source_lang):
    """body: the assembled <body>; sources: {chapter id: cut section}; base: the work
    folder, against which the image paths are resolved."""
    f = DocumentFindings()
    f.duplicates = _duplicates(body)
    if f.duplicates:
        return f
    # the id of a chapter section is only a container, never a destination (§6.5)
    ids = {n.get("id") for n in body.iter() if n.get("id") and n.tag != "section"}
    _fix_links(body, sources, ids, f)
    _fix_images(body, base, f)
    # a figure without its image keeps its id on an anchor: the links still reach it
    f.page_refs = page_references(sources, source_lang) or 0
    return f
