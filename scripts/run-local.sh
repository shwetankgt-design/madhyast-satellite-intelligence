#!/usr/bin/env bash
# Run Madhyast Satellite Intelligence on this computer for UAT.
#
#   scripts/run-local.sh            web console http://localhost:8080, field app http://localhost:8080/field
#   scripts/run-local.sh --https    also reachable from a phone on the same Wi-Fi (needed for GPS walking)
#   scripts/run-local.sh --lan      plain http on this computer's Wi-Fi address, for the Android app (APK)
#   scripts/run-local.sh --reset    wipe the local database and reload the UAT data
#
# Needs: Python 3.12 and PostgreSQL with PostGIS (Postgres.app on macOS: https://postgresapp.com).
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)

HTTPS=0; RESET=0; LAN=0
for a in "$@"; do
  case "$a" in
    --https) HTTPS=1 ;;
    --reset) RESET=1 ;;
    --lan) LAN=1 ;;
    *) echo "unknown option $a"; exit 2 ;;
  esac
done

DATA="$ROOT/.localdb"
DB_PORT=55432
API_PORT="${PORT:-8080}"
SOCK=/tmp
mkdir -p "$DATA"

# ---------------------------------------------------------------- PostgreSQL + PostGIS
PGBIN="${PGBIN:-}"
if [ -z "$PGBIN" ]; then
  for c in /Applications/Postgres.app/Contents/Versions/latest/bin /Applications/Postgres.app/Contents/Versions/17/bin \
           /opt/homebrew/bin /usr/local/bin "$(dirname "$(command -v pg_ctl 2>/dev/null || echo /x/x)")"; do
    if [ -x "$c/pg_ctl" ]; then PGBIN="$c"; break; fi
  done
fi
[ -x "$PGBIN/pg_ctl" ] || { echo "PostgreSQL not found. Install Postgres.app (includes PostGIS) or set PGBIN."; exit 1; }

PGDATA="$DATA/pg"
if [ "$RESET" = 1 ] && [ -d "$PGDATA" ]; then
  "$PGBIN/pg_ctl" -D "$PGDATA" stop -m fast >/dev/null 2>&1 || true
  rm -rf "$PGDATA"
  echo "Local database wiped."
fi
if [ ! -f "$PGDATA/PG_VERSION" ]; then
  echo "Creating local database cluster in .localdb/pg ..."
  "$PGBIN/initdb" -D "$PGDATA" -U madhyast --auth=trust -E UTF8 >/dev/null
fi
if ! "$PGBIN/pg_ctl" -D "$PGDATA" status >/dev/null 2>&1; then
  "$PGBIN/pg_ctl" -D "$PGDATA" -o "-p $DB_PORT -k $SOCK -c listen_addresses=localhost" -l "$DATA/postgres.log" start >/dev/null
  sleep 2
fi
PSQL=("$PGBIN/psql" -h "$SOCK" -p "$DB_PORT" -U madhyast -v ON_ERROR_STOP=1 -qtA)
if [ "$("${PSQL[@]}" -d postgres -c "select 1 from pg_database where datname='madhyast'")" != "1" ]; then
  "${PSQL[@]}" -d postgres -c "create database madhyast"
fi

# ---------------------------------------------------------------- Python environment
if [ ! -x .venv/bin/madhyast-sat ]; then
  echo "Installing Python dependencies (first run only) ..."
  python3.12 -m venv .venv 2>/dev/null || python3 -m venv .venv
  .venv/bin/pip install -q --upgrade pip
  .venv/bin/pip install -q -e ".[dev]"
fi

[ -f "$DATA/jwt_secret" ] || .venv/bin/python -c "import secrets;print(secrets.token_urlsafe(48))" > "$DATA/jwt_secret"
export MSAT_DATABASE_URL="postgresql+psycopg://madhyast@/madhyast?host=$SOCK&port=$DB_PORT"
export MSAT_ENV=local MSAT_AUTH_MODE=local MSAT_LOG_LEVEL="${MSAT_LOG_LEVEL:-WARNING}"
export MSAT_LOCAL_JWT_SECRET="$(cat "$DATA/jwt_secret")"
export MSAT_MEDIA_DIR="$DATA/media"
S=.venv/bin/madhyast-sat

