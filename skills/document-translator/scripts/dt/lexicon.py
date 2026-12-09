"""Lexicon of the document (§7): candidates found by the script, the draft chosen by the
LLM, its import, the corrections of confirmation 2 and the lexicon check (§9.4).

The script never decides what enters the lexicon: it finds candidates, counts them and
validates what the LLM chose. Text is read only outside the protected content (code,
formulas) and outside passages in another language.
"""

import json
import re
from collections import Counter
from pathlib import Path

from .checks import _is_math, _units, base_lang
from .constants import (LEXICON_CANDIDATES_MAX, LEXICON_CONTEXT_CHARS, LEXICON_EDGE_MIN_CHARS,
                        LEXICON_FREQUENT_WORDS, LEXICON_HIGHLIGHT_MAX_WORDS,
                        LEXICON_MAX_TERMS, LEXICON_MIN_OCCURRENCES, LEXICON_PREFIX_MIN,
                        LEXICON_PREFIX_SLACK, LEXICON_SEQUENCE_MAX, LEXICON_SEQUENCE_MIN,
                        LEXICON_TYPES, LEXICON_WORD_MIN_CHARS, SUBSTRING_LANGUAGES)
from .htmltree import BLOCK, parse
from .normalize import HEADINGS
from .output import Stop, UsageError
from .store import read_json, write_json, write_text_atomic

WORD_RE = re.compile(r"[^\W_](?:[\w'’-]*[^\W_])?")
LATIN_RE = re.compile(r"[A-Za-z][A-Za-z0-9'’-]*[A-Za-z0-9]|[A-Za-z]")
SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+|(?<=[。！？])")
MAX_KEY_WORDS = max(LEXICON_SEQUENCE_MAX, LEXICON_HIGHLIGHT_MAX_WORDS)
PROTECTED = {"code", "pre"}


def substring_language(code):
    return base_lang(code) in SUBSTRING_LANGUAGES


def is_acronym(token):
    return bool(re.fullmatch(r"[A-Z][A-Z0-9]*", token)) and sum(c.isupper() for c in token) >= 2


def has_letter(token):
    return any(c.isalpha() for c in token)


def words(text):
    return WORD_RE.findall(text)


def sentences(text):
    return [s.strip() for s in SENTENCE_RE.split(text) if s.strip()]


# -- reading the chapters

def _section(path, cid):
    tree, _ = parse(Path(path).read_text(encoding="utf-8"))
    return next((n for n in tree.iter() if n.tag == "section" and n.get("id") == cid), None)


def _inside(node, stop, pred):
    p = node.parent
    while p is not None and p is not stop:
        if pred(p):
            return True
        p = p.parent
    return False


def _foreign(node, sec):
    return bool(node.get("lang")) or _inside(node, sec, lambda a: bool(a.get("lang")))


CODE_MARK_RE = re.compile(r"`[^`]*`")


def unprotected(sentence):
    """A sentence without the inline code and formulas marked by _unit_text."""
    return CODE_MARK_RE.sub(" ", sentence)


def _unit_text(node, unit_ids):
    """The own text of a block, without nested blocks and passages with lang; inline code
    and formulas stay between backticks, so a context sentence reads whole but they are
    never counted."""
    parts = []

    def walk(n):
        for c in n.children:
            if c.tag is None:
                parts.append(c.text.replace("`", "'"))
            elif id(c) in unit_ids or c.get("lang") or c.tag == "pre":
                parts.append(" ")
            elif c.tag == "code" or _is_math(c, "inline") or _is_math(c, "display"):
                parts.append(" `" + " ".join(c.text_content().replace("`", "'").split()) + "` ")
            elif c.tag == "br":
                parts.append(" ")
            else:
                walk(c)
    walk(node)
    return " ".join("".join(parts).split())


def read_chapter(sec):
    """Prose sentences, heading texts, emphasized and inline code terms of a section."""
    units = _units(sec)
    ids = {id(n) for n in units}
    prose, headings = [], []
    for u in units:
        if _foreign(u, sec):
            continue
        text = _unit_text(u, ids)
        if not unprotected(text).strip():
            continue
        if u.tag in HEADINGS:
            headings.append(unprotected(text))
        prose.extend(sentences(text))
    emphasis, code = [], []
    for n in sec.iter():
        if n.tag in ("em", "strong") and not _inside(n, sec, lambda a: a.tag in PROTECTED):
            if not _foreign(n, sec):
                emphasis.append(" ".join(n.text_content().split()))
        elif n.tag == "code" and not _inside(n, sec, lambda a: a.tag == "pre"):
            code.append(" ".join(n.text_content().split()))
    return {"prose": prose, "headings": headings, "emphasis": emphasis, "code": code}


