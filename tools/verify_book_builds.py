#!/usr/bin/env python3
"""Verify the EPUB + PDF builds of one book across its languages.

Checks, per language:
  EPUB  exists, chapter count, every footnote emitted, epubcheck 0/0/0
  PDF   exists, /Outlines present, interactive /Link annotations, both
        Regular and Bold faces embedded, page count

Usage:
    python3 tools/verify_book_builds.py --repo <path> [--lang L ...]
                                        [--expect 12]

Exit code 0 only when every requested language passes every check.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import zipfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bookio  # noqa: E402

EPCHECK = Path("/tmp/opencode/epubcheck/epubcheck-5.4.0/epubcheck.jar")
FONTS_BY_LANG = {
    "ar": ["NotoNaskhArabic-Regular", "NotoNaskhArabic-Bold"],
    "fa": ["Vazirmatn-Regular", "Vazirmatn-Bold"],
    "ur": ["Amiri-Regular", "Amiri-Bold"],
    "zh": ["NotoSerifSC-Regular", "NotoSerifSC-Bold"],
    "hi": ["NotoSerifDevanagari-Regular", "NotoSerifDevanagari-Bold"],
    "ja": ["NotoSerifJP-Regular", "NotoSerifJP-Bold"],
}
DEFAULT_FONT = ["NotoSerif-Regular", "NotoSerif-Bold"]


def _pdf_blob(p: Path) -> bytes:
    data = p.read_bytes()
    chunks = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        try:
            chunks.append(zlib.decompress(m.group(1)))
        except Exception:                       # noqa: BLE001
            chunks.append(m.group(1))
    return data + b"".join(chunks)


def _pages(p: Path) -> int:
    out = subprocess.run(["pdfinfo", str(p)], capture_output=True, text=True).stdout
    m = re.search(r"Pages:\s+(\d+)", out)
    return int(m.group(1)) if m else 0


def check_epub(repo: Path, lang: str, want_chapters: int,
               want_notes: int) -> list[str]:
    probs = []
    epubs = sorted((repo / "epub").glob(f"*-{lang}-*.epub"))
    if not epubs:
        return [f"{lang}: no EPUB built"]
    ep = epubs[-1]
    with zipfile.ZipFile(ep) as z:
        names = z.namelist()
        xhtml = [n for n in names if re.match(r"OEBPS/ch\d+\.xhtml", n)]
        body = "\n".join(z.read(n).decode("utf-8", "replace")
                         for n in names if n.endswith(".xhtml"))
    if len(xhtml) != want_chapters:
        probs.append(f"{lang}: EPUB has {len(xhtml)} chapters, "
                     f"want {want_chapters}")
    notes = len(re.findall(r'<li id="fn-', body))
    refs = len(re.findall(r'class="noteref"', body))
    if notes != want_notes or refs != want_notes:
        probs.append(f"{lang}: EPUB notes {notes}/{refs}, want {want_notes}")
    # figures declared in the manifest must ship their bytes
    with zipfile.ZipFile(ep) as z:
        opf = next((n for n in z.namelist() if n.endswith(".opf")), None)
        declared = re.findall(r'href="(images/[^"]+)"',
                              z.read(opf).decode("utf-8", "replace")) if opf else []
        for d in declared:
            if f"OEBPS/{d}" not in z.namelist():
                probs.append(f"{lang}: EPUB declares {d} but does not ship it")
    if EPCHECK.exists():
        r = subprocess.run(["java", "-jar", str(EPCHECK), str(ep)],
                           capture_output=True, text=True)
        tail = [l for l in r.stdout.splitlines()
                if "Messages:" in l or "No errors" in l]
        summary = tail[-1] if tail else r.stdout.strip().splitlines()[-1:]
        summary = summary[0] if isinstance(summary, list) else summary
        m = re.search(r"(\d+) fatals / (\d+) errors / (\d+) warnings", summary)
        if not m:
            probs.append(f"{lang}: epubcheck unreadable: {summary[:120]}")
        elif any(int(g) for g in m.groups()):
            probs.append(f"{lang}: epubcheck {m.group(0)}")
    else:
        probs.append("epubcheck.jar missing")
    return probs


def check_pdf(repo: Path, lang: str) -> tuple[list[str], dict]:
    probs = []
    pdfs = sorted((repo / "pdf").glob(f"*-{lang}.pdf"))
    if not pdfs:
        return [f"{lang}: no PDF built"], {}
    p = pdfs[-1]
    blob = _pdf_blob(p)
    info = {"pages": _pages(p), "size_mb": round(p.stat().st_size / 1048576, 1)}
    if b"/Outlines" not in blob:
        probs.append(f"{lang}: PDF has no /Outlines")
    info["links"] = len(re.findall(rb"/Subtype\s*/Link", blob))
    if info["links"] < 50:
        probs.append(f"{lang}: only {info['links']} link annotations")
    out = subprocess.run(["pdffonts", str(p)], capture_output=True, text=True).stdout
    want = FONTS_BY_LANG.get(lang, DEFAULT_FONT)
    have = [f for f in want if f in out]
    info["fonts"] = have
    if len(have) != len(want):
        probs.append(f"{lang}: embedded fonts {have}, want {want}")
    if info["pages"] < 10:
        probs.append(f"{lang}: only {info['pages']} pages")
    return probs, info


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--lang", action="append", dest="langs")
    ap.add_argument("--expect", type=int, default=12)
    args = ap.parse_args()

    repo = Path(args.repo)
    langs = args.langs or sorted(bookio.available_langs(repo))
    src = bookio.load_book(repo, "ar")
    want_chapters = len(src["chapters"])
    want_notes = sum(len(b.get("footnotes") or [])
                     for c in src["chapters"] for b in c["blocks"])

    probs: list[str] = []
    print(f"  source: {want_chapters} chapters, {want_notes} footnotes")
    for lang in langs:
        ep_probs = check_epub(repo, lang, want_chapters, want_notes)
        pdf_probs, info = check_pdf(repo, lang)
        probs += ep_probs + pdf_probs
        flag = "OK  " if not (ep_probs or pdf_probs) else "FAIL"
        print(f"  {flag} {lang:2} epub={'ok' if not ep_probs else 'BAD'}  "
              f"pdf p={info.get('pages')} links={info.get('links')} "
              f"fonts={len(info.get('fonts') or [])}/2 "
              f"size={info.get('size_mb')}MB"
              + (f"  -> {'; '.join(ep_probs + pdf_probs)}" if (ep_probs or pdf_probs) else ""))

    if probs:
        print("\nPROBLEMS:")
        for p in probs:
            print("  -", p)
    ok = len(langs) == args.expect and not probs
    print(f"\n  languages checked: {len(langs)}/{args.expect}; "
          f"problems: {len(probs)}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
