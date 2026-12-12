#!/usr/bin/env python3
"""Extract structured, verbatim content from source EPUBs.

Design rules (see PURPOSE.md):
  * Text is VERBATIM. No rewriting, no censoring, no summarising.
  * Only *technical* restructuring: chapters, blocks, page markers, footnotes.
  * Anything we add later (notes, translations) lives in separate layers.

Output (per repo):
  content/<lang>/book.json   machine-readable canonical content
  content/<lang>/book.md     human-readable mirror (same text)
  content/<lang>/media/      images referenced by the text (if any)

Usage:
  python3 extract_epub.py --repo /home/seyal/Eshia-books/al-tawhid
"""
from __future__ import annotations

import argparse
import html as htmllib
import json
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402

from lxml import html as lhtml

# ---------------------------------------------------------------- constants

HEADING_TAGS = {f"h{i}" for i in range(1, 7)}
SKIP_TAGS = {"script", "style", "head", "meta", "link", "title", "noscript"}
CONTAINER_TAGS = {
    "html", "body", "div", "section", "article", "main", "header", "footer",
    "nav", "aside", "blockquote", "center", "ul", "ol", "li", "dl", "dt",
    "dd", "table", "tbody", "thead", "tfoot", "tr", "td", "th", "figure",
    "figcaption", "form", "fieldset", "font", "span", "big", "small", "a",
}

# Print page furniture. The colon is OPTIONAL: most editions write the
# marker as "ص 42" (space) rather than "ص: 42", and requiring the colon made
# 520 of 558 markers fall through to the paragraph path — they landed in the
# body as one-line "paragraphs" and shredded the reading flow.
PAGE_RE = re.compile(r"^\s*[صصف]\s*[:：]?\s*(\d+)\s*$")
PAGE_PREFIX_RE = re.compile(r"^\s*[صصف]\s*[:：]?\s*(\d+)\s*[\.،,]?\s*")
IMG_PLACEHOLDER_RE = re.compile(r"^\s*\[?\s*(تصویر[^\]]*?)\s*\]?\s*$")
HADITH_NUM_RE = re.compile(r"^\s*(\d{1,4})\s*[-–—]\s+")
NOTE_LINK_CLASS = "contentnotelink"

RTL_LANGS = {"ar", "fa", "ur", "he", "ps", "ku", "ckb", "sd"}


# ---------------------------------------------------------------- helpers

