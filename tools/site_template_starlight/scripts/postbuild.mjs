// postbuild.mjs — localise remark-footnotes English "Footnotes" heading in
// every built HTML page under dist/, so CI builds match local build_site.py.
import { readdirSync, readFileSync, writeFileSync, existsSync } from 'node:fs';
import { join } from 'node:path';

const FOOTNOTE_LABEL = {
  ar: 'الحواشي',
  fa: 'پاورقی‌ها',
  ur: 'حاشیہ',
  en: 'Footnotes',
  fr: 'Notes de bas de page',
  es: 'Notas al pie',
  pt: 'Notas de rodapé',
  zh: '脚注',
  hi: 'पादलेख',
  ru: 'Сноски',
  ja: '注記',
  id: 'Catatan kaki',
};

const DIST = 'dist';
if (!existsSync(DIST)) process.exit(0);

let changed = 0;
function walk(dir, locale) {
  for (const ent of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, ent.name);
    if (ent.isDirectory()) {
      walk(full, locale || ent.name);
    } else if (ent.isFile() && ent.name.endsWith('.html')) {
      const label = FOOTNOTE_LABEL[locale];
      if (!label || label === 'Footnotes') continue;
      const text = readFileSync(full, 'utf8');
      if (!text.includes('>Footnotes<')) continue;
      writeFileSync(full, text.replaceAll('>Footnotes<', `>${label}<`), 'utf8');
      changed++;
    }
  }
}

walk(DIST, '');
if (changed) {
  console.log(`[postbuild] localised footnote heading in ${changed} page(s)`);
}
