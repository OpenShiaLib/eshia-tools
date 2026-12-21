#!/usr/bin/env python3
"""Strip the old glossary's English parentheticals from FOOTNOTE bodies.

The main-text pass (patch_nahj_segments.py) only touched `t`; footnote
bodies live in `f[].t` and still carried e.g.
    古兰经 (the Holy Qur'an) 935-976
Numbers are never touched — only the parenthetical is removed, so
`古兰经 935-976` keeps the citation range byte-for-byte.

Usage: patch_nahj_footnotes.py [--lang L]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from patch_nahj_segments import old_parentheticals, paren_pattern  # noqa: E402

REPO = Path("/home/seyal/Eshia-books/nahj-al-balagha")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", action="append", dest="langs")
    args = ap.parse_args()
    langs = args.langs or ["zh", "hi", "ja", "fa"]

    for lang in langs:
        p = REPO / "content" / lang / "segments.json"
        if not p.exists():
            print(f"  {lang}: no working copy, skipped")
            continue
        segs = json.loads(p.read_text(encoding="utf-8"))
        removed = 0
        touched = 0
        for k, v in segs.items():
            if int(k) >= 100_000_000:
                continue
            fns = v.get("f") or []
            if not fns:
                continue
            changed = False
            for fn in fns:
                t = fn.get("t")
                if not isinstance(t, str):
                    continue
                new = t
                for inner in old_parentheticals(lang):
                    new, n = paren_pattern(inner).subn("", new)
                    removed += n
                if new != t:
                    # collapse the double space the removal can leave behind
                    import re as _re
                    new = _re.sub(r"[  ]{2,}", " ", new).strip()
                    fn["t"] = new
                    changed = True
            if changed:
                touched += 1
        if removed:
            p.write_text(json.dumps({str(k): v for k, v in segs.items()},
                                    ensure_ascii=False), encoding="utf-8")
        print(f"  {lang}: {removed} footnote parenthetical(s) removed "
              f"across {touched} segment(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
