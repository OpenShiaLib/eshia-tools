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
}
RAW = "https://github.com/google/fonts/raw/main/"

# Regular -> Bold. Noto Naskh Arabic ships only as a variable font, and
# pointing SerifBold at the same file made every heading render Regular —
# pdffonts showed a single face. Instantiate a static 700 once, locally.
FONT_BY_REG = {
    "NotoNaskhArabic.ttf": "NotoNaskhArabic-Bold.ttf",
    "Amiri-Regular.ttf": "Amiri-Bold.ttf",
    "Vazirmatn.ttf": "Vazirmatn-Bold.ttf",
    "NotoSerif.ttf": "NotoSerif.ttf",
}
# Vazirmatn ships only as a variable font (wght 100..900, default 400);
# pointing \bf at the same file rendered every Persian heading Regular.
GENERATED = {"NotoNaskhArabic-Bold.ttf": ("NotoNaskhArabic.ttf", 700),
             "Vazirmatn-Bold.ttf": ("Vazirmatn.ttf", 700)}


def _instantiate_bold() -> None:
    """Pin the wght axis at 700 and write a static Bold face."""
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont
    for local, (src_name, wght) in GENERATED.items():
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
            instantiateVariableFont(font, {"wght": wght}, inplace=True)
            # instancer keeps the old name table, so the PDF would report two
            # faces both called "Regular" and any viewer would list them as
            # duplicates. Rename it to what it now is.
            fam = Path(local).stem.rsplit("-", 1)[0]
            pretty = " ".join(w for w in fam.replace("NotoNaskh", "Noto Naskh")
                              .split("Noto Naskh Arabic")[:1]) or fam
            nm = font["name"]
            for nid, val in ((2, "Bold"), (4, f"{pretty} Bold"),
                             (6, f"{fam}-Bold"),
                             (17, "Bold")):
                nm.setName(val, nid, 3, 1, 0x409)
                nm.setName(val, nid, 1, 0, 0)
            font.save(str(dst))
            print(f"[fonts] generated {local} (wght={wght})")
        except Exception as exc:                      # noqa: BLE001
            print(f"[fonts]   failed to build {local}: {exc}")

# languages -> (primary font, fallback font)
FONT_BY_LANG = {
    # Noto Naskh Arabic: a clear, high-legibility naskh — Amiri's naskh is
    # beautiful but thin and hard to read at print sizes, which is what made
    # the Arabic PDFs hard to read. Persian keeps Vazirmatn.
    "ar": ("NotoNaskhArabic.ttf", "NotoSerif.ttf"),
    "fa": ("Vazirmatn.ttf", "Amiri-Regular.ttf"),
    "en": ("NotoSerif.ttf", "Amiri-Regular.ttf"),
    "fr": ("NotoSerif.ttf", "Amiri-Regular.ttf"),
    "es": ("NotoSerif.ttf", "Amiri-Regular.ttf"),
    "pt": ("NotoSerif.ttf", "Amiri-Regular.ttf"),
    "ru": ("NotoSerif.ttf", "Amiri-Regular.ttf"),
    "zh": ("NotoSerif.ttf", "Amiri-Regular.ttf"),
    "hi": ("NotoSerif.ttf", "Amiri-Regular.ttf"),
    "ur": ("Amiri-Regular.ttf", "NotoSerif.ttf"),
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
    for local in list(GOOGLE_FONTS) + list(GENERATED):
        src = CANON / local
        target = dest / local
        if src.exists() and (not target.exists()
                             or target.stat().st_size != src.stat().st_size):
            shutil.copy2(src, target)
    return dest
