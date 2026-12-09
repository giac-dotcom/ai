"""The fonts that the PDF downloads (§10.8): the closed list of data/fonts.json and the
cache CACHE/fonts/<file>.

Two sources, in order: the file of google/fonts at the pinned commit on GitHub, then the
PyPI wheel with the same file, fetched with `pip download --no-deps --only-binary :all:`.
Of the wheel only the font is read, with zipfile: the wheel never goes on sys.path and no
code of it runs. A file is accepted only if its sha256 is the one of the list, from
either source, so a third-party package cannot replace the font. Written to a temporary
file, checked, then renamed: the sha256 stands for the `complete` file, and there is no
lock. In a run the downloads take at most FONT_DOWNLOAD_SECONDS, and each source is
tried once: a source that failed on the network is not tried again for the next font.
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from functools import lru_cache
from pathlib import Path

from .constants import FONT_DOWNLOAD_SECONDS, cache_root, skill_dir

# for the tests only: another base for the files of google/fonts (a file:// folder, or a
# server that does not answer), in place of raw.githubusercontent.com at the commit
URL_OVERRIDE = "DOCUMENT_TRANSLATOR_FONTS_URL"
CHUNK = 1 << 16


@lru_cache(maxsize=None)
def catalog():
    return json.loads((skill_dir() / "data" / "fonts.json").read_text(encoding="utf-8"))


def entries():
    return catalog()["fonts"]


def entry(fid):
    return next(e for e in entries() if e["id"] == fid)


def license_name():
    return catalog()["license"]


def cache_dir() -> Path:
    return cache_root() / "fonts"


def size_text(size):
    return f"{size / 1_000_000:.1f} MB"


def github_url(e):
    base = os.environ.get(URL_OVERRIDE)
    path = urllib.parse.quote(e["path"])
    if base:
        return base.rstrip("/") + "/" + path
    return catalog()["github"].format(commit=catalog()["commit"], path=path)


_verified = {}


def sha256_file(path: Path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def cached(e):
    """The file of the font in the cache, if there and with its sha256."""
    path = cache_dir() / e["file"]
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key not in _verified:
        _verified[key] = st.st_size == e["size"] and sha256_file(path) == e["sha256"]
    return path if _verified[key] else None


class SourceFailed(Exception):
    """The source cannot be reached: it is not tried again in this run."""


class Refused(Exception):
    """The source gave a file that is not the font of the list."""


class Fetcher:
    """The downloads of one run: one deadline, one attempt for each source."""

    def __init__(self, seconds=FONT_DOWNLOAD_SECONDS):
        self.deadline = time.monotonic() + seconds
        self.dead = {}  # source → why it failed

    def remaining(self):
        return self.deadline - time.monotonic()

    def fetch(self, e):
        """(path, source, errors): the font in the cache, from the first source that
        gives the right file; path None when none does."""
        path = cached(e)
        if path:
            return path, "cache", []
        errors = []
        sources = [("GitHub", self._github)]
        if e.get("wheel"):
            sources.append(("PyPI", self._pypi))
        for name, method in sources:
            if name in self.dead:
                errors.append(f"{name}: not tried again in this run ({self.dead[name]})")
                continue
            if self.remaining() <= 0:
                errors.append(f"{name}: the {FONT_DOWNLOAD_SECONDS // 60} minutes for the "
                              "downloads of the fonts are over")
                continue
            try:
                return method(e), name, errors
            except SourceFailed as err:
                self.dead[name] = str(err)
                errors.append(f"{name}: {err}")
            except Refused as err:
                errors.append(f"{name}: {err}")
        return None, None, errors

    # -- the two sources

    def _target(self, e):
        folder = cache_dir()
        folder.mkdir(parents=True, exist_ok=True)
        return folder / e["file"]

    def _accept(self, e, tmp: Path, digest):
        if digest != e["sha256"]:
            tmp.unlink(missing_ok=True)
            raise Refused(f"the file is not the font of the list (sha256 {digest[:12]}…, "
                          f"expected {e['sha256'][:12]}…): refused")
        target = self._target(e)
        os.replace(tmp, target)
        return target

    def _github(self, e):
        target = self._target(e)
        tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        h = hashlib.sha256()
        size = 0
        try:
            with urllib.request.urlopen(github_url(e),
                                        timeout=max(1, min(60, self.remaining()))) as r, \
                    open(tmp, "wb") as out:
                while True:
                    if self.remaining() <= 0:
                        raise SourceFailed(f"the {FONT_DOWNLOAD_SECONDS // 60} minutes for "
                                           "the downloads of the fonts are over")
                    block = r.read(CHUNK)
                    if not block:
                        break
                    size += len(block)
                    if size > e["size"]:
                        out.close()
                        tmp.unlink(missing_ok=True)
                        raise Refused("the file is larger than the font of the list: refused")
                    h.update(block)
                    out.write(block)
        except urllib.error.HTTPError as err:
            tmp.unlink(missing_ok=True)
            raise Refused(f"HTTP {err.code}") from None
        except (urllib.error.URLError, OSError, ValueError) as err:
            tmp.unlink(missing_ok=True)
            raise SourceFailed(str(getattr(err, "reason", err))) from None
        return self._accept(e, tmp, h.hexdigest())

    def _pypi(self, e):
        wheel = e["wheel"]
        with tempfile.TemporaryDirectory(prefix="dt-wheel-") as folder:
            cmd = [sys.executable, "-m", "pip", "download",
                   f"{wheel['package']}=={wheel['version']}", "--no-deps", "--only-binary",
                   ":all:", "--no-input", "--disable-pip-version-check", "--quiet",
                   "--retries", "0", "--timeout", "60", "-d", folder]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True,
                                      timeout=max(1, self.remaining()))
            except subprocess.TimeoutExpired:
                raise SourceFailed(f"pip download did not finish in the "
                                   f"{FONT_DOWNLOAD_SECONDS // 60} minutes") from None
            except OSError as err:
                raise SourceFailed(f"cannot run pip: {err}") from None
            if proc.returncode != 0:
                lines = [l for l in (proc.stderr or proc.stdout).splitlines() if l.strip()]
                tail = lines[-1].strip() if lines else f"pip exited with {proc.returncode}"
                if "No module named pip" in (proc.stderr or ""):
                    tail = "pip is not available for this Python"
                raise SourceFailed(tail)
            wheels = sorted(Path(folder).glob("*.whl"))
            if not wheels:
                raise Refused("pip download gave no wheel")
            target = self._target(e)
            tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
            try:
                with zipfile.ZipFile(wheels[0]) as z:
                    info = z.getinfo(wheel["member"])
                    if info.file_size != e["size"]:
                        raise Refused("the font in the wheel has another size: refused")
                    h = hashlib.sha256()
                    with z.open(info) as src, open(tmp, "wb") as out:
                        for block in iter(lambda: src.read(CHUNK), b""):
                            h.update(block)
                            out.write(block)
            except KeyError:
                raise Refused(f"the wheel has no {wheel['member']}") from None
            except (zipfile.BadZipFile, OSError) as err:
                tmp.unlink(missing_ok=True)
                raise Refused(f"the wheel cannot be read: {err}") from None
            except Refused:
                tmp.unlink(missing_ok=True)
                raise
        return self._accept(e, tmp, h.hexdigest())
