"""Builds the ZIP of a release of the skill and runs its checks (spec §14.3, §15.1).

    python3 tools/build_skill_zip.py --tag v1.0.0 [--skill-dir DIR] [--out DIR]

The same script runs locally before a tag is pushed and in the GitHub Action of the
public repository (§14.1), which passes the pushed tag. It is not a file of the skill.

It writes `<out>/<name>-<version>.zip` (default `<out>`: `dist/` next to the folder of the
skill), with the folder of the skill at the root of the archive (§14.2), and checks:

1. `name` in the frontmatter of SKILL.md equals the name of the folder and contains
   neither "claude" nor "anthropic" (in any case);
2. `metadata.version` equals the tag without its leading "v" (the tag is vX.Y.Z, §14.4);
3. the ZIP is under 30 MB, counted as 30,000,000 bytes (`ZIP_MAX_BYTES`);
4. no binary file in the folder of the skill: every file is UTF-8 text without control
   characters other than tab, line feed, carriage return and form feed;
5. SKILL.md fits in 5,000 tokens (`SKILL_MD_MAX_TOKENS`, §13.2), counted as below.

Python's own by-products, `__pycache__/` folders and `*.pyc` files (the patterns of
`.gitignore`), are left out of the ZIP and of check 4: running the skill writes them.

Every check runs, each failed one prints its reason, and then the script exits with 1
without leaving a ZIP behind; with every check passed it exits with 0. The limits are
read from `scripts/dt/constants.py` of the folder that is checked (spec §15).

How the tokens of SKILL.md are counted. No tokenizer of the models is available offline,
so the count is a fixed rule that, on a whole file of English Markdown, counts more
tokens than a model tokenizer does (about 2.9 characters per token on SKILL.md, against
3.5-4); a single rare word can still count fewer:
  - every run of ASCII letters counts one token per 4 letters, rounded up ("the" 1,
    "translation" 3);
  - every other character that is not a space or a tab counts one token: digits,
    punctuation, symbols, letters outside ASCII, line breaks;
  - spaces and tabs count nothing.
The same text always gives the same count.
"""

import argparse
import importlib.util
import math
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path

FORBIDDEN_IN_NAME = ("claude", "anthropic")
TAG = re.compile(r"v(\d+\.\d+\.\d+)")
SKIPPED_DIRS = {"__pycache__"}
SKIPPED_SUFFIXES = {".pyc"}
ALLOWED_CONTROLS = {"\t", "\n", "\r", "\f"}
# a fixed date for every entry, so that the same folder always gives the same ZIP
ZIP_DATE = (1980, 1, 1, 0, 0, 0)


def default_skill_dir():
    here = Path(__file__).resolve().parent
    for base in (here, here.parent):
        for rel in ("skills/document-translator", "document-translator"):
            if (base / rel / "SKILL.md").is_file():
                return base / rel
    return None


def load_constants(skill_dir):
    """scripts/dt/constants.py of the checked folder, loaded alone and without writing a
    .pyc into the folder."""
    path = skill_dir / "scripts" / "dt" / "constants.py"
    spec = importlib.util.spec_from_file_location("_dt_constants", path)
    module = importlib.util.module_from_spec(spec)
    saved = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = saved
    return module


