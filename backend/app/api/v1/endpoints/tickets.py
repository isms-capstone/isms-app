"""Minimal case capture; lifecycle transitions belong to the lifecycle tasks."""
import unicodedata
from app.core.labels import field_label, model_label
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from fastapi.responses import FileResponse, Response, StreamingResponse

from pydantic import BaseModel, ConfigDict, Field

from typing import Literal

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models.similarity_feedback import SimilarityFeedback
from app.services.similarity import search_with_deadline, DECISION_THRESHOLD, MIN_QUERY_LENGTH
from app.services.similarity_decisions import feedback_for_user, validate_choice, attach_choice

from app.api.deps import RoleChecker, get_current_user
from app.api.v1.endpoints.customers import get_record
from app.api.v1.endpoints.product_configuration import CaseOptionsSelection, validate_selection
from app.core.state_machine import validate_status_transition
from app.db.models.customer import Contact, Organization
from app.db.models.customer_context import CourseOrExam, Department, ExamWindow
from app.db.models.master_data import (
    CauseCode,
    Product,
    SolutionCode,
    TicketType,
)
import logging
from app.db.models.product import ProductInstance
from app.db.models.ticket import OPEN_STATUSES, TICKET_STATUSES, Ticket, TicketNumberSequence
from app.db.models.ticket_attachment import TicketAttachment
from app.db.models.user import Role, User
from app.db.session import get_db
from app.schemas.ticket import (
    DraftFieldUpdate,
    ReportedTimeUpdate,
    TicketCreate,
    TicketDetailsUpdate,
    TicketOut,
    TicketResolve,
    TicketFollowUp,
)
from app.db.models.ticket_history import TicketStatusHistory
from app.db.models.ticket import TicketStatus
from app.services import sla_engine
from app.services.routing import assign_responsible_team
from app.services.auto_close import run_auto_close_resolved_tickets


router = APIRouter(dependencies=[Depends(get_current_user)])
require_capture = RoleChecker(['Admin', 'Agent', 'Specialist', 'Developer', 'Team Lead'])
# SRS 3.2: Developer (Tier 0) reads and updates cases handed to them but does not open new ones.
require_open_case = RoleChecker(['Admin', 'Agent', 'Specialist', 'Team Lead'])


