#!/usr/bin/env python3
"""Apply upgraded Persian + translated TOC chapter titles across Tarid repos safely.

Never shifts any block or global index (`gi`); verifies `canonical_fingerprint`,
`qa_source.py` (0 blocking), `verify_alignment` (0 errors), and `lang_branch.py verify`.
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

ROOT = Path("/home/seyal/Eshia-books")
STASH_ROOT = Path("/home/seyal/.gemini/antigravity/brain/dc3bb888-c94b-4e3a-aeec-a4b285986739/scratch/zarurat_ur_stash")


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed in {repo.name}: {(p.stderr or p.stdout)[:400]}")
    return p


def _chapter_title_key(src_book: dict, ci: int) -> int:
    ch = src_book["chapters"][ci]
    title = ch.get("title", "")
    for bi, sb in enumerate(ch.get("blocks") or []):
        if sb.get("type") == "h" and sb.get("text") == title:
            return T.gi_of(src_book, ci, bi)
    return T.TITLE_CH_BASE + ci


def _update_book_yml_fp_and_tag(repo: Path, new_fp: str) -> None:
    p = repo / "book.yml"
    txt = p.read_text(encoding="utf-8")
    txt2, n = re.subn(
        r'^(canonical_fingerprint:\s*)"?[0-9a-f]+"?\s*$',
        rf'\1"{new_fp}"',
        txt,
        flags=re.M,
    )
    if n == 0:
        raise RuntimeError(f"{repo.name}: canonical_fingerprint line not found in book.yml")
    txt2 = re.sub(
        r'^(canonical_baseline:\s*)"?[^"\n]+"?\s*$',
        r'\1"canonical-v3"',
        txt2,
        flags=re.M,
    )
    p.write_text(txt2, encoding="utf-8")


def _render_fa_md(book: dict) -> str:
    lines = [f"# {book.get('title', book.get('slug', ''))}", ""]
    for ch in book.get("chapters", []):
        if ch.get("title"):
            lines += [f"## {ch['title']}", ""]
        for blk in ch.get("blocks", []):
            t = blk.get("type")
            if t == "h" and blk.get("text"):
                lines += [f"### {blk['text']}", ""]
            elif t == "p" and blk.get("text"):
                lines += [blk["text"], ""]
                for fn in blk.get("footnotes") or []:
                    lines += [f"> [^{fn.get('ref')}] {fn.get('text', '')}", ""]
    return "\n".join(lines)


def _lang_branches(repo: Path) -> list[str]:
    out = _git(repo, "branch", "--list", "lang/*", "--format=%(refname:short)").stdout
    return sorted(x.split("/", 1)[1] for x in out.split() if "/" in x)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fa-updates", required=True)
    ap.add_argument("--i18n-updates", nargs="*", default=[])
    args = ap.parse_args()

    fa_all: dict[str, dict[str, str]] = json.loads(Path(args.fa_updates).read_text(encoding="utf-8"))
    i18n_all: dict[str, dict[str, dict[str, str]]] = {}
    for p in args.i18n_updates:
        doc = json.loads(Path(p).read_text(encoding="utf-8"))
        for slug, lmap in doc.items():
            i18n_all.setdefault(slug, {}).update(lmap)

    for slug, fa_map in fa_all.items():
        if not fa_map:
            continue
        repo = ROOT / slug
        print(f"\n=== APPLY TOC: {slug} ({len(fa_map)} fa titles) ===", flush=True)

        # Safely stash zarurat's in-progress untracked content/ur/ before touching anything
        ur_stash_used = False
        if slug == "zarurat-marifat-imam" and (repo / "content" / "ur").exists():
            if STASH_ROOT.exists():
                shutil.rmtree(STASH_ROOT)
            shutil.move(str(repo / "content" / "ur"), str(STASH_ROOT))
            ur_stash_used = True
            print(f"  stashed content/ur -> {STASH_ROOT}", flush=True)

        # 1. Load original fa book, map title keys BEFORE changing titles (in case any h_match)
        src_old = bookio.load_book(repo, "fa")
        title_keys = {ci: _chapter_title_key(src_old, ci) for ci in range(len(src_old["chapters"]))}
        for ci_s, new_t in fa_map.items():
            ci = int(ci_s)
            ch = src_old["chapters"][ci]
            old_t = ch.get("title", "")
            ch["title"] = new_t.strip()
            # Only mirror to b0 if b0 literally duplicated the old chapter title as 'h'
            blks = ch.get("blocks") or []
            if blks and blks[0].get("type") == "h" and blks[0].get("text") == old_t:
                blks[0]["text"] = new_t.strip()

        # Write content/fa/book.json + book.md
        (repo / "content" / "fa" / "book.json").write_text(
            json.dumps(src_old, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
        (repo / "content" / "fa" / "book.md").write_text(_render_fa_md(src_old), encoding="utf-8")

        new_fp = bookio.fingerprint(repo, "fa")
        _update_book_yml_fp_and_tag(repo, new_fp)

        # Verify qa_source.py has 0 blocking issues
        pq = subprocess.run(
            [sys.executable, str(HERE / "qa_source.py"), "--repo", str(repo)],
            capture_output=True, text=True,
        )
        if pq.returncode != 0 or "blocking: none" not in pq.stdout:
            raise RuntimeError(f"{slug}: qa_source failed:\n{pq.stdout}\n{pq.stderr}")

        _git(repo, "add", "content/fa", "book.yml")
        st = _git(repo, "status", "--short", "content/fa", "book.yml").stdout.strip()
        if st:
            _git(repo, "commit", "-m", f"Upgrade Persian TOC chapter titles ({len(fa_map)} chapters) [skip ci]")
        _git(repo, "tag", "-f", "canonical-v3")
        print(f"  fa updated & tagged canonical-v3 (fp={new_fp[:12]}...)", flush=True)

        # Reload updated canonical source
        src_new = bookio.load_book(repo, "fa")
        book_i18n = i18n_all.get(slug, {})

        # 2. Update en on main if present
        if (repo / "content" / "en" / "segments.json").exists() and "en" in book_i18n:
            en_map = book_i18n["en"]
            seg_path = repo / "content" / "en" / "segments.json"
            segs = {int(k): v for k, v in json.loads(seg_path.read_text(encoding="utf-8")).items()}
            for ci_s, nt in en_map.items():
                ci = int(ci_s)
                tkey = title_keys[ci]
                segs[tkey] = {"t": nt.strip(), "f": []}
            seg_path.write_text(
                json.dumps({str(k): v for k, v in sorted(segs.items())}, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8",
            )
            tgt = T.assemble(src_new, segs, "en")
            probs = T.verify_alignment(src_new, tgt)
            if probs:
                raise RuntimeError(f"{slug}/en verify_alignment failed: {probs[:5]}")
            (repo / "content" / "en" / "book.json").write_text(
                json.dumps(tgt, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
            )
            (repo / "content" / "en" / "book.md").write_text(T.render_markdown(tgt), encoding="utf-8")
            _git(repo, "add", "content/en")
            if _git(repo, "status", "--short", "content/en").stdout.strip():
                _git(repo, "commit", "-m", f"Update English TOC chapter titles ({len(en_map)} chapters) [skip ci]")
            print(f"  en updated ({len(en_map)} titles, align=0)", flush=True)

        # 3. Update every existing orphan lang/* branch
        for lang in _lang_branches(repo):
            if lang not in book_i18n:
                continue
            lmap = book_i18n[lang]
            raw_segs = _git(repo, "show", f"lang/{lang}:content/{lang}/segments.json").stdout
            segs = {int(k): v for k, v in json.loads(raw_segs).items()}
            for ci_s, nt in lmap.items():
                ci = int(ci_s)
                tkey = title_keys[ci]
                nt_clean = T.normalize_digit_script(nt.strip(), lang)
                if lang == "ar":
                    nt_clean = nt_clean.replace("\u06cc", "\u064a").replace("\u06a9", "\u0643")
                segs[tkey] = {"t": nt_clean, "f": []}

            out_dir = repo / "content" / lang
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "segments.json").write_text(
                json.dumps({str(k): v for k, v in sorted(segs.items())}, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8",
            )
            tgt = T.assemble(src_new, segs, lang)
            probs = T.verify_alignment(src_new, tgt)
            if probs:
                shutil.rmtree(out_dir, ignore_errors=True)
                raise RuntimeError(f"{slug}/{lang} verify_alignment failed: {probs[:5]}")
            (out_dir / "book.json").write_text(
                json.dumps(tgt, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
            )
            (out_dir / "book.md").write_text(T.render_markdown(tgt), encoding="utf-8")

            pl = subprocess.run(
                [sys.executable, str(HERE / "lang_branch.py"), "create", "--repo", str(repo), "--lang", lang],
                capture_output=True, text=True,
            )
            if pl.returncode != 0:
                raise RuntimeError(f"{slug}/{lang} lang_branch create failed: {(pl.stderr or pl.stdout)[-400:]}")
            if out_dir.exists():
                shutil.rmtree(out_dir, ignore_errors=True)
            print(f"  lang/{lang} updated ({len(lmap)} titles, align=0)", flush=True)

        # Verify orphan branches if any exist
        if _lang_branches(repo):
            pv = subprocess.run(
                [sys.executable, str(HERE / "lang_branch.py"), "verify", "--repo", str(repo)],
                capture_output=True, text=True,
            )
            if pv.returncode != 0:
                raise RuntimeError(f"{slug}: lang_branch verify failed: {(pv.stderr or pv.stdout)[-400:]}")

        # 4. Patch stashed zarurat/ur segments.json inside STASH_ROOT (kept stashed during republish!)
        if ur_stash_used and "ur" in book_i18n:
            sp = STASH_ROOT / "segments.json"
            segs = {int(k): v for k, v in json.loads(sp.read_text(encoding="utf-8")).items()}
            for ci_s, nt in book_i18n["ur"].items():
                ci = int(ci_s)
                segs[title_keys[ci]] = {"t": nt.strip(), "f": []}
            sp.write_text(
                json.dumps({str(k): v for k, v in sorted(segs.items())}, ensure_ascii=False, indent=1) + "\n",
                encoding="utf-8",
            )
            print(f"  patched stashed zarurat/ur ({len(book_i18n['ur'])} titles; stays stashed until republish done)", flush=True)

    print("\nALL TOC TITLES APPLIED & VERIFIED!", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
