// generate-docs.mjs — content/<lang>/book.json  ->  src/content/docs/<lang>/*.md
//
// This is a CONVERTER, not a second source of truth. Everything it writes is
// derived; delete the folder and re-run and you get the same files back.
//
// Rules (see SCHEMA.md):
//   * chapter order comes from the array order and is written to `order`
//   * text is emitted verbatim — only Markdown metacharacters are escaped
//   * page markers stay citation anchors, they are never dropped
//   * footnote markers (N) become real Markdown footnotes when a body exists
//
// Env:
//   ESHIA_REPO   path to the book repository (content/ lives inside it)

import {
  readFileSync, writeFileSync, mkdirSync, rmSync, existsSync,
  copyFileSync, readdirSync,
} from 'node:fs';
import { join, dirname } from 'node:path';

const repo = process.env.ESHIA_REPO;
if (!repo) {
  console.error('[generate-docs] ESHIA_REPO is not set');
  process.exit(1);
}

const SRC = join(repo, 'content');
const OUT = 'src/content/docs';
const PUBLIC_DL = 'public/downloads';


// Reader-facing strings. Everything the site SAYS must be in the language
// being viewed — never Persian on an Arabic page (AGENTS.md).
const UI = {
  ar: {
    chapters: (n) => `${n} فصلاً`,
    pages: (n) => `${n} صفحة طباعية`,
    notes: (n) => `${n} حاشية`,
    dlEpub: 'تنزيل EPUB', dlPdf: 'تنزيل PDF',
    fullToc: (n) => `الفهرست الكامل (${n} فصلاً)`,
    notice: 'هذا النص يُنشر مجردًا كمرجعٍ للبحث، دون أي حكمٍ على محتواه. نشرُه لا يعني التأييدَ ولا التوصيةَ ولا دعوةً إلى الاعتقاد أو العمل.',
    read: 'متن الفصل',
  },
  fa: {
    chapters: (n) => `${n} فصل`,
    pages: (n) => `${n} صفحهٔ چاپی`,
    notes: (n) => `${n} پاورقی`,
    dlEpub: 'دانلود EPUB', dlPdf: 'دانلود PDF',
    fullToc: (n) => `فهرست کامل (${n} فصل)`,
    notice: 'این متن صرفاً به‌عنوان مرجعِ پژوهشی و بدون داوری دربارهٔ محتوای آن منتشر شده است. انتشار آن به معنای تأیید، توصیه یا دعوت به باور یا عمل نیست.',
    read: 'متن فصل',
  },
  ur: {
    chapters: (n) => `${n} فصل`,
    pages: (n) => `${n} صفحاتِ چاپی`,
    notes: (n) => `${n} پاورقی`,
    dlEpub: 'ڈاؤن لوڈ EPUB', dlPdf: 'ڈاؤن لوڈ PDF',
    fullToc: (n) => `مکمل فہرست (${n} فصل)`,
    notice: 'یہ متن صرف تحقیق کے حوالے کے طور پر شائع کیا گیا ہے؛ اس کا شائع کرنا تائید یا ترغیب نہیں۔',
    read: 'متنِ فصل',
  },
  en: {
    chapters: (n) => `${n} chapters`,
    pages: (n) => `${n} print pages`,
    notes: (n) => `${n} footnotes`,
    dlEpub: 'Download EPUB', dlPdf: 'Download PDF',
    fullToc: (n) => `Full contents (${n} chapters)`,
    notice: 'This text is published purely as a research reference, without judgement of its content. Publication is not endorsement, recommendation, or an invitation to believe or to act.',
    read: 'Read chapter',
  },
};
const ui = (lang) => UI[lang] ?? UI.en;

// ---------------------------------------------------------------- helpers

