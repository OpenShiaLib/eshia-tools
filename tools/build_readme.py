#!/usr/bin/env python3
"""Generate the standard README.md for a book repository from book.yml.

Everything shown here comes from the repository's own metadata and from the
canonical text — nothing is invented, and no judgement about the content is
expressed (AGENTS.md rule 3). The standing "publication is not endorsement"
notice is required on public output (rule 4).

  python3 tools/build_readme.py --repo <r> [--lang ar] [--dry-run]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402
import lang_branch  # noqa: E402

ACCOUNT = "OpenShiaLib"
LANG_NAME = {"ar": "Arabic", "fa": "Persian", "ur": "Urdu", "en": "English",
             "fr": "French", "es": "Spanish", "pt": "Portuguese",
             "ru": "Russian", "zh": "Chinese", "hi": "Hindi", "ja": "Japanese", "id": "Indonesian"}


def badge(label: str, value: str, colour: str) -> str:
    def esc(s: str) -> str:
        return s.replace("-", "--").replace("_", "__").replace(" ", "%20")
    return (f"https://img.shields.io/badge/"
            f"{esc(label)}-{esc(value)}-{colour}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--lang", help="source language (default: from book.yml)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    repo = Path(a.repo)
    yml = yaml.safe_load((repo / "book.yml").read_text(encoding="utf-8"))
    slug = yml.get("slug") or repo.name
    lang = (a.lang or lang_branch.source_lang(repo)).lower()
    title_en = (yml.get("title") or {}).get("en") or slug
    title_orig = (yml.get("title") or {}).get("original") or ""
    author = (yml.get("author") or {}).get("original") or ""
    volumes = yml.get("volume_count", 1)
    status = yml.get("status", "raw-source")
    licence = str(yml.get("license", "")).split("(")[0].strip()
    prov = yml.get("provenance") or {}
    origin = str(prov.get("origin") or "").strip()
    is_tarid = (origin.lower() == "tarid") or (
        str(yml.get("source_id") or "").lower() == "tarid"
    )
    is_independent = (origin.lower() == "independent") or (
        str(yml.get("source_id") or "").lower() == "independent"
    )
    is_curated = is_tarid or is_independent
    source_format = str(prov.get("source_format") or "").strip()

    book = bookio.load_book(repo, lang)
    chs = book.get("chapters") or []
    blocks = [b for c in chs for b in (c.get("blocks") or [])
              if isinstance(b, dict)]
    paras = [b for b in blocks if b.get("type") == "p"]
    notes = sum(len(b.get("footnotes") or []) for b in blocks)
    pages = len([b for b in blocks if b.get("type") == "page"]) + sum(
        len(b.get("pages") or []) for b in blocks)
    words = sum(len((b.get("text") or "").split()) for b in blocks)

    langs = bookio.available_langs(repo)
    others = [l for l in langs if l != lang]
    homepage = f"https://{ACCOUNT}.github.io/{slug}/"

    status_colour = {"published": "brightgreen", "raw-source": "orange"}.get(
        status, "lightgrey")

    L: list[str] = []
    a_ = L.append

    a_(f"# {title_en}")
    a_("")
    if title_orig:
        a_(f"*{title_orig}*")
        a_("")
    origin_badge = (f"![origin]({badge('origin', 'Tarid', 'purple')}) "
                    if is_tarid else
                    f"![origin]({badge('origin', 'Independent', 'teal')}) "
                    if is_independent else "")
    a_(f"![status]({badge('status', status, status_colour)}) "
       f"{origin_badge}"
       f"![licence]({badge('licence', licence.replace(' ', '%20')[:24] or 'free', 'blue')}) "
       f"![source language]({badge('source', LANG_NAME.get(lang, lang), 'orange')}) "
       f"![volumes]({badge('volumes', str(volumes), '9cf')})")
    a_("")
    if is_tarid:
        a_(f"**{title_en}** — a free-licence reference edition of the original "
           f"text from the **Tarid** collection *(distinct from the "
           f"Ghaemiyeh digital library)*, "
           f"published so researchers can verify claims against the book "
           f"itself.")
        a_("")
        a_("- **Source origin:** Tarid (not Ghaemiyeh)")
    elif is_independent:
        a_(f"**{title_en}** — a free-licence reference edition of an "
           f"independent Persian text *(distinct from the Ghaemiyeh and "
           f"Tarid collections)*, "
           f"published so researchers can verify claims against the book "
           f"itself.")
        a_("")
        a_("- **Source origin:** Independent Persian edition")
    else:
        a_(f"**{title_en}** — a free-licence reference edition of the original "
           f"text, published so researchers can verify claims against the book "
           f"itself.")
        a_("")
        if author:
            a_(f"- **Author:** {author}")
    a_(f"- **Source language:** {LANG_NAME.get(lang, lang)} (`{lang}`)")
    a_(f"- **Volumes:** {volumes}")
    a_(f"- **Status:** `{status}`")
    a_("")
    a_(f"> **[Read online →]({homepage})**")
    a_("")
    a_("---")
    a_("")
    a_("## What this is — and what it is not")
    a_("")
    a_("This repository is a **neutral reference archive**. It reproduces "
       "the source text so that researchers can **verify facts against the "
       "book itself**.")
    a_("")
    a_("It is **not** approval of the content, a recommendation to believe "
       "or act on it, a judgement about any school or person, or any form "
       "of censorship. **Publication is not endorsement.**")
    a_("")
    a_("## At a glance")
    a_("")
    a_("| | |")
    a_("|---|---|")
    if is_tarid:
        a_("| Source origin | Tarid (not Ghaemiyeh) |")
    elif is_independent:
        a_("| Source origin | Independent Persian edition |")
    a_(f"| Source language | {LANG_NAME.get(lang, lang)} (`{lang}`) |")
    if not is_curated and author:
        a_(f"| Author | {author} |")
    a_(f"| Volumes | {volumes} |")
    a_(f"| Chapters | {len(chs):,} |")
    a_(f"| Paragraphs | {len(paras):,} |")
    a_(f"| Footnote references | {notes:,} |")
    if not is_curated or pages > 0:
        a_(f"| Original print pages | {pages:,} |")
    a_(f"| Words | {words:,} |")
    a_(f"| Languages in this repository | {', '.join('`'+l+'`' for l in langs)} |")
    a_("")
    a_("Numbers are counted from `content/"
       f"{lang}/book.json`, the single source of truth for every build.")
    a_("")

    if others:
        a_("## Translations")
        a_("")
        for l in others:
            br = f"lang/{l}" if l in lang_branch.lang_branches(repo) else "main"
            a_(f"- `{l}` ({LANG_NAME.get(l, l)}) — on branch `{br}`")
        a_("")
        a_("Languages that are not translated yet appear on the site as "
           "an explicit \"not translated yet\" page rather than falling back "
           "to the source text.")
        a_("")

    if is_curated and status == "published":
        dl_base = f"https://github.com/{ACCOUNT}/{slug}/releases/latest/download"
        a_("## Downloads")
        a_("")
        a_(f"Pre-built binaries are published to GitHub Releases "
           f"([`latest-exports`](https://github.com/{ACCOUNT}/{slug}/releases/latest)):")
        a_("")
        if len(langs) > 1:
            pref = [lang] + (["en"] if "en" in langs and "en" != lang else [])
            pref += [l for l in ["ar", "ur", "fr", "es", "pt", "ru", "zh", "hi", "ja", "id"]
                     if l in langs and l not in pref]
            pref += sorted(l for l in langs if l not in pref)
            a_("| Lang | EPUB 3 | Print PDF | Read online |")
            a_("|---|---|---|---|")
            for l in pref:
                label = f"`{l}` (source)" if l == lang else f"`{l}`"
                ep = f"{slug}-{l}.epub"
                pf = f"{slug}-{l}.pdf"
                a_(f"| {label} | [`{ep}`]({dl_base}/{ep}) | "
                   f"[`{pf}`]({dl_base}/{pf}) | [{l}]({homepage}{l}/) |")
        else:
            ep = f"{slug}-{lang}.epub"
            pf = f"{slug}-{lang}.pdf"
            a_(f"- **EPUB 3:** [`{ep}`]({dl_base}/{ep})")
            a_(f"- **Print PDF:** [`{pf}`]({dl_base}/{pf})")
        a_("")

    a_("## Builds")
    a_("")
    a_("Three independent outputs, all generated from the same "
       "`content/<lang>/book.json` — none is derived from another:")
    a_("")
    a_("```bash")
    a_("python3 tools/build_site.py  --repo . --engine starlight   # webbook")
    a_("python3 tools/build_epub.py   --repo .                     # EPUB 3")
    a_("python3 tools/build_pdf.py    --repo .                     # print PDF")
    a_("python3 tools/build_release.py --repo .                    # package")
    a_("```")
    a_("")
    a_("Quality gates before any of them run:")
    a_("```bash")
    a_("python3 tools/qa_source.py --repo .        # QA report")
    a_("python3 tools/pipeline.py publish --repo .  # refuses on blocking issues")
    a_("```")
    a_("")
    a_("## Repository layout")
    a_("")
    a_("```")
    if is_tarid and source_format == "context-lmtx":
        a_("source/            original Tarid ConTeXt (.ctx) files, never modified")
    elif is_tarid:
        a_("source/            sanitized Tarid source snapshot, never modified")
    elif is_independent:
        a_("source/            sanitized source snapshot, never modified")
    else:
        a_("source/            original EPUB files, never modified")
    a_(f"content/{lang:<11} canonical text (book.json) — the single source")
    if lang != "en":
        a_("content/en/        reference English translation")
    a_("glossary.yml       book-specific terms (merged under the collection glossary)")
    a_("clarify.yml        approved readability clarifications")
    a_("site/              Astro Starlight webbook (build output in site/dist)")
    a_("epub/ pdf/ release/   generated, git-ignored")
    a_("```")
    a_("")
    a_("Large books are **sharded** into `content/<lang>/parts/` with a "
       "light `manifest.json` instead of one oversized file — **Git LFS is "
       "not used** (AGENTS.md rule 10).")
    a_("")
    a_("## Rules")
    a_("")
    a_("Read before changing anything:")
    a_("")
    a_("- [`PURPOSE.md`](PURPOSE.md) — the charter")
    a_("- [`AGENTS.md`](AGENTS.md) — operational rules (incl. the reading-flow,")
    a_("  dual-layer text, no-LFS and language-branch rules)")
    a_("- [`SCHEMA.md`](SCHEMA.md) — the `book.json` contract")
    a_("")
    a_("## Licence")
    a_("")
    a_(f"{licence}. Redistribution is permitted under the terms recorded in "
       "`book.yml`; verify per volume before redistribution.")
    a_("")
    a_("---")
    a_("")
    a_(f"*Generated by `tools/build_readme.py` from `book.yml` and "
       f"`content/{lang}/book.json`.*")

    text = "\n".join(L) + "\n"
    if a.dry_run:
        print(text)
        return 0
    (repo / "README.md").write_text(text, encoding="utf-8")
    print(f"[readme] {repo.name}: README.md written "
          f"({len(chs)} chapters, {words:,} words)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
