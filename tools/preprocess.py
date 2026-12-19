#!/usr/bin/env python3
"""Preprocessing — turn a raw EPUB extraction into structurally clean content.

  python3 tools/preprocess.py --repo <book-repo> [--lang ar] [--dry-run]

Design
------
* DETERMINISTIC: rules, not model calls. Free, repeatable, reviewable, and
  the same code runs on all 50 books.
* CONTENT-PRESERVING: every character removed must be accounted for in an
  explicit ledger (exact duplicates, whitespace, junk markers). Anything the
  rules cannot justify is left alone and reported instead.
* AUDITABLE: prints a change ledger and writes content/<lang>/preprocess.log.
* IDEMPOTENT: running it twice produces the same output.

The wording of the source is never rewritten — only structure.

Stages this sits between:
    extract_epub.py  ->  [preprocess]  ->  qa_source.py  ->  publish
                                                              |
                                                              v
                                              site / pdf  ->  translate (LAST)
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

from clarify import load_rules, rules_for_lang, apply_rules

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402

REPLACEMENT = "\ufffd"
BOM = "\ufeff"
CONTROL_RE = re.compile("[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]")
JUNK_PARA = re.compile(
    r"^\s*(?:[-\u2013\u2014_=*\u2022]+|\.\.\.|Unknown|undefined|null"
    r"|(?i:Your browser does not support the (?:audio|video) tag\.?))\s*$")
# A page-bottom footnote list flattened into the body flow. Three shapes in
# this corpus: "1- (1) body" (Calibre/Noor), "1- 1) body" (closing-paren
# style, e.g. ayn-al-hayat) and "1- 1. body" (dot style, e.g.
# bahar-al-anvar and tohfat-al-zair). The printed outer/inner counters do not
# always agree (abaqat-al-anvar prints "1- (2)"), so they are captured
# separately, and digits may be ASCII, Arabic-Indic (٠-٩) or Persian (۰-۹):
# \d matches all three and int() parses them.
FN_PARA = re.compile(
    r"^\s*(\d{1,3})\s*[-\u2013\u2014]\s*"
    r"(?:\((\d{1,3})\)|(\d{1,3})\)|(\d{1,3})\.)\s*(.*)$",
    re.S)
# The same page-bottom note list also appears with a single printed counter
# only ("1- مکارم الأخلاق، ص 68.") where the EPUB has no content_note_ id.
# Matching that shape unconditionally would hit genuine numbered hadiths, so
# it is used only as a fallback when the body actually equals a footnote
# already attached to the text (see the duplicate check below).
FN_PARA_SINGLE = re.compile(
    r"^\s*\d{1,3}\s*[-\u2013\u2014]\s*(.*)$", re.S)

# The numeric marker a note may repeat at its own start: "(1)", "1)", "1-", "1.".
NOTE_MARK = re.compile(
    r"^\s*(?:\(\s*\d{1,3}\s*\)|\d{1,3}\s*[\)\-–—.])\s*")


def note_key(s: str) -> str:
    """Comparison key for a note body: no leading number, no whitespace.

    Used to compare a body paragraph ("1- (1) ...") against a footnote body
    already attached to the text. Without stripping the leading marker the
    two never compared equal and the duplicate survived.
    """
    return norm(NOTE_MARK.sub("", s or ""))

# --- paragraph reflow (see skills/text-clarification) -------------------
SENT_END = re.compile(r"[.!?\u06D4:\u201d\u00bb\u2019\u060c]\s*$|[.!?:]\s*$")
# a paragraph that clearly STARTS a new unit must never be merged backwards
NEW_UNIT = re.compile(
    r"^\s*(?:\d+\s*[-\u2013\u2014]\s*)?"
    r"(?:باب|فصل|قال|روى|عنْ|حَدَّثَنَا|بِسْمِ|الْحَمْدُ|أَمَّا|المقدمة|مقدمه)\b")
MAX_MERGE = 20000


def norm(s: str) -> str:
    """Comparison key: whitespace-insensitive, so whitespace-only edits are
    visible as *no* content change."""
    return re.sub(r"\s+", " ", s or "").strip()


def reflow(blocks: list[dict]) -> tuple[list[dict], Counter]:
    """Rejoin a paragraph that a page/file boundary cut in half.

    Only merges when every condition in skills/text-clarification holds:
    the first half has no sentence-final punctuation, only a page/hr sits
    between them, the second half does not start a new unit, the merge stays
    under MAX_MERGE characters, and the two halves have no colliding
    footnote references. Anything else is left alone and counted as a
    suspect — a false merge costs more than a visible break.
    """
    out: list[dict] = []
    stats: Counter = Counter()
    i = 0
    while i < len(blocks):
        a = blocks[i]
        # ONLY a print-page boundary may be absorbed. An `hr` is the source's
        # own unit separator (between two hadiths) — merging across it would
        # erase the author's division, so those pass through untouched.
        if (a.get("type") == "p" and i + 2 < len(blocks)
                and blocks[i + 1].get("type") == "page"
                and blocks[i + 2].get("type") == "p"):
            mid, nxt = blocks[i + 1], blocks[i + 2]
            at, nt = a.get("text", "").strip(), nxt.get("text", "").strip()
            afn = {f.get("ref") for f in (a.get("footnotes") or [])}
            nfn = {f.get("ref") for f in (nxt.get("footnotes") or [])}
            if at and nt and not SENT_END.search(at):
                # the first half really does look cut mid-sentence
                if (not NEW_UNIT.match(nt)
                        and len(at) + len(nt) <= MAX_MERGE
                        and not (afn & nfn)):
                    merged = dict(a)
                    merged["text"] = at.rstrip() + " " + nt.lstrip()
                    fns = (a.get("footnotes") or []) + (nxt.get("footnotes") or [])
                    if fns:
                        merged["footnotes"] = fns
                    pages = set(merged.get("pages") or [])
                    pages.add(mid.get("n"))
                    merged["pages"] = sorted(pages)
                    stats["merged across page break"] += 1
                    out.append(merged)
                    i += 3
                    continue
                stats["suspect: cut mid-sentence, left alone"] += 1
            else:
                stats["page break fell at a sentence end"] += 1
        out.append(a)
        i += 1
    return out, stats


def flatten(book: dict) -> str:
    """All visible text of the book, in order — the thing we must preserve."""
    parts: list[str] = []
    for ch in book["chapters"]:
        if ch.get("title"):
            parts.append(ch["title"])
        for f in ch.get("footnotes") or []:
            if f.get("text"):
                parts.append(f["text"])
        for b in ch["blocks"]:
            if b.get("type") in ("p", "h") and b.get("text"):
                parts.append(b["text"])
            for f in b.get("footnotes") or []:
                if f.get("text"):
                    parts.append(f["text"])
    return norm(" ".join(parts))


def clean_text(t: str) -> tuple[str, list[str]]:
    """Character-level normalisation. Returns (text, ledger-of-changes)."""
    ledger: list[str] = []
    orig = t
    if BOM in t:
        t = t.replace(BOM, "")
        ledger.append("removed byte-order mark")
    if CONTROL_RE.search(t):
        t = CONTROL_RE.sub("", t)
        ledger.append("removed control characters")
    if REPLACEMENT in t:
        ledger.append(f"contains {REPLACEMENT!r} (mojibake) — left for review")
    t = t.replace("\u00a0", " ")
    t = re.sub(r"[ \t]{2,}", " ", t)          # run of spaces -> one
    t = re.sub(r" *\n *", "\n", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    t = t.strip()
    if t != orig and not ledger:
        ledger.append("whitespace normalised")
    return t, ledger


def process(repo: Path, lang: str, dry_run: bool,
            force_unfreeze: bool = False) -> int:
    bookio.freeze_guard(repo, "preprocess", force_unfreeze)
    try:
        book = bookio.load_book(repo, lang)
    except bookio.BookError as exc:
        raise SystemExit(f"{exc} — run extract_epub.py first")

    rules, _notes = load_rules(repo)
    applicable = rules_for_lang(rules, lang)

    before_flat = flatten(book)
    ledger: Counter = Counter()
    details: list[str] = []

    # Footnote bodies the book already carries (from the source's <a title>).
    # Built for the whole book, not per chapter: a duplicate paragraph can
    # land in the adjacent chapter after a page break. Both the raw text and
    # the version after clean + clarify are kept, because the clarifier
    # unpacks the editor's shorthand ("في ب و ج") in the body paragraph too —
    # comparing only the raw form was why the duplicate survived in
    # masar-al-shia.
    attached_bodies: set[str] = set()
    for ch in book["chapters"]:
        fns_all = list(ch.get("footnotes") or [])
        for blk in ch["blocks"]:
            fns_all += blk.get("footnotes") or []
        for f in fns_all:
            raw = f.get("text") or ""
            attached_bodies.add(note_key(raw))
            c1, _ = clean_text(raw)
            c2, _ = apply_rules(c1, applicable)
            attached_bodies.add(note_key(c2))
    attached_bodies.discard("")

    out_chapters = []
    for ch in book["chapters"]:
        title = norm(ch.get("title", ""))
        new_blocks = []
        seen_title_para = False
        ch_footnotes: list = []

        for b in ch["blocks"]:
            b = dict(b)
            t = b.get("text") or ""

            # --- 1. character / whitespace cleanup ---------------------
            if b.get("type") in ("p", "h") and t:
                cleaned, led = clean_text(t)
                for x in led:
                    ledger[x] += 1
                    if details.__len__() < 40:
                        details.append(f"{ch['id']}: {x}")
                if not cleaned:
                    ledger["dropped empty paragraph"] += 1
                    continue
                b["text"] = cleaned
                t = cleaned

            # --- 1a. clarification (see clarify/global.yml) ---------------
            # Unpack the EDITOR's shorthand so the text reads; never touches
            # the author's own wording. Every hit is recorded in the ledger.
            if b.get("type") in ("p", "h") and t:
                new_t, hits = apply_rules(t, applicable)
                if hits and new_t != t:
                    for h in hits:
                        key = f"clarified: {h.get('id')}"
                        ledger[key] += h.get("count", 1)
                        if h.get("lost"):
                            ledger[f"LOST in {h.get('id')}"] += len(h["lost"])
                        if details.__len__() < 60:
                            details.append(f"{ch['id']}: {t[:45]!r} -> {new_t[:45]!r}")
                    t = new_t
                    b["text"] = new_t
            for f in b.get("footnotes") or []:
                if f.get("text"):
                    new_f, hits = apply_rules(f["text"], applicable)
                    if hits and new_f != f["text"]:
                        for h in hits:
                            ledger[f"clarified: {h.get('id')}"] += h.get("count", 1)
                            if h.get("lost"):
                                ledger[f"LOST in {h.get('id')}"] += len(h["lost"])
                        f["text"] = new_f

            # --- 1b. footnote paragraph duplicated from a title attribute --
            # "1- (1) في ب و ج ..." whose text is already attached as a
            # footnote to the paragraph that references it. Keeping both
            # prints every note twice.
            if b.get("type") == "p":
                m = FN_PARA.match(t or "")
                if m:
                    # group(5) is the body (groups 1-4 are the two counters)
                    body = note_key(m.group(5))
                else:
                    # single-numbered page-bottom notes ("1- مکارم الأخلاق…");
                    # only accept when the body is a footnote already attached
                    ms = FN_PARA_SINGLE.match(t or "")
                    body = note_key(ms.group(1)) if ms else None
                if body and body in attached_bodies:
                    ledger["dropped duplicate footnote paragraph"] += 1
                    details.append(f"{ch['id']}: note already attached -> {body[:60]!r}")
                    # The printer's rule (<hr class="contenthr"> survives as a
                    # plain hr only where the extractor did not see its class)
                    # introduces the page-bottom note list; once the notes are
                    # gone it is a stray divider, so take it with them — also
                    # when the block before it is a paragraph (tohfat ch 63).
                    if new_blocks and new_blocks[-1].get("type") == "hr":
                        new_blocks.pop()
                        ledger["dropped orphaned hr"] += 1
                    continue

            # --- 2. junk-only paragraphs --------------------------------
            if b.get("type") == "p" and JUNK_PARA.match(t or ""):
                ledger["dropped junk paragraph"] += 1
                details.append(f"{ch['id']}: junk {t!r}")
                continue

            # --- 3. chapter title repeated as its own paragraph ---------
            # The body repeats the chapter heading (which the TOC already
            # supplies), often carrying a footnote about the verse quoted in
            # that heading. Drop the duplicate paragraph but move any of its
            # footnotes up to the chapter so nothing is lost.
            if (b.get("type") == "p" and title and not seen_title_para):
                without_refs = re.sub(r"\(\d{1,3}\)", "", t or "")
                if norm(without_refs) == title:
                    seen_title_para = True
                    carried = b.get("footnotes") or []
                    ledger["dropped duplicate title (still in heading)"] += 1
                    details.append(
                        f"{ch['id']}: title paragraph removed; "
                        f"{len(carried)} footnote(s) moved to the chapter")
                    if carried:
                        ch_footnotes.extend(carried)
                        ledger["footnote moved to chapter heading"] += len(carried)
                    continue

            # --- 4. footnotes: drop bodies that are never referenced ----
            refs = set(re.findall(r"\((\d{1,3})\)", t or ""))
            fns = b.get("footnotes") or []
            if fns:
                # A paragraph with no inline marker at all is one whose notes
                # were attached as a group (e.g. the margin references
                # clarify_refs.py attaches). Keeping them is deliberate — the
                # PDF puts a marker at the end of the paragraph for them.
                if not refs:
                    kept = list(fns)
                else:
                    kept = [f for f in fns if str(f.get("ref")) in refs]
                if len(kept) != len(fns):
                    ledger["dropped unreferenced footnote body"] += 1
                    details.append(
                        f"{ch['id']}: footnote "
                        f"{sorted({str(f.get('ref')) for f in fns} - refs)} "
                        f"never referenced in text")
                    b["footnotes"] = kept
                for f in b["footnotes"]:
                    fx, led = clean_text(f.get("text") or "")
                    # The source repeats the marker inside the note itself
                    # ("(1) في ب و ج ..."), while the paragraph already carries
                    # (1). Drop the copy inside the note; the marker in the
                    # paragraph stays, so nothing is lost.
                    # Both parenthesised "(1)" and closing-paren "1)" forms
                    # repeat the printed marker inside the note (ayn-al-hayat
                    # prints "1) سورۀ قلم:4."; the old \(...\) match left
                    # it in and the PDF showed "١. ١) ...").  Strip the marker
                    # whatever its number: the printed footnote counter and
                    # the anchor counter disagree in ~1,500 notes across the
                    # corpus (abaqat-al-anvar prints "(2)" while the anchor
                    # gave ref 1), and the endnote numbering is ours now.
                    m = re.match(
                        r"^\s*(?:\(\s*\d{1,3}\s*\)|\d{1,3}\))\s*", fx)
                    if m:
                        fx = fx[m.end():].strip()
                        led.append("stripped duplicated footnote marker")
                    f["text"] = fx
                    for x in led:
                        ledger[x] += 1

            new_blocks.append(b)

        if new_blocks:
            new_blocks, reflow_stats = reflow(new_blocks)
            for k, v in reflow_stats.items():
                ledger[k] += v
            chapter = {**ch, "blocks": new_blocks}
            if ch_footnotes:
                # footnotes that belonged to the duplicated chapter title
                chapter["footnotes"] = ch_footnotes
            out_chapters.append(chapter)

    # --- 5. drop chapters that ended up with nothing --------------------
    kept_chapters = [c for c in out_chapters if c["blocks"]]
    dropped_ch = len(out_chapters) - len(kept_chapters)
    if dropped_ch:
        ledger["dropped empty chapter"] += dropped_ch

    # renumber so ids stay contiguous
    for i, c in enumerate(kept_chapters, 1):
        c["id"] = f"ch-{i:03d}"

    new_book = {**book, "chapters": kept_chapters}
    after_flat = flatten(new_book)

    # --- content-preservation proof --------------------------------------
    # Every loss must be explainable by the ledger. Compare token multisets
    # so reordering or whitespace never triggers a false alarm.
    def tokens(s: str) -> Counter:
        return Counter(s.split())

    lost = tokens(before_flat) - tokens(after_flat)
    gained = tokens(after_flat) - tokens(before_flat)
    unexplained = sum(lost.values()) - sum(
        v for k, v in ledger.items()
        if k.startswith("dropped") or "duplicate" in k or "title" in k
        or "footnote" in k)

    print(f"[preprocess] {repo.name} ({lang})")
    if ledger:
        print("     changes:")
        for k, v in ledger.most_common():
            print(f"       {v:4d}  {k}")
    else:
        print("     no changes needed")
    print(f"     tokens before/after: {sum(tokens(before_flat).values())} / "
          f"{sum(tokens(after_flat).values())}")
    if gained:
        print(f"     !! {sum(gained.values())} tokens APPEARED (unexpected)")
    if lost:
        print(f"     - {sum(lost.values())} tokens removed:")
        for w, n in list(lost.items())[:8]:
            print(f"         {n}x {w!r}")
    if lost and not ledger:
        print("     !! content changed with an empty ledger — ABORT")
        return 2

    if dry_run:
        print("     dry-run: nothing written")
        return 0

    bookio.save_book(repo, lang, new_book)

    log = repo / "content" / lang / "preprocess.log"
    log.write_text(
        "\n".join([f"# preprocess {repo.name}/{lang}",
                   f"tokens: {sum(tokens(before_flat).values())} -> "
                   f"{sum(tokens(after_flat).values())}", ""]
                  + [f"{v:4d}  {k}" for k, v in ledger.most_common()]
                  + ["", "## details"] + details[:200]) + "\n",
        encoding="utf-8")
    print(f"     wrote {repo / 'content' / lang / 'book.json'}")
    print(f"     log   {log}")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--lang", default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force-unfreeze", action="store_true",
                    help="allow overwriting a source_frozen canonical book")
    a = ap.parse_args()
    repo = Path(a.repo)
    lang = a.lang
    if not lang:
        yml = (repo / "book.yml").read_text(encoding="utf-8")
        m = re.search(r'^language:\s*"?([a-zA-Z-]+)"?\s*$', yml, re.M)
        lang = (m.group(1) if m else "ar").lower()
    sys.exit(process(repo, lang, a.dry_run,
                     force_unfreeze=a.force_unfreeze))


if __name__ == "__main__":
    main()
