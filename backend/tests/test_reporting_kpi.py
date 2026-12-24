"""P3-KPI-04 / DSH-02: every KPI view against numbers worked out by hand.

The dataset below is small on purpose so each expected value can be checked on
paper. All times are UTC; months are Bangkok months (UTC+7). The fixed "now" is
Monday 2026-12-21 12:00 Bangkok. Default business calendar: Mon–Fri 08:00–17:00.

| case | sev | channel        | product | owner | reported (UTC)   | outcome |
|------|-----|----------------|---------|-------|------------------|---------|
| T1   | S1  | portal         | ExamPlus| A     | 11-10 02:00      | FR 10 min, resolved after 2 h, CLOSED, attachment, all fields |
| T2   | S1  | line_oa        | ExamPlus| A     | 11-20 02:00      | FR 30 min (breach), handoff to S at tier 1 03:00–08:00, waits for customer 04:00–06:00, RESOLVED 08:00, public reply, no solution code |
| T3   | S2  | phone          | GetA    | B     | 12-02 02:00      | FR 20 min, resolved 05:00, reopened 12-03 02:00, resolved 03:00, CLOSED |
| T4   | S3  | line_personal  | GetA    | B     | 12-04 03:00      | handoff to S 12-06, returned to B 12-07, PENDING_EXTERNAL since 12-05 03:00 |
| T5   | S4  | line_group     | Moodle  | A     | 12-20 03:00      | NEW, unassigned, child of master T1 |
| T6   | S2  | phone          | ExamPlus| A     | 12-05            | CANCELLED (not counted) |
| T7   | S1  | portal         | ExamPlus| A     | 11-10            | DUPLICATE of T1 (not counted) |
| T8   | —   | phone          | —       | —     | 12-18 03:00      | DRAFT created by B |
| T9   | S3  | portal         | ExamPlus| A     | 11-30 18:00      | NEW (= 12-01 01:00 Bangkok, so a December case) |
"""
from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jose import jwt
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import sessionmaker

from app.api.deps import get_current_user
from app.api.v1.router import api_router
from app.core.config import settings
from app.db.base_class import Base
from app.db.init_db import DEFAULT_SLA_POLICY, DEFAULT_SLA_RULES
from app.db.models.customer import Organization
from app.db.models.master_data import (
    CauseCode,
    Module,
    ProblemType,
    Product,
    SlaPolicy,
    SlaPolicyRule,
    SolutionCode,
    TicketType,
)
from app.db.models.product import ProductInstance
from app.db.models.reporting import ReportDashboard, TicketMetrics, WorkloadWeightChange
from app.db.models.routing import RoutingEvent, TierInterval
from app.db.models.similarity_feedback import SimilarityFeedback
from app.db.models.sla import SlaClock
from app.db.models.ticket import Ticket
from app.db.models.ticket_attachment import TicketAttachment
from app.db.models.ticket_history import TicketStatusHistory
from app.db.models.user import Role, Team, User
from app.db.models.work_category import TicketWorklog
from app.db.session import get_db
from app.jobs.metabase_cards import CARDS, DASHBOARDS, Card, Heading, grid_rows
from app.services.report_summary import month_list, summary
from app.services.reporting import month_of, refresh_reporting
from app.services.reporting_views import VIEWS, create_views
from app.services.sla_engine import measurement

NOW = datetime(2026, 12, 21, 5, 0)


def at(month, day, hour, minute=0):
    return datetime(2026, month, day, hour, minute)


