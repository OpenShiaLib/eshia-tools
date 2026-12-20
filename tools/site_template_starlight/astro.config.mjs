// @ts-check
import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';
import { readFileSync } from 'node:fs';

// Per-book SEO, written by tools/build_site.py from book.yml. Missing file
// (a template used on its own) falls back to the collection brand.
let meta = {
  slug: 'eshia',
  title: 'Eshia',
  source_language: 'ar',
  description: 'Reference archive of works with a free publication licence. '
    + 'Publication is not endorsement.',
};
try {
  meta = {
    ...meta,
    ...JSON.parse(readFileSync(
      new URL('./src/data/_meta.json', import.meta.url), 'utf8')),
  };
} catch { /* first run, no meta yet */ }

const LOCALES = {
  ar: { label: 'العربية', lang: 'ar', dir: 'rtl' },
  fa: { label: 'فارسی', lang: 'fa', dir: 'rtl' },
  ur: { label: 'اردو', lang: 'ur', dir: 'rtl' },
  en: { label: 'English', lang: 'en', dir: 'ltr' },
  fr: { label: 'Français', lang: 'fr', dir: 'ltr' },
  es: { label: 'Español', lang: 'es', dir: 'ltr' },
  pt: { label: 'Português', lang: 'pt', dir: 'ltr' },
  ru: { label: 'Русский', lang: 'ru', dir: 'ltr' },
  zh: { label: '中文', lang: 'zh', dir: 'ltr' },
  hi: { label: 'हिन्दी', lang: 'hi', dir: 'ltr' },
  ja: { label: '日本語', lang: 'ja', dir: 'ltr' },
  id: { label: 'Bahasa Indonesia', lang: 'id', dir: 'ltr' },
};

const defaultLocale = (meta.source_language && meta.source_language in LOCALES)
  ? meta.source_language
  : 'ar';

export default defineConfig({
  output: 'static',
  build: { format: 'directory' },
  compressHTML: true,
  trailingSlash: 'ignore',
  site: 'https://openshialib.github.io',
  base: `/${meta.slug}/`,
  integrations: [
    starlight({
      title: meta.title,
      description: meta.description,
      defaultLocale,
      locales: LOCALES,
      customCss: ['./src/styles/fonts.css', './src/styles/eshia.css'],
      components: {
        SiteTitle: './src/components/SiteTitle.astro',
      },
      pagefind: true,
    }),
  ],
});
