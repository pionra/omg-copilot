#!/usr/bin/env bash
set -euo pipefail
PATH="/opt/homebrew/bin:/usr/local/bin:${PATH:-/usr/bin:/bin}"
export PATH
SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
SOURCE_ROOT="$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)"
cd "$SOURCE_ROOT"
set -a
. ./.env
set +a
ROOT="${OMG_ROOT:-$HOME/omg-live}"
if [[ "${DEPLOY_DRY_RUN:-0}" == "1" ]]; then
  printf 'dry-run: would start frontend from %s/frontend\n' "$ROOT"
  exit 0
fi
cd "$ROOT/frontend"
exec npm run start -- --hostname 127.0.0.1 --port 3000
