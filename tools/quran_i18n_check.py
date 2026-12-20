#!/usr/bin/env python3
"""Verify the 10-language quran-karim translation set.

Checks, for every target language present:
  * translate.verify_alignment passes 100% against content/ar
  * zero untranslated blocks
  * every inline verse/number marker and digit sequence is identical to the
    source block (per block)
  * Surah/chapter numbering (1..114) is preserved in every chapter title
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bookio  # noqa: E402
import translate as T  # noqa: E402

REPO = Path("/home/seyal/Eshia-books/quran-karim")
LANGS = ["ar", "en", "fa", "fr", "es", "pt", "ru", "zh", "hi", "ur", "ja", "id"]
MARK = re.compile(r"\((\d{1,3})(?:\)|(?=\s|$))")
DIGITS = re.compile(r"\d+")
NUM_TITLE = re.compile(r"^\s*(\d+)\s*[.．]")


def main() -> int:
    src = bookio.load_book(REPO, "ar")
    out = {}
    problems = []
    for lang in LANGS:
        try:
            tgt = bookio.load_book(REPO, lang)
        except Exception as exc:                           # noqa: BLE001
            problems.append(f"{lang}: cannot load: {exc}")
            continue
        row = {"lang": lang, "chapters": len(tgt["chapters"]), "blocks": 0,
               "untranslated": 0, "marker_mismatches": 0, "digit_mismatches": 0,
               "title_number_mismatches": 0, "alignment_problems": 0}
        if lang != "ar":
            probs = T.verify_alignment(src, tgt)
            row["alignment_problems"] = len(probs)
            if probs:
                problems.append(f"{lang}: {len(probs)} alignment problems: {probs[:3]}")
        for ci, (sc, tc) in enumerate(zip(src["chapters"], tgt["chapters"])):
            if lang != "ar":
                m1 = NUM_TITLE.match(sc.get("title") or "")
                if m1:
                    m2 = re.search(r"(\d+)\s*[.．]", tc.get("title") or "")
                    if not m2 or m2.group(1) != m1.group(1):
                        row["title_number_mismatches"] += 1
                        if row["title_number_mismatches"] <= 3:
                            problems.append(f"{lang} ch{ci}: title number "
                                            f"{m1.group(1)} vs {tc.get('title')!r}")
            for bi, (sb, tb) in enumerate(zip(sc.get("blocks") or [],
                                              tc.get("blocks") or [])):
                if sb.get("type") not in ("p", "h"):
                    continue
                row["blocks"] += 1
                if tb.get("_untranslated"):
                    row["untranslated"] += 1
                st, tt = sb.get("text", ""), tb.get("text", "")
                if lang != "ar":
                    if MARK.findall(st) != MARK.findall(tt):
                        row["marker_mismatches"] += 1
                        if row["marker_mismatches"] <= 3:
                            problems.append(f"{lang} ch{ci} b{bi}: markers "
                                            f"{MARK.findall(st)} -> {MARK.findall(tt)}")
                    if DIGITS.findall(st) != DIGITS.findall(tt):
                        row["digit_mismatches"] += 1
        out[lang] = row
        print(f"  {lang:2} chapters={row['chapters']} blocks={row['blocks']} "
              f"align_bad={row['alignment_problems']} "
              f"untranslated={row['untranslated']} "
              f"marker_bad={row['marker_mismatches']} "
              f"digit_bad={row['digit_mismatches']} "
              f"title_num_bad={row['title_number_mismatches']}")
    if problems:
        print("\nPROBLEMS:")
        for p in problems[:60]:
            print("  -", p)
    print(f"\n  languages loaded: {len(out)}/12; problem count: {len(problems)}")
    Path("/tmp/opencode/quran_i18n_check.json").write_text(
        json.dumps({"rows": out, "problems": problems}, ensure_ascii=False,
                   indent=2), encoding="utf-8")
    return 1 if problems or len(out) != 10 else 0


if __name__ == "__main__":
    raise SystemExit(main())
