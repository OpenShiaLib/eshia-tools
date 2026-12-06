// Loads every language's book.json that build_site.py placed in src/data/.
export interface Block {
  type: 'p' | 'h' | 'page' | 'hr' | 'image';
  text?: string;
  level?: number;
  n?: number;
  alt?: string;
  media?: string;
  footnotes?: Array<{ ref: number; text: string }>;
}

export interface Chapter {
  id: string;
  title: string;
  depth: number;
  source_ref?: string;
  /** Footnotes that belong to the chapter heading itself (moved there by
   *  preprocess.py when the body repeated the heading with a note). */
  footnotes?: Array<{ ref: number; text: string }>;
  blocks: Block[];
}

export interface Book {
  schema: string;
  slug: string;
  language: string;
  direction: 'rtl' | 'ltr';
  source_language?: string;
  source_files?: string[];
  stats?: Record<string, number>;
  chapters: Chapter[];
}

const modules = import.meta.glob<{ default: Book }>('/src/data/*.json', {
  eager: true,
});

export const books: Record<string, Book> = {};
for (const [path, mod] of Object.entries(modules)) {
  const code = path.split('/').pop()!.replace(/\.json$/, '');
  // skip book.yml-style sidecars such as _meta.json
  if (code.startsWith('_')) continue;
  const book = mod.default;
  if (!book || !Array.isArray(book.chapters)) continue;
  books[code] = book;
}

export const LANG_LABELS: Record<string, string> = {
  ar: 'العربية', fa: 'فارسی', en: 'English', fr: 'Français',
  es: 'Español', pt: 'Português', ru: 'Русский', zh: '中文',
  hi: 'हिन्दी', ur: 'اردو',
};

/** A stable, URL-safe slug for each chapter. */
export function chapterSlug(ch: Chapter, index: number): string {
  const base = (ch.id || `ch-${index}`).replace(/[^a-z0-9-]/gi, '');
  return `${String(index + 1).padStart(3, '0')}-${base}`;
}

export function tocOf(book: Book) {
  return book.chapters.map((ch, i) => ({
    slug: chapterSlug(ch, i),
    title: ch.title || '—',
    index: i,
  }));
}

export function availableLanguages(): Array<{ code: string; label: string }> {
  return Object.keys(books).sort().map((code) => ({
    code,
    label: LANG_LABELS[code] ?? code.toUpperCase(),
  }));
}

export function isRtl(lang: string): boolean {
  return ['ar', 'fa', 'ur'].includes(lang);
}
