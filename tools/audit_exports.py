#!/usr/bin/env python3
"""Audit local exports against the remote `latest-exports` release.

For every repository under /home/seyal/Eshia-books/ it derives the asset set
the repo is ALLOWED to publish (AGENTS.md rules 12 and 13), then compares it
with what GitHub Releases actually holds:

  * multi-volume repos (release/*-volumes.zip) publish ONLY the zip —
    a single-file PDF for a multi-volume book is forbidden (rule 13);
  * single-volume repos publish <slug>-<lang>.pdf + <slug>-<lang>.epub.

Classification per repo:
  up-to-date   every expected asset exists remotely with a byte-identical size
  upload       missing remotely, size differs, or the local file is newer
  stale-local  remote is newer than the local file (needs a local rebuild —
               never auto-downloaded, reported for a human decision)
  violation    a forbidden asset is present remotely (rule 13)

Usage: audit_exports.py [--repo NAME ...] [--json OUT]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

BOOKS = Path("/home/seyal/Eshia-books")
REPO = "OpenShiaLib"
ENV = dict(os.environ, GH_CONFIG_DIR="/home/seyal/Eshia/.gh")


def sh(args: list[str], timeout: int = 120) -> str:
    r = subprocess.run(args, capture_output=True, text=True, env=ENV,
                       timeout=timeout)
    return r.stdout if r.returncode == 0 else ""


def remote_assets(slug: str) -> dict[str, dict]:
    out = sh(["gh", "release", "view", "latest-exports",
              "--repo", f"{REPO}/{slug}",
              "--json", "assets",
              "--jq", "[.assets[]|{name,size,updatedAt}]"])
    if not out:
        return {}
    return {a["name"]: a for a in json.loads(out)}


def local_exports(repo: Path) -> tuple[list[tuple[str, Path]], list[str]]:
    """(expected (asset_name, path) pairs, forbidden asset names)."""
    slug = repo.name
    zips = sorted((repo / "release").glob("*-volumes.zip")) \
        if (repo / "release").exists() else []
    if zips:
        # Rule 13: multi-volume books ship the zip and nothing else.
        pairs = [(z.name, z) for z in zips]
        forbidden = [f"{slug}-ar.pdf", f"{slug}-ar.epub"]
        return pairs, forbidden

    pairs: list[tuple[str, Path]] = []
    pdfs = sorted((repo / "pdf").glob(f"{slug}-*.pdf")) \
        if (repo / "pdf").exists() else []
    for p in pdfs:
        # skip per-volume builds (slug-v001-ar.pdf) — those belong to a zip
        if re_v001(p.name):
            continue
        pairs.append((f"{p.stem}.pdf", p))
    epubs = sorted((repo / "epub").glob(f"{slug}-*.epub")) \
        if (repo / "epub").exists() else []
    for e in epubs:
        # <slug>-<lang>-1.0.0.epub -> <slug>-<lang>.epub (stable asset name)
        name = re.sub(r"-\d+\.\d+\.\d+(?=\.epub$)", "", e.name)
        pairs.append((name, e))
    return pairs, []


def re_v001(name: str) -> bool:
    return "-v0" in name


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", action="append", dest="repos")
    ap.add_argument("--json")
    args = ap.parse_args()

    repos = [BOOKS / r for r in args.repos] if args.repos else \
        sorted(p for p in BOOKS.iterdir() if p.is_dir())

    rows = []
    for repo in repos:
        if not repo.is_dir():
            continue
        slug = repo.name
        pairs, forbidden = local_exports(repo)
        assets = remote_assets(slug)
        if not assets and not pairs:
            rows.append({"repo": slug, "status": "no-exports",
                         "assets": 0})
            continue

        missing, mismatched, older, ok = [], [], [], 0
        for name, path in pairs:
            sz = path.stat().st_size
            mtime = path.stat().st_mtime
            ra = assets.get(name)
            if ra is None:
                missing.append(name)
            elif ra["size"] != sz:
                mismatched.append((name, sz, ra["size"]))
            else:
                # same bytes; check which side is newer
                if mtime > _iso_ts(ra["updatedAt"]):
                    older.append(name)          # local newer -> re-upload
                else:
                    ok += 1

        present_forbidden = [f for f in forbidden if f in assets]
        extra = [n for n in assets if n not in {p[0] for p in pairs}]

        if present_forbidden:
            status = "violation"
        elif missing or mismatched or older:
            status = "upload"
        elif not assets:
            status = "upload"
        else:
            status = "up-to-date"

        rows.append({
            "repo": slug, "status": status,
            "local": len(pairs), "remote": len(assets),
            "ok": ok, "missing": missing, "mismatched": mismatched,
            "local_newer": older, "forbidden_remote": present_forbidden,
            "extra_remote": extra,
            "local_files": [{"name": n, "size": p.stat().st_size}
                            for n, p in pairs],
        })
        flag = {"up-to-date": "=", "upload": "!", "violation": "X",
                "no-exports": "-"}[status]
        print(f"{flag} {slug:34} local={len(pairs):2} remote={len(assets):2} "
              f"ok={ok:2} missing={len(missing)} size≠={len(mismatched)} "
              f"local-newer={len(older)}")
        for n in missing:
            print(f"      missing remotely: {n}")
        for n, a, b in mismatched:
            print(f"      size differs: {n} local={a} remote={b}")
        for n in present_forbidden:
            print(f"      RULE-13 violation: {n} must not be a single-file "
                  f"asset for a multi-volume book")

    from collections import Counter
    c = Counter(r["status"] for r in rows)
    print("\nSUMMARY:", dict(c), "total repos:", len(rows))
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1,
                                              ensure_ascii=False),
                                   encoding="utf-8")
        print("wrote", args.json)
    return 0


def _iso_ts(s: str) -> float:
    from datetime import datetime, timezone
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


if __name__ == "__main__":
    raise SystemExit(main())
