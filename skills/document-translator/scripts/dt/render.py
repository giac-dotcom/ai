"""The pandoc run of each result format (§10.3, §10.4), the reference documents of the
DOCX (§10.4) and the corrections of the DOCX that pandoc writes."""

import io
import os
import re
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from . import languages, pandocrun
from .constants import (ADMONITION_CLASSES, DOCX_HEADER_FOOTER_TWIPS, DOCX_MARGIN_TWIPS,
                        DOCX_PAGE_TWIPS, SKILL_VERSION, TOC_MAX_LEVEL, cache_root, skill_dir)
from .deps import require_pandoc
from .htmltree import parse
from .output import Stop
from .store import write_bytes_atomic

WRITERS = {"md": "gfm", "html": "html5", "epub": "epub3", "docx": "docx", "pdf": "typst"}

# the paragraph styles the reference document adds to pandoc's (§10.4): the notice under
# the title, and the admonitions (a box: consecutive paragraphs with the same borders
# join in one box)
EXTRA_STYLES = (
    '<w:style w:type="paragraph" w:customStyle="1" w:styleId="Notice">'
    '<w:name w:val="Notice" /><w:basedOn w:val="Normal" /><w:next w:val="BodyText" />'
    '<w:qFormat /><w:pPr><w:keepNext /><w:keepLines /><w:spacing w:before="120" '
    'w:after="360" /><w:jc w:val="center" /></w:pPr><w:rPr><w:i /><w:iCs />'
    '<w:sz w:val="20" /><w:szCs w:val="20" /></w:rPr></w:style>'
    '<w:style w:type="paragraph" w:customStyle="1" w:styleId="Admonition">'
    '<w:name w:val="Admonition" /><w:basedOn w:val="BodyText" />'
    '<w:next w:val="BodyText" /><w:qFormat /><w:pPr><w:pBdr>'
    '<w:top w:val="single" w:sz="4" w:space="4" w:color="808080" />'
    '<w:left w:val="single" w:sz="24" w:space="4" w:color="808080" />'
    '<w:bottom w:val="single" w:sz="4" w:space="4" w:color="808080" />'
    '<w:right w:val="single" w:sz="4" w:space="4" w:color="808080" />'
    '</w:pBdr><w:shd w:val="clear" w:color="auto" w:fill="F2F2F2" />'
    '<w:spacing w:before="60" w:after="60" /><w:ind w:left="284" w:right="284" />'
    '</w:pPr></w:style>')


def update_fields(settings: bytes) -> bytes:
    """Word asks to update the table of contents when the file opens; the element goes
    before w:footnotePr, in the order of the schema. In the reference document and again
    in the result: pandoc 3.1 (a pandoc of the system, §11.3) does not copy the settings
    of the reference document."""
    text = settings.decode("utf-8")
    if "updateFields" not in text:
        tag = re.search(r"<w:(footnotePr|endnotePr|compat|rsids|mathPr)\b", text)
        insert = '<w:updateFields w:val="true" />'
        text = (text[:tag.start()] + insert + text[tag.start():] if tag
                else text.replace("</w:settings>", insert + "</w:settings>"))
    return text.encode("utf-8")


def section_properties(paper):
    """The w:sectPr of the reference document: explicit page, margins of 1.5 cm, and no
    w:numRestart, which in LibreOffice would number the notes per chapter (§10.4)."""
    width, height = DOCX_PAGE_TWIPS[paper]
    m, hf = DOCX_MARGIN_TWIPS, DOCX_HEADER_FOOTER_TWIPS
    return (f'<w:sectPr><w:pgSz w:w="{width}" w:h="{height}" />'
            f'<w:pgMar w:top="{m}" w:right="{m}" w:bottom="{m}" w:left="{m}" '
            f'w:header="{hf}" w:footer="{hf}" w:gutter="0" /></w:sectPr>')


def _fix_reference(data: bytes, paper: str) -> bytes:
    src = zipfile.ZipFile(io.BytesIO(data))
    parts = {}
    for info in src.infolist():
        content = src.read(info.filename)
        if info.filename == "word/document.xml":
            text, n = re.subn(r"<w:sectPr\b[^>]*/>|<w:sectPr\b.*?</w:sectPr>",
                              lambda _: section_properties(paper), content.decode("utf-8"),
                              flags=re.S)
            if n != 1:
                raise Stop(f"the reference document of pandoc has {n} w:sectPr, not 1",
                           "tell the user that the skill cannot write the DOCX with this "
                           "pandoc, and stop")
            content = text.encode("utf-8")
        elif info.filename == "word/settings.xml":
            content = update_fields(content)
        elif info.filename == "word/styles.xml":
            text = content.decode("utf-8")
            if 'w:styleId="Admonition"' not in text:
                text = text.replace("</w:styles>", EXTRA_STYLES + "</w:styles>")
            content = text.encode("utf-8")
        parts[info.filename] = (info, content)
    return _zip_bytes(parts.values(), comment=_reference_mark(paper))


def _reference_mark(paper):
    found = require_pandoc()
    return (f"document-translator {SKILL_VERSION} {paper} {found.path} "
            f"{found.version}").encode("utf-8")


def reference_docx(paper: str) -> Path:
    """CACHE/reference-a4.docx or reference-letter.docx, written from pandoc's reference
    document at the first DOCX (§10.4); written again for another version of the skill or
    another pandoc."""
    path = cache_root() / f"reference-{paper}.docx"
    if path.is_file():
        try:
            with zipfile.ZipFile(path) as z:
                if z.comment == _reference_mark(paper):
                    return path
        except (OSError, zipfile.BadZipFile):
            pass
    data = pandocrun.run(["--print-default-data-file", "reference.docx"], binary_output=True)
    write_bytes_atomic(path, _fix_reference(data, paper))
    return path


