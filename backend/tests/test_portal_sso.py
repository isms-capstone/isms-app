from base64 import b64decode
from datetime import datetime, timezone
import json
from uuid import uuid4

from jose import jwt
from sqlalchemy import select

from app.db.models.portal import PortalEmail
from app.db.models.product import ProductInstance
from app.db.models.ticket import Ticket
from app.db.models.work_category import TicketWorklog
from test_tickets import capture  # noqa: F401


def test_product_grant_intake_and_reply_scope(capture, monkeypatch, tmp_path):
    client, app, factory, context, other_org = capture
    with factory() as db:
        instance = db.get(ProductInstance, context["product_instance_id"])
        product_id = instance.product_id
    from app.api.deps import get_current_user
    actor = app.dependency_overrides[get_current_user]().id
    secret = "test-only-" * 5
    monkeypatch.setenv("POR_PRODUCTS", json.dumps({"exam": {
        "secret": secret, "product_id": product_id, "intake_user_id": actor,
        "origins": ["https://exam.example"],
    }}))
    now = int(datetime.now(timezone.utc).timestamp())

    def grant(**changes):
        claims = dict(iss="exam", aud="isms-portal", sub="external-user", jti=uuid4().hex,
                      iat=now, exp=now + 300, organization_id=context["organization_id"],
                      instance_id=context["product_instance_id"], module_id=context["module_id"],
                      name="Customer", email="customer@example.org",
                      source_url="https://exam.example/screen?private=1", exam_or_course_context="EX-42")
        return jwt.encode(claims | changes, secret, algorithm="HS256")

    base = "/api/v1/portal"
    assert client.post(base + "/sso-entry", data={"token": grant(exp=now-1)}).status_code == 401
    assert client.post(base + "/sso-entry", data={"token": grant(organization_id=other_org)}).status_code == 401
    token = grant()
    assert client.post(base + "/sso-entry", data={"token": token}).status_code == 200
    payload = {"token": token, "subject": "Exam problem"}
    png = b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a2ZkAAAAASUVORK5CYII=")
    from app.services import attachment_storage
    stored = {}

    def put(key, stream, size, mime):
        stored[key] = stream.read()
        assert len(stored[key]) == size

    monkeypatch.setattr(attachment_storage, "put_object", put)
    created = client.post(base + "/cases", data=payload,
                          files={"screenshot": ("capture.png", png, "image/png")})
    assert created.status_code == 201, created.text
    assert client.post(base + "/cases", data=payload).json() == created.json()
    with factory() as db:
        ticket = db.scalar(select(Ticket).where(Ticket.ticket_no == created.json()["ticket_no"]))
        assert ticket.source_url == "https://exam.example/screen"
        assert ticket.exam_or_course_context == "EX-42"
        ticket_id = ticket.id
        db.add(TicketWorklog(ticket_id=ticket.id, actor_id=actor, kind="internal_note",
                             is_internal=True, body="Staff only"))
        db.commit()
    assert list(stored.values())[0] == png  # original image; a thumbnail follows it
    with factory() as db:
        from app.db.models.sla import SlaClock
        ticket = db.get(Ticket, ticket_id)
        assert ticket.severity == "S3" and ticket.impact_scope == "single_user"
        assert db.scalar(select(SlaClock.id).where(SlaClock.ticket_id == ticket_id)) is not None
    reply = client.post(f"/api/v1/tickets/{ticket_id}/worklogs", json={
        "kind": "public_reply", "channel": "portal", "body": "Visible",
    })
    assert reply.status_code == 201, reply.text
    with factory() as db:
        assert db.get(PortalEmail, reply.json()["id"]).recipient == "customer@example.org"
        # POR-06: a portal reply notifies by e-mail even when the case came from another channel.
        db.get(Ticket, ticket_id).channel = "phone"
        db.commit()
    phone_reply = client.post(f"/api/v1/tickets/{ticket_id}/worklogs", json={
        "kind": "public_reply", "channel": "portal", "body": "Also visible",
    })
    assert phone_reply.status_code == 201, phone_reply.text
    with factory() as db:
        assert db.get(PortalEmail, phone_reply.json()["id"]).recipient == "customer@example.org"
        db.get(Ticket, ticket_id).channel = "portal"
        db.commit()
    labels = client.get(f"/api/v1/tickets/{ticket_id}").json()["labels"]
    assert labels["product_instance"] and labels["module"]
    assert [r["body"] for r in client.post(base + "/status", data={"token": token}).json()[0]["replies"]] == ["Visible", "Also visible"]
    assert client.post(base + "/status", data={"token": grant(sub="someone-else")}).json() == []
