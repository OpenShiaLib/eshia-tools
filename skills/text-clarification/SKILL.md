---
name: text-clarification
description: Make a classical Arabic/Persian book read fluently — expand cryptic editorial sigla like "في ب و ج", make reference numbers self-explanatory, and rejoin paragraphs that a page break cut in half. Use when the text looks buggy, fragmented, or opaque to a reader, and when deciding what may be clarified versus what must never be touched.
---

# Text clarification — make it readable, not "corrected"

Read [`../../PURPOSE.md`](../../PURPOSE.md) first. This skill operates inside a
narrow carve-out from its "reproduce verbatim" rule, and the boundary below is
the whole point of the skill.

## The problem this solves

A raw EPUB of a scholarly edition carries **the editor's apparatus as if it
were the book's own text**:

- `في ب و ج " ويسره من طاعته "` — a manuscript siglum. To a reader it is
  noise; it actually means *the reading in manuscripts (b) and (j) is
  "…"*.
- `سنة (389)`, `4: 65`, `حديث 1` — Hijri year, volume:page, hadith number.
  Useful as references, meaningless as prose.
- `1- (1) في ب و ج …` — the same note printed twice (once in the margin
  apparatus, once in the body).

Result: the page reads like a **broken conversion**, and in translation the
confusion is amplified — an AI handed `في ب و ج` has nothing to translate.

## What MAY be changed (clarification)

1. **Sigla expansion.** Replace an opaque siglum with its meaning, in the
   language of the text:
   `في ب و ج` → `في النسختين (ب) و (ج) من المخطوطات`
   Keep the manuscript letters themselves — they are the citation key.

2. **Reference numbers made self-explanatory.**
   `سنه (389)` → `سنة 389 هـ` · `4: 65` → `المجلد 4، ص 65`
   The number is never dropped; only its frame becomes explicit.

3. **De-duplication.** A note printed twice (body paragraph *and* attached
   footnote) is kept once. Prefer the attached footnote; drop the body copy.

4. **Paragraph reflow.** Rejoin a paragraph that a page/file boundary split
   mid-sentence. The original print page stays citable — it moves into the
   merged paragraph's `pages` field instead of breaking the flow.

5. **Conversion debris.** `Unknown`, `undefined`, stray dashes, doubled
   spaces, control characters — delete.

## What must NEVER change

- **Doctrinal content:** hadith wording, Qur'an verses, theological claims,
  the author's argument, praise or criticism of anyone.
- **Names** of persons, places, books, and isnad (transmission-chain) links.
- **Numbers that carry meaning**: hadith numbering, verse numbers, dates
  that are part of the narrative, counts.
- **Nothing may be added** that the source did not say — no explanations, no
  glosses, no "i.e.".

If a clarification would require *interpreting* the author's meaning rather
than *unpacking the editor's shorthand*, stop and report it instead.

## The rule that keeps this safe

Every change must be **mechanical, reversible, and accounted for**:

- implemented as a **dictionary of exact string replacements** or a
  deterministic rule — never as free-form rewriting by a model;
- logged in `content/<lang>/clarify.log` with before → after for each rule;
- the ledger must show that **no token disappeared** unless it was a recorded
  duplicate or conversion debris.

A model may *propose* entries for the dictionary. It must never apply
unrecorded edits.

## Paragraph reflow rule

A paragraph `A` may be joined with paragraph `B` only when **all** hold:

1. `A` does not end with sentence-final punctuation (`. ! ? : … »` or Arabic
   equivalents), **and**
2. only a `page` or `hr` block sits between them, **and**
3. `B` does not begin a new unit (no `باب`/`فصل` heading, no `قال`/`روى`
   opening a fresh report, no numbered list start), **and**
4. joining does not exceed ~1200 characters.

Then: `A + B` become one `p`, and the consumed `page` marker's number is
recorded as `pages: [n]` on that paragraph so citations still resolve.

If any condition fails, leave both paragraphs alone and record the pair as a
suspect in the log — a false merge is far more expensive than a visible break.

## Verification after clarifying

```bash
python3 tools/preprocess.py --repo <r> --dry-run   # read the ledger first
python3 tools/preprocess.py --repo <r>
python3 tools/qa_source.py   --repo <r>            # Blocking must stay 0
python3 tools/pipeline.py publish --repo <r>       # only if QA is clean
```

Then **look at the output**: render a page of the PDF and read it. The test
for this skill is whether an unfamiliar reader can follow the sentence — not
whether the diff is small.
