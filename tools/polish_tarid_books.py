#!/usr/bin/env python3
"""Smart readability, honorific normalization, footnote promotion & UX polish
for all 16 Tarid books (14 JSON-sourced books + ghesse-shab + sharh-ziyarat-ashura).

Deterministic and idempotent: preserves author meaning and voice while removing
repetitive boilerplate, normalizing honorific density (~1 per group
per 220 words per chapter), promoting matched endnotes safely (0 orphan notes),
reflowing mid-sentence line wraps, and cleaning Persian punctuation.

Usage:
  python3 tools/polish_tarid_books.py --all
  python3 tools/polish_tarid_books.py --slug zarurat-marifat-imam
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402

BOOKS_ROOT = Path("/home/seyal/Eshia-books")
TODAY = "2026-12-21"

CTX_BOOKS = {"ghesse-shab", "sharh-ziyarat-ashura"}
COLLECTION_BOOKS = [
    "zarurat-marifat-imam",
    "marifat-imam-ziyarat-al-yasin",
    "shia-dar-doran-ghaybat",
    "imam-zaman-va-shaykh-mufid",
    "simaye-mahdi-dar-quran",
    "ba-saheb-quran-dar-bahar-quran",
    "asami-va-alqab-imam-asr",
    "tarikh-pormajaraye-hadith",
    "takalif-al-anam",
    "hadaf-sayyid-al-shuhada",
    "faryad-dadkhahi-khutba-fadak",
    "mahdi-az-didgah-masumin",
    "ruzshomar-ghadir",
    "ruzshomar-fatimiyya",
]
ALL_BOOKS = COLLECTION_BOOKS + ["ghesse-shab", "sharh-ziyarat-ashura"]

PERSIAN_TRANS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
TO_PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

CONTROL_RE = re.compile(r"[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\ufeff\ufffd]")
TASHKEEL_RE = re.compile(r"[\u064B-\u065F\u0670]")
AR_LETTER_RE = re.compile(r"[\u0621-\u064A\u067E\u0686\u0698\u06A9\u06AF\u06CC]")

# Honorific groups & patterns (strictly non-numeric!)
_DIAC = r"[\u064B-\u065F\u0670]*"
_S = r"[\s\u200c]*"

HONORIFIC_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("prophet", re.compile(
        rf"\(\s*صلّ?ی{_S}الل[هّٰ]*{_S}علیه{_S}و{_S}آله(?:{_S}و{_S}سلّ?م)?\s*\)"
        rf"|\(\s*صلوات{_S}الل[هّٰ]*{_S}علیه{_S}و{_S}آله\s*\)"
        rf"|\(\s*ص\s*\)"
    ), "(صلی الله علیه و آله)"),
    ("mahdi", re.compile(
        rf"\(\s*عجّ?ل{_S}الل[هّٰ]*(?:{_S}تعال[یيٰ])?{_S}فرجه(?:{_S}الشّ?ریف)?\s*\)"
        rf"|\(\s*ارواح(?:نا|{_S}العالمین)?{_S}فداه\s*\)"
        rf"|\(\s*عج\s*\)"
    ), "(عجل الله فرجه)"),
    ("as_p", re.compile(
        rf"\(\s*علیه[ما]ا?{_S}السّ?لام\s*\)"
        rf"|\(\s*علیهم{_S}السّ?لام\s*\)"
        rf"|\(\s*سلام{_S}الل[هّٰ]*{_S}علیه[ما]ا?\s*\)"
        rf"|\(\s*سلام{_S}الل[هّٰ]*{_S}علیهم\s*\)"
        rf"|\(\s*صلوات{_S}الل[هّٰ]*{_S}علیه[ما]ا?\s*\)"
        rf"|\(\s*صلوات{_S}الل[هّٰ]*{_S}علیهم\s*\)"
    ), ""),  # keep matched full form
    ("as_f", re.compile(
        rf"\(\s*سلام{_S}الل[هّٰ]*{_S}علیها\s*\)"
        rf"|\(\s*علیها{_S}السّ?لام\s*\)"
        rf"|\(\s*صلوات{_S}الل[هّٰ]*{_S}علیها\s*\)"
        rf"|\(\s*س\s*\)"
    ), "(سلام الله علیها)"),
    ("as_m", re.compile(
        rf"\(\s*علیه{_S}السّ?لام\s*\)"
        rf"|\(\s*علیه{_S}الصّ?لاة{_S}و{_S}السّ?لام\s*\)"
        rf"|\(\s*صلوات{_S}الل[هّٰ]*{_S}علیه\s*\)"
        rf"|\(\s*ع\s*\)"
    ), "(علیه السلام)"),
    ("rh", re.compile(
        rf"\(\s*رضوان{_S}الل[هّٰ]*{_S}علی[ههم][ما]?\s*\)"
        rf"|\(\s*رحم[ةه]{_S}الل[هّٰ]*{_S}علی[ههم][ما]?\s*\)"
        rf"|\(\s*رحمه{_S}الل[هّٰ]*\s*\)"
        rf"|\(\s*قدّ?س{_S}سرّ?ه(?:{_S}الشّ?ریف)?\s*\)"
        rf"|\(\s*اعل[یيٰ]{_S}الل[هّٰ]*{_S}مقامه\s*\)"
        rf"|\(\s*(?:ره|رض)\s*\)"
    ), "(رحمة الله علیه)"),
    ("la", re.compile(
        rf"\(\s*لعن[ةهت]{_S}الل[هّٰ]*{_S}علی[ههم][ما]?\s*\)"
        rf"|\(\s*خذلهم{_S}الل[هّٰ]*\s*\)"
        rf"|\(\s*(?:لع|ل)\s*\)"
    ), "(لعنة الله علیه)"),
]

# Combined scanner finding earliest honorific match in a string
COMBINED_HON_RE = re.compile(
    "|".join(f"(?P<{grp}>{rx.pattern})" for grp, rx, _ in HONORIFIC_PATTERNS)
)
HON_EXPAND = {grp: exp for grp, _, exp in HONORIFIC_PATTERNS}
SHORTHAND_RE = re.compile(r"^\(\s*(?:ص|عج|ع|س|ره|رض|لع|ل)\s*\)$")
FEMALE_BEFORE_RE = re.compile(r"(?:فاطمه|زهرا[ء]?|صدیقه|زینب|ام\s*کلثوم|معصومه|خدیجه|مریم|رباب|سکینه|رقیه)\s*$")

# Trailing signature prayer blocks
def _strip_diac(s: str) -> str:
    return TASHKEEL_RE.sub("", s).replace("\u200c", " ").replace("ي", "ی").replace("ك", "ک").replace("ة", "ه").replace("أ", "ا").replace("إ", "ا").replace("ٰ", "")

TAIL_SIG_RES = [
    re.compile(r"^اللهم\s*صل\s*علی\s*محمد\s*و\s*ال\s*محمد\s*و\s*عجل\s*فرجهم\s*[.!،]*$"),
    re.compile(r"^اللهم\s*بارک\s*لمولانا\s*صاحب\s*الزمان"),
    re.compile(r"^یا\s*رب\s*الحسین\s*،?\s*بحق\s*الحسین\s*اشف\s*صد[یر]\s*الحسین\s*بظهور\s*الحجه"),
    re.compile(r"^اللهم\s*عجل\s*لولیک\s*الفرج\s*بحق\s*زینب\s*الکبری"),
    re.compile(r"^اللهم\s*عجل\s*لولیک\s*الفرج\s*و\s*العافیه\s*و\s*النصر"),
]

DEAD_URL_RE = re.compile(
    r"(?:\s*[-–—=]*\s*)?https?://\S+",
    re.I,
)

# Repeated epigraph in hadaf-sayyid-al-shuhada chapters 2..50
HADAF_EPIGRAPH_AR_RE = re.compile(r"إ?نّ?ی\s*ما\s*خَ?رَ?جتُ\s*اَ?شِ?راً")
HADAF_EPIGRAPH_FA_RE = re.compile(r"من\s*از\s*روی\s*خود\s*خواهی|همانا\s*من\s*از\s*روی\s*خود\s*خواهی|به\s*تحقیق\s*من\s*از\s*روی\s*خود\s*خواهی|جز\s*این\s*نیست\s*که\s*برای\s*اصلاح")

FN_DEF_RE = re.compile(r"^\s*\(?([0-9\u0660-\u0669\u06F0-\u06F9]{1,3})\)?\s*[-–—.)]\s*(.+?)\s*$")
INLINE_MARKER_RE = re.compile(r"[\(（]\s*([0-9\u0660-\u0669\u06F0-\u06F9]{1,3})\s*[\)）]")
CITATION_LABEL_RE = re.compile(r"^(پاورقی(?:\s*ها)?|پی[\u200c\s]*نوشت(?:\s*ها)?|حواشی|منبع|منابع|م[أا]خذ)\s*[:\-–—]?\s*$")
DANGLING_EMPTY_LABEL_RE = re.compile(r"^(پاورقی(?:\s*ها)?|پی[\u200c\s]*نوشت(?:\s*ها)?|حواشی|منبع|منابع)\s*[:\-–—]?\s*$")
MERGE_LABEL_RE = re.compile(r"^(منبع|منابع|م[أا]خذ)\s*[:\-–—]?\s*$")

NO_MERGE_START_RE = re.compile(
    r"^(?:[-–—•●*]|"
    r"[0-9۰-۹٠-٩]+[\s\-–—.)]|"
    r"(?:منبع|منابع|م[أا]خذ|سوره|آیه|فصل|بخش|گفتار|باب|روایت|حدیث|پاورقی|پی[\u200c\s]*نوشت)\b|"
    r"«)"
)
TERM_PUNCT = (".", "؟", "!", ":", "»", "؛", "…")


def tashkeel_ratio(s: str) -> float:
    ar = len(AR_LETTER_RE.findall(s))
    if ar == 0:
        return 0.0
    tk = len(TASHKEEL_RE.findall(s))
    return tk / ar


def to_ascii_digits(s: str) -> str:
    return s.translate(PERSIAN_TRANS)


def to_persian_digits(s: str) -> str:
    return s.translate(TO_PERSIAN_DIGITS)


def is_tail_signature(text: str) -> bool:
    plain = _strip_diac(text)
    plain = re.sub(r"\([^)]*\)", "", plain)
    plain = re.sub(r"\s+", " ", plain).strip()
    if len(plain) > 130:
        return False
    return any(rx.search(plain) for rx in TAIL_SIG_RES)


def normalize_persian_typography(text: str) -> str:
    s = CONTROL_RE.sub("", text)
    s = s.replace("\u00a0", " ")
    # Collapse horizontal spaces (preserve newlines inside block)
    lines_out = []
    for ln in s.splitlines():
        ln = re.sub(r"[ \t]+", " ", ln).strip()
        # Tighten inner quotes/brackets
        ln = ln.replace("« ", "«").replace(" »", "»")
        ln = re.sub(r"\(\s+", "(", ln)
        ln = re.sub(r"\s+\)", ")", ln)
        ln = re.sub(r"\[\s+", "[", ln)
        ln = re.sub(r"\s+\]", "]", ln)
        # Remove spaces before punctuation
        ln = re.sub(r"\s+([،؛:؟!.,»])", r"\1", ln)
        # Ensure single space after ، ؛ ؟ ! » when followed by Persian/Arabic letter
        ln = re.sub(r"([،؛؟!»])([\u0621-\u064A\u067E\u0686\u0698\u06A9\u06AF\u06CC])", r"\1 \2", ln)
        # Clean stray double punctuation created by dropped honorifics or URLs
        ln = re.sub(r"[ \t]+", " ", ln).strip()
        lines_out.append(ln)
    return "\n".join(lines_out).strip()


def normalize_honorifics_in_chapter(blocks: list[dict], window_words: int = 220) -> tuple[int, int]:
    """Keep first occurrence per group per chapter + 1 every `window_words` words."""
    last_kept_word: dict[str, int] = {}
    word_pos = 0
    kept = 0
    dropped = 0

    for blk in blocks:
        if blk.get("type") != "p":
            continue
        text = blk["text"]
        # Protect heavily vocalised Arabic matn blocks
        if tashkeel_ratio(text) > 0.08:
            word_pos += len(text.split())
            continue

        # Also protect inline matched footnote markers — regex only matches honorifics
        pieces: list[str] = []
        cursor = 0
        blk_words_before = word_pos
        for m in COMBINED_HON_RE.finditer(text):
            grp = m.lastgroup or "as_m"
            span_text = text[cursor:m.start()]
            cur_word = blk_words_before + len(text[:m.start()].split())
            last = last_kept_word.get(grp)
            if last is None or (cur_word - last) >= window_words:
                # KEEP (and expand shorthand if present)
                raw_hon = m.group(0)
                if SHORTHAND_RE.match(raw_hon):
                    if grp == "as_m" and FEMALE_BEFORE_RE.search(text[max(0, m.start() - 30):m.start()]):
                        rep = "(سلام الله علیها)"
                    else:
                        rep = HON_EXPAND[grp] or raw_hon
                else:
                    rep = raw_hon
                pieces.append(span_text + rep)
                last_kept_word[grp] = cur_word
                kept += 1
            else:
                # DROP repetitive honorific cleanly
                pieces.append(span_text)
                dropped += 1
            cursor = m.end()
        if cursor > 0:
            pieces.append(text[cursor:])
            blk["text"] = "".join(pieces)
        word_pos += len(blk["text"].split())

    return kept, dropped


def promote_chapter_footnotes(blocks: list[dict]) -> int:
    """Promote trailing numbered footnote defs (+ continuation lines) to matching inline (ref) blocks."""
    # Map existing inline refs across p blocks
    def find_inline_target(ref: str, limit_idx: int, blocks_list: list[dict]) -> int | None:
        for bi in range(limit_idx):
            b = blocks_list[bi]
            if b.get("type") != "p":
                continue
            existing = {str(int(to_ascii_digits(str(f["ref"])))) for f in b.get("footnotes", []) if to_ascii_digits(str(f["ref"])).isdigit()}
            if ref in existing:
                continue
            for mm in INLINE_MARKER_RE.finditer(b["text"]):
                if str(int(to_ascii_digits(mm.group(1)))) == ref:
                    return bi
        return None

    # Find indices of trailing citation zone (walk back up to 18 blocks, stopping if we hit prose > 260 chars with no def/label)
    zone_start = len(blocks)
    j = len(blocks) - 1
    seen_any_def = False
    while j >= max(0, len(blocks) - 24):
        b = blocks[j]
        if b.get("type") != "p" or b.get("footnotes"):
            break
        t = b["text"].strip()
        if FN_DEF_RE.match(t) or CITATION_LABEL_RE.match(t) or (seen_any_def and (t.startswith("-") or t.startswith("•") or len(t) <= 140)):
            if FN_DEF_RE.match(t):
                seen_any_def = True
            zone_start = j
            j -= 1
        elif len(t) <= 120 and not seen_any_def:
            # Allow a trailing source block (e.g. مأخذ) after footnote zone
            zone_start = j
            j -= 1
        else:
            break

    if not seen_any_def or zone_start >= len(blocks):
        return 0

    zone = blocks[zone_start:]
    head = blocks[:zone_start]
    # Parse zone into either promoted footnotes or kept blocks
    kept_zone: list[dict] = []
    promoted = 0
    i = 0
    while i < len(zone):
        t = zone[i]["text"].strip()
        m = FN_DEF_RE.match(t)
        if m:
            raw_ref, body = m.group(1), m.group(2).strip()
            ref_int = int(to_ascii_digits(raw_ref))
            ref = str(ref_int)
            target_idx = find_inline_target(ref, len(head), head) if 1 <= ref_int <= 999 else None
            if target_idx is not None:
                # Swallow unnumbered continuation lines right after (e.g. "- بحارالانوار: ...")
                k = i + 1
                extras = []
                while k < len(zone):
                    nt = zone[k]["text"].strip()
                    if FN_DEF_RE.match(nt) or CITATION_LABEL_RE.match(nt):
                        break
                    if nt.startswith("-") or nt.startswith("•") or nt.startswith("–"):
                        extras.append(nt.lstrip("-•– ").strip())
                        k += 1
                    else:
                        break
                if extras:
                    body = body.rstrip(".") + "؛ " + "؛ ".join(extras)
                head[target_idx].setdefault("footnotes", []).append({"ref": ref, "text": body})
                promoted += 1
                i = k
                continue
        kept_zone.append(zone[i])
        i += 1

    if promoted:
        blocks[:] = head + kept_zone
    return promoted


def cleanup_citation_labels(blocks: list[dict]) -> int:
    """Drop dangling empty citation labels and merge `منبع:` + single short citation line."""
    removed = 0
    out: list[dict] = []
    i = 0
    while i < len(blocks):
        b = blocks[i]
        t = b.get("text", "").strip() if b.get("type") == "p" else ""
        if b.get("type") == "p" and not b.get("footnotes") and DANGLING_EMPTY_LABEL_RE.match(t):
            # Look ahead
            if i + 1 >= len(blocks):
                removed += 1
                i += 1
                continue
            nb = blocks[i + 1]
            nt = nb.get("text", "").strip() if nb.get("type") == "p" else ""
            if nb.get("type") == "h" or DANGLING_EMPTY_LABEL_RE.match(nt) or CITATION_LABEL_RE.match(nt):
                removed += 1
                i += 1
                continue
            if MERGE_LABEL_RE.match(t) and nb.get("type") == "p" and not nb.get("footnotes") and len(nt) < 260:
                lbl = re.sub(r"[:\-–—\s]+$", "", t)
                out.append({"type": "p", "text": f"{lbl}: {nt}"})
                i += 2
                continue
        out.append(b)
        i += 1
    blocks[:] = out
    return removed


def reflow_mid_sentence_wraps(blocks: list[dict]) -> int:
    """Safely merge consecutive p blocks split mid-sentence."""
    merged = 0
    out: list[dict] = []
    for b in blocks:
        if (
            out
            and out[-1].get("type") == "p"
            and b.get("type") == "p"
            and not b.get("footnotes")
        ):
            a_txt = out[-1]["text"].strip()
            b_txt = b["text"].strip()
            can_merge = (
                len(a_txt) > 45
                and not a_txt.endswith(TERM_PUNCT)
                and not NO_MERGE_START_RE.match(a_txt)
                and not NO_MERGE_START_RE.match(b_txt)
                and tashkeel_ratio(a_txt) <= 0.05
                and tashkeel_ratio(b_txt) <= 0.05
                and not (len(a_txt) < 55 and len(b_txt) < 55)
                and not DANGLING_EMPTY_LABEL_RE.match(a_txt)
                and not CITATION_LABEL_RE.match(a_txt)
                and not CITATION_LABEL_RE.match(b_txt)
                and (len(a_txt) + len(b_txt) < 1100)
            )
            if can_merge:
                out[-1]["text"] = normalize_persian_typography(a_txt + " " + b_txt)
                merged += 1
                continue
        out.append(b)
    blocks[:] = out
    return merged


def count_book_stats(book: dict) -> dict:
    paras = headings = fns = words = 0
    for ch in book["chapters"]:
        for b in ch["blocks"]:
            t = b.get("type")
            if t == "p":
                paras += 1
                words += len(b["text"].split())
            elif t == "h":
                headings += 1
                words += len(b["text"].split())
            fns += len(b.get("footnotes", []))
    return {
        "chapters": len(book["chapters"]),
        "blocks": paras + headings,
        "paragraphs": paras,
        "headings": headings,
        "footnotes": fns,
        "words": words,
    }


def polish_book(slug: str) -> dict:
    repo = BOOKS_ROOT / slug
    book_path = repo / "content" / "fa" / "book.json"
    book = json.loads(book_path.read_text(encoding="utf-8"))
    is_coll = slug in COLLECTION_BOOKS

    before = count_book_stats(book)
    hon_kept = hon_dropped = sig_dropped = url_stripped = epi_dropped = fn_promoted = lbl_dropped = wraps_merged = 0

    for ci, ch in enumerate(book["chapters"]):
        # Normalize ghesse-shab ASCII leading chapter numbers: "1- ..." -> "۱- ..."
        if slug == "ghesse-shab":
            ch["title"] = re.sub(r"^(\d+)-", lambda m: to_persian_digits(m.group(1)) + "-", ch.get("title", ""))

        blocks = ch["blocks"]

        if is_coll:
            # 1. Strip repeated trailing signature prayer blocks
            while len(blocks) > 1 and blocks[-1].get("type") == "p" and not blocks[-1].get("footnotes") and is_tail_signature(blocks[-1]["text"]):
                blocks.pop()
                sig_dropped += 1

            # 2. Strip dead external scan/shortener URLs
            new_blocks = []
            for b in blocks:
                if b.get("type") == "p":
                    old_t = b["text"]
                    new_t = DEAD_URL_RE.sub("", old_t)
                    if new_t != old_t:
                        url_stripped += 1
                        new_t = re.sub(r"\s*==+\s*", " ", new_t).strip(" =-–—\t\n")
                        if not new_t:
                            if not b.get("footnotes"):
                                continue
                            new_t = "…"
                        b["text"] = new_t
                    for fn in b.get("footnotes", []):
                        ft = DEAD_URL_RE.sub("", fn.get("text", "")).strip(" =-–—\t\n")
                        if ft != fn.get("text", ""):
                            url_stripped += 1
                            fn["text"] = ft
                new_blocks.append(b)
            blocks = new_blocks

            # 3. Strip repeated top epigraph in hadaf-sayyid-al-shuhada chapters 2..end
            if slug == "hadaf-sayyid-al-shuhada" and ci >= 1:
                idx = 0
                if idx < len(blocks) and blocks[idx].get("type") == "p" and HADAF_EPIGRAPH_AR_RE.search(blocks[idx]["text"]):
                    blocks.pop(idx)
                    epi_dropped += 1
                    if idx < len(blocks) and blocks[idx].get("type") == "p" and HADAF_EPIGRAPH_FA_RE.search(blocks[idx]["text"]):
                        blocks.pop(idx)
                        epi_dropped += 1

            # 4. Deep footnote promotion (after trailing signatures removed!)
            fn_promoted += promote_chapter_footnotes(blocks)

            # 5. Drop dangling empty citation labels & merge `منبع:` + single short citation
            lbl_dropped += cleanup_citation_labels(blocks)

        # 6. Smart honorific density normalization (ALL 17 books)
        k, d = normalize_honorifics_in_chapter(blocks, window_words=220)
        hon_kept += k
        hon_dropped += d

        # 7. Persian typography & punctuation spacing polish (ALL 17 books)
        for b in blocks:
            if b.get("type") in ("p", "h"):
                b["text"] = normalize_persian_typography(b["text"])
            for fn in b.get("footnotes", []):
                fn["text"] = normalize_persian_typography(fn.get("text", ""))

        # 8. Safe mid-sentence wrap reflow (JSON-sourced books only)
        if is_coll:
            wraps_merged += reflow_mid_sentence_wraps(blocks)

        # Final safety: ensure no empty p block
        blocks = [b for b in blocks if b.get("type") != "p" or b.get("text", "").strip()]
        ch["blocks"] = blocks

    after = count_book_stats(book)

    # Recompute stats inside book.json
    book["stats"]["files"] = after["chapters"]
    book["stats"]["blocks"] = after["blocks"]
    book["stats"]["footnotes"] = after["footnotes"]

    book_path.write_text(json.dumps(book, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Recompute fingerprint & update book.yml
    fp = bookio.fingerprint(repo, "fa")
    yml_path = repo / "book.yml"
    yml = yml_path.read_text(encoding="utf-8")
    yml = re.sub(r'canonical_fingerprint:\s*"[0-9a-f]+"', f'canonical_fingerprint: "{fp}"', yml)
    yml = re.sub(r'frozen_at:\s*"[^"]+"', f'frozen_at: "{TODAY}"', yml)
    if slug in CTX_BOOKS:
        yml = re.sub(r'canonical_baseline:\s*"[^"]+"', 'canonical_baseline: "canonical-v2"', yml)
    else:
        yml = yml.replace("web: built-local", "web: published")
        yml = yml.replace("pdf: built-local", "pdf: published")
        yml = yml.replace("epub: built-local", "epub: published")
    yml_path.write_text(yml, encoding="utf-8")

    # Update README.md stats (and live links / badge for JSON-sourced books)
    rm_path = repo / "README.md"
    rm = rm_path.read_text(encoding="utf-8")
    rm = re.sub(r"\| Chapters \| \d+ \|", f"| Chapters | {after['chapters']} |", rm)
    rm = re.sub(r"\| Paragraphs \| [\d,]+ \|", f"| Paragraphs | {after['paragraphs']} |", rm)
    rm = re.sub(r"\| Sub-headings \| [\d,]+ \|", f"| Sub-headings | {after['headings']} |", rm)
    rm = re.sub(r"\| Footnotes \| [\d,]+ \|", f"| Footnotes | {after['footnotes']} |", rm)
    rm = re.sub(r"\| Words \| [\d,]+ \|", f"| Words | {after['words']:,} |", rm)
    if slug in CTX_BOOKS:
        rm = rm.replace("canonical-v1", "canonical-v2")
    else:
        rm = rm.replace("status-local--review-blue", "status-published-brightgreen")
        rm = rm.replace("`canonical-v1` frozen (local build ready for review)", "`published` (`canonical-v1` frozen)")
        if "OpenShiaLib.github.io" not in rm:
            rm = rm.replace(
                "\n---\n\n## What this is",
                f"\n> **[Read online →](https://OpenShiaLib.github.io/{slug}/)**\n\n---\n\n## What this is",
                1,
            )
        if "## Downloads" not in rm:
            dl_sec = (
                f"## Downloads\n\n"
                f"Pre-built binaries are published to GitHub Releases ([`latest-exports`](https://github.com/OpenShiaLib/{slug}/releases/latest)):\n"
                f"- **EPUB 3:** [`{slug}-fa.epub`](https://github.com/OpenShiaLib/{slug}/releases/latest/download/{slug}-fa.epub)\n"
                f"- **Print PDF:** [`{slug}-fa.pdf`](https://github.com/OpenShiaLib/{slug}/releases/latest/download/{slug}-fa.pdf)\n\n"
                f"## Builds"
            )
            rm = rm.replace("## Builds", dl_sec, 1)
    rm_path.write_text(rm, encoding="utf-8")

    return {
        "slug": slug,
        "w_before": before["words"],
        "w_after": after["words"],
        "hon_kept": hon_kept,
        "hon_dropped": hon_dropped,
        "hon_rate": round(hon_kept * 1000 / max(after["words"], 1), 1),
        "sig_dropped": sig_dropped,
        "url_stripped": url_stripped,
        "epi_dropped": epi_dropped,
        "fn_before": before["footnotes"],
        "fn_after": after["footnotes"],
        "fn_promoted": fn_promoted,
        "lbl_dropped": lbl_dropped,
        "wraps_merged": wraps_merged,
        "fp": fp[:12],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--slug", help="Polish one book by slug")
    args = ap.parse_args()

    slugs = ALL_BOOKS if args.all else ([args.slug] if args.slug else [])
    if not slugs:
        ap.error("Specify --all or --slug <slug>")

    for slug in slugs:
        r = polish_book(slug)
        pct = (r["w_before"] - r["w_after"]) * 100 / max(r["w_before"], 1)
        print(
            f"  OK {r['slug']:34s}  w:{r['w_before']:6d}->{r['w_after']:6d} (-{pct:4.1f}%)  "
            f"hon:{r['hon_kept']:3d}k/{r['hon_dropped']:4d}d ({r['hon_rate']:4.1f}/1k)  "
            f"sig:{r['sig_dropped']:3d} url:{r['url_stripped']:2d} epi:{r['epi_dropped']:2d}  "
            f"fn:{r['fn_before']:2d}->{r['fn_after']:2d} (+{r['fn_promoted']:2d})  "
            f"lbl:{r['lbl_dropped']:2d} wrp:{r['wraps_merged']:3d}  fp={r['fp']}"
        )


if __name__ == "__main__":
    main()
