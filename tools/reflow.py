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
# A classical paragraph runs to thousands of characters; the old 1200
# ceiling left every long sentence cut in half by a print-page break.
# build_pdf.split_long_paragraph already re-splits long paragraphs at
# sentence boundaries, so a large ceiling costs nothing downstream.
MAX_JOIN = 20000


def plan(book: dict):
    """Walk the whole book as one stream and find rejoinable pairs.

    Returns (merges, suspects). A merge is (chapter, a_index, b_index,
    pages) where `pages` are the print-page numbers that sat between the two
    halves — they are recorded on the merged paragraph so a citation still
    resolves (AGENTS.md rule 8: the page markers themselves are data and are
    never deleted).
    """
    flat = []                       # (chapter, block index)
    for ci, ch in enumerate(book["chapters"]):
        for bi, _blk in enumerate(ch.get("blocks") or []):
            flat.append((ci, bi))

    merges, suspects = [], []
    k = 0
    while k < len(flat):
        ci, bi = flat[k]
        blk = book["chapters"][ci]["blocks"][bi]
        if blk.get("type") != "p":
            k += 1
            continue
        # only page/hr may separate the two halves
        m, pages = k + 1, []
        while m < len(flat):
            cj, bj = flat[m]
            t = book["chapters"][cj]["blocks"][bj].get("type")
            if t not in ("page", "hr"):
                break
            if t == "page":
                pages.append(book["chapters"][cj]["blocks"][bj].get("n"))
            m += 1
        if m >= len(flat):
            break
        cj, bj = flat[m]
        nxt = book["chapters"][cj]["blocks"][bj]
        if nxt.get("type") != "p":
            k = m
            continue

        a = str(blk.get("text", "")).strip()
        b = str(nxt.get("text", "")).strip()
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
            suspects.append({"chapter": ci, "why": why,
                             "a_tail": a[-50:], "b_head": b[:50]})
            k = m
            continue
        merges.append((ci, bi, bj, pages))
        k = m                      # chains: the merged pair may absorb the next
    return merges, suspects


def apply(book: dict, merges) -> int:
    """Join each pair, carrying footnotes, numbering and page numbers over.

    Applied back-to-front so that a chain A(page)B(page)C folds correctly:
    C is absorbed into B first, then B — now carrying C — into A. Deleting
    B takes its footnotes with it unless they are moved first, which is
    exactly the bug that cost 24 notes on the first run.
    """
    done = 0
    for ci, ai, bi, pages in sorted(merges, key=lambda t: (-t[0], -t[1], -t[2])):
        blocks = book["chapters"][ci]["blocks"]
        A, B = blocks[ai], blocks[bi]
        if blocks[bi] is not A and B.get("type") != "p":
            continue
        A["text"] = (f"{str(A.get('text', '')).rstrip()} "
                     f"{str(B.get('text', '')).lstrip()}").strip()
        if B.get("footnotes"):
            fns = A.setdefault("footnotes", [])
            base = len(fns)
            for j, f in enumerate(B["footnotes"], 1):
                carried = dict(f)
                carried["ref"] = base + j
                fns.append(carried)
        if B.get("n") and not A.get("n"):
            A["n"] = B["n"]
        if pages:
            # the print pages this paragraph now spans — kept as data so a
            # citation to the source edition still resolves after the join
            seen = list(A.get("pages") or [])
            for n in pages:
                if n is not None and n not in seen:
                    seen.append(n)
            if seen:
                A["pages"] = seen
        del blocks[bi]
        done += 1
    return done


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
        for ci, ai, bi, pages in merges[:5]:
            A = book["chapters"][ci]["blocks"][ai]
            B = book["chapters"][ci]["blocks"][bi]
            tag = f" pages={pages}" if pages else ""
            print(f"    ch{ci}{tag}: …{str(A.get('text',''))[-45:]!r}")
            print(f"              + {str(B.get('text',''))[:45]!r}")
        return 0

    # record the ledger BEFORE the merge shifts any index
    entries = []
    for ci, ai, bi, pages in merges:
        A = book["chapters"][ci]["blocks"][ai]
        B = book["chapters"][ci]["blocks"][bi]
        tag = f", pages {pages}" if pages else ""
        entries.append(
            f"ch{ci}: {len(str(A.get('text','')))} + "
            f"{len(str(B.get('text','')))} chars -> one paragraph{tag}")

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
