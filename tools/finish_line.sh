#!/usr/bin/env bash
# Finish line: clear everything that the flaky link left behind, in a fixed
# order, waiting for the network instead of dying on it. Idempotent — every
# step checks whether its work is already done, so re-running is safe.
#
#   1. push the 9 volume-book sites that built but could not push
#   2. upload bahar-al-anvar's 543 MB volumes.zip
#   3. build + push bahar-al-anvar's site (held back until its ZIP is live)
#   4. publish the 23 rebuilt Arabic EPUB/PDF (Noto Naskh Arabic)
#   5. verify: sites, PDF, EPUB, volumes.zip across all 50
set -u
export GH_CONFIG_DIR=/home/seyal/Eshia/.gh
ORG=/home/seyal/Eshia
ROOT=/home/seyal/Eshia-books
export NODE_OPTIONS=--max-old-space-size=8192

VOLUME_SITES="wasail-al-shia mustadrik-al-wasail tafsir-ahl-al-bayt al-ghadir
tahdhib-al-ahkam khatimat-al-mustadrik al-kafi al-burhan-fi-tafsir-al-quran
man-la-yahduruh-al-faqih"

net_ok() {
  timeout 15 getent hosts api.github.com >/dev/null 2>&1 &&
  timeout 15 getent hosts ssh.github.com  >/dev/null 2>&1
}

wait_net() {
  local why="$1"
  local n=0
  while ! net_ok; do
    n=$((n + 1))
    echo "  [$why] network down — waiting (${n}x60s)"
    sleep 60
    # do not spin forever: give up after ~90 min so the operator sees it
    [ "$n" -ge 90 ] && return 1
  done
  echo "  [$why] network up"
  return 0
}

echo "##### 1. push the volume-book sites #####"
for attempt in 1 2 3 4 5 6; do
  left=""
  for r in $VOLUME_SITES; do
    n=$(git -C "$ROOT/$r" rev-list --count '@{u}..HEAD' 2>/dev/null || echo 1)
    [ "$n" = "0" ] && continue
    if git -C "$ROOT/$r" push -q >/dev/null 2>&1; then
      echo "  pushed $r"
    else
      left="$left $r"
    fi
  done
  if [ -z "$left" ]; then
    echo "  all 9 volume sites pushed"
    break
  fi
  echo "  attempt $attempt: still unpushed:$left"
  wait_net "push" || break
  sleep 30
done

echo "##### 2. bahar-al-anvar volumes.zip (543 MB) #####"
for round in $(seq 1 20); do
  have=$(gh release view latest-exports --repo OpenShiaLib/bahar-al-anvar \
         --json assets \
         --jq '[.assets[].name]|map(select(endswith("-volumes.zip")))|length' \
         2>/dev/null || echo 0)
  if [ "$have" = "1" ]; then
    echo "  bahar-al-anvar volumes.zip is live"
    break
  fi
  echo "  round $round: not published yet"
  wait_net "bahar" || break
  python3 "$ORG/tools/upload_one_volume_zip.py" bahar-al-anvar
  sleep 20
done

echo "##### 3. bahar-al-anvar site #####"
if gh release view latest-exports --repo OpenShiaLib/bahar-al-anvar \
     --json assets \
     --jq '[.assets[].name]|map(select(endswith("-volumes.zip")))|length' \
     2>/dev/null | grep -q '^1$'; then
  for attempt in 1 2 3; do
    if timeout 3600 python3 "$ORG/tools/build_site.py" \
         --repo "$ROOT/bahar-al-anvar" --engine starlight \
         > /tmp/opencode/bahar_site.log 2>&1; then
      grep -oE "OK -> .*" /tmp/opencode/bahar_site.log | tail -1 | sed 's/^/  /'
      if git -C "$ROOT/bahar-al-anvar" add -A && \
         git -C "$ROOT/bahar-al-anvar" -c user.name=OpenShiaLib \
           -c user.email=365240642+OpenShiaLib@users.noreply.github.com \
           commit -q -m "Webbook: offer the volumes ZIP for this multi-volume work" \
           2>/dev/null; then :; fi
      if git -C "$ROOT/bahar-al-anvar" push -q 2>/dev/null; then
        echo "  bahar-al-anvar site pushed"
        break
      fi
      echo "  attempt $attempt: build ok, push failed"
      wait_net "bahar-site" || break
    else
      echo "  attempt $attempt: site build failed"
      tail -3 /tmp/opencode/bahar_site.log | sed 's/^/    /'
    fi
    sleep 30
  done
else
  echo "  skipped: bahar ZIP still not live"
fi

echo "##### 4. publish the 23 rebuilt Arabic exports #####"
bash "$ORG/tools/publish_ar_rebuilds.sh"

echo "##### 5. final verification #####"
python3 - "$ROOT" <<'PY'
import pathlib, subprocess, sys, time
root = pathlib.Path(sys.argv[1])
REPOS = sorted(p for p in root.iterdir() if p.is_dir())
VOLUME = {"bahar-al-anvar","wasail-al-shia","mustadrik-al-wasail",
          "tafsir-ahl-al-bayt","al-ghadir","tahdhib-al-ahkam",
          "khatimat-al-mustadrik","al-kafi",
          "al-burhan-fi-tafsir-al-quran","man-la-yahduruh-al-faqih"}

def gh(repo, jq):
    for _ in range(5):
        p = subprocess.run(["gh","release","view","latest-exports",
                            "--repo",f"OpenShiaLib/{repo}","--json","assets",
                            "--jq",jq], capture_output=True, text=True, timeout=60)
        if p.returncode == 0 and p.stdout.strip():
            return p.stdout.strip()
        time.sleep(4)
    return ""

sites_unpushed = [r.name for r in REPOS
                  if subprocess.run(["git","-C",str(r),"rev-list","--count",
                                     "@{u}..HEAD"], capture_output=True,
                                    text=True).stdout.strip() != "0"]
pdf_ok = epub_ok = zip_ok = 0
pdf_bad, epub_bad, zip_bad = [], [], []
for r in REPOS:
    names = gh(r.name, "[.assets[].name]|join(\"|\")")
    if not names:
        pdf_bad.append(r.name+"(net)"); epub_bad.append(r.name+"(net)")
        zip_bad.append(r.name+"(net)"); continue
    assets = set(names.split("|"))
    has_pdf  = bool({f"{r.name}-ar.pdf", f"{r.name}-fa.pdf"} & assets)
    has_epub = bool({f"{r.name}-ar.epub", f"{r.name}-fa.epub"} & assets)
    has_zip  = any(n.endswith("-volumes.zip") for n in assets)
    pdf_ok  += has_pdf;  epub_ok += has_epub
    if not has_pdf:  pdf_bad.append(r.name)
    if not has_epub: epub_bad.append(r.name)
    if r.name in VOLUME:
        zip_ok += has_zip
        if not has_zip: zip_bad.append(r.name)

print(f"  repos            : {len(REPOS)}")
print(f"  sites unpushed   : {len(sites_unpushed)} {sites_unpushed}")
print(f"  PDF assets       : {pdf_ok}/{len(REPOS)}  missing={pdf_bad}")
print(f"  EPUB assets      : {epub_ok}/{len(REPOS)}  missing={epub_bad}")
print(f"  volumes.zip      : {zip_ok}/{len(VOLUME)}  missing={zip_bad}")
PY
echo "##### done #####"
exit 0
