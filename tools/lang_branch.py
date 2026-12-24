#!/usr/bin/env python3
"""Orphan language branches + sharding — the storage standard for this collection.

WHY
  * GitHub hard-rejects any file over 100 MB, and Git LFS would eat the
    account's storage quota and make every clone heavier. Big books are
    therefore SHARDED (manifest.json + parts/) — see tools/bookio.py.
  * Keeping ten translations of a 500 MB book in one branch makes every
    clone and every CI run carry all of them. Each extra language therefore
    lives in its OWN ORPHAN branch: `lang/<code>` with no history behind it,
    holding nothing but that one language.

BRANCH LAYOUT
  main              tools/, config, content/ar/ (source), content/en/ (the
                    reference English translation) — and nothing else.
  lang/<code>       content/<code>/  +  lang-manifest.json
                    no shared history, no other languages, no build output.

Both forms are read back transparently: bookio.load_book() looks in the
working tree first, then in .langcache/<lang>/ (materialised here from the
branch's git objects — no checkout, no second clone, no permanent disk).

COMMANDS
  create    --repo R --lang fa [--push] [--keep]
  materialize --repo R [--lang fa] [--all]      (on demand; bookio calls this)
  list      [--repo R | --all]
  verify    --repo R
  status                                    (summary across all repositories)
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookio  # noqa: E402

BOOKS_ROOT = Path("/home/seyal/Eshia-books")
CACHE = ".langcache"
MAIN = "main"
REMOTE = "origin"
# The languages that stay in main (AGENTS.md branch rules): the book's OWN
# source language — Arabic for most of the collection, Persian for the
# thirteen Persian-source works — plus the reference English translation.
# Hard-coding "ar" here would have shipped Persian-source books with no text
# in main at all.
def source_lang(repo: Path) -> str:
    import re
    try:
        text = (Path(repo) / "book.yml").read_text(encoding="utf-8")
    except OSError:
        return "ar"
    m = re.search(r'^language:\s*"?([A-Za-z-]+)"?\s*$', text, re.M)
    return (m.group(1) if m else "ar").lower()


def main_langs(repo: Path) -> set[str]:
    """Languages that belong in main for THIS repository."""
    return {source_lang(repo), "en"}


class LangBranchError(RuntimeError):
    pass


# ------------------------------------------------------------------ git

def _git(repo: Path, *args: str, check: bool = True,
         env: dict | None = None) -> subprocess.CompletedProcess:
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run(["git", "-C", str(repo), *args],
                       capture_output=True, text=True, env=e)
    if check and p.returncode != 0:
        raise LangBranchError(
            f"git {' '.join(args)} failed in {repo.name}: "
            f"{(p.stderr or p.stdout).strip()[:400]}")
    return p


def current_branch(repo: Path) -> str:
    return _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()


def lang_branches(repo: Path) -> list[str]:
    out = _git(repo, "branch", "--list", "lang/*",
               "--format=%(refname:short)").stdout.split()
    return sorted(b.split("/", 1)[1] for b in out)


def branch_files(repo: Path, branch: str) -> list[str]:
    out = _git(repo, "ls-tree", "-r", "--name-only", branch).stdout
    return [l for l in out.splitlines() if l]


# ------------------------------------------------------ orphan commit

def _orphan_commit(repo: Path, paths: list[str], message: str) -> str:
    """Root commit (no parents = orphan) containing exactly `paths`.

    Built through a throwaway index instead of `git checkout --orphan`: that
    command rewrites the working tree, which is unsafe in a repository that
    may have uncommitted work. Same result, no disruption.
    """
    with tempfile.TemporaryDirectory() as td:
        idx = str(Path(td) / "index")
        env = {"GIT_INDEX_FILE": idx}
        _git(repo, "read-tree", "--empty", env=env)
        _git(repo, "add", "--", *paths, env=env)
        tree = _git(repo, "write-tree", env=env).stdout.strip()
    return _git(repo, "commit-tree", tree, "-m", message).stdout.strip()


def _read_git_file(repo: Path, branch: str, path: str) -> bytes:
    p = subprocess.run(["git", "-C", str(repo), "show", f"{branch}:{path}"],
                       capture_output=True)
    if p.returncode != 0:
        raise LangBranchError(f"{branch}:{path}: "
                              f"{p.stderr.decode('utf-8', 'replace')[:200]}")
    return p.stdout


def lang_manifest(repo: Path, lang: str) -> dict:
    """The light metadata file that lives inside every lang/<code> branch."""
    book = bookio.load_book(repo, lang)
    files = bookio.book_files(repo, lang)
    entries = []
    for f in files:
        data = f.read_bytes()
        entries.append({
            "file": str(f.relative_to(bookio.lang_dir(repo, lang))),
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        })
    # who produced this translation, if the pipeline recorded it
    model = translator = None
    seg = bookio.lang_dir(repo, lang) / "segments.json"
    if seg.exists():
        model = "recorded in segments.json"
    bookyml = repo / "book.yml"
    if bookyml.exists():
        m = _book_field(bookyml, "translator")
        translator = m
    return {
        "schema": "eshia.lang-branch/v1",
        "language": lang,
        "label": bookio.LANG_LABELS.get(lang, lang),
        "source_language": book.get("source_language") or "ar",
        "translator": translator,
        "model": model,
        "contents": bookio.counts(book),
        "files": entries,
        "created": _dt.date.today().isoformat(),
        "note": ("Translation of content/ar/ from the main branch. "
                 "Read back by tools/bookio.py; never merged into main."),
    }


def _book_field(path: Path, key: str) -> str | None:
    import re
    m = re.search(rf"^{key}:\s*[\"']?(.*?)[\"']?\s*$",
                  path.read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else None


# ------------------------------------------------------------- commands

def cmd_create(repo: Path, lang: str, push: bool, keep: bool) -> int:
    if lang in main_langs(repo):
        raise LangBranchError(
            f"{lang} belongs in {MAIN} for {repo.name} "
            f"({'the source language' if lang == source_lang(repo) else 'the reference English translation'})"
            f" — only extra translations move to lang/{lang}")
    if not bookio.has_book(repo, lang):
        raise LangBranchError(f"{repo.name}: no content/{lang}/ to move")

    # 1. shard first, so the branch never carries an oversized file
    book = bookio.load_book(repo, lang)
    primary = bookio.save_book(repo, lang, book)
    for f in bookio.book_files(repo, lang):
        if f.stat().st_size > bookio.SHARD_THRESHOLD:
            raise LangBranchError(f"{f} still over the sharding threshold")

    # 2. the manifest travels inside the branch
    mpath = bookio.lang_dir(repo, lang) / "lang-manifest.json"
    mpath.write_text(json.dumps(lang_manifest(repo, lang),
                                ensure_ascii=False, indent=1),
                     encoding="utf-8")

    # 3. orphan root commit holding ONLY this language
    rel = [str(p.relative_to(repo))
           for p in [bookio.lang_dir(repo, lang)] if p.is_dir()]
    rel += [str(mpath.relative_to(repo))]
    branch = f"lang/{lang}"
    commit = _orphan_commit(
        repo, rel,
        f"{lang}: translation branch\n\n"
        f"Orphan branch holding only content/{lang}/ plus lang-manifest.json.\n"
        f"The source text lives on {MAIN}; this branch is never merged back.")

    existed = lang in lang_branches(repo)        # returns language codes
    _git(repo, "branch", *(["-f"] if existed else []), branch, commit)
    files = branch_files(repo, branch)
    bad = [f for f in files
           if not (f.startswith(f"content/{lang}/") or f == "lang-manifest.json")]
    if bad:
        raise LangBranchError(f"{branch} would contain foreign paths: {bad[:5]}")
    print(f"[lang] {repo.name}: {branch} <- {len(files)} file(s), "
          f"{sum(_size(repo, branch, f) for f in files)/1048576:.1f} MB "
          f"({'updated' if existed else 'new'}, root commit {commit[:8]})")

    # 4. only now take it out of main
    if not keep:
        # --ignore-unmatch: content that was never committed (a fresh
        # repository, or a first run) must not abort the branch creation
        _git(repo, "rm", "-r", "-q", "--cached", "--ignore-unmatch",
             "--", rel[0])
        import shutil
        shutil.rmtree(repo / rel[0], ignore_errors=True)
        mpath.unlink(missing_ok=True)
        _git(repo, "add", "-A")
        if not _git(repo, "diff", "--cached", "--quiet", check=False).returncode == 0:
            _git(repo, "-c", "user.name=OpenShiaLib",
                 "-c", "user.email=365240642+OpenShiaLib@users.noreply.github.com",
                 "commit", "-q", "-m",
                 f"Move {lang} to its own orphan branch {branch}\n\n"
                 f"main keeps tools, config, content/ar/ and content/en/.\n"
                 f"The translation is read back from {branch} by "
                 f"tools/bookio.py.")
            print(f"[lang] {repo.name}: removed from {MAIN}")
        else:
            print(f"[lang] {repo.name}: nothing to commit on {MAIN}")

    # 5. verify the branch really is isolated before publishing it
    _verify(repo, branch, lang)
    if push:
        # An orphan branch is rebuilt from scratch (a fresh root commit with
        # no shared history), so updating an EXISTING branch is always a
        # non-fast-forward. Without --force the push is rejected and the
        # remote silently keeps the stale translation — which is how a
        # patched book can look published while the release still serves the
        # old text.
        _git(repo, "push", *(["--force"] if existed else []), REMOTE, branch)
        if current_branch(repo) == MAIN:
            _git(repo, "push", REMOTE, MAIN, check=False)
        print(f"[lang] {repo.name}: pushed {branch}")
    return 0


def _size(repo: Path, branch: str, path: str) -> int:
    return len(_read_git_file(repo, branch, path))


def _verify(repo: Path, branch: str, lang: str) -> None:
    files = branch_files(repo, branch)
    if not files:
        raise LangBranchError(f"{branch} is empty")
    for f in files:
        if f == "lang-manifest.json":
            continue
        if not f.startswith(f"content/{lang}/"):
            raise LangBranchError(f"{branch}: foreign path {f}")
        if f.endswith("book.md"):
            raise LangBranchError(f"{branch}: derived file {f} must not be committed")
        n = _size(repo, branch, f)
        if n > bookio.SHARD_THRESHOLD:
            raise LangBranchError(f"{branch}: {f} is {n/1048576:.1f} MB — "
                                  "shard it first")
    # every shard referenced by a manifest must be present
    man = f"content/{lang}/manifest.json"
    if man in files:
        data = json.loads(_read_git_file(repo, branch, man))
        for e in data.get("parts", []):
            p = f"content/{lang}/{e['file']}"
            if p not in files:
                raise LangBranchError(f"{branch}: manifest lists {p}, missing")
    print(f"[lang] {repo.name}: {branch} verified "
          f"({len(files)} file(s), isolated, no derived files, "
          f"under {bookio.SHARD_THRESHOLD//1048576} MB each)")


def cache_dir(repo: Path, lang: str) -> Path:
    return repo / CACHE / lang


def materialize_into(repo: Path, lang: str) -> Path:
    """Copy `lang/<code>` out of its branch into `.langcache/<code>/`.

    Reads straight from git objects: no checkout, no second clone, no
    permanent disk. Returns the cache directory. `bookio.load_book()` calls
    this when a language exists only as a branch — hence the lazy import on
    its side and no import of bookio's internals here.
    """
    repo, lang = Path(repo), str(lang)
    branch = f"lang/{lang}"
    if lang not in lang_branches(repo):          # returns language codes
        raise LangBranchError(f"{repo.name}: no branch {branch}")
    files = branch_files(repo, branch)
    dest = cache_dir(repo, lang)
    dest.mkdir(parents=True, exist_ok=True)
    for f in files:
        if f.startswith(f"content/{lang}/"):
            out = dest / Path(f).relative_to(f"content/{lang}")
        elif f == "lang-manifest.json":
            out = dest / "lang-manifest.json"
        else:
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(_read_git_file(repo, branch, f))
    return dest


def cmd_materialize(repo: Path, lang: str | None, all_: bool) -> int:
    """Copy a language out of its branch into .langcache/ (gitignored)."""
    branches = lang_branches(repo)
    targets = branches if all_ else ([lang] if lang else branches)
    if not targets:
        print(f"[lang] {repo.name}: no lang/* branches")
        return 0
    for l in targets:
        dest = materialize_into(repo, l)
        book = bookio.load_book(repo, l)        # now resolves from the cache
        size = sum(p.stat().st_size for p in dest.rglob("*") if p.is_file())
        print(f"[lang] {repo.name}: materialised {l} -> {CACHE}/{l}/ "
              f"({bookio.counts(book)['chapters']} chapters, "
              f"{size/1048576:.1f} MB)")
    return 0


def cmd_list(repo: Path | None, all_: bool) -> int:
    repos = ([repo] if repo else
             sorted(p for p in BOOKS_ROOT.iterdir() if p.is_dir()))
    for r in repos:
        bs = lang_branches(r)
        if bs:
            print(f"{r.name}: " + ", ".join(f"lang/{b}" for b in bs))
    return 0


def cmd_verify(repo: Path) -> int:
    rc = 0
    for l in lang_branches(repo):
        try:
            _verify(repo, f"lang/{l}", l)
        except LangBranchError as e:
            print(f"[lang] FAIL {e}")
            rc = 1
    return rc


def cmd_status() -> int:
    tot_br = tot_main = 0
    for r in sorted(p for p in BOOKS_ROOT.iterdir() if p.is_dir()):
        bs = lang_branches(r)
        # what is physically in main's tree — NOT available_langs(), which
        # correctly reports branch languages too and would mask a leftover
        c = r / "content"
        in_tree = [p.name for p in c.iterdir() if p.is_dir()] \
            if c.is_dir() else []
        keep = main_langs(r)
        extra_in_main = [l for l in in_tree if l not in keep]
        flag = ""
        if extra_in_main:
            flag = f"  <-- {','.join(extra_in_main)} still in main"
        if bs or extra_in_main:
            print(f"  {r.name:32} source={source_lang(r)}  "
                  f"branches={','.join('lang/'+b for b in bs) or '-'}"
                  f"  main-extra={','.join(extra_in_main) or '-'}{flag}")
        tot_br += len(bs)
        tot_main += len(extra_in_main)
    print(f"\n  language branches: {tot_br} | extra languages still in main: {tot_main}")
    return 0



# --------------------------------------------------------------- self-test

def _mkrepo(td: Path) -> Path:
    """A throwaway git repository with an empty initial commit."""
    repo = td / "book"
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q", "-b", MAIN)
    _git(repo, "-c", "user.name=test", "-c", "user.email=test@test",
         "commit", "--allow-empty", "-q", "-m", "init")
    return repo


def _write_book(repo: Path, lang: str, chapters: int, words: int) -> dict:
    d = repo / "content" / lang
    d.mkdir(parents=True, exist_ok=True)
    book = {
        "schema": "eshia.content/v1", "slug": "test-book", "language": lang,
        "direction": "rtl" if lang in ("ar", "fa", "ur") else "ltr",
        "source_language": "ar", "source_files": ["x.epub"],
        "stats": {}, "chapters": [
            {"id": f"ch-{i+1:03d}", "title": f"chapter {i+1}", "depth": 1,
             "volume": i + 1, "source_ref": "x",
             "blocks": [{"type": "p", "text": "ف" * words}]}
            for i in range(chapters)],
    }
    bookio.save_book(repo, lang, book)
    return book


def cmd_test() -> int:
    """Self-test: run `python3 tools/lang_branch.py test`.

    Covers the three rules that were got wrong at least once during
    development, so they cannot regress silently:
      1. a SOURCE language can never be moved to a lang/* branch
      2. no shard exceeds the 5 MB cap — measured in UTF-8 BYTES, where
         Arabic/Persian is ~2 bytes per character
      3. a branch language reads back through .langcache/ identically
    """
    import shutil
    import tempfile

    passed = failed = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal passed, failed
        if cond:
            passed += 1
            print(f"  PASS  {name}")
        else:
            failed += 1
            print(f"  FAIL  {name}" + (f"  {detail}" if detail else ""))

    print("[test] 1. source language can never be moved to lang/*")
    with tempfile.TemporaryDirectory() as td:
        repo = _mkrepo(Path(td))
        (repo / "book.yml").write_text(
            'slug: test-book\nlanguage: "fa"\nstatus: published\n',
            encoding="utf-8")
        _write_book(repo, "fa", 3, 500)
        moved = []
        for lang in ("fa", "ar", "en"):     # fa = source, ar = foreign, en = reference
            try:
                cmd_create(repo, lang, push=False, keep=False)
                moved.append(lang)
            except LangBranchError as exc:
                print(f"        {lang}: refused -> {exc}")
        check("no source/reference language moved", not moved,
              f"moved {moved}")
        check("content/fa still in main", bookio.has_book(repo, "fa"))
        check("no lang/* branch created", not lang_branches(repo))

    print("[test] 2. sharding cap is 5 MB of UTF-8 bytes")
    with tempfile.TemporaryDirectory() as td:
        repo = _mkrepo(Path(td))
        (repo / "book.yml").write_text(
            "slug: test-book\nlanguage: ar\nstatus: published\n",
            encoding="utf-8")
        check("sharding threshold is 35 MB",
              bookio.SHARD_THRESHOLD == 35 * 1024 * 1024,
              str(bookio.SHARD_THRESHOLD))
        # 1.2M Persian characters = ~2.4 MB of bytes but only 1.2M chars:
        # a character-counting planner would pack three per part and land
        # near 7 MB, straight over the cap. Lower the threshold so a small
        # fixture still reaches the planner; the CAP under test is unchanged.
        saved = bookio.SHARD_THRESHOLD
        bookio.SHARD_THRESHOLD = 6 * 1024 * 1024
        try:
            src = _write_book(repo, "ar", 6, 1_200_000)
        finally:
            bookio.SHARD_THRESHOLD = saved
        parts = sorted((repo / "content/ar/parts").glob("*.json"))
        check("book was sharded", len(parts) > 1, f"{len(parts)} parts")
        if parts:
            sizes = [f.stat().st_size for f in parts]
            check(f"every part <= {bookio.HARD_CAP//1048576} MB "
                  f"(largest {max(sizes)/1048576:.2f} MB)",
                  all(n <= bookio.HARD_CAP for n in sizes),
                  f"max={max(sizes)}")
            raw = parts[0].read_bytes()
            check("parts really are multibyte (bytes > chars)",
                  len(raw) > len(raw.decode("utf-8")))
            check("round-trip after sharding",
                  bookio.load_book(repo, "ar") == src)
            check("single book.json absent",
                  not (repo / "content/ar/book.json").exists())

    print("[test] 3. a branch language reads back through .langcache/")
    with tempfile.TemporaryDirectory() as td:
        repo = _mkrepo(Path(td))
        (repo / "book.yml").write_text(
            "slug: test-book\nlanguage: ar\nstatus: published\n",
            encoding="utf-8")
        _write_book(repo, "ar", 2, 400)
        fr = _write_book(repo, "fr", 5, 400)
        cmd_create(repo, "fr", push=False, keep=False)

        check("lang/fr branch exists", "fr" in lang_branches(repo))
        files = branch_files(repo, "lang/fr")
        check("branch holds only content/fr/ + lang-manifest.json",
              all(f.startswith("content/fr/") or f == "lang-manifest.json"
                  for f in files), str(files[:4]))
        check("no derived book.md in the branch",
              not any(f.endswith("book.md") for f in files))
        check("fr gone from main's working tree",
              not (repo / "content/fr").exists())
        check("ar untouched in main", bookio.has_book(repo, "ar"))

        shutil.rmtree(repo / ".langcache", ignore_errors=True)
        check("cache not present yet", not (repo / ".langcache").exists())
        got = bookio.load_book(repo, "fr")          # materialises on demand
        check("load_book materialised it", (repo / ".langcache/fr").exists())
        check("chapter count matches", len(got["chapters"]) == 5,
              str(len(got["chapters"])))
        check("text identical to the branch", got == fr)
        check("available_langs sees both",
              bookio.available_langs(repo) == ["ar", "fr"],
              str(bookio.available_langs(repo)))

    print(f"\n[test] {passed} passed, {failed} failed")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("create", help="make an orphan lang/<code> branch")
    c.add_argument("--repo", required=True)
    c.add_argument("--lang", required=True)
    c.add_argument("--push", action="store_true")
    c.add_argument("--keep", action="store_true",
                   help="leave the language in main too (preview only)")

    m = sub.add_parser("materialize", help="copy a branch into .langcache/")
    m.add_argument("--repo", required=True)
    m.add_argument("--lang")
    m.add_argument("--all", action="store_true")

    l = sub.add_parser("list")
    l.add_argument("--repo")
    l.add_argument("--all", action="store_true")

    v = sub.add_parser("verify", help="check isolation and size limits")
    v.add_argument("--repo", required=True)

    sub.add_parser("status", help="summary across every repository")
    sub.add_parser("test", help="self-test: source protection, 5 MB cap, "
                                "branch read-back")

    a = ap.parse_args()
    try:
        if a.cmd == "create":
            return cmd_create(Path(a.repo), a.lang, a.push, a.keep)
        if a.cmd == "materialize":
            return cmd_materialize(Path(a.repo), a.lang, a.all)
        if a.cmd == "list":
            return cmd_list(Path(a.repo) if a.repo else None, a.all)
        if a.cmd == "verify":
            return cmd_verify(Path(a.repo))
        if a.cmd == "test":
            return cmd_test()
        return cmd_status()
    except LangBranchError as exc:
        print(f"[lang] ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
