#!/usr/bin/env python3
"""Source QA — the gate that turns a messy EPUB extraction into a stable text.

  python3 tools/qa_source.py --repo <book-repo> [--lang ar]

Philosophy
----------
The raw EPUB extraction is NOT publishable: calibre output carries stranded
text, duplicated headings, footnote orphans, and typographic debris.
Translation is the LAST stage, so it may only ever run against a source that
has passed this check — otherwise every later fix invalidates translation
that was already paid for in tokens.

Findings are split into:
  BLOCKING  — must be fixed before the source can be marked `published`
  WARNING   — needs a human look, but does not stop the pipeline

Writes: content/<lang>/qa-report.md
Exit code: 1 if any BLOCKING finding remains.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402
from lxml import html as lhtml

from extract_epub import BlockBuilder, scan_footnote_targets, visible_text  # noqa: E402

REPLACEMENT = "\ufffd"
BOM = "\ufeff"
CONTROL_RE = re.compile("[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]")
JUNK_PARA = re.compile(
    r"^\s*(?:[-\u2013\u2014_=*\u2022]+|\.\.\.|Unknown|undefined|null)\s*$")
TINY_CHAPTER = 2
SHORT_PARA = 12
LOSS_BLOCK_PCT = 0.10


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def source_chars(repo: Path) -> tuple[int, int, list[tuple[int, str]]]:
    """Re-parse the source EPUBs and compare against the extractor.

    Print page markers (`ص: 457`) are not text: the extractor converts them
    into `page` blocks so citations stay anchored to the source edition.
    They are stripped from the source side before comparing, otherwise every
    page marker would look like lost content (460 x ~7 chars in al-tawhid).
    The colon is optional here for the same reason it is optional in the
    extractor's PAGE_RE: most editions write `ص 42`, and requiring the colon
    made those markers count as source text that the (correctly) converted
    `page` blocks then "lost" — 520 markers, 2,696 characters, in
    nahj-al-balagha alone.
    """
    # Mirrors extract_epub.split_page_furniture. Must be at least as broad
    # as the extractor, never narrower: anything the extractor turns into a
    # `page` block has to disappear from the source side too, or the
    # character-loss check reports a loss that never happened. Over-stripping
    # is harmless (it can only make the source smaller, and loss% is clamped
    # at zero); under-stripping trips Blocking.
    PAGE_MARK = re.compile(
        r"[\[\(\{]?\s*(?:پایان\s+)?(?:صفحه|ص)\s*[:：]?\s*"
        r"\d{1,6}\s*[\]\)\}]?\s*[\.،,]?\s*")
    # …and the converter's `اشاره` / `اشارة` lead-in placeholders, which the
    # extractor no longer emits as headings.
    DUMMY_HEADING = re.compile(r"(?<!\S)(?:اشاره|اشارة)(?!\S)")
    epubs = sorted((repo / "source").glob("*.epub"))
    if not epubs:
        return 0, 0, []
    src_total = out_total = 0
    worst: list[tuple[int, str]] = []
    for epub in epubs:
        try:
            z = zipfile.ZipFile(epub)
        except Exception:  # noqa: BLE001
            continue
        with z:
            for name in z.namelist():
                if not name.endswith((".htm", ".html", ".xhtml")):
                    continue
                try:
                    doc = lhtml.fromstring(z.read(name))
                except Exception:  # noqa: BLE001
                    continue
                body = doc.find(".//body")
                if body is None:
                    body = doc
                # The extractor now stops emitting the page-bottom duplicate
                # of every footnote (ids linked by an inline contentnotelink
                # anchor). Their text lives in block footnotes, not in the
                # body text counted here, so exclude those subtrees from the
                # source side too — same mirroring as PAGE_MARK.
                note_targets, linked_notes = scan_footnote_targets(body)
                src = visible_text(body, linked_notes)
                src = DUMMY_HEADING.sub(" ", src)
                src = norm(PAGE_MARK.sub(" ", src))
                bb = BlockBuilder(note_targets, linked_notes)
                bb.emit_from(body, lambda _a: None)
                out = norm(" ".join(b.get("text", "") for b in bb.out))
                src_total += len(src)
                out_total += len(out)
                lost = len(src) - len(out)
                if lost > 200:
                    worst.append((lost, name.split("/")[-1]))
    return src_total, out_total, sorted(worst, reverse=True)


def run_qa(repo: Path, lang: str) -> dict:
    try:
        book = bookio.load_book(repo, lang)
    except bookio.BookError as exc:
        raise SystemExit(f"{exc} — run extract_epub.py first")
    chapters = book["chapters"]

    blocking: list[str] = []
    warnings: list[str] = []

    # --- B1: extraction must not lose the source text -------------------
    src_n, out_n, worst = source_chars(repo)
    # negative means the extractor emitted slightly more characters than the
    # stripped source (headings echoed, whitespace re-joined) — that is not
    # a loss, so it must not read as one in the report
    loss_pct = (round(max(0.0, 100.0 * (src_n - out_n) / src_n), 3)
                if src_n else 0.0)
    if src_n:
        if loss_pct > LOSS_BLOCK_PCT:
            blocking.append(
                f"{src_n - out_n:,} of {src_n:,} source characters were not "
                f"extracted ({loss_pct}%). Stranded/bare text is being "
                f"dropped — fix the extractor before publishing.")
        elif src_n > out_n:
            warnings.append(
                f"{src_n - out_n:,} source characters not extracted "
                f"({loss_pct}%)")
        for fname, chars in [(f, c) for c, f in worst[:5]]:
            warnings.append(f"worst extraction loss: {fname} (-{chars:,})")

    # --- walk the blocks ------------------------------------------------
    fn_refs = fn_bodies = 0
    empty_paras = junk_paras = short_paras = bad_char_paras = 0
    title_dupes = 0
    tiny_chapters: list[str] = []
    empty_chapters: list[str] = []
    backmatter: list[str] = []
    ref_wo_body: list[str] = []
    body_wo_ref: list[str] = []
    dup_titles: Counter = Counter()

    for ch in chapters:
        title = norm(ch.get("title", ""))
        dup_titles[title] += 1
        blocks = ch["blocks"]
        if not blocks:
            empty_chapters.append(f"{ch['id']} {title}")
            continue
        if len(blocks) <= TINY_CHAPTER:
            tiny_chapters.append(f"{ch['id']} [{len(blocks)}] {title}")
        if re.search(r"تعريف مرکز|فهرست|کتاب‌نامه|منابع", title):
            backmatter.append(title)

        for b in blocks[:3]:
            if (b["type"] == "p" and title
                    and norm(b.get("text", ""))[:60] == title[:60]):
                title_dupes += 1
                break

        chapter_max_ref = 0
        for b in blocks:
            for f in b.get("footnotes") or []:
                try:
                    chapter_max_ref = max(chapter_max_ref, int(f.get("ref")))
                except (TypeError, ValueError):
                    pass
        for b in blocks:
            if b["type"] != "p":
                continue
            t = b.get("text") or ""
            if not t.strip():
                empty_paras += 1
            elif JUNK_PARA.match(t):
                junk_paras += 1
            elif len(t.strip()) < SHORT_PARA:
                short_paras += 1
            if REPLACEMENT in t or BOM in t or CONTROL_RE.search(t):
                bad_char_paras += 1

            bodies = {str(f.get("ref")) for f in (b.get("footnotes") or [])}
            # Only numbers that could be footnote markers count as references.
            # A bare (389) is a page/year citation, not a footnote, and
            # counting it produced hundreds of false "missing body" findings.
            ceiling = max([int(x) for x in bodies] + [chapter_max_ref])
            refs = {r for r in re.findall(r"\((\d{1,3})\)", t)
                    if int(r) <= ceiling}
            fn_refs += len(refs)
            fn_bodies += len(bodies)
            if refs - bodies:
                ref_wo_body.append(f"{ch['id']}: {sorted(refs - bodies)}")
            if bodies - refs:
                body_wo_ref.append(f"{ch['id']}: {sorted(bodies - refs)}")

    for t, n in dup_titles.items():
        if t and n > 1:
            warnings.append(f"duplicate chapter title x{n}: {t[:60]}")

    # --- verdict ---------------------------------------------------------
    if empty_paras:
        blocking.append(f"{empty_paras} empty paragraph(s)")
    if bad_char_paras:
        blocking.append(f"{bad_char_paras} paragraph(s) with "
                        f"mojibake/control characters")
    if empty_chapters:
        blocking.append(f"{len(empty_chapters)} empty chapter(s): "
                        + "; ".join(empty_chapters[:3]))
    if junk_paras:
        warnings.append(f"{junk_paras} junk paragraph(s) "
                        f"('-', 'Unknown', ...)")
    if short_paras:
        warnings.append(f"{short_paras} paragraph(s) shorter than "
                        f"{SHORT_PARA} chars — check for fragments")
    if tiny_chapters:
        warnings.append(f"{len(tiny_chapters)} chapter(s) with "
                        f"<={TINY_CHAPTER} blocks")
    if title_dupes:
        warnings.append(f"{title_dupes} chapter title(s) repeated as the "
                        f"chapter's first paragraph")
    if backmatter:
        warnings.append("back-matter chapter(s), decide keep/mark: "
                        + "; ".join(backmatter[:3]))
    if ref_wo_body:
        warnings.append(f"{len(ref_wo_body)} footnote reference(s) with no "
                        f"body (first: {ref_wo_body[0]})")
    if body_wo_ref:
        warnings.append(f"{len(body_wo_ref)} orphan footnote body(ies) "
                        f"(first: {body_wo_ref[0]})")

    stats = book.get("stats", {})
    return {
        "lang": lang,
        "chapters": len(chapters),
        "blocks": sum(len(c["blocks"]) for c in chapters),
        "source_chars": src_n,
        "extracted_chars": out_n,
        "loss_pct": loss_pct,
        "footnote_refs": fn_refs,
        "footnote_bodies": fn_bodies,
        "page_markers": stats.get("pages", 0),
        "blocking": blocking,
        "warnings": warnings,
    }


def write_report(repo: Path, r: dict) -> Path:
    out = repo / "content" / r["lang"] / "qa-report.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    verdict = "NOT PUBLISHABLE" if r["blocking"] else "source QA clean"
    lines = [
        f"# Source QA — {repo.name} ({r['lang']})",
        "",
        f"**Verdict:** {verdict}",
        "",
        "| metric | value |", "|---|---|",
        f"| chapters | {r['chapters']} |",
        f"| blocks | {r['blocks']} |",
        f"| source → extracted chars | {r['source_chars']:,} → "
        f"{r['extracted_chars']:,} ({r['loss_pct']}% lost) |",
        f"| print page markers | {r['page_markers']} |",
        f"| footnote refs / bodies | {r['footnote_refs']} / "
        f"{r['footnote_bodies']} |",
        "",
        f"## Blocking ({len(r['blocking'])})", "",
    ]
    lines += [f"- {b}" for b in r["blocking"]] or ["- none"]
    lines += ["", f"## Warnings ({len(r['warnings'])})", ""]
    lines += [f"- {w}" for w in r["warnings"]] or ["- none"]
    lines += ["", "---",
              "Publish only when **Blocking = 0** "
              "(`tools/pipeline.py publish`).", ""]
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--lang", default=None)
    a = ap.parse_args()
    repo = Path(a.repo)

    lang = a.lang
    if not lang:
        yml = (repo / "book.yml").read_text(encoding="utf-8")
        m = re.search(r'^language:\s*"?([a-zA-Z-]+)"?\s*$', yml, re.M)
        lang = (m.group(1) if m else "ar").lower()

    r = run_qa(repo, lang)
    report = write_report(repo, r)

    print(f"[qa] {repo.name} ({lang})")
    print(f"     chapters={r['chapters']} blocks={r['blocks']} "
          f"loss={r['loss_pct']}% "
          f"footnotes={r['footnote_refs']}/{r['footnote_bodies']}")
    if r["blocking"]:
        print(f"     BLOCKING ({len(r['blocking'])}):")
        for b in r["blocking"]:
            print(f"       x {b}")
    else:
        print("     blocking: none (ok)")
    if r["warnings"]:
        print(f"     warnings ({len(r['warnings'])}):")
        for w in r["warnings"][:8]:
            print(f"       ! {w}")
    print(f"     report -> {report}")
    sys.exit(1 if r["blocking"] else 0)


if __name__ == "__main__":
    main()
