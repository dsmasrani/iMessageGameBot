#!/usr/bin/env bash
# Pull the latest code from GitHub, test it, restart the bot. Rolls back if anything fails.
# Posts "✓ Updated to <commit>" plus the new commit lines in the test group, or a rollback notice.
#   sudo /opt/gcbot/deploy/update.sh            # main
#   sudo /opt/gcbot/deploy/update.sh my-branch  # any other branch
# gcbot-update.timer runs this every hour; it does nothing when there's nothing new.
set -euo pipefail

# The update replaces this very file; run from a copy so bash never reads a half-changed script.
if [ -z "${GCBOT_UPDATE_COPY:-}" ]; then
  copy=$(mktemp /tmp/gcbot-update.XXXXXX)
  cp "$0" "$copy"
  GCBOT_UPDATE_COPY="$copy" exec bash "$copy" "$@"
fi
trap 'rm -f "$GCBOT_UPDATE_COPY"' EXIT

APP=/opt/gcbot
DATA=/var/lib/gcbot
BRANCH=${1:-main}
UNITS=/etc/systemd/system
SEED_STAGING=1  # copy prod scores into the test group's file on every deploy; 0 turns it off
FAILED="$DATA/.update-failed"  # last commit that failed, so the hourly timer doesn't retry it
REQUEST="$DATA/update-requested"  # written by /update in the staging chat; gcbot-update.path starts us

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo"; exit 1; }
as_bot() { sudo -u gcbot -H "$@"; }
cd "$APP"

# One update at a time (the hourly timer and a manual run could overlap).
exec 9>/run/gcbot-update.lock
flock -n 9 || { echo "Another update is already running"; exit 0; }

# Post to the test group. A failed post never fails the update.
notify() {
  as_bot .venv/bin/python -m gcbot say --group test "$1" || echo "(couldn't post to the test group)"
}

# Started by /update? Then answer in the staging chat even when there's nothing new.
REQUESTED=0
if [ -f "$REQUEST" ]; then
  REQUESTED=1
  echo "Requested from the staging chat: $(cat "$REQUEST")"
  rm -f "$REQUEST"
fi

OLD=$(as_bot git rev-parse HEAD)
as_bot git fetch --quiet origin "$BRANCH"
NEW=$(as_bot git rev-parse "origin/$BRANCH")
if [ "$OLD" = "$NEW" ]; then
  echo "Already up to date (${OLD:0:7})"
  [ "$REQUESTED" -eq 1 ] && notify "Up to Date"
  exit 0
fi
# Only the timer skips it (systemd sets INVOCATION_ID); manual runs and /update always retry.
if [ -n "${INVOCATION_ID:-}" ] && [ "$REQUESTED" -eq 0 ] && [ -f "$FAILED" ] && [ "$(cat "$FAILED")" = "$NEW" ]; then
  echo "Skipping ${NEW:0:7}: it failed before. Push a fix, or run update.sh by hand to retry."
  exit 0
fi

install_rev() {
  as_bot git checkout --quiet --force -B "$BRANCH" "$1"
  as_bot .venv/bin/pip install --quiet -e ".[test]"
}
rollback() {
  echo "✗ $1, rolling back to ${OLD:0:7}"
  install_rev "$OLD"
  systemctl restart gcbot
  echo "$NEW" > "$FAILED"
  notify "✗ Update to ${NEW:0:7} failed ($1), rolled back to ${OLD:0:7}
$CHANGES"
  exit 1
}

STAMP=$(date +%F-%H%M)
mkdir -p "$DATA/backups"
for f in "$DATA"/scores-*.json; do
  if [ -e "$f" ]; then cp -p "$f" "$DATA/backups/pre-update-$STAMP-$(basename "$f")"; fi
done
chown -R gcbot:gcbot "$DATA/backups"

# What's being deployed: one line per commit, newest first, merge commits left out.
MAX_LINES=10
TOTAL=$(as_bot git rev-list --count --no-merges "$OLD..$NEW")
CHANGES=$(as_bot git log --no-merges --format='• %s (%h)' -n "$MAX_LINES" "$OLD..$NEW")
if [ "$TOTAL" -gt "$MAX_LINES" ]; then
  CHANGES="$CHANGES
…and $((TOTAL - MAX_LINES)) more"
fi
echo "Updating ${OLD:0:7} → ${NEW:0:7}"
echo "$CHANGES"

install_rev "$NEW"
as_bot .venv/bin/python -m pytest -q || rollback "tests failed"

install -m 644 "$APP/deploy/gcbot.service" "$UNITS/gcbot.service"
FIRST_TIMER=0
[ -f "$UNITS/gcbot-update.timer" ] || FIRST_TIMER=1
FIRST_PATH=0
[ -f "$UNITS/gcbot-update.path" ] || FIRST_PATH=1
install -m 644 "$APP/deploy/gcbot-update.service" "$UNITS/gcbot-update.service"
install -m 644 "$APP/deploy/gcbot-update.timer" "$UNITS/gcbot-update.timer"
install -m 644 "$APP/deploy/gcbot-update.path" "$UNITS/gcbot-update.path"
systemctl daemon-reload
# Turn these on the first time only, so `systemctl disable …` sticks.
if [ "$FIRST_TIMER" -eq 1 ]; then
  systemctl enable --now gcbot-update.timer
  echo "Hourly auto-updates are on (gcbot-update.timer)"
fi
if [ "$FIRST_PATH" -eq 1 ]; then
  systemctl enable --now gcbot-update.path
  echo "/update from the staging chat is on (gcbot-update.path)"
fi

# Stop the bot before touching score files: it saves its in-memory copy when it shuts down.
systemctl stop gcbot

# Seed staging with prod: the test group starts every deploy with a copy of the real GC's
# scores, names and activity. Anything posted only in the test group is replaced (the
# pre-update backup above keeps the old copy).
if [ "$SEED_STAGING" -eq 1 ] && [ -f "$DATA/scores-main.json" ]; then
  cp "$DATA/scores-main.json" "$DATA/scores-test.json"
  chown gcbot:gcbot "$DATA/scores-test.json"
  chmod 600 "$DATA/scores-test.json"
  echo "Seeded staging (scores-test.json) from prod (scores-main.json)"
fi

systemctl start gcbot
sleep 10
systemctl is-active --quiet gcbot || rollback "the bot didn't start"
echo "✓ Updated to ${NEW:0:7}"
rm -f "$FAILED"

notify "✓ Updated to ${NEW:0:7}
$CHANGES"
