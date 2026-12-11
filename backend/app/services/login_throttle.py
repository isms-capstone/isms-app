"""NFR-07: limit failed staff sign-ins per account so passwords cannot be guessed at speed.

Counts live in the database (shared by every API worker) in the same table the portal
uses, under a separate "staff:" bucket. Only failures count; a correct password resets
the account's counter, so normal use is never slowed down.
"""
import hashlib
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from app.db.models.portal import PortalLoginThrottle

WINDOW_SECONDS = 300  # failures are summed over the last 5 one-minute windows
MAX_FAILURES = 5
KEEP_MINUTES = 10  # must stay above the 5-minute span; shared with the portal cleanup


def _bucket(username: str) -> str:
    return hashlib.sha256(f"staff:{username.strip().lower()}".encode()).hexdigest()


def _window(now: datetime | None) -> int:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return int(now.timestamp()) // 60  # one-minute windows, the same unit the portal uses


def _too_many() -> HTTPException:
    return HTTPException(
        429,
        f"เข้าสู่ระบบผิดเกิน {MAX_FAILURES} ครั้ง กรุณารอ 5 นาทีแล้วลองใหม่",
        headers={"Retry-After": str(WINDOW_SECONDS)},
    )


def check(db, username: str, now: datetime | None = None) -> None:
    """Refuse before the password is checked once the account is locked for this window."""
    window = _window(now)
    attempts = db.scalar(select(func.coalesce(func.sum(PortalLoginThrottle.attempts), 0)).where(
        PortalLoginThrottle.bucket_key == _bucket(username),
        PortalLoginThrottle.window > window - WINDOW_SECONDS // 60))
    if attempts >= MAX_FAILURES:
        raise _too_many()


def record_failure(db, username: str, now: datetime | None = None) -> None:
    key, window = _bucket(username), _window(now)
    db.execute(delete(PortalLoginThrottle).where(PortalLoginThrottle.window < window - KEEP_MINUTES))
    try:
        with db.begin_nested():
            db.add(PortalLoginThrottle(bucket_key=key, window=window, attempts=0))
            db.flush()
    except IntegrityError:
        pass
    match = (PortalLoginThrottle.bucket_key == key, PortalLoginThrottle.window == window)
    db.execute(update(PortalLoginThrottle).where(*match).values(attempts=PortalLoginThrottle.attempts + 1))
    db.commit()


def reset(db, username: str) -> None:
    db.execute(delete(PortalLoginThrottle).where(PortalLoginThrottle.bucket_key == _bucket(username)))
    db.commit()