/** Escape everything that could make Markdown reinterpret prose. */
function md(s) {
  return String(s ?? '')
    .replace(/\\/g, '\\\\')
    .replace(/([`*_[\]<>#])/g, '\\$1')
    .replace(/^([+\-]|\d+\.)(\s)/g, '\\$1$2')   // list markers at line start
    .replace(/!(?=\[)/g, '\\!')                 // image syntax
    .replace(/^(\s*)---\s*$/gm, '$1---');       // keep hr only where we put it
}

/** Escapes only what breaks a single line, for frontmatter titles. */
function mdInline(s) {
  return String(s ?? '').replace(/([\\"])/g, '\\$1');
}

// Footnote ids are per-chapter and assigned in document order. The source
// restarts numbering in every section (1, 2, 3 …), so keying on the printed
// ref would merge unrelated notes: a chapter with 49 references ended up with
// only 11 definitions and 38 of them pointed at the wrong text.
let noteSeq = 0;
const nextNoteId = () => `f${++noteSeq}`;

function renderChapter(ch, index) {
  const lines = [];
  const notes = [];   // {uid, text}
  noteSeq = 0;

  lines.push('---');
  lines.push(`title: "${mdInline(ch.title || '—')}"`);
  lines.push(`order: ${index + 1}`);
  lines.push(`description: "${mdInline((ch.title || '').slice(0, 140))}"`);
  lines.push('---');
  lines.push('');

  // Notes attached to the heading itself (verse references). They are shown
  // as a visible note block: a Markdown footnote definition with no reference
  // in the body gets dropped by remark, and these have no in-text marker.
  const headingNotes = (ch.footnotes || []).map((f) => f.text).filter(Boolean);
  if (headingNotes.length) {
    // Raw HTML block: Starlight's markdown pipeline is remark, which does
    // not understand Pandoc's `:::` fenced divs.
    lines.push('<div class="eshia-heading-notes">');
    headingNotes.forEach((t, i) => lines.push(`<p>${i + 1}. ${md(t)}</p>`));
    lines.push('</div>');
    lines.push('');
  }

  for (const b of ch.blocks || []) {
    switch (b.type) {
      case 'page': {
        // citation anchor: keeps the link to the printed edition
        lines.push(`<span class="eshia-page" id="p${b.n}" data-page="${b.n}">${b.n}</span>`);
        lines.push('');
        break;
      }
      case 'h': {
        const t = (b.text || '').trim();
        if (!t) break;
        // Starlight prints the chapter title from frontmatter; repeating it
        // as a heading would show the same words twice.
        if (ch.title && t === ch.title.trim()) break;
        lines.push(`## ${md(t)}`);
        lines.push('');
        break;
      }
      case 'hr': {
        lines.push('');
        lines.push('* * *');
        lines.push('');
        break;
      }
      case 'image': {
        lines.push(`*[${md(b.alt || 'image')}]*`);
        lines.push('');
        break;
      }
      case 'p': {
        if (!b.text?.trim()) break;
        // page markers absorbed by a reflow stay citable: show them at the
        // paragraph that now spans those print pages
        for (const n of b.pages || []) {
          lines.push(`<span class="eshia-page" id="p${n}" data-page="${n}">${n}</span>`);
          lines.push('');
        }
        let text = md(b.text);
        // Map this block's printed ref numbers to fresh unique ids, then
        // rewrite only the markers that have a body behind them.
        const table = new Map();
        for (const f of b.footnotes || []) {
          const uid = nextNoteId();
          table.set(String(f.ref), uid);
          notes.push({ uid, text: f.text });
        }
        text = text.replace(/\((\d{1,3})\)/g, (m, ref) =>
          table.has(ref) ? `[^${table.get(ref)}]` : m);
        lines.push(text);
        lines.push('');
        break;
      }
      default:
        // unknown block: never drop it silently (SCHEMA.md §2)
        console.warn(`[generate-docs] unknown block type: ${b.type}`);
    }
  }

  // footnote definitions — one per note, at the end of the chapter
  if (notes.length) {
    for (const n of notes) lines.push(`[^${n.uid}]: ${md(n.text || '')}`);
    lines.push('');
  }

  return lines.join('\n');
}

