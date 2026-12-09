"""Dependency groups in CACHE/deps/py<X.Y>-<fingerprint>/<group>/ (§11.1, §11.4).

The `pdf`, `pandoc` and `typst` groups: pip install --target (or uv pip install --target
when uv is there) into a temporary folder, renamed, with the `complete` file written last,
under the lock of deps/. The start-up module puts the complete groups at the head of
sys.path, so a PyMuPDF 1.x of the system is never the one imported (§11.3). A package
already importable at the version of the group is used without installing it; without the
pandoc group a pandoc 3.1 or newer of the system does everything but the PDF (§11.3).
"""

import importlib.metadata
import importlib.util
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

from . import lock
from .constants import (DEPENDENCY_GROUPS, INSTALL_PIP_DEBIAN, INSTALL_TIMEOUT_SECONDS,
                        INSTALL_UV_UNIX, INSTALL_UV_WINDOWS, PANDOC_VERSION, PDFPLUMBER_MIN,
                        PYMUPDF_BELOW, PYMUPDF_MIN, PYPANDOC_BINARY_VERSION, PYPDF_MIN,
                        SYSTEM_PANDOC_MIN, TYPST_VERSION, cache_root, skill_dir)
from .output import Stop
from .store import sha256_bytes

NOT_INSTALLED = "not installed"


def requirements_dir() -> Path:
    return skill_dir() / "requirements"


def deps_fingerprint() -> str:
    """Fingerprint of the requirement files together (§11.1)."""
    data = b""
    for path in sorted(requirements_dir().glob("*.txt")):
        data += path.name.encode() + b"\0" + path.read_bytes() + b"\0"
    return sha256_bytes(data)[:12]


def deps_root() -> Path:
    return cache_root() / "deps"


def deps_dir() -> Path:
    v = sys.version_info
    return deps_root() / f"py{v[0]}.{v[1]}-{deps_fingerprint()}"


def deps_lock() -> Path:
    """The lock of deps/, for concurrent installations (§4.6)."""
    return deps_root() / "lock"


def group_dir(group: str) -> Path:
    return deps_dir() / group


def group_complete(group: str) -> bool:
    return (group_dir(group) / "complete").exists()


def activate():
    """Start-up: the complete groups go at the head of sys.path (§11.1)."""
    for group in DEPENDENCY_GROUPS:
        d = group_dir(group)
        if (d / "complete").exists() and str(d) not in sys.path:
            sys.path.insert(0, str(d))


# §11.4: the import check of a complete group, without network
CHECK_IMPORTS = {"pdf": "pymupdf, pymupdf4llm", "typst": "typst, fontTools"}


def group_problem(group: str) -> str | None:
    """None when the group is complete and works; otherwise why not. A complete group gets
    only an import check, without network (§11.4): its pandoc answers with version 3.9,
    its modules import in a separate process."""
    key = ("problem", group)
    if key in _found:
        return _found[key]
    d = group_dir(group)
    if not (d / "complete").exists():
        problem = NOT_INSTALLED
    elif group == "pandoc":
        version = pandoc_version(d / "pypandoc" / "files" / pandoc_exe())
        problem = (None if version == PANDOC_VERSION
                   else f"its pandoc is {version or 'not runnable'}, not {PANDOC_VERSION}")
    else:
        code = f"import sys; sys.path.insert(0, {str(d)!r}); import {CHECK_IMPORTS[group]}"
        try:
            proc = subprocess.run([sys.executable, "-s", "-c", code], capture_output=True,
                                  text=True, timeout=300)
            err = [l for l in proc.stderr.strip().splitlines() if l.strip()]
            problem = (None if proc.returncode == 0
                       else f"it does not import: {err[-1] if err else proc.returncode}")
        except (OSError, subprocess.SubprocessError) as e:
            problem = f"it does not import: {e}"
    _found[key] = problem
    return problem


