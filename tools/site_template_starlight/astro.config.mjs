// @ts-check
import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';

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
  site: 'https://example.invalid', // overridden per repository at publish time
  integrations: [
    starlight({
      // Brand only: it is appended to every <title>. A full English sentence
      // here would show on Arabic/Persian pages, where reader-facing text must
      // be in the language being viewed (AGENTS.md).
      title: 'Eshia',
      description:
        'Reference archive of works with a free publication licence. Publication is not endorsement.',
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
