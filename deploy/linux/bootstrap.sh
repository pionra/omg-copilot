#!/usr/bin/env bash
set -euo pipefail

# Oracle Ubuntu 22.04 / x86_64 bootstrap for the ubuntu account.
DRY_RUN="${DRY_RUN:-0}"
LIVE_ROOT="/home/ubuntu/omg-live"
DATA_ROOT="/home/ubuntu/omg-data"
SECRETS_ROOT="$DATA_ROOT/secrets"
SWAP_FILE="/swapfile"

run() {
  if [[ "$DRY_RUN" == "1" ]]; then
    printf 'dry-run: %s\n' "$*"
  else
    "$@"
  fi
}

run_shell() {
  if [[ "$DRY_RUN" == "1" ]]; then
    printf 'dry-run: %s\n' "$1"
  else
    bash -c "$1"
  fi
}

if [[ "$DRY_RUN" != "1" ]]; then
  if [[ "$(id -u)" != "0" ]]; then
    printf '%s\n' 'bootstrap must run as root (use sudo)' >&2
    exit 1
  fi
  if [[ ! -f /etc/os-release ]] || ! grep -qE '^VERSION_ID="22\.04"' /etc/os-release; then
    printf '%s\n' 'this script targets Ubuntu 22.04' >&2
    exit 1
  fi
  if [[ "$(uname -m)" != "x86_64" ]]; then
    printf '%s\n' 'this script targets x86_64' >&2
    exit 1
  fi
fi

# A sparse 4 GiB file is created only when swap is not already present.
if [[ "$DRY_RUN" == "1" ]]; then
  printf 'dry-run: would create 4G %s and add one idempotent /etc/fstab entry\n' "$SWAP_FILE"
else
  if ! swapon --show=NAME | grep -qx "$SWAP_FILE"; then
    if [[ ! -f "$SWAP_FILE" ]]; then
      fallocate -l 4G "$SWAP_FILE"
      chmod 600 "$SWAP_FILE"
      mkswap "$SWAP_FILE"
    fi
    swapon "$SWAP_FILE"
  fi
  grep -qE "^[[:space:]]*${SWAP_FILE//\//\\/}[[:space:]]" /etc/fstab || \
    printf '%s none swap sw 0 0\n' "$SWAP_FILE" >> /etc/fstab
fi

run timedatectl set-timezone Asia/Seoul
run apt-get update
run apt-get install -y ca-certificates curl git gnupg lsb-release software-properties-common \
  build-essential python3-venv

# uv is installed system-wide and is safe to re-run; its installer is pinned to the
# requested Python interpreter and never receives credentials from this script.
if [[ "$DRY_RUN" == "1" ]]; then
  printf '%s\n' 'dry-run: would install uv for Python 3.12 at /usr/local/bin/uv'
  printf '%s\n' 'dry-run: would install the uv-managed Python 3.12 runtime'
else
  if [[ ! -x /usr/local/bin/uv ]]; then
    curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin UV_UNMANAGED_INSTALL=1 sh
  fi
  /usr/local/bin/uv python install 3.12
fi

# NodeSource supplies the current Node LTS stream on Ubuntu 22.04.
run_shell 'curl -fsSL https://deb.nodesource.com/setup_lts.x | bash -'
run apt-get install -y nodejs

# Cloudflare's official apt repository; no inbound firewall or listening port is added.
run_shell 'install -d -m 0755 /usr/share/keyrings && curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg | tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null && printf "%s\\n" "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared $(. /etc/os-release && printf "%s" "$VERSION_CODENAME") main" > /etc/apt/sources.list.d/cloudflared.list'
run apt-get update
run apt-get install -y cloudflared

run install -d -o ubuntu -g ubuntu -m 0755 "$LIVE_ROOT" "$DATA_ROOT"
run install -d -o ubuntu -g ubuntu -m 0700 "$SECRETS_ROOT"
run chown ubuntu:ubuntu "$LIVE_ROOT" "$DATA_ROOT"
run chmod 700 "$SECRETS_ROOT"
printf '%s\n' 'bootstrap complete (no external ports or firewall rules were changed)'
