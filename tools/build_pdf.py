#!/usr/bin/env python3
"""Build a printable PDF from extracted content using ConTeXt LMTX.

  python3 tools/build_pdf.py --repo <book-repo> [--lang ar] [--sample N]

Reads  content/<lang>/book.json   (produced by extract_epub.py / translate.py)
Writes pdf/<slug>-<lang>.pdf      plus the .ctx source next to it

Design rules (see PURPOSE.md):
  * the text is passed through VERBATIM — only TeX metacharacters are escaped
  * the "publication is not endorsement" notice is required on the title page
  * original print page numbers are preserved inline, so the PDF stays
    citable against the source edition (margin placement made ConTeXt
    fail on the long books — see render_block)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402
from fonts import FONT_BY_LANG, provision  # noqa: E402

CONTEXT_BIN = "/home/seyal/context/tex/texmf-linux-64/bin"

# languages whose paragraphs run right-to-left
RTL_LANGS = {"ar", "fa", "ur"}

# ---------------------------------------------------------------- escaping

_TEX_SPECIALS = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "&": r"\&",
    "%": r"\%",
    "#": r"\#",
    "_": r"\_",
    "$": r"\$",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_SPECIAL_RE = re.compile("[" + re.escape("".join(_TEX_SPECIALS)) + "]")


# One numeral set per language for everything the reader sees. Only ever
# applied to user-facing text — TeX tokens such as {\char"7C}, 0.8\textwidth
# or 1.55em never travel through esc(), and the `|` substitution below runs
# AFTER this, so its hex digits stay intact.
NUMERALS = {"ar": "\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669",
            "fa": "\u06F0\u06F1\u06F2\u06F3\u06F4\u06F5\u06F6\u06F7\u06F8\u06F9",
            "ur": "\u06F0\u06F1\u06F2\u06F3\u06F4\u06F5\u06F6\u06F7\u06F8\u06F9"}
_DIGIT_SOURCES = ("0123456789",
                  "\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669",
                  "\u06F0\u06F1\u06F2\u06F3\u06F4\u06F5\u06F6\u06F7\u06F8\u06F9")
_NUM_LANG = "en"   # set by build()


def unify_digits(s: str) -> str:
    """Fold every digit script into the language's own numeral set.

    The books mix ASCII, Arabic-Indic and Persian digits (2,852 vs 60 in
    nahj-al-balagha alone), so a single page could show `13-`, `۱۳-` and
    `١٣-` side by side.
    """
    target = NUMERALS.get(_NUM_LANG)
    if not target:
        return s
    for src in _DIGIT_SOURCES:
        if src != target:
            s = s.translate(str.maketrans(src, target))
    return s


def esc(s: str, digits: bool = True) -> str:
    """Escape TeX metacharacters and normalise whitespace.

    Arabic/Persian/other letters pass through untouched. Whitespace is
    collapsed first because footnote text often carries the source's own
    line breaks; a break inside a macro argument makes ConTeXt's note
    handler fail with `Argument of ... has an extra }`.
    """
    if not s:
        return ""
    s = re.sub(r"[\t\r\n\u00a0]+", " ", s).strip()
    if digits:
        s = unify_digits(s)
    s = _SPECIAL_RE.sub(lambda m: _TEX_SPECIALS[m.group(0)], s)
    # After escaping, not before: otherwise the backslash and braces inserted
    # here would be escaped a second time and printed literally.
    # ConTeXt keeps | active in body text; a literal one derails its argument
    # scanning (`Argument of ... has an extra }`, which surfaces far away as
    # `file ended when scanning an argument`). Emit the real glyph instead.
    s = s.replace("|", '{\\char"7C}')
    return s


# ConTeXt's line-breaker searches a paragraph for the cheapest set of breaks.
# Past a few thousand characters that search blows up in Lua with
# `typo-lin.lmt:388 '__index' chain too long`. Paragraphs longer than this
# are split at sentence boundaries before they reach the engine. Only the PDF
# is affected: book.json keeps one paragraph == one block, and the split
# never happens inside a \footnote{...}.
MAX_TEX_PARAGRAPH = 1800
_SENTENCE_END = ".?!;\u061b\u061f:\u06d4"


def split_long_paragraph(tex: str, limit: int = MAX_TEX_PARAGRAPH) -> list[str]:
    """Split `tex` at sentence boundaries that sit at brace depth 0."""
    if len(tex) <= limit:
        return [tex]
    bounds: list[int] = []
    depth = 0
    i = 0
    while i < len(tex):
        if tex.startswith(r"\\{", i) or tex.startswith(r"\\}", i):
            i += 2
            continue
        c = tex[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif depth == 0 and c in _SENTENCE_END and (
                i + 1 >= len(tex) or tex[i + 1] in " \n"):
            bounds.append(i + 1)
        i += 1
    if not bounds:
        return [tex]
    pieces: list[str] = []
    start = 0
    for b in bounds:
        if b - start >= limit:
            piece = tex[start:b].strip()
            if piece:
                pieces.append(piece)
            start = b
    tail = tex[start:].strip()
    if tail:
        pieces.append(tail)
    return pieces or [tex]


# ------------------------------------------------------------------ notices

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

# ------------------------------------------------------------------ blocks

class _NoteSink:
    """Endnotes of the current major division.

    `display` restarts at 1 for each notes section; `next_id` never resets,
    so the anchor ids (fn:… / fnref:…) stay unique in the whole PDF.
    """

    def __init__(self) -> None:
        self.notes: list[tuple[str, int, str]] = []   # (id, display, body)
        self.display = 0
        self.next_id = 0

    def add(self, body: str) -> tuple[str, int]:
        self.display += 1
        self.next_id += 1
        nid = str(self.next_id)
        self.notes.append((nid, self.display, body))
        return nid, self.display

    def reset(self) -> None:
        self.notes = []
        self.display = 0

    def __bool__(self) -> bool:
        return bool(self.notes)


def _fn_marker(nid: str, num: int) -> str:
    """Clickable superscript reference in the body text."""
    return (f"\\reference[fnref:{nid}]{{}}"
            f"\\goto{{\\high{{({unify_digits(str(num))})}}}}[fn:{nid}]")


_FN_INLINE_RE = re.compile(
    r"[(（]\s*([0-9\u0660-\u0669\u06F0-\u06F9]{1,3})\s*[)）]")


def _same_ref(a: str, b: str) -> bool:
    try:
        return int(a) == int(b)
    except (TypeError, ValueError):
        return a == b


def render_paragraph(blk: dict, notes: "_NoteSink | None" = None) -> str:
    """Escape the body and attach its footnotes to the endnotes sink.

    The note bodies are printed once at the end of the major division (see
    build()): ConTeXt's own \\\\footnote fails on this corpus — the margin
    and construction handlers die with `Argument of ... has an extra }` on
    the 5000-character notes and, in the Arabic books, with
    `typo-lin.lmt '__index' chain too long`.

    An inline "(N)" that matches an attached note's ref becomes a clickable
    superscript marker carrying the note's sequential number in the section.
    A note with no inline marker is marked at the end of its paragraph, so
    every endnote links back to the passage it annotates.
    """
    text = blk.get("text", "")
    if not text.strip():
        return ""
    fns = blk.get("footnotes") or []
    if notes is None or not fns:
        return esc(text)

    placements: list[tuple[str, str]] = []
    for f in fns:
        body = esc(f.get("text", ""))
        if not body:
            continue
        nid, num = notes.add(body)
        placements.append((str(f.get("ref", "")).strip(),
                           _fn_marker(nid, num)))
    if not placements:
        return esc(text)

    used = [False] * len(placements)
    out: list[str] = []
    pos = 0
    for m in _FN_INLINE_RE.finditer(text):
        try:
            want = str(int(m.group(1)))
        except ValueError:
            continue
        k = next((i for i, (r, _mk) in enumerate(placements)
                  if not used[i] and _same_ref(r, want)), None)
        if k is None:
            continue
        used[k] = True
        out.append(esc(text[pos:m.start()]))
        out.append(placements[k][1])
        pos = m.end()
    out.append(esc(text[pos:]))
    for i, (_r, mk) in enumerate(placements):
        if not used[i]:
            out.append(" " + mk)
    return "".join(out)

def render_image(blk: dict, repo: Path) -> str:
    media = blk.get("media")
    if not media:
        alt = blk.get("alt") or ""
        return f"% image (no file): {alt}" if alt else ""
    src = repo / "content" / _IMG_LANG / media
    if not src.exists():
        return f"% missing image: {media}"
    # ConTeXt runs with cwd = <repo>/pdf, so a bare "media/x.png" resolves to
    # <repo>/pdf/media/x.png, which does not exist — the figure then comes out
    # as a grey box printed with the file's own metadata. Emit the path
    # relative to that cwd instead.
    rel = os.path.relpath(src, repo / "pdf").replace(os.sep, "/")
    return f"\\externalfigure[{esc(rel, digits=False)}][width=0.8\\textwidth]"


_IMG_LANG = "ar"   # set by build()


def _wrap(line: str, width: int) -> str:
    """Break a long source line at spaces; TeX sees the same tokens."""
    if len(line) <= width:
        return line
    out, cur, n = [], [], 0
    for word in line.split(" "):
        if cur and n + len(word) + 1 > width:
            out.append(" ".join(cur))
            cur, n = [word], len(word)
        else:
            cur.append(word)
            n += len(word) + (1 if len(cur) > 1 else 0)
    if cur:
        out.append(" ".join(cur))
    return "\n".join(out)


def _keep_page_markers(blocks: list) -> set:
    """Indices of print-page markers that have real content after them.

    The front matter of this corpus emits 30 consecutive markers with no
    text between them; printing each one would put 30 orphan lines at the
    top of the book. A marker is kept only when a paragraph, heading or
    figure follows it before the next marker.
    """
    keep: set = set()
    for i, b in enumerate(blocks):
        if b.get("type") != "page":
            continue
        for j in range(i + 1, len(blocks)):
            t = blocks[j].get("type")
            if t == "page":
                break
            if t == "hr":
                continue
            if str(blocks[j].get("text") or blocks[j].get("title") or "").strip() \
                    or t == "image":
                keep.add(i)
                break
    return keep


def render_block(blk: dict, repo: Path, notes: "_NoteSink | None" = None) -> str:
    t = blk.get("type")
    if t == "page":
        # Original print page number, kept so the PDF stays citable against
        # the source edition. It used to go in the margin with \inmargin, but
        # margin material makes ConTeXt realign every line through
        # typo-mar.lmt -> typo-lin.lmt 'calculatedelta', which dies with
        # `__index chain too long; possible loop` on the long books (verified:
        # khatimat-al-mustadrik fails with \inmargin and builds without it).
        #
        # Emitted as its own paragraph: a bare `{\tfx 50}` with no blank line
        # after it merges into the paragraph that follows, so the number was
        # typeset *inside* the sentence with justification stretching the
        # space around it. Brackets mark it as a reference, not as a word.
        # never printed on its own: the chapter loop glues it to whatever
        # content follows, so a marker cannot interrupt a sentence and a run
        # of textless markers cannot print 20 orphan lines.
        return ""
    if t == "h":
        txt = blk.get("text", "").strip()
        if not txt:
            return ""
        lvl = int(blk.get("level") or 4)
        cmd = "subsubject" if lvl <= 3 else "subsubsubject"
        return f"\\{cmd}{{{esc(txt)}}}"
    if t == "hr":
        return "\\blank[small]\n\\startalignment[center]\n\\dontleavehmode{٭}\n\\stopalignment\n\\blank[small]"
    if t == "image":
        return render_image(blk, repo)
    if t == "p":
        body = render_paragraph(blk, notes)
        if not body:
            return ""
        return "\n\n".join(split_long_paragraph(body)) + "\n\n"
    return ""


NOTES_LABEL = {"ar": "الحواشي", "fa": "حواشی", "ur": "حواشی",
               "en": "Notes", "fr": "Notes", "es": "Notas", "pt": "Notas",
               "ru": "Примечания", "zh": "注释", "hi": "टिप्पणियाँ",
               "ja": "注記", "id": "Catatan"}
TOC_LABEL = {"ar": "فهرس المحتويات", "fa": "فهرست مطالب",
             "ur": "فہرست مضامین", "en": "Contents",
             "fr": "Table des matières", "es": "Índice", "pt": "Sumário",
             "ru": "Содержание", "zh": "目录", "hi": "विषय-सूची",
             "ja": "目次", "id": "Daftar Isi"}


# ---------------------------------------------------------------- preamble

# ---------------------------------------------------------------------------
# SHAPING RULE (arabic-preset-v1) — do not restate the Arabic feature list.
#
# Arabic script MUST inherit ConTeXt's own [arabic] preset. A hand-written
# feature list looks equivalent and is not: it drops ccmp, analyze,
# autoscript and autolanguage, and without ccmp the glyphs are set apart
# instead of joined, so vocalised words read as "بِ نَا" and "ف‌ی".
#
# Measured against HarfBuzz at 11pt, width of the rendered word in pixels:
#
#               ours   [arabic]   HarfBuzz
#   بِنَا          66       30         31
#   فِی            64       44         45
#   تَسَنّمتُم     164      113        114
#   اهتَدَیتُم     159      121        122
#   ضلالتهم        158      124        125
#
# The preset lands within 1-3px of HarfBuzz on every word. The rule is
# stamped into the generated .ctx as `eshia-shaping-rule`, so
# tools/pdf_audit.py can tell a conforming build from a stale one without
# re-deriving any of this.
#
# Scope: NotoNaskhArabic (Arabic) is affected; Vazirmatn (Persian) was
# measured identical either way, because Persian carries no harakat and the
# failure only shows on vocalised text. Rebuilds are therefore needed for
# the Arabic books only.
# ---------------------------------------------------------------------------
SHAPING_RULE = "arabic-preset-v1"
SHAPING_MARKER = "\\definefontfeature[eshiaArab][arabic]"
SHAPING_STAMP = f"%% eshia-shaping-rule: {SHAPING_RULE}"


def verify_shaping_rule(tex: str) -> None:
    """Refuse to write a .ctx that would break Arabic letter joining."""
    if SHAPING_MARKER not in tex:
        raise SystemExit(
            "[pdf] SHAPING RULE VIOLATED (arabic-preset-v1):\n"
            "      the .ctx does not contain\n"
            f"        {SHAPING_MARKER}\n"
            "      Arabic must inherit ConTeXt's [arabic] preset — a\n"
            "      hand-written feature list drops ccmp and the letters\n"
            "      stop joining. See the comment above SHAPING_RULE.")
    if SHAPING_STAMP not in tex:
        raise SystemExit(
            "[pdf] SHAPING RULE VIOLATED (arabic-preset-v1): the stamp "
            f"{SHAPING_STAMP!r} is missing from the generated .ctx, so "
            "tools/pdf_audit.py would flag this build as stale.")


PREAMBLE = r"""%% Generated by Eshia tools/build_pdf.py — do not edit by hand.
%% Source text is passed through verbatim; only TeX metacharacters are escaped.
\setupdirections[bidi=global,method=unicode]
\setupalign[__ALIGN__]
\setuppapersize[__PAPER__]
\setupwhitespace[small]
\setuptolerance[tolerant,strict]
\setupinterlinespace[line=1.55em]
\setuplayout
  [backspace=18mm,cutspace=18mm,topspace=18mm,bottomspace=18mm,
   header=8mm,footer=10mm,width=middle]
