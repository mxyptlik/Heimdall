#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1
git fetch -q origin task/t3-integration:refs/remotes/origin/task/t3-integration task/t3-prompts:refs/remotes/origin/task/t3-prompts || exit 1
mkdir -p /workspaces/t3-tasks
for id in s r p; do
  git show "origin/task/t3-prompts:.t3-tasks/fix2-$id.md" > "/workspaces/t3-fix2-$id.md" || exit 1
done
: > /workspaces/t3-fix2-launch.txt
: > /workspaces/t3-fix2-done.txt
uv="$HOME/.local/bin/uv"
[ -x "$uv" ] || uv="$(command -v uv)"

while IFS='|' read -r id dir branch title; do
  [ -n "$id" ] || continue
  echo "== fix2 $id ==" >> /workspaces/t3-fix2-launch.txt
  if [ -d "$dir" ]; then
    git -C "$dir" fetch -q origin task/t3-integration
    git -C "$dir" checkout -q -B "$branch" origin/task/t3-integration >> /workspaces/t3-fix2-launch.txt 2>&1
  else
    git worktree add -q -b "$branch" "$dir" origin/task/t3-integration >> /workspaces/t3-fix2-launch.txt 2>&1 || {
      echo "worktree failed $id" >> /workspaces/t3-fix2-launch.txt
      continue
    }
  fi
  (cd "$dir/apps/api" && "$uv" sync --locked -q) >> "/workspaces/t3-fix2-sync-$id.txt" 2>&1 || {
    echo "uv sync failed $id" >> /workspaces/t3-fix2-launch.txt
    continue
  }
  echo "ready $id" >> /workspaces/t3-fix2-launch.txt
  mkdir -p "/workspaces/.opencode-data-t3-fix2-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-t3-fix2-$id" timeout 10800 opencode run \
      -m opencode-go/deepseek-v4.1-flash \
      --title "Heimdall Task 3 fix2 $title" \
      "$(cat "/workspaces/t3-fix2-$id.md")" \
      > "/workspaces/t3-fix2-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/t3-fix2-done.txt
  ) &
  echo "launched $id" >> /workspaces/t3-fix2-launch.txt
  sleep 1
done <<'TASKS'
s|/workspaces/agent-t3-fix2-s|task/t3-fix2-sticky|S sticky concurrency tickets
r|/workspaces/agent-t3-fix2-r|task/t3-fix2-routing|R routing failover offers cooldown
p|/workspaces/agent-t3-fix2-p|task/t3-fix2-plan-low|P plan refresh docs controls
TASKS
echo "ALL_FIX2_LAUNCHED" >> /workspaces/t3-fix2-launch.txt
