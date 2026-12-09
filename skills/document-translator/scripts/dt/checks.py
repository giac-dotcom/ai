"""Per-chapter checks: the processed chapter against the cut chapter (§9.1–§9.3).

`compare` works on the normalized trees, repairs the output in place where the
position is certain (§9.3) and returns repairs, defects and warnings. It never reads
or writes files: `execute.run_checks` does.
"""

import statistics

from .constants import (ADMONITION_CLASSES, OMISSION_HIGH, OMISSION_LOW, OMISSION_MIN_WORDS,
                        DEFAULT_SUMMARY_LEVEL, SUMMARY_LEVEL_MIN_CHARS, SUMMARY_LEVELS,
                        UNTRANSLATED_MIN_WORDS)
from .modes import level_tolerance, same_language
from .htmltree import serialize_inline
from .normalize import HEADINGS
from .words import count_words

# §9.2: the skeleton of blocks of a full translation
SKELETON = {"p", "blockquote", "dl", "dt", "dd", "figure", "hr"}

# Blocks whose own text is compared one to one in a full translation (untranslated
# blocks, probable omissions): the skeleton blocks with text plus list items, table
# cells, captions and headings; a footnote is a unit of its own.
TEXT_UNITS = HEADINGS | {"p", "li", "dt", "dd", "th", "td", "caption", "figcaption",
                         "blockquote", "div"}

# Inline content whose text is not prose: left out of the compared text (§9.2).
PROTECTED_TEXT = {"code", "pre"}


class Findings:
    """Repairs, defects and warnings of one chapter; `short` feeds the short reason."""

    def __init__(self):
        self.repairs, self.defects, self.warnings = [], [], []
        self._short = []

    def repair(self, msg):
        self.repairs.append(msg)

    def defect(self, msg, short=None):
        self.defects.append(msg)
        self._short.append(short or msg)

    def warn(self, msg):
        self.warnings.append(msg)

    def reason(self, limit=3):
        """Short reason of the defects, for confirmation 3 (§3.10, §9.7)."""
        counts, order = {}, []
        for s in self._short:
            if s not in counts:
                order.append(s)
            counts[s] = counts.get(s, 0) + 1
        parts = []
        for s in order:
            n = counts[s]
            if s in (UNTRANSLATED, PARAGRAPH_UNTRANSLATED):
                what = "block" if s == UNTRANSLATED else "paragraph"
                parts.append(f"{n} {what}{'s' if n > 1 else ''} not translated")
            else:
                parts.append(s if n == 1 else f"{s} (×{n})")
        if len(parts) > limit:
            parts = parts[:limit] + [f"{len(parts) - limit} more"]
        return "; ".join(parts)


UNTRANSLATED = "block not translated"
PARAGRAPH_UNTRANSLATED = "paragraph not translated"


# -- selection helpers

def _ancestors(node, stop):
    p = node.parent
    while p is not None and p is not stop:
        yield p
        p = p.parent


def _inside(node, stop, pred):
    return any(pred(a) for a in _ancestors(node, stop))


def _is_math(node, kind):
    return node.tag == "span" and "math" in node.classes() and kind in node.classes()


def _is_footnote(node):
    return node.tag == "span" and "footnote" in node.classes()


def _is_admonition(node):
    return node.tag == "div" and any(c in ADMONITION_CLASSES for c in node.classes())


def _inner(node):
    return "".join(serialize_inline(c) for c in node.children)


def _set_inner(node, source):
    node.children = []
    for c in source.children:
        node.append(c.clone())


def _pres(sec):
    return sec.find_all("pre")


def _display(sec):
    return [n for n in sec.find_all("span") if _is_math(n, "display")]


def _inline_math(sec):
    return [n for n in sec.find_all("span") if _is_math(n, "inline")]


def _inline_code(sec):
    return [n for n in sec.find_all("code") if not _inside(n, sec, lambda a: a.tag == "pre")]


def _links(sec):
    return [n for n in sec.find_all("a") if "href" in n.attrs]