function renderIndex(lang, book, title) {
  const chapters = book.chapters || [];
  const t = ui(lang);
  const slugOf = (i) => `/${lang}/${String(i + 1).padStart(3, '0')}-${chapters[i].id}/`;

  // hero actions: Starlight renders these natively from frontmatter
  const actions = [];
  if (existsSync(join(PUBLIC_DL, `${book.slug}-${lang}.epub`))) {
    actions.push(`    - text: ${t.dlEpub}
      link: /downloads/${book.slug}-${lang}.epub
      icon: download`);
  }
  if (existsSync(join(PUBLIC_DL, `${book.slug}-${lang}.pdf`))) {
    actions.push(`    - text: ${t.dlPdf}
      link: /downloads/${book.slug}-${lang}.pdf
      icon: download`);
  }
  const actionsBlock = actions.length ? `  actions:\n${actions.join('\n')}` : '';

  // Plain Markdown only. This file is `.md`, not `.mdx`: ESM imports are not
  // executed, JSX children are not parsed as Markdown, and a Markdown list
  // written as YAML (`link:` / `label:`) shows up as literal text.
  const INLINE = 8;
  const head = chapters.slice(0, INLINE)
    .map((c, i) => `- [${mdInline(c.title || c.id)}](${slugOf(i)})`)
    .join('\n');
  const rest = chapters.slice(INLINE);
  const restHtml = rest
    .map((c, i) => `      <li><a href="${slugOf(i + INLINE)}">${esc(c.title || c.id)}</a></li>`)
    .join('\n');

  const details = rest.length
    ? `<details>
<summary>${t.fullToc(chapters.length)}</summary>

<ul>
${restHtml}
</ul>

</details>`
    : '';

  return `---
title: "${mdInline(title)}"
description: "Reference archive — publication is not endorsement."
template: splash
hero:
  title: "${mdInline(title)}"
  tagline: "${mdInline(`${t.chapters(chapters.length)} · ${t.pages(book.stats?.pages ?? 0)} · ${t.notes(book.stats?.footnotes ?? 0)}`)}"
${actionsBlock}
---

${t.notice}

${head}
${details}
`;
}

