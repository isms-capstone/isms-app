"""DSH-04 / EXE-01..03: build the ISMS dashboards in Metabase through its REST API (D-21).

Idempotent: re-running updates the same database connection, collection, cards
and dashboards (matched by name) instead of creating copies. Run it with
scripts/metabase_setup.py, which passes the settings from .env into the app
container.

Every card is native SQL over the rpt_* views. Filters are SQL template tags:
  month_from / month_to   'YYYY-MM' (optional)
  product                 product name (optional, executive dashboard)
  team_id                 number, required on team dashboards and always LOCKED
                          in the embed token: 0 = all teams, else one team.
"""
import os
import sys
import uuid
from datetime import datetime

import httpx
from sqlalchemy import select

from app.db.models.reporting import ReportDashboard
from app.db.session import SessionLocal

COLLECTION = "ISMS Dashboards"
DATABASE = "ISMS Reporting"
SLA_TARGET = float(os.environ.get("METABASE_SLA_TARGET", "90"))
SITE = os.environ.get("ISMS_SITE_URL", "http://localhost:3100").rstrip("/")


# --------------------------------------------------------------------------- SQL

def where(month="month", product=None, team=False):
    parts = []
    if team:
        parts.append("({{team_id}} = 0 OR team_id = {{team_id}})")
    clause = " AND ".join(parts) if parts else "1 = 1"
    if month:
        clause += f" [[AND {month} >= {{{{month_from}}}}]] [[AND {month} <= {{{{month_to}}}}]]"
    if product:
        clause += f" [[AND {product} = {{{{product}}}}]]"
    return clause


def tags(sql):
    found = {}
    labels = {"month_from": "ตั้งแต่เดือน", "month_to": "ถึงเดือน", "product": "ผลิตภัณฑ์", "team_id": "ทีม"}
    for name in ("month_from", "month_to", "product", "team_id"):
        if "{{" + name + "}}" in sql:
            tag = {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, "isms-tag-" + name)), "name": name,
                   "display-name": labels[name], "type": "text"}
            if name == "team_id":
                tag.update(type="number", required=True, default="0")
            found[name] = tag
    return found


EXEC = "executive"
TEAM = "team"
CUSTOMERS = "customers"

