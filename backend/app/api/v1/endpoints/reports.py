"""Phase 3 reporting API: workload weights (ADM-04), refresh, and signed dashboard links (DSH-03/06).

People never sign in to Metabase. ISMS checks the role here and signs a short-lived
static-embedding token (D-20). The team dashboard's team_id is locked inside the
token: a team lead always gets their own team, whatever the browser asks for.
"""
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from jose import jwt
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import RoleChecker, get_current_user, require_admin
from app.core.config import settings
from app.db.models.reporting import (
    WEIGHT_DEFAULTS,
    ReportDashboard,
    ReportRefreshState,
    WorkloadWeight,
    WorkloadWeightChange,
)
from app.db.models.user import Team, User
from app.db.session import get_db
from app.jobs.metabase_cards import PRODUCT_GROUPS, grid_rows
from app.services.report_summary import first_month, month_list, summary
from app.services.reporting import load_weights, refresh_reporting

router = APIRouter(dependencies=[Depends(get_current_user)], tags=["Reports & KPI"])
Database = Annotated[Session, Depends(get_db)]
report_viewer = RoleChecker(["Admin", "Team Lead", "Executive"])
AdminUser = Annotated[User, Depends(require_admin)]
Viewer = Annotated[User, Depends(report_viewer)]

WEIGHT_LABELS = {
    "S1": "เคส S1 Critical",
    "S2": "เคส S2 High",
    "S3": "เคส S3 Medium",
    "S4": "เคส S4 Low",
    "handoff_in": "รับเคสที่ถูกส่งต่อเข้ามา (ต่อครั้ง)",
    "kb_article": "เคสที่สร้างบทความ KB (มีผลหลัง Phase 5)",
}
# Which roles may open which dashboard (SRS 3.2, PRD DSH-06).
DASHBOARD_ROLES = {
    "executive": {"Executive", "Admin"},
    "team": {"Team Lead", "Executive", "Admin"},
    "customers": {"Team Lead", "Executive", "Admin"},
}
# Dashboards whose every query is filtered by a locked team_id (0 = all teams).
TEAM_LOCKED = {"team", "customers"}
ALL_TEAMS = 0


def utc(value):
    return value.replace(tzinfo=UTC).isoformat() if value else None


def _refresh_state(db):
    state = db.get(ReportRefreshState, 1)
    return {
        "refreshed_at": utc(state.refreshed_at) if state else None,
        "tickets_refreshed": state.tickets_refreshed if state else 0,
        "duration_ms": state.duration_ms if state else 0,
    }


def _weights_payload(db):
    load_weights(db)
    rows = {row.component: row for row in db.scalars(select(WorkloadWeight))}
    names = dict(db.execute(select(User.id, User.username)).all())
    history = db.scalars(select(WorkloadWeightChange)
                         .order_by(WorkloadWeightChange.changed_at.desc(), WorkloadWeightChange.id.desc())
                         .limit(20)).all()
    return {
        "weights": [
            {"component": key, "label": WEIGHT_LABELS[key], "points": float(rows[key].points),
             "default": WEIGHT_DEFAULTS[key], "updated_at": utc(rows[key].updated_at),
             "updated_by": names.get(rows[key].updated_by_id)}
            for key in WEIGHT_DEFAULTS
        ],
        "history": [
            {"component": row.component, "label": WEIGHT_LABELS.get(row.component, row.component),
             "old_points": float(row.old_points) if row.old_points is not None else None,
             "new_points": float(row.new_points), "changed_by": names.get(row.changed_by_id),
             "changed_at": utc(row.changed_at)}
            for row in history
        ],
        "refresh": _refresh_state(db),
    }


class WeightsInput(BaseModel):
    weights: dict[str, Decimal] = Field(min_length=1)


@router.get("/admin/workload-weights", dependencies=[Depends(report_viewer)])
def get_weights(db: Database):
    payload = _weights_payload(db)
    db.commit()  # persists defaults the first time
    return payload


@router.put("/admin/workload-weights")
def set_weights(body: WeightsInput, db: Database, user: AdminUser):
    unknown = set(body.weights) - set(WEIGHT_DEFAULTS)
    if unknown:
        raise HTTPException(422, f"ไม่รู้จักรายการน้ำหนัก: {', '.join(sorted(unknown))}")
    for key, value in body.weights.items():
        if value < 0 or value > 100 or value != value.quantize(Decimal("0.01")):
            raise HTTPException(422, f"{WEIGHT_LABELS[key]}: ใส่ได้ 0–100 คะแนน ทศนิยมไม่เกิน 2 ตำแหน่ง")
    current = load_weights(db)
    now = datetime.now(UTC).replace(tzinfo=None)
    changed = 0
    for key, value in body.weights.items():
        if current[key] == value:
            continue
        row = db.get(WorkloadWeight, key)
        db.add(WorkloadWeightChange(component=key, old_points=current[key], new_points=value,
                                    changed_by_id=user.id, changed_at=now))
        row.points, row.updated_by_id, row.updated_at = value, user.id, now
        changed += 1
    db.commit()
    payload = _weights_payload(db)
    payload["changed"] = changed
    return payload


