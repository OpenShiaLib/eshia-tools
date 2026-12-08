// @ts-check
import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';
import { readFileSync } from 'node:fs';

// Per-book SEO, written by tools/build_site.py from book.yml. Missing file
// (a template used on its own) falls back to the collection brand.
let meta = { title: 'Eshia',
  description: 'Reference archive of works with a free publication licence. '
    + 'Publication is not endorsement.' };
try {
  meta = { ...meta, ...JSON.parse(readFileSync(
    new URL('./src/data/_meta.json', import.meta.url), 'utf8')) };
} catch { /* first run, no meta yet */ }

// One site per book, holding EVERY language of the collection — the reader
// switches language on any page, the way Wikipedia does.
//
// Languages whose text is not translated yet still get their own routes:
// scripts/generate-docs.mjs writes an explicit "not translated yet" page for
// them. If they were simply left undeclared, Starlight would fall back to the
// default locale and publish the Arabic text labelled as Urdu.
export default defineConfig({
  output: 'static',
  build: { format: 'directory' },
  compressHTML: true,
  trailingSlash: 'ignore',
  // GitHub Pages serves a project site from /<repo>/, not the domain root.
  // Without `base` every stylesheet, module and internal link resolves to
  // https://openshialib.github.io/_astro/... and 404s — the page then renders
  // as unstyled HTML with no sidebar. The slug comes from _meta.json, which
  // build_site.py writes from book.yml.
  site: 'https://openshialib.github.io',
  base: `/${meta.slug}/`,
  integrations: [
    starlight({
      // Brand only: it is appended to every <title>. A full English sentence
      // here would show on Arabic/Persian pages, where reader-facing text must
      // be in the language being viewed (AGENTS.md).
      title: meta.title,
      description: meta.description,
      defaultLocale: 'ar',
      locales: {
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
      },
      customCss: ['./src/styles/eshia.css'],
      // Starlight's `title` is global and LocaleConfig has no per-locale
      // title, so the header is localised by our own component.
      components: {
        SiteTitle: './src/components/SiteTitle.astro',
      },
      // No explicit sidebar: Starlight derives it from the generated files,
      // ordered by frontmatter `order`, so it can never drift from
      // content/<lang>/book.json.
      pagefind: true,
    }),
  ],
});
