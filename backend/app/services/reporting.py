"""Reporting refresh (P3-KPI-02/03, D-22): rebuild rpt_ticket_metrics and rpt_ticket_event.

Times come from sla_engine.measurement(), the same code as the SLA card on the
case page, so dashboard numbers and the case page always agree. Months, age
buckets and channel/product groups are computed here so the rpt_* views stay
plain SQL. Refresh is incremental: open and draft cases every run, terminal
cases only when their source data changed, and everything when the workload
weights change (ADM-04).
"""
import hashlib
import time
from collections import defaultdict
from datetime import UTC, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select

from app.db.models.customer import Organization
from app.db.models.master_data import Module, ProblemType, Product, TicketType
from app.db.models.product import ProductInstance
from app.db.models.reporting import (
    WEIGHT_DEFAULTS,
    ReportRefreshState,
    TicketEvent,
    TicketMetrics,
    WorkloadWeight,
)
from app.db.models.routing import RoutingEvent, TierInterval
from app.db.models.similarity_feedback import SimilarityFeedback
from app.db.models.sla import SlaClock
from app.db.models.ticket import OPEN_STATUSES, Ticket
from app.db.models.ticket_attachment import TicketAttachment
from app.db.models.ticket_history import TicketStatusHistory
from app.db.models.user import Team, User
from app.db.models.work_category import TicketWorklog
from app.services.sla_engine import (
    intervals_for,
    measurement,
    rule_for,
    schedule_for,
    utcnow,
)

BANGKOK = ZoneInfo("Asia/Bangkok")
TERMINAL = {"CLOSED", "CANCELLED", "DUPLICATE"}
NOT_COUNTED = {"DRAFT", "DUPLICATE", "CANCELLED"}
RESOLVED = {"RESOLVED", "CLOSED"}
HANDOFF_KINDS = {"handoff", "auto_escalate"}
CHANNEL_GROUPS = {
    "portal": "Portal",
    "line_oa": "LINE OA",
    "line_personal": "LINE ส่วนตัว",
    "line_group": "LINE Group",
}
OTHER_CHANNEL = "อื่น ๆ"
PRODUCT_GROUPS = {"examplus": "ExamPlus", "geta": "GetA", "logbook": "Logbook"}
OTHER_PRODUCT = "บริการอื่น"
NO_PRODUCT = "ไม่ระบุผลิตภัณฑ์"
AGE_BUCKETS = ((1, "0-1", 1), (3, "2-3", 2), (7, "4-7", 3))
SIM_WINDOW = timedelta(days=7)
CHUNK = 500


def month_of(value):
    return value.replace(tzinfo=UTC).astimezone(BANGKOK).strftime("%Y-%m")


def age_bucket(days):
    for limit, label, order in AGE_BUCKETS:
        if days <= limit:
            return label, order
    return ">7", 4


def chunks(values, size=CHUNK):
    values = list(values)
    for start in range(0, len(values), size):
        yield values[start:start + size]


def load_weights(db):
    """Current weights; missing components get their SRS 12.5 default."""
    rows = {row.component: row for row in db.scalars(select(WorkloadWeight))}
    for component, points in WEIGHT_DEFAULTS.items():
        if component not in rows:
            rows[component] = WorkloadWeight(component=component, points=Decimal(points),
                                             updated_at=utcnow())
            db.add(rows[component])
    return {component: Decimal(str(row.points)) for component, row in rows.items()}


def weights_version(weights):
    text = "|".join(f"{key}={weights[key]:.2f}" for key in sorted(weights))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _seconds(start, end):
    return max(0, int((end - start).total_seconds()))


