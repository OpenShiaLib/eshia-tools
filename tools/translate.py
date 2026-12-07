#!/usr/bin/env python3
"""AI translation engine for the Eshia collection.

Design
------
* Translation is AI-driven (no Google Translate / no statistical MT).
* Every call carries the merged glossary (global + book) so the same source
  term renders identically in every segment, every chapter, every book.
* Source and target keep the *same structure*, so the site and PDF builders
  work unchanged for any language. `content/<lang>/book.json` is assembled
  from `content/<src>/book.json` + `segments.json`.
* Resumable: finished segments are persisted in `segments.json`; a crashed
  run continues where it stopped.
* Never edits the source. Never silently drops a segment — failures are
  retried, then reported.

Output layout (per repo):
  content/<lang>/segments.json   flat map: global block index -> translation
  content/<lang>/book.json       assembled, same schema as the source
  content/<lang>/book.md         human-readable mirror
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402
from aiclient import DEFAULT_MODEL, STRONG_MODEL, generate  # noqa: E402
from glossary import LANGS, entries_for_text, load_merged  # noqa: E402
from textutil import strip_tashkeel  # noqa: E402

TRANSLATABLE = {"p", "h"}   # page/hr/image blocks pass through untouched

# languages written in Latin (or other non-Arabic) script: leftover Arabic
# in the output is a red flag worth reporting
NON_ARABIC_SCRIPT = {"en", "fr", "es", "pt", "ru", "zh", "hi"}

SYSTEM_TEMPLATE = """You are a senior translator of classical Islamic \
scholarship (Shi'i hadith, fiqh and kalaam prose) from {src} into {target}.

MANDATORY RULES
1. Translate EVERY item you are given, in the same order, same count.
2. Preserve literary and scholastic register. Do not modernise, simplify, \
summarise, or "improve" the argument.
3. Use the GLOSSARY exactly. A glossary term must appear in your translation \
in the form given. Deviation is a defect.
4. Keep proper names, isnad chains and citations recognisable, using the \
glossary's transliteration where one is given.
5. Preserve every number, every footnote reference written like (1), and any \
leading hadith number such as "10-".
6. Never add commentary, notes, warnings, transliteration aids, or opinions.
7. Do not wrap the text in quotation marks or add speaker labels.
8. Output ONLY the JSON array described in the TASK. No prose, no markdown \
fence.

GLOSSARY (authoritative)
{glossary}

FIXED HONORIFICS AND TITLES — apply in EVERY paragraph, even when the
GLOSSARY above does not list them for this batch.
  * Honorifics are given in parentheses: KEEP the parentheses. They are
    insertions standing apart from the clause they interrupt, not members
    of it, and the parentheses are what tells the reader so.
  * Titles and fixed terms are nouns in the sentence: add no parentheses
    of your own.
{fixed}

STYLE
{style}
"""

TASK_TEMPLATE = """TASK
Translate each element of the input array. Return a JSON array of the SAME \
length, in the SAME order. Each element must be an object:

  {{"i": <echo of input index>, "t": "<translated main text>",
    "f": [{{"r": <footnote ref>, "t": "<translated footnote text>"}}]}}

Omit "f" when the input element has no "f". Do not add or drop footnotes.

INPUT:
{payload}
"""


# ------------------------------------------------------------- structure

def flat_blocks(book: dict) -> list[tuple[int, int, dict]]:
    """[(chapter_index, block_index, block), ...] in reading order."""
    out = []
    for ci, ch in enumerate(book["chapters"]):
        for bi, blk in enumerate(ch["blocks"]):
            out.append((ci, bi, blk))
    return out


def is_translatable(blk: dict) -> bool:
    return blk.get("type") in TRANSLATABLE and bool(blk.get("text", "").strip())


# ------------------------------------------------------------ prompt bits

def glossary_block_for(terms: list[dict], texts: list[str]) -> str:
    """Only glossary terms that actually occur in this batch."""
    seen: dict[str, dict] = {}
    for t in texts:
        for h in entries_for_text(terms, t):
            key = h["source"]
            if key and key not in seen:
                seen[key] = h
    if not seen:
        return "(none of the listed terms occur in this batch)"
    lines = []
    for h in seen.values():
        line = f"- {h['source']}  =>  {h['render']}"
        if h.get("note"):
            line += f"   [{h['note']}]"
        lines.append(line)
    return "\n".join(lines)


def style_block(policy: dict) -> str:
    bits = []
    if policy.get("register"):
        bits.append(f"Register: {policy['register']}")
    if policy.get("transliteration"):
        bits.append(f"Transliteration: {policy['transliteration']}")
    forbid = policy.get("forbidden") or []
    if forbid:
        bits.append("Forbidden: " + "; ".join(forbid))
    return "\n".join(bits) or "Formal scholastic register."


# Entries marked `always: true` in glossary/global.yml must appear in EVERY
# paragraph, not only in batches where glossary matching happened to find
# them: honorific insertions and fixed titles are that frequent. One source
# of truth, so the prompt and qa_segment can never drift apart.
def fixed_block(terms: list[dict], lang: str) -> str:
    """The honorific / title table, always injected into the prompt.

    Honorifics are rendered inside parentheses — they are insertions, not
    members of the clause they interrupt. Titles are nouns and carry no
    parentheses. Both come straight from the glossary's `render` map.
    """
    lines = []
    for t in terms:
        if not t.get("always"):
            continue
        rendering = (t.get("render") or {}).get(lang)
        if not rendering:
            continue
        lines.append(f"  {t['source']}  ->  {rendering}")
    return "\n".join(lines) if lines else "  (no fixed terms for this target)"


def payload_for(batch: list[tuple[int, dict]]) -> str:
    """Serialise a batch for the translation API.

    DUAL-LAYER RULE: the Arabic master keeps its full tashkeel; the copy that
    goes over the wire does not. Vocalisation roughly doubles the token cost
    and the model does not need it — but only the harakat are dropped
    (U+064B..U+065F, U+0670). Base letters pass through untouched so the
    model still sees hamza forms, ta marbuta and maqsurah alif.
    """
    items = []
    for gi, blk in batch:
        item: dict = {"i": gi, "t": strip_tashkeel(blk["text"])}
        if blk.get("footnotes"):
            item["f"] = [{"r": f.get("ref"),
                          "t": strip_tashkeel(f.get("text") or "")}
                         for f in blk["footnotes"]]
        items.append(item)
    return json.dumps(items, ensure_ascii=False, indent=1)


# ----------------------------------------------------------------- parse

def parse_response(text: str, expected: set[int]) -> dict[int, dict]:
    """Parse the model's JSON array into {global_index: translation}."""
    s = text.strip()
    # strip a stray markdown fence if the model added one anyway
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    start = s.find("[")
    end = s.rfind("]")
    if start < 0 or end <= start:
        raise ValueError(f"no JSON array in response: {s[:400]}")
    data = json.loads(s[start:end + 1])
    if not isinstance(data, list):
        raise ValueError("response is not a JSON array")

    out: dict[int, dict] = {}
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"item {i} is not an object")
        idx = item.get("i")
        if not isinstance(idx, int):
            idx = None
        if idx is None or idx not in expected:
            # fall back to positional mapping when the model mislabels
            if i < len(expected_list(expected)):
                idx = sorted(expected)[i]
            else:
                raise ValueError(f"item {i} has unusable index {item.get('i')!r}")
        if not str(item.get("t", "")).strip():
            raise ValueError(f"item {idx} has empty translation")
        out[idx] = {"t": str(item["t"]),
                    "f": item.get("f") if isinstance(item.get("f"), list) else []}
    return out


