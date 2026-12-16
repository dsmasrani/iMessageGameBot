"""The main loop: poll Sendblue, hand messages to the bot, send replies, back off on errors."""
from __future__ import annotations

import logging
import os
import signal
import socket
import threading
from datetime import datetime, timedelta, timezone
from typing import Optional

import sendblue_api

from .bot import Bot, Inbound
from .config import Config
from .render import LeaderboardReply
from .sendblue_client import Sendblue

log = logging.getLogger(__name__)

PAGE = 50
MAX_PAGES = 6
OVERLAP = timedelta(minutes=10)
QUIET_AFTER = timedelta(minutes=10)
MAX_BACKOFF = 60


def sd_notify(msg: str) -> None:
    """Tell systemd we're alive (Type=notify + WatchdogSec). No-op outside systemd."""
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return
    if addr.startswith("@"):
        addr = "\0" + addr[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect(addr)
            s.sendall(msg.encode())
    except OSError as e:  # pragma: no cover
        log.debug("sd_notify failed: %s", e)


class Poller:
    def __init__(self, cfg: Config, bot: Bot, sb: Sendblue, dry_run: bool = False):
        self.cfg = cfg
        self.bot = bot
        self.sb = sb
        self.dry_run = dry_run
        self.stop = threading.Event()
        self.high_water = datetime.now(timezone.utc) - timedelta(hours=cfg.catchup_hours)
        self.last_activity = datetime.now(timezone.utc)
        self.errors = 0

    # ---------- fetching ----------
    def fetch_new(self) -> list[Inbound]:
        """Page back through recent messages until we pass what we've already handled."""
        cutoff = self.high_water - OVERLAP
        found: list[Inbound] = []
        for page in range(MAX_PAGES):
            msgs, has_more = self.sb.recent(limit=PAGE, offset=page * PAGE)
            for m in msgs:
                if m.sent_at >= cutoff and m.group_id in self.bot.chats and not self.bot.is_seen(m):
                    found.append(m)
            if not has_more or not msgs or msgs[-1].sent_at < cutoff:
                break
        found.sort(key=lambda m: m.sent_at)
        return found

    def tick(self) -> None:
        msgs = self.fetch_new()
        for m in msgs:
            seen_at = datetime.now(timezone.utc)
            reply = self.bot.handle(m)
            self.last_activity = seen_at
            if reply:
                self.reply(m.group_id, reply, reply_to=m.handle)
                done = datetime.now(timezone.utc)
                log.info(
                    "Reply delay %.1fs (message → bot saw it %.1fs, sending %.1fs)",
                    (done - m.sent_at).total_seconds(),
                    (seen_at - m.sent_at).total_seconds(),
                    (done - seen_at).total_seconds(),
                )
            if m.sent_at > self.high_water:
                self.high_water = m.sent_at
        self.bot.flush()

    def reply(self, group_id: str, text: str | LeaderboardReply, reply_to: Optional[str] = None) -> None:
        """Answer in the group, as an inline reply to the command message when reply_to is set."""
        if self.dry_run:
            log.info("[dry-run] would send to %s (replying to %s):\n%s", group_id, reply_to, text)
            return
        try:
            self.sb.send_group(group_id, text, reply_to=reply_to)
        except sendblue_api.APIError as e:
            log.error("Sending reply failed: %s", e)

    # ---------- pacing ----------
    def interval(self) -> int:
        if self.is_night():
            return self.cfg.poll_night
        if datetime.now(timezone.utc) - self.last_activity > QUIET_AFTER:
            return self.cfg.poll_idle
        return self.cfg.poll_active

    def is_night(self, now: Optional[datetime] = None) -> bool:
        hour = (now or datetime.now(timezone.utc)).astimezone(self.cfg.night_tz).hour
        start, end = self.cfg.night_start, self.cfg.night_end
        return start <= hour < end if start <= end else hour >= start or hour < end

    def backoff(self, err: Exception) -> float:
        self.errors += 1
        delay = min(MAX_BACKOFF, 5 * 2 ** (self.errors - 1))
        resp = getattr(err, "response", None)
        retry_after = resp.headers.get("retry-after") if resp is not None else None
        if retry_after:
            try:
                delay = max(delay, min(120.0, float(retry_after)))  # stay inside WatchdogSec
            except ValueError:
                pass
        return delay

    # ---------- loop ----------
    def run(self) -> None:
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: self.stop.set())
        names = ", ".join(f"{c.name}" for c in self.bot.chats.values())
        log.info("Polling Sendblue for groups: %s%s", names, " (dry run)" if self.dry_run else "")
        sd_notify("READY=1")
        while not self.stop.is_set():
            wait: Optional[float] = None
            try:
                self.tick()
                self.errors = 0
            except sendblue_api.RateLimitError as e:
                wait = self.backoff(e)
                log.warning("Rate limited by Sendblue; waiting %.0fs", wait)
            except (sendblue_api.APIConnectionError, sendblue_api.APIStatusError) as e:
                wait = self.backoff(e)
                log.warning("Sendblue error (%s); retrying in %.0fs", type(e).__name__, wait)
            except Exception:  # keep the service alive; systemd restarts only on a real crash
                wait = self.backoff(RuntimeError())
                log.exception("Unexpected error; retrying in %.0fs", wait)
            sd_notify("WATCHDOG=1")
            self.stop.wait(wait if wait is not None else self.interval())
        self.bot.flush()
        sd_notify("STOPPING=1")
        log.info("Stopped.")
