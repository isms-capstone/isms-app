"""python -m app.jobs.line_worker"""
import logging, time
from datetime import timedelta

from sqlalchemy import select

from app.core.config import settings
from app.db.models import customer, customer_context  # noqa: F401  (register FK tables)
from app.db.models.portal import ChannelMessage
from app.db.session import SessionLocal
from app.services import line_client, line_features
from app.services.line_group import purge_unlinked_group_messages

log = logging.getLogger(__name__)


def process_once(limit: int = 50) -> int:
    with SessionLocal() as db:
        ids = db.scalars(select(ChannelMessage.id).where(ChannelMessage.status.in_(("received", "retry")))
                         .order_by(ChannelMessage.created_at, ChannelMessage.id).limit(limit)).all()
        for message_id in ids:
            try:
                row = db.scalar(select(ChannelMessage).where(
                    ChannelMessage.id == message_id, ChannelMessage.status.in_(("received", "retry")))
                    .with_for_update(skip_locked=True))
                if row is None:
                    continue
                row.attempts += 1
                reply, token = line_features.handle(db, row), row.reply_token
                row.last_error = None
                db.commit()
            except Exception as exc:
                db.rollback()
                log.exception("LINE message id=%s failed", message_id)
                row = db.get(ChannelMessage, message_id)
                row.attempts += 1
                row.status = "failed" if row.attempts >= settings.LINE_MAX_RETRIES else "retry"
                row.last_error = str(exc)[:2000]
                db.commit()
                continue
            if reply and token:
                try:
                    line_client.reply_message(token, reply)
                except Exception:
                    log.exception("LINE reply failed, message id=%s", message_id)
        return len(ids)


def run_periodic() -> None:
    with SessionLocal() as db:
        line_features.queue_notifications(db)
        line_features.deliver_notifications(db)
        purge_unlinked_group_messages(
            db, line_features.utcnow() - timedelta(days=settings.LINE_MESSAGE_RETENTION_DAYS))


def run_forever() -> None:
    logging.basicConfig(level=logging.INFO)
    while True:
        for job in (process_once, run_periodic):
            try:
                job()
            except Exception:
                log.exception("LINE worker job failed")
        time.sleep(settings.LINE_WORKER_INTERVAL_SECONDS)


if __name__ == "__main__":
    run_forever()
