#!/usr/bin/env python3
"""Rebuild the EPUB and republish EPUB+PDF for every single-volume book.

The print PDFs were rebuilt after the endnotes/TOC change; the EPUBs and the
release assets were still from the previous text. This pass closes the gap:
build_epub from the current content, then publish_exports (which uploads the
stable-named EPUB and PDF to the rolling latest-exports release).

Multi-volume books are left alone: their deliverable is the per-volume ZIP
built by tools/build_volumes.py.

Progress stays in <org>/.release_refresh_done and logs in
<org>/.release_refresh_logs/, both gitignored, so a server restart resumes.

  python3 tools/refresh_nonvolume_releases.py --dry-run
  python3 tools/refresh_nonvolume_releases.py --only al-luhuf
  python3 tools/refresh_nonvolume_releases.py
"""
from __future__ import annotations

import argparse
import os
import pathlib
import subprocess
import sys
import time

ORG = pathlib.Path("/home/seyal/Eshia")
BOOKS = pathlib.Path("/home/seyal/Eshia-books")
TOOLS = ORG / "tools"
STATE = ORG / ".release_refresh_done"
LOGS = ORG / ".release_refresh_logs"

# already verified manually (build_epub + publish_exports run by hand)
ALREADY = {"al-luhuf"}


def load_state() -> set[str]:
    if STATE.exists():
        return {l.strip() for l in STATE.read_text().splitlines() if l.strip()}
    return set()


def save_state(done: set[str]) -> None:
    STATE.write_text("\n".join(sorted(done)) + "\n")


def env() -> dict:
    e = dict(os.environ)
    e["GH_CONFIG_DIR"] = str(ORG / ".gh")
    return e


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only")
    a = ap.parse_args()

    done = load_state() | ALREADY
    repos = sorted(p for p in BOOKS.iterdir()
                   if p.is_dir() and (p / "book.yml").exists())
    vol = {r.name for r in repos if list((r / "release").glob("*-volumes.zip"))}
    queue = [r for r in repos if r.name not in vol and r.name not in done]
    if a.only:
        queue = [r for r in queue if r.name == a.only]

    print(f"  {len(repos)} books: {len(done & {r.name for r in repos})} done, "
          f"{len(queue)} to refresh, {len(vol)} multi-volume untouched")
    if a.dry_run:
        for r in queue:
            print(f"    {r.name}")
        return 0

    LOGS.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    t_all = time.time()
    for i, repo in enumerate(queue, 1):
        t0 = time.time()
        log_path = LOGS / f"{repo.name}.log"
        print(f"[{i}/{len(queue)}] {repo.name} ...", end=" ", flush=True)
        log = []

        # 1) EPUB from the current content
        try:
            p = subprocess.run(
                [sys.executable, str(TOOLS / "build_epub.py"),
                 "--repo", str(repo)],
                capture_output=True, text=True, timeout=1800)
            log.append((p.stdout or "") + (p.stderr or ""))
            ok = p.returncode == 0
        except subprocess.TimeoutExpired:
            log.append("build_epub timeout\n")
            ok = False
        if not ok:
            log_path.write_text("\n".join(log), encoding="utf-8")
            failures.append(repo.name)
            print("BUILD-EPUB FAILED")
            continue

        # 2) upload EPUB + PDF, with retries for the flaky link
        ok = False
        for attempt in range(1, 5):
            try:
                p = subprocess.run(
                    [sys.executable, str(TOOLS / "publish_exports.py"),
                     "--repo", str(repo)],
                    capture_output=True, text=True, timeout=1800, env=env())
                log.append((p.stdout or "") + (p.stderr or ""))
                if p.returncode == 0:
                    ok = True
                    break
            except subprocess.TimeoutExpired:
                log.append(f"publish attempt {attempt}: timeout\n")
            time.sleep(10 * attempt)

        log_path.write_text("\n".join(log), encoding="utf-8")
        dt = time.time() - t0
        if ok:
            done.add(repo.name)
            save_state(done)
            print(f"OK ({dt:.0f}s)")
        else:
            failures.append(repo.name)
            print(f"PUBLISH FAILED ({dt:.0f}s)")

    print(f"\n  refreshed {len(queue)-len(failures)}/{len(queue)} in "
          f"{(time.time()-t_all)/3600:.1f}h; failures: {failures or 'none'}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
