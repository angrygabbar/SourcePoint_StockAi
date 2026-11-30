#!/usr/bin/env bash
set -Eeuo pipefail

backup_root="${STOCKAI_BACKUP_ROOT:-${HOME}/.config/sourcepoint/backups/stockai}"
key_dir="${STOCKAI_BACKUP_KEY_DIR:-${HOME}/.config/sourcepoint/keys}"
key_file="$key_dir/stockai-backup.key"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
destination="$backup_root/stockai-$timestamp"
work=""
backup_complete=0

mkdir -p "$backup_root" "$key_dir"
chmod 700 "$backup_root" "$key_dir"
if [[ -e "$destination" ]]; then
  echo "Backup destination already exists; refusing to overwrite it." >&2
  exit 1
fi
if [[ ! -s "$key_file" ]]; then
  temporary_key="$key_file.tmp.$$"
  openssl rand -base64 48 > "$temporary_key"
  chmod 600 "$temporary_key"
  mv "$temporary_key" "$key_file"
fi
chmod 600 "$key_file"

work="$(mktemp -d "${backup_root}/.stockai-work.XXXXXX")"
chmod 700 "$work"
mkdir -m 700 "$destination"
cleanup() {
  if [[ -n "$work" && -d "$work" ]]; then
    rm -rf "$work"
  fi
  if [[ "$backup_complete" != 1 && -d "$destination" ]]; then
    rm -rf "$destination"
  fi
}
trap cleanup EXIT

docker exec sourcepoint_stockai_db sh -c \
  'PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -Z 6 --no-owner' \
  > "$work/database.dump"
test -s "$work/database.dump"

mkdir "$work/models"
docker cp sourcepoint_stockai:/app/models/. "$work/models/"
tar -C "$work/models" -czf "$work/models.tar.gz" .

openssl enc -aes-256-cbc -salt -pbkdf2 -iter 200000 \
  -pass "file:$key_file" -in "$work/database.dump" -out "$destination/database.dump.enc"
openssl enc -aes-256-cbc -salt -pbkdf2 -iter 200000 \
  -pass "file:$key_file" -in "$work/models.tar.gz" -out "$destination/models.tar.gz.enc"

# Verify both encrypted archives can be decrypted, and validate the PostgreSQL archive index.
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
  -pass "file:$key_file" -in "$destination/database.dump.enc" -out "$work/database.verify.dump"
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
  -pass "file:$key_file" -in "$destination/models.tar.gz.enc" -out "$work/models.verify.tar.gz"
docker exec -i sourcepoint_stockai_db pg_restore --list < "$work/database.verify.dump" >/dev/null
tar -tzf "$work/models.verify.tar.gz" >/dev/null

database_sha="$(shasum -a 256 "$work/database.dump" | awk '{print $1}')"
models_sha="$(shasum -a 256 "$work/models.tar.gz" | awk '{print $1}')"
database_size="$(stat -f '%z' "$destination/database.dump.enc")"
models_size="$(stat -f '%z' "$destination/models.tar.gz.enc")"
image="$(docker inspect -f '{{.Config.Image}}' sourcepoint_stockai)"
cat > "$destination/manifest.json" <<EOF
{
  "created_at_utc": "$timestamp",
  "database_volume": "source-point_stockai_db_data",
  "model_volume": "source-point_stockai_model_data",
  "database_archive_sha256": "$database_sha",
  "model_archive_sha256": "$models_sha",
  "database_encrypted_bytes": $database_size,
  "models_encrypted_bytes": $models_size,
  "application_image": "$image",
  "encryption": "openssl aes-256-cbc with PBKDF2 and 200000 iterations",
  "archive_index_verified": true,
  "model_archive_verified": true,
  "key_file": "$key_file"
}
EOF
chmod 600 "$destination/database.dump.enc" "$destination/models.tar.gz.enc" "$destination/manifest.json"
test -s "$destination/database.dump.enc"
test -s "$destination/models.tar.gz.enc"
test -s "$destination/manifest.json"
backup_complete=1
echo "Encrypted StockAI database and model backup verified at $destination"
