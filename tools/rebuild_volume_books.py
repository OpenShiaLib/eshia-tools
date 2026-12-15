#!/usr/bin/env python3
"""Rebuild the volume ZIP deliverables for every multi-volume book.

The ten multi-volume works ship as a ZIP with one EPUB+PDF per volume
(AGENTS.md rules 12-13), so the single-file PDF rebuild pass never touched
them. Their text changed too (preprocess) and the PDF builder changed
(endnotes/TOC/links), so each volume has to be rebuilt and the ZIP replaced
on the release.

tools/build_volumes.py --force bypasses the "already published" skip.

Progress in <org>/.volumes_rebuild_done and logs in
<org>/.volumes_rebuild_logs/ (gitignored) so a restart resumes per book.

  python3 tools/rebuild_volume_books.py --dry-run
  python3 tools/rebuild_volume_books.py --only al-kafi
  python3 tools/rebuild_volume_books.py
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
STATE = ORG / ".volumes_rebuild_done"
LOGS = ORG / ".volumes_rebuild_logs"


def load_state() -> set[str]:
    if STATE.exists():
        return {l.strip() for l in STATE.read_text().splitlines() if l.strip()}
    return set()


def save_state(done: set[str]) -> None:
    STATE.write_text("\n".join(sorted(done)) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only")
    a = ap.parse_args()

    done = load_state()
    repos = sorted(p for p in BOOKS.iterdir()
                   if p.is_dir() and (p / "book.yml").exists())
    vol = [r for r in repos if list((r / "release").glob("*-volumes.zip"))]
    queue = [r for r in vol if r.name not in done]
    if a.only:
        queue = [r for r in queue if r.name == a.only]

    print(f"  {len(vol)} multi-volume books: {len(vol)-len(queue)} done, "
          f"{len(queue)} to rebuild")
    if a.dry_run:
        for r in queue:
            zips = list((r / "release").glob("*-volumes.zip"))
            print(f"    {r.name:34} old zip: {zips[0].name if zips else '?'}")
        return 0

    LOGS.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    t_all = time.time()
    env = dict(os.environ)
    env["GH_CONFIG_DIR"] = str(ORG / ".gh")
    for i, repo in enumerate(queue, 1):
        t0 = time.time()
        log_path = LOGS / f"{repo.name}.log"
        print(f"[{i}/{len(queue)}] {repo.name} ...", end=" ", flush=True)
        ok = False
        out = ""
        try:
            p = subprocess.run(
                [sys.executable, str(TOOLS / "build_volumes.py"),
                 "--repo", str(repo), "--force"],
                capture_output=True, text=True, timeout=21600, env=env)
            out = (p.stdout or "") + (p.stderr or "")
            ok = (p.returncode == 0 and "UPLOAD_FAILED" not in out)
        except subprocess.TimeoutExpired as exc:
            out = f"timeout after {exc.timeout}s\n"
        log_path.write_text(out, encoding="utf-8")
        dt = time.time() - t0
        if ok:
            done.add(repo.name)
            save_state(done)
            print(f"OK ({dt/3600:.1f}h)")
        else:
            failures.append(repo.name)
            tail = [l for l in out.strip().splitlines()[-3:]]
            print(f"FAIL ({dt/60:.0f}m)")
            print("    " + "\n    ".join(tail))
    print(f"\n  rebuilt {len(queue)-len(failures)}/{len(queue)} in "
          f"{(time.time()-t_all)/3600:.1f}h; failures: {failures or 'none'}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
