#!/usr/bin/env python3
"""Phase 4 polish: rebuild stale non-contenthr PDFs with the current builder.

The contenthr rollout covered every book whose EPUB carries
contenthr/content_note_ duplicates. The remaining single-volume books were
left alone because their content did not change — except the Persian ones
whose PDFs predate the static Vazirmatn-Bold face (their headings rendered
Regular). Rebuild those PDFs with the current build_pdf, refresh EPUB and
site, republish to latest-exports, and commit.

Resumable in <org>/.final_polish_rollout.json.

  python3 tools/final_polish_rollout.py --dry-run
  python3 tools/final_polish_rollout.py --only aqaid-al-majlisi
  python3 tools/final_polish_rollout.py
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
import time

TOOLS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import rollout_contenthr_fix as R  # noqa: E402

ORG = pathlib.Path("/home/seyal/Eshia")
BOOKS = pathlib.Path("/home/seyal/Eshia-books")
STATE = ORG / ".final_polish_rollout.json"
LOG = pathlib.Path("/tmp/opencode/final_polish_rollout.log")

# Persian single-volume books without contenthr whose PDFs predate the
# Vazirmatn-Bold fix (checked with pdffonts: no Vazirmatn-Bold embedded).
TARGETS = [
    "aqaid-al-majlisi",
    "haqq-al-yaqin",
    "jalal-al-uyun-674",
    "sharh-khutbat-al-tawhid",
    "tazkirat-al-aaimma",
]


def load_state() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {}


def save_state(st: dict) -> None:
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=2),
                     encoding="utf-8")


def has_bold(pdf: pathlib.Path) -> bool:
    ok, out = R.run(["pdffonts", str(pdf)], timeout=120)
    return ok and "Vazirmatn-Bold" in out


def process(slug: str, state: dict, log) -> dict:
    repo = BOOKS / slug
    lang = R.source_lang(repo)
    rec = state.setdefault(slug, {"steps": [], "summary": {}, "status": "pending"})
    steps = rec["steps"]

    def step(name: str, fn):
        if name in steps:
            return None
        t0 = time.time()
        try:
            ok, out = fn()
        except Exception as exc:                          # noqa: BLE001
            ok, out = False, f"{type(exc).__name__}: {exc}"
        dt = time.time() - t0
        log.write(f"\n--- {slug} [{name}] {'OK' if ok else 'FAIL'} ({dt:.0f}s)\n{out[-6000:]}\n")
        log.flush()
        print(f"    [{slug}] {name}: {'ok' if ok else 'FAIL'} ({dt:.0f}s)",
              flush=True)
        if not ok:
            rec["status"] = f"failed:{name}"
            save_state(state)
            return out
        steps.append(name)
        save_state(state)
        return None

    err = step("qa", lambda: R.run_tool(
        "qa_source.py", ["--repo", str(repo), "--lang", lang], timeout=1800))
    if err:
        return rec
    err = step("build_pdf", lambda: R.run_tool(
        "build_pdf.py", ["--repo", str(repo), "--lang", lang], timeout=5400))
    if err:
        return rec
    pdf = repo / "pdf" / f"{slug}-{lang}.pdf"
    rec["summary"].update(R.pdf_stats(repo, lang))
    rec["summary"]["bold"] = has_bold(pdf)
    save_state(state)
    if not rec["summary"]["bold"]:
        rec["status"] = "failed:no-vazirmatn-bold"
        save_state(state)
        return rec
    err = step("build_epub", lambda: R.run_tool(
        "build_epub.py", ["--repo", str(repo), "--lang", lang], timeout=1800))
    if err:
        return rec
    err = step("build_site", lambda: R.build_site(repo))
    if err:
        return rec
    err = step("publish", lambda: R.publish(repo, lang))
    if err:
        return rec
    msg = ("Rebuild PDF with static Vazirmatn-Bold headings\n\n"
           "This non-contenthr book's PDF predated the Vazirmatn-Bold face; "
           "rebuilt with current build_pdf (bold headings, current layout/"
           "bookmarks), refreshed EPUB+site and latest-exports assets.")
    err = step("commit", lambda: R.commit_push(repo, msg))
    if err:
        return rec
    rec["status"] = "done"
    save_state(state)
    return rec


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only")
    a = ap.parse_args()
    state = load_state()
    targets = [s for s in TARGETS if not a.only or s == a.only]
    if a.dry_run:
        for s in targets:
            print(f"  {s:34} {state.get(s,{}).get('status','-')}")
        return 0
    LOG.parent.mkdir(parents=True, exist_ok=True)
    failures = []
    with LOG.open("a", encoding="utf-8") as log:
        for i, slug in enumerate(targets, 1):
            rec = state.get(slug, {})
            if rec.get("status") == "done":
                print(f"[{i}/{len(targets)}] {slug}: already done, skip")
                continue
            print(f"[{i}/{len(targets)}] {slug} ...", flush=True)
            rec = process(slug, state, log)
            print(f"  -> {rec.get('status')} summary={rec.get('summary')}",
                  flush=True)
            if rec.get("status") != "done":
                failures.append(slug)
    if failures:
        print("  failures: " + ", ".join(failures))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
