-- Filter common to every result format (spec §10.3).
--   span.footnote          -> real notes
--   span.math              -> formulas
--   div of the admonitions -> the rendering of each format, with the label of strings.json
--   section                -> removed with its id (each h1 keeps its own id); a section
--                             with lang or dir (a chapter in the source language, §8.6)
--                             leaves a Div with only those, except in Markdown; in the
--                             PDF a comment "// dt-chapter <id>" marks where each chapter
--                             starts in result.typ, so a compilation error names it (§10.5)
--   figure, table with id  -> wrapped in a Div that carries the id
--   start of the document  -> in Markdown, HTML and DOCX: cover, title block (title,
--                             author, notice) and table of contents (h1–h3), in this
--                             order (§10.1); EPUB has them from its template and --toc.
--   dt-* metadata          -> read here and removed (dt-media-dir is left to gfm.lua)

local ADMONITIONS = { "note", "tip", "warning", "important", "caution" }
local TOC_MAX_LEVEL = 3
local labels = {}

local function has_class(el, name)
  for _, c in ipairs(el.classes) do
    if c == name then return true end
  end
  return false
end

local function is_markdown()
  return FORMAT:match("gfm") or FORMAT:match("markdown") or FORMAT:match("commonmark")
end

local function is_html()
  return FORMAT:match("^html") ~= nil
end

local function is_epub()
  return FORMAT:match("^epub") ~= nil
end

local function is_docx()
  return FORMAT == "docx"
end

local function is_typst()
  return FORMAT == "typst"
end

local function str(meta, key)
  local v = meta[key]
  if v == nil then return nil end
  local s = pandoc.utils.stringify(v)
  if s == "" then return nil end
  return s
end

local function escape(s)
  return (s:gsub("&", "&amp;"):gsub("<", "&lt;"):gsub(">", "&gt;"):gsub('"', "&quot;"))
end

local function read_labels(meta)
  for _, k in ipairs(ADMONITIONS) do
    local v = meta["dt-admonition-" .. k]
    labels[k] = v and pandoc.utils.stringify(v) or (k:sub(1, 1):upper() .. k:sub(2))
  end
end

local function note(span)
  -- paragraphs of a note are separated by <br> in the chapters (spec §6.3)
  local paras, current = {}, pandoc.Inlines {}
  for _, il in ipairs(span.content) do
    if il.t == "LineBreak" then
      table.insert(paras, pandoc.Para(current))
      current = pandoc.Inlines {}
    else
      current:insert(il)
    end
  end
  table.insert(paras, pandoc.Para(current))
  return pandoc.Note(paras)
end

local function admonition(div, kind)
  local label = labels[kind]
  if is_markdown() then
    -- Markdown: a blockquote with the label in bold (spec §10.3)
    local blocks = pandoc.Blocks { pandoc.Para { pandoc.Strong(label) } }
    blocks:extend(div.content)
    return pandoc.BlockQuote(blocks)
  end
  if is_html() or is_epub() then
    -- a box styled by admonitions.css; the label is its first child
    div.classes:insert("admonition")
    local blocks = pandoc.Blocks {
      pandoc.Div({ pandoc.Plain { pandoc.Str(label) } }, pandoc.Attr("", { "admonition-title" })) }
    blocks:extend(div.content)
    div.content = blocks
    return div
  end
  if is_docx() then
    -- the paragraph style of the admonitions in the reference document
    local blocks = pandoc.Blocks { pandoc.Para { pandoc.Strong(label) } }
    blocks:extend(div.content)
    local attrs = { ["custom-style"] = "Admonition" }
    for k, v in pairs(div.attributes) do attrs[k] = v end
    return pandoc.Div(blocks, pandoc.Attr("", {}, attrs))
  end
  if is_typst() then
    -- a block with a thin border (dt-admonition of pdf.typ), the label in bold first;
    -- id and language stay on a Div around it, for typst.lua
    local blocks = pandoc.Blocks {
      pandoc.RawBlock("typst", "#dt-admonition["), pandoc.Para { pandoc.Strong(label) } }
    blocks:extend(div.content)
    blocks:insert(pandoc.RawBlock("typst", "]"))
    local lang = div.attributes["lang"]
    if div.identifier ~= "" or lang then
      return pandoc.Div(blocks, pandoc.Attr(div.identifier, {}, { lang = lang }))
    end
    return blocks
  end
  return nil