def prose_text(sec):
    """The whole text of a section outside the protected content, blocks apart."""
    parts = []

    def walk(node):
        for c in node.children:
            if c.tag is None:
                parts.append(c.text)
            elif c.tag in PROTECTED or _is_math(c, "inline") or _is_math(c, "display"):
                parts.append(" ")
            else:
                block = c.tag in BLOCK
                if block:
                    parts.append(" ")
                walk(c)
                if block:
                    parts.append(" ")
    walk(sec)
    return " ".join("".join(parts).split())


# -- candidates (§7.2)

def _chapter_ranges(cids):
    """c01, c02, c03, c05 → "c01-c03, c05"."""
    nums = sorted(int(c[1:]) for c in cids)
    if not nums:
        return ""
    width = len(cids[0]) - 1
    out, start, prev = [], nums[0], nums[0]
    for n in nums[1:] + [None]:
        if n is not None and n == prev + 1:
            prev = n
            continue
        out.append(f"c{start:0{width}d}" + (f"-c{prev:0{width}d}" if prev != start else ""))
        if n is not None:
            start = prev = n
    return ", ".join(out)


def _clip(sentence, term):
    """A context sentence of at most LEXICON_CONTEXT_CHARS characters around the term."""
    s = " ".join(sentence.split())
    if len(s) <= LEXICON_CONTEXT_CHARS:
        return s
    i = s.casefold().find(term.casefold())
    i = max(0, i)
    start = max(0, min(i - LEXICON_CONTEXT_CHARS // 3, len(s) - LEXICON_CONTEXT_CHARS))
    piece = s[start:start + LEXICON_CONTEXT_CHARS]
    return ("…" if start else "") + piece + ("…" if start + LEXICON_CONTEXT_CHARS < len(s) else "")


class _Counts:
    """Word sequences of 1..MAX_KEY_WORDS words, per chapter, case-sensitive and folded,
    with the first sentence where each one appears."""

    def __init__(self):
        self.cs, self.ci = Counter(), Counter()
        self.chapters_cs, self.chapters_ci = {}, {}
        self.first_cs, self.first_ci = {}, {}
        self.sentences = []
        self.frequent = Counter()
        self.forms = {}   # folded word → Counter of its written forms

    def add(self, cid, sentence):
        idx = len(self.sentences)
        self.sentences.append(sentence)
        toks = words(unprotected(sentence))
        folded = [t.casefold() for t in toks]
        self.frequent.update(folded)
        for t, f in zip(toks, folded):
            self.forms.setdefault(f, Counter())[t] += 1
        for n in range(1, MAX_KEY_WORDS + 1):
            for i in range(len(toks) - n + 1):
                for key, counter, chapters, first in (
                        (tuple(toks[i:i + n]), self.cs, self.chapters_cs, self.first_cs),
                        (tuple(folded[i:i + n]), self.ci, self.chapters_ci, self.first_ci)):
                    counter[key] += 1
                    chapters.setdefault(key, set()).add(cid)
                    first.setdefault(key, idx)

    def lookup(self, key, case_sensitive):
        if case_sensitive:
            return self.cs[key], self.chapters_cs.get(key, set()), self.first_cs.get(key)
        key = tuple(t.casefold() for t in key)
        return self.ci[key], self.chapters_ci.get(key, set()), self.first_ci.get(key)


def _spaced_candidates(chapters):
    """Candidates of a source language with spaces between words (§7.2)."""
    counts = _Counts()
    headings, found = set(), {}   # found: key → (term tokens, case-sensitive, kinds)

    def note(toks, kind, case_sensitive=False):
        toks = tuple(toks)
        if not toks or len(toks) > MAX_KEY_WORDS or not any(has_letter(t) for t in toks):
            return
        key = toks if case_sensitive else tuple(t.casefold() for t in toks)
        entry = found.setdefault((key, case_sensitive), [toks, set()])
        entry[1].add(kind)

    for cid, data in chapters:
        for s in data["prose"]:
            counts.add(cid, s)
        for h in data["headings"]:
            ht = [t.casefold() for t in words(h)]
            for n in range(1, MAX_KEY_WORDS + 1):
                headings.update(tuple(ht[i:i + n]) for i in range(len(ht) - n + 1))
    frequent = {w for w, _ in counts.frequent.most_common(LEXICON_FREQUENT_WORDS)}

    for cid, data in chapters:
        for s in data["prose"]:
            toks = words(unprotected(s))
            for t in toks:
                if is_acronym(t):
                    note([t], "acronym", True)
            run = []
            for i, t in enumerate(toks + [""]):
                if i > 0 and t[:1].isupper() and not is_acronym(t) and any(
                        c.islower() for c in t):
                    run.append(t)
                    continue
                if run:
                    note(run, "capitalized")
                run = []
        for h in data["headings"]:
            for t in words(h):
                if len(t) >= LEXICON_WORD_MIN_CHARS and has_letter(t):
                    acronym = is_acronym(t)
                    note([t], "acronym" if acronym else "heading", acronym)
        for kind in ("emphasis", "code"):
            for text in data[kind]:
                note(words(text), kind)
    for key, n in counts.ci.items():
        if n < LEXICON_MIN_OCCURRENCES:
            continue
        if len(key) == 1:
            if len(key[0]) >= LEXICON_WORD_MIN_CHARS and has_letter(key[0]):
                note(key, "recurring")
        elif LEXICON_SEQUENCE_MIN <= len(key) <= LEXICON_SEQUENCE_MAX:
            edges = (key[0], key[-1])
            if all(len(e) >= LEXICON_EDGE_MIN_CHARS and has_letter(e) and e not in frequent
                   for e in edges):
                note(key, "recurring")

    out = {}
    # case-sensitive terms (acronyms) first: a folded twin of one joins it
    for (key, case_sensitive), (toks, kinds) in sorted(found.items(), key=lambda x: not x[0][1]):
        n, chs, first = counts.lookup(toks, case_sensitive)
        in_heading = tuple(t.casefold() for t in toks) in headings
        if n == 0:
            continue  # only in the protected content, or only in a passage with lang
        if n < LEXICON_MIN_OCCURRENCES and not in_heading:
            continue
        term = _display(counts, toks, case_sensitive)
        if term in out:
            out[term]["found_as"] = sorted(set(out[term]["found_as"]) | kinds)
            continue
        out[term] = {"term": term, "occurrences": n, "chapters": sorted(chs),
                     "in_heading": in_heading, "found_as": sorted(kinds),
                     "context": _clip(counts.sentences[first], " ".join(toks))}
    cands = [c for c in out.values() if not _short_or_frequent(c, frequent, False)]
    if len(cands) > LEXICON_CANDIDATES_MAX:
        cands = [c for c in cands if not _short_or_frequent(c, frequent, True)]
    return _drop_contained(cands)


def _display(counts, toks, case_sensitive):
    """The written form of a term: as found for acronyms, otherwise the most frequent of
    its lower-case, capitalized and found forms."""
    if case_sensitive:
        return " ".join(toks)
    if len(toks) == 1:
        forms = counts.forms.get(toks[0].casefold())
        if forms:
            return max(sorted(forms), key=lambda f: forms[f])
    forms = {tuple(toks), tuple(t.lower() for t in toks),
             tuple(t[:1].upper() + t[1:].lower() for t in toks)}
    best = max(sorted(forms), key=lambda f: counts.cs[f])
    return " ".join(best)


def _drop_contained(cands):
    """A recurring sequence that never occurs outside a longer candidate is left out: the
    longer one stands for it. One pass over the sub-sequences of every candidate."""
    inside = {}   # sub-sequence → occurrences of the longer candidates holding it
    for c in cands:
        key = tuple(c["term"].casefold().split())
        for n in range(1, len(key)):
            for i in range(len(key) - n + 1):
                inside.setdefault(key[i:i + n], set()).add(c["occurrences"])
    return [c for c in cands
            if c["found_as"] != ["recurring"]
            or c["occurrences"] not in inside.get(tuple(c["term"].casefold().split()), ())]


def _short_or_frequent(c, frequent, crowded):
    """A single word that is not an acronym: under 3 letters it is never a term; among the
    most frequent words of the document it leaves its place first when the candidates are
    more than the file holds (§7.2)."""
    if "acronym" in c["found_as"] or " " in c["term"]:
        return False
    if len(c["term"]) < LEXICON_EDGE_MIN_CHARS:
        return True
    return crowded and c["term"].casefold() in frequent


def _substring_candidates(chapters):
    """Candidates of a source language searched by substring (§7.2): acronyms, words in
    the Latin alphabet, highlighted terms and headings, counted as exact substrings."""
    found = {}
    texts = [(cid, s) for cid, data in chapters for s in data["prose"]]

    def note(term, kind):
        term = " ".join(term.split())
        if term and any(c.isalpha() for c in term):
            found.setdefault(term, set()).add(kind)

    for cid, data in chapters:
        for s in data["prose"]:
            for t in LATIN_RE.findall(unprotected(s)):
                note(t, "acronym" if is_acronym(t) else "latin")
        for h in data["headings"]:
            note(h, "heading")
        for kind in ("emphasis", "code"):
            for text in data[kind]:
                if len(text) <= 40:
                    note(text, kind)
    heading_text = "\n".join(h for _, data in chapters for h in data["headings"])
    out = []
    for term, kinds in found.items():
        cs = "acronym" in kinds
        needle = term if cs else term.casefold()
        n, chs, first = 0, set(), None
        for cid, s in texts:
            k = (unprotected(s) if cs else unprotected(s).casefold()).count(needle)
            if k:
                n += k
                chs.add(cid)
                if first is None:
                    first = s
        in_heading = needle in (heading_text if cs else heading_text.casefold())
        if n == 0 or (n < LEXICON_MIN_OCCURRENCES and not in_heading):
            continue
        out.append({"term": term, "occurrences": n, "chapters": sorted(chs),
                    "in_heading": in_heading,
                    "found_as": sorted("recurring" if k == "latin" else k for k in kinds),
                    "context": _clip(first, term)})
    return out


def find_candidates(wf, root):
    """The candidates of the confirmed chapters, by occurrences (§7.2)."""
    ids = [c["id"] for c in root["split"]["chapters"]]
    chapters = []
    for cid in ids:
        sec = _section(wf.chapter(cid), cid)
        if sec is not None:
            chapters.append((cid, read_chapter(sec)))
    sub = substring_language(root.get("source_lang"))
    cands = _substring_candidates(chapters) if sub else _spaced_candidates(chapters)
    cands.sort(key=lambda c: (-c["occurrences"], c["term"].casefold(), c["term"]))
    total = len(cands)
    cands = cands[:LEXICON_CANDIDATES_MAX]
    for c in cands:
        c["chapters"] = _chapter_ranges(c["chapters"])
    return {"source_lang": root.get("source_lang"), "search": "substring" if sub else "words",
            "found": total, "written": len(cands), "candidates": cands}


def write_candidates(var, data):
    """One candidate per line: the file is read by the LLM (§7.3), so it stays short."""
    head = {k: v for k, v in data.items() if k != "candidates"}
    lines = [json.dumps(c, ensure_ascii=False, sort_keys=True) for c in data["candidates"]]
    text = ("{\n" + "".join(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},\n"
                            for k, v in head.items())
            + '  "candidates": [\n' + ",\n".join("    " + l for l in lines) + "\n  ]\n}\n")
    write_text_atomic(var.candidates, text)


def load_candidates(var):
    data = read_json(var.candidates)
    if not isinstance(data, dict):
        raise Stop("candidates.json is missing",
                   f"run lexicon-candidates -w {var.wf.path} -v {var.id}")
    return data


def candidates(wf, var):
    root = wf.load_state()
    st = var.load_state()
    _require_open(var, st)
    data = find_candidates(wf, root)
    write_candidates(var, data)
    return data, st, root


# -- the draft and the lexicon (§7.3, §7.4)

def _require_open(var, st):
    """The lexicon changes only before confirmation 2 is registered (§7.5, §7.6), and a
    summary in the language of the source has none (§7.1)."""
    from .modes import needs_lexicon
    if not needs_lexicon(st, var.wf.load_state().get("source_lang")):
        raise Stop(f"variant {var.id} is a summary in the language of the source: it has no "
                   "lexicon",
                   "skip the lexicon: translate the phrases printed by confirm-split into "
                   f"{var.strings_draft}, run feasibility -w {var.wf.path} -v {var.id} "
                   "--format <format>, then show confirmation 2 with the summary only "
                   "(references/plan.md)")
    if st["phase"] in ("assembled", "generated"):
        # §3.14 point 4: asked in a regeneration
        raise Stop(f"variant {var.id} is already processed: the lexicon is read-only",
                   "tell the user in one line that correcting the lexicon would need the "
                   "chapters processed again, that is starting the variant again; the "
                   "regeneration goes on without it")
    if st["phase"] != "split_confirmed":
        raise Stop(f"variant {var.id} is in phase {st['phase']}: the lexicon is read-only "
                   "after confirmation 2",
                   "tell the user in one line that the lexicon can be corrected only at "
                   "confirmation 2, before the processing")


def _candidate_index(cands):
    exact = {c["term"]: c for c in cands}
    folded = {}
    for c in cands:
        if "acronym" not in c["found_as"]:
            folded.setdefault(c["term"].casefold(), c)
    return exact, folded


def _find(index, term):
    exact, folded = index
    return exact.get(term) or folded.get(term.casefold())


def _eligible(c):
    return c["occurrences"] >= LEXICON_MIN_OCCURRENCES or c["in_heading"]


def validate_draft(draft, cands):
    """Errors of a lexicon draft, and the lexicon and excluded list it gives (§7.3)."""
    errors = []
    if not isinstance(draft, dict):
        return ['the draft must be one JSON object {"terms": [...], "excluded": [...]}'], None
    for key in draft:
        if key not in ("terms", "excluded"):
            errors.append(f"unknown key: {key}")
    terms, excluded = draft.get("terms"), draft.get("excluded", [])
    if not isinstance(terms, list):
        return errors + ['"terms" must be a list'], None
    if not isinstance(excluded, list):
        return errors + ['"excluded" must be a list'], None
    index = _candidate_index(cands)
    seen, entries, rest = {}, [], []
    for where, items, allowed in (("terms", terms, {"term", "rendering", "type", "note",
                                                    "occurrences"}),
                                  ("excluded", excluded, {"term", "type", "occurrences"})):
        for i, item in enumerate(items, 1):
            label = f"{where} no. {i}"
            if not isinstance(item, dict):
                errors.append(f"{label}: must be an object")
                continue
            unknown = sorted(set(item) - allowed)
            if unknown:
                errors.append(f"{label}: unknown keys {', '.join(unknown)}")
            term = item.get("term")
            if not isinstance(term, str) or not term.strip():
                errors.append(f"{label}: missing term")
                continue
            label = f'{where} no. {i} "{term}"'
            cand = _find(index, term)
            if cand is None:
                errors.append(f"{label}: not among the candidates of candidates.json")
                continue
            if not _eligible(cand):
                errors.append(f"{label}: {cand['occurrences']} occurrences and not in a "
                              f"heading (at least {LEXICON_MIN_OCCURRENCES}, or in a heading)")
            if item.get("type") not in LEXICON_TYPES:
                errors.append(f"{label}: type must be one of {', '.join(LEXICON_TYPES)}")
            key = cand["term"]
            if key in seen:
                errors.append(f"{label}: already in {seen[key]}")
                continue
            seen[key] = label
            if where == "terms":
                rendering = item.get("rendering")
                if not isinstance(rendering, str) or not rendering.strip():
                    errors.append(f"{label}: missing rendering")
                note = item.get("note")
                if note is not None and not isinstance(note, str):
                    errors.append(f"{label}: note must be text")
                entries.append((cand, item))
            else:
                rest.append((cand, item))
    if len(entries) > LEXICON_MAX_TERMS:
        errors.append(f"{len(entries)} terms: at most {LEXICON_MAX_TERMS}")
    if rest and len(entries) < LEXICON_MAX_TERMS:
        errors.append(f'"excluded" is only for valid candidates left out by the limit of '
                      f"{LEXICON_MAX_TERMS} terms, and there are {len(entries)} terms")
    if rest and entries and not errors:
        low = min(c["occurrences"] for c, _ in entries)
        for c, _ in rest:
            if c["occurrences"] > low:
                errors.append(f'excluded "{c["term"]}" has {c["occurrences"]} occurrences, '
                              f"more than a chosen term ({low}): the {LEXICON_MAX_TERMS} "
                              "terms are chosen by occurrences")
    if errors:
        return errors, None
    order = sorted(range(len(entries)), key=lambda i: (-entries[i][0]["occurrences"], i))
    lexicon = []
    for n, i in enumerate(order, 1):
        cand, item = entries[i]
        entry = {"n": n, "term": cand["term"], "rendering": " ".join(item["rendering"].split()),
                 "type": item["type"], "occurrences": cand["occurrences"]}
        if isinstance(item.get("note"), str) and item["note"].strip():
            entry["note"] = item["note"].strip()
        lexicon.append(entry)
    excl = [{"term": c["term"], "type": item["type"], "occurrences": c["occurrences"]}
            for c, item in sorted(rest, key=lambda r: -r[0]["occurrences"])]
    return [], (lexicon, excl)


def import_draft(wf, var, path):
    st = var.load_state()
    _require_open(var, st)
    if Path(path).expanduser().resolve() != var.lexicon_draft.resolve():
        raise Stop(f"--import accepts only the draft of the lexicon selection, "
                   f"{var.lexicon_draft}: importing another lexicon is not supported",
                   "tell the user that an external lexicon cannot be imported; corrections "
                   "go through lexicon --set, --keep, --remove and --add at confirmation 2")
    cands = load_candidates(var)["candidates"]
    if not var.lexicon_draft.exists():
        raise Stop("lexicon.draft.json is missing",
                   f"choose the lexicon with references/lexicon-selection.md and write "
                   f"{var.lexicon_draft}")
    try:
        draft = json.loads(var.lexicon_draft.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Stop(f"lexicon.draft.json is not valid JSON: {e}",
                   f"write {var.lexicon_draft} again as one JSON object")
    errors, result = validate_draft(draft, cands)
    if errors:
        raise Stop("the lexicon draft is not valid: nothing imported",
                   f"fix {var.lexicon_draft} as the detail lines say (or have the subagent "
                   "fix it), then run lexicon --import again", details=errors)
    lexicon, excluded = result
    write_json(var.lexicon_excluded, excluded)
    write_json(var.lexicon, lexicon)
    return lexicon, excluded


def load_lexicon(var):
    lexicon = read_json(var.lexicon)
    if not isinstance(lexicon, list):
        raise Stop("lexicon.json is missing",
                   f"run lexicon-candidates -w {var.wf.path} -v {var.id} and follow its "
                   "next: line")
    return lexicon


def load_excluded(var):
    excluded = read_json(var.lexicon_excluded, [])
    return excluded if isinstance(excluded, list) else []


def correct(wf, var, ops):
    """Apply --set, --keep, --remove, --add in the order given; all are validated before
    anything is written (§7.4). Returns the changed rows with what happened to them."""
    st = var.load_state()
    _require_open(var, st)
    lexicon = [dict(e) for e in load_lexicon(var)]
    excluded = [dict(e) for e in load_excluded(var)]
    cands = (read_json(var.candidates) or {}).get("candidates", [])
    index = _candidate_index(cands)
    by_n = {e["n"]: e for e in lexicon}
    errors, changed = [], []
    removed = set()

    def entry(n_text, op):
        try:
            n = int(n_text)
        except ValueError:
            errors.append(f"--{op} {n_text}: not a number of the lexicon table")
            return None
        if n not in by_n or n in removed:
            valid = sorted(k for k in by_n if k not in removed)
            errors.append(f"--{op} {n}: no term with this number "
                          f"(numbers: {_number_ranges(valid)})")
            return None
        return by_n[n]

    for op, values in ops:
        if op == "set":
            e = entry(values[0], op)
            rendering = " ".join(values[1].split())
            if not rendering:
                errors.append(f"--set {values[0]}: empty rendering")
            elif e is not None:
                e["rendering"] = rendering
                changed.append((e, "rendering changed" + _drop_note(e)))
        elif op == "keep":
            for v in values:
                e = entry(v, op)
                if e is not None:
                    e["rendering"] = e["term"]
                    changed.append((e, "left unchanged" + _drop_note(e)))
        elif op == "remove":
            for v in values:
                e = entry(v, op)
                if e is not None:
                    removed.add(e["n"])
                    changed.append((e, "removed"))
        elif op == "add":
            term, rendering, typ = (" ".join(x.split()) for x in values)
            if not term or not rendering:
                errors.append(f'--add "{values[0]}": term and rendering are required')
                continue
            if typ not in LEXICON_TYPES:
                errors.append(f'--add "{term}": --type must be one of {", ".join(LEXICON_TYPES)}')
                continue
            same = next((e for e in by_n.values() if e["n"] not in removed
                         and e["term"].casefold() == term.casefold()), None)
            if same is not None:
                errors.append(f'--add "{term}": already in the lexicon as no. {same["n"]} '
                              f'(use --set {same["n"]} "…")')
                continue
            cand = _find(index, term)
            n = max([0] + list(by_n)) + 1
            e = {"n": n, "term": cand["term"] if cand else term, "rendering": rendering,
                 "type": typ, "occurrences": cand["occurrences"] if cand else 0}
            by_n[n] = e
            lexicon.append(e)
            excluded = [x for x in excluded if x["term"].casefold() != e["term"].casefold()]
            changed.append((e, "added" if cand else "added, not among the candidates: "
                                                    "0 occurrences"))
    if errors:
        raise Stop("the lexicon corrections are not valid: nothing changed",
                   "fix the operations and run lexicon again; the numbers are those of the "
                   "lexicon table", details=errors)
    lexicon = [e for e in lexicon if e["n"] not in removed]
    write_json(var.lexicon_excluded, excluded)
    write_json(var.lexicon, lexicon)
    return lexicon, excluded, changed


def _drop_note(e):
    """A note was written for the old rendering: a new rendering drops it (§7.4)."""
    return ", note removed" if e.pop("note", None) else ""


def _number_ranges(nums):
    if not nums:
        return "none"
    out, start, prev = [], nums[0], nums[0]
    for n in nums[1:] + [None]:
        if n is not None and n == prev + 1:
            prev = n
            continue
        out.append(str(start) if start == prev else f"{start}-{prev}")
        if n is not None:
            start = prev = n
    return ", ".join(out)


TABLE_HEADER = "n | term | rendering | type | occurrences | note"
EXCLUDED_HEADER = "term | type | occurrences | chapters | context"


def table_row(e, change=None):
    row = (f"{e['n']} | {e['term']} | {e['rendering']} | {e['type']} | {e['occurrences']} | "
           f"{e.get('note', '')}")
    return row + (f" | {change}" if change else "")


def excluded_rows(var):
    """The excluded candidates by occurrences, with chapters and context taken from
    candidates.json, without a new extraction (§7.4)."""
    cands = (read_json(var.candidates) or {}).get("candidates", [])
    index = _candidate_index(cands)
    rows = []
    for x in sorted(load_excluded(var), key=lambda x: (-x["occurrences"], x["term"].casefold())):
        c = _find(index, x["term"]) or {}
        rows.append(f"{x['term']} | {x['type']} | {x['occurrences']} | "
                    f"{c.get('chapters', '')} | {c.get('context', '')}")
    return rows


# -- the lexicon check (§9.4)

def _prefix_needed(word):
    """Characters of a common prefix that make two words the same (§9.4, §15.1)."""
    n = len(word)
    if n < LEXICON_PREFIX_MIN:
        return None   # a word of 1–3 letters must be equal
    return max(n - LEXICON_PREFIX_SLACK, min(LEXICON_PREFIX_MIN, n - 1))


def _word_matches(word, token, how):
    """how: "prefix" for a word of the rendering in the output (§9.4); "suffix" for a word
    of the term in the source: the word itself, or followed by at most 3 characters
    ("branch" finds "branches", not "detection" in "detected"); "exact"."""
    k = _prefix_needed(word)
    if k is None or how == "exact":
        return token == word
    if how == "suffix":
        return token.startswith(word) and len(token) - len(word) <= LEXICON_PREFIX_SLACK
    return len(token) >= k and token[:k] == word[:k]


# an elided article or preposition before a word: l'échelle, dell'acqua, jusqu'au (ticket
# 53, F14); the word after it is matched too. "Beacon's" keeps its word: an ending of one
# letter is not a word.
ELISION_RE = re.compile(r"^[^\W\d_]{1,7}['’]([^\W\d_][\w'’-]+)$")


def _token_matches(word, token, how):
    """A word of the phrase against a token of the text, or against the word after an
    elision of that token."""
    if _word_matches(word, token, how):
        return True
    m = ELISION_RE.match(token)
    return bool(m) and _word_matches(word, m.group(1), how)


def found_in(text, phrase, substring, case_sensitive=False, how="prefix"):
    """Whether phrase occurs in text: the exact substring in the languages searched by
    substring, otherwise its words in a row, each matched as `how` says."""
    if not case_sensitive:
        text, phrase = text.casefold(), phrase.casefold()
    if substring:
        return phrase.strip() != "" and " ".join(phrase.split()) in " ".join(text.split())
    want = words(phrase)
    if not want:
        return False
    toks = words(text)
    for i in range(len(toks) - len(want) + 1):
        if all(_token_matches(w, toks[i + j], how) for j, w in enumerate(want)):
            return True
    return False


def count_in(text, phrase, substring, case_sensitive=False, how="prefix"):
    """Occurrences of phrase in text, matched as found_in does, without overlaps."""
    if not case_sensitive:
        text, phrase = text.casefold(), phrase.casefold()
    if substring:
        phrase = " ".join(phrase.split())
        return " ".join(text.split()).count(phrase) if phrase else 0
    want = words(phrase)
    if not want:
        return 0
    toks = words(text)
    n, i = 0, 0
    while i <= len(toks) - len(want):
        if all(_token_matches(w, toks[i + j], how) for j, w in enumerate(want)):
            n += 1
            i += len(want)
        else:
            i += 1
    return n


# an exception of use for a longer phrase, written in the note as lexicon-selection.md
# says: in 'modification time': '<its rendering>' (ticket 53, F30)
NOTE_PHRASE_RE = re.compile(r"\bin\s+['\"‘“«]([^'\"’”»]+)['\"’”»]")


def note_phrases(entry, substring):
    """The longer phrases of the source, quoted by the note, that contain the term: inside
    them the note gives another rendering."""
    term = entry["term"]
    return [p for p in NOTE_PHRASE_RE.findall(entry.get("note") or "")
            if p.strip().casefold() != term.casefold() and count_in(p, term, substring) > 0]


def lexicon_warnings(src_sec, out_sec, lexicon, source_lang, lang, min_occurrences=1):
    """A warning for each term of the source chapter whose rendering is never found in
    the output (§9.4): every term in a full translation, only the terms with at least
    min_occurrences in the chapter in a summary into another language. The occurrences
    inside a longer phrase for which the note gives another rendering do not count."""
    src_text, out_text = prose_text(src_sec), prose_text(out_sec)
    sub_src, sub_out = substring_language(source_lang), substring_language(lang)
    warnings = []
    for e in lexicon:
        acronym = e.get("type") == "acronym"
        how = "exact" if acronym else "suffix"
        n = count_in(src_text, e["term"], sub_src, case_sensitive=acronym, how=how)
        for phrase in note_phrases(e, sub_src):
            n -= count_in(src_text, phrase, sub_src, case_sensitive=acronym, how=how)
        if n < min_occurrences:
            continue
        if not found_in(out_text, e["rendering"], sub_out):
            warnings.append(f'lexicon: "{e["term"]}" (no. {e["n"]}) is in the chapter, its '
                            f'rendering "{e["rendering"]}" is not in the output')
    return warnings


def selection_prompt(wf, var, st, root, data):
    """The prompt of the subagent (or of the main thread) that chooses the lexicon."""
    from . import languages
    from .constants import skill_dir
    from .modes import describe
    src, lang = root.get("source_lang"), st["lang"]
    return "\n".join([
        "You choose the lexicon of a document for the document-translator skill. Work alone "
        "and never ask the user anything.",
        "",
        f"Source language: {languages.name(src)} ({src}). Result language: "
        f"{languages.name(lang)} ({lang}). Mode: {describe(st)}.",
        "",
        "Read this file first and follow it exactly:",
        f"- {skill_dir() / 'references' / 'lexicon-selection.md'}",
        "",
        f"Candidates (read only, the only file you read): {var.candidates}",
        f"Draft to write: {var.lexicon_draft}",
        "",
        f"The file holds {data['written']} candidates. Do not read the chapters.",
        "",
        f"When you are done, reply with one line only: \"lexicon draft written "
        f"{var.lexicon_draft}\".",
    ])
