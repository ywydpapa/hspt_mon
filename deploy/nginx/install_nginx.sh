#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF_SRC="${SCRIPT_DIR}/hspt_mon.conf"

if ! command -v nginx >/dev/null 2>&1; then
  echo "Error: nginx is not installed. Install it first (e.g. sudo apt install -y nginx)." >&2
  exit 1
fi

if [ -d /etc/nginx/sites-available ] && [ -d /etc/nginx/sites-enabled ]; then
  sudo cp "${CONF_SRC}" /etc/nginx/sites-available/hspt_mon
  sudo ln -sf /etc/nginx/sites-available/hspt_mon /etc/nginx/sites-enabled/hspt_mon
  if [ -e /etc/nginx/sites-enabled/default ]; then
    sudo rm -f /etc/nginx/sites-enabled/default
  fi
else
  sudo cp "${CONF_SRC}" /etc/nginx/conf.d/hspt_mon.conf
fi

sudo nginx -t
sudo systemctl enable --now nginx
sudo systemctl reload nginx

echo "Nginx is now proxying port 80 -> 127.0.0.1:8000"
