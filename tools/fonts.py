#!/usr/bin/env python3
"""Font provisioning for Eshia PDF builds.

Fonts are OFL-licensed and live canonically in <org>/pdf/fonts/. Each book
repo gets a copy at build time (git-ignored) so that:
  * the canonical set is stored once, not 50 times
  * any clone can still build (we download from Google Fonts as a fallback)

Never commit font binaries into the per-book repos.
"""
from __future__ import annotations

import shutil
import urllib.request
from pathlib import Path

ORG = Path("/home/seyal/Eshia")
CANON = ORG / "pdf" / "fonts"

# name -> (github google/fonts raw path, local filename)
GOOGLE_FONTS = {
    "Amiri-Regular.ttf":
        ("ofl/amiri/Amiri-Regular.ttf", "Amiri-Regular.ttf"),
    "Amiri-Bold.ttf":
        ("ofl/amiri/Amiri-Bold.ttf", "Amiri-Bold.ttf"),
    "Vazirmatn.ttf":
        ("ofl/vazirmatn/Vazirmatn%5Bwght%5D.ttf", "Vazirmatn.ttf"),
    "NotoNaskhArabic.ttf":
        ("ofl/notonaskharabic/NotoNaskhArabic%5Bwght%5D.ttf",
         "NotoNaskhArabic.ttf"),
    "NotoSerif.ttf":
        ("ofl/notoserif/NotoSerif%5Bwdth,wght%5D.ttf", "NotoSerif.ttf"),
    "NotoSerifDevanagari.ttf":
        ("ofl/notoserifdevanagari/NotoSerifDevanagari%5Bwdth,wght%5D.ttf",
         "NotoSerifDevanagari.ttf"),
    "NotoSerifSC.ttf":
        ("ofl/notoserifsc/NotoSerifSC%5Bwght%5D.ttf", "NotoSerifSC.ttf"),
    "NotoSerifJP.ttf":
        ("ofl/notoserifjp/NotoSerifJP%5Bwght%5D.ttf", "NotoSerifJP.ttf"),
}
RAW = "https://github.com/google/fonts/raw/main/"

# Regular -> Bold. Noto Naskh Arabic ships only as a variable font, and
# pointing SerifBold at the same file made every heading render Regular —
# pdffonts showed a single face. Instantiate a static 700 once, locally.
FONT_BY_REG = {
    "NotoNaskhArabic.ttf": "NotoNaskhArabic-Bold.ttf",
    "Amiri-Regular.ttf": "Amiri-Bold.ttf",
    "Vazirmatn.ttf": "Vazirmatn-Bold.ttf",
    "NotoSerif.ttf": "NotoSerif-Bold.ttf",
    "NotoSerif-Regular.ttf": "NotoSerif-Bold.ttf",
    "NotoSerifDevanagari.ttf": "NotoSerifDevanagari-Bold.ttf",
    "NotoSerifDevanagari-Regular.ttf": "NotoSerifDevanagari-Bold.ttf",
    "NotoSerifSC.ttf": "NotoSerifSC-Bold.ttf",
    "NotoSerifSC-Regular.ttf": "NotoSerifSC-Bold.ttf",
    "NotoSerifJP.ttf": "NotoSerifJP-Bold.ttf",
    "NotoSerifJP-Regular.ttf": "NotoSerifJP-Bold.ttf",
}
# These faces ship only as variable fonts (wght axis, default 400); pointing
# \bf at the same file rendered every heading Regular. Instantiate static 700
# faces once.
GENERATED = {
    "NotoNaskhArabic-Bold.ttf": ("NotoNaskhArabic.ttf", 700),
    "Vazirmatn-Bold.ttf": ("Vazirmatn.ttf", 700),
    "NotoSerif-Bold.ttf": ("NotoSerif.ttf", 700),
    "NotoSerifDevanagari-Bold.ttf": ("NotoSerifDevanagari.ttf", 700),
    "NotoSerifSC-Bold.ttf": ("NotoSerifSC.ttf", 700),
    "NotoSerifJP-Bold.ttf": ("NotoSerifJP.ttf", 700),
}
# Static Regular faces for the Latin/Devanagari/CJK families whose variable
# defaults are not all at wght=400 (NotoSerifSC defaults to ExtraLight 200);
# ar/fa keep their long-tested variable-default faces, with static Bold.
GENERATED_REGULAR = {
    "NotoSerif-Regular.ttf": ("NotoSerif.ttf", 400),
    "NotoSerifDevanagari-Regular.ttf": ("NotoSerifDevanagari.ttf", 400),
    "NotoSerifSC-Regular.ttf": ("NotoSerifSC.ttf", 400),
    "NotoSerifJP-Regular.ttf": ("NotoSerifJP.ttf", 400),
}
_GENERATED_FAMILY = {
    "NotoNaskhArabic-Bold.ttf": "Noto Naskh Arabic",
    "Vazirmatn-Bold.ttf": "Vazirmatn",
    "NotoSerif-Bold.ttf": "Noto Serif",
    "NotoSerif-Regular.ttf": "Noto Serif",
    "NotoSerifDevanagari-Bold.ttf": "Noto Serif Devanagari",
    "NotoSerifDevanagari-Regular.ttf": "Noto Serif Devanagari",
    "NotoSerifSC-Bold.ttf": "Noto Serif SC",
    "NotoSerifSC-Regular.ttf": "Noto Serif SC",
    "NotoSerifJP-Bold.ttf": "Noto Serif JP",
    "NotoSerifJP-Regular.ttf": "Noto Serif JP",
}


