// HTML rendering of the verbatim source blocks.
// The text itself is never altered — only markup is added around it.
import type { Block } from './books';

export function escapeHtml(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export interface RenderedPara {
  html: string;
  footnotes: Array<{ ref: number; text: string }>;
}

/**
 * Render one paragraph. `(N)` markers that correspond to a recorded footnote
 * become superscript links; other parenthesised numbers are left untouched.
 */
export function renderParagraph(blk: Block): RenderedPara {
  const raw = blk.text ?? '';
  const fns = blk.footnotes ?? [];
  const table = new Map(fns.map((f) => [String(f.ref), f.text]));

  let html = escapeHtml(raw);
  const used: Array<{ ref: number; text: string }> = [];

  html = html.replace(/\((\d{1,3})\)/g, (m, ref: string) => {
    const body = table.get(ref);
    if (body === undefined) return m;
    const n = Number(ref);
    if (!used.some((f) => f.ref === n)) {
      used.push({ ref: n, text: body });
    }
    return `<sup><a href="#fn-${ref}" id="fnref-${ref}">${ref}</a></sup>`;
  });

  return { html, footnotes: used.length ? used : fns };
}

/** Plain-text form of a block, for the search index. */
export function plainText(blk: Block): string {
  return (blk.text ?? '').replace(/\s+/g, ' ').trim();
}