def natural_key(s: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def read_yml_scalar(text: str, key: str) -> str | None:
    m = re.search(rf"^{re.escape(key)}:\s*(.+?)\s*$", text, re.M)
    if not m:
        return None
    val = m.group(1).split("#", 1)[0].strip()
    if val.startswith('"') or val.startswith("'"):
        try:
            return json.loads(val) if val[0] == '"' else val[1:-1]
        except Exception:
            return val.strip('"\'')
    return val or None


def norm_ws(s: str) -> str:
    s = s.replace("\r", "").replace("\u00a0", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r" *\n *", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def norm_inline(s: str) -> str:
    s = s.replace("\r", "").replace("\u00a0", " ")
    return re.sub(r"[ \t]+", " ", s).strip()


# ---------------------------------------------------------------- EPUB parse

def opf_path(z: zipfile.ZipFile) -> str:
    ct = z.read("META-INF/container.xml").decode("utf8", "replace")
    return re.search(r'full-path="([^"]+)"', ct).group(1)


def parse_nav(z: zipfile.ZipFile, base: str, href: str):
    """Return ordered [(anchor|None, title, depth), ...] from the NCX/nav."""
    try:
        raw = z.read(f"{base}/{href}" if base else href)
    except KeyError:
        return []
    from xml.etree import ElementTree as ET
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return []

    # detect ncx vs epub3 nav
    is_ncx = root.tag.endswith("ncx")
    out = []

    if is_ncx:
        NS = "{http://www.daisy.org/z3986/2005/ncx/}"
        # navPoints nest inside <navMap> (and inside each other), so a single
        # descendant pass + depth from the parent chain is the correct walk.
        parents = {}
        for np in root.iter(NS + "navPoint"):
            for child in np:
                parents[child] = np
        for np in root.iter(NS + "navPoint"):
            depth = 0
            cur = parents.get(np)
            while cur is not None:
                depth += 1
                cur = parents.get(cur)
            lab = np.find(NS + "navLabel")
            txt_el = lab.find(NS + "text") if lab is not None else None
            title = (txt_el.text or "") if txt_el is not None else ""
            cont = np.find(NS + "content")
            src = cont.get("src") if cont is not None else ""
            file_part, _, anchor = src.partition("#")
            out.append((anchor or None, norm_inline(title), depth,
                        Path(file_part).name))
    else:  # EPUB3 <nav epub:type="toc">
        for a in root.iter("{http://www.w3.org/1999/xhtml}a"):
            src = a.get("href", "")
            file_part, _, anchor = src.partition("#")
            out.append((anchor or None, norm_inline(a.text_content()), 0,
                        Path(file_part).name))
    return out


def parse_spine(z: zipfile.ZipFile, opf: str) -> tuple[list[str], dict, str]:
    raw = z.read(opf).decode("utf8", "replace")
    base = opf.rsplit("/", 1)[0] if "/" in opf else ""
    items = {}
    for m in re.finditer(r"<item\b[^>]*>", raw):
        tag = m.group(0)
        idm = re.search(r'\bid="([^"]+)"', tag)
        hm = re.search(r'\bhref="([^"]+)"', tag)
        mm = re.search(r'\bmedia-type="([^"]+)"', tag)
        if idm and hm:
            items[idm.group(1)] = (hm.group(1), mm.group(1) if mm else "")
    spine = re.findall(r'<itemref\b[^>]*\bidref="([^"]+)"', raw)
    files = []
    for s in spine:
        if s in items:
            files.append(items[s][0])
    # toc id -> nav href
    tm = re.search(r'<spine\b[^>]*\btoc="([^"]+)"', raw)
    nav_href = items[tm.group(1)][0] if tm and tm.group(1) in items else ""
    if not nav_href:
        for k, (h, mt) in items.items():
            if "ncx" in mt or h.endswith(".ncx"):
                nav_href = h
                break
    return files, items, nav_href, base


# ---------------------------------------------------------------- blocks

class BlockBuilder:
    def __init__(self):
        self.out: list[dict] = []

    # -- inline ----------------------------------------------------------
    def para(self, el) -> dict:
        parts: list[str] = []
        footnotes: list[dict] = []
        if el.text:
            parts.append(el.text)
        self._walk_inline(el, parts, footnotes)
        text = norm_ws("".join(parts))
        blk: dict = {"type": "p", "text": text}
        if footnotes:
            blk["footnotes"] = footnotes
        return blk

    def _walk_inline(self, node, parts, footnotes):
        for c in node:
            if not isinstance(c.tag, str):  # comment / PIs
                if c.tail:
                    parts.append(c.tail)
                continue
            t = c.tag.lower()
            cls = c.get("class") or ""
            if t == "br":
                parts.append("\n")
            elif t == "a" and NOTE_LINK_CLASS in cls:
                digits = re.sub(r"\D", "", c.text or "")
                title = htmllib.unescape(c.get("title") or "").strip()
                ref = int(digits) if digits else (len(footnotes) + 1)
                footnotes.append({"ref": ref, "text": norm_ws(title)})
                parts.append(f"({ref})")
            elif t == "img":
                alt = c.get("alt") or "image"
                parts.append(f" [{alt}] ")
            else:
                if c.text:
                    parts.append(c.text)
                self._walk_inline(c, parts, footnotes)
            if c.tail:
                parts.append(c.tail)

    # -- dispatch --------------------------------------------------------
    def emit_from(self, el, on_anchor):
        """Walk children AND the text that sits between them.

        Calibre output freely mixes bare text nodes with elements
        (<h1>title</h1>text<p> </p>more text). Ignoring `.text`/`.tail`
        silently drops that text — historically up to 0.4% of a book.
        """
        if el.text and el.text.strip():
            self._absorb(el.text)
        for child in el:
            self._handle(child, on_anchor)
            if child.tail and child.tail.strip():
                self._absorb(child.tail)

    def _absorb(self, text: str):
        """Turn a stranded text node into its own paragraph."""
        t = norm_ws(text)
        if not t:
            return
        # layout crumbs: a lone dash, a stray bracket, page furniture
        if len(t) < 3 and not any(ch.isalnum() for ch in t):
            return
        # Page furniture reaches us as a *stranded text node*, not as a <p>:
        #   <div class="page" id="calibre_pb_0"></div>ص:2<p .../>
        # so it never went through _emit_para and the PAGE_RE check never
        # ran. Without this it lands in the body as a one-line "paragraph"
        # and shreds the reading flow (557 of them in nahj-al-balagha).
        m = PAGE_RE.match(t)
        if m:
            self.out.append({"type": "page", "n": int(m.group(1))})
            return
        mp = PAGE_PREFIX_RE.match(t)
        if mp:
            self.out.append({"type": "page", "n": int(mp.group(1))})
            rest = t[mp.end():].strip()
            if rest:
                self.out.append({"type": "p", "text": rest})
            return
        self.out.append({"type": "p", "text": t})

    def _handle(self, node, on_anchor):
        if not isinstance(node.tag, str):
            return
        tag = node.tag.lower()
        if tag in SKIP_TAGS:
            return
        cid = node.get("id") or node.get("name")
        if cid:
            on_anchor(cid)
        if tag in HEADING_TAGS:
            txt = norm_inline(node.text_content())
            if txt:
                self.out.append({"type": "h", "level": int(tag[1]), "text": txt})
        elif tag == "p":
            self._emit_para(node)
        elif tag == "hr":
            self.out.append({"type": "hr"})
        elif tag == "img":
            self.out.append({"type": "image", "src": node.get("src"),
                             "alt": node.get("alt") or ""})
        elif tag in CONTAINER_TAGS:
            before = len(self.out)
            self.emit_from(node, on_anchor)
            if len(self.out) == before:
                direct = (node.text or "") + "".join(c.tail or "" for c in node)
                direct = norm_ws(direct)
                if direct:
                    self.out.append({"type": "p", "text": direct})
        else:
            before = len(self.out)
            self.emit_from(node, on_anchor)
            if len(self.out) == before and node.text and norm_ws(node.text):
                self.out.append({"type": "p", "text": norm_ws(node.text)})

    def _emit_para(self, node):
        blk = self.para(node)
        text = blk.get("text", "")
        if not text and not blk.get("footnotes"):
            return
        m = PAGE_RE.match(text)
        if m:
            self.out.append({"type": "page", "n": int(m.group(1))})
            return
        mp = PAGE_PREFIX_RE.match(text)
        if mp:
            self.out.append({"type": "page", "n": int(mp.group(1))})
            rest = text[mp.end():].strip()
            if rest:
                self.out.append(self._rebuild(rest, blk))
            return
        mi = IMG_PLACEHOLDER_RE.match(text)
        if mi and not blk.get("footnotes"):
            self.out.append({"type": "image", "src": None,
                             "alt": mi.group(1).strip()})
            return
        self.out.append(self._rebuild(text, blk))

    @staticmethod
    def _rebuild(text: str, blk: dict) -> dict:
        out: dict = {"type": "p", "text": text}
        if blk.get("footnotes"):
            out["footnotes"] = blk["footnotes"]
        mh = HADITH_NUM_RE.match(text)
        if mh:
            out["n"] = int(mh.group(1))
        return out


# ---------------------------------------------------------------- main pass

def extract_repo(repo: Path, lang: str | None = None, verbose: bool = True):
    bookyml = (repo / "book.yml").read_text(encoding="utf-8")
    slug = read_yml_scalar(bookyml, "slug") or repo.name
    source_lang = read_yml_scalar(bookyml, "language") or "ar"
    lang = lang or source_lang
    direction = "rtl" if lang in RTL_LANGS else "ltr"

    epubs = sorted((repo / "source").glob("*.epub"), key=lambda p: natural_key(p.name))
    if not epubs:
        raise SystemExit(f"no source epubs in {repo/'source'}")

    chapters: list[dict] = []
    current: dict | None = None
    stats = {"files": 0, "blocks": 0, "pages": 0, "footnotes": 0,
             "images": 0, "unresolved_anchors": 0, "volumes": len(epubs),
             "volumes_skipped_corrupt": 0}
    media_out = repo / "content" / lang / "media"
    media_out.mkdir(parents=True, exist_ok=True)
    copied_media = set()

    def open_chapter(title: str, depth: int, vol: int, seq: int,
                     source_ref: str):
        nonlocal current
        current = {"id": f"ch-{seq:03d}", "title": title, "depth": depth,
                   "volume": vol, "source_ref": source_ref, "blocks": []}
        chapters.append(current)

    seq = 0
    corrupt: list[str] = []
    for vol, epub in enumerate(epubs, 1):
        try:
            zf = zipfile.ZipFile(epub)
        except zipfile.BadZipFile:
            # A truncated download must not take the whole book down: skip
            # the volume, record it, and carry on with the readable ones.
            corrupt.append(epub.name)
            print(f"[extract] SKIP corrupt volume: {epub.name}")
            continue
        with zf as z:
            opf = opf_path(z)
            files, items, nav_href, base = parse_spine(z, opf)
            navs = parse_nav(z, base, nav_href)

            # group nav entries by file, preserving order
            nav_by_file: dict[str, list] = {}
            for anchor, title, depth, fname in navs:
                nav_by_file.setdefault(fname, []).append(
                    (anchor, title, depth))

            for fname in files:
                try:
                    raw = z.read(f"{base}/{fname}" if base else fname)
                except KeyError:
                    continue
                stats["files"] += 1
                try:
                    doc = lhtml.fromstring(raw)
                except Exception:
                    continue
                body = doc.find(".//body")
                if body is None:
                    body = doc

                file_navs = nav_by_file.get(Path(fname).name, [])
                # navs without an anchor start a chapter at the file's top;
                # navs with an anchor open when that element is reached.
                pending: list = []
                for anchor, title, depth in file_navs:
                    if anchor:
                        pending.append([anchor, title, depth])
                    else:
                        seq += 1
                        open_chapter(title, depth, vol, seq, fname)

                bb = BlockBuilder()
                seq_box = [seq]

                def on_anchor(aid):
                    """Open the first pending chapter whose anchor matches."""
                    for i, entry in enumerate(pending):
                        if entry[0] == aid:
                            seq_box[0] += 1
                            open_chapter(entry[1], entry[2], vol, seq_box[0],
                                         fname)
                            pending.pop(i)
                            return
                    if pending:
                        stats["unresolved_anchors"] += 1

                bb.emit_from(body, on_anchor)
                seq = seq_box[0]

                # attach blocks
                if current is None:
                    seq += 1
                    open_chapter("", 0, vol, seq, fname)
                for blk in bb.out:
                    if blk["type"] == "page":
                        stats["pages"] += 1
                    elif blk["type"] == "p":
                        stats["footnotes"] += len(blk.get("footnotes", []))
                    elif blk["type"] == "image":
                        stats["images"] += 1
                        src = blk.get("src")
                        if src and src not in copied_media:
                            member = f"{base}/{Path(src).name}" if base else src
                            # resolve relative to the htm file dir
                            cand = str((Path(base) / src)) if base else src
                            for try_path in (member, cand, src):
                                try:
                                    data = z.read(try_path)
                                    (media_out / Path(src).name).write_bytes(data)
                                    blk["media"] = f"media/{Path(src).name}"
                                    copied_media.add(src)
                                    break
                                except KeyError:
                                    continue
                    current["blocks"].append(blk)
                    stats["blocks"] += 1

    stats["volumes_skipped_corrupt"] = len(corrupt)
    if corrupt and not stats["files"]:
        raise SystemExit(
            f"[extract] every volume of {repo.name} is unreadable: "
            f"{', '.join(corrupt)}")
    if corrupt:
        print(f"[extract] {len(corrupt)} corrupt volume(s) skipped: "
              f"{', '.join(corrupt)}")

    # drop chapters that carry no content (TOC entries pointing at a file
    # whose body was already claimed by a deeper entry)
    chapters[:] = [c for c in chapters if c["blocks"]]
    for i, c in enumerate(chapters, 1):
        c["id"] = f"ch-{i:03d}"

    book = {
        "schema": "eshia.content/v1",
        "slug": slug,
        "language": lang,
        "direction": direction,
        "source_language": source_lang,
        "source_files": [p.name for p in epubs],
        "stats": stats,
        "chapters": chapters,
    }

    out_dir = repo / "content" / lang
    out_dir.mkdir(parents=True, exist_ok=True)
    bookio.save_book(repo, lang, book)
    (out_dir / "book.md").write_text(render_markdown(book), encoding="utf-8")

    if verbose:
        print(f"[extract] {slug} ({lang}): "
              f"{stats['files']} files, {len(chapters)} chapters, "
              f"{stats['blocks']} blocks, {stats['pages']} page markers, "
              f"{stats['footnotes']} footnotes, {stats['images']} images, "
              f"{stats['volumes']} volume(s)")
        if stats["unresolved_anchors"]:
            print(f"[extract]   note: {stats['unresolved_anchors']} "
                  f"toc anchors not found in text")
    return book


# ---------------------------------------------------------------- markdown

def render_markdown(book: dict) -> str:
    lines = [f"<!-- slug: {book['slug']}  lang: {book['language']} -->",
             f"<!-- source: {', '.join(book['source_files'])} -->", ""]
    for ch in book["chapters"]:
        if ch["title"]:
            level = min(2 + ch.get("depth", 0), 6)
            lines.append(f"{'#' * level} {ch['title']}")
            lines.append(f"<!-- source_ref: {ch['source_ref']} -->")
            lines.append("")
        for blk in ch["blocks"]:
            t = blk["type"]
            if t == "page":
                lines.append(f"<!-- page:{blk['n']} -->")
            elif t == "h":
                lines.append("")
                lines.append(f"{'#' * min(2 + blk.get('level', 4) - 1, 6)} "
                             f"{blk['text']}")
                lines.append("")
            elif t == "hr":
                lines.append("")
                lines.append("---")
                lines.append("")
            elif t == "image":
                lines.append(f"![{blk.get('alt', '')}]({blk.get('src') or ''})")
                lines.append("")
            elif t == "p":
                txt = blk["text"]
                if txt:
                    lines.append(txt)
                    lines.append("")
                for fn in blk.get("footnotes", []):
                    lines.append(f"> [^{fn['ref']}] {fn['text']}")
                    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- cli

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True, help="path to a book repo")
    ap.add_argument("--lang", default=None,
                    help="output language (default: source language)")
    args = ap.parse_args()
    extract_repo(Path(args.repo), args.lang)


if __name__ == "__main__":
    main()
