"""P2-GRP / NOTI / PWA / CAP. Times are naive UTC."""
import io, logging, re, secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, select

from app.api.v1.endpoints.tickets import next_ticket_number
from app.core.config import settings
from app.db.models.customer import ChannelIdentity, Contact
from app.db.models.master_data import BusinessHoliday
from app.db.models.portal import (ChannelMessage, LineDelivery, LineGroupBinding, LineLinkCode,
                                  NotificationPreference, UserLineLink)
from app.db.models.routing import RoutingNotification
from app.db.models.ticket import OPEN_STATUSES, Ticket
from app.db.models.ticket_history import TicketStatusHistory
from app.db.models.user import User
from app.services import line_client, routing, sla_engine

log = logging.getLogger(__name__)
NOTICE = "บอทนี้บันทึกข้อความในกลุ่มเพื่อการซัพพอร์ต ข้อความที่ไม่ผูกกับเคสจะถูกลบหลัง {} วัน"
CMD = re.compile(r"^\s*#(เคส|case)(?=\s|$)", re.I)
EVENTS = ("new_case", "assigned", "sla_75", "sla_breach", "customer_reply", "draft_summary")


def utcnow():
    return datetime.utcnow()


def staff_url(ticket_id):
    return f"{settings.LINE_STAFF_BASE_URL.rstrip('/')}/registry#ticket-{ticket_id}"


def text_of(row):
    return row.body or f"[{(row.payload.get('message') or {}).get('type', 'สื่อ')}]"


def new_case(db, actor_id, *, subject, description, channel, draft=False,
             organization_id=None, contact_id=None, reported_at=None):
    """Same side effects as POST /tickets. Does not commit."""
    now = utcnow()
    actor = db.get(User, actor_id)
    draft = draft or organization_id is None
    ticket = Ticket(subject=subject[:255], description=description[:20000], channel=channel,
                    organization_id=organization_id, contact_id=contact_id,
                    status="DRAFT" if draft else "NEW", created_by_id=actor.id, owner_id=actor.id,
                    current_tier=actor.default_tier, reported_at=reported_at or now, created_at=now,
                    ticket_no=None if draft else next_ticket_number(db, now))
    db.add(ticket)
    db.flush()
    history = TicketStatusHistory(ticket_id=ticket.id, from_status=ticket.status, to_status=ticket.status,
                                  actor_id=actor.id, created_at=now,
                                  details={"event": "CASE_CREATED", "recorded_by_id": actor.id, "owner_id": actor.id})
    db.add(history)
    db.flush()
    if not draft:
        sla_engine.apply_exam_window(db, ticket, now)
        sla_engine.sync_clock(db, ticket, now)
        sla_engine.update_breach(db, ticket, now)
        routing.initialize_interval(db, ticket, now, history_id=history.id)
        routing.assign_responsible_team(db, ticket, actor.id, now)
    return ticket


def attach_media(db, ticket, row, user_id):
    message = row.payload.get("message") or {}
    if message.get("type") not in ("image", "video", "file"):
        return
    from app.services import attachment_storage
    try:
        data, mime = line_client.download_content(message["id"])
        suffix = {"image/jpeg": ".jpg", "image/png": ".png", "video/mp4": ".mp4"}.get(mime, "")
        name = message.get("fileName") or f"line-{message['id']}{suffix}"
        with db.begin_nested():
            attachment_storage.store_attachment(db, ticket.id, io.BytesIO(data), name, user_id)
    except Exception:  # the case must still be created
        log.exception("LINE attachment failed, message id=%s", row.id)


def system_user_id(db):
    user_id = db.scalar(select(User.id).where(User.username == "admin", User.is_active.is_(True)))
    if user_id is None:
        raise RuntimeError("LINE worker requires an active admin user")
    return user_id


