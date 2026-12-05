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
  printf 'dry-run: would build live copy at %s\n' "$ROOT"
  exit 0
fi
: "${OMG_DB_PATH:?Set OMG_DB_PATH in the live copy .env}"
(cd frontend && npm ci --no-audit --no-fund && npm run build)
printf '%s\n' 'Build complete. Load the live-copy plists with launchctl.'
