#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
APP_USER="${SUDO_USER:-$(id -un)}"
APP_GROUP="$(id -gn "${APP_USER}")"

if [ ! -f "${APP_DIR}/.env" ]; then
  echo "Error: ${APP_DIR}/.env not found. Create .env before installing services." >&2
  exit 1
fi

if [ ! -x "${APP_DIR}/.venv/bin/uvicorn" ]; then
  echo "Error: ${APP_DIR}/.venv/bin/uvicorn not found. Create .venv and install requirements.txt first." >&2
  exit 1
fi

render_unit() {
  local src="$1"
  local dst="$2"
  sed \
    -e "s|__APP_DIR__|${APP_DIR}|g" \
    -e "s|__APP_USER__|${APP_USER}|g" \
    -e "s|__APP_GROUP__|${APP_GROUP}|g" \
    "${src}" | sudo tee "${dst}" > /dev/null
}

render_unit "${SCRIPT_DIR}/hspt_mon.service" "/etc/systemd/system/hspt_mon.service"
render_unit "${SCRIPT_DIR}/hspt_mon-collector.service" "/etc/systemd/system/hspt_mon-collector.service"

sudo systemctl daemon-reload
sudo systemctl enable --now hspt_mon.service hspt_mon-collector.service

echo "Installed and started:"
sudo systemctl status hspt_mon.service hspt_mon-collector.service --no-pager
