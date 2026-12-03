#!/usr/bin/env bash
# Stop the local web server, worker and database started by run-local.sh. Data is kept in .localdb/.
cd "$(dirname "$0")/.."
pkill -f "madhyast-sat api" 2>/dev/null || true
pkill -f "madhyast-sat worker" 2>/dev/null || true
pkill -f "madhyast-sat scheduler-tick" 2>/dev/null || true
PGBIN="${PGBIN:-}"
for c in /Applications/Postgres.app/Contents/Versions/latest/bin /Applications/Postgres.app/Contents/Versions/17/bin /opt/homebrew/bin /usr/local/bin; do
  [ -z "$PGBIN" ] && [ -x "$c/pg_ctl" ] && PGBIN="$c"
done
[ -d .localdb/pg ] && "$PGBIN/pg_ctl" -D .localdb/pg stop -m fast 2>/dev/null
echo "Stopped. Your data is kept in .localdb/ (run scripts/run-local.sh --reset to start fresh)."
