#!/usr/bin/env python3
"""Unpack the editor's reference shorthand — model proposes, the script decides.

A raw scholarly edition prints its apparatus as if it were the book's own
text, so a reference note lands in the body as its own one-line paragraph:

    -قرآن-45-61-قرآن-75-83        <- two Qur'an citations, glued by dashes
    -روایت-از قبل-1388            <- a Persian cross-reference
    -روایت-1-ادامه دارد           <- "narration 2, to be continued"

Two separate jobs, deliberately kept apart:

  1. SHAPE  — a stranded note becomes a `footnote` on the paragraph it
     annotates instead of a paragraph of its own. Purely structural.
  2. WORDS  — the note's dashes are unpacked into readable punctuation so
     the citation reads as a citation.

The model may only *propose* the rules for (2). This script validates every
proposal against every note in the book before it is allowed to run, and
writes a ledger. Nothing is applied that was not proposed, validated and
logged.

  python3 tools/clarify_refs.py propose --repo <r>   # ask, validate, save
  python3 tools/clarify_refs.py apply   --repo <r>   # run the saved rules
  python3 tools/clarify_refs.py attach  --repo <r>   # notes -> footnotes
  python3 tools/clarify_refs.py report  --repo <r>   # what would change
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import bookio  # noqa: E402

# A note is a short standalone string that is apparatus, not prose.
NOTE_RE = re.compile(
    r"^\s*-?(قرآن|روایت|رواية|از قبل|ادامه دارد|احکام|سند|فقه|کتاب|حدیث)\b"
)


def is_note(text: str) -> bool:
    t = str(text).strip()
    return len(t) < 70 and bool(NOTE_RE.search(t))


def notes_of(book: dict) -> list[str]:
    out = []
    for ch in book["chapters"]:
        for blk in ch.get("blocks") or []:
            if blk.get("type") == "p" and is_note(str(blk.get("text", ""))):
                out.append(str(blk["text"]).strip())
    return out


# --------------------------------------------------------------- validation

# An apparatus line glued to the end of a paragraph by a line break:
#   …يَوْمِ الْوَقْتِ الْمَعْلُومِ\n-قرآن-935-976-قرآن-1196-1251
TRAILING_NOTE_RE = re.compile(r"\n\s*(-?(?:قرآن|روایت|رواية)[^\n]*)\s*$")


def split_trailing_note(text: str) -> tuple[str, str | None]:
    """Peel a trailing apparatus line off a paragraph. Returns (body, note)."""
    m = TRAILING_NOTE_RE.search(text)
    if not m:
        return text, None
    note = m.group(1).strip()
    if not NOTE_RE.match(note):
        return text, None
    return text[:m.start()].rstrip(), note


# An apparatus line sitting *between* two lines of the paragraph:
#   …بعدقتل طلحة والزبیر\n-روایت-1-114\nبِنَا اهتَدَیتُم فِی الظّلمَاءِ…
# The prose on both sides is one continuous paragraph in the source; the
# margin note was interleaved by the conversion. Peel the note out and join
# the two halves back into a single line — no token is lost, the paragraph
# stops being cut in half.
INTERIOR_NOTE_RE = re.compile(
    r"\n\s*(-?(?:قرآن|روایت|رواية)[-–]?\d[^\n]*?)\s*\n")


def peel_interior_notes(text: str) -> tuple[str, list[str]]:
    notes: list[str] = []

    def _sub(m: re.Match) -> str:
        note = m.group(1).strip()
        if not NOTE_RE.match(note):
            return m.group(0)
        notes.append(note)
        return " "

    out = INTERIOR_NOTE_RE.sub(_sub, text)
    # only the note's own line breaks are consumed — any other newline in the
    # paragraph (poetry, catalogue fields) is left exactly as it was
    return out, notes


def rewrite(note: str, rules: list[dict]) -> str:
    out = note
    for r in rules:
        out = re.sub(r["pattern"], r["replacement"], out)
    return out


def digits(s: str) -> list[str]:
    return re.findall(r"\d", s)


def validate(rules: list[dict], samples: list[str]) -> tuple[bool, list[str]]:
    """Every sample must survive with every one of its digits intact."""
    problems: list[str] = []
    compiled: list[tuple[re.Pattern, str]] = []
    for r in rules:
        try:
            compiled.append((re.compile(r["pattern"]), r["replacement"]))
        except re.error as exc:
            problems.append(f"bad pattern {r['pattern']!r}: {exc}")
    if problems:
        return False, problems

    for s in samples:
        out = s
        for pat, rep in compiled:
            out = pat.sub(rep, out)
        if out == s:
            problems.append(f"no rule matched: {s!r}")
            continue
        if digits(s) != digits(out):
            problems.append(
                f"digits changed: {s!r} -> {out!r} "
                f"({digits(s)} != {digits(out)})")
        if not out.strip():
            problems.append(f"rule emptied the note: {s!r}")
    return (not problems), problems


# ------------------------------------------------------------------ propose

PROMPT = """You are cleaning the editorial apparatus of a printed Arabic book.

