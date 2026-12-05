#!/bin/sh
set -eu
ROOT="${OMG_ROOT:-/Users/pion/kmu-agent/last_test/git}"
cd "$ROOT"
: "${OMG_DB_PATH:?Set OMG_DB_PATH in the deployment environment}"
exec uv run --project backend uvicorn --app-dir backend app.main:app --host 127.0.0.1 --port 8000
