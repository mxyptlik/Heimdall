#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1
git fetch -q origin task/t3-prompts:refs/remotes/origin/task/t3-prompts \
  task/t3-fix4c-sticky:refs/remotes/origin/task/t3-fix4c-sticky \
  task/t3-integration:refs/remotes/origin/task/t3-integration \
  task/provider-fact-enrichment:refs/remotes/origin/task/provider-fact-enrichment \
  task/claude-cache-write-pricing:refs/remotes/origin/task/claude-cache-write-pricing || exit 1
mkdir -p /workspaces/t3-tasks
: > /workspaces/three-parallel-launch.txt
: > /workspaces/fix4c-verify-done.txt
: > /workspaces/t2-fixes-done.txt
: > /workspaces/cache-fixes-done.txt
uv="$HOME/.local/bin/uv"
[ -x "$uv" ] || uv="$(command -v uv)"

launch() {
  local id="$1" dir="$2" branch="$3" base="$4" title="$5" prompt="$6" done="$7" log="$8"
  git show "origin/task/t3-prompts:.t3-tasks/$prompt" > "/workspaces/$id.md" || { echo "prompt failed $id" >> /workspaces/three-parallel-launch.txt; return; }
  echo "== $id ==" >> /workspaces/three-parallel-launch.txt
  if [ -d "$dir" ]; then
    git -C "$dir" fetch -q origin "$base"
    git -C "$dir" checkout -q -B "$branch" "origin/$base" >> /workspaces/three-parallel-launch.txt 2>&1
  else
    git branch -D "$branch" >/dev/null 2>&1
    git worktree add -q -b "$branch" "$dir" "origin/$base" >> /workspaces/three-parallel-launch.txt 2>&1 || { echo "worktree failed $id" >> /workspaces/three-parallel-launch.txt; return; }
  fi
  (cd "$dir/apps/api" && "$uv" sync --locked -q) >> "/workspaces/$id-sync.txt" 2>&1 || { echo "uv sync failed $id" >> /workspaces/three-parallel-launch.txt; return; }
  echo "ready $id" >> /workspaces/three-parallel-launch.txt
  mkdir -p "/workspaces/.opencode-data-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-$id" timeout 10800 opencode run \
      -m opencode-go/deepseek-v4.1-flash \
      --title "$title" \
      "$(cat "/workspaces/$id.md")" \
      > "/workspaces/$log" 2>&1 </dev/null
    echo "$id exit $?" >> "$done"
  ) &
  echo "launched $id" >> /workspaces/three-parallel-launch.txt
  sleep 1
}

launch fix4c-verify /workspaces/agent-fix4c-verify task/fix4c-verify task/t3-fix4c-sticky "Heimdall Fix4c verify" fix4c-verify.md /workspaces/fix4c-verify-done.txt fix4c-verify.log
launch t2-fixes /workspaces/agent-t2-fixes task/t2-fixes task/provider-fact-enrichment "Heimdall Task 2 fixes" t2-fixes.md /workspaces/t2-fixes-done.txt t2-fixes.log
launch cache-fixes /workspaces/agent-cache-fixes task/cache-pricing-fixes task/claude-cache-write-pricing "Heimdall Cache pricing fixes" cache-fixes.md /workspaces/cache-fixes-done.txt cache-fixes.log
echo "ALL_THREE_PARALLEL_LAUNCHED" >> /workspaces/three-parallel-launch.txt