class _Lookups:
    """Names and groups loaded once per refresh instead of once per case."""

    def __init__(self, db):
        self.users = {row.id: (row.full_name or row.username, row.team_id)
                      for row in db.execute(select(User.id, User.full_name, User.username, User.team_id))}
        self.teams = dict(db.execute(select(Team.id, Team.name)).all())
        self.instances = {
            row.id: (row.product_id, row.name, row.code)
            for row in db.execute(select(ProductInstance.id, Product.id.label("product_id"), Product.name,
                                         Product.code).join(Product, Product.id == ProductInstance.product_id))
        }
        self.organizations = dict(db.execute(select(Organization.id, Organization.name)).all())
        self.types = dict(db.execute(select(TicketType.id, TicketType.name)).all())
        self.categories = {
            row.id: f"{row.module} · {row.name}" if row.module else row.name
            for row in db.execute(select(ProblemType.id, ProblemType.name, Module.name.label("module"))
                                  .outerjoin(Module, Module.id == ProblemType.module_id))
        }
        self.ticket_numbers = {}
        self.rules = {}

    def user(self, user_id):
        return self.users.get(user_id, (None, None)) if user_id else (None, None)

    def product(self, instance_id):
        if instance_id in self.instances:
            product_id, name, code = self.instances[instance_id]
            return product_id, name, PRODUCT_GROUPS.get((code or "").lower(), OTHER_PRODUCT)
        return None, NO_PRODUCT, OTHER_PRODUCT

    def rule(self, db, ticket):
        key = (ticket.sla_policy_id, ticket.product_instance_id, ticket.severity)
        if key not in self.rules:
            self.rules[key] = rule_for(db, ticket)
        return self.rules[key]


def _grouped(db, model, column, ids, order):
    rows = defaultdict(list)
    for part in chunks(ids):
        for row in db.scalars(select(model).where(column.in_(part)).order_by(*order)):
            rows[getattr(row, column.key)].append(row)
    return rows


def _ticket_set(db, column, ids, *conditions):
    found = set()
    for part in chunks(ids):
        found.update(db.scalars(select(column).where(column.in_(part), *conditions).distinct()))
    return found


def _signature(ticket, evidence, version):
    parts = (ticket.status, ticket.severity, ticket.owner_id, ticket.assignee_id, ticket.team_id,
             ticket.current_tier, ticket.routing_version, ticket.reopen_count, ticket.first_response_at,
             ticket.resolved_at, ticket.closed_at, ticket.product_instance_id, ticket.channel,
             ticket.ticket_type_id, ticket.category_id, ticket.organization_id, ticket.root_cause_code_id,
             ticket.resolution_code_id, ticket.master_ticket_id, ticket.kb_article_id, ticket.sla_breached,
             ticket.sla_policy_id, evidence, version)
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()


def _problem(ticket, lookups):
    if ticket.master_ticket_id:
        number = lookups.ticket_numbers.get(ticket.master_ticket_id) or f"#{ticket.master_ticket_id}"
        return f"master:{ticket.master_ticket_id}", f"เคสร่ม {number}"
    if ticket.category_id:
        return f"category:{ticket.category_id}", lookups.categories.get(ticket.category_id)
    return None, None


def _event(ticket, kind, user_id, occurred_at, product, lookups, points=Decimal(0), detail=None):
    name, team_id = lookups.user(user_id)
    return TicketEvent(ticket_id=ticket.id if ticket is not None else None, kind=kind, user_id=user_id,
                       user_name=name, team_id=team_id, team_name=lookups.teams.get(team_id),
                       product_name=product[1], product_group=product[2], occurred_at=occurred_at,
                       month=month_of(occurred_at), points=points, detail=detail)


