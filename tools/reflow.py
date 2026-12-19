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
# An inline footnote marker is not sentence punctuation: a paragraph ending
# "…باشد». (3)" is a finished sentence, and merging it onto the next half
# stole (3)'s note with it.
_TRAILING_FN = re.compile(r"(?:\s*\(\d{1,3}\))*\s*$")


def ends_sentence(text: str) -> bool:
    return bool(SENT_END.search(_TRAILING_FN.sub("", text.strip())))


# B must not open a new unit. `فلما` opens a fresh event ("when he said this,
# a man came forward…"); numbered items ("2. …", "۳- …") and parenthetical
# editorial remarks must not be swallowed onto the previous line either.
NEW_UNIT = re.compile(
    r"^\s*(?:"
    r"(?:[0-9\u0660-\u0669\u06F0-\u06F9]+\s*[-\u2013\u2014.)]\s*)?"
    r"(?:باب|فصل|کتاب|قال|فلما|فَلَمّا|روى|روي|نَقَل|اَخْبَرَ)"
    r"|[0-9\u0660-\u0669\u06F0-\u06F9]+\s*[-\u2013\u2014.)]"
    r"|\("
    r")")
# …وَ في رِوَائَةٍ أُخْرى / رِوَايَةٌ أُخْرى — a fresh report, not a continuation
VARIANT = re.compile(r"ر[وو]ای|روایة|أُخرَی\s+أَن|اخرى\s+أن")
# Some EPUBs split a paragraph at a print-page break but carry no page marker
# between the two <p> tags. A direct p/p pair is still joined when B opens with
# a word that cannot start a fresh paragraph in Persian/Arabic (a past
# participle or copula continuation): `…علیه السلام نقل` / `شده که آن حضرت…`.
# The list is deliberately tiny — a same-page pair with a real sentence start
# stays split, as before.
CONTINUATION = re.compile(
    r"^\s*(?:نشده|شده|گردیده|گردید|است|نیست|هست|بود|باشد|باشند|دارد|دارند|ندارد)"
    r"(?=\s|[،.؛:)]|$)")
# A classical paragraph runs to thousands of characters; the old 1200
# ceiling left every long sentence cut in half by a print-page break.
# build_pdf.split_long_paragraph already re-splits long paragraphs at
# sentence boundaries, so a large ceiling costs nothing downstream.
MAX_JOIN = 20000


