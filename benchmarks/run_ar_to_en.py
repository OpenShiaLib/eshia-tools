#!/usr/bin/env python3
"""Arabic -> English literary-translation benchmark.

Three diverse paragraphs from content/ar/book.json, four models, one shared
prompt. Records wall-clock latency and the RAW model output with no manual
editing, then writes results to benchmarks/ar-to-en-results.json.

Nothing here touches the book: samples are selected verbatim, in order, and
grouped only by taking consecutive blocks from the same chapter.
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

OC = "/home/seyal/.config/ai.opencode.desktop/cli/2.4.4-x64/opencode-cli"
REPO = Path("/home/seyal/Eshia-books/masar-al-shia")
OUT = Path(__file__).with_name("ar-to-en-results.json")

MODELS = [
    ("opencode-go", "qwen3.8-flash"),
    ("opencode-go", "subq-savant-1.4-free"),
    ("opencode-go", "beam-contributor"),
    ("opencode-go", "iceman-contributor-free"),
]

# (label, chapter index, [block indices], what the sample exercises)
SAMPLES = [
    ("sample-1-literary", 14, [1, 2],
     "Literary / descriptive prose: epithet and etymology (الشهر الأصم), "
     "triple parallel negation, and the triadic hadith formulation."),
    ("sample-2-complex", 3, [68, 69, 70],
     "Complex conceptual prose: long compound sentences, nested relative "
     "clauses and pronoun references, abstract fiqh vocabulary, "
     "parenthetical notes and numeric reference markers."),
    ("sample-3-narrative", 10, [2, 3],
     "Fluent narrative with reported speech and emotion — tests idiomatic "
     "English and story tone."),
]

PROMPT = """\
Translate the following Arabic text into natural, idiomatic, literary English.

Requirements:
- Faithful to the Arabic: no omission and no addition. Everything in the source \
must appear in the translation, including numbers and reference markers in \
parentheses.
- Preserve the paragraph structure exactly as given (one source paragraph = one \
English paragraph).
- Where culture-specific or historical terms occur, find precise equivalents; \
do not paraphrase them away.
- Output ONLY the English translation. No preamble, no introduction, no \
explanation, no commentary, no notes, no headings.

<ARABIC>
{text}
</ARABIC>"""


def call(prompt: str, provider: str, model: str, timeout: int = 420):
    """POST to the local OpenCode service. Returns (text, seconds, attempts)."""
    body = json.dumps({
        "prompt": prompt,
        "model": {"providerID": provider, "id": model},
    })
    last = ""
    for attempt in range(1, 6):
        t0 = time.monotonic()
        try:
            p = subprocess.run(
                [OC, "api", "post", "/api/experimental/generate/text",
                 "--data", body],
                capture_output=True, text=True, timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            last = f"timeout after {timeout}s"
            time.sleep(15 * attempt)
            continue
        secs = time.monotonic() - t0
        out = (p.stdout or "").strip() or (p.stderr or "").strip()
        if not out:
            last = "empty response"
            time.sleep(15 * attempt)
            continue
        try:
            data = json.loads(out)
        except json.JSONDecodeError:
            last = out[:300]
            time.sleep(15 * attempt)
            continue
        if "data" in data and isinstance(data["data"], dict) \
                and "text" in data["data"]:
            return data["data"]["text"], round(secs, 1), attempt
        last = json.dumps(data, ensure_ascii=False)[:300]
        if "_tag" in data and data["_tag"] in ("RateLimitError",):
            time.sleep(60 * attempt)
            continue
        # ModelNotFoundError right after a config reload is transient
        time.sleep(20 * attempt)
    raise RuntimeError(f"{provider}/{model}: giving up — {last}")


def main() -> None:
    book = json.loads((REPO / "content/ar/book.json").read_text(encoding="utf-8"))

    samples = []
    for label, ci, idxs, why in SAMPLES:
        # indices address the chapter's raw block list, exactly as the
        # selection pass enumerated it — do not filter before indexing
        raw = book["chapters"][ci]["blocks"]
        texts = []
        for i in idxs:
            b = raw[i]
            assert isinstance(b, dict) and b.get("type") == "p", \
                f"{label}: block {i} is {b.get('type') if isinstance(b, dict) else type(b)}"
            texts.append(b["text"])
        joined = "\n\n".join(texts)
        samples.append({
            "label": label,
            "chapter": book["chapters"][ci]["title"],
            "chapter_id": book["chapters"][ci]["id"],
            "blocks": idxs,
            "arabic": joined,
            "arabic_words": len(joined.split()),
            "paragraphs": len(texts),
            "exercises": why,
        })
        print(f"[sample] {label}: {len(texts)} paragraph(s), "
              f"{len(joined.split())} words", flush=True)

    results = {"source": str(REPO), "prompt": PROMPT,
               "samples": samples, "runs": []}

    for provider, model in MODELS:
        for s in samples:
            prompt = PROMPT.format(text=s["arabic"])
            print(f"[run] {provider}/{model} <- {s['label']} ...", flush=True)
            try:
                text, secs, attempts = call(prompt, provider, model)
                err = None
            except RuntimeError as e:
                text, secs, attempts, err = "", None, 5, str(e)
            results["runs"].append({
                "model": f"{provider}/{model}",
                "sample": s["label"],
                "latency_s": secs,
                "attempts": attempts,
                "error": err,
                "translation": text,
                "output_words": len(text.split()) if text else 0,
            })
            print(f"    -> {secs}s, {len(text.split())} words, "
                  f"attempts={attempts}" + (f" ERROR={err}" if err else ""),
                  flush=True)
            OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2),
                           encoding="utf-8")

    print(f"[done] {len(results['runs'])} runs -> {OUT}", flush=True)


if __name__ == "__main__":
    main()
