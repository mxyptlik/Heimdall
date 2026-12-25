#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/Heimdall
git fetch -q origin feat/connection-routing
mkdir -p /workspaces/cross-tasks
: > /workspaces/cross-launch.txt
: > /workspaces/cross-done.txt

sync_worktree() {
  id="$1"; dir="$2"; branch="$3"
  echo "== worktree $id ==" >> /workspaces/cross-launch.txt
  if [ -d "$dir" ]; then
    echo "already exists: $dir" >> /workspaces/cross-launch.txt
    return 0
  fi
  git worktree add -q -b "$branch" "$dir" origin/feat/connection-routing >> /workspaces/cross-launch.txt 2>&1 || return 1
  local uv="$HOME/.local/bin/uv"
  [ -x "$uv" ] || uv="$(command -v uv)"
  (cd "$dir/apps/api" && "$uv" sync --locked -q) >> "/workspaces/cross-sync-$id.txt" 2>&1 || {
    echo "uv sync failed for $id" >> /workspaces/cross-launch.txt
    return 1
  }
  echo "ready: $id" >> /workspaces/cross-launch.txt
}

run_agent() {
  id="$1"; dir="$2"
  mkdir -p "/workspaces/.opencode-data-cross-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-cross-$id" timeout 7200 opencode run \
      -m opencode-go/subq-savant-1.5 \
      --title "Heimdall cross verify $id" \
      "$(cat "/workspaces/cross-tasks/$id.md")" \
      >"/workspaces/cross-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/cross-done.txt
  ) &
}

TASKS="
integration-e2e:/workspaces/agent-verify-e2e:task/verify-integration-e2e
security-redteam:/workspaces/agent-verify-security:task/verify-security-redteam
omissions-regressions:/workspaces/agent-verify-omissions:task/verify-omissions-regressions
"

for line in $TASKS; do
  id="${line%%:*}"
  rest="${line#*:}"
  dir="${rest%%:*}"
  branch="${rest#*:}"
  if sync_worktree "$id" "$dir" "$branch"; then
    echo "launch $id" >> /workspaces/cross-launch.txt
    run_agent "$id" "$dir"
  fi
done
echo "ALL_CROSS_LAUNCHED" >> /workspaces/cross-launch.txt
