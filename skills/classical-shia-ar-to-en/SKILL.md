---
name: classical-shia-ar-to-en
description: Translate classical Arabic source books (Shi'i hadith, fiqh and kalaam prose) into literary English using the dual-layer text pipeline — master keeps the tashkeel, the API copy does not. Use when running or reviewing an ar-to-en translation, choosing a model, deciding how honorifics versus titles are rendered, validating a chapter, or when someone asks to build the outputs before a translation has been reviewed.
---

# Arabic → English for classical Shi'i texts

Read [`../../AGENTS.md`](../../AGENTS.md) first — **rule 9 (dual-layer text)**
and **rule 8 (reading flow)** are the ones this skill leans on — and
[`../../SCHEMA.md`](../../SCHEMA.md) for the contract of
`content/<lang>/book.json`.

## 1. Model and settings

The model is a **measured choice**, not a default. `benchmarks/ar-to-en-benchmark.md`
ran four models over three samples (literary, complex, narrative):

| model | mean latency | notes |
|---|---:|---|
| **`iceman-contributor-free`** | 77.6s | **selected** — the most idiomatic English of the four; the only one that untangled the hardest idiom without help |
| `beam-contributor` | 18.0s | 10.3× faster, but two real errors in 373 source words |
| `subq-savant-1.4-free` | 129.6s | most literal |
| `qwen3.8-flash` | 185.6s | baseline; latency varied 3.8× between runs |

Run it with the model named explicitly:

```bash
python3 tools/translate.py --repo <repo> --lang en \
        --model opencode-go/iceman-contributor-free
```

- **Always pass `--model`.** With a model named, `aiclient.generate(...,
  strict=True)` retries transient API failures (rate limit, timeout, blank
  completion) on *that* model and **never substitutes another one**. Without
  it the client falls back down the chain, which would hand back output from
  a model that was never evaluated.
- Retry ladder: `translate.py --retries N` (batch-level, re-asks with the
  defects spelled out) inside `aiclient.generate(retries=4)` (call-level,
  with 60s × attempt backoff on `RATE_LIMIT`).
- `--limit N` for a smoke run; `--status` to print coverage without calling
  the API.

## 2. The dual-layer rule (AGENTS.md rule 9)

Two layers, never mixed:

- **Layer 1 — master.** `content/ar/book.json` keeps the Arabic with its
  **full tashkeel** and is never rewritten. Every build reads this.
- **Layer 2 — API copy.** `textutil.strip_tashkeel()` removes harakat only on
  the string handed to the model, because vocalisation roughly doubles token
  cost and the model does not need it.

**Red line.** `strip_tashkeel` deletes *only* `U+064B..U+065F` and `U+0670`.
It must never touch or fold a base letter — the translator needs
`أ إ ؤ ئ ة ى` exactly as written to recover the right meaning. Verify with:

```bash
python3 tools/textutil.py     # prints the red-line result
```

`glossary.normalize` (which *does* fold `أ→ا`, `ة→ه`, `ى→ي`) exists purely for
**matching** glossary terms. It is used by `find_spans()` and is never applied
to stored text.

## 3. Prompt and style

The prompt is assembled by `tools/translate.py` and is deliberately rigid:

- `SYSTEM_TEMPLATE` — role, 8 mandatory rules, the glossary, the fixed
  honorific/title table, and the style policy.
- `TASK_TEMPLATE` — return a JSON array of the **same length and order** as
  the input, `{i, t, f?}` per element.

Style requirements, all enforced downstream:

1. **Idiomatic, literary English** that is fully faithful — no omission, no
   addition, no modernising, no summarising, no "improving" the argument.
2. **One Arabic paragraph = one English paragraph.** Paragraph structure is
   carried by block indices, not by the model's discretion.
3. **Every numeric marker survives**, especially parenthesised footnote
   references `(1)`, `(2)`.
4. **Technical fiqh / historical / narrated terms transfer exactly** — no
   simplification, no dropping the specialised sense.
5. **No commentary, no preamble, no notes, no speaker labels.** Output is the
   JSON array and nothing else.

## 4. Mandatory glossary: honorifics versus titles

The distinction is grammatical, and it is why the two groups are formatted
differently:

- **Honorific blessings are insertions.** They interrupt the clause rather
  than belong to it, so they are set **in parentheses** — the parentheses are
  what keeps them from being read as part of the sentence.
- **Titles and fixed terms are nouns.** They sit in the sentence as subject,
  object or apposition, so they take **no parentheses**.

Both groups live in `glossary/global.yml` under `always: true`, which is what
makes `fixed_block()` inject them into **every** prompt rather than only into
batches where matching happened to find them. One source of truth: the prompt
and `qa_segment` cannot drift apart.

| honorifics → always parenthesised | | titles / terms → never parenthesised |
|---|---|---|
| `صلى الله عليه وآله` → `(may God bless him and his Household)` | | `أمير المؤمنين` → `the Commander of the Faithful` |
| `عليه السلام` → `(peace be upon him)` | | `رسول الله` → `the Messenger of God` |
| `عليها السلام` → `(peace be upon her)` | | `الهجرة` → `Hijra` *(never "migration")* |
| `عليهم السلام` → `(peace be upon them)` | | `الجاهلية` → `Age of Ignorance` |
| `عز وجل` → `(Mighty and Majestic)` | | `القرآن المبين` → `Manifest Qur'an` |
| `تعالى` → `(Most High)` | | `الشهر الأصم` → `Deaf Month (al-Shahr al-Asamm)` |
| | | `أهل النقل` → `people of transmission` |
| | | `روي عن` → `it has been narrated from` |

To add a term: put it in `glossary/global.yml` with `always: true` and a
`render` map covering the target languages. Do not hardcode it in the prompt.

## 5. Validation

`qa_segment()` runs per segment and `run_batch()` acts on the result:

| check | catches |
|---|---|
| footnote count and `ref` per footnote | dropped or invented notes |
| `DIGIT_RE` — every digit, in order | lost hadith numbers, lost years |
| **`MARKER_RE` = `\((\d{1,3})\)`** | a lost `(1)` … strictly numeric, so a parenthesised honorific can never satisfy or break it |
| Arabic characters left in a Latin-script target | untranslated leftovers |
| glossary compliance, case-insensitive | a term rendered off-spec |
| near-empty text, leaked JSON | catastrophic failures |

On any defect the batch is **regenerated automatically**: the prompt is
re-sent with `YOUR PREVIOUS ATTEMPT HAD DEFECTS: … Fix them`. On the last
attempt the result is kept and **flagged**, never silently dropped — a flag
is visible in the run summary, so read it.

Before anything is written, `verify_alignment()` proves that

- every English block sits on the same `(chapter, block)` slot as its Arabic,
- chapter ids, titles, order and block counts match,
- non-translatable blocks (`page`, `hr`, `image`) pass through byte-identical,
- no text vanished without an `_untranslated` flag,

and `translate.py` fingerprints `content/ar/book.json` before the run,
refusing to publish if the master changed underneath it. **If alignment fails
the output is not written.**

Manual spot check for one chapter:

```bash
python3 - <<'PY'
import json, pathlib, re
ar = json.loads(pathlib.Path('content/ar/book.json').read_text())
en = json.loads(pathlib.Path('content/en/book.json').read_text())
M = re.compile(r'\((\d{1,3})\)')
for ca, ce in zip(ar['chapters'], en['chapters']):
    pa = [b for b in ca['blocks'] if b.get('type') == 'p']
    pe = [b for b in ce['blocks'] if b.get('type') == 'p']
    print(ca['id'], len(pa), len(pe), 'OK' if len(pa) == len(pe) else 'MISMATCH')
PY
```

## 6. Procedure

1. `python3 tools/pipeline.py status --repo <repo>` — `translate` may only
   run against `published`.
2. Smoke run first: `--limit 6 --model opencode-go/iceman-contributor-free`.
   Read the output before committing to the full book.
3. Full run, then read the summary line: `segments, retries, QA flags,
   failed, untranslated`. **QA flags and failed must both be 0.**
4. Fix, re-run (segments persist in `content/en/segments.json`, so a re-run
   only fills what is missing).
5. **Stop and review with the human before building anything.**

## 7. What must not happen

- **No build** of ConTeXt / Astro / EPUB until the translation has been
  reviewed. Stage order in AGENTS.md is not negotiable.
- **No Persian or third-language output** at this stage — ar → en only.
- **No structural change** to `content/ar/book.json` after translation: it
  shifts block indices and invalidates every segment already paid for.
- **No silent model substitution**, no silent dropping of a flagged segment,
  no manual editing of a translation to make a check pass.