@pytest.fixture()
def world(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'kpi.sqlite').as_posix()}",
                           connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        create_views(connection)
    factory = sessionmaker(bind=engine)
    ids = {}
    with factory() as db:
        roles = {name: Role(name=name) for name in ("Admin", "Team Lead", "Executive", "Agent", "Specialist")}
        db.add_all(roles.values())
        support, dev = Team(name="Support"), Team(name="Dev")
        db.add_all([support, dev])
        db.flush()

        def person(username, role, team, name):
            user = User(username=username, email=f"{username}@example.org", hashed_password="x",
                        full_name=name, role_id=roles[role].id, team_id=team.id if team else None)
            db.add(user)
            db.flush()
            return user

        admin = person("admin", "Admin", None, "Admin")
        lead = person("lead", "Team Lead", support, "Lead")
        executive = person("exec", "Executive", None, "Exec")
        a = person("agent_a", "Agent", support, "Agent A")
        b = person("agent_b", "Agent", support, "Agent B")
        s = person("spec_s", "Specialist", dev, "Specialist S")
        policy = SlaPolicy(**DEFAULT_SLA_POLICY)
        db.add(policy)
        db.flush()
        db.add_all(SlaPolicyRule(sla_policy_id=policy.id, **rule) for rule in DEFAULT_SLA_RULES)
        o1, o2 = Organization(name="Org One"), Organization(name="Org Two")
        products = {code: Product(code=code, name=name) for code, name in
                    (("examplus", "ExamPlus"), ("geta", "GetA"), ("moodle", "Moodle"))}
        db.add_all([o1, o2, *products.values()])
        db.flush()

        def instance(org, code):
            row = ProductInstance(organization_id=org.id, product_id=products[code].id, code=code,
                                  name=code, version="1", environment="production", url="https://x")
            db.add(row)
            db.flush()
            return row.id

        inst = {("o1", "examplus"): instance(o1, "examplus"), ("o2", "examplus"): instance(o2, "examplus"),
                ("o1", "geta"): instance(o1, "geta"), ("o2", "geta"): instance(o2, "geta"),
                ("o1", "moodle"): instance(o1, "moodle")}
        incident, request = TicketType(name="Incident"), TicketType(name="Request")
        module = Module(product_id=products["examplus"].id, name="Login")
        db.add_all([incident, request, module])
        db.flush()
        login = ProblemType(module_id=module.id, name="Cannot login")
        cause, solution = CauseCode(code="C1", name="Config"), SolutionCode(code="F1", name="Reset")
        db.add_all([login, cause, solution])
        db.flush()

        def case(no, severity, channel, org, product, owner, reported, status, **extra):
            assignee = extra.pop("assignee", owner)
            ticket = Ticket(ticket_no=no, subject=f"secret subject {no}", status=status, severity=severity,
                            channel=channel, organization_id=(o1 if org == "o1" else o2).id if org else None,
                            product_instance_id=inst.get((org, product)), owner_id=owner.id if owner else None,
                            assignee_id=assignee.id if assignee else None,
                            created_by_id=extra.pop("creator", owner or a).id, reported_at=reported,
                            created_at=reported, ticket_type_id=extra.pop("type", incident).id,
                            team_id=support.id, current_tier=extra.pop("tier", 2), **extra)
            db.add(ticket)
            db.flush()
            return ticket

        def clocks(ticket, *spans):
            for status, start, end in spans:
                db.add(SlaClock(ticket_id=ticket.id, status=status, started_at=start, ended_at=end))

        def moves(ticket, *steps):
            for old, new, when in steps:
                db.add(TicketStatusHistory(ticket_id=ticket.id, from_status=old, to_status=new,
                                           created_at=when, details={}))
            db.flush()

        def route(ticket, kind, source, target, from_tier, to_tier, when):
            history = TicketStatusHistory(ticket_id=ticket.id, from_status=ticket.status,
                                          to_status=ticket.status, created_at=when, details={"operation": kind})
            db.add(history)
            db.flush()
            db.add(RoutingEvent(ticket_id=ticket.id, status_history_id=history.id, kind=kind,
                                from_user_id=source.id, to_user_id=target.id, from_tier=from_tier,
                                to_tier=to_tier, reason="r", created_at=when))

        complete = {"category_id": login.id, "root_cause_code_id": cause.id, "resolution_code_id": solution.id}
        t1 = case("T1", "S1", "portal", "o1", "examplus", a, at(11, 10, 2), "CLOSED",
                  first_response_at=at(11, 10, 2, 10), resolved_at=at(11, 10, 4), closed_at=at(11, 12, 4),
                  **complete)
        clocks(t1, ("NEW", at(11, 10, 2), at(11, 10, 2, 10)), ("IN_PROGRESS", at(11, 10, 2, 10), at(11, 10, 4)),
               ("RESOLVED", at(11, 10, 4), at(11, 12, 4)), ("CLOSED", at(11, 12, 4), None))
        moves(t1, ("NEW", "IN_PROGRESS", at(11, 10, 2, 10)), ("IN_PROGRESS", "RESOLVED", at(11, 10, 4)),
              ("RESOLVED", "CLOSED", at(11, 12, 4)))
        db.add(TicketAttachment(ticket_id=t1.id, original_name="a.png", stored_name="t1-a", content_type="image/png",
                                size_bytes=1, uploaded_by_id=a.id))

        t2 = case("T2", "S1", "line_oa", "o2", "examplus", a, at(11, 20, 2), "RESOLVED", assignee=s, tier=1,
                  first_response_at=at(11, 20, 2, 30), resolved_at=at(11, 20, 8), sla_breached=True,
                  category_id=login.id, root_cause_code_id=cause.id)
        clocks(t2, ("NEW", at(11, 20, 2), at(11, 20, 2, 30)), ("IN_PROGRESS", at(11, 20, 2, 30), at(11, 20, 4)),
               ("PENDING_CUSTOMER", at(11, 20, 4), at(11, 20, 6)), ("IN_PROGRESS", at(11, 20, 6), at(11, 20, 8)),
               ("RESOLVED", at(11, 20, 8), None))
        moves(t2, ("NEW", "IN_PROGRESS", at(11, 20, 2, 30)), ("IN_PROGRESS", "PENDING_CUSTOMER", at(11, 20, 4)),
              ("PENDING_CUSTOMER", "IN_PROGRESS", at(11, 20, 6)), ("IN_PROGRESS", "RESOLVED", at(11, 20, 8)))
        route(t2, "handoff", a, s, 2, 1, at(11, 20, 3))
        db.add_all([TierInterval(ticket_id=t2.id, tier=2, entered_at=at(11, 20, 2), exited_at=at(11, 20, 3)),
                    TierInterval(ticket_id=t2.id, tier=1, entered_at=at(11, 20, 3), exited_at=at(11, 20, 8))])
        db.add(TicketWorklog(ticket_id=t2.id, is_internal=False, message="reply", channel="line_oa",
                             author_id=a.id, created_at=at(11, 20, 2, 30)))

        t3 = case("T3", "S2", "phone", "o1", "geta", b, at(12, 2, 2), "CLOSED", type=request,
                  first_response_at=at(12, 2, 2, 20), resolved_at=at(12, 3, 3), closed_at=at(12, 4, 3),
                  reopen_count=1, **complete)
        clocks(t3, ("NEW", at(12, 2, 2), at(12, 2, 2, 20)), ("IN_PROGRESS", at(12, 2, 2, 20), at(12, 2, 5)),
               ("RESOLVED", at(12, 2, 5), at(12, 3, 2)), ("REOPENED", at(12, 3, 2), at(12, 3, 3)),
               ("RESOLVED", at(12, 3, 3), at(12, 4, 3)), ("CLOSED", at(12, 4, 3), None))
        moves(t3, ("NEW", "IN_PROGRESS", at(12, 2, 2, 20)), ("IN_PROGRESS", "RESOLVED", at(12, 2, 5)),
              ("RESOLVED", "REOPENED", at(12, 3, 2)), ("REOPENED", "RESOLVED", at(12, 3, 3)),
              ("RESOLVED", "CLOSED", at(12, 4, 3)))

        t4 = case("T4", "S3", "line_personal", "o2", "geta", b, at(12, 4, 3), "PENDING_EXTERNAL",
                  pending_external_reason="vendor", category_id=login.id)
        clocks(t4, ("NEW", at(12, 4, 3), at(12, 5, 3)), ("PENDING_EXTERNAL", at(12, 5, 3), None))
        moves(t4, ("NEW", "PENDING_EXTERNAL", at(12, 5, 3)))
        route(t4, "handoff", b, s, 2, 1, at(12, 6, 3))
        route(t4, "return", s, b, 1, 2, at(12, 7, 3))
        db.add_all([TierInterval(ticket_id=t4.id, tier=2, entered_at=at(12, 4, 3), exited_at=at(12, 6, 3)),
                    TierInterval(ticket_id=t4.id, tier=1, entered_at=at(12, 6, 3), exited_at=at(12, 7, 3)),
                    TierInterval(ticket_id=t4.id, tier=2, entered_at=at(12, 7, 3), exited_at=None)])

        t5 = case("T5", "S4", "line_group", "o1", "moodle", a, at(12, 20, 3), "NEW", assignee=None,
                  master_ticket_id=t1.id)
        clocks(t5, ("NEW", at(12, 20, 3), None))
        case("T6", "S2", "phone", "o1", "examplus", a, at(12, 5, 3), "CANCELLED", cancel_reason="not a case")
        case("T7", "S1", "portal", "o1", "examplus", a, at(11, 10, 3), "DUPLICATE", master_ticket_id=t1.id)
        draft = case(None, None, "phone", None, None, None, at(12, 18, 3), "DRAFT", creator=b, assignee=None)
        case("T9", "S3", "portal", "o1", "examplus", a, at(11, 30, 18), "NEW")  # no stored clock rows

        for decision, suggested in (("reuse", [{"ticket_id": 1}]), ("link", [{"ticket_id": 1}]),
                                    ("new", [{"ticket_id": 1}]), (None, [])):
            db.add(SimilarityFeedback(suggested=suggested, decision=decision, created_by_id=a.id,
                                      created_at=at(12, 10, 3), product_instance_id=inst[("o1", "examplus")]))
        db.commit()
        ids.update(t1=t1.id, t2=t2.id, t3=t3.id, t4=t4.id, t5=t5.id, draft=draft.id, admin=admin.id,
                   lead=lead.id, exec=executive.id, a=a.id, b=b.id, s=s.id, support=support.id, dev=dev.id)
    yield factory, ids
    engine.dispose()


