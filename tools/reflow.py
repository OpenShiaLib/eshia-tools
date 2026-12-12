#!/usr/bin/env python3
"""Rejoin a paragraph that a print-page or file boundary split in half.

A raw EPUB of a printed edition breaks the flow wherever the printer broke
it, so the reader gets

    …إِنَّ ابْنَ أَبِي          <- chapter N ends here
    طَالِبٍ رَجُلٌ شُجَاعٌ      <- chapter N+1 opens with the rest

The name is cut in half and the reader has to do the joining by hand.

This applies the reflow rule from skills/text-clarification. A paragraph A
may be joined with paragraph B only when ALL hold:

  1. A does not end with sentence-final punctuation
  2. only `page` / `hr` blocks sit between them
  3. B does not begin a new unit — no باب/فصل heading, no قال/روى opening a
     fresh report, no numbered list start, no "وَ في رِوَائَةٍ أُخْرى" variant
  4. the join does not exceed ~1200 characters

Anything that fails any condition is left exactly as it is and recorded as a
suspect: a false merge is far more expensive than a visible break.

The `page` markers between the two halves are NEVER deleted (AGENTS.md
rule 8 — they are data and citations resolve against them); they simply end
up adjacent to the merged paragraph, which is where the print page turned.

  python3 tools/reflow.py --repo <r> --dry-run
  python3 tools/reflow.py --repo <r>
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import bookio  # noqa: E402

SENT_END = re.compile(r"[.!?…؟»﴿﴾\u06D4:؛]\s*$")
# B must not open a new unit. `فلما` is in here because it opens a fresh
# event ("when he said this, a man came forward…"), and merging that onto the
# line that precedes it would swallow a paragraph break the edition meant.
NEW_UNIT = re.compile(
    r"^\s*(باب|فصل|کتاب|قال|فلما|فَلَمّا|روى|روي|نَقَل|اَخْبَرَ|\d+\s*[-–])")
# …وَ في رِوَائَةٍ أُخْرى / رِوَايَةٌ أُخْرى — a fresh report, not a continuation
VARIANT = re.compile(r"ر[وو]ای|روایة|أُخرَی\s+أَن|اخرى\s+أن")
MAX_JOIN = 1200


def plan(book: dict) -> tuple[list[tuple[int, int, int]], list[dict]]:
    """Return ([(chapter_index, A_index, B_index)], suspects)."""
    chs = book["chapters"]
    merges: list[tuple[int, int, int]] = []
    suspects: list[dict] = []
    for i in range(1, len(chs)):
        prev = chs[i - 1].get("blocks") or []
        ps = [j for j, x in enumerate(prev) if x.get("type") == "p"]
        if not ps:
            continue
        aj = ps[-1]
        # only page/hr may follow A inside its own chapter
        if any(prev[j].get("type") not in ("page", "hr")
               for j in range(aj + 1, len(prev))):
            continue
        A = prev[aj]

        cur = chs[i].get("blocks") or []
        k = 0
        while k < len(cur) and cur[k].get("type") in ("page", "hr"):
            k += 1
        if k >= len(cur) or cur[k].get("type") != "p":
            continue
        B = cur[k]

        a = str(A.get("text", "")).strip()
        b = str(B.get("text", "")).strip()
        why = None
        if SENT_END.search(a):
            why = "A ends a sentence"
        elif NEW_UNIT.match(b):
            why = "B opens a new unit"
        elif VARIANT.search(b[:60]):
            why = "B opens a variant narration"
        elif len(a) + len(b) > MAX_JOIN:
            why = f"join {len(a) + len(b)} > {MAX_JOIN}"
        if why:
            suspects.append({"chapter": i, "why": why,
                             "a_tail": a[-50:], "b_head": b[:50]})
            continue
        merges.append((i, aj, k))
    return merges, suspects


def apply(book: dict, merges: list[tuple[int, int, int]]) -> int:
    # highest chapter index first so earlier indices stay valid
    for i, aj, k in sorted(merges, key=lambda t: -t[0]):
        A = book["chapters"][i - 1]["blocks"][aj]
        B = book["chapters"][i]["blocks"][k]
        A["text"] = f"{str(A.get('text', '')).rstrip()} {str(B.get('text', '')).lstrip()}"
        # B is about to be deleted: its apparatus and numbering must come
        # with it. Losing them silently was a real bug — 24 of the 202 notes
        # in nahj-al-balagha vanished on the first run.
        if B.get("footnotes"):
            fns = A.setdefault("footnotes", [])
            base = len(fns)
            for j, f in enumerate(B["footnotes"], 1):
                carried = dict(f)
                carried["ref"] = base + j
                fns.append(carried)
        if B.get("n") and not A.get("n"):
            A["n"] = B["n"]
        del book["chapters"][i]["blocks"][k]
    return len(merges)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--lang")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    repo = pathlib.Path(a.repo)
    lang = a.lang or (bookio.available_langs(repo) or [None])[0]
    book = bookio.load_book(repo, lang)
    merges, suspects = plan(book)

    print(f"  chapters          : {len(book['chapters'])}")
    print(f"  pairs examined    : {len(merges) + len(suspects)}")
    print(f"  will merge        : {len(merges)}")
    print(f"  left alone        : {len(suspects)}")
    by_why: dict[str, int] = {}
    for s in suspects:
        key = "join too long" if s["why"].startswith("join") else s["why"]
        by_why[key] = by_why.get(key, 0) + 1
    for k, v in sorted(by_why.items(), key=lambda kv: -kv[1]):
        print(f"      {k:34} {v}")

    if a.dry_run:
        print("\n  sample merges:")
        for i, aj, k in merges[:5]:
            A = book["chapters"][i - 1]["blocks"][aj]
            B = book["chapters"][i]["blocks"][k]
            print(f"    ch{i}: …{str(A.get('text',''))[-45:]!r}")
            print(f"         + {str(B.get('text',''))[:45]!r}")
        return 0

    # record the ledger BEFORE the merge shifts any index
    entries = []
    for i, aj, k in merges:
        A = book["chapters"][i - 1]["blocks"][aj]
        B = book["chapters"][i]["blocks"][k]
        entries.append(
            f"ch{i}: {len(str(A.get('text','')))} + "
            f"{len(str(B.get('text','')))} chars -> one paragraph")

    n = apply(book, merges)
    bookio.save_book(repo, lang, book)

    log = repo / "content" / lang / "clarify.log"
    with log.open("a", encoding="utf-8") as fh:
        fh.write(f"# reflow {repo.name}/{lang}\n\n")
        for line in entries:
            fh.write(line + "\n")
        fh.write(f"\nmerged: {n}\nleft alone: {len(suspects)}\n")
        for s in suspects:
            fh.write(f"  suspect ch{s['chapter']}: {s['why']} | "
                     f"…{s['a_tail']} | {s['b_head']}…\n")
        fh.write("\n")
    print(f"\n  merged {n} paragraph(s); {len(suspects)} left alone")
    print(f"  ledger: {log}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
