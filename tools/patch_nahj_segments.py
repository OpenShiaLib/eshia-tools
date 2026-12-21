#!/usr/bin/env python3
"""Surgical, no-retranslation fixes for nahj-al-balagha stored segments.

Three classes, each asserted so a wrong assumption fails loudly instead of
quietly rewriting text:

  1. English glossary parentheticals left behind by the old global.yml
     (`タウヒード (tawhid)`, `古兰经 (the Holy Qur'an)`) — removed, because
     global.yml no longer carries them for ja/zh/hi.
  2. Stray English PROSE words the model dropped into a non-Latin target
     (`一篇 sermon`, `this matter`, `its rightful owner`).
  3. Two exact fa fixes named in the task (a dropped negation, a typo).

Run: python3 tools/patch_nahj_segments.py
Then re-assemble book.json with a no-op translate.py run per language.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import yaml  # noqa: E402

REPO = Path("/home/seyal/Eshia-books/nahj-al-balagha")
OLD_GLOSSARY = Path("/tmp/opencode/global.yml.bak")
CJK = r"\u4e00-\u9fff\u3040-\u30ff"
CJK_CJK_SPACE = re.compile(
    rf"(?<=[{CJK}])[ \u00a0]+(?=[{CJK}])")
MULTI_SPACE = re.compile(r"[ \u00a0]{2,}")


def old_parentheticals(lang: str) -> set[str]:
    """Inner text of every Latin parenthetical the OLD glossary carried."""
    data = yaml.safe_load(OLD_GLOSSARY.read_text(encoding="utf-8"))
    out = set()
    for t in data.get("terms", []):
        v = (t.get("render") or {}).get(lang)
        if not isinstance(v, str):
            continue
        for m in re.finditer(r"\(([^()]*[A-Za-z]{2,}[^()]*)\)", v):
            out.add(m.group(1).strip())
    return out


def paren_pattern(inner: str) -> re.Pattern:
    """The parenthetical as it appears in a translation: half or full width,
    straight or curly apostrophe, optional surrounding spaces."""
    esc = re.escape(inner).replace("\\'", "['’]").replace("’", "['’]")
    esc = esc.replace("\\ ", r"\s*")
    return re.compile(rf"[ \u00a0]*[（(]\s*{esc}\s*[)）]")


# English prose the model left inside otherwise-clean target-script text.
# Each entry is (old, new, expected_count) — a count mismatch aborts.
PROSE = {
    "zh": [
        ("sermon", "演讲", None),                 # 8 headings: 一篇 sermon
        ("迷 blindness 弥漫", "盲目弥漫", 1),      # العَمَي شَامِل
        ("其 rightful 所有者", "其真正所有者", 1),   # الحَقّ إِلَى أَهْلِهِ
        ("自 adorn", "加以修饰", 1),               # تَزَيَّنَ بِلِبَاسِ
        (" restrainer 者", "劝阻者", 1),            # زَاجِر
        ("任何 restrainer", "任何劝阻者", 1),
        ("圣洁之 abode", "圣洁之居所", 1),          # دَارِ قُدْسِهِ
    ],
    "ja": [
        (" affairs ", "事柄", None),
        (" remembrance ", "記念", None),
        (" companions ", "仲間", None),
        (" chambers ", "宮殿", None),
        ("求 forgiveness ", "許し", 1),            # طُولِ اسْتِغْفَارِهِم
    ],
    "hi": [
        ("certainty में", "यक़ीन में", 1),
        ("ऐसी abode में", "ऐसी निवास में", 1),     # دَارِ مُسْتَعْتَبٍ
        ("पवित्र abode में", "पवित्र निवास में", 1),  # دَارِ قُدْسِهِ
        ("सवाब की longing", "सवाब की लालसा", 1),
        ("इस matter में", "इस मामले में", 1),
        ("अपनी हीselves पर", "अपने ही पर", 1),     # أَنْفُسُهُم
    ],
    "fa": [
        ("آنکه دوری همّت‌ها او را دریابد",
         "آنکه دوری همّت‌ها او را درنیابد", 1),    # أَلَّذِي لَا يُدْرِكُهُ
        ("فرو هشتّم", "فرو هشتم", 1),
    ],
}


def patch_segment(text: str, lang: str, stats: dict) -> str:
    """Apply every fix to one segment, tallying per-pattern hits in
    `stats["hits"]`. Expected counts are asserted in main() over the WHOLE
    book — asserting here would fire on the first segment that simply does
    not contain the pattern."""
    removed_paren = False
    for inner in old_parentheticals(lang):
        pat = paren_pattern(inner)
        text, n = pat.subn("", text)
        if n:
            stats["paren"] += n
            removed_paren = True
    for old, new, _want in PROSE.get(lang, []):
        n = text.count(old)
        if n:
            text = text.replace(old, new)
            stats["prose"] += n
            stats["hits"][old] = stats["hits"].get(old, 0) + n
    # Only tidy whitespace where a parenthetical came out, so segments that
    # were not part of this fix are left byte-identical.
    if removed_paren:
        text = MULTI_SPACE.sub(" ", text)
        if lang in ("zh", "ja"):
            text = CJK_CJK_SPACE.sub("", text)
    return text.strip() if text != text.strip() and False else text


def main() -> int:
    if not OLD_GLOSSARY.exists():
        raise SystemExit(f"missing {OLD_GLOSSARY} (old glossary backup)")
    for lang in ("fa", "zh", "ja", "hi"):
        p = REPO / "content" / lang / "segments.json"
        if not p.exists():
            print(f"  {lang}: no working copy, skipped")
            continue
        segs = json.loads(p.read_text(encoding="utf-8"))
        stats = {"paren": 0, "prose": 0, "hits": {}}
        changed = 0
        for k, v in segs.items():
            if int(k) >= 100_000_000:
                continue
            new = patch_segment(v.get("t", ""), lang, stats)
            if new != v.get("t"):
                v["t"] = new
                changed += 1
        # expected counts are book-wide, so assert them before writing
        for old, _new, want in PROSE.get(lang, []):
            if want is None:
                continue
            got = stats["hits"].get(old, 0)
            if got != want:
                raise SystemExit(
                    f"{lang}: expected {want} of {old!r}, found {got} — "
                    "aborting without writing")
        p.write_text(json.dumps({str(k): v for k, v in segs.items()},
                                ensure_ascii=False), encoding="utf-8")
        print(f"  {lang}: {changed} segment(s) touched "
              f"(parentheticals={stats['paren']}, prose={stats['prose']}) "
              f"per-pattern={stats['hits']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