def expected_list(expected: set[int]) -> list[int]:
    return sorted(expected)


# ------------------------------------------------------------------- QA

ARABIC_RE = re.compile("[\u0600-\u06FF]")
DIGIT_RE = re.compile(r"\d+")
# Footnote reference markers only: (1), (2) … Honorifics are parenthesised
# too but never numeric, so this pattern cannot be confused with them.
MARKER_RE = re.compile(r"\((\d{1,3})\)")


def qa_segment(src_blk: dict, tgt: dict, lang: str,
               terms: list[dict]) -> list[str]:
    """Return a list of defect descriptions (empty = pass)."""
    problems = []
    src_text = src_blk.get("text", "")
    tgt_text = tgt.get("t", "")

    # 1. footnote count must match exactly
    src_fns = src_blk.get("footnotes") or []
    tgt_fns = tgt.get("f") or []
    if len(src_fns) != len(tgt_fns):
        problems.append(f"footnote count {len(src_fns)}->{len(tgt_fns)}")
    else:
        for a, b in zip(src_fns, tgt_fns):
            if a.get("ref") != b.get("r"):
                problems.append(f"footnote ref {a.get('ref')}->{b.get('r')}")

    # 2. numbers must survive (hadith numbering, inline refs)
    if DIGIT_RE.findall(src_text) != DIGIT_RE.findall(tgt_text):
        problems.append(
            f"numbers {DIGIT_RE.findall(src_text)} -> "
            f"{DIGIT_RE.findall(tgt_text)}")

    # 2b. every parenthesised footnote marker must still be there, in order.
    #     Strictly numeric, so an honorific set in parentheses
    #     "(peace be upon him)" can never satisfy or break this check.
    src_marks = MARKER_RE.findall(src_text)
    tgt_marks = MARKER_RE.findall(tgt_text)
    if src_marks != tgt_marks:
        problems.append(f"footnote markers {src_marks} -> {tgt_marks}")

    # 3. untranslated leftovers in non-Arabic-script targets
    if lang in NON_ARABIC_SCRIPT:
        ar = len(ARABIC_RE.findall(tgt_text))
        # allow short residual strings (a quoted citation, a name)
        if ar > 24 and ar > 0.15 * len(tgt_text):
            problems.append(f"{ar} Arabic chars left untranslated")

    # 4. glossary compliance (case-insensitive: "Tawhid" satisfies "tawhid")
    for h in entries_for_text(terms, src_text, langs=[lang]):
        wanted = h.get("render")
        if not wanted:
            continue
        if wanted.casefold() in tgt_text.casefold():
            continue
        # accept a glossary form that differs only in the "al-" article
        alt = re.sub(r"^al[- ]", "", wanted, flags=re.I)
        if alt and alt.casefold() in tgt_text.casefold():
            continue
        problems.append(f"glossary miss: {h['source']} -> {wanted!r}")

    # 5. catastrophic failure signals
    if len(tgt_text.strip()) < 3:
        problems.append("empty/near-empty translation")
    if tgt_text.strip().startswith(("[", "{", "```")):
        problems.append("looks like raw JSON leaked into text")

    return problems