def _id_nodes(sec):
    return [n for n in sec.iter() if n is not sec and n.get("id")]


def _headings(sec):
    return sec.find_all(HEADINGS)


def _label(node):
    if node.tag == "div":
        return "div." + node.classes()[0]
    return node.tag


def _skeleton(sec):
    return [n for n in sec.iter() if n.tag in SKELETON or _is_admonition(n)]


def _first_diff(a, b):
    for i, (x, y) in enumerate(zip(a, b), 1):
        if x != y:
            return i
    return min(len(a), len(b)) + 1


def _where(sec, node):
    """The id of the last heading before node, to find the spot (§9.1, compact)."""
    last = None
    for n in sec.iter():
        if n is node:
            break
        if n.tag in HEADINGS and n.get("id"):
            last = n.get("id")
    return f" after #{last}" if last else " before the first heading"


# -- checks of both modes (§9.2)

def _restore_by_position(f, what, label, src, out, same, fix):
    """Repair by position when the counts coincide (§9.3), otherwise a defect."""
    if len(src) != len(out):
        diff = _first_diff([same.key(n) for n in src], [same.key(n) for n in out])
        f.defect(f"{what}: {len(src)} in the source, {len(out)} in the output "
                 f"(first difference at no. {diff})", f"{what}: {len(src)} in the source, "
                 f"{len(out)} in the output")
        return
    for i, (s, o) in enumerate(zip(src, out), 1):
        if same.key(s) != same.key(o):
            fix(s, o)
            f.repair(f"restored {label} no. {i}")


class _Key:
    def __init__(self, fn):
        self.key = fn


INNER = _Key(_inner)
TEXT = _Key(lambda n: n.text_content())
SRC = _Key(lambda n: n.get("src"))
HREF = _Key(lambda n: n.get("href"))


def _check_headings(f, src, out):
    hs, ho = _headings(src), _headings(out)
    if len(hs) != len(ho):
        f.defect(f"headings: {len(hs)} in the source, {len(ho)} in the output",
                 "headings missing or added")
        return
    for i, (s, o) in enumerate(zip(hs, ho), 1):
        if s.tag != o.tag:
            f.defect(f"heading no. {i} (#{s.get('id')}): {o.tag} instead of {s.tag}",
                     "heading levels changed")
        if s.get("id") != o.get("id"):
            o.attrs["id"] = s.get("id")
            f.repair(f"restored the id of heading no. {i}")


def _table_name(table, i):
    return f"table {table.get('id')}" if table.get("id") else f"table no. {i}"


def _rows(table):
    return [n for n in table.find_all("tr")]


def _cells(row):
    return [(c.get("colspan", "1"), c.get("rowspan", "1"))
            for c in row.children if c.tag in ("td", "th")]


def _check_tables(f, src, out):
    ts, to = src.find_all("table"), out.find_all("table")
    if len(ts) != len(to):
        f.defect(f"tables: {len(ts)} in the source, {len(to)} in the output",
                 "tables missing or added")
        return
    for i, (s, o) in enumerate(zip(ts, to), 1):
        name = _table_name(s, i)
        rs, ro = _rows(s), _rows(o)
        if len(rs) != len(ro):
            msg = f"{name}: {len(ro)} rows instead of {len(rs)}"
            f.defect(msg, msg)
            continue
        cs = sum(len(_cells(r)) for r in rs)
        co = sum(len(_cells(r)) for r in ro)
        if cs != co:
            n = abs(cs - co)
            msg = (f"{name}: {n} cell{'s' if n > 1 else ''} "
                   f"{'missing' if co < cs else 'added'}")
            f.defect(msg, msg)
            continue
        for r, (a, b) in enumerate(zip(rs, ro), 1):
            if _cells(a) != _cells(b):
                msg = f"{name}: cells or colspan/rowspan different in row {r}"
                f.defect(msg, msg)
                break


