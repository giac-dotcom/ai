"""Fonts of the PDF (§10.8): the scripts a document needs, the font of each script and the
check of the coverage.

Latin, Greek, Cyrillic and Hebrew are written with Libertinus Serif, built into Typst
(typst-assets 0.15.1, coverage from data/typst-coverage.json). Every other script takes
its font from the closed list of data/fonts.json (fontfiles.py): downloaded into
CACHE/fonts/, or, when both sources fail, a font of the system that covers it
(sysfonts.py). A script outside the list is "font not available". CJK scripts share one
face for the whole document, chosen by the language. Typst sees only the fonts chosen
here, through a temporary folder of links: never the other fonts of the system or of
the cache.
"""

import shutil
import tempfile
import unicodedata
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from . import fontfiles, sysfonts
from .constants import (BUILTIN_SCRIPT_FONT, CJK_FACES, CJK_SCRIPTS, COMMON_SCRIPTS,
                        PDF_BODY_FONT, skill_dir)
from .htmltree import parse

# §10.8: the script of the result language counts even when the text has none of it.
# ISO 639-1 → ISO 15924, as fontTools.unicodedata.script() names the characters; a
# language without an entry is written in Latin
LANGUAGE_SCRIPTS = {
    "ru": ("Cyrl",), "uk": ("Cyrl",), "bg": ("Cyrl",), "be": ("Cyrl",), "mk": ("Cyrl",),
    "sr": ("Cyrl",), "kk": ("Cyrl",), "mn": ("Cyrl",), "ky": ("Cyrl",), "tg": ("Cyrl",),
    "el": ("Grek",), "he": ("Hebr",), "yi": ("Hebr",),
    "ar": ("Arab",), "fa": ("Arab",), "ur": ("Arab",), "ps": ("Arab",), "sd": ("Arab",),
    "ug": ("Arab",),
    "hi": ("Deva",), "mr": ("Deva",), "ne": ("Deva",), "sa": ("Deva",),
    "bn": ("Beng",), "as": ("Beng",), "ta": ("Taml",), "te": ("Telu",), "kn": ("Knda",),
    "ml": ("Mlym",), "gu": ("Gujr",), "pa": ("Guru",), "si": ("Sinh",),
    "th": ("Thai",), "lo": ("Laoo",), "km": ("Khmr",), "my": ("Mymr",),
    "hy": ("Armn",), "ka": ("Geor",), "am": ("Ethi",), "ti": ("Ethi",),
    "zh": ("Hani",), "ja": ("Hani", "Hira", "Kana"), "ko": ("Hang",),
}

# §10.7 point 3: one sentence of the test document for each script needed
SAMPLES = {
    "Latn": "Ábc déf — «Ñandú»",
    "Grek": "Ελληνικά κείμενα",
    "Cyrl": "Пример текста",
    "Hebr": "טקסט לדוגמה",
    "Arab": "نص تجريبي باللغة العربية",
    "Deva": "हिन्दी में नमूना पाठ",
    "Beng": "বাংলায় নমুনা লেখা",
    "Taml": "தமிழில் மாதிரி உரை",
    "Telu": "తెలుగులో నమూనా వచనం",
    "Thai": "ข้อความตัวอย่างภาษาไทย",
    "Khmr": "អត្ថបទគំរូជាភាសាខ្មែរ",
    "Armn": "Օրինակ տեքստ հայերենով",
    "Geor": "ნიმუში ტექსტი ქართულად",
    "Ethi": "የአማርኛ ምሳሌ ጽሑፍ",
    "Hani": "示例文本",
    "Hira": "ひらがなのれい",
    "Kana": "カタカナ",
    "Hang": "한국어 예문",
    "Bopo": "ㄅㄆㄇㄈ",
}

# characters that are never drawn with a glyph: controls and format characters
SKIPPED_CATEGORIES = ("Cc", "Cf")


def script_of(ch):
    from fontTools.unicodedata import script
    return script(ch)


def script_name(code):
    from fontTools.unicodedata import script_name as name
    return name(code, default=code)


def language_scripts(lang):
    return LANGUAGE_SCRIPTS.get((lang or "").split("-")[0].lower(), ("Latn",))


