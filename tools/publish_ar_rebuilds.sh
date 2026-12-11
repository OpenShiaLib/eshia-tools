#!/usr/bin/env bash
# Upload the freshly rebuilt Arabic EPUB/PDF (Noto Naskh Arabic) for the
# books that are NOT part of the volumes set. Runs after the volumes.zip
# uploads, so two jobs are not fighting this link at once. Resumable: a
# book whose release asset already matches the file on disk is skipped by
# publish_exports itself, and we simply retry whatever still fails.
set -u
export GH_CONFIG_DIR=/home/seyal/Eshia/.gh
ORG=/home/seyal/Eshia
ROOT=/home/seyal/Eshia-books

BOOKS="al-ihtijaj al-irshad al-istibsar al-luhuf al-lumaa-al-dimashqiya
al-mazar al-muqni al-sahifa-al-sajjadiya al-tawhid al-udda-fi-usul-al-fiqh
amali-al-mufid amali-al-tusi jam-al-saadat kamal-al-din kamil-al-ziyarat
kashf-al-ghumma kashf-al-murad mafatih-al-jinan masar-al-shia
mikyal-al-makarim misbah-al-mutahajjad nahj-al-balagha tohf-al-aqul"

for round in 1 2 3 4; do
  pending=""
  for r in $BOOKS; do
    # does the published pdf still match what we built? compare sizes
    pub=$(gh release view latest-exports --repo "OpenShiaLib/$r" \
          --json assets \
          --jq "[.assets[]|select(.name==\"$r-ar.pdf\")][0].size" 2>/dev/null || true)
    loc=$(stat -c%s "$ROOT/$r/pdf/$r-ar.pdf" 2>/dev/null || echo 0)
    if [ -n "$pub" ] && [ "$pub" = "$loc" ]; then
      continue
    fi
    pending="$pending $r"
  done
  if [ -z "$pending" ]; then
    echo "round $round: all Arabic exports published and matching"
    break
  fi
  echo "round $round: pending:$pending"
  for r in $pending; do
    if timeout 1800 python3 "$ORG/tools/publish_exports.py" --repo "$ROOT/$r" \
         > "/tmp/opencode/pub_$r.log" 2>&1; then
      echo "  OK   $r"
    else
      echo "  FAIL $r"
      tail -2 "/tmp/opencode/pub_$r.log" | sed 's/^/       /'
    fi
    sleep 15
  done
  if ! timeout 20 curl -sS -o /dev/null https://api.github.com; then
    echo "  network down — backing off 180s"
    sleep 180
  fi
done
exit 0
