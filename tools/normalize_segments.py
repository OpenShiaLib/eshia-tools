#!/usr/bin/env python3
"""Re-apply target-only presentation normalisations to stored segments.

`translate.py` normalises what the model returns (numeral script, tatweel
dash separators, invented footnote markers) at write time. A segment stored
BEFORE a normalisation existed keeps the old form, and the only way to fix
it without re-translating is to rewrite the stored text and re-assemble.

This never touches content/ar and never changes a digit's VALUE — only the
numeral script the reader sees, which is what decides whether the glyphs
exist in the target's font at all.

Usage:
    python3 tools/normalize_segments.py --repo <path> --lang L [--lang L2]

After running, re-assemble with:
    python3 tools/translate.py --repo <path> --lang L --model <m>
(a run with every segment present sends no requests; it only rebuilds
book.json — see translate.py "nothing to translate; re-assembling").
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import translate as T  # noqa: E402


def normalize_value(v: dict, lang: str) -> bool:
    changed = False
    t = v.get("t")
    if isinstance(t, str):
        new = T.normalize_number_separator(T.normalize_digit_script(t, lang))
        if new != t:
            v["t"] = new
            changed = True
    for fn in v.get("f") or []:
        if isinstance(fn, dict) and isinstance(fn.get("t"), str):
            new = T.normalize_digit_script(fn["t"], lang)
            if new != fn["t"]:
                fn["t"] = new
                changed = True
    return changed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--lang", action="append", dest="langs", required=True)
    args = ap.parse_args()

    repo = Path(args.repo)
    for lang in args.langs:
        p = repo / "content" / lang / "segments.json"
        if not p.exists():
            print(f"  {lang}: no segments.json, skipped")
            continue
        segs = json.loads(p.read_text(encoding="utf-8"))
        n = sum(1 for v in segs.values() if normalize_value(v, lang))
        p.write_text(json.dumps({str(k): v for k, v in segs.items()},
                                ensure_ascii=False), encoding="utf-8")
        print(f"  {lang}: normalised {n}/{len(segs)} segment(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
