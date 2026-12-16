"""CLI: python -m gcbot {run,discover,repl,parse,say,today}"""
from __future__ import annotations

import argparse
import logging
import sys
import uuid
from datetime import datetime

from .bot import Bot, Inbound
from .config import load_config
from .games import GAMES, parse_share
from .store import Store


def build_bot(cfg) -> Bot:
    bot = Bot(cfg.tz)
    if not cfg.groups:
        raise SystemExit("Set GCBOT_GROUP_ID (and optionally GCBOT_TEST_GROUP_ID) in .env")
    for name, gid in cfg.groups.items():
        bot.add_group(name, gid, Store(cfg.data_file(name)))
    return bot


def cmd_run(cfg, args) -> None:
    from .poller import Poller
    from .sendblue_client import Sendblue

    Poller(cfg, build_bot(cfg), Sendblue(cfg), dry_run=args.dry_run).run()


def cmd_discover(cfg, args) -> None:
    from .sendblue_client import Sendblue

    rows = Sendblue(cfg).raw_recent(limit=args.limit)
    groups: dict[str, dict] = {}
    for d in rows:
        gid = d.group_id or "(direct message)"
        g = groups.setdefault(gid, {"name": d.group_display_name, "people": set(), "count": 0, "last": ""})
        g["count"] += 1
        if d.participants:
            g["people"].update(d.participants)
        if not g["last"]:
            g["last"] = (d.content or "").replace("\n", " ")[:60]
    if not groups:
        print("No recent inbound messages. Send something in the group chat and try again.")
    for gid, g in groups.items():
        configured = [n for n, v in cfg.groups.items() if v == gid]
        print(f"\n{gid}" + (f"   ← configured as '{configured[0]}'" if configured else ""))
        if g["name"]:
            print(f"  name:   {g['name']}")
        print(f"  people: {len(g['people'])}   recent messages: {g['count']}")
        print(f"  latest: {g['last']}")


def cmd_repl(cfg, args) -> None:
    """A fake group chat in the terminal. Paste a message, then a line with just '.' to send."""
    path = args.store or cfg.data_dir / "scores-repl.json"
    bot = Bot(cfg.tz)
    bot.add_group("repl", "repl", Store(path))
    sender = args.sender
    print(f"Fake chat as {sender} (store: {path}). End each message with a line '.', Ctrl-D to quit.")
    print("Type ':as +15555550102' to switch sender.")
    buf: list[str] = []
    for line in sys.stdin:
        line = line.rstrip("\n")
        if line.startswith(":as "):
            sender = line[4:].strip()
            print(f"(now {sender})")
            continue
        if line.strip() != ".":
            buf.append(line)
            continue
        text, buf = "\n".join(buf), []
        msg = Inbound(uuid.uuid4().hex, "repl", sender, text, bot.now())
        reply = bot.handle(msg)
        bot.flush()
        r = parse_share(text)
        if reply:
            print(f"\n🤖 {reply}\n")
        elif r:
            print(f"(counted unless duplicate or out of window: {r.game} #{r.puzzle} {r.display})")
        else:
            print("(ignored)")


def cmd_parse(cfg, args) -> None:
    text = sys.stdin.read()
    r = parse_share(text)
    if r is None:
        print("Ignored: no game share found.")
        return
    game = next(g for g in GAMES if g.id == r.game)
    print(f"{game.name} #{r.puzzle}: {r.display}  (adds {r.value}; puzzle day {game.day_for(r.puzzle)})")


def cmd_say(cfg, args) -> None:
    from .sendblue_client import Sendblue

    gid = cfg.groups.get(args.group)
    if not gid:
        raise SystemExit(f"No group named '{args.group}' in .env")
    Sendblue(cfg).send_group(gid, args.text)
    print("Sent.")


def cmd_today(cfg, args) -> None:
    today = datetime.now(cfg.tz).date()
    print(f"Today in {cfg.tz.key}: {today}")
    for g in GAMES:
        print(f"  {g.name:<10} #{g.puzzle_for(today)}")


def cmd_seed_staging(cfg, args) -> None:
    from .store import seed_from

    if seed_from(cfg.data_file("main"), cfg.data_file("test")):
        print("Seeded staging (scores-test.json) from prod (scores-main.json)")
    else:
        print("No prod scores to seed from")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="gcbot", description="Daily games scoreboard bot")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="poll Sendblue and run the bot")
    r.add_argument("--dry-run", action="store_true", help="log replies instead of sending them")
    d = sub.add_parser("discover", help="list recent group ids seen by your Sendblue line")
    d.add_argument("--limit", type=int, default=100)
    rp = sub.add_parser("repl", help="fake group chat in the terminal (no Sendblue needed)")
    rp.add_argument("--sender", default="+15555550101")
    rp.add_argument("--store", default=None)
    sub.add_parser("parse", help="parse a share text from stdin")
    s = sub.add_parser("say", help="send a message to a configured group")
    s.add_argument("--group", default="test")
    s.add_argument("text")
    sub.add_parser("today", help="show today's puzzle number for each game")
    sub.add_parser("seed-staging", help="copy prod scores into the test group (keeps its handled messages)")
    args = p.parse_args(argv)

    cfg = load_config()
    logging.basicConfig(
        level=getattr(logging, cfg.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    {
        "run": cmd_run,
        "discover": cmd_discover,
        "repl": cmd_repl,
        "parse": cmd_parse,
        "say": cmd_say,
        "today": cmd_today,
        "seed-staging": cmd_seed_staging,
    }[args.cmd](cfg, args)


if __name__ == "__main__":
    main()
