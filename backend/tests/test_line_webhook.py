import base64
import hashlib
import hmac
import json
from time import perf_counter

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.v1.endpoints.line_webhook import router
from app.db.base_class import Base
from app.db.models.channel_message import ChannelMessage
from app.db.session import get_db


def test_webhook_signature_dedup_and_fast_ack(monkeypatch):
    secret = "unit-test-channel-secret"
    monkeypatch.setattr("app.api.v1.endpoints.line_webhook.settings.LINE_CHANNEL_SECRET", secret)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    ChannelMessage.__table__.create(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    app = FastAPI(); app.include_router(router, prefix="/api/v1")

    def db_dep():
        with Session() as db:
            yield db
    app.dependency_overrides[get_db] = db_dep
    event = {"type":"message", "webhookEventId":"event-unique-001", "source":{"type":"user","userId":"U123"},
             "message":{"id":"M123","type":"text","text":"hello"}}
    body = json.dumps({"events":[event]}).encode()
    sig = base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()
    with TestClient(app) as client:
        assert client.post("/api/v1/webhooks/line", content=body, headers={"x-line-signature":"bad"}).status_code == 401
        assert client.post("/api/v1/webhooks/line", content=body).status_code == 401
        started = perf_counter()
        assert client.post("/api/v1/webhooks/line", content=body, headers={"x-line-signature":sig}).json() == {"accepted":1}
        assert perf_counter() - started < 3
        assert client.post("/api/v1/webhooks/line", content=body, headers={"x-line-signature":sig}).json() == {"accepted":0}
    with Session() as db:
        assert db.scalar(select(func.count()).select_from(ChannelMessage)) == 1
        stored = db.scalar(select(ChannelMessage))
        assert stored.body == "hello" and stored.source_id == "U123" and stored.status == "queued"
        assert stored.metadata_json == event
