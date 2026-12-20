#!/usr/bin/env python3
"""Build the static website for a book repository (Astro).

  python3 tools/build_site.py --repo <book-repo> [--serve]

What it does
------------
1. copies tools/site_template/  ->  <repo>/site/
2. copies every content/<lang>/book.json -> <repo>/site/src/data/
3. copies bundled OFL fonts      -> <repo>/site/public/fonts/
4. copies extracted media        -> <repo>/site/public/media/
5. npm install && npm run build  -> <repo>/site/dist/

`dist/` is a plain static directory. It carries the GitHub Pages base path (`/<repo>/`), so serve it with `--serve` (Astro preview, which knows the base) or mount it under that prefix — opening dist/ at the domain root would 404 every asset.
The site ships the required "publication is not endorsement" notice on every
page (see PURPOSE.md).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402
from fonts import GOOGLE_FONTS, ensure_canonical  # noqa: E402

ORG = Path("/home/seyal/Eshia")
TEMPLATES = {
    # custom theme: reads src/data/*.json copied at build time
    "custom": ORG / "tools" / "site_template",
    # Starlight: reads content/<lang>/book.json directly via
    # scripts/generate-docs.mjs (run automatically by `prebuild`)
    "starlight": ORG / "tools" / "site_template_starlight",
}
DEFAULT_ENGINE = "custom"
SKIP = {"node_modules", "dist", ".astro", ".git"}

LANG_LABELS = {
    "ar": "العربية", "fa": "فارسی", "en": "English", "fr": "Français",
    "es": "Español", "pt": "Português", "ru": "Русский", "zh": "中文",
    "hi": "हिन्दी", "ur": "اردو", "ja": "日本語", "id": "Bahasa Indonesia",
}

# Reader-facing labels for all 10 languages. The Starlight template carries
# the same strings in generate-docs.mjs; these constants are the tool-side
# source used by build_site metadata and tests.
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
    "zh": "本文仅作为研究参考资料发布，不对其内容作任何评判。发布并不表示认可、推荐或邀请信仰或行动。",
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


def sync_template(dest: Path, template: Path) -> None:
    """Copy the template, never deleting user data that isn't ours."""
    if dest.exists():
        # refresh our own files, keep node_modules/dist for speed
        for src in template.rglob("*"):
            if any(part in SKIP for part in src.relative_to(template).parts):
                continue
            rel = src.relative_to(template)
            target = dest / rel
            if src.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, target)
    else:
        shutil.copytree(
            template, dest,
            ignore=shutil.ignore_patterns(*SKIP),
        )


def available_langs(repo: Path) -> list[str]:
    c = repo / "content"
    if not c.is_dir():
        return []
    return bookio.available_langs(repo)


