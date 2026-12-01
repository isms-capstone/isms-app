"""Customer sessions for the self-service portal (POR-07..09).

A portal session is a short-lived HS256 token of type "portal" that names one
active registry contact. It is never accepted by staff endpoints (those require
type "access"), and staff tokens are never accepted here. Sessions start from a
product grant (SSO button) or a one-time e-mail link (POR-09).
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from jose import JWTError, jwt
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.db.models.customer import ChannelIdentity, Contact, Organization
from app.db.models.portal import PortalLoginThrottle, PortalMagicLink, PortalOutbox
from app.db.models.product import ProductInstance
from app.db.models.ticket import Ticket
from app.services import portal_directory

SESSION_TYPE = "portal"
LINK_MINUTES = 15
LINK_RESEND_SECONDS = 60
EXPIRED = "เซสชันหมดอายุ กรุณาเข้าสู่ระบบใหม่"


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def issue_session(contact):
    expires = datetime.now(timezone.utc) + timedelta(hours=settings.PORTAL_SESSION_HOURS)
    return jwt.encode({"type": SESSION_TYPE, "sub": str(contact.id), "org": contact.organization_id,
                       "directory": getattr(contact, "_portal_directory", None),
                       "directory_link": getattr(contact, "_portal_directory_link", None),
                       "sso_product": getattr(contact, "_portal_sso_product_id", None),
                       "exp": expires}, settings.SECRET_KEY, algorithm="HS256")


def session_response(contact):
    return {"session": issue_session(contact), "max_age": settings.PORTAL_SESSION_HOURS * 3600,
            "name": contact.name}


def contact_from_session(db, token):
    try:
        claims = jwt.decode(token or "", settings.SECRET_KEY, algorithms=["HS256"],
                            options={"require_exp": True})
        if claims.get("type") != SESSION_TYPE:
            raise JWTError("wrong token type")
        contact = db.get(Contact, int(claims["sub"]))
    except (JWTError, KeyError, TypeError, ValueError):
        raise HTTPException(401, EXPIRED) from None
    organization = db.get(Organization, contact.organization_id) if contact else None
    if (not contact or not contact.is_active or contact.organization_id != claims.get("org")
            or not organization or not organization.is_active):
        raise HTTPException(401, EXPIRED)
    context = claims.get("directory")
    if claims.get("directory_link"):
        row = db.get(PortalMagicLink, claims["directory_link"])
        if not row or row.contact_id != contact.id or row.used_at is None or not row.directory_contexts:
            raise HTTPException(401, EXPIRED)
        validate_directories(db, contact, row.directory_contexts)
        contact._portal_directory_link = row.token_hash
    elif context:
        validate_directory(db, contact, context)
    elif claims.get("sso_product"):
        sso_product = claims["sso_product"]
        if not isinstance(sso_product, int) or not portal_directory.eligible(db, contact.organization_id, sso_product):
            raise HTTPException(401, EXPIRED)
        contact._portal_product_id = sso_product
        contact._portal_sso_product_id = sso_product
    elif portal_directory.configurations():
        # Previously issued registry sessions cannot bypass product authentication.
        raise HTTPException(401, EXPIRED)
    return contact


def validate_directory(db, contact, context, expected_email=None):
    """Recheck source eligibility; no stale directory cache or password copy."""
    if not isinstance(context, dict) or not all(isinstance(context.get(k), str)
                                              for k in ("key", "login", "subject", "email")):
        raise HTTPException(401, EXPIRED)
    if context["key"] not in portal_directory.configurations():
        raise HTTPException(401, EXPIRED)
    result = portal_directory.lookup(db, context["key"], context["login"])
    if not result:
        raise HTTPException(401, EXPIRED)
    config, user, organization_id = result
    if (user.subject != context["subject"] or organization_id != contact.organization_id
            or str(user.email).lower() != (expected_email or context["email"]).lower()):
        raise HTTPException(401, EXPIRED)
    contact._portal_directory = context
    contact._portal_product_id = config.product_id


def validate_directories(db, contact, contexts):
    if (not isinstance(contexts, list) or not 1 <= len(contexts) <= 8
            or not all(isinstance(c, dict) and all(isinstance(c.get(k), str)
                       for k in ("key", "login", "subject", "email")) for c in contexts)):
        raise HTTPException(401, EXPIRED)
    email = contexts[0]["email"]
    matches = {key: (config, user, org) for key, config, user, org in portal_directory.lookup_email(db, email)}
    products = []
    for context in contexts:
        match = matches.get(context["key"])
        if not match or context["email"] != email:
            raise HTTPException(401, EXPIRED)
        config, user, organization_id = match
        if organization_id != contact.organization_id or user.subject != context["subject"]:
            raise HTTPException(401, EXPIRED)
        products.append(config.product_id)
    contact._portal_product_ids = sorted(set(products))
    contact._portal_product_id = products[0] if len(set(products)) == 1 else None


def product_ids(contact):
    ids = getattr(contact, "_portal_product_ids", None)
    if ids is not None:
        return ids
    single = product_id(contact)
    return [single] if single else None


def product_id(contact):
    return getattr(contact, "_portal_product_id", None)


def visible_cases(contact):
    """POR-08: a coordinator sees every case of the organisation, others only their own."""
    query = select(Ticket).where(Ticket.organization_id == contact.organization_id,
                                 Ticket.status.not_in(("DRAFT", "CANCELLED")))
    if contact.portal_scope != "organization":
        query = query.where(Ticket.contact_id == contact.id)
    if product_ids(contact) is not None:
        query = query.where(Ticket.product_instance_id.in_(
            select(ProductInstance.id).where(ProductInstance.product_id.in_(product_ids(contact)))))
    return query


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def throttle_directory_request(db, key, login, now):
    window = int(now.replace(tzinfo=timezone.utc).timestamp()) // 60
    db.execute(delete(PortalLoginThrottle).where(PortalLoginThrottle.window < window - 2))
    for bucket, limit in (("all", 120), (f"{key}:{login}", 3)):
        bucket_key = _hash(bucket)
        row_key = {"bucket_key": bucket_key, "window": window}
        try:
            with db.begin_nested():
                db.add(PortalLoginThrottle(**row_key, attempts=0))
                db.flush()
        except IntegrityError:
            pass
        db.execute(update(PortalLoginThrottle).where(
            PortalLoginThrottle.bucket_key == bucket_key, PortalLoginThrottle.window == window
        ).values(attempts=PortalLoginThrottle.attempts + 1))
        attempts = db.scalar(select(PortalLoginThrottle.attempts).where(
            PortalLoginThrottle.bucket_key == bucket_key, PortalLoginThrottle.window == window))
        if attempts > limit:
            db.commit()
            raise HTTPException(429, "ขอลิงก์บ่อยเกินไป กรุณารอสักครู่แล้วลองใหม่")
    db.commit()


def request_product_link(db, key, login):
    from app.services.portal_intake import lock_organization, resolve_product_identity

    now = utcnow()
    throttle_directory_request(db, key, login, now)
    result = portal_directory.lookup(db, key, login)
    if not result:
        return
    config, user, organization_id = result
    lock_organization(db, organization_id)
    contact = resolve_product_identity(db, organization_id, key, user.subject, user.name, user.email)
    recent = db.scalar(select(PortalMagicLink.token_hash).where(
        PortalMagicLink.contact_id == contact.id, PortalMagicLink.directory_key == key,
        PortalMagicLink.created_at > now - timedelta(seconds=LINK_RESEND_SECONDS)).limit(1))
    if not recent:
        queue_link(db, contact, str(user.email).lower(), now, directory={
            "key": key, "login": login, "subject": user.subject, "name": config.name})
    db.commit()


def queue_link(db, contact, email, now, directory=None, contexts=None):
    token = secrets.token_urlsafe(32)
    db.add(PortalMagicLink(token_hash=_hash(token), contact_id=contact.id, email=email,
                           created_at=now, expires_at=now + timedelta(minutes=LINK_MINUTES),
                           directory_contexts=contexts,
                           directory_key=directory["key"] if directory else None,
                           directory_login=directory["login"] if directory else None,
                           directory_subject=directory["subject"] if directory else None))
    url = f"{settings.PORTAL_BASE_URL.rstrip('/')}/portal/login?token={token}"
    organization = db.get(Organization, contact.organization_id)
    context = f" / {directory['name']}" if directory else ""
    db.add(PortalOutbox(recipient=email, created_at=now,
                        subject="ลิงก์เข้าสู่ระบบติดตามเคส ISMS",
                        body=(f"เรียน {contact.name}\n\n"
                              f"กดลิงก์นี้เพื่อดูเคสของ {organization.name}{context} "
                              f"(ใช้ได้ครั้งเดียว ภายใน {LINK_MINUTES} นาที)\n"
                              f"{url}\n\nหากคุณไม่ได้ขอลิงก์นี้ ไม่ต้องดำเนินการใด ๆ")))
    return url


def request_email_links(db, email):
    from app.services.portal_intake import lock_organization, resolve_product_identity

    email = email.strip().lower()
    now = utcnow()
    throttle_directory_request(db, "email", email, now)
    if not portal_directory.configurations():
        return request_magic_links(db, email, now)
    matches = portal_directory.lookup_email(db, email)
    groups = {}
    for key, config, user, organization_id in sorted(matches, key=lambda row: (row[3], row[0])):
        lock_organization(db, organization_id)
        contact = resolve_product_identity(db, organization_id, key, user.subject, user.name, user.email)
        group = groups.setdefault(contact.id, (contact, []))
        group[1].append({"key": key, "login": email, "subject": user.subject, "email": email})
    for contact, contexts in groups.values():
        recent = db.scalar(select(PortalMagicLink.token_hash).where(
            PortalMagicLink.contact_id == contact.id,
            PortalMagicLink.created_at > now - timedelta(seconds=LINK_RESEND_SECONDS)).limit(1))
        if not recent:
            queue_link(db, contact, email, now, contexts=contexts)
    db.commit()
    # Never return directory tokens, even in local mode.
    return []


def request_magic_links(db, email, now=None):
    """Queue one sign-in e-mail per active contact with this address.

    Returns the raw links (for local development only). Callers must answer the
    same way whether or not the address exists, to avoid revealing customers."""
    now = now or utcnow()
    email = email.strip().lower()
    contacts = db.scalars(select(Contact).join(ChannelIdentity).join(Organization).where(
        ChannelIdentity.channel_type == "email", func.lower(ChannelIdentity.value) == email,
        Contact.is_active.is_(True), Organization.is_active.is_(True)).distinct()).all()
    links = []
    for contact in contacts:
        recent = db.scalar(select(PortalMagicLink.token_hash).where(
            PortalMagicLink.contact_id == contact.id,
            PortalMagicLink.created_at > now - timedelta(seconds=LINK_RESEND_SECONDS)).limit(1))
        if recent:
            continue  # throttle repeated requests
        links.append(queue_link(db, contact, email, now))
    db.commit()
    return links


def redeem_magic_link(db, token, now=None):
    now = now or utcnow()
    row = db.scalar(select(PortalMagicLink).where(PortalMagicLink.token_hash == _hash(token or ""))
                    .with_for_update())
    if not row or row.used_at is not None or row.expires_at <= now:
        raise HTTPException(401, "ลิงก์หมดอายุหรือถูกใช้ไปแล้ว กรุณาขอลิงก์ใหม่")
    contact = db.get(Contact, row.contact_id)
    if not contact or not contact.is_active:
        raise HTTPException(401, "ลิงก์หมดอายุหรือถูกใช้ไปแล้ว กรุณาขอลิงก์ใหม่")
    if row.directory_contexts:
        validate_directories(db, contact, row.directory_contexts)
        contact._portal_directory_link = row.token_hash
    elif row.directory_key:
        validate_directory(db, contact, {"key": row.directory_key, "login": row.directory_login,
                                        "subject": row.directory_subject, "email": row.email})
    elif portal_directory.configurations():
        raise HTTPException(401, EXPIRED)
    organization = db.get(Organization, contact.organization_id)
    if not organization or not organization.is_active:
        raise HTTPException(401, EXPIRED)
    row.used_at = now
    db.commit()
    return contact


def purge_expired_links(db, now=None):
    now = now or utcnow()
    retention = timedelta(hours=max(24, settings.PORTAL_SESSION_HOURS + 1))
    db.query(PortalMagicLink).filter(or_(
        PortalMagicLink.used_at.is_(None) & (PortalMagicLink.expires_at < now - timedelta(days=1)),
        PortalMagicLink.used_at < now - retention,
    )).delete(synchronize_session=False)
    db.commit()
