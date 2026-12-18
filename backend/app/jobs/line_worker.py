"""Durable LINE inbox worker. Run as `python -m app.jobs.line_worker`."""
import logging
import signal
import time
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import PurePosixPath
from threading import Event

from sqlalchemy import select, update

from app.db.migration_state import require_current_schema
from app.db.models import customer, customer_context, product, master_data, ticket, work_category  # noqa: F401
from app.db.models.channel_message import ChannelMessage
from app.db.models.customer import ChannelIdentity, Contact
from app.db.models.ticket import OPEN_STATUSES, Ticket
from app.db.models.ticket_history import TicketStatusHistory
from app.db.models.user import Role, User
from app.db.session import SessionLocal, engine
from app.services.channel_adapters import ChannelAdapterNotFound, get_channel_adapter
from app.services.line_client import LineClientError

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
POLL_SECONDS = 2


def _staff_actor(db):
    return db.scalar(select(User).join(Role).where(
        Role.name == "Admin", User.is_active.is_(True)).order_by(User.id).limit(1))


def _contact(db, row):
    if not row.source_id:
        return None
    identity_type = get_channel_adapter(row.channel).identity_type(row.source_type)
    if not identity_type:
        return None
    return db.scalar(select(Contact).join(ChannelIdentity).where(
        ChannelIdentity.channel_type == identity_type,
        ChannelIdentity.value == row.source_id, Contact.is_active.is_(True)))


def _make_or_append(db, row, actor):
    from app.api.v1.endpoints.tickets import next_ticket_number
    from app.db.models.work_category import TicketWorklog
    from app.services import sla_engine
    from app.services.routing import assign_responsible_team, initialize_interval

    contact = _contact(db, row)
    now = datetime.utcnow()
    adapter = get_channel_adapter(row.channel)
    channel = adapter.ticket_channel(row.source_type)
    previous_message_query = select(ChannelMessage).join(
        Ticket, ChannelMessage.ticket_id == Ticket.id
    ).where(
        ChannelMessage.channel == row.channel,
        ChannelMessage.direction == "in",
        ChannelMessage.source_id == row.source_id,
        Ticket.status.in_(OPEN_STATUSES),
        Ticket.channel == channel,
    )
    if contact:
        previous_message_query = previous_message_query.where(Ticket.contact_id == contact.id)
    else:
        previous_message_query = previous_message_query.where(Ticket.contact_id.is_(None))
    previous_message = db.scalars(previous_message_query.order_by(
        ChannelMessage.created_at.desc(), ChannelMessage.id.desc()
    ).limit(1)).first()
    previous = db.get(Ticket, previous_message.ticket_id) if previous_message else None
    if previous and timedelta(0) <= row.created_at - previous_message.created_at <= timedelta(minutes=10):
        ticket = previous
        ticket.description = (ticket.description or "") + "\n" + (row.body or f"[{row.message_type}]")
    else:
        name = contact.name if contact else "ยังไม่ระบุลูกค้า"
        body = row.body or f"[{row.message_type}]"
        ticket = Ticket(ticket_no=next_ticket_number(db, now), subject=body[:255], description=body,
            status="NEW", channel=channel, organization_id=contact.organization_id if contact else None,
            contact_id=contact.id if contact else None, created_by_id=actor.id, owner_id=actor.id,
            assignee_id=None, current_tier=2, reported_at=now, created_at=now,
            impact_scope="single_user", severity="S3", search_text=f"{row.channel.upper()}:{row.source_id}")
        db.add(ticket); db.flush()
        history = TicketStatusHistory(ticket_id=ticket.id, from_status="NEW", to_status="NEW",
            actor_id=actor.id, created_at=now, details={"event":"CASE_CREATED", "source":"line", "reporter":name})
        db.add(history); db.flush()
        sla_engine.sync_clock(db, ticket, now); sla_engine.update_breach(db, ticket, now)
        initialize_interval(db, ticket, now, history.id)
        assign_responsible_team(db, ticket, None, now)
    db.add(TicketWorklog(ticket_id=ticket.id, is_internal=False,
        message=row.body or f"[{row.message_type}]", channel=channel, author_id=actor.id, created_at=row.created_at))
    row.ticket_id = ticket.id
    return ticket


