import itertools
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from gcbot.bot import Bot, Inbound
from gcbot.commands import normalize_phone
from gcbot.scoring import parse_window
from gcbot.store import Store

NY = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 15, 9, 30, tzinfo=NY)  # Wordle 2005, Geodle 1680, Plain 59 day

ALEX, PRIYA, SAM = "+15555550101", "+15555550102", "+15555550103"
_ids = itertools.count()


@pytest.fixture
def bot(tmp_path):
    clock = {"now": NOW}
    b = Bot(NY, clock=lambda: clock["now"])
    b.add_group("main", "g-main", Store(tmp_path / "scores-main.json"))
    b.add_group("test", "g-test", Store(tmp_path / "scores-test.json"))
    b.clock = clock
    return b


def say(bot, sender, text, group="g-main", ago=timedelta(seconds=5)):
    msg = Inbound(f"h{next(_ids)}", group, sender, text, bot.now() - ago)
    reply = bot.handle(msg)
    bot.flush()
    return str(reply) if reply is not None else None


def wordle(n, guesses):
    return f"Wordle {n:,} {guesses}/6\n\n🟩🟩🟩🟩🟩"


def test_ignores_junk_and_unknown_commands(bot):
    assert say(bot, ALEX, "lol") is None
    assert say(bot, ALEX, "/dance") is None
    assert say(bot, ALEX, "https://jetish.com/c/FUQRW5") is None
    assert bot.chats["g-main"].store.data["scores"] == {}


def test_clanker_placeholder(bot):
    assert say(bot, ALEX, '/clanker "What\'s 9 + 10"') == "21"
    assert say(bot, ALEX, "/Clanker what's the capital of France?") == "21"
    assert say(bot, ALEX, "/clanker").startswith("Ask me something")


def test_ping_and_games(bot):
    assert say(bot, ALEX, "/ping").startswith("Pong ")
    games = say(bot, ALEX, "/GAMES")
    assert "https://geodle.me" in games and "https://www.nytimes.com/games/wordle" in games


def test_first_submission_wins(bot):
    say(bot, ALEX, wordle(2005, 3))
    say(bot, ALEX, wordle(2005, 1))  # trying again doesn't overwrite
    s = list(bot.chats["g-main"].store.scores())
    assert len(s) == 1 and s[0]["result"]["value"] == 3


def test_same_message_handle_processed_once(bot):
    msg = Inbound("dup", "g-main", ALEX, "/ping", NOW)
    assert bot.handle(msg) is not None
    assert bot.handle(msg) is None


def test_old_puzzles_skipped_yesterday_kept(bot):
    say(bot, ALEX, wordle(2003, 4))  # two days ago: skipped
    say(bot, ALEX, wordle(2004, 4))  # yesterday (archive / late post): counted
    days = sorted(s["day"] for s in bot.chats["g-main"].store.scores())
    assert days == ["2026-12-14"]


def test_late_night_post_counts_for_puzzle_day(bot):
    bot.clock["now"] = datetime(2026, 12, 16, 0, 20, tzinfo=NY)
    say(bot, ALEX, wordle(2005, 4))
    assert next(iter(bot.chats["g-main"].store.scores()))["day"] == "2026-12-15"


def test_old_commands_not_answered(bot):
    assert say(bot, ALEX, "/ping", ago=timedelta(minutes=10)) is None


def test_test_group_has_its_own_file(bot, tmp_path):
    say(bot, ALEX, wordle(2005, 3), group="g-test")
    assert bot.chats["g-main"].store.data["scores"] == {}
    data = json.loads((tmp_path / "scores-test.json").read_text())
    assert len(data["scores"]) == 1
    assert say(bot, ALEX, "/ping", group="g-other") is None  # unknown groups ignored


