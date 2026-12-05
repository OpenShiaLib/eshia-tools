// Search index, one per language: { c: chapterSlug, i: blockIndex,
// h: chapterTitle, t: plainText } — loaded lazily by the search box.
import { books, tocOf, chapterSlug } from '../../lib/books';
import { plainText } from '../../lib/render';

export function getStaticPaths() {
  return Object.keys(books).map((lang) => ({ params: { lang } }));
}

export function GET({ params }: { params: { lang: string } }) {
  const book = books[params.lang];
  const toc = tocOf(book);
  const out: Array<{ c: string; i: number; h: string; t: string }> = [];

  book.chapters.forEach((ch, ci) => {
    const cs = chapterSlug(ch, ci);
    const heading = ch.title || '';
    if (heading) out.push({ c: cs, i: 0, h: heading, t: heading });
    ch.blocks.forEach((blk, bi) => {
      const t = plainText(blk);
      if (t.length > 1) {
        out.push({ c: cs, i: bi, h: heading, t: t.slice(0, 400) });
      }
    });
  });

  return new Response(JSON.stringify(out), {
    headers: { 'content-type': 'application/json; charset=utf-8' },
  });
}
