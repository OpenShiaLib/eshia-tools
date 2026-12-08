#!/usr/bin/env bash
# Full rollout to every repository that is not already a pilot:
# README -> EPUB/PDF exports published to GitHub Releases -> Starlight site
# (download buttons pointing at the release) -> gitignore + Pages workflow
# -> commit/push -> enable Pages -> wait for CI.
#
# One repository at a time, so a single failure never stops the run.
set -u

# Astro/Node aborts (SIGABRT, exit -6) on the largest books — bahar-al-anvar
# has 13.6M words across 1545 chapters. Give the build a real heap.
export NODE_OPTIONS="${NODE_OPTIONS:---max-old-space-size=8192}"
export GH_CONFIG_DIR=/home/seyal/Eshia/.gh
ORG=/home/seyal/Eshia
ROOT=/home/seyal/Eshia-books
PILOT="masar-al-shia al-sahifa-al-sajjadiya al-lumaa-al-dimashqiya sharh-khutbat-al-tawhid mishkat-al-anwar"

done_ok=0; done_fail=0; failed_list=""

for d in "$ROOT"/*/; do
  r="$(basename "$d")"
  case " $PILOT " in *" $r "*) continue;; esac
  R="$ROOT/$r"
  [ -f "$R/book.yml" ] || continue
  echo "================ $r ================"

  step() { echo "  [$1] $2"; }

  # resumable: a repository that already carries the workflow, the README
  # and a built site has been through steps 1-5 — redoing them would rebuild
  # a 100 MB site and re-upload exports for nothing
  if [ -f "$R/.github/workflows/deploy-pages.yml" ]      && [ -f "$R/README.md" ]      && [ -f "$R/site/dist/index.html" ]; then
    echo "================ $r ================"
    echo "  already rolled out — skipped"
    done_ok=$((done_ok+1))
    continue
  fi

  step 1 "README"
  python3 "$ORG/tools/build_readme.py" --repo "$R" 2>&1 | sed 's/^/       /'

  step 2 "exports -> GitHub Releases"
  if ! timeout 1800 python3 "$ORG/tools/publish_exports.py" --repo "$R" --build \
       2>&1 | sed 's/^/       /'; then
    echo "       (exports failed — continuing; site links will 404 until fixed)"
  fi

  step 3 "site build (starlight)"
  if ! timeout 3600 python3 "$ORG/tools/build_site.py" --repo "$R" --engine starlight \
       > "/tmp/opencode/roll_$r.log" 2>&1; then
    echo "       SITE BUILD FAILED:"; tail -6 "/tmp/opencode/roll_$r.log" | sed 's/^/         /'
    done_fail=$((done_fail+1)); failed_list="$failed_list $r(site)"
    continue
  fi
  grep -oE "OK -> .*" "/tmp/opencode/roll_$r.log" | tail -1 | sed 's/^/       /'

  step 4 "gitignore + workflow"
  cp "$ORG/tools/gitignore.template" "$R/.gitignore"
  mkdir -p "$R/.github/workflows"
  cp "$ORG/tools/github_workflow/deploy-pages.yml" "$R/.github/workflows/deploy-pages.yml"
  if [ -d "$R/site/public/downloads" ]; then
    git -C "$R" rm -r -q --cached site/public/downloads 2>/dev/null || true
    rm -rf "$R/site/public/downloads"
  fi

  step 5 "commit + push"
  git -C "$R" add .gitignore README.md .github site
  git -C "$R" restore --staged content/en 2>/dev/null || true
  if git -C "$R" diff --cached --quiet; then
    echo "       nothing to commit"
  else
    if ! git -C "$R" -c user.name="Seyal Zavira" -c user.email="seyal@seyalcraft.net" \
        commit -q -m "Rollout: README, Astro Starlight webbook, GitHub Pages, Releases

Standard shape across the collection:
  * README.md generated from book.yml and the canonical text
  * site/ tracked (only node_modules, dist and caches ignored) so CI can
    build the webbook
  * .github/workflows/deploy-pages.yml builds and deploys to Pages
  * download buttons point at the latest-exports GitHub Release, so no
    EPUB or PDF is ever committed to git"; then
      echo "       commit FAILED"; done_fail=$((done_fail+1)); failed_list="$failed_list $r(commit)"; continue
    fi
    if ! git -C "$R" push -q origin main 2>/tmp/opencode/rpush_$r.err; then
      echo "       push FAILED: $(tail -1 /tmp/opencode/rpush_$r.err)"
      done_fail=$((done_fail+1)); failed_list="$failed_list $r(push)"; continue
    fi
    echo "       pushed"
  fi

  step 6 "enable Pages + wait for CI"
  gh api -X POST "repos/OpenShiaLib/$r/pages" -f build_type=workflow >/dev/null 2>&1 \
    || gh api "repos/OpenShiaLib/$r/pages" >/dev/null 2>&1
  sleep 10
  id=$(gh run list --repo "OpenShiaLib/$r" --limit 1 --json databaseId --jq '.[0].databaseId')
  if [ -z "$id" ]; then
    echo "       no workflow run"; done_fail=$((done_fail+1)); failed_list="$failed_list $r(norun)"; continue
  fi
  if gh run watch "$id" --repo "OpenShiaLib/$r" --exit-status --interval 10 \
       >/tmp/opencode/rwatch_$r.log 2>&1; then
    echo "       CI SUCCESS (run $id)"; done_ok=$((done_ok+1))
  else
    echo "       CI FAILED (run $id):"
    gh run view "$id" --repo "OpenShiaLib/$r" --log-failed 2>&1 | tail -10 | sed 's/^/         /'
    done_fail=$((done_fail+1)); failed_list="$failed_list $r(ci)"
  fi
done

echo "================ rollout done ================"
echo "ok=$done_ok failed=$done_fail"
[ -n "$failed_list" ] && echo "failures:$failed_list"
exit 0