def inject(repo: Path, site: Path, langs: list[str]) -> dict:
    data = site / "src" / "data"
    data.mkdir(parents=True, exist_ok=True)

    # remove stale language files
    for old in data.glob("*.json"):
        if old.stem not in langs:
            old.unlink()

    chapters = {}
    for lang in langs:
        # the site data file is always the merged single-file shape,
        # whatever shape the repository keeps on disk
        book = bookio.load_book(repo, lang)
        (data / f"{lang}.json").write_text(
            json.dumps(book, ensure_ascii=False), encoding="utf-8")
        chapters[lang] = len(book.get("chapters", []))

        # media referenced by this language's content
        media_src = repo / "content" / lang / "media"
        if media_src.is_dir():
            media_dst = site / "public" / "media"
            media_dst.mkdir(parents=True, exist_ok=True)
            for f in media_src.iterdir():
                shutil.copy2(f, media_dst / f.name)

    # fonts
    ensure_canonical()
    fdir = site / "public" / "fonts"
    fdir.mkdir(parents=True, exist_ok=True)
    for local in GOOGLE_FONTS:
        src = ORG / "pdf" / "fonts" / local
        if src.exists():
            shutil.copy2(src, fdir / local)

    # stamp the site so it is identifiable
    (site / "src" / "data" / "_meta.json").write_text(
        json.dumps({
            "slug": repo.name,
            "languages": langs,
            "labels": {l: LANG_LABELS.get(l, l) for l in langs},
            "chapters": chapters,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return chapters




def write_root_index(site: Path, langs: list[str]) -> Path:
    """Create site/public/index.html -> the source language's home page."""
    import json as _json
    default = "ar"
    title = "Eshia"
    try:
        m = _json.loads((site / "src/data/_meta.json").read_text("utf-8"))
        default = m.get("source_language") or default
        title = m.get("title") or title
    except Exception:                                  # noqa: BLE001
        pass
    if default not in langs:
        default = langs[0] if langs else "ar"
    pub = site / "public"
    pub.mkdir(parents=True, exist_ok=True)
    (pub / "index.html").write_text(
        f"""<!doctype html>
<html lang="{default}" dir="{'rtl' if default in ('ar', 'fa', 'ur') else 'ltr'}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<link rel="canonical" href="./{default}/">
<meta http-equiv="refresh" content="0; url=./{default}/">
<meta name="description" content="Free-licence reference edition. Publication is not endorsement.">
</head>
<body>
<p><a href="./{default}/">{title}</a></p>
</body>
</html>
""", encoding="utf-8")
    return pub / "index.html"



def write_fonts(site: Path, meta: dict, langs: list[str] | None = None) -> Path:
    """Copy the bundled OFL fonts and emit base-aware @font-face rules.

    Heavy CJK/Devanagari webfonts (13–25 MB each) are copied only when the
    repository actually carries that language, so untranslated repos stay lean
    while multi-script sites ship every required face.
    """
    from fonts import GOOGLE_FONTS, ensure_canonical
    ensure_canonical()
    src_dir = ORG / "pdf" / "fonts"
    dst_dir = site / "public" / "fonts"
    dst_dir.mkdir(parents=True, exist_ok=True)

    active = set(langs or meta.get("languages") or [])
    optional_by_lang = {
        "NotoSerifSC.ttf": "zh",
        "NotoSerifJP.ttf": "ja",
        "NotoSerifDevanagari.ttf": "hi",
    }
    copied: set[str] = set()
    for name in GOOGLE_FONTS:
        req = optional_by_lang.get(name)
        if req and req not in active:
            continue
        src = src_dir / name
        if src.exists():
            shutil.copy2(src, dst_dir / name)
            copied.add(name)

    base = "/" + str(meta.get("slug") or "").strip("/") + "/"
    faces = ["/* Generated by build_site.py — the base path comes from",
             "   src/data/_meta.json so assets resolve on GitHub Pages. */"]
    for name, spec in FONT_FACE.items():
        if name not in copied and not (dst_dir / name).exists():
            continue
        faces.append(
            "@font-face {\n"
            f"  font-family: '{spec[0]}';\n"
            f"  src: url('{base}fonts/{name}') format('truetype');\n"
            f"  font-weight: {spec[1]};\n"
            "  font-style: normal;\n"
            "  font-display: swap;\n"
            "}")
    out = site / "src" / "styles"
    out.mkdir(parents=True, exist_ok=True)
    path = out / "fonts.css"
    path.write_text("\n".join(faces) + "\n", encoding="utf-8")
    return path


# local file name -> (font-family name, font-weight range for variable fonts)
FONT_FACE = {
    "NotoNaskhArabic.ttf": ("Noto Naskh Arabic", "100 900"),
    "Vazirmatn.ttf": ("Vazirmatn", "100 900"),
    "Amiri-Regular.ttf": ("Amiri", "400"),
    "Amiri-Bold.ttf": ("Amiri", "700"),
    "NotoSerif.ttf": ("Noto Serif", "100 900"),
    "NotoSerifDevanagari.ttf": ("Noto Serif Devanagari", "100 900"),
    "NotoSerifSC.ttf": ("Noto Serif SC", "200 900"),
    "NotoSerifJP.ttf": ("Noto Serif JP", "200 900"),
}


def write_media(repo: Path, site: Path, langs: list[str]) -> int:
    """Copy the extracted images into public/media — for EVERY engine.

    inject() does this too, but only for the custom engine, so Starlight
    books with figures shipped a bracketed [alt] placeholder in the webbook
    while the PDF printed the real image. Same class of bug as the missing
    @font-face.
    """
    total = 0
    dst = site / "public" / "media"
    for lang in langs:
        src = repo / "content" / lang / "media"
        if not src.is_dir():
            continue
        dst.mkdir(parents=True, exist_ok=True)
        for f in sorted(src.iterdir()):
            if f.is_file():
                shutil.copy2(f, dst / f.name)
                total += 1
    return total


def write_site_meta(repo: Path, site: Path, langs: list[str]) -> dict:
    """Write src/data/_meta.json from book.yml for Starlight's SEO."""
    import re
    import yaml
    meta = {"slug": repo.name, "title": "Eshia",
            "description": "Reference archive of works with a free "
                           "publication licence. Publication is not "
                           "endorsement.", "languages": langs}
    try:
        y = yaml.safe_load((repo / "book.yml").read_text(encoding="utf-8"))
    except Exception:                                  # noqa: BLE001
        y = {}
    t = y.get("title") or {}
    if t.get("en"):
        meta["title"] = t["en"]
    elif t.get("original"):
        meta["title"] = t["original"]
    meta["source_language"] = (y.get("language") or "ar").lower()
    meta["author"] = (y.get("author") or {}).get("original") or ""
    meta["volumes"] = y.get("volume_count", 1)
    if meta["author"]:
        meta["description"] = (f"{meta['title']} — {meta['author']}. "
                               "Free-licence reference edition; publication "
                               "is not endorsement.")
    # Which export form this book ships. A multi-volume work is published as
    # a ZIP holding one file per volume (tools/build_volumes.py) instead of a
    # single oversized file, so the webbook must offer the ZIP rather than
    # two buttons that would 404.
    meta["exports"] = "single"
    try:
        from build_volumes import in_scope as _in_scope
        if _in_scope(repo, meta["source_language"],
                     bookio.load_book(repo, meta["source_language"]))[0]:
            meta["exports"] = "volumes"
    except Exception:                                  # noqa: BLE001
        meta["exports"] = "single"

    out = site / "src" / "data"
    out.mkdir(parents=True, exist_ok=True)
    (out / "_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def _count_chapters(repo: Path, lang: str) -> int:
    return len(bookio.load_book(repo, lang).get("chapters", []))



# remark-footnotes emits an English "Footnotes" heading, and it is listed in
# Starlight's on-this-page TOC — i.e. it IS visible on a non-English page.
# Reader-facing text must be in the language being viewed (AGENTS.md), so the
# label is rewritten per locale after the build.
FOOTNOTE_LABEL = {
    "ar": "الحواشي", "fa": "پاورقی‌ها", "ur": "حاشیہ",
    "en": "Footnotes", "fr": "Notes de bas de page", "es": "Notas al pie",
    "pt": "Notas de rodapé", "zh": "脚注", "hi": "पादलेख",
    "ru": "Сноски", "ja": "注記", "id": "Catatan kaki",
}


def localize_footnote_labels(dist: Path) -> int:
    """Rewrite the visible footnote heading in every built page."""
    changed = 0
    for html in dist.rglob("*.html"):
        # locale from the path: dist/ar/005-ch-005/index.html
        parts = html.relative_to(dist).parts
        locale = parts[0] if len(parts) > 1 else "en"
        label = FOOTNOTE_LABEL.get(locale)
        if not label or label == "Footnotes":
            continue
        text = html.read_text(encoding="utf-8")
        if ">Footnotes<" not in text:
            continue
        html.write_text(text.replace(">Footnotes<", f">{label}<"),
                        encoding="utf-8")
        changed += 1
    return changed


def run(cmd: list[str], cwd: Path, label: str) -> None:
    print(f"[site] {label}: {' '.join(cmd)}")
    env = dict(os.environ)
    res = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True,
                         text=True)
    if res.returncode != 0:
        print(res.stdout[-4000:])
        print(res.stderr[-4000:], file=sys.stderr)
        raise SystemExit(f"[site] {label} failed (exit {res.returncode})")


def npm_install(site: Path) -> None:
    """Install dependencies.

    The machine-level ~/.npmrc may point at a local proxy that is not always
    running; when that happens `npm install` hangs until it times out. We
    therefore ignore the user config for this one install (the project needs
    no proxy or prefix settings). Override with ESHIA_NPM_USERCONFIG if you
    do want your own config applied.
    """
    usercfg = os.environ.get("ESHIA_NPM_USERCONFIG", "/dev/null")
    run(["npm", "install", "--no-audit", "--no-fund",
         f"--userconfig={usercfg}"], site, "install")


def build(repo: Path, *, serve: bool = False, skip_install: bool = False,
          engine: str = DEFAULT_ENGINE) -> Path:
    langs = available_langs(repo)
    if not langs:
        raise SystemExit(f"no content/*/ book under {repo}")

    template = TEMPLATES[engine]
    if not template.is_dir():
        raise SystemExit(f"unknown engine/template: {engine} ({template})")

    site = repo / "site"

    # Switching engines leaves the previous template's files behind (two
    # astro configs, two sets of pages). Wipe everything except the install
    # cache, which is expensive to recreate.
    marker = site / ".engine"
    previous = marker.read_text(encoding="utf-8").strip() if marker.exists() else ""
    # Clear whenever we cannot prove the existing tree belongs to this engine:
    # a missing marker means an older build left files we cannot attribute.
    # Stale src/pages would otherwise be built alongside the new template and
    # silently win the route.
    if site.exists() and previous != engine:
        print(f"[site] template change ({previous or 'unknown'} -> {engine}): "
              f"clearing stale files")
        for child in site.iterdir():
            if child.name in ("node_modules", ".astro"):
                continue            # keep the expensive install cache
            if child.name == "dist":
                shutil.rmtree(child, ignore_errors=True)
                continue
            shutil.rmtree(child) if child.is_dir() else child.unlink()
    elif not site.exists():
        site.mkdir(parents=True, exist_ok=True)

    sync_template(site, template)
    marker.write_text(engine + "\n", encoding="utf-8")

    # Keep the GitHub Pages workflow synced whenever Starlight is built so
    # pushes to main or lang/* always materialise orphan branches and deploy.
    if engine == "starlight":
        wf_src = ORG / "tools" / "github_workflow" / "deploy-pages.yml"
        if wf_src.exists():
            wf_dst = repo / ".github" / "workflows" / "deploy-pages.yml"
            wf_dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(wf_src, wf_dst)

    # SEO: write _meta.json FIRST so write_root_index and write_fonts both see
    # the fresh source_language and slug.
    meta = write_site_meta(repo, site, langs)

    # Every locale gets its own path segment (defaultLocale != root), so
    # there is no "/" page. GitHub Pages needs one: a relative redirect to
    # the source language.
    write_root_index(site, langs)

    # Fonts: Starlight gets no copy of public/fonts from inject() (that only
    # runs for the custom engine). Copy required OFL fonts and declare them
    # with a base-aware URL for GitHub Pages.
    write_fonts(site, meta, langs)

    # Images: same reasoning as the fonts above — inject() never runs for
    # Starlight, so the figures would exist in content/ and nowhere else.
    n_media = write_media(repo, site, langs)
    if n_media:
        print(f"[site] media: {n_media} image(s) -> public/media/")

    if engine == "starlight":
        # generate-docs.mjs reads content/<lang>/book.json straight from the
        # repository — no second copy of the text is made.
        print(f"[site] engine=starlight | languages: {', '.join(langs)}")
        chapters = {l: _count_chapters(repo, l) for l in langs}
    else:
        chapters = inject(repo, site, langs)
    print(f"[site] chapters: {chapters}")

    if not skip_install or not (site / "node_modules").exists():
        npm_install(site)

    env = dict(os.environ)
    env["ESHIA_REPO"] = str(repo.resolve())
    # Starlight emits every chapter plus placeholder pages for the untranslated
    # locales (bahar-al-anvar: 1991 x 10 = ~20k pages); Node's default ~1.5GB
    # old-space heap OOMs on that. Give it a larger heap by default.
    if "--max-old-space-size" not in env.get("NODE_OPTIONS", ""):
        env["NODE_OPTIONS"] = (env.get("NODE_OPTIONS", "")
                               + " --max-old-space-size=6144").strip()
    print(f"[site] build: npm run build (engine={engine})")
    res = subprocess.run(["npm", "run", "build"], cwd=site, env=env,
                         capture_output=True, text=True)
    if res.returncode != 0:
        print(res.stdout[-6000:])
        print(res.stderr[-6000:], file=sys.stderr)
        raise SystemExit(f"[site] build failed (exit {res.returncode})")
    print(res.stdout[-1500:])

    dist = site / "dist"
    if engine == "starlight":
        n = localize_footnote_labels(dist)
        if n:
            print(f"[site] localised the footnote heading in {n} page(s)")
    pages = sum(1 for _ in dist.rglob("*.html"))
    size = sum(f.stat().st_size for f in dist.rglob("*") if f.is_file())
    print(f"[site] OK -> {dist}  ({pages} pages, {size // 1024} KB)")

    if serve:
        print("[site] serving at http://localhost:4321/  (Ctrl-C to stop)")
        subprocess.run(["npm", "run", "preview", "--", "--port", "4321"],
                       cwd=site)
    return dist


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--serve", action="store_true",
                    help="serve the built site on :4321")
    ap.add_argument("--skip-install", action="store_true")
    ap.add_argument("--engine", default=DEFAULT_ENGINE,
                    choices=sorted(TEMPLATES),
                    help="custom theme or Starlight")
    a = ap.parse_args()
    build(Path(a.repo), serve=a.serve, skip_install=a.skip_install,
          engine=a.engine)


if __name__ == "__main__":
    main()