# ------------------------------------------------------------- assemble

def assemble(src_book: dict, segs: dict[int, dict]) -> dict:
    """Build the target book.json mirroring the source structure exactly."""
    out_chapters = []
    for ci, ch in enumerate(src_book["chapters"]):
        blocks = []
        for bi, blk in enumerate(ch["blocks"]):
            gi = gi_of(src_book, ci, bi)
            new = dict(blk)
            if is_translatable(blk):
                tr = segs.get(gi)
                if tr is None:
                    new["text"] = ""          # flagged by --status
                    new["_untranslated"] = True
                else:
                    new["text"] = tr["t"]
                    if blk.get("footnotes"):
                        new["footnotes"] = [
                            {"ref": (tr["f"][k].get("r")
                                     if k < len(tr["f"]) else f.get("ref")),
                             "text": (tr["f"][k].get("t")
                                      if k < len(tr["f"]) else "")}
                            for k, f in enumerate(blk["footnotes"])]
            blocks.append(new)
        out_chapters.append({**ch, "blocks": blocks})

    return {
        "schema": src_book["schema"],
        "slug": src_book["slug"],
        "language": src_book.get("language"),
        "direction": src_book.get("direction"),
        "source_language": src_book.get("source_language"),
        "translated_from": src_book.get("source_language"),
        "source_files": src_book.get("source_files"),
        "stats": src_book.get("stats"),
        "chapters": out_chapters,
    }


_GI_CACHE: dict[str, dict] = {}


