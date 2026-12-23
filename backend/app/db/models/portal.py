from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base


class PortalIdentity(Base):
    __tablename__ = "portal_identity"

    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id"), primary_key=True)
    identity_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contact.id"))


class PortalSubmission(Base):
    __tablename__ = "portal_submission"

    grant_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("ticket.id", ondelete="CASCADE"))


class PortalEmail(Base):
    __tablename__ = "portal_email"

    worklog_id: Mapped[int] = mapped_column(ForeignKey("ticket_worklogs.id", ondelete="CASCADE"), primary_key=True)
    recipient: Mapped[str] = mapped_column(String(255))


class PortalMagicLink(Base):
    """One-time sign-in link for the self-service portal (POR-09). Only a hash is stored."""
    __tablename__ = "portal_magic_link"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contact.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)
    directory_contexts: Mapped[list | None] = mapped_column(JSON)
    directory_key: Mapped[str | None] = mapped_column(String(50))
    directory_login: Mapped[str | None] = mapped_column(String(255))
    directory_subject: Mapped[str | None] = mapped_column(String(255))


class PortalLoginThrottle(Base):
    __tablename__ = "portal_login_throttle"

    bucket_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window: Mapped[int] = mapped_column(primary_key=True)
    attempts: Mapped[int] = mapped_column(default=1)


class PortalOutbox(Base):
    """Plain notification e-mails sent by the worker (sign-in links)."""
    __tablename__ = "portal_outbox"

    id: Mapped[int] = mapped_column(primary_key=True)
    recipient: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class PortalAnnouncement(Base):
    """Public service status notice, optionally tied to a master incident (POR-10)."""
    __tablename__ = "portal_announcement"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("ticket.id", ondelete="SET NULL"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    message: Mapped[str] = mapped_column(Text)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)


class ChannelMessage(Base):
    """Raw inbound/outbound channel event; LINE event_id is idempotent."""
    __tablename__ = "channel_message"

    id: Mapped[int] = mapped_column(primary_key=True)
    channel: Mapped[str] = mapped_column(String(32), default="line_oa", index=True)
    event_id: Mapped[str] = mapped_column(String(255), unique=True)
    event_type: Mapped[str] = mapped_column(String(64))
    sender_id: Mapped[str | None] = mapped_column(String(255), index=True)
    group_id: Mapped[str | None] = mapped_column(String(255), index=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("ticket.id", ondelete="SET NULL"), index=True)
    reply_token: Mapped[str | None] = mapped_column(String(255))
    body: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(32), default="received", index=True)
    attempts: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class LineGroupBinding(Base):
    """Maps a LINE group to one customer organization."""
    __tablename__ = "line_group_binding"

    group_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organization.id", ondelete="CASCADE"), index=True)
    display_name: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class UserLineLink(Base):
    __tablename__ = "user_line_link"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    line_user_id: Mapped[str] = mapped_column(String(255), unique=True)


class LineLinkCode(Base):
    __tablename__ = "line_link_code"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    code: Mapped[str] = mapped_column(String(6), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class NotificationPreference(Base):
    __tablename__ = "notification_preference"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    disabled_events: Mapped[list] = mapped_column(JSON)


class LineDelivery(Base):
    __tablename__ = "line_delivery"
    notification_id: Mapped[int] = mapped_column(ForeignKey("routing_notification.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
