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
restored="$(count "$check_db" articles)"
live="$(count "$POSTGRES_DB" articles)"
echo "articles: restored $restored, live now $live"
# Articles are never deleted, so a good backup has > 0 and at most the live count
if [ "$restored" -eq 0 ] || [ "$restored" -gt "$live" ]; then fail=1; fi
# Keywords can legitimately shrink (make rebuild-keywords after a stopword change),
# so only check that the backup contains them
kw="$(count "$check_db" article_keywords)"
echo "article_keywords: restored $kw"
if [ "$kw" -eq 0 ]; then fail=1; fi
[ "$fail" -eq 0 ] && echo "restore check OK" || { echo "restore check FAILED"; exit 1; }
