#!/usr/bin/env bash
# One-time setup on the Raspberry Pi.
#   git clone https://github.com/dsmasrani/iMessageGameBot.git && sudo iMessageGameBot/deploy/install.sh
# Installs to /opt/gcbot, runs as the 'gcbot' user, stores scores in /var/lib/gcbot.
set -euo pipefail

REPO=${REPO:-https://github.com/dsmasrani/iMessageGameBot.git}
BRANCH=${BRANCH:-main}
APP=/opt/gcbot
DATA=/var/lib/gcbot

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo"; exit 1; }

echo "==> Installing packages"
apt-get update -qq
apt-get install -y -qq git python3-venv python3-pip >/dev/null

echo "==> Creating the gcbot user"
id gcbot &>/dev/null || useradd --system --home-dir "$DATA" --create-home --shell /usr/sbin/nologin gcbot

echo "==> Fetching the code into $APP"
if [ ! -d "$APP/.git" ]; then
  git clone --quiet --branch "$BRANCH" "$REPO" "$APP"
fi
chown -R gcbot:gcbot "$APP"
mkdir -p "$DATA/backups" && chown -R gcbot:gcbot "$DATA"

echo "==> Building the virtualenv"
sudo -u gcbot -H python3 -m venv "$APP/.venv"
sudo -u gcbot -H "$APP/.venv/bin/pip" install --quiet --upgrade pip
sudo -u gcbot -H "$APP/.venv/bin/pip" install --quiet -e "$APP[test]"

echo "==> Running tests"
(cd "$APP" && sudo -u gcbot -H .venv/bin/python -m pytest -q)

FIRST_RUN=0
if [ ! -f "$APP/.env" ]; then
  FIRST_RUN=1
  cp "$APP/.env.example" "$APP/.env"
  sed -i "s|^GCBOT_DATA_DIR=.*|GCBOT_DATA_DIR=$DATA|" "$APP/.env"
  chown gcbot:gcbot "$APP/.env"
  chmod 600 "$APP/.env"
fi

echo "==> Installing the systemd service and hourly auto-update timer"
install -m 644 "$APP/deploy/gcbot.service" /etc/systemd/system/gcbot.service
install -m 644 "$APP/deploy/gcbot-update.service" /etc/systemd/system/gcbot-update.service
install -m 644 "$APP/deploy/gcbot-update.timer" /etc/systemd/system/gcbot-update.timer
install -m 644 "$APP/deploy/gcbot-update.path" /etc/systemd/system/gcbot-update.path
chmod +x "$APP/deploy/"*.sh
systemctl daemon-reload
systemctl enable gcbot >/dev/null
systemctl enable --now gcbot-update.timer >/dev/null
systemctl enable --now gcbot-update.path >/dev/null

if [ "$FIRST_RUN" -eq 1 ]; then
  echo
  echo "Almost done. Fill in your Sendblue keys and group ids:"
  echo "  sudo nano $APP/.env"
  echo "then start the bot:"
  echo "  sudo systemctl start gcbot && journalctl -u gcbot -f"
else
  systemctl restart gcbot
  systemctl --no-pager --lines=5 status gcbot || true
fi
