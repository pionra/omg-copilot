#!/bin/sh
set -eu
ROOT="${OMG_ROOT:-/Users/pion/kmu-agent/last_test/git}"
cd "$ROOT/frontend"
exec npm run start -- --hostname 127.0.0.1 --port 3000
