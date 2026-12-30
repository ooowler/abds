#!/usr/bin/env bash
set -eu

install -m 600 /opt/airflow/initial-passwords.json "$AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_PASSWORDS_FILE"
airflow db migrate
airflow connections import --overwrite /opt/airflow/connections.json

airflow dag-processor &
processor=$!
airflow scheduler &
scheduler=$!
airflow api-server --host 0.0.0.0 --port 8080 &
api=$!

trap 'kill "$processor" "$scheduler" "$api" 2>/dev/null || true' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
wait -n "$processor" "$scheduler" "$api"
