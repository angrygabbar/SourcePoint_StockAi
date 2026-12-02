#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

root="$HOME/Developer/SourcePoint_StockAi"
export STOCKAI_ENV_FILE="$root/.env.production"
backup_root="$HOME/.config/sourcepoint/backups/stockai"
manifest="$root/production/docker-compose.yml"
container=sourcepoint_stockai_db

bash scripts/assert_existing_production_stack.sh
test -n "$(find "$backup_root" -type f -name database.dump.enc -size +0 -mmin -240 -print | sed -n '1p')"
mkdir -p "$root/production"
install -m 600 docker-compose.database.yml "$manifest"
compose=(docker compose --project-name source-point --env-file "$STOCKAI_ENV_FILE" -f "$manifest")
"${compose[@]}" config --quiet
"${compose[@]}" config --format json | python3 -c '
import json, subprocess, sys
config = json.load(sys.stdin)["services"]["stockai-db"]
current = json.loads(subprocess.check_output(["docker", "inspect", "sourcepoint_stockai_db"]))[0]
env = dict(x.split("=", 1) for x in current["Config"]["Env"] if "=" in x)
for key in ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"):
    if not env.get(key) or config["environment"].get(key) != env[key]:
        raise SystemExit("The durable manifest database settings differ from the running service.")
for mount in config["volumes"]:
    if mount["target"] == "/var/lib/postgresql":
        break
else:
    raise SystemExit("The durable manifest must mount the PostgreSQL data volume.")
'
[[ "$(docker inspect --format '{{.Image}}' "$container")" == "$(docker image inspect --format '{{.Id}}' postgres:18)" ]]
[[ "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql"}}{{.Name}}{{end}}{{end}}' "$container")" == source-point_stockai_db_data ]]

before=$(bash scripts/production_row_counts.sh)
"${compose[@]}" up -d --no-deps --no-build --pull never --wait --wait-timeout 140 stockai-db
bash scripts/assert_existing_production_stack.sh
after=$(bash scripts/production_row_counts.sh)
[[ "$before" == "$after" ]]
[[ "$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project.config_files"}}' "$container")" == "$manifest" ]]
echo "StockAI uses the durable manifest, the original PostgreSQL volume and the same table counts."
