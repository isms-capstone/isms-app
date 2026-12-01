"""Directory -> emailed one-time link -> scoped customer session -> case intake."""
import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import select

from app.db.models.portal import PortalMagicLink, PortalOutbox
from app.db.models.product import ProductInstance
from app.services import portal_directory
from test_tickets import capture  # noqa: F401

BASE = "/api/v1/portal"


@pytest.fixture
def directory(capture, monkeypatch):
    client, app, factory, data, other = capture
    with factory() as db:
        product_id = db.get(ProductInstance, data["product_instance_id"]).product_id
    config = {"geta": {"name": "GETA", "product_id": product_id,
                       "lookup_url": "https://directory.example.test/lookup", "app_id": "isms-test",
                       "app_secret": "test-only-secret", "organization_map": {"school-1": data["organization_id"]}}}
    monkeypatch.setenv("PORTAL_DIRECTORIES", json.dumps(config))
    state = {"user": {"subject": "user-123", "organization_id": "school-1", "name": "Directory user",
                       "email": "verified@example.org", "active": True}, "calls": [], "status": 200}
    original = httpx.Client

    def handle(request):
        state["calls"].append(request)
        if state.get("timeout"):
            raise httpx.ReadTimeout("timeout", request=request)
        return httpx.Response(state["status"], json=state["user"])

    monkeypatch.setattr(portal_directory.httpx, "Client", lambda **kw: original(
        **kw, transport=httpx.MockTransport(handle)))
    return client, factory, data, config, state


def queued_token(factory):
    with factory() as db:
        mail = db.scalar(select(PortalOutbox).order_by(PortalOutbox.id.desc()))
        url = next(line for line in mail.body.splitlines() if line.startswith("http"))
        return parse_qs(urlsplit(url).query)["token"][0], mail.recipient


def request_link(client, login="same-user"):
    return client.post(f"{BASE}/product-magic-link", json={"product": "geta", "login": login})


def test_directory_end_to_end_no_password_or_token_disclosure(directory):
    client, factory, data, _, state = directory
    products = client.get(f"{BASE}/login-products").json()
    assert products == {"products": [{"key": "geta", "name": "GETA", "ready": True}], "registry_login": False}
    result = request_link(client)
    assert result.status_code == 202
    assert set(result.json()) == {"message"}
    assert "verified@example.org" not in result.text and "secret" not in result.text
    request = state["calls"][0]
    assert request.headers["X-App-ID"] == "isms-test"
    assert request.headers["X-App-Secret"] == "test-only-secret"
    assert json.loads(request.content) == {"login": "same-user"}
    token, recipient = queued_token(factory)
    assert recipient == "verified@example.org"
    with factory() as db:
        row = db.scalar(select(PortalMagicLink))
        assert row.directory_key == "geta" and row.directory_subject == "user-123"
        assert row.token_hash != token
    verified = client.post(f"{BASE}/magic-link/verify", json={"token": token})
    assert verified.status_code == 200, verified.text
    headers = {"X-Portal-Session": verified.json()["session"]}
    me = client.get(f"{BASE}/me", headers=headers)
    assert me.status_code == 200, me.text
    assert len(me.json()["systems"]) == 1 and me.json()["product"]
    created = client.post(f"{BASE}/me/cases", headers=headers, data={
        "subject": "Directory flow", "product_instance_id": data["product_instance_id"]})
    assert created.status_code == 201, created.text
    assert client.get(f"{BASE}/me/cases", headers=headers).json()[0]["ticket_no"] == created.json()["ticket_no"]
    assert client.post(f"{BASE}/magic-link/verify", json={"token": token}).status_code == 401
    state["user"]["active"] = False
    assert client.get(f"{BASE}/me", headers=headers).status_code == 401


@pytest.mark.parametrize("change", ["inactive", "email", "subject", "organization", "timeout"])
def test_link_rechecks_directory_before_sign_in(directory, change):
    client, factory, _, _, state = directory
    assert request_link(client).status_code == 202
    token, _ = queued_token(factory)
    if change == "inactive": state["user"]["active"] = False
    elif change == "email": state["user"]["email"] = "changed@example.org"
    elif change == "subject": state["user"]["subject"] = "replacement-user"
    elif change == "organization": state["user"]["organization_id"] = "other-school"
    else: state["timeout"] = True
    result = client.post(f"{BASE}/magic-link/verify", json={"token": token})
    assert result.status_code == (503 if change == "timeout" else 401)
    with factory() as db:
        assert db.scalar(select(PortalMagicLink)).used_at is None


