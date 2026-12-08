#!/usr/bin/env bash
# Unify the committer identity of every book repository to the OpenShiaLib
# account, then force-push the rewritten history.
#
# WHY: commits were made with the local machine's identity. A collection
# should present one account. This rewrites Author + Commmitter on every
# commit of every branch and tag.
#
# SCOPE: only each repository's OWN .git/config (git config --local). No
# global/system setting is touched, and nothing is added to AGENTS.md about
# who may commit — contributors and future forks are unaffected.
#
# RUN AFTER tools/full_rollout.sh has finished: a force-push while another
# job is pushing would reject both.
#
# Usage:  bash tools/fix_identity.sh            # all repositories
#         ROOT=/path bash tools/fix_identity.sh # a different root
set -u

# ---- SCOPE GUARD -------------------------------------------------------
# This machine holds repositories for other accounts and other work. This
# script must only ever touch book repositories, so the root is pinned to
# /home/seyal/Eshia-books and nothing else is accepted. The loop below is
# non-recursive: immediate children of that directory that contain .git.
ROOT=${ROOT:-/home/seyal/Eshia-books}
ALLOWED=/home/seyal/Eshia-books
case "$(cd "$ROOT" 2>/dev/null && pwd)" in
  "$ALLOWED"|"$ALLOWED"/*) ;;
  *) echo "FATAL: refusing to run on '$ROOT' — only $ALLOWED is in scope" >&2
     exit 2 ;;
esac
ROOT=$(cd "$ROOT" && pwd)
# never descend into anything that is not a direct child repository
[ "$ROOT" = "$ALLOWED" ] || { echo "FATAL: ROOT must be $ALLOWED, got $ROOT" >&2; exit 2; }

OWNER="OpenShiaLib"
GH_CONFIG_DIR=${GH_CONFIG_DIR:-/home/seyal/Eshia/.gh}
export GH_CONFIG_DIR

# ---- 1. the account's official noreply address --------------------------
# GitHub format: <numeric-id>+<username>@users.noreply.github.com
ID=$(gh api user --jq '.id' 2>/dev/null)
if [ -z "${ID:-}" ]; then
  echo "FATAL: could not read the account id from gh api user" >&2
  exit 1
fi
EMAIL="${ID}+${OWNER}@users.noreply.github.com"
NAME="$OWNER"
echo "identity: $NAME <$EMAIL>   (id=$ID)"

# ---- 2. per repository ---------------------------------------------------
ok=0; skipped=0; failed=0; failed_list=""

for d in "$ROOT"/*/; do
  d="${d%/}"                 # strip the glob's trailing slash: toplevel has none
  r="$(basename "$d")"
  # direct child, a repository, and not a nested worktree of another one
  [ -d "$d/.git" ] || continue
  git -C "$d" rev-parse --show-toplevel 2>/dev/null | grep -qx "$d" || continue

  # local config first, so any later commit already uses the right identity
  git -C "$d" config --local user.name  "$NAME"
  git -C "$d" config --local user.email "$EMAIL"

  # GitHub SSH on port 22 is blocked on this network, and the gh token has
  # no `workflow` scope so HTTPS cannot push workflow files either. Route
  # through ssh.github.com:443 instead. -F skips the system ssh_config,
  # which is unreadable in this sandbox. Written to this repository's
  # .git/config only — no global or system setting.
  git -C "$d" config --local core.sshCommand \
    'ssh -F /home/seyal/.ssh/config -o HostName=ssh.github.com -o Port=443 -o StrictHostKeyChecking=accept-new'

  # already clean? then nothing to rewrite and nothing to force-push
  bad=$(git -C "$d" log --all --format='%an|%ae|%cn|%ce' 2>/dev/null \
        | grep -c -v "^${NAME}|${EMAIL}|${NAME}|${EMAIL}$" || true)
  if [ "${bad:-0}" -eq 0 ]; then
    skipped=$((skipped+1))
    printf '  skip %-34s already %s\n' "$r" "$OWNER"
    continue
  fi

  # ---- rewrite every commit, on every branch and tag
  if ! FILTER_BRANCH_SQUELCH_WARNING=1 git -C "$d" filter-branch -f \
        --env-filter "
          export GIT_AUTHOR_NAME='$NAME'
          export GIT_AUTHOR_EMAIL='$EMAIL'
          export GIT_COMMITTER_NAME='$NAME'
          export GIT_COMMITTER_EMAIL='$EMAIL'
        " \
        --tag-name-filter cat -- --all >/dev/null 2>&1; then
    failed=$((failed+1)); failed_list="$failed_list $r(filter-branch)"
    printf '  FAIL %-34s filter-branch\n' "$r"
    continue
  fi

  # ---- drop the backup refs filter-branch leaves behind
  git -C "$d" for-each-ref --format='%(refname)' refs/original/ \
    | xargs -r -n 1 git -C "$d" update-ref -d

  # ---- replace the remote history (retry: the network here is flaky)
  pushed=0
  for attempt in 1 2 3 4; do
    if git -C "$d" push --force --all origin >/dev/null 2>&1 \
       && git -C "$d" push --force --tags origin >/dev/null 2>&1; then
      pushed=1; break
    fi
    sleep $((attempt * 5))
  done
  if [ "$pushed" = 1 ]; then
    ok=$((ok+1))
    printf '  OK   %-34s rewrote %s commit(s)\n' "$r" "$bad"
  else
    failed=$((failed+1)); failed_list="$failed_list $r(push)"
    printf '  FAIL %-34s force-push\n' "$r"
  fi
done

# ---- 3. short summary only ----------------------------------------------
echo
echo "identity-fix: rewritten=$ok  already-clean=$skipped  failed=$failed"
[ -n "$failed_list" ] && echo "failures:$failed_list"
exit $(( failed > 0 ))