def _zip_bytes(entries, comment=b""):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
        for info, content in entries:
            out.writestr(info, content)
        out.comment = comment
    return buf.getvalue()


def fix_docx(path: Path, title: str, author: str | None):
    """Title and author go in docProps/core.xml: the filter writes them in the body,
    before the cover would otherwise follow them (§10.1, §10.2). docProps/custom.xml
    keeps only the rights: pandoc puts every other metadata field there (e.g. dir)."""
    with zipfile.ZipFile(path) as src:
        entries = []
        for info in src.infolist():
            content = src.read(info.filename)
            if info.filename == "docProps/core.xml":
                text = content.decode("utf-8")
                for tag, value in (("dc:title", title), ("dc:creator", author or "")):
                    new = f"<{tag}>{escape(value)}</{tag}>"
                    text, n = re.subn(rf"<{tag}\s*/>|<{tag}>.*?</{tag}>", lambda _: new, text,
                                      count=1, flags=re.S)
                    if not n and value:
                        text = text.replace("</cp:coreProperties>", new + "</cp:coreProperties>")
                content = text.encode("utf-8")
            elif info.filename == "docProps/custom.xml":
                text = content.decode("utf-8")
                text = re.sub(r'<property\b[^>]*\bname="(?!rights")[^"]*"[^>]*>.*?</property>',
                              "", text, flags=re.S)
                content = text.encode("utf-8")
            elif info.filename == "word/settings.xml":
                content = update_fields(content)
            entries.append((info, content))
    path.write_bytes(_zip_bytes(entries))


def has_toc(assembled_html: str) -> bool:
    """A document without h1–h3 headings has no table of contents (§10.3)."""
    tree, _ = parse(assembled_html)
    heads = {f"h{k}" for k in range(1, TOC_MAX_LEVEL + 1)}
    return any(n.tag in heads and n.get("id") for n in tree.iter())


def epub_css(var) -> Path:
    """pandoc's EPUB style sheet followed by admonitions.css: --css replaces pandoc's."""
    base = pandocrun.run(["--print-default-data-file", "epub.css"])
    css = (skill_dir() / "templates" / "admonitions.css").read_text(encoding="utf-8")
    path = var.path / "epub.css"
    write_bytes_atomic(path, (base.rstrip("\n") + "\n\n" + css).encode("utf-8"))
    return path


def pandoc_args(fmt, wf, var, strings, meta, st, cover, toc, media_name, pdf_fonts=()):
    """The arguments of the pandoc run that writes the result in fmt (§10.3, §10.4); for
    the PDF, the run that writes result.typ, with the fonts in their order (§10.8)."""
    lang = st["lang"]
    rtl = languages.direction(lang) == "rtl"
    templates = skill_dir() / "templates"
    filters = templates / "filters"
    args = [var.assembled, "-f", "html", "-t", WRITERS[fmt],
            "--resource-path", wf.path, "--lua-filter", filters / "common.lua"]
    if fmt == "md":
        args += ["-s", "--wrap=none", "--lua-filter", filters / "gfm.lua",
                 "-M", f"dt-media-dir={media_name}"]
    elif fmt == "html":
        args += ["-s", "--embed-resources", "--mathml", "--reference-location=section",
                 "--css", templates / "admonitions.css", "-V", "document-css=true",
                 "-M", f"dir={languages.direction(lang)}"]
    elif fmt == "epub":
        args += ["--template", templates / "epub.xhtml", "--css", epub_css(var),
                 "--split-level=1", "--mathml"]
        if toc:
            args += ["--toc", f"--toc-depth={TOC_MAX_LEVEL}"]
        if cover:
            args += ["-M", f"cover-image={wf.path / cover}"]
        if rtl:
            args += ["-V", "dir=rtl", "-M", "page-progression-direction=rtl"]
    elif fmt == "docx":
        args += ["--reference-doc", reference_docx(st.get("paper") or "a4")]
        if rtl:
            args += ["-M", "dir=rtl"]
    elif fmt == "pdf":
        from .pdfresult import typst_args
        args += typst_args(st.get("paper"), lang, pdf_fonts, toc, cover)
    args += ["-M", f"title={strings['title']}", "-M", f"lang={lang}",
             "-M", f"toc-title={strings['toc_title']}"]
    if cover and fmt != "epub":
        args += ["-M", f"dt-cover={cover}"]
    if meta.get("author"):
        args += ["-M", f"author={meta['author']}"]
    if meta.get("rights"):
        args += ["-M", f"rights={meta['rights']}"]
    if st.get("notice", True):
        args += ["-M", f"description={strings['notice']}", "-M", f"dt-notice={strings['notice']}"]
    for cls in ADMONITION_CLASSES:
        args += ["-M", f"dt-admonition-{cls}={strings['admonition.' + cls]}"]
    return args


def write_binary(fmt, args, target: Path, var, title, author):
    """EPUB and DOCX: pandoc writes a temporary file next to the result, renamed at the
    end (§4.5); an interrupted run leaves only .<name>.*.tmp, removed by the next one."""
    fd, tmp = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    os.close(fd)
    tmp = Path(tmp)
    try:
        pandocrun.run(args + ["-o", tmp], cwd=var.path)
        if fmt == "docx":
            fix_docx(tmp, title, author)
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