def view(db, name, where="", **params):
    rows = db.execute(text(f"SELECT * FROM {name} {where}"), params).mappings().all()
    return [dict(row) for row in rows]


def total(rows, column, **match):
    return sum(Decimal(str(row[column] or 0)) for row in rows
               if all(row[key] == value for key, value in match.items()))


def test_bangkok_month_boundary():
    assert month_of(datetime(2026, 11, 30, 16, 59)) == "2026-11"
    assert month_of(datetime(2026, 11, 30, 17, 0)) == "2026-12"


def test_every_kpi_view_matches_hand_computed_values(world):
    factory, ids = world
    with factory() as db:
        result = refresh_reporting(db, NOW)
        assert result["full"] and result["tickets_refreshed"] == 9

        volume = view(db, "rpt_kpi01_case_volume")
        assert total(volume, "cases", month="2026-11") == 2
        assert total(volume, "cases", month="2026-12") == 4  # T3, T4, T5, T9; T6/T7/T8 excluded
        assert total(volume, "cases", month="2026-12", product_name="GetA") == 2
        assert total(volume, "cases", month="2026-11", severity="S1") == 2
        assert total(volume, "cases", ticket_type="Request") == 1

        workload = view(db, "rpt_kpi02_workload")
        assert total(workload, "points", month="2026-11") == 11  # A: 5 + 5, S: +1 handoff
        assert total(workload, "points", month="2026-12") == 4  # B: S2 = 3, S: +1 handoff
        assert total(workload, "points", user_id=ids["a"]) == 10
        assert total(workload, "points", user_id=ids["b"]) == 3
        assert total(workload, "points", user_id=ids["s"]) == 2
        points = {row.ticket_no: row.workload_points for row in db.scalars(select(Ticket))}
        assert points["T1"] == 5 and points["T2"] == 6 and points["T3"] == 3 and points["T4"] == 1
        assert points["T5"] == 0 and points[None] is None

        frt = view(db, "rpt_kpi03_first_response")
        assert total(frt, "frt_seconds_total", month="2026-11") / total(frt, "responded_cases", month="2026-11") == 1200
        assert total(frt, "frt_seconds_total", month="2026-12") == 1200

        mttr = view(db, "rpt_kpi04_resolution_time")
        assert total(mttr, "resolution_seconds_total", month="2026-11") == 7200 + 14400  # pause excluded
        assert total(mttr, "resolved_cases", month="2026-11") == 2
        assert total(mttr, "resolution_seconds_total", month="2026-12") == 14400  # 20 + 160 + 60 business min

        sla = view(db, "rpt_kpi05_sla")
        assert (total(sla, "met_cases", month="2026-11"), total(sla, "evaluable_cases", month="2026-11")) == (1, 2)
        # T3 met; T4 and T9 already breached; T5 not decided yet.
        assert (total(sla, "met_cases", month="2026-12"), total(sla, "evaluable_cases", month="2026-12")) == (1, 3)

        reopen = view(db, "rpt_kpi06_reopen")
        assert total(reopen, "resolved_count", month="2026-11") == 2
        assert total(reopen, "resolved_count", month="2026-12", user_id=ids["b"]) == 2
        assert total(reopen, "reopened_count", month="2026-12", user_id=ids["b"]) == 1
        assert total(reopen, "returned_count", month="2026-12", user_id=ids["b"]) == 1

        handoff = view(db, "rpt_kpi07_handoff")
        assert (total(handoff, "handed_off_cases", month="2026-11"), total(handoff, "cases", month="2026-11")) == (1, 2)
        assert total(handoff, "tier1_seconds_total", month="2026-11") == 5 * 3600
        assert total(handoff, "tier1_seconds_total", month="2026-12") == 86400
        assert total(handoff, "tier0_cases") == 0

        fcr = view(db, "rpt_kpi08_first_contact")
        assert (total(fcr, "fcr_cases", month="2026-11"), total(fcr, "resolved_cases", month="2026-11")) == (1, 2)
        assert (total(fcr, "fcr_cases", month="2026-12"), total(fcr, "resolved_cases", month="2026-12")) == (1, 1)

        complete = view(db, "rpt_kpi09_completeness")
        assert (total(complete, "complete_cases", month="2026-11"), total(complete, "resolved_cases", month="2026-11")) == (1, 2)
        assert view(db, "rpt_kpi09_drafts") == [
            {"team_id": ids["support"], "user_id": ids["b"], "user_name": "Agent B", "drafts": 1, "oldest_days": 3}]

        reuse = view(db, "rpt_kpi10_knowledge_reuse")
        assert reuse == [{"month": "2026-12", "team_id": ids["support"], "shown": 3, "reused": 1, "linked": 1}]

        aging = view(db, "rpt_kpi11_backlog_aging")
        assert total(aging, "open_cases", age_bucket="0-1") == 1
        assert total(aging, "open_cases", age_bucket=">7") == 2
        assert total(aging, "overdue_cases", age_bucket=">7") == 2
        assert total(aging, "overdue_cases", age_bucket="0-1") == 0

        problems = view(db, "rpt_kpi12_recurring_problems")
        login = [row for row in problems if row["month"] == "2026-11"]
        assert len(login) == 1 and login[0]["cases"] == 2 and login[0]["customers"] == 2
        assert login[0]["problem_label"] == "Login · Cannot login"
        master = [row for row in problems if row["problem_key"].startswith("master:")]
        assert master[0]["problem_label"] == "เคสร่ม T1" and master[0]["month"] == "2026-12"

        product = view(db, "rpt_kpi15_product")
        assert total(product, "cases", month="2026-12", product_group="GetA") == 2
        assert total(product, "workload_points", month="2026-12", product_group="GetA") == 4
        assert total(product, "cases", product_group="บริการอื่น") == 1
        assert total(product, "workload_points", month="2026-11", product_group="ExamPlus") == 11

        evidence = view(db, "rpt_kpi16_evidence")
        assert (total(evidence, "evidence_cases", month="2026-11"), total(evidence, "cases", month="2026-11")) == (2, 2)
        assert total(evidence, "evidence_cases", month="2026-12") == 0

        channels = {row["channel_group"]: row["cases"] for row in view(db, "rpt_kpi17_channel_mix")
                    if row["month"] == "2026-12"}
        assert channels == {"Portal": 1, "LINE ส่วนตัว": 1, "LINE Group": 1, "อื่น ๆ": 1}

        queue = {row["ticket_no"]: row for row in view(db, "rpt_live_queue")}
        assert set(queue) == {"T4", "T5", "T9"}
        assert queue["T5"]["is_unassigned"] == 1 and queue["T5"]["sla_remaining_minutes"] == 300
        waiting = view(db, "rpt_live_waiting")
        assert [(row["ticket_no"], row["pending_days"]) for row in waiting] == [("T4", 16)]

        customers = view(db, "rpt_prd06_customer_product", "WHERE month = '2026-11'")
        assert sorted((row["organization_name"], row["cases"], row["met_cases"]) for row in customers) == [
            ("Org One", 1, 1), ("Org Two", 1, 0)]


