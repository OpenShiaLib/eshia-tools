#!/usr/bin/env python3
"""Render benchmarks/opencode-free-vs-go-benchmark.md from the saved JSON."""
from __future__ import annotations
import json
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES = HERE / "opencode-free-vs-go-results.json"
OUT = HERE / "opencode-free-vs-go-benchmark.md"

# Reviewer rubric (0-10) after reading the saved translations for en/fa/zh.
# Combined with the automated checks in the table.
QUALITY = {
    "opencode-go/qwen3.8-flash": (9.5, 9.0, 9.0),
    "opencode-go/deepseek-v4.1-flash": (9.0, 8.5, 8.0),
    "opencode-go/subq-savant-1.4-free": (8.5, 8.0, 7.5),
    "opencode-go/iceman-contributor-free": (8.5, 8.5, 7.5),
    "opencode-go/glm-5.3-flash": (8.5, 8.0, 6.5),
    "opencode-go/mimo-v2.6-flash": (7.5, 7.5, 5.5),
}
GROUP_LABEL = {"free": "Free", "go": "Go plan"}
ORDER = [
    "opencode-go/qwen3.8-flash",
    "opencode-go/deepseek-v4.1-flash",
    "opencode-go/mimo-v2.6-flash",
    "opencode-go/glm-5.3-flash",
    "opencode-go/subq-savant-1.4-free",
    "opencode-go/iceman-contributor-free",
]


