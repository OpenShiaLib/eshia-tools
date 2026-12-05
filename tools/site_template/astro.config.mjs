// @ts-check
import { defineConfig } from 'astro/config';

// Static, no-JS-by-default site. Client JS is only used for the search box
// and the mobile table of contents.
export default defineConfig({
  output: 'static',
  site: 'https://example.invalid', // overridden per-repo at publish time
  build: { format: 'directory' },
  compressHTML: true,
  trailingSlash: 'ignore',
});