end

local function span(el)
  if has_class(el, "footnote") then
    return note(el)
  end
  if has_class(el, "math") then
    local tex = pandoc.utils.stringify(el.content)
    if has_class(el, "display") then
      return pandoc.Math("DisplayMath", tex)
    end
    return pandoc.Math("InlineMath", tex)
  end
end

local function div(el)
  if has_class(el, "section") then
    local lang, dir = el.attributes["lang"], el.attributes["dir"]
    local content = el.content
    if is_typst() and el.identifier ~= "" then
      content = pandoc.Blocks { pandoc.RawBlock("typst", "// dt-chapter " .. el.identifier) }
      content:extend(el.content)
    end
    if (lang or dir) and not is_markdown() then
      -- a chapter in the source language keeps its language and direction
      local attrs = {}
      if lang then attrs["lang"] = lang end
      if dir then attrs["dir"] = dir end
      return pandoc.Div(content, pandoc.Attr("", {}, attrs))
    end
    return content
  end
  for _, k in ipairs(ADMONITIONS) do
    if has_class(el, k) then
      return admonition(el, k)
    end
  end
end

local function wrap_with_id(el)
  if el.identifier ~= nil and el.identifier ~= "" then
    local id = el.identifier
    el.identifier = ""
    return pandoc.Div({ el }, pandoc.Attr(id))
  end
end

-- table of contents: h1–h3 with an id, as a list of links (Markdown, HTML) --

local function toc_entries(blocks)
  local entries = {}
  blocks:walk {
    Header = function(h)
      if h.level <= TOC_MAX_LEVEL and h.identifier ~= "" then
        local text = pandoc.Inlines(h.content):walk {
          Note = function() return {} end,
          Link = function(l) return l.content end,
        }
        table.insert(entries, { level = h.level, id = h.identifier, inlines = text })
      end
    end,
  }
  return entries
end