\setuppagenumbering[state=start,location={command:\tfx}]
__PAGENUM__

%% ---- Script shaping ----
%% Arabic script inherits ConTeXt's [arabic] preset (required for connected
%% letterforms); Latin/Cyrillic uses node kerning+ligatures; Devanagari uses
%% the Indic two-stage preset; CJK gets its own line breaking below.
%% The Arabic preset is applied ONLY to Arabic-script languages (ar/fa/ur).
%% eshia-shaping-rule: arabic-preset-v1
\definefontfeature[eshiaArab][arabic]
\definefontfeature[eshiaLatin][mode=node,kern=yes,liga=yes]
\definefontfeature[eshiaDeva][devanagari-two]
\definefontfeature[eshiaCJK][mode=node]
__SCRIPT_SETUP__

%% Latin/Cyrillic fallback for ranges the primary face does not cover
\definefontfallback [eshiaFallback]
  [file:__FONT_LATIN__*eshiaLatin]
  [0x0000-0x024F,0x0370-0x052F,0x1E00-0x1EFF,0x2000-0x206F]
  [force=no,check=no,rscale=1]

\starttypescript [serif] [eshia]
  \definefontsynonym [SerifRegular] [file:__FONT_REG__]  [features=__FEATURE__]
  \definefontsynonym [SerifBold]    [file:__FONT_BOLD__] [features=__FEATURE__]
  \definebodyfont [default] [rm]
    [tf=SerifRegular sa 1, bf=SerifBold sa 1]