@pytest.mark.parametrize("status", [302, 401, 500])
def test_directory_failure_does_not_queue_link_or_leak_secrets(directory, status):
    client, factory, _, _, state = directory
    state["status"] = status
    result = request_link(client)
    assert result.status_code == 503 and "test-only-secret" not in result.text
    with factory() as db:
        assert db.scalar(select(PortalOutbox)) is None


def test_unknown_user_and_inactive_user_same_response_and_request_throttle(directory):
    client, factory, _, _, state = directory
    state["status"] = 404
    unknown = request_link(client)
    state["status"] = 200
    state["user"]["active"] = False
    assert request_link(client).json() == unknown.json()
    assert request_link(client).status_code == 202
    assert request_link(client).status_code == 429
    assert len(state["calls"]) == 3
    with factory() as db:
        assert db.scalar(select(PortalOutbox)) is None


def test_no_email_override_and_no_registry_bypass(directory):
    client, factory, _, _, _ = directory
    result = client.post(f"{BASE}/product-magic-link", json={
        "product": "geta", "login": "same-user", "email": "attacker@example.org"})
    assert result.status_code == 202
    assert queued_token(factory)[1] == "verified@example.org"
    assert client.post(f"{BASE}/magic-link", json={"email": "verified@example.org"}).status_code == 202


def test_product_boundary_for_list_detail_create_and_organization_scope(directory):
    client, factory, data, _, state = directory
    second = client.post("/api/v1/products", json={"code": "another", "name": "Another"}).json()
    system_response = client.post(f"/api/v1/organizations/{data['organization_id']}/products/{second['id']}/instances",
                         json={"code": "another", "name": "Other system", "version": "1",
                               "url": "https://other.example.org", "environment": "production"})
    assert system_response.status_code == 201, system_response.text
    system = system_response.json()
    outside = client.post("/api/v1/tickets", json={**data, "product_instance_id": system["id"],
                           "module_id": None, "category_id": None, "subject": "Other product", "channel": "phone"})
    assert outside.status_code == 201, outside.text
    assert request_link(client).status_code == 202
    token, _ = queued_token(factory)
    session = client.post(f"{BASE}/magic-link/verify", json={"token": token}).json()["session"]
    headers = {"X-Portal-Session": session}
    # Grant org visibility; it must still stay within the selected product.
    from app.db.models.customer import Contact
    with factory() as db:
        link = db.scalar(select(PortalMagicLink))
        db.get(Contact, link.contact_id).portal_scope = "organization"
        db.commit()
    assert len(client.get(f"{BASE}/me", headers=headers).json()["systems"]) == 1
    assert client.get(f"{BASE}/me/cases", headers=headers).json() == []
    assert client.get(f"{BASE}/me/cases/{outside.json()['ticket_no']}", headers=headers).status_code == 404
    assert client.post(f"{BASE}/me/cases", headers=headers, data={
        "subject": "Cross product", "product_instance_id": system["id"]}).status_code == 422


def test_same_username_in_two_products_is_separate_identity(directory, monkeypatch):
    client, factory, data, config, state = directory
    second = client.post("/api/v1/products", json={"code": "logbook", "name": "Logbook"}).json()
    instance = client.post(f"/api/v1/organizations/{data['organization_id']}/products/{second['id']}/instances",
                json={"code": "log", "name": "Logbook", "version": "1",
                      "url": "https://log.example.org", "environment": "production"})
    assert instance.status_code == 201, instance.text
    config["logbook"] = {**config["geta"], "name": "Logbook", "product_id": second["id"]}
    monkeypatch.setenv("PORTAL_DIRECTORIES", json.dumps(config))
    assert request_link(client).status_code == 202
    first, _ = queued_token(factory)
    state["user"]["email"] = "logbook-user@example.org"
    assert client.post(f"{BASE}/product-magic-link", json={"product": "logbook", "login": "same-user"}).status_code == 202
    second_token, _ = queued_token(factory)
    with factory() as db:
        links = db.scalars(select(PortalMagicLink)).all()
        assert len({row.contact_id for row in links}) == 2
    session = client.post(f"{BASE}/magic-link/verify", json={"token": second_token})
    assert session.status_code == 200
    assert first != second_token


