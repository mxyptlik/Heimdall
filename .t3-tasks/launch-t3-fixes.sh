#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1
git fetch -q origin task/t3-integration:refs/remotes/origin/task/t3-integration task/t3-prompts:refs/remotes/origin/task/t3-prompts || exit 1
mkdir -p /workspaces/t3-tasks
for id in a b c d; do
  git show "origin/task/t3-prompts:.t3-tasks/fix-$id.md" > "/workspaces/t3-fix-$id.md" || exit 1
done
: > /workspaces/t3-fix-launch.txt
: > /workspaces/t3-fix-done.txt
uv="$HOME/.local/bin/uv"
[ -x "$uv" ] || uv="$(command -v uv)"

while IFS='|' read -r id dir branch title; do
  [ -n "$id" ] || continue
  echo "== fix $id ==" >> /workspaces/t3-fix-launch.txt
  if [ -d "$dir" ]; then
    git -C "$dir" fetch -q origin task/t3-integration
    git -C "$dir" checkout -q -B "$branch" origin/task/t3-integration >> /workspaces/t3-fix-launch.txt 2>&1
  else
    git worktree add -q -b "$branch" "$dir" origin/task/t3-integration >> /workspaces/t3-fix-launch.txt 2>&1 || {
      echo "worktree failed $id" >> /workspaces/t3-fix-launch.txt
      continue
    }
  fi
  (cd "$dir/apps/api" && "$uv" sync --locked -q) >> "/workspaces/t3-fix-sync-$id.txt" 2>&1 || {
    echo "uv sync failed $id" >> /workspaces/t3-fix-launch.txt
    continue
  }
  echo "ready $id" >> /workspaces/t3-fix-launch.txt
  mkdir -p "/workspaces/.opencode-data-t3-fix-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-t3-fix-$id" timeout 10800 opencode run \
      -m opencode-go/deepseek-v4.1-flash \
      --title "Heimdall Task 3 fix $title" \
      "$(cat "/workspaces/t3-fix-$id.md")" \
      > "/workspaces/t3-fix-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/t3-fix-done.txt
  ) &
  echo "launched $id" >> /workspaces/t3-fix-launch.txt
  sleep 1
done <<'TASKS'
a|/workspaces/agent-t3-fix-a|task/t3-fix-a-sticky|A sticky rollback concurrency
b|/workspaces/agent-t3-fix-b|task/t3-fix-b-routing|B routing offers cooldown
c|/workspaces/agent-t3-fix-c|task/t3-fix-c-controls|C controls keys preferences
d|/workspaces/agent-t3-fix-d|task/t3-fix-d-plan-docs|D plan docs migration
TASKS
echo "ALL_FIXES_LAUNCHED" >> /workspaces/t3-fix-launch.txt
