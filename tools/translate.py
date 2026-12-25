#!/usr/bin/env python3
"""AI translation engine for the Eshia collection.

Design
------
* Translation is AI-driven (no Google Translate / no statistical MT).
* Every call carries the merged glossary (global + book) so the same source
  term renders identically in every segment, every chapter, every book.
* Source and target keep the *same structure*, so the site and PDF builders
  work unchanged for any language. `content/<lang>/book.json` is assembled
  from `content/<src>/book.json` + `segments.json`.
* Resumable: finished segments are persisted in `segments.json`; a crashed
  run continues where it stopped.
* Never edits the source. Never silently drops a segment — failures are
  retried, then reported.

Output layout (per repo):
  content/<lang>/segments.json   flat map: global block index -> translation
  content/<lang>/book.json       assembled, same schema as the source
  content/<lang>/book.md         human-readable mirror
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402
from aiclient import DEFAULT_MODEL, STRONG_MODEL, generate  # noqa: E402
from glossary import LANGS, entries_for_text, load_merged  # noqa: E402
from textutil import strip_tashkeel  # noqa: E402

TRANSLATABLE = {"p", "h"}   # page/hr/image blocks pass through untouched

# languages written in Latin (or other non-Arabic) script: leftover Arabic
# in the output is a red flag worth reporting
NON_ARABIC_SCRIPT = {"en", "fr", "es", "pt", "ru", "zh", "hi", "ja", "id"}

# Targets whose script has no Latin letters at all. Latin prose in these is
# always a leak: an English word the model could not resist, or an English
# glossary parenthetical that has no business sitting inside Japanese,
# Chinese, Devanagari, Persian, Urdu or Cyrillic text.
NON_LATIN_TARGET = {"ar", "fa", "ur", "ru", "zh", "hi", "ja"}
TITLE_BOOK_GI = 900_000_000
TITLE_CH_BASE = 900_000_001
# 4+ letters, so short codes (BP, SMS, PDF) never trip it; ISBN/EPUB are
# allowed explicitly in case the source spells them differently.
LATIN_WORD_RE = re.compile(r"[A-Za-z]{4,}")
LATIN_CODES = {"bp", "isbn", "pdf", "epub", "doi"}

SYSTEM_TEMPLATE = """You are a senior translator of classical Islamic \
scholarship (Shi'i hadith, fiqh and kalaam prose) from {src} into {target}.

MANDATORY RULES
1. Translate EVERY item you are given, in the same order, same count.
2. Preserve literary and scholastic register. Do not modernise, simplify, \
summarise, or "improve" the argument.
3. Use the GLOSSARY exactly. A glossary term must appear in your translation \
in the form given. Deviation is a defect.
4. Keep proper names, isnad chains and citations recognisable, using the \
glossary's transliteration where one is given.
4b. PROPER ISLAMIC TITLES: Never translate proper titles such as أمير المؤمنين / \
امیرالمؤمنین semantically (never 'Commander of the Faithful', 'Commandeur des \
Croyants', 'Comandante de los Creyentes', etc.); always keep them as the proper \
transliterated title given in the glossary (e.g. Amir al-Mu'minin).
5. Preserve every number, every footnote reference written like (1), and any \
leading hadith number such as "10-".
5a. A PARENTHESISED NUMBER IS TEXT: `(021)`, `(0098311)`, `(1407)` are
an area code, a country code, a year — copy them exactly. Do NOT delete
one because you cannot find a footnote for it; only a marker that the
SOURCE omits may be absent from your output.
5b. FOOTNOTES: a note given in "f" belongs to the block. Copy it into "f" \
unchanged in count and ref. It is referenced INLINE only when the source \
text itself contains a marker like (1). If the source text contains NO such \
marker, do NOT invent one — the layout attaches the note to the block \
automatically. A marker the source does not have is a defect.
6. Never add commentary, notes, warnings, transliteration aids, or opinions.
6b. FOOTNOTE TEXT IS TEXT: translate every "t" inside "f" too — never copy \
it over in Arabic inside a non-Arabic target (Qur'an, hadith, report...).
6c. Never RESCRIPTURE a citation. `Qur'an 935-976` means index entries 935 \
to 976: keep those exact numbers and that exact form. Rewriting it as \
`Qur'an 9:35-9:76` invents a chapter:verse reference that is not in the \
book. Numbers inside footnotes are copied, not interpreted.
6d. EMBEDDED ARABIC & SCRIPT PURITY: In Persian or mixed-language sources, \
embedded Arabic Qur'anic verses, hadiths, supplications, and book titles \
MUST also be translated fully into {target} — never copy Arabic or Persian \
words untranslated into a non-Arabic target. When {target} is Arabic (ar), \
use standard Arabic letters (ي ك, never Persian ی ک گ چ پ ژ) and translate \
Persian book titles/phrases rather than leaving them in Persian.
7. Do not wrap the text in quotation marks or add speaker labels.
8. Output ONLY the JSON array described in the TASK. No prose, no markdown \
fence.

GLOSSARY (authoritative)
{glossary}

FIXED HONORIFICS AND TITLES — apply in EVERY paragraph, even when the
GLOSSARY above does not list them for this batch.
  * Honorifics are given in parentheses: KEEP the parentheses. They are
    insertions standing apart from the clause they interrupt, not members
    of it, and the parentheses are what tells the reader so.
  * Titles and fixed terms are nouns in the sentence: add no parentheses
    of your own.
{fixed}

STYLE
{style}
"""

TASK_TEMPLATE = """TASK
Translate each element of the input array. Return a JSON array of the SAME \
length, in the SAME order. Each element must be an object:

  {{"i": <echo of input index>, "t": "<translated main text>",
    "f": [{{"r": <footnote ref>, "t": "<translated footnote text>"}}]}}

Omit "f" when the input element has no "f". Do not add or drop footnotes.

INPUT:
{payload}
"""


# ------------------------------------------------------------- structure

def flat_blocks(book: dict) -> list[tuple[int, int, dict]]:
    """[(chapter_index, block_index, block), ...] in reading order."""
    out = []
    for ci, ch in enumerate(book["chapters"]):
        for bi, blk in enumerate(ch["blocks"]):
            out.append((ci, bi, blk))
    return out


def is_translatable(blk: dict) -> bool:
    if blk.get("type") not in TRANSLATABLE:
        return False
    cleaned = re.sub(r"[\u200c\u200d\u200e\u200f\u0640]", "",
                     strip_tashkeel(blk.get("text", "")))
    return bool(cleaned.strip())


# ------------------------------------------------------------ prompt bits

def glossary_block_for(terms: list[dict], texts: list[str],
                      lang: str | None = None) -> str:
    """Only glossary terms that actually occur in this batch.

    The rendering MUST be looked up for the TARGET language; omitting `lang`
    silently used the first language (English), which pushed English
    glossary forms into fa/zh/etc. prompts.
    """
    seen: dict[str, dict] = {}
    for t in texts:
        for h in entries_for_text(terms, t,
                                  langs=[lang] if lang else None):
            key = h["source"]
            if key and key not in seen:
                seen[key] = h
    if not seen:
        return "(none of the listed terms occur in this batch)"
    lines = []
    for h in seen.values():
        line = f"- {h['source']}  =>  {h['render']}"
        if h.get("note"):
            line += f"   [{h['note']}]"
        lines.append(line)
    return "\n".join(lines)


def style_block(policy: dict) -> str:
    bits = []
    if policy.get("register"):
        bits.append(f"Register: {policy['register']}")
    if policy.get("transliteration"):
        bits.append(f"Transliteration: {policy['transliteration']}")
    forbid = policy.get("forbidden") or []
    if forbid:
        bits.append("Forbidden: " + "; ".join(forbid))
    return "\n".join(bits) or "Formal scholastic register."


# Entries marked `always: true` in glossary/global.yml must appear in EVERY
# paragraph, not only in batches where glossary matching happened to find
# them: honorific insertions and fixed titles are that frequent. One source
# of truth, so the prompt and qa_segment can never drift apart.
def fixed_block(terms: list[dict], lang: str) -> str:
    """The honorific / title table, always injected into the prompt.

    Honorifics are rendered inside parentheses — they are insertions, not
    members of the clause they interrupt. Titles are nouns and carry no
    parentheses. Both come straight from the glossary's `render` map.
    """
    lines = []
    for t in terms:
        if not t.get("always"):
            continue
        rendering = (t.get("render") or {}).get(lang)
        if not rendering:
            continue
        lines.append(f"  {t['source']}  ->  {rendering}")
    return "\n".join(lines) if lines else "  (no fixed terms for this target)"


def payload_for(batch: list[tuple[int, dict]]) -> str:
    """Serialise a batch for the translation API.

    DUAL-LAYER RULE: the Arabic master keeps its full tashkeel; the copy that
    goes over the wire does not. Vocalisation roughly doubles the token cost
    and the model does not need it — but only the harakat are dropped
    (U+064B..U+065F, U+0670). Base letters pass through untouched so the
    model still sees hamza forms, ta marbuta and maqsurah alif.
    """
    items = []
    for gi, blk in batch:
        item: dict = {"i": gi, "t": strip_tashkeel(blk["text"]).replace("\u0640", "")}
        if blk.get("footnotes"):
            item["f"] = [{"r": f.get("ref"),
                          "t": strip_tashkeel(f.get("text") or "").replace("\u0640", "")}
                         for f in blk["footnotes"]]
        items.append(item)
    return json.dumps(items, ensure_ascii=False, indent=1)


# ----------------------------------------------------------------- parse

def parse_response(text: str, expected: set[int]) -> dict[int, dict]:
    """Parse the model's JSON array into {global_index: translation}."""
    s = text.strip()
    # strip a stray markdown fence if the model added one anyway
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    start = s.find("[")
    end = s.rfind("]")
    if start < 0 or end <= start:
        raise ValueError(f"no JSON array in response: {s[:400]}")
    data = json.loads(s[start:end + 1])
    if not isinstance(data, list):
        raise ValueError("response is not a JSON array")

    out: dict[int, dict] = {}
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"item {i} is not an object")
        idx = item.get("i")
        if not isinstance(idx, int):
            idx = None
        if idx is None or idx not in expected:
            # fall back to positional mapping when the model mislabels
            if i < len(expected_list(expected)):
                idx = sorted(expected)[i]
            else:
                raise ValueError(f"item {i} has unusable index {item.get('i')!r}")
        if not str(item.get("t", "")).strip():
            raise ValueError(f"item {idx} has empty translation")
        fns = item.get("f") if isinstance(item.get("f"), list) else []
        norm_fns = []
        for fn in fns:
            if isinstance(fn, dict):
                nf = dict(fn)
                if "r" in nf and nf["r"] is not None:
                    nf["r"] = fold_digit_script(str(nf["r"])).strip()
                norm_fns.append(nf)
            else:
                norm_fns.append(fn)
        out[idx] = {"t": str(item["t"]), "f": norm_fns}
    return out


def expected_list(expected: set[int]) -> list[int]:
    return sorted(expected)


# ------------------------------------------------------------------- QA

ARABIC_RE = re.compile("[\u0600-\u06FF]")
DIGIT_RE = re.compile(r"\d+")

# Persian (U+06F0..) and Arabic-Indic (U+0660..) numerals denote the SAME
# numbers as ASCII; a Persian text legitimately writes ۴۳ where the Arabic
# master writes 43. Compare numeral VALUE, never numeral SCRIPT — folding
# both sides keeps `43 -> 44` a real defect while `43 -> ۴۳` is not.
_DIGIT_SCRIPT_TABLE = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩०१२३४५६७८९",
                                    "0123456789" * 3)


def fold_digit_script(s: str) -> str:
    return (s or "").translate(_DIGIT_SCRIPT_TABLE)


# Languages whose PDF fonts actually CONTAIN Persian/Arabic-Indic numerals:
# NotoNaskhArabic, Vazirmatn and Amiri do; Noto Serif, Noto Serif SC/JP and
# Noto Serif Devanagari do not. In those fonts ConTeXt drops the glyph with
# no .notdef box, so `۱۴۰۷` printed as nothing at all — the English PDF
# read "the First Imam,  before the Hijra - AH" and "AH = ." with the year
# silently gone. Digit VALUE is unchanged either way (QA compares through
# fold_digit_script), so this only fixes what the reader can see.
_NATIVE_DIGIT_LANGS = {"ar", "fa", "ur"}


def normalize_digit_script(s: str, lang: str | None) -> str:
    """ASCII numerals in targets whose font lacks Persian/Arabic-Indic ones."""
    if not s or (lang in _NATIVE_DIGIT_LANGS):
        return s
    return s.translate(_DIGIT_SCRIPT_TABLE)
# CJK/Japanese input may emit full-width parentheses and digits; normalise
# them to ASCII so verse markers `(1)` match the source exactly.
_FW_MARKER_TABLE = str.maketrans("０１２３４５６７８９（）", "0123456789()")


def normalize_fullwidth_markers(s: str) -> str:
    """Full-width `（１）` -> ASCII `(1)`, whitespace inside the parens
    collapsed. The DIGITS ARE COPIED, never passed through int(): that
    turned the area code `(021)` into `(21)`, after which
    strip_invented_markers saw a number the source does not have and
    deleted it — losing the Tehran area code from every Chinese build."""
    s = (s or "").translate(_FW_MARKER_TABLE)
    return re.sub(r"\(\s*(\d{1,3})\s*\)", r"(\1)", s)


def normalize_number_separator(s: str) -> str:
    """`89ـ و از خطبة` -> `89- و از خطبة`.

    The source numbers every sermon/letter/hikma heading `1-` .. `480-`.
    A model writing Persian occasionally reaches for the tatweel (kashida)
    as the dash — `۸۹ـ` — which prints as a connected stroke rather than a
    separator and breaks the visual run of 809 numbered headings. Only a
    tatweel immediately after a LEADING number is touched; tatweel used to
    elongate a word inside the text is left alone.
    """
    if not s:
        return s
    return re.sub(r"^(\s*\d+)\s*\u0640+", r"\1-", s)


def strip_invented_markers(src_text: str, tgt_text: str,
                           refs: list | None = None) -> str:
    """Drop `(N)` from the TARGET when the SOURCE has no such marker.

    This corpus attaches footnotes to the block without writing `(N)`
    anywhere in the text — the layout appends the marker at the end of the
    paragraph (build_pdf, build_epub). A model that sees the note in `f`
    tends to "helpfully" reference it inline, which leaves the translation
    carrying a marker the Arabic master does not have: every marker check
    then fails, and the marker would print at a different place than the
    Arabic does.

    Target-only normalisation (the master is never touched), and only for
    numbers that are actual footnote refs of this block — a parenthesised
    figure that is not a note ref is left alone.
    """
    if not tgt_text or not src_text:
        return tgt_text
    have = set(MARKER_RE.findall(fold_digit_script(src_text)))
    refs = refs or []
    wanted = {str(r).strip() for r in refs if str(r).strip()}
    drop = {m for m in MARKER_RE.findall(fold_digit_script(tgt_text))
            if m not in have and (not wanted or m in wanted)}
    if not drop:
        return tgt_text
    return re.sub(r"\(\s*(\d{1,3})\s*\)",
                  lambda m: "" if m.group(1) in drop else m.group(0),
                  tgt_text)


# Footnote reference markers only: (1), (2) … Honorifics are parenthesised
# too but never numeric, so this pattern cannot be confused with them.
# A target may complete an unclosed source marker (one source occurrence is
# `(48` missing `)`); compare marker sequences tolerantly on that boundary.
MARKER_RE = re.compile(r"\((\d{1,3})(?:\)|(?=\s|$))")


_FOLD_TABLE = str.maketrans({
    "ي": "ی", "ى": "ی", "ك": "ک", "ة": "ه", "أ": "ا", "إ": "ا",
    "ٱ": "ا", "，": ",", "،": ",", "（": "(", "）": ")",
    "’": "'", "‘": "'", "“": '"', "”": '"',
})


# Articles a glossary rendering may carry that the running text drops or
# contracts away. French contracts them onto the preposition instead
# ("le Messager" -> "du Messager", "les Parjures" -> "des Parjures"), so the
# bare noun phrase is what actually appears; the same holds for Spanish
# "del Sagrado Coran" and for English after a vocative ("O Commander of the
# Faithful"). Only the ARTICLE may differ — the lexical content must match.
_LEADING_ARTICLE = re.compile(
    r"^(?:al[-\u200c ]|the\s+|an?\s+"
    r"|le\s+|la\s+|les\s+|l[’']"
    r"|el\s+|los\s+|las\s+|un\s+|una\s+"
    r"|o\s+|os\s+|as\s+|um\s+|uma\s+"
    r"|der\s+|die\s+|das\s+|il\s+|lo\s+)", re.I)


def _strip_leading_article(wanted: str) -> list[str]:
    """`wanted` minus its leading article, once and twice, with the
    apostrophated forms (`l'Ahl`) folded too."""
    out = []
    cur = wanted
    for _ in range(2):
        nxt = _LEADING_ARTICLE.sub("", cur, count=1)
        if nxt == cur:
            break
        out.append(nxt)
        cur = nxt
    # `l'Ahl al-Bayt` -> `Ahl al-Bayt` (apostrophe is stripped by the fold)
    out.append(re.sub(r"^l[’']", "", wanted))
    return [x for x in out if len(x.strip()) >= 4]


def _inflection_match(wanted: str, folded_tgt: str) -> bool:
    """Russian declines nouns, so the glossary's citation (nominative) form
    rarely appears verbatim in the prose: аш-Шариф -> аш-Шарифа,
    повелитель -> повелителя. The lexical item is the same; only the
    grammatical case moved.

    Accept when EVERY word of the rendering occurs in the target IN ORDER,
    allowing the final 1-2 characters of a word to be the inflection.
    In-order is what keeps this from passing on a translation that merely
    scattered the same words elsewhere, and the 4-character floor keeps a
    trimmed stem from degenerating into a trivial match.

    Hindi does the same before a postposition: शपथभंग करने वालों की ख़बर
    (oblique) vs the citation form शपथभंग करने वाले — and forcing the
    citation form there would be ungrammatical.

    Applied to `ru` and `hi`, the two shipped languages whose nouns/adjectives
    inflect. Devanagari matras are separate code points, so the trim
    thresholds are counted loosely and the floor is 3 characters.
    """
    words = _fold_glossary(wanted).split()
    if not words:
        return False
    pos = 0
    for w in words:
        cands = [w]
        if len(w) >= 4:
            cands.append(w[:-1])
        if len(w) >= 5:
            cands.append(w[:-2])
        hit = None
        for c in cands:
            if len(c) < 3:
                continue
            i = folded_tgt.find(c, pos)
            if i >= 0:
                hit = (i, len(c))
                break
        if hit is None:
            return False
        pos = hit[0] + hit[1]
    return True


def _num_sep_class(s: str) -> set[str]:
    """The punctuation joining two numbers in `s`, collapsed to 'dash' or
    'colon'. Hyphen, en dash and em dash are one class: they are the same
    range mark in different fonts."""
    out: set[str] = set()
    # NOTE: the membership test must list the dashes EXPLICITLY. In a plain
    # string "\u2010-\u2015" the hyphen is a literal character, not a
    # range, so the en dash (–) and em dash (—) were not in the set and
    # every legitimate dash range was reported as a colon.
    dashes = frozenset("-\u2010\u2011\u2012\u2013\u2014\u2015\u2212")
    for m in re.finditer(r"\d+\s*([-\u2010-\u2015\u2212:：])\s*\d+",
                         fold_digit_script(s or "")):
        out.add("dash" if m.group(1) in dashes else "colon")
    return out


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def _fold_glossary(s: str) -> str:
    """Lenient comparison key for glossary renderings (script/punctuation
    presentation variants only; lexical content must still be present)."""
    s = strip_tashkeel(s or "").translate(_FOLD_TABLE)
    s = re.sub(r"[\u200c\u200d\u200e\u200f]", "", s)
    s = s.replace("'", "")
    return re.sub(r"\s+", " ", s).strip().casefold()


def qa_segment(src_blk: dict, tgt: dict, lang: str,
               terms: list[dict]) -> list[str]:
    """Return a list of defect descriptions (empty = pass)."""
    problems = []
    src_text = src_blk.get("text", "")
    tgt_text = tgt.get("t", "")

    # 1. footnote count must match exactly
    src_fns = src_blk.get("footnotes") or []
    tgt_fns = tgt.get("f") or []
    if len(src_fns) != len(tgt_fns):
        problems.append(f"footnote count {len(src_fns)}->{len(tgt_fns)}")
    else:
        for a, b in zip(src_fns, tgt_fns):
            if fold_digit_script(str(a.get("ref") or "")).strip() != \
                    fold_digit_script(str(b.get("r") or "")).strip():
                problems.append(f"footnote ref {a.get('ref')}->{b.get('r')}")
            # the note BODY is data too: the source's index numbers must
            # survive verbatim. Models "helpfully" rewrite `Qur'an 935-976`
            # into an invented chapter:verse citation, which fabricates
            # scripture references that are not in the book.
            # source footnotes carry `text`; the TARGET's parsed shape is
            # `{"r": ref, "t": text}` — reading `text` here compared every
            # note against "" and flagged all 202 as digit-corrupt.
            sa, sb = a.get("text") or "", b.get("t") or ""
            # The SEPARATOR between two numbers carries the meaning: `33-53`
            # is a range of index entries, `33:53` reads as chapter 33 verse
            # 53 — a citation the book never made. Digits alone cannot see
            # this, so compare the separator class too. Dashes are compared
            # as one class (hyphen/en/em are typography, not meaning).
            ca, cb = _num_sep_class(sa), _num_sep_class(sb)
            # Only the colon is meaning-changing. A dash range written out
            # in words ("Qur'an 279 to 302") still reads as a range; `33:53`
            # reads as a chapter and verse the book never cited.
            if ("colon" in ca) != ("colon" in cb):
                problems.append(
                    f"footnote {a.get('ref')} range separator "
                    f"{sorted(ca)} -> {sorted(cb)}: {sb[:60]!r}")
            if DIGIT_RE.findall(fold_digit_script(sa)) != \
                    DIGIT_RE.findall(fold_digit_script(sb)):
                problems.append(
                    f"footnote {a.get('ref')} numbers "
                    f"{DIGIT_RE.findall(fold_digit_script(sa))} -> "
                    f"{DIGIT_RE.findall(fold_digit_script(sb))}")
            # a note copied over verbatim in Arabic inside a non-Arabic
            # target was never translated at all
            if lang in NON_LATIN_TARGET:
                allowed = {w.lower() for w in LATIN_WORD_RE.findall(sa)}
                allowed |= LATIN_CODES
                leaks = sorted({w for w in LATIN_WORD_RE.findall(sb)
                                if w.lower() not in allowed})
                if leaks:
                    problems.append(
                        f"footnote {a.get('ref')} Latin words not in source: "
                        f"{leaks[:6]}")
            if lang in NON_ARABIC_SCRIPT and ARABIC_RE.search(sa) and \
                    _norm_ws(sb) == _norm_ws(sa):
                problems.append(
                    f"footnote {a.get('ref')} left untranslated: {sa[:40]!r}")
            elif lang in NON_ARABIC_SCRIPT and len(ARABIC_RE.findall(sb)) >= 4:
                problems.append(
                    f"footnote {a.get('ref')} has {len(ARABIC_RE.findall(sb))} Arabic chars left untranslated")
            if lang == "ar" and re.search(r"[پچژگ]", sb):
                problems.append(
                    f"footnote {a.get('ref')} Persian-only letters leaked into Arabic target")

    # 2. numbers must survive (hadith numbering, inline refs)
    if DIGIT_RE.findall(fold_digit_script(src_text)) != \
            DIGIT_RE.findall(fold_digit_script(tgt_text)):
        problems.append(
            f"numbers {DIGIT_RE.findall(src_text)} -> "
            f"{DIGIT_RE.findall(tgt_text)}")

    # 2b. every parenthesised footnote marker must still be there, in order.
    #     Strictly numeric, so an honorific set in parentheses
    #     "(peace be upon him)" can never satisfy or break this check.
    src_marks = MARKER_RE.findall(fold_digit_script(src_text))
    tgt_marks = MARKER_RE.findall(fold_digit_script(tgt_text))
    if src_marks != tgt_marks:
        # With no note attached, `(021)` is not a footnote marker at all —
        # it is an area code in the publisher's contact block. Calling it a
        # "footnote marker" in the retry hint read as "there is no footnote,
        # so delete it", and the model deleted it four times running.
        label = ("footnote markers" if (src_blk.get("footnotes") or [])
                 else "parenthesised numbers")
        problems.append(f"{label} {src_marks} -> {tgt_marks}")

    # 3. untranslated leftovers in non-Arabic-script targets
    if lang in NON_ARABIC_SCRIPT:
        ar = len(ARABIC_RE.findall(tgt_text))
        if ar >= 4:
            problems.append(f"{ar} Arabic chars left untranslated")
    if lang == "ar" and re.search(r"[پچژگ]", tgt_text):
        problems.append("Persian-only letters leaked into Arabic target")

    # 3b. Latin prose leaking into a script that has no Latin letters.
    #     Words the SOURCE segment already carries (URLs, e-mail addresses,
    #     BP/ISBN/PDF/EPUB codes) are legitimate data and pass through;
    #     anything else is an English word sitting inside Persian, Urdu,
    #     Cyrillic, Chinese, Devanagari or Japanese.
    if lang in NON_LATIN_TARGET:
        allowed = {w.lower() for w in LATIN_WORD_RE.findall(src_text)}
        allowed |= LATIN_CODES
        leaks = sorted({w for w in LATIN_WORD_RE.findall(tgt_text)
                        if w.lower() not in allowed})
        if leaks:
            problems.append(f"Latin words not in source: {leaks[:6]}")

    # 4. glossary compliance (lenient only on script/punctuation variants)
    folded_tgt = _fold_glossary(tgt_text)
    for h in entries_for_text(terms, src_text, langs=[lang]):
        wanted = h.get("render")
        if not wanted:
            continue
        if _fold_glossary(wanted) in folded_tgt:
            continue
        # Russian/Hindi: same word, different grammatical case
        # (see _inflection_match)
        if lang in ("ru", "hi") and _inflection_match(wanted, folded_tgt):
            continue
        # accept a glossary form that differs only in a leading article:
        # "the Messenger of God" is legitimately "O Messenger of God" in a
        # vocative, and "al-" drops the same way.
        if any(_fold_glossary(a) in folded_tgt
               for a in _strip_leading_article(wanted) if a):
            continue
        problems.append(f"glossary miss: {h['source']} -> {wanted!r}")

    # 5. catastrophic failure signals
    # Short is not the same as lost. A hikma heading is literally `1-`, and
    # a single Arabic word becomes TWO characters in Chinese (أهل البیت ->
    # 圣裔, الموت -> 死亡) — a faithful translation, not a truncation. Flag
    # only an actually empty target, or a 1-2 character target standing for
    # a source five times its length, which is what a dropped translation
    # looks like.
    _t, _s = len(tgt_text.strip()), len(src_text.strip())
    if not tgt_text.strip() or (_t < 3 and _s > _t * 5):
        problems.append("empty/near-empty translation")
    if re.match(r'^(?:```|\{\s*"|\[\s*\{)', tgt_text.strip()):
        problems.append("looks like raw JSON leaked into text")

    return problems


# ------------------------------------------------------------- assemble

def _target_direction(lang: str | None) -> str:
    return "rtl" if lang in ("ar", "fa", "ur") else "ltr"


def assemble(src_book: dict, segs: dict[int, dict],
             lang: str | None = None) -> dict:
    """Build the target book.json mirroring the source structure exactly.

    When a chapter's first heading block duplicates the chapter title (the
    common case for surah/heading structure), the translated heading becomes
    the translated chapter title too. The output book metadata carries the
    TARGET language/direction while source_language/translated_from keep the
    master language for provenance.
    """
    target_lang = lang or src_book.get("language")
    out_chapters = []
    for ci, ch in enumerate(src_book["chapters"]):
        blocks = []
        for bi, blk in enumerate(ch["blocks"]):
            gi = gi_of(src_book, ci, bi)
            new = dict(blk)
            if is_translatable(blk):
                tr = segs.get(gi)
                if tr is None:
                    new["text"] = ""          # flagged by --status
                    new["_untranslated"] = True
                else:
                    new["text"] = tr["t"]
                    if blk.get("footnotes"):
                        new["footnotes"] = [
                            {"ref": (tr["f"][k].get("r")
                                     if k < len(tr["f"]) else f.get("ref")),
                             "text": (tr["f"][k].get("t")
                                      if k < len(tr["f"]) else "")}
                            for k, f in enumerate(blk["footnotes"])]
            elif blk.get("type") in TRANSLATABLE:
                new["text"] = ""
            blocks.append(new)
        title = ch.get("title", "")
        # The chapter title is whatever HEADING duplicates it — usually block
        # 0, but a chapter that opens with a frontispiece image (Nahj's title
        # page does) put the heading at index 1, and the old block-0-only
        # test left that title untranslated: the PDF title page then set the
        # Arabic title in a Latin-only font and printed nothing.
        src_blocks = ch.get("blocks") or []
        matched_h = False
        for bi, sb in enumerate(src_blocks):
            if (sb.get("type") == "h" and sb.get("text") == title):
                tr = segs.get(gi_of(src_book, ci, bi))
                if tr and str(tr.get("t", "")).strip():
                    title = str(tr["t"]).strip()
                    matched_h = True
                break
        if not matched_h and title:
            tr_t = segs.get(TITLE_CH_BASE + ci)
            if tr_t and str(tr_t.get("t", "")).strip():
                title = str(tr_t["t"]).strip()
        out_chapters.append({**ch, "title": title, "blocks": blocks})

    out_doc = {
        "schema": src_book["schema"],
        "slug": src_book["slug"],
        "language": target_lang,
        "direction": _target_direction(target_lang),
        "source_language": src_book.get("language"),
        "translated_from": src_book.get("language"),
        "source_files": src_book.get("source_files"),
        "stats": src_book.get("stats"),
        "chapters": out_chapters,
    }
    if (src_book.get("title") or "").strip():
        tr_bt = segs.get(TITLE_BOOK_GI)
        out_doc["title"] = (
            str(tr_bt["t"]).strip()
            if tr_bt and str(tr_bt.get("t", "")).strip()
            else str(src_book["title"]).strip()
        )
    return out_doc


_GI_CACHE: dict[str, dict] = {}


def verify_alignment(src_book: dict, tgt_book: dict) -> list[str]:
    """Dual-layer alignment: every English block must sit on the exact
    (chapter, block) slot of the Arabic master it came from.

    This is what makes a bilingual build possible: pairing is structural, not
    textual, so the diacritised Arabic and its translation always meet at the
    same index. Any drift means the wrong translation would be printed beside
    the wrong paragraph, so the caller refuses to write the output.
    """
    problems: list[str] = []
    sc, tc = src_book["chapters"], tgt_book["chapters"]
    if len(sc) != len(tc):
        return [f"chapter count {len(sc)} != {len(tc)}"]

    for ci, (s, t) in enumerate(zip(sc, tc)):
        tag = f"ch{ci} ({s.get('id')})"
        for key in ("id", "depth", "volume", "source_ref"):
            if s.get(key) != t.get(key):
                problems.append(f"{tag}: {key} {s.get(key)!r} != {t.get(key)!r}")
        # Chapter titles are translated: alignment requires the slot to be
        # populated, not literally equal to the source title.
        if s.get("title"):
            if not isinstance(t.get("title"), str) or not t["title"].strip():
                problems.append(f"{tag}: translated title missing")
        if len(s["blocks"]) != len(t["blocks"]):
            problems.append(f"{tag}: block count {len(s['blocks'])} != "
                            f"{len(t['blocks'])}")
            continue
        for bi, (sb, tb) in enumerate(zip(s["blocks"], t["blocks"])):
            if sb.get("type") != tb.get("type"):
                problems.append(f"{tag} blk{bi}: type {sb.get('type')!r} != "
                                f"{tb.get('type')!r}")
                continue
            if sb.get("type") not in TRANSLATABLE:
                # blocks we never translate must pass through byte-identical
                # (page/hr/image carry no `text` key at all — that is normal)
                a = json.dumps(sb, ensure_ascii=False, sort_keys=True)
                b = json.dumps(tb, ensure_ascii=False, sort_keys=True)
                if a != b:
                    problems.append(f"{tag} blk{bi}: non-translatable block "
                                    f"({sb.get('type')}) was altered")
                continue
            # translatable block: the master must still carry its own text,
            # and the slot it will be paired with must exist
            if not (sb.get("text") or "").strip():
                problems.append(f"{tag} blk{bi}: source text is empty — "
                                "the Arabic master was damaged")
            if tb.get("text") is None:
                problems.append(f"{tag} blk{bi}: target has no text slot")
            elif is_translatable(sb) and not (tb.get("text") or "").strip() and not tb.get("_untranslated"):
                # assemble() only blanks a slot when it flags it; an empty
                # translation with no flag means the text vanished silently
                problems.append(f"{tag} blk{bi}: empty translation without "
                                "_untranslated flag — text lost")
    return problems


def gi_of(book: dict, ci: int, bi: int) -> int:
    """Global block index (reading order). Cached per book object."""
    key = id(book)
    cache = _GI_CACHE.get(key)
    if cache is None:
        cache = {}
        gi = 0
        for ci_, c in enumerate(book["chapters"]):
            for bi_, _ in enumerate(c["blocks"]):
                cache[(ci_, bi_)] = gi
                gi += 1
        _GI_CACHE[key] = cache
    return cache[(ci, bi)]


def render_markdown(book: dict) -> str:
    lines = [f"<!-- slug: {book['slug']}  lang: {book['language']} -->",
             f"<!-- translated from: {book.get('source_language')} -->", ""]
    for ch in book["chapters"]:
        if ch.get("title"):
            level = min(2 + ch.get("depth", 0), 6)
            lines += [f"{'#' * level} {ch['title']}", ""]
        for blk in ch["blocks"]:
            t = blk.get("type")
            if t == "page":
                lines += [f"<!-- page:{blk['n']} -->"]
            elif t == "h" and blk.get("text"):
                lines += ["", f"### {blk['text']}", ""]
            elif t == "hr":
                lines += ["", "---", ""]
            elif t == "image":
                lines += [f"![{blk.get('alt','')}]({blk.get('src') or ''})", ""]
            elif t == "p" and blk.get("text"):
                lines += [blk["text"], ""]
                for fn in blk.get("footnotes") or []:
                    lines += [f"> [^{fn.get('ref')}] {fn.get('text','')}", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- chunks

def split_text_chunks(text: str, limit: int = 1800) -> list[str]:
    """Split an oversized paragraph into translation-sized pieces.

    Cuts at verse/footnote marker boundaries or sentence punctuation near
    `limit`, falling back to a whitespace boundary. The exact text is never
    edited: the source slices only lose the whitespace between pieces, and
    translated pieces are joined with a single space. Used for huge Qur'an
    paragraphs that would otherwise exceed a model's output budget.
    """
    if len(text) <= limit:
        return [text]
    cuts = set()
    for m in re.finditer(r"\([0-9\u0660-\u0669\u06F0-\u06F9]{1,3}\)", text):
        cuts.add(m.end())
    for m in re.finditer(r"[.!?\u061f\u061b\u06d4\u06d5:]\s+", text):
        cuts.add(m.end())
    cuts = sorted(c for c in cuts if 0 < c < len(text))
    pieces: list[str] = []
    start = 0
    while len(text) - start > limit:
        cands = [c for c in cuts if start < c <= start + limit]
        if cands:
            cut = max(cands)
        else:
            sp = text.rfind(" ", start + 1, start + limit)
            cut = sp + 1 if sp > start else start + limit
        piece = text[start:cut].strip()
        if piece:
            pieces.append(piece)
        start = cut
        while start < len(text) and text[start].isspace():
            start += 1
    tail = text[start:].strip()
    if tail:
        pieces.append(tail)
    return pieces or [text]


# ---------------------------------------------------------------- run

def load_source(repo: Path) -> tuple[dict, str]:
    bookyml = (repo / "book.yml").read_text(encoding="utf-8")
    m = re.search(r'^language:\s*"?([a-zA-Z-]+)"?\s*$', bookyml, re.M)
    src_lang = (m.group(1) if m else "ar").lower()
    try:
        return bookio.load_book(repo, src_lang), src_lang
    except bookio.BookError as exc:
        raise SystemExit(f"{exc}; run extract_epub.py first")


def translate(repo: Path, lang: str, *, model=None, batch_chars: int = 4000,
              workers: int = 8, limit: int | None = None,
              max_retries: int = 2, verbose: bool = True,
              force: bool = False, redo_flags: bool = False,
              chunk_chars: int = 1800) -> int:
    if lang not in LANGS:
        raise SystemExit(f"language {lang} not in glossary LANGS {LANGS}")

    # ---- STAGE GATE (checked first: cheap, and it is the whole point) ---
    # Translation is the LAST stage. It reads block indices out of
    # book.json, so any structural fix made afterwards invalidates it.
    # See tools/pipeline.py and skills/book-structuring/SKILL.md.
    _status, _src_lang = "raw-source", "ar"
    try:
        _yml = (repo / "book.yml").read_text(encoding="utf-8")
        m = re.search(r"^status:\s*(\S+)", _yml, re.M)
        if m:
            _status = m.group(1).strip("\"'")
        m = re.search(r'^language:\s*"?([a-zA-Z-]+)"?\s*$', _yml, re.M)
        if m:
            _src_lang = m.group(1).lower()
    except OSError:
        pass
    if _status != "published" and not force:
        report = repo / "content" / _src_lang / "qa-report.md"
        raise SystemExit(
            f"[translate] REFUSED: source for {repo.name} is "
            f"'{_status}', not 'published'.\n"
            f"  Translation must run only against a stable source, "
            f"otherwise later\n"
            f"  structural fixes invalidate it and the tokens are wasted.\n"
            f"  Fix the source first:\n"
            f"    python3 tools/preprocess.py --repo {repo}\n"
            f"    python3 tools/qa_source.py   --repo {repo}\n"
            f"    python3 tools/pipeline.py publish --repo {repo}\n"
            + (f"  (QA report: {report})\n" if report.exists() else "")
            + "  Use --force only to demonstrate the gate.")
    # --------------------------------------------------------------------

    src_book, src_lang = load_source(repo)
    if lang == src_lang:
        raise SystemExit(f"{lang} is the source language; nothing to do")

    # DUAL-LAYER RULE: the master file is read-only for this tool. Fingerprints
    # it now so the end of the run can prove no tashkeel (or any text) moved.
    # covers manifest + every shard, so an edited part is caught too
    master_digest = bookio.fingerprint(repo, src_lang)

    # --------------------------------------------------------------------

    terms, policy, _ = load_merged(repo)
    out_dir = repo / "content" / lang
    out_dir.mkdir(parents=True, exist_ok=True)
    seg_path = out_dir / "segments.json"
    segs: dict[int, dict] = {}
    if seg_path.exists():
        raw = json.loads(seg_path.read_text(encoding="utf-8"))
        segs = {int(k): v for k, v in raw.items()}

    # Work out which global indices are translatable in the CURRENT book, and
    # drop any stored segment that no longer lines up. A structural change to
    # the source shifts indices; silently keeping them would attach the wrong
    # translation to the wrong paragraph.
    valid_idx = set()
    blocks_by_gi: dict[int, dict] = {}
    title_entries: list[tuple[int, dict]] = []
    if (src_book.get("title") or "").strip():
        bt_blk = {"type": "h", "level": 1, "text": str(src_book["title"]).strip()}
        valid_idx.add(TITLE_BOOK_GI)
        blocks_by_gi[TITLE_BOOK_GI] = bt_blk
        title_entries.append((TITLE_BOOK_GI, bt_blk))
    for ci, ch in enumerate(src_book["chapters"]):
        ch_title = (ch.get("title") or "").strip()
        has_matching_h = False
        for bi, blk in enumerate(ch["blocks"]):
            blocks_by_gi[gi_of(src_book, ci, bi)] = blk
            if is_translatable(blk):
                valid_idx.add(gi_of(src_book, ci, bi))
            if blk.get("type") == "h" and (blk.get("text") or "").strip() == ch_title:
                has_matching_h = True
        if ch_title and not has_matching_h:
            tk = TITLE_CH_BASE + ci
            t_blk = {"type": "h", "level": 1, "text": ch_title}
            valid_idx.add(tk)
            blocks_by_gi[tk] = t_blk
            title_entries.append((tk, t_blk))
    orphans = sorted(set(segs) - valid_idx)
    if orphans:
        print(f"[translate] dropping {len(orphans)} segment(s) that no longer "
              f"align with the source (structure changed)")
        for i in orphans:
            segs.pop(i, None)
        # persist immediately so the stale entries cannot resurface
        seg_path.parent.mkdir(parents=True, exist_ok=True)
        seg_path.write_text(
            json.dumps({str(k): v for k, v in segs.items()},
                       ensure_ascii=False), encoding="utf-8")

    # REGENERATE THE SEGMENTS THAT FAIL QA. A stored segment is never re-sent
    # on an ordinary re-run, so a defect that survived max_retries would stay
    # for good. This re-queues exactly those, and nothing else.
    if redo_flags and segs:
        bad = [gi for gi, seg in sorted(segs.items())
               if gi in blocks_by_gi
               and qa_segment(blocks_by_gi[gi], seg, lang, terms)]
        if bad:
            print(f"[translate] re-queueing {len(bad)} segment(s) that fail QA")
            for gi in bad:
                segs.pop(gi, None)
            seg_path.write_text(
                json.dumps({str(k): v for k, v in segs.items()},
                           ensure_ascii=False), encoding="utf-8")
        else:
            print("[translate] every stored segment passes QA")

    # Partial translations of oversized blocks are kept separately so an
    # interrupted run can resume inside one huge surah paragraph without
    # re-translating completed chunks.
    chunks_path = out_dir / "chunks.json"
    chunks: dict[str, dict] = {}
    if chunks_path.exists():
        try:
            chunks = json.loads(chunks_path.read_text(encoding="utf-8"))
        except Exception:                                 # noqa: BLE001
            chunks = {}
    chunk_counts: dict[int, int] = {}

    # Build work units: normal translatable blocks keep their real global
    # index; an oversized no-footnote paragraph is split at verse/sentence
    # boundaries into synthetic indexed chunks.
    work: list[dict] = []
    for tkey, tblk in title_entries:
        if tkey not in segs:
            work.append({"key": tkey, "real": tkey, "chunk": None, "blk": tblk, "ch_title": ""})
    next_vkey = 100_000_000
    for ci, ch in enumerate(src_book["chapters"]):
        for bi, blk in enumerate(ch["blocks"]):
            gi = gi_of(src_book, ci, bi)
            if not is_translatable(blk) or gi in segs:
                continue
            text = blk["text"]
            if chunk_chars and len(text) > chunk_chars:
                pieces = split_text_chunks(text, chunk_chars)
                if len(pieces) > 1:
                    chunk_counts[gi] = len(pieces)
                    # Attach each source footnote to the chunk that carries
                    # its inline (ref) marker (or the last chunk if the note
                    # has no marker at all).
                    gfns = list(blk.get("footnotes") or [])
                    pfns: list[list[dict]] = [[] for _ in pieces]
                    unmatched = []
                    for f in gfns:
                        ref = str(f.get("ref", "")).strip()
                        try:
                            ref = str(int(ref))
                        except ValueError:
                            pass
                        target = None
                        for k, piece in enumerate(pieces):
                            marks = {str(int(m.group(1)))
                                     for m in re.finditer(
                                         r"[(（]\s*([0-9\u0660-\u0669\u06F0-\u06F9]{1,3})\s*[)）]",
                                         piece)}
                            if any(str(int(m.group(1))) == ref
                                   for m in re.finditer(
                                       r"[(（]\s*([0-9\u0660-\u0669\u06F0-\u06F9]{1,3})\s*[)）]",
                                       piece)):
                                target = k
                                break
                        if target is None:
                            unmatched.append(f)
                        else:
                            pfns[target].append(f)
                    if unmatched and pfns:
                        pfns[-1].extend(unmatched)

                    def combined(idx_pieces):
                        t = " ".join(
                            str(chunks[f"{gi}:{k}"]["t"]).strip()
                            for k in range(len(idx_pieces)))
                        fns = []
                        for k in range(len(idx_pieces)):
                            fns.extend(chunks[f"{gi}:{k}"].get("f") or [])
                        return {"t": t, "f": fns}

                    missing = [k for k in range(len(pieces))
                               if f"{gi}:{k}" not in chunks]
                    if not missing:
                        segs[gi] = combined(pieces)
                        for k in range(len(pieces)):
                            chunks.pop(f"{gi}:{k}", None)
                    else:
                        for k in missing:
                            key = next_vkey
                            next_vkey += 1
                            work.append({
                                "key": key,
                                "real": gi,
                                "chunk": k,
                                "ch_title": ch.get("title", ""),
                                "blk": {"type": "p", "text": pieces[k],
                                        "footnotes": pfns[k]},
                            })
                    continue
            work.append({"key": gi, "real": gi, "chunk": None, "blk": blk,
                         "ch_title": ch.get("title", "")})

    total_todo = len(work)
    if limit is not None:
        work = work[:limit]
    if verbose:
        n_split = sum(1 for gi in chunk_counts if gi not in segs)
        print(f"[translate] {src_book['slug']}: {src_lang} -> {lang} | "
              f"{len(segs)} done, {total_todo} remaining"
              + (f" ({n_split} oversized blocks chunked)" if n_split else "")
              + (f" (limit {len(work)})" if limit else ""))

    if not work:
        # Nothing to send — but still fall through to assemble(). Segments on
        # disk are the source of book.json, so a run after normalising them
        # (or after a glossary edit) must be able to rebuild the output
        # without re-translating anything. Returning early left book.json
        # stale and silent about it.
        print("[translate] nothing to translate; re-assembling from "
              f"{len(segs)} stored segment(s)")
        if chunks:
            chunks_path.write_text(json.dumps(chunks, ensure_ascii=False),
                                   encoding="utf-8")

    # batch by accumulated source length
    batches: list[list[dict]] = []
    cur: list[dict] = []
    size = 0
    for unit in work:
        blk = unit["blk"]
        n = len(blk["text"]) + sum(len(f.get("text", ""))
                                   for f in blk.get("footnotes") or [])
        if cur and size + n > batch_chars:
            batches.append(cur)
            cur, size = [], 0
        cur.append(unit)
        size += n
    if cur:
        batches.append(cur)

    if verbose:
        print(f"[translate] {len(batches)} batches, "
              f"~{batch_chars} source chars each, {workers} workers")

    lock = threading.Lock()
    stats = {"ok": 0, "retried": 0, "failed": 0, "qa_flags": 0}
    failures: list[str] = []

    def run_batch(batch):
        expected = {u["key"] for u in batch}
        texts = [u["blk"]["text"] for u in batch]
        gblock = glossary_block_for(terms, texts, lang)
        ch_titles = ", ".join(dict.fromkeys(
            u.get("ch_title", "") for u in batch if u.get("ch_title")))[:220]
        ctx_line = (
            f"\nCONTEXT\nBook: {src_book.get('title', src_book['slug'])}"
            + (f" | Chapters: {ch_titles}" if ch_titles else "")
            + "\n"
        )
        prompt = (SYSTEM_TEMPLATE
                  .format(src=src_lang, target=lang, glossary=gblock,
                          fixed=fixed_block(terms, lang),
                          style=style_block(policy))
                  + ctx_line
                  + "\n"
                  + TASK_TEMPLATE.format(
                      payload=payload_for([(u["key"], u["blk"])
                                           for u in batch])))

        last_err = None
        for attempt in range(1, max_retries + 1):
            try:
                res = generate(prompt, model=model or DEFAULT_MODEL,
                               verbose=False,
                               # an explicitly chosen model is a measured
                               # choice: retry it, never substitute another
                               strict=model is not None)
                parsed = parse_response(res.text, expected)
                if lang in ("ja", "zh", "id"):
                    for val in parsed.values():
                        if isinstance(val.get("t"), str):
                            val["t"] = normalize_fullwidth_markers(val["t"])
                        for fn in val.get("f") or []:
                            if isinstance(fn, dict) and isinstance(fn.get("t"), str):
                                fn["t"] = normalize_fullwidth_markers(fn["t"])
                # never let the target carry a marker the master lacks
                for u in batch:
                    val = parsed.get(u["key"])
                    if not isinstance(val, dict) or not isinstance(val.get("t"), str):
                        continue
                    refs = [f.get("ref") for f in (u["blk"].get("footnotes") or [])]
                    val["t"] = strip_invented_markers(u["blk"].get("text", ""),
                                                      val["t"], refs)
                    val["t"] = normalize_number_separator(val["t"])
                    val["t"] = normalize_digit_script(val["t"], lang)
                    if lang == "ar":
                        val["t"] = val["t"].replace("\u06cc", "\u064a").replace("\u06a9", "\u0643")
                    for fn in val.get("f") or []:
                        if isinstance(fn, dict) and isinstance(fn.get("t"), str):
                            fn["t"] = normalize_digit_script(fn["t"], lang)
                            if lang == "ar":
                                fn["t"] = fn["t"].replace("\u06cc", "\u064a").replace("\u06a9", "\u0643")
                missing = expected - set(parsed)
                if missing:
                    raise ValueError(f"missing indices {sorted(missing)[:5]}")
                # QA
                batch_problems = []
                for u in batch:
                    probs = qa_segment(u["blk"], parsed[u["key"]], lang, terms)
                    if probs:
                        batch_problems.append((u["key"], probs))
                if verbose and batch_problems:
                    for key, probs in batch_problems[:3]:
                        print(f"  [qa] #{key}: {'; '.join(probs)[:200]}")
                if batch_problems and attempt < max_retries:
                    # ask again with the defects spelled out
                    detail = "; ".join(
                        f"#{key}: " + ", ".join(p[:80])
                        for key, p in batch_problems[:4])
                    prompt = (prompt +
                              f"\n\nYOUR PREVIOUS ATTEMPT HAD DEFECTS: {detail}"
                              "\nFix them and return the corrected JSON array.")
                    last_err = ValueError(detail)
                    continue
                # on the last attempt we keep the result anyway: a flagged
                # segment is reported, never silently dropped
                return parsed, batch_problems, attempt
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                continue
        raise RuntimeError(f"batch failed after {max_retries}: {last_err}")

    def save_chunks() -> None:
        if chunks:
            chunks_path.write_text(json.dumps(chunks, ensure_ascii=False),
                                   encoding="utf-8")
        elif chunks_path.exists():
            chunks_path.unlink()

    done_any = False
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(run_batch, b): b for b in batches}
        for fut in as_completed(futs):
            batch = futs[fut]
            try:
                parsed, batch_problems, attempt = fut.result()
            except Exception as exc:  # noqa: BLE001
                with lock:
                    stats["failed"] += len(batch)
                    failures.append(f"batch@{batch[0]['key']}: {exc}")
                continue
            with lock:
                touched: set[int] = set()
                for u in batch:
                    val = parsed[u["key"]]
                    if u["chunk"] is None:
                        segs[u["real"]] = val
                    else:
                        chunks[f"{u['real']}:{u['chunk']}"] = {
                            "t": val["t"], "f": val.get("f", [])}
                        touched.add(u["real"])
                for gi in touched:
                    cnt = chunk_counts.get(gi)
                    if cnt and all(f"{gi}:{k}" in chunks for k in range(cnt)):
                        fns = []
                        for k in range(cnt):
                            fns.extend(chunks[f"{gi}:{k}"].get("f") or [])
                        segs[gi] = {
                            "t": " ".join(
                                str(chunks[f"{gi}:{k}"]["t"]).strip()
                                for k in range(cnt)),
                            "f": fns}
                        for k in range(cnt):
                            chunks.pop(f"{gi}:{k}", None)
                stats["ok"] += len(parsed)
                stats["retried"] += max(0, attempt - 1)
                stats["qa_flags"] += len(batch_problems)
                done_any = True
                if verbose and stats["ok"] % 200 < len(parsed):
                    print(f"  [translate] {stats['ok']} units done, "
                          f"{stats['failed']} failed, "
                          f"{stats['qa_flags']} QA flags")
            # persist after every batch so a crash/restart keeps progress
            seg_path.write_text(
                json.dumps({str(k): v for k, v in segs.items()},
                           ensure_ascii=False), encoding="utf-8")
            save_chunks()

    seg_path.write_text(
        json.dumps({str(k): v for k, v in segs.items()}, ensure_ascii=False),
        encoding="utf-8")
    save_chunks()

    # assemble output
    if bookio.fingerprint(repo, src_lang) != master_digest:
        raise SystemExit(
            "[translate] REFUSED: the Arabic master (content/"
            f"{src_lang}/) changed during the run — dual-layer rule "
            "violated, refusing to publish a translation built on it")
    out = assemble(src_book, segs, lang)
    problems = verify_alignment(src_book, out)
    if problems:
        # Never write a misaligned translation: the bilingual pairing would
        # print English beside the wrong Arabic paragraph.
        print(f"[translate] ALIGNMENT FAILED ({len(problems)}); "
              "output NOT written:")
        for p in problems[:20]:
            print(f"  - {p}")
        return 1
    bookio.save_book(repo, lang, out)
    (out_dir / "book.md").write_text(render_markdown(out), encoding="utf-8")

    untranslated = sum(
        1 for ch in out["chapters"] for b in ch["blocks"]
        if b.get("_untranslated"))
    print(f"[translate] done: {stats['ok']} segments, "
          f"{stats['retried']} retries, {stats['qa_flags']} QA flags, "
          f"{stats['failed']} failed, {untranslated} untranslated")
    if failures:
        print(f"[translate] FAILURES ({len(failures)}):")
        for f in failures[:10]:
            print(f"  - {f}")
        return 1
    if untranslated:
        print("[translate] re-run to fill remaining segments")
        return 2
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--lang", required=True, help="target language code")
    ap.add_argument("--model", default=None,
                    help="provider/model id (default: fast default model)")
    ap.add_argument("--batch-chars", type=int, default=4000)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=None,
                    help="translate at most N segments (for testing)")
    ap.add_argument("--retries", type=int, default=2)
    ap.add_argument("--status", action="store_true",
                    help="print coverage and exit")
    ap.add_argument("--force", action="store_true",
                    help="bypass the published-source gate (demonstration only)")
    ap.add_argument("--chunk-chars", type=int, default=1800,
                    help="split oversized paragraphs at about this many chars")
    ap.add_argument("--redo-flags", action="store_true",
                    help="re-queue stored segments that fail QA and regenerate "
                         "exactly those (an ordinary re-run skips them)")
    a = ap.parse_args()
    repo = Path(a.repo)

    if a.status:
        src_book, src_lang = load_source(repo)
        for l in LANGS:
            if l == src_lang:
                continue
            p = repo / "content" / l / "segments.json"
            n = len(json.loads(p.read_text())) if p.exists() else 0
            print(f"  {l}: {n} segments")
        return

    model = None
    if a.model:
        if "/" in a.model:
            model = tuple(a.model.split("/", 1))
        else:
            model = (DEFAULT_MODEL[0], a.model)
    if a.model == "strong":
        model = STRONG_MODEL

    sys.exit(translate(repo, a.lang, model=model,
                       batch_chars=a.batch_chars, workers=a.workers,
                       limit=a.limit, max_retries=a.retries,
                       force=a.force, redo_flags=a.redo_flags))


if __name__ == "__main__":
    main()
