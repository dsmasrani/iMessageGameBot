from __future__ import annotations

import re
from datetime import date
from typing import Optional

from .base import Game, Result

HEADER = re.compile(r"Erstwhile\s+#(\d+)[^\n]*", re.IGNORECASE)
MONEY = re.compile(
    r"\$\s*([\d.,]+)\s*([kKmM])?\s*(?:→|->|➡)\s*\$\s*([\d.,]+)\s*([kKmM])?"
)
PCT = re.compile(r"\(\s*([+\-−]?)\s*([\d.,]+)\s*%\s*\)")


def _money(num: str, unit: Optional[str]) -> float:
    v = float(num.replace(",", ""))
    u = (unit or "").lower()
    return v * (1_000 if u == "k" else 1_000_000 if u == "m" else 1)


class Erstwhile(Game):
    id = "erstwhile"
    name = "Erstwhile"
    url = "https://erstwhile.io"
    emoji = "💼"
    kind = "sum"
    anchor_puzzle = 68
    anchor_date = date(2026, 12, 14)
    how_scored = "total % return. A loss subtracts. Higher is better."

    def parse(self, text: str) -> Optional[Result]:
        h = HEADER.search(text)
        if not h:
            return None
        rest = text[h.end():]
        m = MONEY.search(rest)
        if not m:
            return None
        start, end = _money(m.group(1), m.group(2)), _money(m.group(3), m.group(4))
        # The dollars are rounded ($10k → $30k), so prefer the printed percentage.
        p = PCT.search(rest[m.start():])
        if p:
            sign = -1 if p.group(1) in ("-", "−") else 1
            pct = sign * float(p.group(2).replace(",", ""))
        elif start > 0:
            pct = round((end / start - 1) * 100, 1)
        else:
            return None
        title = ""
        first = rest.lstrip("\n").split("\n", 1)[0]
        if "$" not in first:
            title = re.sub(r"^[^A-Za-z]+", "", first).strip()
        return Result(
            game=self.id,
            puzzle=int(h.group(1)),
            value=pct,
            display=f"${m.group(1)}{m.group(2) or ''} → ${m.group(3)}{m.group(4) or ''} ({pct:+g}%)",
            extra={"title": title} if title else {},
        )

    def fmt_value(self, value: float) -> str:
        return f"{value:+,.0f}%"
