"""The PDF result (§10.4, §10.5, §10.7, §10.8): pandoc writes VAR/result.typ with
templates/pdf.typ and the filters, typst.compile() writes the PDF, always with
ignore_system_fonts=True and the pandoc of the group (never the pandoc of the system)."""

import re
from pathlib import Path

from . import deps, fontfiles, fonts, pandocrun
from .constants import (ADMONITION_CLASSES, CJK_LANGUAGES, PDF_BODY_SIZE, PDF_CODE_FONT,
                        PDF_FALLBACK_FORMATS, PDF_MARGIN, TOC_MAX_LEVEL, TYPST_PAPER,
                        skill_dir)
from .htmltree import parse
from .store import write_text_atomic

# §10.7 point 3: the test document of one page, in English (the phrases of the variant
# may not be written yet); one sentence of each script needed is added
TEST_DOCUMENT = """<!DOCTYPE html>
<html lang="{lang}"><head><meta charset="utf-8"><title>Feasibility test</title></head>
<body>
<section id="t01">
<h1 id="t01-title">Feasibility test</h1>
<p>A paragraph with a note<span class="footnote">The note of the test.</span> and a
<a href="#t01-table">link to the table</a>.</p>
<div class="note"><p>An admonition of the test.</p></div>
<table id="t01-table"><tr><th>Key</th><th>Value</th></tr><tr><td>a</td><td>1</td></tr></table>
<p><span class="math display">P = 1 - (1 - 1/n)^k</span></p>
<pre><code>print("code")</code></pre>
{samples}
</section>
</body></html>
"""

LOCATION_RE = re.compile(r"┌─ (\S+?):(\d+):(\d+)")
CHAPTER_MARK_RE = re.compile(r"^\s*// dt-chapter (\S+)\s*$")


def typst_args(paper, lang, font_list, toc, cover=None):
    """The arguments of the pandoc run that writes result.typ (§10.4), after the common
    ones of render.pandoc_args."""
    templates = skill_dir() / "templates"
    args = ["-s", "--template", templates / "pdf.typ",
            "--lua-filter", templates / "filters" / "typst.lua",
            "-V", f"dt-paper={TYPST_PAPER[paper or 'a4']}", "-V", f"dt-margin={PDF_MARGIN}",
            "-V", f"dt-fontsize={PDF_BODY_SIZE}", "-V", f"dt-codefont={PDF_CODE_FONT}"]
    for font in font_list:
        args += ["-V", f"dt-font={font}"]
    if (lang or "").split("-")[0] in CJK_LANGUAGES:
        args += ["-V", "dt-script=hani"]  # Typst #7396 (§10.4)
    if toc:
        args += ["--toc", f"--toc-depth={TOC_MAX_LEVEL}"]
    if cover:
        args += ["-V", f"dt-cover=/{cover}"]  # from the root, the work folder
    return args


def chapter_at(typ_text, line):
    """The chapter of a line of result.typ: the last '// dt-chapter' mark before it; None
    before the first one (title page, table of contents)."""
    found = None
    for k, text in enumerate(typ_text.splitlines(), 1):
        if k > line:
            break
        m = CHAPTER_MARK_RE.match(text)
        if m:
            found = m.group(1)
    return found


def error_location(error, typ_path: Path):
    """(line, message) of a compilation error: the first location in result.typ."""
    message = (getattr(error, "message", None) or str(error)).strip().splitlines()[0]
    diagnostic = getattr(error, "diagnostic", "") or ""
    for path, line, _col in LOCATION_RE.findall(diagnostic):
        if Path(path).name == typ_path.name:
            return int(line), message
    return None, message


LINK_RE = re.compile(r'#link\((?:<([^>\s]+)>|label\("((?:[^"\\]|\\.)*)"\))\)')
LABEL_RE = re.compile(r'(?<!#link\()<([\w.:-]+)>|(?<!#link\()label\("((?:[^"\\]|\\.)*)"\)')