# (dashboard, key, title, display, sql, visualization settings, (col, row, width, height))
CARDS = [
    (EXEC, "volume", "1 · ปริมาณเคสรายเดือน และ % เปลี่ยนจากเดือนก่อน (KPI-01)", "combo", f"""
SELECT month AS `เดือน`, cases AS `จำนวนเคส`,
       ROUND(100 * (cases - LAG(cases) OVER (ORDER BY month)) / NULLIF(LAG(cases) OVER (ORDER BY month), 0), 1)
         AS `เปลี่ยนจากเดือนก่อน (%)`
FROM (SELECT month, SUM(cases) AS cases FROM rpt_kpi01_case_volume
      WHERE {where(product='product_name')} GROUP BY month) monthly
ORDER BY month""",
     {"graph.dimensions": ["เดือน"], "graph.metrics": ["จำนวนเคส", "เปลี่ยนจากเดือนก่อน (%)"],
      "series_settings": {"จำนวนเคส": {"display": "bar", "axis": "left"},
                          "เปลี่ยนจากเดือนก่อน (%)": {"display": "line", "axis": "right"}},
      "graph.show_values": True}, (0, 0, 12, 6)),
    (EXEC, "severity", "2 · สัดส่วนความรุนแรงรายเดือน (KPI-01)", "bar", f"""
SELECT month AS `เดือน`, severity AS `ความรุนแรง`, SUM(cases) AS `จำนวนเคส`
FROM rpt_kpi01_case_volume WHERE {where(product='product_name')}
GROUP BY month, severity ORDER BY month, severity""",
     {"graph.dimensions": ["เดือน", "ความรุนแรง"], "graph.metrics": ["จำนวนเคส"],
      "stackable.stack_type": "stacked", "graph.show_values": True}, (12, 0, 12, 6)),
    (EXEC, "workload", "3 · ภาระงานรวม (คะแนนถ่วงน้ำหนัก) แยกผลิตภัณฑ์ (KPI-02, 15)", "bar", f"""
SELECT month AS `เดือน`, product_group AS `ผลิตภัณฑ์`, SUM(points) AS `คะแนนภาระงาน`
FROM rpt_kpi02_workload WHERE {where(product='product_name')}
GROUP BY month, product_group ORDER BY month""",
     {"graph.dimensions": ["เดือน", "ผลิตภัณฑ์"], "graph.metrics": ["คะแนนภาระงาน"],
      "stackable.stack_type": "stacked"}, (0, 6, 12, 6)),
    (EXEC, "sla", f"4 · อัตราการทำได้ตาม SLA รายเดือน (เป้า {SLA_TARGET:g}%) (KPI-05)", "combo", f"""
SELECT month AS `เดือน`,
       ROUND(100 * SUM(met_cases) / NULLIF(SUM(evaluable_cases), 0), 1) AS `ทำได้ตาม SLA (%)`,
       {SLA_TARGET:g} AS `เป้า (%)`, SUM(evaluable_cases) AS `เคสที่ตัดสินได้`
FROM rpt_kpi05_sla WHERE {where(product='product_name')}
GROUP BY month ORDER BY month""",
     {"graph.dimensions": ["เดือน"], "graph.metrics": ["ทำได้ตาม SLA (%)", "เป้า (%)"],
      "series_settings": {"เป้า (%)": {"display": "line", "line.style": "dashed", "axis": "left"},
                          "ทำได้ตาม SLA (%)": {"display": "bar"}},
      "graph.y_axis.max": 100, "graph.y_axis.auto_range": False, "graph.show_values": True}, (12, 6, 12, 6)),
    (EXEC, "problems", "5 · 5 อันดับปัญหาที่เกิดซ้ำ (KPI-12)", "table", f"""
SELECT problem_label AS `ปัญหา`, MAX(product_name) AS `ผลิตภัณฑ์`, COUNT(*) AS `จำนวนเคส`,
       COUNT(DISTINCT organization_id) AS `ลูกค้าที่กระทบ`
FROM rpt_case_facts WHERE problem_key IS NOT NULL AND {where('reported_month', 'product_name')}
GROUP BY problem_key, problem_label ORDER BY COUNT(*) DESC, problem_label LIMIT 5""",
     {}, (0, 12, 12, 6)),
    (EXEC, "aging", "6 · อายุงานค้าง และเคสที่เกิน SLA (KPI-11, ณ ตอนนี้)", "bar", f"""
SELECT age_bucket AS `อายุ (วัน)`, SUM(open_cases) AS `เคสค้าง`, SUM(overdue_cases) AS `เกิน SLA แล้ว`
FROM rpt_kpi11_backlog_aging WHERE {where(None, 'product_name')}
GROUP BY age_bucket, age_bucket_order ORDER BY age_bucket_order""",
     {"graph.dimensions": ["อายุ (วัน)"], "graph.metrics": ["เคสค้าง", "เกิน SLA แล้ว"],
      "graph.show_values": True}, (12, 12, 12, 6)),
    (EXEC, "handoff", "7 · อัตราส่งต่อ และเวลาเฉลี่ยที่อยู่ Tier 1 / Tier 0 (KPI-07)", "combo", f"""
SELECT month AS `เดือน`,
       ROUND(100 * SUM(handed_off_cases) / NULLIF(SUM(cases), 0), 1) AS `ส่งต่อ (%)`,
       ROUND(SUM(tier1_seconds_total) / NULLIF(SUM(tier1_cases), 0) / 3600, 1) AS `เฉลี่ยใน Tier 1 (ชม.)`,
       ROUND(SUM(tier0_seconds_total) / NULLIF(SUM(tier0_cases), 0) / 3600, 1) AS `เฉลี่ยใน Tier 0 (ชม.)`
FROM rpt_kpi07_handoff WHERE {where(product='product_name')}
GROUP BY month ORDER BY month""",
     {"graph.dimensions": ["เดือน"], "graph.metrics": ["ส่งต่อ (%)", "เฉลี่ยใน Tier 1 (ชม.)", "เฉลี่ยใน Tier 0 (ชม.)"],
      "series_settings": {"ส่งต่อ (%)": {"display": "bar", "axis": "left"},
                          "เฉลี่ยใน Tier 1 (ชม.)": {"display": "line", "axis": "right"},
                          "เฉลี่ยใน Tier 0 (ชม.)": {"display": "line", "axis": "right"}}}, (0, 18, 12, 6)),
    (EXEC, "channels", "8 · สัดส่วนช่องทางรายเดือน (KPI-17)", "bar", f"""
SELECT month AS `เดือน`, channel_group AS `ช่องทาง`, SUM(cases) AS `จำนวนเคส`
FROM rpt_kpi17_channel_mix WHERE {where(product='product_name')}
GROUP BY month, channel_group ORDER BY month""",
     {"graph.dimensions": ["เดือน", "ช่องทาง"], "graph.metrics": ["จำนวนเคส"],
      "stackable.stack_type": "normalized"}, (12, 18, 12, 6)),

    (TEAM, "queue", "1 · คิวยังไม่มีผู้รับ และเคสใกล้ผิด SLA (สด)", "table", f"""
SELECT ticket_id, ticket_no AS `เลขเคส`, severity AS `ความรุนแรง`, status AS `สถานะ`, current_tier AS `Tier`,
       COALESCE(assignee_name, '— ยังไม่มีผู้รับ —') AS `ผู้รับ`,
       CASE WHEN sla_breached = 1 THEN 'เกิน SLA แล้ว' WHEN sla_at_risk = 1 THEN 'ใกล้ผิด SLA' ELSE '' END AS `SLA`,
       sla_remaining_minutes AS `เหลือ (นาที)`, age_days AS `อายุ (วัน)`
FROM rpt_live_queue WHERE {where(None, team=True)}
ORDER BY sla_breached DESC, COALESCE(sla_remaining_minutes, 999999), is_unassigned DESC""",
     {"table.columns": [{"name": "ticket_id", "enabled": False}],
      "column_settings": {'["name","เลขเคส"]': {"view_as": "link", "link_url": SITE + "/cases/{{ticket_id}}"}}},
     (0, 0, 24, 6)),
    (TEAM, "workload", "2 · คะแนนภาระงานรายบุคคล (KPI-02)", "row", f"""
SELECT user_name AS `ผู้รับผิดชอบ`, SUM(points) AS `คะแนนภาระงาน`
FROM rpt_kpi02_workload WHERE {where(team=True)}
GROUP BY user_id, user_name ORDER BY SUM(points) DESC""",
     {"graph.dimensions": ["ผู้รับผิดชอบ"], "graph.metrics": ["คะแนนภาระงาน"], "graph.show_values": True},
     (0, 6, 12, 6)),
    (TEAM, "waiting", "3 · รอลูกค้า > 5 วัน และรอฝ่ายภายนอก > 14 วัน (สด)", "table", f"""
SELECT ticket_id, ticket_no AS `เลขเคส`, status AS `สถานะ`, severity AS `ความรุนแรง`,
       assignee_name AS `ผู้รับ`, pending_days AS `รอมาแล้ว (วัน)`
FROM rpt_live_waiting WHERE {where(None, team=True)} ORDER BY pending_days DESC""",
     {"table.columns": [{"name": "ticket_id", "enabled": False}],
      "column_settings": {'["name","เลขเคส"]': {"view_as": "link", "link_url": SITE + "/cases/{{ticket_id}}"}}},
     (12, 6, 12, 6)),
    (TEAM, "reopen", "4 · อัตราเปิดซ้ำ และเคสที่ถูกส่งกลับ (KPI-06)", "table", f"""
SELECT user_name AS `ผู้รับผิดชอบ`, SUM(resolved_count) AS `แก้เสร็จ (ครั้ง)`, SUM(reopened_count) AS `เปิดซ้ำ (ครั้ง)`,
       ROUND(100 * SUM(reopened_count) / NULLIF(SUM(resolved_count), 0), 1) AS `อัตราเปิดซ้ำ (%)`,
       SUM(returned_count) AS `ถูกส่งกลับ (ครั้ง)`
FROM rpt_kpi06_reopen WHERE {where(team=True)}
GROUP BY user_id, user_name ORDER BY SUM(reopened_count) DESC, user_name""",
     {}, (0, 12, 12, 6)),
    (TEAM, "completeness", "5 · ความครบถ้วนของข้อมูล และเคสร่างค้าง (KPI-09)", "table", f"""
SELECT people.user_name AS `ผู้รับผิดชอบ`, SUM(people.resolved_cases) AS `แก้เสร็จ`,
       ROUND(100 * SUM(people.complete_cases) / NULLIF(SUM(people.resolved_cases), 0), 1) AS `ข้อมูลครบ (%)`,
       SUM(people.drafts) AS `เคสร่างค้าง`, MAX(people.oldest_days) AS `ร่างเก่าสุด (วัน)`
FROM (
  SELECT owner_id AS user_id, owner_name AS user_name, resolved_cases, complete_cases, 0 AS drafts, NULL AS oldest_days
  FROM rpt_kpi09_completeness WHERE {where(team=True)}
  UNION ALL
  SELECT user_id, user_name, 0, 0, drafts, oldest_days FROM rpt_kpi09_drafts WHERE {where(None, team=True)}
) people
GROUP BY people.user_id, people.user_name ORDER BY `เคสร่างค้าง` DESC, people.user_name""",
     {}, (12, 12, 12, 6)),
    (TEAM, "speed", "6 · FRT, MTTR และแก้จบที่จุดแรก รายเดือน (KPI-03, 04, 08)", "table", f"""
SELECT month AS `เดือน`,
       ROUND(SUM(frt_total) / NULLIF(SUM(responded), 0) / 60, 1) AS `FRT เฉลี่ย (นาที)`,
       ROUND(SUM(mttr_total) / NULLIF(SUM(resolved), 0) / 3600, 1) AS `MTTR เฉลี่ย (ชม.)`,
       ROUND(100 * SUM(fcr) / NULLIF(SUM(fcr_base), 0), 1) AS `แก้จบที่จุดแรก (%)`
FROM (
  SELECT month, frt_seconds_total AS frt_total, responded_cases AS responded, 0 AS mttr_total, 0 AS resolved,
         0 AS fcr, 0 AS fcr_base FROM rpt_kpi03_first_response WHERE {where(team=True)}
  UNION ALL
  SELECT month, 0, 0, resolution_seconds_total, resolved_cases, 0, 0
  FROM rpt_kpi04_resolution_time WHERE {where(team=True)}
  UNION ALL
  SELECT month, 0, 0, 0, 0, fcr_cases, resolved_cases FROM rpt_kpi08_first_contact WHERE {where(team=True)}
) speed GROUP BY month ORDER BY month DESC""",
     {}, (0, 18, 12, 6)),
    (TEAM, "evidence", "7 · ความครบของหลักฐาน (ไฟล์แนบหรือบันทึกการสื่อสาร) (KPI-16)", "combo", f"""
SELECT month AS `เดือน`, SUM(cases) AS `เคส`,
       ROUND(100 * SUM(evidence_cases) / NULLIF(SUM(cases), 0), 1) AS `มีหลักฐาน (%)`
FROM rpt_kpi16_evidence WHERE {where(team=True)} GROUP BY month ORDER BY month""",
     {"graph.dimensions": ["เดือน"], "graph.metrics": ["เคส", "มีหลักฐาน (%)"],
      "series_settings": {"เคส": {"display": "bar", "axis": "left"},
                          "มีหลักฐาน (%)": {"display": "line", "axis": "right"}}}, (12, 18, 12, 6)),

    (CUSTOMERS, "customers", "รายงานรายลูกค้าแยกผลิตภัณฑ์ (PRD-06)", "table", f"""
SELECT COALESCE(organization_name, '— ไม่ระบุลูกค้า —') AS `ลูกค้า`, product_name AS `ผลิตภัณฑ์`,
       SUM(cases) AS `เคส`, SUM(resolved_cases) AS `แก้เสร็จ`,
       ROUND(100 * SUM(met_cases) / NULLIF(SUM(evaluable_cases), 0), 1) AS `ทำได้ตาม SLA (%)`,
       SUM(workload_points) AS `คะแนนภาระงาน`
FROM rpt_prd06_customer_product WHERE {where(team=True)}
GROUP BY organization_id, organization_name, product_name ORDER BY SUM(cases) DESC, `ลูกค้า`""",
     {}, (0, 0, 24, 10)),
]