def test_leaderboard_today_and_week(bot):
    say(bot, ALEX, "/register Alex")
    say(bot, PRIYA, f"/register Priya {PRIYA[2:]}")
    say(bot, ALEX, wordle(2004, 5))  # yesterday
    say(bot, PRIYA, wordle(2004, 3))
    say(bot, ALEX, wordle(2005, 2))  # today
    say(bot, PRIYA, wordle(2005, 4))
    say(bot, SAM, "Wordle 2,005 X/6\n\n⬛⬛⬛⬛⬛")
    say(bot, ALEX, "Plain #59 ✈️ 4,000 m\n🎯")
    say(bot, PRIYA, "Plain #59 ✈️ 5,500 m\n🎯")

    out = say(bot, SAM, "/leaderboard")
    today, week = out.split("\n\n\n")
    assert today.startswith("━━ TODAY ━━\nTue Dec 15")
    assert "1. Alex — 2/6\n2. Priya — 4/6\n3. ••• 0103 — X/6" in today
    assert "1. Priya — 5,500 m\n2. Alex — 4,000 m" in today
    assert week.startswith("━━ THIS WEEK ━━\nDec 14–20")
    # Alex and Priya tie at 7/12 over 2 games: both are 1st (Alex posted first, so listed first),
    # and the next place is 3rd
    assert "1. Alex — 7/12 · 2 played\n1. Priya — 7/12 · 2 played\n3. ••• 0103 — 7/6 · 1 played" in week


def test_ties_share_a_place():
    from gcbot.games import BY_ID
    from gcbot.render import ranks
    from gcbot.scoring import Row

    wordle = BY_ID["wordle"]
    # (guesses, allowed, games): the week board from the chat, plus a 6th row
    rows = [Row(f"p{i}", f"p{i}", v, a, g, f"t{i}") for i, (v, a, g) in
            enumerate([(4, 6, 1), (4, 6, 1), (10, 12, 2), (10, 12, 2), (5, 6, 1), (6, 6, 1)])]
    rows.sort(key=lambda r: r.sort_key(wordle))
    assert ranks(wordle, rows) == [1, 1, 3, 3, 5, 6]
    # Same ratio but more games still ranks higher, so it isn't a tie
    assert ranks(wordle, [Row("a", "a", 8, 12, 2, "t1"), Row("b", "b", 4, 6, 1, "t0")]) == [1, 2]


def test_leaderboard_yesterday_and_single_game(bot):
    say(bot, ALEX, wordle(2004, 5))
    say(bot, ALEX, wordle(2005, 2))
    y = say(bot, ALEX, "/leaderboard 24")
    assert y.startswith("DAILY WINS\nYesterday · Mon Dec 14") and "••• 0101 — 5/6" in y
    assert "Yesterday" in say(bot, ALEX, "/lb 24h")
    only = say(bot, ALEX, "/leaderboard wordle 7d")
    assert "Wordle" in only and "Plain" not in only
    assert say(bot, ALEX, "/leaderboard banana").startswith("Try /leaderboard")


def test_empty_leaderboard(bot):
    assert "No scores yet." in say(bot, ALEX, "/leaderboard")


@pytest.mark.parametrize("shortcut,label,total", [
    ("daily", "Today · Tue Dec 15", "5/6"),
    ("weekly", "This week · Dec 14–20", "9/12 · 2 played"),
    ("yesterday", "Yesterday · Mon Dec 14", "4/6"),
    ("lastweek", "Last week · Dec 7–13", "3/6 · 1 played"),
    ("monthly", "Last 30 days · Nov 16–Dec 15", "14/24 · 4 played"),
    ("alltime", "All time", "15/30 · 5 played"),
])
def test_leaderboard_shortcuts(bot, shortcut, label, total):
    label = "DAILY WINS\n" + label
    empty = say(bot, ALEX, f"/{shortcut}")
    assert empty == f"{label}\n\nNo scores yet."
    say(bot, ALEX, "/register Alex")
    for offset, guesses in [(-30, 1), (-29, 2), (-2, 3), (-1, 4), (0, 5)]:
        bot.clock["now"] = NOW + timedelta(days=offset)
        say(bot, ALEX, wordle(2005 + offset, guesses))
        say(bot, ALEX, f"Plain #{59 + offset} ✈️ 4,000 m\n🎯")
    out = say(bot, ALEX, f"/{shortcut}")
    assert out.startswith(f"{label}\n")
    assert out.count(label) == 1
    assert f"Alex — {total}" in out
    assert "Wordle" in out and "Plain" in out
    filtered = say(bot, ALEX, f"  /{shortcut.upper()}   WoRdLe  ")
    assert filtered.startswith(f"{label}\n")
    assert f"Alex — {total}" in filtered
    assert "Wordle" in filtered and "Plain" not in filtered


