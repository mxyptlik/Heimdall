#!/usr/bin/env bash
set -u
mkdir -p /workspaces/int-verify-tasks
: > /workspaces/int-verify-done.txt

run_check() {
  id="$1"; dir="$2"
  mkdir -p "/workspaces/.opencode-data-int-verify-$id"
  (
    cd "$dir" || exit 1
    XDG_DATA_HOME="/workspaces/.opencode-data-int-verify-$id" timeout 5400 opencode run \
      -m opencode-go/subq-savant-1.5 \
      --title "Verify integration Heimdall $id" \
      "$(cat "/workspaces/int-verify-tasks/$id.md")" \
      >"/workspaces/int-verify-$id.log" 2>&1 </dev/null
    echo "$id exit $?" >> /workspaces/int-verify-done.txt
  ) &
}

TASKS="
adapter-registry-integration:/workspaces/agent-adapter-registry
connection-routing-integration:/workspaces/agent-connection-routing
offer-matching-integration:/workspaces/agent-offer-matching
cost-fallback-integration:/workspaces/agent-cost-fallback
plan-usage-integration:/workspaces/agent-plan-usage-int
receipts-usage-wiring:/workspaces/agent-receipts-wiring
database-leaving-fix:/workspaces/agent-database-leaving
docs-routing-update:/workspaces/agent-docs-routing
"
for line in $TASKS; do
  id="${line%%:*}"
  dir="${line#*:}"
  run_check "$id" "$dir"
  sleep 1
done
echo "ALL_INT_VERIFIERS_LAUNCHED" > /workspaces/int-verify-launch.txt
