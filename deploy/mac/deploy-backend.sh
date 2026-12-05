#!/usr/bin/env bash
set -euo pipefail
PATH="/opt/homebrew/bin:/usr/local/bin:${PATH:-/usr/bin:/bin}"
export PATH
ROOT="${OMG_ROOT:-$HOME/omg-live}"
cd "$ROOT"
set -a
. ./.env
set +a
if [[ "${DEPLOY_DRY_RUN:-0}" == "1" ]]; then
  printf 'dry-run: would start backend from %s\n' "$ROOT"
  exit 0
fi
: "${OMG_DB_PATH:?Set OMG_DB_PATH in the deployment environment}"
exec uv run --project backend uvicorn --app-dir backend app.main:app --host 127.0.0.1 --port 8000