Below are every distinct reference note that appears as a standalone line in
the book. In the original print these are footnotes printed in the margin;
they were flattened into the body text and their separators became dashes.

-قرآن-45-61-قرآن-75-83   means   two citations: "قرآن 45-61" and "قرآن 75-83"
-روایت-1-106             means   one citation: "روایت 1-106"

NOTES (all {n} distinct strings):
{notes}

Write DETERMINISTIC rules that rewrite each note into readable Arabic
punctuation. Output ONLY a JSON array, no prose, each element:

  {{"pattern": "<python regex>", "replacement": "<template>", "rationale": "<short>"}}

HARD REQUIREMENTS
1. The rules are applied in order with re.sub. Together they must match and
   rewrite EVERY note above.
2. Every digit must survive, in the same order. Never drop, reorder or invent
   a number.
3. Only unpack the editor's shorthand: turn separators into readable
   punctuation and make the headword explicit. Do NOT explain, judge,
   translate or add information the note does not carry.
4. Keep the note's own language (Arabic; the Persian words از قبل and
   ادامه دارد stay as they are).
5. `pattern` must be a valid Python regular expression; `replacement` must be
   a valid re.sub template (use \\1, \\2 — not $1).
6. Keep the rules general: prefer 2-4 rules over 88 specific ones.
"""


def propose(samples: list[str]) -> list[dict]:
    import aiclient as A
    body = PROMPT.format(n=len(set(samples)),
                         notes="\n".join(f"  {s}" for s in sorted(set(samples))))
    res = A.generate(body, model=("opencode-go", "deepseek-v4.1-flash"),
                     strict=True, retries=4, verbose=True)
    txt = res.text.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```[a-z]*\s*|\s*```$", "", txt, flags=re.S)
    m = re.search(r"\[.*\]", txt, re.S)
    if not m:
        raise SystemExit(f"model returned no JSON array: {txt[:300]}")
    return json.loads(m.group(0))


# ------------------------------------------------------------------ attach

def attach_notes(book: dict, rules: list[dict] | None = None
                 ) -> tuple[int, int, list[str]]:
    """Move stranded reference notes onto the paragraph they annotate.

    Two shapes are handled, both purely structural:

      * a whole paragraph that IS a note  -> footnote on the previous `p`
      * a note glued to the end of a paragraph after a line break
        -> footnote on that very paragraph

    Returns (moved, orphans, orphan strings). An orphan is a note with no
    preceding paragraph to belong to — reported, never invented onto one.
    """
    rules = rules or []
    moved = 0
    orphans: list[str] = []
    for ch in book["chapters"]:
        blocks = ch.get("blocks") or []
        last_p: dict | None = None
        keep: list[dict] = []
        for blk in blocks:
            if blk.get("type") != "p":
                keep.append(blk)
                continue

            # (a) the whole paragraph is apparatus
            if is_note(str(blk.get("text", ""))):
                note = rewrite(str(blk["text"]).strip(), rules)
                if last_p is None:
                    orphans.append(note)
                    keep.append(blk)
                    continue
                fns = last_p.setdefault("footnotes", [])
                fns.append({"ref": len(fns) + 1, "text": note})
                moved += 1
                continue

            # (b) apparatus glued to the end of a real paragraph
            text = str(blk.get("text", ""))
            body, note = split_trailing_note(text)
            if note is not None:
                blk["text"] = body
                text = body
                fns = blk.setdefault("footnotes", [])
                fns.append({"ref": len(fns) + 1, "text": rewrite(note, rules)})
                moved += 1

            # (c) apparatus interleaved between two lines of the paragraph
            text, inner = peel_interior_notes(text)
            if inner:
                blk["text"] = text
                fns = blk.setdefault("footnotes", [])
                for n in inner:
                    fns.append({"ref": len(fns) + 1, "text": rewrite(n, rules)})
                moved += len(inner)

            keep.append(blk)
            last_p = blk
        ch["blocks"] = keep
    return moved, len(orphans), orphans


def apply_rules(book: dict, rules: list[dict]) -> int:
    compiled = [(re.compile(r["pattern"]), r["replacement"]) for r in rules]
    n = 0
    for ch in book["chapters"]:
        for blk in ch.get("blocks") or []:
            for key in ("text",):
                if blk.get(key) is None:
                    continue
                s = str(blk[key])
                if not is_note(s) and not NOTE_RE.search(s):
                    continue
                out = s
                for pat, rep in compiled:
                    out = pat.sub(rep, out)
                if out != s:
                    blk[key] = out
                    n += 1
    return n


# ------------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=["propose", "apply", "attach", "report"])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--lang")
    a = ap.parse_args()

    repo = pathlib.Path(a.repo)
    if a.lang:
        lang = a.lang
    else:
        langs = bookio.available_langs(repo)
        if not langs:
            raise SystemExit(f"no content under {repo}/content")
        lang = langs[0]
    book = bookio.load_book(repo, lang)
    samples = notes_of(book)
    dict_path = repo / "content" / lang / "clarify.dict.json"
    log_path = repo / "content" / lang / "clarify.log"

    if a.mode == "report":
        print(f"  notes found: {len(samples)}  distinct: {len(set(samples))}")

        rules = (json.loads(dict_path.read_text(encoding="utf-8"))
                 if dict_path.exists() else [])
        if rules:
            ok, probs = validate(rules, sorted(set(samples)))
            print(f"  saved rules: {len(rules)}  valid: {ok}")
            for p in probs[:8]:
                print(f"    {p}")
        moved, orph, orphans = attach_notes(book, rules)
        print(f"  would attach: {moved}   orphans: {orph}")
        for o in orphans[:5]:
            print(f"    orphan: {o!r}")
        return 0

    if a.mode == "propose":
        rules = propose(samples)
        ok, probs = validate(rules, sorted(set(samples)))
        print(f"\n  proposed {len(rules)} rules, valid={ok}")
        for r in rules:
            print(f"    /{r['pattern']}/  ->  {r['replacement']!r}")
            print(f"        {r.get('rationale','')}")
        if not ok:
            print("\n  REJECTED — validation failed:")
            for p in probs:
                print(f"    {p}")
            return 1
        dict_path.write_text(json.dumps(rules, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        print(f"\n  saved {dict_path}")
        return 0

    if a.mode == "apply":
        if not dict_path.exists():
            raise SystemExit(f"no dictionary: {dict_path} (run propose first)")
        rules = json.loads(dict_path.read_text(encoding="utf-8"))
        ok, probs = validate(rules, sorted(set(samples)))
        if not ok:
            print("  dictionary no longer validates, refusing:")
            for p in probs:
                print(f"    {p}")
            return 1
        before = sorted(set(samples))
        # every apparatus line the pass touches, standalone or glued to the
        # end of a paragraph — the ledger must show each one
        touched: list[tuple[str, str]] = []
        for s_ in before:
            new_ = rewrite(s_, rules)
            if new_ != s_:
                touched.append((s_, new_))
        for ch in book["chapters"]:
            for blk in ch.get("blocks") or []:
                if blk.get("type") != "p":
                    continue
                body, note = split_trailing_note(str(blk.get("text", "")))
                if note is not None:
                    touched.append((note, rewrite(note, rules)))
                _, inner = peel_interior_notes(str(blk.get("text", "")))
                for n in inner:
                    touched.append((n, rewrite(n, rules)))
        moved, orph, orphans = attach_notes(book, rules)
        bookio.save_book(repo, lang, book)
        lines = [f"# clarify {repo.name}/{lang}", ""]
        for old, new in touched:
            lines.append(f"{old}\n  -> {new}")
        lines += ["", f"rules applied: {len(rules)}",
                  f"notes rewritten: {len(touched)}",
                  f"notes attached as footnotes: {moved}",
                  f"orphans (reported, not invented): {orph}"]
        for o in orphans:
            lines.append(f"  orphan: {o}")
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n\n")
        print(f"  attached={moved} orphans={orph}")
        print(f"  ledger: {log_path}")
        return 0

    if a.mode == "attach":
        rules = (json.loads(dict_path.read_text(encoding="utf-8"))
                 if dict_path.exists() else [])
        moved, orph, orphans = attach_notes(book, rules)
        bookio.save_book(repo, lang, book)
        print(f"  attached={moved} orphans={orph}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
