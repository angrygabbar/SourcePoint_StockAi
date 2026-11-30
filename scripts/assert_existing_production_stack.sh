#!/usr/bin/env bash
set -Eeuo pipefail

: "${STOCKAI_ENV_FILE:=/Users/gaurav/Developer/SourcePoint_StockAi/.env.production}"
if [[ ! -r "$STOCKAI_ENV_FILE" ]]; then
  echo "StockAI production configuration is unavailable." >&2
  exit 2
fi

for container in sourcepoint_stockai_db sourcepoint_stockai; do
  if ! docker inspect "$container" >/dev/null 2>&1; then
    echo "Expected production container is missing: $container" >&2
    exit 1
  fi
  state="$(docker inspect -f '{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}unconfigured{{end}}' "$container")"
  if [[ "$state" != "running|healthy" ]]; then
    echo "$container is not healthy (state: $state)." >&2
    exit 1
  fi
done

[[ "$(docker inspect -f '{{.Config.Image}}' sourcepoint_stockai_db)" == "postgres:18" ]] || {
  echo "The existing StockAI database image is not postgres:18; refusing deployment." >&2
  exit 1
}

docker inspect sourcepoint_stockai_db | python3 -c '
import json, sys
c = json.load(sys.stdin)[0]
mounts = {(m.get("Name"), m.get("Destination")) for m in c.get("Mounts", [])}
if ("source-point_stockai_db_data", "/var/lib/postgresql") not in mounts:
    raise SystemExit("Existing StockAI database volume mapping does not match the protected production volume.")
networks = c.get("NetworkSettings", {}).get("Networks", {})
network = networks.get("source-point_default")
if not network or "stockai-db" not in network.get("Aliases", []):
    raise SystemExit("The existing StockAI database network alias is unavailable.")
'
docker inspect sourcepoint_stockai | python3 -c '
import json, sys
c = json.load(sys.stdin)[0]
mounts = {(m.get("Name"), m.get("Destination")) for m in c.get("Mounts", [])}
if ("source-point_stockai_model_data", "/app/models") not in mounts:
    raise SystemExit("Existing StockAI model volume mapping does not match the protected production volume.")
networks = c.get("NetworkSettings", {}).get("Networks", {})
network = networks.get("source-point_default")
if not network or "stockai" not in network.get("Aliases", []):
    raise SystemExit("The existing SourcePoint gateway network alias is unavailable.")
'

docker exec sourcepoint_stockai_db sh -c \
  'PGPASSWORD="$POSTGRES_PASSWORD" pg_isready -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null
docker exec sourcepoint_app python -c \
  'import socket; socket.gethostbyname("stockai"); print("SourcePoint gateway resolves the StockAI upstream.")'
echo "Existing StockAI containers, persistent volumes, and gateway network are verified."
