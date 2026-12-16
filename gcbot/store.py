"""One JSON file per group chat, written atomically, with daily backups."""
from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from .games import Result

log = logging.getLogger(__name__)

SEEN_LIMIT = 2000
BACKUP_DAYS = 14


def _empty() -> dict:
    return {"version": 1, "anchors": {}, "users": {}, "scores": {}, "seen": [], "activity": {}}


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.backup_dir = self.path.parent / "backups"
        self.data = self._load()
        self._seen = set(self.data["seen"])

    # ---------- persistence ----------
    def _load(self) -> dict:
        if not self.path.exists():
            return _empty()
        try:
            with self.path.open(encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            backup = self._latest_backup()
            if backup is None:
                raise RuntimeError(f"{self.path} is unreadable and there is no backup: {e}") from e
            log.error("%s is unreadable (%s); restoring %s", self.path, e, backup)
            with backup.open(encoding="utf-8") as f:
                data = json.load(f)
        base = _empty()
        base.update(data)
        return base

    def save(self) -> None:
        self.data["seen"] = self.data["seen"][-SEEN_LIMIT:]
        self._seen = set(self.data["seen"])
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        self._backup()

    def _backup(self) -> None:
        self.backup_dir.mkdir(exist_ok=True)
        today = date.today().isoformat()
        dest = self.backup_dir / f"{self.path.stem}-{today}.json"
        if not dest.exists():
            shutil.copy2(self.path, dest)
        old = sorted(self.backup_dir.glob(f"{self.path.stem}-????-??-??.json"))
        for p in old[:-BACKUP_DAYS]:
            p.unlink(missing_ok=True)

    def _latest_backup(self) -> Optional[Path]:
        if not self.backup_dir.exists():
            return None
        found = sorted(self.backup_dir.glob(f"{self.path.stem}-*.json"))
        return found[-1] if found else None

    # ---------- message handles ----------
    def seen(self, handle: str) -> bool:
        return handle in self._seen

    def mark_seen(self, handle: str) -> None:
        if handle and handle not in self._seen:
            self._seen.add(handle)
            self.data["seen"].append(handle)

    # ---------- activity (/inactive) ----------
    def note_member(self, who: str, at: datetime) -> None:
        """Start tracking someone in the chat. Their clock starts now if they haven't posted."""
        act = self.data["activity"]
        if who and who not in act:
            act[who] = {"since": at.isoformat(timespec="seconds"), "last": None}

    def touch(self, who: str, at: datetime) -> None:
        """Record that someone sent a message (keeps the latest, as catch-up can arrive out of order)."""
        if not who:
            return
        self.note_member(who, at)
        a = self.data["activity"][who]
        if a["last"] is None or datetime.fromisoformat(a["last"]) < at:
            a["last"] = at.isoformat(timespec="seconds")

    def activity(self) -> dict:
        return self.data["activity"]

    # ---------- users ----------
    def set_name(self, who: str, name: str, now: datetime) -> None:
        self.data["users"][who] = {"name": name, "registered_at": now.isoformat(timespec="seconds")}

    def name_for(self, who: str) -> str:
        u = self.data["users"].get(who)
        if u:
            return u["name"]
        if "@" in who:
            return who.split("@", 1)[0]
        digits = "".join(c for c in who if c.isdigit())
        return f"••• {digits[-4:]}" if digits else who

    # ---------- scores ----------
    @property
    def anchors(self) -> dict:
        return self.data.get("anchors") or {}

    def add_score(self, who: str, result: Result, day: date, ts: datetime, handle: str) -> bool:
        """Store a score. Returns False if this person already has this puzzle (first wins)."""
        key = f"{result.game}:{result.puzzle}:{who}"
        if key in self.data["scores"]:
            return False
        self.data["scores"][key] = {
            "game": result.game,
            "puzzle": result.puzzle,
            "phone": who,
            "day": day.isoformat(),
            "ts": ts.isoformat(timespec="seconds"),
            "handle": handle,
            "result": result.to_json(),
        }
        return True

    def scores(self):
        return self.data["scores"].values()


def seed_from(source: Path, target: Path) -> bool:
    """Copy one group's data (scores, names, activity) over another's, keeping the target's
    own list of handled messages. Without that, the restarted bot would re-read recent
    messages in the target chat as new and answer them again (e.g. a second /update).
    Returns False if there's no source file."""
    if not Path(source).exists():
        return False
    data = Store(source).data
    dest = Store(target)
    seen = dest.data["seen"]
    dest.data = {**data, "seen": seen}
    dest.save()
    return True
