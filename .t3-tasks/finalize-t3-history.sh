#!/usr/bin/env bash
set -u
export GIT_AUTHOR_NAME="Task 3 Agent" GIT_AUTHOR_EMAIL="agent@heimdall.local" GIT_COMMITTER_NAME="Task 3 Agent" GIT_COMMITTER_EMAIL="agent@heimdall.local"
hist=/workspaces/t3-agent-history
: > "$hist/session-ids.txt"
for id in 1a 1b 1c 1d; do
  python3 - "$hist" "$id" <<'PY' >> /workspaces/t3-finalize.txt 2>&1
import sqlite3, sys
hist, id = sys.argv[1], sys.argv[2]
try:
    c = sqlite3.connect(f"{hist}/{id}/opencode.db")
    rows = c.execute("select id, title, time_created from session order by time_created").fetchall()
except Exception as e:
    print(id, "ERR", e)
    rows = []
with open(f"{hist}/session-ids.txt", "a", encoding="utf-8") as f:
    for r in rows:
        f.write(f"{id}\t{r[0]}\t{r[1]}\n")
print(id, len(rows), "sessions")
PY
done
# rewrite session-ids readable + README
{
  echo "Heimdall Task 3 agent history snapshot (2026-12-25, quota-interrupted)"
  echo "Worktrees (codespace): /workspaces/agent-t3-1a .. 1d"
  echo "Branches pushed to origin: task/t3-1a-offer-hold, task/t3-1b-plan-usage, task/t3-1c-sticky, task/t3-1d-controls"
  echo "WIP commits: 1a=bc1136e 1b=21e8418 1c=b0ad768 1d=70faac7 (all parent f77775a)"
  echo "Prompts: task/t3-prompts branch .t3-tasks/t3-{1a,1b,1c,1d}.md ; also /workspaces/t3-tasks/"
  echo "Per-agent: <id>/log (opencode logs), <id>/storage, <id>/opencode.db* (sessions/messages), <id>/run-output.log"
  echo "Sessions (agent, session_id, title):"
  cat "$hist/session-ids.txt"
} > "$hist/README.txt"
tar czf /workspaces/t3-agent-history.tar.gz -C /workspaces t3-agent-history
ls -lh /workspaces/t3-agent-history.tar.gz >> /workspaces/t3-finalize.txt

# durable copy on a non-merged branch
if [ ! -d /workspaces/agent-t3-history ]; then
  git -C /workspaces/routing worktree add -q -b task/t3-agent-history /workspaces/agent-t3-history origin/feat/connection-routing >> /workspaces/t3-finalize.txt 2>&1
fi
cp /workspaces/t3-agent-history.tar.gz /workspaces/agent-t3-history/t3-agent-history.tar.gz
cp "$hist/README.txt" /workspaces/agent-t3-history/README.txt
git -C /workspaces/agent-t3-history add t3-agent-history.tar.gz README.txt >> /workspaces/t3-finalize.txt 2>&1
git -C /workspaces/agent-t3-history -c user.name="$GIT_AUTHOR_NAME" -c user.email="$GIT_AUTHOR_EMAIL" commit -m "chore: preserve task 3 agent history (quota interrupted)" >> /workspaces/t3-finalize.txt 2>&1
git -C /workspaces/agent-t3-history push origin HEAD:refs/heads/task/t3-agent-history >> /workspaces/t3-finalize.txt 2>&1 || echo "HISTORY PUSH FAILED" >> /workspaces/t3-finalize.txt
echo "FINALIZE_DONE" >> /workspaces/t3-finalize.txt
cat "$hist/README.txt" >> /workspaces/t3-finalize.txt
