"""Product authentication HTTP mock. No live accounts or credentials."""
import json

import httpx
import pytest
from sqlalchemy import select

from app.db.models.customer import Contact, ChannelIdentity
from app.db.models.product import ProductInstance
from app.services import portal_directory
from test_tickets import capture  # noqa: F401


@pytest.fixture
def directory(capture, monkeypatch):
    client, app, factory, data, other = capture
    with factory() as db:
        product = db.get(ProductInstance, data["product_instance_id"]).product_id
    configs = {"geta": {"name":"GETA", "product_id":product,
        "auth_url":"https://directory.example.test/authenticate", "lookup_url":"https://directory.example.test/lookup",
        "app_id":"isms-test", "app_secret":"test-only-app-secret", "organization_map":{"school-1":data["organization_id"]}}}
    monkeypatch.setenv("PORTAL_DIRECTORIES", json.dumps(configs))
    state = {"password":"test-only-password", "status":200, "calls":[],
             "user":{"subject":"user-123","organization_id":"school-1","name":"Customer", "email":"verified@example.org","active":True}}
    original = httpx.Client

    def handler(request):
        state["calls"].append(request)
        if state.get("timeout"):
            raise httpx.ReadTimeout("timeout", request=request)
        body = json.loads(request.content)
        if state["status"] != 200:
            return httpx.Response(state["status"], json={"error":"source failed"})
        auth = request.url.path.endswith("authenticate")
        if auth and body.get("password") != state["password"]:
            return httpx.Response(401, json={"error":"invalid"})
        username = body.get("username") if auth else body.get("login")
        if username == "same-user":
            return httpx.Response(200, json=state["user"])
        with factory() as db:
            contact = db.scalar(select(Contact).join(ChannelIdentity).where(ChannelIdentity.channel_type=="email", ChannelIdentity.value==username))
            if contact:
                return httpx.Response(200,json={"subject":f"contact-{contact.id}","organization_id":"school-1", "name":contact.name,"email":username,"active":contact.is_active})
        return httpx.Response(404,json={"error":"absent"})

    monkeypatch.setattr(portal_directory.httpx,"Client",lambda **kwargs: original(**kwargs,transport=httpx.MockTransport(handler)))
    return {"capture":capture,"client":client,"factory":factory,"data":data,"config":configs,"state":state}