class TicketStatusUpdatePayload(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: TicketStatus
    assignee_id: int | None = None
    contact_id: int | None = None
    subject: str | None = None
    channel: str | None = None
    pending_external_reason: str | None = Field(None, max_length=20000)
    pending_external_checked: str | None = Field(None, max_length=20000)
    pending_external_expected: str | None = Field(None, max_length=20000)
    pending_customer_reason: str | None = Field(None, max_length=2000)
    sla_breach_reason: str | None = Field(None, max_length=2000)
    category_id: int | None = None
    module_id: int | None = Field(default=None, ge=1)
    root_cause_code_id: int | None = None
    root_cause_detail: str | None = Field(default=None, max_length=20000)
    resolution_code_id: int | None = None
    resolution_detail: str | None = Field(default=None, max_length=20000)
    # CAT-05: the agent's own words when no listed problem type fits.
    problem_tag: str | None = Field(default=None, max_length=64)
    product_instance_id: int | None = None
    reopen_reason: str | None = None
    master_ticket_id: int | None = None
    cancel_reason: str | None = None


class ReuseValues(BaseModel):
    model_config = ConfigDict(extra='forbid')
    product_instance_id: int = Field(ge=1)
    module_id: int | None = Field(default=None, ge=1)
    category_id: int | None = Field(default=None, ge=1)
    impact_scope: Literal['organization','group','single_user','non_disruptive'] | None = None
    is_exam_window: bool | None = None
    severity_overridden_reason: str | None = Field(default=None, max_length=2000)
    severity: Literal['S1', 'S2', 'S3', 'S4'] | None = None
    resolution_code_id: int | None = Field(default=None, ge=1)
    resolution_detail: str | None = Field(default=None, max_length=20000)


class SimilarityDecisionPayload(BaseModel):
    model_config = ConfigDict(extra='forbid')

    decision: Literal['reuse', 'link', 'new']
    chosen_ticket_id: int | None = None
    ticket_id: int | None = None
    reuse_values: ReuseValues | None = None


def next_ticket_number(db: Session, now: datetime):
    """Atomic upsert holds the monthly row lock until the ticket commits."""
    # Thailand uses UTC+7 without daylight saving; portable on Windows too.
    period = now.replace(tzinfo=timezone.utc).astimezone(timezone(timedelta(hours=7))).strftime('%Y%m')
    table = TicketNumberSequence.__table__
    if db.bind.dialect.name == 'mysql':
        from sqlalchemy.dialects.mysql import insert
        statement = insert(table).values(period=period, value=1)
        statement = statement.on_duplicate_key_update(value=table.c.value + 1)
    elif db.bind.dialect.name == 'sqlite':
        from sqlalchemy.dialects.sqlite import insert
        statement = insert(table).values(period=period, value=1)
        statement = statement.on_conflict_do_update(index_elements=['period'], set_={'value': table.c.value + 1})
    else:
        raise RuntimeError('Ticket numbering requires MariaDB or SQLite')
    db.execute(statement)
    value = db.scalar(select(table.c.value).where(table.c.period == period).with_for_update())
    if value > 99999:
        raise HTTPException(409, 'เลขเคสของเดือนนี้เต็มแล้ว กรุณาติดต่อผู้ดูแลระบบ')
    return f'DVHT-{period}-{value:05d}'


def active_record(db, model, record_id):
    record = get_record(db, model, record_id)
    if not record.is_active:
        raise HTTPException(422, f'{model_label(model.__name__)}ถูกปิดใช้งาน')
    return record


def capture_values(body: TicketCreate, db: Session, validate_reported=True, allow_legacy_assessment=False):
    values = body.model_dump()
    values.pop('save_as_draft')
    values.pop('similarity_feedback_id', None)
    values.pop('created_for_user_id', None)
    values.pop('tags', None)
    values.pop('capture_seconds', None)
    values.pop('reporter_name', None)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    reported = body.reported_at.astimezone(timezone.utc).replace(tzinfo=None) if body.reported_at else now
    if validate_reported and (reported > now or reported < now - timedelta(days=7)):
        raise HTTPException(422, 'เวลาที่ลูกค้าแจ้งต้องอยู่ภายใน 7 วันที่ผ่านมา และไม่เกินเวลาปัจจุบัน')
    organization_id = body.organization_id
    if body.contact_id is not None:
        contact = active_record(db, Contact, body.contact_id)
        if organization_id is not None and contact.organization_id != organization_id:
            raise HTTPException(422, 'ผู้แจ้งรายนี้อยู่องค์กรอื่น')
        organization_id = contact.organization_id
    if organization_id is not None:
        active_record(db, Organization, organization_id)
    for field, model in [('department_id', Department), ('course_or_exam_id', CourseOrExam),
                         ('product_instance_id', ProductInstance)]:
        record_id = getattr(body, field)
        if record_id is not None:
            record = active_record(db, model, record_id)
            if organization_id is None or record.organization_id != organization_id:
                raise HTTPException(422, f'{field_label(field)}ต้องเป็นของลูกค้าที่เลือก')
    if body.ticket_type_id is not None:
        active_record(db, TicketType, body.ticket_type_id)
    selection = CaseOptionsSelection(module_id=body.module_id, symptom_id=body.symptom_id,
                                     service_stage_id=body.service_stage_id, problem_type_id=body.category_id)
    policy_id = None
    if body.product_instance_id is not None:
        instance = db.get(ProductInstance, body.product_instance_id)
        validate_selection(instance.product_id, selection, db)
        product = db.get(Product, instance.product_id)
        if product.sla_policy_id is not None:
            from app.db.models.master_data import SlaPolicy
            policy = db.get(SlaPolicy, product.sla_policy_id)
            policy_id = policy.id if policy and policy.is_active else None
    elif any(selection.model_dump().values()):
        raise HTTPException(422, 'กรุณาเลือกระบบของลูกค้าก่อนเลือกหมวดหมู่')
    exam = False
    if organization_id is not None:
        exam = db.scalar(select(ExamWindow.id).where(
            ExamWindow.organization_id == organization_id, ExamWindow.is_active.is_(True),
            ExamWindow.starts_at <= reported, ExamWindow.ends_at > reported,
            or_(ExamWindow.department_id.is_(None), ExamWindow.department_id == body.department_id)
        ).limit(1)) is not None
    complete = (not body.save_as_draft and organization_id is not None
                and body.subject is not None and body.channel is not None)
    values.update(organization_id=organization_id, reported_at=reported, created_at=now,
                  status='NEW' if complete else 'DRAFT',
                  sla_policy_id=policy_id, is_exam_window=exam if body.is_exam_window is None else body.is_exam_window)
    from app.services.categorization import validate_assessment
    validate_assessment(values, db, allow_legacy=allow_legacy_assessment)
    return values, complete, now

@router.get('/tickets/{ticket_id}/history')
def ticket_history(ticket_id: int, db: Session = Depends(get_db),
                   user: User = Depends(require_capture)):
    from app.services.lifecycle import authorize_view
    row = get_record(db, Ticket, ticket_id)
    authorize_view(row, user)
    rows = db.scalars(select(TicketStatusHistory)
                      .where(TicketStatusHistory.ticket_id == ticket_id)
                      .order_by(TicketStatusHistory.created_at, TicketStatusHistory.id)).all()
    ids = {r.actor_id for r in rows}
    for r in rows:
        ids |= {v for k, v in (r.details or {}).items()
                if k in ('owner_id', 'created_for_user_id', 'assignee_id') and isinstance(v, int)}
    # ไม่กรอง is_active เพื่อให้แสดงชื่อคนที่ถูกปิดบัญชีไปแล้วด้วย
    names = {u.id: getattr(u, 'name', None) or u.username
             for u in db.scalars(select(User).where(User.id.in_(ids))).all()}
    return [{'id': r.id, 'actor_id': r.actor_id,
             'actor_name': names.get(r.actor_id, f'ผู้ใช้ #{r.actor_id}'),
             'from_status': r.from_status, 'to_status': r.to_status,
             'created_at': r.created_at.isoformat(),
             'details': r.details or {},
             'owner_name': names.get((r.details or {}).get('owner_id'))}
            for r in rows]

def resolve_reporter(db: Session, organization_id: int, name: str) -> int:
    """Find the organisation's contact with this name, or add one."""
    wanted = " ".join(name.split())
    contact = db.scalar(select(Contact).where(
        Contact.organization_id == organization_id,
        func.lower(Contact.name) == wanted.lower()).order_by(Contact.is_active.desc(), Contact.id).limit(1))
    if contact is None:
        contact = Contact(organization_id=organization_id, name=wanted, is_active=True)
        db.add(contact)
        db.flush()
    elif not contact.is_active:
        contact.is_active = True
    return contact.id


@router.post('/tickets', response_model=TicketOut, status_code=201)
def create_ticket(body: TicketCreate, db: Session = Depends(get_db), user: User = Depends(require_open_case)):
    if body.contact_id is None and body.organization_id and (body.reporter_name or "").strip():
        active_record(db, Organization, body.organization_id)
        body = body.model_copy(update={
            "contact_id": resolve_reporter(db, body.organization_id, body.reporter_name.strip()),
            "reporter_name": None})
    values, complete, now = capture_values(body, db)
    query = f'{body.subject or ""} {body.description or ""}'.strip()
    feedback = None
    if body.similarity_feedback_id is not None:
        feedback = feedback_for_user(db, body.similarity_feedback_id, user)
        if (feedback.query != query or feedback.organization_id != values['organization_id']
                or feedback.product_instance_id != body.product_instance_id):
            raise HTTPException(409, 'ข้อมูลเคสเปลี่ยนไป กรุณาค้นหาเคสที่คล้ายกันอีกครั้ง')
        validate_choice(db, feedback, feedback.decision, feedback.chosen_ticket_id)
    elif complete and len(query) >= MIN_QUERY_LENGTH:
        # Enforce even when a caller bypasses the UI. Search failure remains fail-open.
        items = search_with_deadline(db.get_bind(), q=query,
            organization_id=values['organization_id'], product_instance_id=body.product_instance_id)
        if items and any(item['score'] >= DECISION_THRESHOLD for item in items):
            raise HTTPException(409, 'กรุณาตรวจเคสที่คล้ายกันและเลือกวิธีดำเนินการก่อนสร้างเคส')
    owner_id = user.id
    if body.created_for_user_id is not None:
        target = db.get(User, body.created_for_user_id)
        target_role = target.role.name if target and target.role else None
        if target is None or not target.is_active or target_role not in {
            'Admin', 'Team Lead', 'Agent', 'Specialist', 'Developer'
        }:
            raise HTTPException(422, 'ไม่พบผู้รับในทีมปลายทาง หรือบัญชีถูกปิดใช้งาน')
        role = user.role.name if user.role else None
        if role != 'Admin' and (user.team_id is None or target.team_id != user.team_id):
            raise HTTPException(403, 'สร้างเคสแทนได้เฉพาะสมาชิกในทีมเดียวกัน')
        owner_id = target.id
    values.pop('created_for_user_id', None)
    values.update(created_by_id=user.id, owner_id=owner_id)
    if values.get("current_tier") is None:
        owner = db.get(User, owner_id)
        values["current_tier"] = owner.default_tier if owner else 2

    if body.created_for_user_id is not None:
        values["assignee_id"] = owner_id
    try:
        values['ticket_no'] = next_ticket_number(db, now) if complete else None
        ticket = Ticket(**values)
        db.add(ticket)
        db.flush()
        from app.services.categorization import record_categories
        from app.services.routing import initialize_interval

        record_categories(db, ticket, user, body.tags)
        if feedback is not None:
            attach_choice(db, feedback, ticket, user)

        history = TicketStatusHistory(
            ticket_id=ticket.id,
            from_status=ticket.status,
            to_status=ticket.status,
            actor_id=user.id,
            created_at=now,
            details={
                "event": "CASE_CREATED",
                "recorded_by_id": user.id,
                "owner_id": owner_id,
                "assignee_id": values.get("assignee_id"),
                "created_for_user_id": body.created_for_user_id,
                "capture_seconds": body.capture_seconds,
            },
        )
        db.add(history)
        db.flush()
        sla_engine.apply_exam_window(db, ticket, now)
        sla_engine.sync_clock(db, ticket, now)
        sla_engine.update_breach(db, ticket, now)
        initialize_interval(db, ticket, now, history_id=history.id)
        assign_responsible_team(db, ticket, user.id, now)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        db.rollback()
        logging.getLogger(__name__).error('create_ticket IntegrityError: %s', exc.orig)
        raise HTTPException(409, 'เคสถูกแก้ไขโดยผู้อื่น กรุณาโหลดหน้าใหม่แล้วลองอีกครั้ง') from None
    db.refresh(ticket)
    ticket.sla = sla_engine.measurement(db, ticket)
    return ticket


@router.post('/tickets/{ticket_id}/follow-up', response_model=TicketOut, status_code=201)
def create_follow_up(ticket_id: int, body: TicketFollowUp, db: Session = Depends(get_db),
                     user: User = Depends(require_open_case)):
    """CAP-09: create a linked follow-up while preserving the source case unchanged."""
    source = db.get(Ticket, ticket_id)
    if source is None:
        raise HTTPException(404, 'ไม่พบเคสต้นทาง')
    if source.status in ('DRAFT', 'DUPLICATE', 'CANCELLED'):
        raise HTTPException(409, 'สร้างเคสต่อเนื่องได้จากเคสที่บันทึกแล้วและไม่ถูกยกเลิกเท่านั้น')
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    values = {
        field: getattr(source, field) for field in (
            'ticket_type_id', 'organization_id', 'contact_id', 'department_id',
            'course_or_exam_id', 'product_instance_id', 'module_id', 'environment',
            'browser_device', 'source_url', 'exam_or_course_context', 'category_id',
            'symptom_id', 'service_stage_id', 'severity', 'impact_scope',
            'severity_overridden_reason', 'current_tier', 'sla_policy_id', 'is_exam_window'
        )
    }
    if source.sla_exam_base_severity:
        values['severity'] = source.sla_exam_base_severity
    values.update(subject=body.subject or source.subject,
                  description=body.description if body.description is not None else source.description,
                  channel=body.channel or source.channel, status='NEW',
                  reported_at=now, created_at=now, created_by_id=user.id, owner_id=user.id,
                  assignee_id=None, master_ticket_id=source.id, ticket_no=next_ticket_number(db, now))
    try:
        ticket = Ticket(**values)
        db.add(ticket)
        db.flush()
        from app.services.routing import initialize_interval

        history = TicketStatusHistory(
            ticket_id=ticket.id,
            from_status=ticket.status,
            to_status=ticket.status,
            actor_id=user.id,
            created_at=now,
            details={
                "event": "CASE_CREATED",
                "recorded_by_id": user.id,
                "owner_id": user.id,
                "source_ticket_id": source.id,
            },
        )
        db.add(history)
        db.flush()
        sla_engine.apply_exam_window(db, ticket, now)
        sla_engine.sync_clock(db, ticket, now)
        sla_engine.update_breach(db, ticket, now)
        initialize_interval(db, ticket, now, history_id=history.id)
        assign_responsible_team(db, ticket, user.id, now)
        from app.services.ticket_relationships import add_link
        add_link(db, ticket.id, source.id, 'follow-up', user.id, 'Follow-up created from case')
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, 'สร้างเคสต่อเนื่องไม่สำเร็จ กรุณาโหลดหน้าใหม่แล้วลองอีกครั้ง') from None
    db.refresh(ticket)
    ticket.sla = sla_engine.measurement(db, ticket)
    return ticket


