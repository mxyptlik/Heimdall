#!/usr/bin/env bash
set -u
export GIT_AUTHOR_NAME="Task 3 Agent" GIT_AUTHOR_EMAIL="agent@heimdall.local" GIT_COMMITTER_NAME="Task 3 Agent" GIT_COMMITTER_EMAIL="agent@heimdall.local"

# stop agents waiting on quota retry so they cannot mutate worktrees while we snapshot
pkill -f 'opencode run' 2>/dev/null || true
sleep 1

out=/workspaces/t3-preserve.txt
: > "$out"
date -u >> "$out"

for id in 1a 1b 1c 1d; do
  d="/workspaces/agent-t3-$id"
  br=$(git -C "$d" symbolic-ref --short HEAD)
  echo "== $id ($br) ==" >> "$out"
  git -C "$d" add -A >> "$out" 2>&1
  if git -C "$d" diff --cached --quiet; then
    echo "nothing new to commit" >> "$out"
  else
    git -C "$d" commit -m "wip: task 3 $id partial progress (quota interrupted)" >> "$out" 2>&1
  fi
  echo "dirty-after: $(git -C "$d" status --porcelain | wc -l)" >> "$out"
  git -C "$d" push origin "HEAD:refs/heads/$br" >> "$out" 2>&1 || echo "PUSH FAILED $id" >> "$out"
  git -C "$d" log --oneline -2 >> "$out" 2>&1
done

hist=/workspaces/t3-agent-history
rm -rf "$hist"
mkdir -p "$hist"
: > "$hist/session-ids.txt"
for id in 1a 1b 1c 1d; do
  mkdir -p "$hist/$id"
  src="/workspaces/.opencode-data-t3-$id/opencode"
  if [ -d "$src" ]; then
    cp -r "$src/log" "$hist/$id/" 2>/dev/null || true
    cp -r "$src/storage" "$hist/$id/" 2>/dev/null || true
    cp "$src"/opencode.db* "$hist/$id/" 2>/dev/null || true
  fi
  cp "/workspaces/t3-$id.log" "$hist/$id/run-output.log" 2>/dev/null || true
done
grep -rho '"id": *"ses_[^"]*"' "$hist" 2>/dev/null | grep -o 'ses_[A-Za-z0-9]*' | sort -u > "$hist/session-ids.txt" || true
{
  echo "Heimdall Task 3 agent history snapshot (2026-12-25, quota-interrupted)"
  echo "Worktrees: /workspaces/agent-t3-1a .. 1d; branches task/t3-1a-offer-hold, task/t3-1b-plan-usage, task/t3-1c-sticky, task/t3-1d-controls"
  echo "Prompts: /workspaces/t3-tasks/{1a,1b,1c,1d}.md"
  echo "Per-agent: <id>/log (opencode logs), <id>/storage (session/message JSON), <id>/opencode.db*, <id>/run-output.log"
  echo "Session IDs:"
  cat "$hist/session-ids.txt"
} > "$hist/README.txt"
du -sh "$hist" > "$hist/size.txt"
tar czf /workspaces/t3-agent-history.tar.gz -C /workspaces t3-agent-history
ls -lh /workspaces/t3-agent-history.tar.gz >> "$out"
cat "$hist/size.txt" >> "$out"
cat "$hist/session-ids.txt" >> "$out"
echo "PRESERVE_DONE" >> "$out"
