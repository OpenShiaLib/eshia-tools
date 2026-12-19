#!/usr/bin/env python3
"""Pipeline gate — enforces the stage order for every book repository.

  python3 tools/pipeline.py status [--repo <r>]     # where does a book stand?
  python3 tools/pipeline.py qa --repo <r>           # source QA (blocking findings)
  python3 tools/pipeline.py publish --repo <r>      # source -> published (gate)
  python3 tools/pipeline.py verify [--repo <r>]     # canonical freeze verify

The order is fixed and is the whole point of this file:

    extract  ->  preprocess  ->  qa  ->  PUBLISH  ->  site/pdf  ->  translate
                                                        (build)      LAST

Why: translation reads block indices out of content/<lang>/book.json.
Any structural fix made after translation invalidates it. So the source must
be *stable* — QA-clean and marked published — before a single token is spent
translating it.

`status` reads book.yml; `publish` writes it. Nothing else mutates state.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402
import canonical_verify  # noqa: E402

TOOLS = Path(__file__).resolve().parent
ORG = TOOLS.parent
BOOKS = Path("/home/seyal/Eshia-books")

SOURCE_STATES = ("raw-source", "reviewed", "published")
# stages that must be finished before the next one may start
ORDER = ["extract", "preprocess", "qa", "publish", "build", "translate"]


# ------------------------------------------------------------- book.yml io

def read_yml(path: Path) -> dict:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    out: dict = {}
    m = re.search(r"^status:\s*(\S+)", text, re.M)
    if m:
        out["status"] = m.group(1).strip("\"'")
    # stages: block of "  key: value"
    m = re.search(r"^stages:\s*\n((?:[ \t]+\S+.*\n?)*)", text, re.M)
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, _, v = line.strip().partition(":")
                out.setdefault("stages", {})[k] = v.strip().strip("\"'")
    return out


def write_status(path: Path, status: str) -> None:
    text = path.read_text(encoding="utf-8")
    if re.search(r"^status:\s*\S+", text, re.M):
        text = re.sub(r"^status:\s*\S+", f"status: {status}", text, count=1,
                      flags=re.M)
    else:
        text = f"status: {status}\n" + text
    path.write_text(text, encoding="utf-8")


# ------------------------------------------------------------------ stage

def repo_status(repo: Path) -> dict:
    yml = read_yml(repo / "book.yml")
    status = yml.get("status", "raw-source")
    stages = yml.get("stages", {})

    content = repo / "content"
    langs = bookio.available_langs(repo)

    # evidence-based stage detection (book.yml can lag behind reality)
    detected: dict[str, str] = {}
    detected["extract"] = "done" if langs else "pending"
    detected["preprocess"] = "done" if any(
        (content / l / "preprocess.log").exists() for l in langs) else "pending"
    qa_clean = False
    for l in langs:
        rep = content / l / "qa-report.md"
        if rep.exists() and "**Verdict:** source QA clean" in rep.read_text(
                encoding="utf-8"):
            qa_clean = True
    detected["qa"] = "done" if qa_clean else "pending"
    detected["publish"] = "done" if status == "published" else "pending"
    detected["build"] = ("done" if (repo / "site" / "dist" / "index.html").exists()
                         or any((repo / "pdf").glob("*.pdf"))
                         else "pending")
    translated = []
    for l in langs:
        if l == _src_lang(repo):
            continue
        seg = content / l / "segments.json"
        if seg.exists():
            translated.append(l)
    detected["translate"] = "done" if translated and status == "published" \
        else ("running" if translated else "pending")

    return {"status": status, "stages": detected, "langs": langs,
            "translated": translated}


def _src_lang(repo: Path) -> str:
    try:
        m = re.search(r'^language:\s*"?([a-zA-Z-]+)"?\s*$',
                      (repo / "book.yml").read_text(encoding="utf-8"), re.M)
        return (m.group(1) if m else "ar").lower()
    except OSError:
        return "ar"


# --------------------------------------------------------------- commands

def cmd_status(repo_arg: str | None) -> int:
    repos = [Path(repo_arg)] if repo_arg else sorted(
        p for p in BOOKS.iterdir() if p.is_dir() and (p / "book.yml").exists())
    if not repos:
        print("no book repositories found")
        return 1

    hdr = f"{'repo':34} {'source':11} {'extract':7} {'prep':5} {'qa':5} " \
          f"{'build':6} {'translate':10}"
    print(hdr)
    print("-" * len(hdr))
    counts: dict[str, int] = {}
    for r in repos:
        s = repo_status(r)
        counts[s["status"]] = counts.get(s["status"], 0) + 1
        st = s["stages"]
        mark = lambda v: "ok" if v == "done" else ("..." if v == "running"
                                                   else "-")
        tr = ",".join(s["translated"]) or "-"
        print(f"{r.name:34} {s['status']:11} {mark(st['extract']):7} "
              f"{mark(st['preprocess']):5} {mark(st['qa']):5} "
              f"{mark(st['build']):6} {tr:10}")
    print()
    for k, v in sorted(counts.items()):
        print(f"  {k:12} {v}")
    return 0


def cmd_qa(repo: Path) -> int:
    r = subprocess.run([sys.executable, str(TOOLS / "qa_source.py"),
                        "--repo", str(repo)])
    return r.returncode


def cmd_publish(repo: Path) -> int:
    yml_path = repo / "book.yml"
    if not yml_path.exists():
        print(f"no book.yml in {repo}")
        return 1

    # refuse unless QA is clean
    lang = _src_lang(repo)
    report = repo / "content" / lang / "qa-report.md"
    if not report.exists():
        print(f"[publish] no QA report — run: pipeline.py qa --repo {repo}")
        return 1
    text = report.read_text(encoding="utf-8")
    if "**Verdict:** source QA clean" not in text:
        print("[publish] REFUSED — source QA has blocking findings.")
        print(f"          see {report}")
        # show them
        m = re.search(r"## Blocking \((\d+)\)", text)
        if m:
            print(f"          blocking count: {m.group(1)}")
        return 1

    # refuse if a translation already exists against an unpublished source
    # (that translation was made before the source was stable)
    stale = []
    for d in (repo / "content").iterdir() if (repo / "content").is_dir() else []:
        if d.is_dir() and d.name != lang and (d / "segments.json").exists():
            stale.append(d.name)
    cur = read_yml(yml_path).get("status", "raw-source")
    if cur != "published" and stale:
        print(f"[publish] NOTE: translations already exist for {stale} "
              f"against an unstable source — they must be invalidated and "
              f"redone after publishing.")
        for l in stale:
            seg = repo / "content" / l / "segments.json"
            bak = seg.with_suffix(".json.stale")
            seg.rename(bak)
            print(f"          moved {seg.name} -> {bak.name}")

    already = read_yml(yml_path).get("status") == "published"
    write_status(yml_path, "published")
    if already:
        print(f"[publish] {repo.name}: already published (no change)")
    else:
        print(f"[publish] {repo.name}: status -> published")
    print("          source is now stable; site/pdf may be built and "
          "translation may start.")
    return 0


def cmd_verify(repo_arg: str | None) -> int:
    """Validate frozen canonical content/ directly (no EPUB re-parsing)."""
    repos = ([Path(repo_arg)] if repo_arg else sorted(
        p for p in BOOKS.iterdir() if p.is_dir() and (p / "book.yml").exists()))
    if not repos:
        print("no book repositories found")
        return 1
    ok = bad = warn_total = 0
    for repo in repos:
        r = canonical_verify.verify_book(repo)
        print(canonical_verify.format_result(r))
        for e in r["errors"][:20]:
            print(f"       x {e}")
        if r["errors"]:
            bad += 1
        else:
            ok += 1
        if r["warnings"]:
            warn_total += len(r["warnings"])
            if repo_arg:
                for w in r["warnings"][:8]:
                    print(f"       ! {w}")
    if len(repos) > 1:
        print(f"\n  verified {len(repos)} books: {ok} passed, {bad} failed "
              f"(0 blocking errors required; warnings={warn_total})")
    return 0 if bad == 0 else 1


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["status", "qa", "publish", "verify"])
    ap.add_argument("--repo", help="path to one book repo")
    a = ap.parse_args()

    if a.command == "status":
        sys.exit(cmd_status(a.repo))
    if a.command == "verify":
        sys.exit(cmd_verify(a.repo))
    if not a.repo:
        ap.error("--repo is required for qa/publish")
    repo = Path(a.repo)
    if a.command == "qa":
        sys.exit(cmd_qa(repo))
    sys.exit(cmd_publish(repo))


if __name__ == "__main__":
    main()
