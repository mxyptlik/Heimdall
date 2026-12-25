#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1
git fetch -q origin task/scorecard-filter:refs/remotes/origin/task/scorecard-filter task/t3-prompts:refs/remotes/origin/task/t3-prompts || exit 1
mkdir -p /workspaces/t3-tasks
: > /workspaces/t1-verify-launch.txt
: > /workspaces/t1-verify-done.txt
uv="$HOME/.local/bin/uv"
[ -x "$uv" ] || uv="$(command -v uv)"
while IFS='|' read -r id dir branch title; do
  [ -n "$id" ] || continue
  git show "origin/task/t3-prompts:.t3-tasks/t1-verify-$id.md" > "/workspaces/t1-verify-$id.md" || exit 1
  echo "== t1 verify $id ==" >> /workspaces/t1-verify-launch.txt
  if [ -d "$dir" ]; then
    git -C "$dir" fetch -q origin task/scorecard-filter
    git -C "$dir" checkout -q -B "$branch" origin/task/scorecard-filter >> /workspaces/t1-verify-launch.txt 2>&1
  else
    git worktree add -q -b "$branch" "$dir" origin/task/scorecard-filter >> /workspaces/t1-verify-launch.txt 2>&1 || { echo "worktree failed $id" >> /workspaces/t1-verify-launch.txt; continue; }
  fi
  (cd "$dir/apps/api" && "$uv" sync --locked -q) >> "/workspaces/t1-verify-sync-$id.txt" 2>&1 || { echo "uv sync failed $id" >> /workspaces/t1-verify-launch.txt; continue; }
  echo "ready $id" >> /workspaces/t1-verify-launch.txt
  mkdir -p "/workspaces/.opencode-data-t1-verify-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-t1-verify-$id" timeout 10800 opencode run \
      -m opencode-go/deepseek-v4.1-flash \
      --title "Heimdall Task 1 verify $title" \
      "$(cat "/workspaces/t1-verify-$id.md")" \
      > "/workspaces/t1-verify-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/t1-verify-done.txt
  ) &
  echo "launched $id" >> /workspaces/t1-verify-launch.txt
  sleep 1
done <<'TASKS'
func|/workspaces/agent-t1-verify-func|task/t1-verify-func|Functionality
bug|/workspaces/agent-t1-verify-bug|task/t1-verify-bug|BugSearch
sec|/workspaces/agent-t1-verify-sec|task/t1-verify-sec|Security
int|/workspaces/agent-t1-verify-int|task/t1-verify-int|Integration
TASKS
echo "ALL_T1_VERIFY_LAUNCHED" >> /workspaces/t1-verify-launch.txt
