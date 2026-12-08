#!/usr/bin/env bash
# Database backup: pg_dump (custom format) -> verify -> encrypt (optional) -> rotate -> off-site
# copy (optional). Run daily at 03:00 from cron (docs/DEPLOY.md):
#   0 3 * * *  /opt/gis/scripts/backup.sh >> /var/log/gis-backup.log 2>&1
#
# Settings: from .env.prod (or the environment, which wins):
#   BACKUP_DIR            default ./backups      daily/ and weekly/ live here
#   BACKUP_KEEP_DAILY     default 7
#   BACKUP_KEEP_WEEKLY    default 4               one per week, from the first backup of the week
#   BACKUP_AGE_RECIPIENT  age public key (age1...): encrypt with age (recommended)
#   BACKUP_GPG_RECIPIENT  or a gpg key id/email (public key imported on the server)
#   RCLONE_REMOTE         e.g. b2:bucket/gis: copy each new file there (empty = skip)
#   BACKUP_PING_URL       optional: GET this URL on success (e.g. a healthchecks.io check)
#
# On success it writes state/backup.json (time, file name, size; no secrets), which /admin shows
# and the worker checks: no successful backup for 26 hours -> a Telegram alert to the superadmin.
#
# Only the PUBLIC encryption key is on the server: a stolen server can't read old backups.
# The off-site copy is copy-only (never deletes); give the bucket a lifecycle rule instead.
source "$(dirname "$0")/lib.sh"

# The environment wins over .env.prod.
setting() {
  local v="${!1:-}"
  if [[ -n "$v" ]]; then printf '%s' "$v"; else env_value "$1" "${2:-}"; fi
}

BACKUP_DIR="$(setting BACKUP_DIR "$ROOT/backups")"
KEEP_DAILY="$(setting BACKUP_KEEP_DAILY 7)"
KEEP_WEEKLY="$(setting BACKUP_KEEP_WEEKLY 4)"
AGE_RECIPIENT="$(setting BACKUP_AGE_RECIPIENT)"
GPG_RECIPIENT="$(setting BACKUP_GPG_RECIPIENT)"
RCLONE_REMOTE="$(setting RCLONE_REMOTE)"
PING_URL="$(setting BACKUP_PING_URL)"
PGUSER="$(env_value POSTGRES_USER gis)"
PGDB="$(env_value POSTGRES_DB gis)"

[[ "$KEEP_DAILY" =~ ^[1-9][0-9]*$ && "$KEEP_WEEKLY" =~ ^[0-9]+$ ]] || die "BACKUP_KEEP_DAILY/WEEKLY must be numbers"

umask 077
mkdir -p "$BACKUP_DIR/daily" "$BACKUP_DIR/weekly"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
plain="$BACKUP_DIR/.partial-plain-$stamp"
cleanup() { rm -f "$plain" "$BACKUP_DIR"/.partial-*; }
trap cleanup EXIT

# 1. Dump. Custom format is compressed and lets pg_restore pick tables. TimescaleDB warns
#    about circular foreign keys in its catalog: expected, restore.sh handles it.
log "dumping $PGDB"
compose exec -T db pg_dump -U "$PGUSER" -d "$PGDB" --format=custom --compress=6 > "$plain" \
  2> >(grep -vE "circular foreign-key constraints|^pg_dump: (detail|hint):" >&2 || true)
[[ -s "$plain" ]] || die "pg_dump produced an empty file"

# 2. Verify the archive is readable before it replaces anything.
compose exec -T db pg_restore --list < "$plain" > /dev/null || die "the dump is not a readable archive"
tables="$(compose exec -T db pg_restore --list < "$plain" | grep -c ' TABLE DATA ' || true)"

# 3. Encrypt (the plaintext never leaves this function's temp file).
if [[ -n "$AGE_RECIPIENT" ]]; then
  command -v age >/dev/null || die "age is not installed (apt install age)"
  name="gis-$stamp.dump.age"
  age --encrypt -r "$AGE_RECIPIENT" -o "$BACKUP_DIR/.partial-$name" "$plain"
elif [[ -n "$GPG_RECIPIENT" ]]; then
  command -v gpg >/dev/null || die "gpg is not installed"
  name="gis-$stamp.dump.gpg"
  gpg --batch --yes --trust-model always --recipient "$GPG_RECIPIENT" --output "$BACKUP_DIR/.partial-$name" --encrypt "$plain"
else
  name="gis-$stamp.dump"
  mv "$plain" "$BACKUP_DIR/.partial-$name"
fi
final="$BACKUP_DIR/daily/$name"
mv "$BACKUP_DIR/.partial-$name" "$final"
log "wrote $final ($(du -h "$final" | cut -f1), $tables tables)"

# 4. Weekly: keep the first backup of each 7-day period as well.
weekly=""
if [[ "$KEEP_WEEKLY" -gt 0 ]] && [[ -z "$(find "$BACKUP_DIR/weekly" -name 'gis-*' -mtime -7 -print -quit)" ]]; then
  weekly="$BACKUP_DIR/weekly/$name"
  ln "$final" "$weekly" 2>/dev/null || cp "$final" "$weekly"
  log "kept as weekly: $weekly"
fi

# 5. Rotation (newest first by the timestamp in the name).
prune() {
  local dir="$1" keep="$2"
  ls -1 "$dir" | { grep -E '^gis-[0-9]{8}T[0-9]{6}Z\.dump(\.age|\.gpg)?$' || true; } | sort -r | tail -n +"$((keep + 1))" |
    while read -r old; do rm -f "$dir/$old"; log "removed old backup $dir/$old"; done
}
prune "$BACKUP_DIR/daily" "$KEEP_DAILY"
prune "$BACKUP_DIR/weekly" "$KEEP_WEEKLY"

# 6. Off-site copy.
if [[ -n "$RCLONE_REMOTE" ]]; then
  command -v rclone >/dev/null || die "RCLONE_REMOTE is set but rclone is not installed"
  rclone copyto "$final" "$RCLONE_REMOTE/daily/$name" --no-traverse
  [[ -n "$weekly" ]] && rclone copyto "$weekly" "$RCLONE_REMOTE/weekly/$name" --no-traverse
  log "copied off-site to $RCLONE_REMOTE"
else
  log "off-site copy skipped (RCLONE_REMOTE not set)"
fi
[[ -z "$AGE_RECIPIENT$GPG_RECIPIENT" ]] && log "WARNING: backup is not encrypted (set BACKUP_AGE_RECIPIENT)"

if [[ -n "$PING_URL" ]]; then
  curl -fsS -m 10 --retry 3 "$PING_URL" > /dev/null || log "WARNING: could not ping BACKUP_PING_URL"
fi
# 7. Heartbeat for /admin (written last: only a backup that got this far counts).
(umask 022 && mkdir -p "$ROOT/$STATE_DIR")  # readable by the backend container (umask is 077 here)
printf '{"finished_at": "%s", "file": "%s", "size_bytes": %s, "tables": %s, "encrypted": %s, "offsite": %s}\n' \
  "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$name" "$(wc -c < "$final" | tr -d ' ')" "${tables:-0}" \
  "$([[ -n "$AGE_RECIPIENT$GPG_RECIPIENT" ]] && echo true || echo false)" \
  "$([[ -n "$RCLONE_REMOTE" ]] && echo true || echo false)" > "$ROOT/$STATE_DIR/.backup.json.tmp"
chmod 644 "$ROOT/$STATE_DIR/.backup.json.tmp"
mv -f "$ROOT/$STATE_DIR/.backup.json.tmp" "$ROOT/$STATE_DIR/backup.json"
log "backup done: $name"