def group_ready(group: str) -> bool:
    return group_problem(group) is None


class Pandoc(NamedTuple):
    """The pandoc a command uses: the pair pandoc 3.9 of pypandoc-binary 1.17 (the group's
    or a copy already importable), or a pandoc of the system as the fallback (§11.3)."""
    path: Path
    version: str
    system: bool

    def at_least(self, least) -> bool:
        return version_tuple(self.version) >= tuple(least)


_found = {}  # per process: the pandoc --version runs and the import checks


def forget():
    """After an installation: the next questions look again."""
    _found.clear()
    importlib.invalidate_caches()


def pandoc_exe() -> str:
    return "pandoc.exe" if sys.platform.startswith("win") else "pandoc"


def pandoc_version(binary) -> str | None:
    key = ("version", str(binary))
    if key not in _found:
        try:
            out = subprocess.run([str(binary), "--version"], capture_output=True, text=True,
                                 timeout=60).stdout
        except (OSError, subprocess.SubprocessError):
            out = ""
        m = re.match(r"pandoc(?:\.exe)?\s+([0-9.]+)", out)
        _found[key] = m.group(1) if m else None
    return _found[key]


def pypandoc_binary_version():
    return dist_version("pypandoc-binary") or dist_version("pypandoc_binary")


def pair_pandoc() -> Pandoc | None:
    """pandoc 3.9 of pypandoc-binary 1.17: the group's, or a copy already importable with
    that version (§11.3). The group comes first on sys.path (§11.1)."""
    candidates = []
    if group_complete("pandoc"):
        candidates.append(group_dir("pandoc") / "pypandoc" / "files" / pandoc_exe())
    if pypandoc_binary_version() == PYPANDOC_BINARY_VERSION:
        try:
            spec = importlib.util.find_spec("pypandoc")
        except (ImportError, ValueError):
            spec = None
        if spec is not None and spec.origin:
            candidates.append(Path(spec.origin).parent / "files" / pandoc_exe())
    for path in candidates:
        if path.is_file() and pandoc_version(path) == PANDOC_VERSION:
            return Pandoc(path, PANDOC_VERSION, False)
    return None


def system_pandoc():
    """(Pandoc of the system usable as the fallback or None, the version found or None):
    a pandoc on the PATH, at least SYSTEM_PANDOC_MIN (§11.3)."""
    found = shutil.which("pandoc")
    if not found:
        return None, None
    version = pandoc_version(found)
    if version and version_tuple(version) >= SYSTEM_PANDOC_MIN:
        return Pandoc(Path(found), version, True), version
    return None, version


def pandoc(pdf=False) -> Pandoc | None:
    """The pandoc to use: the pair; without it, for anything but the PDF, the pandoc of
    the system (§11.3). None when there is none."""
    key = ("pandoc", pdf)
    if key not in _found:
        found = pair_pandoc()
        if found is None and not pdf:
            found = system_pandoc()[0]
        _found[key] = found
    return _found[key]


def pandoc_group_problem() -> str:
    problem = group_problem("pandoc")
    return ("the pandoc group is not installed" if problem == NOT_INSTALLED
            else f"the pandoc group does not work ({problem})")


def no_pandoc() -> str:
    """Why there is no pandoc here (§3.4)."""
    _usable, version = system_pandoc()
    least = ".".join(map(str, SYSTEM_PANDOC_MIN))
    system = (f"the pandoc on the PATH is {version}, older than {least}" if version
              else f"there is no pandoc {least} or newer on the PATH")
    return f"there is no pandoc here: {pandoc_group_problem()} and {system}"


def pair_missing() -> str:
    """Why the PDF has no pandoc (§10.7, §11.3)."""
    usable, _version = system_pandoc()
    text = (f"the PDF needs pandoc {PANDOC_VERSION} of the pandoc group, a pair with typst "
            f"{TYPST_VERSION}, and {pandoc_group_problem()}")
    if usable:
        text += f" (the pandoc of the system, {usable.version}, is never used for the PDF)"
    return text


