#!/usr/bin/env python3
"""Build one file per volume and publish them as a single ZIP.

Why: a 111-volume work is a 141 MB PDF and a 42 MB EPUB. Many readers cannot
open a file that size — the device chokes on it — and compiling the whole
thing in one ConTeXt pass is slow and memory-hungry. Splitting at the volume
boundary gives a file per جلد, each small enough to open, and each ConTeXt run
short enough to be boring.

Scope (AGENTS.md / the collection's own rule):
  * multi-volume only — a single-volume book has nothing to split, so
    abaqat-al-anvar and hayat-al-qulub keep their one file
  * and big enough to be a problem: content > 10 MB, or an existing PDF >
    15 MB, or EPUB > 10 MB

The ZIP REPLACES the single-file assets on the release, so the webbook's
download button is pointed at the ZIP too (see build_site.py and
generate-docs.mjs).

  python3 tools/build_volumes.py --repo <r>            # one book
  python3 tools/build_volumes.py --all                 # every book in scope
  python3 tools/build_volumes.py --all --dry-run       # show what it would do
  python3 tools/build_volumes.py --repo <r> --no-upload
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import time
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio        # noqa: E402
import build_epub    # noqa: E402
import build_pdf     # noqa: E402
import lang_branch   # noqa: E402

BOOKS_ROOT = Path("/home/seyal/Eshia-books")
GH_CONFIG = Path("/home/seyal/Eshia/.gh")
ACCOUNT = "OpenShiaLib"
TAG = "latest-exports"

CONTENT_MIN = 10 * 1024 * 1024
PDF_MIN = 15 * 1024 * 1024
EPUB_MIN = 10 * 1024 * 1024


def gh(args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["GH_CONFIG_DIR"] = str(GH_CONFIG)
    p = subprocess.run(["gh", *args], capture_output=True, text=True, env=env)
    if check and p.returncode != 0:
        raise RuntimeError(f"gh {args[0]} {args[1] if len(args) > 1 else ''}: "
                           f"{(p.stderr or p.stdout).strip()[:300]}")
    return p


def volumes_of(book: dict) -> dict:
    """Ordered {volume: [chapters]} — the volume field the extractor recorded."""
    out: dict = {}
    for ch in book.get("chapters") or []:
        out.setdefault(ch.get("volume") or 1, []).append(ch)
    return out


def in_scope(repo: Path, lang: str, book: dict) -> tuple[bool, str]:
    vols = volumes_of(book)
    if len(vols) <= 1:
        return False, f"{len(vols)} volume — nothing to split"
    content = sum(f.stat().st_size for f in bookio.book_files(repo, lang))
    pdf = max((f.stat().st_size for f in (repo / "pdf").glob("*.pdf")),
              default=0)
    epub = max((f.stat().st_size for f in (repo / "epub").glob("*.epub")),
               default=0)
    if not (content > CONTENT_MIN or pdf > PDF_MIN or epub > EPUB_MIN):
        return False, (f"{content/1048576:.1f} MB content, "
                       f"pdf {pdf/1048576:.0f} MB — small enough as it is")
    return True, (f"{len(vols)} volumes, {content/1048576:.0f} MB content, "
                  f"pdf {pdf/1048576:.0f} MB")


def build_volume(repo: Path, lang: str, orig: str, vol: int,
                 chapters: list[dict], staging: Path) -> list[Path]:
    """Build the EPUB and PDF for one volume and stage them under stable names."""
    vbook = {k: v for k, v in bookio.load_book(repo, lang).items()
             if k != "chapters"}
    vbook["chapters"] = chapters
    vbook["slug"] = f"{orig}-v{vol:03d}"

    out: list[Path] = []
    ep = build_epub.build(repo, lang, "1.0.0", book=vbook)
    dst = staging / f"{orig}-{lang}-v{vol:03d}.epub"
    shutil.move(str(ep), dst)
    out.append(dst)

    try:
        pd = build_pdf.build(repo, lang, book=vbook)
        dst = staging / f"{orig}-{lang}-v{vol:03d}.pdf"
        shutil.move(str(pd), dst)
        out.append(dst)
    except (SystemExit, Exception) as exc:          # noqa: BLE001
        print(f"       vol {vol:03d} PDF skipped: {exc}")
    return out


def make_zip(staging: Path, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(staging.iterdir()):
            z.write(f, arcname=f.name)
    return dest


def publish(repo: Path, slug: str, lang: str, zip_path: Path) -> None:
    """The ZIP replaces the single-file assets (AGENTS.md rule 12).

    Retries inside: this network drops DNS and stalls large uploads
    (HTTP 408), and a failed `release view` used to make us try `release
    create` and die on 422 "tag_name already exists" — which is not a
    failure at all, the release is simply already there.
    """
    asset = f"{slug}-{lang}-volumes.zip"
    staged = zip_path.parent / asset
    if staged != zip_path:
        shutil.move(str(zip_path), staged)

    repo_arg = f"{ACCOUNT}/{slug}"
    last = ""
    for attempt in range(1, 7):
        try:
            if gh(["release", "view", TAG, "--repo", repo_arg],
                  check=False).returncode != 0:
                p = gh(["release", "create", TAG, "--repo", repo_arg,
                        "--title", "Latest exports",
                        "--notes",
                        "Derived builds regenerated from "
                        "content/<lang>/book.json. Large multi-volume works "
                        "are split one file per volume. Publication is not "
                        "endorsement.", "--latest"], check=False)
                if p.returncode != 0 and "already exists" not in (
                        (p.stderr or "") + (p.stdout or "")):
                    raise RuntimeError((p.stderr or p.stdout).strip()[:200])
            # the single-file assets are what this replaces. --repo is a
            # FLAG: `delete-asset` takes exactly <tag> <asset-name>, so the
            # old positional owner/name made gh fail on arity — silently,
            # because of check=False — and every oversized single file
            # stayed on the release forever.
            for dead in (f"{slug}-{lang}.epub", f"{slug}-{lang}.pdf"):
                gh(["release", "delete-asset", TAG, dead,
                    "--repo", repo_arg, "--yes"], check=False)
            gh(["release", "upload", TAG, "--repo", repo_arg,
                str(staged), "--clobber"])
            print(f"       published {asset} "
                  f"({staged.stat().st_size/1048576:.1f} MB)")
            return
        except RuntimeError as exc:
            last = str(exc)
            print(f"       attempt {attempt}: {last[:110]}")
            time.sleep(min(60, 10 * attempt))
    raise RuntimeError(last)


def process(repo: Path, dry: bool, no_upload: bool, force: bool = False) -> str:
    lang = lang_branch.source_lang(repo)
    if not bookio.has_book(repo, lang):
        return f"  skip {repo.name}: no {lang} content"
    book = bookio.load_book(repo, lang)
    slug = book.get("slug") or repo.name
    ok, why = in_scope(repo, lang, book)
    if not ok:
        return f"  skip {repo.name}: {why}"

    # resumable: a restart must not rebuild 111 volumes from scratch.
    # --force rebuilds even when a ZIP is already on the release (used when
    # the content or the PDF builder changed and the ZIP is stale).
    if not force and gh(["release", "view", TAG, "--repo", f"{ACCOUNT}/{slug}",
                         "--json", "assets", "--jq",
                         f"[.assets[].name] | any(contains(\"{slug}-{lang}-volumes.zip\"))"],
                        check=False).stdout.strip() == "true":
        print(f"  skip {repo.name}: volumes.zip already published")
        return ""

    vols = volumes_of(book)
    print(f"  {repo.name}: {why}")
    if dry:
        sizes = {v: sum(len(c.get("blocks") or []) for c in cs)
                 for v, cs in vols.items()}
        print(f"       would build {len(vols)} volumes "
              f"(blocks {min(sizes.values())}–{max(sizes.values())})")
        return ""

    staging = repo / "release" / "_staging"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True, exist_ok=True)
    for vol, chapters in sorted(vols.items()):
        build_volume(repo, lang, slug, vol, chapters, staging)

    n_epub = len(list(staging.glob("*.epub")))
    n_pdf = len(list(staging.glob("*.pdf")))
    zip_path = make_zip(staging, repo / "release" / f"{slug}-{lang}-volumes.zip")
    print(f"       {n_epub} EPUB + {n_pdf} PDF -> "
          f"{zip_path.name} ({zip_path.stat().st_size/1048576:.1f} MB)")
    if not dry and not no_upload:
        try:
            publish(repo, slug, lang, zip_path)
        except RuntimeError as exc:
            print(f"       UPLOAD FAILED: {exc}")
            return "UPLOAD_FAILED"
    shutil.rmtree(staging, ignore_errors=True)
    return ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-upload", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="rebuild even if volumes.zip is already published")
    a = ap.parse_args()

    if a.all:
        repos = sorted(p for p in BOOKS_ROOT.iterdir() if p.is_dir())
    elif a.repo:
        repos = [Path(a.repo)]
    else:
        ap.error("--repo or --all required")

    failed = []
    for repo in repos:
        res = process(repo, a.dry_run, a.no_upload, force=a.force)
        if res:
            print(res)
            if res.startswith("UPLOAD_FAILED"):
                failed.append(repo.name)
    if failed:
        print(f"\nupload failures: {', '.join(failed)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