\stoptypescript
%% NOTE: fallbacks must be passed as the 6th argument of \definetypeface.
%% Using \setupfallbacks inside the typescript breaks \setupbodyfont.
\starttypescript [eshia]
  \definetypeface [eshia] [rm] [serif] [eshia] [default]
    [fallbacks=eshiaFallback]
\stoptypescript
\setupbodyfont[eshia,11pt]

%% ---- Structure ----
%% Chapter titles already carry their own numbering ("bab …"), so ConTeXt's
%% chapter numbering stays off.
%% Unnumbered heads: \chapter would print numbers and numbering=no is not
%% honoured by this engine, so the unnumbered \subject family is used.
%% Interactive PDF: clickable links, and unnumbered heads that still
%% register in ConTeXt's lists (needed for both \placelist and bookmarks).
\setupinteraction
  [state=start,color=darkblue,contrastcolor=darkblue,style=normal,
   focus=standard]
\setupinteractionscreen[option=bookmark]
\setuphead [subject]
  [style={\bf\tf}, align={__SUBJECT_ALIGN__}, incrementnumber=list,
   before={\page\blank[3*big]}, after={\blank[2*big]}]
\setuphead [subsubject]
  [style=\bf, align={__SUB_ALIGN__}, incrementnumber=list,
   before={\blank[big]}, after={\blank}, page=no]
