"""The single normalization module (§6.4), used at extraction, at the cut and inside check.

It applies the closed tag profile of §6.2, strips the math delimiters, moves ids to
the places of §6.5 and drops the ids no link points to (headings excepted).
"""

import re
from urllib.parse import unquote

from .constants import ADMONITION_CLASSES
from .htmltree import BLOCK, BLOCK_ONLY, PAGE_MARKER_ATTRS, Node, is_page_marker

HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}

# Tags of the profile (§6.2); every other tag is unwrapped, keeping its content.
ALLOWED = HEADINGS | {
    "section", "p", "ul", "ol", "li", "dl", "dt", "dd", "blockquote", "table",
    "caption", "thead", "tbody", "tr", "th", "td", "figure", "img", "figcaption",
    "pre", "code", "div", "hr", "em", "strong", "a", "sub", "sup", "br", "span"}

# Tags dropped together with their content.
DROP = {"script", "style", "template", "noscript", "head", "title", "meta", "link",
        "input", "button", "select", "textarea", "iframe", "object", "embed", "svg",
        "canvas", "audio", "video", "col", "colgroup"}

# Allowed attributes per tag (`id` is handled apart, `class` too).
ATTRS = {
    "a": {"href"},
    "img": {"src", "alt"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan"},
}
LANG_ATTRS = {"lang", "dir"}

# Places that may carry an empty anchor at their start (§6.5).
ANCHOR_HOSTS = {"p", "li", "dd", "blockquote"}
# Elements that keep an id of their own (§6.5); section only as the chapter container.
ID_HOLDERS = HEADINGS | {"figure", "table"}

# Index markers (§6.4): DOCX XE fields (pandoc's span.indexref), HTML and EPUB
# data-type="indexterm" and epub:type="index-term".
INDEX_CLASSES = {"indexref", "index-term"}

MATH_INLINE = re.compile(r"^\s*\\\((.*)\\\)\s*$", re.S)
MATH_DISPLAY = re.compile(r"^\s*\\\[(.*)\\\]\s*$", re.S)


def href_target(href):
    """The id a `#…` href points to, or None for any other href."""
    if not href or not href.startswith("#"):
        return None
    return unquote(href[1:])


def link_targets(root):
    return {t for a in root.find_all("a") if (t := href_target(a.get("href"))) is not None}


def _is_empty_anchor(n):
    return (n.tag == "a" and "href" not in n.attrs
            and all(c.tag is None and not c.text.strip() for c in n.children))


def _anchor_in_place(n):
    parent = n.parent
    if parent is None or parent.tag not in ANCHOR_HOSTS or not _is_empty_anchor(n):
        return False
    for sib in parent.children:
        if sib is n:
            return True
        if sib.tag is None and not sib.text.strip():
            continue
        if _is_empty_anchor(sib) and sib.get("id"):
            continue
        return False
    return False


def _id_in_place(n, section_id):
    if n.tag in ID_HOLDERS:
        return True
    if n.tag == "section":
        return section_id is not None and n.get("id") == section_id and \
            n.parent is not None and n.parent.tag == "body"
    if n.tag == "a":
        return _anchor_in_place(n)
    return False


def _anchor(idv):
    return Node("a", {"id": idv})


def _put_anchor(host, idv):
    """Insert an empty anchor at the start of host, after the anchors already there."""
    i = 0
    while i < len(host.children):
        c = host.children[i]
        if (c.tag is None and not c.text.strip()) or (_is_empty_anchor(c) and c.get("id")):
            i += 1
            continue
        break
    host.insert(i, _anchor(idv))


def _first_holder_below(node):
    for d in node.iter():
        if d is node:
            continue
        if d.tag in ANCHOR_HOSTS or d.tag in ID_HOLDERS:
            return d
    return None


def _holder_above(node):
    p = node.parent
    while p is not None and p.tag not in ("body", "#document"):
        if p.tag in ANCHOR_HOSTS or p.tag in ID_HOLDERS:
            return p
        if p.tag == "section" and p.parent is not None and p.parent.tag == "body":
            return None
        p = p.parent
    return None


def _relocate(node, idv, aliases):
    """Move an id that is not allowed where it is (§6.5)."""
    if node.tag in ANCHOR_HOSTS:
        holder = node
    elif node.tag in BLOCK:
        holder = _first_holder_below(node) or _holder_above(node)
    else:
        holder = _holder_above(node)
    if holder is None:
        # nowhere to attach it: an anchor paragraph just before the element
        p = Node("p", {}, [_anchor(idv)])
        parent = node.parent
        parent.insert(node.index(), p)
        return
    if holder.tag in ANCHOR_HOSTS:
        _put_anchor(holder, idv)
    elif not holder.get("id"):
        holder.attrs["id"] = idv
    else:
        aliases[idv] = holder.get("id")


def _move_ids(root, section_id, aliases):
    nodes = [n for n in root.iter() if n.get("id") or (n.tag == "a" and n.get("name"))]
    for n in nodes:
        if n.tag == "a" and n.get("name") and not n.get("id"):
            n.attrs["id"] = n.attrs.pop("name")
        n.attrs.pop("name", None) if n.tag == "a" else None
        idv = n.get("id")
        if _id_in_place(n, section_id):
            continue
        del n.attrs["id"]
        _relocate(n, idv, aliases)


def _keep_div(n):
    classes = [c for c in n.classes() if c in ADMONITION_CLASSES]
    if classes:
        n.attrs["class"] = classes[0]
        return True
    if n.get("lang"):
        n.attrs.pop("class", None)
        return True
    return False


def _keep_span(n):
    classes = n.classes()
    if "footnote" in classes:
        n.attrs["class"] = "footnote"
        return True
    if "math" in classes and ("inline" in classes or "display" in classes):
        n.attrs["class"] = "math " + ("display" if "display" in classes else "inline")
        return True
    if n.get("lang"):
        n.attrs.pop("class", None)
        return True
    return False


def _decide(n, parent, section_id, pages=False):
    tag = n.tag
    if pages and is_page_marker(n) and parent is not None and parent.tag == "body":
        return "marker"
    if tag in DROP:
        return "drop"
    if tag == "tfoot":
        n.tag = tag = "tbody"
    if tag not in ALLOWED:
        return "unwrap"
    if tag == "section":
        ok = (section_id is not None and n.get("id") == section_id
              and parent is not None and parent.tag == "body")
        return "keep" if ok else "unwrap"
    if tag == "div":
        return "keep" if _keep_div(n) else "unwrap"
    if tag == "span":
        return "keep" if _keep_span(n) else "unwrap"
    if tag == "a":
        if "href" in n.attrs:
            return "keep"
        if n.get("id") and _is_empty_anchor(n):
            return "keep"
        return "unwrap"
    return "keep"


def _filter_attrs(n):
    allowed = set(ATTRS.get(n.tag, ())) | LANG_ATTRS | {"id"}
    if n.tag in ("div", "span"):
        allowed.add("class")
    for k in list(n.attrs):
        if k not in allowed:
            del n.attrs[k]


def _clean(node, section_id, pages=False):
    new = []
    for c in node.children:
        if c.tag is None:
            new.append(c)
            continue
        _clean(c, section_id, pages)
        action = _decide(c, node, section_id, pages)
        if action == "drop":
            continue
        if action == "marker":
            c.attrs = {k: v for k, v in c.attrs.items() if k in PAGE_MARKER_ATTRS}
            c.children = []
            new.append(c)
            continue
        if action == "unwrap":
            new.extend(c.children)
            continue
        _filter_attrs(c)
        new.append(c)
    node.children = new
    for c in new:
        c.parent = node


def _strip_admonition_titles(root):
    """Pandoc writes the label of an admonition as a first `div.title`: the label is
    regenerated from strings.json at generation, so it goes."""
    for div in root.find_all("div"):
        if not any(c in ADMONITION_CLASSES for c in div.classes()):
            continue
        for c in div.children:
            if c.tag is None and not c.text.strip():
                continue
            if c.tag == "div" and "title" in c.classes():
                c.remove()
            break


def _is_index_marker(n):
    if n.tag not in ("span", "a") or "href" in n.attrs:
        return False
    return (bool(INDEX_CLASSES & set(n.classes())) or n.get("data-type") == "indexterm"
            or "index-term" in (n.get("epub:type") or "").split())


def _strip_index_markers(root):
    """An index marker goes, its text stays. An id on it stays as an ordinary id, moved
    and kept only if a link points to it (§6.5)."""
    for n in root.iter():
        if _is_index_marker(n):
            idv = n.get("id")
            n.tag = "span"
            n.attrs = {"id": idv} if idv else {}


def _strip_math(root):
    for span in root.find_all("span"):
        classes = span.classes()
        if "math" not in classes:
            continue
        tex = span.text_content()
        m = (MATH_DISPLAY if "display" in classes else MATH_INLINE).match(tex)
        if m:
            tex = m.group(1)
        span.children = []
        span.append(Node.text_node(tex.strip()))


def final_id(aliases, idv):
    """The id an id was merged into, following the chain of aliases."""
    seen = set()
    while idv in aliases and idv not in seen:
        seen.add(idv)
        idv = aliases[idv]
    return idv


def _rewrite_aliases(root, aliases):
    if not aliases:
        return
    for a in root.find_all("a"):
        t = href_target(a.get("href"))
        if t is not None and t in aliases:
            a.attrs["href"] = "#" + final_id(aliases, t)


def _drop_untargeted(root, targets):
    for n in list(root.iter()):
        idv = n.get("id")
        if not idv or n.tag in HEADINGS or n.tag == "section":
            continue
        if idv in targets:
            continue
        if n.tag == "a" and _is_empty_anchor(n):
            n.remove()
        else:
            del n.attrs["id"]


def _merge_text(node):
    new = []
    for c in node.children:
        if c.tag is None and new and new[-1].tag is None:
            new[-1].text += c.text
        elif c.tag is None and not c.text:
            continue
        else:
            new.append(c)
    node.children = new
    for c in node.children:
        if c.tag is not None and c.tag != "pre":
            _merge_text(c)


def _wrap_stray_inline(container):
    new, run = [], []

    def flush():
        if any(c.tag is not None or c.text.strip() for c in run):
            new.append(Node("p", {}, list(run)))
        run.clear()

    for c in container.children:
        if c.tag in BLOCK:
            flush()
            new.append(c)
        else:
            run.append(c)
    flush()
    container.children = new
    for c in new:
        c.parent = container


def _tidy_whitespace(node):
    if node.tag == "pre":
        return
    kids = node.children
    if node.tag in BLOCK_ONLY or node.tag == "#document":
        node.children = [c for c in kids if not (c.tag is None and not c.text.strip())]
    elif any(c.tag in BLOCK for c in kids):
        keep = []
        for i, c in enumerate(kids):
            if c.tag is None and not c.text.strip():
                prev = kids[i - 1] if i > 0 else None
                nxt = kids[i + 1] if i + 1 < len(kids) else None
                if prev is None or nxt is None or prev.tag in BLOCK or nxt.tag in BLOCK:
                    continue
            keep.append(c)
        node.children = keep
    for c in node.children:
        if c.tag is not None:
            _tidy_whitespace(c)


def normalize(body, *, targets="auto", section_id=None, wrap_inline=True, keep=(),
              pages=False):
    """Normalize the children of `body` in place.

    targets: "auto" → keep only the ids some link of this tree points to (headings and
    the section excepted); a set → the same with that set of targets; None → keep
    every id on an allowed place.
    section_id: the id of the chapter section (`cNN`), kept as the only section.
    keep: ids kept as if a link pointed to them (the entries of an EPUB nav, §5.7).
    pages: keep the page markers of a PDF work page (§5.1), at extraction only.
    Returns the aliases {old id: id it was merged into}, already applied to the hrefs."""
    aliases = {}
    _strip_index_markers(body)
    _strip_admonition_titles(body)
    _strip_math(body)
    _move_ids(body, section_id, aliases)
    _clean(body, section_id, pages)
    _rewrite_aliases(body, aliases)
    if targets == "auto":
        targets = link_targets(body)
    if targets is not None:
        targets = set(targets) | {final_id(aliases, k) for k in keep}
        _drop_untargeted(body, targets)
    _merge_text(body)
    if wrap_inline:
        _wrap_stray_inline(body)
        for sec in body.children:
            if sec.tag == "section":
                _wrap_stray_inline(sec)
    _tidy_whitespace(body)
    return aliases
