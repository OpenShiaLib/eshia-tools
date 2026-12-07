#!/usr/bin/env python3
"""Shard oversized books so they fit GitHub — without Git LFS.

LFS would consume the account's storage quota and make every clone heavier,
so large books are committed as `content/<lang>/parts/*.json` plus a light
`content/<lang>/manifest.json` instead. `tools/bookio.py` reads either shape,
so nothing downstream changes.

  python3 tools/shard_book.py --repo <r> --dry-run     # report only
  python3 tools/shard_book.py --repo <r>               # convert one book
  python3 tools/shard_book.py --repo <r> --all         # every language
  python3 tools/shard_book.py --all-repos              # everything, report
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402

BOOKS_ROOT = Path("/home/seyal/Eshia-books")


def describe(repo: Path, lang: str) -> tuple[str, int, str]:
    """(shape, primary file size, detail)"""
    if bookio.is_sharded(repo, lang):
        files = bookio.book_files(repo, lang)
        return ("sharded", sum(f.stat().st_size for f in files),
                f"{len(files) - 1} parts")
    p = bookio.book_path(repo, lang)
    return ("single", p.stat().st_size if p.exists() else 0, "book.json")


def process(repo: Path, lang: str, dry: bool) -> str:
    shape, size, detail = describe(repo, lang)
    book = bookio.load_book(repo, lang)
    will_shard = size > bookio.SHARD_THRESHOLD

    if not will_shard and shape == "single":
        return f"  {lang}: {size/1048576:6.1f} MB  already single, skip"
    if not will_shard and shape == "sharded":
        if dry:
            return f"  {lang}: {size/1048576:6.1f} MB  sharded -> would re-merge"
        bookio.save_book(repo, lang, book)
        return f"  {lang}: re-merged into book.json"
    if dry:
        n = len(bookio._plan_parts(book.get("chapters") or []))
        return (f"  {lang}: {size/1048576:6.1f} MB  -> {n} parts "
                f"(~{size/n/1048576:.1f} MB each)")

    primary = bookio.save_book(repo, lang, book)
    files = bookio.book_files(repo, lang)
    largest = max(f.stat().st_size for f in files)
    return (f"  {lang}: {size/1048576:6.1f} MB -> "
            f"{sum(f.stat().st_size for f in files)/1048576:6.1f} MB "
            f"({len(files) - 1} parts, largest {largest/1048576:.1f} MB)  "
            f"[{primary.name}]")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", help="single repository under Eshia-books")
    ap.add_argument("--lang", help="limit to one language")
    ap.add_argument("--all", action="store_true",
                    help="every language in --repo")
    ap.add_argument("--all-repos", action="store_true",
                    help="every repository under Eshia-books")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    jobs: list[tuple[Path, str]] = []
    if a.all_repos:
        for r in sorted(p for p in BOOKS_ROOT.iterdir() if p.is_dir()):
            for lang in bookio.available_langs(r):
                jobs.append((r, lang))
    elif a.repo:
        r = Path(a.repo)
        langs = [a.lang] if a.lang else (
            bookio.available_langs(r) if a.all else bookio.available_langs(r))
        if not langs:
            print(f"no content in {r}")
            return 1
        jobs = [(r, l) for l in langs]
    else:
        ap.error("--repo or --all-repos required")

    over = 0
    for repo, lang in jobs:
        shape, size, _ = describe(repo, lang)
        if size > bookio.SHARD_THRESHOLD or shape == "sharded" or a.dry_run:
            print(f"{repo.name}:")
            print(process(repo, lang, a.dry_run))
            if size > bookio.SHARD_THRESHOLD:
                over += 1
        elif a.repo:
            print(f"{repo.name}:")
            print(process(repo, lang, a.dry_run))

    if a.dry_run:
        print(f"\n{over} book(s) over "
              f"{bookio.SHARD_THRESHOLD/1048576:.0f} MB would be sharded")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