@pytest.mark.parametrize("shortcut", ["daily", "weekly", "yesterday", "lastweek", "monthly", "alltime"])
def test_leaderboard_shortcut_invalid_args(bot, shortcut):
    for args in ("banana", "7d", "wordle 7d"):
        assert say(bot, ALEX, f"/{shortcut} {args}") == (
            f"Usage: /{shortcut} [game]. See /games for supported games."
        )


def test_leaderboard_shortcuts_reset_at_new_york_midnight(bot):
    # It is already Monday in UTC, but still Sunday in New York.
    bot.clock["now"] = datetime(2026, 12, 21, 4, 59, tzinfo=ZoneInfo("UTC"))
    say(bot, ALEX, wordle(2010, 3))
    daily = say(bot, ALEX, "/daily")
    weekly = say(bot, ALEX, "/weekly")
    assert "Today · Sun Dec 20" in daily and "0101 — 3/6" in daily
    assert "This week · Dec 14–20" in weekly and "0101 — 3/6 · 1 played" in weekly

    bot.clock["now"] += timedelta(minutes=1)
    assert say(bot, ALEX, "/daily") == "DAILY WINS\nToday · Mon Dec 21\n\nNo scores yet."
    assert say(bot, ALEX, "/weekly") == "DAILY WINS\nThis week · Dec 21–27\n\nNo scores yet."
    assert "0101 — 3/6" in say(bot, ALEX, "/yesterday")
    assert "0101 — 3/6 · 1 played" in say(bot, ALEX, "/lastweek")
    say(bot, ALEX, wordle(2011, 2))
    assert "0101 — 2/6" in say(bot, ALEX, "/daily")
    assert "0101 — 2/6 · 1 played" in say(bot, ALEX, "/weekly")


def test_leaderboard_shortcut_game_alias_and_group_isolation(bot):
    say(bot, ALEX, "Plain #59 ✈️ 4,000 m\n🎯")
    assert say(bot, ALEX, "/daily jetish") == say(bot, ALEX, "/leaderboard plain today")
    assert "No scores yet." in say(bot, ALEX, "/daily", group="g-test")
    combined = say(bot, ALEX, "/leaderboard")
    assert say(bot, ALEX, "/lb") == say(bot, ALEX, "/board") == combined


def test_help_lists_leaderboard_shortcuts(bot):
    help_text = say(bot, ALEX, "/help")
    for shortcut in ("daily", "weekly", "yesterday", "lastweek", "monthly", "alltime"):
        assert f"/{shortcut}" in help_text
    assert "today + this week" in help_text
    assert "last 30 days" in help_text
    assert "/daily wordle" in help_text
    assert "New York" in help_text


