#!/usr/bin/env bash
# Start the apps/api image against a new PostgreSQL and check that it is healthy.
# Usage: bash scripts/smoke-api-image.sh <image>
# No provider can be reached: the key is fake and the provider address is a closed local port.
set -euo pipefail

image="$1"
name="heimdall-smoke-$$"
cd "$(dirname "$0")/.."

finish() {
  status=$?
  if [ "$status" -ne 0 ]; then docker logs "$name-api" || true; fi
  docker rm --force --volumes "$name-api" "$name-db" > /dev/null 2>&1 || true
  docker network rm "$name" > /dev/null 2>&1 || true
  exit "$status"
}
trap finish EXIT

wait_for() {
  local what="$1"
  shift
  for _ in $(seq 180); do
    if "$@" > /dev/null 2>&1; then return; fi
    sleep 1
  done
  echo "timed out waiting for $what" >&2
  exit 1
}

healthy() {
  [ "$(docker inspect --format '{{.State.Health.Status}}' "$name-api")" = healthy ]
}

docker network create "$name" > /dev/null
docker run --detach --name "$name-db" --network "$name" \
  --env POSTGRES_PASSWORD=smoke postgres:16 > /dev/null
wait_for PostgreSQL docker exec "$name-db" pg_isready --host 127.0.0.1 --username postgres

docker run --detach --name "$name-api" --network "$name" --publish 127.0.0.1::8080 \
  --read-only --cap-drop ALL --security-opt no-new-privileges \
  --env "HEIMDALL_DATABASE_URL=postgresql://postgres:smoke@$name-db:5432/postgres" \
  --env HEIMDALL_API_KEY=smoke-test-key-not-a-secret \
  --env HEIMDALL_WORKSPACE_ID=smoke \
  --env HEIMDALL_CAP_USD=1 \
  --env OPENROUTER_API_KEY=not-a-key \
  --env HEIMDALL_PROVIDER_URL=http://127.0.0.1:9 \
  "$image" > /dev/null
wait_for "the image's own health check" healthy

address="$(docker port "$name-api" 8080/tcp | head -n 1)"
curl --fail --silent --show-error --max-time 5 "http://$address/healthz"
echo

if [ "$(docker exec "$name-api" id -u)" = 0 ]; then
  echo "the image runs as root" >&2
  exit 1
fi

# /healthz does not look at the database, so check the migrations directly.
applied="$(docker exec "$name-db" psql --username postgres --tuples-only --no-align \
  --command 'SELECT count(*) FROM core.migrations')"
expected="$(find apps/api/migrations -name '*.sql' | wc -l)"
if [ "$applied" -ne "$expected" ]; then
  echo "$applied of $expected migrations applied" >&2
  exit 1
fi
echo "healthy, not root, $applied migrations applied"
