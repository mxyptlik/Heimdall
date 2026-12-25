#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1
git fetch -q origin task/t3-integration:refs/remotes/origin/task/t3-integration task/t3-prompts:refs/remotes/origin/task/t3-prompts || exit 1
mkdir -p /workspaces/t3-tasks
for id in func bug sec int; do
  git show "origin/task/t3-prompts:.t3-tasks/review-$id.md" > "/workspaces/t3-review-$id.md" || exit 1
done
: > /workspaces/t3-review-launch.txt
: > /workspaces/t3-review-done.txt
uv="$HOME/.local/bin/uv"
[ -x "$uv" ] || uv="$(command -v uv)"

while IFS='|' read -r id dir branch title; do
  [ -n "$id" ] || continue
  echo "== review $id ==" >> /workspaces/t3-review-launch.txt
  if [ -d "$dir" ]; then
    git -C "$dir" fetch -q origin task/t3-integration
    git -C "$dir" checkout -q -B "$branch" origin/task/t3-integration >> /workspaces/t3-review-launch.txt 2>&1
  else
    git worktree add -q -b "$branch" "$dir" origin/task/t3-integration >> /workspaces/t3-review-launch.txt 2>&1 || {
      echo "worktree failed $id" >> /workspaces/t3-review-launch.txt
      continue
    }
  fi
  (cd "$dir/apps/api" && "$uv" sync --locked -q) >> "/workspaces/t3-review-sync-$id.txt" 2>&1 || {
    echo "uv sync failed $id" >> /workspaces/t3-review-launch.txt
    continue
  }
  echo "ready $id" >> /workspaces/t3-review-launch.txt
  mkdir -p "/workspaces/.opencode-data-t3-review-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-t3-review-$id" timeout 10800 opencode run \
      -m opencode-go/subq-savant-1.5 \
      --title "Heimdall Task 3 review $title" \
      "$(cat "/workspaces/t3-review-$id.md")" \
      > "/workspaces/t3-review-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/t3-review-done.txt
  ) &
  echo "launched $id" >> /workspaces/t3-review-launch.txt
  sleep 1
done <<'TASKS'
func|/workspaces/agent-t3-review-func|task/t3-review-func|functionality
bug|/workspaces/agent-t3-review-bug|task/t3-review-bug|bug search
sec|/workspaces/agent-t3-review-sec|task/t3-review-sec|security
int|/workspaces/agent-t3-review-int|task/t3-review-int|integration
TASKS
echo "ALL_REVIEWERS_LAUNCHED" >> /workspaces/t3-review-launch.txt
