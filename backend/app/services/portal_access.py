"""Product-verified Portal sessions. ISMS never persists Product passwords."""
import hashlib
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from jose import JWTError, jwt
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.db.models.customer import ChannelIdentity, Contact, Organization
from app.db.models.portal import PortalLoginThrottle, PortalMagicLink
from app.db.models.product import ProductInstance
from app.db.models.ticket import Ticket
from app.services import portal_directory

SESSION_TYPE = "portal"
EXPIRED = "เซสชันหมดอายุ กรุณาเข้าสู่ระบบใหม่"


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def issue_session(contact):
    return jwt.encode({"type": SESSION_TYPE, "sub": str(contact.id), "org": contact.organization_id,
                       "directory": getattr(contact, "_portal_directory", None),
                       "auth_method": getattr(contact, "_portal_auth_method", None),
                       "sso_product": getattr(contact, "_portal_sso_product_id", None),
                       "demo_product": getattr(contact, "_portal_demo_product", None),
                       "demo_email": getattr(contact, "_portal_demo_email", None),
                       "exp": datetime.now(timezone.utc) + timedelta(hours=1 if getattr(contact, "_portal_auth_method", None) == "demo_email" else settings.PORTAL_SESSION_HOURS)},
                      settings.SECRET_KEY, algorithm="HS256")


def session_response(contact):
    hours = 1 if getattr(contact, "_portal_auth_method", None) == "demo_email" else settings.PORTAL_SESSION_HOURS
    return {"session": issue_session(contact), "max_age": hours * 3600, "name": contact.name}


def contact_from_session(db, token):
    try:
        claims = jwt.decode(token or "", settings.SECRET_KEY, algorithms=["HS256"], options={"require_exp": True})
        if claims.get("type") != SESSION_TYPE:
            raise JWTError("wrong type")
        contact = db.get(Contact, int(claims["sub"]))
    except (JWTError, KeyError, TypeError, ValueError):
        raise HTTPException(401, EXPIRED) from None
    org = db.get(Organization, contact.organization_id) if contact else None
    if not contact or not contact.is_active or not org or not org.is_active or contact.organization_id != claims.get("org"):
        raise HTTPException(401, EXPIRED)
    if claims.get("auth_method") == "demo_email":
        product = claims.get("demo_product")
        email = claims.get("demo_email")
        if (not portal_directory.demo_enabled() or type(product) is not int or not isinstance(email, str)
                or not portal_directory.eligible(db, contact.organization_id, product)
                or not db.scalar(select(ChannelIdentity.id).where(ChannelIdentity.contact_id == contact.id,
                    ChannelIdentity.channel_type == "email", func.lower(ChannelIdentity.value) == email).limit(1))):
            raise HTTPException(401, EXPIRED)
        contact._portal_product_id = product
        contact._portal_demo = True
    elif claims.get("directory") and claims.get("auth_method") == "product_password":
        validate_directory(db, contact, claims["directory"])
    elif claims.get("sso_product"):
        value = claims["sso_product"]
        if not isinstance(value, int) or not portal_directory.eligible(db, contact.organization_id, value):
            raise HTTPException(401, EXPIRED)
        contact._portal_product_id = value
    else:
        # All old email/Magic Link sessions are intentionally invalidated.
        raise HTTPException(401, EXPIRED)
    return contact


def validate_directory(db, contact, context):
    if not isinstance(context, dict) or not all(isinstance(context.get(k), str) for k in ("key", "login", "subject", "email")):
        raise HTTPException(401, EXPIRED)
    if context["key"] not in portal_directory.configurations():
        raise HTTPException(401, EXPIRED)
    result = portal_directory.lookup(db, context["key"], context["login"])
    if not result:
        raise HTTPException(401, EXPIRED)
    config, user, org = result
    if user.subject != context["subject"] or org != contact.organization_id or str(user.email).lower() != context["email"]:
        raise HTTPException(401, EXPIRED)
    contact._portal_product_id = config.product_id


def product_id(contact):
    return getattr(contact, "_portal_product_id", None)


def product_ids(contact):
    value = product_id(contact)
    return [value] if value else []