DASHBOARDS = {
    EXEC: ("ISMS · ภาพรวมผู้บริหาร", ["month_from", "month_to", "product"]),
    TEAM: ("ISMS · หัวหน้าทีม", ["team_id", "month_from", "month_to"]),
    CUSTOMERS: ("ISMS · รายลูกค้าแยกผลิตภัณฑ์", ["team_id", "month_from", "month_to"]),
}
PARAMETERS = {
    "month_from": {"name": "ตั้งแต่เดือน (YYYY-MM)", "slug": "month_from", "type": "string/="},
    "month_to": {"name": "ถึงเดือน (YYYY-MM)", "slug": "month_to", "type": "string/="},
    "product": {"name": "ผลิตภัณฑ์", "slug": "product", "type": "string/="},
    "team_id": {"name": "ทีม", "slug": "team_id", "type": "number/=", "default": [0]},
}


# --------------------------------------------------------------------------- API

class Metabase:
    def __init__(self, url):
        self.http = httpx.Client(base_url=url.rstrip("/"), timeout=60)

    def call(self, method, path, **kwargs):
        response = self.http.request(method, "/api" + path, **kwargs)
        if response.status_code >= 400:
            raise SystemExit(f"Metabase {method} {path} → {response.status_code}: {response.text[:300]}")
        return response.json() if response.content else None

    def login(self, email, password):
        properties = self.call("GET", "/session/properties")
        if properties.get("has-user-setup") is False:
            result = self.call("POST", "/setup", json={
                "token": properties["setup-token"],
                "user": {"first_name": "ISMS", "last_name": "Admin", "email": email, "password": password,
                         "site_name": "ISMS Reports"},
                "prefs": {"site_name": "ISMS Reports", "site_locale": "th", "allow_tracking": False},
            })
            print("Metabase: first-time setup done")
            session = result["id"]
        else:
            session = self.call("POST", "/session", json={"username": email, "password": password})["id"]
        self.http.headers["X-Metabase-Session"] = session

    def setting(self, key, value):
        self.call("PUT", f"/setting/{key}", json={"value": value})