/** HTML-escape for the raw-HTML <details> block. */
function esc(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

// The standing notice page. Publication is not endorsement — required on
// every published site (PURPOSE.md rule 3).
const PURPOSE = {
  ar: `---
title: "الهدف والقواعد"
description: "النشر مرجع، لا تأييد."
---
# هدف هذا الأرشيف

هذا مجموعة **أرشيف مرجعي** للنص الأصلي لكتبٍ تكون رخصة نشرها حرة، ليتمكن
الباحثون من **معرفة الحقيقة من الكتب نفسها** ومن التحقق من الاقتباسات.

## ما ليس هذا النص

- ليس **تأييداً** لمحتواه أو لادعائه أو لاستدلالاته.
- ليس **توصيةً أو دعوةً** لغيره إلى العمل أو إلى قبول عقيدة.
- ليس **حُكماً** على مذهبٍ أو فرقةٍ أو جريانٍ أو شخصٍ أو جماعة.
- ليس **رقابةً** أو حذفاً أو تغييراً في معنى النص.
- ليس **انتماءً** إلى مؤلفيه أو رواةه أو المؤسسات المصدرية.

> **النشر ليس تأييداً.** النص منقول حرفياً دون أي يدٍ عليه.

التفسير والاستعمال من مسؤولية القارئ. المادة تعود إلى عقودٍ أو قرونٍ ماضية
ويجب قراءتها في سياقها التاريخي.
`,
  fa: `---
title: "هدف و قواعد"
description: "انتشار رفرنس است، نه تأیید."
---
# هدف این مجموعه

این مجموعه یک **بایگانی رفرنس** از متن اصلی کتاب‌هایی است که مجوز نشر آزاد
دارند، تا پژوهشگران بتوانند **واقعیت را از خود کتاب** بفهمند و نقل‌قول‌ها را
راستی‌آزمایی کنند.

## این متن چه نیست

- **تأیید** محتوا، ادعاها یا استدلال‌های کتاب نیست.
- **توصیه یا دعوت** دیگران به عمل یا به قبول باور نیست.
- **قضاوت محتوایی** دربارهٔ مذهب، فرقه، جریان، شخص یا گروه نیست.
- **سانسور**، حذف یا ویرایش معنایی متن نیست.
- **وابستگی** به مؤلفان، راویان یا نهادهای منبع نیست.

> **انتشار ≠ تأیید.** متن بدون هیچ دست‌زدنی بازتولید شده است.

تفسیر و استفاده از متن بر عهدهٔ خواننده است. مطالب متعلق به دهه‌ها یا
قرن‌های پیش است و باید در بافت تاریخی خوانده شود.
`,
  en: `---
title: "Purpose & rules"
description: "Publication is not endorsement."
---
# Purpose of this archive

A **reference archive** of the original text of works whose publication
licence is free, so researchers can **verify claims against the books
themselves**.

## What this is not

- **Approval** of the content, claims or arguments.
- **A recommendation or invitation** to act or to believe.
- **A judgement** about any sect, school, stream or person.
- **Censorship**, deletion, or semantic editing of the text.
- **Affiliation** with the authors, narrators or source institutions.

> **Publication is not endorsement.** The text is reproduced verbatim.

Interpretation and use are the reader's responsibility. The material dates
back decades or centuries and must be read in its historical context.
`,
};

// ------------------------------------------------------------------ main

if (existsSync(OUT)) rmSync(OUT, { recursive: true, force: true });
mkdirSync(OUT, { recursive: true });
mkdirSync(PUBLIC_DL, { recursive: true });

const langs = [];
for (const entry of ['ar', 'fa', 'en', 'fr', 'es', 'pt', 'ru', 'zh', 'hi', 'ur']) {
  const p = join(SRC, entry, 'book.json');
  if (!existsSync(p)) continue;
  const book = JSON.parse(readFileSync(p, 'utf8'));
  if (!Array.isArray(book.chapters) || !book.chapters.length) continue;
  langs.push({ lang: entry, book });
}

if (!langs.length) {
  console.error('[generate-docs] no content/*/book.json found under', SRC);
  process.exit(1);
}

// Locales must be declared from what EXISTS. Declaring all ten up front makes
// Starlight fall back to the default locale's content, so /ur/ would publish
// the Arabic text labelled as Urdu.
const META = {
  ar: ['العربية', 'rtl'], fa: ['فارسی', 'rtl'], ur: ['اردو', 'rtl'],
  en: ['English', 'ltr'], fr: ['Français', 'ltr'], es: ['Español', 'ltr'],
  pt: ['Português', 'ltr'], ru: ['Русский', 'ltr'], zh: ['中文', 'ltr'],
  hi: ['हिन्दी', 'ltr'],
};
mkdirSync('src/data', { recursive: true });
writeFileSync(
  'src/data/locales.json',
  JSON.stringify(
    { default: langs[0].lang, locales: Object.fromEntries(
      langs.map(({ lang }) => [lang, { label: META[lang]?.[0] ?? lang.toUpperCase(),
                                      dir: META[lang]?.[1] ?? 'ltr' }])) },
    null, 2),
  'utf8');
console.log(`[generate-docs] locales: ${langs.map((l) => l.lang).join(', ')}`);

for (const { lang, book } of langs) {
  const dir = join(OUT, lang);
  mkdirSync(dir, { recursive: true });

  // Copy any built release artifacts so the site can offer downloads.
  // Filenames carry a version suffix (…-ar-1.0.0.epub), so match by glob.
  const wanted = { epub: join(repo, 'epub'), pdf: join(repo, 'pdf') };
  for (const [ext, dir] of Object.entries(wanted)) {
    if (!existsSync(dir)) continue;
    const hit = readdirSync(dir)
      .filter((f) => f.endsWith(`.${ext}`) && f.startsWith(`${book.slug}-${lang}`))
      .sort()
      .pop();
    if (!hit) continue;
    copyFileSync(join(dir, hit), join(PUBLIC_DL, `${book.slug}-${lang}.${ext}`));
    console.log(`[generate-docs] ${lang}: download available -> ${hit}`);
  }

  const title = book.chapters.find((c) => c.title)?.title || book.slug;
  writeFileSync(join(dir, 'index.md'), renderIndex(lang, book, title), 'utf8');
  writeFileSync(join(dir, 'purpose.md'), PURPOSE[lang] || PURPOSE.en, 'utf8');

  book.chapters.forEach((ch, i) => {
    const slug = `${String(i + 1).padStart(3, '0')}-${ch.id}`;
    writeFileSync(join(dir, `${slug}.md`), renderChapter(ch, i), 'utf8');
  });

  console.log(`[generate-docs] ${lang}: ${book.chapters.length} chapters -> ${dir}`);
}