def test_help_is_styled_like_the_leaderboard(bot):
    from gcbot.render import LeaderboardReply, utf16_length

    reply = bot.handle(Inbound(f"h{next(_ids)}", "g-main", ALEX, "/help", bot.now()))
    assert isinstance(reply, LeaderboardReply)
    text = reply.content
    assert text.startswith("DAILY WINS BOT\n")
    for section in ("━━ LEADERBOARDS ━━", "━━ NAMES ━━", "━━ MORE ━━"):
        assert section in text
    # Every styled range lands on real text, measured in UTF-16 like Sendblue does.
    total = utf16_length(text)
    styled = []
    for f in reply.text_formatting:
        assert 0 <= f["start"] and f["start"] + f["length"] <= total
        styled.append((f["styles"][0], text.encode("utf-16-le")[2 * f["start"]: 2 * (f["start"] + f["length"])].decode("utf-16-le")))
    assert ("bold", "/leaderboard") in styled and ("bold", "/register Name") in styled
    assert ("italic", "Add a game to any of these: /daily wordle") in styled
    # Every command in the bot shows up in /help
    for command in ("/leaderboard", "/register", "/inactive", "/games", "/clanker", "/ping"):
        assert command in text
    assert say(bot, ALEX, "/help --text") == text


@pytest.mark.parametrize(
    "args,who,name",
    [
        ("Alex (555)555-0199", "+15555550199", "Alex"),
        ("(555) 555-0199 Alex", "+15555550199", "Alex"),
        ("Alex 5555550199", "+15555550199", "Alex"),
        ("Alex 555-555-0199", "+15555550199", "Alex"),
        ("Mary Jane +1 555 555 0199", "+15555550199", "Mary Jane"),
        ("Dev", ALEX, "Dev"),
    ],
)
def test_register_formats(bot, args, who, name):
    reply = say(bot, ALEX, f"/register {args}")
    assert reply.startswith("✅")
    assert bot.chats["g-main"].store.data["users"][who]["name"] == name


def test_register_needs_a_name(bot):
    assert say(bot, ALEX, "/register (555)555-0199").startswith("Usage")


def test_normalize_phone():
    assert normalize_phone("(555)123-4567") == "+15551234567"
    assert normalize_phone("15551234567") == "+15551234567"
    assert normalize_phone("12345") is None


def test_windows():
    t = NOW.date()
    assert parse_window("7d", t).start.isoformat() == "2026-12-09"
    assert parse_window("1w", t).start.isoformat() == "2026-12-09"
    # Calendar weeks run Monday–Sunday (NOW is Tue Dec 15)
    wk = parse_window("week", t)
    assert (wk.start.isoformat(), wk.end.isoformat(), wk.label) == ("2026-12-14", "2026-12-20", "This week · Dec 14–20")
    lw = parse_window("lastweek", t)
    assert (lw.start.isoformat(), lw.end.isoformat()) == ("2026-12-07", "2026-12-13")
    sun = parse_window("week", date(2026, 12, 20))
    mon = parse_window("week", date(2026, 12, 21))
    assert sun.start.isoformat() == "2026-12-14" and mon.start.isoformat() == "2026-12-21"
    assert parse_window("30d", t).start.isoformat() == "2026-11-16"
    assert parse_window("all", t).label == "All time"
    assert parse_window("bogus", t) is None


def test_store_survives_reload_and_corruption(tmp_path):
    p = tmp_path / "scores-main.json"
    s = Store(p)
    s.set_name(ALEX, "Alex", NOW)
    s.save()
    assert Store(p).name_for(ALEX) == "Alex"
    p.write_text("{not json")  # simulate a corrupted file
    assert Store(p).name_for(ALEX) == "Alex"  # restored from today's backup


EMAIL_USER = "2someone@example.com"


def test_register_email_user_by_label(bot):
    # An iMessage-email user posts a score; the board shows them as "2someone".
    say(bot, EMAIL_USER, wordle(2005, 3))
    assert "2someone — 3/6" in say(bot, ALEX, "/leaderboard")
    reply = say(bot, ALEX, "/register 2someone Varenya")
    assert reply == f"✅ {EMAIL_USER} is now Varenya"
    users = bot.chats["g-main"].store.data["users"]
    assert users[EMAIL_USER]["name"] == "Varenya" and ALEX not in users
    assert "Varenya — 3/6" in say(bot, ALEX, "/leaderboard")


