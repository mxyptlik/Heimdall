#!/usr/bin/env sh
# Gateway restore rehearsal (T049). Recreates the target database from a
# pg_dump custom-format backup produced by backup.sh. The restored database
# keeps catalog snapshots, API keys, budgets, and ledger rows; run
# `migrate` afterwards (it is idempotent) and verify readiness.
#
# Usage: infra/scripts/restore.sh <dump-file> <target-database>
set -eu

file=${1:?usage: restore.sh <dump-file> <target-database>}
db=${2:?usage: restore.sh <dump-file> <target-database>}

case "$db" in
  *[!a-z0-9_]*) echo "refusing database name: $db" >&2; exit 1 ;;
esac
[ -f "$file" ] || { echo "dump not found: $file" >&2; exit 1; }

docker compose exec -T postgres psql -U postgres -c "DROP DATABASE IF EXISTS \"$db\" WITH (FORCE);"
docker compose exec -T postgres psql -U postgres -c "CREATE DATABASE \"$db\";"
docker compose exec -T postgres pg_restore -U postgres -d "$db" < "$file"
docker compose exec -T gateway node apps/gateway/dist/main.js migrate
echo "restored $db from $file (verify readiness before serving)"
