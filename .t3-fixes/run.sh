#!/usr/bin/env bash
# Starts the four review-fix agents, each in its own existing worktree. Refuses if any is not ready.
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1
git fetch -q origin task/t3-fix-prompts:refs/remotes/origin/task/t3-fix-prompts || exit 1
ref=refs/remotes/origin/task/t3-fix-prompts
if pgrep -f 'opencode run' >/dev/null; then echo "agents already running; nothing started"; exit 1; fi
for id in 1a 1b 1c 1d; do
  d=/workspaces/agent-t3-$id
  [ -z "$(git -C "$d" status --porcelain)" ] || { echo "$id has unsaved work; nothing started"; exit 1; }
done
out=/workspaces/t3-fixes; mkdir -p "$out"; : > "$out/done.txt"
for id in 1a 1b 1c 1d; do
  git show "$ref:.t3-fixes/$id.md" > "$out/$id.md" && git show "$ref:.t3-fixes/common.md" >> "$out/$id.md" || exit 1
  (
    cd "/workspaces/agent-t3-$id" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-t3-$id" setsid timeout 7200 opencode run \
      -m opencode-go/subq-savant-1.5 --title "Heimdall review fixes $id" \
      "$(cat "$out/$id.md")" > "$out/$id.log" 2>&1 < /dev/null
    echo "$id exit $? $(date -u +%T)" >> "$out/done.txt"
  ) &
  sleep 2
done
echo "started $(date -u +%T)"