@pytest.mark.parametrize("args", ["Varenya 2someone@example.com", "2Someone@Example.com Varenya"])
def test_register_by_email(bot, args):
    say(bot, EMAIL_USER, wordle(2005, 3))
    say(bot, ALEX, f"/register {args}")
    assert bot.chats["g-main"].store.data["users"][EMAIL_USER]["name"] == "Varenya"


def test_register_email_before_they_post(bot):
    say(bot, ALEX, "/register Sam sam@icloud.com")
    assert bot.chats["g-main"].store.data["users"]["sam@icloud.com"]["name"] == "Sam"


def test_sum_low_kind_ranks_lowest_first():
    from gcbot.games.base import Game
    from gcbot.scoring import Row

    g = Game()
    g.kind = "sum_low"
    fast = Row("a", "A", 30, 0, 1, "1")
    slow = Row("b", "B", 90, 0, 1, "0")
    assert sorted([slow, fast], key=lambda r: r.sort_key(g))[0] is fast


def test_inactive_tracks_members_and_last_message(bot):
    members = (ALEX, PRIYA, SAM)
    bot.chats["g-main"].store.set_name(ALEX, "Alex", NOW)  # registered names are shown
    # The first message the bot sees lists everyone in the chat: Sam's clock starts here.
    bot.handle(Inbound("m1", "g-main", PRIYA, "morning", NOW - timedelta(days=9), participants=members))
    bot.handle(Inbound("m2", "g-main", ALEX, wordle(2005, 3), NOW - timedelta(hours=5), participants=members))
    # Catch-up can deliver an older message after a newer one; it mustn't rewind the clock.
    bot.handle(Inbound("m3", "g-main", ALEX, "late", NOW - timedelta(days=2), participants=members))
    bot.handle(Inbound("r1", "g-main", PRIYA, "Loved “hi”", NOW, is_reaction=True, participants=members))
    bot.flush()

    out = say(bot, PRIYA, "/inactive", ago=timedelta(0))
    assert out == (
        "😴 Time since last message\n"
        "••• 0102: now\n"
        "Alex: 5h\n"
        "••• 0103: 1w 2d+\n"
        "+ no message since the bot started tracking"
    )
    # Tracking is per group and saved with its scores
    assert set(json.loads(bot.chats["g-main"].store.path.read_text())["activity"]) == set(members)
    assert bot.chats["g-test"].store.activity() == {}


def test_fmt_ago():
    from gcbot.commands import fmt_ago

    assert [fmt_ago(timedelta(**kw)) for kw in (
        {"seconds": 20}, {"minutes": 45}, {"hours": 23}, {"days": 6}, {"days": 7}, {"days": 17},
    )] == ["now", "45m", "23h", "6d", "1w", "2w 3d"]


def test_update_only_works_in_the_staging_chat(bot, tmp_path):
    request = tmp_path / "update-requested"
    assert say(bot, ALEX, "/update") is None  # main chat: silent, nothing requested
    assert not request.exists()
    assert say(bot, ALEX, "/update", group="g-test") == "🔄 Checking for updates…"
    assert request.read_text().startswith(ALEX)
    assert "/update" not in say(bot, ALEX, "/help")  # hidden from help
    assert say(bot, ALEX, "/update", group="g-test", ago=timedelta(minutes=10)) is None  # stale


def test_seeding_staging_keeps_its_handled_messages(tmp_path):
    from gcbot.store import seed_from

    main, test = Store(tmp_path / "scores-main.json"), Store(tmp_path / "scores-test.json")
    main.set_name(ALEX, "Alex", NOW)
    main.mark_seen("main-msg")
    main.save()
    test.set_name(SAM, "Sam", NOW)
    test.mark_seen("update-cmd")  # the /update that started the deploy
    test.save()
    assert seed_from(main.path, test.path)
    seeded = Store(test.path)
    assert seeded.name_for(ALEX) == "Alex" and SAM not in seeded.data["users"]  # prod data
    assert seeded.seen("update-cmd") and not seeded.seen("main-msg")  # staging's own history
    assert not seed_from(tmp_path / "missing.json", test.path)