def visible_cases(contact):
    query = select(Ticket).where(Ticket.organization_id == contact.organization_id,
        Ticket.status.not_in(("DRAFT", "CANCELLED")),
        Ticket.product_instance_id.in_(select(ProductInstance.id).where(ProductInstance.product_id.in_(product_ids(contact)))))
    if contact.portal_scope != "organization":
        query = query.where(Ticket.contact_id == contact.id)
    return query


def throttle_directory_request(db, key, login, now, per_account_limit=3):
    window = int(now.replace(tzinfo=timezone.utc).timestamp()) // 60
    # Keep 10 minutes: staff sign-in limits (login_throttle) share this table and look back 5.
    db.execute(delete(PortalLoginThrottle).where(PortalLoginThrottle.window < window - 10))
    for bucket, limit in (("all", 120), (f"{key}:{login}", per_account_limit)):
        bucket_key = hashlib.sha256(bucket.encode()).hexdigest()
        try:
            with db.begin_nested():
                db.add(PortalLoginThrottle(bucket_key=bucket_key, window=window, attempts=0))
                db.flush()
        except IntegrityError:
            pass
        match = (PortalLoginThrottle.bucket_key == bucket_key, PortalLoginThrottle.window == window)
        db.execute(update(PortalLoginThrottle).where(*match).values(attempts=PortalLoginThrottle.attempts + 1))
        attempts = db.scalar(select(PortalLoginThrottle.attempts).where(*match))
        if attempts > limit:
            db.commit()
            raise HTTPException(429, "เข้าสู่ระบบบ่อยเกินไป กรุณารอสักครู่แล้วลองใหม่")
    db.commit()


def password_login(db, key, username, password):
    from app.services.portal_intake import lock_organization, resolve_product_identity
    throttle_directory_request(db, key, username, utcnow())
    config, user, org = portal_directory.authenticate(db, key, username, password)
    lock_organization(db, org)
    contact = resolve_product_identity(db, org, key, user.subject, user.name, user.email)
    db.commit()
    contact._portal_auth_method = "product_password"
    contact._portal_directory = {"key": key, "login": username, "subject": user.subject, "email": str(user.email).lower()}
    return session_response(contact)


def demo_login(db, key, email):
    if not portal_directory.demo_enabled():
        raise HTTPException(404, "ไม่พบช่องทางนี้")
    email = email.strip().lower()
    throttle_directory_request(db, "demo:" + key, email, utcnow(), per_account_limit=10)
    configs = portal_directory.configurations()
    if key in configs:
        product = configs[key].product_id
    elif key.startswith("product-") and key[8:].isdigit():
        product = int(key[8:])
    else:
        raise HTTPException(422, "กรุณาเลือกผลิตภัณฑ์")
    contacts = db.scalars(select(Contact).join(ChannelIdentity).join(Organization).where(
        Contact.is_active.is_(True), Organization.is_active.is_(True),
        ChannelIdentity.channel_type == "email", func.lower(ChannelIdentity.value) == email,
        Contact.organization_id.in_(select(ProductInstance.organization_id).where(
            ProductInstance.product_id == product, ProductInstance.is_active.is_(True)))
    ).distinct()).all()
    if not contacts or not portal_directory.eligible(db, contacts[0].organization_id, product):
        raise HTTPException(401, "ไม่พบผู้ติดต่อที่ใช้งานและมีระบบนี้ กรุณาตรวจอีเมลและระบบขององค์กรใน ISMS")
    if len(contacts) != 1:
        raise HTTPException(409, "อีเมลนี้ตรงกับหลายผู้ติดต่อ กรุณาใช้อีเมลทดสอบที่ไม่ซ้ำ")
    contact = contacts[0]
    contact._portal_auth_method = "demo_email"
    contact._portal_demo_product = product
    contact._portal_demo_email = email
    return session_response(contact)


def purge_expired_links(db, now=None):
    """Clean historical email-link records; never issue or redeem them."""
    now = now or utcnow()
    db.query(PortalMagicLink).filter(or_(PortalMagicLink.expires_at < now - timedelta(days=1),
                                       PortalMagicLink.used_at < now - timedelta(days=1))).delete(synchronize_session=False)
    db.commit()
