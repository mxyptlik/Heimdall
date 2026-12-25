#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1
git fetch -q origin task/t3-fix4-sticky:refs/remotes/origin/task/t3-fix4-sticky task/t3-prompts:refs/remotes/origin/task/t3-prompts task/t3-integration:refs/remotes/origin/task/t3-integration || exit 1
mkdir -p /workspaces/t3-tasks
git show "origin/task/t3-prompts:.t3-tasks/fix4b-s.md" > /workspaces/t3-fix4b-s.md || exit 1
: > /workspaces/t3-fix4b-launch.txt
: > /workspaces/t3-fix4b-done.txt
uv="$HOME/.local/bin/uv"
[ -x "$uv" ] || uv="$(command -v uv)"
dir=/workspaces/agent-t3-fix4b-s
branch=task/t3-fix4b-sticky
if [ -d "$dir" ]; then
  git -C "$dir" fetch -q origin task/t3-fix4-sticky
  git -C "$dir" checkout -q -B "$branch" origin/task/t3-fix4-sticky >> /workspaces/t3-fix4b-launch.txt 2>&1
else
  git worktree add -q -b "$branch" "$dir" origin/task/t3-fix4-sticky >> /workspaces/t3-fix4b-launch.txt 2>&1 || exit 1
fi
(cd "$dir/apps/api" && "$uv" sync --locked -q) >> /workspaces/t3-fix4b-sync-s.txt 2>&1 || exit 1
mkdir -p /workspaces/.opencode-data-t3-fix4b-s
(
  cd "$dir" || exit 1
  XDG_DATA_HOME="/workspaces/.opencode-data-t3-fix4b-s" timeout 10800 opencode run \
    -m opencode-go/deepseek-v4.1-flash \
    --title "Heimdall Task 3 fix4b S design reconcile" \
    "$(cat /workspaces/t3-fix4b-s.md)" \
    > /workspaces/t3-fix4b-s.log 2>&1 </dev/null
  echo "s exit $?" >> /workspaces/t3-fix4b-done.txt
) &
echo "launched s" >> /workspaces/t3-fix4b-launch.txt
echo "ALL_FIX4B_LAUNCHED" >> /workspaces/t3-fix4b-launch.txt
