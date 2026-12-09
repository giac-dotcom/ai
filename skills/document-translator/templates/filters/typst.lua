-- Filter of the PDF (spec §10.4), after common.lua, for pandoc's Typst writer.
--   lang on span and div      -> text(lang: …): the Typst writer of pandoc 3.9 drops it;
--                                Typst takes the direction from the language, and this
--                                filter never writes text(dir: …) (Typst panic #8667)
--   id on any element         -> a label: headings and divs keep the one pandoc writes,
--                                every other id becomes an anchor at its place: #box[]<id>
--                                in a line, #metadata(none)<id> before a block (a bare
--                                label would attach to the element before it, or be
--                                dropped)
--   link to a missing label   -> its text: no missing label reaches Typst, where it
--                                would stop the compilation (§9.6)
--   img src media/…           -> /media/…: Typst resolves it from the root, the work folder
--   table without widths      -> columns of equal width, as wide as the column
-- The script "hani" of a CJK result language is set by templates/pdf.typ (Typst #7396).
-- Arabic is justified by widening the spaces: Typst 0.15.2 inserts no kashida (a
-- declared limit).

local labels = {}

local function typst_string(s)
  return '"' .. s:gsub('\\', '\\\\'):gsub('"', '\\"') .. '"'
end

-- a label in markup: <id> when Typst accepts the characters, otherwise label("…")
local function label(id)
  if id:match("^[%w_%-%.:]+$") then
    return "<" .. id .. ">"
  end
  return "#label(" .. typst_string(id) .. ")"
end

-- an anchor inside a line: an empty box, whose position is the top of its line
local function anchor(id)
  return "#box[]" .. label(id)
end

-- an anchor before a block: invisible metadata, which adds no line of its own
local function block_anchor_markup(id)
  return "#metadata(none)" .. label(id)
end

local function lang_of(el)
  local lang = el.attributes and el.attributes["lang"]
  if lang and lang ~= "" then return lang end
  return nil
end

-- 1. the ids that will be labels in the Typst document

local function collect(el)
  if el.identifier and el.identifier ~= "" then
    labels[el.identifier] = true
  end
end

-- 2. anchors, languages, images, tables

local function inline_anchor(el)
  if el.identifier and el.identifier ~= "" then
    local id = el.identifier
    el.identifier = ""
    return pandoc.Inlines { pandoc.RawInline("typst", anchor(id)), el }
  end
end

local function span(el)
  local out = pandoc.Inlines {}
  if el.identifier ~= "" then
    out:insert(pandoc.RawInline("typst", anchor(el.identifier)))
    el.identifier = ""
  end
  local lang = lang_of(el)
  if lang then
    out:insert(pandoc.RawInline("typst", "#text(lang: " .. typst_string(lang) .. ")["))
    out:extend(el.content)
    out:insert(pandoc.RawInline("typst", "]"))
  else
    out:extend(el.content)
  end
  return out
end

local function image(el)
  if el.src:sub(1, 6) == "media/" then
    el.src = "/" .. el.src
  end
  return inline_anchor(el) or el
end

local function div(el)
  local lang = lang_of(el)
  if not lang then return nil end
  -- a scoped set rule: the blocks keep their own rendering; pandoc writes the label
  -- of the div, if any, on a block around them
  local blocks = pandoc.Blocks {
    pandoc.RawBlock("typst", "#[#set text(lang: " .. typst_string(lang) .. ")") }
  blocks:extend(el.content)
  blocks:insert(pandoc.RawBlock("typst", "]"))
  el.attributes["lang"] = nil
  el.attributes["dir"] = nil
  el.content = blocks
  if el.identifier == "" then
    return blocks
  end
  return el
end

local function block_anchor(el)
  if el.identifier and el.identifier ~= "" then
    local id = el.identifier
    el.identifier = ""
    return pandoc.Blocks { pandoc.RawBlock("typst", block_anchor_markup(id)), el }
  end
end

local function table(el)
  local all_default = true
  for _, spec in ipairs(el.colspecs) do
    if spec[2] ~= nil and spec[2] ~= pandoc.ColWidthDefault and spec[2] ~= 0 then
      all_default = false
    end
  end
  if all_default and #el.colspecs > 0 then
    local w = 1 / #el.colspecs
    for i, spec in ipairs(el.colspecs) do
      el.colspecs[i] = { spec[1], w }
    end
  end
  return block_anchor(el) or el
end

-- 3. links whose destination is not a label

local function link(el)
  local target = el.target
  if target:sub(1, 1) == "#" and not labels[target:sub(2)] then
    return el.content
  end
end

return {
  { Header = collect, Div = collect, Span = collect, Image = collect, Link = collect,
    Code = collect, CodeBlock = collect, Table = collect, Figure = collect },
  { Span = span, Image = image, Code = inline_anchor, Link = inline_anchor },
  { Div = div, CodeBlock = block_anchor, Table = table, Figure = block_anchor },
  { Link = link },
}
