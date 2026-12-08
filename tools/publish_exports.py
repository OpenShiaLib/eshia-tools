#!/usr/bin/env python3
"""Publish EPUB/PDF exports to GitHub Releases — never to git.

These are derived binaries, not the source of truth (AGENTS.md: content/
is the single source). Git carries text only; the binaries live in a
rolling release tagged `latest-exports`, with STABLE asset names so the
download buttons on the webbook can link to

    https://github.com/<owner>/<repo>/releases/latest/download/<slug>-<lang>.<ext>

and keep working across versions.

  python3 tools/publish_exports.py --repo <r> --build     # build then upload
  python3 tools/publish_exports.py --repo <r>             # upload what exists
  python3 tools/publish_exports.py --all --build          # every repository
  python3 tools/publish_exports.py --repo <r> --dry-run
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402
import lang_branch  # noqa: E402

BOOKS_ROOT = Path("/home/seyal/Eshia-books")
GH_CONFIG = Path("/home/seyal/Eshia/.gh")
ACCOUNT = "OpenShiaLib"
TAG = "latest-exports"
TITLE = "Latest exports"
NOTES = (
    "Derived builds of this book — EPUB and print PDF, regenerated from "
    "`content/<lang>/book.json`.\n\n"
    "These are **outputs, not the source of truth**: git carries the text, "
    "this release carries the binaries. Regenerate with "
    "`tools/build_epub.py` and `tools/build_pdf.py`.\n\n"
    "Publication is not endorsement."
)


def gh(args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["GH_CONFIG_DIR"] = str(GH_CONFIG)
    p = subprocess.run(["gh", *args], capture_output=True, text=True, env=env)
    if check and p.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])}: "
                           f"{(p.stderr or p.stdout).strip()[:300]}")
    return p


def build_exports(repo: Path, lang: str) -> list[Path]:
    import build_epub, build_pdf
    out = []
    epub = build_epub.build(repo, lang, "1.0.0")
    out.append(epub)
    try:
        pdf = build_pdf.build(repo, lang)
        out.append(pdf)
    except SystemExit as exc:            # ConTeXt missing for this repo
        print(f"       PDF skipped: {exc}")
    return out


def existing(repo: Path, lang: str) -> list[Path]:
    slug = None
    try:
        slug = bookio.load_book(repo, lang).get("slug")
    except bookio.BookError:
        slug = repo.name
    hits: list[Path] = []
    for folder, ext in (("epub", "epub"), ("pdf", "pdf")):
        d = repo / folder
        if not d.is_dir():
            continue
        for f in sorted(d.glob(f"*-{lang}*.{ext}")):
            if not f.name.startswith(f"{slug}-{lang}"):
                continue
            # never publish a truncated or non-PDF artifact: ConTeXt leaves a
            # 4 KB stub behind when it aborts, and a broken download is worse
            # than no download at all
            if ext == "pdf" and not _looks_like_pdf(f):
                print(f"       (skipping broken PDF {f.name}: "
                      f"{f.stat().st_size} bytes)")
                continue
            hits.append(f)
    return hits


def _looks_like_pdf(path: Path) -> bool:
    try:
        if path.stat().st_size < 100_000:
            return False
        with path.open("rb") as fh:
            return fh.read(4) == b"%PDF"
    except OSError:
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--lang", help="default: the repository's source language")
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if a.all:
        repos = sorted(p for p in BOOKS_ROOT.iterdir() if p.is_dir())
    elif a.repo:
        repos = [Path(a.repo)]
    else:
        ap.error("--repo or --all required")

    ok = skipped = failed = 0
    for repo in repos:
        lang = a.lang or lang_branch.source_lang(repo)
        slug = repo.name
        try:
            files = build_exports(repo, lang) if a.build else existing(repo, lang)
        except Exception as exc:                             # noqa: BLE001
            print(f"  FAIL {slug}: build {exc}")
            failed += 1
            continue
        if not files:
            print(f"  skip {slug}: no {lang} exports (use --build)")
            skipped += 1
            continue

        # Stable asset names: the version must NOT appear in the URL, or
        # every release would break the buttons on the previous one. Copy to
        # a temp file with the final name instead of relying on gh's
        # `file#name` rename, which silently keeps the original name.
        staging = Path(tempfile.mkdtemp(prefix="exports-"))
        names, assets, uploads = [], [], []
        for f in files:
            asset = f"{slug}-{lang}.{f.suffix.lstrip('.')}"
            dst = staging / asset
            shutil.copyfile(f, dst)
            names.append(f.name)
            assets.append(asset)
            uploads.append(str(dst))
        if a.dry_run:
            shutil.rmtree(staging, ignore_errors=True)
            print(f"  dry  {slug:34} built: {', '.join(names)}")
            print(f"       release assets: {', '.join(assets)}")
            continue
        try:
            if gh(["release", "view", TAG, "--repo", f"{ACCOUNT}/{slug}"],
                  check=False).returncode != 0:
                # --repo, NOT positional: a bare "owner/name" after the tag
                # is treated as a file to upload and fails to glob
                gh(["release", "create", TAG, "--repo", f"{ACCOUNT}/{slug}",
                    "--title", TITLE, "--notes", NOTES, "--latest"])
            gh(["release", "upload", TAG, "--repo", f"{ACCOUNT}/{slug}",
                *uploads, "--clobber"])
        except RuntimeError as exc:
            print(f"  FAIL {slug}: {exc}")
            failed += 1
            continue
        ok += 1
        print(f"  OK   {slug:34} {', '.join(assets)}")

    print(f"\npublished={ok} skipped={skipped} failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
