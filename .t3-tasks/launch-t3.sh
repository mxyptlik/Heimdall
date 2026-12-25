#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1
git fetch -q origin task/t3-prompts:refs/remotes/origin/task/t3-prompts
git fetch -q origin feat/connection-routing:refs/remotes/origin/feat/connection-routing
PROMPTS_REF=refs/remotes/origin/task/t3-prompts
mkdir -p /workspaces/t3-tasks
for id in 1a 1b 1c 1d; do
  git show "$PROMPTS_REF:.t3-tasks/t3-$id.md" > "/workspaces/t3-tasks/$id.md" || exit 1
done
: > /workspaces/t3-launch.txt
: > /workspaces/t3-done.txt

sync_worktree() {
  id="$1"; dir="$2"; branch="$3"
  echo "== worktree $id ==" >> /workspaces/t3-launch.txt
  if [ -d "$dir" ]; then
    echo "already exists: $dir" >> /workspaces/t3-launch.txt
    return 0
  fi
  git worktree add -q -b "$branch" "$dir" origin/feat/connection-routing >> /workspaces/t3-launch.txt 2>&1 || return 1
  local uv="$HOME/.local/bin/uv"
  [ -x "$uv" ] || uv="$(command -v uv)"
  (cd "$dir/apps/api" && "$uv" sync --locked -q) >> "/workspaces/t3-sync-$id.txt" 2>&1 || {
    echo "uv sync failed for $id" >> /workspaces/t3-launch.txt
    return 1
  }
  echo "ready: $id" >> /workspaces/t3-launch.txt
}

run_agent() {
  id="$1"; dir="$2"; title="$3"
  mkdir -p "/workspaces/.opencode-data-t3-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-t3-$id" timeout 10800 opencode run \
      -m opencode-go/subq-savant-1.5 \
      --title "Heimdall Task 3 $title" \
      "$(cat "/workspaces/t3-tasks/$id.md")" \
      >"/workspaces/t3-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/t3-done.txt
  ) &
}

while IFS='|' read -r id dir branch title; do
  [ -n "$id" ] || continue
  if sync_worktree "$id" "$dir" "$branch"; then
    echo "launch $id" >> /workspaces/t3-launch.txt
    run_agent "$id" "$dir" "$title"
    sleep 1
  fi
done <<'TASKS'
1a|/workspaces/agent-t3-1a|task/t3-1a-offer-hold|1a offer-backed hold
1b|/workspaces/agent-t3-1b|task/t3-1b-plan-usage|1b plan-limit backoff
1c|/workspaces/agent-t3-1c|task/t3-1c-sticky|1c sticky named connections
1d|/workspaces/agent-t3-1d|task/t3-1d-controls|1d identity and controls
TASKS
echo "ALL_T3_LAUNCHED" >> /workspaces/t3-launch.txt
