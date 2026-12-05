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

# languages -> (primary font, fallback font)
FONT_BY_LANG = {
    "ar": ("Amiri-Regular.ttf", "NotoSerif.ttf"),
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
    return CANON


def provision(repo: Path) -> Path:
    """Copy the canonical fonts into <repo>/pdf/fonts/ (idempotent)."""
    ensure_canonical()
    dest = repo / "pdf" / "fonts"
    dest.mkdir(parents=True, exist_ok=True)
    for local in GOOGLE_FONTS:
        src = CANON / local
        target = dest / local
        if src.exists() and (not target.exists()
                             or target.stat().st_size != src.stat().st_size):
            shutil.copy2(src, target)
    return dest
