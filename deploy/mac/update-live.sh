#!/usr/bin/env bash
set -euo pipefail

# launchd does not provide a shell PATH or project environment.
PATH="/opt/homebrew/bin:/usr/local/bin:${PATH:-/usr/bin:/bin}"
export PATH

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
SOURCE_ROOT="$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd)"
cd "$SOURCE_ROOT"
if [[ ! -f ./.env ]]; then
  printf '%s\n' 'missing repository root .env; copy .env.example and set deployment values' >&2
  exit 1
fi
set -a
. ./.env
set +a

OMG_ROOT="${OMG_ROOT:-$HOME/omg-live}"
if [[ "${DEPLOY_DRY_RUN:-0}" == "1" ]]; then
  printf 'dry-run: would update master live copy at %s and run frontend npm ci/build\n' "$OMG_ROOT"
  exit 0
fi
if [[ "$OMG_ROOT" == "$SOURCE_ROOT" ]]; then
  printf '%s\n' 'OMG_ROOT must be a separate live copy, not the development folder' >&2
  exit 1
fi

if [[ -d "$OMG_ROOT/.git" ]]; then
  git -C "$OMG_ROOT" fetch origin master
  git -C "$OMG_ROOT" checkout master
  git -C "$OMG_ROOT" reset --hard origin/master
else
  mkdir -p "$(dirname -- "$OMG_ROOT")"
  git clone --branch master "$SOURCE_ROOT" "$OMG_ROOT"
fi

# The live copy owns its runtime files; seed its private .env only on first setup.
if [[ ! -f "$OMG_ROOT/.env" ]]; then
  cp "$SOURCE_ROOT/.env" "$OMG_ROOT/.env"
fi

NPM_BIN="${NPM_BIN:-npm}"
(cd "$OMG_ROOT/frontend" && "$NPM_BIN" ci --no-audit --no-fund && "$NPM_BIN" run build)
printf 'live copy updated: %s\n' "$OMG_ROOT"
