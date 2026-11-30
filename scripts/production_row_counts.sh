#!/usr/bin/env bash
set -Eeuo pipefail

container="${STOCKAI_DB_CONTAINER:-sourcepoint_stockai_db}"
docker exec -i "$container" sh -c \
  'PGPASSWORD="$POSTGRES_PASSWORD" psql -X -qAt -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT format(
  'SELECT %L || chr(124) || count(*) FROM %I.%I;',
  table_name,
  table_schema,
  table_name
)
FROM information_schema.tables
WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
ORDER BY table_name
\gexec
SQL
