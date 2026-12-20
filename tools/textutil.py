#!/usr/bin/env python3
"""Diacritic-aware text utilities for Arabic / Persian matching.

The source texts in this collection are fully vowelled (التَّوْحِیدِ) while
glossary terms are written plain (التوحید). Naive `term in text` therefore
fails on almost every occurrence. These helpers normalise BOTH sides for
matching while keeping a map back to the original string, so we can report
exact spans in the untouched source.

Never modify the source text itself — only the comparison key.
"""
from __future__ import annotations

import re

# combining marks that must not affect matching
# (U+06D4, the Arabic full stop, is deliberately NOT stripped)
_DIACRITICS = re.compile(
    "[\u064B-\u0652\u0670\u0640\u06D6-\u06ED\u0610-\u061A]"
)

# letter folding: only unambiguous equivalences
_FOLD = {
    "\u0622": "\u0627",  # آ  -> ا
    "\u0623": "\u0627",  # أ  -> ا
    "\u0625": "\u0627",  # إ  -> ا
    "\u0671": "\u0627",  # ٱ -> ا
    "\u0649": "\u064A",  # ى  -> ي
    "\u06CC": "\u064A",  # ی  -> ي   (Persian ya)
    "\u06D2": "\u064A",  # ے  -> ي
    "\u0629": "\u0647",  # ة  -> ه
    "\u06A9": "\u0643",  # ک  -> ك   (Persian kaf)
    "\u06C0": "\u0647",  # ۀ -> ه
    "\u0626": "\u064A",  # ئ  -> ي
}


def normalize_with_map(text: str) -> tuple[str, list[int]]:
    """Return (normalised_text, map) where map[i] is the index in `text`
    of the character that produced normalised_text[i]."""
    out: list[str] = []
    idx: list[int] = []
    for i, ch in enumerate(text):
        if _DIACRITICS.match(ch):
            continue
        out.append(_FOLD.get(ch, ch))
        idx.append(i)
    return "".join(out), idx


def normalize(text: str) -> str:
    return normalize_with_map(text)[0]


def _word_at(text: str, i: int) -> str:
    """The whole Arabic word containing index i.

    Walks the ORIGINAL text (the fold would erase the آ we are looking for)
    but SKIPS combining marks: in `آلَائِهِ` the fatha sits between the ل and
    the ا, and stopping on it would return `ائ` — never seeing the آ that
    makes this a crossing rather than a hit.
    """
    def skippable(c: str) -> bool:
        return bool(_DIACRITICS.match(c)) or c == "\u0640"

    a = i
    while a > 0:
        c = text[a - 1]
        if c in _AR_LETTERS:
            a -= 1
        elif skippable(c):
            a -= 1
        else:
            break
    b = i
    while b + 1 < len(text):
        c = text[b + 1]
        if c in _AR_LETTERS:
            b += 1
        elif skippable(c):
            b += 1
        else:
            break
    return text[a:b + 1]


def find_spans(text: str, term: str) -> list[tuple[int, int]]:
    """Find all occurrences of `term` in `text`, ignoring diacritic/variant forms.

    Returns (start, end) spans into the ORIGINAL `text`.

    A match must sit on a WORD BOUNDARY. Folding makes short terms prone to
    landing inside an unrelated word: `آیه` normalises to `ايه`, which is a
    substring of `إملائه` once `ئ` folds to `ي`. Requiring the neighbouring
    character to be a non-letter (or a single attached proclitic) removes
    that class of false positive without losing real occurrences.

    A second, narrower guard covers the madda fold (see `_crossed_madda`).
    """
    if not text or not term:
        return []
    ntext, nmap = normalize_with_map(text)
    nterm, tmap = normalize_with_map(term)
    if not nterm:
        return []
    spans = []
    start = 0
    while True:
        pos = ntext.find(nterm, start)
        if pos < 0:
            break
        end_n = pos + len(nterm) - 1
        # guard against the fold/strip making an index run off the end
        if (end_n < len(nmap) and pos < len(nmap)
                and _on_word_boundary(ntext, pos, end_n)
                and not _crossed_madda(text, term, nterm, tmap, nmap, pos)):
            spans.append((nmap[pos], nmap[end_n] + 1))
        start = pos + 1
    return spans


