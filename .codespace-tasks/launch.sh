#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/Heimdall
git fetch -q origin feat/connection-routing
mkdir -p /workspaces/tasks
: > /workspaces/launch.txt
: > /workspaces/routing-done.txt

sync_worktree() {
  id="$1"; dir="$2"; branch="$3"
  echo "== worktree $id ==" >> /workspaces/launch.txt
  if [ -d "$dir" ]; then
    echo "already exists: $dir" >> /workspaces/launch.txt
    return 0
  fi
  git worktree add -q -b "$branch" "$dir" origin/feat/connection-routing >> /workspaces/launch.txt 2>&1 || return 1
  local uv="$HOME/.local/bin/uv"
  [ -x "$uv" ] || uv="$(command -v uv)"
  (cd "$dir/apps/api" && "$uv" sync --locked -q) >> "/workspaces/sync-$id.txt" 2>&1 || {
    echo "uv sync failed for $id" >> /workspaces/launch.txt
    return 1
  }
  echo "ready: $id" >> /workspaces/launch.txt
}

run_agent() {
  id="$1"; dir="$2"
  mkdir -p "/workspaces/.opencode-data-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-$id" timeout 7200 opencode run \
      -m opencode-go/subq-savant-1.5 \
      --title "Heimdall $id" \
      "$(cat "/workspaces/tasks/$id.md")" \
      >"/workspaces/$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/routing-done.txt
  ) &
}

TASKS="
adapter-openrouter:/workspaces/agent-openrouter:task/adapter-openrouter
adapter-openai:/workspaces/agent-openai:task/adapter-openai
adapter-anthropic:/workspaces/agent-anthropic:task/adapter-anthropic
adapter-google:/workspaces/agent-google:task/adapter-google
adapter-opencode-go:/workspaces/agent-opencode-go:task/adapter-opencode-go
adapter-opencode-zen:/workspaces/agent-opencode-zen:task/adapter-opencode-zen
adapter-vercel:/workspaces/agent-vercel:task/adapter-vercel
adapter-costs:/workspaces/agent-costs:task/adapter-costs
routing-chooser:/workspaces/agent-routing-chooser:task/routing-chooser
offer-card-guard:/workspaces/agent-offer-card-guard:task/offer-card-guard
plan-usage:/workspaces/agent-plan-usage:task/plan-usage
connection-routes-refresh:/workspaces/agent-connection-routes-refresh:task/connection-routes-refresh
receipts-usage-connections:/workspaces/agent-receipts-connections:task/receipts-usage-connections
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
  echo "launch $id" >> /workspaces/launch.txt
  run_agent "$id" "$dir"
  sleep 1
done
echo "launched:$READY" >> /workspaces/launch.txt
echo "ALL_LAUNCHED" >> /workspaces/launch.txt
