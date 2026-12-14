#!/usr/bin/env bash
# Record what was built in state/built.json on top of the latest branch head and push.
#
# usage: commit-state.sh <plan.json> [patches.json]
# env:   BRANCH (default main), COMMIT_MESSAGE
set -euo pipefail

plan=$(readlink -f "$1")
patches=${2:+$(readlink -f "$2")}
branch=${BRANCH:-main}
: "${COMMIT_MESSAGE:?}"

git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'

for attempt in 1 2 3 4 5; do
  git fetch -q origin "$branch"
  git checkout -q -f -B "$branch" "origin/$branch"
  git clean -qfd pkgs
  python3 scripts/update-state.py --plan "$plan" ${patches:+--patches "$patches"}
  git add state/built.json
  if git diff --cached --quiet; then
    echo "state_unchanged"
    exit 0
  fi
  git commit -q -m "$COMMIT_MESSAGE"
  if git push -q origin "HEAD:$branch"; then
    git log -1 --format='state_commit=%H'
    exit 0
  fi
  sleep $((attempt * 5))
done
echo "error=push_failed branch=$branch" >&2
exit 1
