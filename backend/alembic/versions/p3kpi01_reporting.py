"""Phase 3 reporting layer: workload weights, KPI summary tables and rpt_* views.

P3-KPI-01..04, DSH-02, ADM-04. New tables only; existing data is untouched.
The summary tables fill on the next routing-worker cycle (or POST /reports/refresh).
"""
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op
from app.services.reporting_views import create_views, drop_views

revision = "p3kpi01_reporting"
down_revision = "por04_email_portal"
branch_labels = None
depends_on = None

DEFAULT_WEIGHTS = {"S1": 5, "S2": 3, "S3": 2, "S4": 1, "handoff_in": 1, "kb_article": 1}


def upgrade():
    weight = op.create_table(
        "workload_weight",
        sa.Column("component", sa.String(20), primary_key=True),
        sa.Column("points", sa.Numeric(5, 2), nullable=False),
        sa.Column("updated_by_id", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.bulk_insert(weight, [
        {"component": key, "points": value, "updated_by_id": None, "updated_at": datetime.now(UTC).replace(tzinfo=None)}
        for key, value in DEFAULT_WEIGHTS.items()
    ])
    op.create_table(
        "workload_weight_change",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("component", sa.String(20), nullable=False),
        sa.Column("old_points", sa.Numeric(5, 2), nullable=True),
        sa.Column("new_points", sa.Numeric(5, 2), nullable=False),
        sa.Column("changed_by_id", sa.Integer, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("changed_at", sa.DateTime, nullable=False, index=True),
    )
    op.create_table(
        "rpt_refresh_state",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("refreshed_at", sa.DateTime, nullable=True),
        sa.Column("weights_version", sa.String(64), nullable=True),
        sa.Column("tickets_refreshed", sa.Integer, nullable=False, server_default="0"),
        sa.Column("duration_ms", sa.Integer, nullable=False, server_default="0"),
    )
    op.create_table(
        "report_dashboard",
        sa.Column("key", sa.String(32), primary_key=True),
        sa.Column("metabase_id", sa.Integer, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    flag = lambda name: sa.Column(name, sa.Boolean, nullable=False, server_default=sa.false())
    op.create_table(
        "rpt_ticket_metrics",
        sa.Column("ticket_id", sa.Integer, sa.ForeignKey("ticket.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("ticket_no", sa.String(32)),
        sa.Column("status", sa.String(24), nullable=False),
        flag("is_draft"), flag("is_counted"), flag("is_open"), flag("is_resolved"),
        sa.Column("severity", sa.String(2)),
        sa.Column("channel", sa.String(50)),
        sa.Column("channel_group", sa.String(30), nullable=False),
        sa.Column("ticket_type", sa.String(100)),
        sa.Column("product_id", sa.Integer),
        sa.Column("product_name", sa.String(255), nullable=False),
        sa.Column("product_group", sa.String(30), nullable=False),
        sa.Column("organization_id", sa.Integer),
        sa.Column("organization_name", sa.String(255)),
        sa.Column("category_name", sa.String(255)),
        sa.Column("problem_key", sa.String(40)),
        sa.Column("problem_label", sa.String(300)),
        sa.Column("team_id", sa.Integer, index=True),
        sa.Column("team_name", sa.String(100)),
        sa.Column("owner_id", sa.Integer),
        sa.Column("owner_name", sa.String(100)),
        sa.Column("assignee_id", sa.Integer),
        sa.Column("assignee_name", sa.String(100)),
        sa.Column("created_by_id", sa.Integer),
        sa.Column("created_by_name", sa.String(100)),
        sa.Column("current_tier", sa.Integer),
        sa.Column("reported_at", sa.DateTime, nullable=False),
        sa.Column("reported_month", sa.String(7), nullable=False, index=True),
        sa.Column("resolved_at", sa.DateTime),
        sa.Column("resolved_month", sa.String(7), index=True),
        sa.Column("closed_at", sa.DateTime),
        sa.Column("age_days", sa.Integer),
        sa.Column("age_bucket", sa.String(8)),
        sa.Column("age_bucket_order", sa.Integer),
        flag("has_sla"),
        sa.Column("frt_seconds", sa.Integer),
        sa.Column("frt_target_seconds", sa.Integer),
        sa.Column("resolution_seconds", sa.Integer),
        sa.Column("resolution_target_seconds", sa.Integer),
        flag("sla_breached"), flag("sla_evaluable"), flag("sla_met"),
        sa.Column("sla_due_at", sa.DateTime),
        sa.Column("sla_remaining_minutes", sa.Integer),
        flag("sla_at_risk"),
        sa.Column("handoff_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("returned_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("tier1_seconds", sa.Integer),
        sa.Column("tier0_seconds", sa.Integer),
        flag("ever_pending_customer"), flag("first_contact_resolution"),
        sa.Column("reopen_count", sa.Integer, nullable=False, server_default="0"),
        flag("fields_complete"), flag("has_attachment"), flag("has_conversation"),
        sa.Column("pending_days", sa.Integer),
        sa.Column("workload_points", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("source_signature", sa.String(400), nullable=False),
        sa.Column("refreshed_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_rpt_ticket_metrics_is_counted", "rpt_ticket_metrics", ["is_counted"])
    op.create_table(
        "rpt_ticket_event",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("ticket_id", sa.Integer, sa.ForeignKey("ticket.id", ondelete="CASCADE"), nullable=True, index=True),
        sa.Column("kind", sa.String(20), nullable=False, index=True),
        sa.Column("user_id", sa.Integer),
        sa.Column("user_name", sa.String(100)),
        sa.Column("team_id", sa.Integer, index=True),
        sa.Column("team_name", sa.String(100)),
        sa.Column("product_name", sa.String(255), nullable=False),
        sa.Column("product_group", sa.String(30), nullable=False),
        sa.Column("occurred_at", sa.DateTime, nullable=False),
        sa.Column("month", sa.String(7), nullable=False, index=True),
        sa.Column("points", sa.Numeric(10, 2), nullable=False, server_default="0"),
        sa.Column("detail", sa.String(20)),
    )
    create_views(op.get_bind())


def downgrade():
    drop_views(op.get_bind())
    op.drop_table("rpt_ticket_event")
    op.drop_index("ix_rpt_ticket_metrics_is_counted", table_name="rpt_ticket_metrics")
    op.drop_table("rpt_ticket_metrics")
    op.drop_table("report_dashboard")
    op.drop_table("rpt_refresh_state")
    op.drop_table("workload_weight_change")
    op.drop_table("workload_weight")
