#!/usr/bin/env python3
"""Canonical-mode verification for frozen content/<lang>/.

After `source_frozen: true` is recorded, content/<lang>/ is the authoritative
source. Verification must NOT re-parse source/*.epub, re-run reflow, or rely
on the extractor's character-loss comparison: it checks the canonical data
itself against SCHEMA.md, the book.yml baseline fingerprint, and the built
outputs.

Checks (blocking unless marked warning):
  * book.yml freeze metadata and canonical_fingerprint == bookio.fingerprint()
  * bookio.load_book() succeeds; sharded manifest totals/entries match shards
  * schema: allowed block types, non-empty p/h text, valid levels/page/image,
    no control chars/BOM/U+FFFD and no browser-audio placeholder text
  * footnotes: every attached block footnote has a ref and matches an inline
    (ref) marker, unless it is a grouped apparatus note or a heading note;
    no duplicate refs in a block; empty legacy bodies are warnings
  * outputs: shaping-rule stamp in every local .ctx, PDF freshness vs
    content mtimes, or for multi-volume works the per-volume ZIP count/size
    and freshness.
"""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

import bookio

ALLOWED_TYPES = {"p", "h", "page", "hr", "image"}
REPLACEMENT = "\ufffd"
BOM = "\ufeff"
CONTROL_RE = re.compile("[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]")
BAD_TEXT = re.compile(r"Your browser does not support", re.I)
MARKER_RE = re.compile(r"[\(（]\s*([0-9\u0660-\u0669\u06F0-\u06F9]{1,3})\s*[\)）]")
GROUPED_NOTE_RE = re.compile(
    r"^\s*-?(?:قرآن|روایت|رواية|از\s*قبل|ادامه\s*دارد|احکام|سند|فقه|کتاب|حدیث)\b")

_SHAPING_STAMP: str | None = None


def shaping_stamp() -> str:
    global _SHAPING_STAMP
    if _SHAPING_STAMP is None:
        import build_pdf
        _SHAPING_STAMP = build_pdf.SHAPING_STAMP
    return _SHAPING_STAMP


def _ascii_digits(s: str) -> str:
    return (s.translate(str.maketrans(
        "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")))


def _norm_ref(v) -> str:
    s = str(v).strip()
    if re.fullmatch(r"[0-9\u0660-\u0669\u06F0-\u06F9]{1,4}", s):
        return str(int(_ascii_digits(s)))
    return s


def _is_grouped_note(text: str) -> bool:
    return bool(GROUPED_NOTE_RE.match(text or ""))


def _bad_text(s: str) -> str | None:
    if CONTROL_RE.search(s) or BOM in s or REPLACEMENT in s:
        return "control/BOM/U+FFFD character"
    if BAD_TEXT.search(s):
        return "browser-audio placeholder text"
    return None


def _footnote_issues(fns, where: str, inline: set[str] | None,
                     allow_grouped: bool, errors: list[str],
                     warnings: list[str], stats: dict) -> None:
    seen: set[str] = set()
    for i, f in enumerate(fns):
        if not isinstance(f, dict):
            errors.append(f"{where}: footnote[{i}] is not an object")
            continue
        ref = f.get("ref")
        text = f.get("text")
        if ref is None or str(ref).strip() == "":
            errors.append(f"{where}: footnote[{i}] has empty ref")
            continue
        if not isinstance(text, str):
            errors.append(f"{where}: footnote ref {ref} text is not a string")
            text = ""
        nr = _norm_ref(ref)
        if nr in seen:
            errors.append(f"{where}: duplicate footnote ref {ref}")
        seen.add(nr)
        bad = _bad_text(text)
        if bad:
            errors.append(f"{where}: footnote ref {ref} has {bad}")
        if not text.strip():
            warnings.append(f"{where}: footnote ref {ref} has empty body")
            stats["empty_footnotes"] += 1
        stats["footnotes"] += 1
        if inline is not None:
            if nr in inline:
                stats["inline_footnotes"] += 1
            elif allow_grouped or _is_grouped_note(text):
                stats["grouped_notes"] += 1
            else:
                errors.append(
                    f"{where}: orphan footnote body ref {ref} — no inline "
                    f"({ref}) marker and not a grouped/heading note")


