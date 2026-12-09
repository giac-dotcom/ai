"""Scalar constants of the skill, each with the section of the spec that fixes it (spec §15)."""

import os
import sys
from pathlib import Path

SKILL_NAME = "document-translator"
SKILL_VERSION = "1.0.0"  # §14.4, same as metadata.version in SKILL.md

# §13.2, §15.1: SKILL.md fits in the first 5,000 tokens, the ones Claude Code loads again
# after a compaction; tools/build_skill_zip.py counts them (§14.3)
SKILL_MD_MAX_TOKENS = 5000
# §14.3, §15.1: the ZIP of a release is under 30 MB, counted as 30,000,000 bytes
ZIP_MAX_BYTES = 30_000_000
# §10.6, §15.1: a result document that is not under 30 MB, the per-file limit of claude.ai,
# gets a warning in the final message; counted as ZIP_MAX_BYTES, on the file of result:
RESULT_WARNING_BYTES = 30_000_000

# §11.1: system Python, at least 3.10
MIN_PYTHON = (3, 10)

# §4.2: source fingerprint = first 12 hex characters of the SHA-256 of the content
SOURCE_FINGERPRINT_CHARS = 12

# §5.7: granularity = highest heading level with at least 2 entries
GRANULARITY_MIN_ENTRIES = 2
# §5.7: a document without structure has fewer than 2 headings
UNSTRUCTURED_MAX_HEADINGS = 1
# §5.7: size thresholds of a chapter, in words of the source counted as in words.py
CHAPTER_MAX_WORDS = 6000
CHAPTER_MIN_WORDS = 1000
# §5.7: a printed table of contents or an index is a chapter whose entries (list items,
# paragraphs, table rows) end with page numbers: at least this many entries, holding at
# least this share of the words of the chapter (to tune, §16)
PAGE_LIST_MIN_ENTRIES = 5
PAGE_LIST_MIN_SHARE = 0.6
# §5.8: valid boundaries printed by a STOP on a selector
SPLIT_NEAREST_POINTS = 5

# §5.7: scripts without spaces count one word per character (zh, ja, th).
# Counted by code point, so the rule works before the source language is known.
NO_SPACE_RANGES = (
    (0x0E00, 0x0E7F),    # Thai
    (0x3040, 0x309F),    # Hiragana
    (0x30A0, 0x30FF),    # Katakana
    (0x31F0, 0x31FF),    # Katakana phonetic extensions
    (0x3400, 0x4DBF),    # CJK extension A
    (0x4E00, 0x9FFF),    # CJK unified ideographs
    (0xF900, 0xFAFF),    # CJK compatibility ideographs
    (0xFF66, 0xFF9F),    # half-width Katakana
    (0x20000, 0x2FA1F),  # CJK extensions B and later
)

# §5.9: digits of the chapter id: 2, or 3 with more than 99 chapters
CHAPTER_ID_DIGITS = 2
CHAPTER_ID_DIGITS_MANY = 3

# §6.3: admonition classes
ADMONITION_CLASSES = ("note", "tip", "warning", "important", "caution")

# §5.7: number of sample paragraphs printed by split for the source language
LANGUAGE_SAMPLE_PARAGRAPHS = 3
LANGUAGE_SAMPLE_CHARS = 400

# §7.3: a candidate enters the lexicon when it occurs at least this many times or appears
# in a heading; at most LEXICON_MAX_TERMS terms, chosen by occurrences
LEXICON_MIN_OCCURRENCES = 3
LEXICON_MAX_TERMS = 60
# §7.4: types of a lexicon entry
LEXICON_TYPES = ("technical", "proper_noun", "acronym")
# §7.2: recurring sequences of 2–3 words; emphasized or inline code terms up to 4 words
LEXICON_SEQUENCE_MIN = 2
LEXICON_SEQUENCE_MAX = 3
LEXICON_HIGHLIGHT_MAX_WORDS = 4
# §7.2: noise of the candidates, without word lists (to tune, §16): a recurring single
# word has at least 4 letters; a sequence neither starts nor ends with a word of fewer
# than 3 letters or with one of the most frequent words of the document; at most
# LEXICON_CANDIDATES_MAX candidates are written, by occurrences, with a context sentence
# of at most LEXICON_CONTEXT_CHARS characters
LEXICON_WORD_MIN_CHARS = 4
LEXICON_EDGE_MIN_CHARS = 3
LEXICON_FREQUENT_WORDS = 20
LEXICON_CANDIDATES_MAX = 200
LEXICON_CONTEXT_CHARS = 160
# §7.2, §9.4: languages searched by substring: no word sequences among the candidates,
# exact substring instead of the common prefix in the lexicon check
SUBSTRING_LANGUAGES = ("zh", "ja", "ko", "th")
# §9.4: common prefix of a word of the rendering and a word of the output: at least 4
# characters and at least the length of the word minus 3; a word of 4 letters needs 3
# (so "ramo" finds "rami"), a word of 1–3 letters must be equal
LEXICON_PREFIX_MIN = 4
LEXICON_PREFIX_SLACK = 3

