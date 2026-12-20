#!/usr/bin/env python3
"""Single access point for `content/<lang>/` book data.

Two on-disk shapes, ONE in-memory shape:

  single    content/<lang>/book.json                  everything in one file
  sharded   content/<lang>/manifest.json              order + references
            content/<lang>/parts/000.json …           a few MB each

Sharding exists for one reason: GitHub rejects any file over 100 MB, and
Git LFS would eat the account's storage quota and make every clone heavier.
A book that large is therefore committed as parts instead.

`load_book()` always returns the single-file shape (header keys + a flat
`chapters` list), so callers do not care which shape is on disk.
`save_book()` picks the shape: a serialised book over SHARD_THRESHOLD is
written as parts, otherwise as one file.

Never use Git LFS for this — see AGENTS.md.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

# A book bigger than this is written as parts (GitHub hard-rejects >100 MB;
# 35 MB keeps a safe margin and is the figure quoted in AGENTS.md).
SHARD_THRESHOLD = 35 * 1024 * 1024
# Aim for parts in the 2–5 MB range; cut only at chapter boundaries.
PART_TARGET = 4 * 1024 * 1024
# Hard ceiling quoted in AGENTS.md: no part may exceed this unless a single
# chapter is larger than it (and a chapter is never split).
HARD_CAP = 5 * 1024 * 1024
# A single chapter bigger than this becomes a part on its own.
PART_MIN = 1 * 1024 * 1024

MANIFEST = "manifest.json"
BOOK = "book.json"
PARTS = "parts"
# Languages that live in their own orphan branch are materialised here on
# demand — gitignored, disposable, never committed.
CACHE = ".langcache"

# Labels for the language switcher (mirrors tools/site_template_starlight).
LANG_LABELS = {
    "ar": "العربية", "fa": "فارسی", "ur": "اردو", "en": "English",
    "fr": "Français", "es": "Español", "pt": "Português",
    "ru": "Русский", "zh": "中文", "hi": "हिन्दी",
    "ja": "日本語", "id": "Bahasa Indonesia",
}

_NON_CHAPTER_KEYS = ("chapters", "sharded", "parts", "totals")


class BookError(RuntimeError):
    pass


def book_yml_value(repo: Path, key: str) -> str | None:
    """Read one top-level scalar from book.yml without a YAML dependency."""
    try:
        text = (Path(repo) / "book.yml").read_text(encoding="utf-8")
    except OSError:
        return None
    for line in text.splitlines():
        if line.startswith(f"{key}:"):
            value = line.split(":", 1)[1].strip()
            if value and value[0] in ("'", '"'):
                q = value[0]
                end = value.find(q, 1)
                return value[1:end] if end > 0 else value[1:]
            return value.split(" #", 1)[0].strip()
    return None


def source_frozen(repo: Path) -> bool:
    """True when book.yml declares the canonical content frozen."""
    return (book_yml_value(repo, "source_frozen") or "").lower() in (
        "true", "yes", "1", "on")


def freeze_guard(repo: Path, tool: str, force_unfreeze: bool = False) -> None:
    """Refuse destructive source-rebuild tools on a frozen canonical book.

    Once a book is frozen (book.yml `source_frozen: true`), content/<lang>/
    is the authoritative source. Re-running extraction/preprocess/reflow
    would overwrite canonical edits and invalidate every translation built
    against those block indices. The raw source/*.epub stays archived; an
    explicit `--force-unfreeze` is the only way past this guard.
    """
    if force_unfreeze or not source_frozen(repo):
        return
    lang = book_yml_value(repo, "language") or "source"
    baseline = book_yml_value(repo, "canonical_baseline") or "frozen"
    raise SystemExit(
        f"[{tool}] REFUSED: {Path(repo).name} has `source_frozen: true` in "
        f"book.yml ({baseline}).\n"
        f"          content/{lang}/ is the frozen canonical source; "
        f"re-running {tool} would overwrite canonical edits and invalidate "
        f"translations.\n"
        f"          The archival source/*.epub is left untouched. Pass "
        f"`--force-unfreeze` only if you really intend to rebuild from it.")


def lang_dir(repo: Path, lang: str) -> Path:
    """Where a language is WRITTEN — always the working tree."""
    return Path(repo) / "content" / lang


def cache_dir(repo: Path, lang: str) -> Path:
    """Where a branch language is materialised for reading."""
    return Path(repo) / CACHE / lang


def branch_langs(repo: Path) -> list[str]:
    """Languages that exist only as a lang/<code> orphan branch."""
    try:
        p = subprocess.run(
            ["git", "-C", str(Path(repo)), "branch", "--list", "lang/*",
             "--format=%(refname:short)"],
            capture_output=True, text=True, check=False)
    except OSError:
        return []
    if p.returncode != 0:
        return []
    return sorted(b.split("/", 1)[1] for b in p.stdout.split() if "/" in b)


def _has_book(d: Path) -> bool:
    return (d / BOOK).exists() or (d / MANIFEST).exists()


def source_dir(repo: Path, lang: str) -> Path | None:
    """Directory holding this language for READING, or None.

    Working tree first (main carries content/ar and content/en), then the
    materialised cache for languages that live only in lang/<code>.
    """
    repo, lang = Path(repo), str(lang)
    for d in (lang_dir(repo, lang), cache_dir(repo, lang)):
        if _has_book(d):
            return d
    return None


def manifest_path(repo: Path, lang: str) -> Path:
    return lang_dir(repo, lang) / MANIFEST


def book_path(repo: Path, lang: str) -> Path:
    return lang_dir(repo, lang) / BOOK


def parts_dir(repo: Path, lang: str) -> Path:
    return lang_dir(repo, lang) / PARTS


def is_sharded(repo: Path, lang: str) -> bool:
    return manifest_path(repo, lang).exists()


def has_book(repo: Path, lang: str) -> bool:
    """True when this language has content in the tree, cache or a branch."""
    if source_dir(repo, lang) is not None:
        return True
    return lang in branch_langs(repo)


def available_langs(repo: Path) -> list[str]:
    """Every language of this book: in the tree, in the cache, or on a branch."""
    repo = Path(repo)
    found: set[str] = set()
    c = repo / "content"
    if c.is_dir():
        found.update(p.name for p in c.iterdir()
                     if p.is_dir() and _has_book(p))
    found.update(branch_langs(repo))
    cache = repo / CACHE
    if cache.is_dir():
        found.update(p.name for p in cache.iterdir()
                     if p.is_dir() and _has_book(p))
    return sorted(found)


def load_book(repo: Path, lang: str) -> dict:
    """Return the book in the single-file shape, whichever shape is on disk.

    Reads the working tree first; for a language that lives only in its
    `lang/<code>` branch it materialises the branch into `.langcache/` and
    reads that — no checkout, no second clone.
    """
    repo, lang = Path(repo), str(lang)
    base = source_dir(repo, lang)
    if base is None:
        if lang in branch_langs(repo):
            from lang_branch import materialize_into   # lazy: avoids a cycle
            base = materialize_into(repo, lang)
        else:
            raise BookError(f"no book for {repo.name}/{lang} "
                            f"(looked in content/{lang}/ and {CACHE}/{lang}/)")
    if base != lang_dir(repo, lang):
        return _load_from(base, lang, repo)
    mp = manifest_path(repo, lang)
    if mp.exists():
        man = json.loads(mp.read_text(encoding="utf-8"))
        book = {k: v for k, v in man.items() if k not in _NON_CHAPTER_KEYS}
        book["chapters"] = []
        for entry in man.get("parts", []):
            pp = lang_dir(repo, lang) / entry["file"]
            if not pp.exists():
                raise BookError(f"missing shard {pp} (manifest lists it)")
            part = json.loads(pp.read_text(encoding="utf-8"))
            book["chapters"].extend(part.get("chapters", []))
        expected = (man.get("totals") or {}).get("chapters")
        if expected is not None and expected != len(book["chapters"]):
            raise BookError(
                f"{repo.name}/{lang}: manifest says {expected} chapters, "
                f"shards contain {len(book['chapters'])}")
        return book

    bp = book_path(repo, lang)
    if not bp.exists():
        raise BookError(f"no book for {repo.name}/{lang} "
                        f"(looked for {bp} and {mp})")
    return json.loads(bp.read_text(encoding="utf-8"))


def _load_from(base: Path, lang: str, repo: Path) -> dict:
    """Same reader, rooted at an arbitrary directory (the branch cache)."""
    mp = base / MANIFEST
    if mp.exists():
        man = json.loads(mp.read_text(encoding="utf-8"))
        book = {k: v for k, v in man.items() if k not in _NON_CHAPTER_KEYS}
        book["chapters"] = []
        for entry in man.get("parts", []):
            pp = base / entry["file"]
            if not pp.exists():
                raise BookError(f"missing shard {pp} (manifest lists it)")
            book["chapters"].extend(
                json.loads(pp.read_text(encoding="utf-8")).get("chapters", []))
        want = (man.get("totals") or {}).get("chapters")
        if want is not None and want != len(book["chapters"]):
            raise BookError(f"{repo.name}/{lang}: manifest says {want} "
                            f"chapters, shards hold {len(book['chapters'])}")
        return book
    bp = base / BOOK
    if not bp.exists():
        raise BookError(f"no book for {repo.name}/{lang} in {base}")
    return json.loads(bp.read_text(encoding="utf-8"))


def _plan_parts(chapters: list[dict], target: int = PART_TARGET) -> list[list[dict]]:
    """Group chapters into parts of roughly `target` bytes.

    Volume boundaries are preferred — a part that mirrors a printed volume is
    the most useful unit to browse and diff — but a volume far larger than
    the target is split further. A chapter is never cut in half.

    HARD_CAP is the ceiling the repository rules quote (under 5 MB): without
    it a part that is still small when a fat chapter arrives overshoots,
    because the normal rule only fires once the part itself is big enough.
    """
    parts: list[list[dict]] = []
    cur: list[dict] = []
    size = 0
    cur_vol = object()

    for ch in chapters:
        # Measure in BYTES, the way the file is written: Arabic/Persian is
        # ~1.5-2 bytes per character in UTF-8, so a character count would
        # aim at 4 MB and land near 6. indent=1 is what save_book() uses.
        n = len(json.dumps(ch, ensure_ascii=False, indent=1).encode("utf-8"))
        vol = ch.get("volume")
        # new volume: close the part, unless it would leave a sliver
        if cur and vol != cur_vol and size >= target // 3:
            parts.append(cur)
            cur, size = [], 0
        # normal target reached, or the hard cap would be broken
        if cur and (size + n > HARD_CAP or
                    (size + n > target and size >= PART_MIN)):
            parts.append(cur)
            cur, size = [], 0
        cur.append(ch)
        size += n
        cur_vol = vol

    if cur:
        parts.append(cur)
    return parts or [[]]


def save_book(repo: Path, lang: str, book: dict) -> Path:
    """Write the book, sharding it when it is too large for GitHub.

    Returns the path of the primary file (book.json or manifest.json).
    Old forms are removed so a book that shrank does not leave a stale
    193 MB book.json sitting next to its manifest.
    """
    repo, lang = Path(repo), str(lang)
    d = lang_dir(repo, lang)
    d.mkdir(parents=True, exist_ok=True)

    payload = json.dumps(book, ensure_ascii=False, indent=1)
    header = {k: v for k, v in book.items() if k not in _NON_CHAPTER_KEYS}
    chapters = book.get("chapters") or []

    if len(payload.encode("utf-8")) <= SHARD_THRESHOLD:
        (d / BOOK).write_text(payload, encoding="utf-8")
        # drop any sharded form left over from an earlier, larger version
        if manifest_path(repo, lang).exists():
            manifest_path(repo, lang).unlink()
        shutil.rmtree(parts_dir(repo, lang), ignore_errors=True)
        return d / BOOK

    groups = _plan_parts(chapters)
    pd = parts_dir(repo, lang)
    if pd.exists():
        shutil.rmtree(pd)
    pd.mkdir(parents=True, exist_ok=True)

    entries = []
    for i, group in enumerate(groups):
        name = f"{PARTS}/{i:03d}.json"
        part = {
            "schema": book.get("schema"),
            "slug": book.get("slug"),
            "language": lang,
            "part": i,
            "first": (group[0].get("id") if group else None),
            "last": (group[-1].get("id") if group else None),
            "chapters": group,
        }
        text = json.dumps(part, ensure_ascii=False, indent=1)
        (d / name).write_text(text, encoding="utf-8")
        entries.append({
            "file": name,
            "part": i,
            "volume": group[0].get("volume") if group else None,
            "chapters": len(group),
            "blocks": sum(len(c.get("blocks") or []) for c in group),
            "bytes": len(text.encode("utf-8")),
            "first": part["first"],
            "last": part["last"],
        })

    manifest = dict(header)
    manifest.update({
        "sharded": True,
        "parts": entries,
        "totals": {
            "chapters": len(chapters),
            "blocks": sum(len(c.get("blocks") or []) for c in chapters),
        },
    })
    (d / MANIFEST).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    # the single-file form must not survive beside its own shards
    if (d / BOOK).exists():
        (d / BOOK).unlink()
    return d / MANIFEST


def book_files(repo: Path, lang: str) -> list[Path]:
    """Every file that makes up this language's book, in a stable order."""
    repo, lang = Path(repo), str(lang)
    base = source_dir(repo, lang)
    if base is None:
        return []
    if (base / MANIFEST).exists():
        man = json.loads((base / MANIFEST).read_text(encoding="utf-8"))
        return [base / MANIFEST] + [base / e["file"]
                                    for e in man.get("parts", [])]
    p = base / BOOK
    return [p] if p.exists() else []


def fingerprint(repo: Path, lang: str) -> str:
    """Digest of every file behind the book — single or sharded.

    Used by translate.py to prove the source did not change underneath a run;
    hashing only book.json would miss an edited shard.
    """
    h = hashlib.sha256()
    for p in book_files(repo, lang):
        h.update(str(p.name).encode("utf-8"))
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def counts(book: dict) -> dict:
    chs = book.get("chapters") or []
    return {
        "chapters": len(chs),
        "blocks": sum(len(c.get("blocks") or []) for c in chs),
    }
