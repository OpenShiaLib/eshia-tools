#!/usr/bin/env python3
"""Report the FINAL QA flag set of stored segments (not retry attempts).

`translate.py` prints a `[qa]` line on every attempt, including ones it
fixes on the next retry, so the log over-reports. This re-runs
`qa_segment` against what is actually on disk and prints one row per
segment that is still defective, plus counts.

Usage: final_qa.py --repo <path> --lang L [--lang L2 ...]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bookio          # noqa: E402
import translate as T  # noqa: E402
from glossary import load_merged  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--lang", action="append", dest="langs", required=True)
    args = ap.parse_args()

    repo = Path(args.repo)
    terms, _, _ = load_merged(repo)
    src = bookio.load_book(repo, "ar")

    # global index -> source block
    idx: dict[int, dict] = {}
    gi = 0
    for c in src["chapters"]:
        for b in c["blocks"]:
            idx[gi] = b
            gi += 1

    total_flags = 0
    for lang in args.langs:
        seg_path = repo / "content" / lang / "segments.json"
        if not seg_path.exists():
            print(f"{lang}: no segments.json")
            return 1
        segs = json.loads(seg_path.read_text(encoding="utf-8"))
        rows = []
        for k, v in segs.items():
            real = int(k)
            if real >= 100000000:
                continue                      # chunk unit, checked at block level
            blk = idx.get(real)
            if blk is None:
                rows.append((k, ["index out of range"]))
                continue
            probs = T.qa_segment(blk, v, lang, terms)
            if probs:
                rows.append((k, probs))
        # untranslated / empty
        for k, v in segs.items():
            if int(k) >= 100000000:
                continue
            if not (v.get("t") or "").strip():
                rows.append((k, ["empty translation"]))
        print(f"{lang}: {len(segs)} segments, {len(rows)} still flagged")
        for k, probs in rows:
            print(f"   #{k}: {'; '.join(probs)}")
        total_flags += len(rows)

    print(f"\nTOTAL still-flagged segments: {total_flags}")
    return 1 if total_flags else 0


if __name__ == "__main__":
    raise SystemExit(main())
