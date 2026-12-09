"""A font of the system for a script, only when both sources of the font of the list
failed (§10.8): a file in the standard font folders whose cmap covers the characters of
the script, preferring the same Noto family, then a family with normal and bold; for CJK
only a family of the right language. The chosen files reach Typst through font_paths;
Typst keeps ignoring every other font of the system.
"""

import os
import re
import sys
from pathlib import Path

EXTENSIONS = (".ttf", ".otf", ".ttc", ".otc")
# for the tests only: the font folders to search, separated by os.pathsep, in place of
# the standard ones
DIRS_OVERRIDE = "DOCUMENT_TRANSLATOR_FONT_DIRS"
# §10.8: a CJK family of the system is taken only when its name says its language
CJK_TAGS = {"JP": "JP", "JAPANESE": "JP", "SC": "SC", "CN": "SC", "SIMPLIFIED": "SC",
            "TC": "TC", "TW": "TC", "HK": "TC", "TRADITIONAL": "TC", "KR": "KR",
            "KOREAN": "KR"}
BOLD_WEIGHT = 600


def font_dirs():
    override = os.environ.get(DIRS_OVERRIDE)
    if override is not None:
        return [Path(p) for p in override.split(os.pathsep) if p]
    home = Path.home()
    if sys.platform == "darwin":
        return [Path("/System/Library/Fonts"), Path("/Library/Fonts"), home / "Library" / "Fonts"]
    if os.name == "nt":
        windir = os.environ.get("WINDIR", r"C:\Windows")
        local = os.environ.get("LOCALAPPDATA", str(home / "AppData" / "Local"))
        return [Path(windir) / "Fonts", Path(local) / "Microsoft" / "Windows" / "Fonts"]
    data_home = os.environ.get("XDG_DATA_HOME") or str(home / ".local" / "share")
    data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return ([Path(data_home) / "fonts", home / ".fonts"]
            + [Path(d) / "fonts" for d in data_dirs.split(":") if d])


def font_files():
    seen = set()
    for folder in font_dirs():
        if not folder.is_dir():
            continue
        for base, _dirs, files in os.walk(folder):
            for name in sorted(files):
                if not name.lower().endswith(EXTENSIONS):
                    continue
                path = Path(base) / name
                try:
                    real = path.resolve()
                except OSError:
                    continue
                if real in seen or not real.is_file():
                    continue
                seen.add(real)
                yield path


class Face:
    """What the search needs of one face of a font file; the file is closed again."""

    def __init__(self, path, index, font):
        self.path, self.index = path, index
        name = font["name"]
        self.family = name.getDebugName(16) or name.getDebugName(1) or path.stem
        os2 = font["OS/2"] if "OS/2" in font else None
        self.weight = os2.usWeightClass if os2 else 400
        self.italic = bool((os2.fsSelection & 1) if os2 else 0) or bool(
            font["post"].italicAngle if "post" in font else 0)
        axes = font["fvar"].axes if "fvar" in font else []
        self.variable_bold = any(a.axisTag == "wght" and a.maxValue >= 700 for a in axes)

    def covers(self, chars):
        from fontTools.ttLib import TTFont
        try:
            font = TTFont(str(self.path), fontNumber=self.index, lazy=True)
            try:
                cmap = font.getBestCmap() or {}
            finally:
                font.close()
        except Exception:  # a broken table: this face cannot be trusted
            return False
        return all(ord(c) in cmap for c in chars)


_scanned = {}


def faces():
    """Every face of the font folders, read once in a run."""
    key = tuple(font_dirs())
    if key not in _scanned:
        _scanned[key] = list(_scan())
    return _scanned[key]


def _scan():
    from fontTools.ttLib import TTFont
    from fontTools.ttLib.ttCollection import TTCollection
    for path in font_files():
        try:
            if path.suffix.lower() in (".ttc", ".otc"):
                collection = TTCollection(str(path), lazy=True)
                try:
                    found = [Face(path, i, f) for i, f in enumerate(collection.fonts)]
                finally:
                    collection.close()
            else:
                font = TTFont(str(path), lazy=True)
                try:
                    found = [Face(path, -1, font)]
                finally:
                    font.close()
        except Exception:  # not a font fontTools reads: skipped
            continue
        yield from found


def cjk_face_of(family):
    for word in re.findall(r"[A-Za-z]+", family):
        tag = CJK_TAGS.get(word.upper())
        if tag:
            return tag
    return None


class SystemFont:
    """files: the regular face first (index: its face in a collection, -1 otherwise),
    then the bold one when it is another file."""

    def __init__(self, family, files, index, bold):
        self.family, self.files, self.index, self.bold = family, files, index, bold

    def as_dict(self):
        return {"family": self.family, "files": [str(f) for f in self.files],
                "index": self.index, "bold": self.bold}


def find(e, chars, face=None):
    """A system font for the entry e of the list (its script), covering chars; face: the
    CJK face (SC, TC, JP, KR) of the document. None when there is none."""
    by_family = {}
    for f in faces():
        if face and cjk_face_of(f.family) != face:
            continue
        if "mono" in f.family.lower().split():
            continue
        by_family.setdefault(f.family, []).append(f)
    best = None
    for family, members in by_family.items():
        upright = [f for f in members if not f.italic]
        regular = sorted(upright, key=lambda f: (abs(f.weight - 400), str(f.path)))
        regular = next((f for f in regular if f.weight < BOLD_WEIGHT and f.covers(chars)),
                       None)
        if regular is None:
            continue
        bold_face = None
        if not regular.variable_bold:
            bold_face = next((f for f in sorted(upright, key=lambda f: str(f.path))
                              if f.weight >= BOLD_WEIGHT), None)
        bold = regular.variable_bold or bold_face is not None
        same = family == e["family"] or (face and family.lower() == f"noto sans cjk {face}".lower())
        key = (0 if same else 1, 0 if bold else 1, family)
        if best is None or key < best[0]:
            files = [regular.path] + ([bold_face.path] if bold_face
                                      and bold_face.path != regular.path else [])
            best = (key, SystemFont(family, files, regular.index, bold))
    return best[1] if best else None
