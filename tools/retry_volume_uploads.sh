#!/usr/bin/env bash
# Patient upload retry for the volumes.zip assets that keep failing on this
# flaky link (DNS drops, TLS stalls, HTTP 408 on large bodies).
set -u
export GH_CONFIG_DIR=/home/seyal/Eshia/.gh
ORG=/home/seyal/Eshia

TARGETS="tahdhib-al-ahkam bahar-al-anvar"

for round in $(seq 1 12); do
  pending=""
  for r in $TARGETS; do
    have=$(gh release view latest-exports --repo "OpenShiaLib/$r" \
           --json assets \
           --jq '[.assets[].name]|map(select(endswith("-volumes.zip")))|length' \
           2>/dev/null)
    if [ "$have" = "1" ]; then
      continue
    fi
    pending="$pending $r"
  done
  if [ -z "$pending" ]; then
    echo "round $round: all published"
    break
  fi
  echo "round $round: pending:$pending"
  for r in $pending; do
    python3 "$ORG/tools/upload_one_volume_zip.py" "$r"
    sleep 20
  done
  if ! timeout 20 curl -sS -o /dev/null https://api.github.com; then
    echo "  network down — backing off 120s"
    sleep 120
  fi
done

echo "=== FINAL: volumes.zip across the 10 ==="
n=0
for r in bahar-al-anvar wasail-al-shia mustadrik-al-wasail \
         tafsir-ahl-al-bayt al-ghadir tahdhib-al-ahkam \
         khatimat-al-mustadrik al-kafi \
         al-burhan-fi-tafsir-al-quran man-la-yahduruh-al-faqih; do
  a=""
  for i in 1 2 3; do
    a=$(gh release view latest-exports --repo "OpenShiaLib/$r" --json assets \
        --jq '[.assets[].name]|map(select(endswith("-volumes.zip")))|length' 2>/dev/null)
    [ -n "$a" ] && break
    sleep 5
  done
  if [ "$a" = "1" ]; then
    n=$((n + 1)); echo "  OK   $r"
  else
    echo "  MISS $r"
  fi
done
echo "  volumes.zip: $n / 10"
exit 0
