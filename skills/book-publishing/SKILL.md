---
name: book-publishing
description: Publish one book as three independent builds (print PDF via ConTeXt LMTX, EPUB 3, and an Astro webbook) from a single source, then package them into a per-language release. Use when building outputs, preparing a release, deciding where content vs presentation belongs, or when someone proposes changing the publishing toolchain.
---

# Book publishing — one source, three independent builds

Read [`../../SCHEMA.md`](../../SCHEMA.md) first: it is the contract for
`content/<lang>/book.json`. Everything below assumes it.

Also read [`../book-structuring/SKILL.md`](../book-structuring/SKILL.md) for how
the source gets stabilised before anything is published.

## The architecture, and why it is shaped this way

```
content/<lang>/book.json          ← single source of truth (SSOT)
        │
        ├── build_pdf.py    → ConTeXt LMTX  → pdf/<slug>-<lang>.pdf
        ├── build_epub.py   → EPUB 3        → epub/<slug>-<lang>-<ver>.epub
        ├── build_site.py   → Astro         → site/dist/
        └── build_release.py→ release/<slug>-<ver>/{epub,pdf,site,SHA256SUMS,RELEASE.md}
```

Three **independent converters** reading one source. Never derive one output
from another: scraping the built website to make an EPUB (or vice versa)
couples them, so a theme change silently corrupts the e-book.

### Engine independence is a hard rule

EPUB and PDF must not depend on `npm run build`. A broken node_modules must
never stop a print release, and a ConTeXt failure must never stop the webbook.
Each converter is runnable on its own:

```
python3 tools/build_epub.py  --repo <r> [--lang ar]
python3 tools/build_pdf.py   --repo <r> [--lang ar]
python3 tools/build_site.py  --repo <r]
python3 tools/build_release.py --repo <r> --validate
```

### Presentation lives in the output layer

`content/` holds text and structure only. No HTML, no Markdown markup, no TeX,
no MDX, no React/Astro components — see SCHEMA.md §0. If a heading needs to be
bigger in print and smaller on the web, that is a change to the converter, not
to the book.

## The three builds

| output | engine | what it is for | verified by |
|---|---|---|---|
| **PDF** | ConTeXt LMTX | print / citable edition; keeps original page markers in the margin | render pages to PNG and **look at them** — an exit code proves nothing |
| **EPUB 3** | `build_epub.py` | Kindle, Kobo, Apple Books, فیدیبو/طاقچه | `epubcheck` must report **0 errors** |
| **Webbook** | Astro | online/mobile reading, search, dark mode | open it in a browser; check RTL, footnotes, TOC |

Each language is independent: `masar-al-shia-ar-1.0.0.epub` and
`masar-al-shia-ar-1.0.0.pdf` ship together; a second language adds its own pair
plus its own routes in `site/`.

## Release procedure

```bash
python3 tools/pipeline.py status --repo <r>      # must say published
python3 tools/build_release.py --repo <r> --validate
```

`build_release.py` refuses to produce a release if:
- the EPUB fails `epubcheck`
- the PDF is missing or suspiciously small
- `site/dist/index.html` is missing

It also asserts that chapter count, footnote count and page-marker count match
across source / EPUB / site before writing `SHA256SUMS` and `RELEASE.md`.

`RELEASE.md` must carry the standing notice: publication is not endorsement.

## When the source must change after a release

Translators and converters key off block indices. If structure changes, every
affected translation is invalidated:

1. Say so explicitly — do not silently regenerate.
2. Re-run `extract → preprocess → qa → publish`.
3. Old `segments.json` is archived (`*.stale`), never mixed with the new.
4. Rebuild all three outputs and re-cut the release with a new version.

## Rollout discipline

**Do not run this across all 50 repositories until the pipeline is proven.**

1. Stabilise on a few **light** repos (single volume, < ~500 KB).
2. Actually evaluate: render the PDF, run `epubcheck`, open the site, compare
   chapter/footnote/page-marker counts across the three outputs.
3. Fix what is broken, rebuild, re-measure.
4. Only then roll out to the rest, reporting per repository.

Mass execution before stabilisation wastes tokens *and* multiplies any bug
across every book — undoing it costs more than doing it right the first time.

## About toolchain changes

Proposals to switch engines (e.g. Pandoc + Lua filters instead of the current
converters, or Markdown as the source instead of JSON) are welcome, but:

- they are a **migration**, not a tweak: the current ConTeXt/EPUB path is
  verified on real books with `epubcheck` at 0 errors.
- evaluate them on **one light repo first**, with the same measurements
  (epubcheck errors, rendered pages, cross-output counts).
- record the verdict in `SCHEMA.md` before touching the other repositories.
- never migrate the source format and the output engine at the same time.