NO_PANDOC_NEXT = ("if install pandoc was not tried in this conversation and the user did not "
                  "ask you to install nothing, tell the user in one line, without asking, that "
                  "you install pandoc, run install pandoc -w <the work folder> and then this "
                  "command again; otherwise tell the user in one message that the skill needs "
                  "pandoc (its pandoc group, or a pandoc 3.1 or newer on the PATH) and that "
                  "there is none here, then stop")


def require_pandoc(pdf=False) -> Pandoc:
    found = pandoc(pdf)
    if found is not None:
        return found
    if pdf:
        raise Stop(f"the PDF cannot be produced: {pair_missing()}",
                   "run feasibility again for another format")
    raise Stop(no_pandoc(), NO_PANDOC_NEXT)


def dist_version(name):
    """Version of the distribution `name` first on sys.path, or None."""
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def version_tuple(version):
    out = []
    for part in str(version).split("."):
        digits = re.match(r"\d+", part)
        if not digits:
            break
        out.append(int(digits.group()))
    return tuple(out)


def pymupdf_accepted(version) -> bool:
    """§5.2, §15.3: pymupdf>=2.2,<3; a 1.x is never accepted."""
    return PYMUPDF_MIN <= version_tuple(version) < PYMUPDF_BELOW


def pdf_versions():
    """(pymupdf, pymupdf4llm) importable now, if the skill accepts them: the group's, or a
    copy already on the system with the right versions (§11.3). Otherwise None."""
    mupdf, llm = dist_version("pymupdf"), dist_version("pymupdf4llm")
    if mupdf and llm and pymupdf_accepted(mupdf) and version_tuple(llm) == version_tuple(mupdf):
        return mupdf, llm
    return None


def pdf_ready() -> bool:
    """The pdf group works, or PyMuPDF 2.x is already importable (§11.3)."""
    if group_complete("pdf"):
        return group_ready("pdf")
    return pdf_versions() is not None


def pandoc_ready() -> bool:
    """The pair pandoc 3.9 is here: the group works, or pypandoc-binary 1.17 is already
    importable (§11.3). Otherwise status announces the pandoc group."""
    if group_complete("pandoc"):
        return group_ready("pandoc")
    return pair_pandoc() is not None


def require_pdf():
    """(pymupdf, pymupdf4llm) modules of an accepted version, or a STOP."""
    if pdf_versions() is None:
        found = dist_version("pymupdf")
        extra = (f" (the pymupdf {found} found here is never used)"
                 if found and not pymupdf_accepted(found) else "")
        raise Stop(f"the pdf group is not installed{extra}",
                   "announce the installation in one line, run install pdf, then run this "
                   "command again; if the user asked you not to install anything, run "
                   "extract --reduced instead (the reduced extraction)")
    import pymupdf
    if not pymupdf_accepted(pymupdf.__version__):
        raise Stop(f"the pymupdf imported here is {pymupdf.__version__}, which the skill never "
                   "uses", "run install pdf again, then run this command again")
    import pymupdf4llm
    return pymupdf, pymupdf4llm


def reduced_versions():
    """(pypdf, pdfplumber) importable now at the versions the reduced extraction needs
    (§5.3, §11.3): the group's copies or the ones already on the system. Otherwise None."""
    pypdf, plumber = dist_version("pypdf"), dist_version("pdfplumber")
    if (pypdf and plumber and version_tuple(pypdf) >= PYPDF_MIN
            and version_tuple(plumber) >= PDFPLUMBER_MIN):
        return pypdf, plumber
    return None


