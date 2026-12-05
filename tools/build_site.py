#!/usr/bin/env python3
"""Build the static website for a book repository (Astro).

  python3 tools/build_site.py --repo <book-repo> [--serve]

What it does
------------
1. copies tools/site_template/  ->  <repo>/site/
2. copies every content/<lang>/book.json -> <repo>/site/src/data/
3. copies bundled OFL fonts      -> <repo>/site/public/fonts/
4. copies extracted media        -> <repo>/site/public/media/
5. npm install && npm run build  -> <repo>/site/dist/

`dist/` is a plain static directory: serve it with any static file server.
The site ships the required "publication is not endorsement" notice on every
page (see PURPOSE.md).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fonts import GOOGLE_FONTS, ensure_canonical  # noqa: E402

ORG = Path("/home/seyal/Eshia")
TEMPLATE = ORG / "tools" / "site_template"
SKIP = {"node_modules", "dist", ".astro", ".git"}

LANG_LABELS = {
    "ar": "العربية", "fa": "فارسی", "en": "English", "fr": "Français",
    "es": "Español", "pt": "Português", "ru": "Русский", "zh": "中文",
    "hi": "हिन्दी", "ur": "اردو",
}


def sync_template(dest: Path) -> None:
    """Copy the template, never deleting user data that isn't ours."""
    if dest.exists():
        # refresh our own files, keep node_modules/dist for speed
        for src in TEMPLATE.rglob("*"):
            if any(part in SKIP for part in src.relative_to(TEMPLATE).parts):
                continue
            rel = src.relative_to(TEMPLATE)
            target = dest / rel
            if src.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, target)
    else:
        shutil.copytree(
            TEMPLATE, dest,
            ignore=shutil.ignore_patterns(*SKIP),
        )


def available_langs(repo: Path) -> list[str]:
    c = repo / "content"
    if not c.is_dir():
        return []
    return sorted(
        p.name for p in c.iterdir()
        if p.is_dir() and (p / "book.json").exists()
    )


def inject(repo: Path, site: Path, langs: list[str]) -> dict:
    data = site / "src" / "data"
    data.mkdir(parents=True, exist_ok=True)

    # remove stale language files
    for old in data.glob("*.json"):
        if old.stem not in langs:
            old.unlink()

    chapters = {}
    for lang in langs:
        src = repo / "content" / lang / "book.json"
        shutil.copy2(src, data / f"{lang}.json")
        book = json.loads(src.read_text(encoding="utf-8"))
        chapters[lang] = len(book.get("chapters", []))

        # media referenced by this language's content
        media_src = repo / "content" / lang / "media"
        if media_src.is_dir():
            media_dst = site / "public" / "media"
            media_dst.mkdir(parents=True, exist_ok=True)
            for f in media_src.iterdir():
                shutil.copy2(f, media_dst / f.name)

    # fonts
    ensure_canonical()
    fdir = site / "public" / "fonts"
    fdir.mkdir(parents=True, exist_ok=True)
    for local in GOOGLE_FONTS:
        src = ORG / "pdf" / "fonts" / local
        if src.exists():
            shutil.copy2(src, fdir / local)

    # stamp the site so it is identifiable
    (site / "src" / "data" / "_meta.json").write_text(
        json.dumps({
            "slug": repo.name,
            "languages": langs,
            "labels": {l: LANG_LABELS.get(l, l) for l in langs},
            "chapters": chapters,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return chapters


def run(cmd: list[str], cwd: Path, label: str) -> None:
    print(f"[site] {label}: {' '.join(cmd)}")
    env = dict(os.environ)
    res = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True,
                         text=True)
    if res.returncode != 0:
        print(res.stdout[-4000:])
        print(res.stderr[-4000:], file=sys.stderr)
        raise SystemExit(f"[site] {label} failed (exit {res.returncode})")


def npm_install(site: Path) -> None:
    """Install dependencies.

    The machine-level ~/.npmrc may point at a local proxy that is not always
    running; when that happens `npm install` hangs until it times out. We
    therefore ignore the user config for this one install (the project needs
    no proxy or prefix settings). Override with ESHIA_NPM_USERCONFIG if you
    do want your own config applied.
    """
    usercfg = os.environ.get("ESHIA_NPM_USERCONFIG", "/dev/null")
    run(["npm", "install", "--no-audit", "--no-fund",
         f"--userconfig={usercfg}"], site, "install")


def build(repo: Path, *, serve: bool = False, skip_install: bool = False) -> Path:
    langs = available_langs(repo)
    if not langs:
        raise SystemExit(f"no content/*/book.json under {repo}")

    site = repo / "site"
    sync_template(site)
    chapters = inject(repo, site, langs)
    print(f"[site] languages: {', '.join(langs)} | chapters: {chapters}")

    if not skip_install or not (site / "node_modules").exists():
        npm_install(site)
    run(["npm", "run", "build"], site, "build")

    dist = site / "dist"
    pages = sum(1 for _ in dist.rglob("*.html"))
    size = sum(f.stat().st_size for f in dist.rglob("*") if f.is_file())
    print(f"[site] OK -> {dist}  ({pages} pages, {size // 1024} KB)")

    if serve:
        print("[site] serving at http://localhost:4321/  (Ctrl-C to stop)")
        subprocess.run(["npm", "run", "preview", "--", "--port", "4321"],
                       cwd=site)
    return dist


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--serve", action="store_true",
                    help="serve the built site on :4321")
    ap.add_argument("--skip-install", action="store_true")
    a = ap.parse_args()
    build(Path(a.repo), serve=a.serve, skip_install=a.skip_install)


if __name__ == "__main__":
    main()
