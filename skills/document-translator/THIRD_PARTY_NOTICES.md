# Third-party notices

The skill is under the MIT license (`LICENSE`). This file lists, in section 1, the files
of the skill derived from the work of others, and in section 2 the components that the
skill downloads at first use into its cache and never distributes.

## 1. Derived files included in the skill

### `templates/epub.xhtml`

Derived from the EPUB 3 template of pandoc 3.10 (`data/templates/default.epub3`,
https://github.com/jgm/pandoc/blob/3.10/data/templates/default.epub3). Change: the
title page shows the notice of the result document (`description`) after the author.

Pandoc's templates are dual-licensed as either GPL (v2 or higher) or, at your option, the
BSD 3-clause license. This file is used under the BSD 3-clause license:

```
Copyright (c) 2014--2024, John MacFarlane

All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

    * Redistributions of source code must retain the above copyright
      notice, this list of conditions and the following disclaimer.

    * Redistributions in binary form must reproduce the above
      copyright notice, this list of conditions and the following
      disclaimer in the documentation and/or other materials provided
      with the distribution.

    * Neither the name of John MacFarlane nor the names of other
      contributors may be used to endorse or promote products derived
      from this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

### `templates/pdf.typ`

Derived from the Typst templates of pandoc 3.9 (`data/templates/default.typst` and
`data/templates/template.typst`,
https://github.com/jgm/pandoc/tree/3.9/data/templates). Changes: one file; a list of
fonts; page, margins, language and region always explicit; no automatic numbering of the
headings; every level-1 heading on a new page; page number at the bottom center; cover,
title page and table of contents each on a page of its own, with the notice and the
rights on the title page; a block for the admonitions; table cells aligned at the start.

Used under the BSD 3-clause license of pandoc's templates, as `templates/epub.xhtml`
above (Copyright (c) 2014--2024, John MacFarlane; same conditions and disclaimer).

### `data/typst-coverage.json`

The code points covered by the 17 font files built into Typst, read from the cmap tables
of the fonts of `typst-assets` 0.15.1 (https://github.com/typst/typst-assets, Apache-2.0)
by `tools/build_typst_coverage.py` of the repository. It holds no glyphs and no font
data, only the lists of code points of: Libertinus Serif (SIL Open Font License 1.1),
DejaVu Sans Mono (Bitstream Vera and DejaVu license), New Computer Modern and New
Computer Modern Math (GUST Font License).

### `data/fonts.json`

The list of the fonts that PDF results download (section 2), written by
`tools/build_fonts_json.py` of the repository from the font files of google/fonts
(https://github.com/google/fonts) at commit `3be84ecb1cb6f259e6766badc72d86fcb28f5232`:
family, scripts, size, sha256, the paths of the files, the PyPI wheels that carry the
same files, and the code points covered, read from the cmap tables. It holds no glyphs
and no font data. The fonts are under the SIL Open Font License 1.1.

## 2. Components downloaded at first use, not distributed

- PyMuPDF (`pymupdf`) and pymupdf4llm, for PDF sources: AGPL-3.0 or the commercial
  license of Artifex, https://github.com/pymupdf/PyMuPDF/blob/main/COPYING and
  https://github.com/pymupdf/pymupdf4llm/blob/main/LICENSE. Installed at runtime in the
  cache of the skill (`install pdf`), never included in the skill; their dependencies
  (onnxruntime, numpy, networkx, PyYAML, psutil, tabulate) come with their own licenses.
- pypdf (BSD-3-Clause, https://github.com/py-pdf/pypdf/blob/main/LICENSE) and pdfplumber
  (MIT, https://github.com/jsvine/pdfplumber/blob/stable/LICENSE.txt), in the same `pdf`
  group, for the reduced extraction of PDFs; pdfplumber brings pdfminer.six (MIT),
  pypdfium2 (Apache-2.0 or BSD-3-Clause, with PDFium) and Pillow (MIT-CMU). Where they
  are already importable, the reduced extraction uses the copies of the system.
- pandoc, through `pypandoc-binary` (`install pandoc`): GPL-2.0-or-later,
  https://github.com/jgm/pandoc/blob/main/COPYRIGHT; the pypandoc wrapper is under the
  MIT license, https://github.com/JessicaTegner/pypandoc/blob/master/LICENSE. Where a
  pandoc 3.1 or newer is already installed, the skill can use it instead (never for PDF
  results).
- Typst, through the `typst` package (typst-py), for PDF results (`install typst`):
  Apache-2.0, https://github.com/typst/typst/blob/main/LICENSE and
  https://github.com/messense/typst-py/blob/main/LICENSE; its built-in fonts (Libertinus
  Serif, DejaVu Sans Mono, New Computer Modern) come with their own licenses (SIL OFL
  1.1, Bitstream Vera and DejaVu license, GUST Font License). fontTools (MIT,
  https://github.com/fonttools/fonttools/blob/main/LICENSE), in the same `typst` group,
  checks the scripts and the coverage of the fonts.
- Noto fonts, for PDF results in scripts other than Latin, Greek, Cyrillic and Hebrew:
  SIL Open Font License 1.1, https://openfontlicense.org. Downloaded at runtime into the
  cache of the skill (`CACHE/fonts/`), only the files of `data/fonts.json` and only with
  their sha256: from google/fonts on GitHub, or from the PyPI wheels that carry the same
  files (`fontpkg-noto-*`, OFL-1.1; `justmytype-intl-cjk`, MIT), of which only the
  font is read. Never included in the skill; the PDF embeds subsets of them.
