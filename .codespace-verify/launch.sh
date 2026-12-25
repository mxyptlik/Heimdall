#!/usr/bin/env bash
set -u
mkdir -p /workspaces/verify-tasks
: > /workspaces/verify-done.txt

run_check() {
  id="$1"; dir="$2"
  mkdir -p "/workspaces/.opencode-data-verify-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-verify-$id" timeout 3600 opencode run \
      -m opencode-go/subq-savant-1.5 \
      --title "Verify Heimdall $id" \
      "$(cat "/workspaces/verify-tasks/$id.md")" \
      >"/workspaces/verify-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/verify-done.txt
  ) &
}

TASKS="
adapter-openrouter:/workspaces/agent-openrouter
adapter-openai:/workspaces/agent-openai
adapter-anthropic:/workspaces/agent-anthropic
adapter-google:/workspaces/agent-google
adapter-opencode-go:/workspaces/agent-opencode-go
adapter-opencode-zen:/workspaces/agent-opencode-zen
adapter-vercel:/workspaces/agent-vercel
adapter-costs:/workspaces/agent-costs
routing-chooser:/workspaces/agent-routing-chooser
offer-card-guard:/workspaces/agent-offer-card-guard
plan-usage:/workspaces/agent-plan-usage
connection-routes-refresh:/workspaces/agent-connection-routes-refresh
receipts-usage-connections:/workspaces/agent-receipts-connections
"
for line in $TASKS; do
  id="${line%%:*}"
  dir="${line#*:}"
  run_check "$id" "$dir"
  sleep 1
done
echo "ALL_VERIFIERS_LAUNCHED" > /workspaces/verify-launch.txt
