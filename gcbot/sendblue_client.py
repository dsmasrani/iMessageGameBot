"""Thin wrapper around the official Sendblue SDK (pip install sendblue)."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

import sendblue_api
from sendblue_api import SendblueAPI

from .bot import Inbound
from .config import Config
from .render import LeaderboardReply

log = logging.getLogger(__name__)


def to_inbound(d, own_number: str = "") -> Inbound:
    sent = d.date_sent or d.date_updated or datetime.now(timezone.utc)
    if sent.tzinfo is None:
        sent = sent.replace(tzinfo=timezone.utc)
    return Inbound(
        handle=d.message_handle or "",
        group_id=d.group_id or "",
        sender=d.from_number or d.number or "",
        content=d.content or "",
        sent_at=sent,
        is_reaction=bool(getattr(d, "is_reaction", False)),
        participants=tuple(p for p in (getattr(d, "participants", None) or []) if p and p != own_number),
    )


class Sendblue:
    def __init__(self, cfg: Config):
        cfg.require_sendblue()
        self.from_number = cfg.from_number
        self.client = SendblueAPI(
            api_key=cfg.api_key, api_secret=cfg.api_secret, max_retries=1, timeout=20.0
        )

    def recent(self, limit: int = 50, offset: int = 0) -> tuple[list[Inbound], bool]:
        """Newest-first inbound messages on our line. Returns (messages, has_more)."""
        resp = self.client.messages.list(
            is_outbound="false",
            sendblue_number=self.from_number,
            order_by="createdAt",
            order_direction="desc",
            limit=limit,
            offset=offset,
        )
        data = resp.data or []
        has_more = bool(resp.pagination and resp.pagination.has_more)
        return [to_inbound(d, self.from_number) for d in data], has_more

    def raw_recent(self, limit: int = 50):
        return self.client.messages.list(
            is_outbound="false",
            sendblue_number=self.from_number,
            order_by="createdAt",
            order_direction="desc",
            limit=limit,
        ).data or []

    def send_group(
        self, group_id: str, content: str | LeaderboardReply, reply_to: Optional[str] = None
    ) -> None:
        """Send to a group. With reply_to (a message handle), it's an iMessage inline reply.

        Sendblue rejects an inline reply with a 400 (and doesn't send it) when the line or chat
        can't do them; then the reply goes out as an ordinary message instead.
        """
        # extra_body forwards the documented field even on older supported SDKs.
        # Styling is additive: every name and score is always ordinary message text.
        body: dict = {}
        if isinstance(content, LeaderboardReply):
            body["text_formatting"] = content.text_formatting
        if reply_to:
            try:
                self._send(group_id, content, {**body, "reply_to": {"message_handle": reply_to}})
                return
            except sendblue_api.BadRequestError as e:
                log.warning("Inline reply to %s rejected (%s); sending a normal message", reply_to, e)
        self._send(group_id, content, body)

    def _send(self, group_id: str, content: str | LeaderboardReply, body: dict) -> None:
        options = {"extra_body": body} if body else {}
        self.client.groups.send_message(
            content=str(content), from_number=self.from_number, group_id=group_id, **options
        )
