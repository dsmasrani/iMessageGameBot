# iMessageGameBot

This is a repository for an iMessageGameBot I have created for the Daily Wins GC.

The bot watches the group chat through [Sendblue](https://docs.sendblue.com/api/) and picks out share texts from seven daily games. It ignores everything else, keeps a separate leaderboard for each game, and answers a few slash commands. It runs headless on a Raspberry Pi as a systemd service.

| Game | Score | Best |
|---|---|---|
| Wordle | guesses used / guesses allowed (6 a game). A fail counts as 7. | lower |
| Geodle | guesses used / guesses allowed (7 a game). A fail counts as 8. | lower |
| Plain (jetish.com) | metres | higher |
| Krillion | score, max 700 a day | higher |
| Erstwhile | % return | higher |
| MapTap | final score, max 1,000 a day | higher |
| Perceptle | overall score, max 100 a day | higher |

## How it works

- **Polling:** the bot polls Sendblue every 5 s while the chat is active, every 30 s after 10 quiet minutes, and every 60 s from 1 to 7 am Pacific (puzzle days still follow New York time). On a rate-limit or server error it backs off.
- **Recognising shares:** each share is matched on its header line ("Wordle 2,005 5/6", "Plain #58", "geodle.me 1680 7/7"…), so it doesn't matter whether the link arrives in the same text or a separate one. Tapbacks that quote a share are ignored.
- **Which day a score counts for:** the puzzle number sets the day (MapTap has none, so the date in its share is used, with the year taken as the nearest one). All seven games reset at midnight New York time. Today's and yesterday's puzzles count, older ones are skipped, and each person's first submission for a puzzle wins.
- **Storage:** each group has its own JSON file (`scores-main.json`, `scores-test.json`). Files are written atomically, with daily backups kept for 14 days.
- **Replies:** the bot replies only to commands. It stays silent on scores.
- **Leaderboards:** each game has its own board. Ties share a place (🥇 🥇 🥉), and places after 3rd use number emoji (4️⃣ 5️⃣ …). Today's and yesterday's boards show each result as shared.
- **Multi-day boards** (this week, last week, 30 days, all time, `7d`…) rank by **average per game** and show it with the number of days played: Wordle `3.4/6 · 5 played`, MapTap `912 · 6 played`. Missing a day doesn't sink you, but one or two great days and then stopping doesn't win either: to rank normally you must have played that game on **70% of the board's days so far**, rounded. That's 1 on Monday and Tuesday, 2 on Wednesday, 3 on Thursday, 4 on Friday and Saturday, and 5 on Sunday; 5 for last week or `7d`; 21 for 30 days. Days count from the board's start, or from the first day anyone posted that game if that's later (so all time needs 70% of the days since the game was added). Anyone under the gate keeps a numbered place but ranks below everyone who cleared it, and their row ends in ⏳. Within each group, equal averages share a place and more days played breaks the tie.

## Commands

| Command | Reply |
|---|---|
| `/leaderboard` (or `/lb`) | today and this week (Monday–Sunday; resets Monday at midnight New York time) |
| `/leaderboard 24` (`24h`, `yesterday`) | yesterday |
| `/leaderboard lastweek` | last Monday–Sunday |
| `/leaderboard 7d` · `30d` · `2w` · `all` | rolling windows |
| `/leaderboard wordle` (or `wordle 7d`) | one game only: today and this week, or any window |
| `/daily` | today's leaderboard only |
| `/weekly` | this week's leaderboard only (Monday–Sunday) |
| `/yesterday` | yesterday's leaderboard |
| `/lastweek` | last Monday–Sunday's leaderboard |
| `/monthly` | rolling last 30 days, including today |
| `/alltime` | all-time leaderboard |
| `/register Name (555)123-4567` | names a number (any common format) |
| `/register Name name@icloud.com` | names someone who uses an iMessage email; the label the board shows for them (e.g. `2someone`) works too |
| `/register Name` | names yourself |
| `/inactive` | everyone in the chat, most recently active first, with time since their last message ("5h", "3d", "2w 1d"). People join the list from the first message the bot sees after the update; `+` means they haven't posted since. |
| `/games` | the games, with links |
| `/clanker "What's 9 + 10"` | asks the bot a question. For now it always answers `21`; it will become a real AI answer later. |
| `/ping` | `Pong 🦐` (a random emoji) |
| `/help` | the command list |

Each leaderboard shortcut accepts an optional game, e.g. `/daily wordle`, `/weekly maptap`, or `/monthly plain`. Without a game, it shows all games with scores in that period. Days and weeks follow New York time; `/monthly` is a rolling 30-day window, not a calendar month.

## Configuration: `.env`

Copy `.env.example` to `.env` and fill it in. The real `.env` is git-ignored.

| Variable | |
|---|---|
| `SENDBLUE_API_API_KEY`, `SENDBLUE_API_API_SECRET` | from the Sendblue dashboard |
| `SENDBLUE_FROM_NUMBER` | the bot's Sendblue number, `+1XXXXXXXXXX` |
| `GCBOT_GROUP_ID` | the real group chat |
| `GCBOT_TEST_GROUP_ID` | optional test group, with its own score file |
| `GCBOT_TZ` | the puzzle-day clock, default New York |
| `GCBOT_NIGHT_TZ`, `GCBOT_NIGHT_START`, `GCBOT_NIGHT_END` | slow night polling window, default 1–7 am Pacific |
| `GCBOT_POLL_*`, `GCBOT_CATCHUP_HOURS`, `GCBOT_DATA_DIR`, `GCBOT_LOG_LEVEL` | optional, see `.env.example` |

## Raspberry Pi setup (one time)

```bash
git clone https://github.com/dsmasrani/iMessageGameBot.git
sudo iMessageGameBot/deploy/install.sh   # also turns on hourly auto-updates
sudo nano /opt/gcbot/.env          # keys, number, group ids
sudo systemctl start gcbot
journalctl -u gcbot -f             # watch it run
```

The bot lives in `/opt/gcbot`, runs as the `gcbot` user, and keeps its scores in `/var/lib/gcbot`. systemd restarts it if it crashes or hangs, and starts it on boot.

The installer clones over HTTPS without credentials, so the GitHub repo must be public (or give the Pi a read-only deploy key).

## Updating

The Pi updates itself. Every hour `gcbot-update.timer` runs `deploy/update.sh`, which does nothing unless `main` has new commits. When it does, the script backs up the score files, pulls `main`, reinstalls dependencies, runs the tests and restarts the bot. If the tests fail or the bot doesn't come back up, it rolls back by itself. After a successful update it posts `✓ Updated to <commit>` in the test group, followed by one line per new commit (merge commits left out, at most 10). Manual runs post the same message. Every deploy also seeds staging: `scores-main.json` is copied over `scores-test.json`, so the test group starts with the real GC's scores, names and activity (anything posted only in the test group is replaced; the pre-update backup keeps the old copy). Set `SEED_STAGING=0` at the top of `deploy/update.sh` to turn this off. If the update rolls back, the script posts `✗ Update to <new> failed (<reason>), rolled back to <old>` with the same commit lines, and the hourly check won't retry that commit; push a fix, or run the script by hand to retry it.

To update right away instead of waiting for the hour, send `/update` in the **test group**. The bot replies `🔄 Checking for updates…`, then the script posts `✓ Updated to <commit>` with the commit lines, or `Up to Date` if there's nothing new. It's not listed in `/help`, and in the main chat it's ignored. (The bot can't run the script itself, so it drops a request file in its data folder; `gcbot-update.path` sees it and starts the update.)