def _instantiate_bold() -> None:
    """Pin the wght axis at 700 and write a static Bold face."""
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont
    jobs = [(k, v[0], v[1], "Bold") for k, v in GENERATED.items()]
    jobs += [(k, v[0], v[1], "Regular") for k, v in GENERATED_REGULAR.items()]
    for local, src_name, wght, style in jobs:
        dst = CANON / local
        src = CANON / src_name
        if dst.exists() and dst.stat().st_size > 10000:
            continue
        if not src.exists():
            print(f"[fonts] cannot build {local}: {src_name} missing")
            continue
        try:
            font = TTFont(str(src))
            if "fvar" not in font:
                continue
            axes = {"wght": wght}
            for axis in font["fvar"].axes:
                if axis.axisTag not in axes:
                    axes[axis.axisTag] = axis.defaultValue
            instantiateVariableFont(font, axes, inplace=True)
            # instancer keeps the old name table, so the PDF would report two
            # faces both called "Regular" and any viewer would list them as
            # duplicates. Rename it to what it now is.
            fam = Path(local).stem.rsplit("-", 1)[0]
            pretty = _GENERATED_FAMILY.get(local, fam)
            nm = font["name"]
            for nid, val in ((1, pretty), (2, style),
                             (4, f"{pretty} {style}"),
                             (6, f"{fam}-{style}"), (16, pretty),
                             (17, style)):
                nm.setName(val, nid, 3, 1, 0x409)
                nm.setName(val, nid, 1, 0, 0)
            font.save(str(dst))
            print(f"[fonts] generated {local} (wght={wght}, {style})")
        except Exception as exc:                      # noqa: BLE001
            print(f"[fonts]   failed to build {local}: {exc}")

# languages -> (primary font, Latin/fallback font)
FONT_BY_LANG = {
    # Noto Naskh Arabic: a clear, high-legibility naskh — Amiri's naskh is
    # beautiful but thin and hard to read at print sizes, which is what made
    # the Arabic PDFs hard to read. Persian keeps Vazirmatn.
    "ar": ("NotoNaskhArabic.ttf", "NotoSerif-Regular.ttf"),
    "fa": ("Vazirmatn.ttf", "NotoSerif-Regular.ttf"),
    "en": ("NotoSerif-Regular.ttf", "NotoSerif-Regular.ttf"),
    "fr": ("NotoSerif-Regular.ttf", "NotoSerif-Regular.ttf"),
    "es": ("NotoSerif-Regular.ttf", "NotoSerif-Regular.ttf"),
    "pt": ("NotoSerif-Regular.ttf", "NotoSerif-Regular.ttf"),
    "ru": ("NotoSerif-Regular.ttf", "NotoSerif-Regular.ttf"),
    # CJK: Noto Serif SC covers Simplified Chinese; Latin fallback to Noto Serif.
    "zh": ("NotoSerifSC-Regular.ttf", "NotoSerif-Regular.ttf"),
    # Japanese: dedicated Noto Serif JP (SC lacks/misshapes kana & JP kanji).
    "ja": ("NotoSerifJP-Regular.ttf", "NotoSerif-Regular.ttf"),
    # Indonesian: Latin Noto Serif like the other Latin-script languages.
    "id": ("NotoSerif-Regular.ttf", "NotoSerif-Regular.ttf"),
    # Devanagari: Noto Serif Devanagari with ConTeXt devanagari-two shaping.
    "hi": ("NotoSerifDevanagari-Regular.ttf", "NotoSerif-Regular.ttf"),
    "ur": ("Amiri-Regular.ttf", "NotoSerif-Regular.ttf"),
}


def ensure_canonical() -> Path:
    """Make sure <org>/pdf/fonts has every font (download if missing)."""
    CANON.mkdir(parents=True, exist_ok=True)
    for local, (remote, _) in GOOGLE_FONTS.items():
        dest = CANON / local
        if dest.exists() and dest.stat().st_size > 10000:
            continue
        url = RAW + remote
        print(f"[fonts] downloading {local} ...")
        try:
            urllib.request.urlretrieve(url, dest)
            if dest.stat().st_size < 10000:
                dest.unlink(missing_ok=True)
                print(f"[fonts]   failed (too small): {url}")
        except Exception as exc:  # noqa: BLE001
            print(f"[fonts]   error: {exc}")
    _instantiate_bold()
    return CANON


def provision(repo: Path) -> Path:
    """Copy the canonical fonts into <repo>/pdf/fonts/ (idempotent)."""
    ensure_canonical()
    dest = repo / "pdf" / "fonts"
    dest.mkdir(parents=True, exist_ok=True)
    for local in list(GOOGLE_FONTS) + list(GENERATED) + list(GENERATED_REGULAR):
        src = CANON / local
        target = dest / local
        if src.exists() and (not target.exists()
                             or target.stat().st_size != src.stat().st_size):
            shutil.copy2(src, target)
    return dest
