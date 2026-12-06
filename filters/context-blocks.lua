--[[
  filters/context-blocks.lua — PROTOTYPE, NOT WIRED INTO ANY BUILD.

  Status: skeleton only. The production PDF path is tools/build_pdf.py, which
  reads content/<lang>/book.json directly and is verified (epubcheck-clean
  EPUB + rendered PDF pages). This filter exists to evaluate an ALTERNATIVE
  toolchain — Pandoc -> ConTeXt — on ONE light repository before any decision
  is made. See skills/book-publishing/SKILL.md, "About toolchain changes".

  It is deliberately not referenced by any script yet.

  Purpose
  -------
  Map the semantic blocks defined in SCHEMA.md onto ConTeXt environments, so
  that a Pandoc-produced document can be typeset without any output-specific
  markup living in the book's content.

  The block vocabulary must stay in lock-step with SCHEMA.md: adding a block
  here without adding it to SCHEMA.md (and to the EPUB and web converters) is
  a bug, because the three outputs would then disagree.
]]

local List = require("pandoc.List")

-- SCHEMA.md §2 — the only blocks that exist.
-- key = the Div class used in source, value = how ConTeXt should wrap it.
local CTX_ENV = {
  quote       = { start = "\\startquotation",   stop = "\\stopquotation" },
  multiquote  = { start = "\\startmultipquote", stop = "\\stopmultipquote" },
  ["callout-note"]   = { start = "\\startnote",   stop = "\\stopnote" },
  ["callout-warning"] = { start = "\\startwarning", stop = "\\stopwarning" },
}

-- page markers are not prose: they are citation anchors and must survive as
-- such (SCHEMA.md §2.2).
local function is_page_marker(div)
  return div.classes:includes("page") or div.attributes["type"] == "page"
end

function Div(div)
  if is_page_marker(div) then
    local n = div.attributes["n"] or div.identifier or ""
    return pandoc.RawBlock("context",
      "\\righttoleft\\inmargin{\\tfx " .. n .. "}")
  end

  local env = nil
  for _, cls in ipairs(div.classes) do
    if CTX_ENV[cls] then env = CTX_ENV[cls]; break end
  end
  if not env then
    -- Unknown class: keep the content, never drop it, and say so loudly so
    -- the schema drift is visible instead of silent data loss.
    io.stderr:write("[context-blocks] unknown block class, passing through: "
      .. table.concat(div.classes, ", ") .. "\n")
    return nil
  end

  local inner = pandoc.write(pandoc.Pandoc(div.content), "context")
  return pandoc.RawBlock("context",
    env.start .. "\n" .. inner .. "\n" .. env.stop)
end

-- Footnotes must reach ConTeXt as real footnotes, not as literal "(1)" text.
function Note(note)
  return pandoc.RawInline("context",
    "\\footnote{" .. pandoc.utils.stringify(note.content) .. "}")
end