def editable_ticket(db, ticket_id, user, draft_only=False, action='แก้ไขหรือเปลี่ยนสถานะเคส'):
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id).with_for_update())
    if ticket is None:
        raise HTTPException(404, 'ไม่พบเคส')
    if draft_only:
        if ticket.created_by_id != user.id:
            raise HTTPException(403, 'แก้ไขเคสร่างได้เฉพาะผู้สร้าง')
        if ticket.status != 'DRAFT':
            raise HTTPException(409, 'แก้ไขทีละช่องได้เฉพาะเคสร่าง')
    else:
        role = user.role.name if user.role else None
        if role != 'Admin' and user.id not in (ticket.created_by_id, ticket.owner_id, ticket.assignee_id):
            raise HTTPException(403, f'{action}ได้เฉพาะผู้สร้าง เจ้าของเคส หรือผู้ดำเนินการ')
    return ticket


def commit_edit(db, ticket):
    try:
        now = sla_engine.utcnow()
        if ticket.status in OPEN_STATUSES:
            sla_engine.apply_exam_window(db, ticket, now)
            sla_engine.sync_clock(db, ticket, now)
            sla_engine.update_breach(db, ticket, now)
            assign_responsible_team(db, ticket, db.info.get('ticket_actor_id'), now)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, 'เคสถูกแก้ไขโดยผู้อื่น กรุณาโหลดหน้าใหม่แล้วลองอีกครั้ง') from None
    db.refresh(ticket)
    ticket.sla = sla_engine.measurement(db, ticket)
    return ticket


