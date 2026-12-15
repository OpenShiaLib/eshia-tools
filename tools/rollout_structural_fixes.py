#!/usr/bin/env python3
"""Roll the structural fixes out to every book, one at a time, resumably.

For each repository, in order:

    extract_epub     -> anchor flush, lead-in placeholders, heading depth,
                        the widened print-page furniture regex
    clarify_refs     -> only when the book already has a clarify dictionary
                        (nothing is invented for a book that never had one)
    reflow           -> rejoin paragraphs cut by print-page breaks
    qa_source        -> must stay 0 blocking, or the book is rolled back
    build_pdf        -> arabic-preset-v1, BiDi, hierarchy, unified numerals
    build_epub
    build_site

Nothing is uploaded to a release — this pass only fixes the repositories.

Progress lives in <org>/.rollout.state (gitignored) so a server restart
picks up where it left off instead of redoing 49 books.

  python3 tools/rollout_structural_fixes.py --dry-run
  python3 tools/rollout_structural_fixes.py --only al-kafi
  python3 tools/rollout_structural_fixes.py
"""
from __future__ import annotations

import argparse
import os
import pathlib
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

ORG = pathlib.Path("/home/seyal/Eshia")
BOOKS = pathlib.Path("/home/seyal/Eshia-books")
STATE = ORG / ".rollout.state"
LOG = pathlib.Path("/tmp/opencode/rollout_structural.log")
# nahj-al-balagha is the book this pass was developed against
ALREADY = {"nahj-al-balagha"}


def sh(cmd: list[str], cwd: pathlib.Path | None = None, timeout: int = 7200
       ) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          timeout=timeout)


def run_tool(name: str, args: list[str]) -> tuple[bool, str]:
    t0 = time.time()
    p = sh([sys.executable, str(ORG / "tools" / name), *args])
    out = (p.stdout or "") + (p.stderr or "")
    ok = p.returncode == 0
    return ok, f"[{name}] {time.time()-t0:.0f}s rc={p.returncode}\n{out.strip()[-1200:]}"


def qa_clean(repo: pathlib.Path) -> tuple[bool, str]:
    ok, out = run_tool("qa_source.py", ["--repo", str(repo)])
    blocking = "blocking: none" in out or "Blocking (0)" in out
    return ok and blocking, out


def load_state() -> set[str]:
    if STATE.exists():
        return {l.strip() for l in STATE.read_text().splitlines() if l.strip()}
    return set()


def save_state(done: set[str]) -> None:
    STATE.write_text("\n".join(sorted(done)) + "\n")


def process(repo: pathlib.Path) -> tuple[bool, str]:
    slug = repo.name
    steps: list[str] = []

    ok, out = run_tool("extract_epub.py", ["--repo", str(repo)])
    steps.append(out)
    if not ok:
        return False, "extract failed\n" + out

    # only books that already carry a dictionary get the clarification pass
    if (repo / "content" / "clarify.dict.json").exists():
        ok, out = run_tool("clarify_refs.py", ["apply", "--repo", str(repo)])
        steps.append(out)
        if not ok:
            return False, "clarify failed\n" + out

    ok, out = run_tool("reflow.py", ["--repo", str(repo)])
    steps.append(out)
    if not ok:
        return False, "reflow failed\n" + out

    ok, out = qa_clean(repo)
    steps.append(out)
    if not ok:
        # never leave a book worse than we found it
        sh(["git", "-C", str(repo), "checkout", "--", "content/"])
        return False, "QA blocking — content rolled back\n" + out

    # A single-file PDF is not the deliverable for a multi-volume book:
    # those ship as a ZIP of per-volume files (AGENTS.md rule 12), so the
    # single file is never published and typesetting it costs hours for
    # nothing — mustadrik-al-wasail needed 6,629s and still timed out, and
    # bahar-al-anvar's 86M characters would take longer. The text, the EPUB
    # and the webbook still get fixed; the volume build is a separate pass
    # with build_volumes --no-upload when releases are due again.
    volumes = sorted((repo / "release").glob("*-volumes.zip"))
    if volumes:
        content_mb = sum(f.stat().st_size for f in (repo / "content").rglob("*")
                         if f.is_file()) / 1048576
        steps.append(f"[build_pdf] skipped: ships as {volumes[0].name} "
                     f"({content_mb:.0f} MB of content) — the single-file "
                     "PDF is not a published asset for this book")
        print("    (single-file PDF skipped: multi-volume book)", flush=True)
    else:
        ok, out = run_tool("build_pdf.py", ["--repo", str(repo)])
        steps.append(out)
        if not ok:
            return False, "build_pdf failed\n" + out

    ok, out = run_tool("build_epub.py", ["--repo", str(repo)])
    steps.append(out)
    if not ok:
        return False, "build_epub failed\n" + out

    return True, "\n\n".join(steps)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", help="a single repository slug")
    ap.add_argument("--skip-site", action="store_true",
                    help="skip the (slow) webbook rebuild")
    a = ap.parse_args()

    done = load_state() | ALREADY
    repos = sorted(p for p in BOOKS.iterdir() if p.is_dir())
    todo = [r for r in repos if r.name not in done]
    if a.only:
        todo = [r for r in todo if r.name == a.only]

    print(f"  {len(repos)} repositories, {len(done)} already done, "
          f"{len(todo)} to process")
    if a.dry_run:
        for r in todo:
            print(f"    {r.name}")
        return 0

    LOG.parent.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    with LOG.open("a", encoding="utf-8") as log:
        for i, repo in enumerate(todo, 1):
            head = f"\n{'='*70}\n[{i}/{len(todo)}] {repo.name}\n{'='*70}\n"
            print(head.strip(), flush=True)
            log.write(head)
            log.flush()
            t0 = time.time()
            try:
                ok, out = process(repo)
            except subprocess.TimeoutExpired as exc:
                ok, out = False, f"timeout: {exc}"
            except Exception as exc:                      # noqa: BLE001
                ok, out = False, f"{type(exc).__name__}: {exc}"
            log.write(out + "\n")
            log.flush()
            print(f"    {'OK  ' if ok else 'FAIL'} {repo.name} "
                  f"({time.time()-t0:.0f}s)", flush=True)
            if not ok:
                failures.append(repo.name)
                print(f"    -> {out.splitlines()[0] if out else 'unknown'}",
                      flush=True)
                # carry on: one bad book must not stop the rollout
                continue
            if not a.skip_site:
                ok, out = run_tool("build_site.py",
                                   ["--repo", str(repo), "--engine", "starlight"])
                log.write(out + "\n")
                log.flush()
                if not ok:
                    # the content is fixed but the webbook is not: do NOT
                    # mark it done, or a resume would skip the site forever
                    failures.append(repo.name + "(site)")
                    print("    -> site build failed (will retry on resume)",
                          flush=True)
                    continue

            # only now is the repository fully done
            done.add(repo.name)
            save_state(done)

    print(f"\n  processed: {len(todo) - len(failures)} ok, "
          f"{len(failures)} failed")
    if failures:
        print("  failures: " + ", ".join(failures))
    print(f"  log: {LOG}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
