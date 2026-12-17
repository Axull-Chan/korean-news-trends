#!/usr/bin/env bash
# Prove the newest news backup restores: load it into a throwaway database, compare row
# counts with the live database, then drop the throwaway database. Never touches live data.
set -euo pipefail

dir="${BACKUP_DIR:-/backups}"
export PGHOST="${POSTGRES_HOST:-postgres}" PGPORT="${POSTGRES_PORT:-5432}"
export PGUSER="$POSTGRES_USER" PGPASSWORD="$POSTGRES_PASSWORD"
check_db=news_restore_check

# shellcheck disable=SC2012
latest="$(ls -1t "$dir/${POSTGRES_DB}_"*.dump 2>/dev/null | head -n 1)"
[ -n "$latest" ] || { echo "no backup found in $dir"; exit 1; }
echo "checking $(basename "$latest")"

dropdb --if-exists "$check_db"
createdb "$check_db"
trap 'dropdb --if-exists "$check_db"' EXIT
pg_restore --no-owner --exit-on-error --dbname="$check_db" "$latest"

count() { psql -tAc "SELECT count(*) FROM $2" "$1"; }
fail=0
for table in articles article_keywords; do
    restored="$(count "$check_db" "$table")"
    live="$(count "$POSTGRES_DB" "$table")"
    echo "$table: restored $restored, live now $live"
    # Live data only grows after the backup, so restored must be > 0 and <= live
    if [ "$restored" -eq 0 ] || [ "$restored" -gt "$live" ]; then fail=1; fi
done
[ "$fail" -eq 0 ] && echo "restore check OK" || { echo "restore check FAILED"; exit 1; }
