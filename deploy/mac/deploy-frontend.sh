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
  printf 'dry-run: would start frontend from %s/frontend\n' "$ROOT"
  exit 0
fi
cd "$ROOT/frontend"
exec npm run start -- --hostname 127.0.0.1 --port 3000