def build_ticket(db, ticket, now, schedule, weights, lookups, data):
    """Return (metrics row, events) for one case. `data` holds pre-loaded history."""
    product = lookups.product(ticket.product_instance_id)
    owner_name, owner_team = lookups.user(ticket.owner_id)
    creator_name, creator_team = lookups.user(ticket.created_by_id)
    draft = ticket.status == "DRAFT"
    counted = ticket.status not in NOT_COUNTED
    is_open = ticket.status in OPEN_STATUSES
    team_id = ticket.team_id or (creator_team if draft else owner_team)
    age = _seconds(ticket.reported_at, now) // 86400
    bucket, bucket_order = age_bucket(age) if is_open or draft else (None, None)
    problem_key, problem_label = _problem(ticket, lookups)
    resolved = ticket.status in RESOLVED and ticket.resolved_at is not None
    # Routing writes history rows with from_status == to_status; only real transitions count.
    history = [entry for entry in data["history"].get(ticket.id, []) if entry.from_status != entry.to_status]
    routing = data["routing"].get(ticket.id, [])
    row = TicketMetrics(
        ticket_id=ticket.id, ticket_no=ticket.ticket_no, status=ticket.status, is_draft=draft,
        is_counted=counted, is_open=is_open, is_resolved=resolved, severity=ticket.severity,
        channel=ticket.channel, channel_group=CHANNEL_GROUPS.get(ticket.channel, OTHER_CHANNEL),
        ticket_type=lookups.types.get(ticket.ticket_type_id), product_id=product[0],
        product_name=product[1], product_group=product[2], organization_id=ticket.organization_id,
        organization_name=lookups.organizations.get(ticket.organization_id),
        category_name=lookups.categories.get(ticket.category_id), problem_key=problem_key,
        problem_label=problem_label, team_id=team_id, team_name=lookups.teams.get(team_id),
        owner_id=ticket.owner_id, owner_name=owner_name, assignee_id=ticket.assignee_id,
        assignee_name=lookups.user(ticket.assignee_id)[0], created_by_id=ticket.created_by_id,
        created_by_name=creator_name, current_tier=ticket.current_tier, reported_at=ticket.reported_at,
        reported_month=month_of(ticket.reported_at), resolved_at=ticket.resolved_at if resolved else None,
        resolved_month=month_of(ticket.resolved_at) if resolved else None, closed_at=ticket.closed_at,
        age_days=age if bucket else None, age_bucket=bucket, age_bucket_order=bucket_order,
        reopen_count=ticket.reopen_count or 0, refreshed_at=now, source_signature=data["signature"],
        has_attachment=ticket.id in data["attachments"], has_conversation=ticket.id in data["conversations"],
        workload_points=Decimal(0),
    )
    if draft:
        return row, []

    state = measurement(db, ticket, now, schedule, rule=lookups.rule(db, ticket),
                        intervals=data["clocks"].get(ticket.id) or intervals_for(db, ticket))
    breached = bool(ticket.sla_breached or (state and state["breached"]))
    row.has_sla = state is not None
    if state:
        row.frt_target_seconds = state["first_response"]["target_seconds"]
        row.resolution_target_seconds = state["resolution"]["target_seconds"]
        if ticket.first_response_at:
            row.frt_seconds = state["first_response"]["elapsed_seconds"]
        if resolved:
            row.resolution_seconds = state["resolution"]["elapsed_seconds"]
        if is_open and state["remaining_seconds"] is not None:
            row.sla_remaining_minutes = int(state["remaining_seconds"] // 60)
    row.sla_breached = breached
    row.sla_evaluable = bool(row.has_sla and counted and (resolved or breached))
    row.sla_met = row.sla_evaluable and not breached
    row.sla_due_at = ticket.sla_due_at
    row.sla_at_risk = bool(is_open and ticket.sla_risk_at and ticket.sla_risk_at <= now)

    handoffs = [event for event in routing if event.kind in HANDOFF_KINDS]
    returns = [event for event in routing if event.kind == "return"]
    row.handoff_count, row.returned_count = len(handoffs), len(returns)
    tiers = defaultdict(int)
    for interval in data["tiers"].get(ticket.id, []):
        tiers[interval.tier] += _seconds(interval.entered_at, interval.exited_at or now)
    row.tier1_seconds, row.tier0_seconds = tiers.get(1), tiers.get(0)
    row.ever_pending_customer = any(entry.to_status == "PENDING_CUSTOMER" for entry in history) or any(
        clock.status == "PENDING_CUSTOMER" for clock in data["clocks"].get(ticket.id, []))
    row.first_contact_resolution = resolved and not handoffs and not row.ever_pending_customer
    row.fields_complete = all((ticket.organization_id, ticket.product_instance_id,
                               ticket.root_cause_code_id, ticket.resolution_code_id))
    if ticket.status in {"PENDING_CUSTOMER", "PENDING_EXTERNAL"}:
        since = max((entry.created_at for entry in history if entry.to_status == ticket.status),
                    default=ticket.reported_at)
        row.pending_days = _seconds(since, now) // 86400

    if not counted:
        return row, []
    events = []
    if resolved and ticket.owner_id:
        points = weights.get(ticket.severity, Decimal(0))
        if ticket.kb_article_id:
            points += weights["kb_article"]
        events.append(_event(ticket, "resolve_credit", ticket.owner_id, ticket.resolved_at, product,
                             lookups, points))
    for event in handoffs:
        if event.to_user_id:
            events.append(_event(ticket, "handoff_in", event.to_user_id, event.created_at, product,
                                 lookups, weights["handoff_in"]))
    for event in returns:
        events.append(_event(ticket, "returned", event.to_user_id or ticket.owner_id, event.created_at,
                             product, lookups))
    resolutions = [entry for entry in history if entry.to_status == "RESOLVED"]
    if not resolutions and resolved:
        events.append(_event(ticket, "resolved", ticket.owner_id, ticket.resolved_at, product, lookups))
    for entry in resolutions:
        events.append(_event(ticket, "resolved", ticket.owner_id, entry.created_at, product, lookups))
    for entry in history:
        if entry.to_status == "REOPENED":
            events.append(_event(ticket, "reopened", ticket.owner_id, entry.created_at, product, lookups))
    row.workload_points = sum((event.points for event in events), Decimal(0))
    return row, events


def _sim_events(db, lookups, since):
    query = select(SimilarityFeedback).order_by(SimilarityFeedback.id)
    if since is not None:
        query = query.where(SimilarityFeedback.created_at >= since)
    events = []
    for feedback in db.scalars(query):
        if not feedback.suggested:
            continue
        product = lookups.product(feedback.product_instance_id)
        events.append(_event(None, "sim_shown", feedback.created_by_id, feedback.created_at, product,
                             lookups, detail=feedback.decision))
    return events


def refresh_reporting(db, now=None, full=False):
    """Rebuild changed rows; returns a summary. Safe to run concurrently (row lock)."""
    started = time.monotonic()
    now = now or utcnow()
    state = db.scalar(select(ReportRefreshState).where(ReportRefreshState.id == 1).with_for_update())
    if state is None:
        state = ReportRefreshState(id=1)
        db.add(state)
    weights = load_weights(db)
    version = weights_version(weights)
    full = full or state.refreshed_at is None or state.weights_version != version
    lookups = _Lookups(db)
    schedule = schedule_for(db)

    tickets = db.scalars(select(Ticket).order_by(Ticket.id)).all()
    lookups.ticket_numbers = {ticket.id: ticket.ticket_no for ticket in tickets}
    ids = [ticket.id for ticket in tickets]
    attachments = _ticket_set(db, TicketAttachment.ticket_id, ids)
    conversations = _ticket_set(db, TicketWorklog.ticket_id, ids, TicketWorklog.is_internal.is_(False))
    existing = dict(db.execute(select(TicketMetrics.ticket_id, TicketMetrics.source_signature)).all())
    signatures, stale = {}, []
    for ticket in tickets:
        evidence = (ticket.id in attachments, ticket.id in conversations)
        signatures[ticket.id] = _signature(ticket, evidence, version)
        if (full or ticket.status not in TERMINAL
                or existing.get(ticket.id) != signatures[ticket.id]):
            stale.append(ticket)
    stale_ids = [ticket.id for ticket in stale]
    data = {
        "attachments": attachments,
        "conversations": conversations,
        "clocks": _grouped(db, SlaClock, SlaClock.ticket_id, stale_ids, (SlaClock.id,)),
        "history": _grouped(db, TicketStatusHistory, TicketStatusHistory.ticket_id, stale_ids,
                            (TicketStatusHistory.created_at, TicketStatusHistory.id)),
        "routing": _grouped(db, RoutingEvent, RoutingEvent.ticket_id, stale_ids, (RoutingEvent.id,)),
        "tiers": _grouped(db, TierInterval, TierInterval.ticket_id, stale_ids, (TierInterval.id,)),
    }
    for part in chunks(stale_ids):
        db.execute(delete(TicketEvent).where(TicketEvent.ticket_id.in_(part)))
        db.execute(delete(TicketMetrics).where(TicketMetrics.ticket_id.in_(part)))
    for ticket in stale:
        data["signature"] = signatures[ticket.id]
        row, events = build_ticket(db, ticket, now, schedule, weights, lookups, data)
        db.add(row)
        db.add_all(events)
        # KPI-02: keep ticket.workload_points equal to the case's credited points.
        points = None if ticket.status == "DRAFT" else row.workload_points
        current = None if ticket.workload_points is None else Decimal(str(ticket.workload_points))
        if current != points:
            ticket.workload_points = points

    sim_since = None if full else now - SIM_WINDOW
    sim_delete = delete(TicketEvent).where(TicketEvent.kind == "sim_shown")
    if sim_since is not None:
        sim_delete = sim_delete.where(TicketEvent.occurred_at >= sim_since)
    db.execute(sim_delete)
    db.add_all(_sim_events(db, lookups, sim_since))

    state.refreshed_at = now
    state.weights_version = version
    state.tickets_refreshed = len(stale)
    state.duration_ms = int((time.monotonic() - started) * 1000)
    db.commit()
    return {"refreshed_at": now, "tickets_refreshed": len(stale), "full": full,
            "duration_ms": state.duration_ms}
