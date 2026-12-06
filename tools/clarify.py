#!/usr/bin/env python3
"""Clarification dictionary — the readable, reviewable answer to "what does
this cryptic string mean?"

  python3 tools/clarify.py list                 # every rule, with examples
  python3 tools/clarify.py check --repo <r>      # where each rule fires here
  python3 tools/clarify.py apply --repo <r>      # preview rewrites (dry run)
  python3 tools/clarify.py draft --repo <r>      # AI proposes NEW entries
  python3 tools/clarify.py accept --repo <r>     # merge draft into book file

Layers (same idea as the glossary):
  clarify/global.yml   collection-wide rules
  <repo>/clarify.yml   rules specific to this book

A model may propose entries; nothing is applied that is not written in one of
those files. Every application is logged to content/<lang>/clarify.log.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aiclient import STRONG_MODEL, generate  # noqa: E402

ORG = Path("/home/seyal/Eshia")
GLOBAL = ORG / "clarify" / "global.yml"


# ---------------------------------------------------------------- loading

def _load(p: Path) -> list[dict]:
    if not p.exists():
        return []
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return data.get("entries", [])


def load_rules(repo: Path) -> tuple[list[dict], list[str]]:
    """Merged rules. A book entry with the same id overrides the global one."""
    rules: dict[str, dict] = {}
    notes: list[str] = []
    for e in _load(GLOBAL):
        if e.get("id"):
            rules[e["id"]] = dict(e, _layer="global")
    for e in _load(repo / "clarify.yml"):
        eid = e.get("id")
        if not eid:
            notes.append("book clarify: entry without id skipped")
            continue
        if eid in rules:
            notes.append(f"book clarify: `{eid}` overrides the global rule")
        rules[eid] = dict(e, _layer="book")
    return list(rules.values()), notes


def rules_for_lang(rules: list[dict], lang: str) -> list[dict]:
    out = []
    for e in rules:
        scope = e.get("lang", "both")
        if scope in ("both", lang) or (scope == "ar" and lang == "ar") \
                or (scope == "fa" and lang == "fa"):
            out.append(e)
    return out


def _resolve_required(m: "re.Match[str]", e: dict) -> list[str]:
    """must_survive may use backreferences (\1, \2) — resolve them against
    the actual match, otherwise every entry would look like it lost text."""
    required: list[str] = []
    for item in (e.get("must_survive") or []):
        bm = re.fullmatch(r"\\(\d)", str(item))
        if bm:
            try:
                g = m.group(int(bm.group(1)))
            except (IndexError, error_types := ()):  # noqa: F841
                g = ""
            if g:
                required.append(g)
        elif item:
            required.append(str(item))
    return required


def apply_rules(text: str, rules: list[dict]) -> tuple[str, list[dict]]:
    """Apply every rule in order. Returns (new_text, [hits])."""
    hits: list[dict] = []
    out = text
    for e in rules:
        pat = e.get("pattern")
        if not pat:
            continue
        try:
            m = re.search(pat, out)
            if not m:
                continue
            required = _resolve_required(m, e)
            new, n = re.subn(pat, e.get("replacement", ""), out)
        except re.error as exc:
            hits.append({"id": e.get("id"), "error": f"bad regex: {exc}"})
            continue
        if n:
            lost = [r for r in required if r not in new]
            hits.append({"id": e.get("id"), "count": n, "lost": lost})
            out = new
    return out, hits


# ------------------------------------------------------- safety check

def verify_examples(e: dict) -> list[str]:
    """Run the rule against its own examples — a rule that fails its example
    must never reach a book."""
    problems = []
    pat, rep = e.get("pattern"), e.get("replacement", "")
    if not pat:
        return [f"{e.get('id')}: no pattern"]
    for ex in (e.get("examples") or [])[:5]:
        try:
            got = re.sub(pat, rep, ex.get("before", ""))
        except re.error as exc:
            return [f"{e.get('id')}: invalid regex {exc}"]
        if got != ex.get("after"):
            problems.append(f"{e.get('id')}: example mismatch\n"
                            f"    before: {ex.get('before')}\n"
                            f"    want   : {ex.get('after')}\n"
                            f"    got    : {got}")
    return problems


# ---------------------------------------------------------------- commands

def cmd_list() -> int:
    rules, notes = load_rules(Path("."))
    bad = []
    for e in rules:
        bad += verify_examples(e)
    for n in notes:
        print(f"WARN {n}")
    print(f"{len(rules)} rules\n")
    for e in rules:
        print(f"  [{e.get('kind','?'):9}] {e.get('id')}  (lang={e.get('lang','both')})")
        print(f"      {e.get('note','').strip()[:110]}")
        for ex in (e.get("examples") or [])[:1]:
            print(f"      - {ex.get('before')}")
            print(f"      + {ex.get('after')}")
    if bad:
        print(f"\nBROKEN RULES ({len(bad)}):")
        for b in bad:
            print("  " + b)
        return 1
    print("\nall examples verify ✓")
    return 0


def cmd_check(repo: Path) -> int:
    lang = _src_lang(repo)
    rules, notes = load_rules(repo)
    applicable = rules_for_lang(rules, lang)
    book = json.loads((repo / "content" / lang / "book.json").read_text(
        encoding="utf-8"))
    texts = [b.get("text", "") for c in book["chapters"] for b in c["blocks"]
             if b.get("type") == "p"]
    texts += [f.get("text", "") for c in book["chapters"]
              for b in c["blocks"] for f in (b.get("footnotes") or [])]

    counts: dict[str, int] = {}
    for t in texts:
        for e in applicable:
            try:
                if re.search(e["pattern"], t):
                    counts[e["id"]] = counts.get(e["id"], 0) + 1
            except re.error:
                pass
    print(f"{repo.name} ({lang}): {len(texts)} text units, "
          f"{len(applicable)} applicable rules")
    for k, v in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"   {v:4}  {k}")
    if not counts:
        print("   (no rule fires)")
    return 0


def cmd_apply(repo: Path, commit: bool) -> int:
    """Preview (default) or write the clarified text."""
    lang = _src_lang(repo)
    rules, _ = load_rules(repo)
    applicable = rules_for_lang(rules, lang)
    path = repo / "content" / lang / "book.json"
    book = json.loads(path.read_text(encoding="utf-8"))

    changed = 0
    log_lines = [f"# clarify {repo.name}/{lang}"]
    for c in book["chapters"]:
        for b in c["blocks"]:
            if b.get("type") in ("p", "h") and b.get("text"):
                new, hits = apply_rules(b["text"], applicable)
                if hits:
                    log_lines.append(f"\n[{c['id']}] p")
                    log_lines.append(f"  - {b['text']}")
                    log_lines.append(f"  + {new}")
                    for h in hits:
                        if h.get("lost"):
                            log_lines.append(f"  ! LOST {h['lost']} in {h['id']}")
                    b["text"] = new
                    changed += 1
            for f in b.get("footnotes") or []:
                if f.get("text"):
                    new, hits = apply_rules(f["text"], applicable)
                    if hits:
                        log_lines.append(f"\n[{c['id']}] fn{f.get('ref')}")
                        log_lines.append(f"  - {f['text']}")
                        log_lines.append(f"  + {new}")
                        f["text"] = new
                        changed += 1

    print(f"{repo.name} ({lang}): {changed} text unit(s) clarified"
          f"{'' if commit else '  [dry run]'}")
    if commit:
        path.write_text(json.dumps(book, ensure_ascii=False, indent=1),
                        encoding="utf-8")
        out = repo / "content" / lang / "clarify.log"
        out.write_text("\n".join(log_lines) + "\n", encoding="utf-8")
        print(f"   wrote {path}")
        print(f"   log   {out}")
    else:
        for line in log_lines[1:25]:
            print("   " + line)
    return 0


def cmd_draft(repo: Path) -> int:
    """Ask the model for NEW entries it found opaque — proposed only."""
    lang = _src_lang(repo)
    book = json.loads((repo / "content" / lang / "book.json").read_text(
        encoding="utf-8"))
    existing, _ = load_rules(repo)
    known = {e.get("id") for e in existing}

    # sample opaque-looking units: short notes, apparatus lines, odd numbers
    import random
    random.seed(7)
    candidates = []
    for c in book["chapters"]:
        for b in c["blocks"]:
            t = (b.get("text") or "").strip()
            if b.get("type") == "p" and 5 < len(t) < 160 and (
                    re.search(r"\b\d{1,2}\s*:\s*\d{1,4}\b", t)
                    or re.search(r"[بدوهج]\s*و\s*[بدوهج]", t)
                    or re.match(r"^\d+\s*[-–—]\s*\(", t)):
                candidates.append(t)
    random.shuffle(candidates)
    sample = candidates[:40]
    if not sample:
        print("no opaque-looking units found")
        return 0

    prompt = f"""You are auditing an Arabic scholarly edition's editorial
