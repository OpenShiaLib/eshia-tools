#!/usr/bin/env python3
"""Layer 3 supervisor triage tool: extract titles + high-risk segments, apply validated repairs.

Usage:
  python3 tools/supervisor_triage.py extract --repo /path/to/book --out /path/to/packet.json
  python3 tools/supervisor_triage.py apply   --repo /path/to/book --repairs /path/to/repairs.json
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bookio  # noqa: E402
import translate as T  # noqa: E402
from glossary import load_merged  # noqa: E402

SRC_LANG = "fa"
ORPHAN_LANGS = ["ar", "ur", "fr", "es", "pt", "ru", "zh", "hi", "ja", "id"]
TARGET_LANGS = ["en"] + ORPHAN_LANGS

AR_RE = re.compile(r"[\u0600-\u06FF]")
FA_ONLY_LETTERS_RE = re.compile(r"[پچژگ]")
FA_PROSE_WORDS_RE = re.compile(
    r"(?:پیرامون|انتشارات|می‌باشد|نمی‌باشد|می‌شود|می‌کند|تابستان|زمستان|پاییز|تألیف)"
)
LATIN_WORD_RE = re.compile(r"[A-Za-z]{4,}")
LATIN_CODES = {"bp", "isbn", "pdf", "epub", "doi"}


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {(p.stderr or p.stdout).strip()[:400]}")
    return p


def _load_target_segs(repo: Path, lang: str) -> dict[int, dict]:
    if lang == "en":
        raw = json.loads((repo / "content" / "en" / "segments.json").read_text(encoding="utf-8"))
    else:
        txt = _git(repo, "show", f"lang/{lang}:content/{lang}/segments.json").stdout
        raw = json.loads(txt)
    return {int(k): v for k, v in raw.items()}


def _chapter_title_key(src_book: dict, ci: int) -> int:
    ch = src_book["chapters"][ci]
    title = ch.get("title", "")
    for bi, sb in enumerate(ch.get("blocks") or []):
        if sb.get("type") == "h" and sb.get("text") == title:
            return T.gi_of(src_book, ci, bi)
    return T.TITLE_CH_BASE + ci


def _src_map(src_book: dict) -> tuple[dict[int, dict], dict[int, str]]:
    """Return (gi -> src_blk, gi -> ch_id) including book & chapter title synthetic slots."""
    smap: dict[int, dict] = {}
    cmap: dict[int, str] = {}
    bt = (src_book.get("title") or "").strip()
    if bt:
        smap[T.TITLE_BOOK_GI] = {"type": "h", "text": bt, "footnotes": []}
        cmap[T.TITLE_BOOK_GI] = "BOOK_TITLE"
    for ci, ch in enumerate(src_book["chapters"]):
        cid = ch.get("id", f"ch-{ci+1:03d}")
        for bi, blk in enumerate(ch.get("blocks") or []):
            gi = T.gi_of(src_book, ci, bi)
            smap[gi] = blk
            cmap[gi] = cid
        ct = (ch.get("title") or "").strip()
        tkey = _chapter_title_key(src_book, ci)
        if ct and tkey not in smap:
            smap[tkey] = {"type": "h", "text": ct, "footnotes": []}
            cmap[tkey] = cid
    return smap, cmap


def _reasons(src_blk: dict, seg: dict, lang: str, terms: list[dict]) -> list[str]:
    reasons: list[str] = []
    st = src_blk.get("text") or ""
    tt = str(seg.get("t") or "")
    fns = seg.get("f") or []

    for p in T.qa_segment(src_blk, seg, lang, terms):
        reasons.append(f"qa: {p}")

    if lang in T.NON_ARABIC_SCRIPT:
        ar = len(AR_RE.findall(tt))
        if ar >= 3:
            reasons.append(f"ar_leak_body:{ar}")
        for fn in fns:
            far = len(AR_RE.findall(str(fn.get("t") or "")))
            if far >= 3:
                reasons.append(f"ar_leak_fn_{fn.get('r')}:{far}")

    if lang == "ar":
        if FA_ONLY_LETTERS_RE.search(tt):
            reasons.append("fa_letter_body")
        m = FA_PROSE_WORDS_RE.findall(tt)
        if m:
            reasons.append(f"fa_word_body:{','.join(sorted(set(m))[:3])}")
        for fn in fns:
            ft = str(fn.get("t") or "")
            if FA_ONLY_LETTERS_RE.search(ft):
                reasons.append(f"fa_letter_fn_{fn.get('r')}")
            fm = FA_PROSE_WORDS_RE.findall(ft)
            if fm:
                reasons.append(f"fa_word_fn_{fn.get('r')}:{','.join(sorted(set(fm))[:3])}")

    if lang in T.NON_LATIN_TARGET:
        allowed = {w.lower() for w in LATIN_WORD_RE.findall(st)} | LATIN_CODES
        leaks = sorted({w for w in LATIN_WORD_RE.findall(tt) if w.lower() not in allowed})
        if leaks:
            reasons.append(f"latin_leak_body:{leaks[:4]}")
        for sfn, fn in zip(src_blk.get("footnotes") or [], fns):
            sa = str(sfn.get("text") or "")
            sb = str(fn.get("t") or "")
            fallow = {w.lower() for w in LATIN_WORD_RE.findall(sa)} | LATIN_CODES
            fleaks = sorted({w for w in LATIN_WORD_RE.findall(sb) if w.lower() not in fallow})
            if fleaks:
                reasons.append(f"latin_leak_fn_{fn.get('r')}:{fleaks[:4]}")

    if len(st.strip()) >= 50 and len(tt.strip()) > 0:
        ratio = len(tt.strip()) / len(st.strip())
        if ratio < 0.35 or ratio > 2.8:
            reasons.append(f"len_ratio:{ratio:.2f}")

    return reasons


def cmd_extract(repo: Path, out_path: Path) -> int:
    src_book = bookio.load_book(repo, SRC_LANG)
    terms, _, _ = load_merged(repo)
    smap, cmap = _src_map(src_book)

    packet = {
        "repo": str(repo),
        "slug": src_book["slug"],
        "src_title": src_book.get("title", ""),
        "chapters": len(src_book["chapters"]),
        "titles": {},
        "flagged": {},
        "audit_sample": {},
        "counts": {},
    }

    for lang in TARGET_LANGS:
        segs = _load_target_segs(repo, lang)
        # 1. All book & chapter titles
        title_items = []
        title_keys_seen: set[int] = set()
        if (src_book.get("title") or "").strip():
            gi = T.TITLE_BOOK_GI
            title_keys_seen.add(gi)
            tr = segs.get(gi, {"t": "", "f": []})
            title_items.append({
                "gi": gi,
                "ch_id": "BOOK_TITLE",
                "src_t": src_book["title"],
                "tgt_t": tr.get("t", ""),
            })
        for ci, ch in enumerate(src_book["chapters"]):
            ct = (ch.get("title") or "").strip()
            if not ct:
                continue
            gi = _chapter_title_key(src_book, ci)
            if gi in title_keys_seen:
                continue
            title_keys_seen.add(gi)
            tr = segs.get(gi, {"t": "", "f": []})
            title_items.append({
                "gi": gi,
                "ch_id": ch.get("id", f"ch-{ci+1:03d}"),
                "src_t": ct,
                "tgt_t": tr.get("t", ""),
            })

        # 2. High-risk flagged blocks (plus deterministic 1% stratified audit sample)
        flagged_items = []
        eligible_for_sample = []
        for gi in sorted(smap):
            if gi in title_keys_seen:
                continue
            sblk = smap[gi]
            if not T.is_translatable(sblk):
                continue
            seg = segs.get(gi)
            if seg is None:
                flagged_items.append({
                    "gi": gi,
                    "ch_id": cmap.get(gi, ""),
                    "reasons": ["MISSING_SEG"],
                    "src_t": sblk.get("text", ""),
                    "src_f": sblk.get("footnotes") or [],
                    "tgt_t": "",
                    "tgt_f": [],
                })
                continue
            rs = _reasons(sblk, seg, lang, terms)
            if rs:
                flagged_items.append({
                    "gi": gi,
                    "ch_id": cmap.get(gi, ""),
                    "reasons": rs,
                    "src_t": sblk.get("text", ""),
                    "src_f": sblk.get("footnotes") or [],
                    "tgt_t": seg.get("t", ""),
                    "tgt_f": seg.get("f") or [],
                })
            elif len((sblk.get("text") or "").strip()) >= 80:
                eligible_for_sample.append(gi)

        n_sample = min(15, max(3, len(eligible_for_sample) // 100)) if eligible_for_sample else 0
        sample_items = []
        if n_sample:
            step = max(1, len(eligible_for_sample) // n_sample)
            chosen = eligible_for_sample[::step][:n_sample]
            for gi in chosen:
                sblk = smap[gi]
                seg = segs[gi]
                sample_items.append({
                    "gi": gi,
                    "ch_id": cmap.get(gi, ""),
                    "src_t": sblk.get("text", ""),
                    "src_f": sblk.get("footnotes") or [],
                    "tgt_t": seg.get("t", ""),
                    "tgt_f": seg.get("f") or [],
                })

        packet["titles"][lang] = title_items
        packet["flagged"][lang] = flagged_items
        packet["audit_sample"][lang] = sample_items
        packet["counts"][lang] = {
            "titles": len(title_items),
            "flagged": len(flagged_items),
            "audit_sample": len(sample_items),
        }
        print(
            f"[triage/extract] {src_book['slug']}/{lang}: "
            f"titles={len(title_items)} flagged={len(flagged_items)} sample={len(sample_items)}",
            flush=True,
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(packet, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[triage/extract] wrote {out_path} ({out_path.stat().st_size} bytes)", flush=True)
    return 0


def _validate_patch(src_blk: dict, old_seg: dict | None, new_seg: dict, lang: str, terms: list[dict]) -> tuple[bool, str, dict]:
    if not isinstance(new_seg, dict) or not str(new_seg.get("t") or "").strip():
        return False, "empty target text", {}
    nt = T.normalize_number_separator(str(new_seg["t"]))
    nt = T.normalize_digit_script(nt, lang)
    if lang == "ar":
        nt = nt.replace("\u06cc", "\u064a").replace("\u06a9", "\u0643")
    if lang in ("ja", "zh", "id"):
        nt = T.normalize_fullwidth_markers(nt)

    src_fns = src_blk.get("footnotes") or []
    raw_fns = new_seg.get("f")
    if raw_fns is None:
        raw_fns = (old_seg.get("f") or []) if old_seg else []
    if not isinstance(raw_fns, list) or len(raw_fns) != len(src_fns):
        return False, f"footnote count mismatch {len(src_fns)} != {len(raw_fns) if isinstance(raw_fns, list) else 'nonlist'}", {}
    norm_fns = []
    for sf, nf in zip(src_fns, raw_fns):
        if not isinstance(nf, dict) or not str(nf.get("t") or "").strip():
            return False, "empty footnote text", {}
        sr = T.fold_digit_script(str(sf.get("ref") or "")).strip()
        nr = T.fold_digit_script(str(nf.get("r") if nf.get("r") is not None else sr)).strip()
        if sr != nr:
            return False, f"footnote ref mismatch {sr} != {nr}", {}
        ft = T.normalize_digit_script(str(nf["t"]), lang)
        if lang == "ar":
            ft = ft.replace("\u06cc", "\u064a").replace("\u06a9", "\u0643")
        if lang in ("ja", "zh", "id"):
            ft = T.normalize_fullwidth_markers(ft)
        norm_fns.append({"r": sr, "t": ft})

    candidate = {"t": nt, "f": norm_fns}
    st = src_blk.get("text") or ""
    if T.DIGIT_RE.findall(T.fold_digit_script(st)) != T.DIGIT_RE.findall(T.fold_digit_script(nt)):
        return False, f"digits changed: {T.DIGIT_RE.findall(T.fold_digit_script(st))} != {T.DIGIT_RE.findall(T.fold_digit_script(nt))}", {}
    if T.MARKER_RE.findall(T.fold_digit_script(st)) != T.MARKER_RE.findall(T.fold_digit_script(nt)):
        return False, f"markers changed: {T.MARKER_RE.findall(T.fold_digit_script(st))} != {T.MARKER_RE.findall(T.fold_digit_script(nt))}", {}

    for sf, nf in zip(src_fns, norm_fns):
        sa, sb = str(sf.get("text") or ""), nf["t"]
        if T.DIGIT_RE.findall(T.fold_digit_script(sa)) != T.DIGIT_RE.findall(T.fold_digit_script(sb)):
            return False, f"fn {nf['r']} digits changed", {}

    old_flags = len(T.qa_segment(src_blk, old_seg, lang, terms)) if old_seg else 99
    new_flags = len(T.qa_segment(src_blk, candidate, lang, terms))
    if new_flags > old_flags:
        return False, f"qa_segment regressed ({old_flags}->{new_flags}): {T.qa_segment(src_blk, candidate, lang, terms)}", {}
    return True, "ok", candidate


def cmd_apply(repo: Path, repairs_path: Path) -> int:
    src_book = bookio.load_book(repo, SRC_LANG)
    terms, _, _ = load_merged(repo)
    smap, _ = _src_map(src_book)

    doc = json.loads(repairs_path.read_text(encoding="utf-8"))
    repairs = doc.get("repairs") if isinstance(doc, dict) and "repairs" in doc else doc
    if not isinstance(repairs, dict):
        raise SystemExit("repairs JSON must be a dict mapping lang -> {gi: {t, f}}")

    total_acc = 0
    total_rej = 0
    updated_langs: list[str] = []

    for lang, items in repairs.items():
        if lang not in TARGET_LANGS or not isinstance(items, dict) or not items:
            continue
        segs = _load_target_segs(repo, lang)
        acc = 0
        rej = 0
        for gi_s, new_seg in items.items():
            try:
                gi = int(gi_s)
            except ValueError:
                print(f"  [reject] {lang}#{gi_s}: invalid gi", flush=True)
                rej += 1
                continue
            src_blk = smap.get(gi)
            if not src_blk:
                print(f"  [reject] {lang}#{gi}: unknown gi", flush=True)
                rej += 1
                continue
            old_seg = segs.get(gi)
            ok, msg, cleaned = _validate_patch(src_blk, old_seg, new_seg, lang, terms)
            if not ok:
                print(f"  [reject] {lang}#{gi}: {msg}", flush=True)
                rej += 1
                continue
            if old_seg and old_seg.get("t") == cleaned["t"] and (old_seg.get("f") or []) == cleaned["f"]:
                continue
            segs[gi] = cleaned
            acc += 1

        total_acc += acc
        total_rej += rej
        if acc == 0:
            print(f"[triage/apply] {src_book['slug']}/{lang}: 0 accepted ({rej} rejected)", flush=True)
            continue

        # Re-assemble and verify alignment before committing/updating orphan branch
        out_dir = repo / "content" / lang
        out_dir.mkdir(parents=True, exist_ok=True)
        seg_out = {str(k): v for k, v in sorted(segs.items())}
        (out_dir / "segments.json").write_text(json.dumps(seg_out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        tgt_book = T.assemble(src_book, segs, lang)
        align_probs = T.verify_alignment(src_book, tgt_book)
        if align_probs:
            if lang != "en":
                shutil.rmtree(out_dir, ignore_errors=True)
            raise RuntimeError(f"[{src_book['slug']}/{lang}] verify_alignment failed after repair: {align_probs[:5]}")
        (out_dir / "book.json").write_text(json.dumps(tgt_book, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        (out_dir / "book.md").write_text(T.render_markdown(tgt_book), encoding="utf-8")

        if lang == "en":
            _git(repo, "add", "content/en")
            _git(repo, "commit", "-m", f"Apply Helium supervisor triage repairs (en: {acc} items) [skip ci]")
        else:
            p = subprocess.run(
                [sys.executable, str(HERE / "lang_branch.py"), "create", "--repo", str(repo), "--lang", lang],
                capture_output=True, text=True,
            )
            if p.returncode != 0:
                raise RuntimeError(f"lang_branch create failed for {lang}: {(p.stderr or p.stdout)[-400:]}")
            if out_dir.exists():
                shutil.rmtree(out_dir, ignore_errors=True)
        updated_langs.append(lang)
        print(f"[triage/apply] {src_book['slug']}/{lang}: accepted={acc} rejected={rej}", flush=True)

    # Verify branch hygiene after all updates
    p = subprocess.run(
        [sys.executable, str(HERE / "lang_branch.py"), "verify", "--repo", str(repo)],
        capture_output=True, text=True,
    )
    if p.returncode != 0:
        raise RuntimeError(f"lang_branch verify failed: {(p.stderr or p.stdout)[-400:]}")
    on_disk = sorted(p.name for p in (repo / "content").iterdir() if p.is_dir())
    if on_disk != ["en", "fa"]:
        raise RuntimeError(f"unexpected content/ dirs on main: {on_disk}")
    print(f"[triage/apply] DONE: accepted={total_acc} rejected={total_rej} updated_langs={updated_langs}", flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_ex = sub.add_parser("extract")
    p_ex.add_argument("--repo", required=True)
    p_ex.add_argument("--out", required=True)
    p_ap = sub.add_parser("apply")
    p_ap.add_argument("--repo", required=True)
    p_ap.add_argument("--repairs", required=True)
    args = ap.parse_args()
    if args.cmd == "extract":
        return cmd_extract(Path(args.repo), Path(args.out))
    return cmd_apply(Path(args.repo), Path(args.repairs))


if __name__ == "__main__":
    raise SystemExit(main())