def missing_labels(typ_text):
    """The labels that links point to and nothing carries (typst.lua unwraps them: this
    is the last check before Typst, where one would stop the compilation, §9.6)."""
    body = typ_text.split("\n// dt-chapter ", 1)
    text = "// dt-chapter " + body[1] if len(body) == 2 else typ_text
    targets = {a or b for a, b in LINK_RE.findall(text)}
    defined = {a or b for a, b in LABEL_RE.findall(text)}
    return sorted(targets - defined)


class CompileError(Exception):
    def __init__(self, message, line=None, chapter=None):
        super().__init__(message)
        self.message, self.line, self.chapter = message, line, chapter


def compile_typ(typ_path: Path, root: Path, font_paths=()) -> bytes:
    """The PDF of result.typ; CompileError with the line and its chapter (§10.5).
    font_paths: the temporary folder of fonts.typst_font_dir, the only fonts Typst sees
    besides its own."""
    typst = deps.require_typst()
    text = typ_path.read_text(encoding="utf-8")
    missing = missing_labels(text)
    if missing:
        line = next((k for k, l in enumerate(text.splitlines(), 1) if missing[0] in l), None)
        raise CompileError(f"label <{missing[0]}> does not exist", line,
                           chapter_at(text, line) if line else None)
    try:
        return typst.compile(str(typ_path), root=str(root), font_paths=list(font_paths),
                             ignore_system_fonts=True, format="pdf")
    except typst.TypstError as e:
        line, message = error_location(e, typ_path)
        raise CompileError(message, line, chapter_at(text, line) if line else None)


def feasibility(wf, var, st, root):
    """§10.7 for the PDF: typst and the pandoc of the group, the scripts and their fonts
    (downloaded now, or a font of the system), a test document compiled with the real
    template, the coverage of the fonts on the text of the confirmed chapters (and on the
    processed text of a completed variant) and on the test sentences. Writes the outcome
    in the state of the variant, read by confirm-plan, generate and assemble."""
    out = {"producible": False, "reasons": [], "scripts": [], "fonts": [], "uncovered": {},
           "test_pdf": None, "downloads": [], "failures": [], "system": [], "missing": [],
           "record": {}}
    if deps.typst_versions() is None:
        out["reasons"].append(deps.typst_missing())
        out["typst_missing"] = True
        return _record(var, st, out)
    if deps.pandoc(pdf=True) is None:
        # §11.3: the PDF only with the pandoc of the pair, never the pandoc of the system
        out["reasons"].append(deps.pair_missing())
        return _record(var, st, out)
    texts = confirmed_texts(wf, var, root)
    fetcher = fontfiles.Fetcher()
    plan = fonts.plan(texts, st["lang"], root.get("source_lang"), fetcher)
    _plan_lines(out, plan)
    if not plan.producible:
        out["reasons"] += fonts.describe_unavailable(plan)
        return _record(var, st, out)
    samples = {s: fonts.SAMPLES[s] for s in plan.scripts
               if s in fonts.SAMPLES and s in plan.choices}
    folder = var.path / "feasibility"
    folder.mkdir(exist_ok=True)
    html = folder / "test.html"
    write_text_atomic(html, TEST_DOCUMENT.format(lang=st["lang"], samples="\n".join(
        f'<p lang="{st["lang"]}"><strong>{text}</strong> {text}</p>'
        for text in samples.values())))
    # the coverage also on the test sentences, with the fonts just chosen
    texts["test"] = " ".join(samples.values())
    plan = fonts.plan(texts, st["lang"], root.get("source_lang"), recorded=plan.record())
    _plan_lines(out, plan)
    filters = skill_dir() / "templates" / "filters"
    args = [html, "-f", "html", "-t", "typst", "--lua-filter", filters / "common.lua",
            *typst_args(st.get("paper"), st["lang"], plan.families(), toc=True),
            "-M", "title=Feasibility test", "-M", f"lang={st['lang']}",
            "-M", "toc-title=Contents", "-M", "description=Feasibility test of the PDF"]
    for cls in ADMONITION_CLASSES:
        args += ["-M", f"dt-admonition-{cls}={cls.capitalize()}"]
    typ = folder / "test.typ"
    write_text_atomic(typ, pandocrun.run(args, cwd=folder, pdf=True))
    try:
        with fonts.typst_font_dir(plan) as font_paths:
            data = compile_typ(typ, wf.path, font_paths)
    except CompileError as e:
        out["reasons"].append(f"the test document does not compile: {e.message}")
        return _record(var, st, out)
    pdf = folder / "test.pdf"
    pdf.write_bytes(data)
    out["test_pdf"] = str(pdf)
    out["uncovered"] = plan.uncovered
    out["producible"] = True
    return _record(var, st, out)