@router.post("/reports/refresh")
def refresh_now(db: Database, user: AdminUser):
    """Admin: rebuild the KPI tables now instead of waiting for the next worker cycle."""
    result = refresh_reporting(db)
    return {**result, "refreshed_at": utc(result["refreshed_at"])}


@router.get("/reports/status", dependencies=[Depends(report_viewer)])
def report_status(db: Database):
    return _refresh_state(db)


def _team_scope(db, user, dashboard, requested):
    if dashboard not in TEAM_LOCKED:
        return None
    if user.role.name == "Team Lead":
        if not user.team_id:
            raise HTTPException(409, "บัญชีหัวหน้าทีมนี้ยังไม่ได้อยู่ในทีม จึงเปิดแดชบอร์ดทีมไม่ได้")
        return user.team_id  # locked: any requested team_id is ignored
    if requested in (None, ALL_TEAMS):
        return ALL_TEAMS
    if not db.get(Team, requested):
        raise HTTPException(404, "ไม่พบทีมนี้")
    return requested


@router.get("/reports/embed/{dashboard}")
def embed_link(dashboard: str, db: Database, user: Viewer,
               team_id: Annotated[int | None, Query(ge=0)] = None):
    if dashboard not in DASHBOARD_ROLES:
        raise HTTPException(404, "ไม่พบแดชบอร์ดนี้")
    if user.role.name not in DASHBOARD_ROLES[dashboard]:
        raise HTTPException(403, "บัญชีนี้ไม่มีสิทธิ์ดูแดชบอร์ดนี้")
    scope = _team_scope(db, user, dashboard, team_id)
    if not settings.METABASE_SITE_URL or not settings.METABASE_EMBED_SECRET:
        raise HTTPException(503, "ยังไม่ได้ตั้งค่า Metabase (METABASE_SITE_URL, METABASE_EMBED_SECRET)")
    record = db.get(ReportDashboard, dashboard)
    if record is None:
        raise HTTPException(503, "ยังไม่ได้สร้างแดชบอร์ดใน Metabase — ให้ผู้ดูแลรัน scripts/metabase_setup.py")
    expires = datetime.now(UTC) + timedelta(minutes=settings.METABASE_EMBED_MINUTES)
    params = {} if scope is None else {"team_id": scope}
    token = jwt.encode({"resource": {"dashboard": record.metabase_id}, "params": params,
                        "exp": int(expires.timestamp())},
                       settings.METABASE_EMBED_SECRET, algorithm="HS256")
    teams = []
    if dashboard in TEAM_LOCKED and user.role.name != "Team Lead":
        teams = [{"id": row.id, "name": row.name} for row in db.scalars(select(Team).order_by(Team.name))]
    return {
        "dashboard": dashboard,
        "url": f"{settings.METABASE_SITE_URL.rstrip('/')}/embed/dashboard/{token}#bordered=false&titled=false",
        "expires_at": expires.isoformat(),
        "team_id": scope,
        "team_locked": user.role.name == "Team Lead" and scope is not None,
        "teams": teams,
        "grid_rows": grid_rows(dashboard),  # lets the page size the iframe so it never scrolls inside
        "months": month_list(first_month(db)),
        "products": PRODUCT_GROUPS,
        **_refresh_state(db),
    }


@router.get("/reports/summary/{dashboard}")
def report_summary(dashboard: str, db: Database, user: Viewer,
                   team_id: Annotated[int | None, Query(ge=0)] = None,
                   month: Annotated[str | None, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")] = None,
                   product: str | None = None):
    """Cards above the dashboard, scoped exactly like the embed link (team lock included)."""
    if dashboard not in DASHBOARD_ROLES:
        raise HTTPException(404, "ไม่พบแดชบอร์ดนี้")
    if user.role.name not in DASHBOARD_ROLES[dashboard]:
        raise HTTPException(403, "บัญชีนี้ไม่มีสิทธิ์ดูแดชบอร์ดนี้")
    if product is not None and product not in PRODUCT_GROUPS:
        raise HTTPException(422, "ไม่รู้จักผลิตภัณฑ์นี้")
    scope = _team_scope(db, user, dashboard, team_id)
    return summary(db, dashboard, team_id=scope or None, month=month, product=product)
