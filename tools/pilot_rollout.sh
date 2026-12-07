#!/usr/bin/env bash
# Pilot rollout: README + Starlight site + GitHub Pages on the four
# remaining light repositories. masar-al-shia was done by hand first.
set -u
export GH_CONFIG_DIR=/home/seyal/Eshia/.gh
ORG=/home/seyal/Eshia
ROOT=/home/seyal/Eshia-books
PILOT="al-sahifa-al-sajjadiya al-lumaa-al-dimashqiya sharh-khutbat-al-tawhid mishkat-al-anwar"

for r in $PILOT; do
  R="$ROOT/$r"
  echo "================ $r ================"

  echo "  [1/5] build site (starlight)"
  if ! timeout 2400 python3 "$ORG/tools/build_site.py" --repo "$R" --engine starlight \
       > "/tmp/opencode/pilot_$r.log" 2>&1; then
    echo "  FAIL site build:"; tail -5 "/tmp/opencode/pilot_$r.log" | sed 's/^/       /'
    continue
  fi
  grep -oE "OK -> .*" "/tmp/opencode/pilot_$r.log" | tail -1 | sed 's/^/       /'

  echo "  [2/5] README"
  python3 "$ORG/tools/build_readme.py" --repo "$R" | sed 's/^/       /'

  echo "  [3/5] gitignore + workflow"
  cp "$ORG/tools/gitignore.template" "$R/.gitignore"
  mkdir -p "$R/.github/workflows"
  cp "$ORG/tools/github_workflow/deploy-pages.yml" "$R/.github/workflows/deploy-pages.yml"

  echo "  [4/5] commit + push"
  git -C "$R" add .gitignore README.md .github site
  # the unreviewed English translation stays out of this pilot
  git -C "$R" restore --staged content/en 2>/dev/null || true
  if git -C "$R" diff --cached --quiet; then
    echo "       nothing to commit"
  else
    git -C "$R" -c user.name="Seyal Zavira" -c user.email="seyal@seyalcraft.net" \
        commit -q -m "Pilot: README, Astro Starlight webbook, GitHub Pages

One of five light repositories proving the web pipeline before the
other 45 are touched. Same shape as masar-al-shia: generated README,
tracked site/ skeleton, CI build + Pages deploy, book.yml-driven SEO,
and a root index that redirects to the source language." || { echo "       commit FAILED"; continue; }
    if ! git -C "$R" push -q origin main 2>/tmp/opencode/push_$r.err; then
      echo "       push FAILED: $(tail -1 /tmp/opencode/push_$r.err)"; continue
    fi
    echo "       pushed"
  fi

  echo "  [5/5] enable Pages + wait for CI"
  gh api -X POST "repos/OpenShiaLib/$r/pages" -f build_type=workflow >/dev/null 2>&1 \
    || gh api "repos/OpenShiaLib/$r/pages" >/dev/null 2>&1
  sleep 12
  run_id=$(gh run list --repo "OpenShiaLib/$r" --limit 1 --json databaseId \
           --jq '.[0].databaseId')
  if [ -z "$run_id" ]; then echo "       no workflow run found"; continue; fi
  if gh run watch "$run_id" --repo "OpenShiaLib/$r" --exit-status --interval 10 \
       >/tmp/opencode/watch_$r.log 2>&1; then
    echo "       CI SUCCESS (run $run_id)"
  else
    echo "       CI FAILED (run $run_id):"
    gh run view "$run_id" --repo "OpenShiaLib/$r" --log-failed 2>&1 | tail -12 | sed 's/^/         /'
  fi
done
echo "================ done ================"
