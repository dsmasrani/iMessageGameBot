from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from gcbot.bot import Bot, Inbound
from gcbot.config import Config
from gcbot.poller import Poller
from gcbot.store import Store


class FakeSendblue:
    def __init__(self, messages):
        self.messages = sorted(messages, key=lambda m: m.sent_at, reverse=True)  # newest first
        self.sent = []
        self.calls = 0

    def recent(self, limit=50, offset=0):
        self.calls += 1
        page = self.messages[offset : offset + limit]
        return page, offset + limit < len(self.messages)

    def send_group(self, group_id, content, reply_to=None):
        self.sent.append((group_id, content))
        self.reply_to = getattr(self, "reply_to", []) + [reply_to]


def make(tmp_path, messages):
    ny = ZoneInfo("America/New_York")
    bot = Bot(ny)
    bot.add_group("main", "g-main", Store(tmp_path / "m.json"))
    bot.add_group("test", "g-test", Store(tmp_path / "t.json"))
    sb = FakeSendblue(messages)
    return Poller(Config(tz=ny), bot, sb), sb


def msg(i, group, text, minutes_ago):
    sent = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    return Inbound(f"h{i}", group, "+15555550101", text, sent)


def test_replies_go_to_the_right_group_in_order(tmp_path):
    p, sb = make(tmp_path, [
        msg(1, "g-main", "/ping", 1),
        msg(2, "g-test", "/games", 0.5),
        msg(3, "other", "/ping", 0.2),  # a group we don't watch
        msg(4, "", "/ping", 0.1),  # a direct message to the bot
    ])
    p.tick()
    assert [g for g, _ in sb.sent] == ["g-main", "g-test"]
    p.tick()  # nothing new: no duplicate replies
    assert len(sb.sent) == 2


def test_pages_back_until_past_high_water(tmp_path):
    many = [msg(i, "g-main", "chatter", 120 - i * 0.5) for i in range(120)]
    p, sb = make(tmp_path, many)
    p.tick()
    assert len(p.bot.chats["g-main"].store.data["seen"]) == 120
    sb.calls = 0
    p.tick()
    assert sb.calls == 1  # second poll stops after one page


def test_interval_and_backoff(tmp_path):
    p, _ = make(tmp_path, [])
    assert p.interval() in (p.cfg.poll_active, p.cfg.poll_night)
    err = SimpleNamespace(response=SimpleNamespace(headers={"retry-after": "90"}))
    assert p.backoff(err) == 90
    assert p.backoff(RuntimeError()) == 10
    assert p.backoff(RuntimeError()) == 20
    for _ in range(5):
        d = p.backoff(RuntimeError())
    assert d == 60


def test_night_mode_follows_pacific_time(tmp_path):
    p, _ = make(tmp_path, [])
    pt = ZoneInfo("America/Los_Angeles")
    assert p.is_night(datetime(2026, 12, 15, 1, 0, tzinfo=pt))
    assert p.is_night(datetime(2026, 12, 15, 6, 59, tzinfo=pt))
    assert not p.is_night(datetime(2026, 12, 15, 7, 0, tzinfo=pt))
    # 2:30 am New York is 11:30 pm Pacific: not night yet
    assert not p.is_night(datetime(2026, 12, 15, 2, 30, tzinfo=ZoneInfo("America/New_York")))


def test_leaderboard_reply_stays_structured_until_transport(tmp_path):
    from gcbot.render import LeaderboardReply

    p, sb = make(tmp_path, [msg(1, "g-test", "/daily", 0.1)])
    p.tick()
    assert len(sb.sent) == 1
    group, reply = sb.sent[0]
    assert group == "g-test" and isinstance(reply, LeaderboardReply)


def test_dry_run_does_not_send_formatted_text(tmp_path, caplog):
    p, sb = make(tmp_path, [msg(1, "g-main", "/daily", 0.1)])
    p.dry_run = True
    with caplog.at_level("INFO"):
        p.tick()
    assert sb.sent == []
    assert "[dry-run] would send" in caplog.text and "No scores yet." in caplog.text


def test_command_replies_are_inline_replies(tmp_path):
    p, sb = make(tmp_path, [msg(1, "g-main", "/ping", 1)])
    p.tick()
    assert sb.reply_to == ["h1"]


def test_rejected_inline_reply_falls_back_to_a_normal_message():
    import httpx
    import sendblue_api

    from gcbot.render import LeaderboardReply
    from gcbot.sendblue_client import Sendblue

    calls = []

    class Groups:
        def send_message(self, **kw):
            calls.append(kw)
            if "reply_to" in kw.get("extra_body", {}):
                req = httpx.Request("POST", "https://api.sendblue.com/api/send-group-message")
                raise sendblue_api.BadRequestError(
                    "inline replies unsupported", response=httpx.Response(400, request=req), body=None
                )

    sb = Sendblue.__new__(Sendblue)
    sb.from_number = "+15555550100"
    sb.client = SimpleNamespace(groups=Groups())
    styled = LeaderboardReply("hi", [{"start": 0, "length": 2, "styles": ["bold"]}])
    sb.send_group("g-main", styled, reply_to="h1")
    assert calls[0]["extra_body"]["reply_to"] == {"message_handle": "h1"}
    assert calls[1]["extra_body"] == {"text_formatting": styled.text_formatting}  # styles kept, no reply_to
    calls.clear()
    sb.send_group("g-main", "plain")  # no reply_to, no styles: no extra_body at all
    assert calls == [{"content": "plain", "from_number": "+15555550100", "group_id": "g-main"}]