Or run it on the Pi:

```bash
sudo /opt/gcbot/deploy/update.sh
```

```bash
systemctl list-timers gcbot-update.timer     # when the next check runs
journalctl -u gcbot-update -n 30             # what the last checks did
sudo systemctl disable --now gcbot-update.timer   # turn hourly updates off
```

A Pi installed before auto-updates existed needs the timer installed once by hand:

```bash
sudo install -m 644 /opt/gcbot/deploy/gcbot-update.service /opt/gcbot/deploy/gcbot-update.timer /opt/gcbot/deploy/gcbot-update.path /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now gcbot-update.timer gcbot-update.path
```

## Local development

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[test]"
.venv/bin/python -m pytest              # tests, built from real share texts
.venv/bin/python -m gcbot repl          # fake group chat in the terminal, no Sendblue needed
.venv/bin/python -m gcbot today         # today's puzzle number per game
.venv/bin/python -m gcbot discover      # list the group ids your Sendblue line can see
.venv/bin/python -m gcbot say --group test "hello"   # check sending works
.venv/bin/python -m gcbot run --dry-run              # poll for real, log replies instead of sending
```

If the repo lives in an iCloud-synced folder (like `~/Documents`), macOS can offload the virtualenv's files and make Python hang on import. Keep the virtualenv in a folder named `.venv.nosync` and point `.venv` at it: `python3 -m venv .venv.nosync && ln -s .venv.nosync .venv`.

To add a new game, run the `/add-game` skill in Claude Code: it asks how the game is scored, writes the parser and tests, and the game shows up in `/games` and on the leaderboard.

If a game's puzzle numbering ever drifts, add an override to that group's score file, for example `"anchors": {"plain": [60, "2026-12-16"]}`. Each entry is a puzzle number and the New York date it ran.