def no_pdf_library() -> str:
    """Why the reduced extraction is not possible here (§3.4)."""
    pypdf, plumber = dist_version("pypdf"), dist_version("pdfplumber")
    have = []
    for name, version, least in (("pypdf", pypdf, PYPDF_MIN), ("pdfplumber", plumber,
                                                                 PDFPLUMBER_MIN)):
        need = ".".join(map(str, least))
        have.append(f"{name}>={need} (found {version})" if version else f"{name}>={need}")
    return " and ".join(have) + " do not import here"


def require_reduced():
    """(pypdf, pdfplumber) modules for the reduced extraction, or a STOP before the
    extraction: without the pdf group and without these libraries the skill cannot read a
    PDF (§3.4, §5.3)."""
    if reduced_versions() is not None:
        try:
            import pdfplumber
            import pypdf
            return pypdf, pdfplumber
        except ImportError:
            pass
    raise NoPdfReader(f"the skill cannot read a PDF here: the pdf group is not installed "
                      f"and {no_pdf_library()}", NO_PDF_READER_NEXT)


# §3.4, §5.3: the message says what the user can do, as a question with the generic line
# (ticket 53, F32)
NO_PDF_READER_NEXT = (
    "tell the user in one message that this PDF cannot be read here without the PDF tools "
    "of the skill; if the user had asked you not to install anything, say that it can be "
    "read once they allow the installation, with the size and the license of the pdf group "
    "(the install: line of status), and end with the generic line of every question; if "
    "the installation failed, say so and ask nothing; then stop")


class NoPdfReader(Stop):
    """Neither the pdf group nor pypdf and pdfplumber: no extraction of a PDF (§3.4)."""


def typst_versions():
    """(typst, fontTools) importable now, if typst is the version fixed as a pair with
    pandoc 3.9 (§11.2, §11.3): the group's, or a copy already there. Otherwise None."""
    typst, fonttools = dist_version("typst"), dist_version("fonttools")
    if typst == TYPST_VERSION and fonttools:
        return typst, fonttools
    return None


def typst_missing() -> str:
    """Why the PDF cannot be compiled here (§10.7 point 1)."""
    typst, fonttools = dist_version("typst"), dist_version("fonttools")
    if typst and typst != TYPST_VERSION:
        return (f"the typst found here is {typst}, and the PDF needs typst {TYPST_VERSION} "
                "(a pair with pandoc 3.9)")
    if typst and not fonttools:
        return "fontTools does not import here"
    return "the typst group is not installed"


def require_typst():
    """The typst module of the version fixed as a pair with pandoc 3.9 and the pandoc of
    the group: the PDF never uses the pandoc of the system (§10.7, §11.3)."""
    if typst_versions() is None:
        raise Stop(f"the PDF cannot be produced: {typst_missing()}",
                   "run feasibility again for another format")
    require_pandoc(pdf=True)
    import typst
    return typst


def announcement(group: str) -> str:
    info = DEPENDENCY_GROUPS[group]
    return f"{group} group, {info['size']} ({info['license']}), in {deps_dir()}"


# §11.5: how the groups are installed, and the one command when nothing can install them

class NoInstaller(Stop):
    """Neither pip nor uv: nothing can install a group (§11.5)."""

    def __init__(self):
        self.command = remedy_command()
        super().__init__(f"neither pip nor uv is available for this Python "
                         f"({sys.executable}), so the skill cannot install its tools",
                         f"tell the user in one message what is missing and the one command "
                         f"that fixes it: {self.command}; then stop")


def debian_like(os_release=Path("/etc/os-release")) -> bool:
    """Debian, Ubuntu and their derivatives, from ID and ID_LIKE of os-release."""
    try:
        text = os_release.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    names = set()
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key.strip() in ("ID", "ID_LIKE"):
            names.update(value.strip().strip("\"'").lower().split())
    return bool(names & {"debian", "ubuntu"})


def remedy_command() -> str:
    """§11.5: python3-pip on Debian and Ubuntu, otherwise the official installer of uv."""
    if sys.platform.startswith("win"):
        return INSTALL_UV_WINDOWS
    if sys.platform.startswith("linux") and debian_like():
        return INSTALL_PIP_DEBIAN
    return INSTALL_UV_UNIX


