#!/bin/sh
# One disposable, local-only test database. Does not use project credentials.
set -eu
cd "$(dirname "$0")"
case "$(docker context inspect --format '{{.Endpoints.docker.Host}}')" in unix://*) ;; *) echo "local Docker only" >&2; exit 1;; esac
test -z "${DOCKER_HOST:-}" || exit 1
SCAFFOLD_TEST_PASSWORD=$(openssl rand -hex 20)
export SCAFFOLD_TEST_PASSWORD
id=$(docker run --pull=never -d --rm -p 127.0.0.1::5432 --tmpfs /var/lib/postgresql/data -e POSTGRES_DB=scaffold_test -e POSTGRES_PASSWORD="$SCAFFOLD_TEST_PASSWORD" postgres:16-alpine)
trap 'docker stop -t 2 "$id" >/dev/null' EXIT
SCAFFOLD_DISPOSABLE_PORT=$(docker port "$id" 5432/tcp | sed 's/^127.0.0.1://')
export SCAFFOLD_DISPOSABLE_PORT
for n in $(seq 1 30); do
 if docker exec "$id" pg_isready -h 127.0.0.1 -U postgres -d scaffold_test >/dev/null; then break; fi
 sleep 1
done
go test -count=1 -v ./...
