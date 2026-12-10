# ai

Agent Skills by [giac-dotcom](https://github.com/giac-dotcom). Each skill is a folder in `skills/`, released as a ZIP and offered as a plugin of the Claude Code marketplace of this repository.

| Skill | Version | What it does |
|---|---|---|
| [`document-translator`](#document-translator) | 1.0.0 | Translates or summarizes a whole document, keeping its structure, into PDF, EPUB, DOCX, HTML or Markdown |

## document-translator

### What it does

`document-translator` is an Agent Skill that takes a whole document (a book, a manual, a paper) and produces one result document in another language and/or another format. It works chapter by chapter: you confirm how the document is split, every chapter is processed on its own, checked by scripts and then assembled into the result.

It keeps the structure (headings, lists, tables, footnotes, images, admonitions, internal links), code and formulas unchanged, and images as they are, text inside them included. It does not keep the page layout: the result is typeset from scratch.

### Modes and summary levels

- **Full translation** (default): all the content in the result language, nothing left out.
- **Extended summary** (on request, for example "summarize this book in English"): a summary that keeps the structure of the source, at three levels:

| Level | Length of the source |
|---|---|
| `extended` (default) | about 75% |
| `reduced` | about 50% |
| `brief` | about 30% |

### Formats

| | Formats |
|---|---|
| Source | PDF with selectable text, DOCX, EPUB, HTML, Markdown |
| Result | PDF, EPUB, DOCX, HTML, Markdown (GFM) |

The result format is the source format unless you ask for another one.

### Supported agents

The skill needs an agent that supports Agent Skills and can run `python3` 3.10 or newer.

| Agent | Status | What changes |
|---|---|---|
| Claude Code | tested | parallel chapters with subagents, or one at a time; persistent disk |
| Codex (local, ChatGPT desktop app) | should work | subagents only when you ask for them explicitly, otherwise one chapter at a time; persistent disk |
| Antigravity CLI | should work | parallel chapters with subagents; persistent disk |
| claude.ai (with code execution) | tested | one chapter at a time; the disk does not persist, so a resume archive is offered for download after every chapter |
| claude.ai Enterprise without network | should work | one chapter at a time with the resume archive; reduced PDF extraction and the pandoc of the system (3.1 or newer), as nothing can be downloaded; a PDF result needs Typst, which cannot be downloaded either |
| ChatGPT Work | should work | subagents; the network is limited to an allowlist, so tools that cannot be downloaded fall back as above |
| Gemini app | not tested | running scripts there is not documented; the skill needs `python3` 3.10+ and pandoc, and stops with a message if it cannot run them |
| ChatGPT Chat | not tested | same as above |

"tested" means tried for real on this release; "should work" means expected to work, not tried yet; "not tested" means not tried, and nothing documented says it can work.

### Installation

Download `document-translator-<version>.zip` from the [Releases](https://github.com/giac-dotcom/ai/releases): it has the folder `document-translator/` at its root.

- **claude.ai** (also Enterprise): Customize > Skills, then upload the ZIP. Code execution must be on.
- **Claude Code**, from the marketplace of this repository:
  ```
  /plugin marketplace add giac-dotcom/ai
  /plugin install document-translator@giac-dotcom-ai
  ```
  or copy the folder: unzip the ZIP into `~/.claude/skills/`.
- **Codex** (local): unzip the ZIP into `~/.agents/skills/`.
- **Antigravity CLI**: unzip the ZIP into `~/.gemini/config/skills/`.
- **ChatGPT Work**: upload the ZIP as a skill, where your workspace allows it.

Each skill folder ends up as `<skills folder>/document-translator/SKILL.md`. To take the folder from git instead: `git clone https://github.com/giac-dotcom/ai` and copy `skills/document-translator/`.

### First use and downloads

The skill downloads its tools on first use, only those the formats of the run need:

| Download | Size | When |
|---|---|---|
| `pdf` group (PyMuPDF, pymupdf4llm, pypdf, pdfplumber) | about 350 MB | PDF source |
| `pandoc` group (pandoc 3.9) | 155 MB | every source (extraction) and every result format |
| `typst` group (Typst 0.15.2, fontTools) | 116 MB | PDF result |
| Noto fonts | 0.2 to 1.2 MB per script (2 MB Noto Emoji); 9.6 to 17.8 MB for Chinese, Japanese or Korean | PDF result in a non-Latin script |

Two examples: DOCX → EPUB downloads about 155 MB; PDF → PDF in Chinese about 640 MB.

- Everything is downloaded once into the cache of the skill and reused by later runs: `~/.cache/document-translator/` on Linux (`$XDG_CACHE_HOME`), `~/Library/Caches/document-translator/` on macOS, `%LOCALAPPDATA%\document-translator\Cache\` on Windows; `DOCUMENT_TRANSLATOR_CACHE` replaces it. Each download is announced in one line before it starts.
- It needs Python 3.10 or newer, and pip or [`uv`](https://docs.astral.sh/uv/) to install. With neither, the skill says so and gives one command: `sudo apt install python3-pip` on Debian and Ubuntu, otherwise the official installer of `uv` (`curl -LsSf https://astral.sh/uv/install.sh | sh`; on Windows `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`). It never installs `uv` or system packages by itself.
- Without a download, it falls back where it can: the reduced PDF extraction (pypdf and pdfplumber, when already there), a pandoc 3.1 or newer of the system for every format but PDF, DOCX instead of PDF. Ask it to "install nothing" to go straight to these.
- The Noto fonts (SIL Open Font License 1.1) come from the [google/fonts](https://github.com/google/fonts) repository at a fixed commit, or from a PyPI wheel that holds the same file, and are used only if their sha256 matches the one in `data/fonts.json`. The list with sizes and sha256 is in the notes of each release.

### How it works

1. **Extraction**: the source becomes a working page of HTML, through pandoc (pymupdf4llm or the reduced extraction for a PDF).
2. **Split**: the skill proposes the chapters, the source language and what to leave out; you confirm or correct them.
3. **Plan**: a lexicon of the document fixes how recurring terms are rendered; you see it with the estimate of the work and confirm.
4. **Chapters**: each chapter is translated or summarized on its own, by subagents in parallel or one at a time.
5. **Quality checks**: scripts check every chapter (structure, links, protected content, length); a failed chapter is retried, then left to you; new terms are harmonized across chapters.
6. **Assembly and generation**: the chapters become one document with a table of contents and a notice that it was generated automatically, written by pandoc (and Typst for PDF).

The work stays in the cache, so an interrupted run resumes from the chapters already done.

### Example requests

- "Translate `user-guide.pdf` into Italian."
- "Summarize `thesis.docx` in English, brief level."
- "Translate `novel.epub` into Japanese and give me a PDF."
- "Turn `docs.html` into a German DOCX on Letter paper, without asking me anything."
- "Translate `notes.md` into French as DOCX, and install nothing."

### Known limits

- Scanned PDFs are refused (no OCR). Text inside images is not translated. The page layout of the source is not reproduced.
- PDF result: one CJK face per document, no vertical CJK, Chinese is always Simplified (no Traditional Chinese), Arabic without kashida; fonts are chosen only for the PDF; in Japanese the font is listed as "NotoSansJP-Thin" (the default instance of the variable font; weights and bold are right).
- PDF source: borderless tables may come out as headings; multi-column or badly typeset PDFs are not tried; the extraction can swap heading levels (a preface one level below chapter 1); the reduced extraction can mix columns and join close footnotes, and on a PDF without bookmarks it finds no headings (one chapter, the visible headings stay paragraphs) and leaves the footnotes in the text; a footnote that goes on to the next page is not linked; internal links of a PDF source are not kept; a PDF without a title in its metadata takes the file name as title.
- Other sources: an EPUB chapter without a heading is missing from the table of contents; Markdown → Markdown loses the language of fenced code blocks, the form of GitHub alerts (`> [!NOTE]`) and the caption of an image alone in its paragraph.
- Token use grows with the length of the document: on long documents the agent reads about 20 to 30 times the tokens it writes, mostly served from the prompt cache.
- One chapter at a time (claude.ai), the usage limit of your plan or the lifetime of the environment can stop the work; resume by chapter, from the resume archive, is the remedy.

### License

The skill is under the [MIT License](LICENSE). On first use it downloads, and never bundles, PyMuPDF and pymupdf4llm, which are under AGPL-3.0 (or a commercial license from Artifex); asking it to "install nothing" uses the reduced PDF extraction instead. The other components and their licenses are listed in [`THIRD_PARTY_NOTICES.md`](skills/document-translator/THIRD_PARTY_NOTICES.md).

### Contributing

Please open an issue before a pull request.
