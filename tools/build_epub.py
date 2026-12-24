#!/usr/bin/env python3
"""Build a valid EPUB 3 from the published content.

  python3 tools/build_epub.py --repo <book-repo> [--lang ar] [--version 1.0.0]

Output: <repo>/epub/<slug>-<lang>-<version>.epub

Why EPUB and not PDF-only: a reflowable book is what phones and e-readers
actually read, and it keeps the same single source (`content/<lang>/book.json`)
that the site and the ConTeXt PDF already use — no second transcription.

EPUB 3 rules honoured here:
  * `mimetype` is the FIRST entry and is STORED (not deflated)
  * every XHTML file is well-formed XML (we escape everything)
  * `nav.xhtml` carries `epub:type="toc"`
  * manifest covers every resource the spine references
  * ids are unique within a document
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402

DC = "http://purl.org/dc/elements/1.1/"
OPF = "http://www.idpf.org/2007/opf"
EPUB3 = "http://www.idpf.org/epub/13/nav"
XML = "http://www.w3.org/XML/1998/namespace"

NOTICE = {
    "ar": ("هذا النص يُنشر مجردًا كمرجعٍ للبحث، دون أي حكمٍ على محتواه. "
           "نشرُه لا يعني التأييدَ ولا التوصيةَ ولا دعوةً إلى الاعتقاد أو العمل."),
    "fa": ("این متن صرفاً به‌عنوان مرجعِ پژوهشی و بدون داوری دربارهٔ محتوای آن "
           "منتشر شده است. انتشار آن به معنای تأیید، توصیه یا دعوت به باور یا "
           "عمل نیست."),
    "en": ("This text is published purely as a research reference, without "
           "judgement of its content. Publication is not endorsement, "
           "recommendation, or an invitation to believe or to act."),
    "fr": ("Ce texte est publié uniquement comme référence de recherche, sans "
           "jugement sur son contenu. La publication ne constitue pas une "
           "approbation, une recommandation ni une invitation à croire ou à agir."),
    "es": ("Este texto se publica únicamente como referencia de investigación, "
           "sin juicio sobre su contenido. La publicación no implica aprobación, "
           "recomendación ni invitación a creer o actuar."),
    "pt": ("Este texto é publicado apenas como referência de pesquisa, sem "
           "julgamento sobre o seu conteúdo. A publicação não constitui "
           "aprovação, recomendação ou convite para crer ou agir."),
    "ru": ("Этот текст публикуется исключительно как исследовательский "
           "справочный материал, без суждения о его содержании. Публикация не "
           "означает одобрения, рекомендации или призыва верить либо действовать."),
    "zh": ("本文仅作为研究参考资料发布，不对其内容作任何评判。发布并不表示"
           "认可、推荐或邀请信仰或行动。"),
    "hi": ("यह पाठ केवल शोध-संदर्भ के रूप में प्रकाशित है, इसकी विषय-वस्तु पर "
           "किसी निर्णय के बिना। प्रकाशन का अर्थ अनुमोदन, अनुशंसा या "
           "विश्वास/कर्म के लिए आमंत्रण नहीं है।"),
    "ur": ("یہ متن صرف تحقیقی حوالے کے طور پر شائع کیا گیا ہے، اس کے مندرجات "
           "پر کوئی فیصلہ کیے بغیر۔ اشاعت کا مطلب تائید، سفارش یا ایمان و عمل "
           "کی دعوت نہیں۔"),
    "ja": ("本テキストは研究上の参考資料としてのみ公開されており、その内容について"
           "何ら判断を加えるものではありません。公開は承認、推奨、信仰や行動への"
           "勧誘を意味しません。"),
    "id": ("Teks ini diterbitkan semata-mata sebagai rujukan penelitian, tanpa "
           "penilaian atas isinya. Penerbitan bukanlah pengesahan, rekomendasi, "
           "atau ajakan untuk percaya maupun bertindak."),
}
NOTES_LABEL = {"ar": "الحواشي", "fa": "حواشی", "ur": "حواشی",
               "en": "Notes", "fr": "Notes", "es": "Notas", "pt": "Notas",
               "ru": "Примечания", "zh": "注释", "hi": "टिप्पणियाँ",
               "ja": "注記", "id": "Catatan"}
TOC_LABEL = {"ar": "فهرس المحتويات", "fa": "فهرست مطالب",
             "ur": "فہرست مضامین", "en": "Contents",
             "fr": "Table des matières", "es": "Índice", "pt": "Sumário",
             "ru": "Содержание", "zh": "目录", "hi": "विषय-सूची",
             "ja": "目次", "id": "Daftar Isi"}

CSS = """@charset "utf-8";
body { font-family: serif; line-height: 1.7; margin: 0 5%; text-align: justify; }
html[lang="ar"] body, html[lang="fa"] body, html[lang="ur"] body {
  font-family: "Amiri", "Noto Naskh Arabic", "Vazirmatn", serif;
}
html[lang="hi"] body { font-family: "Noto Serif Devanagari", "Noto Serif", serif; }
html[lang="zh"] body { font-family: "Noto Serif SC", "Noto Serif", serif; }
html[lang="ru"] body, html[lang="en"] body, html[lang="fr"] body,
html[lang="es"] body, html[lang="pt"] body, html[lang="id"] body {
  font-family: "Noto Serif", serif;
}
html[lang="ja"] body {
  font-family: "Noto Serif JP", "Noto Serif", serif;
}
h1 { font-size: 1.4em; text-align: center; margin: 1.2em 0 0.6em; }
h2 { font-size: 1.1em; margin: 1.4em 0 0.5em; }
.eshia-heading-notes { font-size: 0.88em; margin: 0 0 1em; padding-inline-start: 1em; border-inline-start: 2px solid #c9c2b4; color: #4a453c; }
.notes { font-size: 0.85em; margin-top: 2em; border-top: 1px solid #999;
         padding-top: 0.6em; }
.notes li { margin-bottom: 0.3em; }
a.noteref { text-decoration: none; vertical-align: super; font-size: 0.75em; }
/* Print page markers and the printer's rules are not rendered: an EPUB is a
   reflowable flow. The anchors stay in the markup (empty, zero footprint). */
.notice { font-size: 0.9em; background: #f5f0e6; padding: 0.8em;
          margin: 1.5em 0; }
.meta { text-align: center; color: #555; font-size: 0.9em; }
img { max-width: 100%; }
"""


def esc_text(s: str) -> str:
    return escape(s or "")


def chapter_slug(i: int) -> str:
    return f"ch{i:03d}"


def render_blocks(blocks: list[dict], notes: list[tuple[str, str]]) -> str:
    """Render one chapter body. Footnote bodies are collected into `notes`
    as (id, text) and referenced from the text."""
    out: list[str] = []
    seen_pages: set = set()

    def pagebreak(n):
        if n in seen_pages:
            return ""
        seen_pages.add(n)
        return (f'<span epub:type="pagebreak" '
                f'id="p{n}" role="doc-pagebreak"></span>')

    for b in blocks:
        t = b.get("type")
        if t == "page":
            n = b.get("n")
            # An EPUB is a reflowable flow: no print page numbers are shown.
            # The anchor stays (empty, zero visual footprint) so the print
            # edition remains citable and the page list stays valid. A page
            # number may survive both as a page block and in pages[] after
            # reflow — emit its anchor only once per document (unique ID).
            out.append(pagebreak(n))
        elif t == "h":
            txt = b.get("text", "").strip()
            if txt:
                out.append(f"<h2>{esc_text(txt)}</h2>")
        elif t == "hr":
            # The source's <hr> closes a printed page; rendering it would
            # chop the flow the same way the page numbers do. Data untouched.
            continue
        elif t == "image":
            alt = b.get("alt") or ""
            media = b.get("media")
            if media:
                # the file itself ships in the archive (see images[] below)
                out.append(f'<p><img src="images/{Path(media).name}" '
                           f'alt="{esc_text(alt)}"/></p>')
            else:
                out.append(f"<p><em>[{esc_text(alt)}]</em></p>")
        elif t == "p":
            body = paragraph_html(b, notes)
            if body:
                marks = "".join(pagebreak(n) for n in (b.get("pages") or []))
                out.append(f"<p>{marks}{body}</p>")
    return "\n".join(out)


def paragraph_html(b: dict, notes: list[tuple[str, str]]) -> str:
    text = b.get("text", "")
    if not text.strip():
        return ""
    fns = b.get("footnotes") or []
    table = {str(f.get("ref")): f.get("text", "") for f in fns}

    # One note per reference *within this paragraph*: a repeated (N) must
    # point at the same note, otherwise the same footnote is printed twice.
    by_ref: dict[str, str] = {}

    def sub(m: re.Match) -> str:
        ref = m.group(1)
        body = table.get(ref)
        if not body:
            return m.group(0)                     # leave plain numbers alone
        fid = by_ref.get(ref)
        if fid is None:
            fid = f"fn-{ref}-{len(notes)}"
            by_ref[ref] = fid
            notes.append((fid, body))
        return (f'<a class="noteref" href="#{fid}" epub:type="noteref" '
                f'role="doc-noteref">{ref}</a>')

    html = esc_text(text)
    html = re.sub(r"\((\d{1,3})\)", sub, html)

    # A note with no inline marker still belongs to this passage. This corpus
    # attaches notes to the block without writing `(N)` anywhere in the text,
    # so without this the note is never collected and the whole notes section
    # comes out empty — 202 notes silently vanished from the EPUB. Append the
    # marker at the end of the paragraph, exactly as build_pdf does, so every
    # note is emitted and links back to the passage it annotates.
    for f in fns:
        ref = str(f.get("ref", "")).strip()
        body = f.get("text", "")
        if not ref or not body.strip() or ref in by_ref:
            continue
        fid = f"fn-{ref}-{len(notes)}"
        by_ref[ref] = fid
        notes.append((fid, body))
        html += (f'<a class="noteref" href="#{fid}" epub:type="noteref" '
                 f'role="doc-noteref">{esc_text(ref)}</a>')
    return html


def notes_section(notes: list[tuple[str, str]], lang: str = "en") -> str:
    if not notes:
        return ""
    items = "\n".join(
        f'<li id="{fid}"><a href="#{fid}" epub:type="backlink" '
        f'role="doc-backlink">&#x21A9;</a> {esc_text(txt)}</li>'
        for fid, txt in notes)
    label = NOTES_LABEL.get(lang, "Notes")
    return (f'<section epub:type="footnotes">'
            f'<h2>{esc_text(label)}</h2><ol class="notes">{items}</ol></section>')


def build(repo: Path, lang: str, version: str, book: dict | None = None) -> Path:
    """Build the EPUB. `book` overrides the loaded text — used to build one
    volume of a multi-volume work at a time (tools/build_volumes.py)."""
    if book is None:
        try:
            book = bookio.load_book(repo, lang)
        except bookio.BookError as exc:
            raise SystemExit(f"{exc} — run extract_epub.py first")

    slug = book.get("slug") or repo.name
    rtl = book.get("direction") == "rtl"
    direction = "rtl" if rtl else "ltr"
    title = _book_title(book)
    author = _book_author(repo)
    notice = NOTICE.get(lang, NOTICE["en"])
    notice_lang = lang if lang in NOTICE else "en"
    identifier = f"urn:uuid:{_uuid5(f'{slug}|{lang}|{version}')}"

    out_dir = repo / "epub"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{slug}-{lang}-{version}.epub"

    # --- build chapter documents -----------------------------------------
    chapters_doc: list[tuple[str, str, str]] = []   # (id, title, xhtml)
    for i, ch in enumerate(book["chapters"], 1):
        cid = chapter_slug(i)
        notes: list[tuple[str, str]] = []
        body = render_blocks(ch.get("blocks") or [], notes)
        if not body.strip() and not ch.get("title"):
            continue
        ctitle = esc_text(ch.get("title") or "")
        # heading notes are rendered visibly, not as footnotes: they have no
        # in-text reference, and an unreferenced footnote is dropped/stranded
        chapter_notes = ""
        heading_notes = [f.get("text", "") for f in ch.get("footnotes") or []]
        heading_notes = [h for h in heading_notes if h.strip()]
        if heading_notes:
            items = "\n".join(
                f"<p class=\"eshia-heading-note\">{i+1}. {esc_text(h)}</p>"
                for i, h in enumerate(heading_notes))
            chapter_notes = f"<div class=\"eshia-heading-notes\">{items}</div>"
        # body footnotes are a separate section and must always be emitted
        chapter_notes = (chapter_notes + "\n" if chapter_notes else "") \
            + notes_section(notes, lang)
        xhtml = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="{lang}" xml:lang="{lang}" dir="{direction}">
<head><title>{ctitle or cid}</title><link rel="stylesheet" type="text/css" href="styles.css"/></head>
<body>
<h1>{ctitle}</h1>
{body}
{chapter_notes}
</body>
</html>
"""
        chapters_doc.append((cid, ch.get("title") or cid, xhtml))

    # --- title page --------------------------------------------------------
    title_xhtml = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="{lang}" xml:lang="{lang}" dir="{direction}">
<head><title>{esc_text(title)}</title><link rel="stylesheet" type="text/css" href="styles.css"/></head>
<body>
<h1>{esc_text(title)}</h1>
<p class="meta">{esc_text(author)}</p>
<p class="meta">source id: {esc_text(str(_source_id(book)))}</p>
<div class="notice" lang="{notice_lang}" dir="{'rtl' if notice_lang in ('ar','fa','ur') else 'ltr'}">{esc_text(notice)}</div>
<p class="meta">Eshia reference archive &#x00B7; publication is not endorsement</p>
</body>
</html>
"""

    # --- package.opf -------------------------------------------------------
    manifest = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="css" href="styles.css" media-type="text/css"/>',
        '<item id="title" href="title.xhtml" media-type="application/xhtml+xml"/>',
    ]
    spine = ['<itemref idref="title"/>']
    for cid, _t, _x in chapters_doc:
        manifest.append(f'<item id="{cid}" href="{cid}.xhtml" '
                        f'media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="{cid}"/>')

    # Images the text references ship as real files. Without this the
    # frontispiece and the closing figure degraded to an [alt] placeholder
    # and the reader never saw them.
    images: dict[str, str] = {}
    for ch in book["chapters"]:
        for b in ch.get("blocks") or []:
            if b.get("type") == "image" and b.get("media"):
                images.setdefault(str(b["media"]), Path(str(b["media"])).name)
    for media, name in images.items():
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                "gif": "image/gif", "svg": "image/svg+xml"}.get(
                    ext, "image/octet-stream")
        manifest.append(f'<item id="img-{Path(name).stem}" '
                        f'href="images/{name}" media-type="{mime}"/>')

    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="pub-id" xml:lang="{lang}">
  <metadata xmlns:dc="{DC}">
    <dc:identifier id="pub-id">{identifier}</dc:identifier>
    <dc:title>{esc_text(title)}</dc:title>
    <dc:creator>{esc_text(author)}</dc:creator>
    <dc:language>{lang}</dc:language>
    <dc:source>source id {_source_id(book)}</dc:source>
    <meta property="dcterms:modified">{_modified()}</meta>
    <dc:rights>Reference archive. Source text published under a free
      publication licence; see https://creativecommons.org/licenses/by-nc-sa/4.0/
      Publication is not endorsement.</dc:rights>
  </metadata>
  <manifest>
    {chr(10).join("    " + m for m in manifest)}
  </manifest>
  <spine>
    {chr(10).join("    " + s for s in spine)}
  </spine>
</package>
"""

    # --- nav.xhtml ---------------------------------------------------------
    nav_items = "\n".join(
        f'      <li><a href="{cid}.xhtml">{esc_text(t)}</a></li>'
        for cid, t, _x in chapters_doc)
    toc_label = esc_text(TOC_LABEL.get(lang, "Contents"))
    nav = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="{lang}">
<head><title>{toc_label}</title></head>
<body>
  <nav epub:type="toc" id="toc">
    <h1>{toc_label}</h1>
    <ol>
      <li><a href="title.xhtml">{esc_text(title)}</a></li>
{nav_items}
    </ol>
  </nav>
</body>
</html>
"""

    container = """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/package.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""

    # --- write the archive -------------------------------------------------
    with zipfile.ZipFile(out_path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip",
                   compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", container,
                   compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/package.opf", opf,
                   compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/nav.xhtml", nav,
                   compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/styles.css", CSS,
                   compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/title.xhtml", title_xhtml,
                   compress_type=zipfile.ZIP_DEFLATED)
        for cid, _t, xhtml in chapters_doc:
            z.writestr(f"OEBPS/{cid}.xhtml", xhtml,
                       compress_type=zipfile.ZIP_DEFLATED)
        # Figures belong to the SOURCE layer: the Arabic master ships
        # content/ar/media/, and a translation has no media of its own.
        # Resolving under the TARGET language made every translated EPUB
        # declare the two figures in the manifest and then omit the bytes —
        # epubcheck failed with "could not be found" for all of them.
        img_langs = [book.get("source_language") or "ar", lang]
        for media, name in images.items():
            src = next((repo / "content" / l / media
                        for l in dict.fromkeys(img_langs)
                        if (repo / "content" / l / media).exists()), None)
            if src is not None:
                z.write(str(src), f"OEBPS/images/{name}",
                        compress_type=zipfile.ZIP_DEFLATED)

    size = out_path.stat().st_size
    print(f"[epub] {out_path.name}  ({len(chapters_doc)} chapters, "
          f"{size // 1024} KB)")
    return out_path


# ---------------------------------------------------------------- helpers

def _book_title(book: dict) -> str:
    if (book.get("title") or "").strip():
        return str(book["title"]).strip()
    for ch in book["chapters"]:
        if ch.get("title"):
            return ch["title"]
    return book.get("slug", "Untitled")


def _book_author(repo: Path) -> str:
    try:
        yml = (repo / "book.yml").read_text(encoding="utf-8")
    except OSError:
        return ""
    m = re.search(r"^author:\s*\n((?:[ \t]+\S.*\n)*)", yml, re.M)
    if not m:
        return ""
    inner = re.search(r'^\s+original:\s*"?([^"\n]+?)"?\s*$', m.group(1), re.M)
    return inner.group(1).strip() if inner else ""


def _source_id(book: dict) -> str:
    sf = (book.get("source_files") or [""])[0]
    if sf.endswith(".ctx") or sf.lower().startswith("tarid"):
        return "Tarid"
    if sf.lower().startswith("independent"):
        return "Independent"
    return sf.split("-")[0]


def _uuid5(name: str) -> str:
    import hashlib
    h = hashlib.sha1(name.encode()).hexdigest()
    return (f"{h[0:8]}-{h[8:12]}-5{h[13:16]}-8{h[17:20]}-{h[20:32]}")


def _modified() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--lang", default=None)
    ap.add_argument("--version", default="1.0.0")
    a = ap.parse_args()
    repo = Path(a.repo)
    lang = a.lang
    if not lang:
        m = re.search(r'^language:\s*"?([a-zA-Z-]+)"?\s*$',
                      (repo / "book.yml").read_text(encoding="utf-8"), re.M)
        lang = (m.group(1) if m else "ar").lower()
    build(repo, lang, a.version)


if __name__ == "__main__":
    main()
