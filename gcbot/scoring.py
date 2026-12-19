"""Leaderboard windows and per-game totals."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from typing import Optional

from .games import GAMES, Game
from .store import Store


@dataclass
class Window:
    label: str
    start: date
    end: date
    asof: Optional[date] = None  # today, when the board was asked for; days after it haven't happened yet

    @property
    def single_day(self) -> bool:
        return self.start == self.end


# On multi-day boards, a player must have played a game on this share of the board's
# days so far to rank normally. Anyone under it ranks below everyone who cleared it.
GATE_SHARE = 0.7


def gate_for(days: int) -> int:
    """Days a player needs out of `days` (rounded half up, at least 1): 7 → 5, 30 → 21."""
    return max(1, math.floor(GATE_SHARE * days + 0.5))


def fmt_day(d: date) -> str:
    return f"{d:%a} {d:%b} {d.day}"


def fmt_range(a: date, b: date) -> str:
    if a.month == b.month:
        return f"{a:%b} {a.day}–{b.day}"
    return f"{a:%b} {a.day}–{b:%b} {b.day}"


def parse_window(token: str, today: date) -> Optional[Window]:
    t = token.strip().lower()
    if t in ("", "today", "now", "td"):
        return Window(f"Today · {fmt_day(today)}", today, today, today)
    if t in ("24", "24h", "yesterday", "yday", "y", "1d"):
        y = today - timedelta(days=1)
        return Window(f"Yesterday · {fmt_day(y)}", y, y, today)
    if t in ("all", "alltime", "all-time", "ever"):
        return Window("All time", date.min, today, today)
    if t in ("week", "w", "thisweek", "this-week", "this week", "tw"):
        start = today - timedelta(days=today.weekday())  # Monday
        end = start + timedelta(days=6)  # Sunday; the board resets Monday at midnight
        return Window(f"This week · {fmt_range(start, end)}", start, end, today)
    if t in ("lastweek", "last-week", "last week", "lw"):
        start = today - timedelta(days=today.weekday() + 7)
        end = start + timedelta(days=6)
        return Window(f"Last week · {fmt_range(start, end)}", start, end, today)
    if t in ("month", "m"):
        t = "30d"
    m = re.fullmatch(r"(\d{1,4})\s*(d|days?|w|wks?|weeks?|m|mo|months?)", t)
    if not m:
        return None
    n = int(m.group(1))
    unit = m.group(2)[0]
    days = n * (7 if unit == "w" else 30 if unit == "m" else 1)
    days = max(1, min(days, 3660))
    start = today - timedelta(days=days - 1)
    return Window(f"Last {days} days · {fmt_range(start, today)}", start, today, today)


@dataclass
class Row:
    who: str
    name: str
    value: float
    allowed: int
    games: int
    first_ts: str
    display: str = ""  # the single result as shared, e.g. "X/6" (used on one-day boards)
    capped: bool = False  # played fewer days than the board's gate: ranks below everyone who didn't

    def rank_key(self, game: Game):
        """Rows with equal rank keys are tied and share a place.

        Capped rows come last; then the average per game (Fractions, so 4/6 and 8/12 or
        1800/2 and 2700/3 compare equal without float noise); then more games ranks higher.
        """
        if game.kind == "ratio":
            # Total guesses ÷ total allowed: the average guesses over the average limit.
            primary = Fraction(int(self.value), self.allowed) if self.allowed else Fraction(99)
        else:
            avg = Fraction(self.value) / max(self.games, 1)
            primary = avg if game.kind == "sum_low" else -avg
        return (self.capped, primary, -self.games)

    def sort_key(self, game: Game):
        # Earliest first only orders tied rows on the board; it doesn't break the tie.
        return (*self.rank_key(game), self.first_ts)


def board(store: Store, game: Game, window: Window) -> list[Row]:
    rows: dict[str, Row] = {}
    lo, hi = window.start.isoformat(), window.end.isoformat()
    for s in store.scores():
        if s["game"] != game.id or not (lo <= s["day"] <= hi):
            continue
        r = s["result"]
        row = rows.get(s["phone"])
        if row is None:
            row = rows[s["phone"]] = Row(s["phone"], store.name_for(s["phone"]), 0, 0, 0, s["ts"])
        row.value += r["value"]
        row.allowed += r.get("allowed", 0)
        row.games += 1
        row.first_ts = min(row.first_ts, s["ts"])
        row.display = r.get("display", "")
    if not window.single_day and rows:
        need = gate_for(board_days(store, game, window))
        for row in rows.values():
            row.capped = row.games < need
    return sorted(rows.values(), key=lambda r: r.sort_key(game))


def board_days(store: Store, game: Game, window: Window) -> int:
    """Days of the window that have happened, counted from the first day anyone posted this game."""
    first = min((s["day"] for s in store.scores() if s["game"] == game.id), default=None)
    start = max(window.start, date.fromisoformat(first)) if first else window.start
    end = min(window.end, window.asof) if window.asof else window.end
    return max(1, (end - start).days + 1)


def boards(store: Store, window: Window, games: Optional[list[Game]] = None) -> list[tuple[Game, list[Row]]]:
    out = []
    for g in games or GAMES:
        rows = board(store, g, window)
        if rows:
            out.append((g, rows))
    return out
