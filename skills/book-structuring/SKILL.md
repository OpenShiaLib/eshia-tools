---
name: book-structuring
description: Turn a raw EPUB extraction of a religious/classical book into stable, publishable content. Use when cleaning structure, splitting or merging paragraphs, fixing footnotes/references, preparing a book for web/PDF/ebook output, or deciding whether a book may move to the translation stage. Enforces the stage order and forbids wording changes.
---

# Structuring a book for publication

You are making a messy calibre EPUB extraction **stable**. Everything downstream —
the static site, the ConTeXt PDF, the ebook, and every translation — consumes the
same `content/<lang>/book.json`. A structural fix made *after* translation
invalidates paid-for translation, so structure is settled **first**.

## Stage order (never reorder)

```
extract_epub.py  →  preprocess.py  →  qa_source.py  →  publish  →  site/pdf  →  translate
     raw             structural         blocking          gate       build        LAST
                     cleanup             findings
```

- `tools/pipeline.py status --repo <r>` shows where a book stands.
- `tools/pipeline.py publish --repo <r>` flips the source to `published`;
  it refuses while any BLOCKING QA finding remains.
- `tools/translate.py` refuses to run unless the source is `published`.
  Use `--force` only to demonstrate the gate, never for real work.

## The one invariant: wording is never yours to change

You may **move, split, merge, drop, or re-label** structure. You may not
reword, translate, summarise, "improve", soften, or complete a sentence.

Before any edit, be able to answer: *does every word of the original still
appear in the output?* `preprocess.py` proves this with a token ledger —
every removed token must be explainable (exact duplicate heading, junk
marker, whitespace). An unexplained delta is an abort, not a judgement call.

If a rule cannot justify a change, **leave the text and report it**.

## Paragraph rules

Paragraphs must be **clean and output-neutral** so one source feeds web, PDF
and ebook without rewrites.

- **One semantic unit per `p`.** A hadith, an authorial remark, a chain of
  transmission, a Qur'an citation with its gloss. Roughly 40–400 characters.
  Split when a paragraph carries two independent units; merge when a unit was
  broken by a page boundary in the original.
- **No markup in the text.** No HTML tags, no TeX, no Markdown, no
  `**`/`*`/`#`. Emphasis, if the source has it, becomes a separate block or
  is dropped as structure — never inline syntax that one output would render
  and another would print literally.
- **No hard-wrapped lines.** The original's line breaks are a print artifact;
  a paragraph is one logical flow. Keep only paragraph-level breaks.
- **Numbers and citation markers stay literal:** `(1)` footnote markers,
  `10-` hadith numbering, verse references, `ص: 94` page markers. Outputs
  turn them into superscripts, margin notes, or anchors — they never get
  rewritten into words.
- **Direction lives in metadata, not in the text.** `book.json` carries
  `direction: rtl|ltr`. Never reverse, pad, or insert LRM/RLM marks into the
  text to "fix" alignment.
- **Footnotes travel with their paragraph** in `footnotes: [{ref, text}]`.
  The `(N)` marker stays in the paragraph text. A footnote whose `ref` has no
  matching marker in the text is an orphan — drop it or report it; never
  invent a marker.

## Block vocabulary (keep it small and stable)

| type | meaning | notes |
|---|---|---|
| `p` | paragraph | carries `footnotes`, optional `n` for hadith number |
| `h` | heading inside a chapter | `level` 1–6; do not duplicate the chapter title |
| `page` | original print page number | `n`; keep — citations depend on it |
| `hr` | unit separator | between hadiths/entries |
| `image` | figure | `media` path + `alt`; placeholder text becomes `alt` |

Everything else is metadata and must not be smuggled into `blocks`.

## Structural defects you will actually meet

- **Stranded text:** bare text nodes directly under `<body>` or inside a
  `<div>` that also has element children. The extractor's `BlockBuilder`
  historically dropped these — verify with `qa_source.py` (`loss%`). Fix the
  extractor, do not hand-patch one file.
- **Chapter title repeated as the first paragraph.** Drop the paragraph only
  when it is an *exact* match of the chapter heading; otherwise keep it.
- **Tiny chapters** (≤2 blocks) and **back-matter chapters** (publisher
  blurb, colophon). Decide *keep* or *mark*, do not silently delete — record
  the decision.
- **Junk paragraphs:** `-`, `Unknown`, `undefined`. Drop them.
- **Footnote orphans** in both directions: reference without body, body
  without reference.
- **Mojibake** (`U+FFFD`), control characters, byte-order marks. Strip the
  control characters; **report** replacement characters instead of guessing
  what the byte should have been.

## Verification is part of the job

1. `python3 tools/preprocess.py --repo <r> --dry-run` — read the ledger.
2. `python3 tools/qa_source.py --repo <r>` — Blocking must reach 0.
   The report lands at `content/<lang>/qa-report.md`.
3. `python3 tools/pipeline.py publish --repo <r>` — only then is the source
   stable.
4. Rebuild `site/` and `pdf/` from the stable source **before** translating.

Never claim a book is ready because the extraction "looks fine". The QA
report is the evidence; a nonzero blocking count means not ready.

## Coordination with the other agents

- `glossary.yml` (book) + `glossary/global.yml` (collection) govern
  terminology. The **collection glossary wins** on any shared term, so a book
  cannot drift from the other 49.
- Translation reads the same `content/<lang>/book.json` you produced; block
  indices and content hashes must stay stable once published.
- If you must change structure after publishing, say so explicitly: the
  affected translations have to be invalidated and redone.
