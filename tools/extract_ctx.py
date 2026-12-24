#!/usr/bin/env python3
"""Extract structured Eshia content/fa/book.json from Tarid ConTeXt (.ctx) books.

Supports the two Tarid ConTeXt book layouts:
  1. ghesseshab.ctx   — \\startsection[title=...] \\input{secN.ctx} \\stopsection
  2. SharhZiyarat.ctx — \\startfaraz[title=...] \\input{secN.ctx} ... \\stopfaraz
                        with Persian macros from ToFarsi.ctx (\\زیارت, \\منبع,
                        \\شروع‌نقل, \\شروع‌رقم‌عمودی/افقی, \\شروع‌شعر, honorifics).

Output conforms strictly to SCHEMA.md (eshia.content/v1): pure UTF-8 text blocks
(p, h) and structured footnotes — zero TeX commands, zero external links.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402


# Letters only (NOT Arabic punctuation ، ؛ ؟) for negative lookahead after Persian macros
_FA_LETTER = r"[\u0621-\u064A\u067E\u0686\u0698\u06A9\u06AF\u06CC\u200c]"

# Honorific macros -> standard parenthesised Persian forms
HONORIFICS: list[tuple[str, str]] = [
    # ghesseshab typo first: \sal\s -> (صلی الله علیه و آله)
    (r"\\sal\\s(?![A-Za-z])", " (صلی الله علیه و آله) "),
    (r"\\sal\\?", " (صلی الله علیه و آله) "),
    (r"\\aly\\?", " (علیه السلام) "),
    (r"\\ala\\?", " (علیها السلام) "),
    (r"\\lan\\?", " (لعنة الله علیه) "),
    (r"\\lah\\?", " (لعنة الله علیها) "),
    # Source keyboard typos: \\ع (typo for \لع on بني امیه) and \u (English key for ع on امام حسین\u)
    (rf"\\\\ع(?!{_FA_LETTER})\\?", " (لعنة الله علیهم) "),
    (r"\\u(?![A-Za-z])", " (علیه السلام) "),
    # SharhZiyarat Persian macros (longest first so \لعهم beats \لع, \س‌هم beats \س)
    (rf"\\س\u200cهم(?!{_FA_LETTER})\\?", " (علیهم السلام) "),
    (rf"\\لعهم(?!{_FA_LETTER})\\?", " (لعنة الله علیهم) "),
    (rf"\\لعها(?!{_FA_LETTER})\\?", " (لعنة الله علیها) "),
    (rf"\\لع(?!{_FA_LETTER})\\?", " (لعنة الله علیه) "),
    (rf"\\ره(?!{_FA_LETTER})\\?", " (رحمة الله علیه) "),
    (rf"\\ص(?!{_FA_LETTER})\\?", " (صلی الله علیه و آله) "),
    (rf"\\ع(?!{_FA_LETTER})\\?", " (علیه السلام) "),
    (rf"\\س(?!{_FA_LETTER})\\?", " (علیها السلام) "),
]

# Inline wrapper macros whose braced argument is unwrapped to plain text
INLINE_UNWRAP = [
    "برجسته",
    "متن\u200cعربی",
    "توجه",
    "تعجب",
    "هشتگ",
    "نقل\u200cعربی",
    "نقل\u200cفارسی",
    "راوی\u200cنقل",
]

# Stray color emojis that have no glyphs in print fonts
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF]+")


def strip_comments(tex: str) -> str:
    """Remove TeX comments (% to EOL) while keeping escaped \\%."""
    out = []
    for line in tex.splitlines():
        m = re.search(r"(?<!\\)%", line)
        out.append(line[:m.start()] if m else line)
    return "\n".join(out)


def read_braced(s: str, pos: int) -> tuple[str, int]:
    """Read a balanced {...} group starting at pos (skipping leading spaces)."""
    n = len(s)
    while pos < n and s[pos] in " \t\n\r":
        pos += 1
    if pos >= n or s[pos] != "{":
        return "", pos
    depth = 0
    start = pos + 1
    i = pos
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n and s[i + 1] in "{}":
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return s[start:i], i + 1
        i += 1
    return s[start:], n


def clean_inline(text: str, footnotes: list[dict] | None = None) -> str:
    """Convert inline ConTeXt macros inside a paragraph to clean plain UTF-8."""
    s = text

    # Remove layout-only directives
    s = re.sub(r"\\hfill\b", "   —   ", s)
    s = re.sub(r"\\(?:blank|page|par|externalfigure)\b(?:\[[^\]]*\])*", " ", s)
    s = re.sub(r"\\(?:definecolor|setupinteraction|setuplist|definelist|"
               r"definecombinedlist|setupcombinedlist|setuphead|placecombinedlist|"
               r"placeFehrest|starttitle|stoptitle|lefttoright)\b(?:\[[^\]]*\])*",
               " ", s)

    # Expand honorific macros
    for pat, rep in HONORIFICS:
        s = re.sub(pat, rep, s)

    # Extract \منبع{...} footnotes (balanced braces)
    if footnotes is not None:
        while True:
            idx = s.find("\\منبع")
            if idx == -1:
                break
            body, end = read_braced(s, idx + len("\\منبع"))
            clean_body = clean_inline(body, footnotes=None).strip()
            if clean_body:
                ref = len(footnotes) + 1
                footnotes.append({"ref": ref, "text": clean_body})
                s = s[:idx] + f" ({ref}) " + s[end:]
            else:
                s = s[:idx] + " " + s[end:]

    # Unwrap inline text macros (\برجسته{...}, \متن‌عربی{...}, \توجه{...}, ...)
    # Also unwrap rare source typos where the leading `\` was omitted (e.g. `راوی‌نقل{...}`, `برجسته{...}`).
    changed = True
    while changed:
        changed = False
        for macro in INLINE_UNWRAP:
            for prefix in ("\\", ""):
                token = prefix + macro
                idx = s.find(token)
                while idx != -1:
                    after = idx + len(token)
                    # For bare macro without `\`, require immediate `{` so normal words aren't touched
                    if prefix == "" and (after >= len(s) or s[after] != "{"):
                        idx = s.find(token, after)
                        continue
                    if after < len(s) and (s[after].isalpha() or s[after] == "\u200c"):
                        idx = s.find(token, after)
                        continue
                    body, end = read_braced(s, after)
                    s = s[:idx] + body + s[end:]
                    changed = True
                    break
                if changed:
                    break

    # Remove emojis & replace checkmarks
    s = EMOJI_RE.sub("", s)
    s = s.replace("✔", "•")

    # Unescape TeX specials and drop stray unmatched TeX tokens (`\`, trailing `}`)
    s = s.replace("\\%", "%").replace("\\&", "&").replace("\\#", "#")
    s = s.replace("\\{", "(").replace("\\}", ")")
    s = s.replace("~", " ")
    s = re.sub(r"\\(?![A-Za-z\u0600-\u06FF])", "", s)
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"^\s*:\s*$", "", s, flags=re.M)

    # Normalise spaces & punctuation spacing
    s = s.replace("\r", "").replace("\u00a0", " ")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r" +([،؛؟!.:»)])", r"\1", s)
    s = re.sub(r"([«(]) +", r"\1", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def parse_section_tex(raw_tex: str) -> list[dict]:
    """Parse one .ctx section file into SCHEMA.md blocks (h, p with footnotes)."""
    tex = strip_comments(raw_tex)

    # Strip old SharhZiyarat/ghesseshab TOC boilerplate inside preface.ctx
    toc_cut = re.search(r"\\definelist\[section\]|\\definecolor\[TOCcolor\]", tex)
    if toc_cut:
        tex = tex[:toc_cut.start()]
    # Strip external figures and purely decorative long kashida rule lines
    tex = re.sub(r"\\externalfigure\[[^\]]*\](?:\[[^\]]*\])*", "", tex)
    tex = re.sub(r"^\s*ـ{5,}\s*$", "", tex, flags=re.M)

    blocks: list[dict] = []

    def emit_para(raw_para: str):
        fns: list[dict] = []
        txt = clean_inline(raw_para, footnotes=fns)
        if not txt or re.fullmatch(r"[\s\-–—_.*•ـ]+", txt):
            return
        blk: dict = {"type": "p", "text": txt}
        if fns:
            blk["footnotes"] = fns
        blocks.append(blk)

    def emit_plain_chunk(chunk: str):
        # Split on blank lines into paragraphs
        for para in re.split(r"\n\s*\n+", chunk):
            p = para.strip()
            if not p:
                continue
            # Check if the paragraph starts with \زیارت{...}
            while "\\زیارت" in p:
                idx = p.find("\\زیارت")
                before = p[:idx].strip()
                if before:
                    emit_para(before)
                zbody, end = read_braced(p, idx + len("\\زیارت"))
                ztxt = clean_inline(zbody)
                if ztxt:
                    blocks.append({"type": "h", "level": 3, "text": ztxt})
                p = p[end:].strip()
            if p:
                emit_para(p)

    # Walk structured environments sequentially
    env_pat = re.compile(
        r"\\شروع\u200cنقل(.*?)\\پایان\u200cنقل"
        r"|\\شروع\u200cرقم\u200c(?:عمودی|افقی)(.*?)\\پایان\u200cرقم\u200c(?:عمودی|افقی)"
        r"|\\شروع\u200cشعر(.*?)\\پایان\u200cشعر"
        r"|\\شروع\u200cخط(.*?)\\پایان\u200cخط",
        re.S,
    )

    pos = 0
    for m in env_pat.finditer(tex):
        if m.start() > pos:
            emit_plain_chunk(tex[pos:m.start()])
        pos = m.end()

        if m.group(1) is not None:
            # Quote block: \راوی‌نقل{...} \نقل‌عربی{...} \نقل‌فارسی{...}
            inner = m.group(1)
            qpos = 0
            quote_re = re.compile(r"\\(راوی\u200cنقل|نقل\u200cعربی|نقل\u200cفارسی)")
            while qpos < len(inner):
                qm = quote_re.search(inner, qpos)
                if not qm:
                    tail = inner[qpos:].strip()
                    if tail:
                        emit_plain_chunk(tail)
                    break
                lead = inner[qpos:qm.start()].strip()
                if lead:
                    emit_plain_chunk(lead)
                body, qend = read_braced(inner, qm.end())
                emit_para(body)
                qpos = qend

        elif m.group(2) is not None:
            # Itemised list: \رقم ...
            inner = m.group(2)
            items = re.split(r"\\رقم\b", inner)
            for idx, it in enumerate(items):
                it = it.strip()
                if not it:
                    continue
                if idx == 0:
                    emit_para(it)
                else:
                    fns: list[dict] = []
                    txt = clean_inline(it, footnotes=fns)
                    if txt:
                        blk: dict = {"type": "p", "text": f"• {txt}"}
                        if fns:
                            blk["footnotes"] = fns
                        blocks.append(blk)

        elif m.group(3) is not None:
            # Poetry block: pairs of \مصراع{...}
            inner = m.group(3)
            hemistichs: list[str] = []
            ppos = 0
            while True:
                pi = inner.find("\\مصراع", ppos)
                if pi == -1:
                    break
                body, pend = read_braced(inner, pi + len("\\مصراع"))
                ct = clean_inline(body)
                if ct:
                    hemistichs.append(ct)
                ppos = pend
            for j in range(0, len(hemistichs), 2):
                if j + 1 < len(hemistichs):
                    emit_para(f"{hemistichs[j]}   —   {hemistichs[j+1]}")
                else:
                    emit_para(hemistichs[j])

        elif m.group(4) is not None:
            # Line-by-line block: keep non-empty lines as separate clean lines/paragraphs
            inner = m.group(4)
            for ln in inner.splitlines():
                ln = ln.strip()
                if ln:
                    emit_plain_chunk(ln)

    if pos < len(tex):
        emit_plain_chunk(tex[pos:])

    return blocks


def extract_ghesse_shab(src_dir: Path, slug: str) -> dict:
    master = strip_comments((src_dir / "ghesseshab.ctx").read_text(encoding="utf-8"))
    sec_dir = src_dir / "Sections"
    chapters: list[dict] = []
    seq = 0

    for m in re.finditer(
        r"\\startsection\[title=([^\]]+)\]\s*\\input\{([^}]+)\}\s*\\stopsection",
        master,
    ):
        title = m.group(1).strip()
        if title == "سخن أخر":
            title = "سخن آخر"
        fname = m.group(2).strip()
        fpath = sec_dir / fname
        if not fpath.exists():
            continue
        blocks = parse_section_tex(fpath.read_text(encoding="utf-8"))
        if not blocks:
            continue
        seq += 1
        # Number story chapters clearly except final closing note
        if fname != "colofon.ctx":
            display_title = f"{seq}- {title}"
            depth = 1
        else:
            display_title = title
            depth = 0
        chapters.append({
            "id": f"ch-{seq:03d}",
            "title": display_title,
            "depth": depth,
            "volume": 1,
            "source_ref": fname,
            "blocks": blocks,
        })

    return _assemble_book(slug, "قصهٔ شب: ماجرای غصب ولایت در سقیفه", ["ghesseshab.ctx"], chapters)


def extract_sharh_ziyarat(src_dir: Path, slug: str) -> dict:
    master = strip_comments((src_dir / "SharhZiyarat.ctx").read_text(encoding="utf-8"))
    sec_dir = src_dir / "Sections"
    chapters: list[dict] = []
    seq = 0

    # 1. Preface
    preface = sec_dir / "preface.ctx"
    if preface.exists():
        p_blocks = parse_section_tex(preface.read_text(encoding="utf-8"))
        if p_blocks:
            seq += 1
            chapters.append({
                "id": f"ch-{seq:03d}",
                "title": "مقدمه",
                "depth": 0,
                "volume": 1,
                "source_ref": "preface.ctx",
                "blocks": p_blocks,
            })

    # 2. Each \startfaraz[title=...] ... until next \startfaraz or \input{colofon.ctx} or \stoptext
    # (Handles the missing \stopfaraz on فراز دوازدهم cleanly.)
    faraz_starts = list(re.finditer(r"\\startfaraz\[title=([^\]]+)\]", master))
    colofon_m = re.search(r"\\input\{colofon\.ctx\}", master)
    end_limit = colofon_m.start() if colofon_m else len(master)

    for idx, fm in enumerate(faraz_starts):
        title = fm.group(1).strip()
        chunk_start = fm.end()
        chunk_end = faraz_starts[idx + 1].start() if idx + 1 < len(faraz_starts) else end_limit
        chunk = master[chunk_start:chunk_end]
        inputs = re.findall(r"\\input\{([^}]+)\}", chunk)
        blocks: list[dict] = []
        for fname in inputs:
            fpath = sec_dir / fname.strip()
            if fpath.exists():
                blocks.extend(parse_section_tex(fpath.read_text(encoding="utf-8")))
        if not blocks:
            continue
        seq += 1
        chapters.append({
            "id": f"ch-{seq:03d}",
            "title": title,
            "depth": 1,
            "volume": 1,
            "source_ref": ",".join(inputs),
            "blocks": blocks,
        })

    # 3. Colophon
    colofon = sec_dir / "colofon.ctx"
    if colofon.exists():
        c_blocks = parse_section_tex(colofon.read_text(encoding="utf-8"))
        if c_blocks:
            seq += 1
            chapters.append({
                "id": f"ch-{seq:03d}",
                "title": "سخن پایانی",
                "depth": 0,
                "volume": 1,
                "source_ref": "colofon.ctx",
                "blocks": c_blocks,
            })

    return _assemble_book(slug, "شرح و بررسی زیارت عاشورا", ["SharhZiyarat.ctx"], chapters)


def _assemble_book(slug: str, title: str, source_files: list[str], chapters: list[dict]) -> dict:
    total_blocks = sum(len(c["blocks"]) for c in chapters)
    total_fns = sum(len(b.get("footnotes") or []) for c in chapters for b in c["blocks"])
    return {
        "schema": "eshia.content/v1",
        "slug": slug,
        "title": title,
        "language": "fa",
        "direction": "rtl",
        "source_language": "fa",
        "source_files": source_files,
        "stats": {
            "files": len(chapters),
            "blocks": total_blocks,
            "pages": 0,
            "footnotes": total_fns,
            "images": 0,
            "unresolved_anchors": 0,
            "volumes": 1,
            "volumes_skipped_corrupt": 0,
        },
        "chapters": chapters,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", required=True, help="Tarid ConTeXt source directory")
    ap.add_argument("--repo", required=True, help="Target Eshia book repo directory")
    ap.add_argument("--kind", required=True, choices=["ghesse-shab", "sharh-ziyarat"])
    a = ap.parse_args()

    src = Path(a.src)
    repo = Path(a.repo)
    slug = repo.name

    book = (extract_ghesse_shab(src, slug)
            if a.kind == "ghesse-shab"
            else extract_sharh_ziyarat(src, slug))

    # Sanity audit: ensure zero stray TeX commands survived
    stray = []
    for ch in book["chapters"]:
        for bi, b in enumerate(ch["blocks"]):
            t = b.get("text") or ""
            if "\\" in t or "{" in t or "}" in t:
                stray.append((ch["id"], bi, t[:90]))
            for fn in b.get("footnotes") or []:
                ft = fn.get("text") or ""
                if "\\" in ft or "{" in ft or "}" in ft:
                    stray.append((ch["id"], bi, "FN:" + ft[:90]))
    if stray:
        print(f"[extract_ctx] WARNING: {len(stray)} stray TeX char(s):")
        for s in stray[:10]:
            print("  ", s)

    bookio.save_book(repo, "fa", book)
    st = book["stats"]
    print(f"[extract_ctx] {slug} (fa): {len(book['chapters'])} chapters, "
          f"{st['blocks']} blocks, {st['footnotes']} footnotes, stray_tex={len(stray)}")


if __name__ == "__main__":
    main()
