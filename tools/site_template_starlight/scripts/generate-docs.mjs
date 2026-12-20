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
} from 'node:fs';
import { join, dirname } from 'node:path';

const repo = process.env.ESHIA_REPO;
if (!repo) {
  console.error('[generate-docs] ESHIA_REPO is not set');
  process.exit(1);
}

const SRC = join(repo, 'content');
// Languages that live only in a lang/<code> branch are materialised here by
// tools/bookio.py — same two-step lookup as Python: working tree first,
// then the cache. Never a checkout, never a second clone.
const CACHE = join(repo, '.langcache');
const OUT = 'src/content/docs';
// Derived binaries (EPUB/PDF) never enter git — they live in a rolling
// GitHub Release with stable asset names, so the buttons below keep working
// across versions. See tools/publish_exports.py.
const OWNER = process.env.ESHIA_GITHUB_OWNER || 'OpenShiaLib';
// Which export form this book ships, written by build_site.py from
// book.yml + the chapter volumes: 'volumes' means the single oversized
// EPUB/PDF were replaced by a ZIP holding one file per volume.
let EXPORTS = 'single';
try {
  EXPORTS = JSON.parse(readFileSync('src/data/_meta.json', 'utf8')).exports
    || 'single';
} catch { /* first run, no meta yet */ }
const releaseUrl = (slug, lang, ext) =>
  `https://github.com/${OWNER}/${slug}/releases/latest/download/`
  + `${slug}-${lang}.${ext}`;
const volumesUrl = (slug, lang) =>
  `https://github.com/${OWNER}/${slug}/releases/latest/download/`
  + `${slug}-${lang}-volumes.zip`;


