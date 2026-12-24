#!/usr/bin/env python3
"""Set GitHub About metadata (description, homepage, topics) for the collection.

Reads the catalog (books.yml) plus the curated display data in
tools/github_meta.yml, then calls `gh repo edit`. Nothing here touches a
book's text or book.yml — this is repository presentation only.

  python3 tools/github_meta.py --dry-run            # show what would change
  python3 tools/github_meta.py --limit 3            # apply to the first three
  python3 tools/github_meta.py                      # apply to all
  python3 tools/github_meta.py --repo masar-al-shia # one repository
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

ORG = Path(__file__).resolve().parent.parent
BOOKS = ORG / "books.yml"
META = ORG / "tools" / "github_meta.yml"
GH_CONFIG = ORG / ".gh"
ACCOUNT = "OpenShiaLib"

# human phrases for the first (primary) subject topic
PHRASE = {
    "hadith": "a hadith collection",
    "tafsir": "a work of Qur'anic exegesis",
    "quranic-exegesis": "a work of Qur'anic exegesis",
    "shia-theology": "a work of Shi'i theology",
    "fiqh": "a work of fiqh",
    "usul-al-fiqh": "a work on the principles of fiqh",
    "dua": "a collection of du'a and supplication",
    "ziyarat": "a work on ziyarat",
    "shia-history": "a historical reference work",
    "ethics": "a work on ethics",
    "imam-biography": "a biography of the Imams",
    "karbala": "a work on the tragedy of Karbala",
    "sermons": "a collection of sermons and letters",
    "quran": "the Holy Qur'an",
    "scripture": "scripture",
    "prophetic-history": "a history of the prophets",
    "debates": "a collection of debates",
    "discourses": "a collection of discourses",
    "eschatology": "a work on eschatology",
    "polemics": "a historical polemical work",
    "hadith-qudsi": "a collection of hadith qudsi",
    "enclyclopedic": "an encyclopedic reference",
    "encyclopedic": "an encyclopedic reference",
    "tragedies": "a work on the tragedies of the Imams",
    "letters": "a collection of sermons and letters",
    "guide": "a guide for pilgrims",
    "biography": "a biographical reference",
    "islamic-calendar": "a historical calendar reference",
    "historical-calendar": "a historical calendar reference",
    "ali-ibn-abi-talib": "a work on Ali ibn Abi Talib",
    "kalam": "a work of kalam",
    "light": "a work on light",
    "akhlaq": "a work on akhlaq",
    "isna-ashari": "a work of Twelver Shi'i theology",
    "shia-scholarship": "a work of Shi'i scholarship",
    "quranic-stories": "a retelling of the Qur'anic stories",
    "imam-mahdi": "a work on Imam al-Mahdi",
    "ziyarat-ashura": "a commentary on Ziyarat Ashura",
    "saqifah": "a historical narrative on Saqifah",
    "ghadir-khum": "a historical chronicle of Ghadir Khum",
    "fatimiyya": "a historical chronicle on Fatimah al-Zahra",
    "sermon-of-fadak": "a study of the Sermon of Fadak",
    "hadith-history": "a work on the history of hadith",
    "occultation": "a work on the era of occultation",
    "political-theology": "a work of Shi'i political theology",
}
LANG_NAME = {"ar": "Arabic", "fa": "Persian", "ur": "Urdu", "en": "English"}


def slugify(s: str) -> str:
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-")[:50]


def build(repo: str, entry: dict, meta: dict) -> dict:
    title = entry.get("title_en") or repo
    author_en = (meta.get("authors") or {}).get(entry.get("author", ""))
    subjects = (meta.get("subjects") or {}).get(repo) or []
    lang = entry.get("language", "ar")
    volumes = entry.get("volumes", 1)

    phrase = PHRASE.get(subjects[0], f"a {subjects[0].replace('-', ' ')} work") \
        if subjects else "a reference work"
    origin = entry.get("origin")
    if origin and origin.lower() == "independent":
        who_part = " (independent Persian edition)"
    elif origin:
        who_part = f" ({origin} collection)"
    elif author_en:
        who_part = f" by {author_en}"
    else:
        who_part = ""
    desc = (f"{title} — {phrase}{who_part}. "
            f"{volumes} volume{'s' if volumes != 1 else ''}, "
            f"{LANG_NAME.get(lang, lang)} source. "
            f"Free-licence reference edition; publication is not endorsement.")
    if len(desc) > 350:
        desc = desc[:347].rstrip() + "..."

    topics = list(meta.get("common") or [])
    topics.append(meta.get("language_topic", {}).get(lang, lang))
    if origin and origin.lower() != "independent":
        topics.append(slugify(origin))
    elif not origin and author_en:
        topics.append(slugify(author_en))
    topics += subjects
    # de-duplicate, keep order, respect GitHub's limits
    seen, out = set(), []
    for t in topics:
        t = slugify(t)
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return {"description": desc,
            "homepage": f"https://{ACCOUNT}.github.io/{repo}/",
            "topics": out[:18]}


def gh(args: list[str]) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["GH_CONFIG_DIR"] = str(GH_CONFIG)
    return subprocess.run(["gh", *args], capture_output=True, text=True, env=env)


def current_topics(repo: str) -> list[str]:
    p = gh(["repo", "view", f"{ACCOUNT}/{repo}", "--json", "repositoryTopics",
            "--jq", "[(.repositoryTopics // [])[].name] | join(\",\")"])
    return [t for t in p.stdout.strip().split(",") if t]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", help="a single slug")
    ap.add_argument("--limit", type=int, help="only the first N repositories")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-topics", action="store_true",
                    help="leave existing topics alone")
    a = ap.parse_args()

    entries = yaml.safe_load(BOOKS.read_text(encoding="utf-8"))
    meta = yaml.safe_load(META.read_text(encoding="utf-8"))
    if a.repo:
        entries = [e for e in entries if e["slug"] == a.repo]
        if not entries:
            print(f"no entry for {a.repo}")
            return 1
    if a.limit:
        entries = entries[:a.limit]

    applied = 0
    for e in entries:
        repo = e["slug"]
        want = build(repo, e, meta)
        args = ["repo", "edit", f"{ACCOUNT}/{repo}",
                "--description", want["description"],
                "--homepage", want["homepage"]]
        if not a.no_topics:
            for t in want["topics"]:
                args += ["--add-topic", t]

        if a.dry_run:
            print(f"\n{repo}")
            print(f"  desc : {want['description']}")
            print(f"  home : {want['homepage']}")
            print(f"  topic: {', '.join(want['topics'])}")
            continue

        p = gh(args)
        if p.returncode != 0:
            print(f"  FAIL {repo}: {(p.stderr or p.stdout).strip()[:160]}")
            continue
        applied += 1
        have = current_topics(repo)
        missing = [t for t in want["topics"] if t not in have]
        print(f"  OK   {repo:34} topics={len(have)} "
              f"{'(+' + str(len(missing)) + ' added)' if missing else ''}")

    if a.dry_run:
        print(f"\n{len(entries)} repositories would be updated (dry run)")
    else:
        print(f"\napplied to {applied}/{len(entries)} repositories")
    return 0


if __name__ == "__main__":
    sys.exit(main())
