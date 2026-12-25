#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1
git fetch -q origin task/t3-integration:refs/remotes/origin/task/t3-integration task/t3-prompts:refs/remotes/origin/task/t3-prompts || exit 1
mkdir -p /workspaces/t3-tasks
git show "origin/task/t3-prompts:.t3-tasks/cache-fix.md" > /workspaces/cache-fix.md || exit 1
: > /workspaces/cache-fix-launch.txt
: > /workspaces/cache-fix-done.txt
uv="$HOME/.local/bin/uv"
[ -x "$uv" ] || uv="$(command -v uv)"
dir=/workspaces/agent-claude-cache
branch=task/claude-cache-write-pricing
if [ -d "$dir" ]; then
  git -C "$dir" fetch -q origin task/t3-integration
  git -C "$dir" checkout -q -B "$branch" origin/task/t3-integration >> /workspaces/cache-fix-launch.txt 2>&1
else
  git worktree add -q -b "$branch" "$dir" origin/task/t3-integration >> /workspaces/cache-fix-launch.txt 2>&1 || exit 1
fi
(cd "$dir/apps/api" && "$uv" sync --locked -q) >> /workspaces/cache-fix-sync.txt 2>&1 || exit 1
mkdir -p /workspaces/.opencode-data-cache-fix
(
  cd "$dir" || exit 1
  XDG_DATA_HOME="/workspaces/.opencode-data-cache-fix" timeout 10800 opencode run \
    -m opencode-go/deepseek-v4.1-flash \
    --title "Heimdall Claude 1h cache write pricing fix" \
    "$(cat /workspaces/cache-fix.md)" \
    > /workspaces/cache-fix.log 2>&1 </dev/null
  echo "cache exit $?" >> /workspaces/cache-fix-done.txt
) &
echo "launched cache-fix" >> /workspaces/cache-fix-launch.txt
echo "ALL_CACHE_FIX_LAUNCHED" >> /workspaces/cache-fix-launch.txt
