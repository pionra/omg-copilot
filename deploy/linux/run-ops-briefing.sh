#!/usr/bin/env bash
set -euo pipefail

# Called by systemd at 08:30 and 18:30 Asia/Seoul. The API records the
# execution as scheduled; no Calendar or Gmail write occurs in this wrapper.
API_BASE_URL="${API_BASE_URL:-http://127.0.0.1:8100}"
ADMIN_PASSWORD="${ADMIN_PASSWORD:?ADMIN_PASSWORD must be set in the service EnvironmentFile}"

hour="$(TZ=Asia/Seoul date +%H)"
case "$hour" in
  08) schedule="ops_morning" ;;
  18) schedule="ops_evening" ;;
  *) printf 'unexpected Seoul execution hour: %s\n' "$hour" >&2; exit 1 ;;
esac

curl --fail-with-body --silent --show-error \
  --header "X-Admin-Password: ${ADMIN_PASSWORD}" \
  --header 'Content-Type: application/json' \
  --request POST "${API_BASE_URL%/}/ops/schedule/${schedule}/run"
printf '\n'
