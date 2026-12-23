"""Phase 3 reporting layer (DSH-02, KPI-01..17, ADM-04).

rpt_ticket_metrics and rpt_ticket_event are summaries rebuilt by the routing
worker; Metabase never reads them directly, only the rpt_* views on top
(app/reporting/views.py). Neither table stores contact names, phone numbers,
e-mail addresses or case subjects.
"""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base_class import Base

# Component keys of workload_weight and their SRS 12.5 defaults.
WEIGHT_DEFAULTS = {
    "S1": 5,
    "S2": 3,
    "S3": 2,
    "S4": 1,
    "handoff_in": 1,
    "kb_article": 1,
}


class WorkloadWeight(Base):
    __tablename__ = "workload_weight"
    component: Mapped[str] = mapped_column(String(20), primary_key=True)
    points: Mapped[float] = mapped_column(Numeric(5, 2))
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class WorkloadWeightChange(Base):
    __tablename__ = "workload_weight_change"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    component: Mapped[str] = mapped_column(String(20))
    old_points: Mapped[float | None] = mapped_column(Numeric(5, 2))
    new_points: Mapped[float] = mapped_column(Numeric(5, 2))
    changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ReportRefreshState(Base):
    __tablename__ = "rpt_refresh_state"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    refreshed_at: Mapped[datetime | None] = mapped_column(DateTime)
    weights_version: Mapped[str | None] = mapped_column(String(64))
    tickets_refreshed: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)


class ReportDashboard(Base):
    """Metabase dashboard ids written by scripts/metabase_setup.py (D-21)."""

    __tablename__ = "report_dashboard"
    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    metabase_id: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class TicketMetrics(Base):
    __tablename__ = "rpt_ticket_metrics"
    ticket_id: Mapped[int] = mapped_column(ForeignKey("ticket.id", ondelete="CASCADE"), primary_key=True)
    ticket_no: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(24))
    is_draft: Mapped[bool] = mapped_column(Boolean, default=False)
    is_counted: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    is_open: Mapped[bool] = mapped_column(Boolean, default=False)
    is_resolved: Mapped[bool] = mapped_column(Boolean, default=False)

    severity: Mapped[str | None] = mapped_column(String(2))
    channel: Mapped[str | None] = mapped_column(String(50))
    channel_group: Mapped[str] = mapped_column(String(30))
    ticket_type: Mapped[str | None] = mapped_column(String(100))
    product_id: Mapped[int | None] = mapped_column(Integer)
    product_name: Mapped[str] = mapped_column(String(255))
    product_group: Mapped[str] = mapped_column(String(30))
    organization_id: Mapped[int | None] = mapped_column(Integer)
    organization_name: Mapped[str | None] = mapped_column(String(255))
    category_name: Mapped[str | None] = mapped_column(String(255))
    problem_key: Mapped[str | None] = mapped_column(String(40))
    problem_label: Mapped[str | None] = mapped_column(String(300))

    team_id: Mapped[int | None] = mapped_column(Integer, index=True)
    team_name: Mapped[str | None] = mapped_column(String(100))
    owner_id: Mapped[int | None] = mapped_column(Integer)
    owner_name: Mapped[str | None] = mapped_column(String(100))
    assignee_id: Mapped[int | None] = mapped_column(Integer)
    assignee_name: Mapped[str | None] = mapped_column(String(100))
    created_by_id: Mapped[int | None] = mapped_column(Integer)
    created_by_name: Mapped[str | None] = mapped_column(String(100))
    current_tier: Mapped[int | None] = mapped_column(Integer)

    reported_at: Mapped[datetime] = mapped_column(DateTime)
    reported_month: Mapped[str] = mapped_column(String(7), index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)
    resolved_month: Mapped[str | None] = mapped_column(String(7), index=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)

    age_days: Mapped[int | None] = mapped_column(Integer)
    age_bucket: Mapped[str | None] = mapped_column(String(8))
    age_bucket_order: Mapped[int | None] = mapped_column(Integer)

    has_sla: Mapped[bool] = mapped_column(Boolean, default=False)
    frt_seconds: Mapped[int | None] = mapped_column(Integer)
    frt_target_seconds: Mapped[int | None] = mapped_column(Integer)
    resolution_seconds: Mapped[int | None] = mapped_column(Integer)
    resolution_target_seconds: Mapped[int | None] = mapped_column(Integer)
    sla_breached: Mapped[bool] = mapped_column(Boolean, default=False)
    sla_evaluable: Mapped[bool] = mapped_column(Boolean, default=False)
    sla_met: Mapped[bool] = mapped_column(Boolean, default=False)
    sla_due_at: Mapped[datetime | None] = mapped_column(DateTime)
    sla_remaining_minutes: Mapped[int | None] = mapped_column(Integer)
    sla_at_risk: Mapped[bool] = mapped_column(Boolean, default=False)

    handoff_count: Mapped[int] = mapped_column(Integer, default=0)
    returned_count: Mapped[int] = mapped_column(Integer, default=0)
    tier1_seconds: Mapped[int | None] = mapped_column(Integer)
    tier0_seconds: Mapped[int | None] = mapped_column(Integer)
    ever_pending_customer: Mapped[bool] = mapped_column(Boolean, default=False)
    first_contact_resolution: Mapped[bool] = mapped_column(Boolean, default=False)
    reopen_count: Mapped[int] = mapped_column(Integer, default=0)
    fields_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    has_attachment: Mapped[bool] = mapped_column(Boolean, default=False)
    has_conversation: Mapped[bool] = mapped_column(Boolean, default=False)
    pending_days: Mapped[int | None] = mapped_column(Integer)
    workload_points: Mapped[float] = mapped_column(Numeric(10, 2), default=0)

    source_signature: Mapped[str] = mapped_column(String(400))
    refreshed_at: Mapped[datetime] = mapped_column(DateTime)


class TicketEvent(Base):
    __tablename__ = "rpt_ticket_event"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("ticket.id", ondelete="CASCADE"), index=True)
    # resolved | resolve_credit | handoff_in | reopened | returned | sim_shown
    kind: Mapped[str] = mapped_column(String(20), index=True)
    user_id: Mapped[int | None] = mapped_column(Integer)
    user_name: Mapped[str | None] = mapped_column(String(100))
    team_id: Mapped[int | None] = mapped_column(Integer, index=True)
    team_name: Mapped[str | None] = mapped_column(String(100))
    product_name: Mapped[str] = mapped_column(String(255))
    product_group: Mapped[str] = mapped_column(String(30))
    occurred_at: Mapped[datetime] = mapped_column(DateTime)
    month: Mapped[str] = mapped_column(String(7), index=True)
    points: Mapped[float] = mapped_column(Numeric(10, 2), default=0)
    detail: Mapped[str | None] = mapped_column(String(20))