def test_views_never_expose_contact_details_or_subjects(world):
    factory, _ = world
    with factory() as db:
        refresh_reporting(db, NOW)
        for name in VIEWS:
            columns = db.execute(text(f"SELECT * FROM {name} LIMIT 1")).keys()
            assert not {"subject", "description", "email", "phone", "contact_id", "contact_name"} & set(columns), name
            for row in view(db, name):
                assert not any("secret subject" in str(value) for value in row.values()), name


def test_times_match_the_case_page_sla_card(world):
    """D-22: the dashboard uses the exact numbers shown on the case page."""
    factory, ids = world
    app = FastAPI()
    app.include_router(api_router, prefix="/api/v1")

    def database():
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=ids["admin"], team_id=None, role=SimpleNamespace(name="Admin"))
    with factory() as db:
        refresh_reporting(db, NOW)
    with TestClient(app) as client, factory() as db:
        for key in ("t1", "t2", "t3"):
            card = client.get(f"/api/v1/tickets/{ids[key]}").json()["sla"]
            row = db.get(TicketMetrics, ids[key])
            assert row.frt_seconds == card["first_response"]["elapsed_seconds"]
            assert row.resolution_seconds == card["resolution"]["elapsed_seconds"]
            assert row.sla_breached == card["breached"]
            ticket = db.get(Ticket, ids[key])
            assert measurement(db, ticket)["resolution"]["elapsed_seconds"] == row.resolution_seconds


