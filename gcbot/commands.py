"""Slash commands. Anything that isn't a known command returns None (no reply)."""
from __future__ import annotations

import random
import re
from datetime import date, datetime, timedelta
from typing import Callable, Optional

from .games import GAMES, find_game
from .render import LeaderboardReply, LeaderboardSection, render_help, render_leaderboard
from .scoring import boards, parse_window
from .store import Store

PONG_EMOJI = ["🏓", "🦐", "✈️", "🟩", "🌍", "💼", "🎯", "🔥", "👋", "🤖", "🫡", "⚡️"]

PHONE_RE = re.compile(r"(?<!\d)(?:\+?1[\s.\-]?)?\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}(?!\d)")
EMAIL_RE = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")

LEADERBOARD_SHORTCUTS = {
    "daily": "today",
    "weekly": "week",
    "yesterday": "yesterday",
    "lastweek": "lastweek",
    "monthly": "30d",
    "alltime": "all",
}



def normalize_phone(raw: str) -> Optional[str]:
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10:
        return "+1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    return None


def pretty_phone(e164: str) -> str:
    d = re.sub(r"\D", "", e164)
    if len(d) == 11 and d.startswith("1"):
        return f"({d[1:4]}) {d[4:7]}-{d[7:]}"
    return e164


def fmt_ago(gap: timedelta) -> str:
    """A rough duration: "now", "40m", "5h", "3d", "2w 3d"."""
    mins = max(0, int(gap.total_seconds() // 60))
    if mins < 1:
        return "now"
    if mins < 60:
        return f"{mins}m"
    hours = mins // 60
    if hours < 24:
        return f"{hours}h"
    days = hours // 24
    if days < 7:
        return f"{days}d"
    weeks, rest = divmod(days, 7)
    return f"{weeks}w {rest}d" if rest else f"{weeks}w"


def clean_name(s: str) -> str:
    s = "".join(c for c in s if c.isprintable()).strip().strip('"“”\'')
    s = re.sub(r"\s+", " ", s)
    return s[:30]


class Commands:
    def __init__(self, store: Store, today: Callable[[], date], now: Callable[[], datetime]):
        self.store = store
        self.today = today
        self.now = now
        self.table = {
            "leaderboard": self.leaderboard,
            "lb": self.leaderboard,
            "board": self.leaderboard,
            "register": self.register,
            "games": self.games,
            "inactive": self.inactive,
            "ping": self.ping,
            "clanker": self.clanker,
            "help": self.help,
        }

    def handle(self, text: str, sender: str) -> str | LeaderboardReply | None:
        m = re.match(r"^\s*/([A-Za-z]+)\b(.*)$", text or "", re.DOTALL)
        if not m:
            return None
        command, args = m.group(1).lower(), m.group(2).strip()
        if command in LEADERBOARD_SHORTCUTS:
            parts = args.split()
            text_only = bool(parts and parts[-1].lower() == "--text")
            if text_only:
                args = " ".join(parts[:-1])
            game = find_game(args) if args else None
            if args and game is None:
                return f"Usage: /{command} [game]. See /games for supported games."
            window = LEADERBOARD_SHORTCUTS[command]
            query = f"{game.id} {window}" if game else window
            return self.leaderboard(query + (" --text" if text_only else ""), sender)
        fn = self.table.get(command)
        return fn(args, sender) if fn else None

    # ---------- commands ----------
    def leaderboard(self, args: str, sender: str) -> str | LeaderboardReply:
        today = self.today()
        tokens = args.split()
        text_only = bool(tokens and tokens[-1].lower() == "--text")
        if text_only:
            tokens.pop()
        game = None
        if tokens and find_game(tokens[0]):
            game = find_game(tokens.pop(0))
        games = [game] if game else None
        limit = 25 if game else 10
        if tokens:
            w = parse_window(" ".join(tokens), today)
            if w is None:
                return "Try /leaderboard, /leaderboard 24, /leaderboard lastweek, 7d, 30d or all."
            windows = [w]
        else:
            windows = [parse_window("today", today), parse_window("week", today)]
        reply = render_leaderboard([
            LeaderboardSection(w, boards(self.store, w, games), limit) for w in windows
        ])
        return str(reply) if text_only else reply

    def register(self, args: str, sender: str) -> str:
        who, rest = self._register_target(args, sender)
        if who is None:
            return "Couldn't read that number. Try /register Name (555)123-4567"
        name = clean_name(rest)
        if not name:
            return "Usage: /register Name (555)123-4567, or /register Name for yourself"
        self.store.set_name(who, name, self.now())
        label = pretty_phone(who) if who.startswith("+") else who
        return f"✅ {label} is now {name}"

    def _register_target(self, args: str, sender: str) -> tuple[Optional[str], str]:
        """Who is being named, and the text left over for the name.

        Accepts a phone number, an iMessage email, or the label the bot already shows for
        an email user (e.g. "2someone" for 2someone@example.com). Otherwise: the sender.
        """
        m = EMAIL_RE.search(args)
        if m:
            return self._known_id(m.group(0)) or m.group(0).lower(), args[: m.start()] + " " + args[m.end():]
        m = PHONE_RE.search(args)
        if m:
            return normalize_phone(m.group(0)), args[: m.start()] + " " + args[m.end():]
        words = args.split()
        for i, w in enumerate(words):
            who = self._email_user_by_label(w)
            if who:
                return who, " ".join(words[:i] + words[i + 1 :])
        return sender, args

    def _known_ids(self) -> set[str]:
        ids = set(self.store.data["users"])
        ids.update(s.get("phone", "") for s in self.store.scores())
        ids.discard("")
        return ids

    def _known_id(self, email: str) -> Optional[str]:
        return next((i for i in self._known_ids() if i.lower() == email.lower()), None)

    def _email_user_by_label(self, word: str) -> Optional[str]:
        word = word.strip("@").lower()
        matches = [i for i in self._known_ids() if "@" in i and i.split("@", 1)[0].lower() == word]
        return matches[0] if len(matches) == 1 else None

    def games(self, args: str, sender: str) -> str:
        lines = ["🎮 Tracked games"]
        for g in GAMES:
            lines.append(f"{g.emoji} {g.name}: {g.url}")
        return "\n".join(lines)

    def inactive(self, args: str, sender: str) -> str:
        now = self.now()
        rows = []
        for who, a in self.store.activity().items():
            silent = a["last"] is None
            since = datetime.fromisoformat(a["since"] if silent else a["last"])
            rows.append((now - since, silent, self.store.name_for(who)))
        if not rows:
            return "😴 No one tracked yet. Everyone shows up after their next message here."
        # Most recently active first; people who haven't posted since tracking began go last.
        rows.sort(key=lambda r: (r[1], r[0], r[2].lower()))
        lines = ["😴 Time since last message"]
        for gap, silent, name in rows:
            lines.append(f"{name}: {fmt_ago(gap)}{'+' if silent else ''}")
        if any(r[1] for r in rows):
            lines.append("+ no message since the bot started tracking")
        return "\n".join(lines)

    def ping(self, args: str, sender: str) -> str:
        return f"Pong {random.choice(PONG_EMOJI)}"

    def clanker(self, args: str, sender: str) -> str:
        """Ask the bot anything. Placeholder: always answers 21 until it's wired to a model."""
        question = args.strip().strip('"“”\'').strip()
        if not question:
            return 'Ask me something: /clanker "What\'s 9 + 10"'
        return "21"

    def help(self, args: str, sender: str) -> str | LeaderboardReply:
        reply = render_help()
        return str(reply) if args.strip().lower() == "--text" else reply