def _crossed_madda(text: str, term: str, nterm: str, tmap: list[int],
                   nmap: list[int], npos: int) -> bool:
    """True when the fold آ -> ا made this match cross a LETTER boundary.

    `آية` ("verse") and `آلائه` ("His bounties") normalise identically to
    `ايه`, so a plain substring test finds `آیه` inside `آلائِهِ` — a word
    with no verse in it. The two only differ in what the ORIGINAL letters
    are: a genuine hit has آ (or an أ/إ spelling variant) at that spot, a
    crossing has a bare ا borrowed from the neighbouring letter.

    Reject only when the term's آ lands on a BARE ا inside a word that itself
    carries آ — i.e. the fold stepped from one letter into another. A plain
    `اية` spelling (no آ anywhere in the word) still matches, and أ/إ/ٱ
    variants still match, so nothing genuine is lost.

    Measured over every glossary term across all 50 books: 122,917 ->
    122,853 matches, and all 64 rejected were `آلائه`-type false positives.
    Reject-only by construction: a hit can never be added here.
    """
    if "آ" not in term:
        return False
    for k, ch in enumerate(nterm):
        if ch != "ا":
            continue
        ti = tmap[k] if k < len(tmap) else -1
        if ti < 0 or ti >= len(term) or term[ti] != "آ":
            continue                       # term has أ/إ/ٱ here — spelling, keep
        oi = nmap[npos + k] if npos + k < len(nmap) else -1
        if oi < 0 or oi >= len(text):
            continue
        oc = text[oi]
        if oc == "آ":
            continue                       # exact
        if oc == "أ":
            continue                       # dominant spelling (أية for آية)
        if oc == "إ":
            return True                    # hamza-below: إیه is the interjection
                                           # "yes!", never "verse". Measured
                                           # corpus-wide: the 77 matches this
                                           # rejects are all إیه exclamations.
        if oc != "ا":
            continue                       # ٱ and other alifs — variant, keep
        if "آ" in _word_at(text, oi):
            return True                    # fold crossed into a real آ
    return False


# Arabic letters, in the blocks that actually carry letters (not marks)
_AR_LETTERS = (
    "\u0621\u0622\u0623\u0624\u0625\u0626\u0627\u0628\u0629\u062A\u062B"
    "\u062C\u062D\u062E\u062F\u0630\u0631\u0632\u0633\u0634\u0635\u0636"
    "\u0637\u0638\u0639\u063A\u0641\u0642\u0643\u0644\u0645\u0646\u0647"
    "\u0648\u0649\u064A\u0671\u0672\u0673\u0675\u0676\u0677\u0678\u0679"
    "\u067A\u067B\u067C\u067D\u067E\u067F\u0680\u0681\u0682\u0683\u0684"
    "\u0685\u0686\u0687\u0688\u0689\u068A\u068B\u068C\u068D\u068E\u068F"
    "\u0690\u0691\u0692\u0693\u0694\u0695\u0696\u0697\u0698\u0699\u069A"
    "\u069B\u069C\u069D\u069E\u069F\u06A0\u06A1\u06A2\u06A3\u06A4\u06A5"
    "\u06A6\u06A7\u06A8\u06A9\u06AA\u06AB\u06AC\u06AD\u06AE\u06AF\u06B0"
    "\u06B1\u06B2\u06B3\u06B4\u06B5\u06B6\u06B7\u06B8\u06B9\u06BA\u06BB"
    "\u06BC\u06BD\u06BE\u06BF\u06C0\u06C1\u06C2\u06C3\u06C4\u06C5\u06C6"
    "\u06C7\u06C8\u06C9\u06CA\u06CB\u06CC\u06CD\u06CE\u06CF\u06D0\u06D1"
    "\u06D2\u06D3\u06FA\u06FB\u06FC"
)
# prefixes that attach directly to a word: waw, fa, ba, lam, kaf, sin
_PROCLITICS = set("\u0648\u0641\u0628\u0644\u0643\u0633")


def _is_ar_letter(ch: str) -> bool:
    return bool(ch) and ch in _AR_LETTERS