def _plan_lines(out, plan):
    """What feasibility prints of the fonts; the downloads of both passes add up."""
    out["scripts"] = list(plan.scripts)
    out["fonts"] = plan.families() + [PDF_CODE_FONT]
    for item in plan.downloads:
        line = fonts.describe_download(*item)
        if line not in out["downloads"]:
            out["downloads"].append(line)
    for item in plan.failures:
        line = fonts.describe_failure(*item)
        if line not in out["failures"]:
            out["failures"].append(line)
    out["system"] = fonts.describe_system(plan)
    out["missing"] = fonts.describe_missing(plan)
    out["record"] = plan.record()


def _record(var, st, out):
    st.setdefault("feasibility", {})["pdf"] = {
        "producible": out["producible"], "reasons": out["reasons"],
        "uncovered": out["uncovered"], "fonts": out["record"],
        "warnings": out["system"] + out["missing"]}
    var.save_state(st)
    out["proposed"] = list(PDF_FALLBACK_FORMATS)
    return out


def confirmed_texts(wf, var, root):
    """§10.8: the text of the confirmed chapters; for a completed variant ("make it again
    as a PDF") also the processed text, from assembled.html."""
    from .execute import chapter_ids
    texts = {}
    for cid in chapter_ids(root):
        path = wf.chapter(cid)
        if path.is_file():
            texts[cid] = fonts.html_text(path.read_text(encoding="utf-8"))
    if var.assembled.is_file():
        tree, _ = parse(var.assembled.read_text(encoding="utf-8"))
        body = tree.find("body")
        if body is not None:
            for cid, text in fonts.chapter_texts(
                    [c for c in body.children if c.tag == "section"]).items():
                texts[cid] = texts.get(cid, "") + " " + text
    return texts


def recorded_fonts(st):
    return ((st.get("feasibility") or {}).get("pdf") or {}).get("fonts") or {}


def document_texts(sections, strings, meta, st):
    """§10.8: the text the PDF shows, by chapter, plus the phrases and metadata outside
    the chapters (title, notice with the original title, author, rights), which may be
    in the script of the source (a Latin result of an Arabic document)."""
    texts = fonts.chapter_texts(sections)
    extra = [v for k, v in (strings or {}).items() if isinstance(v, str)
             and not (k == "notice" and st.get("notice") is False)]
    extra += [v for k, v in (meta or {}).items() if k in ("author", "rights") and isinstance(v, str)]
    if extra:
        texts["metadata"] = " ".join(extra)
    return texts


def document_coverage(body, st, source_lang, strings=None, meta=None):
    """§9.6: the characters of the assembled document that no font of the PDF covers,
    with their chapters; never a defect. Nothing is downloaded: the fonts are those
    chosen by the feasibility check."""
    sections = [c for c in body.children if c.tag == "section"]
    return fonts.plan(document_texts(sections, strings, meta, st), st["lang"], source_lang,
                      recorded=recorded_fonts(st)).uncovered


def result_typ(var):
    return var.path / "result.typ"


def write_result_typ(var, args):
    """VAR/result.typ, kept on disk (§10.4, §10.5)."""
    path = result_typ(var)
    write_text_atomic(path, pandocrun.run(args, cwd=var.path, pdf=True))
    return path

