#!/bin/bash
# The server runs this every minute. It starts the newest version
# that passed the checks, and goes back if that one doesn't start.
set -euo pipefail
cd "$(dirname "$0")/.."

compose() {
  docker compose --progress quiet -f docker-compose.yml \
    -f docker-compose.server.yml "$@"
}

# The old version keeps running meanwhile, and if this fails.
prepare() {
  git checkout --quiet --detach "$1"
  VERSION=$1 compose build --quiet
  VERSION=$1 compose run --rm load-docs
}

switch_to() {
  git checkout --quiet --detach "$1" &&
    VERSION=$1 compose up --detach --no-build --no-deps --wait \
      postgres mailpit app caddy
}

remove_image() {
  docker image rm "fluxdesk-support-agent:$1" > /dev/null
}

main() {
  [ -f .env ] || { echo "Waiting for app/.env"; exit 0; }
  git fetch --quiet origin live
  local new running failed
  new=$(git rev-parse FETCH_HEAD)
  running=$(cat .git/running 2>/dev/null || true)
  failed=$(cat .git/failed 2>/dev/null || true)
  [ "$new" != "$running" ] && [ "$new" != "$failed" ] || exit 0

  echo "Starting $new"
  prepare "$new"
  if switch_to "$new"; then
    echo "$new" > .git/running
    docker builder prune --force --filter until=168h > /dev/null
    [ -z "$running" ] || remove_image "$running"
    exit 0
  fi
  # With nothing to go back to, it tries again next minute.
  [ -n "$running" ] || exit 1

  echo "$new doesn't start, going back to $running"
  VERSION=$new compose logs --tail 20 app caddy
  echo "$new" > .git/failed
  switch_to "$running"
  VERSION=$running compose run --rm load-docs
  remove_image "$new"
  exit 1
}

# Last, because an update can replace this file while it runs.
main