def _check_lists(f, src, out):
    ls, lo = src.find_all(("ul", "ol")), out.find_all(("ul", "ol"))
    if len(ls) != len(lo):
        f.defect(f"lists: {len(ls)} in the source, {len(lo)} in the output",
                 "lists missing or added")
        return
    for i, (s, o) in enumerate(zip(ls, lo), 1):
        ns = sum(1 for c in s.children if c.tag == "li")
        no = sum(1 for c in o.children if c.tag == "li")
        if ns != no:
            msg = f"list no. {i}{_where(src, s)}: {no} items instead of {ns}"
            f.defect(msg, f"list no. {i}: {no} items instead of {ns}")


def _check_footnotes(f, src, out):
    ns = sum(1 for n in src.find_all("span") if _is_footnote(n))
    no = sum(1 for n in out.find_all("span") if _is_footnote(n))
    if ns != no:
        msg = f"footnotes: {ns} in the source, {no} in the output"
        f.defect(msg, msg)


# -- checks of a full translation (§9.2)

def _check_skeleton(f, src, out):
    nodes = _skeleton(src)
    ks = [_label(n) for n in nodes]
    ko = [_label(n) for n in _skeleton(out)]
    if ks == ko:
        return True
    parts = [f"{k}: {ks.count(k)} in the source, {ko.count(k)} in the output"
             for k in sorted(set(ks) | set(ko)) if ks.count(k) != ko.count(k)]
    i = _first_diff(ks, ko)
    if i <= min(len(ks), len(ko)):
        parts.append(f"block no. {i}{_where(src, nodes[i - 1])} is {ko[i - 1]} "
                     f"instead of {ks[i - 1]}")
    f.defect("block skeleton: " + "; ".join(parts), "blocks merged, split, missing or added")
    return False


def _check_ids(f, src, out):
    ns, no = _id_nodes(src), _id_nodes(out)
    if len(ns) != len(no):
        a = [n.get("id") for n in ns]
        b = [n.get("id") for n in no]
        missing = [x for x in a if x not in b]
        added = [x for x in b if x not in a]
        detail = "; ".join(p for p in (
            ("missing: " + ", ".join(missing)) if missing else "",
            ("added: " + ", ".join(added)) if added else "") if p)
        f.defect(f"ids: {len(ns)} in the source, {len(no)} in the output"
                 + (f" ({detail})" if detail else ""), "ids missing or added")
        return
    for i, (s, o) in enumerate(zip(ns, no), 1):
        if s.get("id") == o.get("id"):
            continue
        if s.tag != o.tag:
            f.defect(f"id no. {i}: #{s.get('id')} is on {s.tag} in the source, "
                     f"#{o.get('id')} on {o.tag} in the output", "ids moved")
            continue
        o.attrs["id"] = s.get("id")
        f.repair(f"restored id no. {i}")


def _own_text(node, unit_ids):
    """Text of node without nested units, code, formulas and passages with lang."""
    parts = []
    stack = list(reversed(node.children))
    while stack:
        n = stack.pop()
        if n.tag is None:
            parts.append(n.text)
            continue
        if (id(n) in unit_ids or n.tag in PROTECTED_TEXT or _is_math(n, "inline")
                or _is_math(n, "display") or n.get("lang")):
            continue
        stack.extend(reversed(n.children))
    return " ".join("".join(parts).split())


def _units(sec):
    return [n for n in sec.iter()
            if n is not sec and (n.tag in TEXT_UNITS or _is_footnote(n))]


def _has_lang(node, sec):
    return bool(node.get("lang")) or _inside(node, sec, lambda a: bool(a.get("lang")))


def _unit_label(node):
    return "footnote" if _is_footnote(node) else _label(node)


def _snippet(text, words=6):
    w = text.split()
    return " ".join(w[:words]) + ("…" if len(w) > words else "")