def plan(book: dict):
    """Walk the whole book as one stream and find rejoinable pairs.

    A pair is only joined when a real print-page break sits between the two
    halves: at least one `page` block (len(pages) > 0), no authorial `hr`
    between them, A does not end a sentence (a trailing `(n)` marker does
    not hide the full stop), B does not open a new unit, and the join stays
    under MAX_JOIN. Two adjacent paragraphs on the same page are never
    merged.

    A merge is (chapter_of_A, A_index, chapter_of_B, B_index, pages); the
    chapters can differ when the print page broke at a chapter boundary —
    both indices have to be kept, not just one.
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
        # only `page` blocks may separate the two halves; an authorial hr is
        # the edition's own divider and forbids the merge
        m, pages, saw_hr = k + 1, [], False
        while m < len(flat):
            cj, bj = flat[m]
            t = book["chapters"][cj]["blocks"][bj].get("type")
            if t == "page":
                pages.append(book["chapters"][cj]["blocks"][bj].get("n"))
            elif t == "hr":
                saw_hr = True
            else:
                break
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
        no_break = (not pages and not saw_hr and m == k + 1
                    and bool(CONTINUATION.match(b)))
        if (not pages and not no_break) or saw_hr:
            # two adjacent paragraphs on one page, or an authorial rule
            # between them: not a page-broken paragraph, leave it alone
            k = m
            continue

        why = None
        if ends_sentence(a):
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
        merges.append((ci, bi, cj, bj, pages))
        k = m                      # chains: the merged pair may absorb the next
    return merges, suspects


def _carry_footnotes(a: dict, b: dict) -> None:
    """Move B's footnotes onto A without losing or renumbering blind.

    Each note keeps its original ref when that ref does not collide with a
    note A already has. On a collision the note gets the next unused integer
    AND the matching "(old)" marker in B's text is rewritten to "(new)"
    before the two texts are joined — rewriting only the ref (the previous
    code set ref = base + j) left the marker pointing at nothing, and
    preprocess.py then dropped the note as unreferenced. That is how (4)
    vanished in hilyat-al-muttaqin.
    """
    bfns = b.get("footnotes") or []
    if not bfns:
        return
    afns = a.setdefault("footnotes", [])
    used = {str(f.get("ref")) for f in afns}
    next_ref = 1
    for f in afns:
        try:
            next_ref = max(next_ref, int(str(f.get("ref"))) + 1)
        except (TypeError, ValueError):
            pass
    for f in bfns:
        carried = dict(f)
        ref = str(f.get("ref"))
        if ref in used:
            while str(next_ref) in used:
                next_ref += 1
            new_ref = next_ref
            next_ref += 1
            # rewrite only the inline marker belonging to this note
            old_marker = re.compile(r"\(\s*" + re.escape(ref) + r"\s*\)")
            b["text"] = old_marker.sub(f"({new_ref})", str(b.get("text", "")),
                                       count=1)
            carried["ref"] = new_ref
            used.add(str(new_ref))
        else:
            used.add(ref)
        afns.append(carried)


def apply(book: dict, merges) -> int:
    """Join each pair, carrying footnotes, numbering and page numbers over.

    Applied back-to-front (by chapter then block) so a chain A(page)B(page)C
    folds correctly and a deletion never shifts an index still to be read.
    Deleting B takes its footnotes with it unless they are moved first.
    """
    done = 0
    for ci, ai, cj, bj, pages in sorted(
            merges, key=lambda t: (t[0], t[1], t[2], t[3]), reverse=True):
        blocks_a = book["chapters"][ci]["blocks"]
        blocks_b = book["chapters"][cj]["blocks"]
        if ai >= len(blocks_a) or bj >= len(blocks_b):
            continue
        a_blk, b_blk = blocks_a[ai], blocks_b[bj]
        if a_blk is b_blk or a_blk.get("type") != "p" \
                or b_blk.get("type") != "p":
            continue
        _carry_footnotes(a_blk, b_blk)
        a_blk["text"] = (f"{str(a_blk.get('text', '')).rstrip()} "
                         f"{str(b_blk.get('text', '')).lstrip()}").strip()
        if b_blk.get("n") and not a_blk.get("n"):
            a_blk["n"] = b_blk["n"]
        if pages:
            # the print pages this paragraph now spans — kept as data so a
            # citation to the source edition still resolves after the join
            seen = list(a_blk.get("pages") or [])
            for n in pages:
                if n is not None and n not in seen:
                    seen.append(n)
            if seen:
                a_blk["pages"] = seen
        del blocks_b[bj]
        done += 1
    return done


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--lang")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force-unfreeze", action="store_true",
                    help="allow overwriting a source_frozen canonical book")
    a = ap.parse_args()

    repo = pathlib.Path(a.repo)
    bookio.freeze_guard(repo, "reflow", a.force_unfreeze)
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
        for ci, ai, cj, bj, pages in merges[:5]:
            A = book["chapters"][ci]["blocks"][ai]
            B = book["chapters"][cj]["blocks"][bj]
            tag = f" pages={pages}" if pages else ""
            cross = f" -> ch{cj}" if cj != ci else ""
            print(f"    ch{ci}{tag}{cross}: …{str(A.get('text',''))[-45:]!r}")
            print(f"              + {str(B.get('text',''))[:45]!r}")
        return 0

    # record the ledger BEFORE the merge shifts any index
    entries = []
    for ci, ai, cj, bj, pages in merges:
        A = book["chapters"][ci]["blocks"][ai]
        B = book["chapters"][cj]["blocks"][bj]
        tag = f", pages {pages}" if pages else ""
        cross = f", joins ch{cj}" if cj != ci else ""
        entries.append(
            f"ch{ci}: {len(str(A.get('text','')))} + "
            f"{len(str(B.get('text','')))} chars -> one paragraph{tag}{cross}")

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
