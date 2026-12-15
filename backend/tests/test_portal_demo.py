"""Explicit local-only Demo with existing registry contacts; no source auth bypass in production."""
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.db.models.customer import Contact, ChannelIdentity
from app.db.models.product import ProductInstance
from app.db.models.portal import PortalOutbox
from test_tickets import capture  # noqa: F401

BASE="/api/v1/portal"


@pytest.fixture
def demo(capture,monkeypatch):
    monkeypatch.setattr(settings,"APP_ENV","local")
    monkeypatch.setattr(settings,"PORTAL_DEMO_ENABLED",True)
    monkeypatch.delenv("PORTAL_DIRECTORIES",raising=False)
    client,_,factory,data,_=capture
    with factory() as db:
        product=db.get(ProductInstance,data["product_instance_id"]).product_id
        db.add(ChannelIdentity(contact_id=data["contact_id"],channel_type="email",value="demo@example.org"))
        db.commit()
    return client,factory,data,product


def enter(demo,**changes):
    client,_,_,product=demo
    return client.post(f"{BASE}/demo-login",json={"product":f"product-{product}","email":"demo@example.org",**changes})


def test_demo_email_login_and_product_bound_case_access(demo):
    client,factory,data,product=demo
    assert client.get(f"{BASE}/login-products").json()["demo_enabled"] is True
    result=enter(demo)
    assert result.status_code==200,result.text
    assert result.json()["max_age"]==3600
    headers={"X-Portal-Session":result.json()["session"]}
    me=client.get(f"{BASE}/me",headers=headers)
    assert me.status_code==200 and me.json()["demo"] is True
    assert {p["id"] for p in me.json()["products"]}=={product}
    assert client.post(f"{BASE}/me/cases",headers=headers,data={"subject":"Demo case","product_instance_id":data["product_instance_id"]}).status_code==201
    with factory() as db:
        assert db.scalar(select(PortalOutbox)) is None


def test_unknown_or_unregistered_product_is_rejected(demo):
    assert enter(demo,email="unknown@example.org").status_code==401
    assert enter(demo,product="product-999999").status_code==401


def test_demo_cannot_use_another_organizations_system(demo):
    client,_,_,_=demo
    result=enter(demo)
    headers={"X-Portal-Session":result.json()["session"]}
    assert client.post(f"{BASE}/me/cases",headers=headers,data={"subject":"no","product_instance_id":999999}).status_code==422


@pytest.mark.parametrize("environment",["production","staging"])
def test_demo_never_authenticates_outside_local(demo,monkeypatch,environment):
    client,_,_,_=demo
    token=enter(demo).json()["session"]
    monkeypatch.setattr(settings,"APP_ENV",environment)
    assert enter(demo).status_code==404
    assert client.get(f"{BASE}/login-products").json()["demo_enabled"] is False
    assert client.get(f"{BASE}/me",headers={"X-Portal-Session":token}).status_code==401


def test_turning_demo_off_invalidates_demo_sessions(demo,monkeypatch):
    client,_,_,_=demo
    token=enter(demo).json()["session"]
    monkeypatch.setattr(settings,"PORTAL_DEMO_ENABLED",False)
    assert enter(demo).status_code==404
    assert client.get(f"{BASE}/me",headers={"X-Portal-Session":token}).status_code==401


def test_disabling_contact_or_system_invalidates_demo_session(demo):
    client,factory,data,_=demo
    token=enter(demo).json()["session"]
    with factory() as db:
        db.get(ProductInstance,data["product_instance_id"]).is_active=False
        db.commit()
    assert client.get(f"{BASE}/me",headers={"X-Portal-Session":token}).status_code==401


def test_ambiguous_email_is_not_silently_assigned_to_contact(demo):
    client,factory,data,_=demo
    with factory() as db:
        contact=Contact(organization_id=data["organization_id"],name="Another")
        db.add(contact);db.flush()
        db.add(ChannelIdentity(contact_id=contact.id,channel_type="email",value="demo@example.org"))
        db.commit()
    assert enter(demo).status_code==409
