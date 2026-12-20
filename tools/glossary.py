#!/usr/bin/env python3
"""Book glossary (دایرهٔ لغات) management.

Two layers:
  * global : /home/seyal/Eshia/glossary/global.yml   (collection-wide terms)
  * book   : <repo>/glossary.yml                      (this book's own terms)

A book entry with the same `source` as a global one overrides it (the book's
context-specific rendering wins). Everything else merges.

Commands:
  load    --repo R                 print the merged glossary
  validate --repo R                check every term has all target languages
  extract --repo R [--force]       AI: mine candidate terms from the book,
                                   write <repo>/glossary.draft.yml for review

Nothing is ever auto-accepted into glossary.yml — drafts need a human (or a
deliberate `accept` step) because term choices are editorial decisions.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402
from aiclient import STRONG_MODEL, generate  # noqa: E402

ORG = Path("/home/seyal/Eshia")
GLOBAL = ORG / "glossary" / "global.yml"
LANGS = ["en", "fa", "ar", "fr", "es", "pt", "ru", "zh", "hi", "ur", "ja", "id"]


# ------------------------------------------------------------------ load

def _read_yaml(p: Path) -> dict:
    if not p.exists():
        return {}
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise SystemExit(f"{p}: expected a mapping at top level")
    return data


def load_merged(repo: Path) -> tuple[list[dict], dict, list[str]]:
    """Return (merged_terms, policy, warnings).

    Precedence: the collection-wide glossary WINS.

    All 50 books must render a shared term identically (that is the whole
    point of لغت‌نامهٔ سراسری), so a book entry that repeats a global source
    term is dropped rather than allowed to drift. A book only ever *adds*
    terms the collection does not already fix.
    """
    g = _read_yaml(GLOBAL)
    b = _read_yaml(repo / "glossary.yml")

    terms: dict[str, dict] = {}
    warnings: list[str] = []

    for t in g.get("terms", []):
        src = t.get("source")
        if src:
            terms[src] = dict(t, _layer="global")

    for t in b.get("terms", []):
        src = t.get("source")
        if not src:
            warnings.append("book glossary: entry without `source` skipped")
            continue
        if src in terms:
            warnings.append(
                f"book glossary: `{src}` duplicates the collection-wide term "
                f"— kept the global rendering for cross-book consistency")
            continue
        terms[src] = dict(t, _layer="book")

    policy = dict(g.get("policy") or {})
    policy.update(b.get("policy") or {})
    return list(terms.values()), policy, warnings


def entries_for_text(terms: list[dict], text: str,
                     langs: list[str] | None = None) -> list[dict]:
    """Glossary entries whose source term actually occurs in `text`.

    Matching is diacritic- and variant-aware (see textutil): the book is fully
    vowelled while glossary sources are written plain.

    Where two terms overlap, the LONGEST one wins. `القرآن` sits inside
    `القرآن المبين`, and requiring both renderings at once pushes the model
    into a blend like "Manifest Holy Qur'an". The specific term is what the
    author wrote; the shorter one adds nothing.
    """
    from textutil import find_spans
    langs = langs or LANGS
    hits = []
    for t in terms:
        candidates = [t.get("source") or ""] + list(t.get("variants") or [])
        matched, spans = None, []
        for cand in candidates:
            if not cand:
                continue
            sp = find_spans(text, cand)
            if sp and (matched is None or len(cand) > len(matched)):
                matched, spans = cand, sp
        if not matched:
            continue
        render = (t.get("render") or {}).get(langs[0])
        hits.append({"source": t.get("source"), "matched": matched,
                     "render": render, "note": t.get("note", ""),
                     "kind": t.get("kind", ""), "_spans": spans})

    # longest match wins where two different terms cover the same characters
    accepted: list[dict] = []
    dropped: set[int] = set()
    for h in sorted(hits, key=lambda h: -len(h["matched"])):
        if any(_overlaps(h["_spans"], a["_spans"]) for a in accepted):
            dropped.add(id(h))
        else:
            accepted.append(h)
    for h in hits:
        h.pop("_spans", None)
    return [h for h in hits if id(h) not in dropped]


def _overlaps(a: list[tuple[int, int]], b: list[tuple[int, int]]) -> bool:
    return any(s1 < e2 and s2 < e1 for s1, e1 in a for s2, e2 in b)


# --------------------------------------------------------------- validate

def validate(repo: Path) -> int:
    terms, _, warnings = load_merged(repo)
    problems = []
    for w in warnings:
        print(f"WARN  {w}")
    for t in terms:
        src = t.get("source", "?")
        render = t.get("render") or {}
        missing = [l for l in LANGS if l not in render or not str(render[l]).strip()]
        if missing:
            problems.append(f"{src}: missing renderings for {missing}")
        kind = t.get("kind")
        if kind and kind not in {"concept", "name", "title", "formula",
                                 "refrain"}:
            problems.append(f"{src}: unknown kind {kind!r}")
    print(f"glossary: {len(terms)} terms "
          f"({sum(1 for t in terms if t.get('_layer')=='book')} book-only, "
          f"{sum(1 for t in terms if t.get('_layer')=='global')} from the "
          f"collection-wide glossary)")
    if problems:
        print(f"PROBLEMS ({len(problems)}):")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"OK: all terms have all {len(LANGS)} target languages")
    return 0


# ---------------------------------------------------------------- extract

EXTRACT_PROMPT = """You are building the terminology circle (دایرهٔ لغات) for a \
book so that it can be translated consistently.

