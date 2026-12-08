#!/usr/bin/env bash
# Backup -> restore drill. Proves the newest backup can actually be restored:
#   1. take a backup now (scripts/backup.sh: dump, verify, encrypt, rotate, off-site copy)
#   2. restore it into a scratch database, from the OFF-SITE copy when RCLONE_REMOTE is set
#   3. compare it with the live database: same tables, same Alembic version, row counts
#   4. drop the scratch database (KEEP_DRILL_DB=1 keeps it)
#
#   BACKUP_AGE_IDENTITY=~/backup-key.txt scripts/restore_drill.sh
#
# Run it monthly and after changing anything about backups. For an encrypted backup it needs
# the private key: bring it to the server for the drill only, then remove it.
source "$(dirname "$0")/lib.sh"

PGUSER="$(env_value POSTGRES_USER gis)"
PGDB="$(env_value POSTGRES_DB gis)"
BACKUP_DIR="${BACKUP_DIR:-$(env_value BACKUP_DIR "$ROOT/backups")}"
RCLONE_REMOTE="${RCLONE_REMOTE:-$(env_value RCLONE_REMOTE)}"
drill_db="gis_drill_$(date -u +%Y%m%d%H%M%S)"

psql_db() { local db="$1"; shift; compose exec -T db psql -U "$PGUSER" -d "$db" -v ON_ERROR_STOP=1 -qAt "$@"; }

# Exact row counts of every table in public, as "table count" lines.
counts() {
  psql_db "$1" <<'SQL'
DO $$
DECLARE t text; n bigint;
BEGIN
  CREATE TEMP TABLE drill_counts(tbl text, n bigint);
  FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename LOOP
    EXECUTE format('SELECT count(*) FROM public.%I', t) INTO n;
    INSERT INTO drill_counts VALUES (t, n);
  END LOOP;
END $$;
SELECT tbl || ' ' || n FROM drill_counts ORDER BY tbl;
SQL
}

log "== 1/4 backup"
"$ROOT/scripts/backup.sh"
newest="$(find "$BACKUP_DIR/daily" -maxdepth 1 -type f -name 'gis-*.dump*' -exec basename {} \; | sort -r | head -n 1)"
[[ -n "$newest" ]] || die "no backup found in $BACKUP_DIR/daily"
live_counts="$(counts "$PGDB")"   # right after the dump, so the numbers are comparable

source_path="$BACKUP_DIR/daily/$newest"
[[ -n "$RCLONE_REMOTE" ]] && source_path="$RCLONE_REMOTE/daily/$newest"
log "== 2/4 restore $source_path -> $drill_db"
"$ROOT/scripts/restore.sh" "$source_path" "$drill_db" > /dev/null

finish() {
  if [[ "${KEEP_DRILL_DB:-0}" == "1" ]]; then
    log "kept $drill_db (drop it later: DROP DATABASE $drill_db)"
  else
    psql_db postgres -c "DROP DATABASE IF EXISTS \"$drill_db\"" > /dev/null && log "dropped $drill_db"
  fi
}
trap finish EXIT

log "== 3/4 compare"
restored_counts="$(counts "$drill_db")"
live_version="$(psql_db "$PGDB" -c 'SELECT version_num FROM alembic_version')"
restored_version="$(psql_db "$drill_db" -c 'SELECT version_num FROM alembic_version')"
hyper="$(psql_db "$drill_db" -c "SELECT string_agg(hypertable_name, ',') FROM timescaledb_information.hypertables")"

problems=0
[[ "$live_version" == "$restored_version" ]] || { log "FAIL alembic version: live $live_version, restored $restored_version"; problems=1; }
[[ "$(cut -d' ' -f1 <<<"$live_counts")" == "$(cut -d' ' -f1 <<<"$restored_counts")" ]] || { log "FAIL the table lists differ"; problems=1; }
printf '  %-28s %10s %10s\n' table live restored
while read -r tbl n; do
  r="$(awk -v t="$tbl" '$1 == t {print $2}' <<<"$restored_counts")"
  mark=""
  [[ "$n" == "$r" ]] || mark="  (changed since the dump)"
  if [[ "$n" -gt 0 && "${r:-0}" -eq 0 ]]; then mark="  FAIL: empty after restore"; problems=1; fi
  printf '  %-28s %10s %10s%s\n' "$tbl" "$n" "${r:-missing}" "$mark"
done <<<"$live_counts"
log "alembic $restored_version; hypertables: ${hyper:-none}"

log "== 4/4 result"
if [[ "$problems" -ne 0 ]]; then
  die "restore drill FAILED"
fi
log "restore drill PASSED ($newest)"
