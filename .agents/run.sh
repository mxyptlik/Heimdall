#!/usr/bin/env bash
# Starts one coding agent for each letter given, each in its own folder and branch.
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/.." && pwd)"
[ -n "${OPENCODE_API_KEY:-}" ] || { echo "OPENCODE_API_KEY is not set in this codespace"; exit 2; }
export OPENCODE_CONFIG_CONTENT='{"permission":{"edit":"allow","webfetch":"deny","websearch":"deny","read":{"*":"allow","*.env":"deny"},"external_directory":{"*":"deny","/tmp/**":"allow"},"bash":{"*":"allow","git push*":"deny","git commit*":"deny","git reset*":"deny","git stash*":"deny","curl*":"deny","wget*":"deny","docker*":"deny","env":"deny","printenv*":"deny"}}}'
git -C "$repo" fetch -q origin
for x in "$@"; do
  case $x in f) branch=feat/offers ;; g) branch=feat/offer-refresh ;; *) branch=speed/$x ;; esac
  dir="/workspaces/agent-$x"
  if [ ! -d "$dir" ]; then
    git -C "$repo" worktree add -q -B "$branch" "$dir" "origin/$branch"
    git -C "$dir" -c user.name=agents -c user.email=agents@localhost merge -q origin/feat/friendlier-workspace -m "Merge the working branch"
    "$HOME/.local/bin/uv" sync -q --project "$dir/apps/api" --locked
  fi
  (cd "$dir" && XDG_DATA_HOME="/workspaces/.opencode-data-$x" timeout 7200 opencode run -m opencode-go/subq-savant-1.5 --title "Heimdall $x" "$(cat "$here/common.md" "$here/$x.md")" >"/workspaces/$x.log" 2>&1 </dev/null; echo "$x exit $?" >>/workspaces/done.txt) &
  echo "started $x"
done
wait
