#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1
git fetch -q origin task/t3-prompts:refs/remotes/origin/task/t3-prompts task/t3-integration:refs/remotes/origin/task/t3-integration task/claude-cache-write-pricing:refs/remotes/origin/task/claude-cache-write-pricing || exit 1
mkdir -p /workspaces/t3-tasks
: > /workspaces/swarm-next-launch.txt
: > /workspaces/cache-verify-done.txt
: > /workspaces/5a-done.txt
uv="$HOME/.local/bin/uv"
[ -x "$uv" ] || uv="$(command -v uv)"

# 3 cache-fix verifiers (read-only worktrees from task/claude-cache-write-pricing)
while IFS='|' read -r id dir branch title src; do
  [ -n "$id" ] || continue
  git show "origin/task/t3-prompts:.t3-tasks/$src" > "/workspaces/cache-verify-$id.md" || exit 1
  echo "== cache verify $id ==" >> /workspaces/swarm-next-launch.txt
  if [ -d "$dir" ]; then
    git -C "$dir" fetch -q origin task/claude-cache-write-pricing
    git -C "$dir" checkout -q -B "$branch" origin/task/claude-cache-write-pricing >> /workspaces/swarm-next-launch.txt 2>&1
  else
    git worktree add -q -b "$branch" "$dir" origin/task/claude-cache-write-pricing >> /workspaces/swarm-next-launch.txt 2>&1 || { echo "worktree failed $id" >> /workspaces/swarm-next-launch.txt; continue; }
  fi
  (cd "$dir/apps/api" && "$uv" sync --locked -q) >> "/workspaces/cache-verify-sync-$id.txt" 2>&1 || { echo "uv sync failed $id" >> /workspaces/swarm-next-launch.txt; continue; }
  echo "ready $id" >> /workspaces/swarm-next-launch.txt
  mkdir -p "/workspaces/.opencode-data-cache-verify-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-cache-verify-$id" timeout 10800 opencode run \
      -m opencode-go/deepseek-v4.1-flash \
      --title "Heimdall Cache verify $title" \
      "$(cat "/workspaces/cache-verify-$id.md")" \
      > "/workspaces/cache-verify-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/cache-verify-done.txt
  ) &
  echo "launched $id" >> /workspaces/swarm-next-launch.txt
  sleep 1
done <<'TASKS'
func|/workspaces/agent-cache-verify-func|task/cache-verify-func|Functionality|cache-verify-func.md
bug|/workspaces/agent-cache-verify-bug|task/cache-verify-bug|BugSearch|cache-verify-bug.md
int|/workspaces/agent-cache-verify-int|task/cache-verify-int|Integration|cache-verify-int.md
TASKS

# 5a connection reorder implementation
git show "origin/task/t3-prompts:.t3-tasks/5a-reorder.md" > /workspaces/5a-reorder.md || exit 1
echo "== 5a reorder ==" >> /workspaces/swarm-next-launch.txt
dir=/workspaces/agent-5a-reorder
branch=task/connections-reorder
if [ -d "$dir" ]; then
  git -C "$dir" fetch -q origin task/t3-integration
  git -C "$dir" checkout -q -B "$branch" origin/task/t3-integration >> /workspaces/swarm-next-launch.txt 2>&1
else
  git branch -D "$branch" >/dev/null 2>&1
  git worktree add -q -b "$branch" "$dir" origin/task/t3-integration >> /workspaces/swarm-next-launch.txt 2>&1 || { echo "worktree failed 5a" >> /workspaces/swarm-next-launch.txt; }
fi
if [ -d "$dir" ]; then
  (cd "$dir/apps/api" && "$uv" sync --locked -q) >> /workspaces/5a-sync.txt 2>&1 || echo "uv sync failed 5a" >> /workspaces/swarm-next-launch.txt
  if [ -x "$dir/apps/api/.venv/bin/python" ]; then
    echo "ready 5a" >> /workspaces/swarm-next-launch.txt
    mkdir -p /workspaces/.opencode-data-5a-reorder
    (
      cd "$dir" || exit 1
      XDG_DATA_HOME="/workspaces/.opencode-data-5a-reorder" timeout 10800 opencode run \
        -m opencode-go/deepseek-v4.1-flash \
        --title "Heimdall 5a connection reorder" \
        "$(cat /workspaces/5a-reorder.md)" \
        > /workspaces/5a-reorder.log 2>&1 </dev/null
      echo "5a exit $?" >> /workspaces/5a-done.txt
    ) &
    echo "launched 5a" >> /workspaces/swarm-next-launch.txt
  fi
fi
echo "ALL_SWARM_NEXT_LAUNCHED" >> /workspaces/swarm-next-launch.txt
