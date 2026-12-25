#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1
git fetch -q origin task/t3-fix4b-sticky:refs/remotes/origin/task/t3-fix4b-sticky task/t3-prompts:refs/remotes/origin/task/t3-prompts || exit 1
mkdir -p /workspaces/t3-tasks
git show "origin/task/t3-prompts:.t3-tasks/fix4c-s.md" > /workspaces/t3-fix4c-s.md || exit 1
: > /workspaces/t3-fix4c-launch.txt
: > /workspaces/t3-fix4c-done.txt
uv="$HOME/.local/bin/uv"
[ -x "$uv" ] || uv="$(command -v uv)"
dir=/workspaces/agent-t3-fix4c-s
branch=task/t3-fix4c-sticky
if [ -d "$dir" ]; then
  git -C "$dir" fetch -q origin task/t3-fix4b-sticky
  git -C "$dir" checkout -q -B "$branch" origin/task/t3-fix4b-sticky >> /workspaces/t3-fix4c-launch.txt 2>&1
else
  git worktree add -q -b "$branch" "$dir" origin/task/t3-fix4b-sticky >> /workspaces/t3-fix4c-launch.txt 2>&1 || exit 1
fi
(cd "$dir/apps/api" && "$uv" sync --locked -q) >> /workspaces/t3-fix4c-sync-s.txt 2>&1 || exit 1
mkdir -p /workspaces/.opencode-data-t3-fix4c-s
(
  cd "$dir" || exit 1
  XDG_DATA_HOME="/workspaces/.opencode-data-t3-fix4c-s" timeout 10800 opencode run \
    -m opencode-go/deepseek-v4.1-flash \
    --title "Heimdall Task 3 fix4c S verify4 fixes" \
    "$(cat /workspaces/t3-fix4c-s.md)" \
    > /workspaces/t3-fix4c-s.log 2>&1 </dev/null
  echo "s exit $?" >> /workspaces/t3-fix4c-done.txt
) &
echo "launched s" >> /workspaces/t3-fix4c-launch.txt
echo "ALL_FIX4C_LAUNCHED" >> /workspaces/t3-fix4c-launch.txt
