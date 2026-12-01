#!/bin/bash
set -euo pipefail

run_sql() {
  psql --set=ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" "$@"
}

run_sql \
  --set=owner_password="$DB_OWNER_PASSWORD" \
  --set=contracts_password="$CONTRACTS_DB_PASSWORD" \
  --set=payments_password="$PAYMENTS_DB_PASSWORD" \
  --set=maintenance_password="$MAINTENANCE_DB_PASSWORD" \
  --set=bot_password="$BOT_DB_PASSWORD" \
  --set=notifications_password="$NOTIFICATIONS_DB_PASSWORD" \
  --set=reader_password="$GRAFANA_DB_PASSWORD" \
  --file=/opt/techo/database.sql

for service in contracts payments maintenance bot notifications; do
  run_sql \
    --set=schema_name="$service" \
    --set=app_user="${service}_app" \
    --file=/opt/techo/schema.sql
done

touch "$PGDATA/techo-initialized"
