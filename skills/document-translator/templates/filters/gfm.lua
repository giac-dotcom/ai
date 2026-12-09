-- Markdown (GFM) result (spec §10.4).
--   gfm loses the ids and GitHub ignores {#id}: a raw <a id="…"></a> block goes before
--   every link destination, headings included, and before every Div that carries an id.
--   The start of the document (cover, title block, table of contents as a list of links
--   to those anchors) comes from common.lua (spec §10.1, §10.3).
--   Images of media/ point to the <name>-media/ folder next to the .md (spec §10.6).
--   The dt-* metadata are read here and do not reach the YAML block.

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

local function anchor_block(id)
  return pandoc.RawBlock("html", '<a id="' .. escape(id) .. '"></a>')
end

local function anchor_inline(id)
  return pandoc.RawInline("html", '<a id="' .. escape(id) .. '"></a>')
end

local function anchors(media_dir)
  return {
    Blocks = function(blocks)
      local out = pandoc.Blocks {}
      for _, b in ipairs(blocks) do
        if b.t == "Header" and b.identifier ~= "" then
          out:insert(anchor_block(b.identifier))
          b.identifier = ""
          out:insert(b)
        elseif b.t == "Div" and b.identifier ~= "" then
          out:insert(anchor_block(b.identifier))
          b.identifier = ""
          if #b.classes == 0 and #b.attributes == 0 then
            out:extend(b.content)
          else
            out:insert(b)
          end
        elseif b.t == "Figure" then
          -- gfm has no figures: the image, then the caption in italics
          if b.identifier ~= "" then out:insert(anchor_block(b.identifier)) end
          out:extend(b.content)
          local caption = pandoc.utils.blocks_to_inlines(b.caption.long)
          if #caption > 0 then out:insert(pandoc.Para { pandoc.Emph(caption) }) end
        else
          out:insert(b)
        end
      end
      return out
    end,
    Span = function(s)
      if s.identifier ~= "" then
        local id = s.identifier
        s.identifier = ""
        if #s.content == 0 and #s.classes == 0 and #s.attributes == 0 then
          return anchor_inline(id)
        end
        return { anchor_inline(id), s }
      end
    end,
    Image = function(img)
      if media_dir and img.src:sub(1, 6) == "media/" then
        img.src = media_dir .. "/" .. img.src:sub(7)
        return img
      end
    end,
  }
end

function Pandoc(doc)
  local meta = doc.meta
  local body = doc.blocks:walk(anchors(str(meta, "dt-media-dir")))
  for k, _ in pairs(meta) do
    if k:sub(1, 3) == "dt-" or k == "toc-title" then meta[k] = nil end
  end
  return pandoc.Pandoc(body, meta)
end
