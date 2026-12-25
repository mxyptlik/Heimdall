#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/Heimdall
git fetch -q origin feat/connection-routing
mkdir -p /workspaces/web-tasks
: > /workspaces/web-launch.txt
: > /workspaces/web-done.txt

prepare() {
  id="$1"; dir="$2"; branch="$3"; kind="$4"
  echo "== worktree $id ==" >> /workspaces/web-launch.txt
  if [ -d "$dir" ]; then
    echo "already exists: $dir" >> /workspaces/web-launch.txt
  else
    git worktree add -q -b "$branch" "$dir" origin/feat/connection-routing >> /workspaces/web-launch.txt 2>&1 || return 1
  fi
  if [ "$kind" = "web" ]; then
    (cd "$dir" && pnpm install --frozen-lockfile --prefer-offline) > "/workspaces/web-sync-$id.txt" 2>&1 || {
      echo "pnpm install failed for $id" >> /workspaces/web-launch.txt
      return 1
    }
  else
    local uv="$HOME/.local/bin/uv"
    [ -x "$uv" ] || uv="$(command -v uv)"
    (cd "$dir/apps/api" && "$uv" sync --locked -q) > "/workspaces/web-sync-$id.txt" 2>&1 || {
      echo "uv sync failed for $id" >> /workspaces/web-launch.txt
      return 1
    }
  fi
  echo "ready: $id" >> /workspaces/web-launch.txt
}

run_one() {
  id="$1"; dir="$2"
  mkdir -p "/workspaces/.opencode-data-web-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-web-$id" timeout 7200 opencode run \
      -m opencode-go/subq-savant-1.5 \
      --title "Heimdall web $id" \
      "$(cat "/workspaces/web-tasks/$id.md")" \
      >"/workspaces/web-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/web-done.txt
  )
}

# Task 1 then Task 6 sequentially in one worktree (Task 6 verifies/tests Task 1 output).
if prepare web-connections /workspaces/agent-web-connections task/frontend-connections-page web; then
  echo "launch frontend-connections-page then frontend-connections-tests" >> /workspaces/web-launch.txt
  (
    run_one frontend-connections-page /workspaces/agent-web-connections
    run_one frontend-connections-tests /workspaces/agent-web-connections
  ) &
fi

if prepare web-controls /workspaces/agent-web-controls-prototype task/frontend-controls-prototype web; then
  echo "launch frontend-controls-prototype" >> /workspaces/web-launch.txt
  (
    run_one frontend-controls-prototype /workspaces/agent-web-controls-prototype
  ) &
fi

if prepare review-merged /workspaces/agent-review-merged task/review-merged api; then
  echo "launch review-merged" >> /workspaces/web-launch.txt
  (
    run_one review-merged /workspaces/agent-review-merged
  ) &
fi
echo "ALL_WEB_LAUNCHED" >> /workspaces/web-launch.txt
