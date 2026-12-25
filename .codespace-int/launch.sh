#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/Heimdall
git fetch -q origin feat/connection-routing
mkdir -p /workspaces/integration-tasks
: > /workspaces/integration-launch.txt
: > /workspaces/integration-done.txt

sync_worktree() {
  id="$1"; dir="$2"; branch="$3"
  echo "== worktree $id ==" >> /workspaces/integration-launch.txt
  if [ -d "$dir" ]; then
    echo "already exists: $dir" >> /workspaces/integration-launch.txt
    return 0
  fi
  git worktree add -q -b "$branch" "$dir" origin/feat/connection-routing >> /workspaces/integration-launch.txt 2>&1 || return 1
  local uv="$HOME/.local/bin/uv"
  [ -x "$uv" ] || uv="$(command -v uv)"
  (cd "$dir/apps/api" && "$uv" sync --locked -q) >> "/workspaces/int-sync-$id.txt" 2>&1 || {
    echo "uv sync failed for $id" >> /workspaces/integration-launch.txt
    return 1
  }
  echo "ready: $id" >> /workspaces/integration-launch.txt
}

run_agent() {
  id="$1"; dir="$2"
  mkdir -p "/workspaces/.opencode-data-int-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-int-$id" timeout 7200 opencode run \
      -m opencode-go/subq-savant-1.5 \
      --title "Heimdall integration $id" \
      "$(cat "/workspaces/integration-tasks/$id.md")" \
      >"/workspaces/int-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/integration-done.txt
  ) &
}

TASKS="
adapter-registry-integration:/workspaces/agent-adapter-registry:task/adapter-registry-integration
connection-routing-integration:/workspaces/agent-connection-routing:task/connection-routing-integration
offer-matching-integration:/workspaces/agent-offer-matching:task/offer-matching-integration
cost-fallback-integration:/workspaces/agent-cost-fallback:task/cost-fallback-integration
plan-usage-integration:/workspaces/agent-plan-usage-int:task/plan-usage-integration
receipts-usage-wiring:/workspaces/agent-receipts-wiring:task/receipts-usage-wiring
database-leaving-fix:/workspaces/agent-database-leaving:task/database-leaving-fix
docs-routing-update:/workspaces/agent-docs-routing:task/docs-routing-update
"

READY=""
for line in $TASKS; do
  id="${line%%:*}"
  rest="${line#*:}"
  dir="${rest%%:*}"
  branch="${rest#*:}"
  if sync_worktree "$id" "$dir" "$branch"; then
    READY="$READY $id:$dir"
  fi
done

for item in $READY; do
  id="${item%%:*}"
  dir="${item#*:}"
  echo "launch $id" >> /workspaces/integration-launch.txt
  run_agent "$id" "$dir"
  sleep 1
done
echo "launched:$READY" >> /workspaces/integration-launch.txt
echo "ALL_INTEGRATION_LAUNCHED" >> /workspaces/integration-launch.txt
