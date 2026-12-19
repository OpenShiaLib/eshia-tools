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
import hashlib
import os
import shutil
import subprocess
import tempfile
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


def gh(args: list[str], check: bool = True,
       timeout: int = 180) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["GH_CONFIG_DIR"] = str(GH_CONFIG)
    try:
        p = subprocess.run(["gh", *args], capture_output=True, text=True,
                           env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        p = subprocess.CompletedProcess(
            ["gh", *args], 124, "", f"gh {' '.join(args[:2])} timed out")
    if check and p.returncode != 0:
        raise RuntimeError(f"gh {args[0]} {args[1] if len(args) > 1 else ''}: "
                           f"{(p.stderr or p.stdout).strip()[:300]}")
    return p


def _gh_token() -> str:
    p = gh(["auth", "token"], check=False, timeout=60)
    tok = (p.stdout or "").strip()
    if not tok:
        raise RuntimeError("gh auth token unavailable")
    return tok


def _curl_upload(release_id: str, slug: str, path: Path, asset: str,
                 max_time: int = 7200) -> tuple[bool, str]:
    """Upload a release asset with curl.

    gh's release uploader has no transfer timeout: on this flaky link a
    stalled body can hang for hours. curl gets explicit connect/max-time
    caps and aborts a transfer whose throughput stays under 1 KB/s for two
    minutes (--speed-limit/--speed-time), so the retry loop can act.
    """
    tok = _gh_token()
    url = (f"https://uploads.github.com/repos/{ACCOUNT}/{slug}"
           f"/releases/{release_id}/assets?name={asset}")
    with tempfile.NamedTemporaryFile(delete=False) as tf:
        resp_path = tf.name
    cmd = [
        "curl", "-sS", "-L",
        "--connect-timeout", "45",
        "--max-time", str(max_time),
        "--speed-limit", "1024", "--speed-time", "120",
        "-X", "POST",
        "-H", f"Authorization: Bearer {tok}",
        "-H", "Accept: application/vnd.github+json",
        "-H", "X-GitHub-Api-Version: 2022-11-28",
        "-H", "Content-Type: application/zip",
        "--data-binary", f"@{path}",
        "-o", resp_path,
        "-w", "%{http_code} %{size_upload} %{speed_upload}",
        url,
    ]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=max_time + 120)
        parts = (p.stdout or "").strip().split()
        code = parts[0] if parts else "000"
        speed = parts[2] if len(parts) >= 3 else "?"
        try:
            body = Path(resp_path).read_text(encoding="utf-8",
                                             errors="replace")[:300]
        except OSError:
            body = ""
        if p.returncode == 0 and code in ("200", "201"):
            return True, f"HTTP {code} speed={speed} B/s"
        err = (p.stderr or body or "").strip().replace("\n", " ")[:220]
        return False, f"rc={p.returncode} HTTP {code} {err}"
    except subprocess.TimeoutExpired:
        return False, f"curl killed after {max_time}s"
    finally:
        try:
            Path(resp_path).unlink()
        except OSError:
            pass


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
            # per-volume resume markers and the fingerprint are not payload
            if f.suffix not in (".epub", ".pdf"):
                continue
            z.write(f, arcname=f.name)
    return dest


def build_key(repo: Path, lang: str) -> str:
    """Fingerprint of the content + the code that builds it.

    A resumed or repeated --force invocation can skip rebuilding when the
    ZIP on disk was already produced from this exact content and toolchain;
    any content edit or builder change alters the key and forces a rebuild.
    """
    h = hashlib.sha256()
    h.update(bookio.fingerprint(repo, lang).encode("utf-8"))
    for name in ("build_pdf.py", "build_epub.py", "fonts.py"):
        f = Path(__file__).with_name(name)
        h.update(f.read_bytes())
    return h.hexdigest()


