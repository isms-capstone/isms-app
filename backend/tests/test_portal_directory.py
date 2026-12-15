"""Product/password authentication and Product-scoped Portal access."""
import json
from datetime import datetime, timezone, timedelta

import pytest
from jose import jwt
from sqlalchemy import select

from app.core.config import settings
from app.db.models.portal import PortalMagicLink, PortalOutbox, PortalLoginThrottle
from app.db.models.product import ProductInstance
from app.services import portal_access
from portal_auth_fixture import directory  # noqa: F401
from test_tickets import capture  # noqa: F401

BASE="/api/v1/portal"


def login(env, **changes):
    return env["client"].post(f"{BASE}/login",json={"product":"geta","username":"same-user","password":env["state"]["password"],**changes})


def test_password_authentication_creates_scoped_session_without_email(directory):
    e=directory; result=login(e)
    assert result.status_code==200,result.text
    headers={"X-Portal-Session":result.json()["session"]}
    me=e["client"].get(f"{BASE}/me",headers=headers)
    assert me.status_code==200 and len(me.json()["systems"])==1
    request=e["state"]["calls"][0]
    assert request.url.path=="/authenticate"
    assert request.headers["X-App-ID"]=="isms-test" and request.headers["X-App-Secret"]=="test-only-app-secret"
    assert json.loads(request.content)=={"username":"same-user","password":"test-only-password"}
    claims=jwt.get_unverified_claims(result.json()["session"])
    assert claims["auth_method"]=="product_password"
    assert "test-only-password" not in json.dumps(claims) and "test-only-app-secret" not in result.text
    with e["factory"]() as db:
        assert db.scalar(select(PortalMagicLink)) is None and db.scalar(select(PortalOutbox)) is None
    created=e["client"].post(f"{BASE}/me/cases",headers=headers,data={"subject":"Password flow","product_instance_id":e["data"]["product_instance_id"]})
    assert created.status_code==201,created.text


def test_wrong_password_never_authenticates(directory):
    result=login(directory,password="wrong-password")
    assert result.status_code==401 and "wrong-password" not in result.text


def test_password_change_uses_current_source_password(directory):
    e=directory; old=e["state"]["password"]
    e["state"]["password"]="new-password"
    assert login(e,password=old).status_code==401
    assert login(e,password="new-password").status_code==200


def test_password_is_not_trimmed(directory):
    directory["state"]["password"]=" spaces are part of this password "
    assert login(directory).status_code==200
    assert json.loads(directory["state"]["calls"][0].content)["password"]==directory["state"]["password"]


@pytest.mark.parametrize("status",[302,500])
def test_source_failure_or_redirect_does_not_create_session(directory,status):
    directory["state"]["status"]=status
    result=login(directory)
    assert result.status_code==503 and "session" not in result.json()


def test_timeout_fails_closed(directory):
    directory["state"]["timeout"]=True
    assert login(directory).status_code==503


@pytest.mark.parametrize("field,value",[("active",False),("organization_id","unmapped")])
def test_disabled_or_unmapped_account_is_rejected(directory,field,value):
    directory["state"]["user"][field]=value
    assert login(directory).status_code==401


def test_invalid_payload_never_echoes_password(directory):
    secret="never-echo-this-password"
    for payload in ({"product":"geta","username":"","password":secret},
                    {"product":"geta","username":"user","password":secret*100},
                    [secret]):
        result=directory["client"].post(f"{BASE}/login",json=payload)
        assert result.status_code==422 and secret not in result.text


def test_login_rate_limit(directory):
    for _ in range(3): assert login(directory,password="bad").status_code==401
    assert login(directory).status_code==429
    assert len(directory["state"]["calls"])==3


def test_sessions_are_invalidated_when_source_account_disabled(directory):
    result=login(directory)
    directory["state"]["user"]["active"]=False
    assert directory["client"].get(f"{BASE}/me",headers={"X-Portal-Session":result.json()["session"]}).status_code==401


def test_selected_product_limits_list_detail_and_creation(directory,monkeypatch):
    e=directory;c=e["client"];data=e["data"]
    second=c.post("/api/v1/products",json={"code":"logbook","name":"Logbook"}).json()
    instance=c.post(f"/api/v1/organizations/{data['organization_id']}/products/{second['id']}/instances",json={"code":"log","name":"Logbook","version":"1","environment":"production","url":"https://log.example.org"}).json()
    outside=c.post("/api/v1/tickets",json={**data,"product_instance_id":instance["id"],"module_id":None,"category_id":None,"subject":"Other Product","channel":"phone"})
    assert outside.status_code==201,outside.text
    first=login(e)
    headers={"X-Portal-Session":first.json()["session"]}
    assert c.get(f"{BASE}/me/cases/{outside.json()['ticket_no']}",headers=headers).status_code==404
    assert c.post(f"{BASE}/me/cases",headers=headers,data={"subject":"no","product_instance_id":instance["id"]}).status_code==422
    # Same username in another selected Product gets that Product's session.
    e["config"]["logbook"]={**e["config"]["geta"],"product_id":second["id"],"name":"Logbook"}
    monkeypatch.setenv("PORTAL_DIRECTORIES",json.dumps(e["config"]))
    other=login(e,product="logbook")
    assert other.status_code==200
    me=c.get(f"{BASE}/me",headers={"X-Portal-Session":other.json()["session"]}).json()
    assert me["product"]=="Logbook" and {x["id"] for x in me["systems"]}=={instance["id"]}


def test_magic_links_and_old_sessions_are_disabled(directory):
    c=directory["client"]
    for route in ("magic-link","magic-link/verify","product-magic-link"):
        assert c.post(f"{BASE}/{route}",json={"email":"verified@example.org","token":"old"}).status_code==410
    claims={"type":"portal","sub":str(directory["data"]["contact_id"]),"org":directory["data"]["organization_id"],"exp":datetime.now(timezone.utc)+timedelta(hours=1)}
    old=jwt.encode(claims,settings.SECRET_KEY,algorithm="HS256")
    assert c.get(f"{BASE}/me",headers={"X-Portal-Session":old}).status_code==401


def test_missing_auth_endpoint_is_not_a_fake_login(directory,monkeypatch):
    config=directory["config"]
    config["geta"].pop("auth_url")
    monkeypatch.setenv("PORTAL_DIRECTORIES",json.dumps(config))
    products=directory["client"].get(f"{BASE}/login-products").json()["products"]
    assert products[0]["ready"] is False
    assert login(directory).status_code==503
