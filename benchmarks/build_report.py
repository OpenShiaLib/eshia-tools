#!/usr/bin/env python3
"""Assemble benchmarks/ar-to-en-benchmark.md from ar-to-en-results.json.

Layout required by the brief:
  1. per sample: the Arabic original, then the four English translations
     verbatim, each with its measured latency;
  2. at the end: a summary table (speed, stability, API errors) plus
     technical observations.
"""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).parent
RESULTS = HERE / "ar-to-en-results.json"
OUT = HERE / "ar-to-en-benchmark.md"

ORDER = [
    ("opencode-go/qwen3.8-flash", "`qwen3.8-flash`"),
    ("opencode-go/subq-savant-1.4-free", "`SubQ Savant 1.4 Free`"),
    ("opencode-go/beam-contributor", "`Beam Contributor`"),
    ("opencode-go/iceman-contributor-free", "`Iceman Contributor Free`"),
]

SAMPLE_LABEL = {
    "sample-1-literary": "نمونه ۱ — نثر ادبی و توصیفی",
    "sample-2-complex": "نمونه ۲ — جملات پیچیده و مفهومی",
    "sample-3-narrative": "نمونه ۳ — روایت روان / گفت‌وگو",
}


def main() -> None:
    data = json.loads(RESULTS.read_text(encoding="utf-8"))
    runs = {(r["model"], r["sample"]): r for r in data["runs"]}
    samples = data["samples"]

    L: list[str] = []
    a = L.append

    a("# بنچمارک ترجمهٔ عربی به انگلیسی — Arabic → English Translation Benchmark")
    a("")
    a("**کتاب مبدأ:** مسار الشیعة في مختصر تواریخ الشریعة "
      "(`masar-al-shia`) — `content/ar/book.json`")
    a(f"**مسیر مخزن:** `{data['source']}`")
    a("")
    a("این بنچمارک **فقط ارزیابی** است؛ هیچ ترجمهٔ انبوهی اجرا نشده و متن مبدأ "
      "دست‌نخورده است. نمونه‌ها عیناً و بدون هیچ ویرایشی از پاراگراف‌های "
      "متوالیِ همان فصل برداشته شده‌اند.")
    a("")
    a("## پرامپت مشترک (برای هر ۴ مدل یکسان)")
    a("")
    a("```text")
    a(data["prompt"].strip())
    a("```")
    a("")
    a("---")
    a("")

    for s in samples:
        a(f"## {SAMPLE_LABEL[s['label']]}")
        a("")
        a(f"- **فصل:** {s['chapter']} (`{s['chapter_id']}`)")
        a(f"- **حجم:** {s['paragraphs']} پاراگراف · {s['arabic_words']} کلمه")
        a(f"- **چه چیزی را می‌سنجد:** {s['exercises']}")
        a("")
        a("### متن عربی اصلی")
        a("")
        for para in s["arabic"].split("\n\n"):
            a(para)
            a("")
        a("### ترجمهٔ انگلیسی مدل‌ها")
        a("")
        for model, pretty in ORDER:
            r = runs.get((model, s["label"]))
            a(f"#### {pretty}")
            a("")
            if r is None:
                a("> **نتیجه:** اجرا نشد.")
                a("")
                continue
            if r.get("error"):
                a(f"> **خطا:** `{r['error']}` "
                  f"(تلاش‌ها: {r['attempts']})")
                a("")
                continue
            lat = r["latency_s"]
            a(f"> **زمان پاسخ:** {lat} ثانیه · **تعداد تلاش:** "
              f"{r['attempts']} · **خروجی:** {r['output_words']} کلمه")
            a("")
            a("```markdown")
            a(r["translation"].strip())
            a("```")
            a("")
        a("---")
        a("")

    # ---------------------------------------------------------- summary
    a("## جدول خلاصه")
    a("")
    a("| مدل | میانگین زمان (ثانیه) | سریع‌ترین | کندترین | مجموع کلمات خروجی | "
      "خطای API | ثبات |")
    a("|---|---:|---:|---:|---:|---|---|")
    for model, pretty in ORDER:
        rs = [runs[(model, s["label"])] for s in samples
              if (model, s["label"]) in runs]
        ok = [r for r in rs if not r.get("error")]
        errs = [r for r in rs if r.get("error")]
        if ok:
            lats = [r["latency_s"] for r in ok]
            avg = sum(lats) / len(lats)
            words = sum(r["output_words"] for r in ok)
            stability = "۳/۳ کامل" if len(ok) == 3 else f"{len(ok)}/۳"
        else:
            avg, words, stability = 0, 0, "۰/۳"
        err = "—" if not errs else "؛ ".join(
            f"{e['sample']}: {e['error']}" for e in errs)
        a(f"| {pretty} | {avg:.1f} | {min(lats) if ok else '—'} | "
          f"{max(lats) if ok else '—'} | {words} | {err} | {stability} |")
    a("")
    a("### آمار تجمیعی هر نمونه")
    a("")
    a("| نمونه | تعداد پاراگراف | کلمه | مدل‌های موفق | میانگین زمان |")
    a("|---|---:|---:|---:|---:|")
    for s in samples:
        rs = [runs.get((m, s["label"])) for m, _ in ORDER]
        ok = [r for r in rs if r and not r.get("error")]
        avg = (sum(r["latency_s"] for r in ok) / len(ok)) if ok else 0
        a(f"| {SAMPLE_LABEL[s['label']]} | {s['paragraphs']} | "
          f"{s['arabic_words']} | {len(ok)}/۴ | {avg:.1f} |")
    a("")
    a("### مشاهدات فنی")
    a("")
    a("_در پایان این بخش، مشاهدات مربوط به عملکرد فنی مدل‌ها (سرعت، پایداری، "
      "خطاهای API و کیفیت خروجی خام) ثبت می‌شود._")
    a("")

    OUT.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