def test_incremental_refresh_and_weight_change(world):
    factory, ids = world
    with factory() as db:
        refresh_reporting(db, NOW)
        again = refresh_reporting(db, NOW + timedelta(minutes=5))
        # Closed, cancelled and duplicate cases (T1, T3, T6, T7) are unchanged and skipped.
        assert not again["full"] and again["tickets_refreshed"] == 5
        ticket = db.get(Ticket, ids["t4"])
        ticket.status, ticket.resolved_at = "RESOLVED", at(12, 21, 4)
        db.commit()
        assert refresh_reporting(db, NOW + timedelta(minutes=10))["tickets_refreshed"] == 5
        assert db.get(TicketMetrics, ids["t4"]).is_resolved


def test_weight_admin_page_and_dashboard_numbers(world, monkeypatch):
    """ADM-04 acceptance: S2 from 3 to 4 changes the dashboard after the next refresh."""
    factory, ids = world
    app = FastAPI()
    app.include_router(api_router, prefix="/api/v1")
    viewer = {}

    def database():
        with factory() as db:
            yield db

    def current():
        with factory() as db:
            user = db.get(User, viewer["id"])
            return SimpleNamespace(id=user.id, team_id=user.team_id, role=SimpleNamespace(name=user.role.name))

    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user] = current
    with factory() as db:
        refresh_reporting(db, NOW)
    with TestClient(app) as client:
        viewer["id"] = ids["a"]
        assert client.get("/api/v1/admin/workload-weights").status_code == 403
        viewer["id"] = ids["lead"]
        weights = client.get("/api/v1/admin/workload-weights").json()
        assert {row["component"]: row["points"] for row in weights["weights"]}["S2"] == 3
        assert client.put("/api/v1/admin/workload-weights", json={"weights": {"S2": 4}}).status_code == 403
        viewer["id"] = ids["admin"]
        for bad in ({"S2": -1}, {"S2": 101}, {"S2": "1.234"}, {"S9": 1}):
            assert client.put("/api/v1/admin/workload-weights", json={"weights": bad}).status_code == 422
        saved = client.put("/api/v1/admin/workload-weights", json={"weights": {"S2": 4, "S1": 5}})
        assert saved.status_code == 200 and saved.json()["changed"] == 1
        assert saved.json()["history"][0] == {**saved.json()["history"][0], "component": "S2",
                                              "old_points": 3.0, "new_points": 4.0, "changed_by": "admin"}
        refreshed = client.post("/api/v1/reports/refresh").json()
        assert refreshed["full"] and refreshed["tickets_refreshed"] == 9
    with factory() as db:
        assert db.scalar(select(WorkloadWeightChange.new_points)) == 4
        workload = view(db, "rpt_kpi02_workload")
        assert total(workload, "points", user_id=ids["b"]) == 4
        assert db.get(Ticket, ids["t3"]).workload_points == 4


