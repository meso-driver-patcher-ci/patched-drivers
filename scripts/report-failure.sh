#!/usr/bin/env bash
# Open an issue for a failed scheduled build, or comment on the open one with the same title.
# The title names the packages the run was building (every package if detection itself failed).
#
# env: GH_REPO, GH_TOKEN, RUN_URL, and optionally DRIVERS, KERNEL_VER, NV_VER
set -euo pipefail
: "${RUN_URL:?}"

drivers=${DRIVERS:-}
if [[ -z $drivers ]]; then
  drivers=$(find "$(dirname "$(dirname "$(readlink -f "$0")")")/pkgs" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | sort | paste -sd, | sed 's/,/, /g')
fi
title="build failed for $drivers"

body="\`\`\`
run=$RUN_URL
linux-cachyos=${KERNEL_VER:-}
nvidia=${NV_VER:-}
\`\`\`"

num=$(TITLE="$title" gh issue list --state open --limit 100 --json number,title \
  --jq '.[] | select(.title == env.TITLE) | .number' | head -n1)

if [[ -n $num ]]; then
  gh issue comment "$num" --body "$body"
else
  gh issue create --title "$title" --body "$body"
fi
