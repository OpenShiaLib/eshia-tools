#!/usr/bin/env python3
"""Rebuild the print PDF for every single-volume book, resumably.

After the endnotes/links/TOC change in build_pdf.py, every PDF is stale
until it is rebuilt. Multi-volume books are skipped: AGENTS.md rule 13 says
they never get a single-file PDF (they ship as a ZIP of per-volume files).

Progress is kept in <org>/.pdf_rebuild_done (gitignored), one slug per
line, so a server restart picks up where it stopped instead of redoing the
whole queue.

  python3 tools/rebuild_book_pdfs.py --dry-run
  python3 tools/rebuild_book_pdfs.py --only al-luhuf
  python3 tools/rebuild_book_pdfs.py
"""
from __future__ import annotations

import argparse
import pathlib
import subprocess
import sys
import time

ORG = pathlib.Path("/home/seyal/Eshia")
BOOKS = pathlib.Path("/home/seyal/Eshia-books")
STATE = ORG / ".pdf_rebuild_done"
LOGS = ORG / ".pdf_rebuild_logs"
TOOLS = ORG / "tools"

# already rebuilt while verifying the endnote/TOC change
ALREADY = {"nahj-al-balagha", "ayn-al-hayat", "masar-al-shia"}


def load_state() -> set[str]:
    if STATE.exists():
        return {l.strip() for l in STATE.read_text().splitlines() if l.strip()}
    return set()


def save_state(done: set[str]) -> None:
    STATE.write_text("\n".join(sorted(done)) + "\n")


def lang_of(repo: pathlib.Path) -> str:
    return "ar" if (repo / "content" / "ar").is_dir() else "fa"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only")
    a = ap.parse_args()

    done = load_state() | ALREADY
    repos = sorted(p for p in BOOKS.iterdir() if p.is_dir() and (p / "book.yml").exists())
    queue = []
    skipped_vol = []
    for r in repos:
        if r.name in done:
            continue
        if list((r / "release").glob("*-volumes.zip")):
            skipped_vol.append(r.name)
            continue
        queue.append(r)
    if a.only:
        queue = [q for q in queue if q.name == a.only]

    print(f"  {len(repos)} books: {len(done & {r.name for r in repos})} done, "
          f"{len(queue)} to build, {len(skipped_vol)} multi-volume skipped")
    if skipped_vol:
        print("  skipped (rule 13, ship as volumes): " + ", ".join(skipped_vol))
    if a.dry_run:
        for r in queue:
            print(f"    {r.name}")
        return 0

    LOGS.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    t_all = time.time()
    for i, repo in enumerate(queue, 1):
        t0 = time.time()
        lang = lang_of(repo)
        log = LOGS / f"{repo.name}.log"
        print(f"[{i}/{len(queue)}] {repo.name} ...", end=" ", flush=True)
        try:
            p = subprocess.run(
                [sys.executable, str(TOOLS / "build_pdf.py"),
                 "--repo", str(repo)],
                capture_output=True, text=True, timeout=7200)
            out = (p.stdout or "") + (p.stderr or "")
            ok = p.returncode == 0
        except subprocess.TimeoutExpired as exc:
            out = f"timeout: {exc}"
            ok = False
        log.write_text(out, encoding="utf-8")
        dt = time.time() - t0
        if ok:
            done.add(repo.name)
            save_state(done)
            print(f"OK ({dt:.0f}s)")
        else:
            failures.append(repo.name)
            print(f"FAIL ({dt:.0f}s)")
            print("    " + "\n    ".join(out.strip().splitlines()[-4:]))
    print(f"\n  built {len(queue)-len(failures)}/{len(queue)} in "
          f"{(time.time()-t_all)/3600:.1f}h; failures: {failures or 'none'}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