def verify_book(repo: Path, require_frozen: bool = True) -> dict:
    repo = Path(repo)
    errors: list[str] = []
    warnings: list[str] = []
    stats = {"chapters": 0, "blocks": 0, "footnotes": 0,
             "inline_footnotes": 0, "grouped_notes": 0, "empty_footnotes": 0}
    info = {"repo": repo.name, "errors": errors, "warnings": warnings,
            "stats": stats}

    yml_path = repo / "book.yml"
    if not yml_path.exists():
        errors.append("book.yml missing")
        info["ok"] = False
        return info
    lang = bookio.book_yml_value(repo, "language") or "ar"
    info["lang"] = lang
    frozen = bookio.source_frozen(repo)
    info["frozen"] = frozen
    if require_frozen and not frozen:
        errors.append("book.yml source_frozen is not true")
    if frozen:
        for k in ("canonical_baseline", "frozen_at", "canonical_fingerprint"):
            if not bookio.book_yml_value(repo, k):
                errors.append(f"book.yml missing {k}")

    try:
        book = bookio.load_book(repo, lang)
    except Exception as exc:                              # noqa: BLE001
        errors.append(f"bookio.load_book failed: {exc}")
        info["ok"] = False
        return info

    # fingerprint comparison against the frozen baseline
    fp = bookio.fingerprint(repo, lang)
    info["fingerprint"] = fp
    want_fp = bookio.book_yml_value(repo, "canonical_fingerprint")
    if want_fp and want_fp != fp:
        errors.append(f"canonical fingerprint mismatch: book.yml {want_fp} "
                      f"!= content {fp}")

    # ---- sharded manifest totals and entries ---------------------------
    if bookio.manifest_path(repo, lang).exists():
        if bookio.book_path(repo, lang).exists():
            errors.append("book.json coexists beside sharded manifest.json")
        try:
            man = json.loads(bookio.manifest_path(repo, lang).read_text(
                encoding="utf-8"))
            chapters = book.get("chapters", [])
            blocks_total = sum(len(c.get("blocks") or []) for c in chapters)
            totals = man.get("totals") or {}
            if totals.get("chapters") != len(chapters):
                errors.append(f"manifest totals.chapters {totals.get('chapters')} "
                              f"!= loaded {len(chapters)}")
            if totals.get("blocks") != blocks_total:
                errors.append(f"manifest totals.blocks {totals.get('blocks')} "
                              f"!= loaded {blocks_total}")
            sum_ch = sum_blocks = 0
            for ent in man.get("parts") or []:
                ppath = bookio.lang_dir(repo, lang) / ent.get("file", "")
                if not ppath.exists():
                    errors.append(f"manifest part missing: {ent.get('file')}")
                    continue
                if ent.get("bytes") is not None and \
                        ppath.stat().st_size != ent.get("bytes"):
                    errors.append(f"manifest part {ent.get('file')} bytes "
                                  f"{ent.get('bytes')} != "
                                  f"{ppath.stat().st_size}")
                part = json.loads(ppath.read_text(encoding="utf-8"))
                pch = part.get("chapters") or []
                pbl = sum(len(c.get("blocks") or []) for c in pch)
                if ent.get("chapters") != len(pch):
                    errors.append(f"manifest part {ent.get('file')} chapters "
                                  f"{ent.get('chapters')} != {len(pch)}")
                if ent.get("blocks") != pbl:
                    errors.append(f"manifest part {ent.get('file')} blocks "
                                  f"{ent.get('blocks')} != {pbl}")
                sum_ch += len(pch)
                sum_blocks += pbl
            if sum_ch != len(chapters):
                errors.append(f"manifest parts total chapters {sum_ch} != "
                              f"{len(chapters)}")
            if sum_blocks != blocks_total:
                errors.append(f"manifest parts total blocks {sum_blocks} != "
                              f"{blocks_total}")
        except Exception as exc:                          # noqa: BLE001
            errors.append(f"sharded manifest unreadable/mismatched: {exc}")

    # ---- schema --------------------------------------------------------
    if book.get("schema") != "eshia.content/v1":
        errors.append(f"schema is {book.get('schema')!r}, expected "
                      "'eshia.content/v1'")
    if book.get("slug") not in (repo.name, None):
        errors.append(f"slug {book.get('slug')!r} != repo {repo.name!r}")
    if not book.get("slug"):
        errors.append("missing slug")
    if book.get("language") != lang:
        errors.append(f"language {book.get('language')!r} != {lang!r}")
    if book.get("direction") not in ("rtl", "ltr"):
        errors.append(f"invalid direction {book.get('direction')!r}")
    chapters = book.get("chapters")
    if not isinstance(chapters, list):
        errors.append("chapters is not a list")
        chapters = []
    if not chapters:
        errors.append("book has no chapters")

    seen_ids: set[str] = set()
    volumes: set[int] = set()
    stats["chapters"] = len(chapters)
    for ci, ch in enumerate(chapters):
        if not isinstance(ch, dict):
            errors.append(f"chapter[{ci}] is not an object")
            continue
        cid = ch.get("id")
        where = f"ch{ci}({cid})"
        if not cid:
            errors.append(f"{where}: missing id")
        elif cid in seen_ids:
            errors.append(f"{where}: duplicate chapter id {cid}")
        seen_ids.add(str(cid))
        if not isinstance(ch.get("title"), str):
            errors.append(f"{where}: title is not a string")
        else:
            bad = _bad_text(ch["title"])
            if bad:
                errors.append(f"{where}: title has {bad}")
        if not isinstance(ch.get("depth"), int):
            errors.append(f"{where}: depth is not an integer")
        vol = ch.get("volume") or 1
        if isinstance(vol, int):
            volumes.add(vol)
        fns = ch.get("footnotes") or []
        if not isinstance(fns, list):
            errors.append(f"{where}: chapter footnotes is not a list")
            fns = []
        # Chapter-level notes are attached to headings (grouped/heading notes)
        _footnote_issues(fns, where + " heading", None, True,
                         errors, warnings, stats)
        blocks = ch.get("blocks")
        if not isinstance(blocks, list):
            errors.append(f"{where}: blocks is not a list")
            continue
        for bi, blk in enumerate(blocks):
            bwhere = f"{where} blk{bi}"
            if not isinstance(blk, dict):
                errors.append(f"{bwhere}: block is not an object")
                continue
            t = blk.get("type")
            if t not in ALLOWED_TYPES:
                errors.append(f"{bwhere}: invalid block type {t!r}")
                continue
            stats["blocks"] += 1
            if t == "p":
                text = blk.get("text")
                if not isinstance(text, str) or not text.strip():
                    errors.append(f"{bwhere}: empty p block")
                    text = text if isinstance(text, str) else ""
                bad = _bad_text(text)
                if bad:
                    errors.append(f"{bwhere}: paragraph has {bad}")
                pfn = blk.get("footnotes") or []
                if not isinstance(pfn, list):
                    errors.append(f"{bwhere}: footnotes is not a list")
                    pfn = []
                inline = {str(int(_ascii_digits(m.group(1))))
                          for m in MARKER_RE.finditer(text)}
                _footnote_issues(pfn, bwhere, inline, False,
                                 errors, warnings, stats)
            elif t == "h":
                text = blk.get("text")
                if not isinstance(text, str) or not text.strip():
                    errors.append(f"{bwhere}: empty h heading")
                else:
                    bad = _bad_text(text)
                    if bad:
                        errors.append(f"{bwhere}: heading has {bad}")
                lvl = blk.get("level")
                if not isinstance(lvl, int) or not (1 <= lvl <= 6):
                    errors.append(f"{bwhere}: invalid heading level {lvl!r}")
            elif t == "page":
                if not isinstance(blk.get("n"), int):
                    errors.append(f"{bwhere}: page n is not an integer")
            elif t == "image":
                alt = blk.get("alt", "")
                if not isinstance(alt, str):
                    errors.append(f"{bwhere}: image alt is not a string")
                else:
                    bad = _bad_text(alt)
                    if bad:
                        errors.append(f"{bwhere}: image alt has {bad}")
            elif t == "hr":
                pass

    # ---- outputs / freshness ------------------------------------------
    info["multi_volume"] = len(volumes) > 1
    info["volumes"] = max(volumes) if volumes else 1
    files = bookio.book_files(repo, lang)
    newest = max((f.stat().st_mtime for f in files), default=0)
    stamp = shaping_stamp()
    ctxs = sorted((repo / "pdf").glob("*.ctx")) if (repo / "pdf").is_dir() else []
    for c in ctxs:
        if stamp not in c.read_text(encoding="utf-8", errors="replace"):
            errors.append(f"ctx missing shaping stamp: {c.name}")

    slug = book.get("slug") or repo.name
    # The per-volume ZIP deliverable is used only for books that actually
    # ship one (rule 13: books with release/*-volumes.zip). Some works have
    # several source volumes but are small enough to ship as one PDF/EPUB.
    zips = sorted((repo / "release").glob(f"{slug}-{lang}-volumes.zip"))
    if zips:
        zpath = zips[0]
        if not zpath.exists():
            errors.append(f"missing volume deliverable {zpath.name}")
        else:
            if zpath.stat().st_mtime + 1 < newest:
                errors.append(f"{zpath.name} older than canonical content")
            try:
                with zipfile.ZipFile(zpath) as z:
                    names = z.namelist()
                npdf = sum(n.endswith(".pdf") for n in names)
                nep = sum(n.endswith(".epub") for n in names)
                if npdf != info["volumes"] or nep != info["volumes"]:
                    errors.append(
                        f"{zpath.name}: {nep} EPUB + {npdf} PDF for "
                        f"{info['volumes']} volumes")
            except Exception as exc:                      # noqa: BLE001
                errors.append(f"{zpath.name} unreadable: {exc}")
    else:
        pdf = repo / "pdf" / f"{slug}-{lang}.pdf"
        if not pdf.exists():
            errors.append(f"missing PDF {pdf.name}")
        else:
            if pdf.stat().st_mtime + 1 < newest:
                errors.append(f"{pdf.name} older than canonical content")
        if not ctxs:
            errors.append("missing pdf/*.ctx — no shaping-rule evidence")
        eps = sorted((repo / "epub").glob(f"{slug}-{lang}*.epub")) \
            if (repo / "epub").is_dir() else []
        if not eps:
            errors.append(f"missing EPUB {slug}-{lang}*.epub")
        elif eps[-1].stat().st_mtime + 1 < newest:
            errors.append(f"{eps[-1].name} older than canonical content")

    info["ok"] = not errors
    info["canonical_baseline"] = bookio.book_yml_value(
        repo, "canonical_baseline")
    return info


def format_result(r: dict) -> str:
    verdict = "PASS" if r.get("ok") else "FAIL"
    st = r.get("stats", {})
    fp = (r.get("fingerprint") or "")[:12]
    line = (f"[verify] {r['repo']} ({r.get('lang','?')}): {verdict} "
            f"chapters={st.get('chapters',0)} blocks={st.get('blocks',0)} "
            f"footnotes={st.get('footnotes',0)} fp={fp}…")
    if r.get("warnings"):
        line += f" warnings={len(r['warnings'])}"
    return line
