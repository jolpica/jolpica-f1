#!/bin/bash
# Run the postgres + redis services needed by the API in plain docker (no devcontainer / compose required).
# Usage: scripts/local_services.sh [up|down|destroy]
set -e

DB_CONTAINER=jolpica-db
REDIS_CONTAINER=jolpica-redis
DB_VOLUME=jolpica-db-data

start_container() {
  local name=$1
  shift
  if [ -n "$(docker ps -aq -f name="^${name}$")" ]; then
    docker start "$name" > /dev/null
  else
    docker run -d --name "$name" "$@" > /dev/null
  fi
  echo "$name running"
}

case "${1:-up}" in
  up)
    start_container "$DB_CONTAINER" \
      -p 5432:5432 \
      -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=jolpica \
      -v "$DB_VOLUME":/var/lib/postgresql/data \
      postgres:17
    start_container "$REDIS_CONTAINER" -p 6379:6379 redis:7.2-alpine
    echo -n "Waiting for postgres"
    until docker exec "$DB_CONTAINER" pg_isready -h localhost -U postgres -d jolpica -q; do
      echo -n "."
      sleep 1
    done
    echo " ready"
    ;;
  down)
    docker stop "$DB_CONTAINER" "$REDIS_CONTAINER"
    ;;
  destroy)
    docker rm -f "$DB_CONTAINER" "$REDIS_CONTAINER"
    docker volume rm "$DB_VOLUME"
    ;;
  *)
    echo "Usage: $0 [up|down|destroy]"
    exit 1
    ;;
esac
