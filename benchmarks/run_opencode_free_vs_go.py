#!/usr/bin/env python3
"""Benchmark OpenCode Free vs Go-plan models for classical Arabic translation.

Uses translate.py's REAL JSON-array task format (SYSTEM_TEMPLATE + TASK_TEMPLATE,
glossary/fixed/style blocks, payload_for) on four verbatim samples:

  quran-fatiha   : Al-Fatiha, both verse blocks (markers 1..7)
  quran-baqarah  : verbatim excerpt of Al-Baqarah verses 1..5
  quran-nur      : verbatim excerpt of Surah An-Nur verses 1..5
  masar-prose    : two classical prose paragraphs from masar-al-shia

across three target scripts: English (Latin), Persian (Arabic/Persian), Chinese
(CJK). Model calls are strict (one selected model, no silent fallback) and saved
incrementally so the run can be resumed after a restart.

  python3 benchmarks/run_opencode_free_vs_go.py --dry-run
  python3 benchmarks/run_opencode_free_vs_go.py --workers 4
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ORG = Path("/home/seyal/Eshia")
sys.path.insert(0, str(ORG / "tools"))
import aiclient  # noqa: E402
import bookio  # noqa: E402
import translate as T  # noqa: E402
from glossary import load_merged  # noqa: E402
from textutil import strip_tashkeel  # noqa: E402

BOOKS = Path("/home/seyal/Eshia-books")
QURAN = BOOKS / "quran-karim"
MASAR = BOOKS / "masar-al-shia"
OUT = Path(__file__).with_name("opencode-free-vs-go-results.json")

# 12 Free models (10 on the OpenCode free/Zen provider + 2 *-free on go)
FREE_MODELS = [
    ("opencode", "big-pickle"),
    ("opencode", "deepseek-v4.1-flash-free"),
    ("opencode", "flint-v1.1-free"),
    ("opencode", "hy4-flash-free"),
    ("opencode", "iceman-free"),
    ("opencode", "mimo-v2.6-flash-free"),
    ("opencode", "muse-ember-1.1-free"),
    ("opencode", "nemotron-3.5-lightning-free"),
    ("opencode", "nemotron-3.5-super-vl-free"),
    ("opencode", "subq-savant-1.4-free"),
    ("opencode-go", "iceman-contributor-free"),
    ("opencode-go", "subq-savant-1.4-free"),
]
GO_MODELS = [
    ("opencode-go", "qwen3.8-flash"),
    ("opencode-go", "mimo-v2.6-flash"),
    ("opencode-go", "deepseek-v4.1-flash"),
    ("opencode-go", "glm-5.3-flash"),
]
MODELS = [(f"{p}/{m}", p, m, "free") for p, m in FREE_MODELS] + \
         [(f"{p}/{m}", p, m, "go") for p, m in GO_MODELS]
LANGS = ["en", "fa", "zh"]
TIMEOUT = 300


def quran_book() -> tuple[dict, str]:
    for lang in ("ar", "fa"):
        try:
            return bookio.load_book(QURAN, lang), lang
        except Exception:                                # noqa: BLE001
            continue
    raise SystemExit("quran-karim content missing")


def verse_excerpt(text: str, last_marker: int) -> str:
    """Verbatim prefix ending at the right edge of marker `(last_marker)`."""
    for m in re.finditer(rf"\({last_marker}\)", text):
        return text[:m.end()].rstrip()
    raise ValueError(f"marker ({last_marker}) not found")


def build_samples() -> tuple[list[dict], dict[str, list[dict]]]:
    qbook, qlang = quran_book()
    mbook = bookio.load_book(MASAR, "ar")
    qterms, qpolicy, _ = load_merged(QURAN)
    mterms, mpolicy, _ = load_merged(MASAR)

    def qitem(ci: int, bi: int, excerpt: str | None = None):
        blk = qbook["chapters"][ci]["blocks"][bi]
        gi = T.gi_of(qbook, ci, bi)
        if excerpt is not None:
            item = {"i": gi, "t": strip_tashkeel(excerpt)}
        else:
            item = T.payload_for([(gi, blk)])
            item = json.loads(item)[0]
        return item

    samples = []
    # 1. Al-Fatiha (ch index 2, blocks 1 and 2 = both verse paragraphs)
    fatiha_items = [qitem(2, 1), qitem(2, 2)]
    samples.append({
        "label": "quran-fatiha", "repo": str(QURAN), "lang": qlang,
        "items": fatiha_items, "terms": qterms, "policy": qpolicy,
        "source_blocks": {i["i"]: i["t"] for i in fatiha_items},
        "source_footnotes": {i["i"]: [{"ref": f["r"], "text": f.get("t", "")}
                                     for f in i.get("f", [])]
                             for i in fatiha_items},
        "char_count": sum(len(i["t"]) for i in fatiha_items),
    })
    # 2. Al-Baqarah verses 1..5 (gi 20, verbatim excerpt)
    btext = qbook["chapters"][3]["blocks"][2]["text"]
    bitem = qitem(3, 2, verse_excerpt(btext, 5))
    samples.append({
        "label": "quran-baqarah", "repo": str(QURAN), "lang": qlang,
        "items": [bitem], "terms": qterms, "policy": qpolicy,
        "source_blocks": {bitem["i"]: bitem["t"]},
        "source_footnotes": {bitem["i"]: [{"ref": f["r"],
                                           "text": f.get("t", "")}
                                          for f in bitem.get("f", [])]},
        "char_count": len(bitem["t"]),
    })
    # 3. An-Nur verses 1..5 (ch index 25, gi 295, verbatim excerpt)
    ntext = qbook["chapters"][25]["blocks"][2]["text"]
    nitem = qitem(25, 2, verse_excerpt(ntext, 5))
    samples.append({
        "label": "quran-nur", "repo": str(QURAN), "lang": qlang,
        "items": [nitem], "terms": qterms, "policy": qpolicy,
        "source_blocks": {nitem["i"]: nitem["t"]},
        "source_footnotes": {nitem["i"]: [{"ref": f["r"],
                                           "text": f.get("t", "")}
                                          for f in nitem.get("f", [])]},
        "char_count": len(nitem["t"]),
    })
    # 4. Classical prose from masar-al-shia (chapter index 14, blocks 1,2)
    mitems, msrc = [], {}
    for bi in (1, 2):
        gi = T.gi_of(mbook, 14, bi)
        mitems.extend(json.loads(T.payload_for([(gi, mbook["chapters"][14]["blocks"][bi])])))
        msrc[gi] = mbook["chapters"][14]["blocks"][bi]["text"]
    samples.append({
        "label": "masar-prose", "repo": str(MASAR), "lang": "ar",
        "items": mitems, "terms": mterms, "policy": mpolicy,
        "source_blocks": msrc,
        "source_footnotes": {i["i"]: [{"ref": f["r"], "text": f.get("t", "")}
                                      for f in i.get("f", [])]
                             for i in mitems},
        "char_count": sum(len(i["t"]) for i in mitems),
    })
    return samples, {s["label"]: [dict(i) for i in s["items"]] for s in samples}


def make_prompt(sample: dict, lang: str) -> str:
    texts = [i["t"] for i in sample["items"]]
    gblock = T.glossary_block_for(sample["terms"], texts, lang)
    fixed = T.fixed_block(sample["terms"], lang)
    style = T.style_block(sample["policy"])
    system = T.SYSTEM_TEMPLATE.format(src="ar", target=lang,
                                      glossary=gblock, fixed=fixed, style=style)
    payload = json.dumps(sample["items"], ensure_ascii=False, indent=1)
    return system + "\n" + T.TASK_TEMPLATE.format(payload=payload)


def evaluate(sample: dict, lang: str, text: str | None) -> dict:
    out = {"json_ok": False, "json_error": None, "items_expected":
           len(sample["items"]), "items_got": 0, "indices_exact": False,
           "markers_preserved": False, "digits_preserved": False,
           "qa_flags": 0, "qa_details": [], "output_words": 0,
           "output_chars": 0, "translations": {}}
    if not text:
        return out
    out["output_chars"] = len(text)
    out["output_words"] = len(text.split())
    expected = {i["i"] for i in sample["items"]}
    try:
        parsed = T.parse_response(text, expected)
    except Exception as exc:                             # noqa: BLE001
        out["json_error"] = f"{type(exc).__name__}: {exc}"[:300]
        return out
    out["json_ok"] = True
    out["items_got"] = len(parsed)
    out["indices_exact"] = set(parsed) == expected
    markers_ok = digits_ok = True
    marker_re = re.compile(r"\((\d{1,3})\)")
    digit_re = re.compile(r"\d+")
    for idx, item in enumerate(sample["items"]):
        gi = item["i"]
        got = parsed.get(gi)
        src = sample["source_blocks"].get(gi, item["t"])
        if not got:
            markers_ok = digits_ok = False
            continue
        tgt = got.get("t", "")
        out["translations"][str(gi)] = tgt
        sm, tm = marker_re.findall(src), marker_re.findall(tgt)
        if sm != tm:
            markers_ok = False
        if digit_re.findall(src) != digit_re.findall(tgt):
            digits_ok = False
        fake = {"text": src,
                "footnotes": sample.get("source_footnotes", {}).get(gi, [])}
        # qa_segment compares source footnotes by `ref`; payload items use r/t
        probs = T.qa_segment(fake, got, lang, sample["terms"])
        if probs:
            out["qa_flags"] += len(probs)
            out["qa_details"].append(f"#{gi}: {'; '.join(probs)[:200]}")
    out["markers_preserved"] = markers_ok
    out["digits_preserved"] = digits_ok
    return out


def call_strict(prompt: str, provider: str, model: str
                ) -> tuple[str | None, float, int, str | None]:
    last = None
    t0 = time.monotonic()
    for attempt in range(1, 3):
        try:
            text = aiclient._call(prompt, provider, model, timeout=TIMEOUT)
            if not text or not text.strip():
                raise aiclient.AIError("blank completion")
            return text, round(time.monotonic() - t0, 1), attempt, None
        except Exception as exc:                          # noqa: BLE001
            last = f"{type(exc).__name__}: {str(exc)[:240]}"
            if attempt < 2:
                time.sleep(8)
    return None, round(time.monotonic() - t0, 1), 2, last


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--only", help="one model provider/id or sample label")
    ap.add_argument("--fresh", action="store_true",
                    help="ignore and replace previous results")
    a = ap.parse_args()

    samples, _ = build_samples()
    if a.dry_run:
        for s in samples:
            print(f"  {s['label']:16} items={len(s['items'])} "
                  f"chars={s['char_count']} markers="
                  f"{sum(len(re.findall(r'\\((\\d+)\\)', i['t'])) for i in s['items'])}")
        print(f"  models: {len(MODELS)} ({sum(1 for m in MODELS if m[3]=='free')} free, "
              f"{sum(1 for m in MODELS if m[3]=='go')} go) x {len(samples)} samples "
              f"x {len(LANGS)} langs = {len(MODELS)*len(samples)*len(LANGS)} calls")
        return

    results = {"meta": {"free_models": [m[0] for m in MODELS if m[3]=='free'],
                        "go_models": [m[0] for m in MODELS if m[3]=='go'],
                        "languages": LANGS,
                        "samples": [{"label": s["label"],
                                     "repo": s["repo"], "items": len(s["items"]),
                                     "chars": s["char_count"]}
                                    for s in samples]},
               "runs": []}
    if a.fresh and OUT.exists():
        OUT.unlink()
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8"))
            if isinstance(old.get("runs"), list):
                results["runs"] = old["runs"]
        except Exception:                                 # noqa: BLE001
            pass
    done = {(r["model"], r["sample"], r["lang"]) for r in results["runs"]}
    tasks = []
    for model_name, provider, mid, group in MODELS:
        for s in samples:
            for lang in LANGS:
                key = (model_name, s["label"], lang)
                if key in done:
                    continue
                if a.only and a.only not in (model_name, s["label"]):
                    continue
                tasks.append((model_name, provider, mid, group, s, lang))
    print(f"[bench] {len(tasks)} pending / {len(MODELS)*len(samples)*len(LANGS)} total",
          flush=True)
    lock = threading.Lock()
    t_all = time.monotonic()

    def run_one(task):
        model_name, provider, mid, group, s, lang = task
        prompt = make_prompt(s, lang)
        text, secs, attempts, err = call_strict(prompt, provider, mid)
        ev = evaluate(s, lang, text)
        rec = {
            "model": model_name, "provider": provider, "model_id": mid,
            "group": group, "sample": s["label"], "lang": lang,
            "latency_s": secs, "attempts": attempts, "error": err,
            "raw_output": text, **ev,
        }
        with lock:
            results["runs"].append(rec)
            OUT.write_text(json.dumps(results, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            n = len(results["runs"])
            ok = "OK" if (ev["json_ok"] and not err) else "FAIL"
            print(f"[bench {n}/{len(MODELS)*len(samples)*len(LANGS)}] "
                  f"{model_name} | {s['label']}/{lang} -> {ok} "
                  f"{secs}s json={ev['json_ok']} markers={ev['markers_preserved']} "
                  f"{('ERR='+err[:80]) if err else ''}", flush=True)

    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        futs = [pool.submit(run_one, t) for t in tasks]
        for f in as_completed(futs):
            f.result()
    print(f"[bench] done in {(time.monotonic()-t_all)/60:.1f} min -> {OUT}",
          flush=True)


if __name__ == "__main__":
    main()
