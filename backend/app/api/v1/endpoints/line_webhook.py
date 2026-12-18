"""LINE Messaging API webhook. Validate signature and durably enqueue before 200."""
import base64
import hashlib
import hmac
import json
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models.channel_message import ChannelMessage
from app.db.session import get_db

log = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks/line", tags=["LINE Webhook"])
MAX_WEBHOOK_BYTES = 1_048_576


@router.post("", status_code=200)
async def receive_line_webhook(request: Request, db: Session = Depends(get_db)):
    chunks = bytearray()
    async for chunk in request.stream():
        if len(chunks) + len(chunk) > MAX_WEBHOOK_BYTES:
            raise HTTPException(413, "LINE webhook payload is too large")
        chunks.extend(chunk)
    raw = bytes(chunks)
    secret = settings.LINE_CHANNEL_SECRET
    signature = request.headers.get("x-line-signature", "")
    if not secret:
        raise HTTPException(503, "LINE webhook is not configured")
    expected = base64.b64encode(hmac.new(secret.encode(), raw, hashlib.sha256).digest()).decode()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(401, "Invalid LINE signature")
    try:
        payload = json.loads(raw)
        events = payload.get("events", []) if isinstance(payload, dict) else None
        if not isinstance(events, list) or len(events) > 100:
            raise ValueError("invalid events")
    except (ValueError, TypeError):
        raise HTTPException(400, "Invalid webhook payload") from None
    inserted = 0
    for event in events:
        if not isinstance(event, dict):
            continue
        event_id = event.get("webhookEventId")
        if not isinstance(event_id, str) or not event_id or len(event_id) > 128:
            continue
        source = event.get("source") or {}
        message = event.get("message") or {}
        if not isinstance(source, dict):
            source = {}
        if not isinstance(message, dict):
            message = {}
        row = ChannelMessage(
            channel="line", event_id=event_id, message_id=message.get("id"),
            source_id=source.get("userId") or source.get("groupId") or source.get("roomId"),
            source_type=source.get("type"), direction="in",
            message_type=str(message.get("type") or event.get("type") or "unknown")[:24],
            body=message.get("text") if isinstance(message.get("text"), str) else None,
            metadata_json=event, status="queued", attempts=0, created_at=datetime.utcnow(),
        )
        nested = db.begin_nested()
        db.add(row)
        try:
            db.flush()
            nested.commit()
            inserted += 1
        except IntegrityError:
            nested.rollback()
            # Duplicate event is acknowledged, never queued twice or rolled back.
    db.commit()
    return {"accepted": inserted}
