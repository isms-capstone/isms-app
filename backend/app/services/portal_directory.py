"""Server-to-server product directory adapter; no product passwords are stored.

The JSON contract here is an ISMS integration contract, not an assertion that
GETA/GetX/Logbook already implement it. See docs/PORTAL-UPDATE.md.
"""
from concurrent.futures import ThreadPoolExecutor

import json
import os
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StrictBool, ValidationError
from sqlalchemy import select

from app.db.models.customer import Organization
from app.db.models.master_data import Product
from app.db.models.product import ProductInstance


UNAVAILABLE = "เชื่อมต่อระบบผลิตภัณฑ์ไม่ได้ชั่วคราว กรุณาลองใหม่ภายหลัง"


class DirectoryConfig(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    product_id: int = Field(gt=0)
    lookup_url: str
    app_id: str = Field(min_length=1)
    app_secret: str = Field(min_length=1)
    organization_map: dict[str, int]


class DirectoryUser(BaseModel):
    model_config = ConfigDict(extra="ignore")
    subject: str = Field(min_length=1, max_length=255)
    organization_id: str = Field(min_length=1, max_length=255)
    name: str = Field(min_length=1, max_length=255)
    email: EmailStr
    active: StrictBool


def configurations():
    try:
        raw = json.loads(os.getenv("PORTAL_DIRECTORIES") or "{}")
        if not isinstance(raw, dict):
            raise ValueError()
        configs = {key: DirectoryConfig.model_validate(value) for key, value in raw.items()}
        for key, config in configs.items():
            url = urlsplit(config.lookup_url)
            if (not key or len(key) > 50 or not key.isascii()
                    or not all(c.isalnum() or c in "-_" for c in key)
                    or url.scheme != "https" or not url.hostname or url.username or url.password
                    or url.query or url.fragment):
                raise ValueError()
        return configs
    except (ValueError, TypeError, ValidationError):
        # Never expose configuration (it contains credentials) to the browser.
        raise HTTPException(503, UNAVAILABLE) from None


def public_products(db):
    configs = configurations()
    by_product = {}
    for key, config in configs.items():
        by_product.setdefault(config.product_id, (key, config))
    products = db.scalars(select(Product).where(Product.is_active.is_(True)).order_by(Product.name)).all()
    return [{"key": by_product[product.id][0] if product.id in by_product else f"product-{product.id}",
             "name": by_product[product.id][1].name if product.id in by_product else product.name,
             "ready": product.id in by_product} for product in products]


def eligible(db, organization_id, product_id):
    org = db.get(Organization, organization_id)
    product = db.get(Product, product_id)
    return bool(org and org.is_active and product and product.is_active and db.scalar(
        select(ProductInstance.id).where(ProductInstance.organization_id == organization_id,
                                         ProductInstance.product_id == product_id,
                                         ProductInstance.is_active.is_(True)).limit(1)))


def fetch_user(config, login):
    try:
        # No redirects: a directory must never redirect our App Secret elsewhere.
        with httpx.Client(timeout=5.0, follow_redirects=False, trust_env=False) as client:
            response = client.post(config.lookup_url, headers={
                "X-App-ID": config.app_id, "X-App-Secret": config.app_secret,
                "Cache-Control": "no-store",
            }, json={"login": login})
        if response.status_code == 404:
            return None
        if response.status_code != 200 or len(response.content) > 65536:
            raise ValueError()
        user = DirectoryUser.model_validate(response.json())
    except (httpx.HTTPError, ValueError, ValidationError):
        raise HTTPException(503, UNAVAILABLE) from None
    return user


def lookup(db, key, login):
    config = configurations().get(key)
    if not config:
        raise HTTPException(422, "กรุณาเลือกผลิตภัณฑ์ที่เปิดให้บริการ")
    user = fetch_user(config, login)
    if user is None:
        return None
    organization_id = config.organization_map.get(user.organization_id)
    if not user.active or not organization_id or not eligible(db, organization_id, config.product_id):
        return None
    return config, user, organization_id


def lookup_email(db, email):
    """Search configured Products without exposing membership before email proof.

    Network requests run in parallel; database reads remain on the caller thread.
    A failing source aborts the request rather than granting partial/stale access.
    """
    configs = configurations()
    if len(configs) > 8:
        raise HTTPException(503, UNAVAILABLE)
    with ThreadPoolExecutor(max_workers=8) as executor:
        pending = [(key, config, executor.submit(fetch_user, config, email)) for key, config in configs.items()]
        results = []
        for key, config, future in pending:
            user = future.result()
            if not user or str(user.email).lower() != email.lower() or not user.active:
                continue
            organization_id = config.organization_map.get(user.organization_id)
            if organization_id and eligible(db, organization_id, config.product_id):
                results.append((key, config, user, organization_id))
        return results