The book is: {title} (source language: {lang})
Extracted statistics: {stats}

TASK
Identify the {n} most important terms that need a FIXED translation across the \
whole book. Prioritise in this order:
  1. recurring technical concepts of kalaam/fiqh/usul that a reader must see
     rendered the same way every time
  2. proper names (author, narrators, scholars cited) needing a fixed
     transliteration
  3. fixed formulae, honorifics, Qur'anic/hadith refrains
  4. words whose meaning shifts by context and would otherwise be translated
     inconsistently

RULES
- Only include terms that actually occur in the supplied excerpts.
- `source` must be the EXACT Arabic/Persian string as it appears.
- `render` must contain ALL of these 10 languages: {langs}
- Keep renderings concise (a term, not a sentence).
- Do not include terms already handled by common sense (e.g. "کتاب" = book)
  unless they are genuinely ambiguous in this book.

OUTPUT
Return ONLY a JSON array. Each element:
  {{"source": "...", "kind": "concept|name|title|formula|refrain",
    "note": "why this term needs fixing (1 line, English)",
    "render": {{"en":"...","fa":"...","ar":"...","fr":"...","es":"...",
                "pt":"...","ru":"...","zh":"...","hi":"...","ur":"..."}}}}

BOOK EXCERPTS (first paragraphs of several chapters):
{excerpts}
"""


def extract_terms(repo: Path, n: int = 40, force: bool = False) -> int:
    draft = repo / "glossary.draft.yml"
    if draft.exists() and not force:
        print(f"draft already exists: {draft} (use --force to regenerate)")
        return 1

    bookyml = (repo / "book.yml").read_text(encoding="utf-8")
    m = re.search(r'^language:\s*"?([a-zA-Z-]+)"?\s*$', bookyml, re.M)
    src_lang = (m.group(1) if m else "ar").lower()
    try:
        book = bookio.load_book(repo, src_lang)
    except bookio.BookError as exc:
        print(f"{exc} — run extract_epub.py first")
        return 1
    # sample spread across chapters so we see the whole vocabulary
    excerpts = []
    chapters = book["chapters"]
    step = max(1, len(chapters) // 12)
    for ch in chapters[::step][:12]:
        paras = [b["text"] for b in ch["blocks"]
                 if b["type"] == "p" and b.get("text")][:4]
        if paras:
            excerpts.append(f"## {ch['title']}\n" + "\n".join(paras))
    excerpts = "\n\n".join(excerpts)[:14000]

    prompt = EXTRACT_PROMPT.format(
        title=book.get("slug"), lang=book.get("language"),
        stats=json.dumps(book.get("stats"), ensure_ascii=False),
        n=n, langs=", ".join(LANGS), excerpts=excerpts)

    print(f"[glossary] mining {n} candidate terms from {repo.name} ...")
    res = generate(prompt, model=STRONG_MODEL, verbose=True)
    txt = res.text.strip()
    m = re.search(r"\[.*\]", txt, re.S)
    if not m:
        print(f"AI returned no JSON array:\n{txt[:600]}")
        return 1
    try:
        terms = json.loads(m.group(0))
    except json.JSONDecodeError as exc:
        print(f"bad JSON from AI: {exc}\n{txt[:600]}")
        return 1
    if not isinstance(terms, list):
        print("AI did not return an array")
        return 1

    # sanity: require all 10 languages present
    good = []
    for t in terms:
        if not isinstance(t, dict) or not t.get("source"):
            continue
        render = t.get("render") or {}
        if all(render.get(l) for l in LANGS):
            good.append(t)
        else:
            print(f"  drop (incomplete renderings): {t.get('source')}")

    out = {
        "version": 1,
        "scope": f"book:{repo.name}",
        "languages": LANGS,
        "status": "DRAFT — review before promoting to glossary.yml",
        "generated_by": f"ai:{res.model}",
        "terms": good,
    }
    draft.write_text(
        yaml.safe_dump(out, allow_unicode=True, sort_keys=False,
                       width=100),
        encoding="utf-8")
    print(f"[glossary] wrote {len(good)} candidate terms -> {draft}")
    print("[glossary] REVIEW the draft, then: mv glossary.draft.yml glossary.yml")
    return 0


# ------------------------------------------------------------------ cli

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["load", "validate", "extract"])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    repo = Path(a.repo)

    if a.command == "load":
        terms, policy, warns = load_merged(repo)
        print(yaml.safe_dump({"policy": policy, "terms": terms},
                             allow_unicode=True, sort_keys=False))
        for w in warns:
            print(f"# WARN {w}", file=sys.stderr)
    elif a.command == "validate":
        sys.exit(validate(repo))
    elif a.command == "extract":
        sys.exit(extract_terms(repo, a.n, a.force))


if __name__ == "__main__":
    main()
