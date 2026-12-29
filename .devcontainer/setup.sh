#!/usr/bin/env bash
# Makes a fresh codespace ready for the tests and for the coding agents.
set -euo pipefail
cd "$(dirname "$0")/.."
pip install --user --quiet uv
"$HOME/.local/bin/uv" sync --project apps/api --locked
npm install --global --silent opencode-ai@1.3.4