def installer():
    """('uv', path) when uv is on the PATH, ('pip', None) when pip runs for this Python,
    otherwise None (§11.1)."""
    key = ("installer",)
    if key not in _found:
        uv = shutil.which("uv")
        if uv:
            _found[key] = ("uv", uv)
        else:
            try:
                ok = subprocess.run([sys.executable, "-m", "pip", "--version"],
                                    capture_output=True, timeout=120).returncode == 0
            except (OSError, subprocess.SubprocessError):
                ok = False
            _found[key] = ("pip", None) if ok else None
    return _found[key]


def install_command(tool, target: Path, requirements: Path):
    name, path = tool
    if name == "uv":
        # the wheels of the Python of the system, never another interpreter of uv (§11.1)
        return [path, "pip", "install", "--python", sys.executable, "--target", str(target),
                "--no-progress", "-r", str(requirements)]
    return [sys.executable, "-m", "pip", "install", "--target", str(target), "--no-input",
            "--disable-pip-version-check", "--quiet", "-r", str(requirements)]


# §11.4: the error in a short message
DISK_FULL = ("no space left on device", "errno 28", "os error 28", "disk quota exceeded")
NO_NETWORK = ("temporary failure in name resolution", "name or service not known",
              "nodename nor servname", "network is unreachable", "no route to host",
              "getaddrinfo failed", "failed to lookup address", "dns error",
              "no address associated with hostname")
PYPI_UNREACHABLE = ("connection refused", "connecttimeout", "connect timeout", "timed out",
                    "proxyerror", "proxy error", "sslerror", "certificate verify failed",
                    "certificate_verify_failed", "max retries exceeded", "failed to fetch",
                    "connection reset", "remotedisconnected", "502 ", "503 ", "504 ")
NO_WHEEL = ("no matching distribution found", "could not find a version that satisfies",
            "no wheels with a matching", "has no wheels", "not found in the package registry",
            "no solution found when resolving", "requires-python", "requires a different python")


def install_error(output: str) -> str:
    """Spazio esaurito, rete assente, PyPI irraggiungibile, nessuna ruota per la
    piattaforma (§11.4); otherwise the last line of the installer."""
    low = output.lower()
    if any(k in low for k in DISK_FULL):
        return f"no space left on the disk of {deps_root()}"
    if any(k in low for k in NO_NETWORK):
        return "no network (the name of the package index cannot be resolved)"
    if any(k in low for k in PYPI_UNREACHABLE):
        return "PyPI cannot be reached (the connection failed or timed out)"
    if any(k in low for k in NO_WHEEL):
        v = sys.version_info
        return (f"no package for this platform ({platform.system()} {platform.machine()}, "
                f"Python {v[0]}.{v[1]})")
    lines = [l.strip() for l in output.strip().splitlines() if l.strip()]
    return lines[-1] if lines else "the installer failed without a message"


def preinstalled(group: str) -> str | None:
    """§11.3: the packages of the group already importable at the versions of the group:
    the group is not installed, and the installed: line says so."""
    if group == "pdf":
        found = pdf_versions()
        if found:
            return f"pymupdf {found[0]} and pymupdf4llm {found[1]} are already importable"
    elif group == "pandoc":
        found = pair_pandoc()
        if found:
            return (f"pypandoc-binary {PYPANDOC_BINARY_VERSION} (pandoc {found.version}) is "
                    "already importable")
    elif group == "typst":
        found = typst_versions()
        if found:
            return f"typst {found[0]} and fontTools {found[1]} are already importable"
    return None


def _drop_from_path(folder: Path):
    while str(folder) in sys.path:
        sys.path.remove(str(folder))
    forget()


