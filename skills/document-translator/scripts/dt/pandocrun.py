"""Running pandoc: the pandoc of the dependency group, or the pandoc of the system as the
fallback (§11.3), never for the PDF."""

import subprocess

from .constants import PANDOC_SYNTAX_HIGHLIGHTING
from .deps import require_pandoc
from .output import Stop


def no_highlighting():
    """The option that turns syntax highlighting off, in the spelling of this pandoc."""
    if require_pandoc().at_least(PANDOC_SYNTAX_HIGHLIGHTING):
        return "--syntax-highlighting=none"
    return "--no-highlight"


def run(args, cwd=None, timeout=600, binary_output=False, pdf=False):
    """stdout of pandoc: text, or bytes with binary_output (a data file of pandoc). With
    pdf, only the pandoc of the pair with typst (§10.7, §11.3)."""
    binary = require_pandoc(pdf=pdf).path
    text = {} if binary_output else {"text": True, "encoding": "utf-8"}
    try:
        proc = subprocess.run([str(binary)] + [str(a) for a in args], cwd=cwd,
                              capture_output=True, timeout=timeout, **text)
    except subprocess.TimeoutExpired:
        raise Stop("pandoc did not finish in time", "tell the user and stop")
    if proc.returncode != 0:
        stderr = proc.stderr or ""
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", "replace")
        err = [l.strip() for l in stderr.splitlines() if l.strip()]
        raise Stop(f"pandoc failed: {' / '.join(err[:2]) if err else proc.returncode}",
                   "tell the user and stop")
    return proc.stdout


def stringify(value):
    """Plain text of a pandoc JSON metadata value."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(stringify(v) for v in value)
    if not isinstance(value, dict):
        return str(value)
    t, c = value.get("t"), value.get("c")
    if t in ("Space", "SoftBreak", "LineBreak"):
        return " "
    if t == "Str" or t == "MetaString":
        return c
    if t == "MetaBool":
        return "true" if c else "false"
    if t == "MetaList":
        return ", ".join(stringify(v) for v in c)
    if t in ("Code", "Math", "RawInline"):
        return c[1]
    if t in ("Link", "Image", "Span", "Quoted", "Cite"):
        inner = stringify(c[1] if t != "Cite" else c[1])
        if t == "Quoted":
            return "“" + stringify(c[1]) + "”"
        return inner
    if t == "MetaMap":
        return ""
    if isinstance(c, list):
        return stringify(c)
    return ""
