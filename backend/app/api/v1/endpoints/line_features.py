from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import RoleChecker, require_admin
from app.api.v1.endpoints.tickets import commit_edit, editable_ticket
from app.db.models.customer import Organization
from app.db.models.product import ProductInstance
from app.db.models.master_data import CaseTemplate
from app.db.models.portal import ChannelMessage, LineGroupBinding, NotificationPreference
from app.db.models.ticket import Ticket
from app.db.models.work_category import TicketWorklog
from app.db.session import get_db
from app.services import line_features as service

router = APIRouter(tags=["LINE Features"])
staff = RoleChecker(["Admin", "Agent", "Specialist", "Developer", "Team Lead"])


class Bind(BaseModel):
    organization_id: int


class Prefs(BaseModel):
    disabled_events: list[str]


class Move(BaseModel):
    ticket_id: int | None = None  # None = split into a new case


class Capture(BaseModel):
    text: str = Field(min_length=1, max_length=20000)


@router.put("/line-groups/{group_id}")
def bind(group_id: str, body: Bind, db: Session = Depends(get_db), user=Depends(require_admin)):
    if not db.get(Organization, body.organization_id):
        raise HTTPException(404, "ไม่พบองค์กร")
    row = db.get(LineGroupBinding, group_id) or LineGroupBinding(group_id=group_id, created_at=service.utcnow())
    row.organization_id, row.is_active = body.organization_id, True
    db.add(row)
    db.commit()


@router.get("/line-groups")
def groups(db: Session = Depends(get_db), user=Depends(require_admin)):
    bound = {g.group_id: g.organization_id for g in db.scalars(select(LineGroupBinding))}
    seen = db.scalars(select(ChannelMessage.group_id).where(ChannelMessage.group_id.is_not(None)).distinct())
    return [{"group_id": g, "organization_id": bound.get(g)} for g in set(seen) | set(bound)]


@router.post("/me/line-link-code")
def link_code(db: Session = Depends(get_db), user=Depends(staff)):
    code = service.new_link_code(db, user.id)
    db.commit()
    return {"code": code, "expires_in": 600}


@router.get("/me/notification-preferences")
def get_preferences(db: Session = Depends(get_db), user=Depends(staff)):
    row = db.get(NotificationPreference, user.id)
    return {"events": service.EVENTS, "disabled_events": row.disabled_events if row else []}


@router.put("/me/notification-preferences")
def put_preferences(body: Prefs, db: Session = Depends(get_db), user=Depends(staff)):
    db.merge(NotificationPreference(user_id=user.id, disabled_events=body.disabled_events))
    db.commit()


@router.get("/channels/inbox")
def inbox(linked: bool = False, db: Session = Depends(get_db), user=Depends(staff)):
    condition = ChannelMessage.ticket_id.is_not(None) if linked else ChannelMessage.ticket_id.is_(None)
    rows = db.scalars(select(ChannelMessage).where(condition, ChannelMessage.event_type == "message")
                      .order_by(ChannelMessage.id.desc()).limit(100))
    return [{"id": m.id, "text": service.text_of(m), "sender_id": m.sender_id, "group_id": m.group_id,
             "ticket_id": m.ticket_id, "created_at": m.created_at.isoformat() + "Z"} for m in rows]


def locked_message(db, message_id):
    row = db.get(ChannelMessage, message_id, with_for_update=True)
    if not row:
        raise HTTPException(404, "ไม่พบข้อความ")
    return row


@router.post("/channels/messages/{message_id}/convert")
def convert(message_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    row = locked_message(db, message_id)
    if row.ticket_id:
        raise HTTPException(409, "ข้อความอยู่ในเคสแล้ว")
    ticket = service.convert(db, row, user.id, draft=True)  # agent completes the form
    db.commit()
    return {"ticket_id": ticket.id}


@router.post("/channels/messages/{message_id}/move")
def move(message_id: int, body: Move, db: Session = Depends(get_db), user=Depends(staff)):
    row = locked_message(db, message_id)
    old = db.get(Ticket, row.ticket_id) if row.ticket_id else None
    new = db.get(Ticket, body.ticket_id) if body.ticket_id else None
    if body.ticket_id and not new:
        raise HTTPException(404, "ไม่พบเคสปลายทาง")
    if user.role.name not in ("Admin", "Team Lead"):
        for ticket in filter(None, (old, new)):
            if user.id not in (ticket.created_by_id, ticket.owner_id, ticket.assignee_id):
                raise HTTPException(403, "คุณไม่มีสิทธิ์ย้ายข้อความของเคสนี้")
    if new:
        row.ticket_id = new.id
    else:
        new = service.convert(db, row, user.id, draft=True)
    for ticket, verb in ((old, "ย้ายออก"), (new, "ย้ายเข้า")):
        if ticket:
            db.add(TicketWorklog(ticket_id=ticket.id, is_internal=True, author_id=user.id,
                                 message=f"{verb}ข้อความ LINE: {service.text_of(row)}"))
    db.commit()
    return {"ticket_id": new.id}


@router.post("/tickets/{ticket_id}/apply-template/{template_id}")
def apply_template(ticket_id: int, template_id: int, db: Session = Depends(get_db), user=Depends(staff)):
    ticket = editable_ticket(db, ticket_id, user)
    template = db.get(CaseTemplate, template_id)
    if not template or not template.is_active:
        raise HTTPException(404, "ไม่พบแม่แบบเคส")
    instance = db.get(ProductInstance, ticket.product_instance_id) if ticket.product_instance_id else None
    matched = bool(instance and instance.product_id == template.product_id)
    if matched:
        ticket.module_id, ticket.category_id = template.module_id, template.problem_type_id
    ticket.severity = template.default_severity
    ticket.severity_overridden_reason = f"ตามแม่แบบเคส: {template.name}"
    commit_edit(db, ticket)
    return {"category_applied": matched}


@router.post("/channels/quick-capture", status_code=201)
def quick_capture(body: Capture, db: Session = Depends(get_db), user=Depends(staff)):
    ticket = service.new_case(db, user.id, subject=body.text.strip()[:80], description=body.text,
                              channel="line_personal", draft=True)
    db.commit()
    return {"ticket_id": ticket.id}
