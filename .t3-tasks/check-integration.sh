#!/usr/bin/env bash
set -u
export UV_LINK_MODE=copy
cd /workspaces/agent-t3-integration || exit 1
if [ -d apps/api/.venv ]; then
  echo "venv present" > /workspaces/t3-integration-sync.txt
else
  (cd apps/api && "$HOME/.local/bin/uv" sync --locked -q) > /workspaces/t3-integration-sync.txt 2>&1 || {
    echo "UV_SYNC_FAILED" >> /workspaces/t3-integration-sync.txt
    exit 1
  }
fi
cd apps/api || exit 1
out=/workspaces/t3-integration-check.txt
{
  echo "FORMAT"
  .venv/bin/ruff format --check src tests
  echo "RC=$?"
  echo "CHECK"
  .venv/bin/ruff check src tests
  echo "RC=$?"
  echo "MYPY"
  .venv/bin/mypy
  echo "RC=$?"
  echo "TARGETED"
  .venv/bin/python -m pytest -q --tb=short -p no:cacheprovider \
    tests/test_migrations.py \
    tests/test_offer_plan_hold.py \
    tests/test_connection_serving.py \
    tests/test_integration_e2e.py \
    tests/test_plan_usage.py \
    tests/test_plan_usage_integration.py \
    tests/test_policy_serving.py \
    tests/test_routing_controls.py \
    tests/test_connection_policy.py \
    tests/test_preferences.py \
    tests/test_offer_catalog.py \
    tests/test_live.py \
    tests/test_security_connections.py
  echo "RC=$?"
  echo "FULL"
  .venv/bin/python -m pytest -q --tb=short -p no:cacheprovider -m "not container" tests
  echo "RC=$?"
  echo "ALL_DONE"
} > "$out" 2>&1