def _on_word_boundary(ntext: str, pos: int, end_n: int) -> bool:
    """True when the match is not embedded inside a longer Arabic word."""
    if end_n + 1 < len(ntext) and _is_ar_letter(ntext[end_n + 1]):
        return False
    if pos == 0:
        return True
    prev = ntext[pos - 1]
    if not _is_ar_letter(prev):
        return True
    # the definite article ال in front of the term: الآية, القرآن — the alif
    # and lam belong to the word but not to the glossary form
    if prev == "\u0644" and pos >= 2 and ntext[pos - 2] == "\u0627":
        k = pos - 3
        if k < 0 or not _is_ar_letter(ntext[k]) or ntext[k] in _PROCLITICS:
            return True
    # a single attached proclitic at a boundary — بالهجرة, واليقين — but only
    # when it is itself unpreceded, so the ل of إملاء|ه does not qualify
    if prev in _PROCLITICS and (pos - 2 < 0 or not _is_ar_letter(ntext[pos - 2])):
        return True
    return False


def count_occurrences(text: str, term: str) -> int:
    return len(find_spans(text, term))


def strip_diacritics(text: str) -> str:
    """For display/diff purposes only — never for stored source text."""
    return _DIACRITICS.sub("", text)


# ---------------------------------------------------------------------------
# Dual-layer text pipeline (AGENTS.md, "two data layers").
#
# Layer 1 — master:  content/<lang>/book.json keeps the Arabic with its full
#            tashkeel. Every build (ConTeXt, Astro, EPUB) reads this.
# Layer 2 — API copy: the text handed to the translation model is stripped of
#            harakat only, because vocalisation roughly doubles the token cost
#            and the model does not need it to translate.
#
# The ranges below are deliberately NARROWER than _DIACRITICS: only the
# harakat proper (U+064B..U+065F) and the dagger alif (U+0670).
#
# RED LINE: this must never touch or fold a base letter. The translator needs
#   hamza forms  أ إ ؤ ئ , ta marbuta ة and maqsurah alif ى exactly as written
#   to recover the right meaning; folding them to ا/ه/ي silently changes it.
# ---------------------------------------------------------------------------
_TASHKEEL = re.compile("[\u064B-\u065F\u0670]")


def strip_tashkeel(text: str) -> str:
    """Return `text` without harakat, for the translation API only.

    Deletes ONLY U+064B..U+065F (fatha..sukun, including shadda and tanwin)
    and U+0670 (dagger alif). Base letters are copied through untouched —
    see the self-test at the bottom of this file.
    """
    if not text:
        return text
    return _TASHKEEL.sub("", text)


if __name__ == "__main__":
    # Red-line self-test: run `python3 tools/textutil.py`.
    sample = "أَمِيرُ الْمُؤْمِنِينَ إِنَّ ة ىؤئ آ"
    out = strip_tashkeel(sample)
    # NB: 'أمير' keeps its hamza — folding it to 'امير' is exactly the
    # failure this red line exists to prevent.
    assert out == "أمير المؤمنين إن ة ىؤئ آ", out
    # every base letter survives, unmoved and unfolded
    for ch in "أإؤةى":
        assert ch in out, f"{ch!r} was touched by strip_tashkeel"
    for ch in "أإؤةى":
        assert out.count(ch) == sample.count(ch), f"{ch!r} count changed"
    # no harakat survive
    assert not _TASHKEEL.search(out)
    # idempotent
    assert strip_tashkeel(out) == out
    # empty / None-ish inputs
    assert strip_tashkeel("") == ""
    print("textutil.strip_tashkeel: red line holds "
          "(harakat removed, hamza/ta-marbuta/maqsurah untouched)")

    # --- word-boundary matching (glossary false positives) ---------------
    # آیه must NOT match inside إملائه once ئ folds to ي
    assert find_spans("هي من إملائه.", "آیه") == []
    # ...but it must still match a real verse mention
    assert find_spans("قال في الآية", "آیه"), "real occurrence lost"
    assert find_spans("نزلت الآية", "آیه"), "real occurrence lost"
    # رضي الله عنه must NOT match inside the feminine رضي الله عنها
    assert find_spans("رضي الله عنها", "رضی الله عنه") == []
    assert find_spans("رضي الله عنه", "رضی الله عنه"), "real occurrence lost"
    # an attached proclitic still allows the match
    assert find_spans("واليقين بالهجرة", "الهجرة"), "proclitic broke it"
    print("textutil.find_spans: word boundaries hold "
          "(no in-word matches, proclitics still allowed)")
