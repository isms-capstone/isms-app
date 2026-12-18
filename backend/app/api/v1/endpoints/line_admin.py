"""Admin actions for failed LINE inbox/outbox messages."""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import RoleChecker
from app.db.models.channel_message import ChannelMessage
from app.db.models.ticket import Ticket
from app.db.session import get_db

router = APIRouter(prefix="/admin/line-messages", tags=["Admin - LINE"])
admin = RoleChecker(["Admin"])


@router.get("/failed", dependencies=[Depends(admin)])
def list_failed_line_messages(
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    filters = (ChannelMessage.channel == "line", ChannelMessage.status == "failed")
    total = db.scalar(select(func.count()).select_from(ChannelMessage).where(*filters)) or 0
    rows = db.execute(
        select(ChannelMessage, Ticket.ticket_no)
        .outerjoin(Ticket, Ticket.id == ChannelMessage.ticket_id)
        .where(*filters)
        .order_by(ChannelMessage.created_at.desc(), ChannelMessage.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return {
        "items": [
            {
                "id": row.id,
                "direction": row.direction,
                "message_type": row.message_type,
                "body": row.body,
                "ticket_id": row.ticket_id,
                "ticket_no": ticket_no,
                "attempts": row.attempts,
                "last_error": row.last_error,
                "created_at": row.created_at,
            }
            for row, ticket_no in rows
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.post("/{message_id}/retry", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(admin)])
def retry_failed_line_message(message_id: int, db: Session = Depends(get_db)):
    row = db.scalar(
        select(ChannelMessage)
        .where(ChannelMessage.id == message_id, ChannelMessage.channel == "line")
        .with_for_update()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="ไม่พบข้อความ LINE")
    if row.status != "failed":
        raise HTTPException(status_code=409, detail="ลองใหม่ได้เฉพาะข้อความที่ล้มเหลว")

    # Keep the original retry key for outbound pushes: LINE treats a repeated
    # request with the same key as idempotent if the earlier response was lost.
    row.status = "queued"
    row.attempts = 0
    row.next_attempt_at = None
    row.last_error = None
    row.processed_at = None
    db.commit()
    return {"id": row.id, "status": row.status}
