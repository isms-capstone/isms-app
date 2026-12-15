from datetime import time

from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.db.migration_state import require_current_schema
from app.db.models.user import Role, User, Team
from app.db.models.master_data import (
    TicketType,
    SlaPolicy,
    SlaPolicyRule,
    BusinessCalendar,
)
import logging

from app.core.config import settings
from app.core.security import get_password_hash

LOCAL_ADMIN_PASSWORD = "Admin@123456"


DEFAULT_TICKET_TYPES = [
    "Issues",
    "Bugs",
    "Request",
    "Question",
    "Export Data",
    "Data Transfer",
    "Data Recovery",
    "Change Request",
]



DEFAULT_SLA_POLICY = {
    "name": "Default SLA Policy",
    "description": "บริษัทใช้เป็นค่าเริ่มต้นสำหรับทุกลูกค้า",
}

DEFAULT_SLA_RULES = [
    {
        "severity": "S1",
        "first_response_value": 15,
        "first_response_unit": "MINUTES",
        "resolution_min_value": 5,
        "resolution_max_value": 5,
        "resolution_unit": "HOURS",
        "business_hours_only": False,
    },
    {
        "severity": "S2",
        "first_response_value": 30,
        "first_response_unit": "MINUTES",
        "resolution_min_value": 1,
        "resolution_max_value": 1,
        "resolution_unit": "BUSINESS_DAYS",
        "business_hours_only": True,
    },
    {
        "severity": "S3",
        "first_response_value": 4,
        "first_response_unit": "HOURS",
        "resolution_min_value": 1,
        "resolution_max_value": 3,
        "resolution_unit": "BUSINESS_DAYS",
        "business_hours_only": True,
    },
    {
        "severity": "S4",
        "first_response_value": 1,
        "first_response_unit": "BUSINESS_DAYS",
        "resolution_min_value": 5,
        "resolution_max_value": 10,
        "resolution_unit": "BUSINESS_DAYS",
        "business_hours_only": True,
    },
]

DEFAULT_BUSINESS_CALENDAR = {
    "name": "Thailand Business Calendar",
    "description": "วันทำการมาตรฐานของบริษัท",
    "timezone": "Asia/Bangkok",
    "work_start_time": time(8, 0),
    "work_end_time": time(17, 0),
    "monday": True,
    "tuesday": True,
    "wednesday": True,
    "thursday": True,
    "friday": True,
    "saturday": False,
    "sunday": False,
}


SYSTEM_ROLES = [
    {"name": "Admin", "description": "System administrator; manages users, teams, roles and settings."},
    {"name": "Agent", "description": "Tier 2 support agent; receives cases from all channels."},
    {"name": "Specialist", "description": "Tier 1 specialist; receives escalated cases from Agent."},
    {"name": "Developer", "description": "Tier 0 developer; investigates and resolves escalated cases."},
    {"name": "Team Lead", "description": "Support team lead; manages workload distribution and SLA."},
    {"name": "Executive", "description": "Executive; views high-level dashboards."},
]


def init_db(db: Session) -> None:
    require_current_schema(db.connection())

    # Seed by unique role name, never assume that a role has a specific primary key.
    for role_data in SYSTEM_ROLES:
        role = db.query(Role).filter(Role.name == role_data["name"]).first()
        if role is None:
            db.add(Role(**role_data))

    db.commit()

    # Create the first Admin only for an empty user table. Existing accounts
    # are left intact; local demo identities are handled by the guarded seed
    # below so every developer volume gets the same reference data.
    if db.query(User).first() is None:
        password = settings.ISMS_ADMIN_PASSWORD or (LOCAL_ADMIN_PASSWORD if settings.is_local else None)
        if password is None:
            logging.getLogger(__name__).warning(
                "No users exist and ISMS_ADMIN_PASSWORD is not set; skipping initial Admin creation")
        else:
            admin_role = db.query(Role).filter(Role.name == "Admin").first()
            db.add(User(username="admin", email="admin@isms.local", full_name="ผู้ดูแลระบบ",
                        hashed_password=get_password_hash(password), role_id=admin_role.id, is_active=True))
    # ADM-04: seed one default SLA policy, its S1-S4 rules, and the standard
    # Thailand business calendar. All seeds are idempotent so startup never duplicates them.
    sla_policy = db.query(SlaPolicy).filter(SlaPolicy.name == DEFAULT_SLA_POLICY["name"]).first()
    if sla_policy is None:
        sla_policy = SlaPolicy(**DEFAULT_SLA_POLICY)
        db.add(sla_policy)
        db.flush()

    for rule_data in DEFAULT_SLA_RULES:
        exists = db.query(SlaPolicyRule).filter(
            SlaPolicyRule.sla_policy_id == sla_policy.id,
            SlaPolicyRule.severity == rule_data["severity"],
        ).first()
        if exists is None:
            db.add(SlaPolicyRule(sla_policy_id=sla_policy.id, **rule_data))

    calendar = db.query(BusinessCalendar).filter(BusinessCalendar.name == DEFAULT_BUSINESS_CALENDAR["name"]).first()
    if calendar is None:
        db.add(BusinessCalendar(**DEFAULT_BUSINESS_CALENDAR))

    # CAT-02: seed the organisation's standard ticket types idempotently.
    # Admin can add/remove values later through the master-data API.
    for ticket_type_name in DEFAULT_TICKET_TYPES:
        if not db.query(TicketType).filter(TicketType.name == ticket_type_name).first():
            db.add(TicketType(name=ticket_type_name))
    db.commit()

    if settings.is_local and settings.PORTAL_DEMO_ENABLED:
        from scripts.seed_demo import seed_local_demo

        seed_local_demo(db)
        db.commit()


if __name__ == "__main__":
    db = SessionLocal()
    try:
        init_db(db)
    finally:
        db.close()