def test_malformed_configuration_and_payload_fail_closed(directory, monkeypatch):
    client, factory, _, config, state = directory
    state["user"]["active"] = "true"
    assert request_link(client).status_code == 503
    config["geta"]["lookup_url"] = "http://directory.example.test/lookup"
    monkeypatch.setenv("PORTAL_DIRECTORIES", json.dumps(config))
    result = client.get(f"{BASE}/login-products")
    assert result.status_code == 503 and "secret" not in result.text


def test_existing_signed_product_entry_still_creates_scoped_session(directory, monkeypatch):
    from datetime import datetime, timezone

    from jose import jwt

    client, factory, data, config, state = directory
    secret = "test-only-sso-secret-" * 3
    monkeypatch.setenv("POR_PRODUCTS", json.dumps({"geta": {
        "secret": secret, "product_id": config["geta"]["product_id"],
        "origins": ["https://geta.example.org"],
    }}))
    now = int(datetime.now(timezone.utc).timestamp())
    token = jwt.encode({"iss": "geta", "aud": "isms-portal", "sub": "sso-user",
                        "jti": "unique-entry-test-123", "iat": now, "exp": now + 120,
                        "organization_id": data["organization_id"], "instance_id": data["product_instance_id"],
                        "module_id": data["module_id"], "name": "SSO user", "email": "sso@example.org",
                        "source_url": "https://geta.example.org/support"}, secret, algorithm="HS256")
    result = client.post(f"{BASE}/session", data={"token": token})
    assert result.status_code == 200, result.text
    state["status"] = 500  # signed Product entry does not depend on the directory endpoint
    me = client.get(f"{BASE}/me", headers={"X-Portal-Session": result.json()["session"]})
    assert me.status_code == 200 and len(me.json()["systems"]) == 1
    assert state["calls"] == []


def test_portal_status_filters_keep_resolved_and_closed_separate(directory):
    from app.db.models.ticket import Ticket

    client, factory, data, _, _ = directory
    assert request_link(client).status_code == 202
    token, _ = queued_token(factory)
    session = client.post(f"{BASE}/magic-link/verify", json={"token": token}).json()["session"]
    headers = {"X-Portal-Session": session}
    numbers = {}
    for status in ("NEW", "RESOLVED", "CLOSED", "DUPLICATE"):
        created = client.post(f"{BASE}/me/cases", headers=headers,
                              data={"subject": status, "product_instance_id": data["product_instance_id"]})
        assert created.status_code == 201, created.text
        number = created.json()["ticket_no"]
        with factory() as db:
            db.scalar(select(Ticket).where(Ticket.ticket_no == number)).status = status
            db.commit()
        numbers[status] = number
    for value, expected in (("open", ["NEW"]), ("resolved", ["RESOLVED"]),
                            ("closed", ["CLOSED", "DUPLICATE"]), ("all", list(numbers))):
        rows = client.get(f"{BASE}/me/cases?status={value}", headers=headers).json()
        assert {row["ticket_no"] for row in rows} == {numbers[status] for status in expected}


def test_catalog_visible_without_directory_but_product_login_stays_disabled(capture, monkeypatch):
    client, _, factory, data, _ = capture
    monkeypatch.delenv("PORTAL_DIRECTORIES", raising=False)
    with factory() as db:
        instance = db.get(ProductInstance, data["product_instance_id"])
        product_id = instance.product_id
    response = client.get(f"{BASE}/login-products")
    assert response.status_code == 200
    product = next(row for row in response.json()["products"] if row["key"] == f"product-{product_id}")
    assert product["ready"] is False and response.json()["registry_login"] is True
    assert client.post(f"{BASE}/product-magic-link", json={"product": product["key"], "login": "someone"}).status_code == 422


