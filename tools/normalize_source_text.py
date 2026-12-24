#!/usr/bin/env python3
"""Faithful, context-aware source text normalizer for canonical book.json files.

Removes processing-hostile characters while preserving original wording,
legitimate Arabic/Qur'anic orthography, ornate parentheses, and exact
dual-layer translation alignment:

  1. Decomposes legacy Arabic presentation forms (preserving U+FD3E/U+FD3F)
     and converts decomposed Arabic kaf/yeh in Persian words.
  2. Normalizes Urdu/non-standard keyboard glyphs in Persian prose
     (U+06D2, U+06C1, U+06BE, U+06D4, U+06AA).
  3. Converts kashida-only divider blocks to `hr`, preserves legitimate
     Qur'anic dagger-alef carriers and standalone Hijri `هـ`, converts
     typographic kashida dashes to proper Unicode dashes, and strips all
     unnecessary tatweel (U+0640) characters.
  4. Removes lone Arabic diacritic-only garbage blocks (with zero footnotes)
     and deterministically remaps translation `segments.json` indices.
  5. Strips invisible controls, BOM, ZWSP, ZWJ, BiDi marks, soft hyphens,
     normalizes exotic spaces to ASCII space, and cleans stray ZWNJs.

Usage:
  python3 tools/normalize_source_text.py --all-tarid [--include-independent] --dry-run
  python3 tools/normalize_source_text.py --all-tarid [--include-independent] --apply
  python3 tools/normalize_source_text.py --slug <slug> --dry-run
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import unicodedata
from collections import Counter
from pathlib import Path

import yaml

TOOLS = Path(__file__).resolve().parent
ORG = TOOLS.parent
BOOKS_ROOT = Path("/home/seyal/Eshia-books")

sys.path.insert(0, str(TOOLS))
import bookio  # noqa: E402
import extract_epub  # noqa: E402
import lang_branch  # noqa: E402
import translate as T  # noqa: E402

COMM_NAME = "OpenShiaLib"
COMM_EMAIL = "365240642+OpenShiaLib@users.noreply.github.com"

# Characters to preserve verbatim from NFKC decomposition
PRESERVE_PF = {"\ufd3e", "\ufd3f"}  # ﴿ ﴾

# Exact regexes
KASHIDA_ONLY_RE = re.compile(r"^[\s\u0640\-_=]+$")
DIACRITIC_ONLY_RE = re.compile(r"^[\s\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]+$")

INVISIBLE_STRIP_RE = re.compile(
    "[\ufeff\u200b\u200d\u200e\u200f\u061c\u202a-\u202e\u2066-\u2069"
    "\u00ad\ufe0f\x00-\x08\x0b\x0c\x0e-\x1f\x7f]"
)
EXOTIC_SPACE_RE = re.compile("[\u00a0\u2000-\u200a\u202f\u205f\u3000]")

# Unambiguous Persian function words / stems (used for safe ar->fa kaf/yeh in PF blocks)
PERSIAN_WORD_KY_FIXES = {
    "\u0643\u0647": "که",
    "\u064a\u0643": "یک",
    "\u064a\u0643\u064a": "یکی",
    "\u0628\u0631\u0627\u064a": "برای",
    "\u062f\u064a\u06af\u0631": "دیگر",
    "\u062f\u064a\u0643\u0631": "دیگر",
    "\u0643\u0633\u064a": "کسی",
    "\u0643\u0633": "کس",
    "\u0645\u064a": "می",
    "\u0646\u0645\u064a": "نمی",
    "\u0686\u064a\u0632\u064a": "چیزی",
    "\u0628\u0627\u064a\u062f": "باید",
    "\u0646\u0628\u0627\u064a\u062f": "نباید",
    "\u0634\u0627\u064a\u062f": "شاید",
    "\u0643\u0631\u062f": "کرد",
    "\u0643\u0631\u062f\u0647": "کرده",
    "\u0643\u0646\u062f": "کند",
    "\u0643\u0646\u0646\u062f": "کنند",
    "\u0643\u0646\u064a\u062f": "کنید",
    "\u0643\u0646\u064a\u0645": "کنیم",
    "\u0627\u064a\u0634\u0627\u0646": "ایشان",
    "\u0627\u064a\u0646": "این",
    "\u0627\u064a\u0633\u062a\u0627\u062f": "ایستاد",
    "\u0627\u064a\u0645\u0627\u0646": "ایمان",
    "\u0627\u064a\u0631\u0627\u062f": "ایراد",
    "\u0631\u0648\u064a": "روی",
    "\u0633\u0648\u064a": "سوی",
    "\u062f\u0648\u0631\u064a": "دوری",
    "\u0646\u064a\u0633\u062a": "نیست",
    "\u0646\u064a\u0633\u062a\u0646\u062f": "نیستند",
    "\u0646\u064a\u0632": "نیز",
    "\u0628\u0633\u064a\u0627\u0631": "بسیار",
    "\u0632\u064a\u0631\u0627": "زیرا",
    "\u0643\u062c\u0627": "کجا",
    "\u0643\u062a\u0627\u0628": "کتاب",
    "\u0643\u0644\u0627\u0645": "کلام",
    "\u0627\u0646\u0643\u0647": "آنکه",
    "\u0622\u0646\u0643\u0647": "آنکه",
}

TASHKEEL_RE = re.compile(r"[\u064b-\u0652\u0670]")
PERSIAN_LETTERS_RE = re.compile(r"[پچژگ]")

URDU_MAP = str.maketrans({
    "\u06d2": "\u06cc",  # ے -> ی
    "\u06c1": "\u0647",  # ہ -> ه
    "\u06be": "\u0647",  # ھ -> ه
    "\u06d4": ".",       # ۔ -> .
    "\u06aa": "\u06a9",  # ڪ -> ک
})

TOKEN_RE = re.compile(r"[\u0600-\u06ff\u200c]+")


def _is_pf(ch: str) -> bool:
    cp = ord(ch)
    return ((0xFB50 <= cp <= 0xFDFF) or (0xFE70 <= cp <= 0xFEFE)) and ch not in PRESERVE_PF


def _fix_pf_and_ky(text: str, stats: Counter) -> str:
    """Decompose legacy Arabic presentation forms (keeping ﴿/﴾) and normalize
    Persian kaf/yeh on unambiguous Persian prose/tokens inside those blocks."""
    has_pf = False
    out_chars: list[str] = []
    for ch in text:
        if _is_pf(ch):
            has_pf = True
            norm = unicodedata.normalize("NFKC", ch)
            out_chars.append(norm)
            stats["pres_forms_decomposed"] += 1
        else:
            out_chars.append(ch)
    out = "".join(out_chars)
    if has_pf:
        # Blocks carrying presentation forms in Persian books are typically
        # pasted PDF/Word Persian excerpts; normalize kaf/yeh whenever the
        # block is not heavy-tashkeel Arabic.
        tash = len(TASHKEEL_RE.findall(out))
        if tash <= max(2, len(out) * 0.08):
            new_out = out.replace("\u0643", "\u06a9").replace("\u064a", "\u06cc")
            if new_out != out:
                stats["ar_ky_fixed_pf_block"] += (
                    out.count("\u0643") + out.count("\u064a")
                )
            out = new_out
    return out


def _fix_urdu_glyphs(text: str, stats: Counter) -> str:
    n = sum(text.count(k) for k in ("\u06d2", "\u06c1", "\u06be", "\u06d4", "\u06aa"))
    if not n:
        return text
    stats["urdu_glyphs_fixed"] += n
    return text.translate(URDU_MAP)


def _fix_unambiguous_persian_ky(text: str, stats: Counter) -> str:
    """Convert Arabic kaf/yeh only on unambiguous Persian words (containing
    پ/چ/ژ/گ or exact Persian function words) outside heavy-tashkeel Arabic."""
    if "\u0643" not in text and "\u064a" not in text:
        return text
    if len(TASHKEEL_RE.findall(text)) > max(4, len(text) * 0.12) and not PERSIAN_LETTERS_RE.search(text):
        return text

    def repl(m: re.Match[str]) -> str:
        tok = m.group(0)
        if "\u0643" not in tok and "\u064a" not in tok:
            return tok
        # Never touch tokens carrying Arabic diacritics or sitting directly
        # beside diacritized Arabic words (embedded Qur'an/hadith quotes).
        if TASHKEEL_RE.search(tok):
            return tok
        win = text[max(0, m.start() - 18):min(len(text), m.end() + 18)]
        if len(TASHKEEL_RE.findall(win)) >= 3 and not PERSIAN_LETTERS_RE.search(tok):
            return tok
        # Exact match for Persian function word (ignoring ZWNJ edge)
        if tok in PERSIAN_WORD_KY_FIXES:
            stats["persian_ky_tokens_fixed"] += 1
            return PERSIAN_WORD_KY_FIXES[tok]
        # Token containing ZWNJ prefix می/نمی
        if tok.startswith("\u0645\u064a\u200c") or tok.startswith("\u0646\u0645\u064a\u200c"):
            new_tok = tok.replace("\u0643", "\u06a9").replace("\u064a", "\u06cc")
            if new_tok != tok:
                stats["persian_ky_tokens_fixed"] += 1
            return new_tok
        # Token containing unambiguously Persian consonant پ چ ژ گ (and no tashkeel)
        if PERSIAN_LETTERS_RE.search(tok) and not TASHKEEL_RE.search(tok):
            new_tok = tok.replace("\u0643", "\u06a9").replace("\u064a", "\u06cc")
            if new_tok != tok:
                stats["persian_ky_tokens_fixed"] += 1
            return new_tok
        return tok

    return TOKEN_RE.sub(repl, text)


def _fix_tatweel(text: str, stats: Counter) -> str:
    if "\u0640" not in text:
        return text

    PH_DAGGER = "\ue001"
    PH_HIJRI = "\ue002"
    out = text

    # 1. Protect Qur'anic dagger-alef carrier (ـٰ)
    def keep_dagger(m: re.Match[str]) -> str:
        stats["tatweel_kept_dagger_alef"] += 1
        return PH_DAGGER

    out = re.sub(r"\u0640(?=\u0670)", keep_dagger, out)

    # 2. Protect standalone Hijri era abbreviation (هـ)
    def keep_hijri(m: re.Match[str]) -> str:
        stats["tatweel_kept_hijri"] += 1
        return "ه" + PH_HIJRI

    out = re.sub(r"(?<=[\s\d۰-۹٠-٩])ه\u0640(?=\s|$|[=،.؛:)\]])", keep_hijri, out)

    # 3. Inline multi-kashida separator between non-whitespace tokens -> ' — '
    def repl_inline_sep(m: re.Match[str]) -> str:
        stats["tatweel_to_emdash"] += 1
        return " — "

    out = re.sub(r"(?<=\S)[ \t]+\u0640{4,}[ \t]+(?=\S)", repl_inline_sep, out)

    # 4. Line-start dialogue dashes (e.g. "ــ سلام") -> "— "
    def repl_line_dash(m: re.Match[str]) -> str:
        stats["tatweel_to_emdash"] += 1
        return "— "

    out = re.sub(r"(?:^|(?<=\n))[ \t]*\u0640{1,3}[ \t]+", repl_line_dash, out)

    # 5. Shadda+tatweel bullet/separator dashes (e.g. "ّ ّـ لذا" / "^ّـ معیار")
    def repl_shadda_dash_start(m: re.Match[str]) -> str:
        stats["tatweel_to_emdash"] += 1
        return "— "

    def repl_shadda_dash_mid(m: re.Match[str]) -> str:
        stats["tatweel_to_emdash"] += 1
        return " — "

    out = re.sub(r"(?:^|(?<=\n))[ \t]*(?:\u0651[ \t]*)+\u0640+[ \t]+", repl_shadda_dash_start, out)
    out = re.sub(r"(?<=\S)[ \t]+(?:\u0651[ \t]*)+\u0640+[ \t]+", repl_shadda_dash_mid, out)

    # 6. Spaced parenthetical / range dashes (" ـ ") -> " — "
    def repl_spaced_dash(m: re.Match[str]) -> str:
        stats["tatweel_to_emdash"] += 1
        return " — "

    out = re.sub(r"[ \t]+\u0640{1,3}[ \t]+", repl_spaced_dash, out)

    # 7. Number / citation item dashes ("(۵)ـ ", "۲۳ـ ") -> "-"
    def repl_num_dash(m: re.Match[str]) -> str:
        stats["tatweel_to_hyphen"] += 1
        return "-"

    out = re.sub(r"(?<=[۰-۹٠-٩0-9\)])\u0640+(?=[ \t])", repl_num_dash, out)

    # 8. Trailing page-number kashida ("صفحه ۲۴ـ") -> ""
    def repl_trailing_num(m: re.Match[str]) -> str:
        stats["tatweel_stripped"] += len(m.group(0))
        return ""

    out = re.sub(r"(?<=[۰-۹٠-٩0-9])\u0640+(?=$|\n)", repl_trailing_num, out)

    # 9. Strip all remaining unnecessary tatweels
    rem = out.count("\u0640")
    if rem:
        stats["tatweel_stripped"] += rem
        out = out.replace("\u0640", "")

    # 10. Restore protected legitimate carriers
    out = out.replace(PH_DAGGER, "\u0640").replace(PH_HIJRI, "\u0640")
    return out


def _fix_invisible_and_ws(text: str, stats: Counter) -> str:
    # Strip invisible controls / BiDi overrides / soft hyphen / VS-16 / BOM
    n_inv = len(INVISIBLE_STRIP_RE.findall(text))
    if n_inv:
        stats["invisible_stripped"] += n_inv
        text = INVISIBLE_STRIP_RE.sub("", text)

    # Normalize exotic spaces to ASCII space
    n_sp = len(EXOTIC_SPACE_RE.findall(text))
    if n_sp:
        stats["exotic_spaces_fixed"] += n_sp
        text = EXOTIC_SPACE_RE.sub(" ", text)

    # Collapse repeated ZWNJ
    if "\u200c\u200c" in text:
        new_t = re.sub(r"\u200c{2,}", "\u200c", text)
        stats["zwnj_cleaned"] += len(text) - len(new_t)
        text = new_t

    # Strip ZWNJ adjacent to whitespace, line boundaries, or punctuation
    prev = text
    text = re.sub(r"[ \t]+\u200c+|\u200c+[ \t]+", " ", text)
    text = re.sub(r"(?:^|(?<=\n))\u200c+|\u200c+(?=$|\n)", "", text)
    text = re.sub(r"\u200c+(?=[،.؛:؟!()\[\]«»—–\-])", "", text)
    text = re.sub(r"(?<=[،.؛:؟!()\[\]«»—–\-])\u200c+", "", text)
    if text != prev:
        stats["zwnj_cleaned"] += max(1, abs(len(prev) - len(text)))

    # Normalize horizontal whitespace per line while preserving intentional newlines
    if "  " in text or "\t" in text or text != text.strip():
        lines = text.split("\n")
        cleaned_lines = [re.sub(r"[ \t]{2,}", " ", ln).strip() for ln in lines]
        new_t = "\n".join(cleaned_lines).strip()
        if new_t != text:
            stats["ws_collapsed"] += 1
        text = new_t

    return text


def normalize_str(text: str, stats: Counter) -> str:
    if not text:
        return text
    s = text
    s = _fix_pf_and_ky(s, stats)
    s = _fix_urdu_glyphs(s, stats)
    s = _fix_tatweel(s, stats)
    s = _fix_invisible_and_ws(s, stats)
    s = _fix_unambiguous_persian_ky(s, stats)
    return s


def _remap_segments_dict(segs: dict, old_to_new: dict[int, int],
                         dropped_gis: set[int], hr_gis: set[int]) -> dict:
    """Remap segments.json keys deterministically, preserving title keys."""
    out: dict = {}
    for k, v in segs.items():
        try:
            gi = int(k)
        except ValueError:
            out[k] = v
            continue
        if gi >= T.TITLE_BOOK_GI:
            out[str(gi)] = v
            continue
        if gi in dropped_gis or gi in hr_gis:
            continue
        new_gi = old_to_new.get(gi)
        if new_gi is None:
            raise RuntimeError(f"Unmapped segment index {gi}")
        out[str(new_gi)] = v
    return out


def _read_segments_json(path: Path) -> dict[int, dict]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    out: dict[int, dict] = {}
    for k, v in raw.items():
        try:
            out[int(k)] = v
        except ValueError:
            pass
    return out


def _load_target_segments_from_branch(repo: Path, lang: str) -> dict:
    blob = subprocess.check_output(
        ["git", "-C", str(repo), "show", f"lang/{lang}:content/{lang}/segments.json"],
        text=True,
    )
    return json.loads(blob)


def _write_branch_lang(repo: Path, lang: str, tgt_book: dict, segs_raw: dict) -> None:
    """Write updated content/<lang>/book.json + segments.json to lang/<lang> orphan branch."""
    out_dir = repo / "content" / lang
    out_dir.mkdir(parents=True, exist_ok=True)
    # Remove any stray cache so lang_branch commits clean canonical files
    bookio.save_book(repo, lang, tgt_book)
    (out_dir / "segments.json").write_text(
        json.dumps(segs_raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    # Remove book.md if accidentally present; lang/* branches omit derived book.md
    md = out_dir / "book.md"
    if md.exists():
        md.unlink()
    # Commit via temporary clean orphan worktree (using OpenShiaLib identity)
    import shutil
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix=f"eshia_lb_{lang}_"))
    try:
        subprocess.run(
            ["git", "-C", str(repo), "worktree", "add", "--detach", str(tmp)],
            check=True, capture_output=True,
        )
        # Create fresh orphan branch inside worktree
        tmp_br = f"__tmp_norm_{lang}"
        subprocess.run(
            ["git", "-C", str(tmp), "checkout", "--orphan", tmp_br],
            check=True, capture_output=True,
        )
        subprocess.run(["git", "-C", str(tmp), "rm", "-rf", "."], check=False, capture_output=True)
        dest = tmp / "content" / lang
        dest.mkdir(parents=True, exist_ok=True)
        for p in out_dir.iterdir():
            if p.name == "book.md":
                continue
            if p.is_file():
                shutil.copy2(p, dest / p.name)
            elif p.is_dir():
                shutil.copytree(p, dest / p.name)
        subprocess.run(["git", "-C", str(tmp), "add", "-A"], check=True, capture_output=True)
        subprocess.run(
            [
                "git", "-C", str(tmp),
                "-c", f"user.name={COMM_NAME}",
                "-c", f"user.email={COMM_EMAIL}",
                "commit", "-m", f"Sync {lang} alignment with normalized canonical source",
            ],
            check=True, capture_output=True,
        )
        subprocess.run(
            ["git", "-C", str(repo), "branch", "-f", f"lang/{lang}", tmp_br],
            check=True, capture_output=True,
        )
    finally:
        subprocess.run(
            ["git", "-C", str(repo), "worktree", "remove", "--force", str(tmp)],
            check=False, capture_output=True,
        )
        subprocess.run(
            ["git", "-C", str(repo), "branch", "-D", tmp_br],
            check=False, capture_output=True,
        )
        shutil.rmtree(tmp, ignore_errors=True)
        # Clean temporary working-tree dir for branch language
        shutil.rmtree(out_dir, ignore_errors=True)


def _render_source_md(book: dict) -> str:
    """Render canonical source markdown mirror safely even without source_ref."""
    src_files = ", ".join(book.get("source_files") or [])
    lines = [f"<!-- slug: {book['slug']}  lang: {book['language']} -->"]
    if src_files:
        lines.append(f"<!-- source: {src_files} -->")
    lines.append("")
    for ch in book["chapters"]:
        if ch.get("title"):
            level = min(2 + ch.get("depth", 0), 6)
            lines.append(f"{'#' * level} {ch['title']}")
            if ch.get("source_ref"):
                lines.append(f"<!-- source_ref: {ch['source_ref']} -->")
            lines.append("")
        for blk in ch["blocks"]:
            t = blk["type"]
            if t == "page":
                lines.append(f"<!-- page:{blk['n']} -->")
            elif t == "h":
                lines.append("")
                lines.append(f"{'#' * min(2 + blk.get('level', 4) - 1, 6)} {blk['text']}")
                lines.append("")
            elif t == "hr":
                lines.append("")
                lines.append("---")
                lines.append("")
            elif t == "image":
                lines.append(f"![{blk.get('alt', '')}]({blk.get('src') or ''})")
                lines.append("")
            elif t == "p":
                txt = blk.get("text", "")
                if txt:
                    lines.append(txt)
                    lines.append("")
                for fn in blk.get("footnotes", []):
                    lines.append(f"> [^{fn['ref']}] {fn['text']}")
                    lines.append("")
    return "\n".join(lines)


def _update_fingerprint(repo: Path, new_fp: str) -> None:
    yml = repo / "book.yml"
    txt = yml.read_text(encoding="utf-8")
    if re.search(r'^canonical_fingerprint:\s*"?[^"\n]+"?', txt, re.M):
        txt = re.sub(
            r'^canonical_fingerprint:\s*"?[^"\n]+"?',
            f'canonical_fingerprint: "{new_fp}"',
            txt,
            count=1,
            flags=re.M,
        )
        yml.write_text(txt, encoding="utf-8")


def process_repo(repo: Path, *, apply: bool, show_samples: bool) -> dict:
    slug = repo.name
    src_path = repo / "content" / "fa" / "book.json"
    if not src_path.exists():
        return {"slug": slug, "skipped": True}

    book = json.loads(src_path.read_text(encoding="utf-8"))
    stats: Counter = Counter()
    samples: list[tuple[str, str, str]] = []
    old_to_new: dict[int, int] = {}
    dropped_gis: set[int] = set()
    hr_gis: set[int] = set()
    changed_text = False
    structural_change = False

    old_gi = 0
    new_gi = 0
    for ci, ch in enumerate(book.get("chapters", [])):
        t_old = ch.get("title", "")
        t_new = normalize_str(t_old, stats)
        if t_new != t_old:
            changed_text = True
            if len(samples) < 6:
                samples.append((f"ch{ci}.title", t_old, t_new))
            ch["title"] = t_new

        new_blocks: list[dict] = []
        for bi, blk in enumerate(ch.get("blocks", [])):
            btype = blk.get("type")
            btext = blk.get("text", "")
            bfns = blk.get("footnotes") or []

            # Case A: kashida-only divider p block (no footnotes) -> convert to hr in-place
            if btype == "p" and not bfns and "\u0640" in btext and KASHIDA_ONLY_RE.match(btext):
                stats["kashida_only_to_hr"] += 1
                hr_gis.add(old_gi)
                old_to_new[old_gi] = new_gi
                structural_change = True
                changed_text = True
                if len(samples) < 10:
                    samples.append((f"ch{ci}.b{bi}[hr]", btext, "<hr>"))
                new_blocks.append({"type": "hr"})
                old_gi += 1
                new_gi += 1
                continue

            # Case B: lone Arabic diacritic-only garbage p block (no footnotes) -> drop
            if btype == "p" and not bfns and btext and DIACRITIC_ONLY_RE.match(btext):
                stats["diacritic_only_dropped"] += 1
                dropped_gis.add(old_gi)
                structural_change = True
                changed_text = True
                if len(samples) < 10:
                    samples.append((f"ch{ci}.b{bi}[drop]", repr(btext), "<deleted>"))
                old_gi += 1
                continue

            # Regular block text normalization
            if isinstance(btext, str) and btext:
                bnew = normalize_str(btext, stats)
                if bnew != btext:
                    changed_text = True
                    if len(samples) < 8:
                        samples.append((f"ch{ci}.b{bi}", btext[:140], bnew[:140]))
                    blk["text"] = bnew

            # Footnote text normalization
            for fi, fn in enumerate(bfns):
                ft = fn.get("text", "")
                if isinstance(ft, str) and ft:
                    fnew = normalize_str(ft, stats)
                    if fnew != ft:
                        changed_text = True
                        if len(samples) < 8:
                            samples.append((f"ch{ci}.b{bi}.fn{fi}", ft[:140], fnew[:140]))
                        fn["text"] = fnew

            old_to_new[old_gi] = new_gi
            new_blocks.append(blk)
            old_gi += 1
            new_gi += 1

        ch["blocks"] = new_blocks

    res = {
        "slug": slug,
        "changed": changed_text,
        "structural": structural_change,
        "dropped_gis": sorted(dropped_gis),
        "hr_gis": sorted(hr_gis),
        "stats": dict(sorted(stats.items())),
        "samples": samples,
    }

    if not changed_text or not apply:
        return res

    # Safety assertion BEFORE mutating anything: no dropped_gis may carry a non-empty translation
    en_seg_path = repo / "content" / "en" / "segments.json"
    ur_seg_path = repo / "content" / "ur" / "segments.json"
    lbrs = lang_branch.lang_branches(repo)
    if dropped_gis:
        check_sources: list[tuple[str, dict]] = []
        if en_seg_path.exists():
            check_sources.append(("en", json.loads(en_seg_path.read_text(encoding="utf-8"))))
        if ur_seg_path.exists():
            check_sources.append(("ur(wt)", json.loads(ur_seg_path.read_text(encoding="utf-8"))))
        for l in lbrs:
            check_sources.append((f"lang/{l}", _load_target_segments_from_branch(repo, l)))
        for label, segs_raw in check_sources:
            for dgi in dropped_gis:
                val = segs_raw.get(str(dgi))
                if val and isinstance(val, dict) and str(val.get("t", "")).strip():
                    raise RuntimeError(
                        f"{slug}: dropped gi={dgi} has non-empty translation in {label}: {val!r}"
                    )

    # Write canonical content/fa/book.json + content/fa/book.md
    bookio.save_book(repo, "fa", book)
    (repo / "content" / "fa" / "book.md").write_text(
        _render_source_md(book), encoding="utf-8"
    )
    new_fp = bookio.fingerprint(repo, "fa")
    _update_fingerprint(repo, new_fp)
    res["new_fp"] = new_fp

    # Sync alignment for any structural change (or re-verify existing targets)
    if structural_change:
        if en_seg_path.exists():
            raw_en = json.loads(en_seg_path.read_text(encoding="utf-8"))
            remapped_en = _remap_segments_dict(raw_en, old_to_new, dropped_gis, hr_gis)
            en_seg_path.write_text(
                json.dumps(remapped_en, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            int_en = {int(k): v for k, v in remapped_en.items() if k.isdigit()}
            tgt_en = T.assemble(book, int_en, "en")
            probs = T.verify_alignment(book, tgt_en)
            if probs:
                raise RuntimeError(f"{slug}/en alignment failed: {probs[:5]}")
            bookio.save_book(repo, "en", tgt_en)
            (repo / "content" / "en" / "book.md").write_text(
                T.render_markdown(tgt_en), encoding="utf-8"
            )

        # Untracked working-tree partial segments (e.g. zarurat content/ur/)
        if ur_seg_path.exists() and "ur" not in lbrs:
            raw_ur = json.loads(ur_seg_path.read_text(encoding="utf-8"))
            remapped_ur = _remap_segments_dict(raw_ur, old_to_new, dropped_gis, hr_gis)
            ur_seg_path.write_text(
                json.dumps(remapped_ur, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            # Validate every remapped block key points to a valid translatable fa block
            total_fa_blocks = sum(len(c["blocks"]) for c in book["chapters"])
            flat_fa = [b for c in book["chapters"] for b in c["blocks"]]
            for k in remapped_ur:
                gi = int(k)
                if gi >= T.TITLE_BOOK_GI:
                    continue
                if gi < 0 or gi >= total_fa_blocks:
                    raise RuntimeError(f"{slug}/ur remapped gi={gi} out of range ({total_fa_blocks})")
                if not T.is_translatable(flat_fa[gi]):
                    raise RuntimeError(f"{slug}/ur remapped gi={gi} not translatable: {flat_fa[gi]}")
            res["ur_remapped_count"] = len(remapped_ur)

        # Sync all lang/* orphan branches
        for l in lbrs:
            raw_l = _load_target_segments_from_branch(repo, l)
            remapped_l = _remap_segments_dict(raw_l, old_to_new, dropped_gis, hr_gis)
            int_l = {int(k): v for k, v in remapped_l.items() if k.isdigit()}
            tgt_l = T.assemble(book, int_l, l)
            probs = T.verify_alignment(book, tgt_l)
            if probs:
                raise RuntimeError(f"{slug}/lang/{l} alignment failed: {probs[:5]}")
            _write_branch_lang(repo, l, tgt_l, remapped_l)
            res.setdefault("synced_branches", []).append(l)

    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--slug", action="append", help="Specific book slug(s)")
    ap.add_argument("--all-tarid", action="store_true")
    ap.add_argument("--include-independent", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--samples", action="store_true")
    a = ap.parse_args()

    if a.apply and a.dry_run:
        ap.error("Specify only one of --apply or --dry-run")
    apply = bool(a.apply)

    raw = yaml.safe_load((ORG / "books.yml").read_text(encoding="utf-8"))
    items = raw["books"] if isinstance(raw, dict) and "books" in raw else raw

    slugs: list[str] = []
    if a.slug:
        slugs.extend(a.slug)
    if a.all_tarid:
        slugs.extend(b["slug"] for b in items if b.get("origin") == "Tarid")
    if a.include_independent:
        slugs.extend(b["slug"] for b in items if b.get("origin") == "Independent")
    # deduplicate preserving order
    seen = set()
    uniq = []
    for s in slugs:
        if s not in seen:
            seen.add(s)
            uniq.append(s)
    if not uniq:
        ap.error("No repos selected")

    mode = "APPLY" if apply else "DRY-RUN"
    print(f"=== normalize_source_text ({mode}) on {len(uniq)} repos ===")
    totals: Counter = Counter()
    changed_slugs: list[str] = []
    for slug in uniq:
        res = process_repo(BOOKS_ROOT / slug, apply=apply, show_samples=a.samples)
        if res.get("skipped"):
            print(f"  {slug}: SKIPPED")
            continue
        if not res["changed"]:
            print(f"  {slug}: CLEAN (0 changes)")
            continue
        changed_slugs.append(slug)
        for k, v in res["stats"].items():
            totals[k] += v
        extra = ""
        if res.get("hr_gis"):
            extra += f" hr_gis={res['hr_gis']}"
        if res.get("dropped_gis"):
            extra += f" dropped_gis={len(res['dropped_gis'])}"
        if res.get("ur_remapped_count"):
            extra += f" ur_remapped={res['ur_remapped_count']}"
        if res.get("synced_branches"):
            extra += f" synced_branches={len(res['synced_branches'])}"
        print(f"  {slug}: {res['stats']}{extra}")
        if a.samples:
            for ctx, before, after in res["samples"]:
                print(f"    [{ctx}]\n      - {before}\n      + {after}")
    print(f"\nChanged repos: {len(changed_slugs)}/{len(uniq)} -> {changed_slugs}")
    print(f"Totals: {dict(sorted(totals.items()))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
