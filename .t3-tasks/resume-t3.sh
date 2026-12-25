#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/routing || exit 1

: > /workspaces/t3-resume.txt
: > /workspaces/t3-done2.txt
date -u >> /workspaces/t3-resume.txt

for id in 1a 1b 1c 1d; do
  cat > "/workspaces/t3-resume-msg-$id.txt" <<'MSG'
The previous run was interrupted by the model provider's 5-hour usage limit. Your worktree was snapshotted after the interruption into a WIP commit (git log -1 shows "wip: task 3 ... partial progress (quota interrupted)"). Nothing was lost. Continue the SAME task from the original prompt: inspect git log/status, re-run the relevant tests and checks, finish any remaining work, commit all changes on your branch, and push it to origin. Do not merge into feat/connection-routing and do not touch other worktrees. Remember verification: ruff format --check, ruff check, mypy, targeted pytest, and full non-container suite if time allows. Finish with a concise summary of changes, test results, and remaining risks.
MSG
done

run_agent() {
  id="$1"; dir="$2"; sid="$3"
  echo "== resume $id ($sid) ==" >> /workspaces/t3-resume.txt
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-t3-$id" timeout 10800 opencode run \
      -m opencode-go/subq-savant-1.5 \
      -s "$sid" \
      "$(cat "/workspaces/t3-resume-msg-$id.txt")" \
      >>"/workspaces/t3-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/t3-done2.txt
  ) &
}

while IFS='|' read -r id dir sid; do
  [ -n "$id" ] || continue
  run_agent "$id" "$dir" "$sid"
  sleep 1
done <<'TASKS'
1a|/workspaces/agent-t3-1a|ses_d545a065effeV3lMZks0uGrji1
1b|/workspaces/agent-t3-1b|ses_d545a0590ffeqIBFHhHofdvk5J
1c|/workspaces/agent-t3-1c|ses_d545a062effe0OmafeHrlI5okF
1d|/workspaces/agent-t3-1d|ses_d545a05cfffehjqyc3weOApvR0
TASKS

sleep 2
echo "ALL_T3_RESUMED" >> /workspaces/t3-resume.txt
