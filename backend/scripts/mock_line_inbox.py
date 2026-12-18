"""Insert synthetic LINE events into the local inbox; never calls LINE services.

Run inside the backend container after migration:
    python scripts/mock_line_inbox.py --count 3
"""
import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

# Support both `python scripts/mock_line_inbox.py` and `python -m ...` from
# the backend working directory/container.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.db.models.channel_message import ChannelMessage
from app.db.session import SessionLocal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=3, choices=range(1, 11))
    parser.add_argument("--source", default="U_MOCK_ISMS_DEMO")
    args = parser.parse_args()
    now = datetime.utcnow()
    batch = uuid4().hex[:10]
    with SessionLocal() as db:
        rows = []
        for i in range(args.count):
            event_id = f"mock-{batch}-{i}"
            if db.scalar(select(ChannelMessage.id).where(
                    ChannelMessage.channel == "line", ChannelMessage.event_id == event_id)):
                continue
            event = {
                "type": "message", "mode": "active", "webhookEventId": event_id,
                "timestamp": int((now - timedelta(seconds=(args.count - i) * 5)).timestamp() * 1000),
                "source": {"type": "user", "userId": args.source},
                "message": {"id": f"mock-message-{batch}-{i}", "type": "text",
                            "text": f"[MOCK LINE] ทดสอบข้อความ {i + 1} ชุด {batch}"},
            }
            rows.append(ChannelMessage(channel="line", event_id=event_id,
                message_id=event["message"]["id"], source_id=args.source, source_type="user",
                direction="in", message_type="text", body=event["message"]["text"],
                metadata_json=event, status="queued", attempts=0,
                created_at=now - timedelta(seconds=(args.count - i) * 5)))
        db.add_all(rows); db.commit()
    print(f"Queued {len(rows)} synthetic LINE events for {args.source}; no LINE API called.")
    print("The worker will create an unlinked-customer case and append messages within the 10-minute window.")


if __name__ == "__main__":
    main()