def cjk_face(lang, source_lang, scripts=()):
    """§10.8: one CJK face for the document: the one of the result language if it is
    CJK, otherwise the one of the source; with neither, kana → JP, hangul → KR, else SC."""
    for code in (lang, source_lang):
        code = (code or "").lower()
        face = CJK_FACES.get(code) or CJK_FACES.get(code.split("-")[0])
        if face:
            return face
    if "Hira" in scripts or "Kana" in scripts:
        return "JP"
    if "Hang" in scripts:
        return "KR"
    return "SC"


def entry_for(script, face):
    """The font of the list for a script with letters of its own; None outside the list."""
    for e in fontfiles.entries():
        if script in CJK_SCRIPTS:
            if e.get("cjk") == face:
                return e
        elif script in e["scripts"]:
            return e
    return None


def common_entries():
    """Noto Sans Symbols 2 and Noto Emoji: only for characters that only they cover."""
    return [e for e in fontfiles.entries() if e.get("common")]


@lru_cache(maxsize=None)
def builtin_coverage():
    """{family: set of code points} of the fonts built into Typst, from the faces in the
    normal style and weight 400 (the faces of the running text)."""
    path = skill_dir() / "data" / "typst-coverage.json"
    import json
    data = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for font in data["fonts"]:
        if font["style"] != "normal" or font["weight"] != 400:
            continue
        points = out.setdefault(font["family"], set())
        for first, last in font["ranges"]:
            points.update(range(first, last + 1))
    return out


@lru_cache(maxsize=None)
def listed_coverage(fid):
    points = set()
    for first, last in fontfiles.entry(fid)["ranges"]:
        points.update(range(first, last + 1))
    return points


@lru_cache(maxsize=None)
def file_coverage(path, index):
    from fontTools.ttLib import TTFont
    font = TTFont(path, fontNumber=index, lazy=True)
    try:
        return set(font.getBestCmap() or {})
    finally:
        font.close()


class Choice:
    """The font of one or more scripts: built into Typst, of the list, or of the system."""

    def __init__(self, family, source, entry=None, files=(), index=-1, bold=True):
        self.family, self.source, self.entry = family, source, entry
        self.files, self.index, self.bold = [Path(f) for f in files], index, bold

    @property
    def listed_family(self):
        return self.entry["family"] if self.entry else self.family

    def coverage(self):
        if self.source == "builtin":
            return builtin_coverage().get(self.family, set())
        if self.source == "list":
            return listed_coverage(self.entry["id"])
        return file_coverage(str(self.files[0]), self.index)

    def record(self):
        if self.source == "system":
            return {"source": "system", "family": self.family,
                    "files": [str(f) for f in self.files], "index": self.index,
                    "bold": self.bold}
        return {"source": self.source}


BUILTIN = Choice(PDF_BODY_FONT, "builtin")


class Plan:
    """What the fonts of the PDF do with a document (§10.8)."""

    def __init__(self, lang):
        self.lang = lang
        self.result_scripts = language_scripts(lang)
        self.scripts = {}       # script → chapters where it occurs ([] for the language)
        self.choices = {}       # script → Choice
        self.extra = []         # Choices of Symbols 2 and Emoji
        self.unavailable = {}   # script outside the list → chapters
        self.missing = {}       # script of the list without a font → chapters
        self.uncovered = {}     # character → chapters
        self.downloads = []     # (entry, source) downloaded in this run
        self.failures = []      # (entry, errors) of the fonts that could not be downloaded
        self.face = None        # the CJK face of the document
        self.common_missing = []  # ids of Symbols 2 or Emoji needed and not obtained

    @property
    def result_missing(self):
        return [s for s in self.result_scripts if s in self.unavailable or s in self.missing]

    @property
    def secondary_missing(self):
        return {s: w for s, w in self.missing.items() if s not in self.result_scripts}

    @property
    def producible(self):
        """§10.8: a script outside the list, or the script of the result language without
        a font, make the PDF not producible; a secondary script without font does not."""
        return not self.unavailable and not self.result_missing

    def _distinct(self):
        out = []
        for c in list(self.choices.values()) + self.extra:
            if c not in out:
                out.append(c)
        return out

    def families(self):
        """The list of fonts passed to Typst, in order (§10.4): Libertinus Serif, the font
        of the script of the result language, the others, then Symbols 2 and Emoji."""
        out = [PDF_BODY_FONT]
        ordered = [self.choices[s] for s in self.result_scripts if s in self.choices]
        ordered += list(self.choices.values()) + self.extra
        for c in ordered:
            if c.family not in out:
                out.append(c.family)
        return out

    def files(self):
        out = []
        for c in self._distinct():
            for f in c.files:
                if f not in out:
                    out.append(f)
        return out

    def system(self):
        return [c for c in self._distinct() if c.source == "system"]

    def record(self):
        """{entry id: choice} for the state of the variant: generate and assemble reuse
        the system fonts and the fonts found missing."""
        out = {}
        for c in self._distinct():
            if c.entry:
                out[c.entry["id"]] = c.record()
        for s in self.missing:
            e = entry_for(s, self.face)
            if e:
                out[e["id"]] = {"source": "missing"}
        for fid in self.common_missing:
            out[fid] = {"source": "missing"}
        return out


