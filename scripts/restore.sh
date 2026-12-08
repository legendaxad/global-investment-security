#!/usr/bin/env bash
# Restore a backup into a FRESH database (never over the live one).
#
#   scripts/restore.sh backups/daily/gis-20261208T030000Z.dump.age            # -> gis_restore_<time>
#   scripts/restore.sh b2:bucket/gis/daily/gis-20261208T030000Z.dump.age gis_new
#
# Encrypted backups need the PRIVATE key, which is not kept on the server:
#   BACKUP_AGE_IDENTITY=/path/to/backup-key.txt   (age-keygen output)   for *.age
#   gpg secret key in the keyring                                       for *.gpg
#
# TimescaleDB: the database is put in restore mode (timescaledb_pre_restore) before
# pg_restore and back to normal (timescaledb_post_restore) after it, as Timescale requires.
# The restored database must run the same TimescaleDB version as the dump (the image tag
# in docker-compose.prod.yml is pinned for that reason).
#
# Switching the site to the restored database is a separate, deliberate step: docs/DEPLOY.md
# "Restore".
source "$(dirname "$0")/lib.sh"

src="${1:-}"
[[ -n "$src" ]] || die "usage: $0 <backup file or rclone remote:path> [target database]"
target="${2:-gis_restore_$(date -u +%Y%m%d%H%M%S)}"
[[ "$target" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] || die "target database name must match [a-z_][a-z0-9_]*"
PGUSER="$(env_value POSTGRES_USER gis)"
PGDB="$(env_value POSTGRES_DB gis)"
[[ "$target" != "$PGDB" && "$target" != "postgres" && "$target" != template* ]] || die "refusing to restore over $target"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
chmod 700 "$work"

# 1. Fetch (a local file, or an rclone remote path like b2:bucket/file).
if [[ -f "$src" ]]; then
  file="$src"
elif [[ "$src" == *:* ]]; then
  command -v rclone >/dev/null || die "rclone is not installed"
  file="$work/$(basename "$src")"
  log "downloading $src"
  rclone copyto "$src" "$file"
else
  die "no such file: $src"
fi

# 2. Decrypt.
dump="$work/restore.dump"
case "$file" in
  *.age)
    [[ -n "${BACKUP_AGE_IDENTITY:-}" && -f "$BACKUP_AGE_IDENTITY" ]] || die "set BACKUP_AGE_IDENTITY to the age private key file"
    age --decrypt -i "$BACKUP_AGE_IDENTITY" -o "$dump" "$file" ;;
  *.gpg)
    gpg --batch --quiet --output "$dump" --decrypt "$file" ;;
  *)
    cp "$file" "$dump" ;;
esac
compose exec -T db pg_restore --list < "$dump" > /dev/null || die "not a readable pg_dump archive"

# 3. A fresh database.
psql_db() { local db="$1"; shift; compose exec -T db psql -U "$PGUSER" -d "$db" -v ON_ERROR_STOP=1 -qAt "$@"; }
exists="$(psql_db postgres -c "SELECT 1 FROM pg_database WHERE datname = '$target'")"
[[ -z "$exists" ]] || die "database $target already exists; pick another name"
log "creating database $target"
psql_db postgres -c "CREATE DATABASE \"$target\" OWNER \"$PGUSER\""

# 4. Restore inside TimescaleDB's restore mode.
psql_db "$target" -c "CREATE EXTENSION IF NOT EXISTS timescaledb" -c "SELECT timescaledb_pre_restore()" > /dev/null
log "restoring into $target"
if ! compose exec -T db pg_restore -U "$PGUSER" -d "$target" --no-owner --role="$PGUSER" --exit-on-error < "$dump"; then
  psql_db "$target" -c "SELECT timescaledb_post_restore()" > /dev/null || true
  die "pg_restore failed; $target is incomplete (drop it: DROP DATABASE $target)"
fi
psql_db "$target" -c "SELECT timescaledb_post_restore()" -c "ANALYZE" > /dev/null

# 5. Summary.
log "restored $target. Alembic version: $(psql_db "$target" -c 'SELECT version_num FROM alembic_version')"
for t in users watchlists alerts notifications stocks price_candles audit_logs; do
  printf '  %-16s %s\n' "$t" "$(psql_db "$target" -c "SELECT count(*) FROM $t")"
done
echo "$target"
