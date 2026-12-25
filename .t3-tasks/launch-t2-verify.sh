#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1
git fetch -q origin task/provider-fact-enrichment:refs/remotes/origin/task/provider-fact-enrichment task/t3-prompts:refs/remotes/origin/task/t3-prompts task/t3-integration:refs/remotes/origin/task/t3-integration || exit 1
mkdir -p /workspaces/t3-tasks
: > /workspaces/t2-verify-launch.txt
: > /workspaces/t2-verify-done.txt
uv="$HOME/.local/bin/uv"
[ -x "$uv" ] || uv="$(command -v uv)"
while IFS='|' read -r id dir branch title; do
  [ -n "$id" ] || continue
  git show "origin/task/t3-prompts:.t3-tasks/t2-verify-$id.md" > "/workspaces/t2-verify-$id.md" || exit 1
  echo "== t2 verify $id ==" >> /workspaces/t2-verify-launch.txt
  if [ -d "$dir" ]; then
    git -C "$dir" fetch -q origin task/provider-fact-enrichment
    git -C "$dir" checkout -q -B "$branch" origin/task/provider-fact-enrichment >> /workspaces/t2-verify-launch.txt 2>&1
  else
    git worktree add -q -b "$branch" "$dir" origin/task/provider-fact-enrichment >> /workspaces/t2-verify-launch.txt 2>&1 || { echo "worktree failed $id" >> /workspaces/t2-verify-launch.txt; continue; }
  fi
  (cd "$dir/apps/api" && "$uv" sync --locked -q) >> "/workspaces/t2-verify-sync-$id.txt" 2>&1 || { echo "uv sync failed $id" >> /workspaces/t2-verify-launch.txt; continue; }
  echo "ready $id" >> /workspaces/t2-verify-launch.txt
  mkdir -p "/workspaces/.opencode-data-t2-verify-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-t2-verify-$id" timeout 10800 opencode run \
      -m opencode-go/deepseek-v4.1-flash \
      --title "Heimdall Task 2 verify $title" \
      "$(cat "/workspaces/t2-verify-$id.md")" \
      > "/workspaces/t2-verify-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/t2-verify-done.txt
  ) &
  echo "launched $id" >> /workspaces/t2-verify-launch.txt
  sleep 1
done <<'TASKS'
func|/workspaces/agent-t2-verify-func|task/t2-verify-func|Functionality
bug|/workspaces/agent-t2-verify-bug|task/t2-verify-bug|BugSearch
sec|/workspaces/agent-t2-verify-sec|task/t2-verify-sec|Security
int|/workspaces/agent-t2-verify-int|task/t2-verify-int|Integration
TASKS
echo "ALL_T2_VERIFY_LAUNCHED" >> /workspaces/t2-verify-launch.txt
