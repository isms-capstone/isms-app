"""Process persisted LINE events without losing them when the worker stops."""
from datetime import datetime, timezone

from sqlalchemy import select

from app.core.config import settings
from app.db.models.portal import ChannelMessage, LineGroupBinding
from app.db.models.ticket import Ticket, TicketStatus
from app.db.models.user import User
from app.api.v1.endpoints.tickets import next_ticket_number
from app.db.session import SessionLocal
from app.services.line_group import recent_group_context, should_create_case


def process_once(limit: int = 50) -> int:
    db = SessionLocal()
    processed = 0
    try:
        rows = db.scalars(
            select(ChannelMessage)
            .where(ChannelMessage.status.in_(("received", "retry")))
            .order_by(ChannelMessage.created_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).all()
        for message in rows:
            message.attempts += 1
            try:
                # The durable intake step is complete. Case creation is added by
                # the next LINE slice; keeping the event queued is intentional.
                if message.group_id and should_create_case(message.payload):
                    binding = db.get(LineGroupBinding, message.group_id)
                    if binding is None or not binding.is_active:
                        message.status = "unbound_group"
                        message.last_error = "LINE group is not bound to a customer organization"
                    else:
                        creator = db.scalar(select(User).where(User.username == "admin"))
                        if creator is None:
                            raise RuntimeError("LINE worker requires an active admin/system user")
                        subject = (message.body or "LINE Group message").strip()[:255]
                        ticket = Ticket(
                            ticket_no=next_ticket_number(db, datetime.now(timezone.utc)),
                            subject=subject or "LINE Group message",
                            description="\n".join(
                                f"{row.body}" for row in recent_group_context(
                                    db, message.group_id, datetime.now(timezone.utc).replace(tzinfo=None),
                                    hours=2, limit=10
                                )
                            ) or "ข้อความจาก LINE Group",
                            status=TicketStatus.NEW.value,
                            channel="line_group",
                            organization_id=binding.organization_id,
                            created_by_id=creator.id,
                            reported_at=datetime.now(timezone.utc).replace(tzinfo=None),
                        )
                        db.add(ticket)
                        db.flush()
                        message.ticket_id = ticket.id
                        message.status = "case_created"
                else:
                    message.status = "processed"
                message.last_error = None
            except Exception as exc:  # keep the event for retry
                message.status = "failed" if message.attempts >= settings.LINE_MAX_RETRIES else "retry"
                message.last_error = str(exc)
            processed += 1
        db.commit()
        return processed
    finally:
        db.close()


def run_forever() -> None:
    import time
    while True:
        process_once()
        time.sleep(settings.LINE_WORKER_INTERVAL_SECONDS)


if __name__ == "__main__":
    run_forever()