def test_shared_email_login_collects_products_and_preserves_boundaries(directory, monkeypatch):
    from app.db.models.ticket import Ticket
    client, factory, data, config, state = directory
    second = client.post("/api/v1/products", json={"code": "shared-logbook", "name": "Shared Logbook"}).json()
    instance = client.post(f"/api/v1/organizations/{data['organization_id']}/products/{second['id']}/instances",
        json={"code": "shared-log", "name": "Shared Logbook", "version": "1", "url": "https://log.example.org", "environment": "production"})
    assert instance.status_code == 201, instance.text
    config["logbook"] = {**config["geta"], "name": "Logbook", "product_id": second["id"]}
    monkeypatch.setenv("PORTAL_DIRECTORIES", json.dumps(config))
    sent = client.post(f"{BASE}/magic-link", json={"email": "verified@example.org"})
    assert sent.status_code == 202 and "verified@example.org" not in sent.text
    assert "dev_links" not in sent.json()
    token, _ = queued_token(factory)
    with factory() as db:
        links = db.scalars(select(PortalMagicLink)).all()
        assert len(links) == 1 and len(links[0].directory_contexts) == 2
    result = client.post(f"{BASE}/magic-link/verify", json={"token": token})
    assert result.status_code == 200, result.text
    assert len(result.json()["session"]) < 3800
    headers = {"X-Portal-Session": result.json()["session"]}
    me = client.get(f"{BASE}/me", headers=headers)
    assert me.status_code == 200, me.text
    assert {p["id"] for p in me.json()["products"]} == {config["geta"]["product_id"], second["id"]}
    assert me.json()["product"] is None
    created = client.post(f"{BASE}/me/cases", headers=headers, data={"subject": "Logbook case", "product_instance_id": instance.json()["id"]})
    assert created.status_code == 201, created.text
    assert len(client.get(f"{BASE}/me/cases?product_id={second['id']}", headers=headers).json()) == 1
    assert client.get(f"{BASE}/me/cases?product_id={config['geta']['product_id']}", headers=headers).json() == []
    assert client.get(f"{BASE}/me/cases?product_id=99999", headers=headers).status_code == 403
    state["user"]["active"] = False
    assert client.get(f"{BASE}/me", headers=headers).status_code == 401


def test_email_lookup_requires_matching_registered_email(directory):
    client, factory, _, _, state = directory
    response = client.post(f"{BASE}/magic-link", json={"email": "attacker@example.org"})
    assert response.status_code == 202
    with factory() as db:
        assert db.scalar(select(PortalOutbox)) is None


def test_shared_email_keeps_organizations_separate(directory, monkeypatch):
    client, factory, data, config, state = directory
    org = client.post("/api/v1/customers/organizations", json={"name": "Second email organization"}).json()
    product_id = config["geta"]["product_id"]
    instance = client.post(f"/api/v1/organizations/{org['id']}/products/{product_id}/instances",
        json={"code": "other-email", "name": "Other", "version": "1", "url": "https://other.example.org", "environment": "production"})
    assert instance.status_code == 201
    config["other-project"] = {**config["geta"], "organization_map": {"school-1": org["id"]}}
    monkeypatch.setenv("PORTAL_DIRECTORIES", json.dumps(config))
    assert client.post(f"{BASE}/magic-link", json={"email": "verified@example.org"}).status_code == 202
    with factory() as db:
        mails = db.scalars(select(PortalOutbox)).all()
        assert len(mails) == 2
        tokens = [parse_qs(urlsplit(next(line for line in mail.body.splitlines() if line.startswith("http"))).query)["token"][0] for mail in mails]
    names = set()
    for token in tokens:
        result = client.post(f"{BASE}/magic-link/verify", json={"token": token})
        assert result.status_code == 200, result.text
        headers = {"X-Portal-Session": result.json()["session"]}
        me = client.get(f"{BASE}/me", headers=headers)
        assert me.status_code == 200
        names.add(me.json()["organization"])
    assert len(names) == 2


def test_session_memberships_survive_link_cleanup_until_session_expiry(directory, monkeypatch):
    from datetime import timedelta
    from app.core.config import settings
    from app.services import portal_access
    client, factory, _, _, _ = directory
    monkeypatch.setattr(settings, "PORTAL_SESSION_HOURS", 72)
    assert client.post(f"{BASE}/magic-link", json={"email": "verified@example.org"}).status_code == 202
    token, _ = queued_token(factory)
    result = client.post(f"{BASE}/magic-link/verify", json={"token": token})
    assert result.status_code == 200
    with factory() as db:
        row = db.scalar(select(PortalMagicLink))
        used = row.used_at
        portal_access.purge_expired_links(db, now=used + timedelta(hours=36))
        assert db.scalar(select(PortalMagicLink)) is not None
        portal_access.purge_expired_links(db, now=used + timedelta(hours=74))
        assert db.scalar(select(PortalMagicLink)) is None
