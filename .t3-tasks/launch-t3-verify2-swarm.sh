#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1
git fetch -q origin task/t3-integration:refs/remotes/origin/task/t3-integration task/t3-prompts:refs/remotes/origin/task/t3-prompts || exit 1
mkdir -p /workspaces/t3-tasks
git show "origin/task/t3-prompts:.t3-tasks/round2-common.md" > /workspaces/t3-round2-common.md || exit 1
while IFS='|' read -r id src; do
  git show "origin/task/t3-prompts:.t3-tasks/$src" > "/workspaces/t3-verify2-$id-base.md" || exit 1
  { printf '\n\n'; cat /workspaces/t3-round2-common.md; printf '\n\n---\n\n'; cat "/workspaces/t3-verify2-$id-base.md"; } > "/workspaces/t3-verify2-$id.md"
done <<'PROMPTS'
a|verify-a.md
b|verify-b.md
c|verify-c.md
d|verify-d.md
f2|review2-func.md
b2|review2-bug.md
s2|review2-sec.md
i2|review2-int.md
PROMPTS
: > /workspaces/t3-verify2-launch.txt
: > /workspaces/t3-verify2-done.txt
uv="$HOME/.local/bin/uv"
[ -x "$uv" ] || uv="$(command -v uv)"

while IFS='|' read -r id dir branch title; do
  [ -n "$id" ] || continue
  echo "== verify2 $id ==" >> /workspaces/t3-verify2-launch.txt
  if [ -d "$dir" ]; then
    git -C "$dir" fetch -q origin task/t3-integration
    git -C "$dir" checkout -q -B "$branch" origin/task/t3-integration >> /workspaces/t3-verify2-launch.txt 2>&1
  else
    git worktree add -q -b "$branch" "$dir" origin/task/t3-integration >> /workspaces/t3-verify2-launch.txt 2>&1 || {
      echo "worktree failed $id" >> /workspaces/t3-verify2-launch.txt
      continue
    }
  fi
  (cd "$dir/apps/api" && "$uv" sync --locked -q) >> "/workspaces/t3-verify2-sync-$id.txt" 2>&1 || {
    echo "uv sync failed $id" >> /workspaces/t3-verify2-launch.txt
    continue
  }
  echo "ready $id" >> /workspaces/t3-verify2-launch.txt
  mkdir -p "/workspaces/.opencode-data-t3-verify2-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-t3-verify2-$id" timeout 10800 opencode run \
      -m opencode-go/deepseek-v4.1-flash \
      --title "Heimdall Task 3 round2 $title" \
      "$(cat "/workspaces/t3-verify2-$id.md")" \
      > "/workspaces/t3-verify2-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/t3-verify2-done.txt
  ) &
  echo "launched $id" >> /workspaces/t3-verify2-launch.txt
  sleep 1
done <<'TASKS'
a|/workspaces/agent-t3-verify2-a|task/t3-verify2-a|Verify-A sticky
b|/workspaces/agent-t3-verify2-b|task/t3-verify2-b|Verify-B routing
c|/workspaces/agent-t3-verify2-c|task/t3-verify2-c|Verify-C controls
d|/workspaces/agent-t3-verify2-d|task/t3-verify2-d|Verify-D plan docs
f2|/workspaces/agent-t3-verify2-f2|task/t3-verify2-f2|Func2 functionality
b2|/workspaces/agent-t3-verify2-b2|task/t3-verify2-b2|Bug2 bug search
s2|/workspaces/agent-t3-verify2-s2|task/t3-verify2-s2|Sec2 security
i2|/workspaces/agent-t3-verify2-i2|task/t3-verify2-i2|Int2 integration
TASKS
echo "ALL_VERIFY2_LAUNCHED" >> /workspaces/t3-verify2-launch.txt
