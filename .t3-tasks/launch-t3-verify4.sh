#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1
git fetch -q origin task/t3-fix4b-sticky:refs/remotes/origin/task/t3-fix4b-sticky task/t3-prompts:refs/remotes/origin/task/t3-prompts task/t3-integration:refs/remotes/origin/task/t3-integration || exit 1
mkdir -p /workspaces/t3-tasks
: > /workspaces/t3-verify4-launch.txt
: > /workspaces/t3-verify4-done.txt
uv="$HOME/.local/bin/uv"
[ -x "$uv" ] || uv="$(command -v uv)"
while IFS='|' read -r id dir branch title src; do
  [ -n "$id" ] || continue
  git show "origin/task/t3-prompts:.t3-tasks/$src" > "/workspaces/t3-verify4-$id.md" || exit 1
  echo "== verify4 $id ==" >> /workspaces/t3-verify4-launch.txt
  if [ -d "$dir" ]; then
    git -C "$dir" fetch -q origin task/t3-fix4b-sticky
    git -C "$dir" checkout -q -B "$branch" origin/task/t3-fix4b-sticky >> /workspaces/t3-verify4-launch.txt 2>&1
  else
    git worktree add -q -b "$branch" "$dir" origin/task/t3-fix4b-sticky >> /workspaces/t3-verify4-launch.txt 2>&1 || { echo "worktree failed $id" >> /workspaces/t3-verify4-launch.txt; continue; }
  fi
  (cd "$dir/apps/api" && "$uv" sync --locked -q) >> "/workspaces/t3-verify4-sync-$id.txt" 2>&1 || { echo "uv sync failed $id" >> /workspaces/t3-verify4-launch.txt; continue; }
  echo "ready $id" >> /workspaces/t3-verify4-launch.txt
  mkdir -p "/workspaces/.opencode-data-t3-verify4-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-t3-verify4-$id" timeout 10800 opencode run \
      -m opencode-go/deepseek-v4.1-flash \
      --title "Heimdall Task 3 verify4 $title" \
      "$(cat "/workspaces/t3-verify4-$id.md")" \
      > "/workspaces/t3-verify4-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/t3-verify4-done.txt
  ) &
  echo "launched $id" >> /workspaces/t3-verify4-launch.txt
  sleep 1
done <<'TASKS'
sweep|/workspaces/agent-t3-verify4-sweep|task/t3-verify4-sweep|Sweep|verify4-sweep.md
session|/workspaces/agent-t3-verify4-session|task/t3-verify4-session|Session readers|verify4-session.md
delete|/workspaces/agent-t3-verify4-delete|task/t3-verify4-delete|Settle-delete locking|verify4-delete.md
int|/workspaces/agent-t3-verify4-int|task/t3-verify4-int|Integration full suite|verify4-int.md
TASKS
echo "ALL_VERIFY4_LAUNCHED" >> /workspaces/t3-verify4-launch.txt
