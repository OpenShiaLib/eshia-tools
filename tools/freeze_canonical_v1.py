#!/usr/bin/env python3
"""Freeze content/<lang>/ as canonical-v1 across all 50 book repositories.

For each repository:
  * record source_frozen, canonical_baseline, frozen_at and the SHA-256
    canonical_fingerprint in book.yml;
  * commit that metadata as its own commit;
  * create the annotated tag `canonical-v1`;
  * push the commit and the tag (with retries for this flaky link).

Finally writes <org>/canonical-v1-manifest.json. The org repo's own commit
and tag are handled separately after reviewing/pushing the tooling changes.

Idempotent: a rerun preserves an already-matching freeze/tag and retries
only unfinished pushes.

  python3 tools/freeze_canonical_v1.py --dry-run
  python3 tools/freeze_canonical_v1.py --only nahj-al-balagha
  python3 tools/freeze_canonical_v1.py
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import subprocess
import sys
import time

TOOLS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import bookio  # noqa: E402

ORG = TOOLS.parent
BOOKS = pathlib.Path("/home/seyal/Eshia-books")
MANIFEST = ORG / "canonical-v1-manifest.json"
BASELINE = "canonical-v1"


def git(repo: pathlib.Path, args: list[str], timeout: int = 900
        ) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, timeout=timeout)


def load_book_metrics(repo: pathlib.Path, lang: str) -> dict:
    book = bookio.load_book(repo, lang)
    chapters = book.get("chapters") or []
    blocks = sum(len(c.get("blocks") or []) for c in chapters)
    footnotes = sum(len(c.get("footnotes") or []) for c in chapters)
    footnotes += sum(len(b.get("footnotes") or [])
                     for c in chapters for b in (c.get("blocks") or []))
    vols = {int(c.get("volume") or 1) for c in chapters if c.get("volume")}
    volumes = len(vols) if vols else int(bookio.book_yml_value(
        repo, "volume_count") or 1)
    return {"volumes": volumes, "chapters": len(chapters),
            "blocks": blocks, "footnotes": footnotes,
            "multi_volume": volumes > 1}


def set_metadata(text: str, fp: str, frozen_at: str) -> str:
    lines = text.splitlines()
    keys = ("source_frozen", "canonical_baseline", "frozen_at",
            "canonical_fingerprint")
    wanted = {
        "source_frozen": "true",
        "canonical_baseline": f'"{BASELINE}"',
        "frozen_at": f'"{frozen_at}"',
        "canonical_fingerprint": f'"{fp}"',
    }
    kept = [ln for ln in lines if ln.split(":", 1)[0].strip() not in keys
            or not ln.startswith(tuple(k + ":" for k in keys))]
    insert_at = next((i + 1 for i, ln in enumerate(kept)
                      if ln.startswith("status:")), len(kept))
    block = [f"{k}: {wanted[k]}" for k in keys]
    out = kept[:insert_at] + block + kept[insert_at:]
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def freeze_one(repo: pathlib.Path, dry: bool = False) -> tuple[dict, list[str]]:
    errors: list[str] = []
    slug = repo.name
    yml_path = repo / "book.yml"
    if not yml_path.exists():
        return {}, [f"{slug}: book.yml missing"]
    lang = bookio.book_yml_value(repo, "language") or "ar"
    fp = bookio.fingerprint(repo, lang)
    old_baseline = bookio.book_yml_value(repo, "canonical_baseline")
    old_fp = bookio.book_yml_value(repo, "canonical_fingerprint")
    old_frozen_at = bookio.book_yml_value(repo, "frozen_at")
    frozen_at = (old_frozen_at if old_baseline == BASELINE
                 and old_fp == fp and old_frozen_at
                 else dt.date.today().isoformat())
    old_text = yml_path.read_text(encoding="utf-8")
    new_text = set_metadata(old_text, fp, frozen_at)
    changed = new_text != old_text

    st = git(repo, ["status", "--porcelain"])
    if st.returncode != 0:
        return {}, [f"{slug}: git status failed: {st.stderr.strip()[:160]}"]
    dirty = [ln for ln in st.stdout.splitlines() if ln.strip()]
    unexpected = [ln for ln in dirty if not ln.endswith(" book.yml")]
    if unexpected:
        return {}, [f"{slug}: unexpected uncommitted changes: {unexpected[:3]}"]

    metrics = load_book_metrics(repo, lang)
    commit_sha = ""
    if dry:
        tag = git(repo, ["rev-parse", "-q", "--verify",
                         f"refs/tags/{BASELINE}^{{commit}}"])
        sha = git(repo, ["rev-parse", "HEAD"]).stdout.strip()
        tag_sha = tag.stdout.strip() if tag.returncode == 0 else ""
        if changed and not dirty:
            pass  # would commit
        return {"slug": slug, "language": lang, "commit_sha":
                tag_sha or sha, "tag": BASELINE, "fingerprint": fp,
                **metrics}, ([] if not changed or True else [])

    if changed:
        yml_path.write_text(new_text, encoding="utf-8")
        git(repo, ["add", "book.yml"])
        cm = git(repo, ["-c", "user.name=OpenShiaLib", "-c",
                        "user.email=365240642+OpenShiaLib@users.noreply.github.com",
                        "commit", "-q", "-m",
                        f"Freeze canonical-v1 source metadata "
                        f"(fingerprint {fp[:12]}…)"])
        if cm.returncode != 0:
            errors.append(f"{slug}: commit failed: {(cm.stderr or cm.stdout).strip()[:200]}")
            return {}, errors
    elif dirty:
        # book.yml was staged/modified identically? normalise
        pass

    head = git(repo, ["rev-parse", "HEAD"]).stdout.strip()
    tag_ref = git(repo, ["rev-parse", "-q", "--verify",
                         f"refs/tags/{BASELINE}^{{commit}}"])
    if tag_ref.returncode == 0:
        if tag_ref.stdout.strip() != head:
            errors.append(f"{slug}: existing tag {BASELINE} points "
                          f"{tag_ref.stdout.strip()[:12]}, expected {head[:12]}")
            return {}, errors
        tag_exists = True
    else:
        tag_exists = False
    if not tag_exists:
        tg = git(repo, ["tag", "-a", BASELINE, "-m",
                        f"canonical-v1: content/{lang}/ frozen as the "
                        f"authoritative canonical source "
                        f"(fingerprint {fp})"])
        if tg.returncode != 0:
            errors.append(f"{slug}: tag failed: {(tg.stderr or tg.stdout).strip()[:200]}")
            return {}, errors

    # push commit + tag with retries (DNS/TLS drops are routine here)
    pushed = False
    last = ""
    for attempt in range(1, 9):
        p1 = git(repo, ["push", "-q"], timeout=1200)
        p2 = git(repo, ["push", "-q", "origin", BASELINE], timeout=1200)
        if p1.returncode == 0 and p2.returncode == 0:
            pushed = True
            break
        last = ((p1.stderr or p1.stdout).strip() + " | " +
                (p2.stderr or p2.stdout).strip())[:240]
        time.sleep(8 * attempt)
    if not pushed:
        errors.append(f"{slug}: push failed after retries: {last}")
        return {}, errors

    final = git(repo, ["status", "--porcelain"]).stdout.strip()
    if final:
        errors.append(f"{slug}: working tree not clean after freeze: {final[:120]}")
    return {"slug": slug, "language": lang, "commit_sha": head,
            "tag": BASELINE, "fingerprint": fp, **metrics}, errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only")
    ap.add_argument("--manifest-only", action="store_true")
    a = ap.parse_args()

    repos = sorted(p for p in BOOKS.iterdir()
                   if p.is_dir() and (p / "book.yml").exists())
    if a.only:
        repos = [p for p in repos if p.name == a.only]

    entries: list[dict] = []
    failures: list[str] = []
    if not a.manifest_only:
        for i, repo in enumerate(repos, 1):
            print(f"[{i}/{len(repos)}] {repo.name} ...", end=" ", flush=True)
            try:
                entry, errs = freeze_one(repo, dry=a.dry_run)
            except Exception as exc:                      # noqa: BLE001
                entry, errs = {}, [f"{repo.name}: {type(exc).__name__}: {exc}"]
            if errs:
                failures.append(repo.name)
                print("FAIL")
                for e in errs:
                    print(f"    {e}")
            else:
                entries.append(entry)
                print(f"OK tag={BASELINE} sha={entry['commit_sha'][:12]} "
                      f"fp={entry['fingerprint'][:12]}…")
        if failures:
            print(f"\n  failures: {', '.join(failures)}")
            return 1
        if a.dry_run:
            print(f"\n  dry-run: {len(entries)} books would be frozen")
            return 0
    else:
        for repo in repos:
            lang = bookio.book_yml_value(repo, "language") or "ar"
            fp = bookio.book_yml_value(repo, "canonical_fingerprint") or ""
            tag_ref = git(repo, ["rev-parse", "-q", "--verify",
                                 f"refs/tags/{BASELINE}^{{commit}}"])
            if tag_ref.returncode != 0:
                failures.append(repo.name)
                continue
            entries.append({"slug": repo.name, "language": lang,
                            "commit_sha": tag_ref.stdout.strip(),
                            "tag": BASELINE, "fingerprint": fp,
                            **load_book_metrics(repo, lang)})
        if failures:
            print(f"  manifest: missing tags for {failures}")
            return 1

    keys = ("slug", "language", "commit_sha", "tag", "fingerprint",
            "volumes", "chapters", "blocks", "footnotes", "multi_volume")
    ordered = [{k: e[k] for k in keys} for e in entries]
    if a.only:
        print(f"\n  froze {ordered[0]['slug']} only; manifest not rewritten")
        return 0
    MANIFEST.write_text(json.dumps(ordered, ensure_ascii=False, indent=2)
                        + "\n", encoding="utf-8")
    print(f"\n  froze {len(ordered)} books; manifest -> {MANIFEST}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
