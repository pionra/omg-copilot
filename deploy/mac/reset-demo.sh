#!/bin/sh
set -eu
ROOT="${OMG_ROOT:-/Users/pion/kmu-agent/last_test/git}"
cd "$ROOT"
exec uv run --project backend python deploy/reset_demo.py --restore-test-calendar