// Reader-facing strings. Everything the site SAYS must be in the language
// being viewed — never Persian on an Arabic page (AGENTS.md).
const UI = {
  ar: {
    chapters: (n) => `${n} فصلاً`,
    pages: (n) => `${n} صفحة طباعية`,
    notes: (n) => `${n} حاشية`,
    dlEpub: 'تنزيل EPUB',
    dlVolumes: 'تنزيل المجلدات (ZIP)', dlPdf: 'تنزيل PDF',
    fullToc: (n) => `الفهرست الكامل (${n} فصلاً)`,
    notice: 'هذا النص يُنشر مجردًا كمرجعٍ للبحث، دون أي حكمٍ على محتواه. نشرُه لا يعني التأييدَ ولا التوصيةَ ولا دعوةً إلى الاعتقاد أو العمل.',
    read: 'متن الفصل',
    notYet: 'هذه اللغة لم تُترجم بعد.',
    readOriginal: 'اقرأ النص الأصلي',
  },
  fa: {
    chapters: (n) => `${n} فصل`,
    pages: (n) => `${n} صفحهٔ چاپی`,
    notes: (n) => `${n} پاورقی`,
    dlEpub: 'دانلود EPUB',
    dlVolumes: 'دانلود جلدها (ZIP)', dlPdf: 'دانلود PDF',
    fullToc: (n) => `فهرست کامل (${n} فصل)`,
    notice: 'این متن صرفاً به‌عنوان مرجعِ پژوهشی و بدون داوری دربارهٔ محتوای آن منتشر شده است. انتشار آن به معنای تأیید، توصیه یا دعوت به باور یا عمل نیست.',
    read: 'متن فصل',
    notYet: 'این زبان هنوز ترجمه نشده است.',
    readOriginal: 'خواندن متن اصلی',
  },
  ur: {
    chapters: (n) => `${n} فصل`,
    pages: (n) => `${n} صفحاتِ چاپی`,
    notes: (n) => `${n} پاورقی`,
    dlEpub: 'ڈاؤن لوڈ EPUB',
    dlVolumes: 'جلدات ڈاؤن لوڈ کریں (ZIP)', dlPdf: 'ڈاؤن لوڈ PDF',
    fullToc: (n) => `مکمل فہرست (${n} فصل)`,
    notice: 'یہ متن صرف تحقیق کے حوالے کے طور پر شائع کیا گیا ہے؛ اس کا شائع کرنا تائید یا ترغیب نہیں۔',
    read: 'متنِ فصل',
    notYet: 'یہ زبان ابھی ترجمہ نہیں ہوئی۔',
    readOriginal: 'اصل متن پڑھیں',
  },
  fr: {
    chapters: (n) => `${n} chapitres`,
    pages: (n) => `${n} pages imprimées`,
    notes: (n) => `${n} notes`,
    dlEpub: 'Télécharger EPUB', dlPdf: 'Télécharger PDF',
    fullToc: (n) => `Sommaire complet (${n} chapitres)`,
    notice: "Ce texte est publié uniquement comme référence de recherche, sans jugement de son contenu. Publier ne vaut pas approbation, recommandation ou invitation à croire ou à agir.",
    read: 'Lire le chapitre',
    notYet: "Cette langue n'est pas encore traduite.",
    readOriginal: "Lire le texte original",
  },
  es: {
    chapters: (n) => `${n} capítulos`,
    pages: (n) => `${n} páginas impresas`,
    notes: (n) => `${n} notas`,
    dlEpub: 'Descargar EPUB', dlPdf: 'Descargar PDF',
    fullToc: (n) => `Índice completo (${n} capítulos)`,
    notice: 'Este texto se publica únicamente como referencia de investigación, sin juicio sobre su contenido. Publicar no es aprobación, recomendación ni invitación a creer o actuar.',
    read: 'Leer el capítulo',
    notYet: 'Este idioma aún no está traducido.',
    readOriginal: 'Leer el texto original',
  },
  pt: {
    chapters: (n) => `${n} capítulos`,
    pages: (n) => `${n} páginas impressas`,
    notes: (n) => `${n} notas`,
    dlEpub: 'Baixar EPUB', dlPdf: 'Baixar PDF',
    fullToc: (n) => `Índice completo (${n} capítulos)`,
    notice: 'Este texto é publicado apenas como referência de pesquisa, sem julgamento do seu conteúdo. Publicar não é aprovação, recomendação nem convite para crer ou agir.',
    read: 'Ler o capítulo',
    notYet: 'Este idioma ainda não foi traduzido.',
    readOriginal: 'Ler o texto original',
  },
  ru: {
    chapters: (n) => `${n} глав`,
    pages: (n) => `${n} страниц печатного издания`,
    notes: (n) => `${n} сносок`,
    dlEpub: 'Скачать EPUB', dlPdf: 'Скачать PDF',
    fullToc: (n) => `Полное оглавление (${n} глав)`,
    notice: 'Этот текст публикуется исключительно как исследовательский источник, без оценки его содержания. Публикация не является одобрением, рекомендацией или призывом верить или действовать.',
    read: 'Читать главу',
    notYet: 'Этот язык ещё не переведён.',
    readOriginal: 'Читать оригинал',
  },
  zh: {
    chapters: (n) => `${n} 章`,
    pages: (n) => `${n} 印刷页`,
    notes: (n) => `${n} 注释`,
    dlEpub: '下载 EPUB', dlPdf: '下载 PDF',
    fullToc: (n) => `完整目录（${n} 章）`,
    notice: '本书仅作为研究参考出版，不对其内容作任何评判。出版不等于认可、推荐，也不构成信仰或行动的号召。',
    read: '阅读本章',
    notYet: '此语言尚未翻译。',
    readOriginal: '阅读原文',
  },
  hi: {
    chapters: (n) => `${n} अध्याय`,
    pages: (n) => `${n} मुद्रित पृष्ठ`,
    notes: (n) => `${n} टिप्पणियाँ`,
    dlEpub: 'EPUB डाउनलोड करें', dlPdf: 'PDF डाउनलोड करें',
    fullToc: (n) => `पूरी सूची (${n} अध्याय)`,
    notice: 'यह पाठ केवल अनुसंधान संदर्भ के रूप में प्रकाशित है, इसकी सामग्री पर कोई निर्णय नहीं। प्रकाशन स्वीकृति, अनुशंसा या विश्वास/कर्म का आमंत्रण नहीं है।',
    read: 'अध्याय पढ़ें',
    notYet: 'यह भाषा अभी अनूदित नहीं हुई है।',
    readOriginal: 'मूल पाठ पढ़ें',
  },
  ja: {
    chapters: (n) => `${n} 章`,
    pages: (n) => `${n} 印刷ページ`,
    notes: (n) => `${n} 注`,
    dlEpub: 'EPUBをダウンロード', dlPdf: 'PDFをダウンロード',
    dlVolumes: '全巻をダウンロード（ZIP）',
    fullToc: (n) => `全目次（${n} 章）`,
    notice: '本テキストは研究上の参考資料としてのみ公開されており、その内容について何ら判断を加えるものではありません。公開は承認、推奨、信仰や行動への勧誘を意味しません。',
    read: '章を読む',
    notYet: 'この言語はまだ翻訳されていません。',
    readOriginal: '原文を読む',
  },
  id: {
    chapters: (n) => `${n} bab`,
    pages: (n) => `${n} halaman cetak`,
    notes: (n) => `${n} catatan`,
    dlEpub: 'Unduh EPUB', dlPdf: 'Unduh PDF',
    dlVolumes: 'Unduh semua volume (ZIP)',
    fullToc: (n) => `Daftar isi lengkap (${n} bab)`,
    notice: 'Teks ini diterbitkan semata-mata sebagai rujukan penelitian, tanpa penilaian atas isinya. Penerbitan bukanlah pengesahan, rekomendasi, atau ajakan untuk percaya maupun bertindak.',
    read: 'Baca bab',
    notYet: 'Bahasa ini belum diterjemahkan.',
    readOriginal: 'Baca teks asli',
  },
  en: {
    chapters: (n) => `${n} chapters`,
    pages: (n) => `${n} print pages`,
    notes: (n) => `${n} footnotes`,
    dlEpub: 'Download EPUB',
    dlVolumes: 'Download all volumes (ZIP)', dlPdf: 'Download PDF',
    fullToc: (n) => `Full contents (${n} chapters)`,
    notice: 'This text is published purely as a research reference, without judgement of its content. Publication is not endorsement, recommendation, or an invitation to believe or to act.',
    read: 'Read chapter',
    notYet: 'This language is not translated yet.',
    readOriginal: 'Read the original text',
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

function renderChapter(ch, index, lang) {
  const t = ui(lang);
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
        // Web is a pure text flow: print pagination is not rendered here.
        // The marker itself stays untouched in content/<lang>/book.json and
        // is rendered only by build_pdf.py (margin note), which owns
        // pagination. See AGENTS.md, "flow invariance".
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
        // The source's <hr> sits right after a print page number — it is the
        // printer's rule closing that printed page, not a content separator.
        // Rendering it would chop the flow exactly like the page numbers.
        break;
      }
      case 'image': {
        // The figure is copied to public/media/ by build_site.py. A chapter
        // page sits at /<base>/<lang>/<chapter>/, so two levels up reaches
        // the site root — which keeps the path correct under the /<repo>/
        // base that a GitHub Pages project site needs.
        if (b.media) {
          const name = String(b.media).split('/').pop();
          lines.push(`<img src="../../media/${name}" alt="${esc(b.alt || '')}" class="eshia-figure" />`);
        } else {
          lines.push(`*[${md(b.alt || 'image')}]*`);
        }
        lines.push('');
        break;
      }
      case 'p': {
        if (!b.text?.trim()) break;
        // Page markers absorbed by a reflow are data only — not rendered,
        // for the same reason as the standalone `page` blocks above.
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

  // A Markdown footnote definition with no reference in the body is dropped
  // by remark. This edition set its references in the margin and printed no
  // in-text marker, so almost every note would vanish — show those as a
  // visible note block instead, exactly like the heading notes above. Notes
  // that DO carry a marker stay real Markdown footnotes.
  const bodySoFar = lines.join('\n');
  const stray = notes.filter((n) => !bodySoFar.includes(`[^${n.uid}]`));
  const linked = notes.filter((n) => bodySoFar.includes(`[^${n.uid}]`));

  if (stray.length) {
    lines.push('<div class="eshia-heading-notes">');
    lines.push(`<p class="eshia-notes-label">${md(t.notes(stray.length))}</p>`);
    for (const n of stray) lines.push(`<p>${md(n.text || '')}</p>`);
    lines.push('</div>');
    lines.push('');
  }
  if (linked.length) {
    for (const n of linked) lines.push(`[^${n.uid}]: ${md(n.text || '')}`);
    lines.push('');
  }

  return lines.join('\n');
}

function renderIndex(lang, book, title) {
  const chapters = book.chapters || [];
  const t = ui(lang);
  // Relative: this page sits at /<lang>/, and the site is served under
  // /<repo>/ on GitHub Pages. An absolute /ar/001… would leave the project
  // path and 404 — that is exactly what made every chapter link dead.
  const slugOf = (i) => `./${String(i + 1).padStart(3, '0')}-${chapters[i].id}/`;

  // hero actions: Starlight renders these natively from frontmatter.
  // Both always appear — the assets are published to GitHub Releases by
  // tools/publish_exports.py rather than copied into the repository.
  const actions = EXPORTS === 'volumes'
    ? [`    - text: ${t.dlVolumes}
      link: ${volumesUrl(book.slug, lang)}
      icon: download`]
    : [
        `    - text: ${t.dlEpub}
      link: ${releaseUrl(book.slug, lang, 'epub')}
      icon: download`,
        `    - text: ${t.dlPdf}
      link: ${releaseUrl(book.slug, lang, 'pdf')}
      icon: download`,
      ];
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
  fr: `---
title: "Objet et règles"
description: "La publication n'est pas une approbation."
---
# Objet de cette archive

Une **archive de référence** du texte original d'œuvres dont la licence de
publication est libre, afin que les chercheurs puissent **vérifier les faits
dans les livres eux-mêmes**.

## Ce que ce texte n'est pas

- Une **approbation** de son contenu, de ses thèses ou de ses arguments.
- Une **recommandation ou une invitation** à agir ou à croire.
- Un **jugement** sur une école, une confession, un courant ou une personne.
- Une **censure**, suppression ou modification sémantique du texte.
- Une **affiliation** avec les auteurs, les transmetteurs ou les institutions sources.

> **La publication n'est pas une approbation.** Le texte est reproduit sans modification.

L'interprétation et l'usage relèvent du lecteur. Ces textes datent de décennies
ou de siècles et doivent être lus dans leur contexte historique.
`,
  es: `---
title: "Propósito y reglas"
description: "La publicación no es aprobación."
---
# Propósito de este archivo

Un **archivo de referencia** del texto original de obras cuya licencia de
publicación es libre, para que los investigadores puedan **verificar los hechos
en los propios libros**.

## Qué no es este texto

- **Aprobación** de su contenido, afirmaciones o argumentos.
- Una **recomendación o invitación** a actuar o creer.
- Un **juicio** sobre una escuela, secta, corriente o persona.
- **Censura**, supresión o edición semántica del texto.
- **Afiliación** con los autores, narradores o instituciones de origen.

> **La publicación no es aprobación.** El texto se reproduce sin cambios.

La interpretación y el uso son responsabilidad del lector. Los materiales
proceden de décadas o siglos pasados y deben leerse en su contexto histórico.
`,
  pt: `---
title: "Propósito e regras"
description: "Publicação não é aprovação."
---
# Propósito deste arquivo

Um **arquivo de referência** do texto original de obras cuja licença de
publicação é livre, para que pesquisadores possam **verificar os fatos nos
próprios livros**.

## O que este texto não é

- **Aprovação** de seu conteúdo, afirmações ou argumentos.
- Uma **recomendação ou convite** a agir ou crer.
- Um **julgamento** sobre uma escola, seita, corrente ou pessoa.
- **Censura**, supressão ou edição semântica do texto.
- **Afiliação** com os autores, narradores ou instituições de origem.

> **Publicação não é aprovação.** O texto é reproduzido sem alterações.

A interpretação e o uso são responsabilidade do leitor. Os materiais são de
décadas ou séculos passados e devem ser lidos em seu contexto histórico.
`,
  ru: `---
title: "Назначение и правила"
description: "Публикация не является одобрением."
---
# Назначение архива

**Справочный архив** оригинального текста произведений со свободной
лицензией на публикацию, чтобы исследователи могли **проверять факты по
самим книгам**.

## Чем этот текст не является

- **Одобрением** содержания, утверждений или аргументов.
- **Рекомендацией или призывом** действовать или верить.
- **Оценкой** какой-либо школы, секты, течения или лица.
- **Цензурой**, удалением или смысловой правкой текста.
- **Принадлежностью** к авторам, передатчикам или исходным учреждениям.

> **Публикация не является одобрением.** Текст воспроизводится без изменений.

Толкование и использование — ответственность читателя. Материалы относятся к
прошедшим десятилетиям и векам и должны читаться в историческом контексте.
`,
  zh: `---
title: "宗旨与规则"
description: "发布并不表示认可。"
---
# 本档案的宗旨

本档案是**参考性档案**，收录可自由发布的著作原文，以便研究者**依据原书核实事实**。

## 本文本不是什么

- 并非对其内容、主张或论证的**认可**。
- 并非行动或信仰的**推荐或邀请**。
- 并非对任何学派、宗派、思潮或个人的**评判**。
- 并非对文本的**审查**、删节或语义编辑。
- 并非与作者、传述者或来源机构的**隶属关系**。

> **发布并不表示认可。** 文本按原样复制，未作改动。

解释与使用由读者自行负责。材料来自过去数十年或数世纪，应在历史语境中阅读。
`,
  hi: `---
title: "उद्देश्य और नियम"
description: "प्रकाशन स्वीकृति नहीं है।"
---
# इस संग्रह का उद्देश्य

यह उन कृतियों के मूल पाठ का **संदर्भ-संग्रह** है जिनका प्रकाशन-लाइसेंस मुक्त है,
ताकि शोधकर्ता **पुस्तकों से ही तथ्यों की पुष्टि** कर सकें।

## यह पाठ क्या नहीं है

- इसकी विषय-वस्तु, दावों या तर्कों की **स्वीकृति** नहीं।
- कर्म या विश्वास के लिए **अनुशंसा या आमंत्रण** नहीं।
- किसी मत, संप्रदाय, धारा या व्यक्ति पर **निर्णय** नहीं।
- पाठ का **सेंसर**, विलोपन या अर्थ-संपादन नहीं।
- लेखकों, वाचकों या स्रोत संस्थाओं से **संबद्धता** नहीं।

> **प्रकाशन स्वीकृति नहीं है।** पाठ बिना किसी परिवर्तन के प्रस्तुत है।

व्याख्या और उपयोग पाठक की ज़िम्मेदारी है। ये सामग्रियाँ दशकों या शताब्दियों
पुरानी हैं और ऐतिहासिक संदर्भ में पढ़ी जानी चाहिए।
`,
  ur: `---
title: "مقصد و قواعد"
description: "اشاعت تائید نہیں۔"
---
# اس مجموعے کا مقصد

ان تصانیف کے اصل متن کا **حوالہ جاتی مجموعہ** جن کا اشاعتی لائسنس آزاد ہے، تاکہ
محققین **خود کتابوں سے حقائق کی تصدیق** کر سکیں۔

## یہ متن کیا نہیں ہے

- اس کے مندرجات، دعووں یا دلائل کی **تائید** نہیں۔
- عمل یا ایمان کی **سفارش یا دعوت** نہیں۔
- کسی مسلک، فرقے، رجحان یا شخص پر **فیصلہ** نہیں۔
- متن کی **سنسرشپ**، حذف یا معنوی تدوین نہیں۔
- مصنفین، راویوں یا ماخذ اداروں سے **وابستگی** نہیں۔

> **اشاعت تائید نہیں۔** متن بغیر کسی تبدیلی کے پیش کیا گیا ہے۔

تفسیر اور استعمال قاری کی ذمہ داری ہے۔ یہ مواد کئی دہائیوں یا صدیوں پرانا ہے
اور تاریخی سیاق میں پڑھا جانا چاہیے۔
`,
  ja: `---
title: "目的と規則"
description: "公開は承認を意味しません。"
---
# 本書庫の目的

本アーカイブは、自由な公開ライセンスを持つ著作の原文を収めた**参考アーカイブ**であり、研究者が**原典そのものに当たって事実を確認**できるようにするものです。

## このテキストがそうでないもの

- 内容・主張・論証への**承認**。
- 行動や信仰の**推奨または勧誘**。
- 学派・宗派・潮流・個人に対する**判断**。
- テキストの**検閲**、削除、意味的編集。
- 著者・伝承者・出典機関との**関係**。

> **公開は承認ではありません。** テキストは原文のまま収録されています。

解釈と利用は読者の責任です。資料は数十年ないし数世紀前のものであり、歴史的文脈の中で読む必要があります。
`,
  id: `---
title: "Tujuan dan Aturan"
description: "Penerbitan bukanlah pengesahan."
---
# Tujuan arsip ini

Sebuah **arsip rujukan** atas teks asli karya-karya yang lisensi penerbitannya bebas, agar para peneliti dapat **memverifikasi fakta langsung pada kitab-kitab itu sendiri**.

## Apa yang bukan dengan teks ini

- **Pengesahan** atas isi, klaim, atau argumennya.
- **Rekomendasi atau ajakan** untuk bertindak atau percaya.
- **Penilaian** terhadap mazhab, sekte, aliran, atau seseorang.
- **Sensor**, penghapusan, atau penyuntingan makna teks.
- **Afiliasi** dengan penulis, perawi, atau lembaga sumber.

> **Penerbitan bukanlah pengesahan.** Teks direproduksi apa adanya.

Penafsiran dan penggunaan menjadi tanggung jawab pembaca. Materi berasal dari dekade atau abad lampau dan harus dibaca dalam konteks sejarahnya.
`,
};

// ------------------------------------------------------------------ main

if (existsSync(OUT)) rmSync(OUT, { recursive: true, force: true });
mkdirSync(OUT, { recursive: true });

const ALL = ['ar', 'fa', 'ur', 'en', 'fr', 'es', 'pt', 'ru', 'zh', 'hi', 'ja', 'id'];
const SOURCE = 'ar'; // the language the text was extracted in

// content/<lang> is stored either as one book.json or — when it is too large
// for GitHub's 100 MB per-file limit — as manifest.json plus parts/*.json.
// Sharding replaces Git LFS (AGENTS.md). Both shapes load to the same object,
// so nothing downstream knows which one is on disk.
function loadBook(lang) {
  const dirs = [join(SRC, lang), join(CACHE, lang)];
  let dir = null;
  for (const d of dirs) {
    if (existsSync(join(d, 'manifest.json')) || existsSync(join(d, 'book.json'))) {
      dir = d;
      break;
    }
  }
  if (!dir) return null;
  const mp = join(dir, 'manifest.json');
  if (existsSync(mp)) {
    const man = JSON.parse(readFileSync(mp, 'utf8'));
    const book = {};
    for (const [k, v] of Object.entries(man)) {
      if (k !== 'sharded' && k !== 'parts' && k !== 'totals') book[k] = v;
    }
    book.chapters = [];
    for (const entry of man.parts || []) {
      const part = JSON.parse(readFileSync(join(dir, entry.file), 'utf8'));
      book.chapters.push(...(part.chapters || []));
    }
    const want = man.totals && man.totals.chapters;
    if (want != null && want !== book.chapters.length) {
      throw new Error(`${lang}: manifest says ${want} chapters, shards hold `
                      + `${book.chapters.length}`);
    }
    return book;
  }
  return JSON.parse(readFileSync(join(dir, 'book.json'), 'utf8'));
}

// Languages that actually have translated content…
const have = [];
for (const entry of ALL) {
  const book = loadBook(entry);
  if (!book) continue;
  if (!Array.isArray(book.chapters) || !book.chapters.length) continue;
  have.push({ lang: entry, book });
}

if (!have.length) {
  console.error('[generate-docs] no content/*/ book found under', SRC);
  process.exit(1);
}

// …and every language of the collection, so the switcher is complete.
const book = have[0].book;
const langs = ALL.map((lang) => ({ lang, book, translated: have.some(
  (h) => h.lang === lang) }));
const available = have.map((h) => h.lang);

// Every language of the collection gets a locale, so the switcher behaves
// like Wikipedia's: present on every page. Languages without translated text
// receive placeholder pages below rather than falling back to Arabic.
const META = {
  ar: ['العربية', 'rtl'], fa: ['فارسی', 'rtl'], ur: ['اردو', 'rtl'],
  en: ['English', 'ltr'], fr: ['Français', 'ltr'], es: ['Español', 'ltr'],
  pt: ['Português', 'ltr'], ru: ['Русский', 'ltr'], zh: ['中文', 'ltr'],
  hi: ['हिन्दी', 'ltr'], ja: ['日本語', 'ltr'], id: ['Bahasa Indonesia', 'ltr'],
};
mkdirSync('src/data', { recursive: true });
writeFileSync(
  'src/data/locales.json',
  JSON.stringify(
    { default: SOURCE, locales: Object.fromEntries(
      langs.map(({ lang }) => [lang, { label: META[lang]?.[0] ?? lang.toUpperCase(),
                                      dir: META[lang]?.[1] ?? 'ltr',
                                      translated: lang !== SOURCE
                                        && available.includes(lang) }])) },
    null, 2),
  'utf8');
console.log(`[generate-docs] locales: ${langs.map((l) => l.lang).join(', ')}`);
console.log(`[generate-docs] translated: ${available.join(', ')}`);

for (const { lang, translated } of langs) {
  const t = ui(lang);
  const dir = join(OUT, lang);
  mkdirSync(dir, { recursive: true });

  // A language whose text is not translated yet still gets every route, so
  // the switcher never 404s — but it must NOT show the source text under a
  // foreign label. Each page says so and links to the original.
  if (!translated) {
    // Splash template: no sidebar. A placeholder page says one sentence,
    // but a sidebar carrying every chapter would make it 300 KB — across
    // nine placeholder languages that is gigabytes, and GitHub Pages stops
    // deploying (bahar-al-anvar: 5.8 GB, deploy timed out).
    const stub = (title, body) =>
      `---\ntitle: "${mdInline(title)}"\ndescription: "${mdInline(t.notYet)}"\n` +
      `template: splash\n` +
      `hero:\n  title: "${mdInline(title)}"\n` +
      `  tagline: "${mdInline(t.notYet)}"\n---\n${body}\n`;
    // also relative: these pages live at /<lang>/, one level below the root
    const toOriginal = (slug) =>
      `> **${t.notYet}**\n>\n> [${t.readOriginal}](../${SOURCE}/${slug})\n`;

    writeFileSync(join(dir, 'index.md'),
      stub(book.title || book.slug,
        `# ${mdInline(book.title || book.slug)}\n\n${toOriginal('')}`), 'utf8');
    writeFileSync(join(dir, 'purpose.md'),
      stub(t.notYet, `${t.notice}\n\n${toOriginal('purpose')}`), 'utf8');

    book.chapters.forEach((ch, i) => {
      const slug = `${String(i + 1).padStart(3, '0')}-${ch.id}`;
      writeFileSync(join(dir, `${slug}.md`),
        stub(ch.title || ch.id, toOriginal(slug)), 'utf8');
    });
    console.log(`[generate-docs] ${lang}: not translated yet -> ${dir}`
                + ` (${book.chapters.length} placeholder pages)`);
    continue;
  }

  const my = have.find((h) => h.lang === lang).book;

  const title = my.chapters.find((c) => c.title)?.title || my.slug;
  writeFileSync(join(dir, 'index.md'), renderIndex(lang, my, title), 'utf8');
  writeFileSync(join(dir, 'purpose.md'), PURPOSE[lang] || PURPOSE.en, 'utf8');

  my.chapters.forEach((ch, i) => {
    const slug = `${String(i + 1).padStart(3, '0')}-${ch.id}`;
    writeFileSync(join(dir, `${slug}.md`), renderChapter(ch, i, lang), 'utf8');
  });

  console.log(`[generate-docs] ${lang}: ${my.chapters.length} chapters -> ${dir}`);
}
