#!/usr/bin/env python3
"""Audit which PDFs were built before the Arabic shaping rule.

`tools/build_pdf.py` stamps every .ctx it writes with

    %% eshia-shaping-rule: arabic-preset-v1

PDFs built before that stamp have the hand-written feature list, which
drops `ccmp` — on vocalised Arabic the glyphs are then set apart instead of
joined. This tool is the memory for that: it does not re-derive the rule,
it just reads the stamp, so the mass rebuild always knows its own target.

  python3 tools/pdf_audit.py                 # report
  python3 tools/pdf_audit.py --lang ar       # only the affected language
  python3 tools/pdf_audit.py --queue FILE    # write one repo per line

Persian is listed too but marked `ok`: Vazirmatn was measured identical
with and without ccmp (no harakat in the text), so those books do not need
a rebuild — see the SHAPING_RULE comment in build_pdf.py.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_pdf  # noqa: E402
import lang_branch  # noqa: E402

BOOKS_ROOT = pathlib.Path("/home/seyal/Eshia-books")

# Languages whose text is vocalised, i.e. where the rule actually bites.
AFFECTED = {"ar"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lang", help="only this source language (e.g. ar)")
    ap.add_argument("--queue", metavar="FILE",
                    help="write the repos that need a rebuild, one per line")
    a = ap.parse_args()

    stamp = build_pdf.SHAPING_STAMP
    conform, stale, noctx = [], [], []

    for repo in sorted(p for p in BOOKS_ROOT.iterdir() if p.is_dir()):
        try:
            lang = lang_branch.source_lang(repo)
        except Exception:                          # noqa: BLE001
            continue
        if a.lang and lang != a.lang:
            continue
        ctxs = sorted((repo / "pdf").glob("*.ctx")) if (repo / "pdf").is_dir() else []
        if not ctxs:
            continue
        # a book can have several .ctx (one per volume) — any stale one counts
        bad = [c for c in ctxs
               if stamp not in c.read_text(encoding="utf-8", errors="replace")]
        if not bad:
            conform.append((repo.name, lang, len(ctxs)))
        elif len(bad) == len(ctxs):
            stale.append((repo.name, lang, len(bad), lang in AFFECTED))
        else:
            stale.append((repo.name, lang, len(bad), lang in AFFECTED))
            print(f"  MIXED {repo.name}: {len(ctxs)-len(bad)}/{len(ctxs)} "
                  f"conform, {len(bad)} stale — rebuild everything")

    print(f"  rule                 : {build_pdf.SHAPING_RULE}")
    print(f"  stamp                : {stamp}")
    print(f"  conforming builds    : {len(conform)}")
    print(f"  stale builds         : {len(stale)}")

    need = [n for n, _l, _c, affected in stale if affected]
    skip = [(n, l) for n, l, _c, affected in stale if not affected]
    print(f"  NEED rebuild (ar)    : {len(need)}")
    print(f"  no rebuild needed    : {len(skip)}  (Persian: unaffected)")
    if a.lang == "ar" or a.lang is None:
        for n, l, c, _aff in sorted(stale):
            if l in AFFECTED:
                print(f"      {n:34} {c} .ctx")

    if a.queue:
        pathlib.Path(a.queue).write_text(
            "\n".join(sorted(need)) + "\n", encoding="utf-8")
        print(f"  queue written        : {a.queue} ({len(need)} repos)")

    # a conforming build must still be newer than its own source text
    stale_src = []
    for repo in sorted(p for p in BOOKS_ROOT.iterdir() if p.is_dir()):
        book = repo / "content"
        pdfs = sorted((repo / "pdf").glob("*.pdf")) if (repo / "pdf").is_dir() else []
        if not pdfs or not book.is_dir():
            continue
        newest_src = max((f.stat().st_mtime for f in book.rglob("*")
                          if f.is_file()), default=0)
        if any(p.stat().st_mtime < newest_src for p in pdfs):
            stale_src.append(repo.name)
    if stale_src:
        print(f"  PDF older than content/ : {len(stale_src)} "
              f"({', '.join(sorted(stale_src)[:6])}…)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