@router.patch('/tickets/{ticket_id}/draft-field', response_model=TicketOut)
def edit_draft_field(ticket_id: int, body: DraftFieldUpdate, db: Session = Depends(get_db),
                     user: User = Depends(require_capture)):
    ticket = editable_ticket(db, ticket_id, user, draft_only=True)

    data = {
    field: getattr(ticket, field)
    for field in TicketCreate.model_fields
    if field not in ('save_as_draft', 'created_for_user_id', 'tags', 'similarity_feedback_id', 'capture_seconds', 'reporter_name')
}
    data['reported_at'] = ticket.reported_at.replace(tzinfo=timezone.utc)
    data['save_as_draft'] = True
    data[body.field] = body.value

    # A parent selection changes the meaning of dependent IDs; never retain stale context.
    if body.field == 'organization_id' and body.value != ticket.organization_id:
        for field in ('contact_id', 'department_id', 'course_or_exam_id', 'product_instance_id',
                      'module_id', 'category_id', 'symptom_id', 'service_stage_id'):
            data[field] = None
    elif body.field == 'product_instance_id' and body.value != ticket.product_instance_id:
        for field in ('module_id', 'category_id', 'symptom_id', 'service_stage_id'):
            data[field] = None
    elif body.field == 'module_id' and body.value != ticket.module_id:
        data['category_id'] = None
    if body.field in ('organization_id', 'department_id'):
        data['is_exam_window'] = None
        if not ticket.severity_overridden_reason:
            data['severity'] = None
    from pydantic import ValidationError
    try:
        selection = TicketCreate.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(422, [{'loc': error['loc'], 'msg': error['msg']} for error in exc.errors()]) from None
    values, _, _ = capture_values(selection, db, validate_reported=False, allow_legacy_assessment=True)
    from app.services.categorization import snapshot, record_categories
    before = snapshot(db, ticket)
    product_changed = data['product_instance_id'] != ticket.product_instance_id
    for field, value in values.items():
        if field not in ('created_at', 'reported_at', 'status') and (
            field != 'sla_policy_id' or product_changed
        ):
            setattr(ticket, field, value)
    record_categories(db, ticket, user, before['tags'], before)
    return commit_edit(db, ticket)

@router.patch('/tickets/{ticket_id}/details', response_model=TicketOut)
def edit_ticket_details(
    ticket_id: int,
    body: TicketDetailsUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_capture),
):
    """
    Update business details of a NEW ticket.
    Lifecycle and system-managed fields cannot be changed here.
    """

    # 1. Check permission and lock the ticket
    ticket = editable_ticket(db, ticket_id, user)

    # 2. Only NEW tickets can use this endpoint
    if ticket.status != 'NEW':
        raise HTTPException(
            409,
            'แก้ไขข้อมูลรับเรื่องได้เฉพาะเคสสถานะใหม่',
        )

    from app.services.categorization import snapshot, record_categories
    before = snapshot(db, ticket)
    changes = body.model_dump(exclude_unset=True)
    changed_fields = body.model_fields_set

    # 3. Start from existing ticket data
    data = {
        field: getattr(ticket, field)
        for field in TicketCreate.model_fields
        if field not in ('save_as_draft', 'created_for_user_id', 'tags', 'similarity_feedback_id', 'capture_seconds', 'reporter_name')
    }

    data.update({
        key: value
        for key, value in changes.items()
        if key in TicketCreate.model_fields
    })

    # 4. Clear dependent selections when parent changes.
    # Keep a dependent value if the request explicitly supplies it.
    if (
        'organization_id' in changed_fields
        and data['organization_id'] != ticket.organization_id
    ):
        dependent_fields = (
            'contact_id',
            'department_id',
            'course_or_exam_id',
            'product_instance_id',
            'module_id',
            'category_id',
            'symptom_id',
            'service_stage_id',
        )

        for field in dependent_fields:
            if field not in changed_fields:
                data[field] = None

    elif (
        'product_instance_id' in changed_fields
        and data['product_instance_id'] != ticket.product_instance_id
    ):
        dependent_fields = (
            'module_id',
            'category_id',
            'symptom_id',
            'service_stage_id',
        )

        for field in dependent_fields:
            if field not in changed_fields:
                data[field] = None

    elif (
        'module_id' in changed_fields
        and data['module_id'] != ticket.module_id
        and 'category_id' not in changed_fields
    ):
        data['category_id'] = None

    # 5. Keep the original reported time.
    # Reported At has its own endpoint and validation.
    if data.get('reported_at') and data['reported_at'].tzinfo is None:
        data['reported_at'] = data['reported_at'].replace(
            tzinfo=timezone.utc
        )

    data['save_as_draft'] = False

    # 6. Validate all customer/product/category relationships
    from pydantic import ValidationError

    try:
        selection = TicketCreate.model_validate(data)
    except ValidationError as exc:
        raise HTTPException(
            422,
            [
                {
                    'loc': error['loc'],
                    'msg': error['msg'],
                }
                for error in exc.errors()
            ],
        ) from None

    values, complete, _ = capture_values(
        selection,
        db,
        validate_reported=False,
        allow_legacy_assessment=True,
    )

    # A NEW ticket must remain complete
    if not complete:
        raise HTTPException(
            422,
            'เคสใหม่ต้องมีลูกค้า หัวข้อ และช่องทาง',
        )

    # 7. Update business fields only.
    # Never overwrite status, ticket number or creation time.
    product_changed = (
        data['product_instance_id'] != ticket.product_instance_id
    )

    for field, value in values.items():
        if field in (
            'status',
            'created_at',
            'reported_at',
            'created_by_id',
            'ticket_no',
            'reopen_count',
            'resolved_at',
            'closed_at',
        ):
            continue

        if field == 'sla_policy_id' and not product_changed:
            continue

        setattr(ticket, field, value)

    # 8. Update additional context fields
    extra_fields = (
        'environment',
        'browser_device',
        'source_url',
        'exam_or_course_context',
    )

    for field in extra_fields:
        if field in changes:
            setattr(ticket, field, changes[field])

    # 9. Commit once
    record_categories(db, ticket, user, before['tags'], before)
    return commit_edit(db, ticket)

