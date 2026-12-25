#!/usr/bin/env python3
"""Deterministically replace semantic translations of the proper title
أمير المؤمنين / امیرالمؤمنین (e.g. 'the Commander of the Faithful') with the
canonical proper title (Amir al-Mu'minin and localized script forms) across
book.json, segments.json, and book.md — with zero LLM calls and exact
grammatical handling of prepositions/articles/declensions.

Usage:
  python3 tools/fix_amir_al_muminin.py --slug <slug> [--dry-run | --apply]
  python3 tools/fix_amir_al_muminin.py --all-published-tarid [--dry-run | --apply] [--samples]
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
import yaml

TOOLS = Path(__file__).resolve().parent
ORG = TOOLS.parent
BOOKS = Path("/home/seyal/Eshia-books")
COMM_NAME = "OpenShiaLib"
COMM_EMAIL = "365240642+OpenShiaLib@users.noreply.github.com"

sys.path.insert(0, str(TOOLS))
import bookio  # noqa: E402
import lang_branch  # noqa: E402
import translate as T  # noqa: E402

PUBLISHED_12 = [
    "imam-zaman-va-shaykh-mufid",
    "simaye-mahdi-dar-quran",
    "ba-saheb-quran-dar-bahar-quran",
    "asami-va-alqab-imam-asr",
    "tarikh-pormajaraye-hadith",
    "takalif-al-anam",
    "hadaf-sayyid-al-shuhada",
    "faryad-dadkhahi-khutba-fadak",
    "ruzshomar-ghadir",
    "ruzshomar-fatimiyya",
    "ghesse-shab",
    "sharh-ziyarat-ashura",
]

def _cap_repl(lower_rep: str, cap_rep: str):
    def _fn(m: re.Match[str]) -> str:
        s = m.group(0)
        return cap_rep if s[0].isupper() else lower_rep
    return _fn

RULES: dict[str, list[tuple[re.Pattern[str], object]]] = {
    "en": [
        (re.compile(r"\b(?:[Tt]he\s+)?[Cc]ommander of the [Ff]aithful\b"), "Amir al-Mu'minin"),
    ],
    "fr": [
        (re.compile(r"\b[Dd]u\s+(?:[Cc]ommandeur|[Pp]rince) des [Cc]royants\b"),
         _cap_repl("d'Amir al-Mu'minin", "D'Amir al-Mu'minin")),
        (re.compile(r"\b[Dd]e\s+(?:[Ll]e\s+)?(?:[Cc]ommandeur|[Pp]rince) des [Cc]royants\b"),
         _cap_repl("d'Amir al-Mu'minin", "D'Amir al-Mu'minin")),
        (re.compile(r"\b[Aa]u\s+(?:[Cc]ommandeur|[Pp]rince) des [Cc]royants\b"),
         _cap_repl("à Amir al-Mu'minin", "À Amir al-Mu'minin")),
        (re.compile(r"\b(?:[Ll]e\s+)?(?:[Cc]ommandeur|[Pp]rince) des [Cc]royants\b"),
         "Amir al-Mu'minin"),
        (re.compile(r"\b[Dd]e\s+Amir al-Mu'minin\b"),
         _cap_repl("d'Amir al-Mu'minin", "D'Amir al-Mu'minin")),
    ],
    "es": [
        (re.compile(r"\b[Dd]el\s+(?:[Cc]omandante|[Pp]ríncipe|[Ee]mir) de los (?:[Cc]reyentes|[Ff]ieles)\b"),
         _cap_repl("de Amir al-Mu'minin", "De Amir al-Mu'minin")),
        (re.compile(r"\b[Aa]l\s+(?:[Cc]omandante|[Pp]ríncipe|[Ee]mir) de los (?:[Cc]reyentes|[Ff]ieles)\b"),
         _cap_repl("a Amir al-Mu'minin", "A Amir al-Mu'minin")),
        (re.compile(r"\b(?:[Ee]l\s+)?(?:[Cc]omandante|[Pp]ríncipe|[Ee]mir) de los (?:[Cc]reyentes|[Ff]ieles)\b"),
         "Amir al-Mu'minin"),
    ],
    "pt": [
        (re.compile(r"\b[Dd]o\s+(?:[Cc]omandante|[Pp]ríncipe|[Ee]mir) dos (?:[Cc]rentes|[Ff]iéis)\b"),
         _cap_repl("de Amir al-Mu'minin", "De Amir al-Mu'minin")),
        (re.compile(r"\b[Aa]o\s+(?:[Cc]omandante|[Pp]ríncipe|[Ee]mir) dos (?:[Cc]rentes|[Ff]iéis)\b"),
         _cap_repl("a Amir al-Mu'minin", "A Amir al-Mu'minin")),
        (re.compile(r"\b[Pp]elo\s+(?:[Cc]omandante|[Pp]ríncipe|[Ee]mir) dos (?:[Cc]rentes|[Ff]iéis)\b"),
         _cap_repl("por Amir al-Mu'minin", "Por Amir al-Mu'minin")),
        (re.compile(r"\b[Nn]o\s+(?:[Cc]omandante|[Pp]ríncipe|[Ee]mir) dos (?:[Cc]rentes|[Ff]iéis)\b"),
         _cap_repl("em Amir al-Mu'minin", "Em Amir al-Mu'minin")),
        (re.compile(r"\b(?:[Oo]\s+)?(?:[Cc]omandante|[Pp]ríncipe|[Ee]mir) dos (?:[Cc]rentes|[Ff]iéis)\b"),
         "Amir al-Mu'minin"),
    ],
    "ru": [
        (re.compile(r"[Пп]овелителя\s+(?:верующих|правоверных)"), "Амира аль-Муминина"),
        (re.compile(r"[Пп]овелителю\s+(?:верующих|правоверных)"), "Амиру аль-Муминину"),
        (re.compile(r"[Пп]овелителем\s+(?:верующих|правоверных)"), "Амиром аль-Муминином"),
        (re.compile(r"[Пп]овелителе\s+(?:верующих|правоверных)"), "Амире аль-Муминине"),
        (re.compile(r"[Пп]овелитель\s+(?:верующих|правоверных)"), "Амир аль-Муминин"),
    ],
    "zh": [
        (re.compile(r"信士(?:们|們)?的?(?:长官|長官|统帅|統帥|领袖|領袖|埃米尔|埃米爾)|穆民的?(?:长官|统帅|领袖)"), "阿米尔·穆民宁"),
    ],
    "hi": [
        (re.compile(r"(?:मोमिनों|विश्वासियों|ईमान वालों)\s+(?:का|के|की)\s+(?:अमीर|कमांडर|सेनापति|नेता)"), "अमीरुल मोमिनीन"),
    ],
    "ja": [
        (re.compile(r"(?:信者|信徒(?:たち)?)(?:の)?(?:長|司令官|指導者|統率者)|ムゥミニーンの長"), "アミール・アル＝ムゥミニーン"),
    ],
    "ar": [
        (re.compile(r"امیر\s*المؤمنین|امیر\s*المومنین"), "أمير المؤمنين"),
    ],
}

def rewrite_text(text: str, lang: str) -> tuple[str, int]:
    rules = RULES.get(lang)
    if not rules or not text:
        return text, 0
    out = text
    total = 0
    for rx, rep in rules:
        out, n = rx.subn(rep, out)
        total += n
    return out, total

def write_orphan_branch(repo: Path, lang: str, tgt_book: dict, segs_raw: dict) -> None:
    tmp = Path(tempfile.mkdtemp(prefix=f"eshia_amir_{lang}_"))
    tmp_br = f"__tmp_amir_{lang}"
    try:
        subprocess.run(["git", "-C", str(repo), "worktree", "add", "--detach", str(tmp)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(tmp), "checkout", "--orphan", tmp_br], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(tmp), "rm", "-rf", "."], check=False, capture_output=True)
        dest = tmp / "content" / lang
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "book.json").write_text(json.dumps(tgt_book, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (dest / "segments.json").write_text(json.dumps(segs_raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(tmp), "add", "-A"], check=True, capture_output=True)
        subprocess.run([
            "git", "-C", str(tmp),
            "-c", f"user.name={COMM_NAME}",
            "-c", f"user.email={COMM_EMAIL}",
            "commit", "-m", f"Use proper title Amir al-Mu'minin in {lang}",
        ], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "branch", "-f", f"lang/{lang}", tmp_br], check=True, capture_output=True)
    finally:
        subprocess.run(["git", "-C", str(repo), "worktree", "remove", "--force", str(tmp)], check=False, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "branch", "-D", tmp_br], check=False, capture_output=True)
        shutil.rmtree(tmp, ignore_errors=True)

# Blocks where the Persian source quotes historical enemies using the caliphal
# title for non-Ali rulers (Yazid, Abu Bakr) — leave untouched as literal prose.
SKIP_BLOCKS = {
    ("hadaf-sayyid-al-shuhada", 9, 2),
    ("hadaf-sayyid-al-shuhada", 10, 11),
    ("ruzshomar-fatimiyya", 1, 18),
}


def patch_book_and_segs(book: dict, segs: dict, lang: str, slug: str = "", samples: list | None = None) -> int:
    changed = 0
    # Book title
    bt = book.get("title")
    if isinstance(bt, str) and bt:
        nt, n = rewrite_text(bt, lang)
        if n:
            if samples is not None and len(samples) < 2:
                samples.append((f"{lang}:title", bt, nt))
            book["title"] = nt
            if str(T.TITLE_BOOK_GI) in segs and isinstance(segs[str(T.TITLE_BOOK_GI)], dict):
                segs[str(T.TITLE_BOOK_GI)]["t"] = nt
            changed += n

    gi = 0
    for ci, ch in enumerate(book.get("chapters", [])):
        ct = ch.get("title", "")
        if isinstance(ct, str) and ct:
            nt, n = rewrite_text(ct, lang)
            if n:
                if samples is not None and len(samples) < 2:
                    samples.append((f"{lang}:ch{ci}.title", ct, nt))
                ch["title"] = nt
                tk = str(T.TITLE_CH_BASE + ci)
                if tk in segs and isinstance(segs[tk], dict):
                    segs[tk]["t"] = nt
                changed += n
        for bi, blk in enumerate(ch.get("blocks", [])):
            if (slug, ci, bi) in SKIP_BLOCKS:
                gi += 1
                continue
            t = blk.get("text", "")
            if isinstance(t, str) and t:
                nt, n = rewrite_text(t, lang)
                if n:
                    if samples is not None and len(samples) < 2:
                        samples.append((f"{lang}:ch{ci}.b{bi}", t[:140], nt[:140]))
                    blk["text"] = nt
                    gk = str(gi)
                    if gk in segs and isinstance(segs[gk], dict):
                        segs[gk]["t"] = nt
                    changed += n
            for fi, fn in enumerate(blk.get("footnotes") or []):
                ft = fn.get("text", "")
                if isinstance(ft, str) and ft:
                    nft, n = rewrite_text(ft, lang)
                    if n:
                        fn["text"] = nft
                        gk = str(gi)
                        if gk in segs and isinstance(segs[gk], dict):
                            flist = segs[gk].get("f") or []
                            if fi < len(flist) and isinstance(flist[fi], dict):
                                flist[fi]["t"] = nft
                        changed += n
            gi += 1
    return changed

def process_repo(slug: str, *, apply: bool, show_samples: bool) -> dict:
    repo = BOOKS / slug
    fa = bookio.load_book(repo, "fa")
    counts: dict[str, int] = {}
    samples: list[tuple[str, str, str]] = []
    updated_langs: list[str] = []

    # 1. Working-tree en
    en_bj = repo / "content" / "en" / "book.json"
    en_sj = repo / "content" / "en" / "segments.json"
    if en_bj.exists():
        b = json.loads(en_bj.read_text(encoding="utf-8"))
        s = json.loads(en_sj.read_text(encoding="utf-8")) if en_sj.exists() else {}
        n = patch_book_and_segs(b, s, "en", slug, samples if show_samples else None)
        if n:
            counts["en"] = n
            updated_langs.append("en")
            if apply:
                probs = T.verify_alignment(fa, b)
                if probs:
                    raise RuntimeError(f"{slug}/en alignment failed: {probs[:3]}")
                en_bj.write_text(json.dumps(b, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                if en_sj.exists():
                    en_sj.write_text(json.dumps(s, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                (repo / "content" / "en" / "book.md").write_text(T.render_markdown(b), encoding="utf-8")

    # 2. Orphan lang/* branches
    for lang in lang_branch.lang_branches(repo):
        if lang not in RULES:
            continue
        bb = subprocess.check_output(["git", "-C", str(repo), "show", f"lang/{lang}:content/{lang}/book.json"], text=True)
        sb = subprocess.check_output(["git", "-C", str(repo), "show", f"lang/{lang}:content/{lang}/segments.json"], text=True)
        b = json.loads(bb)
        s = json.loads(sb)
        n = patch_book_and_segs(b, s, lang, slug, samples if show_samples else None)
        if n:
            counts[lang] = n
            updated_langs.append(lang)
            if apply:
                probs = T.verify_alignment(fa, b)
                if probs:
                    raise RuntimeError(f"{slug}/lang/{lang} alignment failed: {probs[:3]}")
                write_orphan_branch(repo, lang, b, s)

    return {"slug": slug, "counts": counts, "updated_langs": updated_langs, "samples": samples}

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--slug", action="append")
    ap.add_argument("--all-published-tarid", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--samples", action="store_true")
    a = ap.parse_args()
    if a.apply and a.dry_run:
        ap.error("Choose --apply or --dry-run")
    apply = bool(a.apply)

    slugs: list[str] = []
    if a.slug:
        slugs.extend(a.slug)
    if a.all_published_tarid:
        slugs.extend(PUBLISHED_12)
    slugs = list(dict.fromkeys(slugs))
    if not slugs:
        ap.error("Specify --slug or --all-published-tarid")

    mode = "APPLY" if apply else "DRY-RUN"
    print(f"=== fix_amir_al_muminin ({mode}) on {len(slugs)} repos ===")
    totals: Counter = Counter()
    results = []
    for slug in slugs:
        r = process_repo(slug, apply=apply, show_samples=a.samples)
        results.append(r)
        tot = sum(r["counts"].values())
        for l, c in r["counts"].items():
            totals[l] += c
        print(f"  {slug:32s}: total={tot:4d} {r['counts']}")
        if a.samples:
            for ctx, before, after in r["samples"][:6]:
                print(f"    [{ctx}]\n      - {before}\n      + {after}")
    print(f"\nGRAND TOTAL: {sum(totals.values())} replacements | by_lang={dict(sorted(totals.items()))}")
    if apply:
        out = Path("/tmp/amir_fix_results.json")
        out.write_text(json.dumps(
            [{"slug": r["slug"], "counts": r["counts"], "updated_langs": r["updated_langs"]} for r in results],
            ensure_ascii=False, indent=2,
        ) + "\n", encoding="utf-8")
        print(f"Wrote {out}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
