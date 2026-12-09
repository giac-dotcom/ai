"""A small HTML tree built on html.parser, standard library only (§6.4).

The tree closes tags by itself following the HTML rules that matter for the
profile (implicit `p`, `li`, `dt`/`dd`, table rows and cells, void elements),
and records the structural defects it cannot fix without guessing:
a closing tag without a matching opening tag, and tags still open at the end
of the file after the implicit closes.
"""

from html import escape
from html.parser import HTMLParser

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "source", "track", "wbr"}

# Elements whose end tag may be omitted: closing them implicitly is not a defect.
OPTIONAL_END = {"p", "li", "dt", "dd", "tr", "td", "th", "thead", "tbody", "tfoot",
                "caption", "colgroup", "option", "optgroup", "html", "head", "body"}

# Start tags that close an open <p>.
CLOSES_P = {"address", "article", "aside", "blockquote", "details", "div", "dl",
            "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3",
            "h4", "h5", "h6", "header", "hgroup", "hr", "main", "menu", "nav", "ol",
            "p", "pre", "section", "table", "ul", "li", "dd", "dt"}

BLOCK = {"html", "head", "body", "title", "meta", "section", "article", "aside",
         "nav", "header", "footer", "main", "address", "h1", "h2", "h3", "h4", "h5",
         "h6", "hgroup", "p", "ul", "ol", "li", "dl", "dt", "dd", "blockquote",
         "table", "caption", "colgroup", "col", "thead", "tbody", "tfoot", "tr", "th",
         "td", "figure", "figcaption", "pre", "div", "hr", "details", "summary",
         "fieldset", "form", "menu"}

# Containers whose whitespace-only text children carry no meaning.
BLOCK_ONLY = {"html", "head", "body", "section", "ul", "ol", "dl", "table",
              "thead", "tbody", "tfoot", "tr", "colgroup"}


# A page marker of a PDF work page (§5.1): <div class="dt-page" data-page="7"
# data-label="v" [data-no-text="yes"]>, a top-level block that is not a block of the split
# nor of the cut: the cut drops it (§5.9 point 4).
PAGE_MARKER = "dt-page"
PAGE_MARKER_ATTRS = ("class", "data-page", "data-label", "data-no-text")


def is_page_marker(node):
    return node.tag == "div" and PAGE_MARKER in node.classes()


def top_blocks(body):
    """The top-level blocks of a work page or of a chapter, page markers left out: every
    index of the split and of the cut counts these."""
    return [c for c in body.children if c.tag is not None and not is_page_marker(c)]