@router.patch('/tickets/{ticket_id}/reported-at', response_model=TicketOut)
def edit_reported_time(ticket_id: int, body: ReportedTimeUpdate, db: Session = Depends(get_db),
                       user: User = Depends(require_capture)):
    ticket = editable_ticket(db, ticket_id, user, action='แก้เวลาที่ลูกค้าแจ้ง')
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    reported = body.reported_at.astimezone(timezone.utc).replace(tzinfo=None)
    if reported > now or reported < now - timedelta(days=7):
        raise HTTPException(422, 'เวลาที่ลูกค้าแจ้งต้องอยู่ภายใน 7 วันที่ผ่านมา และไม่เกินเวลาปัจจุบัน')
    ticket.reported_at = reported
    ticket.is_exam_window = ticket.organization_id is not None and db.scalar(select(ExamWindow.id).where(
        ExamWindow.organization_id == ticket.organization_id, ExamWindow.is_active.is_(True),
        ExamWindow.starts_at <= reported, ExamWindow.ends_at > reported,
        or_(ExamWindow.department_id.is_(None), ExamWindow.department_id == ticket.department_id)
    ).limit(1)) is not None
    # The SLA engine is separate; do not invent or overwrite response/resolution clocks.
    return commit_edit(db, ticket)

@router.post('/tickets/{ticket_id}/resolve', response_model=TicketOut)
def resolve_ticket(
    ticket_id: int,
    body: TicketResolve,
    db: Session = Depends(get_db),
    user: User = Depends(require_capture),
):
    ticket = editable_ticket(db, ticket_id, user)
    from app.services.lifecycle import transition
    transition(db, ticket, body.model_dump() | {'status': 'RESOLVED'}, user)
    return commit_edit(db, ticket)


@router.patch('/tickets/{ticket_id}/status', response_model=TicketOut)
def update_ticket_status(ticket_id: int, payload: TicketStatusUpdatePayload,
                         db: Session = Depends(get_db), user: User = Depends(require_capture)):
    ticket = editable_ticket(db, ticket_id, user)
    from app.services.lifecycle import transition
    was_draft = ticket.status == "DRAFT"
    changes = payload.model_dump(exclude_unset=True)
    tag = unicodedata.normalize('NFC', changes.pop('problem_tag', None) or '').strip().casefold()
    transition(db, ticket, changes, user)
    if tag and ticket.status == 'RESOLVED':
        from app.services.categorization import record_categories, snapshot
        before = snapshot(db, ticket)
        if tag not in before['tags']:
            record_categories(db, ticket, user, before['tags'] + [tag], before)
    if was_draft and ticket.status == "NEW":
        ticket.ticket_no = next_ticket_number(db, datetime.now(timezone.utc).replace(tzinfo=None))
    return commit_edit(db, ticket)


