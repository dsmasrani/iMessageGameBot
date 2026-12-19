"""Shared pieces for the game parsers."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)

# Old-style iMessage tapbacks arrive as text, e.g.  Loved “Wordle 2,004 5/6 ...”
# They quote someone else's share, so they must never count as a score.
REACTION_RE = re.compile(
    r'^\s*(?:Loved|Liked|Disliked|Laughed at|Emphasized|Emphasised|Questioned)\s+[“"\']'
    r'|^\s*Reacted\s+\S+\s+to\s+[“"\']'
    r'|^\s*Removed\s+an?\s+\S+',
    re.IGNORECASE,
)


def normalize(text: str) -> str:
    """Unicode-normalise a message and strip URLs and odd spaces."""
    t = unicodedata.normalize("NFKC", text or "")
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    t = URL_RE.sub("", t)
    for ch in (" ", " ", " ", " "):
        t = t.replace(ch, " ")
    return t


def to_int(s: str) -> int:
    return int(re.sub(r"[,\s.]", "", s))


@dataclass(frozen=True)
class Result:
    """One parsed share."""

    game: str
    puzzle: int
    value: float  # what gets added to the total (guesses, metres, score, % return)
    display: str  # how this single result is shown, e.g. "5/6" or "4,696 m"
    allowed: Optional[int] = None  # ratio games only: guesses allowed for this puzzle
    solved: Optional[bool] = None
    extra: dict = field(default_factory=dict)

    def to_json(self) -> dict:
        d = {"value": self.value, "display": self.display}
        if self.allowed is not None:
            d["allowed"] = self.allowed
        if self.solved is not None:
            d["solved"] = self.solved
        d.update(self.extra)
        return d


class Game:
    """A daily game. Subclasses set the class attributes and implement parse()."""

    id: str = ""
    name: str = ""
    url: str = ""
    emoji: str = ""
    # "ratio": total = guesses used / guesses allowed, lower is better
    # "sum":   total = sum of values, higher is better
    # "sum_low": total = sum of values, lower is better (times, strokes, mistakes)
    kind: str = "sum"
    unit: str = ""
    anchor_puzzle: int = 0
    anchor_date: date = date(2026, 12, 14)
    how_scored: str = ""

    def parse(self, text: str) -> Optional[Result]:  # pragma: no cover - abstract
        raise NotImplementedError

    # Puzzle numbers go up by one each day at midnight New York time.
    def day_for(self, puzzle: int, anchors: Optional[dict] = None) -> date:
        ap, ad = self._anchor(anchors)
        return ad + timedelta(days=puzzle - ap)

    def puzzle_for(self, day: date, anchors: Optional[dict] = None) -> int:
        ap, ad = self._anchor(anchors)
        return ap + (day - ad).days

    def _anchor(self, anchors: Optional[dict]):
        if anchors and self.id in anchors:
            p, d = anchors[self.id]
            return int(p), date.fromisoformat(d)
        return self.anchor_puzzle, self.anchor_date

    def fmt_total(self, value: float, allowed: int) -> str:
        if self.kind == "ratio":
            return f"{int(value)}/{allowed}"
        return self.fmt_value(value)

    def fmt_avg(self, value: float, allowed: int, games: int) -> str:
        """Average per game, for multi-day boards: "3.4/6", "912", "4,696 m"."""
        games = max(games, 1)
        if self.kind == "ratio":
            limit = allowed / games
            return f"{value / games:.1f}/{limit:g}" if limit.is_integer() else f"{value / games:.1f}/{limit:.1f}"
        return self.fmt_value(value / games)

    def fmt_value(self, value: float) -> str:
        return f"{value:,.0f}{self.unit}"