def ensure_database(api, password):
    details = {"host": os.environ.get("METABASE_DB_HOST", "db"), "port": 3306,
               "dbname": os.environ.get("MARIADB_DB", "isms_db"), "user": "isms_report",
               "password": password, "ssl": False, "additional-options": "useUnicode=true&characterEncoding=UTF-8"}
    body = {"engine": "mysql", "name": DATABASE, "details": details, "is_full_sync": True,
            "auto_run_queries": True, "refingerprint": False}
    existing = [db for db in api.call("GET", "/database")["data"] if db["name"] == DATABASE]
    if existing:
        database_id = existing[0]["id"]
        api.call("PUT", f"/database/{database_id}", json=body)
    else:
        database_id = api.call("POST", "/database", json=body)["id"]
    api.call("POST", f"/database/{database_id}/sync_schema")
    return database_id


def ensure_collection(api):
    for collection in api.call("GET", "/collection"):
        if collection.get("name") == COLLECTION and not collection.get("archived"):
            return collection["id"]
    return api.call("POST", "/collection", json={"name": COLLECTION, "color": "#509EE3"})["id"]


def ensure_card(api, existing, database_id, collection_id, title, display, sql, settings):
    body = {
        "name": title, "display": display, "collection_id": collection_id, "visualization_settings": settings,
        "dataset_query": {"type": "native", "database": database_id,
                          "native": {"query": sql.strip(), "template-tags": tags(sql)}},
        "enable_embedding": False,
    }
    if title in existing:
        api.call("PUT", f"/card/{existing[title]}", json=body)
        return existing[title]
    return api.call("POST", "/card", json=body)["id"]