# §4.6: a lock updated less than this many seconds ago stops whoever would take it;
# an older one is abandoned and ignored
LOCK_VALID_SECONDS = 10 * 60
# §4.9: a work folder untouched for this many days is deleted at the start
CLEANUP_DAYS = 30

# §4.4: phases of a variant; `extracted` is a fact of the root state only
PHASES = ("split_confirmed", "plan_confirmed", "executing", "failed_pending",
          "harmonized", "assembled", "generated")

# §9.5: a new term is harmonized when it has different renderings in at least this many
# chapters
HARMONIZE_MIN_CHAPTERS = 2

# §8.1: concurrent subagents
MAX_SUBAGENTS = 5
# §8.5: self-correction rounds inside a processing
SELF_CHECK_ROUNDS = 2

# §1.1, §15.1: summary levels, share of the prose of each subsection; extended is the
# default (§3.2)
SUMMARY_LEVELS = {"extended": 0.75, "reduced": 0.50, "brief": 0.30}
DEFAULT_SUMMARY_LEVEL = "extended"
# §9.2: the summary level is checked only on subsections with at least this many
# characters of prose in the source; warning outside the level ± SUMMARY_TOLERANCE, or
# ± SUMMARY_TOLERANCE_CJK when only one of the two languages is in CJK_LANGUAGES
SUMMARY_LEVEL_MIN_CHARS = 600
SUMMARY_TOLERANCE = 0.15
SUMMARY_TOLERANCE_CJK = 0.25
CJK_LANGUAGES = ("zh", "ja", "ko")
# §9.4: in a summary into another language the lexicon check covers only the terms with
# at least this many occurrences in the chapter
SUMMARY_LEXICON_MIN_OCCURRENCES = 3

# §12.3: estimate of the tokens, without a real tokenizer (to tune, §16). Characters per
# token of the prevailing script are in data/language-factors.json (§15.2). T = turns of a
# processing; F = fixed context of a processing, in parallel and in sequential; a fixed
# share for harmonization, assembly and generation; the range shown around the value
ESTIMATE_TURNS = 8
ESTIMATE_CONTEXT_PARALLEL = 20_000
ESTIMATE_CONTEXT_SEQUENTIAL = 60_000
ESTIMATE_FIXED_TOKENS = 50_000
ESTIMATE_RANGE = (0.7, 1.5)
ESTIMATE_SIGNIFICANT_DIGITS = 2
# §12.4: warning when the central value of the generated tokens of all the remaining
# chapters is over this
ESTIMATE_WARNING_GENERATED = 200_000

# §9.2: an aligned block (full translation) or a paragraph (summary) with at least this
# many words, counted as in §5.7, identical to the source is not translated: defect
UNTRANSLATED_MIN_WORDS = 8
# §9.2: probable omissions, only for blocks with at least this many source words
OMISSION_MIN_WORDS = 20
# §9.2: warning when the length ratio of a block is below or above these multiples
# of the median ratio of the chapter
OMISSION_LOW = 0.5
OMISSION_HIGH = 2.0
# §9.1: lines of each kind (repairs, defects, warnings) printed by check and verify;
# the rest stays in report.json
CHECK_LINES_MAX = 10
# §3.11: warning lines in the final message
FINAL_WARNING_LINES = 10
# §8.2: defects of the previous attempt appended to the prompt of a retry
RETRY_DEFECTS_MAX = 20

# §10.3: table of contents levels in every format
TOC_MAX_LEVEL = 3