def _download_message_attachment(db, row, ticket, actor):
    event = row.metadata_json or {}
    message = event.get('message') or {}
    if row.message_type not in {'image', 'video', 'audio', 'file'} or not row.message_id:
        return []
    from app.services.channel_adapters import get_channel_adapter
    from app.services.attachment_storage import store_line_attachment

    payload, mime = get_channel_adapter(row.channel).download(row.message_id)
    mime_to_ext = {'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp',
        'image/gif': '.gif', 'video/mp4': '.mp4', 'video/webm': '.webm',
        'audio/mp4': '.m4a', 'audio/m4a': '.m4a', 'audio/aac': '.aac',
        'audio/mpeg': '.mp3', 'application/pdf': '.pdf'}
    name = message.get('fileName') if row.message_type == 'file' else None
    if not isinstance(name, str) or not name.strip():
        name = f'line-{row.message_type}-{row.message_id}{mime_to_ext.get(mime, ".bin")}'
    name = PurePosixPath(name.replace('\\', '/')).name or f'line-file-{row.message_id}.bin'
    _, written = store_line_attachment(db, ticket.id, BytesIO(payload), name, actor.id, mime)
    log.info('LINE %s attachment stored for ticket %s', row.message_type, ticket.ticket_no)
    return written


def process_one(db):
    now = datetime.utcnow()
    row = db.scalar(select(ChannelMessage).where(
        ChannelMessage.direction.in_(("in", "out")), ChannelMessage.status == "queued",
        (ChannelMessage.next_attempt_at.is_(None) | (ChannelMessage.next_attempt_at <= now)))
        .order_by(ChannelMessage.id).with_for_update(skip_locked=True).limit(1))
    if not row:
        return False
    row.status = "processing"; db.commit()
    written_objects = []
    try:
        if row.direction == "out":
            metadata = row.metadata_json or {}
            if not row.source_id or not row.body or not metadata.get("retry_key"):
                raise LineClientError("LINE outbound queue item is missing recipient, body, or retry key", retryable=False)
            get_channel_adapter(row.channel).send_text(
                row.source_id, row.body, retry_key=metadata["retry_key"])
            ticket = db.get(Ticket, row.ticket_id) if row.ticket_id else None
            log.info("LINE reply %s delivered for ticket %s", row.event_id,
                     ticket.ticket_no if ticket else row.ticket_id)
        else:
            event = row.metadata_json or {}
            if event.get("type") != "message":
                row.status = "done"; row.processed_at = datetime.utcnow(); db.commit(); return True
            actor = _staff_actor(db)
            if not actor:
                raise RuntimeError("No active Admin account to attribute LINE intake")
            ticket = db.get(Ticket, row.ticket_id) if row.ticket_id else None
            if not ticket:
                ticket = _make_or_append(db, row, actor)
            try:
                written_objects = _download_message_attachment(db, row, ticket, actor)
            except Exception as attachment_error:
                # Keep the accepted inbound message and case even if the separate
                # content download is unavailable. Retries only retry the file;
                # row.ticket_id prevents a duplicate case/worklog on restart.
                row.attempts += 1
                row.last_error = str(attachment_error)[:500]
                if row.attempts >= MAX_ATTEMPTS or (
                    isinstance(attachment_error, LineClientError) and not attachment_error.retryable
                ) or isinstance(attachment_error, ChannelAdapterNotFound):
                    row.status = "failed"
                else:
                    row.status = "queued"
                    row.next_attempt_at = datetime.utcnow() + timedelta(seconds=min(2 ** row.attempts, 60))
                db.commit()
                log.warning("LINE attachment for event %s failed; case %s retained: %s",
                            row.event_id, ticket.ticket_no, attachment_error)
                return True
            log.info("LINE event %s linked to ticket %s", row.event_id, ticket.ticket_no)
        row.status = "done"
        row.processed_at = datetime.utcnow()
        row.last_error = None
        db.commit()
        written_objects = []
        return True
    except Exception as exc:
        db.rollback()
        if written_objects:
            from app.services.attachment_storage import discard
            discard(written_objects)
        row = db.get(ChannelMessage, row.id)
        row.attempts += 1; row.last_error = str(exc)[:500]
        if (row.attempts >= MAX_ATTEMPTS or (isinstance(exc, LineClientError) and not exc.retryable)
                or isinstance(exc, ChannelAdapterNotFound)):
            row.status = "failed"
        else:
            row.status = "queued"; row.next_attempt_at = datetime.utcnow() + timedelta(seconds=min(2 ** row.attempts, 60))
        db.commit(); log.exception("LINE event %s processing failed", row.event_id)
        return True


def main():
    logging.basicConfig(level=logging.INFO)
    stop = Event()
    for name in ("SIGINT", "SIGTERM"):
        signal.signal(getattr(signal, name), lambda *_: stop.set())
    with engine.connect() as connection:
        require_current_schema(connection)
    # A single Compose worker is configured. Requeue any item left leased by a
    # prior process so a clean restart never strands accepted webhook payloads.
    with SessionLocal() as db:
        db.execute(update(ChannelMessage).where(ChannelMessage.status == "processing")
                   .values(status="queued"))
        db.commit()
    while not stop.is_set():
        did_work = False
        try:
            with SessionLocal() as db:
                did_work = process_one(db)
        except Exception:
            log.exception("LINE queue poll failed")
        if not did_work:
            stop.wait(POLL_SECONDS)


if __name__ == "__main__":
    main()