local function toc_list(entries)
  local root = { children = {} }
  local stack = { { level = 0, node = root } }
  for _, e in ipairs(entries) do
    while #stack > 1 and stack[#stack].level >= e.level do
      table.remove(stack)
    end
    local item = { entry = e, children = {} }
    table.insert(stack[#stack].node.children, item)
    table.insert(stack, { level = e.level, node = item })
  end
  local function to_list(items)
    local list = {}
    for _, it in ipairs(items) do
      local blocks = { pandoc.Plain { pandoc.Link(it.entry.inlines, "#" .. it.entry.id) } }
      if #it.children > 0 then
        table.insert(blocks, to_list(it.children))
      end
      table.insert(list, blocks)
    end
    return pandoc.BulletList(list)
  end
  return to_list(root.children)
end

-- the Word table of contents field, as pandoc writes it with --toc; Word fills it when
-- the document opens (updateFields of the reference document), LibreOffice with Update
local function docx_toc(title, rtl)
  local bidi = rtl and "<w:bidi />" or ""
  return pandoc.RawBlock("openxml",
    '<w:sdt><w:sdtPr><w:docPartObj><w:docPartGallery w:val="Table of Contents" />'
    .. '<w:docPartUnique /></w:docPartObj></w:sdtPr><w:sdtContent>'
    .. '<w:p><w:pPr><w:pStyle w:val="TOCHeading" />' .. bidi .. '</w:pPr>'
    .. '<w:r><w:t xml:space="preserve">' .. escape(title) .. '</w:t></w:r></w:p>'
    .. '<w:p><w:r><w:fldChar w:fldCharType="begin" w:dirty="true" />'
    .. '<w:instrText xml:space="preserve">TOC \\o "1-' .. TOC_MAX_LEVEL .. '" \\h \\z \\u</w:instrText>'
    .. '<w:fldChar w:fldCharType="separate" /><w:fldChar w:fldCharType="end" /></w:r></w:p>'
    .. '</w:sdtContent></w:sdt>')
end

local function styled(style, inlines)
  return pandoc.Div({ pandoc.Para(inlines) }, pandoc.Attr("", {}, { ["custom-style"] = style }))
end

local function front_matter(meta, blocks)
  local title = str(meta, "title")
  local author = str(meta, "author")
  local notice = str(meta, "dt-notice")
  local toc_title = str(meta, "toc-title") or "Table of Contents"
  local cover = str(meta, "dt-cover")
  local rights = str(meta, "rights")
  local entries = toc_entries(blocks)
  local front = pandoc.Blocks {}
  if cover then
    front:insert(pandoc.Para { pandoc.Image(pandoc.Inlines(title or ""), cover) })
  end
  if is_html() then
    local parts = { '<header id="title-block-header">' }
    if title then table.insert(parts, '<h1 class="title">' .. escape(title) .. '</h1>') end
    if author then table.insert(parts, '<p class="author">' .. escape(author) .. '</p>') end
    if notice then
      table.insert(parts, '<p class="notice"><em>' .. escape(notice) .. '</em></p>')
    end
    if rights then table.insert(parts, '<p class="rights">' .. escape(rights) .. '</p>') end
    table.insert(parts, '</header>')
    front:insert(pandoc.RawBlock("html", table.concat(parts, "\n")))
    if #entries > 0 then
      front:insert(pandoc.RawBlock("html", '<nav id="TOC" role="doc-toc">\n'
        .. '<p class="toc-title"><strong>' .. escape(toc_title) .. '</strong></p>'))
      front:insert(toc_list(entries))
      front:insert(pandoc.RawBlock("html", '</nav>'))
    end
  elseif is_docx() then
    if title then front:insert(styled("Title", pandoc.Inlines(title))) end
    if author then front:insert(styled("Author", pandoc.Inlines(author))) end
    if notice then front:insert(styled("Notice", pandoc.Inlines(notice))) end
    if #entries > 0 then front:insert(docx_toc(toc_title, str(meta, "dir") == "rtl")) end
  else
    -- Markdown: the title as #, the author, the notice in italics, the title of the
    -- table of contents in bold and the list of links
    if title then front:insert(pandoc.Header(1, pandoc.Inlines(title))) end
    if author then front:insert(pandoc.Para(pandoc.Inlines(author))) end
    if notice then front:insert(pandoc.Para { pandoc.Emph(pandoc.Inlines(notice)) }) end
    if #entries > 0 then
      front:insert(pandoc.Para { pandoc.Strong(pandoc.Inlines(toc_title)) })
      front:insert(toc_list(entries))
    end
  end
  front:extend(blocks)
  return front
end

local function finish(doc)
  local meta = doc.meta
  local blocks = doc.blocks
  if is_markdown() or is_html() or is_docx() then
    blocks = front_matter(meta, blocks)
  end
  for k, _ in pairs(meta) do
    if k:sub(1, 3) == "dt-" and not (k == "dt-media-dir" and is_markdown()) then
      meta[k] = nil
    end
  end
  if is_html() then
    -- the title block is in the body: the template keeps only <title>
    meta.pagetitle = meta.title
    meta.title = nil
    -- the template has no place for the rights: a meta element, as in the EPUB (§10.2)
    local rights = str(meta, "rights")
    if rights then
      meta["header-includes"] = pandoc.MetaBlocks {
        pandoc.RawBlock("html", '<meta name="dcterms.rights" content="' .. escape(rights) .. '" />') }
    end
    meta["toc-title"] = nil
  elseif is_docx() then
    -- title and author are in the body; generate writes them in docProps/core.xml
    meta.title = nil
    meta.author = nil
    meta["toc-title"] = nil
  end
  return pandoc.Pandoc(blocks, meta)
end

return {
  { Meta = function(meta) read_labels(meta) end },
  { Span = span, Div = div },
  { Figure = wrap_with_id, Table = wrap_with_id },
  { Pandoc = finish },
}