def verify_alignment(src_book: dict, tgt_book: dict) -> list[str]:
    """Dual-layer alignment: every English block must sit on the exact
    (chapter, block) slot of the Arabic master it came from.

    This is what makes a bilingual build possible: pairing is structural, not
    textual, so the diacritised Arabic and its translation always meet at the
    same index. Any drift means the wrong translation would be printed beside
    the wrong paragraph, so the caller refuses to write the output.
    """
    problems: list[str] = []
    sc, tc = src_book["chapters"], tgt_book["chapters"]
    if len(sc) != len(tc):
        return [f"chapter count {len(sc)} != {len(tc)}"]

    for ci, (s, t) in enumerate(zip(sc, tc)):
        tag = f"ch{ci} ({s.get('id')})"
        for key in ("id", "title", "depth", "volume", "source_ref"):
            if s.get(key) != t.get(key):
                problems.append(f"{tag}: {key} {s.get(key)!r} != {t.get(key)!r}")
        if len(s["blocks"]) != len(t["blocks"]):
            problems.append(f"{tag}: block count {len(s['blocks'])} != "
                            f"{len(t['blocks'])}")
            continue
        for bi, (sb, tb) in enumerate(zip(s["blocks"], t["blocks"])):
            if sb.get("type") != tb.get("type"):
                problems.append(f"{tag} blk{bi}: type {sb.get('type')!r} != "
                                f"{tb.get('type')!r}")
                continue
            if sb.get("type") not in TRANSLATABLE:
                # blocks we never translate must pass through byte-identical
                # (page/hr/image carry no `text` key at all — that is normal)
                a = json.dumps(sb, ensure_ascii=False, sort_keys=True)
                b = json.dumps(tb, ensure_ascii=False, sort_keys=True)
                if a != b:
                    problems.append(f"{tag} blk{bi}: non-translatable block "
                                    f"({sb.get('type')}) was altered")
                continue
            # translatable block: the master must still carry its own text,
            # and the slot it will be paired with must exist
            if not (sb.get("text") or "").strip():
                problems.append(f"{tag} blk{bi}: source text is empty — "
                                "the Arabic master was damaged")
            if tb.get("text") is None:
                problems.append(f"{tag} blk{bi}: target has no text slot")
            elif not (tb.get("text") or "").strip() and not tb.get("_untranslated"):
                # assemble() only blanks a slot when it flags it; an empty
                # translation with no flag means the text vanished silently
                problems.append(f"{tag} blk{bi}: empty translation without "
                                "_untranslated flag — text lost")
    return problems


def gi_of(book: dict, ci: int, bi: int) -> int:
    """Global block index (reading order). Cached per book object."""
    key = id(book)
    cache = _GI_CACHE.get(key)
    if cache is None:
        cache = {}
        gi = 0
        for ci_, c in enumerate(book["chapters"]):
            for bi_, _ in enumerate(c["blocks"]):
                cache[(ci_, bi_)] = gi
                gi += 1
        _GI_CACHE[key] = cache
    return cache[(ci, bi)]


