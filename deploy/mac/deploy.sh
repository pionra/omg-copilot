#!/bin/sh
set -eu
ROOT="${OMG_ROOT:-$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)}"
cd "$ROOT"
: "${OMG_DB_PATH:?Copy .env.example to .env and set deployment values}"
uv run --project backend python -m pip --version >/dev/null 2>&1 || true
(cd frontend && npm ci --no-audit --no-fund && npm run build)
printf '%s\n' 'Build complete. Load deploy/mac plists with launchctl after reviewing paths and environment.'