def test_signed_dashboard_links_follow_roles_and_lock_the_team(world, monkeypatch):
    """DSH-04 and DSH-06 acceptance."""
    factory, ids = world
    monkeypatch.setattr(settings, "METABASE_SITE_URL", "http://metabase.test")
    monkeypatch.setattr(settings, "METABASE_EMBED_SECRET", "s" * 64)
    app = FastAPI()
    app.include_router(api_router, prefix="/api/v1")
    viewer = {}

    def database():
        with factory() as db:
            yield db

    def current():
        with factory() as db:
            user = db.get(User, viewer["id"])
            return SimpleNamespace(id=user.id, team_id=user.team_id, role=SimpleNamespace(name=user.role.name))

    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user] = current

    def claims(response):
        assert response.status_code == 200, response.text
        token = response.json()["url"].split("/embed/dashboard/")[1].split("#")[0]
        return jwt.decode(token, "s" * 64, algorithms=["HS256"])

    with TestClient(app) as client:
        viewer["id"] = ids["exec"]
        assert client.get("/api/v1/reports/embed/executive").status_code == 503  # not set up yet
        with factory() as db:
            db.add_all([ReportDashboard(key="executive", metabase_id=11), ReportDashboard(key="team", metabase_id=12),
                        ReportDashboard(key="customers", metabase_id=13)])
            db.commit()
        executive = claims(client.get("/api/v1/reports/embed/executive"))
        assert executive["resource"] == {"dashboard": 11} and executive["params"] == {}
        assert client.get("/api/v1/reports/embed/executive").json()["grid_rows"] == grid_rows("executive") > 0
        assert claims(client.get("/api/v1/reports/embed/team"))["params"] == {"team_id": 0}
        chosen = client.get(f"/api/v1/reports/embed/team?team_id={ids['dev']}")
        assert claims(chosen)["params"] == {"team_id": ids["dev"]} and chosen.json()["teams"]

        viewer["id"] = ids["lead"]
        assert client.get("/api/v1/reports/embed/executive").status_code == 403
        tampered = client.get(f"/api/v1/reports/embed/team?team_id={ids['dev']}")
        assert claims(tampered)["params"] == {"team_id": ids["support"]}  # locked to own team
        assert tampered.json()["team_locked"] is True and tampered.json()["teams"] == []
        assert claims(client.get("/api/v1/reports/embed/team?team_id=0"))["params"] == {"team_id": ids["support"]}
        assert claims(client.get("/api/v1/reports/embed/customers"))["params"] == {"team_id": ids["support"]}

        viewer["id"] = ids["a"]
        for dashboard in ("executive", "team", "customers"):
            assert client.get(f"/api/v1/reports/embed/{dashboard}").status_code == 403
        assert client.get("/api/v1/reports/status").status_code == 403
        viewer["id"] = ids["admin"]
        assert client.get("/api/v1/reports/embed/unknown").status_code == 404
        assert claims(client.get("/api/v1/reports/embed/executive"))["exp"] > 0


