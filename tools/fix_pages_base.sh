#!/usr/bin/env bash
# Roll the GitHub Pages base-path fix out to the light repositories.
# The heavy ones (whose sites are hundreds of MB of HTML) wait until
# tools/build_remaining_pdfs.sh is finished, because both compete for the
# same 10 GB of RAM.
set -u
export GH_CONFIG_DIR=/home/seyal/Eshia/.gh
ORG=/home/seyal/Eshia
ROOT=/home/seyal/Eshia-books
export NODE_OPTIONS="${NODE_OPTIONS:---max-old-space-size=4096}"

# sites big enough to OOM this box if built alongside ConTeXt
# set ONLY to a whitelist to run just those repositories
ONLY="${ONLY:-}"
HEAVY="${HEAVY:-bahar-al-anvar al-kafi al-ghadir hayat-al-qulub tafsir-ahl-al-bayt tahdhib-al-ahkam mustadrik-al-wasail abaqat-al-anvar khatimat-al-mustadrik masar-al-shia}"
if [ -n "$ONLY" ]; then HEAVY=""; fi

ok=0; skip=0; fail=""; failed_list=""
for d in "$ROOT"/*/; do
  r="$(basename "$d")"
  if [ -n "$ONLY" ]; then
    case " $ONLY " in *" $r "*) ;; *) skip=$((skip+1)); continue;; esac
  else
    case " $HEAVY " in *" $r "*) skip=$((skip+1)); continue;; esac
  fi
  R="$ROOT/$r"
  [ -f "$R/book.yml" ] || continue

  echo "================ $r ================"
  if ! timeout 2400 python3 "$ORG/tools/build_site.py" --repo "$R" --engine starlight \
       > "/tmp/opencode/base_$r.log" 2>&1; then
    echo "  SITE BUILD FAILED"; tail -4 "/tmp/opencode/base_$r.log" | sed 's/^/    /'
    failed_list="$failed_list $r(build)"; continue
  fi
  grep -oE "OK -> .*" "/tmp/opencode/base_$r.log" | tail -1 | sed 's/^/  /'

  # confirm the fix actually landed in the output
  if ! grep -rq "href=\"/$r/_astro/" "$R/site/dist" 2>/dev/null; then
    echo "  WARNING: base path not found in the built pages"
    failed_list="$failed_list $r(nobase)"; continue
  fi

  git -C "$R" add -A
  git -C "$R" restore --staged content/en 2>/dev/null || true
  if git -C "$R" diff --cached --quiet; then
    echo "  nothing to commit"; skip=$((skip+1)); continue
  fi
  pushed=0
  for i in 1 2 3; do
    if git -C "$R" -c user.name="OpenShiaLib" \
        -c user.email="365240642+OpenShiaLib@users.noreply.github.com" \
        commit -q -m "Fix GitHub Pages: set the base path, make links relative

The site is served from /<repo>/ but Astro had no base, so every stylesheet,
module and chapter link resolved against the domain root and 404'd — the page
rendered as bare unstyled HTML with no sidebar and no working contents." \
       && git -C "$R" push -q origin main; then pushed=1; break; fi
    sleep 8
  done
  if [ $pushed = 1 ]; then
    echo "  pushed"; ok=$((ok+1))
  else
    echo "  PUSH FAILED"; failed_list="$failed_list $r(push)"
  fi
done

echo "================ done ================"
echo "fixed=$ok  skipped-heavy=$skip  problems:${failed_list:- none}"
exit 0