# ---------------------------------------------------------------- schema + UAT data
EMPTY=$("${PSQL[@]}" -d madhyast -c "select count(*)=0 from pg_tables where schemaname='public' and tablename='farm'")
if [ "$EMPTY" = "t" ]; then
  if [ -f uat/madhyast_uat.dump ]; then
    echo "Loading UAT snapshot (real survey + processed Sentinel images + alerts) ..."
    "$PGBIN/pg_restore" -h "$SOCK" -p "$DB_PORT" -U madhyast -d madhyast --no-owner uat/madhyast_uat.dump
  else
    echo "No UAT snapshot found; building from the survey (images download on first pipeline run) ..."
    .venv/bin/alembic upgrade head
    $S seed --survey ../satellite-v2/farmers.json >/dev/null
  fi
fi
.venv/bin/alembic upgrade head >/dev/null
$S seed >/dev/null   # adds any new indices, crops or schedules; never overwrites

# UAT users (idempotent)
$S create-user admin-1 --name "Admin" --roles admin >/dev/null
$S create-user author-1 --name "Rule Author" --roles rule_author >/dev/null
$S create-user approver-1 --name "Agronomy Lead" --roles rule_approver >/dev/null
$S create-user approver-2 --name "Data Science Lead" --roles rule_approver >/dev/null
$S create-user agro-lead-1 --name "Agronomy Lead (board)" --roles agronomist >/dev/null
$S create-user fpo-malnad-1 --name "Malnad HFPCL Manager" --roles fpo_manager --areas Sagar,Thirthahalli >/dev/null
$S create-user analyst-1 --name "Analyst" --roles analyst >/dev/null
$S create-user data-1 --name "Data Manager" --roles data_manager >/dev/null
$S create-user lrp-sagar-01 --name "LRP Sagar 01" --roles field_officer --areas Sagar >/dev/null
$S create-user lrp-thirthahalli-01 --name "LRP Thirthahalli 01" --roles field_officer --areas Thirthahalli,Hosanagara >/dev/null
$S create-user lrp-shivamogga-01 --name "LRP Shivamogga 01" --roles field_officer --areas Shivamogga,Bhadravathi >/dev/null

# ---------------------------------------------------------------- worker + scheduler + web
cleanup() { kill "${WORKER_PID:-}" "${SCHED_PID:-}" 2>/dev/null || true; }
trap cleanup EXIT INT TERM
$S worker > "$DATA/worker.log" 2>&1 &
WORKER_PID=$!
( while true; do $S scheduler-tick >/dev/null 2>&1 || true; sleep 60; done ) &
SCHED_PID=$!

HOST=127.0.0.1; SSL=(); SCHEME=http
IP=$(ipconfig getifaddr en0 2>/dev/null || hostname -I 2>/dev/null | awk '{print $1}' || echo 127.0.0.1)
[ "$LAN" = 1 ] && HOST=0.0.0.0
if [ "$HTTPS" = 1 ]; then
  if [ ! -f "$DATA/cert.pem" ] || ! grep -q "$IP" "$DATA/cert.ip" 2>/dev/null; then
    openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj "/CN=madhyast-local" \
      -addext "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:$IP" \
      -keyout "$DATA/key.pem" -out "$DATA/cert.pem" >/dev/null 2>&1
    echo "$IP" > "$DATA/cert.ip"
  fi
  HOST=0.0.0.0; SCHEME=https; SSL=(--ssl-certfile "$DATA/cert.pem" --ssl-keyfile "$DATA/key.pem")
fi

echo ""
echo "  Madhyast Satellite Intelligence is running"
echo "  Web console : $SCHEME://localhost:$API_PORT"
echo "  Field app   : $SCHEME://localhost:$API_PORT/field"
[ "$LAN" = 1 ] && [ "$HTTPS" = 0 ] && echo "  Android app : server address http://$IP:$API_PORT   (same Wi-Fi)"
[ "$HTTPS" = 1 ] && echo "  On a phone  : $SCHEME://$IP:$API_PORT/field   (same Wi-Fi; accept the certificate warning once)"
echo "  API docs    : $SCHEME://localhost:$API_PORT/docs"
echo "  Logs        : .localdb/worker.log, .localdb/postgres.log"
echo "  Stop        : Ctrl+C here, then scripts/stop-local.sh to stop the database"
echo ""
$S api --host "$HOST" --port "$API_PORT" --workers 1 ${SSL[@]+"${SSL[@]}"}