def ensure_dashboard(api, existing, collection_id, key, cards):
    name, parameter_keys = DASHBOARDS[key]
    parameters = [{"id": slug, **PARAMETERS[slug]} for slug in parameter_keys]
    if name in existing:
        dashboard_id = existing[name]
    else:
        dashboard_id = api.call("POST", "/dashboard", json={"name": name, "collection_id": collection_id})["id"]
    dashcards = []
    for index, (card_id, sql, (col, row, width, height)) in enumerate(cards):
        mappings = [{"parameter_id": slug, "card_id": card_id, "target": ["variable", ["template-tag", slug]]}
                    for slug in parameter_keys if "{{" + slug + "}}" in sql]
        dashcards.append({"id": -(index + 1), "card_id": card_id, "col": col, "row": row, "size_x": width,
                          "size_y": height, "parameter_mappings": mappings, "visualization_settings": {}})
    # team_id is locked: the value only ever comes from the token ISMS signs (DSH-06).
    embedding = {slug: ("locked" if slug == "team_id" else "enabled") for slug in parameter_keys}
    api.call("PUT", f"/dashboard/{dashboard_id}", json={
        "parameters": parameters, "dashcards": dashcards, "enable_embedding": True,
        "embedding_params": embedding, "description": "สร้างโดย scripts/metabase_setup.py — แก้ที่สคริปต์แล้วรันซ้ำ",
    })
    return dashboard_id


