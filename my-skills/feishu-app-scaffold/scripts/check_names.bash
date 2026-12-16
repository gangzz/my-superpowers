# Read-only additions to vm.bash's checks. Also catch resources without Compose labels.
set -euo pipefail
slug=$1
db=$2
empty(){
  local label=$1 result
  shift
  result=$("$@")
  if [[ -n "$result" ]]; then printf '名称已占用 · %s\n' "$label" >&2; exit 1; fi
}
empty "Compose $slug" docker ps -aq --filter "label=com.docker.compose.project=$slug"
empty "Docker $slug-app-1" docker ps -aq --filter "name=^/$slug-app-1$"
empty "Docker $slug:local" docker image ls -q "$slug:local"
empty "Docker ${slug}_outbound" docker network ls -q --filter "name=^${slug}_outbound$"
empty "PostgreSQL $db 或 ${db}_runtime" docker exec -u postgres pgdb psql -XAt -v ON_ERROR_STOP=1 -U postgres -d postgres -c "
 SELECT 1 FROM pg_database WHERE datname='$db'
 UNION ALL SELECT 1 FROM pg_roles WHERE rolname='${db}_runtime'
 UNION ALL SELECT 1 FROM pg_get_keywords() WHERE word='$db' AND catcode='R';"