def frontmatter(text):
    """The fields of the YAML frontmatter of SKILL.md, for its simple form: `key: value`
    lines, and one level of `key: value` lines under `metadata:`. None if missing."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return None
    fields, parent = {}, None
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"(\s*)([A-Za-z0-9_-]+):\s*(.*)$", line)
        if not m:
            continue
        indent, key, value = m.groups()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if not indent:
            fields[key] = value if value else {}
            parent = key if not value else None
        elif parent is not None:
            fields[parent][key] = value
    return fields


def count_tokens(text):
    """The token count of the module docstring: pessimistic, offline and repeatable."""
    tokens = 0
    for piece in re.finditer(r"[A-Za-z]+|[^ \t]", text):
        word = piece.group()
        tokens += math.ceil(len(word) / 4) if word[0].isascii() and word.isalpha() else 1
    return tokens


def skill_files(skill_dir):
    files = []
    for path in sorted(skill_dir.rglob("*")):
        rel = path.relative_to(skill_dir)
        if any(part in SKIPPED_DIRS for part in rel.parts) or path.suffix in SKIPPED_SUFFIXES:
            continue
        if path.is_file():
            files.append(rel)
    return files


def binary_reason(path):
    """Why a file is not text, or None."""
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        return f"not UTF-8 text (byte {e.start})"
    for i, ch in enumerate(text):
        if (ord(ch) < 32 or ord(ch) == 127) and ch not in ALLOWED_CONTROLS:
            return f"control character U+{ord(ch):04X} at character {i}"
    return None


def build_zip(skill_dir, files, target):
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel in files:
            info = zipfile.ZipInfo(f"{skill_dir.name}/{rel.as_posix()}", ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            z.writestr(info, (skill_dir / rel).read_bytes(), compresslevel=9)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the ZIP of a release of the skill and "
                                             "run its checks (spec §14.3).")
    ap.add_argument("--tag", required=True, help="the release tag, vX.Y.Z")
    ap.add_argument("--skill-dir", type=Path, help="the folder of the skill (default: "
                    "skills/document-translator or document-translator next to this script "
                    "or one folder up)")
    ap.add_argument("--out", type=Path, help="where the ZIP goes (default: dist/ next to "
                                             "the folder of the skill)")
    args = ap.parse_args(argv)

    skill_dir = args.skill_dir or default_skill_dir()
    if skill_dir is None or not (skill_dir / "SKILL.md").is_file():
        ap.error("no folder of the skill with a SKILL.md: give it with --skill-dir")
    skill_dir = skill_dir.resolve()
    out_dir = (args.out or skill_dir.parent / "dist").resolve()
    if out_dir == skill_dir or skill_dir in out_dir.parents:
        ap.error("--out must be outside the folder of the skill")
    constants = load_constants(skill_dir)

    results = []  # (number, label, ok, detail)
    skill_md = (skill_dir / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    fields = frontmatter(skill_md) or {}

    # 1. name
    name = fields.get("name")
    if not isinstance(name, str) or not name:
        results.append((1, "name", False, "SKILL.md has no `name` in its frontmatter"))
    elif name != skill_dir.name:
        results.append((1, "name", False, f"`name` is {name!r}, the folder is "
                                          f"{skill_dir.name!r}: they must be the same"))
    elif any(w in name.lower() for w in FORBIDDEN_IN_NAME):
        results.append((1, "name", False, f"`name` {name!r} contains \"claude\" or "
                                          "\"anthropic\", which a skill name cannot"))
    else:
        results.append((1, "name", True, name))

    # 2. version
    m = TAG.fullmatch(args.tag)
    metadata = fields.get("metadata")
    version = metadata.get("version") if isinstance(metadata, dict) else None
    if not m:
        results.append((2, "version", False, f"the tag {args.tag!r} is not vX.Y.Z"))
    elif not version:
        results.append((2, "version", False, "SKILL.md has no `metadata.version`"))
    elif version != m.group(1):
        results.append((2, "version", False, f"`metadata.version` is {version}, the tag "
                                             f"{args.tag} asks for {m.group(1)}"))
    else:
        results.append((2, "version", True, f"{version} = {args.tag}"))
    zip_version = m.group(1) if m else (version or "unknown")

    # 4. text files (before the ZIP, which holds the same files)
    files = skill_files(skill_dir)
    binaries = [(rel, why) for rel in files if (why := binary_reason(skill_dir / rel))]
    if binaries:
        results.append((4, "text files", False, "binary files in the folder of the skill: " +
                        "; ".join(f"{rel.as_posix()} ({why})" for rel, why in binaries)))
    else:
        results.append((4, "text files", True, f"{len(files)} files, all text"))

    # 5. tokens of SKILL.md
    tokens, limit = count_tokens(skill_md), constants.SKILL_MD_MAX_TOKENS
    if tokens > limit:
        results.append((5, "SKILL.md tokens", False, f"{tokens:,} tokens counted, more than "
                                                     f"{limit:,}"))
    else:
        results.append((5, "SKILL.md tokens", True, f"{tokens:,} counted, limit {limit:,}"))

    # 3. size of the ZIP, built in a temporary file next to its place
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{skill_dir.name}-{zip_version}.zip"
    fd, tmp = tempfile.mkstemp(prefix=".building-", suffix=".zip", dir=out_dir)
    os.close(fd)
    tmp = Path(tmp)
    try:
        build_zip(skill_dir, files, tmp)
        size, max_bytes = tmp.stat().st_size, constants.ZIP_MAX_BYTES
        if size >= max_bytes:
            results.append((3, "ZIP size", False, f"{size:,} bytes, not under {max_bytes:,}"))
        else:
            results.append((3, "ZIP size", True, f"{size:,} bytes, under {max_bytes:,}"))
        failed = [r for r in results if not r[2]]
        for number, label, ok, detail in sorted(results):
            print(f"check {number} ({label}): {'ok' if ok else 'FAILED'}: {detail}")
        if failed:
            print(f"FAILED: {len(failed)} of {len(results)} checks; no ZIP written")
            return 1
        os.replace(tmp, target)
        print(f"zip: {target}")
        return 0
    finally:
        tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