class Node:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag, attrs=None, children=None):
        self.tag = tag            # None for a text node
        self.attrs = dict(attrs or {})
        self.children = children if children is not None else []
        self.parent = None
        for c in self.children:
            c.parent = self

    # text nodes keep their text in attrs["text"] to stay slot-only
    @classmethod
    def text_node(cls, text):
        n = cls(None)
        n.attrs["text"] = text
        return n

    @property
    def is_text(self):
        return self.tag is None

    @property
    def text(self):
        return self.attrs.get("text", "")

    @text.setter
    def text(self, value):
        self.attrs["text"] = value

    def get(self, name, default=None):
        return self.attrs.get(name, default)

    def classes(self):
        return (self.attrs.get("class") or "").split()

    def append(self, node):
        node.parent = self
        self.children.append(node)

    def insert(self, index, node):
        node.parent = self
        self.children.insert(index, node)

    def index(self):
        for i, c in enumerate(self.parent.children):
            if c is self:
                return i
        raise ValueError("node not in parent")

    def replace_with(self, nodes):
        """Replace this node in its parent with a list of nodes."""
        parent = self.parent
        i = self.index()
        for n in nodes:
            n.parent = parent
        parent.children[i:i + 1] = list(nodes)
        self.parent = None

    def remove(self):
        self.replace_with([])

    def unwrap(self):
        self.replace_with(list(self.children))

    def iter(self):
        """Pre-order walk over element nodes, self included."""
        stack = [self]
        while stack:
            node = stack.pop()
            if node.tag is not None:
                yield node
                stack.extend(reversed(node.children))

    def find_all(self, tag):
        tags = {tag} if isinstance(tag, str) else set(tag)
        return [n for n in self.iter() if n.tag in tags]

    def find(self, tag):
        for n in self.iter():
            if n.tag == tag:
                return n
        return None

    def text_content(self):
        parts = []
        stack = [self]
        while stack:
            node = stack.pop()
            if node.tag is None:
                parts.append(node.text)
            else:
                stack.extend(reversed(node.children))
        return "".join(parts)

    def clone(self):
        if self.tag is None:
            return Node.text_node(self.text)
        return Node(self.tag, dict(self.attrs), [c.clone() for c in self.children])


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#document")
        self.stack = [self.root]
        self.defects = []
        self.doctype = None

    # -- helpers
    def _current(self):
        return self.stack[-1]

    def _open_tags(self):
        return [n.tag for n in self.stack[1:]]

    def _close_until(self, tag, implicit_ok=True):
        """Close elements up to and including the innermost `tag`."""
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                for node in self.stack[i + 1:]:
                    if node.tag not in OPTIONAL_END and not implicit_ok:
                        self.defects.append(f"<{node.tag}> not closed before </{tag}>")
                del self.stack[i:]
                return True
        return False

    def _in_scope(self, tag, stop=()):
        for node in reversed(self.stack[1:]):
            if node.tag == tag:
                return True
            if node.tag in stop:
                return False
        return False

    def _implicit_close_for(self, tag):
        if tag in CLOSES_P and self._in_scope("p", stop={"button", "table", "td", "th",
                                                           "caption"}):
            self._close_until("p")
        if tag == "li" and self._in_scope("li", stop={"ul", "ol"}):
            self._close_until("li")
        if tag in ("dt", "dd"):
            for t in ("dt", "dd"):
                if self._in_scope(t, stop={"dl"}):
                    self._close_until(t)
        if tag == "tr":
            for t in ("td", "th", "tr"):
                if self._in_scope(t, stop={"table"}):
                    self._close_until(t)
        if tag in ("td", "th"):
            for t in ("td", "th"):
                if self._in_scope(t, stop={"tr", "table"}):
                    self._close_until(t)
        if tag in ("thead", "tbody", "tfoot"):
            for t in ("td", "th", "tr", "thead", "tbody", "tfoot", "caption", "colgroup"):
                if self._in_scope(t, stop={"table"}):
                    self._close_until(t)
        if tag in ("body",) and self._in_scope("head"):
            self._close_until("head")

    # -- parser callbacks
    def handle_decl(self, decl):
        self.doctype = decl

    def handle_starttag(self, tag, attrs):
        self._implicit_close_for(tag)
        node = Node(tag, {k: (v if v is not None else "") for k, v in attrs})
        self._current().append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self._implicit_close_for(tag)
        node = Node(tag, {k: (v if v is not None else "") for k, v in attrs})
        self._current().append(node)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if tag == "p" and not self._in_scope("p"):
            # </p> without <p> opens and closes an empty paragraph in HTML: a defect here.
            self.defects.append("closing tag </p> without opening tag")
            return
        if not any(n.tag == tag for n in self.stack[1:]):
            self.defects.append(f"closing tag </{tag}> without opening tag")
            return
        # elements left open above the matching one
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                for node in self.stack[i + 1:]:
                    if node.tag not in OPTIONAL_END:
                        self.defects.append(f"<{node.tag}> not closed before </{tag}>")
                del self.stack[i:]
                break

    def handle_data(self, data):
        if not data:
            return
        cur = self._current()
        if cur.children and cur.children[-1].tag is None:
            cur.children[-1].text += data
        else:
            cur.append(Node.text_node(data))

    def handle_comment(self, data):
        pass

    def close(self):
        super().close()
        for node in self.stack[1:]:
            if node.tag not in OPTIONAL_END:
                self.defects.append(f"<{node.tag}> still open at the end of the file")
        self.stack = [self.root]


def parse(html_text):
    """Parse an HTML document or fragment. Returns (root, defects)."""
    b = _Builder()
    b.feed(html_text)
    b.close()
    return b.root, b.defects


def body_of(root):
    body = root.find("body")
    return body if body is not None else root


# -- serialization

def _attrs(node):
    out = []
    for k, v in node.attrs.items():
        out.append(f' {k}="{escape(v, quote=True)}"')
    return "".join(out)


def serialize_inline(node):
    if node.tag is None:
        return escape(node.text, quote=False)
    if node.tag in VOID:
        return f"<{node.tag}{_attrs(node)}>"
    inner = "".join(serialize_inline(c) for c in node.children)
    return f"<{node.tag}{_attrs(node)}>{inner}</{node.tag}>"


def _has_block_child(node):
    return any(c.tag in BLOCK for c in node.children)


def serialize(node):
    """Serialize with one block per line; inline content stays on one line.

    Whitespace is only added or dropped next to block elements, where it carries
    no meaning, so parsing the result and normalizing it gives the same tree back."""
    if node.tag is None or node.tag not in BLOCK or node.tag == "pre":
        return serialize_inline(node)
    if not _has_block_child(node):
        return serialize_inline(node)
    parts = [f"<{node.tag}{_attrs(node)}>"]
    run = []

    def flush():
        text = "".join(run).strip()
        run.clear()
        if text:
            parts.append(text)

    for c in node.children:
        if c.tag in BLOCK:
            flush()
            parts.append(serialize(c))
        else:
            run.append(serialize_inline(c))
    flush()
    parts.append(f"</{node.tag}>")
    return "\n".join(parts)


def page(body_nodes, title, lang=None, direction=None):
    """A complete HTML page of the profile (§6.1)."""
    attrs = ""
    if lang:
        attrs += f' lang="{escape(lang, quote=True)}"'
    if direction:
        attrs += f' dir="{escape(direction, quote=True)}"'
    head = (f'<head>\n<meta charset="utf-8">\n<title>{escape(title or "", quote=False)}'
            f'</title>\n</head>')
    body = "\n".join(serialize(n) for n in body_nodes
                     if not (n.tag is None and not n.text.strip()))
    return f"<!DOCTYPE html>\n<html{attrs}>\n{head}\n<body>\n{body}\n</body>\n</html>\n"