def test_dashboard_cards_fit_the_grid_and_only_read_report_views():
    """DSH-03/04 layout: no overlapping cards, filters match each dashboard, SQL touches rpt_* only."""
    import re

    for key, (_, parameters) in DASHBOARDS.items():
        taken = set()
        for item in CARDS:
            if item.dashboard != key:
                continue
            cells = ([(column, item.row) for column in range(24)] if isinstance(item, Heading) else
                     [(column, row) for column in range(item.layout[0], item.layout[0] + item.layout[2])
                      for row in range(item.layout[1], item.layout[1] + item.layout[3])])
            assert all(0 <= column < 24 for column, _ in cells), item
            assert not taken & set(cells), f"{key}: overlaps at {item}"
            taken |= set(cells)
            if isinstance(item, Card):
                assert set(re.findall(r"{{(\w+)}}", item.sql)) <= set(parameters), item.title
                tables = re.findall(r"\b(?:FROM|JOIN)\s+(\w+)", item.sql, re.IGNORECASE)
                assert tables and all(name.startswith("rpt_") for name in tables), (item.title, tables)
                assert "graph.y_axis.axis_enabled" not in str(item.settings)  # one axis per chart
        if "team_id" in parameters:
            assert all("{{team_id}}" in item.sql for item in CARDS if isinstance(item, Card) and item.dashboard == key)


