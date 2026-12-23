"""Pure LINE group command parsing and context helpers."""
from datetime import datetime, timedelta
from sqlalchemy import select

from app.db.models.portal import ChannelMessage


def is_case_command(text: str | None) -> bool:
    if not text:
        return False
    value = text.strip().lower()
    return value.startswith("#เคส") or value.startswith("#case")


def is_bot_mention(event: dict) -> bool:
    message = event.get("message") or {}
    text = message.get("text") or ""
    mention = message.get("mention", {}).get("mentionees", [])
    return bool(mention) or text.strip().lower().startswith(("@isms", "@bot"))


def should_create_case(event: dict) -> bool:
    message = event.get("message") or {}
    text = message.get("text")
    return is_case_command(text) or is_bot_mention(event)


def context_since(now: datetime, minutes: int = 10) -> datetime:
    return now - timedelta(minutes=minutes)


def recent_group_context(db, group_id: str, now: datetime, hours: int = 2, limit: int = 10) -> list[ChannelMessage]:
    """Return the latest text events for a group, oldest first for case context."""
    since = now - timedelta(hours=hours)
    rows = db.scalars(
        select(ChannelMessage)
        .where(
            ChannelMessage.group_id == group_id,
            ChannelMessage.created_at >= since,
            ChannelMessage.body.is_not(None),
        )
        .order_by(ChannelMessage.created_at.desc())
        .limit(limit)
    ).all()
    return list(reversed(rows))


def purge_unlinked_group_messages(db, before: datetime) -> int:
    """Delete only unlinked group events; linked case context is retained."""
    rows = db.scalars(
        select(ChannelMessage).where(
            ChannelMessage.group_id.is_not(None),
            ChannelMessage.ticket_id.is_(None),
            ChannelMessage.created_at < before,
        )
    ).all()
    count = len(rows)
    for row in rows:
        db.delete(row)
    db.commit()
    return count