def handle(db, row):
    """Process one stored event. Returns the reply text (send after commit) or None."""
    event, gid = row.payload, row.group_id
    row.status = "processed"
    if row.event_type == "join" and gid:
        return NOTICE.format(settings.LINE_MESSAGE_RETENTION_DAYS)
    if row.event_type != "message" or row.ticket_id:
        return None
    message = event.get("message") or {}
    text = message.get("text", "")
    if gid:
        mine = [m for m in (message.get("mention") or {}).get("mentionees", []) if m.get("isSelf")]
        if not (CMD.match(text) or mine):
            return None
        binding = db.get(LineGroupBinding, gid)
        if not binding or not binding.is_active:
            row.status = "unbound_group"
            return "กลุ่มนี้ยังไม่ได้ผูกกับองค์กร กรุณาแจ้งผู้ดูแลระบบ"
        raw = text.encode("utf-16-le")  # LINE counts mention offsets in UTF-16
        for m in sorted(mine, key=lambda m: -m["index"]):
            raw = raw[:m["index"] * 2] + raw[(m["index"] + m["length"]) * 2:]
        subject = CMD.sub("", raw.decode("utf-16-le")).strip()[:80] or "แจ้งปัญหาจากกลุ่ม LINE"
        before = db.scalars(select(ChannelMessage).where(
            ChannelMessage.group_id == gid, ChannelMessage.id != row.id,
            ChannelMessage.event_type == "message", ChannelMessage.created_at <= row.created_at,
            ChannelMessage.created_at >= row.created_at - timedelta(hours=2))
            .order_by(ChannelMessage.created_at.desc(), ChannelMessage.id.desc()).limit(10)).all()[::-1]
        contact_id = db.scalar(select(Contact.id).join(ChannelIdentity).where(
            ChannelIdentity.channel_type == "line_user_id", ChannelIdentity.value == row.sender_id,
            Contact.organization_id == binding.organization_id, Contact.is_active.is_(True)).limit(1))
        actor = system_user_id(db)
        ticket = new_case(db, actor, subject=subject, channel="line_group",
                          description="\n".join(map(text_of, before)) or subject,
                          organization_id=binding.organization_id, contact_id=contact_id,
                          reported_at=row.created_at)
        for item in [*before, row]:
            if not item.ticket_id:
                item.ticket_id = ticket.id
                attach_media(db, ticket, item, actor)
        row.status = "case_created"
        return (f"รับเรื่องแล้ว เลขที่ {ticket.ticket_no} ติดตามได้ที่ "
                f"{settings.LINE_PORTAL_BASE_URL.rstrip('/')}")
    if re.fullmatch(r"\d{6}", text.strip()):
        code = db.scalar(select(LineLinkCode).where(
            LineLinkCode.code == text.strip(), LineLinkCode.expires_at > utcnow()).with_for_update())
        if code:
            db.execute(delete(UserLineLink).where(
                (UserLineLink.user_id == code.user_id) | (UserLineLink.line_user_id == row.sender_id)))
            db.add(UserLineLink(user_id=code.user_id, line_user_id=row.sender_id))
            db.delete(code)
            return "เชื่อมบัญชี LINE สำเร็จ"
    link = db.scalar(select(UserLineLink).where(UserLineLink.line_user_id == row.sender_id))
    if not link or not db.get(User, link.user_id).is_active:
        return None  # customer OA chat: stays in the inbox (or the P2-LINE flow)
    ticket = convert(db, row, link.user_id, channel="line_personal", draft=True)
    row.status = "case_created"
    return f"สร้างเคสร่างแล้ว กรุณาเลือกลูกค้า {staff_url(ticket.id)}"


def convert(db, row, user_id, channel=None, draft=False):
    binding = db.get(LineGroupBinding, row.group_id) if row.group_id else None
    ticket = new_case(db, user_id, subject=text_of(row)[:80], description=text_of(row), draft=draft,
                      channel=channel or ("line_group" if row.group_id else "line_oa"),
                      organization_id=binding.organization_id if binding else None,
                      reported_at=row.created_at)
    row.ticket_id = ticket.id
    attach_media(db, ticket, row, user_id)
    return ticket


