"""Durable inbound/outbound channel message store and LINE delivery queue."""
from datetime import datetime
from sqlalchemy import DateTime, Integer, JSON, String, Text, UniqueConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base_class import Base


class ChannelMessage(Base):
    __tablename__ = "channel_message"
    __table_args__ = (
        UniqueConstraint("channel", "event_id", name="uq_channel_message_event"),
        Index("ix_channel_message_queue", "channel", "direction", "status", "next_attempt_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel: Mapped[str] = mapped_column(String(32), nullable=False, default="line")
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    message_id: Mapped[str | None] = mapped_column(String(128), index=True)
    source_id: Mapped[str | None] = mapped_column(String(128), index=True)
    source_type: Mapped[str | None] = mapped_column(String(16))
    direction: Mapped[str] = mapped_column(String(8), nullable=False, default="in")
    message_type: Mapped[str] = mapped_column(String(24), nullable=False, default="text")
    body: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict | None] = mapped_column(JSON)
    ticket_id: Mapped[int | None] = mapped_column(Integer, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    last_error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime)
