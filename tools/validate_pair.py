#!/usr/bin/env python3
"""Numeric cross-check of the Arabic master against its English translation.

Prints ONLY aggregate counts and a handful of sample paragraphs, so the
book.json files themselves never enter a model context (they are 100 MB+
across the collection and would waste the token budget).

Usage:  python3 validate_pair.py [--samples N]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path("/home/seyal/Eshia-books/masar-al-shia")
MARKER = re.compile(r"\((\d{1,3})\)")   # footnote references only


def load(lang: str) -> dict:
    return json.loads((REPO / "content" / lang / "book.json").read_text(
        encoding="utf-8"))


def stats(book: dict) -> dict:
    chapters = book["chapters"]
    paras = [b for c in chapters for b in c["blocks"]
             if isinstance(b, dict) and b.get("type") == "p"]
    heads = [b for c in chapters for b in c["blocks"]
             if isinstance(b, dict) and b.get("type") == "h"]
    notes = sum(len(b.get("footnotes") or []) for c in chapters
                for b in c["blocks"] if isinstance(b, dict))
    markers = sum(len(MARKER.findall(b.get("text") or ""))
                  for c in chapters for b in c["blocks"]
                  if isinstance(b, dict) and b.get("type") in ("p", "h"))
    words = sum(len((b.get("text") or "").split()) for c in chapters
                for b in c["blocks"] if isinstance(b, dict))
    return {"chapters": len(chapters), "paragraphs": len(paras),
            "headings": len(heads), "footnote_bodies": notes,
            "markers": markers, "words": words}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", type=int, default=3)
    a = ap.parse_args()

    ar, en = load("ar"), load("en")
    sa, se = stats(ar), stats(en)

    print("=" * 78)
    print("NUMERIC CROSS-CHECK   content/ar/book.json  vs  content/en/book.json")
    print("=" * 78)
    print(f"{'metric':24} {'arabic':>10} {'english':>10}   result")
    print("-" * 78)
    ok = True
    for k in ("chapters", "paragraphs", "headings", "markers"):
        same = sa[k] == se[k]
        ok &= same
        print(f"{k:24} {sa[k]:>10} {se[k]:>10}   {'MATCH' if same else 'MISMATCH'}")
    for k in ("footnote_bodies", "words"):
        print(f"{k:24} {sa[k]:>10} {se[k]:>10}   (informational)")

    # per-chapter marker-by-marker comparison (the real test)
    bad_blocks = 0
    total_markers = 0
    for ca, ce in zip(ar["chapters"], en["chapters"]):
        for ba, be in zip(ca["blocks"], ce["blocks"]):
            if not isinstance(ba, dict) or ba.get("type") not in ("p", "h"):
                continue
            ma = MARKER.findall(ba.get("text") or "")
            me = MARKER.findall(be.get("text") or "")
            total_markers += len(ma)
            if ma != me:
                bad_blocks += 1
    same = bad_blocks == 0
    ok &= same
    print(f"{'blocks w/ mismatched markers':24} {bad_blocks:>10} {'':>10}   "
          f"{'MATCH' if same else 'MISMATCH'}   (of {total_markers} markers)")
    print("-" * 78)
    print("OVERALL:", "PASS" if ok else "FAIL")

    # ---- three sample paragraphs: first / middle / last chapter WITH body
    # text (front-matter chapters such as ch-001 are a bare title)
    chs = [c for c in ar["chapters"]
           if any(isinstance(b, dict) and b.get("type") == "p"
                  and (b.get("text") or "").strip() for b in c["blocks"])]
    picks = [chs[0], chs[len(chs) // 2], chs[-1]]
    print("\n" + "=" * 78)
    print(f"SAMPLE PARAGRAPHS  (first / middle / last of {len(chs)} chapters "
          "that carry body text)")
    print("=" * 78)
    for i, ch in enumerate(picks, 1):
        paras = [b for b in ch["blocks"] if isinstance(b, dict)
                 and b.get("type") == "p" and (b.get("text") or "").strip()]
        if not paras:
            continue
        # the most substantial paragraph in the chapter = a fair sample
        src = max(paras, key=lambda b: len(b["text"]))
        idx = ch["blocks"].index(src)
        tgt = en["chapters"][ar["chapters"].index(ch)]["blocks"][idx]
        print(f"\n--- sample {i}: {ch['id']}  «{ch['title']}»  "
              f"(paragraph {idx} of {len(ch['blocks'])})")
        print(f"\n  AR  ({len(src['text'].split())} words):")
        print(f"      {src['text']}")
        print(f"\n  EN  ({len((tgt.get('text') or '').split())} words):")
        print(f"      {tgt.get('text')}")
        ma, me = MARKER.findall(src["text"]), MARKER.findall(tgt.get("text") or "")
        print(f"\n  markers {ma} -> {me}  "
              f"{'OK' if ma == me else 'MISMATCH'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
