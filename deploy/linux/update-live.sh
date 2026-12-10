#!/usr/bin/env bash
set -euo pipefail

LIVE_ROOT="${OMG_ROOT:-/home/ubuntu/omg-live}"
REPO_URL="${REPO_URL:-}"
DRY_RUN="${DRY_RUN:-0}"

run() {
  if [[ "$DRY_RUN" == "1" ]]; then
    printf 'dry-run: %s\n' "$*"
  else
    "$@"
  fi
}

if [[ "$DRY_RUN" != "1" && -z "$REPO_URL" ]]; then
  printf '%s\n' 'REPO_URL must be set to the public GitHub repository URL' >&2
  exit 1
fi

if [[ "$DRY_RUN" == "1" ]]; then
  REPO_URL="${REPO_URL:-<public-github-repository-url>}"
  printf 'dry-run: update %s from %s (master)\n' "$LIVE_ROOT" "$REPO_URL"
  printf '%s\n' 'dry-run: would run git fetch/reset or clone, uv sync, npm ci, NODE_OPTIONS=--max-old-space-size=768 npm run build'
  printf '%s\n' 'dry-run: would restart omg-backend.service and omg-frontend.service only after all build steps succeed'
  printf '%s\n' 'dry-run: sudo install briefing service and timer'
  printf '%s\n' 'dry-run: sudo install omg-reset-demo.service and omg-reset-demo.timer'
  printf '%s\n' 'dry-run: sudo chmod runner'
  printf '%s\n' 'dry-run: sudo systemctl daemon-reload'
  printf '%s\n' 'dry-run: sudo systemctl enable omg-ops-briefing.timer omg-reset-demo.timer'
  exit 0
fi

if [[ -d "$LIVE_ROOT/.git" ]]; then
  run git -C "$LIVE_ROOT" fetch --prune origin master
  run git -C "$LIVE_ROOT" checkout master
  run git -C "$LIVE_ROOT" reset --hard origin/master
else
  run sudo install -d -o ubuntu -g ubuntu "$(dirname -- "$LIVE_ROOT")"
  run git clone --branch master --single-branch "$REPO_URL" "$LIVE_ROOT"
fi

run env UV_PYTHON=3.12 uv sync --project "$LIVE_ROOT/backend"
run npm ci --prefix "$LIVE_ROOT/frontend" --no-audit --no-fund
run env NODE_OPTIONS=--max-old-space-size=768 npm run build --prefix "$LIVE_ROOT/frontend"

# Reinstall and enable the briefing timer on every real update. These
# operations are idempotent and happen only after the build succeeds.
run sudo install -D -m 0644 "$LIVE_ROOT/systemd/omg-ops-briefing.service" /etc/systemd/system/omg-ops-briefing.service
run sudo install -D -m 0644 "$LIVE_ROOT/systemd/omg-ops-briefing.timer" /etc/systemd/system/omg-ops-briefing.timer
run sudo install -D -m 0644 "$LIVE_ROOT/systemd/omg-reset-demo.service" /etc/systemd/system/omg-reset-demo.service
run sudo install -D -m 0644 "$LIVE_ROOT/systemd/omg-reset-demo.timer" /etc/systemd/system/omg-reset-demo.timer
run sudo chmod 0755 "$LIVE_ROOT/deploy/linux/run-ops-briefing.sh"
run sudo systemctl daemon-reload
run sudo systemctl enable omg-ops-briefing.timer omg-reset-demo.timer

# This is deliberately the last operation: a failed fetch, dependency install, or
# build leaves the currently running services untouched.
run sudo systemctl restart omg-backend.service omg-frontend.service
printf 'live copy updated successfully: %s\n' "$LIVE_ROOT"
