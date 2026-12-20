#!/usr/bin/env python3
"""A/B the madda guard in textutil.find_spans across the whole corpus.

Runs find_spans twice over every glossary term in every book — once with the
guard on, once with `_crossed_madda` forced off — so both sides use the exact
production code path and the only difference is the guard.

Reject-only by construction: `after` can never exceed `before`.

Usage: check_ar_guard.py
"""
from __future__ import annotations

import glob
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bookio      # noqa: E402
import textutil    # noqa: E402
from glossary import load_merged  # noqa: E0402


def main() -> int:
    repos = sorted(glob.glob("/home/seyal/Eshia-books/*"))
    terms, _, _ = load_merged(Path(repos[0]))
    terms = sorted({t["source"] for t in terms if "آ" in (t.get("source") or "")})
    print(f"terms with آ: {len(terms)} -> {terms}")

    real = textutil._crossed_madda
    before = after = 0
    lost: list[tuple[str, str, str]] = []
    try:
        for repo in repos:
            try:
                book = bookio.load_book(Path(repo), "ar")
            except Exception:                      # noqa: BLE001
                continue
            texts = [x.get("text", "") for c in book["chapters"]
                     for x in c["blocks"]]
            by_id = {id(t): t for t in texts}
            for term in terms:
                textutil._crossed_madda = lambda *a, **k: False   # guard OFF
                off = {(id(t), sp) for t in texts
                       for sp in textutil.find_spans(t, term)}
                textutil._crossed_madda = real                     # guard ON
                on = {(id(t), sp) for t in texts
                      for sp in textutil.find_spans(t, term)}
                before += len(off)
                after += len(on)
                for tid, (s, e) in (off - on):
                    if len(lost) < 80:
                        t = by_id[tid]
                        lost.append((repo.split("/")[-1], term,
                                     t[max(0, s - 45):e + 45].replace("\n", " ")))
            textutil._crossed_madda = real
            print(f"  {repo.split('/')[-1]}: before={before} after={after}")
    finally:
        textutil._crossed_madda = real

    print(f"\nmatches with آ-terms: before={before} after={after} "
          f"lost={before - after}")
    for r, tm, ctx in lost:
        print(f"  [{r}] {tm}: ...{ctx}...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