apparatus. Below are text units that may be cryptic to a reader. For each one
that is OPAQUE (sigla, bare volume:page numbers, unexplained references),
propose a clarification entry. Do NOT propose anything that changes the
author's own words, hadith wording, Qur'an citations or names.

Known rule ids already covered (do not repeat): {sorted(known)}

Return ONLY a JSON array of objects:
{{"id":"kebab-case","kind":"sigla|citation|year|apparatus",
  "pattern":"python regex with capturing groups",
  "replacement":"replacement using \\\\1 \\\\2",
  "must_survive":["letters or numbers that must remain"],
  "note":"what it means, in English",
  "examples":[{{"before":"...","after":"..."}}]}}

TEXT UNITS:
{chr(10).join('- ' + s for s in sample)}
"""
    res = generate(prompt, model=STRONG_MODEL, verbose=False)
    m = re.search(r"\[.*\]", res.text, re.S)
    if not m:
        print("model returned no JSON array:\n", res.text[:500])
        return 1
    try:
        proposals = json.loads(m.group(0))
    except json.JSONDecodeError as exc:
        print(f"bad JSON: {exc}")
        return 1

    good = []
    for e in proposals:
        if not isinstance(e, dict) or e.get("id") in known:
            continue
        problems = verify_examples(e)
        if problems:
            print(f"  drop {e.get('id')}: {problems[0][:90]}")
            continue
        good.append({k: e[k] for k in
                     ("id", "lang", "kind", "pattern", "replacement",
                      "must_survive", "note", "examples") if k in e})

    out = repo / "clarify.draft.yml"
    out.write_text(yaml.safe_dump(
        {"version": 1, "scope": f"book:{repo.name}", "status": "DRAFT — review "
         "before merging into clarify.yml", "generated_by": f"ai:{res.model}",
         "entries": good}, allow_unicode=True, sort_keys=False, width=110),
        encoding="utf-8")
    print(f"proposed {len(good)} entr(ies) -> {out}")
    print("review them, then: tools/clarify.py accept --repo <repo>")
    return 0


def cmd_accept(repo: Path) -> int:
    draft = repo / "clarify.draft.yml"
    if not draft.exists():
        print(f"no {draft}")
        return 1
    d = yaml.safe_load(draft.read_text(encoding="utf-8")) or {}
    entries = d.get("entries", [])
    target = repo / "clarify.yml"
    existing = yaml.safe_load(target.read_text(encoding="utf-8")) if target.exists() else {}
    merged = existing.get("entries", []) + entries
    target.write_text(yaml.safe_dump(
        {"version": 1, "scope": f"book:{repo.name}",
         "languages": ["ar", "fa"], "entries": merged},
        allow_unicode=True, sort_keys=False, width=110), encoding="utf-8")
    draft.unlink()
    print(f"accepted {len(entries)} entries -> {target}")
    return 0


def _src_lang(repo: Path) -> str:
    m = re.search(r'^language:\s*"?([a-zA-Z-]+)"?\s*$',
                  (repo / "book.yml").read_text(encoding="utf-8"), re.M)
    return (m.group(1) if m else "ar").lower()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["list", "check", "apply", "draft", "accept"])
    ap.add_argument("--repo")
    ap.add_argument("--commit", action="store_true",
                    help="with apply: actually write the changes")
    a = ap.parse_args()
    if a.command == "list":
        sys.exit(cmd_list())
    if not a.repo:
        ap.error("--repo is required")
    repo = Path(a.repo)
    sys.exit({"check": lambda: cmd_check(repo),
              "apply": lambda: cmd_apply(repo, a.commit),
              "draft": lambda: cmd_draft(repo),
              "accept": lambda: cmd_accept(repo)}[a.command]())


if __name__ == "__main__":
    main()