# §10.6: conflict suffix -2, -3, ...
CONFLICT_SUFFIX_START = 2

# §4.8: the resume archive is <result name without extension>-resume.zip
RESUME_ARCHIVE_SUFFIX = "-resume.zip"
# §4.8: an archive given to archive --unpack is refused above this unpacked size (a guard
# against a damaged or foreign file, not a limit of a real document)
RESUME_ARCHIVE_MAX_BYTES = 2 * 1024 ** 3

# §11.2: dependency groups and their announcement (§3.4)
DEPENDENCY_GROUPS = {
    "pdf": {
        "requirements": "pdf.txt",
        "size": "about 350 MB",
        "license": "PyMuPDF, AGPL-3.0",
    },
    "pandoc": {
        "requirements": "pandoc.txt",
        "size": "about 155 MB",
        "license": "pandoc, GPL-2.0-or-later",
    },
    "typst": {
        "requirements": "typst.txt",
        "size": "about 116 MB",
        "license": "Typst, Apache-2.0; fontTools, MIT",
    },
}
# §11.2, §15.3: pandoc from pypandoc-binary==1.17
PANDOC_VERSION = "3.9"
PYPANDOC_BINARY_VERSION = "1.17"
# §11.3, §15.1: the fallback when the pandoc group fails or the user asks to install
# nothing: a pandoc of the system on the PATH, at least this version, never for the PDF
SYSTEM_PANDOC_MIN = (3, 1)
# pandoc 3.8 renamed --no-highlight to --syntax-highlighting=none
PANDOC_SYNTAX_HIGHLIGHTING = (3, 8)
# §11.2, §15.3: typst==0.15.2, a pair with pandoc 3.9 (never the pandoc of the system for
# the PDF, §11.3); its built-in fonts are those of typst-assets 0.15.1
TYPST_VERSION = "0.15.2"
# §11.4: give up after 8 minutes per group
INSTALL_TIMEOUT_SECONDS = 8 * 60
# §11.5: the one command given when neither pip nor uv is there (the official commands
# of uv: https://docs.astral.sh/uv/getting-started/installation/)
INSTALL_PIP_DEBIAN = "sudo apt install python3-pip"
INSTALL_UV_UNIX = "curl -LsSf https://astral.sh/uv/install.sh | sh"
INSTALL_UV_WINDOWS = ('powershell -ExecutionPolicy ByPass -c "irm '
                      'https://astral.sh/uv/install.ps1 | iex"')

# §3.9: keys of the phrases that end up in the result document
STRING_KEYS = ("notice", "source_language_warning",
               "admonition.note", "admonition.tip", "admonition.warning",
               "admonition.important", "admonition.caution",
               "toc_title", "title")

# §1.2: result formats (§10.4)
RESULT_FORMATS = ("pdf", "epub", "docx", "html", "md")
RESULT_EXTENSIONS = {"pdf": ".pdf", "epub": ".epub", "docx": ".docx", "html": ".html",
                     "md": ".md"}
# §3.7, §10.7: a PDF that cannot be produced is replaced by these, in this order
PDF_FALLBACK_FORMATS = ("docx", "html")

# §3.7, §10.4, §15.1: page of the DOCX (and of the PDF), A4 unless the user asks for
# Letter; page size in twips (1/1440 inch)
PAPERS = ("a4", "letter")
DOCX_PAGE_TWIPS = {"a4": (11906, 16838), "letter": (12240, 15840)}
# §10.4, §15.1: margins of 1.5 cm on every side; header and footer distance, gutter
DOCX_MARGIN_TWIPS = 850
DOCX_HEADER_FOOTER_TWIPS = 709
# §10.4: the page of the PDF as Typst names it (Typst refuses "letter")
TYPST_PAPER = {"a4": "a4", "letter": "us-letter"}
# §10.4, §15.1: margins of the PDF, body and code fonts (built into Typst)
PDF_MARGIN = "1.5cm"
PDF_BODY_FONT = "Libertinus Serif"
PDF_BODY_SIZE = "11pt"
PDF_CODE_FONT = "DejaVu Sans Mono"
# §10.8: scripts written with the fonts built into Typst (typst-assets 0.15.1): their font
# needs no download. Every other script asks for a font of data/fonts.json; a script that
# is not there is "font not available"
BUILTIN_SCRIPT_FONT = {"Latn": PDF_BODY_FONT, "Grek": PDF_BODY_FONT, "Cyrl": PDF_BODY_FONT,
                       "Hebr": PDF_BODY_FONT}
