#!/usr/bin/env python3
"""Phased rollout of the contenthr / footnote / reflow fixes.

Three phases (AGENTS.md rule 13: multi-volume books never get a single-file
PDF — they rebuild their per-volume ZIP through build_volumes.py):

  phase 1  single-volume books (all non-multi-volume, excluding al-tawhid and
           masar-al-shia): extract -> preprocess -> reflow -> qa -> pdf +
           epub + site -> publish latest-exports -> commit + push
  phase 2  al-tawhid, masar-al-shia: same on ar, with an alignment check
           against content/en/ (misaligned en is moved to .stale and flagged)
  phase 3  multi-volume books: extract -> preprocess -> reflow -> qa -> site
           -> build_volumes --force (rebuild + upload ZIP) -> commit + push

Progress is stored per book and per step in <org>/.contenthr_rollout.json so
a restarted server can resume mid-book without redoing finished steps.

  python3 tools/rollout_contenthr_fix.py --phase 1 --dry-run
  python3 tools/rollout_contenthr_fix.py --phase 1 --only al-luhuf
  python3 tools/rollout_contenthr_fix.py --phase 1
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import time

ORG = pathlib.Path("/home/seyal/Eshia")
BOOKS = pathlib.Path("/home/seyal/Eshia-books")
TOOLS = ORG / "tools"
STATE = ORG / ".contenthr_rollout.json"
LOG = pathlib.Path("/tmp/opencode/contenthr_rollout.log")

PHASE1 = [
    "abaqat-al-anvar", "al-ihtijaj", "al-irshad", "al-luhuf", "al-mazar",
    "al-muqni", "al-sahifa-al-sajjadiya", "al-udda-fi-usul-al-fiqh",
    "amali-al-tusi", "ayn-al-hayat", "hayat-al-qulub",
    "hikmat-shahadat-sayyid-al-shuhada", "jalal-al-uyun-18747",
    "jam-al-saadat", "kamal-al-din", "kashf-al-ghumma", "maqasid-ali",
    "mikyal-al-makarim", "misbah-al-mutahajjad", "mishkat-al-anwar",
    "quran-karim", "shabhaye-pishavar", "tawhid-mufazzal", "tohf-al-aqul",
]
PHASE2 = ["al-tawhid", "masar-al-shia"]
PHASE3 = [
    "man-la-yahduruh-al-faqih", "al-kafi", "khatimat-al-mustadrik",
    "al-ghadir", "tafsir-ahl-al-bayt", "mustadrik-al-wasail",
    "wasail-al-shia", "bahar-al-anvar",
]
PHASES = {1: PHASE1, 2: PHASE2, 3: PHASE3}


def load_state() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {}


def save_state(state: dict) -> None:
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2),
                     encoding="utf-8")


def run(cmd: list[str], timeout: int = 7200, env: dict | None = None
        ) -> tuple[bool, str]:
    e = dict(os.environ)
    if env:
        e.update(env)
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, env=e)
        out = (p.stdout or "") + (p.stderr or "")
        return p.returncode == 0, out
    except subprocess.TimeoutExpired as exc:
        return False, f"timeout after {exc.timeout}s"


def run_tool(name: str, args: list[str], timeout: int = 7200,
             env: dict | None = None) -> tuple[bool, str]:
    t0 = time.time()
    ok, out = run([sys.executable, str(TOOLS / name), *args],
                  timeout=timeout, env=env)
    return ok, f"[{name}] {time.time()-t0:.0f}s rc={0 if ok else 1}\n{out.strip()}"


def git(repo: pathlib.Path, args: list[str], timeout: int = 900
        ) -> tuple[bool, str]:
    return run(["git", "-C", str(repo), *args], timeout=timeout)


def source_lang(repo: pathlib.Path) -> str:
    try:
        sys.path.insert(0, str(TOOLS))
        import lang_branch
        return lang_branch.source_lang(repo)
    except Exception:                                     # noqa: BLE001
        yml = (repo / "book.yml").read_text(encoding="utf-8")
        m = re.search(r"^\s*(?:language|lang):\s*(\S+)", yml, re.M)
        return (m.group(1).strip("\"'") if m else "ar")


def qa_stats(qa_out: str) -> dict:
    stats = {}
    m = re.search(r"chapters=(\d+)\s+blocks=(\d+)\s+loss=([\d.]+)%\s+footnotes=(\S+)",
                  qa_out)
    if m:
        stats.update(chapters=int(m.group(1)), blocks=int(m.group(2)),
                     loss=m.group(3) + "%", footnotes=m.group(4))
    stats["blocking"] = "none" if "blocking: none" in qa_out else "BLOCKING"
    return stats


def pdf_stats(repo: pathlib.Path, lang: str) -> dict:
    slug = repo.name
    pdf = repo / "pdf" / f"{slug}-{lang}.pdf"
    ctx = repo / "pdf" / f"{slug}-{lang}.ctx"
    log = repo / "pdf" / f"{slug}-{lang}.log"
    out: dict = {}
    if pdf.exists():
        ok, txt = run(["pdfinfo", str(pdf)], timeout=120)
        m = re.search(r"Pages:\s*(\d+)", txt)
        out["pdf_pages"] = int(m.group(1)) if m else None
        out["pdf_mb"] = round(pdf.stat().st_size / 1048576, 1)
    if log.exists():
        txt = log.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"pdf annotations:\s*(\d+)\s+links", txt)
        if m:
            out["links"] = int(m.group(1))
    if ctx.exists():
        c = ctx.read_text(encoding="utf-8", errors="replace")
        out["hr_marks"] = c.count("dontleavehmode{٭}")
        out["body_markers"] = len(re.findall(r"\\reference\[fnref:\d+\]", c))
        out["backlinks"] = len(re.findall(r"\\goto\{[^}]*\}\[fnref:", c))
    return out


def build_site(repo: pathlib.Path, timeout: int = 3600) -> tuple[bool, str]:
    engine = "starlight"
    eng_file = repo / "site" / ".engine"
    if eng_file.exists():
        engine = eng_file.read_text().strip() or engine
    return run_tool("build_site.py",
                    ["--repo", str(repo), "--engine", engine,
                     "--skip-install"], timeout=timeout)


def publish(repo: pathlib.Path, lang: str) -> tuple[bool, str]:
    logs = []
    # Network here drops DNS and stalls large uploads; gh often needs several
    # tries before both assets land (HTTP 408 / dial timeout).
    for attempt in range(1, 13):
        ok, out = run_tool("publish_exports.py",
                           ["--repo", str(repo), "--lang", lang],
                           timeout=1800, env={"GH_CONFIG_DIR": str(ORG / ".gh")})
        logs.append(f"-- attempt {attempt}\n{out}")
        if ok and "failed=0" in out:
            return True, "\n".join(logs[-12000:])
        time.sleep(15)
    return False, "\n".join(logs[-12000:])


def commit_push(repo: pathlib.Path, msg: str) -> tuple[bool, str]:
    logs = []
    ok, out = git(repo, ["add", "-A"])
    logs.append(out)
    ok2, st = git(repo, ["status", "--porcelain"])
    if st.strip():
        ok, out = git(repo, [
            "-c", "user.name=OpenShiaLib",
            "-c", "user.email=365240642+OpenShiaLib@users.noreply.github.com",
            "commit", "-q", "-m", msg])
        logs.append(out)
        if not ok:
            return False, "\n".join(logs)
    for attempt in range(1, 13):
        ok, out = git(repo, ["push", "-q"], timeout=1800)
        logs.append(out)
        if ok:
            return True, "\n".join(logs[-12000:])
        time.sleep(15)
    return False, "\n".join(logs[-12000:])


def alignment_check(repo: pathlib.Path, lang: str) -> dict:
    """Compare content/en against the freshly rebuilt source language."""
    sys.path.insert(0, str(TOOLS))
    import bookio
    import translate
    en_dir = repo / "content" / "en"
    en_book = en_dir / "book.json"
    result = {"en_present": en_book.exists(), "misaligned": False,
              "problems": []}
    if not en_book.exists():
        stale = sorted(p.name for p in en_dir.glob("*")) if en_dir.exists() else []
        result["note"] = "no active en/book.json (already stale)"
        result["en_files"] = stale
        return result
    try:
        src = bookio.load_book(repo, lang)
        tgt = bookio.load_book(repo, "en")
        probs = translate.verify_alignment(src, tgt)
    except Exception as exc:                              # noqa: BLE001
        probs = [f"{type(exc).__name__}: {exc}"]
    if probs:
        result["misaligned"] = True
        result["problems"] = probs[:8]
        result["problem_count"] = len(probs)
        # Flag explicitly: archive the active English files as .stale so a
        # bilingual build cannot ship mispaired text (AGENTS.md dual-layer).
        moved = []
        for p in sorted(en_dir.iterdir()):
            if p.is_file() and p.name.endswith(".stale"):
                continue
            if p.name.startswith("."):
                continue
            dest = p.with_name(p.name + ".stale")
            if dest.exists():
                dest.unlink()
            p.rename(dest)
            moved.append(f"{p.name} -> {dest.name}")
        result["moved_to_stale"] = moved
        # git does not track .stale: untrack the originals, leave them ignored
        tracked = git(repo, ["ls-files", "content/en"])[1].splitlines()
        for rel in tracked:
            if rel.strip():
                git(repo, ["rm", "--cached", "-q", rel.strip()])
        # update the stale note in the fresh source book's metadata? No text
        # is touched; the .stale suffix is the ledger.
    return result


def process(slug: str, phase: int, state: dict, log) -> dict:
    repo = BOOKS / slug
    lang = source_lang(repo)
    rec = state.setdefault(slug, {"phase": phase, "steps": [],
                                  "summary": {}, "status": "pending"})
    if rec.get("phase") != phase:
        rec = {"phase": phase, "steps": [], "summary": {},
               "status": "pending"}
        state[slug] = rec
    steps = rec["steps"]

    def step(name: str, fn, timeout_ok=True):
        if name in steps:
            return None
        t0 = time.time()
        try:
            ok, out = fn()
        except Exception as exc:                          # noqa: BLE001
            ok, out = False, f"{type(exc).__name__}: {exc}"
        dt = time.time() - t0
        log.write(f"\n--- {slug} [{name}] {'OK' if ok else 'FAIL'} ({dt:.0f}s)\n")
        log.write(out[-6000:] + "\n")
        log.flush()
        print(f"    [{slug}] {name}: {'ok' if ok else 'FAIL'} "
              f"({dt:.0f}s)", flush=True)
        if not ok:
            rec["status"] = f"failed:{name}"
            save_state(state)
            return out
        steps.append(name)
        save_state(state)
        return None

    # 1. extract
    err = step("extract", lambda: run_tool(
        "extract_epub.py", ["--repo", str(repo), "--lang", lang]))
    if err:
        return rec

    # nahj-style dictionary only if one already exists (never invent one)
    dicts = list((repo / "content").glob("*/clarify.dict.json"))
    if dicts:
        d_lang = dicts[0].parent.name
        err = step("clarify", lambda: run_tool(
            "clarify_refs.py", ["apply", "--repo", str(repo),
                                "--lang", d_lang]))
        if err:
            return rec

    # 2. preprocess
    err = step("preprocess", lambda: run_tool(
        "preprocess.py", ["--repo", str(repo), "--lang", lang], timeout=5400))
    if err:
        return rec

    # 3. reflow
    err = step("reflow", lambda: run_tool(
        "reflow.py", ["--repo", str(repo), "--lang", lang], timeout=3600))
    if err:
        return rec

    # 4. QA — must be 0 blocking; otherwise roll content back
    def qa():
        ok, out = run_tool("qa_source.py",
                           ["--repo", str(repo), "--lang", lang], timeout=3600)
        if not ok:
            return False, out
        st = qa_stats(out)
        rec["summary"].update(st)
        save_state(state)
        if st.get("blocking") != "none":
            git(repo, ["checkout", "--", "content/"])
            return False, "BLOCKING — rolled back content/\n" + out
        return True, out
    err = step("qa", qa)
    if err:
        return rec

    # 5. English alignment gate (phase 2) — run BEFORE building the site so
    # misaligned en files are already archived out of content/ and do not
    # leak into generated docs or the bilingual site.
    if phase == 2 and "alignment" not in rec:
        align = alignment_check(repo, lang)
        rec["alignment"] = align
        save_state(state)

    # 6 + 7. exports and site
    if phase in (1, 2):
        err = step("build_pdf", lambda: run_tool(
            "build_pdf.py", ["--repo", str(repo), "--lang", lang],
            timeout=10800))
        if err:
            return rec
        err = step("build_epub", lambda: run_tool(
            "build_epub.py", ["--repo", str(repo), "--lang", lang],
            timeout=1800))
        if err:
            return rec
    else:
        # multi-volume: build_volumes.py rebuilds per-volume EPUB+PDF and the
        # ZIP — never a single-file PDF (AGENTS.md rule 13). Build and upload
        # are separate resumable steps so a flaky network cannot force hours
        # of volume typesetting to be repeated.
        err = step("build_volumes", lambda: run_tool(
            "build_volumes.py", ["--repo", str(repo), "--force",
                                 "--no-upload"], timeout=43200))
        if err:
            return rec
        zip_path = repo / "release" / f"{slug}-{lang}-volumes.zip"
        if zip_path.exists():
            import zipfile
            with zipfile.ZipFile(zip_path) as z:
                names = z.namelist()
            rec["summary"].update(
                volumes=sum(1 for n in names if n.endswith(".epub")),
                zip_pdfs=sum(1 for n in names if n.endswith(".pdf")),
                zip_mb=round(zip_path.stat().st_size / 1048576, 1))
            save_state(state)
        err = step("upload_volumes", lambda: run_tool(
            "build_volumes.py", ["--repo", str(repo), "--upload-only"],
            timeout=86400, env={"GH_CONFIG_DIR": str(ORG / ".gh")}))
        if err:
            return rec

    err = step("build_site", lambda: build_site(repo))
    if err:
        return rec

    if phase in (1, 2):
        # summary before upload
        rec["summary"].update(pdf_stats(repo, lang))
        save_state(state)
        if rec["summary"].get("hr_marks") not in (0, None):
            rec["status"] = "warn:hr_marks"
        err = step("publish", lambda: publish(repo, lang))
        if err:
            return rec

    msg = {
        1: "contenthr fix: page-bottom footnote copies dropped, reflow rebuilt\n\n"
           "Re-extracted with the contenthr/content_note fix (no leaked note\n"
           "blocks in the body), preprocess, reflow, QA 0 blocking, PDF +\n"
           "EPUB + site rebuilt and latest-exports republished.",
        2: "contenthr fix on source language; English alignment checked\n\n"
           "Re-extracted with the contenthr/content_note fix, preprocess,\n"
           "reflow, QA 0 blocking, source PDF + EPUB + site rebuilt and\n"
           "latest-exports republished. English translation checked with\n"
           "translate.verify_alignment; misaligned files moved to .stale.",
        3: "contenthr fix: page-bottom footnote copies dropped (volume rebuild)\n\n"
           "Re-extracted with the contenthr/content_note fix, preprocess,\n"
           "reflow, QA 0 blocking, site rebuilt, per-volume EPUB+PDF and\n"
           "release volumes.zip rebuilt and uploaded.",
    }[phase]
    err = step("commit", lambda: commit_push(repo, msg))
    if err:
        return rec
    rec["status"] = "done"
    save_state(state)
    return rec


def print_table(slugs: list[str], state: dict) -> None:
    print("\n  | book | QA | footnotes | PDF pages | links | hr | publish/status |")
    print("  |---|---|---|---|---|---|---|")
    for s in slugs:
        rec = state.get(s, {})
        sm = rec.get("summary", {})
        align = rec.get("alignment")
        st = rec.get("status", "-")
        if align:
            st += " | en=" + ("MISALIGNED→.stale"
                              if align.get("misaligned")
                              else str(align.get("note", "aligned")))
        print(f"  | {s} | {sm.get('blocking','-')} loss={sm.get('loss','-')} | "
              f"{sm.get('footnotes','-')} | {sm.get('pdf_pages','-')} | "
              f"{sm.get('links','-')} | {sm.get('hr_marks','-')} | {st} |")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--phase", type=int, choices=[1, 2, 3])
    ap.add_argument("--only", help="a single repository slug")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="re-run a book even if marked done")
    a = ap.parse_args()

    phases = [a.phase] if a.phase else [1, 2, 3]
    state = load_state()
    if a.dry_run:
        for ph in phases:
            print(f"  phase {ph}: {len(PHASES[ph])} books")
            for s in PHASES[ph]:
                rec = state.get(s, {})
                done = rec.get("status") == "done" and not a.force
                print(f"    {s:34} {rec.get('status','-')}"
                      f"{' (done)' if done else ''}")
        return 0

    LOG.parent.mkdir(parents=True, exist_ok=True)
    failed: list[str] = []
    with LOG.open("a", encoding="utf-8") as log:
        for ph in phases:
            slugs = PHASES[ph]
            if a.only:
                slugs = [s for s in slugs if s == a.only]
            print(f"\n=== phase {ph} ({len(slugs)} books) ===", flush=True)
            log.write(f"\n===== phase {ph} =====\n")
            for i, slug in enumerate(slugs, 1):
                rec = state.get(slug, {})
                if (rec.get("status") == "done" and not a.force):
                    print(f"[{i}/{len(slugs)}] {slug}: already done, skip",
                          flush=True)
                    continue
                print(f"[{i}/{len(slugs)}] {slug} ...", flush=True)
                t0 = time.time()
                rec = process(slug, ph, state, log)
                print(f"  -> {rec.get('status')} ({time.time()-t0:.0f}s)",
                      flush=True)
                if rec.get("status") != "done":
                    failed.append(slug)
            print_table(slugs, state)
            save_state(state)

    if failed:
        print("\n  failures: " + ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
