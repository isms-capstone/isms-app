"""LINE OA webhook intake (P2-LINE-01/02)."""
import base64
import hashlib
import hmac
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.portal import ChannelMessage
from app.db.session import get_db

router = APIRouter(prefix="/integrations/line", tags=["LINE Integration"])


def valid_signature(body: bytes, signature: str | None) -> bool:
    if not settings.LINE_CHANNEL_SECRET or not signature:
        return False
    digest = hmac.new(settings.LINE_CHANNEL_SECRET.encode(), body, hashlib.sha256).digest()
    expected = base64.b64encode(digest).decode()
    return hmac.compare_digest(expected, signature)


@router.post("/webhook", status_code=status.HTTP_200_OK)
async def line_webhook(
    request: Request,
    db: Session = Depends(get_db),
    x_line_signature: str | None = Header(default=None),
):
    body = await request.body()
    if not settings.LINE_ENABLED:
        raise HTTPException(status_code=503, detail="LINE integration is disabled")
    if not valid_signature(body, x_line_signature):
        raise HTTPException(status_code=401, detail="Invalid LINE signature")
    try:
        payload = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc

    accepted = 0
    duplicate = 0
    for event in payload.get("events", []):
        event_id = event.get("webhookEventId") or event.get("message", {}).get("id")
        if not event_id:
            continue
        if db.scalar(select(ChannelMessage.id).where(ChannelMessage.event_id == event_id)):
            duplicate += 1
            continue
        source = event.get("source") or {}
        message = event.get("message") or {}
        db.add(ChannelMessage(
            event_id=event_id,
            event_type=event.get("type", "unknown"),
            sender_id=source.get("userId"),
            group_id=source.get("groupId") or source.get("roomId"),
            reply_token=event.get("replyToken"),
            body=message.get("text") if message.get("type") == "text" else None,
            payload=event,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        ))
        accepted += 1
    db.commit()
    return {"accepted": accepted, "duplicate": duplicate}