@router.get('/tickets/queue-summary')
def queue_summary(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    today = (now + timedelta(hours=7)).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(hours=7)
    opened = Ticket.status.in_(OPEN_STATUSES)
    conditions = {
        'unassigned': and_(opened, Ticket.assignee_id.is_(None)),
        'mine': and_(opened, Ticket.assignee_id == user.id),
        'today': and_(Ticket.created_at >= today, Ticket.status.not_in(['DRAFT', 'DUPLICATE', 'CANCELLED'])),
        'drafts': and_(Ticket.status == 'DRAFT', Ticket.created_by_id == user.id),
    }
    result = db.execute(select(*(func.coalesce(func.sum(case((condition, 1), else_=0)), 0).label(name)
                                 for name, condition in conditions.items()))).mappings().one()
    from app.api.v1.endpoints.case_queue import sla_condition
    from app.db.models.master_data import SlaPolicyRule
    risk = db.scalar(select(func.count(Ticket.id)).where(
        opened, or_(sla_condition('risk', now), sla_condition('breached', now))))
    configured = db.scalar(select(SlaPolicyRule.id).where(SlaPolicyRule.is_active.is_(True)).limit(1)) is not None
    return dict(result) | {'sla_at_risk': risk if configured else None}


@router.get('/tickets', response_model=list[TicketOut])
def tickets(organization_id: int | None = Query(None, ge=1), open_only: bool = False,
            product_id: int | None = Query(None, ge=1), published_only: bool = False,
            mine: bool = False, unassigned: bool = False, drafts_only: bool = False, today_only: bool = False,
            q: str = Query('', max_length=255), ticket_status: str | None = None,
            offset: int = Query(0, ge=0), limit: int = Query(25, ge=1, le=100),
            db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    query = select(Ticket)
    if organization_id is not None:
        get_record(db, Organization, organization_id)
        query = query.where(Ticket.organization_id == organization_id)
    if open_only:
        query = query.where(Ticket.status.in_(OPEN_STATUSES))
    if mine:
        query = query.where(Ticket.assignee_id == user.id)
    if unassigned:
        query = query.where(Ticket.assignee_id.is_(None))
    if drafts_only:
        query = query.where(Ticket.status == 'DRAFT', Ticket.created_by_id == user.id)
    if published_only:
        query = query.where(Ticket.status != 'DRAFT')
    if product_id is not None:
        query = query.where(Ticket.product_instance_id.in_(
            select(ProductInstance.id).where(ProductInstance.product_id == product_id)
        ))
    if ticket_status is not None:
        if ticket_status not in TICKET_STATUSES:
            raise HTTPException(422, 'ไม่รู้จักสถานะนี้')
        query = query.where(Ticket.status == ticket_status)
    if today_only:
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        today = (now + timedelta(hours=7)).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(hours=7)
        query = query.where(Ticket.created_at >= today, Ticket.status.not_in(['DRAFT', 'DUPLICATE', 'CANCELLED']))
    if q.strip():
        query = query.where(or_(Ticket.subject.contains(q.strip(), autoescape=True),
                               Ticket.ticket_no.contains(q.strip(), autoescape=True)))
    ordering = (Ticket.created_at.asc(), Ticket.id.asc()) if drafts_only else (Ticket.created_at.desc(), Ticket.id.desc())
    rows = db.scalars(query.order_by(*ordering).offset(offset).limit(limit)).all()
    now = sla_engine.utcnow()
    schedule = sla_engine.schedule_for(db)
    for row in rows:
        row.sla = sla_engine.measurement(db, row, now, schedule)
    return rows


@router.get('/tickets/team-members')
def team_members(db: Session = Depends(get_db), user: User = Depends(require_capture)):
    role = user.role.name if user.role else None
    support_roles = select(Role.id).where(
        Role.name.in_({'Admin', 'Team Lead', 'Agent', 'Specialist', 'Developer'})
    )
    filters = [User.is_active.is_(True), User.id != user.id, User.role_id.in_(support_roles)]
    if role != 'Admin':
        if user.team_id is None:
            return []
        filters.append(User.team_id == user.team_id)
    return [{'id': u.id, 'name': getattr(u, 'name', None) or u.username}
            for u in db.scalars(select(User).where(*filters)).all()]


@router.get("/tickets/similar")
def search_similar_tickets(
    q: str = Query(..., min_length=1, max_length=20256),
    organization_id: int | None = Query(default=None, ge=1),
    product_instance_id: int | None = Query(default=None, ge=1),
    ticket_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(require_capture),
):


    """
    Search similar tickets.
    SIM-01, SIM-02, SIM-03, SIM-07, SIM-09
    """

    # ตรวจสอบความยาวข้อความหลังตัดช่องว่าง
    query = q.strip()

    from app.services.similarity import MIN_QUERY_LENGTH
    if len(query) < MIN_QUERY_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=f"พิมพ์อย่างน้อย {MIN_QUERY_LENGTH} ตัวอักษรเพื่อค้นหาเคสที่คล้ายกัน",
        )

    if ticket_id is not None:
        from app.services.lifecycle import authorize_view
        authorize_view(get_record(db, Ticket, ticket_id), user)
    try:
        # ค้นหาเคสที่คล้ายกัน โดยแสดงสูงสุด 5 รายการ
        items = search_with_deadline(
            db.get_bind(),
            q=query,
            organization_id=organization_id,
            product_instance_id=product_instance_id,
            limit=5,
            exclude_ticket_id=ticket_id,
        )

        feedback_id = None

        # บันทึกข้อเสนอทุกครั้งที่มีผลการค้นหาแสดงให้ผู้ใช้เลือก
        if items:
            feedback = SimilarityFeedback(
                ticket_id=None,
                suggested=[
                    {
                        "ticket_id": item["id"],
                        "score": item["score"],
                    }
                    for item in items
                ],
                decision=None,
                chosen_ticket_id=None,
                created_by_id=user.id,
                query=query,
                organization_id=organization_id,
                product_instance_id=product_instance_id,
            )

            db.add(feedback)
            db.commit()
            db.refresh(feedback)

            feedback_id = feedback.id

        return {
            "feedback_id": feedback_id,
            "count": len(items or []),
            "items": items or [],
            "decision_required": any(item['score'] >= DECISION_THRESHOLD for item in (items or [])),
            "available": items is not None,
        }

    except Exception:
        db.rollback()
        logging.exception("Similar ticket search failed")

        # Search ล้มเหลวต้องไม่ทำให้การสร้าง Ticket หลักหยุดทำงาน
        return {
            "feedback_id": None,
            "count": 0,
            "items": [],
            "decision_required": False,
            "available": False,
        }

@router.post('/tickets/similarity-feedback/{feedback_id}')
def save_similarity_feedback(
    feedback_id: int,
    body: SimilarityDecisionPayload,
    db: Session = Depends(get_db),
    user: User = Depends(require_capture),
):
    """
    Record the user's decision for a SIM suggestion.
    SIM-09 / KPI-10
    """

    feedback = feedback_for_user(db, feedback_id, user)
    if feedback.ticket_id is not None:
        raise HTTPException(409, 'บันทึกการตัดสินใจนี้ไปแล้ว กรุณาค้นหาใหม่')
    validate_choice(db, feedback, body.decision, body.chosen_ticket_id, body.ticket_id)
    feedback.decision = body.decision
    feedback.chosen_ticket_id = body.chosen_ticket_id
    reuse = None
    if body.decision == 'reuse':
        if body.reuse_values is None:
            raise HTTPException(422, 'กรุณาตรวจข้อมูลที่จะนำมาใช้ซ้ำก่อน')
        reuse = body.reuse_values.model_dump()
        # Reuse follows the destination customer and normal product/category validation.
        assessed, _, _ = capture_values(TicketCreate(organization_id=feedback.organization_id, **reuse), db)
        for field in ('severity', 'is_exam_window', 'severity_overridden_reason'):
            reuse[field] = assessed[field]
    elif body.reuse_values is not None:
        raise HTTPException(422, 'ข้อมูลที่ใช้ซ้ำใช้ได้เฉพาะเมื่อเลือก "ใช้วิธีแก้เดิม"')
    if body.ticket_id is not None:
        from app.services.lifecycle import authorize_case
        row = get_record(db, Ticket, body.ticket_id)
        authorize_case(row, user)
        query = f'{row.subject or chr(32)} {row.description or chr(32)}'.strip()
        if (feedback.query != query or feedback.organization_id != row.organization_id
                or feedback.product_instance_id != row.product_instance_id):
            raise HTTPException(409, 'ข้อมูลเคสเปลี่ยนไป กรุณาค้นหาใหม่')
        if reuse is not None:
            from app.services.categorization import snapshot, record_categories
            before = snapshot(db, row)
            for field, value in reuse.items():
                setattr(row, field, value)
            row.symptom_id = None
            row.service_stage_id = None
            record_categories(db, row, user, before['tags'], before)
            feedback.product_instance_id = row.product_instance_id
        attach_choice(db, feedback, row, user)
    elif reuse is not None:
        feedback.product_instance_id = reuse['product_instance_id']
    db.commit()
    return {'feedback_id': feedback.id, 'decision': feedback.decision, 'reuse_values': reuse,
            'chosen_ticket_id': feedback.chosen_ticket_id}


@router.get('/tickets/{ticket_id}', response_model=TicketOut)
def ticket(ticket_id: int, db: Session = Depends(get_db)):
    row = get_record(db, Ticket, ticket_id)
    row.sla = sla_engine.measurement(db, row)
    row.sla_breached = row.sla_breached or bool(row.sla and row.sla['breached'])
    row.labels = ticket_labels(db, row)
    return row


def ticket_labels(db, row):
    """Names shown on the case page so staff never see bare ids."""
    from app.db.models.master_data import Module, ProblemType, Symptom
    from app.db.models.user import Team

    def name(model, record_id, attribute='name'):
        record = db.get(model, record_id) if record_id else None
        return getattr(record, attribute, None) if record else None

    def person(user_id):
        user = db.get(User, user_id) if user_id else None
        return (user.full_name or user.username) if user else None

    return {
        'product_instance': name(ProductInstance, row.product_instance_id),
        'module': name(Module, row.module_id),
        'category': name(ProblemType, row.category_id),
        'symptom': name(Symptom, row.symptom_id),
        'team': name(Team, row.team_id),
        'assignee': person(row.assignee_id),
        'owner': person(row.owner_id),
    }


@router.get('/tickets/{ticket_id}/lifecycle-options')
def lifecycle_options(ticket_id: int, db: Session = Depends(get_db), user: User = Depends(require_capture)):
    from app.services.lifecycle import authorize_view
    from app.core.state_machine import TRANSITION_RULES
    from app.db.models.master_data import ProblemType
    row = get_record(db, Ticket, ticket_id)
    # แก้: เดิมเรียก authorize_case ซึ่งบังคับว่าต้องเป็น participant ของเคสนั้น
    # ทำให้คนที่แค่ "ดู" เคส (ไม่ใช่เจ้าของ/assignee) โดน 403 ทั้งที่แค่จะขอ
    # รายชื่อตัวเลือก (assignee list ฯลฯ) ไปแสดงผล ไม่ได้ขอแก้ไขอะไร
    # เปลี่ยนมาเช็คแค่ว่ามี support role ก็พอ — endpoint นี้เป็น read-only
    authorize_view(row, user)
    role = user.role.name if user.role else None
    policy_role = 'Agent' if role in {'Specialist', 'Developer', 'Team Lead'} else role
    actions = [str(rule['to'].value) for rule in TRANSITION_RULES
               if rule['from'] == row.status and policy_role in rule['roles']]
    if row.status not in {'CLOSED', 'CANCELLED', 'DUPLICATE'}:
        actions += ['CANCELLED', 'DUPLICATE']
    from app.services.lifecycle import CLOSING_STATUSES
    if role == 'Developer':
        actions = [action for action in actions if action not in CLOSING_STATUSES]
    # Offer only what PATCH /status will accept (same rule as editable_ticket): someone who has
    # already passed the case on, or only views it, should not see buttons that end in 403.
    if role != 'Admin' and user.id not in (row.created_by_id, row.owner_id, row.assignee_id):
        actions = []
    def choices(model, *filters):
        return [{'id': record.id, 'name': getattr(record, 'name', None) or record.username}
                for record in db.scalars(select(model).where(*filters)).all()]
    support_role_ids = select(Role.id).where(
        Role.name.in_({'Admin', 'Team Lead', 'Agent', 'Specialist', 'Developer'})
    )
    from app.services.lifecycle import has_customer_reply
    return {'actions': actions,
        'has_customer_reply': has_customer_reply(db, row.id),
        'assignees': choices(User, User.is_active.is_(True), User.role_id.in_(support_role_ids)),
        'causes': choices(CauseCode, CauseCode.is_active.is_(True)),
        'solutions': choices(SolutionCode, SolutionCode.is_active.is_(True)),
        'categories': choices(ProblemType, ProblemType.is_active.is_(True)),
        'instances': [
            {'id': instance.id, 'name': instance.name, 'product_id': instance.product_id}
            for instance in db.scalars(select(ProductInstance).where(
                ProductInstance.organization_id == row.organization_id,
                ProductInstance.is_active.is_(True)))
        ]}

@router.post('/tickets/auto-close-resolved', status_code=200)
def auto_close_resolved_tickets(
    business_days: int | None = Query(None, ge=1, le=30),
    db: Session = Depends(get_db),
    user: User = Depends(RoleChecker(['Admin']))
):
    """Run the CORE-03 auto-close now. The worker also runs it every cycle; without
    business_days the delay configured on the routing policy is used."""
    from app.services.auto_close import configured_days
    days = business_days or configured_days(db)
    closed_count = run_auto_close_resolved_tickets(db, allowed_business_days=days)
    return {"message": "ปิดเคสอัตโนมัติเรียบร้อย", "closed_tickets_count": closed_count,
            "business_days_threshold": days}



# # CAP-05 attachment paths are retained. New objects are private in MinIO.
ATTACHMENT_DIR = Path(os.getenv("ATTACHMENT_DIR", "/app/uploads/ticket-attachments"))


ATTACHMENT_READERS = {'Admin', 'Agent', 'Specialist', 'Developer', 'Team Lead', 'Executive'}


def _attachment_ticket(db, ticket_id, user, write=False):
    """SRS 3.2: support staff may read every case (including evidence) to triage
    unassigned work; only Admin or a case participant may add files."""
    ticket = get_record(db, Ticket, ticket_id)
    role = user.role.name if user.role else None
    participant = role == 'Admin' or user.id in (ticket.created_by_id, ticket.owner_id, ticket.assignee_id)
    if not participant and (write or role not in ATTACHMENT_READERS):
        raise HTTPException(403, 'คุณไม่มีสิทธิ์เพิ่มไฟล์ในเคสนี้' if write else 'คุณไม่มีสิทธิ์เปิดไฟล์แนบของเคสนี้')
    return ticket


def _attachment_record(db, ticket_id, attachment_id):
    row = db.scalar(select(TicketAttachment).where(
        TicketAttachment.id == attachment_id, TicketAttachment.ticket_id == ticket_id))
    if row is None:
        raise HTTPException(404, 'ไม่พบไฟล์แนบ')
    return row


def _attachment_json(row, user):
    from datetime import timedelta
    from jose import jwt
    from app.core.config import settings

    access = jwt.encode({
        'type': 'attachment', 'sub': str(user.id), 'ticket': row.ticket_id,
        'file': row.id, 'exp': datetime.now(timezone.utc) + timedelta(hours=1),
    }, settings.SECRET_KEY, algorithm='HS256')
    url = f'/api/v1/tickets/{row.ticket_id}/attachments/{row.id}/download?access={access}'
    return {'id': row.id, 'ticket_id': row.ticket_id, 'filename': row.original_name,
            'content_type': row.content_type, 'size_bytes': row.size_bytes,
            'uploaded_by_id': row.uploaded_by_id, 'created_at': row.created_at.isoformat(),
            'download_url': url,
            'thumbnail_url': url + '&mode=thumbnail' if row.content_type.startswith('image/') else None,
            'preview_url': url + '&mode=inline' if row.content_type.startswith('image/') else None}


@router.get('/tickets/{ticket_id}/attachments')
def list_ticket_attachments(ticket_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _attachment_ticket(db, ticket_id, user)
    rows = db.scalars(select(TicketAttachment).where(TicketAttachment.ticket_id == ticket_id)
                     .order_by(TicketAttachment.created_at, TicketAttachment.id))
    return [_attachment_json(row, user) for row in rows]


@router.get('/tickets/{ticket_id}/attachments/{attachment_id}/access')
def attachment_access(ticket_id: int, attachment_id: int, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    _attachment_ticket(db, ticket_id, user)
    return _attachment_json(_attachment_record(db, ticket_id, attachment_id), user)


@router.post('/tickets/{ticket_id}/attachments', status_code=201)
def upload_ticket_attachment(ticket_id: int, file: UploadFile = File(...),
                             db: Session = Depends(get_db), user: User = Depends(require_capture)):
    from app.services import attachment_storage as objects

    _attachment_ticket(db, ticket_id, user, write=True)
    original_name = Path((file.filename or 'attachment').replace('\\', '/')).name[:255]
    written = []
    try:
        row, written = objects.store_attachment(db, ticket_id, file.file, original_name, user.id)
        db.commit()
    except Exception as exc:
        db.rollback()
        objects.discard(written)
        if isinstance(exc, HTTPException):
            raise
        logging.exception('Attachment upload failed')
        raise HTTPException(503, 'บันทึกไฟล์ไม่สำเร็จ กรุณาลองใหม่') from None
    db.refresh(row)
    return _attachment_json(row, user)


@router.get('/tickets/{ticket_id}/attachments/{attachment_id}/download')
def download_ticket_attachment(
    ticket_id: int, attachment_id: int, access: str = '',
    mode: Literal['download', 'inline', 'thumbnail'] = 'download',
    db: Session = Depends(get_db), user: User = Depends(get_current_user),
):
    from urllib.parse import quote
    from jose import JWTError, jwt
    from minio.error import S3Error
    from app.core.config import settings
    from app.services import attachment_storage as objects

    _attachment_ticket(db, ticket_id, user)
    try:
        claims = jwt.decode(access, settings.SECRET_KEY, algorithms=['HS256'],
                            options={'require_exp': True})
        if (claims.get('type'), claims.get('sub'), claims.get('ticket'), claims.get('file')) != (
            'attachment', str(user.id), ticket_id, attachment_id,
        ):
            raise JWTError('Invalid attachment scope')
    except JWTError:
        raise HTTPException(403, 'ลิงก์ไฟล์หมดอายุหรือไม่ถูกต้อง กรุณาเปิดเคสใหม่อีกครั้ง') from None
    row = _attachment_record(db, ticket_id, attachment_id)
    if mode != 'download' and row.content_type not in objects.IMAGE_TYPES.values():
        raise HTTPException(415, 'ดูตัวอย่างได้เฉพาะไฟล์ภาพ')
    mime = 'image/webp' if mode == 'thumbnail' else row.content_type
    disposition = 'attachment' if mode == 'download' else 'inline'
    headers = {'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'}
    if not row.stored_name.startswith('minio/'):
        target = ATTACHMENT_DIR / Path(row.stored_name).name
        if not target.is_file():
            raise HTTPException(404, 'ไม่พบไฟล์ในที่จัดเก็บ กรุณาติดต่อผู้ดูแลระบบ')
        if mode == 'thumbnail':
            with target.open('rb') as stream:
                _, thumbnail = objects.image_thumbnail(stream)
            return Response(thumbnail, media_type=mime, headers=headers)
        return FileResponse(target, media_type=mime, filename=row.original_name,
                            content_disposition_type=disposition, headers=headers)
    key = row.stored_name.removeprefix('minio/')
    if mode == 'thumbnail':
        key += '.thumb.webp'
    try:
        result = objects.storage().get_object(objects.BUCKET, key)
    except S3Error as exc:
        if exc.code == 'NoSuchKey':
            raise HTTPException(404, 'ไม่พบไฟล์ในที่จัดเก็บ กรุณาติดต่อผู้ดูแลระบบ') from None
        logging.exception('Attachment read failed')
        raise HTTPException(503, 'ที่จัดเก็บไฟล์ไม่พร้อมใช้งานชั่วคราว กรุณาลองใหม่') from None
    except OSError:
        raise HTTPException(503, 'ที่จัดเก็บไฟล์ไม่พร้อมใช้งานชั่วคราว กรุณาลองใหม่') from None

    def chunks():
        try:
            yield from result.stream(64 * 1024)
        finally:
            result.close()
            result.release_conn()

    headers['Content-Disposition'] = f"{disposition}; filename*=UTF-8''{quote(row.original_name, safe='')}"
    return StreamingResponse(chunks(), media_type=mime, headers=headers)
