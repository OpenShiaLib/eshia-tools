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


def find_spans(text: str, term: str) -> list[tuple[int, int]]:
    """Find all occurrences of `term` in `text`, ignoring diacritics/variants.

    Returns (start, end) spans into the ORIGINAL `text`.
    """
    if not text or not term:
        return []
    ntext, nmap = normalize_with_map(text)
    nterm = normalize(term)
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
        if end_n < len(nmap) and pos < len(nmap):
            spans.append((nmap[pos], nmap[end_n] + 1))
        start = pos + 1
    return spans


def count_occurrences(text: str, term: str) -> int:
    return len(find_spans(text, term))


def strip_diacritics(text: str) -> str:
    """For display/diff purposes only — never for stored source text."""
    return _DIACRITICS.sub("", text)