def _add(table, key, cid):
    where = table.setdefault(key, [])
    if cid and cid not in where:
        where.append(cid)


def _skipped(ch):
    return (ch.isspace() and ch not in "  ") or \
        unicodedata.category(ch) in SKIPPED_CATEGORIES


def plan(texts, lang, source_lang=None, fetcher=None, recorded=None):
    """texts: {chapter id: text}; lang: the result language. fetcher: a fontfiles.Fetcher
    that downloads the fonts missing from the cache, then looks for a font of the system
    (feasibility, generate). Without it nothing is downloaded (assemble): a font of the
    list counts with its coverage from fonts.json, unless `recorded` (the choice of the
    feasibility check) says it is a font of the system or missing."""
    p = Plan(lang)
    where_char, chars, common = {}, {}, {}
    for script in p.result_scripts:
        p.scripts.setdefault(script, [])
    for cid, text in texts.items():
        for ch in sorted(set(text)):
            if _skipped(ch):
                continue
            _add(where_char, ch, cid)
            script = script_of(ch)
            if script in COMMON_SCRIPTS:
                _add(common, ch, cid)
                continue
            _add(p.scripts, script, cid)
            chars.setdefault(script, set()).add(ch)
    p.face = cjk_face(lang, source_lang, p.scripts)
    recorded = recorded or {}
    obtained = {}
    for script, where in p.scripts.items():
        if script in BUILTIN_SCRIPT_FONT:
            p.choices[script] = BUILTIN
            continue
        e = entry_for(script, p.face)
        if e is None:
            p.unavailable[script] = where
            continue
        if e["id"] not in obtained:
            group = [s for s in p.scripts if entry_for(s, p.face) is e]
            need = set().union(*(chars.get(s, set()) for s in group))
            if not need:  # only the result language: its sample sentence
                need = set(SAMPLES.get(script, "")) - {" "}
            obtained[e["id"]] = _obtain(p, e, need, fetcher, recorded)
        choice = obtained[e["id"]]
        if choice is None:
            p.missing[script] = where
        else:
            p.choices[script] = choice
    # per script: a character of a script is covered only by the font of its script
    for script, choice in p.choices.items():
        cov = choice.coverage()
        for ch in chars.get(script, ()):
            if ord(ch) not in cov:
                for cid in where_char[ch]:
                    _add(p.uncovered, ch, cid)
    # per character: the common ones against the union of every font of the PDF
    union = set().union(*builtin_coverage().values())
    for c in p._distinct():
        union |= c.coverage()
    left = {ch: w for ch, w in common.items() if ord(ch) not in union}
    for e in common_entries():
        need = {ch for ch in left if ord(ch) in listed_coverage(e["id"])}
        if not need:
            continue
        choice = _obtain(p, e, need, fetcher, recorded)
        if choice is None:
            p.common_missing.append(e["id"])
            continue
        p.extra.append(choice)
        cov = choice.coverage()
        for ch in [ch for ch in left if ord(ch) in cov]:
            left.pop(ch)
    for ch, where in left.items():
        for cid in where:
            _add(p.uncovered, ch, cid)
    p.uncovered = dict(sorted(p.uncovered.items(), key=lambda kv: ord(kv[0])))
    return p


