#!/usr/bin/env bash
# DSH-01: create or refresh the read-only MariaDB account Metabase uses (isms_report).
# Re-run after any migration that adds a rpt_* view. Prints no secrets.
# Usage: scripts/report_db_user.sh [extra docker compose -f args are taken from COMPOSE_FILES]
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -f .env ]]; then set -a; source .env; set +a; fi
: "${ISMS_REPORT_DB_PASSWORD:?Set ISMS_REPORT_DB_PASSWORD in .env (16+ characters)}"
files=(${COMPOSE_FILES:--f docker-compose.yml -f docker-compose.override.yml})
docker compose "${files[@]}" exec -T -e ISMS_REPORT_DB_PASSWORD app \
  python -m app.services.reporting_grants \
  | docker compose "${files[@]}" exec -T db sh -c 'mariadb -uroot -p"$MARIADB_ROOT_PASSWORD"'
echo "isms_report: SELECT granted on rpt_* views only."