def test_summary_cards_match_the_views_and_follow_the_team_lock(world):
    """Cards above the dashboards: live counts, this month vs last month, scoped like the embed."""
    factory, ids = world
    with factory() as db:
        refresh_reporting(db, NOW)
        db.commit()
        result = summary(db, "executive", month="2026-12")
        assert (result["month_label"], result["previous_label"]) == ("ธ.ค. 2569", "พ.ย. 2569")
        live = {tile["key"]: tile["value"] for tile in result["now"]}
        # Open and counted: T4 (pending external), T5 (new, unassigned), T9 (new).
        assert live["open"] == 3 and live["unassigned"] == 1
        monthly = {tile["key"]: tile for tile in result["monthly"]}
        # December: T3, T4, T5, T9; November: T1, T2 (T7 is a duplicate, T6 cancelled, the draft not counted).
        assert (monthly["cases"]["value"], monthly["cases"]["previous"]) == (4, 2)
        sla = view(db, "rpt_kpi05_sla", "WHERE month = '2026-11'")
        assert monthly["sla"]["previous"] == total(sla, "met_cases") / total(sla, "evaluable_cases")
        assert monthly["sla"]["better"] == "up" and monthly["handoff"]["better"] == "down"
        only_geta = summary(db, "executive", month="2026-12", product="GetA")
        assert {tile["key"]: tile["value"] for tile in only_geta["monthly"]}["cases"] == 2  # T3, T4
        assert month_list("2026-11", datetime(2026, 12, 21))[0] == {"value": "2026-12", "label": "ธ.ค. 2569"}

    app = FastAPI()
    app.include_router(api_router, prefix="/api/v1")
    viewer = {}

    def database():
        with factory() as db:
            yield db

    def current():
        with factory() as db:
            user = db.get(User, viewer["id"])
            return SimpleNamespace(id=user.id, team_id=user.team_id, role=SimpleNamespace(name=user.role.name))

    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user] = current
    with TestClient(app) as client:
        viewer["id"] = ids["lead"]
        own = client.get("/api/v1/reports/summary/team?month=2026-12").json()
        other = client.get(f"/api/v1/reports/summary/team?month=2026-12&team_id={ids['dev']}").json()
        assert own == other  # a lead always gets their own team, whatever the browser asks for
        assert client.get("/api/v1/reports/summary/executive").status_code == 403
        assert client.get("/api/v1/reports/summary/team?product=Unknown").status_code == 422
        assert client.get("/api/v1/reports/summary/team?month=2026-13").status_code == 422
        viewer["id"] = ids["exec"]
        dev_only = client.get(f"/api/v1/reports/summary/team?month=2026-12&team_id={ids['dev']}").json()
        assert {tile["key"]: tile["value"] for tile in dev_only["now"]}["unassigned"] == 0
        viewer["id"] = ids["a"]
        assert client.get("/api/v1/reports/summary/team").status_code == 403
