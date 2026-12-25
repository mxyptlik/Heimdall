#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1
git fetch -q origin task/t3-integration:refs/remotes/origin/task/t3-integration task/t3-prompts:refs/remotes/origin/task/t3-prompts || exit 1
mkdir -p /workspaces/t3-tasks
for id in a b c d f2 b2 s2 i2; do
  case "$id" in
    a|b|c|d) src="verify-$id.md" ;;
    f2) src="review2-func.md" ;;
    b2) src="review2-bug.md" ;;
    s2) src="review2-sec.md" ;;
    i2) src="review2-int.md" ;;
  esac
  git show "origin/task/t3-prompts:.t3-tasks/$src" > "/workspaces/t3-verify-$id.md" || exit 1
done
: > /workspaces/t3-verify-launch.txt
: > /workspaces/t3-verify-done.txt
uv="$HOME/.local/bin/uv"
[ -x "$uv" ] || uv="$(command -v uv)"

while IFS='|' read -r id dir branch title; do
  [ -n "$id" ] || continue
  echo "== verify $id ==" >> /workspaces/t3-verify-launch.txt
  if [ -d "$dir" ]; then
    git -C "$dir" fetch -q origin task/t3-integration
    git -C "$dir" checkout -q -B "$branch" origin/task/t3-integration >> /workspaces/t3-verify-launch.txt 2>&1
  else
    git worktree add -q -b "$branch" "$dir" origin/task/t3-integration >> /workspaces/t3-verify-launch.txt 2>&1 || {
      echo "worktree failed $id" >> /workspaces/t3-verify-launch.txt
      continue
    }
  fi
  (cd "$dir/apps/api" && "$uv" sync --locked -q) >> "/workspaces/t3-verify-sync-$id.txt" 2>&1 || {
    echo "uv sync failed $id" >> /workspaces/t3-verify-launch.txt
    continue
  }
  echo "ready $id" >> /workspaces/t3-verify-launch.txt
  mkdir -p "/workspaces/.opencode-data-t3-verify-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-t3-verify-$id" timeout 10800 opencode run \
      -m opencode-go/deepseek-v4.1-flash \
      --title "Heimdall Task 3 verify $title" \
      "$(cat "/workspaces/t3-verify-$id.md")" \
      > "/workspaces/t3-verify-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/t3-verify-done.txt
  ) &
  echo "launched $id" >> /workspaces/t3-verify-launch.txt
  sleep 1
done <<'TASKS'
a|/workspaces/agent-t3-verify-a|task/t3-verify-a|A sticky fixes
b|/workspaces/agent-t3-verify-b|task/t3-verify-b|B routing fixes
c|/workspaces/agent-t3-verify-c|task/t3-verify-c|C controls fixes
d|/workspaces/agent-t3-verify-d|task/t3-verify-d|D plan docs fixes
f2|/workspaces/agent-t3-verify-f2|task/t3-verify-f2|Func2 post-fix functionality
b2|/workspaces/agent-t3-verify-b2|task/t3-verify-b2|Bug2 post-fix bug search
s2|/workspaces/agent-t3-verify-s2|task/t3-verify-s2|Sec2 post-fix security
i2|/workspaces/agent-t3-verify-i2|task/t3-verify-i2|Int2 post-fix integration
TASKS
echo "ALL_VERIFY_LAUNCHED" >> /workspaces/t3-verify-launch.txt
