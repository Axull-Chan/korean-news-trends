#!/usr/bin/env bash
# Dump both databases (our news data + Airflow's history) to $BACKUP_DIR, compressed.
# Keeps the newest $BACKUP_KEEP dumps of each. Counting files (not age) means old backups
# are never deleted just because backups stopped running for a while.
set -euo pipefail

dir="${BACKUP_DIR:-/backups}"
keep="${BACKUP_KEEP:-7}"
ts="$(date -u +%Y%m%dT%H%M%SZ)"
export PGHOST="${POSTGRES_HOST:-postgres}" PGPORT="${POSTGRES_PORT:-5432}"
export PGUSER="$POSTGRES_USER" PGPASSWORD="$POSTGRES_PASSWORD"

mkdir -p "$dir"
for db in "$POSTGRES_DB" airflow; do
    tmp="$dir/.${db}_${ts}.dump.partial"
    trap 'rm -f "$tmp"' EXIT  # never leave a half-written file that looks like a backup
    pg_dump --format=custom --compress=6 --file="$tmp" "$db"
    mv "$tmp" "$dir/${db}_${ts}.dump"
    trap - EXIT
    echo "backed up $db -> ${db}_${ts}.dump ($(du -h "$dir/${db}_${ts}.dump" | cut -f1))"

    # shellcheck disable=SC2012  # names are ours: no spaces or newlines
    ls -1t "$dir/${db}_"*.dump | tail -n +"$((keep + 1))" | while read -r old; do
        rm -f -- "$old"
        echo "removed old backup $(basename "$old")"
    done
done
