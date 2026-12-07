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
from pathlib import Path

# A book bigger than this is written as parts (GitHub hard-rejects >100 MB).
SHARD_THRESHOLD = 40 * 1024 * 1024
# Aim for parts in the 2–5 MB range; cut only at chapter boundaries.
PART_TARGET = 4 * 1024 * 1024
# A single chapter bigger than this becomes a part on its own.
PART_MIN = 1 * 1024 * 1024

MANIFEST = "manifest.json"
BOOK = "book.json"
PARTS = "parts"

_NON_CHAPTER_KEYS = ("chapters", "sharded", "parts", "totals")


class BookError(RuntimeError):
    pass


def lang_dir(repo: Path, lang: str) -> Path:
    return Path(repo) / "content" / lang


def manifest_path(repo: Path, lang: str) -> Path:
    return lang_dir(repo, lang) / MANIFEST


def book_path(repo: Path, lang: str) -> Path:
    return lang_dir(repo, lang) / BOOK


def parts_dir(repo: Path, lang: str) -> Path:
    return lang_dir(repo, lang) / PARTS


def is_sharded(repo: Path, lang: str) -> bool:
    return manifest_path(repo, lang).exists()


def has_book(repo: Path, lang: str) -> bool:
    """True when this language has content in either shape."""
    return book_path(repo, lang).exists() or is_sharded(repo, lang)


def available_langs(repo: Path) -> list[str]:
    c = Path(repo) / "content"
    if not c.is_dir():
        return []
    return sorted(p.name for p in c.iterdir()
                  if p.is_dir() and has_book(repo, p.name))


def load_book(repo: Path, lang: str) -> dict:
    """Return the book in the single-file shape, whichever shape is on disk."""
    repo, lang = Path(repo), str(lang)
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


def _plan_parts(chapters: list[dict], target: int = PART_TARGET) -> list[list[dict]]:
    """Group chapters into parts of roughly `target` bytes.

    Volume boundaries are preferred — a part that mirrors a printed volume is
    the most useful unit to browse and diff — but a volume far larger than
    the target is split further. A chapter is never cut in half.
    """
    parts: list[list[dict]] = []
    cur: list[dict] = []
    size = 0
    cur_vol = object()

    for ch in chapters:
        n = len(json.dumps(ch, ensure_ascii=False))
        vol = ch.get("volume")
        # new volume: close the part, unless it would leave a sliver
        if cur and vol != cur_vol and size >= target // 3:
            parts.append(cur)
            cur, size = [], 0
        # too big: close the part (even if that makes a single-chapter part)
        if cur and size + n > target and size >= PART_MIN:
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
    if is_sharded(repo, lang):
        man = json.loads(manifest_path(repo, lang).read_text(encoding="utf-8"))
        return ([manifest_path(repo, lang)]
                + [lang_dir(repo, lang) / e["file"] for e in man.get("parts", [])])
    p = book_path(repo, lang)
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