def rotate():
    """§11.4: once a new py<X.Y>-<fingerprint> is complete, the older ones of the same
    Python version are deleted."""
    v = sys.version_info
    current = deps_dir().name
    pattern = re.compile(rf"py{v[0]}\.{v[1]}-[0-9a-f]+")
    removed = []
    for entry in deps_root().iterdir():
        if entry.name == current or not pattern.fullmatch(entry.name):
            continue
        if entry.is_symlink() or not entry.is_dir():
            entry.unlink()
        else:
            shutil.rmtree(entry, ignore_errors=True)
        removed.append(entry.name)
    return removed


class Locked(Stop):
    """Another conversation is installing: a recent lock of deps/ (§4.6)."""


LOCK_NEXT = ("if an install of this conversation was interrupted (for example by the timeout "
             "of your shell tool), run the same command again with --takeover; otherwise tell "
             "the user in one line that another conversation is installing the tools of the "
             "skill and stop: they can run the skill again in a few minutes")


def install(group: str, takeover=False) -> dict:
    """Install a group once (§11.4). Returns facts for the output."""
    if group not in DEPENDENCY_GROUPS:
        raise Stop(f"unknown dependency group {group}", "use one of: " + ", ".join(DEPENDENCY_GROUPS))
    target = group_dir(group)
    if (target / "complete").exists():
        problem = group_problem(group)
        if problem is None:
            return {"installed": "already complete (import check only)"}
        # a complete group that does not work: installed again, and meanwhile never used
        _drop_from_path(target)
        reinstall = f"again: the complete group did not work ({problem})"
    else:
        reinstall = None
    found = preinstalled(group)
    if found:
        return {"installed": f"no: {found} (§11.3)"}
    tool = installer()
    if tool is None:
        raise NoInstaller()
    deps_root().mkdir(parents=True, exist_ok=True)
    if lock.recent(deps_lock()) and not takeover:
        raise Locked(lock.stop_reason("the tools of the skill (deps/)", deps_lock()),
                     LOCK_NEXT)
    lock.write(deps_lock())
    try:
        _install_into(group, tool, target)
    finally:
        lock.release(deps_lock())  # after an installation done or failed (§4.6)
    rotated = rotate()
    return {"installed": "yes" + (f", {reinstall}" if reinstall else ""), "with": tool[0],
            "rotated": rotated}


def _install_into(group, tool, target):
    req = requirements_dir() / DEPENDENCY_GROUPS[group]["requirements"]
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f".{group}.tmp-{os.getpid()}"
    shutil.rmtree(tmp, ignore_errors=True)
    if target.exists():
        shutil.rmtree(target)  # a group without `complete` is an interrupted install
    try:
        proc = subprocess.run(install_command(tool, tmp, req), capture_output=True, text=True,
                              timeout=INSTALL_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        shutil.rmtree(tmp, ignore_errors=True)
        raise Stop(f"installing the {group} group took more than "
                   f"{INSTALL_TIMEOUT_SECONDS // 60} minutes", "tell the user and stop")
    except OSError as e:
        shutil.rmtree(tmp, ignore_errors=True)
        raise Stop(f"installing the {group} group failed: cannot run {tool[0]}: {e}",
                   "tell the user and stop")
    if proc.returncode != 0:
        shutil.rmtree(tmp, ignore_errors=True)
        output = (proc.stderr or "") + "\n" + (proc.stdout or "")
        reason = install_error(output)
        if "no module named pip" in output.lower():
            reason = "pip is not available for this Python"
        raise Stop(f"installing the {group} group failed: {reason}", "tell the user and stop")
    try:
        os.replace(tmp, target)
    except OSError:
        if not (target / "complete").exists():  # another install (--takeover) finished first
            raise
        shutil.rmtree(tmp, ignore_errors=True)
    (target / "complete").write_text("complete\n", encoding="utf-8")
    # usable at once by this same process, as the start-up module would do (§11.1)
    sys.path.insert(0, str(target))
    forget()