def _obtain(p, e, need, fetcher, recorded):
    """The font of the entry e: from the cache or downloaded; when both sources fail, a
    font of the system that covers `need`; None when there is none."""
    rec = recorded.get(e["id"]) or {}
    if fetcher is None:
        if rec.get("source") == "missing":
            return None
        if rec.get("source") == "system" and all(Path(f).is_file() for f in rec["files"]):
            return Choice(rec["family"], "system", e, rec["files"], rec.get("index", -1),
                          rec.get("bold", False))
        path = fontfiles.cached(e)
        return Choice(e["family"], "list", e, [path] if path else [], bold=e["bold"])
    path, source, errors = fetcher.fetch(e)
    if path:
        if source != "cache":
            p.downloads.append((e, source))
        return Choice(e["family"], "list", e, [path], bold=e["bold"])
    p.failures.append((e, errors))
    found = sysfonts.find(e, need, p.face if e.get("cjk") else None)
    if found is None:
        return None
    return Choice(found.family, "system", e, found.files, found.index, found.bold)


@contextmanager
def typst_font_dir(p):
    """font_paths for Typst: a temporary folder with links to the chosen files only (a
    copy where links are refused); [] when the built-in fonts are enough."""
    files = p.files()
    if not files:
        yield []
        return
    with tempfile.TemporaryDirectory(prefix="dt-fonts-") as tmp:
        for k, f in enumerate(files):
            link = Path(tmp) / f"{k:02d}-{f.name}"
            try:
                link.symlink_to(f.resolve())
            except OSError:
                shutil.copyfile(f, link)
        yield [tmp]


# -- the text of the chapters

def _text(node, out):
    """The text of a chapter as it reaches the PDF: formulas are TeX source, drawn by the
    math font from their symbols, so they do not count."""
    for c in node.children:
        if c.tag is None:
            out.append(c.text)
        elif c.tag == "span" and "math" in c.classes():
            continue
        else:
            _text(c, out)
            if c.tag == "img" and c.get("alt"):
                out.append(c.get("alt"))


def html_text(markup):
    tree, _ = parse(markup)
    body = tree.find("body") or tree
    parts = []
    _text(body, parts)
    return " ".join(parts)


def chapter_texts(sections):
    """{chapter id: text} from the <section> elements of chapters."""
    out = {}
    for sec in sections:
        parts = []
        _text(sec, parts)
        out[sec.get("id") or "-"] = out.get(sec.get("id") or "-", "") + " ".join(parts)
    return out


# -- the lines of feasibility, of the summary and of the final message

def _whose(p, script, where):
    if script in p.result_scripts:
        return "the result language"
    return "chapters " + ", ".join(where) if where else "the result language"


def describe_unavailable(p):
    """The reasons of a PDF that cannot be produced because of its fonts."""
    lines = []
    for script, where in p.unavailable.items():
        lines.append(f"{script_name(script)} ({script}), in {_whose(p, script, where)}: "
                     "font not available")
    for script in p.result_missing:
        if script in p.missing:
            e = entry_for(script, p.face)
            lines.append(f"{script_name(script)} ({script}), in the result language: font "
                         f"not available ({e['family']} could not be downloaded and no font "
                         "of the system covers it)")
    return lines


def describe_missing(p):
    """§3.7, §3.11: a secondary script of the list without a font."""
    lines = []
    for script, where in p.secondary_missing.items():
        e = entry_for(script, p.face)
        lines.append(f"{script_name(script)} ({script}), in {_whose(p, script, where)}: no "
                     f"font ({e['family']} could not be downloaded and no font of the "
                     "system covers it), its characters will appear as empty boxes; DOCX "
                     "is proposed too")
    return lines


def describe_system(p):
    """§3.7: a font of the system in place of the one of the list."""
    lines = []
    for c in p.system():
        line = (f"PDF with the system font {c.family} ({c.files[0]}) in place of "
                f"{c.listed_family}")
        if not c.bold:
            line += "; the bold will not be visible"
        lines.append(line)
    return lines


def describe_download(e, source):
    return (f"{e['family']}, {fontfiles.size_text(e['size'])}, {fontfiles.license_name()}, "
            f"into {fontfiles.cache_dir()} (from {source})")


def describe_failure(e, errors):
    return f"{e['family']}: " + "; ".join(errors)


def describe_uncovered(uncovered, limit=20):
    """'«☃» U+2603 (c02, c05)', at most `limit` characters, then how many more."""
    items = sorted(uncovered.items(), key=lambda kv: ord(kv[0]))
    parts = [f"«{ch}» U+{ord(ch):04X} ({', '.join(where) or '-'})" for ch, where in items[:limit]]
    if len(items) > limit:
        parts.append(f"and {len(items) - limit} more")
    return "; ".join(parts)
