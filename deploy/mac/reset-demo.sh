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
  printf 'dry-run: would reset demo database at %s\n' "$ROOT"
  exit 0
fi
exec uv run --project backend python deploy/reset_demo.py --restore-test-calendar
