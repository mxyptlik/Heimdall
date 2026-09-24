#!/usr/bin/env sh
# Gateway backup (T049). Dumps the deployment database in pg_dump custom
# format to a host file via the compose PostgreSQL service.
#
# Usage: infra/scripts/backup.sh <out-file> [database]
set -eu

out=${1:?usage: backup.sh <out-file> [database]}
db=${2:-postgres}

case "$db" in
  *[!a-z0-9_]*) echo "refusing database name: $db" >&2; exit 1 ;;
esac

docker compose exec -T postgres pg_dump -U postgres -Fc "$db" > "$out"
echo "backup written: $out"
