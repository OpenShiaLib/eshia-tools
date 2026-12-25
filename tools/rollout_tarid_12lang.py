#!/usr/bin/env python3
"""Resumable end-to-end 12-language rollout driver for the 16 Tarid books.

Strictly uses `opencode-go/iceman-contributor-free` (strict=True, zero paid
quota, zero fallback models). Keeps `main` limited to `fa` + `en` and stores
the other 10 languages in orphan `lang/*` branches.

Usage:
  python3 tools/rollout_tarid_12lang.py --slugs takalif-al-anam --workers 5
  python3 tools/rollout_tarid_12lang.py --slugs s1 s2 --workers 5
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import aiclient  # noqa: E402
import bookio  # noqa: E402
import translate as T  # noqa: E402

ACCOUNT = "OpenShiaLib"
BOOKS_ROOT = Path("/home/seyal/Eshia-books")
GH_CONFIG_DIR = "/home/seyal/Eshia/.gh"
OPENCODE_CLI = "/home/seyal/.config/ai.opencode.desktop/cli/2.4.4-x64/opencode-cli"
MODEL = "opencode-go/iceman-contributor-free"
SRC_LANG = "fa"
ORPHAN_LANGS = ["ar", "ur", "fr", "es", "pt", "ru", "zh", "hi", "ja", "id"]
ALL_TARGETS = ["en"] + ORPHAN_LANGS
ALL_LANGS = [SRC_LANG] + ALL_TARGETS
PROGRESS_DIR = Path(
    "/home/seyal/.gemini/antigravity/brain/dc3bb888-c94b-4e3a-aeec-a4b285986739/scratch/tarid_12lang_progress"
)
AR_SCRIPT_RE = re.compile(r"[\u0600-\u06FF]")


def gh_env() -> dict[str, str]:
    e = dict(os.environ)
    e["GH_CONFIG_DIR"] = GH_CONFIG_DIR
    return e


def log(msg: str) -> None:
    ts = time.strftime("%H:%M:%S", time.gmtime())
    print(f"[{ts}] {msg}", flush=True)


def run_cmd(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    check: bool = True,
    capture: bool = False,
) -> subprocess.CompletedProcess:
    p = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        text=True,
        capture_output=capture,
    )
    if check and p.returncode != 0:
        detail = ""
        if capture:
            detail = ((p.stderr or "") + "\n" + (p.stdout or ""))[-600:]
        raise RuntimeError(f"Command failed (rc={p.returncode}): {' '.join(cmd)}\n{detail}")
    return p


def warm_and_ping_model() -> None:
    log(f"Warming OpenCode CLI and pinging {MODEL} ...")
    subprocess.run(
        [OPENCODE_CLI, "models"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    provider, mid = MODEL.split("/", 1)
    for attempt in range(1, 4):
        try:
            resp = aiclient.generate(
                "Reply with only the single word: OK",
                model=(provider, mid),
                retries=2,
                strict=True,
            )
            log(f"Model ping OK (attempt {attempt}): {resp.text.strip()[:40]!r} via {resp.model}")
            return
        except Exception as exc:
            log(f"Model ping attempt {attempt} failed: {exc}")
            time.sleep(5)
    raise RuntimeError(f"Model {MODEL} unavailable after 3 pings — refusing fallback")


def lang_branch_exists(repo: Path, lang: str) -> bool:
    p = run_cmd(
        ["git", "-C", str(repo), "show-ref", "--verify", f"refs/heads/lang/{lang}"],
        check=False,
        capture=True,
    )
    return p.returncode == 0


def count_untranslated_and_failed(repo: Path, lang: str) -> tuple[int, int]:
    """Return (untranslated_blocks, total_blocks) from content/<lang>/book.json."""
    bj = repo / "content" / lang / "book.json"
    if not bj.exists():
        return (999999, 0)
    data = json.loads(bj.read_text(encoding="utf-8"))
    untr = 0
    tot = 0
    for ch in data.get("chapters", []):
        for b in ch.get("blocks", []):
            if b.get("type") in ("p", "h"):
                tot += 1
                if b.get("_untranslated"):
                    untr += 1
    return (untr, tot)


def audit_translation(repo: Path, lang: str, *, from_branch: bool = False) -> dict:
    src = bookio.load_book(repo, SRC_LANG)
    if from_branch:
        raw = run_cmd(
            ["git", "-C", str(repo), "show", f"lang/{lang}:content/{lang}/book.json"],
            capture=True,
        ).stdout
        tgt = json.loads(raw)
    else:
        tgt = json.loads((repo / "content" / lang / "book.json").read_text(encoding="utf-8"))

    probs = T.verify_alignment(src, tgt)
    untr = 0
    blocks = 0
    empty_titles = []
    fn_src = 0
    fn_tgt = 0
    ar_leaks = []

    src_title = (src.get("title") or "").strip()
    tgt_title = (tgt.get("title") or "").strip()
    title_bad = not tgt_title or (lang not in ("fa", "ar", "ur") and tgt_title == src_title)

    for sc, tc in zip(src.get("chapters", []), tgt.get("chapters", [])):
        tt = (tc.get("title") or "").strip()
        if not tt:
            empty_titles.append(tc.get("id"))
        elif lang not in ("fa", "ar", "ur") and len(AR_SCRIPT_RE.findall(tt)) >= 2:
            ar_leaks.append(f"{tc.get('id')}:TITLE:{tt[:40]}")
        for bi, (sb, tb) in enumerate(zip(sc.get("blocks", []), tc.get("blocks", []))):
            if sb.get("type") not in ("p", "h"):
                continue
            blocks += 1
            if tb.get("_untranslated"):
                untr += 1
            fn_src += len(sb.get("footnotes") or [])
            fn_tgt += len(tb.get("footnotes") or [])
            if lang not in ("fa", "ar", "ur"):
                txt = tb.get("text") or ""
                if len(AR_SCRIPT_RE.findall(txt)) >= 5:
                    ar_leaks.append(f"{tc.get('id')}:b{bi}")

    return {
        "lang": lang,
        "title": tgt_title,
        "title_bad": title_bad,
        "chapters": len(tgt.get("chapters", [])),
        "blocks": blocks,
        "align_errors": len(probs),
        "align_sample": probs[:5],
        "untranslated": untr,
        "empty_titles": empty_titles[:5],
        "fn_src": fn_src,
        "fn_tgt": fn_tgt,
        "ar_leak_count": len(ar_leaks),
        "ar_leak_sample": ar_leaks[:5],
    }


def is_qa_passing(qa: dict) -> bool:
    return (
        qa["align_errors"] == 0
        and qa["untranslated"] == 0
        and not qa["title_bad"]
        and not qa["empty_titles"]
        and qa["fn_src"] == qa["fn_tgt"]
    )


def translate_one_lang(repo: Path, slug: str, lang: str, workers: int) -> dict:
    # Resume check
    if lang == "en":
        if (repo / "content" / "en" / "book.json").exists():
            qa = audit_translation(repo, "en", from_branch=False)
            if is_qa_passing(qa):
                log(f"[{slug}/en] already present and QA PASS — skipping translation")
                return qa
    elif lang_branch_exists(repo, lang):
        qa = audit_translation(repo, lang, from_branch=True)
        if is_qa_passing(qa):
            log(f"[{slug}/{lang}] branch lang/{lang} already exists and QA PASS — skipping")
            return qa

    schedules = [
        (4000, workers, 4),
        (2000, min(workers, 4), 4),
        (1200, min(workers, 2), 4),
        (800, 1, 4),
        (600, 1, 4),
    ]
    for step_idx, (batch_chars, w, retries) in enumerate(schedules):
        cmd = [
            sys.executable,
            "-u",
            str(HERE / "translate.py"),
            "--repo",
            str(repo),
            "--lang",
            lang,
            "--model",
            MODEL,
            "--batch-chars",
            str(batch_chars),
            "--workers",
            str(w),
            "--retries",
            str(retries),
        ]
        log(f"[{slug}/{lang}] translate pass {step_idx+1}: batch={batch_chars} workers={w}")
        p = run_cmd(cmd, check=False)
        untr, tot = count_untranslated_and_failed(repo, lang)
        log(f"[{slug}/{lang}] pass {step_idx+1} rc={p.returncode} untranslated={untr}/{tot}")
        if p.returncode == 0 and untr == 0 and tot > 0:
            break
        time.sleep(3)

    untr, tot = count_untranslated_and_failed(repo, lang)
    if untr > 0 or tot == 0:
        raise RuntimeError(
            f"[{slug}/{lang}] failed to reach 0 untranslated after 5 passes (untr={untr}/{tot})"
        )

    # Redo QA-flagged segments once cleanly with iceman
    log(f"[{slug}/{lang}] running --redo-flags")
    run_cmd(
        [
            sys.executable,
            "-u",
            str(HERE / "translate.py"),
            "--repo",
            str(repo),
            "--lang",
            lang,
            "--model",
            MODEL,
            "--batch-chars",
            "2500",
            "--workers",
            str(min(workers, 4)),
            "--retries",
            "3",
            "--redo-flags",
        ],
        check=False,
    )
    # If redo-flags temporarily left anything untranslated, run one cleanup pass
    untr, tot = count_untranslated_and_failed(repo, lang)
    if untr > 0:
        log(f"[{slug}/{lang}] cleanup pass after redo-flags (untr={untr})")
        run_cmd(
            [
                sys.executable,
                "-u",
                str(HERE / "translate.py"),
                "--repo",
                str(repo),
                "--lang",
                lang,
                "--model",
                MODEL,
                "--batch-chars",
                "1200",
                "--workers",
                "2",
                "--retries",
                "4",
            ],
            check=True,
        )

    qa = audit_translation(repo, lang, from_branch=False)
    if not is_qa_passing(qa):
        # One last targeted attempt for book/chapter titles or leftover issues
        if qa["title_bad"] or qa["empty_titles"]:
            log(f"[{slug}/{lang}] title issue detected ({qa['title']!r}), re-running --redo-flags")
            run_cmd(
                [
                    sys.executable,
                    "-u",
                    str(HERE / "translate.py"),
                    "--repo",
                    str(repo),
                    "--lang",
                    lang,
                    "--model",
                    MODEL,
                    "--batch-chars",
                    "1200",
                    "--workers",
                    "2",
                    "--retries",
                    "4",
                    "--redo-flags",
                ],
                check=False,
            )
            qa = audit_translation(repo, lang, from_branch=False)
    if not is_qa_passing(qa):
        raise RuntimeError(f"[{slug}/{lang}] QA FAILED: {json.dumps(qa, ensure_ascii=False)}")
    log(
        f"[{slug}/{lang}] QA PASS: ch={qa['chapters']} blk={qa['blocks']} "
        f"fn={qa['fn_tgt']}/{qa['fn_src']} ar_leaks={qa['ar_leak_count']} title={qa['title'][:45]!r}"
    )
    return qa


def commit_en_if_dirty(repo: Path, slug: str) -> None:
    st = run_cmd(["git", "-C", str(repo), "status", "--short", "content/en"], capture=True).stdout.strip()
    if not st:
        return
    run_cmd(["git", "-C", str(repo), "add", "content/en"])
    run_cmd(
        [
            "git",
            "-C",
            str(repo),
            "-c", "user.name=OpenShiaLib",
            "-c", "user.email=365240642+OpenShiaLib@users.noreply.github.com",
            "commit",
            "-m",
            "Add English translation (iceman-contributor-free) [skip ci]",
        ],
        capture=True,
    )
    log(f"[{slug}] committed content/en on main")


def validate_epub_and_pdf(repo: Path, slug: str, lang: str) -> tuple[int, int]:
    ep = repo / "epub" / f"{slug}-{lang}-1.0.0.epub"
    pf = repo / "pdf" / f"{slug}-{lang}.pdf"
    if not ep.exists() or ep.stat().st_size < 1024:
        raise RuntimeError(f"[{slug}/{lang}] missing or tiny EPUB: {ep}")
    with zipfile.ZipFile(ep) as z:
        old_hits = []
        new_hits = 0
        for n in z.namelist():
            if not n.endswith((".opf", ".xhtml", ".xml", ".ncx")):
                continue
            t = z.read(n).decode("utf-8", errors="ignore")
            if "\u0642\u0631\u06cc\u0645" in t or "\u0642\u0631\u064a\u0645" in t or "\u063a\u0631\u06cc\u0645" in t or "\u063a\u0631\u064a\u0645" in t:
                old_hits.append(n)
            new_hits += t.count("طرید")
        if old_hits or new_hits == 0:
            raise RuntimeError(f"[{slug}/{lang}] EPUB طرید check failed: old={old_hits} new={new_hits}")

    if not pf.exists() or pf.stat().st_size < 5000:
        raise RuntimeError(f"[{slug}/{lang}] missing or tiny PDF: {pf}")
    fonts_out = run_cmd(["pdffonts", str(pf)], capture=True).stdout.splitlines()
    font_rows = [ln for ln in fonts_out[2:] if ln.strip()]
    if len(font_rows) < 2:
        raise RuntimeError(f"[{slug}/{lang}] PDF has <2 fonts ({len(font_rows)}): {pf}")
    info = run_cmd(["pdfinfo", str(pf)], capture=True).stdout
    pages = int([ln.split(":", 1)[1].strip() for ln in info.splitlines() if ln.startswith("Pages:")][0])
    return (ep.stat().st_size, pages)


def verify_live_site(slug: str, expected_ch: int) -> list[dict]:
    base = f"https://openshialib.github.io/{slug}"
    results = []
    for l in ALL_LANGS:
        url = f"{base}/{l}/"
        last_err = None
        html = ""
        code = 0
        for attempt in range(1, 5):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=25) as resp:
                    code = resp.status
                    html = resp.read().decode("utf-8", errors="ignore")
                break
            except Exception as exc:
                last_err = exc
                time.sleep(3)
        if code != 200:
            raise RuntimeError(f"[{slug}/{l}] live HTTP={code} err={last_err}")
        found = set(re.findall(r"(?:\./|/" + l + r"/)(\d{3}-ch-\d{3})", html))
        if len(found) != expected_ch:
            found = set(re.findall(r"(\d{3}-ch-\d{3})", html))
        stub = any(
            k in html.lower()
            for k in ("not translated yet", "هنوز ترجمه نشده", "لم يُترجم بعد", "ещё не переведён")
        )
        dl_ok = f"{slug}-{l}.epub" in html and f"{slug}-{l}.pdf" in html
        sw = sum(1 for x in ALL_LANGS if f"/{slug}/{x}/" in html)
        if stub or not dl_ok or sw != 12 or len(found) != expected_ch:
            raise RuntimeError(
                f"[{slug}/{l}] live check failed: toc={len(found)}/{expected_ch} stub={stub} dl={dl_ok} sw={sw}"
            )
        results.append({"lang": l, "http": code, "toc": len(found), "sw": sw, "dl": dl_ok})
    return results


def process_book(slug: str, workers: int, *, translate_only: bool = False) -> dict:
    PROGRESS_DIR.mkdir(parents=True, exist_ok=True)
    report_path = PROGRESS_DIR / f"{slug}.json"
    if report_path.exists():
        prev = json.loads(report_path.read_text(encoding="utf-8"))
        if prev.get("done"):
            log(f"[{slug}] already marked DONE in progress report — skipping")
            return prev

    repo = BOOKS_ROOT / slug
    t0 = time.time()
    log(f"================ START {slug} ================")

    # Ensure source verify passes cleanly (ignore stale epub/pdf warning)
    got_fp = bookio.fingerprint(repo, SRC_LANG)
    want_fp = bookio.book_yml_value(repo, "canonical_fingerprint")
    if got_fp != want_fp:
        raise RuntimeError(f"[{slug}] fingerprint mismatch: {got_fp} != {want_fp}")
    src_book = bookio.load_book(repo, SRC_LANG)
    expected_ch = len(src_book["chapters"])

    qa_results: dict[str, dict] = {}

    # 1. Translate en first and commit on main
    qa_results["en"] = translate_one_lang(repo, slug, "en", workers)
    commit_en_if_dirty(repo, slug)

    # 2. Translate 10 orphan languages and isolate immediately (no push yet)
    for lang in ORPHAN_LANGS:
        qa_results[lang] = translate_one_lang(repo, slug, lang, workers)
        if (repo / "content" / lang).exists():
            # Verify no unrelated dirty files before lang_branch.py calls git add -A
            dirty = run_cmd(["git", "-C", str(repo), "status", "--short"], capture=True).stdout.splitlines()
            foreign = [ln for ln in dirty if f"content/{lang}" not in ln]
            if foreign:
                raise RuntimeError(f"[{slug}/{lang}] foreign dirty files before lang_branch: {foreign}")
            run_cmd(
                [sys.executable, str(HERE / "lang_branch.py"), "create", "--repo", str(repo), "--lang", lang]
            )
            log(f"[{slug}/{lang}] isolated into orphan branch lang/{lang}")

    # 3. Verify all 10 orphan branches + content/ only has fa + en
    run_cmd([sys.executable, str(HERE / "lang_branch.py"), "verify", "--repo", str(repo)])
    on_disk = sorted(p.name for p in (repo / "content").iterdir() if p.is_dir())
    if on_disk != ["en", "fa"]:
        raise RuntimeError(f"[{slug}] unexpected content/ dirs on main: {on_disk}")
    log(f"[{slug}] verified 10/10 orphan branches; content/={on_disk}")

    if translate_only:
        elapsed = round(time.time() - t0, 1)
        log(f"================ TRANSLATE-ONLY DONE {slug} in {elapsed}s ================")
        return {"slug": slug, "translate_only": True, "elapsed_s": elapsed, "qa": qa_results}

    # 4. Build & validate all 12 EPUBs & 12 PDFs (clear stale .langcache first!)
    shutil.rmtree(repo / ".langcache", ignore_errors=True)
    exports: dict[str, dict] = {}
    for l in ALL_LANGS:
        log(f"[{slug}/{l}] building EPUB + PDF")
        run_cmd([sys.executable, str(HERE / "build_epub.py"), "--repo", str(repo), "--lang", l], capture=True)
        run_cmd([sys.executable, str(HERE / "build_pdf.py"), "--repo", str(repo), "--lang", l], capture=True)
        ep_bytes, pdf_pages = validate_epub_and_pdf(repo, slug, l)
        exports[l] = {"epub_kb": ep_bytes // 1024, "pdf_pages": pdf_pages}
    log(f"[{slug}] built & validated 12/12 EPUBs + 12/12 PDFs")

    # 5. Update book.yml, README.md, and 12-language Starlight site
    yml_path = repo / "book.yml"
    yml_txt = yml_path.read_text(encoding="utf-8")
    yml_txt = re.sub(r"translations:\s*planned", "translations: published", yml_txt)
    yml_path.write_text(yml_txt, encoding="utf-8")

    run_cmd([sys.executable, str(HERE / "build_readme.py"), "--repo", str(repo)])
    shutil.rmtree(repo / "site" / "src" / "content" / "docs", ignore_errors=True)
    run_cmd(
        [sys.executable, str(HERE / "build_site.py"), "--repo", str(repo), "--engine", "starlight"],
        capture=True,
    )
    dist = repo / "site" / "dist"
    htmls = list(dist.rglob("*.html"))
    stubs = []
    for p in htmls:
        t = p.read_text(encoding="utf-8", errors="ignore").lower()
        if "not translated yet" in t or "هنوز ترجمه نشده" in t or "لم يُترجم بعد" in t:
            stubs.append(str(p.relative_to(dist)))
    if stubs:
        raise RuntimeError(f"[{slug}] Starlight stubs detected: {stubs[:5]}")
    locales_on_disk = sorted(
        p.name for p in (repo / "site" / "src" / "content" / "docs").iterdir() if p.is_dir()
    )
    if locales_on_disk != sorted(ALL_LANGS):
        raise RuntimeError(f"[{slug}] Starlight locales mismatch: {locales_on_disk}")
    log(f"[{slug}] Starlight built: {len(htmls)} pages, 12 locales, 0 stubs")

    # 6. Push 10 orphan branches + main + upload 24/24 release assets
    branch_refs = [f"lang/{l}" for l in ORPHAN_LANGS]
    run_cmd(["git", "-C", str(repo), "push", "--force", "origin", *branch_refs])
    log(f"[{slug}] pushed 10 orphan branches")

    run_cmd(["git", "-C", str(repo), "add", "book.yml", "README.md", "site"])
    staged = run_cmd(["git", "-C", str(repo), "diff", "--cached", "--name-only"], capture=True).stdout.splitlines()
    bad_staged = [f for f in staged if re.match(r"^(pdf/|epub/|site/node_modules/|site/dist/)", f)]
    if bad_staged:
        raise RuntimeError(f"[{slug}] forbidden files staged: {bad_staged[:5]}")
    run_cmd(
        [
            "git", "-C", str(repo),
            "-c", "user.name=OpenShiaLib",
            "-c", "user.email=365240642+OpenShiaLib@users.noreply.github.com",
            "commit", "-m", "Publish 12-language translations and Starlight site",
        ],
        capture=True,
    )
    run_cmd(["git", "-C", str(repo), "push", "origin", "main"])
    head_sha = run_cmd(["git", "-C", str(repo), "rev-parse", "HEAD"], capture=True).stdout.strip()
    log(f"[{slug}] pushed main @ {head_sha[:7]}")

    with tempfile.TemporaryDirectory(prefix=f"{slug}_rel_") as td:
        stage = Path(td)
        for l in ALL_LANGS:
            shutil.copy2(repo / "epub" / f"{slug}-{l}-1.0.0.epub", stage / f"{slug}-{l}.epub")
            shutil.copy2(repo / "pdf" / f"{slug}-{l}.pdf", stage / f"{slug}-{l}.pdf")
        files = sorted(str(p) for p in stage.iterdir())
        assert len(files) == 24
        for attempt in range(1, 4):
            p = run_cmd(
                ["gh", "release", "upload", "latest-exports", *files, "--clobber", "-R", f"{ACCOUNT}/{slug}"],
                env=gh_env(),
                check=False,
                capture=True,
            )
            if p.returncode == 0:
                break
            log(f"[{slug}] release upload attempt {attempt} failed, retrying: {p.stderr[-200:]}")
            time.sleep(5)
        else:
            raise RuntimeError(f"[{slug}] release upload failed after 3 attempts")

        out = run_cmd(
            ["gh", "release", "view", "latest-exports", "-R", f"{ACCOUNT}/{slug}", "--json", "assets"],
            env=gh_env(),
            capture=True,
        ).stdout
        remote = {a["name"]: a["size"] for a in json.loads(out)["assets"]}
        local = {p.name: p.stat().st_size for p in sorted(stage.iterdir())}
        bad = [(k, v, remote.get(k)) for k, v in local.items() if remote.get(k) != v]
        if len(remote) != 24 or bad:
            raise RuntimeError(f"[{slug}] release byte mismatch: count={len(remote)} bad={bad}")
    log(f"[{slug}] latest-exports verified 24/24 byte match")

    # 7. Wait for deploy-pages.yml on head_sha & verify 12/12 live URLs
    run_id = None
    for _ in range(12):
        time.sleep(5)
        out = run_cmd(
            [
                "gh",
                "run",
                "list",
                "-R",
                f"{ACCOUNT}/{slug}",
                "--workflow",
                "deploy-pages.yml",
                "--limit",
                "5",
                "--json",
                "databaseId,headSha,status,conclusion",
            ],
            env=gh_env(),
            capture=True,
        ).stdout
        for r in json.loads(out):
            if r["headSha"] == head_sha:
                run_id = r["databaseId"]
                break
        if run_id:
            break
    if not run_id:
        raise RuntimeError(f"[{slug}] could not find deploy-pages.yml run for {head_sha[:7]}")
    log(f"[{slug}] watching deploy-pages.yml run_id={run_id}")
    run_cmd(
        ["gh", "run", "watch", str(run_id), "-R", f"{ACCOUNT}/{slug}", "--exit-status"],
        env=gh_env(),
        capture=True,
    )
    time.sleep(4)
    live = verify_live_site(slug, expected_ch)
    log(f"[{slug}] live site verified 12/12 HTTP 200, TOC={expected_ch}/{expected_ch}, 0 stubs")

    elapsed = round(time.time() - t0, 1)
    report = {
        "slug": slug,
        "done": True,
        "model": MODEL,
        "head_sha": head_sha[:7],
        "deploy_run_id": run_id,
        "expected_chapters": expected_ch,
        "elapsed_s": elapsed,
        "site_pages": len(htmls),
        "qa": qa_results,
        "exports": exports,
        "live_count": len(live),
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log(f"================ DONE {slug} in {elapsed}s ================")
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--slugs", nargs="+", required=True)
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--skip-ping", action="store_true")
    ap.add_argument("--translate-only", action="store_true")
    args = ap.parse_args()

    if not args.skip_ping:
        warm_and_ping_model()

    for slug in args.slugs:
        process_book(slug, args.workers, translate_only=args.translate_only)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
