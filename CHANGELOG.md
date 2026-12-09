# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
The versions are those of the `document-translator` skill: `metadata.version` in its
`SKILL.md` and the tag `vX.Y.Z` of its release.

## [Unreleased]

## [1.0.0] - 2026-12-09

First release of `document-translator`.

### Added

- Full translation of a whole document into another language, and extended summary at three levels (`extended` 75%, `reduced` 50%, `brief` 30%) that keeps the structure of the source.
- Sources: PDF with selectable text, DOCX, EPUB, HTML, Markdown. Results: PDF, EPUB, DOCX, HTML, Markdown (GFM).
- Work by chapters confirmed by the user, with three confirmations (split; lexicon and summary with the estimate; failed chapters), a lexicon of the document, quality checks by script on every chapter and harmonization of new terms.
- Parallel execution with subagents, or sequential execution; steps and batches; resume after an interruption, a resume archive where the disk is not persistent, and autonomous execution.
- Reduced PDF extraction (pypdf + pdfplumber) when the main one (pymupdf4llm) cannot be installed or the user asks to install nothing.
- PDF result with Typst and Noto fonts for non-Latin scripts, verified by sha256; fallback to HTML when the PDF cannot be compiled.
- Tools installed on first use into the cache of the skill, with pip or `uv`; a pandoc of the system (3.1 or newer) used, when the bundled one cannot be installed, for extraction and for every result format but PDF.
- A warning in the final message when the result is not under 30 MB, the per-file limit of claude.ai.

[Unreleased]: https://github.com/giac-dotcom/ai/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/giac-dotcom/ai/releases/tag/v1.0.0