\setuphead [subsubsubject]
  [style=\bf, align={__SUB_ALIGN__}, incrementnumber=list,
   before={\blank}, after={\blank}, page=no]

%% Full outline in the viewer sidebar; the printed front TOC is chosen in
%% build() from the number of sub-entries.
\placebookmarks[subject,subsubject][subject]

%% ---- Title page ----
\starttext
\blank[3*big]
\startalignment[center]
{\bfc __TITLE__}\par\blank
{\tf __AUTHOR__}\par\blank
{\tfx source id: __SRCID__  ·  __LANGNAME__}\par
\blank[2*big]
{\tf __NOTICE__}\par
\blank[2*big]
{\tfx __PUBLISHED__}
\stopalignment
\page

__TOC__

%% ---- Body ----
"""

EPILOGUE = r"""\stoptext
"""

LANG_NAMES = {
    "ar": "العربية", "fa": "فارسی", "en": "English", "fr": "Français",
    "es": "Español", "pt": "Português", "ru": "Русский",
    "zh": "中文", "hi": "हिन्दी", "ur": "اردو",
    "ja": "日本語", "id": "Bahasa Indonesia",
}


# ------------------------------------------------------------------ build

def build(repo: Path, lang: str, *, paper: str = "A4",
          sample: int | None = None, keep_tex: bool = True,
          book: dict | None = None) -> Path:
    """Build the print PDF. `book` overrides the loaded text — used to build
    one volume of a multi-volume work at a time (tools/build_volumes.py)."""
    global _IMG_LANG
    # AGENTS.md rule 13: a multi-volume book never gets a single-file PDF.
    # It is never published — rule 12 replaces it with a ZIP of per-volume
    # files — so typesetting it only burns hours on a file nobody downloads.
    # build_volumes passes book=<one volume>, so only a whole-book call is
    # refused here; the caller (publish_exports) already treats SystemExit
    # as "PDF skipped" and carries on with the EPUB.
    if book is None:
        shipped = sorted((repo / "release").glob("*-volumes.zip"))
        if shipped:
            raise SystemExit(
                f"{repo.name}: single-file PDF refused by AGENTS.md rule 13 "
                f"— this book ships as {shipped[0].name}; build the volumes "
                "with tools/build_volumes.py instead")
    if book is None:
        try:
            book = bookio.load_book(repo, lang)
        except bookio.BookError as exc:
            raise SystemExit(f"{exc} — run extract/translate first")
    _IMG_LANG = book.get("source_language") or "ar"

    global _NUM_LANG
    _NUM_LANG = lang if lang in NUMERALS else "en"

    rtl = book.get("direction") == "rtl" or lang in RTL_LANGS
    align = "r2l" if rtl else "l2r"
    # `align=center` / `align=right` silently reset a heading to LTR, and in
    # an r2l paragraph `flushright` actually pushes the line to the LEFT
    # margin, so RTL builds say r2l explicitly and use plain `right`.
    # (The braces around the value are already in the PREAMBLE: passing a
    # second pair produced align={{r2l,…}}, which ConTeXt read as a list of
    # two single-token alignments rather than one two-token value.)
    if rtl:
        subject_align = "r2l,middle"
        sub_align = "r2l,right,nothyphenated"
    else:
        # LTR: explicitly bind l2r; centre major subjects and flush-left
        # sub-subjects (without this they inherited RTL-tuned alignment).
        subject_align = "l2r,middle"
        sub_align = "l2r,flushleft,nothyphenated"
    # \setuppagenumbering's conversion= is ignored by ConTeXt LMTX (the footer
    # came out ASCII); the conversion has to be set on \setupuserpagenumber,
    # which also drives the page column of \placelist.  *decimals, not
    # *numerals — the latter turn into abjad letters.
    if rtl and lang == "ar":
        pagenum = "\\setupuserpagenumber[numberconversion=arabicdecimals]"
    elif rtl and lang in ("fa", "ur"):
        pagenum = "\\setupuserpagenumber[numberconversion=persiandecimals]"
    else:
        pagenum = ""

    primary, fallback = FONT_BY_LANG.get(lang, FONT_BY_LANG["en"])
    # Script-specific ConTeXt feature binding (never apply eshiaArab to
    # non-Arabic languages). CJK gets hanzi line-breaking; Devanagari uses
    # the Indic two-stage preset; Latin/Cyrillic uses eshiaLatin.
    if lang in RTL_LANGS:
        feature = "eshiaArab"
        script_setup = ""
    elif lang == "hi":
        feature = "eshiaDeva"
        script_setup = ""
    elif lang == "zh":
        feature = "eshiaCJK"
        script_setup = "\\setscript[hanzi]"
    elif lang == "ja":
        feature = "eshiaCJK"
        script_setup = "\\setscript[nihongo]"
    else:
        feature = "eshiaLatin"
        script_setup = ""
    # provision() first: it generates/copies the static Bold faces, and the
    # check below must see them in the repo before deciding they are absent.
    provision(repo)

    # Noto Naskh Arabic and Vazirmatn ship only as variable fonts: pointing
    # SerifBold at the same file made every heading render Regular (pdffonts
    # showed one face). fonts.py instantiates a static 700 for both.
    from fonts import FONT_BY_REG
    bold = FONT_BY_REG.get(primary, primary)
    if not (repo / "pdf" / "fonts" / bold).exists():
        bold = primary

    slug = book.get("slug") or repo.name
    title = _book_title(book)
    author = _book_author(book, repo)
    notice = NOTICE.get(lang, NOTICE["en"])

    # body
    parts: list[str] = []
    chapters = book["chapters"]
    if sample is not None:
        chapters = [c for c in chapters if c["blocks"]][:sample]

    notes_sink = _NoteSink()

    def flush_notes() -> None:
        """Close the endnotes of the division that just ended.

        Called only at a major-division boundary or at the end of the book.
        A notes section that starts in the middle of a discussion is what
        made the endnotes read as stray paragraphs between two lines of
        prose; a depth-2 sub-topic or a short depth-1 item never gets one.
        Each section restarts its display numbering at 1.
        """
        if not notes_sink.notes:
            return
        parts.append("\\page")
        parts.append(f"\\subsubject{{{NOTES_LABEL.get(lang, 'Notes')}}}")
        for nid, num, body in notes_sink.notes:
            num_s = unify_digits(str(num))
            parts.append(
                f"\\reference[fn:{nid}]{{}}"
                f"{{\\tfx \\goto{{{num_s}.}}[fnref:{nid}] {body}}}\\par")
        notes_sink.reset()

    for ci, ch in enumerate(chapters, 1):
        ch_title = (ch.get("title") or "").strip()
        # Three tiers, from the HTML heading level the flat NCX could not
        # supply: depth 0 = a major division (new page, centred \subject),
        # depth 1 = an item inside it (sermon/letter/hikma, flows on),
        # depth 2 = a sub-topic of an item (flows on). Breaking the page for
        # every one of the 1,058 chapters is what scattered the sermons
        # across pages and cut continuous sections in half.
        depth = int(ch.get("depth") or 0)
        head = ("subject" if depth <= 0 else
                "subsubject" if depth == 1 else "subsubsubject")
        if depth <= 0 and ci > 1:
            flush_notes()
        if ch_title:
            if depth <= 0 and ci > 1:
                parts.append("\\page")   # only major divisions break the page
            markers = ""
            # Notes that belong to the heading itself (verse references):
            # folded into the same endnote collector, marked on the heading,
            # never printed bare under the title.
            for fn in ch.get("footnotes") or []:
                body = esc(fn.get("text", ""))
                if not body:
                    continue
                nid, num = notes_sink.add(body)
                markers += _fn_marker(nid, num)
            title_tex = esc(ch_title) + ((" " + markers) if markers else "")
            parts.append(f"\\{head}{{{title_tex}}}")
        keep_marks = _keep_page_markers(ch["blocks"])
        pending_page = None
        first_h = True
        for bi, blk in enumerate(ch["blocks"]):
            if blk.get("type") == "page":
                # held back: printed only where real content follows it, and
                # then glued to that content instead of standing alone
                if bi in keep_marks:
                    pending_page = blk.get("n")
                continue
            if blk.get("type") == "h":
                # only the FIRST heading may duplicate the chapter's own
                # rendered heading; later ones are real sub-headings
                if first_h and ch_title \
                        and (blk.get("text") or "").strip() == ch_title:
                    first_h = False
                    continue
                first_h = False
            out = render_block(blk, repo, notes_sink)
            if not out:
                continue
            # Glue the print-page number to the next paragraph or heading,
            # never onto an `hr` (that left [٣٠١] stranded on its own line
            # above the ٭ divider) nor an image: hold it until p/h.
            if pending_page is not None and blk.get("type") in ("p", "h"):
                out = "{\\tfx [" + unify_digits(str(pending_page)) + "]} " + out
                pending_page = None
            parts.append(out)
        if pending_page is not None:
            parts.append("{\\tfx [" + unify_digits(str(pending_page)) + "]}")

    flush_notes()

    body = "\n".join(parts)

    # Clickable front-of-book contents.  The sidebar outline always carries
    # the full tree; the printed TOC is trimmed to the major divisions when
    # a book has hundreds of sub-entries (nahj-al-balagha has 1,608) — a
    # full list would put dozens of pages of dot leaders in front of the
    # text.  alternative=b (not c): c's dot leaders overflow in RTL.
    n_sub = sum(1 for c in chapters if int(c.get("depth") or 0) == 1)
    n_sub += sum(1 for c in chapters for blk in (c.get("blocks") or [])
                 if blk.get("type") == "h" and int(blk.get("level") or 4) <= 3)
    toc_levels = "subject,subsubject" if n_sub <= 250 else "subject"
    toc_tex = (
        "\\startalignment[middle]\n"
        "{\\bf\\tf " + esc(TOC_LABEL.get(lang, "Contents")) + "}\n"
        "\\stopalignment\n"
        "\\blank[big]\n"
        "\\placelist[" + toc_levels + "][alternative=b, interaction=all]\n"
        "\\page\n")

    # TeX reads a source line into a fixed-size buffer; a line longer than
    # that buffer is silently truncated, which cuts off the closing brace of
    # whatever group was open — and surfaces much later as
    # `Argument of ... has an extra }` or `file ended when scanning an
    # argument`. Long note bodies are single lines, so wrap them. Breaking at
    # a space is harmless: in TeX a source line break is just a space.
    body = "\n".join(_wrap(line, 1200) for line in body.split("\n"))

    tex = (PREAMBLE
           .replace("__ALIGN__", align)
           .replace("__PAPER__", paper)
           .replace("__FONT_REG__", primary)
           .replace("__FONT_BOLD__", bold)
           .replace("__FONT_LATIN__", fallback)
           .replace("__FEATURE__", feature)
           .replace("__SCRIPT_SETUP__", script_setup)
           .replace("__TITLE__", esc(title))
           .replace("__AUTHOR__", esc(author))
           .replace("__SRCID__", esc(str(_source_id(book))))
           .replace("__LANGNAME__", esc(LANG_NAMES.get(lang, lang)))
           .replace("__NOTICE__", esc(notice))
           .replace("__PAGENUM__", pagenum)
           .replace("__TOC__", toc_tex)
           .replace("__SUBJECT_ALIGN__", subject_align)
           .replace("__SUB_ALIGN__", sub_align)
           .replace("__PUBLISHED__",
                    esc("Eshia reference archive · publication is not endorsement"))
           ) + body + "\n" + EPILOGUE

    out_dir = repo / "pdf"
    out_dir.mkdir(parents=True, exist_ok=True)
    verify_shaping_rule(tex)
    tex_path = out_dir / f"{slug}-{lang}.ctx"
    tex_path.write_text(tex, encoding="utf-8")

    print(f"[pdf] compiling {tex_path.name} "
          f"({len(chapters)} chapters, {len(body):,} chars) ...")
    env = dict(os.environ)
    env["PATH"] = env.get("PATH", "") + os.pathsep + CONTEXT_BIN
    env["OSFONTDIR"] = str((repo / "pdf" / "fonts").resolve())
    # Scale the compile budget with the size of the book. A flat hour was
    # enough for anything up to ~60 MB of content and killed the giants:
    # bahar-al-anvar (86M characters, a 179 MB .ctx) ran for 3600s and left
    # a truncated PDF behind. 60s per MB, floored at the old hour and capped
    # at three, so a runaway still ends.
    content_mb = sum(f.stat().st_size for f in
                     (repo / "content").rglob("*") if f.is_file()) / 1048576
    budget = max(3600, min(10800, int(content_mb * 60)))
    res = subprocess.run(
        ["context", "--nonstop", tex_path.name],
        cwd=out_dir, env=env, capture_output=True, text=True, timeout=budget)
    log = (res.stdout or "") + (res.stderr or "")
    pdf_path = out_dir / f"{slug}-{lang}.pdf"

    failed = (bool(re.search(r"tex error\s*>", log))
              or not pdf_path.exists()
              or not _pdf_is_complete(pdf_path))
    if failed:
        # surface the actual TeX error
        errs = [ln for ln in log.splitlines()
                if re.search(r"tex error|error on line|undefined", ln, re.I)]
        print("[pdf] FAILED")
        for e in errs[:12]:
            print("   ", e)
        (out_dir / f"{slug}-{lang}.log").write_text(log, encoding="utf-8")
        raise SystemExit(1)

    size = pdf_path.stat().st_size
    pages = _page_count(pdf_path)
    print(f"[pdf] OK -> {pdf_path}  ({pages} pages, {size//1024} KB)")
    if not keep_tex:
        tex_path.unlink(missing_ok=True)
    return pdf_path


def _pdf_is_complete(path: Path) -> bool:
    """A killed ConTeXt leaves a large file with no xref — never publish it."""
    try:
        if path.stat().st_size < 1024:
            return False
        with path.open("rb") as fh:
            fh.seek(max(0, path.stat().st_size - 2048))
            tail = fh.read()
        return b"%%EOF" in tail
    except OSError:
        return False


def _page_count(pdf: Path) -> int | None:
    try:
        out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True,
                             text=True, timeout=60).stdout
        m = re.search(r"^Pages:\s+(\d+)", out, re.M)
        return int(m.group(1)) if m else None
    except Exception:  # noqa: BLE001
        return None


# The converter's lead-in placeholder — never a book title.
_DUMMY_TITLES = {"اشاره", "اشارة"}


def _book_title(book: dict) -> str:
    # Prefer explicit book-level title when present (e.g. Tarid ConTeXt books),
    # otherwise fall back to the first real chapter heading (skipping dummy
    # `اشاره` / `اشارة` placeholders).
    if (book.get("title") or "").strip():
        return str(book["title"]).strip()
    for ch in book["chapters"]:
        t = (ch.get("title") or "").strip()
        if t and t not in _DUMMY_TITLES:
            return t
    return book.get("slug", "Untitled")


def _book_author(book: dict, repo: Path) -> str:
    """Author lives under the `author:` key of book.yml (the first
    `original:` in the file belongs to `title:`)."""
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


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--lang", default=None)
    ap.add_argument("--paper", default="A4", choices=["A4", "A5", "B5"])
    ap.add_argument("--sample", type=int, default=None,
                    help="build only the first N chapters (fast test)")
    ap.add_argument("--no-keep-tex", action="store_true")
    a = ap.parse_args()
    repo = Path(a.repo)

    lang = a.lang
    if not lang:
        bookyml = (repo / "book.yml").read_text(encoding="utf-8")
        m = re.search(r'^language:\s*"?([a-zA-Z-]+)"?\s*$', bookyml, re.M)
        lang = (m.group(1) if m else "ar").lower()

    build(repo, lang, paper=a.paper, sample=a.sample,
          keep_tex=not a.no_keep_tex)


if __name__ == "__main__":
    main()
