"""Searchable leaderboard text with native iMessage formatting ranges."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, TypedDict

from .games import Game
from .scoring import Row, Window


class TextFormatting(TypedDict):
    start: int
    length: int
    styles: list[Literal["bold", "italic"]]


@dataclass
class LeaderboardSection:
    window: Window
    blocks: list[tuple[Game, list[Row]]]
    limit: int = 10


@dataclass
class LeaderboardReply:
    content: str
    text_formatting: list[TextFormatting]

    def __str__(self) -> str:
        return self.content


def utf16_length(text: str) -> int:
    """Sendblue indexes the exact message in UTF-16 code units, not Python characters."""
    return len(text.encode("utf-16-le")) // 2


class _Text:
    def __init__(self):
        self.parts: list[str] = []
        self.formatting: list[TextFormatting] = []
        self.length = 0

    def add(self, text: str, style: Literal["bold", "italic"] | None = None) -> None:
        length = utf16_length(text)
        if style and length:
            self.formatting.append({"start": self.length, "length": length, "styles": [style]})
        self.parts.append(text)
        self.length += length

    def reply(self) -> LeaderboardReply:
        return LeaderboardReply("".join(self.parts), self.formatting)


def ranks(game: Game, rows: list[Row]) -> list[int]:
    """Standard competition ranking: ties share a place and the next place is skipped (1, 1, 3)."""
    out: list[int] = []
    for i, r in enumerate(rows):
        tied = i > 0 and r.rank_key(game) == rows[i - 1].rank_key(game)
        out.append(out[-1] if tied else i + 1)
    return out


def render_leaderboard(sections: list[LeaderboardSection]) -> LeaderboardReply:
    text = _Text()
    combined = len(sections) > 1
    if not combined:
        text.add("DAILY WINS", "bold")
        text.add("\n")
    for section_index, section in enumerate(sections):
        if section_index:
            text.add("\n\n\n")
        title, _, dates = section.window.label.partition(" · ")
        text.add(f"━━ {title.upper()} ━━" if combined else title, "bold")
        if dates:
            text.add("\n" if combined else " · ")
            text.add(dates, "italic")
        if not section.blocks:
            text.add("\n\nNo scores yet.")
        for game, rows in section.blocks:
            text.add(f"\n\n{'' if combined else '╭─ '}{game.emoji} ")
            text.add(game.name, "bold")
            places = ranks(game, rows)
            leaders = places.count(1)
            if leaders > 1 and not combined:
                text.add("\n")
                text.add(f"{leaders} tied for first", "italic")
            for index, row in enumerate(rows[:section.limit]):
                if section.window.single_day:
                    one = row.games == 1 and row.display
                    total = row.display if one else game.fmt_total(row.value, row.allowed)
                else:
                    total = game.fmt_avg(row.value, row.allowed, row.games)
                text.add("\n")
                text.add(f"{places[index]}. {row.name} — ",
                         "bold" if places[index] == 1 and not combined else None)
                text.add(total, "bold" if places[index] == 1 else None)
                if not section.window.single_day:
                    text.add(f" · {row.games} played", "italic")
                    if row.capped:
                        text.add(" ⏳")
            if len(rows) > section.limit:
                text.add("\n")
                text.add(f"+ {len(rows) - section.limit} more", "italic")
            if not combined:
                text.add("\n╰─")
    return text.reply()


# (emoji, command, what it does); command is bold, the description plain.
HelpLine = tuple[str, str, str]

HELP_SECTIONS: list[tuple[str, list[HelpLine], list[str]]] = [
    ("Leaderboards", [
        ("🏆", "/leaderboard", "today + this week"),
        ("📅", "/daily · /weekly", "today · this week"),
        ("⏪", "/yesterday · /lastweek", "the day or week before"),
        ("🗓️", "/monthly · /alltime", "last 30 days · every score"),
        ("🔎", "/leaderboard 7d", "any window: 24h, 2w, 30d, all"),
    ], [
        "Add a game to any of these: /daily wordle",
        "Weeks run Mon–Sun. Days reset at midnight New York time.",
        "Longer boards rank by average. ⏳ = played under 70% of the days so far, so ranked below the rest.",
        "Add --text for plain text without styles.",
    ]),
    ("Names", [
        ("🏷️", "/register Name", "name yourself"),
        ("📇", "/register Name (555) 123-4567", "name someone else"),
        ("📧", "/register Name name@icloud.com", "iMessage email users"),
    ], []),
    ("More", [
        ("😴", "/inactive", "time since everyone's last message"),
        ("🎮", "/games", "tracked games, with links"),
        ("🤖", "/clanker question", "ask the bot"),
        ("🏓", "/ping", "check the bot is awake"),
    ], []),
]


def render_help() -> LeaderboardReply:
    """/help, laid out like the combined leaderboard: bold banner, ━━ sections, italic notes."""
    text = _Text()
    text.add("DAILY WINS BOT", "bold")
    text.add("\n")
    text.add("Post your game's share text and it's counted.", "italic")
    for title, lines, notes in HELP_SECTIONS:
        text.add("\n\n")
        text.add(f"━━ {title.upper()} ━━", "bold")
        for emoji, command, what in lines:
            text.add(f"\n{emoji} ")
            text.add(command, "bold")
            text.add(f" — {what}")
        for note in notes:
            text.add("\n")
            text.add(note, "italic")
    return text.reply()