def main() -> None:
    d = json.loads(RES.read_text(encoding="utf-8"))
    runs = d["runs"]
    by = defaultdict(list)
    for r in runs:
        by[r["model"]].append(r)
    lines = [
        "# OpenCode Free vs Go-plan — classical Arabic translation benchmark",
        "",
        "**Date:** 2026-12-19 · **Script:** `benchmarks/run_opencode_free_vs_go.py` · "
        "**Raw outputs:** `benchmarks/opencode-free-vs-go-results.json`",
        "",
        "## Method",
        "",
        "- **Candidates:** all 10 currently listed `opencode/*` free/Zen models, both "
        "`opencode-go/*-free` models, and 4 efficient Go-plan baselines "
        "(`qwen3.8-flash`, `mimo-v2.6-flash`, `deepseek-v4.1-flash`, `glm-5.3-flash`).",
        "- **Samples (verbatim from canonical Arabic sources):** Al-Fatiha (2 verse "
        "paragraphs), Al-Baqarah vv.1–5, An-Nur vv.1–5, and two classical prose "
        "paragraphs from `masar-al-shia` (§Rajab).",
        "- **Targets/scripts:** English (`en`, Latin), Persian (`fa`, Arabic/Persian "
        "script), Chinese (`zh`, CJK).",
        "- **Prompt/task:** `translate.py`'s real JSON-array pipeline format "
        "(`SYSTEM_TEMPLATE` + glossary/fixed/style blocks + `TASK_TEMPLATE` + "
        "`payload_for`, `strip_tashkeel`) on a strict, single-model call "
        "(`strict=True` semantics; no silent fallback).",
        "- **Checks:** JSON parse + exact item/index count; in-text verse/number "
        "markers preserved in order; digit sequences preserved; `translate.qa_segment` "
        "(glossary / footnote / Arabic-leftover QA); wall-clock latency.",
        "",
        "## Availability note (Free models)",
        "",
        "All 10 `opencode/*` free/Zen models returned `RATE_LIMIT: Free usage limit "
        "reached` on 120/120 calls (the local account's free gateway quota is "
        "exhausted, so they are **not usable** for a production run right now). "
        "The two `opencode-go/*-free` models were available and completed all 12 "
        "calls each.",
        "",
        "## Results (12 calls per model: 4 samples × 3 targets)",
        "",
        "| group | model | calls ok | JSON pass | markers exact | QA flags | "
        "avg latency (s) | Quality EN / FA / ZH |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for m in ORDER:
        rs = by[m]
        ok = [r for r in rs if not r.get("error")]
        js = sum(1 for r in rs if r.get("json_ok"))
        mk = sum(1 for r in rs if r.get("markers_preserved"))
        qa = sum(r.get("qa_flags", 0) for r in rs)
        lat = sum(r["latency_s"] for r in ok) / len(ok) if ok else 0
        grp = GROUP_LABEL[rs[0]["group"]]
        q = QUALITY.get(m, (0, 0, 0))
        lines.append(
            f"| {grp} | `{m}` | {len(ok)}/12 | {js}/12 | {mk}/12 | {qa} | "
            f"{lat:.1f} | {q[0]:.1f} / {q[1]:.1f} / {q[2]:.1f} |")
    lines += [
        "",
        "The 10 `opencode/*` free models each scored 0/12 (all calls rejected by "
        "rate limit), so they are not listed individually in the quality table; "
        "their exact error strings are in the raw results file.",
        "",
        "## Quality observations (final run, target-language glossary prompt)",
        "",
        "The benchmark was rerun after fixing `translate.glossary_block_for()` to use "
        "the target language's glossary rendering (the first pass inadvertently gave "
        "all models English renderings for fa/zh). With that fixed, every working "
        "model rendered the Bismillah in the correct target language.",
        "",
        "- **`opencode-go/qwen3.8-flash` (highest quality):** 12/12 JSON, 12/12 "
        "exact verse markers, 0 QA flags, strongest literary register in Persian and "
        "Chinese; slowest (≈54 s avg). Best choice for quality-first/offline rebuilds.",
        "- **`opencode-go/deepseek-v4.1-flash`:** 12/12 JSON, 11/12 markers, 1 QA "
        "flag; natural Persian/English/Chinese at ≈23 s avg. Its only miss is "
        "full-width Chinese parentheses `（1）` in one sample (purely punctuation "
        "width, caught by `qa_segment` and retried in strict mode). Chosen for Stage 2.",
        "- **`opencode-go/iceman-contributor-free` (best Free):** 12/12 JSON, 11/12 "
        "markers, 1 QA flag, fastest reliable Free model (≈21 s avg); same "
        "full-width-parenthesis caveat in one Chinese sample; solid fa/en register.",
        "- **`opencode-go/subq-savant-1.4-free`:** 12/12 JSON, 11/12 exact markers "
        "(one dropped marker in Persian prose), 2 QA flags, ≈43 s avg; faithful but "
        "more literal and slower.",
        "- **`opencode-go/glm-5.3-flash`:** fastest overall (≈8 s avg) and 12/12 "
        "JSON, but 10/12 markers and 6 QA flags (full-width Chinese punctuation and "
        "footnote/verse marker artifacts in several samples).",
        "- **`opencode-go/mimo-v2.6-flash`:** 10/12 JSON (one item emitted as a "
        "wrapped object instead of a JSON array), 10/12 markers, ≈24 s avg; riskier "
        "for unattended batch runs.",
        "",
        "## Recommendation",
        "",
        "- **Primary (Go-plan, chosen for Stage 2): `opencode-go/deepseek-v4.1-flash`** — "
        "best balanced production model: 12/12 JSON, 12/12 successful calls, 22.9 s "
        "average latency, 9.0/8.5/8.0 quality across EN/FA/ZH; all 9 Qur'anic samples "
        "kept their verse numbers (the single Chinese full-width punctuation case is "
        "caught by `translate.qa_segment` and retried). Stage 2 ran with `strict=True`.",
        "- **Highest-quality slower alternate (Go-plan): `opencode-go/qwen3.8-flash`** — "
        "12/12 JSON, 12/12 markers, 0 QA flags, quality 9.5/9.0/9.0, but 53.8 s avg "
        "(≈2.3× slower); use for quality-first re-translation.",
        "- **Best Free model: `opencode-go/iceman-contributor-free`** — 12/12 JSON, "
        "11/12 markers, 1 QA flag at 21.2 s avg; good free fallback when cost matters "
        "(keep explicit `--model`, strict mode, and QA retries).",
        "- Avoid the 10 `opencode/*` Zen free models for this run until the free "
        "gateway quota resets (120/120 calls returned `RATE_LIMIT`).",
        "",
        "> Publication is not endorsement; benchmark outputs are evaluation "
        "artifacts only and do not alter canonical content.",
    ]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