def render_markdown(book: dict) -> str:
    lines = [f"<!-- slug: {book['slug']}  lang: {book['language']} -->",
             f"<!-- translated from: {book.get('source_language')} -->", ""]
    for ch in book["chapters"]:
        if ch.get("title"):
            level = min(2 + ch.get("depth", 0), 6)
            lines += [f"{'#' * level} {ch['title']}", ""]
        for blk in ch["blocks"]:
            t = blk.get("type")
            if t == "page":
                lines += [f"<!-- page:{blk['n']} -->"]
            elif t == "h" and blk.get("text"):
                lines += ["", f"### {blk['text']}", ""]
            elif t == "hr":
                lines += ["", "---", ""]
            elif t == "image":
                lines += [f"![{blk.get('alt','')}]({blk.get('src') or ''})", ""]
            elif t == "p" and blk.get("text"):
                lines += [blk["text"], ""]
                for fn in blk.get("footnotes") or []:
                    lines += [f"> [^{fn.get('ref')}] {fn.get('text','')}", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- run

def load_source(repo: Path) -> tuple[dict, str]:
    bookyml = (repo / "book.yml").read_text(encoding="utf-8")
    m = re.search(r'^language:\s*"?([a-zA-Z-]+)"?\s*$', bookyml, re.M)
    src_lang = (m.group(1) if m else "ar").lower()
    try:
        return bookio.load_book(repo, src_lang), src_lang
    except bookio.BookError as exc:
        raise SystemExit(f"{exc}; run extract_epub.py first")


def translate(repo: Path, lang: str, *, model=None, batch_chars: int = 4000,
              workers: int = 8, limit: int | None = None,
              max_retries: int = 2, verbose: bool = True,
              force: bool = False, redo_flags: bool = False) -> int:
    if lang not in LANGS:
        raise SystemExit(f"language {lang} not in glossary LANGS {LANGS}")

    # ---- STAGE GATE (checked first: cheap, and it is the whole point) ---
    # Translation is the LAST stage. It reads block indices out of
    # book.json, so any structural fix made afterwards invalidates it.
    # See tools/pipeline.py and skills/book-structuring/SKILL.md.
    _status, _src_lang = "raw-source", "ar"
    try:
        _yml = (repo / "book.yml").read_text(encoding="utf-8")
        m = re.search(r"^status:\s*(\S+)", _yml, re.M)
        if m:
            _status = m.group(1).strip("\"'")
        m = re.search(r'^language:\s*"?([a-zA-Z-]+)"?\s*$', _yml, re.M)
        if m:
            _src_lang = m.group(1).lower()
    except OSError:
        pass
    if _status != "published" and not force:
        report = repo / "content" / _src_lang / "qa-report.md"
        raise SystemExit(
            f"[translate] REFUSED: source for {repo.name} is "
            f"'{_status}', not 'published'.\n"
            f"  Translation must run only against a stable source, "
            f"otherwise later\n"
            f"  structural fixes invalidate it and the tokens are wasted.\n"
            f"  Fix the source first:\n"
            f"    python3 tools/preprocess.py --repo {repo}\n"
            f"    python3 tools/qa_source.py   --repo {repo}\n"
            f"    python3 tools/pipeline.py publish --repo {repo}\n"
            + (f"  (QA report: {report})\n" if report.exists() else "")
            + "  Use --force only to demonstrate the gate.")
    # --------------------------------------------------------------------

    src_book, src_lang = load_source(repo)
    if lang == src_lang:
        raise SystemExit(f"{lang} is the source language; nothing to do")

    # DUAL-LAYER RULE: the master file is read-only for this tool. Fingerprints
    # it now so the end of the run can prove no tashkeel (or any text) moved.
    # covers manifest + every shard, so an edited part is caught too
    master_digest = bookio.fingerprint(repo, src_lang)

    # --------------------------------------------------------------------

    terms, policy, _ = load_merged(repo)
    out_dir = repo / "content" / lang
    out_dir.mkdir(parents=True, exist_ok=True)
    seg_path = out_dir / "segments.json"
    segs: dict[int, dict] = {}
    if seg_path.exists():
        raw = json.loads(seg_path.read_text(encoding="utf-8"))
        segs = {int(k): v for k, v in raw.items()}

    # Work out which global indices are translatable in the CURRENT book, and
    # drop any stored segment that no longer lines up. A structural change to
    # the source shifts indices; silently keeping them would attach the wrong
    # translation to the wrong paragraph.
    valid_idx = set()
    blocks_by_gi: dict[int, dict] = {}
    for ci, ch in enumerate(src_book["chapters"]):
        for bi, blk in enumerate(ch["blocks"]):
            blocks_by_gi[gi_of(src_book, ci, bi)] = blk
            if is_translatable(blk):
                valid_idx.add(gi_of(src_book, ci, bi))
    orphans = sorted(set(segs) - valid_idx)
    if orphans:
        print(f"[translate] dropping {len(orphans)} segment(s) that no longer "
              f"align with the source (structure changed)")
        for i in orphans:
            segs.pop(i, None)
        # persist immediately so the stale entries cannot resurface
        seg_path.parent.mkdir(parents=True, exist_ok=True)
        seg_path.write_text(
            json.dumps({str(k): v for k, v in segs.items()},
                       ensure_ascii=False), encoding="utf-8")

    # REGENERATE THE SEGMENTS THAT FAIL QA. A stored segment is never re-sent
    # on an ordinary re-run, so a defect that survived max_retries would stay
    # for good. This re-queues exactly those, and nothing else.
    if redo_flags and segs:
        bad = [gi for gi, seg in sorted(segs.items())
               if gi in blocks_by_gi
               and qa_segment(blocks_by_gi[gi], seg, lang, terms)]
        if bad:
            print(f"[translate] re-queueing {len(bad)} segment(s) that fail QA")
            for gi in bad:
                segs.pop(gi, None)
            seg_path.write_text(
                json.dumps({str(k): v for k, v in segs.items()},
                           ensure_ascii=False), encoding="utf-8")
        else:
            print("[translate] every stored segment passes QA")

    # build work list
    work: list[tuple[int, dict]] = []
    for ci, ch in enumerate(src_book["chapters"]):
        for bi, blk in enumerate(ch["blocks"]):
            gi = gi_of(src_book, ci, bi)
            if is_translatable(blk) and gi not in segs:
                work.append((gi, blk))

    total_todo = len(work)
    if limit is not None:
        work = work[:limit]
    if verbose:
        print(f"[translate] {src_book['slug']}: {src_lang} -> {lang} | "
              f"{len(segs)} done, {total_todo} remaining"
              + (f" (limit {len(work)})" if limit else ""))

    if not work:
        print("[translate] nothing to do")
        return 0

    # batch by accumulated source length
    batches: list[list[tuple[int, dict]]] = []
    cur: list[tuple[int, dict]] = []
    size = 0
    for gi, blk in work:
        n = len(blk["text"]) + sum(len(f.get("text", ""))
                                   for f in blk.get("footnotes") or [])
        if cur and size + n > batch_chars:
            batches.append(cur)
            cur, size = [], 0
        cur.append((gi, blk))
        size += n
    if cur:
        batches.append(cur)

    if verbose:
        print(f"[translate] {len(batches)} batches, "
              f"~{batch_chars} source chars each, {workers} workers")

    lock = threading.Lock()
    stats = {"ok": 0, "retried": 0, "failed": 0, "qa_flags": 0}
    failures: list[str] = []

    def run_batch(batch):
        expected = {gi for gi, _ in batch}
        texts = [b["text"] for _, b in batch]
        gblock = glossary_block_for(terms, texts)
        prompt = (SYSTEM_TEMPLATE
                  .format(src=src_lang, target=lang, glossary=gblock,
                          fixed=fixed_block(terms, lang),
                          style=style_block(policy))
                  + "\n"
                  + TASK_TEMPLATE.format(payload=payload_for(batch)))

        last_err = None
        for attempt in range(1, max_retries + 1):
            try:
                res = generate(prompt, model=model or DEFAULT_MODEL,
                               verbose=False,
                               # an explicitly chosen model is a measured
                               # choice: retry it, never substitute another
                               strict=model is not None)
                parsed = parse_response(res.text, expected)
                missing = expected - set(parsed)
                if missing:
                    raise ValueError(f"missing indices {sorted(missing)[:5]}")
                # QA
                batch_problems = []
                for gi, blk in batch:
                    probs = qa_segment(blk, parsed[gi], lang, terms)
                    if probs:
                        batch_problems.append((gi, probs))
                if verbose and batch_problems:
                    for gi, probs in batch_problems[:3]:
                        print(f"  [qa] #{gi}: {'; '.join(probs)[:200]}")
                if batch_problems and attempt < max_retries:
                    # ask again with the defects spelled out
                    detail = "; ".join(
                        f"#{gi}: " + ", ".join(p[:80])
                        for gi, p in batch_problems[:4])
                    prompt = (prompt +
                              f"\n\nYOUR PREVIOUS ATTEMPT HAD DEFECTS: {detail}"
                              "\nFix them and return the corrected JSON array.")
                    last_err = ValueError(detail)
                    continue
                # on the last attempt we keep the result anyway: a flagged
                # segment is reported, never silently dropped
                return parsed, batch_problems, attempt
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                continue
        raise RuntimeError(f"batch failed after {max_retries}: {last_err}")

    done_any = False
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(run_batch, b): b for b in batches}
        for fut in as_completed(futs):
            batch = futs[fut]
            try:
                parsed, batch_problems, attempt = fut.result()
            except Exception as exc:  # noqa: BLE001
                with lock:
                    stats["failed"] += len(batch)
                    failures.append(f"batch@{batch[0][0]}: {exc}")
                continue
            with lock:
                segs.update(parsed)
                stats["ok"] += len(parsed)
                stats["retried"] += max(0, attempt - 1)
                stats["qa_flags"] += len(batch_problems)
                done_any = True
                if verbose and stats["ok"] % 200 < len(parsed):
                    print(f"  [translate] {stats['ok']} segments done, "
                          f"{stats['failed']} failed, "
                          f"{stats['qa_flags']} QA flags")
            # persist periodically so a crash keeps progress
            if stats["ok"] % 100 < len(parsed):
                seg_path.write_text(
                    json.dumps({str(k): v for k, v in segs.items()},
                               ensure_ascii=False), encoding="utf-8")

    seg_path.write_text(
        json.dumps({str(k): v for k, v in segs.items()}, ensure_ascii=False),
        encoding="utf-8")

    # assemble output
    if bookio.fingerprint(repo, src_lang) != master_digest:
        raise SystemExit(
            "[translate] REFUSED: the Arabic master (content/"
            f"{src_lang}/) changed during the run — dual-layer rule "
            "violated, refusing to publish a translation built on it")
    out = assemble(src_book, segs)
    problems = verify_alignment(src_book, out)
    if problems:
        # Never write a misaligned translation: the bilingual pairing would
        # print English beside the wrong Arabic paragraph.
        print(f"[translate] ALIGNMENT FAILED ({len(problems)}); "
              "output NOT written:")
        for p in problems[:20]:
            print(f"  - {p}")
        return 1
    bookio.save_book(repo, lang, out)
    (out_dir / "book.md").write_text(render_markdown(out), encoding="utf-8")

    untranslated = sum(
        1 for ch in out["chapters"] for b in ch["blocks"]
        if b.get("_untranslated"))
    print(f"[translate] done: {stats['ok']} segments, "
          f"{stats['retried']} retries, {stats['qa_flags']} QA flags, "
          f"{stats['failed']} failed, {untranslated} untranslated")
    if failures:
        print(f"[translate] FAILURES ({len(failures)}):")
        for f in failures[:10]:
            print(f"  - {f}")
        return 1
    if untranslated:
        print("[translate] re-run to fill remaining segments")
        return 2
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--lang", required=True, help="target language code")
    ap.add_argument("--model", default=None,
                    help="provider/model id (default: fast default model)")
    ap.add_argument("--batch-chars", type=int, default=4000)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=None,
                    help="translate at most N segments (for testing)")
    ap.add_argument("--retries", type=int, default=2)
    ap.add_argument("--status", action="store_true",
                    help="print coverage and exit")
    ap.add_argument("--force", action="store_true",
                    help="bypass the published-source gate (demonstration only)")
    ap.add_argument("--redo-flags", action="store_true",
                    help="re-queue stored segments that fail QA and regenerate "
                         "exactly those (an ordinary re-run skips them)")
    a = ap.parse_args()
    repo = Path(a.repo)

    if a.status:
        src_book, src_lang = load_source(repo)
        for l in LANGS:
            if l == src_lang:
                continue
            p = repo / "content" / l / "segments.json"
            n = len(json.loads(p.read_text())) if p.exists() else 0
            print(f"  {l}: {n} segments")
        return

    model = None
    if a.model:
        if "/" in a.model:
            model = tuple(a.model.split("/", 1))
        else:
            model = (DEFAULT_MODEL[0], a.model)
    if a.model == "strong":
        model = STRONG_MODEL

    sys.exit(translate(repo, a.lang, model=model,
                       batch_chars=a.batch_chars, workers=a.workers,
                       limit=a.limit, max_retries=a.retries,
                       force=a.force, redo_flags=a.redo_flags))


if __name__ == "__main__":
    main()