# §10.8, §15.1: the scripts of the one CJK face of a document, and the face of each
# language: simplified Chinese → SC, traditional (Hong Kong too) → TC, ja → JP, ko → KR;
# "zh" alone is simplified. Never vertical text
CJK_SCRIPTS = ("Hani", "Hira", "Kana", "Hang", "Bopo")
CJK_FACES = {"zh": "SC", "zh-hans": "SC", "zh-cn": "SC", "zh-sg": "SC",
             "zh-hant": "TC", "zh-tw": "TC", "zh-hk": "TC", "zh-mo": "TC",
             "ja": "JP", "ko": "KR"}
# §10.8, §15.1: the downloads of the fonts take at most 8 minutes in a run, one attempt
# for each source
FONT_DOWNLOAD_SECONDS = 8 * 60
# §10.8: ISO 15924 codes without letters of their own (common and inherited characters,
# unknown): checked character by character against the union of the fonts
COMMON_SCRIPTS = ("Zyyy", "Zinh", "Zzzz")

# §5.5: source formats handled by this version
SOURCE_FORMATS = {".md": "markdown", ".markdown": "markdown", ".docx": "docx",
                  ".epub": "epub", ".html": "html", ".htm": "html", ".xhtml": "html",
                  ".pdf": "pdf"}

# §5.2, §11.3, §15.3: PyMuPDF 2.x from 2.2, never 1.x, with the matching pymupdf4llm
PYMUPDF_MIN = (2, 2)
PYMUPDF_BELOW = (3,)
PYMUPDF4LLM_VERSION = "2.2"
# §5.2, §5.6: resolution of the images of a PDF: pictures written by pymupdf4llm and the
# cover at 150 dpi, block formulas cut out of the page at 300 dpi (to tune, §16)
PDF_IMAGE_DPI = 150
PDF_COVER_DPI = 150
PDF_FORMULA_DPI = 300
# §5.4: under this average of characters per page a PDF is probably scanned
SCANNED_MIN_CHARS_PER_PAGE = 50
# §5.3, §16: the reduced extraction with pypdf and pdfplumber, when pymupdf4llm neither
# imports nor installs. Minimum versions from the APIs used (pypdf: page_labels, outline,
# images with .image; pdfplumber: extract_text_lines, find_tables); not checked against
# the copies preinstalled on claude.ai
PYPDF_MIN = (4, 0)
PDFPLUMBER_MIN = (0, 10)
# §5.3, §15.1: a line in the top or bottom 8% of the page height that repeats, digits
# normalized, on at least half of the pages (and on at least 2) is a running header or
# footer
RUNNING_BAND = 0.08
RUNNING_MIN_SHARE = 0.5
RUNNING_MIN_PAGES = 2
# §5.3: a new paragraph where the gap between two lines is over this share of the line
# height, where the font size changes by at least FONT_STEP points, or where a line starts
# indented by at least INDENT_SHARE of its font size
PARAGRAPH_GAP_SHARE = 0.5
PARAGRAPH_FONT_STEP = 1.0
PARAGRAPH_INDENT_SHARE = 0.8
# §5.3: an outline title may be written on up to this many lines of its page
OUTLINE_TITLE_LINES = 3
# §5.6: an outline entry or a printed page label of the first page with one of these
# texts says that the first page is the cover (lower case, compared case-insensitively)
PDF_COVER_WORDS = ("cover", "front cover", "cover page", "copertina", "couverture",
                   "portada", "capa", "umschlag", "titelbild", "omslag", "okładka",
                   "обложка", "kapak", "غلاف", "表紙", "封面", "표지")


def skill_dir() -> Path:
    """SKILL: the folder of the installed skill (scripts/dt/constants.py → ../../)."""
    return Path(__file__).resolve().parent.parent.parent


def cache_root() -> Path:
    """CACHE (§4.1). DOCUMENT_TRANSLATOR_CACHE replaces the whole root, deps/ and fonts/ included."""
    override = os.environ.get("DOCUMENT_TRANSLATOR_CACHE")
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / SKILL_NAME
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / SKILL_NAME / "Cache"
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / SKILL_NAME
