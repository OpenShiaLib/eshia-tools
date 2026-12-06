#!/usr/bin/env python3
"""Package one language of one book into a release directory.

  python3 tools/build_release.py --repo <book-repo> [--lang ar]
                                 [--version 1.0.0] [--validate]

Produces (see AGENTS.md, "Builds per language"):

  <repo>/release/<slug>-<version>/
      <slug>-<lang>-<version>.epub     reflowable e-book
      <slug>-<lang>-<version>.pdf      print edition (ConTeXt LMTX)
      site/                            webbook (static, upload anywhere)
      SHA256SUMS
      RELEASE.md                       provenance + the required notice

All three come from the SAME content/<lang>/book.json — none is derived from
another's output. `--validate` runs epubcheck on the packaged EPUB when the
jar is available and fails the release if it reports errors.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_epub    # noqa: E402
import build_pdf      # noqa: E402

EPUBCHECK = Path("/tmp/opencode/epubcheck-5.1.0/epubcheck.jar")

NOTICE = {
    "ar": ("هذا النص يُنشر مجردًا كمرجعٍ للبحث، دون أي حكمٍ على محتواه. "
           "نشرُه لا يعني التأييدَ ولا التوصيةَ ولا دعوةً إلى الاعتقاد أو العمل."),
    "fa": ("این متن صرفاً به‌عنوان مرجعِ پژوهشی و بدون داوری دربارهٔ محتوای آن "
           "منتشر شده است. انتشار آن به معنای تأیید، توصیه یا دعوت به باور یا "
           "عمل نیست."),
    "en": ("This text is published purely as a research reference, without "
           "judgement of its content. Publication is not endorsement, "
           "recommendation, or an invitation to believe or to act."),
}


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def find_pdf(repo: Path, slug: str, lang: str) -> Path | None:
    cands = sorted((repo / "pdf").glob(f"{slug}-{lang}*.pdf"))
    return cands[-1] if cands else None


def validate_epub(path: Path) -> bool:
    if not EPUBCHECK.exists():
        print("[release] epubcheck jar not found — skipping validation")
        return True
    r = subprocess.run(["java", "-jar", str(EPUBCHECK), str(path)],
                       capture_output=True, text=True, timeout=600)
    out = (r.stdout or "") + (r.stderr or "")
    tail = [ln for ln in out.splitlines() if ln.strip()][-3:]
    for ln in tail:
        print(f"[release]   epubcheck: {ln}")
    ok = r.returncode == 0
    print(f"[release]   epubcheck: {'PASS' if ok else 'FAIL'}")
    return ok


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--lang", default=None)
    ap.add_argument("--version", default="1.0.0")
    ap.add_argument("--validate", action="store_true",
                    help="run epubcheck on the packaged EPUB")
    ap.add_argument("--skip-site", action="store_true",
                    help="do not rebuild the webbook (use existing dist)")
    a = ap.parse_args()
    repo = Path(a.repo)
    lang = a.lang
    if not lang:
        m = re.search(r'^language:\s*"?([a-zA-Z-]+)"?\s*$',
                      (repo / "book.yml").read_text(encoding="utf-8"), re.M)
        lang = (m.group(1) if m else "ar").lower()

    slug = json.loads(
        (repo / "content" / lang / "book.json").read_text(encoding="utf-8")
    ).get("slug", repo.name)

    # ---- 1. build the three outputs from the one source -------------------
    print("[release] building EPUB ...")
    epub_path = build_epub.build(repo, lang, a.version)

    print("[release] building PDF ...")
    pdf_path = build_pdf.build(repo, lang)

    site_dist = repo / "site" / "dist"
    if not a.skip_site:
        print("[release] building webbook ...")
        import build_site
        build_site.build(repo, skip_install=True)

    # ---- 2. validate ------------------------------------------------------
    if a.validate and not validate_epub(epub_path):
        raise SystemExit("[release] REFUSED: EPUB failed epubcheck")
    if not pdf_path.exists() or pdf_path.stat().st_size < 5000:
        raise SystemExit(f"[release] REFUSED: PDF missing or empty: {pdf_path}")
    if not (site_dist / "index.html").exists():
        raise SystemExit(f"[release] REFUSED: webbook missing: {site_dist}")

    # ---- 3. assemble ------------------------------------------------------
    out = repo / "release" / f"{slug}-{a.version}"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    epub_dst = out / epub_path.name
    shutil.copy2(epub_path, epub_dst)
    pdf_dst = out / pdf_path.name
    shutil.copy2(pdf_path, pdf_dst)
    if site_dist.exists():
        shutil.copytree(site_dist, out / "site")

    # checksums
    sums = []
    for f in sorted(out.rglob("*")):
        if f.is_file() and f.name != "SHA256SUMS":
            sums.append(f"{sha256(f)}  {f.relative_to(out)}")
    (out / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")

    # release notes
    book = json.loads((repo / "content" / lang / "book.json").read_text(
        encoding="utf-8"))
    title = next((c["title"] for c in book["chapters"] if c.get("title")),
                 slug)
    notice = NOTICE.get(lang, NOTICE["en"])
    n_chapters = len(book["chapters"])
    pages = book.get("stats", {}).get("pages", "?")
    notes = f"""# {title}

| | |
|---|---|
| repository | `{repo.name}` |
| language | `{lang}` |
| version | `{a.version}` |
| chapters | {n_chapters} |
| original print pages | {pages} |
| source | `{', '.join(book.get('source_files') or [])}` |

## Contents

| file | what it is |
|---|---|
| `{epub_dst.name}` | EPUB 3 — reflowable e-book (Kindle, Kobo, Apple Books, فیدیبو/طاقچه) |
| `{pdf_dst.name}` | PDF — print edition, ConTeXt LMTX, keeps original page markers |
| `site/` | webbook — static HTML, upload to any host |
| `SHA256SUMS` | checksums for every file above |

All three are generated from the same `content/{lang}/book.json`;
chapter order, footnotes and numbering are identical across them.

## Provenance and standing

{notice}

> Publication is not endorsement. Source text reproduced verbatim.
"""
    (out / "RELEASE.md").write_text(notes, encoding="utf-8")

    size = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    print(f"[release] -> {out}")
    print(f"[release]    epub {epub_dst.stat().st_size // 1024} KB | "
          f"pdf {pdf_dst.stat().st_size // 1024} KB | "
          f"total {size // 1024} KB | {len(sums)} checksummed files")


if __name__ == "__main__":
    main()