def main():
    env = {key: os.environ.get(key, "") for key in (
        "METABASE_INTERNAL_URL", "METABASE_ADMIN_EMAIL", "METABASE_ADMIN_PASSWORD",
        "METABASE_EMBED_SECRET", "ISMS_REPORT_DB_PASSWORD", "METABASE_SITE_URL")}
    missing = [key for key in env if not env[key] and key != "METABASE_INTERNAL_URL"]
    if missing:
        sys.exit("metabase_setup: missing " + ", ".join(missing))
    if len(env["METABASE_EMBED_SECRET"]) < 64:
        sys.exit("metabase_setup: METABASE_EMBED_SECRET must be 64 hex characters (openssl rand -hex 32)")
    api = Metabase(env["METABASE_INTERNAL_URL"] or "http://metabase:3000")
    api.login(env["METABASE_ADMIN_EMAIL"], env["METABASE_ADMIN_PASSWORD"])
    api.setting("site-url", env["METABASE_SITE_URL"])
    api.setting("enable-embedding-static", True)
    api.setting("embedding-secret-key", env["METABASE_EMBED_SECRET"])
    api.setting("report-timezone", "Asia/Bangkok")
    database_id = ensure_database(api, env["ISMS_REPORT_DB_PASSWORD"])
    collection_id = ensure_collection(api)
    existing_cards = {card["name"]: card["id"] for card in api.call("GET", "/card", params={"f": "all"})
                      if card.get("collection_id") == collection_id and not card.get("archived")}
    existing_dashboards = {item["name"]: item["id"] for item in api.call("GET", "/dashboard")
                           if item.get("collection_id") == collection_id and not item.get("archived")}
    placed = {key: [] for key in DASHBOARDS}
    for dashboard, _key, title, display, sql, settings, layout in CARDS:
        card_id = ensure_card(api, existing_cards, database_id, collection_id, title, display, sql, settings)
        placed[dashboard].append((card_id, sql, layout))
    ids = {key: ensure_dashboard(api, existing_dashboards, collection_id, key, cards)
           for key, cards in placed.items()}
    now = datetime.utcnow()
    with SessionLocal() as db:
        for key, metabase_id in ids.items():
            row = db.scalar(select(ReportDashboard).where(ReportDashboard.key == key))
            if row is None:
                db.add(ReportDashboard(key=key, metabase_id=metabase_id, updated_at=now))
            else:
                row.metabase_id, row.updated_at = metabase_id, now
        db.commit()
    for key, metabase_id in ids.items():
        count = len(placed[key])
        print(f"dashboard {key}: Metabase id {metabase_id}, {count} cards, embedding on")


if __name__ == "__main__":
    main()