def _check_text(f, src, out, same_language):
    """Untranslated blocks (defect) and probable omissions (warning), block by block."""
    us, uo = _units(src), _units(out)
    if [_unit_label(n) for n in us] != [_unit_label(n) for n in uo]:
        return  # not aligned: the structural defects already say why
    ids_s, ids_o = {id(n) for n in us}, {id(n) for n in uo}
    ratios = []
    for s, o in zip(us, uo):
        a, b = _own_text(s, ids_s), _own_text(o, ids_o)
        words = count_words(a)
        if (not same_language and words >= UNTRANSLATED_MIN_WORDS and a == b
                and not _has_lang(s, src) and not _has_lang(o, out)):
            f.defect(f'not translated: {_unit_label(s)}{_where(src, s)}, "{_snippet(a)}"',
                     UNTRANSLATED)
        if words >= OMISSION_MIN_WORDS:
            ratios.append((s, a, len(b) / len(a)))
    if len(ratios) < 2:
        return
    median = statistics.median(r for _, _, r in ratios)
    if median <= 0:
        return
    for s, a, r in ratios:
        rel = r / median
        if rel < OMISSION_LOW or rel > OMISSION_HIGH:
            kind = "possible omission" if rel < OMISSION_LOW else "possible addition"
            f.warn(f'{_unit_label(s)}{_where(src, s)} ("{_snippet(a)}"): length '
                   f"{rel:.2f}× the median of the chapter, {kind}")


# -- checks of a summary (§9.2)

def _check_no_admonitions(f, out):
    for n in out.iter():
        if _is_admonition(n):
            f.defect(f"admonition {_label(n)}{_where(out, n)}: in a summary its text goes "
                     "into the prose, without the div", "admonitions kept as div")


def _check_inline_known(f, src, out):
    """Inline code, inline formulas and external links of the summary may disappear with
    the prose, but each one left must be in the source as it is (§8.3, §9.2)."""
    kinds = (
        ("inline code", _inline_code, lambda n: n.text_content()),
        ("inline formula", _inline_math, lambda n: n.text_content()),
        ("external link", lambda sec: [a for a in _links(sec)
                                       if not a.get("href").startswith("#")],
         lambda n: n.get("href")),
    )
    for what, select, key in kinds:
        known = {key(n) for n in select(src)}
        for n in select(out):
            if key(n) not in known:
                f.defect(f'{what} "{_snippet(key(n), 8)}"{_where(out, n)} is not in the source: '
                         "new or altered", f"{what} new or altered")


def _check_internal_links(f, src, out):
    """Every internal link of the source chapter is still there, in any order (§9.2)."""
    kept = {a.get("href") for a in _links(out)}
    seen = set()
    for a in _links(src):
        href = a.get("href")
        if href.startswith("#") and href not in kept and href not in seen:
            seen.add(href)
            text = " ".join(a.text_content().split())
            f.defect(f'internal link {href} ("{_snippet(text)}"){_where(src, a)} is missing: '
                     "every internal link of the source stays", "internal links missing")


def _paragraph_text(p, sec):
    units = {id(n) for n in p.iter() if n is not p and _is_footnote(n)}
    return None if _has_lang(p, sec) else _own_text(p, units)


def _check_paragraphs(f, src, out):
    """A paragraph of the summary identical to a paragraph of the source, with at least 8
    words, when the languages are different: not translated (§9.2)."""
    known = set()
    for p in src.find_all("p"):
        text = _paragraph_text(p, src)
        if text and count_words(text) >= UNTRANSLATED_MIN_WORDS:
            known.add(text)
    for p in out.find_all("p"):
        text = _paragraph_text(p, out)
        if text and text in known:
            f.defect(f'not translated: p{_where(out, p)}, "{_snippet(text)}"',
                     PARAGRAPH_UNTRANSLATED)


# Left out of the prose of the level check: tables, code, images and notes (§9.2), plus
# formulas and passages with lang (the verbatim quotations of a summary)
NOT_PROSE = {"table", "pre", "code", "figure", "img"}