def publish(repo: Path, slug: str, lang: str, zip_path: Path) -> None:
    """The ZIP replaces the single-file assets (AGENTS.md rule 12).

    Uploads go through curl with connect/stall limits; a dead connection
    must fail fast and retry, not hang forever inside gh. Progress lives in
    the local ZIP: each retry reuses the same file and checks whether a
    previous attempt already landed it intact on the release.
    """
    asset = f"{slug}-{lang}-volumes.zip"
    staged = zip_path.parent / asset
    if staged != zip_path:
        shutil.move(str(zip_path), staged)
    size = staged.stat().st_size
    repo_arg = f"{ACCOUNT}/{slug}"
    last = ""
    for attempt in range(1, 13):
        try:
            p = gh(["release", "view", TAG, "--repo", repo_arg,
                    "--json", "databaseId", "--jq", ".databaseId"],
                   check=False)
            rel_id = (p.stdout or "").strip()
            if p.returncode != 0 or not rel_id:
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
                p = gh(["release", "view", TAG, "--repo", repo_arg,
                        "--json", "databaseId", "--jq", ".databaseId"],
                       check=False)
                rel_id = (p.stdout or "").strip()
                if not rel_id:
                    raise RuntimeError("release id unavailable")

            # has an earlier attempt already landed the complete asset?
            q = gh(["release", "view", TAG, "--repo", repo_arg,
                    "--json", "assets", "--jq",
                    f'.assets[] | select(.name=="{asset}") | .size'],
                   check=False)
            remote_sizes = [x.strip() for x in (q.stdout or "").splitlines()
                            if x.strip().isdigit()]
            if remote_sizes and int(remote_sizes[-1]) == size:
                print(f"       already published {asset} ({size/1048576:.1f} MB)")
                return

            # the single-file assets are what this replaces; the old ZIP (if
            # any) is removed so the new one can take the stable name
            for dead in (f"{slug}-{lang}.epub", f"{slug}-{lang}.pdf",
                         asset):
                gh(["release", "delete-asset", TAG, dead,
                    "--repo", repo_arg, "--yes"], check=False)

            ok, msg = _curl_upload(rel_id, slug, staged, asset)
            if ok:
                print(f"       published {asset} "
                      f"({size/1048576:.1f} MB, {msg})")
                return
            raise RuntimeError(msg)
        except RuntimeError as exc:
            last = str(exc)
            print(f"       attempt {attempt}: {last[:150]}")
            time.sleep(min(120, 15 * attempt))
    raise RuntimeError(last)


def process(repo: Path, dry: bool, no_upload: bool, force: bool = False) -> str:
    lang = lang_branch.source_lang(repo)
    if not bookio.has_book(repo, lang):
        return f"  skip {repo.name}: no {lang} content"
    book = bookio.load_book(repo, lang)
    slug = book.get("slug") or repo.name
    ok, why = in_scope(repo, lang, book)
    if not ok:
        existing_zip = repo / "release" / f"{slug}-{lang}-volumes.zip"
        # A book that already ships a volumes.zip deliverable stays in that
        # form even if the size thresholds no longer trigger (content may
        # have been cleaned, or the old single PDF deleted): --force must
        # rebuild the ZIP from the current canonical content.
        if force and existing_zip.exists():
            print(f"  {repo.name}: force-rebuilding existing ZIP ({why})")
        else:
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

    zip_path = repo / "release" / f"{slug}-{lang}-volumes.zip"
    stamp_path = repo / "release" / f"{slug}-{lang}-volumes.stamp"
    key = build_key(repo, lang)
    if (zip_path.exists() and stamp_path.exists()
            and stamp_path.read_text(encoding="utf-8").strip() == key):
        print(f"       {repo.name}: volumes.zip already built for this "
              "content/toolchain — reusing it")
        return ""

    staging = repo / "release" / "_staging"
    if staging.exists():
        fp_file = staging / "FINGERPRINT"
        try:
            old_key = fp_file.read_text(encoding="utf-8").strip()
        except OSError:
            old_key = ""
        if old_key != key:
            shutil.rmtree(staging)
            staging.mkdir(parents=True, exist_ok=True)
            fp_file.write_text(key, encoding="utf-8")
    else:
        staging.mkdir(parents=True, exist_ok=True)
        (staging / "FINGERPRINT").write_text(key, encoding="utf-8")

    for vol, chapters in sorted(vols.items()):
        marker = staging / f"vol-{vol:03d}.done"
        if marker.exists():
            print(f"       vol {vol:03d} already built — resuming")
            continue
        build_volume(repo, lang, slug, vol, chapters, staging)
        marker.write_text("ok", encoding="utf-8")

    n_epub = len(list(staging.glob("*.epub")))
    n_pdf = len(list(staging.glob("*.pdf")))
    zip_path = make_zip(staging, zip_path)
    stamp_path.write_text(key, encoding="utf-8")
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


def upload_only(repo: Path) -> str:
    """Upload an already-built volumes.zip without rebuilding anything."""
    lang = lang_branch.source_lang(repo)
    if not bookio.has_book(repo, lang):
        return f"  skip {repo.name}: no {lang} content"
    book = bookio.load_book(repo, lang)
    slug = book.get("slug") or repo.name
    zip_path = repo / "release" / f"{slug}-{lang}-volumes.zip"
    if not zip_path.exists():
        print(f"  {repo.name}: no local {zip_path.name} to upload")
        return "UPLOAD_FAILED"
    try:
        publish(repo, slug, lang, zip_path)
    except RuntimeError as exc:
        print(f"       UPLOAD FAILED: {exc}")
        return "UPLOAD_FAILED"
    return ""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-upload", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="rebuild even if volumes.zip is already published")
    ap.add_argument("--upload-only", action="store_true",
                    help="upload the existing local volumes.zip, no rebuild")
    a = ap.parse_args()

    if a.all:
        repos = sorted(p for p in BOOKS_ROOT.iterdir() if p.is_dir())
    elif a.repo:
        repos = [Path(a.repo)]
    else:
        ap.error("--repo or --all required")

    failed = []
    for repo in repos:
        if a.upload_only:
            res = upload_only(repo)
        else:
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