def queue_notifications(db):
    """Turn new cases, customer replies and daily drafts into routing notifications."""
    now = utcnow()
    since = now - timedelta(hours=1)
    for ticket in db.scalars(select(Ticket).where(
            Ticket.created_at >= since, Ticket.status == "NEW", Ticket.team_id.is_not(None))):
        team = db.scalars(select(User).where(User.team_id == ticket.team_id, User.is_active.is_(True))).all()
        routing.notify(db, ticket, team, "new_case", f"new:{ticket.id}", f"{ticket.ticket_no}: เคสใหม่เข้าคิวทีม", now)
    for row, ticket in db.execute(select(ChannelMessage, Ticket).join(Ticket, Ticket.id == ChannelMessage.ticket_id)
                                  .where(ChannelMessage.created_at >= since, ChannelMessage.event_type == "message",
                                         ChannelMessage.created_at > Ticket.created_at, Ticket.status.in_(OPEN_STATUSES))):
        if db.scalar(select(UserLineLink.user_id).where(UserLineLink.line_user_id == row.sender_id)):
            continue
        owner = db.get(User, ticket.assignee_id or ticket.owner_id or ticket.created_by_id)
        routing.notify(db, ticket, [owner], "customer_reply", f"reply:{row.id}", f"{ticket.ticket_no}: ลูกค้าตอบกลับ", now)
    local = now + timedelta(hours=7)
    holiday = db.scalar(select(BusinessHoliday.id).where(BusinessHoliday.holiday_date == local.date()).limit(1))
    if local.hour >= 17 and local.weekday() < 5 and not holiday:
        drafts = {}
        for ticket in db.scalars(select(Ticket).where(Ticket.status == "DRAFT").order_by(Ticket.id)):
            drafts.setdefault(ticket.owner_id or ticket.created_by_id, []).append(ticket)
        for user_id, items in drafts.items():
            links = "\n".join(staff_url(t.id) for t in items[:5])
            routing.notify(db, items[0], [db.get(User, user_id)], "draft_summary", f"draft:{local.date()}",
                           f"ยังมีเคสร่าง {len(items)} รายการ แวะมาเก็บให้ครบเมื่อสะดวกนะครับ\n{links}"[:1000], now)
    db.commit()


def line_event(note):
    if note.kind == "sla_warning":
        return "sla_75" if note.dedupe_key.split(":")[-2] == "75" else None
    kind = {"case_assigned": "assigned"}.get(note.kind, note.kind)
    return kind if kind in EVENTS else None


def quota_nearly_used():
    try:
        return line_client.quota_used() * 100 >= settings.LINE_QUOTA_MONTHLY_LIMIT * settings.LINE_QUOTA_ALERT_PERCENT
    except Exception:
        log.exception("Cannot read LINE quota")
        return True  # save quota: urgent messages only


def deliver_notifications(db):
    rows = db.scalars(select(RoutingNotification).where(
        RoutingNotification.created_at >= utcnow() - timedelta(hours=1),
        RoutingNotification.id.not_in(select(LineDelivery.notification_id)))).all()
    limited = None
    for note in rows:
        event, link = line_event(note), db.get(UserLineLink, note.recipient_id)
        pref = db.get(NotificationPreference, note.recipient_id)
        ticket = db.get(Ticket, note.ticket_id)
        send = bool(event and link and not (pref and event in pref.disabled_events))
        if send and not (ticket.severity in ("S1", "S2") or event == "sla_breach"):
            limited = quota_nearly_used() if limited is None else limited
            send = not limited
        db.add(LineDelivery(notification_id=note.id))
        db.commit()  # mark first: never send the same notification twice
        if send:
            text = note.message if event == "draft_summary" else f"{note.message}\n{staff_url(ticket.id)}"
            try:
                line_client.push_message(link.line_user_id, text)
            except Exception:
                log.exception("LINE push failed, notification id=%s", note.id)


def new_link_code(db, user_id):
    db.execute(delete(LineLinkCode).where((LineLinkCode.user_id == user_id) | (LineLinkCode.expires_at <= utcnow())))
    used = set(db.scalars(select(LineLinkCode.code)))
    code = f"{secrets.randbelow(10**6):06d}"
    while code in used:
        code = f"{secrets.randbelow(10**6):06d}"
    db.add(LineLinkCode(user_id=user_id, code=code, expires_at=utcnow() + timedelta(minutes=10)))
    return code