def _prose_by_heading(sec):
    """(id of the heading or None, characters of prose) for the text before the first
    heading and after each heading, with the spaces reduced to one."""
    segments = [[None, []]]

    def walk(node):
        for c in node.children:
            if c.tag is None:
                segments[-1][1].append(c.text)
            elif c.tag in HEADINGS:
                segments.append([c.get("id"), []])
            elif (c.tag in NOT_PROSE or _is_footnote(c) or _is_math(c, "inline")
                  or _is_math(c, "display") or c.get("lang")):
                segments[-1][1].append(" ")
            else:
                segments[-1][1].append(" ")
                walk(c)
                segments[-1][1].append(" ")
    walk(sec)
    return [(hid, len(" ".join("".join(parts).split()))) for hid, parts in segments]


def _check_level(f, src, out, level, factor, source_lang, lang):
    """Warning when the prose of a subsection, divided by the factor of the languages, is
    outside the level ± the tolerance (§9.2). Never a defect."""
    ps, po = _prose_by_heading(src), _prose_by_heading(out)
    if len(ps) != len(po):
        return  # headings missing or added: a defect already
    share = SUMMARY_LEVELS[level or DEFAULT_SUMMARY_LEVEL]
    tol = level_tolerance(source_lang, lang)
    lo, hi = share - tol, share + tol
    for (hid, a), (_hid, b) in zip(ps, po):
        if a < SUMMARY_LEVEL_MIN_CHARS:
            continue
        measured = b / a / factor
        if lo - 1e-9 <= measured <= hi + 1e-9:
            continue
        where = f"after #{hid}" if hid else "before the first heading"
        corrected = "" if factor == 1 else ", corrected by the length factor of the languages"
        f.warn(f"summary level: the prose {where} is {measured:.0%} of the source"
               f"{corrected}; the {level} level expects {lo:.0%}–{hi:.0%}")


# -- entry point

def base_lang(tag):
    return (tag or "").split("-")[0].lower()


def compare(src_sec, out_sec, *, mode, source_lang, lang, level=None, factor=1.0):
    """Compare the processed section with the cut one; repairs go into out_sec.
    level and factor (f(result)/f(source), §15.2) serve the summary level check."""
    f = Findings()
    _check_headings(f, src_sec, out_sec)
    _restore_by_position(f, "pre", "pre", _pres(src_sec), _pres(out_sec), INNER,
                         lambda s, o: _set_inner(o, s))
    _restore_by_position(f, "display formulas", "display formula", _display(src_sec),
                         _display(out_sec), TEXT, lambda s, o: _set_inner(o, s))
    _restore_by_position(f, "images", "img src", src_sec.find_all("img"),
                         out_sec.find_all("img"), SRC,
                         lambda s, o: o.attrs.__setitem__("src", s.get("src")))
    _check_tables(f, src_sec, out_sec)
    _check_lists(f, src_sec, out_sec)
    _check_footnotes(f, src_sec, out_sec)
    if mode == "full":
        aligned = _check_skeleton(f, src_sec, out_sec)
        _restore_by_position(f, "inline code", "inline code", _inline_code(src_sec),
                             _inline_code(out_sec), INNER, lambda s, o: _set_inner(o, s))
        _restore_by_position(f, "inline formulas", "inline formula", _inline_math(src_sec),
                             _inline_math(out_sec), TEXT, lambda s, o: _set_inner(o, s))
        _restore_by_position(f, "links", "href", _links(src_sec), _links(out_sec), HREF,
                             lambda s, o: o.attrs.__setitem__("href", s.get("href")))
        _check_ids(f, src_sec, out_sec)
        if aligned:
            _check_text(f, src_sec, out_sec, base_lang(source_lang) == base_lang(lang))
    elif mode == "summary":
        _check_no_admonitions(f, out_sec)
        _check_inline_known(f, src_sec, out_sec)
        _check_internal_links(f, src_sec, out_sec)
        if not same_language(source_lang, lang):
            _check_paragraphs(f, src_sec, out_sec)
        _check_level(f, src_sec, out_sec, level, factor, source_lang, lang)
    return f
