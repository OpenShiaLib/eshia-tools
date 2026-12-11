#!/usr/bin/env python3
"""Rebuild EPUB + PDF for the Arabic books that are NOT part of the volumes
set, so they pick up the Noto Naskh Arabic font. Upload is a separate pass
(tools/publish_exports.py) so a flaky link is not fighting two jobs at once.

  python3 tools/rebuild_ar_pdfs.py            # build only
  python3 tools/rebuild_ar_pdfs.py --dry-run  # show the list
"""
from __future__ import annotations

import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import bookio        # noqa: E402
import build_epub    # noqa: E402
import build_pdf     # noqa: E402
import lang_branch   # noqa: E402

BOOKS_ROOT = pathlib.Path("/home/seyal/Eshia-books")

# these are published as one file per volume instead — see build_volumes.py
VOLUME_SET = {
    "bahar-al-anvar", "wasail-al-shia", "mustadrik-al-wasail",
    "tafsir-ahl-al-bayt", "al-ghadir", "tahdhib-al-ahkam",
    "khatimat-al-mustadrik", "al-kafi",
    "al-burhan-fi-tafsir-al-quran", "man-la-yahduruh-al-faqih",
}


def targets() -> list[pathlib.Path]:
    out = []
    for r in sorted(p for p in BOOKS_ROOT.iterdir() if p.is_dir()):
        try:
            lang = lang_branch.source_lang(r)
        except Exception:                              # noqa: BLE001
            continue
        if lang != "ar" or r.name in VOLUME_SET:
            continue
        if bookio.has_book(r, lang):
            out.append(r)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    repos = targets()
    print(f"{len(repos)} Arabic books to rebuild")
    if a.dry_run:
        for r in repos:
            print(f"  {r.name}")
        return 0

    ok = failed = 0
    bad = []
    for r in repos:
        print(f"================ {r.name} ================", flush=True)
        try:
            ep = build_epub.build(r, "ar", "1.0.0")
            print(f"  [epub] {ep.name} ({ep.stat().st_size/1048576:.1f} MB)",
                  flush=True)
            pdf = build_pdf.build(r, "ar")
            print(f"  [pdf]  {pdf.name} ({pdf.stat().st_size/1048576:.1f} MB)",
                  flush=True)
            ok += 1
        except SystemExit as exc:
            print(f"  FAILED: {exc}")
            failed += 1
            bad.append(r.name)
        except Exception as exc:                       # noqa: BLE001
            print(f"  FAILED: {type(exc).__name__}: {exc}")
            failed += 1
            bad.append(r.name)

    print(f"\nbuilt={ok} failed={failed}" + (f"  ({', '.join(bad)})" if bad else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
