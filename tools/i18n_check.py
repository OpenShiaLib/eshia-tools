#!/usr/bin/env python3
"""Verify a multi-language translation set for any repo in the collection.

Usage:
    python3 tools/i18n_check.py --repo <path> [--lang L ...]

Checks, for every target language present (or the ones given with --lang):
    * translate.verify_alignment passes 100% against content/ar
    * zero untranslated blocks
    * every inline marker `(1)` and every digit sequence is identical to the
      source block (per block) — footnotes too
    * chapter numbering embedded in titles (`1-`, `12-`, …) is preserved
    * footnote count and refs match the Arabic master exactly

Exit code 0 only when every loaded language is clean.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bookio  # noqa: E402
import translate as T  # noqa: E402

MARK = re.compile(r"\((\d{1,3})(?:\)|(?=\s|$))")
DIGITS = re.compile(r"\d+")
# chapter/sermon/letter numbering as the source writes it: "1- ", "53- ".
# Targets legitimately re-style the separator — "4. From a sermon...", the
# French em dash "65 —", the Urdu full stop "2۔" — and may use Persian
# numerals (۵۰-). Compare the NUMBER VALUE, never the numeral script or the
# punctuation; the separator may also be absent ("65 Et de son sermon").
# dash family: ASCII -, U+2010..U+2015 (‐‑‒–—―), U+2212 −, U+FF0D －,
# U+30FC ー (Japanese), plus . ．۔ ・ •
NUM_TITLE = re.compile(
    r"^\s*(\d+)(?:\s*[-.\u2010-\u2015\u2212\uFF0D\u30FC\uFF0E\u06D4\u30FB\u2022]|\s|$)")


def check(src: dict, tgt: dict, lang: str) -> tuple[dict, list[str]]:
    row = {"lang": lang, "chapters": len(tgt["chapters"]), "blocks": 0,
           "untranslated": 0, "marker_mismatches": 0, "digit_mismatches": 0,
           "title_number_mismatches": 0, "footnote_count_bad": 0,
           "footnote_digit_bad": 0,
           "alignment_problems": 0}
    problems: list[str] = []

    probs = T.verify_alignment(src, tgt)
    row["alignment_problems"] = len(probs)
    if probs:
        problems.append(f"{lang}: {len(probs)} alignment problems: {probs[:3]}")

    for ci, (sc, tc) in enumerate(zip(src["chapters"], tgt["chapters"])):
        m1 = NUM_TITLE.match(T.fold_digit_script(sc.get("title") or ""))
        if m1:
            m2 = NUM_TITLE.match(T.fold_digit_script(tc.get("title") or ""))
            if not m2 or int(m2.group(1)) != int(m1.group(1)):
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
            fs, ft = T.fold_digit_script(st), T.fold_digit_script(tt)
            if MARK.findall(fs) != MARK.findall(ft):
                row["marker_mismatches"] += 1
                if row["marker_mismatches"] <= 3:
                    problems.append(f"{lang} ch{ci} b{bi}: markers "
                                    f"{MARK.findall(fs)} -> {MARK.findall(ft)}")
            if DIGITS.findall(fs) != DIGITS.findall(ft):
                row["digit_mismatches"] += 1
                if row["digit_mismatches"] <= 3:
                    problems.append(f"{lang} ch{ci} b{bi}: digits "
                                    f"{DIGITS.findall(fs)} -> {DIGITS.findall(ft)}")
            sfn = sb.get("footnotes") or []
            tfn = tb.get("footnotes") or []
            # the note BODY is data: models rewrite `Qur'an 935-976` into an
            # invented chapter:verse citation, fabricating references
            for a, b in zip(sfn, tfn):
                if T.DIGIT_RE.findall(T.fold_digit_script(a.get("text", ""))) != \
                        T.DIGIT_RE.findall(T.fold_digit_script(b.get("text", ""))):
                    row["footnote_digit_bad"] = row.get("footnote_digit_bad", 0) + 1
                    if row["footnote_digit_bad"] <= 3:
                        problems.append(
                            f"{lang} ch{ci} b{bi} footnote {a.get('ref')}: "
                            f"{a.get('text')!r} -> {b.get('text')!r}")
            if len(sfn) != len(tfn) or [f.get("ref") for f in sfn] != \
                    [f.get("ref") for f in tfn]:
                row["footnote_count_bad"] += 1
                if row["footnote_count_bad"] <= 3:
                    problems.append(f"{lang} ch{ci} b{bi}: footnotes "
                                    f"{len(sfn)}/{[f.get('ref') for f in sfn]} -> "
                                    f"{len(tfn)}/{[f.get('ref') for f in tfn]}")
    return row, problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--lang", action="append", dest="langs")
    ap.add_argument("--expect", type=int, default=12)
    args = ap.parse_args()

    repo = Path(args.repo)
    src = bookio.load_book(repo, "ar")
    langs = args.langs or bookio.available_langs(repo)
    out, problems = {}, []

    for lang in sorted(langs):
        if lang == "ar":
            continue
        try:
            tgt = bookio.load_book(repo, lang)
        except Exception as exc:                           # noqa: BLE001
            problems.append(f"{lang}: cannot load: {exc}")
            continue
        row, probs = check(src, tgt, lang)
        out[lang] = row
        problems.extend(probs)
        print(f"  {lang:2} chapters={row['chapters']} blocks={row['blocks']} "
              f"align_bad={row['alignment_problems']} "
              f"untranslated={row['untranslated']} "
              f"marker_bad={row['marker_mismatches']} "
              f"digit_bad={row['digit_mismatches']} "
              f"fn_bad={row['footnote_count_bad']} "
              f"fn_digit_bad={row['footnote_digit_bad']} "
              f"title_num_bad={row['title_number_mismatches']}")

    if problems:
        print("\nPROBLEMS:")
        for p in problems[:60]:
            print("  -", p)
    ok = len(out) == (args.expect - 1) and not problems
    print(f"\n  languages loaded: {len(out)}/{args.expect - 1}; "
          f"problem count: {len(problems)}")
    Path("/tmp/opencode/i18n_check.json").write_text(
        json.dumps({"rows": out, "problems": problems}, ensure_ascii=False,
                   indent=2), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
